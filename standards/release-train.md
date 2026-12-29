# Release-train standard — what a surface owes

One reusable workflow releases every repo in the fleet
(`.github/workflows/release-train.yml`, DRE-3167). It contains no product's
deploy steps and never will: what a surface actually does is the surface's own
script, in the surface's own repo. This is the contract between the two.

The rules the train applies — spacing, window, current, green-at-SHA, the
brake — are `scripts/release_train.py`, unit-tested without GitHub, and the
data every caller declares is `docs/release-train.md`, rendered from the same
schema the check reads. This page is the half a human writes: the script.

## The shape of it

    the stub (data + one `uses:` line)  →  the train  →  your surface script

The stub decides nothing. The train decides everything except what a release
IS. The script does that, and owes the six things below.

## What a surface script owes

The train calls it as `bash <script> --surface <name>`, with `RELEASE_SHA` in
the environment — the commit the plan chose, which is the newest green one
and not always the head — the caller's own identity already assumed, and the
repository checked out at `RELEASE_SHA`. In return:

1. **Migrations first.** Run them on the byte-identical just-built image,
   before any new code serves traffic, idempotently, and abort on failure. A
   surface that rolls out ahead of its schema is the one failure this ordering
   exists to prevent.
2. **Rollout only where changed.** Compute the change from the repository
   root, and ship nothing you did not build. A cwd-relative pathspec that
   matched nothing once shipped an empty deploy that reported success.
3. **Verify before you tag.** Health-check what you just rolled out and fail
   if it is not serving. The tag means "this commit is live", so cutting it
   before that is true makes every downstream reader wrong at once.
4. **Tag with the standard annotation.** An **annotated** tag in the surface's
   declared `tag_series`, at `RELEASE_SHA`. The train verifies exactly that
   and refuses the release if the tag is lightweight, absent, or points
   somewhere else. **The tag IS the receipt** — deploy-lag reads the newest tag
   in the series and the console's Shipped-today panel measures commit
   ancestry against it, so the script writes no second record.
5. **Non-zero on any failure.** Every failure, including a partial one. The
   train reads the exit code and nothing else; a script that swallows an error
   and exits 0 without a tag is refused anyway, but it is refused a step later
   than it should have been.
6. **`deferred: <reason>` when a person is owed the deployment.** Exit 0,
   print one line beginning `deferred:`, and cut no tag. The train reports the
   line verbatim as a no-op, the job concludes success, and deploy-lag goes on
   reading BEHIND until whoever the reason names has acted. A deferral is not
   a failure and must never be dressed as one. A deferral that is transient —
   another writer is mid-release, and the surface is free in minutes — may end
   its line with `— re-arm in <N> minutes`, exactly
   `deferred: <reason> — re-arm in <N> minutes`, and the train re-arms itself
   for that minute (DRE-6005). Without the clause the line behaves as above.

   A deferral is loud all the same (DRE-5235). For a line with no re-arm
   clause the train prints a `Release deferred` warning on the run, writes a
   `## Deferred` block on its summary page, prints one `release-deferred:`
   line in its log, and files one card per repo and surface in Green Light —
   `<repo>: <surface> release deferred — <first 80 characters of the reason>`,
   labeled `repo:<repo>`, `no-code`, `needs-human` and `agent:ops`. A later
   lap comments on it only when the reason changed, numbers, times and commit
   ids aside, and the surface's next verified tag closes it Done under a
   `Released as <tag>` comment. A tag cut by hand closes it too (DRE-7900):
   the next lap reads the surface `current`, and the plan closes the card
   under the same comment when that tag contains the commit the card records. A re-arming deferral does none of that. A
   deferral an open `RELEASE ROLLED BACK:` or `RELEASE BROKEN:` card on the
   same repo speaks for is warned of and files no card. None of it changes the
   decision, its receipt or the job's conclusion, and a card that cannot be
   filed is one more warning, never a red run.

   **A surface that declares `infra` deploys an infrastructure change by
   itself** (DRE-10151). When its script defers with a line opening
   `deferred: infrastructure-changed:`, the train starts the caller's
   `infra-deploy.yml` stub itself, at the same commit, under its own
   `github.token` — the stub's `actions: write`, the grant the re-arm uses.
   The deferral card it files then carries `repo:<repo>`, `no-code` and
   `agent:ops`, without `needs-human`, and tells no one to deploy by hand: a
   hand deploy would change the same stacks the automatic deploy is
   changing. An open card follows its newest line (DRE-11538): when its
   reason changes, a routed line makes it an automatic card and a hand line
   makes it a hand card, with its label, its description and a comment
   saying which, and the train's one `🚀 infra-deploy-started:` comment on a
   card filed with the old instruction says that it no longer applies. An
   open `RELEASE ROLLED BACK:` or `RELEASE
   BROKEN:` card on the repo, or a Linear read that fails, starts nothing,
   and the next lap tries again. The train is the one owner of every retry
   at a commit, and it decides through `infra_deploy.run_state`: a run that
   is live, or a newest run that concluded `success`, counts as started; a
   cancelled deploy is started again, because GitHub cancels a pending
   deploy when a newer train lap queues behind it; and a commit is tried at
   most twice, a deploy the CEO's yes started included, after which the next
   merge is tried by itself. Of everything a deploy can meet, a delete or a
   replacement that is not routine waits for the CEO. Every outcome is one `release-train: [<surface>] infra
   deploy …` line in the surface job's `Run the surface` step, and a
   dispatch that fails is one more warning, never a red run. A surface that
   declares no `infra` is unchanged.

