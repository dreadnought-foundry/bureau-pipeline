# bureau-pipeline

The Agent Bureau's pipeline, defined once. Every product repo
(EveryBite/atlas, dreadnought-foundry/deltasolv, …) runs the SAME eight
workflows from here via GitHub reusable workflows.
A change merged to `main` in this repo is live on the next trigger in every
repo pinned there — `@main` is the rolling channel, and only the canary
repos ride it. **The fleet pins `@stable`**, a moving tag this repo advances
by itself onto the newest `main` commit the integration harness has proved,
paired with `pipeline_ref: stable`. Hand-cut `vN` tags still exist and stay
the operator's to cut and move. See "Release channel" below.

```
Linear card → relay Lambda → repository_dispatch on the product repo
  → thin stub workflow in the product repo
  → reusable workflow HERE (agent-task, qa-review, merge-gate, agent-fix,
    medic, reconcile, plan, linear-sync)
```

CI is deliberately NOT here — `ci.yml` stays product-specific in each repo.

`release-train.yml` is a NINTH reusable workflow in the same shape (DRE-3167),
and it is not one of the eight above because no product repo consumes it yet:
its stub and the per-repo `.github/bureau/release.json` ship with DRE-3211. It
releases a repo's declared surfaces on the caller's own identity — the rules
are `scripts/release_train.py`, what a surface script owes is
`standards/release-train.md`, and the data is `docs/release-train.md`. This
repo declares one surface of its own, `pipeline-channel`, purely so deploy-lag
reads the `stable` channel like any other surface; the train never runs a
surface declared that way, and nothing about how this repo's own channel
advances (below) changes.

**The fleet's hours are one edit (DRE-4450).** They are declared once, as
`release_train.FLEET_WINDOW`, and the default is `always` — round the clock
(DRE-5266). A surface that omits `window` inherits it; one that declares a
different window keeps it and the train says on that surface's line that it
overrides the default. What wakes a train is its own stub: every CI
completion on the default branch, the train's re-arm, and the stub's own
05:00 PT crons — GitHub fires a `schedule:` only from the repo holding the
file and the train is `workflow_call`, so no cron can live in the train. The
fleet wake-up that once dispatched every stub at 05:00 PT from here only
duplicated those crons and is retired (DRE-6052).

## The lane contract (DRE-2726)

`config/lane-contract.json` declares every lane's entrance condition, exit
condition, permitted writers and the evidence that justifies occupancy — one
file, read by everything. The guard (`scripts/lane_scope.py`) takes its flow
from it, the sweep takes its stall windows from it, `docs/lane-contract.md` is
rendered from it, and the integration harness asserts the live Linear board
against it on every trunk commit: a state the contract does not name, or a lane
it names that does not exist, fails the harness.

Every clause carries `enforced_from: <phase>`. The harness asserts only clauses
whose phase has shipped, reports the rest as promises, and **fails when a
clause's phase has passed with nothing enforcing it** — so the file is a
schedule that checks itself, not a description that drifts.

    python3 scripts/lane_contract.py check --live   # the live board
    python3 scripts/lane_contract.py render         # rewrite the document

## Build by default; escalate by exception (DRE-1655)

The engineer agent (`agent-task.yml` + `briefs/engineer.md`) is **autonomous by
default**: it researches a card and, when confident, builds and ships it through
the normal PR → critic → merge gates with no human in the loop. It **stops and
asks only by exception** — on genuine uncertainty (ambiguous intent, a
risky/destructive change, or a business A-vs-B decision). When it stops it posts
a **plain-English question** as a Linear comment and parks the card in the
`Green Light` lane — the CEO's "needs you" queue, the same lane epics wait in
for plan approval (DRE-2776; an escalated card is waiting on a judgement, not
broken, so it does not belong in the broken-card lane); the CEO answers and
moves it back to `In Progress` to proceed or to `Queued` to drop it.
The critic + tests remain the correctness backstop on every merge.

