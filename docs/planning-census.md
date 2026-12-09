# The planning census

`scripts/planning_census.py` reads three planning numbers over a window of time:

- how often each plan critic sends a plan back,
- how often a planned epic's child cards needed a fix round, and
- what planning cost per planned epic.

Epic DRE-9620 shortens the planner's instructions and is judged on these numbers before and after the change. Its PROOF card runs the census twice, once over a window before the change and once over a window after it, and records both lines side by side (DRE-9681).

## How to run it

```
GH_TOKEN=$GH_READ_TOKEN LINEAR_API_KEY=… \
  python3 scripts/planning_census.py count --since 2026-11-06T00:00:00Z --until 2026-12-06T00:00:00Z
```

Run it under the fleet's Linear key, the one the pipeline posts its records with. Under any other key, the operator's included, no record reads as the pipeline's, and stderr says how many comments were left out for that reason.

The window is `[since, until)`. The start is included and the end is not, the same rule `scripts/classifier_cost.py` uses, so two windows that meet at one instant never count anything twice. An instant written with no offset is read as UTC.

The run prints exactly one line on stdout. It opens with `planning_census.TAG`, and its fields come in this order:

```
<TAG> window <since>..<until> · epics planned <n> · first critic rounds <n> send-backs <n> rate <r> · second critic rounds <n> send-backs <n> rate <r> · child build PRs merged <n> with a fix round <n> rate <r> · children not merged <n> · children unresolved <n> · plan runs <n> costed <n> · costed epics <n> · cost per planned epic $<d.dd> · planner models <comma list> · linear requests <n> · github requests <n>
```

- `<r>` is a decimal with three places. It reads `none` when there is nothing to divide, never `0`.
- `cost per planned epic` is the summed cost of the costed runs divided by `costed epics`, the number of planned epics with at least one costed run, not by `epics planned`. The denominator is printed just before it, because two windows can cost a different share of their planned epics. Compare the two windows' `costed epics` before comparing their costs. It reads `$?` when no run was costed.
- `github requests` counts the `gh` calls the run made.

Every repo, run and child the run could not read is named on stderr, one line each. A Linear read that fails prints no line and exits 1, because a line of zeros would say nothing happened.

The line is declared in `config/proof-reach.json` against `planning_census.TAG`, so the PROOF may quote it. The repeat checker's line, `planner_rules_once.TAG`, is declared beside it.

## Choosing the two windows

- **Same length.** Compare 30 days with 30 days. Planning comes in bursts, so a shorter window is mostly noise.
- **Before ends where the change begins.** Make the before window end at the merge time of the change, in UTC. Make the after window start at the release that carried the change to the planner, not at its merge. Every repo but `agent-bureau` and `bureau-pipeline` plans on the `stable` channel, so a plan run there between the merge and the release still ran the old instructions.
- **Give the children time.** A child's fix round shows only once its pull request has merged. Read the after window once its children have had time to merge. A child still open reads as `children not merged`, which is not a fix rate of zero.

## What it reads

| Number | Read from | Kept |
|---|---|---|
| Critic rounds | Comments opening `plan_critic.MARKER_PREFIX`, created in the window, parsed by `plan_critic.parse_markers` | Stage `plan_critic.STAGE_PRE` (the first critic) and stage `plan_critic.STAGE_POST` (the second). The one-off stage, `plan_critic.STAGE_ONE_OFF`, is not a plan. A marker quoted inside a longer comment is not a round. |
| Planned epics | Comments opening `plan_critic.CYCLE_PREFIX`, created in the window | An epic whose cycle line (`plan_critic.cycle_marker`), alone in its comment, was created on it in the window. An epic planned twice counts once. |
| Child cards | One paginated Linear query for every planned epic's children at once | Every child except PROOF children (the title opens `proof_and_demo.PROOF_PREFIX`) and `no-code` children. Neither has a build pull request. |
| Fix rounds | `gh pr list` in the repo `config/repo-map.json` maps the child's `repo:` label to | The newest merged pull request whose head branch opens `agent/<child id>-`. It had a fix round when one of its comments carries `fix_handoff.ATTRIBUTION_TAG`. |
| Planning cost | Each mapped repo's `Agent Plan` runs created in the window, then each run's job names and attempt, then the log of every attempt | A run whose job name (`dedupe_dispatch.PLAN_JOB_MARKER` and the card id) names a planned epic. Its log prints each model call's `total_cost_usd` in dollars. |
| Planner models | Comments opening `🧠 ` and `model_fallback.MARKER_PREFIX` that contain `model_fallback.PLANNER_ROLE` and ` agent starting` | Receipts on the planned epics. The model each one names is listed once. |

