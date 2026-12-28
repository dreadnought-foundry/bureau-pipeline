# Holds — every `needs-human` writer, why it holds, and what lifts it

The `needs-human` label is the pipeline's hold. A card that wears it is left
alone by the sweep, the fix loop's dispatch, the medic and limit recovery. Until
DRE-6173 the label was written from fifteen places in six files, and nothing
listed them. The bare label was the whole record, so nothing could tell a review
cap from a dead-run cap, and nothing knew what would lift either.

Now one file lists them. `config/holds.json` holds the vocabulary and one row
per writer. `scripts/hold.py` is the one module that reads and writes it, and
every card of epic DRE-6172 reads the hold through it. `python3
scripts/hold.py check` finds every writer in the tree and fails on any it
cannot match to a row. This page is the human-readable version of that file.

This card changes no behavior. No writer was edited. Every row describes a
site as it stands on `main` today, and a later card of the epic switches each
one to `hold.apply`.

## The vocabulary

Thirteen reasons, eight lift kinds and five readers, as exact strings:

- **Reasons:** `stranded-no-run`, `no-route`, `review-cap-spent`,
  `dead-run-cap`, `turn-cap-park`, `epic-rereview-twice`, `plan-critic-bound`,
  `fix-dispute`, `unfixable-check`, `operator-step`, `wip-cap-held`,
  `inherited-red-main`, `manual`.
- **Lift kinds:** `run-started`, `repo-on-rail`, `new-head`, `unpark-marker`,
  `blockers-terminal`, `cap-restored`, `inherited-checks-green`, `manual`. One more lift applies to every reason: `card-closed`, whenever the
  card is Done or Canceled. It is a rule, not a row.
- **Readers:** `sweep` (`reconcile.held`, `reconcile.live_promotion_refusal`),
  `fix-dispatch` (`reconcile.card_parked_for_human`, asked by
  `reconcile.fix_dispatch_blocked`), `medic` (`medic_retry.park_reason`),
  `limit-recovery` (`limit_recovery._held`) and `build`
  (`dedupe_dispatch.decide`, asked by `dedupe_dispatch.cmd_gate` before a
  build run moves its own card, DRE-9340). Both `sweep` readers let one
  held card through: a person's card under a `manual` hold
  (`promotion_wait.admits_manual_hold`, DRE-8646, below).

## Each reason, its lift and where the lift sends the card

The lift kind of each reason is fixed by the contract. `hold.py check` holds
every row to it, so a row cannot give itself a looser lift. The last column is
the hygiene lane's third write (DRE-6273), made after the label comes off and
the receipt is posted — save for `operator-step`, which the sweep lifts and
moves itself (below).

| Reason | Lifts by | Why | Where the lift sends the card |
| -- | -- | -- | -- |
| `stranded-no-run` | `run-started` | A 🧠 or ⏳ run receipt newer than the stamp proves a run started. The pipeline never starts that run itself — see below. | Nothing moves |
| `no-route` | `repo-on-rail` | Read off the card's current `repo:` label, never the stamp, because the usual fix is a person correcting the label. The Triage repair's `relabel` (DRE-8647) is the other way: the planner names the repo, and the repair sets the label and lifts it with `because=triage-repair`. | Triage → Planning |
| `review-cap-spent` | `new-head` | The review re-triggers were spent on one head. A pushed fix is a new head, and the review runs on it again. The sweep holds the card In Review for the operator — a code pull request's since DRE-9459, a proof record's since DRE-6841. | No move — the card is already In Review; Green Light → In Review for a card parked in Green Light before DRE-9459 |
| `dead-run-cap` | `unpark-marker` | Only an operator's `unpark` resets the death budget, and its `dead-run-budget-reset` marker is the fact. | Nothing moves |
| `turn-cap-park` | `unpark-marker` | The same budget reset. Two turn-cap deaths past green are the most a card ever gets. | Nothing moves |
| `epic-rereview-twice` | `manual` | The park ends in Triage for an operator. It gets one automatic repair first, once per card (`scripts/triage_repair.py`, DRE-8647): the epic is re-planned and the hold lifted with `because=triage-repair`. After that, the way back, `plan_critic.REAPPROVE_HOW`, is a person's act that leaves no fact a sweep can read. | Triage → Planning (re-planned), when the repair lifts it; otherwise nothing moves |
| `plan-critic-bound` | `manual` | Every bound park ends in Triage. It gets one automatic repair first, once per card (`scripts/triage_repair.py`, DRE-7178), which lifts it with `because=triage-repair`. After that, the way back is the same person's act. | Triage → Planning (rewritten, or an epic re-planned) or Green Light (a question), when the repair lifts it; otherwise nothing moves |
| `fix-dispute` | `new-head` | The fix loop's budget was spent on one head. A new head runs the review, the gate and the fix loop again. | Triage → In Review |
| `unfixable-check` | `new-head` | The red check was read on one head (its receipt is keyed `unfixable-check-hold @<sha8>`). A new head is read again. | Triage → In Review |
| `operator-step` | `blockers-terminal` | A planner-filed operator step is a person's to do once the work before it is finished. The card's `blockedBy` relations say when, and the sweep's promotion gate reads them. | Queued → Hand-work |
| `wip-cap-held` | `cap-restored` | A Queued child of an approved epic whose repo's WIP cap is 0. Nothing in that repo is built or promoted, so the child waits on the cap, and the sweep lifts the hold once the cap is above 0 again. | Nothing moves |
| `inherited-red-main` | `inherited-checks-green` | The medic held the card because every failing check on its pull request failed on the merge base too: the fault is on `main`, and the card waits on `main`, not on a person. The sweep lifts it once every one of those checks is green on `main` again, or with `because=new-head` once the pull request has a new head (DRE-8849). | Triage → In Review |
| `manual` | `manual` | A person chose it, or a writer created the card already held. Nothing a sweep can read says it is over. | Nothing moves, save a person's card (OPERATOR or WORKBENCH) whose blockers are all finished: the sweep carries it Queued → Hand-work with the label kept (DRE-8646) |

