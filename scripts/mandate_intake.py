#!/usr/bin/env python3
"""The mandate Intake exit (DRE-10083, epic DRE-9959): a card on the groomer's
Planning list, filed under an initiative the CEO signed a live mandate for,
leaves Intake for Planning without waiting for his batch approval.

Decision 2 of agent-bureau's `adr-delegated-decisions-and-intake.md` amends
the Intake rule DRE-2683 decided (its D5) for cards inside a mandate only. A
card under no initiative, or under one with no live mandate, still waits for
the groomer's batch and the CEO's approval, exactly as before.

`.github/workflows/delegated-acts.yml`'s `Mandate Intake exit` step runs it
once an hour:

    python3 scripts/mandate_intake.py sweep
    python3 scripts/mandate_intake.py replay --post

## The switch

`sweep` moves no card and posts no receipt on a card unless the repository
variable `MANDATE_INTAKE_LIVE` is exactly `true`. Anything else is shadow:
every line is printed with `would move`, and no card is written. The window
replay does not read the switch: `replay --post` posts its one comment on
`post_on` either way, so the CEO can read what the act would have moved
before he turns it on. The switch's row in `config/switches.json` carries
`"go": "ceo"`, so only the CEO's go turns it on.

## Where `sweep` reads

The groomer has already judged and ordered the lane, so the act reuses that
judgement rather than making one. On the standing card `GROOM_PROPOSAL_CARD`
names (`groom_schedule_gate.CARD_VARIABLE`), read from the env at call time,
it reads the whole thread once through `groomer.decision_records` and takes
the newest proposal whose lane, as `groomer.parse_proposal_comment` reads it,
is `Intake` — a proposal for another lane is never read — and its Planning
list (`groomer.proposal_record`). A card the groomer held back, judged not
ready, sent to rewrite or put on the Cancel list is not on that list. With
the variable empty it prints the no-card line and reads nothing.

From that one read of the thread it takes everything the drain takes:

* the CEO's per-card decisions about this proposal, `groomer.per_card_markers`
  kept to this proposal's id, the newest per card winning — `excluded` and
  `held` keep a row in Intake;
* his decline of the whole proposal, `delegated_acts.declined` — when it
  returns a reason no row moves, and every row says so;
* his repo switches, `groomer.held_repos` — a row whose `repo` cell is
  switched off stays, `repo held: <slug>`, as the drain keeps it;
* the proposal's cycle, `groomer._approved_cycle`, read once before any row
  is judged, in shadow and live alike. When it raises `groomer.CycleRefused`
  nothing moves from that proposal, every row says why, and the step still
  exits 0. So a shadow `would move` is only ever a row a live pass would move.

A marker the pipeline's own identity wrote decides nothing (`groomer._decides`,
inside each of those readers). While `INTAKE_HOLD` is set the pass prints the
hold's one notice line (`intake_controls.notice`) and moves nothing, as the
drain does.

## Which rows move

A Planning-list row moves when the card is still in `Intake`, carries no
`hand-built` label and is not a sandbox card (`groom_sandbox.labeled`), the
CEO has not excluded or held it, its repo is not switched off, and
`delegated_acts.mandates_for` reads a live mandate for it, its repo included.
Every other row is a `stays` line naming its reason.

Live, each move is: the `🚪 mandate-intake:` receipt (`pipeline_act.receipt`)
posted on the card first, then the proposal's cycle written as the drain
writes it (`groomer.SET_CYCLE`), then the lane, `Planning`, then the lane read
back. At most `mandate_intake.per_pass` cards move per pass
(`config/delegated-acts.json`). A card whose thread already holds this act's
receipt, written by the pipeline, is never moved by it again: a person who
puts it back in Intake is left alone, and a move that crashed after its
receipt is left for the CEO's batch. The CEO's later approval of the same
batch finds a moved card `already gone` and drains the rest (DRE-4733).

## The replay

`replay` reads every proposal whose lane is `Intake` posted inside the
config's window on every standing card `groom_memory.standing_cards(<the
variable>)` names, so a rotation of the standing card inside the window loses
none. For each Planning-list row under a mandate — the initiative as it
stands today, and the mandate the CEO had signed when the proposal was
posted, else the committed draft (`delegated_acts.draft_mandates`), named as
a draft — it says what would have happened. The console keeps one record per
initiative, its newest press (DRE-10263), so a record newer than the proposal
hides what was signed then: unless a record from before the proposal reads
live, the row says the mandate then is unknown and what would have happened
is unknown, never "no mandate" (`standards/console-honesty.md` rule 2), and
no draft stands in for it. Otherwise the row would have left Intake
when the proposal was posted, how many hours earlier that was than its
actual move (Linear's lane history), or that it never moved; or that it would
have stayed, because the CEO excluded or held it, switched its repo off or
declined the whole proposal. A row's repo is the proposal's own `repo` cell,
not the card's labels today: the replay asks what would have happened when
the proposal was posted, and the cell is the repo the groomer read then,
where `sweep` reads the card's live labels because it acts now. Those three are read over the proposal card's
records up to the batch's `groom-drained` record, or to the window's end for
a batch never drained. `--post` posts the result as one
`🔁 mandate-intake-replay:` comment on `post_on`, at most once per
fingerprint, as `auto_start_replay` does. It moves no card.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import delegated_acts  # noqa: E402 — the config, the mandates, the decline, the openers
import door_reads  # noqa: E402 — Linear's lane history, for the replay
import epic_initiative  # noqa: E402 — a card's initiative today
import groom_memory  # noqa: E402 — every standing card, oldest first
import groom_sandbox  # noqa: E402 — the sandbox card's label
import groom_schedule_gate  # noqa: E402 — the proposal card's variable, named once
import groomer  # noqa: E402 — the drain's readers
import intake_controls  # noqa: E402 — the Intake hold
import linear_ops  # noqa: E402 — the one write path
import mandate  # noqa: E402 — the console's mandate records
import pipeline_act  # noqa: E402 — the receipt writer
import routing_verdict  # noqa: E402 — the hand-built label, spelled once

#: The log tag every line of this act opens with (`config/proof-reach.json`).
TAG = "mandate-intake:"

#: The switch, read from the step's env; the act writes only when it is
#: exactly `true`.
LIVE_VARIABLE = "MANDATE_INTAKE_LIVE"
LIVE = "true"

#: The standing proposal card's repository variable.
CARD_VARIABLE = groom_schedule_gate.CARD_VARIABLE

#: The lane a proposal must be for, and the lane this act writes.
INTAKE = "Intake"
PLANNING = "Planning"

#: The label that keeps a card out of every automated move.
HAND_BUILT = routing_verdict.HAND_BUILT_LABEL

#: The per-card decisions that keep a row in Intake.
KEPT_KINDS = ("excluded", "held")

_PT = ZoneInfo("America/Los_Angeles")
_EPOCH = datetime.min.replace(tzinfo=timezone.utc)
_FINGERPRINT = re.compile(r"· fingerprint ([0-9a-f]+)")


def _say(text: str) -> None:
    print(f"{TAG} {text}", flush=True)


def _at(value) -> datetime | None:
    """Linear's ISO text as an aware UTC datetime, or None."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(
        timezone.utc)


