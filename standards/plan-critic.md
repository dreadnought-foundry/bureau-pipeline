# Plan-critic standard — two critics, three moments, one bound

A plan is read twice before agents build it, and the two readings ask
**different questions**. If they asked the same one, the second would be waste.
The difference is what the plan IS at each moment.

There is a third moment and it is **the first critic reading a card that owes
no plan** — a one-off, on its way to the build queue. Two critics, three
moments: the one-off stage is a stage, not a role, and it shares the first
critic's agent, ladder, brief and result grammar.

The mechanical form of everything below is `scripts/plan_critic.py`; the rail
that runs it is `.github/workflows/plan.yml`. This is the human form.

## The first critic reviews a moving document

**Question: is this fit to take the CEO's time?**

Does every card carry observable acceptance criteria, a repo, a size? Do the
cards sum to the epic? Is anything plainly ambiguous? Do two cards touch the
same file?

**"Observable" is not enough on its own — ask WHEN it becomes observable.** A
criterion whose verb is *observed*, *watched* or *seen in production*, or that
names a run id, a deploy, a live account or a tag move that does not exist yet,
can only be met after the change is merged — and a criterion that requires the
merge **cannot gate the merge**. That is a card defect readable here, so send it
back with the build card keeping what a reviewer can check against the diff. On
an epic, the send-back asks for the observation as a criterion on the epic's
`PROOF:` card, which the proof run observes after the release: inside an epic
it is never filed as a `needs-human` card, and the person-card check below
refuses one. On the one-off route below, which reads cards through this same
standard and has no PROOF card, the send-back asks for two cards, and for a
one-off card only the observation becomes a follow-up carrying `needs-human`
and `no-code`, blocked by the build card (`standards/card-quality.md`, the
DRE-3075 section).

DRE-3075 was filed with two such criteria and every agent downstream then
behaved correctly: the build agent met the one provable criterion and said "not
provable before merge" for the rest, the critic blocked on unmet criteria, the
fix agent had no code to change and burned four dispatches establishing that,
and PR #252 sat `CONFLICTING` for eleven hours until an operator decision moved
it. Nobody was wrong; the card was, and the cost landed on the human. Caught
here it costs one send-back.

**And an observation-gated seam INSIDE one epic is a send-back at this critic,
not advice.** When a plan holds a card somebody has to watch run before the work
behind it can start, everything past that card is a second epic wearing the
first one's number — nobody can cost it until the first half has been observed —
and the finding is one sentence:

    DRE-3215, DRE-3217, DRE-3218: wait on observing DRE-3166 live — that is a child epic under this one, not a later step.

The reader is `scripts/plan_seam.py`: relation-based, walking the `blocks`
relations of `children-json` joined with `children-detail`, with the epic's
closing card excluded because it is blocked by every other child by
construction and would make every observation card look like a seam. (An epic
planned before 2026-09-12 carries a second closing child — DRE-3669 stopped the
planner filing one — and it is dropped the same way, for the same reason.) The gate is
`scripts/plan_seam_gate.py`, and it is what makes this finding a decision rather
than input — it rewrites the critic's result file before `plan_critic.py decide`
reads it, so the round is a `SEND_BACK` with the seam as its reason whatever the
model wrote. The re-plan is told what the answer is: not reordering the cards,
but two epics, with the far side cancelled here and re-created as a sibling
blocked on this epic's PROOF card. See
`When a plan is two epics — the observation-gated seam (DRE-3244)` in
`standards/card-quality.md` for the shape.

**A PROOF criterion the proof run cannot read is a send-back at this critic
too, and so is one reading an operator step the PROOF card is not blocked by**
(DRE-6606). DRE-6543 asked for repository variables the read token answers 403
to, DRE-6431 asked for repos in organizations the token cannot reach, DRE-6042
asked for a log line nothing printed yet, and DRE-6543 read a variable as set
while setting it was the open operator card DRE-6478 — every one readable off
the plan before the CEO approved it. The reader is `scripts/plan_proof_reach.py`,
run straight after the seam in the same step: it reads each open PROOF child's
acceptance criteria (closing rows skipped) against `config/proof-reach.json`
through `scripts/proof_reach.py`, and against every open operator card — a
sibling, or any open card on the board wearing an operator label, read by its
own `operator-cards` command — that the criterion names by id or by a
backticked token in that card's title. A PROOF card is never an operator card,
so a proof never flags itself or another proof. The findings are appended to
the seam's structural file, so the same gate makes the round a `SEND_BACK`, one
sentence each:

    {proof}: criterion “{criterion}” asks for a reading the proof run cannot make — {what} ({why}); write it as what the run can observe, or drop it.
    {proof}: criterion “{criterion}” reads the result of operator step {operator} (“{title}”) and is not blocked by it — add the blockedBy relation, or reword the criterion.
    {proof}: criterion “{criterion}” sends a press on the sandbox project to a person — write it as a `Sandbox press:` step the proof run makes as the console proof-reader, or drop it.
    {proof}: criterion “{criterion}” waits on the operator's press, a step only a person can make after merge — write that step where standards/card-quality.md sends it (a machine-step row, a proof-stage block on this PROOF, or a card with a kept act's, the CEO's sign-in's or a production step's declared line), and write the criterion as the reading of its result.
    {proof}: proof-stage block — {refusal}
    {proof}: criterion “{criterion}” starts its window after a release tag the proof run reads, and `proof_release.py` names the newest tag carrying a merge, which the release train re-cuts without the epic's merges — anchor the window on the epic's own merges or a time the plan states, or drop it.

