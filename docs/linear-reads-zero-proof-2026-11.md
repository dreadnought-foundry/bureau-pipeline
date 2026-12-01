# PROOF record — DRE-9257: PROOF: the fleet's read fallbacks are read over one weekday working hour after every fix in this epic is live (epic DRE-9178)

**Status: FAIL.**

## How this was recorded

- Run: Proof Task run 46671730810, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46671730810, dispatched 2026-12-01 06:48 PT ("re-run of the record on its branch at 8e99f19", re-run 1 of 2). The record branch `agent/DRE-9257-proof-record` was on the remote at `8e99f19`, so this run checked it out, merged `main` into it (already up to date) and amended this record in a new commit. Every row was read again. This run's reads were made between 2026-12-01 06:50 PT and 07:07 PT.
- The second reading was Proof Task run 46660902056, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46660902056, between 2026-12-01 05:53 PT and 06:42 PT at the same commit. The first reading was Proof Task run 46552598159, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46552598159, between 2026-11-30 17:21 PT and 17:40 PT at `2e892ba7a5b52a61c9570ae1c400a1dc9bf14763`. Where a row below names an earlier run's numbers, it says so.
- Commit observed and run from: `060142e9c7c164354f302f1f9cd39063e1b35f45`. This is `main` and also the commit bureau-pipeline's `stable` tag points at, read again at 2026-12-01 06:50 PT. The budget checks ran from a clean worktree of that commit.
- The hour read: 2026-11-30 13:00–14:00 PT, a Monday. It is named on the first line of the operator's reading comment on DRE-9256, which is unchanged since the first reading.
- Every time below is Pacific. The one exception is the hour's UTC name, which the criterion asks for.
- `proof local run:` none. `PROOF_LOCAL_STATUS` was `none`, and no row here is a `Local screen:` row.
- The epic's id, DRE-9178, comes from `docs/work-that-sits-moves-proof-2026-11.md` on `main`, which quotes the sweep's `promotion-wait` line naming DRE-9250's epic. No Linear command this run holds reads a card's parent.

## Identities

- **GitHub, observed: `GH_READ_TOKEN`.** Every GitHub read below was made as this token (`GH_TOKEN=$GH_READ_TOKEN gh …`). That covers `gh api` for the tag, the compares, the workflow files and the run logs (`actions/runs/<id>/logs`), plus `gh pr list`, `gh run list`, `gh run view --json` and `gh run view --log`. It read the nine dreadnought-foundry repos of `config/repo-map.json`. It read nothing in `atlas` or `deltasolv`: those rows are read off the operator's posted table only. The token's installation allows 5,500 requests an hour. The previous run spent them all by 06:08 PT. This run found 2,719 left at 07:01 PT, short of the 2,958 repair-run logs, so the repair row says which logs this run read and which the previous run read.
  - The refused write: `GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-46671730810 -f sha=060142e9c7c164354f302f1f9cd39063e1b35f45`, made at 2026-12-01 07:07 PT. GitHub answered `{"message":"Resource not accessible by integration",…,"status":"403"}` (`gh: Resource not accessible by integration (HTTP 403)`). A read of `git/ref/heads/proof-write-probe-46671730810` afterwards answered `404`, so no ref was created.
- **GitHub, written: `GH_TOKEN`.** This token was used only to fetch and push this record's branch. It made no observation and touched no pull request.
- **Linear: `LINEAR_API_KEY`.** It was used for reads and this run's own heartbeats and marker, and nothing else. The reads were `dump-comments` for DRE-9257 (this card's own thread, to read why the run was dispatched), `state-of` for DRE-9250 to DRE-9255 and `dump-comments` for DRE-9256. The writes were the `⏳ n/5` heartbeats and the `actor` marker on DRE-9257. Each `state-of`, each heartbeat and the DRE-9257 `dump-comments` printed `linear-calls: 1 request(s) this run`; that `dump-comments` fell back (`read-fallback: reader="Proof Task / execute / linear_ops.py" read=cards reason=older-than-needed`). The DRE-9256 `dump-comments` was served by the read door (`linear-door: … served=1 fallbacks=-`) and printed no `linear-calls:` line. The name guard was run over this record once (`name_redact.py guard --text-file … --owner dreadnought-foundry`). It printed `linear-calls: 1 request(s) this run` and its verdict, `name-guard: dry — roster unreadable: github members`, so this record was also checked by hand for names. The pre-push name guard makes one request on this run's one push. Counted that way, with the `⏳ 4/5` and `⏳ 5/5` heartbeats and the marker, the total is `linear requests: 15 of 40`.
- **aws: none.** No proof role is provided by this repo, and no row needed one.
- **Console proof-reader: none.** No criterion is a `Sandbox press:` row, and this checkout holds no `scripts/console_proof_reader.py`. No press was made, and no scratch state was created.

## Criteria

