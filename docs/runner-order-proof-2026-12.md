# PROOF record — DRE-11061: PROOF: private repositories' shared jobs ask for our machines, RunsOn or Blacksmith, public ones run on GitHub's free runners, and nothing is set (epic DRE-10961)

**Status: FAIL.**

Eight rows are met. Two are `Not met. wording-only:`. In each of those two the mechanism was seen working and only the card's wording differs, so they wait for the record's critic. The epic's KPI is zero private repositories asking for GitHub's runners on their shared sweep, against a measured baseline of seven in the 24 hours before the change merged.

## How this was recorded

- Proof run: Actions run 50370072096, attempt 1 — https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/50370072096 — dispatched as the card's first proof run.
- The reading: 2026-12-18 11:21:12 PT, when the compare in row 1 was read. Every window below is anchored on it, or on the merge of DRE-10979's pull request. None is anchored on a release tag.
- DRE-10979's pull request: bureau-pipeline #1815 (`agent/DRE-10979-runner-order`), merged 2026-12-16 11:16:29 PT, merge commit `4fa4fd74dcaa8cb0ce88bf6386a51cb9896ba9ba`.
- Release observed: bureau-pipeline's `stable` tag at `b7f0bc579be45db14cacc33e7de07a514e1038a9` (committed 2026-12-18 08:56:24 PT, "Merge pull request #1829").
- agent-bureau observed at its default branch `main`, commit `3dd94e3bbf23cca05a104021a4ea1b1d72129648` (committed 2026-12-18 11:17:17 PT).
- DRE-11060's pull request: agent-bureau #5158 (`agent/DRE-11060-scaffold-runner-contract`), merged 2026-12-16 09:56:18 PT.
- The contract's LIGHT and HEAVY expressions and label lists were taken from the `## Contract` section of DRE-10979, which DRE-11060 and DRE-10976 carry word for word. The two expressions are compared byte for byte, as written in the card's fenced blocks.
- Windows (all PT):
  - 24 hours before the reading: 2026-12-17 11:21:12 to 2026-12-18 11:21:12.
  - 72 hours before the reading: 2026-12-15 11:21:12 to 2026-12-18 11:21:12.
  - Since the merge: 2026-12-16 11:16:29 to 2026-12-18 11:21:12.
  - The KPI baseline, the 24 hours before the merge: 2026-12-15 11:16:29 to 2026-12-16 11:16:29.
- How jobs were read: runs listed with `gh api repos/<repo>/actions/workflows/<file>/runs?created=<window>` (or `actions/runs?created=…` for row 7, in 6-hour slices), then `gh api repos/<repo>/actions/runs/<id>/jobs?filter=all`, so re-run attempts are included. For rows 5 and 8 the runs were listed from one hour before the window opens, and a job was kept when its `started_at` falls in the window, or its run's `created_at` when the job had not started.
- proof local run: none — PROOF_LOCAL_STATUS was `none` and the card has no `Local screen:` row.
- Times are Pacific Standard Time (UTC−8).

## Identities

- **GitHub, observed: `GH_READ_TOKEN`.** `proof identity: github read — app agent-bureau-bot-2, owner dreadnought-foundry, permissions contents:read actions:read pull-requests:read metadata:read (variables:read not granted to this installation)`. Every GitHub reading in this record was made as this token: the compare, contents, repositories, pulls, Actions runs and Actions jobs APIs, all in dreadnought-foundry. No repository outside dreadnought-foundry was read.
  - The one refused write: `GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-50370072096 -f sha=46fe680ec731384768392e3b9fb6a879bcd6d04c`. GitHub answered `{"message":"Resource not accessible by integration","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"403"}` (`gh: Resource not accessible by integration (HTTP 403)`). No ref was created.
- **GitHub, written: `GH_TOKEN`.** Used only to push the branch `agent/DRE-11061-proof-record`. It was not used to observe anything, and not for a pull request.
- **Linear: `LINEAR_API_KEY`.** Used for the heartbeats, the actor marker, and these reads: the descriptions of DRE-10979, DRE-11060 and DRE-10976 (the contract), this card's comments, and this card's parent. linear requests: 11 of 40 (eleven of forty), counted from the `linear-calls:` lines of my own invocations: five heartbeats, the actor marker, three reads of this card and its parent, and the name guard run twice (once by hand, once at the push). The three contract descriptions and the comment read were served by the read door and printed no `linear-calls:` line.
- **aws: none** — `proof identity: aws — none, PROOF_ROLE_ARN not provided`. No criterion needs it.
- **Console proof-reader:** not used. The card has no `Sandbox press:` row, so no press was made and no id was created.
- **Hosted sign-in:** none made. No scratch state was created.

## Criteria

| Criterion | Result |
| -- | -- |
| The change is on the channel: the compare of DRE-10979's merge commit with bureau-pipeline's `stable` tag, read through the compare API as the proof-reader identity at the reading, is `ahead` or `identical`. The record quotes the merge commit, the status and the reading's time in PT. | Met. `gh api repos/dreadnought-foundry/bureau-pipeline/compare/4fa4fd74dcaa8cb0ce88bf6386a51cb9896ba9ba...stable` as `agent-bureau-bot-2`, read 2026-12-18 11:21:12 PT, answered `"status":"ahead"`, `ahead_by` 47, `behind_by` 0, `merge_base_commit` `4fa4fd74dcaa8cb0ce88bf6386a51cb9896ba9ba`. That merge commit is #1815's (DRE-10979), merged 2026-12-16 11:16:29 PT. `stable` points at `b7f0bc579be45db14cacc33e7de07a514e1038a9`. |
| The shared workflows at `stable`: every `runs-on` value in the files under bureau-pipeline's `.github/workflows/` at the `stable` tag, read through the contents API as the proof-reader identity, is byte for byte the LIGHT or HEAVY expression of the contract, so none reads a per-repository setting. The record names the commit, the number of files and lines read, and the number of each class. | Not met. wording-only: seen “vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=2cpu-linux-arm64/spot=false"]'” and “vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-4vcpu-ubuntu-2404"]' \|\| needs.chip.outputs.arch == 'x64' && '["runs-on/runner=4cpu-linux-x64/spot=false"]'” — differs: 4 of the 99 `runs-on` values are not byte for byte LIGHT or HEAVY, because cards that shipped after DRE-10979 changed them. None of the 4 reads a per-repository setting. The read: `gh api repos/dreadnought-foundry/bureau-pipeline/contents/.github/workflows?ref=stable` and each file with `?ref=stable` (raw), at commit `b7f0bc579be45db14cacc33e7de07a514e1038a9`. It covered 57 files and 39,358 lines; 44 of the files hold a runner line, with 99 `runs-on` values in all. 76 are LIGHT byte for byte, 19 are HEAVY byte for byte, and 4 are neither. The 4: (1) `plan.yml:98` (`plan`) and (2) `medic.yml:1347` (`diagnose`) are LIGHT with RunsOn's light list asked as `["runs-on/runner=2cpu-linux-arm64/spot=false"]`, added by DRE-11189 (commit `cf9aca8c`, "the planner and the medic's diagnosis run on on-demand RunsOn machines"). (3) `infra-deploy.yml:176` (`deploy`) and (4) `release-train.yml:531` (`release`) are HEAVY with RunsOn's and Blacksmith's Intel lists (`["runs-on/runner=4cpu-linux-x64/spot=false"]`, `["blacksmith-4vcpu-ubuntu-2404"]`), plus an x64 branch on `needs.chip.outputs.arch` or `matrix.arch`. Those were added by DRE-11233 (`232ce5a0`) and DRE-11236 (`bf2f2fe2`), so a release can build on Intel. All 4 keep the contract's public test first and fall back last to our machines' list (`["self-hosted","bureau-light"]` or `["self-hosted","bureau-heavy"]`). No `runs-on` value at `stable` names a `vars.` setting other than `vars.BUREAU_RUNNER_SWITCH`, and no file names `vars.…RUNS_ON`. The only `RUNS_ON` names are the column env lines `CI_RUNS_ON`, `SHORT_RUNS_ON` and `LONG_RUNS_ON` in `medic.yml`, `reconcile.yml` and `channel-watch.yml`. |
| The tests ran: among bureau-pipeline's `Pipeline Tests` runs on `main` for DRE-10979's merge commit, read from the Actions API as the proof-reader identity, one concluded `success`, and `tests/test_runner_order.py` exists at that commit, read through the contents API. The record quotes the run's id, its conclusion and the test file's blob sha. | Met. `gh api "repos/dreadnought-foundry/bureau-pipeline/actions/runs?head_sha=4fa4fd74dcaa8cb0ce88bf6386a51cb9896ba9ba"`, filtered to name `Pipeline Tests`, returned one run: 49882289075, event `push`, branch `main`, `.github/workflows/tests.yml`, conclusion `success`, started 2026-12-16 11:16:33 PT. `gh api "repos/dreadnought-foundry/bureau-pipeline/contents/tests/test_runner_order.py?ref=4fa4fd74dcaa8cb0ce88bf6386a51cb9896ba9ba"` returned the file, blob sha `04e8a55424c79c912af8f14ec9bbda6ed9df3309`, size 26758. |
| Public repository: among the jobs started in the 24 hours before the reading, read from the Actions jobs API as the proof-reader identity, at least one job of a bureau-pipeline `Sweep Clock` run with event `schedule`, one of a bureau-pipeline `Pipeline Tests` run with event `pull_request`, and one of a `dreadnought-foundry/bureau-harness` run of `.github/workflows/reconcile.yml` with event `schedule` each has `labels` equal to `["ubuntu-latest"]` and a `runner_name` that opens `GitHub Actions`. The two scheduled runs are the timed case, whose event carries no visibility. The record quotes each run's id, repository, event, job name, labels, runner name and start time in PT. | Met. Three jobs, one per case: (1) run 50369675322, dreadnought-foundry/bureau-pipeline, `Sweep Clock`, event `schedule`, job `Tick dreadnought-foundry`, labels `["ubuntu-latest"]`, runner `GitHub Actions 1000387814`, started 2026-12-18 11:17:37 PT. (2) Run 50366555404, dreadnought-foundry/bureau-pipeline, `Pipeline Tests`, event `pull_request`, job `linear reads check`, labels `["ubuntu-latest"]`, runner `GitHub Actions 1000387754`, started 2026-12-18 11:00:25 PT. (3) Run 50369462631, dreadnought-foundry/bureau-harness, `.github/workflows/reconcile.yml`, event `schedule`, job `call / sweep`, labels `["ubuntu-latest"]`, runner `GitHub Actions 1000387807`, started 2026-12-18 11:16:16 PT. The newest three runs of each case were read. All 61 of their jobs carry `["ubuntu-latest"]`, and every one that got a runner has one named `GitHub Actions …`. |
| Private repository, light class: among the jobs of runs of `.github/workflows/reconcile.yml` started in the 24 hours before the reading in at least two of agent-bureau, portico, foundry and drydock, read from the Actions jobs API as the proof-reader identity, every job whose `conclusion` is not `skipped` has `labels` equal to one of the three light label lists of the contract, and none has a `runner_name` that opens `GitHub Actions`. The record quotes, per repository, each run's id and event and each job's conclusion, labels, runner name and start time in PT, and how many skipped jobs it left out. | Met. All four repositories were read, not just two. In each one, every job not `skipped` has `["self-hosted","bureau-light"]` or `["runs-on/runner=2cpu-linux-arm64"]`, and none has a runner named `GitHub Actions…`. agent-bureau: 254 jobs, 229 quoted, 25 skipped left out, 0 outside the light lists. portico: 205 jobs, 202 quoted, 3 skipped left out, 0 outside. foundry: 242 jobs, 222 quoted, 20 skipped left out, 0 outside. drydock: 202 jobs, 202 quoted, 0 skipped, 0 outside. Every job is quoted, with its run's id and event, under "Appendix A" below. Jobs with no conclusion yet (in progress or queued) are counted as not skipped. |
| Private repository, heavy class: among agent-bureau's runs of `.github/workflows/agent-task.yml` started in the 72 hours before the reading, read from the Actions jobs API as the proof-reader identity, at least one job whose name ends in `execute` has `labels` equal to one of the three heavy label lists of the contract and a `runner_name` that does not open `GitHub Actions`. The record quotes the run's id, the job's labels, runner name and start time in PT. | Not met. wording-only: seen “call / bureau-card: DRE-11423” — differs: the Actions jobs API names agent-task.yml's one job, `execute`, by the card it builds. That comes from the job's own `name: "bureau-card: ${{ github.event.client_payload.identifier }}"` behind the caller's `call /`, so none of the 61 jobs of the 58 runs read in the window has a name ending in `execute`. The `execute` job itself was seen on the heavy class. Run 50367741167, job `call / bureau-card: DRE-11423`, labels `["runs-on/runner=4cpu-linux-arm64/spot=false"]`, runner `runs-on--i-0b3abc3ba0992b602--a1768896-7`, started 2026-12-18 11:07:02 PT, conclusion `success`. Another on our machines: run 50357591246, labels `["self-hosted","bureau-heavy"]`, runner `bureau-studio-h32L3CPDkaSO1`, started 2026-12-18 10:12:42 PT. Since the merge, all 34 jobs carry `["self-hosted","bureau-heavy"]` or `["runs-on/runner=4cpu-linux-arm64/spot=false"]`, and none ran on a `GitHub Actions` runner. The 27 jobs before the merge carry the old `runs-on/runner=2cpu-linux-arm64/family=m9g/…` list. Read: `gh api "repos/dreadnought-foundry/agent-bureau/actions/workflows/agent-task.yml/runs?created=2026-12-15T19:21:12Z..2026-12-18T19:21:12Z"`, then each run's jobs. agent-task.yml at `stable` holds one job, `execute`. |
| Private repository, the jobs moved to the heavy class: among the runs in agent-bureau, portico, foundry and drydock started since the merge of DRE-10979's pull request whose `referenced_workflows`, read from the Actions runs API as the proof-reader identity, name bureau-pipeline's `.github/workflows/verify.yml`, `proof-task.yml`, `red-main-repair.yml`, `release-train.yml` or `infra-deploy.yml`, at least one job read from the Actions jobs API whose `conclusion` is not `skipped` has `labels` equal to one of the three heavy label lists of the contract and a `runner_name` that does not open `GitHub Actions`. These are the files whose jobs DRE-10979 moves from the long lane to HEAVY because they run a product's app, its checks or its build. The record quotes the repository, the run's id, the workflow it references, the job's name, labels, runner name and start time in PT. | Met. Example: dreadnought-foundry/foundry, run 50368396739, references `dreadnought-foundry/bureau-pipeline/.github/workflows/release-train.yml@stable`, job `call / Release keel`, conclusion `success`, labels `["self-hosted","bureau-heavy"]`, runner `bureau-studio-WYSTNqwHBNGzi`, started 2026-12-18 11:11:38 PT. More, for `verify.yml`, `proof-task.yml` and `release-train.yml` in agent-bureau, foundry and portico, are in "Appendix B" below. Since the merge, jobs not `skipped` with a heavy list and a runner not named `GitHub Actions`: agent-bureau 114 of 254, foundry 6 of 68, portico 3 of 20, drydock 0 of 4 (drydock's 4 are release-train's LIGHT `Plan the surfaces` jobs). No job in the four repositories carries a `ubuntu-`, `windows-` or `macos-` label. Runs matched by `referenced_workflows`: agent-bureau 370, foundry 97, portico 22, drydock 4. One agent-bureau slice, 2026-12-18 05:16 to 11:16 PT, held 1,206 runs and was read to its first 1,000. |
| No shared sweep asks for GitHub's runners: for every repository of `config/repo-map.json` under `dreadnought-foundry/` whose `visibility`, read from the repositories API as the proof-reader identity, is `private`, the jobs of its runs of `.github/workflows/reconcile.yml` started in the 24 hours before the reading are read from the Actions jobs API, whatever each job's conclusion, since a job GitHub refused still carries the labels it asked for. The record lists each repository with its visibility, the number of jobs read and the number whose labels hold a label opening `ubuntu-`, `windows-` or `macos-`; a repository with no run in the window is listed with zero jobs read. It ends with the epic's KPI: the number of these repositories with at least one such job, which is zero. Beside it the record takes the same reading over the 24 hours before the merge of DRE-10979's pull request and states that count as the KPI's measured baseline. | Met. `config/repo-map.json` (main, identical at `stable`) lists 15 repositories under `dreadnought-foundry/`. `gh api repos/<repo>` read 14 as `"visibility":"private"`; `bureau-pipeline` reads `public` and is left out. All 3,116 reconcile jobs of those 14 repositories in the 24 hours before the reading were read, whatever their conclusion. 0 of them hold a `ubuntu-`, `windows-` or `macos-` label. The per-repository list is in "Appendix C" below. **KPI: 0 repositories with at least one such job.** Measured baseline over the 24 hours before the merge (2026-12-15 11:16:29 to 2026-12-16 11:16:29 PT): **7 repositories** — handover-sandbox 50, pause-sandbox 48, onboard-sandbox-6 48, deploy-trial 50, onboard-sandbox-7 48, deploy-trial-sandbox 50 and drydock 92 jobs with `["ubuntu-latest"]`. |
| The installed templates: in the workflow files under agent-bureau's `scaffold/` at its default branch, read through the contents API as the proof-reader identity at a commit the record names, every `runs-on` value is byte for byte the LIGHT or HEAVY expression of the contract, and no file names a variable whose name ends in `RUNS_ON`. The record quotes each file's runner values. | Met. At agent-bureau `main`, commit `3dd94e3bbf23cca05a104021a4ea1b1d72129648` (`gh api "repos/dreadnought-foundry/agent-bureau/git/trees/<sha>?recursive=1"`, then each file through `contents/<path>?ref=<sha>`), `scaffold/` holds 13 workflow files, all under `scaffold/customer-repo/.github/workflows/`. Two hold runner lines. `ci.yml:26` (job `check`) is HEAVY byte for byte, `ci.yml:113` (job `pipeline-guard`) is LIGHT byte for byte, and `deploy-rehearsal.yml:51` (job `rehearse`) is HEAVY byte for byte. The other 11 hold no `runs-on` line: `agent-fix.yml`, `agent-task.yml`, `deliver-rescue.yml`, `linear-sync.yml`, `medic.yml`, `merge-gate.yml`, `plan.yml`, `proof-task.yml`, `qa-review.yml`, `reconcile.yml` and `release-train.yml`. A case-insensitive search for `RUNS_ON` finds it in none of the 13. The three values are quoted in full in "Appendix D" below. |
| The Intel Docker job: the runner line of the Intel Docker build job in agent-bureau's own workflows, read through the contents API as the proof-reader identity at the same commit, is the line DRE-11060's pull request quotes, and among that job's runs on agent-bureau's default branch started since that pull request merged, read from the Actions jobs API, the newest has a label opening `runs-on`. If the job has not run since then, the record says so in those words and quotes the line alone. The record quotes the line, the run's id, the job's labels and runner name. | Met. The job is `release` (`Build & Push → ECR`) in `.github/workflows/console-release.yml` at `3dd94e3bbf23cca05a104021a4ea1b1d72129648`. Its 7-line `runs-on: >-` value matches, line for line, the block agent-bureau #5158 (DRE-11060) quotes under "The Intel Docker build job's runner line, pinned as it stands on `main`". The line is quoted in "Appendix D". `gh api "repos/dreadnought-foundry/agent-bureau/actions/workflows/console-release.yml/runs?branch=main&created=>=2026-12-16T17:56:18Z"` lists 20 runs since the merge. The newest is run 50366747185 (event `push`, `main`, head `512984ea`, conclusion `success`), whose job `Build & Push → ECR` has labels `["runs-on/runner=2cpu-linux-x64/spot=false"]` and runner `runs-on--i-0c0396dd4dcc53b64--1d875ea8-a`, started 2026-12-18 11:01:36 PT. The two runs before it carry the same list. |