The re-plan answers the first by rewriting the criterion as what the run can
observe, and the second with the formal `blockedBy` relation. The third
(DRE-7779) is a `waiting for the operator's press:` or `needs the CEO's press:`
row for a press on the sandbox list in `standards/card-quality.md`, on a PROOF
whose repo holds the console proof-reader: since DRE-7772 that press is the
proof run's own `Sandbox press:` step, so the re-plan writes it as one. The
fourth (DRE-7950) is every other `waiting for the operator's press:` row, on a
PROOF for any repo. A press only a person can make after merge — a machine
update, a night-window apply — is a step the re-plan writes where the
standard's rule sends it: a machine-step row, a `proof-stage` block on the
PROOF, or a card carrying a kept act's, the CEO's sign-in's or a production
step's declared line, and never as an operator card standing in front of the
PROOF (DRE-9734); the criterion reads that step's result. A proof row waiting
on the press is how proof records came to park on the operator. A criterion
the third refuses is not refused again by the fourth, and a `needs the CEO's
press:` row — a business decision of his — is not the fourth's. The fifth
reading, `FINDING_PROOF_STAGE` (DRE-9734), is one line per refusal DRE-9733's
`proof_stage.check_card` gives a PROOF's `proof-stage` block, checked with
`main` read as `PLAN_TIME_SHA`, so a broken block goes back before anything is
built. The sixth, `FINDING_MOVING_TAG` (DRE-10088), is a criterion that names
an hour, day or window and starts it after a release tag — the window, or `it`,
`which` or `that`, `begins after`, `starts after` or `opens after`, and the
noun `tag` follows `after` in the same clause, with no comma, semicolon or
colon between — on every PROOF, for every caller. A window anchored on a merge
or a stated time is not refused when a later clause names a tag, so the remedy
the line gives passes. Other wordings of the same defect, like "the first hour
after the newest tag" or "later than every release tag", are deliberately out
of the rule's reach, and the plan critic reads them. It catches an hour keyed
to the newest console tag: `proof_release.py` names the newest tag carrying
a merge, and the console train re-cut it about every 40 minutes on 2026-12-09
with none of the epic's merges, so DRE-9827's hour moved past each hour as it
came and never arrived. The re-plan anchors the window on the epic's own
newest merge or a time the plan states. A criterion that only names release
tags, like DRE-9827's release row, is not refused. Each PROOF is read for the
reach of its own `repo:` label when it carries exactly one the repo map holds,
and otherwise for the plan's caller, because a proof run runs in the repo its
card is labeled for. On the review route the same check appends to the
mechanical note only, as input.

**A card for a person is a send-back at this critic too, unless it is a kept
act, the CEO's own sign-in or a step that acts on production** (DRE-9734). The
CEO decided on 2026-11-14 that a plan writes no other card for a person, and
`standards/card-quality.md` states the rule once, under "A plan writes no card
for a person except a kept act, the CEO's own sign-in or a step that acts on
production (DRE-9734)." The reader is `scripts/plan_ceo_steps.py`, which reads
every open child of the epic in the same step as the `ceo-step:` check: a
`needs-human` or operator card, a `PROOF:` card excepted, with none of the
three declared lines, with a `**Kept act:**` id not in
`config/operator-agent.json`'s `ceo_acts` (whatever other declared line the
card carries), or naming a variable — a phrase of the `variable` kind in
`config/operator-step-kinds.json`, whichever declared line the card carries —
is one line in the structural file, and the epic's note carries a
`Person cards:` line on every plan, `Person cards: none` when none is refused.
The check has no exemption for the DRE-3075 observation card. The finding, and
its three reasons:

    person-card: {card} (“{title}”) is a card for a person — {why} — write the step where standards/card-quality.md sends it: a machine-step row, a proof-stage block on the PROOF, or a card with a kept act's, the CEO's sign-in's or a production step's declared line (`**Kept act:** <id>`, `**CEO sign-in:** <where>`, `**Acts on production:** <what and why>`); a business decision is a question to the CEO on the plan, never a card.
    it carries none of the three declared lines
    its `**Kept act:**` line names {act}, which is not one of the ceo_acts in config/operator-agent.json ({acts})
    it names a variable to set or delete ({what}), and a repository variable, like any variable, is never a kept act — that step is a machine-step row

An operator card whose step a machine could do gets this line and
`scripts/plan_machine_steps.py`'s `machine-step:` line, on purpose: the first
says why the card is refused, the second where the step goes.

**The cost of leaving it to judgement was DRE-3164**: fifteen cards, two critics
reading them across six rounds, and neither ever named the seam. What that
bought was a collision at the second critic, a plan drifting out of date over
twenty hours while the rounds ran, and a critic that could not finish reading at
the ceiling of the day.

**At the second critic the seam is still input only.** That critic reads it in
the mechanical note like any other finding and decides for itself; whether it
should be a hard send-back there too is a question on its own card (DRE-3400),
not an omission here.

It protects attention, and **it cannot do more than that, because intent is not
settled yet.** It does not redesign the plan, rank the work, or judge whether
the epic is worth doing — that is the CEO's call, and the plan exists to let
them make it.

Its cheap half is mechanical and runs before the critic thinks — **in a step of
its own, and the findings are posted to the epic before the model reads them**
— all of them input to its judgement except the seam above, which the gate has
already decided for it:

    python3 scripts/linear_ops.py children-json --fresh <EPIC> \
      | python3 scripts/plan_critic.py mechanical --surfaces-dir <design dir> \
          --note-file <note>

Surfaces accounting reuses `scripts/design_parity.py` — a designed surface is
accounted for only by a card's `**Design:**` ref or an explicit
`deferred: <surface> — <reason>` line (`standards/design-parity.md`). It is not
re-derived here.

**The collision check reads the DECLARED footprint** — the `**Files:**` line
`briefs/planner.md` calls "the INPUT to the ordering" — parsed once in
`scripts/plan_footprint.py` and consumed by nothing else. Root-level files are
files; a card that declares no footprint is a finding, never a silent empty
set; and a **delivered child is not in the input at all** (see the state
section below). **The repo check reads the `repo:<slug>` LABEL**, which is what the
contract requires (`standards/card-quality.md`); the body stamp it replaced is
deprecated and the planner brief forbids writing it.

Each of those three was bought on DRE-3019 (F3, 2026-09-03): the first critic
passed that plan with `collisions=0` and could not have found a collision if
there had been one. Nothing read `Files:`, so four of five children wrote it as
`**Files: **` and nothing noticed. The path regex required a `/`, so
`README.md` and `CHANGELOG.md` were invisible. And the body regex flagged all
five correctly-built children as "names no repo" — five false findings a critic
learns to skip, and the finding it skips next is a real one. **The findings are
posted first because the critic's own turn output is hidden** ("full output
hidden for security"), so a list that exists only inside the turn cannot be
checked against the verdict that followed.