Anything else the surface needs — a smoke test, a cache invalidation — stays
inside the script, where it already is.

**There are two exceptions, and both are the train's.** The script owes
nothing for either, and neither ever fails a release.

**The first is `whats-new.json`, published for every surface** (DRE-5516).
Once the script's tag is verified, the train collects the `What's new:` lines
of the pull requests the release carries (`standards/whats-new.md`) and
publishes them as the `whats-new.json` asset of the tag's GitHub Release
(`scripts/whats_new_release.py`). It does this for every surface, pipeline or
not. The lines are counted from the newest earlier tag whose Release already
carries the file, not blindly from the previous tag, so a tag cut by hand or a
publish that failed leaves its entries to the next train release rather than
dropping them (DRE-6010). Reading a private repository's pull requests needs `pull-requests: read`
in the stub below. A stub without it publishes nothing, and the run says so in
one `What's new not published` annotation and a block on its summary page.

**The second is the Linear release, for a surface that declares a pipeline.**
A surface that names its Linear release pipeline in `release.json`'s top-level
`linear_pipelines` key gets its release written by the train
(`scripts/release_linear.py`): after the file above, the release is synced with
the tag as its version and the cards its changes named since the previous tag,
completed, and given one note. The note opens with a `## What's new` section
rendered from the same items as the file, so the two never disagree. The
script should not write a release of its own, or the surface gets two. A script
that already writes its own Linear release (agent-bureau's three, from before
this seam) declares no pipeline here and is untouched: it gets the file and no
`## What's new` section in its note. A `channel` surface may declare one too
(DRE-4872): the train still never runs it, and `promote-channel.yml` writes
`stable-<short sha>` each time the channel moves.

## The rollback

Every surface declares a `rollback` command that puts it back, in the data,
written out. It is not run by anything: it is there so that the person reading
a red run at 2am does not have to derive it. A surface whose `auto` is true
declares one; only an `auto: false` surface may leave it null. What the train
itself runs to roll a surface back is a different field, `rollback_script`,
and only on a hand dispatch — the next section.

## Rolling one surface back, by hand (DRE-10627)

The CEO's decision on epic DRE-10224: he ships OR rolls back one surface by
starting the release train for that surface, and the train never ignores the
release brake. The train still never rolls back on its own — only a hand
dispatch naming `rollback_to` does.

**The input.** `rollback_to` is a dispatch input of the stub above, passed
through to the reusable workflow, and read only beside a non-empty `surface`.
It names the tag to go back to. `rollback_to` with no `surface` is refused in
the plan job, naming both inputs, and nothing runs or is recorded. Empty is
today's hand dispatch, unchanged. A stub that does not declare it makes GitHub
reject a dispatch that passes it with a 422 before any run.

