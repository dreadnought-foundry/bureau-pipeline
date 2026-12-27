#!/usr/bin/env python3
"""Minimal Linear operations for the agent pipeline (stdlib only).

Subcommands:
  state <DRE-N> <state-name> [--park]  move a card to a workflow state. Refuses
                                       to un-complete a terminal (Done/Canceled)
                                       card (DRE-1877), and re-routes a BUILDING
                                       card (In Progress) aimed at the queue
                                       lane (Queued, under either name) to the
                                       start lane (lane_contract.START_LANE)
                                       so it re-dispatches instead of stranding
                                       (DRE-1885), re-dispatching in place a
                                       card already there (DRE-7109). `--park` opts a deliberate
                                       hold (blocker / dead-run cap) out of that
                                       reroute — Queued is intended.
  advance <DRE-N> <to-state> <from-states-csv>
                                       move ONLY if current state is in the csv
                                       (guards against dragging Done cards back)
  comment <DRE-N> <body> [--act=<name>]
                                       add a comment to a card. With --act the
                                       body is composed as that pipeline act's
                                       receipt — byte-identical, plus the
                                       machine-readable trailer (DRE-2826).
  comment <DRE-N> --body-file=<path|-> [--act=<name>]
                                       the same, the body read from a file (or
                                       stdin). Any body held in a file goes in
                                       this way, never as "$(cat FILE)": one
                                       argument over 128 KiB is exit 126
                                       (DRE-8758)
  set-description <DRE-N> <body> | --body-file=<path|->
                                       overwrite a card's description
  actor <DRE-N> <role>                 record WHICH agent acted on this card, in
                                       the one machine-readable form
                                       (scripts/agent_marker.py). The briefs tell
                                       every build agent to post this at the end
                                       of its run; the run URL is added from the
                                       ambient Actions env when there is one.
  proof-waiting <DRE-N> "<still to be observed>" "<what would let it be observed>"
                                       hold a proof card on an observation that
                                       cannot be made yet (DRE-3275). Composes
                                       `🔬 proof-waiting: <a> — needs <b>` as the
                                       proof-observation-pending act's receipt,
                                       so the console renders `Waiting for proof`
  proof-waiting-until <DRE-N> "<still to be observed>" "<ISO time with UTC offset>"
                                       the same hold when it waits only for a
                                       time (DRE-7228): its needs half is
                                       written as exactly `not-before=<time>`,
                                       and the proof dispatcher lifts it once
                                       the time passes. Refuses a time with no
                                       offset or that does not parse, and an
                                       observed half naming the CEO's press
  proof-observed <DRE-N> "<what was observed, with PT time>"
                                       the discharge record for the hold above:
                                       `🔬 proof-observed: <text>`, a PLAIN
                                       comment — the hold's trailer here would
                                       read back as a fresh hold. Both refuse an
                                       empty half and a text carrying the
                                       console's fix-budget hold markers
  card-done <DRE-N> <pr-url>           linear-sync's merge→Done seam: move the
                                       card whose OWN agent branch merged to
                                       Done and comment the PR link — UNLESS
                                       the card is operator-closed (`no-code`
                                       label) or closes-on-evidence (`DEMO:`
                                       title), in which case the merge is
                                       commented but the state is left alone
                                       (the six portico false closes). A
                                       `PROOF:` card closes when its record
                                       merged with the critic's APPROVE at the
                                       merged head (DRE-5919)
  subissue <DRE-N(parent)> <title> <description-file>
                                       create a child issue (Queued) under an epic.
                                       Inlines the file's CONTENTS (never a path),
                                       inherits repo:<slug>+role labels from the
                                       parent epic, encodes any **Blocked by:**
                                       prose into real Linear blockedBy relations,
                                       and validates the child through the SAME
                                       validate_card gate before creating it — a
                                       placeholder/empty body or a child missing
                                       repo/role is REJECTED (exit 3), never
                                       created broken. A parent that is NOT
                                       already an epic is also REJECTED — giving
                                       a card children reclassifies it as an
                                       epic and it stops ever being promoted
                                       (DRE-2739; file a sibling instead, see
                                       scripts/mid_epic.py). Optional flags:
                                         --label <name>   (repeatable) extra label
                                         --blocked-by DRE-N,DRE-M  (also parsed
                                                          from the body line)
                                         --epic           the child is itself an
                                                          epic (DRE-4698): title
                                                          must start `[EPIC]`,
                                                          role agent:planner and
                                                          no build role, and a
                                                          --label repo:<slug>
                                                          replaces the parent's.
                                                          An `[EPIC]` title with-
                                                          out it is REJECTED.
  oneoff <title> <description-file>    create a PARENTLESS card (Planning) — the
                                       one-off route's producer (DRE-2754). Same
                                       body guard, validate_card gate and
                                       blockedBy handling as `subissue`, but the
                                       PLAN supplies the labels (there is no
                                       parent to inherit repo:<slug> from):
                                         --label repo:<slug> --label agent:<role>
                                         --label initiative:<x>
                                         --blocked-by DRE-N,DRE-M
  create <title> <description-file> --repo <slug>
                                       create a standalone card in Planning —
                                       the medic / red-main-repair / channel-
                                       watch / model-adoption failure-report
                                       seam.
                                       `--repo` is REQUIRED and becomes the
                                       card's repo:<slug> label: without it the
                                       card carries no product key and the
                                       readiness gate cannot route it out of
                                       Planning (DRE-2680). An unrecognised
                                       slug is REFUSED here rather than left
                                       for the relay to reject after the card
                                       exists.
  find-open <title>                    print the identifier of an existing
                                       non-terminal (not Done/Canceled) card
                                       with exactly this title, else nothing —
                                       red-main-repair's escalation dedup
  find-open-prefix <title-prefix>      the same, for a title nobody can spell in
                                       advance: print the identifier of the
                                       OLDEST non-terminal card whose title
                                       STARTS WITH this prefix — the sweep
                                       finding its own fleet-outage card, whose
                                       title carries counts that change
  children [--fresh] <DRE-N>           print the number of child issues; the
                                       four children commands take --fresh to
                                       read Linear, not the door, when they
                                       check children this job just created
  count-comments <DRE-N> <needle> [--since <marker>]
                                       print how many comments contain <needle>.
                                       With --since, only those AFTER the most
                                       recent comment containing <marker> — how
                                       the dead-run cap honours a budget reset
  add-label <DRE-N> <label-name>       attach a label (creating it if needed),
                                       idempotent — used for the human-hold
  remove-label <DRE-N> <label-name>    detach a label, idempotent — a no-op if
                                       absent (generic; mirrors add-label)
  unpark <DRE-N> [note]                the operator's release for a card held
                                       by the dead-run cap: clear 'needs-human',
                                       post the dead-run-budget-reset marker,
                                       and return the card to the start lane
                                       (lane_contract.START_LANE) — in that
                                       order, so the re-dispatched run reads a
                                       FRESH death budget instead of the
                                       exhausted history that held it
  description <DRE-N>                   print the card's raw description to
                                       stdout (the authoritative **Design:**
                                       source the visual-QA stage reads)

Auth: LINEAR_API_KEY env var; outside GitHub Actions, when it is unset, the
operator-tools key from Secrets Manager (`api_key`, DRE-4455).
"""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import re
import signal
import subprocess  # nosec B404 - one fixed argv (the key read), no shell
import sys
import sysconfig
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_marker  # noqa: E402 — ONE definition of the "which agent acted" marker
import blocker_prose  # noqa: E402 — ONE anchored blocker-prose grammar (DRE-2922)
import bureau_read  # noqa: E402 — the read door: workflow states from our database (Stage 2 #9)
import dead_run  # noqa: E402 — the dead-run tags/cap live in ONE module
import epic_todo_gate  # noqa: E402 — ONE rule: an epic is never put in Todo (DRE-5316)
import lane_contract  # noqa: E402 — the lane contract, incl. the pending rename
from lane_contract import QUEUE_LANE, QUEUE_LANES  # noqa: E402 — the queue lane, written and read (DRE-6744)
import mid_epic  # noqa: E402 — ONE source for "a card has no children" (DRE-2739)
import pipeline_act  # noqa: E402 — ONE writer for an act's receipt (DRE-2825)
import plan_run  # noqa: E402 — ONE build dispatch, for a restart no lane move can fire (DRE-7109)
import routing_verdict  # noqa: E402 — ONE spelling of the `hand-built` mark (DRE-6361)

API = "https://api.linear.app/graphql"


class LinearError(RuntimeError):
    """A Linear API/reference error (errors payload, unknown state, rejected
    sub-issue). A REAL exception — never SystemExit — so library callers can
    isolate a failure to one card instead of dying wholesale: SystemExit
    subclasses BaseException and sailed past every `except Exception` in the
    reconcile sweep, letting one typo'd blocker reference kill the entire
    sweep every run (DRE-2035). The CLI __main__ converts it to a nonzero
    exit explicitly at top level, so command-line behavior is unchanged."""


class LinearRateLimited(LinearError):
    """The workspace request quota is exhausted (DRE-2923).

    Its own type because the operator response is the OPPOSITE of every other
    Linear failure: wait, not debug. A malformed query, a bad token and a
    schema error all need a code change; a quota exhaustion needs nobody to do
    anything — it refills on its own. A LinearError still, so every existing
    `except LinearError` keeps isolating it exactly as before."""


class LinearSearchTooFast(LinearRateLimited):
    """Linear refused a search as too fast (DRE-7613).

    A `LinearRateLimited` still, so every existing `except LinearRateLimited`
    catches it as before. Its own type because the hour is NOT spent: on
    2026-10-17 Linear answered the groom's fourth problem search this way with
    2,475 of the hour's 2,500 left. Like the comment cap (DRE-3343) it is a
    fact about one kind of request, so it does not arm the process-wide stop,
    and a caller that waits may ask again (`groom_lookups`)."""


class CommentCapReached(LinearError):
    """This issue holds Linear's maximum of 2,000 comments (DRE-3343).

    Its own type for the same reason `LinearRateLimited` has one: the response
    is unlike every other Linear failure. A malformed query needs a code
    change and a quota exhaustion needs a wait; a full comment thread needs
    NEITHER — the write will never succeed on that issue, and the only correct
    behaviour for a receipt writer is to say so and carry on. A LinearError
    still, so every existing `except LinearError` keeps isolating it as before.

    It is a fact about ONE issue, which is why it does not arm the
    process-wide rate-limit stop: the next card's receipt is unaffected.
    """


class BodyTooLong(LinearError):
    """Linear refused a body as too long (DRE-8818).

    `limit` is the maximum the refusal named, or None when it named none.
    Its own type because `cmd_comment` answers it unlike any other failure:
    a named maximum is posted as numbered parts of at most that size, and a
    refusal naming no number is raised exactly as before, because a guessed
    size is a note that may be refused again part by part. A LinearError
    still, so every existing `except LinearError` keeps isolating it, and a
    fact about one body, so it arms no stop.
    """

    def __init__(self, message: str, limit: int | None = None):
        super().__init__(message)
        self.limit = limit


# How much of the response body a raised error carries. Truncated because a
# Linear error body can be a whole schema dump and the log line has to stay
# readable; 500 rather than 300 because the quota sentence sits behind the
# `errors[0].message` preamble. Matches agent-bureau's linear_workspace.py,
# which has always done this and is the client this one was measured against.
BODY_CHARS = 500

# Linear answers a rate limit with HTTP 400 ON THE WIRE and 429 only inside the
# body, under `extensions`. So the status alone cannot tell "over quota" from
# "malformed query" — the classification has to read the body, and that is the
# whole bug this constant exists for (2026-09-01: four red reconcile runs whose
# only log line was `HTTP Error 400: Bad Request`).
_RATELIMITED_MARKERS = ("RATELIMITED", "ratelimited")

# "Only 2500 requests are allowed per 1 hour" — the sentence the server already
# sent, which nobody could read. The count and the window are what an operator
# needs; when the wording moves we still name the condition (below) rather than
# falling back to `Bad Request` because a regex missed.
_QUOTA_RE = re.compile(
    r"only\s+([\d,]+)\s+requests?\s+are\s+allowed\s+per\s+(?:1\s+)?(hour|minute|day)",
    re.I,
)


def rate_limit_condition(body: str) -> str | None:
    """`rate limited: N requests/hour exhausted` when `body` is Linear's
    RATELIMITED payload, else None.

    Read over the FULL body, never the truncated copy: `code":"RATELIMITED"`
    sits behind the message and a long message would push it past the cut.
    """
    text = body or ""
    if not any(marker in text for marker in _RATELIMITED_MARKERS):
        return None
    quota = _QUOTA_RE.search(text)
    if quota:
        return (
            f"rate limited: {quota.group(1)} requests/"
            f"{quota.group(2).lower()} exhausted"
        )
    return "rate limited: workspace request quota exhausted"


# ── The search-speed refusal (DRE-7613) ─────────────────────────────────────
# Linear refuses a burst of `searchIssues` with the same RATELIMITED code the
# hourly quota uses, and says which it is only in the presentable message:
# "You're trying to search issues too fast. Please wait for a while before
# trying again." Read as the hour, it armed the stop in the groom's `targets`
# step and every later card went unsearched. The sentence is the whole
# classification: a RATELIMITED body without it — Linear rewording it included
# — is the hour, exactly as before.
_SEARCH_TOO_FAST_MARKER = "search issues too fast"

#: The condition, named once: the groom's `why` for a search left unanswered
#: carries it.
SEARCH_TOO_FAST_CONDITION = (
    "rate limited: Linear refused the search as too fast (search issues too "
    "fast) — not the hourly quota"
)


def search_too_fast_condition(body: str) -> str | None:
    """`SEARCH_TOO_FAST_CONDITION` when `body` is a RATELIMITED payload that
    says searches are too fast, else None. Read over the FULL body, as
    `rate_limit_condition` is."""
    text = body or ""
    if rate_limit_condition(text) is None:
        return None
    return SEARCH_TOO_FAST_CONDITION if _SEARCH_TOO_FAST_MARKER in text.lower() else None


# ── The comment cap (DRE-3343) ──────────────────────────────────────────────
# An issue holds at most 2,000 comments, enforced server-side, and the wave
# epic DRE-2668 reached it on 2026-09-08. Every automation that writes on that
# epic — the sweep's receipts, the growth record, the no-verdict alarm, a
# critic's verdict — raised from that moment on, and nothing anywhere reported
# the cap: it surfaced as a stack trace in whichever job happened to comment
# next.
#
# Classified off the BODY for the same reason the rate limit above is: Linear
# answers with the same 400 a malformed query gets, and also with a 200
# carrying an `errors` payload, so the status cannot tell the two apart.
COMMENT_CAP = 2_000

# Warn here, not at the line. A thread that has filled cannot be emptied, so
# the only cheap moment to move the receipts is BEFORE the last 200 land — at
# wave 1.5's observed rate, roughly a fortnight of warning.
COMMENT_CAP_WARN = 1_800

#: The condition, named once and read back by every degrade path in the fleet
#: (`mid_epic`, the reconcile sweep). Named, never the vendor's prose: the
#: sentence is Linear's to reword and the number is the contract.
COMMENT_CAP_CONDITION = (
    f"comment cap reached: this issue holds Linear's maximum of "
    f"{COMMENT_CAP:,} comments, so no further comment can be written to it"
)

# THE PAIR is the classification, and both halves are load-bearing.
# `QUOTA_EXCEEDED` alone is the code Linear returns for every quota it
# enforces — issues per team, and whatever it adds next — and swallowing those
# into a degrade path written for this one would turn an unknown limit into
# silence. The `meta.quota` value is the fact that names THIS quota.
_COMMENT_CAP_MARKERS = ("QUOTA_EXCEEDED", "max-comments-per-issue")


def comment_cap_condition(body: str) -> str | None:
    """`COMMENT_CAP_CONDITION` when `body` is Linear's comment-cap payload,
    else None.

    Read over the FULL body, exactly as `rate_limit_condition` is: the
    `extensions` block sits behind the message and the truncated copy a raised
    error carries would cut it off.
    """
    text = body or ""
    return COMMENT_CAP_CONDITION if all(m in text for m in _COMMENT_CAP_MARKERS) else None


# ── The size refusal (DRE-8818) ─────────────────────────────────────────────
# Since DRE-8758 a body reaches `comment` from a file, so the kernel's cap on
# one argument no longer stops a long note; Linear's own limit is the next
# wall. Nobody has seen Linear refuse a comment for size: DRE-8698's 57,370
# characters went up in one, and whether 200 KB does is not known before
# release. So the shape is not known either, and the two the card names are
# read — an errors payload naming a maximum length, and an HTTP 413. The
# number is the contract: a refusal that names none is not split.
_SIZE_REFUSAL_RE = re.compile(
    r"too long|too large|max(?:imum)?[ _-]?length|shorter than or equal to",
    re.I,
)
# The maximum, read only where a phrase that states one is directly followed
# by a number: "shorter than or equal to 65536 characters", "the maximum
# length is 65,536", `"maxLength": 65536`. Any other number in the refusal —
# a status, a code, a count of something else — is never read as the size.
_SIZE_LIMIT_RE = re.compile(
    r"(?:shorter than or equal to|at most|no more than|max(?:imum)?[ _-]?length"
    r"(?:\s+(?:is|of))?|maximum(?:\s+(?:is|of))?)[\s:=\"']*(\d[\d,_]*)",
    re.I,
)
# A refusal's own sentences are short; a string longer than this inside one is
# not a sentence about the limit (an echoed body, a schema dump), and a number
# in it is never read as the size.
_REFUSAL_TEXT_CHARS = 2_000


def _refusal_text(body: str) -> str:
    """The text a size refusal is read from: each short scalar of a JSON body
    as `key: value`, so `"maxLength": 65536` reads like a sentence, or the
    head of a body that is not JSON."""
    try:
        data = json.loads(body)
    except ValueError:
        return body[:_REFUSAL_TEXT_CHARS]
    out: list[str] = []

    def walk(node, key: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, str(k))
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, (str, int, float)) and not isinstance(node, bool):
            text = str(node)
            if len(text) <= _REFUSAL_TEXT_CHARS:
                out.append(f"{key}: {text}")

    walk(data)
    return "\n".join(out)


def is_size_refusal(body: str, code: int | str | None = None) -> bool:
    """True when Linear refused the request as too large: an HTTP 413, or a
    refusal whose own sentences say the input is too long."""
    if str(code) == "413":
        return True
    return bool(_SIZE_REFUSAL_RE.search(_refusal_text(body or "")))


def size_refusal_limit(body: str) -> int | None:
    """The maximum a size refusal names, or None when it names none."""
    found = _SIZE_LIMIT_RE.search(_refusal_text(body or ""))
    if not found:
        return None
    limit = int(found.group(1).replace(",", "").replace("_", ""))
    return limit or None


def _too_long(detail: str, body: str, shown: str) -> BodyTooLong:
    """The ONE shape a size refusal is raised in: where it came from, the
    maximum or that there is none, then the refusal as the log shows it."""
    limit = size_refusal_limit(body)
    if limit is None:
        condition = ("body too long, and the refusal names no maximum, so it is "
                     "not split and no size is guessed")
    else:
        condition = f"body too long: Linear takes at most {limit:,} in one"
    return BodyTooLong(f"{detail}: {condition} — {shown}", limit)


# HOW THE COUNT IS READ, and why it is not one field. DRE-3343 was written
# expecting `comments { totalCount }` — one field on a query the sweep already
# makes, no extra request. Linear has no such field, proved against the live
# API on 2026-09-13:
#
#     $ … issue(id: "DRE-2668") { comments { totalCount } }
#     Cannot query field "totalCount" on type "CommentConnection".
#     $ … __type(name: "CommentConnection") { fields { name } }
#     edges, nodes, pageInfo
#
# `Issue` carries no comment count either (`sourceComment`,
# `customerTicketCount`, `comments` — introspected the same way). So the count
# is the card's whole thread, counted: one read of the card with every comment
# (`comments="all"`), off the read door first (DRE-9310) and from its Linear
# copy, `door_reads.linear_cards`, when the door cannot answer. The copy pages
# the thread 100 at a time, so an epic below the line costs ONE request and an
# epic near the cap costs its pages — exactly the epic the warning exists for.
# Measured live before DRE-9310: DRE-2668, 2,000 comments.


def comment_count(identifier: str) -> int | None:
    """How many comments the card `identifier` (`DRE-…`) holds, or None when
    neither the door nor Linear could say.

    Fail-soft, and that is load-bearing rather than defensive: this is read on
    the path that FILES a mid-epic discovery card (`mid_epic._add`) as well as
    on the sweep's KPI path. A count is telemetry — it must never be the thing
    that stops a card being created, which is the failure this whole card
    exists to end.

    `identifier` is the card's identifier, not its UUID (DRE-9310): the door
    and its copy match cards by identifier. The thread is read whole
    (`comments="all"`) at the board's max-age, since Reconcile's `Sweep` step
    names none, and the count is its nodes only when the connection says
    there is no next page. A `linear-hold` skip, an absent card, a thread
    that says there is more, and any error are each None with one
    `comment-count: unknown` line, and nothing is raised.
    """
    import door_reads

    try:
        nodes = door_reads.cards([identifier], max_age=bureau_read.BOARD_MAX_AGE,
                                 comments="all", lops=sys.modules[__name__])
        if not nodes:
            raise LinearError("no such card")
        thread = nodes[0].get("comments") or {}
        if (thread.get("pageInfo") or {}).get("hasNextPage") is not False:
            raise LinearError("the thread is not whole")
        return len(thread.get("nodes") or [])
    except Exception as exc:  # noqa: BLE001 — a count never stops its caller
        print(f"comment-count: unknown for {identifier} ({exc})", file=sys.stderr)
        return None


def comment_cap_warning(identifier: str, total: int | None) -> str | None:
    """The warning line for an issue at or above `COMMENT_CAP_WARN`, else None.

    `total is None` means Linear did not say, and an unknown count says nothing
    rather than guessing (console-honesty rule 2). Silence here is what keeps
    the sweep's summary a list of epics that really are near the line.
    """
    if total is None or total < COMMENT_CAP_WARN:
        return None
    return (
        f"epic-comment-cap: {identifier} is at {total} of {COMMENT_CAP} comments "
        f"— at the cap Linear refuses every further comment on it, and the "
        f"receipts have to move (docs/epic-comment-cap.md)"
    )


# ── Whose budget is it? (DRE-3321) ──────────────────────────────────────────
# Since DRE-3172 — and DRE-3628's sandbox seat — the workspace has THREE
# non-human Linear users and the 2,500-requests-per-hour limit is PER USER, so
# "the quota is exhausted" is no longer a fact about the workspace: it names
# one of three buckets, and a reader has to know WHICH. The run says so
# itself — the label cannot be verified against Linear from inside a run
# without spending a request from the very budget in question
# (`standards/vendor-boundaries.md` Q4), so it is DECLARED
# and `scripts/check_linear_identities.py check` stays the live proof that the
# keys are who the labels say.
IDENTITY_ENV = "LINEAR_IDENTITY"

#: The word for a run that declared nothing. Never a guess and never a default
#: to `fleet`: a confident wrong name sends the reader to the wrong bucket,
#: which is worse than saying nothing (DRE-3172's contract).
UNDECLARED = "undeclared"

_IDENTITIES_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config",
    "linear-identities.json",
)


def _declared_rows() -> list:
    """The identity rows `config/linear-identities.json` declares, or none.

    Fail-soft — an unreadable declaration yields no rows, so every value
    reports `undeclared` rather than failing a call over telemetry. The loader
    is local by necessity, not preference: `check_linear_identities` imports
    THIS module, so reusing its reader would be a circular import.
    """
    try:
        with open(_IDENTITIES_PATH, encoding="utf-8") as fh:
            rows = json.load(fh)["identities"]
        return [row for row in rows if isinstance(row, dict)]
    except (OSError, ValueError, KeyError, TypeError):  # pragma: no cover
        return []


def declared_identity_names() -> tuple[str, ...]:
    """The identity names `config/linear-identities.json` declares.

    Read from the file rather than restated here, so a third identity added to
    the declaration is a word this seam may print without a code change. Read
    on every call: this runs at most twice in a process (one refusal, one exit
    line) and a cache would only add a way for a test's file to go stale.
    """
    try:
        return tuple(row["name"] for row in _declared_rows())
    except KeyError:  # pragma: no cover
        return ()


def declared_home_names(identity: str) -> tuple[str, ...]:
    """The names of `identity`'s extra homes in the declaration (DRE-5589).

    A home is another copy of the same user's key — and for the planner's
    OAuth token, another BUCKET on the same user: Linear meters an OAuth app's
    token apart from the user's API key, 5,000 an hour against 2,500.
    """
    for row in _declared_rows():
        if row.get("name") == identity:
            homes = row.get("homes") or []
            return tuple(h["name"] for h in homes if isinstance(h, dict) and "name" in h)
    return ()


def declared_identity() -> str:
    """Which Linear user's budget this process is spending, as declared in
    `LINEAR_IDENTITY` — or `undeclared`.

    A value the declaration does not carry is NOT a declaration: a typo is not
    a bucket, and echoing an unvalidated environment string would put arbitrary
    text (a newline included) into two lines that are parsed ONE LINE AT A TIME
    by `medic_classify.is_linear_rate_limited` and `check_linear_budget.py`.
    """
    value = (os.environ.get(IDENTITY_ENV) or "").strip()
    return value if value in declared_identity_names() else UNDECLARED


# ── Whose BUCKET is it? (DRE-5589) ──────────────────────────────────────────
# A user is not always one bucket. An OAuth app authorized as the fleet user
# writes as Agent-Bureau but is metered on its own 5,000 an hour, measured on
# 2026-10-01 at 21:41 PT: the key read 351/2500 and the token 4998/5000, and 61
# requests on the token moved the key by 6. The same bucket allows only
# 2,000,000 complexity points an hour against the API key's 3,000,000
# (linear.app/developers/rate-limiting, read 2026-10-02), so more requests is
# not more of everything: a comment-heavy reader can run it dry on complexity
# first (Stage 2 review item 50 — measure `X-Complexity` before a repo opts its
# agents in). plan.yml hands its steps that token
# as `LINEAR_API_KEY` when the console has published one — and agent-task,
# agent-fix, qa-review, verify and proof-task do the same in a repo whose
# variable `LINEAR_AGENT_BUCKET` is `planner` — the fleet key in
# `LINEAR_API_KEY_FALLBACK` beside it, and the token's home in
# `LINEAR_KEY_HOME`. The line names the home only while the process is really
# spending it: the two keys differ (a token was published) and no 401 has
# moved it onto the fleet key.
#
# The planner never refreshes the token. The console is the one refresher
# (DRE-2532) — a refresh anywhere else spends the console's link and stops the
# chain until someone re-authorizes — so a dead token is never repaired here,
# only stepped around, for the rest of this one process.
FALLBACK_ENV = "LINEAR_API_KEY_FALLBACK"
HOME_ENV = "LINEAR_KEY_HOME"

# ── A token KNOWN to be dead is never sent (Stage 2 review item 30) ─────────
# Stepping around a dead token is per process, and an agent's Linear calls are
# each their own `python3 linear_ops.py …` process, so a token that died while
# the console was down cost a 401 on EVERY call until it came back. The console
# knows the expiry of the token it published; when it also publishes that as
# the repository variable LINEAR_PLANNER_KEY_EXPIRES_AT — epoch seconds, the
# number its token record already stores — the workflows hand it to every job
# that can hold the token, and a process whose token is past it (or within the
# margin, so it cannot die mid-process) goes straight to the fleet key without
# ever sending it. Absent or empty: nothing changes. Anything that is not epoch
# seconds is said once and ignored — a published variable with the wrong shape
# is a defect to fix, never a reason to fail a healthy call.
EXPIRES_ENV = "LINEAR_PLANNER_KEY_EXPIRES_AT"
EXPIRY_MARGIN_SECONDS = 60

#: Linear's code for a key it will not accept. Read off the BODY, like the
#: rate limit: the refusal can arrive as a 401, as a 400, or as a 200 carrying
#: an `errors` payload.
_AUTH_MARKER = "AUTHENTICATION_ERROR"


def _primary_key() -> str:
    return os.environ.get("LINEAR_API_KEY") or ""


def _fallback_key() -> str | None:
    """The fleet key to fall back to, or None when there is nothing to fall
    back TO: no fallback set, one equal to the primary (no token was
    published, so `||` already chose the fleet key), or a fallback already
    taken — a 401 on the fleet key itself is the fleet key's own failure."""
    if _budget["fell_back"]:
        return None
    primary, fallback = _primary_key(), os.environ.get(FALLBACK_ENV) or ""
    return fallback if primary and fallback and fallback != primary else None


def is_auth_refusal(status: int, body: str) -> bool:
    """True when Linear refused the KEY — and only then.

    Never a rate limit, whatever the status: Linear answers quota exhaustion
    with a 400 on the wire (DRE-2923), and a rate limit on the planner's bucket
    is not a reason to spend the fleet's. Never a 429. Never a 400 whose body
    does not say AUTHENTICATION_ERROR — a malformed query is a code defect,
    and the fleet key would refuse it just the same.
    """
    if status == 429 or rate_limit_condition(body):
        return False
    return status == 401 or _AUTH_MARKER in (body or "")


def spending_bucket() -> str:
    """The bucket this process is spending: the declared home while the
    published token is in use, otherwise the declared identity.

    A home the declaration does not carry under that identity is not a bucket
    — the same rule `declared_identity` applies, for the same reason: the word
    lands on lines parsed one line at a time."""
    identity = declared_identity()
    if _budget["fell_back"]:
        return identity
    primary, fallback = _primary_key(), os.environ.get(FALLBACK_ENV) or ""
    if not (primary and fallback and primary != fallback):
        return identity
    home = (os.environ.get(HOME_ENV) or "").strip()
    return home if home in declared_home_names(identity) else identity


