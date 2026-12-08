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
