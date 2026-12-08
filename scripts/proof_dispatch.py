#!/usr/bin/env python3
"""The sweep dispatches a proof run at a PROOF card (DRE-5926).

When an epic's last build card is Done and the release carrying its merges is
live, this phase starts the proof run at the epic's `PROOF:` card, the way the
sweep starts builds. Nothing did before: a PROOF card routes OPERATOR, lands in
`Hand-work` carrying `no-code` (`routing_verdict.card_marks`), and `Hand-work`
is not a lane the sweep's nudge loop reads (`reconcile.SWEEP_STATES`), so the
card waited for a person. On 2026-10-05, 13 of the 17 epics counted against the epic cap
were waiting on exactly that.

Its own module and its own step in `reconcile.yml` (`Dispatch proof runs`,
after `Sweep`), because `reconcile.py` is past eleven thousand lines and an
edit to a file that size is what killed DRE-3088 three times. The step runs on
full passes only and only where the repo carries a proof-run stub (`STUBS`) —
both gates are in the workflow and cost no Linear read.

THIS PHASE DECIDES; IT DOES NOT READ. Whether the release is live is
`proof_release.reading`, what became of a run is `proof_run_state.reading`
(both DRE-5922), the event is `plan_run.PROOF_EVENT` (DRE-5921), and whose
comment is the CEO's signed answer is `spoken_thread.voices`. None of them is
re-derived here.

## The lanes

A first-run candidate is in `Hand-work`, and it stays there for the whole run
(DRE-5924): what keeps this phase from dispatching twice at a running card is
the run-state reading (condition 5), not a lane. A card in `Green Light` is
read by the return branch when it is parked on the CEO's press, and by the
re-run branch when its hold is the sweep's review-cap park (DRE-6406) — never
by both: the return is taken first. A card in `In Review` is read only by the
re-run branch, off its open record pull request — or, with none open, off its
record branch (below, DRE-8440). The re-run branch moves nothing: the card
stays in the lane it is in while its record is amended.

A hold naming the CEO's press on a card outside `Green Light` still holds it,
and the re-run's line says whose it is (`PRESS_OUTSIDE`, DRE-7741): the return
branch never reads it there, so the sweep's `reconcile.alarm_held_proofs`
alarms it for the operator, who gets his answer or re-sorts the hold.

## A first run — every condition read, in order; the first that fails is named

  1. A `PROOF:` title, a `repo:` label naming this repo, in `Hand-work`.
  2. Its parent epic is `In Progress` or `Done` (`EPIC_ACTIVE`). An epic
     closes on the sweep pass after its last build card is Done, with its
     proof still open (DRE-7948), so a Done epic's proof is still dispatched
     — once 3 to 7 hold, as before.
  3. Every `blocks` relation on it is terminal (`prose_blockers`).
  4. It is not held: no `needs-human`, and no `🔬 proof-waiting` hold the
     thread has not discharged — by a later `🔬 proof-observed` line, or, for
     a hold naming `the CEO's press`, by his signed answer after it.

     A time-only hold lifts itself (DRE-7228). When every open hold is the
     one `linear_ops.py proof-waiting-until` writes — `— needs
     not-before=<T>` and nothing else (`proof_record.time_only`) — and every
     `<T>` is at or before the pass's time, this phase posts one
     `🔬 proof-observed` quoting each time, under the pipeline's key, and the
     card goes on to conditions 5–7 on the same pass. Not live, `would: lift`
     and nothing written; a note not posted is a failure, and the card is
     held on that pass. Before its time the line adds `— lifts at <PT>`. A
     time hold beside any other open hold lifts nothing — one note would
     lift that hold too — and the line names the hold that still holds.

     A card hold lifts itself the same way when every card it names is Done
     (DRE-8593). A card hold (`_card_hold`) is an open hold whose needs
     half — the text after its last `— needs` — opens with one or more
     `DRE-<n>` ids, joined by `, ` or `and`, and that is none of the kinds
     read another way: time-only, naming `CEO_PRESS`, a cause or history
     hold, the record's own hold, an `_OWN_NEEDS` wording, or `<DRE-n>
     shipped`, which stays the re-arm's. Only the ids the needs half opens
     with are read; anything after them is the writer's explanation and is
     not judged. It is met when every card it names reads `Done` — a card
     Canceled, Duplicate, in any other state or not read holds, and the
     line names it and its state — and a hold naming more than
     `REARM_FIX_CARDS` cards is not read, its line saying how many it
     names. When every open hold is a time hold whose time has passed or a
     card hold that is met, the one `🔬 proof-observed` names each time and
     each card as `DRE-<n> Done`, and carries `LIFTED_BY`, so it re-arms
     nothing (`_pipeline_note`). The states are read in one request for
     the holds of a card (`LinearReads.states`), and only when every other
     standing hold is a time hold. So the pipeline judges two kinds of hold
     as met, a passed time and a closed card; every other hold — a
     free-text event, the CEO's press, a cause or history hold, a budget
     hold for the operator — stays with a person, as before.

     A card holding the record's own hold (`proof_record_pr.is_record_hold`)
     is read here after condition 5 instead (DRE-8451): a run that finished
     reads its record on the branch, and the hold is read past (below); any
     other run state holds it on that hold, as before.

     The colon is part of the mark (DRE-7743). A comment opening
     `🔬 proof-observed` with anything else after it discharges nothing,
     and whichever read sees it first — the lane read's window or the
     thread read — answers it once with `proof_record.unread_reply`,
     quoting its first line. Not live, `would: answer` and nothing written.
  5. Nobody else is on it and its run is not alive: only `none`,
     `never-started` and `dead` go on. A run that reads `finished` and left
     a record branch with no pull request goes to the re-run's rules over
     that branch instead (below, DRE-8440); with no record branch, or a
     chase owed, it is refused here as before.
  6. The first-run budget: two dispatches. The second names why the first
     did not finish; after two, one hold, and never again.
  7. The release carrying the siblings' merges is `ready` — `waiting` and
     `unknown` both wait.
  8. The card's `Observe after:` line, when it carries one, names a time that
     has passed (DRE-8439). The line is read off the description the card
     read already carries (`LinearReads.card`), by `proof_and_demo.observe_after`,
     and `proof_and_demo.observable_at` turns it into the earliest time the
     proof may run from `released_at`: the newest `mergedAt` among the merged
     pull requests condition 7 read (`PR_FIELDS`). The absolute form names
     its own time and reads no release. Before that time the card gets one
     hold, `🔬 proof-waiting: its card says it can first be observed after
     <PT> (<the line>) — needs not-before=<T>`, the time-only kind, and is
     counted held with `— lifts at <PT>`: the lane read holds it after that
     at no read, and the first pass at or after `<T>` lifts it under
     condition 4 and dispatches `dispatch 1 of 2` on the same pass, so the
     wait spends no budget. Not live, `would: hold`. A card with no line is
     not read here.

     Two refusals post a plain comment instead of a hold, once per first
     line — nothing to lift, so the card is refused, counted refused, on
     every pass until it reads: a line that does not parse
     (`proof_and_demo.ObserveAfterMalformed`, `MALFORMED_COMMENT` followed by
     the five forms), and a merged pull request whose `mergedAt` is missing
     or no time (`RELEASE_UNREAD_COMMENT`, naming those build cards). A
     second malformed text, or another set of unreadable cards, is told
     again. Not live, `would: comment`. A merge read that raised is
     condition 7's refusal and posts nothing, so a passing fault never
     reaches the card; neither does an epic with no merge in this repo to
     time a relative line by.

One exception to the order, and it costs nothing (DRE-6464): condition 4 is
read first, off the lane read, where the lane read already answers it — a
`needs-human` label, or a `🔬 proof-waiting` hold the card's comment window
shows with no `🔬 proof-observed` line and no console answer after it. That
card is named on its line every pass and spends none of the candidate reads.
A hold the window shows something after, or does not show at all, is the
thread read's to decide, in order, as before — and so is a newest hold that is
time-only with its time passed (DRE-7228), which the thread read may lift,
and a newest event hold old enough to chase (below, DRE-7967).

A newest hold that is a card hold (DRE-8593) is judged off one request for
the whole lane (`read_card_holds`), as `LinearReads.lane` reads the marked
cards' relations: the states of every card the lane's card holds name. Every
card Done, and the card is left to the thread read, which lifts it; any other
state, and the card is named held with each card and its state. A failed
request, or a card it did not answer for, names nothing held on that account
— the thread read reads it. A lane with no card hold makes no request.

## The chase of an event hold in Hand-work (DRE-7967)

A hold on a first-run candidate whose needs half waits on an event — not a
time, not a person's press — once held the card for good: nothing looked
again, so the event could happen and the card still waited. An event hold
(`_is_event_hold`) is an open hold that nothing in the pipeline lifts or
answers by itself: not time-only, not naming `CEO_PRESS`, not a cause or
history hold (`proof_cause_park.is_cause_hold`), not one whose needs half
opens one of this module's own wordings (`_OWN_NEEDS`: `OPERATOR_PRESS` and
every string constant named `*_NEEDS`, discovered off the module, never
listed — `OPERATOR_NEEDS` is the alarm's and is not read), not one that
waits for fix cards to ship (`<DRE-n> shipped`), and not a card hold, which
lifts itself once its cards are Done (condition 4, DRE-8593) and is never
chased.

When every open hold is an event hold, the oldest has stood the
`proof-waiting` row's `chase_after_hours` (`hold_deadline.phase`,
`config/hold-deadlines.json`), no `chase` receipt is newer than the oldest
and no receipt of any count is newer than the newest, the card skips
condition 4's `_lift_or_hold` and condition 6's budget, reads conditions 5
and 7, and is dispatched once: `chase of the event hold of <PT>`, counted
`chase`, after one `chase:` line naming the hold and how long it has stood.
One chase per standing hold — a copy posted later buys none, and a chase
whose run dies or never starts has spent it. It posts no
`🔬 proof-observed`, lifts nothing and re-posts nothing, so the hold's clock
and due date are unchanged; if the event has not come, the late list
(DRE-7965) picks the hold up at its due date. The count opens neither
`re-run` nor `timed re-run`, is none of `re-check`, `re-armed` or the
return's, and its reason opens neither `first proof run` nor `second
dispatch`, so it spends no budget. Off the lane read the card is a candidate
when its window's newest hold is such a hold and shows no receipt after it
and none counted `chase`; the thread read decides. Hand-work only: a record's
waiting holds In Review re-check themselves (DRE-7951), and Green Light is
never chased.

## The return after the CEO's answer

A `Green Light` PROOF card whose newest hold names `the CEO's press`, with a
signed answer after it and no `🔬 proof-run` receipt after the answer, is
dispatched again: once per signed answer. Conditions 2 and 3 are read for it;
5, 6 and 7 are not — its record is open by design, the first-run budget is not
its budget, and the release held at its first dispatch. Only a run in flight
(`running`, or `unknown`, which is never read as free) holds it. Its lane
moves are DRE-5925's, in `proof-task.yml`; this phase moves nothing.

## The re-run after the critic's findings (DRE-5931)

An `In Review` PROOF card whose open pull request is on its proof-record
branch (`proof_record_branch`) and whose newest critic verdict at the head is
`REQUEST_CHANGES` (`reconcile.critic_comments` / `standing_verdict`) is
dispatched once more, `re-run after the critic's findings at <sha7>`, when no
`🔬 proof-run` receipt is newer than that verdict (the findings are
unanswered), or the newest is and its run reads `dead` or `never-started` (the
re-run died, or never began, before it amended the record). The run resumes
its branch and amends the record, so the critic reads it again on the same
pull request. A newer receipt whose run reads `finished` with the verdict
still at the head amended nothing the critic could read: one hold, for an
operator, never a guess at another run. Three things stop it, each
named: a `🔬 proof-waiting` hold nothing discharged, a run `running` or
`unknown`, and the budget — two re-runs per pull request, counted off the
receipts whose count opens `re-run` posted after it opened, apart from the
first-run budget, so a re-run that never began still spends one. Once both
are spent, one hold, and the card is left for an operator until a re-arm
event gives it one more run (below, DRE-7740) — never another without one.
Conditions 2, 3 and 7 are not read for it: the record is open on the release
its first run read.

A fourth stop is the rows (DRE-6814). The record is read at the head as the
gate's trigger reads it, and a row reading `Not observed. waiting for <the
event>` holds the card the same way, rule 1 below: one `🔬 proof-waiting`
naming the waiting rows, no dispatch, and the hold lifts itself at its time
(DRE-7951) — or earlier, on the operator's `🔬 proof-observed`, and the next
pass re-runs. It holds beside a row a re-run
could answer too: no run before the event can make the record merge, and the
one re-run after it re-observes every row. With no waiting row the re-run is
dispatched as before, and a record not read at the head holds nothing — the
critic's findings were never a reading of the rows, and the line says so. On
2026-10-10 DRE-6678 spent both re-runs in 33 minutes on a record whose nine
judged rows all waited for the mornings of 2026-10-11 and 2026-10-12.

## The re-run after the gate's decline (DRE-6488)

A record the critic APPROVED can still be held: the merge gate declines any
proof record with a row not met (DRE-6141), and before this nothing picked it
up again. The same branch, the same lanes and the same stops read a second
trigger, only when the critic's `APPROVE` is bound to the head the way the
gate binds it (its `REQUEST_CHANGES` at the head keeps precedence): the
newest critic verdict's token is `APPROVE` (`reconcile.critic_token`) and
`reconcile.verdict_bound` holds, written at the head or carried to it across
a merge of main (DRE-2340, DRE-6650). On DRE-6364 the verdict was carried,
the standing reading said `APPROVE from earlier head 2ae86ef`, and the branch
refused with "nothing to answer" while the sweep parked the record on its
review cap. The carry compares the head against the record's `baseRefName`,
so `RECORD_FIELDS` asks for it and for every field the carry reads; without
it DRE-6650 still refused DRE-6364 and DRE-6597 on `stable` (DRE-6779).

The contract with the sweep, one sentence in both files: a proof record the
critic sent back at its head, or one whose `APPROVE` is bound to the head and
which the gate's note declines at that head as not proven (`not_proven_at`,
the one reader of the note), is the proof run's — the sweep writes nothing on
it (`reconcile.proof_record_owned_by_proof_run`) and this branch reads it.
Every other record keeps the review lane's nudge and cap, and a record the
critic never answered is still the sweep's at the cap.

The trigger is the gate's newest hold note on the
pull request — qa-bot only, anchored on its first line, as
`reconcile.gate_hold_note_line` reads it — declining the record at the head
with a reason that opens `proof record not proven:`. A note on an earlier
head, or with any other reason, is not it. The rows are read off the record
at the head (`proof_record.fetch` over the pull request's `files`), never off
the note; a record not read there is refused. Then, after the stops:

  1. A row reading `Not observed. waiting for <the event>`
     (`proof_record.row_waiting`) holds the card on one `🔬 proof-waiting`
     naming the waiting rows, and nothing is dispatched. The hold waits for
     a time and lifts itself (below, DRE-7951); the operator's
     `🔬 proof-observed` discharges it sooner, and the next pass re-runs.
     The same rule holds a record the critic sent back (DRE-6814), except
     that there an unread record holds nothing. A row waiting on `the
     operator's press` under a criterion still worded with
     `proof_record.CEO_PRESS` has that phrase written
     `proof_cause_park.PRESS_NAMED` in the hold (DRE-6837), so the hold
     never waits on the CEO.
  2. A record whose unmet rows are ALL gaps (`proof_record.all_unmet_gaps`,
     DRE-7952) is left to the gate (DRE-7953). A gap is a row carrying a
     cause word (DRE-6607) — a 403, a Done card, a closed repository — or a
     history row, `Not met. history: <the closed window or the finished run,
     with its PT time> — <what it recorded>` (`proof_record.row_history`,
     DRE-7740): either way a re-run reads the same thing again. Since
     DRE-7952 the gate merges such a record on the critic's approval and the
     PROOF close files its gaps as one fix card, so nothing here waits on a
     person: no hold, no question, no dispatch, and nothing moves. The line
     reads `re-run: every unmet row of the record at <sha7> is a gap it
     closes with — left to the gate, never re-run`, counted refused. Before
     DRE-7953 the cause rows went to the operator through
     `proof_cause_park.park` (DRE-6610, DRE-6837) and the history rows got an
     operator's-decision hold (DRE-7740); neither is posted now. Only under
     the gate's trigger: a record the critic sent back is never merged by
     the gate, so its findings get the re-run, on the critic's budget and
     its `RERUN_EXHAUSTED_*` alarm. One gap row beside a plain unmet row is
     re-run, because the plain row may read differently; a gap row beside a
     waiting row is held for the event by step 1.

     A cause hold posted before this never holds the card off this reading
     of the record at its head (DRE-6837): for a card in `In Review` whose
     record was read at the head, every hold whose `needs` half opens
     `proof_cause_park.CAUSE_HOLD_OPENING` — the old park's, and the old
     history hold, which opens the same way — is dropped from the holds read
     (`_past_cause_hold`), and the record decides. Any other open hold still
     holds, and a record the critic sent back that could not be read drops
     nothing (DRE-6814).
  3. Otherwise the run is dispatched, `re-run after the gate's decline at
     <sha7>`, under the same rule for a newer receipt as the critic's.
  4. The one budget: two re-runs per record pull request, whichever trigger
     spent them, then one more per re-arm event, and never another without
     one. After two with no event, one hold; a re-run that finished with the
     decline still at the head, one hold. Under the gate's trigger, a record
     whose unmet rows are all plain `Not met.` files a fix card instead of
     the operator's hold (below, DRE-7953).

## The record on its branch (DRE-8440)

Once a waiting proof keeps no pull request open (DRE-8441), its record lives
only on `agent/DRE-<n>-proof-record`. Without this a waiting proof never
re-ran when its date passed: the re-run refused "no open record pull
request", and a Hand-work card whose run read `finished` was refused at
condition 5 for good.

The record a re-run reads is a `RecordSource` (`_record_source`): the open
record pull request when there is one, as before (`PULL_SOURCE`), and
otherwise the record branch at its head (`BRANCH_SOURCE`) — a record pull
request closed, or none. A merged one is never read on its branch. The
branch is read with `proof_record.record_blob` and `proof_record.record_text`
over the pass's GitHub read seam (`_BranchReads`, `reconcile.gh_read` in
production), each path once, and the record is the one `.md` file the branch
ADDS over the default branch under `docs/` or `architecture/`
(`proof_record.branch_record`, DRE-9598): GitHub's compare, judged by the
rule `find_record` applies to a pull request's files. The card's `**Files:**`
line is not read. The source is dated by the card's newest `🔬 proof-run`
receipt, the run that left the record, and a card with no timed receipt is
refused.

A card enters it from `In Review`, where its record pull request was closed,
or from `Hand-work`, where its first run finished and left a record with no
pull request: conditions 1 to 4 are read first, as for any first run, and the
time lift of condition 4 is the lift the re-run reads. A run in flight still
holds either one, and nothing here moves a lane.

A record whose criterion table holds no row back (`proof_record_pr.can_merge`
names no blocking row) is never re-run. One that can merge, on a `Hand-work`
card whose run reads `finished`, is opened here (DRE-9603): that run has
ended, so nothing else would open it — the run's own `decide` (DRE-8441) is
past, and the record sweep closes only (DRE-8452). `_finished_on_branch`
calls `proof_record_pr.open_left`, `decide`'s opener, and refuses the card
with `BRANCH_OPENED`, counted held and posting nothing on the card: the pull
request's `opened` event starts the critic, which moves the card, as for a
record its run opened. The pull request opens with the record's body in the
create itself, so a refusal — GitHub's, or the name guard's roster — opens
nothing: it is one of the pass's failures, and the next pass, reading the
record on its branch again, tries again. The two other paths that reach a branch record
open nothing and refuse it with `BRANCH_NOTHING_HELD`, posting nothing:
`_dead_on_branch`, whose run died or never started and never reached its own
open step — a record it pushed may stop part-way through its reading — and
`rerunning`, which reads the record before the run's state, so cannot tell a
finished run from one still pushing. One with no judged row is unread there
too. Every other record is read on, against the blocking rows DRE-8451
names. It has no critic
verdict and no gate note, so its trigger is read as the gate's
(`trigger.gate`) at the receipt's time, and the same rules hold and lift it:
the waiting rows' own hold — the one `proof_record_pr.hold_line` composes
for a record whose blocking rows all wait, exactly the hold `_hold_waiting`
writes, so `_waiting` posts no second one — lifts at its time and one timed
re-run is dispatched (DRE-7316), and an unstamped row gets its re-check
twelve hours after its hold (DRE-7951). The budgets counted since the pull
request opened are counted on the branch since the card's first
`🔬 proof-run` receipt, and the lines name the branch where they named the
pull request.

**The record's own hold, the re-arm and the fix card (DRE-8451).** For a
record whose blocking rows do not all wait, the run's `decide` posts a hold
whose observed half opens `proof_record_pr.RECORD_HOLD_OPENING`, naming each
row and what it waits on — `DRE-<n> shipped`, `a re-run`, an event. Read as
any other hold it held forever, so once the record at the head is read —
on its branch, and on an open pull request too — it is read past
(`_past_record_hold`, beside `_past_cause_hold` and `_past_budget_hold`):
off the holds `rerunning` decides on, so a time hold beside it still lifts
at its time, and off the holds that refuse a re-run. In `Hand-work` the lane
read leaves a card holding it to the thread read, reading past it and the
re-run budget's hold to whatever else stands, and `first_run` reads
condition 4 over the rest once the record on the branch is read; a card that
does not go there, or a record not read, is held on it or refused unread as
before. A run that died or never started (`RERUN_AGAIN`) after an earlier
run left the record goes there as a finished one does (DRE-9466): the
record's hold its record step posts again asks for the run it did not do,
and `_rerun`'s budgets decide; a run `running` or `unknown` is held on it as
before. It is never an event hold (`_is_event_hold`), so no chase is spent
on it: the record, not a person, decides what it waits on (DRE-7967). A
`🔬 proof-observed` that lifts a time hold beside it discharges it too, and
the next run's `decide` posts a fresh one if the record still cannot merge.
Then the record decides:

  * A row naming `fix: DRE-<n>` holds the record while that card has not
    shipped — no re-run before it can read the row otherwise, so none is
    spent, and the line is `BRANCH_FIX_HELD`, posting nothing. The re-arm's
    events give it one run, `re-armed`, as on a spent budget (DRE-7740,
    DRE-8156, DRE-8250): every fix Done, merged and live, read as
    `_fix_shipped` reads it — a set re-arms once — or a new
    `🔬 proof-observed` after the card's newest `🔬 proof-run` receipt.
  * Rows a re-run may answer — a plain `Not met.` among them — are re-run
    `re-run of the record on its branch at <sha7>` (`BRANCH_RERUN_REASON`),
    counted `re-run <n> of 2` against `RERUN_BUDGET`. With both spent, a
    plain `Not met.` among the unmet rows and every other a gap or
    wording-only row (DRE-9606), one fix card is filed through
    `proof_gap.file_fix_card(..., kind="defect")`, its record the branch
    and its rows the plain ones, and the card held on `— needs <DRE-n>
    shipped`, as DRE-7953 does for a pull request.
  * A waiting row beside either is decided as the pull-request path decides
    the same mix: held on the waiting row's time, then one timed re-run.

The spent budget's holds are decided by the gate's rules, and worded for the
record on its branch (DRE-9606): no gate read it, so they never cite a gate
note. `BRANCH_EXHAUSTED_*` and `BRANCH_UNANSWERED_*` name the record on its
branch, and `BUDGET_HOLDS`, `_FIX_SHIPPED`, the sweep's `OPERATOR_NEEDS` and
the lane skip read them as the same hold as the gate's. Before it the branch
reused the gate's wording (DRE-8451), so DRE-8432 and DRE-8556 were held
`needs an operator reading the gate's declined note` for a note never
written. A record read through an open pull request keeps the gate's.

**A branch that is gone, or a head with no record, is told once.** A read
that raised — GitHub answering with an error other than not-found — is
refused as unread and posts nothing; the next pass reads again. A read
GitHub answered — the branch does not exist (`BRANCH_GONE`), or the head it
names carries no record file (`BRANCH_EMPTY`) — is refused as unread too,
and an `In Review` card is told once: one plain comment whose first line is
`BRANCH_GONE_COMMENT`, then `BRANCH_GONE_REST`, posted with
`linear_ops.cmd_comment` only when no comment on the thread has that exact
first line (`_tell_once`). So the card gets one comment per state, and a
branch that returns and is lost again at a new head gets one more. Not live,
`would: comment`. A Hand-work card with no record branch is refused at
condition 5 as before, and told nothing.

**A branch that adds no single record is told once per head (DRE-9598).**
Before it, a card whose `**Files:**` line named no one record had nothing
GitHub could answer for, so it was unread and told nothing (DRE-8451,
DRE-8441's waiting records): on 2026-12-02 four agent-bureau proofs whose
branches each add one record sat unread from 2026-12-01. The record is now
found from what the branch adds, and a branch that adds none, or two or
more, is GitHub's answer: `_branch_source` reads `branch_record` again over
the same `_BranchReads`, which reads nothing twice — a compare refused
raises again and is unread as before, posting nothing. Otherwise it is
`_BranchUnread` with `added`, and the card — an `In Review` re-run candidate
or a Hand-work card whose run reads `finished` — gets one plain comment
opening `BRANCH_NO_RECORD_COMMENT`'s first line, which carries the head's
short sha: once per head, through `_tell_once`. Its refusal stands and
nothing is dispatched; the pass's closing line counts and names it,
`no record <k> (DRE-<n>, …)`.

The DRE-7787 shortcut compares a spent record with no pull request open at
its branch's head (`branch_head`): one read of its ref per pass, through the
same seam, for each branch the lane read shows marked and the open heads
read does not list. Unread, and the card is a candidate.

## A spent budget on a build that fails its rows (DRE-7953)

When the gate's decline stands at the head (or the record waits on its
branch, DRE-8451), both re-runs are spent, no re-arm event came and no
re-armed run has been spent on this pull request, and at least one unmet row
at the head is a plain `Not met.` — not waiting, not a gap, not wording-only,
naming no `fix:` (`_plain_not_met`) — the build does not do what that row
says, and another reading cannot change that. Every other unmet row must be
one the gate closes with or the critic may accept (`_beside_plain`, DRE-9606):
a gap row (`proof_record.gap_rows` — a cause row or a history row) or a
wording-only row (`proof_record.row_wording`). Before DRE-9606 every unmet row
had to be plain, so one gap row beside a failing one filed nothing and held
the card for an operator's reading of rows the gate would close with anyway
(DRE-8432, DRE-8556). A waiting row, or a row none of those readers
recognizes, beside a plain one still files nothing, and the spent hold
stands. So the dispatcher files ONE fix card through
`proof_gap.file_fix_card(..., kind="defect")`, its rows the plain `Not met.`
criteria alone as `(criterion, "defect")` (`_defects`), the epic read off the
card once, and holds on it: `🔬 proof-waiting: <GATE_EXHAUSTED_OBSERVED> —
needs <DRE-n> shipped` (`FIX_SHIPPED_NEEDS`) — on the branch
`<BRANCH_EXHAUSTED_OBSERVED>` (DRE-9606). That wording is an event's (`EVENT_NEEDS`),
not in `OPERATOR_NEEDS`, so `reconcile._held_for_operator` reads it as an
event wait and never alarms it — before this the record was held "for an
operator reading" and alarmed after 24 hours (DRE-7739). A card already named
on such a hold, or on the PROOF card's `🩹 proof-gap-card:` receipt, is held
on and never filed again.

Before it files, the dispatcher holds on a fix already filed against the
proof (DRE-8251). It reads the proof's `blocks` relations — the read the
re-arm below already makes, kept for this — and a card related after the
proof's FIRST `🔬 proof-run` receipt, when the record began to exist, whose
state is neither Canceled nor Duplicate (`GONE_STATES`), is a fix for this
record (`_filed_for_record`). The newest is named on the same hold, `— needs
<DRE-n> shipped`; nothing is filed and no `🩹 proof-gap-card:` receipt is
posted, and the line names every card found. The epic's build cards were
related before the first run, so they are never one. On agent-bureau's
DRE-8162 the fix DRE-8215 was related between the first run and the newest
receipt — too old for the re-arm's cut, too new to be a build card — and the
dispatcher filed DRE-8230 beside it, a card nobody would build, so the hold
never lifted by itself. Relations not read file nothing and hold nothing: the
pass is a failure, its line says why, and the next pass reads them.

`_fix_shipped` reads the card named on that hold
beside the `fix:` cells, so the re-arm below gives one more run once it is
Done, merged and live. A filing that fails is a failure of the pass and posts
no hold; the next pass files it. Not live, `would: file a fix card` and
nothing written — or, with a fix already filed, `would: hold` on it.

After that one re-armed run is spent the budget's hold for an operator's
reading comes back as before: the fix shipped and the build still fails. The
critic's spent trigger (`RERUN_EXHAUSTED_*`), the unanswered re-run holds and
the first-run `EXHAUSTED_*` hold stay alarms — each says the pipeline's own
run is failing, not that a proof waits on a person by design.

## The re-arm, once the budget is spent (DRE-7740)

With the re-run budget spent (`spent >= RERUN_BUDGET`), the branch looks for
a re-arm event before either refusal that ends a spent budget: the `finished`
refusal and the budget refusal. With an event neither refuses and one run is
dispatched; without one both refuse as before, the line ending
`never another without a shipped fix or a new 🔬 proof-observed` and why.
There are two events, and only these two:

  a. **A named fix shipped.** Two sources name fix cards, read together
     (`_fixes`) as one set:

       * each distinct card an unmet row at the head names by `fix: DRE-<n>`
         (`proof_record.row_fixes`, never a DRE id anywhere else in the cell,
         and never a history row's). A record the critic sent back that
         could not be read at the head names none;
       * each card on the proof's `blocks` relations whose relation was made
         after the card's newest `🔬 proof-run` receipt of any count
         (DRE-8156) — a fix filed against the proof, as DRE-7990 and DRE-7991
         were against DRE-7251, needs no `fix:` cell and no operator's note.
         The cut keeps the epic's own build cards out: they block every
         proof and were related, and Done, long before its runs. The
         relations are read with their times, to the end
         (`LinearReads.blocking`); relations not read, a receipt with no
         time, or a relation with no time add nothing, and the line says so.

     The card a spent budget on a failing build filed, named on its hold
     (DRE-7953, `_filed_fixes`), joins the set as a third source.

     Each card in the set is read once — at most `REARM_FIX_CARDS`; with more
     the line names them and nothing is read. Every card must be `Done`,
     merged (`find_pr`, `card_pr.MERGED`) and live, each read in its own
     repo: a card labelled for this repo is read here, and one labelled for
     another repo in the roster (`config/repo-map.json`) has its pull
     request found on that repo and its release read there (DRE-8156). One
     `proof_release` reading per repo of the merges labelled for it must read
     `ready`, as `_released` reads a sibling's. Anything else is no re-arm,
     and the line names the card and why — a release that cannot be read
     included; a card labelled for a repo outside the roster, or for none,
     is not a release this phase can read, so the operator's note is its
     route.

     A sibling repo is read with a token that can see it (DRE-9468): its
     pull request lookup, the read of the repo and its release reading go
     out as `GH_SIBLING_READ_TOKEN`, the organization-wide read-only mint
     reconcile.yml makes beside the reader, set as `GH_READ_TOKEN` for the
     length of each read (`_read_as`) so `reconcile.gh_read` keeps its
     retry; reads of this repo stay on `GH_READ_TOKEN`. Unread is never
     unmerged: before a sibling's empty pull request listing is said `is
     not merged`, the repo itself is read (`repos/<owner>/<name>`, the read
     `proof_release._release_json` confirms a repo with), at most once per
     pass and kept on the pass; a pull request read out of the repo is
     proof enough and is not probed. The probe says `could not be read:
     the read token cannot see <repo>` only on a 404 — another
     organization's repo, one the installation does not cover — and any
     other refusal, a gateway error or the sweep's spent retry budget, says
     `could not be read: reading <repo> failed:` in GitHub's own words
     (`proof_release._missing`, `_why`). With `GH_SIBLING_READ_TOKEN` empty
     every sibling lookup says `could not be read` and reads nothing: the
     sweep's own reader is never swapped in for it, and `_read_as` refuses
     an empty token outright. This repo needs no probe.

     Two cards in the set have no pull request of their own (DRE-8250), and
     each is read off the one request that reads the card — its children in
     the shape the sweep reads an epic blocker in, and its relations. An
     epic is read as the sweep reads one on a `blockedBy` relation (DRE-7774,
     DRE-7831): Done or In Progress, and built out — at least one child, none
     `epic_cap.buildable()`, no open child epic, the children read to the
     end — so its PROOF and person-marked cards (`epic_cap.follow_on()`)
     left open hold nothing. Then each build card, a child
     `epic_cap.buildable()` would count were it open, is read as any fix
     card is — Done, merged and live, in the repo its label names, else the
     epic's — and a build card Canceled or Duplicate has nothing to ship; at
     least one must be Done. A card `Duplicate` is read as its canonical
     card, the one its `duplicate` relation names, read once more and never
     chained past one hop; a duplicate with no such relation, one whose
     canonical card cannot be read or is a duplicate too, refuses and names
     it. An epic or a duplicate is one entry against `REARM_FIX_CARDS` — an
     epic's children ride its own read, a duplicate's canonical card is one
     more — and the reason names the set's entries, so the set re-arms once
     however each was read. A refusal names the epic and the build card that
     holds it (`the fix DRE-8158 is an epic whose build card DRE-8160's pull
     request is not merged`), or the duplicate and its canonical card; a
     re-arm names on its line each card it read in an entry's place.

     The set re-arms once: an earlier `re-armed` receipt naming every
     card in it re-arms nothing, and a blocker related before that receipt
     is older than the newest receipt, so it is not in the set again.
  b. **A new `🔬 proof-observed`**, posted after the card's newest
     `🔬 proof-run` receipt of any count — after the run that spent the
     budget and after any earlier re-arm's run, so two notes with no run
     between them are one event. A note the pipeline writes never counts, by
     its wording and not its author: the time lift (`LIFTED_BY`), the
     return step's record of the CEO's answer (`CEO_ANSWERED`) and the
     record's note retiring the holds it supersedes
     (`proof_record_pr.RETIRED_BY`, DRE-8680). The re-arm
     itself posts no note, so no run re-arms the next.

The budget's own hold — the one whose observed half is
`RERUN_EXHAUSTED_OBSERVED`, `GATE_EXHAUSTED_OBSERVED` or, on the branch,
`BRANCH_EXHAUSTED_OBSERVED` (DRE-9606) — no longer holds the
card off a re-arm: once the record at the head is read it is dropped from the
holds read beside the cause holds (`_past_budget_hold`), and the budget check
decides. With no event it is posted again whenever no open copy of it stands
(`_hold_once`'s `open_only`, for this hold only), so it comes back after a
re-armed run is spent; a note discharges it anyway. The receipt records each
re-arm's reason, `re-run after DRE-<n>[, DRE-<m>] shipped (re-armed)` or
`re-run after the 🔬 proof-observed of <PT> (re-armed)`: `re-armed` is a
fourth count phrase `proof_run_state` reads, and it does not open `re-run`, so
the budget count is unchanged. A re-armed run that dies or never starts has
spent its event and is not sent again; the hold names it.

## A spent budget with nothing new costs no read (DRE-7787)

A spent budget refuses every pass with the same line until an event comes,
and before this each refusal spent one of the pass's candidate reads. On
2026-10-23 agent-bureau's 10:03 PT sweep read DRE-7227, DRE-7251 and DRE-7430,
each refusing on its budget, and deferred sixteen others — DRE-7015 and
DRE-7767, ready, among them — on the cap; with about three sweeps an hour a
ready proof waited two to three hours for a slot.

So the budget's hold carries what the refusal was read off. When the record
was read at the head and neither source names a fix (`_fixes` — no unmet
row's `fix:` cell and no blocker related since the newest receipt, with the
relations and every receipt's time read — unread is never "names none"), its
needs half ends `SPENT_AT` — ` — the record at <sha7> names no fix` — and a new
head with no fix named posts it again, through the same `_hold_once`. A
record that names a fix is never marked, nor one a blocker names, nor one the hold on a failing build's spent
budget filed (DRE-7953): a fix ships with nothing on the proof card, so only
the reads can say it has. Then, off
the lane read, a re-run candidate is spent with nothing new
(`spent_on_the_lane`) when the newest `🔬 proof-waiting` its window shows is
that marked hold and nothing after it is a `🔬 proof-observed`, a
`🔬 proof-run` receipt or a console answer — so no re-arm event, no lift and
no run has come since — no card on its `blocks` relations was related after
that hold (DRE-8156), and the one heads read (`open_record_heads`) shows its
record still open at that head. Same head, same record, same refusal: the
card is named on its line every pass, `re-run: budget spent and nothing new
— held by <the hold>`, counted held, and keeps no slot, as a lane hold does
(DRE-6464). A note, a receipt, a relation made after the hold, a new head, a
record no longer open, or heads or relations that could not be read, and it
is a candidate again on the next pass.

One marked hold is read once more (DRE-9606): the newest hold in the gate's
wording on a record whose branch has no pull request open — a hold the branch
posted before it had its own wording, under the old rule for a fix card
(DRE-7953). DRE-8432's is marked at `7e06a0d`, so the skip would otherwise
never let the new rule read it. That card is a candidate, its branch's head
unread; its read posts the branch-worded hold after the old one, which stays
as the record of the earlier reading — never lifted by a `🔬 proof-observed`,
which would re-arm the spent budget (DRE-7740) and dispatch a run. Only the
NEWEST hold decides, as before: once the branch-worded marked hold is newest,
the card is spared though the old one still sits in its window. A gate-worded
hold whose branch the heads read lists — its pull request open — is the
gate's own, and spared as before.

The sweep's board read carries no relations, so the lane read adds them
(DRE-8156): `LinearReads.lane` reads the relations, with their times, of
every card whose window shows a marked hold (`_marked`) in one request, and
a card it did not answer for reads as relations not read to the end. On
DRE-7251 a marked hold of 2026-10-24 hid two fixes related and shipped on
10-25 for two days, every pass saying `nothing follows it`.

A waiting row may be stamped (DRE-7316): `Not observed. waiting for <the
event> [not-before=<T>]: …` (`proof_record.row_not_before`). When every
waiting row is, the hold step 1 posts reads `— needs not-before=<the latest
T>` and nothing else, so `proof_record.time_only` reads it, and the refusal
adds `— lifts at <PT>`; one prose row among them and the hold is written as
before. The re-run branch then reads the first run's rule (`_lift_or_hold`)
over every open hold, before the cause holds are dropped: all time-only and
all passed, one `🔬 proof-observed` lifts them and the record goes on to a
**timed re-run** on the same pass — `timed re-run after not-before <PT> at
<sha7>`, counted `timed re-run <n> of 2`, which never spends the budget
above. A lift whose dispatch was not confirmed is still owed a timed re-run
on the next pass (`_lifted_at`). Timed re-runs have their own two per record
pull request; after them, one hold for the operator and no further timed re-run.

## Every waiting hold re-checks itself (DRE-7951)

A row nobody stamped — a prose event, or the operator's press — is read as
stamped `WAITING_RECHECK_HOURS` (12) after the pass that posts the hold, so
the hold is `— needs not-before=<the latest time>` and nothing else, and the
line names its lift time in PT. Before this the hold was prose and only a
person's `🔬 proof-observed` lifted it: DRE-6678's nine rows waited that way
for "the morning of October 11", alarmed by nothing. `OPERATOR_PRESS` is
therefore no longer in `OPERATOR_NEEDS`. A prose hold `_waiting` posted
before this — read as the one naming the record's waiting rows at the head
(`_hold_times`) — lifts itself `WAITING_RECHECK_HOURS` after its post, under
the pipeline's own `🔬 proof-observed`, written as `_lift` writes every lift.
A criterion naming `proof_record.CEO_PRESS` keeps the prose hold, which only
his answer discharges.

When the rows a lift read were not all stamped in the record at the head, the
run it starts is a **re-check** — `re-check of the waiting rows at <sha7>`,
counted `re-check` — which spends neither `RERUN_BUDGET` nor `TIMED_BUDGET`.
There is one per record head: a head that had its re-check takes the timed
path once its rows carry stamps, or is held on its rows again. A re-check
amends the record, so its head moves, and re-checks have their own budget
across every head: `RECHECK_BUDGET` (3) per record pull request, then one
hold for the operator (`RECHECK_EXHAUSTED_*`, in `OPERATOR_NEEDS`) and no
further re-check. That hold is how a press nobody made, or an event that
never came, reaches the operator's alarm now that the waiting hold itself
lifts on a clock. The lift and
the run it starts are decided before the budget's refusal, and the budget's
own hold is no part of the lift once the record is read, so a spent re-run
budget never strands a waiting row. Timed re-run 2 of 2 reads
`last timed re-run after not-before <PT> at <sha7>` (`LAST_TIMED_REASON`):
the proof brief tells that run a row whose event still has not come is
`misdescribed`, never waiting again. `TIMED_EXHAUSTED_*` stays, the alarm for
a run that broke that rule.

A `Green Light` PROOF card is read the same way when its live hold is the
sweep's review-cap park — `needs-human` with a `🔒 hold: reason=review-cap-spent`
stamp, read off the lane read's window, the whole thread when the window is
partial (DRE-6406). A record parked there before the sweep stood down on a
sent-back record waits on nothing else. One more refusal is named for it: the
stamp's `at` must be the record's head, because on a newer head the holds lane
lifts the stamp and returns the card to `In Review` itself. Nothing here moves
the card, lifts the stamp or touches the label: the re-run's amended record is
the new head, and the holds lane does the rest. A label over a spent stamp, or
over none, is a person's hold and is not read.

## The bound

At most one dispatch per pass — the return first, then first runs oldest
first and re-runs after them, as one ring begun at the pass's turn — and at
most `PROOF_CANDIDATES_PER_PASS` candidates read:
two Linear reads for the three lanes (the sweep's board read serves
`Hand-work` and `In Review` together, and one `Green Light` read serves the
return and the re-run), then at most three per candidate (the
card and its relations, its epic's children — two reads through
`door_reads`' copies since DRE-9556 — and its thread; a re-run reads only
its thread). Three candidates is 2 + 3 × 3 = 11 requests however many
proofs wait — plus, for a card whose first relation page is full, up to
`reconcile.INVERSE_TOPUP_PAGES` more to read the rest of it (DRE-6416), and
one more per hundred children past the first hundred. With the read door
on, the card and its epic's children come off the door and Linear is asked
for neither. The
re-arm's reads (DRE-7740) happen only on a spent budget: one read of the
proof's relations with their times (DRE-8156, more pages only past a
hundred), then, when the record or those relations name fix cards and only
for a set not already re-armed, at most `REARM_FIX_CARDS` Linear card reads
and one more for each duplicate's canonical card (DRE-8250), each card's —
or each epic's build card's — pull request on its own repo, and one release
reading per repo.
A card hold (DRE-8593) costs one request more: on the lane read, one for
every card hold the Hand-work lane shows together, made only when it shows
one, and on the thread read, one for a candidate whose standing holds are
card holds and time holds.
A re-run spent with nothing new (DRE-7787) is not a candidate: it costs no
read of its own, and however many there are they cost together one GitHub
read of the open pull requests' heads and one Linear read of their relations
per lane read that shows them (DRE-8156), made only on a pass whose lane read
shows a marked budget hold — and one read of a record branch's ref for each
such record with no pull request open (DRE-8440). A re-run read on its
record branch costs two GitHub reads more — its ref and the record
file at the head — and its thread is read once. The filing of a fix card for a failing build's
spent budget (DRE-7953) happens once per PROOF card: one read of the card's
epic and the filer's own reads and writes. Its `linear-budget:` trailer is its own, lifted
into the step summary.

THE TURN (DRE-6464). The bound once read the same three every pass: oldest
first, a card held, blocked or unreadable kept its slot, and on 2026-10-09
three of them kept DRE-6042 — whose claim is that the sweep starts it with no
person — out of every pass until Sunday. The phase writes nothing for a card
it refuses, so a pass cannot know what the last one read; it knows the clock.
Each `PASS_MINUTES` turn begins the ring at its own place on it (`_turned`):
the turn's golden-ratio fraction of the ring, so consecutive turns step about
0.618 of the way round and a ring of up to four is read whole within two
passes. A fixed stride of three was the first answer and it was wrong: with
passes landing every second turn — a cron that only fires at :07 and :37 — a
ring of six or twelve read the same windows forever. The golden step is odd
in the turn, so on any steady cadence of whole turns, every turn or every
fourth alike, every place on the ring comes up and every candidate is read.
A pass that runs late, twice in a turn or not at all only changes which turn
it reads. The bound is unchanged.

## The dry run

Unless `PROOF_DISPATCH_LIVE` is exactly `true`, the phase prints `would:`
lines and writes nothing — no dispatch, no receipt, no hold.

A dry pass first says why it is dry (DRE-6439): one line, the switch's own
`switch_reason.off_line` after the prefix, before any `would:` line — off
until the cards its `PROOF_DISPATCH_LIVE_OFF_UNTIL` companion names land, off
with no reason given, or off for a reason that names no card. It is composed
from the environment alone and costs no read; each named card's state is the
`Read the switches` step's job (DRE-6436). A live pass prints nothing of it.

## The reads, through the read door (DRE-8910)

In `BUREAU_READ=on` the pass reads through `DoorReads`, which asks the read
door first with `X-Bureau-Max-Age: 300` (`DISPATCH_MAX_AGE`) and prints one
`reconcile.door_read_line` per door request, decision `proof-dispatch-<read>`
— all but the epic's children, read through `door_reads.children`, which
names an UNKNOWN by its `read-fallback:` line (DRE-9556).
A dispatch is the first or a timed re-run of a proof whose release has been
live for minutes to days, and a duplicate is refused by the run's own receipt,
so a five-minute-old answer is safe:

  * `lane` — ONE `scope=repo` board read of `reconcile.DOOR_WORK_LANES` per
    process, filtered to the lane asked. Green Light is not one of them, and
    is read as `LinearReads.lane` reads it, with no door request;
  * `card` — `/cards` with relations, for the description, the inverse
    relations and the parent. The epic's children are not in the door's node,
    so `DoorReads._epic_children` reads them off the door's `children` read
    of the epic at repo scope, archived children left out — on UNKNOWN its
    Linear copy, `door_reads.linear_children` (DRE-9556) — and a relation
    page the door says is not whole is topped up from Linear;
  * `thread` — `/cards?comments=all`, with the viewer from
    `linear_ops.viewer_id()`;
  * `states` — `/cards` without relations. Its Linear read, `LinearReads.states`,
    is the door's Linear copy, `door_reads.linear_cards` (DRE-9309).

An UNKNOWN answer falls back to the `LinearReads` method it overrides. A
`linear-hold` falls back to nothing, because Linear is the held bucket: the
lane read holds the board (`reconcile.BoardHeld`, as the sweep's own read
does), and a card (its epic's children included), thread or states read
raises, which the pass reads as unread. In `off` and `shadow` every read is
`LinearReads`'s. `LinearReads.card` sends Linear no read of its own
(DRE-9556): it reads the card through `door_reads.linear_cards`, which reads
a full relation page to the end, and its epic's children through
`door_reads.linear_children`.
`blocking` and `fix_card` read fields the door's node does not carry and stay
on Linear.

## The shadow (DRE-7287)

While the repository variable `PROOF_SHADOW_MODEL` is set (unset or empty is
off), each confirmed real dispatch on a live pass is followed by one more:
`plan_run.PROOF_SHADOW_EVENT` for the same card and reason, carrying the
variable's value as `shadow_model` and the pass's time as `dispatched_at`.
`Proof Shadow` (`self-proof-shadow.yml`) answers it, running the same proof on
that model with `proof-task.yml`'s `shadow: true` (DRE-7286), under a name the
medic does not watch (`check_workflow_watchers.NOT_WATCHED`).

The shadow is a measurement, so it touches nothing the real run is counted
by: no receipt, no comment, no hold, no tally bucket and no spend of the
first-run budget, which is counted off the receipts. It prints one line,
`proof-shadow: dispatched <CARD> on <model>` or `proof-shadow: not dispatched
<CARD> — <error>`, and a shadow that fails or raises fails nothing — not the
real dispatch, not the pass, not the step. A real dispatch that was not
confirmed starts no shadow. A dry pass prints `would: shadow <CARD> on
<model>` after its `would: dispatch` line.

CLI (the step's own call; reads `REPO`, `REPO_SLUG`, `PROOF_DISPATCH_LIVE`,
`PROOF_DISPATCH_LIVE_OFF_UNTIL`, `PROOF_SHADOW_MODEL`):

    proof_dispatch.py
"""