| Criterion | Result |
| -- | -- |
| Release: for each of DRE-9250, DRE-9251, DRE-9252, DRE-9253, DRE-9254 and DRE-9255, the record names its state as `state-of` reads it (`Done`) and its merged pull request in bureau-pipeline, read with `gh pr list --repo dreadnought-foundry/bureau-pipeline --state merged --search DRE-<n> --json number,url,headRefName,mergeCommit,mergedAt` and taken as the one whose head branch opens `agent/DRE-<n>-`. It gives that pull request's `mergedAt` in PT. It names the commit the `stable` tag points at, read with `gh api repos/dreadnought-foundry/bureau-pipeline/git/ref/tags/stable`, and for each merge commit the `status` of `gh api repos/dreadnought-foundry/bureau-pipeline/compare/<merge commit>...<stable commit>`, `ahead` or `identical`. | Met. `stable` points at `060142e9c7c164354f302f1f9cd39063e1b35f45` (`gh api …/git/ref/tags/stable`, read 2026-12-01 06:50 PT). This run read every value below again, `state-of`, `gh pr list` and the compares, between 06:50 and 06:51 PT, and each was the same as the previous reading's. DRE-9250: `state-of` `Done`, #1513 `agent/DRE-9250-read-door-asks-again`, merged 2026-11-12 16:40 PT, merge commit `7ac2ec1710b03c0609e3939455c2985170adda27`, compare `ahead` (ahead_by 95). DRE-9251: `Done`, #1512 `agent/DRE-9251-settle-alert-every-step`, merged 2026-11-12 15:28 PT, `983169757d8bc28954b65b3c70a4c0cc5937581f`, `ahead` (102). DRE-9252: `Done`, #1514 `agent/DRE-9252-build-read-token-broker`, merged 2026-11-12 17:40 PT, `6882d943739050f2b0a0ca31cb9197478a88edc1`, `ahead` (75). DRE-9253: `Done`, #1515 `agent/DRE-9253-proof-verify-read-broker`, merged 2026-11-12 17:06 PT, `cd776d106f2960b1f5620c324898400bfd43e671`, `ahead` (83). DRE-9254: `Done`, #1516 `agent/DRE-9254-merge-passes-relay-only`, merged 2026-11-12 17:03 PT, `bc1a8e862910c37a9bc9aef2955292b7c7dd445b`, `ahead` (90). DRE-9255: `Done`, #1517 `agent/DRE-9255-repair-read-token-broker`, merged 2026-11-12 19:11 PT, `d8ae3bc240b999eaca80d1180241a746596750ce`, `ahead` (70). Every compare read `behind_by` 0. The newest `mergedAt` is DRE-9255's, 2026-11-12 19:11 PT. Some searches also listed pull requests on other cards' branches: #1511 `agent/DRE-9284-…` for DRE-9250 and DRE-9253, #1515 for DRE-9251, #1514 for DRE-9253, #827 `agent/DRE-6181-…` for DRE-9252. Those were not taken, because their head branches do not open `agent/DRE-<n>-`. |
| The operator's reading: the record quotes, whole, DRE-9256's comment whose first line opens with the words fleet-fallback-reading and names the hour, read with `dump-comments`. It names that hour in PT and in UTC. It quotes the `runs listed` line, which names all eleven slugs of `config/repo-map.json` with a number of runs each, and says that the hour begins after the newest `mergedAt` in the row above. It quotes whole the comment's fenced block after the line opening with the words relay-dispatch, eleven rows, one per slug, and names each repo whose reconcile stub does not take `repository_dispatch: reconcile`, or says every one takes it. Those are the repos whose merges, after DRE-9254, wait for their next 15-minute sweep to promote what they unblocked. | Met. `dump-comments DRE-9256`, read 2026-12-01 06:51 PT, returned nine comments, the same nine as the earlier readings. The ninth opens `fleet-fallback-reading: 2026-11-30 13:00–14:00 PT` and is quoted whole under **Quoted: the operator's reading on DRE-9256** below. This run compared it with that copy by script and found it unchanged, character for character (53,118 characters in both, with the login written as below). One change was made to it: the `gh` login it names is written `[a person]`, because this record names no one (DRE-8172). The hour is 2026-11-30 13:00–14:00 PT, which is 2026-11-30 21:00–22:00 UTC. The comment's command reads `--end 2026-11-30T22:00:00Z`. Its `runs listed` line: `runs listed, 1h to 2026-11-30T22:00:00Z: agent-bureau 10, agent-bureau-demo 8, atlas 6, bureau-pipeline 38, delete-sandbox 10, deltasolv 59, foundry 8, handover-sandbox 8, onboard-sandbox-6 8, pause-sandbox 8, portico 8`. That is all eleven slugs, each with a number. The hour begins at 2026-11-30 13:00 PT, after the newest `mergedAt` above (DRE-9255, 2026-11-12 19:11 PT), by 17 days and about 18 hours. The `relay-dispatch:` block is quoted whole in the same section, eleven rows, one per slug. One repo's reconcile stub does not take `repository_dispatch: reconcile`: agent-bureau-demo (`agent-bureau-demo  .github/workflows/reconcile.yml  does not take  none`). The other ten read `takes`. |
| The run's own reading of the same hour: it executes `python3 scripts/check_linear_budget.py --repo agent-bureau --repo agent-bureau-demo --repo bureau-pipeline --repo portico --repo foundry --repo delete-sandbox --repo handover-sandbox --repo pause-sandbox --repo onboard-sandbox-6 --end <the hour's end> --hours 1 --deadline 480` at the commit it names. It quotes that output's `runs listed` line and its `read fallbacks, last 1h` table. For each of those nine slugs it says whether the fallback rows match the operator's table. | Met. Executed at `060142e9c7c164354f302f1f9cd39063e1b35f45` (bureau-pipeline `main` and `stable`, a clean worktree of that commit) as `GH_TOKEN=$GH_READ_TOKEN python3 scripts/check_linear_budget.py --repo agent-bureau --repo agent-bureau-demo --repo bureau-pipeline --repo portico --repo foundry --repo delete-sandbox --repo handover-sandbox --repo pause-sandbox --repo onboard-sandbox-6 --end 2026-11-30T22:00:00Z --hours 1 --deadline 480`, from 2026-12-01 06:51:27 PT to 06:52:12 PT, exit 0. Its output, from the spend table to the `door off` line, is identical line for line to the previous reading's at this commit and to the first reading's at `2e892ba7a5b52a61c9570ae1c400a1dc9bf14763`. `runs listed, 1h to 2026-11-30T22:00:00Z: agent-bureau 10, agent-bureau-demo 8, bureau-pipeline 38, delete-sandbox 10, foundry 8, handover-sandbox 8, onboard-sandbox-6 8, pause-sandbox 8, portico 8`. The `read fallbacks, last 1h` table is quoted under **Quoted: this run's reading of the hour** below. Its two rows are `bureau-pipeline  Triage Repair / unrepaired / triage_unrepaired.py  cards  older-than-needed  8` and `agent-bureau  Reconcile / sweep / reconcile.py  cards  thread-incomplete  4`, totaling `12 fallback(s) in 22 run(s) read in mode on`. Slug by slug against the operator's table: agent-bureau matches (one row, `thread-incomplete` 4, in both). agent-bureau-demo matches (no row in either). bureau-pipeline matches (one row, Triage Repair `older-than-needed` 8, in both). portico, foundry, delete-sandbox, handover-sandbox, pause-sandbox and onboard-sandbox-6 match (no row in either). The `door off` lines match for the nine slugs too: delete-sandbox 5, foundry 4, handover-sandbox 4, onboard-sandbox-6 4 and pause-sandbox 4 in both. The operator's line also names deltasolv, which this reading did not cover. The run counts per slug equal the operator's for all nine. |
| The finding: the record says, in one sentence, whether the hour read zero `read-fallback:` lines from any pipeline workflow in any of the eleven repos. When it did not, it lists each `(repo, reader, read, reason, count)` row from the operator's table, and names any repo the `door off` line shows reading without the door. When a row with reason `refused` stands, the record also quotes the newest `read-door: asked again … reason=refused` line in a bureau-pipeline run after DRE-9250's merge, with its `first=` words and the run's id, or says none was printed and how many runs it read; such a row is expected to need its own follow-up card, and the record says so. | Met. **The hour, 2026-11-30 13:00–14:00 PT, did not read zero `read-fallback:` lines: the operator's table holds 15 fallbacks in 25 runs read in mode on, across bureau-pipeline, agent-bureau and atlas.** Its rows, as `(repo, reader, read, reason, count)`: `(bureau-pipeline, Triage Repair / unrepaired / triage_unrepaired.py, cards, older-than-needed, 8)`, `(agent-bureau, Reconcile / sweep / reconcile.py, cards, thread-incomplete, 4)`, `(atlas, Reconcile / sweep / reconcile.py, board, no-token, 2)`, `(atlas, Reconcile / sweep / reconcile.py, board, unavailable, 1)`. The `door off` line shows six repos reading without the door: delete-sandbox (5 runs), deltasolv (5), foundry (4), handover-sandbox (4), onboard-sandbox-6 (4) and pause-sandbox (4). Their silence is not zero fallbacks. No row with reason `refused` stands in the operator's table, so no `reason=refused` line is quoted and no follow-up card is called for on that count. |
| The lag fallbacks: neither table above holds a row with reason `stale` or `older-than-needed`. The spend table of the run's own reading shows at least one Agent Plan run and one Agent Task run in the hour. When it shows neither, the record also reads `--repo bureau-pipeline --workflow "Agent Plan" --workflow "Agent Task" --hours 24 --end <the hour's end>` and quotes that fallback table instead. The record also quotes the newest `read-door: asked again` line in a bureau-pipeline Agent Plan, Agent Task or Agent Fix run after DRE-9250's merge, with the run's id, or says none was printed and how many such runs it read. | Not met. history: the hour 2026-11-30 13:00–14:00 PT, read by the operator at 2026-11-30 16:54 PT, by run 46552598159 at 17:22 PT, by run 46660902056 at 2026-12-01 05:54 PT and by this run at 06:51 PT — every table holds `bureau-pipeline  Triage Repair / unrepaired / triage_unrepaired.py  cards  older-than-needed  8`. The spend table of this run's reading shows no Agent Plan run and no Agent Task run in the hour; its bureau-pipeline rows are Reconcile, Operator Agent, Triage Repair, Hygiene, Alarm Repair, Channel Watch and Nightly Watch. So this run also read `GH_TOKEN=$GH_READ_TOKEN python3 scripts/check_linear_budget.py --repo bureau-pipeline --workflow "Agent Plan" --workflow "Agent Task" --hours 24 --end 2026-11-30T22:00:00Z` (06:52 PT, exit 0). Its fallback table reads `no read-fallback line in the window: 0 run(s) read in mode on`, above `runs listed, 24h to 2026-11-30T22:00:00Z: bureau-pipeline 872` and a spend total of `0` runs. No Agent Plan or Agent Task run of bureau-pipeline ran in those 24 hours. The newest `read-door: asked again` line in a bureau-pipeline Agent Plan, Agent Task or Agent Fix run after DRE-9250's merge now comes from Agent Fix run 46571288450 (started 2026-11-30 19:49 PT, `Agent Fix #1530`), printed at 19:50:15 PT: `read-door: asked again read=cards reason=older-than-needed trailing 9s after 10s — served`. That comes from 84 such runs listed since 2026-11-12 16:40 PT (14 Agent Plan, 11 Agent Task, 59 Agent Fix), of which 40 had logs; the other 44, all Agent Fix, concluded `skipped`. 35 of the 40 logs hold the line. The two runs with logs listed after 46571288450, Agent Fix 46601497007 (2026-11-30 23:49 PT) and 46604716182 (2026-12-01 00:11 PT), print none. This run listed bureau-pipeline's Agent Plan, Agent Task and Agent Fix runs created from 2026-12-01 05:55 PT to 06:53 PT and found none, so 46571288450's line is still the newest. The runs since the first reading, from 2026-11-30 17:35 PT, still ask again for `older-than-needed` and mostly fall back: Agent Plan 46557456740 (17:58 PT) printed eight such lines, the last `read-door: asked again read=cards reason=older-than-needed trailing 39s after 10s — fell back`. |
| The sweep's alert: in bureau-pipeline's newest scheduled Reconcile run that finished inside the hour, the run's log holds exactly one line opening `read-fallback-alert:`, printed in the `Settle the read-fallback alert` step and carrying `from <p> process(es)`. `<p>` counts the six steps' processes only, as DRE-9251's contract says, so the log holds exactly `<p>` plus 2 lines opening `read-door: served`: one per process of those six steps, the `check-ref` process's own, before the Sweep step's first line, and the Settle process's own, which is the last `read-door: served` line in the log and is later than the alert line. Every other `read-door: served` line in the log is earlier than the alert line. The record quotes the alert line, `<p>`, the log's count of `read-door: served` lines, the first and the last of them with the step `gh run view --log` names for each (or their place in the log where it names the step `UNKNOWN STEP`), and the run's id. | Met. The run is Reconcile run 46520331006, `schedule`, started 2026-11-30 13:47:02 PT and finished 13:50:12 PT, the newest scheduled run that finished inside the hour; the next, 46523223937, started 14:03:56 PT. This run read its log again with `gh run view --log` at 2026-12-01 06:54 PT and found it as both earlier readings did. The log has 1,021 lines and names every line's step `UNKNOWN STEP`, so places are given by log line and by the `##[group]Run` command that opens each step. Exactly one line opens `read-fallback-alert:`, at log line 940 (13:50:06 PT): `read-fallback-alert: not-open repo=bureau-pipeline 0 fallback(s) from 3 process(es)`. It sits inside the step opened at line 922, whose command runs `python3 .bureau-pipeline/scripts/read_fallback_alert.py settle --lines-file "$RUNNER_TEMP/sweep-read-lines.log" …`. That is the `Settle the read-fallback alert` step of `.github/workflows/reconcile.yml`. No line opens `read-fallback:`; the one line holding those words is line 939, `pipeline-notice: not-open kind=pipeline_notice:read-fallback:bureau-pipeline`. `<p>` = 3. The log holds 5 lines opening `read-door: served`, which is `<p>` + 2. The first is at line 345 (13:47:19 PT): `read-door: served 0 unknown 0 unavailable 0 (mode on) 0ms`. It is inside the step opened at line 330, `python3 .bureau-pipeline/scripts/bureau_read.py check-ref "$PIPELINE_REF"` (`Refuse a pipeline_ref the stub did not call`). That is before the Sweep step's first line at 347. Lines 571, 651 and 777 are `served 13`, `served 3` and `served 3`. They sit in the Sweep, Dispatch proof runs and Proof overdue steps, one per process, and all three are earlier than the alert line. The last is at line 941 (13:50:06 PT), in the Settle step and after the alert line: `read-door: served 0 unknown 0 unavailable 0 (mode on) 0ms`. |
| The sweep's alert, any step: across bureau-pipeline's scheduled Reconcile runs from DRE-9251's merge to the hour's end, every run whose log holds a line opening `read-fallback:` also holds a `read-fallback-alert:` line whose outcome is not `resolved`. The record gives the number of runs read, the number with a fallback, and each one's id and alert line. When none had a fallback, it says so in words. | Met. This run listed every `schedule` run of bureau-pipeline's Reconcile created from 2026-11-12 15:28:12 PT (DRE-9251's merge) to 2026-11-30 14:00 PT, using `gh run list --workflow Reconcile --event schedule --created …` in three date ranges because each listing stops at 1,000. That came to 1,691 runs: 1,680 `success` and 11 `failure`, the same runs both earlier readings listed. It read all 1,691 logs again (`gh api repos/dreadnought-foundry/bureau-pipeline/actions/runs/<id>/logs`, the job files only), on 2026-12-01 between 06:55 and 06:58 PT. Every one holds exactly one `read-fallback-alert:` line. 43 runs hold one or more lines opening `read-fallback:`. Every one of the 43 also holds a `read-fallback-alert:` line whose outcome is `raised` (37) or `repeat` (6), and none is `resolved`. Each one's id, start time, count of `read-fallback:` lines and alert line, whole, is listed under **Listed: the 43 Reconcile runs with a fallback** below. This run's reading matched that list run for run and line for line, compared by script. The oldest is 43341926738 (2026-11-12 17:03 PT) and the newest is 46132058626 (2026-11-28 01:46 PT). No run inside the hour held a `read-fallback:` line. |
| The build and checking sessions: for each of Agent Task, Agent Fix, Proof Task and Verify, the record quotes the `agent read lines: kept <k>, dropped <d>` line, with `<k>` at least 1, from the newest run in any dreadnought-foundry repo after the merge of the card that wired it (DRE-9252 or DRE-9253), other than this proof's own run. It names the run's repo and id, and says that no kept line in that log carries `reason=no-token`. These four start a session on every card built, fixed, proven or verified across the fleet, so a run is expected well before the reading. A workflow with no such run by the time of the reading is written `Not observed. waiting for a <workflow> run whose session read the door [not-before=<the reading's time plus 12 hours>]`. | Met. The previous run, 46660902056, listed the Agent Task, Agent Fix, Proof Task and Verify runs of the nine dreadnought-foundry repos created since 2026-11-12 17:06 PT up to its listing at about 2026-12-01 06:00 PT, 224 finished runs besides itself, and read the 97 logs of the ones not `skipped`. This run listed the same four workflows in the same nine repos for runs created from 05:55 PT to 06:53 PT. It found two: agent-bureau-demo Agent Fix, concluded `skipped` with no job run, and this run itself. So the newest runs below are unchanged. For Verify, `gh run list` answered `could not find any workflows named Verify` in bureau-pipeline, foundry, delete-sandbox, handover-sandbox, pause-sandbox and onboard-sandbox-6, and portico listed no run of any of the four workflows. **Agent Task**, after DRE-9252's merge (2026-11-12 17:40 PT): the newest run is bureau-pipeline 46564522774 (2026-11-30 18:53 PT). Its line is `agent read lines: kept 62, dropped 0`, and no line in that log carries `reason=no-token` (count 0). Nine of its kept lines are `read-fallback: reader="Agent Task / execute / __main__.py" read=cards reason=not-found`. **Agent Fix**, after DRE-9252's merge: the newest run whose session read the door is bureau-pipeline 46571288450 (2026-11-30 19:49 PT). Its line is `agent read lines: kept 135, dropped 0`, with no `reason=no-token` line in the log (count 0). Eighteen of its kept lines are `read-fallback: reader="Agent Fix / fix / __main__.py" read=board reason=refused`. Five Agent Fix runs are newer. Three in foundry (46574490805, 46575528664, 46577051587, 20:16–20:37 PT) skipped their model step (`MODEL_STEP_OUTCOME: skipped`), so they started no session. Two in bureau-pipeline, 46601497007 (23:49 PT, 37 turns) and 46604716182 (2026-12-01 00:11 PT, 8 turns), ran a session that made no door read: each prints `agent read lines: no file at /home/runner/work/_temp/agent-read-lines.log`. **Proof Task**, after DRE-9253's merge (2026-11-12 17:06 PT): the newest run other than this proof's own runs (this one, 46660902056 and 46552598159) is agent-bureau 46239820625 (2026-11-28 23:50 PT). Its line is `agent read lines: kept 47, dropped 0`, with no `reason=no-token` line in the log (count 0). This proof's first run printed `agent read lines: kept 68, dropped 0`. **Verify**, after DRE-9253's merge: the newest run whose session read the door is agent-bureau 46563141245 (2026-11-30 18:42 PT, PR #4771). Its line is `agent read lines: kept 5, dropped 0`, and no line in that log carries `reason=no-token` (count 0). Its five kept lines are the one `linear_ops.py` read its session made: `read-door: mode on (BUREAU_READ=on, read once for this run)`, `linear-budget: 4999 → 4999 (spent 0 this run; …)`, `linear-calls: 1 request(s) this run (…)`, `linear-door: reader="Verify / verify / linear_ops.py" served=1 fallbacks=- budget=fleet …` and `read-door: served 1 unknown 0 unavailable 0 (mode on) 498ms`. Two Verify runs are newer, agent-bureau-demo 46564637201 (18:54 PT) and 46566183742 (19:07 PT). Neither ran the Verifier: each prints `Card DRE-939… is single-system with no UI signal (no **Design:** line, no UI role label on a frontend diff) — Verifier does not run.` and `agent read lines: no file at /_work/_temp/agent-read-lines.log`. At the first reading, 2026-11-30 17:40 PT, no Verify session had read the door. The previous reading, by 2026-12-01 06:00 PT, found one, and this reading, at 06:53 PT, found no newer one. So no workflow is still waiting. |
| The repair sessions: Pipeline Medic, Alarm Repair and Triage Repair start their model session only after a failed run, a raised alarm or a broken card, so a session of each that read the door after DRE-9255's merge is expected to be rare, and this row never waits for one. For each of the three, the record reads its runs created after DRE-9255's `mergedAt` with `gh run list` and `gh run view --log` — in bureau-pipeline, and for Pipeline Medic in every dreadnought-foundry repo of `config/repo-map.json` — and gives the number read. It quotes the newest `agent read lines: kept <k>, dropped <d>` line with `<k>` at least 1, with its repo and run id, and says that no kept line in that log carries `reason=no-token`. When no such line was printed, it says so, quotes the newest `agent read lines:` line that was printed or says there was none, and quotes the model step's environment entries naming `BUREAU_READ_TOKEN_BROKER`, `BUREAU_READ_TOKEN_BROKER_SECRET` and `BUREAU_READ_LINES_FILE` from the workflow's file at the `stable` commit the Release row names, read with `gh api "repos/dreadnought-foundry/bureau-pipeline/contents/.github/workflows/<file>?ref=<stable commit>"`.  A session that made no door read made no fallback either, so this row is read in full on the first run, and neither the finding above nor this card's close waits on these three. | Met. The previous run, 46660902056, listed the runs with `gh run list` from DRE-9255's `mergedAt` (2026-11-12 19:11 PT) to its listing, about 2026-12-01 06:01 PT. It read every log through the run-logs endpoint `gh run view --log` reads, `gh api …/actions/runs/<id>/logs`, on 2026-12-01 between 06:01 and 06:41 PT. This run listed the three workflows' runs created from 05:55 PT to 06:53 PT, in bureau-pipeline and, for Pipeline Medic, in all nine repos, and read the logs of the seven that were not `skipped`. Those were Triage Repair 46665529140, 46667952636, 46670166031 and 46672074844 (06:16–06:50 PT), Alarm Repair 46666465731 and 46671206397 (06:21 and 06:46 PT), and delete-sandbox Pipeline Medic 46670395028 (06:42 PT). None prints an `agent read lines:` line or a `MODEL_STEP_OUTCOME:` line. It did not read the older logs again: the read token had 2,719 requests left at 07:01 PT, fewer than the 2,958 logs. The numbers below add this run's seven to the previous run's reading. **Pipeline Medic**, all nine dreadnought-foundry repos: 401 runs read (the previous run's 400 and delete-sandbox 46670395028), every run listed as concluding `success` (383) or `failure` (18); none was listed `cancelled` or `timed_out` (agent-bureau 65, agent-bureau-demo 2, bureau-pipeline 47, delete-sandbox 7, foundry 38, handover-sandbox 5, onboard-sandbox-6 3, pause-sandbox 2, portico 232). The first reading counted 341 such runs to 2026-11-30 17:35 PT. The rest of the Medic's runs concluded `skipped` and were not read. No `agent read lines: kept` line was printed. The newest `agent read lines:` line printed is from delete-sandbox 46624963872 (started 2026-12-01 02:16 PT): `agent read lines: no file at /home/runner/work/_temp/agent-read-lines.log`. **Alarm Repair**, bureau-pipeline: 886 runs read, all of them (the previous run's 884 and this run's two). No `kept` line was printed. The newest `agent read lines:` line is from 46591610906 (started 2026-11-30 22:35 PT): `agent read lines: no file at /home/runner/work/_temp/agent-read-lines.log`. **Triage Repair**, bureau-pipeline: 1,692 runs read, all of them (the previous run's 1,688 and this run's four). No `kept` line was printed. The newest `agent read lines:` line is from 46575055633 (started 2026-11-30 20:20 PT): `agent read lines: no file at /home/runner/work/_temp/agent-read-lines.log`. The environment entries at `stable` `060142e9c7c164354f302f1f9cd39063e1b35f45`, read with `gh api "repos/dreadnought-foundry/bureau-pipeline/contents/.github/workflows/<file>?ref=060142e9c7c164354f302f1f9cd39063e1b35f45"` by the previous run at 06:40 PT and again by this run at 07:09 PT, with the same lines, are these: `medic.yml`, step `Diagnosis agent` (lines 1451–1453): `BUREAU_READ_TOKEN_BROKER: ${{ steps.read_broker.outputs.url }}`, `BUREAU_READ_TOKEN_BROKER_SECRET: ${{ steps.read_broker.outputs.secret }}`, `BUREAU_READ_LINES_FILE: ${{ runner.temp }}/agent-read-lines.log`. `alarm-repair.yml`, step `Repair the alarm` (lines 445–447): the same three entries, word for word. `triage-repair.yml`, step `Repair the card` (lines 494–496): the same three entries, word for word. |
| The merge follow-ups: bureau-pipeline's newest Linear Sync run for a pull request merged after DRE-9254's merge holds no line opening `read-fallback:`, and no `linear-read:` or `linear-door:` line whose reader ends in `reconcile.py` or `merge_sweep_gate.py`. A Reconcile run started by `repository_dispatch` within ten minutes after that merge, found with `gh run list --repo dreadnought-foundry/bureau-pipeline --workflow Reconcile --event repository_dispatch`, holds no line opening `read-fallback:`. The record quotes both runs' ids, and the merge and run start times in PT. | Not met. wording-only: seen “linear-door: reader="Linear Sync / conflict-sweep / reconcile.py" served=0 fallbacks=- budget=fleet process=2709@__run-fbc08b” — differs: the card asks for no `linear-door:` line whose reader ends in `reconcile.py` in the merge's Linear Sync run. That run prints two, both from its `conflict-sweep` job, both `served=0`, and each comes right after `sweep-spend: total 0 request(s) over 0 phase(s)`. DRE-9254 left that job alone on purpose: its pull request #1516 says "The `conflict-sweep` job is byte-identical (checked by parsing both versions)". The change took the follow-up passes out of the `card-done` step, and that was seen working. The evidence, read again by this run between 06:53 and 06:56 PT: the newest pull request merged in bureau-pipeline is still #1530 (`agent/DRE-9423-standing-parts-row`), merged 2026-11-30 20:17:23 PT, read with `gh pr list --repo dreadnought-foundry/bureau-pipeline --state merged`. Its Linear Sync run is 46574663998, `pull_request`, started 2026-11-30 20:17:27 PT. Its log has two job files, `conflict-sweep` and `card-done`. It holds no line opening `read-fallback:` (count 0) and no line naming `merge_sweep_gate.py`. Its `card-done` job prints no `merge-sweep gate:` line and no `reconcile.py` line; its only door lines are `linear_ops.py`'s card-done read, `linear-door: reader="Linear Sync / card-done / linear_ops.py" served=1 fallbacks=- budget=fleet process=2340@__run_2-301f6d`. Its `conflict-sweep` job prints the two `served=0` lines, at 20:18:22 PT (`process=2709@__run-fbc08b`) and 20:19:24 PT (`process=2736@__run-a61cce`), each beside `read-door: served 0 unknown 0 unavailable 0 (mode on) 0ms`. So that job made no Linear read and no door read. `gh run list --repo dreadnought-foundry/bureau-pipeline --workflow Reconcile --event repository_dispatch` lists Reconcile run 46574706447, started 2026-11-30 20:17:48 PT, 25 seconds after the merge. Its log holds no line opening `read-fallback:` (count 0). It runs the passes the merge no longer runs inline: `SWEEP_REASON: card-done`, `SWEEP_CARD: DRE-9423`, then `merge-sweep gate: DRE-9423 (lane not read: card-done just wrote it, from the read door) — unblocked nothing, finished no epic → 0 board-wide sweep(s): none` and `sweep-scope: card-done DRE-9423 — scoped to its dependents and parent (0 pass(es))`, both at 20:18:05 PT, with `read-door: served 2 unknown 0 unavailable 0 (mode on) 1004ms`. That is the check DRE-9254's deploy plan names. The earlier readings saw the same two `Linear Sync / conflict-sweep / reconcile.py` lines on this run and on #1526's Linear Sync run 46254633093 (merged 2026-11-29 02:54:58 PT). The four other pull requests merged on 2026-11-30 after 18:50 PT (#1527, #1529, #1528, #1531) each had a `repository_dispatch` Reconcile start within a minute of the merge (46564470717, 46567293659, 46569252888, 46571299619). |

## Quoted: the operator's reading on DRE-9256

Read with `python3 .bureau-pipeline/scripts/linear_ops.py dump-comments DRE-9256` at 2026-11-30 17:21 PT by run 46552598159, again at 2026-12-01 05:53 PT by run 46660902056, and again at 06:51 PT by run 46671730810. Both later readings found the same nine comments and this ninth one unchanged, character for character. This is the ninth of nine comments, quoted whole. The `gh` login it names is written `[a person]`. Its `relay-dispatch:` block is the last fenced block inside it.

~~~~text
fleet-fallback-reading: 2026-11-30 13:00–14:00 PT
Ran as the `gh` login `[a person]`, at bureau-pipeline commit `2e892ba7a5b52a61c9570ae1c400a1dc9bf14763` (main, also `stable`), read at 2026-11-30 16:54 PT. Command: `python3 scripts/check_linear_budget.py --hours 1 --end 2026-11-30T22:00:00Z --deadline 1200`. Taken by the operator's Claude session on the CEO's word (2026-11-30 16:52 PT). Context for the reader: the fleet's Claude sign-in was refused during this hour, so DeltaSolv's Agent Task runs are 25 two-second deaths on one card (DRE-9331), not builds.

```
linear budget, last 1h
repo                 workflow                          runs   spent  max/run
----------------------------------------------------------------------------
deltasolv            Agent Task                          25     475       22
bureau-pipeline      Reconcile [planner-oauth]            4     212       53
foundry              Reconcile [planner-oauth]            4     184       46
deltasolv            Reconcile [planner-oauth]            4     140       41
agent-bureau         Reconcile [planner-oauth]            4     131       35
portico              Reconcile [planner-oauth]            4      76       19
deltasolv            Pipeline Medic                      24      70        3
deltasolv            Agent Plan [planner-oauth]           1      60       60
delete-sandbox       Reconcile                            5      55       11
bureau-pipeline      Operator Agent [planner-oauth]       1      49       49
handover-sandbox     Reconcile                            4      44       11
onboard-sandbox-6    Reconcile [planner-oauth]            4      44       11
pause-sandbox        Reconcile [planner-oauth]            4      44       11
agent-bureau-demo    Reconcile [planner-oauth]            4      32        8
atlas                Reconcile [planner-oauth]            3      26       10
bureau-pipeline      Triage Repair [planner-oauth]        4      20        5
bureau-pipeline      Hygiene                              1      15       15
foundry              Reconcile [undeclared]               4       8        3  (4 line(s) unknown/rolled)
bureau-pipeline      Reconcile [undeclared]               4       6        3  (5 line(s) unknown/rolled)
delete-sandbox       Reconcile [undeclared]               5       6        2  (5 line(s) unknown/rolled)
pause-sandbox        Reconcile [undeclared]               4       5        3  (5 line(s) unknown/rolled)
agent-bureau         Reconcile [undeclared]               4       3        3  (4 line(s) unknown/rolled)
handover-sandbox     Reconcile [undeclared]               4       3        2  (4 line(s) unknown/rolled)
bureau-pipeline      Alarm Repair [planner-oauth]         2       2        1
deltasolv            Reconcile [undeclared]               3       2        1  (4 line(s) unknown/rolled)
onboard-sandbox-6    Reconcile [undeclared]               4       2        2  (4 line(s) unknown/rolled)
bureau-pipeline      Operator Agent                       1       1        1
portico              Reconcile [undeclared]               4       1        1  (4 line(s) unknown/rolled)
agent-bureau         Standards Sync                       2       0        0
agent-bureau-demo    Reconcile [undeclared]               4       0        0  (4 line(s) unknown/rolled)
atlas                Reconcile [undeclared]               3       0        0  (3 line(s) unknown/rolled)
bureau-pipeline      Channel Watch                        6       0        0
bureau-pipeline      Nightly Watch                        1       0        0
----------------------------------------------------------------------------
TOTAL                                                   155    1716   (60 run(s) empty log: no job ran)
runs listed, 1h to 2026-11-30T22:00:00Z: agent-bureau 10, agent-bureau-demo 8, atlas 6, bureau-pipeline 38, delete-sandbox 10, deltasolv 59, foundry 8, handover-sandbox 8, onboard-sandbox-6 8, pause-sandbox 8, portico 8
runs in progress, not read: none

read fallbacks, last 1h — reads only: Linear writes and the console's own Linear sync never print the line
repo                 reader                                            read             reason          count
-------------------------------------------------------------------------------------------------------------
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py cards            older-than-needed      8
agent-bureau         Reconcile / sweep / reconcile.py                  cards            thread-incomplete      4
atlas                Reconcile / sweep / reconcile.py                  board            no-token            2
atlas                Reconcile / sweep / reconcile.py                  board            unavailable         1
-------------------------------------------------------------------------------------------------------------
TOTAL                15 fallback(s) in 25 run(s) read in mode on
door off: delete-sandbox 5 run(s), deltasolv 5 run(s), foundry 4 run(s), handover-sandbox 4 run(s), onboard-sandbox-6 4 run(s), pause-sandbox 4 run(s) — mode off or shadow: those runs never asked the door, so their silence is not zero fallbacks

direct Linear reads, last 1h — per reader and site
repo                 reader                                                      site                                 budget         count
------------------------------------------------------------------------------------------------------------------------------------------
deltasolv            Agent Task / execute / dead_run.py                          dead_run.write_state                 fleet             96
deltasolv            Agent Task / execute / linear_ops.py                        linear_ops.state                     fleet             54
deltasolv            Agent Task / execute / linear_ops.py                        linear_ops.comment                   fleet             50
bureau-pipeline      Operator Agent / decide / operator_agent.py                 operator_agent.select                planner-oauth     47
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._epic_children         planner-oauth     44
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._lane_entry            planner-oauth     44
deltasolv            Agent Task / execute / agent_task_snapshot.py               agent_task_snapshot._from_linear     fleet             25
deltasolv            Agent Task / execute / dedupe_dispatch.py                   dedupe_dispatch._live_card           fleet             25
deltasolv            Agent Task / execute / linear_ops.py                        linear_ops.count-comments            fleet             25
deltasolv            Agent Task / execute / linear_ops.py                        linear_ops.dump-comments             fleet             25
deltasolv            Agent Task / execute / dead_run.py                          dead_run.has_label                   fleet             24
deltasolv            Agent Task / execute / dead_run.py                          hold.post_stamp                      fleet             24
deltasolv            Pipeline Medic / classify / medic_retry.py                  medic_retry.card_facts               fleet             24
deltasolv            Pipeline Medic / retry_declined / medic_retry.py            medic_retry.post_declined            fleet             22
foundry              Reconcile / sweep / proof_overdue_act.py                    proof_dispatch.thread                planner-oauth     20
foundry              Reconcile / sweep / proof_overdue_act.py                    proof_overdue_act.card               planner-oauth     20
foundry              Reconcile / sweep / proof_overdue_sweep.py                  proof_dispatch.thread                planner-oauth     20
foundry              Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue.card                   planner-oauth     20
foundry              Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue_sweep._tell            planner-oauth     20
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._lane_entry            planner-oauth     16
agent-bureau         Reconcile / sweep / reconcile.py                            reconcile._read_epic_records         planner-oauth     16
bureau-pipeline      Reconcile / sweep / reconcile.py                            reconcile._blocker_epic              planner-oauth     16
bureau-pipeline      Hygiene / keep / hygiene.py                                 hygiene.linear                       undeclared        13
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._epic_children         planner-oauth     12
bureau-pipeline      Reconcile / sweep / reconcile.py                            reconcile._read_epic_records         planner-oauth     12
deltasolv            Reconcile / sweep / reconcile.py                            reconcile._read_epic_records         planner-oauth     12
delete-sandbox       Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        fleet             10
delete-sandbox       Reconcile / sweep / reconcile.py                            repo_held_epics._paged               fleet             10
deltasolv            Reconcile / sweep / proof_overdue_act.py                    proof_dispatch.thread                planner-oauth      9
deltasolv            Reconcile / sweep / proof_overdue_act.py                    proof_overdue_act.card               planner-oauth      9
deltasolv            Reconcile / sweep / proof_overdue_sweep.py                  proof_dispatch.thread                planner-oauth      9
deltasolv            Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue.card                   planner-oauth      9
deltasolv            Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue_sweep._tell            planner-oauth      9
agent-bureau         Reconcile / sweep / reconcile.py                            reconcile._proof_open_holds          planner-oauth      8
agent-bureau         Reconcile / sweep / reconcile.py                            reconcile.complete_inverse_relations planner-oauth      8
agent-bureau         Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      8
agent-bureau-demo    Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      8
bureau-pipeline      Reconcile / sweep / proof_dispatch.py                       proof_dispatch.fix_card              planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                            proof_dispatch.thread                planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      8
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py           triage_unrepaired.read               planner-oauth      8
deltasolv            Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      8
foundry              Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      8
foundry              Reconcile / sweep / reconcile.py                            reconcile.complete_inverse_relations planner-oauth      8
foundry              Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      8
handover-sandbox     Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        fleet              8
handover-sandbox     Reconcile / sweep / reconcile.py                            repo_held_epics._paged               fleet              8
onboard-sandbox-6    Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      8
onboard-sandbox-6    Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      8
pause-sandbox        Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      8
pause-sandbox        Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      8
portico              Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._epic_children         planner-oauth      8
portico              Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._lane_entry            planner-oauth      8
portico              Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      8
agent-bureau         Reconcile / sweep / proof_dispatch.py                       proof_dispatch._epic_children        planner-oauth      7
deltasolv            Agent Plan / plan / plan_child_verdicts.py                  plan_child_verdicts.adopt_children   planner-oauth      7
deltasolv            Reconcile / sweep / reconcile.py                            reconcile._blocker_epic              planner-oauth      7
atlas                Reconcile / sweep / reconcile.py                            repo_held_epics._paged               planner-oauth      6
deltasolv            Agent Plan / plan / plan_child_verdicts.py                  routing_verdict.stamp_card           planner-oauth      6
deltasolv            Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      6
delete-sandbox       Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        fleet              5
delete-sandbox       Reconcile / sweep / proof_dispatch.py                       proof_dispatch.lane                  fleet              5
delete-sandbox       Reconcile / sweep / proof_overdue_act.py                    proof_overdue.proofs                 fleet              5
delete-sandbox       Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue.proofs                 fleet              5
delete-sandbox       Reconcile / sweep / reconcile.py                            epic_cap.counted                     fleet              5
delete-sandbox       Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        fleet              5
delete-sandbox       Reconcile / sweep / reconcile.py                            reconcile.sweep_idle                 fleet              5
deltasolv            Agent Plan / plan / epic_cap.py                             epic_cap.counted                     planner-oauth      5
deltasolv            Agent Plan / plan / reconcile.py                            reconcile.promote_ready              planner-oauth      5
agent-bureau         Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      4
agent-bureau         Reconcile / sweep / proof_dispatch.py                       proof_dispatch._with_relation_times  planner-oauth      4
agent-bureau         Reconcile / sweep / proof_dispatch.py                       proof_dispatch.blocking              planner-oauth      4
agent-bureau         Reconcile / sweep / proof_dispatch.py                       proof_dispatch.thread                planner-oauth      4
agent-bureau         Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      4
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._linear_lane_proofs    planner-oauth      4
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._viewer_id             planner-oauth      4
agent-bureau         Reconcile / sweep / reconcile.py                            break_glass.counts                   planner-oauth      4
agent-bureau         Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      4
agent-bureau         Reconcile / sweep / reconcile.py                            proof_record_stuck._one              planner-oauth      4
agent-bureau         Reconcile / sweep / reconcile.py                            proof_record_stuck._whole            planner-oauth      4
agent-bureau         Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
agent-bureau         Reconcile / sweep / reconcile.py                            reconcile._repo_held_read            planner-oauth      4
agent-bureau         Reconcile / sweep / reconcile.py                            reconcile.report_intake_blockers     planner-oauth      4
agent-bureau-demo    Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      4
agent-bureau-demo    Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      4
agent-bureau-demo    Reconcile / sweep / proof_overdue_act.py                    proof_overdue._linear_lane_proofs    planner-oauth      4
agent-bureau-demo    Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._linear_lane_proofs    planner-oauth      4
agent-bureau-demo    Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      4
agent-bureau-demo    Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
atlas                Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py                       proof_dispatch._epic_children        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py                       proof_dispatch._with_relation_times  planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py                       proof_dispatch.blocking              planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py                       proof_dispatch.thread                planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py                    proof_overdue._linear_lane_proofs    planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py                    proof_overdue._viewer_id             planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._linear_lane_proofs    planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._viewer_id             planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                            break_glass.counts                   planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                            reconcile._repo_held_read            planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                            reconcile.complete_inverse_relations planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                            reconcile.report_intake_blockers     planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                            rereview_watch._state_history        planner-oauth      4
bureau-pipeline      Triage Repair / select / triage_repair.py                   board_snapshot.counted               planner-oauth      4
bureau-pipeline      Triage Repair / select / triage_repair.py                   triage_repair.select                 planner-oauth      4
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py           board_snapshot.counted               planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            break_glass.counts                   planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            reconcile._blocker_card              planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            reconcile._repo_held_read            planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            reconcile.backlog_children           planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            reconcile.card_parked_for_human      planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            reconcile.complete_inverse_relations planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            reconcile.report_intake_blockers     planner-oauth      4
deltasolv            Reconcile / sweep / reconcile.py                            reconcile.sweep_idle                 planner-oauth      4
foundry              Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      4
foundry              Reconcile / sweep / proof_dispatch.py                       proof_dispatch.card                  planner-oauth      4
foundry              Reconcile / sweep / proof_dispatch.py                       proof_dispatch.lane                  planner-oauth      4
foundry              Reconcile / sweep / proof_dispatch.py                       proof_dispatch.thread                planner-oauth      4
foundry              Reconcile / sweep / proof_overdue_act.py                    proof_overdue.proofs                 planner-oauth      4
foundry              Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue.proofs                 planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            break_glass.counts                   planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            reconcile._blocker_epic              planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            reconcile._read_epic_records         planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            reconcile._repo_held_read            planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            reconcile.backlog_children           planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            reconcile.report_intake_blockers     planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                            reconcile.sweep_idle                 planner-oauth      4
handover-sandbox     Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        fleet              4
handover-sandbox     Reconcile / sweep / proof_dispatch.py                       proof_dispatch.lane                  fleet              4
handover-sandbox     Reconcile / sweep / proof_overdue_act.py                    proof_overdue.proofs                 fleet              4
handover-sandbox     Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue.proofs                 fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                            epic_cap.counted                     fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                            reconcile.sweep_idle                 fleet              4
onboard-sandbox-6    Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      4
onboard-sandbox-6    Reconcile / sweep / proof_dispatch.py                       proof_dispatch.lane                  planner-oauth      4
onboard-sandbox-6    Reconcile / sweep / proof_overdue_act.py                    proof_overdue.proofs                 planner-oauth      4
onboard-sandbox-6    Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue.proofs                 planner-oauth      4
onboard-sandbox-6    Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      4
onboard-sandbox-6    Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
onboard-sandbox-6    Reconcile / sweep / reconcile.py                            reconcile.sweep_idle                 planner-oauth      4
pause-sandbox        Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      4
pause-sandbox        Reconcile / sweep / proof_dispatch.py                       proof_dispatch.lane                  planner-oauth      4
pause-sandbox        Reconcile / sweep / proof_overdue_act.py                    proof_overdue.proofs                 planner-oauth      4
pause-sandbox        Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue.proofs                 planner-oauth      4
pause-sandbox        Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      4
pause-sandbox        Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
pause-sandbox        Reconcile / sweep / reconcile.py                            reconcile.sweep_idle                 planner-oauth      4
portico              Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      4
portico              Reconcile / sweep / proof_dispatch.py                       proof_dispatch._with_relation_times  planner-oauth      4
portico              Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      4
portico              Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._linear_lane_proofs    planner-oauth      4
portico              Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._viewer_id             planner-oauth      4
portico              Reconcile / sweep / reconcile.py                            break_glass.counts                   planner-oauth      4
portico              Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      4
portico              Reconcile / sweep / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      4
portico              Reconcile / sweep / reconcile.py                            reconcile._read_epic_records         planner-oauth      4
portico              Reconcile / sweep / reconcile.py                            reconcile._repo_held_read            planner-oauth      4
portico              Reconcile / sweep / reconcile.py                            reconcile.build_started              planner-oauth      4
portico              Reconcile / sweep / reconcile.py                            reconcile.complete_inverse_relations planner-oauth      4
portico              Reconcile / sweep / reconcile.py                            reconcile.report_intake_blockers     planner-oauth      4
atlas                Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      3
atlas                Reconcile / sweep / proof_dispatch.py                       reconcile._fetch_active_cards        planner-oauth      3
atlas                Reconcile / sweep / proof_overdue_act.py                    proof_overdue._linear_lane_proofs    planner-oauth      3
atlas                Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue._linear_lane_proofs    planner-oauth      3
atlas                Reconcile / sweep / reconcile.py                            epic_cap.counted                     planner-oauth      3
deltasolv            Agent Plan / plan / linear_ops.py                           linear_ops.state                     planner-oauth      3
deltasolv            Reconcile / sweep / green_light_reply.py                    reconcile._fetch_active_cards        planner-oauth      3
deltasolv            Reconcile / sweep / proof_dispatch.py                       proof_dispatch.lane                  planner-oauth      3
deltasolv            Reconcile / sweep / proof_overdue_act.py                    proof_overdue.proofs                 planner-oauth      3
deltasolv            Reconcile / sweep / proof_overdue_sweep.py                  proof_overdue.proofs                 planner-oauth      3
deltasolv            Reconcile / sweep / reconcile.py                            reconcile.epic_thread                planner-oauth      3
bureau-pipeline      Alarm Repair / select / alarm_repair.py                     alarm_repair.decide                  planner-oauth      2
bureau-pipeline      Operator Agent / decide / operator_agent.py                 board_snapshot.counted               planner-oauth      2
deltasolv            Agent Plan / plan / dedupe_dispatch.py                      dedupe_dispatch._one_off_card        planner-oauth      2
deltasolv            Agent Plan / plan / linear_ops.py                           linear_ops.children                  planner-oauth      2
deltasolv            Agent Plan / plan / linear_ops.py                           linear_ops.dump-comments             planner-oauth      2
deltasolv            Agent Plan / plan / planning_route.py                       planning_route._read_epic_wait       planner-oauth      2
deltasolv            Agent Task / execute / dead_run.py                          dead_run.<lambda>                    fleet              2
deltasolv            Reconcile / sweep / green_light_reply.py                    green_light_reply.thread             planner-oauth      2
deltasolv            Reconcile / sweep / reconcile.py                            repo_held_epics._thread              planner-oauth      2
atlas                Reconcile / sweep / reconcile.py                            reconcile.sweep_idle                 planner-oauth      1
bureau-pipeline      Hygiene / read / hygiene.py                                 board_snapshot.counted               undeclared         1
bureau-pipeline      Hygiene / summary / hygiene.py                              hygiene.newest_summary_digest        undeclared         1
bureau-pipeline      Operator Agent / credentials / operator_do.py               operator_do._linear_user             fleet              1
deltasolv            Agent Plan / plan / answer_into_card.py                     answer_into_card._read_description   planner-oauth      1
deltasolv            Agent Plan / plan / answer_into_card.py                     answer_into_card.write               planner-oauth      1
deltasolv            Agent Plan / plan / dedupe_dispatch.py                      dedupe_dispatch._live_card           planner-oauth      1
deltasolv            Agent Plan / plan / epic_cap.py                             epic_cap.read_epic                   planner-oauth      1
deltasolv            Agent Plan / plan / linear_ops.py                           linear_ops.children-detail           planner-oauth      1
deltasolv            Agent Plan / plan / linear_ops.py                           linear_ops.comment                   planner-oauth      1
deltasolv            Agent Plan / plan / linear_ops.py                           linear_ops.count-comments            planner-oauth      1
deltasolv            Agent Plan / plan / linear_ops.py                           linear_ops.remove-label              planner-oauth      1
deltasolv            Agent Plan / plan / planner_allowance.py                    planner_allowance.read               planner-oauth      1
deltasolv            Agent Plan / plan / planning_classify.py                    planning_classify.run                planner-oauth      1
deltasolv            Agent Plan / plan / planning_route.py                       planning_route._cmd_decide           planner-oauth      1
deltasolv            Agent Plan / plan / proof_and_demo.py                       routing_verdict.stamp_card           planner-oauth      1
deltasolv            Agent Plan / plan / reconcile.py                            reconcile._blocker_card              planner-oauth      1
deltasolv            Agent Plan / plan / reconcile.py                            reconcile._blocker_epic              planner-oauth      1
deltasolv            Agent Plan / plan / reconcile.py                            reconcile._fetch_active_cards        planner-oauth      1
deltasolv            Agent Plan / plan / reconcile.py                            reconcile._read_epic_records         planner-oauth      1
deltasolv            Agent Plan / plan / reconcile.py                            reconcile.backlog_children           planner-oauth      1
deltasolv            Agent Plan / plan / reconcile.py                            reconcile.complete_inverse_relations planner-oauth      1
deltasolv            Agent Plan / plan / reconcile.py                            reconcile.epic_thread                planner-oauth      1
deltasolv            Agent Plan / plan / reconcile.py                            rereview_watch._state_history        planner-oauth      1
deltasolv            Agent Plan / plan / validate_card.py                        validate_card._comment_bodies        planner-oauth      1
deltasolv            Agent Plan / plan / validate_card.py                        validate_card._fetch_card            planner-oauth      1
deltasolv            Agent Plan / plan / validate_card.py                        validate_card.cmd_gate               planner-oauth      1
deltasolv            Pipeline Medic / environment_hold / reviewer_environment.py reviewer_environment.post_hold       fleet              1
deltasolv            Reconcile / sweep / reconcile.py                            mid_epic._write_unless_moved         planner-oauth      1
deltasolv            Reconcile / sweep / reconcile.py                            mid_epic.read_epic                   planner-oauth      1
------------------------------------------------------------------------------------------------------------------------------------------
deltasolv            Agent Task / execute / linear_ops.py                        TOTAL                                                 154
deltasolv            Agent Task / execute / dead_run.py                          TOTAL                                                 146
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                  96
bureau-pipeline      Reconcile / sweep / reconcile.py                            TOTAL                                                  76
deltasolv            Reconcile / sweep / reconcile.py                            TOTAL                                                  74
agent-bureau         Reconcile / sweep / reconcile.py                            TOTAL                                                  68
foundry              Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                  64
foundry              Reconcile / sweep / reconcile.py                            TOTAL                                                  52
bureau-pipeline      Operator Agent / decide / operator_agent.py                 TOTAL                                                  49
foundry              Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                  44
portico              Reconcile / sweep / reconcile.py                            TOTAL                                                  40
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                  36
deltasolv            Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                  30
bureau-pipeline      Reconcile / sweep / proof_dispatch.py                       TOTAL                                                  28
delete-sandbox       Reconcile / sweep / reconcile.py                            TOTAL                                                  25
deltasolv            Agent Task / execute / agent_task_snapshot.py               TOTAL                                                  25
deltasolv            Agent Task / execute / dedupe_dispatch.py                   TOTAL                                                  25
deltasolv            Pipeline Medic / classify / medic_retry.py                  TOTAL                                                  24
portico              Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                  24
agent-bureau         Reconcile / sweep / proof_dispatch.py                       TOTAL                                                  23
deltasolv            Pipeline Medic / retry_declined / medic_retry.py            TOTAL                                                  22
deltasolv            Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                  21
foundry              Reconcile / sweep / proof_dispatch.py                       TOTAL                                                  20
handover-sandbox     Reconcile / sweep / reconcile.py                            TOTAL                                                  20
onboard-sandbox-6    Reconcile / sweep / reconcile.py                            TOTAL                                                  20
pause-sandbox        Reconcile / sweep / reconcile.py                            TOTAL                                                  20
agent-bureau-demo    Reconcile / sweep / reconcile.py                            TOTAL                                                  16
delete-sandbox       Reconcile / sweep / proof_dispatch.py                       TOTAL                                                  15
atlas                Reconcile / sweep / reconcile.py                            TOTAL                                                  14
bureau-pipeline      Hygiene / keep / hygiene.py                                 TOTAL                                                  13
deltasolv            Agent Plan / plan / plan_child_verdicts.py                  TOTAL                                                  13
deltasolv            Agent Plan / plan / reconcile.py                            TOTAL                                                  13
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py           TOTAL                                                  12
handover-sandbox     Reconcile / sweep / proof_dispatch.py                       TOTAL                                                  12
onboard-sandbox-6    Reconcile / sweep / proof_dispatch.py                       TOTAL                                                  12
pause-sandbox        Reconcile / sweep / proof_dispatch.py                       TOTAL                                                  12
deltasolv            Agent Plan / plan / linear_ops.py                           TOTAL                                                  11
deltasolv            Reconcile / sweep / proof_dispatch.py                       TOTAL                                                   9
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                   8
bureau-pipeline      Triage Repair / select / triage_repair.py                   TOTAL                                                   8
portico              Reconcile / sweep / proof_dispatch.py                       TOTAL                                                   8
deltasolv            Agent Plan / plan / epic_cap.py                             TOTAL                                                   6
delete-sandbox       Reconcile / sweep / green_light_reply.py                    TOTAL                                                   5
delete-sandbox       Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                   5
delete-sandbox       Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                   5
deltasolv            Reconcile / sweep / green_light_reply.py                    TOTAL                                                   5
agent-bureau         Reconcile / sweep / green_light_reply.py                    TOTAL                                                   4
agent-bureau-demo    Reconcile / sweep / green_light_reply.py                    TOTAL                                                   4
agent-bureau-demo    Reconcile / sweep / proof_dispatch.py                       TOTAL                                                   4
agent-bureau-demo    Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                   4
agent-bureau-demo    Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                   4
bureau-pipeline      Reconcile / sweep / green_light_reply.py                    TOTAL                                                   4
foundry              Reconcile / sweep / green_light_reply.py                    TOTAL                                                   4
handover-sandbox     Reconcile / sweep / green_light_reply.py                    TOTAL                                                   4
handover-sandbox     Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                   4
handover-sandbox     Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                   4
onboard-sandbox-6    Reconcile / sweep / green_light_reply.py                    TOTAL                                                   4
onboard-sandbox-6    Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                   4
onboard-sandbox-6    Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                   4
pause-sandbox        Reconcile / sweep / green_light_reply.py                    TOTAL                                                   4
pause-sandbox        Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                   4
pause-sandbox        Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                   4
portico              Reconcile / sweep / green_light_reply.py                    TOTAL                                                   4
atlas                Reconcile / sweep / green_light_reply.py                    TOTAL                                                   3
atlas                Reconcile / sweep / proof_dispatch.py                       TOTAL                                                   3
atlas                Reconcile / sweep / proof_overdue_act.py                    TOTAL                                                   3
atlas                Reconcile / sweep / proof_overdue_sweep.py                  TOTAL                                                   3
deltasolv            Agent Plan / plan / dedupe_dispatch.py                      TOTAL                                                   3
deltasolv            Agent Plan / plan / planning_route.py                       TOTAL                                                   3
deltasolv            Agent Plan / plan / validate_card.py                        TOTAL                                                   3
bureau-pipeline      Alarm Repair / select / alarm_repair.py                     TOTAL                                                   2
deltasolv            Agent Plan / plan / answer_into_card.py                     TOTAL                                                   2
bureau-pipeline      Hygiene / read / hygiene.py                                 TOTAL                                                   1
bureau-pipeline      Hygiene / summary / hygiene.py                              TOTAL                                                   1
bureau-pipeline      Operator Agent / credentials / operator_do.py               TOTAL                                                   1
deltasolv            Agent Plan / plan / planner_allowance.py                    TOTAL                                                   1
deltasolv            Agent Plan / plan / planning_classify.py                    TOTAL                                                   1
deltasolv            Agent Plan / plan / proof_and_demo.py                       TOTAL                                                   1
deltasolv            Pipeline Medic / environment_hold / reviewer_environment.py TOTAL                                                   1

door answers, last 1h — per reader and bucket
repo                 reader                                            budget         served board/no-token board/unavailable cards/older-than-needed cards/thread-incomplete
-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          planner-oauth      53              0                 0                       0                       0
bureau-pipeline      Reconcile / sweep / reconcile.py                  planner-oauth      52              0                 0                       0                       0
agent-bureau         Reconcile / sweep / reconcile.py                  planner-oauth      44              0                 0                       0                       4
portico              Reconcile / sweep / reconcile.py                  planner-oauth      36              0                 0                       0                       0
bureau-pipeline      Alarm Repair / select / alarm_repair.py           planner-oauth      30              0                 0                       0                       0
agent-bureau-demo    Reconcile / sweep / reconcile.py                  planner-oauth      24              0                 0                       0                       0
agent-bureau         Reconcile / sweep / proof_dispatch.py             planner-oauth      18              0                 0                       0                       0
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py        planner-oauth      12              0                 0                       0                       0
atlas                Reconcile / sweep / reconcile.py                  planner-oauth      12              2                 1                       0                       0
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             planner-oauth      12              0                 0                       0                       0
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        planner-oauth      12              0                 0                       0                       0
bureau-pipeline      Triage Repair / select / triage_repair.py         planner-oauth       8              0                 0                       0                       0
portico              Reconcile / sweep / proof_overdue_sweep.py        planner-oauth       8              0                 0                       0                       0
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py planner-oauth       7              0                 0                       8                       0
agent-bureau-demo    Reconcile / sweep / proof_dispatch.py             planner-oauth       4              0                 0                       0                       0
agent-bureau-demo    Reconcile / sweep / proof_overdue_act.py          planner-oauth       4              0                 0                       0                       0
agent-bureau-demo    Reconcile / sweep / proof_overdue_sweep.py        planner-oauth       4              0                 0                       0                       0
portico              Reconcile / sweep / proof_dispatch.py             planner-oauth       4              0                 0                       0                       0
atlas                Reconcile / sweep / proof_dispatch.py             planner-oauth       3              0                 0                       0                       0
atlas                Reconcile / sweep / proof_overdue_act.py          planner-oauth       3              0                 0                       0                       0
atlas                Reconcile / sweep / proof_overdue_sweep.py        planner-oauth       3              0                 0                       0                       0
-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------
```

relay-dispatch:

```
atlas              .github/workflows/reconcile.yml        takes          46546707096 2026-11-30 16:37 PT
deltasolv          .github/workflows/reconcile.yml        takes          46548000740 2026-11-30 16:46 PT
agent-bureau       .github/workflows/reconcile.yml        takes          46548806557 2026-11-30 16:52 PT
agent-bureau-demo  .github/workflows/reconcile.yml        does not take  none
bureau-pipeline    .github/workflows/self-reconcile.yml   takes          46546161866 2026-11-30 16:33 PT
portico            .github/workflows/reconcile.yml        takes          46548562480 2026-11-30 16:51 PT
foundry            .github/workflows/reconcile.yml        takes          46548563392 2026-11-30 16:51 PT
delete-sandbox     .github/workflows/reconcile.yml        takes          46546162334 2026-11-30 16:33 PT
handover-sandbox   .github/workflows/reconcile.yml        takes          46546162374 2026-11-30 16:33 PT
pause-sandbox      .github/workflows/reconcile.yml        takes          46546952326 2026-11-30 16:39 PT
onboard-sandbox-6  .github/workflows/reconcile.yml        takes          46547751422 2026-11-30 16:45 PT
```

The `read fallbacks, last 1h` table does not hold zero rows: it holds 15 fallbacks in four rows — bureau-pipeline Triage Repair / unrepaired / triage_unrepaired.py, cards, older-than-needed, 8; agent-bureau Reconcile / sweep / reconcile.py, cards, thread-incomplete, 4; atlas Reconcile / sweep / reconcile.py, board, no-token, 2; atlas Reconcile / sweep / reconcile.py, board, unavailable, 1 — and its `door off` line names delete-sandbox, deltasolv, foundry, handover-sandbox, onboard-sandbox-6 and pause-sandbox as never asking the door; the one repo whose reconcile stub does not take the dispatch is agent-bureau-demo.
~~~~

## Quoted: this run's reading of the hour

`GH_TOKEN=$GH_READ_TOKEN python3 scripts/check_linear_budget.py --repo agent-bureau --repo agent-bureau-demo --repo bureau-pipeline --repo portico --repo foundry --repo delete-sandbox --repo handover-sandbox --repo pause-sandbox --repo onboard-sandbox-6 --end 2026-11-30T22:00:00Z --hours 1 --deadline 480`, run 46671730810, at `060142e9c7c164354f302f1f9cd39063e1b35f45` (a clean worktree of that commit), 2026-12-01 06:51 PT, exit 0. Its output, from the spend table to the `door off` line, is identical line for line to the reading run 46660902056 took at the same commit at 05:54 PT, and to the reading run 46552598159 took at `2e892ba7a5b52a61c9570ae1c400a1dc9bf14763` on 2026-11-30 17:22 PT. Here are its spend table, its `runs listed` line and its fallback table:

~~~~text
linear budget, last 1h
repo                 workflow                          runs   spent  max/run
----------------------------------------------------------------------------
bureau-pipeline      Reconcile [planner-oauth]            4     212       53
foundry              Reconcile [planner-oauth]            4     184       46
agent-bureau         Reconcile [planner-oauth]            4     131       35
portico              Reconcile [planner-oauth]            4      76       19
delete-sandbox       Reconcile                            5      55       11
bureau-pipeline      Operator Agent [planner-oauth]       1      49       49
handover-sandbox     Reconcile                            4      44       11
onboard-sandbox-6    Reconcile [planner-oauth]            4      44       11
pause-sandbox        Reconcile [planner-oauth]            4      44       11
agent-bureau-demo    Reconcile [planner-oauth]            4      32        8
bureau-pipeline      Triage Repair [planner-oauth]        4      20        5
bureau-pipeline      Hygiene                              1      15       15
foundry              Reconcile [undeclared]               4       8        3  (4 line(s) unknown/rolled)
bureau-pipeline      Reconcile [undeclared]               4       6        3  (5 line(s) unknown/rolled)
delete-sandbox       Reconcile [undeclared]               5       6        2  (5 line(s) unknown/rolled)
pause-sandbox        Reconcile [undeclared]               4       5        3  (5 line(s) unknown/rolled)
agent-bureau         Reconcile [undeclared]               4       3        3  (4 line(s) unknown/rolled)
handover-sandbox     Reconcile [undeclared]               4       3        2  (4 line(s) unknown/rolled)
bureau-pipeline      Alarm Repair [planner-oauth]         2       2        1
onboard-sandbox-6    Reconcile [undeclared]               4       2        2  (4 line(s) unknown/rolled)
bureau-pipeline      Operator Agent                       1       1        1
portico              Reconcile [undeclared]               4       1        1  (4 line(s) unknown/rolled)
agent-bureau         Standards Sync                       2       0        0
agent-bureau-demo    Reconcile [undeclared]               4       0        0  (4 line(s) unknown/rolled)
bureau-pipeline      Channel Watch                        6       0        0
bureau-pipeline      Nightly Watch                        1       0        0
----------------------------------------------------------------------------
TOTAL                                                    92     943   (52 run(s) empty log: no job ran)
runs listed, 1h to 2026-11-30T22:00:00Z: agent-bureau 10, agent-bureau-demo 8, bureau-pipeline 38, delete-sandbox 10, foundry 8, handover-sandbox 8, onboard-sandbox-6 8, pause-sandbox 8, portico 8
runs in progress, not read: none

read fallbacks, last 1h — reads only: Linear writes and the console's own Linear sync never print the line
repo                 reader                                            read             reason          count
-------------------------------------------------------------------------------------------------------------
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py cards            older-than-needed      8
agent-bureau         Reconcile / sweep / reconcile.py                  cards            thread-incomplete      4
-------------------------------------------------------------------------------------------------------------
TOTAL                12 fallback(s) in 22 run(s) read in mode on
door off: delete-sandbox 5 run(s), foundry 4 run(s), handover-sandbox 4 run(s), onboard-sandbox-6 4 run(s), pause-sandbox 4 run(s) — mode off or shadow: those runs never asked the door, so their silence is not zero fallbacks
~~~~

And the 24-hour read the lag row calls for, `GH_TOKEN=$GH_READ_TOKEN python3 scripts/check_linear_budget.py --repo bureau-pipeline --workflow "Agent Plan" --workflow "Agent Task" --hours 24 --end 2026-11-30T22:00:00Z`, at the same commit, 2026-12-01 06:52 PT, exit 0. Its output down to the fallback table is the same as runs 46660902056's and 46552598159's:

~~~~text
linear budget, last 24h
repo                 workflow                          runs   spent  max/run
----------------------------------------------------------------------------
----------------------------------------------------------------------------
TOTAL                                                     0       0
runs listed, 24h to 2026-11-30T22:00:00Z: bureau-pipeline 872
runs in progress, not read: none

read fallbacks, last 24h — reads only: Linear writes and the console's own Linear sync never print the line
no read-fallback line in the window: 0 run(s) read in mode on
~~~~

## Listed: the 43 Reconcile runs with a fallback

These are the scheduled bureau-pipeline Reconcile runs, from DRE-9251's merge to the hour's end, whose log holds a line opening `read-fallback:`. 1,691 runs were read, by run 46552598159, again, all of them, by run 46660902056 on 2026-12-01 between 05:56 and 05:58 PT, and again, all of them, by run 46671730810 between 06:55 and 06:58 PT. All three readings found these 43 runs and these alert lines. Each run is listed with its `read-fallback-alert:` line, whole.

| Run | Started | `read-fallback:` lines | Alert line |
| -- | -- | -- | -- |
| 43341926738 | 2026-11-12 17:03 PT | 2 | `read-fallback-alert: raised repo=bureau-pipeline 2 fallback(s) from 3 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×2` |
| 43354536475 | 2026-11-12 18:47 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 43356378903 | 2026-11-12 19:03 PT | 1 | `read-fallback-alert: repeat repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 43361224590 | 2026-11-12 19:47 PT | 2 | `read-fallback-alert: raised repo=bureau-pipeline 2 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=missing-field ×1; reader="Reconcile / sweep / proof_overdue_act.py" read=cards reason=missing-field ×1` |
| 43386455871 | 2026-11-12 23:32 PT | 6 | `read-fallback-alert: raised repo=bureau-pipeline 6 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×2; reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×4` |
| 43483538303 | 2026-11-13 10:31 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 43666048478 | 2026-11-14 18:04 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 43669357175 | 2026-11-14 18:46 PT | 2 | `read-fallback-alert: raised repo=bureau-pipeline 2 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×2` |
| 43671842033 | 2026-11-14 19:19 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 43672791466 | 2026-11-14 19:32 PT | 1 | `read-fallback-alert: repeat repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 43692756808 | 2026-11-15 00:04 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 3 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 43710531724 | 2026-11-15 03:46 PT | 4 | `read-fallback-alert: raised repo=bureau-pipeline 4 fallback(s) from 3 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=relations-stale ×1; reader="Reconcile / sweep / proof_dispatch.py" read=cards reason=relations-stale ×1; reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=relations-stale ×1; reader="Reconcile / sweep / proof_overdue_act.py" read=cards reason=relations-stale ×1` |
| 43887568250 | 2026-11-16 06:36 PT | 2 | `read-fallback-alert: raised repo=bureau-pipeline 2 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_dispatch.py" read=cards reason=no-token ×1; reader="Reconcile / sweep / proof_dispatch.py" read=cards reason=unavailable ×1` |
| 43977853223 | 2026-11-16 15:16 PT | 4 | `read-fallback-alert: raised repo=bureau-pipeline 4 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=no-token ×1; reader="Reconcile / sweep / reconcile.py" read=cards reason=unavailable ×3` |
| 44043586994 | 2026-11-17 00:04 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 44070457207 | 2026-11-17 03:03 PT | 4 | `read-fallback-alert: raised repo=bureau-pipeline 4 fallback(s) from 3 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×1; reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×3` |
| 44263832608 | 2026-11-18 00:04 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 3 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 44437749385 | 2026-11-18 17:33 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×1` |
| 44499541863 | 2026-11-19 01:46 PT | 7 | `read-fallback-alert: raised repo=bureau-pipeline 7 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×3; reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×4` |
| 44502083798 | 2026-11-19 02:03 PT | 4 | `read-fallback-alert: repeat repo=bureau-pipeline 4 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×1; reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×3` |
| 44569963796 | 2026-11-19 08:46 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 44629532742 | 2026-11-19 14:32 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 44671864421 | 2026-11-19 20:03 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 44699616093 | 2026-11-20 00:04 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 44705247120 | 2026-11-20 00:46 PT | 2 | `read-fallback-alert: raised repo=bureau-pipeline 2 fallback(s) from 3 process(es) — reader="Reconcile / sweep / proof_overdue_act.py" read=cards reason=no-token ×1; reader="Reconcile / sweep / proof_overdue_act.py" read=cards reason=unavailable ×1` |
| 44871317176 | 2026-11-20 21:32 PT | 2 | `read-fallback-alert: raised repo=bureau-pipeline 2 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×2` |
| 44980088234 | 2026-11-21 19:19 PT | 13 | `read-fallback-alert: raised repo=bureau-pipeline 13 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_overdue_act.py" read=cards reason=no-token ×1; reader="Reconcile / sweep / proof_overdue_act.py" read=cards reason=unavailable ×12` |
| 45001033253 | 2026-11-22 00:03 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 45068329412 | 2026-11-22 12:46 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 45071196299 | 2026-11-22 13:16 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 3 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 45072627305 | 2026-11-22 13:32 PT | 1 | `read-fallback-alert: repeat repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×1` |
| 45135829608 | 2026-11-23 00:05 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 3 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 45368400400 | 2026-11-24 01:46 PT | 11 | `read-fallback-alert: raised repo=bureau-pipeline 11 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×3; reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×4; reader="Reconcile / sweep / proof_dispatch.py" read=board reason=stale ×2; reader="Reconcile / sweep / proof_dispatch.py" read=cards reason=stale ×2` |
| 45458260490 | 2026-11-24 10:19 PT | 4 | `read-fallback-alert: raised repo=bureau-pipeline 4 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×1; reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×3` |
| 45573091719 | 2026-11-25 00:04 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 3 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 45622231593 | 2026-11-25 05:18 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×1` |
| 45657590525 | 2026-11-25 08:46 PT | 4 | `read-fallback-alert: raised repo=bureau-pipeline 4 fallback(s) from 4 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×1; reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×3` |
| 45676114826 | 2026-11-25 10:32 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 3 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×1` |
| 45780082121 | 2026-11-26 00:04 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 2 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 45782544889 | 2026-11-26 00:22 PT | 1 | `read-fallback-alert: repeat repo=bureau-pipeline 1 fallback(s) from 2 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 45821254365 | 2026-11-26 04:36 PT | 4 | `read-fallback-alert: repeat repo=bureau-pipeline 4 fallback(s) from 3 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=relations-stale ×1; reader="Reconcile / sweep / proof_dispatch.py" read=cards reason=relations-stale ×1; reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=relations-stale ×1; reader="Reconcile / sweep / proof_overdue_act.py" read=cards reason=relations-stale ×1` |
| 45962833695 | 2026-11-27 00:04 PT | 1 | `read-fallback-alert: raised repo=bureau-pipeline 1 fallback(s) from 3 process(es) — reader="Reconcile / sweep / proof_overdue_sweep.py" read=cards reason=stale ×1` |
| 46132058626 | 2026-11-28 01:46 PT | 11 | `read-fallback-alert: raised repo=bureau-pipeline 11 fallback(s) from 3 process(es) — reader="Reconcile / sweep / reconcile.py" read=board reason=stale ×3; reader="Reconcile / sweep / reconcile.py" read=cards reason=stale ×4; reader="Reconcile / sweep / proof_dispatch.py" read=board reason=stale ×2; reader="Reconcile / sweep / proof_dispatch.py" read=cards reason=stale ×2` |