**The same list checks each footprint against the deaths already on the board**
(DRE-3079). The split ledger — derived from the console's record at the start
of each plan run (DRE-6055), no longer a committed file (DRE-6056) — records
every card that did not fit one run — what it declared, what its split pieces actually touched, how many
turn-cap deaths it cost, which of DRE-2893's tells applied. A child sharing
**two or more** files with a row that DIED is a finding naming that row; a
child carrying a tell the ledger has watched kill cards is another, quoting the
ledger's own rate and the phrase that fired the tell. One shared file is the
ordinary state of this repo, so it is not a match — a check that fires on every
card is the five false findings above wearing a new name.

A ledger that **could not be read is its own finding**, never an empty list —
and a run whose derive failed has no ledger at all, so it gets that finding:
"checked against nine death rows and matched none" and "never opened the
ledger" are different facts, and only the first clears a plan
(`standards/console-honesty.md` rule 1). The posted note carries the row count
it checked against for that reason.

**Cross-epic scope: this epic only.**

## A child's STATE is part of the plan, and both critics read it

**A card's text and the repository cannot tell you whether the card is
to-build.** Read as text alone, every Done card asks for work that is already
on `main` — because that is what a Done card is. So the children block both
critics are handed (`linear_ops.py children-json`) carries each child's
**state** beside its body, and the mechanical note prints the lane of every
card before it prints a finding.

* **Done, Canceled, Duplicate — a delivered child.** Delivered or dropped,
  never to-build. *"Its deliverable already exists on `main`"* is **not a
  finding** against it, and neither is a collision with a sibling over a file
  it has already merged — the disjoint-files rule is about two OPEN pull
  requests, and a merged one races nobody. The mechanical note names the
  delivered child so the observation cannot be re-raised under another
  heading, and the collision check **drops that card from its input** so the
  note cannot say "not a collision" and then list one two paragraphs below.
* **In Progress, In Review.** A run or a pull request is in flight. Judge the
  card on what it will land, not on whether its files are in the tree yet.
* **Queued, Triage — still to build**, and every finding stands,
  "this is already implemented" included. Same card, same files, different
  answer: the state is the whole of the difference. A start lane other than
  `In Progress` that a card still waits in for its run reads the same way
  (`plan_critic.child_state_block`, DRE-7113).
* **No state at all** is UNKNOWN, never "delivered". The note says *no child
  carried a state* rather than reporting none, because a read that failed
  excuses nothing (`standards/console-honesty.md` rule 1).

The cost of not reading it (DRE-3243, 2026-09-06): the second critic's
round 2 on DRE-3164 sent the plan back with *"DRE-3210's entire deliverable
already exists, fully implemented, on main — the card asks an agent to build
already-shipped work."* DRE-3210 was **Done** — built, reviewed, merged and
closed by that merge the evening before. It was the second of two send-backs,
so the epic hit the bound and parked with `needs-human` on a finding that was
not a gap. A false hold spends one of the two rounds and a re-plan; two of
them park a sound plan.

## A PROOF card's log read is a quoted phrase (DRE-6778)

**Both critics read a PROOF card's log filter pattern**, because a proof card
is an epic's child and reaches the first critic and the second alike. The rule
the card must follow:

A CloudWatch Logs filter pattern for a literal phrase is written as a quoted
phrase, `'"system-alert"'`, never bare. A pattern containing a hyphen, colon or
other non-alphanumeric character is never written bare. An empty log read is
recorded as none only after the same pattern form has found one known-present
line in a wider window — a positive control — and is otherwise recorded as
`Not observed.` A PROOF card that prescribes a bare log filter pattern
containing such a character is sent back when the plan is written.

The finding names the card and the pattern. The cost of passing one: DRE-6597's
card prescribed `--filter-pattern system-alert`, and on 2026-10-10 that read 0
events on the console backend's log where the quoted form read 2 — a proof run
following the card would have recorded "none was raised" on an empty list that
was wrong (`briefs/proof.md` has the measurement). No script reads this yet;
it is the critic's to catch.

## The second critic reviews a frozen one, before the CEO does

**Question: given this is now the specification, what is missing?**

What will an agent get wrong? Does a card reference something that does not
exist yet? Has every database and infrastructure card got the operator step it
manufactures? Is every external claim about a vendor actually true?

An adversarial pass is only worth much against a **fixed target**, and a plan
is one as soon as the first critic passes it. The text is fixed from that
moment, and the CEO's click changes none of it. So the second critic reads the
plan the first critic passed, and it reads it before the CEO does. This is the
last point at which a gap is free to fix: after it the plan goes to the CEO,
and once he approves it the cards enter Queued and agents build them.

**Superseded: DRE-2721's placement.** DRE-2721 put this critic after the CEO's
approval, on this reasoning: *"An adversarial pass is only worth much against a
fixed target, and before the CEO's approval there isn't one."* DRE-5268
superseded that placement on 2026-09-29. The premise did not hold, because the
text is fixed once the first critic passes it. And the tripwire this page sets
had fired. DRE-5129 was approved three times, DRE-5034 twice, and DRE-3778 and
DRE-4198 five times each, and every one of those approvals was sent back. Each
Approve was really a "review it again" button.

**Approve means go** (DRE-5281). The activate route runs no review. On the
CEO's approval it reads the second critic's state on the plan's current attempt
(`plan_critic.py post-state`, the word the promoter reads too): a newest round
that PASSED — and only that — activates the epic and promotes its children
through the dependency gate. Anything else means the plan was approved before
both critics read it, which only the old rule allowed: no post round, a newest
round that produced no result, a send-back, the bound, or a review that died.
That epic is handed to the review it missed. The pipeline asks for the review
route itself, writes no lane on the way, and the review run moves the epic to
Planning; it comes back to Green Light passed, for one Approve. Nothing reads a
plan after its approval, so nothing can send an approved plan back.

**Cross-epic scope: this epic plus every other epic in flight** (Green Light
and the start lanes, `In Progress` among them), **and every other epic under
review in Planning** —
`plan_critic.SIGHT_STATES` (DRE-5276). Two plans read at the same moment must
see each other. The critic's prompt names those epics one by one and states
what it cannot see — Queued, Intake and Done epics, other Linear teams,
unmerged branches. Never "consider other work": a critic that does not know
what it was shown cannot tell you what it missed. The cost of this decision is
a vaguer critic, and it was taken deliberately (D3, 2026-08-25) because this is
the cheapest home for collision detection.

