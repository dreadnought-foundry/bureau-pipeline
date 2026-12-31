#!/usr/bin/env python3
"""The read door's client: the pipeline reads the board from OUR database (#5).

Stage 2 moves the pipeline's board reads off Linear and onto the console's
record of it. Reconcile is the first reader (~640 Linear requests an hour, most
of them the same board re-read); the console serves the same rows from the
table the Linear feed already keeps current. This module is the one door the
pipeline reads it through. Stdlib only — it runs inside every reusable workflow.

## What a caller gets, and what it never gets

`board()`, `cards()`, `dependents()` and `workflow_states()` each return a
`DoorRead` whose `nodes` are byte-compatible with what the same reader takes
from Linear's GraphQL — the field paths are declared below and pinned against
the live GraphQL selections by `tests/test_read_door_shape_parity.py`.

Every one of them either returns the WHOLE answer or raises `ReadUnknown`.
There is no partial answer: a missing card, a missing field, a lane the door
did not affirm, an age past the caller's limit — each is UNKNOWN, and the
caller falls back to Linear for that read. "The door could not say" is never
allowed to read as "there is nothing there" (the confident empty that once let
an empty In Progress lane promote twelve cards at once, Stage 2 review H2).

## When the door is not used

* `BUREAU_READ` is `off` (the default). Read ONCE per process, printed, and
  never re-read: a run keeps the mode it started in (Stage 2 item 35).
* After ONE failure — network, timeout, 5xx, 401/403, 429, a malformed answer —
  the door is not asked again for the rest of the run: every later read goes
  straight to Linear (design §3). One slow door must not cost a sweep eight
  seconds per read. A 401 on one of the four reads below is first asked once
  more, at once (the second ask, below); a second 401 stops the door as a
  first one did.

  The one exception is a `scope=fleet` board or search read answered 401,
  403 or 404 (DRE-5848, DRE-7236) — and since DRE-9552 a `scope=fleet`
  children, lane-history or comment-search read the same way. The door serves the fleet to steward
  repos only, and only once the console's `PIPELINE_READ_UNROUTED` is open,
  so a refusal there is the door declining that SCOPE to this repo, not the
  door failing: that one read is UNKNOWN (`refused` or `not-found`) and the
  door stays in use. A token the door really refuses is refused again on the
  next `scope=repo` read, which stops the door for the run as before.
* No OIDC token: the stub did not grant `id-token: write`. That is a fallback,
  never a red run.

  A model session (claude-code-action) is not handed the runner's
  `ACTIONS_ID_TOKEN_REQUEST_URL` and `ACTIONS_ID_TOKEN_REQUEST_TOKEN` even
  when the stub grants `id-token: write`, and it is never given them: with
  them it could mint a token for any audience, an AWS role's included, and
  it reads card text the pipeline treats as untrusted. The token broker,
  `scripts/read_token_broker.py` (DRE-9168), is the one way a session with no
  OIDC variables reaches the door. The job starts it before the model step,
  on 127.0.0.1, holding the variables itself, and it mints only door tokens
  — this module's audience, one fresh token per request, so the door's
  one-claim-per-`jti` rule still holds. `_mint` asks it only when
  `ACTIONS_ID_TOKEN_REQUEST_URL` is absent, and only when
  `BUREAU_READ_TOKEN_BROKER` (an `http://127.0.0.1:<port>/…` URL; any other
  host is refused) and `BUREAU_READ_TOKEN_BROKER_SECRET` are both set. Any
  broker failure is `no-token`, the detail naming the broker.

`BUREAU_READ_LINES_FILE=<path>` copies every line this module prints, and
every exit line `linear_ops` prints, to `<path>` as well, verbatim, one per
line — the tags are `LINES_FILE_TAGS`. A session's stderr lands in its
transcript, not the job log, so this file is how its read lines reach the
log: the job prints it after the model step, and only ever through
`read_token_broker.py print-lines`, which drops any line the session could
have forged. A failure to write the file never fails or slows the process.
A copy made while `BUREAU_READ_TEST_RUN` names, as a string, the very path
written ends ` origin=test-run` (DRE-9821): `tests/conftest.py` sets it to
the lines file a `pytest` session started with, so a build or fix session's
own test run is marked where it is copied, and `check_linear_budget.py`
counts it apart from the pipeline's readers. The line on stderr never
carries the mark, and a test that points the file at a path of its own
writes its lines unmarked.
* A `pull_request` or `pull_request_target` run (`GITHUB_EVENT_NAME`): the door
  refuses those tokens by design (its check 7, review S7), so the client never
  mints one or asks (BP-8) — with three exceptions. A `pull_request` run whose
  head branch (`GITHUB_HEAD_REF`) names a card sends the door the three reads
  it serves such a run: `/cards` for exactly that card (DRE-8812, agent-bureau
  DRE-8807) — QA Review's and Verify's card snapshot, and since DRE-8899 the
  `linear_ops` card reads of Linear Sync, QA Review and Verify steps that name
  a `BUREAU_READ_CARD_MAX_AGE` — and, since DRE-9170 (agent-bureau DRE-9166),
  `/workflow-states` and `/cards/<id>/dependents` for that same card: Linear
  Sync `card-done`'s lane lookup and, until DRE-9254, `merge_sweep_gate`'s
  dependents. Since DRE-9254 the gate runs only in the relay's card-done
  Reconcile pass, a `repository_dispatch` run, so no `pull_request` run asks
  for its own card's dependents today. The read is kept anyway: the door
  serves it, a client that sends it costs nothing until something asks, and
  retiring it is a change on the door's side as well as this one. Every
  other read on those runs — another card's dependents included — reads
  Linear exactly as before.

Every read that falls back to Linear in mode `on` is named by the client
itself, once, on stderr (DRE-8794):

    read-fallback: reader="<workflow> / <job> / <script>" read=<read> reason=<reason>

A reader that asks `enabled()` first and skips a stopped door calls no read
at all, so it names that fallback itself, through `note_fallback`, with the
reason the door stopped (DRE-8796) — the same line, once per read.

`<workflow>` is `GITHUB_WORKFLOW` (`local` when unset), `<job>` is
`GITHUB_JOB` (`-` when unset) and `<script>` is the basename of `sys.argv[0]`.
`<read>` is `board`, `cards`, `dependents`, `workflow-states` or `search` — the
five reads with a Linear copy behind them — or `children`, `lane-history` or
`comment-search`, the three DRE-9552 taught the client before any reader
moved onto them (asked in mode `on` only; `shadow` sends them nothing, as
`off` does) — and `<reason>` is the
`ReadUnknown.reason`, except that a `pull_request` run's refusal reads
`pull-request`. `fallbacks()` keeps the same `(reader, read, reason)` in order
for the sweep's alert. Mode `off` never asks the door and mode `shadow` reads
Linear by design, so neither prints it; a skip (below) is not a fallback; and
`planning_order()`, `split_history()`, `groom_removals()`, `open_alerts()`
and `mandates()` have no Linear copy to fall back to, so they never print it.

The client never names a skip, because a skip reads nothing. A reader that has
no phase to skip and reads the Linear copy on a `linear-hold` anyway must name
that read itself, through `note_fallback` with `reason=linear-hold`, before its
first request: a copy read with no line before it is a silent copy read.
DRE-9565 named the ones in the three steps DRE-9314's hour found silent —
`linear_ops._cards_via_door` (so `card_via_door`'s callers),
`reconcile._door_card` (its four callers), `reconcile.advance_unblocked_epics`
and `hygiene.newest_summary_digest`. DRE-9823 named the eleven more that
caught a skip and went on to the copy: the eight `door_reads.linear_*` copies
`validate_card._fetch_card`, `triage_repair._lineage`,
`review_rerun._cmd_dispatch`, `repair_card.read_card`, `proof_gap.epic_of`,
`groomer._drafts_to_post`, `linear_ops._redispatch_in_place` and
`agent_task_snapshot._workflow_states`; the two raw Linear reads
`operator_agent_apply._read_close` and `proof_overdue`'s
`LinearReads.proofs`, behind `DoorReads.proofs`; and
`linear_ops.children_of`'s `ReadUnknown` branch, `read=children` — its
`fresh` branch reads the copy on purpose, never the door, and is no fallback.
Each prints its one line before the copy's first request, `read=` the read
it stands in for. `tests/test_silent_copy_reads.py` keeps a new one out: it
walks every `scripts/*.py` with `ast`, and an `except ReadUnknown` handler
that reads the copy — a `door_reads.linear_*` copy, `gql` or `gql_paged`, or
a function of the same module that makes one — on a skip with no
`note_fallback` call before it fails the test, with its file, function and
line.

## Asked once more before the fallback (DRE-9250, DRE-9448)

An answer a few seconds behind, or one 401, is asked once more before the read
falls back: `stale` on `board`, `cards`, `dependents` and `workflow_states`
after the overage plus `ASK_AGAIN_SLACK_SECONDS`, capped at
`ASK_AGAIN_MAX_WAIT_SECONDS` (the slack alone for the door's own UNKNOWN); a
401 on those reads that is not a `scope=fleet` refusal, at once; and, in
`linear_ops.card_via_door`, an answer older than the card's floor — re-asked
after each answer's gap plus the slack, each wait capped at
`ASK_AGAIN_MAX_WAIT_SECONDS`, until an answer reaches the floor or the job's
budget is spent (DRE-9448). One second ask per read however many times the
door is asked, and `ASK_AGAIN_LIMIT` per process; never a skip, and never in
mode `off` or `shadow`. Each prints one line, `<s>` the first answer's gap and
`<w>` the read's total wait, and a read that still fails falls back exactly as
before, in one `read-fallback:` line with the first answer's reason:

    read-door: asked again read=<read> reason=<reason> trailing <s>s after <w>s — <served|fell back>

A `refused` line ends ` first="HTTP 401 <body>"`, the first 80 characters of
the first 401's body (`ask_again`; `docs/stage2-read-door-linear-ops.md`).

A floor wait first spends its floor's lag (DRE-9824): the store reaches an
instant 38 to 50 s after it on record (its `as_of` is never within 30 s of
now), so for `FLOOR_LAG_SECONDS` (60 s) after the floor — this job's own
write to the card, or the instant it was handed — the wait is not charged to
the job's budget (`floor_lag_left`), and a read of a card the job just wrote
leaves a later step's budget whole. The lag is the job's, once: every write
moves the floor to now, so the uncharged part of all the job's floor waits
together is at most one `FLOOR_LAG_SECONDS` (`_free_left`, the sum of the
record's `free`), and a job waits at most `ASK_AGAIN_JOB_MAX_WAIT_SECONDS` +
`FLOOR_LAG_SECONDS` (150 s) in all, half the shortest job timeout. The floor
is never lowered: an answer before it is still never served.

Every other wait, served or fell back, `stale` or `older-than-needed`, counts
against one budget for the whole GitHub Actions job,
`ASK_AGAIN_JOB_MAX_WAIT_SECONDS` (90 s): a job runs a process per step, so
the waits are recorded in `$RUNNER_TEMP/read-door-waits.jsonl`
(`ASK_AGAIN_WAITS_FILE`), one line per wait written before it starts, which
every step of the job shares and GitHub empties per job — kept in memory off
a runner. A line's `seconds` is the charged part alone; a floor wait's lag
part is its `free`. Before each wait the client sums the record and waits at most what
is left; with nothing left a second ask that would wait is not made — no
wait, no `asked again` line, no count against `ASK_AGAIN_LIMIT` — and the
read falls back at once. A record that cannot be read or written is named
once, and the process makes no second ask that waits; `refused` waits
nothing and is still asked. A read the door served counts once in `served()`
however many times it was asked.

## The one UNKNOWN that is not a fallback

`reason=linear-hold` means the console's Linear key is rate-limited — the same
bucket the fallback would spend. `ReadUnknown.skip` is True for it (and for a
429 while this process already knows its own key is held): the caller SKIPS the
phase this pass, says so in one line, and makes no Linear call for it (Stage 2
review H1). Falling back there would deepen the hold that caused it, fleet-wide.

## The contract the console door (agent-bureau AB-1) must match

Base: `$BUREAU_READ_URL` + `/api/v1/pipeline/<endpoint>`. https only, except a
loopback host (the cross-repo harness).

Headers on every request:
  `Authorization: Bearer <GitHub Actions OIDC JWT>` (audience
  `$BUREAU_READ_AUDIENCE`, default `DEFAULT_AUDIENCE` — the door's
  `PIPELINE_READ_AUDIENCE` default too), `X-Bureau-Max-Age: <seconds>`
  (always), `X-Bureau-Relations-Max-Age: <seconds>` (when `relations=1`),
  `Accept: application/json`. A FRESH token every request: the door claims
  each `jti` once (replay, S3).

Endpoints (query values comma-joined, URL-encoded; `relations` always SAID,
because the door serves relations when it is left out):
  GET /board?lanes=<L1,L2>&scope=repo|fleet&comments=50&relations=0|1
  GET /cards?ids=<DRE-1,…, 1-50>&comments=50|all&relations=0|1
      — `all`: every stored comment, and only a provably whole thread is FRESH
        to this client (`thread-incomplete` otherwise)
  GET /cards/<id>/dependents?lanes=<L>&comments=50&relations=1
      — the cards <id> blocks, in the lanes asked, as board nodes
  GET /workflow-states
  GET /search?term=<text>&first=<1-50>&scope=repo|fleet
      — the cards Linear's search would find for `term` (DRE-6100), each
        node exactly `{identifier, title, createdAt, state: {name}}`; a
        `scope=fleet` refusal is UNKNOWN for that one read, as on /board
        (`search()` says why)
  GET /cards/<id>/children?scope=repo|fleet&comments=<0-50>&relations=0|1
      — every child of <id>, in every lane held, `Archived` included, as
        `/cards` nodes, oldest first (DRE-9302; `children()` says why)
  GET /lane-history?ids=<DRE-1,…, 1-50>&first=<1-250>&scope=repo|fleet
      — one node per id asked, in order: its newest lane moves (DRE-9304;
        `lane_history()` says why)
  GET /comment-search?contains=<text>&since=<ISO-8601>[&until=…]
      [&starts_with=…][&label=…]&scope=repo|fleet
      — the matching comments, under `comments` with the door's `unproved`
        count and no `issues` (DRE-9301; `comment_search()` says why).
        A 404 on a `scope=repo` /children or /lane-history read is UNKNOWN
        `not-found` for that one read, and the door stays in use.
  GET /planning-order
      — the planner line's order (DRE-5807), outside the envelope below:
        `{"order": ["DRE-…", …], "set_at", "set_by", "read_at"}`. Read
        whatever the mode, and a failure never stops the door for the run
        (`planning_order()` says why).
  GET /split-history?since=<ISO-8601>
      — the split ledger's rows, derived by the console (DRE-6054), outside
        the envelope below: `{"schema", "read_at", "since", "rows",
        "children_by_month", "unreadable", "unknown"}`. Read whatever the
        mode, with the board reads' token, max-age and refusal handling
        (`split_history()` says why).
  GET /groom-removals[?since=<ISO-8601>]
      — every stored groom decision (agent-bureau DRE-6660), outside the
        envelope below: `{"schema", "read_at", "since", "reasons",
        "decisions"}`. Read exactly as /split-history is
        (`groom_removals()` says why).
  GET /alerts
      — every open console alert at WARN or CRITICAL (DRE-8632), outside the
        envelope below: `{"schema", "read_at", "alerts"}`. Read exactly as
        /split-history is (`open_alerts()` says why).
  GET /mandates
      — every initiative's mandate as the console records it (DRE-10261),
        outside the envelope below: `{"schema", "read_at", "mandates"}`.
        Read exactly as /alerts is (`mandates()` says why); `mandate.read`
        is its one reader (DRE-10263).

Envelope (HTTP 200 whenever the caller is authenticated):
  {"schema": "bureau-read/1", "verdict": "FRESH"|"UNKNOWN",
   "freshness": {"as_of", "age_seconds", "basis", "relations_as_of", "reason"},
   "caller": {"repository", "slug", "tenant", "scope"},
   "viewer": {"id"},
   "lanes": [<every lane served>]          # /board only — see below
   "issues": {"nodes": [...]} | null,
   "workflowStates": {"nodes": [...]}       # /workflow-states only
  }
A FRESH /board must ECHO the lanes it is affirming in `lanes`, equal as a set
to the lanes asked for: a door that does not hold a lane says so (UNKNOWN
`lane-not-held`) rather than answering with an empty one. A FRESH /cards must
carry every id asked for, and no other. `UNKNOWN` carries `issues: null` and a
machine reason in `freshness.reason` (`stale`, `relations-stale`,
`reread-pending`, `linear-hold`, `missing-field`, `lane-not-held`, and on the
three DRE-9552 reads `children-unproved`, `history-unproved`,
`thread-unproved` and `too-many-matches`).

Statuses: 200; 401/403 (refused — the client stops using the door this run,
except on a `scope=fleet` /board, /search, /children, /lane-history or
/comment-search read, where it is UNKNOWN for that one read); 404 on /cards,
/dependents, /children or /lane-history (a card outside the tenant — UNKNOWN
for that one read, the door stays in use), and on a `scope=fleet` read of the
same five (the same); 429 (throttled — stops this run, on purpose: a
sweep that waits out `Retry-After` holds its runner, and its reads fall back to
Linear); 503 (closed or the database is down — stops this run). Any other
status stops this run too.
"""
from __future__ import annotations

