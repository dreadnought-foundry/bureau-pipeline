# PROOF record — DRE-9559: PROOF: an hour of bureau-pipeline's Linear reads after the last moves, and no move row left on the ledger (epic DRE-9258)

**Status: FAIL.**

## How this was recorded

- Proof run: Proof Task run 48126173345, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/48126173345. It was dispatched as the first proof run and ran 2026-12-08 10:07 to 10:20 PT.
- Card: https://linear.app/dreadnoughtfoundry/issue/DRE-9559
- Release observed: `stable` at `02c2dd28f859ad2ed1a1149bed04f00d9425d99c`, the merge of #1657, committed 2026-12-08 07:36 PT. Promote Channel run 48101219310 moved stable there at 08:13 PT, with the reason `promoting stable to 02c2dd28f859ad2ed1a1149bed04f00d9425d99c — harness green, strictly ahead`. Before that, Promote Channel run 48030786369 moved stable to `9ea38b4` at 01:41 PT, and that commit already carried all eight merges: the compare of `036916d...9ea38b4` reads `ahead`.
- Every command that the card says runs at `stable` ran in a clean worktree of `02c2dd2` (`git worktree add /tmp/stable 02c2dd2…`).
- The hour read: Tuesday 2026-12-08 09:00–10:00 PT, which is 17:00–18:00 UTC.
- proof local run: none (`PROOF_LOCAL_STATUS=none`). No criterion on this card names a local screen.
- The card carries no `proof-stage` block, and there is no `$RUNNER_TEMP/proof-stage.json`.

## Identities

- GitHub, observed: `GH_READ_TOKEN`. proof identity: github read — app agent-bureau-bot-2, owner dreadnought-foundry, permissions contents:read actions:read pull-requests:read metadata:read (variables:read not granted to this installation). It made every GitHub read: the `stable` ref, `gh pr list`, compares, `gh run list`, `gh run view --log`, and the budget check's run-log reads. The refused write: `GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-48126173345 -f sha=02c2dd28…`. GitHub answered `{"message":"Resource not accessible by integration","status":"403"}` (HTTP 403), so no ref was made.
- GitHub, written: `GH_TOKEN`, the worker token. It was used only to push `agent/DRE-9559-proof-record`.
- Linear: `LINEAR_API_KEY`, the fleet key. It made heartbeats, the actor marker, `state-of` for the eight build cards, the `description` reads of DRE-9258 and DRE-9551 to DRE-9558, and the Linear-copy reads in the control and comparison rows. linear requests: 20 of 40. That is the sum of every `linear-calls:` line my own invocations printed, the closing heartbeats and marker included. It also counts the name guard's Linear user read, once run by hand on the record and once in the pre-push hook. The `description` reads were served by the read door and printed no `linear-calls:` line.
- Read door: the session broker's token (`BUREAU_READ_TOKEN_BROKER`), used for the door reads in rows 7 and 8. It was withheld for row 6.
- aws: none — PROOF_ROLE_ARN not provided.
- Console proof-reader: none. No criterion on this card opens `Sandbox press:`, and none names the CEO's press.

## Criteria

