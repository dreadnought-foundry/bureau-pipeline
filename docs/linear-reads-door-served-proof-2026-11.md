# PROOF record — DRE-9314: PROOF: an hour of bureau-pipeline's Linear reads after the door-served moves, and every one of the ledger's 134 move rows moved, kept or waiting (epic: part two of the Linear switch-off, whose id no Linear command this run holds reads)

**Status: FAIL.**

## How this was recorded

- Run: Proof Task run 46941099088, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46941099088, dispatched as "timed re-run after not-before 2026-12-02 10:15 PT at 32b222f". It started 2026-12-02 10:31 PT and read everything between 10:32 PT and 10:45 PT. It resumed the record the first run (46847747329, 01:06 PT) wrote on this branch, merged `main` into it, and amends every row.
- Release observed: the `stable` tag points at `4dec218e6dda9dca1553ae08387069a0d9b3fd7b`, the merge of bureau-pipeline #1576, committed 2026-12-02 04:28 PT. Promote Channel run 46885806067 moved it there at 05:03 PT (`pipeline-channel: state=current behind=0 since=none tag=4dec218 head=4dec218`). `main` is at `01322ed`, 3 commits ahead. Promote Channel run 46940788954 refused that commit at 10:29 PT (`harness-failed: not promoting 01322ed…`).
- When `stable` first carried every build card: Promote Channel run 46850858168 moved the tag to `76c935e`, DRE-9313's merge, at 01:35 PT. Its log reads `pipeline-channel: state=current behind=0 since=none tag=76c935e head=76c935e gate=none scenarios=none` at 2026-12-02T09:35:48Z.
- The hour: the newest build-card merge is DRE-9313's #1574 at 2026-12-02 01:02 PT. `stable` carried it from 01:35 PT. The first whole weekday hour between 09:00 and 17:00 PT after both is Wednesday 2026-12-02 09:00–10:00 PT, which is 17:00–18:00 UTC. It had closed when this run started.
- Both checks ran in a detached worktree at `stable` `4dec218`.
- GitHub's run listing caught up over 10 minutes. The budget check, run eight times at that commit between 10:33 and 10:43 PT (once with `--by-caller`), listed 23, 27, 29 (four times), 30 and then 32 runs for the hour. An unfiltered `gh run list` at 10:38 PT gave the same 32. The record quotes the run that listed all 32 (10:43 PT). The three silent copy reads below stand in each reading whose tables this run kept, the ones that listed 23, 27 and 32 runs.
- Local run: `PROOF_LOCAL_STATUS=none`. This card has no `Local screen:` row.

## Identities

- **GitHub, observed:** `GH_READ_TOKEN`, the read-only App token. It made every GitHub read in this record: `gh pr list`, `gh api` (the tag ref, the eight compares, run listings, runs and jobs), `gh run list`, `gh run view --log`, and the `gh` calls `check_linear_budget.py` makes. The refused write was `GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-46941099088 -f sha=4dec218e6dda9dca1553ae08387069a0d9b3fd7b`, and GitHub answered `{"message":"Resource not accessible by integration",…,"status":"403"}` (`HTTP 403`). A read of that ref afterwards answered `404`, so no ref was created.
- **GitHub, written:** `GH_TOKEN`, the worker token. It pushed `agent/DRE-9314-proof-record` and did nothing else.
- **Linear:** `LINEAR_API_KEY`, the fleet key. It made eight `state-of` reads, posted the heartbeats and will post the actor marker. It wrote to no other card and never moved or edited this one. linear requests: 15 of 40. 10 come from the `linear-calls:` lines captured before this record was written: the `⏳ 1/5` and `⏳ 2/5` heartbeats and the eight `state-of` reads. Five come after it: the `⏳ 3/5`, `⏳ 4/5` and `⏳ 5/5` heartbeats, the name guard's one read before the push, and the actor marker, counted as 1 each.
- **AWS:** aws: none. No proof role is provided, and no row here needs one.
- **Console proof-reader:** not used. This card has no `Sandbox press:` row.
- **Scratch:** none was created.

## Criteria