import atexit
import base64
import functools
import http.client
import json
import math
import os
import re
import ssl
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

import private_finding

SCHEMA = "bureau-read/1"
PATH_PREFIX = "/api/v1/pipeline"
#: The one audience both sides default to: this client asks GitHub for it, and
#: the door's `PIPELINE_READ_AUDIENCE` defaults to it (agent-bureau's
#: `github_oidc.DEFAULT_AUDIENCE`). Overridable on both, together.
DEFAULT_AUDIENCE = "https://app.agent-bureau.com/pipeline-read"

MODE_ENV = "BUREAU_READ"
URL_ENV = "BUREAU_READ_URL"
AUDIENCE_ENV = "BUREAU_READ_AUDIENCE"
#: The ref the reusable checked its scripts out at (`inputs.pipeline_ref`). When
#: it is set, the client refuses the door unless the OIDC token's
#: `job_workflow_ref` names the same ref (Stage 2 item 38, review M1).
PIPELINE_REF_ENV = "BUREAU_PIPELINE_REF"
MODES = ("off", "shadow", "on")

# ── Per-reader freshness limits (Stage 2 item 39, review L2) ────────────────
# Written down once, here, and REQUIRED on every call: the client refuses to
# send a request without one, because a door asked for "whatever you have"
# answers FRESH about data of any age.
#: The board a sweep decides on: two minutes.
BOARD_MAX_AGE = 120
#: A card an agent run is about to be dispatched at: one minute (BP-4).
DISPATCH_CARDS_MAX_AGE = 60
#: The workflow-state map a lane move turns a lane name into an id with (BP-3):
#: an hour. A state's id never changes, and a renamed lane is a name the door
#: does not hold yet — a miss, which the caller asks Linear for. Every move
#: still re-reads its card live before it writes (DRE-2316).
WORKFLOW_STATES_MAX_AGE = 3600
#: Relations come from the console's 15-minute poll (no relation webhook
#: exists), so twenty minutes is one missed poll. Not the safety on its own:
#: every promotion re-reads its blockers live before it writes (item 32).
RELATIONS_MAX_AGE = 1200
#: The card a critic or verifier is about to judge (BP-8, fix #14): its
#: **Design:** line, labels and the build's model heartbeat. Two minutes, the
#: board's bound: nothing here writes, and every one of those facts was set
#: long before the pull request it is reviewing.
REVIEW_CARD_MAX_AGE = 120

#: The events whose runs the door serves three reads at most (its check 7,
#: review S7): a private repo that sends write tokens to fork pull requests
#: would otherwise hand a fork a door token. A `pull_request_target` run is
#: served nothing. A `pull_request` run whose head branch names ONE card
#: (`own_card()`, by `CARD_BRANCH`) is served exactly three reads: `/cards` for
#: that card, at repo scope, since agent-bureau DRE-8807 — QA Review's and
#: Verify's card read, `card_snapshot._door` (DRE-8812) — and, since
#: agent-bureau DRE-9166, `/workflow-states` and `/cards/<id>/dependents` for
#: that same card — Linear Sync `card-done`'s two other reads (DRE-9170).
#: Since DRE-9254 that job asks only the first of the two: the dependents were
#: `merge_sweep_gate`'s, which now runs only in the Reconcile pass, and the
#: read stays served for the reason the module docstring gives. The client
#: sends those three like any other read and asks nothing else on these
#: events: every other read is refused here, before a token is minted, because
#: asking buys nothing but a refusal the door counts toward its
#: refused-and-never-served alarm (M2), and the run reads Linear as it always
#: did.
EVENT_ENV = "GITHUB_EVENT_NAME"
HEAD_REF_ENV = "GITHUB_HEAD_REF"
PULL_REQUEST_EVENT = "pull_request"
REFUSED_EVENTS = frozenset({PULL_REQUEST_EVENT, "pull_request_target"})
#: The fleet's branch rule, the door's own (`github_oidc._CARD_BRANCH`):
#: `agent/DRE-<n>-<slug>` or `repair/DRE-<n>-<slug>` names card `DRE-<n>`.
CARD_BRANCH = re.compile(r"^(?:agent|repair)/(?P<card>DRE-[0-9]{1,7})-[A-Za-z0-9._/-]+$")

#: Timeouts (item 40, review M4): one attempt, connect within a second, the
#: whole exchange within eight. Module constants so the tests can shrink them.
CONNECT_TIMEOUT = 1.0
TOTAL_TIMEOUT = 8.0

LINEAR_HOLD = "linear-hold"

#: The line a read that falls back to Linear prints (DRE-8794), one per
#: fallback: `read-fallback: reader="<workflow> / <job> / <script>"
#: read=<read> reason=<reason>`. The sweep's alert counts it.
FALLBACK_TAG = "read-fallback:"
#: A `pull_request` run's refusal, as the line spells it.
EVENT_REFUSED = "event-refused"
PULL_REQUEST_REASON = "pull-request"

#: The second ask (DRE-9250): an answer a few seconds behind, or one 401, is
#: asked once more before the read falls back. The wait is how far the first
#: answer trailed, in whole seconds, plus the slack, never more than the cap;
#: a 401 is asked again at once. An answer older than the card's floor
#: (DRE-9448) is re-asked after each answer's own gap plus the slack, each
#: wait at most the cap, until an answer reaches the floor or the job's
#: budget is spent. One second ask per read however many times the door is
#: asked, and at most `ASK_AGAIN_LIMIT` per process. Every wait, served or
#: not, of every step of a GitHub Actions job — but a floor wait inside its
#: floor's `FLOOR_LAG_SECONDS`, up to one such lag per job (DRE-9824) —
#: counts against
#: `ASK_AGAIN_JOB_MAX_WAIT_SECONDS`, kept in `$RUNNER_TEMP/` +
#: `ASK_AGAIN_WAITS_FILE` (one `{"seconds": n, ...}` line per wait, written
#: before it starts; in the process's memory off a runner). 90 covers the
#: largest gap on record, 79 s, plus the slack and one more ask, and is at
#: most half the shortest `timeout-minutes` of any job (5). No single wait
#: is longer than the cap. `linear_ops.card_via_door` reads these too.
ASK_AGAIN_SLACK_SECONDS = 2
ASK_AGAIN_MAX_WAIT_SECONDS = 10
ASK_AGAIN_LIMIT = 3
ASK_AGAIN_JOB_MAX_WAIT_SECONDS = 90
ASK_AGAIN_WAITS_FILE = "read-door-waits.jsonl"
#: How long after an instant the store may take to reach it (DRE-9824). The
#: door's `as_of` is the later of the poll and `min(drained, liveness)` less
#: 30 s of delivery slack (agent-bureau `pipeline_freshness.py`), so it is
#: never within 30 s of now; each console copy publishes its drained instant
#: at most every 10 s, and a delivery and a tick add a few more. Every floor
#: wait served in 2026-12-07's 13:00 PT hour reached the job's own write 38
#: to 50 s after it. A floor wait is charged to the job's budget only past
#: this long after its floor (`floor_lag_left`): until then the wait is
#: bounded by the write itself, and a later step's budget is left whole. It
#: is granted once per job, not per floor (`_free_left`): every write moves
#: the floor, so a per-floor lag would add up without bound. The job's whole
#: wait is this plus `ASK_AGAIN_JOB_MAX_WAIT_SECONDS`, 150 s, which
#: `test_the_job_budget_fits_every_job_timeout` holds to half the shortest
#: `timeout-minutes` (5) — exactly on the line.
FLOOR_LAG_SECONDS = 60
#: The line every second ask prints, once, after its answer:
#: `read-door: asked again read=<read> reason=<reason> trailing <s>s after
#: <w>s — <served|fell back>`, and for `refused` ` first="HTTP 401 <body>"`.
ASK_AGAIN_TAG = "read-door: asked again"
#: The reads asked again: the four with a Linear copy, as the lines spell them.
ASK_AGAIN_READS = frozenset({"board", "cards", "dependents", "workflow-states"})
STALE = "stale"
REFUSED = "refused"
#: How much of the first 401's body the `refused` line carries after `first=`.
FIRST_WORDS = 80

#: The token broker a model session mints through (DRE-9168): its URL, the
#: secret it checks, and the one host it may be on.
BROKER_ENV = "BUREAU_READ_TOKEN_BROKER"
BROKER_SECRET_ENV = "BUREAU_READ_TOKEN_BROKER_SECRET"
BROKER_SECRET_HEADER = "X-Bureau-Broker-Secret"
BROKER_HOST = "127.0.0.1"

#: The file every read line is copied to as well (DRE-9168), and the tags of
#: the lines copied: this module's two, and `linear_ops`'s four exit lines.
#: The one list both the writer here and `read_token_broker.py print-lines`
#: read.
LINES_FILE_ENV = "BUREAU_READ_LINES_FILE"
LINES_FILE_TAGS = ("read-fallback:", "read-door:", "linear-budget:", "linear-calls:",
                   "linear-read:", "linear-door:")
#: A `pytest` session's own lines-file path (DRE-9821), set by
#: `tests/conftest.py` only; a copy to exactly that path ends `TEST_RUN_SUFFIX`.
TEST_RUN_ENV = "BUREAU_READ_TEST_RUN"
TEST_RUN_SUFFIX = " origin=test-run"