A `manual` hold — `epic-rereview-twice`, `plan-critic-bound`, `manual`, and any
label with no stamp — is lifted only by `card-closed` or by a person. Outside
Done or Canceled, nothing in this epic lifts it. The one exception is the
Triage repair (DRE-7178): a `plan-critic-bound` hold is lifted once per card by
`scripts/triage_repair.py`, with `because=triage-repair`, as it moves the
repaired card to Planning or Green Light — an epic, to Planning for a fresh
planning attempt with every finding in front of the planner (DRE-7181). Since
DRE-8647 the repair takes every card in Triage, with the repair
`config/triage-repair.json` names for its writer, so it also lifts an
`epic-rereview-twice` hold (the epic re-planned) and a `no-route` hold (the
card relabeled). Each reason it lifts carries `triage_repair_lift` in
`config/holds.json`; the holds it never lifts — `unfixable-check` and
`fix-dispute`, whose red check or spent fix budget a rewrite changes neither —
get an `unrepairable` receipt and stay held.

A `new-head` hold that is still stuck on the new head is re-parked with a fresh
stamp by the review, the gate or the fix loop. For a fix dispute there is a
second way back: an **Operator decision** comment starts the fix agent directly
(DRE-3451), and that run's Announce step takes the label off itself. With the
label off, `reason_of` answers nothing, so the hygiene lane never meets that
card.

A review cap is the exception (DRE-6247). An Operator decision on a card held
In Review for the operator under a live `review-cap-spent` stamp (DRE-9459) —
or parked in Green Light under one before DRE-9459 — starts the fix agent the
same way, but neither restart takes the label off: the fix run's Announce step
asks `hold.py reason` first, and the sweep's `_release_card` asks
`hold.reason_of` before it writes the label or the lane. On `review-cap-spent`
both stand down — the sweep posts only its answer note, naming the lane the
card is in — and the card waits, still held, for the fix's new head to lift
the hold. A card held In Review moves nothing on the lift; one parked in Green
Light goes back to In Review.

Nothing bounds how long a code card held In Review at the cap waits, and
nothing chases it — deliberately, for now. The `hand-work-overdue` alarm
reads proof cards only, the hygiene holds lane writes nothing on the card until
the new head is there, and extending the alarm to a code card is a card of its
own. The operator reads the wait off the question the sweep posts on the card
and the blocker it posts on the pull request when it holds. While the card
waits it takes no slot under `MAX_WIP` (`reconcile.counts_against_wip`),
because nothing is dispatched for it until a person acts.

A proof record the proof run owns never reaches this cap (DRE-6406, DRE-6650).
On a pull request on an `agent/DRE-<n>-proof-record` branch whose critic verdict
at the head is `REQUEST_CHANGES` — or whose critic `APPROVE` is bound to the
head, written there or carried to it, and which the merge gate's note declines
at that head as `proof record not proven:` — the sweep re-triggers nothing,
writes no `review-cap-spent` stamp and parks nothing: the fix agent is kept off
a record, and the proof run's re-run branch (`scripts/proof_dispatch.py`) is
what amends it. A record already parked under the stamp is read by that branch
in Green Light too, and the amended record's new head lifts the stamp here as
for any other card. Every other record — an `APPROVE` the gate has not declined
as not proven at the head, a red check, or no verdict at its head — is nudged
and capped as before. At the cap it is held In Review under the stamp with the
operator's question, never parked in Green Light (DRE-6841): a record's
refusal is `proof record not proven`, which the operator answers by accepting
rows, recording the event with `🔬 proof-observed`, or dropping the record.

### `operator-step` is lifted by the sweep

A planner files an operator step — something a person does once the cards
before it are finished — held from birth. Without a stamp its label reads
`manual`, and nothing a sweep can read says a `manual` hold is over, so the
card sat in the queue forever (DRE-6408). The stamp names the reason instead:

    🔒 hold: reason=operator-step at=none lifts=blockers-terminal by=<writer-file>

The lift is met when every `blockedBy` relation of the card is Done, Canceled
or Duplicate. Those relations are read only by the sweep's promotion gate
(DRE-6427), so the sweep lifts `operator-step` rather than standing down for
it: it calls `hold.lift` with `blockers-terminal` and carries the card from
Queued to Hand-work. The one-time pass over the cards already parked (DRE-6429)
lifts the same way.

`hold.lift_due` is not taught the lift kind and answers None for it outside
Done or Canceled — none of its callers passes the card's blockers — and the
hygiene lane does not ask about it (`hygiene_holds.OPEN_LIFTS`). A sweep that
lifts a hold is no reader of it, so `hold.py check` refuses a row carrying
`operator-step` that names `sweep` among its readers (`hold.LIFTERS`). Its
rows name `fix-dispatch`, `medic` and `limit-recovery`. The create seam is its
writer: `linear_ops.py subissue` and `oneoff` mark a card filed `needs-human` +
`no-code` with `operator-step` and stamp it `by=linear_ops.py` (DRE-6428).
The one-time pass over the cards filed before that,
`hand_work_migration.py operator-backlog`, is its second writer: it stamps a `manual`
operator hold `by=hand_work_migration.py`, and lifts and moves the ones with
nothing left to wait on (DRE-6429).

A card that still reads `manual` is no longer stuck for that reason alone
(DRE-8646, next section): the sweep carries a person's card under it to
Hand-work, but it never lifts the hold — nothing a sweep can read says a
`manual` hold is over.

### A person's card under a `manual` hold goes to Hand-work

DRE-7909 — an OPERATOR card, both blockers Done, a `needs-human` label with no
stamp — sat in Queued for seven days while every sweep logged that it was held
and wrote nothing on the card (DRE-8646). Hand-work is the lane a person works
from and dispatches nothing, so a hand-applied hold has no reason to keep a
person's card out of it.

`promotion_wait.admits_manual_hold(labels, bodies)` is the one predicate. It
answers True only when `hold.reason_of` is `manual` and the card's one routing
verdict is a person's (`routing_verdict.is_person_verdict`: OPERATOR or
WORKBENCH). Two verdicts, or none, answer False. Both `sweep` hold lines ask
it — the hold exit in `promote_ready` and the live re-check in
`live_promotion_refusal` — so the board read and the live read agree.

Such a card goes on past the hold exit through every gate after it, exactly as
an OPERATOR card does: the epic's lane, the relations read, the prose-blocker
gate, the open-agent-blocker gate, the epic gate, its own relation blockers and
the verdict reads. It is moved only where an OPERATOR card is moved, after all
of them. The move keeps the label: `hold.lift` is not called, no lift line is
posted, and the `🧹 Auto-promoted Queued → Hand-work:` receipt says
``Its `needs-human` label was kept: a person applied it with no hold stamp,
and only a person removes it.`` A person removes the label. A card held as an
`operator-step` is lifted on its move exactly as before.