## The contract compared against

LIGHT, as DRE-10979 writes it:

```
${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=2cpu-linux-arm64"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-2vcpu-ubuntu-2404-arm"]' || '["self-hosted","bureau-light"]') }}
```

HEAVY, as DRE-10979 writes it:

```
${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=4cpu-linux-arm64/spot=false"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-4vcpu-ubuntu-2404-arm"]' || '["self-hosted","bureau-heavy"]') }}
```

The light lists: `["self-hosted","bureau-light"]`, `["runs-on/runner=2cpu-linux-arm64"]`, `["blacksmith-2vcpu-ubuntu-2404-arm"]`. The heavy lists: `["self-hosted","bureau-heavy"]`, `["runs-on/runner=4cpu-linux-arm64/spot=false"]`, `["blacksmith-4vcpu-ubuntu-2404-arm"]`.

## Appendix A — row 5, every reconcile job not skipped in the 24 hours before the reading

### dreadnought-foundry/agent-bureau — 229 jobs quoted, 25 skipped jobs left out

| run | job id | event | job | conclusion | labels | runner name | started |
| -- | -- | -- | -- | -- | -- | -- | -- |
| 50139097109 | 154606466002 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-PTAFf7iCdTqkD | 2026-12-17 11:31:35 PT |
| 50139097109 | 154606466345 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-studio-light-MPZY47btbkYS5 | 2026-12-17 11:31:35 PT |
| 50139097109 | 154613637262 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-PTAFf7iCdTqkD | 2026-12-17 11:31:35 PT |
| 50139097109 | 154613634901 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0c5f2941b2db9838f--e88b085f-7 | 2026-12-17 11:42:11 PT |
| 50142037091 | 154616657945 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05c99fc8bdd91d386--63a02aed-a | 2026-12-17 11:46:34 PT |
| 50142037091 | 154616658408 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0473029f02076c92f--af44e21d-7 | 2026-12-17 11:49:53 PT |
| 50145207462 | 154627877379 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-r5CeGS2Q81V5e | 2026-12-17 12:02:31 PT |
| 50145207462 | 154627878099 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-HB3JOaSzAKLug | 2026-12-17 12:02:31 PT |
| 50148007770 | 154637758842 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-tKrzyIrnsh1kT | 2026-12-17 12:16:33 PT |
| 50148007770 | 154637759430 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-c7CuBWzQxSOrR | 2026-12-17 12:16:33 PT |
| 50150938294 | 154648129568 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-MECwfjxdHzvtG | 2026-12-17 12:31:38 PT |
| 50150938294 | 154648129867 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-mini-light-zRoSX1pJaKqHi | 2026-12-17 12:31:38 PT |
| 50153784393 | 154658122388 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Pf54W7wfcFP7D | 2026-12-17 12:46:21 PT |
| 50153784393 | 154658123003 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-6GvINa5dhwkXS | 2026-12-17 12:46:21 PT |
| 50156901550 | 154669119605 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-wg0aTTCFirKvU | 2026-12-17 13:02:37 PT |
| 50156901550 | 154669120145 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-EvJDP25xjKSGf | 2026-12-17 13:02:37 PT |
| 50159575273 | 154678523197 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-J2fUIop3Wynfy | 2026-12-17 13:16:18 PT |
| 50159575273 | 154678523876 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-R8MP4UeNgPeFW | 2026-12-17 13:16:18 PT |
| 50162486660 | 154688912283 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-BjysBbyW6rXtP | 2026-12-17 13:32:32 PT |
| 50162486660 | 154688912889 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-yhmMhxiKC2A6a | 2026-12-17 13:32:52 PT |
| 50165362812 | 154698998378 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e458ee21b78e0493--758eed14-9 | 2026-12-17 13:46:56 PT |
| 50165362812 | 154698999151 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07e6f054f9f722d6a--94c9e720-c | 2026-12-17 13:46:56 PT |
| 50168287870 | 154709232296 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Zv1vnAnonoeQn | 2026-12-17 14:02:23 PT |
| 50168287870 | 154709232771 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-mayRgPpiwCz9C | 2026-12-17 14:06:39 PT |
| 50170944127 | 154718499533 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0dc95c461ab2a3040--b7c10d76-d | 2026-12-17 14:16:48 PT |
| 50170944127 | 154718498851 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01fb00152b70ac761--f45f6697-d | 2026-12-17 14:18:29 PT |
| 50173650120 | 154727982679 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-HksuYBlG8VcfG | 2026-12-17 14:31:34 PT |
| 50173650120 | 154727983151 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-QwgVU7IxkYIoq | 2026-12-17 14:31:59 PT |
| 50176309631 | 154737227857 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0078718c0cfa32a3c--58cb56d8-e | 2026-12-17 14:46:53 PT |
| 50176309631 | 154737228292 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08cf084b65db6f258--4afa9b5a-d | 2026-12-17 14:47:17 PT |
| 50177917413 | 154742848000 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05c712ba59c66b048--e81db49f-e | 2026-12-17 14:56:14 PT |
| 50178986503 | 154746583877 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-mp7RVUJzlrlhd | 2026-12-17 15:02:15 PT |
| 50178986503 | 154746584629 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-43f5gimxEjLVq | 2026-12-17 15:02:15 PT |
| 50181395089 | 154754929260 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-PUk2jEM25E4Z1 | 2026-12-17 15:18:18 PT |
| 50181395089 | 154754929732 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-rkV4vudr952UI | 2026-12-17 15:19:53 PT |
| 50183761201 | 154763125353 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a093c244ef65db54--e50f264c-2 | 2026-12-17 15:31:27 PT |
| 50183761201 | 154763125777 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ff23684a59b8b133--7d8cb86e-9 | 2026-12-17 15:31:31 PT |
| 50186175026 | 154771363058 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | — | 2026-12-17 15:46:11 PT |
| 50186175026 | 154771362590 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-FPPcju5TedTWm | 2026-12-17 15:46:18 PT |
| 50186175026 | 154775432719 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-FPPcju5TedTWm | 2026-12-17 15:46:18 PT |
| 50186175026 | 154775430782 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-047264c89da91f9c8--5f9326eb-5 | 2026-12-17 15:54:22 PT |
| 50189264632 | 154782048225 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05bbe89bb3b5e3e44--c0b30526-b | 2026-12-17 16:06:55 PT |
| 50189264632 | 154782060416 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-005027f0279f423b1--365c0cde-7 | 2026-12-17 16:07:00 PT |
| 50193075271 | 154795085618 | repository_dispatch | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-093e20f6673e991d5--ad5ecc57-4 | 2026-12-17 16:31:55 PT |
| 50193075271 | 154795086049 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01b2ef90e5e4b5fbd--45b178d3-f | 2026-12-17 16:32:06 PT |
| 50193322372 | 154796003048 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d05233735d76b7f3--3450004a-a | 2026-12-17 16:33:28 PT |
| 50193322372 | 154795924906 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02a33c5c2a8348cdd--c2024eba-9 | 2026-12-17 16:40:33 PT |
| 50195498244 | 154803330151 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00b162837542fafe3--13423176-d | 2026-12-17 16:47:42 PT |
| 50195822796 | 154804458897 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0006f5a8c8be0f2d6--f8414cdb-4 | 2026-12-17 16:49:53 PT |
| 50195822796 | 154804459528 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05eb0ea9649adf141--1d8bdbe4-0 | 2026-12-17 16:49:53 PT |
| 50197725747 | 154810935053 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-MUeVa8pT2gwCB | 2026-12-17 17:02:39 PT |
| 50197725747 | 154810935471 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-MG9U4tlggQbOy | 2026-12-17 17:02:39 PT |
| 50200037328 | 154818796017 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-g4ZLYjPufzv3E | 2026-12-17 17:18:48 PT |
| 50200037328 | 154818796453 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-IJxmsU5PIXElI | 2026-12-17 17:18:48 PT |
| 50201943532 | 154825166720 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08147b930c48884bb--ff92a785-1 | 2026-12-17 17:32:37 PT |
| 50201943532 | 154825166237 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-085c67bd5bd614ead--9693a40d-3 | 2026-12-17 17:32:38 PT |
| 50203940948 | 154831721905 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-QrbRLm3xYuXvz | 2026-12-17 17:46:33 PT |
| 50203940948 | 154831722398 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-rWOisG2L7N7WP | 2026-12-17 17:46:33 PT |
| 50206179983 | 154839103219 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d8988aec39aada6c--568d8450-6 | 2026-12-17 18:03:19 PT |
| 50206179983 | 154839103796 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04d8b3d014c3e064c--0db293e9-f | 2026-12-17 18:03:27 PT |
| 50207906686 | 154844877285 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ttjz0MuFwvvSN | 2026-12-17 18:15:39 PT |
| 50208451955 | 154846704929 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ooubBwtg3LeME | 2026-12-17 18:19:35 PT |
| 50208451955 | 154846705435 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-lXreAhoEJFQkk | 2026-12-17 18:19:35 PT |
| 50210052340 | 154852040642 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-LKMGwYSooD8z0 | 2026-12-17 18:31:24 PT |
| 50210052340 | 154852040999 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Ab0kWr1GR2Ll8 | 2026-12-17 18:31:24 PT |
| 50211990357 | 154858519285 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-dV8y8RaahVbWv | 2026-12-17 18:46:26 PT |
| 50211990357 | 154858519602 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-uW6QxLZwcr60g | 2026-12-17 18:46:26 PT |
| 50214124907 | 154865553803 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-SUJEVkNQdZ9V2 | 2026-12-17 19:03:10 PT |
| 50214124907 | 154865554332 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-MeGmRGhkbCF0s | 2026-12-17 19:03:10 PT |
| 50216054644 | 154871930364 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-cBQUYAECe9zRh | 2026-12-17 19:17:59 PT |
| 50216054644 | 154871930625 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-fWgdAQbasbn6Y | 2026-12-17 19:17:59 PT |
| 50217829805 | 154877836556 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d35024713a554562--40a7f529-b | 2026-12-17 19:32:08 PT |
| 50217829805 | 154877836831 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-099a09efe817ad21a--f08badf2-9 | 2026-12-17 19:32:08 PT |
| 50219635960 | 154883764739 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-MlPH93nRItS1z | 2026-12-17 19:46:12 PT |
| 50219635960 | 154883765123 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-Ujj1JODDZ0vL6 | 2026-12-17 19:46:12 PT |
| 50221119726 | 154888660067 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Aa70rFMtSGhbO | 2026-12-17 19:58:28 PT |
| 50221284703 | 154889217402 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-Pl2Ny7GN0owLx | 2026-12-17 20:00:03 PT |
| 50221695374 | 154890522644 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-khRQz8Z4mvdHh | 2026-12-17 20:03:04 PT |
| 50221695374 | 154890522843 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-UuzLz3jOc6dSG | 2026-12-17 20:03:04 PT |
| 50223591291 | 154896693883 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-tGkjhRRUU3uhE | 2026-12-17 20:17:53 PT |
| 50223591291 | 154896694402 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-2Rh8YmN7wLrNn | 2026-12-17 20:17:53 PT |
| 50225138945 | 154901768250 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-zMAL9bZOliMzb | 2026-12-17 20:30:23 PT |
| 50225328054 | 154902368014 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-hwVW8NOc6r66V | 2026-12-17 20:31:48 PT |
| 50225328054 | 154902368395 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-jzRCIt5CZkrXA | 2026-12-17 20:31:50 PT |
| 50227158713 | 154908294746 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-073682f8d8e7b1aeb--24521c13-8 | 2026-12-17 20:46:48 PT |
| 50227158713 | 154908294994 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a5770cf1f29b178a--da42490d-8 | 2026-12-17 20:46:48 PT |
| 50229136213 | 154914719859 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01cb54fe9f1d82f3b--3a228873-f | 2026-12-17 21:02:55 PT |
| 50229136213 | 154914720228 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ce64dcaef8c3a062--f6747e6b-2 | 2026-12-17 21:02:56 PT |
| 50230174508 | 154918078573 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ZiG1WqV6Yuicr | 2026-12-17 21:11:50 PT |
| 50230950066 | 154920566412 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-QlIJZHLlzT4BK | 2026-12-17 21:16:25 PT |
| 50230950066 | 154920566867 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-o41BitMtO8G7d | 2026-12-17 21:16:25 PT |
| 50232890022 | 154926888331 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-019d0312f8aaa11f6--bdc262ba-b | 2026-12-17 21:31:53 PT |
| 50232890022 | 154926888662 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04fec484a9601593b--40287a93-1 | 2026-12-17 21:31:53 PT |
| 50234731445 | 154932877411 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-mZ7P9WAdK73i0 | 2026-12-17 21:46:08 PT |
| 50234731445 | 154932878209 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-CvEoatdcBtwtc | 2026-12-17 21:46:08 PT |
| 50237016004 | 154940326220 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-020248819600f54bd--9ee8c990-a | 2026-12-17 22:04:40 PT |
| 50237016004 | 154940326540 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0004cb28f517e1fe4--50013fdc-8 | 2026-12-17 22:04:41 PT |
| 50237351117 | 154941408491 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d0ed58820403be6a--3348088b-f | 2026-12-17 22:13:00 PT |
| 50239500398 | 154948419755 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-f6P9nxJznsIfX | 2026-12-17 22:22:52 PT |
| 50239500398 | 154948420013 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-Im6qNidPhJqmu | 2026-12-17 22:22:52 PT |
| 50241483991 | 154954883587 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RdYJsm1ZFnWGK | 2026-12-17 22:37:37 PT |
| 50241483991 | 154954883834 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-YmRQA0o0pfqnK | 2026-12-17 22:37:37 PT |
| 50242842749 | 154959312479 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XlXstgZwE8vyo | 2026-12-17 22:47:43 PT |
| 50242842749 | 154959311772 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-cSA2vNDmPrAKM | 2026-12-17 22:48:07 PT |
| 50244825259 | 154965831279 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02a3ecc46a10f7e4e--f37749e8-7 | 2026-12-17 23:03:04 PT |
| 50244825259 | 154965831860 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e9919f8939b4bd1e--c829945c-4 | 2026-12-17 23:03:10 PT |
| 50245125289 | 154966813158 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04cc774b3cc0ae15d--377b5906-2 | 2026-12-17 23:11:31 PT |
| 50246952248 | 154972771427 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-mini-light-JbXvlFIB16yBS | 2026-12-17 23:17:59 PT |
| 50246952248 | 154972771738 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ZsCRRNScNeuGQ | 2026-12-17 23:17:59 PT |
| 50248975593 | 154979420947 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-091287e26cfe5d123--8d84a695-9 | 2026-12-17 23:33:02 PT |
| 50248975593 | 154979421245 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d4fadce72e2034f1--5ee8a67a-5 | 2026-12-17 23:33:03 PT |
| 50250882982 | 154985677450 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-7GEuflSSGUmRY | 2026-12-17 23:46:26 PT |
| 50250882982 | 154985677695 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-BJprLNxusqtMO | 2026-12-17 23:46:26 PT |
| 50253198813 | 154993347720 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-MtU9cFr8IQsgt | 2026-12-18 00:03:00 PT |
| 50253198813 | 154993347828 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-M3tsDQWIZHcxW | 2026-12-18 00:03:00 PT |
| 50255650334 | 155001414355 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-studio-light-SauXcZ4PJRmUQ | 2026-12-18 00:19:05 PT |
| 50255650334 | 155001414738 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-3QHizKoyiZcbJ | 2026-12-18 00:19:05 PT |
| 50255650334 | 155005876998 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-3QHizKoyiZcbJ | 2026-12-18 00:19:05 PT |
| 50255650334 | 155005875279 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b76bc2e74ba7c162--997c0a9d-1 | 2026-12-18 00:27:58 PT |
| 50257580838 | 155007923961 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02113cdbbe1099e92--6c80329d-8 | 2026-12-18 00:31:55 PT |
| 50257580838 | 155007923575 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04e13baba651f6065--4b11de78-f | 2026-12-18 00:36:28 PT |
| 50259794649 | 155015318932 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-VfTE4sPYRfivM | 2026-12-18 00:46:17 PT |
| 50259794649 | 155015319293 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-IKNzokyXfiwTs | 2026-12-18 00:46:17 PT |
| 50262307344 | 155023721847 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-uFMMnCUcrkqAk | 2026-12-18 01:02:43 PT |
| 50262307344 | 155023722254 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-QmWDbkdFV024z | 2026-12-18 01:02:43 PT |
| 50264754482 | 155031887004 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-7hXMiuwNVj0Kx | 2026-12-18 01:17:41 PT |
| 50264754482 | 155031887440 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-y7ZGtz6Nbpk6O | 2026-12-18 01:17:41 PT |
| 50266985629 | 155039389287 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-mini-light-IFex6z2zYD7bN | 2026-12-18 01:31:31 PT |
| 50266985629 | 155039389680 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-f8kQDaMStS9Lr | 2026-12-18 01:31:31 PT |
| 50269388646 | 155047531902 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-FsOjyOSDn6m2G | 2026-12-18 01:46:20 PT |
| 50269388646 | 155047532481 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-i5lVJDuzAf4Pz | 2026-12-18 01:46:20 PT |
| 50269480367 | 155047849054 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-op5TLiik7UmRF | 2026-12-18 01:55:48 PT |
| 50272011551 | 155056489785 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b47c12eb6dc610a1--b9782c3b-8 | 2026-12-18 02:02:57 PT |
| 50272011551 | 155056490218 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d0a999d8174c30c5--8e8c37af-2 | 2026-12-18 02:02:57 PT |
| 50274310985 | 155064238916 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-NExIBi3eedJid | 2026-12-18 02:16:31 PT |
| 50274310985 | 155064239528 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ugZ5FMs8HxQ8A | 2026-12-18 02:16:31 PT |
| 50276751011 | 155072504627 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-dsptL7L0MZ5MQ | 2026-12-18 02:31:32 PT |
| 50276751011 | 155072505142 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-lr2UVzgSKorET | 2026-12-18 02:31:33 PT |
| 50279096088 | 155080478967 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07b57d8775910adb7--c60aa1f6-d | 2026-12-18 02:46:29 PT |
| 50279096088 | 155080479520 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-073cadb98faf69f04--aa8931eb-9 | 2026-12-18 02:46:29 PT |
| 50281689439 | 155089317845 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-DBNnrZbqkUcxc | 2026-12-18 03:02:32 PT |
| 50281689439 | 155089318436 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-GGaUsWErcScRn | 2026-12-18 03:02:32 PT |
| 50283901988 | 155096816906 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b01aae9a5fc6e87d--3a0325dc-e | 2026-12-18 03:16:26 PT |
| 50283901988 | 155096817260 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08af08871bd3edda8--275f51ae-9 | 2026-12-18 03:16:27 PT |
| 50286342293 | 155105148913 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-vgNNdu3SZnPtx | 2026-12-18 03:31:32 PT |
| 50286342293 | 155105149111 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-BaRCkO0JednPk | 2026-12-18 03:31:32 PT |
| 50288699060 | 155113076670 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-lZgD0qwKd5yML | 2026-12-18 03:46:33 PT |
| 50288699060 | 155113077196 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-ja0ih6aowkZjf | 2026-12-18 03:46:33 PT |
| 50291278088 | 155121762018 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-studio-light-TaIBOYfA37TL2 | 2026-12-18 04:03:15 PT |
| 50291278088 | 155121762596 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-dg2rruXsS8Hep | 2026-12-18 04:03:15 PT |
| 50291278088 | 155127490234 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-dg2rruXsS8Hep | 2026-12-18 04:03:15 PT |
| 50291278088 | 155127487604 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-527uPN0W7CiQm | 2026-12-18 04:15:26 PT |
| 50294057342 | 155131176357 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ltl1rT0Hln0Uy | 2026-12-18 04:20:36 PT |
| 50294057342 | 155131176059 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-zwBJBadKi2nIL | 2026-12-18 04:26:39 PT |
| 50296159324 | 155138319330 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f9d82ec0cf87a5ff--15a1990a-b | 2026-12-18 04:34:02 PT |
| 50296159324 | 155138319718 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0c492fda6c8adf8c6--7459dd66-b | 2026-12-18 04:36:28 PT |
| 50298215936 | 155145284210 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-YUvOMvtQEycy9 | 2026-12-18 04:46:31 PT |
| 50298215936 | 155145284776 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-fgRcyDMuMzK1v | 2026-12-18 04:46:31 PT |
| 50300788240 | 155153986048 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-6k5sM85PLrVV6 | 2026-12-18 05:02:32 PT |
| 50300788240 | 155153986491 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-FAFKoyVfJMHNx | 2026-12-18 05:02:32 PT |
| 50303046009 | 155161656485 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-CgcQ3lClNpeJU | 2026-12-18 05:16:00 PT |
| 50303046009 | 155161657055 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-CGdRodcFafoO1 | 2026-12-18 05:16:00 PT |
| 50305625524 | 155170510884 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-pCJhwinpAyTp8 | 2026-12-18 05:31:32 PT |
| 50305625524 | 155170511596 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-Tc3AyQunvHraO | 2026-12-18 05:31:32 PT |
| 50308137390 | 155179134310 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-vfcJBE54lK37t | 2026-12-18 05:46:25 PT |
| 50308137390 | 155179134782 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-LvcojxgMIiZyR | 2026-12-18 05:46:25 PT |
| 50310901744 | 155188596855 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-FYjKl5aNwgUNQ | 2026-12-18 06:02:34 PT |
| 50310901744 | 155188597399 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Zx8RCZ2PcZYjm | 2026-12-18 06:02:34 PT |
| 50313440571 | 155197301256 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-FndOseumdYdUK | 2026-12-18 06:16:38 PT |
| 50313440571 | 155197301828 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-dGf1bWfX6Yded | 2026-12-18 06:16:38 PT |
| 50316178357 | 155206732719 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07fdfac0a5045df4f--a7ca4a6e-a | 2026-12-18 06:31:53 PT |
| 50316178357 | 155206732866 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a6ed6a619f18f97b--2d35d962-e | 2026-12-18 06:31:53 PT |
| 50318944035 | 155216342067 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f78df437da2b9cbb--db6fc1b2-c | 2026-12-18 06:46:54 PT |
| 50318944035 | 155216342713 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0bd8d04cce8298b5c--b1b9723a-c | 2026-12-18 06:46:54 PT |
| 50321590765 | 155225589861 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0dbc01edda65bae06--35e34a4a-e | 2026-12-18 07:01:29 PT |
| 50321861657 | 155226515338 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07e7e81de8fdf60f4--4d530101-f | 2026-12-18 07:02:53 PT |
| 50321861657 | 155226515819 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09e6f4921877f25aa--c0b5bade-6 | 2026-12-18 07:07:20 PT |
| 50324534275 | 155235826854 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-xBg93WlHF2vaO | 2026-12-18 07:16:28 PT |
| 50324534275 | 155235827288 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-cVRS2mUAASRIA | 2026-12-18 07:16:28 PT |
| 50327419869 | 155245882143 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02c05262a20144bba--7eedb94d-d | 2026-12-18 07:31:53 PT |
| 50327419869 | 155245882670 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02f2f2954629aaff4--82bf197e-9 | 2026-12-18 07:31:55 PT |
| 50330234972 | 155255653778 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-jnIDHdjGYrX3G | 2026-12-18 07:46:13 PT |
| 50330234972 | 155255654201 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-oHsq2wJngWbBZ | 2026-12-18 07:46:13 PT |
| 50331655652 | 155260610087 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0efc24a2aacf190bf--798a78fc-8 | 2026-12-18 07:57:06 PT |
| 50333373142 | 155266628997 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a01db12394487718--b101bb02-c | 2026-12-18 08:03:01 PT |
| 50333373142 | 155266629557 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-094ac53fb93d05fde--e3f8b7ed-6 | 2026-12-18 08:03:07 PT |
| 50333855046 | 155268311083 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08f83f1fd51ad7f99--a57fadf5-0 | 2026-12-18 08:11:28 PT |
| 50336079427 | 155276110732 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-HEaR1pg5XU5sj | 2026-12-18 08:16:57 PT |
| 50336079427 | 155276115615 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-X0LNdUpCvE6Bh | 2026-12-18 08:16:58 PT |
| 50338190464 | 155283434867 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05c79ccc98dc9441b--73c56a9c-0 | 2026-12-18 08:28:07 PT |
| 50338913412 | 155285918114 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a4150980c53155c1--e3989283-2 | 2026-12-18 08:31:48 PT |
| 50338913412 | 155285918626 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09370e7ef6b5d65e9--54c91b21-7 | 2026-12-18 08:31:49 PT |
| 50341676251 | 155295585232 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00c32b8cc971952d8--f405da64-8 | 2026-12-18 08:46:23 PT |
| 50341676251 | 155295585779 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03de3aa5e32ecd458--2a3b17cf-c | 2026-12-18 08:46:26 PT |
| 50344799672 | 155306459567 | schedule | call / arm | cancelled | `["self-hosted","bureau-light"]` | — | 2026-12-18 09:02:36 PT |
| 50344799672 | 155306458998 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-mini-light-xXv6RX0CdX7xv | 2026-12-18 09:04:22 PT |
| 50347471060 | 155315734863 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d67747e5833383d3--3d9a9657-8 | 2026-12-18 09:16:59 PT |
| 50347471060 | 155315734453 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-040cd863f812d88b5--f797ae9a-6 | 2026-12-18 09:18:37 PT |
| 50344799672 | 155320448692 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0baedb3e892799fd2--21dd392e-4 | 2026-12-18 09:24:08 PT |
| 50344799672 | 155320449390 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0eb9028b1f6717b1d--874273cf-6 | 2026-12-18 09:24:10 PT |
| 50350311137 | 155325553916 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | — | 2026-12-18 09:31:40 PT |
| 50350311137 | 155325554479 | schedule | call / arm | cancelled | `["self-hosted","bureau-light"]` | — | 2026-12-18 09:31:40 PT |
| 50350311137 | 155331612538 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0274b9ad4f6a8ecd8--1b9f942d-f | 2026-12-18 09:41:22 PT |
| 50350311137 | 155331612854 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0dddf72b8e3b4c243--15fef245-f | 2026-12-18 09:41:28 PT |
| 50352444021 | 155332979979 | repository_dispatch | call / sweep | cancelled | `["runs-on/runner=2cpu-linux-arm64"]` | — | 2026-12-18 09:43:07 PT |
| 50353050486 | 155335070601 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0948ab2ccc516379a--0ddb72c3-e | 2026-12-18 09:47:06 PT |
| 50353050486 | 155335071005 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0120f7b574a5febbf--8c82ea4d-2 | 2026-12-18 09:50:26 PT |
| 50354851900 | 155341379447 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-OSo75qTWOZtVT | 2026-12-18 09:58:38 PT |
| 50356061856 | 155345584799 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-WLRMzfAuDSmjk | 2026-12-18 10:03:00 PT |
| 50356061856 | 155345585111 | schedule | call / sweep | cancelled | `["self-hosted","bureau-light"]` | bureau-studio-light-IWTlGy2tDOQUv | 2026-12-18 10:03:46 PT |
| 50358982011 | 155355736250 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-011784617d01c3c53--6adf63d9-1 | 2026-12-18 10:18:54 PT |
| 50358982011 | 155355736647 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03d2d4ca41922839d--2431a7e3-7 | 2026-12-18 10:18:59 PT |
| 50359664872 | 155358119007 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04b17dc0524a7bef7--e6085eba-2 | 2026-12-18 10:26:46 PT |
| 50361384856 | 155364053898 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0444ffd4fdaa4da29--d09b4c76-8 | 2026-12-18 10:31:58 PT |
| 50361384856 | 155364053544 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d851f1be9f339108--4e6f1d81-a | 2026-12-18 10:32:16 PT |
| 50362880018 | 155369279571 | repository_dispatch | call / sweep | cancelled | `["self-hosted","bureau-light"]` | — | 2026-12-18 10:39:51 PT |
| 50364054064 | 155373387779 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0eccfc9bdd31cc679--feeefa8a-f | 2026-12-18 10:46:24 PT |
| 50364054064 | 155373388148 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01ff6732952819223--6e6db5c0-a | 2026-12-18 10:46:38 PT |
| 50364298043 | 155374228301 | repository_dispatch | call / sweep | cancelled | `["runs-on/runner=2cpu-linux-arm64"]` | — | 2026-12-18 10:47:37 PT |
| 50362880018 | 155375489976 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ec5a04e469482700--8a989499-b | 2026-12-18 10:54:20 PT |
| 50365776871 | 155379377355 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-033fca8c6b42409a1--4a30c33f-b | 2026-12-18 10:56:14 PT |
| 50366959677 | 155383492435 | repository_dispatch | call / sweep | cancelled | `["runs-on/runner=2cpu-linux-arm64"]` | — | 2026-12-18 11:02:27 PT |
| 50366923373 | 155383367135 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03a062b8e94ab43bf--f5c5320a-3 | 2026-12-18 11:02:37 PT |
| 50366923373 | 155383367539 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-031aaf3a2eee58db9--835d65d5-a | 2026-12-18 11:03:53 PT |
| 50367374838 | 155384953781 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00e1410b4fbb14435--f5de4f0a-8 | 2026-12-18 11:10:01 PT |
| 50368865439 | 155390132062 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-xJHvc84vESyDg | 2026-12-18 11:13:00 PT |
| 50369489428 | 155392323288 | schedule | call / sweep | none yet (queued) | `["self-hosted","bureau-light"]` | — | 2026-12-18 11:16:19 PT |
| 50369489428 | 155392323959 | schedule | call / arm | none yet (queued) | `["self-hosted","bureau-light"]` | — | 2026-12-18 11:16:19 PT |
| 50370316667 | 155395185125 | repository_dispatch | call / sweep | none yet (pending) | `["runs-on/runner=2cpu-linux-arm64"]` | — | 2026-12-18 11:20:49 PT |

