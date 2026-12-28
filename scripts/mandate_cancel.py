#!/usr/bin/env python3
"""The groomer cancels inside a live mandate, restorable for 30 days
(DRE-10084, epic DRE-9959).

Decision 3 of agent-bureau's `adr-delegated-decisions-and-intake.md` amends
the Intake rule DRE-2683 decided (its decision D5) for cards inside a mandate
only: a Cancel row of the groomer's newest `Intake` proposal, whose card sits
under a live mandate the CEO signed, is canceled with no batch approval. Each
cancellation can be restored for `restore_days` (30). Past `weekly_cap` (10)
in a week for one initiative, a cancellation needs the groom verify agent's
agreement on that very row. `config/delegated-acts.json` holds the numbers.

`.github/workflows/delegated-acts.yml`'s `Mandate cancel` step runs it once an
hour. It ships in shadow: unless `MANDATE_CANCEL_LIVE` is exactly `true` it
prints what it would do and writes nothing — except a restore, which undoes
only a cancellation this act made and so writes whatever the switch says.

    python3 scripts/mandate_cancel.py sweep
    python3 scripts/mandate_cancel.py replay [--post]
    python3 scripts/mandate_cancel.py restore DRE-N

## Where a pass reads

The proposal card is the one the repository variable `GROOM_PROPOSAL_CARD`
names, read from the step's env at call time; with it empty a pass prints the
no-card line and reads, posts, cancels and restores nothing. Every standing
card `groom_memory.standing_cards(<that card>)` names is read once per pass,
whole, through `groomer.decision_records`, and shared: the 7-day tally count,
the restore list and the replay read all of them, so a rotation of the
standing card never resets a count or loses a record.

The pass acts on the newest proposal the pipeline posted whose lane, as
`groomer.proposal_record` reads it, is `Intake`. A proposal for another lane
is never read. Its Cancel rows are the posted ones, so each carries only
`identifier`, `position`, `repo` and `reason`: the proposal-time guards
(the open-children guard and the proof guard) are NOT asked again — over a
posted row the first always passes and the second always refuses, and the
groomer asked both of every row when it built the list. The one fact either
could see change since, a child, is read again below.

## When a row is canceled

Read off the proposal card's one read, as the drain reads them: the CEO's
decline of the whole proposal (`delegated_acts.declined`), the Intake hold
(`intake_controls.hold`), his per-card decisions about this proposal
(`groomer.per_card_markers`, the newest per card: `excluded` or `held`, and
`added`, which the drain reads as his word the card is wanted; one typed
without the console's receipt keeps the row too) and his repo
switches (`groomer.held_repos`). A card a tally of this proposal already names
is never canceled again from it. Then each remaining card is read once,
`linear_ops.get_issue(<id>, fresh=True)`: it must still be in `Intake`, have
no child, and be neither `hand-built` nor a sandbox card. Then
`delegated_acts.mandates_for` must read a live mandate, repo included. Then
its thread, through `spoken_thread.read`: a card in Intake carrying this
act's own `🗑 mandate-cancel:` receipt is never canceled again, from any
proposal — the CEO restored it, and a restored card stays restored, or the
move after the receipt never landed, and a second receipt would report a
second cancellation that never happened. Then the week: an initiative's count
is the set of cards its `mandate-cancel-tally` records name over the 7 days
before the pass, on every standing card, with this pass's and the row's own
card added. Up to the cap a row is canceled; past it,
only when `agreed` holds for its line in `verify_lines(<the proposal's
body>)`. At most `per_pass` per pass.

Live, `cancel` posts the `🗑 mandate-cancel:` receipt FIRST — the reopen
reads a receipt with exactly one lane move after it — then moves the card to
`Canceled` (`CANCEL_TO`, never `Done`) — a write conditional on the card
still being in `Intake` — and reads the lane back; a pass that
canceled posts one `🗑 mandate-cancel-tally:` record on the proposal card.

## Restore

`restore(card, how)` is the one way back: the card must be in `Canceled` and
not archived (no unarchive write is ever made), its newest pipeline-authored
receipt inside `restore_days` and its `**From:**` lane `Intake`. The move is
`linear_ops.reopen_canceled`, which reads all of it again before it writes;
`cmd_state` refuses every canceled card (DRE-1877) and is never asked. On
True the `↩️ mandate-cancel-restored:` receipt is posted. `sweep` restores a
card a recent tally names when its thread holds the CEO's console-signed word
(`spoken_thread.CEO_VIA_CONSOLE`) after its receipt, or the proposal card
holds a decider's `added` marker naming it after its receipt; `restore DRE-N`
is the operator's dispatch, and exits 1 when it moved nothing.

## The receipts' acts

Composed with `pipeline_act.receipt` at each posting call:
`mandate-cancel` (tag `mandate-canceled`), `mandate-cancel-restored` (tag
`mandate-restored`), `mandate-cancel-tally` (tag `mandate-tallied`) and
`mandate-cancel-replay` (tag `mandate-cancel-replayed`).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import os
import re
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dead_run  # noqa: E402 — the one Pacific clock a person reads
import delegated_acts  # noqa: E402 — the epic's shared library (DRE-10079)
import epic_initiative  # noqa: E402 — a card's initiative, for a replay's draft
import groom_memory  # noqa: E402 — every standing proposal card
import groom_sandbox  # noqa: E402 — the sandbox card label
import groom_schedule_gate  # noqa: E402 — the proposal card's variable name
import groom_verify_agent  # noqa: E402 — the verdicts that cancel
import groomer  # noqa: E402 — the drain's readers
import intake_controls  # noqa: E402 — the Intake hold
import linear_ops  # noqa: E402 — the one Linear client
import mandate  # noqa: E402 — Mandate / NoMandate
import pipeline_act  # noqa: E402 — the one receipt writer
import routing_verdict  # noqa: E402 — the hand-built label
import spoken_thread  # noqa: E402 — who said each comment

#: The log tag every line of this act opens with (`config/proof-reach.json`).
TAG = "mandate-cancel:"

#: The switch, and the one value that turns it on.
SWITCH = "MANDATE_CANCEL_LIVE"
LIVE_VALUE = "true"
#: The repository variable naming the proposal card, read from env.
CARD_VARIABLE = groom_schedule_gate.CARD_VARIABLE

#: The only lane a proposal this act reads is for, and so the lane every card
#: it cancels leaves.
PROPOSAL_LANE = "Intake"
#: The lane a cancellation writes: `Canceled`, never `Done`, as the drain
#: writes an agreed Cancel row (`groomer.CANCEL_TO`).
CANCEL_TO = "Canceled"
#: The lane a restore writes — the receipt's `**From:**` lane, always Intake.
RESTORE_LANE = "Intake"

#: The verify verdict line's lead, and what a refused cancel adds to it
#: (`groomer._verdict_line`).
VERIFIED_LEAD = "Verified against main: **"
CANCEL_REFUSED = " — Cancel refused:"

NO_CARD = (f"no proposal card: {CARD_VARIABLE} names none; nothing read, "
           "nothing moved")

_PT = ZoneInfo("America/Los_Angeles")
_WEEK = timedelta(days=7)
_BLOCK = re.compile(r"###\s+(DRE-\d+)\s*")
_TALLY_LINE = re.compile(r"(.+?):\s+(DRE-\d+(?:,\s*DRE-\d+)*)")
_FROM_LINE = re.compile(r"^\*\*From:\*\*\s*(.+?)\s*$", re.M)
_CARD = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")
_FINGERPRINT = re.compile(r"· fingerprint ([0-9a-f]+)")


def destinations() -> tuple[str, str]:
    """The lanes this act writes (`scripts/ready_lane_writers.py`)."""
    return (CANCEL_TO, RESTORE_LANE)


# --------------------------------------------------------------------------- #
# small readers                                                                #
# --------------------------------------------------------------------------- #


def _say(line: str) -> None:
    print(f"{TAG} {line}", flush=True)


def _live() -> bool:
    return os.environ.get(SWITCH) == LIVE_VALUE


def _mode(live: bool) -> str:
    return "live" if live else "shadow"


def _at(iso) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(iso or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _first_line(body) -> str:
    return next((ln.strip() for ln in str(body or "").split("\n") if ln.strip()), "")


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _restore_by(now: datetime, days: int) -> str:
    """The restore-by date in PT: `days` after the pass."""
    return (now.astimezone(_PT) + timedelta(days=days)).date().isoformat()


@contextlib.contextmanager
def _quiet():
    """`linear_ops` writes say `commented on …` on stdout; every line this
    module prints opens with its tag, so theirs go to stderr."""
    with contextlib.redirect_stdout(sys.stderr):
        yield


# --------------------------------------------------------------------------- #
# the verify agent's verdicts, off the posted proposal                         #
# --------------------------------------------------------------------------- #


def verify_lines(body: str | None) -> dict[str, str]:
    """`{DRE-N: verdict line}` off the proposal's `## Why each card is in the
    batch` section (`groomer.BATCH_REASONS_HEADING`), up to the next `## `
    heading: for each `### DRE-N` block, the first line opening
    `Verified against main: **`, whole. A block with no such line is left
    out, and nothing outside the section is read."""
    out: dict[str, str] = {}
    inside, current = False, None
    for line in str(body or "").splitlines():
        if line.strip() == groomer.BATCH_REASONS_HEADING:
            inside, current = True, None
            continue
        if not inside:
            continue
        if line.startswith("## "):
            break
        block = _BLOCK.fullmatch(line.strip())
        if block:
            current = block.group(1)
            continue
        text = line.strip()
        if current and current not in out and text.startswith(VERIFIED_LEAD):
            out[current] = text
    return out


def agreed(line: str | None) -> bool:
    """True only when the word between the line's first pair of `**` is one
    of `groom_verify_agent.CANCELS` and the line carries no `— Cancel
    refused:`."""
    parts = str(line or "").split("**")
    if len(parts) < 3:
        return False
    return parts[1].strip() in groom_verify_agent.CANCELS and CANCEL_REFUSED not in line


# --------------------------------------------------------------------------- #
# the standing cards' records                                                  #
# --------------------------------------------------------------------------- #


def _threads(lops, card: str) -> dict[str, list[dict]]:
    """Every standing card's whole thread, vouched, oldest card first — each
    read once and shared by every reader in the pass."""
    return {c: groomer.decision_records(lops, c, whole_thread=True)
            for c in groom_memory.standing_cards(card)}


def _proposals(records: list[dict]) -> list[tuple[dict, dict]]:
    """`(parsed, record)` for every proposal the pipeline posted on one card
    whose lane is `Intake`, oldest first, each id once (its first comment, as
    `groomer.proposal_record` reads it)."""
    mine = [r for r in records if r.get("authored_by_pipeline")]
    seen, out = set(), []
    for record in mine:
        parsed = groomer.parse_proposal_comment(record.get("body"))
        if not parsed or parsed["lane"] != PROPOSAL_LANE or parsed["id"] in seen:
            continue
        seen.add(parsed["id"])
        out.append((groomer.proposal_record(parsed["id"], mine), record))
    return out


def newest_proposal(records: list[dict]) -> tuple[dict, str] | None:
    """The newest `Intake` proposal the pipeline posted, parsed, and the body
    of that same comment — or None."""
    found = None
    for record in reversed([r for r in records if r.get("authored_by_pipeline")]):
        parsed = groomer.parse_proposal_comment(record.get("body"))
        if parsed and parsed["lane"] == PROPOSAL_LANE:
            found = parsed["id"]
            break
    if found is None:
        return None
    for parsed, record in _proposals(records):
        if parsed["id"] == found:
            return parsed, record.get("body") or ""
    return None


@dataclass(frozen=True)
class Tally:
    """One `🗑 mandate-cancel-tally:` record the pipeline posted."""
    proposal: str
    at: datetime
    cards: dict  # initiative -> [card]


def tallies(threads: dict[str, list[dict]]) -> list[Tally]:
    """Every tally record the pipeline's own key wrote on any standing card.
    A person's copy counts for nothing."""
    out = []
    for records in threads.values():
        for record in records:
            if not record.get("authored_by_pipeline"):
                continue
            lines = str(record.get("body") or "").split("\n")
            first = lines[0].strip()
            at = _at(record.get("created_at"))
            if not first.startswith(delegated_acts.TALLY_OPENER) or at is None:
                continue
            named: dict[str, list[str]] = {}
            for line in lines[1:]:
                found = _TALLY_LINE.fullmatch(line.strip())
                if found:
                    named.setdefault(found.group(1).strip(), []).extend(
                        c.strip() for c in found.group(2).split(","))
            out.append(Tally(first[len(delegated_acts.TALLY_OPENER):].strip(), at, named))
    return out


