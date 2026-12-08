#!/usr/bin/env python3
"""Once a day, each proof open more than seven days says what it waits on (DRE-8626).

`scripts/proof_overdue.py` (DRE-8625) reads what an overdue `PROOF:` card
waits on, in one word from a fixed list, and nothing called it. This is the
pass that does. It SAYS; it takes no action — the action step
(`scripts/proof_overdue_act.py`) reads the comment this writes. It never
moves a lane, writes a label, posts a hold or touches a pull request.

## When it runs

The reconcile workflow's `Proof overdue` step, on every full pass, under the
proof dispatcher's gates — only where the repo carries a proof-run stub — and
its switch: with `PROOF_DISPATCH_LIVE` anything but exactly `true` the pass is
dry, prints a `would:` line for every write and writes nothing.

## The comment — at most once per PT day per card

For each of the repo's open `PROOF:` cards it calls `proof_overdue.reading`,
and on each overdue one it posts one comment whose first line is

    ⏳ proof-overdue: <YYYY-MM-DD> · class=<cls> · action=<action> · waits-on=<waits_on> · age=<age_days>d

followed by plain English for whoever opens the card. `<YYYY-MM-DD>` is the
day in Pacific time, daylight saving included. The once-a-day key is a
comment on the card that `linear_ops.comment_records` marks
`authored_by_pipeline` and whose first line opens `MARK` followed by today's
PT day: with one, the card is told already and nothing is posted. The same
line from anyone else counts for nothing. Today's mark is looked for first in
the thread the card was read with; without it, the thread is read again — off
the read door at a one-minute max-age in `BUREAU_READ=on`, else from Linear —
before anything is posted (DRE-8909).

It never comments on a card in `Green Light`, the CEO's queue: such a card is
counted in the note and named there as in Green Light, and nothing is posted
on it.

## The note — printed on every pass, raised once per PT day per repo, at most one open

    proof-overdue: note · <slug> · <N> proof record(s) older than 7 days · oldest <DRE-n> (<age> days, class=<cls>)

or `· oldest none` when N is 0, then ` · in Green Light: <DRE-n>, …` when an
overdue card is there, then ` · not read (rate limit): <DRE-n>, …` when a
card's read was skipped for the rate limit (below), then
` · not read (server or network fault): <DRE-n>, …` when it was set aside
for a passing server or network fault (below), then
` · not read (out of time): <DRE-n>, …`
for the cards a pass with a deadline did not reach (below) — N counts only
the cards read. The oldest
is the card with the largest `age_days`, a tie going to the lower card number. The note is printed on every pass, live
or dry. When N is more than 0 a live pass raises it as one WARN console alert
keyed `proof_overdue:<slug>:<YYYY-MM-DD>` — the day is in the key, the console
holds one alert per key, and a raise of a key already open is the door's
`repeat`, which delivers nothing, so the alert is delivered once per PT day.

A repo then has at most one overdue-proof alert open, the newest (DRE-9581).
Every pass reads the console's open alerts once, through
`bureau_read.open_alerts`, and keeps those whose kind is
`pipeline_notice:proof_overdue:<slug>:<YYYY-MM-DD>` — the whole slug between
the two colons, so `portico` never takes a `portico-sandbox` key and another
repo's alert is never touched. Then:

* a pass that raised today's alert resolves every other open one of the
  repo, whatever its day, a card skipped or not: today's alert already says
  what is overdue and names the cards not read;
* a pass with N at 0 that read every card raises nothing and resolves every
  open one, today's included;
* a pass with N at 0 that did not read every card — one skipped for the
  rate limit or a passing fault, or one whose read failed for any other
  reason — or whose raise
  of today's alert did not land, leaves the newest open one, printing
  `<key> left open — <why>`, and resolves the older ones: the card it was
  raised for may still be overdue, and an unread card is not an absent one
  (`standards/console-honesty.md`);
* when the open alerts cannot be read it falls back to the rule before
  DRE-9581: it prints one line saying the older alerts were not checked, and
  resolves the key of the day before when every card was read. An unread
  answer resolves nothing else.

Each resolve goes through `pipeline_notice.resolve_notice` with no recovery
text, so closing an old copy delivers nothing, and a key no longer open is
the door's `not-open`. A dry pass reads the open alerts too, prints one
`would: resolve <key>` line per alert it would close and sends nothing. A
pass cut at its time limit before the note reaches neither the raise nor a
resolve.

## A pass inside its time (DRE-9587)

The step hands the sweep its own deadline, the `UNTIL` it gives
`proof_step_limit.py`, as `--until <epoch seconds>`. In agent-bureau the
pass read the cards in the board's order, the step's 120 s limit killed it
on the same card on 12 of 12 full passes, and a killed pass wrote nothing:
no comment past that card, no note, no alert. Everything here holds only
with `--until`.

* The read deadline is `until − RESERVE` (`RESERVE`, 45 s; its comment says
  what it covers). No read is started at or after it, and a read still
  running at it is stopped there by a timer in this process
  (`signal.setitimer`, whose handler raises `OutOfTime`; `subprocess.run`
  kills its `gh` child as the exception passes). Every read is read-only,
  so a stopped one leaves nothing half-written, and the card it was on
  counts as not reached. So the writes always start with at least `RESERVE`
  left, however slow one card is.
* Before it reads any card, the pass reads each card's thread once, under
  the same read deadline, and `_Lanes` holds it and serves it to the card's
  own read (`gather` reads `linear.thread`), so it costs no second read: in
  `BUREAU_READ=on` it is the one `proof-overdue-cards` door read, now made
  at the start, and a card in `proof_overdue.PROOF_LINEAR_LANES` one Linear
  read; with the door off, the Linear read `gather` makes, made earlier.
  `told_today` over it says whether the card was told today. `_tell` still
  reads the thread again before it posts. A thread read stopped at the read
  deadline ends the reading: no card is read and every card is named.
* The order: the cards in card-number order, positions `0 … n−1`. The
  pass's slot is the `ROTATION_MINUTES` (15, Reconcile's cadence) slot of
  the Pacific day its `now` falls in, `0 … 95`. It reads the cards not told
  today first, then the cards told today, each group starting at position
  `slot mod n` and going round. A card not told today is the very first
  card read by any pass whose slot is congruent to its position modulo n,
  so the cards a pass reads but never tells — not yet overdue, or in
  `Green Light` — no longer hold the first places on every pass; with a pass
  in each of n consecutive slots, every overdue card not in `Green Light` is
  told that day, once, on the unchanged once-a-day key.
* A card not reached is named in the note under `not read (out of time)`
  and counts for the alert as a rate-limit skip does: N covers only the
  cards read, and a pass that read nothing overdue resolves nothing on the
  unread cards' account. After the note, a pass that stopped reading for
  time prints

      proof-overdue: ended at its time limit · <k> of <n> cards read · <s> s left

  `<k>` the cards read, `<s>` the whole seconds left once its writes were
  done — the number to size `RESERVE` from.

With no `--until` the sweep reads in the board's order, starts no timer and
reads no thread ahead, as before.

`proof_step_limit.py` still cuts a sweep that overruns. A sweep that ended
by itself is not a cut: it leaves no `proof-step-limit: cut` line, and the
`Proof overdue alarm` step reads such a pass as ended by itself. As for
what still counts as cut: the act runs in what the sweep left and has no
deadline of its own, so a pass whose act is cut at the step's limit is a
cut pass — in its own log (the act's cut line) and in the look-back (its
step ran the whole 120 s). The `proof-overdue-cut:<slug>` alert resolves
after three passes in a row in which the sweep and the act both end by
themselves.

## The reads, and the closing line (DRE-9506)

Every GitHub read the pass makes goes out through `proof_overdue.read_gh`:
one `gh` process per read, as `GH_READ_TOKEN` when that is set and not
empty, else as the step's own `GH_TOKEN`, and never waited on or tried
again. The pass then prints one last line saying what it spent:

    proof-overdue: github-reads <n> on GH_READ_TOKEN

or `on GH_TOKEN (GH_READ_TOKEN unset)`. `<n>` is the number of `gh`
processes the pass's reader started — one per read, whether GitHub answered
it, refused it for its rate limit or failed it otherwise, a 404 included —
and `0` when the open PROOF cards could not be read. A pass cut at its
time limit prints nothing more. The line names the token the reads went
out on, not the bot behind it: `GH_READ_TOKEN` is the main bot's own App
when the dispatch pool picked slot 1, and this step cannot see the slot.
The same run's `dispatch-pool: … selected slot <n>` line names it.

## Failures

A card `proof_overdue.reading` cannot read, or whose thread cannot be read, is
named on its own line and gets nothing posted; a comment or an alert that
does not land is named too. Each turns the step red, at the end of the pass,
after every other card has been handled. A list of cards that cannot be read
writes nothing at all.

One read failure is not red (DRE-8696): a card whose read GitHub refused for
its rate limit — `gh_read_retry.is_rate_limit_refusal` on the error's whole
text — is named as skipped on its own line and read on the next pass, the way
the main sweep records a throttled read as degraded. No retry: an empty hourly
bucket does not refill in the minute a retry waits, and the next pass is the
retry. The note names it as not read, and on a day nothing read is overdue
the newest open alert stays open — as it does for a card whose read failed
for any other reason, which is named on its own line and turns the step red.
A card whose read the read door answered `linear-hold` — the console's
Linear key is rate-limited, and a fallback would spend the held bucket — is
skipped the same way (DRE-9556): named on its own line and in the note, read
on the next pass, and Linear is not asked.

Nor is a read lost to a passing server or network fault (DRE-9550). In
agent-bureau four Reconcile runs of 2026-12-03 to 2026-12-05 went red, and
each cost a medic re-run of every step, on one such fault that the next pass,
15 minutes later, did not meet. After the rate-limit check, which still wins,
the error's whole text is matched against a GitHub server error in gh's own
form — `HTTP` and one space before `500`, `502`, `503` or `504`, a whole word
(`SERVER_ERROR`), so `HTTP 500: …` counts — or, case-insensitively, a
connection fault: `connection refused`, `connection reset`, `i/o timeout`,
`TLS handshake timeout` or `handshake operation timed out`
(`CONNECTION_FAULTS`). Such a card is set aside, not failed: it is named on
its own line,
`proof-overdue: <card> · skipped — <the fault>; it is read on the next pass`,
the note names it under `not read (server or network fault)`, never the
rate limit's label, and it counts as unread for the alert as a rate-limited
card does. A bare status number does not count — `GitHub answered 502`,
with no `HTTP` in front of it, stays red — and neither does a `403`, a `404`
or anything else.

Nor is today's alert raise lost to a passing fault (DRE-9550): a `lost` raise
whose reason (`pipeline_notice.last_lost`) is `timeout` or `unreachable`, or
`no-token` with a detail that opens `minting failed:` — the mint itself
failed, as in both lost raises of 2026-12-04. It prints
`the alert <key> was not raised — <reason>; the next pass raises it again`,
and the newest open alert is left open as for any raise that did not land.
Every other lost raise stays red: `no-url`, `bad-url`, `http-<status>`,
`malformed`, `bad-host` (the door's host does not resolve), `bad-tls` (its
certificate does not verify), and a `no-token` saying the job lacks
`id-token: write`, that the OIDC endpoint answered a status, answered no JSON,
does not resolve or fails certificate verification — configuration faults the
next pass would only repeat. `pipeline_notice` sorts those out of
`unreachable` and `minting failed:` where the exception is known, so a
renamed host or an expired certificate is red, never a green step that
raises nothing.

A repo that is not a key of `config/repo-map.json` is not red either
(DRE-8709): a new repo runs Reconcile before its routing pull request merges,
so the pass prints one line saying it is not on the routing rail and reads
nothing, as the main sweep's off-rail phases do (DRE-3632).

CLI (the step's own call; reads `REPO` and `PROOF_DISPATCH_LIVE`):

    python3 scripts/proof_overdue_sweep.py --repo <slug> [--until <epoch seconds>]
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import sys
import threading
import time
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bureau_read  # noqa: E402 — the console's open alerts (DRE-9581)
import gh_read_retry  # noqa: E402 — the one classifier of a rate-limit refusal
import linear_ops  # noqa: E402 — the comment, and who wrote each one
import pipeline_notice  # noqa: E402 — the console alert
import proof_overdue  # noqa: E402 — the one reader of what an overdue proof waits on

#: Opens every line this module prints. `config/proof-reach.json` reads it
#: here as a literal; it is `proof_overdue.TAG`, held equal below.
TAG = "proof-overdue:"
if TAG != proof_overdue.TAG:
    raise ImportError(f"TAG {TAG!r} is not proof_overdue.TAG {proof_overdue.TAG!r}")
#: Opens the comment's first line; then the PT day, the once-a-day key.
MARK = f"⏳ {TAG}"
#: The switch this pass is live under, the proof dispatcher's own.
LIVE_VARIABLE = "PROOF_DISPATCH_LIVE"
#: The CEO's queue: a card here is counted and named, never commented on.
GREEN_LIGHT = "Green Light"
PT = ZoneInfo("America/Los_Angeles")
#: Opens the console kind of every overdue-proof alert: `pipeline_notice`
#: files a key `k` as the kind `pipeline_notice:k`.
KIND_PREFIX = "pipeline_notice:proof_overdue:"
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
#: The seconds of the step's deadline (`--until`) the reading never spends
#: (DRE-9587): the read deadline is `until - RESERVE`. They cover the
#: comments and their once-a-day re-reads, the note, and the alert's raise
#: and resolve (about 20 s); a share for the action step, which runs in what
#: the sweep leaves (about 20 s); and about 5 s so that a pass whose sweep
#: and act both end by themselves ends the step before its 120 s budget,
#: which the `Proof overdue alarm` look-back reads as cut. The
#: `ended at its time limit` line's `<s> s left` is what to size it from.
RESERVE = 45
#: Reconcile's cadence, and so the width of the slot that turns the order the
#: cards are read in (DRE-9587): a Pacific day holds 96 of them.
ROTATION_MINUTES = 15
#: A GitHub server error in gh's own form (DRE-9550): `HTTP`, one space, a
#: status the next pass may well not meet, as a whole word — how `gh` writes
#: a status on stderr (`HTTP 500: …`). A bare number is not one.
SERVER_ERROR = re.compile(r"\bHTTP 50[0234]\b")
#: A connection-level fault (DRE-9550), matched case-insensitively as a
#: substring of the error's whole text.
CONNECTION_FAULTS = ("connection refused", "connection reset", "i/o timeout",
                     "TLS handshake timeout", "handshake operation timed out")
#: The reasons of a lost alert raise the next pass raises again (DRE-9550),
#: and the detail that makes a `no-token` one: the mint itself failed.
PASSING_LOST = ("timeout", "unreachable")
MINT_FAILED = "minting failed:"

#: What each class waits on, and what the pipeline does next, in plain words.
WAITS = {
    "release": ("It waits on {w}: something it needs has not shipped yet.",
                "Next, the pipeline runs the proof again once that ships."),
    "date": ("It waits on a time: it cannot be observed before {w} (UTC).",
             "Next, the pipeline runs the proof again after that time."),
    "press": ("It waits on a press on the sandbox: {w}.",
              "Next, the pipeline makes that press on the sandbox and reads what it shows."),
    "deploy": ("It waits on a deploy: {w}.",
               "Next, the pipeline runs the proof again once that deploy is out."),
    "unrepeatable": ("It waits on something that will not happen again by itself: {w}.",
                     "Next, the pipeline splits that check out of the proof, so the rest "
                     "of it can finish."),
}


class OutOfTime(BaseException):
    """The read deadline fell (DRE-9587). Raised by the sweep's own timer in
    the middle of a read, so it is a `BaseException`: no reader's broad
    `except Exception` takes it for a failed read, and `subprocess.run` kills
    its `gh` child as it passes through. Every read is read-only, so a read
    stopped by it leaves nothing half-written."""


class _ReadTimer:
    """Raises `OutOfTime` in this process when `seconds` have passed, until
    the block is left. Armed only where a timer can be: a positive `seconds`,
    `signal.setitimer`, and the main thread, where Python runs handlers."""

    def __init__(self, seconds: float):
        self.seconds, self.armed, self.previous = seconds, False, None

    @staticmethod
    def _stop(signum, frame):
        raise OutOfTime()

    def __enter__(self):
        self.armed = (self.seconds > 0 and hasattr(signal, "setitimer")
                      and threading.current_thread() is threading.main_thread())
        if self.armed:
            self.previous = signal.signal(signal.SIGALRM, self._stop)
            signal.setitimer(signal.ITIMER_REAL, self.seconds)
        return self

    def __exit__(self, *exc):
        if self.armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self.previous)
        return False


def is_live(env=None) -> bool:
    return (os.environ if env is None else env).get(LIVE_VARIABLE) == "true"


def pt_day(now: datetime) -> str:
    """The Pacific calendar day of `now`, as `YYYY-MM-DD`."""
    return now.astimezone(PT).date().isoformat()


def previous_day(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def note_key(slug: str, day: str) -> str:
    return f"proof_overdue:{slug}:{day}"


def _flat(text) -> str:
    return " ".join(str(text or "").split())


def first_line(d: proof_overdue.Diagnosis, day: str) -> str:
    return (f"{MARK} {day} · class={d.cls} · action={d.action} · "
            f"waits-on={_flat(d.waits_on)} · age={d.age_days:.1f}d")


def comment(d: proof_overdue.Diagnosis, day: str) -> str:
    """The whole comment: the contract's first line, then plain English."""
    waits, then = WAITS[d.cls]
    said = [f"This proof has been open {d.age_days:.1f} days, more than the "
            f"{proof_overdue.AGE_DAYS} after which a proof is overdue.",
            waits.format(w=_flat(d.waits_on)).replace("`", ""), then,
            "No person needs to act on this card."]
    if d.by_elimination:
        said.append("This was read by elimination: nothing on the card names a release, "
                    "a time, a sandbox press or a deploy, so it is read as something "
                    "that will not happen again by itself.")
    evidence = _flat(d.evidence)
    quoted = (f"What it was read from:\n\n> {evidence}" if evidence
              else "Nothing on the card names what it waits on.")
    return f"{first_line(d, day)}\n\n{' '.join(said)}\n\n{quoted}"