**Cost is in dollars, not tokens.** The plan log prints no token counts. Each model call prints one result envelope carrying its cost. The cost fixture is cut from the real run 47602810196, DRE-9619's plan. Its log prints two cost lines, and they are two calls: the first critic's (8 turns) and the planner's (20 turns). Each call is counted once, keyed by its envelope's duration, turns and cost, so an envelope printed twice is still one call.

**A restarted run is read in every attempt.** `gh run view --log` reads a run's latest attempt only, and a restarted plan run spent money in each one (run 46965672069, DRE-9593: $3.10 in attempt 1 and $2.64 in attempt 2). So a run on attempt n also reads attempts 1 to n-1 with `--attempt`, and every call across them is summed, each once. A run with any attempt's log unread is `uncosted`, never costed at its latest attempt alone.

**Linear is read in exactly two functions.** They are `planning_census.read_comments` and `planning_census.read_children`, the two `kept` rows DRE-9688 added to `config/linear-direct-reads.json`. Each comment read is one query filtered on `body` and `createdAt`, 100 comments a page (`planning_census.PAGE_SIZE`). The model read sends Linear both the prefix and the `contains` filter. Every role in the fleet posts a model receipt, so reading on the prefix alone would grow with fleet activity. No read is made once per epic, so the count of Linear requests does not grow with the number of epics. The viewer, who the key is, is one more request a run. A window whose every read fits on one page costs at most five requests.

**Only the pipeline's own records count.** Each comment read selects its author, `user { id }`, on the query already sent, so it costs no extra request. A critic round, cycle line or model receipt counts only when its author is the key's own Linear user (`linear_ops.viewer_id`), the same rule the critic gate holds through `plan_critic.trusted_bodies`. A stray marker on an epic moves no number, even one copied from `standards/plan-critic.md`. When Linear names no viewer for the key, the run prints no line and exits 1, because no comment could be told to be the pipeline's.

## `unresolved` and `uncosted`

Nothing the census cannot read is counted as zero, and nothing is dropped.

- **`unresolved`**: a child is `unresolved` when its `repo:` label names a slug that is not in `config/repo-map.json`, or it has no `repo:` label. `gh` is not called for it. A child is also `unresolved` when `gh` cannot read its pull requests. A repo whose `Agent Plan` runs `gh` cannot list is named `unresolved` on stderr. Its runs are not in the line at all, so read stderr before comparing two windows.
- **`uncosted`**: a run is `uncosted` when `gh` cannot read its job names or any attempt's log, or when no attempt's log prints a cost. It still counts in `plan runs` and not in `costed`. A run whose job names cannot be read, or whose jobs name no card at all (a canceled run has no jobs), might be a plan run of a planned epic, so it is counted rather than dropped.
- **The run limit**: each repo's run list asks for at most 1,000 runs (`planning_census.RUN_LIMIT`). A list that reaches it is named on stderr, since runs past it are not in the line. Use a shorter window there.