def _week_cards(all_tallies: list[Tally], initiative: str, now: datetime) -> set[str]:
    return {card for t in all_tallies if now - _WEEK <= t.at <= now
            for card in t.cards.get(initiative, [])}


#: Why a row stays when the addition naming it carries no receipt.
TYPED_ADD_KEEPS = f"a typed `{groomer.ADD_TAG}` keeps it"


def _newest_markers(records: list[dict], card: str, pid: str) -> dict[str, str]:
    """The newest per-card decision about proposal `pid`, by card: `excluded`,
    `held`, `added`, or `kept` for an addition without the console's receipt,
    which moves the card nowhere and still keeps it from being canceled."""
    out: dict[str, str] = {}
    for marker in groomer.per_card_markers(records, card, typed_adds=True):
        if marker["proposal_id"] == pid:
            typed_add = marker["kind"] == "added" and marker.get("typed")
            out[marker["card"]] = "kept" if typed_add else marker["kind"]
    return out


# --------------------------------------------------------------------------- #
# the cancellation                                                             #
# --------------------------------------------------------------------------- #


def cancel(card: str, *, initiative: str, reason: str, week: int, cap: int,
           check: str | None, restore_days: int, now: datetime, lops=None
           ) -> str | None:
    """Cancel one card: the receipt first, then `Canceled`, then the lane read
    back. None when it landed, else why not."""
    lops = lops or linear_ops
    until = _restore_by(now, restore_days)
    lines = [
        f"{delegated_acts.CANCEL_OPENER} {card} — canceled by the groomer under the "
        f"mandate of {initiative}; restorable until {until} PT",
        f"**Reason:** {reason}",
        f"**From:** {PROPOSAL_LANE}",
        f"**Week:** {week} of {cap} for {initiative}",
        f"**To restore:** write on this card in the console (Write on this card) by "
        f"{until} PT and it goes back to {RESTORE_LANE}",
    ]
    if check:
        lines.append(f"{delegated_acts.CHECK_PREFIX}{check}")
    body = pipeline_act.receipt("mandate-cancel", "\n".join(lines))
    with _quiet():
        refused = lops.cmd_comment(card, body)
    if refused:
        return f"its receipt was not posted ({refused}), so nothing was moved"
    with _quiet():
        # Conditional on the lane this pass read: a card that left Intake in
        # the moments since is refused, never dragged to Canceled.
        moved = lops.cmd_state(card, CANCEL_TO, expect=(PROPOSAL_LANE,))
    if moved is False:
        return "the move to Canceled was refused; its receipt stands"
    after = ((lops.get_issue(card, fresh=True) or {}).get("state") or {}).get("name")
    if after != CANCEL_TO:
        return f"the lane read back is {after!r}, not Canceled; its receipt stands"
    return None