**The field.** A surface the train may roll back declares `rollback_script` in
`.github/bureau/release.json` — a path in the caller, or null, checked exactly
as `script` is: a file the repository does not carry is refused by the schema
check. A surface without it cannot be rolled back by the train, and a rollback
asked of it is refused as `no-rollback-script`, naming the field. The
`rollback` command above is unchanged.

**The brake rule.** Either brake — the repository's `RELEASE_HOLD` or the
organization's — holds a rollback in the plan job exactly as it holds a
release: the existing `held` decision, and the script never runs. The surface
job asks again before it runs anything.

**What else is asked, and what is not.** `rollback_to` must be a tag in one of
the surface's `tag_series` globs that is OLDER than its newest tag; anything
else is refused as `rollback-target`, quoting the tag and the newest. The
train cannot tell which tag is running, so the newest tag is never a target. A
rollback is NOT held by the surface's spacing, window or `auto` — it cuts no
tag, and the spacing is the gap between releases — and NOT by green-at-SHA,
because it releases nothing new.

**What runs.** The `Release <surface>` job checks out the default branch's
head, assumes the caller's release role exactly as a release does, and runs
`bash <rollback_script>` in the `Run the surface` step with `VERSION` set to
`rollback_to`. It cuts no tag and advances nothing. That step holds the job's
`GH_TOKEN` — `github.token`, carrying the stub's `deployments: write` — which a
rollback script needs to record its own rollback deployment; agent-bureau's
console reads that record to mark the rolled-off release rolled back. The
script's output, both streams in the order written, is the job's log. Exit 0
records `rolled-back` (a `no-op`: nothing new is live), and the receipt reads
`release-train: no-op <repo> <surface> — rolled back to <tag>: …`.

**A rollback script may refuse, and the train never overrides that refusal.**
The console's refuses when a database migration shipped in the versions being
rolled off. The train hands the script no `ALLOW_SCHEMA_DRIFT` or any other
override — it removes `ALLOW_SCHEMA_DRIFT` from the script's environment, and
nothing in the reusable workflow sets one — so a script that exits non-zero
fails the surface job with its own words, and nothing changes. Which override
a script honors, and when it is safe, is that script's to say; crossing a
migration is a person's decision.

**What a `rollback-failed` record offers a person.** Its reason quotes the
script's `STOP:` line — the first line it printed that opens `STOP:`, verbatim
— or says its own words are in the run's log. Its hand act says to settle what
that line names first (an override it names is a person's decision, which the
train never makes), then run the surface's declared `rollback` from a terminal
with it. Never the bare `rollback` alone: for the console that is the same
script, and it stops the same way.

**What a rollback does not undo.** A rollback runs only the surface's
`rollback_script`: it undoes neither database changes nor infrastructure
changes the rolled-off releases made. A surface's `infra` path, where it
declares one, has its own rollback outside this mode.

**What keeps a rollback rolled back: nothing in the train.** A rollback cuts
no tag and records no hold, so the train's next run that finds a green commit
newer than the surface's newest tag ships the default branch forward again —
on an `auto` surface whose train runs on every CI completion, such as
agent-bureau's `console`, within minutes of the next merge touching its paths.
Until such a merge, the surface reads `current` and a hand dispatch ships
nothing, and `rollback_to` cannot name the newest tag, so undoing a rollback
takes a new merge touching the surface's paths or a person at a terminal. The
only hold is the release brake (`RELEASE_HOLD`, repository or organization),
put on AFTER the rollback has landed — never before, because the brake refuses
the rollback itself — and taken off when the surface should ship forward
again.

## The stub, in every repo

`.github/workflows/release-train.yml` in the caller. Data plus one `uses:`
line — copy it as it stands:

```yaml
name: Release Train

on:
  workflow_run:
    workflows: ["CI"]
    types: [completed]
    branches: [main]
  schedule:
    - cron: "0 13 * * *"
    - cron: "0 12 * * *"
  workflow_dispatch:
    inputs:
      surface:
        description: One surface, run even when its auto is false and outside its window.
        type: string
        required: false
        default: ""
      not_before:
        description: Set by the train itself when it re-arms (DRE-3559). Leave empty.
        type: string
        required: false
        default: ""
      rollback_to:
        description: With surface, roll that surface back to this older tag of its series (DRE-10627).
        type: string
        required: false
        default: ""

permissions:
  id-token: write
  contents: write
  checks: read
  actions: write
  deployments: write
  pull-requests: read

jobs:
  call:
    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/release-train.yml@stable
    secrets:
      RELEASE_ROLE_ARN: ${{ secrets.BUREAU_RELEASE_ROLE_ARN }}
      LINEAR_RELEASE_KEY: ${{ secrets.LINEAR_RELEASE_KEY }}
      LINEAR_API_KEY: ${{ secrets.LINEAR_API_KEY }}
      BUREAU_APP_ID: ${{ secrets.BUREAU_APP_ID }}
      BUREAU_APP_PRIVATE_KEY: ${{ secrets.BUREAU_APP_PRIVATE_KEY }}
    with:
      pipeline_ref: stable
      surface: ${{ inputs.surface }}
      rollback_to: ${{ inputs.rollback_to }}
```

**The train is never stopped, and that is why the trigger is CI completing —
not the push (DRE-3263, the CEO's rule of 2026-09-06).** If the commit is
ready it goes; if it is not, the train leaves without it and the next train
picks it up. A gating check still running is a no-op that names it — never a
wait, never a refusal. A `push` fires BEFORE that commit's CI has started, so
a push-triggered stub would find CI pending on every run and release only from
the schedule; `workflow_run` on the caller's CI workflow (`workflows: ["CI"]`
is its `name:`), `types: [completed]`, `branches: [main]` fires the moment the
commit's checks have answered. On that event the train proceeds only when the
CI run concluded `success`, and the commit CI ran on
(`github.event.workflow_run.head_sha`) is one candidate. Only the checks that
GATE A MERGE count — the merge gate's own set, read from one place; a fix
agent, the medic, the sweep and the train's own run on the same SHA are
ignored by verified origin, and every no-op and refusal names what was read
and what was ignored. `checks: read` is the permission green-at-SHA reads
`commits/{sha}/check-runs` with; `actions: write` covers the workflow-runs
record that says which of those runs gate, and the re-arm below dispatches
the stub with it.

**A CI run GitHub never gave a machine is re-run once (DRE-5901).** A run
whose jobs were cancelled "not acquired by Runner" concluded `cancelled`, so
the train reads it as red and leaves without the commit, and the medic, which
wakes on `failure` and `timed_out` only, never sees it. The reconcile sweep
does: in every repo, every pass, the newest CI run of each workflow on the
default branch that concluded `cancelled` with every non-green job carrying
that annotation has its failed and cancelled jobs re-run (`gh run rerun <id>
--failed`), once — its first attempt only — with one `runner-lost:` line in
the sweep's log and step summary naming the repo, the run, the jobs and the
reason. The train reads the re-run's result on its next run, as it reads any
CI result. A run cancelled by a newer push, by a person or by a timeout is
left alone, and a re-run attempt lost the same way is reported once and never
re-run again (`scripts/runner_lost.py`).

**`deployments: write` is what the train records its decision with**
(DRE-4771): every run writes one deployment plus one status per surface it
decides about — the decision as the payload,
`docs/release-decision.md`. The grant has to be the CALLER's: a called job
asking for more than its caller granted fails the whole run at startup. The
waiting and planning jobs ask only for the rights they use, and planning uses
`contents: read`, `checks: read`, `actions: write` and `deployments: write`, so
**a stub that grants less than that has no train at all** until it grants them.
The `release` job declares no `permissions:` of its own and holds what the stub
grants. If GitHub still refuses the message, the line says
`decision not recorded: caller stub lacks deployments: write`, never a failure.