def told_today(records, day: str) -> bool:
    """Whether the pipeline already said it on the card today (PT)."""
    opening = f"{MARK} {day} "
    return any(r.get("authored_by_pipeline")
               and ((r.get("body") or "").strip().split("\n", 1)[0] + " ").startswith(opening)
               for r in records or ())


def _number(card: str) -> int:
    try:
        return int(card.rsplit("-", 1)[-1])
    except ValueError:
        return sys.maxsize


def slot(now: datetime) -> int:
    """The `ROTATION_MINUTES` slot of the Pacific day `now` falls in, by the
    wall clock: 0 to 95."""
    local = now.astimezone(PT)
    return (local.hour * 60 + local.minute) // ROTATION_MINUTES


def read_order(cards, told, turn: int) -> list:
    """The cards in the order a pass with a deadline reads them (DRE-9587):
    in card-number order, positions 0 to n-1, turned to start at position
    `turn mod n` and going round; the cards not in `told` first, then those
    in it, each group in that turned order."""
    ordered = sorted(dict.fromkeys(cards), key=lambda c: (_number(c), c))
    if not ordered:
        return []
    start = turn % len(ordered)
    turned = ordered[start:] + ordered[:start]
    return [c for c in turned if c not in told] + [c for c in turned if c in told]


def oldest(diagnoses):
    """The card with the largest `age_days`, a tie going to the lower number."""
    return max(diagnoses, key=lambda d: (d.age_days, -_number(d.card)), default=None)


