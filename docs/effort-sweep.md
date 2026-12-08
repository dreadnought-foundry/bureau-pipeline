# The effort sweep — what runs at `medium`, for how long, and how it ends

The effort sweep is a 21-day trial, part of epic DRE-9621. It checks whether
some groups of agents can run at the `medium` effort level instead of `high`
without making a finished card cost more. The CEO approved the epic's plan,
and that approval is what allows this window. No group's standing level
changes. When the window closes, every run goes back to its group's own level.

The mechanism is DRE-9757's: `scripts/effort_sweep.py`, read by
`model_fallback.py select … --card <DRE-N>`. This card (DRE-9758) declares the
window in `config/effort-sweep.json` and has six workflows pass each run's card
to the selector. The census that reads the result is DRE-9759's.

## The window

```json
{"level": "medium", "cohorts": ["workhorse", "proof", "medic", "verifier"], "from": "2026-12-22", "until": "2027-01-11"}
```

The sweep was declared to run from **2026-12-22 to 2027-01-11**. Both dates
are inclusive, so that is 21 days, read in Pacific time
(`effort_sweep.TIMEZONE`). `config/effort-sweep.json` is the live window: if
an early stop has shortened it there, the file wins over this note. Inside the
window, each run in a swept group is assigned by a fixed coin for its card and
group (`effort_sweep.arm`). About half the cards run that group at `medium`
(`swept`) and half at `high` (`held`). Every run on the same card gets the same
answer, so fix rounds, medic runs and continuations stay on one level.

**The window counts from `from`, not from when this pull request opened or
merged.** The sweep is live in a repository only once that repository's
bureau-pipeline checkout carries this file. In bureau-pipeline and in any repo
pinned to `@main`, that happens when this pull request merges, after review
and any fix rounds. In every repo pinned to `stable`, it happens when the
`stable` tag advances past that merge. A window dated from the day the pull
request opened would lose those days and run shorter than 21. So `from` is set
**three days** after the day the file was written (2026-12-07, Pacific). That
is enough lead for the merge and the `stable` advance in the ordinary case.
The selector sweeps nothing before `from` (`effort_sweep.in_window`), so a
merge that lands early changes nothing until then.

**`from` is never before 2026-12-22.** The epic waits on DRE-9619 because
early stops are more common at lower effort. DRE-9774 takes the early-stop
count after DRE-9619's change, over the agent-log store's upload dates
2026-12-08..2026-12-21 (UTC), and that count must read only builds made before
any group ran at `medium`. A run uploaded on 2026-12-21 ended by 15:59 Pacific
that day, and the sweep sets no level before 00:00 Pacific on `from`. With
`from` no earlier than 2026-12-22, no build that count reads ran under the
sweep. So `from` is the later of two dates: three days after the file was
written, and 2026-12-22. This time the second date is the later one.

**A late merge or a late `stable` advance shortens the window.** If the merge
lands after `from`, or the `stable` tag advances after it, the window in those
repos loses the days it was late. Nothing moves `from` to make up for them.
The census reports the first day a `window=open` sweep line was logged, so a
late start can be read from the result and is never assumed away.

## Which runs are swept

The four cohorts are:

- `workhorse` — the Builders: the build agents (engineer, frontend, devops,
  database-architect) dispatched by `agent-task.yml`, and the fixer in
  `agent-fix.yml`.
- `proof` — the proof runner in `proof-task.yml`.
- `medic` — the medic's diagnosis in `medic.yml`.
- `verifier` — the verifier in `verify.yml`.

A run is swept only when its workflow passes a card. Six `Select model` steps
do, each through an `EFFORT_SWEEP_CARD` env entry. The step adds `--card`
only when that entry is set. The name is not reconcile.yml's `SWEEP_CARD`,
which is the sweep-scope input reserved for the reconcile sweep:

| Workflow | Role | `EFFORT_SWEEP_CARD` |
|---|---|---|
| `agent-task.yml` | the build role | the dispatched card |
| `agent-fix.yml` | `fixer` | the pull request's card (none on a `repair/*` branch) |
| `medic.yml` (`diagnose`) | `medic` | the card the failed run names |
| `verify.yml` | `verifier` | the pull request's card, none on a shadow run |
| `proof-task.yml` | `proof` | the proof card, none on a shadow run |
| `qa-review.yml` | `critic` | the pull request's card, none on a shadow run |

No other `select` call passes a card. The red-main repairer, the groomer's
verifier and every planning step are never swept.

**The planner, the critic and the two plan critics are never swept.** They are
held at `high` on every card (`model_fallback.EFFORT_HELD_ROLES`), and
`effort_sweep.load` refuses a declaration that names them or the groups they
run in. The critic still passes its card. Its line reads `cohort=none
arm=none`, and the census uses it only to add the critic's cost to the card's
total.

**A medic run is swept on whatever card its failed run names.** The medic wakes
on failures of every watched workflow (`Agent Plan`, `Merge Gate`,
`Reconcile`, `Groomer` and the rest). Its `EFFORT_SWEEP_CARD` is the card the
`target` step resolves through `medic_retry.card_for_run`, and that can be an
epic when a plan run failed. This is deliberate. The selector cannot tell an
epic from a card, and the medic's level on a card must not depend on which
workflow failed. A red-main repair card, a console notice or an unanswered
search passes nothing. The census decides which medic runs count (DRE-9759). A
card is in the `medic` cohort only when it also carries a `window=open` line
from one of the other five workflows. So an epic, or a card that only ever
failed outside the six, is in no cohort.

**A shadow run passes no card, and is never swept or counted.** `Shadow
Replay` and `Proof Shadow` call `verify.yml`, `qa-review.yml` and
`proof-task.yml` with `shadow: true`. The `Select model` step still runs in
that case, but the shadow's agent runs at the shadow model's own level
(`steps.shadow_model.outputs.effort_arg`), never at the swept one. A sweep line
from a shadow run would name a real card and an arm the session never ran at,
and the census would add a replay's cost to that card. So on a shadow run
`EFFORT_SWEEP_CARD` is empty, no `--card` is passed and no `effort-sweep:`
line is printed.

## The line each run logs

Whenever `select … --card` runs while the declaration is present, the selector
prints one line on stderr:

```
effort-sweep: card=<DRE-N> cohort=<cohort or none> arm=<swept|held|none> level=<level or none> model=<model id> window=<open|closed>
```

## How it ends

**The window closes by itself after `until`.** From 2027-01-12, every run is
back at its group's own level, and there is nothing to undo. The selector keeps
logging a sweep line with `window=closed` for every carded run. That line ties
a card's later runs (fix rounds, medic runs for a card still in review) to the
card, so the census can add them to its cost. It never sets a level.

**The file stays until the census has been taken.** Deleting
`config/effort-sweep.json` stops the `window=closed` lines. The follow-on epic
that puts the result to the CEO deletes it.

**To end the sweep early**, open a one-line pull request that changes only
`config/effort-sweep.json`: set `until` to yesterday's date. The next run
after it merges is back at its own level. If that is before `from`, set `from`
to yesterday too: `effort_sweep.load` refuses a `from` later than `until`. A
refused file sweeps nothing either, but every run then logs a warning about
it. Nothing else has to change with it. The dates in this note stay as the
window was declared, and `tests/test_effort_sweep_wiring.py` holds the file
to at most 21 days, opening no earlier than 2026-12-22 unless the window has
already closed before that day. Every stop described here passes those checks
(`EarlyStopTest`).
