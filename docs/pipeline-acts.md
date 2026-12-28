# The act registry — and how a new act ships

`config/pipeline-acts.json` declares every autonomous act the pipeline can
take: a refusal, a recovery, a hold or a progress act, and per act its tag,
its kind, the state it leaves the work in, the next actor, what it discharges,
the workflow expected to act on it, and its cadence — how long its work may go
quiet before it reads as stuck (DRE-3298). It is read and written through one
module, `scripts/pipeline_act.py`. That much is DRE-2825, and
`config/README.md` carries the shape.

This page is about the one thing the registry does not say about itself: it
has a reader in **another repository**, and adding a row here changes that
reader's world.

## The sequencing rule: console first, pipeline second

**A new act ships CONSOLE-FIRST.** In order:

1. Open a PR on `dreadnought-foundry/agent-bureau` that teaches
   `console/backend/receipts.py` the new tag with its kind — one line in
   `ACTS`. Merge it.
2. Then open the bureau-pipeline PR that adds the act to
   `config/pipeline-acts.json` and emits its receipt.

**The pipeline PR cannot merge ahead of the console one**, and that is not a
convention anybody has to remember: the `act registry consumers` job in
`.github/workflows/tests.yml` runs `scripts/check_act_consumers.py`, which
reads the console's `ACTS` out of agent-bureau's default branch and fails when
this repo declares an act it does not carry. The failure names the act and the
one line that fixes it.

That job asks the console **only on a run whose changed files include
`config/pipeline-acts.json`**, and skips its steps otherwise. The scoping is
load-bearing, not an optimisation: this job has no path filter, the merge gate
treats any `failure` on the head sha as "wait", and a cross-repo token mint can
fail transiently. Ungated, one blip would hold every open pull request in
bureau-pipeline hostage — the same shape as the two agent-bureau incidents
below, moved one repository upstream. If the changed-file list itself cannot be
read the job asks the console anyway: the gate fails closed, never open.

The order cannot be the other way round, and the asymmetry is the point. The
console learning a tag the pipeline has not declared yet costs nothing — no
receipt carries it, so nothing reads it. The pipeline declaring a tag the
console has not learned costs **every open pull request in agent-bureau**.

### …and the same rule for the NUMBER on the row (DRE-3389)

Since a row carries a `cadence_s`, knowing the act is not enough: the console
renders that number as a claim about a specific piece of work. The three
`progress` acts — `build-heartbeat`, `review-run`, `merge-gate-watch` — take
cadences DRE-3388 **measured** against live Actions runs on 2026-09-08 and
declared in `console/backend/receipts.py` first. This repo copies them; it does
not choose them, and each row's `why` carries the measurement so no round number
stands here without one.

`scripts/check_act_consumers.py cadences` reads the number out of **both** files
and fails on any difference. It runs in the same `act registry consumers` job,
off `tests/test_pipeline_acts_consumers.py`, so a skip is red there like every
other question that job asks. A *difference* always fails; an act whose number
the reader cannot place in the console is reported and fatal only for a
`progress` act, because the console owns its own literal and a refactor there
must not turn red here.

Console-first covers this too: measure and declare in the console, then copy.
Whoever builds second otherwise has to invent a number twice.

### The six RELEASE acts (DRE-3521)