## The same first critic reads a one-off before it is built

**Question: is this one pull request of work an agent can build unattended,
with nothing in it that is a decision?**

A one-off owes no plan and no green light — its exit from Planning is
mechanical — so before this it was read by **nobody**. The shape stamp was the
only judgement on the fast path, and then an engineer was dispatched: the first
adversarial eye a one-off met was the code critic on its pull request, after
the build had been paid for. On 2026-09-03 a card that was purely a business
decision was stamped `one-off`, routed FLEET, and would have been built.

So the critic reads the card and the stamp's own reason, once, between the
stamp and the move. One bounded call per one-off classification. It checks the
thing nothing else on that route checks — **is any of this a decision** — plus
whether the card is really one pull request and whether an agent can tell it is
done from the card alone.

**It fails CLOSED, and that is the one place this route inverts the epic
route.** Of the cards it reads, a pass moves the card to the build queue, and
nothing else does. A crash, an unusable result, an unavailable model and a read
that ran out of turns are a critic that decided nothing, and the first such
read is re-run once (`rerun`, DRE-7491): the card stays in Planning and a fresh
planning run reads it again, as it stands, with nothing asked of the CEO. The
second in a row parks (`park`, DRE-8772) for the operator, the way the second
critic's second no-result does: its note says the review was started twice and
the critic produced no result either time, naming both runs, and that the card
is the operator's and not the CEO's, and the park step runs the bound exit and
then parks in `Triage`. "Re-run the review, or settle it yourself?" is a
re-run, not a decision, and DRE-8752 and DRE-8755 reached the CEO with exactly
that on 2026-11-01. "In a row" is read off the card's own round records, which
carry the run that wrote them: the newest `stage=one-off` record being a
`NO_RESULT` is what spends the re-run, so a card a person sends back from that
park and that decides nothing again parks again. One automatic re-run per
unbroken run of no-results, and the loop ends in a lane only a person leaves.
It spends no send-back round, as no no-result does. The second critic's own
once-more rule, below, is the precedent. DRE-2498 went to the CEO on
2026-10-13 from one empty result, and the read after his answer passed it.
A critic call that came back EMPTY before it read a word — an error with no
model billed and nothing said — is not one of those (DRE-10531). Its internal
word is "refused", but the record carries no statement of its cause, so what
the card and the alert tell a person is only that: the call came back with
nothing, and nothing says why. It is named by six conditions that all have to
be present
(`execution_result.refusal_reading`): `is_error` is true; `total_cost_usd` is
0; `modelUsage` is present and empty; no existing reader names a cause that
waiting does not clear — a Claude usage wall (`dead_run.limit_kind`), a capped
or revoked account (`death_cause.cause`), a sign-in or a rotation
(`vendor_wait.kind`); `api_error_status` is absent or a busy status (the 429
`death_cause` owns, the 529 and 5xx `vendor_wait` owns); and the record carries
no `result` text and no `errors`. Run 49137447078 is the shape, from a burst of
ten such cards on 2026-12-13. A dead sign-in, a bad request and a usage wall
are not refused calls, and keep the no-result handling above, so they still
reach a person. Such a call is recorded `MODEL_REFUSED`, answers
`retry-later`, and is read again after a backoff that grows per refusal in a
row — 120 s, doubled each time, capped at 900 s, plus a jitter of the run id's
remainder by 120 — so it never parks and counts toward neither the re-run nor
the park; the newest round the re-run rule reads is the newest that is not
`MODEL_REFUSED`. After `REFUSED_NOTICE_AFTER` (eight) refusals in a row the
`critic-refusals:` console alert names the card while it keeps waiting in
Planning, and the card's first call that does not come back empty resolves
it. The wait
is held inside the plan job, on its runner, for at most about 17 minutes
(1,019 s), and a run lost during it is restarted by the sweep's plan-restart
pass, which keeps a one-off whose newest round is `MODEL_REFUSED`. The loop has
no count ceiling, deliberately: a ceiling would have to park the card, and
parking is the defect this rule removes. It ends at the card's first call that
does not come back empty, or when the card leaves Planning — every re-read is
fired for Planning, and the planner's duplicate guard skips a run whose card
has left it — and the alert after the eighth in a row is what asks a person to
act. At the 900 s cap the held runner buys no latency over the sweep's own
cadence; it is kept because the sweep restarts only a run that died, once, and
starts none for a card whose run ended green. The
precheck still decides first: a card whose own text sends it to the planner is
revised whatever the critic's call did.
That does not contradict "a
crash is not a rejection" — it is the same rule read in a different place.
On the epic route, a first critic that decided nothing must not stop the plan,
because the second critic reads it next. On the
one-off route **nothing** reads the card next, so "the critic did not decide"
cannot be spent as "the critic said yes". The cheap outcome is a person
answering a question; the expensive one is a build nobody asked for.

**It never reads a card a declaration routes to a person** (DRE-5805). Routing
is strict precedence, and an explicit role label (`agent:ops`, `no-code`)
decides first with no model asked. So the shape step runs the same mechanical
routing read the exit makes, and a one-off it routes to a verdict whose actor
is a person is moved on that answer — the critic, whose honest answer to its
question about such a card is "no", is not asked it. DRE-5349 was sent back and
parked in Triage for exactly that.

**Two ways to say no, and each goes to whoever can act on it** (DRE-5376).
DRE-5375 was sent back with three findings, every one a defect in the card's
own text, and it reached the CEO's queue asking whether he wanted to settle
them himself. He can approve or park a card; he cannot rewrite one. So the
one-off grammar has a second result:

    PLAN-CRITIC: SEND_BACK — <the worst defect in the card>
    PLAN-CRITIC: QUESTION — <the one question only the CEO can answer>
    FINDING: <what was found, one line>
    RECOMMENDATION: <recommended answer> — <one-line why>
    OPTION 1 (Recommended): <label> — <effect> ⟶ <proceed|replan|close>
    OPTION 2: <label> — <effect> ⟶ <proceed|replan|close>