from __future__ import annotations

import binascii
import contextlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bureau_read  # noqa: E402 — the read door the pass reads through (DRE-8910)
import canceled_check  # noqa: E402 — the workflow run a check belongs to (DRE-8177)
import card_pr  # noqa: E402
import door_reads  # noqa: E402 — the card states' Linear copy (DRE-9309)
import epic_cap  # noqa: E402 — an epic in a fix set is built out as the sweep reads it (DRE-8250)
import hold  # noqa: E402 — the sweep's review-cap stamp, read as the holds lane reads it
import hold_deadline  # noqa: E402 — when an event hold is chased (DRE-7967)
import lane_contract  # noqa: E402 — the queue's names, which the promotion receipt carries
import linear_ops  # noqa: E402
import merge_gate  # noqa: E402 — the critic's marker for `standing_verdict`
import pipeline_act  # noqa: E402
import plan_run  # noqa: E402
import proof_and_demo  # noqa: E402
import proof_cause_park  # noqa: E402 — the old cause holds, read past (DRE-6837)
import proof_gap  # noqa: E402 — the fix card a failing build's spent budget files (DRE-7953)
import proof_record  # noqa: E402 — the record at the head, read as the gate reads it
import proof_release  # noqa: E402
# The branch rule and the hold reader live once, in the leaf the merge gate and
# the PROOF close read too (DRE-6141) — moved, not copied.
from proof_record import (  # noqa: E402,F401 — the names this phase and its callers read
    CEO_PRESS,
    HOLD_MARK,
    OBSERVED_MARK,
    proof_record_branch,
)
from proof_record import open_holds as _open_holds  # noqa: E402
# The waiting rows' readers live once, in the leaf that decides whether a
# record may have a pull request (DRE-8437); the old names stay bound for
# this module's callers and tests (DRE-8440).
import proof_record_pr  # noqa: E402
from proof_record_pr import (  # noqa: E402,F401 — read here and by callers
    OPERATOR_PRESS,
    WAITING_RECHECK_HOURS,
)
from proof_record_pr import not_before as _not_before  # noqa: E402
from proof_record_pr import waiting_criterion as _waiting_criterion  # noqa: E402,F401
from proof_record_pr import waiting_observed as _waiting_observed  # noqa: E402
from proof_record_pr import waiting_rows as _waiting_rows  # noqa: E402
import proof_run_state  # noqa: E402
import prose_blockers  # noqa: E402
import reconcile  # noqa: E402 — the lane read, the repo label, the GitHub read seam
import spoken_thread  # noqa: E402
import switch_reason  # noqa: E402 — the dry run's off line (DRE-6439)
import unfixable_checks  # noqa: E402 — what a failed check run is (DRE-6571)
import validate_card  # noqa: E402 — the roster a fix's repo: label is read against (DRE-8156)

#: Opens every line this phase prints.
PREFIX = "proof-dispatch:"

#: The receipt's tag — the registry's `proof-run-dispatched` row adopts it
#: off this line, and `proof_run_state.RECEIPT_MARKER` reads it back.
PROOF_RUN_TAG = "proof-run"

#: How many candidates one pass reads, from its turn's place in the queue;
#: the rest wait for a later pass.
PROOF_CANDIDATES_PER_PASS = 3

#: The sweep's cadence — the stubs' `*/15` cron — which numbers a pass's
#: turn. The phase writes nothing for a card it refuses, so the clock is the
#: only thing one pass shares with the last (DRE-6464).
PASS_MINUTES = 15

