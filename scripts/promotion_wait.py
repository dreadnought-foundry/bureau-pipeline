#!/usr/bin/env python3
"""Why a Queued card whose blockers are all finished has not moved (DRE-8646).

THE HOLE. `reconcile.promote_ready` refuses a Queued card at several exits
that only log: the WIP budget, a hand-applied hold, an epic that is not
active, the epic gate, and the epic cap's queue. Each is right, and each
leaves the card saying nothing. On 2026-11-01 DRE-7909 — an OPERATOR card,
both blockers Done — had sat in Queued for seven days, and every pass of the
sweep printed `is held for a human ('needs-human' label, reason=manual)` and
wrote nothing on the card.

So this module is two things, both pure — no Linear call, no I/O:

  * `admits_manual_hold` — the one predicate both hold lines in
    `promote_ready` ask (the board read's and the live re-check's): a
    person's card under a hand-applied hold goes on through the gates and is
    carried to Hand-work, where a person works from, with its label kept;
  * the vocabulary of the comment the sweep posts once per card per reason
    when one of those five exits holds a card whose blockers are all
    terminal — the opener, the reasons, the once-only key and the text.

A sixth reason came with DRE-9882: `observe-after`, said once when a card
bound for Hand-work waits in Queued for its own `Observe after:` time. It is
a declared wait for a time, never a refusal, so nothing clocks it. A seventh
came with it: `observe-after-release`, said once when the line counts from a
release that has not happened on this repo — no build card of the card's epic
has merged here — so no time can be read yet. That one does not clear on the
next sweep by itself, so the card says what ends it.

An eighth came with DRE-10856: `waits-for-stable`, said once when a card's
own `**Waits for stable:** DRE-N` line names a merge bureau-pipeline's
`stable` tag does not carry yet, or a card that has not merged
(`scripts/stable_wait.py`). It is a declared wait too, never clocked: a stuck
channel raises its own alert (`scripts/channel_hold.py`).

A ninth came with DRE-13580: `in-joined-pull`, said when another card's pull
request names this card on its `Batch closes:` line, and once more when that
one has merged and the card is still open (`scripts/joined_pull.py`). A
declared wait, never clocked.

`SAYS_WHY` is every opener a Queued card's thread may carry as the sweep's
answer for why it has not moved: this module's, the hold stamp, the agent
blocker's marker, and the ten refusals that already post once. The PROOF card
of epic DRE-8609 reads it by these exact strings.

The opener and the reasons are declared in `config/pipeline-acts.json`'s
`unconverted` block as a report, not an act: the comment moves nothing,
holds nothing new and hands the card to nobody — it says what an existing
gate is already doing.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import epic_cap  # noqa: E402
import hold  # noqa: E402
import mid_epic  # noqa: E402
import plan_critic  # noqa: E402
import prose_blockers  # noqa: E402
import routing_verdict  # noqa: E402

#: The comment's opener. The first line is
#: `🧾 promotion-wait: <reason> — <card id> <plain sentence>`.
OPENER = "🧾 promotion-wait"

WIP_CAP = "wip-cap"
HELD = "held"
EPIC_NOT_ACTIVE = "epic-not-active"
EPIC_GATE = "epic-gate"
EPIC_CAP_QUEUED = "epic-cap-queued"
#: The card's own `Observe after:` time has not come (DRE-9882): a declared
#: wait for a time, which the first pass at or after it ends.
OBSERVE_AFTER = "observe-after"
#: The release the card's relative `Observe after:` line counts from has not
#: happened on this repo (DRE-9882): no build card of its epic has merged
#: here, so its time cannot have come. A build card merging here ends it —
#: or, for an epic whose builds ship on another repo, a person writing an
#: absolute time on the line. Its own key, so the time is still told once
#: the release happens.
OBSERVE_AFTER_RELEASE = "observe-after-release"
#: The card's own `Waits for stable:` line names a merge bureau-pipeline's
#: `stable` tag does not carry yet (DRE-10856): a declared wait for the
#: channel, which the first pass after `stable` carries the merge ends.
WAITS_FOR_STABLE = "waits-for-stable"

#: Another card's pull request names this one on its `Batch closes:` line
#: (DRE-13580): a declared wait for that pull request, `scripts/joined_pull.py`.
IN_JOINED_PULL = "in-joined-pull"

#: Every reason the comment may name, in the order `promote_ready` meets them
#: at the budget exit and after it.
REASONS = (WIP_CAP, HELD, EPIC_NOT_ACTIVE, EPIC_GATE, EPIC_CAP_QUEUED, OBSERVE_AFTER,
           OBSERVE_AFTER_RELEASE, WAITS_FOR_STABLE, IN_JOINED_PULL)

# `reconcile` owns these two, and importing it here would be a cycle — it
# imports this module. `tests/test_promotion_wait.py` pins both to the
# constants' own values.
_BAD_REF = "unresolvable-blocker-reference"  # reconcile.BAD_REF_TAG
_AGENT_BLOCKED = "🛑 Agent blocked"  # reconcile.BLOCKER_MARKER

#: The refusals that already post once, each by its own tag. A card one of
#: them speaks for is not told again.
ALREADY_SAID = (
    routing_verdict.NO_VERDICT_TAG,
    routing_verdict.NOT_FLEET_TAG,
    routing_verdict.STALE_VERDICT_TAG,
    mid_epic.NO_VERDICT_TAG,
    epic_cap.UNDECIDED_TAG,
    plan_critic.POST_UNREAD_TAG,
    plan_critic.POST_SENT_BACK_TAG,
    plan_critic.POST_DIED_TAG,
    prose_blockers.CARD_TAG,
    _BAD_REF,
)

#: Every string a Queued card's thread may open a comment with as the sweep's
#: answer for why the card has not moved.
SAYS_WHY = (OPENER, hold.STAMP_PREFIX, _AGENT_BLOCKED) + ALREADY_SAID


def key(reason: str) -> str:
    """The once-only key: the comment's own first-line head for `reason`.
    Counted on the card's thread, so the pair is `(card, reason)`."""
    if reason not in REASONS:
        raise ValueError(f"{reason!r} is not a promotion-wait reason: {', '.join(REASONS)}")
    return f"{OPENER}: {reason} —"