The three header lines ride directly under a `QUESTION`, before anything else
(DRE-3910): what the critic found, what it would answer and why, and two to
four choices, each ending in what choosing it does to the card. A label names
no card number, and the one marked `(Recommended)` — or the first — is the
recommended choice, whose label is the recommendation's answer.
`read_result` still reads the verdict and the reason alone, and
`read_finding`, `read_recommendation` and `read_options` read the rest. The
CEO's escalation is the opening sentence, then the Finding, Question and
Recommendation lines (`scripts/console_escalation.py`) — the Question is the
reason, verbatim — and then the `escalation-choices` block when the options
pass its validator. A line that leaks a path or a command is replaced by a
sentence saying it is in the run log. A `SEND_BACK` carries none of these:
it goes to the planner, not to the CEO.

* **`SEND_BACK`** is a defect an agent can fix from the repository and the card
  alone — a test against files the builder cannot read, a criterion that
  contradicts the code, a missing file list, a shape that is really two pull
  requests. The decision is `revise`: the planner rewrites the card **in
  place**, posts one comment saying what it changed per finding, and the run
  asks for a fresh planning run so the critic reads it again — shown what the
  last read found, so it checks those fixes rather than finding them again. The
  card stays in Planning throughout and the CEO is asked nothing. A planner
  that finds a finding is really a decision asks the question instead; one that
  does not finish parks the card in `Triage` with the findings.
* **`QUESTION`** is a decision only the CEO owns — a price, a policy, what to
  make public, a choice between two defensible options. The decision is
  `escalate`, and the card parks in `Green Light` with the question. The
  finding is classified first (`scripts/send_back_class.py`, read off the
  `FINDING:` line, else the question). A `QUESTION` whose finding names
  something the card must say goes back to the planner's rewrite, like a
  `SEND_BACK`, and nothing is written to `Green Light` (DRE-6359). A
  `QUESTION` whose finding is a decision, or that the classifier cannot place,
  goes to the CEO. The round is recorded as the `SEND_BACK` it was decided as,
  with the finding as its reason, and the note beside it quotes the question.

The rule the critic is given: if the repository and the card could settle it,
it is a `SEND_BACK`. A card holding both is a `QUESTION` first. `QUESTION` is
read only on this stage — an epic critic writing it decided nothing.

**A card written wrong is read before the critic's word** (DRE-6380). A card
that states no acceptance criteria, and that its labels and title do not
route, goes to the planner's rewrite before the critic's word is read: the
decision step runs the exit's own routing read first, and a card that read
would refuse for naming no exit condition is decided as a `SEND_BACK` of that
finding whatever the critic wrote, recorded as one, with the finding first in
the list the planner is handed. DRE-4109 passed the critic and was parked on
the CEO by the exit's refusal three seconds later, with no judgement to ask.

**A card that takes a mechanism away names its replacement** (DRE-9725). When
a card's title carries one of the phrases `scripts/plan_replacement.py` lists,
read after its `<repo>: ` prefix, it carries one line in one of two forms:

```
**Replaced by:** DRE-123, DRE-456
**Replaced by:** nothing — <why nothing needs to>
```

On a one-off, `plan_critic.one_off_precheck` reads it after the criteria rule
and before the critic's word, and a missing line, a second line, a line in
neither form, or a named card that is neither Done nor a `blockedBy` relation
of this card — or is Canceled, Duplicate or unread — is decided as a
`SEND_BACK` of that finding, with a note opening in its own words. The line
is read in every shape `scripts/blocker_prose.py` reads a `**Blocked by:**`
line in, its ids off the line's text and never a link's slug; and when the
card's relations were not read to the end, a named open card is unknown
rather than refused, and the note says so. The
`--read-card` mode makes one read of its own for the named cards' states and
the card's relations; the offline `--card-file` mode checks the form only. On
an epic the same check runs at both first-critic steps and appends one
`replacement:` line per refused child to the structural file. Both first
critics' charters carry one sentence asking whether a `nothing — <reason>` is
true, and whether a removal the title words differently still owes the line.
DRE-9417 removed the Operator Agent's hourly schedule with nothing in place,
and the Hand-work lane went unworked for a week. The whole rule is in
`standards/card-quality.md`.

**The reason lands on the card either way** — pass, send-back or question — so
the planner scorer can grade critic against classifier against outcome.

**Its ceiling is sized from the CARD, and a read that runs out of turns says
so** (DRE-4381). This read ran at a hardcoded twenty turns from the day it was
added. On 2026-09-20 it hit that wall twice on DRE-4378 — 21 turns and $0.69
the second time — wrote no verdict either time, and the card parked in Green
Light under the sentence *"the reader did not answer at all, so nothing has
checked this card"*. The reader was working and was cut off, and the CEO's
answer sent the card straight back into the same wall, because a turn ceiling
is deterministic. So:

* the ceiling is `plan_critic.one_off_turns`: `30 + 6 × the paths on the card's
  **Files:** line`, floor 36, cap 90 — a five-file card gets 60. Cards written
  to the standard DRE-4359 asks for give this critic MORE to read, not less;
* a read cut off at its ceiling is told as what it was — it ran out of turns,
  how many it had, and that this is not a judgement on the card — while a
  reader that was NEVER REACHED keeps the no-answer words, unchanged. The two
  are different facts with different next actions, and `hit_the_turn_cap` is
  the one predicate that tells them apart, here as on the epic route;
* the death leaves a tombstone on the card, the same one line in the same
  grammar the second critic's review writes on an epic, under `stage=one-off` —
  and the next read of that card takes the next ceiling up, `ceil(ceiling ×
  1.5)` capped at 135, **once**. The re-read is the automatic re-run above
  (DRE-7491) — or a person sending the card back round through Planning — and
  neither may be spent on a repeat of the same death. A second death does not
  raise it again: two reads that could not finish is a card for a person, not
  a third ceiling.

