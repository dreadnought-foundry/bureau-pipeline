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

The window is `[since, until)`. The start is included and the end is not, the same rule `scripts/classifier_cost.py` uses, so two windows that meet at one instant never count anything twice. An instant written with no offset is read as UTC.

The run prints exactly one line on stdout. It opens with `planning_census.TAG`, and its fields come in this order:

```
<TAG> window <since>..<until> · epics planned <n> · first critic rounds <n> send-backs <n> rate <r> · second critic rounds <n> send-backs <n> rate <r> · child build PRs merged <n> with a fix round <n> rate <r> · children not merged <n> · children unresolved <n> · plan runs <n> costed <n> · cost per planned epic $<d.dd> · planner models <comma list> · linear requests <n> · github requests <n>
```

- `<r>` is a decimal with three places. It reads `none` when there is nothing to divide, never `0`.
- `cost per planned epic` is the summed cost of the costed runs divided by the number of planned epics with at least one costed run. It reads `$?` when no run was costed.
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
| Planning cost | Each mapped repo's `Agent Plan` runs created in the window, then each run's job names, then its log | A run whose job name (`dedupe_dispatch.PLAN_JOB_MARKER` and the card id) names a planned epic. Its log prints each model call's `total_cost_usd` in dollars. |
| Planner models | Comments opening `🧠 ` and `model_fallback.MARKER_PREFIX` that contain `model_fallback.PLANNER_ROLE` and ` agent starting` | Receipts on the planned epics. The model each one names is listed once. |

**Cost is in dollars, not tokens.** The plan log prints no token counts. Each model call prints one result envelope carrying its cost. The cost fixture is cut from the real run 47602810196, DRE-9619's plan. Its log prints two cost lines, and they are two calls: the first critic's (8 turns) and the planner's (20 turns). Each call is counted once, keyed by its envelope's duration, turns and cost, so an envelope printed twice is still one call.

**Linear is read in exactly two functions.** They are `planning_census.read_comments` and `planning_census.read_children`, the two `kept` rows DRE-9688 added to `config/linear-direct-reads.json`. Each comment read is one query filtered on `body` and `createdAt`, 100 comments a page (`planning_census.PAGE_SIZE`). The model read sends Linear both the prefix and the `contains` filter. Every role in the fleet posts a model receipt, so reading on the prefix alone would grow with fleet activity. No read is made once per epic, so the count of Linear requests does not grow with the number of epics. A window whose every read fits on one page costs at most four requests.

**Who wrote a comment is not checked.** The census reads one-line records the pipeline posts. It does not ask Linear who posted each one, which would cost a request per page. A forged marker on a planned epic would be counted. The critic gate itself still reads markers only from the pipeline's own key.

## `unresolved` and `uncosted`

Nothing the census cannot read is counted as zero, and nothing is dropped.

- **`unresolved`**: a child is `unresolved` when its `repo:` label names a slug that is not in `config/repo-map.json`, or it has no `repo:` label. `gh` is not called for it. A child is also `unresolved` when `gh` cannot read its pull requests. A repo whose `Agent Plan` runs `gh` cannot list is named `unresolved` on stderr. Its runs are not in the line at all, so read stderr before comparing two windows.
- **`uncosted`**: a run is `uncosted` when `gh` cannot read its job names or its log, or when its log prints no cost. It still counts in `plan runs` and not in `costed`. A run whose job names cannot be read might not be a plan run of a planned epic, so it is counted rather than dropped.

**One organization per token.** `gh` runs on whatever token it holds. A token that reaches one organization reports every repo in the others as `unresolved`, including every child in those repos and every `Agent Plan` run there. The pipeline's `GH_READ_TOKEN` reaches the repos the App's installation covers in the caller's organization, and none in another. A repo the token's installation does not cover for Actions, for example `agent-bureau` from this repo's run, is `unresolved` the same way. The stderr lines name each one.
