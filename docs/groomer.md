# The groomer — one batch at a time, and you approve it

`scripts/groomer.py`, run by `.github/workflows/self-groomer.yml` — on demand,
on the CEO's Approve, and every morning at 06:00 PT (see the cadence below).
DRE-2683.

The critic answers whether one card can be built. Planning answers whether one
card is still wanted. Both read a single card, and **a batch is not a list of
individually-good cards** — the facts that decide a batch only exist *between*
cards: two cards editing one file, eleven children of one epic that belong in
one cycle, a repo that waits two months because another repo goes first.

The groomer is the reader that sees the set. It proposes; the CEO approves;
only then does anything leave Intake — except a card raised to Urgent after the
fast path shipped, which the sweep moves straight to Planning (DRE-4150, point
2 of the CEO's signed answer of 2026-09-17).

## What one run does

1. **Reads the whole lane**, paginated. Page one is not the population — the
   sweep's `issues(first: 100)` with no cursor made its world the first 100 rows
   of a 226-card Backlog, and which rows it never saw was decided by Linear's
   default ordering (DRE-2681). Completeness is asserted: every card in the
   population comes out carrying exactly one outcome.
2. **Groups into units.** An epic and its children are one unit, because
   classifying eleven children of one Forms epic in three separate batches
   spreads one deliverable across three cycles for no reason. The epic, not the
   card, is the atom of cycle assignment: the unit is the atom for order and
   cycle assignment. Readiness is read per card, though (DRE-6665, below), and
   a child's readiness follows its epic's state — a child whose epic has not
   started is Not ready — so a unit leaves Intake epic first and its children
   follow once the epic is In Progress.
3. **Finds the collisions.** Two cards citing the same file become an explicit
   order between those two cards, reported with the file that caused it.
4. **Sequences.** Urgent, then High, then everything else newest first —
   subject to those constraints, deterministically. The rules are below.
5. **Assigns cycles**, using Linear's own primitive.
6. **Reads once, ranked.** One model call over the whole population and the
   context pack — what is in flight, what merged, what closed — asking the one
   question the cards cannot answer between them: given what we are already
   doing, does this card belong in the next batch? Since DRE-4725 the read
   decides neither the batch's membership nor its order: it gives every card
   its reason, and the one card it takes out of the batch is one it declined
   to place.
   `--no-judgement` makes no call at all and is exactly the groomer that ran
   before DRE-3150.
7. **Proposes**, in plain English, as **two lists** (DRE-4727): the
   **Planning** list and its order with the **why** on every row, and the
   **Cancel** list — the cards on offer that no longer apply, wherever they
   stand — with a one-line **reason** and its proof on every row. Since
   DRE-7973 (epic DRE-6648) the Cancel list is drawn from the whole lane and
   holds no Planning slot, so the Planning list is up to twenty cards on its
   own; DRE-4727 drew both lists from the same twenty. Then what is deferred
   and what brings each one back, what could not be ranked at all, and which
   repos are waiting and roughly how long.
8. **Checks before it posts** (DRE-4966). Every card on both lists, up to ten
   behind them and — swept since DRE-7973 — every other card on offer, is
   read against its own comments, merged pull requests and other cards that
   name it. A card already done or superseded moves to the Cancel list with
   that evidence as the reason, and a Cancel whose replacement is not real
   goes back to the Planning list. No model call. The id is computed after,
   so the approval covers the checked lists. Below.
9. **Posts, in its own job** (DRE-4971, wired by DRE-4972). The run is
   compute, verify, then post — three jobs in `groomer.yml`, with the
   lookups between the first two since DRE-5429:
   - **`groom`** runs `propose --card DRE-N --out proposal.json`, which
     computes the proposal, reads the card's thread and posts nothing, then
     `groom_verify_agent.py targets`, which reads each Planning and spare
     card's text — this job holds the Linear key — and writes the matrix.
     `targets` is handed the read door's four settings (DRE-7242), so its
     problem search and its newer-cards lookup ask the door before Linear.
     `propose` is handed all four too (DRE-9313; until then every one but
     `BUREAU_READ`, DRE-7821): its in-flight epics, readiness light read,
     verify target read and hold states ask the door before Linear
     (`door_reads`), and the console's record of groom decisions
     (`bureau_read.groom_removals()`) is asked whatever the mode says. No
     groom step names a `BUREAU_READ_CARD_MAX_AGE`, so `linear_ops`' own
     card reads stay on Linear. A stub that grants no `id-token: write` mints
     no token for the door: each door read falls back to Linear under its
     `read-fallback:` line, and the groom-decisions read is `ReadUnknown`
     `no-token`. The step before it runs
     the door's identity check (`bureau_read.py check-ref`), as
     `reconcile.yml` does: a `pipeline_ref` other than the ref the stub
     called refuses the run.
   - **`lookup`** (DRE-5429) runs between them, one leg per owner in the
     roster, each on that owner's own App token: an installation token sees
     one installation, and the fleet spans three owners. Each leg runs
     `groom_lookups.py owner` and uploads `groom-lookups-<owner>`; it holds
     no Linear key and no model credential, and a leg whose token could not
     be minted still uploads a document naming its owner unread. A dead leg
     does not stop `verify`.
   - **`routing`** (DRE-7242) runs beside `lookup`, never after it, on the
     same owner matrix: each leg mints a token holding `actions: read` alone,
     runs `groom_routing.py owner` and uploads `groom-routing-<owner>`. An
     installation that refuses `actions: read` costs only the routing facts:
     the leg still uploads a document naming its owner unread. `verify` folds
     the documents with `groom_routing.py fold` right after the lookups' fold,
     so every row carries the `routing` block before `prepare`, and a dead
     leg does not stop `verify`.
   - **`verify`** is that matrix: one read-only agent per card, reading the
     card's repo on its default branch under `target/` with a token that can
     only read that one repo, and holding no Linear key at all. When the
     card's repo is not bureau-pipeline, the leg also checks out
     bureau-pipeline at `main` under `pipeline/` with the job's own read
     token (DRE-8028), since the code behind a card about the pipeline's own
     scripts lives there; a code item naming a line in it carries
     `"repo": "bureau-pipeline"`, counts as a line under `target/` does, and
     reads `bureau-pipeline:<file>:<line> — <quote>` on the page. A failed
     second checkout leaves the agent on `target/` alone. Each agent
     asks whether the card's problem can still be seen in that code — not
     whether the card's own fix merged — and answers `still-needed`,
     `partly-solved`, `done-elsewhere`, `obsolete`, `not-worth-it` or
     `unverified` (DRE-5304). Every answer but `unverified` needs one
     anchored proof item, or it is recorded `unverified` with the reason
     `no proof` (DRE-7240): a `file:line` from the code, a Done card with
     its merged pull request from the row's `matched_work`, or a fact from
     the row's `routing` — the last two counted only when the runner itself
     handed them to the agent, and each shown on the page by the runner's
     own `fact` line, and one the runner did not confirm left out of the
     proof. A Cancel of a card with children, in any state,
     counts only a Done card not under it or a routing fact, never a
     `file:line` quote, else it is `unverified` with `proof belongs to a
     child`; after that, a Cancel of a card labeled `no-code` counts only a
     Done `no-code` card with its merged pull request — a merged pull
     request from any other card, a routing fact and a `file:line` quote
     show the code landed, not that the operator work was done — else it is
     `unverified` with `a no-code card needs a Done no-code card`
     (DRE-7485), and the matched card's line in the agent's input ends
     `no-code` when it carries the label; a Cancel counting a pull request that did part of the card,
     even beside other proof, is recorded `partly-solved` with `adjusted:
     partial pull request`; and
     each verdict carries `rested_on`, what it rested on.
     `done-elsewhere`, `obsolete` and `not-worth-it`
     put the card on the Cancel list; `partly-solved` puts a Planning card on
     the Rewrite first list, with the agent's drafted body, and `unverified`
     takes a Planning card out of the batch and leaves it in Intake (DRE-6666).
     `excluded` is the runner's word, never the agent's. A
     card whose repo is not in `config/repo-map.json` is `excluded`, naming
     the slug (DRE-5746), and on its leg no code is read and no model is
     called. A leg that dies is `unverified`, never `still-needed`, and one
     dead leg never cancels the others. Each leg's `groom-verdict-<card>`
     artifact keeps `verify-targets.json`, as the leg held it after both
     folds, beside `verdict.json` (DRE-7242) — the only copy that holds the
     `routing` block and the read pull requests under `matched_work`.
     `apply` reads only the files named `verdict.json`.
   - **`post`** writes the verdicts onto the record
     (`groom_verify_agent.py apply`) and runs
     `post --card DRE-N --proposal proposal-verified.json`, which posts it —
     so nothing reaches the card until the matrix has finished. A failed
     verify job does not stop the post; its cards are `unverified`, and so
     not in the batch. After the proposal, `post` puts the drafted rewrite
     of each Rewrite first card on that card, once per body (DRE-6666).
     `post` is handed the read door's four settings, and no other command in
     its step is (DRE-9313): each Rewrite first card's description is read
     off the door before Linear.

   On a drain only `groom` runs, exactly as before.

   **A replay** (DRE-7242) is a hand dispatch with `replay` set to a stored
   proposal's path inside the pipeline checkout. The `groom` job runs
   `groom_replay.py base` over it instead of `propose`, and the lookups,
   routing and verify run as on any morning, over today's code and today's
   proof rules. The `post` job posts to no card, whatever `card` says, and
   writes no model-attempt receipt: it prints the page to the log and the
   step summary, then `groom_replay.py report`'s one `groom-replay:` line per
   card. A `drain` with `replay` set refuses before any write. The scheduled
   morning never sets it. A replay's `groom` and `post` jobs queue in
   concurrency groups of their own run, so a replay never displaces the
   morning's run in `groomer` or `groomer-post`, nor the morning a replay
   (DRE-7974).

   **The replay gate** (DRE-7974), `.github/workflows/groom-replay-gate.yml`,
   runs on every pull request. Its `reach` job runs `groom_replay_gate.py
   reach` over the pull request's base and head. When the change touches the
   verify step and `gate-set.json` holds cards, `replay` calls this repo's
   own `groomer.yml` with `replay` set to the gate set and `pipeline_ref` the
   pull request's merge ref, and `judge` runs `groom_replay_gate.py judge`
   over the verified proposal. A case steady on `main` — passing two Sundays
   in a row (DRE-9503, [groom-week.md](groom-week.md)) — that fails on the
   change turns `judge` red, so the merge gate holds the pull request. The
   gate fails closed (DRE-8741): a case steady on `main` that the
   replay did not check — its verify record `unverified`, as a leg whose agent
   step crashed writes it, or `excluded`, or missing — turns `judge` red
   too, naming the case and the reason, and so does a run that checked no
   case. The verify leg makes its workspace root a git repository before the
   agent step, because on a pull request the agent action's startup reads
   git there and died without one (gate run 41370789518). Every
   other pull request gets a green `reach` and two skipped jobs, and so does a
   Dependabot-triggered run, whatever it touches (DRE-9533): it gets GitHub's
   empty Dependabot secrets store, so the replay cannot get the Linear key
   `groomer.yml` requires. That skip is for the missing credentials, not for
   a missing risk. The store is keyed to the triggering actor, so another
   actor's push to a `dependabot/` head holds the secrets and is replayed as
   usual. The read door
   refuses a pull request's token, so the gate's problem search is Linear's,
   and each `judge` line says `search=linear`.

   **The replay cases** (DRE-7971) are the stored proposals a replay is
   meant for. `scripts/groom_replay_cases.py build` reads every decision a
   person recorded about a card on a proposal — the console's record and the
   markers on every standing card's thread, uncollapsed
   (`groom_memory.all_decisions`) — and keeps one case per proposal and card
   a person removed with a reason in
   `tests/fixtures/groom-replay-cases/cases.json`: a Planning card taken off
   is `off-planning`, a Cancel card kept is `off-cancel`. It writes
   `replay-set.json` beside it, every case card, and `gate-set.json`, only
   the cards of cases steady on `main`, at most 50. A case is never
   dropped, and its `main` block is written only by the replay gate. One
   seed case, DRE-7239, ships so the set is never empty.

   The page carries a
   `## Verified against main` section after the Cancel list, and its
   `Verify step:` line is the verify total — cards, dollars and wall clock —
   so the verify total is on the proposal page, never in a separate comment.
   Below, under the approval gate.

## The one ranked read

Between steps 1 and 4 the run makes **one model call** over the whole census
(`scripts/groom_judgement.py`, DRE-3150). The rules above are all facts about
the *cards*; the call asks the one question they cannot answer — given what we
are already doing, does this card belong in the next batch — and it asks it
once, for the whole population, because a per-card read structurally cannot see
the set.

The switch is the workflow's `judgement` input, `on` by default. Anything else
passes `--no-judgement` and sequences by the rules alone, which is the
pre-DRE-3150 groomer byte-for-byte — so the two readings can be compared on one
population.

Since DRE-3153 the workflow that runs the groomer actually holds the
credential: `groomer.yml` declares `ANTHROPIC_API_KEY` and
`CLAUDE_CODE_OAUTH_TOKEN` and hands the Groom step whichever one
`CLAUDE_AUTH_MODE` selects, exactly the way `plan.yml`'s classify step does. A
reusable workflow sees only the secrets it declares, so `secrets: inherit` on
the stub was never enough on its own. The `drain` branch is handed neither: it
reads an approval and moves cards, and it does not judge.

After a judged `propose` that had a card, the run posts one line to that card —
the same `🧠 model-attempt:` marker the planning classifier posts, naming the
model that answered, the call count, the output budget the call was sized with
and whether the answer was cut short. It is composed by
`scripts/groomer_receipt.py` over `proposal.json` and printed into the step
summary as well. Not on a `dry_run`: that switch means no marker of any kind on
the card (DRE-3712), so the step is skipped and the receipt is neither posted
nor composed. What the run cost is still in `proposal.json`, which the run
keeps as an artifact either way, and what the verify step cost is on the page
itself: the `Verify step:` line under `## Verified against main` carries its
card count, dollars and wall clock, read off the record's `verify` block —
`groomer_receipt.py` reads only the ranked read's own block and is unchanged
(DRE-4971).

## The order, applied top to bottom

CEO decision, 2026-09-26 (DRE-4965): **"He should look at the cards that are
the most recent and go back from there so that he can find the ones we really
need to get done."** It reverses the order of DRE-4725, which had worked the
pile oldest first since the CEO's decision on DRE-4669 (DRE-4725, 2026-09-23).

Only the order changed. DRE-4725 also removed DRE-3096's 14-day window —
measured on 2026-09-23 it had left 74 of the 117 Intake cards older than 14
days out of every batch, out of 254 in the lane, the oldest 83 days old, and
nothing would ever have brought them back — and the window stays gone: no card
is left out of the batch for its age.

1. **Urgent first, every repo.** Linear priority `Urgent` opens the batch,
   newest created first among them. This is the production-issue lane: a card
   raised while debugging goes ahead of everything.
2. **High next**, newest first. Otherwise High means nothing.

   **An Urgent or High priority older than 21 days that nobody re-confirmed
   is ranked as Medium** (DRE-5307). The priority dates from the newest
   history entry that set it, or from the card's creation when none did.
   Cards marked Urgent in August — DRE-2702, DRE-2563, DRE-2564, DRE-3681,
   DRE-3530, 37 to 40 days old on 2026-09-29 — had opened every batch ahead
   of that week's work. The page lists each one under **Priorities re-ranked
   as Medium**: `DRE-N — Urgent set on YYYY-MM-DD, 38 days ago, not
   re-confirmed — ranked as Medium`.

   To re-confirm a priority, set it again in Linear, or comment on the card
   with a first line that opens with `priority-confirmed` (any case, an emoji
   before it is fine). Either one restarts the 21 days. A confirmation counts
   only from a person's own Linear account, or from the CEO through the
   console, whose signed answer is checked (`scripts/spoken_thread.py`).
   Nothing else counts: not a comment the pipeline's own key wrote without
   that signature, not an integration, and not an answer whose signature was
   refused. A console answer opening with `priority-confirmed` whose
   signature could not be checked — the console's key could not be fetched,
   so the check never ran — neither counts nor demotes: the card keeps its
   priority and is named under the line below, `a console confirmation could
   not be checked`.

   **Only Urgent or High cards older than 21 days are read**, the oldest read
   first, at most 40 a morning (`MAX_READS` in `scripts/groom_priority.py`),
   one Linear request each, plus one read of the pipeline's own identity. A
   morning with no such card makes no request. **A card that was not read
   keeps its priority and is named on the page**, one line per reason: `Kept
   their priority, not read — <why>: DRE-A, DRE-B`. The reason is the read
   budget being spent, Linear refusing the card's read, a console
   confirmation that could not be checked, or the pipeline's own Linear
   identity being unreadable — without it a person's comment cannot be told
   apart from the pipeline's, and "cannot tell" never demotes a card.
3. **Then everything else, newest first** — by creation day, going back from
   there, with no window. No card is left out of the batch for being old; it
   is reached when its turn comes, and the batch is the first `--capacity`
   cards of this order. `--window-days` is still accepted, and excludes and
   orders nothing.
4. **Repo order is a tie-break inside a day, never the master key.** Portico
   first only among cards of equal priority created on the same day; then the
   exact time, newest first, then the identifier.
5. **Collisions and blockers are ordering constraints, never a membership
   filter.** Two cards naming the same file go newer first, and a card that
   formally blocks another goes before it. Newer first is what keeps the
   collision rule from dragging old cards into every batch: under newest
   first the newer card of a pair is already ahead. Where the two differ — an
   Urgent or High card that collides with a newer unprioritised card, or is
   blocked by any unprioritised card — the constraint pulls that card forward
   into the batch ahead of it, transitively, and the pair is reported with the
   file that caused it. The rule never filters on the model's picks: the read
   no longer chooses the batch, so there is no "set the model picked" to keep
   a card out of. (DRE-3737 proposed exactly that filter; this rule replaces
   it.)
6. **The read neither reorders nor removes, except for one thing.** The
   model's `now` order does not change the batch's order and a `not-now` does
   not take a card out. A card the read declined — `unranked` — comes out of
   the batch, per card, and the next card in order takes its slot.
7. **The date is the creation date**, never the last update. A stray agent
   comment must not move a card; the population query does not even read
   `updatedAt`.

**Inside every band, work in flight goes first** — the CEO's decision of
2026-10-10 on DRE-6643 (DRE-6664). The step sits between the band (steps 1 to
3) and the creation day: within Urgent, within High and within everything
else, a unit that serves an epic already In Progress goes ahead of the rest of
its band, and the rest stay newest first, then repo, timestamp and identifier
exactly as above. It never moves a card across bands — an Urgent card with no
link to work in flight still precedes a High card that has one.

- **Serving is read off the board, never off text** (`serves_in_flight` in
  `scripts/groomer.py`): the card's parent epic is In Progress, or the card
  has a Linear `blocks` relation to a card whose parent epic is In Progress. A
  `related` relation does not count, nor does being blocked BY such a card,
  nor a relation to an archived or closed card. The in-flight states are
  exactly `In Progress`, held once as `IN_FLIGHT_EPIC_STATES_FOR_ORDER`.
- **A unit is in flight when any member serves**, and it names the first epic
  found, by card identifier order.
- **Step 5's constraints stay on top.** An in-flight unit that collides with,
  or is blocked by, an earlier unit of its band is placed after it, and the
  page names the pair under its collisions, with the epic the held-back card
  serves (`unhonoured_constraints` in the JSON).
- **The page says so.** A rules-only row placed by this step reads
  `in flight — serves DRE-N (In Progress)` in its `Why` cell, a judged row
  reads the same mark followed by ` — ` and the model's reason (DRE-7397),
  and the batch
  paragraph gains one sentence naming the rule — only on a batch the step
  placed a card in, so `--no-judgement` renders byte for byte as before on a
  population with nothing in flight.
- **Readiness outranks the key.** The in-flight step only ORDERS cards; it
  decides nothing about whether a card takes a slot. That is the readiness
  rules' to decide (DRE-6665, the next section): a card they hold is Not ready
  whatever position this step gave it.

The population read carries what the step reads: every row selects the
parent's state and both relation lists (`relations` and `inverseRelations`,
twenty each, with each related card's state, `archivedAt` and parent state).
That widens every row, so `POPULATION_PAGE` is 25. Measured on 2026-10-10
against the live Intake lane, one page of the widened query costs
`X-Complexity` 239 against Linear's stated per-request limit of 10,000.

The epic is still the unit, so an epic's band is the highest priority among the
epic and its children — one Urgent child pulls the whole unit into the batch —
and its age for the order is its **newest** card, so one new child brings an
old epic forward with it. Inside a unit the order is unchanged — the build
order, oldest child first, with collisions and blocks relations on top. Nothing
leaves Intake for being old either way: DRE-4141 removed the sweep's age-out,
and the operator's Intake hold (DRE-3035) is untouched by any of this.

The unit is the atom for order and cycle assignment, and only for those:
readiness is read per card. A child's readiness follows its epic's state, so
when an epic and its children sit in Intake together the children are Not
ready naming the epic, and the epic card is offered as a unit of one. A unit
leaves Intake epic first; its children follow, by themselves, the first
morning the epic is In Progress, and the in-flight key then orders them first.

### A bug's confirmed level, and the bug unit (DRE-9970)

A Bug card is placed by its **confirmed** P0 to P5 level (DRE-9962), never by
its Linear priority. The pipeline files every bug that waits for work into
Intake (`mirror_check.py`'s mirror card and `repair_card.py`'s flaky-test fix
card), and its level routes it there. A confirmed P0, P1 or P2 takes the
sweep's fast path to Planning on its next pass (DRE-9969). A P3, P4 or P5
waits for this batch. The red-main repair card stays in In Progress, because
its own repair run is already building the fix. A card a person moves past
Intake by hand, such as the CEO's "put it into planning", skipped this batch
by that person's choice. The sweep still orders it by its confirmed level.

- **Only a confirmed level counts.** The population read carries no comments,
  so after it the groomer reads the population's Bug cards once more, together,
  for their comment windows (`door_reads.cards`, at the board's own bound,
  fifty comments deep). It then asks `bug_level.confirmed_level`,
  `bug_level.front_of_queue` and `bug_level.batched_by_groomer`, as the fleet
  user it runs as (`linear_ops.viewer_id()`). A `bug-level:` label that no
  pipeline receipt confirms places nothing, whether a filer added it or a
  person typed it. A viewer that cannot be read, a window read that fails, or
  a card the read did not return leaves the bug unconfirmed. The run log says
  which.
- **The level replaces Linear's priority** (`_priority`). A confirmed P0, P1 or
  P2 ranks in the Urgent band. The fast path normally has it in Planning
  already, so this covers one on the CEO's exclusion list. A confirmed P3 to
  P5 ranks in the rest, even when its Linear priority is Urgent. That holds
  for a bug inside an epic too: it lends its epic's unit the Urgent band only
  at a confirmed P0 to P2, never through its Linear priority.
- **A bug with no confirmed level waits.** It is left off the morning's
  Planning list and takes no slot, and the next card in order fills it. The
  page names it under **Could not rank — needs a person** as `DRE-N · <title>
  — waiting for its bug level`, because the triage pass rates it within 15
  minutes and the next proposal places it. A Cancel or a Not ready decision
  about the card is said first, and a card the CEO held on an earlier
  proposal reads `held on an earlier proposal — waiting for its bug level`.
  Only a bug the bug unit would place waits: a bug inside an epic, or a Bug
  card that is itself the parent of a card here, goes with its epic's unit
  whatever its level, because a unit never splits.
- **The bug unit.** The batch already had two kinds of unit, an epic with its
  children and a parentless card on its own. A third kind joins them: every
  parentless Bug card at a confirmed P3, P4 or P5 in one repo is one unit,
  keyed `bugs:<repo>` with the repo as `repo_of` reads it. Related means the
  same repo, a fact read off every card that needs no judgement. Its members
  go P3 first, then P4, then P5, and inside each level the oldest card goes
  ahead of the newer one. The unit sequences in the band for everything that
  is neither Urgent nor High, its age is its newest member, and it moves
  through the proposal, its cycle and the drain as one unit, as an epic's unit
  does. Each of its rows says why it is there: `batched with the other bugs of
  <repo> — <n> bugs, P3 first, then P4, then P5`, before the rest of its
  reason. A bug inside an epic stays in its epic's unit. The batch is not a new
  card or an epic: each bug stays its own card and is planned and built as one.
  The unit has no cap of its own. Like an epic's unit, it never splits, so a
  repo with more P3 to P5 bugs than the capacity fills the whole batch with
  them and every other card goes to a later cycle. The page names the unit
  and its size, so the CEO can exclude it on the morning it happens.

## Not ready — the readiness rules (DRE-6665)

The batch used to be the first twenty cards of the order, and nothing in the
rules asked whether a card was ready to be planned. On 2026-10-10 a person
removed five such cards from proposal `a4f198411b02` by hand. Readiness is now
a deterministic rule set, with no model call, that `propose` applies to every
card in the walk after the order is computed and before the cycles are filled.
A card that trips any rule takes no slot — the next card in order fills it,
the same walk a declined card takes — and goes on a fourth list,
`outcomes["not-ready"]`, one row per rule it trips, and on no other list.

**The rules are data.** `config/groom-readiness.json` holds one record per
rule — `id`, a plain-English `reason` and `condition` with placeholders, and
`applied_by`. `scripts/groom_readiness.py` evaluates seven of them, and
`python3 scripts/groom_readiness.py check` fails when the data file and the
evaluators disagree on the ids. The eight rules:

1. `read-waits-on-open-card` — the ranked read's `depends on` line names a
   card that is open: Planning, Green Light, Queued, a start lane
   (`lane_contract.START_LANES`, `In Progress` among them) or In Review. A named card with no child and no `[EPIC]` title holds the card
   until it is Done. A named epic holds it until the epic is **built out or
   Done**, read exactly as the sweep's epic gate reads a blocker
   (`reconcile._not_built_out`, DRE-6407): In Progress with children, no child
   `buildable()`, no open child epic, the children page read to the end. An
   epic not yet In Progress is not built out. So rule 1 holds a card for
   another epic until that epic is built out, and never for the card's own
   parent: a child waiting on its own epic is DRE-6664's in-flight case.
2. `file-named-by-in-flight-card` — a path the card names in backticks is
   named by a card in Planning, a start lane or In Review, each lane read
   once a morning. Two cards match only on the **same path in the same repo**
   (DRE-6908), never on the bare file name: on 2026-10-11 the basename tied
   `scripts/runners/README.md` to `console/backend/monitors/README.md`, and
   the Ready when cell waited on a card that had nothing to do with it. A path
   with no directory is the repo's own file at that bare path, so `README.md`
   matches only another card's bare `README.md` in the same repo. The Reason
   cell prints each path as the card wrote it. A path cited by more than
   `BOILERPLATE_THRESHOLD` cards across Intake and the four lanes is
   reference, not ownership — `collision_report`'s rule, counted by path.
   Ready when that card is Done. Three in-flight cards never hold it
   (DRE-7814), because each would wait on the card that waits on it: a
   PROOF card (`proof_and_demo.is_proof` on its title), which writes only its
   record and names files to read them; an In Progress epic that is built
   out, read as rule 1 reads one (`built_out` on its `IN_MOTION_NODE`
   record); and a card formally blocked by the candidate — a `blocks`
   relation, never a prose `Blocked by:` line. From 2026-10-15 DRE-7397 waited on
   epic DRE-6644 and DRE-7745 on PROOF card DRE-7251, each of which waited on
   them, until a person moved both by hand on 10-23. An epic in any other lane, or one whose record is missing
   or unread, still holds. A skipped card is shown nowhere on the page.
3. `child-of-epic-not-in-progress` — the card's parent epic is in Intake,
   Planning, Green Light, Queued, a start lane ahead of In Progress (DRE-7112)
   or Triage. Ready when the epic is In
   Progress. The epic card itself trips nothing and keeps its slot as a unit
   of one, and the verify step's own exclusion keeps it in Intake with its
   reason on the page — nothing of the unit moves until a person moves the
   epic, which is the decision.
4. `undecided-question` — a `##` or `###` heading containing `decide before
   building` with at least one list item beneath it, and no `## Decisions from
   the CEO` block on the card. An undecided question is listed with its
   question quoted and sent nowhere: the Reason cell quotes the first item and
   the heading, `(+N more)` when there are more, and nothing goes to Green
   Light or is posted on the card. Ready when that section is settled.
5. `roll-up-parent` — a child of the card has a title opening `[EPIC]`. Ready
   never: its child epics are offered on their own.
6. The parked repo — applied by `held_repo_rows` before any of the above
   (DRE-3403, "Switching a repo off" below), and unchanged.
7. `rides-in-batch` (DRE-10833) — another open card (not Done, Canceled or
   Duplicate) in the same repo names the card on its `Batch closes:` line,
   read only through `batch_cards.parse` (DRE-10829), and the repo's stage is
   `prelaunch`. The batch card's pull request closes the card, so it is never
   planned on its own. Ready when the batch card is closed or drops it from
   its line. The batch card is read in every open lane, because it waits in
   all of them: the Intake population (the whole of it, so a batch card held
   or left off the offer still holds), the in-flight lanes, and
   `groom_readiness.BATCH_LANES` — every other open lane of the contract,
   derived, today Green Light, Queued (under both of the queue's names,
   `lane_contract.QUEUE_LANES`), Hand-work and Triage. Those
   are read once each, for their batch lines only, and only on a morning
   where some repo reads `prelaunch`; they never join rule 2's lanes. The
   lines ride in the facts as `batches`, so the rule reads no description
   and a proposal replayed from its JSON gives the same answer. A refused
   line names nobody, and in a `live` or unmarked repo the line is ignored.
8. `polish-list` (DRE-10833) — the card wears the `polish-list` label in a
   `prelaunch` repo, read through `polish_list.frozen` (DRE-10831). Ready when
   the project is marked live, or a person removes the label.

Rules 7 and 8 read each repo's stage once a morning, for every repo the
Intake population's cards are labeled for, through `scripts/release_stage.py
read --repo` (DRE-10716), run with `GH_TOKEN` set to that repo's owner's own
token (`groom_context.owner_token`, DRE-5746), never another owner's. An
owner with no token in the environment is not read, and its repos are `live`
with the missing variable as the reason; a read that fails is `live`. Every
doubt fails toward today's behavior.

There is no rule for a card that leans on a Canceled, Duplicate or archived
card. `standards/card-quality.md` says Canceled clears the blocker without
claiming delivery, and the sweep's dependency gate honors that, so a rule
holding on one would contradict the standard and state a condition only a
person's edit to the relation could meet — and a Not ready card must come
back by itself.

**How the named cards are read.** In two bounded steps, in `_build`. First
the light read: the distinct ids named across the population's `depends on`
lines, less each card's own parent, at most `NAMED_PAGE` (50) aliases a
request, each selecting `NAMED_NODE` — about four nodes an alias, far under
the 5,000-node yardstick `epic_cap.py` records. A named card with no child and
no `[EPIC]` title is decided on that read alone. Then the epic read: one
`issue(id:)` request carrying `epic_cap.IN_MOTION_NODE` per named card the
light read shows In Progress and an epic, however many cards name it — never
aliased over a list, because Linear prices that node at up to 1,200. An epic
in any other open state is not built out and costs no second read. Every
card the in-flight lanes hold that is an epic and In Progress gets the same
request, for rule 2 (DRE-7814) — one a `depends on` line already names is
read once, not twice, and the count is bounded by the epic cap's In Progress
epics. A named
card that could not be read holds the card: when a request raises or Linear
returns no issue, every card naming it is Not ready with the Reason `its
ranked read waits on DRE-N, which could not be read this morning (<why>)` and
the condition the rule would have stated. One failed light request leaves
every id in it unread. Nothing is guessed and nothing is retried in the run;
the proposal still renders and posts.

**Rule 1 is only as reliable as the line the read writes.** On 2026-10-10 the
read gave DRE-4054 its reason in prose and wrote no `depends on` line, so the
rule would not have seen it; `briefs/groomer.md` now asks the read to write
the card id on that line, or `nothing`. The parser gives the labelled reasons
to a `now` line only, so a `not-now` answer's wait is still invisible to the
rule. The judgement block carries `depends_on_missing`, the count of `now`
verdicts with no `depends on` line at all, and the receipt line says `N ranked
now without a depends-on line` when it is above zero — a diagnostic of how
much of the read the rule could see, never a measure of the rule.

**Precedence.**

- **Readiness outranks the in-flight key.** The key orders cards; readiness
  decides whether a card takes a slot, whatever place the key gave it.
- **Readiness runs before the verify step.** A Not ready card is never a
  verify target (the verify step reads the Planning list and the `not-now`
  spares), so it costs no verify call and never reaches the verify step's
  lists until its condition holds.
- **The Cancel list outranks Not ready.** A card with a Cancel decision
  standing — its own `Superseded by:` line, a `likely-done` read, or the
  check's evidence — is not evaluated at all: it is dead, not unready. A card
  the check's `keep` took off the Cancel list, or an epic with an open child
  the refusal took off it, is read for readiness like any other.
- **And readiness outranks the read's decline.** A card the read declined
  that also trips a rule is a Not ready row, not a `could not rank` one: the
  rules read the board, and a row naming a rule and a condition says more.

**On the page**, after the Cancel list and before "Verified against main":

```
## Not ready — and what would make it ready

| # | Card | Rule | Repo | Epic | Title | Reason | Ready when |
```

One row per rule a card trips, in the rules' order, numbered from 1; the
Reason and Ready when cells pass `defang_reason` and are pipe-escaped. The
section is absent on a morning with no Not ready card, so that page renders
byte for byte as before. `parse_proposal_comment` reads it back as
`not_ready`, the first three cells load-bearing. The proposal id does not
digest the list: a Not ready card is in neither list an approval moves.

**Nothing is remembered between mornings.** The rules are recomputed from the
live board every morning and nothing is remembered, so a Not ready card returns to the Planning list by
itself on the first morning its condition holds, with no person adding it.

## The outcomes, and what each one owes the reader

Since DRE-3150 the groomer makes ONE ranked read of the whole population
(`groom_judgement.py`) alongside the rules, so every outcome carries the words
that put a card there. DRE-3152 puts those words in the proposal itself: one
line per card, before anything moves.

| Outcome | Means | What it must name |
| -- | -- | -- |
| `now` | **In the approved batch**. It carries a cycle and a position in it, and it is the only outcome that moves a card. | a **reason** — the read's own line, or the rule that placed it ("Urgent", "newest first") — and, on a judged run, the five **labelled reasons** below. |
| `not-now` | **Wanted, and deliberately not this batch** — the batch is full, and it names the cycle it is reconsidered in. This is "later", and it is not "no". | a **trigger** — what brings it back. Cards sharing one are grouped under it, with the count. |
| `dead` (the read calls it `likely-done`) | **Proposed for cancellation, on the Cancel list beside the batch**. It may stand anywhere in the order and holds no Planning slot (DRE-7973), and the drain cancels it once the CEO agrees, with the reason on the card. Two readers propose one: a `Superseded by:` line a person wrote on the card, or the ranked read's judgement. | a one-line **reason** — `superseded by DRE-N` off the card's own line, or the **evidence** the read named: the superseding card, merged PR or decision. A recommendation nobody can check is one nobody should act on. |
| `could not rank` | **The read could not place it**, so it is **out of the batch** — whatever the rules did with it (DRE-3544). It carries no cycle and no trigger: what is owed is a person, not a fortnight. | **itself** — its own section in the proposal, never folded into "not now". |
| `not-ready` | **A readiness rule holds it** (DRE-6665), so it takes no slot and carries no cycle — whatever the order or the read said. It is in `outcomes["not-ready"]` and no other list. | the **rule**, a plain-English **reason** and the **condition** that brings it back, under `## Not ready — and what would make it ready`. |

**The Cancel list is drawn from the whole lane, and holds no Planning slot**
(DRE-7973, epic DRE-6648). It replaces DRE-4727's rule, the CEO's decision on
DRE-4669 as first built: the morning's twenty were Planning plus Cancel
together, and a card outside them waited its turn whatever its description or
the read said. That threw the read's `likely-done` calls away for every card
past the twenty — the read already judges every card on offer — and 82 dead
Intake cards were closed by hand over thirteen mornings (DRE-6643). Now
`propose` puts a card whose description carries a `Superseded by:` line, or
that the read called `likely-done`, on the Cancel list wherever it stands in
the order, and takes it out before the cycles are filled; the Planning list
is the first `capacity` cards left, epics never split. A card the read left
unranked takes no slot, as before. Each list is numbered from 1 in the rules'
order, and the proposal id digests both lists' cards and positions (never a
reason), so an approval binds to the cancellations as well as to the batch. A
proposal is empty only when both lists are.