def _verdict(bodies) -> str | None:
    """The card's one verdict, or None — two verdicts are none to act on."""
    try:
        return routing_verdict.verdict_on(bodies)
    except Exception:  # noqa: BLE001 — ConflictingVerdicts: not one to read
        return None


def admits_manual_hold(labels, bodies) -> bool:
    """Does a hold line let this held card go on through the gates?

    True only for a hold a person applied by hand — `needs-human` with no
    live stamp, `hold.reason_of` answering `manual` — on a card whose verdict
    is a person's (OPERATOR or WORKBENCH). Such a card is carried to
    Hand-work, the lane a person works from, which dispatches nothing. A
    FLEET card, a stamped hold, a card with no verdict or with two answer
    False, and the hold line stands as it did."""
    if hold.reason_of(labels, bodies) != "manual":
        return False
    verdict = _verdict(bodies)
    return verdict is not None and routing_verdict.is_person_verdict(verdict)


def blockers_terminal(card: dict) -> bool:
    """Is every `blocks` relation the candidates query returned terminal?
    Read off the relations in hand, never a second read. A card with no
    blocker at all answers True."""
    return all(state in prose_blockers.TERMINAL
               for state in prose_blockers.blocker_states(card).values())


def budget_reason(labels, bodies, epic_admits: bool) -> str | None:
    """Which reason a card held at the WIP budget exit is told, off the facts
    in hand: a hand-applied hold first, then an epic that does not admit the
    card, then the budget. None for a card under a stamped hold — its stamp
    already says why — and for a card the budget is not what waits on: one
    with no verdict, or one routed somewhere no run is dispatched, whose own
    refusal is said on the first pass with room."""
    reason = hold.reason_of(labels, bodies)
    if reason == "manual":
        return HELD
    if reason is not None:
        return None
    if not epic_admits:
        return EPIC_NOT_ACTIVE
    verdict = _verdict(bodies)
    if verdict is None or not routing_verdict.is_promotable(verdict):
        return None
    return WIP_CAP


