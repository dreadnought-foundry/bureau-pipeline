# Card-quality standard — the Linear card contract

The human-readable contract for how a Linear card must be structured to flow
through the pipeline. **The live enforcer is `scripts/validate_card.py`** (the
card-validation gate at the start of a build) and its tests — that code is the real single source of truth;
this is the standard it implements. Create cards with the Linear MCP
(`save_issue`) or `scripts/linear_ops.py`. **Search before you create** to avoid
duplicates.

## Required — a card is valid with BOTH
1. A **`repo:<slug>` label** — the canonical source of truth for the card's
   repo. **The valid slugs are exactly the keys of `config/repo-map.json` in
   bureau-pipeline.** Read that file; do not trust a list copied into a
   document, this one included. It is the same snapshot the relay routes on and
   `validate_card.py` derives `VALID_SLUGS` from, so a slug that is in the file
   routes and a slug that is not is bounced with the full valid set named on the
   card. A restated list is how a document ends up naming five slugs while the
   live map carries more, and everyone who reads it to write a card gets it
   wrong. *(Legacy fallback: a `**Repo:** <slug>` frontmatter line in the
   description is still ACCEPTED for pre-existing cards so they keep routing,
   but it's deprecated — set the label, don't write the stamp. Fenced code is
   ignored.)*

   **The slug names the repo the card's FILES live in** — never the repo the
   work is *about*, and never the repo the card's epic happens to sit in. Every
   repo in the map is a dispatch target, `bureau-pipeline` included, so work in
   the pipeline repo is an ordinary fleet card labelled `repo:bureau-pipeline`
   and built by an agent through a PR like any other (the self-hosting
   convention in `standards/engineering.md`). And **when the title names a repo
   as a `<slug>: …` prefix, the label must name the same one**: the two are one
   fact written twice, only the label routes, and both planner card-validation
   seams refuse the disagreement with the values quoted (DRE-3278 — DRE-3275
   was titled for the repo holding its files and labelled for its epic's).
2. An **`agent:*` label** (`agent:engineer`, `agent:frontend`, `agent:devops`,
   `agent:planner`, …).

The card-validation gate at the start of a build is **fix-first**: it
auto-repairs a missing piece when it can infer it (from an `initiative:<x>`
label — the one route, since DRE-2874 deleted the Linear project-name-prefix
fallback) and **bounces** a repo it can't infer deterministically, which goes
to Planning. It never builds an **epic** — a card with children, an
`[EPIC]` title or an `epic`/`roll-up` stamp, read off the card and never off
its labels (DRE-5319). An epic in `In Progress` is one the CEO approved, so the
gate repairs no label on it and leaves it to the plan run that move dispatches
(DRE-7110). Before the flip (DRE-7120, 2026-10-18) a build started in `Todo`,
and an epic found in that lane was carried out under the
`🚫 epic-not-todo` refusal — back to `In Progress` when it came from there, to
`Planning` otherwise (DRE-5316, DRE-5347). The state was deleted from the board
on 2026-10-19 and its entry from the contract (DRE-7660), so no card can be in
it and that refusal never fires now. Get it right and the gate is a no-op.

## Optional — only when applicable
- **`**Design:** <png path>`** — UI cards ONLY (e.g.
  `console/design/images/screens/desktop/board.png`). **Forbidden** on non-UI
  cards; its absence is normal. (See `standards/design.md`.)
- **`**Spec:** docs/specs/<slug>.md`** — only when the work needs a
  cross-component contract; read it before coding. A spec is one Markdown
  file in the product repo. A line naming a directory instead — the older
  `openspec/changes/<id>/` shape — is still read, for cards filed before
  2026-11-02.
- **A dependency is a Linear `blockedBy` relation.** That relation is the
  dependency — the only thing the promotion gate, the epic gate, the console
  and the auto-close path read. Linear models dependencies natively and renders
  them in the UI; leverage what the source system already tracks rather than
  reinventing it with our own tag. **Never name the parent epic** as a blocker
  (epics stay In Progress → deadlock).
- **`**Blocked by:** DRE-N, DRE-M`** — an optional body line that DOCUMENTS the
  relation for human readers. It is not the dependency and cannot create one.
  `linear_ops.py` materialises the line into real `blockedBy` relations at
  creation (`subissue` / `oneoff`), so writing it is the easiest way to GET the
  relation — and if the relation is not there afterwards, the sentence is
  wrong. To be read as a declaration at all it must **open its own line**
  (`Blocked by:` / `Serialize after:` / `Depends on:`, optionally inside a list
  item — bulleted or numbered — or bold markup); a sentence that merely
  mentions "blocked by" or "depends on" is ordinary prose (DRE-2670: epic
  DRE-2492 froze five of its own children for five days on the sentence
  *"neither depends on the other"*).
- **A prose line claiming a dependency the board does not hold sends the card to
  `Triage`** (DRE-2676). The sweep refuses to promote it, says so once on the
  card naming both fixes — set the relation, or reword the line so it does not
  open with a declaring phrase — and moves it to the broken-card lane; the card
  returns to `Queued`, where the gate re-evaluates it, never to `In Progress`. The
  refusal is named `prose-blocker-no-relation` in the sweep log and on the card.
  On an EPIC the same defect refuses and comments but moves nothing, and the
  sweep run goes red once it has stood two hours. Nothing rewrites a
  description: the sentence is the author's to fix. Measured on 2026-08-31,
  every one of the board's 44 prose declarations was corroborated by a relation
  and none was prose-only — `python3 scripts/check_prose_blockers.py`
  recomputes that, and the number is never remembered.
- **Labels:** `initiative:<x>` (the cross-project filter); `no-code` for
  operator/non-build cards — and a card filed `needs-human` carries `no-code`
  with it (`needs-human` requires `no-code`; the create seam refuses the lone
  label, DRE-3512), because a card a person finishes by hand may not also
  describe a diff. `no-code` does not mean "documents only": a documents card
  that ships as a pull request does not need the label. Without it the card
  closes when its pull request merges, and the merge-close guard and the lane
  guard read only `no-code` cards (DRE-11324).
- **`break-glass`** — the ONE sanctioned way past the card-validation gate at 2am
  (DRE-2737). **Operator-only**: applied by hand, in Linear, by a person; the
  pipeline's own label writes refuse it, so **no agent may apply it**. The
  bypass is recorded on the card and counted rather than undone, and the card
  owes the classification it skipped — once its work merges it returns to
  `Planning` for that review instead of going Done. Removing the marker
  afterwards changes neither the record nor the debt.
- **`check-before-merge`** — keeps the card's pull request a draft until someone
  has checked it (DRE-11687): tried it by hand, or, for sign-in, a database change
  or anything about one company seeing another's data, read it from outside. Only
  a person puts it on or takes it off, in Linear; the pipeline's label writes
  refuse both, so no agent may, and a planner who thinks a card needs it says so in
  the plan. An agent signed in as a person doesn't either, and it never marks such a
  pull request ready for review. A card on another pull request's `Batch closes:` line
  holds that one the same way. Whichever route opens the pull request, it is made a draft, and the
  merge gate merges nothing on the card until a person marks the pull request
  ready for review, which releases it to review and merge. A pipeline account
  marking it ready does not count, nor does a mark from before the label was seen. Taking the label off ends the hold too.
  While Linear can't be read, a live project merges only what a person has checked since the
  label was seen; a prelaunch one goes on unless the
  label was seen before or the change deletes something, and the sweep looks at the card afterward.
  A pull request whose review couldn't put its result on the card waits in every project.

## Lifecycle — build by default; escalate by exception (DRE-1655)
A card flows `Queued → In Progress → In Review → Done`, **unattended** — one
review lane since DRE-2726, because the two that preceded it both meant "a pull
request is open and being checked". The lane contract is data
(`config/lane-contract.json`) and `docs/lane-contract.md` is rendered from it.
The engineer agent is **autonomous by default**: it researches the card and, if
confident, builds and ships it through the normal PR → critic → merge gates — no
human in the loop (overnight automation is the point). The adversarial critic
and the test suite are the correctness backstop, so the CEO is not gating every
diff.

The agent **stops and asks only by exception** — on genuine uncertainty it
cannot safely resolve: **ambiguous intent**, a **risky/destructive change**, or
a real **business A-vs-B decision** the CEO should own. When it stops, it posts a
**plain-English question** (business terms, no code or diffs) as a comment and
parks the card in the **`Green Light`** lane — the CEO's "needs you" queue,
the same lane epics wait in for plan approval. Since epic DRE-3893 that
question carries the three declared lines — Finding, Question and
Recommendation, rendered by `scripts/console_escalation.py` — with
`none given — …` on the Recommendation line where the agent stated none. The
CEO answers and moves the card back to `In Progress` to proceed (a fresh run
picks up the guidance) or to `Queued` to drop it.

**NOT `Triage`, and the distinction is the point.** Triage is the *broken-card*
lane: an unroutable `repo:` label, an archived repo, a card the readiness guard
has returned three times, a plan still sent back at either critic's bound once
that bound was first tried without a person (a business choice among the
findings goes to the CEO as one question when it is in words he reads, and
otherwise the planner gets one more rewrite, once) — mechanically wrong, usually
an agent or operator fix.
An escalated card is **not broken**. It is correct, and waiting on a judgement
only the CEO can make. Triage became a dead end once by mixing the two — 17
cards, all machine-created, none ever moved — and a real decision sitting in a
lane people scan as a defect list is that same failure wearing a new label
(DRE-2776). DRE-2722's title reads "move the escalations to Triage"; the
criteria it was accepted against say `Green Light` holds what the lane it
renamed held, and that lane held escalations. A title is not what a card was
accepted against.

Escalating is a **high bar** — over-escalating recreates the overnight-stall
the model exists to avoid; routine, reversible choices are just built and noted
in the PR.

`Green Light` (decision needed, build can proceed once answered) is distinct
from `Queued` (a build agent's blocker: a mechanical class the sweep acts on
within one pass; a question is asked in Green Light), and from `Triage` (the
card itself is malformed and cannot proceed as written, whoever answers).

There is **no propose-first hard stop**: cards are not gated awaiting
approval before any work — autonomy is the default, the human is the exception.

## Hand-planning is an escalation and nothing else (DRE-2848)

Sometimes the reasoning IS the deliverable: the thinking cannot be done by an
agent and needs a person. When that happens **the planner escalates with a
stated reason and the card parks in `Green Light`** — the CEO's decision queue,
the same lane a plan waits in. The reason is written in business terms, never a
diff; a reason written as code is not put in front of the CEO at all
(`scripts/planning_escalation.py`). A planner escalation that fails the screen
— it names no decision, offers other than two or three options, or says it is
not a decision — is housekeeping, and parks in `Triage` for the operator, not in
`Green Light` (DRE-7961, `docs/escalation-choices.md`). A planner no-plan
whose only reason is open formal blockers it names waits in `Queued` under
`epic-waits`, not in `Triage` (DRE-10018).

**No label, flag or lane skips `Planning`.** Hand-planning
is an escalation OUT of Planning, not a way around it, and that distinction is
the whole rule: an escape hatch with a name and a record is a route; an escape
hatch without one is a hole nobody is accountable for. The absence is checked
rather than asserted — `python3 scripts/planning_escalation.py check` reads the
lane contract, the shape and verdict vocabularies, the pipeline's own label
constants and the planner workflow, and names anything that would let a card
past. It is the same `Green Light`/`Triage` split as above: an escalated card is
not broken, so it never goes to Triage.

**And no WRITER puts a card past it either** (DRE-2859). The check above reads
the pipeline's declarations; `python3 scripts/ready_lane_writers.py check` reads
the writers. It discovers every place a card can be put in a lane — the write
layer's own seam, every call of it in the scripts, every invocation of it in the
workflows, and Linear's team-level default, which no code path touches — and
names any that reaches a lane the pipeline treats as ready work without the lane
contract permitting it there. Discovered, never listed: the writer nobody
remembered is exactly the one still open, and a check that enumerated today's
would only prove today's are still fixed. What it CANNOT see is in its own
docstring — above all a hand write in the Linear UI, which nothing in the
pipeline can prevent.

**And every row in `Green Light` is one somebody declared** (DRE-5282). `python3
scripts/green_light_rows.py check` takes the same discovered writes and keeps the
ones into `Green Light`, the CEO's queue, then reconciles them both ways against
the `arrivals` the lane contract declares on that lane's entrance. The kinds are
the contract's vocabulary, read off it and never counted here: today a plan both
critics passed (`passed-plan`), the planner's business question (`question`), a
build's escalation to a person (`agent-escalation`), and an approved epic queued
under the cap (`queued-epic`). A write no record declares fails by location, a
record with no write fails by name, and a kind outside the vocabulary fails by
word. Each site's own gate is read rather than trusted: a passed plan's step must
be gated on both critics' pass, and a queued epic's step must add `epic-queued`
before it moves the card. A write made through a function is attributed to its
CALLER: the callers of each lane-writing function are discovered and must be the
ones its record declares, which is how the sweep's old stall exit, borrowing the
planner's question, would now be named. A destination the discovery cannot read
is a problem here, never a pass, because it could be `Green Light`.

`break-glass` is unchanged by this and is not an exception to it. It is a
bypass of the **card-validation gate** at the start of a build, applied by hand by the operator, recorded and
counted — and the card comes back to `Planning` for the classification it
skipped once its work merges. It defers Planning; it does not skip it.

## Routing verdicts (DRE-2724)

Every card leaving the planning segment carries **exactly one** verdict, as a
machine-readable comment (`🧭 routing-verdict: …`). It is a **routing decision,
not a quality score** — it answers *who builds this, and how*, and each answer
sends the card somewhere different. Framed as a score a critic drifts toward
marking things good so it looks useful; framed as routing there is no good or
bad, only a wrong destination, which shows up immediately.

**A card sent back to Planning leaves with a fresh verdict (DRE-4884).**
Sending a card back says its routing is in question. When it leaves Planning
again, the exit retires every verdict written before the card re-entered and
stamps the one it reads now. The retirement is a `🪦 verdict-retired` comment
naming the verdict, when it was written and when the card came back. The old
comment stays as the record, and nothing routes on it. An `operator-step` the
old verdict put on comes off unless the new verdict puts it on too. No verdict
applies `hand-built` (DRE-6227), so a `hand-built` on the card is a person's
own, and stays. Two live verdicts on one card are still refused.

**A card with no repo leaves with no verdict (DRE-8145).** The planning exit
refuses a card none of whose `repo:` labels is a key of `config/repo-map.json`
to `Triage`, and stamps no verdict on it: the refusal names the fix, and a
`no-route` hold lifts when the label is added.

| Verdict | Means | Where it goes / who picks it up |
| -- | -- | -- |
| **FLEET** | Buildable unattended in one PR | `In Progress` — the sweep promotes it, and that move dispatches the run that builds it (DRE-7120). The ONLY verdict that is dispatched. |
| **WORKBENCH** | A person works it at an interactive session, against live system state | `Hand-work`, with no mark — kept for historical demo cards and the pipeline's own record cards (`repair_card`, `model_adoption_actions`); the acceptance criteria never produce it (DRE-6227). Nothing is dispatched. |
| **OPERATOR** | Not code — a deploy, a migration run, a secret | `Hand-work`, marked `operator-step` + `no-code` — the sweep promotes it and stamps the marks; the operator does the step there, and no code is produced. Nothing is dispatched. |
| **PARKED** | Well-formed and deliberately not to be built | `Queued` — landed there by the planning-exit writer, and nobody picks it up. Never promoted, and **never reported as stalled** by any sweep. |
| **NEEDS WORK** | Not buildable as written | `Planning` — the planner, with the specific missing thing named. |

**A machine step is never an OPERATOR card (DRE-9728).** A step after merge
that an operation covers is a ```` ```machine-steps ```` block on the card
whose pull request carries it, and an OPERATOR card for it sends the plan back
at the first critic (`scripts/plan_machine_steps.py`), as does a row no
operation covers. Where the block goes, and what a repository outside the
operation table's org gets instead, is `briefs/planner.md`,
"A machine step is a row, never an operator card".

**The rule is mechanical:** route on whether an unattended agent can SATISFY
the acceptance criteria — not on whether it could write the code. Read in strict
precedence: an explicit role label (`agent:ops`, `no-code`), then the title
convention **anchored at the start of the title**, then a declared
`**Operator step:** <what the person does>` line in the body — opening its own
line, outside fenced code, with text after the colon — which routes OPERATOR
(DRE-9224), then the criteria rule; only what survives all four is a judgement
call worth asking a model about.

**Precedence 4, the criteria rule, reads static visual fidelity only (DRE-6227).** Static visual
fidelity is FLEET-checkable — `qa-review.yml` screenshots the changed screens
and hands the critic both the design PNG and the render. No criterion phrase
routes a card WORKBENCH any more: "sign in", "by hand" and "in production" once
did, and in one week they sent six cards of buildable code to a lane where
nobody builds them. A criterion that can only be met by watching the change run
after it ships is a proof observation on the epic's `PROOF:` card or, for a
one-off card only, a follow-up card under DRE-3075's two-cards shape (below) —
never a hold on the build. The signal reads the phrases
real cards write — `renders`, `rendered`, `design tokens`, each one naming the
cards it was read from — after DRE-2831 found the shipped list matching phrases
nobody writes and sending real UI cards to a model. It still does not decide
every visual card: about four in ten name no rendered outcome and fall through
to judgement, which is the designed behaviour and not a promise broken.
`standards/design-parity.md` states the live caveat.

**PARKED is landed by the process, not by a person (DRE-2824).** `Queued` is
process-controlled and no human may write it, so the actor on a PARKED card is
the planning-exit writer that stamps the verdict and lands the card there. There
is no one waiting to pick it up, because for PARKED nobody is. Reviving it is a
separate, later human act — nothing in the pipeline takes a PARKED card back out
of Queued: no sweep, no run, no label.

An **epic never gets a buildability verdict.** "Could an agent build this
unattended" is meaningless for a card the planner owns; an epic gets a plan
test — does it have children, do they carry inheritable labels, is there an
acceptance criterion for the set.

The vocabulary is data (`config/routing-verdicts.json` in bureau-pipeline) and
`docs/routing-verdicts.md` is rendered from it; every destination and actor is
bound to the lane contract, so a route with no destination or no actor fails the
check rather than becoming a dead end.

## The CEO's words, and where the card goes (DRE-6219)

The CEO, 2026-10-07: "Build it and let everyone know when i say built it, I'm
saying this is a hand built card." Two phrases of his decide where a card is
filed and who builds it, in every repo.

| The CEO says | The card | Who builds it |
| -- | -- | -- |
| **"build it"**, after approving a design or a fix | Filed in **Intake**, the only first lane the lane contract allows, by the person he said it to, carrying the `hand-built` label. His approval, the PT time and the mockup link go on the card. It is never put in Hand-work by hand: that lane is entered only on a WORKBENCH or OPERATOR routing verdict, and the sweep is the writer that carries a card there (`config/lane-contract.json`, Hand-work entrance). | The session he said it to. The card stays in Intake while the work is built and never waits for the groomer, Planning or the fleet. When the pull request opens, the review workflow or the sweep's hand-built-to-review move (`reconcile.move_hand_built_to_review`) carries the card to In Review (DRE-4179, DRE-4356), and the merge closes it (`linear_ops.py card-done`). |
| **"put it into planning"** | Filed in **Intake**, then moved to **Planning** by the same person as a second write — a human is a permitted writer of Planning — so the history shows the Intake step. | Planning classifies it, as for any other card. |

**Anything else he files follows the normal rule, which is Intake first.**

**Why a hand-filed card is safe from the fleet.** Nothing dispatches a card
from Intake: the relay dispatches only a move into `In Progress` from a waiting
lane, it refuses a card wearing `hand-built`, and the one promoter into
`In Progress` is the sweep acting on a FLEET verdict, which a card left in
Intake never gets (DRE-7107, DRE-7120). If the groomer's batch lists a `hand-built` card, verification drops it
from the batch and leaves it where it is (`groom_verify_agent.exclusion`,
DRE-5306). The sweep's stranded watchdog and its nudge loop skip a `hand-built`
card with no pull request (DRE-2524) — only the alarm for hand-built work idle
with no branch and no pull request still fires. The label is the person's own,
applied on the CEO's explicit words, never by automation reading text: the
standard already recognizes a `hand-built` no verdict applied as "a person's
own" (DRE-4884).

**The one route out of Intake: Urgent, and a confirmed bug beside it.** The
sweep's Urgent fast path (`reconcile.advance_urgent_intake`, DRE-4150) moves an
Intake card raised to Urgent, or filed at it, to Planning. Beside it, the same
fast path moves a Bug card whose P0, P1 or P2 level the pipeline confirmed
(DRE-9969), whatever its Linear priority. A bug at a confirmed P3 to P5, or
with no confirmed level, is not moved even at Urgent. A bug's move posts the
same receipt opener, `urgent-fast-path: <card>`, and spends the same cap
(`URGENT_SWEEP_CAP` per sweep across the fleet) and the same attempts — except
that a confirmed P0 or P1 is moved past a spent cap, unless it names a kept act
(DRE-10069). Neither route reads the `hand-built` label. In Planning the card
is classified like any other and can be routed FLEET, which dispatches an agent
onto work the session is already building. So a `hand-built` card is never
filed at Urgent or raised to it. If the fast path moves one anyway, move it
back to Intake: the fast path moves a card once and leaves one a person put
back where they put it. This rule is guidance only; no code checks it.

**What is guidance and what is checked.** Building it now, in a
worktree-isolated helper, and shipping it through the normal pull request path
is guidance to the session. Nothing in the pipeline checks it. What the pipeline
does check begins at the pull request: the TDD commit order, the critic's
verdict and the merge gate, the same as for any card.

## Every step that needs the CEO is agreed before the work starts (DRE-7521)

Some work has a step only the CEO can unblock: a sign-in of his, a press from
his own session, a production apply he has to OK, or a name only he can give.
**Every such step is listed in the one question he answers before the work
starts. It is never found partway through.** The CEO, 2026-10-18: "We need to
make sure everybody, every agent in our system, knows that they need to ask for
this before they start doing the work so we don't have to get stuck like this."

- **Where the list goes.** It goes in whatever he already says yes to before
  anything runs:
  - an epic's plan, for an epic and for the operator steps its PROOF card
    reads;
  - the card's own question, for a card that escalates.

  Each step is named in plain words: what it does, where, and in whose name.
- **His yes covers every step on the list.** It is recorded on the card with
  its time in PT, and no one asks him again when the step comes up.
- **Anything an agent can look up is looked up, never asked.** That includes a
  person's role in a product, which account a thing lives in, and whether an
  identity holds a permission. Those facts come from the product's own read,
  not from him.
- **A step that needs him and was not on the list is a defect in the plan.**
  Whoever finds it says so on the card in those words, then asks him once. A
  step the run cannot finish without him is never parked silently.

**Why.** On 2026-10-17 at 10:33 PM PT, Portico's portals release was held on one
document that had to be republished by hand (DRE-7494). The republish names a
Portico moderator as its publisher and runs against production. The session
running the proof (DRE-7235) found that out at 6:16 AM PT, after two laps of
work. Only then did it ask which sign-in to use, although Portico's own
`whoami` answered it and the CEO had already agreed to the plan. The release
stood stuck on the console for more than ten hours over a question he could
have answered the night before.

**What is guidance and what is checked.** One step is checked: a held repo's
hold is checked (DRE-7752). When the plan's own repo is held — its reconcile
stub's `max_wip` is `0`, or `INTAKE_HOLD` is set — the plan carries a paragraph
opening `Step that needs the CEO:` that names lifting it: `max_wip` with the
stub's own hold comment quoted (or `max_wip` and `0` when the stub has no
comment), and `INTAKE_HOLD` for an Intake hold. A plan without it is sent back
at the first critic, whatever the critic wrote. Only the plan's own repo is
read — the repo the plan run has checked out — so a card the plan files in
another held repo is not caught, and the epic's note says so on every reading.
A child that needs the CEO is checked too (DRE-7523). That is an open child
that is an operator card — the hold label, the `operator-step` mark, or routed
`OPERATOR` by its labels or title, a PROOF title excepted — or that carries an
acceptance criterion on a person's row: one containing `needs the CEO's press:`,
or the operator's row an older card may still carry, as the check reads both
off `plan_proof_reach.PERSON_ROWS`. The plan names each such child by its
identifier, as a whole token, in a `Step that needs the CEO:` paragraph, or the
plan is sent back at the first critic: the check appends a `ceo-step:` line
naming the card and the step to the structural file the seam gate reads.
Whether a plan may hold a card for a person at all is the rule for a card for
a person (DRE-9734), under the proof card's heading below; a kept-act card
that passes it is still named here.
**What stays guidance.** A step on a card that is neither an operator card nor
carries a person's row, and a one-off card's own question: you list those in
the question just the same, and nothing checks them.

## Epics
Expressed by Linear **native parent/child** (not a label, not frontmatter).
`[EPIC]` in the title OR having children ⇒ the gate infers `agent:planner`. The
epic's **first prose paragraph** is the CEO-readable plan summary — lead with it
(the repo is carried by the `repo:<slug>` label, not a body line). To start an
epic, **move ONLY the epic to In
Progress and stop** — reconcile auto-promotes the unblocked children; never
hand-move children (it double-dispatches and reverts in-progress work).

**An epic closes once its last build card is Done (DRE-7948).** The sweep
closes an In Progress epic on the pass after its last build card is Done, with
a child Done among them. Its open PROOF and after-merge OPERATOR cards — the
follow-on work, `epic_cap.follow_on`: a proof, or a card marked for a person —
are promoted and dispatched whether the epic is still In Progress or already
Done, carry on under it once it closes, and close on their own. The close
comment names them. A PROOF is promoted to Hand-work by the merge of its last
build card, before the sweep's next pass closes the epic, so it enters
Hand-work while the epic is still In Progress. The proof run may be
dispatched under either epic state, In Progress or Done (`EPIC_ACTIVE` in
`scripts/proof_dispatch.py`). So a PROOF criterion never asks for the proof
to enter Hand-work, or to be dispatched, after its epic entered Done.
DRE-7956's row asked for that and closed as a gap (DRE-8233). The row it
should have been: "This card's Linear history shows it entering Hand-work no
earlier than the last of the epic's build cards entering Done, and the epic's
history shows it entering Done while this card was not Done (all three times
quoted in PT). Its first `🔬 proof-run: dispatched` receipt is later than its
Hand-work entry, and the `proof-dispatch:` line naming this card `dispatched`
is quoted from that sweep run's log, with the run's id." Roll-up parents still
close when every child is Done.

**A card has no children.** Giving a card sub-issues silently converts it INTO
an epic — the gate infers `agent:planner` from having children, and reconcile
never promotes an `agent:planner` card — so the parent stops being promoted,
permanently, with nothing saying so. `linear_ops.py subissue` refuses a parent
that is not already an epic. Neither a `DRE-1234a` suffix nor a sub-issue: the
new work is a **sibling card under the same epic**, with its own number.

## Every epic ends with a proof card (DRE-2746, halved by DRE-3669)
The last child of every epic is a `PROOF: …` card. **Proof** answers *did it
work* — not a green suite, but the mechanism observed running against real
state, with the observation recorded in the repo so the record merges. An epic
that produces no proof has no way of being wrong in public.

**There is no second closing card.** The CEO decided on 2026-09-12 that there
are no demo sittings, so there is no demo card. Every epic planned before that
date still carries a second closing child; the gate reads past one rather than
bouncing the plan, and no plan adds one back.

**A proof card closes itself on its approved record (DRE-5919).** The CEO
decided on 2026-10-05 that nobody should have to chase a proof down. When the
record merges on the card's own branch with the critic's APPROVE at the merged
head, the merge closes the card. The close comment names the pull request, the
merge time in PT and the approved commit. Without that APPROVE the card stays
open for a person, as every other `no-code` card does.

**An approved record is not enough on its own (DRE-6141).** On 2026-10-07 the
critic approved three records because they were honest about what they had not
seen, and the merge closed their cards with nearly every row `Not observed.` So
the record itself is now read. It is the one `.md` file the record's pull
request adds under `docs/` or `architecture/`. The merge gate holds the pull
request open unless every judged row of its criterion table is met. It also
holds when there is no table, no judged row, or no record it can read. Two
kinds of unmet row do not hold it: a wording-only row the record's critic
accepted, and a gap, both below. The
close refuses on the same reading of the record at the merged head, and it also
refuses while a `🔬 proof-waiting` hold stands that nothing discharged.
An approved, all-met record that merged overrides a
`🔬 proof-waiting` hold posted before the merge — the proof dispatcher's own
holds and one typed with `linear_ops.py proof-waiting` — because the merged
record is the observation the hold was waiting for (DRE-6489). Two holds
still stand: one naming the CEO's press, until his signed console answer,
and one posted after the merge. A refused card stays open under the
`🔒 Merged — card deliberately left open` comment, which names what refused
it, such as the standing hold or the unmet row.

**A row shown working but not as the card words it is a wording-only row, and
the record's critic accepts it (DRE-6244, DRE-6773, DRE-7949).** The CEO
decided on 2026-10-07 that a record may carry an accepted row. The CEO decided
on 2026-10-10 which rows those are, and rejected both accepting every unmet
row and accepting none:

- A row may be accepted only where the mechanism was actually observed
  working and just the card's wording, quoted text, timing, count or method
  of observing differs. A criterion overtaken by a later shipped decision is
  one case of this.
- The acceptance names what was seen, quoted from the record, and says what
  differs from the card's words. The record's critic writes it, in its
  verdict — never the builder and never the proof run.
- A row where the thing itself was not seen is never accepted: it stays unmet
  and waits for a new run or a reworded card. That covers a value that is only
  a default, a reader with no access, an event that has not happened, a
  missing positive control, and indirect evidence. A row that is part shown
  and part not seen is not acceptable either.

The proof run writes such a row `Not met. wording-only: seen “<quote>” —
differs: <what>`, opening with `WORDING_OPENING` (`scripts/proof_record.py`,
DRE-7949), and lets the gate hold. The record's critic, a separate run,
accepts it with one line of its verdict at the record's head, opening
`🔎 proof-row-accepted:` (`ACCEPTANCE_MARK`), that quotes the criterion, what
was seen and what differs. The merge gate and the card's close read an
acceptance only there, and the close comment names every accepted row by its
criterion. The run that took the reading never accepts its own row, and a
person never does. A `Not observed.` row is never accepted, whatever kind it
is.

An older record may carry a row accepted before DRE-7949, its Result opening
with the old acceptance words and linking a Linear or GitHub comment in the
same cell. That is history. The gate still reads such a row, and checks only
that a link of the right shape is present: it never opens it, so the critic,
whose APPROVE the gate still requires, is the reader who follows it and
applies both halves of the rule above. No new row is written that way.

**A row waiting for an event waits for a time, never a person (DRE-6814,
DRE-7951).** A row that can be observed only once something happens that no
one on the card has to cause — a release not yet cut, a date not yet reached,
a scheduled run that has not fired — reads `Not observed. waiting for <the
event> [not-before=<T>]: <what it would show>`, stamped with the earliest time
its event can have happened. A person's press is never such an event. The
`🔬 proof-waiting` hold the sweep posts for it is the pipeline's own: it waits
for the latest stamp and never a person, then the pipeline lifts it and
re-runs the record. A waiting row left unstamped gets a re-check
(`RECHECK_REASON`, `scripts/proof_dispatch.py`) twelve hours after the hold is
posted. A record pull request gets at most two timed re-runs, and on the last
(`LAST_TIMED_REASON`) a row whose event still has not come reads
`Not observed. cause: misdescribed — …`, a gap (below).

**A PROOF card can say when it can first be observed (DRE-8436).** On
2026-10-10 the pipeline dispatched three first proof runs at DRE-6678 on the
evening before the 06:00 PT groom proposal they had to observe, and all nine
rows read `Not observed. waiting for the morning of October 11`. So a PROOF
card whose observation cannot happen until a date or a scheduled event says
so on one line of its own, opening `Observe after:`, in one of five forms:

```
Observe after: <YYYY-MM-DD> <HH:MM> PT
Observe after: <event> — next <HH:MM> PT after release
Observe after: <event> — next <Weekday> <HH:MM> PT after release
Observe after: <event> — <N> days after release
Observe after: <event>
```

- `<event>` is prose naming what must happen, in three words or more — for
  example `the first groom proposal after release`. A vague time such as
  `soon` is not an event.
- `PT` is Pacific time, `America/Los_Angeles`, daylight saving included. The
  em dash may also be written `-` or `--`.
- "Release" is the newest merge of the epic's build cards' pull requests. The
  `next` forms name the first such time strictly after it, the `days` form
  that many days after it, and a bare event twelve hours after it, the same
  twelve hours an unstamped waiting row gets.
- The line opens its own line, the way a `**Blocked by:**` line does — inside
  a list item or bold markup is fine — outside fenced code, at most once.

The plan check (`scripts/proof_and_demo.py`) refuses a PROOF card whose line
fits none of the forms, or that carries two, naming the card and quoting the
line. The plan check reads only a PROOF card's line.
A card with no `Observe after:` line is promoted and dispatched as before, as
soon as its blockers close and its release is live.

**Promotion waits for the line too (DRE-9882).** A card with an `Observe
after:` line enters Hand-work only once that time has come. The sweep's
promotion (`promote_ready`, `scripts/reconcile.py`) reads the line through the
same `observe_after` and `observable_at` on every card bound for Hand-work, a
PROOF or an operator card. Before the time, the card stays in Queued, and the
card gets one `🧾 promotion-wait: observe-after` comment naming the time in PT.
It is a declared wait, so no stall or overdue alarm is raised for it. The
first pass at or after the time promotes the card. A line that does not parse
never holds a card: it is promoted as before, with the dispatcher's one plain
comment. A release time the pass could not read leaves the card in Queued for
the next sweep rather than promoting it early. A release that has not happened
yet — no build card of the epic has merged on this repo — leaves it in Queued
too, and the card is told, not only the log: one
`🧾 promotion-wait: observe-after-release` comment quoting the line. If the
epic's builds ship on another repo, write the line with an absolute time. The proof
dispatcher (`scripts/proof_dispatch.py`) waits on the line as condition 8 of a
first run (DRE-8439), reading it through `observe_after` and `observable_at`.
Before the time it names, the card gets one time-only `🔬 proof-waiting` hold
until that time; the first pass at or after it lifts the hold and starts
`dispatch 1 of 2` on the same pass, so the wait spends no run. A line that
does not parse, or a build card's merge time that cannot be read, gets one
plain comment, and the proof is refused on every pass until it reads.

**A card can wait for bureau-pipeline's `stable` channel (DRE-10856).** A
`**Blocked by:**` relation is met the moment the blocking change merges to
bureau-pipeline's `main`, but other repos run the pipeline from its `stable`
tag, which can stand a day or more behind. On 2026-12-15 four cards of epic
DRE-10847, in four repos, called a new shared step at `@stable` while `stable`
was about 33 hours behind `main`. A card that needs a bureau-pipeline change
live on `stable`, not only merged, says so on one line of its own, in one form:

```
**Waits for stable:** DRE-N
```

- `DRE-N` is the bureau-pipeline card whose merge this card needs. It must be
  labeled `repo:bureau-pipeline`, because the `stable` tag carries only
  bureau-pipeline's merges.
- The line opens its own line, the way an `Observe after:` line does — inside
  a list item or bold markup is fine — outside fenced code, at most once. After
  the colon it names the card id alone: no second id, no note, no
  parenthetical. Put any explanation on another line.

The sweep's promotion (`promote_ready`, `scripts/reconcile.py`) reads the line
on every card it is about to promote (`scripts/stable_wait.py`). It finds
DRE-N's merged pull request on bureau-pipeline and asks whether `stable`
carries its merge commit. Until it does — or while DRE-N has not merged — the
card stays in Queued and gets one `🧾 promotion-wait: waits-for-stable`
comment naming DRE-N. It is a declared wait, so no stall or overdue alarm is
raised for it. The first pass after `stable` carries the merge promotes the
card. A pass that cannot read DRE-N's pull request or the channel leaves the
card in Queued for the next sweep, said in the run log rather than on the
card. A line that does not parse, or names a card that is not labeled
`repo:bureau-pipeline`, never holds a card: it is promoted as before, with one
plain comment saying why the line was not read.

**Proofs never wait on the CEO's sign-in (DRE-5391).** The CEO decided on
2026-09-30 that a proof runs as soon as its build cards finish — the pipeline
dispatches it (DRE-5920, below) — and the card closes on the evidence that run
records. The CEO is needed only
for a real business decision, never to sign in so a step can be watched. A
proof observes two kinds of thing, each by its own route:

- **Live facts** — what the deployed system answers, what it records, which
  keys it refuses — are observed against the real deployment through a
  scripted, limited proof-reader identity, never through the CEO's account
  (for Portico's portals, the standing identity DRE-5389 provides).
- **On-screen steps** — click a button, see the result land — are observed in
  a browser on a local run of the same released commit the deployment runs.

**An on-screen step counts as proven only when both halves are seen:** its
screen behavior on the local run, **and** the request it makes succeeding live.
Either half alone proves nothing — a screen that works locally can still send
a request the live system refuses, and a request seen live says nothing about
the screen that sends it. The five conditions below do not change, and the
proof never routes `FLEET`: its `agent:ops` label routes it `OPERATOR`.

**The pipeline starts the proof run itself (DRE-5920).** When an epic's last
build card is Done and the release carrying those merges is live — read off
the release record (the tags, `scripts/proof_release.py`) and never assumed,
because `main` is not released — the sweep dispatches a proof run at the PROOF
card: a dedicated run on its own workflow (`proof-task.yml`, role `proof`,
`briefs/proof.md`), holding only scripted read-only identities and never a
person's account, which observes the criteria and pushes the record to
`agent/DRE-<n>-proof-record`. The run never opens a pull request itself: the
workflow does, and the pull request opens only when the record can merge
(DRE-8437, DRE-8441) — while the proof waits, the record stays on its branch
and the card's `🔬 proof-waiting` hold says what it waits on. The reconcile
sweep closes a record pull request whose record cannot merge, keeping its
branch, and the card keeps its lane under its hold (DRE-8452). It runs on the
canary channel as soon as it merges, in every other repository as its `stable`
tag advances past it, and only where `PROOF_DISPATCH_LIVE` is `true`. The card closes
on the approved merge of that record, by `card-done` under DRE-5919's PROOF rule or by the hygiene
agent's `hyg-proof-closed` receipt (DRE-5365), and nothing waits on him. The
card still routes `OPERATOR`, by its `agent:ops` label, and the five conditions
do not change: the run does the operator's observing. Its scripted read-only
identities have one exception, the sandbox press below. A press is the CEO's only when it is a business
decision of his — which model a real project runs on, whether a real proposal
is approved, whether a real card is removed from a proposal — and it is written
on the card in the words `needs the CEO's press: <the press>`; a run that meets
one records everything else, parks the card once in Green Light naming the
press, and nobody chases it. Every other press a person makes after merge is
never his and never a row: it goes where the rule for a card for a person,
below, sends it.

The third kind is a **sandbox press**: a press on the list below, on a
declared sandbox project, inside its sandbox workspace (the Demo tenant for
every sandbox today). A declared sandbox is a project whose declaration in
agent-bureau's `config/onboarding/` carries a `sandbox` block, and which
projects are sandboxes is read from those declarations, never from a list
written here (DRE-9835); `agent-bureau-demo` is agent-bureau's sandbox. A
stalled card in a declared sandbox keeps the sweep green and raises no alarm:
the sweep tells the card once and logs the stall, never as a defect (DRE-9922).
The criterion names the sandbox project by its slug. The proof run makes the
press itself, as the console proof-reader, through agent-bureau's
`scripts/console_proof_reader.py press`, naming the project with
`--project <slug>`, which reads the declared sandboxes from the declarations
(DRE-9838), and lists the ids it made in the record. A press that makes a card
is written on `agent-bureau-demo`, because the groomer leaves a
`SANDBOX FIXTURE (proof DRE-` card where it is only under the label
`repo:agent-bureau-demo` (DRE-7783). A PROOF criterion writes it opening
`Sandbox press:`, as a step the run does. The CEO decided this on 2026-10-22, in the operator session, restoring
his intent of 2026-10-04 for DRE-5809 — "make sure you never need me" — when 10
of the 15 open agent-bureau proof records were waiting on such a press, the
oldest since 2026-10-08 (DRE-7772). This is the one full statement of the rule.
The proof brief and the planner's brief point to it and never restate it.

The sandbox presses, the one list (DRE-7772):
- `sendProjectAgentMessage` — send a Desk message, or open a conversation
- `answerDeskPermission` — answer a Desk Allow or Deny
- `stopDeskTurn` — stop a Desk turn
- `startInitiativeDraft` — start an initiative draft
- `saveInitiativeDraft` — save an initiative draft
- `discardInitiativeDraft` — discard an initiative draft
- `sendToPlanning` — send a card to Planning
- `setCardRepo` — set a card's repo
- `buildCardByHand` — build a card by hand
- `cancelCard` — cancel a card
- `undoCancel` — undo a cancel
- `markCardChecked` — mark a card checked
- `remindCard` — send a reminder on a card
- `answerCard` — answer a card
- `commentOnCard` — comment on a card
- `writeEpicCards` — write an epic's cards
- `cancelEpic` — cancel an epic
- `answerPlanner` — answer the planner
- `addInitiativeContext` — add context to an initiative
- `deleteInitiativeContext` — delete an initiative's context
- `addInitiativeFile` — add a file to an initiative
- `updateInitiativeFile` — update an initiative's file
- `deleteInitiativeFile` — delete an initiative's file
- `recordLoop` — record a loop
- `answerLoop` — answer a loop
- `trackThis` — track an ask as a loop
- `moveLoop` — move a loop to Later or Focus
- `snoozeLoop` — snooze a loop
- `nudgeLoop` — nudge a loop
- `closeLoop` — close a loop with an ending
- `markNotALoop` — mark a loop not a loop
- `reviseKpi` — revise a KPI
- `closeKpi` — close a KPI at its goal
- `retireKpi` — retire a KPI
- `moveKpi` — move a KPI to Later or Focus
- `linkKpiLoop` — link a KPI and a loop
- `unlinkKpiLoop` — unlink a KPI and a loop
- `proposeKpi` — propose a KPI from plain words
- `confirmKpi` — confirm a proposed KPI
- `followUpLoop` — send a follow-up on a loop
- `askLoopStatus` — ask a loop for a status
- `askLoopAgain` — ask a gone-quiet loop again
- `saveThought` — save a thought for later
- `askKpiWhy` — ask why a KPI moved
- `setInitiativeProduct` — set an initiative's project

The list is the copy of agent-bureau's `SANDBOX_PRESS_MUTATIONS`
(`console/backend/proof_reader_presses.py`), which bureau-pipeline cannot read,
and the epic's PROOF holds the copies equal. The epic asked for a seventh,
answering a draft's question (`answerInitiativeDraftQuestion`), and DRE-7776
dropped it: the console's owner gate refuses it to the proof-reader on the
sandbox too. DRE-8305 (2026-10-28) added the twenty Initiatives presses, the
twenty bullets after `stopDeskTurn`, and left `approveInitiativeDraft`,
`answerInitiativeDraftQuestion(s)` and `answerDecision` off, as the CEO's own
answers. DRE-8727 (2026-11-02) added the eight loop presses, the eight
bullets after `deleteInitiativeFile`, for the Loops 1 epic (DRE-8698), and left
the CEO's own answers off too. DRE-8937 (2026-11-03) added the eight KPI
presses, the eight bullets after `markNotALoop`, for the Loops 2 epic
(DRE-8699), and left the CEO's own answers off as before. DRE-9034 (2026-11-03)
added the three loop presses, the three bullets after `confirmKpi`, for the
Loops 3 epic (DRE-8700), and left the CEO's own answers off as well. DRE-9044
(2026-11-03) added `saveThought`, the bullet after `askLoopAgain`, for the
Loops 4 epic (DRE-8701), and left the CEO's own answers off again. DRE-9077
(2026-11-03) added `askKpiWhy`, the bullet after `saveThought`, for the KPI
page epic (DRE-8702), and left the CEO's own answers off as before. DRE-10254
(2026-12-12) added `setInitiativeProduct`, the Initiatives page's Set project
and the last bullet, for the Initiatives-by-project epic (DRE-10250). DRE-8704 removed
the four task presses that opened the list — `createTask`, `snoozeTask`,
`markTaskDone` and `makeTaskCard` — when Tasks retired under Loops, and
DRE-9201 (2026-11-04) took them off this copy.
DRE-8032 admitted `stopDeskTurn`, the Desk speed script's Stop, to
agent-bureau's list, and DRE-9221 (2026-11-05) added it to this copy, the
bullet after `answerDeskPermission`.

**Which row a press gets.** A `Sandbox press:` step is for a press on the
list, on a PROOF card labeled `repo:agent-bureau`, the one repo whose proof run
holds the console proof-reader. `needs the CEO's press:` stays only for a
business decision of his. Those are the only two rows a press gets.

**A proof's setup on the sandbox repository is a `proof-stage` block on the PROOF card (DRE-9733).**
When a proof needs something written on a sandbox repository before it can
observe — a branch, a file — the planner writes that write when the plan is
written, as at most one fenced block with the info-string `proof-stage` on the
PROOF card. The block holds one JSON object, `{"stage": [...], "cleanup":
[...]}`. Every op in both lists is a `bot-pr` op of the operation table,
[`config/operator-do.json`](../config/operator-do.json), with that op's
fields. Every `repo` field names one and the same repository, a declared
sandbox: a repository whose declaration in agent-bureau,
`config/onboarding/<name>.json`, carries a `sandbox` block (DRE-9835). A
planner names the sandbox of the project the proof is about: the declaration
whose `sandbox.of` is that project, so agent-bureau's proofs stage on
`dreadnought-foundry/agent-bureau-demo`. The plan check reads that repository
as a value of `config/repo-map.json` in the App's one organization, and the
staging step reads its declaration, with the proof's read identity, before
anything is minted (`scripts/proof_stage.py sandbox`); a repository whose
declaration carries no `sandbox` block stages nothing, and the hand-off says
why. No `branch` opens `agent/` (that prefix ties a branch to a card), and the
branch, the path and the repository each op names are quoted in the card's
prose, outside fenced code. A `branch-create` may write `from` as `main`: the
staging identity reads the sandbox's `main` and puts its sha in place just
before it applies the block. The staging identity — a write identity that is
not the proof's — applies `stage` before the proof run starts and `cleanup`
after it; the proof run observes the result with its read-only identity and
copies `$RUNNER_TEMP/proof-stage.json` into the record. A Linear fixture card
is a machine-step row and a console press is a `Sandbox press:` step, never a
`proof-stage` op. The plan check refuses a block that fails, one
`FINDING_PROOF_STAGE` line per refusal (`scripts/plan_proof_reach.py`), so the
plan goes back at the first critic before anything is built. The worked
example is the block DRE-9736 carries, whose prose quotes the branch
`proof-stage-no-person-work`, the file `proof-stage/no-person-work.md` and the
repository:

```proof-stage
{"stage": [
  {"op": "branch-create", "repo": "dreadnought-foundry/agent-bureau-demo", "branch": "proof-stage-no-person-work", "from": "main"},
  {"op": "file-put", "repo": "dreadnought-foundry/agent-bureau-demo", "branch": "proof-stage-no-person-work", "path": "proof-stage/no-person-work.md", "content": "SANDBOX FIXTURE (proof staging): written by the staging identity for the proof run to read.\n", "message": "SANDBOX FIXTURE (proof staging)"}
],
"cleanup": [
  {"op": "branch-delete", "repo": "dreadnought-foundry/agent-bureau-demo", "branch": "proof-stage-no-person-work"}
]}
```

**A plan writes no card for a person except a kept act, the CEO's own sign-in or a step that acts on production (DRE-9734).**
The CEO decided this on 2026-11-14 (agent-bureau's
`architecture/decisions/adr-no-person-work-from-planning.md`, DRE-9315): 16 of
the 18 Hand-work cards holding Queued work on 2026-12-07 were written by the
planner. This is the one full statement of the rule; the briefs point here. A
card is person-marked when it is an operator card — the hold label, the
`operator-step` mark, or routed `OPERATOR` by its labels or title — or is
labeled `needs-human`; a `PROOF:` card never is. A person-marked card in a plan carries, on a line of its own outside fenced code, one of three declared lines:

- `**Kept act:** <id>`, where `<id>` is one of the `ceo_acts` ids in
  `config/operator-agent.json` — an id outside them is refused, naming it,
  whatever other declared line the card carries — the acts that stay with a
  person: AWS access
  (`aws-access`); billing and account settings
  (`billing-and-account-settings`); GitHub organization membership and App
  permissions (`github-org-membership`); creating a GitHub organization
  (`github-org-creation`); GitHub secrets (`github-secrets`); branch
  protection (`github-branch-protection`).
- `**CEO sign-in:** <the vendor console or the device of his>` — the CEO's
  own sign-in, which stays with him.
- `**Acts on production:** <what it does in production, and why it cannot be
  staged on the sandbox>` — a deploy, a production data run or a live send
  (DRE-7933 and DRE-8341 are the kind). A step that acts on production stays
  out of the sandbox rule and with a person — unless it sets a variable, the
  next paragraph — and the plan names it to the CEO as a choice he can veto.
  The check reads that the line is there, not what it says: the line is the
  planner's word, and the CEO's veto on the plan is what holds it honest.

**A repository variable is never a kept act.** A person-marked card whose title
or description, outside fenced code, names a variable — any phrase of the
`variable` kind in `config/operator-step-kinds.json`, the one table every
reader of a step's kind uses: a repository, organization or environment
variable, `gh variable set` or `gh variable delete` — is refused whichever of
the three declared lines it carries — `**Kept act:**`, `**CEO sign-in:**` or
`**Acts on production:**` — a "set this switch" card is that card, and its
step is a machine-step row. That holds on production too: pausing the fleet's
`stable` channel with `CHANNEL_HOLD` is a machine-step row in a plan, and the
call to pause stays a person's — the CEO makes it by approving the plan that
carries the row (`standards/engineering.md`, Self-hosting convention). GitHub
secrets stay kept. **Where every other step goes.** A step a machine can do after
merge is a machine-step row — "A machine step is never an OPERATOR card
(DRE-9728)", above. Setup a proof needs on the sandbox repository is a
`proof-stage` block on the PROOF card, above. A business or spending decision
is a question to the CEO on the plan, never a card. A kept-act card that
passes is still named in a `Step that needs the CEO:` paragraph (DRE-7523).
**The check.** `scripts/plan_ceo_steps.py` reads every open child of the
epic: each person-marked card with none of the three lines, with a
`**Kept act:**` id not in `ceo_acts`, or naming a variable is one
`person-card:` line in the structural file the seam gate reads, so the plan
goes back at the first critic, and the epic's note carries a `Person cards:`
line on every plan — `Person cards: none` when no card is refused. It reads no
reason a card was filed, so the DRE-3075 observation card (below) has no
exemption inside an epic.

**A press only a person can make after merge is never a row (DRE-7950).**
Every other press — a press outside the sandbox (production, a real
customer's project, a fleet-wide setting, or a console press under the
operator's standing permission of 2026-10-07 on a real project), a press on
the sandbox on a PROOF labeled for any other repo, or the recording of a
removal or decision the CEO has already made — goes where the rule for a card
for a person, above, sends it. A press on the sandbox that is not on the list,
such as setting a project's Builders to a model (DRE-6638), is the exception
the next paragraph handles, because the rule for a card for a person has no
line for it: no card is filed for the press at all. The PROOF
criterion is the reading of its result: the value it set, the run that went
green after it, what the system answers now. The plan critic refuses a PROOF
criterion that waits on such a press, with `FINDING_PERSON_PRESS`
(`scripts/plan_proof_reach.py`), naming the criterion and where the step goes
instead. A card filed before DRE-7944 that still words a person's press as a
wait gets `Not observed. cause: operator-step-unblocked — …` in its record,
and closes with a fix card, a gap (below).

**A sandbox press a plan wants that is not on the list.** The plan adds two
cards: an agent-bureau card that adds the press to `SANDBOX_PRESS_MUTATIONS`
(with the script's `SANDBOX_PRESSES`, which copies it), and a bureau-pipeline
card that adds it to this list and to `scripts/plan_proof_reach.py`'s
`SANDBOX_PRESSES`, the constant the epic's reach card, DRE-7779, adds. The
PROOF is blocked by both. Until both land, no card is filed for the press —
the rule for a card for a person, above, has no line for a press on the
sandbox that is not on the list — and once they land the press is the run's
own `Sandbox press:` step.

Five conditions. The first four are checked on the planner's OUTPUT rather than
on any document that states the convention — a convention nothing checks is a
convention that drifts — and the fifth is not checked, because it asks the card
to carry nothing:

1. It is the epic's **last child**.
2. It is **blocked by every other child**, as real Linear `blockedBy`
   relations. Prose is not a relation and the gate reads the relation.
3. **It may not carry `FLEET`** — its `agent:ops` label routes it `OPERATOR`,
   because a proof the fleet can close by merging its own code is not a proof.
   The whole value is that something other than the builder confirms it. The
   acceptable verdicts are derived from `config/routing-verdicts.json` (the
   verdicts whose accountable actor is a human, `WORKBENCH` beside `OPERATOR`
   today), never restated in code.
4. **It may not wear a build role** (DRE-3039) — `agent:engineer`,
   `agent:frontend`, `agent:devops`, `agent:database-architect`. A role a build
   run is dispatched for is a card the fleet picks up, and the thing it would
   build is the proof of its own siblings' work. The card carries `agent:ops`.
   Both lists are derived, never restated: the build roles off `agents.yaml`
   (the roster entries running on `agent-task.yml`), the role the card may wear
   off the routing vocabulary's own label map.
5. **It closes on its approved all-met record** (DRE-5919, DRE-6141). It names
   no person to close it and carries no criterion about merging, reading or
   closing the record — nor one about a sitting. The CEO decided on 2026-10-22
   that he does not close every card (DRE-7773); a card filed before then may
   still carry the old closing sentence, and it passes like any other.

**And the check writes the verdict it computes onto the card** — the same
`🧭 routing-verdict` comment every other verdict uses, so
`routing_verdict.promotion_refusal` reads it and the sweep carries the card to
`Hand-work`, the person-work lane, marked `no-code`, with no build run
dispatched (DRE-3385, DRE-5321). The proof dispatch starts the proof run there
(`scripts/proof_dispatch.py`, DRE-5926). A proof card receives no person's mark
(`routing_verdict.card_marks`), because the proof run takes it, not the
operator. **Its protection is its `no-code` and the proof dispatch**, and only
the stamp produces the verdict they follow. It used to compute the verdict,
print it and stamp nothing, and a verdictless child promoted exactly as it
always had: the card was dispatched to a build agent the moment its siblings
reached Done (DRE-3039). One writer, the one that already knows the answer. A
legacy epic's second closing child is stamped only where its own verdict is one
a human acts on — nothing checks that child any more, and writing `FLEET` onto
an unchecked card would send the fleet at it rather than keep the fleet off it.

**`hand-built` is the CEO's mark, and nothing automatic applies it.** The CEO,
2026-10-07: "Hand-built cards are typically when I tell them, 'Hey do that by
hand.' It shouldn't come from anybody else." So `hand-built` goes on a card
only when he asks for it. The pipeline reads it — the sweep, the groomer and the
epic cap all leave a `hand-built` card to the person building it — and never
writes it: no verdict marks it, and no stamp or sweep puts it on (DRE-6227).
Before that rule the sweep wore it onto buildable code six times in one week. An
operator step carries `operator-step` instead, the mark OPERATOR applies beside
`no-code`, and buildable code is FLEET.

An epic missing the card is bounced back to `Planning` with the reason
named, the same way an epic with invalid children is. The enforcer is
`scripts/proof_and_demo.py`, run over `linear_ops.py children-detail` in
`plan.yml`; `briefs/planner.md` tells the planner how to satisfy it.

### A PROOF criterion the run cannot observe is caught when the plan is written (DRE-6603)

Nine proofs stood open on the night of 2026-10-09 to 2026-10-10, with four
epics behind them: DRE-6543, DRE-6431, DRE-6442, DRE-6042, DRE-6364, DRE-5377,
DRE-5662, DRE-6204 and DRE-5409. Each epic built what it promised. Each proof
then ended the same way — a record the critic approved, a gate that held it, a
re-run that read the same thing, and a question for the CEO — because a
criterion asked for something a dispatched proof run could never observe, or
read the result of an operator step the proof was not blocked on. Nearly every
one of those faults was readable on the day the card was written, so that is
when it is caught.

**What a proof run can read is declared once, in `config/proof-reach.json`**
(DRE-6605), and `scripts/proof_reach.py` is its one reader. Read it there: what
follows is a summary that can drift, and the file is what the plan critic
reads. In plain words:

- The GitHub reads its token carries are the ones the file lists, and they
  reach the caller's own organization only. A repo variable is among them only
  where the installation grants `variables: read`, which no installation on
  record does.
- `make db-read` is not available to it — it runs under the operator's AWS
  profile, which no proof run holds — and neither is a workflow run's step
  summary. A tagged line is read from the run's log instead.
- A `Local screen:` step shows only a page the repo's
  `.github/bureau/proof-local.json` declares, named by its key.
- The product's own scripted identity is held only where the calling repo
  provides a role (`PROOF_ROLE_ARN`), and the queries it may make are the
  product's script's to list (for Portico, `infra/scripts/proof-reader.ts`),
  never a copy kept here.

**The plan critic refuses a criterion the run cannot observe.** A plan whose
PROOF criterion asks for a reading outside the declaration is refused, naming
the criterion and the reading. A PROOF criterion that reads the result of an
operator step — a variable set, a grant applied, a switch turned by hand — with
no `blockedBy` to that operator card is refused, naming the PROOF card and the
operator card. A PROOF card is never read as an operator step, its own or
another's: it routes `OPERATOR` by its `agent:ops` label, but what it records is
an observation and not a step's result, so the rule never asks a proof to be
blocked on itself or on another proof.

**A row the run still cannot observe as worded carries its cause**, written as
one of four words, read off the declaration's `causes`:

- `out-of-reach` — the criterion names a reading the proof identity cannot
  make. DRE-6431 row 6 asked for repositories in another organization, which
  the read token cannot reach.
- `state-gone` — the criterion names a state that was gone before the proof
  could run. DRE-5662 asked to see a shelf row deleted three days before the
  card was filed.
- `misdescribed` — the criterion describes the product wrongly. DRE-6204 row 9
  said the emergency press names five private repos, where the pool can only
  ever hold three.
- `operator-step-unblocked` — the criterion reads the result of an operator
  step the proof is not blocked on. DRE-6543 rows 3 and 4 read
  `BUREAU_DOCKER_RUNS_ON` as set while setting it was still the open operator
  card DRE-6478, with no `blockedBy` between them.

**A record whose unmet rows all carry a cause, or are history rows, closes its
card with one fix card in `Intake` (DRE-7952).** Such a record is a gap. A
history row, `Not met. history: …` (DRE-7740), read a window that had closed
or a run that had finished, so every re-run would read the same result. The
record is never re-run to read the same thing — a second run at the same head
reads what the first one did — and nobody is asked about it. It merges on its
approved record, and its PROOF closes on that merge with one fix card filed in
`Intake` that carries each unmet row, written by `proof_gap.file_fix_card`.
DRE-6244's rule on accepting a row stands unchanged: a cause says why a row is
unmet, never that it is accepted, and only the record's critic accepts a
wording-only row.

## Mid-epic discovery (DRE-2739)
A finding made **while building**, about an epic that is already approved and
already running, does not go back to Intake. It is filed against the epic with
one line of justification, classified by one question — **does the approved plan
still describe what we are doing?**

    python3 scripts/mid_epic.py discovery <EPIC> --kind addition \
      --because "<one line>" --title "…" --body <file>
    python3 scripts/mid_epic.py discovery <EPIC> --kind amendment --because "<one line>"

- **Addition** — the plan holds, there is just more of it (a second call site
  needs the same fix). A sibling card lands in Queued carrying a **verdict**
  and promotes normally. **No new green light**: that decision was already made
  for this epic. Pass `--verdict FLEET` (or another verdict the sweep carries)
  and the card is born with its routing verdict. An addition filed without
  `--verdict` goes to `Planning` for its verdict (DRE-10054): the card is filed,
  then moved there no sooner than 30 seconds after its create, so the relay
  sees the move. If that move fails, discovery prints the card and exits
  non-zero, and the card is in Queued with no routing verdict until a person
  moves it.
- **Amendment** — the plan no longer describes the work (the fix must be split
  and its order reversed). No card is created; the epic goes back to `Planning`
  and is re-green-lit.

Guessing wrong is cheap — the artifact update catches an amendment mislabelled
as an addition. What is NOT cheap is adding the card by hand: a Queued child of
an active epic dispatches an agent within fifteen minutes, so a card added after
the epic's green light **without a verdict is refused promotion** and said so on
the card. Planning's routing verdict is a sign-off the gate accepts as much as
the discovery route's `mid-epic-verdict` (DRE-5900): either one means somebody
read the card, and where the verdict sends it is still the routing gate's call,
so a PARKED card stays put. A card carrying neither is told so once and
sent to `Planning` once for a routing verdict, rather than refused on every
pass; Planning's exit lands it back in Queued carrying one, and it promotes.
The green light is the epic's newest `In Progress` entry, read off the epic's
newest history. The epic's own description carries the growth record —
green-lit at N cards, running M — and names any card that joined without the
plan moving with it. See `architecture/decisions/adr-mid-epic-discovery.md`.

## Body
A clear, **one-PR-scoped** description with its own `## Acceptance criteria`
(checkable `- [ ]` items). Any string shared across sibling cards (schema field,
route, type, env var) is written **identically** in both — that string is a
contract; the planner greps `main` first to confirm the name is free.

## When a card is too big for one run (DRE-2893, DRE-2913)
"One-PR-scoped" above is the rule; these are its tells, and every one of them is
readable **before the card is filed**. Any ONE of them means split.

1. **Contracts between the pieces.** If deliverable B reads what deliverable A
   writes, it is not one card. Strongest tell. DRE-2719 held six such pieces,
   three of which would have edited the same workflow file.
2. **Two languages or two tiers.** DRE-2838 held a backend correctness defect,
   four frontend surfaces and one file's contradictory rule. It was well-bounded
   and still too big — **bounded is not the same as small**.
3. **A criterion counting something never enumerated.** DRE-2837's headline said
   "the nine derivations" and the nine were named nowhere, so an agent had to
   redo the whole sweep before writing a line. The real number was ~73 across 18
   groups.
4. **An unbounded quantifier** — "every surface", "all call sites". DRE-2838's
   "every surface rendering a work state" was 57 mount sites.
5. **Specific is not small.** DRE-2871 was the best-written card of its night —
   eight sites each with a file and a line, what each one asserts it never read,
   and an explicit not-in-this-card section. **Six runs died on it**, the last
   at 151 turns and $17.44. Countable, and still too big: eight sites across a
   backend **and** a frontend, plus a declared rule, plus an AST guard, is
   **four deliverables in two languages** however precisely each is named.
   DRE-2838 taught the same thing from the other direction — an audit had
   already bounded it from 57 sites to five, and it still died twice.
   **Bounded is not small. Specific is not small.** Both are necessary; neither
   is sufficient.
6. **Cut on FILE FOOTPRINT, not only on concern.** DRE-2837 and DRE-2838 were
   both split cleanly on the problem, and every resulting piece edited the same
   console files: three PRs — #2206, #2207, #2213 — passed full review and went
   `DIRTY` within an hour of each other, purely on merge order, with **no defect
   in any of them**. `standards/engineering.md` already required that "Each
   card/agent owns DISJOINT files, and that is checked at PLAN TIME", and
   `briefs/planner.md` already carried the **contention pre-flight** that checks
   it; the rule existed and **was not applied**. Name the files each piece
   touches, and where two share one, wire `blockedBy` rather than letting the
   gate release both.

**What it cost.** DRE-2719, DRE-2847 and DRE-2838 between them burned six dead
runs and roughly $65, and produced zero pull requests. Every split then shipped
within hours, several inside 90 minutes. The agents were never the problem:
DRE-2838's second run reached "2/5 failing tests written" at 151 turns before
the cap took it, and DRE-2847's reached "3/5 implementation green". Those were
capable runs against impossible cards.

### The arithmetic that catches all six tells
The tells are what you notice; this is what you run. Count, **before filing,
with nothing run**:

1. How many **independent deliverables**?
2. How many **languages or tiers**?
3. Is any deliverable a **CONTRACT the others read**?

DRE-2871 scored **4 / 2 / yes** — the unknown-direction rule was a contract its
eight sites all depended on. That is three cards, and it was **visible at filing
time**.

**A card whose pieces read a shared rule splits that rule out FIRST**, and the
siblings are `blockedBy` it, so they cite a declared answer instead of each
inventing one. That is precisely how DRE-2871's sites 6 and 7 came to resolve
the same absence in opposite directions — `alerts._advanced_recently` says
*stalled*, `project_rollups.is_stale` says *healthy*, over the same field, in
the same codebase.

**A split is not a one-time act: run the arithmetic on every replacement card,
not only on the original.** DRE-2871 was itself one third of an earlier split of
DRE-2837, and was still too big.

### A turn-cap death is read before it is retried (DRE-4366)
The first death is **read**, not retried blind. When a run hits the turn
ceiling — 400 turns for every run since DRE-4361, so there is no higher rung to
raise it to — the pipeline looks at how far that run got, the furthest
`⏳ n/5` marker it posted, and acts on the reading (`decide` in
`scripts/dead_run.py`):

- **Past implementation green** (`⏳ 3/5` or later) — budget, not size: the
  work was finished and the run was not. The pipeline requeues the card once,
  at the same budget (counted by the `turn-exhaustion-requeue` tag; the cap is
  in `scripts/dead_run.py`), and the retry resumes the dead run's own branch
  once DRE-4368 lands. If that run also dies past implementation green, the
  card parks in `Queued` with the `needs-human` label — the next section.
- **Before implementation green, or no marker at all** — size, not budget:
  another run at the same ceiling buys more of the same. **Nothing is
  retried, at any count.** The card goes to `Planning` with no label and
  nothing parked, under a receipt that opens
  `✂️ turn-exhaustion-requeue → Planning:`, names the marker the run stopped
  at, lists that run's progress markers, and carries the agent's hand-back
  when it wrote one before it died. **That receipt is the signal to split**,
  not a queue position.

There is **no third attempt**, and nothing starts one for you: two turn-cap
deaths on one card are the most it ever gets. Every one of those receipts
carries `turn-exhaustion-requeue` on its first line — so does the record of a
run the job timeout then killed, of a park Linear refused to write, and of a
death that also took the agent's escalation or blocker exit — so the count and
the split ledger see every death, which they did not before. The reconcile sweep
skips a held card entirely — no requeue, no nudge, no dispatch — and since
DRE-2954 the medic asks the same question before its one automatic retry, of a
card just sent to `Planning` as much as of a parked one, so the medic and the
sweep never re-run a held card's build, fix, plan or review run on their own.
Bookkeeping is the exception (Stage 2 #23, DRE-5620/5622): a held card's
Linear Sync run, and its Merge Gate run, are retried by the medic, and limit
recovery re-runs a held card's `sync` stage. Linear Sync starts no agent. The
gate merges only on critic APPROVE and green CI (in a `prelaunch` repo on
green CI unless the review found a serious fault, often reviewed after:
`standards/release-stage.md`), and the CEO decided on
2026-10-02 that `needs-human` does not block merging (the gate never read
that label). **One path does start agent work on a held card:** on a
conflicted pull request the gate's conflict arm dispatches Agent Fix in
conflict mode, and Agent Fix clears `needs-human` when it starts. The gate's
own wakes (CI completion, the critic's comment) already did that before this
exception, so a retried gate run only replays what the dead run would have
done. Holding the bookkeeping back is what left merged cards open.

"Nothing retries it" was an aspiration for one day: on 2026-09-01 the medic
re-ran DRE-2937's first dead run sixty seconds after the turn cap parked the
card, and a third ~$16 build was running on a card the pipeline had just
called unbuildable until an operator killed it by hand. The medic now reads
the card before retrying, and refuses a turn-cap death outright — that is a
budget ceiling, not a flake, and the same run re-run hits the same wall.

### …and a park says BUDGET, not size (DRE-3097)
A park only ever follows two deaths that both got past implementation green,
so its receipt reads **budget, not size: the work finishes but the run does
not** — and it never calls that card a split. Splitting it is the move that
already failed — DRE-3088's third death, at $17.53, came *after* it had been
cut down to XS (two edits inside two existing steps of `plan.yml` plus tests),
because the cost was the ~1,850-line file the agent had to keep re-reading,
not the size of the change. The budget a run had is printed in its
`🧠 model-attempt` receipt as `turns=400`. A card can still carry a
`turns:<n>` label — a rung from the reviewed set in `config/turn-budgets.json`
— but since DRE-4361 only to ask for LESS than the default, so there is no
label that raises it. A person reads what the two runs left behind and decides
how the card gets finished.

When the receipt is the replan above, split: the run did not get far enough
for a ceiling to be the reading, and more turns buys more of the same.

### How to split
- **Cut on independence, not size.** Each piece must be shippable and reviewable
  alone, and each new card names the sibling it does NOT depend on.
- **Read the hand-back first if there is one.** DRE-2719's two agents both wrote
  the split and agreed; DRE-2847's and DRE-2838's died before writing one, so
  those had to be derived from the code — slower and less reliable.
- **Cancel the original, never Done.** No code shipped, and `Canceled` clears
  the blocker without claiming delivery.

## A pre-launch project builds in batches (DRE-10828)
The CEO decided this on 2026-12-14, under `group-prs`: "I don't think we need to
be as granular as one code, one card = one PR. Definitely not in the pre-launch
phase." He then agreed to "group and freeze". Both rules apply only to a repo
whose effective stage is `prelaunch`. A repo marked `live`, or with no mark,
reads every other section of this standard exactly as before. This is the one
full statement of the rule; `standards/engineering.md` carries its short form
for the roles that do not read this standard.

**How to read the stage.** By `standards/release-stage.md` (DRE-10716), and
only by it. That standard owns the effective-stage rule, and this section does
not restate it.

**What a batch is.** The work one planning pass groups for one lane, where a
lane is one repo and one build role: the card's `repo:` label and its `agent:`
label. In a `prelaunch` project, "one-PR-scoped" in `## Body` reads "one pull
request per lane per batch". A batch is one card that holds more than one
ruling (a requirement that could have been filed as a card of its own) or
carries a `Batch closes:` line. It is a one-off when it is one lane's work, not
an epic. Every other card in a `prelaunch` repo is an ordinary card: the batch
rules below, the size limit included, do not change how it is planned, built or
reviewed.

**Its size limit, for a batch only.** The size limit binds only a batch: a card
holding one ruling and no Batch closes: line is built and reviewed as it is
today, whatever its size.
Such a card is never handed back for its size by this rule. The critic still
refuses any pull request past its refusal line. A batch stays within the critic's
refusal line: at most `pr_size_strategy.OVERSIZED_FILES` files and
`pr_size_strategy.OVERSIZED_LINES` changed lines (as of writing, 200 files and
20,000 changed lines — the constants are the rule, not these numbers), counted
as the critic counts them. Past that line the critic refuses the pull request,
so work that would go over the refusal line is two batches. The CEO set this on
2026-12-22 at 4:26 PM PT, under `group-size`. Asked "May a grouped push go up to
200 files and 20,000 lines for apps that aren't live yet?", he answered: "Yes,
the bigger size, and split any push the reviewer couldn't finish".

**A batch the critic could not finish.** Well under the refusal line the critic
already runs its `large` strategy: it reviews from the changed-file list, file
by file, until its turn budget runs out, and names the files it did not review.
A batch closes several cards, and in a `prelaunch` repo the review is how anyone
learns a closed card was not delivered (`briefs/critic.md`, "A pre-launch pull
request"), so the files the critic did not reach are owed a review. When the
critic's review of a batch names files it did not review, that batch is split
and reviewed again. The session or agent that opened the pull request splits it,
and splits again if a review of a part still names an unread file. When the
batch has already merged, its unread files get a review of their own instead,
on a card that names the pull request and every unread file. After a
`REQUEST_CHANGES` that is the findings card `scripts/review_follow_up.py` files,
which carries the critic's list. After an `APPROVE` no script files one yet, so
the Program Manager session reads the review and files it. Each of those files
is read against the criteria of the cards the batch closed, and anything wrong
is fixed in a new pull request. The merge has already closed the batch's cards,
so until those files are read a card can read Done with its work unreviewed.

A batch also still fits one build run. The size tells in
`## When a card is too big for one run` still apply to the batch as a whole,
and the number of rulings in it is not one of them.

**The batch line.** A batch card that absorbs other cards already filed names
them on one `Batch closes:` line, and the builder copies that line into the
pull request's body. The line's contract, as `scripts/batch_cards.py` declares
it: one line opening with `Batch closes:` (bold or not, optionally in a list
item, outside fenced code), followed only by card ids `DRE-<n>` separated by
commas or spaces, at most 12, one such line per body —
`**Batch closes:** DRE-101, DRE-102`. `scripts/batch_cards.py` is its one
reader (`parse(text) -> BatchLine(ids, problem)`), and
`python3 scripts/batch_cards.py check --body-file <path>` checks it. In a
`prelaunch` repo the merge closes every card the line names, through the same
`card-done` guards the branch's own card passes. In a `live` or unmarked repo
the line closes nothing.

While that pull request is open, and after it merges, the sweep doesn't build a
card its line names: the card waits in Queued under one
`🧾 promotion-wait: in-joined-pull` comment (DRE-13580). A pull request that
closes without merging ends the wait, and so does taking the card off the line.

Absorb only cards still in Intake.
Absorb only a card that carries the batch card's repo: label.
An Intake card with no `repo:` label, which is common (the groomer lists such
cards as "(no repo label)"), is given the batch card's `repo:` label first
(`linear_ops.py add-label`), and only then named on the line. A card labeled
for another repo is not absorbed. The reason: the closer, the groomer's
`rides-in-batch` rule and the Urgent fast path's hold each match a named card
by its `repo:` label, so an unlabeled card on the line would be closed by none
of them, held by none of them, and proposed, planned and built a second time.

Why Intake only: a card in Planning is classified and routed to Queued by the
planning run with nothing holding it, and a card already Queued or building
would be built twice. Two automatic moves carry a card out of Intake, and in a
`prelaunch` repo both leave an absorbed card where it is. The groomer keeps it
off the Planning list for as long as its batch card is open, whatever lane the
batch card waits in — Intake, Queued, Green Light, Hand-work, Triage, Planning,
building or in review — because it reads the batch line of every open card
(`rides-in-batch`, DRE-10833). The sweep's Urgent fast path leaves it in Intake
(DRE-10831). The fast path's hold reads the batch line itself and no repo's
stage, so it holds the card whichever repo's sweep meets it, and in a `live`
repo a held card simply goes through the groomer. The one move nothing checks
is a person moving an absorbed card to Planning by hand. Do not. If an
absorbed card must be built on its own, take it off the batch line first.

**The freeze.** Until the first version ships, a follow-up is built only when a
first-version flow needs it. What a first-version flow is, and which findings
it needs, is stated once, in `standards/engineering.md`'s section "A pre-launch
project: one pull request per batch", because the critic and the fix agent read
that standard and not this one. Any other follow-up is filed with the
`polish-list` label: the project's polish list. Who files into it: the review
follow-up writer, `scripts/review_follow_up.py`, puts the findings the critic
sorted under its Polish heading on a card wearing the label (DRE-10842), and an
agent or person filing a follow-up by hand applies the label the same way.
While the project's stage is `prelaunch`, the sweep does not promote a card
wearing it (DRE-10831) and the groomer does not propose one (DRE-10833). It
moves again when the project is marked `live`, or when a person removes the
label. The sweep's Urgent fast path never moves a card wearing it, in any stage
(DRE-10831), because
whichever repo's sweep meets the card cannot always read that card's project's
stage. So raising a polish card to Urgent does nothing until a person removes
the label, and in a `live` project the groomer still proposes it.
`scripts/polish_list.py` will be the one reader of the label, shared by the
sweep and the groomer (DRE-10831).

## An acceptance criterion the card cannot satisfy before merge (DRE-3075)

Some criteria can only be met by watching the change work in production, and
production is downstream of the merge. DRE-3075 asked for two observations of
concurrent Actions runs against real `push`/`pull_request` events — which cannot
happen until the workflow config under review is the one live on `main`. **The
card asked to watch the fix working before it was in a position to work.**

Everyone downstream then behaved correctly and it still deadlocked. The build
agent met the one provable criterion and said so plainly in the PR body ("not
provable before merge"). The critic blocked on unmet criteria, which is its job.
The fix agent could do nothing — there was no code to change — and burned four
dispatches establishing that. PR #252 sat `CONFLICTING` for eleven hours until an
operator decision moved it. **Nobody was wrong; the card was**, and the cost
landed on the human, which is the opposite of what planning is for.

**The tell, readable before the card is filed.** A criterion whose verb is
*observed*, *watched*, *seen in production* — or that names a run id, a deploy,
a live account, a tag move that does not exist yet. If satisfying it requires the
change to already be merged, **it cannot gate the merge**.

**Inside an epic, the observation goes on the epic's `PROOF:` card (DRE-9734).**
The build card keeps the criteria a reviewer can check against the diff, and
the observation is written as a criterion on the epic's `PROOF:` card, which
the proof run observes after the release. Inside an epic it is never filed as
a `needs-human` card: the rule for a card for a person, above, refuses one
with none of the three declared lines, and it has no exemption for this card.

**A one-off card is written as two cards from the start.** A one-off card has
no PROOF card to carry the observation, so for a one-off card only the build
card keeps the criteria a reviewer can check against the diff, and the
observation goes to a follow-up card carrying `needs-human` and `no-code`,
blocked by the build card and named from it, under `deferred: <surface> —
<reason>` — the shape `standards/design-parity.md` already sanctions for a gap
that is deliberate rather than forgotten.

**Why a note in the PR is not enough.** `linear-sync` closes the build card on
the merge event, so a criterion deferred in prose is owed by nobody the moment
the PR lands. That is the propose-gate shape (DRE-1980), which ran dead for six
weeks because it was everyone's assumption and nobody's card.

## A card that takes a mechanism away names its replacement (DRE-9725)

A card that removes or switches off a working mechanism says what does its job
afterwards, and it is not built ahead of that replacement. It carries one line
opening `**Replaced by:**`, on its own line, outside fenced code, at most once,
in one of two forms:

```
**Replaced by:** DRE-123, DRE-456
**Replaced by:** nothing — <why nothing needs to>
```

The line is read as a `**Blocked by:**` line is (`scripts/blocker_prose.py`):
it may sit in a list item, a quote or a heading, bold or not, and a card may
be named as a Linear mention link — its label counts, never its link's slug.
Prose beside the ids is allowed, and an id in it is named too. A sentence that
mentions a replacement mid-line is not the line.

**Why.** DRE-9417 removed the Operator Agent's hourly schedule on 2026-11-30.
Its body named "the machine-steps design that replaces it", and no card for
that design existed until 2026-12-07. In between nothing worked the Hand-work
lane: on 2026-12-07 the fleet read 0 cards building with 38 of 67 Queued cards
behind Hand-work steps. DRE-9417 was a one-off and passed its critic, because
nothing asked.

**What is checked.** The trigger is the card's TITLE, never its body: one of
the whole phrases `scripts/plan_replacement.py` lists, read after the
`<repo>: ` prefix — each phrase names the real card title it was read from. A
`PROOF:` title and an epic are not read. For a card the trigger matches, the
first critic refuses a missing line, a second line, or a line in neither form,
quoting the title phrase and the two forms. Each card the line names must be
Done, or a `blockedBy` relation of this card, so the sweep's promotion gate
holds it in Queued until the replacement is Done; a named card that is neither
is refused naming both fixes — add the relation, or wait — and one that is
Canceled, Duplicate or cannot be read is refused, because an unread
replacement is never a pass. When the card's own relations were not read to
the end, a named open card the page read does not show blocking it is unknown
rather than absent: it passes, and the note says so — nothing is refused on
half a page. A one-off is refused by
`plan_critic.one_off_precheck` and goes to the planner's rewrite; an epic
child is a `replacement:` line in the first critic's structural file, so the
round is a `SEND_BACK`. In the offline `--card-file` mode only the line's form
is checked, and the note says the states were not read.

**What stays guidance.** `nothing — <reason>` with a reason passes the
mechanical check, and the critic's charter asks whether the reason is true. A
removal the title words differently, or that is a side effect of a card titled
for something else, is the critic's to raise, and nothing mechanical catches
it — so write the line whenever a card takes a mechanism away, whatever its
title says. The rule holds a removal behind its replacement; it does not file
the replacement. It over-reads too: a title such as "a stale label is removed
from a closed card" matches and pays one line, `**Replaced by:** nothing —
<reason>`.

## When a plan is two epics — the observation-gated seam (DRE-3244)

The section above is one criterion a card cannot satisfy before merge. This is
the same fault a whole plan wide: **a plan whose later cards depend on
OBSERVING its earlier cards live is not one epic but two.** The plan is split
into child epics under the original, which stays as the parent that rolls them
up — the first child ends at the observation, the second is filed at the same
gate, blocked on the first, and planned in detail only when the first is Done.
For the sweep that returns the second to Planning, a first part that is built
out, with only its proof left open, counts as Done (DRE-7831). The CEO decided
on 2026-10-13 that an open proof never holds back the next part, so the second
is planned against what the first built, and its planner reads the proof's
record as it stands.

The tells below are readable before the plan is written, in the same grammar as
the size tells above. Any ONE of them means the plan is cut at a seam.

1. **A clean-days or clean-releases criterion.** A card whose acceptance
   criterion is a number of clean days or clean releases before something else
   may happen. DRE-3218 asked for "after seven clean console days" — nothing in
   the plan below it can be planned, let alone built, until those seven days
   have been watched, and no plan survives being written seven days early.
2. **An operator card in the middle of the chain.** An `[OPERATOR]` card — a
   supervised release, a grant applied by hand, a switch flipped — that build
   cards wait on. DRE-3166 was one, and DRE-3215 and DRE-3217 were blocked on
   it: everything downstream of a human act is downstream of when that human
   acts, which is not a date the plan knows.
3. **A second surface or repo that joins "after the first is proven".** Portico,
   the relay, the website "after a week of clean console releases". The second
   surface's cards are written against a mechanism whose real shape is whatever
   the first surface turns out to need, so writing them early is writing them
   twice.
4. **More than about eight build cards under one parent.** With a proof card
   that lists all of them as blockers: DRE-3164 had thirteen build cards and one
   proof naming every one. A proof blocked on everything is a proof that runs
   once, at the end, against a plan nobody has been able to check since it was
   approved.

### The worked example — DRE-3164

**A — the engine and its first rider:** DRE-3167, DRE-3165, DRE-3210, DRE-3211,
DRE-3166, plus a PROOF of the first supervised console release. That epic ends
at an observation: a release, watched, by a person.

**B — the fleet:** DRE-3212, DRE-3216, DRE-3213, DRE-3238, DRE-3214, DRE-3215,
DRE-3217, DRE-3218, plus the fleet proof. Blocked on A, and planned only when
A is Done, or built out with only its proof left open (DRE-7831).

(As planned in August each half also carried a demo card. Both were cancelled
on 2026-09-12 with the other 23; the shape above is the one to copy.)

**What it cost as one epic.** A collision with DRE-3060 at the second critic. A
plan drifting out of date against its own children over twenty hours, because
the cards were written before the thing they describe existed. And a critic that
could not finish reading fifteen cards at the old ceiling — the plan was too
long to be reviewed in one pass, which means nobody read all of it.

**The split as it landed on the board.** DRE-3164 kept seven cards. DRE-3245
took eight, blocked on it, sitting in the queue until part 1 is Done. Since
DRE-7831 the second part would leave the queue once part 1 is built out, with
only its proof left open.

### What the planner files instead

Child epics under the parent, not one epic. The original epic stays where it is
and becomes the parent, and the plan is split into child epics under it. The
shape the classifier stamps for this is `roll-up`.

- **Each child is an epic of its own.** A native Linear sub-issue of the
  parent, titled `[EPIC] <slug>: …`, carrying `agent:planner`, with a short
  statement of its slice. The order between children is `blockedBy` relations:
  the first child ends at the observation, and the second is filed at the same
  time, blocked on the first, and planned in detail only when the first is
  Done, or built out with only its proof left open (DRE-7831) — so its plan is
  written against the thing that exists rather than the thing that was
  imagined.
- **Each child is planned and green-lit on its own**, like any epic: its own
  cards, its own proof card, its own trip past both critics to the CEO.
- **The parent is never approved for building and never builds anything.** It
  holds the children and rolls them up, and it closes when every child is Done.
- **Nesting is allowed.** An epic whose children are epics is a roll-up, and a
  child can be one in turn.

The parent's plan for a seam is short: its children in order, and the detail
belongs in each child's own artifact, written when its turn comes.

**When the epic behind a blocker moves (DRE-6407).** Two rules, one per moment.
An epic still waiting to be planned is not held by a proof (DRE-7831): the
sweep returns it to Planning once each blocker is Done, or is an In Progress
epic that is built out, or is a PROOF card whose epic is Done or built out —
the planner can still read the blocker's proof record when it plans. It is not
held by a proof or by a built-out epic, except a blocker the planner named as
the reason it could not plan, which holds it until Done (DRE-10018). Any other
blocker still `waits for Done`, and the sweep's `epic-gate:` line says
`released at build-done`, or that a proof of a built-out epic was `released`,
or why the blocker still holds. An epic the CEO has already approved,
its cards written, is `released at build-done`: once its blocker has no
buildable card left (`epic_cap.buildable()` — open, not an epic, not a proof,
not marked for a person) and no open child epic, even with the blocker's proof
still open. A relation from an EPIC to a PROOF card does not hold the epic's
cards once the proved epic is built; a card that must wait for a proof carries
the relation itself (DRE-9284). Card-level `blockedBy` relations are still read, so a card that
really needs an earlier card waits for it; a blocker with work left is `not
built out` and holds. The sweep's `epic-gate:` line names the rule. A card
blocked by an approved epic is released at build-done the same way (DRE-7774):
an In Progress epic on a card's own `blockedBy` relation counts as met once it
is built out, its proof still open, and the sweep's `promotion:` line says
`released at build-done` — or `not built out` with the reason when it holds. A
blocker that is not an epic, or an epic not yet In Progress, holds the card
as before. An open proof never holds back the next work once the build it
proves is done.

**The pre-approval critic treats a seam inside one epic as a mechanical
send-back**, in exactly these words:

    {waiting}: wait on observing {observation} live — that is a child epic under this one, not a later step.

`{waiting}` is the cards past the seam and `{observation}` is the card somebody
has to watch run. It is mechanical because it is readable off the cards, not a
judgement about ambition.

**A seam is NOT the DRE-3075 case.** That one is a single acceptance criterion
that cannot be proved before merge, and the remedy is two CARDS. This is the
epic-level analogue: a whole half of a plan that cannot be written, let alone
proved, before the other half runs, and the remedy is two child EPICS under a
parent. Same fault, different unit — and applying the card remedy to the epic
case leaves twelve cards nobody can plan.

## Dead — do not use
The 8-section XML tags, `**Size:**`, and `scripts/orch/v4` references — v1
conventions the cloud pipeline ignores.