class _KeyRefused(Exception):
    """Internal: the primary key was refused and a fallback is available."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


def _fall_back(why: str, verb: str = "refused") -> None:
    """Switch this process onto the fleet key, and say so ONCE.

    `verb` says what happened to the primary: `refused` by Linear, or
    `not sent` because its published expiry had passed (review item 30).

    The readings start over: what the token's bucket had left says nothing
    about the fleet key's, and a line spanning both would report a spend that
    happened in neither. Never a key on the line — names only."""
    refused = spending_bucket()
    identity = declared_identity()
    # Every request so far — the refused one included — went out on the
    # primary key, so it is that bucket's (Stage 2 item 28). A process falls
    # back at most once, and the rest of it is charged where
    # `spending_bucket()` says at exit. A token skipped before any request
    # (its published expiry had passed) spent nothing, so it is charged
    # nothing and gets no `0 request(s)` line of its own.
    _budget["calls_by_bucket"] = {refused: _budget["calls"]} if _budget["calls"] else {}
    # The reads so far went out on the same key, so they move with the calls
    # (DRE-8897): the refused request, when it was a read, among them.
    _budget["reads_by_bucket"] = {refused: _budget["reads"]} if _budget["reads"] else {}
    _budget["reads"] = {}
    if refused == identity:
        refused = "the primary key"
    _budget["fell_back"] = True
    for field in ("first", "last", "reset_ms", "limit"):
        _budget[field] = None
    _budget["refilled"] = False
    print(f"linear-key: {refused} {verb} ({why}) — fell back to {identity}",
          file=sys.stderr, flush=True)


def _published_expiry() -> int | None:
    """LINEAR_PLANNER_KEY_EXPIRES_AT as epoch seconds, or None when it is
    absent, empty or unreadable — the last said once per process."""
    raw = (os.environ.get(EXPIRES_ENV) or "").strip()
    if not raw:
        return None
    if raw.isdigit():
        return int(raw)
    if not _budget["expiry_unreadable_said"]:
        _budget["expiry_unreadable_said"] = True
        print(f"linear-key: {EXPIRES_ENV} is not epoch seconds ({raw[:40]!r}) — "
              f"ignored; the token is sent and a 401 still falls back",
              file=sys.stderr, flush=True)
    return None


def _skip_a_known_dead_token() -> None:
    """Before the first request: when the token in hand has a fleet key to
    fall back to and its published expiry has passed (or is within
    EXPIRY_MARGIN_SECONDS), move onto the fleet key without sending it."""
    if _fallback_key() is None:
        return
    expires = _published_expiry()
    if expires is None or expires - time.time() > EXPIRY_MARGIN_SECONDS:
        return
    when = datetime.fromtimestamp(expires, _PT).strftime("%Y-%m-%d %H:%M PT")
    _fall_back(f"published expiry {when} is past", verb="not sent")


def _budget_part() -> str:
    """The one part both rate-limit lines end with, composed in ONE place so
    the refusal and the budget line can never disagree about the owner."""
    return f"budget: {spending_bucket()}"


def _api_error(code: int | str, body: str) -> LinearError:
    """The ONE shape a Linear API failure is reported in: the status, the
    ENDPOINT, and the response BODY (truncated) — plus, for a quota
    exhaustion, the named condition in front of it so the log says what to do
    instead of `Bad Request`, which reads as a code defect and is not one."""
    detail = f"Linear API returned {code} from {API}"
    # A search refused as too fast (DRE-7613) is read FIRST, and it does not
    # arm the stop: the hour is not spent, and the next request is not this
    # search.
    speed = search_too_fast_condition(body)
    if speed:
        return LinearSearchTooFast(
            f"{detail}: {speed} — body: {body[:BODY_CHARS]!r}; {_budget_part()}"
        )
    condition = rate_limit_condition(body)
    if condition:
        _arm_rate_limit_stop(condition)
        return LinearRateLimited(
            f"{detail}: {condition} — body: {body[:BODY_CHARS]!r}; {_budget_part()}"
        )
    # The comment cap arrives as a 400 on the wire too (DRE-3343), and it does
    # NOT arm the stop: a full thread is a fact about one issue, and refusing
    # the next card's receipt for it would be a reason that is not true of it.
    cap = comment_cap_condition(body)
    if cap:
        return CommentCapReached(f"{detail}: {cap} — body: {body[:BODY_CHARS]!r}")
    # A body refused for size, as a 413 or a 400 naming a maximum length
    # (DRE-8818). It arms no stop either: it is a fact about one body.
    if is_size_refusal(body, code):
        return _too_long(detail, body, f"body: {body[:BODY_CHARS]!r}")
    return LinearError(f"{detail}: {body[:BODY_CHARS]!r}")


# ── The budget ledger (DRE-3202) ────────────────────────────────────────────
# The workspace quota is 2,500 requests per hour, shared by EVERY run in the
# fleet. On 2026-09-05 it ran dry twice and nothing could say which run spent
# it — each process knew only that its own call had failed. Linear answers
# every call with the two headers below, so this seam keeps the first and last
# `remaining` it saw, counts the requests it sent, and prints ONE line at exit.
# check_linear_budget.py adds those lines up across the fleet's run logs.
#
# The line is printed to STDERR, deliberately. `children`, `count-comments`,
# `find-open`, `description` and `children-detail` are read through `$(...)`
# and `> file` by the workflows; a trailer on stdout would corrupt a parsed
# answer. `gh run view --log` shows both streams, so the reader is unaffected.
_REMAINING_HEADER = "x-ratelimit-requests-remaining"
_RESET_HEADER = "x-ratelimit-requests-reset"  # epoch milliseconds
# The bucket's size (DRE-5589): 2,500 on a user's API key, 5,000 on an OAuth
# app's token — the one reading that says which bucket answered.
_LIMIT_HEADER = "x-ratelimit-requests-limit"
_PT = ZoneInfo("America/Los_Angeles")

# Process state: one process is one run. Reset only by tests (conftest).
_budget: dict = {}


def _reset_budget_state() -> None:
    """Fresh ledger: no headers seen, no calls sent, the stop disarmed."""
    _budget.clear()
    _budget.update(
        calls=0,  # requests actually sent (a retry counts: it spends quota)
        first=None,  # first `remaining` seen
        last=None,  # last `remaining` seen
        reset_ms=None,  # last reset epoch seen, ms
        refilled=False,  # `remaining` rose at some point mid-run (DRE-3224)
        refused_after=None,  # calls sent before the FIRST refusal; None = never refused
        stopped_after=None,  # calls sent before the stop now armed; None = disarmed
        lifted=0,  # times the stop was lifted (DRE-8616) — never resets the count
        condition=None,  # the named condition the stop was armed with
        reported=False,  # the exit line was printed
        limit=None,  # last bucket size seen (DRE-5589)
        fell_back=False,  # a refused key moved this process onto the fleet key
        # requests charged to a bucket this process has LEFT (a fallback);
        # the remainder of `calls` is the current bucket's (Stage 2 item 28)
        calls_by_bucket={},
        expiry_unreadable_said=False,  # an unreadable published expiry was named
        # reads sent on the current bucket, by (site, caller) (DRE-8897), and
        # those charged to a bucket this process has LEFT, as calls_by_bucket
        reads={},
        reads_by_bucket={},
        # The rate-limit headers of the LAST response, whole (DRE-8616): a
        # header that response did not carry is None here, never the one an
        # earlier response sent. `call` is the request that answered.
        reading={"remaining": None, "limit": None, "reset_ms": None, "call": 0},
        # Who each bucket's key is, read once outside a pass (DRE-8898).
        viewers={},
        # The job's own-write record off a runner, where there is no
        # RUNNER_TEMP to keep it in (DRE-8898).
        own_writes=[],
        # What `_say_once` has said.
        said=set(),
    )


_reset_budget_state()


def _int_header(headers, name: str) -> int | None:
    """One header as an int, or None. `headers` is an HTTPMessage on a real
    response, a dict on a fake, or absent on an older stand-in — telemetry
    must never fail a healthy call, so every shape degrades to None."""
    try:
        value = headers.get(name) if headers is not None else None
        return int(str(value).strip()) if value not in (None, "") else None
    except (AttributeError, TypeError, ValueError):
        return None


def _note_response_headers(headers) -> None:
    """Record the two budget headers off a response — success OR error: the
    RATELIMITED 400 is the response that carries `remaining=0`."""
    remaining = _int_header(headers, _REMAINING_HEADER)
    reset_ms = _int_header(headers, _RESET_HEADER)
    limit = _int_header(headers, _LIMIT_HEADER)
    _budget["reading"] = {"remaining": remaining, "limit": limit, "reset_ms": reset_ms,
                          "call": _budget["calls"]}
    if limit is not None:
        _budget["limit"] = limit
    if remaining is not None:
        if _budget["first"] is None:
            _budget["first"] = remaining
        elif remaining > _budget["last"]:
            # A leaky bucket refills WHILE a long sweep runs, so a reading
            # above the previous one is ordinary — noted, never a roll. Seen
            # live (DRE-3224): 1675 → 1605 printed `window rolled` because
            # one mid-run reading sat above the one before it. Whether the
            # window rolled is decided at the END, on last vs first.
            _budget["refilled"] = True
        _budget["last"] = remaining
    if reset_ms is not None:
        # Kept for the clock only. Linear documents a leaky bucket and does
        # not promise this value holds still within a window, so a moving
        # reset is NOT read as a roll — that would blank every multi-call run.
        _budget["reset_ms"] = reset_ms


def _reset_clock() -> str:
    """The window's reset as `HH:MM` in Pacific Time — the only clock a reader
    of these logs uses (`unknown` when Linear did not say)."""
    reset_ms = _budget["reset_ms"]
    if reset_ms is None:
        return "unknown"
    return datetime.fromtimestamp(reset_ms / 1000, _PT).strftime("%H:%M")


def _arm_rate_limit_stop(condition: str) -> None:
    """The first RATELIMITED arms the stop: every later `gql` in this process
    raises without sending. Idempotent — the count is the calls BEFORE the
    first limit, and a second arming must not move it.

    `refused_after` is the process's FIRST refusal and is never cleared: the
    budget line, the sweep and the read door read it as "this process was
    refused". The stop itself is `stopped_after`, which only
    `lift_rate_limit_stop` clears (DRE-8616) — so a lifted stop that is armed
    again says when it was armed again, and the first refusal still stands."""
    if _budget["stopped_after"] is None:
        _budget["stopped_after"] = _budget["calls"]
        _budget["condition"] = condition
    if _budget["refused_after"] is None:
        _budget["refused_after"] = _budget["calls"]


def rate_reading() -> dict:
    """The rate-limit headers of the last response this process received, as
    `_note_response_headers` recorded them (DRE-8616):

        {"remaining": int|None, "limit": int|None, "reset_ms": int|None, "call": int}

    A RATELIMITED answer is a response too, so its headers are here when
    Linear sent them. `call` is `requests_made()` as it stood when that
    response arrived: a caller comparing it with the count before its own
    request knows whether these headers are its answer's. A copy — nothing
    outside this module reads or writes `_budget`."""
    return dict(_budget["reading"])


def lift_rate_limit_stop(why: str) -> bool:
    """Disarm the stop, so the next `gql` is sent (DRE-8616). False when no
    stop was armed, and then nothing is said.

    The stop is right for every caller that would ask again at once. ONE
    caller has already backed off: `planner_allowance.wait` sleeps to the
    next `wait_minutes` boundary before it reads again, and lifts the stop
    then, and only then — a test fails on any other caller under `scripts/`.
    `requests_made()` is untouched, and the budget line still says
    `refused after <n> calls` for the FIRST refusal, with `stop lifted <k>×`
    after it, so the fleet's budget log still shows the refusal."""
    if _budget["stopped_after"] is None:
        return False
    _budget["stopped_after"] = None
    _budget["lifted"] += 1
    why = " ".join(str(why).split())
    print(f"linear-stop: lifted after {_budget['calls']} calls ({why})",
          file=sys.stderr, flush=True)
    return True


def _refusal() -> LinearRateLimited:
    """The no-request refusal. Keeps the endpoint and the named condition on
    ONE line: medic_classify.is_linear_rate_limited() needs both there to file
    the run as a back-off instead of retrying into the exhausted quota.

    It ends by naming WHOSE budget was spent (DRE-3321) — appended after the
    clock, so the host and the fingerprint stay exactly where the medic reads
    them."""
    return LinearRateLimited(
        f"linear error from {API}: {_budget['condition']} — refused after "
        f"{_budget['stopped_after']} calls, no request sent; window resets "
        f"{_reset_clock()} PT; {_budget_part()}"
    )


def budget_line() -> str:
    """The one line that says what this process spent of WHOSE Linear hour:

        linear-budget: <first> → <last> (spent <N> this run; window resets <HH:MM> PT; limit <L>; budget: <bucket>)

    N is first − last, never negative. A run that ENDS above where it started
    (last > first) says `window rolled` instead of a number — that and
    nothing else is a roll (DRE-3224). A run in which `remaining` rose at
    some point but still ended lower reports the number, an honest lower
    bound, with `(refilled mid-run)` appended. After a RATELIMITED it also
    carries `refused after <N> calls`. Never a key, never a URL.

    The budget owner is the LAST part and it is on every one of these lines,
    the headerless one included (DRE-3321): three non-human users mean three
    hourly budgets, and a spend nobody can attribute is the thing this line
    exists to end. Everything before it keeps its place, so
    `check_linear_budget.py` reads `spent N` / `window rolled` unchanged.

    The owner is the BUCKET (DRE-5589): `planner-oauth` while a planner spends
    the OAuth token's own hour, the identity otherwise. `limit <L>` sits just
    before it when Linear sent the bucket's size — 5,000 on that token, 2,500
    on a key."""
    first, last = _budget["first"], _budget["last"]
    if first is None or last is None:
        return f"linear-budget: unknown (no rate-limit headers seen; {_budget_part()})"
    if last > first:
        spent = "window rolled"
    else:
        spent = f"spent {first - last} this run"
        if _budget["refilled"]:
            spent += " (refilled mid-run)"
    parts = [spent, f"window resets {_reset_clock()} PT"]
    if _budget["refused_after"] is not None:
        parts.append(f"refused after {_budget['refused_after']} calls")
        if _budget["lifted"]:
            parts.append(f"stop lifted {_budget['lifted']}×")
    if _budget["limit"] is not None:
        parts.append(f"limit {_budget['limit']}")
    # LAST, always: every other part keeps the place it has always had, so the
    # readers that parse this line (check_linear_budget.py) are untouched.
    parts.append(_budget_part())
    return f"linear-budget: {first} → {last} ({'; '.join(parts)})"


def requests_made() -> int:
    """How many Linear requests this process has sent so far (DRE-3639).

    The count `gql` already keeps above, read out — NOT a second ledger. The
    `linear-budget:` line at exit is computed from the same number, so the two
    can never disagree about the same hour, and nothing here resets it: a
    reader able to zero the count would be able to make a pass's whole spend
    disappear from the fleet's log.

    A caller measuring one PHASE takes the difference between two readings
    (`reconcile.SweepSpend`) — the same arithmetic the budget line does over
    the whole run, at the granularity a cut can be seen in.
    """
    return _budget["calls"]


#: This process's name on its calls lines — made once, on first use.
_PROCESS: dict = {}
_UNSAFE_TOKEN_CHARS = re.compile(r"[^A-Za-z0-9_.-]")


def process_token() -> str:
    """`<pid>@<step>-<nonce>`: which process printed a calls line, so a reader
    that meets the same line twice — a step that `cat`s a log the process
    already printed — counts it once (Stage 2 item 28, K2).

    The step is GitHub's `GITHUB_ACTION` (`local` off a runner), reduced to
    `[A-Za-z0-9_.-]`: it is an environment string, and these lines are parsed
    one line at a time. The nonce keeps apart two runners that hand out the
    same pid. Never a key, never a URL."""
    if "token" not in _PROCESS:
        step = _UNSAFE_TOKEN_CHARS.sub("", os.environ.get("GITHUB_ACTION") or "") or "local"
        _PROCESS["token"] = f"{os.getpid()}@{step[:64]}-{os.urandom(3).hex()}"
    return _PROCESS["token"]


def calls_lines() -> list[str]:
    """The lines that say how many Linear requests THIS process sent, one per
    bucket it spent:

        linear-calls: <N> request(s) this run (process: <token>; budget: <bucket>)

    N is the process's own count, exact — a retry and a RATELIMITED answer
    included, a refusal sent without a request not; the Ns add up to
    `requests_made()`. The budget line's `spent N` is a difference between two
    readings of a SHARED bucket, so a run that overlaps another is charged the
    other's requests, and a run that saw no headers is `unknown`; nobody
    else's requests are in this number (Stage 2 #11). `check_linear_budget.py`
    prefers it.

    One line per bucket (Stage 2 item 28, K5): a planner whose token was
    refused mid-run sent everything up to and including the refused request
    on `planner-oauth`, and the rest on the fleet key — each is charged its
    own. A process that never fell back prints one line.

    The reads among those requests are counted again apart, by who asked for
    them, on the `linear-read:` lines `read_lines` composes (DRE-8897) —
    printed after these, charged to the same buckets, and changing nothing
    here."""
    token = process_token()
    charged = dict(_budget["calls_by_bucket"])
    rest = _budget["calls"] - sum(charged.values())
    if rest or not charged:
        bucket = spending_bucket()
        charged[bucket] = charged.get(bucket, 0) + rest
    return [
        f"linear-calls: {n} request(s) this run (process: {token}; budget: {bucket})"
        for bucket, n in charged.items()
    ]


# ── Every read, named by who asked for it (DRE-8897) ────────────────────────
# The calls lines mix reads and writes, and the read door's own exit line names
# no bucket and no process, so nothing could tell a read moved onto the door
# from one that stayed on Linear. `gql` counts each request that is not a
# mutation by two names read off the stack: the SITE, the nearest frame
# outside this file — the place in the calling code that asked — and the
# CALLER, the frame just outside the outermost `gql`/`gql_paged` — the function
# that sent the query. Both, because most of the reads worth moving live in
# this file and run as `linear_ops.py <command>` from bash, where no frame
# outside it exists, and because one script line can ask for two different
# reads. `check_linear_budget.py` adds the lines up per reader.
#
# The tags are values in parentheses, deliberately: `pipeline_act.problems()`
# reads every `*_TAG = "…"` in this file as an act the registry must declare,
# and these are log lines a proof run reads (`config/proof-reach.json`), not
# acts.
READ_TAG = ("linear-read:")
DOOR_TAG = ("linear-door:")

_THIS_FILE = os.path.basename(__file__)
_SENDERS = frozenset({"gql", "gql_paged"})
# A name lands on a line parsed one field at a time: nothing in it may end
# the field or open a quote.
_UNSAFE_NAME_CHARS = re.compile(r"[^\w.<>-]")
# The interpreter's own library, where a frame is never the calling code: a
# `with` block's `contextlib`, the `runpy` that starts a script, a thread's
# `threading`. Installed packages under it are not the library.
_STDLIB_DIRS = tuple(
    {os.path.join(os.path.realpath(p), "") for p in (
        sysconfig.get_paths().get("stdlib"), sysconfig.get_paths().get("platstdlib"))
     if p}
)


_LIBRARY_FILES: dict[str, bool] = {}


def _library_frame(frame) -> bool:
    """Whether `frame` runs in the interpreter's own library — decided once
    per file, since every read walks the whole stack."""
    path = frame.f_code.co_filename
    if path not in _LIBRARY_FILES:
        real = os.path.realpath(path)
        _LIBRARY_FILES[path] = path.startswith("<frozen ") or (
            real.startswith(_STDLIB_DIRS)
            and not any(part in real for part in ("site-packages", "dist-packages")))
    return _LIBRARY_FILES[path]


def _frame_name(frame) -> str:
    """`<module>.<function>`, the module being the file's basename."""
    module = os.path.splitext(os.path.basename(frame.f_code.co_filename))[0]
    return _UNSAFE_NAME_CHARS.sub("_", f"{module}.{frame.f_code.co_name}")


def _command_site() -> str:
    """`linear_ops.<command>`, the command exactly as typed on the command
    line: the site of a read when this file is the process."""
    command = sys.argv[1] if len(sys.argv) > 1 else "-"
    return _UNSAFE_NAME_CHARS.sub("_", f"{os.path.splitext(_THIS_FILE)[0]}.{command}")


def _read_names(frame) -> tuple[str, str]:
    """`(site, caller)` for a read sent from inside `frame`, walking out.

    The site is the nearest frame whose file is not this one. A frame of this
    file running as `__main__` is the process itself — `linear_ops.py
    <command>` — and nothing past it is calling code, so there, or at the end
    of the stack, the site is the command. The caller is the frame just
    outside the outermost `gql`/`gql_paged` frame of this file. Frames of the
    interpreter's own library are passed over for both."""
    frames = []
    while frame is not None:
        if not _library_frame(frame):
            frames.append(frame)
        frame = frame.f_back
    site = None
    for f in frames:
        if os.path.basename(f.f_code.co_filename) != _THIS_FILE:
            site = _frame_name(f)
            break
        if f.f_globals.get("__name__") == "__main__":
            break
    site = site or _command_site()
    outermost = max((i for i, f in enumerate(frames)
                     if f.f_code.co_name in _SENDERS
                     and os.path.basename(f.f_code.co_filename) == _THIS_FILE),
                    default=None)
    if outermost is None or outermost + 1 >= len(frames):
        return site, site
    return site, _frame_name(frames[outermost + 1])


def _names_of_this_read(frame) -> tuple[str, str]:
    """`_read_names`, or `("-", "-")` when the stack cannot be read: a count
    must never fail the read it counts."""
    try:
        return _read_names(frame)
    except Exception:
        return "-", "-"


def _reader() -> str:
    """`<workflow> / <job> / <script>` — the value `bureau_read._reader` puts
    on `read-fallback:` lines, composed here rather than borrowed from the
    door's private helper, so the two lines can be joined on it."""
    workflow = os.environ.get("GITHUB_WORKFLOW") or "local"
    job = os.environ.get("GITHUB_JOB") or "-"
    script = os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else "-"
    return f"{workflow} / {job} / {script}"


def read_lines() -> list[str]:
    """One line per (site, caller, bucket) this process read on, largest
    count first:

        linear-read: reader="<workflow> / <job> / <script>" site=<module>.<function> count=<n> budget=<bucket> process=<token> caller=<module>.<function>

    `count` is the reads sent, a retry included, each page of a `gql_paged`
    one; the bucket is the one `calls_lines` charged that request. A process
    that sent no read prints none."""
    charged = {bucket: dict(reads) for bucket, reads in _budget["reads_by_bucket"].items()}
    if _budget["reads"]:
        current = charged.setdefault(spending_bucket(), {})
        for key, n in _budget["reads"].items():
            current[key] = current.get(key, 0) + n
    rows = [(n, site, caller, bucket)
            for bucket, reads in charged.items() for (site, caller), n in reads.items()]
    rows.sort(key=lambda r: (-r[0], r[1], r[2], r[3]))
    reader, token = _reader(), process_token()
    return [
        f'{READ_TAG} reader="{reader}" site={site} count={n} budget={bucket} '
        f"process={token} caller={caller}"
        for n, site, caller, bucket in rows
    ]


def _door_on():
    """The read door's module when this process imported it and its mode was
    read as `on`, else None. Its recorded mode is read, never `mode()`: that
    reads the environment and prints a line the first time, and an exit hook
    must not be the first to ask."""
    door = sys.modules.get("bureau_read")
    state = getattr(door, "_state", None)
    if not isinstance(state, dict) or state.get("mode") != "on":
        return None
    return door


def door_line() -> str | None:
    """The door's answers on the key they were made under, or None when the
    door was not on in this process:

        linear-door: reader="<workflow> / <job> / <script>" served=<n> fallbacks=<read>/<reason>:<n>[,...] budget=<bucket> process=<token>

    `served` is `bureau_read.served()`; `fallbacks` groups
    `bureau_read.fallbacks()` by read and reason, sorted, or is `-`; the
    bucket is the one this process is spending at exit."""
    door = _door_on()
    if door is None:
        return None
    grouped: dict[str, int] = {}
    for _reader_name, read, reason in door.fallbacks():
        key = f"{read}/{reason}"
        grouped[key] = grouped.get(key, 0) + 1
    fallbacks = ",".join(f"{key}:{n}" for key, n in sorted(
        grouped.items(), key=lambda kv: tuple(kv[0].split("/", 1)))) or "-"
    return (f'{DOOR_TAG} reader="{_reader()}" served={door.served()} '
            f"fallbacks={fallbacks} budget={spending_bucket()} process={process_token()}")


def _report_budget_at_exit() -> None:
    """Print the budget line, the calls lines, the `linear-read:` lines and the
    `linear-door:` line ONCE, on stderr. Registered with atexit, and run by
    the SIGTERM handler below. A process that never touched Linear prints
    only the door line, and that only when its read door was on; one that did
    neither says nothing. Each is composed on its own, so a failure composing
    one can never cost the others. Each is also copied to
    `BUREAU_READ_LINES_FILE` when it is set (`bureau_read.copy_to_lines_file`,
    DRE-9168), which never raises."""
    if _budget["reported"]:
        return
    try:
        door = door_line()
    except Exception:  # pragma: no cover — telemetry must never fail an exit
        door = None
    if not _budget["calls"]:
        if door is not None:
            _budget["reported"] = True
            try:
                print(door, file=sys.stderr, flush=True)
            except Exception:  # pragma: no cover
                pass
            bureau_read.copy_to_lines_file(door)
        return
    _budget["reported"] = True
    try:
        lines = [budget_line()]
    except Exception:  # pragma: no cover — telemetry must never fail an exit
        lines = []
    try:
        lines += calls_lines()
    except Exception:  # pragma: no cover
        pass
    try:
        lines += read_lines()
    except Exception:  # pragma: no cover
        pass
    if door is not None:
        lines.append(door)
    for line in lines:
        try:
            print(line, file=sys.stderr, flush=True)
        except Exception:  # pragma: no cover
            pass
        bureau_read.copy_to_lines_file(line)


atexit.register(_report_budget_at_exit)


# ── A killed process still reports (Stage 2 item 28, K3) ────────────────────
# GitHub cancels a step, and ends one at its timeout, with SIGINT and then
# SIGTERM. SIGINT is a KeyboardInterrupt and runs atexit; Python's default
# SIGTERM ends the process WITHOUT it — so the run worth measuring most, the
# one that hit its clock, printed no spend at all. The handler prints the
# lines, then hands the signal on: to a handler the script had already set,
# or back to the default, re-raised so the process still dies BY the signal
# and the runner sees a kill, never a clean exit. A script that sets its own
# handler AFTER importing this module replaces this one; that is its call.
_previous_sigterm: dict = {}


def _on_sigterm(signum, frame) -> None:
    _report_budget_at_exit()
    previous = _previous_sigterm.get("handler")
    if callable(previous):
        previous(signum, frame)
        return
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    os.kill(os.getpid(), signal.SIGTERM)


def _install_sigterm_report() -> None:
    """Idempotent — a reload re-runs this in the same module namespace, and
    the handler already there reads that namespace. Leaves an IGNORED SIGTERM
    ignored, and does nothing off the main thread, where Python refuses a
    handler."""
    try:
        current = signal.getsignal(signal.SIGTERM)
        if current == signal.SIG_IGN or (
            getattr(current, "__module__", None) == __name__
            and getattr(current, "__name__", None) == "_on_sigterm"
        ):
            return
        _previous_sigterm["handler"] = current
        signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError, AttributeError):  # pragma: no cover
        pass


_install_sigterm_report()


# The one-shot retry (DRE-3087). A sweep is dozens of calls through this seam,
# and on 2026-09-04 two of them died on ONE lost socket each — a connection
# reset during a TLS handshake, a read timeout — while the next sweep passed.
# A second attempt is what tells a hiccup from an outage, so we take exactly
# one: enough for the fault that heals itself, never enough to hammer a peer
# that is genuinely down.
_MAX_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = 1.0

# The statuses a second attempt can actually fix: a gateway that was not there
# for one request. NOT 500 (Linear's own code path failing) and above all not
# any 4xx — Linear answers quota exhaustion with a 400 on the wire (DRE-2923),
# so retrying a 4xx spends the request that proves there are none left.
_RETRYABLE_STATUSES = frozenset({502, 503, 504})


def is_transient(exc: BaseException) -> bool:
    """True when `exc` is a network fault a single retry can plausibly clear.

    The two shapes from the incident arrive either bare — `urlopen` lets the
    socket's own `ConnectionResetError` / `TimeoutError` through on a read —
    or wrapped in a `URLError`, which is what a failed TLS handshake looks
    like. A `URLError` whose reason is a plain string ("unknown url type") is a
    programming error wearing a network error's type: never retried.
    """
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in _RETRYABLE_STATUSES
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        return isinstance(reason, BaseException) and is_transient(reason)
    return isinstance(exc, (ConnectionResetError, TimeoutError))


def _note_transient(exc: BaseException) -> None:
    """One line, so a sweep that needed the retry says so. Without it the only
    evidence of a fault is a run that took a second longer than usual."""
    print(f"transient network fault, retried once: {exc}", file=sys.stderr)


def _error_body(exc: urllib.error.HTTPError) -> str:
    """The response body off a raised HTTPError. Reading it can itself fail
    (a truncated response, an already-consumed stream) — an unreadable body
    must not replace the status we DO have with a traceback."""
    try:
        return exc.read().decode("utf-8", "replace")
    except Exception:  # pragma: no cover - defensive
        return "<body unreadable>"


#: Where the OPERATOR's key lives (DRE-4455) — the operator-tools user, with its
#: own Linear budget. Never the fleet's key: in a workflow `LINEAR_API_KEY` is
#: always set to that, and `api_key` refuses to fall back there at all.
OPERATOR_KEY_SECRET = "bureau/operator-tools/linear-api-key"
OPERATOR_KEY_REGION = "us-west-2"
_secrets_run = subprocess.run
#: The fetched key, once per process — a read is an `aws` process and `gql`
#: asks on every request. The next command reads fresh, so a rotation lands.
_operator_key: dict[str, str] = {}


def api_key(*, env=None, run=None) -> str:
    """The Linear key: `LINEAR_API_KEY`, else — outside CI only — Secrets Manager.

    On the operator's machine a missing key used to mean copying it out of a
    `.env` that went stale on rotation, and that an assistant session is
    refused permission to read. So outside GitHub Actions it is read from
    `OPERATOR_KEY_SECRET`, never printed or cached past this process.

    Inside GitHub Actions a missing key is the same `KeyError` it always was:
    there the key is the fleet's, and borrowing the operator's would sign fleet
    work as the wrong user and spend the wrong budget (DRE-3168). agent-bureau's
    `scripts/linear_key.py` resolves the same way (DRE-4454); change both.
    """
    env = os.environ if env is None else env
    key = env.get("LINEAR_API_KEY")
    if key and _budget["fell_back"]:
        # A refused planner token moved this process onto the fleet key
        # (DRE-5589); every later call goes there.
        return env.get(FALLBACK_ENV) or key
    if key:
        return key
    if env.get("GITHUB_ACTIONS") == "true":
        raise KeyError("LINEAR_API_KEY")
    if "key" in _operator_key:
        return _operator_key["key"]
    aws_env = {**env, "AWS_PROFILE": env.get("AWS_PROFILE") or "dreadnought"}
    try:
        out = (run or _secrets_run)(  # nosec B603 B607 - fixed argv, no shell
            ["aws", "secretsmanager", "get-secret-value",
             "--secret-id", OPERATOR_KEY_SECRET, "--region", OPERATOR_KEY_REGION,
             "--query", "SecretString", "--output", "text"],
            capture_output=True, text=True, timeout=30, env=aws_env, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            f"no LINEAR_API_KEY, and could not run aws to read {OPERATOR_KEY_SECRET}: {exc}"
        ) from None
    if out.returncode != 0:
        raise RuntimeError(
            f"no LINEAR_API_KEY, and reading {OPERATOR_KEY_SECRET} failed "
            f"(AWS_PROFILE={aws_env['AWS_PROFILE']}): {out.stderr.strip()[:400]}"
        )
    key = out.stdout.strip()
    if not key:
        raise RuntimeError(f"{OPERATOR_KEY_SECRET} is empty — nothing to send to Linear.")
    _operator_key["key"] = key
    return key


#: The read-only switch (DRE-7285). Exactly `1` turns it on; unset, empty or
#: any other value changes nothing. The proof shadow (DRE-7286) sets it on its
#: agent step.
READ_ONLY_ENV = "BUREAU_LINEAR_READ_ONLY"

_GRAPHQL_NAME = re.compile(r"[_A-Za-z][_0-9A-Za-z]*")
# GraphQL ends a line at `\n`, `\r\n` or a lone `\r`: a comment or a string
# that stopped only at `\n` would swallow a mutation after a lone `\r`.
_GRAPHQL_LINE_END = re.compile(r"[\r\n]")


def _mutation_field(document: str) -> str | None:
    """The first field of the document's first `mutation` operation, `""`
    when it opens a mutation whose field could not be read, or None when no
    operation in it is a mutation.

    Read the way GraphQL reads a document, not by its first characters: a
    byte-order mark, whitespace, commas and `#` comments are ignored, string
    and block-string literals are skipped, and only the keyword that opens a
    definition at the top level counts. So a field named `mutation` inside a
    query, or the word in a comment or a string, is not a write, while a named
    mutation, an aliased field, or a mutation after a fragment or a query is.

    It is a best-effort reader of GraphQL, not a parser and not a proof: a
    document it cannot read as a mutation is sent. Its cases are the ones in
    `tests/test_linear_read_only.py`.
    """
    depth = parens = 0
    at_definition = True
    in_mutation = expect_field = False
    i, n = 0, len(document)
    while i < n:
        c = document[i]
        if c == "#":
            end = _GRAPHQL_LINE_END.search(document, i)
            i = n if end is None else end.end()
            continue
        if c == '"':
            if document.startswith('"""', i):
                j = i + 3
                while True:
                    end = document.find('"""', j)
                    if end < 0:
                        i = n
                        break
                    if document[end - 1] != "\\":
                        i = end + 3
                        break
                    j = end + 3
                continue
            j = i + 1
            while j < n and document[j] not in '"\r\n':
                escaped = document[j] == "\\" and document[j + 1:j + 2] not in ("\r", "\n")
                j += 2 if escaped else 1
            i = j + 1
            continue
        if c == "(":
            parens += 1
        elif c == ")":
            parens = max(parens - 1, 0)
        elif parens:
            pass  # argument values: an object literal's braces are not a selection
        elif c == "{":
            if depth == 0:
                expect_field = in_mutation
                at_definition = False
            depth += 1
        elif c == "}":
            depth = max(depth - 1, 0)
            if depth == 0:
                at_definition = True
                in_mutation = expect_field = False
        else:
            word = _GRAPHQL_NAME.match(document, i)
            if word:
                name = word.group()
                i = word.end()
                if depth == 0 and at_definition:
                    at_definition = False
                    in_mutation = name == "mutation"
                elif depth == 1 and expect_field:
                    rest = document[i:].lstrip(" \t\r\n,﻿")
                    if not rest.startswith(":"):
                        return name  # an alias is followed by `:`; the field is next
                continue
        i += 1
    return "" if in_mutation else None


def _refuse_a_write_when_read_only(query: str) -> None:
    """Refuse a write when `BUREAU_LINEAR_READ_ONLY` is exactly `1` (DRE-7285).

    With the switch on, a document whose operation is a `mutation` raises
    `LinearError` before `_send` is called: no request goes out and none is
    counted against the run's budget. One stderr line opening
    `linear-read-only: refused` names the mutation's first field. A query goes
    out exactly as it does today, and with the variable unset, empty or any
    other value nothing changes. `gql_paged` reaches this through `gql`.

    WHAT THIS DOES NOT GUARD, stated plainly: it guards requests sent through
    `gql()` and nothing else — `linear_ops.py` and `spoken_thread.py`, the
    Linear commands the proof brief gives an agent. A step that holds
    `LINEAR_API_KEY` and can run a shell could send a write straight to
    Linear's API with the same key, with `curl` or any other HTTP client, and
    this check does not see that request at all. Linear offers no read-only
    key scope, so the key stays in the step for its reads; the shadow's
    instructions (DRE-7286) and the proof card's read of every shadowed
    card's comments (DRE-7293) cover what this cannot.
    """
    if os.environ.get(READ_ONLY_ENV) != "1":
        return
    field = _mutation_field(query)
    if field is None:
        return
    field = field or "?"
    print(
        f"linear-read-only: refused {field} — {READ_ONLY_ENV}=1, so this "
        "process sends no Linear write; nothing was sent",
        file=sys.stderr,
    )
    raise LinearError(
        f"linear-read-only: {field} is a write and {READ_ONLY_ENV}=1 — not sent"
    )


def gql(query: str, variables: dict | None = None, *, landed=None) -> dict:
    # `landed` is a create's look (DRE-6839): see `_send`. A read or an update
    # passes none, and goes exactly as it always has.
    #
    # The read-only switch comes first (DRE-7285): a refused write is never
    # sent, never counted, and never spends a fallback or a retry.
    _refuse_a_write_when_read_only(query)
    # Stop at the first RATELIMITED (DRE-3202): a rate-limited process asks
    # nothing more. Every further request would spend the quota that proves
    # there is none left, against a window that is the whole fleet's.
    # Linear's search-speed refusal does NOT arm it (DRE-7613): it raises
    # `LinearSearchTooFast`, a fact about searching that fast, not about the
    # hour, so the next request is still sent — every other RATELIMITED arms
    # it exactly as before.
    if _budget["stopped_after"] is not None:
        raise _refusal()
    # A token the console has already said is dead is never sent (review item
    # 30): every agent call is its own process, so without this each one would
    # spend a 401 first for as long as the console stays down.
    _skip_a_known_dead_token()
    payload = json.dumps({"query": query, "variables": variables or {}}).encode()
    # A request that is not a mutation is a read, counted by who asked for it
    # (DRE-8897) — a write is read the way the read-only switch reads one.
    read = None if _mutation_field(query) is not None else _names_of_this_read(sys._getframe())
    try:
        out = _send(payload, landed, read)
    except _KeyRefused as refused:
        # A dead planner token (DRE-5589): `||` in plan.yml falls back only on
        # an EMPTY secret, and the console never un-publishes a token it could
        # not keep alive. This one request goes again on the fleet key, once.
        _fall_back(refused.why)
        out = _send(payload, landed, read)
    if out.get("errors"):
        errors = json.dumps(out["errors"])
        # The search-speed refusal, same two shapes (DRE-7613): its own type,
        # and no stop armed.
        speed = search_too_fast_condition(errors)
        if speed:
            raise LinearSearchTooFast(
                f"linear error from {API}: {speed} — "
                f"{errors[:BODY_CHARS]}; {_budget_part()}"
            )
        condition = rate_limit_condition(errors)
        if condition:
            # A quota exhaustion can also arrive as a 200 with an errors
            # payload. Same condition, same type: the classification lives with
            # the body, not with the status.
            #
            # The ENDPOINT belongs on this line too, not just on `_api_error`'s.
            # medic_classify.is_linear_rate_limited() requires the host and the
            # fingerprint on the SAME line — deliberately, so prose that merely
            # quotes a RATELIMITED payload does not classify. A message that
            # names the condition but not the host reads as `normal` to the
            # medic, which then retries and diagnoses into the exhausted quota:
            # the DRE-1921 loop this card exists to stop.
            _arm_rate_limit_stop(condition)
            raise LinearRateLimited(
                f"linear error from {API}: {condition} — "
                f"{errors[:BODY_CHARS]}; {_budget_part()}"
            )
        # The comment cap, same two shapes and the same rule (DRE-3343): the
        # classification lives with the body, not with the status. Named on
        # the line so `cmd_comment`'s degrade — and a human reading the log —
        # sees the condition rather than a quoted vendor sentence.
        cap = comment_cap_condition(errors)
        if cap:
            raise CommentCapReached(
                f"linear error from {API}: {cap} — {errors[:BODY_CHARS]}"
            )
        # A body refused for size, same two shapes (DRE-8818): its own type,
        # so `cmd_comment` can post it in parts, and the refusal still named.
        if is_size_refusal(errors):
            raise _too_long(f"linear error from {API}", errors, str(out["errors"]))
        raise LinearError(f"linear error from {API}: {out['errors']}")
    return out["data"]


#: The creates that keep the blind retry (DRE-6839): sent a second time on a
#: transient fault with no look first. Every other `…Create` mutation in
#: `scripts/*.py` is sent with `landed`, and
#: `tests/test_linear_ops_create_once.py` fails on one that is neither — so the
#: next creating call cannot be added without choosing.
BLIND_RETRY_CREATES = {
    "issueLabelCreate": "a team label is looked up by name before it is made, "
                        "and what a second create of one name does was not tested",
    "issueRelationCreate": "a relation joins two cards that already exist, and "
                           "what Linear does with a repeated pair was not tested",
    "releaseNoteCreate": "the train reads the release's notes and updates one that "
                         "exists, and a repeated note was not tested",
}


def _look_before_resending(landed):
    """What the first attempt of a create made, asked of its `landed` look,
    or None when there is no look or it found nothing. A look that raises is
    raised: nothing can tell then whether the first attempt landed."""
    if landed is None:
        return None
    found = landed()
    if found is None:
        print("create: the first attempt made nothing; sent again", file=sys.stderr)
        return None
    print(f"create: the first attempt landed as {_landed_as(found)}; not sent again",
          file=sys.stderr)
    return found