Every row still carries its proof, under the same refusals as before, asked of
every row wherever it stands: `cancel_refusal` (an epic with an open child)
and `cancel_proof_refusal` (no proof, or an epic's Cancel from a writer that
cannot say whose work it points at). A refused card keeps the place the order
gave it — on the Planning list inside the batch, `not-now` outside it — and is
said under `## Cancels refused`. The verify step's `partly-solved` rule is
unchanged.

**No proposal cancels an epic with an open child (DRE-5309).** On 2026-09-29
DRE-4633, a live epic whose children were still being built, was put on the
Cancel list by a match on another card's text. So every writer of a Cancel row
— the `Superseded by:` line, the ranked read, the check before posting and the
verify agent — asks `groomer.cancel_refusal` first, off the `open_children`
count every row of the sequence carries (a child not Done, Canceled or
Duplicate, read from the card's own `children`, since its children are rarely
in the same lane). An epic whose children are all closed is a finished
container, and only the verify agent may cancel it (DRE-7241, below). A refused card stays where the
order put it: in its Planning slot with the refusal as its Why, or waiting in
`not-now`.

**Every Cancel row carries its proof, and an epic is canceled only on the
verify agent's check (DRE-7241).** Over 13 mornings 3 Cancel rows in 10 were
wrong, and a ranked-read Cancel whose pointer the plain-English guard withheld
went on the list with the withheld sentence as its whole reason. So every row
in `outcomes["dead"]` carries a `proof` list: `{"source": "the card's
Superseded by line", "quote": <the line>}`, `{"source": "the deterministic
check", "quote": <check_reason>}`, `{"source": "the ranked read", "quote":
<the pointer>}`, or the verify agent's own verdict items with their runner
`fact` lines, beside its `rested_on`. Each writer then asks
`groomer.cancel_proof_refusal` after `cancel_refusal`: a row with no proof is
refused `no proof on the row`, and a row from the line, the check or the ranked
read whose card has any child, in any state, is refused `an epic is canceled
only on the verify agent's check` — none of the three can say whose work it
points at. Every row that carries `open_children` carries `children` too
(`groomer.child_count`), and neither is in the proposal id. A refused card
keeps its place and is listed under `## Cancels refused` like any other. The
Cancel table's Reason cell ends with each proof line (`proof_reason`); the
verdict line and a Rewrite first row's "What remains" add `rested on: <words>`
when the verdict carries `rested_on`, and an `adjusted` verdict says `(a pull
request did part of it)`. Each refusal, wherever its card stands (DRE-7973), is listed in `cancels_refused` and on the page under
`## Cancels refused`, after the Cancel list, naming who proposed the Cancel;
the section is absent on a morning with none. The lane is read 50 cards a page
(`POPULATION_PAGE`) because the `children` selection makes each page heavier.