def note_line(slug: str, overdue: list, green: list, skipped=(), out_of_time=(),
              transient=()) -> str:
    head = (f"{TAG} note · {slug} · {len(overdue)} proof record(s) older than "
            f"{proof_overdue.AGE_DAYS} days · ")
    top = oldest(overdue)
    head += (f"oldest {top.card} ({top.age_days:.1f} days, class={top.cls})" if top
             else "oldest none")
    if green:
        head += f" · in {GREEN_LIGHT}: {', '.join(green)}"
    if skipped:
        head += f" · not read (rate limit): {', '.join(skipped)}"
    if transient:
        head += f" · not read (server or network fault): {', '.join(transient)}"
    if out_of_time:
        head += f" · not read (out of time): {', '.join(out_of_time)}"
    return head


def _why(error) -> str:
    return _flat(error)[:300] or type(error).__name__


def passing_fault(text: str) -> str | None:
    """The passing server error or connection fault `text` names, or None
    (DRE-9550): the next pass reads the card again, so it is not red."""
    server = SERVER_ERROR.search(text)
    if server:
        return server.group(0)
    lowered = text.lower()
    return next((f for f in CONNECTION_FAULTS if f.lower() in lowered), None)


def passing_loss(lost) -> bool:
    """Whether a lost raise, `pipeline_notice.last_lost()`'s `(reason,
    detail)`, met a passing fault the next pass raises again (DRE-9550): a
    door that timed out or could not be reached, or a token whose minting
    failed. Anything else — no URL, a bad one, a refusing door, a malformed
    answer, a host that does not resolve, a certificate that does not verify,
    a job without `id-token: write`, an OIDC endpoint that answered a status
    or no JSON — is a configuration fault the next pass would only repeat."""
    if not lost:
        return False
    reason, detail = lost
    return reason in PASSING_LOST or (
        reason == "no-token" and str(detail or "").startswith(MINT_FAILED))


