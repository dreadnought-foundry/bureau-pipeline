# Self-hosting: bureau-pipeline on its own rail

The go-live record for DRE-1929 Option A ("agents author, human promotes,
**harness proves**" — ADR `adr-bureau-pipeline-self-host.md` in the
agent-bureau repo; the third clause added by DRE-2103).

## The facts

- **bureau-pipeline became a dispatch target on 2026-07-11.** Cards labeled
  `repo:bureau-pipeline` now ride the same rail as any product repo: the
  relay dispatches here, the `self-*` stubs (merged in PR #74) call this
  repo's own reusable workflows, and the normal build → PR → critic →
  merge-gate flow applies.
- **The fleet consumed tagged releases at go-live — it rides `@stable`
  now.** v1 = `7ff9374` (the commit the operator cut the annotated `v1` tag
  at), and on go-live day the product repos were pinned to `@v1` with a
  matching `pipeline_ref: v1`. Since DRE-2553 (2026-08-23) every consumer
  stub rides `@stable` with `pipeline_ref: stable` — see the `stable` entry
  below.
- **bureau-pipeline itself rides `@main`** — the canary channel. Every
  merge to main soaks on this repo's own real traffic before the fleet sees
  it. Which ref any other repo rides is its `expected_ref` in agent-bureau's
  `config/pipeline-channel.json`, which `make check-channel-fleet` compares
  against every repo live; this page names none (DRE-10502).
- **A merge to main here is not live for the fleet until the harness
  proves it.** The fleet rides `stable`, which advances by itself to the
  newest proven commit on `main` (DRE-2551, DRE-2553) — see the `stable`
  entry below. Until 2026-08-23 the gate was a person: the operator cut or
  re-pointed the `vN` tag at the soaked sha, and agents authored while a
  human promoted. The proof `stable` waits for is that gate now. What stays
  a human call is the `CHANNEL_HOLD` pause and the `vN` cut, which nothing
  rides.
- **The harness proves every release (DRE-2103).** The operator cuts `vN`
  only after a green integration-harness run against the candidate sha —
  the `pipeline_ref` input on `harness.yml` is how a candidate is tested
  pre-tag:

  ```bash
  gh workflow run harness.yml --repo dreadnought-foundry/bureau-pipeline \
    -f pipeline_ref=<candidate-sha>
  ```

  A green run stamps a success `integration-harness` commit status on the
  tested sha; `release-gate.yml` fires on every `v*` tag push (and, since
  DRE-2551, on `stable` — see below) and goes
  loudly red when the tagged commit lacks that stamp
  (`scripts/release_gate.py`, fail-closed). Since DRE-2551 the harness runs
  on every push to `main`, so trunk commits carry a stamp of their own. It
  does NOT run on pull requests (DRE-4149 — it did, on the boundary paths,
  from DRE-2103 until 2026-09-17; see "The harness proves main" below).
  Every attempt OPENS the same context `pending`
  before it runs a scenario (DRE-3515): a commit status stands on the sha
  until something posts over it, so before this a re-run spent its whole
  length under the previous attempt's verdict — on 2026-09-09 PR #332 read
  `blocked` on the console while the harness was re-proving the very check it
  was reporting. Pending is still RED to `release_gate.py`; nothing promotes
  on a run that has not finished.
- **`stable` moves itself; `vN` is still cut by hand (DRE-2551).**
  `promote-channel.yml` keeps one moving tag, `stable`, on the newest
  commit on `main` carrying a green `integration-harness` stamp — and, since
  DRE-6496, one that agent-bureau's mirror tests accept (see "agent-bureau's
  mirror tests are part of the proof" below). No
  operator is involved in the ordinary case (there is a by-hand route since
  DRE-4111 — see below), the repository variable `CHANNEL_HOLD` pauses it
  (unset means run), and `release-gate.yml` fires on `stable` too, so an
  automatic move is validated exactly like a hand-cut tag. Two facts are
  the point of this entry:

  - **The fleet pins `@stable`, and has since 2026-08-23 (DRE-2553).**
    Every consumer stub rides `…@stable` with the paired
    `pipeline_ref: stable`, required since DRE-2689. Which repo is on which
    ref is computed by agent-bureau's `make check-channel-fleet`, never
    counted here. This entry said the opposite until DRE-2709.
  - **What stays manual is the pause and the `vN` cut.** `CHANNEL_HOLD` is
    a person's call, and cutting or re-pointing a `vN` tag stays
    operator-only, exactly as the README describes. When a plan wants the
    channel paused, the act is a machine-step row setting `CHANNEL_HOLD`,
    never a card for a person, and the call is the CEO's, made by approving
    that plan (DRE-9734). No repo consumes a
    `vN` tag, so a cut re-points nothing — the gate between a merge here
    and anything the fleet runs is the proof `stable` waits for.

  - **A quiet channel says so.** The console's channel-health monitor
    (agent-bureau, `pipeline_channel_health`) raises the alarm when `stable`
    has stopped advancing, around the clock since DRE-6050. It replaced the
    daily job this repo ran for the same silence (DRE-2552), retired by
    DRE-6053. Still set `CHANNEL_HOLD` to `who=<name> since=<ISO date>
    <why>`: GitHub will not say who set a variable or when, so the reason is
    the only record of who owns a hold.

  - **A stale channel turns Promote Channel red (DRE-10930).** A run on
    `main` or a dispatch that did not promote fails, with one `::error::`
    line opening `channel-stale:`, when the oldest first-parent commit
    `stable` lacks was committed more than `STALE_AFTER_HOURS` (24) hours
    ago and no commit newer than `stable` carries a green
    `integration-harness` status. The time is `channel_hold.py since`, read
    through GitHub's API; a `CHANNEL_HOLD` pause stays green, and so does a
    run that could not read the time (one warning). The medic reads the
    line as `channel_stale` — the alarm, not a crash — and neither retries
    nor diagnoses the run.

  - **A hung job is re-run, and a hold is diagnosed (DRE-8655).**
    `channel-watch.yml` (`Channel Watch`) runs every 10 minutes. A hung
    `Pipeline Tests` job on `main` is canceled and its run re-run once, by
    the App, so the re-run's completion wakes Promote Channel
    (`scripts/hung_job.py`) — unless the `ci` runner column still names the
    service the job hung on, in which case the re-run is held and a later
    pass makes it once the column has moved (DRE-8817,
    `scripts/runner_service.py`). A hold of 2 hours raises
    `pipeline_notice:channel_hold:stable` with its diagnosis — the failing
    job, or one stuck 2 hours by its own clock, and what to do next — and a hold standing between 06:00 and 06:29 PT
    is raised before the briefing, once it is 45 minutes old; a pass that finds no hold resolves it
    (`scripts/channel_hold.py`). Set the repository variable
    `HUNG_JOB_WATCH` to `off` to stop the cancels and re-runs; the watch
    keeps reporting what it would have done. Unset means live.

  - **Every move is a Linear release (DRE-4872).** Once it has moved
    `stable` and read the ref back, `promote-channel.yml` writes release
    `stable-<short sha>` to the `bureau-pipeline-channel` pipeline that
    `.github/bureau/release.json` declares (`scripts/release_linear.py`). It
    carries the cards the merges since the previous `stable` name, and its
    note names the Integration Harness run that proved the sha. A held
    channel writes nothing, and a Linear failure is one warning line that
    never fails or reverses the promotion.

  So `stable` is the fleet's channel: it is always the newest proven sha
  on `main`, and a merge reaches the fleet when the channel advances to it
  — not when the pull request merges, and not when anyone cuts a tag.
  DRE-2551 left open whether the fleet would pin `stable` directly and
  retire the manual cut. DRE-2553 decided it on 2026-08-23, and DRE-2689
  made the paired `pipeline_ref: stable` required.
- **Vendor actions ride the same channel, by SHA (DRE-3418).** Every
  third-party `uses:` in `.github/workflows` and `.github/actions` is pinned
  to a 40-char commit sha with its release in a trailing `# vX.Y.Z`
  comment (exactly three components); `scripts/check_action_pins.py` runs in
  `tests.yml` and fails on any that is not. Our own `dreadnought-foundry/*`
  references are exempt by name — they ARE the channel described above — and
  so are local `./` paths and `docker://` images. The checker is one file
  carried in two repositories (DRE-6770): agent-bureau runs the same bytes
  over its own tree and its scaffold stubs, its parity test compares its copy
  byte for byte against `stable`, and `scripts/mirror_check.py` runs that
  test before `stable` moves — so change it here, and agent-bureau copies
  it. So a vendor release reaches
  the fleet exactly the way our own code does: **Dependabot proposes, the
  harness proves, the channel carries.** The bump arrives as a PR the critic
  reviews and the harness exercises against the real action, and only then
  does `stable` carry it to the fleet. Before this, nothing
  stood in between: on 2026-09-08 the floating `claude-code-action@v1` tag
  moved to v1.0.218 and every Claude-running job in the fleet died for 72
  minutes (DRE-3416). A floating major also gave Dependabot nothing to bump,
  since a patch release moves the tag silently. `claude-code-action` is the
  one vendor action Dependabot does not propose: `.github/dependabot.yml`
  holds it for every update type (DRE-5121). Its pin moves through the model
  adoption workflow's pin-raise PR (`model-adoption.yml`, DRE-3898, calling
  `scripts/claude_code_pin.py`), trialled on the raised pin before the harness
  and the channel see it, or by hand.