**The one-off route is bounded too.** One call per classification, and
nothing limited the classifications: DRE-3879 made the round trip through the
CEO five times — five real, different findings, two signed answers, rounds 4
and 5 six minutes apart — and DRE-3880 three times. So the same `MAX_ROUNDS`
the epic route spends is spent here over the CARD's whole history, counted from
the markers earlier runs posted — from the newest `🔁 bound-rewrite:` receipt
when the bound exit granted the card one more rewrite (DRE-6454), so that
rewrite gets a fresh budget of its own while the findings it must answer are
still every one ever raised. Since DRE-5376 each send-back is answered by
the planner's revision rather than by the CEO, so reaching the bound means the
revision loop did not converge — and **the card parks in `Triage`**, the
operator's defect queue, with every finding raised so far named in one place so
one rewrite can answer all of them. Never in `Green Light`: a loop that does not
converge is a defect, not a decision, the same rule the lane contract states
for a plan at either critic's bound. A `QUESTION` read as a revision spends a
round like a `SEND_BACK`, and one left with the CEO spends nothing — it is a
decision, not a failed revision. A crash is still re-run once and then
escalates, and spends nothing — a round the critic never decided is not a
failed round — and a PASS
still moves the card whatever the count is, because a rewritten card that now
passes has nothing left to answer.

## A critic names everything it sees, in the round it sees it

**One round, every finding.** Whatever a critic has found by the time it writes
its result goes into that result — ranked, with the card each one lives on.
A second round exists to check the fixes, not to find what you already saw.

The result file's first line is unchanged and still carries the WORST gap in
one sentence, because that line is what the marker records and what the CEO
reads first. Under it goes a numbered list of every further finding, one line
each:

    PLAN-CRITIC: SEND_BACK — <one line naming the worst gap>
    1. DRE-1234: <what is wrong>
    2. DRE-1235, DRE-1236: <what is wrong>

The revision answers the whole list — its summary says of each finding that it
is fixed, or explicitly that it is left and why — and the round that follows
checks those fixes.

**The record does not change shape.** The marker is still one line, still alone
in its comment, and still carries the first line and nothing else, so
`parse_markers`, `trusted_bodies` and the bound below are untouched. The list
rides in the human note beside it — the 🛑 comment — which is prose and records
nothing.

**What it cost to learn.** On 2026-09-06 the second critic sent
DRE-3164's plan back four times in a row, each round with ONE finding, each one
real, each one different, and each already true of the plan round 1 read. Four
rounds, four re-plans, three parks with `needs-human`, four CEO approvals and
roughly forty minutes of the CEO's attention — for findings that could all have
been made, and fixed, in one pass. The critic READ the whole plan every round;
it only REPORTED one of it, because the grammar asked for one line and the
re-plan was told to fix exactly that line. Reporting, not reading, was the
defect.

The bound is unchanged and does not need to change: with every finding named,
two rounds is enough — provided the second round is counted against the plan
it actually read. What it COUNTS is the next section's business (DRE-4115).

## Both plan loops are bounded

**Two failed rounds at either critic and the loop ends**, with the critic's
stated reason attached. At either critic a send-back gets one **re-plan** with
the critic's findings — the planner revises the children in place — and that
critic reads the revised plan again. None of it leaves Planning. Nothing
circles a third time on a finding that still stands — at the second critic a
revision that answered everything buys its own round instead, and that is
capped too (DRE-4115, below). An unbounded loop is how 17 cards sat in a lane
for 27 days.

**At either bound the plan parks in Triage** with `needs-human` and the
findings still open, named. The operator works it there, and the CEO sees it
only if the operator turns it into a business question. A plan a critic held
twice is not a decision for the CEO, and it is not a specification agents
should build either. The sweep's own gate (`plan_critic.post_release`) reads
the bound the same way, so no cron sweep promotes the children of a parked
epic.

**Superseded: DRE-3088's "reaches the CEO regardless".** DRE-3088 gave the two
bounds two outcomes. At the second critic the plan parked in Green Light. At
the first it went on: *"Before approval, the plan reaches the CEO regardless.
Proceeding here costs a person a read, and the CEO can still send it back."*
DRE-5268 superseded both on 2026-09-29, with the CEO's rule: a plan the first
critic held twice has not been through all the critics, so it does not reach
him. Both bounds park in Triage.

**A changed card set asks nothing of the CEO, because he has not seen the
plan.** DRE-3291 split the second critic's send-back three ways on whether the
re-plan changed the card SET, since the card set was the one part of a revised
plan the CEO had not yet approved. That branch is gone. Below the bound every
send-back re-plans, asks for the review again (`repository_dispatch`,
`reason: re-review`) and says so on the epic: the finding, what the re-plan
changed in plain English, and that the review is re-running as round N+1. No
lane moves, and nothing is asked of the CEO.

**That round is shown what the round before it found, and says which of those
the revision left open** (DRE-4115). Its charter carries the previous round's
findings, numbered, and the critic writes one line in its result file —
`still-open: none`, or `still-open: 1, 3` — beside the verdict. A finding the
revision answered is not a finding this round; a gap that is NEW is, and the
critic names it as one. The record carries the reading (`open=<n>` on the round
marker), so the sweep's gate reads the round the way the decision did. The
charter also says when the previous round ran: the plan is older than the
estate it is being read against, and a change that landed after the plan was
written is a note for the planner, not a strike against it — four of
DRE-4025's five round-2 findings were estate changes that happened during a
33-hour stall.

**At the second critic, "two failed rounds" means two rounds whose findings
still stand** (DRE-4115). Every send-back is followed by a re-plan, so the
round after it reads a different plan; counted as bare send-backs, the budget
was spent by rounds the revision had already answered. Read off the critic's
`still-open:` line, the bound is one of two things:

* a second send-back with a finding of the round before **still open** — sent
  back twice and still not fixed. The park note names those findings, not a
  count.
* a plan that keeps producing **new** findings after `MAX_ROUNDS` revisions
  that each answered everything the critic named — a plan that is not
  converging. It parks with the newest findings; a person reads it rather than
  the pipeline paying for a fourth review.

A second send-back whose revision answered every earlier finding is neither:
the revised plan gets its own round, is revised again for what was found now,
and the review re-runs itself. A round record with no reading — every marker
written before this existed — is read as the count it always was; unknown is
not "answered". Before this, DRE-3778 was approved five times in one day and
parked five times on "round 6 of 2".

**A person re-enters a parked plan through Planning.** Clear `needs-human` and
move the epic to Planning. That opens a fresh planning attempt (below), and the
planner and both critics read the plan again on its own rounds. The park note
says so through `plan_critic.REAPPROVE_HOW`.