def _landed_as(found: dict) -> str:
    """The thing a look found, named for the stderr line: the card's
    identifier, else the node's id, else the mutation and when it was made."""
    for field, answer in found.items():
        for node in (answer or {}).values():
            if isinstance(node, dict):
                name = node.get("identifier") or node.get("id")
                return name or f"{field} at {node.get('createdAt') or '?'}"
        return field
    return "?"


def _send(payload: bytes, landed=None, read: tuple[str, str] | None = None) -> dict:
    """One request through the one-shot transient retry (DRE-3087), answered
    as parsed JSON. Raises `_KeyRefused` when the key itself was refused and
    there is a different key to fall back to; every other failure raises
    exactly as it always has. `read` is the `(site, caller)` a read is
    counted under each time it is sent (DRE-8897), None for a write.

    A CREATE IS NEVER SENT TWICE BLIND (DRE-6839). This seam is handed bytes
    and cannot tell a read from a create, and a read sent twice is harmless
    while a create sent twice makes a second thing: on 2026-10-10 one
    `oneoff` made DRE-6795 and DRE-6796. A bare `TimeoutError` is a fault
    while waiting for the answer, so the request had been sent in full and
    Linear had taken it. So a create passes `landed`: a function of no
    arguments that answers what the first attempt made, in the shape of the
    mutation's own answer, or None. After a transient fault — the same line,
    the same backoff — it is asked before anything is sent again. Something
    found is this call's answer and nothing more is sent; None sends the
    create once more, as before; a look that raises is raised.

    WHAT THE LOOK CANNOT SEE, stated plainly: if Linear is still making the
    card when the look runs — its answer was slow, not lost — the look finds
    nothing, the create is sent again, and there are two. The look turns
    "always two" into "two only then". Closing that needs Linear to refuse the
    second request itself, and nothing here relies on that."""
    for attempt in range(_MAX_ATTEMPTS):
        # A fresh Request per attempt: a retry re-sends the call, it does not
        # re-drive an object urllib has already handled.
        req = urllib.request.Request(
            API,
            data=payload,
            headers={
                "Authorization": api_key(),
                "Content-Type": "application/json",
            },
        )
        # B310: URL is the constant https://api.linear.app endpoint, no user
        # input.
        _budget["calls"] += 1
        if read is not None:
            # Counted where the call is (DRE-8897): a retry is a read again.
            _budget["reads"][read] = _budget["reads"].get(read, 0) + 1
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310
                _note_response_headers(getattr(resp, "headers", None))
                out = json.loads(resp.read())
            break
        except urllib.error.HTTPError as exc:
            _note_response_headers(getattr(exc, "headers", None))
            if attempt + 1 < _MAX_ATTEMPTS and is_transient(exc):
                _note_transient(exc)
                time.sleep(RETRY_BACKOFF_SECONDS)
                found = _look_before_resending(landed)
                if found is not None:
                    return {"data": found}
                continue
            # CAPTURE THE BODY, NOT THE STATUS (DRE-2923). urllib's own message
            # is `HTTP Error 400: Bad Request` — no endpoint, no reason, and a
            # traceback that ends inside urllib without naming the call. The
            # reason is in the body and it was being thrown away.
            body = _error_body(exc)
            if _fallback_key() and is_auth_refusal(exc.code, body):
                raise _KeyRefused(
                    str(exc.code) if exc.code == 401 else _AUTH_MARKER
                ) from exc
            raise _api_error(exc.code, body) from exc
        except OSError as exc:
            # URLError IS an OSError, and so are the bare ConnectionResetError /
            # TimeoutError a socket raises mid-read — one clause covers both
            # ways the 2026-09-04 faults arrived (DRE-3087). Anything this
            # retry cannot clear propagates untouched, exactly as before.
            if attempt + 1 < _MAX_ATTEMPTS and is_transient(exc):
                _note_transient(exc)
                time.sleep(RETRY_BACKOFF_SECONDS)
                found = _look_before_resending(landed)
                if found is not None:
                    return {"data": found}
                continue
            raise
    if out.get("errors") and _fallback_key() and is_auth_refusal(
        200, json.dumps(out["errors"])
    ):
        raise _KeyRefused(_AUTH_MARKER)
    return out


def gql_paged(
    query: str, variables: dict | None = None, *, connection: str = "issues"
) -> list[dict]:
    """Every node of a paginated Linear connection, followed to exhaustion.

    Linear serves at most 100 nodes per page and says so ONLY in `pageInfo` — a
    query that never selects it gets the first page and no way to know another
    exists. That is silent by construction, and it is what made the reconcile
    sweep's world the first 100 rows of a 226-card queue: 126 cards were not
    promotion candidates, not by policy, not reported anywhere, and WHICH 126
    was decided by Linear's default ordering (DRE-2681).

    `query` MUST declare `$after: String`, pass it as the connection's `after:`
    argument, and select `pageInfo { hasNextPage endCursor }`. A query that
    can't paginate is rejected here rather than silently returning page one —
    the failure this exists to end must never be reintroduced quietly.

    `connection` names the top-level field to walk (`issues` for every caller
    today). Terminates on a missing or repeated cursor: a server that keeps
    claiming another page without advancing must not hang a ten-minute sweep.
    """
    if "$after" not in query:
        raise ValueError(
            "gql_paged: the query must declare $after and select "
            "pageInfo { hasNextPage endCursor } — without a cursor it can only "
            "ever return the first 100 nodes"
        )
    nodes: list[dict] = []
    after: str | None = None
    seen: set[str] = set()
    while True:
        conn = gql(query, {**(variables or {}), "after": after})[connection]
        nodes.extend(conn.get("nodes") or [])
        info = conn.get("pageInfo") or {}
        if not info.get("hasNextPage"):
            return nodes
        after = info.get("endCursor")
        if not after or after in seen:
            # hasNextPage with no usable cursor: return what we have rather
            # than re-requesting the same page forever.
            print(
                f"gql_paged: {connection} claims another page with cursor "
                f"{after!r} — stopping at {len(nodes)} node(s)",
                file=sys.stderr,
            )
            return nodes
        seen.add(after)


#: A card read ONCE for a whole command (DRE-3236). `cmd_card_done` reads the
#: merged card, then `cmd_state` and `cmd_comment` each read it again for the
#: same id and team — three requests for one fact, on every merge. The memo
#: holds that one read for the command's duration; `guarded_state_write`'s
#: pre-write re-read bypasses it (`fresh=True`) because that read is the
#: DRE-2316 race fix and must be live.
_card_memo: dict[str, dict] = {}


@contextlib.contextmanager
def _card_read_once(identifier: str):
    """Read `identifier` once and serve every `get_issue` for it from that
    read until the block ends."""
    issue = get_issue(identifier)
    _card_memo[identifier] = issue
    try:
        yield issue
    finally:
        _card_memo.pop(identifier, None)


def get_issue(identifier: str, *, fresh: bool = False) -> dict:
    """One card, with the facts every caller of it decides on.

    `children(first: 1)` is selected for the reason `reconcile._fetch_active_cards`
    selects it (DRE-3044): `cmd_card_done` reads epic-ness off this card, and a
    card fetched by a query that never selected children reads as having none —
    an epic that walks straight past the guard written to stop it (DRE-3119).
    One child answers the question; the count is not needed.

    `project { id }` is selected for `cmd_subissue` (DRE-7675): a child lands
    in its parent epic's project, and this read of the parent carries it, so
    the child costs no second read. `null` when the card is in no project.

    `fresh=True` bypasses `_card_read_once`'s memo: the caller needs the card
    as it is NOW, not as it was when the command began.

    `archivedAt` is selected for `reconcile.archived_history` (DRE-9319):
    Linear answers `issue(id:)` for an archived card too, and an archived
    card drops off every relation page, so a prose blocker naming one is
    told from a defect by this field. `null` when the card is not archived.

    It stays on Linear (DRE-8898): it is the write path's read, and
    `team { id }`, `state { id type }` and `project { id }` are not on the
    door's node; `fresh=True` is the DRE-2316 pre-write re-read, which must
    be live.
    """
    if not fresh and identifier in _card_memo:
        return _card_memo[identifier]
    data = gql(
        """query($id: String!) { issue(id: $id) {
             id identifier title team { id } state { id name type }
             labels { nodes { name } }
             children(first: 1) { nodes { id } }
             project { id }
             archivedAt
           } }""",
        {"id": identifier},
    )
    return data["issue"]


# ── A card off the read door, first (DRE-8898) ───────────────────────────────
# `linear_ops`' own card reads — a card's comment thread, its description, the
# `id` a comment is posted to — ask the read door before Linear, in a step that
# opts in by naming its max-age in `BUREAU_READ_CARD_MAX_AGE`. A step that names
# none (the Reconcile sweep above all) never asks, and reads exactly as before.
#
# An age bound cannot vouch for a write made seconds before the read: the
# door's `as_of` trails real time, so a receipt posted a moment ago can be
# missing from a FRESH answer. So an answer is taken only when its `as_of` is
# at or after the card's FLOOR, the latest of `seen_after` (or
# `BUREAU_READ_CARD_SEEN_AFTER`) and the newest write this job made to the card
# through this module, from the job's own-write record. Every step of a job
# shares `$RUNNER_TEMP` and GitHub empties it per job, so a write in one step's
# process sets the floor of a later step's read of the same card, and never of
# another job's. `docs/stage2-read-door-linear-ops.md` is the whole account.
CARD_MAX_AGE_ENV = "BUREAU_READ_CARD_MAX_AGE"
CARD_SEEN_AFTER_ENV = "BUREAU_READ_CARD_SEEN_AFTER"
#: The max-ages a step may name, whole seconds, both ends included.
CARD_MAX_AGE_RANGE = (20, 3600)
#: The job's own-write record, under `$RUNNER_TEMP`: one
#: `{"card": "<IDENTIFIER>", "at": "<instant>"}` line per card write.
OWN_WRITES_FILE = "linear-own-writes.jsonl"
#: The fallback reason of a door answer older than the card's floor.
OLDER_THAN_NEEDED = "older-than-needed"
_WHOLE_SECONDS = re.compile(r"[0-9]+")


def _say_once(key, line: str) -> None:
    """`line` on stderr, the first time `key` is said in this process."""
    if key in _budget["said"]:
        return
    _budget["said"].add(key)
    print(line, file=sys.stderr, flush=True)


def _card_max_age() -> int | None:
    """The step's `BUREAU_READ_CARD_MAX_AGE`, or None: unset or empty, and a
    value that is not whole seconds in `CARD_MAX_AGE_RANGE`, which is named
    once on stderr."""
    raw = os.environ.get(CARD_MAX_AGE_ENV) or ""
    value = raw.strip()
    if not value:
        return None
    low, high = CARD_MAX_AGE_RANGE
    if _WHOLE_SECONDS.fullmatch(value) and low <= int(value) <= high:
        return int(value)
    _say_once(("max-age", raw),
              f"read-door: {CARD_MAX_AGE_ENV}={raw!r} is not whole seconds from {low} "
              f"to {high} — this step's card reads go to Linear")
    return None


def _own_writes_path() -> str | None:
    temp = os.environ.get("RUNNER_TEMP") or ""
    return os.path.join(temp, OWN_WRITES_FILE) if temp else None


def _note_own_write(identifier: str, answer: dict | None, field: str) -> None:
    """Record a card write Linear answered `field { success: true }` to:
    under `$RUNNER_TEMP` on a runner, in this process's memory off one. A
    record that cannot be written is said once, and leaves the floor to
    `seen_after`."""
    if not ((answer or {}).get(field) or {}).get("success"):
        return
    line = {"card": str(identifier or "").strip().upper(),
            "at": datetime.now(UTC).isoformat().replace("+00:00", "Z")}
    path = _own_writes_path()
    if path is None:
        _budget["own_writes"].append(line)
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
    except OSError as exc:
        _say_once("own-writes-write",
                  f"own-writes: could not write {path} ({exc}) — this job's later "
                  "door reads of the card are not held to this write")


def _own_writes() -> list:
    """The job's own-write record, as rows; a line that cannot be read is
    passed over, and said once."""
    path = _own_writes_path()
    if path is None:
        return list(_budget["own_writes"])
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        _say_once("own-writes-read", f"own-writes: could not read {path} ({exc}) — "
                  "no floor from this job's writes")
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if not isinstance(row, dict) or _instant(row.get("at")) is None:
            _say_once("own-writes-read", f"own-writes: a line of {path} cannot be read "
                      f"({line[:80]!r}) — passed over")
            continue
        rows.append(row)
    return rows


def _own_write_floor(identifier: str) -> datetime | None:
    """When this job last wrote `identifier` through this module, or None."""
    ident = str(identifier or "").strip().upper()
    times = [_instant(row.get("at")) for row in _own_writes()
             if str(row.get("card") or "").strip().upper() == ident]
    return max(times) if times else None


def _card_floor(identifier: str, seen_after) -> tuple[datetime | None, bool]:
    """`(floor, readable)`: the latest of `seen_after` (the variable when the
    argument is not passed) and the job's newest write to the card, or None
    with neither; `readable` is False when `seen_after` cannot be read."""
    given = os.environ.get(CARD_SEEN_AFTER_ENV) if seen_after is None else seen_after
    instants = []
    if isinstance(given, datetime):
        if given.tzinfo is None:
            return None, False
        instants.append(given)
    elif str(given or "").strip():
        at = _instant(str(given).strip())
        if at is None:
            return None, False
        instants.append(at)
    own = _own_write_floor(identifier)
    if own is not None:
        instants.append(own)
    return (max(instants) if instants else None), True


def card_via_door(identifier: str, *, comments: int | str = 50, relations: bool = False,
                  seen_after=None, floor: bool = True
                  ) -> tuple[dict, bureau_read.DoorRead] | None:
    """`(node, read)`: the door's node for this one card and the `DoorRead`
    it came in, or None — and the caller reads Linear exactly as it would
    have.

    None at once, asking nothing and printing nothing, when the step names
    no `BUREAU_READ_CARD_MAX_AGE` or the door is not `on`. A stopped door is
    named here through `note_fallback`; a refusal or an UNKNOWN is named by
    `bureau_read.cards` itself; `linear-hold` is None too, since a reader here
    has no phase to skip, and named here (DRE-9565), since the client names no
    skip and the caller reads the copy. With `floor` (the default) an answer
    whose `as_of` is before the card's floor, or cannot be read, and a
    `seen_after` that cannot be read, are None after an `older-than-needed`
    fallback.
    `floor=False` is for a read of what never changes, the card's `id`.

    The node's `viewer` is never used for authorship: the door's is the
    console's key, and authorship is judged against this process's own.

    A `comments` window the door does not serve raises `ValueError` in every
    mode, before anything else (DRE-9704)."""
    bureau_read.check_cards_comments(comments)
    max_age = _card_max_age()
    if max_age is None or _door_mode() != "on":
        return None
    read = _cards_via_door([identifier], max_age=max_age, comments=comments,
                           relations=relations, seen_after=seen_after, floor=floor)
    return None if read is None else (read.nodes[0], read)


def _cards_via_door(ids: list[str], *, max_age: int, comments: int | str = 50,
                    relations: bool = False, seen_after=None, floor: bool = True,
                    raise_skip: bool = False) -> bureau_read.DoorRead | None:
    """The door's `cards` answer for `ids`, held to their floor, or None
    after the read is named — `card_via_door`'s read, and
    `door_reads.cards`', so the floor and its second ask are one path.

    A stopped door is named here through `note_fallback`; a refusal or an
    UNKNOWN is named by `bureau_read.cards` itself. `linear-hold` is None, as
    a card read has no phase to skip, unless `raise_skip`, when it is raised
    to a caller that has one. The client names no skip, so a `linear-hold`
    returned as None is named here, `reason=linear-hold`, before the caller
    reads the copy (DRE-9565: until then that read was silent).

    With `floor` an unreadable `seen_after` is None after an
    `older-than-needed` fallback, and so is an answer whose `as_of` is before
    the latest floor of the ids asked, or cannot be read — after
    the second ask (DRE-9250), a bounded wait for the floor (DRE-9448), when
    the answer gave its age and the job's wait budget is not spent.

    A `comments` window the door does not serve raises `ValueError` first,
    before anything is asked and outside the `try` below, which would turn
    it into one more `unavailable` fallback no test sees (DRE-9704)."""
    bureau_read.check_cards_comments(comments)
    label = ", ".join(ids)
    if not bureau_read.enabled():
        bureau_read.note_fallback("cards", bureau_read.disabled_reason() or "unavailable")
        return None
    wanted = None
    if floor:
        floors = [_card_floor(ident, seen_after) for ident in ids]
        if not all(readable for _at, readable in floors):
            bureau_read.note_fallback("cards", OLDER_THAN_NEEDED)
            return None
        known = [at for at, _readable in floors if at is not None]
        wanted = max(known) if known else None

    def ask_door() -> bureau_read.DoorRead:
        return bureau_read.cards(
            ids, max_age=max_age, comments=comments, relations=relations,
            relations_max_age=bureau_read.RELATIONS_MAX_AGE if relations else None)

    try:
        read = ask_door()
    except bureau_read.ReadUnknown as e:
        if e.skip:
            if raise_skip:
                raise
            print(f"read-door: {label} unknown ({bureau_read.LINEAR_HOLD}) — read "
                  "from Linear: a card read has no phase to skip", file=sys.stderr)
            bureau_read.note_fallback("cards", bureau_read.LINEAR_HOLD)
        return None
    except Exception as e:  # noqa: BLE001 — Linear on ANY door error
        print(f"read-door: {label} unreadable ({type(e).__name__}: {e}) — read "
              "from Linear", file=sys.stderr)
        bureau_read.note_fallback("cards", "unavailable")
        return None
    if wanted is not None:
        as_of = _instant(read.as_of)
        free = bureau_read.floor_lag_left(wanted)
        if (as_of is not None and as_of < wanted
                and bureau_read.may_ask_again(waits=True, free=free)):
            asked = _card_asked_again(ask_door, wanted, (wanted - as_of).total_seconds(),
                                      raise_skip=raise_skip, free=free)
            if asked is not bureau_read.NOT_ASKED:
                return asked
        if as_of is None or as_of < wanted:
            bureau_read.note_fallback("cards", OLDER_THAN_NEEDED)
            return None
    return read


def _card_asked_again(ask_door, wanted: datetime, gap: float, *, raise_skip: bool = False,
                      free: int = 0) -> bureau_read.DoorRead | None:
    """`_cards_via_door`'s one second ask (DRE-9250), a bounded wait for the
    door to reach the floor (DRE-9448): an answer `gap` seconds older than
    the floor is asked again after the gap plus
    `bureau_read.ASK_AGAIN_SLACK_SECONDS`, capped at
    `bureau_read.ASK_AGAIN_MAX_WAIT_SECONDS`, and while the newest answer is
    still older, again after its own gap plus the slack, each wait capped
    the same. It stops at the first answer at or after the floor, which is
    taken, or when the job's `bureau_read.ASK_AGAIN_JOB_MAX_WAIT_SECONDS` is
    spent — every step of the job books its waits, served or not, in
    `$RUNNER_TEMP`'s `bureau_read.ASK_AGAIN_WAITS_FILE` — and then falls
    back as the first would have, in one `older-than-needed` line. One
    `asked again` line and one count against `ASK_AGAIN_LIMIT` and in
    `served()`, however many times the door is asked. `bureau_read.NOT_ASKED`
    when the budget left no first wait, for the caller to fall back. A skip
    on a later ask is raised under `raise_skip`, as on the first; otherwise
    it falls back too, named here with the first answer's reason, as
    `ask_again` names every other UNKNOWN (DRE-9565).

    `free` is what is left of the floor's `bureau_read.FLOOR_LAG_SECONDS`
    (`bureau_read.floor_lag_left(wanted)`, DRE-9824): the waits spend it
    before the job's budget, so a read of a card this job wrote seconds ago
    waits for the store to reach that write — 38 to 50 s on record — without
    taking a later step's budget. `bureau_read` spends that lag once per job,
    not once per read (`bureau_read._free_left`), so a job that writes and
    reads back again and again still waits at most the lag plus its budget.
    The floor is never lowered: an answer before it is still never taken."""
    def ask():
        again = ask_door()
        at = _instant(again.as_of)
        return again, at is not None and at >= wanted

    def behind(again) -> float | None:
        at = _instant(again.as_of)
        return None if at is None else (wanted - at).total_seconds()

    try:
        served = bureau_read.ask_again("cards", OLDER_THAN_NEEDED, gap, ask,
                                       superseded="served", behind=behind, free=free)
    except bureau_read.ReadUnknown as e:
        if e.skip:
            if raise_skip:
                raise
            print(f"read-door: unknown ({bureau_read.LINEAR_HOLD}) on the second ask "
                  "— read from Linear: a card read has no phase to skip", file=sys.stderr)
            # `ask_again` names no skip, so it is named here, first reason.
            bureau_read.note_fallback("cards", OLDER_THAN_NEEDED)
        # Either way named once: a skip just above, any other UNKNOWN by
        # `ask_again` itself, with the first answer's reason.
        return None
    except Exception as e:  # noqa: BLE001 — Linear on ANY door error
        print(f"read-door: card unreadable on the second ask ({type(e).__name__}: {e}) "
              "— read from Linear", file=sys.stderr)
        bureau_read.note_fallback("cards", OLDER_THAN_NEEDED)
        return None
    if served is bureau_read.NOT_ASKED:
        return served
    at = _instant(served.as_of)
    if at is None or at < wanted:
        bureau_read.note_fallback("cards", OLDER_THAN_NEEDED)
        return None
    return served


def state_id(team_id: str, name: str) -> str:
    """The workflow-state id for `name` on a team. (Use `state_id_and_type` when
    the caller also needs the state's lifecycle type.)"""
    return state_id_and_type(team_id, name)[0]


# Transitional lane fallbacks (DRE-2722). Renaming a lane is a MANUAL act in the
# Linear workspace, and the code that names the new lane necessarily lands first
# — so between this merge and that click the live team still answers with the
# retired name only. An exact-match-only lookup turns that gap into a hard
# failure: `plan.yml`'s approve-the-plan step raises on the FIRST epic that
# finishes planning, the epic never reaches the CEO, and the one gate the plan
# flow depends on for sign-off is silently dead until someone reads a workflow
# log.
#
# So a renamed lane resolves to what the board actually HAS, in this order:
# exact name first, pre-rename name only if the new one is genuinely absent. The
# day the workspace is renamed the exact match wins and this goes quiet on its
# own — which is when the alias gets deleted, in one place, for both readers.
#
# That one place is the contract's alias list, `lane_contract.aliases()`, which
# the guard reads too (`lane_scope.LANE_ALIASES`, DRE-2754). It maps board name →
# contract name because a reader normalizes what it READS; this is the same fact
# in the direction we WRITE, so it is inverted rather than restated — one entry,
# one deletion when the board catches up. The queue's own rename is one of them
# (DRE-4125): a write of `Queued` to a board that does not carry it yet lands in
# the lane it replaces, and says so (DRE-6744).
#
# Narrow on purpose: only a lane the repo has actually renamed gets a fallback.
# A lane that was never renamed (Triage) must keep failing loud, because there a
# missing state is a real misconfiguration and a fallback would hide it.
_LANE_RENAME_FALLBACKS = {
    new.lower(): tuple(old for old, to in lane_contract.aliases().items() if to == new)
    for new in lane_contract.aliases().values()
}


# ── Workflow states, read once per process (Stage 2 fix #9) ──────────────────
# Every lane move turns a lane NAME into Linear's state id, and every one of
# them used to ask Linear for the team's whole state list to do it — a request
# per move for a list that does not change inside a run. A sweep that moves ten
# cards asked ten times. So the list is kept for the process (one process is
# one run), keyed by how it was asked for: the team's id when the caller read
# the card, the team's KEY (the identifier's prefix) when it holds the card and
# read nothing (`_held_state_move`).
#
# A name the kept list lacks is asked of Linear once more before it is "no
# such lane": a lane created mid-run must not fail a move the old code would
# have made.
#
# With `BUREAU_READ=on` the read door's `/workflow-states` answers first, once
# per process. That list is only the states the console has SEEN on a card
# (`linear_workflow_state` fills from deliveries), so a name it lacks is a miss
# and goes to Linear — never "no such lane" — and a name it carries twice (two
# teams) is not trusted either. The door's answer is used only for an exact
# name: a pending rename is resolved on Linear's own list.
_workflow_states: dict[str, list[dict]] = {}
#: The door's list for this process: unread (absent), a list, or None (the
#: door could not answer — Linear for the rest of the run).
_door_workflow_states: dict[str, list[dict] | None] = {}


def reset_workflow_states() -> None:
    """Forget the kept state lists (a new run; tests)."""
    _workflow_states.clear()
    _door_workflow_states.clear()


def _team_key(identifier: str) -> str:
    """`DRE-123` → `DRE`: Linear's identifier is the team's key and a number."""
    key, sep, _ = str(identifier or "").strip().partition("-")
    return key.upper() if sep else ""


def _door_mode() -> str:
    """The read door's mode, without making an `off` run say anything: every
    lane move is its own process from a workflow step, and the client's
    once-per-process mode line would otherwise land in each one's log."""
    if (os.environ.get(bureau_read.MODE_ENV) or "").strip().lower() in ("", "off"):
        return "off"
    return bureau_read.mode()


def _door_state_list() -> list[dict] | None:
    """The door's workflow states, read once per process; None when it cannot
    answer. `linear-hold` makes a READER skip its phase (item 34); a lane move
    is a write that goes to Linear whatever the lookup does, so here it is a
    miss like any other, said in one line."""
    if "nodes" not in _door_workflow_states:
        nodes = None
        if bureau_read.enabled():
            try:
                read = bureau_read.workflow_states(
                    max_age=bureau_read.WORKFLOW_STATES_MAX_AGE)
                nodes = [dict(n) for n in read.nodes]
            except bureau_read.ReadUnknown as e:
                if e.skip:
                    print(f"read-door: workflow states unknown ({bureau_read.LINEAR_HOLD}) — "
                          "this lane move looks its lane up on Linear: the move itself "
                          "is a Linear write either way")
                else:
                    print(f"read-door: workflow states unknown ({e.reason}) — read from Linear")
            except Exception as e:  # noqa: BLE001 — Linear on ANY door error
                print(f"read-door: workflow states unreadable ({type(e).__name__}: {e}) — "
                      "read from Linear")
        else:
            # A stopped door is never asked, so the client cannot name this
            # Linear read: it is named here (DRE-8796). `off` prints nothing.
            bureau_read.note_fallback("workflow-states",
                                      bureau_read.disabled_reason() or "unavailable")
        _door_workflow_states["nodes"] = nodes
    return _door_workflow_states["nodes"]


def _door_state(name: str) -> tuple[str, str] | None:
    """`(id, type)` for `name` when the door names it exactly once, else None.

    The door's list carries no team (`id name type`), so this is a fleet with
    one Linear team (DRE, the only team on 2026-10-03). A second team whose
    states the door has seen makes a shared name "twice" and a miss; a second
    team the door has NOT seen yet would read the first team's id — revisit
    this, and filter by `team_id`, the day a second team exists."""
    nodes = _door_state_list()
    if not nodes:
        return None
    found = {(str(n.get("id")), str(n.get("type")))
             for n in nodes if str(n.get("name") or "").lower() == name.lower()}
    return found.pop() if len(found) == 1 else None


def _linear_state_list(team_id: str | None, team_key: str | None,
                       *, refresh: bool = False) -> list[dict]:
    slot = f"id:{team_id}" if team_id else f"key:{team_key}"
    if not refresh and slot not in _workflow_states and not team_id:
        # agent-task's card snapshot (Stage 2 #10) carries the team's states,
        # read in the same request as the card: a held card's move needs none.
        import agent_task_snapshot

        handed = agent_task_snapshot.workflow_states(team_key)
        if handed:
            _workflow_states[slot] = handed
    if refresh or slot not in _workflow_states:
        # Linear's list, through the read door's Linear copy (DRE-9310); the
        # door itself was asked first, by `state_id_and_type`.
        import door_reads

        _workflow_states[slot] = door_reads.linear_workflow_states(
            team_id=team_id, team_key=team_key, lops=sys.modules[__name__])
    return _workflow_states[slot]


def _match_state(nodes: list[dict], name: str) -> tuple[str, str] | None:
    for node in nodes:
        if node["name"].lower() == name.lower():
            return node["id"], node["type"]
    for legacy in _LANE_RENAME_FALLBACKS.get(name.lower(), ()):
        for node in nodes:
            if node["name"].lower() == legacy.lower():
                print(
                    f"state: {name!r} is not on the board yet — using its "
                    f"pre-rename lane {legacy!r} (DRE-2722, transitional)"
                )
                return node["id"], node["type"]
    return None


def state_id_and_type(team_id: str | None, name: str, *,
                      team_key: str | None = None) -> tuple[str, str]:
    """`(id, type)` for the named workflow state. `type` is Linear's lifecycle
    bucket — one of: backlog, unstarted, started, completed, canceled — which is
    what tells terminal (completed/canceled) states apart from in-flight ones.

    A lane this repo renamed falls back to its pre-rename name while the live
    board still carries it (see `_LANE_RENAME_FALLBACKS`).

    The team is its id, or — for a caller that read no card — its key. Linear
    is asked once per process per team (see `_workflow_states` above), and not
    at all when the read door names the lane (`BUREAU_READ=on`). In `shadow`
    the door is read first, compared, and Linear's answer is the one used."""
    mode = _door_mode()
    if mode == "on":
        served = _door_state(name)
        if served is not None:
            return served
    elif mode == "shadow":
        _door_state_list()
    slot = f"id:{team_id}" if team_id else f"key:{team_key}"
    kept = slot in _workflow_states
    found = _match_state(_linear_state_list(team_id, team_key), name)
    if found is None and kept:
        found = _match_state(_linear_state_list(team_id, team_key, refresh=True), name)
    if found is None:
        raise LinearError(f"no state named {name!r} on team")
    if mode == "shadow":
        door = _door_state(name)
        if door is not None and door != found:
            print(f"read-door-diff: {bureau_read.SAME_STAMP} workflow-states {name}: "
                  f"door={door!r} linear={found!r}")
    return found


# Linear lifecycle buckets that mean "this card is finished, do not reopen it".
_TERMINAL_TYPES = ("completed", "canceled")

# The hold label a DELIBERATE human-hold stamps on a card before parking it in
# the queue lane (DRE-1403). Its presence is the native "a human owns this now"
# signal that exempts a queue-lane park from the building-card reroute below.
_HOLD_LABEL = dead_run.HOLD_LABEL  # "needs-human"


def _parks_in_the_queue(state_name: str, target_type: str) -> bool:
    """Whether a move to `state_name` parks a card where nothing re-dispatches
    it — the move the building-card reroute (DRE-1885) catches.

    Linear's `backlog` bucket, as it always was, OR the queue lane under either
    of its names (DRE-6744): the reroute reads the queue by membership in
    `QUEUE_LANES`, so a building card asked for `Queued` is caught whatever
    bucket the board files that lane in."""
    queue = {name.lower() for name in QUEUE_LANES}
    return target_type == "backlog" or state_name.strip().lower() in queue


# What a restart says when it found the card already in the start lane
# (DRE-7109). A same-lane write fires no webhook, so the relay never sees it and
# the write layer fires the build dispatch itself — `limit_recovery`'s build
# branch, in the same words.
_IN_PLACE = "re-dispatched in place (a same-lane write fires no webhook)"


def _rerouted_receipt(identifier: str, current_name, state_name: str,
                      in_place: bool = False) -> str:
    start = lane_contract.START_LANE
    how = f"{_IN_PLACE} in {start!r}" if in_place else f"re-queued to {start!r}"
    return (
        f"{identifier} is {current_name!r} (building) — {how} "
        f"instead of {state_name!r}; an actively-building card is never parked "
        f"in {' or '.join(QUEUE_LANES)} (inert, nothing re-promotes it), only "
        f"re-dispatched via {start}. Pass --park (or stamp 'needs-human') for a "
        f"deliberate hold."
    )


def _dispatch_repo(card: dict) -> str:
    """The `owner/name` a card's build is dispatched at: its `repo:` label
    through the routing snapshot the relay routes on (`config/repo-map.json`),
    else the REPO the running workflow names. An empty answer is refused by
    `plan_run.fire`, loudly."""
    import validate_card

    labels = [lbl.get("name") or "" for lbl in ((card.get("labels") or {}).get("nodes") or [])]
    for slug in validate_card._repo_label_slugs(labels):
        if slug in validate_card._REPO_MAP:
            return validate_card._REPO_MAP[slug]
    return os.environ.get("REPO", "")


def _is_epic_issue(identifier: str, issue: dict) -> bool:
    """`epic_todo_gate.is_epic_card` on a card already read: its title, its
    children, and its shape stamp. An unreadable thread is no stamp, as the
    gate has it."""
    try:
        bodies = comment_bodies(identifier)
    except Exception as e:  # noqa: BLE001 — an unreadable stamp is no stamp
        print(f"{identifier}: could not read its comments ({e})", file=sys.stderr)
        bodies = []
    return epic_todo_gate.is_epic_card(
        issue.get("title") or "",
        bool(((issue.get("children") or {}).get("nodes")) or []),
        bodies,
    )


def _redispatch_in_place(identifier: str) -> bool:
    """Fire the build dispatch for a card a restart found already in the start
    lane (DRE-7109). True ONLY on a confirmed dispatch — a failure is printed,
    and the caller reports the restart as not done (the DRE-2034 false-receipt
    class).

    The card is read off the read door first (DRE-9310), at a dispatch's
    max-age: this runs from a restart in any workflow and from an operator's
    terminal, so it names its own rather than a step's. When the door cannot
    answer it is read from the door's Linear copy, `door_reads.linear_cards`,
    and a `linear-hold` reads the copy too, as `card_via_door` does: a
    re-dispatch has no phase to skip."""
    import door_reads

    try:
        found = door_reads.cards([identifier], max_age=bureau_read.DISPATCH_CARDS_MAX_AGE,
                                 lops=sys.modules[__name__])
    except bureau_read.ReadUnknown as held:
        print(f"read-door: {identifier} unknown ({held.reason}) — read from Linear: "
              "a card read has no phase to skip", file=sys.stderr)
        bureau_read.note_fallback("cards", held.reason)
        found = door_reads.linear_cards([identifier], lops=sys.modules[__name__])
    card = found[0] if found else None
    if not card:
        print(f"ERROR: {identifier} could not be read, so its build was not re-dispatched")
        return False
    ok, err = plan_run.fire(card, _dispatch_repo(card))
    if not ok:
        print(f"ERROR: {identifier} is in {lane_contract.START_LANE!r} but its build "
              f"was not re-dispatched — {err}")
    return ok


def _moved(identifier: str, state_name: str, in_place: bool) -> bool:
    """The receipt for a move that was written — or, for a restart that found
    the card already in the lane, the dispatch no lane move could fire. False
    when that dispatch did not go through."""
    if not in_place:
        print(f"{identifier} → {state_name}")
        return True
    if not _redispatch_in_place(identifier):
        return False
    print(f"{identifier} is already in {state_name!r} — {_IN_PLACE}")
    return True


def _label_names(issue: dict) -> list[str]:
    return [
        (lbl.get("name") or "")
        for lbl in ((issue.get("labels") or {}).get("nodes") or [])
    ]


# How far before its own mutation the read-back starts accepting history
# entries (DRE-5142). `since` is taken off the runner's clock and `createdAt` off
# Linear's, so a write's own entry can be stamped a little BEFORE the instant
# the runner took; this margin keeps skew from hiding it. It stays small because
# anything older is somebody else's move — the person's reopen the planner's run
# "restored" Done over on DRE-5034 was 40 seconds old.
_READ_BACK_SKEW = timedelta(seconds=5)