## Queue behind, never cancel (DRE-3070)

`stable` advances only for a commit the harness PROVED, so the channel moves
at the speed the harness finishes — and one sandbox repo means one harness run
at a time. On a busy evening that is a queue, and how the queue behaves is the
difference between a channel that lags and a channel that stops.

**The rule: `harness.yml` holds `cancel-in-progress: false`, and it is
load-bearing for the channel, not just for the sandbox.** The run proving
commit N is allowed to finish and promote; the newest head queues behind it.

**Why `cancel-in-progress: true` would be exactly wrong here.** It reads like
the efficient choice — why prove a commit nobody is on any more? — and it
freezes the channel outright. Every merge would kill the run proving the merge
before it, so on the nights with the most changes waiting, no run would ever
finish and `stable` would never advance. The mechanism built to keep the fleet
off an unproven commit would instead hold it on a stale one, indefinitely.

**What the rule costs, and why that cost is accepted.** GitHub keeps at most
ONE pending run per concurrency group, so a head still waiting when the next
push arrives is cancelled *before it starts*. Intermediate heads are therefore
skipped: the channel advances to N, then to the latest, rather than to every
commit in between. That is the trade — a skipped head, never a skipped
channel. In the run list those skips look alarming and are not: a displaced run
has `run_started_at == created_at`, because it never ran.