def spent_line(count: int, env=None) -> str:
    """The pass's closing line: its GitHub reads, and the token they went out on."""
    return f"{TAG} github-reads {count} on {proof_overdue.reads_on(env)}"


class _Lanes:
    """`proof_overdue.DoorReads`, keeping the lane of each card off the one
    card read `reading` makes, so the lane costs no read of its own. Any
    other read the reader offers (`_lane_entry`, `held`, …) is its own.

    A thread read ahead of the cards (`read_thread`, DRE-9587) is held for
    the pass and served to the card's own read, so it costs no second read;
    a read that failed is held as its error and raised there again."""

    def __init__(self, inner):
        self.inner, self.lanes, self.threads = inner, {}, {}

    def __getattr__(self, name):
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)

    def proofs(self, slug):
        return self.inner.proofs(slug)

    def card(self, identifier):
        issue = self.inner.card(identifier)
        self.lanes[identifier] = ((issue or {}).get("state") or {}).get("name")
        return issue

    def read_thread(self, identifier):
        """Read the card's thread once, ahead of its card read, and hold it."""
        try:
            got = self.inner.thread(identifier)
        except Exception as error:  # noqa: BLE001 — held, and raised at the card's read
            self.threads[identifier] = error
            raise
        self.threads[identifier] = got
        return got

    def thread(self, identifier):
        if identifier not in self.threads:
            return self.inner.thread(identifier)
        held = self.threads[identifier]
        if isinstance(held, Exception):
            raise held
        return held

    def states(self, identifiers):
        return self.inner.states(identifiers)