def _labels(issue: dict) -> set[str]:
    return {str(n.get("name") or "").lower()
            for n in ((issue or {}).get("labels") or {}).get("nodes") or []}


def _card_refusal(issue: dict) -> str | None:
    lane = ((issue or {}).get("state") or {}).get("name")
    if lane != PROPOSAL_LANE:
        return f"no longer in {PROPOSAL_LANE} — it is in {lane or 'a lane nobody read'}"
    if groomer.child_count(issue):
        return "it has a child"
    if routing_verdict.HAND_BUILT_LABEL in _labels(issue):
        return routing_verdict.HAND_BUILT_LABEL
    if groom_sandbox.labeled(issue):
        return groom_sandbox.SANDBOX_CARD_REASON
    return None


def _canceled_before(card: str) -> str | None:
    """Why a card in Intake that this act canceled before is never canceled
    again, or None when its thread holds no pipeline-authored
    `🗑 mandate-cancel:` receipt.

    Either the CEO restored it — and a restored card stays restored, whatever
    proposal lists it next — or the receipt went up and the move never landed:
    a second receipt would put a second cancellation that never happened on
    the CEO's decided-for-you list. Both read the same way: a receipt on a
    card that is in Intake. The row stays on the CEO's own Cancel list."""
    try:
        voices = spoken_thread.read(card)
    except Exception as e:  # noqa: BLE001 — an unread thread cancels nothing
        return f"its thread could not be read ({e})"
    receipt = _newest(voices, delegated_acts.CANCEL_OPENER)
    if receipt is None:
        return None
    at = _at(receipt.created_at)
    when = dead_run.pacific(at) if at else "a time nobody read"
    back = _newest(voices, delegated_acts.RESTORED_OPENER)
    back_at = _at(back.created_at) if back is not None else None
    if back_at is not None and (at is None or back_at >= at):
        return (f"restored at {dead_run.pacific(back_at)} after this act canceled it "
                f"at {when}; a restored card stays restored")
    return (f"this act's {delegated_acts.CANCEL_OPENER} receipt of {when} stands on it "
            "and it is in Intake; it is never canceled twice")