There is **no propose-first hard stop**. An earlier design (a read-only
`propose.yml` pass, a `proposed` marker, and relay propose-vs-execute routing)
was built, then **shelved and retired** — it stalled overnight automation and
asked the CEO to approve technical approaches he can't evaluate. The
`propose.yml` workflow and its marker are gone. The relay routing WAS
deployed, though, and ran for about six weeks: it dispatched every ordinary
standalone card as `agent-propose`, an event type no workflow in the fleet
consumed, so those cards were logged as handled and silently never built
(DRE-1980; removed by agent-bureau PR #2008). The `fast-track` label was the
hand-workaround for that bug — the way to route a card past the dead gate —
not a convention: standalone cards do not need it, and nobody should re-add
it. Only the human "needs you" queue (now `Green Light`) and the console
surfacing of it are reused from the propose design.

## Break glass (DRE-2737)

`fast-track` is also the argument for designing one sanctioned exception. An
unenforceable rule with no sanctioned exception grows an unsanctioned one: the
choice is not between having an escape hatch and not having one, it is between
one we designed and one we discover later.

**The marker is `break-glass`**, applied by hand, in Linear, by the operator.
It satisfies the entrance condition for a build — the card-validation gate at
the start of a build lets the card through instead of returning it. Three properties make it a designed
exception rather than a hole (`scripts/break_glass.py` owns all three):

1. **Recorded, not undone.** A rule that fights an emergency loses the
   emergency and keeps the rule. The bounce is suppressed and the event is
   written to the card: a notice naming what was skipped, by whom, when, and
   what the card still owes, plus the `break-glass:used` receipt label.
2. **Repaid.** When the work merges, the card returns to `Planning` for the
   classification it skipped instead of going Done — both the `linear-sync`
   fast path and reconcile's merged-PR backstop. The decision reads the
   RECEIPT, never the live marker, so removing the marker mid-flight neither
   strands the card nor erases the debt.
3. **Counted.** `python3 scripts/break_glass.py count` and every full
   reconcile sweep print the number. Read it as a measure of the front door:
   frequent use is not people cheating, it means the front door is too slow,
   and that is the finding.

No expiry, no auto-revoke, no approval step — each is a way for the emergency
path to fail during an emergency. The control is that it is loud and counted,
not that it is hard to use.

**No agent may apply it.** The relay, reconcile, the planner and every agent
write to Linear as ONE fleet user, `Agent-Bureau` (non-admin, its own key and
its own 2,500/hour budget); the operator's scripts and assistant sessions write
as `bureau-tools` (non-admin, its own key and budget); the sandbox — the
harness stubs and this repo's `harness.yml` driver — writes as
`bureau-sandbox` (non-admin, its own key and budget, DRE-3628); the CEO
approves from his own identity. The three non-human users are declared in
`config/linear-identities.json` and `scripts/check_linear_identities.py check`
holds the live keys to it (DRE-3172). But actor identity still cannot tell an
agent's write from an operator-tool write for THIS purpose — the operator's
own terminal is a tool too, and an operator action must be a person's hand in
Linear, not a script's. Enforcement lives at the write seam instead: `linear_ops.add_label` and the planner's child-label path refuse
the marker outright, and a marker applied by a bot actor (an integration we do
not own) is not honored — the card bounces as if it were absent.

## Releasing a held PR: one recovery, not two (DRE-2813)

A PR the fix loop has held for a human decision is released by **answering on
the PR** — a comment whose first line starts with the words `Operator
decision`. The reconcile sweep reads it within about fifteen minutes and
dispatches the fix loop. That is the whole procedure, and
[docs/held-pr-recovery.md](docs/held-pr-recovery.md) is the operator page for
it.

`gh workflow run agent-fix.yml -f pr_number=<n>` is **not a second,
independent recovery.** With the attempt budget spent it has no attempt to
add — and until DRE-2813 it made things strictly worse: the run fixed nothing,
concluded `success`, and posted a fresh 🛑 hold as the worker bot. The sweep
arms only when no worker-bot comment is newer than the answer (which is what
stops one answer re-dispatching forever), so that hold stood the sweep down
permanently. PR #199, 2026-08-29: answer 15:27:14, hand dispatch 15:29:35, its
hold 15:29:46, sweep stands down 15:33:55, PR never moves.

Now such a dispatch does nothing, posts no hold, and posts one
`dispatch-no-work` notice — the single worker-bot comment the arming rule
ignores — saying the answer is already standing. The sweep's own dispatch
(machine-initiated, `github-actions`) re-arms exactly one attempt, so an
answer buys work instead of a repeat hold. `scripts/fix_budget.py` makes that
decision and reads the answer through the same `fix_context` predicates the
sweep reads, so the two cannot disagree.

## How a product repo consumes this

Each pipeline workflow in the product repo is a thin stub: it owns the
trigger (`on:`), the workflow-level `concurrency:` group, and `permissions:`
(all of which need the trigger context), and delegates everything else:

```yaml
# .github/workflows/agent-task.yml in the product repo
name: Agent Task            # EXACT name — other stubs' workflow_run filters match on it
on:
  repository_dispatch:
    types: [agent-execute]
concurrency:
  group: agent-${{ github.event.client_payload.identifier }}
  cancel-in-progress: false
permissions:
  id-token: write           # the agent's scrubbed log uploads on a short-lived AWS login — DRE-4269
  contents: write
  pull-requests: write
  actions: write            # dispatches deliver-rescue — see DRE-3262 below
jobs:
  call:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/agent-task.yml@main
    secrets: inherit
```

`id-token: write` is in this template and in the `agent-fix` one below for the
same reason `actions: write` is: the agent's scrubbed log uploads on a
short-lived AWS login (DRE-4269), and a reusable workflow can hold no more
permission than the stub that calls it. It degrades rather than breaks — a stub
without it mints no token, the upload records a gap, and the run itself is
unaffected — so an un-updated fleet stub loses its logs and nothing else.

**portico grants it too.** It used to be the exception: its
`.github/scripts/assert-credential-free.sh` refused `id-token: write` in any
workflow, as that repo's position that its CI holds no cloud credentials. The
question was settled after DRE-4353 rolled the grant across the fleet — the
check now exempts exactly that line for portico's thin agent stubs, and those
stubs carry it — so portico's agent runs keep their logs like every other
repo's (Stage 2 fix #25 removed the last comments that still said otherwise).

Inside a called workflow, `github.event`, `github.event_name`, and
`github.repository` are the CALLER's, so all payload references and job-level
`if:` filters live here and keep working. `vars.CLAUDE_AUTH_MODE` also
resolves from the caller repo (set to `subscription` for OAuth-token auth;
unset/anything else means API-key auth).

### Which Linear bucket the agents spend: an opt-in per repo (Stage 2 #12, #29)

The planner has read Linear on its own OAuth token since DRE-5589: the same
Agent-Bureau user, metered apart from the fleet key. The build, fix, review,
verify and proof workflows can spend that token too, but **only in a repo that
sets the repository (or organization) variable `LINEAR_AGENT_BUCKET` to
`planner`**.
Anywhere else they read the fleet key exactly as before, even when the console
has published `LINEAR_PLANNER_KEY` to the repo. That matters for a stub that
passes `secrets: inherit`: it already holds the token, so without the variable
it would change buckets the moment `stable` advanced, with nobody deciding.
`==` in a GitHub expression ignores case, so `PLANNER` opts in too.

**The Reconcile sweep is the exception: it spends the token by default
(DRE-8716).** On 2026-11-01 the sweep sent about three of every four requests
on the fleet key, which ran down to about 840 of 2,500 while the planner's
bucket sat near full. So every key-holding step in `reconcile.yml`'s `sweep`
job reads `LINEAR_PLANNER_KEY` ahead of the fleet key, with the fleet key as
its 401 fallback, in every repo that holds the token, `secrets: inherit` stubs
included. A repo puts its sweep back on the fleet key by setting the variable
`LINEAR_SWEEP_BUCKET` to `fleet` (`!=` ignores case too, so `FLEET` works). It
takes no code change and no wait for `stable`. Set it when the planner's bucket
runs short: planners posting `🪫 planner-hold: held`, or `planner-oauth`
budget lines reading under about 2,000. Set it on agent-bureau and
bureau-pipeline first, since they send most of the sweep's requests.

**Before setting it on any repo, measure what that repo's agents would spend.**
The OAuth bucket allows 5,000 requests an hour against the API key's 2,500, but
only 2,000,000 complexity points an hour against the API key's 3,000,000, and
the planners already spend it. Record `X-Complexity` per agent-task run for a
working day first (Stage 2 review item 50). The bar to keep: the planner bucket
never below 1,500 of 5,000 requests, and at least 30% of complexity left on
both buckets.

**A token already known to be dead is never sent (Stage 2 #30).** The repository
variable `LINEAR_PLANNER_KEY_EXPIRES_AT` holds the published token's expiry in
epoch seconds. Every job that can hold the token (the four above, plus
plan.yml's `plan` and `publish` and reconcile.yml's `sweep`) passes it to
`scripts/linear_ops.py`. When the
expiry has passed, or is less than a minute away, each process goes straight to
the fleet key and prints one `linear-key: planner-oauth not sent (...)` line,
rather than spending a 401 first. When the variable is absent, nothing changes.
The console is the one that should publish it, after the secret and never ahead
of it: an expiry published ahead of a fresh secret would push every run onto
the fleet key until the secret caught up. Today the console publishes only the
secret, so this check does nothing until it also publishes the variable.

Division of labor:

| in the product-repo stub | in the reusable workflow here |
|---|---|
| `name:` (exact — `workflow_run` filters match stub names) | job logic, steps, agent prompts |
| `on:` triggers (incl. product-specific `workflow_run` lists) | job-level `if:` event filters |
| workflow-level `concurrency:` | job-level `concurrency:` (merge-gate, reconcile) |
| `permissions:` (constrains `GITHUB_TOKEN`) | — (jobs inherit the caller's token scope) |
| `secrets: inherit` + `with:` inputs (`pipeline_ref` everywhere; `max_wip` on the promotion paths, and still declared on `linear-sync.yml`, which reads it no longer; `intake_hold` on the groomer stub — the reconcile stub's three Intake inputs are retired and read by nothing since DRE-4141) | `secrets:`/`inputs:` declarations |

### The agent-fix stub's concurrency group (DRE-2810)

Because the group lives in the stub, this one is not fixable from here — every
`agent-fix` stub in the fleet must carry it:

```yaml
concurrency:
  group: agent-fix-${{ github.event.issue.number || inputs.pr_number }}-${{ (github.event_name != 'issue_comment' || github.event.comment.user.login == 'agent-bureau-qa-bot[bot]') && 'work' || github.event.comment.user.login }}
  cancel-in-progress: false
```

Two lanes per PR: everything that can **do work** in one, every no-op trigger
in its own.

GitHub keeps at most **one pending run per group**, so a newly queued run
cancels the previously pending one — and the fix agent's own `🔧 Fix attempt N
pushed` comment is an `issue_comment` on the same PR, which queues an Agent Fix
run. That run skips at the job gate (wrong author, no verdict), but it has
already claimed the slot. On PR #199, 2026-08-29, it evicted the pending
REQUEST_CHANGES trigger one second after it was queued: the PR held a standing
verdict for 24 minutes with no agent working it, `success` / `cancelled` /
`skipped` across the three runs, and nothing red for the medic to find.

A qa-bot verdict and every `workflow_dispatch` share the `work` lane on
purpose. merge-gate routes a merge conflict here by dispatch *before* it looks
at the verdict, so a conflicted PR that draws REQUEST_CHANGES fires both
triggers at once; in one lane they serialize as they always have, and in two
they would put two fix agents on one branch. Two verdicts in a row also share
it and serialize behind `cancel-in-progress: false`. The qa login is a
hardcoded site like the two job-ifs — see the rename procedure in
`tests/test_qa_login_literal_roster.py`.

Audit a repo's stub — no credentials, no network:

```bash
python3 .bureau-pipeline/scripts/fix_concurrency.py audit   # .github/workflows
```

The reconcile sweep runs the same audit in every repo it sweeps and prints a
`fix-concurrency:` line, so drift is checked rather than remembered. Beside it,
`evicted-fix-run:` names any Agent Fix run GitHub cancelled before it started a
job whose trigger was a qa-bot verdict — the case that otherwise reads as the
harmless duplicate-dispatch cancel it shares a conclusion with.

It looks back a **full day**, and pages the run listing until it reaches that
far back — one decision, not two (`FIX_EVICTION_WINDOW_MIN` in
`scripts/reconcile.py`). The window it replaced was three hours: on portico
PR #407, 2026-09-02, the eviction aged out of it seven hours into a ten-hour
stall, and the sweep went on printing `0 verdict trigger(s)` the whole time
(DRE-3004). A detector whose memory is shorter than the failure reports
nothing precisely when it matters.

### The agent-fix stub's `actions: write` (DRE-3084)

Permissions live in the stub too, so this one is likewise not fixable from
here. Every `agent-fix` stub in the fleet needs:

```yaml
# .github/workflows/agent-fix.yml in the product repo — its whole permissions: map
permissions:
  id-token: write           # the agent's scrubbed log uploads on a short-lived AWS login — DRE-4269
  contents: write
  pull-requests: write
  actions: write
```

`actions: write` is what lets the fix loop dispatch **one** re-review when the
fix agent refutes a blocking finding with evidence and pushes nothing (the
critic and the fixer are built to see different things — the critic holds no
Linear key on purpose, so a finding the fixer disproves against the live card
or a real test run is evidence the critic never had). The App token carries no
Actions permission at all (DRE-1254: *"HTTP 403: Resource not accessible by
integration"*), so the dispatch rides the workflow's own `GITHUB_TOKEN`, and
only the stub can grant it — the same reason `self-merge-gate.yml` carries it
for the conflict dispatch.

A stub without it **degrades, it does not break**: the dispatch 403s, the run
prints a `::warning::` and the card parks for a human — which is exactly what
happened before this card existed. The PR says so with a hold
(`fix-attempt-disputed`, `state: escalated · next: operator`) naming
`actions: write` and the stub file that grants it. The hold replaces the
`state: dispatched` receipt posted before the dispatch, which is deleted once
the hold is up, so no receipt is left promising a second look nobody will
take (DRE-3576). A refused delete only prints a `::warning::`. The hold keeps
the commit's `refuted-finding @<sha8>` key, so the review a person starts by
moving the card back is that commit's one re-review and reads the evidence.
So the fleet loses the automatic second look until its stub is updated, and
loses nothing else.

### The `deliver-rescue` stub (DRE-3262)

The one stub whose absence costs a finished build. When a run outlives its
credential and the Push rescue step's own two fresh mints are BOTH refused, the
work is uploaded as `rescue-<CARD>.patch` and the run's last step dispatches a
follow-up that replays it with a credential of its own. The dispatch names a
workflow file **in the product repo**, so that repo needs one. The file to
install is agent-bureau's `scaffold/customer-repo/.github/workflows/deliver-rescue.yml`;
the sample below shows it:

```yaml
# .github/workflows/deliver-rescue.yml in the product repo
name: Deliver Rescue        # EXACT name — the medic's workflow_run list matches it
on:
  workflow_dispatch:
    inputs:
      run_id: { required: true, type: string }
      card: { required: true, type: string }
      artifact: { required: false, type: string, default: "" }
      card_url: { required: false, type: string, default: "" }
permissions:
  id-token: write
  contents: read
  actions: read
jobs:
  call:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/deliver-rescue.yml@stable
    with:
      run_id: ${{ inputs.run_id }}
      card: ${{ inputs.card }}
      artifact: ${{ inputs.artifact }}
      card_url: ${{ inputs.card_url }}
      pipeline_ref: stable
    secrets:
      LINEAR_API_KEY: ${{ secrets.LINEAR_API_KEY }}
      BUREAU_APP_ID: ${{ secrets.BUREAU_APP_ID }}
      BUREAU_APP_PRIVATE_KEY: ${{ secrets.BUREAU_APP_PRIVATE_KEY }}
```

**Two permissions carry this, and both live in a stub — neither is fixable
from here.** The App token carries no Actions permission at all (DRE-1254:
*"HTTP 403: Resource not accessible by integration"*), and both ends of this
handoff are Actions API calls, so each rides its own workflow's `GITHUB_TOKEN`
and only the calling stub can grant it:

| stub | line | what it buys |
|---|---|---|
| `agent-task.yml` | `actions: write` | the failing run's last step can **dispatch** the delivery |
| `deliver-rescue.yml` | `actions: read` | the delivery job can **download** the run's patch artifact |

A reusable workflow has no `permissions:` of its own — the job's token scope is
whatever the caller granted — so a `deliver-rescue.yml` stub pasted without
`actions: read` runs, reaches `gh run download`, and fails there every time.
That one is the sharper edge of the two: the `agent-task.yml` omission degrades
to the 403 path described below, but a delivery job that cannot read its own
artifact is a red run and still no pull request.

`id-token: write` is the third line, and the soft one (DRE-8901): it lets the
delivery's card reads ask the console's read door. A stub without it runs
exactly as before, its reads going to Linear.

Add it to that repo's **medic** `workflow_run` list too, by that exact name —
this is the one workflow whose failure leaves somebody's only copy of finished
work undelivered, and it is safe to retry (it refuses to act when its branch
already has a pull request).

A repo without it **degrades, it does not break**: the dispatch is refused, the
run says so on the card beside the `🚨 rescue-push-failed` line naming the
artifact and the run id, and the reconcile sweep tries the dispatch once more
before falling back to the requeue this card replaced. So the fleet loses the
automatic delivery until its stub is updated — a human can still recover the
work in two minutes from the card — and loses nothing else.

GitHub's answer to that dispatch depends on the token as much as on the file.
Under a token with no Actions permission (the App token, or a job token whose
calling stub does not grant `actions`) it is a 403 whether the stub is there or
not; under one holding `actions: write` a missing stub is a 404. So the card now
names the cause (DRE-7476): after any refused dispatch the run reads the
workflow file through the contents API, with the token the dispatch itself was
handed, and adds one `cause:` paragraph — `missing` (a 404: install the stub,
and check the calling stub grants `actions: write`), `refused` (a 200: the stub
is there, so the calling `agent-task.yml` or `agent-fix.yml` stub must grant
`actions: write` and `GH_DISPATCH_TOKEN` must reach the step) or `unknown` (any
other answer, which claims neither). That read needs `contents` on the job's
token, which the `agent-task.yml` and `agent-fix.yml` templates above grant.

What the product repo still carries:

- `.github/workflows/ci.yml` (+ any other product CI) — product-specific.
  Its *plumbing* is not: see **Shared CI plumbing** below.
- `.github/bureau/overrides.md` — stack, local check commands, migration
  tooling. The engineer/fix/planner agents are instructed to read it.
- `.github/bureau/setup.sh` — OPTIONAL. Run by agent-task/agent-fix before
  the agent starts, with `BOT_TOKEN` (bureau App installation token) in the
  env. Use it for private submodules, toolchain installs, test databases
  (reusable workflows cannot receive `services:` from the caller — start
  containers with `docker run` here instead). Export env for later steps via
  `$GITHUB_ENV` / `$GITHUB_PATH`.

Repo secrets stay per-repo (this repo is PUBLIC — **no secrets, keys, or
tokens may EVER live here, in code or in workflow files**): set
`ANTHROPIC_API_KEY` (or `CLAUDE_CODE_OAUTH_TOKEN` + `CLAUDE_AUTH_MODE=subscription`),
`LINEAR_API_KEY`, `BUREAU_APP_ID`, `BUREAU_APP_PRIVATE_KEY`,
`BUREAU_QA_APP_ID`, `BUREAU_QA_APP_PRIVATE_KEY` in each product repo, and
install both bureau GitHub Apps on its org.

## Every workflow that can go red on main has a watcher (DRE-2820)

`self-red-main-repair.yml` watched exactly one workflow by name — `Pipeline
Tests`. DRE-2726 shipped the lane-contract harness as its OWN workflow
(`harness.yml` / "Integration Harness"), nobody added it to that list, and on
2026-08-29 the harness sat red on `main` for fourteen hours while every
Red-Main Repair run concluded `skipped` — including the one three minutes
after the failure. Two approved PRs inherited the breakage, one fix agent
spent attempts on a check that was never its fault, and the cause (two stale
entries in `config/lane-contract.json`, named in plain words by the harness log
the whole time) was found by accident.

The list is now **derived, never remembered**. `scripts/check_workflow_watchers.py`
(a Pipeline Tests step) enumerates the workflow files and enforces two rules:

| population | rule | why |
|---|---|---|
| a `push` trigger that reaches the default branch | must be watched by the **Red-Main Repair** caller | its failure means the branch itself is red |
| can RUN on the default branch at all (`schedule`, `repository_dispatch`, `workflow_dispatch`, `workflow_run`, `issue_comment`) | must be watched by **some** `workflow_run` watcher | usually a crashed run — the medic's job — but "nobody" is never the answer |

The exemptions are declared, each with its reason in the code. Nothing watches
the medic, because a medic that watched itself rebuilds the 2026-06-28
crash-loop. And `NOT_WATCHED` names the workflows left unwatched on purpose:
Shadow Replay (DRE-7197), whose red run the operator reads from its report,
where an automatic retry would spend another batch of reviewer runs, and the
notice door's smoke (DRE-7451), which the operator dispatches and reads, and
which files no card on any path — a medic watching it would retry it and file
one — and Proof Shadow (DRE-7287), a proof run repeated on another model as a
measurement, whose red run the operator reads, where a retry would spend
another model run on a card nobody owns.
Adding any other workflow with no watcher fails CI instead of adding a silent
failure surface.

**And a PR now says when a red check is not its fault.** The other half of that
day was that two fix agents and a human could not tell an inherited failure
from a caused one. Before it spends an attempt, `agent-fix` compares the PR's
failing checks against the same checks on the **merge base**
(`scripts/inherited_failures.py`); anything red on both sides was red before
the branch existed, and the loop says so in a comment on the PR and in the
fixing agent's own context. It never holds the PR — it is information, not a
gate — and a base it cannot read reports *unevaluated*, never a pass.

## Every workflow that runs a model writes a death-cause receipt (DRE-4340)

On 2026-09-19 the fleet's failures were counted for the first time — 1,310 out
of 62,451 runs over 22 days — and **69 of them, $97 of model work, could not be
attributed to any cause at all**, because the workflow they died in wrote
nothing down. The same blind spot is why "a subscription ran out" was believed
to be the main failure for weeks when it is the sixth cause (49 runs, $20) and
the turn cap is the first ($1,559).

`scripts/death_receipt.py` is the one writer. It classifies nothing new: the
death class comes from `check_agent_result` (`turn_exhaustion` / `api_death` /
`credential_expiry` / `none`), WHICH WALL from `death_cause` (`throttled` /
`capped` / `revoked`), the spend from `execution_result`, and the run identity
and delivery key from `usage_reading`, so a run's death and its usage reading
key the same way. It adds three names nothing else had: `setup` (the run died
before the model started, so it wasted no model work — DRE-2931), `cancelled`
(not a death at all — DRE-2074), and `unknown`, which is always written WITH
the reason it could not be classified. Never blank, never a guess. The step
runs `always()` + `continue-on-error`, so it never changes the job's own
conclusion; the receipt is uploaded as a 90-day run artifact.

**The durable half is the guard, not the wiring.** A list of the workflows that
run a model drifts the moment somebody adds the next one, so
`scripts/check_death_receipts.py` (a Pipeline Tests step) DISCOVERS the
population from the workflow files — a reusable workflow with a step that uses
`anthropics/claude-code-action` or is handed a model credential — and fails the
build when one of them writes no receipt, writes two, writes one before the
last model step, gates it on success, lets it fail the job, interpolates
`${{ }}` into its `run:` body, or does not upload it. Same shape as the watcher
coverage above, for the same reason.
`tests/test_death_receipt_wiring.py` proves it bites by REMOVING a receipt step
from every discovered workflow in turn, rather than by asserting that it would.

## One WIP cap per repo (DRE-2529)

A repo has ONE work-in-progress cap, and **two** workflows promote Queued
children through the dependency gate at it:

| workflow | when it promotes |
|---|---|
| `reconcile.yml` | the `*/15` cron sweep (GitHub delivers it 78–100 min apart in practice), and the relay's card-done pass the moment a card reaches Done — **only when that card actually unblocked one** (DRE-2930, DRE-3645) |
| `plan.yml` | the moment an epic is activated |

The relay's card-done pass and `plan.yml` are the anti-stall fast paths: they
exist purely to promote work *now* instead of up to ~80 minutes later. Until
DRE-9254 there was a third, `linear-sync.yml`'s merge step. The two event
paths there used to hardcode `MAX_WIP=8` while `reconcile.yml` took the
caller's value — so on a repo capped at 12, between 8 and 11 cards in flight
both fast paths refused and the cron sweep promoted the same card an hour
later at 12. The optimisation switched itself off exactly inside the band it
was built for, and nothing reported it.

The merge path is also **gated** (DRE-2930), because it is the one whose cost
scales with how hard we ship: it used to run a promotion sweep *and* an
epic-close sweep on every merge, so 47 merges in a day bought ~94 extra
full-board passes and helped exhaust Linear's 2,500/hour quota.
`scripts/merge_sweep_gate.py` reads the merged card once and runs a sweep only
when that merge cleared a blocker (promotion) or finished the card's own parent
epic (epic-close). The `*/15` cron is unchanged and remains the backstop for
everything the gate declines.

**The gate and its passes run on a merge only in the relay's card-done
Reconcile pass** (DRE-9254). The relay fires `repository_dispatch: reconcile`
with `{reason: "card-done", identifier}` whenever a card reaches Done, and
`reconcile.py`'s `sweep_scope` runs the gate and its passes for that card
(DRE-3645). Until DRE-9254 `linear-sync.yml`'s merge step ran the same gate
and the same passes too, a minute earlier, in the merge's `pull_request` run —
where the read door refuses every read but the merged card's own, so their
board and other-card reads fell back to Linear (`read-fallback: …
reason=pull-request`). Now the relay's pass is the only one. When its dispatch
is lost, the cards a merge unblocked are promoted by the next `*/15` sweep,
not within a minute; a repo whose reconcile stub does not take
`repository_dispatch: reconcile` waits for that sweep on every merge.

Each pass the gate does run is **scoped to the merge** (DRE-3236): the
pass hands `reconcile.py`'s own passes the merged card as `MERGED_CARD`, and the
promotion pass evaluates only that card's own dependents while the epic-close
pass evaluates only its own parent — one read of the card, one read of the
dependents, never the whole Queued lane or every active epic. Measured on a busy
repo (260 Backlog cards, 5 active epics) one merge-sync fell from 285 Linear
read requests to 11. The same card gave the sweep a per-pass read cache in
`linear_ops.py`: the board reads carry every card's comments inline and every
reader that takes an identifier is served from that read, so a full sweep on
the same board fell from 284 read requests to 20 — a function of the epics,
not of the cards.

Both take a `max_wip` input, and `linear-sync.yml` still declares one — read
by nothing since DRE-9254 — so a stub that passes it keeps starting. To
override the cap, pass it on **every promotion stub or none** — a
half-repointed stub set gives the repo two caps again, which is the same
defect one level down:

```yaml
# .github/workflows/reconcile.yml AND plan.yml in the product repo
jobs:
  call:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/reconcile.yml@stable
    with:
      pipeline_ref: stable   # required, and must match the uses: ref
      max_wip: "12"          # quoted — an unquoted 12 is a YAML int and GitHub
                             # rejects it against a `type: string` input
    secrets: inherit
```

A stub may also pass nothing at all, and that is how the console sets a
project's cap with no code push (DRE-6631). `cap_and_source` in
`scripts/sweep_holds.py` (which `scripts/reconcile.py` imports, DRE-7750) is
the one place the number is resolved, for every path, from four sources
in order:

1. **The run's `max_wip` input**, when the stub passes a number.
2. **The `max_wip:` line of the caller's own reconcile stub**, read off the
   caller checkout, when the input is empty (DRE-3994). This is what makes a
   plan stub that passes nothing agree with the sweep.
3. **The caller's `BUREAU_MAX_WIP` Actions variable**, when neither names a
   number. GitHub resolves it repo-level first, then org-level, so each
   project has its own setting and each org a default. Each promotion step
   carries `BUREAU_MAX_WIP: ${{ vars.BUREAU_MAX_WIP }}` beside its
   `MAX_WIP: ${{ inputs.max_wip }}` — `vars` in a reusable is the caller's.
4. **`reconcile.DEFAULT_MAX_WIP`**, the one built-in fallback. The reusables
   declare no default for the input, so a silent stub renders it empty and
   the sources above are actually read.

The variable sits below the stub on purpose: setting it changes nothing while
a project's stubs still pass a literal, and removing the literal from every
promotion stub hands the number to the variable. This repo's own `self-`
stubs pass none (DRE-6783), as atlas's and deltasolv's do, so its number is
its `BUREAU_MAX_WIP` variable — the default 8 while that is unset. A
non-empty value at any source
that is not a whole number of 0 or more (`"lots"`, `"-1"`, `"12.0"`) is
skipped to the next source with one `promotion: ignored <source> = <value>`
line in the run log; an empty one is the normal "not set" and says nothing.
The next line, `promotion: WIP cap N, read from <source>`, names which source
won.

`scripts/check_wip_cap.py` (a Pipeline Tests step) fails the build if any
workflow re-hardcodes a cap, if a promotion path stops taking the input or
declares a default for it, if a promotion step lacks
`BUREAU_MAX_WIP: ${{ vars.BUREAU_MAX_WIP }}`, or if this repo's own stubs
disagree with each other.

## The two runner classes: light and heavy (DRE-10979)

**The rule, the CEO's of 2026-12-15.** Nothing runs on GitHub's paid runners,
nothing is set per repository, our own machines come first, RunsOn when they
are full, Blacksmith when RunsOn is down, and GitHub's free runners only for a
public repository. It came out of that afternoon: eight private repositories
had run on GitHub's paid runner all day, because every shared workflow fell
back to `["ubuntu-latest"]` when a repository set no runner, and with the
organizations' budgets at $0 such a job is refused, which stops the
repository's pipeline.

**Every `runs-on:` line under `.github/workflows/` is one of five
expressions, byte for byte, written on one line: LIGHT, HEAVY,
LIGHT_ON_DEMAND, a LIGHT job's line that asks RunsOn for an on-demand
machine, or one of the two release lines, HEAVY_RELEASE and HEAVY_DEPLOY,
the HEAVY lines of the two jobs that ship a product, which ask for an Intel
machine and read the surface's chip.** A sixth, HEAVY_INTEL, is written out
below as the reference the two release lines are measured against; no job
writes it. Which one a job takes is read off what the job does, never off
what its line read before:

- **HEAVY** — a job that runs a test suite (a product's or this
  repository's), runs a product's app, or builds or ships a product. A
  suite-running job on a light runner (1 CPU, 2 GB, no swap) is killed for
  memory: on 2026-09-24 four build and fix runs were SIGKILLed at 17-26
  minutes, and the critic three more times, both attempts each (DRE-4846).
  The HEAVY jobs, by file and job: agent-task's `execute`, agent-fix's `fix`
  and qa-review's `review` (agents that run the product's own suite);
  red-main-repair's `repair` (a fix agent that runs the repo's checks and the
  tests its change touches); verify's `verify` (starts the product's app and
  drives it with Playwright); proof-task's `execute` (starts a local run of
  the released commit for its `Local screen:` rows); release-train's
  `release` and infra-deploy's `deploy` (each runs the product's own release
  or deploy script, which builds what it ships, and writes one of the two
  release lines below); and every job of
  `tests.yml`, `smoke-setup-node-cached.yml` and
  `smoke-setup-python-cached.yml`, plus harness's `harness` (this
  repository's own suites).
- **LIGHT** — every other job: the sweeps, the gates, the medic, the
  groomer, the planner, the train's `wait` and `plan`, infra-deploy's `chip`,
  and every chore this
  repository runs for itself. The agents among them (plan's `plan`, medic's
  `diagnose`, the groomer's and the repair runs' agents) read code, cards and
  logs and run only this repository's scripts, never a product's suite, app
  or build. Two of them, plan's `plan` and medic's `diagnose`, write the
  LIGHT_ON_DEMAND line below rather than the LIGHT line.
- **LIGHT_ON_DEMAND** (DRE-11189) — a LIGHT job that runs a model agent
  session in a shared workflow a private repository calls: plan's `plan` and
  medic's `diagnose`. The Program Manager's ruling (DRE-11182), under the
  CEO's rule of 2026-12-16 ("optimize for not losing any jobs and optimize
  for reduced costs"), is that a job running a model agent runs on an
  on-demand RunsOn machine, whatever its class: RunsOn re-runs a spot job AWS
  takes back, so the job is not lost, but the re-run spends the agent's
  tokens again, which costs more than the spot machine saves. The two jobs
  stay LIGHT — they are not HEAVY and are not in `HEAVY_JOBS` — so the line
  is LIGHT byte for byte except that its RunsOn label carries `spot=false`;
  our machines, Blacksmith and a public repository put them where LIGHT
  does. The groomer's `verify` agent, model-trial's `trial` and this
  repository's own agent workflows run only here, a public repository, so
  they never reach RunsOn and stay LIGHT.
- **HEAVY_INTEL** (DRE-11233) — HEAVY byte for byte except that RunsOn's and
  Blacksmith's labels name an Intel machine, because a product's release or
  deploy script may build an Intel image or run an Intel program. On
  2026-12-16 HEAVY's ARM machine failed every DeltaSolv release. Our own
  machines are ARM and stay in HEAVY's place. Since DRE-11236 it is the
  reference for the two release lines below, and no job uses it directly.
  No job's `runs-on:` is HEAVY_INTEL itself: `tests/test_runner_order.py`
  fails one that is, and holds each release line equal to it, list for list,
  whenever the surface's chip is empty or `arm64`.
- **HEAVY_RELEASE** and **HEAVY_DEPLOY** (DRE-11236) — release-train's
  `release` and infra-deploy's `deploy`, the two jobs that run a product's
  own release or deploy script. Each is HEAVY_INTEL with one more clause: a
  surface whose `.github/bureau/release.json` entry says `"arch": "x64"`
  (`docs/release-train.md`) asks for RunsOn's Intel machine wherever the
  switch does not name `blacksmith` — `runs-on`, unset, or any other value —
  and Blacksmith's Intel machine at `blacksmith`, so it never lands on our
  own machines. `release` reads the chip from `matrix.arch`, the plan's
  matrix entry; `deploy` reads it from `needs.chip.outputs.arch`, the output
  of infra-deploy's LIGHT `chip` job, which runs first and refuses an
  unknown value before `deploy` starts. A surface with no `arch`, or with
  `arm64`, runs exactly where HEAVY_INTEL puts it. Nothing here can tell
  whether RunsOn is installed in an organization: where it is not, an x64
  job asks for its label anyway, no machine answers, the job waits until
  GitHub gives up on it, no tag is cut, and the next train lap tries again.
  The train's `plan` and infra-deploy's `chip` each print one line saying so
  for an x64 surface.

LIGHT and HEAVY are the epic's contract (shared with DRE-10976 and
agent-bureau's DRE-11060); LIGHT_ON_DEMAND is DRE-11189's, HEAVY_INTEL is
DRE-11233's, and HEAVY_RELEASE and HEAVY_DEPLOY are DRE-11236's:

```
LIGHT: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=2cpu-linux-arm64"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-2vcpu-ubuntu-2404-arm"]' || '["self-hosted","bureau-light"]') }}
HEAVY: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=4cpu-linux-arm64/spot=false"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-4vcpu-ubuntu-2404-arm"]' || '["self-hosted","bureau-heavy"]') }}
LIGHT_ON_DEMAND: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=2cpu-linux-arm64/spot=false"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-2vcpu-ubuntu-2404-arm"]' || '["self-hosted","bureau-light"]') }}
HEAVY_INTEL: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=4cpu-linux-x64/spot=false"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-4vcpu-ubuntu-2404"]' || '["self-hosted","bureau-heavy"]') }}
HEAVY_RELEASE: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=4cpu-linux-x64/spot=false"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-4vcpu-ubuntu-2404"]' || matrix.arch == 'x64' && '["runs-on/runner=4cpu-linux-x64/spot=false"]' || '["self-hosted","bureau-heavy"]') }}
HEAVY_DEPLOY: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=4cpu-linux-x64/spot=false"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-4vcpu-ubuntu-2404"]' || needs.chip.outputs.arch == 'x64' && '["runs-on/runner=4cpu-linux-x64/spot=false"]' || '["self-hosted","bureau-heavy"]') }}
```

| place | light | light on demand | heavy | heavy Intel | heavy release | heavy deploy |
|---|---|---|---|---|---|---|
| our machines | `["self-hosted","bureau-light"]` | `["self-hosted","bureau-light"]` | `["self-hosted","bureau-heavy"]` | `["self-hosted","bureau-heavy"]` | `["self-hosted","bureau-heavy"]`; x64 surface: `["runs-on/runner=4cpu-linux-x64/spot=false"]` | `["self-hosted","bureau-heavy"]`; x64 surface: `["runs-on/runner=4cpu-linux-x64/spot=false"]` |
| RunsOn | `["runs-on/runner=2cpu-linux-arm64"]` | `["runs-on/runner=2cpu-linux-arm64/spot=false"]` | `["runs-on/runner=4cpu-linux-arm64/spot=false"]` | `["runs-on/runner=4cpu-linux-x64/spot=false"]` | `["runs-on/runner=4cpu-linux-x64/spot=false"]` | `["runs-on/runner=4cpu-linux-x64/spot=false"]` |
| Blacksmith | `["blacksmith-2vcpu-ubuntu-2404-arm"]` | `["blacksmith-2vcpu-ubuntu-2404-arm"]` | `["blacksmith-4vcpu-ubuntu-2404-arm"]` | `["blacksmith-4vcpu-ubuntu-2404"]` | `["blacksmith-4vcpu-ubuntu-2404"]` | `["blacksmith-4vcpu-ubuntu-2404"]` |
| a public repository | `["ubuntu-latest"]` | `["ubuntu-latest"]` | `["ubuntu-latest"]` | `["ubuntu-latest"]` | `["ubuntu-latest"]` | `["ubuntu-latest"]` |

"Our machines" is the row for the switch unset or any other value; there an
x64 surface's release or deploy goes to RunsOn's Intel machine instead.

No path through any of the expressions gives a repository that is
neither public nor named a GitHub-hosted label. RunsOn's heavy machine is
on-demand (`spot=false`), because the heavy jobs are the longest in the fleet
and a Spot reclaim costs the most on them (DRE-8890); its light-on-demand
machine is on-demand because a Spot reclaim re-runs an agent session
(DRE-11189).

**The switch.** `BUREAU_RUNNER_SWITCH` is an ORGANIZATION variable, the one
fleet-wide switch: `runs-on` sends a private repository's jobs to RunsOn,
`blacksmith` sends them to Blacksmith, and unset or any other value means our
own machines. Each organization (dreadnought-foundry, DeltaSolv, EveryBite)
holds its own copy under that one name. Its only writer is the console's
switch monitor (agent-bureau DRE-11014, epic DRE-10960), which moves it on
room and on RunsOn's health, never on one job's bad end. No repository sets
anything to route its jobs, and nothing here reads any other runner setting.
A private repository reads an organization variable only on GitHub's Team
plan or above; on GitHub Free the switch reads as unset, so the job asks for
our machines and waits there — it never falls to GitHub's paid runners.

**The public rule.** A repository is public when
`github.event.repository.visibility == 'public'`, or when `github.repository`
is `dreadnought-foundry/bureau-pipeline` or
`dreadnought-foundry/bureau-harness`. It compares `visibility`, never
`private`: GitHub's expressions compare loosely, so a missing `private` field
would read as `false` and send a private repository's job to the paid
runner, while a missing `visibility` reads as not public and asks for our
machines. The two repositories are named because a timed run carries no
repository in its event (a shared workflow's event is its caller's), and
they are the only public repositories that run the pipeline. A public
repository that is not named asks for our machines on a timed run and waits
there; it never runs on GitHub's paid runners.

**The columns.** The seven env lines that hand a runner column's value to a
script — `CI_RUNS_ON`, `SHORT_RUNS_ON` and `LONG_RUNS_ON` in `medic.yml` and
`reconcile.yml`, and `CI_RUNS_ON` in `channel-watch.yml` — carry the same
expressions with `fromJSON(` and its closing `)` taken off: HEAVY's in
`CI_RUNS_ON`, LIGHT's in the other two. The retry rule
(`scripts/runner_service.py`, DRE-10976) reads a file whose every line is
LIGHT or LIGHT_ON_DEMAND as the `long` column and a file with any HEAVY
line as `ci`. LIGHT_ON_DEMAND's RunsOn label names the same service as
LIGHT's, so the env lines stay LIGHT's value and the hold is unchanged.

**The trade, stated.** The verifier, proof runs, red-main repairs, releases
and deploys now share our heavy machines with CI and the build, fix and
review jobs, so on a busy day they queue there until the switch sends the
fleet to RunsOn. Until the console's runner controls are on and the switch
has landed in an organization, nothing moves a private repository's job off
our machines. Our machines are not registered in DeltaSolv or EveryBite, so
their repositories run only while their organization's switch names
`runs-on` or `blacksmith`.

**What this does not change.** The CI and deploy files already installed in
each product repository are not edited here (the CEO's narrowing of
2026-12-15). `tests/test_runner_order.py` pins every line by file and job,
evaluates every expression for every repository visibility, switch value
and repository — the two release lines at every chip too — and fails any job
added on any other line.

## A dependabot pull request gets a card of its own (DRE-3665)

Every carded pull request is joined to its card by the **head ref**
(`agent/DRE-<n>-<slug>`, `repair/DRE-<n>-<sha12>`): `linear-sync` closes the
card on merge by reading the id there, and the console shows a row's card the
same way. Dependabot names its own branches, so its pull requests had no card
anywhere — atlas #154 read "CARD —" on the console and its merge closed
nothing. Now the `*/15` reconcile sweep (`card_dependabot_prs`, with the fleet
Linear key, because a dependabot-triggered run gets GitHub's empty Dependabot
secrets store — DRE-2047) files **one card per dependabot pull request** in
**In Review**, labelled `repo:<slug>` + `automation` + a role, and joins the two
by prepending one machine-written line to the pull request body:
`**Card:** DRE-<n> — filed by the reconcile sweep …` (`scripts/dependabot_card.py`
is the one reader). `linear-sync`'s Card → Done step reads that line only when
the head ref gave no card and the head is a dependabot-authored `dependabot/*`
branch — the DRE-2027 rule that a body is prose still holds for every branch a
person can name. One other line in a body is read: in a `prelaunch` repository
a single `Batch closes:` line names the other cards a batch pull request
delivers, and `scripts/batch_cards.py` closes those after the branch's own card
(DRE-10829, `standards/release-stage.md`). Merge → Done through that path
(the sweep backstops it);
closed unmerged → the sweep cancels the card with the reason on it; a re-opened
pull request keeps the same card (idempotent on the pull request URL, looked up
in Linear across every state, so a body dependabot regenerated is re-stamped,
never re-filed). A pull request that merges or closes after dependabot wiped
the line, before the sweep re-stamped it, is looked up by its URL the same way
and its card goes Done or Canceled as a marked one's does (DRE-8394) — looked
up only while the board holds a live `automation` card no line in the listed
pull requests names, so a settled board costs no Linear request (an unsettled
one costs at most one lookup per closed, unmarked pull request in the 30-item
listing, per sweep). An `automation` card is out of the WIP base and out of the
nudge loop — it has no agent run to count and no `agent/` head for the loop to
find. Filing is paced at `DEPENDABOT_CARD_CAP` per sweep, oldest first, and a
repo off the repo map (the harness sandbox) files nothing. The console's own
readers derive a row's card from the head ref alone and learn this line under
a sibling agent-bureau card.

## Merged is not landed (DRE-4647)

The head ref says WHICH card a merge belongs to; the **base** ref says whether
the merge landed it. `linear-sync` read only the first, so a pull request
merged into its parent's agent branch closed its card with the code on no
default branch: on 2026-09-21 17:46 PT agent-bureau #2691 and #2692 merged
into `agent/DRE-4534-record-reads` and DRE-4535 and DRE-4536 went Done, while
the parent (#2690) and its own parent (#2688) sat open as drafts until
2026-09-22 09:57 PT. **A card is Done only when its code is on the default
branch**, and the cloud era has no auto-revert.

**And the merge gate no longer makes such a merge (DRE-8503).** On 2026-10-30
at 4:01 PM PT agent-bureau's gate merged #4373 into
`agent/DRE-8273-initiatives-contract-pr`, a branch that then merged on and was
deleted, so #4373's work never reached the stack and was re-filed as #4383.
The gate's condition B (`merge_gate.evaluate_base`) now holds a pull request
whose base is not the default branch, with one note per head saying it waits
to be retargeted, and the fix agent's conflict step merges the pull request's
own base (`origin/<base_ref>`), never the default branch. A merge into a side
branch now comes only from a person, and the two steps below still handle it.

The `Card → Done` step now reads `base.ref` against the repository's own
`default_branch` — through step env, never interpolated, the rule `PR_BODY`
already follows, because a base branch is named by whoever opened the pull
request. When they differ it calls no `card-done`, runs no merge sweep
(nothing this merge changed is on the default branch, so there is nothing to
promote and no epic to close), leaves the state alone and posts ONE comment on
the card:

    🪜 Merged into `<base>`, not `<default>`. This card goes Done when `<base>` lands on `<default>` (pull request <url>).

That opener is the human-readable trace of the wait — and it is **not** what
closes the card. The closer below keys on GitHub's merged-pull-request list, so
a card that carries the receipt and a card whose receipt never posted are
closed identically. The `conflict-sweep` job is gated on the same question —
"a merge to the default branch is the exact moment sibling PRs go DIRTY" is the
sweep's own reason for existing and it does not hold for a merge into a side
branch; the `*/15` reconcile sweep stays the backstop. Pinned by
`tests/test_linear_sync_stacked_base.py`, which executes the shipped step
against recording stubs and replays the 2026-09-21 case.

## …and the landing is what closes them (DRE-4650)

The gate above is a refusal, and a refusal with no closer is a card that waits
for ever. The closer is the other half. On 2026-09-22 at 09:57 PT #2690
(`agent/DRE-4534-record-reads`) landed on `main` carrying #2691 and #2692 with
it: at that instant DRE-4535's and DRE-4536's code was on the default branch
and nothing moved their cards.

So when a merge DOES reach the default branch, the `Card → Done` step closes
the merged card and then asks GitHub what that landing carried:

    python3 .bureau-pipeline/scripts/stacked_landing.py landed "$GITHUB_REPOSITORY" "$HEAD_REF" "$DEFAULT_BRANCH"

`gh pr list --state merged --base <landed head>` is the answer — the merged
pull requests whose base was the branch that just landed. Each one's card comes
from the SAME anchored own-branch rule the step applies to its own head ref
(`agent/DRE-<n>-` or `repair/DRE-<n>-`, delimiter required), and each is closed
through the same `linear_ops.py card-done`, so the `no-code` / `DEMO:` / epic
guard still refuses the three classes a merge may not close. A hand-named
`ops/...` head closes nothing; a row whose base is not the landed head is
discarded rather than trusted.

Four properties, each pinned by `tests/test_stacked_landing.py`:

- **Keyed on GitHub, never on the receipt.** The `🪜 Merged into` comment is
  documentation; the merged-PR list is the fact.
- **One level per landed head, bounded.** A grandchild stacked on a child is
  closed too, down to a small fixed depth, and every head is listed at most
  once so a cycle terminates.
- **Idempotent.** A card already in a terminal state is skipped with a line
  saying which — including `Canceled`, because `card-done`'s state write treats
  Done as a terminal *target* and would resurrect it.
- **Fail closed.** A GitHub read that fails lists nothing, says `could not list
  stacked pull requests`, and closes nothing. It exits 0: this runs after the
  merged card's own `card-done`, and a closer that could not look is not a
  reason to fail a merge that succeeded.

Its position in the step is the contract — after the merged card's `card-done`,
so the parent is closed first. Nothing follows it in the step since DRE-9254:
each card it closes reaches Done, and the relay's card-done Reconcile pass runs
the merge-sweep gate and its scoped passes for that card, as it does for the
card that merged. The `card-done` job mints the qa-bot token for the one
GitHub read, `continue-on-error`, so a repo without that App still closes the
card that merged.

## A pull request its deleted base closed gets one note (DRE-10781)

Deleting a branch through the API does not retarget the pull requests based on
it: GitHub closes them unmerged. On 2026-12-14 DeltaSolv #331 merged, its
branch was deleted two seconds later while it was still #348's base, and #348
closed with its review, two fix commits and an open card, and nothing said so.
The merge gate now retargets before it deletes (DRE-10780,
`scripts/branch_cleanup.py`). This is the net under it.

GitHub starts no workflow run for such a close (#649 here, 2026-10-02), so the
note is posted from the merge that deletes the base, as the CEO answered on
2026-12-21. Linear Sync's `base-deleted-note` job runs on every merge:

    python3 .bureau-pipeline/scripts/base_deleted_note.py note --repo "$GITHUB_REPOSITORY" --merged "$MERGED_PR"

It lists the pull requests based on the merged head branch, reads the listing
again a few times while one is still open, and reads the timeline of each one
that closed unmerged since the merge. A `BaseRefDeletedEvent` at or just before
its newest `ClosedEvent` means the deletion closed it. Its card (the
own-branch rule above) then gets one comment opening `📭 base-deleted:`,
naming the deleted branch, who deleted it, the close time in PT and the merged
pull request, and recommending the card be built next from a branch cut from
the closed pull request's final head. The card's comments are counted for the
marker first, so a re-run posts nothing, and a count that cannot be made posts
anyway. Every other case prints one line and posts nothing. The job exits 0
whatever it could not read. `base_deleted_note.py read --repo <owner/name> --pr
<n>` prints the same decision for one pull request and writes nothing. Pinned by
`tests/test_base_deleted_note.py`.

## The sweep reads every row (DRE-2681)

Linear serves at most 100 nodes per page and says another page exists only in
`pageInfo`. `backlog_children()` and `active_cards()` asked for
`issues(first: 100)` and selected no `pageInfo`, so the promoter's whole world
was the first 100 rows Linear happened to return. On the 2026-08-26 census the
Backlog held **226** cards: 126 were not promotion candidates — not by policy,
not reported anywhere, and *which* 126 was decided by Linear's default
ordering. The sweep log printed what it considered and never what it never saw.

Both queries now follow `pageInfo.hasNextPage` / `endCursor` to exhaustion
through `linear_ops.gql_paged`, which **refuses** a query that declares no
`$after` — the failure this fixed was silent, and it must not come back
quietly. The pagination test uses a 150-card fixture whose 150th card is the
one that must be found; a 100-card fixture passes against the broken code and
proves nothing.

`scripts/structural_repair.py` is the operator-run repair pass over that full
census. It is deliberately narrow — it inherits a missing `initiative:<x>`
label from a card's parent and nothing else:

```bash
python3 scripts/structural_repair.py report   # read-only (default)
python3 scripts/structural_repair.py repair   # applies the planned labels
```

It resolves **parents before children**, so a parent repaired in the same run
supplies the value to its own children; a top-to-bottom pass reports those
children as unrepairable instead. What it cannot repair it reports, keeping the
two cases apart — "the parent carries no label" (label the parent) and "the
parent is Done or Canceled" (it cannot be fixed first, so this card needs the
label set directly). Nothing needing judgment is repaired: an unknown
`repo:<slug>` is reported, never rewritten.

Every run ends with its own proof line — whether it repaired a card **beyond
row 100**. It counts what LANDED, not what it planned, so a `report` run and a
run that stayed inside the first page both record that they proved nothing, in
those words.

The `initiative:<x>` label does **not** gate promotion. `reconcile.py` never
reads it — promotion gates on the card's `blockedBy` relations, its `repo:`
label and its parent epic's state. Since DRE-2874 the create seam does not
refuse a child that lacks it either, so exactly one thing breaks without it:
`validate_card.infer_repo` loses its only route to a repo for a card carrying
no `repo:` label.

The sweep's review-lane nudges are capped per head (DRE-5231). A card in
`In Review` whose open pull request has sat past the two-hour window gets the
merge gate re-triggered when a critic verdict is bound to its head, and the
review re-triggered when none is — at most `REVIEW_NUDGE_CAP` times each (3 by
default) for the same head sha, each receipt naming the head, the count and
what stands on it. At the cap the sweep dispatches nothing more (DRE-6181): it
labels the card `needs-human` under a `review-cap-spent` hold stamp bound to the
head, posts one `🚨 review-nudge-cap` question — Finding, Question and
Recommendation, built from the standing verdicts, how many re-triggers were
spent over how long and the gate's hold note — posts the same question on the
pull request as a fix-loop blocker, and holds the card `In Review` for the
operator — it moves no lane (DRE-9459). The stop is the operator's to clear,
so the card no longer goes to `Green Light`, the CEO's queue, as it did
before DRE-9459. The way back is a new head: a person pushes a fix, or writes
an **Operator decision** on the pull request, which starts the fix agent once
on their words and the fix it pushes is that head; the holds lane then lifts
the hold, which moves nothing because the card is already `In Review`, and the
new commit re-arms the budget. A card parked in `Green Light` before DRE-9459
is returned to `In Review` on that lift. `REVIEW_NUDGE_CAP=0` holds the card on
the first stale sweep.

Before that question goes on an approved head (DRE-9191), the sweep looks at
what is red. When every check that is not green was stopped rather than failed
— a canceled CI job with no failed test in any log of its run, a summary job
red only because of one, or a Verify run that finished without posting a
verdict — it re-runs each of those runs once (`gh run rerun <id> --failed`),
posts one `review-nudge-cap-rerun @<head>` note naming the jobs and run ids, and
holds, asks and parks nothing. That count is once per head and its own, apart
from the approved-but-red sweep's canceled-check re-run. While a run it re-ran
is still going the sweep writes nothing; once they have all finished, a check
still not green sends the question as above, and its Finding names each job
re-run once at the cap. A Verify run the sweep already re-ran is the one
exception, below. A proof record at the cap is unchanged.

A Verify run that ended with no verdict does not wait for the cap (DRE-9529).
On every sweep, for each open card pull request that is not a draft, not
conflicted and not a proof record, the newest Verify run at the head is re-run
once (`gh run rerun <id> --failed`) when it failed, timed out or was canceled
and no Verifier verdict is bound to the head. It waits for the medic first —
attempt 3, or 20 minutes after the newest attempt ended — and, when an
annotation of the failed job names a GitHub rate limit or could not be read,
for an hour after that attempt ended, so the installation's allowance has
reset. Every time is read off the newest attempt's jobs, never the run's
creation time. The pull request gets one `verify-no-verdict-rerun @<head>`
comment, at most three are re-run per sweep, oldest first, and a new commit
re-arms it. The fix loop's backstops, which read the worker bot's newest
comment, read past that one. This step leaves a run past attempt 3 alone, so
a comment GitHub refused cannot become a re-run every sweep. The cap does not
re-run a Verify run carrying that comment again: it still re-runs the canceled
CI runs beside it once, then asks the question in the same pass rather than
after they finish, and its Finding names each job it re-ran and the Verify
run.

A draft pull request spends neither budget (DRE-6423): the critic skips drafts
by design (DRE-5801) and the merge gate never merges one, so the sweep
re-triggers nothing, holds nothing — not even a draft already at the cap — and
says so once per head with a `review-nudge-draft` comment on the card. Only the
receipts after that comment count, so once the pull request is marked ready the
budget for the same head starts again from zero.

One kind of draft is picked up instead (DRE-11613): a draft nobody owns. A build
run that dies after opening its draft leaves it finished by nobody — its own
re-run is skipped as a duplicate while the pull request is open, and the critic,
the fix loop and the gate all leave a draft alone. So before the note, the sweep
asks whether the draft is an orphan: open, a draft, on the card's own `agent/`
branch, written by one of the worker bots, with no build run for the card
queued or in progress (and that read actually made), no `needs-human` label
and no open `🔬 proof-waiting` hold on the card, no `check-before-merge` label
on it (DRE-11687: only a person marks that card's pull request ready, whether its
build finished or died, and labels that could not be read count as the label), no
`on-hold` label on the pull request itself (DRE-14328: it waits on purpose, and
here too labels that could not be read count as the label),
never converted to draft by a person, and not the held-branch draft the sweep opens for a legacy blocker
note. An orphan is marked ready for review on the sweep's own token, and only a
read-back of `isDraft: false` counts; then the critic is started and the card
gets one `orphan-draft-ready #<pr>` line linking the build run that opened the
draft. A pull request whose line the card already carries is never picked up
again: if anything puts it back into draft, it gets the one note. A refused or unconfirmed ready mark posts nothing, turns the sweep red,
and the next sweep tries again. Any other draft gets the one note, as above.