**The Cancel list's grammar is not ours.** The console's reader of the
proposal comment — DRE-4682 in agent-bureau — is written against it, and so is
the drain that will cancel an agreed card (DRE-4733). It is a table under
`## Cancel, with reasons` (`CANCEL_HEADING`) with the batch table's seven
columns, the last one `Reason` (`CANCEL_COLUMNS`,
`| # | Card | Pri | Repo | Epic | Title | Reason |`), positions from 1, the
reason pipe-escaped and never cut; the section ends at the next `## ` heading,
and it is **absent** when nothing is proposed for cancellation, because the
reader takes no section to mean no cancellation. `tests/fixtures/groom_two_lists_render.md`
is this repo's copy of that contract, and it names the console's twin. The
drain cancels an agreed card only once DRE-4733 teaches it the Cancel list;
until then it moves the Planning list alone and still refuses `Canceled`.
`🧺 groom-excluded: <id> DRE-N` keeps a card on either list in Intake.

`not-now` is first-class on purpose. A card can be well-formed, wanted, and
correctly left alone for a month — without a "later", Intake is a pass/fail
funnel and the only way to say "later" is to say "no". `could not rank` is
first-class for the same reason from the other end: a refusal that renders as
a deferral is a refusal nobody reads, and refusal is not a default.

**The proposed batch and the refusals are disjoint, and `propose` asserts it**
(DRE-3544). Judged batch `f673bfefa340` carried DRE-3020 at position 32 with
its printed reason "could not rank — needs a person" and listed it under the
refusals in the same comment; a drain would have moved a card the model had
declined to place. A card the read declines is removed where the batch is
made, and a proposal whose two lists overlap raises rather than being posted.
The one run that declines nothing is a run whose read answered nothing at all
— `problem` is set, every card is `unranked` by default, and the proposal falls
back to the rules exactly as it did before the read existed, which the page
says above the batch.

A reason written in technical terms never reaches the page. It goes through
the same plain-English guard the planner's escalation goes through, is replaced
with one sentence saying so, and the count of withheld reasons is printed in
the proposal's receipt line.

### Why each card is in the batch (DRE-3764)

The batch table's `Why` is one line cut at ninety characters, because it is a
column. The CEO opening a row in the console wants the rest of it, so a judged
proposal writes the same reasons again — **uncut**, in their own section after
the table, one block per batch card:

```
## Why each card is in the batch

### DRE-3764
- **Why:** the console cannot show what the proposal does not carry
- **Why now:** the chevron it feeds is being built this cycle
- **Value:** the CEO can read a batch without asking anyone
- **Effort:** a day, and no new moving parts
- **If skipped:** the chevron opens on an empty row
- **Depends on:** nothing outside this batch
```

The five labels are the ranked read's, asked for in `briefs/groomer.md` and
read back by label rather than by position, so a `now` line that answers three
of them shifts nothing. Each one goes through the same plain-English guard the
one-line reason does — and here a refused line is **dropped**, not replaced:
the card is counted in `withheld` and the label simply has no line. A label
with a sentence about the guard under it would read as an answer, and the point
of the five is that the reader can tell what was said from what was not.

**After the table on purpose.** The table is read back by two parsers — the
drain's and the console's — so a sixth column would have moved both and a
section after it moves neither. A rules-only run (`--no-judgement`) writes the
section not at all: the rules place a card by priority and age and have nothing
labelled to say about it, and that page still renders byte for byte as it did
before this card.

**A judged Cancel row gets a block too (DRE-7823).** The console finds a
card's verify verdict in this section and nowhere else, and draws the verdict
chip on the Planning list and the Cancel list alike. So after every batch
card's block comes one block per Cancel row the verify agent judged, in Cancel
list order: `- **Why:** <its Cancel reason>`, then the same `Verified against
main:` line a batch card gets. A Cancel row nobody judged — one from a
`Superseded by:` line, the ranked read or the check — gets no block: an
absence, never an invented verdict. The section renders when the ranked read
ran or a row on either list was judged, and there is a block to write, so a
morning with an empty Planning list and a judged Cancel row renders that row's
block alone. On 2026-10-13 (proposal 3381b8d562a8) DRE-7060 and DRE-4054 were
judged done-elsewhere on the Cancel list, and the page said so nowhere the
console reads.

A card on the Cancel list always says what it came from, in its reason:
`superseded by DRE-N` is a declaration a person wrote on the card, and anything
else is the evidence the ranked read named — and the reason ends with the
row's proof line, which names the source. When the plain-English guard refused
that evidence there is no proof to show, so the card is not put on the Cancel
list at all (DRE-7241): it keeps its place and is listed under `## Cancels
refused`, and its pointer is still counted as a withheld reason. A
`Superseded by:` line that names nothing checkable is reported as a gap and the
card is sequenced normally: a recommendation nobody can check is one nobody
should act on. The page's `Named nothing:` line says so, and it names only a
card on the Planning list or waiting under Not now (DRE-6910): a card the page
holds Not ready, sends to Rewrite first or puts on the Cancel list is on a
table that says otherwise, and is left out of the line. On 2026-10-11 it named
DRE-2709 and DRE-5700 as sequenced normally while the Not ready table held
both. The recommendation, the decision and the execution stay three
separate steps — the groomer proposes, the CEO agrees or excludes, the drain
cancels — because in the 2026-08-22 sweep the executing agent caught an error
in its own brief precisely because it was working from an explicit list rather
than its own judgement.