def _history_at(node: dict) -> datetime | None:
    try:
        return datetime.fromisoformat((node.get("createdAt") or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _clobbered_terminal_state(
    identifier: str, target_id: str, since: datetime
) -> dict | None:
    """Read our own write back out of Linear's issue history and return the
    TERMINAL state it overwrote, if it overwrote one.

    Linear records `fromState` on every state transition, so the entry we just
    created answers the only question a pre-write check cannot: what the card
    ACTUALLY was at the instant of the mutation. Newest entry whose `toState`
    is the state we just set, created at or after `since`, is ours.

    `history(first: n)` is the n NEWEST entries, newest first; `last: n` is the
    n OLDEST, ascending — recorded on DRE-5034 (tests/fixtures/
    dre-5034-history-2026-09-29.json), the same shape DRE-3250 measured for
    `comments`. Reading `last:` here is what closed DRE-5034 twice (DRE-5142):
    on a card with more than ten entries the window never held our write, and
    the newest match inside it was a person's Done → Planning reopen.

    An entry older than `since` is never ours, whatever its `toState`: with none
    at or after it, this write left nothing to repair.

    It stays on Linear (DRE-8898): the door serves no history, and the entry
    it reads back is seconds old.
    """
    data = gql(
        """query($id: String!) { issue(id: $id) {
             history(first: 10) { nodes {
               createdAt fromState { id name type } toState { id name type }
             } } } }""",
        {"id": identifier},
    )
    nodes = (((data.get("issue") or {}).get("history") or {}).get("nodes")) or []
    for node in nodes:
        if ((node.get("toState") or {}).get("id")) != target_id:
            continue
        at = _history_at(node)
        if at is None or at < since:
            continue
        frm = node.get("fromState") or {}
        return frm if frm.get("type") in _TERMINAL_TYPES else None
    return None


def lane_history(identifier: str, first: int = 50) -> list[dict]:
    """The card's newest `first` lane moves, newest first, as Linear's issue
    history records them: `{"createdAt", "toState": {"name"}}` per entry.

    Read off the door's lane-history read at repo scope (DRE-9555), else its
    Linear copy, `door_reads.linear_lane_history`, which reads `history(first:
    n)` — the n NEWEST entries (DRE-5034) — and keeps the lane moves, so the
    card's latest moves are always in the read however long its history is.
    The door serves `first` moves and the copy `first` entries, of which it
    keeps the moves: this reader wants the newest, never every move, so a
    short answer is still its newest.

    A `linear-hold` is raised to the caller as `bureau_read.ReadUnknown`,
    with Linear not asked: each caller reads an unread history as it reads
    any other, and skips what it would have decided from it.
    """
    import door_reads

    (node,) = door_reads.lane_history([identifier], first=first,
                                      lops=sys.modules[__name__])
    return [{"createdAt": move.get("createdAt"), "toState": move.get("toState")}
            for move in ((node.get("history") or {}).get("nodes") or [])
            if move.get("toState")]


def _expectation_refusal(
    identifier: str,
    issue: dict,
    state_name: str,
    expect: tuple | None,
    labels_absent: tuple,
) -> str | None:
    """Why a conditional write must not land on `issue` as read, or None.

    The decision behind a conditional write (Stage 2 item 33) was made on a
    card in one of `expect`'s lanes and without any of `labels_absent`. A card
    that has left those lanes, or gained one of those labels, is a card the
    decision was not about — the next sweep decides on what it finds."""
    lane = ((issue.get("state") or {}).get("name")) or ""
    if expect is not None and lane.lower() not in {e.lower() for e in expect}:
        return (
            f"{identifier} is in {lane!r}, not {', '.join(expect)!r} as the "
            f"decision to move it to {state_name!r} read it — not writing; the "
            "board moved since, and the next sweep decides on what it finds."
        )
    names = {n.lower() for n in _label_names(issue)}
    present = sorted(lbl for lbl in labels_absent if lbl.lower() in names)
    if present:
        return (
            f"{identifier} now carries {', '.join(present)!r}, which the decision "
            f"to move it to {state_name!r} read as absent — not writing."
        )
    return None


def _set_state(identifier: str, issue_id: str, state_id_value: str) -> None:
    data = gql(
        """mutation($id: String!, $input: IssueUpdateInput!) {
             issueUpdate(id: $id, input: $input) { success } }""",
        {"id": issue_id, "input": {"stateId": state_id_value}},
    )
    _note_own_write(identifier, data, "issueUpdate")


def guarded_state_write(
    identifier: str,
    issue: dict,
    target_id: str,
    target_type: str,
    state_name: str,
    *,
    expect: tuple | None = None,
    labels_absent: tuple = (),
    pre_read: dict | None = None,
) -> bool:
    """Write a card's state with the tightest terminal guard Linear allows.

    Returns True if the write happened, False if it was refused.

    THIS IS NOT ATOMIC, and nothing here claims it is. Linear's GraphQL API
    offers no compare-and-set: `issueUpdate` takes only `(id, input)`, and
    `IssueUpdateInput` has no expected-version / if-match / updatedAt
    precondition field (schema introspected 2026-08-09 — stateId, title,
    labels… and nothing conditional). There is no conditional-update mutation
    either. So a check-then-act window is unavoidable; what this does is make
    it as small as the API permits and make LOSING it survivable:

      1. RE-READ the card immediately before the mutation and refuse if it has
         become terminal. The DRE-1877 guard already refused a terminal card —
         but it decided from a read taken BEFORE the caller's own work, so the
         window was seconds wide. DRE-2316 lost it by 280 ms: linear-sync set
         DRE-2316 Done on the PR #137 merge at 22:22:30.349, and the dead-run
         requeue — which had read "In Review" — wrote the start lane at 22:22:30.629.
         The card then dispatched a second agent onto shipped work. After (1)
         the window is one API round trip.

      2. READ THE WRITE BACK. Linear's issue history records the `fromState`
         of the transition we just made, so a Done that landed inside the
         RESIDUAL window is visible after the fact — and we put it back.

    THE RESIDUAL, stated honestly: between the re-read in (1) and the mutation
    a concurrent terminal transition can still land. (2) is a compensating
    write, not prevention: the card really does flap Done → ours → Done, and
    anything that reacts to the intermediate state (the relay dispatches on a
    start-lane transition) has already reacted by the time we repair it. What (2)
    buys is that the FINISHED state is the one that survives, instead of a Done
    card sitting silently in a start lane. Closing the window completely needs a
    primitive Linear does not expose.

    The read-back is best effort: it verifies a write that already succeeded,
    so an unreadable history degrades to "narrowed window, no repair" (printed
    loudly) rather than failing the transition.

    A write to the lane the card is already in is a NO-OP (DRE-5142): nothing
    is sent and nothing is read back, and it returns True. plan.yml writes
    Planning onto an epic that is already in Planning; that write changed
    nothing, so its read-back had no entry of its own to find and "restored"
    Done from a person's reopen instead.

    An EPIC is never written into the old start lane, `epic_todo_gate.TODO`
    (DRE-5316): on a write to it the card's comments are read (one extra read,
    only then) and `epic_todo_gate.refusal` decides, with the card's current
    lane as the lane before it. On a refusal nothing is sent, the refusal is
    posted once, and it returns False. The DRE-3621 write — In Progress into
    that lane — is the one this refuses.

    `expect` / `labels_absent` make the write FROM-LANE-CONDITIONAL (Stage 2
    item 33): the pre-write re-read in (1) — the read this pays for anyway —
    also refuses a card that has left `expect`'s lanes or gained one of
    `labels_absent`. A terminal target skips that read, so its caller checks
    the expectation on the read it already holds (`cmd_state`).

    `pre_read` is that re-read, taken by a caller that decides on it too (a
    HELD card's move, Stage 2 #9: `_held_state_move`, `cmd_advance`). It is the
    same live read, made the same moment — the caller sends no request between
    it and this call — so the window is exactly as narrow, and the card is
    read once instead of twice.
    """
    terminal_target = target_type in _TERMINAL_TYPES
    # A terminal target skips the pre-write read below, so its no-op check uses
    # the issue already in hand.
    current = issue.get("state") or {}
    if not terminal_target:
        # (1) The pre-write re-read. Skipped for a terminal target: closing a
        # card is always allowed, so there is nothing to refuse. LIVE, never
        # the command's memo (DRE-3236): this read is the race fix.
        fresh = pre_read if pre_read is not None else get_issue(identifier, fresh=True)
        current = fresh.get("state") or {}
        fresh_state = current.get("type")
        fresh_name = current.get("name", fresh_state)
        if fresh_state in _TERMINAL_TYPES:
            print(
                f"{identifier} became {fresh_name!r} (terminal) between this "
                f"transition's decision and its write — refusing to move it to "
                f"{state_name!r}; a finished card is ground truth and is never "
                f"reopened by an automated transition."
            )
            return False
        refused = _expectation_refusal(identifier, fresh, state_name, expect, labels_absent)
        if refused is not None:
            print(refused)
            return False
    if current.get("id") == target_id:
        print(f"{identifier} is already in {state_name!r} — nothing to write.")
        return True
    if not terminal_target and epic_todo_gate.TODO is not None and (
        state_name.strip().lower() == epic_todo_gate.TODO.lower()
    ):
        # An unreadable thread is no shape stamp, exactly as `_stamped_shape`
        # has it: the title and the children still answer.
        try:
            bodies = comment_bodies(identifier)
        except Exception as e:  # noqa: BLE001 — an unreadable stamp is no stamp
            print(f"{identifier}: could not read its comments ({e})", file=sys.stderr)
            bodies = []
        refused = epic_todo_gate.refusal(
            identifier,
            state_name,
            fresh.get("title") or "",
            bool(((fresh.get("children") or {}).get("nodes")) or []),
            bodies,
            current.get("name"),
        )
        if refused is not None:
            print(refused)
            epic_todo_gate.post_refusal(sys.modules[__name__], identifier, refused)
            return False
    # Taken just before the mutation, less the skew margin: the read-back
    # accepts only an entry created at or after it (DRE-5142).
    since = datetime.now(UTC) - _READ_BACK_SKEW
    _set_state(identifier, issue["id"], target_id)
    if terminal_target:
        return True
    # (2) The read-back repair.
    try:
        clobbered = _clobbered_terminal_state(identifier, target_id, since)
    except Exception as e:  # noqa: BLE001 — best-effort verification of a done write
        print(
            f"WARNING: {identifier} → {state_name} written, but the verification "
            f"read failed ({e}) — a terminal state that landed in the residual "
            f"race window would go unrepaired."
        )
        return True
    if clobbered:
        _set_state(identifier, issue["id"], clobbered["id"])
        print(
            f"{identifier} was {clobbered.get('name')!r} (terminal) at the instant "
            f"of the write — the move to {state_name!r} raced a finished card and "
            f"lost. Restored {clobbered.get('name')!r}. A finished card is ground "
            f"truth (DRE-1877/DRE-2316)."
        )
    return True


def cmd_state(
    identifier: str,
    state_name: str,
    *flags: str,
    expect: tuple | None = None,
    labels_absent: tuple = (),
    held: bool = False,
    restart: bool = False,
) -> bool:
    """Move a card to `state_name`. True when it is there (written, or already
    there), False when a guard refused the move — so a caller never posts a
    receipt for a move that did not happen.

    `restart` says the move restarts the card's build (`cmd_unpark`, DRE-7109).
    A card already in `state_name` gets no write, and a same-lane write fires
    no webhook, so its build dispatch is fired here instead — and a dispatch
    that did not go through is a False.

    `expect` and `labels_absent` are the CONDITIONAL write (`cmd_state_if`,
    Stage 2 item 33): every write a sweep decides from the read door's data
    passes the lanes and the absent labels its decision read, and the move is
    refused when the card's live read shows otherwise. A conditional write is a
    held card (below), so that is its ONE card read — the DRE-2316 pre-write
    re-read; to a terminal target, which has no re-read, it is the first read.
    Either way the condition costs no request. Without them this is the
    unconditional write it has always been.

    `held` (`--held` on the command line) says the caller already HOLDS the
    card — it decided on the card's lane, read from the read door or by its
    own earlier read (Stage 2 fix #9). A conditional write is always a held
    card: `expect` is the lane the caller read. A held card's move sends no
    first read; see `_held_state_move`.
    """
    # `--park` (passed by the DELIBERATE park callers: the agent-task blocker
    # branch + both dead-run/hung HOLD-cap paths) opts a queue-lane move out of
    # the building-card reroute below. Everything else is treated as an ordinary
    # transition that must NOT be allowed to strand a building card.
    deliberate_park = "--park" in flags
    expect = tuple(expect) if expect is not None else None
    labels_absent = tuple(labels_absent or ())
    target = None
    if held or "--held" in flags or expect is not None:
        target = state_id_and_type(None, state_name, team_key=_team_key(identifier))
        if target[1] not in _TERMINAL_TYPES:
            return _held_state_move(identifier, state_name, target, deliberate_park,
                                    expect, labels_absent, restart)
        # A terminal target has no pre-write re-read to decide on, so the card
        # is read below exactly as an unheld one is.
    issue = get_issue(identifier)
    refused = _expectation_refusal(identifier, issue, state_name, expect, labels_absent)
    if refused is not None:
        print(refused)
        return False
    target_id, target_type = target or state_id_and_type(issue["team"]["id"], state_name)
    # Ground-truth guard (DRE-1877): a merged PR moves its card to Done, and Done
    # is the truth. Never let a LATER, non-terminal transition drag a finished
    # card (completed/canceled) back into the working lanes. This is what stranded
    # DRE-1803 in DeltaSolv: linear-sync set it Done on the PR #16 merge, then a
    # concurrent duplicate run's dead-run HOLD path did `state Backlog` ~9 min
    # later and clobbered it — so the Done card looked unfinished, its dependent
    # never promoted, and the epic stalled. The hold/requeue/blocker parks all
    # route through here, so guarding the seam fixes every one of them at once.
    # Forward/terminal moves (→ Done, → Canceled, Done→Done idempotency) are
    # always allowed; only un-completing a terminal card is refused.
    #
    # This first check is an EARLY OUT on a read that is already stale by the
    # time we act on it — DRE-2316 lost that race by 280 ms. The load-bearing
    # guard is in guarded_state_write() below, which re-reads immediately
    # before the mutation and repairs a terminal state it clobbered anyway.
    current_type = (issue.get("state") or {}).get("type")
    current_name = (issue.get("state") or {}).get("name", current_type)
    if current_type in _TERMINAL_TYPES and target_type not in _TERMINAL_TYPES:
        print(
            f"{identifier} is {current_name!r} (terminal) — refusing to move it to "
            f"{state_name!r}; a finished card is ground truth and is never reopened "
            f"by an automated transition."
        )
        return False
    # Building-card guard (DRE-1885, follow-on to DRE-1877, one lifecycle state
    # earlier): a card that is actively BUILDING — current state-type `started`
    # (In Progress) — must never be silently knocked into Backlog, where nothing
    # re-promotes it and it strands. This is what stranded DRE-1822: it went Todo
    # → In Progress at 20:08, a hold/park reverted it to Backlog at 20:13 during
    # the Actions-budget-block + dead-run window, and it sat ~3h until a human
    # re-promoted it — stalling epic E4.1. Same class as DRE-1803, but on the
    # building card rather than the finished one.
    #
    # If a building card genuinely must be re-queued, send it to the start lane,
    # `lane_contract.START_LANE` (which re-dispatches via the cascade — or, for
    # a card already there, by the dispatch fired in place, DRE-7109), NEVER
    # the queue lane (inert — nothing picks
    # it up), under either of its names: `Queued`, or the lane it replaces
    # (`QUEUE_LANES`, DRE-6744). Two exemptions keep the LEGITIMATE queue-lane
    # parks working:
    #   * `--park` — a deliberate hold caller (the blocker branch, whose Todo
    #     would redispatch agents into the same wall — DRE-1286; and the HOLD-cap
    #     after REQUEUE_CAP dead runs — DRE-1403/1572), and
    #   * the card already carries the `needs-human` hold label (a human owns it).
    # A not-started card (backlog/unstarted/triage) dropped to the queue lane —
    # an explicit operator/CEO park, or a card that never started — is untouched.
    if (
        current_type == "started"
        and _parks_in_the_queue(state_name, target_type)
        and not deliberate_park
        and _HOLD_LABEL not in [n.lower() for n in _label_names(issue)]
    ):
        # An epic is never rerouted (DRE-7120): the start lane is In Progress
        # since the flip, so the reroute would either fire a build dispatch at
        # an epic already there or move one into the lane that approves it.
        # Before the flip the epic gate refused the same write into Todo.
        if _is_epic_issue(identifier, issue):
            print(f"{identifier} is an epic — the building-card reroute to "
                  f"{lane_contract.START_LANE!r} is refused and nothing is written")
            return False
        start_id, start_type = state_id_and_type(issue["team"]["id"],
                                                 lane_contract.START_LANE)
        in_place = (issue.get("state") or {}).get("id") == start_id
        # Same guarded write as the ordinary path: the reroute is a write like
        # any other, and an unguarded one would simply become the new way to
        # clobber a card that went Done mid-decision (DRE-2316).
        if not guarded_state_write(identifier, issue, start_id, start_type,
                                   lane_contract.START_LANE,
                                   expect=expect, labels_absent=labels_absent):
            return False
        if in_place and not _redispatch_in_place(identifier):
            return False
        print(_rerouted_receipt(identifier, current_name, state_name, in_place))
        return True
    in_place = restart and (issue.get("state") or {}).get("id") == target_id
    if guarded_state_write(identifier, issue, target_id, target_type, state_name,
                           expect=expect, labels_absent=labels_absent):
        return _moved(identifier, state_name, in_place)
    return False


def reopen_canceled(identifier: str, state_name: str, *, receipt_opener: str,
                    within_days: int) -> bool:
    """Move a card out of `Canceled` into `state_name` — the ONE write that
    does (DRE-10087, epic DRE-9959). True when it moved, False when it did
    not, with `<card> not reopened — <reason>` printed and no `issueUpdate`.

    `cmd_state` refuses every finished card (the DRE-1877 guard, in its first
    read and in `guarded_state_write`'s pre-write re-read), and that stays so.
    The Delegated Acts run's restore undoes a cancellation the groomer made
    under a mandate, and this write carries it, only when its own reads, made
    just before the write and whatever its caller decided, show all of:

    1. a state whose type is exactly `canceled` — a `completed` card is never
       reopened — not archived, and no child;
    2. a `state_name` of the card's team that is neither `completed` nor
       `canceled`;
    3. a newest comment whose first line opens `receipt_opener` that this
       key (the viewer) wrote no more than `within_days` days ago;
    4. exactly one lane move after that receipt, into the state read in 1 —
       so a card a person reopened and canceled again since is never
       reopened here. An unread history refuses.

    So the act that cancels must post its receipt BEFORE it writes
    `Canceled`: a receipt posted after the move has no move after it, and a
    card canceled that way is never restorable. The restore's destination is
    `Intake` — the only lane a restore writes (`config/lane-contract.json`) —
    and the caller names it; nothing here holds a caller to it beyond the
    refusal of a terminal lane.

    The write is read back (`_clobbered_terminal_state`): an entry from a
    `canceled` state is the reopen it was asked for and is left; one from a
    `completed` state — a Done that landed between the read and the write —
    is put back, and the answer is False. The read-back is best effort, as in
    `guarded_state_write`: the write has landed, so a read-back that fails
    prints a warning and the answer is True. It has no CLI subcommand.
    """
    def refuse(reason: str) -> bool:
        print(f"{identifier} not reopened — {reason}")
        return False

    issue = get_issue(identifier, fresh=True)
    state = issue.get("state") or {}
    if state.get("type") != "canceled":
        return refuse(f"it is {state.get('name')!r} (type {state.get('type')!r}), "
                      "not a canceled card")
    if issue.get("archivedAt"):
        return refuse("it is archived")
    if (issue.get("children") or {}).get("nodes"):
        return refuse("it has a child")
    try:
        target_id, target_type = state_id_and_type(issue["team"]["id"], state_name)
    except LinearError as e:
        return refuse(f"{state_name!r} is not a lane of its team ({e})")
    if target_type in _TERMINAL_TYPES:
        return refuse(f"{state_name!r} is a terminal lane")

    nodes, me = _thread_and_viewer(identifier, "body", "user", "createdAt", whole=True)
    # The epic refusal every seam that takes its lane by name holds (DRE-5316):
    # None unless `state_name` is the old start lane and the card an epic.
    epic = epic_todo_gate.refusal(identifier, state_name, issue.get("title") or "", False,
                                  [c.get("body") or "" for c in nodes], state.get("name"))
    if epic is not None:
        return refuse(epic)
    receipt = next((c for c in reversed(nodes)
                    if (c.get("body") or "").lstrip().split("\n", 1)[0]
                    .startswith(receipt_opener)), None)
    if receipt is None:
        return refuse(f"no {receipt_opener!r} receipt on its thread")
    if not me or (receipt.get("user") or {}).get("id") != me:
        return refuse(f"its newest {receipt_opener!r} receipt was not written by the "
                      "pipeline's own key")
    receipt_at = _history_at(receipt)
    if receipt_at is None:
        return refuse(f"its newest {receipt_opener!r} receipt carries no readable time")
    if datetime.now(UTC) - receipt_at > timedelta(days=within_days):
        return refuse(f"its newest {receipt_opener!r} receipt is older than "
                      f"{within_days} days")

    try:
        moves = lane_history(identifier)
    except (bureau_read.ReadUnknown, LinearError) as e:
        return refuse(f"its lane history could not be read ({e})")
    since_receipt = [m for m in moves
                     if (_history_at(m) or receipt_at) >= receipt_at]
    lane = (state.get("name") or "").lower()
    if (len(since_receipt) != 1
            or ((since_receipt[0].get("toState") or {}).get("name") or "").lower() != lane):
        return refuse(f"{len(since_receipt)} lane move(s) since its receipt, not the "
                      f"one cancellation into {state.get('name')!r}")

    since = datetime.now(UTC) - _READ_BACK_SKEW
    _set_state(identifier, issue["id"], target_id)
    try:
        clobbered = _clobbered_terminal_state(identifier, target_id, since)
    except Exception as e:  # noqa: BLE001 — best-effort verification of a done write
        print(
            f"WARNING: {identifier} → {state_name} (reopened from {state.get('name')!r}) "
            f"written, but the verification read failed ({e}) — a Done that landed "
            f"in the residual race window would go unrepaired."
        )
        return True
    if clobbered and clobbered.get("type") == "completed":
        _set_state(identifier, issue["id"], clobbered["id"])
        print(f"{identifier} was {clobbered.get('name')!r} (completed) at the instant "
              f"of the reopen — the move to {state_name!r} raced a finished card and "
              f"lost. Restored {clobbered.get('name')!r} (DRE-1877).")
        return False
    print(f"{identifier} → {state_name} (reopened from {state.get('name')!r})")
    return True


def _held_state_move(
    identifier: str,
    state_name: str,
    target: tuple[str, str],
    deliberate_park: bool,
    expect: tuple | None,
    labels_absent: tuple,
    restart: bool = False,
) -> bool:
    """`cmd_state` for a card the caller HOLDS, to a non-terminal lane (Stage 2
    fix #9): ONE read of the card instead of two.

    The unheld move reads the card first — for its team, its id, and four
    decisions — and then reads it AGAIN immediately before the write, because
    the first read is already stale by then (DRE-2316 lost that race by 280
    ms). A caller that holds the card has made its decision already; here the
    first read is dropped and every decision it made is made on the pre-write
    re-read instead, which is the fresher of the two:

      * the finished-card refusal (DRE-1877) and the conditional write's lane
        and labels (item 33) — `guarded_state_write`, on `pre_read`;
      * the building-card reroute to the start lane (DRE-1885, DRE-7109) —
        below, on the same read.

    The lanes come first, by the team's key (a held card carries no team id),
    from the process's kept list or the read door; so nothing is sent between
    the re-read and the write that the unheld move does not send too. The
    read-back after the write (DRE-1877/DRE-2316) is `guarded_state_write`'s,
    unchanged.
    """
    target_id, target_type = target
    start = None
    if _parks_in_the_queue(state_name, target_type) and not deliberate_park:
        start = state_id_and_type(None, lane_contract.START_LANE,
                                  team_key=_team_key(identifier))
    # (1) THE pre-write re-read (DRE-2316): LIVE, never a memo, and the only
    # read of the card this move makes.
    fresh = get_issue(identifier, fresh=True)
    current = fresh.get("state") or {}
    if (
        start is not None
        and current.get("type") == "started"
        and _HOLD_LABEL not in [n.lower() for n in _label_names(fresh)]
    ):
        # DRE-1885, decided on the live card: a building card is re-queued to
        # the start lane, never parked in the queue lane where nothing
        # re-promotes it — and re-dispatched in place when it is already there.
        # Never an epic (DRE-7120), as on the unheld path.
        if _is_epic_issue(identifier, fresh):
            print(f"{identifier} is an epic — the building-card reroute to "
                  f"{lane_contract.START_LANE!r} is refused and nothing is written")
            return False
        in_place = current.get("id") == start[0]
        if not guarded_state_write(identifier, fresh, start[0], start[1],
                                   lane_contract.START_LANE,
                                   expect=expect, labels_absent=labels_absent,
                                   pre_read=fresh):
            return False
        if in_place and not _redispatch_in_place(identifier):
            return False
        print(_rerouted_receipt(identifier, current.get("name"), state_name, in_place))
        return True
    in_place = restart and current.get("id") == target_id
    if guarded_state_write(identifier, fresh, target_id, target_type, state_name,
                           expect=expect, labels_absent=labels_absent, pre_read=fresh):
        return _moved(identifier, state_name, in_place)
    return False


def cmd_advance(
    identifier: str, to_state: str, from_states_csv: str, *flags: str,
    held: bool = False,
) -> bool:
    """Move a card into `to_state`, but only out of one of `from_states_csv`.

    Returns True when the move was written, False when it was refused — an
    epic under `--not-epic`, a card out of the from-lanes, or a write
    `guarded_state_write` refused. The CLI ignores it; a caller that says the
    move happened reads it first (DRE-6653).

    `--not-epic` (DRE-4179) refuses the move on an epic. The caller that needs
    it is the PR-side lane write in `qa-review.yml`: it is driven by a BRANCH
    NAME, and a branch named for an epic would otherwise walk an epic into the
    review lane on the strength of one of its children's pull requests. Every
    other caller names a card the pipeline itself put in the from-lane, so the
    flag is opt-in rather than the default — turning it on everywhere would buy
    nothing and change `cmd_advance` for callers that have never met an epic.

    Epic-ness is `mid_epic.is_epic()`, the one helper `reconcile.card_is_epic`
    and `epic_branch_refusal` ask (DRE-3038) — `[EPIC]` in the title, or any
    children at all. No shape stamp is passed: `get_issue` reads the card with
    one query and the stamp lives in its comments, exactly as `cmd_card_done`
    has it. `agent:planner` is NOT read here, for DRE-3044's reason — every
    card the relay sends to plan.yml wears it, one-offs included.

    `held` / `--held` (Stage 2 fix #9): the caller holds the card, so its
    first read is dropped. The lane is looked up first, by the team's key,
    and the card is then read ONCE, live — the DRE-2316 pre-write re-read —
    and `--not-epic`, the from-lane check and the finished-card refusal are
    all decided on that read. A terminal `to_state` has no pre-write re-read,
    so it reads the card exactly as an unheld advance does.
    """
    refuse_epic = "--not-epic" in flags
    held = held or "--held" in flags
    for flag in flags:
        if flag and flag not in ("--not-epic", "--held"):
            raise LinearError(f"advance: unknown option {flag!r}")
    target = None
    if held:
        target = state_id_and_type(None, to_state, team_key=_team_key(identifier))
        if target[1] in _TERMINAL_TYPES:
            held = False
    # A held card's one read is the live pre-write re-read; an unheld card's
    # first read is followed by `guarded_state_write`'s own.
    issue = get_issue(identifier, fresh=True) if held else get_issue(identifier)
    if refuse_epic and mid_epic.is_epic(
        issue.get("title"), bool(((issue.get("children") or {}).get("nodes")) or [])
    ):
        print(
            f"{identifier} is an EPIC — not advancing it to {to_state!r}. One "
            "child's pull request does not put an epic's plan in review, and an "
            "epic's lane is moved by the CEO."
        )
        return False
    current = issue["state"]["name"].lower()
    allowed = [s.strip().lower() for s in from_states_csv.split(",")]
    if current not in allowed:
        print(
            f"{identifier} is in {issue['state']['name']!r}, not in {from_states_csv!r} — not advancing"
        )
        return False
    sid, stype = target or state_id_and_type(issue["team"]["id"], to_state)
    # The from-states csv is checked against the read ABOVE, so this seam has
    # the same check-then-act race cmd_state had: agent-task's PR path runs
    # `advance <card> "In Review" "In Progress,Todo"`, and a card that goes Done
    # in between would be dragged back into review. Same guarded write (DRE-2316).
    # A held card's read above IS that re-read: nothing was sent since it.
    if guarded_state_write(identifier, issue, sid, stype, to_state,
                           pre_read=issue if held else None):
        print(f"{identifier} → {to_state}")
        return True
    return False


def set_description(identifier: str, body: str) -> None:
    """Overwrite a card's description (generic helper / `set-description` CLI).

    NOTE (DRE-1699): the start gate's fix-first repair NO LONGER calls this
    to prepend a `**Repo:** <slug>` stamp — the `repo:<slug>` label is now the
    canonical repo signal, so the gate adds only the label and leaves the body
    alone. This remains a general-purpose description setter.
    """
    issue = get_issue(identifier)
    data = gql(
        """mutation($id: String!, $input: IssueUpdateInput!) {
             issueUpdate(id: $id, input: $input) { success } }""",
        {"id": issue["id"], "input": {"description": body}},
    )
    _note_own_write(identifier, data, "issueUpdate")
    print(f"{identifier} description updated")


def set_title(identifier: str, title: str) -> None:
    """Overwrite a card's title — the `set_description` seam for the other
    field a card states itself in.

    One caller today (DRE-3435): the fleet-outage card's title carries the run
    and repo counts, so an append that adds a ledger line and left the title
    saying `3 runs` would leave the card's headline contradicting its own
    record. A crash between the ledger comment and this write is harmless —
    the next sweep recomputes the title from the ledger it can read.
    """
    issue = get_issue(identifier)
    data = gql(
        """mutation($id: String!, $input: IssueUpdateInput!) {
             issueUpdate(id: $id, input: $input) { success } }""",
        {"id": issue["id"], "input": {"title": title}},
    )
    _note_own_write(identifier, data, "issueUpdate")
    print(f"{identifier} title updated")


def cmd_comment(identifier: str, body: str, *flags: str) -> str | None:
    """Comment on a card. `--act=<name>` composes the body as that act's
    receipt (DRE-2826).

    The flag is how a WORKFLOW reaches the one receipt writer: the conflict
    sweep and the medic both post their receipt through this CLI, and building
    a trailer in bash would be a second grammar for the same line. Without the
    flag the body is posted exactly as it always was — every other caller of
    this command is unchanged, which is what keeps the seam safe to add here.

    Returns None when the comment landed, and `COMMENT_CAP_CONDITION` when the
    issue is full (DRE-3343) — it does NOT raise on that one condition. This
    is the one place a comment is posted, so degrading here is what lets every
    receipt writer in the fleet keep going: the sweep, the critic and the medic
    all reached DRE-2668 through this function and all of them died in it.
    A caller that ignores the return value is unaffected, which is every
    caller that has nothing better to do than carry on.

    A body Linear refuses for size is posted as numbered parts (DRE-8818),
    sized from the maximum the refusal names (`comment_parts`), each its own
    `commentCreate` with its own read-back look, and each printed as
    `commented on <identifier> (part <i> of <n>)` — the line a PROOF reads
    off the step's log. A refusal naming no maximum raises as before, and so
    does a receipt: one split across parts loses its trailer to a later part.
    """
    act = None
    for flag in flags:
        if flag.startswith("--act="):
            act = flag.split("=", 1)[1]
        elif flag:
            raise LinearError(f"comment: unknown option {flag!r}")
    if act:
        # Raises on an unknown act rather than posting the bare body: a
        # receipt that quietly loses its trailer is the silence this whole
        # mechanism exists to end.
        body = pipeline_act.receipt(act, body)
    issue_id = _comment_target(identifier)
    try:
        try:
            _create_comment(identifier, issue_id, body)
        except BodyTooLong as refused:
            if act or refused.limit is None:
                raise
            parts = comment_parts(body, refused.limit)
            for i, part in enumerate(parts, 1):
                try:
                    _create_comment(identifier, issue_id, part)
                except LinearError:
                    print(f"comment: {identifier} part {i} of {len(parts)} not posted "
                          f"({i - 1} posted before it)", file=sys.stderr)
                    raise
                print(f"commented on {identifier} (part {i} of {len(parts)})")
            return None
    except CommentCapReached:
        # Named on stderr, for the same reason the budget line is: some of this
        # script's stdout is read through `$(...)` by the workflows, and a
        # degrade must never corrupt an answer a caller is parsing.
        print(f"comment-cap: {identifier} — {COMMENT_CAP_CONDITION}", file=sys.stderr)
        return COMMENT_CAP_CONDITION
    print(f"commented on {identifier}")
    return None


def _comment_target(identifier: str) -> str:
    """The card's `id`, the one fact a comment needs of the card (DRE-8898).

    From `_card_read_once`'s memo when the command holds one, else off the
    door — an `id` never changes, so no floor — else the door's Linear copy,
    `door_reads.linear_cards` (DRE-9310), with the one comment the door is
    asked for."""
    import door_reads

    if identifier in _card_memo:
        return _card_memo[identifier]["id"]
    served = card_via_door(identifier, comments=1, floor=False)
    if served is not None and served[0].get("id"):
        return served[0]["id"]
    found = door_reads.linear_cards([identifier], comments=1, lops=sys.modules[__name__])
    issue = found[0] if found else {}
    if not issue.get("id"):
        raise LinearError(f"comment: Linear has no card {identifier!r}")
    return issue["id"]


def _create_comment(identifier: str, issue_id: str, body: str) -> None:
    """One `commentCreate`, with its own read-back look so a retried post is
    not doubled (DRE-6839)."""
    data = gql(
        """mutation($input: CommentCreateInput!) {
             commentCreate(input: $input) { success } }""",
        {"input": {"issueId": issue_id, "body": body}},
        landed=_comment_look(identifier, body, datetime.now(UTC)),
    )
    _note_own_write(identifier, data, "commentCreate")
    # The pass's cached thread is stale the moment this lands (DRE-3236): the
    # next reader in the pass must see the comment it just posted.
    _pass["threads"].pop(identifier, None)


#: The first line of every part of a comment posted in parts (DRE-8818). The
#: PROOF reads it off the epic's thread, so it is reworded only with the card.
PART_HEADER = ("Part {i} of {n} — this note is longer than Linear takes in one "
               "comment, so it is posted in {n} parts.")


def _utf8_size(text: str) -> int:
    return len(text.encode("utf-8"))


def comment_parts(body: str, limit: int) -> list[str]:
    """`body` as numbered parts, each at most `limit` with its header line
    (DRE-8818). Removing each part's `PART_HEADER` line and joining the rest
    in order gives `body` back byte for byte.

    A part is measured in UTF-8 bytes, which is never fewer than the
    characters or the UTF-16 units Linear may count, so it fits whichever
    the refusal meant. It is split on line boundaries where a line fits, and
    a single line longer than a part's room is cut at the size, never inside
    a character. Every header is given the room of the longest one, part
    `n` of `n`, and `n` is recomputed until its digits stop growing.

    Raises `LinearError` when the limit leaves no room past the header, or
    when the body already fits in it: a refusal that names a size the body is
    within is one this cannot answer by splitting, and nothing is guessed.
    """
    n = 1
    while True:
        room = limit - _utf8_size(PART_HEADER.format(i=n, n=n) + "\n")
        if room < 4:
            raise LinearError(
                f"comment: Linear's maximum of {limit:,} leaves no room for a part "
                "past its header, so the body is not split")
        chunks = _chunks(body, room)
        if len(str(len(chunks))) <= len(str(n)):
            break
        n = len(chunks)
    if len(chunks) < 2:
        raise LinearError(
            f"comment: Linear refused the body for size naming a maximum of {limit:,}, "
            f"which the body ({_utf8_size(body):,} bytes) is within — not split")
    n = len(chunks)
    return [PART_HEADER.format(i=i, n=n) + "\n" + chunk
            for i, chunk in enumerate(chunks, 1)]


#: `PART_HEADER`, read back: both of its totals have to agree.
_PART_LINE = re.compile("^" + re.escape(PART_HEADER).replace(
    re.escape("{i}"), "(?P<i>[1-9][0-9]*)", 1).replace(
    re.escape("{n}"), "(?P<n>[1-9][0-9]*)", 1).replace(
    re.escape("{n}"), "(?P=n)") + r"(?:\n|$)")


def _join_chunks(chunks: list[str]) -> str:
    """The chunks of one body, in order, as one text.

    Linear drops the newline a comment ends with, so two lines could run
    together at a seam: where neither side has one, it is put back. A chunk
    with no newline in it at all is a piece of one line `_chunks` cut at the
    size, and is joined as it is."""
    out = []
    for k, chunk in enumerate(chunks):
        out.append(chunk)
        after = chunks[k + 1] if k + 1 < len(chunks) else None
        if (after is not None and "\n" in chunk and not chunk.endswith("\n")
                and not after.startswith("\n")):
            out.append("\n")
    return "".join(out)


def join_parts(records: list[dict]) -> list[dict]:
    """`comment_records`, with every body `comment_parts` split put back
    together (DRE-13232) — the inverse every reader of a thread uses before it
    parses anything.

    A series is the pipeline's own parts 1 to n of one n, in thread order;
    comments between them stay where they are, and a part anybody else wrote
    is a comment like any other. A whole series is ONE record: the first
    part's, with the whole text as its body and `joined_parts` (n).

    A series with a part missing is never joined. Its parts stay as they are,
    each under its header line, so none of them reads as the thing they were
    part of, and the first one present also carries `missing_parts` (the
    numbers), `of_parts` (n) and `opening` (part 1's text, or "" when part 1
    is the missing one), so a reader can say what it could not read. Two
    series posted into each other are both that: nothing in a part says which
    of the two it belongs to.
    """
    series: list[dict] = []
    current = None
    for at, record in enumerate(records):
        found = (_PART_LINE.match(record.get("body") or "")
                 if record.get("authored_by_pipeline") else None)
        if not found:
            continue
        i, n = int(found["i"]), int(found["n"])
        if current is None or n != current["n"] or i <= current["last"]:
            cut_off = current is not None
            current = {"n": n, "last": 0, "parts": {}, "mixed": False,
                       "cut_off": cut_off}
            if i > 1 and series and series[-1]["cut_off"]:
                # Parts left over right after a series that began inside
                # another one: the two were posted at the same moment.
                series[-1]["mixed"] = current["mixed"] = True
            series.append(current)
        current["parts"][i] = at
        current["last"] = i
        if i >= n:
            current = None

    out: list[dict | None] = [dict(record) for record in records]
    for found in series:
        places = [found["parts"][i] for i in sorted(found["parts"])]
        chunks = {i: _PART_LINE.sub("", records[at]["body"], count=1)
                  for i, at in found["parts"].items()}
        missing = [i for i in range(1, found["n"] + 1) if i not in chunks]
        first = out[places[0]]
        if missing or found["mixed"]:
            first.update(missing_parts=missing, of_parts=found["n"],
                         opening=chunks.get(1, ""))
            continue
        first.update(body=_join_chunks([chunks[i] for i in sorted(chunks)]),
                     joined_parts=found["n"])
        for at in places[1:]:
            out[at] = None
    return [record for record in out if record is not None]


def parts_missing(record: dict) -> str | None:
    """What is missing of the series `record` opens, in words, or None when
    `join_parts` found nothing missing. A reader that knows what the joined
    text has to hold says its own finding under `miscounted`."""
    if "missing_parts" not in record:
        return None
    if record.get("miscounted"):
        return record["miscounted"]
    n, missing = record["of_parts"], record["missing_parts"]
    if not missing:
        return f"its {n} parts are mixed with another note's"
    which = ", ".join(str(i) for i in missing)
    return (f"part {which} of {n} is missing" if len(missing) == 1
            else f"parts {which} of {n} are missing")


def _chunks(body: str, room: int) -> list[str]:
    """`body` in pieces of at most `room` UTF-8 bytes, cut after a `\\n`
    wherever the line fits and at the size where one line does not."""
    pieces = body.split("\n")
    lines = [p + "\n" for p in pieces[:-1]] + ([pieces[-1]] if pieces[-1] else [])
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for line in lines:
        line_size = _utf8_size(line)
        if size + line_size > room and current:
            chunks.append("".join(current))
            current, size = [], 0
        while line_size > room:
            head = line.encode("utf-8")[:room].decode("utf-8", "ignore")
            chunks.append(head)
            line = line[len(head):]
            line_size = _utf8_size(line)
        if line:
            current.append(line)
            size += line_size
    if current:
        chunks.append("".join(current))
    return chunks


#: The CLI flag that reads a `comment` or `set-description` body from a file.
BODY_FILE_FLAG = "--body-file="


def body_from_file(args: list[str]) -> list[str]:
    """`<id> --body-file=PATH [flags]` as `<id> <body> [flags]` (DRE-8758).

    A body passed as `"$(cat FILE)"` is ONE argument, and Linux refuses any
    single argument over 128 KiB with E2BIG, which bash reports as exit code
    126. On 2026-11-01 a 138 KiB mechanical note killed an epic's plan run that
    way before either critic ran. `--body-file=PATH` reads the file here
    instead, and `--body-file=-` reads stdin. Trailing newlines are dropped,
    exactly as the command substitution dropped them, so a body is posted
    byte for byte as it was and a reader matching a comment by its body still
    finds it. Without the flag the arguments come back unchanged, so the
    positional body keeps working. The flag is read on the CLI only:
    `cmd_comment` and `set_description` still take the body itself, so a
    library caller's body is never read as a path."""
    files = [a for a in args[1:] if a.startswith(BODY_FILE_FLAG)]
    if not files:
        return args
    if len(files) > 1:
        raise LinearError(f"give {BODY_FILE_FLAG}PATH once")
    rest = [a for a in args[1:] if a is not files[0]]
    if any(not a.startswith("--") for a in rest):
        raise LinearError(f"give the body once: positionally or as {BODY_FILE_FLAG}PATH, "
                          "not both")
    path = files[0][len(BODY_FILE_FLAG):]
    try:
        if path == "-":
            body = sys.stdin.read()
        else:
            with open(path, encoding="utf-8") as fh:
                body = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise LinearError(f"could not read the body from {path!r}: {exc}") from exc
    return [args[0], body.rstrip("\n"), *rest]


#: The look's own read (DRE-9310): the newest COMMENT_WINDOW comments and who
#: this key is, in one request.
_LOOK_QUERY = """query($id: String!) { viewer { id } issue(id: $id) {
     %s } }"""


def _comment_look(identifier: str, body: str, began: datetime, *, now: bool = False):
    """The `landed` look for a `commentCreate` begun at `began` (DRE-6839).

    Some receipts are COUNTED — two `turn-exhaustion-requeue` tags park a card
    for a person — so a doubled comment moves a count. A caller's own marker
    check runs before the first attempt and cannot see what that attempt
    made; this reads the thread after it for a comment by this key with
    exactly this body made at or after `began` less `_READ_BACK_SKEW`.

    It stays on Linear (DRE-8898): it asks whether a write landed seconds
    ago, which a door answer trailing real time cannot say.

    Called as the write path calls it, it returns the look; the look is this
    function again with `now`, so the read is sent from this function's own
    body (DRE-9310): the newest COMMENT_WINDOW comments and the viewer, in one
    request, never through `_fetch_thread` or the door's copy. The pass's
    cached thread is dropped first: it predates the first attempt."""
    if not now:
        return lambda: _comment_look(identifier, body, began, now=True)
    since = began - _READ_BACK_SKEW
    _pass["threads"].pop(identifier, None)
    data = gql(_LOOK_QUERY % COMMENT_WINDOW_GQL, {"id": identifier}) or {}
    me = (data.get("viewer") or {}).get("id")
    nodes = window_nodes((data.get("issue") or {}).get("comments"))
    for node in reversed(nodes):
        at = _history_at(node)
        if (me and (node.get("user") or {}).get("id") == me
                and node.get("body") == body and at is not None and at >= since):
            return {"commentCreate": {"success": True,
                                      "comment": {"createdAt": node.get("createdAt")}}}
    return None


def cmd_actor(identifier: str, role: str) -> None:
    """Record which agent acted on this card (DRE-2727).

    A thin wrapper over `comment` on purpose: the VALUE is that the string has
    exactly one author. Six briefs each spelling out a marker is six markers
    within a month, and nothing downstream can parse the set.
    """
    cmd_comment(identifier, agent_marker.actor_line(role))


# --- 🔬 the proof hold, and the observation that discharges it (DRE-3275) ------
#
# A proof card answers "did it work" — the mechanism observed running against
# real state (standards/card-quality.md) — and some proofs cannot START. DRE-3135
# needed a FAILING agent pull request in a console repo to exist before anyone
# could watch the pipeline handle one, and on 2026-09-06 the hold was typed by
# hand as ordinary prose. Nothing read it: the card looked silent, and silence is
# what every backstop in this pipeline is built to notice rather than to explain.
#
# So the wait is an ACT (`proof-observation-pending`, tag `proof-waiting`), and
# `proof-waiting` composes it through the one receipt writer so the trailer rides
# along and the console renders `Waiting for proof — <reason>`.
#
# `proof-observed` is NOT a second act. It is the DISCHARGE RECORD, and it posts
# a plain comment on purpose: the only trailer it could carry is the hold's own
# live key, so a composed discharge would leave the next reader finding a fresh
# hold exactly where the observation is. That is the same shape a critic verdict
# has against a re-dispatch, and `config/pipeline-acts.json` declares it in the
# `unconverted` block as the record it is.

# The act's idempotency key, ADOPTED by the registry off this line — the string
# lives in the code that emits it, never invented by the JSON. Read back by the
# console, so it may not be reworded without the console moving first
# (docs/pipeline-acts.md: console-first).
PROOF_WAITING_TAG = "proof-waiting"

# The one clause a hold's `needs` half carries when it waits for a time and
# nothing else (DRE-7228): `proof-waiting-until` writes it, and
# `proof_record.time_only` reads it — so the proof dispatcher lifts the hold
# itself once the time passes. Spelled here only.
NOT_BEFORE = "not-before="

# Deliberately not a `*_TAG` constant: it is not an act and the registry does
# not declare it, and `pipeline_act.problems()` reads every `*_TAG = "…"` in an
# emitting file as a tag that must have a row.
PROOF_OBSERVED_MARK = "proof-observed"

PROOF_MARK = "🔬"

# What the console's `enrich.HOLD_MARKERS` reads as a FIX-BUDGET hold. A proof
# hold whose reason happens to contain either sentence renders as the wrong kind
# of stuck card, on a surface nobody would think to check — so it is refused
# here, where it costs the caller one reword, rather than discovered there.
CONSOLE_HOLD_MARKERS = ("budget exhausted", "holding for a human")


def proof_text_refusal(text: str, what: str) -> str | None:
    """Why this half of a proof line may not be posted, or None.

    One predicate for both commands: an empty half and a borrowed hold marker
    are the same class of defect — a line the reader downstream cannot act on —
    and two copies of the rule is how the two commands drift apart.
    """
    if not (text or "").strip():
        return (
            f"proof: {what} is empty. A hold that does not say what it waits "
            "for, or an observation that does not say what was seen, is a "
            "comment nobody can act on."
        )
    for marker in CONSOLE_HOLD_MARKERS:
        if marker in text.lower():
            return (
                f"proof: {what} contains {marker!r}, which the console reads as "
                "a fix-budget hold — the card would render as the wrong kind of "
                "stuck. Say the same thing in other words."
            )
    return None


def proof_waiting_line(observed: str, needs: str) -> str:
    """`🔬 proof-waiting: <still to be observed> — needs <what would let it be>`.

    The grammar is the contract shared with the console card that parses it, so
    it is composed in exactly one place and nowhere else spells it out.
    """
    return f"{PROOF_MARK} {PROOF_WAITING_TAG}: {observed.strip()} — needs {needs.strip()}"


def proof_observed_line(text: str) -> str:
    """`🔬 proof-observed: <what was observed, with PT time>`."""
    return f"{PROOF_MARK} {PROOF_OBSERVED_MARK}: {text.strip()}"


def cmd_proof_waiting(identifier: str, observed: str, needs: str) -> None:
    """Hold a card on an observation that cannot be made yet."""
    for text, what in ((observed, "what is still to be observed"),
                       (needs, "what would let it be observed")):
        refusal = proof_text_refusal(text, what)
        if refusal:
            raise LinearError(refusal)
    # Composed BEFORE the post and through the one writer: the trailer is what
    # the console reads, and a hold with no trailer is the prose this replaces.
    # The act name is a LITERAL rather than a constant so `check_act_receipts.py`
    # can read which act this site composes — through a name it reads
    # `<computed>` and a typo would die at the write in a live run instead.
    body = pipeline_act.receipt(
        "proof-observation-pending", proof_waiting_line(observed, needs)
    )
    cmd_comment(identifier, body)


def cmd_proof_waiting_until(identifier: str, observed: str, when: str) -> None:
    """Hold a card on an observation that waits only for a time (DRE-7228).

    The ordinary hold, through `cmd_proof_waiting`, with its `needs` half
    written here and never by the caller: exactly `not-before=<when>`. That
    is the one shape `proof_record.time_only` reads, so the proof dispatcher
    lifts the hold itself once `when` has passed. `when` is an ISO 8601 time
    with a UTC offset; anything else, or an observed half naming the CEO's
    press, is refused and nothing is posted."""
    import proof_record  # the reader; it imports this module, so not at the top

    when = (when or "").strip()
    try:
        moment = datetime.fromisoformat(when)
    except ValueError:
        raise LinearError(
            f"proof-waiting-until: {when!r} does not parse as an ISO 8601 time "
            "— write it as 2026-10-12T14:33-07:00."
        ) from None
    if moment.tzinfo is None:
        raise LinearError(
            f"proof-waiting-until: {when!r} carries no UTC offset, so nothing "
            "can say when it passes — write it as 2026-10-12T14:33-07:00."
        )
    refusal = proof_text_refusal(observed, "what is still to be observed")
    if refusal:
        raise LinearError(refusal)
    if proof_record.CEO_PRESS in observed:
        raise LinearError(
            f"proof-waiting-until: what is still to be observed names "
            f"{proof_record.CEO_PRESS!r}, which only his signed answer "
            "discharges — a time never lifts it. Use proof-waiting."
        )
    needs = f"{NOT_BEFORE}{when}"
    if proof_record.time_only(proof_waiting_line(observed, needs)) is None:
        raise LinearError(
            "proof-waiting-until: the hold would not read back as one that "
            "waits only for a time — say what is still to be observed on one line."
        )
    cmd_proof_waiting(identifier, observed, needs)


def cmd_proof_observed(identifier: str, text: str) -> None:
    """Record the observation that discharges the hold above — plain, no
    trailer (see the note at the top of this section)."""
    refusal = proof_text_refusal(text, "what was observed")
    if refusal:
        raise LinearError(refusal)
    cmd_comment(identifier, proof_observed_line(text))


# --- Auto-Done guard: operator cards, demo cards and epics ---------------------
#
# Six false card-closes in portico, one mechanism (2026-07/08): the merge→Done
# path closes the card whose own agent/DRE-<n>- branch merged, but for two card
# classes the MERGE is not the WORK:
#
#   * `no-code` operator cards — their substance is live AWS work (a deploy, a
#     migration, a key in Secrets Manager). An agent merges the RUNBOOK and the
#     card closes as if the AWS work happened: DRE-2242 closed TWICE while zero
#     CloudFront key groups existed in any account; DRE-2241 closed while the
#     security exposure it existed to close was still open; DRE-2218 (Operator
#     Milestone 2) closed when its runbook merged, before any migration ran.
#   * `DEMO:`-titled cards — their acceptance criteria say the card closes only
#     when every end-state claim in docs/demos/phase-N.md is a PASS. No merge
#     event can read a verdict inside a markdown file: DRE-2253 and DRE-2252
#     closed while their reports said "NOT demonstrated" in those words. A
#     reader of HISTORICAL cards since DRE-3669 (the planner files none), kept
#     for the cards planned before 2026-09-12 that are still on the board.
#   * EPICS (DRE-3119) — a third class, and the one whose Done is a fleet event.
#     The head-ref anchor that closed the DRE-99 incident assumes a branch is
#     named for a CARD; a branch named for the EPIC the work serves passes it.
#     agent-bureau PR #2273 merged on `agent/DRE-3060-one-river-phase-chain`,
#     and DRE-3060 was an epic in Planning with 21 children and a planner run in
#     flight. An epic's Done releases nothing, but it ENDS THE PLAN, and
#     `epic_autoclose` and `prove_phase` read it. The PR was rebuilt on a card
#     branch (DRE-3106, #2280) by hand; nothing in the pipeline would have.
#
# The false closes cascade: epic DRE-2169 closed via --close-epics because all
# its children (falsely) read Done. Guarding the CHILD transitions fixes the
# epic cascade with no change to the epic logic.
#
# BOTH auto-Done paths — linear-sync's `card-done` and reconcile's merged-PR
# backstop — consult this one function, so the close cannot sneak back in
# through either path without deleting the guard itself. The linear-sync.yml
# header's promise ("hand-named branches auto-Done NOTHING: the operator closes
# those cards by hand") was defeated whenever an agent branch pointed at an
# operator card; this restores it for the card classes where it matters.
#
# One `no-code` class is let back through (DRE-5919): a `PROOF:` card, whose
# deliverable IS the merged record, closes when that record merged on its own
# branch with the critic's APPROVE at the merged head. `merge_close_ruling`
# below is where both paths ask, so the exception cannot reach one and not the
# other.

NO_CODE_LABEL = "no-code"  # standards/card-quality.md: operator-work cards

# `agent:planner` is NOT read here, and that is the whole of the note: no
# caller in this repo reads that label as epic-ness, this one included
# (DRE-3038/DRE-3044). Every card the relay sends to plan.yml wears it,
# one-offs included, and nothing strips it once the card is classified — so
# reading it here would refuse the merge of an ordinary one-off and leave the
# card open telling its author it is an epic. Epic-ness is `mid_epic.is_epic`
# and nothing else.

# Title must START with `DEMO:` (case-insensitive, leading whitespace allowed).
# Anchored on purpose: a card that merely MENTIONS demos — in its body or
# mid-title ("Update demo docs", "Record the demo: phase 3") — is an ordinary
# code card and still auto-closes.
#
# A reader of HISTORICAL cards since DRE-3669: the planner files no demo card,
# and the 25 open ones were cancelled on 2026-09-12. It stays because a card
# planned before then is still on the board, and the false close this guard
# exists to prevent (DRE-2253, DRE-2252) is exactly what a retired guard would
# let happen to one of them.
_DEMO_TITLE_RE = re.compile(r"^\s*demo:", re.IGNORECASE)

# Title must START with `PROOF:` — the same anchored, case-insensitive shape as
# `_DEMO_TITLE_RE`, for the same reason: "Record the PROOF: phase 3" is not a
# proof card. A PROOF card wears `no-code`, so the guard above refuses it like
# any operator card; `merge_close_ruling` is the one place it is let through,
# and only on the evidence there (DRE-5919).
_PROOF_TITLE_RE = re.compile(r"^\s*proof:", re.IGNORECASE)

# The critic's login as `gh pr view --json comments` renders it: GraphQL, so an
# App's login carries no `[bot]` suffix. The same literal `reconcile.QA_BOT_LOGIN`
# reads, and a test holds the two equal; reconcile imports this module, so the
# one cannot import the other.
QA_BOT_LOGIN = "agent-bureau-qa-bot"

# Shared marker for the "merged but deliberately left open" card comment:
# card-done posts it at merge time; reconcile's backstop greps for it
# (count_comments) so the note lands exactly once however many sweeps pass
# while the operator finishes the live work.
MERGED_NOT_CLOSED_MARKER = "Merged — card deliberately left open"

# The closing sentence of that comment: who closes this card, and when. The
# operator one is WRONG on an epic — telling a person to hand-close a card whose
# plan is still running is the DRE-3119 outcome wearing a different hat — so the
# epic arm carries its own.
#
# Its last sentence says how to close by hand (DRE-11324): agent-bureau's relay
# lane guard (DRE-7327) sends a `no-code` card that reaches Done with no
# record in the hour before back to Queued, and a person's comment is a record.
# The sentence names the label because the guard reads no other card, and a
# left-open card need not carry it (a `DEMO:` card, say).
CLOSED_BY_OPERATOR = (
    "This card is operator-closed / closes-on-evidence and was deliberately "
    "NOT auto-closed — close it by hand when the real work is done. "
    "To close it by hand, say in a comment what was done, then move it to "
    "Done — a card labeled no-code that is moved to Done with no comment from "
    "a person in the hour before is sent back to Queued."
)
CLOSED_BY_ITS_CHILDREN = (
    "This epic was deliberately NOT auto-closed, and it should not be closed "
    "by hand either — an epic reaches Done when its children do, and its Done "
    "ends the plan."
)


def epic_branch_refusal(
    title: str, labels: list[str], has_children: bool = False
) -> str | None:
    """Why a merge must not close this card BECAUSE it is an epic, or None.

    Epic-ness is `mid_epic.is_epic()` — the one helper `reconcile.card_is_epic`
    and `routing_verdict.route()` ask (DRE-3038) — over the two facts
    `validate_card.infer_agent_label` derives `agent:planner` from: `[EPIC]` in
    the title, or any children at all. No shape stamp is passed: `cmd_card_done`
    reads the card with one query and the stamp lives in its comments, and the
    two facts here are the ones the epic in question actually had.

    `labels` is taken and NOT read for epic-ness, deliberately. This function
    once carried `agent:planner` as a second leg on the argument that such a
    card is only ever dispatched to the planner; that premise is false for a
    classified one-off, which keeps the label the relay required to get it into
    Planning and is promoted and built wearing it (DRE-3044, observed on
    DRE-3018 and DRE-3020). Reading it here would refuse an ordinary card's
    merge and tell its author to rebuild a correct branch. The parameter stays
    because `auto_done_skip_reason` hands every arm the same three facts.
    """
    if mid_epic.is_epic(title, has_children):
        return (
            "the branch that merged is named for an EPIC, not for a card — and "
            "merging one pull request does not finish an epic's plan. Closing "
            "it here would end a plan that is still running (epic_autoclose and "
            "prove_phase read an epic's Done). "
            "A work branch is named for the CARD it delivers — "
            "agent/DRE-<card>-<slug> — so rebuild the pull request on the card "
            "this work belongs to"
        )
    return None


def auto_done_skip_reason(
    title: str, labels: list[str], has_children: bool = False
) -> str | None:
    """Why a merged PR must NOT auto-Done this card, or None to proceed.

    Pure (no I/O) so tests pin it directly. Takes the card's TITLE, its label
    names and whether it has children — never the PR title/body (prose is not
    provenance, DRE-2027) and never the card body (a body that mentions demos is
    not a demo card).

    `has_children` defaults to False for the caller that cannot be given one:
    reconcile's merged-PR backstop, whose loop has already dropped every epic
    (`main()` filters `repo_epics(mine)`) before a merged branch reaches it.

    The epic arm is FIRST so the reason and the comment's closing sentence
    (`skip_closing_sentence`) always describe the same class.
    """
    epic = epic_branch_refusal(title, labels, has_children)
    if epic is not None:
        return epic
    if NO_CODE_LABEL in [l.lower() for l in labels]:
        return (
            f"this card carries the '{NO_CODE_LABEL}' label — its deliverable "
            "is live operator work (a deploy, a migration, a secret), which a "
            "merged runbook PR does not perform"
        )
    if _DEMO_TITLE_RE.match(title or ""):
        return (
            "this card is 'DEMO:'-titled — it closes only on evidence (every "
            "end-state claim in its demo report a PASS), which a merge event "
            "cannot attest"
        )
    return None


def skip_closing_sentence(
    title: str, labels: list[str], has_children: bool = False
) -> str:
    """Which closing sentence `merged_not_closed_comment` ends with — the same
    read `auto_done_skip_reason` made, so the two never disagree about the
    class."""
    if epic_branch_refusal(title, labels, has_children) is not None:
        return CLOSED_BY_ITS_CHILDREN
    return CLOSED_BY_OPERATOR


def merged_not_closed_comment(
    pr_url: str, reason: str, closing: str = CLOSED_BY_OPERATOR
) -> str:
    """The card comment for a merge that deliberately does NOT close the card:
    the merge stays visible on the card without the state lying.

    `closing` defaults to the operator sentence — the only class reconcile's
    backstop reaches — so a two-argument call is byte-identical to before.
    """
    return (
        f"🔒 {MERGED_NOT_CLOSED_MARKER}: {pr_url}\n\n"
        f"This PR merged, but {reason}. {closing}"
    )


# --- A PROOF card closes on its approved record (DRE-5919) -------------------
#
# A PROOF card's deliverable IS the merged record, unlike the operator card the
# `no-code` arm above exists for, whose deliverable is a deploy or a secret the
# runbook does not perform. The critic holds a proof record to its criteria and
# requests changes for unobserved rows, so a record that merged on the card's
# own branch with the critic's APPROVE at the merged head is the evidence. On
# 2026-10-05 the operator closed DRE-3447, DRE-5095, DRE-5591 and DRE-4402 by
# hand, each hours after its record merged approved — and each open proof held
# its epic open, and a slot under the epic cap, while it waited.
#
# Both auto-Done paths ask `merge_close_ruling`, so linear-sync's `card-done`
# and reconcile's merged-PR backstop close or skip the same cards. Anything
# short of the evidence — no APPROVE, one at an earlier sha, a later verdict
# that is not APPROVE, a branch that is not the card's own, a GitHub read that
# failed — leaves the card open with today's comment.
#
# An APPROVE is not the evidence on its own (DRE-6141). On 2026-10-07 the
# critic approved three records whose rows read `Not observed.` — they were
# honest about what they had not seen — and this ruling closed all three; one,
# DRE-5798, four minutes after its run posted a `🔬 proof-waiting` hold naming
# the CEO's press. So the ruling also opens the record the pull request ADDED,
# at the merged head, through `proof_record` (the reader the merge gate and the
# hygiene lane share), and refuses unless every judged row is met. Only then
# does it read the card's thread, and it refuses while a hold stands that
# nothing discharged (`proof_record.open_holds`). A read that fails is a
# refusal, never a pass.
#
# A hold the merged record overtook does not stand (DRE-6489). A hold says an
# observation cannot be made yet, and a record that merged on the card's own
# branch, approved at the merged head with every judged row met, is that
# observation made and read. On 2026-10-09 DRE-6353's record (#834) merged at
# 14:11 PT that way, and the card stayed open on the proof dispatcher's re-run
# budget hold from 23:30 PT the night before, which nothing had discharged. So
# a `🔬 proof-waiting` hold that does not name the CEO's press, posted before
# the pull request's `mergedAt`, is overridden by the approved, all-met record:
# the dispatcher's three operator holds and one an operator typed. A hold
# naming the CEO's press still stands until his signed console answer, and a
# hold posted after the merge still stands — it is new information. A time
# that cannot be read is never before the merge. DRE-5798's shape stays
# refused: its rows read `Not observed.`, and the record reading catches that
# on its own.
#
# A refused PROOF card's left-open comment names the ruling's gap rather than
# the `no-code` sentence, which sent DRE-6353 chasing the wrong cause.
#
# The record is read with the critic's verdict (DRE-7949): the same comment
# `_merge_evidence_gap` found APPROVE at the merged head, whose
# `🔎 proof-row-accepted:` lines accept a `Not met. wording-only:` row. The
# close names each such row and links that verdict comment. The line in any
# comment the qa-bot did not write accepts nothing — the proof run posts as
# the main bureau App, so it cannot accept its own reading.
#
# A record whose every unmet row is a GAP row closes too (DRE-7952): a
# `Not observed. cause: <word> — …` row naming one of the four cause words, or
# a `Not met. history: …` row (`proof_record.gap_rows`) — rows a re-run reads
# the same again. The ruling files their ONE fix card in Intake through
# `proof_gap.file_fix_card` before it returns the note, and the note names
# each gap row with its kind and what the gap is. The fix card's
# `🩹 proof-gap-card:` receipt on the PROOF card is what a second ask reads,
# so card-done and the reconcile backstop never file twice. A plain
# `Not met.`, a `Not observed.` with no cause, an unlinked acceptance or a
# waiting row beside the gaps still holds the card, and files nothing.

#: What `read_merged_pr` asks GitHub for, and all `proof_evidence_gap` reads.
#: `files` names the record the pull request added (DRE-6141). `changedFiles`
#: is GitHub's own count of them: the documents close (DRE-11324) refuses a
#: `files` list shorter than it, because `gh` may cap that list and the close
#: has to see every file, where the PROOF reader only has to find one.
MERGED_PR_FIELDS = "headRefName,headRefOid,mergedAt,state,comments,files,changedFiles"


def read_merged_pr(pr_url: str) -> dict | None:
    """The merged pull request as `gh pr view` renders it, or None.

    `gh pr view` pages through every comment, so the critic's latest word is
    never cut off a window. Fails CLOSED: a read that errors or will not parse
    is None, which is never evidence — the card stays open, and the next
    reconcile sweep asks again.
    """
    p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "pr", "view", pr_url, "--json", MERGED_PR_FIELDS],
        capture_output=True,
        text=True,
        check=False,
    )
    if p.returncode != 0:
        print(
            f"proof-close: could not read {pr_url} (rc={p.returncode}): "
            f"{(p.stderr or '').strip()[:400]}",
            file=sys.stderr,
        )
        return None
    try:
        pr = json.loads(p.stdout or "")
    except ValueError:
        print(f"proof-close: {pr_url} answered unparseable JSON", file=sys.stderr)
        return None
    return pr if isinstance(pr, dict) else None


