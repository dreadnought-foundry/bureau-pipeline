# PROOF record — DRE-9635: PROOF: each fleet prompt is sent from one copy in real runs, CI refuses a second copy, and the early-stop count is in the ADR (epic DRE-9617)

**Status: FAIL.**

## How this was recorded

- Proof run: `Proof Task` run 47720546588, attempt 1 —
  https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/47720546588 —
  dispatched as the first proof run. Observations taken 2026-12-06 16:10 PT to
  2026-12-06 16:13 PT; the record was committed at 16:15 PT.
- Released bureau-pipeline commit observed: `stable` =
  `790060acaf476a5489503edb329ab3e58fdb4370` (the merge of #1611, committed
  2026-12-06 04:15 PT). `.github/bureau/release.json` declares one surface,
  `pipeline-channel`, recorded by the `stable` tag over the whole repository.
  The release reader confirms that tag carries all four build merges:

  ```
  $ GH_TOKEN=$GH_READ_TOKEN python3 scripts/proof_release.py check --repo dreadnought-foundry/bureau-pipeline --merge DRE-9628:1602:413b72c… --merge DRE-9629:1606:ed62037… --merge DRE-9630:1608:ba0a76b… --merge DRE-9631:1609:74ee2b8…
  proof-release: ready — pipeline-channel (the whole repository): stable carries #1602 (413b72c) for DRE-9628
  proof-release: ready — pipeline-channel (the whole repository): stable carries #1606 (ed62037) for DRE-9629
  proof-release: ready — pipeline-channel (the whole repository): stable carries #1608 (ba0a76b) for DRE-9630
  proof-release: ready — pipeline-channel (the whole repository): stable carries #1609 (74ee2b8) for DRE-9631
  ```

- The build merges, read off their pull requests:

  | Card | Pull request | Merge commit | Merged |
  | -- | -- | -- | -- |
  | DRE-9628 | bureau-pipeline #1602 | `413b72c1f1807aa812e1207e6655332bce7b4be7` | 2026-12-05 15:06 PT |
  | DRE-9629 | bureau-pipeline #1606 | `ed6203709f462c2c3d030cefb80f77e43df10e61` | 2026-12-05 16:17 PT |
  | DRE-9630 | bureau-pipeline #1608 | `ba0a76b91a8204709899f0ad3ac8a0cd3ab1c80d` | 2026-12-05 18:12 PT |
  | DRE-9631 | bureau-pipeline #1609 | `74ee2b80c55495bf51161f7e870114792fff1453` | 2026-12-05 18:54 PT |
  | DRE-9632 | bureau-pipeline #1603 | `edf01ca508723bfa2d9216a280713689f3e263c2` | 2026-12-05 15:37 PT |
  | DRE-9634 | agent-bureau #4857 | `70491a423c840718010fe2cb07872956d5b1a597` | 2026-12-05 19:20 PT |
  | DRE-9637 | agent-bureau #4862 | `7a536995ccc2a60d3b16bc95b21c08912a1e7f67` | 2026-12-06 15:52 PT |

- Every `prompt_copies.py` command ran in a detached `git worktree` of the named
  commit, with that commit's own copy of the script.
- Which repos ride which ref, read off the callers: bureau-pipeline's
  `self-agent-task.yml` and `self-plan.yml` call the reusable workflows `@main`;
  agent-bureau's `agent-task.yml` and `plan.yml` call them `@stable`. Each run
  quoted below names the reusable workflow's commit from the run's own
  `referenced_workflows`.
- agent-bureau's `main` read at `7a536995ccc2a60d3b16bc95b21c08912a1e7f67`
  (committed 2026-12-06 15:52 PT).
- proof local run: none — no local run declared (`PROOF_LOCAL_STATUS=none`); no
  criterion on this card is a `Local screen:` row.

## Identities