def records(nodes, viewer) -> list:
    """A thread's comments as `linear_ops.comment_records` returns them."""
    return [{"body": n.get("body") or "",
             "authored_by_pipeline": bool(viewer) and (n.get("user") or {}).get("id") == viewer,
             "created_at": n.get("createdAt") or None} for n in nodes or ()]


def _offered(reads, name: str, card: str):
    """`reads.<name>(card)` when the reader offers it, else None."""
    read = getattr(reads, name, None) if reads is not None else None
    return read(card) if read else None


def _tell(d, day: str, live: bool, reads=None) -> str | None:
    """Post the day's comment on one overdue card; the failure, or None.

    Today's mark is looked for first in the thread `reads` already holds
    (`proof_overdue.DoorReads.held`, DRE-8909). Only without it is the thread
    read again — off the door at a minute's max-age (`told_thread`), else
    `linear_ops.comment_records` — so nothing is posted on an older one."""
    held = _offered(reads, "held", d.card)
    if held is not None and told_today(records(*held), day):
        print(f"{TAG} {d.card} · told on {day} already")
        return None
    try:
        fresh = _offered(reads, "told_thread", d.card)
        said = records(*fresh) if fresh is not None else linear_ops.comment_records(d.card)
    except Exception as error:  # noqa: BLE001 — unread posts nothing, and is red
        print(f"{TAG} {d.card} · its comments could not be read — {_why(error)} — "
              "nothing posted")
        return f"{d.card}'s comments could not be read"
    if told_today(said, day):
        print(f"{TAG} {d.card} · told on {day} already")
        return None
    line = first_line(d, day)
    if not live:
        print(f"would: comment {d.card} — {line}")
        return None
    try:
        capped = linear_ops.cmd_comment(d.card, comment(d, day))
    except Exception as error:  # noqa: BLE001 — recorded like every failed write
        capped = _why(error)
    if capped:
        print(f"{TAG} {d.card} · the comment did not land — {capped}")
        return f"the comment on {d.card} did not land"
    print(f"{TAG} {d.card} · told — {line}")
    return None