def _pt(moment: datetime | None) -> str:
    if moment is None:
        return "an unknown time"
    return moment.astimezone(_PT).strftime("%Y-%m-%d %H:%M PT")


def _first_line(body) -> str:
    return next((line.strip() for line in str(body or "").splitlines() if line.strip()), "")


def _lane(issue: dict | None) -> str | None:
    return ((issue or {}).get("state") or {}).get("name")


def _labels(issue: dict | None) -> set[str]:
    return {str(n.get("name") or "").strip().lower()
            for n in (((issue or {}).get("labels") or {}).get("nodes") or [])}


# --------------------------------------------------------------------------- #
# the proposal card                                                            #
# --------------------------------------------------------------------------- #


def newest_intake_proposal(records: list[dict]) -> dict | None:
    """The newest proposal on the thread whose lane is `Intake`, parsed by the
    drain's own reader, or None. A proposal for any other lane is skipped
    however new it is."""
    text = newest_intake_text(records)
    return groomer.parse_proposal_comment(text) if text is not None else None


def newest_intake_text(records: list[dict]) -> str | None:
    """The whole text of the proposal `newest_intake_proposal` reads, or None:
    the first comment on the thread that carries the newest one's id, as
    `groomer.proposal_record` picks it. `records` are
    `groomer.decision_records`', where a proposal posted in parts is one
    record; whether an even newer one could not be read is
    `groomer.unreadable_newest`'s to say, and `sweep` asks it first."""
    newest, texts = None, {}
    for record in records or ():
        body = record.get("body") or ""
        parsed = groomer.parse_proposal_comment(body)
        if parsed:
            texts.setdefault(parsed["id"], body)
            if parsed["lane"] == INTAKE:
                newest = parsed["id"]
    return texts[newest] if newest else None