| Criterion | Result |
| -- | -- |
| Release: for each of DRE-9306, DRE-9307, DRE-9308, DRE-9309, DRE-9310, DRE-9311, DRE-9312, DRE-9313, the record names its state as `state-of` reads it (`Done`) and its merged pull request in bureau-pipeline, read with `gh pr list --repo dreadnought-foundry/bureau-pipeline --state merged --search DRE-<n> --json number,url,headRefName,mergeCommit,mergedAt` and taken as the one whose head branch opens `agent/DRE-<n>-`, with its `mergedAt` in PT. It names the commit the `stable` tag points at (`gh api repos/dreadnought-foundry/bureau-pipeline/git/ref/tags/stable`), and for each merge commit the `status` of `gh api repos/dreadnought-foundry/bureau-pipeline/compare/<merge commit>...<stable commit>`, `ahead` or `identical`. | Met. Read at 10:32–10:33 PT. `stable` points at `4dec218e6dda9dca1553ae08387069a0d9b3fd7b`. DRE-9306 `Done`, #1534 `agent/DRE-9306-direct-reads-sort`, merge `9e2ba00df0491bf2caae379e2e83d13897f0a2d1`, 2026-12-01 08:12 PT, compare `ahead` (ahead_by 216). DRE-9307 `Done`, #1536 `agent/DRE-9307-door-reads`, `62f25d07706ffe0efb05b977b912d5e99a2b49f4`, 2026-12-01 09:44 PT, `ahead` (211). DRE-9308 `Done`, #1547 `agent/DRE-9308-reconcile-door-reads`, `8f4e2893a6a5393f69b1cd4701be1283f9b66c75`, 2026-12-01 13:47 PT, `ahead` (139). DRE-9309 `Done`, #1556 `agent/DRE-9309-proof-sweep-door-reads`, `dd7818684d2743d02de1db73b68b787440d346b1`, 2026-12-01 15:13 PT, `ahead` (120). DRE-9310 `Done`, #1564 `agent/DRE-9310-linear-ops-door-reads`, `a05e1c5742ded80f6bf7c64dd40076fabc5a2e78`, 2026-12-01 18:15 PT, `ahead` (79). DRE-9311 `Done`, #1566 `agent/DRE-9311-planning-build-review-door-reads`, `be38cc3f1431e55d10b8aaa45d7fb67cad171f2d`, 2026-12-01 20:39 PT, `ahead` (63). DRE-9312 `Done`, #1567 `agent/DRE-9312-repair-medic-door-reads`, `74e06ca8d14ecaa8fec4695ccb12acaffcd044bb`, 2026-12-01 23:44 PT, `ahead` (41). DRE-9313 `Done`, #1574 `agent/DRE-9313-groomer-door-reads`, `76c935e91280866ef2afad332e298ec860df6a18`, 2026-12-02 01:02 PT, `ahead` (20). Every compare reads `behind_by` 0, and each search returned exactly the one pull request named. |
| The ledger, row by row: the record lists the 134 rows `git show d8ae3bc:config/linear-direct-reads.json` marks `move`, and for each says which one of three it is in `config/linear-direct-reads.json` at the `stable` commit — gone (and `python3 scripts/check_linear_reads.py` at that commit finds no site of that name), `kept` (quoting its `card` and its reason), or `move` with a reason that carries `Waits for the console to serve` (quoting the reads it names). It gives the three counts, which add up to 134, and names any row that is none of the three. | Met. At `d8ae3bc` the ledger has 134 `move` rows (and 11 `kept`). At `stable` `4dec218` the counts are 40 gone, 41 `kept` and 53 `move` waiting for the console, which is 134. No row is none of the three. None of the 40 gone rows is among the 112 sites `check_linear_reads.scan` finds at that commit. Each row is listed below under "The ledger, row by row", with its card and reason quoted. |
| The check: the record quotes the first line of `python3 scripts/check_linear_reads.py` run at the `stable` commit (`linear-reads-check: <n> read site(s) found, <m> listed (<k> kept), …`) and its exit code, 0, and quotes the five lines or rows that name `door_reads.linear_cards`, `door_reads.linear_board`, `door_reads.linear_dependents`, `door_reads.linear_search` and `door_reads.linear_workflow_states` as listed sites. It also quotes the rows of `reconcile._live_queued_card` and `reconcile._unrouted_watchdog_cards` in `config/linear-direct-reads.json` at the `stable` commit, each `kept` with its `card` and reason, and says the check lists both as found sites, neither pending. | Met. At `stable` `4dec218`, `python3 scripts/check_linear_reads.py` printed `linear-reads-check: 112 read site(s) found, 112 listed (54 kept), 0 pending, 0 new, 0 gone` and exited 0. The five door copies are listed sites. Each ledger row reads `{"caller": "door_reads.linear_<x>", "class": "move", "reason": "The read door's Linear copy of its <x> read: a reader moved onto the door reads Linear through it when the door cannot answer, and its run names that in a read-fallback: line. DRE-9179 removes it with the fallback.", "card": null}`. `<x>` is `cards`, `board`, `dependents`, `search` and `workflow-states` for callers `door_reads.linear_cards`, `door_reads.linear_board`, `door_reads.linear_dependents`, `door_reads.linear_search` and `door_reads.linear_workflow_states`. All five are among the 112 sites `check_linear_reads.scan` finds. `reconcile._live_queued_card` reads `kept`, card `DRE-9306`: "Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — it is the live re-check of one Queued card before a promotion, a prose-claim refusal and an agent-blocker resolve, the read `backlog_children` made for one card before DRE-9308 gave it this name." `reconcile._unrouted_watchdog_cards` reads `kept`, card `DRE-9306`: "Kept on Linear by name: the console's store holds no card without a `repo:` label (design D1), and the door serves this repo's work lanes alone, so the stranded watchdog reads the cards no repo can route, with no label or a slug off the sweep's map, from Linear — the read `_fetch_active_cards` made for it before DRE-9308 gave it this name." The check lists both as found sites, and neither is pending (`0 pending`). |
| The hour's reads: the run executes `python3 scripts/check_linear_budget.py --repo bureau-pipeline --end <the hour's end> --hours 1 --deadline 480` at the `stable` commit and quotes, whole, its spend table, its `runs listed` line, its `read fallbacks, last 1h` table and its `direct Linear reads, last 1h — per reader and site` table. It names the hour in PT and UTC. It sets the spend table's TOTAL beside the 292 Linear requests of bureau-pipeline's hour to 10:05 AM PT on 2026-11-06, and says in one sentence whether the hour's total is lower. | Met. The hour is 2026-12-02 09:00–10:00 PT, 17:00–18:00 UTC. At `stable` `4dec218`, `python3 scripts/check_linear_budget.py --repo bureau-pipeline --end 2026-12-02T18:00:00Z --hours 1 --deadline 480` exited 0 at 10:43 PT and printed `budget-check: bureau-pipeline 32 run log(s) read in 7.7s`. Its spend table, `runs listed` line (`runs listed, 1h to 2026-12-02T18:00:00Z: bureau-pipeline 32`), fallback table and direct-reads table are quoted whole below under "The hour's tables". The spend table's TOTAL is 267 requests over 25 runs, against 292 in bureau-pipeline's hour to 10:05 AM PT on 2026-11-06. The hour's total is lower, by 25 requests. Two earlier runs of the same command, before GitHub's listing had caught up, read 158 (23 runs listed) and 216 (27 runs listed). The totals of the 29- and 30-run readings were not kept. |
| The moved readers in that hour. From the direct-reads table, the record lists each row whose site is one of the rows the ledger check above found gone, or says in words that no such row stands. It then lists every row whose site is a `door_reads.linear_*` copy, with its reader and count. Beside each it gives the `read-fallback:` lines the fallback table gives that reader for that read, by reason. A reader whose copy reads in the hour outnumber those lines is a silent copy read. For each one, the record quotes one of its copy's `linear-read:` lines from a run in the hour, with the run's id, the step `gh run view --log` names for it, and the line's `caller=`. It also quotes that step's `BUREAU_READ` and `BUREAU_READ_CARD_MAX_AGE` as `git show <stable commit>:.github/workflows/<file>` gives them. Every silent copy read is a finding, and this row is not met while one stands. The sweep's two kept reads, `reconcile._live_queued_card` and `reconcile._unrouted_watchdog_cards`, are sites of their own and not copies, so their reads in the hour are listed apart, with their counts, and are not silent copy reads. There is one exception: a caller that is one of DRE-9310's three `card_via_door` readers (`linear_ops._fetch_thread`, `linear_ops._comment_target`, `linear_ops.cmd_description`), in a step that names no `BUREAU_READ_CARD_MAX_AGE`, has not been opted in by that step (DRE-8898), and the record lists it as such. A `reason=mode-unset` or `reason=no-max-age` line whose reader is a step that DRE-9311, DRE-9312 or DRE-9313 names in its table is a finding too: the record quotes it, and the row is not met while one stands. | Not met. history: the hour 2026-12-02 09:00–10:00 PT (17:00–18:00 UTC) closed before this run started at 10:31 PT, and its runs had finished — it recorded three silent copy reads. Gone sites: no row of the direct-reads table has a site among the 40 rows the ledger check found gone. Copy rows, all `door_reads.linear_cards`, each beside the fallback table's `read=cards` lines for that reader: (1) `Alarm Repair / select / alarm_repair.py`, 44, beside `not-found` 44, which is not silent. (2) `Triage Repair / unrepaired / triage_unrepaired.py`, 18, beside `older-than-needed` 14, which is silent: in run 46934837374 `gh run view --log` names step `Raise or resolve the unrepaired-cards alert` (job `List the cards the repair could not fix`) for `linear-read: reader="Triage Repair / unrepaired / triage_unrepaired.py" site=door_reads.linear_cards count=5 budget=planner-oauth process=2204@__run_2-8c99ce caller=door_reads.linear_cards` (09:52 PT), beside four `read-fallback:` lines. `git show 4dec218:.github/workflows/triage-repair.yml` gives that job `BUREAU_READ: ${{ vars.BUREAU_READ \|\| 'off' }}` and `BUREAU_READ_CARD_MAX_AGE: 300`. (3) `Hygiene / keep / hygiene.py`, 2, beside `older-than-needed` 1, which is silent: in run 46934213277 `gh run view --log` names step `Run the lanes over this owner's leg` (job `Keep dreadnought-foundry`) for `linear-read: reader="Hygiene / keep / hygiene.py" site=door_reads.linear_cards count=2 budget=undeclared process=2240@__run_2-66cf0b caller=door_reads.linear_cards` (09:42 PT), beside one `read-fallback:` line. `git show 4dec218:.github/workflows/hygiene.yml` gives the `keep` job `BUREAU_READ: ${{ vars.BUREAU_READ \|\| 'off' }}` and `BUREAU_READ_CARD_MAX_AGE: 300`. (4) `Reconcile / sweep / reconcile.py`, 3, beside no `read-fallback:` line at all, which is silent: in run 46932936160 `gh run view --log` names the step `UNKNOWN STEP` (job `call / sweep`) for `linear-read: reader="Reconcile / sweep / reconcile.py" site=door_reads.linear_cards count=1 budget=planner-oauth process=2415@sweep-f9ef76 caller=door_reads.linear_cards` (09:22 PT). The run's jobs API puts it in step 12, `Sweep`, which ran 09:21:07–09:22:11 PT. Run 46934601126 printed the other two (`count=2`, 09:48 PT). `git show 4dec218:.github/workflows/reconcile.yml` gives the `Sweep` step `BUREAU_READ: ${{ vars.BUREAU_READ \|\| 'off' }}` and names no `BUREAU_READ_CARD_MAX_AGE`. Every one of these lines' `caller=` is `door_reads.linear_cards`, none of DRE-9310's three `card_via_door` readers, so the exception covers none of them. Apart from the copy rows: `Agent Task / execute / linear_ops.py` read through the cards copy 3 times under site `linear_ops.dump-comments` (`--by-caller`), beside `older-than-needed` 3. The sweep's kept reads: `reconcile._unrouted_watchdog_cards`, 4 (`Reconcile / sweep / reconcile.py`), and `reconcile._live_queued_card`, no row in the hour. The fallback table holds no `reason=mode-unset` and no `reason=no-max-age` line. |
| Nothing is switched off: the record quotes the newest `read-fallback:` line in any bureau-pipeline run after the newest build-card merge whose reader names a script this epic moved, with the run's id and the step `gh run view --log` names for it — or, when no moved reader fell back, says so and gives the number of runs it read in mode `on`. | Met. The newest build-card merge is #1574 (DRE-9313) at 2026-12-02 01:02 PT. At 10:37 PT this run read the logs of the 15 runs created since 17:52 UTC that had finished and were not skipped. The newest `read-fallback:` line among them is `read-fallback: reader="Red-Main Repair / repair / repair_card.py" read=cards reason=mode-unset`, at 2026-12-02T18:30:11Z (10:30 PT), in Red-Main Repair run 46940789441, job `call / repair`. `gh run view --log` names its step `UNKNOWN STEP`, and the run's jobs API puts it in step 21, `File the repair's card`, which ran 10:30:08–10:30:11 PT. `repair_card.py` is a script DRE-9312 moved (its `repair_card.read_card` row is `move` at `d8ae3bc` and gone at `stable`). The same step printed two lines before it at 10:30 PT: `read=workflow-states reason=mode-unset` and `read=cards reason=mode-unset`. Runs still going at 10:37 PT, which were not read: this run, Agent Fix 46941635142 and Pipeline Tests 46937688487. |