A card labeled `check-before-merge` is held the other way round too (DRE-11687).
When its open pull request is ready and no person marked it so, the sweep makes it
a draft on the review-lane pass, spends no review or gate nudge on it, and the card
gets one `check-before-merge-draft #<pr>` comment saying what the draft waits for.
One a person marked ready is left alone and reviewed. The build run, the rescue job
and the sweep's own `branch-without-pr` route open that card's pull request as a
draft or make it one, and the merge gate holds it whenever none of them could. What
the card was last seen with is kept on the pull request in one comment. While Linear
can't be read, a pull request whose card was last seen with the label waits, and so
does one that deletes something, by its own files. Any other waits in a live project
or one without a mark, and goes on in a prelaunch one: the run's log names it under
`check-before-merge`, and it carries the label `card-not-read`. The sweep looks at each
of those once after it merged, as soon as its cards can be read, and a card that asked
for the check raises a console alert for a named person (`scripts/unread_card_look.py`).
A pull request whose review couldn't put its result on the card waits in every project.
The rule is `scripts/check_before_merge.py`.

A stacked pull request held on its base spends neither budget either
(DRE-8503). When the gate's newest hold note at the head is condition B's —
the base is another branch, waiting to be retargeted — and the pull request is
still based on the branch the note names, the sweep re-triggers nothing,
writes nothing and never parks it, however long the parent takes. Once the
base moves (when the parent merges, the merge gate retargets the child onto
the parent's own base before it deletes the parent's branch, and deletes the
branch only once GitHub confirms the retarget, DRE-10780; the head does not
move), the note names a base the pull
request no longer has, and the next stale sweep re-triggers the gate at the
head's unspent budget.