def _cancel_pass(lops, card: str, records: list[dict], all_tallies: list[Tally],
                 knobs: dict, now: datetime, live: bool) -> None:
    mode = _mode(live)
    found = newest_proposal(records)
    if found is None:
        _say(f"{mode} — no Intake proposal on {card}; nothing canceled")
        return
    proposal, body = found
    pid, rows = proposal["id"], proposal["cancel"]
    cap, per_pass = knobs["weekly_cap"], knobs["per_pass"]

    declined = delegated_acts.declined(records, pid)
    hold = intake_controls.hold()
    markers = _newest_markers(records, card, pid)
    held = set(groomer.held_repos(records))
    already = {c for t in all_tallies if t.proposal == pid
               for cards in t.cards.values() for c in cards}

    early: dict[str, str] = {}
    issues: dict[str, dict] = {}
    for row in rows:
        ident = row["identifier"]
        kind = markers.get(ident)
        if declined is not None:
            early[ident] = f"the CEO declined proposal {pid}"
        elif hold is not None:
            early[ident] = ("the Intake hold is set"
                            + (f" (since {hold})" if hold else ""))
        elif kind in ("excluded", "held"):
            early[ident] = f"the CEO {kind} it"
        elif row.get("repo") in held:
            early[ident] = f"repo held: {row['repo']}"
        elif kind == "added":
            early[ident] = "the CEO added it"
        elif kind == "kept":
            early[ident] = TYPED_ADD_KEEPS
        elif ident in already:
            early[ident] = f"already canceled once from proposal {pid}"
        else:
            try:
                issue = lops.get_issue(ident, fresh=True)
            except linear_ops.LinearError as e:
                early[ident] = f"its card could not be read ({e})"
                continue
            why = _card_refusal(issue)
            if why:
                early[ident] = why
            else:
                issues[ident] = issue
    found_mandates = (delegated_acts.mandates_for(list(issues.values()), on=now)
                      if issues else {})

    verdicts = verify_lines(body)
    this_pass: dict[str, list[str]] = {}
    lines, under, done, refused = [], 0, 0, 0

    def refuse(ident: str, why: str) -> None:
        nonlocal refused
        refused += 1
        lines.append(f"{ident} refused — {why}")

    for row in rows:
        ident = row["identifier"]
        if ident in early:
            refuse(ident, early[ident])
            continue
        held_by = found_mandates.get(ident) or mandate.NoMandate("not read")
        if not isinstance(held_by, mandate.Mandate):
            refuse(ident, f"no mandate: {held_by.reason}")
            continue
        under += 1
        before = _canceled_before(ident)
        if before:
            refuse(ident, before)
            continue
        initiative = held_by.initiative
        # A set: a card a tally already names this week counts once.
        week = len(_week_cards(all_tallies, initiative, now)
                   | set(this_pass.get(initiative, ())) | {ident})
        check = verdicts.get(ident)
        check = check if agreed(check) else None
        if week > cap and check is None:
            refuse(ident, f"{_ordinal(week)} this week, no check agreed")
            continue
        if done >= per_pass:
            refuse(ident, f"past this pass's limit of {per_pass}; it waits for a later pass")
            continue
        if live:
            why = cancel(ident, initiative=initiative, reason=row.get("reason") or "",
                         week=week, cap=cap, check=check,
                         restore_days=knobs["restore_days"], now=now, lops=lops)
            if why:
                refuse(ident, why)
                continue
        done += 1
        this_pass.setdefault(initiative, []).append(ident)
        lines.append(f"{ident} {'canceled' if live else 'would cancel'} — {initiative}, "
                     f"{week} of {cap} this week")

    _say(f"{mode} — proposal {pid}: {under} Cancel rows under a mandate, {done} "
         f"{'canceled' if live else 'would cancel'}, {refused} refused")
    for line in lines:
        _say(line)
    if live and this_pass:
        post_tally(lops, card, pid, this_pass)