### dreadnought-foundry/portico — 202 jobs quoted, 3 skipped jobs left out

| run | job id | event | job | conclusion | labels | runner name | started |
| -- | -- | -- | -- | -- | -- | -- | -- |
| 50136409224 | 154597035437 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-t1U1ahpyurovY | 2026-12-17 11:21:20 PT |
| 50136409224 | 154597035605 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-j2IOdWhZjMoQZ | 2026-12-17 11:22:56 PT |
| 50139575359 | 154608133234 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-eH3u4Hqkmlvps | 2026-12-17 11:34:23 PT |
| 50139575359 | 154613800963 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-eH3u4Hqkmlvps | 2026-12-17 11:34:23 PT |
| 50139575359 | 154608133879 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-studio-light-qNwI7d9dEa41D | 2026-12-17 11:34:54 PT |
| 50139575359 | 154613798310 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-06632c56b376990eb--33db12db-9 | 2026-12-17 11:42:27 PT |
| 50142374635 | 154617854862 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04fb812e367c28e7e--26c3a8e0-2 | 2026-12-17 11:48:20 PT |
| 50142374635 | 154617855430 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-068d7fa0220922a48--b33ff539-8 | 2026-12-17 11:48:20 PT |
| 50146147092 | 154631191992 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-CWaiS9c9CP472 | 2026-12-17 12:08:03 PT |
| 50146147092 | 154631192565 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-vvEIGQFQ8HPxu | 2026-12-17 12:09:08 PT |
| 50148363486 | 154639026653 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-thRoRA1Ujb1Kp | 2026-12-17 12:21:51 PT |
| 50148363486 | 154639027344 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-nvpayeoAunyEE | 2026-12-17 12:22:10 PT |
| 50151567362 | 154650347428 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-9abSqEU8OqmPe | 2026-12-17 12:35:25 PT |
| 50151567362 | 154650348219 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-NJ0kaANk2kRyl | 2026-12-17 12:36:06 PT |
| 50154113754 | 154659294292 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-WGtxMK5QORlvc | 2026-12-17 12:49:16 PT |
| 50154113754 | 154659294950 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-YbdtHX52BHowG | 2026-12-17 12:51:43 PT |
| 50157563124 | 154671435552 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-QVlqO6b6v5vJ2 | 2026-12-17 13:05:58 PT |
| 50157563124 | 154671436139 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-juOGuFjDAEFh8 | 2026-12-17 13:06:47 PT |
| 50159940096 | 154679829731 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Qpfl2akjHWfLi | 2026-12-17 13:18:20 PT |
| 50159940096 | 154679830242 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-nvY9G2MGfHpX3 | 2026-12-17 13:20:05 PT |
| 50162889634 | 154690308236 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-tTOl1Dk7yKQ7k | 2026-12-17 13:35:46 PT |
| 50162889634 | 154690308703 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-TfB9SdqLhgTcI | 2026-12-17 13:39:53 PT |
| 50165655892 | 154700035174 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-056eae65444136e38--04d81643-0 | 2026-12-17 13:48:34 PT |
| 50165655892 | 154700035631 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-031a66a888ae6d037--2aa6348f-b | 2026-12-17 13:48:49 PT |
| 50168966609 | 154711570584 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-wU1amIATBLUvK | 2026-12-17 14:18:39 PT |
| 50168966609 | 154711571175 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-4dsHkuP1ICCpB | 2026-12-17 14:18:46 PT |
| 50171238128 | 154719534261 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0dd849d1d9d7f51ad--a664bf5b-6 | 2026-12-17 14:20:18 PT |
| 50171238128 | 154719534673 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-089893b839db166b8--372fcd76-a | 2026-12-17 14:21:31 PT |
| 50174044684 | 154729341821 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-TZSApt0yZYzFA | 2026-12-17 14:34:06 PT |
| 50174044684 | 154729342553 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-giwGjlPWehOuL | 2026-12-17 14:42:55 PT |
| 50176566365 | 154738121863 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0cab153c5d3deecc7--f77fa7dd-d | 2026-12-17 14:48:19 PT |
| 50176566365 | 154738122418 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f3fe4c72399abc15--7d224d2c-3 | 2026-12-17 14:48:20 PT |
| 50179636833 | 154748800837 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-YcoRqWf6pg3up | 2026-12-17 15:09:06 PT |
| 50179636833 | 154748801178 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-UaJ5xVeGSKzV4 | 2026-12-17 15:11:36 PT |
| 50181666767 | 154755876440 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-0l1oF0zbntbWR | 2026-12-17 15:20:00 PT |
| 50181666767 | 154755877055 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-KEIK5EacE3d8C | 2026-12-17 15:22:54 PT |
| 50184169968 | 154764494133 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-003530fe36ed40d47--459f9171-4 | 2026-12-17 15:33:54 PT |
| 50184169968 | 154764494644 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-048c0d9f980a4c870--d0c72190-d | 2026-12-17 15:33:55 PT |
| 50186412804 | 154772192592 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-cgo0W72w3akoj | 2026-12-17 15:48:05 PT |
| 50186412804 | 154772193278 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-hrDvFnNkDsLDD | 2026-12-17 15:48:42 PT |
| 50190040113 | 154784710733 | repository_dispatch | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-TJUmFKw6bmpxF | 2026-12-17 16:11:58 PT |
| 50190040113 | 154784711098 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-jeJob6lBgA2bu | 2026-12-17 16:12:24 PT |
| 50191130625 | 154788463129 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Gdo2V1opKVwXh | 2026-12-17 16:18:54 PT |
| 50191130625 | 154788463588 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RJhMsS74yggeY | 2026-12-17 16:18:54 PT |
| 50194457638 | 154799780026 | repository_dispatch | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-2V0mf66yKiypJ | 2026-12-17 16:47:43 PT |
| 50194457638 | 154799780385 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-IFTdsW9w4mh1W | 2026-12-17 16:47:45 PT |
| 50194854305 | 154801124247 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-plBZNN0KH16yU | 2026-12-17 16:48:47 PT |
| 50194854305 | 154801124480 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-fGAXHVduZbG8I | 2026-12-17 16:50:08 PT |
| 50196178795 | 154805676312 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00504b2d7b8302fc3--8940dc3e-3 | 2026-12-17 16:52:21 PT |
| 50196178795 | 154805675655 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08f9a5566134af515--49204378-2 | 2026-12-17 16:53:40 PT |
| 50198440930 | 154813350621 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Bd9IPN5EuyVGJ | 2026-12-17 17:07:58 PT |
| 50198440930 | 154813351029 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-A1zs4pC1dxbfH | 2026-12-17 17:08:38 PT |
| 50200220522 | 154819414644 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-3XrNnlsmKOOIf | 2026-12-17 17:21:35 PT |
| 50200220522 | 154819415098 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Ont6JSUMuMkPT | 2026-12-17 17:27:33 PT |
| 50202399269 | 154826660741 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e3955a1cc2a09974--c6ab4c37-7 | 2026-12-17 17:35:47 PT |
| 50202399269 | 154826661226 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-051e21a88fc9b1ca7--73ab9c89-6 | 2026-12-17 17:35:47 PT |
| 50204129495 | 154832347670 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-WFjaTgaXUwqnm | 2026-12-17 17:56:55 PT |
| 50204129495 | 154832348038 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-VaXdOoMwBs7RF | 2026-12-17 17:57:32 PT |
| 50207069911 | 154842081528 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0c62acb4e42cdc655--c52a2026-c | 2026-12-17 18:09:50 PT |
| 50207069911 | 154842081928 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02254baf32a4af810--1f1cce25-3 | 2026-12-17 18:09:50 PT |
| 50208711186 | 154847566685 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-xpeZStxiYde0M | 2026-12-17 18:22:00 PT |
| 50208711186 | 154847567122 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-qvgbfHO88is3A | 2026-12-17 18:23:07 PT |
| 50210385382 | 154853147459 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-qSWVKIc9Jy4N2 | 2026-12-17 18:34:16 PT |
| 50210385382 | 154853148035 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-X1hoyk1OmmCos | 2026-12-17 18:34:39 PT |
| 50212197879 | 154859205176 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-DK7PZGmyzjOTn | 2026-12-17 18:48:53 PT |
| 50212197879 | 154859205603 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-i1UmxpQ9Ac8Mg | 2026-12-17 18:52:00 PT |
| 50214849331 | 154867961042 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-adHcLb7MdGitH | 2026-12-17 19:10:27 PT |
| 50214849331 | 154867961430 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-74rya3631iZFb | 2026-12-17 19:12:36 PT |
| 50216255814 | 154872593285 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-MmF6EUf7dqcop | 2026-12-17 19:19:46 PT |
| 50216255814 | 154872593534 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-rCYmbaCUV9UOd | 2026-12-17 19:22:02 PT |
| 50218167926 | 154878947326 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08319e719b822c047--450e38f5-b | 2026-12-17 19:34:47 PT |
| 50218167926 | 154878947785 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b9efeba45da37568--9a66f158-f | 2026-12-17 19:34:47 PT |
| 50219897772 | 154884622563 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XvA5EPOBBhQnJ | 2026-12-17 19:49:28 PT |
| 50219897772 | 154884622844 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-SqLZJeBTZNPJG | 2026-12-17 19:52:06 PT |
| 50221167207 | 154888820394 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-tVfbZiKtyB6A5 | 2026-12-17 19:59:31 PT |
| 50221287314 | 154889226285 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-oBvc4ieofaJBx | 2026-12-17 20:00:37 PT |
| 50222369230 | 154892707158 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RkMWH6gmhmfIt | 2026-12-17 20:08:16 PT |
| 50222369230 | 154892707477 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-WoDuxWXAoWF7B | 2026-12-17 20:08:38 PT |
| 50223773141 | 154897298164 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-hqV3u7gujnHVZ | 2026-12-17 20:21:20 PT |
| 50223773141 | 154897298715 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RvFqiQK7DveUD | 2026-12-17 20:25:49 PT |
| 50225631948 | 154903343979 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-ApQpkilArSyMe | 2026-12-17 20:34:13 PT |
| 50225631948 | 154903344374 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-7HNgk8zZB64R6 | 2026-12-17 20:37:15 PT |
| 50227343709 | 154908902436 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02e92332cee97622d--5210449b-a | 2026-12-17 20:48:19 PT |
| 50227343709 | 154908902625 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07e9882307399fcf4--ae48fd96-7 | 2026-12-17 20:48:20 PT |
| 50229718581 | 154916603296 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-KBljXkZGp4tpJ | 2026-12-17 21:07:09 PT |
| 50229718581 | 154916603677 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-QNvHvagLUsgt7 | 2026-12-17 21:07:09 PT |
| 50231174993 | 154921308301 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-GQMrvADgdy4od | 2026-12-17 21:22:43 PT |
| 50231174993 | 154921308612 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-eqSq0SF5YfawX | 2026-12-17 21:25:00 PT |
| 50233198084 | 154927893749 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b99317c8f4db6414--92da074c-9 | 2026-12-17 21:34:18 PT |
| 50233198084 | 154927893850 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0bc70148fb3d9dbc5--22596751-9 | 2026-12-17 21:34:18 PT |
| 50234979692 | 154933698882 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-UURbNYaEI6Mkw | 2026-12-17 21:49:38 PT |
| 50234979692 | 154933699320 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-1i9Lt0PODXjP2 | 2026-12-17 21:53:09 PT |
| 50237953806 | 154943350865 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0cec1341a325f97a1--324a3b2f-7 | 2026-12-17 22:11:37 PT |
| 50237953806 | 154943351039 | repository_dispatch | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01a4ca3b35e6f356a--52ae635f-9 | 2026-12-17 22:11:38 PT |
| 50238087765 | 154943790474 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ff0477d35459dce5--35ef1ad6-b | 2026-12-17 22:12:38 PT |
| 50238087765 | 154943790714 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0bf67ac700f78d4cb--af5a09cd-6 | 2026-12-17 22:14:27 PT |
| 50240232295 | 154950827818 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Vp65UNSrtF7eY | 2026-12-17 22:28:46 PT |
| 50240232295 | 154950827915 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-E4ItmsHYJ84V8 | 2026-12-17 22:28:54 PT |
| 50242103136 | 154956892620 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-4aWaCRG6gsOBr | 2026-12-17 22:44:16 PT |
| 50242103136 | 154956892852 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-nAnyKTB3L4mpG | 2026-12-17 22:44:44 PT |
| 50243205228 | 154960493321 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-ZjnzXJRVLh1lJ | 2026-12-17 22:52:39 PT |
| 50243205228 | 154960493601 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-ymcVYktfZJV8S | 2026-12-17 22:55:09 PT |
| 50245468714 | 154967919629 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0c71a88c6613b5e67--7039c1d9-4 | 2026-12-17 23:07:37 PT |
| 50245468714 | 154967920136 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f99cb842992c717c--df7cf50e-4 | 2026-12-17 23:07:37 PT |
| 50247128419 | 154973350337 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-iRPenA55QiNnS | 2026-12-17 23:21:06 PT |
| 50247128419 | 154973350648 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-08Oi62UwXZcFR | 2026-12-17 23:23:30 PT |
| 50249396141 | 154980803302 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00087b0e58d8daeec--aee68ed1-d | 2026-12-17 23:36:01 PT |
| 50249396141 | 154980803715 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-078ede0fa920ae566--3a232923-e | 2026-12-17 23:36:02 PT |
| 50251145872 | 154986543547 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-pXN1WS9l4yAKm | 2026-12-17 23:49:07 PT |
| 50251145872 | 154986543921 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ZHMvDGjeh0ySF | 2026-12-17 23:51:24 PT |
| 50254131651 | 154996393515 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-SIVYANhVGU061 | 2026-12-18 00:09:21 PT |
| 50254131651 | 154996393804 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-lMARxXmZOuHHo | 2026-12-18 00:09:28 PT |
| 50255870424 | 155002145784 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-n0yJStWmszaXO | 2026-12-18 00:23:21 PT |
| 50255870424 | 155002146257 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RJK7xqkB6dsBi | 2026-12-18 00:26:15 PT |
| 50257920457 | 155009040466 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02637bbb02c6a7119--267b195a-9 | 2026-12-18 00:34:10 PT |
| 50257920457 | 155009040499 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07bd06964399dae8f--8d1638ed-4 | 2026-12-18 00:34:11 PT |
| 50260060266 | 155016216532 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-R2uKjNipvDLRr | 2026-12-18 00:50:57 PT |
| 50260060266 | 155016216145 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-IQ1tN8yjfPK7u | 2026-12-18 00:54:23 PT |
| 50263072443 | 155026269017 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-40zHhlu6tAmah | 2026-12-18 01:07:33 PT |
| 50263072443 | 155026270026 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-IMrdNlvsEHcl6 | 2026-12-18 01:09:45 PT |
| 50264987431 | 155032682133 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XOliiOfK9CiZ1 | 2026-12-18 01:20:51 PT |
| 50264987431 | 155032682651 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-W5FnOzymp9zFU | 2026-12-18 01:21:21 PT |
| 50267509058 | 155041174463 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Tf2wDG5uInFs5 | 2026-12-18 01:34:49 PT |
| 50267509058 | 155041174852 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ZprWjL96YGLlN | 2026-12-18 01:38:14 PT |
| 50269669846 | 155048502492 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-ssi1FLKglhvku | 2026-12-18 01:49:50 PT |
| 50269669846 | 155048502832 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-lSyfWMZR8e1mv | 2026-12-18 01:52:08 PT |
| 50272757160 | 155059003387 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07b6d894f1a4274b1--60483b00-d | 2026-12-18 02:07:25 PT |
| 50272757160 | 155059003789 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08e0b43e6f68b7f26--81d84897-0 | 2026-12-18 02:07:25 PT |
| 50274602108 | 155065224596 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-8pgRvfw6jUXdH | 2026-12-18 02:18:42 PT |
| 50274602108 | 155065225032 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Z3MZM12YGBDiC | 2026-12-18 02:21:33 PT |
| 50277124461 | 155073766849 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ir2Wzctv2roJh | 2026-12-18 02:34:30 PT |
| 50277124461 | 155073767308 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-B8lQp0S25GrNq | 2026-12-18 02:37:52 PT |
| 50279423137 | 155081601956 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-06368ea97e67129b3--ac487024-7 | 2026-12-18 02:48:31 PT |
| 50279423137 | 155081602293 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0c05a0f6669a664a0--5448cc9a-0 | 2026-12-18 02:48:31 PT |
| 50282310405 | 155091400494 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-GEvnNwtSWlV9G | 2026-12-18 03:06:40 PT |
| 50282310405 | 155091399905 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-8EeD6cbOxLOdC | 2026-12-18 03:08:46 PT |
| 50284219947 | 155097911792 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-035c4ed4fab910cfb--36633b7f-8 | 2026-12-18 03:18:25 PT |
| 50284219947 | 155097912138 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-069e8b6a14c308a02--257b6cac-0 | 2026-12-18 03:18:26 PT |
| 50286731768 | 155106438920 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Tmrm0aq2NRW5E | 2026-12-18 03:34:19 PT |
| 50286731768 | 155106439349 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Jh97Yf7ZCIFUy | 2026-12-18 03:34:44 PT |
| 50288970582 | 155114000601 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-ESqyFkHetnUZL | 2026-12-18 03:50:43 PT |
| 50288970582 | 155114001032 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XcZnnzr3Ge2dJ | 2026-12-18 03:52:22 PT |
| 50292383068 | 155125514189 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-cezgcdeIH3ePO | 2026-12-18 04:10:17 PT |
| 50292383068 | 155125514494 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-CjjN5uR88RtBt | 2026-12-18 04:13:48 PT |
| 50294372444 | 155132234220 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-nq7rwgTmAGivr | 2026-12-18 04:23:49 PT |
| 50294372444 | 155132234588 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-nxES8Kq882MC5 | 2026-12-18 04:24:17 PT |
| 50296514476 | 155139507631 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09c7dc332c58b8685--1185b3ee-d | 2026-12-18 04:36:12 PT |
| 50296514476 | 155139508078 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03e98aa59dfbea481--aeb786b0-2 | 2026-12-18 04:36:13 PT |
| 50298439947 | 155146047282 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-b1kn1IoxC349a | 2026-12-18 04:48:18 PT |
| 50298439947 | 155146047718 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-C8NmyeBYGWWtC | 2026-12-18 04:49:03 PT |
| 50301501749 | 155156382791 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-JUMeTwZq1PP1L | 2026-12-18 05:07:20 PT |
| 50301501749 | 155156383276 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-SR9ONfPIgX7k6 | 2026-12-18 05:09:07 PT |
| 50303373042 | 155162783566 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-7n5prjGJPwqov | 2026-12-18 05:18:23 PT |
| 50303373042 | 155162784109 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-CVgH2sBDm3Equ | 2026-12-18 05:21:10 PT |
| 50306071713 | 155172037293 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-OpW7jwdDqtcxT | 2026-12-18 05:37:50 PT |
| 50306071713 | 155172037599 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-BmFj5C24I2FUX | 2026-12-18 05:38:37 PT |
| 50308391242 | 155180016286 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-eMy5vRKEzE50l | 2026-12-18 05:49:44 PT |
| 50308391242 | 155180016958 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-cbspG2kc5RPlq | 2026-12-18 05:50:35 PT |
| 50311683040 | 155191287501 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-c2VvZB6tZ8FbM | 2026-12-18 06:07:11 PT |
| 50311683040 | 155191288359 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ageRAG1QBm5UR | 2026-12-18 06:08:00 PT |
| 50313852738 | 155198735779 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-VP1Qp5PMlEi6v | 2026-12-18 06:19:52 PT |
| 50313852738 | 155198736467 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Kqmn5gKio77iv | 2026-12-18 06:20:41 PT |
| 50316673538 | 155208447137 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-056ba1fc9f03e7936--31e2c97c-4 | 2026-12-18 06:34:34 PT |
| 50316673538 | 155208447621 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d768f3db51885d53--4df5c37e-a | 2026-12-18 06:34:35 PT |
| 50319179533 | 155217174580 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-vF3b4btze2yJ8 | 2026-12-18 06:53:55 PT |
| 50319179533 | 155217175109 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-rEr8N5hQPVTaY | 2026-12-18 06:54:23 PT |
| 50322706556 | 155229449172 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0144b4d2e274e3b3b--2289f81b-c | 2026-12-18 07:07:14 PT |
| 50322706556 | 155229449583 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00fe8eb7567159624--c180f0e1-e | 2026-12-18 07:07:15 PT |
| 50324879857 | 155237036406 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-6u67deGPBLw6R | 2026-12-18 07:20:50 PT |
| 50324879857 | 155237036732 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-IoX8jzfFE2fpH | 2026-12-18 07:25:43 PT |
| 50327929756 | 155247644844 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-06f637e764dc83e2d--8e01b69b-f | 2026-12-18 07:34:33 PT |
| 50327929756 | 155247645371 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04d7fdb167d0db212--13b7c0e7-b | 2026-12-18 07:34:33 PT |
| 50330588871 | 155256886865 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-FVV1Fi6Ez4Y9o | 2026-12-18 07:54:21 PT |
| 50330588871 | 155256887468 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-IF7Wy4UnG1XDk | 2026-12-18 07:57:30 PT |
| 50334376092 | 155270172569 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ac71c2447acb20a8--fae0d119-1 | 2026-12-18 08:08:25 PT |
| 50334376092 | 155270173158 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b9a8421c12724ef0--db954771-e | 2026-12-18 08:08:26 PT |
| 50336307239 | 155276899374 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-5dHvRaxcqHXVT | 2026-12-18 08:18:39 PT |
| 50336307239 | 155276900225 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XsBM3kav9Keuk | 2026-12-18 08:26:54 PT |
| 50339413665 | 155287654197 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00f6e72c8c45b32ca--8519e129-8 | 2026-12-18 08:34:24 PT |
| 50339413665 | 155287654786 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ab004b12dbec9679--935e5fab-5 | 2026-12-18 08:34:25 PT |
| 50342093486 | 155297057406 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0cb20411e7eebf46b--d848e4fc-9 | 2026-12-18 08:48:36 PT |
| 50342093486 | 155297058178 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-088b3b03f907e1b7e--ad351b5b-7 | 2026-12-18 08:48:37 PT |
| 50345478799 | 155308802905 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-jS3xhRnPq35MH | 2026-12-18 09:08:49 PT |
| 50345478799 | 155308803665 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-OYIFKzgye3aal | 2026-12-18 09:15:09 PT |
| 50347773398 | 155316772622 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08a0d32e99a755f84--506f2c51-6 | 2026-12-18 09:18:33 PT |
| 50347773398 | 155316773196 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e33a522dd7918180--46be5902-6 | 2026-12-18 09:18:33 PT |
| 50350718703 | 155326960695 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ngQJxw3M2kla9 | 2026-12-18 09:39:11 PT |
| 50350718703 | 155326961315 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-DtePMe2RD4Zj1 | 2026-12-18 09:41:47 PT |
| 50353379828 | 155336222490 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07944d3423ad0904a--ee76509b-b | 2026-12-18 09:48:33 PT |
| 50353379828 | 155336223158 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0410f871472bf4b76--a7916887-6 | 2026-12-18 09:48:33 PT |
| 50355982180 | 155345316076 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-9mTFVlYNptICp | 2026-12-18 10:02:32 PT |
| 50357267130 | 155349801122 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-MbjTJHaU1sjRk | 2026-12-18 10:18:12 PT |
| 50357267130 | 155349801198 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-od12F8ljWYu6e | 2026-12-18 10:20:19 PT |
| 50359291683 | 155356821506 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-012c7caceb1b6b6fd--364c4915-1 | 2026-12-18 10:20:42 PT |
| 50359291683 | 155356821048 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01e3fe0217b44e7bc--657b3beb-5 | 2026-12-18 10:24:02 PT |
| 50361796900 | 155365471960 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-cwNuXG24Y4bpM | 2026-12-18 10:42:00 PT |
| 50361796900 | 155365472621 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-0OCFDRbbd4qvv | 2026-12-18 10:44:10 PT |
| 50364418219 | 155374645582 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-050a788762b8f5b88--0173dcc0-3 | 2026-12-18 10:48:35 PT |
| 50364418219 | 155374645989 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-042028a6369673de8--b4de9923-a | 2026-12-18 10:48:38 PT |
| 50367669668 | 155385983400 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0cf17d60e016f1387--9376cf23-1 | 2026-12-18 11:06:45 PT |
| 50367669668 | 155385983827 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-015fc27b3563109cb--b3ec84a9-8 | 2026-12-18 11:06:45 PT |
| 50369833946 | 155393523525 | schedule | call / arm | none yet (queued) | `["self-hosted","bureau-light"]` | — | 2026-12-18 11:18:12 PT |