def notice(reason: str, card: str, *, epic: str | None = None,
           epic_lane: str | None = None, active: int | None = None,
           cap: int | None = None, at: str | None = None,
           line: str | None = None, repo: str | None = None,
           named: str | None = None, sha: str | None = None,
           pull: int | None = None, merged: bool = False) -> str:
    """The comment for `reason`: its first line the contract's, then what the
    card waits on and what releases it, in plain words. `at` and `line` are
    `observe-after`'s: the time in PT and the card's line as written, quoted
    in parentheses as the dispatcher's own hold quotes it — a relative line
    carries em-dashes of its own. `observe-after-release` takes `line`,
    `epic` and `repo`, the repo whose build merge the line counts from.
    `waits-for-stable` takes `line`, `named` — the card the line names — and
    `sha`, that card's merge commit, None while it has not merged.
    `in-joined-pull` takes `pull`, the pull request's number, and `merged`.

    `observe-after` is said once per card, with the time read on the pass
    that said it. A relative line's time counts from the epic's newest build
    merge, so a build card merging after the comment moves the real time and
    the comment keeps the old one: the once-only key is the reason, not the
    time, and that is left as it is (DRE-9882). It cannot happen to a PROOF
    card, which every build card of its epic blocks, so all of them have
    merged before it is promotable; for an operator card the sweep's log line
    names the current time on every pass, and the promotion goes by that."""
    head = key(reason)
    label = f"`{hold.HOLD_LABEL}`"
    if reason == WIP_CAP:
        first = f"{card} is ready to build and waits for a free build slot."
        waits = (f"the fleet's work-in-progress cap — {active} of {cap} build "
                 "slots are taken.")
        releases = ("a build in flight finishing, which frees a slot. The next "
                    "sweep with room promotes it, Urgent cards first, then by "
                    "card number.")
    elif reason == HELD:
        first = (f"{card} is held by a {label} label a person applied by hand, "
                 "with no hold stamp.")
        waits = (f"that {label} label. Every blocker is finished, and the sweep "
                 "never moves a card a person has held.")
        releases = (f"a person removing the {label} label. The next sweep then "
                    "reads the card again.")
    elif reason == EPIC_NOT_ACTIVE:
        first = f"{card} waits on its epic {epic}, which is in {epic_lane}, not In Progress."
        waits = (f"epic {epic}'s approval. A child moves only once its epic is "
                 "In Progress.")
        releases = (f"epic {epic} moving to In Progress, its plan approved. The "
                    "next sweep then reads the card again.")
    elif reason == EPIC_GATE:
        first = f"{card} waits on its epic {epic}, which is not releasing its children."
        waits = (f"epic {epic}'s own blockers — an epic it is blocked by that "
                 "has not shipped, or a defect on the epic itself. The sweep "
                 "log's epic-gate line names which.")
        releases = (f"whatever holds epic {epic} clearing. The epic gate then "
                    "releases its children on the next sweep.")
    elif reason == OBSERVE_AFTER:
        first = f"{card} is ready, and its card says it can first be done after {at}."
        waits = (f"its own `Observe after:` line (`{line}`), which names {at}. "
                 "Until then nobody could act on it, so it stays in Queued "
                 "rather than standing in Hand-work.")
        releases = (f"the time itself. The first sweep at or after {at} "
                    "promotes it as usual.")
    elif reason == OBSERVE_AFTER_RELEASE:
        first = (f"{card} is ready, but the release its `Observe after:` line "
                 "counts from has not happened yet.")
        waits = (f"its own `Observe after:` line (`{line}`), which counts from "
                 f"the newest merge of epic {epic}'s build cards on {repo}. None "
                 "has merged there yet, so its time cannot have come, and it "
                 "stays in Queued rather than standing in Hand-work.")
        releases = (f"a build card of epic {epic} merging on {repo}. The next "
                    "sweep then reads the time, and says it here if it is still "
                    "ahead. If the epic's builds ship on another repo, their merges "
                    "never count here: a person rewrites the line with an "
                    "absolute time, `Observe after: <YYYY-MM-DD> <HH:MM> PT`.")
    elif reason == WAITS_FOR_STABLE:
        first = (f"{card} is ready, and its card says it waits until "
                 f"bureau-pipeline's `stable` tag carries {named}'s merge.")
        state = (f"`stable` does not carry {named}'s merge {sha[:7]} yet" if sha
                 else f"{named} has not merged yet")
        waits = (f"its own `Waits for stable:` line (`{line}`): {state}. Until "
                 "then the change it needs is not live where this card's build "
                 "would call it, so it stays in Queued.")
        releases = (f"bureau-pipeline's `stable` tag moving to a commit that "
                    f"carries {named}'s merge. The first sweep after that "
                    "promotes it as usual.")
    elif reason == IN_JOINED_PULL:
        if merged:
            first = f"{card} was delivered by pull request #{pull}, which has merged."
            waits = ("nothing more. It isn't built again, and it is still open "
                     "because the merge didn't close it.")
            releases = ("a person checking the work and closing the card by hand. "
                        "If it still has to be built by itself, move it to Planning, and "
                        "it is built again from there.")
        else:
            first = (f"{card} is delivered by pull request #{pull}, which names it on "
                     "its `Batch closes:` line.")
            waits = f"pull request #{pull}. Until then this card isn't built by itself."
            releases = (f"#{pull} merging. In a project that isn't live yet, the merge "
                        "closes this card. In a live project, a person closes it by "
                        f"hand. If #{pull} closes without merging, or somebody takes "
                        "this card off that line, the next sweep builds it as usual.")
    else:  # EPIC_CAP_QUEUED — key() refused anything else above
        first = f"{card} waits on its epic {epic}, which the epic cap has queued in line."
        waits = (f"a place under the epic cap for epic {epic}, which waits its "
                 "turn in Green Light.")
        releases = (f"an epic ahead of it finishing, which starts epic {epic}. "
                    "Its children move on the next sweep after that.")
    return f"{head} {first}\n\nWhat it waits on: {waits}\nWhat releases it: {releases}"