## The check before posting (DRE-4966)

On 2026-09-26 the proposal put DRE-2897 on the Planning list. The evidence that
it was finished was in three places the groomer did not read: a 2026-09-05
comment on the card saying it was superseded and not to be built from, PR
#431, and DRE-3230's description ("Supersedes the parentless DRE-2897"). The
same proposal offered to cancel DRE-3526 as superseded by DRE-4630, which was
still in Intake and unapproved.

So `propose` now checks its own lists before it posts them
(`scripts/groom_verify.py`, called from `groomer.verify_proposal`). It is
deterministic and asks no model. It reads the morning's Planning list plus up
to ten cards behind it, in proposal order:

| Source | Counts as evidence |
| -- | -- |
| **The card's comments** (the newest fifty) | A comment that *declares* it finished: a line opening with "Superseded", or "do not build from", "not to be built", "nothing left to build", "this card was already done / fixed / shipped". The comment is quoted as the reason. A comment that says "superseded by X" counts only when X is a real replacement (below). |
| **Merged pull requests** | A search for the quoted `"DRE-N"`, `is:pr is:merged`, per fleet owner, each on that owner's own read-only Bureau App token — the Groom step carries one per owner under the name `groom_context.token_env` gives it, `GH_TOKEN` for the pipeline's own owner (DRE-4964, DRE-5746). A merged PR counts when it is **for** the card, and only three things make it so (DRE-5857): a closing line in its body (`Closes`, `Fixes` or `Resolves DRE-N`), its branch `agent/DRE-N-…` (read per pull request, since a search result does not carry it), or the card carrying it as its own pull request attachment. Anything else — the title, a Linear link, `Card: DRE-N` — is a mention, and a mention never counts: a PR body lists the cards it read or was motivated by. DRE-4966's own names four it did not deliver, and bureau-pipeline #415, which closes DRE-4058, says "the sibling card DRE-4059 covers…" — on that sentence the 2026-10-05 proposal offered to cancel DRE-4059, live and unbuilt. A pull request whose branch could not be read leaves the card unread on this source, not clean. |
| **Other cards** | A card a Linear search for the number finds, a `related` card, or a sibling under the same parent, whose text says it **supersedes, replaces, absorbs or covers** DRE-N, and which is itself a real replacement. Naming DRE-N is not enough: a Done investigation card lists the follow-ups it filed. The reason names the card and quotes the sentence that matched — `DRE-X (Done) says: "Supersedes DRE-N."` — so a real "Supersedes" can be told from a looser "covers" without opening the other card (DRE-5305). A sentence carrying code is replaced, as a comment quote is, by one saying its words are in the proposal record. |

**A Cancel needs a real replacement.** A Cancel row that says "superseded by X"
— the description's own line, or a card or PR the ranked read's evidence names
— stands only if X is **Done**, is a **merged PR**, or is **approved and in
flight** — in a live lane of the lane contract's `work` segment other than
Done, read off `config/lane-contract.json`: Queued, Hand-work (live since
DRE-5320), In Progress or In Review (DRE-5348). Todo, the start lane before
the flip (DRE-7120), stopped counting when its entry left the contract
(DRE-7660).
Otherwise the Cancel is
rejected, and the card stays on the Planning list with the reason as its Why.
A replacement the check could not read does not stand either: Cancel is the
direction that is hard to undo.

**What moves.** A card with evidence goes to the Cancel list with the first
piece of it as the reason (comments first, then merged PRs, then other cards),
and the next card in order takes its slot. The check walks the slots in order,
so a spare with evidence that no slot reaches is recorded and not cancelled by
the walk.

**The sweep (DRE-7969, on since DRE-7973).** `verify_proposal` calls
`groom_verify.check(…, sweep=True)`, which also reads every other card on
offer — the `not-now`, `not-ready` and `rewrite` lists less the Planning list,
the spares and the Cancel list (`sweep_window`) — the same three ways, after
the spares. A swept card holds no slot: one with evidence goes to the Cancel
list wherever it stands and leaves the list it was on, so a card is on one
list only, its proof the check's own item; one with an unread source is
`unread` and never moved. A check that fails outright reads every swept card
as unread on every source, as it does every other card.

**A source it could not read is said, never passed off as clean.** Each card's
record names the sources that were unread for it; a card with no evidence and
an unread source is `unread`, never `clean`; a Planning card past the cards the
check read is `not checked`. The page says all three under
`## What the check read`, after the Cancel list. The merged-PR search is unread
for every card when any fleet owner has no token, when an owner's token's
installation cannot see it, or when a search fails — each named with the
reason, and the owners that were read still searched, so evidence found there
counts; a card Linear would not answer for is
unread on both of the Linear sources. A check that fails outright does not cost
the morning its proposal: the proposal posts as it would have unchecked, with
every card unread on every source.

**The record.** `proposal["verification"]` carries, per card, `verdict`
(`cancel`, `clean`, `unread`, `cancel-stands`, `cancel-rejected`,
`cancel-kept`), `source` and `evidence`, beside `unread`, `moved_to_cancel`,
`cancels_rejected` and `not_checked`, and `swept` and `swept_to_cancel` (both
`[]` with the sweep off) — so the proof and the audit read them
rather than repeating the reads. Beside it, `proposal["sweep"]` (DRE-7973) is
`{"read", "to_cancel", "unread", "outside_batch"}`: how many swept cards were
read, moved to Cancel and could not be read, and every Cancel row DRE-4727's
walk would not have put in the batch cycles — a `Superseded by:` or ranked-read
row past them, a card only the sweep read, and a recorded Move to Cancel. The
page says the three counts under `## What the check read`, in its opening and
on one line, `- Swept: <S> more cards in Intake were read for dead-card
evidence — <C> moved to Cancel, <U> could not be read.`; the Cancel table's
rows, cells and grammar are unchanged. Neither record is in the id's digest;
the lists they changed are.

The cost is one Linear request per card read, one per replacement named, and
one GitHub search per five cards per owner — seconds. `--no-verify` posts
without it.

## The approval gate

```
python3 scripts/groomer.py propose --lane Intake --capacity 20 --post DRE-2683
```

### Compute, verify, then post (DRE-4971)

The verify matrix has to run between computing the proposal and posting it, in
other jobs, so the two acts are two commands:

```
python3 scripts/groomer.py propose --lane Intake --capacity 20 \
  --card DRE-2683 --out proposal.json
python3 scripts/groomer.py post --card DRE-2683 \
  --proposal proposal-verified.json [--dry-run]
```

`propose --card DRE-N` reads the card's thread exactly as `--post DRE-N` does —
an earlier `groom-excluded` or `groom-held` is honored, a held repo is left
out, an open decline is answered — writes `--out`, prints the page, and posts
nothing. `--post` keeps its meaning, thread read plus post, and naming both is
refused. `post` loads the record, reads the thread, and posts through the same
`post_proposal` `--post` uses: at most once per id, and never for an empty
record. `--dry-run` reads the thread and prints `dry run — nothing posted` with
the page it would have posted. Either way the page goes to stdout, for the step
summary.

When the record carries a `verify` block — written by
`groom_verify_agent.py apply` — the page adds `## Verified against main` after
the Cancel list: one line per verdict count (`still-needed`, `partly-solved`,
`done-elsewhere`, `obsolete`, `not-worth-it`, `unverified`, `excluded`), where
`partly-solved` counts the Rewrite first list only (DRE-6910): a
`partly-solved` spare held no Planning slot, is not on the Rewrite first list
and got no draft,
so it is left out of the count and named once on its own line,
`Not counted as partly-solved above: DRE-N — …` (on 2026-10-11 the page said
4 over a list of three; the fourth was the spare DRE-2982). On a record
written before the Rewrite first list existed, a partly-solved card left on
the Planning list is counted too: its verdict is under its entry in
`## Why each card is in the batch`. Then each
card excluded without judgement by id with its reason, one line `Verify step: <N> cards, $<X.XX>, <M> min
<S> s wall clock`, and each unverified card by id with its reason, under
`Not verified — not in the batch, each stays in Intake:`. A Cancel
row the verify step wrote (`source: verify-agent`) carries its `file:line`
proof whole in the Reason cell, and a batch card's verdict — or a judged
Cancel row's (DRE-7823) — is under its entry in `## Why each card is in the
batch`.

**The proof line (DRE-5746).** That verdict is one plain line —
`Verified against main: **<verdict>** — <summary>; <proof>; <proof>` — and
every proof the agent gave is on it, in the form the Cancel reason already
uses: `path:line — quote` for a `file:line` item, `<fact> — quote` for a
done-work or routing item, ending `(whole card: the agent's reading)` when
the files could not check the agent's `whole` (DRE-7240), and
`source — quote` for any other (`groomer.proof_line`, the one formatter
both read). Not a new
`- **Label:**` line and not a column of the batch table: the console and the
drain parse both, and they render byte for byte as before. A Planning card
with no proof is one whose verdict is `unverified`, and its line carries the
reason instead, one of exactly `agent step failed`, `agent step skipped`,
`no verdict file`, `no proof`, `unreadable answer`, `no verdict artifact`,
`proof belongs to a child`, `a no-code card needs a Done no-code card` or
`lookup failed: <why>` (`groom_verify_agent.UNVERIFIED_REASONS`); a verdict
document naming any other reason is read as `unreadable answer`. An
`excluded` card is never on the Planning list. A cost or clock the step could not read
says `unknown`, never zero. A record with no `verify` block renders byte for
byte as before. The drain still reads the posted comment, never the artifact,
and reads a verify-agent Cancel row exactly like any other.

**What verify excludes without judging (DRE-5306).** `groom_verify_agent.py
targets` reads each card with its board context — age, labels, parent and
its title, children, relations both ways, the last move and the thread with
who said each comment — in one Linear request per card, plus one per older
page of fifty comments up to 200 (DRE-7238). `prepare` holds what that adds
to the agent's input to known limits: each comment cut at 2,000 characters,
the thread shown held to 30,000 characters with the newest kept, the board
context saying `comments_read`, `comments_shown` and `thread_whole`, and at
most 20 relations shown (`<n> more relation(s) not shown` names the rest),
each title and the parent's cut at 200 characters. Children and labels are
not cut: Linear returns at most fifty of each.
Two fenced sections follow the Layer A evidence: the Done cards and merged
pull requests matched to the card's problem (`matched_work`, at most 20,000
characters, a pull request past that shown by its line alone) and where jobs
ran recently (`routing`, at most 60 facts, the card's own repo first). A row
at every limit — 200 long comments, 50 relations each way, 50 children and
50 labels of 40 characters — adds 64,013 characters, under the 65,000 target
and roughly 16,000 tokens. A label name is the one field not held to a
length, so that figure assumes labels of that size. It also
excludes seven kinds before any agent runs, never by the
model, and reads them in this order: `parent epic with <n> open child(ren)` (a child not Done, Canceled or
Duplicate — an epic with no open child is judged like any card),
`sandbox fixture filed by a proof run` (DRE-7783: a card whose title opens
`SANDBOX FIXTURE (proof DRE-` and which carries the label
`repo:agent-bureau-demo` — the card a proof run files on the sandbox and
leaves in its Intake as the proof record's residue, DRE-7772; the
open-children reason is read before it, and a proof quotes it),
`sandbox card, groomed by the sandbox groom proposal` (DRE-9563: any other
card carrying the label `repo:agent-bureau-demo`, whatever its title, its
other labels or its hand marks — the label alone decides it, and it is read
before the hand marks; the sandbox groom proposal grooms such a card, so the
real one leaves it where it is, and a real card for the sandbox project is
moved by hand. Until DRE-9563 a card with the label and no fixture title was
judged like any card, and on 2026-12-01 the real proposal `41bb8fb57f00`
listed two seeded demo cards for Planning; neither sandbox reason is applied
on the sandbox groom proposal), `hand-built` or `operator-step` (whichever hand mark the card carries, read
off `routing_verdict.hand_marks` — a person builds it), `moved into Intake on YYYY-MM-DD` (a move from another lane in
the last seven days; it reads the move, not its author, since a move carries
no signature and the console's move for the CEO looks like any workflow's),
`board context unread: <why>` (the card's read failed, or the pipeline's
own Linear identity could not be read, in which case every card is excluded
and none is read), and — the fifth exclusion, DRE-5746 — `repo not in
config/repo-map.json: <slug>`, a card whose `repo:` slug is not a key of the
map (`none` for a card with no slug), decided off the map rather than the
card. On the 2026-10-02 morning DRE-5270, still wearing the retired
`repo:vericorr`, sat on the Planning list `unverified` as work the fleet
cannot build; `apply` believes this reason off a verdict document as it does
the other four. The groomer cancels nothing and changes no label for it —
whether such a card is canceled or relabeled is a person's call on the card,
and the card-validation gate at the start of a build already bounces a retired slug. An excluded card gets no agent and no token, and its
verdict is `excluded` with the reason. It is dropped from the batch and stays
where it is on the board: off the Planning list, the next still-needed spare
joins the Planning list, which is re-ordered by the rules' order and
renumbered from 1 (DRE-5858) — so the spare follows every card the rules
placed — it goes on no Cancel list and nothing moves it, and the page
names it under `## Verified against main` with its reason, and it waits in
`not-now` with the reason `excluded without judgement: <reason>`. It is judged
again on a morning none of the seven holds. Two of the seven are decided
before the others, in `targets`: `board context unread: <why>` and `repo not in
config/repo-map.json: <slug>` come first, and only a card read and mapped is
asked the rest, in the order above. `groom_verify_agent.py exclusion
--card <ID>` reads one card the same way and prints `exclusion: <ID> <reason>`
or `exclusion: <ID> none`, writing nothing — a proof quotes that line for its
fixture.

**The lookups before the agent runs (DRE-5308, DRE-5458).** On 2026-09-29 the
merged pull request search failed for every card and every card was judged on
nothing, so each card that names files is now looked up before its agent runs,
and how the lookup went travels with its verdict. Each card's paths are the
backticked file paths in its body, the first `MAX_PATHS` = 3 of them; a card
naming more says how many were left out. In the groom job, which holds the
Linear key, `groom_lookups.cards` asks Linear for newer cards naming those
paths, which costs one Linear request per card that names a file and none for
any other. The problem search below adds at most two more per card that is
not excluded, so a 30-card morning adds at most 90 requests to the fleet
key's 2,500 an hour. Then the GitHub half runs once per owner, on that owner's own
token, because an App installation token sees one installation: for each
repo, the commits that touched each path since the card was filed, and the
merged pull requests they belong to. In the verify leg `groom_lookups.py fold`
reads every owner's document and decides each card on its own: a mapped
card's lookup is judged by whether its own repo answered, and an unmapped
card's by whether any repo did — a rule only a targets file written before
DRE-5746 still reaches, since an unmapped card is now excluded before any
lookup. Another owner being unread — no token, its
clock spent, rate limited — is named on the card and does not fail it; it
appears as `the lookup did not cover <owner>: <why>`, and so does a single
repo that refused. A card's lookup counts as failed when its own repo did not
answer, whatever the other owners said: it is `unverified` with the reason
`lookup failed: <why>`, listed under "Not verified", and it returns the next
morning. And a card that names no file is not looked up and counts on neither
side of the stop: its agent judges it as before. A commits list cut at the
newest `MAX_COMMITS` = 5 is named in the evidence rather than read as nothing
merged, since an older merged pull request may be missing. The six caps, read
off `scripts/groom_lookups.py`: `MAX_PATHS` = 3 paths per card,
`MAX_COMMITS` = 5 commits per query, `MAX_REQUESTS` = 600 requests per owner,
`BUDGET_SHARE` = 0.25 of the token's remaining bucket when no budget is given,
`MAX_SECONDS` = 300 s of clock per owner, and `REQUEST_TIMEOUT` = 20 s per
request. The workflow's `lookup_budget` input is the per-owner request
budget: an empty `lookup_budget` sizes the leg off the token's bucket
(`BUDGET_SHARE` of what remains, at most `MAX_REQUESTS`), `0` spends nothing,
and a whole number is the cap. Every verdict carries its lookup state — `ok`,
`failed`, `none` (no file named, or excluded) or `not-run` (no lookup was
folded). A morning posts no proposal in exactly two shapes (DRE-5317) — the
lookup failed for every card that names a file, or the pre-post check could
search no owner for merged pull requests — and a standing blind owner is
neither, because it is named on the cards whose files live elsewhere and fails
only the cards whose files live under it. The run stays green and the medic is
not woken: the reason is the last line of the run's "Post the verified
proposal" step and a warning on the run's summary page, it is
`verify.not_posted_why` in the kept `proposal-verified.json`, and on a real
morning the judgement receipt still lands on the standing card carrying the
not-posted clause, while a dry run posts nothing at all.

**The work matched to a card's problem (DRE-7236).** On 2026-10-10 two cards
were removed although their problems had been fixed elsewhere: DRE-4049's by
DRE-5942 in another file, and DRE-5657's by DRE-5658. The path lookups could
not see either. So `groom_lookups.cards` also searches for each card that is
not excluded, including one that names no file, and writes the result to the
row's `matched_work`. The search terms come from `problem_terms`: the card's
identifier, its paths, up to three backticked spans, and up to six two-word
phrases from its title, at most `MAX_TERMS` = 12 in all. The read door's
search (`bureau_read.search`) is asked first. When the door is off, has no
token, or cannot answer every term, Linear's `searchIssues` is asked instead,
and `source` records which one answered. From what the search finds, the
groomer keeps the Done cards completed after the card was filed, never the
card itself. They are ranked by how many terms each matched and then by
newest completion, at most `MAX_MATCHED_CARDS` = 8. Each kept card carries its
parent chain, read `MAX_ANCESTRY` = 4 levels up, and the GitHub pull requests
on its attachments, at most `MAX_MATCHED_PRS` = 3. Each owner's leg reads
those pull requests in its own repos after its path lookups and under the
same budget and clock: the merge time, the title, the body (cut at 1,500
characters) and up to `MAX_PR_FILES` = 30 files. `fold` writes them onto
every row that carries them. A search that fails, or that cannot run (no
Linear key, an excluded card), writes `searched: false` and the reason. It
never changes the card's `lookups` block or its lookup state.

Linear can refuse a search with "You're trying to search issues too fast"
(DRE-7613). On 2026-10-17 that refusal came on the fourth of twenty cards and
was read as the spent hour, so every later card went unsearched. Now
`linear_ops` raises it as `LinearSearchTooFast` and does not stop the
process. The problem search and the newer-cards lookup both wait
`SEARCH_WAIT_SECONDS` = 60 and ask once more, and the waits in one run total
at most `SEARCH_WAIT_BUDGET_SECONDS` = 600. A second refusal, or one past
that budget, leaves that search unanswered with the refusal named in its
`why`, and the next card is still asked. The Groom job's clock covers the
600 seconds.

### Rewrite first (DRE-6666)

On 2026-10-10 the verify step left DRE-4072, DRE-3919, DRE-4204 and DRE-4206
on the Planning list as written although the agent had just answered each
`partly-solved` — its text no longer matched the code — and left DRE-4417 in
the batch `unverified`, although nobody had checked it. A person removed all
five by hand. Two verdicts now take a card off the Planning list, with the
agent call that already runs and no new one.

**`unverified` leaves the batch.** A Planning card nobody could check leaves
the list by the same walk an excluded card takes: it goes on no other list,
the next still-needed spare takes its slot, and it waits in `not-now` with the
reason `not verified: <reason>` and nothing scheduled, so it stays in Intake
and is read again the next morning. The page names it under
`Not verified — not in the batch, each stays in Intake:` as `DRE-N — <reason>`.
`verify.unverified` lists it as before, and `slots_unfilled` keeps its meaning:
the slots a Cancel emptied that no spare could fill. An `unverified` spare was
never in the batch and stays where it was. A morning on which every leg died
therefore posts the cards it could check, and nothing it could not.

**`partly-solved` means rewrite first, bounded to the morning's set.** Only a
`partly-solved` card that holds a slot on the Planning list goes on
`proposal["outcomes"]["rewrite"]`, in the rules' order and numbered from 1, and
the slot it empties is filled by the next still-needed spare, like a Cancel's.
A `partly-solved` spare is not listed, gets no draft, and stays a `not-now`
row exactly as it was — `apply` only ever promotes a `still-needed` spare. The
page's `partly-solved:` count leaves it out and names it on its own line
(DRE-6910), so the number matches the Rewrite first list under it. Each
row is `{"identifier", "title", "repo", "epic", "band", "position", "summary",
"draft", "body_digest", "verify"}`. On a `partly-solved` answer only the agent
also writes `rewrite`, the card's updated body (`briefs/groom-verify.md` says
how); a missing or non-string `rewrite` is `draft: None`, and the verdict still
stands. `body_digest` is `groomer.body_digest` — the first twelve hex
characters of the SHA-256 — of the description `targets` read for the agent; a
draft bound to no digest is no draft. The proposal id does not digest the list,
as it does not digest the Not ready list: an approval moves neither, and a
rewrite row that reads differently on a re-run retires no approval.