def card_decisions(records: list[dict], card: str, pid: str) -> dict[str, dict]:
    """The CEO's newest per-card decision about proposal `pid`, per card —
    `groomer.per_card_markers` (the matcher and the decider gate) kept to
    that proposal's id, in thread order so the newest wins."""
    newest: dict[str, dict] = {}
    for mark in groomer.per_card_markers(records, card):
        if mark["proposal_id"] == pid:
            newest[mark["card"]] = mark
    return newest


# --------------------------------------------------------------------------- #
# sweep                                                                        #
# --------------------------------------------------------------------------- #


def _moved_before(lops, identifier: str) -> str | None:
    """When this act's own receipt was posted on the card, or None. Only the
    pipeline's own comment counts: a person's copy of the receipt is not
    one."""
    for record in lops.comment_records(identifier, whole_thread=True):
        if (record.get("authored_by_pipeline")
                and _first_line(record.get("body")).startswith(delegated_acts.INTAKE_OPENER)):
            return _pt(_at(record.get("created_at")))
    return None


def _why_not(row: dict, issue, unread: str | None, found, decided: dict, held: set,
             pid: str) -> str | None:
    """Why a row stays, from what the pass has already read, or None when
    nothing read so far keeps it."""
    if unread is not None:
        return f"the card could not be read: {unread}"
    lane = _lane(issue)
    if lane != INTAKE:
        return f"no longer in Intake: it is in {lane or 'a lane this run could not read'}"
    labels = _labels(issue)
    if HAND_BUILT in labels:
        return f"it carries the {HAND_BUILT} label"
    if groom_sandbox.labeled(issue):
        return groom_sandbox.SANDBOX_CARD_REASON
    mark = decided.get(row["identifier"])
    if mark and mark["kind"] in KEPT_KINDS:
        return f"the CEO {mark['kind']} it on proposal {pid}"
    if row.get("repo") in held:
        return f"repo held: {row['repo']}"
    if not isinstance(found, mandate.Mandate):
        reason = found.reason if isinstance(found, mandate.NoMandate) else "not read"
        return f"no live mandate: {reason}"
    return None


def _move(lops, identifier: str, issue: dict, found: mandate.Mandate, pid: str,
          cycle_id: str | None) -> str | None:
    """The live move: the receipt, the cycle, the lane, the read-back. None
    when the card is in Planning; otherwise why it is not."""
    detail = (f"{delegated_acts.INTAKE_OPENER} {identifier} — left Intake for Planning "
              f"without a batch approval, under the mandate of {found.initiative}\n\n"
              f"**Proposal:** {pid}")
    # The write layer says what it did on stdout; every line this act prints
    # opens with its tag, so the write layer's lines go to stderr.
    with contextlib.redirect_stdout(sys.stderr):
        refused = lops.cmd_comment(identifier, pipeline_act.receipt("mandate-intake", detail))
    if refused:
        return f"its receipt could not be posted ({refused}), so it was not moved"
    try:
        with contextlib.redirect_stdout(sys.stderr):
            if cycle_id:
                # The cycle the proposal names, written as the drain writes it.
                lops.gql(groomer.SET_CYCLE, {"id": issue["id"],
                                             "input": {"cycleId": cycle_id}})
            lops.cmd_state(identifier, PLANNING)
        now = _lane(lops.get_issue(identifier, fresh=True))
    except linear_ops.LinearError as e:
        return (f"the move to Planning failed after its receipt was posted "
                f"({type(e).__name__}: {e}); it is left for the CEO's batch")
    if now != PLANNING:
        return (f"the move to Planning did not land: it reads "
                f"{now or 'a lane this run could not read'}; it is left for the CEO's batch")
    return None