def post_tally(lops, card: str, pid: str, canceled: dict[str, list[str]]) -> None:
    """The pass's one `🗑 mandate-cancel-tally:` record on the proposal card:
    the proposal, then one line per initiative naming the cards canceled."""
    detail = "\n".join([f"{delegated_acts.TALLY_OPENER} {pid}"]
                       + [f"{i}: {', '.join(c)}" for i, c in canceled.items()])
    with _quiet():
        lops.cmd_comment(card, pipeline_act.receipt("mandate-cancel-tally", detail))


# --------------------------------------------------------------------------- #
# the restore                                                                  #
# --------------------------------------------------------------------------- #


def _opens(voice, opener: str) -> bool:
    return isinstance(voice.body, str) and _first_line(voice.body).startswith(opener)


def _newest(voices, opener: str):
    """The newest voice of kind `spoken_thread.PIPELINE` whose first line
    opens `opener`, or None. A person's copy is never read."""
    floor = datetime.min.replace(tzinfo=UTC)
    mine = [v for v in voices or () if v.kind == spoken_thread.PIPELINE and _opens(v, opener)]
    return max(mine, key=lambda v: _at(v.created_at) or floor) if mine else None


def restore(card: str, how: str, *, lops=None, now: datetime | None = None,
            restore_days: int | None = None) -> bool:
    """Put one card this act canceled back in `Intake`, or say why not.

    True when `linear_ops.reopen_canceled` moved it, and then the restored
    receipt is posted. Every refusal prints `<card> not restored — <why>` and
    moves nothing; no unarchive write is ever made."""
    lops = lops or linear_ops
    now = now or datetime.now(UTC)
    if restore_days is None:
        restore_days = delegated_acts.config()["mandate_cancel"]["restore_days"]

    def refuse(why: str) -> bool:
        _say(f"{card} not restored — {why}")
        return False

    try:
        issue = lops.get_issue(card, fresh=True) or {}
    except linear_ops.LinearError as e:
        return refuse(f"it could not be read ({e})")
    archived = _at(issue.get("archivedAt")) if issue.get("archivedAt") else None
    if issue.get("archivedAt"):
        when = dead_run.pacific(archived) if archived else issue["archivedAt"]
        return refuse(f"it was archived at {when}; this act makes no unarchive write, "
                      "so it is left where it is")
    lane = (issue.get("state") or {}).get("name")
    if lane != CANCEL_TO:
        return refuse(f"it is in {lane or 'a lane nobody read'}, not {CANCEL_TO}")
    try:
        voices = spoken_thread.read(card)
    except Exception as e:  # noqa: BLE001 — an unread thread restores nothing
        return refuse(f"its thread could not be read ({e})")
    receipt = _newest(voices, delegated_acts.CANCEL_OPENER)
    if receipt is None:
        return refuse(f"no pipeline-authored {delegated_acts.CANCEL_OPENER} receipt "
                      "on its thread")
    at = _at(receipt.created_at)
    if at is None:
        return refuse("its receipt carries no readable time")
    if now - at > timedelta(days=restore_days):
        return refuse(f"its {delegated_acts.CANCEL_OPENER} receipt was posted "
                      f"{dead_run.pacific(at)}, more than {restore_days} days ago")
    frm = _FROM_LINE.search(receipt.body or "")
    frm = frm.group(1) if frm else None
    if frm != RESTORE_LANE:
        return refuse(f"its receipt's **From:** lane is {frm or 'missing'}, "
                      f"not {RESTORE_LANE}")
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        moved = lops.reopen_canceled(card, RESTORE_LANE,
                                     receipt_opener=delegated_acts.CANCEL_OPENER,
                                     within_days=restore_days)
    print(said.getvalue(), end="", file=sys.stderr)
    if not moved:
        printed = [ln.split(" not reopened — ", 1)[1] for ln in said.getvalue().splitlines()
                   if " not reopened — " in ln]
        return refuse(printed[-1] if printed else "the reopen did not move it")
    with _quiet():
        back = f"{delegated_acts.RESTORED_OPENER} {card} — back to {RESTORE_LANE}"
        lops.cmd_comment(card, pipeline_act.receipt("mandate-cancel-restored", back))
    _say(f"{card} restored to {RESTORE_LANE} — {how}")
    return True