def _open_keys(answer: dict, slug: str) -> list[str]:
    """This repo's open overdue-proof keys in `bureau_read.open_alerts()`'s
    answer, the oldest day first. The whole slug between the two colons must
    match, so `portico` never takes a `portico-sandbox` key."""
    days = set()
    for row in answer.get("alerts") or []:
        kind = row.get("kind") if isinstance(row, dict) else None
        if not isinstance(kind, str) or not kind.startswith(KIND_PREFIX):
            continue
        owner, _, day = kind[len(KIND_PREFIX):].rpartition(":")
        if owner == slug and _DAY.fullmatch(day):
            days.add(day)
    return [note_key(slug, d) for d in sorted(days)]


def _resolve(keys, live: bool) -> None:
    """Resolve each key with no recovery text, so closing one delivers
    nothing; a dry pass names each instead."""
    for k in keys:
        if live:
            pipeline_notice.resolve_notice(k)
        else:
            print(f"would: resolve {k}")


def _alert(slug: str, day: str, note: str, count: int, live: bool,
           unread=()) -> str | None:
    """Raise the day's alert when anything is overdue, then leave at most
    one of the repo's overdue-proof alerts open; the failure, or None.
    `unread` is every card this pass did not read, whatever refused it."""
    key = note_key(slug, day)
    failure, raised = None, bool(count)
    if count and not live:
        print(f"would: raise {key} — {note}")
    elif count:
        outcome = pipeline_notice.raise_notice(
            key, severity="WARN",
            title=f"{count} proof record(s) in {slug} open more than "
                  f"{proof_overdue.AGE_DAYS} days",
            body=note)
        if outcome == "lost":
            lost = pipeline_notice.last_lost()
            if passing_loss(lost):
                # DRE-9550: the next pass, 15 minutes on, raises it again.
                print(f"{TAG} the alert {key} was not raised — {lost[0]}; "
                      "the next pass raises it again")
            else:
                print(f"{TAG} the alert {key} was not raised — the pipeline-notice line "
                      "says why")
                failure = f"the alert {key} was not raised"
            raised = False
    try:
        found = _open_keys(bureau_read.open_alerts(), slug)
    except Exception as error:  # noqa: BLE001 — unread resolves nothing but the old rule's
        previous = note_key(slug, previous_day(day))
        print(f"{TAG} the console's open alerts could not be read — {_why(error)} — "
              f"alerts of {slug} older than {previous} not checked")
        if unread:
            print(f"{TAG} {previous} left open — {len(unread)} card(s) not read")
        else:
            _resolve([previous], live)
        return failure
    if raised:
        # Today's alert says what is overdue and names any card not read.
        _resolve([k for k in found if k != key], live)
    elif not unread and not count:
        _resolve(found, live)
    else:
        # Nothing said today: the newest open one may still be true.
        why = (f"{len(unread)} card(s) not read" if not count
               else "today's alert was not raised")
        if found:
            print(f"{TAG} {found[-1]} left open — {why}")
        _resolve(found[:-1], live)
    return failure