def _is_qa_bot(comment: dict) -> bool:
    # Either payload shape: GraphQL `author.login` or REST `user.login` with
    # the App's `[bot]` suffix.
    who = comment.get("author") or comment.get("user") or {}
    return (who.get("login") or "").removesuffix("[bot]") == QA_BOT_LOGIN


def proof_evidence_gap(
    identifier: str, pr: dict | None, record=None, voices: list | None = None
) -> str | None:
    """Why this merged pull request does NOT close a PROOF card, or None when
    it does. Pure: `pr` is `read_merged_pr`'s answer, `record` the
    `proof_record.Record` it added, read at the merged head
    (`read_proof_record`), and `voices` the card's thread as
    `spoken_thread.voices` reads it (`read_card_voices`). A record or a thread
    not passed was not read, and is a refusal (DRE-6141).

    The critic's word is read the way the merge gate reads it — the latest
    comment by the qa-bot App whose first line opens with the critic marker
    (a quote is inert), its token APPROVE and its sha the merged head exactly.
    No content carry: an APPROVE at an earlier sha is not one at the head.
    Then the record — every judged row met — and then the thread: no
    `🔬 proof-waiting` hold standing that nothing discharged and the merged
    record did not overtake (DRE-6489).
    """
    gap = _merge_evidence_gap(identifier, pr)
    if gap is not None:
        return gap
    gap = _record_gap(record, pr)
    if gap is not None:
        return gap
    return _holds_gap(voices, pr.get("mergedAt"))


def _record_gap(record, pr: dict | None = None) -> str | None:
    """The record's shortfall, read with the critic verdict `_merge_evidence_gap`
    found APPROVE at the merged head — its acceptance of a wording-only row
    counts, and one in any other comment is the reading run's own (DRE-7949)."""
    import proof_record  # lazy: the leaf the merge gate reads too

    why = proof_record.shortfall(record, _bound_verdict(pr), _other_comments(pr))
    if why is None:
        return None
    import merge_gate  # lazy: code_owner_hold, which merge_gate loads, imports this module

    # The record is untrusted text, and this reason is posted on the card.
    return f"its proof record is not proven: {merge_gate.without_verdict_markers(why)}"


def _holds_gap(voices: list | None, merged_at: str | None = None) -> str | None:
    """The holds standing once the merged record has overtaken every hold
    it can (DRE-6489): an operator's hold posted strictly before `merged_at`.
    One naming the CEO's press, one posted after the merge, or one whose time
    — or the merge's — cannot be read still stands."""
    import proof_record  # lazy: the leaf the merge gate reads too

    if voices is None:
        return ("the card's thread could not be read, so an open "
                f"{PROOF_MARK} {PROOF_WAITING_TAG} hold cannot be ruled out")
    merged = _instant(merged_at)
    held = []
    for line, at in proof_record.open_holds_at(voices):
        posted = _instant(at)
        if proof_record.CEO_PRESS in line:
            held.append((line, "names the CEO's press, which only his signed "
                               "console answer discharges"))
        elif merged is None or posted is None:
            held.append((line, "carries a time that cannot be read against "
                               "the merge's"))
        elif posted >= merged:
            held.append((line, "was posted after the pull request merged"))
    if not held:
        return None
    line, why = held[-1]
    return (f"the card carries {len(held)} {PROOF_MARK} {PROOF_WAITING_TAG} "
            "hold(s) its approved record does not override — the newest "
            f"{why}: {line.rstrip('.')}")