**The gap that used to sit here, and how it closed.** The group was once one
constant shared by the `push` and `pull_request` triggers, so a PR harness run
and the trunk's proving run competed for the same pending slot and the trunk's
could lose (2026-09-03, run `33832750432`, `main@46ca2476`, displaced by the
DRE-3059 PR run). DRE-3075 gave `main` its own lane; DRE-4149 then removed the
pull-request run altogether, so `integration-harness-main` is the only lane
and the only runs in it are pushes to `main` and by-hand dispatches.

**A promote run canceled while pending is covered by the look-back
(DRE-9069).** `promote-channel.yml` has a one-pending-run group of its own,
`promote-channel`, so the promote run that would have moved `stable` onto a
proven commit can be dropped before it starts, and an older proven commit was
never offered again. Now a promote run on `main` that refuses its own commit
at the harness proof — `harness-cancelled-by-newer-push`, `harness-failed`,
`harness-blocked-by-sandbox`, `harness-blocked-by-github-queue` or
`no-harness-stamp` — walks main's first-parent chain from main's head, at
most 20 commits, stopping at `stable`, and puts the newest commit with a green,
unblocked `integration-harness` stamp through every gate: its status, its
ancestry, its own unit suite, the hold and the mirror check. The outcome words
are the ones in the table below, and the decision line names both commits, the
refusal word of the run's own commit and how many commits were read. The
release, the decision record and the run summary name the run behind the
promoted commit's own stamp as its proof, never the starting run, which was
about the refused commit; and a chain that could not be read says so, rather
than that main's history ended. The
hold, the unit-suite and mirror refusals and every by-hand dispatch never look
back, so force stays a person's alone.

### The harness proves main, not every pull request (DRE-4149)

From DRE-2103 until 2026-09-17 the harness also ran on pull requests touching
the boundary paths, and a red run held the merge. It no longer does:

- **The PR run largely re-proved `main`.** The sandbox (`bureau-harness`)
  rides `@main` by standing decision and GitHub resolves that ref at dispatch.
  The harness logged it on every PR run — *"agent-task.yml parses at <main
  sha> (refs/heads/main), which is NOT the commit under test"* — and DRE-3101
  had already handed a PR run `main`'s own sweep and probe rules. The run that
  proves the merged result is the one on `main`, and it runs anyway.
- **It was not free.** On 2026-09-17 the worker App's hourly GitHub allowance
  ran out near the end of every hour (DRE-4132). Every harness run that needed
  GitHub in that stretch was refused, so six approved PRs were held by a red
  harness that said nothing about their code, and `stable` sat twelve merges
  behind — with about ten PR runs that morning, each up to 26 minutes of
  polling, among the heaviest spenders of that same allowance.

**What a pull request merges on now:** the critic's approval and the
verifier's verdict, both bound to the head, and the unit/contract suite — the
bar every other repo in the fleet merges on. The merge gate keeps no list of
checks it expects, and branch protection on `main` requires only `scripts unit
tests` and `TDD commit discipline`, so a head with no harness check waits for
nothing (`tests/test_harness_gate_evidence.py`).

**What did not move:** `stable` advances only on a harness run that SUCCEEDED
on `main`, and Red-Main Repair watches the harness on `main`. Products ride
`stable`, so nothing reaches a product repo without a green harness, exactly
as before.
Since DRE-6968 the decision can also weigh the commit's own `Pipeline Tests`
run on `main` (`--unit-suite`), and refuses a commit whose suite is red or
still running. Since DRE-6993 that suite is weighed on every run, and the
suite's end starts the promotion too, so `stable` moves once the later of
the harness and the suite has ended green.

**Runs on `main` collapse to the newest commit** — by the rule above and
nothing else: the proof in progress is never cancelled, the newest head waits
behind it, and a head in between is dropped before it starts.

**Proving a risky branch before it merges** is still possible and is now a
deliberate act: `gh workflow run harness.yml -f pipeline_ref=<branch>`. The
run rides `main`'s lane (it queues; it never runs beside `main`'s proof), and
it proves without gating — its check run lands on the dispatch ref's tip and
its stamp is a commit status, which the merge gate never reads.