def _told(lanes: _Lanes, cards, day: str, clock, deadline: float) -> set:
    """Read each card's thread once, before any card is read, and hold it in
    `lanes`; the cards whose held thread carries today's mark. No read is
    started at the read deadline: the rest are not read at all, and a read
    the timer stops raises `OutOfTime` (DRE-9587). A thread that cannot be
    read counts as not told; its card's read meets the same error."""
    told = set()
    for card in sorted(dict.fromkeys(cards), key=lambda c: (_number(c), c)):
        if clock() >= deadline:
            raise OutOfTime()
        try:
            held = lanes.read_thread(card)
        except Exception:  # noqa: BLE001 — the card's own read names it
            continue
        if told_today(records(*held), day):
            told.add(card)
    return told


def _read(card: str, now: datetime, reads, lanes: _Lanes):
    """One card's read as `(outcome, value)`: `("read", diagnosis or None)`,
    `("skipped", None)` for the rate limit — GitHub's, or the console's Linear
    key held (`linear-hold`, DRE-9556) — `("transient", None)` for a passing
    server or network fault (DRE-9550), or `("failed", why)`."""
    # Named before it is read, so a sweep cut in the middle of this
    # card's read says which card it was (DRE-9470).
    print(f"{TAG} {card} · reading", flush=True)
    try:
        return "read", proof_overdue.reading(card, now=now, gh=reads, linear=lanes)
    except Exception as error:  # noqa: BLE001 — named on its own line
        if isinstance(error, bureau_read.ReadUnknown) and error.skip:
            # The console's Linear key is held (DRE-9556): falling back would
            # spend the held bucket, so the card is skipped as a refused
            # GitHub read is, and read on the next pass.
            bureau_read.note_skip(f"the proof-overdue read of {card}", error.reason)
            print(f"{TAG} {card} · skipped — the console's Linear key is held "
                  f"({error.reason}); it is read on the next pass")
            return "skipped", None
        # The whole text, not `_why`'s first 300 characters (DRE-8696).
        if gh_read_retry.is_rate_limit_refusal(str(error)):
            print(f"{TAG} {card} · skipped — GitHub refused the read for its rate "
                  "limit; it is read on the next pass")
            return "skipped", None
        fault = passing_fault(str(error))
        if fault:
            print(f"{TAG} {card} · skipped — {fault}; it is read on the next pass")
            return "transient", None
        print(f"{TAG} {card} · could not be read — {_why(error)}")
        return "failed", f"{card} could not be read"