def _instant(iso: str | None) -> datetime | None:
    """An ISO time as an aware instant, or None when it cannot be read."""
    try:
        moment = datetime.fromisoformat(str(iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _merge_evidence_gap(identifier: str, pr: dict | None) -> str | None:
    """The merge, the branch and the critic's APPROVE at the merged head —
    the four refusals DRE-5919 made."""
    import merge_gate  # lazy: code_owner_hold, which merge_gate loads, imports this module

    if not pr:
        return "the merged pull request could not be read from GitHub"
    if not pr.get("mergedAt"):
        return "the pull request has not merged"
    head_ref = pr.get("headRefName") or ""
    if not re.match(rf"(agent|repair)/{re.escape(identifier)}-", head_ref, re.IGNORECASE):
        return f"it merged from '{head_ref}', which is not this card's own branch"
    head = pr.get("headRefOid") or ""
    marker = merge_gate.CRITIC_MARKER
    critic = _latest_critic(pr)
    if critic is None:
        return "the critic left no verdict on it"
    latest = merge_gate.first_line(critic.get("body"))
    token = merge_gate.verdict_token(latest, marker)
    if token != "APPROVE":
        return f"the critic's latest verdict is {token or 'unreadable'}, not APPROVE"
    sha = merge_gate.verdict_sha(latest)
    if not head or sha != head:
        return f"the critic approved {sha or 'no named commit'}, not the merged head {head or '(unknown)'}"
    return None


def _latest_critic(pr: dict | None) -> dict | None:
    """The latest comment by the qa-bot App whose first line opens with the
    critic marker — the one `_merge_evidence_gap` reads — or None."""
    import merge_gate  # lazy: code_owner_hold, which merge_gate loads, imports this module

    latest = None
    for c in (pr or {}).get("comments") or []:
        if _is_qa_bot(c) and merge_gate.opens_with_marker(c.get("body"), merge_gate.CRITIC_MARKER):
            latest = c
    return latest


def _bound_verdict(pr: dict | None) -> dict | None:
    """`_latest_critic` as `proof_record.reading` takes it, `{"body", "url"}`
    — read only once `_merge_evidence_gap` found it APPROVE at the merged
    head (DRE-7949)."""
    critic = _latest_critic(pr)
    if critic is None:
        return None
    return {"body": critic.get("body") or "", "url": critic.get("url")}


def _other_comments(pr: dict | None) -> list:
    """The body of every comment on the pull request the qa-bot did not write:
    an acceptance line in one is the reading run's own (DRE-7949)."""
    return [c.get("body") or "" for c in (pr or {}).get("comments") or [] if not _is_qa_bot(c)]


def proof_close_note(
    identifier: str, title: str, pr_url: str, pr: dict | None,
    record=None, voices: list | None = None, fix: dict | None = None,
) -> str | None:
    """The Done comment for a `PROOF:` card whose record merged approved, or
    None when the card is not one or the evidence falls short
    (`proof_evidence_gap`, over the same `record` and `voices`).

    Opens `✅ Merged: <url>` like every merge receipt, so the readers that key
    on it still find it; then the PT
    merge time and the sha the critic approved; then what its criterion
    table held — the rows met, and every row the operator accepted by
    decision, by its criterion (`proof_record.summary`, DRE-6244), and every
    row the checker accepted, by its criterion with the verdict comment that
    accepted it (DRE-7949); then each gap row it closed with — its
    criterion, its kind and what the gap is — and `fix`, the card
    `proof_gap.file_fix_card` filed for them (DRE-7952). It never
    wears a verdict marker itself (standards/untrusted-content.md), and the
    criteria it quotes are the record's untrusted text, so neither do they.
    """
    if not _PROOF_TITLE_RE.match(title or ""):
        return None
    if proof_evidence_gap(identifier, pr, record, voices) is not None:
        return None
    import merge_gate  # lazy: code_owner_hold, which merge_gate loads, imports this module
    import proof_gap  # lazy: it imports this module
    import proof_record  # lazy: the leaf the merge gate reads too

    read = proof_record.reading(record.text, _bound_verdict(pr), _other_comments(pr))
    table = merge_gate.without_verdict_markers(proof_record.summary(read))
    gaps = proof_gap.gaps_of(read)
    merged = datetime.fromisoformat(pr["mergedAt"].replace("Z", "+00:00"))
    note = (
        f"✅ Merged: {pr_url}\n\n"
        f"This proof record merged {dead_run.pacific(merged)} with the critic's "
        f"APPROVE at the merged head `{pr['headRefOid']}`. Its criterion table: "
        f"{table}. A PROOF card's deliverable is its merged record, so the card "
        "closes itself (DRE-5919)."
    )
    return f"{note}\n\n{proof_gap.close_lines(gaps, fix)}" if gaps else note


def merge_close_ruling(
    identifier: str,
    title: str,
    labels: list[str],
    pr_url: str,
    has_children: bool = False,
) -> tuple[str | None, str | None]:
    """`(skip reason, Done comment)` for a merged card's own pull request —
    the ONE ruling both auto-Done paths make.

    `(reason, None)`: leave the card open, with today's comment — for a
    `PROOF:` card the reason is the ruling's own gap, never the `no-code`
    sentence (DRE-6489). `(None, note)`: close it with `note` — a PROOF card
    on its evidence, or a documents card on its merged document
    (DRE-11324), whose note the caller posts BEFORE the Done
    (`is_docs_merge_close_note`). `(None, None)`: close it with the caller's
    ordinary receipt. GitHub is asked only for a `PROOF:` card the guard
    refused, or a `no-code` documents card while the documents switch is on,
    and never for an epic.

    A PROOF record that closes with gap rows (`proof_record.gap_rows`) has its
    ONE fix card filed here, before `note` is returned and so before either
    caller moves the card (DRE-7952): a filing Linear refuses is a
    `(reason, None)` naming the failure, never a raise, and the card stays
    open for the backstop to ask again. Both callers ask this
    ruling, and `proof_gap.file_fix_card` reads its own receipt off the
    thread first, so a second ask files nothing.
    """
    reason = auto_done_skip_reason(title, labels, has_children)
    if reason is not None and not _PROOF_TITLE_RE.match(title or ""):
        # A documents card closes on its merged document (DRE-11324) — only
        # while the switch is on, and never a person's step or an epic.
        docs_note = _docs_close_note(identifier, title, labels, pr_url, has_children)
        if docs_note is not None:
            return None, docs_note
    if (
        reason is None
        or not _PROOF_TITLE_RE.match(title or "")
        or epic_branch_refusal(title, labels, has_children) is not None
    ):
        return reason, None
    pr = read_merged_pr(pr_url)
    # Each read only once the one before it has passed (DRE-6141): a record
    # not met never costs a Linear read, however often reconcile asks.
    gap = _merge_evidence_gap(identifier, pr)
    record = voices = None
    if gap is None:
        record = read_proof_record(pr_url, pr)
        gap = _record_gap(record, pr)
    if gap is None:
        voices = read_card_voices(identifier)
    note = proof_close_note(identifier, title, pr_url, pr, record, voices)
    if note is None:
        import merge_gate  # lazy: code_owner_hold, which merge_gate loads, imports this module
        gap = proof_evidence_gap(identifier, pr, record, voices)
        print(f"PROOF card {identifier} stays open: {gap}.")
        # The hold and the branch name are untrusted text, posted on the card.
        return merge_gate.without_verdict_markers(gap), None
    import proof_gap  # lazy: it imports this module
    import proof_record  # lazy: the leaf the merge gate reads too

    gaps = proof_gap.gaps_of(
        proof_record.reading(record.text, _bound_verdict(pr), _other_comments(pr)))
    if gaps:
        try:
            fix = proof_gap.file_fix_card(
                identifier, proof_gap.epic_of(identifier), pr_url, gaps,
                repo_slug=proof_gap.repo_slug_of(labels, pr_url))
        except Exception as exc:  # noqa: BLE001 — a failed filing is a refusal, never a crash
            # The reconcile backstop asks this ruling inside its sweep, so a
            # raise here would end the pass for every other card.
            import merge_gate  # lazy: code_owner_hold, which merge_gate loads, imports this module

            gap = (f"its record closes with {len(gaps)} gap row(s), and their fix card "
                   f"could not be filed: {' '.join(str(exc).split())[:300]}")
            print(f"PROOF card {identifier} stays open: {gap}.")
            return merge_gate.without_verdict_markers(gap), None
        note = proof_close_note(identifier, title, pr_url, pr, record, voices, fix=fix)
    return None, note


# --- A documents card closes on its merged document (DRE-11324) --------------
#
# On 2026-12-17 at least eleven documents cards — a spec, a record or a drawing
# whose whole deliverable was the merged file — stayed open after their pull
# requests merged, because each carried `no-code` (people read it as
# "documents only") and the guard above leaves every `no-code` card open.
# Closing them by hand then tripped agent-bureau's relay lane guard
# (DRE-7327), which returns a `no-code` card reaching Done with no record in
# the hour before to Queued.
#
# So `merge_close_ruling` asks one more case, beside `PROOF:`: a `no-code`
# card closes when (1) it is not a person's step — none of the labels below,
# no break-glass review owed, no operator/`DEMO:`/`PROOF:` title, not an epic;
# (2) every file its merged pull request changed is `docs` to
# `check_tdd_commits.classify_path`, path alone, read off a `files` list as
# long as GitHub's `changedFiles` (a capped list is refused); and (3)
# `_merge_evidence_gap` finds no gap. Rule 1 is what keeps the portico false
# closes out: each `no-code` one was an operator card whose runbook — a
# document — merged; the two `DEMO:` ones never carried `no-code`.
#
# The case is asked only while `config/docs-merge-close.json` says `live:
# true`. It ships off: until the lane guard treats the close note as a record,
# a card this rule closed would be sent back to Queued. A committed file, not
# a repository variable, because both callers run in every product repo's
# workflows and a variable reaches only its own repo (as `auto-start.json`).
# Off costs nothing: no GitHub read.
#
# Both callers post the note BEFORE the Done, so the guard finds the record in
# the hour before the move.

#: Resolved off this script's own directory, as `auto_start_switch.SWITCH_PATH` is.
DOCS_MERGE_CLOSE_SWITCH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config", "docs-merge-close.json",
)

#: The close note's opening — the exact text the agent-bureau lane guard
#: matches, and the needle reconcile counts before posting it again.
DOCS_MERGE_CLOSE_OPENING = "✅ Merged, documents only: "
#: The one close note, `{pr_url}` filled by `docs_merge_close_note`.
DOCS_MERGE_CLOSE_NOTE = (
    DOCS_MERGE_CLOSE_OPENING
    + "{pr_url}. This card's deliverable was the merged document, so it is closed."
)

#: A card carrying any of these is a person's step, whatever it merged.
_PERSON_STEP_LABELS = frozenset(
    (
        "agent:ops",
        "operator-step",
        _HOLD_LABEL,
        routing_verdict.HAND_BUILT_LABEL,
        "break-glass",
    )
)
#: `[OPERATOR]`, or the word OPERATOR (`OPERATOR:`, `OPERATOR MILESTONE …`).
_OPERATOR_TITLE_RE = re.compile(r"^\s*(\[operator\]|operator\b)", re.IGNORECASE)


def docs_merge_close_live(path: str | None = None) -> bool:
    """True only when the switch file reads `"live": true`. Fails closed: a
    missing file, one that will not read or parse, or any other value is off."""
    path = path or DOCS_MERGE_CLOSE_SWITCH
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as exc:
        print(f"docs-merge-close: {path} unreadable ({exc}); read as off", file=sys.stderr)
        return False
    return isinstance(doc, dict) and doc.get("live") is True


def docs_merge_close_note(pr_url: str) -> str:
    return DOCS_MERGE_CLOSE_NOTE.format(pr_url=pr_url)


def is_docs_merge_close_note(note: str | None) -> bool:
    """Does this Done comment close a documents card — the one a caller posts
    BEFORE the move to Done, not after it?"""
    return bool(note) and note.startswith(DOCS_MERGE_CLOSE_OPENING)


def _persons_step(title: str, labels: list[str], has_children: bool) -> bool:
    """Rule 1: is this card a person's step, or an epic, which a merged
    document never closes?"""
    import break_glass  # lazy: as cmd_card_done imports it

    low = {l.lower() for l in labels}
    return bool(
        low & _PERSON_STEP_LABELS
        or break_glass.owes_review(labels)
        or _OPERATOR_TITLE_RE.match(title or "")
        or _DEMO_TITLE_RE.match(title or "")
        or _PROOF_TITLE_RE.match(title or "")
        or epic_branch_refusal(title, labels, has_children) is not None
    )


def files_listed_whole(files, changed_files) -> bool:
    """Is `files` every file GitHub counts in `changed_files`? Fails closed: a
    count that is missing or not a number, or a list of another length, is
    not whole — `gh pr view --json files` may cap the list."""
    return (
        isinstance(files, list)
        and isinstance(changed_files, int)
        and not isinstance(changed_files, bool)
        and len(files) == changed_files
    )


def documents_only(files, changed_files) -> bool:
    """Rule 2: did the pull request change documents and nothing else? Each
    path is classified alone — the strict answer, so a docstring-only Python
    edit is code. No file list, an empty one, or one short of GitHub's
    `changedFiles` (`files_listed_whole`) is not documents."""
    import check_tdd_commits  # lazy: the one docs classifier the TDD gate uses

    if not files_listed_whole(files, changed_files):
        return False
    paths = [(f or {}).get("path") for f in files if isinstance(f, dict)]
    if not paths or len(paths) != len(files) or not all(paths):
        return False
    return all(check_tdd_commits.classify_path(p) == "docs" for p in paths)


def _docs_close_note(
    identifier: str, title: str, labels: list[str], pr_url: str, has_children: bool
) -> str | None:
    """The documents close note for a `no-code` card, or None to leave the
    card as the guard ruled. Asked only with the switch on; GitHub is read
    only once rule 1 has passed."""
    if NO_CODE_LABEL not in [l.lower() for l in labels]:
        return None
    if not docs_merge_close_live() or _persons_step(title, labels, has_children):
        return None
    pr = read_merged_pr(pr_url)
    if pr is None:
        # The read failure names itself, never as "more than documents".
        gap = _merge_evidence_gap(identifier, pr)
    elif not files_listed_whole(pr.get("files"), pr.get("changedFiles")):
        files = pr.get("files")
        gap = (f"the merged pull request listed "
               f"{len(files) if isinstance(files, list) else 'no'} of its "
               f"{pr.get('changedFiles')!r} changed files")
    elif not documents_only(pr["files"], pr["changedFiles"]):
        gap = "the merged pull request changed more than documents"
    else:
        gap = _merge_evidence_gap(identifier, pr)
    if gap is not None:
        print(f"documents card {identifier} stays open: {gap}.")
        return None
    return docs_merge_close_note(pr_url)


_PR_REPO_RE = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/pull/\d+")


def read_proof_record(pr_url: str, pr: dict):
    """The record the merged pull request added, read at its merged head —
    a `proof_record.Record`, whose text is None when it was not found or not
    read. Never raises: a failed read is a refusal, never evidence."""
    import proof_record  # lazy: the leaf the merge gate reads too

    found = _PR_REPO_RE.search(pr_url or "")
    if found is None:
        return proof_record.Record(None, None, f"no repository in {pr_url!r}")
    return proof_record.fetch(found.group(1), pr.get("files"), pr.get("headRefOid") or "")


def read_card_voices(identifier: str) -> list | None:
    """The card's whole thread as `spoken_thread.voices` reads it — the CEO's
    console answer signature-checked against the console's public key — or
    None when Linear could not be read."""
    import spoken_thread  # lazy: it imports this module

    try:
        nodes, viewer = _thread_and_viewer(
            identifier, "body", "user", "createdAt", whole=True
        )
    except Exception as exc:  # noqa: BLE001 — any failed read is a refusal, never a pass
        print(f"proof-close: could not read {identifier}'s thread: {exc}", file=sys.stderr)
        return None
    return spoken_thread.voices(nodes, viewer, card=identifier)


class CardDone(NamedTuple):
    """What `cmd_card_done` did to the card (DRE-10829), so a caller reports
    the decision made rather than predicting it from a ruling of its own.

    `moved_to` is the lane the command wrote — Done, or the break-glass
    review lane — or None when the state was left alone. `kept` says why the
    card was not closed, and is None when it was."""

    moved_to: str | None
    kept: str | None

    @property
    def closed(self) -> bool:
        return self.moved_to == "Done"


def cmd_card_done(identifier: str, pr_url: str) -> CardDone:
    """linear-sync's merge→Done seam, guard included (see block comment above).

    Ordinary code cards: → Done + "✅ Merged" comment, byte-identical to the
    old inline `state`/`comment` pair. `no-code` / `DEMO:` cards and EPICS
    (DRE-3119): comment the merge, leave the state alone, and say so LOUDLY in
    the job log. A `PROOF:` card is the one `no-code` card a merge may close
    (DRE-5919): → Done when its record merged on its own branch with the
    critic's APPROVE at the merged head, every judged row of the record met
    — or every unmet row a gap row, filed as one fix card in Intake
    (DRE-7952) — and no `🔬 proof-waiting` hold standing
    (`merge_close_ruling`, DRE-6141).

    Break-glass cards (DRE-2737) are a class of their own: the fix has shipped, so
    the debt comes due — the card returns to Planning for the classification
    it skipped instead of going Done. The decision reads the `break-glass:used`
    RECEIPT, never the live marker, so an operator who tidies the marker off
    mid-flight neither strands the card nor erases what it owes.

    Returns the `CardDone` it reached; the CLI ignores it.
    """
    import break_glass

    # ONE read of the merged card for the whole command (DRE-3236): the state
    # write and the comment below each used to read it again.
    with _card_read_once(identifier) as issue:
        return _card_done(identifier, pr_url, issue, break_glass)


def _card_done(identifier: str, pr_url: str, issue: dict, break_glass) -> CardDone:
    labels = _label_names(issue)
    title = issue.get("title") or ""
    # The fact the epic arm needs, off the query above — no second request.
    has_children = bool(((issue.get("children") or {}).get("nodes")) or [])
    reason, proof_note = merge_close_ruling(
        identifier, title, labels, pr_url, has_children
    )
    if reason is not None:
        # The operator/demo/epic guard wins on the STATE (it is never moved
        # here), but a break-glass debt on the same card is still recorded, not
        # silently dropped — the card stays open, so the note is where the
        # operator will see it.
        if break_glass.owes_review(labels):
            cmd_comment(identifier, break_glass.review_notice(pr_url, moved=False))
        banner = "=" * 72
        print(banner)
        print(f"AUTO-DONE SKIPPED for {identifier}: {reason}.")
        print(
            "The merge was commented on the card; its state is untouched. "
            "(Six false closes in portico: DRE-2242 x2, DRE-2241, DRE-2218, "
            "DRE-2253, DRE-2252; the epic that nearly followed them, DRE-3060.)"
        )
        print(banner)
        cmd_comment(
            identifier,
            merged_not_closed_comment(
                pr_url, reason, skip_closing_sentence(title, labels, has_children)
            ),
        )
        return CardDone(None, reason)
    if break_glass.owes_review(labels):
        # The comment lands BEFORE the move: the Planning transition is what
        # queues the skipped classification, and the run it starts should find
        # the receipt already on the card (same ordering rule as cmd_unpark).
        print(
            f"BREAK-GLASS DEBT for {identifier}: the gate was bypassed on this "
            f"card, so the merge returns it to {break_glass.REVIEW_STATE} for the "
            "classification it skipped rather than closing it (DRE-2737)."
        )
        cmd_comment(identifier, break_glass.review_notice(pr_url))
        cmd_state(identifier, break_glass.REVIEW_STATE)
        return CardDone(
            break_glass.REVIEW_STATE,
            "the gate was bypassed on this card, so its merge returns it for the "
            "classification it skipped (break-glass debt, DRE-2737)",
        )
    if is_docs_merge_close_note(proof_note):
        # The note lands BEFORE the Done (DRE-11324): agent-bureau's lane guard
        # looks for a record in the hour before a `no-code` card reaches Done.
        cmd_comment(identifier, proof_note)
        cmd_state(identifier, "Done")
        return CardDone("Done", None)
    cmd_state(identifier, "Done")
    cmd_comment(identifier, proof_note or f"✅ Merged: {pr_url}")
    return CardDone("Done", None)


# --- Sub-issue body / dependency guards (DRE-1715) ---------------------------
#
# The planner is an LLM agent: left to itself it has, in practice, (a) passed a
# scratch-file PATH (e.g. "/tmp/card2.md") as the card description instead of the
# file's CONTENTS, (b) created label-less children, and (c) left build ordering
# as English prose instead of real Linear blockedBy relations. cmd_subissue now
# closes all three at the create seam so the operator never hand-repairs a child.
# The functions below are the pure, no-I/O core (unit-tested directly); the gql
# calls live in cmd_subissue.

# A body that is JUST a filesystem path (the classic "/tmp/card2.md" mistake) —
# a single line, no whitespace inside, that looks like a path. Anchored so a real
# card body that merely MENTIONS a path in prose is not flagged.
_PATHLIKE_RE = re.compile(r"^[~./]?[\w./-]+\.(md|txt|json|markdown)$")

# Real markdown: a body must contain at least one of these to count as a genuine
# card and not a stub — a heading, a list item, or a **bold** frontmatter line.
_REAL_MARKDOWN_RE = re.compile(r"(^|\n)\s*(#{1,6}\s|[-*]\s|\*\*\w)")


def body_problem(body: str) -> str | None:
    """Why a sub-issue body is unusable, or None when it's a real card.

    Rejects (the planner's three failure modes for the BODY):
      * empty / whitespace-only;
      * a literal filesystem PATH written where the contents belong
        (single-line, path-shaped, e.g. "/tmp/card2.md" or "card2.md") — the
        create step must read the file and pass its CONTENTS, not its name;
      * a body with no real markdown structure at all (no heading, no list item,
        no **bold** frontmatter) — a placeholder stub, not a card.
    """
    text = (body or "").strip()
    if not text:
        return "empty body"
    one_line = "\n" not in text
    if one_line and (_PATHLIKE_RE.match(text) or text.startswith(("/", "./", "~/"))):
        return f"body looks like a file PATH, not card contents: {text!r}"
    if not _REAL_MARKDOWN_RE.search(text):
        return "body has no real markdown (no heading, list item, or **bold** line)"
    return None


# The card-id pattern, shared so the flag path and the body path read an id the
# same way (`--blocked-by dre-9` has always worked).
_DRE_RE = blocker_prose.CARD_REF


def parse_blocked_by(body: str) -> list[str]:
    """Card ids DECLARED as blockers in the body — `**Blocked by:** DRE-N`,
    `Depends on: DRE-M`, `Serialize after: DRE-K`, list markers included →
    uppercased, de-duplicated, order-preserving. Empty when the body declares
    nothing. This is how prose ordering becomes real blockedBy relations
    (rule 3).

    THE GRAMMAR IS THE SWEEP'S (DRE-2922). This parser was `blocked by` only
    while the sweep's gate honoured all three phrases, and that gap is
    precisely how a prose-only blocker got created: a card written `Depends on
    DRE-N` was minted with no relation, and the sweep then held it on the
    sentence anyway. One grammar, in `blocker_prose`, read by every consumer.

    Since DRE-2676 the sweep holds nothing on a sentence — it reads the same
    grammar as a DEFECT DETECTOR (`prose_blockers.prose_claims`) and routes a
    card whose claim no relation backs to Triage. That makes this door the way
    the relation gets created rather than one of two ways a dependency is
    expressed, and makes agreement between the two parsers more load-bearing,
    not less: a declaration this door does not mint a relation for is one the
    detector will refuse the card over.
    """
    return blocker_prose.blocker_ids(body)


# A child epic (DRE-4698): the one role it wears, the title prefix that says
# what it is, and the flag that asks for both. One spelling each, read by the
# refusals and the label rule below.
EPIC_CHILD_ROLE = "agent:planner"
EPIC_TITLE_PREFIX = "[EPIC]"
EPIC_FLAG = "--epic"


def parent_inherited_labels(parent_labels: list[str], epic: bool = False) -> list[str]:
    """The labels a child must inherit from its parent epic (rule 2): the
    `repo:<slug>` label (so the child routes to the same repo), the parent's
    `initiative:<x>` label(s), and a role label.

    The `initiative:*` label is worth inheriting, but NOT for the reason this
    said for a year: promotion does not read it. `reconcile.py` never reads the
    label, and names an initiative only in the shadow of the automatic epic
    start, which promotes nothing (DRE-9951) — `promote_ready` gates on the child's `blockedBy`
    relations, its `repo:` label and its parent epic's state (DRE-2681 checked;
    test_initiative_claim_matches_the_code keeps it honest). Exactly ONE thing
    breaks without it: `validate_card.infer_repo` loses its only route to a repo
    for a card carrying no `repo:` label. The child inherits `repo:` here too, so
    inheriting the initiative is belt-and-braces rather than load-bearing.

    Nothing REFUSES a child for want of it (DRE-2874). The create seam below used
    to, through an opt-in switch on `validate_card.missing` — a raise, not a
    fallback — which would have failed every `cmd_subissue` call the day the
    `initiative:*` labels were culled, and taken the planner's whole output path
    with it.

    The role is `agent:engineer` by default, or `agent:devops` when the parent is
    an infra/pipeline epic (its slug is the shared pipeline repo, or it carries
    agent:devops itself). A child is NEVER label-less. The parent's own
    agent:planner is intentionally NOT inherited — children are work, not epics.

    `epic=True` is the exception (DRE-4698): a CHILD EPIC — the seam rule's
    remedy, `subissue --epic` — is a container the planner owns, so its role is
    `agent:planner` and no build role is applied at all. Stripping one after
    the create (what the retired wave filer did) leaves a window in which the
    relay can dispatch an engineer at the container.
    """
    low = [l.lower() for l in (parent_labels or [])]
    out: list[str] = []
    repo = next((l for l in low if l.startswith("repo:") and l.split(":", 1)[1].strip()), None)
    if repo:
        out.append(repo)
    # Inherit every `initiative:<x>` label the parent carries (non-empty slug),
    # order-preserving — the create seam refuses a child without one.
    for l in low:
        if l.startswith("initiative:") and l.split(":", 1)[1].strip() and l not in out:
            out.append(l)
    if epic:
        out.append(EPIC_CHILD_ROLE)
        return out
    # devops iff the parent is a pipeline/infra epic.
    pipeline_repo = repo in ("repo:bureau-pipeline",)
    if "agent:devops" in low or pipeline_repo:
        out.append("agent:devops")
    else:
        out.append("agent:engineer")
    return out


def _team_label_ids(team_id: str, names: list[str]) -> list[str]:
    """Resolve label NAMES to ids on a team, creating any that don't exist.
    Idempotent on the team-label side (reuses an existing label of the same
    name)."""
    ids: list[str] = []
    seen: set[str] = set()
    for name in names:
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        lid = _team_label_id(team_id, name)
        if lid is None:
            created = gql(
                """mutation($input: IssueLabelCreateInput!) {
                     issueLabelCreate(input: $input) { issueLabel { id } } }""",
                {"input": {"name": name, "teamId": team_id}},
            )
            lid = created["issueLabelCreate"]["issueLabel"]["id"]
        ids.append(lid)
    return ids


def _unresolvable_blockers(blocker_identifiers: list[str]) -> list[str]:
    """The blocker ids Linear does not know about, in the order declared.

    Read BEFORE the create (`_reject_unless_creatable`) so an id that cannot
    resolve refuses the card instead of half-making it (DRE-2922).
    """
    return [ident for ident in blocker_identifiers if not get_issue(ident)]


def _add_blocked_by(issue_id: str, blocker_identifiers: list[str]) -> list[str]:
    """Create real Linear `blocks` relations so each blocker BLOCKS the new
    child (rule 3). Returns the ids that resolved.

    RAISES on an id that does not resolve (DRE-2922). It used to print to
    stderr and CONTINUE: the card was created, its description said "Blocked by
    DRE-N", no relation existed, and the create reported success — a prose-only
    card minted at the door, silently, which is the exact defect the anchored
    grammar above exists to stop manufacturing. The guard refuses the create
    first, so reaching this raise means an id resolved at guard time and not at
    write time; it is the backstop, not the message the planner normally sees.
    """
    resolved: list[str] = []
    for ident in blocker_identifiers:
        blocker = get_issue(ident)
        if not blocker:
            raise LinearError(
                f"blocked-by {ident} does not resolve — refusing to leave the "
                "declaration as prose with no relation behind it"
            )
        gql(
            """mutation($input: IssueRelationCreateInput!) {
                 issueRelationCreate(input: $input) { success } }""",
            # blocker BLOCKS the child → the child is blockedBy the blocker.
            {"input": {"issueId": blocker["id"], "relatedIssueId": issue_id, "type": "blocks"}},
        )
        resolved.append(ident)
    return resolved


def _card_body(description_file: str) -> str:
    """INLINE REAL CONTENTS. The arg is a FILE the planner drafted the card to;
    we read its CONTENTS. If the file is missing, the planner likely passed the
    body text (or a bare path) directly — fall back to treating the arg as the
    body so the path-guard catches a bare "/tmp/cardN.md"."""
    if os.path.isfile(description_file):
        with open(description_file) as f:
            return f.read()
    return description_file


def _title_after_epic_tag(title: str) -> str:
    """The title with a leading `[EPIC]` tag removed, for the repo-prefix check
    (DRE-4698). `validate_card.title_repo_slug` reads a `<slug>: …` prefix
    anchored at the START of the title, so `[EPIC] agent-bureau: …` named no
    repo at all and a child epic labelled for another one sailed through."""
    stripped = (title or "").lstrip()
    if stripped.upper().startswith(EPIC_TITLE_PREFIX):
        return stripped[len(EPIC_TITLE_PREFIX):]
    return title


def epic_child_refusal(title: str, epic: bool, extra_labels: list[str]) -> str | None:
    """Why a child must not be created as asked, judged on the title, the
    `--epic` flag and the explicit labels alone — or None (DRE-4698).

    Both directions are refused, because the title is what every sweep reads
    (`validate_card.infer_agent_label`, `mid_epic.is_epic`) and the labels are
    what the relay dispatches on:

      * `--epic` on a title that does not start with `[EPIC]` — a container
        the board would read as work;
      * an `[EPIC]` title without `--epic` — a card the board reads as an
        epic, wearing the build role the flag keeps off it, which the fleet
        would be dispatched to build. `--label agent:planner` is not the
        flag: the inherited build role would still ride along beside it.

    And a child epic carries exactly ONE role, `agent:planner`, so a second
    `agent:*` label beside the flag is refused rather than attached.
    """
    tagged = (title or "").lstrip().upper().startswith(EPIC_TITLE_PREFIX)
    if epic and not (title or "").lstrip().startswith(EPIC_TITLE_PREFIX):
        return (
            f"{EPIC_FLAG} creates a child EPIC, and its title must start with "
            f"{EPIC_TITLE_PREFIX!r} — the title is what the board reads to know "
            f"a card is an epic. Re-title it `{EPIC_TITLE_PREFIX} <slug>: …`, or "
            f"drop {EPIC_FLAG} if this child is a work card."
        )
    if not epic and tagged:
        return (
            f"the title starts with {EPIC_TITLE_PREFIX!r} but {EPIC_FLAG} was not "
            f"given — without {EPIC_FLAG} the child inherits a build role, and an "
            "epic-titled card wearing one is a container the fleet would be "
            f"dispatched to build. Pass {EPIC_FLAG} to file a child epic "
            f"({EPIC_CHILD_ROLE}, no build role), or drop the tag from the title."
        )
    if epic:
        roles = [l for l in extra_labels or []
                 if l.lower().startswith("agent:") and l.lower() != EPIC_CHILD_ROLE]
        if roles:
            return (
                f"a child epic carries exactly one role, {EPIC_CHILD_ROLE!r}, and "
                f"{', '.join(repr(r) for r in roles)} was given beside {EPIC_FLAG}. "
                "Drop the role label — the planner owns a container; the cards "
                "under it carry the build roles."
            )
    return None


def _reject_unless_creatable(kind: str, title: str, description: str,
                             labels: list[str], hint: str,
                             blockers: list[str] | None = None) -> None:
    """GUARD before creating: reject a broken card, do NOT create it.

    Shared by every planner create seam (`subissue`, `oneoff`) so a one-off is
    held to exactly the checks a planned child is — the path-guard on the body,
    then the EXISTING validate_card gate's pure core (single source of truth —
    no parallel checker), then every declared blocker id resolving. `hint` says
    how to fix it for that seam.

    THE BLOCKER CHECK IS PART OF THE CONTRACT (DRE-2922). A blocker id that
    Linear does not know about used to be skipped after the card existed, so
    the create reported success and the card carried a dependency nothing
    enforced. Checked here, the answer is the same one every other broken card
    gets: no card, and the reason named.

    SO IS THE TITLE/LABEL REPO AGREEMENT (DRE-3278). The repo is written twice —
    the title's `<slug>: …` prefix and the `repo:` label that routes — and
    nothing compared them, so DRE-3275 was filed for the repo its files live in
    and labelled for the one its epic happened to carry.

    AND SO IS THE `needs-human` / `no-code` PAIR (DRE-3512). A card filed as a
    human's to finish carries both or neither; this is the ONE seam that judges
    it, because on the board the same word is the pipeline's hold label — see
    `validate_card.needs_human_without_no_code` for why the start gate and the
    post-plan sweep deliberately do not."""
    problem = body_problem(description)
    if problem is not None:
        raise LinearError(
            f"{kind} REJECTED ({title!r}): {problem}. "
            "Re-draft the card with real contents (not a path) and retry."
        )

    import validate_card

    gaps = validate_card.missing(description, labels)
    if gaps:
        raise LinearError(
            f"{kind} REJECTED ({title!r}): card fails validate_card — missing "
            + ", ".join(gaps)
            + ". "
            + hint
        )

    mismatch = validate_card.repo_title_mismatch(_title_after_epic_tag(title), labels)
    if mismatch is not None:
        raise LinearError(
            f"{kind} REJECTED ({title!r}): {mismatch} Re-label the card (or "
            "re-title it) so the two name the same repo, and retry."
        )

    lone_hold = validate_card.needs_human_without_no_code(labels)
    if lone_hold is not None:
        raise LinearError(f"{kind} REJECTED ({title!r}): {lone_hold} Then retry.")

    unresolvable = _unresolvable_blockers(blockers or [])
    if unresolvable:
        raise LinearError(
            f"{kind} REJECTED ({title!r}): blocked-by "
            + ", ".join(unresolvable)
            + " does not resolve. Fix the id (or drop the declaration) and "
            "retry — a card whose blocker exists only in its description is "
            "held by prose no gate can honour."
        )


_CARD_LOOK_QUERY = """query($title: String!, $since: DateTimeOrDuration!) {
     viewer { id }
     issues(filter: {title: {eq: $title}, createdAt: {gte: $since}}, first: 10) {
       nodes { id identifier url title createdAt creator { id } parent { id } } } }"""


def _card_look(title: str, began: datetime, parent_id: str | None = None):
    """The `landed` look for an `issueCreate` begun at `began` (DRE-6839).

    One query: the cards with exactly this title made by this key's own
    identity at or after `began` less `_READ_BACK_SKEW` — and, for a child,
    under the same parent. One found is what the first attempt made, answered
    as `issueCreate` answers. More than one is refused naming them: which of
    them is ours is a guess, and adopting a guess hangs the blockers and the
    hold on somebody else's card.

    It stays on Linear (DRE-8898): it asks whether a create landed seconds
    ago, which a door answer trailing real time cannot say."""
    since = began - _READ_BACK_SKEW

    def landed() -> dict | None:
        data = gql(_CARD_LOOK_QUERY, {"title": title, "since": since.isoformat()})
        me = (data.get("viewer") or {}).get("id")
        mine = []
        for node in ((data.get("issues") or {}).get("nodes")) or []:
            at = _history_at(node)
            if (node.get("title") != title or not me
                    or (node.get("creator") or {}).get("id") != me
                    or at is None or at < since):
                continue
            if parent_id is not None and (node.get("parent") or {}).get("id") != parent_id:
                continue
            mine.append(node)
        if len(mine) > 1:
            raise LinearError(
                f"create: the first attempt of {title!r} lost its answer, and "
                f"{len(mine)} cards with that title were made since — "
                f"{', '.join(n.get('identifier') or '?' for n in mine)}. Adopting "
                "none and sending nothing more: a person decides which one stays."
            )
        if not mine:
            return None
        node = mine[0]
        return {"issueCreate": {"success": True, "issue": {
            "id": node["id"], "identifier": node["identifier"], "url": node["url"]}}}

    return landed


def _create_card(team_id: str, title: str, description: str, labels: list[str],
                 blockers: list[str], *, parent_id: str | None = None,
                 project_id: str | None = None, lane: str = "Planning") -> None:
    """Create a validated card in `lane` with its labels and blockedBy
    relations, and print the receipt. `parent_id=None` creates a PARENTLESS card
    — the one-off route has no epic to hang under (DRE-2754). `project_id=None`
    sends no `projectId`, and the card lands in no project.

    `lane` defaults to Planning, the lane Planning owns (DRE-2858): a card this
    seam mints has not been classified, has no shape stamp and carries no
    routing verdict, so landing it in Queued puts unproven work in the lane the
    rest of the system reads as ready. The ONE caller that passes something else
    is `cmd_subissue` — see the note there.

    Never an epic in `epic_todo_gate.TODO` (DRE-5316): a new card can be an epic only by an
    `[EPIC]` title, and one is refused before anything is written. Nor with a
    label no agent may apply (DRE-6361) — `cmd_oneoff` asks first and
    `child_labels_from` drops one, so this is the backstop for a caller that
    did neither."""
    refuse_agent_labels("create", title, labels)
    refused = epic_todo_gate.refusal("new card", lane, title, False, (), None)
    if refused is not None:
        raise LinearError(f"create REFUSED ({title!r}): {refused}")
    sid = state_id(team_id, lane)
    label_ids = _team_label_ids(team_id, labels)
    card_input = {
        "teamId": team_id,
        "title": title,
        "description": description,
        "stateId": sid,
        "labelIds": label_ids,
    }
    if parent_id is not None:
        card_input["parentId"] = parent_id
    if project_id is not None:
        card_input["projectId"] = project_id
    # The card a lost answer made is adopted, not made twice (DRE-6839): the
    # blockers, the operator hold and the receipt below all name it.
    began = datetime.now(UTC)
    data = gql(
        """mutation($input: IssueCreateInput!) {
             issueCreate(input: $input) { success issue { id identifier url } } }""",
        {"input": card_input},
        landed=_card_look(title, began, parent_id),
    )
    issue = data["issueCreate"]["issue"]
    rel = _add_blocked_by(issue["id"], blockers) if blockers else []
    extra = f" labels={','.join(labels)}"
    extra += f" blockedBy={','.join(rel)}" if rel else ""
    print(f"created {issue['identifier']} {issue['url']}{extra}")
    return issue


def _file_operator_hold(issue: dict, labels) -> None:
    """File a card the planner created as an operator step HELD, under a
    reason the sweep lifts (DRE-6428).

    The planner files an operator step as `needs-human` + `no-code`
    (`briefs/planner.md`). The labels alone are a hold with no stamp, which
    reads `manual`, and nothing lifts a `manual` hold — the card sat in the queue
    forever (DRE-6408). So a card carrying the pair is marked `operator-step`
    and its hold stamped `operator-step`: the sweep lifts it once every blocker
    is terminal and carries the card to Hand-work (DRE-6426, DRE-6427).

    `cmd_subissue` and `cmd_oneoff` only. Never `create_card`: the model
    adoption question card is created through it already held, under its own
    `manual` row in `config/holds.json`, and is a decision, not a step.

    Never raises. The card exists by now, so a failure here must not read as
    the create failing — a retry would file it twice. It says so on stderr
    instead, and the card reads `manual` until somebody stamps it."""
    import hold
    import routing_verdict

    low = {str(label).strip().lower() for label in labels or ()}
    if hold.HOLD_LABEL not in low or NO_CODE_LABEL not in low:
        return
    card = issue["identifier"]
    stamp = hold.stamp_line(hold.OPERATOR_STEP_REASON, None, "linear_ops.py")
    try:
        if routing_verdict.OPERATOR_STEP_LABEL not in low:
            add_label(card, routing_verdict.OPERATOR_STEP_LABEL)
        hold.apply(card, hold.OPERATOR_STEP_REASON, None, "linear_ops.py")
    except Exception as exc:  # noqa: BLE001 — the card is filed; say what is missing
        print(f"{card}: filed, but NOT held as an operator step ({exc}) — its "
              f"hold reads manual until stamped: python3 scripts/hold.py apply "
              f"{card} --reason {hold.OPERATOR_STEP_REASON} --by linear_ops.py",
              file=sys.stderr)
        return
    print(f"{card}: filed as an operator step — {stamp}")


def cmd_subissue(parent_identifier: str, title: str, description_file: str, *flags) -> dict:
    # Extra flags: --label <name> (repeatable), --blocked-by DRE-N,DRE-M, and
    # --epic (DRE-4698) — the child is itself an epic, owned by the planner.
    epic = EPIC_FLAG in flags
    extra_labels, cli_blockers = _parse_flags(tuple(f for f in flags if f != EPIC_FLAG))

    # 0 — A CHILD EPIC IS ASKED FOR BY THE FLAG AND THE TITLE TOGETHER, or not
    # at all (DRE-4698). Judged on the arguments alone, so it refuses before
    # anything is read or written.
    refusal = epic_child_refusal(title, epic, extra_labels)
    if refusal is not None:
        raise LinearError(f"subissue REJECTED ({title!r}): {refusal}")

    parent = get_issue(parent_identifier)

    # 1 — INLINE REAL CONTENTS (never the path).
    description = _card_body(description_file)

    # 2 — LABELS: inherit repo:<slug> + role from the parent epic, plus any
    # explicit --label. No child is ever created label-less. A child epic
    # inherits agent:planner in place of the build role, and an explicit repo:
    # label replaces the parent's.
    parent_labels = _issue_label_names(parent["id"])
    child_labels = child_labels_from(parent_labels, list(extra_labels), epic=epic)

    # 2b — A CARD HAS NO CHILDREN (DRE-2739). Refuse BEFORE any write: giving a
    # plain card sub-issues silently reclassifies it as an epic (validate_card
    # reads children as epic-ness) and reconcile then never promotes it. The
    # refusal names that consequence and the sibling route that works.
    # The free test comes first — a title that already says [EPIC] cannot be
    # reclassified by one more child. Only then is the parent's SHAPE STAMP
    # read (DRE-2843), and only if that does not settle it is the children read
    # bought. The stamp is what carries the planner's own path now: `agent:planner`
    # used to short-circuit this and it is not an answer to "is this an epic" —
    # it says who owns the card, and reading it as epic-ness stamped every
    # one-off FLEET by default (DRE-3038).
    if not mid_epic.is_epic(parent.get("title"), has_children=False):
        shape = _stamped_shape(parent_identifier)
        if not mid_epic.is_epic(parent.get("title"), False, shape):
            refusal = mid_epic.subissue_refusal(
                parent.get("title"), _issue_has_children(parent["id"]), shape
            )
            if refusal is not None:
                raise LinearError(f"subissue REJECTED ({title!r}): {refusal}")

    # 3 — ORDERING → relations: union of the body's **Blocked by:** line and any
    # --blocked-by flag. Never block on the parent epic (it deadlocks the gate).
    blockers = [
        b for b in parse_blocked_by(description) + list(cli_blockers)
        if b.upper() != parent_identifier.upper()
    ]
    # de-dup, order-preserving
    blockers = list(dict.fromkeys(b.upper() for b in blockers))

    # 4 — GUARD before creating: reject a broken child, do NOT create it. The
    # child must carry a resolvable repo and an agent:* role once the inherited
    # labels are applied.
    _reject_unless_creatable(
        "subissue", title, description, child_labels,
        "The parent epic must carry a repo:<slug> label so children inherit it "
        "(DRE-1699: the repo LABEL is the source of truth — no **Repo:** stamp "
        "needed).",
        blockers,
    )

    # 5 — CREATE, under the epic, in the queue lane, `Queued`. The children sit
    # there while the epic is still pre-approval, and the guard leaves them alone
    # until the epic passes Planning exit (DRE-2754 — see scripts/lane_scope.py).
    #
    # THE ONE ROUTE THROUGH `_create_card` THAT LANDS IN `Queued` AND NOT IN
    # PLANNING, the deliberate exception to the Planning default (DRE-2858). A
    # child's approval is its epic's — the CEO moved that epic, and that decision
    # covers everything under it (DRE-1893) — so a child owes no classification
    # of its own and never passes through Planning separately. It is also the
    # lane the sweep looks in: `reconcile.promote_ready` reads an epic's children
    # in the queue lane, and a child carrying no routing verdict promotes exactly
    # as before. Children created anywhere else are children nothing ever
    # promotes.
    #
    # The name is `lane_contract.QUEUE_LANE`, never a literal (DRE-6744): the
    # planning exit's destination, which is the lane `Queued` replaces until
    # DRE-6742 moves the exit, and the sweep reads children through
    # `QUEUE_LANES` (DRE-6743) — so the lane written here and the lanes read
    # there agree under either exit, by construction.
    #
    # RETURNED, not just printed: the mid-epic route needs the identifier it
    # just created so it can record the growth on the epic in the same motion
    # (DRE-2739, consumed at mid_epic.py:483). The CLI path ignores the value,
    # so behaviour there is unchanged.
    #
    # IN THE PARENT'S PROJECT (DRE-7675): the Initiatives page counts a
    # project's work by the cards in it, so a child in no project is work that
    # page never shows. A child epic inherits it too, and its own children in
    # turn. A parent in no project gives a child in none — nothing guesses one.
    project = parent.get("project") or {}
    issue = _create_card(parent["team"]["id"], title, description, child_labels,
                         blockers, parent_id=parent["id"],
                         project_id=project.get("id"), lane=QUEUE_LANE)
    # 6 — AN OPERATOR STEP IS FILED HELD, under a reason the sweep lifts
    # (DRE-6428).
    _file_operator_hold(issue, child_labels)
    return issue


def cmd_oneoff(title: str, description_file: str, *flags) -> dict:
    """Create a PARENTLESS card in Planning — the one-off route's producer.

    `cmd_subissue` requires a parent and takes the child's `repo:` label from
    `parent_inherited_labels()`. A one-off has no parent by definition, so it
    had no API and no source for the `repo:` label that DRE-2744 makes the only
    routing key. Here the plan supplies the labels directly:

        linear_ops.py oneoff "<title>" <desc-file> \\
          --label repo:<slug> --label initiative:<x> --label agent:engineer

    Same body path-guard, same validate_card gate and same **Blocked by:** →
    relation handling as a planned child (DRE-2754). It lands in Planning, not
    Queued (DRE-2858): a card minted here has been through nobody's Planning
    run — it carries no shape stamp and no routing verdict, and the sweep
    refuses a parentless card without one anyway, so the queue was a lane it
    could only sit in. Planning is where the classification it is missing is
    made.
    """
    description = _card_body(description_file)
    labels, cli_blockers = _parse_flags(flags)
    # A one-off inherits nothing, so its labels are exactly what the caller
    # named — refused here, before the blocker reads (DRE-6361).
    refuse_agent_labels("oneoff", title, labels)

    # ORDERING → relations: union of the body's **Blocked by:** line and the
    # flag. No parent epic to strip out — a one-off has none.
    blockers = list(dict.fromkeys(
        b.upper() for b in parse_blocked_by(description) + list(cli_blockers)
    ))

    _reject_unless_creatable(
        "oneoff", title, description, labels,
        "A one-off inherits nothing, so the PLAN must supply every label: "
        "--label repo:<slug> --label agent:<role>.",
        blockers,
    )

    teams = gql('{ teams(filter: {key: {eq: "DRE"}}) { nodes { id } } }')
    issue = _create_card(teams["teams"]["nodes"][0]["id"], title, description,
                         labels, blockers)
    _file_operator_hold(issue, labels)
    # RETURNED, as `cmd_subissue` returns its child: the mirror check's
    # refusal (DRE-6496) names the card it filed on the promote-channel run.
    return issue


def _parse_flags(flags) -> tuple[list[str], list[str]]:
    """Parse --label <name> (repeatable) and --blocked-by DRE-N,DRE-M from the
    trailing CLI args. Pure; returns (labels, blocker_ids)."""
    labels: list[str] = []
    blockers: list[str] = []
    it = iter(flags)
    for tok in it:
        if tok == "--label":
            labels.append(next(it))
        elif tok == "--blocked-by":
            blockers.extend(d.upper() for d in _DRE_RE.findall(next(it)))
    return labels, blockers


def _issue_has_children(issue_id: str) -> bool:
    """Does this issue already have sub-issues? The third leg of the epic test
    (DRE-2739): a parent that already has children is already an epic, so one
    more child changes nothing about what it is."""
    data = gql(
        """query($id: String!) { issue(id: $id) { children { nodes { id } } } }""",
        {"id": issue_id},
    )
    issue = data.get("issue") or {}
    return bool((issue.get("children") or {}).get("nodes"))


def _stamped_shape(identifier: str) -> str | None:
    """The planning shape stamped on a card (DRE-2843), or None.

    The second leg of the epic test, and the one that replaced `agent:planner`
    (DRE-3038): the stamp says what the card IS. The tolerant read itself is
    `routing_verdict.shape_of` — ONE definition, because every caller that
    decides epic-ness owes the same answer — and this only buys the comments.
    Never raises: an unreadable read is "nothing has classified this", which is
    the case the title and the children answer.
    """
    import routing_verdict

    try:
        return routing_verdict.shape_of(comment_bodies(identifier))
    except Exception as exc:  # noqa: BLE001 — an unreadable stamp is no stamp
        print(f"{identifier}: could not read a planning shape ({exc})", file=sys.stderr)
        return None


def _issue_label_names(issue_id: str) -> list[str]:
    """The label names currently on an issue (by node id)."""
    data = gql(
        """query($id: String!) { issue(id: $id) { labels { nodes { name } } } }""",
        {"id": issue_id},
    )
    issue = data.get("issue") or {}
    return [n["name"] for n in (issue.get("labels") or {}).get("nodes", [])]


def required_repo_slug(flags) -> str:
    """The `--repo <slug>` a `create` call MUST carry, validated against the
    routing snapshot (DRE-2680). Pure; raises `LinearError` rather than
    returning a fallback.

    Required, never defaulted, and that is the whole point. Every card this
    seam minted arrived with no labels whatsoever, so the medic's, the repair
    rail's, the since-retired channel watcher's and drift sweep's own failure
    reports carried nothing that told the pipeline what to do with them — and
    under the front door a card's `repo:` label is the only product key, so
    they landed in Planning and could not leave it. A default would read to a
    caller exactly like the defect it replaces: everything looks fine and the
    label is silently absent. A required argument makes an unlabelled call
    impossible to write.

    An unrecognised slug is refused HERE, before the card exists. The relay does
    catch one later — it comments with the bad value and parks the card — but a
    failure report that has to be rescued by hand is the failure report not
    arriving. The valid set is `validate_card.VALID_SLUGS`, derived from
    config/repo-map.json, so onboarding a repo is a data edit and this seam
    follows it with no code change.
    """
    slug = ""
    it = iter(flags)
    for tok in it:
        if tok == "--repo":
            slug = next(it, "").strip()
    return validated_repo_slug(slug)


def validated_repo_slug(slug: str) -> str:
    """The same check, for a caller that already HAS the slug as a value
    (`create_card`) rather than as a CLI flag. One refusal, two seams."""
    import validate_card

    valid = ", ".join(sorted(validate_card.VALID_SLUGS))
    if not slug:
        raise LinearError(
            "create REFUSED: --repo <slug> is required. A card minted without a "
            "repo:<slug> label carries no product key, so the readiness gate "
            f"cannot route it and it cannot leave Planning. Valid slugs: {valid}."
        )
    if slug not in validate_card.VALID_SLUGS:
        raise LinearError(
            f"create REFUSED: --repo {slug!r} is not a repo the pipeline serves, "
            f"so nothing could route the card. Valid slugs: {valid}."
        )
    return slug


def cmd_create(title: str, description_file: str, *flags: str) -> None:
    """Create a standalone card in Planning — the seam the medic, red-main-repair,
    model-adoption and nightly-watch mint a card through.

    `--repo <slug>` is REQUIRED and becomes the card's `repo:<slug>` label; see
    `required_repo_slug` for why it is required rather than defaulted. The
    caller always knows the answer — the workflow that failed knows its own
    repository. An `agent:*` label is deliberately NOT set: these are diagnosis
    cards whose role depends on what failed, and guessing one would be worse
    than the readiness gate inferring it.

    Planning, not Triage (DRE-2858). Triage is the BROKEN-CARD lane and only
    that: an unroutable `repo:` label, an archived repo, a card the readiness
    guard has returned three times. A pipeline failure or a failed model trial is
    new WORK, correctly formed and owing a classification — which is Planning's
    question, not Triage's. A caller that genuinely wants the broken-card lane
    still says so itself, in its own step (red-main-repair.yml does).

    `--label <name>` (repeatable) and `--lane <name>` extend it without moving
    either default (DRE-3533): the red-main repair loop files a card for the
    repair its agent is ALREADY building, so that one needs the role and marks
    the readiness gate reads, and it belongs in a working lane rather than
    Planning — a card that entered a start lane would be dispatched by the relay onto
    work an agent is already doing."""
    slug = required_repo_slug(flags)
    labels, _ = _parse_flags(flags)
    with open(description_file) as f:
        description = f.read()
    create_card(title, description, repo_slug=slug, labels=labels,
                lane=_flag_value(flags, "--lane") or CREATE_LANE)


#: The lane `create` lands a card in unless the caller names another one.
#: Planning, not Queued or Triage — see `cmd_create` for why (DRE-2858). A
#: NAMED value because readers depend on it: the medic's duplicate search
#: (`find_open`, by title and open-ness since Stage 2 fix #23) must see the
#: lane this seam writes, and `tests/test_workflow_prompt_lanes.py` binds the
#: two together by reading this constant.
CREATE_LANE = "Planning"


def _flag_value(flags, name: str) -> str:
    """The value of a single-valued trailing flag, or "" when absent."""
    it = iter(flags)
    for tok in it:
        if tok == name:
            return next(it, "").strip()
    return ""


def create_card(title: str, description: str, *, repo_slug: str,
                labels=(), lane: str = CREATE_LANE) -> dict:
    """Create a standalone card and RETURN the issue (identifier + url).

    The callable behind `cmd_create`. A caller that must go on to stamp a
    routing verdict, comment, or name a branch after the card needs the
    identifier back — printing it and returning None makes the value reachable
    only by parsing our own receipt out of a log (DRE-3533).

    The `repo:<slug>` label is applied first and always; `labels` ride after it
    in the order given, deduplicated by `_team_label_ids`.

    Never an epic in `epic_todo_gate.TODO` (DRE-5316), refused as `_create_card` refuses it.
    Never a label no agent may apply (DRE-6361), refused before any request.
    """
    refuse_agent_labels("create", title, labels)
    refused = epic_todo_gate.refusal("new card", lane, title, False, (), None)
    if refused is not None:
        raise LinearError(f"create REFUSED ({title!r}): {refused}")
    slug = validated_repo_slug(repo_slug)
    teams = gql('{ teams(filter: {key: {eq: "DRE"}}) { nodes { id } } }')
    team_id = teams["teams"]["nodes"][0]["id"]
    # Deduplicated here, not only inside _team_label_ids: a caller that names
    # the whole label set (repair_card does, so its answer is readable in one
    # place) would otherwise print `repo:<slug>` twice in a receipt whose write
    # carried it once.
    names = list(dict.fromkeys([f"repo:{slug}", *labels]))
    # A `find_open` before this call cannot see the card a lost answer is
    # about to make; the look can (DRE-6839).
    began = datetime.now(UTC)
    data = gql(
        """mutation($input: IssueCreateInput!) {
             issueCreate(input: $input) { success issue { id identifier url } } }""",
        {
            "input": {
                "teamId": team_id,
                "title": title,
                "description": description,
                "stateId": state_id(team_id, lane),
                "labelIds": _team_label_ids(team_id, names),
            }
        },
        landed=_card_look(title, began),
    )
    issue = data["issueCreate"]["issue"]
    print(f"created {issue['identifier']} {issue['url']} "
          f"labels={','.join(names)} lane={lane}")
    return issue


def cmd_find_open(title: str) -> None:
    """Print the identifier of an existing card with exactly `title` that is
    not completed/canceled, else print nothing. red-main-repair.yml calls
    this before creating an escalation/triage card so duplicate failure
    events for the same red main never mint duplicate cards; terminal cards
    deliberately don't count — a re-broken main deserves a fresh card."""
    found = find_open(title)
    if found:
        print(found)


def find_open(title: str) -> str | None:
    """The identifier of a non-terminal card with exactly `title`, or None.

    The value behind `cmd_find_open`, for a Python caller (`repair_card.py`)
    that must decide between reusing that card and creating one — one query,
    one answer, not a printed line somebody parses back.

    It stays on Linear (DRE-8898): the door serves its fleet-wide search to the sweeps alone."""
    data = gql(
        """query($t: String!) {
             issues(filter: {
               title: {eq: $t},
               state: {type: {nin: ["completed", "canceled"]}}
             }, first: 1) { nodes { identifier } } }""",
        {"t": title},
    )
    nodes = data["issues"]["nodes"]
    return nodes[0]["identifier"] if nodes else None


def cmd_find_open_prefix(prefix: str) -> None:
    """Print the identifier of the OLDEST open card whose title starts with
    `prefix`, else print nothing — `find-open` for a title nobody can spell in
    advance."""
    found = find_open_prefix(prefix)
    if found:
        print(found["identifier"])


def find_open_prefix(prefix: str) -> dict | None:
    """The OLDEST non-terminal DRE card whose title STARTS WITH `prefix`.

    `find_open` above matches a title exactly, which is all the red-main repair
    loop needs — its card is titled from the workflow that broke. The
    fleet-outage card (DRE-3433/DRE-3435) cannot be looked up that way: its
    title carries the first crash's clock time and its run and repo counts, and
    it is REWRITTEN on every append. The prefix is the only stable part of it,
    so the prefix is what the sweep finds its own card by.

    Returns the card itself — `identifier`, `createdAt`, `description`, `url`
    and the shared comment window — because the caller reconstructs the ledger
    from the description AND the comments, and printing an identifier would
    only buy the rest of it back one request later.

    `duplicates` carries the NEWER open matches, oldest first. They are a real
    state: two repos' sweeps can cross the threshold in the same minute and
    each file a card, and the caller's remedy is to append to the oldest and
    cancel the rest. Answering with the oldest alone would leave the second
    alarm standing with nothing able to see it.

    OLDEST rather than newest, and sorted here rather than in the query:
    Linear's `orderBy` takes one of two named fields with a direction this
    query has no way to state, so the order that matters is applied where it
    can be read. `first: 20` is a fleet-wide alarm's whole plausible range —
    there is one outage at a time, and a listing that ever filled this would
    itself be the finding.

    It stays on Linear (DRE-8898): the door serves its fleet-wide search to the sweeps alone.
    """
    data = gql(
        """query($prefix: String!) {
             issues(first: 20, filter: {
               team: {key: {eq: "DRE"}},
               title: {startsWith: $prefix},
               state: {type: {nin: ["completed", "canceled"]}}
             }) { nodes { identifier createdAt description url %s } } }"""
        % COMMENT_WINDOW_GQL,
        {"prefix": prefix},
    )
    nodes = sorted(
        (data.get("issues") or {}).get("nodes") or [],
        key=lambda n: n.get("createdAt") or "",
    )
    if not nodes:
        return None
    return {**nodes[0], "duplicates": nodes[1:]}


def repo_cards_by_title_prefix(prefix: str, *, repo_slug: str,
                               since: datetime) -> list[dict]:
    """Every DRE card carrying `repo:<repo_slug>` whose title STARTS WITH
    `prefix` and that was created at or after `since`, in ANY state.

    `[{"identifier", "title", "description", "state", "createdAt",
    "completedAt"}]`, `state` as its name. The repair sweep's memory of
    earlier failures (DRE-6870): a repair
    card lists the tests that failed, and a Canceled one is a failure main
    passed on its own — so every state on purpose, unlike `find_open_prefix`.

    `title` and `completedAt` serve the failure tally (DRE-8635): it keeps
    the cards whose title EQUALS its key, since a prefix also matches a longer
    branch name, and names the day a Done card closed.

    Paged to exhaustion through `gql_paged`: measured 2026-10-06 to 10-10,
    the two busiest repos had 27 red mains between them in five days, so two
    weeks of one repo's cards can outrun a single page. A page cut short
    would drop the OLDER cards — exactly the earlier Canceled one this read
    exists to find — and the sweep would miss the repeat with nothing saying
    so.
    """
    nodes = gql_paged(
        """query($prefix: String!, $label: String!, $since: DateTimeOrDuration!,
                 $after: String) {
             issues(first: 100, after: $after, filter: {
               team: {key: {eq: "DRE"}},
               title: {startsWith: $prefix},
               labels: {name: {eqIgnoreCase: $label}},
               createdAt: {gte: $since}
             }) { nodes { identifier title description createdAt completedAt
                          state { name } }
                  pageInfo { hasNextPage endCursor } } }""",
        {"prefix": prefix, "label": f"repo:{repo_slug}",
         "since": since.isoformat()},
    )
    return [
        {
            "identifier": node.get("identifier") or "",
            "title": node.get("title") or "",
            "description": node.get("description") or "",
            "state": (node.get("state") or {}).get("name") or "",
            "createdAt": node.get("createdAt") or "",
            "completedAt": node.get("completedAt") or "",
        }
        for node in nodes
    ]


def _opens_with_pr_url(description: str, prefix: str, pr_url: str) -> bool:
    """A line of `description` opens `<prefix><<pr_url>>` — or Linear's stored
    shape of it, `<prefix>[<pr_url>](<<pr_url>>)`: Linear keeps a `<url>`
    autolink as a markdown link (DRE-9522's description, read 2026-12-02)."""
    written = (f"{prefix}<{pr_url}>", f"{prefix}[{pr_url}](<{pr_url}>)", f"{prefix}[{pr_url}]({pr_url})")
    return any(line.strip().startswith(written) for line in description.splitlines())


def find_by_pr_url(pr_url: str, *, prefix: str = "**Pull request:** ") -> str | None:
    """The OLDEST DRE card with a description line that opens
    `<prefix><<pr_url>>`, in ANY state, or None — the idempotency key of the
    dependabot filer (DRE-3665) and of the takeover filer (DRE-9540).

    Every state on purpose, unlike `find_open`: the question is "was a card
    ever filed for this pull request", and a Canceled card whose pull request
    was re-opened is exactly the one that must be found rather than re-filed.

    `contains` is a substring test, so `.../pull/12` is inside `.../pull/123`;
    the card body writes the URL delimited (`<url>`, see
    `dependabot_card.card_body`) and the match is confirmed here on the
    delimited form, on the line that names it. The default prefix is the line
    `dependabot_card.card_body` writes; a takeover card writes
    `dependabot_takeover.TAKES_OVER_PREFIX` instead, so each lookup finds its
    own card and never the other's, and a URL quoted in prose is neither's.
    Oldest first, sorted here for the same reason `find_open_prefix` sorts:
    the order that matters is applied where it can be read.
    """
    data = gql(
        """query($u: String!) {
             issues(first: 20, filter: {
               team: {key: {eq: "DRE"}},
               description: {contains: $u}
             }) { nodes { identifier createdAt description } } }""",
        {"u": pr_url},
    )
    exact = [
        n for n in (data.get("issues") or {}).get("nodes") or []
        if _opens_with_pr_url(n.get("description") or "", prefix, pr_url)
    ]
    exact.sort(key=lambda n: n.get("createdAt") or "")
    return exact[0]["identifier"] if exact else None


def cmd_state_of(identifier: str) -> None:
    """The card's workflow state name, read fresh — a read, never a write.

    `plan.yml` asks it whether a returned child of an epic really was canceled
    after its split (DRE-5242): the absence of an escalation reason is not
    proof the planner did anything, and the card's own state is."""
    print((get_issue(identifier, fresh=True).get("state") or {}).get("name") or "")


def children_of(identifier: str, *, relations: bool = False,
                fresh: bool = False) -> list[dict]:
    """Every child of `identifier`, archived ones left out, oldest `createdAt`
    first, then identifier — each a `/cards` node: off the door's `children`
    read at repo scope (DRE-9555), else its Linear copy,
    `door_reads.linear_children`, which puts its answer in the same order.
    `relations` only for a reader that prints a blocker.

    `fresh` reads the copy and never the door. The door's `children` read
    takes an age bound and no floor, and its `as_of` trails real time, so a
    FRESH answer can predate a child created seconds before it: a reader
    checking the children this job just created passes it (`--fresh`).

    The four children commands read through here. None of them has a phase
    to skip — each answers a workflow step — so a `linear-hold` reads the
    copy under one `read-door:` line, as `card_via_door` reads a card, and is
    named in one `read-fallback:` line, `read=children`, before it (DRE-9823).
    `fresh` is no fallback and prints none."""
    import door_reads

    lops = sys.modules[__name__]
    if fresh:
        return door_reads.linear_children(identifier, relations=relations, lops=lops)
    try:
        return door_reads.children(identifier, relations=relations, lops=lops)
    except bureau_read.ReadUnknown as held:
        print(f"read-door: {identifier}'s children unknown ({held.reason}) — read from "
              "Linear: a children read has no phase to skip", file=sys.stderr)
        bureau_read.note_fallback("children", held.reason)
        return door_reads.linear_children(identifier, relations=relations, lops=lops)


#: The one flag the four children commands take: read Linear, not the door.
CHILDREN_FRESH_FLAG = "--fresh"


def _children_args(command: str, args: tuple) -> tuple[str, bool]:
    """`(identifier, fresh)` off a children command's arguments: one card,
    and `--fresh` before or after it. Anything else raises `LinearError`
    before anything is read."""
    flags = [a for a in args if str(a).startswith("--")]
    unknown = [f for f in flags if f != CHILDREN_FRESH_FLAG]
    if unknown:
        raise LinearError(f"{command}: unknown flag(s) {unknown}")
    cards = [a for a in args if not str(a).startswith("--")]
    if len(cards) != 1:
        raise LinearError(f"{command}: name one card, then {CHILDREN_FRESH_FLAG} "
                          f"if the read checks this job's own creates (got {list(args)})")
    return cards[0], CHILDREN_FRESH_FLAG in flags


def cmd_children(*args: str) -> None:
    """Print how many children the card has (`children_of`; `--fresh` reads
    Linear)."""
    identifier, fresh = _children_args("children", args)
    print(len(children_of(identifier, fresh=fresh)))


# ── The pass's read cache (DRE-3236, absorbing DRE-3175) ─────────────────────
# A reconcile pass reads the whole board once — the comment window below inline
# on every card (DRE-2929) — and then, wherever a helper took an IDENTIFIER
# rather than the card, went back to Linear for the same comments: one request
# per refused Backlog card (`_surface_once` → count_comments), one per escalated
# Intake card, one per epic thread, one per liveness check. On the card's
# fixture that was 265 of a 284-request sweep, and the sweep was the fleet's
# biggest single spender of its 2,500-an-hour quota (DRE-3202's table).
#
# So the board reads REMEMBER what they selected, per pass, and every reader
# below that takes an identifier is served from that memory. Three rules:
#
#   * The cache is a PASS's. It is empty and inert until `open_pass()` — which
#     only `reconcile.main()` calls — so `count-comments`, `dump-comments` and
#     every CLI caller outside a sweep make exactly the request they always
#     made, and see the same COMMENT_WINDOW window they always did.
#     `reset_pass_cache()` closes it (reconcile.reset_sweep_cards, and the
#     test conftest through it).
#   * A cached thread answers a reader only if it CARRIES the field the reader
#     needs — `body` for the counters, `createdAt` for the clocks, `user` for
#     authorship. The board reads select all three (COMMENT_FIELDS); a read
#     that selected less misses, and the miss buys the thread rather than a
#     wrong answer.
#   * An inline window that is PARTIAL (Linear says `hasNextPage`, or — from
#     a read that did not ask — COMMENT_WINDOW nodes) is not the thread. It is
#     not cached from the board read; the first reader that asks pays ONE
#     paged read of the whole thread, oldest first, and that is cached for the
#     pass. Inside a sweep a busy card's readers therefore see its entire
#     history rather than a fifty-comment window — the direction every reader
#     wants: a receipt outside the window still counts as posted, and "the
#     oldest comment carrying X" really is the oldest.
#
# WHICH FIFTY THE WINDOW IS, and WHICH WAY ROUND (DRE-3250) ───────────────────
# Measured against the live API on 2026-09-06 (DRE-3060, 47 comments) and again
# on 2026-09-08: Linear orders a card's comments NEWEST FIRST. `first: 3`
# answered 09-06, 09-05, 09-04; `last: 3` answered the three OLDEST, ascending.
#
# So the window asks `first:` — the fifty NEWEST — and `window_nodes()` below
# reverses them ONCE, into the oldest→newest order every reader in this repo
# documents and is written against. The window used to ask `last:`, which on a
# newest-first connection is the fifty OLDEST: every "latest" read in the
# pipeline — the newest routing verdict, the newest critic marker, the newest
# run receipt, the medic's park receipt, the watchdogs' proof-of-life — would
# have gone stale on the first card to cross fifty comments, silently, and
# answered with a fact from a spent cycle rather than with nothing.
#
# `hasNextPage` is the right way round for THIS direction: on a newest-first
# window it means OLDER comments lie beyond it. (On the old `last:` window that
# fact was `hasPreviousPage`, and the pages walked `before:` toward the newest.)
#
# A write invalidates: `cmd_comment` drops the card's cached thread, so a
# receipt this pass posts is on the card when this pass next counts receipts.
COMMENT_WINDOW = 50
#: The ONE comment selection every reader here shares. The board reads in
#: reconcile.py select it inline; the miss path below selects it per card.
COMMENT_FIELDS = "body createdAt user { id }"
#: The ONE comment window, and the ONE place its DIRECTION is decided. Every
#: read of a card's comments in this repo interpolates this string — the board
#: reads, the per-card thread read, the medic's park read, the cutover's
#: population read — so the direction cannot drift between them, and a reader
#: cannot quietly re-derive which fifty it is looking at.
COMMENT_WINDOW_GQL = (
    "comments(first: %d) { pageInfo { hasNextPage endCursor } nodes { %s } }"
    % (COMMENT_WINDOW, COMMENT_FIELDS)
)


def window_nodes(comments: dict | None) -> list[dict]:
    """One inline comment window's nodes, OLDEST→NEWEST.

    THE one place the API's newest-first order becomes the order every reader
    in this repo is written against — `count_comments`'s "the last marker in
    the list is the most recent reset", `first_comment_at`'s "the oldest
    comment carrying X", `agent_run_alive`'s walk back from the newest receipt.
    Reverse it anywhere else too and a reader gets its own private ordering.
    """
    return list(reversed(list((comments or {}).get("nodes") or [])))


def window_is_partial(comments: dict | None) -> bool:
    """Does the card hold comments this window does not?

    `hasNextPage` on a `first:` (newest-first) window means OLDER comments lie
    beyond it — the right way round for the direction COMMENT_WINDOW_GQL asks
    in. A read that did not select pageInfo falls back to the older test: a
    window filled to COMMENT_WINDOW is not provably the whole thread.
    """
    info = (comments or {}).get("pageInfo")
    if info is not None and "hasNextPage" in info:
        return bool(info.get("hasNextPage"))
    return len(list((comments or {}).get("nodes") or [])) >= COMMENT_WINDOW

_pass: dict = {"open": False, "threads": {}, "viewer": None, "viewer_read": False}


def open_pass() -> None:
    """Start a pass: an empty cache the board reads may now fill."""
    _pass.update(open=True, threads={}, viewer=None, viewer_read=False)


def reset_pass_cache() -> None:
    """Drop the pass: the cache is empty and inert until the next open_pass()."""
    _pass.update(open=False, threads={}, viewer=None, viewer_read=False)


def remember_comments(identifier: str, comments: dict | None) -> None:
    """Cache one card's inline comment window off a board read, oldest→newest.

    A window Linear reports as partial (`window_is_partial`) is not
    remembered: the first reader that asks pays one paged read instead.
    Inert outside a pass.
    """
    if not _pass["open"] or not identifier or comments is None:
        return
    if window_is_partial(comments):
        _pass["threads"].pop(identifier, None)
        return
    _pass["threads"][identifier] = window_nodes(comments)


def _cached_thread(identifier: str, needs: tuple[str, ...]) -> list[dict] | None:
    """The cached thread, only if every node carries every field in `needs`."""
    nodes = _pass["threads"].get(identifier)
    if nodes is None:
        return None
    if all(all(field in node for field in needs) for node in nodes):
        return nodes
    return None


# The rest of a busy card's thread, in pages of 100 toward the OLDEST: `first:`
# with `after:` the previous page's endCursor, which is the direction Linear's
# newest-first ordering makes "the next hundred beyond these" (see the block
# comment above — measured, not assumed).
_OLDER_PAGE_QUERY = """query($id: String!, $after: String!) { issue(id: $id) {
     comments(first: 100, after: $after) { pageInfo { hasNextPage endCursor }
       nodes { %s } } } }""" % COMMENT_FIELDS


def _door_thread(identifier: str, *, whole: bool) -> list[dict] | None:
    """The card's comments off the read door, oldest→newest, or None
    (DRE-8898). The whole thread for `whole` and inside a pass, which the
    door answers FRESH only when it marks the thread whole; the
    COMMENT_WINDOW window otherwise. The door's nodes arrive newest-first, as
    Linear's do, so they go through `window_nodes` like every window here."""
    served = card_via_door(identifier,
                           comments="all" if whole or _pass["open"] else COMMENT_WINDOW)
    if served is None:
        return None
    node, _read = served
    return window_nodes(node.get("comments"))


def _fetch_thread(identifier: str, *, whole: bool = False,
                  door: bool = True) -> tuple[list[dict], None]:
    """`(nodes, None)`: the card's comments oldest→newest. The second half is
    always None: who this key is stays on `viewer_id()` (DRE-9172), so a
    reader that needs it asks there.

    Off the read door first when the step opts in (`card_via_door`,
    DRE-8898), else the door's Linear copy, `door_reads.linear_cards`
    (DRE-9310), with the comments it read before. `door=False` reads the copy
    whatever the step says.

    The COMMENT_WINDOW window always — the fifty NEWEST, which is the read
    every caller outside a pass gets by default and all it gets. The whole
    thread inside a pass, or when a caller asks for `whole` (`comments="all"`
    on the copy, which walks the pages toward the oldest only when Linear says
    there are some, and stops on a missing or repeated cursor). The comments
    arrive newest-first, so they are reversed once, through `window_nodes`,
    into the order every reader documents.

    `whole` exists for a reader whose ANSWER is wrong on a truncated thread
    rather than merely stale (DRE-3370): the groomer's drain reads the CEO's
    approval and one comment per per-card decision off a proposal card, and the
    approval is the OLDEST of them — the first thing to fall out of the window
    on a card the CEO has excluded a handful of rows from. A drain reading the
    newest fifty would refuse a batch it was looking at. It is opt-in because
    it costs a request per hundred comments, and every other reader here wants
    the recent history the window is.
    """
    import door_reads

    if door:
        nodes = _door_thread(identifier, whole=whole)
        if nodes is not None:
            return nodes, None
    found = door_reads.linear_cards(
        [identifier], comments="all" if whole or _pass["open"] else COMMENT_WINDOW,
        lops=sys.modules[__name__])
    return window_nodes((found[0] if found else {}).get("comments")), None


def _thread(identifier: str, *needs: str, whole: bool = False) -> list[dict]:
    """The card's comment nodes for a reader that needs `needs`: from the
    pass's cache when it carries them, else ONE read — cached for the pass.
    Never asks who the viewer is; only `comment_records` needs that.
    `whole` pages past the window, as `_thread_and_viewer`'s does."""
    cached = _cached_thread(identifier, needs)
    if cached is not None:
        return cached
    nodes, me = _fetch_thread(identifier, whole=whole)
    _remember(identifier, nodes, me)
    return nodes


def _thread_and_viewer(identifier: str, *needs: str, whole: bool = False,
                       door: bool = True) -> tuple[list[dict], str | None]:
    """`_thread`, plus the viewer — always off `viewer_id()` (DRE-8898,
    DRE-9172): the door's viewer is the console's key, never this one, and
    the door's Linear copy reads no viewer. `door=False` reads the copy on a
    miss whatever the step says.

    `whole` pages past the window even outside a sweep's pass. A cache HIT is
    still served: nothing is ever cached partial (`remember_comments` drops a
    window Linear reports as incomplete, and `_fetch_thread` inside a pass
    already walked to the oldest), so a hit is the whole thread by
    construction.
    """
    cached = _cached_thread(identifier, needs)
    if cached is not None:
        return cached, viewer_id()
    nodes, _none = _fetch_thread(identifier, whole=whole, door=door)
    _remember(identifier, nodes, None)
    return nodes, viewer_id()


def _remember(identifier: str, nodes: list[dict], me: str | None) -> None:
    """Cache a fetched thread — and the viewer it came with — for the pass.
    A viewer Linear did not name stays unknown rather than being cached as
    nobody: the next reader that needs one asks."""
    if not _pass["open"]:
        return
    _pass["threads"][identifier] = nodes
    if me:
        _pass.update(viewer=me, viewer_read=True)


def viewer_id() -> str | None:
    """Who `LINEAR_API_KEY` is — read at most once per pass, and outside a
    pass at most once per process and bucket (DRE-8898), keyed by
    `spending_bucket()`, so a process that fell back to another key asks
    again. A viewer Linear did not name is asked again next time. A thread
    read names no viewer since DRE-9310 (the door's Linear copy reads none),
    so `comment_records` asks here, once per process and bucket.

    It stays on Linear (DRE-8898): authorship is judged against this
    process's own key, and the door's viewer is the console's."""
    if _pass["open"] and _pass["viewer_read"]:
        return _pass["viewer"]
    bucket = spending_bucket()
    if not _pass["open"] and bucket in _budget["viewers"]:
        return _budget["viewers"][bucket]
    me = ((gql("query { viewer { id } }") or {}).get("viewer") or {}).get("id")
    if _pass["open"] and me:
        _pass.update(viewer=me, viewer_read=True)
    elif me:
        _budget["viewers"][bucket] = me
    return me


def comment_timeline(identifier: str, *, whole_thread: bool = False) -> list[dict]:
    """`[{"body", "createdAt"}]`, oldest→newest — the liveness check's read
    (reconcile.agent_run_alive), served from the pass's board read.

    `whole_thread` pages past the window, as `comment_bodies` does: the
    planning exit retires every verdict a re-planned card carried (DRE-4884),
    and a verdict past the window that it did not see would stay live."""
    nodes = _thread(identifier, "body", "createdAt", whole=whole_thread)
    return [
        {"body": c.get("body") or "", "createdAt": c.get("createdAt") or ""}
        for c in nodes
    ]


def count_comments(identifier: str, needle: str, *, since: str | None = None) -> int:
    """How many comments on the card contain `needle`. Used by agent-task's
    dead-run requeue cap (an agent ending with no PR and no blocker note).

    `since` — count only the comments AFTER the most recent one containing this
    marker. THE ONE definition of reset-aware counting; every death count in the
    pipeline routes through here, so the cap cannot drift between the two
    reconcile sites and the in-run Report step.

    Why it exists: the dead-run cap is counted by substring-matching comments,
    and nothing reset the count — not even a human un-parking the card. The hold
    comment itself carries `dead-run-requeue`, so a released card walked back in
    with its whole exhausted history and re-held on its FIRST subsequent death
    (DRE-2308/2309/2310, held by a fleet-wide model misconfiguration that had
    nothing to do with the cards). `linear_ops.py unpark` posts
    `dead_run.RESET_TAG` and this argument makes the counter honour it.

    Substring counting means the two markers must never contain one another —
    see dead_run.RESET_TAG's note and the tests that pin both directions.

    `since` changes WHICH of the fetched comments count, never HOW MANY are
    read. With `since=None` (the generic uses: MERGED_NOT_CLOSED_MARKER, the
    bad-blocker tag) the behaviour is byte-identical to before.

    The fetch is the COMMENT_WINDOW window — the fifty NEWEST comments,
    oldest→newest (DRE-3250), which is what "the LAST marker in the list is the
    most recent reset" below needs: a reset outside the window is a reset this
    counter cannot honour, and the newest fifty are where a live one is. Inside
    a sweep the bodies come off the pass's board read, and a card past the
    window is read whole (DRE-3236) — see the cache above.
    """
    bodies = [(c.get("body") or "") for c in _thread(identifier, "body")]
    if since:
        # Oldest→newest, so the LAST marker in the list is the most recent reset.
        for i in range(len(bodies) - 1, -1, -1):
            if since in bodies[i]:
                bodies = bodies[i + 1:]
                break
    return sum(1 for body in bodies if needle in body)


def cmd_count_comments(identifier: str, needle: str, *flags: str) -> None:
    """`count-comments <DRE-N> <needle> [--since <marker>]` — see count_comments."""
    since = None
    if "--since" in flags:
        i = flags.index("--since")
        if i + 1 < len(flags):
            since = flags[i + 1]
    print(count_comments(identifier, needle, since=since))


def first_comment_at(identifier: str, needle: str) -> str | None:
    """When the OLDEST comment containing `needle` was posted, ISO — or None.

    "How long has this stood?" is a question only the record can answer, and
    the record is the receipt the first sweep that noticed posted. The sweep's
    prose-defect escalation (DRE-2676) reads its own comment's age rather than
    inferring one from an adjacent signal — the console-honesty rule, applied
    to a clock: elapsed time since the card was updated, or since the sweep
    started, would each answer a question nobody asked.

    OLDEST, not newest: `_surface_once` posts exactly one of these, so the two
    agree today — but if a reset ever re-arms the notice, "since it was first
    said" is the age that means what the caller thinks it means.

    Same window every other reader here uses: the fifty NEWEST comments,
    oldest→newest (DRE-3250). On a thread longer than the window, and outside a
    sweep's pass, "the oldest carrying the marker" is therefore the oldest one
    IN THE WINDOW — an age that can only read younger than the truth, never
    older, so the notice is re-surfaced sooner rather than suppressed longer.
    Inside a pass the paged read reaches the true oldest (DRE-3236).

    None when no comment carries the marker, which callers must treat as
    UNKNOWN rather than as zero: nothing has been ignored if nothing was ever
    said.
    """
    for node in _thread(identifier, "body", "createdAt"):  # oldest -> newest
        if needle in (node.get("body") or ""):
            return node.get("createdAt") or None
    return None


def comment_bodies(identifier: str, *, whole_thread: bool = False) -> list[str]:
    """All comment bodies on the card, oldest→newest — the fifty NEWEST on a
    thread longer than the window (DRE-3250), which is the half every caller
    here wants. Used by the model-fallback selector (DRE-1354) to read which
    model each prior attempt used / died on. Inside a sweep, served from the
    pass's board read, and a busy card is read whole (DRE-3236).

    `whole_thread` pages past the window, as `comment_records` does, for a
    reader a truncated thread makes WRONG (DRE-3370). The shape stamp is one
    (DRE-5644): it is written once, when a card enters Planning, and a busy
    epic buries it. On 2026-10-02 DRE-3698's stamp was the 51st newest comment
    when the planning classifier read the thread at 12:32 PT, so the classifier
    read the epic as unclassified, and its failed self-check parked it in
    Green Light as a CEO decision."""
    return [c.get("body") or "" for c in _thread(identifier, "body", whole=whole_thread)]


def comment_records(identifier: str, *, whole_thread: bool = False,
                    door: bool = True) -> list[dict]:
    """Every comment on the card WITH who wrote it, oldest→newest.

    `[{"body": str, "authored_by_pipeline": bool}]`. The one authorship fact
    anything downstream needs: every unattended write — the relay, reconcile,
    the planner, every agent — goes through the FLEET key, which resolves to
    the one fleet user `Agent-Bureau` (declared in
    `config/linear-identities.json`, held to by
    `scripts/check_linear_identities.py check`, DRE-3172). So "the pipeline
    wrote this" is exactly "the fleet user wrote this", and `authored_by_pipeline`
    is true only for comments the fleet user wrote. A comment from anyone else
    on the card — the operator's own tools writing as `bureau-tools`, a
    teammate, a guest with comment access — resolves to a different user, and
    an integration's comment has no `user` at all, which is the same rule
    README already states for break-glass labels: "a marker applied by a bot
    actor (an integration we do not own) is not honored."

    This is computed from the key this process runs under: `viewer` is whoever
    `LINEAR_API_KEY` is. In a workflow that is the fleet; on the operator's
    machine it is `bureau-tools`, and a fleet-written marker then reads as
    "someone else's" — the safe direction, the same as an unknown viewer.

    Why it exists (DRE-2721 review): `plan_critic.py` counts a plan's review
    rounds out of markers in this thread, and `comment_bodies` selected bodies
    and nothing else — so a marker nobody could attribute was a credential
    anyone could mint. Two stray comments carrying the marker line overrode a
    real critic rejection and promoted an epic's children to build; one
    carrying the cycle boundary refunded a budget that had been spent. Neither
    needs a hostile actor: `standards/plan-critic.md`'s worked example is a
    literal boundary line.

    An unknown viewer vouches for nobody. That is the safe direction: the round
    history reads as absent rather than as whatever a stranger wrote.

    Inside a sweep the thread comes off the pass's board read, which selects
    `user { id }` for exactly this reader (DRE-3236), and the viewer is read
    once per pass — so the authorship fact is the same one the dedicated
    query carried, at the cost of one request per pass instead of one per epic.
    In `BUREAU_READ=on` a thread past the fifty-comment window is in the cache
    too, off the read door's whole-thread (`comments=all`) answer, when the
    sweep asked for it (`reconcile._door_epic_threads`, DRE-5850).

    The thread may come from the read door outside the cache too, in a step
    that names `BUREAU_READ_CARD_MAX_AGE` (`card_via_door`, DRE-8898): a
    whole thread only when the door marks it whole, and only an answer at or
    after the card's floor. A thread the door could not serve is read from
    Linear here, as in `off`. The VIEWER never comes from the door: the
    door's is the console's key, and `authored_by_pipeline` is judged against
    this process's own, Linear's `viewer { id }` (`viewer_id`).

    `whole_thread` pages past the fifty-comment window outside a pass too, for
    a reader whose answer a truncated thread makes WRONG rather than stale —
    see `_fetch_thread` (DRE-3370, the groomer's drain).

    `door=False` never asks the read door, whatever the step names: for a
    reader whose comment is seconds old, younger than any copy the door holds
    and written by another job, so no floor of this job's can demand it — the
    plan gate's skip receipts (DRE-11553).

    `created_at` is Linear's own stamp on the comment (DRE-3754). The groomer
    holds a console receipt's signed time against it — the comment's time, not
    the reader's clock, so a week-old decision still verifies when the drain
    reads it and a copy posted later does not. None when Linear named none.
    """
    # `door` is passed only when it is False, so a default call reaches
    # `_thread_and_viewer` exactly as it did before DRE-11553 — the shape
    # every test stand-in for it was written against.
    only_off = {} if door else {"door": False}
    nodes, me = _thread_and_viewer(identifier, "body", "user", "createdAt",
                                   whole=whole_thread, **only_off)
    rows = []
    for c in nodes:
        author = (c.get("user") or {}).get("id")
        rows.append({
            "body": c.get("body") or "",
            "authored_by_pipeline": bool(me) and author == me,
            "created_at": c.get("createdAt") or None,
        })
    return rows


def cmd_dump_comments(identifier: str, *flags: str) -> None:
    """`dump-comments <DRE-N> [--with-authors]`.

    Bare: the card's comment bodies as a JSON array (oldest→newest) so the
    workflow can feed them to model_fallback.py without a second API client.

    `--with-authors`: the same thread as `comment_records` rows instead, for
    callers that read a machine record out of it and must know who wrote it.

    That read is the WHOLE thread, never the fifty-comment window (DRE-5639).
    Every caller is a plan-critic gate in plan.yml, and each one reads a
    record that a truncated thread makes WRONG rather than stale, which is
    exactly the case `whole_thread` exists for (DRE-3370). `pre_passed` reads
    the first critic's word across attempts, and the bound and
    `activate-cycle` read back to the attempt's boundary. On 2026-10-02 the
    window cost two approved epics. DRE-3698 parked at 11:52 PT after the
    second critic passed it, because its first-critic PASS (23:52 PT the
    night before) had scrolled out. DRE-3624's 11:43 PT re-approval at the
    bound opened no fresh attempt, because the round that spent the bound had
    scrolled out too. This departs from the window every other reader here
    takes, on purpose. The cost is one more request per hundred comments
    beyond the first fifty, on a handful of dumps per plan run.
    """
    if "--with-authors" in flags:
        print(json.dumps(comment_records(identifier, whole_thread=True)))
        return
    print(json.dumps(comment_bodies(identifier)))


def _team_label_id(team_id: str, name: str) -> str | None:
    """ID of the team label named `name` (case-insensitive), or None."""
    data = gql(
        """query($teamId: String!) { team(id: $teamId) {
             labels(first: 250) { nodes { id name } } } }""",
        {"teamId": team_id},
    )
    for node in data["team"]["labels"]["nodes"]:
        if node["name"].lower() == name.lower():
            return node["id"]
    return None


def agent_label_refusal(label_name: str) -> str | None:
    """Why the pipeline must never write this label itself, or None.

    Two labels qualify. `hand-built` (DRE-6361) is the CEO's own mark, and his
    rule of 2026-10-07 is that it comes from him and nobody else — so it is
    refused here, where a writer added tomorrow meets it before any request,
    rather than discovered on the board. Taking it OFF is not refused:
    `remove_label` never asks, because clearing a stale mark is the
    migration's job.

    `break-glass` (DRE-2737) is an OPERATOR
    action — an agent that could bypass the intake gate would eventually
    bypass it for a reason that seemed good at the time, which is the entire
    failure class the intake wave addresses. Actor identity cannot enforce
    that: the fleet writes as `Agent-Bureau` and the operator's tools as
    `bureau-tools` (`config/linear-identities.json`, DRE-3172), but an
    operator ACTION is a person's hand in Linear, and a script running under
    either key is not that — so the enforcement lives at the WRITE SEAM instead:
    the label-writing paths below refuse it. The pipeline's own
    `break-glass:used` receipt is a different label and stays writable — the
    gate has to be able to record a bypass.
    """
    import break_glass  # local: keeps the label constants in one module
    import routing_verdict  # local, the same way

    name = (label_name or "").strip().lower()
    if name == break_glass.MARKER:
        return (
            f"'{break_glass.MARKER}' is an operator action and no agent may "
            "apply it — the marker must be applied by hand, in Linear, by a "
            "person (DRE-2737)"
        )
    if name == routing_verdict.HAND_BUILT_LABEL:
        return (
            f"'{routing_verdict.HAND_BUILT_LABEL}' is the CEO's own mark and "
            "nothing in the pipeline may apply it — his rule of 2026-10-07: "
            "\"It shouldn't come from anybody else.\" Mark a person's card "
            f"'{routing_verdict.OPERATOR_STEP_LABEL}' instead (DRE-6361)"
        )
    return None


def refuse_agent_labels(kind: str, title: str, labels) -> None:
    """Raise before any request if `labels` names one no agent may apply.

    The create paths' half of the seam (DRE-6361): `add_label` refuses one
    label, and a card minted with an explicit `--label` resolves its names into
    `labelIds` without passing through it, so `create_card` and `cmd_oneoff`
    ask here first, in the same words."""
    for label in labels or ():
        refusal = agent_label_refusal(label)
        if refusal is not None:
            raise LinearError(f"{kind} REFUSED ({title!r}): {refusal}")


def child_labels_from(parent_labels: list[str], extra_labels: list[str],
                      epic: bool = False) -> list[str]:
    """The full label set for a planner-created child: what it inherits from
    its parent epic plus any explicit --label, minus anything no agent may
    apply. One operator action must not open the gate for a whole epic's worth
    of cards nobody looked at, so the marker is dropped here (loudly) rather
    than inherited or passed through — and so is the CEO's `hand-built`
    (DRE-6361): his mark on an epic is his word about that epic, never about
    the children a planner cuts under it.

    For a child EPIC (`epic=True`, DRE-4698) an explicit `repo:` label
    REPLACES the inherited one rather than joining it: a child epic's files may
    live in another repo than its parent's (DRE-4669's children were cut
    across two), and a container labelled for two repos routes to neither
    cleanly."""
    extra = list(extra_labels or [])
    inherited = parent_inherited_labels(parent_labels, epic=epic)
    repos = [l for l in extra if l.lower().startswith("repo:")] if epic else []
    if repos:
        inherited = repos + [l for l in inherited if not l.startswith("repo:")]
    if epic:
        # The role is already inherited; `--label agent:planner` beside the
        # flag is the same fact twice, not a second label.
        extra = [l for l in extra if l not in repos and l.lower() != EPIC_CHILD_ROLE]
    # The parent's own copy is never inherited (parent_inherited_labels keeps
    # only repo, initiative and role), but it is said out loud, not silently.
    for label in parent_labels or []:
        refusal = agent_label_refusal(label)
        if refusal is not None:
            print(f"  ! not inheriting label {label!r} from the parent: {refusal}",
                  file=sys.stderr)
    out: list[str] = []
    for label in inherited + extra:
        refusal = agent_label_refusal(label)
        if refusal is not None:
            print(f"  ! dropping label {label!r} from the child: {refusal}", file=sys.stderr)
            continue
        out.append(label)
    return out


def add_label(identifier: str, label_name: str) -> None:
    """Attach `label_name` to a card, creating the team label if it doesn't
    exist yet. Idempotent: a no-op if the card already carries it.

    Used by the dead/hung-run hold (DRE-1403): stamping 'needs-human' lets the
    reconcile sweep and the promotion gate recognise a card a human must look
    at and leave it untouched until the label is removed.

    Refuses every label no agent may apply (agent_label_refusal) BEFORE any
    API call — this function is the fleet's single label-writing path on an
    existing card, which is what makes the refusal an enforcement rather than
    a convention. The create paths ask the same question
    (`refuse_agent_labels`).
    """
    refusal = agent_label_refusal(label_name)
    if refusal is not None:
        raise LinearError(f"refusing to label {identifier}: {refusal}")
    data = gql(
        """query($id: String!) { issue(id: $id) {
             id team { id } labels { nodes { id name } } } }""",
        {"id": identifier},
    )
    issue = data["issue"]
    existing = issue["labels"]["nodes"]
    if any(lbl["name"].lower() == label_name.lower() for lbl in existing):
        print(f"{identifier} already has label {label_name!r}")
        return
    team_id = issue["team"]["id"]
    label_id = _team_label_id(team_id, label_name)
    if label_id is None:
        created = gql(
            """mutation($input: IssueLabelCreateInput!) {
                 issueLabelCreate(input: $input) { issueLabel { id } } }""",
            {"input": {"name": label_name, "teamId": team_id}},
        )
        label_id = created["issueLabelCreate"]["issueLabel"]["id"]
    label_ids = [lbl["id"] for lbl in existing] + [label_id]
    data = gql(
        """mutation($id: String!, $input: IssueUpdateInput!) {
             issueUpdate(id: $id, input: $input) { success } }""",
        {"id": issue["id"], "input": {"labelIds": label_ids}},
    )
    _note_own_write(identifier, data, "issueUpdate")
    print(f"{identifier} + label {label_name!r}")


def remove_label(identifier: str, label_name: str) -> None:
    """Detach `label_name` from a card. Idempotent: a no-op if the card does
    not carry it (and never an error if the team label doesn't exist).

    The generic inverse of add_label — kept available for any label the pipeline
    needs to clear. (It once cleared the `proposed` propose-gate marker; that
    hard-stop machinery was retired with the escalate-by-exception model,
    DRE-1655/1662, but the helper remains useful and stays.)
    """
    data = gql(
        """query($id: String!) { issue(id: $id) {
             id labels { nodes { id name } } } }""",
        {"id": identifier},
    )
    issue = data["issue"]
    existing = issue["labels"]["nodes"]
    if not any(lbl["name"].lower() == label_name.lower() for lbl in existing):
        print(f"{identifier} has no label {label_name!r} — nothing to remove")
        return
    label_ids = [
        lbl["id"] for lbl in existing if lbl["name"].lower() != label_name.lower()
    ]
    data = gql(
        """mutation($id: String!, $input: IssueUpdateInput!) {
             issueUpdate(id: $id, input: $input) { success } }""",
        {"id": issue["id"], "input": {"labelIds": label_ids}},
    )
    _note_own_write(identifier, data, "issueUpdate")
    print(f"{identifier} − label {label_name!r}")


def cmd_unpark(identifier: str, note: str = "") -> None:
    """Release a held card back into the pipeline WITH a fresh death budget.

    Three writes, in this order, and the order is the point:

      1. remove the `needs-human` hold label (idempotent),
      2. post the `dead-run-budget-reset` marker,
      3. move the card to the start lane, `lane_contract.START_LANE` (DRE-7109)
         — or, when it is already there, fire its build dispatch in place,
         because a same-lane write fires no webhook.

    The marker MUST land before the move or the fire: either is what
    re-dispatches the card, and the run it starts reads the death count. Post
    it after, and the fresh run races the reset and can still read the old,
    exhausted history.

    Step 3 is a plain transition, never `--park` — `--park` exists only to opt a
    deliberate Queued HOLD out of the DRE-1885 building-card reroute, which is
    the exact opposite of what this does.

    Idempotent enough to re-run: a card without the label just skips step 1, and
    a second marker simply becomes the new reset point.
    """
    remove_label(identifier, _HOLD_LABEL)
    cmd_comment(identifier, dead_run.reset_comment(note))
    start = lane_contract.START_LANE
    if cmd_state(identifier, start, restart=True):
        print(f"{identifier} un-parked — death budget reset, back in {start}")
    else:
        print(f"{identifier} NOT restarted — the death budget is reset, but the "
              f"build was not started in {start!r} (the line above says why)")


def cmd_description(identifier: str) -> None:
    """Print a card's raw description (markdown) to stdout.

    Used by the visual-QA stage (DRE-1481): the **Design:** ref lives in the
    card description, which is the authoritative source (the PR body is
    agent-authored and not guaranteed to quote it verbatim). Prints nothing
    (not an error) for a description-less card so callers can treat empty as
    "no design ref".

    Off the read door first when the step opts in (`card_via_door`,
    DRE-8898), else the door's Linear copy, `door_reads.linear_cards`
    (DRE-9310), with the one comment the door is asked for.
    """
    import door_reads

    served = card_via_door(identifier, comments=1)
    if served is not None:
        sys.stdout.write(served[0].get("description") or "")
        return
    found = door_reads.linear_cards([identifier], comments=1, lops=sys.modules[__name__])
    sys.stdout.write((found[0] if found else {}).get("description") or "")


def cmd_child_descriptions(*args: str) -> None:
    """Print every child card's description, one after another.

    The plan run reads these to decide whether an epic is UI work (DRE-2720):
    a child carrying a `**Design:**` ref is EVIDENCE the epic builds screens,
    where the plan's own prose is only a claim. A childless epic or a
    body-less child prints nothing, so the caller reads "no design refs".

    The children are `children_of`'s, oldest first (DRE-9555), and `--fresh`
    reads Linear. An epic Linear returns no card for is not childless: the
    copy raises `LinearError` for it, so the step fails rather than read "no
    design refs" off a card it could not read.
    """
    identifier, fresh = _children_args("child-descriptions", args)
    for node in children_of(identifier, fresh=fresh):
        body = (node or {}).get("description") or ""
        if body:
            sys.stdout.write(body.rstrip("\n") + "\n")


def child_json_records(nodes: list) -> list:
    """The `children-json` records for `nodes`.

    Pure (no I/O) so the shape the plan critics read is pinned by test rather
    than by a live board. Same degrade-quietly contract as every other reader
    here: a node with no body, no labels or no parent produces a record with
    empty ones, never an exception in the middle of a planning run.
    """
    out = []
    for node in nodes or []:
        node = node or {}
        out.append({
            "identifier": node.get("identifier"),
            "body": node.get("description") or "",
            "labels": [
                (l or {}).get("name") or ""
                for l in ((node.get("labels") or {}).get("nodes")) or []
            ],
            "parent": ((node.get("parent") or {}).get("identifier")) or "",
            "state": ((node.get("state") or {}).get("name")) or "",
        })
    return out


def cmd_children_json(*args: str) -> None:
    """Every child card as `{"identifier", "body", "labels", "parent", "state"}`
    records, as a JSON array.

    `child-descriptions` concatenates the bodies, which is right for the
    "is this UI work?" question and useless for anything that has to say WHICH
    card is wrong. The plan critics (DRE-2721) report per card — "DRE-9001
    carries no acceptance criteria" — so they need the identity beside the
    body, and `plan_critic.py mechanical` reads exactly this shape on stdin.

    The LABELS are here because the repo a card builds in is carried by its
    `repo:<slug>` label and by nothing else (standards/card-quality.md rule 1);
    the body stamp that label replaced is deprecated and the planner brief
    forbids writing it. Handed `{identifier, body}` only, the critic's repo
    check had nothing but a body regex for the forbidden line — so it flagged
    all five of DRE-3019's correctly-built children as "names no repo"
    (DRE-3040). The PARENT rides along because a card the critic is told to
    report on belongs to an epic, and a record that cannot say which one leaves
    the critic inferring it.

    The STATE is here because a critic handed a card's text and the repository
    reads the text as an instruction and the tree as evidence, and has no way
    of knowing the card is already DELIVERED (DRE-3243). DRE-3164's round 2
    sent a sound plan back for "DRE-3210's entire deliverable already exists,
    fully implemented, on main" — DRE-3210 was Done, merged the evening
    before, and a Done card describing the work it delivered is the normal
    shape of every Done card. That send-back was the second of two, so the
    epic hit the bound and parked on a finding that was not a gap.

    The children are `children_of`'s, oldest first, read without their
    relations: this prints no blocker (DRE-9555). `--fresh` reads Linear.
    """
    identifier, fresh = _children_args("children-json", args)
    print(json.dumps(child_json_records(children_of(identifier, fresh=fresh))))


def child_detail_records(nodes: list) -> list:
    """The `children-detail` records for `nodes`, IN CREATION ORDER.

    Pure (no I/O) so the ordering and the relation filter are pinned by test
    rather than by a live board. Two things it does that the raw nodes do not:

      * **sorts by `createdAt` ascending.** "The proof card is the epic's last
        child" (DRE-2746, DRE-3669) is only meaningful against a stable order,
        and the planner creates the proof card last. Sorted here rather than asked for with an
        `orderBy`, so the answer does not depend on which direction Linear
        happens to paginate a connection in.
      * **reads `blocked_by` off the FORMAL `blocks` relations only** — the
        same source the sweep's gate honours (`prose_blockers.relation_blockers`),
        and since DRE-2676 the ONLY source anything honours. A `**Blocked by:**`
        body line documents the relation; it cannot create one, and one the
        board does not back is a defect in the card (DRE-2670, DRE-2676).
    """
    out = []
    for node in nodes or []:
        node = node or {}
        relations = ((node.get("inverseRelations") or {}).get("nodes")) or []
        out.append({
            "identifier": node.get("identifier"),
            "title": node.get("title") or "",
            "body": node.get("description") or "",
            "labels": [
                (l or {}).get("name") or ""
                for l in ((node.get("labels") or {}).get("nodes")) or []
            ],
            "blocked_by": [
                ((r or {}).get("issue") or {}).get("identifier")
                for r in relations
                if (r or {}).get("type") == "blocks"
                and ((r or {}).get("issue") or {}).get("identifier")
            ],
            "created_at": node.get("createdAt") or "",
        })
    return sorted(out, key=lambda r: (r["created_at"], r["identifier"] or ""))


def cmd_children_detail(*args: str) -> None:
    """Every child card as a full record, as a JSON array in creation order.

    `children-json` answers "which card is wrong" for the plan critics and
    carries only identity and body. The proof/demo gate (DRE-2746) asks three
    more questions of the same cards — what is this card called, what labels
    does it carry, and what formally blocks it — so it gets its own read rather
    than widening the critics' one with fields they never look at.

    The children are `children_of`'s with their relations — the one children
    command that prints a blocker (DRE-9555). `--fresh` reads Linear.
    """
    identifier, fresh = _children_args("children-detail", args)
    print(json.dumps(child_detail_records(
        children_of(identifier, relations=True, fresh=fresh))))


def cmd_epics_in_flight(*flags: str, states=None) -> None:
    """Every epic in flight, as `{"identifier", "title", "state"}` records.

    The second critic's cross-epic sight (DRE-2721 D3). An epic is a
    card WITH CHILDREN — Linear-native parent/child, never a label
    (standards/card-quality.md) — so the child count is fetched and filtered
    here rather than guessed from a title convention.

    The states are `plan_critic.IN_FLIGHT_EPIC_STATES`, imported rather than
    restated: the critic's charter tells the CEO exactly which lanes it looked
    in, and a second copy of that tuple here would let the sentence and the
    query drift apart.

    `--sight` (the CLI flag) reads `plan_critic.SIGHT_STATES` instead — the
    in-flight lanes plus Planning, where a plan under review sits (DRE-5276,
    DRE-5278). `states` is the same choice for a Python caller; given, it wins.
    Neither given is exactly today's query.
    """
    import plan_critic

    unknown = [f for f in flags if f != "--sight"]
    if unknown:
        raise LinearError(f"epics-in-flight: unknown flag(s) {unknown}")
    if states is None:
        states = (plan_critic.SIGHT_STATES if "--sight" in flags
                  else plan_critic.IN_FLIGHT_EPIC_STATES)
    nodes = gql_paged(
        """query($states: [String!]!, $after: String) {
             issues(first: 100, after: $after, filter: {
               team: {key: {eq: "DRE"}},
               state: {name: {in: $states}}
             }) { nodes {
               identifier title state { name } children { nodes { id } }
             } pageInfo { hasNextPage endCursor } } }""",
        {"states": list(states)},
    )
    print(json.dumps([
        {
            "identifier": n.get("identifier"),
            "title": n.get("title"),
            "state": (n.get("state") or {}).get("name"),
        }
        for n in nodes
        if ((n.get("children") or {}).get("nodes"))
    ]))


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    try:
        if cmd in ("comment", "set-description"):
            args = body_from_file(args)
        {
            "state": cmd_state,
            "advance": cmd_advance,
            "comment": cmd_comment,
            "actor": cmd_actor,
            "proof-waiting": cmd_proof_waiting,
            "proof-waiting-until": cmd_proof_waiting_until,
            "proof-observed": cmd_proof_observed,
            "card-done": cmd_card_done,
            "set-description": set_description,
            "subissue": cmd_subissue,
            "oneoff": cmd_oneoff,
            "create": cmd_create,
            "find-open": cmd_find_open,
            "find-open-prefix": cmd_find_open_prefix,
            "children": cmd_children,
            "state-of": cmd_state_of,
            "count-comments": cmd_count_comments,
            "unpark": cmd_unpark,
            "dump-comments": cmd_dump_comments,
            "add-label": add_label,
            "remove-label": remove_label,
            "description": cmd_description,
            "child-descriptions": cmd_child_descriptions,
            "children-json": cmd_children_json,
            "children-detail": cmd_children_detail,
            "epics-in-flight": cmd_epics_in_flight,
        }[cmd](*args)
    except LinearError as e:
        # The ONLY process abort: explicit, at top level, CLI-only. Library
        # importers (reconcile above all) get a catchable exception instead.
        sys.exit(str(e))