**The accepted cost, named (DRE-4149).** A change that breaks the pipeline
end to end is found on `main` after it merges rather than on its pull request
before. `stable` does not move onto it, so no product repo sees it; Red-Main
Repair watches the harness on `main` (DRE-2820) and files the repair card.
With several merges between two `main` runs, the failing run names a range of
commits, not one.

`tests/test_harness_proves_main.py` pins the triggers, so the pull-request run
cannot return without someone deciding it should.

### Reading a channel that did not move

Every completed harness run on `main`, every completed `Pipeline Tests` run on
`main` (DRE-6993), and every by-hand dispatch leaves a promote-channel receipt
naming one outcome, so "the channel is quiet", "the channel is starved" and
"that run was never about the channel" are different strings instead of the
same silence. A run on any other branch no longer starts the promotion at all.
A run started by `Pipeline Tests` names that run under "Woken by", never as the
harness run, and its conclusion is the suite's: a red suite reads
`unit-suite-red`, not `harness-failed`.

| receipt | what happened | what to do |
| --- | --- | --- |
| `harness-passed-promoting` | green run, strictly ahead — `stable` moved | nothing |
| `harness-run-not-on-main` | a run whose branch is not `main` (before DRE-4149, a PR-head run); it proved a commit that is not on the trunk. Since DRE-6993 such a run no longer starts the promotion, so this receipt is no longer written | nothing — it was never a candidate |
| `harness-cancelled-by-newer-push` | displaced by a merge train; never started | nothing — it advances when the trunk quietens |
| `harness-failed` | the harness went red on this commit | a red trunk; the medic and `red-main-repair.yml` own it |
| `channel-held` | `CHANNEL_HOLD` is set; a go-back sets it too, and its text then says who put `stable` back and why | clear the variable when the hold is done — after a go-back, once the fix is on `main` |
| `channel-hold-unreadable` | `CHANNEL_HOLD` could not be read after five tries, so whether a person paused the channel is unknown and nothing moved | nothing to clear — run Promote Channel again |
| `by-hand-went-back` | a person put `stable` back to a commit it had been on, and automatic promotion is held | read the reason; once the fix is on `main`, clear `CHANNEL_HOLD` — see "Putting the channel back" below |
| `harness-blocked-by-sandbox` | the harness never judged this commit — its own sandbox (reconcile/merge-gate/linear-sync) failed first | nothing proven either way; the next run re-proves this trunk |
| `harness-blocked-by-github-queue` | GitHub left a sandbox run queued with no jobs, and it stayed stuck through the harness's two re-runs (DRE-6147) | nothing proven either way; GitHub's queue, not the code — the next run re-proves this trunk |
| `harness-inconclusive` | rate-limited: GitHub refused the harness for a rate limit that outlasted its wait, and no scenario failed for real (DRE-9068). The stamp leads `harness blocked: GitHub rate limit` | nothing proven either way and not a red trunk — re-run the harness once the limit resets, or let the next push re-prove the trunk |
| `no-harness-stamp` | no green `integration-harness` status on this sha | fail-closed by design; check the harness run |
| `not-ahead-of-channel` | already there, or behind | nothing — a promotion never moves the channel backwards, forced or not |
| `by-hand-promoting` | a person promoted a commit the harness had already proved | nothing — the run records who, when and why |
| `by-hand-forced-promoting` | a person promoted PAST the harness, the agent-bureau mirror check (DRE-6496) or the commit's own unit suite (DRE-6968), with a reason on the run; the warning names the mirror or unit-suite result it overrode | read the reason; the commit is on the channel unproven |
| `by-hand-candidate-not-on-main` | the named sha is not reachable from `main` | name a merged commit; a green PR head is not one |
| `by-hand-force-needs-reason` | `force` with no reason | dispatch again with the reason that makes it safe |
| `by-hand-force-not-operator` | `force` asked for by a bot login | forcing is operator-only; a person dispatches it |
| `mirror-tests-failed` | agent-bureau's mirror tests pass on `stable` and fail on the candidate (DRE-6496); the reason counts the failing tests and names the first few with the file each mirrors; the full list is the run's `mirror-result` artifact (DRE-6683) | agent-bureau's mirror follows first — the run filed one card there (`card owed` if Linear refused it); the next run re-evaluates. The tests ran, so the refusal offers no `force`: forcing past it promotes the break (DRE-11449). The one case `force` is still the way past is the agent-bureau drift deadlock — see "The companion this does not build" below |
| `mirror-check-blocked` | the mirror check could not run — a token, clone or install that failed, pytest that would not start, a run past its time limit, or no result at all | nothing proven either way; on a `main` or by-hand run the run fails so the hold is seen (DRE-6622) — read its reason, and `force` is the way past it |
| `unit-suite-red` | the commit's own `Pipeline Tests` run on `main` ended `failure` or `timed_out` (DRE-6968); the reason names the run | a red trunk; Red-Main Repair owns it — `stable` moves to the next commit whose suite is green |
| `unit-suite-not-finished` | the commit's own `Pipeline Tests` run on `main` has not finished; `stable` waits for it, and the decision record files it as `channel-advancing` (DRE-6993) | nothing — the suite's end starts the promotion again |
| `unit-suite-unproven` | no readable record of the commit's own `Pipeline Tests` run, or one that ended without a verdict (a cancelled run) | nothing proven either way; on a `main` or by-hand run the run fails so the hold is seen (DRE-6993) — check the suite's run, run it again, and on the by-hand route `force` is the way past it |

