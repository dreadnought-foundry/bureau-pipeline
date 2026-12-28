# ADR: red-main auto-repair — the build fixes itself instead of a human

- **Status:** Accepted — 2026-07-11 (CEO sign-off on DRE-1925). Built by
  DRE-1927 (the build card under the
  [DRE-1923](https://linear.app/dreadnoughtfoundry/issue/DRE-1923) epic):
  `.github/workflows/red-main-repair.yml` + `scripts/red_main_repair.py` +
  `scripts/repair_context.py`.
- **Date:** 2026-07-11
- **Cards:** DRE-1925 (this design), DRE-1923 (the build it gates)

## Context

When `main` CI goes red in a product repo, every agent branched after that
point builds on a broken base, the merge gate (rightly) stops merging, and
the fleet stalls until a human notices. The pipeline already self-heals
individual *runs* (the medic retries transient flakes once, then diagnoses)
and individual *PRs* (agent-fix answers REQUEST_CHANGES and conflicts) — but
nothing forward-fixes a red `main` itself. That gap is currently a human's
pager.

An agent that edits `main` to go green is **sensitive**: the obvious failure
modes are an agent that guts tests to make them pass, a repair loop that
burns quota re-fighting an unfixable failure, two repairs clobbering each
other, and repair traffic starving normal card dispatch. Each gets a
concrete mechanism below — that is the point of this ADR existing before any
build.

## Decision — trigger

Event-driven off the existing `workflow_run` rail, exactly like the medic
and the merge gate: the repair workflow fires on the product repo's CI
workflow completing with `conclusion == 'failure'` AND
`head_branch == <default branch>`. **No new polling loop** is added — the
reconcile sweep stays the only scheduled job in the system, and it gains no
repair duties.

A failure on any non-default branch is out of scope: branch CI failures
already route through agent-fix (critic rejections) and the medic (run
crashes).

**Amendment 2026-08-29 (DRE-2820) — the watched set is derived, never
remembered.** "The product repo's CI workflow" was written when there was one
of them, and the stub encoded that as a literal: `workflows: [Pipeline Tests]`.
DRE-2726 then shipped the lane-contract harness as its own workflow
("Integration Harness"), nobody added it, and on 2026-08-29 the harness sat red
on `main` for fourteen hours while every Red-Main Repair run concluded
`skipped` — including the one three minutes after the failure. Two approved PRs
inherited the breakage and one fix agent spent attempts on a check that was
never its fault.

So the rule is now plural and mechanical: **every** workflow that validates a
commit on the default branch is on the repair rail, and every workflow that can
merely RUN on the default branch is watched by something — the repair rail for
a red commit, the medic for a crashed run. `scripts/check_workflow_watchers.py`
derives both populations from the workflow files and fails Pipeline Tests when
one is unwatched, so adding a workflow with no watcher cannot pass quietly. The
exemptions are declared with their reasons: nothing watches the medic,
because a medic that watched itself is the crash-loop guardrail 2 forbids; and
Shadow Replay (DRE-7197) is in `NOT_WATCHED`, because its red run is read by
the operator from its report and a retry would spend another batch of reviewer
runs. So is the notice door's smoke (DRE-7451): the operator dispatches it and
reads its log, and it files no card on any path, which a medic watching it
would undo.

## Decision — fix flow

1. **Classify first, dispatch second.** Before any agent spins up, the
   workflow pulls the failed run's logs (`gh run view --log-failed`, the
   medic's exact pattern) and classifies them with
   `scripts/medic_classify.py`-style rules — see guardrail 2. Only a *real
   code/test failure* proceeds; infra noise backs off.
2. **Scoped fix agent, forward-fix only.** The repair agent receives the
   failing job logs and the failing head SHA as context. It fixes *forward*
   on a branch (`repair/DRE-<n>-<sha12>` since the DRE-3533 amendment below,
   `repair/<failing-sha>` when no card could be filed): never a push to
   `main`, never a
   force-push, never a blind revert. If the offending commit should be
   reverted, the revert itself ships as a reviewed PR like any other change.
3. **A normal PR through the normal gates.** The repair PR is authored by
   the worker identity (`agent-bureau-bot`), reviewed by the adversarial
   critic (qa-review), and merged only by the qa identity
   (`agent-bureau-qa-bot`) on CI green + verdict APPROVE. Author ≠ merger is
   enforced by different GitHub App identities, not policy — the repair
   agent structurally cannot merge its own fix. When the agent pushes its
   branch and stops before opening the PR, the workflow's Report step opens
   it from that branch on the same worker token (`scripts/repair_finish.py`,
   DRE-6525) — same author, same critic, same gate.
4. **Escalate when unsure.** If the agent cannot confidently produce a fix
   (ambiguous cause, a product-behavior choice, a destructive-looking
   remedy), it opens no PR and writes a plain-English question, which the
   workflow raises as the CRITICAL console alert
   `red_main:<repo>:needs_decision` (DRE-7454). It used to file the
   question as a card parked in **Triage**, the lane for a card that went
   wrong (DRE-2722); every one of those filed in the 30 days to 2026-10-16
   ended Canceled. The card is now only the notice client's fallback, filed
   when the console door cannot be reached. A
   confused repair agent asking beats a confident one guessing on `main`.

## Guardrail 1 — no test-gutting

The #1 danger: an agent that makes CI green by weakening or deleting the
tests that caught the breakage. Mechanisms, layered:

- **The critic reviews every repair PR** — repair gets no review bypass of
  any kind. The qa-review context for a repair PR additionally includes the
  ORIGINAL failing job log, so the critic judges "does this diff fix what
  actually failed" — not just "is this diff plausible."
- **Test-touching diffs are mechanically flagged.** Repair PRs are
  identifiable by branch prefix (`repair/`); a deterministic path check (the
  `check_tdd_commits.py` classifier pattern) marks any repair diff that
  edits or deletes files under the repo's test tree, and that flag is
  surfaced into the critic's context as a mandatory finding to resolve.
- **The stale-test rule.** The fix agent's brief requires it to classify
  each failure as "test is stale → update the test" vs "code is broken →
  fix the code," and to state that claim in the PR body with the log
  evidence. The critic verifies the claim against the same log. Any diff
  that weakens an assertion, loosens a tolerance, adds a skip/xfail, or
  deletes a test WITHOUT a verified stale-test justification earns
  **REQUEST_CHANGES** — the critic's standing instruction for repair PRs is
  that going green by silencing the signal is the failure mode it exists to
  catch.
- **Default posture: code-only diffs.** A forward-fix that touches zero test
  files is the expected shape; anything else is the exception that must
  justify itself.

## Guardrail 2 — no crash-loop

We lived the 2026-06-28 medic↔critic quota crash-loop (six PRs stuck,
the bot's GitHub quota burned twice). Repair must not rebuild it:

- **Classify before acting.** The same discipline `scripts/medic_classify.py`
  encodes (DRE-1921) applies at the repair trigger: a failure whose logs
  carry an infra fingerprint — rate-limit signatures, auth/startup death,
  runner flake — is NOT a code failure a fix agent can fix. On infra: the
  repair workflow **backs off** entirely (no agent, no retry — the medic
  already owns the retry-once for transient flakes; on a rate-limit, the
  window resetting is the fix).
  - **A blocked harness is an infra fingerprint too.** The medic's signatures
    are GitHub-shaped, and the trunk's other prover is the integration
    harness, whose sandbox has its own quotas. When the sandbox's machinery
    dies mid-run the driver stops and writes its block receipt
    (`promote_channel.BLOCKED_MARKER`, DRE-3076) — *this commit is NOT proven
    and NOT disproven; the next run re-proves it*. That is the opposite of a
    verdict, so it dispatches nothing. Run 34258403698 predates the clause:
    the sandbox's reconcile sweep died on Linear's hourly quota, no medic
    signature matched (`\brate limit\b` does not match "rate limited", and
    the quota was Linear's), and a repair agent was spent on a commit whose
    diff was thirteen `runs-on:` lines. The receipt is believed only from the
    harness's own run — the unit suite carries the same string in fixtures,
    and a red unit suite is precisely what a fix agent is for.
  - **A timeout is an infra fingerprint exactly ONCE (DRE-4674).** The clock
    running out looks like the weather and sometimes is, so a lone timeout
    still backs off. The SAME step timing out again is the code — the work
    outgrew the limit, and no amount of waiting fixes that. "The same step"
    is the same workflow file path, the same job name and the same step name,
    compared exactly, over a window of this run's previous attempt plus the
    3 most recent completed runs of that workflow on the default branch;
    `scripts/repair_history.py` fetches that window into
    `/tmp/repair-history.json` before the decision reads it, and a fetch that
    fails writes a marker the decision reads as "no history", never as
    "repeated". A repeat dispatches, and the decision carries the job, the
    step, the limit and the commits it timed out on into the agent's prompt
    and into the budget-exhausted alert. Portico's `main` failed
    `infra — typecheck & test` on four commits in a row from 2026-09-22 19:40
    PT, each retried once, every time on *The action 'Test' has timed out
    after 12 minutes*; the loop read all eight runs as infrastructure, started
    nothing, and the red main surfaced ~12 hours later when a person asked.
  - **A test's name is not an infra fingerprint (DRE-6522).** The signatures
    are matched only against the lines the run itself said —
    `reviewer_environment.message_lines`, the filter DRE-5272 wrote, which
    drops quotations and every line a test runner wrote about a test (a
    `path.py::name PASSED` line, a `FAILED path.py::name - …` summary, an
    `E   …` explanation). A parametrized test id carries a whole rate-limit
    line in its brackets: on 2026-10-09 five passing ids in Pipeline Tests
    run 38000926514 read as infrastructure, the medic read a sixth as a
    Linear rate limit, and `main` sat red for 36 minutes with nothing
    working on it. The medic's three line readers read through the same
    filter. An `infra-backoff` now prints the signature that matched and the
    line it matched on, cut to 200 characters, so a backoff is explained by
    its own run.
- **A failure main has already moved past is superseded (DRE-5069).** When
  a run of the same workflow on the default branch — created after the
  failed run, on another commit — concluded `success`, the fault is gone
  however it was fixed, and the decision is `superseded`: no card, no agent,
  ahead of the budget. "After" is the record's own `created_at` (a re-run
  keeps it), never a comparison of sha strings, and it is read off the same
  listing `repair_history.py` already makes. A later run still in progress,
  cancelled or failed changes nothing. On 2026-09-25 CI on the fork commit
  `56111d9` failed at 15:33 PT, twenty-one minutes after its fix merged,
  and two repair runs (36197298146 at 15:33 PT, 36202241737 at 16:45 PT)
  were spent on it — `already-repaired` only knew a merged `repair/*` PR as
  the fix.

  The rule is asked twice (DRE-5700): once by the decide step, before the
  agent, and again at the Report step when the agent says the fault is gone.
  A fix that merges while the agent works is invisible to the first asking,
  so the agent has a third ending beside the PR and the escalation — one line
  naming the fix in `/tmp/repair-superseded.txt`, no PR, nothing pushed. The
  Report step does not believe that line: it re-gathers the run listing with
  `repair_history.py gather` and asks the same `superseding_run` through
  `red_main_repair.py superseded`. A later green run on another commit ends
  the job green and closes the repair card this run filed through
  `repair_card.py close-superseded` (DRE-9217): Canceled, with one comment
  naming the green run and its PT time, and a card something else already
  finished left alone with a line in the log saying so. Before the cancel it
  runs `settle`'s flaky-test step (DRE-6870) — a test this card lists that an
  earlier Canceled repair card listed within 14 days gets its fix card first,
  named in the comment — because a card closed here is one the sweep never
  reads again. A close the board
  refuses warns and stays green, and `settle` (DRE-4411) closes the card on
  its next lap. Until then the card waited for the sweep — DRE-9216, filed
  at 17:22 PT on 2026-11-04, sat In Progress after its run ended superseded
  until a person canceled it at 17:29 PT. No such run, or a listing that
  could not be read, fails the run for the medic exactly as a dead agent
  does. The claim is verified
  rather than believed because the file is the only thing telling a finished
  agent from a dead one, and an agent that is wrong about main — or a run
  whose agent wrote the file and then misjudged — must not turn a red main
  green in the record. On 2026-10-03 repair run 37092915226 decided before
  any later run was green; its agent rightly found the red already fixed by
  DRE-5680 and opened nothing, and the Report step failed the run 41 seconds
  after main went green on 44eb259 — a medic retry, a failure card and a
  death receipt for a run that had done its job.
- **Bounded attempts, keyed by the failing SHA.** At most **2** repair
  attempts per distinct failing head SHA on `main`, tracked mechanically
  (the repair branch and its PR are the attempt record — no external state;
  both branch shapes count as the same repair). Budget exhausted → stop and raise the plain-English
  CRITICAL console alert `red_main:<repo>:budget_exhausted` for a human
  (DRE-7454; a Triage card before, and still the fallback when the console
  door cannot be reached); never a third swing at the same wall. The
  console's one row per key is the duplicate suppression while the alert is
  open. The workflow's `clear-notices` job closes both red-main alerts, with
  the all-clear copy, when a watched workflow's run on the default branch
  concludes `success` on the commit that is still its tip and no other run
  on that commit is red or unfinished (`scripts/red_main_clear.py`). A late
  or re-run green run on an older commit closes nothing.
- **Repair never watches itself.** The trigger is the product repo's CI on
  the default branch only — a repair run's own failure routes through the
  existing medic, and a repair PR's review rejections route through the
  existing agent-fix loop with its existing budgets (the review loop's
  convergence budget — two consecutive rounds without progress when one of
  them declared circling, three when none of them said either way
  (DRE-6533), six attempts ceiling, DRE-2817, which replaced the flat 3 attempts this ADR was written
  against; 5 conflict rounds; then human hold). No new retry loop is
  introduced anywhere.

## Guardrail 3 — concurrency lock

One repair in flight per repo (the DRE-1803 concurrent-clobber lesson —
two agents converging on the same target destroy each other's work):

- **Actions `concurrency` group** `red-main-repair-<repo>` with
  `cancel-in-progress: false` serializes the trigger itself.
- **Liveness check before dispatch** (the DRE-2032 pattern): if our own open
  `repair/*` PR or a live repair run already exists for this repo, a new
  failure event is a **no-op** — the in-flight repair's merge will re-run
  CI on `main` and either clear the newer failure or produce a fresh event
  to handle next.
- **Repair beside a repair this failure holds up (DRE-7726):** the one
  exception to the liveness check. Its reason fails exactly when the
  in-flight repair cannot merge *because of* the newer failure. On
  2026-10-19 Integration Harness went red at `e46fd777ef31` (run
  39302814695) at 11:28 AM PT and DRE-7673's repair opened #1184; Pipeline
  Tests went red at `cc78ed494e02` (run 39315663679) at 1:00 PM PT. Red-Main
  Repair runs 39324487919 (2:03 PM PT) and 39327650023 (2:27 PM PT) both
  answered `repair-in-flight`, while #1184's own Pipeline Tests run at its
  head (39321679250) concluded its part 4 job `failure` at 2:07 PM PT on the
  same durations floor — the run itself went on until 2:46 PM PT. The open
  repair waited on the red check whose repair it held back, and the channel
  stalled until a person stepped in (DRE-7725). So the lock gives way when
  **every** open `repair/*` pull request of our own targets another workflow (the run
  its body's `Failed run:` line names) and has at least one job of this
  workflow's newest `pull_request` run at its head concluded `failure` —
  jobs, not the run's conclusion, which at 2:27 PM did not exist yet. The
  match is by workflow id, never by check name: a part's name moves with
  the partition. The repair dispatched is an ordinary one, on its own branch
  and its own pull request, beside the in-flight one — never folded into it,
  which would be a second agent on a branch someone else owns (the DRE-1803
  clobber this lock exists to prevent). The harness does not run on pull
  requests (DRE-4149), so the beside-repair goes green and merges on its
  own, and the stale-merge-ref refresh (DRE-3138) brings the in-flight one
  up to date with the fixed `main`. The concurrency group still runs one
  repair job at a time, the two-attempt budget per failing commit is
  unchanged, every rule after the lock still applies, and no workflow ever
  has two open repairs aimed at it. Anything unreadable — a body with no
  `Failed run:` line, a read that never comes back, a missing or malformed
  file — keeps the lock.
- **Debounce by SHA:** multiple failing `workflow_run` events off the same
  failing head SHA (matrix jobs, re-runs) collapse into one repair — a
  repair branch for that SHA already existing makes the duplicate event
  a no-op.
- **Finish what was pushed and left (DRE-6526):** the one exception to the
  debounce. A repair branch for that SHA that is ahead of the default branch,
  with no pull request of any state on it, is a fix the agent pushed before
  it ended without opening the pull request. The decision answers
  `finish-unlanded` (no agent), and the workflow opens that pull request
  through the Report step's helper, `scripts/repair_finish.py` (DRE-6525).
  The evidence: on 2026-10-09 the agent of Red-Main Repair run 38003951327
  pushed `repair/DRE-6511-bcb36adf6037`, one commit ahead of `main`, and
  stopped; the medic's 16:24 PT retry (attempt 2) answered `duplicate-event`
  and opened nothing, and the branch would have counted as one attempt
  forever. A comparison that cannot be read keeps the debounce: nothing is
  opened on a branch nobody could compare.

## Guardrail 4 — quota isolation

Repair traffic must never starve card dispatch (the same 5,000 req/hr
installation buckets the 2026-06-28 incident exhausted):

- **Mint through the dispatch pool.** The repair worker token is selected by
  `scripts/dispatch_pool.py` (DRE-2013) with pool key `repair:<failing-sha>`
  — the selector ranks on the meter the runner is actually charged against
  (DRE-4290) and steers repair onto a bucket with headroom, away from
  whichever bucket card dispatch is currently draining.
- **Bounded by construction.** Guardrails 2 and 3 cap total repair traffic
  at one in-flight repair per repo with ≤2 attempts per failure — repair
  cannot generate the unbounded call volume that starvation requires. If
  measured contention appears anyway, the escalation path is a dedicated
  pool slot for repair (a fifth App is $0), not a bigger share of the shared
  buckets.

## Alternatives considered

- **Auto-revert the offending commit directly on `main`.** Rejected: a
  direct push bypasses the critic and the two-robot split, and a blind
  revert can destroy a mostly-good merge. Forward-fix through a reviewed PR
  keeps every safety property we already trust; a revert is still available
  *as* that PR when it is the right fix.
- **A polling sweep for red `main`.** Rejected: the `workflow_run` event
  already exists, fires immediately, and adds zero scheduled load. Polling
  is how the 2026-06-28 class of loop gets rebuilt.
- **Let the medic grow this.** Rejected: the medic's contract is
  run-level triage (retry/diagnose), deliberately code-blind. Writing a fix
  is an engineer-agent job with engineer-agent gates.

## Consequences

- A red `main` gets a candidate fix PR within one agent-run of the failure,
  with a human needed only when the agent escalates or the attempt budget
  exhausts.
- The critic's workload grows by one PR per `main` breakage — the price of
  never merging an unreviewed repair.
- The build card (DRE-1923) implements exactly the mechanisms named here;
  divergence requires updating this ADR first (the pin-test
  `tests/test_adr_red_main_auto_repair.py` holds the two in lockstep).

## Amendment — 2026-09-10 (DRE-3533): the repair files its card first

This ADR shipped with the repair PR deliberately cardless, and that was
wrong in one specific way: **the card id in the head ref is what the rest of
the pipeline reads.** `linear-sync` closes a card on merge by finding
`DRE-<n>` there; the console shows a pull request's card the same way. A
`repair/<failing-sha>` ref carries none, so a repair PR showed no card,
closed no card, and nothing on the board recorded that the repair had
happened. PR #340 (2026-09-09) is the case that made it plain — a real fix
for a real outage, invisible to the board, its bookkeeping filed by hand.

The amendment, mechanically:

- **The card is filed BEFORE the agent runs**, by `scripts/repair_card.py`
  through the same `linear_ops` create seam every other machine-filed card
  uses: titled for the workflow and the failing commit (never the run id —
  attempt 2 is a different run at the same commit and must find the first
  attempt's card), labelled `repo:<slug>`, `initiative:bureau`, `Bug`,
  `hand-built` and the engineer role, landed in **In Progress**.
- **Never `Todo`.** A card entering Todo is dispatched by the relay, which
  would put a second agent on work an agent is already doing. The repair is
  in flight before the card exists, so it is filed where the work is, and
  the `WORKBENCH` routing verdict — stamped through
  `routing_verdict.stamp_card`, the one writer of that vocabulary — says the
  fleet has nothing to dispatch for it.
- **The branch names the card:** `repair/DRE-<n>-<sha12>`, `-2` on the
  second attempt. Every `repair/*` matcher is unchanged and still matches.
- **A Linear failure never blocks a repair.** Main being red outranks the
  bookkeeping: the loop falls back to `repair/<failing-sha>`, the PR opens,
  and its body says the card is owed. Every reader of these refs therefore
  still accepts both shapes.

## Sign-off

CEO sign-off is captured on DRE-1925 in Linear (2026-07-11); this ADR is
**Accepted** and the DRE-1923 build is unblocked.