**The relay has two triggers on this rail** (DRE-3292). One is the move
**INTO In Progress** — the CEO's approval, which reaches only an epic waiting in
Green Light: an epic already sitting In Progress cannot make that move
(DRE-3241). The other is a comment
whose **whole body** is `▶️ re-run the review` (DRE-3287). It fires only on an
epic already In Progress, the rule DRE-3287 built it to, and the record
confirms it: on DRE-5129 the act was ignored while the epic sat in Green Light.
The console's Approve posts it for an epic already In Progress. Until the relay
learned the act the only way to ask was to move the epic out to Green Light and
approve it back in — a two-lane dance asked of a person for a review nothing
else would start.

The string lives once, in `review_rerun.RERUN_REVIEW_ACT`, and the relay and
the console mirror it byte for byte. Because every notice embeds it in prose, no
notice can BE the act: the relay matches the whole comment body, so a notice
quoting it alone would re-run the review each time the pipeline posted it
(DRE-3286) — and the act quoted on this page is inert for the same reason.

**The two critics count their rounds separately** — a send-back at the first
critic does not spend the second critic's budget. A round the critic
**passed** is not a failure, and a round it **crashed** on was never a
decision: a critic that produced no result has not rejected anything
(`standards/console-honesty.md` rule 1). It has not passed anything either.

**What a critic that produced no result does.** The second critic's
`NO_RESULT` is not a pass. The run asks for that review once more on its own,
and a second `NO_RESULT` on the attempt parks in Triage with `needs-human`, the
same way the bound does. The first critic's `NO_RESULT` proceeds to the second
critic, the reader that follows. That is the one stated exception, and it
exists because the first critic runs inside the plan run: its only re-ask would
be a re-plan.

**A review that DIES leaves a tombstone, and holds until it is re-run.** Two
things end without a verdict and they are not the same fact. A critic that ran
to its decision and wrote nothing usable is `NO_RESULT`: the run records it as
a round and says so on the epic with a ⚠️ note, and what happens next is the
paragraph above. **A VERDICT THAT
EXISTS IS NOT A DEATH** (DRE-3501): whether the review died is read off the
result file, never off the action's step outcome, so a review cut off after
writing `PLAN-CRITIC: PASS` or `SEND_BACK — …` is a decided round however the
step ended. And **a run that FINISHED over its ceiling with no verdict is a
turn-cap death** — the tombstone's own `turns >= ceiling` says so whatever
subtype the action reported, and no tombstone ever prints `(success)`, because
a run that succeeded did not die of succeeding. On 2026-09-07 run 34144302622
reported `"subtype": "success"` at turn 51 of a 48-turn ceiling with a pass
already in the file: the rail read the step, posted *died (success) after 51
turns of its 48-turn ceiling*, and read `success` as "not a turn cap", so the
retry below never fired either. A review that never
reached its decision — the action died at its turn ceiling, or crashed — used
to leave *nothing*: the job went red, and the sweep read the newest marker it
could find, which on 2026-09-05 was a send-back the re-plan had already
answered. So the run now writes a tombstone, in the same shape as a round —
one line, alone in its comment, the pipeline's own:

    🪦 plan-critic-died: stage=post run=34008698027 attempt=2 step=posta subtype=error_max_turns turns=41 ceiling=40

It is not a round: it carries no result, spends nothing of the bound, and the
rate ignores it. The sweep reads it as *the review died — it was not a
rejection* and holds the children under its own tag. Its ceiling is sized from
the plan (`plan_critic.post_review_turns`: `40 + 4 × children`, floor 60,
cap 140 — so fifteen cards get 100), because the reading is linear in the cards
and a fixed 40 had no headroom at fifteen.

**And every review says what it SPENT** (DRE-3498). That ceiling has been
re-tuned three times, and each time the number came from one archaeology dig
through Actions logs: DRE-3164's 40-turn wall, the web-tool grant, and run
34144302622 — the second critic's review of DRE-3257, seven cards, which needed
51 turns at a ceiling of 48 and was cut off. So the run that reviews now posts
one line on the epic, alone in its own comment, whether the review passed, sent
the plan back or died:

    🧮 review-turns: spent=51 ceiling=48 children=7 model=claude-sonnet-5

It is a fact about a CALL: not a round, not a death, not a verdict. It spends
nothing of the bound, `parse_markers` and `parse_deaths` cannot see it, and it
carries no act trailer (`config/pipeline-acts.json` records why). An unreadable
execution file reads `spent=?` — unknown is unknown — and the receipt is
best-effort by construction, because a receipt that cannot be written must
never change the review's outcome. The next re-tune is read off this line.

**And the review re-runs ITSELF, once, at a higher ceiling** (DRE-3289). The
way forward used to be a move only a person could make, for a plan nobody had
found anything wrong with, so a death left the epic In Progress with nothing
scheduled until someone noticed. The run that writes the tombstone now asks
`review_rerun.after_death` what to do about it, and there are exactly three
answers:

* **retry** — the first turn-cap death since the last round. The run asks for
  its own re-run (`repository_dispatch`, `trigger_state: planning`,
  `reason: review-retry`) and the next run reads the tombstone off the thread
  and sizes itself at `ceil(ceiling × 1.5)`, capped at 180 —
  100 → 150, 150 → 180. **The epic's lane is never written**: it stays in
  Planning, and nothing about a death is the CEO's to decide.