Before this, those runs concluded `skipped` with nothing else on them: on
2026-09-03 four consecutive PR-head runs each produced one, and learning that
nothing was wrong meant opening all four.

Since DRE-5214 the same runs also leave two GitHub deployment records, so the
console's Train Yard can see the pipeline beside every other train
(`scripts/channel_record.py`). Every main or by-hand run records one
release-train decision under the `pipeline-channel` surface: `release` when
`stable` moved, `no-op` when it already carried the candidate
(`not-ahead-of-channel`), and `held` for every other outcome above — a
go-back records `no-op` with the train's own code, `rolled-back` — with the
gating run and its failing scenarios in the reason. Each tag move also posts
one `release` deployment to the `pipeline-channel` environment, versioned
`stable@<short sha>` and carrying `from_sha` / `to_sha`. Both are
best-effort: they are written after the tag move, and a refused post never
changes the run's result or whether `stable` moved.

### Moving the channel by hand (DRE-4111)

Until 2026-09-17 `promote-channel.yml` was triggered by exactly one thing — a
`workflow_run` on the harness — with no dispatch, no inputs and no override.
**There was no way for a person to promote the channel.** That is fine while
the harness is a signal about the code; it stops being fine when the harness
fails for a reason that is not about the code, because then `stable` freezes
and the only move is to re-run the harness and hope.

**2026-09-16, the incident this closes.** `stable` sat at `8b54d629a` while
`main` reached `34807775b` — five merge commits and six merged pull requests
behind, including four cards unblocked that afternoon. The harness on main
failed at 01:00Z and 01:05Z, and four of its five scenarios died on the same
line:

```
GitHub API 403: "API rate limit exceeded for installation ID 123249480"
```

The fifth, `lane_contract`, is read-only and passed 15 of 15. Nothing was wrong
with any merged commit — the worker App's hourly bucket, the fleet's known
single point of throttling, was empty, and the harness needs it to drive the
sandbox. Meanwhile every promote-channel run reported SUCCESS, because every
step is guarded on the harness conclusion and a failed harness skips them all.
A row of green runs that promoted nothing read exactly like a channel that was
up to date. The recovery was manual and lucky: read the 403, check the bucket
had refilled (4,280/5,000), re-run the harness on the same sha.

**The ordinary by-hand promote** — a commit the harness HAS proved, just not on
the most recent run:

```bash
gh workflow run promote-channel.yml \
  --repo dreadnought-foundry/bureau-pipeline \
  -f sha=<candidate-sha> \
  -f reason="harness 403 on the shared App bucket; DRE-4111"
```

`sha` may be left blank for the head of `main`. This is **not** a way past the
proof: it re-reads the candidate's own combined commit status and still
requires a green `integration-harness` there. What it drops is the requirement
that the newest run be the one that proved it.

**Forcing past a red or absent status** is a separate, louder act — `-f
force=true`, refused without a reason and refused to a bot login, and it raises
a warning on the run naming the mover and the reason:

```bash
gh workflow run promote-channel.yml \
  --repo dreadnought-foundry/bureau-pipeline \
  -f sha=<candidate-sha> -f force=true \
  -f reason="who=<name> <why this is safe>"
```

**What force does NOT override**, and why the list is short. The harness is
what proves a commit, and `bureau-harness` is deliberately the one repo kept
off the channel so promotion can never validate itself — so force is scoped to
the proof alone:

- the **ancestry rail**: `stable` still cannot move backwards, forced or not
  (putting it back is its own act, below);
- the **hold**: `CHANNEL_HOLD` is a standing instruction not to advance the
  channel, and a by-hand promote does not talk over it;
- the **trunk check**: the candidate must be reachable from `main`.
  A by-hand harness run against a branch (`pipeline_ref`) stamps that
  branch's head with a green `integration-harness` of its own — as every PR
  head's run did before DRE-4149 — so without this check a by-hand promote
  could put `stable` on a commit that never merged, the proof present and the
  code unshipped.

Since DRE-6496 the proof has two parts — the harness stamp and agent-bureau's
mirror tests — and **force overrides both**: it promotes past
`mirror-tests-failed` and `mirror-check-blocked` exactly as it promotes past a
red stamp, under the same `by-hand-forced-promoting` warning, which now names
the mirror result it overrode. The three rails above still hold. An ordinary
by-hand promote, without `force`, runs the mirror check like any other.

The push is made with the bot App token on this route too, so
`release-gate.yml` fires and validates the move exactly as it does an
automatic one. The `promote-channel` concurrency group is declared at workflow
level, so a person and the automatic mover queue for the ref rather than race
for it. A go-back cancels the promotion that is running instead of waiting.

### Putting the channel back