def _restore_pass(lops, card: str, records: list[dict], all_tallies: list[Tally],
                  knobs: dict, now: datetime) -> None:
    """Restore each card a recent tally names whose thread holds the CEO's
    console word after its receipt, or that a decider's `added` marker on the
    proposal card names after its receipt."""
    days = knobs["restore_days"]
    recent = list(dict.fromkeys(
        c for t in all_tallies if now - t.at <= timedelta(days=days)
        for cards in t.cards.values() for c in cards))
    if not recent:
        return
    additions: dict[str, list[datetime]] = {}
    for marker in groomer.per_card_markers(records, card):
        at = _at(marker.get("created_at"))
        if marker["kind"] == "added" and at is not None:
            additions.setdefault(marker["card"], []).append(at)
    for ident in recent:
        try:
            voices = spoken_thread.read(ident)
        except Exception as e:  # noqa: BLE001 — one unread thread costs one card
            _say(f"{ident} not restored — its thread could not be read ({e})")
            continue
        receipt = _newest(voices, delegated_acts.CANCEL_OPENER)
        at = _at(receipt.created_at) if receipt is not None else None
        if at is None:
            continue
        back = _newest(voices, delegated_acts.RESTORED_OPENER)
        if back is not None and (_at(back.created_at) or at) > at:
            continue  # restored already; nothing more to say every hour
        words = [v for v in voices if v.kind == spoken_thread.CEO_VIA_CONSOLE
                 and (_at(v.created_at) or at) > at]
        if words:
            newest = max(words, key=lambda v: _at(v.created_at))
            restore(ident, f"the CEO's word at {dead_run.pacific(_at(newest.created_at))}",
                    lops=lops, now=now, restore_days=days)
        elif any(when > at for when in additions.get(ident, ())):
            restore(ident, f"the CEO's addition on {card}", lops=lops, now=now,
                    restore_days=days)
        else:
            # A console answer whose signature could not be checked is not his
            # word yet — nor a refused one: it is read again next pass, and
            # the line says so rather than leaving the wait silent.
            unchecked = [v for v in voices if v.kind == spoken_thread.UNCHECKED
                         and (_at(v.created_at) or at) > at]
            if unchecked:
                newest = max(unchecked, key=lambda v: _at(v.created_at) or at)
                when = _at(newest.created_at)
                _say(f"{ident} not restored — a console answer at "
                     f"{dead_run.pacific(when) if when else 'a time nobody read'} could "
                     f"not be checked ({newest.why or 'no reason given'}); it is read "
                     "again on the next pass")


# --------------------------------------------------------------------------- #
# sweep                                                                        #
# --------------------------------------------------------------------------- #


def _proposal_card() -> str:
    return (os.environ.get(CARD_VARIABLE) or "").strip()


def sweep(*, lops=None, now: datetime | None = None) -> int:
    """One pass: the cancellations of the newest Intake proposal, then the
    restores its standing cards' tallies ask for."""
    lops = lops or linear_ops
    now = now or datetime.now(UTC)
    live = _live()
    card = _proposal_card()
    if not card:
        _say(f"{_mode(live)} — {NO_CARD}")
        return 0
    knobs = delegated_acts.config()["mandate_cancel"]
    threads = _threads(lops, card)
    records = threads.get(card) or []
    all_tallies = tallies(threads)
    _cancel_pass(lops, card, records, all_tallies, knobs, now, live)
    _restore_pass(lops, card, records, all_tallies, knobs, now)
    return 0