def sweep(*, lops=None, env=None, now: datetime | None = None) -> int:
    """One pass over the newest Intake proposal, shadow or live."""
    lops = linear_ops if lops is None else lops
    env = os.environ if env is None else env
    live = env.get(LIVE_VARIABLE) == LIVE
    mode = "live" if live else "shadow"
    card = str(env.get(CARD_VARIABLE) or "").strip()
    if not card:
        _say(f"{mode} — no proposal card: {CARD_VARIABLE} names none; "
             f"nothing read, nothing moved")
        return 0
    per_pass = delegated_acts.config()["mandate_intake"]["per_pass"]
    now = now or datetime.now(timezone.utc)

    # The ONE read of the proposal card, whole, that everything below shares.
    records = groomer.decision_records(lops, card, whole_thread=True)
    unreadable = groomer.unreadable_newest(records, INTAKE)
    if unreadable:
        _say(f"{mode} — {unreadable}; nothing moved")
        return 0
    record = newest_intake_proposal(records)
    if record is None:
        _say(f"{mode} — no Intake proposal on {card} yet; nothing read, nothing moved")
        return 0
    pid, rows = record["id"], record["batch"]

    since = intake_controls.hold(env.get(intake_controls.ENV_HOLD, ""))
    if since is not None:
        print(intake_controls.notice(since, len(rows),
                                     f"the Planning list of proposal {pid} on {card}"),
              flush=True)
        return 0

    # The proposal's cycle, read once before any row is judged.
    refused_cycle, cycle_id = None, None
    try:
        cycle_id = groomer._approved_cycle(lops, record)[1]
    except groomer.CycleRefused as e:
        refused_cycle = str(e)
    declined = delegated_acts.declined(records, pid)
    decided = card_decisions(records, card, pid)
    held = set(groomer.held_repos(records))

    issues: dict[str, dict] = {}
    unread: dict[str, str] = {}
    for row in rows:
        try:
            issues[row["identifier"]] = lops.get_issue(row["identifier"]) or {}
        except linear_ops.LinearError as e:
            unread[row["identifier"]] = f"{type(e).__name__}: {e}"
    found = delegated_acts.mandates_for(
        [{**issue, "identifier": ident} for ident, issue in issues.items()], on=now)

    lines: list[str] = []
    moved = 0
    under = 0
    verb = "moved" if live else "would move"
    for row in rows:
        identifier = row["identifier"]
        issue = issues.get(identifier)
        its = found.get(identifier)
        if isinstance(its, mandate.Mandate):
            under += 1
        if declined is not None:
            why = f"the CEO declined proposal {pid}"
        elif refused_cycle is not None:
            why = f"cycle refused: {refused_cycle}"
        else:
            why = _why_not(row, issue, unread.get(identifier), its, decided, held, pid)
        if why is None and moved >= per_pass:
            # Before the thread read, so a pass reads no card's thread once
            # its `per_pass` is spent.
            why = f"{per_pass} a pass already moved; it waits for the next pass"
        if why is None:
            when = _moved_before(lops, identifier)
            if when is not None:
                why = (f"moved once by this act already (its receipt of {when}); "
                       f"it is left for the CEO's batch")
        if why is None and live:
            why = _move(lops, identifier, issue, its, pid, cycle_id)
        if why is None:
            moved += 1
            lines.append(f"{identifier} {verb} to Planning — {its.initiative}")
        else:
            lines.append(f"{identifier} stays — {why}")

    _say(f"{mode} — proposal {pid}: {under} rows under a mandate, {moved} {verb}, "
         f"{len(rows) - moved} stay")
    for line in lines:
        _say(line)
    return 0


# --------------------------------------------------------------------------- #
# the replay                                                                   #
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Window:
    """The config's window, both days included, in its zone."""
    first: date
    last: date
    zone: ZoneInfo

    @property
    def opens(self) -> datetime:
        return datetime.combine(self.first, time(0), self.zone)

    @property
    def closes(self) -> datetime:
        """The first moment after the window."""
        return datetime.combine(self.last + timedelta(days=1), time(0), self.zone)

    def holds(self, moment: datetime | None) -> bool:
        return moment is not None and self.opens <= moment < self.closes