- **github read** — `proof identity: github read — app agent-bureau-bot-2, owner dreadnought-foundry, permissions contents:read actions:read pull-requests:read metadata:read (variables:read not granted to this installation)`.
  Used for every GitHub read in this record: the tags and the release file, the
  pull requests, the `Pipeline Tests`, `Agent Task` and `Agent Plan` runs and
  their jobs' steps in bureau-pipeline and agent-bureau, and the ADR on
  agent-bureau's `main`.
  The one refused write:

  ```
  $ GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-47720546588 -f sha=14eb597754dcc1402634e8af707c0ac40a6ce55e
  {"message":"Resource not accessible by integration","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"403"}gh: Resource not accessible by integration (HTTP 403)
  ```

  No ref was made.
- **github write** — `GH_TOKEN`, the worker token, used only to push the branch
  `agent/DRE-9635-proof-record`. It was not used to observe anything.
- **linear** — `LINEAR_API_KEY`, the fleet key. Writes: the `⏳` heartbeats on
  DRE-9635 and the closing `agent-actor` marker. Reads: the descriptions of
  DRE-9633 and DRE-9637 (each served by the read door, which printed no
  `linear-calls:` line), the state of DRE-9633 (`Done`), and one roster read
  made by `name_redact.py guard` when it checked this record.
  linear requests: 6 of 40 when this record was committed, summed from the
  `linear-calls:` lines: four heartbeats, one state read and one roster read.
  The `⏳ 5/5 record pushed` heartbeat and the actor marker follow the push.
  The name guard printed `name-guard: dry — roster unreadable: github members`
  and exited 0.
- **aws** — `proof identity: aws — none, PROOF_ROLE_ARN not provided`.
  aws: none. No criterion on this card needs it.
- **console proof-reader** — not used. This card names no `Sandbox press:`, and
  this run made no press.
- No scratch state was created.

## Criteria