# --------------------------------------------------------------------------- #
# the replay                                                                   #
# --------------------------------------------------------------------------- #

_DRAINED_ROW = re.compile(r"^\|[^|]*\|\s*(DRE-\d+)\s*\|\s*([^|]+?)\s*\|")


def _drained_record(records: list[dict], pid: str) -> dict | None:
    pattern = re.compile(rf"^\s*(?:{groomer.MARK}\s*)?{groomer.DRAINED_TAG}\s*:\s*{pid}\b")
    return next((r for r in records if r.get("authored_by_pipeline")
                 and pattern.match(r.get("body") or "")), None)


def _what_the_ceo_did(records: list[dict], card: str, pid: str, row: dict,
                      cut: datetime) -> str:
    """What the CEO did with one row, read off the proposal card's records up
    to `cut`: the batch's drain, or the window's end."""
    upto = [r for r in records if (_at(r.get("created_at")) or cut) <= cut]
    if delegated_acts.declined(upto, pid) is not None:
        return "declined"
    kind = _newest_markers(upto, card, pid).get(row["identifier"])
    if kind in ("excluded", "held"):
        return kind
    if row.get("repo") in set(groomer.held_repos(upto)):
        return f"repo held: {row['repo']}"
    if kind == "added":
        return "the CEO added it"
    if kind == "kept":
        return TYPED_ADD_KEEPS
    drained = _drained_record(records, pid)
    if drained is not None:
        for line in (drained.get("body") or "").splitlines():
            found = _DRAINED_ROW.match(line.strip())
            if found and found.group(1) == row["identifier"]:
                outcome = found.group(2)
                return ("canceled on his approval" if outcome == "cancelled"
                        else f"approved — {outcome}")
    return "never approved"


def _window(cfg: dict) -> tuple[datetime, datetime]:
    win = cfg["window"]
    zone = ZoneInfo(win["zone"])
    start = datetime.combine(date.fromisoformat(win["from"]), time.min, zone)
    end = datetime.combine(date.fromisoformat(win["to"]) + timedelta(days=1), time.min, zone)
    return start, end


def _replay_rows(lops, read: list[tuple]) -> list[dict]:
    """Each Cancel row of each proposal read, with its would-be outcome under
    the mandate signed then, or else the committed draft."""
    knobs = delegated_acts.config()["mandate_cancel"]
    cap = knobs["weekly_cap"]
    issues: dict[str, dict] = {}
    drafts = None
    out = []
    would: list[tuple[datetime, str, str]] = []
    for card, parsed, body, at, records, cut in read:
        rows = parsed["cancel"]
        for row in rows:
            if row["identifier"] not in issues:
                issues[row["identifier"]] = lops.get_issue(row["identifier"])
        cards = [issues[r["identifier"]] for r in rows]
        signed = delegated_acts.mandates_for(cards, on=at) if cards else {}
        missing = [r["identifier"] for r in rows
                   if not isinstance(signed.get(r["identifier"]), mandate.Mandate)]
        initiatives = epic_initiative.read(missing) if missing else {}
        verdicts = verify_lines(body)
        for row in rows:
            ident = row["identifier"]
            found, named = signed.get(ident), None
            if isinstance(found, mandate.Mandate):
                named = f"{found.initiative} (signed)"
            else:
                initiative = initiatives.get(ident)
                if isinstance(initiative, epic_initiative.Initiative):
                    if drafts is None:
                        drafts = delegated_acts.draft_mandates()
                    draft = drafts.get(initiative.name)
                    if draft is not None:
                        found = delegated_acts.with_repo(issues[ident], draft)
                        named = f"{initiative.name} (draft)"
            if not isinstance(found, mandate.Mandate):
                why = found.reason if isinstance(found, mandate.NoMandate) else "not read"
                outcome, mandate_cell, init = f"no mandate: {why}", "—", None
            else:
                init = found.initiative
                week = len({c for when, i, c in would
                            if i == init and at - _WEEK < when <= at} | {ident})
                check = verdicts.get(ident)
                if week > cap and not agreed(check):
                    outcome = f"would refuse — {_ordinal(week)} this week, no check agreed"
                else:
                    would.append((at, init, ident))
                    outcome = f"would cancel — {week} of {cap} this week"
                mandate_cell = named
            out.append({"proposal": parsed["id"], "card": ident, "mandate": mandate_cell,
                        "initiative": init, "would": outcome, "at": at,
                        "ceo": _what_the_ceo_did(records, card, parsed["id"], row, cut)})
    return out