**A no-op that names a minute re-arms itself (DRE-3559).** A run that no-ops
on the spacing names the minute the next release may be cut — the first whole
minute at which the spacing has elapsed — and one that no-ops on the window
names the window's next open. Neither minute is a trigger: on 2026-09-12 four
runs between 15:23 and 15:35:52 PT each said "may be cut at 15:36 PT" and the
release waited for a hand dispatch at 15:38:58 PT. So the run dispatches this
stub once, `gh workflow run release-train.yml -f not_before=<UTC minute>`,
under its own `github.token` — hence `actions: write`, and the `not_before`
input, which the train reads straight from the dispatch event, so the `with:`
block does not pass it. The re-armed run waits until that minute (never longer
than the largest `spacing_minutes` plus two minutes) and then decides exactly
as any other run: green-at-SHA, the spacing, the window and the brake, nothing
bypassed. The no-op's line says `— re-armed for HH:MM PT`; two no-ops inside
one spacing window produce one re-arm, and the second line names the run
already waiting. A hold, the brake, `auto: false`, a surface that reads
current and a commit still checking re-arm nothing — a person, or the next CI
completion, owns those. A stub without `not_before` still works: its line says
`re-arm skipped: caller stub lacks not_before`, and the run is as green as it
was. A stub with `actions: read` doesn't start (above). A `deferred:` line
that ends `— re-arm in <N> minutes` names a minute too, and the surface job
re-arms for it the same way (DRE-6005): the same bound, the same collapse onto
a run already waiting, the same clauses after the `deferred:` sentence.

**A re-armed run releases what is green when it wakes (DRE-3791).** A
dispatched run's commit is fixed when it is dispatched, so a run that slept
would otherwise walk from a head half an hour old. On 2026-09-13 the waiter
dispatched at 09:34 PT released `v1.6.61` at 10:00 PT from that commit, and
two merges that had gone green while it waited were left out. So a run that
carries `not_before` re-reads the default branch's tip when it wakes and walks
from there, and its line says which head it walked from and which it was
dispatched at. A merge that is green when the train fires is in the release;
one still checking is stepped past, as always. Nothing in the stub changes.

**Ready is a commit, not the head (DRE-3266, the CEO's amendment of the same
day).** The train releases the newest commit on the default branch whose
gating checks are all green and which is newer than the surface's deployed
tag. It walks the first-parent line from the head back to the commit the
newest tag points at, newest first: a green commit is released — that one,
not the head; a still-checking commit is stepped past and rides the train its
own CI completion fires; a red commit is stepped past and named, because a
red commit is never released. The run's log names the chosen commit and every
commit stepped past with its reason. A busy main means each train leaves with
a slightly older, proven commit, and the next one carries the rest — nobody
waits, nobody stops, no collision matters. The walk reads at most thirty
commits; a surface whose newest thirty hold no green commit is refused as too
far behind to walk, and a person releases it by hand once. The surface job
checks out the chosen commit, and that is the `RELEASE_SHA` the script
receives and the commit the tag lands on.

**No `paths:` filter, deliberately.** YAML cannot read the data, so the stub
fires on every CI completion on the default branch and the TRAIN does the path
filtering: a surface whose declared `paths` are untouched since its newest tag
reads current and is a no-op that says so.

**Documentation never owes a release (DRE-5375).** A change to documentation
alone — `*.md` anywhere, or anything under a `docs/` directory — never makes a
surface owe a release, so a note can neither start a production rollout nor
hold one up. The train excludes those files when it reads what changed under
`paths`, and a surface whose only changes since its newest tag are
documentation reads current, with a line that names the files. A commit that
carries owed code is still released, whatever documentation rides with it. A
surface that needs a different set declares the optional `ignore` list, which
replaces the default; `"ignore": []` counts every file again. Your script's own
change check (rule 2 above) is yours to keep in step: the train's exclusion
decides whether a lap runs, never what the script ships.

**The stub's own cron lines are its morning wake-up (DRE-6052).** GitHub
runs a `schedule:` only from a workflow file on the default branch of the repo
that holds it, and this train is `workflow_call`, so a cron inside the train
never fires for a caller — the stub is where it lives. The block above
carries `0 13 * * *` and `0 12 * * *`, 05:00 PT in standard and daylight
time, and a repo onboarded from today copies those two lines as they stand.
They are the lines agent-bureau's own stub and its
`scaffold/customer-repo/.github/workflows/release-train.yml` carried when
DRE-6052 read them on 2026-10-06; Portico's stub is the only other one on the
roster. The rest of the day a train is woken by every CI completion on
the default branch and by its own re-arm. DRE-4450 also built a fleet wake-up
in bureau-pipeline that dispatched every roster repo's stub at 05:00 PT; it
only ever duplicated these crons, and the CEO retired it on 2026-10-06 because
the fleet runs round the clock.

