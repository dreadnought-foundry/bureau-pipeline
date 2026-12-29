# PROOF record — DRE-9686: PROOF: the planner's instructions state each rule once in real planning, and the critics' send-back, fix-round and cost readings sit before and after (epic DRE-9620)

**Status: FAIL.**

Eight of the ten rows are met. The planner's instructions now state each rule once, no `never` rule was lost, and real planner runs ran on the shortened text. The critics' send-back rates barely moved, the fix-round rate and the cost per epic are a little lower, and the planner's models changed between the windows too, so this record does not credit the shorter instructions with the difference.

Two rows are not met. Row 6 is wording-only: T1 was found as the card defines it, but the card expected an answer from bureau-pipeline that a repo on `main` cannot give. Row 10 is a history row: the two census runs and the first run's own requests came to 50 Linear requests against a cap of 40.

## How this was recorded

- First run: proof run 52485117862 — https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/52485117862, dispatched as `re-run after the proof-overdue date 2026-12-29 00:47 PT`. No earlier record was on the branch. Its readings were taken on 2026-12-29 between 00:50 and 01:25 PT.
- Second run: proof run 52492267257 — https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/52492267257, dispatched as `re-run after the critic's findings at fcc297a`, reading on 2026-12-29 from 01:35 PT.
  - **Corrected:** the first version of this record had the pytest lines of rows 2 and 3 swapped. The second run ran both files again, and each row now quotes the line its own command printed in that run.
  - **Read again, all the same as recorded:** the `stable` tag, the rules script's three outputs, the fixture counts, the ADR sections, the 16 citing lines, the six added lines, the four merges, and each quoted `Agent Plan` run with its entry, its compare status and, for row 7, its step. The search between DRE-9685's merge and T1 was also repeated in the 11 repos.
  - **Not read again, so the first run's readings:** the two census runs, with the counts and costs taken from them, and the compares of the shas not quoted here. The census reads two closed windows and alone costs 39 of the 40 Linear requests a run may make.