### dreadnought-foundry/foundry — 222 jobs quoted, 20 skipped jobs left out

| run | job id | event | job | conclusion | labels | runner name | started |
| -- | -- | -- | -- | -- | -- | -- | -- |
| 50136422482 | 154597079096 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-f4xfXTjfLfqlb | 2026-12-17 11:21:55 PT |
| 50136422482 | 154597079465 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-MiC9YJzbY9tUI | 2026-12-17 11:25:09 PT |
| 50139584955 | 154608166781 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-rEDXjwDFGAHaS | 2026-12-17 11:34:38 PT |
| 50139584955 | 154608167649 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-PdF2O6Ng7eLNH | 2026-12-17 11:34:54 PT |
| 50142386136 | 154617895291 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-055aadcc589f4de74--7b530162-f | 2026-12-17 11:48:23 PT |
| 50142386136 | 154617895822 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00ca4189b50c2313a--647e78dc-3 | 2026-12-17 11:48:26 PT |
| 50146145278 | 154631183899 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-LnIc2X3gFdU8e | 2026-12-17 12:07:15 PT |
| 50146145278 | 154631184378 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-wzZuqWeSAIMth | 2026-12-17 12:07:38 PT |
| 50148369157 | 154639046391 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-LWKNGHUpH5Q6g | 2026-12-17 12:20:54 PT |
| 50148369157 | 154639047019 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-lXDGK4IEsErb0 | 2026-12-17 12:21:25 PT |
| 50151578404 | 154650387532 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-dUxcfuxfcTSwt | 2026-12-17 12:35:40 PT |
| 50151578404 | 154650388438 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-5kxwqZxhsQ8VA | 2026-12-17 12:35:49 PT |
| 50154127540 | 154659342300 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-z5igfiafO5i4x | 2026-12-17 12:52:08 PT |
| 50154127540 | 154665070503 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-z5igfiafO5i4x | 2026-12-17 12:52:08 PT |
| 50154127540 | 154659342943 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-studio-light-sGhi7DDoPIA9y | 2026-12-17 12:53:23 PT |
| 50154127540 | 154665068219 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-G7hdrVOjXU7Vq | 2026-12-17 12:56:43 PT |
| 50157568364 | 154671459077 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-27mBQxrypdmkn | 2026-12-17 13:08:43 PT |
| 50157568364 | 154671459487 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-74EM0X317xLqs | 2026-12-17 13:09:36 PT |
| 50159958630 | 154679894191 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-80MQ7WeRqow7Q | 2026-12-17 13:18:36 PT |
| 50159958630 | 154679894881 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-vNPfEbRCCgcdR | 2026-12-17 13:18:51 PT |
| 50162894050 | 154690321890 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-K1efzxp6U4wpc | 2026-12-17 13:34:36 PT |
| 50162894050 | 154690322418 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-18m1SWjco5MXr | 2026-12-17 13:34:56 PT |
| 50165664961 | 154700067198 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-078e67c69d138907c--d7bd4885-3 | 2026-12-17 13:48:36 PT |
| 50165664961 | 154700067584 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-044c1b7013ee73990--4ac90275-0 | 2026-12-17 13:48:38 PT |
| 50168988008 | 154711646966 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-AyZuCA5e3Xyty | 2026-12-17 14:13:28 PT |
| 50171256807 | 154719597312 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0fd0020319e6429fa--ab9d0fb9-4 | 2026-12-17 14:18:31 PT |
| 50168988008 | 154711646208 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-NpGU4acigZwyK | 2026-12-17 14:18:55 PT |
| 50171256807 | 154719597658 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d9b955bf84b17988--5dd1dc40-0 | 2026-12-17 14:20:32 PT |
| 50174059847 | 154729397817 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-MF5HPoIyLgywm | 2026-12-17 14:36:14 PT |
| 50174059847 | 154729398387 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-YQ6omPxd7mefo | 2026-12-17 14:43:25 PT |
| 50176580088 | 154738167946 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00deddf0715766f8e--77e77f29-2 | 2026-12-17 14:48:27 PT |
| 50176580088 | 154738168583 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-030de9af20f9843f8--accd6e60-7 | 2026-12-17 14:48:27 PT |
| 50179654740 | 154748862227 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-7TuOFjmbFAZHc | 2026-12-17 15:14:21 PT |
| 50179654740 | 154748862823 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-9JlPFLmtaj3uP | 2026-12-17 15:16:50 PT |
| 50181676771 | 154755911422 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-vcDPelOzCXNzt | 2026-12-17 15:19:13 PT |
| 50181676771 | 154755911039 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-2fpG7RF6DbgYe | 2026-12-17 15:20:59 PT |
| 50184184815 | 154764554879 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-055c08facc4167716--d0e553fb-d | 2026-12-17 15:34:20 PT |
| 50184184815 | 154764555549 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00db9b60cb244cdf5--39f022e9-a | 2026-12-17 15:34:48 PT |
| 50186451820 | 154772326501 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RY4YZxtA4Aqb5 | 2026-12-17 15:49:14 PT |
| 50186451820 | 154772326800 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RQ9sEMJydePJC | 2026-12-17 15:53:57 PT |
| 50190037000 | 154784699180 | repository_dispatch | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-2aLRtbbGwYHT8 | 2026-12-17 16:12:30 PT |
| 50190037000 | 154784699697 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-2otY7rKrZnidR | 2026-12-17 16:12:31 PT |
| 50191137027 | 154788483611 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-2AHBxBnnqZdvK | 2026-12-17 16:20:10 PT |
| 50191137027 | 154788483294 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-FPmGmBUaZG9YG | 2026-12-17 16:20:47 PT |
| 50194455233 | 154799770898 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-DcxtfXLRZMX8U | 2026-12-17 16:42:14 PT |
| 50194455233 | 154799770701 | repository_dispatch | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-kjBC7YMbsAnmJ | 2026-12-17 16:45:42 PT |
| 50194863648 | 154801155440 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-iRNBnvPLOkTro | 2026-12-17 16:49:14 PT |
| 50194863648 | 154801155936 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Qe8UkJxYZGsgH | 2026-12-17 16:49:18 PT |
| 50196191343 | 154805717113 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0c40884e2f73d7f75--2f29ad5d-f | 2026-12-17 16:52:25 PT |
| 50196191343 | 154805716946 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00d1a79d4a9f7219f--48c6c96e-e | 2026-12-17 16:52:38 PT |
| 50198444500 | 154813363218 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-3UqC7ni9Io3t6 | 2026-12-17 17:08:49 PT |
| 50198444500 | 154813363474 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-6d7uHaezQaM2Q | 2026-12-17 17:11:01 PT |
| 50200232707 | 154819454156 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-MxEgjRoKdRROb | 2026-12-17 17:21:06 PT |
| 50200232707 | 154819454763 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-qLFJwwKg8rBpQ | 2026-12-17 17:28:12 PT |
| 50202410232 | 154826695375 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e304f46e5a1c8e45--4f9dfa91-a | 2026-12-17 17:35:51 PT |
| 50202410232 | 154826695687 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07f95c213ece28e2d--e472b3bb-c | 2026-12-17 17:35:53 PT |
| 50204123946 | 154832327942 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-o8rDINiXFtMLv | 2026-12-17 17:57:09 PT |
| 50204123946 | 154832328256 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-c3VcVomlbs8RZ | 2026-12-17 17:57:12 PT |
| 50207070217 | 154842083074 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-015413dc7850aab87--60a38495-7 | 2026-12-17 18:09:50 PT |
| 50207070217 | 154842083367 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ffba4463df25e62d--a048a85d-b | 2026-12-17 18:09:51 PT |
| 50208724069 | 154847608118 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-S9Bh5lFmxIaVo | 2026-12-17 18:24:19 PT |
| 50208724069 | 154847608529 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-yo3Bv0tQ9SWgv | 2026-12-17 18:24:30 PT |
| 50210396019 | 154853183539 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Jrk27EpZEE1fQ | 2026-12-17 18:36:57 PT |
| 50210396019 | 154853183978 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-gjXxhdAcIQHqN | 2026-12-17 18:37:19 PT |
| 50212204452 | 154859225074 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-PJYC8KL5u5MOL | 2026-12-17 18:48:19 PT |
| 50212204452 | 154859225270 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XnnAOBguRzwXs | 2026-12-17 18:50:47 PT |
| 50214838488 | 154867924617 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-m0ykg4GDfQZvx | 2026-12-17 19:08:35 PT |
| 50214838488 | 154867924896 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-6kr5sBKSyCefZ | 2026-12-17 19:08:44 PT |
| 50216266759 | 154872630812 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-tU6rtzcwdnkGH | 2026-12-17 19:20:31 PT |
| 50216266759 | 154872631025 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-mrRq8rWwSkmwX | 2026-12-17 19:23:32 PT |
| 50218175216 | 154878970958 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02817585211b154ac--38d51a6f-1 | 2026-12-17 19:34:50 PT |
| 50218175216 | 154878971337 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00edda78eab9fb505--058d5285-0 | 2026-12-17 19:34:51 PT |
| 50219902317 | 154884638200 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-43dXNtubeKdbi | 2026-12-17 19:48:36 PT |
| 50219902317 | 154884638383 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-eog57X2okLI4C | 2026-12-17 19:50:11 PT |
| 50221153669 | 154888775622 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-QQ7BVJejNx1ek | 2026-12-17 19:58:46 PT |
| 50221207786 | 154888954520 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-cuAUaq0E2bKRX | 2026-12-17 19:59:58 PT |
| 50221216798 | 154888985609 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-kqrPKRd2f3oJ4 | 2026-12-17 20:00:59 PT |
| 50222390667 | 154892780064 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Qdk8jCKnWrmuC | 2026-12-17 20:11:14 PT |
| 50222390667 | 154895550474 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Qdk8jCKnWrmuC | 2026-12-17 20:11:14 PT |
| 50222390667 | 154892780309 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-studio-light-bPYtJo4evBiTV | 2026-12-17 20:12:02 PT |
| 50222390667 | 154895548849 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-hrVsZo7rsq2uu | 2026-12-17 20:15:11 PT |
| 50223783311 | 154897332205 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-kBLfY3NyrwJHo | 2026-12-17 20:20:50 PT |
| 50223783311 | 154897332230 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-P49tcSADS0eqc | 2026-12-17 20:21:47 PT |
| 50225635911 | 154903356404 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RUxpXZLHWJkd7 | 2026-12-17 20:34:55 PT |
| 50225635911 | 154903356859 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-o3x5UwLk0Gc7D | 2026-12-17 20:36:44 PT |
| 50227346459 | 154908912251 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01a8cf49a7e6bd6d3--70dc1297-9 | 2026-12-17 20:48:21 PT |
| 50227346459 | 154908912523 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-092888937cbc2124e--db27a62f-2 | 2026-12-17 20:48:21 PT |
| 50229725845 | 154916626498 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-wV7bhV39MboBs | 2026-12-17 21:07:12 PT |
| 50229725845 | 154916626873 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-kgQtdalXUhwnD | 2026-12-17 21:08:01 PT |
| 50231186562 | 154921344471 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-aedwHN3FHKerx | 2026-12-17 21:21:15 PT |
| 50231186562 | 154921345244 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-iSvA1lB6oW4RI | 2026-12-17 21:22:09 PT |
| 50233197047 | 154927890906 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05782a3b3197b8a6a--115f9792-f | 2026-12-17 21:34:18 PT |
| 50233197047 | 154927891069 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b8e1be9e2c8a9845--91a332f6-e | 2026-12-17 21:34:18 PT |
| 50234986654 | 154933722281 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-Wf8rX8kQ0U3CS | 2026-12-17 21:51:18 PT |
| 50234986654 | 154933722482 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-3Xv1Hym3z2ohY | 2026-12-17 21:51:29 PT |
| 50237954752 | 154943354366 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03c202d8d36122a28--43b0e7f9-8 | 2026-12-17 22:11:38 PT |
| 50237954752 | 154943354733 | repository_dispatch | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b583d83b798ec5fc--7701d925-f | 2026-12-17 22:11:39 PT |
| 50238092670 | 154943806860 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d616ec3a005299f6--c9556791-2 | 2026-12-17 22:12:40 PT |
| 50238092670 | 154943807355 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a61af967ba7931e7--04780345-5 | 2026-12-17 22:14:55 PT |
| 50240261130 | 154950921204 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-GuE96LKz5qYc0 | 2026-12-17 22:29:12 PT |
| 50240261130 | 154950921613 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-XvzBFR239brZU | 2026-12-17 22:30:50 PT |
| 50242094637 | 154956870082 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-1zAByxUlJfjpN | 2026-12-17 22:42:42 PT |
| 50242094637 | 154956870455 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-mapBMM5fy7ufT | 2026-12-17 22:42:50 PT |
| 50243217690 | 154960531218 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-9HEIHKHoelxe3 | 2026-12-17 22:51:30 PT |
| 50243217690 | 154960530986 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-yjRlzgFDWs5N1 | 2026-12-17 22:57:42 PT |
| 50245469540 | 154967921161 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08eab2f705d423fbd--0d264164-8 | 2026-12-17 23:07:39 PT |
| 50245469540 | 154967921528 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0cae5670861b79ba8--a27169a9-1 | 2026-12-17 23:07:39 PT |
| 50247143092 | 154973399550 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-PoNZ9TJKUyJk9 | 2026-12-17 23:21:01 PT |
| 50247143092 | 154973400032 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-cZUgC1rJ8YviP | 2026-12-17 23:21:54 PT |
| 50249398618 | 154980811688 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04fe44ae2715c3d9f--66745db7-c | 2026-12-17 23:36:02 PT |
| 50249398618 | 154980811970 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09b57ae7a56268e0c--a88ac973-b | 2026-12-17 23:36:03 PT |
| 50251147797 | 154986551209 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Wllh58LKbfbD3 | 2026-12-17 23:49:31 PT |
| 50251147797 | 154986551646 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-S34OAlRzc2RLt | 2026-12-17 23:50:20 PT |
| 50254141614 | 154996426637 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-q7Cn4LuVTHj5v | 2026-12-18 00:09:45 PT |
| 50254141614 | 154996426949 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-amD2ssOBpzedw | 2026-12-18 00:10:05 PT |
| 50255882764 | 155002184520 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-EedYKpK4tkald | 2026-12-18 00:21:55 PT |
| 50255882764 | 155002184852 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-7CkARZ94xfPEY | 2026-12-18 00:24:00 PT |
| 50257929623 | 155009069969 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-06d186e78194cb5e3--98d68672-b | 2026-12-18 00:34:14 PT |
| 50257929623 | 155009070249 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-06225a48473eaa294--e3903354-7 | 2026-12-18 00:34:14 PT |
| 50260015899 | 155016066799 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-I7d3Mj6YK2lcb | 2026-12-18 00:47:52 PT |
| 50260015899 | 155016067127 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-5GsZvLYGSiHak | 2026-12-18 00:48:16 PT |
| 50263083600 | 155026304700 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-GMacpsrR7e5OD | 2026-12-18 01:09:58 PT |
| 50263083600 | 155026305184 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-x0HW2iBMeTcni | 2026-12-18 01:10:09 PT |
| 50264998760 | 155032720277 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Mk7rBO8gcT3or | 2026-12-18 01:20:29 PT |
| 50264998760 | 155032720500 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-8xndfRxmMCe2K | 2026-12-18 01:23:46 PT |
| 50267514304 | 155041191268 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-i4Nn3YhqdgcxN | 2026-12-18 01:35:03 PT |
| 50267514304 | 155041191564 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-axP0Xj29l4M6o | 2026-12-18 01:35:17 PT |
| 50269688652 | 155048568378 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-lgv77mOYVcqXm | 2026-12-18 01:49:00 PT |
| 50269688652 | 155048568821 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-1TiWTpsj9wdB0 | 2026-12-18 01:49:11 PT |
| 50272764875 | 155059030849 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b659caa5e0ac7d9e--ed451b1f-8 | 2026-12-18 02:07:29 PT |
| 50272764875 | 155059031386 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-003ae7cad08dd1912--d69411c3-e | 2026-12-18 02:07:29 PT |
| 50274613243 | 155065262651 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-b9OssGL5DgyR6 | 2026-12-18 02:19:01 PT |
| 50274613243 | 155065263217 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XUm26jpBFWKC2 | 2026-12-18 02:20:11 PT |
| 50277130470 | 155073788038 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-n0RBjXfpedmn9 | 2026-12-18 02:34:26 PT |
| 50277130470 | 155073788799 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-pnC1WjoBfjVz7 | 2026-12-18 02:34:53 PT |
| 50279435854 | 155081645063 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f4af56c20bdbb01c--acaf3009-0 | 2026-12-18 02:48:36 PT |
| 50279435854 | 155081645618 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04eccb0a750097ada--24950cd8-d | 2026-12-18 02:48:36 PT |
| 50282327490 | 155091457977 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-iZqP6YyD0NGDu | 2026-12-18 03:09:26 PT |
| 50282327490 | 155091458540 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XDQiPP3pkd1ZZ | 2026-12-18 03:09:55 PT |
| 50284236124 | 155097965968 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0c5244272cfc892ed--e36c5eee-e | 2026-12-18 03:18:31 PT |
| 50284236124 | 155097966339 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01cea8d4e2ce21877--ce682d93-d | 2026-12-18 03:18:33 PT |
| 50286741061 | 155106470886 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-GjzYix4piHK6p | 2026-12-18 03:34:18 PT |
| 50286741061 | 155106471170 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-MrF6FBhsUDAHO | 2026-12-18 03:37:19 PT |
| 50288979836 | 155114033745 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-pXTnSYLkMECs7 | 2026-12-18 03:50:08 PT |
| 50288979836 | 155114033236 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-hBMLzEslKddEL | 2026-12-18 03:50:50 PT |
| 50292389144 | 155125533867 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-imyNri8WgUkpb | 2026-12-18 04:10:22 PT |
| 50292389144 | 155125534410 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-hiZoJcbbRL1mF | 2026-12-18 04:10:57 PT |
| 50294362088 | 155132199568 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-LTjF6qk57Elzw | 2026-12-18 04:22:53 PT |
| 50294362088 | 155132200124 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-vACrZkZNnalab | 2026-12-18 04:22:54 PT |
| 50296529631 | 155139555910 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04abc385cb7937a4a--d70336a3-d | 2026-12-18 04:36:18 PT |
| 50296529631 | 155139556518 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-083fc0fcd42a462db--538471d0-2 | 2026-12-18 04:36:18 PT |
| 50298450023 | 155146082964 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Eo1b4GN6F1rVq | 2026-12-18 04:51:25 PT |
| 50298450023 | 155146083212 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-neQJJuhmFtXwg | 2026-12-18 04:51:27 PT |
| 50301514540 | 155156428148 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-zsNJgHNzyv1l7 | 2026-12-18 05:07:51 PT |
| 50301514540 | 155156428686 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-KQXN2FKdfX7x9 | 2026-12-18 05:07:51 PT |
| 50303387914 | 155162834714 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-6pJ2yNxQ968Vf | 2026-12-18 05:21:13 PT |
| 50303387914 | 155162835130 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-RaMyyBIcYmj6d | 2026-12-18 05:23:48 PT |
| 50306074811 | 155172045692 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-rE8uy2J9yIbT5 | 2026-12-18 05:34:23 PT |
| 50306074811 | 155172045294 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-3MowUIkmvNxE2 | 2026-12-18 05:35:26 PT |
| 50308393227 | 155180024178 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-897mJm6wn7bFJ | 2026-12-18 05:52:49 PT |
| 50308393227 | 155180024663 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-625W32uxnwFC5 | 2026-12-18 05:53:01 PT |
| 50311694408 | 155191327987 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-QloAgAIHgBz1S | 2026-12-18 06:10:50 PT |
| 50311694408 | 155191328516 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Rk7kbAxYS1hGs | 2026-12-18 06:10:51 PT |
| 50313859392 | 155198758821 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-GMyr84ZID4Owi | 2026-12-18 06:21:01 PT |
| 50313859392 | 155198759386 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-mwrsPGnXx8o5G | 2026-12-18 06:21:05 PT |
| 50316685659 | 155208490479 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03866fd80be2a48a3--d3dcd9b5-1 | 2026-12-18 06:34:36 PT |
| 50316685659 | 155208491045 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-068cdbb440b9127ba--f823a16f-f | 2026-12-18 06:34:37 PT |
| 50319183268 | 155217189046 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-SW58wajtKZlbo | 2026-12-18 06:51:46 PT |
| 50319183268 | 155217190003 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-AiybFzWe4czCO | 2026-12-18 06:54:26 PT |
| 50321327062 | 155224714193 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-044272c0fa3c596e5--56d026ab-f | 2026-12-18 07:00:07 PT |
| 50321420128 | 155225015903 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-097a54becdc8d048a--c1d6dfe1-9 | 2026-12-18 07:03:10 PT |
| 50322268819 | 155227932913 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f60e4c44a9fd3266--445dc409-0 | 2026-12-18 07:04:59 PT |
| 50322275038 | 155227955355 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07e48d0568ec3eb7c--740be104-4 | 2026-12-18 07:07:11 PT |
| 50322699121 | 155229421625 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0fe9ac4eab10c634b--a3d44b06-8 | 2026-12-18 07:07:35 PT |
| 50322699121 | 155229422006 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01fbeb2dff611b044--55c71057-5 | 2026-12-18 07:10:15 PT |
| 50324963544 | 155237330552 | repository_dispatch | call / sweep | cancelled | `["self-hosted","bureau-light"]` | — | 2026-12-18 07:18:42 PT |
| 50324898407 | 155237101673 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-oUnciP78QoErB | 2026-12-18 07:24:05 PT |
| 50324898407 | 155237102469 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-nPuTuuivEC4an | 2026-12-18 07:24:27 PT |
| 50326823131 | 155243830564 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09a52aca673a7b94b--3d291e04-1 | 2026-12-18 07:30:40 PT |
| 50327942080 | 155247687673 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b3d9f452ffe72791--f8e32a2e-7 | 2026-12-18 07:34:34 PT |
| 50327942080 | 155247688185 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-04af4514f3b4d7730--1e45c89d-f | 2026-12-18 07:34:34 PT |
| 50330594048 | 155256900640 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-bpbbZCl3HmvtL | 2026-12-18 07:53:41 PT |
| 50330594048 | 155256901330 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-9VR69ZfdCSj3n | 2026-12-18 07:54:45 PT |
| 50332228043 | 155262625866 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0fad039e4432635cb--b881711b-e | 2026-12-18 08:01:16 PT |
| 50334381122 | 155270190532 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f4c0dd45b05d71b0--cb0e64f3-c | 2026-12-18 08:08:26 PT |
| 50334381122 | 155270190593 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07c22e81beb67cbe9--d36326bf-7 | 2026-12-18 08:08:28 PT |
| 50335296787 | 155273409355 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-EZ5uzo8NcL6xP | 2026-12-18 08:13:26 PT |
| 50336334132 | 155276988169 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-oA65LOetpWZGj | 2026-12-18 08:27:34 PT |
| 50336334132 | 155276988973 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-qj24f2ul3t96z | 2026-12-18 08:27:57 PT |
| 50339403731 | 155287618334 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a789dc7f35f50737--0d0ece20-2 | 2026-12-18 08:34:18 PT |
| 50339403731 | 155287618877 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03a665b7463bfdee1--b676171a-e | 2026-12-18 08:34:20 PT |
| 50339833966 | 155289112497 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0228d8088356e5e40--9156ba70-e | 2026-12-18 08:37:48 PT |
| 50342113800 | 155297125290 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0684c5363fd322195--9c0175c4-2 | 2026-12-18 08:48:42 PT |
| 50342113800 | 155297125359 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ba45b138e0ab587b--634b3c3f-d | 2026-12-18 08:48:42 PT |
| 50344869554 | 155306701598 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Gp9UtDKNEbrK8 | 2026-12-18 09:03:28 PT |
| 50345506498 | 155308901290 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-4Ue4Cs5cwjevC | 2026-12-18 09:07:06 PT |
| 50345506498 | 155308901928 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-EtSue0scg3Y6F | 2026-12-18 09:13:29 PT |
| 50347220408 | 155314865119 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0846e7e36ba6358e2--16ffeeb1-7 | 2026-12-18 09:18:38 PT |
| 50347786315 | 155316816362 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-064ba66bf44693b06--9f0cc3aa-c | 2026-12-18 09:18:40 PT |
| 50347786315 | 155316817861 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-065f1947db89da26d--b8b0d09a-e | 2026-12-18 09:20:53 PT |
| 50351339184 | 155329114982 | repository_dispatch | call / sweep | cancelled | `["runs-on/runner=2cpu-linux-arm64"]` | — | 2026-12-18 09:37:06 PT |
| 50350744803 | 155327045178 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-fxNyY9uMxjlT4 | 2026-12-18 09:45:52 PT |
| 50350744803 | 155327045672 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-L3xtku0idlry0 | 2026-12-18 09:47:38 PT |
| 50353381246 | 155336227690 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05f59c67df79de059--0b35b2b9-b | 2026-12-18 09:48:33 PT |
| 50353381246 | 155336228167 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09ac487115b293df7--bb1ee1c0-3 | 2026-12-18 09:50:21 PT |
| 50354090895 | 155338703133 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07f5d194d1ce6de7d--32a8fdc2-8 | 2026-12-18 09:53:43 PT |
| 50355626828 | 155344086918 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-muEem2tjpvxaC | 2026-12-18 10:00:37 PT |
| 50357278077 | 155349833048 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ItKhhdc9r1o8Y | 2026-12-18 10:10:51 PT |
| 50357278077 | 155349832701 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-cSn4zbwLQ5ySb | 2026-12-18 10:18:09 PT |
| 50359302563 | 155356857080 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e96ec5e22da2395a--80bef208-4 | 2026-12-18 10:20:46 PT |
| 50359302563 | 155356857639 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f8413f5eea82f3e7--e7bbf8a8-5 | 2026-12-18 10:22:48 PT |
| 50361796666 | 155365472539 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-7YRQp4z9g4oE0 | 2026-12-18 10:45:16 PT |
| 50364430568 | 155374687020 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-002aea501c2d72d56--3a1e6590-8 | 2026-12-18 10:50:37 PT |
| 50361796666 | 155365472020 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-pU6prNI7HOaVZ | 2026-12-18 10:52:01 PT |
| 50364430568 | 155374687486 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-005f4efc24a596412--e7f0ba0d-d | 2026-12-18 10:52:23 PT |
| 50365134598 | 155377141540 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03bc76930a22d9695--24c4eed9-b | 2026-12-18 10:52:43 PT |
| 50365351494 | 155377891103 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07b572f97d18041c5--dd37f7eb-c | 2026-12-18 10:53:49 PT |
| 50365458001 | 155378264339 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05ddd9af96cdd00d4--26c0d6b5-a | 2026-12-18 10:55:47 PT |
| 50367675110 | 155386003378 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-052e12298b90c561a--50eb1634-c | 2026-12-18 11:06:47 PT |
| 50367675110 | 155386003983 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0867c75257fa4356b--150b05d9-d | 2026-12-18 11:06:47 PT |
| 50369847128 | 155393570258 | schedule | call / arm | none yet (queued) | `["self-hosted","bureau-light"]` | — | 2026-12-18 11:18:17 PT |
| 50369847128 | 155393570786 | schedule | call / sweep | none yet (queued) | `["self-hosted","bureau-light"]` | — | 2026-12-18 11:18:17 PT |