| Criterion | Result |
| -- | -- |
| Release: for each of DRE-9551, DRE-9552, DRE-9553, DRE-9554, DRE-9555, DRE-9556, DRE-9557 and DRE-9558, the record names its state as `state-of` reads it (`Done`) and its merged pull request, read with `gh pr list --repo dreadnought-foundry/bureau-pipeline --state merged --search DRE-<n> --json number,url,headRefName,mergeCommit,mergedAt` and taken as the one whose head branch opens `agent/DRE-<n>-`, with its `mergedAt` in PT. It names the commit the `stable` tag points at (`gh api repos/dreadnought-foundry/bureau-pipeline/git/ref/tags/stable`), and for each merge commit the `status` of `gh api repos/dreadnought-foundry/bureau-pipeline/compare/<merge commit>...<stable commit>`, `ahead` or `identical`. | Met. `state-of` read `Done` for all eight. `stable` points at `02c2dd28f859ad2ed1a1149bed04f00d9425d99c`. The merged pull request for each card is the one whose head branch opens `agent/DRE-<n>-`, with its merge commit's compare status against stable: DRE-9551 `Done`, #1582 `agent/DRE-9551-direct-reads-last-sort`, merge `792bcaf`, merged 2026-12-02 12:25 PT, `ahead` (ahead_by 400) · DRE-9552 `Done`, #1579 `agent/DRE-9552-read-door-new-reads`, `315d204`, 2026-12-02 11:06 PT, `ahead` (409) · DRE-9553 `Done`, #1584 `agent/DRE-9553-door-reads-children-history`, `4c5bb23`, 2026-12-02 14:50 PT, `ahead` (366) · DRE-9554 `Done`, #1594 `agent/DRE-9554-sweep-epic-reads-door`, `68a79b3`, 2026-12-02 18:29 PT, `ahead` (315) · DRE-9555 `Done`, #1596 `agent/DRE-9555-children-lane-history-door`, `a533e42`, 2026-12-07 07:57 PT, `ahead` (241) · DRE-9556 `Done`, #1617 `agent/DRE-9556-proof-reads-door`, `5304897`, 2026-12-07 16:36 PT, `ahead` (132) · DRE-9557 `Done`, #1640 `agent/DRE-9557-epic-lane-door`, `3104053`, 2026-12-07 18:38 PT, `ahead` (91) · DRE-9558 `Done`, #1641 `agent/DRE-9558-last-door-reads`, `036916d`, 2026-12-07 21:40 PT, `ahead` (73). Each search also returned other cards' pull requests whose bodies name the card. Those were set aside by the head-branch rule. |
| No move row: the record counts the rows of `config/linear-direct-reads.json` at the `stable` commit by `class` and quotes the counts: `move` 0. It names every `kept` row whose `card` is one of the eight build cards, with its reason. | Met. `git show 02c2dd2:config/linear-direct-reads.json`: 93 rows — `kept` 93, `move` 0. 37 `kept` rows name a build card: 36 `DRE-9551` and 1 `DRE-9554`. No row names DRE-9552, DRE-9553, DRE-9555, DRE-9556, DRE-9557 or DRE-9558. Each of the 37 is listed below with its reason, under "Kept rows naming a build card". |
| Every read marked `move` on 2026-11-06: the record reads the ledger at `0f3d707` (`main`'s ledger on 2026-11-06, 134 rows marked `move`) and, for each of those 134 callers, says whether the `stable` commit's ledger lists it as `kept`, naming its `card`, or does not list it. It gives the two counts, which sum to 134. It executes `python3 scripts/check_linear_reads.py` at the `stable` commit and quotes its `linear-reads-check:` summary line, which reads 0 new and 0 gone. So no caller the ledger does not list still sends Linear a read itself. | Met. `git show 0f3d707:config/linear-direct-reads.json` (commit `0f3d7071a2f7`, 2026-11-05 16:57 PT, which is 2026-11-06 in UTC): 145 rows, `move` 134, `kept` 11. Of the 134 callers, 71 are `kept` at `02c2dd2` (41 with card `DRE-9306`, 29 with `DRE-9551` and 1 with `DRE-9554`). The other 63 are not listed: 71 + 63 = 134. Each caller is listed below under "The 134 reads marked move on 2026-11-06". `python3 scripts/check_linear_reads.py` at `02c2dd2`, exit 0: `linear-reads-check: 93 read site(s) found, 93 listed (93 kept), 0 pending, 0 new, 0 gone`. |
| The hour's reads: it executes `python3 scripts/check_linear_budget.py --repo bureau-pipeline --end <the hour's end> --hours 1 --by-caller --deadline 480` at the `stable` commit. It quotes the `runs listed` line, bureau-pipeline's row of the spend table, the `direct Linear reads, last 1h — per reader, site and caller` table whole, and the `read fallbacks, last 1h` table whole. It names the hour in PT and UTC, and records the hour's Linear requests beside the 292 Linear requests of the hour to 10:05 AM PT on 2026-11-06, with the difference. It says, for each of the 24 functions the five reader cards moved, that no row of the direct reads table names it as its site. | Not met. wording-only: seen “bureau-pipeline      Reconcile / sweep / reconcile.py                  repo_held_epics._paged               repo_held_epics._paged               planner-oauth      8” — differs: the card counts `repo_held_epics._paged` among the 24 functions the reader cards moved, but DRE-9554 shipped it as a `kept` row with card `DRE-9554` at `02c2dd2`. That row reads "The held-repo pass no longer reads through it (DRE-9554): `reconcile.medic_discharge_cards` pages this repo's Queued cards and the Done cards closed in the last day through it, and `inherited_red_main.held_cards` this repo's held Triage cards." At `02c2dd2` only those two functions call it (`scripts/reconcile.py:11103`, `scripts/inherited_red_main.py:148`), and the held-repo pass (`repo_held_epics.hold_pass` and `lift_pass`) never does. That attribution is read off the code: the log line names only `caller=repo_held_epics._paged`. The other 23 of the 24 appear as no row's site, and none appears as a caller. Each of the 24 is named below. Everything else in the row was seen. The command ran at `02c2dd2` with `--end 2026-12-08T18:00:00Z`, exit 0, in 14.9 s. The hour is Tuesday 2026-12-08 09:00–10:00 PT, which is 17:00–18:00 UTC. It is the first whole weekday hour starting between 09:00 and 16:00 PT after the newest build merge, 2026-12-07 21:40 PT, and after `stable` first carried all eight merges, at `9ea38b4` from 2026-12-08 01:41 PT. Runs listed: `runs listed, 1h to 2026-12-08T18:00:00Z: bureau-pipeline 64`, plus `runs in progress, not read: bureau-pipeline 48122464143`. The spend table's bureau-pipeline total is `TOTAL                                                    33     171   (34 run(s) empty log: no job ran)`. So the hour made 171 Linear requests, against 292 in the hour to 10:05 AM PT on 2026-11-06: 121 fewer. The 171 is the table's own total. It leaves out the `(5 line(s) unknown/rolled)` on `Reconcile [undeclared]` and the one run still in progress, 48122464143. Both tables are quoted whole below. Their direct reads total 152. |
| Fallback named and counted, in the hour: every row of the hour's `read fallbacks` table whose read is `children` or `lane-history` is quoted with its reader and reason, beside the `door_reads.linear_children` or `door_reads.linear_lane_history` row of the same reader in the direct reads table. Where the hour has no such row, the record says so for that read. | Met. `lane-history`: one row, `bureau-pipeline      Reconcile / sweep / reconcile.py          lane-history     history-unproved      4`. Beside it is the same reader's direct-reads row, `bureau-pipeline      Reconcile / sweep / reconcile.py                  door_reads.linear_lane_history       door_reads.linear_lane_history       planner-oauth      4`: 4 fallbacks and 4 Linear-copy reads. The door's answers table for the same reader counts `lane-history/history-unproved` 4. `children`: the hour's `read fallbacks` table has no `children` row, and the direct reads table has no `door_reads.linear_children` row. |
| Fallback named and counted, as a control: at the `stable` commit, with `BUREAU_READ=on` and the door's token withheld (`env -u BUREAU_READ_TOKEN_BROKER -u ACTIONS_ID_TOKEN_REQUEST_URL -u ACTIONS_ID_TOKEN_REQUEST_TOKEN`), the run executes one process for each of `door_reads.children("DRE-9299")` and `door_reads.lane_history(["DRE-9299"])`. For each, it quotes the `read-fallback:` line naming the read and its reason, the `linear-read:` line naming the `door_reads.linear_*` site, and how many nodes the copy returned. | Met. The two processes ran in the `/tmp/stable` worktree at `02c2dd2`, at 2026-12-08 10:10 PT, under that `env -u …` with `BUREAU_READ=on`. `children`: `read-fallback: reader="Proof Task / execute / ctl.py" read=children reason=no-token` and `linear-read: reader="Proof Task / execute / ctl.py" site=door_reads.linear_children count=1 budget=fleet process=4053@claude-b1b6df caller=door_reads.linear_children`. The copy returned 9 nodes: DRE-9551 to DRE-9559. `lane_history`: `read-fallback: reader="Proof Task / execute / ctl.py" read=lane-history reason=no-token` and `linear-read: reader="Proof Task / execute / ctl.py" site=door_reads.linear_lane_history count=1 budget=fleet process=4057@claude-c31cf8 caller=door_reads.linear_lane_history`. The copy returned 1 node, DRE-9299, with 4 lane moves. Each process's output is quoted below. |
| The door answers in the client's pinned shape: at the `stable` commit, with `BUREAU_READ=on` and this run's door token, the run calls `bureau_read.children("DRE-9299", max_age=900)` and `bureau_read.lane_history(["DRE-9299"], max_age=900)`. Each answers `FRESH` with no malformed read, and the record quotes each answer's `freshness.as_of` in PT. Within 60 seconds of each, it makes the same read through its Linear copy (`door_reads.linear_children`, `door_reads.linear_lane_history`) and says whether the identifiers or lane moves match, naming each one that differs. | Met. The process ran at `02c2dd2` with `BUREAU_READ=on` and the session broker's token, and printed `read-door: served 2 unknown 1 unavailable 0 (mode on)`. It raised no malformed read. `bureau_read.children("DRE-9299", max_age=900)` answered `FRESH` at 10:10:46 PT, with `freshness.as_of` 2026-12-08 10:09:57 PT (age 50 s). It returned 9 nodes, DRE-9551 to DRE-9559. `door_reads.linear_children("DRE-9299")`, read under a second later, returned the same 9 identifiers in the same order: they match. `bureau_read.lane_history(["DRE-9299"], max_age=900)` answered `FRESH` at 10:10:47 PT, with `freshness.as_of` 2026-12-08 10:09:57 PT (age 51 s): 1 node and 4 lane moves. `door_reads.linear_lane_history(["DRE-9299"])`, read in the same second, also returned 4 lane moves: the same states in the same order. Their times do not match, and each move differs. In Progress→Done: door 2026-12-07 21:47:39.942 PT, Linear 21:47:39.890 PT (52 ms). Green Light→In Progress: door 2026-12-02 08:45:00.258 PT, Linear 08:52:06.817 PT (7 min 6.6 s). Planning→Green Light: door 2026-12-02 01:50:28.245 PT, Linear 01:50:28.212 PT (33 ms). Queued→Planning: door 2026-12-02 01:02:57.852 PT, Linear 01:02:57.811 PT (41 ms). The output is quoted below. |
| Comment search, as it stands: with the same token, the run calls `bureau_read.comment_search("pipeline-act:", since=<1 hour before the call>, label="repo:bureau-pipeline", max_age=900)` once and quotes what it answers — `FRESH` with its number of matches and `unproved` count, or the `ReadUnknown` it raised with its reason — and that it raised no malformed read. It reads the ledger at the `stable` commit and quotes the rows of `planner_allowance.held_line` and `reconcile._recent_urgent_moves`, class `kept` with `card` `DRE-9551`. | Met. The call was made once, in the same process and with the same token, at 2026-12-08 10:10:47 PT, with `since=2026-12-08T17:10:47Z` (09:10:47 PT). It raised `ReadUnknown` with reason `thread-unproved` ("thread-unproved: the door answered UNKNOWN", `unavailable=False`) and printed `read-fallback: reader="Proof Task / execute / door.py" read=comment-search reason=thread-unproved`. It raised no malformed read: `read-door: served 2 unknown 1 unavailable 0`. Ledger at `02c2dd2`: `{"caller": "planner_allowance.held_line", "class": "kept", "reason": "Kept on Linear by name: the console does not serve the whole workspace's comment search to every repo, not only to steward repos, nor a repo-scope comment search it has proved whole (this repo's answers `thread-unproved`), which DRE-9258 does not add.", "card": "DRE-9551"}` and `{"caller": "reconcile._recent_urgent_moves", "class": "kept", "reason": "Kept on Linear by name: the console does not serve the whole workspace's comment search to every repo, not only to steward repos, nor a repo-scope comment search it has proved whole (this repo's answers `thread-unproved`), which DRE-9258 does not add.", "card": "DRE-9551"}`. |

## Evidence

### The hour's reads (`check_linear_budget.py` at `02c2dd2`, `--end 2026-12-08T18:00:00Z`)

```
linear budget, last 1h
repo                 workflow                          runs   spent  max/run
----------------------------------------------------------------------------
bureau-pipeline      Reconcile [planner-oauth]            4      85       32
bureau-pipeline      Hygiene                              1      26       26
bureau-pipeline      Triage Repair [planner-oauth]        4      24       18
bureau-pipeline      Alarm Repair [planner-oauth]         2      18        9
bureau-pipeline      Merge Gate                           1       5        5
bureau-pipeline      Reconcile [undeclared]               4       5        4  (5 line(s) unknown/rolled)
bureau-pipeline      Machine Steps [planner-oauth]        2       4        2
bureau-pipeline      Linear Sync                          1       3        3
bureau-pipeline      Integration Harness [sandbox]        1       1        1
bureau-pipeline      Channel Watch                        6       0        0
bureau-pipeline      Nightly Watch                        1       0        0
bureau-pipeline      Promote Channel                      1       0        0
bureau-pipeline      QA Review                            1       0        0
bureau-pipeline      Reconcile                            1       0        0
bureau-pipeline      Red-Main Repair                      3       0        0
----------------------------------------------------------------------------
TOTAL                                                    33     171   (34 run(s) empty log: no job ran)
runs listed, 1h to 2026-12-08T18:00:00Z: bureau-pipeline 64
runs in progress, not read: bureau-pipeline 48122464143
```

```
read fallbacks, last 1h — reads only: Linear writes and the console's own Linear sync never print the line
repo                 reader                                    read             reason          count
-----------------------------------------------------------------------------------------------------
bureau-pipeline      Alarm Repair / select / alarm_repair.py   cards            not-found          16
bureau-pipeline      Reconcile / sweep / reconcile.py          lane-history     history-unproved      4
bureau-pipeline      Machine Steps / apply / machine_steps.py  cards            refused             2
bureau-pipeline      Reconcile / sweep / reconcile.py          cards            stale               2
bureau-pipeline      Triage Repair / repair / triage_repair.py cards            older-than-needed      1
-----------------------------------------------------------------------------------------------------
TOTAL                25 fallback(s) in 13 run(s) read in mode on
```

```
direct Linear reads, last 1h — per reader, site and caller
repo                 reader                                            site                                 caller                               budget         count
---------------------------------------------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Hygiene / keep / hygiene.py                       hygiene.linear                       hygiene.linear                       undeclared        23
bureau-pipeline      Alarm Repair / select / alarm_repair.py           door_reads.linear_cards              door_reads.linear_cards              planner-oauth     16
bureau-pipeline      Reconcile / sweep / reconcile.py                  epic_cap.counted                     epic_cap._paged                      planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations reconcile.complete_inverse_relations planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  repo_held_epics._paged               repo_held_epics._paged               planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  door_reads.linear_cards              door_reads.linear_cards              planner-oauth      5
bureau-pipeline      Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch._with_relation_times  proof_dispatch._with_relation_times  planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          proof_overdue._linear_lane_proofs    proof_overdue._linear_lane_proofs    planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          proof_overdue._viewer_id             linear_ops.viewer_id                 planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._linear_lane_proofs    proof_overdue._linear_lane_proofs    planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._viewer_id             linear_ops.viewer_id                 planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  break_glass.counts                   break_glass.counts                   planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  door_reads.linear_lane_history       door_reads.linear_lane_history       planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  proof_record_stuck._whole            linear_ops.viewer_id                 planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._unrouted_watchdog_cards   reconcile._unrouted_watchdog_cards   planner-oauth      4
bureau-pipeline      Triage Repair / select / triage_repair.py         board_snapshot.counted               board_snapshot.read_board            planner-oauth      4
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py board_snapshot.counted               board_snapshot.read_board            planner-oauth      4
bureau-pipeline      Triage Repair / repair / triage_repair.py         answer_into_card._read_description   answer_into_card._read_description   planner-oauth      3
bureau-pipeline      Alarm Repair / select / alarm_repair.py           alarm_repair.decide                  linear_ops.viewer_id                 planner-oauth      2
bureau-pipeline      Machine Steps / apply / machine_steps.py          door_reads.linear_cards              door_reads.linear_cards              planner-oauth      2
bureau-pipeline      Machine Steps / apply / machine_steps.py          machine_steps._viewer                linear_ops.viewer_id                 planner-oauth      2
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             linear_ops.advance                   linear_ops.get_issue                 fleet              2
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.promote_ready              linear_ops.get_issue                 planner-oauth      2
bureau-pipeline      Hygiene / keep / hygiene.py                       hygiene._receipts_on                 linear_ops.viewer_id                 undeclared         1
bureau-pipeline      Hygiene / read / hygiene.py                       board_snapshot.counted               board_snapshot.read_board            undeclared         1
bureau-pipeline      Integration Harness / harness / __main__.py       lane_contract.board_states           lane_contract.board_states           sandbox            1
bureau-pipeline      Linear Sync / card-done / linear_ops.py           linear_ops.card-done                 linear_ops.get_issue                 fleet              1
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             linear_ops.advance                   linear_ops._clobbered_terminal_state fleet              1
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch.thread                linear_ops.viewer_id                 planner-oauth      1
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._close_epic_if_finished    linear_ops.get_issue                 planner-oauth      1
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._live_queued_card          reconcile._live_queued_card          planner-oauth      1
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.main                       linear_ops.get_issue                 planner-oauth      1
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.promote_ready              linear_ops._clobbered_terminal_state planner-oauth      1
bureau-pipeline      Triage Repair / repair / spoken_thread.py         spoken_thread.read                   linear_ops.viewer_id                 planner-oauth      1
bureau-pipeline      Triage Repair / repair / triage_repair.py         door_reads.linear_cards              door_reads.linear_cards              planner-oauth      1
bureau-pipeline      Triage Repair / repair / triage_repair.py         triage_repair.<lambda>               linear_ops.get_issue                 planner-oauth      1
bureau-pipeline      Triage Repair / repair / triage_repair.py         triage_repair._move_to_planning      linear_ops._clobbered_terminal_state planner-oauth      1
bureau-pipeline      Triage Repair / repair / triage_repair.py         triage_repair._move_to_planning      linear_ops.get_issue                 planner-oauth      1
bureau-pipeline      Triage Repair / repair / triage_repair.py         triage_repair.apply                  linear_ops.get_issue                 planner-oauth      1
bureau-pipeline      Triage Repair / repair / triage_repair.py         triage_repair.apply                  linear_ops.viewer_id                 planner-oauth      1
bureau-pipeline      Triage Repair / repair / triage_repair.py         triage_repair.claim                  linear_ops.viewer_id                 planner-oauth      1
bureau-pipeline      Triage Repair / select / triage_repair.py         triage_repair.select                 linear_ops.viewer_id                 planner-oauth      1
---------------------------------------------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Reconcile / sweep / reconcile.py                  TOTAL                                                                                       51
bureau-pipeline      Hygiene / keep / hygiene.py                       TOTAL                                                                                       24
bureau-pipeline      Alarm Repair / select / alarm_repair.py           TOTAL                                                                                       18
bureau-pipeline      Triage Repair / repair / triage_repair.py         TOTAL                                                                                       10
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             TOTAL                                                                                        9
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          TOTAL                                                                                        8
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                                                        8
bureau-pipeline      Triage Repair / select / triage_repair.py         TOTAL                                                                                        5
bureau-pipeline      Machine Steps / apply / machine_steps.py          TOTAL                                                                                        4
bureau-pipeline      Reconcile / sweep / green_light_reply.py          TOTAL                                                                                        4
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py TOTAL                                                                                        4
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             TOTAL                                                                                        3
bureau-pipeline      Hygiene / read / hygiene.py                       TOTAL                                                                                        1
bureau-pipeline      Integration Harness / harness / __main__.py       TOTAL                                                                                        1
bureau-pipeline      Linear Sync / card-done / linear_ops.py           TOTAL                                                                                        1
bureau-pipeline      Triage Repair / repair / spoken_thread.py         TOTAL                                                                                        1
```

The 24 functions the five reader cards moved, read against the direct reads table above. The list is DRE-9551's table "The 24 rows that move onto the door".

- `critic_score.read_card` — no row names it as its site
- `epic_cap.read_epic` — no row names it as its site
- `epic_todo_gate.lane_before_todo` — no row names it as its site
- `groom_readiness.read_epics` — no row names it as its site
- `linear_ops.cmd_child_descriptions` — no row names it as its site
- `linear_ops.cmd_children` — no row names it as its site
- `linear_ops.cmd_children_detail` — no row names it as its site
- `linear_ops.cmd_children_json` — no row names it as its site
- `linear_ops.lane_history` — no row names it as its site
- `merge_sweep_gate.decide` — no row names it as its site
- `mid_epic.read_epic` — no row names it as its site
- `proof_dispatch._epic_children` — no row names it as its site
- `proof_dispatch.card` — no row names it as its site
- `proof_overdue._epic_children` — no row names it as its site
- `proof_overdue._lane_entry` — no row names it as its site
- `proof_overdue.card` — no row names it as its site
- `proof_overdue_act.card` — no row names it as its site
- `reconcile._blocker_epic` — no row names it as its site
- `reconcile._read_epic_records` — no row names it as its site
- `reconcile._read_one_epic_record` — no row names it as its site
- `reconcile._repo_held_read` — no row names it as its site
- `repo_held_epics._paged` — named as a site: 8 reads, Reconcile / sweep / reconcile.py (kept at `02c2dd2`, card DRE-9554)
- `rereview_watch._state_history` — no row names it as its site
- `validate_card.cmd_check_children` — no row names it as its site

### Kept rows naming a build card (ledger at `02c2dd2`)

- `board_snapshot.read_board` — DRE-9551: Kept on Linear by name: the console does not serve a card's forward relations, which DRE-9258 does not add.
- `break_glass.counts` — DRE-9551: Kept on Linear by name: the console does not serve the closed lanes (Done, Canceled) on the board, which DRE-9258 does not add.
- `break_glass.marker_provenance` — DRE-9551: Kept on Linear by name: the console does not serve a card's label history, with who added each label, which DRE-9258 does not add.
- `door_reads.linear_board` — DRE-9551: Kept on Linear by name until DRE-9179: the read door's Linear copy of its `board` read, which a reader moved onto the door reads when the door cannot answer, and its run names that in a read-fallback: line. DRE-9179 removes it with the fallback.
- `door_reads.linear_cards` — DRE-9551: Kept on Linear by name until DRE-9179: the read door's Linear copy of its `cards` read, which a reader moved onto the door reads when the door cannot answer, and its run names that in a read-fallback: line. DRE-9179 removes it with the fallback.
- `door_reads.linear_children` — DRE-9551: Kept on Linear by name until DRE-9179: the read door's Linear copy of its `children` read, which a reader moved onto the door reads when the door cannot answer, and its run names that in a read-fallback: line. DRE-9179 removes it with the fallback.
- `door_reads.linear_dependents` — DRE-9551: Kept on Linear by name until DRE-9179: the read door's Linear copy of its `dependents` read, which a reader moved onto the door reads when the door cannot answer, and its run names that in a read-fallback: line. DRE-9179 removes it with the fallback.
- `door_reads.linear_lane_history` — DRE-9551: Kept on Linear by name until DRE-9179: the read door's Linear copy of its `lane-history` read, which a reader moved onto the door reads when the door cannot answer, and its run names that in a read-fallback: line. DRE-9179 removes it with the fallback.
- `door_reads.linear_search` — DRE-9551: Kept on Linear by name until DRE-9179: the read door's Linear copy of its `search` read, which a reader moved onto the door reads when the door cannot answer, and its run names that in a read-fallback: line. DRE-9179 removes it with the fallback.
- `door_reads.linear_workflow_states` — DRE-9551: Kept on Linear by name until DRE-9179: the read door's Linear copy of its `workflow-states` read, which a reader moved onto the door reads when the door cannot answer, and its run names that in a read-fallback: line. DRE-9179 removes it with the fallback.
- `epic_cap._paged` — DRE-9551: Kept on Linear by name: the console does not serve the whole team's board to every repo, not only to steward repos, which DRE-9258 does not add.
- `groom_context.read_closed_cards` — DRE-9551: Kept on Linear by name: the console does not serve the closed lanes (Done, Canceled) on the board, with when each card closed, which DRE-9258 does not add.
- `groom_lookups._matched_work` — DRE-9551: Kept on Linear by name: the console does not serve when a card closed; a card's attachments; the parent of a card's parent, which DRE-9258 does not add.
- `groom_priority.annotate` — DRE-9551: Kept on Linear by name: the console does not serve a card's priority history; a comment's bot author, which DRE-9258 does not add.
- `groom_verify.read_card` — DRE-9551: Kept on Linear by name: the console does not serve a card's attachments; a card's forward relations, which DRE-9258 does not add.
- `groom_verify_agent._read_card` — DRE-9551: Kept on Linear by name: the console does not serve a comment's bot author, which DRE-9258 does not add.
- `groomer.read_population` — DRE-9551: Kept on Linear by name: the console does not serve a card's project and cycle; a card's forward relations; when a card was archived, which DRE-9258 does not add.
- `hygiene.linear` — DRE-9551: Kept on Linear by name: the console does not serve a card's forward relations, which DRE-9258 does not add. Its two viewer reads, hygiene_green_light.pipeline_user and hygiene_triage's pipeline_user, stay on Linear under DRE-9172 when the rest moves. A new caller of this function is not a new read site.
- `linear_ops.cmd_epics_in_flight` — DRE-9551: Kept on Linear by name: the console does not serve the whole team's board to every repo, not only to steward repos, which DRE-9258 does not add. A new caller of this function is not a new read site.
- `linear_ops.find_by_pr_url` — DRE-9551: Kept on Linear by name: the console does not serve a search of card descriptions for an exact text, which DRE-9258 does not add. A new caller of this function is not a new read site.
- `linear_ops.repo_cards_by_title_prefix` — DRE-9551: Kept on Linear by name: the console does not serve a search of card titles by prefix, closed lanes included, with when each card closed, which DRE-9258 does not add. A new caller of this function is not a new read site.
- `operator_agent_apply._receipt_url` — DRE-9551: Kept on Linear by name: the console does not serve a comment's url, which DRE-9258 does not add.
- `parts_cleanup.filed` — DRE-9551: Kept on Linear by name: the console does not serve a search of card descriptions for an exact text, which DRE-9258 does not add.
- `plan_proof_reach.operator_cards` — DRE-9551: Kept on Linear by name: the console does not serve the whole team's board to every repo, not only to steward repos, which DRE-9258 does not add.
- `planner_allowance.held_line` — DRE-9551: Kept on Linear by name: the console does not serve the whole workspace's comment search to every repo, not only to steward repos, nor a repo-scope comment search it has proved whole (this repo's answers `thread-unproved`), which DRE-9258 does not add.
- `proof_dispatch._with_relation_times` — DRE-9551: Kept on Linear by name: the console does not serve when a relation was made, which DRE-9258 does not add.
- `proof_dispatch.blocking` — DRE-9551: Kept on Linear by name: the console does not serve when a relation was made, which DRE-9258 does not add.
- `proof_dispatch.fix_card` — DRE-9551: Kept on Linear by name: the console does not serve a card's forward relations, which DRE-9258 does not add.
- `proof_dispatch.lane` — DRE-9551: Kept on Linear by name: the console does not serve when a relation was made, which DRE-9258 does not add.
- `proof_overdue._linear_lane_proofs` — DRE-9551: Kept on Linear by name: the console does not serve the Intake, Planning, Green Light and Triage lanes at repo scope, which DRE-9258 does not add.
- `proof_overdue.proofs` — DRE-9551: Kept on Linear by name: the console does not serve the board narrowed to the cards whose title opens with a given prefix, which DRE-9258 does not add.
- `reconcile._fetch_active_cards` — DRE-9551: Kept on Linear by name: the console does not serve the Green Light and Triage lanes, the whole team's, to every repo, which DRE-9258 does not add.
- `reconcile._recent_urgent_moves` — DRE-9551: Kept on Linear by name: the console does not serve the whole workspace's comment search to every repo, not only to steward repos, nor a repo-scope comment search it has proved whole (this repo's answers `thread-unproved`), which DRE-9258 does not add.
- `reconcile.advance_urgent_intake` — DRE-9551: Kept on Linear by name: the console does not serve a card's priority history, which DRE-9258 does not add.
- `reconcile.complete_inverse_relations` — DRE-9551: Kept on Linear by name: the console does not serve a card's relations past their first page, which DRE-9258 does not add.
- `shadow_replay.linear_critic_comments` — DRE-9551: Kept on Linear by name: it asks for every comment holding a model id on the cards carrying one label, over all time, and the door's comment search answers only inside a time window and never past 250 matches; it runs only in Shadow Replay.
- `repo_held_epics._paged` — DRE-9554: Kept on Linear by name: the console does not serve the closed lanes (Done, Canceled) on the board, nor the Triage lane (as `reconcile._fetch_active_cards` says), which DRE-9258 does not add. The held-repo pass no longer reads through it (DRE-9554): `reconcile.medic_discharge_cards` pages this repo's Queued cards and the Done cards closed in the last day through it, and `inherited_red_main.held_cards` this repo's held Triage cards.

### The 134 reads marked move on 2026-11-06 (ledger at `0f3d707`), against the ledger at `02c2dd2`

Kept at `02c2dd2` (71):

- `answer_into_card._read_description` — kept, card DRE-9306
- `backlog_cutover.read_population` — kept, card DRE-9306
- `board_snapshot.read_board` — kept, card DRE-9551
- `break_glass.counts` — kept, card DRE-9551
- `break_glass.marker_provenance` — kept, card DRE-9551
- `check_prose_blockers.live_identifiers` — kept, card DRE-9306
- `check_prose_blockers.read_card` — kept, card DRE-9306
- `classifier_cost.main` — kept, card DRE-9306
- `epic_cap._paged` — kept, card DRE-9551
- `groom_context.read_closed_cards` — kept, card DRE-9551
- `groom_context.read_initiatives` — kept, card DRE-9306
- `groom_lookups._matched_work` — kept, card DRE-9551
- `groom_priority.annotate` — kept, card DRE-9551
- `groom_verify.read_card` — kept, card DRE-9551
- `groom_verify_agent._read_card` — kept, card DRE-9551
- `groomer.accepted_draft` — kept, card DRE-9306
- `groomer.cycle_ids` — kept, card DRE-9306
- `groomer.read_cycles` — kept, card DRE-9306
- `groomer.read_population` — kept, card DRE-9551
- `hand_work_migration.current_lane` — kept, card DRE-9306
- `hand_work_migration.read_operator_backlog` — kept, card DRE-9306
- `hand_work_migration.read_population` — kept, card DRE-9306
- `hand_work_migration.read_relations` — kept, card DRE-9306
- `hand_work_migration.read_thread` — kept, card DRE-9306
- `harness.scenarios.lane_contract.board_states` — kept, card DRE-9306
- `hygiene.linear` — kept, card DRE-9551
- `lane_contract._live_board` — kept, card DRE-9306
- `linear_ops._issue_has_children` — kept, card DRE-9306
- `linear_ops._issue_label_names` — kept, card DRE-9306
- `linear_ops._team_label_id` — kept, card DRE-9306
- `linear_ops.add_label` — kept, card DRE-9306
- `linear_ops.cmd_epics_in_flight` — kept, card DRE-9551
- `linear_ops.cmd_oneoff` — kept, card DRE-9306
- `linear_ops.create_card` — kept, card DRE-9306
- `linear_ops.find_by_pr_url` — kept, card DRE-9551
- `linear_ops.remove_label` — kept, card DRE-9306
- `linear_ops.repo_cards_by_title_prefix` — kept, card DRE-9551
- `name_roster._linear_users` — kept, card DRE-9306
- `operator_agent_apply._linear_card` — kept, card DRE-9306
- `operator_agent_apply._receipt_url` — kept, card DRE-9551
- `operator_agent_apply.blockers` — kept, card DRE-9306
- `operator_do.project_status` — kept, card DRE-9306
- `operator_do.read_card` — kept, card DRE-9306
- `parts_cleanup.filed` — kept, card DRE-9551
- `plan_initiative_context.block` — kept, card DRE-9306
- `plan_proof_reach.operator_cards` — kept, card DRE-9551
- `planner_allowance.held_line` — kept, card DRE-9551
- `planner_score.collect` — kept, card DRE-9306
- `planner_score.collect_month` — kept, card DRE-9306
- `proof_dispatch._with_relation_times` — kept, card DRE-9551
- `proof_dispatch.blocking` — kept, card DRE-9551
- `proof_dispatch.fix_card` — kept, card DRE-9551
- `proof_dispatch.lane` — kept, card DRE-9551
- `proof_overdue._linear_lane_proofs` — kept, card DRE-9551
- `proof_overdue.proofs` — kept, card DRE-9551
- `proof_shadow.__call__` — kept, card DRE-9306
- `proof_shadow.read_cards` — kept, card DRE-9306
- `ready_lane_writers.observed_default` — kept, card DRE-9306
- `reconcile._fetch_active_cards` — kept, card DRE-9551
- `reconcile._recent_urgent_moves` — kept, card DRE-9551
- `reconcile.advance_urgent_intake` — kept, card DRE-9551
- `reconcile.card_state` — kept, card DRE-9306
- `reconcile.complete_inverse_relations` — kept, card DRE-9551
- `release_linear._default_call` — kept, card DRE-9306
- `repair_card.repair_cards` — kept, card DRE-9306
- `repo_held_epics._paged` — kept, card DRE-9554
- `rereview_watch._lane` — kept, card DRE-9306
- `shadow_replay.linear_critic_comments` — kept, card DRE-9551
- `stacked_landing.card_state` — kept, card DRE-9306
- `structural_repair.fetch_backlog` — kept, card DRE-9306
- `verify_scope.read_card` — kept, card DRE-9306

Not listed at `02c2dd2` (63):

- `agent_task_snapshot._from_linear` — not listed
- `alarm-repair.yml#repair/Assemble the alarm's context` — not listed
- `alarm_repair.read_card` — not listed
- `card_snapshot._from_linear` — not listed
- `critic_score.read_card` — not listed
- `dedupe_dispatch._one_off_card` — not listed
- `epic_cap.read_epic` — not listed
- `epic_todo_gate.lane_before_todo` — not listed
- `groom_context.read_epics` — not listed
- `groom_lookups._search` — not listed
- `groom_readiness.read_epics` — not listed
- `groom_readiness.read_named` — not listed
- `groom_verify._card` — not listed
- `groomer._drafts_to_post` — not listed
- `groomer.hold_states` — not listed
- `hold._read_card` — not listed
- `hygiene.newest_summary_digest` — not listed
- `linear_ops._comment_target` — not listed
- `linear_ops._fetch_thread` — not listed
- `linear_ops._linear_state_list` — not listed
- `linear_ops._redispatch_in_place` — not listed
- `linear_ops.cmd_child_descriptions` — not listed
- `linear_ops.cmd_children` — not listed
- `linear_ops.cmd_children_detail` — not listed
- `linear_ops.cmd_children_json` — not listed
- `linear_ops.cmd_description` — not listed
- `linear_ops.comment_count` — not listed
- `linear_ops.lane_history` — not listed
- `medic_retry.card_facts` — not listed
- `merge_sweep_gate.decide` — not listed
- `mid_epic.read_epic` — not listed
- `planning_classify.roll_up_parent` — not listed
- `planning_route._read_epic_wait` — not listed
- `planning_route._read_returned_child` — not listed
- `proof_dispatch._epic_children` — not listed
- `proof_dispatch.card` — not listed
- `proof_dispatch.states` — not listed
- `proof_gap.epic_of` — not listed
- `proof_overdue._epic_children` — not listed
- `proof_overdue._lane_entry` — not listed
- `proof_overdue.card` — not listed
- `proof_overdue_act.card` — not listed
- `proof_record_stuck._one` — not listed
- `reconcile._blocker_card` — not listed
- `reconcile._blocker_epic` — not listed
- `reconcile._read_epic_records` — not listed
- `reconcile._read_one_epic_record` — not listed
- `reconcile._redispatch_epic_start` — not listed
- `reconcile._release_card` — not listed
- `reconcile._repo_held_read` — not listed
- `reconcile.advance_unblocked_epics` — not listed
- `reconcile.backlog_children` — not listed
- `reconcile.card_parked_for_human` — not listed
- `reconcile.merged_card_scope` — not listed
- `reconcile.report_intake_blockers` — not listed
- `reconcile.sweep_idle` — not listed
- `repair_card.read_card` — not listed
- `rereview_watch._state_history` — not listed
- `review_rerun._cmd_dispatch` — not listed
- `switch_reason.read_states` — not listed
- `triage_repair._lineage` — not listed
- `validate_card._fetch_card` — not listed
- `validate_card.cmd_check_children` — not listed

### Control: the door's token withheld (`02c2dd2`)

```
read-door: mode on (BUREAU_READ=on, read once for this run)
read-door: unavailable (no-token: no ACTIONS_ID_TOKEN_REQUEST_URL — the calling stub does not grant id-token: write, and no token broker (BUREAU_READ_TOKEN_BROKER) is set) — every later read this run goes to Linear
read-fallback: reader="Proof Task / execute / ctl.py" read=children reason=no-token
CONTROL children: 9 node(s)
CONTROL ids: DRE-9551,DRE-9552,DRE-9553,DRE-9554,DRE-9555,DRE-9556,DRE-9557,DRE-9558,DRE-9559
linear-calls: 1 request(s) this run (process: 4053@claude-b1b6df; budget: fleet)
linear-read: reader="Proof Task / execute / ctl.py" site=door_reads.linear_children count=1 budget=fleet process=4053@claude-b1b6df caller=door_reads.linear_children
linear-door: reader="Proof Task / execute / ctl.py" served=0 fallbacks=children/no-token:1 budget=fleet process=4053@claude-b1b6df
read-door: served 0 unknown 0 unavailable 1 (mode on) 0ms
```

```
read-door: mode on (BUREAU_READ=on, read once for this run)
read-door: unavailable (no-token: no ACTIONS_ID_TOKEN_REQUEST_URL — the calling stub does not grant id-token: write, and no token broker (BUREAU_READ_TOKEN_BROKER) is set) — every later read this run goes to Linear
read-fallback: reader="Proof Task / execute / ctl.py" read=lane-history reason=no-token
CONTROL lane_history: 1 node(s)
CONTROL keys: ['history', 'identifier'] — history.nodes: 4 lane moves, hasNextPage False
linear-calls: 1 request(s) this run (process: 4057@claude-c31cf8; budget: fleet)
linear-read: reader="Proof Task / execute / ctl.py" site=door_reads.linear_lane_history count=1 budget=fleet process=4057@claude-c31cf8 caller=door_reads.linear_lane_history
linear-door: reader="Proof Task / execute / ctl.py" served=0 fallbacks=lane-history/no-token:1 budget=fleet process=4057@claude-c31cf8
read-door: served 0 unknown 0 unavailable 1 (mode on) 0ms
```

### The door with this run's token, beside its Linear copies (`02c2dd2`)

```
read-door: mode on (BUREAU_READ=on, read once for this run)
read-fallback: reader="Proof Task / execute / door.py" read=comment-search reason=thread-unproved
DOOR children at 2026-12-08T18:10:45.767654Z..2026-12-08T18:10:46.337454Z: verdict=FRESH freshness={"as_of": "2026-12-08T18:09:57Z", "age_seconds": 50, "basis": "record", "relations_as_of": "2026-12-08T17:59:21Z", "relations_age_seconds": 685, "reason": null, "reasons": [], "max_age": 900, "relations_max_age": null, "hold": false} nodes=9 ids=DRE-9551,DRE-9552,DRE-9553,DRE-9554,DRE-9555,DRE-9556,DRE-9557,DRE-9558,DRE-9559
LINEAR children at 2026-12-08T18:10:46.337511Z..2026-12-08T18:10:46.853876Z: nodes=9 ids=DRE-9551,DRE-9552,DRE-9553,DRE-9554,DRE-9555,DRE-9556,DRE-9557,DRE-9558,DRE-9559
children match: True door-only: [] linear-only: []
DOOR lane_history at 2026-12-08T18:10:46.853918Z..2026-12-08T18:10:47.441132Z: verdict=FRESH freshness={"as_of": "2026-12-08T18:09:57Z", "age_seconds": 51, "basis": "record", "relations_as_of": "2026-12-08T17:59:21Z", "relations_age_seconds": 686, "reason": null, "reasons": [], "max_age": 900, "relations_max_age": null, "hold": false} nodes=1 moves={'DRE-9299': 4}
LINEAR lane_history at 2026-12-08T18:10:47.441180Z..2026-12-08T18:10:47.544125Z: nodes=1 moves={'DRE-9299': 4}
lane moves DRE-9299 match: False
  door   ('2026-12-08T05:47:39.942Z', 'In Progress', 'Done')
  door   ('2026-12-02T16:45:00.258Z', 'Green Light', 'In Progress')
  door   ('2026-12-02T09:50:28.245Z', 'Planning', 'Green Light')
  door   ('2026-12-02T09:02:57.852Z', 'Queued', 'Planning')
  linear ('2026-12-08T05:47:39.890Z', 'In Progress', 'Done')
  linear ('2026-12-02T16:52:06.817Z', 'Green Light', 'In Progress')
  linear ('2026-12-02T09:50:28.212Z', 'Planning', 'Green Light')
  linear ('2026-12-02T09:02:57.811Z', 'Queued', 'Planning')
COMMENT SEARCH call at 2026-12-08T18:10:47.544195Z since=2026-12-08T17:10:47Z
COMMENT SEARCH ReadUnknown: reason='thread-unproved' detail='the door answered UNKNOWN' unavailable=False str=thread-unproved: the door answered UNKNOWN
linear-budget: 4999 → 4999 (spent 0 this run; window resets 11:10 PT; limit 5000; budget: fleet)
linear-calls: 2 request(s) this run (process: 4074@claude-514e71; budget: fleet)
linear-read: reader="Proof Task / execute / door.py" site=door_reads.linear_children count=1 budget=fleet process=4074@claude-514e71 caller=door_reads.linear_children
linear-read: reader="Proof Task / execute / door.py" site=door_reads.linear_lane_history count=1 budget=fleet process=4074@claude-514e71 caller=door_reads.linear_lane_history
linear-door: reader="Proof Task / execute / door.py" served=2 fallbacks=comment-search/thread-unproved:1 budget=fleet process=4074@claude-514e71
read-door: served 2 unknown 1 unavailable 0 (mode on) 1656ms
```