def _highest_week(rows: list[dict]) -> tuple[int, str | None]:
    best, who = 0, None
    canceled = [(r["at"], r["initiative"], r["card"]) for r in rows
                if r["would"].startswith("would cancel")]
    for at, init, _card in canceled:
        n = len({c for when, i, c in canceled if i == init and at - _WEEK < when <= at})
        if n > best:
            best, who = n, init
    return best, who


def replay(*, post: bool, lops=None, now: datetime | None = None) -> int:
    """Every Cancel row of every Intake proposal posted inside the window on
    any standing card: what the act would have done, beside what the CEO did.
    One `🔁 mandate-cancel-replay:` comment on `post_on`, at most once per
    fingerprint. It moves no card."""
    lops = lops or linear_ops
    now = now or datetime.now(UTC)
    card = _proposal_card()
    if not card:
        _say(f"{_mode(_live())} — {NO_CARD}")
        return 0
    cfg = delegated_acts.config()
    start, end = _window(cfg)
    threads = _threads(lops, card)
    read, seen = [], set()
    for standing, records in threads.items():
        for parsed, record in _proposals(records):
            at = _at(record.get("created_at"))
            if at is None or not (start <= at < end) or parsed["id"] in seen:
                continue
            seen.add(parsed["id"])
            drain = _drained_record(records, parsed["id"])
            cut = (_at(drain.get("created_at")) if drain else None) or end
            read.append((standing, parsed, record.get("body") or "", at, records, cut))
    read.sort(key=lambda r: r[3])
    rows = _replay_rows(lops, read)
    best, who = _highest_week(rows)
    win = cfg["window"]
    canceled = sum(1 for r in rows if r["would"].startswith("would cancel"))
    lines = [
        f"Rows read: {len(rows)} Cancel rows of {len(read)} Intake proposals, "
        f"{sum(1 for r in rows if r['initiative'])} under a mandate or a draft.",
        f"Would cancel: {canceled} · would refuse: "
        f"{sum(1 for r in rows if r['would'].startswith('would refuse'))} · no mandate: "
        f"{sum(1 for r in rows if r['initiative'] is None)}",
        f"Most canceled in one week for one initiative: {best}"
        + (f" ({who})" if who else ""),
        "",
        "Each row uses the initiative as it stands today, and the mandate signed when "
        "the proposal was posted, else the committed draft.",
        "",
        "| Proposal | Card | Mandate | Would have | The CEO |",
        "| -- | -- | -- | -- | -- |",
        *[f"| {r['proposal']} | {r['card']} | {r['mandate']} | {r['would']} | {r['ceo']} |"
          for r in rows],
    ]
    fp = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]
    detail = "\n".join([
        f"{delegated_acts.CANCEL_REPLAY_OPENER} window {win['from']} to {win['to']} PT · "
        f"read {len(read)} proposals · fingerprint {fp}", "", *lines])
    if not post:
        print(detail)
        return 0
    post_on = cfg["post_on"]
    prior = None
    for record in reversed(lops.comment_records(post_on, whole_thread=True)):
        if record.get("authored_by_pipeline") and _first_line(record.get("body")).startswith(
                delegated_acts.CANCEL_REPLAY_OPENER):
            found = _FINGERPRINT.search(_first_line(record.get("body")))
            prior = found.group(1) if found else ""
            break
    if prior == fp:
        _say(f"replay — read {len(read)} proposals, {len(rows)} rows; fingerprint {fp} "
             f"is already on {post_on}; nothing posted")
        return 0
    with _quiet():
        body = pipeline_act.receipt("mandate-cancel-replay", detail)
        refused = lops.cmd_comment(post_on, body)
    if refused:
        _say(f"replay — {post_on} took no comment ({refused}); nothing posted")
        return 3
    _say(f"replay — read {len(read)} proposals, {len(rows)} rows; posted on {post_on}, "
         f"fingerprint {fp}")
    return 0


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #


def main(argv=None, *, lops=None, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sweep", help="one pass, shadow or live")
    p_replay = sub.add_parser("replay", help="the window replay")
    p_replay.add_argument("--post", action="store_true",
                          help="post the replay on post_on, once per fingerprint")
    p_restore = sub.add_parser("restore", help="restore one cancellation")
    p_restore.add_argument("card", help="the card, DRE-N")
    args = parser.parse_args(argv)
    if args.command == "sweep":
        return sweep(lops=lops, now=now)
    if args.command == "replay":
        return replay(post=args.post, lops=lops, now=now)
    card = args.card.strip().upper()
    if not _CARD.fullmatch(card):
        _say(f"{args.card!r} not restored — not a card identifier")
        return 2
    # A refused restore moved nothing, so the operator's dispatch shows red.
    return 0 if restore(card, "dispatch", lops=lops, now=now) else 1


if __name__ == "__main__":
    sys.exit(main())