def window_of(cfg: dict) -> Window:
    w = cfg["window"]
    return Window(date.fromisoformat(w["from"]), date.fromisoformat(w["to"]),
                  ZoneInfo(w["zone"]))


@dataclass(frozen=True)
class Posted:
    """One Intake proposal posted inside the window."""
    card: str
    record: dict
    at: datetime
    records: tuple   # the proposal card's records its decisions are read over


def _decided_by(records: list[dict], k: int, pid: str, closes: datetime) -> list[dict]:
    """The records a replayed proposal's decisions are read over: up to and
    including the batch's own `groom-drained` record after it, written by the
    pipeline, or every record created before the window closes when the batch
    was never drained. A record with no stamp keeps its place by the one
    before it."""
    for j in range(k + 1, len(records)):
        record = records[j]
        found = groomer.decision_match(groomer.DRAINED_TAG, record.get("body"))
        if record.get("authored_by_pipeline") and found and found.group(1) == pid:
            return records[:j + 1]
    out, stamp = [], _EPOCH
    for record in records:
        stamp = _at(record.get("created_at")) or stamp
        if stamp < closes:
            out.append(record)
    return out


def window_proposals(lops, cards, window: Window) -> list[Posted]:
    """Every proposal whose lane is `Intake` posted inside the window on any
    of `cards`, oldest card first and in thread order; each card's thread is
    read once. A re-post of a proposal already read is not read twice."""
    out: list[Posted] = []
    seen: set[str] = set()
    for card in cards:
        records = groomer.decision_records(lops, card, whole_thread=True)
        for k, record in enumerate(records):
            parsed = groomer.parse_proposal_comment(record.get("body"))
            if not parsed or parsed["lane"] != INTAKE or parsed["id"] in seen:
                continue
            at = _at(record.get("created_at"))
            if not window.holds(at):
                continue
            seen.add(parsed["id"])
            out.append(Posted(card, parsed, at,
                              tuple(_decided_by(records, k, parsed["id"], window.closes))))
    return out


@dataclass(frozen=True)
class Unknown:
    """The mandate in force at a moment the console's records cannot say:
    a record newer than that moment replaced whatever was signed then."""
    newest: datetime


def _signed_then(initiative, records, at: datetime):
    """The mandate the CEO had signed for `initiative` when `at` came: its
    records created by then, judged on that day. When none of those reads
    live and a record created after `at` exists, the console's one record per
    initiative has replaced what was signed then: `Unknown`."""
    then, later = [], []
    for rec in records or ():
        when = _at(rec.get("createdAt"))
        (later if when is not None and when > at else then).append(rec)
    found = mandate.live(initiative, then, on=at)
    if isinstance(found, mandate.Mandate) or not later:
        return found
    return Unknown(max(_at(rec.get("createdAt")) for rec in later))


def _left_intake(moves, after: datetime) -> datetime | None:
    """The first move out of Intake at or after `after`, from the card's lane
    history, or None."""
    times = sorted(t for t in (_at(m.get("createdAt")) for m in moves or ()
                               if ((m.get("fromState") or {}).get("name")) == INTAKE)
                   if t is not None and t >= after)
    return times[0] if times else None


def _histories(lops, identifiers) -> dict[str, list]:
    """Each card's newest lane moves — Linear's copy, as `auto_start_replay`
    reads them. Only this team's cards are asked."""
    wanted = [i for i in dict.fromkeys(identifiers)
              if re.fullmatch(rf"{door_reads.TEAM_KEY}-[0-9]+", i)]
    if not wanted:
        return {}
    return {str(node.get("identifier") or "").upper():
            list(((node.get("history") or {}).get("nodes")) or [])
            for node in door_reads.linear_lane_history(wanted, first=50, lops=lops)}


def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


@dataclass(frozen=True)
class Row:
    proposal: str
    card: str
    posted: datetime
    identifier: str
    initiative: str
    mandate: str
    stays: str | None    # why it would have stayed, or None when it would have left
    against: str
    unknown: bool = False  # the mandate then is unknown, so the outcome is too