A FLEET card under a `manual` hold, and every stamped hold the sweep stands
down for, is still not moved, and the live re-check still refuses it.

### `wip-cap-held` is lifted by the sweep when the cap is restored

A repo whose WIP cap is 0 builds and promotes nothing, and its sweep used to
say so in one log line that never reached the board. An approved epic there
sat silent, its children in Queued looking like cards waiting their turn
(DRE-7600, 2026-10-19). `scripts/repo_held_epics.py` ends that (DRE-7754).

On every full pass of a repo held at max_wip 0, `hold_pass` holds each Queued
child of the repo's approved epics that waits on the cap, and tells the epic
once with a `⏸️ repo-held:` receipt (the `repo-held-notice` act,
`docs/pipeline-acts.md`). The stamp is

    🔒 hold: reason=wip-cap-held at=none lifts=cap-restored by=scripts/repo_held_epics.py

A child carrying a live PARKED routing verdict does not wait on the cap and is
neither held nor listed. A child already held for another reason keeps that
hold, and the receipt lists it by its own reason. A child wearing the label
with no live stamp reads `manual` — a person's hold, or a stamp write that
failed after the label landed, and nothing on the card tells the two apart — so
it is never re-stamped: the receipt lists it as
`held (manual — needs-human with no hold stamp; a person lifts it)`, and the
pass prints a line naming it on every held pass while it stands that way.

On a full pass at a cap above 0 that the idle check does not report idle,
`lift_pass` reads the repo's Queued cards wearing the hold and lifts each one
whose live stamp is `wip-cap-held`, with `because=cap-restored`. Nothing
moves: the child waits on the dependency gate as it always did. Every other
hold is left alone.

The sweep calls both passes straight after its idle check, each in its own
`sweep-spend:` phase (`post_repo_held_notice`, `lift_wip_cap_holds`,
DRE-7755), and never on a `--promote-only` or `--close-only` pass. The lift
comes before the backstops and the board read, so a lifted child is
promotable on that same pass. An idle pass skips it: both idle checks count a
Queued card held `wip-cap-held` as waiting — Linear's counts every Queued card
of the repo, and the read door's skips a held card unless its live reason is
`wip-cap-held` — so an idle pass has none to lift. A pass the read door holds
(`linear-hold`) skips it too, and the next pass lifts. A read either pass
cannot make prints one `repo-held:` line and fails nothing; a write that
fails goes red with the sweep's other write failures. `hold.lift_due` answers None
for `cap-restored` outside Done or Canceled, as it does for
`blockers-terminal` — no caller passes it the repo's cap — so the sweep is its
only lifter. Its row names `sweep` as its reader, because the sweep's
promotion stands down for a held child until the lift pass releases it.

The act tag `repo-held` and the reason `wip-cap-held` are two different words
on purpose. No hold line may carry an act tag (below), and a reason spelled
`repo-held` would put the tag into every stamp.

### `inherited-red-main` is lifted by the sweep when `main` is green

On 2026-11-01 four foundry cards sat in Triage for four to eight hours with
nothing wrong with any of them. Each had an approved pull request that went red
because foundry's own `main` was broken, and the medic's housekeeping question
parked each one where the fix loop and the stale-merge-ref refresh do not
reach. `main` was green again by 9:22 PM PT, and an operator moved the cards by
hand at about 12:20 AM PT (DRE-8849).

Before the medic asks a person on an `ask-person` card with an open pull
request, `medic.yml#Hold the card on an inherited red main` reads the failed
run's head and its merge base, as `agent-fix.yml`'s inherited-failure step
does. When every failing check on the head failed on the merge base too
(`scripts/inherited_red_main.py medic-read`, through
`inherited_failures.inherited`), it holds the card at that head and moves it to
Triage instead of asking:

    🔒 hold: reason=inherited-red-main at=<full 40-hex head sha> lifts=inherited-checks-green by=medic.yml

The stamp carries the full head sha, as a `new-head` reason does, and
`hold.stamp_line` refuses anything else. The medic's receipt names the repo,
the failed checks and the merge base; nothing reads either back off the card.

On every full pass, `reconcile.return_inherited_red_main_holds` — right before
`refresh_stale_merge_refs` — reads this repo's Triage cards wearing the hold
whose live stamp is `inherited-red-main`, and each one's open pull request.
When the head is still the stamped sha and `stale_merge_ref.decide` answers
`refresh`, it lifts the hold with `because=inherited-checks-green`; when the
head has moved, with `because=new-head`. Either way the card goes to In Review
and gets one `inherited-red-main-return` note. Any other answer is one log line,
and the card stays held. The refresh then updates the branch with `main` on the
same pass. `hold.lift_due` answers None for `inherited-checks-green` outside
Done or Canceled, as it does for `cap-restored`, so the hygiene holds lane
never lifts it except by `card-closed`: the sweep is its only lifter. The
Triage repair gives such a card `wait` (`config/triage-repair.json`): no
planner runs and nothing is claimed.

### `stranded-no-run` waits on a person's re-send