## The hour's tables

`python3 scripts/check_linear_budget.py --repo bureau-pipeline --end 2026-12-02T18:00:00Z --hours 1 --deadline 480`, at `stable` `4dec218`, run at 10:43 PT. Its spend table, `runs listed` line, fallback table and direct-reads table, whole. The fourth table, the door's answers, follows them in the output and is not quoted.

```
linear budget, last 1h
repo                 workflow                          runs   spent  max/run
----------------------------------------------------------------------------
bureau-pipeline      Reconcile [planner-oauth]            4     142       40
bureau-pipeline      Alarm Repair [planner-oauth]         2      46       23
bureau-pipeline      Triage Repair [planner-oauth]        4      38       10
bureau-pipeline      Hygiene                              1      22       22
bureau-pipeline      Agent Task                           1      18       18
bureau-pipeline      Reconcile [undeclared]               4       1        1  (5 line(s) unknown/rolled)
bureau-pipeline      Channel Watch                        5       0        0
bureau-pipeline      Nightly Watch                        1       0        0
bureau-pipeline      Promote Channel                      1       0        0
bureau-pipeline      Reconcile                            1       0        0
bureau-pipeline      Red-Main Repair                      1       0        0
----------------------------------------------------------------------------
TOTAL                                                    25     267   (11 run(s) empty log: no job ran)
runs listed, 1h to 2026-12-02T18:00:00Z: bureau-pipeline 32
runs in progress, not read: none

read fallbacks, last 1h — reads only: Linear writes and the console's own Linear sync never print the line
repo                 reader                                            read             reason          count
-------------------------------------------------------------------------------------------------------------
bureau-pipeline      Agent Task / execute / __main__.py                cards            pull-request       70
bureau-pipeline      Alarm Repair / select / alarm_repair.py           cards            not-found          44
bureau-pipeline      Agent Task / execute / __main__.py                board            pull-request       38
bureau-pipeline      Agent Task / execute / __main__.py                board            malformed          20
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py cards            older-than-needed     14
bureau-pipeline      Agent Task / execute / __main__.py                search           unavailable        12
bureau-pipeline      Agent Task / execute / __main__.py                cards            unavailable        10
bureau-pipeline      Agent Task / execute / __main__.py                search           malformed          10
bureau-pipeline      Agent Task / execute / __main__.py                search           pull-request       10
bureau-pipeline      Agent Task / execute / __main__.py                dependents       pull-request        8
bureau-pipeline      Agent Task / execute / __main__.py                board            throttled           6
bureau-pipeline      Agent Task / execute / __main__.py                board            unavailable         6
bureau-pipeline      Agent Task / execute / __main__.py                search           refused             6
bureau-pipeline      Agent Task / execute / __main__.py                board            pipeline-ref-mismatch      4
bureau-pipeline      Agent Task / execute / __main__.py                board            refused             4
bureau-pipeline      Agent Task / execute / __main__.py                board            stale               4
bureau-pipeline      Agent Task / execute / linear_ops.py              cards            older-than-needed      3
bureau-pipeline      Agent Task / execute / __main__.py                board            closed              2
bureau-pipeline      Agent Task / execute / __main__.py                board            lane-not-held       2
bureau-pipeline      Agent Task / execute / __main__.py                board            no-token            2
bureau-pipeline      Agent Task / execute / __main__.py                board            timeout             2
bureau-pipeline      Agent Task / execute / __main__.py                cards            malformed           2
bureau-pipeline      Agent Task / execute / __main__.py                cards            not-found           2
bureau-pipeline      Agent Task / execute / __main__.py                cards            stale               2
bureau-pipeline      Agent Task / execute / __main__.py                dependents       malformed           2
bureau-pipeline      Agent Task / execute / __main__.py                search           closed              2
bureau-pipeline      Agent Task / execute / __main__.py                search           not-found           2
bureau-pipeline      Agent Task / execute / __main__.py                search           pipeline-ref-mismatch      2
bureau-pipeline      Agent Task / execute / __main__.py                search           stale               2
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         cards            older-than-needed      1
bureau-pipeline      Hygiene / keep / hygiene.py                       cards            older-than-needed      1
-------------------------------------------------------------------------------------------------------------
TOTAL                295 fallback(s) in 13 run(s) read in mode on

direct Linear reads, last 1h — per reader and site
repo                 reader                                            site                                 budget         count
--------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Alarm Repair / select / alarm_repair.py           door_reads.linear_cards              planner-oauth     44
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._lane_entry            planner-oauth     28
bureau-pipeline      Hygiene / keep / hygiene.py                       hygiene.linear                       undeclared        18
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py door_reads.linear_cards              planner-oauth     18
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._blocker_epic              planner-oauth     13
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._epic_children         planner-oauth     12
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._read_epic_records         planner-oauth     12
bureau-pipeline      Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      8
bureau-pipeline      Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch._with_relation_times  planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          proof_overdue._linear_lane_proofs    planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          proof_overdue._viewer_id             planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._linear_lane_proofs    planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._viewer_id             planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  break_glass.counts                   planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._repo_held_read            planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._unrouted_watchdog_cards   planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.epic_thread                planner-oauth      4
bureau-pipeline      Triage Repair / select / triage_repair.py         board_snapshot.counted               planner-oauth      4
bureau-pipeline      Triage Repair / select / triage_repair.py         triage_repair.select                 planner-oauth      4
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py board_snapshot.counted               planner-oauth      4
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py pipeline_notice._file_card_quietly   planner-oauth      4
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py triage_unrepaired.read               planner-oauth      4
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.advance                   fleet              3
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.dump-comments             fleet              3
bureau-pipeline      Reconcile / sweep / reconcile.py                  door_reads.linear_cards              planner-oauth      3
bureau-pipeline      Alarm Repair / select / alarm_repair.py           alarm_repair.decide                  planner-oauth      2
bureau-pipeline      Hygiene / keep / hygiene.py                       door_reads.linear_cards              undeclared         2
bureau-pipeline      Reconcile / sweep / reconcile.py                  hold.apply                           planner-oauth      2
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         dedupe_dispatch._live_card           fleet              1
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.state                     fleet              1
bureau-pipeline      Agent Task / execute / spoken_thread.py           spoken_thread.read                   fleet              1
bureau-pipeline      Hygiene / keep / hygiene.py                       hygiene_holds._thread                undeclared         1
bureau-pipeline      Hygiene / read / hygiene.py                       board_snapshot.counted               undeclared         1
--------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Reconcile / sweep / reconcile.py                  TOTAL                                                  70
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                  48
bureau-pipeline      Alarm Repair / select / alarm_repair.py           TOTAL                                                  46
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py TOTAL                                                  30
bureau-pipeline      Hygiene / keep / hygiene.py                       TOTAL                                                  21
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             TOTAL                                                   8
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   8
bureau-pipeline      Triage Repair / select / triage_repair.py         TOTAL                                                   8
bureau-pipeline      Agent Task / execute / linear_ops.py              TOTAL                                                   7
bureau-pipeline      Reconcile / sweep / green_light_reply.py          TOTAL                                                   4
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         TOTAL                                                   1
bureau-pipeline      Agent Task / execute / spoken_thread.py           TOTAL                                                   1
bureau-pipeline      Hygiene / read / hygiene.py                       TOTAL                                                   1
```