* **park** — the second death. `needs-human`, Triage, and a note naming
  BOTH dead runs. Two turn-cap deaths on one card is the operator's signal to
  split, not a queue position (`standards/card-quality.md`), and what an
  operator needs to see is why the review cannot finish at either ceiling.
  This rule covers plan-review deaths only — a build run's turn-cap death is
  read by its progress instead (`standards/card-quality.md`, "A turn-cap
  death is read before it is retried", DRE-4366).
* **leave** — a death that is not the turn cap. That death belongs to the
  medic, which retries a non-turn death once already and refuses a turn-cap one
  outright (`medic_retry.RULE_TURN_EXHAUSTION`). This rail retries only the
  turn cap — `error_max_turns`, or a row whose turns reached its ceiling
  (`plan_critic.hit_the_turn_cap`, one predicate both readings share) — so the
  two never both act on one death.

The job still goes red on a death, because the tombstone step itself ends by
exiting non-zero — after the record, the note and the dispatch, so nothing the
medic and the sweep read is lost to it. The review step is
`continue-on-error`: its outcome is not what says whether the review died, and
on a FAILED review the decision step is reachable ONLY through a verdict
`read_result` actually parsed. That is what keeps the DRE-3241 trap closed — an
empty result file is `NO_RESULT`, `NO_RESULT` goes to the tombstone, and no
plan ever reaches Green Light on a review that did not happen. The tombstone still
lands before the dispatch: a crash between them leaves an honest record and the
sweep's refusal still names what happens next.

**The budget belongs to one planning attempt, not to the epic.** An epic sent
back to Triage is re-planned from scratch, and the new plan gets its own
rounds — the earlier ones argued about a plan that no longer exists. The plan
route posts a boundary line when an attempt starts:

    plan-cycle: start epic=DRE-2721

and each critic counts its failed rounds from the last of those — the last one
the PIPELINE wrote, naming THIS epic. Without it a re-planned epic inherits a
budget it already spent, so its first send-back reads as the bound and the plan
parks with no revision round at all — indistinguishable, from the outside, from
a plan that failed twice.

**A person re-entering a parked plan opens an attempt too** (DRE-4115,
DRE-5268). The park asked a person to settle the plan; clearing `needs-human`
and moving the epic to Planning is that person saying it is settled. The plan
route opens the attempt as it does for any card entering Planning, and the
planner and both critics judge the settled plan on its own rounds. A person's
`▶️ re-run the review` on an epic already In Progress (the relay dispatches
`reason: re-run`) opens one the same way, on the ACTIVATE route, which then
hands the epic to the review route because nothing has passed the fresh
attempt yet. Only a
person's ask at the bound does this: the pipeline's own `re-review` and
`review-retry` never open one — a boundary there would refund the budget on
every round so nothing ever parked, and would cut the tombstone the retry
ceiling is sized from out of the attempt — and a person re-running a review
the bound has not reached is asking for round 2, which is judged on whether
the revision answered round 1. Every reset costs a human act at a park, which
is what keeps the loop finite.

**A round record is a comment the pipeline wrote that says nothing else.** Two
conditions, and both are needed.

The line above is a real one, and anyone with comment access on an epic can
post it. Left unchecked, two comments carrying a `SEND_BACK` marker made a
critic's real, current rejection read as "the budget is already spent" and
promoted the children to build; one carrying the boundary refunded a budget
that had been spent, so the plan could circle indefinitely. So the thread is
read with authorship (`linear_ops.py dump-comments <EPIC> --with-authors`) and
a record from any other author is ignored.

Authorship is only half of it, because the pipeline's shared Linear key writes
far more to an epic than round decisions — the **planner's own plan write-up**
lands in the same thread through the same call, freeform prose derived from the
epic's untrusted description and expected to explain this gate to the CEO. One
sentence of it quoting the example above used to be a round nobody ran. So a
record has to be **one line, alone in its comment**: every round posts its note
and its record as two separate comments, and a marker or boundary embedded in
prose records nothing.

Both failures are quiet — nothing a person sees looks wrong. Quoting this page,
anywhere, is inert.

A send-back at either critic returns the plan to the planner for a revision
while the epic stays in Planning, and so **stops the children promoting** —
which is the only moment stopping them is still free.

And the marker is what stops them, on both paths (DRE-3059). The reconcile
sweep is the ONE promoter of an epic's children, and it releases a child only
when the epic carries a `stage=post` round for the current planning attempt
that let the plan through — a PASS. A send-back holds,
the bound parks, and a tombstone holds until the review is re-run. Until then
the child stays in `Queued` and the sweep says so, naming the epic. Nothing else
promotes: the activate route runs that same promoter when the CEO approves,
rather than promoting on its own.

## A review nobody started

An epic the first critic passed is handed to the second critic by a dispatch.
If no review follows — the dispatch failed, or the run it asked for never
started — the epic sits in Planning with the first critic's PASS on it and
nobody reading it. **The re-review watcher owns that epic** (DRE-5278). It asks
for the review once on its own, after its grace, and parks the second silence
in Triage with `needs-human`. The Planning stall watchdog leaves that epic to
it, so each shape has one owner.

What the watchdog does escalate parks in Triage too (DRE-5286). A card no
planner and no critic has read is not a decision, so it goes to the operator's
queue and not the CEO's.

## The send-back rate is the measurement

**How often the second critic sends a plan back is the honest measure of how
good the first one is.** If it routinely finds significant gaps, the fix is
upstream — a better first critic — not another round.

Every round writes one marker to the epic — as its own comment, carrying
nothing else — and the rate is read back out of them:

    plan-critic: stage=post round=1 result=SEND_BACK collisions=1 — <reason>

    python3 scripts/linear_ops.py dump-comments <EPIC> --with-authors \
      | python3 scripts/plan_critic.py rate --stage post

That reads the epic's WHOLE history on purpose: the rate is a measurement
across attempts, while the bound above is scoped to the current one. Two
questions, and the scope is what separates them.

The marker is the record — durable, timestamped, alone in its comment, and on
the epic it belongs to, the same convention as the design-parity ledger and the
`model-attempt:` heartbeat. Nothing here is ever spelled like a QA verdict: `VERDICT:`,
`QA Critic` and `QA Verifier` are approval credentials the merge gate reads, and
no plan critic may mint one (`standards/untrusted-content.md`).

## The collision tripwire

Collisions **caught by the second critic** and collisions **found later** are
counted separately, so the tripwire is measurable rather than remembered:

    python3 scripts/linear_ops.py dump-comments <EPIC> --with-authors \
      | python3 scripts/plan_critic.py collisions
    {"caught_at_review": 1, "found_later": 0}

The first number comes from the critic's own `collisions: <n>` line. The second
is written by whoever finds a collision after the cards reached Queued — the
engineer who hits it, the fixer who resolves the conflict, the operator who
spots it:

    python3 scripts/plan_critic.py late-collision --epic <EPIC> \
      --with <OTHER-EPIC> --detail "both rewrite scripts/reconcile.py" \
      | xargs -0 python3 scripts/linear_ops.py comment <EPIC>

**A collision reaching Queued is the signal that this check has to split back
out into its own pass** — rather than the critic being asked to do more.
