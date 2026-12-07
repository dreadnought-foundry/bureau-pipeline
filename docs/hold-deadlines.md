# Hold deadlines — when a hold is chased, when it is late, and the one alert that says so

The pipeline has three hold kinds that wait on something outside a run:
`proof-waiting`, `hand-work-overdue` and `unlanded-work-watchdog`. Each is a
`kind: hold` act in `config/pipeline-acts.json` with `cadence_s: null`, so
until DRE-7964 nothing said when one was overdue. They sat for weeks: the
weekly agent report DRE-7960 counted 2,126.8, 338.7 and 1,060.6 hours stood
still in one week.

Now one file declares a due date for each. `config/hold-deadlines.json` is
keyed by the hold's act tag, and `scripts/hold_deadline.py` is its one reader
and the one writer of the late-hold alert. This page is the human-readable
version of that file. DRE-7964 wired nothing into the sweep: the site cards
(DRE-7965, DRE-7966) call the module from the sweep, and DRE-7967 adds the
`proof-waiting` chase.

## The three words

- **The clock** starts at the moment the hold began — the time its site reads
  for it. Each row names that moment in one sentence (`clock`).
- **A chase** is what the pipeline tries first, before the hold is late
  (`chase`). It comes due `chase_after_hours` after the clock starts. Where the
  row's `chase_after_hours` is `null`, the chase is the site's own existing
  notice, on that notice's own clock, and the hold has no chase moment of its
  own.
- **A late hold** is one whose clock has run `due_hours` or more. A late hold
  is put on the console as one alert per repository and kind.

`phase(tag, started, now)` names where a hold stands: `late` from the due
date, `chase` from the chase moment when the row has one, and `waiting` before
either.

## The three rows

| Tag | Clock starts | Chase | Chase after | Due after | Reported by |
| -- | -- | -- | -- | -- | -- |
| `proof-waiting` | The earliest of the card's open `🔬 proof-waiting` holds that qualify — every one but a hold naming the CEO's press and a time-only hold whose time is still ahead. A time-only hold whose time has passed starts at the later of its post and its time. | One proof run on a `PROOF:` card in Hand-work whose event hold has stood `chase_after_hours` (DRE-7967). A record In Review waiting on an event is re-checked by the proof dispatcher's own 12-hour re-check instead (DRE-7951, epic DRE-7944), so the one hold is never run twice. | 24 hours | 72 hours | DRE-7965 |
| `hand-work-overdue` | When the card entered Hand-work, as the sweep's Hand-work alarm reads it. A `PROOF:` card with a qualifying `proof-waiting` hold is judged on that hold's clock instead, so it is never listed twice. | The sweep's own once-only `hand-work-overdue` alarm on the card, for the operator. | 24 hours — equal to `config/hand-work-age.json` `hours`, and checked equal | 72 hours | DRE-7965 |
| `unlanded-work-watchdog` | The newest commit on the branch no pull request has ever been opened for, the time the work-never-landed notice measures its idle minutes from. For a person's card with no branch at all, the `createdAt` of its work-never-landed `no branch` notice. | None of its own: the sweep's existing work-never-landed notice, on that notice's own clock. | `null` | 24 hours | DRE-7966 |

Each row also carries a `why`, the reason for its numbers.

## Where the sweep reads them (DRE-7965)

Two sites in `scripts/reconcile.py` keep their 24-hour `hand-work-overdue`
comment — that comment is the chase, and only its `Kind:` line's tail has
grown since (DRE-9295, below) — and each now hands `settle` its late list
once per pass, after its loop:

- **`proof-waiting`** — `alarm_held_proofs`, over this repo's `PROOF:` cards
  in every lane but Green Light: In Progress, In Review and Hand-work off the
  board read, and Queued off the read `promote_ready` already makes of that
  lane — so the pass runs after promotion, and spends no request on Queued.
  A pass whose Queued read was skipped is incomplete. `_proof_wait_clock` reads a card's open holds
  over its whole thread: the board read's comment window when it is the whole
  thread, at no request, and one paged read when it is not. A window that is
  not the whole thread is never judged on its own, and a read that fails
  leaves the card unjudged and the pass incomplete. Event waits count, and
  are the holds nothing else chases. Nothing reads the card's epic, so a
  proof under a closed epic is listed like any other.
- **`hand-work-overdue`** — judged by `flag_stranded`, over this repo's
  Hand-work cards that carry the alarm for their current entry, and settled
  by `_settle_hand_work` in its own phase after `promote_ready` (DRE-9727,
  below). An unreadable entry, an alarm that could not be posted, or a
  `PROOF:` card past the limit whose proof run could not be read, or whose
  holds could not be read, leaves the pass incomplete. A `PROOF:` card with a
  qualifying hold is left to `proof-waiting`, so no card is listed twice. A
  card whose hold the sweep stands down for (`held`) is skipped before it is
  judged, as the watchdog always skipped it — it is already in a person's
  queue — so it is never listed here and never makes the pass incomplete. A
  late card that has an alert of its own because it holds Queued work is
  left out of this list on a pass that read the Queued lane.