On the page, after the Cancel list and before the Not ready list:

```
## Rewrite first

| # | Card | Pri | Repo | Epic | Title | What remains |
```

"What remains" is the agent's summary, defanged, ending `(draft posted on the
card)` when this run posted the draft, `(draft of <PT date> stands on the
card)` when an earlier one still matches the card, or `(no draft — the agent
wrote none)`. The section is absent on a morning with none, so that page
renders byte for byte as before, and `parse_proposal_comment` reads it back as
`rewrite`, the first two cells load-bearing, with the fourth, the repo, read
too (DRE-6667). Under the table one line, opening `To accept a draft:`, tells
the CEO what an acceptance needs, and what the drain does with it is
[Accepting a Rewrite first draft](#accepting-a-rewrite-first-draft-dre-6667).

**One draft per body, not one per morning.** After the proposal comment,
`post` puts one comment on each Rewrite first card whose draft exists:

```
🧺 groom-rewrite-draft: <proposal id> body=<digest>

<the draft, verbatim through sanitize_untrusted.sanitize_body>
```

`<digest>` is the digest of the description the verify read saw. Before
posting anything `post` reads each card's description and thread, and when a
`groom-rewrite-draft` comment already stands whose `body=` digest equals the
digest of the card's current description, no new draft is posted, whatever
proposal id that comment names: the draft was written against the body it
would replace, and the body has not changed. A draft counts as standing only
when the pipeline's own identity wrote it (`authored_by_pipeline` on the
records `comment_records` returns) — a draft-shaped comment from any other
account neither stands nor stops one being posted — and DRE-6667's drain reads
drafts by the same rule. A card whose body changed since gets a new draft, and
the newer comment supersedes the older. So a card that stays in Intake across
many mornings carries one draft, not one per morning; a dry run posts none, a
re-run posts no duplicate, and an empty proposal, never posted, posts no draft
either — a morning whose every Planning card went to Rewrite first or left
unverified shows the CEO neither the page nor the drafts. The draft is rendered by `groomer.rewrite_draft_comment` and posted
from one call site in `post_record`, declared `not-an-act` in
`config/pipeline-acts.json` beside the groomer's other rows: a draft is a
proposal, not something the pipeline did on its own.

**Where the replay's facts come from.**
`tests/fixtures/groom-rewrite-first-a4f198411b02.json` is the recorded
`a4f198411b02` proposal, `proposal-verified.json` from the
`groom-proposal-verified` artifact of run 38054243567 (the scheduled 2026-10-10
morning on `self-groomer.yml`), with every verdict, summary and position as
the step recorded them. Its one addition is a hand-written draft for each of
the five `partly-solved` cards holding a Planning slot — DRE-5656, DRE-4206,
DRE-4204, DRE-4072 and DRE-3919 — because the `rewrite` field did not exist
that morning; its `_note` says so. Replayed through `apply`, all five go on
Rewrite first, DRE-4417 leaves the batch, and the `partly-solved` spares
DRE-3751 and DRE-3603 stay `not-now` rows. DRE-4072 is proven twice: here, on a
record from before any readiness rule existed, and on the Not ready list in
DRE-6665's replay, because a card the readiness rules hold is never a verify
target.

`propose` writes nothing but a comment carrying the proposal, and it writes that
one at most once: before posting it reads the card and skips a proposal already
there, so re-running it after a crash or a transient failure leaves the thread as
it was rather than adding a duplicate copy. A population that MOVED has a
different id and does post — the retry is silent, the groomer is not.

**And it writes nothing at all for an empty batch** (DRE-3712). A proposal of
zero cards asks for a decision nobody has to make, and the console reads the
marker rather than the page: `🧺 groom-proposal: 2b10ecfb36f6` — 0 of 0 cards,
posted on 2026-09-04 while Intake was empty — sat in the CEO's Green Light as
"waiting 196.9 h" until he asked about it eight days later. The lane is still
sequenced, still written to `proposal.json` and still printed; it is the
comment that is not written. (The console half of the same incident, DRE-3708,
stops SHOWING such a row.) Since DRE-4727 empty means **neither list**: a
morning with nothing for Planning and one card to cancel still asks the CEO
something, and it is posted.

**A demonstration is a `--dry-run`, and posts no marker of any kind.**

```
python3 scripts/groomer.py propose --lane Intake --capacity 20 \
  --post DRE-2683 --dry-run
```

The run reads the lane, the cycles and the card's own thread exactly as a real
one does, renders the whole page to the run log and the step summary, and
writes neither the proposal nor the `🧠 model-attempt:` receipt. The workflow's
`dry_run` input is the same switch — the 2026-09-04 demonstration had no such
thing, so it was run as an ordinary `--post`.

To approve, the CEO presses Approve in the console, which writes the marker and
its receipt on that card. The marker typed by hand approves nothing (DRE-13851):

```
🧺 groom-approved: <proposal id>
```

## The decision vocabulary (DRE-3370)

One marker was a yes/no question, and a batch is not one. A CEO reading a
twenty-card proposal wants to say *yes, except these two* and *yes, and this one
as well* — and the only way to say either used to be to re-run the groomer,
spend another ranked read (~$6, ~8 minutes) and ask for a second approval of a
batch that was right apart from two rows.

**This table is the contract the console's reader and writers mirror.**

| Marker | Written by | Shape |
| -- | -- | -- |
| `🧺 groom-proposal: <id>` | propose | unchanged |
| `🧺 groom-approved: <id>` | the CEO, in the console: counts only with its receipt | unchanged |
| `🧺 groom-declined: <id> — <reason>` | the CEO | reason required |
| `🧺 groom-excluded: <id> DRE-N[ — <reason>]` | the CEO | per card — **Don't do**: held back from this drain, and never proposed again until `groom-added` names it (DRE-4966); with the tail `— move to Cancel`, on the next proposal's Cancel list instead (DRE-7826) |
| `🧺 groom-held: <id> DRE-N[ — <reason>]` | the CEO (the console, DRE-4979/DRE-4980) | per card — **Hold**: held back from this drain exactly as an exclusion is; a later proposal may offer it again, ranked after every card never held (DRE-4966) — or, with the tail `— until DRE-M` or `— until YYYY-MM-DD`, not before that card is Done or that date has come (DRE-7826) |
| `🧺 groom-added: <id> DRE-N[ — <reason>]` | the CEO, in the console: counts only with its receipt | per card |
| `🧺 groom-rewrite-accepted: <id> DRE-N` | the CEO: counts only with the console's receipt — the console offers no control for it; one that writes the marker is a later card in the console's repository, not in this epic | per card — accepts the draft the pipeline posted on card DRE-N, which the drain writes as its body before moving it to Planning (DRE-6667) |
| `🧺 groom-drained: <id>` + `moved: n · held back: n · added: n · cancelled: n · refused: n → Planning at <time PT>` + table | the drain | one per drain; `rewritten: n · ` follows `moved: n · ` only on a drain that wrote an accepted draft (DRE-6667) |
| `🧺 groom-drain-refused: <id> — <reason>` | the drain | one per refusal |
| `🧺 groom-cancelled: <id> — <reason>` | the drain, on the card it cancels | one per cancelled card, written before the card moves to `Canceled` |
| `🧺 groom-rewritten: <id> from draft <draft id>` + `## Body before the rewrite` | the drain, on the card whose accepted draft it writes | one per rewritten card, written before its description changes; carries the old body verbatim (DRE-6667) |
| `🧺 groom-moved: <id> — <verdict> · <from> → <to> · by <writer> · record on <batch card>` | the drain, on the card it moves | one per card moved into `Planning`, written before its lane changes; `<verdict>` is `position <n> of <m> on the approved Planning list` or `added by the CEO, no position`, `<writer>` is `the drain`, and `<batch card>` is the card the proposal record stands on (DRE-3326). A note written before DRE-8619 may name the groom queue's release as its writer, with the card's place in that queue; the parser still reads it |
| `🧺 groom-hold-repo: <slug>` | the CEO (console or by hand) | not bound to a proposal id; newest marker per slug wins; pipeline-authored ignored |
| `🧺 groom-release-repo: <slug>` | the CEO, in the console: counts only with its receipt | same |

`<id>` is the proposal id the approval names, and a decision naming any other
batch says nothing about the approved one.