A branch the gate holds for a closed pull request's rejected work spends
neither budget and goes to the operator at once (DRE-10802). When the gate's
newest closed-form stack note (DRE-10779) is bound to the head — `Merge gate:
held @<head> for <#list> until the rejected commits are fixed or dropped`,
qa-bot's and on its first line — a critic verdict is bound to the head, and
a pull request the note names as closed without merging still reads closed
when the sweep asks GitHub, the first stale sweep that sees it re-triggers
nothing and holds the card `In Review` under the same `review-cap-spent` hold
and once-per-head key as the cap. A re-trigger would read the same commits and
hold again. Its question quotes the note, says how many re-triggers the sweep
spent on the head before it read the note — the review's and the gate's
together (none, on the first pass; a head held first in the open form, or
nudged for its review before a verdict was bound, has spent some) — and
recommends rebuilding the branch as the note says. The two routes are not the
same work. Merging the closed pull request's final head into
this branch only adds commits: an **Operator decision** on the pull request
naming that route starts the fix agent once, and the new head it pushes lifts
the hold. Rebuilding the branch without that pull request's commits rewrites
its history, which needs the force-push the fix agent does not have
(`scripts/unfixable_checks.py` records the same fact for commit order): that
route is a person's push, and an Operator decision naming it will not produce a
head. When the note says the hold clears only on a rebuild — the closed pull
request's final head is the rejected commit — only a person's push clears it.
A hold whose question is already on the card is finished with the blocker that
says the same thing. The open form, `held for <#list> until approved`, keeps
the nudge as before. The note's order on the thread does not say the hold
still stands: the gate posts each marker once, so after a reopen the
closed-form note can stay the newest. The sweep reads the state of each pull
request the note names as closed without merging instead — not the open pull
requests the same list holds for their unapproved work, whose closing says
nothing about the rejection, and every number when the note names none of its
list that way — and when all are open or merged, or the read fails, it nudges
as before.