**One organization per token.** `gh` runs on whatever token it holds. A token that reaches one organization reports every repo in the others as `unresolved`, including every child in those repos and every `Agent Plan` run there. The pipeline's `GH_READ_TOKEN` reaches the repos the App's installation covers in the caller's organization, and none in another. A repo the token's installation does not cover for Actions, for example `agent-bureau` from this repo's run, is `unresolved` the same way. The stderr lines name each one.

## `--by-arm`: the planner sweep's arms

Epic DRE-9622 asks whether the planner should move to Claude Fable 5.2. During the sweep's window each epic is planned on one arm, chosen by a fixed coin (`scripts/planner_sweep.py`, DRE-9856): `held` plans as today, and each level arm plans on the declared model at that effort level. `count --by-arm` reads the plans each arm wrote (DRE-9858):

```
GH_TOKEN=$GH_READ_TOKEN LINEAR_API_KEY=… \
  python3 scripts/planning_census.py count --since 2026-12-08T08:00:00Z --until 2027-01-08T08:00:00Z --by-arm
```

It prints the summary line first, exactly as `count` prints it without the flag, request counts included. Then it prints one line per arm that has a planned epic, in the order `held`, `low`, `medium`, `high`, `xhigh`, `max`, then `unswept`. Each line opens with `planning_census.ARM_TAG`:

```
<ARM_TAG> arm=<arm> sweep_model=<id or none> level=<level or none> · epics planned <n> · off model <n> · walks <walks, or none> · ladder <comma list or none> · first critic rounds <n> send-backs <n> rate <r> · second critic rounds <n> send-backs <n> rate <r> · costed epics <n> · uncosted epics <n> · planner input tokens per planned epic <n> · planner output tokens per planned epic <n> · planner cost per planned epic $<d.dd> · critics cost per planned epic $<d.dd> · planning cost per planned epic $<d.dd>
```

**The flag adds one Linear request and no `gh` call.** Every figure comes from Linear, through `planning_census.read_comments`: the critic rounds, cycle lines and planner receipts the summary already read, plus one more comment read for the cost receipts. That read is filtered on the receipt's opener (`planning_census.COST_OPENER`, which `scripts/planner_cost.py` posts, DRE-9857), so the request count does not grow with the number of epics. Without `gh`, an arm line reads every repo in the fleet the same way. As everywhere in the census, only a comment written by the key's own Linear user counts.

### How an epic gets its arm

The planner's model receipt on each planned epic carries the selection note, and while the sweep's window is open that note ends with the sweep's line, which opens `planner_sweep.TAG` and reads `epic=<DRE-N> arm=<arm> sweep_model=<declared model id> model=<model id chosen> level=<level or none> walk=<the planner walk, rungs joined by commas> window=open`.

- **On an arm.** All of the epic's in-window receipts carrying that line name one arm.
- **`unswept`.** None of its receipts carries the line. It has its own line, last.
- **`mixed`.** Its lines name two arms. It is counted in no line, and is named on stderr, one line each, opening `planning_census.MIXED_TAG`: `epic=<DRE-N> arms=<its arms in the order held, low, medium, high, xhigh, max, joined by commas>`.

### Where each field is read from

| Field | Read from |
|---|---|
| `sweep_model`, `level` | The sweep lines on the arm's epics, each distinct value once. `none` on the `unswept` line. |
| `epics planned` | The planned epics on the arm, the same cycle lines the summary counts. |
| `off model` | Defined below. |
| `walks` | Each distinct `walk=` value on the arm's sweep lines, once, the walks joined by ` \| `. |
| `ladder` | The model the ladder itself chose on each receipt: the chosen model on a `held` receipt, the one after `the ladder's own choice was` on any other. A level-arm receipt with no such phrase, where `--avoid` or `--out-of-capacity` passed the declared model over, so the ladder's own choice ran, reads its chosen model. On `unswept`, the receipt's own model. |
| critic rounds | `plan_critic.STAGE_PRE` and `plan_critic.STAGE_POST` rounds, read as the summary reads them, split by the epic each marker is on. |
| `costed epics`, `uncosted epics` | The epic's in-window cost receipts. |
| tokens and costs | `planner_input_tokens`, `planner_output_tokens`, `planner_cost_usd` and `critics_cost_usd` on the costed epics' in-window cost receipts, summed per epic, then divided by `costed epics`. Planning cost is planner plus critics. |