#: The repository variable that turns the dry run off — `true` and nothing else.
LIVE_VARIABLE = "PROOF_DISPATCH_LIVE"

#: The repository variable naming the model a proof shadow runs on (DRE-7287).
#: Unset or empty: no shadow.
SHADOW_VARIABLE = "PROOF_SHADOW_MODEL"

#: Opens the shadow's one line — its own prefix, so the shadow is never read
#: as the phase's dispatch or tallied with it.
SHADOW_PREFIX = "proof-shadow:"

#: The proof-run stubs the step tests for before it runs this file, in
#: `reconcile.fix_workflow()`'s naming family: bureau-pipeline's own stub is
#: `self-proof-task.yml`, a product repo's is `proof-task.yml`.
STUBS = (".github/workflows/self-proof-task.yml", ".github/workflows/proof-task.yml")

#: What the step prints when neither stub is there, with no Python run.
NO_STUB = ("proof-dispatch: no proof-run stub in this repository — nothing "
           "read, nothing dispatched")

FIRST_RUN_LANE = "Hand-work"
RETURN_LANE = "Green Light"
RERUN_LANE = "In Review"
#: Condition 2's lanes: an approved epic, or one closed on the pass after its
#: last build card was Done, its proof the follow-on work (DRE-7948).
EPIC_ACTIVE = ("In Progress", "Done")

#: The first-run budget, and the run states that leave a card free for it.
FIRST_RUN_BUDGET = 2
FREE = ("none", "never-started", "dead")
#: The run states that hold the return: a run in flight, or one unreadable.
IN_FLIGHT = ("running", "unknown")

FIRST_REASON = "first proof run"
NEVER_STARTED_REASON = "second dispatch — no run started after {at}"
DEAD_REASON = "second dispatch — {run}"
RETURN_REASON = "re-run after the CEO's answer at {at}"
FIRST_COUNT = "dispatch {n} of 2"
RETURN_COUNT = "after the CEO's answer"
RERUN_REASON = "re-run after the critic's findings at {sha7}"
GATE_RERUN_REASON = "re-run after the gate's decline at {sha7}"
RERUN_COUNT = "re-run {n} of 2"
#: One more run on a spent re-run budget (DRE-7740). It does not open
#: `re-run`, so the budget count is unchanged.
REARM_COUNT = "re-armed"
REARM_FIX_REASON = "re-run after {cards} shipped"
REARM_NOTE_REASON = "re-run after the 🔬 proof-observed of {at}"
#: The re-run the pipeline's own time lift starts (DRE-7316): its count never
#: opens `re-run`, so it never spends `RERUN_BUDGET`.
TIMED_REASON = "timed re-run after not-before {at} at {sha7}"
TIMED_COUNT = "timed re-run {n} of 2"
#: Timed re-run 2 of 2 says it is the last (DRE-7951): the proof brief tells
#: that run a row whose event still has not come is `misdescribed`, never
#: waiting again, so the record closes with a fix card.
LAST_TIMED_REASON = "last timed re-run after not-before {at} at {sha7}"
#: The re-run a time lift starts when the waiting rows were not all stamped
#: in the record at the head (DRE-7951). Its count opens neither `re-run` nor
#: `timed re-run`, so it spends neither budget; there is one per record head.
RECHECK_REASON = "re-check of the waiting rows at {sha7}"
RECHECK_COUNT = "re-check"
#: The one run a Hand-work card's event hold gets once it has stood the
#: `proof-waiting` row's `chase_after_hours` (DRE-7967). Its reason opens
#: neither `first proof run` nor `second dispatch`, and its count is none of
#: the counted ones, so it spends no budget.
CHASE_REASON = "chase of the event hold of {at}"
CHASE_COUNT = "chase"
#: How the overdue step's count opens (`proof_overdue_act`, DRE-8627): a run
#: the dispatcher did not send, so it never answers the critic's findings or
#: the gate's decline for a re-run (`newer`), and spends no budget here.
OVERDUE_COUNT = "overdue "
#: The `config/hold-deadlines.json` row the chase is timed by (DRE-7964).
CHASE_TAG = "proof-waiting"
#: `WAITING_RECHECK_HOURS` — how long after the pass that posts it a waiting
#: hold over a row nobody stamped lifts itself, and how long after its post a
#: prose waiting hold already standing does (DRE-7951) — is
#: `proof_record_pr`'s, imported above (DRE-8440).

#: The re-run budget: per record pull request, apart from the first run's.
RERUN_BUDGET = 2
#: The timed re-runs' own budget, per record pull request (DRE-7316).
TIMED_BUDGET = 2
#: The re-checks' own budget, per record pull request across every head
#: (DRE-7951): a re-check amends the record, so its head moves, and one per
#: head alone would re-check a row whose event is days away twice a day.
RECHECK_BUDGET = 3
#: How a spent budget's refusal ends: no re-arm event, no run (DRE-7740).
NEVER_ANOTHER = "never another without a shipped fix or a new 🔬 proof-observed"
#: The most fix cards one spent budget reads; with more, the line names them,
#: nothing is read, and the operator's note is the route.
REARM_FIX_CARDS = 3
#: The state a fix card is shipped in. Canceled is not shipped.
SHIPPED_STATE = "Done"
#: How the proof-task return step's `🔬 proof-observed` of the CEO's answer
#: opens (`proof-task.yml`) — a note the pipeline writes, which re-arms nothing.
CEO_ANSWERED = "the CEO answered via the console at"
_REARMED_FIX = re.compile(r"re-run after (DRE-\d+(?:, DRE-\d+)*) shipped")
#: What the critic's newest verdict at the head must say for a re-run.
SENT_BACK = "REQUEST_CHANGES"
#: ...and for the gate's trigger (DRE-6488): the critic approved the record,
#: and the gate declined it at the same head.
APPROVED = "APPROVE"
#: The reason the merge gate writes when it holds a proof record
#: (`merge_gate.evaluate_proof_record`). Any other reason is not the trigger.
NOT_PROVEN = "proof record not proven:"
#: The one hold a `Green Light` re-run candidate carries: the sweep's park at
#: its review cap (DRE-6406). A person's label, or any other reason, is not it.
REVIEW_CAP = "review-cap-spent"

#: The hold after two first-run dispatches that did not finish.
EXHAUSTED_OBSERVED = "the proof run did not finish after two dispatches"
EXHAUSTED_NEEDS = ("an operator reading the two 🔬 proof-run receipts and the "
                   "Actions runs they name")

#: The hold after two re-runs the critic sent back again.
RERUN_EXHAUSTED_OBSERVED = "the record was sent back twice after re-observation"
RERUN_EXHAUSTED_NEEDS = ("an operator reading the critic's findings and the two "
                         "re-run receipts")
#: The run states that leave a re-run newer than the verdict owed again: it
#: died, or it never began. Either way its receipt still spends the budget.
RERUN_AGAIN = ("dead", "never-started")
#: The hold after a re-run that finished with the verdict still at the head:
#: it amended nothing the critic could read, and sending it again is a guess.
RERUN_UNANSWERED_OBSERVED = ("the re-run finished and the critic's findings "
                             "still stand at the record's head")
RERUN_UNANSWERED_NEEDS = ("an operator reading the critic's findings and the "
                          "re-run's thread")
#: The refusal of a record whose every unmet row is a gap (DRE-7953): the
#: gate merges it on the critic's approval (DRE-7952), and a re-run reads the
#: same thing again.
LEFT_TO_THE_GATE = ("re-run: every unmet row of the record at {sha7} is a gap it "
                    "closes with — left to the gate, never re-run")
#: The same two holds when the gate's decline is what stands (DRE-6488).
GATE_EXHAUSTED_OBSERVED = "the gate declined the record twice after re-observation"
GATE_EXHAUSTED_NEEDS = ("an operator reading the gate's declined note and the two "
                        "re-run receipts")
GATE_UNANSWERED_OBSERVED = ("the re-run finished and the gate's decline still "
                            "stands at the record's head")
GATE_UNANSWERED_NEEDS = ("an operator reading the gate's declined note and the "
                         "re-run's thread")
#: The same two holds for a record read off its branch (DRE-9606): no gate
#: has read it, so they name the record on its branch and never the gate.
BRANCH_EXHAUSTED_OBSERVED = "the record on its branch still holds back after two re-runs"
BRANCH_EXHAUSTED_NEEDS = ("an operator reading the record on its branch and the two "
                          "re-run receipts")
BRANCH_UNANSWERED_OBSERVED = ("the re-run finished and the record on its branch still "
                              "holds back at its head")
BRANCH_UNANSWERED_NEEDS = ("an operator reading the record on its branch and the "
                           "re-run's thread")
#: How the re-run budget's hold opens, under each trigger (DRE-7740): the
#: critic's, the gate's, and the record on its branch's (DRE-9606).
BUDGET_HOLDS = tuple(f"{HOLD_MARK} {observed} — needs "
                     for observed in (RERUN_EXHAUSTED_OBSERVED, GATE_EXHAUSTED_OBSERVED,
                                      BRANCH_EXHAUSTED_OBSERVED))
#: The gate's opening alone: a marked hold so worded on a record with no
#: pull request open is read once more by the lane skip (DRE-9606).
GATE_BUDGET_HOLD = BUDGET_HOLDS[1]
#: A spent budget on a build that fails its rows waits for the fix card it
#: filed to ship (DRE-7953) — an event, never an operator's reading — under
#: the gate's wording or the branch's (DRE-9606).
FIX_SHIPPED_NEEDS = "{card} shipped"
_FIX_SHIPPED = re.compile(rf"^(?:{re.escape(BUDGET_HOLDS[1])}|{re.escape(BUDGET_HOLDS[2])})"
                          r"(DRE-\d+) shipped$")
#: A plain `Not met.` row opens so (DRE-7953).
_NOT_MET = re.compile(r"not met\.", re.IGNORECASE)
#: What the budget's hold adds to its needs half when the record read at the
#: head names no fix (DRE-7787): with no fix to ship, only a new note or a
#: new head can change the refusal, and the lane read sees the first and one
#: read of the open heads the second.
SPENT_AT = " — the record at {sha7} names no fix"
_SPENT_AT = re.compile(r" — the record at ([0-9a-f]{7}) names no fix$")
#: How a spent re-run with nothing new is named, every pass, at no read.
SPENT_NAMED = "re-run: budget spent and nothing new"
#: The most open pull requests the one heads read lists — one page. A record
#: beyond it is not found, and its card is read as a candidate.
OPEN_HEADS_LIMIT = 100
#: The hold after two timed re-runs whose rows still waited (DRE-7316).
TIMED_EXHAUSTED_OBSERVED = "the record still waited after two timed re-runs"
TIMED_EXHAUSTED_NEEDS = ("an operator reading the record's waiting rows and the "
                         "two timed re-run receipts")
#: The hold after three re-checks whose rows still waited (DRE-7951) — how a
#: press nobody made, or an event that never came, reaches the operator.
RECHECK_EXHAUSTED_OBSERVED = "the record still waited after three re-checks"
RECHECK_EXHAUSTED_NEEDS = ("an operator reading the record's waiting rows and the "
                           "three re-check receipts")

#: Where a re-run reads its record (DRE-8440): the open record pull request,
#: as before, or — with none open — the record branch at its head, where a
#: waiting proof's record lives once the proof run keeps no pull request open
#: (DRE-8441).
BRANCH_SOURCE = "branch"
PULL_SOURCE = "pull"


class RecordSource(NamedTuple):
    """The record a re-run reads (DRE-8440). `kind` is `BRANCH_SOURCE` or
    `PULL_SOURCE`; `number` the pull request's, None on the branch; `head`
    the commit the record is read at; `text` the record there, or None when
    it could not be read — and, for a pull request, None until the re-run
    reads it at the head, where it always has (`_record_at_head`). `at` is the
    trigger's time: on the branch, the card's newest `🔬 proof-run` receipt,
    the run that left the record; None for a pull request, whose trigger is
    the critic's verdict or the gate's note, read off it."""
    kind: str
    number: int | None
    branch: str
    head: str
    text: str | None
    at: datetime | None


#: The one comment a card is told when GitHub answers that its record branch
#: cannot give a record (DRE-8440), once per first line: `what` is
#: `BRANCH_GONE` or `BRANCH_EMPTY`. A read that raised tells nothing.
BRANCH_GONE_COMMENT = "Proof not re-run — no record can be read on {branch}: {what}."
BRANCH_GONE = "the branch is gone"
BRANCH_EMPTY = "its head {sha7} carries no record"
BRANCH_GONE_REST = ("The card's 🔬 proof-waiting hold still says what the proof "
                    "waited on. Nothing re-runs it until the branch carries its "
                    "record again; the sweep's held-proof alarm reports the hold "
                    "to the operator once it has stood past its due time.")
#: The one comment a card is told when its record branch adds no record, or
#: two or more, over the default branch (DRE-9598): GitHub answered, so it is
#: told once per first line, and the first line carries the head — a new head
#: is told again. `{count}` and `{named}` are built from `_BranchUnread.added`
#: (`_no_record_first`), never read out of a reason.
BRANCH_NO_RECORD_COMMENT = (
    "Proof record not found — {branch} at {sha7} adds {count} records under "
    "docs/ or architecture/{named}.\n\n"
    "A proof record is exactly one new `.md` file under `docs/` or "
    "`architecture/` on the record branch. Nothing re-runs the proof or opens "
    "its pull request until the branch adds exactly one; the next head that "
    "does is read on the next pass.")
#: A re-run of a branch record — one whose rows plainly fail (DRE-8451), or
#: one the operator's `🔬 proof-observed` discharged before its time — with
#: no verdict and no note to answer, so it names the branch. Counted
#: `re-run {n} of 2`, so it spends `RERUN_BUDGET`.
BRANCH_RERUN_REASON = "re-run of the record on its branch at {sha7}"
#: The refusal of a branch record naming a fix that has not shipped
#: (DRE-8451), posting nothing: the record's own hold already says so.
BRANCH_FIX_HELD = ("re-run: the record on {branch} at {sha7} names {cards} as its "
                   "fix — not dispatched until it ships")
#: The refusal of a branch record with no row that holds it back (DRE-8451):
#: one with no judged row is unread, and one that can merge is opened only by
#: `_finished_on_branch` (`BRANCH_OPENED`, DRE-9603) — through `_dead_on_branch`
#: or `rerunning` it is refused here and nothing opens it, because neither
#: knows the run that pushed it has ended with its reading whole.
BRANCH_NOTHING_HELD = ("re-run: the record on {branch} at {sha7} has no row that "
                       "holds it back — {why}; nothing to re-run")
#: The refusal of a finished run's branch record that can merge, once its
#: pull request is opened, reopened or kept open (DRE-9603), posting nothing
#: on the card: `{word}` is `proof_record_pr.open_left`'s, or `would open`
#: when the pass is not live. Counted held.
BRANCH_OPENED = ("re-run: the record on {branch} at {sha7} can merge — {word} its pull "
                 "request; the critic reads it next")
#: How the gh CLI reports GitHub's not-found: `gh: Not Found (HTTP 404)`.
_NOT_FOUND = re.compile(r"\(HTTP 404\)")

#: What the sweep's promotion posts as a card lands in `Hand-work` — the one
#: time on the lane read that says when the card entered the lane. The receipt
#: names `QUEUE_LANE` (DRE-6743), so one mark per name the queue carries: a
#: card promoted on either side of the planning exit's flip is dated by it.
PROMOTED_MARK = tuple(f"🧹 Auto-promoted {name} → {FIRST_RUN_LANE}"
                      for name in lane_contract.QUEUE_LANES)

#: Condition 8's hold, by its observed half (DRE-8439): the time in PT and the
#: card's line as written. Its needs half is `not-before=<T>` alone.
OBSERVE_AFTER_HELD = "its card says it can first be observed after {at} ({line})"
#: The first lines of condition 8's two plain comments, each posted once per
#: first line (DRE-8439): a line that does not parse, quoted as written, and
#: the build cards whose merge time cannot be read.
MALFORMED_COMMENT = "Proof not started — its Observe after line does not parse: “{line}”."
RELEASE_UNREAD_COMMENT = ("Proof not started — the time its Observe after line names "
                          "cannot be worked out, because the merge time of {cards} "
                          "cannot be read.")


def malformed_told(line: str) -> tuple[str, str]:
    """Condition 8's plain comment for a line that does not parse, as
    `(first line, rest)` — `_tell_once`'s two halves. Exported so the sweep's
    promotion posts the same comment, told once between the two (DRE-9882)."""
    return (MALFORMED_COMMENT.format(line=line),
            "The forms it may take:\n\n" + "\n".join(
                f"- `{form}`" for form in proof_and_demo.OBSERVE_AFTER_FORMS)
            + "\n\nThe proof is started on the first pass after "
              "the line is fixed or removed.")


def release_unread_told(cards: list) -> tuple[str, str]:
    """Condition 8's plain comment for build cards whose merge time cannot be
    read, as `(first line, rest)` — exported as `malformed_told` is."""
    return (RELEASE_UNREAD_COMMENT.format(cards=", ".join(cards)),
            "The proof is started on the first pass that reads "
            "it, at or after the time its line names.")

#: The fields the condition-7 lookup needs; `mergeCommit` is the merge's sha,
#: and `mergedAt` the time condition 8 reads the release by (DRE-8439).
PR_FIELDS = "number,url,headRefName,state,mergeCommit,mergedAt"
#: The fields the re-run reads off the record pull request: its head, when it
#: opened, the comments the critic's verdict and the gate's note are read
#: from, the files the record is found among (DRE-6488), the head's checks
#: a record red on one is read off (DRE-6571), and the base branch
#: `reconcile.verdict_bound` compares the head against to carry an APPROVE —
#: without it the carry returns False before any read (DRE-6779).
RECORD_FIELDS = ("number,url,headRefName,baseRefName,state,headRefOid,createdAt,"
                 "comments,files,statusCheckRollup")

#: A fix card, read for a re-arm (DRE-7740): only what shipping is read off —
#: and, in the same one request (DRE-8250), its children in the shape
#: `epic_cap.buildable()` reads, the shape the sweep reads an epic blocker in
#: (`epic_cap.IN_MOTION_NODE`), and its relations, a `duplicate` one naming
#: the card a Duplicate is read as.
FIX_CARD_QUERY = """query($id: String!) { issue(id: $id) {%s
                 labels { nodes { name } }
                 relations(first: 20) { nodes { type relatedIssue { identifier } } }
                 } }""" % epic_cap.IN_MOTION_NODE
#: The state of a card closed as another's duplicate, and the relation that
#: names the other (DRE-8250).
DUPLICATE_STATE = "Duplicate"
DUPLICATE_RELATION = "duplicate"

#: The proof's relations with the time each was made (DRE-8156): a card on a
#: `blocks` relation made after the newest `🔬 proof-run` receipt is a fix
#: filed against it. Read to the end, a page at a time, as the sweep reads a
#: card's relations (`reconcile.complete_inverse_relations`), whose own query
#: carries no times. Each blocking card's state rides along: a Canceled or
#: Duplicate card is never the fix a failing build's spent budget holds on
#: (DRE-8251).
BLOCKING_QUERY = """query($id: String!, $after: String) { issue(id: $id) {
                 inverseRelations(first: %d, after: $after) {
                   pageInfo { hasNextPage endCursor }
                   nodes { type createdAt issue { identifier state { name } } } } } }""" % (
    reconcile.INVERSE_TOPUP_PAGE)
#: A blocking card in either state is no fix to hold on (DRE-8251).
GONE_STATES = ("Canceled", "Duplicate")
#: The same relation times for every lane card whose window shows the
#: budget's marked hold, in ONE request per lane read (DRE-8156) — the sweep's
#: board read carries no relations, and the lane skip needs them.
LANE_RELATIONS_CARDS = 50
LANE_RELATIONS_QUERY = """query($numbers: [Float!]) { issues(first: %d, filter: {
                 team: {key: {eq: "DRE"}}, number: {in: $numbers}}) { nodes {
                   identifier
                   inverseRelations(first: %d) {
                     pageInfo { hasNextPage endCursor }
                     nodes { type createdAt issue { identifier } } } } } }""" % (
    LANE_RELATIONS_CARDS, LANE_RELATIONS_CARDS)
#: What a marked card's relations read as when that request failed or did
#: not answer for it: not read to the end, so the card is read as a candidate.
UNREAD_RELATIONS = {"pageInfo": {"hasNextPage": True, "endCursor": None}, "nodes": []}

#: How old a read door answer the pass can take, in seconds (DRE-8910), sent
#: as `X-Bureau-Max-Age` on every door request `DoorReads` makes.
DISPATCH_MAX_AGE = 300

_DEAD = re.compile(r"^dead — (run \S+ ended .+? with no record)")
#: The gate's hold note's first line (`evaluate_and_merge.sh`):
#: `⏸️ Merge gate: declined @<sha> — <reason>`.
_DECLINED = re.compile(rf"{reconcile.GATE_HOLD_NOTE_MARKER} @(?P<sha>[0-9a-f]+) — (?P<reason>.*)")


def _when(stamp) -> datetime | None:
    try:
        return datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def is_live() -> bool:
    return os.environ.get(LIVE_VARIABLE) == "true"


def shadow_model_set() -> str:
    """The model a proof shadow runs on, or "" for no shadow."""
    return (os.environ.get(SHADOW_VARIABLE) or "").strip()


def _utc(when: datetime) -> str:
    """The shadow payload's `dispatched_at`: UTC, `YYYY-MM-DDTHH:MM:SSZ`."""
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- #
# The reads — injected in the tests, these in production                       #
# --------------------------------------------------------------------------- #


class LinearReads:
    """The three Linear reads this phase makes, and nothing else."""

    def lane(self, state: str) -> list:
        """A lane through the sweep's own read: the read door serves it where
        it is on, Linear where it is not. Every card whose window shows the
        budget's marked hold (`_marked`) carries its relations with their
        times, read for all of them in one request (DRE-8156), so the lane
        skip can tell a fix filed since the hold; a card that request did not
        answer for carries `UNREAD_RELATIONS`, and the line says so."""
        cards = reconcile.active_cards((state,))
        marked = [card["identifier"] for card in cards if _marked(card)]
        if not marked:
            return cards
        try:
            data = linear_ops.gql(LANE_RELATIONS_QUERY,
                                  {"numbers": [_number(c) for c in cards
                                               if c["identifier"] in marked]})
            got = {node.get("identifier"): node.get("inverseRelations")
                   for node in ((data or {}).get("issues") or {}).get("nodes") or []}
        except Exception as error:  # noqa: BLE001 — unread spares no read
            print(f"{PREFIX} the blocks relations of {', '.join(marked)} could not "
                  f"be read — each is read as a candidate: {error}")
            got = {}
        return [{**card, "inverseRelations": got.get(card["identifier"])
                 or UNREAD_RELATIONS} if card["identifier"] in marked else card
                for card in cards]

    def card(self, identifier: str) -> dict:
        """The card's epic, its siblings and its blocking relations — and
        its description, which condition 8's `Observe after:` line is read
        off (DRE-8439). Read through `door_reads`' Linear copies (DRE-9556):
        the card with its relations (`linear_cards`) and its epic's children
        (`linear_children`), each child's identifier, title, lane and labels.

        A proof is blocked by every other card in its epic, so a big epic's
        fills the first relation page: `linear_cards` reads it to the end,
        as the sweep does (DRE-6416). A failed read leaves it UNKNOWN, and
        condition 3 refuses."""
        nodes = door_reads.linear_cards([identifier], comments=1, relations=True)
        if not nodes:
            raise LookupError(f"Linear answered no card for {identifier}")
        issue = dict(nodes[0])
        parent = issue.get("parent")
        if parent:
            issue["parent"] = {**parent, "children": {"nodes": door_reads.linear_children(
                _epic_identifier(identifier, parent))}}
        return issue

    def thread(self, identifier: str):
        return linear_ops._thread_and_viewer(identifier, "body", "user",
                                             "createdAt", whole=True)

    def fix_card(self, identifier: str) -> dict:
        """A card a record row names as its fix (DRE-7740): its state and
        labels, its children and its relations (DRE-8250), in one request."""
        issue = (linear_ops.gql(FIX_CARD_QUERY, {"id": identifier}) or {}).get("issue")
        if not issue:
            raise LookupError(f"Linear answered no card for {identifier}")
        return issue

    def blocking(self, identifier: str) -> list:
        """The proof's inverse relations with their times (DRE-8156), read to
        the end — one request per hundred, at most as many pages as the
        sweep's top-up reads. Past that, or on a failed read, it raises, and
        the relations add nothing."""
        nodes, after = [], None
        for _ in range(1 + reconcile.INVERSE_TOPUP_PAGES):
            issue = (linear_ops.gql(BLOCKING_QUERY, {"id": identifier, "after": after})
                     or {}).get("issue")
            if not issue:
                raise LookupError(f"Linear answered no card for {identifier}")
            page = issue.get("inverseRelations") or {}
            nodes.extend(page.get("nodes") or [])
            info = page.get("pageInfo") or {}
            after = info.get("endCursor")
            if info.get("hasNextPage") is not True:
                return nodes
            if not after:
                break
        raise LookupError(f"{identifier}'s relations were not read to the end "
                          f"({len(nodes)} read)")

    def states(self, identifiers: list) -> dict:
        """Each named card's state, by identifier, in one request (DRE-8593)
        — at most `LANE_RELATIONS_CARDS` of them, read through the door's
        Linear copy, `door_reads.linear_cards` (DRE-9309), with one comment
        each, since only the state is read. A card Linear did not answer for
        is absent, and a failed read raises."""
        nodes = door_reads.linear_cards(identifiers[:LANE_RELATIONS_CARDS], comments=1)
        return {node.get("identifier"): (node.get("state") or {}).get("name")
                for node in nodes if node.get("identifier")}


def _epic_identifier(identifier: str, parent: dict) -> str:
    """The identifier of `identifier`'s epic, off its card's `parent`; a
    parent named by none raises, so the card is read as unread — unlike
    `_Pass._epic_of`, which reads the epic itself and answers None.
    `proof_overdue` reads its epics through this one too."""
    epic = str((parent or {}).get("identifier") or "").strip()
    if not epic:
        raise LookupError(f"the epic of {identifier} names no identifier")
    return epic