| Criterion | Result |
| -- | -- |
| At the released bureau-pipeline commit carrying DRE-9628, DRE-9629, DRE-9630 and DRE-9631, `python3 scripts/prompt_copies.py check` exits 0 with the line `prompt-copies: 0 copies across <N> prompt steps`, and `python3 scripts/prompt_copies.py list` shows 9 steps as `alias`. The record quotes both outputs with the commit sha. | Met. At `stable` = `790060acaf476a5489503edb329ab3e58fdb4370`, which carries all four merges (above): `python3 scripts/prompt_copies.py check` printed `prompt-copies: 0 copies across 32 prompt steps` and exited 0. `python3 scripts/prompt_copies.py list` exited 0 and printed 32 `prompt-step:` lines. These 9 are `alias`: `agent-task.yml \| execute \| Implement card (retry 1) \| 6a41bc9e2b95 \| alias`; `agent-task.yml \| execute \| Implement card (retry 2) \| 6a41bc9e2b95 \| alias`; `plan.yml \| plan \| Plan epic — on the next rung \| fbb2149be99c \| alias`; `plan.yml \| plan \| Re-plan after send-back — on the next rung \| d35676a5000b \| alias`; `plan.yml \| plan \| Re-plan after the second critic sent it back — on the next rung \| 746347c8a8b2 \| alias`; `plan.yml \| plan \| Roll-up route — split into child epics — on the next rung \| 7325a81daa63 \| alias`; `proof-task.yml \| execute \| Implement proof card (retry 1) \| 71084fe2841f \| alias`; `proof-task.yml \| execute \| Implement proof card (retry 2) \| 71084fe2841f \| alias`; `verify.yml \| verify \| Verifier run (retry) \| 6e106eff28a5 \| alias`. Each alias has the same hash as the step it repeats. The other 23 lines read `written`. The full `list` output is quoted under "Command output", below. |
| For each of DRE-9629's and DRE-9630's merge commits on bureau-pipeline's `main` (call it `<M>`), in a checkout of `<M>`, `python3 scripts/prompt_copies.py compare --base <M>^1` exits 0 with `0 changed, 0 added, 0 removed` on its closing line. Each comparison spans that one merge and nothing else, so another card's edit to some other prompt step cannot show up as `changed`. The record quotes both closing lines and names each `<M>` and its first parent. | Met. DRE-9629: `<M>` = `ed6203709f462c2c3d030cefb80f77e43df10e61` (merge of #1606), first parent `edf01ca508723bfa2d9216a280713689f3e263c2`. In a checkout of `<M>`, `python3 scripts/prompt_copies.py compare --base ed6203709f462c2c3d030cefb80f77e43df10e61^1` exited 0 with closing line `prompt-compare: 32 identical, 0 changed, 0 added, 0 removed`. DRE-9630: `<M>` = `ba0a76b91a8204709899f0ad3ac8a0cd3ab1c80d` (merge of #1608), first parent `0e90a3b6243070878d78863cb07f6bcd6d5e662e`. The same command with `--base ba0a76b91a8204709899f0ad3ac8a0cd3ab1c80d^1` exited 0 with closing line `prompt-compare: 32 identical, 0 changed, 0 added, 0 removed`. The script reads the base through `git ls-tree` and `git show <ref>:.github/workflows/<file>` (`steps_at`, lines 191–198 at `ed62037`), so it compares the first parent's committed workflows and not the working tree. As a control, `check` at DRE-9629's first parent `edf01ca` printed 9 `prompt-copy:` lines, one for each step that is an `alias` at `stable`. |
| A `Pipeline Tests` run on bureau-pipeline's `main`, at or after DRE-9631's merge commit, shows its step `Fleet prompts are held once` concluded `success`. The record quotes the run id, its head sha and the step's conclusion, read with the proof identity's `actions: read`. | Met. Run 47600555818 (`Pipeline Tests`, `.github/workflows/tests.yml`, event `push`, branch `main`, created 2026-12-05 18:54 PT, conclusion `success`), head sha `74ee2b80c55495bf51161f7e870114792fff1453`. That is DRE-9631's merge commit itself. Its job 145933220360 `scripts unit tests` has step 16 `Fleet prompts are held once`: status `completed`, conclusion `success`, completed 2026-12-05 19:16 PT. Read as `GH_TOKEN=$GH_READ_TOKEN gh api repos/dreadnought-foundry/bureau-pipeline/actions/runs/47600555818/jobs`. The same step also concluded `success` in run 47648230092 at the released commit `790060acaf476a5489503edb329ab3e58fdb4370` (job 146084544048, step 16, created 2026-12-06 04:15 PT). In `tests.yml` the step runs `python3 scripts/prompt_copies.py check`. The job log download came back empty (99 bytes), so this row rests on the step's conclusion as the Actions API gives it. |
| An `Agent Task` run in bureau-pipeline or agent-bureau, created after DRE-9629 merged, shows its `Implement card` step concluded `success`. The record quotes the run id, its creation time in PT and the step's conclusion. | Met. bureau-pipeline run 47641814920 (`Agent Task`, `.github/workflows/self-agent-task.yml`, event `repository_dispatch`, conclusion `success`) was created 2026-12-06 03:04 PT. DRE-9629 merged 2026-12-05 16:17 PT. The run called `dreadnought-foundry/bureau-pipeline/.github/workflows/agent-task.yml@main` at `74ee2b80c55495bf51161f7e870114792fff1453`, which carries DRE-9629. Job 146057682767 `call / bureau-card: DRE-9690` has step 30 `Implement card` concluded `success`. Steps 33 `Implement card (retry 1)` and 36 `Implement card (retry 2)` were `skipped`. A second run agrees: 47713921512, created 2026-12-06 15:04 PT, at the released commit `790060ac…`, job 146285694239 `call / bureau-card: DRE-9682`, step 30 `Implement card` `success`. |
| An `Agent Plan` run in bureau-pipeline or agent-bureau, created after DRE-9630 merged, shows its `Plan epic` step concluded `success`. The record quotes the run id, its creation time in PT and the step's conclusion. | Met. bureau-pipeline run 47602811498 (`Agent Plan`, `.github/workflows/self-plan.yml`, event `repository_dispatch`, conclusion `success`) was created 2026-12-05 19:21 PT. DRE-9630 merged 2026-12-05 18:12 PT. The run called `dreadnought-foundry/bureau-pipeline/.github/workflows/plan.yml@main` at `74ee2b80c55495bf51161f7e870114792fff1453`, which carries DRE-9630. Job `call / bureau-card: DRE-9620` has step `Plan epic` concluded `success` and `Plan epic — on the next rung` `skipped`. A second run agrees: 47609195759, created 2026-12-05 20:38 PT, same reusable commit, same card, `Plan epic` `success`. I read 24 completed `Agent Plan` runs created after the merge, 21 in bureau-pipeline and 3 in agent-bureau. In the other 22, `Plan epic` was `skipped` (those runs took other plan steps). |
| On agent-bureau's `main`, `architecture/decisions/adr-prompting-opus-5-5-and-fable-5-2.md` has two status lines. Its D6 entry names DRE-9628, DRE-9629, DRE-9630 and DRE-9631, with the 9-to-0 copy count. Its D1 entry gives, as numbers, how many Claude Opus 5.5 build runs ended with no pull request, no hand-back and no escalation, how many of those announce a next step without taking it, and the token cost of taking the measurement, and it names DRE-9632 and DRE-9633. The record quotes both lines and the agent-bureau commit sha it read. | Not met. history: the ADR on agent-bureau's `main` at `7a536995ccc2a60d3b16bc95b21c08912a1e7f67` (2026-12-06 15:52 PT; the file's last change is `6f2d83b7`, 2026-12-06 15:44 PT) records the measurement taken and posted on DRE-9617 at 2026-12-06 3:22 PM PT. In it, a Claude session's token cost of taking that measurement is recorded as not measured, and a re-run reads the same file. What is there: D6's status line `**Status 2026-12-05: the first half — one copy of each prompt — is adopted in` / `` `bureau-pipeline` (epic DRE-9617). The second half, consolidating the planner's `` / `prompt, is not adopted by that epic.**`. D6 names DRE-9628, DRE-9629, DRE-9630 and DRE-9631 and gives the count: “Before: 9 of them were written-out copies of another step's prompt … After: 0.” D1's status line: `**Status 2026-12-06: the measurement below is taken.** The early-stop census` / `built in DRE-9632 was run by the operator over the kept run logs (DRE-9633),`. It names DRE-9632 and DRE-9633. D1 also quotes the census line: “ended with no exit 414 · announce a next step without taking it 0 · model tokens spent by the census 0”. `scripts/early_stop_census.py` counts an exit as a `gh pr create` that returned a pull request URL or a written note file, so 414 is the no-pull-request, no-hand-back, no-escalation count. What is missing: the token cost of taking the measurement as a number. D1's cost line reads “measurement cost: the census spent 0 model tokens (the script calls no model). A Claude session took the measurement for the operator: it synced the logs, ran the script and posted this. That session's tokens and dollars were not measured, because the session cannot read its own spend.” By its own words, the 0 covers the script only, and the session that took the measurement gave no number. DRE-9633's contract asked that line for "the tokens and dollars any Claude session spent while taking it, or `none` when no session was used." The file also carries a third status line, the ADR's own header `**Status:** Proposed 2026-11-19 (DRE-9322).`, beside D1's and D6's. |

## Command output

`python3 scripts/prompt_copies.py list` at `790060acaf476a5489503edb329ab3e58fdb4370` (exit 0):

```
prompt-step: agent-fix.yml | fix | Fix | d4abecfb13b5 | written
prompt-step: agent-task.yml | execute | Implement card | 6a41bc9e2b95 | written
prompt-step: agent-task.yml | execute | Implement card (retry 1) | 6a41bc9e2b95 | alias
prompt-step: agent-task.yml | execute | Implement card (retry 2) | 6a41bc9e2b95 | alias
prompt-step: alarm-repair.yml | repair | Repair the alarm | 3256938472b7 | written
prompt-step: groomer.yml | verify | Verify the card against main | cf88ff1b335d | written
prompt-step: medic.yml | diagnose | Diagnosis agent | edc840a442d8 | written
prompt-step: model-trial.yml | trial | Trial the candidate model | 0305f6dd50ad | written
prompt-step: operator-agent.yml | decide | Read the cards | a5115eced62d | written
prompt-step: operator-agent.yml | do | Plan the step | 1ed2f0b1eb8f | written
prompt-step: plan.yml | plan | Pre-approval critic — the one-off exit | f18819f40e02 | written
prompt-step: plan.yml | plan | One-off revision — the planner answers the critic | d05f5f424625 | written
prompt-step: plan.yml | plan | Plan epic | fbb2149be99c | written
prompt-step: plan.yml | plan | Plan epic — on the next rung | fbb2149be99c | alias
prompt-step: plan.yml | plan | First critic — round 1 (before the CEO reads it) | fcf0a28805dc | written
prompt-step: plan.yml | plan | Re-plan after send-back | d35676a5000b | written
prompt-step: plan.yml | plan | Re-plan after send-back — on the next rung | d35676a5000b | alias
prompt-step: plan.yml | plan | First critic — round 2 | f2c3ff26a59a | written
prompt-step: plan.yml | plan | Second critic — review (before Green Light) | cd951f9a38f6 | written
prompt-step: plan.yml | plan | Re-plan after the second critic sent it back | 746347c8a8b2 | written
prompt-step: plan.yml | plan | Re-plan after the second critic sent it back — on the next rung | 746347c8a8b2 | alias
prompt-step: plan.yml | plan | Roll-up route — split into child epics | 7325a81daa63 | written
prompt-step: plan.yml | plan | Roll-up route — split into child epics — on the next rung | 7325a81daa63 | alias
prompt-step: proof-task.yml | execute | Implement proof card | 71084fe2841f | written
prompt-step: proof-task.yml | execute | Implement proof card (retry 1) | 71084fe2841f | alias
prompt-step: proof-task.yml | execute | Implement proof card (retry 2) | 71084fe2841f | alias
prompt-step: qa-review.yml | review | Critic review | 5f6f4de53481 | written
prompt-step: qa-review.yml | review | Critic review (retry) | 83516a211317 | written
prompt-step: red-main-repair.yml | repair | Repair agent | dfea4dd6c460 | written
prompt-step: triage-repair.yml | repair | Repair the card | b911973fbbeb | written
prompt-step: verify.yml | verify | Verifier run | 6e106eff28a5 | written
prompt-step: verify.yml | verify | Verifier run (retry) | 6e106eff28a5 | alias
```

`python3 scripts/prompt_copies.py check` at DRE-9629's first parent `edf01ca508723bfa2d9216a280713689f3e263c2`, the control for the second row:

```
prompt-copy: agent-task.yml | Implement card (retry 1) | repeats agent-task.yml | Implement card
prompt-copy: agent-task.yml | Implement card (retry 2) | repeats agent-task.yml | Implement card
prompt-copy: plan.yml | Plan epic — on the next rung | repeats plan.yml | Plan epic
prompt-copy: plan.yml | Re-plan after send-back — on the next rung | repeats plan.yml | Re-plan after send-back
prompt-copy: plan.yml | Re-plan after the second critic sent it back — on the next rung | repeats plan.yml | Re-plan after the second critic sent it back
prompt-copy: plan.yml | Roll-up route — split into child epics — on the next rung | repeats plan.yml | Roll-up route — split into child epics
prompt-copy: proof-task.yml | Implement proof card (retry 1) | repeats proof-task.yml | Implement proof card
prompt-copy: proof-task.yml | Implement proof card (retry 2) | repeats proof-task.yml | Implement proof card
prompt-copy: verify.yml | Verifier run (retry) | repeats verify.yml | Verifier run
```