## The plan artifact (DRE-2720)

An epic's CEO-facing output is a published document, not a Linear comment.
`plan.yml` asks the planner for one markdown file — business case, KPIs,
risk assessment, outcome, visual model, the cards, proof and demo — then
**checks it, renders `plan.html`, and publishes it from a separate job**.

The split is deliberate. The planner writes markdown with the `Write` tool it
already had and gains no capability; the artifact is an output of the run. And
because the publish job holds no agent, the document portal never enters the
planner's workspace (`agents.yaml` records the planner's `repoScope`, and
`tests/test_agents_registry.py` checks it against the job the agent runs in).

The contract is `standards/plan-artifact.md`; the checker is
`scripts/plan_artifact.py`, which the run uses as a GATE — an artifact missing
a section, carrying prose where the ```kpis block belongs, or offering a
screenshot where a UI epic needs a live mockup fails the run, and the epic
stays in Planning rather than reaching the CEO incomplete.

Two repo variables configure publishing; both are optional:

| variable | effect |
|---|---|
| `PLAN_PORTAL_REPO` | the document portal repo (e.g. `dreadnought-foundry/portico`). Unset ⇒ no publish; the artifact is uploaded as a build output and the epic comment says so rather than inventing a URL. |
| `PLAN_PORTAL_BASE_URL` | the portal's public base. Unset ⇒ the run publishes but posts the run link, because a URL the CEO follows to a 404 is worse than none. |

The published path is `plans/<epic>/`, derived from the epic id alone, so
revision two lands on top of revision one and **the link the CEO holds never
moves**. The source markdown is published beside the page — that is what makes
the next revision's `## Version record` generated rather than remembered.

The mockup renders as live markup, so it goes through an allowlist first: the
artifact is authored by an agent reading untrusted epic text, and the page is
opened in the CEO's browser. Styling and structure survive; scripts, frames,
event handlers and `javascript:` URLs do not, the check reports what it
removed, and the page carries a policy forbidding script execution outright.

Publishing is a **commit** to the portal repo, made by the bureau App
identity, which must therefore be installed there. Not the portal's "Add
document" button: that strips scripts, and an interactive mockup uploaded that
way renders looking complete while being dead.

## Every epic ends with a proof card (DRE-2746, halved by DRE-3669)

The artifact's "Proof and demo" section states how the epic will be proven and
how the CEO reads that proof. ONE **card** is where it happens, and it is the
epic's last child:

- **`PROOF: …`** answers *did it work* — and it is **not a green test suite**.
  It is the mechanism observed running against real state, with the observation
  recorded in the repo: what was read, when, and what it said. That record
  merges, so the card produces a written artifact rather than a claim.

There is no second closing card. The CEO decided on 2026-09-12 that there are
no demo sittings, so there is no demo card. Epics planned before that date
carry a second closing child and the gate reads past one rather than bouncing
the plan.
Since DRE-5919 the proof card closes itself when its record merges on the
card's own branch with the critic's APPROVE at the merged head
(`linear_ops.merge_close_ruling`, asked by both `card-done` and the reconcile
backstop); without that APPROVE it stays open for a person.

The card is blocked by every other child — the Linear `blocks` relation, never
the ordering and never a `**Blocked by:**` body line — it **may not carry
`FLEET`** (a proof the fleet can close by merging its own code is not a proof),
and it names no person to close it: it carries no criterion about merging,
reading or closing the record (DRE-7773). The verdicts that MAY confirm an
epic are derived from `config/routing-verdicts.json` (the ones whose
accountable actor is a human, today `WORKBENCH` and `OPERATOR`), so the rule
moves when the file does.

The convention was already written down and nothing made any planner follow it,
which is the point: **the check runs on the planner's output, not on the
brief's text.** `scripts/proof_and_demo.py` reads the cards the planner
actually created (`linear_ops.py children-detail`) and `plan.yml` bounces an
epic missing the card back to `Planning` with the reason named — on the
first pass and again after a revision. A crashed read posts nothing, because a
crash decided nothing.

## Shared CI plumbing (DRE-2550)

Product CI is product-specific — different stacks, different suites — but its
**plumbing** is not, and six independent copies of it is how a fix reaches one
repo and not the other five. What lives here is the machinery; what stays in
the product repo is which suites to run.