### The alarm says why a person is needed (DRE-9295)

Before DRE-9295 every alarm read `the operator's to look at`, whether the step
was a CEO decision, a production deploy or a repository variable the pipeline
could set itself. Now the alarm's second line, `Kind: <lead> — <detail>.`,
keeps its lead and its detail word for word and gains, before its closing
period, where its own group is placed in `config/hold-placements.json`
(`scripts/hold_placement.py`, DRE-9290):

    Kind: <lead> — <detail> — placed: <bucket>, <who>: <why>.

The group is the lead, the text `scripts/hold_waits.py` reads the hold into.
On an operator's card — the `_hand_work_age` alarm that is not a `PROOF:`
card's — it also gains, after that, where the card's step is placed, off the
group its newest `hyg-hand-step` class receipt in the comment window names
(`machine, kind deploy`, `person, kind person`, …):

    … — placed: operator, the operator: <why> — its step: operator, <the deploy row's why>.
    … — placed: operator, the operator: <why> — its step: pipeline, <the variable row's why>.
    … — placed: operator, the operator: <why> — its step: not classed yet.
    … — placed: operator, the operator: <why> — its step: not read.

`not classed yet` is said only off a whole window and a card wearing neither
class label. A card with no class receipt in view that wears
`hand-step:machine` or `hand-step:person`, or whose window is partial, reads
`not read`: its receipt may lie beyond the window, and an absence the alarm
could not see is never written as a state.

A `PROOF:` card is never classed, so its alarm carries no step clause: one
whose proof run is not in flight reads `placed: pipeline, …`, because the
proof dispatcher, not the operator, starts the run. The `why` sits inside the
line, so its own closing period is the line's. A group no row places writes
`placed: unplaced` (or `its step: unplaced`) and says so on stderr — never a
guessed reason. The first line does not change: it is the act's idempotency
key, and the line both sites find their own alarm by.

The class receipt says the same from its side: its evidence is the deciding
phrase and then `placed: <bucket>, <why>` for the group its cause names. The
cause, `<class>, kind <kind>`, does not change — it is the hygiene core's key
and the group `hold_waits.py` reads.

### A `proof-waiting` hold that lifts itself

The proof dispatcher (`scripts/proof_dispatch.py`, condition 4) judges two
kinds of `proof-waiting` hold as met, and lifts them with one
`🔬 proof-observed` of its own:

- **A time-only hold** — `— needs not-before=<T>` and nothing else — once
  `<T>` has passed (DRE-7228).
- **A card hold** — one whose needs half (the text after its last `— needs`)
  opens with one or more card ids, `DRE-<n>` joined by `, ` or `and` —
  once every card it names is Done (DRE-8593). Only the ids the needs half
  opens with are read; anything written after them is the writer's
  explanation and is not judged. A card Canceled or Duplicate closed without
  delivering, so it holds, and so does a card that cannot be read. A hold
  that names the CEO's press, a cause or history hold, the record's own hold,
  one of the dispatcher's own wordings, or `<DRE-n> shipped` (the re-arm's)
  is not a card hold.

A lift waits until every open hold on the card is one or the other, because
one note lifts them all. Every other hold stays with a person: a free-text
event hold keeps its one chase at `chase_after_hours`, and every hold that
stands keeps this row's late alert at `due_hours`. A card hold is not an
event hold, so it is never chased — it lifts itself instead.

A standing card in `config/hand-work-age.json` and a `hand-built` card are
listed by neither. An idle pass, a held board read and `promote_only` call
`settle` from neither.

## A Hand-work card that holds Queued work gets an alert of its own (DRE-9727)

On 2026-12-07, 38 of 67 Queued cards waited behind a Hand-work card, and the
fleet read 0 cards building. The 72-hour `hold-late:<repo>:hand-work-overdue`
summary names no card in its kind, so Alarm Repair skips it (`no card`) and it
reaches a person only as a row of the morning briefing. So a Hand-work card
that has stood past its 24-hour alarm and holds Queued work is put on the
console under its own card, and Alarm Repair works it.

**Where it is counted.** `flag_stranded` judges every Hand-work card through
`_hand_work_age` and keeps what it judged (`_hand_work_judged`, reset with the
board). `main` hands that to `_settle_hand_work` in its own phase,
`settle_hand_work`, after `promote_ready` and beside `alarm_held_proofs`,
with `_queued_cards` — promotion's whole read of `Queued` and `Backlog`, or
`None` when the lane was not read. The phase reads no lane of its own. It
runs on full sweeps only, and not when `flag_stranded` did not judge (off the
rail, a held board) or on an idle pass.