### dreadnought-foundry/drydock — 202 jobs quoted, 0 skipped jobs left out

| run | job id | event | job | conclusion | labels | runner name | started |
| -- | -- | -- | -- | -- | -- | -- | -- |
| 50139651595 | 154608395458 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-wnNMi8vHKvdI1 | 2026-12-17 11:34:28 PT |
| 50139651595 | 154613403394 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-wnNMi8vHKvdI1 | 2026-12-17 11:34:28 PT |
| 50139651595 | 154608395698 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-studio-light-l9B2AkfQKfK6W | 2026-12-17 11:35:02 PT |
| 50139651595 | 154613399765 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b412275056983590--0d446794-f | 2026-12-17 11:41:51 PT |
| 50142494273 | 154618268224 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-027f0bd68fe659d97--82b62303-9 | 2026-12-17 11:48:57 PT |
| 50142494273 | 154618268908 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b427d597c770dc16--a2a52d31-8 | 2026-12-17 11:48:59 PT |
| 50146170998 | 154631273196 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-NTtWll0Bei3dF | 2026-12-17 12:08:20 PT |
| 50146170998 | 154631273898 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-nKNr8c29mTBRO | 2026-12-17 12:10:02 PT |
| 50148426111 | 154639249992 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-W3vEVR0MBoBZS | 2026-12-17 12:20:10 PT |
| 50148426111 | 154639250734 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-EFDNtfYu4PSyY | 2026-12-17 12:20:36 PT |
| 50151724093 | 154650877912 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-2FUr1Ylae8aoo | 2026-12-17 12:36:50 PT |
| 50151724093 | 154650877317 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Ejuq9IBNGJxpr | 2026-12-17 12:38:28 PT |
| 50154227089 | 154659703002 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-PV80aMm2iP9M8 | 2026-12-17 12:49:40 PT |
| 50154227089 | 154659702517 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-B7rHXZDqQxQe8 | 2026-12-17 12:51:43 PT |
| 50157637843 | 154671705934 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ESeFkUkbeWHaG | 2026-12-17 13:07:37 PT |
| 50157637843 | 154671706660 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-gvQw2cYpVeVo3 | 2026-12-17 13:08:19 PT |
| 50160064722 | 154680275326 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-GnPcfNRFyEUBF | 2026-12-17 13:19:14 PT |
| 50160064722 | 154680276006 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-UvjBRXC9UNINi | 2026-12-17 13:21:39 PT |
| 50162993711 | 154690673647 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-1AsuBfA5ZhDn1 | 2026-12-17 13:37:22 PT |
| 50162993711 | 154690674304 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-hP9KfxIMuby94 | 2026-12-17 13:39:10 PT |
| 50165690964 | 154700156121 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0c9b56f91926d4969--705bda5b-f | 2026-12-17 13:48:44 PT |
| 50165690964 | 154700156810 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00ed3378ffe9004fe--24335007-b | 2026-12-17 13:48:45 PT |
| 50169029834 | 154711806809 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-5kRZ5FaY4RmVZ | 2026-12-17 14:17:50 PT |
| 50171370277 | 154719999417 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02f84fbf4c28b67bb--afa48ab4-a | 2026-12-17 14:19:09 PT |
| 50169029834 | 154711807616 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-GOwROD7VN1b72 | 2026-12-17 14:19:21 PT |
| 50171370277 | 154719999629 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d54370ad243caac3--1fc36caa-3 | 2026-12-17 14:22:38 PT |
| 50174139537 | 154729667235 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-dIFH09baJ18Yl | 2026-12-17 14:36:38 PT |
| 50174139537 | 154729667966 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-hb7uz9axE25jj | 2026-12-17 14:37:02 PT |
| 50176640421 | 154738386458 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-099aec31999060a74--64721756-6 | 2026-12-17 14:48:57 PT |
| 50176640421 | 154738386843 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0522c1264c81f1044--acb73870-0 | 2026-12-17 14:48:57 PT |
| 50179703730 | 154749035341 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-nCtW637fgEWrd | 2026-12-17 15:14:27 PT |
| 50179703730 | 154749035801 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-mdwLd9G36tHyq | 2026-12-17 15:14:38 PT |
| 50181738325 | 154756126452 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-5MbyIflOAv6lj | 2026-12-17 15:27:18 PT |
| 50181738325 | 154756126879 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-yTXg5HVTyCcIt | 2026-12-17 15:29:05 PT |
| 50184281163 | 154764867457 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-061e1f1a854099472--666e4cfb-c | 2026-12-17 15:34:46 PT |
| 50184281163 | 154764867850 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b3f683ab26c580e7--861edd23-d | 2026-12-17 15:34:47 PT |
| 50186482174 | 154772436341 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Z8A9BOQQEjvCz | 2026-12-17 15:48:22 PT |
| 50186482174 | 154772436936 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-G0t0p7BF7V4mx | 2026-12-17 15:55:22 PT |
| 50190041359 | 154784713935 | repository_dispatch | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-d1WMzXlXyPw1R | 2026-12-17 16:13:28 PT |
| 50190041359 | 154784714462 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-enG6WPUsOAYES | 2026-12-17 16:18:05 PT |
| 50191004420 | 154788029482 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-87gIkpTMsyxBL | 2026-12-17 16:20:09 PT |
| 50191004420 | 154788029764 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-uIhyIQmfievpF | 2026-12-17 16:21:11 PT |
| 50194459944 | 154799787892 | repository_dispatch | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-feOiM6oA4vahh | 2026-12-17 16:41:54 PT |
| 50194459944 | 154799788473 | repository_dispatch | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-z90lG72tl1mYZ | 2026-12-17 16:42:58 PT |
| 50194928814 | 154801376187 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-yna30HmBpraaE | 2026-12-17 16:46:31 PT |
| 50194928814 | 154801376621 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-lrXoZehOA6KPM | 2026-12-17 16:46:32 PT |
| 50196284959 | 154806025285 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0485ca41811602a9f--3ffcf4c9-7 | 2026-12-17 16:53:01 PT |
| 50196284959 | 154806025642 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-036b2b71dba5c7be1--122da01c-b | 2026-12-17 16:53:05 PT |
| 50198486957 | 154813505240 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-W7C7Z40bJZogo | 2026-12-17 17:09:13 PT |
| 50198486957 | 154813505963 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-8NqKz1psozGk3 | 2026-12-17 17:10:34 PT |
| 50200269425 | 154819578936 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-1Ub7HKPI9NRqq | 2026-12-17 17:28:58 PT |
| 50200269425 | 154819579220 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-lZUdXVUOBze9S | 2026-12-17 17:29:00 PT |
| 50202424306 | 154826740898 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-03a8b1f380c1e51f0--5fc24a54-5 | 2026-12-17 17:35:57 PT |
| 50202424306 | 154826741169 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0d7b3cddd06558fbe--9e3a6de9-0 | 2026-12-17 17:35:58 PT |
| 50204231503 | 154832677270 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-lqEibeEqexFfh | 2026-12-17 17:50:39 PT |
| 50204231503 | 154832677723 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-sseWeC19ZqtDd | 2026-12-17 17:53:49 PT |
| 50207101935 | 154842191983 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01ae197896a387509--0d10472b-7 | 2026-12-17 18:10:05 PT |
| 50207101935 | 154842191706 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0415b7b4df9b9e35f--48ada0e9-9 | 2026-12-17 18:10:06 PT |
| 50208799861 | 154847864511 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-QualHwUwAo9Q1 | 2026-12-17 18:22:11 PT |
| 50208799861 | 154847864911 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-WgGgMWnyR6D0j | 2026-12-17 18:23:42 PT |
| 50210441382 | 154853336499 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-SSyA3w9D4wUMK | 2026-12-17 18:35:07 PT |
| 50210441382 | 154853336805 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-qUeBS3hOasfF4 | 2026-12-17 18:36:20 PT |
| 50212196242 | 154859199709 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-yO5cLeiNAZFKI | 2026-12-17 18:48:21 PT |
| 50212196242 | 154859200080 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-UNqUmPwlYvoeS | 2026-12-17 18:48:42 PT |
| 50214842791 | 154867939537 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-seIH2p32oD0EJ | 2026-12-17 19:08:56 PT |
| 50214842791 | 154867939293 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-x27Ot9Cp6Cimj | 2026-12-17 19:09:46 PT |
| 50216311871 | 154872784752 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Vre1WCsuGTqXJ | 2026-12-17 19:21:11 PT |
| 50216311871 | 154872785064 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-cFygvoXmaafhO | 2026-12-17 19:28:25 PT |
| 50218197882 | 154879044610 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f362ff104e318478--261b6dc6-3 | 2026-12-17 19:35:01 PT |
| 50218197882 | 154879044892 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-01fcc7a1bf45b0af0--7bedc924-7 | 2026-12-17 19:35:02 PT |
| 50219970974 | 154884865261 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-EwTH1NOqMa2o6 | 2026-12-17 19:49:06 PT |
| 50219970974 | 154884865806 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-iiNO6o0Rwmkv4 | 2026-12-17 19:49:47 PT |
| 50222369526 | 154892708739 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ZSlh5mWDPjARN | 2026-12-17 20:08:54 PT |
| 50222369526 | 154892709100 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-ofScORkAg7cxm | 2026-12-17 20:10:06 PT |
| 50223844879 | 154897533875 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-3kwFxDpuWL9y0 | 2026-12-17 20:23:37 PT |
| 50223844879 | 154897534225 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-Fx6xitzSxC65m | 2026-12-17 20:26:44 PT |
| 50225667376 | 154903460035 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Phc0xqweDyeYY | 2026-12-17 20:37:06 PT |
| 50225667376 | 154903460350 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-MsHmvzQjsrldh | 2026-12-17 20:37:58 PT |
| 50227417185 | 154909145073 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09ce70e711c56d98e--19a16d6d-6 | 2026-12-17 20:48:56 PT |
| 50227417185 | 154909145344 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00200060666998f9b--36546614-1 | 2026-12-17 20:48:56 PT |
| 50229754847 | 154916722114 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-36nmwaEuZWRX8 | 2026-12-17 21:07:38 PT |
| 50229754847 | 154916722514 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-heO1KZYYvDLKJ | 2026-12-17 21:10:45 PT |
| 50231264636 | 154921602108 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-6luusl2evtBMl | 2026-12-17 21:19:34 PT |
| 50231264636 | 154921602425 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-adPJVFT5J9ZQi | 2026-12-17 21:22:19 PT |
| 50233264289 | 154928111948 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-074cdd22506a52931--bb7219b1-2 | 2026-12-17 21:34:49 PT |
| 50233264289 | 154928112148 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ecc188d69cd1132b--f92ec292-2 | 2026-12-17 21:34:52 PT |
| 50234985560 | 154933718367 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-afiQiy8wjcpKD | 2026-12-17 21:48:14 PT |
| 50234985560 | 154933718785 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-M5DcyYKw4tzvI | 2026-12-17 21:51:48 PT |
| 50237957975 | 154943365830 | repository_dispatch | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-075f8869bb132f47c--34b352e2-1 | 2026-12-17 22:11:41 PT |
| 50237957975 | 154943366086 | repository_dispatch | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-046701bd7f7833e47--5f4ef7bf-e | 2026-12-17 22:11:41 PT |
| 50237979628 | 154943437961 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-064244d2de06a8b11--111575d2-3 | 2026-12-17 22:13:19 PT |
| 50237979628 | 154943438330 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-050a0e8b4c0238809--8dd65d35-8 | 2026-12-17 22:14:32 PT |
| 50240169882 | 154950621648 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-PI4WF1m8CW4ny | 2026-12-17 22:28:02 PT |
| 50240169882 | 154950621907 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-GOI4smi3xkWGM | 2026-12-17 22:28:32 PT |
| 50242172592 | 154957114610 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-xa0bg0ELZcC3U | 2026-12-17 22:45:46 PT |
| 50242172592 | 154957114947 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-XSmT8mRXFh6Lw | 2026-12-17 22:46:26 PT |
| 50243362477 | 154960999377 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-uwTEcHmYoF5ai | 2026-12-17 22:51:52 PT |
| 50243362477 | 154960999776 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-htkptPri4Bsue | 2026-12-17 22:56:51 PT |
| 50245530381 | 154968129914 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-097f836f4964ff901--798989a5-b | 2026-12-17 23:08:03 PT |
| 50245530381 | 154968130393 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0acfcf01b6f85927e--c8b83fab-0 | 2026-12-17 23:08:04 PT |
| 50247209757 | 154973620571 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-opw484Ktc0lKG | 2026-12-17 23:21:25 PT |
| 50247209757 | 154973620824 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-naabPppALukva | 2026-12-17 23:24:01 PT |
| 50249413490 | 154980863577 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09c14bb0285c7019a--7e7c0c36-1 | 2026-12-17 23:36:09 PT |
| 50249413490 | 154980863925 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0ff8d34d848089a7e--04e1a34f-a | 2026-12-17 23:36:10 PT |
| 50251186447 | 154986678946 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-tT14OjzE9Zqzk | 2026-12-17 23:50:20 PT |
| 50251186447 | 154986679294 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-qO6ldni63rF2D | 2026-12-17 23:50:43 PT |
| 50254175993 | 154996543248 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Grsf0BcD5SK8q | 2026-12-18 00:11:59 PT |
| 50254175993 | 154996543810 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-LxXGKLYdQAp91 | 2026-12-18 00:12:04 PT |
| 50255959872 | 155002435185 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-0E3xgvapybrUB | 2026-12-18 00:21:30 PT |
| 50255959872 | 155002435714 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-OoTdoOS61myae | 2026-12-18 00:24:24 PT |
| 50257990623 | 155009268506 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-05a8b356eb45049f8--526cdc1d-7 | 2026-12-18 00:34:37 PT |
| 50257990623 | 155009268903 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a5b24043703b26e8--3d03fc36-d | 2026-12-18 00:34:41 PT |
| 50260135995 | 155016472301 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-xq3rqRemRSwzK | 2026-12-18 00:49:46 PT |
| 50260135995 | 155016472642 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-tLEJZuSvVbVXQ | 2026-12-18 00:49:58 PT |
| 50263107690 | 155026387410 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-kqc77zS9ailzc | 2026-12-18 01:08:13 PT |
| 50263107690 | 155026387791 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-rJGPrvlbMbCqR | 2026-12-18 01:09:03 PT |
| 50265071766 | 155032968259 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-KCqsW7HwnNjZZ | 2026-12-18 01:22:02 PT |
| 50265071766 | 155032968799 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-fXv6afXrrs45V | 2026-12-18 01:22:10 PT |
| 50267504435 | 155041157026 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-AvDPHWhiztI2z | 2026-12-18 01:37:46 PT |
| 50267504435 | 155041157576 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-QbENr62lu9Uu4 | 2026-12-18 01:38:00 PT |
| 50269751855 | 155048784342 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-r5NPcU0Co01ed | 2026-12-18 01:49:25 PT |
| 50269751855 | 155048785170 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-TQv9oOPFEeW5F | 2026-12-18 01:54:20 PT |
| 50272773501 | 155059057394 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0f69cb74bdbfeb035--98fa212a-0 | 2026-12-18 02:07:31 PT |
| 50272773501 | 155059057799 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-06c2c269cdfabdc47--94b8979b-8 | 2026-12-18 02:07:32 PT |
| 50274688566 | 155065511608 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-FD6iHqlRaEmz0 | 2026-12-18 02:19:23 PT |
| 50274688566 | 155065512266 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-M2vhaSenuP9X9 | 2026-12-18 02:19:25 PT |
| 50277210261 | 155074060058 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Kj6A1EfMI33VL | 2026-12-18 02:34:26 PT |
| 50277210261 | 155074060592 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-gWacDCUv6H0wn | 2026-12-18 02:35:25 PT |
| 50279494818 | 155081863674 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0fb499fcef6797796--e0609faf-4 | 2026-12-18 02:48:59 PT |
| 50279494818 | 155081864196 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0efa886bdb55b850d--92290592-5 | 2026-12-18 02:49:00 PT |
| 50282360355 | 155091572214 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-bJhkcBm5J0T87 | 2026-12-18 03:12:15 PT |
| 50282360355 | 155091572560 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-GDLzF4FqeFYdW | 2026-12-18 03:12:16 PT |
| 50284332036 | 155098295627 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-00c0b2d59a8dea854--7f69aad8-f | 2026-12-18 03:19:08 PT |
| 50284332036 | 155098295847 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-008bac69893d78dbb--9571dd78-e | 2026-12-18 03:19:08 PT |
| 50286795040 | 155106650261 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-iv48cQr31jvxf | 2026-12-18 03:36:21 PT |
| 50286795040 | 155106650928 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-uYz5gTN2s2BlC | 2026-12-18 03:39:34 PT |
| 50289041975 | 155114242153 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-vI4DnWIPeeXR6 | 2026-12-18 03:52:09 PT |
| 50289041975 | 155118240676 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-vI4DnWIPeeXR6 | 2026-12-18 03:52:09 PT |
| 50289041975 | 155114242450 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-mini-light-FLx884BxDsEXd | 2026-12-18 03:52:55 PT |
| 50289041975 | 155118237785 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-g7FRYxSD8uWzY | 2026-12-18 03:56:32 PT |
| 50292343871 | 155125387001 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-SUQOR4Ap47bcM | 2026-12-18 04:10:03 PT |
| 50292343871 | 155125387246 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-rlA49XvV4NJTV | 2026-12-18 04:10:43 PT |
| 50294427459 | 155132424337 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ICctIqNySq1B3 | 2026-12-18 04:23:17 PT |
| 50294427459 | 155132424626 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-byik35CNtFLNm | 2026-12-18 04:25:37 PT |
| 50296595144 | 155139770195 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-09a3f871638f53164--bc33aa5a-f | 2026-12-18 04:36:41 PT |
| 50296595144 | 155139770707 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-089bc7fe6dfcfbd9b--0d108aca-5 | 2026-12-18 04:36:41 PT |
| 50298545354 | 155146407981 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-zxaXAdmBy4Zsp | 2026-12-18 04:49:39 PT |
| 50298545354 | 155146408579 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XoREcRChuiVXN | 2026-12-18 04:51:51 PT |
| 50301551778 | 155156552802 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-N8icQECsIKwPv | 2026-12-18 05:07:26 PT |
| 50301551778 | 155156553413 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-Cq50a5CvPnZnW | 2026-12-18 05:11:47 PT |
| 50303501494 | 155163219882 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-UmVhEBGoeeevC | 2026-12-18 05:18:47 PT |
| 50303501494 | 155163220251 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-mini-light-9AsK0gHm58FZN | 2026-12-18 05:18:57 PT |
| 50306132257 | 155172243194 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-N8VYjaSf7kuNt | 2026-12-18 05:34:57 PT |
| 50306132257 | 155172243796 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-BnazryEpt1LXo | 2026-12-18 05:36:32 PT |
| 50308478304 | 155180316178 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-hyewiBbPlB3QG | 2026-12-18 05:49:16 PT |
| 50308478304 | 155180316698 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-OtP7TQy8KsBOE | 2026-12-18 05:54:23 PT |
| 50311757312 | 155191537991 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-1eNSku26oE1gc | 2026-12-18 06:07:34 PT |
| 50311757312 | 155191538324 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-sW5hMST0L7x4z | 2026-12-18 06:07:41 PT |
| 50313883255 | 155198844837 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-5ue6f9z7T9X4l | 2026-12-18 06:21:46 PT |
| 50313883255 | 155198845361 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-tpI0E8FDHrfrw | 2026-12-18 06:22:37 PT |
| 50316733130 | 155208655084 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-019d2087e14723d43--c6e3be0b-7 | 2026-12-18 06:34:53 PT |
| 50316733130 | 155208655591 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0608d26a766f5a28f--c3cd0476-d | 2026-12-18 06:34:54 PT |
| 50319237252 | 155217376739 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-nnoN7mUZZ6X6b | 2026-12-18 06:51:07 PT |
| 50319237252 | 155217377299 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-v8ZV6eV2P10Rm | 2026-12-18 06:52:37 PT |
| 50322733791 | 155229542366 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0a2e90cd8f353ecfd--6200703b-c | 2026-12-18 07:07:22 PT |
| 50322733791 | 155229543153 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-06340e977210cf100--b8f59564-0 | 2026-12-18 07:07:23 PT |
| 50324953986 | 155237297828 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-W4fIqRCZrwl9Q | 2026-12-18 07:22:23 PT |
| 50324953986 | 155237298289 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-dj1GsrozRGXJF | 2026-12-18 07:22:48 PT |
| 50328011915 | 155247930142 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-057f2904640e2aafa--a7c2f9ce-4 | 2026-12-18 07:34:56 PT |
| 50328011915 | 155247930581 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0271979b538ca3e64--2ee2f62f-a | 2026-12-18 07:34:56 PT |
| 50330623544 | 155256999956 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-prL0L8OMHIpaU | 2026-12-18 07:59:00 PT |
| 50330623544 | 155257000720 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-oKOxMstSOskFN | 2026-12-18 08:00:57 PT |
| 50334454147 | 155270440429 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08578d1e70d682935--24b81f1a-a | 2026-12-18 08:08:49 PT |
| 50334454147 | 155270441007 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0118ebb39829166dc--f348b301-e | 2026-12-18 08:08:56 PT |
| 50336433892 | 155277342847 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-pNUuzrxFZy1Lr | 2026-12-18 08:22:31 PT |
| 50336433892 | 155277342490 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-pKLtZk1BkUSRl | 2026-12-18 08:22:56 PT |
| 50339499975 | 155287954867 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0034df275307f220b--938753b6-8 | 2026-12-18 08:34:50 PT |
| 50339499975 | 155287955199 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-08feeaf182274973a--4428c322-c | 2026-12-18 08:34:50 PT |
| 50342144605 | 155297234545 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-088073eabe794d7b6--405ced32-b | 2026-12-18 08:48:52 PT |
| 50342144605 | 155297235376 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-02a6aee0be8178bb2--e1efca32-6 | 2026-12-18 08:51:00 PT |
| 50345509305 | 155308912542 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-ppZQLcLaBv0qX | 2026-12-18 09:07:35 PT |
| 50345509305 | 155308913233 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-mini-light-lbspYsYIKKiJM | 2026-12-18 09:15:05 PT |
| 50347858418 | 155317068446 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-067cb2ba0f9f393a9--404931e6-e | 2026-12-18 09:19:04 PT |
| 50347858418 | 155317068900 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-07971a5f33ff53974--4f3bbc78-5 | 2026-12-18 09:19:04 PT |
| 50350779475 | 155327167303 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-dBvUBpqx43Pq9 | 2026-12-18 09:37:33 PT |
| 50350779475 | 155327167714 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-8u5PwfhgAYRre | 2026-12-18 09:38:25 PT |
| 50353479181 | 155336567961 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e288fa7e83ff7063--e529946c-9 | 2026-12-18 09:49:06 PT |
| 50353479181 | 155336568483 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0efc30ef4b7800f8f--3aa35a44-d | 2026-12-18 09:49:06 PT |
| 50357345046 | 155350065368 | schedule | call / sweep | success | `["self-hosted","bureau-light"]` | bureau-studio-light-QyMTYiOU1j4CD | 2026-12-18 10:12:58 PT |
| 50357345046 | 155350064900 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-9p9BR4OovjXpm | 2026-12-18 10:17:36 PT |
| 50359426241 | 155357284056 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0b3fdea6fc309d7b8--fe0b0413-2 | 2026-12-18 10:21:23 PT |
| 50359426241 | 155357284615 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0bca401c872583337--fae3589a-1 | 2026-12-18 10:21:23 PT |
| 50361879567 | 155365755618 | schedule | call / sweep | failure | `["self-hosted","bureau-light"]` | bureau-studio-light-66hyqFpf3BtpK | 2026-12-18 10:35:21 PT |
| 50361879567 | 155365756142 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XVE9rs3vDqCBo | 2026-12-18 10:44:13 PT |
| 50361879567 | 155373099595 | schedule | call / arm | success | `["self-hosted","bureau-light"]` | bureau-studio-light-XVE9rs3vDqCBo | 2026-12-18 10:44:13 PT |
| 50361879567 | 155373097161 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e85e591a675bbb53--04b6c1c7-2 | 2026-12-18 10:46:10 PT |
| 50364481591 | 155374863555 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-033e65fb464e3e789--05a81ed8-9 | 2026-12-18 10:49:06 PT |
| 50364481591 | 155374864287 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-023e5340731de65c2--46b66613-7 | 2026-12-18 10:49:06 PT |
| 50367637826 | 155385863940 | schedule | call / arm | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0e4b4629abab91cee--ecc19728-6 | 2026-12-18 11:06:32 PT |
| 50367637826 | 155385864293 | schedule | call / sweep | success | `["runs-on/runner=2cpu-linux-arm64"]` | runs-on--i-0eeb2468e933cc3e6--f6163edc-b | 2026-12-18 11:06:32 PT |
| 50369973152 | 155394006510 | schedule | call / arm | none yet (queued) | `["self-hosted","bureau-light"]` | — | 2026-12-18 11:18:58 PT |
| 50369973152 | 155394007087 | schedule | call / sweep | none yet (queued) | `["self-hosted","bureau-light"]` | — | 2026-12-18 11:18:58 PT |