# ── The node shape (design §3, byte-compatible with Linear's GraphQL) ───────
# A nested dict of the field PATHS a node must carry: `None` is a leaf, a dict
# is a selection. `nodes` under a connection means "each node has this shape".
# `tests/test_read_door_shape_parity.py` derives the same trees from the
# GraphQL text reconcile.py actually sends and fails if they drift apart.
_COMMENTS = {
    "pageInfo": {"hasNextPage": None, "endCursor": None},
    "nodes": {"body": None, "createdAt": None, "user": {"id": None}},
}
_INVERSE_RELATIONS = {
    "pageInfo": {"hasNextPage": None, "endCursor": None},
    "nodes": {"type": None, "issue": {"identifier": None, "state": {"name": None}}},
}
#: Every field `_fetch_active_cards` and `backlog_children` select, as one
#: shape: the door serves one card one way whichever reader asked.
CARD_FIELDS = {
    "id": None,
    "identifier": None,
    "title": None,
    "description": None,
    "createdAt": None,
    "updatedAt": None,
    "priority": None,
    "state": {"name": None},
    "labels": {"nodes": {"name": None}},
    "parent": {"identifier": None, "state": {"name": None}},
    "children": {"nodes": {"id": None}},
    "comments": _COMMENTS,
}
#: Added to CARD_FIELDS when a read asks for `relations=1`.
RELATION_FIELDS = {"inverseRelations": _INVERSE_RELATIONS}
WORKFLOW_STATE_FIELDS = {"id": None, "name": None, "type": None}

#: Fields whose VALUE may be null (Linear sends null for them too). Every other
#: leaf must be present and non-null; a null where Linear never sends one is
#: the "state: null" the dependency gate would crash on (review C2).
_NULLABLE = frozenset({
    "description", "parent", "user", "endCursor", "priority", "relatedIssue",
})


class ReadUnknown(Exception):
    """The door could not give the WHOLE answer. Never carries partial data.

    `reason` is the machine reason (the door's `freshness.reason`, or the
    client's own: `unavailable`, `timeout`, `refused`, `throttled`,
    `malformed`, `not-found`, `no-token`, `pipeline-ref-mismatch`, …).
    `trailing` is how many seconds past the reader's max-age a FRESH answer
    was, on the client's own `stale`; None everywhere else.
    """

    def __init__(self, reason: str, detail: str = "", *, status: int | None = None,
                 unavailable: bool = False, linear_held: bool = False,
                 trailing: float | None = None):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail
        self.status = status
        self.unavailable = unavailable
        self.trailing = trailing
        self._linear_held = linear_held

    @property
    def skip(self) -> bool:
        """True when falling back to Linear would spend a held bucket: the
        caller skips the phase this pass instead (item 34)."""
        if self.reason == LINEAR_HOLD:
            return True
        return self.status == 429 and self._linear_held


@dataclass
class DoorRead:
    """One whole answer: the nodes, and how fresh the door says they are."""

    nodes: list
    as_of: str | None = None
    age_seconds: float | None = None
    relations_as_of: str | None = None
    viewer_id: str | None = None
    raw: dict = field(default_factory=dict, repr=False)


# ── Process state: one process is one run ──────────────────────────────────
_state: dict = {}


def reset_for_tests() -> None:
    """A fresh run: mode unread, counters zero, door not disabled, no token."""
    _state.clear()
    _state.update(
        mode=None,
        served=0,
        unknown=0,
        unavailable=0,
        skipped=0,
        door_ms=0.0,
        disabled=None,  # the reason the door stopped being asked, or None
        reported=False,
        fallbacks=[],  # (reader, read, reason), one per `read-fallback:` line
        asked_again=0,  # second asks this process (DRE-9250)
        read_asked=False,  # the read in hand has had its second ask
        second_ask=None,  # the first answer's reason while a second ask is out
        waits=[],  # this process's waits, off a runner (DRE-9448)
        free=[],  # their floor-lag parts, off a runner (DRE-9824)
        waits_broken=False,  # the job's wait record could not be read or written
    )


reset_for_tests()


def _say(line: str) -> None:
    """Telemetry goes to stderr, the way `linear-budget:` does: some workflows
    read a script's stdout through `$(...)`, and the sweep's step tees both."""
    print(line, file=sys.stderr, flush=True)
    copy_to_lines_file(line)


def copy_to_lines_file(line: str) -> None:
    """Append `line` to `BUREAU_READ_LINES_FILE` when it is set and the line
    opens with one of `LINES_FILE_TAGS`, ending `TEST_RUN_SUFFIX` when
    `BUREAU_READ_TEST_RUN` is that same path (DRE-9821). Never raises and
    never waits: the file is opened non-blocking, so a FIFO with no reader is
    a failure, not a hang, and every failure is swallowed — the copy is
    telemetry."""
    path = os.environ.get(LINES_FILE_ENV)
    if not path or not line.startswith(LINES_FILE_TAGS):
        return
    if os.environ.get(TEST_RUN_ENV) == path:
        line += TEST_RUN_SUFFIX
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT
                     | getattr(os, "O_NONBLOCK", 0), 0o600)
        try:
            os.write(fd, (line + "\n").encode("utf-8", "replace"))
        finally:
            os.close(fd)
    except Exception:  # noqa: BLE001 — a lines file must never fail the process
        pass


def mode() -> str:
    """`off` / `shadow` / `on`, read from `BUREAU_READ` ONCE and printed.

    A value outside the three is `off`, said out loud: a typo in a repository
    variable must never be read as "on".
    """
    if _state["mode"] is not None:
        return _state["mode"]
    raw = os.environ.get(MODE_ENV, "")
    value = raw.strip().lower() or "off"
    if value not in MODES:
        _say(f"read-door: {MODE_ENV}={raw!r} is not one of {'/'.join(MODES)} — "
             "reading as 'off'")
        value = "off"
    _state["mode"] = value
    _say(f"read-door: mode {value} ({MODE_ENV}={raw or 'unset'}, read once for this run)")
    return value


def enabled() -> bool:
    """Should a reader ask the door at all right now?"""
    return mode() != "off" and _state["disabled"] is None


def disabled_reason() -> str | None:
    return _state["disabled"]


def note_skip(what: str, reason: str) -> None:
    """The one line a skipped phase prints (item 34), counted for the exit line."""
    _state["skipped"] += 1
    _say(f"read-door: skipped {what} this pass — the door says {reason}; "
         "no Linear fallback (it would spend the held bucket)")


def _reader() -> str:
    """`<workflow> / <job> / <script>`: which run fell back, in one value."""
    workflow = os.environ.get("GITHUB_WORKFLOW") or "local"
    job = os.environ.get("GITHUB_JOB") or "-"
    script = os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else "-"
    return f"{workflow} / {job} / {script}"


def note_fallback(read: str, reason: str) -> None:
    """The one line a read that falls back to Linear prints (DRE-8794).

    Mode `on` only: in `off` the door is never asked, and in `shadow` Linear
    is the source by design, so neither is a fallback."""
    if mode() != "on":
        return
    if reason == EVENT_REFUSED:
        reason = PULL_REQUEST_REASON
    reader = _reader()
    _state["fallbacks"].append((reader, read, reason))
    _say(f'{FALLBACK_TAG} reader="{reader}" read={read} reason={reason}')


def fallbacks() -> list[tuple[str, str, str]]:
    """Every `(reader, read, reason)` this process noted, in order."""
    return list(_state["fallbacks"])


def served() -> int:
    """The reads the door served this process — the number the
    `read-door: served` exit line prints (DRE-8897)."""
    return _state["served"]


def _wait(seconds: float) -> None:
    """The second ask's wait, one name the tests replace."""
    time.sleep(seconds)


#: What `ask_again` returns when its first wait could not be made — the job's
#: budget is spent, or its record cannot be written: no second ask was made,
#: and the caller falls back exactly as it would have with none (DRE-9448).
NOT_ASKED = object()


def _waits_path() -> str | None:
    """The job's wait record, or None off a runner (`RUNNER_TEMP` unset)."""
    temp = os.environ.get("RUNNER_TEMP") or ""
    return os.path.join(temp, ASK_AGAIN_WAITS_FILE) if temp else None


def _waits_broken(path: str, what: str, exc) -> None:
    """The record cannot be read or written: named once, and from now on
    this process makes no second ask that would wait."""
    if not _state["waits_broken"]:
        _say(f"read-door: could not {what} {path} ({exc}) — this process makes no "
             "second ask that waits")
    _state["waits_broken"] = True


def _waited_in_job() -> tuple[float, float] | None:
    """`(seconds, free)`: what this job has waited for second asks so far,
    charged to its budget and inside a floor's lag (DRE-9824), from its
    record — this process's own off a runner — or None when the record
    cannot be read. A line's `free` is optional, and read like `seconds`."""
    if _state["waits_broken"]:
        return None
    path = _waits_path()
    if path is None:
        return float(sum(_state["waits"])), float(sum(_state["free"]))
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return 0.0, 0.0
    except (OSError, UnicodeDecodeError) as exc:
        _waits_broken(path, "read", exc)
        return None
    total = free_total = 0.0
    for line in text.splitlines():
        try:
            parsed = json.loads(line)
            seconds, free = parsed["seconds"], parsed.get("free", 0)
        except (ValueError, TypeError, KeyError, AttributeError):
            seconds = free = None
        if not (_a_wait(seconds) and _a_wait(free)):
            _waits_broken(path, "read", f"a line reads {line[:80]!r}")
            return None
        total += seconds
        free_total += free
    return total, free_total


def _a_wait(value) -> bool:
    """A record field that reads as a wait: a finite, non-negative number."""
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value) and value >= 0)


def _wait_left() -> int:
    """Whole seconds left of the job's `ASK_AGAIN_JOB_MAX_WAIT_SECONDS`; 0
    when the record cannot be read."""
    spent = _waited_in_job()
    if spent is None:
        return 0
    return max(0, math.floor(ASK_AGAIN_JOB_MAX_WAIT_SECONDS - spent[0]))


def _free_left() -> int:
    """Whole seconds left of the job's one `FLOOR_LAG_SECONDS` (DRE-9824):
    the lag is the job's, not each floor's, so however many times the job
    writes a card and reads it back, its floor waits go uncharged for one
    lag in all. 0 when the record cannot be read."""
    spent = _waited_in_job()
    if spent is None:
        return 0
    return max(0, math.floor(FLOOR_LAG_SECONDS - spent[1]))


def floor_lag_left(floor: datetime, *, now: datetime | None = None) -> int:
    """Whole seconds left of `FLOOR_LAG_SECONDS` after `floor` (DRE-9824):
    how long a wait for the store to reach `floor` may still go uncharged to
    the job's budget. 0 once the lag has passed; never more than the lag,
    whatever a clock says."""
    now = now or datetime.now(floor.tzinfo)
    left = (floor - now).total_seconds() + FLOOR_LAG_SECONDS
    return max(0, min(FLOOR_LAG_SECONDS, math.ceil(left)))