`.github/actions/setup-node-cached` sets up Node and puts `node_modules` in
place. Call it instead of writing your own `setup-node` + `npm ci` pair:

```yaml
# .github/workflows/ci.yml — bureau-pipeline ONLY, the canary; every other
# repo pins its `expected_ref` instead (see "Which ref a repo may use")
- uses: actions/checkout@v5
- uses: dreadnought-foundry/bureau-pipeline/.github/actions/setup-node-cached@main
  with:
    working-directory: console/web
    node-version-file: console/web/.nvmrc   # or node-version: "24"
- run: npx vitest run
  working-directory: console/web
```

`.github/actions/setup-python-cached` (DRE-2589) is the same thing for Python:
it sets up Python and puts a virtualenv of the repo's **pinned** tooling in
place. Call it instead of writing your own `setup-python` + `pip install` pair:

```yaml
# .github/workflows/ci.yml — bureau-pipeline ONLY, the canary; every other
# repo pins its `expected_ref` instead (see "Which ref a repo may use")
- uses: actions/checkout@v5
- name: Install test tooling (cached)   # name it — see below
  uses: dreadnought-foundry/bureau-pipeline/.github/actions/setup-python-cached@main
  with:
    python-version: "3.12"
    requirements: |
      requirements-dev.txt
- run: pytest tests        # the venv is on PATH for every later step
```

**Name the calling step.** GitHub's jobs API reports a composite action as
**one** step, under the *caller's* name — measured on run `32421767876`, whose
job returned only the caller's step names and never the action's own. So the
minutes report can only attribute cost to the name you write; an unnamed
`uses:` shows up as "Run ./.github/actions/setup-python-cached". (This holds for
`setup-node-cached` too.)

It takes requirements **files** and has no way to pass a package name. That is
the point: a `pip install pytest==9.1.0` in a job is a pin with a second home,
and installing bare names is what made a Dependabot bump exercise nothing
(DRE-2039). One manifest per repo, installed from that manifest.

`tests/test_ci_python_plumbing_once.py` is the guard: it fails if any workflow
here runs its own `pip install`, if a pin acquires a second home, or if a job
runs `pytest` without going through the action.

### `pytest-temp-in-memory` — pytest's temp folder in memory where the runner has one (DRE-10849)

`.github/actions/pytest-temp-in-memory` points pytest's temporary folder at
`/dev/shm/pytest-temp` for the rest of the job, when the runner has a usable
in-memory disk, and changes nothing when it does not. DeltaSolv measured temp
files on a network disk making its backend suite about three times slower
(1,459 s against 493 s, DRE-10844), and the fleet's RunsOn runners write to a
network disk too. One line before the test step adopts it:

```yaml
# another repo — pinned to the channel, like its stubs
- name: Keep pytest's temp folder in memory
  uses: dreadnought-foundry/bureau-pipeline/.github/actions/pytest-temp-in-memory@stable

# bureau-pipeline itself
- name: Keep pytest's temp folder in memory
  uses: ./.github/actions/pytest-temp-in-memory
```

It decides on the runner, as the job runs: `/dev/shm` must be a `tmpfs`
mounted without `noexec`, writable, with at least `min-free-mb` free (default
`1024`), and `PYTEST_DEBUG_TEMPROOT` must not be set already. Then it exports
`PYTEST_DEBUG_TEMPROOT=/dev/shm/pytest-temp` and sets the output `in-memory`
to `true`; otherwise it exports nothing and sets `false`. Either way the step
prints one line — `pytest-temp: in-memory root=… free_mb=…` or
`pytest-temp: on-disk reason=…` — and **never fails the job**: an error is
reported as `reason=error`.

**It does nothing for a suite that is not pytest.** Only pytest reads
`PYTEST_DEBUG_TEMPROOT`, which is why it is used instead of `--basetemp`: a
fixed `--basetemp` is emptied by every pytest that starts with it, so a suite
that starts a child pytest would have the child delete the parent's folder
mid-run. Under the variable pytest still makes a numbered folder per session
and keeps only its last three, and a command that passes its own `--basetemp`
still wins. Name the calling step as above: the jobs API reports the action
under the caller's name, and the epic's proof quotes its line from that step
(`config/proof-reach.json`). The rules and their reasons are in the script,
`pytest_temp.py`; `tests/test_pytest_temp_action.py` drives it against a fake
mount table.

### `tdd-commit-check` — the test-first commit order, fleet-wide (DRE-2694)

`.github/actions/tdd-commit-check` runs `scripts/check_tdd_commits.py` from a
product repo's own CI. The rule is the sentence the script prints (DRE-3009,
raised from the DRE-2022 once-per-branch floor): *Every code commit needs a
test commit since the previous code commit — for the first code commit, since
the branch began. Any code commit after the first may instead carry an
exemption from `config/tdd-exemptions.json`.*

```yaml
# .github/workflows/ci.yml in a product repo
tdd:
  name: TDD commit discipline     # the check-run name the fix loop matches
  if: github.event_name == 'pull_request'
  runs-on: ubuntu-latest
  steps:
    - uses: actions/checkout@v5
      with:
        fetch-depth: 0            # the check walks the PR's whole commit list
    - name: RED test precedes implementation
      uses: dreadnought-foundry/bureau-pipeline/.github/actions/tdd-commit-check@stable
      with:
        base-ref: ${{ github.event.pull_request.base.ref }}
        head-sha: ${{ github.event.pull_request.head.sha }}
        pr-author: ${{ github.event.pull_request.user.login }}
```

**Why it exists.** The checker was wired into this repo's `tests.yml` and
nowhere else. The fleet sweep of 2026-08-23 found the violation everywhere and
the detection in one place: portico #343 was **green and mergeable** with its
test committed after its code, and deltasolv runs no such check either. "Green"
across the fleet did not mean the order was right.

**The exemptions are data, and a branch cannot grant itself one.** The list in
`config/tdd-exemptions.json` has four entries. `deletion` is detected from the
diff: every code path in the commit adds zero lines. `refactor`, `config`
(configuration outside the ops paths, such as a `Dockerfile` or
`pyproject.toml`) and `generated` (a whole generated file) are claimed with a
git trailer, the last line of the commit message:

```
TDD-Exempt: refactor
```

An unknown id fails the commit, no exemption covers the first code commit,
and the run prints every honored claim on its commit's line (`claimed:
refactor`) for the critic to read against that entry's `critic_checks`. The
action reads the copy fetched beside the script, at the caller's ref, which
the pull request under check cannot edit. bureau-pipeline's own `tdd` job reads
it at the merge base instead, and a branch whose merge base has no list is
judged by the once-per-branch floor until it merges `main` in or rebases. A
red run names the failing commit, the code commit before it and every trailer
it could have claimed.

**Name the job `TDD commit discipline`.** GitHub publishes the check run under
the job name, and `scripts/unfixable_checks.py` matches on it (nested
`<caller> / <job>` names match too). A differently named job still gates the
merge; it just loses the fix loop's first-attempt escalation below.

**A red result has no automated path to green.** The finding is the ORDER of
commits that already exist, and the fix loop can add commits but not reorder
them — a missing trailer, too, is cleared only by rewording a commit that
already exists. So `agent-fix.yml` consults the registry BEFORE it spends an
attempt: it posts a hold naming the check and the remedy, parks the card in the
CEO's "needs you" lane, and stops — on the first attempt, not the second.
Clearing it is a human reordering or rewording the existing commits and
force-pushing; the content does not change.

Adoption elsewhere needs a release tag containing this action (see "Which ref a
repo may use") plus a one-job addition to each repo's own `ci.yml` — per-repo
work, not something this repo can do to another.

### `install-claude-code` — the binary is PROVED, not assumed (DRE-3414)

`.github/actions/install-claude-code` installs Claude Code, then asserts
`claude --version` actually answers. If it does not, it retries the install
exactly once; if it still does not, it fails the step with a `::error::` that
names an **install** failure and says out loud that it is neither the
credential nor the model.

Every reusable workflow here that runs a model calls it first, out of the
pinned pipeline checkout, and hands the proved path on to the vendor action:

```yaml
- name: Install Claude Code (asserted)
  id: install_claude
  uses: ./.bureau-pipeline/.github/actions/install-claude-code
- name: Critic review
  uses: anthropics/claude-code-action@<sha> # v1.0.270
  with:
    path_to_claude_code_executable: ${{ steps.install_claude.outputs.executable }}
```

**Why the `path_to_claude_code_executable` line is not optional.** Without it
the vendor action installs a second copy of Claude Code that this assert never
saw, and the step above proves nothing about the binary the model actually
runs.

**The version pin moved here, and it moves with the vendor pin.** Handing the
vendor action a path makes it skip its own install, so this action's `version`
input — not the vendor's — now decides which Claude Code the fleet runs. It
defaults to **2.1.354**, beside `claude-code-action` v1.0.270, which would
have installed 2.1.321. The two halves are the same version unless
`DECLARED_EXCEPTIONS` in `tests/test_check_action_pins.py` names the pair,
and that is the only way they may differ; this pair is the one it names
today (DRE-12046, below). It is deliberately not a floating channel: v1.0.218's Claude Code
2.1.265 is the installer that left no launcher, and `stable` could hand the
whole fleet a build like that. Until 2026-09-25 both halves sat at v1.0.217 /
2.1.263 (DRE-3416); DRE-3417 moved them together, because the API refuses
Claude Opus 5.5 from any Claude Code older than 2.1.280 (DRE-4852) and the
fleet builds on it. DRE-5116 moved them again, to v1.0.236 / 2.1.284 on
2026-09-28, because 2.1.282 did not know Claude Sonnet 5.5 and ran it on a
200K context window instead of its 1M. DRE-5121 built the tooling to make the
next move automatic: a model trial now comes back `degraded` when the run gave
the model less context or output than the Models API lists, and
`scripts/claude_code_pin.py` answers whether the pinned Claude Code lists a
model at full limits (`supports`), finds the release that does
(`latest-supporting`), and makes the raise of the vendor release and this
default together (`apply`). The daily model adoption workflow
(`.github/workflows/model-adoption.yml`, DRE-3898) calls it: when a candidate's
trial comes back `degraded`, or `supports` says the pin cannot run it, the run
opens ONE pin-raise pull request, trialled on the raised pin, instead of
adopting the model. Dependabot holds `claude-code-action` for every update
type, so that pull request (or a hand raise, as DRE-5116 made) is the only way
the pin moves — `tests/test_check_action_pins.py` and
`tests/test_model_cli_support.py` hold the pair. DRE-5121's raise went to
v1.0.270 / 2.1.321 on 2026-12-01. DRE-12046 raised this default alone to
2.1.354 by hand on 2026-12-21, for Claude Opus 5.6: from 2.1.339 on, a
release's model limits cannot be read, and no vendor release installed
2.1.354 that day. The vendor stayed on v1.0.270 on purpose. Its newer
releases turn on `restrict_untrusted_prs` by default, which denies the critic
and the fix agent every interpreter and test runner on a pull request a bot
opened, and that is nearly every pull request the fleet reviews. So the pair
is a declared exception. The next move of the vendor pin has to set
`restrict_untrusted_prs: "false"` on every step a pull request can reach,
or the review runs without being able to run anything.

**Why it exists.** On 2026-09-08 the vendor's own installer exited clean and
left no launcher. Nothing checked, so nothing failed at install time: every
Claude-running job in the fleet died minutes later on `Claude Code native
binary not found` — one turn, $0, which is byte-for-byte the fingerprint of a
stale credential. The first operator to look was sent to the token, the one
thing that was not wrong, and the fleet was down 72 minutes (DRE-3416). An
installer's exit code is not the thing we need; a launcher that answers is.

`tests/test_claude_install_asserted.py` is the guard and it **executes** the
script out of `action.yml` against a stub installer — "retries once" means the
installer really ran twice, and "fails loudly" means the process really exited
non-zero saying the word install. The same file sweeps `.github/workflows/`
and fails on any raw install left at any site, which is the only thing that
keeps the seventeenth site from being the one nobody wired.

**A failed install is also what the critic's neutral comment now names.** A
failed install skips both critic attempts, so both gates report an attempt
that left no execution record — and the crashed-twice branch of
`qa-review.yml` would blame a "startup/auth failure" that did not happen.
When the shared step is what failed, the comment says so instead.

Unlike the two actions above, this one is **internal**: it is called through
the `.bureau-pipeline` checkout by this repo's own reusable workflows, so it
rides `pipeline_ref` like every other internal path and the next section's
`uses:`-pinning question does not arise for it.

### Which ref a repo may use — this is not a style choice

**`@main` is for the canary only.** `standards/engineering.md` is explicit:
*"the fleet consumes `@stable` (paired `pipeline_ref: stable`, required since
DRE-2689), never this repo's live `main` — bureau-pipeline itself rides
`@main` as the canary channel, and every other repo rides the `expected_ref`
agent-bureau's `config/pipeline-channel.json` gives it."* A composite action
is no exception — it is consumed by the product repo's CI on its very next
run, so an unpinned reference means a bad merge here reprograms that repo's CI
with no canary soak and no promotion step.

**Every other repo pins to the channel ref its stubs are on** — `@stable`
today — exactly as those stubs do:

```yaml
# .github/workflows/ci.yml in a product repo — pinned, like its stubs
- uses: dreadnought-foundry/bureau-pipeline/.github/actions/setup-node-cached@stable
- uses: dreadnought-foundry/bureau-pipeline/.github/actions/setup-python-cached@stable
```

Unlike the internal checkouts inside a reusable workflow, this one takes **no
`pipeline_ref`** — a `uses:` reference cannot carry an expression. The ref is a
literal, so it must move in lockstep with the repo's workflow stubs and never
be left behind on `@main`. On a moving channel ref that costs nothing — the
tag advances and the reference follows; on a hand-cut `vN` it is part of the
operator's promotion step.

**No cut `vN` tag contains either action.** `v1`–`v5` were cut 2026-07-11 →
2026-07-21 and predate them, so `@v5` would not resolve to one. A product repo
therefore cannot adopt these until a release containing them is cut — which is
why Wave 1 sequences external adoption (Step 4) **after** automatic promotion
(Step 2). Adopting earlier would mean either an unpinned reference or a pin to
a tag that has no action in it.

Why it is not just `cache: npm`: `setup-node`'s own cache stores the
**downloads** (`~/.npm`), so a cache hit still pays the unpack and link on
every run — measured at 89s per web shard in `agent-bureau` against a warm
npm cache, 16% of that repo's billable CI minutes. This action caches
`node_modules` itself and skips `npm ci` outright on a hit.

Why it is not just `cache: pip`: same shape. `setup-python`'s own cache stores
`~/.cache/pip` — the downloads — so a hit still pays the resolve, the wheel
build and the install. `setup-python-cached` caches the virtualenv itself and
skips `pip install` outright on a hit. None of agent-bureau's three Python jobs
used even `cache: pip`, and because their install ran *inside* the test step,
its cost could not be separated from the suite's at all.

The **cache-break rule lives here and only here**: the key is the lockfile's
content plus the node version (for Python: every manifest's content plus the
**resolved** interpreter — a virtualenv is not relocatable across interpreters),
exact-match, no `restore-keys`. Don't reimplement it per repo — a partial
`node_modules` hit looks installed while holding another lockfile's packages, so
the suite fails far from the cause.

Two constraints worth knowing before you rely on it:

- **Caches are branch-scoped.** A cache saved on a PR branch is invisible to
  other branches; only `main` populates one for everybody. So a new adopter's
  own PR run is a MISS by design — the saving appears on the *next* PR.
- **A composite action must never check out this repo.** The outer `uses:` above
  is pinnable with a literal tag, but a checkout *inside* the action could not
  be — it would need `pipeline_ref`, and an action takes no `workflow_call`
  inputs — so it would escape the release channel entirely.
  `tests/test_shared_node_action.py` fails if one appears.

## Release channel: pinning, canary, promotion (DRE-2026)

The reusable workflows re-checkout this repo internally (into
`.bureau-pipeline/`) for their scripts, briefs, and standards. Those
checkouts thread the `pipeline_ref` workflow_call input
(`ref: ${{ inputs.pipeline_ref || 'main' }}`), so a pin only holds if the
stub sets BOTH halves:

```yaml
jobs:
  call:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/agent-task.yml@stable
    with:
      pipeline_ref: stable   # MUST match the ref on the uses: line
    secrets: inherit