## Appendix B — row 7, heavy jobs of runs that reference a moved file

| repository | run | event | references | job | conclusion | labels | runner name | started |
| -- | -- | -- | -- | -- | -- | -- | -- | -- |
| dreadnought-foundry/agent-bureau | 50278353894 | repository_dispatch | `dreadnought-foundry/bureau-pipeline/.github/workflows/proof-task.yml@stable` | call / bureau-card: DRE-9108 | success | `["runs-on/runner=4cpu-linux-arm64/spot=false"]` | runs-on--i-0b65067bd2c1c1d3a--d8c5a820-e | 2026-12-18 02:41:49 PT |
| dreadnought-foundry/agent-bureau | 50362768027 | workflow_run | `dreadnought-foundry/bureau-pipeline/.github/workflows/release-train.yml@stable` | call / Release console | success | `["self-hosted","bureau-heavy"]` | bureau-studio-qH78fCWvdIeBl | 2026-12-18 10:54:44 PT |
| dreadnought-foundry/agent-bureau | 50370239069 | pull_request | `dreadnought-foundry/bureau-pipeline/.github/workflows/verify.yml@stable` | call / verify | success | `["runs-on/runner=4cpu-linux-arm64/spot=false"]` | runs-on--i-033d31a6cbb4b8224--fab68f38-4 | 2026-12-18 11:20:45 PT |
| dreadnought-foundry/foundry | 50359415381 | repository_dispatch | `dreadnought-foundry/bureau-pipeline/.github/workflows/proof-task.yml@stable` | call / bureau-card: DRE-11294 | success | `["runs-on/runner=4cpu-linux-arm64/spot=false"]` | runs-on--i-083530502e4afc236--7d7f9a2f-2 | 2026-12-18 10:21:16 PT |
| dreadnought-foundry/foundry | 50368396739 | workflow_run | `dreadnought-foundry/bureau-pipeline/.github/workflows/release-train.yml@stable` | call / Release keel | success | `["self-hosted","bureau-heavy"]` | bureau-studio-WYSTNqwHBNGzi | 2026-12-18 11:11:38 PT |
| dreadnought-foundry/portico | 50358185007 | workflow_run | `dreadnought-foundry/bureau-pipeline/.github/workflows/release-train.yml@stable` | call / Release portals | success | `["self-hosted","bureau-heavy"]` | bureau-studio-69nqd8hQMvRG3 | 2026-12-18 10:20:02 PT |

