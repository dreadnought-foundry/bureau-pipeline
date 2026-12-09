# The triage pass's workflow — `bug-triage.yml`

Every open bug on the board gets a P0 to P5 level from one command,
`python3 scripts/bug_triage.py run` (DRE-9965), and one workflow,
`.github/workflows/bug-triage.yml`, runs it on its own clock (DRE-9967). That
workflow does nothing else. Bugs are filed by the repair and mirror runs, by
agents and by people, and none of those runs this workflow, so the run that
rates a bug is never the run that filed it. How a level is written, read and
re-rated is in [bug-levels.md](bug-levels.md).

## When

`schedule: - cron: "1,16,31,46 * * * *"` — every 15 minutes, at :01, :16,
:31 and :46 past every hour.

The minutes are chosen, not left to chance (`standards/engineering.md`, CI
rule 2): off the hour, and on minutes no other workflow in this repo fires on
at any hour. `tests/test_bug_triage_workflow.py` expands the minute field of
every other `cron:` line in `.github/workflows/` — lists, ranges, steps and
`*/n` — and fails, naming the file, if one lands on 1, 16, 31 or 46. A pass
four times an hour cannot also be an hour clear of the train stubs' 12:00 and
13:00 UTC crons; `self-reconcile.yml` and `triage-repair.yml` already run
through those hours too.

A hand dispatch (`workflow_dispatch`) from Actions runs one pass at once. Its
`dry_run` box adds `--dry-run`: the models are asked and nothing is written to
Linear. Left unchecked, a dispatch is a real pass, like the schedule.

Two passes never overlap. The workflow's `concurrency` group, `bug-triage`,
has `cancel-in-progress: false`: a pass waits for the one in flight and is
never canceled by the next.

## Which lanes one pass reads

One pass reads every card labeled `Bug` in the eight lanes
`bug_triage.LANES` names — the lanes `config/lane-contract.json` declares
live, less Done, Canceled and Duplicate:

`Intake`, `Planning`, `Green Light`, `Queued`, `Hand-work`, `In Progress`,
`In Review` and `Triage`.

It reads them at fleet scope, through the read door with each read's Linear
copy behind it, so one runner in this repo covers the whole board. Like the
groomer's and the Sunday groom job's workflows, it runs here alone, and no
product repo carries a stub.

## What one pass does

For each open bug, in this order (the detail is in
[bug-levels.md](bug-levels.md#the-triage-pass-dre-9965)):

1. **The CEO's re-rating**, when it is newer than the card's newest receipt,
   is set. No model is called.
2. **No pipeline receipt:** an unconfirmed `bug-level:` label is taken off,
   the triage model rates the card, and a P0, P1 or P2 goes to the critic,
   which confirms it or lowers it. A refusal sets nothing, and the card is
   tried again on the next pass.
3. **A receipt exists:** a label that differs from the newest receipt is put
   back, and a receipt that has fallen out of the comment window is posted
   again. No model is called.

Every line the pass prints opens `bug-triage:`. It writes to Linear as the
fleet user, `secrets.LINEAR_API_KEY`, because the sweep and the groomer count a
receipt only in the pipeline's own voice (DRE-9962). The model credential is
the one `CLAUDE_AUTH_MODE` selects, and the step holds the model-home read
token because the pass picks its model from the model home. The job writes a
death-cause receipt whether the pass lived or died, and the medic
(`self-medic.yml`) watches the workflow, so a red run is diagnosed.

The pass exits non-zero only when it could not read the board, or who the
pipeline is; then it wrote nothing.

## How to stop it

Disable the workflow: Actions → **Bug Triage** → **Disable workflow**, or

```
gh workflow disable bug-triage.yml --repo dreadnought-foundry/bureau-pipeline
```

Nothing else runs the pass, so no bug is rated until it is enabled again
(`gh workflow enable bug-triage.yml`). Levels already set stay on their
cards. To see what a pass would do without writing anything, dispatch it with
`dry_run` checked.