For each alarmed card — past the 24-hour alarm, carrying the alarm for its
current entry — the cards it holds are the cards of that read that are in
`Queued` (never `Backlog`), belong to this repo (`card_repo`, so the read's
team-wide Linear fallback is filtered too), and name it among their unmet
blockers (`prose_blockers.relation_blockers`). A Queued card whose relations
were not read to the end is counted on what was read, and the alert says the
count may be short.

**The alert.** `hold_deadline.settle_holds_queued` is its one writer:

- **Key:** `hand-work-holds-queued:<repo>:<CARD>`, so the door serves the
  alert with its card and the console needs no change. No fallback card.
- **Severity:** `WARN`.
- **Title:** `{card} holds {n} Queued card(s) in {repo} — waiting on a person since {since}`,
  one constant, `HOLDS_QUEUED_TITLE`; `holds_queued_count` reads `n` back
  out of a title.
- **Body:** one line per held card, by number, and, on a short relations
  read, `Some Queued cards' relations could not be read to the end on this pass, so this count may be short.`

On a pass that read the lane, a card with an alert of its own is left out of
the 72-hour summary, which keeps its key and wording and lists every late
hold without one — so no card is named twice.

**When it ends.** On a complete read — every Hand-work card judged and every
Queued card's relations read to the end — the open alerts of this kind are
read once through `bureau_read.open_alerts()`, and each one in this repo whose
card was not raised on this pass is resolved: its card left Hand-work, holds
no Queued card any more, or is one the sweep now stands down for (`held`) —
the watchdog skips a held card before it judges it, as `hand-work-overdue`
already does. A short read resolves nothing and asks
nothing; an open-alerts read that fails resolves nothing.

**When the Queued lane was not read** (`_queued_cards` is `None`: promotion
was skipped or its read failed), that is not the same fact as "nothing is
held", and one rule covers it: no per-card alert is raised, re-raised or
resolved, `open_alerts()` is not asked, and the 72-hour summary is settled
with `complete=False`, so it carries its short-read line and is not resolved
when its list is empty. It lists every late hold, because the pass cannot tell
which hold Queued work — a card whose own alert stands open from an earlier
pass may be named in both until the next pass that reads the lane.

**Each pass says so** in one line:

    hold-deadline: hand-work-holds-queued repo=<repo> queued=<read|unread> alerts=<card:n,… most held first, or none> complete=<yes|no> resolved=<cards|none>

**Alarm Repair.** `alarm_repair.decide` gives the alert its one attempt per
raise once it has stood 2 hours, about 26 hours after the card entered
Hand-work. `classes_of` names the class `hand-work-holds-queued`, and within a
pass those alerts come first, most Queued cards held first — a title whose
count cannot be read ranks as 0 — ahead of every other alert, oldest raise
first; the limit of 3 a pass is unchanged. The repair can do nothing new: for
a Hand-work card the usual outcome is `none`, a `🔩 alarm-repair: diagnosed`
receipt on the card. The per-repo summary still has no card and is still
skipped. The 24-hour `🚨 hand-work-overdue:` comment is unchanged.

## Where the sweep reads `unlanded-work-watchdog` (DRE-7966)

`flag_unlanded_work` keeps its two `🚨 unlanded-work-watchdog` comments —
once per branch, once per no-branch card, and those are the chase — and hands
`settle` one late list per pass, after both halves. Since DRE-9273 each
comment names, in one line, what its re-test found, and a later pass answers
a standing one once under `unlanded-cleared` when the pull request or branch
it asked for appears. Neither changes this list:

- **A branch** the watchdog would report — commits ahead of the default, no
  pull request ever opened, its card not finished and not in a promoted lane
  — is late once its last commit is `due_hours` old, and waits on
  `a pull request from <branch>`. It is judged before the "already posted"
  check, so a branch reported weeks ago is still listed. A proof's record
  branch, `agent/DRE-<n>-proof-record`, is never reported and never listed
  (DRE-8438): the proof dispatcher owns it, and the card's own
  `🔬 proof-waiting` hold is the clock that judges the wait.
- **A person's card with no branch and no pull request** that carries its
  `no branch` notice is late once that notice's `createdAt` is `due_hours`
  old — never `updatedAt`, which any comment moves — and waits on
  `a branch and a pull request`. The time is read off the board read's
  comment window when that is the whole thread, and off one whole-thread read
  otherwise. It is judged before the watchdog's idle gate, so a fresh comment
  holds back the notice but never the late list. A standing card in
  `config/hand-work-age.json` is never listed.