## Appendix C — row 8, every private roster repository

Reading window 2026-12-17 11:21:12 to 2026-12-18 11:21:12 PT; baseline window 2026-12-15 11:16:29 to 2026-12-16 11:16:29 PT. Every job of every `.github/workflows/reconcile.yml` run was read, whatever its conclusion.

| repository | visibility | jobs read (reading window) | with a `ubuntu-`/`windows-`/`macos-` label | jobs read (baseline window) | with such a label |
| -- | -- | -- | -- | -- | -- |
| dreadnought-foundry/agent-bureau | private | 254 | 0 | 320 | 0 |
| dreadnought-foundry/agent-bureau-demo | private | 195 | 0 | 170 | 0 |
| dreadnought-foundry/portico | private | 205 | 0 | 208 | 0 |
| dreadnought-foundry/foundry | private | 242 | 0 | 254 | 0 |
| dreadnought-foundry/handover-sandbox | private | 200 | 0 | 178 | 50 |
| dreadnought-foundry/pause-sandbox | private | 195 | 0 | 174 | 48 |
| dreadnought-foundry/onboard-sandbox-6 | private | 190 | 0 | 172 | 48 |
| dreadnought-foundry/deploy-trial | private | 201 | 0 | 182 | 50 |
| dreadnought-foundry/onboard-sandbox-7 | private | 200 | 0 | 176 | 48 |
| dreadnought-foundry/deploy-trial-sandbox | private | 198 | 0 | 186 | 50 |
| dreadnought-foundry/drydock | private | 202 | 0 | 232 | 92 |
| dreadnought-foundry/quartermaster | private | 398 | 0 | 0 | 0 |
| dreadnought-foundry/test-sandbox-trial | private | 381 | 0 | 0 | 0 |
| dreadnought-foundry/bridge | private | 55 | 0 | 0 | 0 |
| **repositories with at least one such job** | | | **0** | | **7** |