**A per-card marker is read for the first card its line names (DRE-6642).** The
shape above is the one the console writes. A marker typed by hand — one
that may be, below — is honored for the first `DRE-N` on its first line, and everything after that card on the
line is the reason — after an em dash, a hyphen, a colon or nothing at all — so
`🧺 groom-excluded: <id> DRE-1234 already done` excludes DRE-1234 with the
reason `already done`. A reason on a second line is prose, and the card on the
first line is still honored. A marker whose first line names no card cannot
be honored for anything. It is never dropped silently: the next proposal lists
it, and the drain's record lists every one about the batch it drained, both
under `## Decisions I could not read` with the marker's first line quoted. The
console's reader of the same markers carries its own copy of the pattern
(`_CARD_TAIL` in agent-bureau's `console/backend/groom_proposal.py`) and
follows on its own card.

The last two are the exception that proves the shape: they name a repo **slug**
(`[a-z0-9][a-z0-9-]*`) and no id at all, because a hold outlives the proposal it
was written on. Everything else about them is the same — anchored at the start
of the comment, the emoji optional, ignored when the pipeline wrote it.

Every marker is matched the way the approval has always been matched — **anchored
at the start of the comment**, the emoji optional, the id `[0-9a-f]{6,}` — so a
sentence *about* excluding a card is prose and not an exclusion. The em dash
before a reason is the em dash: `—`, not `-`.

**Authorship is the gate.** A decision marker written by the pipeline's own
Linear identity is ignored and named in the record, exactly as a self-written
approval is refused. A marker the proposer can write is a credential the
proposer can mint, so it decides nothing (DRE-2721).

**What makes something happen needs the console's receipt (DRE-13851).** An
approval, an addition, an accepted rewrite and a repo switched back on count
only with the receipt described below, whoever wrote the comment. A decline, an
exclusion, a hold and a repo switched off only stop something, so a person may
type them. A typed exclusion ending `move to Cancel` is read as a plain
exclusion, and a typed hold never lifts an exclusion or a hold on a condition.
A typed addition moves nothing, but it keeps a card on the Cancel list from
being canceled. And a list is a proposal only when the pipeline posted it.

**Unless the console signed it (DRE-3754).** The console holds only the fleet's
Linear key, so a decision a signed-in owner makes there is authored by the
pipeline's identity. It carries a console receipt on its last line — an
Ed25519 signature over the marker line, the card, the batch, the console user
and the time — and a pipeline-written marker whose receipt verifies decides
like the CEO's own. The format, byte for byte, is `scripts/console_receipt.py`
`SPEC`; the public key is read from `https://app.agent-bureau.com/api/v1/receipt-key`
and from nowhere else (no repository or organisation variable can move it — the
fleet's GitHub App can write those). A receipt that fails any check — another
card, another batch, more than ten minutes between its signed time and the
comment's own Linear time, a copy of one already honoured in the thread, a key
that cannot be read, a signature that does not verify — is refused with the
reason in the record, and a pipeline-written marker with no receipt is refused
exactly as before. The drain verifies with the runner's `openssl` (OpenSSL 3);
a machine with only LibreSSL refuses every receipted marker and says so.

What each one does:

- **declined** — the batch is not drained, and the refusal quotes the reason.
  The reason is required: a decline without one leaves the CEO having stopped a
  batch and nobody able to fix it, so it is read as absent and reported in the
  record instead. **The next proposal opens by answering it** — see below.
- **excluded** — the card stays in Intake and the record lists it as `held
  back`, whichever list it is on: excluding a Planning card keeps it out of
  Planning, and excluding a Cancel card keeps it from being cancelled. An
  exclusion naming a card on neither list holds nothing back and is reported.
- **added** — the card moves to `Planning` *after* the batch, on the batch's
  own first cycle. An addition only ever reaches the Planning list: one naming a
  card on the Cancel list moves it to Planning and it is not cancelled. It must
  be in the lane already: an addition naming a card that has left the lane is
  an `already gone` row naming the lane it is in now, and the rest still moves.
- **rewrite-accepted** — the Rewrite first card it names gets the draft the
  pipeline posted on it as its body, and moves to `Planning` after the
  additions (DRE-6667, below). One naming a card not on the Rewrite first
  table is ignored and named in the record.
- A card named by both **excluded** and **added** follows the **newest
  comment** — the same "last word wins" the approval has always used, which is
  also how an approval that follows a decline still approves.

The newest decision wins, so the CEO can change their mind by commenting again
rather than by re-running anything.

Then:

```
python3 scripts/groomer.py drain --card DRE-2683
```

`drain` **reads the approved batch off the proposal comment on that card** and
executes exactly what the CEO agreed — **minus every exclusion, plus every
addition** — in that order (DRE-3338, DRE-3370, DRE-4733), **every approved
card on the one drain, with no slot count** (DRE-8619, below), **moved into
Planning in paced groups** (DRE-10530, below). The approval names a
proposal id; the proposal comment carrying that id is the record; the rows of
its batch table are the Planning list, and the rows under `## Cancel, with
reasons` are the Cancel list (DRE-4727), read back with each row's reason from
its seventh cell, an escaped `\|` unescaped. It makes **no model call** and never re-reads the population — a drain is
a move, not a judgement — so it takes no shaping flags at all beyond `--lane`,
which is only the fallback for a record whose own lane line cannot be read.

It reads the **whole thread, paginated** — not the newest fifty. One comment per
per-card decision means a proposal card outgrows the fifty-comment window the
moment a CEO excludes a handful of rows, and the approval, posted first, is the
first thing to fall out of it. A drain reading the window would refuse a batch it
was looking at.

**Why the comment and not the run artifact.** `proposal.json` is uploaded as the
`groom-proposal` artifact and carries the same batch, but the comment is the
thing the CEO actually read before approving, and the approval is a reply to it
in the same thread — the record and the consent to it are one object, read with
one credential. The artifact expires after 30 days, needs a second credential
into GitHub Actions, and finding the right run means searching runs for the id,
which is a re-derivation of a different kind.

**What this replaced, and why.** The drain used to rebuild the proposal from
live state and refuse when the id it re-derived differed from the approved one.
That is a real safety property — *the batch on the page is not the batch the
drain would move* — said the wrong way round. It made the drain fail on two
ordinary events: a card entering Intake between propose and drain (DRE-3337 was
filed five minutes after proposal `f673bfefa340` was read), and the model
answering the same census slightly differently, which a 260-card judgement does.
Each failure cost another model call (~$6, ~8 minutes) and another CEO approval,
and threw the CEO's existing approval away for a reason that had nothing to do
with the batch. The property is kept where it belongs: the drain moves the list
the CEO saw. A card on either list that has left Intake since the proposal is
not moved and is not a reason to refuse the rest (DRE-4733): it gets an
`already gone` row naming the lane it is in now, and everything else the CEO
agreed still moves. That used to refuse the whole batch — on 2026-09-16 two
approved cards had moved on (DRE-3453 Done, DRE-3127 Canceled), nothing moved,
and the CEO had to exclude both by hand and approve again.

Eight refusals, all of them before any card moves — and every one of them but the
last is **written onto the proposal card** as
`🧺 groom-drain-refused: <id> — <reason>`, then exits 2. A drain that refuses a
batch and says so only in a workflow log is a stall with an alibi.

- **the pen is held** — `intake_hold` is set on the stub, so the operator has
  said "not this week" about the whole lane, and that answer outranks any
  batch's approval. The refusal prints the date the pen was closed and how big
  the approved batch behind it was (DRE-3035, `docs/backlog-cutover.md`);
- **no approval** — nothing leaves Intake;
- **an approval with no console receipt that holds** — whoever wrote it, the
  pipeline's own Linear identity included: the proposer cannot approve its own
  proposal;
- **the newest decision is a decline** — `🧺 groom-declined: <id> — <reason>`,
  and the refusal quotes the reason;
- **an approval naming a batch with no record** — the id it names is on no
  proposal comment on that card, so there is no written-down list to move and
  the drain will not reconstruct one;
- **the batch has already been drained** — a `🧺 groom-drained: <id>` record
  stands on the card, and that record is the receipt for cards that have
  already moved, so a second dispatch moves nothing;
- **a cycle Linear does not carry** — the record names a cycle number with no
  open cycle behind it. Create the cycle; the groomer will not invent one. (A
  cycle that has since STARTED is fine: the drain resolves the number the CEO
  approved, unlike `propose`, which will not schedule into a period half over.)
- **a closing destination** — the drain never writes `Done` or `Duplicate`,
  and it never sends the Planning list to `Canceled`: it writes `Canceled` only
  for an agreed row of the Cancel table.

`propose` is deliberately not held: it writes nothing but a comment, and a held
pen still wants a batch prepared for the day it opens.

**What moves where.** Each agreed Planning card gets
`🧺 groom-moved: <id> — <verdict> · Intake → Planning · by the drain · record on <batch card>`
written on it, then is assigned its cycle and moved to `Planning`, which is
where the classification happens (DRE-2719). Each
agreed Cancel card gets `🧺 groom-cancelled: <id> — <reason>` written on it —
the reason from its Cancel row — and then moves to `Canceled`, never `Done`,
and is given no cycle. Planning cards move first, in the record's order, then
the Cancel cards. A card excluded on either list stays in Intake with nothing
written on it.

**Reversal is the record, not a tool** (DRE-3326). Every card moved into
`Planning` by the drain carries its
`groom-moved` note, so undoing a batch is a search for `groom-moved: <id>`
across the board and a move of each hit back to the lane its note names. There
is no undo command, and the batch-card records are not needed to find the
cards.

**Every approved card moves on the drain, with no slot count, in paced
groups** (DRE-8619, DRE-10530). The batch goes in its order, then the
additions, then the accepted rewrites, all in the one call, each with its
`groom-moved` note, and the moves are paced: a group of cards, a wait, the
next group (below). Nothing is read to ration them: the drain makes no
planner-ledger read, and nothing is held in Intake to wait for room. An
excluded card and a card in a repo the CEO switched off stay in Intake as
`held back` rows, as they always have.

**The drain is paced, and its waiting is bounded** (DRE-10530). Each move into
Planning dispatches that card's plan run within seconds. On 2026-12-13 a
14-card DeltaSolv drain started 14 plan runs within ten seconds (8:58:35 to
8:58:45 AM PT), and every one-off critic in that burst (10 of 10) was refused
by the model before it read a word. So the drain moves at most `at_once`
cards, waits `gap_seconds`, then moves the next group, and its waiting never
adds up to more than `max_wait_seconds`, whatever the batch size. The three
numbers live in `config/drain-pacing.json` (3, 90 s and 1,200 s as shipped),
read beside the pipeline's own `scripts/`, never off the working directory.
Every card the drain moves into Planning is counted and paced: the batch, the
additions and the accepted rewrites alike. The rewrite writes before the moves
and the Cancel moves after them dispatch no plan run and are not paced.

With `n` cards to move there are `ceil(n / at_once)` groups and one wait
between each two, each `min(gap_seconds, max_wait_seconds // waits)` seconds.
At the shipped values the gap stays the full 90 s up to 42 cards. Above that
it shrinks so the waiting fits 1,200 s. That is the price of a drain that
always finishes inside its job: no value the reader accepts is above
`groomer.DRAIN_WAIT_CEILING_SECONDS` (30 minutes), which leaves the drain at
least 15 of the groom job's 45 minutes. A missing or invalid file never stops
a drain: it drains at `groomer.DRAIN_PACE_FALLBACK`, the shipped file's own
pace, and says so. Before its first move the drain prints one line in the run
log, `drain-pace: <n> card(s) to Planning in groups of <at_once>, <gap> s
apart, at most <max_wait_seconds> s of waiting (config/drain-pacing.json)`,
with `— gap shortened from …` when the gap was cut to fit and `— fell back:
<why>` when the file could not be used.

**A drain stopped partway says so.** A canceled run signals the Groom step's
shell, which forwards the signal to the drain as SIGTERM, and the drain turns
SIGINT or SIGTERM into a refusal on the groom card: `🧺 groom-drain-refused:
<id> — stopped partway: moved <k> of <n> to Planning; in flight when stopped,
may have moved: <card>; still in Intake: <cards>; a drain of this batch again
moves only the cards still in Intake`. The `in flight` part appears only when
a card was mid-move. No drained record is written, so a person starts the
same drain again — a `groom-drain` dispatch, or the workflow's `drain` mode —
and it moves only what is still in Intake: the cards that moved are `already
gone` rows. An accepted rewrite whose draft the stopped drain already wrote is
moved by the next drain with the body it carries, not refused, and is not
rewritten a second time. A signal before the moves, during the rewrite writes,
during the Cancel moves or while the drained record is written ends the run
red with no refusal: at each of those points either no card has moved to
Planning or every one has, and the next drain of the same approval moves only
what is still in Intake.

**What the pacing costs in the `groomer` concurrency group.** The groom job
runs in the group `groomer` with `cancel-in-progress: false`, and GitHub keeps
one running and one pending run per group: a newer pending run replaces the
older one. A paced drain now holds the group for its waiting, at most
`max_wait_seconds` (1,200 s as shipped), plus its reads and writes. While it
runs, a run pending behind it is canceled if a third groom run is queued
before the drain ends — for example an Approve pressed shortly before 06:00 PT,
the morning propose queued behind its drain, and a second Approve or a
person's dispatch queued before the drain ends: that morning's propose is
canceled and posts no proposal. The same holds the other way round: a drain
pending behind a running drain is replaced by any newer groom run, and its
approval stays undrained. We accept that risk and keep the group as it is.
Every morning propose already holds the same group for its judged read, up to
about 28 minutes, so this is not a new kind of exposure. A drain in a group of
its own would let a propose read Intake while cards are still leaving it. And
a displaced run loses no write. **A displaced run is a canceled run in the
Actions list, and nothing raises an alert for it.** A person starts the lost
run again by hand: a canceled propose with a `workflow_dispatch` in `propose`
mode (or it runs as usual the next morning), a canceled drain by pressing the
Approve again or with a `drain` dispatch — its approval still stands.

Why there is no count. From DRE-5326 (2026-09-30, when one drain moved
nineteen cards at once and the planners they started emptied the fleet's
shared Linear key) the drain moved no more cards than there were free planner
slots, and from DRE-5435 every card past them waited in a **groom queue**: it
stayed in Intake under a `groom-queued` label, the drain wrote a
`🧺 groom-queued` record of the queue on the proposal card, and the reconcile
sweep released it into Planning as slots freed, writing a `🧺 groom-released`
row each pass and raising a `groom_stall` console alert when the queue stood
still. Every one of those served the planner cap. The cap was removed on
2026-10-31 — the CEO's decision on epic DRE-8539, recorded in
`architecture/decisions/adr-planner-cap-removed.md` — because the planners
spend their own Linear allowance now and the cap only made approved work wait.
DRE-8618 let the sweep release every standing card at once, and DRE-8619
deleted the queue, its release and its stall alert. Any card still carrying the
`groom-queued` label once DRE-8619 merged is released by hand (DRE-8623).

### Accepting a Rewrite first draft (DRE-6667)

The Rewrite first list puts a drafted body on each partly-solved card for the
CEO to accept. The acceptance is one comment per card on the standing card:

```
🧺 groom-rewrite-accepted: <id> DRE-N
```

**How the CEO writes it.** In the console, once it can: an acceptance counts
only with the console's receipt, so a typed one accepts nothing and is named in
the record (DRE-13851). Today the console offers no control for it — DRE-6645
adds Not doing, Move to Cancel, Hold until and Agree, and no accept — so no
draft can be accepted until a later card in the console's repository adds one.
The page says so twice: on the "To say more than yes" line, and in a
`To accept a draft:` line under the Rewrite first table, rendered only when the
table is.

**Who may write it.** It is honored on the same terms as an approval: with a
console receipt that verifies, and only for the approved batch. `read_decisions` returns it under `rewritten`, and the newest
marker about a card still wins between this one and the others.

**What the drain does with it.** For each accepted card on the record's
Rewrite first table, before anything is written, the drain reads the card's
description and its whole thread (`comment_records(card, whole_thread=True)`)
for the newest `🧺 groom-rewrite-draft:` comment the pipeline's own identity
wrote (`authored_by_pipeline` on the record) whose `body=` digest equals the
digest of the card's current description — whatever proposal id that comment
names, so the draft was written against the body it replaces. Then it posts
the `groom-rewritten` record, writes the draft as the description, then moves
the card to Planning as an addition does:

```
🧺 groom-rewritten: <id> from draft <draft id>

The CEO accepted the drafted rewrite of this card on proposal `<id>`, …

## Body before the rewrite

<the previous body, verbatim>
```

`<draft id>` is the proposal id the draft comment names. The order of the
three writes is fixed, so a crash leaves a card in Intake with its old body,
or with the new body and a record naming the old one — never a moved card
nobody can explain. The move is the drain's own: the rewritten card travels
in the plan's `moving` list after the batch and the additions, with outcome
`rewritten`, and moves with the rest by the same lane write, its
`groom-moved` note reading as an addition's, `added by the CEO, no position`,
because it was never on the Planning list. The note is rendered by `groomer.rewritten_note` and posted from one call
site in `_drain`, declared `not-an-act` in `config/pipeline-acts.json` beside
the draft's own row: the CEO decided this, and the note is bookkeeping.

**Who wrote the draft is the gate.** A draft-shaped comment from any other
account is data, not a draft (`standards/untrusted-content.md`): anyone who
can comment on an Intake card can open a comment with
`🧺 groom-rewrite-draft:` and a digest computed from the card's public body,
and if the drain read it, the CEO's acceptance would make that person's text
the card's specification. On the operator's machine the viewer is
`bureau-tools`, so a pipeline-written draft reads as someone else's there and
the drain refuses it — the safe direction.

The rows it writes:

- an accepted card it rewrote and moved — `rewritten`, why
  ``proposal `<id>` Rewrite first position <n> — draft `<draft id>` ``;
- an accepted card with no matching draft the pipeline wrote, or only a
  draft-shaped comment from another account — `refused`, why
  `no draft of the pipeline's own for the card's current body`, and nothing is
  written to it;
- a Rewrite first card with no acceptance — `held back`, why
  `rewrite not accepted`, and nothing is written to it;
- an acceptance naming a card not on the Rewrite first table — ignored, named
  on that card's row, or as a `refused` row of its own when it is on no list;
- an exclusion or a hold on a Rewrite first card holds it back as on the other
  lists, a switched-off repo holds it back by the table's Repo cell, and a
  card that left Intake is `already gone`.

**A sandbox card is held back on every route (DRE-9563).** The real proposal
no longer offers a card labeled `repo:agent-bureau-demo`, but an approved
proposal posted before that change can name one — on the Planning list, the
Cancel list, in a `groom-added` decision or as an accepted Rewrite first row.
The drain reads the label off the read it already makes of every card it
would write to, before anything moves, so it makes no Linear request it did
not make before. Such a card is `held back`, why `sandbox card, groomed by the
sandbox groom proposal`, and nothing is written to it: no `groom-moved` note,
no cycle, no lane change, no `groom-rewritten` note, no description write and
no `groom-cancelled` note, and its rewrite draft is never read. It is counted
under `held back`, and every other card on the batch moves as before. The rows
that already hold a card win over it, in this order: the CEO's Don't do or
Hold and a switched-off repo (such a card is never read), `rewrite not
accepted`, and `already gone`.

### What the drain wrote down

Afterwards the drain posts ONE comment to the proposal card (DRE-3326,
DRE-3370). Undoing a bad batch means knowing which cards *this* drain took, and
a run log is not on the card.

```
🧺 groom-drained: <proposal id>

moved: 2 · held back: 2 · added: 1 · cancelled: 1 · refused: 0 → Planning at 2026-09-09 16:21 PT

| # | Card | Outcome | Why |
| -- | -- | -- | -- |
| 1 | DRE-3301 | moved | proposal `f673bfefa340` position 1 |
| — | DRE-3302 | held back | `🧺 groom-excluded` — design is not settled |
| — | DRE-3303 | already gone | Done |
| 2 | DRE-3304 | moved | proposal `f673bfefa340` position 4 |
| 3 | DRE-3350 | added | `🧺 groom-added` — Ana needs it this week |
| — | DRE-3120 | cancelled | proposal `f673bfefa340` Cancel position 1 — superseded by DRE-3301 |
| — | DRE-3127 | held back | `🧺 groom-excluded` — still wanted |
```

**The summary line is a contract with its reader**, the console's (DRE-4682 in
agent-bureau): `moved: n · held back: n · added: n · cancelled: n · refused: n
→ Planning at <time PT>`. It is the line as it was before DRE-4733 with one
clause, `cancelled:`, placed before `refused:`; the reader takes that clause as
optional and reads the other four exactly as they always read, so no clause is
reordered, respelled or added beside it. The one exception is `rewritten: n · `
right after `moved: n · ` (DRE-6667), written only on a drain that wrote an
accepted Rewrite first draft, so every other drain's line reads exactly as
before; the console's reader takes the clause on its own card. It counts the
cards whose body the drain wrote, every one of them moved.

A decision about the drained batch that names no card is a `refused` row, as it
always was, and is also quoted under `## Decisions I could not read` AFTER the
table (DRE-6642) — absent when there is none, so the table and the summary line
read exactly as before.

Its five counts answer five different questions: **moved** is the approved
Planning list that went, **held back** is what the CEO excluded on either list,
or what sits in a repo the CEO switched off, or a sandbox card (DRE-9563), and is still in Intake, **added** is what the CEO reached into the lane for,
**cancelled** is the agreed Cancel list that went to `Canceled`, and **refused**
counts the *decisions* the drain would not honour — a marker the pipeline wrote,
a decline with no reason, an exclusion naming a card on neither list. `#` is the
order the cards moved to Planning in; a card that did not move there carries
`—`. There is one row per card on any list, and each row's outcome is one of
seven: `moved`, `held back`, `added`, `cancelled`, `refused`, `already gone`,
and `rewritten` (DRE-6667). An
`already gone` card had left Intake before the drain reached it; its why is the
lane it is in now, and it is counted on no clause of the summary line. No card
gets two rows: a refused decision about a card that moved anyway is named on
that card's own row.

A refusal is its own record, `🧺 groom-drain-refused: <id> — <reason>`, on one
line, and it is written before the refusal exits 2.

A proposal built with `--batch-cycles 2` or more is not drainable — its batch
table records one position per card and not which of the several cycles each
belongs to, so the drain refuses rather than guessing. Propose one cycle at a
time (the default, and what the workflow passes).

### Switching a repo off (DRE-3403)

Saying "not that repo" and having it happen anyway is a missing switch, not a
communication problem. atlas cards were proposed, approved as part of a batch,
drained, and one was mid-planning before it was pulled back by hand — after the
decision that the Bureau repos are the only ones proposed until the groomer is
solid had been stated three times (CEO decision, 2026-09-08).

```
🧺 groom-hold-repo: atlas          switches atlas off
🧺 groom-release-repo: atlas       switches it back on
```

**What `propose` does.** Every card whose `repo:` label names a held repo is
removed *before* the census the model reads is built, so a held card is never
sent to the model, never ranked, never given a cycle, never counted against
`--capacity`, and never half of a collision pair or a pull-forward. The batch
fills from the other repos instead. The lane's **population and census are
untouched** — the work is still there, it is just not on offer — and the JSON
carries `held_repos: [{"repo": "atlas", "cards": 12}]` beside
`offered: <population minus held>`.

The page gains one section, directly before *On cycles*, and only when
something is held:

```
## Held repos — switched off by you

- held: atlas · 12 cards
```

A slug with no cards in the lane still gets its line (`· 0 cards`): the CEO
switched that repo off, and a hold that rendered nothing would read as a hold
nobody honoured. A proposal with no hold renders exactly as it did before this
existed.

A batched card that Linear says is **blocked by a card in a held repo** stays in
the batch and is named in the collisions section as `blocked by a held repo`.
The hold takes the blocker out of the offer and the ordering constraint goes
with it, but `blockedBy` is the relation the promotion gate reads, so the
dependency gate holds the card later anyway — the groomer names it rather than
silently dropping it.

**What the drain does.** It reads the same markers **at drain time**, so a hold
written after the proposal was posted still holds those cards back: each one is
recorded `held back` with Why `repo held: <slug>` in the `groom-drained` record,
and the rest of the batch moves.

For a dry run with no card to read the markers off, `--hold-repo <slug>`
(repeatable) does exactly what the marker does.

**Not the work-in-progress cap.** That one stops BUILDS after classification.
This stops the cards being proposed at all.

### Don't do and Hold, across proposals (DRE-4966)

The CEO's answer on DRE-4966 (2026-09-26 09:54 PT): "Hold means ask me again in
a later cycle: the card stays in Intake and can be proposed again. Holding a
card also marks it lower priority… Don't do means never propose it again."

The drain always honoured an exclusion for the batch it named. Nothing carried
it forward, so a card the CEO excluded yesterday was offered again this
morning. Now `propose` takes the newest decision for each card, on **any**
proposal on **any** standing card, and acts on what it was — see *The memory*
below for where it is read and the four decisions.

Only a decider's marker counts — a person's, or one the console signed — so the
proposer cannot take a card off its own offer. A decider's marker that names no
card is listed on the next proposal under *Decisions I could not read*, once:
a proposal reports what was written since the one before it. A thread with no per-card
marker proposes exactly what it did before.

When such a marker changes neither list, the next proposal carries the
**same id** as the one already on the card — and a proposal whose id already
stands there is normally not posted again. When the proposal has decisions to
list, it is posted again under that id unless a page with the id already
quotes every one of them. The second page carries the same lists, so an
approval of the id means the same batch on either page, and the id is not
retired. The run after that lists nothing, because the second page is now the
newest proposal, and a repeat id posts nothing as before.

### The memory (DRE-7822, DRE-7824, DRE-7826)

The groomer's memory is the newest decision about each card, whichever
proposal and whichever standing card it was written on.

**Where it is read.** `read_memory`, once per `propose` run and before the
census, so a card the memory keeps off the offer is never sent to the model,
ranked, counted or batched. It reads the console's record of every groom
decision first (`bureau_read.groom_removals`, the read door), then the whole
thread of every standing card, each read once and its console receipts checked
against that card. `groom_memory.remembered` gives the newest decision per card
across the door's rows and the threads' markers, and `groom_memory.standing`
says where each one stands this morning — today the Pacific date of the run,
and the state of every card a hold names, read in **one** Linear request
(`hold_states`). The repo switch still reads the current card only.

**The standing cards.** `groom_memory.standing_cards(current)` is
`groom_memory.STANDING_CARDS` — DRE-2840, DRE-3013, DRE-3327, DRE-4488 and
DRE-4541, every card proposals have ever been posted on — plus the
`--card`/`--post` card (`GROOM_PROPOSAL_CARD`) when it is not one of them, so a
new card is read from its first morning and the outgoing one stays read. Until
DRE-7824 only the current card's thread was read, which is how DRE-4267,
DRE-4271 and DRE-4272 — excluded on DRE-4488 on 2026-09-22 — were offered
again on DRE-4541. **At rotation** the pull request that moves the standing
card to a new one adds it to `config/hand-work-age.json`'s `standing` list, so
it never alarms, and appends it to `STANDING_CARDS` — never removing one;
`tests/test_groom_memory.py` holds that same pull request to both.

**The four decisions** (`groom_memory.DECISIONS`, the console's words):

- **`not-doing`** — **Not doing** on the console, `groom-excluded` on a thread.
  The card leaves the offer before the census, exactly as a held repo's card
  does, and is listed under *Your earlier answers* with the reason recorded for
  it — or "no reason recorded" — and the Pacific date of the decision.
- **`cancel`** — **Move to Cancel** on the console, `groom-excluded: <id> DRE-N
  — move to Cancel` on a thread. Since DRE-7826 the card goes on the **next
  proposal's Cancel list**, whatever its place in the order and taking no
  Planning slot — as every Cancel row has since DRE-7973; it never waited its
  turn, because a person already decided it. Its `source` is `console-record`
  (`groomer.DEAD_FROM_RECORD`), its reason reads `You moved this card to Cancel
  on <Pacific date> (proposal <id>)`, and its one proof item is the console's
  record (`Move to Cancel recorded by <actor> on <Pacific date>, proposal
  <id>`), so approving that proposal cancels it with that reason written on the
  card. The ranked read never re-judges it, and the check before posting writes
  no row for it and never keeps it (`groom_verify.RECORDED_CANCEL_SOURCE`). An
  epic with an open child is still refused, under *Cancels refused* as
  proposed by `your Move to Cancel`. Only a card on offer that morning is
  placed: one that has left the lane, or sits in a held repo, is not shown.
  Before DRE-7826 a Move to Cancel was read as Don't do and the card stayed in
  Intake for ever.
- **`hold`** — **Hold until** on the console, `groom-held` on a thread.
  - Held until a card, `— until DRE-M`: off both lists until DRE-M is `Done`,
    and named under *Your earlier answers* with DRE-M's lane
    (`Held until DRE-M (In Review) — not offered until it is Done: …`). A hold
    card that is `Canceled` or `Duplicate`, or whose state could not be read,
    keeps the hold, and the line says why. The first proposal built after
    DRE-M is `Done` offers the card, sequenced as any card and never ranked
    last, and says `Back on offer — the hold you set is met: DRE-Y (DRE-M is
    Done)`.
  - Held until a date, `— until YYYY-MM-DD`: off both lists until that date in
    Pacific time — a proposal built at 23:30 PT the day before still holds it
    — and back on offer, said `(<date> has come)`, on the date itself.
  - Held with no condition: the drain leaves it in Intake for the batch it
    names, and a later proposal offers it again sequenced after every card
    never held, whatever its priority or age. The console also lowers the
    card's Linear priority to Low (DRE-4979).
- **`put-back`** — the door's `put-back`, a `groom-added` marker, or a
  `groom-rewrite-accepted` newer than the removal. The card is on offer again,
  and while it is in the lane the page names it in the `Put back on offer by
  you:` line, with the reason recorded and its date — or, for an accepted
  rewrite, in its own `Back on offer because you accepted its rewrite:` line.
  Neither line names a card that was never removed.

**The fallback.** A morning the door cannot be read says so on the page, with
the door's reason and detail (`The console's record of your decisions could
not be read this morning: …`), and the decisions written on the threads are
honored instead; no card is offered because its decision could not be read.
Every run prints one line in the Groom step's log:

```
groom-memory: source=<record|fallback> rows=<N> history=<H> thread=<T> fallback=<F> excluded=<E> held=<K> standing=<cards>[ door=<reason> detail=<detail>]
```

`rows` is the door's rows; `history`, `thread` and `fallback` count the newest
decisions by the source they came from (`groom_memory.SOURCES`); `excluded` is
the `not-doing` cards and `held` every `hold`, met or not.

## The next proposal answers your last decline (DRE-3373)

Declining a batch used to be a one-way message. The reason went into the drain's
refusal and nowhere else, so the next `propose` posted a fresh twenty-card page
that read exactly like the one that had just been turned down — with no sign
that anybody had read the objection. Working out whether the thing you
complained about was fixed meant diffing two proposal comments by eye.

Now `propose --post` reads the card first, and when it finds an open decline the
proposal **opens with the answer**, as its first paragraph after the title:

```
# Groom proposal `9c41ab77e0d2` — cycle 12

**Answering your decline of `f673bfefa340`:** two of these cards edit Thread.tsx

Relative to that batch: 1 card in (DRE-3401) and 2 cards out (DRE-3300,
DRE-3302).
```

Two halves, and they come from different places:

- **Your reason, verbatim.** It is quoted back, never acted on. The reason is
  text the pipeline does not authenticate, being rendered into the very kind of
  comment these markers are read from, so a line inside it shaped like a marker
  is rendered with a visible `[defanged] ` prefix and the run's log says how many
  lines it defanged — never what they said (`standards/untrusted-content.md`).
  It gets its own paragraph because verbatim text may end without punctuation:
  running the next sentence onto the end of it would read as one mangled
  sentence in your own words, and inventing a full stop inside quoted text is
  the one thing verbatim forbids.
- **What changed, by id.** **Cards in** and **cards out**, computed from the two
  batch lists: the declined batch read off its own `🧺 groom-proposal:` comment,
  this one off the rows the run just sequenced. **No model is asked what
  changed** — a sentence a model wrote about a difference it did not compute can
  be wrong in the one place you are deciding, and it would be wrong in your own
  words. If the declined proposal has scrolled out of the comments the run read,
  the paragraph says so rather than rendering an empty diff.

A decline is **answered once**. It is skipped when it is older than the newest
`🧺 groom-proposal:` on the card (that proposal already answered it), when the
card carries a signed `🧺 groom-approved:` for the same batch (you settled it
with a yes), when it was written by the pipeline's own Linear identity, or when it
carries no reason. With nothing to answer the proposal renders **byte for byte**
as it did before this existed, and posting stays idempotent either way — the
paragraph sits below the `🧺 groom-proposal: <id>` marker line, and the id still
digests the batch alone, so answering a decline never retires an approval.

## The cadence, and its stated cost

Four decisions, in order, and the one rule they leave standing: **a clock may
reach `propose`, and nothing but the CEO's Approve reaches `drain`.**

- **D5 (DRE-2683, approved 2026-08-23):** on demand, until the groomer's
  judgement has been audited. A groomer running unattended over two hundred
  cards before anyone has checked its calls is the same mistake as trusting a
  critic's verdicts before comparing them to a held-back set.
- **The amendment (DRE-3337, green-lit 2026-09-08):** the drain may also be
  fired by the CEO's Approve on the console, so an approval starts the drain
  without anyone opening Actions.
- **The morning proposal (DRE-3586's signed answer, 2026-09-21, absorbed by
  DRE-4677):** D5 is reopened for exactly one thing — "a scheduled 06:30 PT run
  of propose only. It writes one proposal comment and moves nothing; the drain
  still needs my Approve. The rest of D5 stands." The run takes about eight
  minutes, so DRE-4677 moved it earlier: the proposal has to be on the card
  before the 06:30 briefing is assembled. **Moved to 06:00 PT by DRE-4969
  (2026-09-27):** on 2026-09-26 the proposal posted at 06:31 PT, after its
  target, and the verify step its epic adds to the groom puts another four to
  six minutes on the run. The crons moved from a quarter past the hour to the
  hour; the 06:30 briefing target is unchanged.
- **The weekly replay (DRE-6648, green-lit 2026-10-25, built by DRE-7975):**
  D5 is widened by exactly one more run — the Sunday job,
  `.github/workflows/groom-week.yml` ([groom-week.md](groom-week.md)), whose
  `replay-main` job replays the stored replay set on `main` once a week. It
  calls the groomer with the literals `mode: propose`, `judgement: "off"`,
  `pipeline_ref: main` and
  `replay: tests/fixtures/groom-replay-cases/replay-set.json`, and with no
  `card`. A replay posts to no card, writes no receipt, moves no card and
  drains nothing: the `post` job posts to no card whatever `card` says, and a
  drain with `replay` set refuses before any write (DRE-7239, DRE-7242). The
  CEO's green light of DRE-6648, the day it entered In Progress, is that
  decision.

So `.github/workflows/self-groomer.yml` carries three triggers:

- **`workflow_dispatch`** — a person at Actions. It offers every input — lane,
  capacity, priority, `judgement`, `dry_run` — and either mode.
- **`repository_dispatch`, type `groom-drain`** — the CEO's Approve on the
  console. `client_payload` is `{"card": "DRE-N", "proposal": "<12-hex id>"}`
  and only `card` is read. On this event `mode` is the literal `drain` whatever
  the payload carries, and `judgement` is `off` — a drain makes no model call.
  It is a `repository_dispatch` rather than a `workflow_dispatch` because the
  dispatching App holds `contents: write` and no Actions permission
  (DRE-3001), which is the same path the relay already fires `agent-execute`
  down.
- **`schedule`, 06:00 PT every day, behind a gate** — `propose` only. GitHub's
  cron is UTC with no timezone field, so the file carries two lines,
  `0 13 * * *` and `0 14 * * *`; every day both fire and exactly one is 06:00
  on the Pacific clock. A `gate` job runs `scripts/groom_schedule_gate.py`
  (DRE-4688), which reads the PT clock and the standing card named by the
  `GROOM_PROPOSAL_CARD` repository variable:
  - outside the 06:00–06:59 PT hour — the other cron of the pair — it answers
    `go=false`, and the run stays green;
  - inside that hour with the card open, it answers `go=true`, and the
    `schedule` job calls the groomer with `mode: propose`,
    `judgement: "on"`, `capacity: "20"`, priority
    `agent-bureau,bureau-pipeline,portico`, and the standing card;
  - inside that hour with no card to post to — the variable empty, or naming a
    card that is Done or Canceled, or unreadable — it exits 1. That red run is
    the designed loud refusal: its log names the card and the state it found.

  Every input of the scheduled job is a literal or a repository variable, so
  nothing a person or a payload sets can reach it, and `mode` is the literal
  `propose`. `tests/test_groomer_wiring.py` walks every scheduled workflow in
  the repo and fails if any other scheduled job calls `groomer.yml` — but the
  weekly replay, `groom-week.yml`'s `replay-main`, held to its four literals
  and to passing no `card`, and the sandbox groom proposal below,
  `self-groomer.yml`'s `sandbox`, held to `mode: propose` and
  `sandbox: "true"`.

**The sandbox groom proposal (DRE-8782)** is the morning's second proposal,
made for the groomer's memory proofs (DRE-8331, DRE-8333, DRE-8335,
DRE-8357), whose presses land on sandbox cards and never on real ones. After
the real proposal, in the same gated 06:00–06:59 PT hour, the `sandbox` job
calls the groomer with `mode: propose` and `sandbox: "true"`: the run reads
only the lane's cards labeled `repo:agent-bureau-demo`, judges the proof
runs' sandbox fixtures rather than leaving them out (the DRE-7783 exclusion
is the real proposal's rule, and those fixtures are what this one grooms),
never lists the sandbox groom card itself, and posts on that card,
DRE-8780. The card is named in committed config,
`config/groom-sandbox.json`, which the gate reads through
`scripts/groom_sandbox.py card` — never a repo variable, because a proof run
cannot read one. A sandbox proposal is never drained: a `drain` with
`sandbox` set refuses before any write, and `groomer.py drain` refuses the
sandbox groom card outright. Its failure neither fails nor holds the real
proposal. The real proposal, with `sandbox` off, leaves every card labeled
`repo:agent-bureau-demo` where it is (DRE-9563): verify excludes it from the
Planning list and its spares as `sandbox card, groomed by the sandbox groom
proposal`, `propose` refuses it a Cancel row from every writer and lists it
under `cancels_refused` with that reason, and the drain holds it back if an
approved proposal posted before that change names it. `_build` tells
`propose` which proposal it builds — `sandbox=True` on a sandbox run only,
handed to both of `verify_proposal`'s proposals — so the sandbox proposal
still cancels its own superseded demo card. Over a lane with no such card a
real run is exactly what it was.

The cost D5 stated — on demand means it runs when someone remembers, and
anything relying on remembering eventually does not happen — no longer applies
to the proposal: it is on the standing card every morning without anyone
remembering to ask for it. What still waits for a person is the decision: a
proposal moves nothing until the CEO approves it, and the drain it starts is
the same Approve-fired `groom-drain` as before.

**The audit D5 was waiting for is DRE-3151**: the two readings —
`--no-judgement` and the ranked read — over one population, compared card by
card. Its scored record is [groomer-judged-batch.md](groomer-judged-batch.md),
and the first batch is written up in
[groomer-first-batch.md](groomer-first-batch.md). What runs on the clock is the
proposal alone: the ranked read's calls are still read by the CEO before any
card moves, because the only thing that moves a card is his Approve.

## On cycles

Assigning cards to cycles is not a return to sprint planning. The cycle is the OKR heartbeat — a reporting rhythm, not a capacity commitment — and it still reports what moved. What the groomer needs from it is a native container for an ORDER, which Linear already has and nobody has to build.

`--capacity` is how much is proposed at a time, not a velocity estimate. A unit
larger than the capacity gets a cycle to itself rather than being cut in half.

Every card is given a cycle except one the read declined to place: what that
card is owed is a person, not a fortnight, so it carries no cycle and is listed
under "Could not rank". No card is left unscheduled for its age (DRE-4725).

## What it cannot see

Collision detection reads the files a card *names*, in backticks, and compares
them by basename within ONE repo — `package.json` in portico and `package.json`
in agent-bureau are different files that can never conflict. Three limits come
out of that, and all three are printed in every proposal rather than left
implicit:

- **a card that names no files** is listed as unreadable — five of the eight
  collisions the Forms review (DRE-2649) found are invisible for exactly this
  reason;
- **a path cited by more than twelve cards** is read as reference, not
  ownership. Nineteen live cards carry a branch-rule banner naming
  `linear-sync.yml`; none of them edits it. The threshold is tuned against the
  live population — at 5 it discarded a file the Forms review named as a real
  collision;
- **constraints that point both ways** (a collision says A first, a relation
  says B first) cannot both be honoured. The ranked order wins and every
  dropped constraint is reported, because two cards that each have to go first
  is a planning question, not an ordering one.

The ranked read has its own stated limits, and they are on the page too:

- **it reads a census, not the cards.** Each card travels as its id, title,
  labels, priority, age in days and the first two lines of its description —
  not bodies, not comments, not linked documents. The whole population goes in
  ONE prompt, and what decides a batch is what a card is FOR, which is on its
  first lines or is not written down anywhere;
- **the receipt line says what it ran against** — the model that answered, the
  number of cards, and the counts of epics in flight, merged PRs and closed
  cards in the context pack. A pack section that was capped says both
  numbers on the header — how many rows the ranking read and how many there
  were, as `the newest 40 of 2,539 merged PRs (titles only)` — and the
  proposal JSON carries both under `judgement.pack.cuts`, one
  `{"kept", "of"}` per capped section (DRE-6641). A proposal written before
  `cuts` existed says its one count, as it always did;
- **a context signal nobody could read is UNKNOWN, never a number** (DRE-3329).
  A source that fails — the merged-PR search with no `GH_TOKEN`, say — is
  named unread in the pack with the reason, carries no count in the proposal
  JSON, and reads on the page as `UNKNOWN merged PRs (could not be read this
  run)`. The prompt says the same thing to the model, so an unreadable signal
  never becomes a real input with a wrong value. A section that WAS read and
  held nothing is still `0`: "nothing merged" and "we could not ask" are
  different facts and get different renderings (`standards/console-honesty.md`
  rule 2);
- **the merged PRs are read with the Bureau App's tokens, one per owner, by
  real merge date** (DRE-4964, DRE-5746). An App installation token sees one
  installation, and the one token the groom job used to mint — with no
  `owner:` — saw dreadnought-foundry alone: the 2026-10-05 header's 940
  merged PRs were that one owner's, and EveryBite and DeltaSolv were unread
  every morning. So `groomer.yml` mints one read-only token per owner in
  `config/repo-map.json` (contents and pull requests, read), from the two
  secrets the lookup legs mint from, one step per owner because a job cannot
  loop steps, and hands each to the Groom step under the name
  `groom_context.token_env` derives: `GH_TOKEN` for the pipeline's own owner,
  so nothing else that reads it moves, and `GH_TOKEN_<OWNER>` for the others
  (`GH_TOKEN_EVERYBITE`, `GH_TOKEN_DELTASOLV`). `tests/test_groomer_wiring.py`
  reads the map and fails when an owner has no mint step or no env name, so a
  fourth owner onboarded into the map is minted for rather than silently
  unread. The read searches `is:pr is:merged` per owner, on that owner's
  token, dates each row by `pull_request.merged_at` —
  never by when the PR was opened — follows every page, and reports the
  search's own `total_count`, so the count holds past the 40 rows the model
  reads and past the search's 1,000-result ceiling. An owner with no token, a
  mint that failed, or an installation that cannot see it is named unread
  with the reason (`merged_prs:<owner>` in the proposal JSON, and by name in
  the prompt) and adds nothing to the count — it is never searched and
  counted as 0;
- **a cut answer is said out loud.** The one call is sized off the census, and
  when the answer comes back at that ceiling the receipt line says so, names
  the budget, and counts the cards the cut cost — they appear under "Could not
  rank — needs a person" rather than looking like cards the model declined to
  rank (DRE-3259);
- **a run that answered says how many cards it ranked** (DRE-3331). The first
  proposal a model ever answered read `Ranked by claude-fable-5-1 … in 1 call
  over 260 cards` and put 204 of them under "Could not rank". Nothing in that
  line was false: the model had answered for all 260, Claude Code had carried
  the answer across several API requests when it ran past the output budget, and
  the run had read only the last one — the plain `--output-format json`
  envelope's `result` is the last message's text alone. The transport now reads
  the stream and joins every piece; the receipt line, the proposal JSON and the
  `🧠 model-attempt:` comment all say `N of M cards ranked` with the rest
  accounted for (the model declined, never reached, unreadable, over the
  ceiling); a joined answer says how many pieces it came in; and the raw answer
  is kept as `judgement-answer.txt` in the run artifact, because the run that
  found this kept nothing. The budget also learned that the model's thinking is
  billed against it — 36,402 of 46,640 output tokens on the 263-card lane — so
  it is sized for thinking and text both, and the ceiling is 64,000.

The second critic's cross-epic sight (DRE-2721, D3) catches what the groomer
missed. That is a backstop, not a duplicate: the groomer prevents the collision
when the batch is formed, the critic catches the ones it could not see. If the
critic never finds one the groomer missed, this check can narrow.
