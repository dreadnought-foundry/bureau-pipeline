# The planner sweep — which epics plan on Claude Fable 5.2, for how long, and how it ends

The planner sweep is a 28-day trial, part of epic DRE-9622. That epic judges
Claude Fable 5.2 for the planner, the agent that turns an epic into cards. An
effort level that suits one model says little about another, so Fable's level is
swept fresh rather than carried over from Opus 5.5. The CEO approved the
trial's spend when he approved the epic's plan.

The mechanism is DRE-9856's: `scripts/planner_sweep.py`, read by
`model_fallback.py select planner --epic <DRE-N>`. DRE-9859 declares the window
in `config/planner-sweep.json` and has `plan.yml` pass each epic to the
selector. The census that reads the result is DRE-9858's, `count --by-arm`
(`docs/planning-census.md`).

## The window and the four arms

```json
{"model": "claude-fable-5-2", "arms": ["held", "medium", "high", "xhigh"], "from": "2027-01-01", "until": "2027-01-28"}
```

The window was declared to run from **2027-01-01 to 2027-01-28**. Both dates
are included, so that is 28 days, read in Pacific time. If an early stop has
shortened it in `config/planner-sweep.json`, the file wins over this note.

`from` is three days after the day the file was written (2026-12-29), so the
merge and the `stable` advance can land before the window opens. A repo on
`stable` starts sweeping only when `stable` carries the merge, so a late
advance shortens the window there. The window also opens after DRE-9686's
reading of the shortened planner instructions was taken, so no sweep run is in
that reading.

Inside the window a fixed coin gives each epic one of four arms, and the epic
keeps it for every run:

| Arm | The planner runs |
|---|---|
| `held` | exactly as it does without the sweep: the ladder's own choice, at `high` |
| `medium` | Claude Fable 5.2 at `medium` |
| `high` | Claude Fable 5.2 at `high` |
| `xhigh` | Claude Fable 5.2 at `xhigh` |

**`held` follows the ladder, not a named model.** The trial was planned when
the ladder's first choice for the planner was Claude Opus 5.5. The model home
has put Claude Opus 5.6 first since 2026-12-22, so that is what `held` runs
unless the home changes again. The `walk=` field on each run's line records the
ladder the run saw.

**The planner's ladder and the model home are not changed**, and neither is any
other role. Only an epic's own planning gets an arm: its first plan, its
re-plans and its review route. A one-off card's revision and a roll-up's split
pass no epic and select as they always have. The plan critics are never swept.

## When Fable is out of capacity

On a Fable arm the `Select model` step writes the ladder's own choice to its
fallback file. The planner step hands that model to the CLI as its
`--fallback-model`, so a refusal inside the step falls to it.

If the step still fails for capacity, it is run again in the same job, and
`planner_capacity.py decide` picks the model. When Fable 5.2 is on no rung of
the planner's ladder, that is the fallback file's model, today's planner. When
Fable 5.2 is itself a rung of the ladder, the file is not read and the retry
takes the rung below Fable, or does not happen if there is none. Either way the
census counts the epic `off model`, so it is never read as a Fable plan.

## What each run records

- **The log line.** While the window is open, the `Select model` step of each
  epic-route run logs one `planner-sweep:` line naming the epic, its arm, the
  model and the level.
- **The cost receipt.** Each plan run posts one `💵 planner-cost:` receipt on
  its card with what the planner and the critics spent. A same-job retry's cost
  is on it too.

## The window's two edges

The selection reads only today's date, never the day the epic's planning
opened. Both edges below are expected, and nothing trims them.

- **At `from`.** An epic already in review when the window opens gets its arm on its in-window review runs.
  On a Fable arm that is Fable spend on an epic no arm counts. The census reads
  such an epic on a `planner-sweep-edge:` line, not on an arm, with its cost,
  so the spend is shown. These are at most the epics in review on the day the
  window opens.
- **At `until`.** An epic planned near `until` is revised on the ladder after `until`,
  as today. The census keeps it on its arm and costs it from its in-window runs
  alone.

## How it ends

**It closes by itself after `until`.** From 2027-01-29 every plan runs as it
does without the sweep, and there is nothing to undo.

**To end it early**, open a one-line pull request that changes only
`config/planner-sweep.json`: it sets `until` to yesterday, and `from` too if
yesterday is before `from` (`planner_sweep.load` refuses a `from` later than
`until`). The next plan run on a checkout that carries the merge is back on the
ladder. The dates in this note stay as declared, and
`tests/test_planner_sweep_wiring.py` accepts every stop described here.

**The file may stay after the window.** A closed window prints nothing and changes nothing.
The census still reads the declared model from the file, so keep it at least
until the result has been read.