When a version `stable` moved to turns out to be bad, a person can put the
channel back in a minute or two, without a revert and without running the proof
again. First ask what it would undo. This moves nothing, and with no `sha` it
only lists the last few commits `stable` was on:

```bash
gh workflow run promote-channel.yml \
  --repo dreadnought-foundry/bureau-pipeline \
  -f go_back=check -f sha=<earlier-sha> \
  -f reason="<why>"
```

Then do it:

```bash
gh workflow run promote-channel.yml \
  --repo dreadnought-foundry/bureau-pipeline \
  -f go_back=yes -f sha=<earlier-sha> \
  -f reason="<why>"
```

Run the check first: a `yes` cancels a promotion that is running, even when it
then refuses. One a bot started cancels nothing. If the run itself ends canceled, a newer one took its place in
the queue; run it again.

Both print the merged changes it undoes and the workflow files that change
back. The reason is printed in the run's log, which anybody can read. A run
already going when the tag moves may fail once, because its workflow file is
the newer one and its next job reads the older scripts; the run after it is
whole. Whether a change needs newer data than the older version can read is
recorded nowhere in this repository, and the run says so rather than guess.

A `yes` that is refused goes red. A `check` prints the same refusal and stays
green, because a no is its answer. The run refuses a bot login (a bot's re-run
of a person's run included), an empty reason, a commit not on `main`, the
commit `stable` is on, one ahead of it, and one the `pipeline-channel` release
records (the newest 500) do not show `stable` on. A record it cannot read is a refusal too.
`force` is not read on this route.

**Going back holds the channel.** Before it moves the tag, the run sets
`CHANNEL_HOLD` to who put it back and why, and reads it back. If the hold
cannot be set, nothing moves, and the run prints the command that sets it by
hand. The one exception is a hold a person has already set, when GitHub does
not let the run's token write the variable: the run goes on once it has read
that hold back live, and the hold keeps that person's words alone. A crash in between leaves the old version, held. A hold already there
keeps its words, in front of the new ones. Every promotion reads the variable
again before it decides, so one that was queued before the go-back is held
too. To let `stable` move again, **once the fix is on `main`**:

```bash
gh variable delete CHANNEL_HOLD --repo dreadnought-foundry/bureau-pipeline
```

The next proven commit then promotes itself. Clear it before the fix is on
`main` and the bad version comes back. The move uses the bot App token, so
`release-gate.yml` fires, and it is red only for a commit that reached `stable`
by force, without a green stamp. No Linear release is written for a go-back.

**Not closed by this**: making the harness resilient to the shared App bucket,
which is the root cause of that particular instance. The two are independent —
"the proof passed an hour ago and the channel is still behind" has other
causes. Re-pointing `vN` is untouched and stays operator-only.

Every skipped head leaves a `harness-cancelled-by-newer-push` receipt, so a
stalled channel can be read for a **merge train** — two or more `cancelled`
harness runs on `main` since the channel head — rather than reported with an
unknown cause. The console's channel-health monitor raises the stall alarm now
(DRE-6050); the daily job that counted those receipts was retired by DRE-6053.
One skipped head is the rule above working; two is merges arriving faster than
the harness can prove them. The lever is the harness's duration or the merge rate — never
cancelling the run in progress.

### agent-bureau's mirror tests are part of the proof (DRE-6496)

**2026-10-09, the incident this closes.** One change here, the `operator-step`
vocabulary (DRE-6227 and DRE-6228), merged and reached `stable` around 03:00
PT, and broke agent-bureau's CI three separate times that day: the read door's
e2e (found 10:25 PT), the relay's copy of the routing verdicts (about 13:50 PT,
and live behavior in the deployed relay too), and the hold-reason registry
(14:55 PT). Each break held every agent-bureau pull request until someone fixed
it by hand. agent-bureau mirrors several of this repo's vocabularies, and each
mirror's drift test reads bureau-pipeline at `stable` — so a change here was
found only after it was promoted, by every agent-bureau pull request at once.

**What runs now.** Where the decision would otherwise promote — a run on
`main`, a green harness, a green stamp, a candidate strictly ahead, or an
ordinary by-hand promote — `promote-channel.yml` runs agent-bureau's mirror
tests against the candidate before `stable` moves. Every cheaper refusal in the
table above still costs a checkout and one `python3`; a run that does not reach
promotion never clones agent-bureau. `scripts/mirror_check.py` does the work:

- **Which agent-bureau**: the head of its default branch at the moment of the
  run, cloned with the bureau App token scoped to `agent-bureau`. Its sha is in
  the receipt and on any card filed.
- **Which tests**: discovered, never typed — every `test_*.py` or `*_test.py`
  whose text names `BUREAU_PIPELINE_DIR` or `.bureau-pipeline`. The count is in
  the receipt; the gate keeps no list.
- **Which bureau-pipeline**: the candidate, checked out at
  `<agent-bureau>/.bureau-pipeline` and exported as `BUREAU_PIPELINE_DIR`, so
  both ways a test finds the pipeline read it. agent-bureau's own
  dependencies come in through `setup-python-cached`, from its root
  `requirements*.txt` and those in the directories that hold the tests.
