# ADR: the incidents behind the planner brief's rules

- **Status:** Accepted — 2026-12-07, epic
  [DRE-9620](https://linear.app/dreadnoughtfoundry/issue/DRE-9620): the
  planner's instructions state each rule once, with one sentence of why.
- **Date:** 2026-12-07
- **Cards:** [DRE-9684](https://linear.app/dreadnoughtfoundry/issue/DRE-9684)
  (the first half of `briefs/planner.md`) and
  [DRE-9685](https://linear.app/dreadnoughtfoundry/issue/DRE-9685) (the second
  half, from `## Every epic ends with a proof card` to the end, whose stories
  follow the first half's).

## Context

`briefs/planner.md` ran to 10,940 words at 74ee2b8. Much of that length was
restatement — rules the standards in the planner's assembled context already
state — and the rest was "Bureau origin" stories: the incident that taught
each rule, told in full beside the rule. Epic DRE-9620 shortens the planner's
instructions so that each rule appears once, at the heading where it applies,
with one sentence of reason.

The stories are still worth keeping. They are why a rule exists, and the
first thing to read before anyone proposes dropping one. They moved here, one
section per incident, and each rule in the brief cites its section as
`(adr-planner-brief-incidents.md, DRE-<n>)`.

Three stories the brief told are not copied here, because a standard in
the planner's context already tells them, and the brief cites the standard:

- **DRE-3164** — thirteen build cards and one proof naming every one:
  `standards/card-quality.md`, `When a plan is two epics — the
  observation-gated seam`, tell 4 and its worked example.
- **DRE-2837 and DRE-2838** — clean splits whose pull requests went `DIRTY` on
  merge order alone: `standards/card-quality.md`, `When a card is too big for
  one run`, tell 6.
- **DRE-6603** — nine proofs open on 2026-10-10 over criteria no proof run
  could observe: `standards/card-quality.md`, the section its DRE-6603 heading
  opens, under `Every epic ends with a proof card`.

## DRE-608 — two sub-issues invented two names for one string

DRE-608 to DRE-611 were cut as parallel sub-issues, and some of them wrote the
same string. No description fixed it, so the parallel agents invented
diverging names, the integration failed, and the cards were reworked.

**The rule it taught:** a string two sub-issues both write is a contract, and
it is defined identically, word for word, in both descriptions.

## DRE-1572 — a card mandated a name that had already shipped

On 2026-06-15 the foundation card DRE-1572 of epic DRE-1571 mandated a GraphQL
`type Alert`, an `alerts` query and `console/backend/alerts.py`. All three had
already shipped with DRE-1569. A GraphQL schema cannot hold two `type Alert`
definitions, so the card was impossible as written: it looped and was blocked
five times.

**The rule it taught:** before a name is fenced as a contract shared across
cards, the target repo's `main` is searched for it, and a name already taken
is replaced with a distinct namespace.

## DRE-1537 — a prose dependency left an epic looking almost done

On 2026-06-14 DRE-1537's description said "do NOT begin until the tenant
Members & Roles work lands" as a sentence, with no `blockedBy` relation behind
it. The gate reads relations only, so epic DRE-1530 reported as almost done
while it was in fact waiting on DRE-1545 and DRE-1546, and the reconcile and
auto-close logic could have closed it on that reading.

**The rule it taught:** a dependency is a real `blockedBy` relation, and it
matters most across epics, where the board has no other way to know.

## DRE-1277 — five sibling cards edited one gallery index

On 2026-06-12 five sibling component cards under one epic each appended to
the same gallery index and export barrel. Every merge conflicted the siblings
still open: PR #1348 went `DIRTY` twice and burned two conflict-resolution
rounds.

**The rule it taught:** when every card would append to one shared file, the
decomposition is wrong — make registration convention-based so later cards
only add files, or declare the chain with `**Blocked by:**` lines.

## DRE-1442 — parallel cards each wrote the shared config their own way

On 2026-06-15 the marketing-website epic DRE-1442 was cut as "file-disjoint,
parallel", but several of its cards shared `tailwind.config.ts`. They built in
parallel, each wrote the file differently, and PR #1600 looped `CONFLICTING`
for hours as siblings re-collided on that one file.

**The rule it taught:** a shared file that must stay one canonical file — a
config, theme, schema or types module — gets a foundation card that owns and
fully establishes it first, and every card that touches it is blocked on that
card.

## DRE-3278 — the brief carried a retired rule for two months

The Operator-card convention — that work in the pipeline repo was
operator-only — was retired on 2026-07-11, and the planner brief kept saying
the opposite for two more months. On 2026-09-06 the planner filed DRE-3275, a
`config/pipeline-acts.json` row and a `linear_ops.py` helper, both files in
the pipeline repo, as an operator card labeled `repo:agent-bureau`. The
operator corrected it by hand before approval. Five pipeline cards were
agent-built that same day: DRE-3241, DRE-3236, DRE-3263, DRE-3266 and
DRE-3148. DRE-3278 removed the rule.

**The rule it taught:** a card whose files live in `bureau-pipeline` is an
ordinary fleet card labeled `repo:bureau-pipeline`; what makes work
operator-only is the kind of act, never the repository.

## DRE-1477 — UI was built from text alone

Before DRE-1477 and DRE-1478, agents built UI cards from the card's words
alone, and the critic could check the copy but not the layout, structure or
spacing against anything.

**The rule it taught:** a UI card carries a `**Design:**` line naming the exact
design artifact, so the builder builds to it and the critic reads the same
image against the diff.

## DeltaSolv gap audit, 2026-07-13 — an epic closed with screens never carded

The DeltaSolv gap audit of 2026-07-13 found about 67 designed screens that no
card had ever named, under an epic that had closed anyway. Nothing in the plan
had said they were left out, so nobody had decided to leave them out.

**The rule it taught:** an epic with a design contract accounts for every
designed surface — a card with a `**Design:**` ref, or a `deferred:` line with
a reason the CEO can read and veto. `standards/design-parity.md` states it.

## DRE-7711 — six sandbox tasks waited on a person

DRE-7711's six sandbox tasks (`createTask`) waited on a person from
2026-10-19, although creating them was a press on the sandbox project
`agent-bureau-demo` — a press the proof run makes itself, as the console
proof-reader. Tasks later retired under Loops (DRE-8704), and the task presses
left the list; `briefs/proof.md` tells the same story from the proof run's
side.

**The rule it taught:** a press on the standard's sandbox list, on a PROOF
labeled `repo:agent-bureau`, is written as a `Sandbox press:` criterion the run
makes, never as a step for a person; the plan critic refuses one sent to a
person (DRE-7779).

## DRE-6597 — a bare log filter read nothing that was there

DRE-6597's PROOF card prescribed the CloudWatch Logs read
`--filter-pattern system-alert`, written bare. On 2026-10-10 that pattern read
0 events where the quoted form, `'"system-alert"'`, read 2 over the same
window, so the row recorded an absence that was not real. `briefs/proof.md` has
the measurement.

**The rule it taught:** a log read a card prescribes is a quoted phrase, never
a bare pattern holding a hyphen, colon or other non-alphanumeric character,
and an empty read counts as none only after the same pattern form has found a
known-present line in a wider window (DRE-6778).

## DRE-3039 — the check computed a proof's verdict and stamped nothing

Before DRE-3039 the proof-card check computed the proof card's routing
verdict, printed it and stamped nothing. A child with no verdict promoted the
way every child did, so the sweep sent the proof card to an engineer agent the
moment its siblings reached Done, inheriting `agent:engineer` from
`subissue` — a build run dispatched to build the proof of its own siblings.

**The rule it taught:** a proof card wears no build role (it carries
`agent:ops`), and the check that computes its verdict is the one that writes
it, as the `🧭 routing-verdict` comment every other verdict uses; the planner
never stamps it.

## DRE-7600 — a plan approved for a held repo

On 2026-10-19 the CEO approved DRE-7600, a plan for a repo whose reconcile
stub had held `max_wip` at `0` since 2026-09-08. The plan named one hand step
and not the hold, so it sat with nothing built and nobody told.

**The rule it taught:** lifting a hold is a step only the CEO takes, so a plan
for a held repo names it in a `Step that needs the CEO:` paragraph, in the
question he answers before the work starts (DRE-7521, DRE-7752).

## DRE-5564 — a planner ended its turn on background helpers

On 2026-10-01 a planner started three background helpers and then ended its
turn "waiting on those before drafting the cards". In a headless run, ending
the turn ends the run, so the helpers' reports were read by nobody. The run
spent $5.17, created nothing, and cost an epic the CEO had moved up the line an
evening.

**The rule it taught:** a planner finishes the work it starts before its turn
ends, and helpers run in the foreground. The rule's home is the `Plan epic`
prompt's step 1, and every planner step in `.github/workflows/plan.yml` runs
with `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` set, which holds the re-plan
prompts that do not state it. A run that ends with no cards and no reason file
is escalated quoting the planner's last message.