**Off model.** Each arm has one expected model. On a level arm it is the receipt's `sweep_model`. On `held` it is the first rung of the receipt's `walk`, the model today's planner is meant to run on, never `sweep_model`: every `held` receipt names the declared model as `sweep_model` without running it. An epic is off model when any one of three readings names another model:

1. the `model=` of one of its in-window sweep lines;
2. `planner_models` on one of its in-window cost receipts, which counts a same-job capacity retry, since the retry posts no sweep line of its own;
3. `planner_answered` on one of those cost receipts, where `unknown` counts as another model. This counts a fall inside one step: the CLI's own `--fallback-model` can move a step mid-step, and that step's sweep line and `planner_models` still name the model it was given. Such a step runs Claude Opus 5.5 at the arm's level, not at its held `high`, so it is counted on neither model's plans.

An epic whose receipts name two walks is off model too. Each off-model epic is named on stderr, one line each, opening `planning_census.OFF_MODEL_TAG`: `epic=<DRE-N> arm=<arm> expected=<model id> got=<every other model the three readings name, once each>`. `got` reads `none` when only the two walks put it there.

**`uncosted`.** An epic with no cost receipt in the window, or one carrying `unread=` above 0, or one whose numbers cannot be read, is `uncosted`. It is left out of every cost and token figure and never counted at zero. With no costed epic on an arm, the token figures read `none` and the dollar figures `$?`, the way the summary line prints them. Rates read `none` when there is nothing to divide.

### The window's two edges

The planner's selection reads only today's date, so every plan-route and review-route run inside the sweep's window gets its epic's arm, whatever day the epic's planning cycle opened. Two kinds of epic straddle an edge. Both are expected.

- **At `from`.** An epic whose planning cycle opened before `from`, and that is still being revised when the window opens, gets its arm on its in-window review-route runs. On a Fable arm those revisions run on Claude Fable 5.2. It has no cycle line in the census window, so it is a planned epic of no arm and is in no arm line. Its spend is still shown. Every card that is not a planned epic of the window but carries an in-window cost receipt whose `planner_models` names the declared sweep model is named on stderr, one line per card, opening `planning_census.EDGE_TAG`: `epic=<DRE-N> receipts=<n> planner_models=<comma list> planner_cost_usd=<d.dddd> critics_cost_usd=<d.dddd>`, summed over its in-window cost receipts. When any of those receipts cannot be read, or carries `unread=` above 0, both costs print `?` rather than a sum that leaves it out, and `receipts` still counts it. The declared model is read from `config/planner-sweep.json` with `planner_sweep.load`, in the same checkout as the census. With no valid declaration, no edge line is printed, and a declaration that fails its checks is named on stderr. These are at most the epics in review on the day the window opens. The line reads the cost receipts `--by-arm` already reads, so it adds no Linear request.
- **At `until`.** An epic whose planning cycle opened inside the window, and that is still being revised after `until`, has its later runs on the ladder, as today. The census counts it on its arm from its in-window receipts and its in-window cost alone, because the census window ends at `until`. Its later runs are not read, so a later receipt naming Claude Opus 5.5 does not put it off model. The coin spreads such epics across the arms like any other, so this trims the cost per epic on every arm and does not favor one.

Make the census window the sweep's window, read in UTC: the sweep's dates are inclusive days in America/Los_Angeles, so `--since` is midnight Pacific on `from` and `--until` is midnight Pacific on the day after `until`.

The four lines are declared in `config/proof-reach.json` against their constants, so the PROOF may quote them.