`RELEASE_ROLE_ARN` is the one required secret — the caller's own OIDC role, so
a repo can only ever deploy itself. The two Linear keys are optional and pass
through to the script's environment; `LINEAR_API_KEY` is also what the train
writes a declared surface's Linear release with.

**Releases install their packages fresh (DRE-13610).** The train's
`Run the surface` step and the infrastructure deploy's `Deploy the surface`
step (`infra-deploy.yml`) each set `PIP_CACHE_DIR` and `npm_config_cache`, each to a
folder of its own under the runner's temporary folder. A release script, a
rollback script and an infra script all get both, so none of them sets either
itself.

**The two Expo secrets are optional too, and the train never reads them
(DRE-10342).** `EXPO_TOKEN` and `EAS_PROJECT_ID` are Expo's access token and
the EAS project ID, for a surface that publishes a phone app's over-the-air
update; DeltaSolv's `mobile` surface is the first caller. They pass through to
the surface script's environment only — the `Run the surface` step's `env:`,
and no other step, job or `with:` — and the script owns every Expo call and
never prints either value. A stub maps them, one per line from its own
repository secrets and never with `inherit`, only when its surface publishes a
phone app. A stub that passes neither hands the train empty strings and runs
exactly as before, which is why the stub above carries neither.

**The four Slack webhook secrets are optional too, and only the Slack step
reads them (DRE-11823, DRE-12618).** `SLACK_RELEASES_MOBILE_WEBHOOK`,
`SLACK_RELEASES_WEB_WEBHOOK`, `SLACK_RELEASES_PACKAGE_WEBHOOK` and
`SLACK_RELEASES_TEMPLATE_WEBHOOK` are the Slack incoming webhooks of the
product's release channels: its phone app, the web, a library other products
install and a template they start from. They reach the `Post the release to
Slack` step's `env:` only — not `Run the surface`, and no other step, job or
`with:` — and nothing prints any address. A stub maps them, one per line from
its own repository secrets and never with `inherit`, only for a product that
wants release posts. A surface opts in by declaring `kind` in `release.json`:
`mobile`, `web`, `package` and `template` post with those four secrets in that
order, and a surface that declares no `kind` is never posted. Once its tag is
cut and verified, the post names the product, the surface, what it was, the
tag, the publish time in PT and the release's What's-new titles, under one
plain `Summary:` line that never says nothing changed (DRE-12132). A `mobile`
surface's script may leave a `published.json` report beside its run log, in
`<runner temp>/release-artifacts/<surface>/`, holding `{"publish": "update" |
"build", "runtime_version": "<text>"}`: `update` is posted as a phone update
with the runtime it reaches, `build` as a phone build, and with no readable
report it is a phone release. A post that is refused, fails or times out never
fails the release: the log quotes Slack's own refusal without the address, and
prints only the error's type for anything else. A title longer than 600
characters is cut there, so no post outgrows Slack's own limit. A stub that passes none gets no post, which is why the stub
above carries none. A phone build with one What's-new item is posted as:

```
deltasolv mobile — phone build
Summary: 1 change people will see, starting with: Pause your day from Home.
On its way to TestFlight
Tag: deltasolv-mobile-v1.4.0
Published: Dec 22, 2026, 4:38 PM PT
What changed:
• Pause your day from Home.
```

**A surface's script may write the summary itself (DRE-12618).** It leaves
`<runner temp>/release-artifacts/<surface>/summary.md`: plain text, a few
lines, whatever the surface's `kind`. The train reads it once, after the tag is
verified, and shows the same text in two places: the Slack post, in place of
the built `Summary:` line and the `What changed:` list, and the tag's GitHub release page, which it creates
when the tag has none. Notes already on that page are kept below it. In the
post Slack's control characters are escaped, and a summary longer than
1,500 characters is cut there with a link to the page. The page is public to
everyone who can read the repository, so the file never holds a secret. With
no file, both are as before. An unreadable or empty file, or a page GitHub
refuses, is one log line and never fails the release.