A release is the most consequential thing the pipeline does, and until DRE-3521
the registry had nothing to say about one — so the console's release row had no
declared cadence to read for any stage of a train run. The six below are one
`progress` act per stage of `CI green → cut → build → roll out → verify → live`
(DRE-3336), and like the three above they were declared in the console FIRST
(DRE-3518, agent-bureau PR #2422) and copied here. This repo did not choose a
single one of the numbers.

| stage | act | tag | `cadence_s` | read off |
| -- | -- | -- | -- | -- |
| CI green | `release-ci-green` | `release-ci-green-observed` | 600 | the `plan` job's `timeout-minutes: 10` |
| cut | `release-cut` | `release-cut-observed` | 3600 | the `release` job's `timeout-minutes: 60` |
| build | `release-build` | `release-build-observed` | 1440 | the migration wait ceiling plus image resolution |
| roll out | `release-roll-out` | `release-roll-out-observed` | 600 | the surface's `ROLLOUT_TIMEOUT` |
| verify | `release-verify` | `release-verify-observed` | 3600 | the `release` job's `timeout-minutes: 60` |
| live | `release-live` | `release-live-observed` | `null` | nothing follows a landed release |

**Nothing in this repository emits any of them, and nothing will** — every row
declares `adopted: false`. The train relays the surface script's lines as they
come: `scripts/release_train.py`, `run_surface`, shows each one while the
script runs (DRE-13770). They are the script's own words, and none of them says
which stage began or ended, so the run's own log carries no per-stage
timestamps at all. The stages are recorded instead by the caller's surface
script, as a GitHub deployment status per stage (agent-bureau DRE-3519), and
the console reads them from there. The rows exist so that the console has a
declared bound to compare the age of each of those marks against, rather than a
number typed into a component.

Their `emits` anchors follow from the same fact. `CI green` and `cut` are what
the train itself decides, so they anchor in `.github/workflows/release-train.yml`;
`build`, `roll out`, `verify` and `live` are what a surface script owes, so they
anchor on the four numbered items of the surface contract in
`standards/release-train.md`, which is where this repo declares what happens at
each of those stages. Deliberately **not** `scripts/release_train.py`: the
binding check reads every `*_TAG` constant out of a `.py` file a row points at
and demands a registry row for each one.

## The rows, and what a row is not — `🔬 proof-waiting` (DRE-3275)

The newest row is the clearest example of the distinction the registry keeps,
so it is written out here rather than only in the JSON:

| Field | Value |
| -- | -- |
| tag | `proof-waiting` |
| act name | `proof-observation-pending` |
| kind · state · next actor | `hold` · `held` · `operator` |
| discharges | nothing — a hold starts an obligation, it does not end one |
| emitted by | `scripts/linear_ops.py`, `proof_waiting_line()` |

A proof card answers *did it work* — the mechanism observed against real state
— and some proofs cannot start: DRE-3135 needed a failing agent pull request in
a console repo to EXIST before anyone could watch the pipeline handle one. That
hold was typed by hand on 2026-09-06 as ordinary prose, and nothing read it.
Now it is one command, composed through the one receipt writer so the `📎`
trailer rides along and the console renders `Waiting for proof — <reason>`:

    python3 scripts/linear_ops.py proof-waiting DRE-N \
      "a failing agent PR in a console repo" \
      "one open agent/* PR with a red check"
    python3 scripts/linear_ops.py proof-observed DRE-N \
      "the fix loop picked it up at 09:20 PT"

The grammar, verbatim, is
`🔬 proof-waiting: <what is still to be observed> — needs <what would let it be
observed>` and `🔬 proof-observed: <what was observed, with PT time>`.

**`🔬 proof-observed` is deliberately NOT a row.** It is the discharge record —
a plain comment, the same shape a critic verdict has against a re-dispatch. The
only trailer it could carry is the hold's own live key, so composing it would
leave the next reader finding a fresh hold exactly where the observation is; it
is declared `not-an-act` in the registry's `unconverted` block instead, with
that reason, where the debt is countable.

**The colon is part of the mark** (DRE-7743). A comment opening
`🔬 proof-observed` with anything else after it — DRE-5407's opened
`🔬 proof-observed —` on 2026-10-18 and its card was named held for two days —
discharges nothing, and the proof dispatcher answers it once on the card:
`🔬 proof-note-unread: the note of <PT> “<its first line>” discharged nothing —`
and why (`proof_record.unread_reply`). The mark is never loosened to read the
dash; the reply is found again by its whole first line, so no pass posts it
twice. It is declared `not-an-act` in the `unconverted` block, for the same
reason as the discharge record.

Both commands refuse an empty half, and refuse a text containing `budget
exhausted` or `holding for a human` — the console's `enrich.HOLD_MARKERS` reads
either phrase as a fix-budget hold, and the card would render as the wrong kind
of stuck on a surface nobody would think to check.

**A hold that waits only for a time** (DRE-7228) is written with
`proof-waiting-until`, and that is the form to use for one — a day of jobs
counted from a live-at time, a morning's scheduled run:

    python3 scripts/linear_ops.py proof-waiting-until DRE-N \
      "the day of jobs on the pinned machine family" "2026-10-12T14:33-07:00"

It posts the same hold through `proof-waiting`, so the trailer and the
console's `Waiting for proof — <reason>` are unchanged, with the `needs` half
written by the command and never by the caller:
`🔬 proof-waiting: <what is still to be observed> — needs not-before=<ISO time
with offset>`. It refuses a time that does not parse with
`datetime.fromisoformat`, a time with no UTC offset, and an observed half naming
`the CEO's press`, and posts nothing. A hold whose `needs` half is that one
clause and nothing else is **time-only** (`proof_record.time_only`): once every
open hold on a `Hand-work` PROOF card is time-only and every time has passed, the
proof dispatcher posts one `🔬 proof-observed` quoting each time and the card
goes on to its first run on the same pass. A clause beside other words, a hold
naming the CEO's press, and a date in prose are held exactly as before — nothing
reads a date out of prose — and a time hold beside any other open hold is never
lifted by time, because one `🔬 proof-observed` would lift that hold too.

**The dispatcher writes and lifts the same hold on the re-run branch too**
(DRE-7316). A record row waiting for an event that happens at or by a known
time carries the clause in square brackets right after the event — `Not
observed. waiting for <the event> [not-before=<ISO time with offset>]: <what
it would show>` (`proof_record.row_not_before`). When every waiting row of a
record the critic sent back, or the gate declined, is stamped, the hold the
dispatcher posts for it reads `— needs not-before=<the latest row time>` and
nothing else, so it is time-only; one prose waiting row among them and the hold
is written as before, for a person. On the re-run branch the same rule as the
first run's is read over every open hold, before the cause park's holds are
dropped: every one time-only and every time passed, and the dispatcher posts
the one `🔬 proof-observed` and dispatches a **timed re-run** on that pass;
before its time the refusal adds `— lifts at <PT>`; beside any other open hold
nothing is lifted and the line names the hold that still holds. A timed re-run's
count is `timed re-run <n> of 2`, so it never spends the two re-runs counted off
`re-run`. It has its own two per record pull request; after them, one hold for
the operator and never a third.

**Every waiting hold lifts itself** (DRE-7951). A waiting row nobody stamped —
a prose event, or the operator's press — is read as stamped 12 hours after the
pass that posts the hold, so that hold is time-only too, and a prose waiting
hold posted before this lifts itself 12 hours after its post. When the rows a
lift read were not all stamped, the run is a `re-check` — one per record head,
spending neither budget — and the second timed re-run says it is the last.
Re-checks have their own three per record pull request, across every head;
after them, one hold for the operator, which the sweep alarms on, and never a
fourth.

## The row whose NUMBERS are data — `🚨 fleet-reviewer-outage` (DRE-3433)

| Field | Value |
| -- | -- |
| tag | `fleet-reviewer-outage` |
| act name | `reviewer-outage-fleet-wide` |
| kind · state · next actor | `hold` · `escalated` · `operator` |
| discharges | nothing — a hold starts an obligation, it does not end one |
| emitted by | `scripts/reviewer_down.py`, `outage_receipt()` |
| threshold | `{"window_s": 1800, "consecutive": 3, "repos": 2}` |

On 2026-09-08, 15:19–16:27 PT, every critic run in the fleet died in about
thirteen seconds with `Claude Code native binary not found` (DRE-3416).
**Per-run detection worked** — each pull request got the neutral could-not-run
receipt — and nothing aggregated it, so seven runs across two repositories
failed identically and no surface anywhere said the reviewer was down. This act
is that missing sentence, said once — as one card in a human queue lane until
DRE-7455, and as one console alert since.

Two things about the row are worth reading before the next one is written.

**`kind` is `hold`, and the epic asked for `alert`.** The kind vocabulary is
closed — `refusal` / `recovery` / `hold` / `progress` — and the console mirrors
it, so a fifth kind is a cross-repo change, not a word. What the act actually
does is the hold definition verbatim: the pipeline stopped and handed the work
to a person. That it is the fleet-wide alarm is said in `means` and `why`,
which is where a reader looks for it.

**`state` is `escalated`, which no other hold here declares.** Every other hold
leaves the work where it was and lives entirely in its receipt; this one handed
the outage to a person — as a card in a human queue lane until DRE-7455, and as
a CRITICAL console alert since — and that hand-off is the whole deliverable.

**The threshold is DATA on the row** — `window_s`, `consecutive` and `repos`,
plus a `threshold_why` saying where each came from — read through
`reviewer_down.threshold_from_registry()`. The registry tolerates extra keys,
and putting the numbers here is what lets an operator retune the alarm by
editing a file they can read instead of a comparison buried in a decision.

**Who posts it (DRE-3435) — nobody, since DRE-7455.** The row's `emits`
anchor points at the decision module, because that is where the receipt body
is composed. Its writer was the reconcile sweep's
`report_fleet_reviewer_outage()` backstop, which filed one `Triage` card,
appended to it, retitled it and closed it, receipting each write through this
act. DRE-7455 made the outage a console alert instead, and the receipt is no
longer posted anywhere — `check_act_receipts.pending_acts()` now reads this
act as one nothing posts, which lifts by itself if a poster spells it again.

The backstop still runs on full sweeps only, immediately after
`recover_crashed_reviews` — that one re-dispatching per head, this one counting
across the fleet. Since DRE-10708 they no longer read one listing: the recovery
reads every open pull request (`_every_open_pr`) so an older head is never
missed, and the memoised newest 30 (`_open_pr_listing`) are the backstop's. To clear
the alert it may also read the pull requests closed or merged since the last
crash, when no open one holds a verdict after it (DRE-9867). When the
threshold is met it raises the alert `reviewer_outage:fleet` at CRITICAL
through `scripts/pipeline_notice.py`, with the title and body
`reviewer_down.py` composes: the first crashed run (the head's own failed
review workflow run, or "no run found" when none can be read — never a check
run's `details_url`), the three suspects and the run list. Every sweep that
finds the outage raises the key again; the console keeps one alert per key,
so that is a repeat and nothing is delivered twice. A sweep that sees no
could-not-run inside the window resolves the key with the all-clear copy —
`Reviewer back — reviews are running again`, and the sweep's own time in PT —
so the CEO, emailed when it went down, is emailed when it clears. A sweep that
still sees a crash in the window but not the threshold does neither, because
another repository's sweep may still be raising. A repository whose newest
crash already has a later verdict there does not count toward the
two-repository rule, so the alarm stays quiet when the reviewer is back before
it is raised. A review cut off because the console renewed its Claude token
while it ran is not counted at all (DRE-9865): its notice carries
`reviewer_down.RENEWED_MID_REVIEW_LINE` on a line of its own, and only a token
proven to have worked in that run gets the line, so a token that fails every
review on its first call is still counted. The medic's card note about the
same review is not counted either (DRE-10862): the review's red-line step
prints the same line into its log, the medic reads it there and posts
`reviewer_environment.renewed_mid_review_note` in place of the evidence note
or the rate-limit line, and the witness skips a note carrying the line below
its first line. Notes written before that change still count. When the console door cannot take the raise, the client files
the card the sweep used to file — its title, CREATED in `Triage`, `repo:<slug>`
and `no-code` with no `agent:*` role, so it never passes through `Planning`
(DRE-5292) — and a person closes that card.

## The row that stops a WRITE from shouting — `🛑 fix-agent-absent` (DRE-4378)

| Field | Value |
| -- | -- |
| tag | `fix-agent-absent` |
| act name | `repo-has-no-fix-agent` |
| kind · state · next actor | `hold` · `unchanged` · `operator` |
| discharges | nothing — a hold starts an obligation, it does not end one |
| emitted by | `scripts/reconcile.py`, `fix_agent_absent_hold()` |

DRE-2525 taught the sweep's busy-guard that a workflow ABSENT from a repo is
not an unreadable one, and deliberately left the five places that START the fix
agent loud: "a repo with no fix agent and a stuck pull request is a real
problem and must not be swallowed by this quieting." Right about the problem,
wrong about the channel. bureau-harness #2255 held one blocking review in the
sandbox that has no `agent-fix.yml` by design; every fifteen-minute sweep ran
`gh workflow run agent-fix.yml`, GitHub answered `HTTP 404`, the sweep recorded
a write failure and exited 1 — about 75 consecutive failed runs and 75 emails
to the CEO over 18 hours on 2026-09-18/19, for one pull request, and none of
them addressed to anyone who could act.

**The act is what makes the sweep green without making it silent.** A log line
alone would hand this case to nobody: `verdict-left-behind` covers a verdict
bound to an OLDER commit, which is a different fault. So the pull request gets
this hold, in plain English, once per (pull request, head sha) — the body
carries the tag beside the head sha and `reconcile._worker_receipt_count`
counts the pair, the same idempotency every other reconcile receipt uses.

**`state` is `unchanged`, like `verdict-left-behind` and unlike
`proof-observation-pending`.** Nothing is labelled, nothing is moved: the hold
lives entirely in the receipt, and the pull request stays exactly where it was.

**It fires only on a PROVED absence.** The repo's `.github/workflows` listing
has to have been read and parsed and not contain the fix stub. An unreadable or
empty listing proves nothing, so the dispatch is attempted and its failure is
still loud — the DRE-2525 line, unmoved. The listing is read at most once per
sweep (`reconcile._workflows_listing`), shared by all six dispatch sites and
the busy-guard.

## The row that records a roll-up's split — `🧩 roll-up-split` (DRE-4717)

| Field | Value |
| -- | -- |
| tag | `roll-up-split` |
| act name | `roll-up-activated` |
| kind · state · next actor | `progress` · `unchanged` · `plan.yml` |
| discharges | nothing |
| cadence | `null` — each child's planner run and then the CEO's green light on it, which no workflow times |
| emitted by | `scripts/epic_split.py`, `activate()` |

A card too big for one epic is a roll-up: the planner splits it into child
epics under itself, and each child is planned and green-lit on its own
(`standards/card-quality.md`). `python3 scripts/epic_split.py check` refuses a
split that is not one. `activate` then posts this receipt ONCE on the parent,
naming every child in `blockedBy` order with its slice's first sentence, what
blocks it, and whether it is sent to Planning or waits in Queued. After that
it sends to Planning each child still in the queue that no open sibling blocks,
where the relay starts that child's planner run, and moves the parent to
In Progress, where the sweep's ordinary epic close finds it. Meanwhile, a
child blocked by an open sibling waits in Queued for the sweep's auto-advance
(DRE-6591): the seam rule plans it only on what that sibling built, so it is
carried on to its planner run once no sibling it waits on still holds it. A
sibling already Done, Canceled or Duplicate holds nothing, and since DRE-7831
neither does a sibling built out with only its proof left open: its planner
reads that proof's record as it plans.

**It is a `progress` act whose tag IS a live key**, and that is the one way it
differs from the heartbeats above. Nothing is held and nothing is repaired: the
planning goes on, one run per child. But the receipt is posted once per parent,
and a retried planning run must post nothing twice. So `epic_split.py` counts
the tag on the parent before it posts, and the row declares `adopted: true`
because the code emits the tag. It declares a `null` cadence and is listed
beside `release-live` as a terminal progress act in `tests/test_act_cadence.py`.

It ships console-first like every other row. The console's `ACTS` has to carry
`roll-up-split` before this row can merge.

## The hygiene agent's fifteen rows — `🧹 hyg-*` (DRE-5368)

| Act name | Tag | Kind | Next actor |
| -- | -- | -- | -- |
| `hygiene-gate-redispatch` | `hyg-gate-redispatched` | recovery | `merge-gate.yml` |
| `hygiene-branch-refresh` | `hyg-branch-refreshed` | recovery | `merge-gate.yml` |
| `hygiene-check-rerun` | `hyg-check-rerun` | recovery | `merge-gate.yml` |
| `hygiene-decision-needed` | `hyg-decision-needed` | hold | `operator` |
| `hygiene-pr-close` | `hyg-pr-closed` | recovery | `operator` |
| `hygiene-resend-to-planning` | `hyg-resent-to-planning` | recovery | `plan.yml` |
| `hygiene-card-close` | `hyg-card-closed` | recovery | `operator` |
| `hygiene-proof-close` | `hyg-proof-closed` | recovery | `operator` |
| `hygiene-triage-return` | `hyg-triage-returned` | recovery | `plan.yml` |
| `hygiene-review-move` | `hyg-moved-to-review` | recovery | `reconcile.py` |
| `hygiene-card-cancel` | `hyg-card-canceled` | recovery | `operator` |
| `hygiene-cause-name` | `hyg-cause-named` | hold | `operator` |
| `hygiene-hold-clear` | `hyg-hold-cleared` | recovery | `reconcile.py` |
| `hygiene-triage-alarm` | `hyg-triage-aged` | hold | `operator` |
| `hygiene-blocker-owner-notice` | `hyg-blocker-owner` | hold | `operator` |
| `hygiene-hand-step-class` | `hyg-hand-step` | hold | `operator` |
| `hygiene-hold-end` | `hyg-hold-ended` | recovery | `reconcile.py` |

The hourly hygiene pass (`scripts/hygiene.py`) clears the mechanical rows a
person clears by hand today. Every row is emitted from that one file, whose
table of tags is each row's anchor, and every receipt opens
`🧹 hygiene: <tag> — <cause> · <HH:MM PT>`, names its evidence, and ends in the
trailer. A notice that lists what it found — the blocker-owner lane's
(DRE-8648) — carries those lines behind one blank line after the evidence,
and they are composed by the same `hygiene.receipt`. **Which** act a pass takes is decided by a lane module
(`scripts/hygiene_<lane>.py`, a sibling card each); the core composes and posts
all seventeen through one seam, which is why `tests/test_check_act_receipts.py`
counts a site composing a computed act name as composing the acts its own file
declares.

Every row declares a `null` cadence and none is `dispatched`: what follows a
gate re-dispatch is the gate's own run, timed by its own acts, and every other
row hands the work to a person, the planner or the sweep. The kinds are copied
from the console's `ACTS` (agent-bureau PR #3023, DRE-5367) — five holds and
twelve recoveries — so they agree tag by tag. The idempotency key is the pair (tag,
cause), applied by the core's write seam and never restated by a lane.

`hygiene-triage-alarm` has two bounds. A card a planning exit parked in Triage
alarms once its wait reaches `HYGIENE_TRIAGE_ALARM_HOURS` (default 8). A card
whose one automatic repair (`scripts/triage_repair.py`) is spent alarms once it
reaches `HYGIENE_TRIAGE_REPAIRED_ALARM_HOURS` (default 0, the first hourly pass
that sees it), held or not: it parked again after the repair, or the repair did
not finish, or it started two hours ago and recorded no outcome (DRE-7183). A
repair still running never alarms.

`hygiene-blocker-owner-notice` (`scripts/hygiene_blockers.py`, DRE-8648) is
said once on a card that has sat more than 48 hours in `Intake` or `Hand-work`
while a `blocks` relation names an open card. It names the card's owner — the
assignee, or the creator when nobody is assigned — by the Linear profile URL
the lane's own read returned, which Linear renders as a mention (DRE-9293),
with a `routed to: <name>` line in plain text; lists every open card it holds
up, directly and through chains of relations; and says the two ways on. A
`Hand-work` card's `routed to:` line ends with its step's placement, the
clause the `hand-work-overdue` alarm writes (`reconcile.step_clause`, DRE-9295)
read off pipeline-authored `hyg-hand-step` receipts only: ` — its step:
<bucket>, <why>` off the newest, ` — its step: not read` with none in view on a
card wearing its class label or whose comment window was cut short, or ` — its
step: not classed yet`. An owner who is not an active
person is mentioned by nobody: an `Intake` card reads `no owner to tell` and is
a left row in the summary too, and a `Hand-work` card is routed to its own
step with no left row. The first line, the cause `<card> in <lane> since
<YYYY-MM-DD>` and the evidence line are unchanged, so a card is told once per
stay. The board read covers `Intake` for it, and the guard still never writes
a card into that lane.

`hygiene-hand-step-class` (`scripts/hygiene_hand_step.py`, DRE-8650) marks
an operator step in `Hand-work` as one a machine could do or one a person
must: the label `hand-step:machine` or `hand-step:person`, and a receipt whose
cause is `<class>, kind <kind>` and whose evidence is the phrase of the card
that decided it, or `no machine kind matched`. The class is
`scripts/operator_step_kind.py` over the card's title and description, by the
phrases in `config/operator-step-kinds.json`. The description is read whole,
one read per card the lane classes, because the board read's copy is cut at
500 characters; a card whose read fails waits for the next pass and is never
classed from the cut text. It is said once per card — the
lane skips a card that already wears a class label — and it moves nothing and
dispatches nothing: the operator still does every step.

`hygiene-hold-end` (`scripts/hygiene_hold_end.py`, DRE-9294) ends a hold whose
wait is over, once: a `hyg-blocker-owner` notice for the card's current stay
in `Intake` or `Hand-work` whose every held-up card — read with
`hygiene_blockers.read_cards`, never off the board — is closed, or a `PROOF:`
card's pipeline-authored `hand-work-overdue` alarm in `Hand-work` followed by a
pipeline-authored `🔬 proof-run:` receipt. The receipt names each held-up card
and its state, or quotes the proof-run receipt's first line, and carries one
`wait ended:` line naming the hold by `hold_placement.END_WORDS`, never by its
tag, so `scripts/hold_waits.py` stops listing it. Its cause names the card, the
hold and the hold's receipt time, so the (tag, cause) key ends each hold once.
It writes only that comment. A hold it cannot decide — a held-up card the read
did not answer, or a viewer that cannot be read — gets nothing on the card and
is a left row in the summary, read again every pass until the read answers.

The hourly **summary** the pass posts to its standing card is not one of these:
it is a report about the pass, declared `not-an-act` in the `unconverted`
block.

## The row that starts a proof — `🔬 proof-run` (DRE-5926)

| Field | Value |
| -- | -- |
| tag | `proof-run` |
| act name | `proof-run-dispatched` |
| kind · state · next actor | `recovery` · `dispatched` · `proof-task.yml` |
| discharges | nothing |
| cadence | `7200` — `proof-task.yml`'s proof job, `timeout-minutes: 120` |
| emitted by | `scripts/proof_dispatch.py`, at the `pipeline_act.receipt("proof-run-dispatched", …)` call |

A PROOF card routes OPERATOR and waits in `Hand-work`, a lane the sweep's nudge
loop never reads, so every finished epic's proof waited for a person to start
it — on 2026-10-05, thirteen of the seventeen epics counted against the epic cap.
The `Dispatch proof runs` step of `reconcile.yml` runs right after `Sweep`,
whether `Sweep` passed or failed (DRE-8000), on
full passes only and only in a repo that carries a proof-run stub
(`self-proof-task.yml` or `proof-task.yml`), and starts one proof run a pass
when the card's eight conditions hold: a `PROOF:` card of this repo in
`Hand-work`, its epic `In Progress`, its blockers terminal, no hold standing,
nobody else on it and no run alive, a dispatch left in its budget of two,
the release carrying its siblings' merges live, and the time its
`Observe after:` line names, if it carries one, passed — before it the card
is held once on that time and the hold lifts itself (DRE-8439). A card in `Green Light` whose
park named the CEO's press is dispatched once per signed answer of his. A card
in `In Review` whose record pull request the critic sent back
(`REQUEST_CHANGES` at the head) is dispatched again to amend the record, when no
receipt is newer than that verdict or the newer one's run reads `dead` or
`never-started` — at most twice per pull request, then held with
`🔬 proof-waiting` for an operator (DRE-5931). A newer run that reads
`finished` while the verdict still stands at the head is held the same way at
once, since it amended nothing the critic could read. A record the critic
approved and the merge gate then declined at the same head (`⏸️ Merge gate:
declined @<head> — proof record not proven: …`) is dispatched again the same
way, `re-run after the gate's decline at <sha7>`, reading the unmet rows off the
record at the head and never off the note (DRE-6488). The two triggers share
two re-runs per record pull request, then one more per re-arm event, and never
another without one; after the two with no event, or after a re-run that
finished with the decline still at the head, one `🔬 proof-waiting` hold for
an operator. The re-arm events are two, and only two (DRE-7740): every named
fix is Done, merged and live — the set re-arms once — or the operator posts a
new `🔬 proof-observed` after the card's newest receipt, never one the
pipeline wrote itself. A named fix is a card an unmet row names by
`fix: DRE-<n>`, or a card related to the proof as blocking it after its
newest receipt (DRE-8156); a fix labelled for another repo in
`config/repo-map.json` is read in that repo — its pull request and its
release there, with the sweep's organization-wide read-only token,
`GH_SIBLING_READ_TOKEN` (DRE-9468), and a repo that token cannot see, or no
such token at all, reads as unread, never as `not merged` — `cannot see` only
on a 404, any other refused read in GitHub's own words. When neither names a fix — and the relations were read, each
with its time, against receipts that all carry theirs — the budget's hold ends `— the record
at <sha7> names no fix`, and while nothing follows that hold, no blocker is
related after it and the record stays at that head, the card is named on its
line every pass and never read, so it spends none of the pass's candidate
reads (DRE-7787). A record
whose unmet rows are all `Not met. history: …` rows (or cause rows) is held for
the operator's decision at once and never re-run. A row whose Result reads `Not observed. waiting for <the
event>` — and nothing else — is waiting on something no one on the card has to
cause: on either trigger, beside any other unmet row, the card is held with
`🔬 proof-waiting: <the waiting criteria> — needs not-before=<T>` instead of a
re-run (DRE-6488, and for the critic's trigger DRE-6814), and the dispatcher
lifts it itself once `<T>` passes — a person's `proof-observed` before then
lifts it sooner. `<T>` is the latest of the rows' stamps, a stamped row
carrying `[not-before=<T>]` (DRE-7316) and a row nobody stamped — a prose
event, or the operator's press — read as stamped 12 hours after the pass that
posts the hold (DRE-7951). Once lifted, stamped rows get a timed re-run, and
rows not all stamped get one `re-check` per record head, which spends neither
budget — three per record pull request, then one hold for the operator. A record the gate declined
whose unmet rows are all gaps — a cause word (DRE-6607) or a history row
(DRE-7740) — is never re-run at that head, since a re-run would read the same
thing, and is left to the gate (DRE-7953): it merges on its approval and its
PROOF closes with one fix card (DRE-7952), so the dispatcher posts no hold and
no question — before this it put the cause rows to the operator through
`proof_cause_park.park` (DRE-6612), leaving the card In Review (DRE-6837). A gap row beside a plain one is
re-run as before (DRE-6610), and a record the critic sent back is re-run on
its findings. A cause hold posted before never holds the card off the record
at its head. When the gate's two re-runs are spent and every unmet row is a
plain `Not met.` naming no fix, the dispatcher files one fix card
(`proof_gap.file_fix_card`, `kind="defect"`) and holds on `— needs <DRE-n>
shipped`, an event wait the sweep never alarms — unless a fix is already
filed against the proof, a blocker related since its first run and not
Canceled or Duplicate, which it holds on instead, filing nothing (DRE-8251); once that card ships the
re-arm gives one more run. It is read after the first runs, under the same
one-per-pass cap, and moves nothing.

**A waiting record with no pull request is read on its branch** (DRE-8440).
Once a waiting proof keeps no pull request open, its record lives only on
`agent/DRE-<n>-proof-record`. A card in `In Review` whose record pull request
was closed, and a `Hand-work` card whose first run reads `finished` and left a
record branch, are read there: the record at the branch head, dated by the
card's newest receipt and read as the gate's trigger. When every blocking row
of it waits, the same rules hold and lift it — the time lift and one timed
re-run, the 12-hour re-check of an unstamped row — with the budgets counted
since the card's first receipt. A branch GitHub says
is gone, or a head with no record file, is told once on the card in a plain
comment (`Proof not re-run — no record can be read on <branch>: …`), and a read
that failed posts nothing. A run in flight still holds either card, and
nothing moves a lane. One exception (DRE-9603): a record that can merge,
reached through `_finished_on_branch` — its run has ended, so nothing else
would open it — has its pull request opened, with the record's body in the
create itself, and the card is refused `BRANCH_OPENED`, posting nothing on
it. That pull request's `opened` event starts `qa-review.yml`, whose
`Card → In Review (a pull request opened outside the dispatch)` step moves
the card out of `Hand-work`. A refused open opens nothing and the next pass
tries again. `_dead_on_branch` and `rerunning` still open nothing: neither
knows the record is whole, so they refuse it `BRANCH_NOTHING_HELD`.

**…and re-armed there** (DRE-8451). A branch record whose rows do not all
wait carries its own hold, the one the run's `decide` posts (`not ready to
merge: …`), and once the record is read that hold is read past — the record
says what it waits on, so the hold is never chased and never stops a re-run.
A row naming `fix: DRE-<n>` is not dispatched while that card is open and
gets one re-armed run once it is Done, merged and live, or once a new
`🔬 proof-observed` follows the newest receipt. Rows a re-run may answer are
re-run `re-run of the record on its branch at <sha7>`, twice; then, every
unmet row a plain `Not met.`, one fix card is filed and held on, as above. A
waiting row beside them is held on its time first, then given one timed
re-run, as the pull-request path decides the same mix. A `Hand-work` run that
died or never started after an earlier run left the record is read the same
way (DRE-9466): its record step posts the record's hold again, and the
re-run's budgets, not that hold, decide whether it gets another run. A run
in flight, or one that cannot be read, is still held on it.

**An event hold in `Hand-work` is chased once** (DRE-7967). A hold on a
first-run candidate whose needs half waits on an event — not a time, not a
person's press — once held the card for good, so the event could happen and
the card still waited. Such a hold is one nothing in the pipeline lifts or
answers by itself: never a time-only hold (the dispatcher lifts it), one
naming the CEO's press, a cause or history hold, one whose needs half opens a
wording the dispatcher writes itself (`the operator's press`, or any of its
`*_NEEDS` strings, discovered off the module), or one waiting for fix cards to
ship (`— needs DRE-<n> shipped`, which the re-arm answers). When every open
hold on the card is such a hold and the oldest has stood the `proof-waiting`
row's `chase_after_hours` in `config/hold-deadlines.json` (DRE-7964), the
card skips the hold's condition and the first-run budget, still reads its
epic, blockers, run and release, and gets one run: `chase of the event hold
of <PT>`, counted `(chase)`, after one `chase:` line naming the hold and how
long it has stood. It is chased once per standing hold — no `chase` receipt
may be newer than the oldest hold and no receipt of any count newer than the
newest, so a copy of the hold posted later buys no second chase, and a chase
whose run dies or never starts has spent it. The lane read applies the same
rule to the open holds its comment window shows, so it names held only a card
the thread read would refuse too; a window that may hide an older hold leaves
the hold's age to the thread read. It posts no
`🔬 proof-observed`, lifts nothing and re-posts nothing, so the hold's clock
and due date stand; if the event has not come, the late list (DRE-7965)
names the hold at its due date. Only `Hand-work` is chased: a record's
waiting holds in `In Review` re-check themselves on DRE-7951's 12-hour
`re-check`, and a chase there would be a second automatic run reading one
event; a hold in `In Review` that does not lift itself is the late list's.
`Green Light` is never chased — a card there waits on the CEO's press or the
review cap's park.

The receipt is posted only after `plan_run.fire` confirms the dispatch:

    🔬 proof-run: dispatched a proof run at <PT time> — <reason> (<count>)

The reasons open `first proof run`, `second dispatch — no run started after`,
`second dispatch — run`, `re-run after the CEO's answer at`, `re-run after
the critic's findings at`, `re-run after the gate's decline at`, `re-run after
DRE-<n> shipped`, `re-run after the 🔬 proof-observed of`, `timed
re-run after not-before <PT> at`, `last timed re-run after not-before <PT> at`
(timed re-run 2 of 2, DRE-7951), `re-check of the waiting rows at` and
`chase of the event hold of` (DRE-7967); the
counts are `dispatch <n> of 2`, `re-run
<n> of 2` (DRE-5931, through the same composer), `timed re-run <n> of 2`
(DRE-7316 — its own budget, never counted with `re-run`), `after the CEO's
answer`, `re-armed` (DRE-7740) — one more run on a spent
re-run budget, which does not open `re-run` and so spends none of it — and
`re-check` (DRE-7951), one per record head over waiting rows nobody stamped,
which spends neither budget and has its own three per record pull request —
and `chase` (DRE-7967), the one run of an event hold in `Hand-work`, whose
count is none of these and whose reason opens neither `first proof run` nor
`second dispatch`, so it spends no budget at all; a first run after it is
still `dispatch 1 of 2`. **The tag is a live key**: `proof_run_state.reading`
(DRE-5922) anchors on the newest receipt to read what became of the run, and
counts the first-run budget off the receipts whose reason opens `first proof
run` or `second dispatch`.

**The first live pass is never the first pass.** Until the repository variable
`PROOF_DISPATCH_LIVE` is exactly `true`, the phase prints `would: dispatch
<card> — <reason>` and writes nothing. Before flipping it, the operator holds
each proof a person is already working with `linear_ops.py proof-waiting
<card> "being observed by hand" "the operator's record pull request"`, and the
phase leaves it alone by name — until that hold has stood a day, when it is
an event hold owed its one chase (DRE-7967), unless the run reading finds
somebody else on the card. The same switch governs the step after it, `Close
proof records that cannot merge` (DRE-8452): until it is `true`, that step
prints `would: close #<n>` for each open record pull request whose record
cannot merge and closes nothing. So does `Proof overdue` (DRE-8626): until
then it prints `would: comment`, `would: raise` and `would: resolve` lines
and posts nothing. Its `⏳ proof-overdue:` comment is a report, not an act,
so it is an `unconverted` row and carries no trailer.

**A proof shadow posts no receipt** (DRE-7287). While the repository variable
`PROOF_SHADOW_MODEL` names a model, each confirmed dispatch on a live pass is
followed by a `proof-shadow` dispatch for the same card, answered by `Proof
Shadow` (`self-proof-shadow.yml`). It writes nothing to Linear, so it never
spends the first-run budget these receipts count; it prints one
`proof-shadow: dispatched <card> on <model>` or `proof-shadow: not dispatched
<card> — <error>` line, and a dry pass prints `would: shadow <card> on
<model>`.

## The row that says a switch may come on — `🔀 switch-cleared` (DRE-6437)

| Field | Value |
| -- | -- |
| tag | `switch-cleared` |
| act name | `switch-reason-cleared` |
| kind · state · next actor | `progress` · `unchanged` · `operator` |
| discharges | nothing |
| cadence | `43200` — `alarm_after_hours`, 12, in `config/switches.json` |
| emitted by | `scripts/switch_reason.py`, at the `pipeline_act.receipt("switch-reason-cleared", …)` call |

A pipeline switch that is off names the cards it waits on in its companion
variable, `<SWITCH>_OFF_UNTIL` (`docs/switches.md`). The `Read the switches`
step of `reconcile.yml` reads those cards on every full pass. When every one is
`Done`, `Canceled` or `Duplicate` and the switch is still off, the step reads
the thread of the first card the companion names and, unless the receipt is
already there, posts:

    🔀 switch-cleared: <SWITCH> in <repo-slug> — its reason cleared at <PT time>: DRE-A Done, DRE-B Done. It may be turned on: gh variable set <SWITCH> --body true -R <owner/repo>

**The tag is a live key.** A comment whose first line opens `🔀 switch-cleared:
<SWITCH> in <repo-slug>` stops a repeat, so agent-bureau, portico and atlas each
post their own once. The receipt's own time is when the reason cleared: once it
is `alarm_after_hours` old and the switch is still off, the step files one card
titled `Switch <SWITCH> in <repo-slug> is still off after its reason cleared`
into `Planning`, after `linear_ops.find_open` finds none open under that title.
The cadence is that same threshold, so the console reads a receipt older than
twelve hours as a switch somebody forgot.

It moves no card and repairs nothing, so it is a progress act. The sweep never
sets the variable: turning a production behavior on is a person's act, which
is why the next actor is the operator. Outside Actions, or with `--dry-run`,
the step prints `would: post <card> — <line>` and `would: alarm — <title>` and
writes nothing.

## The row that names a stalled refusal — `🚨 promotion-stalled` (DRE-4210)

| Field | Value |
| -- | -- |
| tag | `promotion-stalled` |
| act name | `promotion-stalled` |
| kind · state · next actor | `hold` · `unchanged` · `operator` |
| discharges | nothing |
| cadence | null — the hold ends with a person, and nothing bounds how long one takes |
| emitted by | `scripts/reconcile.py`, at the `promotion_stall.notice(` call in `promote_ready`, and for an epic at the `promotion_stall.epic_notice(` call in `clock_planning_epics` (DRE-8815) |

DRE-4198 found five Backlog cards refused promotion for the same reason across
thirty hours, and found them only by reading a sweep log: the refusal was
posted once and never read again, so each looked exactly like a card waiting
its turn. `promote_ready` now records every card it leaves in the queue for a
reason that is not a declared wait, dated by the oldest comment carrying that
refusal's receipt — never by a count of sweeps kept somewhere
(`scripts/promotion_stall.py`, DRE-4207).

Only the refusals no sweep can clear are clocked (`CLOCKED_TAGS`). Once one has
stood `PROMOTION_STALL_MINUTES` (120), the card gets the receipt ONCE:

    🚨 promotion-stalled: <card> is still refused promotion as <tag> — first refused at <PT time>, <h> hours ago.

and a `promotion-stalled <card>: …` entry joins the red-run ledger on every
sweep it still stands, so the run stays red until a person acts. A PARKED card,
a card waiting on its epic's approval, a card with an unresolved `blockedBy`, a
card sent to Planning and any card waiting on the WIP budget are never clocked:
each already says what it waits for, and that thing is scheduled. The one
exception is the epic itself when it stands in Planning with its plan run dead
or never found — clocked once, as the epic's own record, below.

The epic cap's hold, `epic-cap-undecided`, is clocked too (DRE-6618), and its
receipt and ledger entry add `for its epic <epic>` after the tag, because that
refusal is lifted on the epic, not the card. The full sweep asks the cap
itself for an approved epic a blocker epic has released with no decision on
record; the hold it does not settle that way is the one the clock reports.

An epic in Planning that Queued cards wait on (`epic-not-active`) is clocked as
ONE record for the epic, never one per child (DRE-8815), and only when its
newest plan run is dead or none of the plan stub's newest 50 runs names it.
The record is dated by the later of the children's oldest `🧾 promotion-wait:
epic-not-active —` receipt and that run's end, and the receipt goes on the
EPIC, once per newest run, from `clock_planning_epics` on the full sweep:

    🚨 promotion-stalled: <epic> [run <id>|no-run] has stood in Planning with its plan run dead — <n> children wait on it in Queued.

Its `promotion-stalled <epic>: …` ledger entry is what
`standing_defect_alert.settle` raises one console alert for. Green Light,
Triage and every other lane are never clocked, nor is an epic carrying
`needs-human` or `hand-built`, one inside a limit-death wait, or one whose
`repo:` label names another repo.

The holds (`HELD_TAGS` — the hold label, an open agent-blocker, a stale
verdict, a refused live re-check, a build held because the repo's Claude
sign-in is refused) are never clocked per card, but they count
toward the **idle board**: a sweep at WIP 0 that dispatched nothing while cards
stand refused or held prints `promotion: idle board — WIP 0/<cap>: …`, and
adds an `idle board — WIP 0/<cap>: …` ledger entry once the oldest dated
receipt is `IDLE_BOARD_MINUTES` (60) old. An undated record counts toward the
line and never toward the red.

A declared sandbox is the one exception to the red (DRE-9922), and it covers
two entries only: a Queued card's own `promotion-stalled <card>: …` and the
idle board. A Planning epic's `promotion-stalled <epic>: …` is never excepted
— its plan run is dead or absent, a breakage on any board — so it reds a
sandbox's sweep and raises its alert as above. Before filing either of the
two, the full sweep reads its own repository's declaration in
agent-bureau (`config/onboarding/<name>.json`, through
`proof_stage.declared`, as `GH_SIBLING_READ_TOKEN`), once a pass at most. When
it carries a `sandbox` block, each entry prints once more opening `sandbox: `
and joins no ledger: the card still gets its receipt once, the run stays
green, and no standing-defect alert is raised. The pass says
`sandbox: <name> read as the sandbox of <of>`, or
`sandbox: <name> not read as a sandbox — <why>` and counts the entries as
above: an unread declaration is never a sandbox. The `--promote-only` gate
holds no such token, so there a sandbox's stall still counts.

## The row that resolves an agent's blocker — `🧹 agent-blocker-resolved` (DRE-6508)

| Field | Value |
| -- | -- |
| tag | `agent-blocker-resolved` |
| act name | `agent-blocker-resolved` |
| kind · state · next actor | `recovery` · `unchanged` · `reconcile.py` |
| discharges | nothing |
| cadence | null — one sweep act, and nothing is dispatched back whose run could be late |
| emitted by | `scripts/blocker_resolve.py`, at the one f-string that composes the receipt |

A build agent that cannot build its card writes a blocker, and the poster
stamps its class on the `🛑 Agent blocked:` marker (`docs/blocker-classes.md`).
`resolve_blocker` reads the class's action module off
`config/blocker-classes.json`, calls it, and posts the receipt only after the
module's own write, its first line
`🧹 agent-blocker-resolved: class=<class> action=<action> — <note>`.

The action is one of six: `canceled` (every criterion attested),
`replanned` (fewer attested, sent to the planner), `relabeled` (dispatched at
the wrong repo), `pr-opened` or `pr-found` (work left on a branch), and
`asked` — a `question`, or any class whose module answered that the blocker is
a person's call, asked once in Green Light by `blocker_ask`. **The tag is a
live key**: `blocker_class.open_blocker` is handed it as `resolved_tag`, and a
comment carrying it newer than the marker resolves the marker for every later
sweep. A module that could not read a fact this pass raises
`blocker_class.NotNow`, so the resolver prints `promotion: <card>
agent-blocker class=<class> — not resolved this pass: <why>`, posts nothing,
and the next sweep tries again. While a sibling card's module is not on the
checkout it prints `… — action module <name> is not on this checkout —
skipping` instead.

The console learned the act first (DRE-6440): the `act registry consumers`
job refuses a row the console does not carry.

## The row that records a Triage repair — `🩹 triage-repair` (DRE-7178)

| Field | Value |
| -- | -- |
| tag | `triage-repair-receipt` |
| act name | `triage-repair` |
| kind · state · next actor | `recovery` · `dispatched` · `plan.yml` |
| discharges | nothing |
| cadence | `6900` — the planner's own 115 minutes of plan.yml's plan job (`PLANNER_OWN_MINUTES`), the run a rewritten card's entry to Planning fires; the allowance hold in front of it posts `held` (DRE-8617) |
| emitted by | `scripts/triage_repair.py`, at the `pipeline_act.receipt("triage-repair", …)` call in `_post` |

A card the plan critic's bound parks in Triage, held `plan-critic-bound`, gets
one automatic repair, once per card (epic DRE-7174). `triage_repair.py select`
reads every finding of the newest park note off the card's whole thread;
`claim` posts the first receipt before the planner runs; `apply` posts the
last, after every other write of its outcome:

    🩹 triage-repair: started — … The description as it stood before the repair, so a person can put it back:
    🩹 triage-repair: rewritten — … The findings, each with its answer:
    🩹 triage-repair: asked — … the card's description is unchanged.
    🩹 triage-repair: replanned — … The findings in front of the planner:
    🩹 triage-repair: split — … The cards filed: … The findings, each with its answer:
    🩹 triage-repair: unfinished — <what failed or was missing>. Writes already made: <list>.

`replanned` is an epic's (DRE-7181): a card with children that has had no
bound rewrite, and whose findings are there and name no decision, gets the
`🔁 bound-rewrite:` receipt — posted through
`plan_bound.post_receipt`, so that row's text and act are still emitted from
`plan_bound.py` — with every finding the bound left open, the lift, and the
move to Planning, where a fresh planning attempt starts. An epic carrying a
bound-rewrite receipt anywhere on its thread is `spent`; one whose findings
name a decision is `escalate`, as the bound itself asks it, and one whose park
left no findings is `skip`. `split` is a card that is more than one job
(DRE-7182): narrowed to its first piece with each other piece filed beside it
through the seam its parent decides (`mid_epic.discovery` under an epic being
built, `linear_ops.cmd_subissue` under any other parent, `linear_ops.cmd_oneoff`
with none), or stamped `epic` through `planning_shape.stamp` as the planner,
then lifted and moved to Planning. **The receipt key is live**: a pipeline-authored comment whose
first line opens `🩹 triage-repair:` anywhere on the card is the card's one
repair, so `select` answers `spent` and `claim` exits 3. A comment of that
shape from any other author counts for nothing.

The tag is `triage-repair-receipt`, never the bare act name. The repair lifts
the hold with the contract's line, `🔓 hold lifted: reason=plan-critic-bound
because=triage-repair by=triage_repair.py`, and no hold line may carry a
registry tag (`docs/holds.md`), so a `tag in body` count of this act never
reads a lift line as one of its receipts.

The console must learn this act before this row merges. The `act registry
consumers` job refuses a row the console does not carry, and it knows an act
by its tag or its name.

## The row that records an Alarm Repair — `🔩 alarm-repair` (DRE-8633)

| Field | Value |
| -- | -- |
| tag | `alarm-repair-receipt` |
| act name | `alarm-repair` |
| kind · state · next actor | `recovery` · `unchanged` · `reconcile.py` |
| discharges | nothing |
| cadence | `null` — the receipt leaves the card's state unchanged with `reconcile.py` next, and the sweep reads the card again on its own schedule, so nothing is expected to speak on it and the console reads it as parked, not overdue |
| emitted by | `scripts/alarm_repair.py`, at the `pipeline_act.receipt("alarm-repair", …)` call in `_post` |

An open console alert that names a card, at `WARN` or `CRITICAL` and open for
at least two hours, gets one automatic repair attempt per raise (epic
DRE-8606). `alarm_repair.py select` reads `bureau_read.open_alerts()` and the
card's whole thread; `claim` posts the first receipt before the repair agent
runs; `apply` posts the last, after every other write of its outcome:

    🔩 alarm-repair: started · alert=<kind> · raised=<raised_at>
    🔩 alarm-repair: repaired · alert=<kind> · raised=<raised_at> · move=pipeline
    🔩 alarm-repair: diagnosed · alert=<kind> · raised=<raised_at> · move=operator|ceo
    🔩 alarm-repair: unfinished · alert=<kind> · raised=<raised_at> · move=operator

`repaired` is a relation the card's own prose declares, added through
`linear_ops._add_blocked_by`, or a hold lift its own rule says is due,
`🔓 hold lifted: … by=scripts/alarm_repair.py`. The description, title, labels
and lane are never written. **The receipt key is live**: a pipeline-authored
comment whose first line is one of these, naming the alert's kind and
`raised_at`, is that raise's one attempt, so `select` answers `spent` and
`claim` exits 3. An alert raised again has a new `raised_at` and gets a new
attempt. A comment of that shape from any other author counts for nothing.
The tag is `alarm-repair-receipt`, never the bare act name, so a `tag in body`
count never reads the lift line as one of its receipts.

The console must learn this act before this row merges, as for every row.

## The row that counts a failure already filed — `🔢 failure-tally` (DRE-8635)

| Field | Value |
| -- | -- |
| tag | `failure-tally-receipt` |
| act name | `failure-tally` |
| kind · state · next actor | `refusal` · `unchanged` · `operator` |
| discharges | nothing |
| cadence | `null` — the card stays exactly where it was, with whoever holds it or the person who closed it, and nothing is expected to speak after a count |
| emitted by | `scripts/failure_tally.py`, at the `pipeline_act.receipt("failure-tally", …)` call in `_post` |

A failure the pipeline has already filed as a card adds a count to that card
instead of filing another (epic DRE-8606). `failure_tally.file_or_tally`
reads the repo's cards whose title equals the failure's title, filed in the
last 30 days, in any state. With none it files the card, its body ending
`Occurrence: <occurrence>`. When the newest is open, Canceled or Duplicate and
does not yet name the occurrence, it posts:

    🔢 failure-tally: <n> · <occurrence>

where `<n>` counts every occurrence, the first filing included. When the
newest is Done it files a new card naming the Done one, because a count on a
closed card is seen by nobody. A search that never answered files nothing.
**The receipt key is live**: an occurrence already on the card's description
or on one of these receipts writes nothing, and the receipts the pipeline
wrote are what `<n>` counts; a comment of that shape from any other author
counts for nothing. A card filed before the tally has no `Occurrence:` line,
so on it a `<key>@<id>` occurrence is already named when its description holds
the key and the id each as a whole token: the stranded-fix card lists the
branch and each commit's sha8 apart, and the first sweep over commits it
already lists is not a second occurrence. The stranded-fix class files through it at both of its
writers, with `<branch>@<sha8 of the newest stranded commit>` as the
occurrence. The tag is `failure-tally-receipt`, never the bare act name, so a
`tag in body` count never reads the `failure-tally:` log line as a receipt.

The console must learn this act before this row merges, as for every row.

## The row that records an Operator Agent pass — `🛠️ operator-agent` (DRE-8746)

| Field | Value |
| -- | -- |
| tag | `operator-agent` |
| act name | `operator-agent` |
| kind · state · next actor | `recovery` · `unchanged` · `operator` |
| discharges | nothing |
| cadence | `null` — since DRE-9729 no run posts this receipt or applies after it, so nothing waits on its silence. Each receipt already on the board left its card with a person: the CEO's in Green Light, the studio host's go-live for a blocked card, or a person's for a closed one |
| emitted by | `scripts/operator_agent_apply.py`, at the `pipeline_act.receipt("operator-agent", …)` call in `_post` |

**Retired with its workflow (DRE-9729).** The CEO's decision of 2026-11-14
retired the run in which a model plans a card's step: a machine step a card
owes after merge is a row in its own pull request, applied by the Machine
Steps run with no model (`🧾 machine-step`, below). DRE-9729 deleted the
Operator Agent's workflow, the one run that called the commands this section
describes, so nothing posts the receipt now. DRE-9730 then removed `claim`,
`apply`, `do-claim` and `do-post` with the model path. The row stays, its
subscriber `none`, because `scripts/operator_agent_apply.py do-close` still
posts its close-failure line through `_post`, and the receipts already on the
board still carry its trailer. The rest of this section is what the act
recorded while the run existed.

The operator agent decides a card waiting on a person (epic DRE-8738), and a
card it decides `studio`, `ceo` or `done-already` spends its pass under one
receipt. `operator_agent_apply.py claim` posts it, written by
`operator_decide.receipt_text`; `apply` acts only under it, re-reads the card
live and makes the one write the outcome names:

    🛠️ operator-agent: <outcome> — <reason> · <HH:MM> PT
    fingerprint: <12 hex>
    step: <step>

then, for `studio`, one `as built, the studio host cannot: "<quote>"` line per
quote and `waits on: DRE-8582` (`waits on: DRE-8582, DRE-8487` for a deploy
step), and the apply adds a `blockedBy` relation to DRE-8582 — never to
DRE-8486, to DRE-8487 or to any epic, and never on DRE-8582 itself; for `ceo`,
`act: <act id>` and, for a business choice, `choices: <one line of JSON>`,
and the apply asks the CEO one question in Green Light through
`planning_escalation.escalate`, a business choice screened again first; for
`done-already`, one `evidence: "<quote>"` line per quote and `close: done`,
and the apply moves the card to Done from the lane it read.

**The receipt key is live**: a pipeline-authored receipt carrying the card's
fingerprint is its spent pass, so `claim` exits 3, and a pass that died before
its write reads the card back as `apply-only` and tries the write again under
the same receipt. A write that did not land posts nothing and prints
`operator-agent: <CARD> write refused — <outcome> · <what did not land>`. No
line opens `Outcome:` or `Released as`: a close the relay's lane guard returns
(`🚧 lane-guard-returned`, DRE-7327) is never made a second time, and waits
for a person. The tag is the bare act name, because this act lifts no hold
and no lift line carries its name.

**A `do` card (DRE-8925).** The same act covers a `do` card's three comments,
written by DRE-8923's composers in `operator_decide.py` and posted by the same
`_post`: `do-claim` posts the claim, `🛠️ operator-agent: do-claim — …` with
one `will run:` line per checked command, before the step's first command
runs; `do-post` posts the receipt, `🛠️ operator-agent: do — …`, after it,
ending `close: <rule>`, `close: none named`, `failed:` or `continues:`; and
`do-close` makes the close the receipt names — a `no-code` card through the
console's outcome door (`scripts/console_outcome.py`), whose own `Outcome:`
record is what the lane guard reads, any other card by the move to Done — or,
when that close can never land (the door's 400 or 409, a pull request closed
unmerged or open past `pr_wait_days`), posts the one close-failure line,
`🛠️ operator-agent: do-close — …`. Each is the card's spent pass: `select`
reads the newest back, so a step never runs twice and a close that can never
land is not retried. Every reader of these comments sets the act's trailer
line aside.

**A Green Light row (DRE-9049).** The same act covers the three outcomes of
a row in Green Light. `repair`, a stopped run, and `answer`, a question the
facts answer, return a row that was never a decision to Planning: the
receipt names the cause, quotes the facts and says
`moved: Green Light → Planning`, a move the lane contract admits
`operator_agent_apply.py` to make beside the hygiene agent's and the Triage
Repair's, so the state stays `unchanged`. `keep` leaves a genuine decision
where it is, under a receipt that says `stays: Green Light`, and moves
nothing; the agent never approves. The sweep's `hand-work-overdue` alarm put
the card first in the agent's order; since DRE-9729 nothing reads it, and the
alarm starts no run. The receipt key has one
exception here, the re-keep (DRE-9051): a `keep` that a comment came after
(`operator_decide.keep_stands` is False) no longer spends the pass, so `claim`
posts the next Green Light decision's receipt over the same fingerprint and
the row is re-read once per comment it gets, never every pass.

The console must learn this act before this row merges, as for every row.

## The row that tells an epic its repo is held — `⏸️ repo-held` (DRE-7754)

| Field | Value |
| -- | -- |
| tag | `repo-held` |
| act name | `repo-held-notice` |
| kind · state · next actor | `hold` · `held` · `operator` |
| discharges | nothing |
| cadence | `null` — the hold ends only when someone restores `max_wip` in the repo's reconcile stub, and nothing bounds when that happens |
| emitted by | `scripts/repo_held_epics.py`, at the `pipeline_act.receipt("repo-held-notice", …)` call in `_post_receipt` |

A repo whose WIP cap is 0 builds and promotes nothing, and its sweep used to
go idle in one log line that never reached the board. On 2026-10-19 DRE-7600
sat approved in agent-bureau-demo that way, its children in Queued looking
like cards waiting their turn (epic DRE-7671). On every full pass of a repo
held at max_wip 0, `hold_pass` now holds each Queued child of the repo's
approved epics that waits on the cap, and tells each epic once:

    ⏸️ repo-held: <EPIC> is approved, and <repo> builds nothing — its WIP cap is 0.

The body quotes the reconcile stub's path and its own comment about the cap
(`sweep_holds.read`, DRE-7750), lists every Queued child that waits on the cap
with how it is held — `held (wip-cap-held)`, `held (<its own reason>)`, or
`held (manual — needs-human with no hold stamp; a person lifts it)` — and
closes with what lifts it: restoring `max_wip` in that stub. A child carrying
a live PARKED routing verdict does not wait on the cap and is not listed, and
an epic with no child that waits gets no receipt.

**The receipt key is live.** An epic's receipt stands when a comment whose
first line opens `⏸️ repo-held:` was created after both its newest green light
(`mid_epic.green_light_from` over `history(first: 50)`) and the newest
`🔓 hold lifted: reason=wip-cap-held because=cap-restored` line on any of its
Queued children. So a re-approved epic is told again, and so is one whose
children were lifted when the cap was restored and held again when it went
back to 0. A thread past the fifty-comment window is read whole before it is
judged, so a receipt that scrolled out of the window still counts. An epic
whose green light or thread cannot be read gets no receipt and no hold that
pass.

The tag is `repo-held` and the hold it reports is `wip-cap-held`, lifted on
`cap-restored` (`docs/holds.md`). They are two words on purpose: no hold line
may carry a registry tag, so a reason spelled `repo-held` would make every
stamp read as a receipt.

The console learned the tag first (DRE-7751). The `act registry consumers` job
refuses a row the console does not carry.

## The row that files a PROOF's gaps — `🩹 proof-gap-card` (DRE-7952)

| Field | Value |
| -- | -- |
| tag | `proof-gap-card` |
| act name | `proof-gap-filed` |
| kind · state · next actor | `recovery` · `unchanged` · `groomer.py` |
| discharges | nothing |
| cadence | `null` — the fix card waits in Intake for the groomer's batch and the CEO's approval, and nothing bounds when that happens |
| emitted by | `scripts/proof_gap.py`, at the `pipeline_act.receipt(ACT, …)` call in `file_fix_card` |

A proof record whose every unmet row is a gap — a `Not observed. cause:
<word> — …` row naming one of the four cause words in
`config/proof-reach.json`, or a `Not met. history: …` row
(`proof_record.gap_rows`) — passes the merge gate and closes its PROOF card on
its approved merge (epic DRE-7944). A re-run would read those rows the same
again, so they go where the real work goes: ONE fix card in Intake,
parentless, labeled `repo:<the PROOF's repo>`, titled `<slug>: the gaps PROOF
<DRE-n> closed with — <k> row(s) not observable as worded`, one line per row
with its criterion, its kind, the record's cell and the kind of fix. The PROOF
close (`linear_ops.merge_close_ruling`, asked by card-done and the reconcile
backstop) files it before the card moves, and posts on the PROOF card:

    🩹 proof-gap-card: <DRE-n> — the gaps it closed with are filed in Intake: <url>

**The receipt key is live**: a pipeline-authored comment whose first line opens
`🩹 proof-gap-card:` on the PROOF card names its one fix card, so a second close
reads it and files nothing. A comment of that shape from any other author
counts for nothing. A receipt that failed to post after the create is caught by
the title: an open card with exactly that title is reused and receipted.
`proof_gap.file_fix_card(..., kind="defect")` is the same filer for a spent
re-run budget on a build that fails its rows, and words the card as a defect
in the build.

The console must learn this act before this row merges. The `act registry
consumers` job refuses a row the console does not carry, and it knows an act
by its tag or its name.

## The row that closes a medic stop — `🩺 medic-stop-discharged` (DRE-9283)

| Field | Value |
| -- | -- |
| tag | `medic-stop-discharged` |
| act name | `medic-stop-discharged` |
| kind · state · next actor | `recovery` · `unchanged` · `reconcile.py` |
| discharges | `run-failure-diagnosed` — the medic's diagnosis, a hold nothing else discharges |
| cadence | `null` — nothing is dispatched on it; it records that the card already moved on |
| emitted by | `scripts/medic_discharge.py`, whose `body` `reconcile.discharge_medic_stops` composes through `pipeline_act.receipt` and posts |

On every full sweep, `reconcile.discharge_medic_stops` reads this repo's cards
in In Progress, Queued, In Review and Planning, and its Done cards completed in
the last day — the first three lanes off the pass's own board read, the other
two in one paged read of its own — and decides every `medic-next-step` receipt on their threads
through `medic_discharge.decide`: an `ask-person` step or a first line ending
` moved=no` keeps waiting, `requeue-once` and `send-to-planning` discharge as
`re-ran` and `sent-to-planning`, and a `fix-path` stop discharges only when
its pull request merged (`merged`) or took a new commit (`new-head`) after the
receipt, or a later comment carries the trailer of a `dispatched` act emitted
from `scripts/reconcile.py` or `scripts/stale_merge_ref.py`
(`sweep-dispatched`). Each closed stop gets one card comment whose first line
is `🩺 medic-stop-discharged: because=<condition> step=<step> run=<run id>`
and whose trailer reads `discharges: run-failure-diagnosed`, at most
`MEDIC_DISCHARGE_SWEEP_CAP` (10) a sweep, oldest receipt first; a receipt with
the same `run=` already on the card is the live key that stops a second one,
and a person's close carries no such line. The console learned the tag first
(DRE-9272).

## The row that restarts a dead plan run once — `🔁 plan-run-restarted` (DRE-9486)

| Field | Value |
| -- | -- |
| tag | `plan-run-restarted` |
| act name | `plan-run-restarted` |
| kind · state · next actor | `recovery` · `dispatched` · `plan.yml` |
| discharges | nothing |
| cadence | `6900` — the planner's own 115 minutes of plan.yml's plan job (`PLANNER_OWN_MINUTES`), the run the restart starts; the allowance hold in front of it posts `held` (DRE-8617) |
| emitted by | `scripts/plan_restart.py`, `receipt()`, which composes through `pipeline_act.receipt` |

On 2026-12-01 epic DRE-9339's plan run (agent-bureau run 46696542091) died,
and two recoveries could each restart it: the medic, reading the failed run,
and the reconcile sweep, reading the epic its children wait on. Epic DRE-9481
gives them one receipt, posted on the epic, that both write and both read:

    🔁 plan-run-restarted: <epic> [run <id>] by=<medic|sweep> cause=<cause>

with `[no-run]` in place of the run when the epic had none, and `cause` one of
`credential-rotation`, `transient-infrastructure`, `dead-plan-run` or
`no-plan-run`. **The receipt key is live**: the line's head,
up to and including the bracket, is `plan_restart.once_key`, and a caller
restarts and posts only when no comment on the epic opens with it
(`plan_restart.restarted`, which compares the epic as well as the run when it
is given one), so a dead run is restarted by one of the two and never both, and
a later run of the same epic that dies is restarted again. Only a comment's
first line is read, so a receipt quoted mid-line or further down restarts
nothing. The module imports no Linear and no GitHub code; the medic and sweep
cards of the epic read the comments and post the body. The console learned the tag first (DRE-9485).

## The row that records a machine step applied after merge — `🧾 machine-step` (DRE-9783)

| Field | Value |
| -- | -- |
| tag | `machine-step` |
| act name | `machine-step` |
| kind · state · next actor | `recovery` · `unchanged` · `operator` |
| discharges | nothing |
| cadence | `null` — the receipt ends its file's work in the run that applied the rows; a file the run did not reach, or held, stays pending for the next run, and a close that waits is tried again off `pending`'s `closes` |
| emitted by | `scripts/machine_steps.py`, at the `pipeline_act.receipt("machine-step", …)` call in `_post` |

A machine step a card owes after its merge is written as a rows file,
`.github/bureau/machine-steps/DRE-<n>-<slug>.json`, in the card's own pull
request (epic DRE-9716; first built as DRE-9721). After merge
`machine_steps.py apply` re-checks each row, runs its commands through
`operator_do.run` with the `machine-step:` tag, and posts one receipt per
file:

    🧾 machine-step: <path> @ <commit sha>
    step: <step>
    command: `<command line>`
    exit: <n>
    output:
    …
    close: <rule> | close: none named — … | failed: … | continues: after <time> — <what stays>

— the lines `operator_decide.do_receipt_text` composes below its head. A card
closed before its rows were committed gets `skipped — the card was <state>
before the rows were committed; nothing ran`. A `Done` card whose lane history
still shows no move into Done 24 hours (`HISTORY_WAIT`) after its rows were
committed gets `skipped — the card is Done and its lane history showed no move
into Done by <T>; nothing ran, and the step is still owed: a new rows file in a
new pull request runs it`. A row the check refuses gets its `refused: <reason>`
lines. None of the three runs anything. A close the receipt names that can
never land gets one more comment, `🧾 machine-step: <path> @ <sha> — close
failed`.

Before a checked file's first command runs, its claim stands on the card:
`🧾 machine-step: <path> @ <sha> — claimed`, a `step:` line and a `claimed:`
line. A claim with no receipt after it — the receipt did not land, or the run
died mid-plan — means the commands ran and their outcome is unknown: `pending`
lists that file under `claimed`, never as pending, and nothing runs it again.

**The receipt key is live**: `pending` lists a rows file only while its card
carries no pipeline-authored comment whose first line opens `🧾 machine-step:
<path> ` — a receipt or a claim — so those two are what keep a step from
running twice, and a receipt
ending `close: <rule>` with no close-failure comment or lane-guard return after
it is a close still owed. The close itself is `operator_agent_apply.close_by_rule`,
the same one `do-close` makes (DRE-9782).

The console learned this act first (DRE-9781), as for every row.

## The row that re-sends a review once its cause clears — `review-resend-after-clear` (DRE-10708)

| Field | Value |
| -- | -- |
| tag | `review-resend-after-clear` |
| act name | `review-resent-after-cause-cleared` |
| kind · state · next actor | `recovery` · `dispatched` · `qa-review.yml` |
| discharges | nothing |
| cadence | `3900` — the re-sent review's own bound, the review job's `timeout-minutes: 65` in `qa-review.yml`, the same as `crashed-review-redispatch`'s |
| emitted by | `scripts/review_resend.py`, `note()`, which `reconcile.recover_crashed_reviews` composes through `pipeline_act.receipt` |

On 2026-12-14, after a Claude outage from 6:47 to 7:47 AM PT, about 14
DeltaSolv reviews were re-sent by hand. The crashed-review sweep re-runs a
crashed review once per head, usually within 15 minutes, while the cause is
still there. When that retry dies too, a head with no evidence note and no
limit marker gets one `reviewer-down` report on its card and a WARN console
alert, and before this row nothing ever sent its review again.

Since DRE-13625 a review that lost its sign-in starts again once by itself, and
that start doesn't use up the sweep's one re-run of the head.

Now a head on that path whose review could not run for a rate limit
(`throttled`), the account's usage limit (`capped`), a refused credential
(`revoked`) or a token renewed mid-review (`renewed`) is sent again once the
cause has cleared, at most twice per head. The pull request gets one note per
re-send:

    review-resend-after-clear @<head sha>: the review of this head could not run (<cause>) and was sent again because <signal>, <k> of 2

followed by the act's trailer and nothing else.

- **The cause** is read off the critic's own could-not-run notice
  (`critic_comments`), the one posted after the head's newest
  `crashed-review-redispatch` receipt and after its newest note of this act.
  A notice names no head sha, and a review that timed out or was cancelled
  posts none, so a head with no such notice has no cause, and nothing is
  sent.
- **The cause cleared** when a critic verdict landed in the repository after
  the notice (every cause), when the stated reset passed (`capped` with a
  stated reset, which the hour never clears), or an hour after the notice
  (`throttled`, `renewed` and `capped` with no stated reset). A `revoked`
  head clears on a verdict only.
- **Where it runs.** Only on a head `_report_crashed_review_cap` returned a
  `Capped` row for: after the runner-environment hold, after limit recovery
  and after the `reviewer-down` report, all of which run exactly as before.
  A held head, a head limit recovery owns and a pull request with no card
  never reach it. The send is the retry's own re-run or dispatch, paced by
  the same per-sweep cap, oldest pull request first.
- **The receipt key is live**: the tag plus the full head sha, posted by any
  worker-pool slot, counts toward the cap of two, and a new commit starts
  afresh. The note never carries `crashed-review-redispatch` or
  `runner-environment-hold`, so the retry's count and the hold's reading are
  what they were before it.
- **The alert stands** while the re-send waits, and resolves only when a
  verdict binds the head, as before.

The same card has the sweep read every open pull request (`_every_open_pr`),
oldest first, rather than the newest 30, so an older pull request gets its
retry and its re-send too. The console learned this act first (DRE-10736).

**On a Dependabot pull request** the same rule is asked by
`reconcile.review_dependabot_prs`, as soon as a dispatched review ends with no
verdict. There is no card, no limit recovery and no immediate retry before it,
and the notice is bound to the head's newest `dependabot-review-dispatch`
receipt. While the limit stands, the pull request gets one plain comment for
each cut-off, opening `⏳ review-waits-for-limit @<head sha>:`, and the sweep
does not go red. It is no act and carries no trailer. After two re-sends with
no verdict the sweep goes red. A `revoked` head never waits: it goes the way a
crashed review goes, until a verdict shows the reviewer works again. A
`renewed` one met no limit, so it is retried as a crashed review is.

## Why this exists

The console has always checked this. Its
`test_every_act_the_pipeline_declares_is_known_to_the_console` (DRE-2825) is
right, and it was the ONLY check — which meant it fired in the wrong repo,
after the fact, against people who had nothing to do with the change:

* **2026-09-03 22:26 PT (DRE-3081)** — DRE-3042 added `conflict-sweep-crashed`
  here, merged green, and turned every open agent-bureau PR red.
* **2026-09-04 09:13 PT (DRE-3090)** — DRE-3084 added `refuted-finding`, and
  it happened again, twelve hours later.

Both times the fix was one line in the console and a card to ask for it, while
unrelated work sat blocked waiting for someone to notice.

`standards/engineering.md` already states the rule that was broken: *a shared
contract is either one module both sides import, or every consumer is updated
in the same change.* Two repositories can do neither, so the producer grows
the consumer's question and asks it before the merge instead of after.

## The three places the check appears

| Where | What it does | On failure |
| -- | -- | -- |
| `tests/test_pipeline_acts_consumers.py` | `test_every_act_the_pipeline_declares_is_known_to_the_console` — the producer-side twin | red test naming the act |
| `.github/workflows/tests.yml`, job `act registry consumers` | on a run that CHANGES the registry, runs that test with a token scoped to agent-bureau, then asserts it did not skip | red build |
| `.github/workflows/qa-review.yml` | puts the guard's result in the critic's context for any PR touching the registry | the critic sees "unknown to the console" before it approves |

## Unread is never a pass

Offline — no `BUREAU_CONSOLE_TOKEN`, no network, the console file moved, or
`ACTS` built by a comprehension rather than written out — the guard **skips
with the reason printed**. It never concludes "the console carries no acts",
because that would fail every act at once for a reason that is not true.

That skip is deliberate and it is what keeps the rest of the suite runnable in
a local checkout with no console credentials. It is also why the CI job runs
the guard under `pytest --junit-xml` and then runs
`check_act_consumers.py assert-ran` over the report: **in that job a skip is
red.** A guard that can quietly not run is a guard that eventually does not.

## Where the consumer is declared

Not in code. `config/pipeline-acts.json` carries a `console` block — the
repository, the path, the module name to fall back on when the path moves, the
symbol, and the template for the one-line fix. The path is a fast path and the
module name is the truth: when `console/backend/receipts.py` 404s the guard
locates `receipts.py` by name in the console's tree, so moving the file costs a
slower check rather than a wrong answer. (`config/lane-contract.json`'s own
`console` block makes the same argument for the same reason.)