def sweep(slug: str, *, now: datetime | None = None, live: bool | None = None,
          linear=None, gh=None, until: float | None = None, clock=None) -> int:
    """One pass over the repo's open PROOF cards. 0, or 1 when anything
    could not be read or did not land.

    `until` is the step's deadline in epoch seconds, `clock` the time in the
    same (`time.time`). With it the pass stops reading at `until - RESERVE`
    and reads the cards not told today first (DRE-9587); with no `until` it
    reads in the board's order with no timer, exactly as before."""
    now = now or datetime.now(timezone.utc)
    live = is_live() if live is None else live
    clock = clock or time.time
    day = pt_day(now)
    print(f"{TAG} {LIVE_VARIABLE} is {'true — live' if live else 'not true — dry run'}; "
          f"PT day {day}")
    lanes = _Lanes(linear or proof_overdue.DoorReads())
    reads = proof_overdue.Counted(gh)
    try:
        cards = lanes.proofs(slug)
    except Exception as error:  # noqa: BLE001 — nothing known, nothing written
        print(f"{TAG} the open PROOF cards of {slug} could not be read — {_why(error)}")
        print(spent_line(reads.count))
        return 1
    deadline = None if until is None else until - RESERVE
    order, results = list(cards), {}
    try:
        with (nullcontext() if deadline is None else _ReadTimer(deadline - clock())):
            if deadline is not None:
                order = read_order(cards, _told(lanes, cards, day, clock, deadline), slot(now))
            for card in order:
                if deadline is not None and clock() >= deadline:
                    break
                # One store, so a card stopped by the timer is either read
                # or not reached, never half of each.
                results[card] = _read(card, now, reads, lanes)
    except OutOfTime:
        pass
    # `skipped` is named in the note as the rate limit's; `transient` as a
    # passing server or network fault's (DRE-9550); `out_of_time` as the
    # cards the read deadline left unread; `unread` is every card not read,
    # for any reason, which the alert rule keys on.
    failures, overdue, skipped, transient, unread = [], [], [], [], []
    for card in order:
        if card not in results:
            continue
        outcome, value = results[card]
        if outcome == "read":
            if value is not None:
                overdue.append(value)
            continue
        unread.append(card)
        if outcome == "skipped":
            skipped.append(card)
        elif outcome == "transient":
            transient.append(card)
        else:
            failures.append(value)
    out_of_time = sorted((c for c in dict.fromkeys(cards) if c not in results),
                         key=lambda c: (_number(c), c))
    unread += out_of_time
    overdue.sort(key=lambda d: _number(d.card))
    green = []
    for d in overdue:
        if lanes.lanes.get(d.card) == GREEN_LIGHT:
            print(f"{TAG} {d.card} · in {GREEN_LIGHT} — counted in the note, nothing posted")
            green.append(d.card)
            continue
        failure = _tell(d, day, live, lanes)
        if failure:
            failures.append(failure)
    note = note_line(slug, overdue, green, skipped, out_of_time, transient)
    print(note)
    failure = _alert(slug, day, note, len(overdue), live, unread)
    if failure:
        failures.append(failure)
    if out_of_time:
        read = sum(1 for outcome, _ in results.values() if outcome == "read")
        print(f"{TAG} ended at its time limit · {read} of {len(dict.fromkeys(cards))} cards "
              f"read · {max(0, int(until - clock()))} s left")
    for failure in failures:
        print(f"ERROR: {TAG} {failure}", file=sys.stderr)
    print(spent_line(reads.count))
    return 1 if failures else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="a slug of config/repo-map.json")
    parser.add_argument("--until", type=int, default=None,
                        help="the step's deadline, epoch seconds: reading stops RESERVE "
                             "seconds before it (DRE-9587)")
    args = parser.parse_args(argv)
    # A new repo runs Reconcile before its routing pull request merges, the
    # main sweep's off-rail case (DRE-3632): skip it, never red (DRE-8709).
    if args.repo not in proof_overdue._repo_map():
        print(f"{TAG} {args.repo!r} is not on the routing rail (config/repo-map.json), "
              "so there is nothing to read yet — skipped")
        return 0
    try:
        # `proof_overdue` reaches `reconcile`, which reads `REPO` on import.
        os.environ.setdefault("REPO", proof_overdue._full(args.repo))
    except LookupError as error:
        print(f"{TAG} {error}")
        return 1
    return sweep(args.repo, until=args.until)


if __name__ == "__main__":
    sys.exit(main())