- Released commit: `f86be23b4912a64ed958943cdd60830937885772`. The `stable` tag pointed at it in both runs. `main` did too in the first run, and had moved on to `87c0495` by the second. It carries the merge commits of DRE-9682 (`14eb597`, #1613), DRE-9683 (`bba293c`, #1618), DRE-9684 (`22abac2`, #1622) and DRE-9685 (`a52a6f9`, #1629). Every script and test here ran on that commit.
- Compare statuses are `GET repos/dreadnought-foundry/bureau-pipeline/compare/<run's sha>...a52a6f969c1984b3e2ebdf4c8003f4cce2774112`, read once for each of the 181 distinct shas called since DRE-9685's merge.
- **How the census was run, in the first run.** It asks GitHub for each run one at a time, which would not finish in a run's 600-second command limit. So the job lists and logs it asks for were fetched first, several at once, with the same `gh` arguments and the same read token. The unmodified `scripts/planning_census.py count` then ran once per window with a small `gh` wrapper ahead of it on the path. The wrapper replays an answer already fetched, sends anything else to the real `gh`, and never stores a failed answer. The `github requests` in the summary lines therefore count the script's `gh` calls, not calls that reached GitHub.
- proof local run: none — `PROOF_LOCAL_STATUS` is `none`, and the card has no `Local screen:` row.

## Identities

- **GitHub, observed: `GH_READ_TOKEN`.** Used for every GitHub read: tags, pull requests, compares, `Agent Plan` runs, their jobs and logs, and the census's `gh` calls. This run cannot see its own step summary, so the `proof identity: github read` line is not copied here. Each run made one write on purpose, and each was refused. The second run's:

      GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-52492267257 -f sha=f86be23b4912a64ed958943cdd60830937885772

  GitHub's answer: `{"message":"Resource not accessible by integration","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"403"}`. The first run's probe, for `refs/heads/proof-write-probe-52485117862`, got the same answer.
- **GitHub, written: `GH_TOKEN`.** Used only to push this record's branch.
- **Linear: `LINEAR_API_KEY`, the fleet key.** Used for the two census runs, the name check, this card's heartbeats and its actor markers. Nothing was written but the heartbeats and the markers. The cap is 40 for each run.
  - before-window census: `linear requests 9`
  - after-window census: `linear requests 30`
  - the first run's own requests: 11. Six are heartbeats, with `5/5` posted once for each of two pushes. One is the actor marker. Four are the name check that guards a push, which makes one Linear read each time: the first push, one run by hand, one dry-run push, and the push of this correction. The last push and its heartbeat came just after this was written and are counted here.
  - First run, `linear requests: 50 of 40`. The cap was passed by the census reads themselves: with the two heartbeats before them, the total stood at 41 when they ended. After that the first run made no Linear read of its own choosing for a row. The only reads were the name check's four.
  - The reads of this card's comments and of DRE-9684's and DRE-9685's descriptions were served by the pipeline's read door and printed no `linear-calls:` line, so they add nothing to the sum.
  - Second run, `linear requests: 7 of 40`: five heartbeats, the name check on its one push, and the actor marker. The last three came just after this was written and are counted here. It ran no census.
- **aws: none** — no role is provided to this run, and no row needs one.

## Criteria

| Criterion | Result |
| -- | -- |
| At the released bureau-pipeline commit carrying DRE-9682, DRE-9683, DRE-9684 and DRE-9685, `python3 scripts/planner_rules_once.py check` exits 0. The run runs `python3 scripts/planner_rules_once.py report` there, and again with `--at 74ee2b8`. Each prints one summary line opening with the script's `TAG` constant, the one DRE-9681 declares in `config/proof-reach.json`, and the released one reads `repeated runs 0`. The record quotes both summary lines whole with the commit shas, and a table of brief words, prompt words and repeated runs, before and after. | Met. At `f86be23b4912a64ed958943cdd60830937885772` (`stable`), `check` exited 0 and `report` printed `planner-instructions: brief words 7154 · prompt words 751 · repeated runs 0 · never rules held 59 of 59`. With `--at 74ee2b8` it printed `planner-instructions: brief words 9732 · prompt words 1424 · repeated runs 60 · never rules held 46 of 59`. `TAG` is `planner-instructions:` in the script and in `config/proof-reach.json`. The table is under “The instructions, before and after”. |
| At that commit, `python3 -m pytest tests/test_escalation_choices.py -q` passes. The record quotes the pytest summary line, and under the heading `## The one rule still stated more than once` it names the escalation-choices paragraph and the three places it stays: the brief, the `Roll-up route — split into child epics` prompt pair and the `One-off revision — the planner answers the critic` prompt. It says in words that `repeated runs 0` covers the brief, the `Plan epic` prompt and the standards only. | Met. The summary line read `63 passed in 3.76s`. The paragraph, its three places and what `repeated runs 0` covers are under the heading `## The one rule still stated more than once`. |
| At that commit, `python3 -m pytest tests/test_planner_never_rules.py -q` passes, with the three fixture files `prompt.json`, `brief-part-1.json` and `brief-part-2.json` holding 59 records between them (6, 29 and 24). The record quotes the pytest summary line and the three record counts. | Met. The summary line read `20 passed in 0.17s`. `prompt.json` holds 6 records, `brief-part-1.json` 29 and `brief-part-2.json` 24, which is 59. |
| At that commit, `architecture/decisions/adr-planner-brief-incidents.md` carries a section for each of the 13 stories DRE-9684 and DRE-9685 moved there. For each of the 16 stories those two cards list, the record quotes the `briefs/planner.md` line that cites where the story is now told, the ADR or `standards/card-quality.md`. | Met. The ADR carries 13 story sections. All 16 citing lines are quoted under “Where the 16 stories are told now”: 13 cite the ADR and 3 cite `standards/card-quality.md`. |
| The record lists every line added to `briefs/planner.md` and to the `Plan epic` prompt in `.github/workflows/plan.yml` between 74ee2b8 and the released commit that contains `think`, `thinking`, `reasoning`, `effort`, `less`, `short` or `quick`, read from `git diff 74ee2b8 <released sha>`. For each line, the record says whether it asks the model to think less, and none does. | Met. `git diff 74ee2b8 f86be23b4912a64ed958943cdd60830937885772` adds six such lines, four in the brief and two in the prompt. Each is listed and judged under “Added lines that could ask for less thinking”. None asks the model to think less. |
| The run that sets `T1` is an `Agent Plan` run outside bureau-pipeline, of any route, with a job named `call / bureau-card: DRE-<n>`, whose `referenced_workflows` entry for `plan.yml` names `refs/tags/stable` and a sha whose compare with DRE-9685's merge commit answers `identical` or `behind`. The record quotes its repo, run id, job name, creation time in PT, and that entry whole (`path`, `ref` and `sha`), all read with the proof identity's `actions: read`, and the compare's `status`. It quotes no step conclusion for this run. For each repo searched, the run's own included, the record quotes the latest `Agent Plan` run created at or after DRE-9685's merge and before `T1`, with its `referenced_workflows` entry and a compare `status` that is neither `identical` nor `behind`, or says the repo had no such run. Since `stable` only moves forward, that shows no earlier run carried DRE-9685. | Not met. wording-only: seen “run 47945064340 in bureau-pipeline, created before T1, called plan.yml at refs/heads/main and its compare status is identical” — differs: the card expects a status that is neither `identical` nor `behind` from every repo searched, and bureau-pipeline cannot give one, because it calls `plan.yml@main` and so carried DRE-9685 from its merge. T1 is defined on `refs/tags/stable` runs only, so that run does not move it. The rest was seen as worded. T1 is run 47946325974 in `dreadnought-foundry/agent-bureau`, job `call / bureau-card: DRE-9778`, created 2026-12-07 15:38:30 PT, entry `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "a52a6f969c1984b3e2ebdf4c8003f4cce2774112"}`, compare `identical`. agent-bureau's latest earlier run, 47944249736, compares `ahead`, and the other nine repos had no such run. Each is quoted under “How T1 was found”. |
| At least one `Agent Plan` run outside bureau-pipeline, created in the after window, called `plan.yml@stable` at a sha whose compare with DRE-9685's merge commit answers `identical` or `behind`, and has a step named `Plan epic` or `Plan epic — on the next rung` concluded `success`. The record quotes its repo, run id, creation time in PT, its `referenced_workflows` entry for `plan.yml` whole, the compare `status`, and the step's name and conclusion as the run's jobs list them, all read with the proof identity's `actions: read`. | Met. `dreadnought-foundry/agent-bureau` run 47951497461, created 2026-12-07 16:11:43 PT, job `call / bureau-card: DRE-9791`, entry `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "8281b9e0b478f75a14c0a74a8288597a456df87b"}`, compare `behind`. Its jobs list the step `Plan epic` with conclusion `success`. |
| For each repo whose `Agent Plan` runs the census counted in the after window, the record quotes the earliest such run's id, creation time in PT and `referenced_workflows` entry for `plan.yml`, and the compare `status` of its sha with DRE-9685's merge commit. Every one is `identical` or `behind`. Each repo's ref only moves forward (`refs/tags/stable`, or `refs/heads/main` for bureau-pipeline), so this shows the after window's planner runs ran on the shortened instructions. | Met. The census counted 718 runs in six repos. The earliest counted run of each is quoted under “The after window's runs”: one compares `identical` and five `behind`. Every `Agent Plan` run listed in the window, counted or not, was compared too, and all 1,221 are `identical` or `behind`. |
| `python3 scripts/planning_census.py count` run at the released commit over the before window and over the after window prints one summary line each, opening with the script's `TAG` constant, the one DRE-9681 declares in `config/proof-reach.json`. The record quotes both lines whole. It gives `T0` in PT with DRE-9683's pull request and merge commit, and `T1` in PT with the run it was read from and DRE-9685's merge time in PT beside it. It then sets out, side by side: first-critic send-back rate, second-critic send-back rate, child build fix-round rate, cost per planned epic, planner models, and the `unresolved` and `uncosted` counts. That table opens under the heading `## Before and after, for DRE-9620`, the place the epic's second criterion reads. | Met. Both runs exited 0 and printed one line each, opening `planning-census:`, the constant `config/proof-reach.json` declares. Both lines, T0, T1 and the side-by-side table are under `## Before and after, for DRE-9620`. |
| The record's `## Identities` section shows the `linear requests` fields of the two census summary lines and the run's own Linear requests, summed inside the run's Linear request cap. | Not met. history: the before window closed 2026-12-07 09:46:11 PT and the after window closed 2026-12-21 15:38:30 PT — reading the two closed windows costs `linear requests 9` and `linear requests 30`, 39 of the cap of 40, and the first run's own 11 bring the total to 50. The fields and the sum are shown in `## Identities`, but the sum is over the cap. A re-run of the census reads the same two windows and owes its card six writes, so it would reach at least 45 and pass the cap again. |

## The instructions, before and after

| | Before, `74ee2b8` | After, `f86be23` |
| -- | -- | -- |
| Brief words | 9732 | 7154 |
| Prompt words | 1424 | 751 |
| Repeated runs | 60 | 0 |

The brief's words leave out its classification section, which the script does not count as the planner's.

## The one rule still stated more than once

The escalation-choices paragraph, from `Then write the choices as JSON` to `is parked for the operator, not put to the CEO.`, is still stated in three places:

1. the brief, `briefs/planner.md`;
2. the `Roll-up route — split into child epics` prompt and its `— on the next rung` twin;
3. the `One-off revision — the planner answers the critic` prompt.

`tests/test_escalation_choices.py` holds them to one wording on purpose, so a change to the rule reaches every route that asks the CEO a question. `planner_rules_once.py` reads the brief, the `Plan epic` prompt and the standards, and no other prompt. So `repeated runs 0` means each rule is stated once across the brief, the `Plan epic` prompt and the standards only.

## Where the 16 stories are told now

| Story | Told in | `briefs/planner.md` line | The line |
| -- | -- | -- | -- |
| DRE-3164 | `standards/card-quality.md` | 35 | `` worked example (DRE-3164) are in `standards/card-quality.md`, `When a plan is `` |
| DRE-2837 and DRE-2838 | `standards/card-quality.md` | 235, 236 | `` `standards/card-quality.md`, `When a card is too big for one run`, tell 6 `` / `` (DRE-2837 and DRE-2838). `` |
| DRE-608 | ADR, `## DRE-608 — two sub-issues invented two names for one string` | 259 | `` fails (adr-planner-brief-incidents.md, DRE-608). `` |
| DRE-1572 | ADR, `## DRE-1572 — a card mandated a name that had already shipped` | 269, 270 | `` execute and loops until it is blocked (adr-planner-brief-incidents.md, `` / `` DRE-1572). `` |
| DRE-1537 | ADR, `## DRE-1537 — a prose dependency left an epic looking almost done` | 198 | `` while it is stalled (adr-planner-brief-incidents.md, DRE-1537). A blocker `` |
| DRE-1277 | ADR, `## DRE-1277 — five sibling cards edited one gallery index` | 211 | `` (adr-planner-brief-incidents.md, DRE-1277), or, for a file that must stay `` |
| DRE-1442 | ADR, `## DRE-1442 — parallel cards each wrote the shared config their own way` | 215 | `` it on that card (adr-planner-brief-incidents.md, DRE-1442). Serializing is `` |
| DRE-3278 | ADR, `## DRE-3278 — the brief carried a retired rule for two months` | 275 | `` (adr-planner-brief-incidents.md, DRE-3278); the label rule is in `` |
| DRE-1477 | ADR, `## DRE-1477 — UI was built from text alone` | 304 | `` (adr-planner-brief-incidents.md, DRE-1477). Non-UI cards omit it, and its `` |
| DeltaSolv gap audit, 2026-07-13 | ADR, `## DeltaSolv gap audit, 2026-07-13 — an epic closed with screens never carded` | 312, 313 | `` every inventory row, one to one (DRE-8612)` (adr-planner-brief-incidents.md, `` / `` DeltaSolv gap audit, 2026-07-13). `` |
| DRE-7711 | ADR, `## DRE-7711 — six sandbox tasks waited on a person` | 494 | `` press the run makes is the cost (adr-planner-brief-incidents.md, DRE-7711). `` |
| DRE-6597 | ADR, `## DRE-6597 — a bare log filter read nothing that was there` | 528 | `` where the phrase is present (adr-planner-brief-incidents.md, DRE-6597). `` |
| DRE-3039 | ADR, `## DRE-3039 — the check computed a proof's verdict and stamped nothing` | 447 | `` siblings (adr-planner-brief-incidents.md, DRE-3039). The `Plan epic` prompt's `` |
| DRE-6603 | `standards/card-quality.md` | 533 | `` `standards/card-quality.md`, in the section its DRE-6603 heading opens. `` |
| DRE-7600 | ADR, `## DRE-7600 — a plan approved for a held repo` | 605 | `` with nothing built (adr-planner-brief-incidents.md, DRE-7600). `` |
| DRE-5564 | ADR, `## DRE-5564 — a planner ended its turn on background helpers` | 803 | `` prompts that do not state it (adr-planner-brief-incidents.md, DRE-5564). `` |

The ADR is `architecture/decisions/adr-planner-brief-incidents.md`.

## Added lines that could ask for less thinking

The words were matched anywhere, inside longer words too.

| Where | Added line | Asks the model to think less? |
| -- | -- | -- |
| Brief, line 59 | `` - **Shape is not size.** `size:XS` through `size:XL` mean EFFORT; the shape is `` | No. It says what the size labels mean. |
| Brief, line 387 | `` so the child is never label-less. The `initiative:<x>` label does not gate `` | No. It is about labels. |
| Brief, line 592 | `body (DRE-5800). Keep the split itself short — what the observation is, and` | No. It limits how much a roll-up's split document says, because the detail belongs in each child's own plan. |
| Brief, line 711 | `` escalate by exception (DRE-1655)`. So spend the effort before the first `` | No. It asks for effort earlier. |
| Prompt, `plan.yml` line 2500 | `needs no epic — is created PARENTLESS, with every label taken` | No. It is about a card with no parent. |
| Prompt, `plan.yml` line 2507 | `epic's decomposition — a parentless card never promotes with` | No. Same. |

## How T1 was found

T1 is the earliest `Agent Plan` run that called `plan.yml` at `refs/tags/stable` on a sha carrying DRE-9685.

- Run 47946325974 in `dreadnought-foundry/agent-bureau`, job `call / bureau-card: DRE-9778`, created **2026-12-07 15:38:30 PT**. Entry: `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "a52a6f969c1984b3e2ebdf4c8003f4cce2774112"}`. Compare `status`: `identical`.

The latest run in each repo searched, created at or after DRE-9685's merge (2026-12-07 15:02:34 PT) and before T1:

| Repo | Latest such run | `referenced_workflows` entry | Compare `status` |
| -- | -- | -- | -- |
| agent-bureau | 47944249736, 2026-12-07 15:25:39 PT | `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "80dc9beadda74855332cd5de242751057c3445ad"}` | `ahead` |
| bureau-pipeline | 47945064340, 2026-12-07 15:30:46 PT | `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@main", "ref": "refs/heads/main", "sha": "a52a6f969c1984b3e2ebdf4c8003f4cce2774112"}` | `identical` |
| agent-bureau-demo, bridge, drydock, foundry, helm, onboard-sandbox-7, portico, quartermaster, test-sandbox-trial | no such run | — | — |

Seen, for row 6: run 47945064340 in bureau-pipeline, created before T1, called plan.yml at refs/heads/main and its compare status is identical. agent-bureau had eight runs in that stretch, and none carried DRE-9685. `EveryBite/atlas` and `DeltaSolv/deltasolv` answered `404` to the read token, so neither the census nor this search could list their runs.

## The after window's runs

The earliest run the census counted in each repo. A run is counted when it names an epic planned in the window, or names no card at all.

| Repo | Runs counted | Earliest | Created | `referenced_workflows` entry | Compare `status` |
| -- | -- | -- | -- | -- | -- |
| agent-bureau | 322 | 47946696197 | 2026-12-07 15:40:52 PT | `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "a52a6f969c1984b3e2ebdf4c8003f4cce2774112"}` | `identical` |
| agent-bureau-demo | 20 | 48188884566 | 2026-12-08 15:40:13 PT | `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "3cbf17bee87c6bc0403edc4f970fed8cc77cddad"}` | `behind` |
| bureau-pipeline | 217 | 47997067257 | 2026-12-07 21:47:57 PT | `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@main", "ref": "refs/heads/main", "sha": "036916d61ed829ea0d65edcc4e0ee1810f61ce61"}` | `behind` |
| foundry | 124 | 48911566881 | 2026-12-11 17:15:23 PT | `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "a7dbbf9b6126ef4f3ce907b9ca35c19671eb2d26"}` | `behind` |
| helm | 21 | 50834199858 | 2026-12-21 07:28:15 PT | `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "056af10ea2d2f767d9f6f5805c342340029c84d9"}` | `behind` |
| quartermaster | 14 | 50165634368 | 2026-12-17 13:48:05 PT | `{"path": "dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@stable", "ref": "refs/tags/stable", "sha": "7da006d29b23c59a14267273988d002e097e0378"}` | `behind` |

## Before and after, for DRE-9620

| | Before: 30 days, 2026-11-07 09:46:11 PT to 2026-12-07 09:46:11 PT | After: 14 days, 2026-12-07 15:38:30 PT to 2026-12-21 15:38:30 PT |
| -- | -- | -- |
| Epics planned | 30 | 121 |
| First-critic send-back rate | 0.355 (22 of 62) | 0.354 (101 of 285) |
| Second-critic send-back rate | 0.705 (67 of 95) | 0.699 (272 of 389) |
| Child build fix-round rate | 0.708 (80 of 113) | 0.659 (273 of 414) |
| Children not merged | 41 | 231 |
| Cost per planned epic | $32.17 | $28.97 |
| Epics that cost is averaged over (costed epics) | 22 | 93 |
| Planner models | claude-fable-5-1, claude-opus-5-5 | claude-fable-5-2, claude-opus-5-5 |
| `unresolved` children | 0 | 0 |
| `uncosted` plan runs | 32 of 140 | 240 of 718 |

The before window's children have had longer to merge, so its `children not merged` count and its fix-round rate are the more settled of the two.

- **T0** is 2026-12-07 09:46:11 PT, when DRE-9683 merged: pull request #1618, merge commit `bba293cc4ecb5b55a6acf0d7c1e8f0a61af9de0c`.
- **T1** is 2026-12-07 15:38:30 PT, read from agent-bureau run 47946325974. DRE-9685 merged at 2026-12-07 15:02:34 PT: pull request #1629, merge commit `a52a6f969c1984b3e2ebdf4c8003f4cce2774112`.

The two summary lines, whole:

```
planning-census: window 2026-11-07T17:46:11Z..2026-12-07T17:46:11Z · epics planned 30 · first critic rounds 62 send-backs 22 rate 0.355 · second critic rounds 95 send-backs 67 rate 0.705 · child build PRs merged 113 with a fix round 80 rate 0.708 · children not merged 41 · children unresolved 0 · plan runs 140 costed 108 · costed epics 22 · cost per planned epic $32.17 · planner models claude-fable-5-1,claude-opus-5-5 · linear requests 9 · github requests 670
planning-census: window 2026-12-07T23:38:30Z..2026-12-21T23:38:30Z · epics planned 121 · first critic rounds 285 send-backs 101 rate 0.354 · second critic rounds 389 send-backs 272 rate 0.699 · child build PRs merged 414 with a fix round 273 rate 0.659 · children not merged 231 · children unresolved 0 · plan runs 718 costed 478 · costed epics 93 · cost per planned epic $28.97 · planner models claude-fable-5-2,claude-opus-5-5 · linear requests 30 · github requests 2643
```

How to read them:

- **The windows differ in length**, 30 days and 14, as the card sets them. Compare the rates and the cost per epic, not the counts.
- **The planner's models changed too.** `claude-fable-5-1` is in the before window only and `claude-fable-5-2` in the after window only. The census does not separate that from the shorter instructions.
- **The cost covers part of the epics**, 22 of 30 before and 93 of 121 after. Of the uncosted runs, 28 of 32 before and 219 of 240 after had logs that print no cost. The others name no card, or an earlier attempt's log is gone.
- **Two repos are not in the run and cost figures.** `EveryBite/atlas` and `DeltaSolv/deltasolv` are outside the read token's reach.