## The ledger, row by row

The 134 rows that `git show d8ae3bc:config/linear-direct-reads.json` marks `move`, in the ledger's order. Each row says what it is in `config/linear-direct-reads.json` at `stable` (`4dec218`). "Gone" means the row has left the ledger, and `check_linear_reads.scan` at that commit finds no site of that name.

Counts at `stable` `4dec218`: 40 gone, 41 `kept`, 53 `move` waiting for the console, and 0 none of the three. That is 134. They are the same, row for row, as the counts the first run read at `main` `76c935e`.

| # | Ledger row (`move` at `d8ae3bc`) | At `stable` `4dec218` |
| -- | -- | -- |
| 1 | `agent_task_snapshot._from_linear` | gone — the check finds no site of that name |
| 2 | `alarm-repair.yml#repair/Assemble the alarm's context` | gone — the check finds no site of that name |
| 3 | `alarm_repair.read_card` | gone — the check finds no site of that name |
| 4 | `answer_into_card._read_description` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — it reads the description it then rewrites.” |
| 5 | `backlog_cutover.read_population` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 6 | `board_snapshot.read_board` | `move` — “Waits for the console to serve a card's children by identifier; a card's lane history; a card's forward relations.” |
| 7 | `break_glass.counts` | `move` — “Waits for the console to serve the closed lanes (Done, Canceled) on the board.” |
| 8 | `break_glass.marker_provenance` | `move` — “Waits for the console to serve a card's label history, with who added each label.” |
| 9 | `card_snapshot._from_linear` | gone — the check finds no site of that name |
| 10 | `check_prose_blockers.live_identifiers` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 11 | `check_prose_blockers.read_card` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 12 | `classifier_cost.main` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 13 | `critic_score.read_card` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 14 | `dedupe_dispatch._one_off_card` | gone — the check finds no site of that name |
| 15 | `epic_cap._paged` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 16 | `epic_cap.read_epic` | `move` — “Waits for the console to serve a card's children by identifier; a card's lane history.” |
| 17 | `epic_todo_gate.lane_before_todo` | `move` — “Waits for the console to serve a card's lane history.” |
| 18 | `groom_context.read_closed_cards` | `move` — “Waits for the console to serve the closed lanes (Done, Canceled) on the board, with when each card closed.” |
| 19 | `groom_context.read_epics` | gone — the check finds no site of that name |
| 20 | `groom_context.read_initiatives` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and Linear's initiatives are not cards.” |
| 21 | `groom_lookups._matched_work` | `move` — “Waits for the console to serve when a card closed; a card's attachments; the parent of a card's parent.” |
| 22 | `groom_lookups._search` | gone — the check finds no site of that name |
| 23 | `groom_priority.annotate` | `move` — “Waits for the console to serve a card's priority history; a comment's bot author.” |
| 24 | `groom_readiness.read_epics` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 25 | `groom_readiness.read_named` | gone — the check finds no site of that name |
| 26 | `groom_verify._card` | gone — the check finds no site of that name |
| 27 | `groom_verify.read_card` | `move` — “Waits for the console to serve a card's attachments; a card's forward relations; a card's children by identifier.” |
| 28 | `groom_verify_agent._read_card` | `move` — “Waits for the console to serve a card's children by identifier; a card's lane history; a comment's bot author.” |
| 29 | `groomer._drafts_to_post` | gone — the check finds no site of that name |
| 30 | `groomer.accepted_draft` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — it reads the description it then rewrites.” |
| 31 | `groomer.cycle_ids` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and Linear's cycles are not cards.” |
| 32 | `groomer.hold_states` | gone — the check finds no site of that name |
| 33 | `groomer.read_cycles` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and Linear's cycles are not cards.” |
| 34 | `groomer.read_population` | `move` — “Waits for the console to serve a card's project and cycle; a card's forward relations; a card's children by identifier; when a card was archived.” |
| 35 | `hand_work_migration.current_lane` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 36 | `hand_work_migration.read_operator_backlog` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 37 | `hand_work_migration.read_population` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 38 | `hand_work_migration.read_relations` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 39 | `hand_work_migration.read_thread` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 40 | `harness.scenarios.lane_contract.board_states` | `kept` — card DRE-9306: “Kept on Linear by name: it asserts what Linear itself holds — the lanes on Linear's own board, and the cards in each — so the console's copy of the board cannot answer for it.” |
| 41 | `hold._read_card` | gone — the check finds no site of that name |
| 42 | `hygiene.linear` | `move` — “Waits for the console to serve a card's children by identifier; a card's lane history; a card's forward relations. Its two viewer reads, hygiene_green_light.pipeline_user and hygiene_triage's pipeline_user, stay on Linear under DRE-9172 when the rest moves. A new caller of this function is not a new read site.” |
| 43 | `hygiene.newest_summary_digest` | gone — the check finds no site of that name |
| 44 | `lane_contract._live_board` | `kept` — card DRE-9306: “Kept on Linear by name: it asserts what Linear itself holds — the lanes on Linear's own board, and the cards in each — so the console's copy of the board cannot answer for it.” |
| 45 | `linear_ops._comment_target` | gone — the check finds no site of that name |
| 46 | `linear_ops._fetch_thread` | gone — the check finds no site of that name |
| 47 | `linear_ops._issue_has_children` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — the create seam reads the parent it files a child under, whose labels the child inherits. A new caller of this function is not a new read site.” |
| 48 | `linear_ops._issue_label_names` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — the create seam reads the parent it files a child under, whose labels the child inherits. A new caller of this function is not a new read site.” |
| 49 | `linear_ops._linear_state_list` | gone — the check finds no site of that name |
| 50 | `linear_ops._redispatch_in_place` | gone — the check finds no site of that name |
| 51 | `linear_ops._team_label_id` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and the team's label ids are not on a card. A new caller of this function is not a new read site.” |
| 52 | `linear_ops.add_label` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — it reads the label ids it then adds or removes. A new caller of this function is not a new read site.” |
| 53 | `linear_ops.cmd_child_descriptions` | `move` — “It stays on Linear (DRE-8898): the door's node lists a card's children by internal id, not identifier. The store holds a card's children, and the door names them by internal id rather than identifier: that is the door's shape, not something the store lacks. Waits for the console to serve a card's children by identifier. A new caller of this function is not a new read site.” |
| 54 | `linear_ops.cmd_children` | `move` — “It stays on Linear (DRE-8898): the door's node lists a card's children by internal id, not identifier. The store holds a card's children, and the door names them by internal id rather than identifier: that is the door's shape, not something the store lacks. Waits for the console to serve a card's children by identifier. A new caller of this function is not a new read site.” |
| 55 | `linear_ops.cmd_children_detail` | `move` — “It stays on Linear (DRE-8898): the door's node lists a card's children by internal id, not identifier. The store holds a card's children, and the door names them by internal id rather than identifier: that is the door's shape, not something the store lacks. Waits for the console to serve a card's children by identifier. A new caller of this function is not a new read site.” |
| 56 | `linear_ops.cmd_children_json` | `move` — “It stays on Linear (DRE-8898): the door's node lists a card's children by internal id, not identifier. The store holds a card's children, and the door names them by internal id rather than identifier: that is the door's shape, not something the store lacks. Waits for the console to serve a card's children by identifier. A new caller of this function is not a new read site.” |
| 57 | `linear_ops.cmd_description` | gone — the check finds no site of that name |
| 58 | `linear_ops.cmd_epics_in_flight` | `move` — “Waits for the console to serve the whole team's board to every repo, not only to steward repos. A new caller of this function is not a new read site.” |
| 59 | `linear_ops.cmd_oneoff` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — it reads the team id a create is sent with. A new caller of this function is not a new read site.” |
| 60 | `linear_ops.comment_count` | gone — the check finds no site of that name |
| 61 | `linear_ops.create_card` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — it reads the team id a create is sent with. A new caller of this function is not a new read site.” |
| 62 | `linear_ops.find_by_pr_url` | `move` — “Waits for the console to serve a search of card descriptions for an exact text. A new caller of this function is not a new read site.” |
| 63 | `linear_ops.lane_history` | `move` — “Waits for the console to serve a card's lane history. A new caller of this function is not a new read site.” |
| 64 | `linear_ops.remove_label` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — it reads the label ids it then adds or removes. A new caller of this function is not a new read site.” |
| 65 | `linear_ops.repo_cards_by_title_prefix` | `move` — “Waits for the console to serve a search of card titles by prefix, closed lanes included, with when each card closed. A new caller of this function is not a new read site.” |
| 66 | `medic_retry.card_facts` | gone — the check finds no site of that name |
| 67 | `merge_sweep_gate.decide` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 68 | `mid_epic.read_epic` | `move` — “Waits for the console to serve a card's children by identifier; a card's lane history.” |
| 69 | `name_roster._linear_users` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and Linear's users are not cards.” |
| 70 | `operator_agent_apply._linear_card` | `kept` — card DRE-9306: “Kept on Linear by name: one of its two callers, the receipt `do-post` posts, runs in the Operator Agent's `do` job, which is granted no `id-token: write` because a model session runs there, and the door admits only a workflow's OIDC token.” |
| 71 | `operator_agent_apply._receipt_url` | `move` — “Waits for the console to serve a comment's url.” |
| 72 | `operator_agent_apply.blockers` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — `_studio` reads whether the blockedBy relation is already there before it writes it, and reads it back after `_add_blocked_by` to confirm it landed.” |
| 73 | `operator_do.project_status` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and Linear's projects and their statuses are not cards.” |
| 74 | `operator_do.read_card` | `kept` — card DRE-9306: “Kept on Linear by name: it runs in the Operator Agent's `do` job, which is granted no `id-token: write` because a model session runs there, and the door admits only a workflow's OIDC token.” |
| 75 | `parts_cleanup.filed` | `move` — “Waits for the console to serve a search of card descriptions for an exact text.” |
| 76 | `plan_initiative_context.block` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and a card's project, its initiatives and its attachments are not on the card it holds.” |
| 77 | `plan_proof_reach.operator_cards` | `move` — “Waits for the console to serve the whole team's board to every repo, not only to steward repos.” |
| 78 | `planner_allowance.held_line` | `move` — “Waits for the console to serve comment search.” |
| 79 | `planner_score.collect` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 80 | `planner_score.collect_month` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 81 | `planning_classify.roll_up_parent` | gone — the check finds no site of that name |
| 82 | `planning_route._read_epic_wait` | gone — the check finds no site of that name |
| 83 | `planning_route._read_returned_child` | gone — the check finds no site of that name |
| 84 | `proof_dispatch._epic_children` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 85 | `proof_dispatch._with_relation_times` | `move` — “Waits for the console to serve when a relation was made.” |
| 86 | `proof_dispatch.blocking` | `move` — “Waits for the console to serve when a relation was made.” |
| 87 | `proof_dispatch.card` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 88 | `proof_dispatch.fix_card` | `move` — “Waits for the console to serve a card's children by identifier; a card's forward relations.” |
| 89 | `proof_dispatch.lane` | `move` — “Waits for the console to serve when a relation was made.” |
| 90 | `proof_dispatch.states` | gone — the check finds no site of that name |
| 91 | `proof_gap.epic_of` | gone — the check finds no site of that name |
| 92 | `proof_overdue._epic_children` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 93 | `proof_overdue._lane_entry` | `move` — “Waits for the console to serve a card's lane history.” |
| 94 | `proof_overdue._linear_lane_proofs` | `move` — “Waits for the console to serve the Intake, Planning, Green Light and Triage lanes at repo scope.” |
| 95 | `proof_overdue.card` | `move` — “Waits for the console to serve a card's children by identifier; a card's lane history.” |
| 96 | `proof_overdue.proofs` | `move` — “Waits for the console to serve the board narrowed to the cards whose title opens with a given prefix.” |
| 97 | `proof_overdue_act.card` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 98 | `proof_record_stuck._one` | gone — the check finds no site of that name |
| 99 | `proof_shadow.__call__` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token — no workflow step runs `proof_shadow.py compare --linear-check`, the one command that reads Linear through it, and Proof Task runs only `proof_shadow.py push`, which makes no Linear read.” |
| 100 | `proof_shadow.read_cards` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token — no workflow step runs `proof_shadow.py compare --linear-check`, the one command that reads Linear through it, and Proof Task runs only `proof_shadow.py push`, which makes no Linear read.” |
| 101 | `ready_lane_writers.observed_default` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and the team's default lane is a team setting, not a card.” |
| 102 | `reconcile._blocker_card` | gone — the check finds no site of that name |
| 103 | `reconcile._blocker_epic` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 104 | `reconcile._fetch_active_cards` | `move` — “Waits for the console to serve the Green Light and Triage lanes, the whole team's, to every repo.” |
| 105 | `reconcile._read_epic_records` | `move` — “Waits for the console to serve a card's children by identifier; a card's lane history.” |
| 106 | `reconcile._read_one_epic_record` | `move` — “Waits for the console to serve a card's children by identifier; a card's lane history.” |
| 107 | `reconcile._recent_urgent_moves` | `move` — “Waits for the console to serve comment search.” |
| 108 | `reconcile._redispatch_epic_start` | gone — the check finds no site of that name |
| 109 | `reconcile._release_card` | gone — the check finds no site of that name |
| 110 | `reconcile._repo_held_read` | `move` — “Waits for the console to serve a card's lane history.” |
| 111 | `reconcile.advance_unblocked_epics` | gone — the check finds no site of that name |
| 112 | `reconcile.advance_urgent_intake` | `move` — “Waits for the console to serve a card's priority history.” |
| 113 | `reconcile.backlog_children` | gone — the check finds no site of that name |
| 114 | `reconcile.card_parked_for_human` | gone — the check finds no site of that name |
| 115 | `reconcile.card_state` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store trails Linear by its sync's delay, and this read decides a write — it is the live re-check before a promotion or a lane move.” |
| 116 | `reconcile.complete_inverse_relations` | `move` — “Waits for the console to serve a card's relations past their first page.” |
| 117 | `reconcile.merged_card_scope` | gone — the check finds no site of that name |
| 118 | `reconcile.report_intake_blockers` | gone — the check finds no site of that name |
| 119 | `reconcile.sweep_idle` | gone — the check finds no site of that name |
| 120 | `release_linear._default_call` | `kept` — card DRE-9306: “Kept on Linear by name: the console's store holds cards, and Linear's releases are not cards; the release train's workflow holds no OIDC token either.” |
| 121 | `repair_card.read_card` | gone — the check finds no site of that name |
| 122 | `repair_card.repair_cards` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token — no workflow step runs `repair_card.py settle`, and the sweep hands `settle` its own board (`reconcile._RepairSettleOps`).” |
| 123 | `repo_held_epics._paged` | `move` — “Waits for the console to serve a card's lane history.” |
| 124 | `rereview_watch._lane` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token — no workflow step runs `rereview_watch.py check`, the one command that calls it.” |
| 125 | `rereview_watch._state_history` | `move` — “Waits for the console to serve a card's lane history.” |
| 126 | `review_rerun._cmd_dispatch` | gone — the check finds no site of that name |
| 127 | `shadow_replay.linear_critic_comments` | `move` — “Waits for the console to serve comment search.” |
| 128 | `stacked_landing.card_state` | `kept` — card DRE-9306: “Kept on Linear by name: it runs on a pull_request event, whose token the door refuses for any card but the one the branch names (review S7), and it reads other cards.” |
| 129 | `structural_repair.fetch_backlog` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token.” |
| 130 | `switch_reason.read_states` | gone — the check finds no site of that name |
| 131 | `triage_repair._lineage` | gone — the check finds no site of that name |
| 132 | `validate_card._fetch_card` | gone — the check finds no site of that name |
| 133 | `validate_card.cmd_check_children` | `move` — “Waits for the console to serve a card's children by identifier.” |
| 134 | `verify_scope.read_card` | `kept` — card DRE-9306: “Kept on Linear by name: it runs only from an operator's terminal, which holds no GitHub Actions token, and the door admits only a workflow's OIDC token — the one workflow step that runs `verify_scope.py`, Verify's `Decide scope`, always passes `--snapshot`, which reads the job's card snapshot instead.” |