def _door_asked(read_name: str, read, *args, **kwargs):
    """`read(*args, max_age=DISPATCH_MAX_AGE, **kwargs)` — one door request —
    and its `reconcile.door_read_line`, decision `proof-dispatch-<read_name>`,
    printed after the answer and before the caller falls back to anything.
    The ReadUnknown is re-raised for the caller. A read never sent to the
    door prints no line: a door already stopped for the run, whose
    `read-fallback:` line names that case."""
    decision = f"proof-dispatch-{read_name}"
    sent = bureau_read.mode() == "on" and bureau_read.enabled()
    try:
        answer = read(*args, max_age=DISPATCH_MAX_AGE, **kwargs)
    except bureau_read.ReadUnknown as e:
        if sent:
            reconcile.door_read_line(decision, DISPATCH_MAX_AGE, error=e)
        raise
    if sent:
        reconcile.door_read_line(decision, DISPATCH_MAX_AGE, read=answer)
    return answer


def _with_relation_times(cards: list) -> list:
    """`LinearReads.lane`'s relation times, for a lane the door served: every
    card whose window shows the budget's marked hold carries its relations
    with their times, read for all of them in one Linear request (DRE-8156),
    or `UNREAD_RELATIONS` when that request did not answer for it."""
    marked = [card["identifier"] for card in cards if _marked(card)]
    if not marked:
        return cards
    try:
        data = linear_ops.gql(LANE_RELATIONS_QUERY,
                              {"numbers": [_number(c) for c in cards
                                           if c["identifier"] in marked]})
        got = {node.get("identifier"): node.get("inverseRelations")
               for node in ((data or {}).get("issues") or {}).get("nodes") or []}
    except Exception as error:  # noqa: BLE001 — unread spares no read
        print(f"{PREFIX} the blocks relations of {', '.join(marked)} could not "
              f"be read — each is read as a candidate: {error}")
        got = {}
    return [{**card, "inverseRelations": got.get(card["identifier"])
             or UNREAD_RELATIONS} if card["identifier"] in marked else card
            for card in cards]


class DoorReads(LinearReads):
    """`LinearReads`, asking the read door first in `BUREAU_READ=on`
    (DRE-8910) — the module docstring's "The reads, through the read door".
    Overrides `lane`, `card`, `thread` and `states` and nothing else; each
    returns what the method it overrides returns when the door answers
    UNKNOWN, and is that method outright in `off` and `shadow`."""

    def __init__(self):
        #: The one work-lane board read this process: None until asked, then
        #: its nodes — or None again with `_board_asked` set, once the door
        #: could not answer, and every work lane is `LinearReads.lane`'s.
        self._board: list | None = None
        self._board_asked = False

    def lane(self, state: str) -> list:
        if state not in reconcile.DOOR_WORK_LANES or bureau_read.mode() != "on":
            return super().lane(state)
        if not self._board_asked:
            self._board_asked = True
            try:
                self._board = list(_door_asked(
                    "lane", bureau_read.board, reconcile.DOOR_WORK_LANES,
                    scope="repo").nodes)
            except bureau_read.ReadUnknown as e:
                if e.skip:
                    raise reconcile.BoardHeld(e.reason) from e
        if self._board is None:
            return super().lane(state)
        return _with_relation_times([card for card in self._board
                                     if (card.get("state") or {}).get("name") == state])

    def card(self, identifier: str) -> dict:
        if bureau_read.mode() != "on":
            return super().card(identifier)
        try:
            read = _door_asked("card", bureau_read.cards, [identifier], relations=True)
        except bureau_read.ReadUnknown as e:
            if e.skip:
                raise
            return super().card(identifier)
        issue = dict(read.nodes[0])
        parent = issue.get("parent")
        if parent:
            epic = _epic_identifier(identifier, parent)
            issue["parent"] = {**parent, "children": self._epic_children(epic)}
        if prose_blockers.relations_unknown(issue):
            reconcile.complete_inverse_relations([issue])
        return issue

    def _epic_children(self, epic: str) -> dict:
        """The children of `epic`, with their titles, states and labels, off
        the door's `children` read at repo scope, archived children left out
        — on UNKNOWN its Linear copy, `door_reads.linear_children`, named by
        its `read-fallback:` line (DRE-9556). A `linear-hold` is raised, and
        so is a card neither answers, so the card is read as unread."""
        return {"nodes": door_reads.children(epic, max_age=DISPATCH_MAX_AGE, scope="repo",
                                             include_archived=False)}

    def thread(self, identifier: str):
        if bureau_read.mode() != "on":
            return super().thread(identifier)
        try:
            read = _door_asked("thread", bureau_read.cards, [identifier],
                               comments="all", relations=False)
        except bureau_read.ReadUnknown as e:
            if e.skip:
                raise
            return super().thread(identifier)
        return linear_ops.window_nodes(read.nodes[0].get("comments")), linear_ops.viewer_id()

    def states(self, identifiers: list) -> dict:
        if bureau_read.mode() != "on" or not identifiers:
            return super().states(identifiers)
        try:
            read = _door_asked("states", bureau_read.cards,
                               identifiers[:LANE_RELATIONS_CARDS], relations=False)
        except bureau_read.ReadUnknown as e:
            if e.skip:
                raise
            return super().states(identifiers)
        return {node.get("identifier"): (node.get("state") or {}).get("name")
                for node in read.nodes if node.get("identifier")}


def github_read(path: str):
    """`gh api <path>` as JSON through the sweep's read seam — the pool App's
    hour (`GH_READ_TOKEN`), retried on a brief refusal, raising on failure."""
    text = reconcile.gh_read("api", path)
    return json.loads(text) if text else None


#: The organization-wide read-only token a fix in a sibling repo is read with
#: (DRE-9468); empty when reconcile.yml's `sibling_reader` mint was refused.
SIBLING_READ_TOKEN = "GH_SIBLING_READ_TOKEN"


@contextlib.contextmanager
def _read_as(token: str):
    """`GH_READ_TOKEN` is `token` for the reads inside, and as it was after:
    `reconcile.gh_read` takes its token from the environment at each call, so
    a sibling read keeps the seam's retry (DRE-9468). An empty `token` is
    refused: `gh_read` reads it as none and falls back to `GH_TOKEN`, the
    write-capable identity."""
    if not token:
        raise ValueError("no token to read as")
    before = os.environ.get("GH_READ_TOKEN")
    os.environ["GH_READ_TOKEN"] = token
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("GH_READ_TOKEN", None)
        else:
            os.environ["GH_READ_TOKEN"] = before


def merged_pr(identifier: str, repo: str) -> dict | None:
    """The card's newest counting pull request on `repo`, as `hygiene_done`
    reads it."""
    return card_pr.find(identifier, repo=repo, fields=PR_FIELDS,
                        run=lambda args: reconcile.gh_read(*args))


def record_at(repo: str, pr: dict, head: str) -> proof_record.Record:
    """The record the pull request adds, read at `head` — the reader and the
    finder the merge gate uses, through the sweep's GitHub read seam. Never
    raises: a record not found or not read has no text and says why."""
    return proof_record.fetch(repo, pr.get("files"), head,
                              gh=lambda args: reconcile.gh_read(*args))


def open_record_heads(repo: str) -> dict:
    """Every open proof-record pull request's head, by branch, in ONE read —
    the read a spent re-run's mark is checked against (DRE-7787). Raises on
    failure, and the pass then reads every spent card as a candidate."""
    text = reconcile.gh_read("pr", "list", "--repo", repo, "--state", "open",
                             "--limit", str(OPEN_HEADS_LIMIT),
                             "--json", "headRefName,headRefOid")
    return {pr["headRefName"]: pr.get("headRefOid") or ""
            for pr in json.loads(text or "[]")
            if proof_record_branch(pr.get("headRefName"))}


class _BranchReads:
    """`gh` for `proof_record.record_blob`, `record_text` and
    `branch_record` (DRE-8440, DRE-9598), over the pass's GitHub read seam —
    `github_read`, so `reconcile.gh_read`, in production. Each `gh api` path
    is read once, so the record file is read once for its blob and its text,
    and the repository and the compare once for `record_blob` and again for
    `_branch_source`. The branch's open pull requests are answered by the read
    that found none open (`record_pr`), so `record_blob` finds the record from
    what the branch adds over the default branch (`branch_record`). Each read
    GitHub refused is kept with its error and raised again for the same path,
    never read a second time; the first is `refused`: a 404 is GitHub's
    answer, any other error a read that raised."""

    def __init__(self, read: Callable):
        self.read, self.got, self.refused = read, {}, None
        self.failed: dict = {}

    def __call__(self, args) -> str:
        args = list(args)
        # record_blob's open-pull-request read, which names --state open
        # itself; it is answered here, never listed (DRE-2316).
        if " ".join(args[:2]) == "pr list":
            return "[]"
        if len(args) != 2 or args[0] != "api":
            raise RuntimeError(f"gh {' '.join(args)} is not read here")
        path = args[1]
        if path in self.failed:
            raise RuntimeError(str(self.failed[path]))
        if path not in self.got:
            try:
                self.got[path] = json.dumps(self.read(path))
            except Exception as error:  # noqa: BLE001 — kept, then raised to the reader
                self.refused = self.refused or (path, error)
                self.failed[path] = error
                raise RuntimeError(str(error)) from error
        return self.got[path]

    def head(self, ref: str) -> str:
        """The head the branch's ref read answered, or ""."""
        try:
            return json.loads(self.got.get(ref) or "null")["object"]["sha"] or ""
        except (TypeError, KeyError, ValueError):
            return ""

    def answered(self, head: str) -> str | None:
        """What GitHub answered of a record not read — `BRANCH_GONE` for a ref
        not found, `BRANCH_EMPTY` for no record file at the head — or None
        when nothing it said was a not-found: the read raised."""
        if self.refused is None or not _NOT_FOUND.search(str(self.refused[1])):
            return None
        if "/git/ref/heads/" in self.refused[0]:
            return BRANCH_GONE
        if "/contents/" in self.refused[0] and head:
            return BRANCH_EMPTY.format(sha7=head[:7])
        return None


def record_pr(identifier: str, repo: str) -> dict | None:
    """The card's newest counting pull request on `repo`, its record branch
    asked for first, with what the re-run reads off it."""
    return card_pr.find(identifier, branch=f"agent/{identifier}-proof-record",
                        repo=repo, fields=RECORD_FIELDS,
                        run=lambda args: reconcile.gh_read(*args))


# --------------------------------------------------------------------------- #
# The pass                                                                     #
# --------------------------------------------------------------------------- #


@dataclass
class Tally:
    eligible: int = 0
    dispatched: int = 0
    waiting: int = 0
    held: int = 0
    someone_else: int = 0
    running: int = 0
    deferred: int = 0
    refused: int = 0
    failures: list = field(default_factory=list)
    #: The cards whose record branch adds no record, or two or more
    #: (DRE-9598): each is refused in its own bucket too, and named here.
    no_record: list = field(default_factory=list)

    def line(self, live: bool) -> str:
        named = f" ({', '.join(self.no_record)})" if self.no_record else ""
        return (f"{PREFIX} eligible {self.eligible}, dispatched "
                f"{self.dispatched}, waiting on release {self.waiting}, held "
                f"{self.held}, someone else's {self.someone_else}, running "
                f"{self.running}, deferred {self.deferred}, refused "
                f"{self.refused}, no record {len(self.no_record)}{named} "
                f"({'live' if live else 'dry run'})")


class _Refused(Exception):
    """A condition failed: `bucket` is the tally it counts in."""

    def __init__(self, line: str, bucket: str = "refused"):
        super().__init__(line)
        self.line, self.bucket = line, bucket


class _BranchUnread(_Refused):
    """The record branch gave no record (DRE-8440). `what` is GitHub's answer
    — `BRANCH_GONE` or `BRANCH_EMPTY`, told on the card once — or None for a
    read that raised, which posts nothing. `added` (DRE-9598) is
    `proof_record.BranchRecord.added` for a branch that adds no record, or
    two or more — `what` is then `BRANCH_NO_RECORD_COMMENT`'s first line —
    and None otherwise."""

    def __init__(self, line: str, branch: str, what: str | None = None,
                 added: tuple | None = None):
        super().__init__(line)
        self.branch, self.what, self.added = branch, what, added


def _no_record_first(branch: str, head: str, added: tuple) -> str:
    """`BRANCH_NO_RECORD_COMMENT`'s first line for a branch at `head` that
    adds `added` (DRE-9598): the count and the paths are `added`'s."""
    named = f": {', '.join(added)}" if len(added) > 1 else ""
    return BRANCH_NO_RECORD_COMMENT.format(
        branch=branch, sha7=head[:7], count=len(added), named=named).split("\n", 1)[0]


def _said(refusal: _Refused) -> str:
    """A re-run's refusal line without its `re-run: `, for a first run's."""
    return refusal.line.removeprefix("re-run: ")


def _say(identifier: str, text: str, *, flush: bool = False) -> None:
    print(f"{PREFIX} {identifier} — {text}", flush=flush)


def _condition(n: int, name: str, why: str, bucket: str = "refused") -> _Refused:
    return _Refused(f"condition {n} ({name}): {why}", bucket)


def _pt(when: datetime) -> str:
    return spoken_thread.pacific_label(when.isoformat())


def _labels(card: dict) -> list:
    return [(lbl.get("name") or "").lower()
            for lbl in (card.get("labels") or {}).get("nodes") or []]


def _first_line(text: str | None) -> str:
    return (text or "").strip().split("\n", 1)[0].strip()


def _ours(card: dict, slug: str) -> bool:
    return (proof_and_demo.is_proof(card.get("title") or "")
            and reconcile.card_repo(card) == slug)


def _entered(card: dict) -> str:
    """When the card entered `Hand-work`, off the lane read: the promotion's
    own receipt, else the card's last update. ISO strings sort as times."""
    window = linear_ops.window_nodes(card.get("comments"))
    stamps = [c.get("createdAt") or "" for c in window
              if (c.get("body") or "").startswith(PROMOTED_MARK)]
    return (stamps[-1] if stamps else "") or card.get("updatedAt") or ""


def _gate_hold_note(pr: dict) -> dict | None:
    """The gate's newest hold note on the pull request, with its time — read
    as `reconcile.gate_hold_note_line` reads it: qa-bot only and anchored on
    the first line, so a person quoting the note is not it."""
    for comment in reversed(pr.get("comments") or []):
        if (reconcile.is_qa_bot_comment(comment) and merge_gate.opens_with_marker(
                comment.get("body") or "", reconcile.GATE_HOLD_NOTE_MARKER)):
            return comment
    return None


# --------------------------------------------------------------------------- #
# A record red on a check (DRE-6571)                                           #
# --------------------------------------------------------------------------- #


def _by_qa_bot(comment: dict) -> bool:
    """`reconcile.is_qa_bot_comment` for either shape: `gh pr list`'s
    `author.login`, or the REST thread's `user.login` the Resolve step reads."""
    return reconcile.is_qa_bot_comment(
        {"author": comment.get("author") or comment.get("user")})


def not_proven_at(pr: dict, head: str) -> bool:
    """Has the gate declined the record AT `head` as not proven — any qa-bot
    hold note whose first line says so, newest or not? Public because the
    sweep's review lane reads the note through it too
    (`reconcile.proof_record_owned_by_proof_run`, DRE-6650)."""
    for comment in pr.get("comments") or []:
        body = comment.get("body") or ""
        if not (_by_qa_bot(comment) and merge_gate.opens_with_marker(
                body, reconcile.GATE_HOLD_NOTE_MARKER)):
            continue
        found = _DECLINED.search(merge_gate.first_line(body))
        if found and found.group("sha") == head \
                and found.group("reason").startswith(NOT_PROVEN):
            return True
    return False


def _run_id(run: dict) -> int | None:
    """The workflow run a check belongs to, as `canceled_check.run_of` reads
    it, off a REST check run's `details_url` or a rollup node's `detailsUrl`."""
    return canceled_check.run_of(
        {"details_url": run.get("details_url") or run.get("detailsUrl")})


def _conclusion(run: dict, failed_inside: dict | None) -> str:
    """A check's conclusion, case-blind — `failure` for a canceled check whose
    log `failed_inside` names a failed test in (DRE-7018)."""
    conclusion = str(run.get("conclusion") or "").lower()
    if conclusion == canceled_check.CANCELLED and (failed_inside or {}).get(run.get("id")):
        return canceled_check.FAILURE
    return conclusion


def _canceled_only(runs, failed_inside: dict | None) -> set:
    """The workflow runs whose red checks are only a cancellation's echo
    (DRE-8177): each holds a `cancelled` check, and every red check in it
    finished no earlier than its last canceled one — the summary job that
    waited on a canceled part. A finish time is read off `completed_at` or
    `completedAt`, and a red or canceled check whose time cannot be read
    keeps its run red. So does a canceled check whose log the caller read
    and could not — absent from `failed_inside`: a test may have failed
    inside it. `None` is the caller that read no log."""
    by_run: dict = {}
    for run in runs or ():
        if not isinstance(run, dict) or canceled_check.is_review(run):
            continue
        run_id = _run_id(run)
        if run_id is not None:
            by_run.setdefault(run_id, []).append(run)
    only = set()
    for run_id, checks in by_run.items():
        canceled, red = [], []
        for check in checks:
            conclusion = _conclusion(check, failed_inside)
            at = canceled_check._finished(
                {"completed_at": check.get("completed_at") or check.get("completedAt")})
            if conclusion == canceled_check.CANCELLED:
                unread = failed_inside is not None and check.get("id") not in failed_inside
                canceled.append(None if unread else at)
            elif conclusion in unfixable_checks.FAILED_CONCLUSIONS:
                red.append(at)
        if not canceled or None in canceled or None in red:
            continue
        if all(at >= max(canceled) for at in red):
            only.add(run_id)
    return only


def record_red_checks(pr: dict, runs, failed_inside: dict | None = None) -> list:
    """The checks a proof record is red on, in the head's order — or [] when
    it is not a record, or none is red, or the gate has declined it at the
    head as not proven.

    THE one rule (DRE-6571) the approved-but-red sweep, agent-fix's Resolve
    step and the dispatcher's `_declined` all read. A record's rows are the
    proof run's to observe again (DRE-5927), and the gate's `proof record
    not proven` decline at the head says the rows are what holds it
    (DRE-6488). A failed check is a different defect, and the proof run
    never changes code: a non-review check run at the head whose conclusion
    is in `unfixable_checks.FAILED_CONCLUSIONS` — so `cancelled` is not
    red — is the fix agent's, for that check only. `runs` are REST check
    runs or `statusCheckRollup` nodes; the conclusion is read in either case.

    A workflow run red only because a part of it was canceled is not red
    either (DRE-8177): the summary job that waits on every part reads
    `failure` after a part is canceled at its limit, and the sweep sends no
    fix agent at a cancellation (DRE-3072). `_canceled_only` is the test.
    `failed_inside` is the check id → failed tests map `canceled_check.split`
    reads: a canceled check it names with a failed test is a failure
    (DRE-7018), and one it leaves out, its log unread, keeps its run red.
    Rollup nodes carry no id, so `_declined` passes none."""
    if not proof_record_branch(pr.get("headRefName")):
        return []
    if not_proven_at(pr, pr.get("headRefOid") or ""):
        return []
    echo = _canceled_only(runs, failed_inside)
    red = []
    for run in runs or ():
        name = str(run.get("name") or "")
        if (name and not name.endswith("review") and name not in red
                and _conclusion(run, failed_inside) in unfixable_checks.FAILED_CONCLUSIONS
                and _run_id(run) not in echo):
            red.append(name)
    return red


def _pages(path: str) -> list:
    """A `gh api --paginate --slurp` file flattened: a list of pages, or one."""
    with open(path, encoding="utf-8") as fh:
        payload = json.load(fh)
    if isinstance(payload, list) and all(isinstance(p, list) for p in payload):
        return [item for page in payload for item in page]
    return payload


def record_red_checks_read(branch: str, head: str, checks_path: str,
                           thread_path: str) -> list:
    """`record_red_checks` off the files the Resolve step read: the head's
    check runs and the pull request's REST comment thread, every page of
    each. An unreadable file raises, and the step stops on it.

    Each canceled job's log is read as the sweep reads it (DRE-8177,
    DRE-7018), so a canceled part whose log shows a failed test is named
    here as it is there. A log this step's token cannot read keeps its run
    red, so a run the sweep sent is never refused for want of it. The
    Resolve step reads this reader's stdout as the
    run's note, so the log lines go to stderr."""
    runs = unfixable_checks._check_runs(_pages(checks_path))
    pr = {"headRefName": branch, "headRefOid": head, "comments": _pages(thread_path)}
    with contextlib.redirect_stdout(sys.stderr):
        failed_inside = reconcile._failed_inside({"number": branch}, runs, {})
    return record_red_checks(pr, runs, failed_inside)


def _plain_line(text: str) -> str:
    """One line of plain text: a file name or a check name reaches the run's
    prompt and the Report step's comment, and neither may break a line."""
    return " ".join(str(text).split())


def admit_record_fix(red: list, files, told_path: str) -> str:
    """What the Resolve step tells a fix run it admits on a record red on
    `red` (DRE-6571): the one line the run's prompt opens with. The record's
    path goes to `told_path`, one line, for the Report step to read."""
    record, _ = proof_record.find_record(files)
    checks = ", ".join(_plain_line(name) for name in red)
    if record:
        record = _plain_line(record)
        with open(told_path, "w", encoding="utf-8") as fh:
            fh.write(record + "\n")
        named = f"The record, {record}, is not your file"
    else:
        named = "The record this pull request adds is not your file"
    return (f"PROOF RECORD: this pull request is a proof record, and it is red "
            f"on {checks}. Fix those checks and nothing else. {named} — its "
            "rows are the proof run's to observe, so do not edit it. If the "
            "fix cannot be made without changing it, say so in the blocker "
            "file named in step 6 below instead.")


@dataclass(frozen=True)
class _Trigger:
    """What stands at the record's head and sends it back to the proof run:
    the critic's findings (DRE-5931) or the gate's decline (DRE-6488)."""
    at: datetime        # when it was posted; a receipt after it answers it
    reason: str         # the dispatch reason, before `sha7`
    stands: str         # what still stands, for the lines
    answer: tuple       # what a newer receipt answered, and what it is newer than
    again: str          # what the budget line says happened again
    exhausted: tuple    # the hold after two re-runs
    unanswered: tuple   # the hold after a re-run that finished
    gate: bool = False  # an unread record refuses only the gate's (DRE-6814)


def _number(card: dict) -> int:
    digits = (card.get("identifier") or "").rsplit("-", 1)[-1]
    return int(digits) if digits.isdigit() else 0


