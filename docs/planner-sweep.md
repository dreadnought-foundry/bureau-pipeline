# The planner sweep — which epics plan on Claude Fable 5.2, for how long, and how it ends

The planner sweep is a 28-day trial, part of epic DRE-9622. That epic judges
Claude Fable 5.2 for the planner, the agent that turns an epic into cards. An
effort level that suits one model says little about another, so Fable's level is
swept fresh rather than carried over from Opus 5.5.

The mechanism is DRE-9856's: `scripts/planner_sweep.py`, read by
`model_fallback.py select planner --epic <DRE-N>`. DRE-9859 has `plan.yml` pass
each epic to the selector. The census that reads the result is DRE-9858's,
`count --by-arm` (`docs/planning-census.md`).

## How it starts

**The sweep starts when somebody adds `config/planner-sweep.json`**, in a small
change of its own. Until then nothing is swept, and every plan runs as it
always has. A named event starts the 28 days and not a calendar date: the day
the planner is running on real cards again.

**With no file, one rare case differs from before.** A planner model can leave
the planner's ladder, or the ladder can become unreadable, between the moment
the model is chosen and a capacity refusal in the same job. That plan used to
fail. It now gets its second try, on the model that stood below it when it was
chosen. This holds on the roll-up route too.

The file is one line, with the window's two dates in it:

```
{"model": "claude-fable-5-2", "arms": ["held", "medium", "high", "xhigh"], "from": "<YYYY-MM-DD>", "until": "<YYYY-MM-DD>"}
```

- `until` is `from` plus 27 days. Both dates are included, so that is 28 days,
  read in Pacific time.
- A repo on `stable` starts sweeping only when `stable` carries the change. So
  write a `from` that leaves time for that, or the window is shorter there.
- `planner_sweep.load` refuses a window longer than 28 days, and a refused file
  starts nothing. Only the tests hold it to Claude Fable 5.2 and the four arms,
  and nothing checks how soon `from` is: read those before the merge.

## The window and the four arms

Inside the window a fixed coin gives each epic one of four arms, and the epic
keeps it for every run:

| Arm | The planner runs |
|---|---|
| `held` | exactly as it does without the sweep: the ladder's own choice, at `high` |
| `medium` | Claude Fable 5.2 at `medium` |
| `high` | Claude Fable 5.2 at `high` |
| `xhigh` | Claude Fable 5.2 at `xhigh` |

**`held` follows the ladder, not a named model.** The trial was planned when
the ladder's first choice for the planner was Claude Opus 5.5. Since December
22, 2026, the model home puts Claude Opus 5.6 first, so that is what `held` runs
unless the home changes again. The `walk=` field on each run's line records the
ladder the run saw.

**The planner's ladder and the model home are not changed**, and neither is any
other role. Only an epic's own planning gets an arm: its first plan, its
re-plans and its review route. A card sent back and read again as an epic gets
an arm by its own number. A one-off card's revision and a roll-up's split pass
no epic and select as they always have. The plan critics are never swept.

## When Fable is out of capacity

On a Fable arm the `Select model` step writes the ladder's own choice to its
fallback file. The planner step hands that model to the CLI as its
`--fallback-model`, so a refusal inside the step falls to it. The file never
names the model the run is already on: when the ladder's own choice is Fable 5.2
itself, it holds the next rung, or nothing when there is none.

If the step still fails for capacity, it is run again in the same job, and
`planner_capacity.py decide` picks the model. That is today's planner, also when
Fable 5.2 is itself a rung of the planner's ladder. The census counts such an
epic `off model`, so it is never read as a Fable plan.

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

**It closes by itself after `until`.** From the next day every plan runs as it
does without the sweep, and there is nothing to undo.

**To end it early**, open a one-line pull request that changes only
`config/planner-sweep.json`: it sets `until` to yesterday, and `from` too if
yesterday is before `from` (`planner_sweep.load` refuses a `from` later than
`until`). The next plan run on a checkout that carries the merge is back on the
ladder. `tests/test_planner_sweep_wiring.py` holds the file to the rules in this
note and accepts every stop described here.

**The file may stay after the window.** A closed window prints nothing and changes nothing.
The census still reads the declared model from the file, so keep it at least
until the result has been read.
