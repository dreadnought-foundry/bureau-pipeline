# The triage pass's workflow — `bug-triage.yml`

Every open bug on the board gets a P0 to P5 level and a type from one
command, `python3 scripts/bug_triage.py run` (DRE-9965, DRE-10071), and one
workflow, `.github/workflows/bug-triage.yml`, runs it on its own clock
(DRE-9967). That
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

Then, for the same card and whatever its level step did, **the type step**
(DRE-10071). A card carrying exactly one `bug-type:` label from the CEO's
list (`config/bug-types.json`) is not asked, so a type a person set or
corrected by hand stands. Any other card — no type label, two, or one outside
the list — is asked one call by the type reader, under `## Type` in
`briefs/bug-triage.md`, with the list appended. A slug in the list is written
as `bug-type:<slug>`, every other `bug-type:` label taken off, and no comment
is posted. An unreadable answer, a slug outside the list or a model that
cannot be reached writes nothing, and the card is asked again on the next
pass. A type routes nothing; only the level does. So a new bug with no type
costs at most three model calls — the triage reader, the critic, the type
reader — and a steady board costs none.

Every line the pass prints opens `bug-triage:`, but for the count that
closes it. Per card: `bug-triage: <card> · <outcome> · <level>` for the level,
`bug-triage: <card> · type <slug>` for a type written and
`bug-triage: <card> · type refused <why>` for one refused.

**The count.** At the end of every pass that read the board, the pass prints
the open bugs it read per project by type, from the labels it ends with — no
second read, and a type written this pass counts as that type:

```
bug-count: atlas · Bugs and defects — broken-build 2 · copy-drift 1 · untyped 2
bug-count: unrouted — wrong-on-screen 1 · untyped 1
bug-count: 7 open bug(s) across 2 project(s)
```

A board with no open bug prints `bug-count: 0 open bug(s) across 0
project(s)`. A `--dry-run` pass writes no label and counts the labels as it
read them. The lines are `scripts/bug_type.py`'s, under its `TAG`, and
`config/proof-reach.json` declares them so a proof can quote them.

The pass writes to Linear as the fleet user, `secrets.LINEAR_API_KEY`, because the sweep and the groomer count a
receipt only in the pipeline's own voice (DRE-9962). The model credential is
the one `CLAUDE_AUTH_MODE` selects, and the step holds the model-home read
token because the pass picks its model from the model home. The job writes a
death-cause receipt whether the pass lived or died, and the medic
(`self-medic.yml`) watches the workflow, so a red run is diagnosed.

The pass exits non-zero only when it could not read the board, or who the
pipeline is; then it wrote nothing and printed no count.

## How to stop it

Disable the workflow: Actions → **Bug Triage** → **Disable workflow**, or

```
gh workflow disable bug-triage.yml --repo dreadnought-foundry/bureau-pipeline
```

Nothing else runs the pass, so no bug is rated or typed until it is enabled
again (`gh workflow enable bug-triage.yml`). Levels and types already set stay
on their cards. To see what a pass would do without writing anything,
dispatch it with `dry_run` checked.