def _book_wait(seconds: int, read: str, reason: str, *, free: int = 0) -> int:
    """The wait about to be made, recorded before it starts: `seconds`, of
    which `free` (a floor wait inside its floor's `FLOOR_LAG_SECONDS`,
    DRE-9824), cut to what is left of the job's one lag (`_free_left`), is
    not charged to the job's budget, and the rest is cut to what is left of
    that; or 0 — make no wait — when nothing is left or the record cannot be
    read or written. The record's `seconds` is the charged part alone, and
    `free` the rest."""
    left, free_left = _wait_left(), _free_left()
    if _state["waits_broken"]:
        return 0
    free = max(0, min(free, seconds, free_left))
    charged = min(seconds - free, left)
    if free + charged <= 0:
        return 0
    path = _waits_path()
    if path is None:
        _state["waits"].append(charged)
        _state["free"].append(free)
        return free + charged
    line = {"seconds": charged, "read": read, "reason": reason,
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if free:
        line["free"] = free
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
    except OSError as exc:
        _waits_broken(path, "write", exc)
        return 0
    return free + charged


def may_ask_again(*, waits: bool = False, free: int = 0) -> bool:
    """May the read in hand be asked once more (DRE-9250)? Mode `on` only,
    with the door still in use, not during a second ask, not twice for one
    read, and not past `ASK_AGAIN_LIMIT` second asks this process. A second
    ask that `waits` — `stale`, `older-than-needed` — also needs a record
    that can be read and some of the job's `ASK_AGAIN_JOB_MAX_WAIT_SECONDS`
    left (DRE-9448), or, for a floor wait, `free` seconds of its floor's
    `FLOOR_LAG_SECONDS` with some of the job's one lag still left
    (`_free_left`, DRE-9824)."""
    if not (mode() == "on" and _state["disabled"] is None
            and _state["second_ask"] is None and not _state["read_asked"]
            and _state["asked_again"] < ASK_AGAIN_LIMIT):
        return False
    if not waits:
        return True
    left = _wait_left()
    return not _state["waits_broken"] and (
        left > 0 or (free > 0 and _free_left() > 0))


def _first_words(body: bytes) -> str:
    """The first `FIRST_WORDS` characters of an answer's body on one line:
    each line break, control character and `"` written as a space."""
    text = body.decode("utf-8", "replace")[:FIRST_WORDS]
    return "".join(" " if ch == '"' or unicodedata.category(ch) in ("Cc", "Zl", "Zp")
                   else ch for ch in text)


def _wait_for(trailing: float | None) -> int:
    """One wait for an answer `trailing` seconds behind: that, rounded up to
    whole seconds, plus `ASK_AGAIN_SLACK_SECONDS`, never more than
    `ASK_AGAIN_MAX_WAIT_SECONDS`."""
    behind = max(0, math.ceil(trailing)) if trailing else 0
    return min(behind + ASK_AGAIN_SLACK_SECONDS, ASK_AGAIN_MAX_WAIT_SECONDS)


def ask_again(read: str, reason: str, trailing: float | None, ask, *,
              first: str | None = None, superseded: str | None = None, behind=None,
              free: int = 0):
    """The read's one second ask (DRE-9250): wait, call `ask()`, say one line.

    The caller has checked `may_ask_again()`. `ask()` returns `(value,
    served)`, and `value` is returned. `trailing` is how far the first answer
    was behind, in seconds, or None when it gave no age; the wait is that,
    rounded up to whole seconds, plus `ASK_AGAIN_SLACK_SECONDS`, never more
    than `ASK_AGAIN_MAX_WAIT_SECONDS`, and none for `refused`. `first` is the
    first answer's own words, on a `refused` line only. `superseded` names the
    counter each earlier answer was counted in: the read is counted once, by
    its last answer, however many times it was asked. A `ReadUnknown` that
    `ask()` raises falls back with the FIRST answer's reason, in one
    `read-fallback:` line — none for a skip.

    `behind`, for `older-than-needed` (DRE-9448), makes it the floor wait:
    handed a value that was not served, it returns how many seconds that
    answer still trails, or None when it cannot say, and while it trails the
    read is asked again after that gap plus the slack, each wait at most
    `ASK_AGAIN_MAX_WAIT_SECONDS`, until an answer is served or the job's
    budget is spent. Every wait, served or not, is booked against the job's
    `ASK_AGAIN_JOB_MAX_WAIT_SECONDS` in its record before it starts and cut
    to what is left; a first wait that cannot be booked makes no ask, says
    nothing and does not count against `ASK_AGAIN_LIMIT` — `NOT_ASKED` is
    returned, and the caller falls back as today. The one line names the
    first answer's gap and the read's total wait.

    `free`, for a floor wait (DRE-9824), is what is left of the floor's
    `FLOOR_LAG_SECONDS` (`floor_lag_left`): the read's waits spend it first,
    uncharged to the job's budget, and only then the budget — so a wait for
    the store to reach this job's own write starves no later step's wait.
    `_book_wait` cuts it to what is left of the job's one lag
    (`_free_left`), so the lag is spent once per job, not once per read."""
    gap = max(0, math.ceil(trailing)) if trailing else 0
    free_left = max(0, free)

    def book(seconds: int) -> int:
        nonlocal free_left
        made = _book_wait(seconds, read, reason, free=min(seconds, free_left))
        free_left -= min(made, free_left)
        return made

    this_wait = 0 if reason == REFUSED else _wait_for(trailing)
    if this_wait:
        this_wait = book(this_wait)
        if not this_wait:
            return NOT_ASKED
    _state["asked_again"] += 1
    _state["read_asked"] = True
    waited = this_wait

    def say(served: bool) -> None:
        line = (f"{ASK_AGAIN_TAG} read={read} reason={reason} trailing {gap}s "
                f"after {waited}s — {'served' if served else 'fell back'}")
        _say(line + (f' first="{first}"' if first is not None else ""))

    while True:
        if this_wait:
            _wait(this_wait)
        if superseded:
            _state[superseded] -= 1
        _state["second_ask"] = reason
        try:
            value, served = ask()
        except ReadUnknown as e:
            _state["second_ask"] = None
            say(False)
            if not e.skip:
                note_fallback(read, reason)
            raise
        except BaseException:
            _state["second_ask"] = None
            say(False)
            raise
        _state["second_ask"] = None
        if served or behind is None:
            break
        still = behind(value)
        if still is None:
            break
        this_wait = book(_wait_for(still))
        if not this_wait:
            break
        waited += this_wait
    say(served)
    return value


def _falls_back(read: str):
    """Wrap a read with a Linear copy behind it: each `ReadUnknown` it raises
    that is not a skip is one fallback, named once. A pull_request run's
    later reads find the door stopped by the event, and say so too.

    One of the four `ASK_AGAIN_READS` answered `stale` is asked once more
    first (`ask_again`): the wrapped read again, after the overage plus the
    slack, a wait booked against the job's `ASK_AGAIN_JOB_MAX_WAIT_SECONDS`
    and not made once it is spent. Inside that second ask the read names no fallback itself —
    `ask_again` names it, with the first answer's reason."""
    asks_again = read in ASK_AGAIN_READS

    def wrap(func):
        @functools.wraps(func)
        def reading(*args, **kwargs):
            second = _state["second_ask"] is not None
            if not second:
                _state["read_asked"] = False
            try:
                return func(*args, **kwargs)
            except ReadUnknown as e:
                if second or e.skip:
                    raise
                if asks_again and e.reason == STALE and may_ask_again(waits=True):
                    answer = ask_again(read, STALE, e.trailing,
                                       lambda: (reading(*args, **kwargs), True),
                                       superseded="unknown")
                    if answer is not NOT_ASKED:
                        return answer
                stopped_by_event = (e.reason == "unavailable"
                                    and _state["disabled"] == EVENT_REFUSED)
                note_fallback(read, EVENT_REFUSED if stopped_by_event else e.reason)
                raise
        return reading
    return wrap


def exit_line() -> str:
    """`read-door: served <n> unknown <u> unavailable <x> (mode <m>) <ms>ms`."""
    return (
        f"read-door: served {_state['served']} unknown {_state['unknown']} "
        f"unavailable {_state['unavailable']} (mode {_state['mode'] or 'off'}) "
        f"{int(round(_state['door_ms']))}ms"
    )


def _report_at_exit() -> None:
    if _state["reported"] or (_state["mode"] in (None, "off")):
        return
    _state["reported"] = True
    try:
        _say(exit_line())
        if _state["skipped"]:
            _say(f"read-door: skipped {_state['skipped']} phase(s) on {LINEAR_HOLD}")
    except Exception:  # pragma: no cover — telemetry never fails an exit
        pass


atexit.register(_report_at_exit)


def _disable(reason: str, detail: str) -> None:
    if _state["disabled"] is None:
        _state["disabled"] = reason
        _say(f"read-door: unavailable ({reason}: {detail}) — every later read this "
             "run goes to Linear")


def _linear_key_held() -> bool:
    """Has THIS process already been refused by Linear's rate limit?

    Late by design: at the first door read of a pass nothing has called Linear
    yet, so a 429 there falls back. A door that knows its key is held says
    `linear-hold` itself, which is the signal that is never late.
    """
    lops = sys.modules.get("linear_ops")
    budget = getattr(lops, "_budget", None)
    return isinstance(budget, dict) and budget.get("refused_after") is not None


# ── The OIDC token ──────────────────────────────────────────────────────────


def _b64url_json(segment: str) -> dict:
    padded = segment + "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(padded.encode()).decode())


def token_claims(token: str) -> dict:
    """The JWT's payload, UNVERIFIED. It came from the runner; the door is
    what verifies it. Read here only for `exp` and `job_workflow_ref`."""
    try:
        return _b64url_json(token.split(".")[1])
    except Exception:  # noqa: BLE001 — an unreadable token has no claims
        return {}


def normalize_ref(ref: str) -> str:
    """`refs/tags/stable` → `stable`, `refs/heads/main` → `main`, a sha as is."""
    ref = (ref or "").strip()
    for prefix in ("refs/tags/", "refs/heads/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def called_ref(claims: dict) -> str | None:
    """The ref in `job_workflow_ref` (`owner/repo/.github/workflows/x.yml@ref`)."""
    jwr = claims.get("job_workflow_ref") or ""
    if "@" not in jwr:
        return None
    return normalize_ref(jwr.rsplit("@", 1)[1])


def pipeline_ref_problem(claims: dict, pipeline_ref: str | None) -> str | None:
    """Why the token's called ref and the scripts' ref disagree, or None.

    The door's identity is the reusable workflow's path and ref; the scripts
    that run come from `inputs.pipeline_ref`. Unequal, a run would present
    `@stable`'s identity while executing another ref's code (review M1)."""
    if not pipeline_ref:
        return None
    called = called_ref(claims)
    if called is None:
        return "the OIDC token carries no job_workflow_ref"
    if called != normalize_ref(pipeline_ref):
        return (f"the reusable was called at {called!r} but its scripts were "
                f"checked out at {normalize_ref(pipeline_ref)!r}")
    return None


def _broker_url(raw: str) -> str:
    """The broker URL, or `no-token`: plain http to 127.0.0.1 only. The
    secret is sent in clear text, so it never leaves this machine, and a
    `localhost` that resolves elsewhere is not this machine."""
    try:
        parts = urllib.parse.urlsplit(raw)
        host, _port = parts.hostname, parts.port
    except ValueError as e:
        raise ReadUnknown("no-token", f"the token broker {BROKER_ENV}={raw!r} is not a "
                          f"URL: {e}", unavailable=True) from e
    if parts.scheme != "http" or host != BROKER_HOST or parts.username is not None \
            or parts.password is not None:
        raise ReadUnknown("no-token", f"the token broker {BROKER_ENV}={raw!r} is refused: "
                          f"it must be http://{BROKER_HOST}:<port>/…", unavailable=True)
    return raw


def _mint_from_broker(raw: str, secret: str) -> str:
    """One fresh door token from the job's token broker (DRE-9168). The
    broker mints for the door's audience only, so no audience is sent."""
    url = _broker_url(raw)
    parts = urllib.parse.urlsplit(url)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    # http.client, not urlopen: a proxy in the environment must never be
    # handed the broker's secret.
    conn = http.client.HTTPConnection(parts.hostname, parts.port or 80,
                                      timeout=TOTAL_TIMEOUT)
    try:
        conn.request("GET", target, headers={BROKER_SECRET_HEADER: secret,
                                             "Accept": "application/json"})
        resp = conn.getresponse()
        status, body = resp.status, resp.read()
    except Exception as e:  # noqa: BLE001 — a dead broker is a fallback
        raise ReadUnknown("no-token", f"the token broker at {url} could not be asked: "
                          f"{type(e).__name__}: {e}", unavailable=True) from e
    finally:
        conn.close()
    if status != 200:
        text = body.decode("utf-8", "replace").strip()[:200]
        raise ReadUnknown("no-token", f"the token broker at {url} answered {status}: "
                          f"{text or 'no body'}", unavailable=True)
    try:
        payload = json.loads(body.decode("utf-8"))
    except ValueError as e:
        raise ReadUnknown("no-token", f"the token broker at {url} answered no JSON",
                          unavailable=True) from e
    value = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(value, str) or not value:
        raise ReadUnknown("no-token", f"the token broker at {url} returned no token value",
                          unavailable=True)
    return value


def _mint() -> str:
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    request_token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url:
        broker = os.environ.get(BROKER_ENV)
        secret = os.environ.get(BROKER_SECRET_ENV)
        if broker and secret:
            return _mint_from_broker(broker, secret)
    if not url or not request_token:
        raise ReadUnknown("no-token", "no ACTIONS_ID_TOKEN_REQUEST_URL — the calling "
                          "stub does not grant id-token: write, and no token broker "
                          f"({BROKER_ENV}) is set", unavailable=True)
    return mint_from_runner(url, request_token, door_audience())


def door_audience() -> str:
    """The audience a door token is minted for: `BUREAU_READ_AUDIENCE`, or
    `DEFAULT_AUDIENCE`. The token broker mints for this and nothing else."""
    return os.environ.get(AUDIENCE_ENV) or DEFAULT_AUDIENCE


def mint_from_runner(url: str, request_token: str, audience: str) -> str:
    """One token from the runner's OIDC endpoint, or `no-token`. Shared with
    `read_token_broker.py`, which holds the request variables for a model
    session that is never given them."""
    joined = "&" if "?" in url else "?"
    req = urllib.request.Request(
        f"{url}{joined}audience={urllib.parse.quote(audience, safe='')}",
        headers={"Authorization": f"Bearer {request_token}",
                 "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TOTAL_TIMEOUT) as resp:  # nosec B310
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace").strip()[:200]
        raise ReadUnknown("no-token", f"the runner's OIDC endpoint answered "
                          f"{e.code}: {body or 'no body'}", unavailable=True) from e
    except Exception as e:  # noqa: BLE001 — any failure to mint is a fallback
        raise ReadUnknown("no-token", f"minting failed: {e}", unavailable=True) from e
    value = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(value, str) or not value:
        raise ReadUnknown("no-token", "the OIDC endpoint returned no token value",
                          unavailable=True)
    return value


def _token() -> str:
    """A FRESH token for one request. The door claims every `jti` once (its
    replay store, S3), so a token sent twice is refused `replayed` — even after
    a 400, 403 or 429 on the first use. GitHub's token endpoint is local to
    the job and cheap; minting per request is the only way that cannot
    collide with the door's rule."""
    token = _mint()
    problem = pipeline_ref_problem(token_claims(token), os.environ.get(PIPELINE_REF_ENV))
    if problem:
        raise ReadUnknown("pipeline-ref-mismatch", problem, unavailable=True)
    return token


# ── The request ─────────────────────────────────────────────────────────────


def _base() -> urllib.parse.SplitResult:
    raw = (os.environ.get(URL_ENV) or "").strip()
    if not raw:
        raise ReadUnknown("unavailable", f"{URL_ENV} is not set", unavailable=True)
    parts = urllib.parse.urlsplit(raw)
    loopback = parts.hostname in ("127.0.0.1", "localhost", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
        # The token is a bearer credential: never sent in clear text, except
        # to a door on this machine (the cross-repo harness).
        raise ReadUnknown("unavailable", f"{URL_ENV} must be https (got "
                          f"{parts.scheme}://{parts.hostname})", unavailable=True)
    return parts


def _http_get(path: str, query: dict, headers: dict) -> tuple[int, bytes]:
    """One GET, one attempt: connect within CONNECT_TIMEOUT, everything within
    TOTAL_TIMEOUT. `urlopen`'s single socket timeout cannot say both."""
    base = _base()
    target = (base.path.rstrip("/") + PATH_PREFIX + path
              + ("?" + urllib.parse.urlencode(query) if query else ""))
    if base.scheme == "https":
        conn = http.client.HTTPSConnection(
            base.hostname, base.port or 443, timeout=CONNECT_TIMEOUT,
            context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection(base.hostname, base.port or 80,
                                          timeout=CONNECT_TIMEOUT)
    outcome: dict = {}

    def exchange() -> None:
        try:
            conn.connect()  # bounded by CONNECT_TIMEOUT
            conn.sock.settimeout(TOTAL_TIMEOUT)
            conn.request("GET", target, headers=headers)
            resp = conn.getresponse()
            outcome["answer"] = (resp.status, resp.read())
        except BaseException as e:  # noqa: BLE001 — handed to the caller below
            outcome["error"] = e

    # The TOTAL bound is the join, not a socket timeout: a socket timeout
    # bounds each recv, and a door dripping a byte a second would never trip
    # it. A thread still waiting past the deadline is abandoned (daemon) and
    # ends on its own socket timeout; the run has already moved to Linear.
    worker = threading.Thread(target=exchange, daemon=True, name="bureau-read")
    worker.start()
    worker.join(TOTAL_TIMEOUT)
    if worker.is_alive():
        try:
            conn.close()
        except Exception:  # noqa: BLE001 — best effort
            pass
        raise TimeoutError(f"no complete answer within {TOTAL_TIMEOUT:g}s")
    conn.close()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["answer"]


def _require_max_age(name: str, value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"bureau_read: {name} must be a positive number of seconds "
                         f"(a per-reader constant, item 39) — got {value!r}")
    return value


def own_card() -> str | None:
    """The one card a `pull_request` run's head branch names (`CARD_BRANCH`),
    or None — on every other event, and on a branch that names no card."""
    if os.environ.get(EVENT_ENV, "") != PULL_REQUEST_EVENT:
        return None
    branch = CARD_BRANCH.match(os.environ.get(HEAD_REF_ENV, ""))
    return branch.group("card") if branch else None


def _reads_own_card(endpoint: str, query: dict) -> bool:
    """Is this one of the three reads the door serves a `pull_request` run?
    `/cards` with `ids` exactly the run's own card and `scope` absent or
    `repo` (DRE-8807), `/workflow-states`, or `/cards/<own card>/dependents`
    (DRE-9166; asked by no `pull_request` run since DRE-9254, and kept — see
    the module docstring) — and only on a run whose branch names a card. Only
    the path, `ids` and `scope` are checked: `lanes`, `comments`, `relations`
    and the max-age headers go out as on every other read."""
    card = own_card()
    if card is None:
        return False
    if endpoint == "/cards":
        return query.get("ids") == card and query.get("scope", "repo") == "repo"
    return endpoint in ("/workflow-states", f"/cards/{card}/dependents")


def _ask_refused_again(read: str, body: bytes, exchange) -> tuple[int, bytes]:
    """A 401's second ask (DRE-9250): `exchange()` once more, at once, with
    its own fresh token. A plain second request — the line's `first=` words
    are there to diagnose a 401 it does not cure. Returns the second answer,
    or raises what the second request raised, for `_get` to handle as it
    would a first."""
    def ask():
        try:
            answer = exchange()
        except BaseException as e:  # noqa: BLE001 — raised by the caller below
            return e, False
        return answer, answer[0] == 200

    answer = ask_again(read, REFUSED, None, ask, first=f"HTTP 401 {_first_words(body)}")
    if isinstance(answer, BaseException):
        raise answer
    return answer


def _get(endpoint: str, query: dict, *, max_age: int,
         relations_max_age: int | None = None, not_found_ok: bool = False,
         refusal_ok: bool = False, any_mode: bool = False, on_only: bool = False,
         read: str | None = None) -> dict:
    """The envelope for one read, or ReadUnknown. Counts and times everything.

    `refusal_ok` reads a 401, 403 or 404 as UNKNOWN for this one read and
    leaves the door in use: a scope the door does not serve this caller
    (DRE-5848), never the door failing. `any_mode` asks whatever `BUREAU_READ`
    says: a read with no Linear copy behind it has nothing to roll out
    against (`split_history`). `on_only` asks in mode `on` alone: a read no
    reader shadows yet sends nothing in `shadow` either (DRE-9552). `read`
    names one of the `ASK_AGAIN_READS`: a
    401 there that `refusal_ok` does not cover is asked once more, at once,
    before it stops the door (`_ask_refused_again`)."""
    _require_max_age("max_age", max_age)
    if relations_max_age is not None:
        _require_max_age("relations_max_age", relations_max_age)
    if not any_mode and mode() == "off":
        raise ReadUnknown("off", f"{MODE_ENV} is off", unavailable=True)
    if on_only and mode() == "shadow":
        raise ReadUnknown("shadow", f"{MODE_ENV} is shadow, and nothing shadows this "
                          "read yet", unavailable=True)
    if _state["disabled"] is not None:
        raise ReadUnknown("unavailable", f"the door stopped answering earlier this "
                          f"run ({_state['disabled']})", unavailable=True)
    event = os.environ.get(EVENT_ENV, "")
    if event in REFUSED_EVENTS and not _reads_own_card(endpoint, query):
        _state["unavailable"] += 1
        if own_card() is None:
            # Nothing on this run is served: the door is not asked again.
            _disable(EVENT_REFUSED, f"a {event} run's token is refused by the door")
        raise ReadUnknown(EVENT_REFUSED, f"a {event} run's token is refused by the door",
                          unavailable=True)
    started = time.monotonic()

    def exchange() -> tuple[int, bytes]:
        _base()  # refused BEFORE a token is minted for it
        token = _token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "X-Bureau-Max-Age": str(max_age),
        }
        if relations_max_age is not None:
            headers["X-Bureau-Relations-Max-Age"] = str(relations_max_age)
        return _http_get(endpoint, query, headers)

    try:
        try:
            status, body = exchange()
            if (status == 401 and read in ASK_AGAIN_READS and not refusal_ok
                    and may_ask_again()):
                status, body = _ask_refused_again(read, body, exchange)
        except ReadUnknown as e:
            _state["unavailable"] += 1
            _disable(e.reason, e.detail)
            raise
        except Exception as e:  # noqa: BLE001 — network, timeout, TLS: all fallback
            reason = "timeout" if isinstance(e, TimeoutError) else "unavailable"
            _state["unavailable"] += 1
            _disable(reason, f"{type(e).__name__}: {e}")
            raise ReadUnknown(reason, f"{type(e).__name__}: {e}",
                              unavailable=True) from e
        if status == 404 and not_found_ok:
            _state["unknown"] += 1
            raise ReadUnknown("not-found", f"{endpoint}: 404", status=404)
        if status in (401, 403, 404) and refusal_ok:
            _state["unknown"] += 1
            text = body.decode("utf-8", "replace")[:200]
            raise ReadUnknown("not-found" if status == 404 else "refused",
                              f"HTTP {status} {text}", status=status)
        if status != 200:
            reason = {401: "refused", 403: "refused", 429: "throttled",
                      503: "closed"}.get(status, "unavailable")
            text = body.decode("utf-8", "replace")[:200]
            held = _linear_key_held() or LINEAR_HOLD in text
            _state["unavailable"] += 1
            _disable(reason, f"HTTP {status} {text}")
            raise ReadUnknown(reason, f"HTTP {status} {text}", status=status,
                              unavailable=True, linear_held=held)
        try:
            envelope = json.loads(body.decode("utf-8"))
        except ValueError as e:
            _state["unavailable"] += 1
            _disable("malformed", "the answer is not JSON")
            raise ReadUnknown("malformed", "the answer is not JSON",
                              unavailable=True) from e
        return envelope
    finally:
        _state["door_ms"] += (time.monotonic() - started) * 1000.0


def _malformed(detail: str) -> ReadUnknown:
    """A door answering outside its contract is a door bug: UNKNOWN, and not
    asked again this run."""
    _state["unavailable"] += 1
    _disable("malformed", detail)
    return ReadUnknown("malformed", detail, unavailable=True)


def _missing_paths(value, shape, path: str = "",
                   nullable: frozenset = _NULLABLE) -> list[str]:
    """Every field path `shape` names that `value` does not carry. A key in
    `nullable` may be null; every other leaf must be present and non-null."""
    if shape is None:
        return []
    if not isinstance(value, dict):
        return [path or "<node>"]
    out = []
    for key, sub in shape.items():
        here = f"{path}.{key}" if path else key
        if key not in value:
            out.append(here)
            continue
        child = value[key]
        if child is None:
            if key not in nullable:
                out.append(f"{here} (null)")
            continue
        if key == "nodes" and isinstance(sub, dict):
            if not isinstance(child, list):
                out.append(f"{here} (not a list)")
                continue
            for i, item in enumerate(child):
                out.extend(_missing_paths(item, sub, f"{here}[{i}]", nullable))
        elif isinstance(sub, dict):
            out.extend(_missing_paths(child, sub, here, nullable))
    return out


def _accept(envelope: dict, *, max_age: int, shape: dict,
            relations: bool, nodes_key: str = "issues",
            nullable: frozenset = _NULLABLE) -> DoorRead:
    """Validate a 200 envelope whole, or raise. Never returns part of one.
    `nullable` is the leaves `shape` allows to be null (`_NULLABLE` unless a
    shape adds its own, as `lane_history` does)."""
    if not isinstance(envelope, dict) or envelope.get("schema") != SCHEMA:
        raise _malformed(f"schema is not {SCHEMA!r}")
    verdict = envelope.get("verdict")
    fresh = envelope.get("freshness") or {}
    if verdict == "UNKNOWN":
        reason = (fresh.get("reason") or "unknown") if isinstance(fresh, dict) else "unknown"
        _state["unknown"] += 1
        raise ReadUnknown(str(reason), "the door answered UNKNOWN")
    if verdict != "FRESH":
        raise _malformed(f"verdict {verdict!r}")
    if not isinstance(fresh, dict) or not fresh.get("as_of"):
        raise _malformed("FRESH without freshness.as_of")
    age = fresh.get("age_seconds")
    if not isinstance(age, (int, float)) or isinstance(age, bool):
        raise _malformed("FRESH without a numeric freshness.age_seconds")
    if age > max_age:
        # The door should have said UNKNOWN; the client holds the line anyway.
        _state["unknown"] += 1
        raise ReadUnknown(STALE, f"age {age}s is past this reader's {max_age}s",
                          trailing=age - max_age)
    if relations and not fresh.get("relations_as_of"):
        raise _malformed("relations asked for and no freshness.relations_as_of")
    caller = envelope.get("caller") or {}
    repository = os.environ.get("GITHUB_REPOSITORY")
    if repository and isinstance(caller, dict) and caller.get("repository") and (
            str(caller["repository"]).lower() != repository.lower()):
        raise _malformed(f"answered for {caller.get('repository')!r}, not {repository!r}")
    container = envelope.get(nodes_key)
    if not isinstance(container, dict) or not isinstance(container.get("nodes"), list):
        raise _malformed(f"FRESH without {nodes_key}.nodes")
    nodes = private_finding.hide(container["nodes"])  # DRE-13906
    for node in nodes:
        missing = _missing_paths(node, shape, nullable=nullable)
        if missing:
            ident = node.get("identifier") if isinstance(node, dict) else None
            raise _malformed(f"{ident or 'a node'} lacks {', '.join(missing[:5])}")
    return DoorRead(
        nodes=nodes,
        as_of=fresh.get("as_of"),
        age_seconds=float(age),
        relations_as_of=fresh.get("relations_as_of"),
        viewer_id=((envelope.get("viewer") or {}).get("id")
                   if isinstance(envelope.get("viewer"), dict) else None),
        raw=envelope,
    )


def _card_shape(relations: bool) -> dict:
    return {**CARD_FIELDS, **RELATION_FIELDS} if relations else dict(CARD_FIELDS)


# ── The four reads ──────────────────────────────────────────────────────────


@_falls_back("board")
def board(lanes, *, scope: str = "repo", max_age: int, comments: int = 50,
          relations: bool = False, relations_max_age: int | None = None) -> DoorRead:
    """Every card in `lanes`, for this repo's tenant (`scope=repo`) or the
    fleet (`scope=fleet`, steward repos only). Whole, or ReadUnknown.

    A `scope=fleet` read the door refuses (401, 403, 404) is UNKNOWN for this
    read only — `refused` or `not-found` — and the door stays in use for the
    rest of the run (DRE-5848)."""
    wanted = [str(lane) for lane in lanes]
    if not wanted:
        raise ValueError("bureau_read.board: no lanes asked for")
    if scope not in ("repo", "fleet"):
        raise ValueError(f"bureau_read.board: scope {scope!r}")
    query = {"lanes": ",".join(wanted), "scope": scope, "comments": str(comments),
             "relations": "1" if relations else "0"}
    if relations:
        relations_max_age = relations_max_age or RELATIONS_MAX_AGE
    envelope = _get("/board", query, max_age=max_age,
                    relations_max_age=relations_max_age if relations else None,
                    refusal_ok=scope == "fleet", read="board")
    read = _accept(envelope, max_age=max_age, shape=_card_shape(relations),
                   relations=relations)
    echoed = envelope.get("lanes")
    if not isinstance(echoed, list) or set(echoed) != set(wanted):
        raise _malformed(f"FRESH /board affirmed lanes {echoed!r}, asked {wanted!r} — "
                         "an unaffirmed lane is never read as an empty one")
    for node in read.nodes:
        lane = (node.get("state") or {}).get("name")
        if lane not in wanted:
            raise _malformed(f"{node.get('identifier')} is in {lane!r}, not a lane asked for")
    _state["served"] += 1
    return read


#: The widest comment window `/cards` serves besides `all`: the door's own
#: `COMMENT_WINDOW` (agent-bureau `console/backend/pipeline_read.py`). Any
#: other window is answered HTTP 400, and one 400 closes the door for the
#: rest of the run — the sweep lost it every pass from 2026-12-02 to the epic
#: record's 250 (DRE-9704).
CARDS_COMMENTS_MAX = 50

#: The most identifiers one `/cards` question may name: the door's own
#: `MAX_IDS` (agent-bureau `console/backend/pipeline_read.py`). It answers a
#: longer list HTTP 400, and one 400 closes it for the rest of the run, so a
#: caller whose list can be longer asks in several questions (DRE-15275).
CARDS_IDS_MAX = 50


def check_cards_comments(value) -> None:
    """Raise `ValueError` naming `value` unless the door's `/cards` serves it:
    a whole number 0 to `CARDS_COMMENTS_MAX`, or `"all"`. The one rule,
    checked before anything is asked by `cards`, `door_reads.cards` and
    `linear_ops._cards_via_door` — outside the `try` that turns any door
    error into a Linear fallback, so a caller's bug fails in a test rather
    than closing the door in production (DRE-9704)."""
    if value == "all" and isinstance(value, str):
        return
    if (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value <= CARDS_COMMENTS_MAX):
        return
    raise ValueError(f"bureau_read.cards: comments must be 0 to {CARDS_COMMENTS_MAX} or 'all' "
                     f"(the door answers anything else 400), got {value!r}")


@_falls_back("cards")
def cards(ids, *, max_age: int, comments: int | str = 50, relations: bool = True,
          relations_max_age: int | None = None) -> DoorRead:
    """Exactly the cards named — every one of them, or ReadUnknown.

    `comments="all"` asks for every stored comment, and then the WHOLE thread
    is the answer: a node whose `comments.pageInfo.hasNextPage` is true (the
    door cannot prove it holds the whole thread) is half an answer, so the
    read is UNKNOWN `thread-incomplete`. The door stays in use: one card's
    thread is not the door failing. Any other `comments` is a count the door
    serves (`check_cards_comments`), refused before a request is sent.
    """
    check_cards_comments(comments)
    wanted = [str(i).strip().upper() for i in ids if str(i).strip()]
    if not wanted:
        return DoorRead(nodes=[])
    query = {"ids": ",".join(wanted), "comments": str(comments),
             "relations": "1" if relations else "0"}
    if relations:
        relations_max_age = relations_max_age or RELATIONS_MAX_AGE
    envelope = _get("/cards", query, max_age=max_age,
                    relations_max_age=relations_max_age if relations else None,
                    not_found_ok=True, read="cards")
    read = _accept(envelope, max_age=max_age, shape=_card_shape(relations),
                   relations=relations)
    got = [str(n.get("identifier") or "").upper() for n in read.nodes]
    if sorted(got) != sorted(set(wanted)):
        raise _malformed(f"/cards answered {sorted(got)} for {sorted(set(wanted))}")
    if comments == "all":
        partial = [n.get("identifier") for n in read.nodes
                   if ((n.get("comments") or {}).get("pageInfo") or {}).get("hasNextPage")
                   is not False]
        if partial:
            _state["unknown"] += 1
            raise ReadUnknown("thread-incomplete",
                              f"the door cannot prove it holds every comment on "
                              f"{', '.join(sorted(map(str, partial)))}")
    _state["served"] += 1
    return read


@_falls_back("dependents")
def dependents(identifier: str, *, max_age: int, lanes=None, comments: int = 50,
               relations_max_age: int | None = None) -> DoorRead:
    """The cards `identifier` blocks — every card whose relations name it as a
    `blocks` — in `lanes` (every lane the door holds when None), each a board
    node with its relations. Whole, or ReadUnknown: a candidate whose relations
    the door cannot read makes the list unprovable, and the door says so."""
    ident = str(identifier).strip().upper()
    query = {"comments": str(comments), "relations": "1"}
    wanted = [str(lane) for lane in lanes] if lanes is not None else None
    if wanted:
        query = {"lanes": ",".join(wanted), **query}
    envelope = _get(f"/cards/{urllib.parse.quote(ident, safe='')}/dependents", query,
                    max_age=max_age,
                    relations_max_age=relations_max_age or RELATIONS_MAX_AGE,
                    not_found_ok=True, read="dependents")
    read = _accept(envelope, max_age=max_age, shape=_card_shape(True), relations=True)
    for node in read.nodes:
        lane = (node.get("state") or {}).get("name")
        if wanted and lane not in wanted:
            raise _malformed(f"/dependents of {ident} answered {node.get('identifier')} "
                             f"in {lane!r}, not a lane asked for")
        if not any(rel.get("type") == "blocks"
                   and (rel.get("issue") or {}).get("identifier") == ident
                   for rel in (node.get("inverseRelations") or {}).get("nodes") or []):
            raise _malformed(f"/dependents of {ident} answered {node.get('identifier')}, "
                             "whose relations do not name it")
    _state["served"] += 1
    return read


@_falls_back("workflow-states")
def workflow_states(*, max_age: int) -> DoorRead:
    """The team's workflow states (`id name type`), for BP-3's state cache."""
    envelope = _get("/workflow-states", {}, max_age=max_age, read="workflow-states")
    read = _accept(envelope, max_age=max_age, shape=WORKFLOW_STATE_FIELDS,
                   relations=False, nodes_key="workflowStates")
    if not read.nodes:
        raise _malformed("/workflow-states answered no states")
    _state["served"] += 1
    return read


# ── The search (DRE-6100's route, DRE-7236's client) ────────────────────────
#: `GET /search?term=<text>&first=<1-50>&scope=repo|fleet` — what Linear's
#: `searchIssues` would find for `term`, served from the console's record.
SEARCH_PATH = "/search"
#: An hour, the workflow-state map's bound: the groomer searches for cards
#: that were finished days ago, and a card finished in the last hour is one
#: the next morning's run finds.
SEARCH_MAX_AGE = 3600
#: DRE-6100's `first`: 25 when not given, never more than 50.
SEARCH_FIRST = 25
SEARCH_FIRST_MAX = 50
#: Every node is exactly these fields — DRE-6100's `_search_answer`, the same
#: four `groom_lookups` selects from Linear's `searchIssues`.
SEARCH_FIELDS = {"identifier": None, "title": None, "createdAt": None,
                 "state": {"name": None}}


def _extra_paths(value, shape, path: str = "") -> list[str]:
    """Every field path `value` carries that `shape` does not name."""
    if not isinstance(value, dict) or not isinstance(shape, dict):
        return []
    out = []
    for key, child in value.items():
        here = f"{path}.{key}" if path else key
        if key not in shape:
            out.append(here)
        else:
            out.extend(_extra_paths(child, shape[key], here))
    return out


@_falls_back("search")
def search(term: str, *, first: int = SEARCH_FIRST, scope: str = "fleet") -> DoorRead:
    """The cards the door's search finds for `term` — the whole answer, or
    ReadUnknown. Never part of one.

    The board reads' rules, unchanged: the mode is read once, every request
    carries a fresh OIDC token, and after one failure the door is not asked
    again this run. A `scope=fleet` read answered 401, 403 or 404 is UNKNOWN
    for that one read and the door stays in use — the exception `board`
    makes (DRE-5848), for the same reason: the door declining the fleet
    SCOPE to this caller is not the door failing.

    Every node carries exactly `SEARCH_FIELDS`. A missing field and an extra
    one are both a door answering outside its contract: UNKNOWN `malformed`,
    and the door is not asked again."""
    text = term.strip() if isinstance(term, str) else ""
    if not text:
        raise ValueError(f"bureau_read.search: no term, got {term!r}")
    if (not isinstance(first, int) or isinstance(first, bool)
            or not 1 <= first <= SEARCH_FIRST_MAX):
        raise ValueError(f"bureau_read.search: first must be 1 to {SEARCH_FIRST_MAX}, "
                         f"got {first!r}")
    if scope not in ("repo", "fleet"):
        raise ValueError(f"bureau_read.search: scope {scope!r}")
    envelope = _get(SEARCH_PATH, {"term": text, "first": str(first), "scope": scope},
                    max_age=SEARCH_MAX_AGE, refusal_ok=scope == "fleet")
    read = _accept(envelope, max_age=SEARCH_MAX_AGE, shape=SEARCH_FIELDS,
                   relations=False)
    for node in read.nodes:
        extra = _extra_paths(node, SEARCH_FIELDS)
        if extra:
            raise _malformed(f"/search: {node.get('identifier') or 'a node'} carries "
                             f"{', '.join(extra[:5])}, not one of the four fields")
    _state["served"] += 1
    return read


# ── Children, lane history and comment search (DRE-9298's routes, DRE-9552) ──
# The three reads the console's door added for DRE-9299's readers: a card's
# children (DRE-9302), a card's lane history (DRE-9304) and comment search
# (DRE-9301). Each follows the board reads' token, throttle, refusal and
# `read-fallback:` rules, and is asked in mode `on` only: no reader shadows
# them, so `shadow` sends nothing, as `off` does. None is in `ASK_AGAIN_READS`:
# their unknowns wait on a console proof, not on a sync's trailing seconds.
#: `GET /cards/<identifier>/children?scope=…&comments=…&relations=0|1`.
CHILDREN_PATH = "/cards/{identifier}/children"
#: `GET /lane-history?ids=…&first=…&scope=…`.
LANE_HISTORY_PATH = "/lane-history"
#: `GET /comment-search?contains=…&since=…[&until=…][&starts_with=…][&label=…]&scope=…`.
COMMENT_SEARCH_PATH = "/comment-search"
#: Two minutes each, the board's bound.
CHILDREN_MAX_AGE = 120
LANE_HISTORY_MAX_AGE = 120
COMMENT_SEARCH_MAX_AGE = 120
#: One `/lane-history` node: the card's newest `first` lane moves, newest
#: first, the creation row never among them. `pageInfo.endCursor` is served
#: null and not required.
LANE_HISTORY_FIELDS = {"identifier": None,
                       "history": {"pageInfo": {"hasNextPage": None},
                                   "nodes": {"createdAt": None, "fromState": {"name": None},
                                             "toState": {"name": None}}}}
#: The one nullable leaf the lane-history shape adds, and only there: a move
#: whose lane of origin the store does not know.
_LANE_HISTORY_NULLABLE = _NULLABLE | {"fromState"}
#: One `/comment-search` node: a matching comment and the card it is on.
COMMENT_SEARCH_FIELDS = {"id": None, "createdAt": None, "body": None,
                         "issue": {"identifier": None, "labels": {"nodes": {"name": None}}}}
CHILDREN_COMMENTS_MAX = 50
LANE_HISTORY_IDS_MAX = 50
LANE_HISTORY_FIRST_MAX = 250


def _count(name: str, value, low: int, high: int, where: str) -> int:
    if (not isinstance(value, int) or isinstance(value, bool)
            or not low <= value <= high):
        raise ValueError(f"bureau_read.{where}: {name} must be {low} to {high}, "
                         f"got {value!r}")
    return value


def _scope(value, where: str) -> str:
    if value not in ("repo", "fleet"):
        raise ValueError(f"bureau_read.{where}: scope {value!r}")
    return value


@_falls_back("children")
def children(identifier, *, max_age: int, scope: str = "repo", comments: int = 0,
             relations: bool = False) -> DoorRead:
    """Every child of `identifier`, in every lane the store holds (`Archived`
    included), oldest `createdAt` first, then identifier — each exactly the
    node `/cards` serves (`CARD_FIELDS`, plus `RELATION_FIELDS` when
    `relations`). Whole, or ReadUnknown.

    A 404 — the card is absent or another tenant's — is UNKNOWN `not-found`
    for this read, and a `scope=fleet` 401, 403 or 404 is UNKNOWN `refused`
    or `not-found`; in both the door stays in use. The door's own UNKNOWN
    (`children-unproved`, …) is raised with its reason."""
    ident = str(identifier).strip().upper()
    if not ident:
        raise ValueError(f"bureau_read.children: no identifier, got {identifier!r}")
    _scope(scope, "children")
    _count("comments", comments, 0, CHILDREN_COMMENTS_MAX, "children")
    query = {"scope": scope, "comments": str(comments),
             "relations": "1" if relations else "0"}
    envelope = _get(CHILDREN_PATH.format(identifier=urllib.parse.quote(ident, safe="")),
                    query, max_age=max_age,
                    relations_max_age=RELATIONS_MAX_AGE if relations else None,
                    not_found_ok=True, refusal_ok=scope == "fleet", on_only=True)
    read = _accept(envelope, max_age=max_age, shape=_card_shape(relations),
                   relations=relations)
    _state["served"] += 1
    return read


@_falls_back("lane-history")
def lane_history(ids, *, max_age: int, first: int = 50, scope: str = "repo") -> DoorRead:
    """One node per DISTINCT card in `ids` (1 to 50 of them), in the order
    each was first named, each `LANE_HISTORY_FIELDS`: the card's newest
    `first` (1 to 250) lane moves, newest first. Duplicates (case-insensitive)
    are asked once, so the answer may be shorter than `ids` — never zip the
    two by index. `fromState` may be null, and nothing else new may. Whole,
    or ReadUnknown — a 404 and a `scope=fleet` refusal as `children` reads
    them, the door's own UNKNOWN (`history-unproved`, …) with its reason."""
    if isinstance(ids, str):
        raise ValueError(f"bureau_read.lane_history: ids must be a list, got {ids!r}")
    wanted = list(dict.fromkeys(str(i).strip().upper() for i in ids if str(i).strip()))
    if not 1 <= len(wanted) <= LANE_HISTORY_IDS_MAX:
        raise ValueError(f"bureau_read.lane_history: ids must be 1 to "
                         f"{LANE_HISTORY_IDS_MAX} identifiers, got {len(wanted)}")
    _count("first", first, 1, LANE_HISTORY_FIRST_MAX, "lane_history")
    _scope(scope, "lane_history")
    envelope = _get(LANE_HISTORY_PATH,
                    {"ids": ",".join(wanted), "first": str(first), "scope": scope},
                    max_age=max_age, not_found_ok=True, refusal_ok=scope == "fleet",
                    on_only=True)
    read = _accept(envelope, max_age=max_age, shape=LANE_HISTORY_FIELDS,
                   relations=False, nullable=_LANE_HISTORY_NULLABLE)
    got = [str(n.get("identifier") or "").upper() for n in read.nodes]
    if got != wanted:
        raise _malformed(f"/lane-history answered {got} for {wanted}, in that order")
    _state["served"] += 1
    return read


@_falls_back("comment-search")
def comment_search(contains: str, *, since: str, max_age: int, until: str | None = None,
                   starts_with: str | None = None, label: str | None = None,
                   scope: str = "repo") -> DoorRead:
    """Every comment whose body holds `contains`, made at `since` or later
    (and before `until` when given), newest `createdAt` first, then `id` —
    each `COMMENT_SEARCH_FIELDS`. `since` and `until` are ISO-8601 instants
    with an offset or `Z`. Whole, or ReadUnknown.

    The envelope carries `comments` and `unproved`, and no `issues`.
    `DoorRead.raw["unproved"]` is the door's integer; a FRESH answer without
    one is malformed. The door's own UNKNOWN (`thread-unproved`,
    `too-many-matches`, …) is raised with its reason, and a `scope=fleet`
    refusal is UNKNOWN for this read only."""
    if not isinstance(contains, str) or not contains.strip():
        raise ValueError(f"bureau_read.comment_search: no text to find, got {contains!r}")
    if not _instant(since):
        raise ValueError(f"bureau_read.comment_search: since must be an ISO-8601 "
                         f"instant with an offset or Z, got {since!r}")
    if until is not None and not _instant(until):
        raise ValueError(f"bureau_read.comment_search: until must be an ISO-8601 "
                         f"instant with an offset or Z, got {until!r}")
    _scope(scope, "comment_search")
    query = {"contains": contains, "since": since}
    for key, value in (("until", until), ("starts_with", starts_with), ("label", label)):
        if value is not None:
            query[key] = value
    query["scope"] = scope
    envelope = _get(COMMENT_SEARCH_PATH, query, max_age=max_age,
                    refusal_ok=scope == "fleet", on_only=True)
    read = _accept(envelope, max_age=max_age, shape=COMMENT_SEARCH_FIELDS,
                   relations=False, nodes_key="comments")
    unproved = envelope.get("unproved")
    if not isinstance(unproved, int) or isinstance(unproved, bool) or unproved < 0:
        raise _malformed(f"FRESH /comment-search with unproved {unproved!r}, "
                         "not a count")
    _state["served"] += 1
    return read


# ── The planner line's order (DRE-5807) ─────────────────────────────────────
#: `GET /planning-order` → `{"order": ["DRE-…", …], "set_at", "set_by",
#: "read_at"}` — the order the CEO set by dragging the Overview's In line
#: cards (agent-bureau DRE-5782). An empty order means arrival order.
PLANNING_ORDER_PATH = "/planning-order"


@dataclass
class PlanningOrder:
    """The order the CEO set for the planner line: identifiers, first first."""

    order: list
    set_at: str | None = None
    set_by: str | None = None
    read_at: str | None = None


def _text_or_none(value) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def planning_order() -> PlanningOrder:
    """The planner line's order, or ReadUnknown. Never part of one.

    Not one of the board reads above, and it does not follow two of their
    rules, on purpose:

    * It is asked whatever `BUREAU_READ` says. The mode is the board reads'
      rollout switch — off, then shadow against Linear, then on — and the
      order has no Linear copy to shadow or fall back to. The door's address
      (`BUREAU_READ_URL`) and an OIDC token are what it needs; without either
      it is ReadUnknown, and the planner line runs in arrival order.
    * A failure here never stops the door for the run's other reads. The
      endpoint is new, so a door that predates it answers 404, and the board
      reads must not pay for that. It is asked once per run, so one slow
      answer costs one wait. It still honors the rules that protect the door:
      a door that already stopped answering this run is not asked again, and
      a `pull_request` run never asks (the door refuses those tokens, S7).

    No freshness header: the order is the console's own record, not a copy of
    Linear's. Nothing here touches the run's counters or prints anything: the
    caller (`planner_allowance.planning_order`) says the one line.
    """
    if _state["disabled"] is not None:
        raise ReadUnknown("unavailable", f"the door stopped answering earlier this "
                          f"run ({_state['disabled']})", unavailable=True)
    event = os.environ.get(EVENT_ENV, "")
    if event in REFUSED_EVENTS:
        raise ReadUnknown("event-refused", f"a {event} run's token is refused by the door",
                          unavailable=True)
    try:
        _base()  # refused BEFORE a token is minted for it
        token = _token()
        status, body = _http_get(PLANNING_ORDER_PATH, {}, {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        })
    except ReadUnknown:
        raise
    except Exception as e:  # noqa: BLE001 — network, timeout, TLS: all ReadUnknown
        reason = "timeout" if isinstance(e, TimeoutError) else "unavailable"
        raise ReadUnknown(reason, f"{type(e).__name__}: {e}", unavailable=True) from e
    if status != 200:
        reason = {401: "refused", 403: "refused", 404: "not-found", 429: "throttled",
                  503: "closed"}.get(status, "unavailable")
        text = body.decode("utf-8", "replace")[:200]
        raise ReadUnknown(reason, f"HTTP {status} {text}", status=status, unavailable=True)
    try:
        answer = json.loads(body.decode("utf-8"))
    except ValueError as e:
        raise ReadUnknown("malformed", "the answer is not JSON", unavailable=True) from e
    order = answer.get("order") if isinstance(answer, dict) else None
    if not isinstance(order, list) or not all(isinstance(i, str) for i in order):
        raise ReadUnknown("malformed", "the answer carries no `order` list of identifiers",
                          unavailable=True)
    wanted = [i.strip().upper() for i in order if i.strip()]
    return PlanningOrder(
        order=list(dict.fromkeys(wanted)),
        set_at=_text_or_none(answer.get("set_at")),
        set_by=_text_or_none(answer.get("set_by")),
        read_at=_text_or_none(answer.get("read_at")),
    )


# ── The split history (DRE-6055) ────────────────────────────────────────────
#: `GET /split-history?since=<ISO-8601>` — the split ledger's history, derived
#: by the console from its own record of the board (agent-bureau DRE-6054).
SPLIT_HISTORY_PATH = "/split-history"
#: An hour: the ledger it replaces was refreshed once a day, and the door
#: checks the header when it is sent rather than requiring it.
SPLIT_HISTORY_MAX_AGE = 3600
#: Every key of one served row — DRE-6054's response, exactly. `piece_repos`
#: is the one key the committed ledger never carried: each piece's `repo:`
#: slug, or None, so the pieces' pull requests can be read from GitHub.
SPLIT_HISTORY_ROW_FIELDS = (
    "card", "title", "state", "created_at", "reasons", "size", "role",
    "declared_files", "declared_file_count", "pieces", "pieces_named",
    "deaths", "dollars", "tells", "tell_evidence", "unreadable", "piece_repos",
)
#: The answer's own keys, each with the type it must carry.
_SPLIT_HISTORY_SHAPE = {
    "read_at": str, "since": str, "rows": list, "children_by_month": dict,
    "unreadable": list, "unknown": list,
}


def split_history(since: str) -> dict:
    """The split ledger's history since `since`, as the door serves it — the
    whole answer, or ReadUnknown. Never part of one.

    The board reads' token, `X-Bureau-Max-Age` and refusal handling, unchanged:
    one failure, and the door is not asked again this run. Two differences, on
    purpose, both shared with `planning_order`:

    * It is asked whatever `BUREAU_READ` says. The mode is the board reads'
      rollout switch against Linear, and this read has no Linear copy behind
      it any more. It never falls back to one: that is the door's H1 rule,
      and the reason the read moved here (DRE-6055). A caller that cannot
      have the answer says it could not be read.
    * The answer sits outside the lane envelope (no freshness verdict): the
      rows are the console's own derivation, not a copy of Linear's cards.
    """
    if not isinstance(since, str) or not since.strip():
        raise ValueError(f"bureau_read.split_history: since must be an ISO-8601 "
                         f"instant, got {since!r}")
    answer = _get(SPLIT_HISTORY_PATH, {"since": since.strip()},
                  max_age=SPLIT_HISTORY_MAX_AGE, any_mode=True)
    if not isinstance(answer, dict) or answer.get("schema") != SCHEMA:
        raise _malformed(f"/split-history: schema is not {SCHEMA!r}")
    for key, kind in _SPLIT_HISTORY_SHAPE.items():
        if not isinstance(answer.get(key), kind):
            raise _malformed(f"/split-history: {key} is not a {kind.__name__}")
    for row in answer["rows"]:
        missing = ([f for f in SPLIT_HISTORY_ROW_FIELDS if f not in row]
                   if isinstance(row, dict) else ["<row>"])
        if missing:
            ident = row.get("card") if isinstance(row, dict) else None
            raise _malformed(f"/split-history: {ident or 'a row'} lacks "
                             f"{', '.join(missing[:5])}")
    _state["served"] += 1
    return answer


# ── The groom decisions (DRE-7821) ──────────────────────────────────────────
#: `GET /groom-removals[?since=<ISO-8601>]` — the console's record of every
#: groom decision the CEO made on a proposal (agent-bureau DRE-6660).
GROOM_REMOVALS_PATH = "/groom-removals"
#: An hour, as the split history: the record changes when the CEO answers a
#: proposal, once a morning at most.
GROOM_REMOVALS_MAX_AGE = 3600
#: Every key of one served decision — DRE-6660's response, exactly.
GROOM_REMOVAL_FIELDS = (
    "id", "recorded_at", "standing_card", "proposal_id", "card", "decision",
    "reason", "hold_until_card", "hold_until_date", "actor_name", "comment",
)
#: The one key a decision must never carry: the door serves the CEO's name,
#: never his login.
_GROOM_REMOVAL_REFUSED = "actor_login"


def _instant(value) -> bool:
    """True for an ISO-8601 date and time with an offset or `Z`."""
    if not isinstance(value, str) or "T" not in value:
        return False
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return False
    return parsed.tzinfo is not None


def groom_removals(since: str | None = None) -> dict:
    """Every stored groom decision, or those recorded since `since`, as the
    door serves them — the whole answer, or ReadUnknown. Never part of one.

    Read exactly as `split_history` is: the board reads' token,
    `X-Bureau-Max-Age` and refusal handling, one failure and the door is not
    asked again this run, asked whatever `BUREAU_READ` says (this record has
    no Linear copy behind it), and the answer outside the lane envelope. A
    missing `BUREAU_READ_URL` or `id-token: write` is ReadUnknown before any
    request, and its reason says which. `decision` is passed through unread.
    """
    if since is not None and not _instant(since):
        raise ValueError(f"bureau_read.groom_removals: since must be an ISO-8601 "
                         f"instant with an offset or Z, got {since!r}")
    query = {"since": since.strip()} if since is not None else {}
    answer = _get(GROOM_REMOVALS_PATH, query,
                  max_age=GROOM_REMOVALS_MAX_AGE, any_mode=True)
    if not isinstance(answer, dict) or answer.get("schema") != SCHEMA:
        raise _malformed(f"/groom-removals: schema is not {SCHEMA!r}")
    for key in ("reasons", "decisions"):
        if not isinstance(answer.get(key), list):
            raise _malformed(f"/groom-removals: {key} is not a list")
    for reason in answer["reasons"]:
        if not (isinstance(reason, dict) and isinstance(reason.get("key"), str)
                and isinstance(reason.get("label"), str)):
            raise _malformed("/groom-removals: a reason is not {key, label} strings")
    for row in answer["decisions"]:
        if not isinstance(row, dict):
            raise _malformed("/groom-removals: a decision is not an object")
        ident = row.get("card") if isinstance(row.get("card"), str) else None
        if _GROOM_REMOVAL_REFUSED in row:
            raise _malformed(f"/groom-removals: {ident or 'a decision'} carries "
                             f"{_GROOM_REMOVAL_REFUSED}")
        missing = [f for f in GROOM_REMOVAL_FIELDS if f not in row]
        if missing:
            raise _malformed(f"/groom-removals: {ident or 'a decision'} lacks "
                             f"{', '.join(missing[:5])}")
    _state["served"] += 1
    return answer


# ── The open console alerts (DRE-8632) ──────────────────────────────────────
#: `GET /alerts` — every system alert the console's Alerts tab serves as open,
#: at WARN or CRITICAL, oldest `raised_at` first, then by `kind` (agent-bureau's
#: `console/backend/pipeline_read.py`, the contract of epic DRE-8606). It takes
#: no query parameter: the door answers any one 400.
OPEN_ALERTS_PATH = "/alerts"
#: Five minutes: the full sweep reads it once a pass to resolve the alerts it
#: raised, and a pass is fifteen minutes apart.
OPEN_ALERTS_MAX_AGE = 300
#: Every key of one served alert — the contract's row, exactly. `card` is the
#: last `:`-separated segment of `kind` when it is `DRE-<n>`, else null.
OPEN_ALERT_FIELDS = ("kind", "severity", "title", "raised_at", "card")


def open_alerts() -> dict:
    """Every open console alert at WARN or CRITICAL, as the door serves it —
    the whole answer, or ReadUnknown naming what was wrong. Never part of one.

    Read exactly as `split_history` and `groom_removals` are: the board reads'
    token, `X-Bureau-Max-Age` and refusal handling, one failure and the door
    is not asked again this run, asked whatever `BUREAU_READ` says (the
    alerts have no Linear copy behind them), and the answer outside the lane
    envelope. The door answers 503 when its database cannot be read, never an
    empty list in its place, so an empty `alerts` is a whole answer.
    """
    answer = _get(OPEN_ALERTS_PATH, {}, max_age=OPEN_ALERTS_MAX_AGE, any_mode=True)
    if not isinstance(answer, dict) or answer.get("schema") != SCHEMA:
        raise _malformed(f"/alerts: schema is not {SCHEMA!r}")
    if not isinstance(answer.get("alerts"), list):
        raise _malformed("/alerts: alerts is not a list")
    for row in answer["alerts"]:
        if not isinstance(row, dict):
            raise _malformed("/alerts: an alert is not an object")
        missing = [f for f in OPEN_ALERT_FIELDS if f not in row]
        if missing:
            kind = row.get("kind") if isinstance(row.get("kind"), str) else None
            raise _malformed(f"/alerts: {kind or 'an alert'} lacks "
                             f"{', '.join(missing)}")
    _state["served"] += 1
    return answer


# ── Every initiative's mandate (DRE-10263) ──────────────────────────────────
#: `GET /mandates` — the console's own record of each initiative's mandate
#: (agent-bureau's `console/backend/pipeline_read.py`, DRE-10261). It takes no
#: query parameter. Until a console release serving it is live the door
#: answers 404, which is a failed read, never "no mandates".
MANDATES_PATH = "/mandates"
#: Five minutes, as the open alerts: the sweep reads it once a pass, and a
#: revoked mandate is to stop starting epics within a pass or two.
MANDATES_MAX_AGE = 300
#: Every key of one served entry — the contract's entry, exactly.
#: `carried_from` is the Linear comment a signed mandate was carried from, or
#: null; `ends` is `standing` or `YYYY-MM-DD`; `status` `draft`, `signed` or
#: `revoked`; `by` who pressed, `at` when.
MANDATE_FIELDS = ("initiative_id", "initiative", "status", "epics", "cards_per_epic",
                  "repos", "ends", "kept_acts", "by", "at", "record_id", "carried_from")


def mandates() -> dict:
    """Every initiative's mandate, as the console records it — the whole
    answer, or ReadUnknown naming what was wrong. Never part of one.

    Read exactly as `open_alerts` is: the board reads' token,
    `X-Bureau-Max-Age` and refusal handling, one failure and the door is not
    asked again this run, asked whatever `BUREAU_READ` says (the mandates
    have no Linear copy behind them), and the answer outside the lane
    envelope. An entry missing any of `MANDATE_FIELDS` is malformed, never
    skipped: a skipped signed mandate would read as none, silently."""
    answer = _get(MANDATES_PATH, {}, max_age=MANDATES_MAX_AGE, any_mode=True)
    if not isinstance(answer, dict) or answer.get("schema") != SCHEMA:
        raise _malformed(f"/mandates: schema is not {SCHEMA!r}")
    if not isinstance(answer.get("mandates"), list):
        raise _malformed("/mandates: mandates is not a list")
    for row in answer["mandates"]:
        if not isinstance(row, dict):
            raise _malformed("/mandates: a mandate is not an object")
        missing = [f for f in MANDATE_FIELDS if f not in row]
        if missing:
            name = row.get("initiative") if isinstance(row.get("initiative"), str) else None
            raise _malformed(f"/mandates: {name or 'a mandate'} lacks "
                             f"{', '.join(missing)}")
    _state["served"] += 1
    return answer


# ── The shadow comparison (item 36, review M6) ──────────────────────────────
#: The two classes that decide the shadow bar. `door-older` is EXPLAINED: the
#: door's snapshot is older than the Linear read taken after it. Every other
#: class is a FAILURE of the shadow day, `same-stamp-different-value` above all.
DOOR_OLDER = "door-older"
SAME_STAMP = "same-stamp-different-value"
DOOR_NEWER = "door-newer"
EXPLAINED = frozenset({DOOR_OLDER})


def _stamp(value):
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _effective_stamp(node: dict):
    """The later of the node's `updatedAt` and the newest comment in its own
    window — the stamp both sides are classified by (DRE-5730).

    The door serves `updatedAt` as exactly this (AB-1's contract). Linear's
    own `updatedAt` moves for a comment, but not for one that lands within
    about a minute of its last bump (2026-10-03: 62 of 100 active cards had a
    newest comment up to 49 s after `updatedAt`). Compared raw, the door read
    FIRST would look newer than Linear read after it — `door-newer`, a
    failure — on a card where nothing differs but the arithmetic. Applied to
    both sides, the same activity is the same stamp. None when the node has
    no `updatedAt` (unstamped stays unstamped)."""
    stamp = _stamp(node.get("updatedAt"))
    if stamp is None:
        return None
    for comment in ((node.get("comments") or {}).get("nodes") or []):
        at = _stamp((comment or {}).get("createdAt"))
        if at is not None and at > stamp:
            stamp = at
    return stamp


def _normal(node: dict) -> dict:
    """The facts a decision reads, normalized: labels as a set, comments in
    order by (createdAt, body, author), relations as a set.

    ONLY the fields the node carries (DRE-5730). A key absent from a node is
    a field its query never selected — Reconcile's board read has no
    `parent` — and comparing it would report the query, not the data. Its
    Queued read selects `priority` since DRE-6567, so that is compared. A
    field that was selected and came back null is present, and IS compared.
    The door's own nodes are always whole: the client refuses a door answer
    missing any field (`missing-field`) before it gets here."""
    out = {}
    if "state" in node:
        out["lane"] = (node.get("state") or {}).get("name")
    if "labels" in node:
        out["labels"] = sorted({(lbl or {}).get("name") or "" for lbl in
                                ((node.get("labels") or {}).get("nodes") or [])})
    if "title" in node:
        out["title"] = node.get("title")
    if "description" in node:
        # The door serves "" where Linear may send null: one fact, not two.
        out["description"] = node.get("description") or ""
    if "priority" in node:
        # 0 is Linear's "No priority"; null says the same: one fact, not two.
        out["priority"] = node.get("priority") or 0
    if "parent" in node:
        parent = node.get("parent")
        out["parent"] = ((parent.get("identifier"), (parent.get("state") or {}).get("name"))
                         if parent else None)
    if "children" in node:
        out["children"] = bool((node.get("children") or {}).get("nodes"))
    if "comments" in node:
        out["comments"] = [
            (c.get("createdAt"), c.get("body"), (c.get("user") or {}).get("id"))
            for c in ((node.get("comments") or {}).get("nodes") or [])
        ]
    rels = node.get("inverseRelations")
    if rels is not None:
        out["relations"] = sorted(
            (r.get("type"), (r.get("issue") or {}).get("identifier"),
             ((r.get("issue") or {}).get("state") or {}).get("name"))
            for r in (rels.get("nodes") or []))
        out["relations_partial"] = bool((rels.get("pageInfo") or {}).get("hasNextPage"))
    return out


@dataclass
class Diff:
    klass: str
    identifier: str
    field: str
    door: object
    linear: object

    @property
    def explained(self) -> bool:
        return self.klass in EXPLAINED


def _short(value) -> str:
    text = repr(value)
    return text if len(text) <= 80 else f"{text[:77]}..."


def compare(door_nodes, linear_nodes, *, door_as_of: str | None,
            fields: tuple | None = None) -> list[Diff]:
    """Classify every difference between the door's answer and Linear's.

    The door is read FIRST, so it is never the newer of the two. Per card,
    by each side's `_effective_stamp` (`updatedAt` or a later comment):
    a difference with the door's stamp earlier than Linear's is
    `door-older`; with the same stamp it is `same-stamp-different-value`; a
    door stamp later than Linear's is `door-newer` (a failure: impossible when
    the door was read first). Only fields BOTH nodes carry are compared
    (`_normal`). A card only Linear holds is `door-older` when it
    changed after the door's `as_of`, else a same-stamp failure (the door
    should have held it). A card only the door holds left the lanes after the
    door's snapshot, which the later Linear read proves — `door-older`.
    Relation differences are `door-older`: relations ride the console's poll,
    and the shadow cannot prove relation freshness (review R10) — the live
    re-check before every promotion is what guards them.
    Comments that Linear holds and the door does not, all newer than the door's
    `as_of`, are `door-older`.
    """
    door = {str(n.get("identifier")): n for n in door_nodes}
    linear = {str(n.get("identifier")): n for n in linear_nodes}
    as_of = _stamp(door_as_of)
    out: list[Diff] = []
    for ident in sorted(set(door) | set(linear)):
        d, l_ = door.get(ident), linear.get(ident)
        if d is None:
            changed = _stamp(l_.get("updatedAt"))
            klass = DOOR_OLDER if (changed and as_of and changed > as_of) else SAME_STAMP
            out.append(Diff(klass, ident, "presence", None, (l_.get("state") or {}).get("name")))
            continue
        if l_ is None:
            out.append(Diff(DOOR_OLDER, ident, "presence",
                            (d.get("state") or {}).get("name"), None))
            continue
        nd, nl = _normal(d), _normal(l_)
        ds, ls = _effective_stamp(d), _effective_stamp(l_)
        for key in sorted(set(nd) | set(nl)):
            if fields is not None and key not in fields:
                continue
            if key not in nd or key not in nl or nd[key] == nl[key]:
                continue
            if key in ("relations", "relations_partial"):
                klass = DOOR_OLDER
            elif key == "comments" and _comments_explained(nd[key], nl[key], as_of):
                klass = DOOR_OLDER
            elif ds is None or ls is None:
                klass = SAME_STAMP
            elif ds < ls:
                klass = DOOR_OLDER
            elif ds == ls:
                klass = SAME_STAMP
            else:
                klass = DOOR_NEWER
            out.append(Diff(klass, ident, key, nd[key], nl[key]))
    return out


def _comments_explained(door_c: list, linear_c: list, as_of) -> bool:
    """Linear's window holds comments the door's does not, and every one of
    them was posted after the door's `as_of`."""
    if as_of is None:
        return False
    extra = [c for c in linear_c if c not in door_c]
    missing = [c for c in door_c if c not in linear_c]
    if not extra:
        return False
    newer = all((_stamp(c[0]) or as_of) > as_of for c in extra)
    # A window is newest-fifty: the comments the door has and Linear does not
    # are the oldest ones pushed out of Linear's window by the new ones.
    return newer and len(missing) <= len(extra)


def report_diffs(read: str, diffs: list[Diff], compared: int) -> int:
    """Print the `read-door-diff:` lines; return the unexplained count."""
    for diff in diffs:
        print(f"read-door-diff: {diff.klass} {read} {diff.identifier} {diff.field}: "
              f"door={_short(diff.door)} linear={_short(diff.linear)}")
    unexplained = sum(1 for d in diffs if not d.explained)
    print(f"read-door-diff: {read} compared {compared} card(s): "
          f"{len(diffs) - unexplained} explained ({DOOR_OLDER}), "
          f"{unexplained} unexplained")
    return unexplained


# ── CLI: the reusable's pipeline_ref refusal (item 38) ──────────────────────


def check_ref(pipeline_ref: str) -> int:
    """Exit 1 when the OIDC token's called ref is not `pipeline_ref`.

    Only when the door could be used: in mode `off`, or with no token to read,
    there is no identity to protect and the check says so and passes — a
    fleet-wide red on a ref-normalization slip is the one outcome worse than
    no check.
    """
    if mode() == "off":
        print(f"read-door: pipeline_ref check skipped — {MODE_ENV} is off")
        return 0
    try:
        token = _mint()
    except ReadUnknown as e:
        print(f"read-door: pipeline_ref check skipped — {e}; the door is not used "
              "without a token")
        return 0
    problem = pipeline_ref_problem(token_claims(token), pipeline_ref)
    if problem:
        print(f"::error::read-door: refusing to run — {problem}. Pass the ref the "
              "stub pins in `uses:` as `pipeline_ref` (DRE-2689).")
        return 1
    print(f"read-door: pipeline_ref {normalize_ref(pipeline_ref)!r} matches the called ref")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "check-ref":
        return check_ref(argv[2])
    print("usage: bureau_read.py check-ref <pipeline_ref>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