def _turn(now: datetime) -> int:
    """This pass's number on the sweep's clock."""
    return int(now.timestamp() // (PASS_MINUTES * 60))


#: ⌊2³² / φ⌋, odd — Knuth's multiplicative hash: a turn's golden-ratio
#: fraction of the ring, in 32 bits.
_GOLDEN = 2654435769


def _turned(ring: list, now: datetime) -> list:
    """`ring` begun at this turn's place on it (DRE-6464), so the candidates
    one pass read and refused are not the next pass's front. The place is the
    turn's golden-ratio fraction of the ring: consecutive turns step about
    0.618 of the way round, so a ring of up to four is read whole within two
    passes, whatever the turn. Because the multiplier is odd, on a steady
    cadence of k turns the start takes every 32-bit fraction a multiple of
    2^v apart (2^v the largest power of two in k), so every place on a ring
    under 2³² / k comes up — every turn, every second or every fourth alike.
    A fixed stride of three did not: at every second turn a ring of six or
    twelve read the same windows forever."""
    if not ring:
        return ring
    start = (_turn(now) * _GOLDEN % 2 ** 32) * len(ring) >> 32
    return ring[start:] + ring[:start]


#: The voices after a hold that cannot discharge it: anything else — a
#: `🔬 proof-observed` line or a console answer of any reading — leaves the
#: hold to the thread read.
_INERT = (spoken_thread.PIPELINE, spoken_thread.PERSON, spoken_thread.UNKNOWN)


def _answered_after_park(voices: list) -> tuple | None:
    """`(index, voice)` of his newest signed answer after the newest
    `🔬 proof-waiting` hold, when that hold names the CEO's press — else None."""
    holds = [i for i, v in enumerate(voices)
             if (v.body or "").lstrip().startswith(HOLD_MARK)]
    if not holds or CEO_PRESS not in _first_line(voices[holds[-1]].body):
        return None
    answers = [(i, v) for i, v in enumerate(voices)
               if i > holds[-1] and v.kind == spoken_thread.CEO_VIA_CONSOLE]
    return answers[-1] if answers else None


def _unchecked_after_hold(voices: list) -> bool:
    """Does a console answer the check could not RUN on follow the newest
    hold? `spoken_thread.UNCHECKED` is neither his answer nor a refused one
    (DRE-4153): it discharges nothing and returns nothing, and the line says
    so, rather than reading as a thread with no answer at all."""
    holds = [i for i, v in enumerate(voices)
             if (v.body or "").lstrip().startswith(HOLD_MARK)]
    return bool(holds) and any(v.kind == spoken_thread.UNCHECKED
                               for v in voices[holds[-1] + 1:])


UNCHECKED_NOTE = ("a console answer after it COULD NOT BE CHECKED (the "
                  "console's key could not be read) — it counts for nothing "
                  "until a pass that can check it")

#: What the re-run's held line adds for an open hold naming the CEO's press on
#: a card outside Green Light (DRE-7741): the sweep's `alarm_held_proofs`
#: alarms it, because the return branch reads Green Light only.
PRESS_OUTSIDE = (f"it names {CEO_PRESS} on a card in {{lane}}, not {RETURN_LANE} "
                 f"— the return branch reads {RETURN_LANE} only, so the sweep "
                 "alarms it for the operator")

#: Who lifted a time-only hold (DRE-7228), and why that was all it needed.
LIFTED_BY = "lifted by the proof dispatcher"
LIFTED_ONE = "the hold waited for that time and nothing else"
LIFTED_MANY = "the holds waited for those times and nothing else"
#: Why a lift that names cards was all it needed (DRE-8593).
LIFTED_CARDS = "each hold waited for its time or for its cards to be Done, and nothing else"


def _too_many(cards: list) -> str:
    """Why a card hold naming more cards than the dispatcher reads holds."""
    return (f"the hold names {len(cards)} cards, more than the {REARM_FIX_CARDS} a "
            "card hold is read for, so none is read")


def _cards_left(cards: list, states: dict, error: Exception | None = None) -> str:
    """Why a card hold still holds off `states` — each card not `Done` and its
    state, or not read — or "" when every card it names reads `Done`."""
    left = [card for card in cards if states.get(card) != SHIPPED_STATE]
    unread = f": {error}" if error is not None else ": Linear answered no card"
    return ", ".join(f"{card} is {states[card]}" if states.get(card)
                     else f"{card} could not be read{unread}" for card in left)


def _lifts_at(until: datetime | None) -> str:
    """` — lifts at <PT>` for a time-only hold still to come, else nothing."""
    return f" — lifts at {_pt(until)}" if until is not None else ""


def _held_first(why: str) -> _Refused:
    """How a first run is refused on a hold: condition 4, counted held."""
    return _condition(4, "hold", why, "held")


def _held_rerun(why: str) -> _Refused:
    """How a re-run is refused on a hold (DRE-7316), counted held."""
    return _Refused(f"re-run: {why}", "held")


_LIFTED_TIME = re.compile(rf"{re.escape(linear_ops.NOT_BEFORE)}([^\s,]+)")


def _lifted_at(voices: list) -> datetime | None:
    """The latest time an earlier pass's own lift named, when that lift is
    the newest `🔬 proof-observed` on the thread and no `🔬 proof-run`
    receipt follows it — a lift whose dispatch was never confirmed, so the
    re-run it owed is still the timed one (DRE-7316). Else None."""
    for voice in reversed(voices):
        line = _first_line(voice.body)
        if (voice.kind == spoken_thread.PIPELINE
                and proof_run_state.receipt(voice.body or "") is not None):
            return None
        if not line.startswith(OBSERVED_MARK):
            continue
        if voice.kind != spoken_thread.PIPELINE or LIFTED_BY not in line:
            return None
        times = [_when(t) for t in _LIFTED_TIME.findall(line)]
        times = [t for t in times if t is not None and t.tzinfo is not None]
        return max(times) if times else None
    return None


def _past_cause_hold(holds: list) -> list:
    """`holds` without the cause park's own holds — every one whose `needs`
    half opens `proof_cause_park.CAUSE_HOLD_OPENING` (DRE-6837). The record at
    the head decides instead; any other open hold still holds."""
    return [h for h in holds if not proof_cause_park.is_cause_hold(h)]


def _past_budget_hold(holds: list) -> list:
    """`holds` without the re-run budget's own hold — the `🔬 proof-waiting`
    whose observed half is `RERUN_EXHAUSTED_OBSERVED`,
    `GATE_EXHAUSTED_OBSERVED` or `BRANCH_EXHAUSTED_OBSERVED` (DRE-7740,
    DRE-9606). Read beside `_past_cause_hold`,
    once the record at the head is read: the budget check decides instead,
    and a re-arm event lets it run once more."""
    return [h for h in holds if not h.startswith(BUDGET_HOLDS)]


def _past_record_hold(holds: list) -> list:
    """`holds` without the record's own hold — every one
    `proof_record_pr.is_record_hold` reads, the hold the proof run's `decide`
    posts for a record whose blocking rows do not all wait (DRE-8451). Read
    beside `_past_cause_hold` and `_past_budget_hold`, once the record at the
    head is read: the record says what it waits on, and the re-arm, the
    re-run and the fix card decide instead."""
    return [h for h in holds if not proof_record_pr.is_record_hold(h)]


def _named_fixes(read) -> list:
    """The distinct cards the record's unmet rows name by `fix:` (DRE-7740)."""
    return list(dict.fromkeys(card for _, result in read.unmet
                              for card in proof_record.row_fixes(result)))


def _not_built_out(epic: dict) -> str | None:
    """Why an epic in a fix set is not built out, or None when it is
    (DRE-8250) — the sweep's reading of an epic blocker (`reconcile.
    _not_built_out`, DRE-6407) on the children the fix card's read carries:
    at least one child, none `epic_cap.buildable()`, no open child epic, and
    the children page read to the end — `epic_cap.counts_against_cap` false
    with roll-up parents counted, the one definition. Its state is read
    apart, so an epic closed at build-done (DRE-7948) reads the same."""
    children = epic_cap._children(epic)
    if children and not epic_cap.counts_against_cap(
            {**epic, "state": {"name": epic_cap.IN_PROGRESS}}, count_rollup_parents=True):
        return None
    if not children:
        return "it has no children"
    left = [c.get("identifier") or "?" for c in children if epic_cap.buildable(c)]
    if left:
        return f"a buildable child is open: {', '.join(left)}"
    if epic_cap._truncated(epic.get("children")):
        return "its children page was not read to the end"
    epics = [c.get("identifier") or "?" for c in children
             if epic_cap._is_open(c) and epic_cap._child_is_epic(c)]
    return f"an open child epic: {', '.join(epics) or 'unnamed'}"


def _build_card(child: dict) -> bool:
    """A child `epic_cap.buildable()` would count were it open — not an epic,
    not a proof, not marked for a person (DRE-8250). Its state is set aside,
    so a closed build card is told from a closed proof by the one definition."""
    return epic_cap.buildable({**child, "state": None})


def _identifiers(cards: list) -> str:
    return ", ".join(card.get("identifier") or "?" for card in cards)


def _filed_fixes(voices: list) -> list:
    """The distinct fix cards the pipeline's own holds on a failing build's
    spent budget name, `— needs <DRE-n> shipped` (DRE-7953), oldest first."""
    return list(dict.fromkeys(
        found.group(1) for v in voices if v.kind == spoken_thread.PIPELINE
        and (found := _FIX_SHIPPED.match(_first_line(v.body)))))


def _filed_for_record(relations: list, receipts: list) -> list:
    """The distinct cards on the proof's `blocks` relations that are fixes
    already filed against its record (DRE-8251), oldest relation first: each
    related after the proof's first `🔬 proof-run` receipt with a time — when
    the record began to exist — and in a state read and neither Canceled nor
    Duplicate. The epic's build cards were related before its first run, so
    they are never one. A relation with no time, or no receipt with one,
    finds none."""
    stamps = [when for when, _ in receipts if when is not None and when.tzinfo is not None]
    if not stamps:
        return []
    first, found = min(stamps), []
    for rel in _blocks({"nodes": relations}):
        issue = rel.get("issue") or {}
        card, when = issue.get("identifier"), _when(rel.get("createdAt"))
        lane = (issue.get("state") or {}).get("name")
        if (card and lane and lane not in GONE_STATES and when is not None
                and when.tzinfo is not None and when > first):
            found.append((when, card))
    return list(dict.fromkeys(card for _, card in sorted(found)))


def _plain_not_met(result: str) -> bool:
    """Is this unmet row a plain `Not met.` (DRE-7953)? It opens `Not met.`
    (markup and backticks stripped, as the record's readers strip them), is
    no history row, no wording-only row (`proof_record.row_wording`, which
    the critic may accept — DRE-9606) and names no `fix:` — a `Not observed.`
    row, waiting or caused, opens otherwise. The build fails it, and no
    reading changes that."""
    return (_NOT_MET.match(proof_record._plain(result).replace("`", "")) is not None
            and proof_record.row_history(result) is None
            and not proof_record.row_wording(result)
            and not proof_record.row_fixes(result))


def _beside_plain(read) -> bool:
    """Is every unmet row that is not a plain `Not met.` (`_plain_not_met`)
    one the gate closes with or the critic may accept (DRE-9606) — a gap row
    (`proof_record.gap_rows`: a cause row or a history row) or a wording-only
    row (`proof_record.row_wording`)? A waiting row, or one none of those
    readers recognizes, is not: such a record files no fix card."""
    return all(_plain_not_met(result) or proof_record.row_wording(result)
               or proof_record.gap_rows(read._replace(unmet=[(criterion, result)]))
               for criterion, result in read.unmet)


def _defects(read) -> list:
    """The criteria of the record's plain `Not met.` rows — the rows a spent
    budget's fix card carries (DRE-7953), and only those (DRE-9606): a gap
    row beside them is the gate's to close with, and a wording-only row the
    critic's to accept."""
    return [criterion for criterion, result in read.unmet if _plain_not_met(result)]


def _marked(card: dict) -> bool:
    """Does the card's lane window show the budget's hold marked with the head
    its record was read at (`SPENT_AT`, DRE-7787) — the cards
    `LinearReads.lane` reads relation times for? Any marked hold in the window
    says yes, in any wording (DRE-9606): which hold the lane skip reads is
    `spent_on_the_lane`'s, off the newest hold alone."""
    for comment in linear_ops.window_nodes(card.get("comments")):
        line = _first_line(comment.get("body"))
        if line.startswith(BUDGET_HOLDS) and _SPENT_AT.search(line):
            return True
    return False


def _blocks(page: dict | None) -> list:
    """The `blocks` relations of an inverse-relation page — cards that block
    this one."""
    return [rel for rel in ((page or {}).get("nodes") or [])
            if rel.get("type") == "blocks"]


def _related_since(card: dict, at) -> bool:
    """Is a card on the proof's `blocks` relations, as the lane read carries
    them, related after `at` — the marked hold's time (DRE-8156)? Relations
    not read to the end, a relation with no time, or a hold with none, read
    as yes: unread never spares the read. A card the lane read carries no
    relation page for is read off its hold alone, as DRE-7787 wrote it —
    `LinearReads.lane` gives every marked card one."""
    page = card.get("inverseRelations")
    if page is None:
        return False
    if prose_blockers.relations_unknown(card):
        return True
    held = _when(at)
    for rel in _blocks(page):
        when = _when(rel.get("createdAt"))
        if held is None or when is None or when > held:
            return True
    return False


def _pipeline_note(body: str) -> bool:
    """Is this `🔬 proof-observed` one the pipeline writes itself — the time
    lift (`LIFTED_BY`), the return step's record of the CEO's answer
    (`CEO_ANSWERED`) or the record's note retiring the holds it supersedes
    (`proof_record_pr.RETIRED_BY`, DRE-8680)? Read off the wording, never the
    author (DRE-7740)."""
    text = _first_line(body)[len(OBSERVED_MARK):].strip()
    return (LIFTED_BY in (body or "") or text.startswith(CEO_ANSWERED)
            or proof_record_pr.RETIRED_BY in (body or ""))


#: `OPERATOR_PRESS`, a waiting row's event that names the operator's press
#: (DRE-6837), is `proof_record_pr`'s, imported above (DRE-8440).

#: Every `needs` wording this dispatcher defines for a hold, by who it waits
#: on (DRE-7739). The operator's: the nine holds that stop a proof for an
#: operator's reading — the first run's two
#: dispatches spent, under each trigger — the critic's, the gate's, and the
#: record on its branch's (DRE-9606) — the two re-runs spent or a re-run
#: that finished and answered nothing, the two timed re-runs spent
#: (DRE-7316), and the three re-checks spent (DRE-7951). A record's gap rows
#: wait on nobody since DRE-7953 — the gate merges the record — so the
#: history rows' operator's-decision hold (DRE-7740) is gone. An event's: the
#: time-only clause this phase lifts itself (DRE-7228), and the fix card a
#: failing build's spent budget filed, shipped (DRE-7953). A waiting row's own event — a
#: date, a run to come, the operator's press — is no longer a hold's wording
#: at all: every waiting hold is time-only and lifts itself (DRE-7951), so
#: `OPERATOR_PRESS` is in neither tuple. The sweep's held-for-
#: operator read (`reconcile._held_for_operator`) reads `OPERATOR_NEEDS`
#: itself, never a copy: before this, seven of eight budget-spent holds were
#: filed as event waits and never alarmed. A `*_NEEDS` wording in neither
#: tuple fails `tests/test_hand_work_age.py`, which names it.
OPERATOR_NEEDS = (EXHAUSTED_NEEDS,
                  RERUN_EXHAUSTED_NEEDS, RERUN_UNANSWERED_NEEDS,
                  GATE_EXHAUSTED_NEEDS, GATE_UNANSWERED_NEEDS,
                  BRANCH_EXHAUSTED_NEEDS, BRANCH_UNANSWERED_NEEDS,
                  TIMED_EXHAUSTED_NEEDS, RECHECK_EXHAUSTED_NEEDS)
EVENT_NEEDS = (linear_ops.NOT_BEFORE, FIX_SHIPPED_NEEDS)

#: The spent-budget hold DRE-7953 posts when it files a fix card, by its
#: needs half: a run before that card ships reads the same failure.
_CARDS_SHIPPED = re.compile(r"^DRE-\d+(?:, DRE-\d+)* shipped")


def _own_needs() -> tuple:
    """The dispatcher's own needs wordings, discovered off the module and
    never listed (DRE-7967): `OPERATOR_PRESS` and every module-level string
    constant whose name ends `_NEEDS`, each a pattern anchored at the start of
    a hold's needs half, its `{…}` fields matching any text. A wording added,
    renamed or retired is read as it stands. `OPERATOR_NEEDS` is no part of
    it: it is the alarm's, and the chase reads more than the alarm does."""
    wordings = [OPERATOR_PRESS] + [value for name, value in vars(sys.modules[__name__]).items()
                                   if name.endswith("_NEEDS") and isinstance(value, str)]
    return tuple(re.compile("^" + ".*?".join(re.escape(part) for part in
                                            re.split(r"\{[^{}]*\}", wording)))
                 for wording in wordings)


def _needs_half(line: str) -> str:
    """A hold line's needs half — the text after its last `— needs` — or ""."""
    _, mark, needs = line.rpartition(proof_record._NEEDS)
    return needs.strip() if mark else ""


#: The card ids a card hold's needs half opens with (DRE-8593), joined by
#: `, ` or `and`; whatever follows them is the writer's and is not read.
_CARD_IDS = re.compile(r"^DRE-\d+\b(?:(?:, (?:and )?| and )DRE-\d+\b)*")


def _read_another_way(line: str) -> bool:
    """Is this hold one the dispatcher reads by its own rule — time-only,
    naming `CEO_PRESS`, a cause or history hold, the record's own hold
    (DRE-8451), waiting for fix cards to ship, or one whose needs half opens
    one of the dispatcher's own wordings (`_OWN_NEEDS`)?"""
    if CEO_PRESS in line or proof_record.time_only(line) is not None:
        return True
    if proof_cause_park.is_cause_hold(line) or proof_record_pr.is_record_hold(line):
        return True
    needs = _needs_half(line)
    return bool(_CARDS_SHIPPED.match(needs)) or any(own.match(needs) for own in _OWN_NEEDS)


def _card_hold(line: str) -> list:
    """The card ids a card hold waits on (DRE-8593), or [] for any other
    line. A card hold is an open hold whose needs half opens with one or more
    `DRE-<n>` ids, joined by `, ` or `and`, and that the dispatcher reads no
    other way (`_read_another_way`). Only the ids it opens with are read:
    anything after them is the writer's explanation."""
    line = _first_line(line)
    if not line.startswith(HOLD_MARK) or _read_another_way(line):
        return []
    opening = _CARD_IDS.match(_needs_half(line))
    return list(dict.fromkeys(re.findall(r"DRE-\d+", opening.group(0)))) if opening else []


def _is_event_hold(line: str) -> bool:
    """Is this open hold one that nothing in the pipeline lifts or answers by
    itself (DRE-7967)? Not a time-only hold (`_lift_or_hold` lifts it), not
    one naming `CEO_PRESS`, not a cause or history hold, not the record's
    own hold — the record, not a person, decides what it waits on (DRE-8451)
    — not one whose needs half opens one of the dispatcher's own wordings
    (`_OWN_NEEDS`), not one that waits for fix cards to ship, and not a card
    hold (`_card_hold`), which lifts itself once its cards are Done
    (DRE-8593)."""
    line = _first_line(line)
    if not line.startswith(HOLD_MARK) or _read_another_way(line):
        return False
    return not _card_hold(line)


def _where(source: RecordSource) -> str:
    """How a line names the record: its pull request, or its branch."""
    return f"#{source.number}" if source.kind == PULL_SOURCE else source.branch


class _Pass:
    def __init__(self, repo, slug, *, live, linear, read, find_pr, run_state,
                 release, fire, voices, now, find_record, read_record,
                 shadow_model="", file_fix=None, gh=None):
        self.repo, self.slug, self.live = repo, slug, live
        #: The `gh` argv seam `proof_record_pr.open_left` writes with
        #: (DRE-9603): None is `proof_record._gh`, the step's `GH_TOKEN`, and
        #: its one read then goes out on `GH_READ_TOKEN`; injected, the tests'
        #: fake makes both.
        self.gh = gh
        #: The fix card's filer (DRE-7953), `proof_gap.file_fix_card` unless
        #: the tests inject one.
        self.file_fix = file_fix or proof_gap.file_fix_card
        self.shadow_model = shadow_model
        self.linear, self.read, self.find_pr = linear, read, find_pr
        self.find_record, self.read_record = find_record, read_record
        self.run_state, self.release, self.fire = run_state, release, fire
        self.voices, self.now = voices, now
        self.tally = Tally()
        #: The unread-note replies this pass posted or would post (DRE-7743),
        #: so a note the lane read and the thread read both see is answered once.
        self.answered: set = set()
        #: Each proof's `blocks` relations `_filed_against` read this pass, or
        #: the error that stopped the read (DRE-8251): a failing build's spent
        #: budget looks in them for a fix already filed before it files one.
        self.relations: dict = {}
        #: Each card's thread as this pass read it (DRE-8440): the branch
        #: source dates its record by the newest receipt on it, and the
        #: re-run reads it again — one request either way.
        self.threads: dict = {}
        #: Each record branch's head the DRE-7787 shortcut read this pass.
        self.branch_heads: dict = {}
        #: The token a fix in a sibling repo is read with, and why each
        #: sibling repo did not read this pass, "" when it did (DRE-9468) —
        #: one probe per repo.
        self.sibling_token = os.environ.get(SIBLING_READ_TOKEN) or ""
        self.repos_seen: dict = {}
        #: The states of the cards the Hand-work lane's card holds name, read
        #: once this pass (`read_card_holds`, DRE-8593); None when that read
        #: failed.
        self.lane_states: dict | None = {}

    # -- the reads every candidate shares (conditions 2 and 3) ------------- #

    def _epic_and_blockers(self, card: dict) -> dict:
        ident = card["identifier"]
        try:
            issue = self.linear.card(ident)
        except Exception as error:  # noqa: BLE001 — unread is never eligible
            raise _condition(2, "epic", f"the card's epic and relations could "
                                        f"not be read: {error}")
        parent = issue.get("parent") or {}
        epic_state = (parent.get("state") or {}).get("name")
        if not parent:
            raise _condition(2, "epic", "the card has no parent epic")
        if epic_state not in EPIC_ACTIVE:
            raise _condition(2, "epic", f"its epic {parent.get('identifier')} "
                                        f"is {epic_state}, not "
                                        f"{' or '.join(EPIC_ACTIVE)}")
        if prose_blockers.relations_unknown(issue):
            raise _condition(3, "blockers", "its blocking relations could not "
                                            "be read to the end")
        open_ = prose_blockers.relation_blockers(issue)
        if open_:
            states = prose_blockers.blocker_states(issue)
            named = ", ".join(f"{b} is {states[b]}" for b in sorted(open_))
            raise _condition(3, "blockers", f"not every blocker is terminal — {named}")
        return issue

    def _thread(self, card: dict):
        ident = card["identifier"]
        if ident in self.threads:
            return self.threads[ident]
        try:
            comments, viewer = self.linear.thread(ident)
            voices = self.voices(comments, viewer, card=ident)
        except Exception as error:  # noqa: BLE001
            raise _condition(4, "hold", f"the thread could not be read, so no "
                                        f"hold can be ruled out: {error}")
        self._answer_unread(ident, voices)
        self.threads[ident] = comments, viewer, voices
        return self.threads[ident]

    def _answer_unread(self, ident: str, voices: list) -> None:
        """Answer each note opening `🔬 proof-observed` without its colon
        that the thread has not answered yet, once (DRE-7743): one
        `proof_record.unread_reply` line under the pipeline's key. The note
        still discharges nothing; the reply says so on the card, where the
        person who wrote it reads. Not live, `would:` and nothing written; a
        reply not posted is a failure of the pass, and the card is read on."""
        for voice in proof_record.unanswered_notes(voices):
            reply = proof_record.unread_reply(voice)
            if (ident, reply) in self.answered:
                continue
            self.answered.add((ident, reply))
            if not self.live:
                print(f"would: answer {ident} — {reply}")
                continue
            try:
                linear_ops.cmd_comment(ident, reply)
            except Exception as error:  # noqa: BLE001
                self.tally.failures.append(f"{ident}: the unread-note reply "
                                           f"could not be posted: {error}")
                _say(ident, f"ERROR: the unread-note reply could not be posted: {error}")
                continue
            _say(ident, f"answered: {reply}")

    # -- a first run -------------------------------------------------------- #

    def held_on_the_lane(self, card: dict) -> str | None:
        """Condition 4 off the lane read, at no request (DRE-6464): a
        `needs-human` label, or a `🔬 proof-waiting` hold the card's comment
        window shows with nothing after it that could discharge it — the
        refusal line `first_run` would name. None leaves the card to the
        reads. The window is the newest comments, so anything after a hold it
        shows is in it; a hold older than the window is the reads' to find.

        The record's own hold (`proof_record_pr.is_record_hold`) is the
        thread read's, which reads the record and decides (DRE-8451): it is
        read past here, and the re-run budget's hold beside it, as
        `first_run` reads past them over the record on its branch. A card
        with nothing else open is left to the reads.

        A card hold (`_card_hold`, DRE-8593) is judged off the states
        `read_card_holds` read for the whole lane: every card `Done`, or not
        read, and the thread read decides; any other state, and the line
        names each card and its state."""
        if "needs-human" in _labels(card):
            return "it carries needs-human"
        shown = self._window_hold(card)
        if shown is None:
            return None
        line, voices, either = shown
        until = proof_record.time_only(line)
        if until is not None and until <= self.now:
            return None  # a time that has passed: the thread read may lift it
        cards = _card_hold(line)
        if len(cards) > REARM_FIX_CARDS:
            return f"held by {line} — {_too_many(cards)}"
        if cards:
            states = self.lane_states
            if states is None or any(c not in states for c in cards):
                return None  # not read: the thread read reads them
            left = _cards_left(cards, states)
            return f"held by {line} — {left}" if left else None
        partial = linear_ops.window_is_partial(card.get("comments"))
        if self._chase(proof_record.open_holds_at(voices, discharge=either), voices,
                       unseen=partial, kinds=either):
            return None  # a chase the window shows owed: the thread read decides
        return f"held by {line}{_lifts_at(until)}"

    def _window_hold(self, card: dict) -> tuple | None:
        """`(line, voices, either)` for the open hold the card's lane window
        decides on — its newest hold, or the newest past the record's own
        hold and the budget's beside it — with nothing after it that could
        discharge it; None when the window leaves it to the reads."""
        window = linear_ops.window_nodes(card.get("comments"))
        try:
            voices = self.voices(window, None, card=card["identifier"])
        except Exception:  # noqa: BLE001 — unread rules nothing out
            return None
        self._answer_unread(card["identifier"], voices)
        marks = [i for i, v in enumerate(voices)
                 if (v.body or "").lstrip().startswith(HOLD_MARK)]
        if not marks:
            return None
        if any(v.kind not in _INERT
               or (v.body or "").lstrip().startswith(OBSERVED_MARK)
               for v in voices[marks[-1] + 1:]):
            return None
        # No viewer, so every voice is UNKNOWN — the pipeline's or a person's.
        # Read as either, a `🔬 proof-observed` discharges and a receipt
        # counts: the holds left open are never older than the thread read's.
        either = (spoken_thread.PIPELINE, spoken_thread.PERSON, spoken_thread.UNKNOWN)
        line = _first_line(voices[marks[-1]].body)
        held = [h for h, _ in proof_record.open_holds_at(voices, discharge=either)]
        if any(proof_record_pr.is_record_hold(h) for h in held):
            rest = _past_budget_hold(_past_record_hold(held))
            if not rest:
                return None  # the record decides: the thread read reads it
            line = rest[-1]
        return line, voices, either

    def read_card_holds(self, cards: list) -> None:
        """The states of every card a card hold in the lane names (DRE-8593),
        in ONE request, as `LinearReads.lane` reads the marked cards'
        relations: for each card whose window's deciding hold
        (`_window_hold`) is a card hold naming at most `REARM_FIX_CARDS`
        cards. No such hold, no request; a failed request leaves
        `lane_states` None, so no card is named held on its account."""
        named = []
        for card in cards:
            if "needs-human" in _labels(card):
                continue
            shown = self._window_hold(card)
            ids = _card_hold(shown[0]) if shown else []
            if len(ids) <= REARM_FIX_CARDS:
                named.extend(ids)
        named = list(dict.fromkeys(named))
        self.lane_states = {}
        if not named:
            return
        try:
            self.lane_states = self.linear.states(named)
        except Exception as error:  # noqa: BLE001 — unread spares no read
            self.lane_states = None
            print(f"{PREFIX} the states of {', '.join(named)}, named by card holds, "
                  f"could not be read — each is left to the thread read: {error}")

    def _chase(self, held: list, voices: list, *, unseen: bool = False,
               kinds: tuple = (spoken_thread.PIPELINE,)) -> tuple | None:
        """`(line, at)` of the card's OLDEST open event hold when a chase is
        owed on it (DRE-7967), else None. Owed when every open hold is an
        event hold, the oldest has stood the `proof-waiting` row's
        `chase_after_hours`, no `chase` receipt is newer than the oldest, and
        no receipt of any count is newer than the newest — one chase per
        standing hold, so a copy posted later buys none. A time that cannot
        be read is never owed. The lane read asks the same over its window,
        so it names held only a card the thread read would refuse too; with
        `unseen` — a window that may hide an older hold — the age is not read,
        and the thread read weighs it. A receipt counts only from a voice of
        `kinds`, the pipeline's alone unless told otherwise: the lane read's
        voices are all UNKNOWN, and it counts those too, so a chased card
        stays named held at no read (DRE-6464)."""
        if not held or not all(_is_event_hold(line) for line, _ in held):
            return None
        times = [_when(at) for _, at in held]
        if any(t is None for t in times):
            return None
        oldest, newest = min(times), max(times)
        if not unseen and hold_deadline.phase(CHASE_TAG, oldest, self.now) == hold_deadline.WAITING:
            return None
        for voice in voices:
            got = (proof_run_state.receipt(voice.body or "")
                   if voice.kind in kinds else None)
            if got is None:
                continue
            when = _when(voice.created_at)
            if when is None or when > newest or (got.count == CHASE_COUNT and when > oldest):
                return None
        return held[times.index(oldest)][0], oldest

    def _chased(self, ident: str, line: str, at: datetime) -> tuple:
        """The chase's line and its `(reason, count)` (DRE-7967)."""
        after = hold_deadline.load()[CHASE_TAG]["chase_after_hours"]
        stood = int((self.now - at).total_seconds() // 3600)
        _say(ident, f"chase: the event hold of {_pt(at)} has stood {stood}h, past "
                    f"its {after:g}h — {proof_record._cut(line, 120)}")
        return CHASE_REASON.format(at=_pt(at)), CHASE_COUNT

    def first_run(self, card: dict) -> tuple:
        """`(reason, count)` for an eligible first-run candidate, or raises
        `_Refused` naming the first condition that fails. A card whose every
        open hold is an event hold owed its chase (`_chase`, DRE-7967) skips
        the hold's condition 4 and the budget's condition 6."""
        ident = card["identifier"]
        issue = self._epic_and_blockers(card)
        if "needs-human" in _labels(card):
            raise _condition(4, "hold", "it carries needs-human", "held")
        comments, viewer, voices = self._thread(card)
        held = proof_record.open_holds_at(voices)
        chase = self._chase(held, voices)
        lines = [line for line, _ in held]
        # The record's own hold is read past only once the record is read on
        # its branch (DRE-8451), so condition 4 waits for that read; a card
        # that does not go there is held on it here, as before.
        recorded = any(proof_record_pr.is_record_hold(line) for line in lines)
        lifted = None
        if held and chase is None and not recorded:
            lifted = self._lift_or_hold(ident, lines, voices)

        got = self.run_state(self.repo, ident, comments, viewer,
                             read=self.read, now=self.now)
        why = "; ".join(got.lines)
        # A run that died, or never began, after an earlier run left the
        # record on its branch is read as a finished one (DRE-9466): the
        # record's hold it leaves behind asks for the run it did not do.
        source = (self._dead_on_branch(card) if recorded and chase is None
                  and got.state in RERUN_AGAIN else None)
        if recorded and got.state != "finished" and source is None:
            self._lift_or_hold(ident, lines, voices)
        if got.state == "someone-else":
            raise _condition(5, "run", why, "someone_else")
        if (got.state == "finished" or source is not None) and chase is None:
            # A first run that finished left its record on its branch with no
            # pull request (DRE-8440): the re-run's rules read it there.
            if source is None:
                source = self._finished_on_branch(card, why)
            else:
                _say(ident, f"run: {why} — the record's hold is read past, and "
                            f"the record on {source.branch} decides")
            if recorded:
                # ...and with it read, the record's hold and the re-run
                # budget's are read past, as `rerunning` reads them (DRE-8451).
                rest = _past_budget_hold(_past_record_hold(lines))
                lifted = self._lift_or_hold(ident, rest, voices) if rest else None
            return self._rerun(card, source, None, self._branch_trigger(source),
                               source.text, voices, got, lifted)
        if got.state not in FREE:
            raise _condition(5, "run", why, "running")

        if chase is not None:
            self._released(issue, ident)
            return self._chased(ident, *chase)
        reason = self._budget(card, got, voices)
        merged = self._released(issue, ident)
        self._observable(issue, ident, voices, merged)
        return reason, FIRST_COUNT.format(n=got.dispatches + 1)

    def _finished_on_branch(self, card: dict, why: str) -> RecordSource:
        """The branch source of a Hand-work card whose run reads `finished`
        (DRE-8440), or condition 5's refusal as before when there is none to
        read: no record branch, no record on it, or a record pull request
        open. A record that can merge is opened (`_open_left`, DRE-9603):
        this is the one caller of `_held_back` that knows the run has ended,
        and so the one that opens. A record with no judged row is
        `BRANCH_NOTHING_HELD`'s; one with a blocking row is read on."""
        try:
            source, _ = self._source(card)
        except _Refused as refusal:
            if isinstance(refusal, _BranchUnread) and refusal.added is not None:
                self._no_record(card, refusal)
            raise _condition(5, "run", f"{why}; {_said(refusal)}", "running")
        if source.kind != BRANCH_SOURCE:
            raise _condition(5, "run", why, "running")
        self._open_left(card, source)
        self._held_back(source)
        return source

    def _open_left(self, card: dict, source: RecordSource) -> None:
        """A finished run's branch record that can merge
        (`proof_record_pr.can_merge`): its pull request opened, reopened or
        kept open by `proof_record_pr.open_left` (DRE-9603), live as the pass
        is, and the card refused `BRANCH_OPENED`, counted held. Nothing is
        posted on the card: the pull request's `opened` event starts the
        critic. The record's body goes in with the create, so a refusal opens
        nothing: it goes in `tally.failures` and the card is refused, and the
        next pass reads the record on its branch and tries again. A record
        that cannot merge returns, for `_held_back` to read."""
        if not proof_record_pr.can_merge(source.text).ok:
            return
        ident = card["identifier"]
        try:
            word = proof_record_pr.open_left(
                self.repo, ident, proof_record_pr.CARD_URL.format(identifier=ident),
                card.get("title") or ident, source.text, live=self.live, gh=self.gh)
        except Exception as error:  # noqa: BLE001 — one refused write stops no other card
            said = proof_record._one_line(error)
            self.tally.failures.append(f"{ident}: the record pull request on "
                                       f"{source.branch} could not be opened: {said}")
            raise _Refused(f"re-run: the record on {source.branch} at {source.head[:7]} can "
                           f"merge — its pull request could not be opened: {said}; the "
                           "next pass tries again")
        raise _Refused(BRANCH_OPENED.format(branch=source.branch, sha7=source.head[:7],
                                            word=word if self.live else "would open"),
                       "held")

    def _no_record(self, card: dict, unread: _BranchUnread) -> None:
        """A record branch that adds no record, or two or more (DRE-9598):
        one plain comment opening `BRANCH_NO_RECORD_COMMENT`'s first line,
        told once per head (`_tell_once`), and the card named on the pass's
        closing line. Its refusal stands: nothing is dispatched for it."""
        ident = card["identifier"]
        _, _, voices = self._thread(card)
        rest = BRANCH_NO_RECORD_COMMENT.split("\n\n", 1)[1]
        self._tell_once(ident, voices, unread.what, rest)
        if ident not in self.tally.no_record:
            self.tally.no_record.append(ident)

    def _dead_on_branch(self, card: dict) -> RecordSource | None:
        """The branch source of a card carrying the record's hold whose run
        reads `dead` or `never-started` (DRE-9466), read as
        `_finished_on_branch` reads a finished one — or None when there is
        none to read: no record branch, no record on it, a read that raised,
        or a record pull request open. Then the record's hold holds, as
        before."""
        try:
            source, _ = self._source(card)
        except _Refused:
            return None
        if source.kind != BRANCH_SOURCE:
            return None
        self._held_back(source)
        return source

    def _lift_or_hold(self, ident: str, holds: list, voices: list,
                      refuse: Callable = _held_first,
                      times: dict | None = None) -> datetime | None:
        """Condition 4 over the open holds (DRE-7228): when every one is met
        — time-only (`proof_record.time_only`) with its time at or before the
        pass's `now`, or a card hold (`_card_hold`) whose every card reads
        `Done` (DRE-8593) — one `🔬 proof-observed` lifts them, the card goes
        on, and the latest time lifted is returned, None when no time was;
        otherwise `refuse(why)` is raised, naming the hold that still holds.
        One note lifts every open hold but the CEO's press, so a met hold
        beside any other is never lifted. The cards are read only when every
        hold no read can lift is a time hold, in one request for them all.
        The re-run branch passes its own `refuse` (DRE-7316), and `times` for
        a prose waiting hold it reads as lifting itself (DRE-7951); the rule
        is this one."""
        times = times or {}
        timed = [(h, times.get(h) or proof_record.time_only(h)) for h in holds]
        standing = [(h, t) for h, t in timed if t is None or t > self.now]
        named = {h: cards for h, t in standing if t is None and (cards := _card_hold(h))}
        other = [h for h, t in standing if t is None and h not in named]
        said = self._cards_unmet(named) if named and not other else {}
        standing = [(h, t) for h, t in standing if said.get(h) != ""]
        if not standing:
            cards = list(dict.fromkeys(c for h in holds for c in named.get(h, ())))
            self._lift(ident, holds, refuse, times, cards)
            stamps = [t for _, t in timed if t is not None]
            return max(stamps) if stamps else None
        untimed = other or [h for h, t in standing if t is None]
        if untimed:
            line, until = untimed[-1], None
        else:
            line, until = max(standing, key=lambda pair: pair[1])
        why = f" — {said[line]}" if said.get(line) else ""
        note = f"; {UNCHECKED_NOTE}" if _unchecked_after_hold(voices) else ""
        raise refuse(f"held by {line}{why}{_lifts_at(until)}{note}")

    def _cards_unmet(self, named: dict) -> dict:
        """For each card hold in `named` (hold → its cards), why it still
        holds — or "" when every card it names reads `Done` (DRE-8593). A
        hold naming more than `REARM_FIX_CARDS` cards is not read, and the
        rest are read in one request: a card in any other state, `Canceled`
        and `Duplicate` included, or one not read, holds."""
        said = {h: _too_many(cards) for h, cards in named.items()
                if len(cards) > REARM_FIX_CARDS}
        read = list(dict.fromkeys(c for h, cards in named.items() if h not in said
                                  for c in cards))
        if not read:
            return said
        try:
            states, error = self.linear.states(read), None
        except Exception as failed:  # noqa: BLE001 — unread is never Done
            states, error = {}, failed
        for h, cards in named.items():
            if h not in said:
                said[h] = _cards_left(cards, states, error)
        return said

    def _lift(self, ident: str, holds: list, refuse: Callable = _held_first,
              times: dict | None = None, cards: list = ()) -> None:
        """Post the one `🔬 proof-observed` that lifts time-only holds whose
        times have passed, under the pipeline's key — a prose waiting hold
        read as lifting itself (`times`, DRE-7951) quoted by its time, as a
        stamped one is, and each card a card hold waited on named
        `DRE-<n> Done` beside them (DRE-8593). Not live, `would:` and nothing
        written; a note not posted is a failure of the pass, and the card is
        held on it."""
        times = times or {}
        clauses = list(dict.fromkeys(proof_record.time_only_clause(h)
                                     or _not_before(times[h]) for h in holds
                                     if h in times or proof_record.time_only(h)))
        said = ([f"{', '.join(clauses)} {'has' if len(clauses) == 1 else 'have'} passed"]
                if clauses else [])
        said += [", ".join(f"{card} {SHIPPED_STATE}" for card in cards)] if cards else []
        why = (LIFTED_CARDS if cards else LIFTED_ONE if len(clauses) == 1 else LIFTED_MANY)
        text = f"{'; '.join(said)} (read at {_pt(self.now)}) — {LIFTED_BY}; {why}"
        if not self.live:
            print(f"would: lift {ident} — {text}")
            return
        try:
            linear_ops.cmd_proof_observed(ident, text)
        except Exception as error:  # noqa: BLE001
            self.tally.failures.append(f"{ident}: the lift could not be posted: {error}")
            met = "what it waited for has come" if cards else "its time has passed"
            raise refuse(f"held by {holds[-1]} — {met}, and the "
                         f"lift could not be posted: {error}")
        _say(ident, f"lifted: {text}")

    def _budget(self, card: dict, got, voices: list) -> str:
        """Condition 6: the reason this dispatch spends, or the refusal."""
        ident = card["identifier"]
        if got.dispatches >= FIRST_RUN_BUDGET:
            self._hold_once(ident, voices, EXHAUSTED_OBSERVED, EXHAUSTED_NEEDS)
            raise _condition(6, "budget", f"{got.dispatches} first-run "
                                          "dispatches and none finished — "
                                          "never dispatched again by this "
                                          "phase", "held")
        if got.dispatches == 0 or got.state == "none":
            return FIRST_REASON
        if got.state == "never-started":
            at = got.receipts[-1].at if got.receipts else "an unknown time"
            return NEVER_STARTED_REASON.format(at=at)
        found = next((m for line in got.lines if (m := _DEAD.match(line))), None)
        run = found.group(1) if found else f"run {got.run_id} ended with no record"
        return DEAD_REASON.format(run=run)

    def _hold(self, ident: str, observed: str, needs: str) -> None:
        if not self.live:
            print(f"would: hold {ident} — {observed}")
            return
        try:
            linear_ops.cmd_proof_waiting(ident, observed, needs)
        except Exception as error:  # noqa: BLE001
            self.tally.failures.append(f"{ident}: the hold could not be posted: {error}")
            _say(ident, f"ERROR: the hold could not be posted: {error}")

    def _hold_once(self, ident: str, voices: list, observed: str,
                   needs: str, *, open_only: bool = False) -> None:
        """`_hold`, unless the thread already carries this exact hold line —
        with `open_only`, unless an open copy of it stands (DRE-7740: the
        re-run budget's hold comes back once a re-armed run is spent)."""
        line = linear_ops.proof_waiting_line(observed, needs)
        posted = (_open_holds(voices) if open_only
                  else [_first_line(v.body) for v in voices])
        if not any(held.startswith(line) for held in posted):
            self._hold(ident, observed, needs)

    def _released(self, issue: dict, ident: str) -> dict:
        """Condition 7: the release carrying the siblings' merges is live.
        On `ready` the reading is printed, one `proof-release:` line per line
        and naming the card, so the dispatch it allows has a line a proof
        record can quote (DRE-6516); any other state is the refusal's line.
        Returns each merged build card's `mergedAt` as read, by card, for
        condition 8 (DRE-8439)."""
        siblings = [c for c in ((issue.get("parent") or {}).get("children")
                                or {}).get("nodes") or []
                    if c.get("identifier") != ident
                    and not proof_and_demo.is_proof(c.get("title") or "")]
        merges, merged_at = [], {}
        for sibling in siblings:
            other = sibling["identifier"]
            if (sibling.get("state") or {}).get("name") not in prose_blockers.TERMINAL:
                continue
            slug = reconcile.card_repo(sibling)
            if slug != self.slug:
                _say(other, f"unchecked — its repo: label names {slug or 'no repo'}, "
                            f"not {self.slug}; its release is not this repo's to read")
                continue
            try:
                pr = self.find_pr(other)
            except Exception as error:  # noqa: BLE001 — unread is never ready
                raise _condition(7, "release", f"unknown — the pull request "
                                               f"for {other} could not be read: "
                                               f"{error}")
            if card_pr.pr_state(pr) != card_pr.MERGED:
                continue
            sha = (pr.get("mergeCommit") or {}).get("oid")
            if not sha:
                raise _condition(7, "release", f"unknown — #{pr.get('number')} "
                                               f"for {other} names no merge commit")
            merges.append(proof_release.Merge(other, pr["number"], sha, []))
            merged_at[other] = pr.get("mergedAt")
        got = self.release(self.repo, merges, read=self.read)
        if got.state != "ready":
            raise _condition(7, "release", "; ".join(got.lines),
                             "waiting" if got.state == "waiting" else "refused")
        for line in got.lines:
            print(f"{proof_release.TAG}: {ident} — {line}")
        return merged_at

    def _observable(self, issue: dict, ident: str, voices: list,
                    merged_at: dict) -> None:
        """Condition 8 (DRE-8439): the card's `Observe after:` line, when it
        carries one, names a time at or before the pass's. Before it, one
        time-only hold and a refusal counted held; a line that does not
        parse, or a merge time that cannot be read, a refusal and one plain
        comment (`_tell_once`). A card with no line goes on."""
        try:
            found = proof_and_demo.observe_after(issue.get("description") or "")
        except proof_and_demo.ObserveAfterMalformed as error:
            self._tell_once(ident, voices, *malformed_told(error.line))
            raise _condition(8, "observe after", f"its line does not parse — "
                                                 f"“{error.line}” — and the proof "
                                                 "is not started until it is fixed")
        if found is None:
            return
        released_at = found.at
        if released_at is None:
            released_at = self._released_at(ident, voices, found, merged_at)
        at = proof_and_demo.observable_at(found, released_at)
        if at <= self.now:
            return
        observed = OBSERVE_AFTER_HELD.format(at=_pt(at), line=found.line)
        self._hold_once(ident, voices, observed,
                        _not_before(at.astimezone(proof_and_demo.PACIFIC)))
        raise _condition(8, "observe after", f"its card says it can first be "
                                             f"observed after {_pt(at)} "
                                             f"({found.line}){_lifts_at(at)}", "held")

    def _released_at(self, ident: str, voices: list, found, merged_at: dict) -> datetime:
        """The newest merge time among the build cards' merged pull requests
        condition 7 read (DRE-8439), or a condition-8 refusal: a `mergedAt`
        missing or no aware time is told once on the card, and no merge to
        time a relative line by is named on the line alone. Never guessed."""
        times = {card: _when(raw) for card, raw in merged_at.items()}
        unread = [card for card, when in times.items()
                  if when is None or when.tzinfo is None]
        if unread:
            cards = ", ".join(unread)
            self._tell_once(ident, voices, *release_unread_told(unread))
            raise _condition(8, "observe after", f"unread — the merge time of "
                                                 f"{cards} cannot be read, so "
                                                 f"“{found.line}” names no time yet")
        if not times:
            raise _condition(8, "observe after", f"unread — no build card of the "
                                                 f"epic has a merge on {self.slug} "
                                                 f"to time “{found.line}” by")
        return max(times.values())

    def _tell_once(self, ident: str, voices: list, first: str, rest: str) -> None:
        """One plain comment opening `first`, unless the thread already
        carries a comment with that exact first line — the check `_hold_once`
        makes (DRE-8439). Not live, `would:` and nothing written; a comment
        not posted is a failure of the pass, and the next pass posts it."""
        if any(_first_line(v.body) == first for v in voices):
            return
        if not self.live:
            print(f"would: comment {ident} — {first}")
            return
        told = f"{first}\n\n{rest}"
        try:
            linear_ops.cmd_comment(ident, told)
        except Exception as error:  # noqa: BLE001
            self.tally.failures.append(f"{ident}: the comment could not be posted: {error}")
            _say(ident, f"ERROR: the comment could not be posted: {error}")
            return
        _say(ident, f"commented: {first}")

    # -- the return after the CEO's answer ---------------------------------- #

    def is_return(self, card: dict) -> bool:
        """Off the lane read's own comment window, at no request: a PROOF card
        of this repo whose window holds his signed answer after a park naming
        his press. The thread read decides; this only spares the read."""
        if not _ours(card, self.slug):
            return False
        window = linear_ops.window_nodes(card.get("comments"))
        try:
            voices = self.voices(window, None, card=card["identifier"])
        except Exception as error:  # noqa: BLE001 — unread is no answer
            _say(card["identifier"], f"return: its comments could not be read "
                                     f"for his answer: {error}")
            return False
        if (_answered_after_park(voices) is not None
                or _unchecked_after_hold(voices)):
            return True
        return (linear_ops.window_is_partial(card.get("comments"))
                and any(v.kind == spoken_thread.CEO_VIA_CONSOLE for v in voices))

    def returning(self, card: dict) -> tuple:
        ident = card["identifier"]
        self._epic_and_blockers(card)
        comments, viewer, voices = self._thread(card)
        found = _answered_after_park(voices)
        if found is None and _unchecked_after_hold(voices):
            raise _Refused(f"return: the park has {UNCHECKED_NOTE}", "held")
        if found is None:
            raise _Refused("return: no signed answer of the CEO's follows a "
                           "park naming his press")
        index, voice = found
        later = [v for v in voices[index + 1:]
                 if v.kind == spoken_thread.PIPELINE
                 and proof_run_state.receipt(v.body or "") is not None]
        if later:
            raise _Refused("return: a proof-run receipt already follows his "
                           f"answer posted {spoken_thread.pacific_label(voice.created_at)} "
                           "— one dispatch per signed answer")
        got = self.run_state(self.repo, ident, comments, viewer,
                             read=self.read, now=self.now)
        if got.state in IN_FLIGHT:
            raise _Refused(f"return: a run is in flight — {'; '.join(got.lines)}",
                           "running")
        at = spoken_thread.pacific_label(voice.created_at)
        return RETURN_REASON.format(at=at), RETURN_COUNT

    # -- the re-run after the critic's findings (DRE-5931) ------------------ #

    def is_rerun(self, card: dict) -> bool:
        """A PROOF card of this repo in `In Review` — or in `Green Light`
        under the sweep's review-cap park (DRE-6406) — at no request.

        The park is read off the lane read's own comment window: the label
        with a live `review-cap-spent` stamp. A label over a spent stamp, or
        over none, is a person's hold and is not read — unless the window is
        partial and the stamp may lie beyond it, when the whole thread
        decides (`rerunning`), as it does for `is_return`."""
        if not _ours(card, self.slug):
            return False
        lane = (card.get("state") or {}).get("name")
        if lane == RERUN_LANE:
            return True
        if lane != RETURN_LANE:
            return False
        window = linear_ops.window_nodes(card.get("comments"))
        reason = hold.reason_of((card.get("labels") or {}).get("nodes") or [],
                                [c.get("body") or "" for c in window])
        return reason == REVIEW_CAP or (
            reason == "manual" and linear_ops.window_is_partial(card.get("comments")))

    def spent_on_the_lane(self, card: dict) -> tuple | None:
        """`(sha7, hold line)` for a re-run candidate whose budget is spent
        with nothing new, off the lane read at no request (DRE-7787) — else
        None, and the card is read as before.

        The newest `🔬 proof-waiting` the window shows is the budget's own
        hold, marked with the head its record was read at and naming no fix
        (`SPENT_AT`), in any of its wordings — the newest alone, never any
        marked hold in the window; the sweep reads a gate-worded one on a
        branch with no pull request open once more (DRE-9606) — and
        nothing after it could change the refusal: no
        `🔬 proof-observed` (a re-arm event, or a lift), no `🔬 proof-run`
        receipt (a run since, which may have amended the record), and no
        console answer. With no fix named, no fix can ship for it; the head
        is the sweep's to compare against the one heads read. The window is
        the newest comments, so anything after a hold it shows is in it.

        A fix can be filed against the proof as a `blocks` relation with
        nothing on its thread (DRE-8156), so a card with a relation made
        after the hold — or relations the lane read could not read, or one
        with no time — is read as before (`_related_since`)."""
        window = linear_ops.window_nodes(card.get("comments"))
        try:
            voices = self.voices(window, None, card=card["identifier"])
        except Exception:  # noqa: BLE001 — unread rules nothing out
            return None
        self._answer_unread(card["identifier"], voices)
        marks = [i for i, v in enumerate(voices)
                 if (v.body or "").lstrip().startswith(HOLD_MARK)]
        if not marks:
            return None
        line = _first_line(voices[marks[-1]].body)
        found = _SPENT_AT.search(line)
        if found is None or not line.startswith(BUDGET_HOLDS):
            return None
        for voice in voices[marks[-1] + 1:]:
            body = voice.body or ""
            if (voice.kind not in _INERT or body.lstrip().startswith(OBSERVED_MARK)
                    or proof_run_state.receipt(body) is not None):
                return None
        if _related_since(card, voices[marks[-1]].created_at):
            return None  # a fix filed against it since: the reads decide (DRE-8156)
        return found.group(1), line

    def branch_head(self, branch: str) -> str:
        """A record branch's head now, for the DRE-7787 shortcut on a record
        with no pull request open (DRE-8440): one read of its ref per pass,
        through the pass's GitHub read seam. Unread is "", and the card is
        read as a candidate."""
        if branch not in self.branch_heads:
            try:
                ref = self.read(f"repos/{self.repo}/git/ref/heads/{branch}") or {}
                self.branch_heads[branch] = (ref.get("object") or {}).get("sha") or ""
            except Exception as error:  # noqa: BLE001 — unread spares no read
                self.branch_heads[branch] = ""
                print(f"{PREFIX} the head of {branch} could not be read — its card "
                      f"is read as a candidate: {error}")
        return self.branch_heads[branch]

    def _parked_on(self, card: dict, comments: list, where: str, head: str) -> None:
        """For a `Green Light` card, the one refusal an `In Review` card does
        not have: the sweep's review-cap stamp, read off the whole thread,
        must be on the record's current head. On an older head the holds lane
        lifts it and returns the card to `In Review` (`hygiene_holds.RETURNS`)
        — that card is its, and nothing is dispatched here."""
        if (card.get("state") or {}).get("name") != RETURN_LANE:
            return
        bodies = [c.get("body") or "" for c in comments]
        labels = (card.get("labels") or {}).get("nodes") or []
        if hold.reason_of(labels, bodies) != REVIEW_CAP:
            raise _Refused("re-run: its Green Light hold is not the sweep's "
                           "review-cap park — a person's, not read here")
        at = (hold.read_stamp(bodies) or {}).get("at") or ""
        if at != head:
            raise _Refused(f"re-run: the review-cap park is on {at[:7]}, and "
                           f"{where}'s head is now {head[:7]} — the holds lane "
                           "lifts it on that new head and returns the card to "
                           f"{RERUN_LANE}; nothing dispatched", "held")

    def _record_source(self, card: dict) -> RecordSource:
        """The record a re-run reads (DRE-8440): the open record pull request
        when there is one, as before, and otherwise the record branch at its
        head, read with `proof_record.record_blob` and `record_text` over
        `reconcile.gh_read`. Raises `_Refused` as unread when neither can be
        read — `_BranchUnread` for the branch."""
        return self._source(card)[0]

    def _source(self, card: dict) -> tuple:
        """`(RecordSource, pr)`: `pr` is the open record pull request, None
        on the branch. A merged record is never read on its branch: the gates
        closed it."""
        ident = card["identifier"]
        try:
            pr = self.find_record(ident)
        except Exception as error:  # noqa: BLE001 — unread is never sent back
            raise _Refused(f"re-run: the record pull request could not be "
                           f"read: {error}")
        number = (pr or {}).get("number")
        if card_pr.pr_state(pr) == card_pr.OPEN:
            branch = pr.get("headRefName")
            if not proof_record_branch(branch):
                raise _Refused(f"re-run: #{number} is on {branch}, not a "
                               "proof-record branch")
            return RecordSource(PULL_SOURCE, number, branch,
                                pr.get("headRefOid") or "", None, None), pr
        if card_pr.pr_state(pr) == card_pr.MERGED:
            raise _Refused(f"re-run: #{number} is merged — no open record pull "
                           "request, and nothing for the critic to send back")
        return self._branch_source(card, number), None

    def _branch_source(self, card: dict, closed) -> RecordSource:
        """The record on `agent/<card>-proof-record` at its head (DRE-8440),
        dated by the card's newest `🔬 proof-run` receipt. The record is the
        one `.md` the branch adds over the default branch under
        `proof_record.RECORD_DIRS` (`proof_record.branch_record`, DRE-9598),
        never the card's `**Files:**` line. A read that raised is
        `_BranchUnread` with no `what`; a branch GitHub says is gone, or a
        head with no record file, is one with GitHub's answer. A branch that
        adds no record, or two or more, is GitHub's answer too: `what` is
        `BRANCH_NO_RECORD_COMMENT`'s first line and `added` the records it
        adds — told apart from a refused compare by `branch_record` over the
        same reads, which raises the refusal again and reads nothing twice."""
        ident = card["identifier"]
        branch = f"agent/{ident}-proof-record"
        none_open = ("no open record pull request"
                     + (f" — #{closed} is closed" if closed is not None else ""))
        _, _, voices = self._thread(card)
        seen = _BranchReads(self.read)
        blob, why = proof_record.record_blob(self.repo, ident,
                                             card.get("description") or "", seen)
        head = blob.commit if blob is not None else seen.head(
            f"repos/{self.repo}/git/ref/heads/{branch}")
        text = None
        if blob is not None:
            try:
                text = proof_record.record_text(self.repo, blob.path, blob.commit, seen)
            except (RuntimeError, ValueError, TypeError, binascii.Error,
                    UnicodeDecodeError) as error:
                why = f"{blob.path} could not be read at {head[:7]}: {error}"
        if text is None:
            what = seen.answered(head)
            if what is None and blob is None and head:
                try:
                    found = proof_record.branch_record(self.repo, branch, seen)
                except RuntimeError:
                    found = None  # the repository read or the compare was refused
                if found is not None and found.path is None:
                    first = _no_record_first(branch, head, found.added)
                    raise _BranchUnread(f"re-run: {none_open}, and {branch} at {head[:7]} "
                                        f"adds {len(found.added)} records under "
                                        f"{' or '.join(proof_record.RECORD_DIRS)}; "
                                        "nothing dispatched", branch, first, found.added)
            if what is None:
                raise _BranchUnread(f"re-run: {none_open}, and the record on {branch} "
                                    f"could not be read — {proof_record._one_line(why)}; "
                                    "nothing dispatched, the next pass reads it again",
                                    branch)
            raise _BranchUnread(f"re-run: {none_open}, and no record can be read on "
                                f"{branch}: {what}; nothing dispatched", branch, what)
        stamps = [_when(v.created_at) for v in voices
                  if v.kind == spoken_thread.PIPELINE
                  and proof_run_state.receipt(v.body or "") is not None]
        if not stamps or any(t is None or t.tzinfo is None for t in stamps):
            raise _Refused(f"re-run: {none_open}, and no 🔬 proof-run receipt with a "
                           f"time dates the record on {branch} — nothing to read the "
                           "receipts against")
        return RecordSource(BRANCH_SOURCE, None, branch, head, text, max(stamps))

    def _held_back(self, source: RecordSource) -> None:
        """`BRANCH_NOTHING_HELD` for a branch record with no blocking row
        (`proof_record_pr.can_merge`): one that can merge, or one with no
        judged row. Any blocking row is read on (DRE-8451) — a waiting row,
        a fix, or a row a re-run may answer — by the rules `_rerun` holds.
        It opens nothing (DRE-9603): of its three callers only
        `_finished_on_branch` knows the run has ended, and it opens a record
        that can merge (`_open_left`) before it gets here. `_dead_on_branch`
        and `rerunning` reach it with such a record and it is refused, its
        hold holding."""
        verdict = proof_record_pr.can_merge(source.text)
        if not verdict.blocking:
            raise _Refused(BRANCH_NOTHING_HELD.format(
                branch=source.branch, sha7=source.head[:7], why=verdict.why))

    def _branch_trigger(self, source: RecordSource) -> _Trigger:
        """A branch record's trigger (DRE-8440): no critic verdict and no gate
        note, so it is decided by the gate's rules (`gate=True`, DRE-8451),
        at the run that left the record. Its spent holds are its own, worded
        for the record on its branch and never the gate, which never read it
        (DRE-9606): `BRANCH_EXHAUSTED_*` and `BRANCH_UNANSWERED_*`. The
        readers of the spent hold read them as the gate's: `BUDGET_HOLDS`,
        `_FIX_SHIPPED`, the sweep's `OPERATOR_NEEDS` and the lane skip
        (`_SPENT_AT`). A record read through an open pull request keeps the
        gate's wording (`_declined`)."""
        return _Trigger(source.at, BRANCH_RERUN_REASON, "the record's waiting rows",
                        ("the record", "the newest proof-run receipt"),
                        "the record still waits on its branch",
                        (BRANCH_EXHAUSTED_OBSERVED, BRANCH_EXHAUSTED_NEEDS),
                        (BRANCH_UNANSWERED_OBSERVED, BRANCH_UNANSWERED_NEEDS), gate=True)

    def rerunning(self, card: dict) -> tuple:
        """`(reason, count)` for a record the critic sent back, the gate
        declined, or that waits on its branch (DRE-8440), or raises `_Refused`
        naming why nothing is dispatched."""
        ident = card["identifier"]
        try:
            source, pr = self._source(card)
        except _BranchUnread as unread:
            if unread.added is not None:
                self._no_record(card, unread)
            elif unread.what is not None:
                _, _, voices = self._thread(card)
                self._tell_once(ident, voices, BRANCH_GONE_COMMENT.format(
                    branch=unread.branch, what=unread.what), BRANCH_GONE_REST)
            raise
        number, head = source.number, source.head
        if source.kind == BRANCH_SOURCE:
            self._held_back(source)
            trigger = self._branch_trigger(source)
        else:
            verdicts = reconcile.critic_comments(pr)
            standing = reconcile.standing_verdict(verdicts, merge_gate.CRITIC_MARKER,
                                                  head)
            if standing == SENT_BACK:
                trigger = self._sent_back(verdicts, number)
            elif (reconcile.critic_token(pr) == APPROVED
                  and reconcile.verdict_bound(pr)):
                # The gate's reading of the approval (DRE-6650): written at the
                # head or carried to it across a merge of main (DRE-2340).
                trigger = self._declined(pr, number, head)
            else:
                raise _Refused(f"re-run: the critic's newest verdict on #{number} "
                               f"at {head[:7]} is {standing} — nothing to answer")

        comments, viewer, voices = self._thread(card)
        self._parked_on(card, comments, _where(source), head)
        holds = _open_holds(voices)
        lane = (card.get("state") or {}).get("name")
        text = source.text
        if (text is None and holds and lane == RERUN_LANE
                and any(proof_record.time_only(h) is None for h in holds)):
            # A cause hold is a receipt for the operator, never a hold on this
            # reading: under either trigger, once the record at the head is
            # read, it decides (DRE-6837). Unread under the critic's trigger,
            # every hold stands (DRE-6814). The record also says which prose
            # hold is its waiting rows' own, which lifts itself (DRE-7951).
            text = self._record_at_head(ident, pr, number, head, trigger)
        times = self._hold_times(holds, voices, text)
        # The first run's rule over the open set (DRE-7316), before any cause
        # hold is dropped: one note would lift that hold too. The re-run
        # budget's own hold is no part of it once the record is read — the
        # note discharges it at no cost, and the budget check below decides —
        # so a spent budget never strands a waiting row (DRE-7951). Nor is
        # the record's own hold (DRE-8451): the record decides what it waits
        # on, so a time hold beside it still lifts at its time.
        deciding = holds if text is None else _past_budget_hold(_past_record_hold(holds))
        lifted = None
        if deciding and all(h in times for h in deciding):
            lifted = self._lift_or_hold(ident, deciding, voices, _held_rerun, times)
            holds = []
        every = holds
        if holds and text is not None:
            # ...and the re-run budget's own hold is read past too (DRE-7740):
            # the budget check below decides, and a re-arm event lets it run.
            # So is the record's (DRE-8451), on its branch or its pull request.
            holds = _past_record_hold(_past_budget_hold(_past_cause_hold(holds)))
        if holds:
            # Name a hold no time lifts: the one that holds the time holds
            # too — a cause hold, when only time holds are left (DRE-7316).
            untimed = [h for h in holds if h not in times] or [
                h for h in every if h not in times]
            # A hold on his press outside Green Light is the operator's: the
            # return branch never reads it there (DRE-7741), and the line names it.
            pressed = [h for h in holds if CEO_PRESS in h] if lane != RETURN_LANE else []
            said = (f"{pressed[-1]}; {PRESS_OUTSIDE.format(lane=lane)}" if pressed
                    else untimed[-1])
            note = f"; {UNCHECKED_NOTE}" if _unchecked_after_hold(voices) else ""
            raise _Refused(f"re-run: held by {said}{note}", "held")
        got = self.run_state(self.repo, ident, comments, viewer,
                             read=self.read, now=self.now)
        why = "; ".join(got.lines)
        if got.state in IN_FLIGHT:
            raise _Refused(f"re-run: a run is in flight or unreadable — {why}",
                           "running")
        return self._rerun(card, source, pr, trigger, text, voices, got, lifted)

    def _rerun(self, card: dict, source: RecordSource, pr: dict | None,
               trigger: _Trigger, text: str | None, voices: list, got,
               lifted: datetime | None) -> tuple:
        """The re-run's decision once its holds are read and no run is in
        flight — the rows, the receipts, the budgets — for a record pull
        request and a record branch alike (DRE-8440). A Hand-work card whose
        first run finished on its branch enters here from `first_run`, its
        holds read by condition 4 and `lifted` the time a lift there named."""
        ident = card["identifier"]
        number, head = source.number, source.head
        why = "; ".join(got.lines)
        # The budgets counted since the pull request opened count, on the
        # branch, since the card's first proof-run receipt (DRE-8440).
        span = (f"#{number} since it opened" if source.kind == PULL_SOURCE
                else f"{source.branch} since the first proof-run receipt")

        # Either trigger (DRE-6814): a row waiting on an event holds the
        # record, because no re-run before the event can make it merge.
        if text is None:
            text = self._record_at_head(ident, pr, number, head, trigger)
        read = proof_record.reading(text) if text is not None else None
        self._waiting(ident, voices, trigger, read.unmet if read else [], head)
        if (trigger.gate and read is not None and read.unmet
                and proof_record.all_unmet_gaps(read)):
            # Every unmet row a gap (DRE-7953): the gate merges the record on
            # the critic's approval and the PROOF close files the gaps as one
            # fix card (DRE-7952). A re-run reads the same; nobody is asked.
            raise _Refused(LEFT_TO_THE_GATE.format(sha7=head[:7]))

        # A receipt with no readable time is read as the newer, and counted:
        # unread never answers "nothing has been sent" or "budget left".
        receipts = [(_when(v.created_at), r) for v in voices
                    if v.kind == spoken_thread.PIPELINE
                    and (r := proof_run_state.receipt(v.body or "")) is not None]
        newer = [r for when, r in receipts if (when is None or when > trigger.at)
                 and not r.count.startswith(OVERDUE_COUNT)]
        # One budget, whichever reader held the record: every `re-run`
        # receipt since the pull request opened counts (DRE-6488) — on the
        # branch, since the first receipt (DRE-8440).
        opened = (_when(pr.get("createdAt")) if pr is not None
                  else min((when for when, _ in receipts if when is not None), default=None))
        since = [(when, r) for when, r in receipts
                 if opened is None or when is None or when > opened]
        spent = sum(1 for _, r in since if r.count.startswith("re-run"))

        # A re-run the pipeline's own time lift starts — on this pass, or on
        # an earlier one whose dispatch was never confirmed — spends its own
        # budget and never `RERUN_BUDGET` (DRE-7316), decided before any
        # refusal of a spent one (DRE-7951).
        lifted = lifted or _lifted_at(voices)
        if lifted is not None:
            return self._after_lift(ident, voices, read, receipts, since,
                                    span, head, lifted)
        if source.kind == BRANCH_SOURCE and read is not None and _named_fixes(read):
            # A record on its branch naming a fix waits for it (DRE-8451): no
            # re-run before it ships can read the row otherwise, so none is
            # spent. The re-arm's events — the fix shipped, or a new
            # 🔬 proof-observed — give it one run, as on a spent budget.
            named, unread = self._fixes(ident, read, receipts, voices)
            rearm, unarmed = self._rearm(ident, read, named, unread, receipts, voices)
            if rearm is not None:
                return rearm, REARM_COUNT
            raise _Refused(BRANCH_FIX_HELD.format(
                branch=source.branch, sha7=head[:7],
                cards=", ".join(_named_fixes(read))) + unarmed, "held")
        # A spent budget looks for a re-arm event before either refusal that
        # ends it (DRE-7740): with one, neither refuses and one run goes. Its
        # fixes are the record's `fix:` cells and the cards filed against the
        # proof since its newest receipt (DRE-8156).
        named, unread = (self._fixes(ident, read, receipts, voices)
                         if spent >= RERUN_BUDGET else ([], ""))
        rearm, unarmed = (self._rearm(ident, read, named, unread, receipts, voices)
                          if spent >= RERUN_BUDGET else (None, ""))
        if rearm is not None:
            return rearm, REARM_COUNT
        if newer and got.state == "finished":
            self._hold_once(ident, voices, *trigger.unanswered)
            raise _Refused(f"re-run: the run after the proof-run receipt of "
                           f"{newer[-1].at} reads finished, and "
                           f"{trigger.stands} still stands at {head[:7]} — held "
                           f"for an operator: {why}{unarmed}", "held")
        if newer and got.state not in RERUN_AGAIN:
            raise _Refused(f"re-run: {trigger.answer[0]} at {head[:7]} is "
                           f"answered — the proof-run receipt of {newer[-1].at} "
                           f"is newer than {trigger.answer[1]} and its run reads "
                           f"{got.state}: {why}")
        if spent >= RERUN_BUDGET:
            observed, needs = trigger.exhausted
            rearmed = [r for _, r in since if r.count == REARM_COUNT]
            if rearmed:
                needs = (f"{needs} — the re-armed run of {rearmed[-1].at} was "
                         "its event's one run")
            elif (trigger.gate and read is not None and _defects(read)
                  and (not unread or isinstance(self.relations.get(ident), Exception))
                  and set(named) <= set(_filed_fixes(voices))
                  and _beside_plain(read)):
                # The build fails its rows (DRE-7953): a fix card, and a hold
                # that waits for it to ship, never for an operator's reading.
                # At least one row is a plain `Not met.` and every other is a
                # gap row the gate closes with or a wording-only row the
                # critic may accept (DRE-9606): the card carries the plain
                # rows alone. A waiting row, or one no reader recognizes,
                # beside them files nothing, and the spent hold below stands.
                # Relations not read file nothing and hold nothing (DRE-8251).
                # On the branch (DRE-8451) the fix card's record is the branch.
                where = pr or {"url": f"https://github.com/{self.repo}/tree/{source.branch}"}
                self._defect_held(ident, where, read, voices, receipts, observed, head,
                                  f"re-run: budget — {spent} re-runs on {span} "
                                  f"and {trigger.again}", unarmed)
            if read is not None and not named and not unread:
                # Neither source names a fix (DRE-7787, DRE-8156): the head it
                # was read at lets a later pass's lane read spare the read,
                # until a new head or a fix filed against it after the hold.
                # Relations not read never say "names none".
                needs += SPENT_AT.format(sha7=head[:7])
            self._hold_once(ident, voices, observed, needs, open_only=True)
            raise _Refused(f"re-run: budget — {spent} re-runs on {span} and "
                           f"{trigger.again}; {NEVER_ANOTHER}{unarmed}", "held")
        return (trigger.reason.format(sha7=head[:7]),
                RERUN_COUNT.format(n=spent + 1))

    def _hold_times(self, holds: list, voices: list, text: str | None) -> dict:
        """The time each open hold lifts itself at, by its line: a time-only
        hold's own (DRE-7316), and — with the record read at the head — a
        prose hold `_waiting` posted for the record's waiting rows before
        every waiting hold was time-only, `WAITING_RECHECK_HOURS` after it
        was posted (DRE-7951). A hold naming the CEO's press is never one: a
        note does not discharge it. Any other hold has no time."""
        times = {h: t for h in holds if (t := proof_record.time_only(h)) is not None}
        if text is None:
            return times
        waiting = _waiting_rows(proof_record.reading(text).unmet)
        if not waiting:
            return times
        opening = linear_ops.proof_waiting_line(_waiting_observed(waiting), "")
        for line, at in proof_record.open_holds_at(voices):
            posted = _when(at)
            if (line not in times and line.startswith(opening) and posted is not None
                    and posted.tzinfo is not None and CEO_PRESS not in line):
                times[line] = posted + timedelta(hours=WAITING_RECHECK_HOURS)
        return times

    def _after_lift(self, ident: str, voices: list, read, receipts: list,
                    since: list, span: str, head: str, lifted: datetime) -> tuple:
        """The run a time lift starts. Waiting rows the record at the head did
        not all stamp get a re-check (DRE-7951), once per head and spending
        neither budget, `RECHECK_BUDGET` per record pull request and then one
        hold for the operator; a head that had its re-check is held on its
        rows again. Stamped rows, or a record not read, get a timed re-run on
        their own budget (DRE-7316), the second of which says it is the last."""
        waiting = _waiting_rows(read.unmet) if read is not None else []
        if any(stamp is None for _, _, stamp in waiting):
            rechecks = sum(1 for _, r in since if r.count == RECHECK_COUNT)
            if rechecks >= RECHECK_BUDGET:
                self._hold_once(ident, voices, RECHECK_EXHAUSTED_OBSERVED,
                                RECHECK_EXHAUSTED_NEEDS)
                raise _Refused(f"re-run: re-check budget — {rechecks} re-checks on "
                               f"{span} and the record still "
                               "waits; held for an operator, no further re-check",
                               "held")
            reason = RECHECK_REASON.format(sha7=head[:7])
            if not any(r.count == RECHECK_COUNT and r.reason == reason
                       for _, r in receipts):
                return reason, RECHECK_COUNT
            self._hold_waiting(ident, waiting, head,
                               f"; {head[:7]} had its one re-check")
        timed = sum(1 for _, r in since if r.count.startswith("timed re-run"))
        if timed >= TIMED_BUDGET:
            self._hold_once(ident, voices, TIMED_EXHAUSTED_OBSERVED,
                            TIMED_EXHAUSTED_NEEDS)
            raise _Refused(f"re-run: timed budget — {timed} timed re-runs on "
                           f"{span} and the record still "
                           "waits; held for an operator, no further timed re-run", "held")
        template = LAST_TIMED_REASON if timed + 1 >= TIMED_BUDGET else TIMED_REASON
        return (template.format(at=_pt(lifted), sha7=head[:7]),
                TIMED_COUNT.format(n=timed + 1))

    # -- the re-arm, once the budget is spent (DRE-7740) --------------------- #

    def _rearm(self, ident: str, read, named: list, unread: str, receipts: list,
               voices: list) -> tuple:
        """`(reason, "")` for the re-arm event on a spent budget — a named fix
        shipped, else a new `🔬 proof-observed` — or `(None, " — <why not>")`
        for the refusal's line."""
        reason, fix_why = self._fix_shipped(ident, read, named, receipts)
        if unread:
            fix_why = f"{fix_why}; {unread}"
        if reason is not None:
            return reason, ""
        note = self._new_note(voices, receipts)
        if note is not None:
            return REARM_NOTE_REASON.format(
                at=spoken_thread.pacific_label(note.created_at)), ""
        return None, (f" — {fix_why}; no 🔬 proof-observed of the operator's "
                      "follows the newest proof-run receipt")

    def _fixes(self, ident: str, read, receipts: list, voices: list) -> tuple:
        """`(cards, unread)`: the fix cards event (a) reads, each once — the
        record's `fix:` cells (DRE-7740), the card a failing build's spent budget
        filed, named on its hold (DRE-7953), then every card on the proof's
        `blocks` relations whose relation was made after its newest
        `🔬 proof-run` receipt, oldest relation first (DRE-8156). The cut
        keeps the epic's own build cards out: they block every proof and
        were related long before its runs. A blocker Canceled or replaced
        stays in the set while it is newer than that receipt, as a `fix:` cell
        does, so the operator's note is the route past it. `unread` is what
        the line says of relations that added nothing they might have, else
        ""."""
        cells = _named_fixes(read) if read is not None else []
        filed, unread = self._filed_against(ident, receipts)
        return list(dict.fromkeys(cells + filed + _filed_fixes(voices))), unread

    def _filed_against(self, ident: str, receipts: list) -> tuple:
        """`(cards, unread)`: the cards related to the proof as blocking it
        after its newest receipt (DRE-8156). Relations not read, or a receipt
        with no time to cut at, add nothing; a relation with no time adds
        nothing; and `unread` says which. What was read, or the error, is kept
        in `relations` for the spent budget's filer (DRE-8251)."""
        stamps = [when for when, _ in receipts]
        if not stamps or any(when is None for when in stamps):
            return [], ("a proof-run receipt has no time, so no blocks relation "
                        "is read as filed after the newest")
        newest = max(stamps)
        try:
            relations = self.relations[ident] = self.linear.blocking(ident)
        except Exception as error:  # noqa: BLE001 — unread adds nothing
            self.relations[ident] = error
            return [], (f"its blocks relations could not be read, so they add "
                        f"nothing: {error}")
        filed, untimed = [], []
        for rel in _blocks({"nodes": relations}):
            card = (rel.get("issue") or {}).get("identifier")
            when = _when(rel.get("createdAt"))
            if not card:
                continue
            if when is None or when.tzinfo is None:
                untimed.append(card)
            elif when > newest:
                filed.append((when, card))
        unread = (f"the blocks relation from {', '.join(untimed)} has no time, so "
                  "it adds nothing" if untimed else "")
        return [card for _, card in sorted(filed)], unread

    def _fix_shipped(self, ident: str, read, named: list, receipts: list) -> tuple:
        """Event (a): every named fix (`_fixes`) is Done, merged and live —
        `(reason, "")`, else `(None, why)`. A fix labelled for this repo is
        read here, one labelled for another repo in the roster
        (`config/repo-map.json`) on that repo (DRE-8156): its pull request
        found there and its release read there, as `_released` reads a
        sibling's. An epic is read built out with each build card shipped
        (`_epic_shipped`), a Duplicate as its canonical card (`_canonical`,
        DRE-8250). At most `REARM_FIX_CARDS` cards are read, each once, and
        one release reading is made per repo for its merges; the set re-arms
        once."""
        if not named:
            why = ("the record was not read at the head, so it names no fix"
                   if read is None else "no unmet row of the record names a fix")
            return None, (f"{why}, and no card on its blocks relations was "
                          "related after the newest proof-run receipt")
        cards = ", ".join(named)
        if len(named) > REARM_FIX_CARDS:
            return None, (f"the record and its blocks relations name {len(named)} "
                          f"fix cards ({cards}) — more than three are not read; "
                          "the operator's 🔬 proof-observed is the route")
        for _, earlier in receipts:
            found = (_REARMED_FIX.fullmatch(earlier.reason)
                     if earlier.count == REARM_COUNT else None)
            if found and set(named) <= set(found.group(1).split(", ")):
                return None, (f"{cards} already re-armed the run of {earlier.at} "
                              "— a set re-arms once")
        merges: dict = {}
        notes: list = []
        for card in named:
            try:
                issue = self.linear.fix_card(card)
            except Exception as error:  # noqa: BLE001 — unread is never shipped
                return None, f"the fix {card} could not be read: {error}"
            said = f"the fix {card}"
            if epic_cap._state(issue) == DUPLICATE_STATE:
                issue, said, why = self._canonical(card, issue)
                if why:
                    return None, why
                notes.append(f"the fix {card} is a duplicate of "
                             f"{issue.get('identifier')}, read in its place")
            why = self._shipped(issue, said, merges, notes)
            if why:
                return None, why
        readings = []
        for repo, carried in merges.items():
            on = "" if repo == self.repo else f" on {repo}"
            these = ", ".join(merge.card for merge in carried)
            try:
                with self._reading(repo):
                    got = self.release(repo, carried, read=self.read)
            except Exception as error:  # noqa: BLE001
                return None, (f"the release carrying {these}{on} could not be "
                              f"read: {error}")
            if got.state != "ready":
                return None, (f"the release carrying {these}{on} is {got.state}: "
                              + "; ".join(got.lines))
            readings += [f"{repo}: {line}" if on else line for line in got.lines]
        for note in notes:
            print(f"{PREFIX} {ident} — {note}")
        for line in readings:
            print(f"{proof_release.TAG}: {ident} — {line}")
        return REARM_FIX_REASON.format(cards=cards), ""

    def _canonical(self, card: str, issue: dict) -> tuple:
        """`(canonical, said, "")` for a fix card closed as a duplicate: the
        card its `duplicate` relation names, read in its place (DRE-8250) —
        one hop, never chained. `(None, "", why)` when there is none to read."""
        other = next(((rel.get("relatedIssue") or {}).get("identifier")
                      for rel in ((issue.get("relations") or {}).get("nodes") or [])
                      if rel.get("type") == DUPLICATE_RELATION
                      and (rel.get("relatedIssue") or {}).get("identifier")), None)
        if not other:
            return None, "", (f"the fix {card} is {DUPLICATE_STATE} with no duplicate "
                              "relation naming the card it duplicates")
        said = f"the fix {card} is a duplicate whose canonical card {other}"
        try:
            canonical = self.linear.fix_card(other)
        except Exception as error:  # noqa: BLE001 — unread is never shipped
            return None, "", f"{said} could not be read: {error}"
        if epic_cap._state(canonical) == DUPLICATE_STATE:
            return None, "", (f"{said} is {DUPLICATE_STATE} too — a duplicate is read "
                              "one hop, never chained")
        return canonical, said, ""

    def _shipped(self, issue: dict, said: str, merges: dict, notes: list,
                 fallback: str | None = None) -> str:
        """Why the fix card `issue` has not shipped, else "" with its merge
        added to `merges`: Done, merged and live in its own repo — or, for an
        epic, built out with each build card merged (`_epic_shipped`).
        `said` opens the line; `fallback` is the repo slug of a card that
        names none, an epic's for its child."""
        if epic_cap._child_is_epic(issue):
            return self._epic_shipped(issue, said, merges, notes)
        state_name = epic_cap._state(issue)
        if state_name != SHIPPED_STATE:
            return f"{said} is {state_name or 'in no state'}, not {SHIPPED_STATE}"
        card = issue.get("identifier")
        if any(merge.card == card for carried in merges.values() for merge in carried):
            return ""
        slug = reconcile.card_repo(issue) or fallback
        repo = (self.repo if slug == self.slug
                else validate_card._REPO_MAP.get(slug or ""))
        if not repo:
            return (f"{said}'s repo: label names {slug or 'no repo'}, not "
                    f"{self.slug} nor another repo in config/repo-map.json — its "
                    "release is not this repo's to read; the operator's "
                    "🔬 proof-observed is the route")
        on = "" if repo == self.repo else f" on {repo}"
        if on and not self.sibling_token:
            return (f"{said}'s pull request{on} could not be read: "
                    f"{SIBLING_READ_TOKEN} is empty, so no read token reaches {repo}")
        try:
            with self._reading(repo):
                pr = (self.find_pr(card) if repo == self.repo
                      else self.find_pr(card, repo=repo))
        except Exception as error:  # noqa: BLE001
            return f"{said}'s pull request{on} could not be read: {error}"
        if card_pr.pr_state(pr) != card_pr.MERGED:
            # A pull request read out of the repo already proves it reads.
            unseen = self._unseen(repo) if on and pr is None else ""
            if unseen:
                return f"{said}'s pull request{on} could not be read: {unseen}"
            return f"{said}'s pull request{on} is not merged"
        sha = (pr.get("mergeCommit") or {}).get("oid")
        if not sha:
            return f"{said}'s #{pr.get('number')}{on} names no merge commit"
        merges.setdefault(repo, []).append(proof_release.Merge(card, pr["number"], sha, []))
        return ""

    def _reading(self, repo: str):
        """The token `repo` is read with (DRE-9468): this repo's reader as it
        stands, a sibling's `GH_SIBLING_READ_TOKEN` for the reads inside."""
        if repo == self.repo:
            return contextlib.nullcontext()
        return _read_as(self.sibling_token)

    def _unseen(self, repo: str) -> str:
        """Why the sibling token does not read `repo` — `repos/<owner>/<name>`,
        read once per pass (DRE-9468) — or "" when it does. A repo the token
        cannot see answers a pull request listing as it answers one with none,
        so an empty listing alone never says `is not merged`. Only a 404 is the
        token's reach; any other refusal is an unread probe and keeps GitHub's
        own words (`proof_release._missing`, `_why`)."""
        if repo not in self.repos_seen:
            try:
                with self._reading(repo):
                    self.read(f"repos/{repo}")
                self.repos_seen[repo] = ""
            except Exception as error:  # noqa: BLE001 — classified below
                self.repos_seen[repo] = (
                    f"the read token cannot see {repo}" if proof_release._missing(error)
                    else f"reading {repo} failed: {proof_release._why(error)}")
        return self.repos_seen[repo]

    def _epic_shipped(self, issue: dict, said: str, merges: dict, notes: list) -> str:
        """An epic has no pull request of its own (DRE-8250). It is read as the
        sweep reads an epic blocker (DRE-7774, DRE-7831): Done or In Progress
        and built out (`_not_built_out`) — its PROOF and person-marked cards
        (`epic_cap.follow_on`) left open hold nothing — and then each build
        card, a child `epic_cap.buildable()` would count were it open, read as
        any fix card is: Done, merged and live. A build card Canceled or
        Duplicate has nothing to ship; at least one must be Done."""
        card = issue.get("identifier")
        said = f"{said} is an epic"
        state_name = epic_cap._state(issue)
        if state_name not in EPIC_ACTIVE:
            return (f"{said} that is {state_name or 'in no state'}, not "
                    f"{' or '.join(reversed(EPIC_ACTIVE))}")
        held = _not_built_out(issue)
        if held:
            return f"{said} not built out: {held}"
        kids = epic_cap._children(issue)
        builds = [kid for kid in kids if _build_card(kid)]
        done = [kid for kid in builds if epic_cap._state(kid) == SHIPPED_STATE]
        if not done:
            return f"{said} with no build card {SHIPPED_STATE} — nothing of it shipped"
        slug = reconcile.card_repo(issue)
        for kid in done:
            why = self._shipped(kid, f"{said} whose build card {kid.get('identifier')}",
                                merges, notes, fallback=slug)
            if why:
                return why
        closed = [kid for kid in builds if kid not in done]
        carried = [kid for kid in kids if epic_cap.follow_on(kid)]
        notes.append(f"the fix {card} is an epic, built out: its build cards "
                     f"{_identifiers(done)} merged"
                     + (f", {_identifiers(closed)} closed with nothing to ship"
                        if closed else "")
                     + (f"; {_identifiers(carried)} carry on by themselves"
                        if carried else ""))
        return ""

    def _new_note(self, voices: list, receipts: list):
        """Event (b): the newest `🔬 proof-observed` posted after the card's
        newest `🔬 proof-run` receipt of any count — after the run that spent
        the budget and after any earlier re-arm's run — or None. Notes the
        pipeline writes itself never count (`_pipeline_note`), and a receipt
        with no readable time leaves no note newer than it."""
        stamps = [when for when, _ in receipts]
        if not stamps or any(when is None for when in stamps):
            return None
        newest = max(stamps)
        notes = [v for v in voices
                 if (v.body or "").lstrip().startswith(OBSERVED_MARK)
                 and v.kind in (spoken_thread.PIPELINE, spoken_thread.PERSON)
                 and (when := _when(v.created_at)) is not None and when > newest
                 and not _pipeline_note(v.body)]
        return notes[-1] if notes else None

    def _sent_back(self, verdicts: list, number) -> _Trigger:
        """The critic's trigger: its `REQUEST_CHANGES` at the head."""
        sent_back = _when(verdicts[-1].get("createdAt"))
        if sent_back is None:
            raise _Refused(f"re-run: the critic's verdict on #{number} has no "
                           "time to read the receipts against")
        return _Trigger(sent_back, RERUN_REASON, "the critic's REQUEST_CHANGES",
                        ("the findings", "the verdict"),
                        "the critic sent it back again",
                        (RERUN_EXHAUSTED_OBSERVED, RERUN_EXHAUSTED_NEEDS),
                        (RERUN_UNANSWERED_OBSERVED, RERUN_UNANSWERED_NEEDS))

    def _declined(self, pr: dict, number, head: str) -> _Trigger:
        """The gate's trigger (DRE-6488): with the critic's `APPROVE` bound to
        the head (DRE-6650), the gate's newest hold note declines the record AT that head
        as not proven. A note on an earlier head is already answered — the
        gate reads every new head itself — and any other reason is not this.

        A record red on a check with no such decline at the head is not this
        phase's either (DRE-6571): the approved-but-red sweep sends the fix
        agent, and the line names the check and says so. A workflow run red
        only because a part of it was canceled is not red (DRE-8177), so it
        goes on as a green head does; its rollup nodes carry no job id, so
        no log is read for it."""
        red = record_red_checks(pr, pr.get("statusCheckRollup"))
        if red:
            raise _Refused(f"re-run: #{number} at {head[:7]} is red on "
                           f"{', '.join(red)}, a check and not a row of the "
                           "record — the fix agent has it, for the check "
                           "only (DRE-6571)", "someone_else")
        note = _gate_hold_note(pr)
        if note is None:
            raise _Refused(f"re-run: the critic's newest verdict on #{number} at "
                           f"{head[:7]} is APPROVE and the gate has posted no "
                           "decline note on it — nothing to answer")
        line = merge_gate.first_line(note.get("body"))
        found = _DECLINED.search(line)
        reason = found.group("reason") if found else line
        if not reason.startswith(NOT_PROVEN):
            raise _Refused(f"re-run: the gate's newest hold note on #{number} is "
                           f"not a proof-record decline — "
                           f"“{proof_record._cut(reason, 80)}”; nothing to answer")
        sha = found.group("sha")
        if sha != head:
            raise _Refused(f"re-run: the gate's decline on #{number} is at "
                           f"{sha[:7]}, and its head is now {head[:7]} — the "
                           "critic's next verdict and the gate's next reading "
                           "answer the new head; nothing to answer")
        declined = _when(note.get("createdAt"))
        if declined is None:
            raise _Refused(f"re-run: the gate's decline on #{number} has no "
                           "time to read the receipts against")
        return _Trigger(declined, GATE_RERUN_REASON, "the gate's decline",
                        ("the decline", "the gate's note"),
                        "the gate declined it again",
                        (GATE_EXHAUSTED_OBSERVED, GATE_EXHAUSTED_NEEDS),
                        (GATE_UNANSWERED_OBSERVED, GATE_UNANSWERED_NEEDS), gate=True)

    def _record_at_head(self, ident: str, pr: dict, number, head: str,
                        trigger: _Trigger) -> str | None:
        """The record's text at the head, by the reader the gate held on —
        never the note's quotation. For the gate's trigger unread never
        answers "re-run": the rows are what declined it. For the critic's,
        unread holds nothing (DRE-6814): its findings were sent back without
        a row read, so they are answered as before, and the line says so."""
        try:
            found = self.read_record(pr, head)
        except Exception as error:  # noqa: BLE001
            found = proof_record.Record(None, None, str(error))
        if found is None or found.text is None:
            detail = getattr(found, "detail", None) or "nothing was read"
            if not trigger.gate:
                _say(ident, f"re-run: the record on #{number} could not be read "
                            f"at {head[:7]} — {detail}; no row is read as "
                            "waiting, and the critic's findings are answered "
                            "as before")
                return None
            raise _Refused(f"re-run: the record on #{number} could not be read "
                           f"at {head[:7]} — {detail}; nothing dispatched")
        return found.text

    def _defect_held(self, ident: str, pr: dict, read, voices: list, receipts: list,
                     observed: str, head: str, said: str, unarmed: str) -> None:
        """A spent budget on a build that fails its rows (DRE-7953): one fix
        card, `kind="defect"`, its rows the plain `Not met.` criteria and no
        gap or wording-only row beside them (`_defects`, DRE-9606), and the
        hold that waits for it to ship. A card already named on such a hold, or on the
        PROOF card's `🩹 proof-gap-card:` receipt, is held on and never filed
        again — and so is a fix already filed against the proof, read off its
        `blocks` relations (`_filed_for_record`, DRE-8251): the newest is held
        on, nothing is filed and no receipt is posted. Relations not read file
        nothing and hold nothing. Always raises `_Refused`; a filing that
        failed is a failure of the pass and posts no hold. Not live, `would:`
        and nothing written."""
        rows = [(criterion, proof_gap.DEFECT) for criterion in _defects(read)]
        rest = len(read.unmet) - len(rows)
        said = (f"{said}; {len(rows)} unmet row(s) of the record at {head[:7]} "
                "are a plain Not met. naming no fix"
                + (f", and the {rest} beside them gap or wording-only rows" if rest else "")
                + " — ")
        filed = _filed_fixes(voices)
        receipted = proof_gap.filed(
            [{"body": v.body, "authored_by_pipeline": v.kind == spoken_thread.PIPELINE}
             for v in voices])
        card = filed[-1] if filed else (receipted or {}).get("identifier")
        if card is None:
            relations = self.relations.get(ident)
            if isinstance(relations, Exception):
                self.tally.failures.append(f"{ident}: its blocks relations could not "
                                           f"be read: {relations}")
                raise _Refused(f"{said}ERROR: its blocks relations could not be read, "
                               f"so a fix already filed against it is not ruled out: "
                               f"{relations}; nothing filed and nothing held, the "
                               "next pass reads them", "held")
            found = _filed_for_record(relations or [], receipts)
            if found:
                card = found[-1]
                said += (f"found {', '.join(found)} related to it since its first "
                         "proof-run receipt and filed nothing, ")
        if card is None:
            if not self.live:
                print(f"would: file a fix card for {ident} — {len(rows)} row(s) not "
                      "met, a defect in the build")
                self._hold(ident, observed, FIX_SHIPPED_NEEDS.format(card="<the card>"))
                raise _Refused(f"{said}would: file a fix card and hold until it "
                               f"ships; {NEVER_ANOTHER}{unarmed}", "held")
            try:
                card = self.file_fix(ident, self._epic_of(ident), pr.get("url") or "",
                                     rows, repo_slug=self.slug,
                                     kind=proof_gap.DEFECT)["identifier"]
            except Exception as error:  # noqa: BLE001 — unfiled is never held on
                self.tally.failures.append(f"{ident}: the fix card could not be "
                                           f"filed: {error}")
                raise _Refused(f"{said}ERROR: the fix card could not be filed: "
                               f"{error}; nothing held, the next pass files it",
                               "held")
            said += f"filed {card} for the defect in the build, "
        self._hold_once(ident, voices, observed, FIX_SHIPPED_NEEDS.format(card=card),
                        open_only=True)
        raise _Refused(f"{said}held until {card} ships; {NEVER_ANOTHER}{unarmed}",
                       "held")

    def _epic_of(self, ident: str) -> str | None:
        """The card's epic for the fix card's body, or None when unread."""
        try:
            issue = self.linear.card(ident)
        except Exception:  # noqa: BLE001 — the body says none was read
            return None
        return ((issue or {}).get("parent") or {}).get("identifier")

    def _waiting(self, ident: str, voices: list, trigger: _Trigger,
                 unmet: list, head: str) -> None:
        """Behavior 1 (DRE-6488, both triggers since DRE-6814): a row waiting
        on an event holds the card instead of a re-run, which could not make
        the record merge while it stands — whatever else the record holds.
        Posted once per decline or verdict: a hold posted after it and since
        discharged by the operator's `🔬 proof-observed` leaves the record to
        a re-run that re-observes every row. The hold is read by the rows it
        names, whatever time it waits for (DRE-7951): a pass that posts none
        computes none."""
        waiting = _waiting_rows(unmet)
        if not waiting:
            return
        opening = linear_ops.proof_waiting_line(_waiting_observed(waiting), "")
        posted = [_when(v.created_at) for v in voices
                  if _first_line(v.body).startswith(opening)]
        if any(when is None or when > trigger.at for when in posted):
            return
        self._hold_waiting(ident, waiting, head)

    def _hold_waiting(self, ident: str, waiting: list, head: str,
                      why: str = "") -> None:
        """Post the waiting rows' hold and refuse on it. Every hold waits for
        a time and nothing else, so a pass after it lifts the hold itself: a
        stamped row's own time (DRE-7316), and a row nobody stamped — a prose
        event, or the operator's press — read as stamped
        `WAITING_RECHECK_HOURS` after this pass (DRE-7951). The hold waits for
        the latest. A criterion naming the CEO's press keeps the prose hold,
        which only his answer discharges. It is exactly the hold
        `proof_record_pr.hold_line` composes for the same rows, the one the
        proof run's `decide` posts for a record whose rows all wait
        (`tests/test_proof_record_pr.py` holds the two equal), so `_waiting`
        never posts a second one over the record on its branch (DRE-8440)."""
        observed = _waiting_observed(waiting)
        recheck = (self.now + timedelta(hours=WAITING_RECHECK_HOURS)).replace(
            second=0, microsecond=0)
        latest = max(stamp or recheck for _, _, stamp in waiting)
        needs, until = _not_before(latest), latest
        if proof_record.time_only(linear_ops.proof_waiting_line(observed, needs)) is None:
            needs, until = "; ".join(event for _, event, _ in waiting), None
        self._hold(ident, observed, needs)
        raise _Refused(f"re-run: {len(waiting)} row(s) of the record at "
                       f"{head[:7]} wait on an event{why} — held for "
                       f"{needs}{_lifts_at(until)}", "held")

    # -- the dispatch --------------------------------------------------------- #

    def dispatch(self, card: dict, reason: str, count: str) -> None:
        ident = card["identifier"]
        self.tally.eligible += 1
        if not self.live:
            print(f"would: dispatch {ident} — {reason}")
            if self.shadow_model:
                print(f"would: shadow {ident} on {self.shadow_model}")
            self.tally.dispatched += 1
            return
        ok, error = self.fire(card, self.repo, reason=reason,
                              event=plan_run.PROOF_EVENT)
        if not ok:
            self.tally.failures.append(error)
            _say(ident, f"ERROR: the dispatch was not confirmed: {error}")
            return
        self.tally.dispatched += 1
        _say(ident, f"dispatched: {reason} ({count})")
        line = (f"{linear_ops.PROOF_MARK} {PROOF_RUN_TAG}: dispatched a proof "
                f"run at {_pt(self.now)} — {reason} ({count})")
        body = pipeline_act.receipt("proof-run-dispatched", line)
        try:
            linear_ops.cmd_comment(ident, body)
        except Exception as error:  # noqa: BLE001
            self.tally.failures.append(f"{ident}: receipt not posted: {error}")
            _say(ident, f"ERROR: dispatched, and the receipt could not be "
                        f"posted: {error}")
        if self.shadow_model:
            self.shadow(card, reason)

    def shadow(self, card: dict, reason: str) -> None:
        """The proof shadow beside a confirmed real dispatch (DRE-7287): one
        fire and one line. It writes nothing to Linear and touches no tally,
        and nothing it can raise reaches the pass."""
        ident, model = card["identifier"], self.shadow_model
        try:
            ok, error = self.fire(card, self.repo, reason=reason,
                                  event=plan_run.PROOF_SHADOW_EVENT,
                                  shadow_model=model,
                                  dispatched_at=_utc(self.now))
        except Exception as raised:  # noqa: BLE001 — a shadow fails nothing
            ok, error = False, f"{type(raised).__name__}: {raised}"
        if ok:
            print(f"{SHADOW_PREFIX} dispatched {ident} on {model}")
        else:
            print(f"{SHADOW_PREFIX} not dispatched {ident} — {error}")


def sweep(repo: str, slug: str, *, live: bool, linear=None,
          read: Callable | None = None, find_pr: Callable | None = None,
          run_state: Callable | None = None, release: Callable | None = None,
          fire: Callable | None = None, voices: Callable | None = None,
          now: datetime | None = None,
          find_record: Callable | None = None,
          read_record: Callable | None = None,
          shadow_model: str | None = None,
          open_heads: Callable | None = None,
          file_fix: Callable | None = None,
          gh: Callable | None = None) -> Tally:
    """One pass: the return first, then first runs oldest first and re-runs,
    begun at this pass's turn; at most `PROOF_CANDIDATES_PER_PASS` candidates
    read and one dispatch. A first run held on the lane read, and a re-run
    whose budget is spent with nothing new, is named every pass and read by
    none. `shadow_model` is the proof shadow's model, read from
    `PROOF_SHADOW_MODEL` when not given; empty is no shadow. `open_heads` is
    the one heads read (`open_record_heads`), `file_fix` the fix card's
    filer (`proof_gap.file_fix_card`, DRE-7953), and `gh` the argv seam a
    finished run's record is opened with (DRE-9603), injected in the tests."""
    one = _Pass(repo, slug, live=live, linear=linear or DoorReads(),
                read=read or github_read,
                find_pr=find_pr or (lambda ident, repo=repo: merged_pr(ident, repo)),
                run_state=run_state or proof_run_state.reading,
                release=release or proof_release.reading,
                fire=fire or plan_run.fire,
                voices=voices or spoken_thread.voices,
                now=now or datetime.now(timezone.utc),
                find_record=find_record or (lambda ident: record_pr(ident, repo)),
                read_record=read_record or (lambda pr, head: record_at(repo, pr, head)),
                shadow_model=(shadow_model_set() if shadow_model is None
                              else shadow_model.strip()),
                file_fix=file_fix, gh=gh)
    tally = one.tally

    # One Green Light read serves both branches; a card the return takes is
    # never also a re-run candidate (DRE-6406).
    green = one.linear.lane(RETURN_LANE)
    returns = [c for c in green if one.is_return(c)]
    returning = {c["identifier"] for c in returns}
    first, held, ours = [], [], []
    for card in one.linear.lane(FIRST_RUN_LANE):
        if not proof_and_demo.is_proof(card.get("title") or ""):
            continue
        slug_on_card = reconcile.card_repo(card)
        if slug_on_card != slug or (card.get("state") or {}).get("name") != FIRST_RUN_LANE:
            _say(card["identifier"], f"condition 1 (card): its repo: label names "
                                     f"{slug_on_card or 'no repo'}, not {slug}")
            tally.refused += 1
            continue
        ours.append(card)
    # Every card hold the lane shows is judged off one read (DRE-8593).
    one.read_card_holds(ours)
    for card in ours:
        why = one.held_on_the_lane(card)
        if why:
            held.append((card, why))
            continue
        first.append(card)
    first.sort(key=lambda c: (_entered(c), _number(c)))
    held.sort(key=lambda pair: (_entered(pair[0]), _number(pair[0])))
    reruns = sorted((c for c in one.linear.lane(RERUN_LANE) + [
                        c for c in green if c["identifier"] not in returning]
                     if one.is_rerun(c)),
                    key=_number)

    # A hold the lane read shows is named every pass and spends no read: the
    # sweep log says why each card waits without it keeping a slot (DRE-6464).
    for card, why in held:
        _say(card["identifier"], f"condition 4 (hold): {why}")
        tally.held += 1

    # So is a re-run whose budget is spent with nothing new (DRE-7787), once
    # one read of the open heads shows its record still at the marked head.
    # A record with no pull request open is compared at its branch's head
    # (DRE-8440), read once this pass for each branch it needs.
    shown = {c["identifier"]: got for c in reruns if (got := one.spent_on_the_lane(c))}
    heads: dict | None = {}
    if shown:
        try:
            heads = (open_heads or (lambda: open_record_heads(repo)))()
        except Exception as error:  # noqa: BLE001 — unread spares no read
            heads = None
            print(f"{PREFIX} the open record pull requests' heads could not be "
                  f"read — every spent re-run is read as a candidate: {error}")
    spent = []
    for card in reruns:
        ident = card["identifier"]
        sha7, line = shown.get(ident) or ("", "")
        branch = f"agent/{ident}-proof-record"
        if sha7 and heads is not None and branch not in heads and line.startswith(
                GATE_BUDGET_HOLD):
            # Its newest hold is the gate's wording on a record with no pull
            # request open — posted before the branch had its own (DRE-9606),
            # under the old rule for a fix card. It is read once, under the
            # new rules; the branch-worded hold that read posts is spared.
            sha7 = ""
        head = "" if not sha7 or heads is None else (
            heads[branch] if branch in heads else one.branch_head(branch))
        if sha7 and (head or "").startswith(sha7):
            spent.append(ident)
            _say(ident, f"{SPENT_NAMED} — held by {line}; nothing follows it "
                        f"and the record is still at {sha7} — read again once a "
                        "🔬 proof-observed, a proof-run receipt or a new head arrives")
            tally.held += 1
    reruns = [c for c in reruns if c["identifier"] not in spent]

    # The candidates that need a read share one ring, begun at this pass's
    # turn; the return, one per signed answer, keeps the front.
    ring = ([(c, one.first_run) for c in first]
            + [(c, one.rerunning) for c in reruns])
    queue = [(c, one.returning) for c in returns] + _turned(ring, one.now)
    read, tried = 0, False
    for card, decide in queue:
        ident = card["identifier"]
        if tried:
            _say(ident, "deferred — one dispatch per pass, read next pass")
            tally.deferred += 1
            continue
        if read >= PROOF_CANDIDATES_PER_PASS:
            _say(ident, "deferred — candidate cap, read on a later pass")
            tally.deferred += 1
            continue
        read += 1
        # Named before it is read, so a pass cut in the middle of this card's
        # read says which card it was (DRE-9470); the step's PYTHONUNBUFFERED
        # and the flush write it at once.
        _say(ident, "reading", flush=True)
        try:
            reason, count = decide(card)
        except _Refused as refusal:
            _say(ident, refusal.line)
            setattr(tally, refusal.bucket, getattr(tally, refusal.bucket) + 1)
            continue
        _say(ident, f"eligible: {reason} ({count})")
        # One try per pass, confirmed or not: a refused dispatch is a red
        # run, and the next card waits for a pass that is not failing.
        one.dispatch(card, reason, count)
        tried = True
    print(tally.line(live))
    return tally


#: Read last, so a `*_NEEDS` wording declared anywhere in the module is in it
#: (`_own_needs`, DRE-7967).
_OWN_NEEDS = _own_needs()


def main(argv=None) -> int:
    repo, slug = os.environ.get("REPO"), os.environ.get("REPO_SLUG")
    if not repo or not slug:
        print(f"{PREFIX} REPO and REPO_SLUG must both be set — nothing read",
              file=sys.stderr)
        return 2
    live = is_live()
    if not live:
        print(f"{PREFIX} {switch_reason.off_line(LIVE_VARIABLE, os.environ)}")
    try:
        tally = sweep(repo, slug, live=live)
    except reconcile.BoardHeld as held:
        print(f"{PREFIX} the read door holds the board — nothing read, nothing "
              f"dispatched: {held}")
        return 0
    finally:
        print(linear_ops.budget_line())
    for failure in tally.failures:
        print(f"{PREFIX} ERROR: {failure}", file=sys.stderr)
    return 1 if tally.failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