This is the one reason whose lift waits on something a person does. The sweep
skips a held card entirely, and the relay dispatches only when a card enters
Todo, so nothing in the pipeline starts a run on its own. The pipeline already
made its unattended re-send once, before it held the card (DRE-5743's Todo
re-send, the row's tried-first step), and a second one is the move that already
failed.

So the run that lifts this hold is the one a person's re-send starts. Moving
the card out of Todo and back in Linear dispatches a run with the label still
on — no build run refuses a held card, and `validate_card.py` reads the label
only when a card is created. The first run receipt newer than the stamp lifts
the hold within one hygiene pass, with nothing on the card for the person to
clear. `linear_ops.py unpark` is the other re-send, and it takes the label off
itself before it moves the card.

### `no-route` reads the card's current `repo:` label

The lift is met when the `repo:` label the card wears now names a key of
`config/repo-map.json`. The stamp's qualifier — `repo:<slug>`, or `repo:none`
for a card with no `repo:` label — only records what the writer read when it
held the card. Two writers hold a card `no-route`: the sweep's stranded
watchdog, and the planning exit, which refuses a card none of whose `repo:`
labels is a key of `config/repo-map.json` before it stamps any routing verdict
and parks it in Triage (DRE-8145). A person can fix an unroutable card two
ways:

1. **Correct the label** — a typo, a wrong slug, or a missing `repo:` label
   added. This is the usual fix.
2. **Add the repo to `config/repo-map.json`** — onboard it to the dispatch
   rail.

Either one lifts the hold. A card still wearing an off-rail slug, or no `repo:`
label, does not lift, even if the slug in its stamp has since joined the rail.

## Why a Queued card has not moved — `🧾 promotion-wait:`

A Queued card whose blockers are all terminal can still be refused at five
exits of `promote_ready` that used to only log, since DRE-9882 waits at a
sixth for its own `Observe after:` time, and since DRE-10856 for its own
`Waits for stable:` line. Each is now said on the card,
once per card per reason (DRE-8646). The first line is

    🧾 promotion-wait: <reason> — <card id> <plain sentence>

followed by what the card waits on and what releases it. `<reason>` is one of:

- `wip-cap` — the fleet's WIP budget is spent. A build finishing frees a slot.
- `held` — a `needs-human` label a person applied by hand, with no stamp, on
  a card the sweep does not carry to Hand-work (a FLEET card — see "A person's
  card under a `manual` hold goes to Hand-work"). A person removing the label
  releases it.
- `epic-not-active` — its epic is not In Progress. The epic's approval
  releases it. An epic in Planning whose newest plan run is dead or was never
  found is clocked as one record for the epic, never one per child
  (DRE-8815): once its children's oldest receipt, or the run's end if later,
  is `STALL_MINUTES` old, the full sweep posts one `🚨 promotion-stalled:` on
  the EPIC and keeps the run red until a person re-runs the plan or sends the
  epic on. No other lane is clocked.
- `epic-gate` — the epic gate holds its epic (`epic_blockers_unmet`).
- `epic-cap-queued` — the epic cap has queued its epic in line.
- `observe-after` — a card bound for Hand-work (an OPERATOR or WORKBENCH
  verdict, a PROOF included) whose own `Observe after:` line names a time that
  has not come (DRE-9882). The comment names the line and the time in PT. The
  first pass at or after that time promotes it. It is a declared wait, never
  clocked: no `🚨 promotion-stalled:`, no idle-board line, and no
  `🔬 proof-waiting` hold for the late list to read. A line that does not
  parse never holds the card: it is promoted as before, with the proof
  dispatcher's one plain comment. A release the pass did not read — the read
  failed, or a build merge time cannot be read — leaves the card in Queued
  for the next sweep and says so in the log, never promoting it early. An
  unreadable merge time is told on the card with the proof dispatcher's one
  plain comment. A failed read is the pass's fault, not the card's: it is on
  the run's ledgers, never on the card — a read failure turns the sweep red
  on every pass it lasts, and a rate limit writes a `DEGRADED:` line each
  pass — until a pass reads the release.
- `observe-after-release` — the same card, whose relative `Observe after:`
  line counts from a release that has not happened: the release was read,
  and no build card of its epic has merged on this repo yet (DRE-9882). Its
  time cannot have come, so it stays in Queued, and because nothing on the
  next sweep ends that by itself the card is told — the comment quotes the
  line and names the epic and the repo. A build card of the epic merging
  here ends it; the next sweep then reads the time and, while it is ahead,
  says `observe-after` with it. An epic whose builds ship on another repo
  never releases on this one: a person rewrites the line with an absolute
  time. A declared wait, never clocked, like `observe-after`.
- `waits-for-stable` — any card whose own `**Waits for stable:** DRE-N` line
  (its own line, outside fenced code, once, one card id) names a merge
  bureau-pipeline's `stable` tag does not carry yet, or a card that has not
  merged (DRE-10856, `scripts/stable_wait.py`). DRE-N's merged pull request
  on `dreadnought-foundry/bureau-pipeline` is read with `card_pr`, and its
  merge commit is carried when `compare/stable...<sha>` answers a status in
  `channel_record.CARRIED`. The comment quotes the line and names the card and
  its merge; the log says `promotion: <card> waits for stable to carry …` on
  every pass. A declared wait, never clocked — a stuck channel raises its own
  alert (`scripts/channel_hold.py`). From any repo but bureau-pipeline both
  reads go out as `GH_SIBLING_READ_TOKEN` (the DRE-9468 sibling reader), and
  an empty pull request listing is checked against the repo itself first, so
  a token that cannot see bureau-pipeline reads as a failed read, never as
  `has not merged yet`. A read that fails leaves the card in Queued for the
  next sweep, with nothing on the card: a GitHub rate limit, or a pass that
  holds no sibling reader, is a `DEGRADED:` line, and any other failure goes
  on the sweep's read ledger, which turns the run red. A line that does not
  parse, or names a card not labeled `repo:bureau-pipeline`, never holds the
  card: it is promoted as before, with one plain comment saying the line was
  not read and why. Only a sweep that runs this code reads the line, so a
  repo whose sweep rides `@stable` reads it once `stable` carries DRE-10856.

- `in-joined-pull` — any card that another card's pull request in the same
  project names on its `Batch closes:` line (DRE-13580,
  `scripts/joined_pull.py`). The card is told once while that pull request is
  open, and once more if it has merged and the card is still open. A project
  that isn't live yet closes the card on the merge. In a live project a person
  closes it. The wait ends when that pull request closes without merging, or
  when somebody takes the card off its line, before the merge or after it.
  Once it has merged, moving the card to Planning also gets it built again.
  Only a merge into the default branch counts. An In Progress or In Review
  card named that way, with no open pull request of its own and no run alive,
  goes to Queued under the same notice and is not counted as a dead run. A
  card the WIP cap, its epic or an open blocker holds is told too. A pull
  request nobody finishes holds its cards with no alarm. A read that fails
  moves and promotes nothing, and goes on the read ledger, or is a `DEGRADED:`
  line for a rate limit. A declared wait, never clocked.

The once-only key is the pair `(card, reason)`: the comment's own head,
`🧾 promotion-wait: <reason> —`, read back off the card's whole thread through
`reconcile._surface_once`. A second reason gets its own comment. At the budget
exit, which comes first in the loop, the reason is read off facts already in
hand with no Linear read — `held` first, then `epic-not-active`, then
`wip-cap`. `epic-gate` and `epic-cap-queued` each cost a read, so they are said
on the first pass with room.

Nothing is posted for a card with a blocker that is not terminal (the blockers
line names it), another repo's card, an epic, or a card whose relations were
not read to the end. A stamped hold is not said again — its `🔒 hold:` stamp
already says why — nor is an open `🛑 Agent blocked` marker, nor any of the
ten refusals that already post once under their own tags.
`promotion_wait.SAYS_WHY` lists every opener a Queued card's thread may carry
as the sweep's answer. The comment is a report, not an act: it is declared
`not-an-act` in `config/pipeline-acts.json`'s `unconverted` block.

## The stamp

Each writer posts one line, the first line of its own comment, under the
pipeline's own Linear identity, right after the label:

    🔒 hold: reason=<code> at=<qualifier or none> lifts=<lift-kind> by=<writer-file>

The qualifier follows the lift kind: the full head sha for `review-cap-spent`,
`fix-dispute` and `unfixable-check`, and for `inherited-red-main`, the head the
medic read; `repo:<slug>` for `no-route`; and `none` for the other eight. `hold.stamp_line` refuses any other pairing, so a wrong
qualifier fails at the writer and never at the lift. `hold.py apply` exits 2 on
the same input before it writes anything. A writer that lands the label itself
posts only the stamp, through `hold.post_stamp`: `dead_run.py park --reason
<code>` writes the label and Queued, both or neither, and stamps
`dead-run-cap` or `turn-cap-park` only once both have landed (DRE-6178).

A writer other than the hygiene agent that lifts a hold posts the lift line
through `hold.lift`, after the label comes off:

    🔓 hold lifted: reason=<code> because=<lift-kind or card-closed or operator or triage-repair or deferral-routed> by=<writer-file>

`triage-repair` is the Triage repair's own lift (DRE-7178), and no lift kind:
no sweep reads a fact and lifts on it. `scripts/triage_repair.py apply` lifts
a card's hold once per card, after the outcome's own writes and before it
moves the card out of Triage, so the plan run the move fires is not refused
for the hold — one of three reasons, each declared under `triage_repair_lift`
(DRE-8647); a card that wears no hold gets no lift line:

    🔓 hold lifted: reason=plan-critic-bound because=triage-repair by=triage_repair.py
    🔓 hold lifted: reason=epic-rereview-twice because=triage-repair by=triage_repair.py
    🔓 hold lifted: reason=no-route because=triage-repair by=triage_repair.py

`deferral-routed` is the release train's own lift (DRE-11538), and no lift
kind either: on a surface that declares `infra`, `release_deferral.file_deferral`
lifts the `manual` hold of an open deferral card whose newest line the train
deploys by itself, as it turns the card automatic. A later hand line puts the
hold back through `hold.apply`, with reason `manual`:

    🔓 hold lifted: reason=manual because=deferral-routed by=scripts/release_deferral.py

The hygiene agent's own lift is its receipt instead: act `hygiene-hold-clear`,
tag `hyg-hold-cleared`, cause `reason=<code> because=<lift-kind>`.

Neither line may contain `budget exhausted`, `holding for a human`,
`held-for-human`, `needs-human`, `dead-run-requeue`, `turn-exhaustion-requeue`
or any tag in `config/pipeline-acts.json`. Each of those is a key some reader
already counts. Both comment writes are declared `not-an-act` in that file's
`unconverted` block: the stamp is the label's record and the lift line is its
receipt.

### A spent stamp is nobody's reason

The newest stamp on a card is its current hold, unless it is spent. Any one of
three newer comments spends every stamp older than it:

1. a comment opening with a `🔓 hold lifted:` line,
2. a comment carrying a `hyg-hold-cleared` receipt, or
3. a comment carrying the `dead-run-budget-reset` marker.

`hold.read_stamp` then answers nothing, as if the card had never been stamped.
A label standing over a spent stamp is a person's hold and reads `manual`:
every reader respects it, and nothing in this epic lifts it outside Done or
Canceled. This is what keeps a person's hand-applied label from being read as
an old machine reason whose condition is already met. A stamp written after
the retiring line is live again, which is how a re-park on the same head works.

## How a hold lifts

The hygiene agent's holds lane, `scripts/hygiene_holds.py` (DRE-6180, DRE-6273),
lifts a hold whose reason has cleared, once an hour, with nobody touching the
card, and sends the card back to the lane where the pipeline resumes it.

**What it reads.** Holds outlive the five lanes the hygiene board read covers,
so the lane reads its own candidates: one paged Linear query, fifty issues a
page, for every issue carrying `needs-human` in any lane. The query passes
`includeArchived: true` and selects `archivedAt`. Linear leaves archived issues
out of every issue query by default, and a Done card the team's auto-archive
put away is exactly the kind a stale label sits on. Each candidate's newest
live stamp is read with `hold.read_stamp`, the whole thread where the
fifty-comment window was cut short.

**What it lifts.** Five lift kinds. Three are finished by the label alone:

- `card-closed` — any card in Done or Canceled, whatever its stamp says and
  whether it has one. The cause names the stamp's reason, or `reason=manual`
  for a card with no live stamp. This is how the 207 stale labels counted on
  2026-10-07 come off.
- `run-started` — a 🧠 or ⏳ run receipt newer than a `stranded-no-run` stamp.
  The lane reads the receipt and never starts a run.
- `unpark-marker` — asked of `hold.lift_due` for a `dead-run-cap` or
  `turn-cap-park` stamp. An operator's `unpark` already moved the card.

None of those three moves the card. The other two leave a card in a lane
nothing resumes, so each also moves it (DRE-6273):

- `new-head` — the head sha of the card's open pull request differs from the
  stamped sha. The lane reads the head off the leg's own pull-request listing:
  the newest open pull request whose branch carries the card's identifier. No
  open pull request means no lift. A `review-cap-spent` card the sweep held
  In Review for the operator — a code pull request's since DRE-9459, a proof
  record's since DRE-6841 — is already there, and the lift moves nothing; one
  the sweep parked in Green Light before DRE-9459 (DRE-6181) goes from
  Green Light to In Review — and a
  `fix-dispute` or `unfixable-check` card the fix loop parked in Triage
  (DRE-6179) goes from Triage to In Review — the lane its open pull request
  says it is in. The push that made the new head has already started the
  review, and a head still stuck is re-parked with a fresh stamp on that head.
- `repo-on-rail` — the card's current `repo:` label names a key of
  `config/repo-map.json`. The lane reads the label off the card,
  never the stamp's qualifier, so a label a person corrected lifts the hold
  as much as a slug that joined the rail, and a `repo:none` stamp lifts once
  the card wears an on-rail label. A `no-route` card the sweep parked in
  Triage (DRE-6177), or the planning exit refused there (DRE-8145),
  goes from Triage to Planning. The Triage lane leaves such a card alone
  while the hold stands (DRE-6190), so it is still there to be found. Planning
  and not Queued: a card that has been through Triage since its newest
  routing verdict is refused `stale-verdict` in Queued (DRE-4962), and
  Planning's exit routes it afresh. The Triage lane's own repairs follow the
  same rule (DRE-8862): when `hygiene_triage.py` makes a card's prose blocker
  true with a relation — its case (6) — or finds its dependency loop broken
  by a closed card — case (7) — it returns the card to Queued only when its
  newest routing verdict was written after its last trip through Triage, and
  otherwise to Planning, under the same `hyg-triage-returned` receipt with
  the lane named at the end of the cause. It asks the promotion sweep's own
  `routing_verdict.stale_verdict_refusal`, so the two can never disagree.
  Before this, DRE-8709 sat in Queued, refused `stale-verdict` on every pass,
  from a hygiene return one afternoon until a person re-planned it the next
  morning.

The move is made only from the lane the hold parked the card in. A card a
person has already moved anywhere else is lifted and moves nothing.

A lift is two writes, in order: the label comes off, then the agent's own
receipt, act `hygiene-hold-clear`, tag `hyg-hold-cleared`:

    🧹 hygiene: hyg-hold-cleared — reason=<code> because=<lift-kind> · <HH:MM PT>
    evidence: <what was read>

The cause is `reason=<code> because=<lift-kind>`. The evidence names the
stamp's qualifier and the live fact that met it — the run receipt or budget
reset, the open pull request and its new head, or the live `repo:` label —
and, for a `new-head` or `repo-on-rail` lift, the lane it was read in; or
`lane Done` / `lane Canceled` for the universal lift. The receipt spends the
stamp it lifted, like every `hyg-hold-cleared` receipt.

**The third write is the lane move.** A `new-head` or `repo-on-rail` lift
from the lane the hold parked the card in adds a state write after the
receipt: In Review, or Planning. The label is already off when that write
fires a run, so the plan-gate does not refuse a plan run for it. Every other
lift moves nothing. In Review and Planning are both lanes the hygiene agent
may write (`hygiene.destinations()`); the lane proposes no other lane write and
no `gh` write.

**An archived card is unarchived for the write and re-archived after it.** A
card whose read carried `archivedAt` takes four writes: unarchive, the label
off, the receipt (whose evidence also says `archived`), and archive again. So
the lane never depends on whether Linear accepts a label write on an archived
issue, and the card ends archived as it began, with the re-archive's time as
its new `archivedAt`. The guard admits the archive write only on a Done or
Canceled card the read said was archived (DRE-6248). An archived card outside
Done or Canceled is left alone like any other open hold.

**What it leaves.** A `manual` hold — `epic-rereview-twice`, `plan-critic-bound`, `manual`, and any
label with no stamp — is lifted only in Done or Canceled. Anywhere else it waits
for a person, and the lane writes nothing on it. An `operator-step` hold outside
Done or Canceled is the sweep's to lift, and the lane leaves it too. A label
standing over a spent stamp is the same person's hold, and the summary names
it once as `held manual` so somebody sees the label came back.

**One reset, one lift.** A budget reset retires the stamp it follows, so the
label over it reads `manual`. A fresh `dead-run-cap` or `turn-cap-park` stamp
after the reset is the card parked again with the reset's budget spent, and
it is not lifted by the reset that came before it. Only a reset newer than the
live stamp would meet the lift, and `unpark` takes the label off itself when it
posts one.

**A pass is bounded.** The lane lifts at most `HYGIENE_HOLDS_MAX_LIFTS` holds a
pass, default 40, so a pass makes at most about 160 Linear writes — four for
an archived closed card, three for a lift that moves the card. A value that
is not a positive integer stops the lane with the variable named. Order inside
the cap:

1. lifts met on an open card (`run-started`, `unpark-marker`, `new-head`,
   `repo-on-rail`), oldest stamp first;
2. then the `card-closed` lifts, oldest stamp first;
3. then the closed cards with no live stamp, by identifier.

A hold whose reason has just cleared lifts within one pass, whatever the stale
backlog behind it. Every lift over the cap is a summary row reading
`over the per-pass cap of <n> — carried to the next pass`, recommending a wait,
so an operator can watch the backlog drain. The pass that finishes the backlog
is the first with no carried row. A read-only dry plan on 2026-10-08 found 591
held cards across the fleet, 534 of them closed cards in the home leg — about
fourteen passes at the default.

## The reader rule

`hold.respects(labels, bodies, reader)` answers whether a reader stands down
for a card:

- no label — no;
- the label with no live stamp — yes;
- a stamp with a reason the registry has no row for — yes, failing closed;
- otherwise — whether a row carrying that reason names the reader.

Every reader asks it, with its own name (DRE-6182): `reconcile.held` and the
sweep's live re-read before a promotion, `reconcile.live_promotion_refusal`,
as `sweep`; `reconcile.card_parked_for_human`, which `fix_dispatch_blocked`
asks, as `fix-dispatch` beside its unchanged lane test; `medic_retry.park_reason`
as `medic`, whose sentence names the reason and its lift kind (`reason manual`
for a label with no live stamp); and `limit_recovery._held` as
`limit-recovery`. A spent stamp reaches each of them through `read_stamp`, so
a label a person put back by hand after a lift is read as `manual`, never as
the old stamped reason. The medic's and limit recovery's exception for a
Linear Sync or Merge Gate rerun (`medic_retry.park_rule_applies`) is by
workflow and stays where it is. A hold stops limit recovery re-entering a
card, never noticing it: a held card whose limit-death marker has stood past
`dead_run.LIMIT_DEATH_CLOCK_MINUTES` gets one `⚠️ limit-recovery:` hand-off
receipt and turns the sweep red as a standing defect, with no label or lane
change (DRE-4208).

Every row names the four readers `sweep`, `fix-dispatch`, `medic` and
`limit-recovery`, so no reader's answer changed when they moved onto the
registry. Only the rows carrying `dead-run-cap` or `turn-cap-park` also name
`build` (DRE-9340). A later card that lets a reader through for one
reason changes that row's `readers`, and nothing else. The one exception is
not a row: `manual` has none, so the sweep's two promotion lines ask
`promotion_wait.admits_manual_hold` after `respects` and let a person's card
through to Hand-work (DRE-8646).

Some code still reads the bare label alone, and that is deliberate. Each of
these refuses or reports on any hold, whatever its reason — the same
fail-closed answer an unknown reason gets: the plan-gate
`dedupe_dispatch.parked_for_a_person`, the medic's run-log line
`limit_death_record.needs_a_person`, the proof dispatcher's
`proof_dispatch.first_run` and `proof_dispatch.held_on_the_lane` (which names
the label off the lane read at no request, DRE-6464), the Triage lane's
`hygiene_triage.left_for_a_person`,
and `linear_ops.cmd_state`'s building-card guard. An exception for one of
them is a `readers` entry and a card of its own.

`hold.py reason <CARD>` prints the same answer `reason_of` gives for the live
card, for a shell step to read. It prints nothing when the label is off and
exits 0 in every case, including a failed Linear read.

## The anchor rule

A row names its site by three things:

- `file` — the file the site is in. A workflow step moved to `scripts/<name>.sh`
  is read through its workflow (`step_shell.workflow_source`) and keeps the
  workflow as its file, as `check_act_receipts.py` does.
- `scope` — the enclosing Python function (`<module>` at the top level), the
  workflow step's `name`, or the shell function in a script no step delegates
  to.
- `anchor` — a literal phrase in that scope's text. It is a phrase of the
  receipt the site posts beside its label write, or a constant the scope names.
  It is **never** the label-write line itself, so swapping `add_label` for
  `hold.apply` changes no row.

When one scope holds two sites, each site's text is a window of twelve lines
before and after it that never crosses the other site. An anchor matching no
site, or two, fails on the row. A site no row matches fails by its location. A
row changes only when its site moves to another scope or its receipt is
reworded, and `hold.py check` names the row.

The writers are discovered, never listed. In `scripts/**/*.py` the check reads
the code: a call to `add_label` with the hold label, a call to `dead_run.park`
(or to `park` inside `dead_run.py`), a tuple or list carrying `"needs-human"`,
and a `hold.apply` call. In `.github/workflows/*.yml` and `scripts/*.sh` it
reads the text: `add-label <card> needs-human`, `--label needs-human` and
`hold.py apply`. `linear_ops.py`'s create commands take the label as an argument
from their caller, so the label write at creation is not a site. A card
`create` makes already held reads `manual`. `subissue` and `oneoff` stamp a card
the planner files `needs-human` + `no-code` as an operator step, and that stamp
is a site, `_file_operator_hold` (DRE-6428).

## Every writer, and what is tried first

One row per site and reason. The tried-first step is what the pipeline does
without a person before it holds.

| Site (file · scope) | Anchor | Reason | Lifts by | Readers | Tried first |
| -- | -- | -- | -- | -- | -- |
| `scripts/reconcile.py` · `flag_stranded` | `WATCHDOG_TAG` | `stranded-no-run` | `run-started` | sweep, fix-dispatch, medic, limit-recovery | The sweep's one Todo re-send (DRE-5743) |
| `scripts/reconcile.py` · `flag_stranded` | `WATCHDOG_TAG` | `no-route` | `repo-on-rail` | sweep, fix-dispatch, medic, limit-recovery | The move to the operator's queue (DRE-6177) |
| `scripts/planning_route.py` · `_refuse_no_repo` | `NO_REPO_TAG` | `no-route` | `repo-on-rail` | sweep, fix-dispatch, medic, limit-recovery | None — the planning exit never guesses a repo from the card's text; the label is a person's to add, and the hold lifts on it (DRE-8145) |
| `scripts/reconcile.py` · `hand_review_nudge_to_person` | `REVIEW_NUDGE_CAP_KEY` | `review-cap-spent` | `new-head` | sweep, fix-dispatch, medic, limit-recovery | Three review re-triggers on the head, then the question for the operator (DRE-6181); none at all when the gate holds the head for a closed pull request's rejected work, asked on the first sweep (DRE-10802) — the card held In Review with it, a code pull request's since DRE-9459 and a proof record's since DRE-6841 |
| `scripts/reconcile.py` · `hand_dead_run_to_planner` (In Progress or In Review, no PR) | `held-for-human` | `dead-run-cap` | `unpark-marker` | sweep, fix-dispatch, medic, limit-recovery | Two requeues, then one hand-off to the planner on a silent death (DRE-6178, DRE-6186) |
| `scripts/dead_run.py` · `_cmd_park` | `PARK_STATE` | `dead-run-cap` | `unpark-marker` | sweep, fix-dispatch, medic, limit-recovery | Two requeues, then one hand-off to the planner on a silent death (DRE-6178, DRE-6186) |
| `scripts/dead_run.py` · `_cmd_park` | `PARK_STATE` | `turn-cap-park` | `unpark-marker` | sweep, fix-dispatch, medic, limit-recovery | One requeue after a death past implementation green (DRE-4366) |
| `scripts/rereview_watch.py` · `_fire` | `BOUND_PARK_LANE` | `epic-rereview-twice` | `manual` | sweep, fix-dispatch, medic, limit-recovery | The watcher's first firing asks for the review again |
| `.github/workflows/plan.yml` · First critic — the bound parks in Triage | `the plan goes on to neither the second critic nor Green Light` | `plan-critic-bound` | `manual` | sweep, fix-dispatch, medic, limit-recovery | The pipeline's own second chance |
| `.github/workflows/plan.yml` · Review — the review died | `PARK_NOTE` | `plan-critic-bound` | `manual` | sweep, fix-dispatch, medic, limit-recovery | The pipeline's own second chance |
| `.github/workflows/plan.yml` · Review — the second critic passed a plan the first critic held | `plan_critic.py held-park` | `plan-critic-bound` | `manual` | sweep, fix-dispatch, medic, limit-recovery | The pipeline's own second chance |
| `.github/workflows/plan.yml` · Review — the second critic produced no result | `could not decide on this plan` | `plan-critic-bound` | `manual` | sweep, fix-dispatch, medic, limit-recovery | The pipeline's own second chance |
| `.github/workflows/plan.yml` · Re-check the revised plan — review mode | `the revision did not pass the plan's own gates` | `plan-critic-bound` | `manual` | sweep, fix-dispatch, medic, limit-recovery | The pipeline's own second chance |
| `.github/workflows/plan.yml` · Review — the bound parks the plan in Triage | `nothing reaches Green Light until a person settles it` | `plan-critic-bound` | `manual` | sweep, fix-dispatch, medic, limit-recovery | The pipeline's own second chance |
| `.github/workflows/plan.yml` · One-off critic — park in Triage | `one-off-park.md` | `plan-critic-bound` | `manual` | sweep, fix-dispatch, medic, limit-recovery | The one-off critic's send-back rounds, then the bound exit (DRE-6456) |
| `.github/workflows/agent-fix.yml` · Escalate checks the loop structurally cannot fix | `unfixable-check-hold` | `unfixable-check` | `new-head` | sweep, fix-dispatch, medic, limit-recovery | The fix run itself, which read the check |
| `.github/workflows/agent-fix.yml` · Report (`park_for_human` in `scripts/report_fix_result.sh`) | `park_for_human` | `fix-dispute` | `new-head` | sweep, fix-dispatch, medic, limit-recovery | The fix loop's rounds, up to its budget |
| `scripts/model_adoption_actions.py` · `<module>` (`QUESTION_LABELS`) | `The question card` | `manual` | `manual` | sweep, fix-dispatch, medic, limit-recovery | None — a person, or a writer creating a card already held, chose it |
| `scripts/release_deferral.py` · `<module>` (`CARD_LABELS`) | `a person finishes it, nothing builds it` | `manual` | `manual` | sweep, fix-dispatch, medic, limit-recovery | None — a person, or a writer creating a card already held, chose it; the release train lifts it with `because=deferral-routed` when the card's newest line becomes routed (DRE-11538) |
| `scripts/release_deferral.py` · `file_deferral` (an open card turned to a hand card) | `This card now needs a person:` | `manual` | `manual` | sweep, fix-dispatch, medic, limit-recovery | None — the newest line is one only a person can deploy, so the card is held for a person as a card newly filed for that line is (DRE-11538) |
| `scripts/linear_ops.py` · `_file_operator_hold` (`subissue`, `oneoff`) | `filed as an operator step` | `operator-step` | `blockers-terminal` | fix-dispatch, medic, limit-recovery | None — the card is filed held by design; the sweep lifts it when every blocker is terminal |
| `scripts/hand_work_migration.py` · `_convert_one` (`operator-backlog`) | `one card of the operator-backlog pass` | `operator-step` | `blockers-terminal` | fix-dispatch, medic, limit-recovery | None — the card already wears the hold; the pass names the reason a person's label left unsaid |
| `scripts/repo_held_epics.py` · `_hold` (`hold_pass`) | `Hold one Queued child for the cap` | `wip-cap-held` | `cap-restored` | sweep | None — a cap of 0 is the repo's own hold, and nothing in it is built or promoted until a person restores the cap |
| `.github/workflows/medic.yml` · Hold the card on an inherited red main | `inherited_red_main.py" medic-read` | `inherited-red-main` | `inherited-checks-green` | sweep, fix-dispatch, medic, limit-recovery | The medic's diagnosis and its read of the head's and the merge base's check runs (DRE-8849) |
| `scripts/review_follow_up.py` · `<module>` (`PERSON_LABELS`) | `The card a person reads` | `manual` | `manual` | sweep, fix-dispatch, medic, limit-recovery | None — a person, or a writer creating a card already held, chose it |

`scripts/dead_run.py`'s site is `dead_run.py park`, which the build run's Report
step (`scripts/report_agent_result.sh`) calls when either budget is spent.

## Which holds are tried first, and how

One row per reason. The receipt is the phrase on the card that records the
attempt. `hold.py check` fails a row whose receipt occurs nowhere under
`scripts/` or `.github/workflows/`, so no row can name an attempt nothing
records.

| Reason | What runs first, with no person | The receipt that records it |
| -- | -- | -- |
| `stranded-no-run` | The sweep re-sends a promoted card no run started on, once (DRE-5743), in Todo or In Progress alike (DRE-7108). | `card was promoted and no run started — re-dispatched` |
| `no-route` | The card moves to the operator's queue under the `card-stranded` act. The move lands with DRE-6177. The planning exit's refusal tries nothing first: it never guesses a repo (DRE-8145). | `card-stranded` |
| `review-cap-spent` | Three review re-triggers on the head, then the evidence-built question for the operator, on the card and as a blocker on the pull request (DRE-6181). The card is held In Review, not parked in Green Light — a code pull request's since DRE-9459, a proof record's since DRE-6841. | `review-nudge-cap` |
| `dead-run-cap` | Two requeues at the same budget, then — on a silent death, with no pull request and no blocker note — one hand-off to the planner. The Report step's cap has asked `dead_run.decide` since DRE-6178, and the sweep's two no-PR caps ask it through `hand_dead_run_to_planner` since DRE-6186; what the sweep sees at its cap is always the silent death. A credential refusal or an API or model death at the cap holds as today, because neither says anything about the card's size. | `✂️ dead-run-cap → Planning:` (`hold.DEAD_SPLIT_MARK`) |
| `turn-cap-park` | One requeue at the same budget after a death past implementation green (DRE-4366). | `turn-exhaustion-requeue` |
| `epic-rereview-twice` | The watcher's own first firing asks for the second critic's review again. | `asked for the review again` |
| `plan-critic-bound` | The pipeline's own second chance before each park: a revision round after a send-back, a re-run at a higher turn ceiling after a turn-cap death, a second ask after no result. Then, before the park, the bound exit (`scripts/plan_bound.py`, DRE-6455) reads the worst finding of every send-back round on the attempt and tries it without a person — a business choice goes to the CEO as one Green Light question when it is in words he reads, and otherwise the planner gets one more rewrite on a fresh attempt, once per card. | `plan_bound.py exit`, called in each of the seven steps ahead of the hold (the one-off park's since DRE-6456), beside the round record `plan-critic: stage=<stage> round=<n>` and the 🔁 notices |
| `fix-dispute` | The fix loop's rounds on the pull request, up to its budget. | `Fix budget exhausted` |
| `unfixable-check` | The fix run itself, which read the red check and found nothing to fix. | `unfixable-check-hold @` |
| `operator-step` | None — the step is a person's by design, and it waits only on its blockers. | — |
| `wip-cap-held` | None — a cap of 0 is the repo's own hold, set in its reconcile stub, and nothing in the repo is built or promoted until a person restores it. | — |
| `inherited-red-main` | The medic's diagnosis of the failed run, and its read of the head's and the merge base's check runs: every failing check on the head failed on the merge base too. | `medic-next-step: class=` |
| `manual` | None — a person, or a writer creating a card already held, chose it. | — |

## The merge gate does not read the hold

The CEO decided on 2026-10-02 that `needs-human` does not block merging.
`tests/test_hold_registry.py` holds `scripts/merge_gate.py` and
`scripts/merge_sweep_gate.py` to it: neither may read `HOLD_LABEL` or the
literal `needs-human`.