```

**The pairing rule: whatever ref `uses: ...@<ref>` pins, `pipeline_ref` must
repeat.** The `uses:` ref pins only the top-level workflow YAML;
`pipeline_ref` pins everything that YAML checks out and executes
(scripts/briefs/standards). A stub that pins `uses:` but omits
`pipeline_ref` runs the pinned ref's YAML with `@main`
scripts — the exact chimera this channel exists to prevent. Omitting both
(plain `@main`, no input) is the rolling channel, unchanged.
`scripts/check_pipeline_ref.py` (a Pipeline Tests step, unit-tested in
`tests/test_pipeline_ref_threading.py`) fails CI here if any internal
checkout stops threading the input.

**One workflow does not leave its copy in the working tree.** `qa-review.yml`
moves the checkout to `$RUNNER_TEMP/bureau-pipeline` in the step right after
it and addresses it as **`$PIPELINE_DIR`** from then on (DRE-3226) — the
critic runs its experiments inside the reviewed repo, and a `git clean -x`
there deleted the scripts its own review still needed. The checkout, the ref
and the pairing rule above are unchanged; only where the files sit is. What
stays in the tree is `.github/actions` (a `uses: ./…` local action is only
resolvable under `$GITHUB_WORKSPACE`) and the assembled `agent-context.md`,
both read before the agent starts.

**Canary**: **bureau-pipeline itself is the canary and rides `@main`**
(with `pipeline_ref: main`), so every merge here soaks on the canary's real
traffic before the fleet sees it. Every other repo rides the `expected_ref`
agent-bureau's `config/pipeline-channel.json` gives it, which
`make check-channel-fleet` compares against every repo live. The fleet is one
step behind the canary, on `@stable` — see the `stable` section below for what
the fleet actually consumes.

**Promotion** (operator-only, never an agent): agents author, human
promotes, **harness proves** (DRE-2103). After a change has soaked on the
canary, the operator first runs the integration harness against the
candidate sha — the `pipeline_ref` input on `harness.yml` is exactly how a
candidate is tested pre-tag:

```bash
gh workflow run harness.yml --repo dreadnought-foundry/bureau-pipeline \
  -f pipeline_ref=<candidate-sha>
```

A green run stamps a success `integration-harness` commit status on the
sha it checked out (the stamp binds the TESTED sha — a dispatch run's own
head_sha records only the ref the workflow file was dispatched on). Only
then does the operator cut or re-point the next tag at that sha —

```bash
git tag -f v2 <candidate-sha> && git push origin v2 --force
```

— then re-points any stub pinned to the old tag (`@v1` → `@v2` together
with `pipeline_ref: v2`) repo by repo. `release-gate.yml` fires on every
`v*` tag push and goes loudly red when the tagged commit lacks a green
harness stamp (`scripts/release_gate.py`, fail-closed) — it cannot un-push
a tag, so a red run is the alarm to run the harness and re-point or drop
the tag. Rollback is the same move in reverse: re-point the stub back to
the previous tag pair (already-proved shas keep their stamps). Tags are not
PR-reviewable, so cutting/moving `vN` is deliberately a human step outside
the pipeline — and DRE-2551 left that exactly as it is.

**Scope of everything above: this is the operator's release path, not the
fleet's day-to-day channel.** No product repo has pinned a `vN` tag since
DRE-2553, so cutting one re-points nothing. `vN` is not dead — it is
the human-cut, human-moved release ref, and the harness command above is
still how any candidate sha earns its proof. What the fleet rides is the
next section. Read it before assuming otherwise.

**`stable`: proven automatically, and what the fleet pins (DRE-2551, then
DRE-2553).** There is now a second ref in this repo. `promote-channel.yml` keeps a moving tag,
`stable`, on the newest commit on `main` that carries a green
`integration-harness` stamp — `harness.yml` runs on every push to `main`,
so trunk commits have stamps of their own to read. The move is pushed with
the bot App identity, never `github.token`, precisely so `release-gate.yml`
(whose trigger now reads `["v*", "stable"]`) actually fires and validates
it; a repository variable, `CHANNEL_HOLD`, pauses promotion when set to a
reason, and unset means run. **Write that reason as
`who=<name> since=<ISO date> <why>`** — GitHub will not say who set a
variable or when (that API needs an admin token the workflows do not carry),
so the reason is the only record of who owns the hold, and a hold that skips
the convention is a hold nobody will own.

**The fleet pins `@stable`, and has since 2026-08-23 (DRE-2553).** This
section used to say the opposite — *"no product repo pins `@stable`;
nothing consumes this ref"* — and that is recorded here rather than quietly
deleted. It stayed wrong for four days while five PRs contradicted it: the
wave that shipped this channel staled its own engine's front page
(`agent-bureau`, `architecture/post-mortems/wave-1-the-safety-rail.md` §8).

What this channel automated is the *proof*, never the release: cutting or
moving a `vN` tag is still **operator-only**, exactly as the promotion block
above describes. No repo consumes a `vN` tag.

**And there is a by-hand path into the channel (DRE-4111).** Until
2026-09-17 `promote-channel.yml` had one trigger and no override, so a
harness failure that was not about the code froze `stable` outright: on
2026-09-16 the channel sat five merge commits and six merged pull requests
behind while four of the harness's five scenarios died on `API rate limit
exceeded for installation ID 123249480` — the worker App's hourly bucket,
empty — and every promote-channel run that night reported success having
promoted nothing.

```bash
gh workflow run promote-channel.yml \
  --repo dreadnought-foundry/bureau-pipeline \
  -f sha=<candidate-sha> \
  -f reason="harness 403 on the shared App bucket; DRE-4111"
```

Blank `sha` means the head of `main`. **This is not a way past the proof.**
The ordinary by-hand promote re-reads the candidate's own combined commit
status and still requires a green `integration-harness` there — from
whichever run stamped it, which is the entire case: the proof passed an hour
ago and the channel is still behind. Promoting past a red or absent status
is a separate, louder act (`-f force=true`), refused without a reason and
refused to a bot login, and it raises a warning on the run naming the mover.
Force is scoped to the proof alone: `stable` still cannot move backwards,
`CHANNEL_HOLD` still holds, and the candidate must still be reachable from
`main` — a by-hand harness run against a branch (`pipeline_ref`) stamps that
branch's head green, and a commit that never merged must not be promotable.
The push uses the bot App
token on this route too, so `release-gate.yml` fires and validates it. The
full record, the receipt vocabulary and the incident are in
`docs/self-hosting.md`, "Moving the channel by hand".

**A person can also put `stable` back** to a commit it has been on, in a
minute or two, with no proof run again. `-f go_back=check` says what that would
undo and moves nothing; `-f go_back=yes` does it:

```bash
gh workflow run promote-channel.yml \
  --repo dreadnought-foundry/bureau-pipeline \
  -f go_back=yes -f sha=<earlier-sha> \
  -f reason="<why>"