#: What a row whose mandate then is unknown says of it.
UNKNOWN_OUTCOME = "unknown — the mandate in force then is not kept"
#: Opens the replay's line counting those rows, per initiative; the counts
#: in the table above it leave them out.
UNKNOWN_NOTE = ("Rows whose mandate then is unknown — the console keeps only each "
                "initiative's newest mandate record, and it is newer than their "
                "proposal; not counted above: ")


def _outcome(r: Row) -> str:
    if r.unknown:
        return UNKNOWN_OUTCOME
    if r.stays is None:
        return f"would have left Intake at {_pt(r.posted)}"
    return f"stays — {r.stays}"


def replay_rows(lops, proposals: list[Posted]) -> list[Row]:
    """Every Planning-list row of `proposals` under a mandate, judged."""
    identifiers = list(dict.fromkeys(
        row["identifier"] for p in proposals for row in p.record["batch"]))
    initiatives = epic_initiative.read(identifiers) if identifiers else {}
    ids = list(dict.fromkeys(i.id for i in initiatives.values()
                             if isinstance(i, epic_initiative.Initiative)))
    groups = mandate.read(ids) if ids else {}
    drafts = delegated_acts.draft_mandates()

    under: list[tuple[Posted, dict, epic_initiative.Initiative, object, str]] = []
    for p in proposals:
        for row in p.record["batch"]:
            initiative = initiatives.get(row["identifier"])
            if not isinstance(initiative, epic_initiative.Initiative):
                continue
            found = _signed_then(initiative, groups.get(initiative.id) or [], p.at)
            if isinstance(found, Unknown):
                named = (f"unknown then — the console keeps only its newest record, "
                         f"from {_pt(found.newest)}")
                under.append((p, row, initiative, found, named))
                continue
            if isinstance(found, mandate.Mandate):
                named = f"signed {_pt(_at(found.signed_at))}"
            else:
                found = drafts.get(initiative.name)
                named = "draft (committed)"
            if found is None or row.get("repo") not in found.repos:
                continue
            under.append((p, row, initiative, found, named))

    histories = _histories(lops, [row["identifier"] for _p, row, *_ in under])
    decisions: dict[str, tuple] = {}
    out: list[Row] = []
    for p, row, initiative, found, named in under:
        pid = p.record["id"]
        if pid not in decisions:
            records = list(p.records)
            decisions[pid] = (delegated_acts.declined(records, pid),
                              card_decisions(records, p.card, pid),
                              set(groomer.held_repos(records)))
        declined, decided, held = decisions[pid]
        mark = decided.get(row["identifier"])
        if declined is not None:
            stays = f"declined: {declined}"
        elif mark and mark["kind"] in KEPT_KINDS:
            stays = mark["kind"]
        elif row.get("repo") in held:
            stays = f"repo held: {row['repo']}"
        else:
            stays = None
        left = _left_intake(histories.get(row["identifier"]), p.at)
        if left is None:
            against = "it never moved out of Intake"
        else:
            hours = (left - p.at).total_seconds() / 3600
            against = f"{hours:.1f} hours earlier than its move at {_pt(left)}"
        out.append(Row(pid, p.card, p.at, row["identifier"], initiative.name, named,
                       stays, against, unknown=isinstance(found, Unknown)))
    return out