- **Which Python**: the newest version a `.python-version` beside one of those
  requirement files names (`console/backend/.python-version` today), else the
  one at agent-bureau's root, else 3.12 (DRE-12703). The job's later steps run
  on it too.
- **agent-bureau's Keel packages** come from Keel's private registry, in a step
  of their own (DRE-12703). The mirror check signs in to Keel with the run's
  own GitHub identity, as the read-only role `keel-read-dreadnought-foundry-ci`,
  for 15 minutes. `setup-python-cached` saves its whole environment to a cache
  that a fork's pull request can restore, so it is handed a copy of the
  requirement file without its `keel-*` lines, and
  `scripts/mirror_keel_install.py` installs the exact pinned wheels afterwards.
  A `keel-*` package that a wheel needs and nobody pinned stops the step by
  name, so the public index is never asked for one. The registry's account and
  region come from agent-bureau's `scripts/keel_registry_settings.py`: this
  repository is public. The step's one line opens `mirror keel:`. `not
  installed — <cause>` blocks the check, naming `keel packages`. While no
  `keel-*` line exists the step only rehearses: it signs in, downloads
  `keel-connections`, installs nothing, and `rehearsal failed` holds nothing.
- **The check's test tools** come from this repository's own
  `requirements-dev.txt`, installed beside agent-bureau's requirements
  (DRE-6622). agent-bureau's requirements declare no pytest — its CI installs
  its test tools inline — and nothing is read out of agent-bureau's CI: a
  build run here cannot read that repository at all, and pytest is the tool
  this check invokes, so its pin is the check's own. Before any test runs the
  check proves `pytest --version` starts; when it does not, the check is
  blocked with a reason that opens `pytest does not start in the check's
  environment`. A pin here that conflicts with one of agent-bureau's fails the
  install, which blocks the check by name. The tools are pytest, pytest-cov
  and pytest-asyncio (DRE-6657): without the async plugin every agent-bureau
  async test fails with `async def functions are not natively supported`, on
  `stable` and the candidate alike, and pytest-asyncio is pinned at the
  version agent-bureau's own backend CI installs.
- **Every pytest run carries `--no-cov`** (DRE-6622). agent-bureau's pytest
  settings enforce a coverage floor that its mirror tests alone cannot meet,
  so pytest exited 1 with no failing test and the check could only say
  `blocked`. `--no-cov` is pytest-cov's switch, pinned beside pytest for that
  reason; agent-bureau's other pytest settings stay in force. A run in which
  every mirror test passes is a pass.
- **One suite at a time, one pytest process per suite** (DRE-6670). A test's
  suite is the first component of its path in agent-bureau — `cloud` for
  `cloud/relay/test_lambda_function.py`, `console` for
  `console/backend/tests/test_console_actor.py`, `.` for a test at the root —
  read off the discovered files and nothing else: a build run here cannot read
  agent-bureau's workflows, and a rule it cannot test is a guess. It is not
  agent-bureau's job layout and does not need to be. It keeps the relay out of
  the console's process, which is the one cross-talk seen: three relay test
  files run `sys.modules.setdefault("jwt", mock.MagicMock())` at import, and in
  one process with the console's tests that stub ended run 38072065598's
  candidate run with 1238 `'jwt' is not a package` setup errors. agent-bureau's
  own CI runs the two as separate jobs and never meets it. Each suite runs its
  files in sorted order, inside the check's one 25-minute budget
  (14 minutes until DRE-11042, which held `stable` when a slow runner ran out
  of it; `BUDGET_SECONDS` names the runs it was measured from).
- **A failure is judged against an identical run on `stable`** before it
  counts. Every suite with a red test on the candidate — a failure, or a setup,
  teardown or collection error — runs again, whole: the same files, in the same
  order, in the same process layout, with `stable` in the candidate's place. A
  test red on both is agent-bureau's own red, or the run's own doing: the
  receipt names it `already red on stable` and it refuses nothing. Only a test
  red on the candidate and not on `stable` refuses, as `mirror-tests-failed`.
  A suite with nothing red is not re-read, and its line says `stable not
  re-read: nothing failed on the candidate`. Until DRE-6657 the re-read ran
  only the files that held a failure, so the two runs differed in what they
  ran, and a console test that errored beside the relay's stub passed alone
  and was laid at a candidate that touched nothing of the kind.
- **Both runs' totals, side by side, per suite** (DRE-6670): passed, failed,
  errors (setup, teardown and collection errors, counted apart from failures)
  and skipped, as pytest counts them. They are in the result file's `suites`,
  and one line per suite — `suite console: candidate 1212 passed, 0 failed,
  1238 errors, 4 skipped · stable 1212 passed, 0 failed, 1238 errors, 4
  skipped` — under the `⏱ mirror check` line in the run summary, in the step's
  output and in a refusal's card. A failure red on both runs is how a reader
  sees an environment gap, such as a missing async plugin, rather than has it
  swallowed.
- **A suite that cannot run is `blocked`, never `failed`** (DRE-6670): pytest
  exiting other than 0 or 1 for it, writing no report, or running past the
  budget. Its mirrors are unproven and a promotion is all or nothing, so it
  blocks the check — `mirror-check-blocked`, and the run fails as DRE-6622
  made it. The other suites still run, and their results and totals are still
  written, the blocked suite first with its reason.
- **The card's title stays inside Linear's limit** (DRE-6657). It names the
  sorted mirrored files, and is the key the open card is found again by; when
  the list will not fit in `TITLE_MAX` (200 characters, under Linear's 255) it
  names the leading files that fit and ends `and N more`. The body still names
  every one. Run 38072065598's 23-file, 716-character title was refused, and
  its card was owed.
- **The receipt's mirror line is bounded** (DRE-6683). It states both counts
  exactly — failing on the candidate, already red on `stable` — names at most
  three tests of each, each clamped, says how many more, and stays under
  1,500 bytes whatever the result holds. The full lists are
  `mirror_result.json`, kept as the run's `mirror-result` artifact, and the
  receipt says so; the check step's log also prints every entry. Promote
  Channel run 38076381376 moved `stable` and went red anyway: its line named
  1,238 already-red tests in 207,749 bytes, Linux refuses an environment
  string over 131,072, and `Say what happened` could not start. No step
  takes a per-test list through `env:` or a step output
  (`tests/test_mirror_summary_bound.py` reads the workflow for it), and
  `Say what happened` is `continue-on-error` by decision: a report that
  cannot run warns, as `Run summary not written`, and does not turn a
  promotion red. The run's only owed failure is the blocked check's, below.
- **Which file it mirrors** is read off the test's own string literals — the
  ones naming a file in the candidate. A test naming none reads `mirrors: not
  read from the test`, never a guess.
- **A check that could not run** — a token that did not mint, a clone or an
  install that failed, a run past the step's 15 minutes — is
  `mirror-check-blocked`, never a failing candidate. The step writes `⏱ mirror
  check: Nm (N tests, agent-bureau <sha>)` to the run summary, so the real
  budget is measured on live runs.
- **A `mirror-check-blocked` decision on a `main` or by-hand run fails the
  run** (DRE-6622), in the job's last step, after the summary, the decision
  record and the release record are written. From 02:26 to 08:45 PT on
  2026-10-10 the check could not run at all, and every run held `stable`
  thirteen merges behind while finishing green, until a person forced it.
  Nothing in this repository alarms on a quiet channel, so the red run is the
  signal. One held run fails, with no count: nothing here reads a previous
  run's outcome. A forced promote ends `by-hand-forced-promoting` and is not
  failed; neither is a run refused before the check. The Pipeline Medic may
  re-run the red run once, which repeats the refusal and moves nothing.

**The card a refusal files.** One, in agent-bureau, through
`linear_ops.create_card`: titled `agent-bureau: mirrors of <files> must follow
bureau-pipeline` with the sorted mirrored files (no sha), labeled
`repo:agent-bureau`, `agent:engineer`, `initiative:bureau` and `Bug`, landing
in `Intake`, the groomer's lane, as every bug that waits for work does
(DRE-9970). There its confirmed bug level routes it: a P0, P1 or P2 takes the
sweep's fast path to Planning, and a P3, P4 or P5 waits for the groomer's
batch of its repo's bugs. A later refusal for the same files finds the open card by its exact
title and comments on it once per candidate, so a harness re-running on every
push to `main` appends to one card. A card that cannot be filed is one warning
and `card owed` in the receipt; the refusal stands either way.

**The order this buys** is the consumer-first one a breaking schema change
already follows: the change merges to `main` as today, agent-bureau's mirror
catches up, and only then does `stable` move onto it.

**The companion this does not build.** agent-bureau's drift tests compare each
mirror against bureau-pipeline at `stable`. Until they also accept a mirror
that matches the head of `main`, the fix pull request in agent-bureau fails its
own drift test and the two repositories deadlock; until then the operator's
`force` is the way past, with one loud step and an exact card.

### How long a run is allowed to take

The other half of a starved channel is a single run that will not end. Every
harness run now writes `⏱ harness scenarios: Nm (budget 40m)` to its summary
and raises a GitHub warning past the budget. Healthy runs measure 9–18 minutes;
the budget sits well above that and well below the job's 180-minute timeout,
which is a ceiling for a bad day rather than a budget — past it the run is
*cancelled*, and a cancelled run stamps nothing at all.

The number exists because on 2026-09-03 a main run sat on `Run harness
scenarios` for 54 minutes: the sandbox's Linear quota had been exhausted and
the scenario was waiting on a sweep that would never come. Nothing
distinguished that from a long queue until an operator read the logs and
cancelled it by hand. **The warning does not shorten the wait** — a scenario's
own wait still has no deadline shorter than the job timeout, and the harness
does not yet fail fast when the sandbox itself has died.

Mechanics of pinning, the canary channel, and the promotion/rollback moves
live in the README under "Release channel: pinning, canary, promotion".