## Appendix D — runner values quoted from agent-bureau at `3dd94e3bbf23cca05a104021a4ea1b1d72129648`

`scaffold/customer-repo/.github/workflows/ci.yml:26` (job `check`, HEAVY):

```
    runs-on: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=4cpu-linux-arm64/spot=false"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-4vcpu-ubuntu-2404-arm"]' || '["self-hosted","bureau-heavy"]') }}
```

`scaffold/customer-repo/.github/workflows/ci.yml:113` (job `pipeline-guard`, LIGHT):

```
    runs-on: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=2cpu-linux-arm64"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-2vcpu-ubuntu-2404-arm"]' || '["self-hosted","bureau-light"]') }}
```

`scaffold/customer-repo/.github/workflows/deploy-rehearsal.yml:51` (job `rehearse`, HEAVY):

```
    runs-on: ${{ fromJSON((github.event.repository.visibility == 'public' || github.repository == 'dreadnought-foundry/bureau-pipeline' || github.repository == 'dreadnought-foundry/bureau-harness') && '["ubuntu-latest"]' || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && '["runs-on/runner=4cpu-linux-arm64/spot=false"]' || vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && '["blacksmith-4vcpu-ubuntu-2404-arm"]' || '["self-hosted","bureau-heavy"]') }}
```

The other 11 workflow files under `scaffold/` hold no `runs-on` line.

The Intel Docker build job, `.github/workflows/console-release.yml:45` (job `release`, `Build & Push → ECR`), identical to the block agent-bureau #5158 quotes:

```yaml
    runs-on: >-
      ${{ fromJSON(github.event_name == 'push'
      && startsWith(fromJSON(vars.BUREAU_DOCKER_RUNS_ON || '["runs-on/runner=4cpu-linux-x64"]')[0], 'runs-on')
      && (fromJSON(vars.BUREAU_DOCKER_RUNS_ON || '["runs-on/runner=4cpu-linux-x64"]')[1]
      && format('["{0}","spot=false"]', join(fromJSON(vars.BUREAU_DOCKER_RUNS_ON || '["runs-on/runner=4cpu-linux-x64"]'), '","'))
      || format('["{0}/spot=false"]', fromJSON(vars.BUREAU_DOCKER_RUNS_ON || '["runs-on/runner=4cpu-linux-x64"]')[0]))
      || vars.BUREAU_DOCKER_RUNS_ON || '["runs-on/runner=4cpu-linux-x64"]') }}
```