**A release that fails is one plain line in the same channel (DRE-14455).** It
names the commit that was tried, the cause, the last finished release and the
run's link. The train never guesses the cause, or what state the surface is
in: only the surface's script can say either. Just before it ends with an
error, the script may leave
`<runner temp>/release-artifacts/<surface>/failure.json`:

```json
{"cause": "The database step did not finish; the version before is running", "version": "1.5.12"}
```

`cause` is one line of plain words, cut at 200 characters. `version`, the
version that was tried, is optional. Write each cause as a fixed sentence in
the script, never as a command's output. The file never holds log text, a key
or a password, an account number, an email address, or a person's or
customer's name, because its line is shown in Slack. The post checks for all
of these but the names, which have no shape to look for (DRE-14581): a cause
that looks like it holds one is held back, and so is one with nine digits or
more in a row, a full commit or a run's number included. With no file, a cause
that was held back, or a `cause` that is not one plain line, the post says "The cause isn't known yet."
and shows nothing of the file. A script that ended well without a good version
tag gets a line saying that the release ran and may be live. The second
failure in a row also says that automatic releases of that part have stopped
until someone starts one by hand. A release that never started, the refusals
after that stop, and a rollback by hand post nothing. A surface that declares
no `kind`, or whose webhook the stub does not pass, gets no post, and no post
changes what the release itself answered.

**A release that is cut off says so too (DRE-14581).** When the release job
runs out of its time, is canceled, or is killed while the surface's script is
running, the line says that the release was cut off and that it isn't known
how far it got, and shows no cause. A job stopped before its script started
posts nothing, and neither does a machine that disappears with the job.

**The worker App pair is optional too, and it is what lets a tag cover a
workflow change (DRE-5949).** `BUREAU_APP_ID` and `BUREAU_APP_PRIVATE_KEY` are
the worker App's (agent-bureau-bot) — every onboarded repo already holds them,
because the build and verify workflows require them. Passed, the release job
mints the App's installation token and stores it as the git credential of its
checkout of the caller, so the surface script's `git push` of the tag is made
by the App, whose installation grants `workflows: write`. That buys a tag over
a range that changes a `.github/workflows/` file: on 2026-10-05 portico's
release went live and then `portico-portals-v1.0.112` was refused, because
GitHub never grants `github.token` that scope. A stub that passes nothing gets
today's push with `github.token`, which works for every other range. A pair
that is passed but does not mint is one warning on the run and the same
`github.token` push — never a stopped train. Nothing else changes identity:
the decision record and What's new are still written with `github.token`, so
the train still cannot wake itself. One thing does change, and it is GitHub's
rule rather than ours: a tag pushed by the App fires real `push` and `create`
events in the caller, where `github.token`'s pushes start no workflow runs.
The stub above triggers on no tag ref, so the train does not wake itself; a
caller workflow declared `on: push: tags:` now runs on the release tag, which
is what such a workflow asks for. The App pair now also lets the train read
the sandbox, read-only, for a project that declares one (DRE-9832, under
"The sandbox beside production" below).

## The fleet's hours

**The opening time is written once, in the train (DRE-4450).** The CEO, on
2026-09-21: *"The schedule should be integrated into the train so it's in one
place."* Before that it was written twice in every repo with a train — the
`window` in `.github/bureau/release.json` and two `schedule:` crons in the stub
— and on 2026-09-21 Portico's train slept until 07:03 PT because DRE-4357 had
moved one copy and not the other.

The one declaration is `FLEET_WINDOW` in `scripts/release_train.py`, and it is
`always` — round the clock (DRE-5266). The CEO, on 2026-09-29: *"They should
all default to the round-the-clock. … They can change it if they want but they
should default to round the clock."*

* **A surface that omits `window` inherits it.** The schema check accepts the
  omission, and the train's lines name it as the fleet default. Omitting it is
  what a surface on the fleet's hours should do.