```

It sets `CHANNEL_HOLD` before it moves the tag, so nothing brings the bad
version back. Once the fix is on `main`, let `stable` move again with
`gh variable delete CHANNEL_HOLD --repo dreadnought-foundry/bureau-pipeline`.
The refusals are in `docs/self-hosting.md`, "Putting the channel back".

**agent-bureau's mirror tests are part of the proof (DRE-6496).** On
2026-10-09 the `operator-step` vocabulary reached `stable` and broke
agent-bureau's CI three times in one day, because each of its mirrors of this
repo's vocabularies is proven against `stable` — after the promotion. Now,
wherever a run would promote (the ordinary by-hand promote included), it first
runs every agent-bureau test that names `BUREAU_PIPELINE_DIR` or
`.bureau-pipeline` against the candidate, with agent-bureau at the head of its
default branch. A test that passes on `stable` and fails on the candidate
refuses the move as `mirror-tests-failed` and files one card in agent-bureau
naming the mirror that must follow; a test red on both is named `already red
on stable` and refuses nothing; a check that could not run is
`mirror-check-blocked` and proves nothing either way. `force` overrides both,
as it overrides a red harness stamp, and the forced warning names the mirror
result it overrode. Every receipt carries the result as one bounded line —
both counts, a few examples, and the run's `mirror-result` artifact as where
the full lists are (DRE-6683) — because an unbounded one, 1,238 tests long,
once stopped `Say what happened` from starting. Since DRE-6622 the check's test tools come from this
repository's `requirements-dev.txt`, installed beside agent-bureau's
requirements (which declare no pytest), and both of its pytest runs carry
`--no-cov`, because agent-bureau's coverage floor cannot be met by its mirror
tests alone. A `mirror-check-blocked` decision on a `main` or by-hand run fails
the run, after every receipt is written: on 2026-10-10 the check could not run
for six hours and every run held `stable` while finishing green. The record is
in `docs/self-hosting.md`, "agent-bureau's mirror tests are part of the proof".

**"Not proven yet" is a third answer, and the receipt says so (DRE-3076).**
A harness run can end without judging the commit at all: on 2026-09-03 the
SANDBOX's own reconcile sweep was rate-limited by Linear at 20:27 PT, and the
scenario waiting on it sat until the job's three-hour ceiling — no promotion,
50 commits behind, until an operator killed the run by hand. Each scenario wait
now carries its own ten-minute deadline, at which it reads the sandbox's most
recent sweep / gate / linear-sync run; a failed one ends the run inside a
minute with that failure quoted. The stamp stays red — unproven is not proven,
and the PR-gating check must still hold — but its description leads with
`harness blocked:`, and `promote-channel.yml`'s receipt then reads *blocked by
the sandbox, nothing proven either way, the next run re-proves* instead of
*harness failed*, which would send someone looking at a diff nobody judged.
The deadline is a liveness checkpoint, not a shorter budget: a healthy-but-slow
critic keeps its full 70 minutes.

Every consumer stub now rides `…@stable` **and** passes
`pipeline_ref: stable`. That input is **required** since DRE-2689 — a caller
must pass the same ref it pins in `uses:`, or it runs one ref's workflow YAML
over another ref's scripts, which defeats the pin entirely.

**This repo is the exception, deliberately.** Its own `uses:` are
fully-qualified `@main` self-callers, so a PR editing `merge-gate.yml`
cannot choose the logic that merges it — `@main` pins the gate to the
already-merged version. A standing decision, not an outstanding repointing.

**Which repo is on which ref is computed, never remembered here.** The
roster is `agent-bureau`'s `config/repo-map.json`; each repo's expected ref
and the reason for it live in `config/pipeline-channel.json`; and
`make check-channel-fleet` reads every repo live and compares the two. Ask
that command rather than trusting a number written into prose — the
sentence this replaced is what an enumeration looks like once the set has
moved (`adr-one-writer-per-fact`, DRE-2605).

**The harness proves `main`, not every pull request (DRE-4149).** Until
2026-09-17 `harness.yml` also ran on pull requests touching the boundary paths
(DRE-2103), and the merge gate's all-checks-green rule held any such PR whose
harness run was red. That run is gone. It largely re-proved `main` — the
sandbox's stubs ride `@main`, and the harness said so on every PR run
("agent-task.yml parses at <main sha> … which is NOT the commit under test") —
and on 2026-09-17, when the worker App's hourly GitHub allowance ran out
(DRE-4132), refused harness runs held six approved PRs behind a red check that
said nothing about their code while `stable` fell twelve merges behind. A PR
here now merges on the critic, the verifier and the unit/contract suite, the
bar every other repo in the fleet merges on; the harness runs once, on `main`,
where it decides whether `stable` advances. Nothing was required of it by
name — not in `scripts/merge_gate.py`, which keeps no list of expected checks,
and not in branch protection — so a PR head with no harness check simply
merges on the checks it has. To prove a risky branch BEFORE it merges,
dispatch the harness by hand: `gh workflow run harness.yml -f
pipeline_ref=<branch>`. That run proves; it does not gate.

**The accepted cost, named (DRE-4149).** A change that breaks the pipeline
end to end is found on `main` after it merges rather than on its pull request
before. `stable` does not move onto it, so no product repo sees it; Red-Main
Repair watches the harness on `main` (DRE-2820) and files the repair card.
With several merges between two `main` runs, the failing run names a range of
commits, not one.

## Channel staleness alarm — retired (DRE-6053)

The console's channel-health monitor (agent-bureau,
`console/backend/monitors/pipeline_channel_health.py`) raises the alarm when
`stable` stops advancing, around the clock since DRE-6050. The daily job this
repo ran for the same silence (DRE-2552) was retired on 2026-10-06; promotion,
`CHANNEL_HOLD` and the receipts `promote_channel.py` writes are unchanged.

## Missing-nightly alarm (DRE-4805)

A watcher for something ceasing to happen rather than going wrong. PR CI now
runs only the suites a change can reach and a nightly `schedule:` run on `main`
runs everything (`standards/engineering.md`, "CI: narrow per change, whole
every night"), which makes the nightly **the only thing that runs the suites a
pull request skipped**. If it quietly stops, those tests are never run again
and nobody knows.

`nightly-watch.yml` runs **hourly in this repo, on a schedule of its own** — it
must not depend on the repos it watches running anything — and raises one
console alert per nightly condition per owner (and one per repository whose
sweep has stopped, DRE-9866, or whose scheduled run skipped its main work,
DRE-15168) through `scripts/pipeline_notice.py`
(DRE-7456): `nightly_watch:<owner>:did_not_run` for a nightly that did not
run, `nightly_watch:<owner>:cannot_read` for a repo it could not read, both at
WARN. An hour that finds the condition gone resolves its key. When the
console's door cannot take a raise, the client files the deduplicated Linear
card the watcher filed before — its title, lane `Planning`, label
`repo:bureau-pipeline`. The decision is `scripts/nightly_watch.py`.

- **Who is watched is computed, never listed.** Every workflow, in every repo
  in `config/repo-map.json`, whose file on the default branch triggers on
  **both** `pull_request` and `schedule`. That is agent-bureau's `CI`
  (DRE-3656, live today), Portico's `CI` (DRE-4804) and this repo's
  `Pipeline Tests` once DRE-4807 gives it a schedule — none of which is named
  in the code. A scheduled sweep such as `reconcile.yml` has no
  `pull_request` trigger and is not a nightly — it has its own alarm, below.
  A repo that adds a nightly is
  watched from its first merge; one that removes it stops being watched. The
  `check_workflow_watchers.py` rule: a list that is remembered is a list that
  drifts, in the direction of watching less.
- **What alarms.** The newest `schedule`-event run of that workflow on the
  default branch is **more than 26 hours old** (a nightly plus two hours of
  slack — GitHub does not promise a scheduled run at the minute), or has been
  **queued or in progress for 3 hours**, or has **never happened at all** —
  the shape of a schedule GitHub disabled after 60 days of repo inactivity, a
  cron typo, or a workflow that errors before any job starts.
- **A new schedule gets a night's grace** (DRE-4851). A workflow with no
  schedule run yet counts as "never ran" only once its file last changed on
  the default branch more than 26 hours ago. Until then it is a new nightly
  waiting for its first run: it does not alarm, and it is not reported as
  having run. If GitHub will not say when the file last changed, the workflow
  is UNKNOWN.
- **A workflow file that is not on the default branch is not read.** The
  Actions API lists any workflow that has ever run, on any branch, so a probe
  that ran once on a deleted branch stays listed. GitHub's 404 for that file on
  the default branch means it is not a nightly on main, and it produces no
  reading. Only a 404 counts: a 403, a 5xx, a throttle or an answer that will
  not parse stays UNKNOWN.
- **A red nightly is not this alarm's business.** Red-Main Repair already
  fires on any failed run whose head branch is the default branch — it keys on
  the branch, never on the event — so a scheduled run that goes red is
  repaired like a push that goes red. Two alarms on one fact is how both get
  ignored.
- **UNKNOWN never passes.** A repo the token cannot read, a workflow file that
  will not fetch, a run listing GitHub declines: each is reported unknown and
  alarms, never as "nightly ok" (`standards/console-honesty.md` rules 1-3). A
  missing nightly takes the alert when both are true, because it is the
  actionable one, but the unknown is still named in the body. A key is
  resolved only by an hour that read everything it needs to say the condition
  is gone — a subject not read is never a condition cleared. A throttle is
  not an unknown (DRE-6461): a read GitHub refuses because the installation's
  hourly request budget is spent is listed as not read this hour, never as
  ran, and the watcher stops reading for the rest of that run. A throttle
  alone raises nothing on the hour it is seen — it is said only on the daily
  re-confirm hour, as the `cannot_read` alert — while a missing nightly or any
  other unreadable subject still alarms on any hour.
- **One token per owner.** An App installation token is scoped to one
  installation and the roster spans three owners, so the watch job is a matrix
  over the roster's owners with a token minted per owner — the shape the
  groomer's lookup legs use — and each owner gets its own keys and fallback
  card titles, so three concurrent jobs cannot race for one alert or card.
- **It holds no write on what it watches**, and a test fails if one appears.
  The one thing it sends is its own alert, with the OIDC token the watch job's
  `id-token: write` mints for the console's door. A red run is
  diagnosed by the medic (`Nightly Watch` is in its watch list). A run that
  never fires at all is not detected by anything in this repo — nothing polls
  for its absence — and that is stated here rather than papered over.
- **A repo whose sweep stops running is raised too** (DRE-9866). The same
  read of every workflow file finds each roster repo's sweep — a workflow
  whose file on the default branch is scheduled and has a job calling this
  repo's reusable `.github/workflows/reconcile.yml`, at any ref: every fleet
  repo's stub and this repo's `self-reconcile.yml`, never by name. **Only a
  full sweep counts** (DRE-10741): its newest full sweep on the default
  branch is read from one page of its runs by `scripts/sweep_clock.py`'s
  `last_full_sweep`, the one definition the Sweep Clock below reads too. A
  full sweep is a `schedule` or `workflow_dispatch` run, or a
  `repository_dispatch` run whose `arm` job is listed and not `skipped`. A
  run that has not finished does not count here — a dispatch still queued
  has not run, so the watch looks past it to the newest full sweep that
  finished, and one stuck in the queue is raised. A single-card pass the relay
  dispatches lists `arm` as `skipped` and is not a sweep that ran — on
  2026-12-14 DeltaSolv's single-card passes kept its newest run under an hour
  old all day while GitHub started its schedule twice, and this alert never
  fired. At most ten dispatched runs' jobs are read per repo; with no full
  sweep found, the last one is older than the oldest run read.
  Older than `silent_after_minutes` in `config/sweep-watch.json` (60), it
  raises **one console alert per repository**,
  `nightly_watch:<roster-slug>:sweep_silent`, at WARN, titled
  `A repo's sweep has stopped running — <owner/repo>`, beside any nightly
  alert that hour; the first hour that finds a full sweep inside the
  threshold resolves it. A sweep with no run yet is judged from its file's
  last change, an archived repo or one with no sweep says nothing, and a
  sweep whose file, runs or jobs cannot be read — or whose ten jobs reads
  found no full sweep inside the threshold — is the existing `cannot_read`
  and leaves its repo's key as it stands. DeltaSolv's sweep did not run for
  11 hours on 2026-12-08 with nothing saying so; the 07:23Z watch would have
  raised it. The watcher re-runs nothing — starting sweeps is the Sweep
  Clock's job, so while the clock works a repo never reaches this threshold
  and the alert means even the clock is not keeping it swept.
- **A scheduled run that ended green without doing its main work is raised
  too** (DRE-15168), in workflows that run only on a schedule as well. A
  workflow names its main work in its own file, in one comment line, and on a
  second line says that a skip is on purpose:

  ```yaml
  # nightly-main-work: <job id> / <step name>
  # nightly-main-work-skips: <reason>
  ```

  The watcher looks that step up in the newest finished `schedule` run on the
  default branch. When the run ended green and every leg of the job skipped
  the step, or the job itself was skipped, it raises one console alert per
  repository, `nightly_watch:<roster-slug>:main_work_skipped`, at WARN, titled
  `A scheduled run skipped its main work — <owner/repo>`. The key resolves when
  no marked workflow of that repository is skipped, not read or red. A mark
  whose job or step the run does not list, and a run whose jobs cannot be
  read, is the existing `cannot_read`. A red run, or no finished run yet,
  neither raises nor clears. Such a workflow is never called late: it may be
  weekly. A scheduled workflow with no mark raises nothing and is counted. The
  `Decide` step's log carries one line per owner: `nightly-main-work:
  owner=<owner> marked=<n> done=<n> skipped=<n> on-purpose=<n> unread=<n>
  unmarked=<n>`. This repo marks `hygiene.yml`, `groom-week.yml` and
  `parts-sweep.yml`.
- **The Sweep Clock starts the full sweep a stopped schedule did not**
  (DRE-10741). `.github/workflows/sweep-clock.yml` runs at :13, :28, :43 and
  :58, one matrix leg per roster owner with that owner's worker App token,
  and `scripts/sweep_clock.py tick` sends one `repository_dispatch` of type
  `reconcile`, with no `reason` and no `identifier`, to each repo whose last
  full sweep is older than `clock_after_minutes` (25) — so the stub runs the
  full pass, `arm` included. A healthy schedule fires about every 16 minutes
  and is never past 25, so a healthy repo is not swept twice; a stopped one
  gets a full sweep at least every 30 minutes, each costing exactly what one
  scheduled sweep costs. Nothing is started for an archived repo, a repo with
  no sweep, a sweep whose workflow is not `active`, a sweep still in flight
  (however long it has waited — one that never starts is the watch's to
  raise), a sweep whose own file takes no `repository_dispatch` of type
  `reconcile` (GitHub accepts a dispatch nothing listens for with the same
  204, so it would start nothing and read as started), or a reading that did
  not come back. Each tick writes one line per repo to the step summary —
  the slug, the age of its last full sweep, the age of its newest `schedule`
  run, and started, skipped as recent, skipped as not active, no dispatch
  because its sweep does not listen, or not read — and the number of GitHub reads it made. A dispatch
  GitHub refuses fails the leg, naming the repo and GitHub's answer, after
  the owner's other repos are read. Every repo's own stub, its `*/15`
  schedule included, is unchanged: the clock runs beside it.
- **Known limit.** A WARN alert stays on the console and is never emailed.
  This alarm reaches exactly as far as the console's panel — or the fallback
  card while the door is down — and no further.

## Layout

- `.github/workflows/` — the reusable workflows (must live here for
  `workflow_call` to resolve them)
- `.github/actions/` — composite actions the product repos' own CI calls, for
  plumbing that should exist once rather than six times (DRE-2550). Pinned by a
  literal tag in the caller's `uses:` line, moved by the promotion step; NOT by
  `pipeline_ref`, which is a `workflow_call` input an action cannot receive.
  For that reason they must never check this repo out — see above.
- `scripts/linear_ops.py` — Linear CLI (stdlib only); `scripts/reconcile.py`
  imports it as a sibling. Jobs check this repo out into `.bureau-pipeline/`
  inside the product checkout and call
  `python3 .bureau-pipeline/scripts/<x>.py`.
- `standards/` — the canonical shared rules, injected per role by
  `scripts/assemble_context.py`. See `standards/README.md` for the mapping.
- `briefs/` — agent role briefs (engineer, planner). Generic by design:
  repo-specific facts belong in the product repo's
  `.github/bureau/overrides.md`.

## Onboarding a new product repo

1. Copy another product repo's eight stub workflows; adjust the
   `workflow_run` lists in `medic.yml`/`merge-gate.yml`/`red-main-repair.yml`
   to include the repo's own CI workflow names — **every** workflow that runs
   on a push to the default branch belongs on the repair stub's list, not just
   the one you think of first (DRE-2820; `python3
   scripts/check_workflow_watchers.py <the repo's .github/workflows>` answers
   it from the files). Then run
   `python3 scripts/fix_concurrency.py audit .github/workflows` against the new
   stubs — the `agent-fix` group is the one a copy gets silently wrong
   (DRE-2810).
2. Write `.github/bureau/overrides.md` (and `setup.sh` if agents need an
   environment beyond a bare runner).
3. Set the six secrets, install both bureau Apps, and register the repo slug
   with the relay Lambda.
4. Add the `tdd-commit-check` job to the repo's own `ci.yml`, named exactly
   `TDD commit discipline` (the snippet is under **Shared CI plumbing**). Skip
   it and the repo absorbs the test-first violation silently: the 2026-08-23
   sweep found portico #343 green and mergeable with its test committed after
   its code, because the check ran in one repo and the discipline was broken in
   four. The job name is load-bearing — `scripts/unfixable_checks.py` matches
   the published check-run name to escalate the fix loop on its first attempt.
5. Keep `.github/bureau/design-system.json`, which the onboarding scaffold
   ships with every list empty, and fill in the repo's parts folders: the
   folders its atoms, molecules, organisms and templates ship from. That file
   is how the pipeline knows the repo's design system exists, judges its UI
   pull requests by the shared-parts rule (`standards/design-system.md`), and
   hands every UI-building agent its parts catalog. A repo with no shared parts
   yet leaves the lists empty until its first part ships. The contract is
   [`docs/design-system-declaration.md`](docs/design-system-declaration.md).