def replay_body(cfg: dict, proposals: list[Posted], rows: list[Row], cards) -> tuple[str, str]:
    """`(the comment's detail, its fingerprint)`. The fingerprint is the
    result's own — the window, the counts read and every row — so an
    unchanged replay posts nothing and a changed count posts again."""
    read = sum(len(p.record["batch"]) for p in proposals)
    lines = [
        f"Standing cards read, oldest first: {', '.join(cards)}.",
        "",
        ("Each row is a card on the Planning list of an Intake proposal posted in "
        "the window, under a mandate: the initiative it is in today, and the "
        "mandate the CEO had signed when the proposal was posted, else the "
        "committed draft. Under the mandate Intake exit it would have left Intake "
        "when the proposal was posted, unless the CEO excluded or held it, "
        "switched its repo off or declined the proposal before the batch drained."),
        "",
        "## Per initiative",
        "",
        "| Initiative | Rows under a mandate | Would have left | Would have stayed |",
        "|---|---|---|---|",
    ]
    unknown: dict[str, int] = {}
    for name in dict.fromkeys(r.initiative for r in rows):
        mine = [r for r in rows if r.initiative == name and not r.unknown]
        left = sum(1 for r in mine if r.stays is None)
        lines.append(f"| {_cell(name)} | {len(mine)} | {left} | {len(mine) - left} |")
        missing = sum(1 for r in rows if r.initiative == name and r.unknown)
        if missing:
            unknown[name] = missing
    if not rows:
        lines.append("| — | 0 | 0 | 0 |")
    if unknown:
        # Only when a row's mandate then is unknown, so a replay with none
        # posts the wording it always did.
        lines += ["", (UNKNOWN_NOTE + ", ".join(f"{_cell(n)} {k}" for n, k in unknown.items())
                       + ".")]
    lines += [
        "",
        "## Rows",
        "",
        ("| Proposal | Posted | Card | Initiative | Mandate | Under the act | "
        "Against its actual move |"),
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| `{r.proposal}` on {r.card} | {_pt(r.posted)} | {r.identifier} | "
                     f"{_cell(r.initiative)} | {_cell(r.mandate)} | {_cell(_outcome(r))} | "
                     f"{_cell(r.against)} |")
    lines += ["", "Moved 0 cards; this comment is the replay's only write."]
    rest = "\n".join(lines)
    w = cfg["window"]
    covered = (f"{delegated_acts.INTAKE_REPLAY_OPENER} window {w['from']} to {w['to']} PT · "
               f"read {len(proposals)} proposals and {read} rows")
    fp = hashlib.sha256(f"{covered}\n\n{rest}".encode("utf-8")).hexdigest()[:16]
    return f"{covered} · fingerprint {fp}\n\n{rest}", fp


def _posted_fingerprint(lops, post_on: str) -> str | None:
    """The fingerprint of the newest replay the pipeline posted on `post_on`."""
    newest = None
    for record in lops.comment_records(post_on, whole_thread=True):
        first = _first_line(record.get("body"))
        if record.get("authored_by_pipeline") and first.startswith(
                delegated_acts.INTAKE_REPLAY_OPENER):
            found = _FINGERPRINT.search(first)
            newest = found.group(1) if found else None
    return newest


def replay(*, post: bool = False, lops=None, env=None, now: datetime | None = None) -> int:
    """The window replay; with `post`, posted on `post_on` once per
    fingerprint. It moves no card."""
    lops = linear_ops if lops is None else lops
    env = os.environ if env is None else env
    cfg = delegated_acts.config()
    window = window_of(cfg)
    cards = groom_memory.standing_cards(str(env.get(CARD_VARIABLE) or "").strip() or None)
    proposals = window_proposals(lops, cards, window)
    rows = replay_rows(lops, proposals)
    body, fp = replay_body(cfg, proposals, rows, cards)
    _say(f"replay — {body.splitlines()[0]}")
    for r in rows:
        _say(f"replay {r.identifier} on proposal {r.proposal} ({r.initiative}, {r.mandate}): "
             f"{_outcome(r)}; {r.against}")
    if not post:
        _say("replay — not posted (no --post)")
        return 0
    post_on = cfg["post_on"]
    if _posted_fingerprint(lops, post_on) == fp:
        _say(f"replay unchanged — fingerprint {fp} is already on {post_on}; nothing posted")
        return 0
    with contextlib.redirect_stdout(sys.stderr):
        refused = lops.cmd_comment(post_on, pipeline_act.receipt("mandate-intake-replay", body))
    if refused:
        _say(f"replay — {post_on} took no comment ({refused}); nothing posted")
        return 3
    _say(f"replay — posted on {post_on}, fingerprint {fp}")
    return 0


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sweep", help="one pass, shadow or live")
    p_replay = sub.add_parser("replay", help="the window replay")
    p_replay.add_argument("--post", action="store_true",
                          help="post the replay on post_on, once per fingerprint")
    args = parser.parse_args(argv)
    try:
        if args.command == "sweep":
            return sweep()
        return replay(post=args.post)
    except delegated_acts.ConfigError as e:
        print(f"{TAG} {e}", file=sys.stderr)
        return 2
    except linear_ops.LinearError as e:
        print(f"{TAG} Linear could not be read — {type(e).__name__}: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