* **A surface that declares a different window keeps it**, and every line the
  train prints about that window says it overrides the fleet default — so a
  surface that is deliberately different reads as deliberate, and one that is
  accidentally stale is visible on its own run.
* **A surface that declares `always` anyway is on the fleet default**, and its
  lines say so. Declaring the default overrides nothing.

The train decides when a surface MAY release; it never decides when a train
wakes. That is the stub's — its CI trigger, its own crons and the re-arm
above.

## The supervised first release

Run the stub by hand with `surface: <name>` on a surface whose `auto` is
false. That runs the one surface, outside its window, with a person watching.
It bypasses nothing else: not green-at-SHA, not the spacing, and not the brake.
If a gating check on the head is still running, the dispatch releases the
newest green commit behind it and names the head as stepped past; only when
no commit newer than the tag is green yet is the dispatch a no-op that names
the newest still-checking one.

## The fleet-wide brake

`RELEASE_HOLD` is a repository variable, read the way `INTAKE_HOLD` is read.
Set it — ideally to the date you set it — and every surface of every train
exits `held`, saying so once each, before any surface job is created. Clear it
and the fleet resumes. Nothing expires it and nothing auto-clears it.

**Where to set it, and this is the part to get right.** A called workflow's
`vars` context resolves against the CALLING repository and the organization,
never against bureau-pipeline's own variables. So:

* the **organization** variable `RELEASE_HOLD` is the FLEET-WIDE brake — it is
  the one to set when something is wrong everywhere;
* a **repository** variable of the same name brakes that one repo's train,
  including this repo's own.

Setting it only on bureau-pipeline brakes bureau-pipeline. That is the whole
caveat, and it is written here rather than assumed because the difference is
invisible until the day it matters.

## The sandbox beside production

A project with a sandbox names it in its `release.json` in one optional
top-level key, `sandbox`, beside `surfaces`: the sandbox's roster slug, a key
of bureau-pipeline's fleet roster in the project's own organization, never
the project itself (DRE-9831). agent-bureau's is
`"sandbox": "agent-bureau-demo"`. The schema check refuses any other value,
naming `sandbox`.

A train of such a project prints one `release-train: sandbox` line on every
plan run, after every surface line — under the brake and on a dispatch
naming one surface too. It reads the sandbox's default-branch head and the
`push` runs GitHub records on it, and says one of five states:

| State | What it reads |
| --- | --- |
| `green` | every counted run on the sandbox's head completed green |
| `red` | a counted run completed with a conclusion that is not green, named |
| `pending` | none red, and a counted run has not completed yet |
| `absent` | no counted run has reported on the head |
| `unknown` | there was no read token, or a read failed — one `Sandbox not read` warning, never printed as green |

The line closes `beside production, never a hold`, and it means it: the line
changes no release, no exit code and no deployment record. No surface waits
for the sandbox to read green. The CEO's approval of DRE-9793's plan chose a
check beside production over a required stage before it, because a required
stage is a wait and the train is never stopped (DRE-3263, the CEO's rule of
2026-09-06). There is no switch that turns it into a stage.

The reads run under `SANDBOX_GH_TOKEN`, never the caller's own token. The
plan job mints it from the worker App pair the stub already passes
(`BUREAU_APP_ID`, `BUREAU_APP_PRIVATE_KEY`) for the one sandbox repository,
read-only — `actions: read` and `contents: read`, nothing else — and hands it
only to the step that decides (DRE-9832). A stub that passes no pair, or a
pair whose installation does not cover the sandbox, mints nothing, and the
line reads `unknown`; the train runs exactly as it would have. The release
job never holds the token.

A project with no sandbox sees no change: no `sandbox` key, no mint, no line.

## What the train never runs

A surface declaring `"record": "channel"` is a moving tag some other train
advances — this repo's own `pipeline-channel` (the `stable` channel,
advanced by `promote-channel.yml`) is the first. It is declared so deploy-lag
and the receipts read it like every other surface, and the release train exits
a no-op saying so. A `channel` surface names no script; the schema check
refuses one that does. The train that does advance it writes the surface's
decisions and `release` deployments itself — for `pipeline-channel` that is
`promote-channel.yml`, through `scripts/channel_record.py` (DRE-5214).