The pass is incomplete when a branch's pull-request or compare read answered
nothing or could not be parsed, its card's lane read failed, a card's
whole-thread read failed, or a branch's or card's evaluation raised. An
unreadable or rate-limited pull-request or branch listing, and a held board,
call `settle` not at all.

## The alert

A late hold is put on the console through the existing notice door,
`scripts/pipeline_notice.py` — never a Linear card, and never a new act. The
raise is handed no fallback card, so a door that cannot be reached files
nothing: the outcome is `lost`, and the next pass raises again.

- **Key:** `hold-late:<repo>:<tag>` — one alert per repository and hold kind.
- **Severity:** `WARN`.
- **Title:** `{n} {tag} hold(s) past their due date in {repo}` — for two
  `proof-waiting` holds in agent-bureau,
  `2 proof-waiting hold(s) past their due date in agent-bureau`.
- **Body:** one line per late hold, the oldest clock first, each naming the
  card, since when (PT), its due date (PT), the hours it is late and what it
  waits on. When the read was not complete, one more last line:
  `Some holds of this kind could not be read on this pass, so this list may be short.`

`settle(tag, repo, late, complete=…, now=…)` is the one writer of that key.
It does one of three things:

| Late holds | Complete read | What `settle` does | Outcome |
| -- | -- | -- | -- |
| one or more | yes or no | Raises the alert — a hold that was read late is late. | the door's word: `raised`, `repeat`, `escalated`, or `lost` |
| none | yes | Resolves the key, with no recovery text. | `resolved` or `not-open`, or `resolve-refused` |
| none | no | Calls the door not at all — no raise and no resolve. | `unread` |

It never raises an exception out of a door failure.

### What a complete read is

`complete` is true only when the site judged every hold of its kind it is
responsible for on that pass. Any item the site skipped because something
about it could not be read — a per-card or per-branch read that failed, was
rate-limited or answered nothing usable, a time that could not be read, or a
per-item exception the site caught into `_write_failures` — makes `complete`
false for that pass. Each site card names its own items.

A pass whose whole read did not happen — the board read held or idle,
`promote_only`, or the site's top-level listing unreadable — does not call
`settle` at all.

**Why an incomplete pass with nothing late never resolves the alert.** The
holds it could not read may be exactly the late ones. Resolving on such a pass
would clear an alert that is still true and raise it again on the next
complete pass, so the alert would flicker with every unreadable card. So it
stays as the last complete pass left it, until a complete pass finds nothing
late. An incomplete pass that does find late holds still raises, with the
last line saying the list may be short.

### What a repeat refreshes

Every sweep pass that finds anything late raises again. The console keeps one
alert per key, so a raise while it is open comes back `repeat` (or
`escalated`, the door's own word) and refreshes the text without delivering it
again (`docs/switches.md`). `settle` builds the title and body afresh from that
pass's list every time, so the alert always shows the newest count and list.
Nothing else differs on a repeat.

## The `hold-deadline:` line

Each `settle` call prints exactly one line, under the tag `hold-deadline:`,
for a person reading the sweep's log:

    hold-deadline: <tag> repo=<repo> late=<n> cards=<comma-separated ids, or none> complete=<yes|no> outcome=<outcome>

The door's own `pipeline-notice:` line, which `config/proof-reach.json`
already declares, is the line a proof reads.

## How this differs from the `needs-human` holds

`docs/holds.md` lists the `needs-human` holds: a label on a card that makes
the sweep, the fix loop, the medic and limit recovery leave it alone until a
named lift takes it off, and each row there says what lifts it. The holds here
are not that label. Each is a `kind: hold` act — a receipt or alarm on a card
or branch saying it waits on something outside a run — and this file says only
how long that wait may run before the console calls it late. Nothing here
applies, reads or lifts `needs-human`, and a late alert lifts no hold.

## The check

    python3 scripts/hold_deadline.py check

It exits 1, naming each problem, when the file names a tag that is not a
`kind: hold` act's tag in `config/pipeline-acts.json` (or a hold that is not
one of the three), misses one of the three tags, carries a number that is not
positive, puts `chase_after_hours` at or past `due_hours`, is missing a
sentence, or carries a `hand-work-overdue` `chase_after_hours` that differs
from `config/hand-work-age.json` `hours`. It only reads
`config/pipeline-acts.json`: the three hold rows there keep `cadence_s: null`,
because a number there renders as overdue in the console and must be declared
in agent-bureau first (`docs/pipeline-acts.md`).

CI runs it through the unit suite: `tests/test_hold_deadline.py` runs `check`
against the shipped files and asserts it passes, the way
`tests/test_notice_writers.py` runs `scripts/notice_writers.py check`.
