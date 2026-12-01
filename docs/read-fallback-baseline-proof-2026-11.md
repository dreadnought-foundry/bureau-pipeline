# PROOF record — DRE-8804: PROOF: every read that falls back to Linear is named, counted and alarmed, foundry's door answers, and the last sweep stubs spend the planner's bucket — the baseline fallback table (epic DRE-8786)

**Status: PASS.**

## How this was recorded

- Proof run: Proof Task run 46718795796, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46718795796, started 2026-12-01 10:47 PT (a Tuesday), dispatched "re-run after the proof-overdue release DRE-8803 shipped".
- Released commit observed: bureau-pipeline `main` at `7bbf230a62cc20408d856c733be988fc5743b751` (merged 2026-12-01 10:44 PT), the canary channel this repo runs on. It holds the merges of DRE-8794 (#1378), DRE-8795 (#1376), DRE-8796 (#1388) and DRE-8798 (#1391). The fleet's `stable` tag read `62f25d07706ffe0efb05b977b912d5e99a2b49f4` (2026-12-01 09:44 PT), and `git diff --stat` between the two shows no change to `scripts/check_linear_budget.py`, `scripts/bureau_read.py` or `scripts/read_fallback_alert.py`.
- The hour: 2026-12-01 10:00:25 to 11:00:25 PT, a Tuesday, ending inside 11:00 to 17:00 PT. The budget check ran from 11:00:25 to 11:04:08 PT.
- proof local run: none — no local run declared (PROOF_LOCAL_STATUS `none`); no criterion on this card asks for a `Local screen:` step.
- Run logs were read with `gh run view <id> -R <owner>/<repo> --log` as the read identity. A tagged line is counted only where it opens a log line, after the job, step and timestamp prefix, the way the budget check reads it.
- Every time in this record is Pacific (PT, America/Los_Angeles).

## Identities

- **github read (`GH_READ_TOKEN`)**: the read-only App token, permissions `contents:read`, `actions:read`, `pull-requests:read`, `metadata:read` as declared in `config/proof-reach.json`; `variables:read` was not needed and not used. Used for every GitHub read below: the run listings, the run logs, the budget check, the `stable` tag and the agent-bureau contents read. It reached no repository outside dreadnought-foundry: the budget check's own listing of `EveryBite/atlas` and `DeltaSolv/deltasolv` answered `gh: Not Found (HTTP 404)`.
- **The one refused write**: `GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref=refs/heads/proof-write-probe-46718795796 -f sha=7bbf230a62cc20408d856c733be988fc5743b751` at 10:48 PT. GitHub answered `{"message":"Resource not accessible by integration","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"403"}` — no ref was created.
- **github write (`GH_TOKEN`)**: used only to push this record's branch, `agent/DRE-8804-proof-record`.
- **Linear (`LINEAR_API_KEY`, fleet key)**: read DRE-8803's description, comments and thread, and DRE-8804's state and parent epic; wrote only this run's heartbeats and the actor marker. linear requests: 13 of 40.
- **aws: none** — this repo provides no proof role, and no criterion needs one.
- **Console proof-reader**: not held (bureau-pipeline's checkout has no `scripts/console_proof_reader.py`); no criterion is a `Sandbox press:`.
- No scratch state was created.

## Criteria

| Criterion | Result |
| -- | -- |
| For one hour ending between 11:00 and 17:00 PT on a weekday, the run executes `python3 scripts/check_linear_budget.py --hours 1` at the released commit and the record quotes its whole output. The output carries the read-door fallback table: one row per pipeline reader, read and reason with its count, the door-off line naming the repos whose sweep ran without the door on, and UNKNOWN for any repo the identity cannot read. The record names that table the baseline. When the hour would fall on a Saturday or Sunday, the row waits for the next Monday 11:00 PT. | Met. `GH_TOKEN=$GH_READ_TOKEN python3 scripts/check_linear_budget.py --hours 1` ran at `7bbf230a` from 11:00:25 to 11:04:08 PT on Tuesday 2026-12-01, exit 0, so the hour is 10:00:25 to 11:00:25 PT. Its whole output is quoted under "The baseline" below. Its fallback table, `read fallbacks, last 1h — reads only: …`, has one row per (repo, reader, read, reason) with its count — 40 rows, `TOTAL 236 fallback(s) in 74 run(s) read in mode on` — the door-off line `door off: delete-sandbox 4 run(s), handover-sandbox 4 run(s), onboard-sandbox-6 3 run(s), pause-sandbox 3 run(s) — mode off or shadow: those runs never asked the door, so their silence is not zero fallbacks`, and `atlas UNKNOWN …` and `deltasolv UNKNOWN …` rows for the two repos the identity cannot read. **That table is the baseline** every later step of the read-door work is measured against. |
| For the reader with the highest count in that table, the record quotes one `read-fallback` line from a run log of the same hour naming that reader, read and reason, and states that the number of such lines for that reader in that hour's run logs equals the table's count. When the table has no row, the record quotes the table's own words saying none was found and the number of runs it read with the door on. | Met. The highest row is `bureau-pipeline      Agent Task / execute / __main__.py                cards            stale              44`. Agent Task run 46714415263 (https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46714415263, created 10:24 PT) logs `2026-12-01T18:48:05.1203934Z read-fallback: reader="Agent Task / execute / __main__.py" read=cards reason=stale` (10:48 PT). The run read every one of the 343 completed bureau-pipeline run logs created in the hour (the listing `repos/dreadnought-foundry/bureau-pipeline/actions/runs?created=2026-12-01T18:00:25Z..2026-12-01T18:59:59Z`, the same 354 runs the check listed, 11 of them in progress and not read by either) and counted the lines opening `read-fallback: reader="Agent Task / execute / __main__.py" read=cards reason=stale`: **44**, all in run 46714415263, equal to the table's 44. That reader's lines over every read and reason number 155, equal to the sum of its 20 rows in the table. |
| A foundry Reconcile run log from that hour carries a `read-door` line reading `mode on` and the `read-door` exit line with served at least 1, both quoted with the run id — the door answering foundry's sweep. | Met. foundry Reconcile run 46716352274 (https://github.com/dreadnought-foundry/foundry/actions/runs/46716352274, schedule, created 10:34 PT, success, `sweep-scope: full pass (schedule)`), its Sweep process: `2026-12-01T18:34:50.3986326Z read-door: mode on (BUREAU_READ=on, read once for this run)` and `2026-12-01T18:35:32.3428990Z read-door: served 8 unknown 0 unavailable 0 (mode on) 5767ms` — served 8. |
| The same budget output carries a `Reconcile [planner-oauth]` row for foundry, and a foundry Reconcile run log of that hour carries a `linear-calls` line ending `budget: planner-oauth)`, quoted with the run id. | Met. The budget output's spend table carries `foundry              Reconcile [planner-oauth]            4     117       35`. foundry Reconcile run 46716352274 (created 10:34 PT) logs `2026-12-01T18:35:32.3410056Z linear-calls: 11 request(s) this run (process: 2261@sweep-c9523d; budget: planner-oauth)`. |
| A full Reconcile pass from that day, in a dreadnought-foundry repository whose log reads `mode on` and carries one or more `read-fallback` lines whose reader names `reconcile.py`, also carries a `read-fallback-alert` line whose outcome is raised or repeat and that names the same readers, and the `pipeline-notice:` line for that raise; the record quotes all three with the run id. | Met. agent-bureau Reconcile run 46698781205 (https://github.com/dreadnought-foundry/agent-bureau/actions/runs/46698781205, schedule, created 2026-12-01 09:04 PT, `sweep-scope: full pass (schedule)`) logs `2026-12-01T17:05:21.9106049Z read-door: mode on (BUREAU_READ=on, read once for this run)`; its one `read-fallback` line, `2026-12-01T17:06:10.9726633Z read-fallback: reader="Reconcile / sweep / reconcile.py" read=cards reason=thread-incomplete`; `2026-12-01T17:09:48.2079369Z read-fallback-alert: repeat repo=agent-bureau 1 fallback(s) from 1 process(es) — reader="Reconcile / sweep / reconcile.py" read=cards reason=thread-incomplete ×1`, which names the same reader, read and reason; and the notice line for it, `2026-12-01T17:09:48.2077421Z pipeline-notice: repeat kind=pipeline_notice:read-fallback:agent-bureau`. agent-bureau listed 57 Reconcile runs created on 2026-12-01 up to 11:10 PT; of the 54 logs read (one run canceled, 46687344366, returned none, and two were not yet completed), 39 full passes carry such a line: 38 with a `repeat` alert naming it, and one, run 46679354333 (07:27 PT), whose log ends after its Sweep step with no `read-fallback-alert` line at all. |
| A full Reconcile pass from that day whose log reads `mode on` and carries no `read-fallback` line carries a `read-fallback-alert` line that raised nothing, quoted with the run id; the pass in the row above is named as the positive control, the same search having found the lines there. | Met. agent-bureau Reconcile run 46704959522 (https://github.com/dreadnought-foundry/agent-bureau/actions/runs/46704959522, schedule, created 2026-12-01 09:35 PT, `sweep-scope: full pass (schedule)`) logs `2026-12-01T17:36:37.3219742Z read-door: mode on (BUREAU_READ=on, read once for this run)` and `2026-12-01T17:41:07.2541409Z read-fallback-alert: not-open repo=agent-bureau 0 fallback(s) from 1 process(es)` with `2026-12-01T17:41:07.2540386Z pipeline-notice: not-open kind=pipeline_notice:read-fallback:agent-bureau` — nothing raised. The search, lines opening `read-fallback: ` after the log prefix, counted 0 in this log. Positive control: the same search over run 46698781205, the pass in the row above, counted 1. |
| agent-bureau's `scaffold/customer-repo/.github/workflows/reconcile.yml` on its default branch, read through the contents API at a commit the record names, passes `LINEAR_PLANNER_KEY: ${{ secrets.LINEAR_PLANNER_KEY }}` in its secrets block. | Met. agent-bureau's default branch is `main`, at `3e6d69c6047c0badd532b6922f016e9bbf741de2` (committed 2026-12-01 10:08 PT). `gh api "repos/dreadnought-foundry/agent-bureau/contents/scaffold/customer-repo/.github/workflows/reconcile.yml?ref=3e6d69c6047c0badd532b6922f016e9bbf741de2"` returned blob `534b831492a3c3f27029a95425775f51f1823a8b`; its `secrets:` block (line 26) carries, at line 33, `LINEAR_PLANNER_KEY: ${{ secrets.LINEAR_PLANNER_KEY }}`, beside `LINEAR_API_KEY: ${{ secrets.LINEAR_API_KEY }}` at line 29. |
| DRE-8803's thread carries the posted budget-check output, and the record quotes from it the `Reconcile [planner-oauth]` row of each of the two outside-organization repositories that card names, with the PT time it was posted. | Met. DRE-8803's thread (`spoken_thread.py thread DRE-8803`), entry 10, `[a person], in Linear, at 2026-12-01 10:43 PT`, opens "Step 2, the outside-organization reading. Run 2026-12-01 10:39 AM PT (a Tuesday), from a session whose `gh` reaches the EveryBite and DeltaSolv organizations, in a bureau-pipeline copy at `9e2ba00d`: `python3 scripts/check_linear_budget.py --hours 1`, exit 0" and carries its full output. Its two rows for the outside-organization repos DRE-8803 names: `atlas                Reconcile [planner-oauth]            3      24        8` and `deltasolv            Reconcile [planner-oauth]            3      95       49`. Posted 2026-12-01 10:43 PT. |

## The baseline

The read-door fallback table in the output below — `read fallbacks, last 1h` — is the baseline for the read-door work: the hour 10:00:25 to 11:00:25 PT on Tuesday 2026-12-01, read as the proof's GitHub read identity at `7bbf230a`. The three agent-bureau runs whose logs GitHub had not returned after three attempts, and the runs still in progress, are named in the output's own footer. The command's whole standard output, exactly as printed:

```
linear budget, last 1h
repo                 workflow                          runs   spent  max/run
----------------------------------------------------------------------------
bureau-pipeline      Reconcile [planner-oauth]            6     241       64
agent-bureau         Reconcile [planner-oauth]            5     180       47
foundry              Reconcile [planner-oauth]            4     117       35
portico              Reconcile [planner-oauth]            4     108       28
agent-bureau         Agent Plan [planner-oauth]           1      80       80
delete-sandbox       Reconcile                            4      76       19
handover-sandbox     Reconcile                            4      76       19
bureau-pipeline      Agent Task                           1      59       59
agent-bureau-demo    Reconcile [planner-oauth]            3      46       18
bureau-pipeline      Alarm Repair [planner-oauth]         2      42       21
onboard-sandbox-6    Reconcile [planner-oauth]            3      42       14
pause-sandbox        Reconcile [planner-oauth]            3      39       13
bureau-pipeline      Agent Fix #1535                      2      32       18
bureau-pipeline      Agent Plan [planner-oauth]           2      32       16
agent-bureau         Agent Task                           2      30       16
bureau-pipeline      Hygiene                              1      29       29
agent-bureau-demo    Agent Task                           2      26       15
bureau-pipeline      Triage Repair [planner-oauth]        3      20       10
bureau-pipeline      Linear Sync                          5      15        3
bureau-pipeline      Merge Gate                          26      10        2
delete-sandbox       Reconcile [undeclared]               4      10        6  (4 line(s) unknown/rolled)
bureau-pipeline      QA Review                           16       9        3
bureau-pipeline      Promote Channel                      5       8        4
bureau-pipeline      Reconcile [undeclared]               4       8        5  (4 line(s) unknown/rolled)
agent-bureau         QA Review                            2       7        4
bureau-pipeline      Agent Fix #1540                      2       7        4
foundry              Reconcile [undeclared]               4       7        4  (4 line(s) unknown/rolled)
handover-sandbox     Reconcile [undeclared]               4       5        2  (4 line(s) unknown/rolled)
agent-bureau         Release train                        1       4        4
agent-bureau         Agent Fix #4784                      1       3        3
agent-bureau         Agent Fix #4785                      1       3        3
agent-bureau         Linear Sync                          1       3        3
agent-bureau         Pipeline Medic                       5       3        2
onboard-sandbox-6    Reconcile [undeclared]               3       3        1  (3 line(s) unknown/rolled)
agent-bureau         Merge Gate                          21       2        2
agent-bureau         Verify                               4       2        2
bureau-pipeline      Agent Task [planner-oauth]           1       2        2
bureau-pipeline      Integration Harness [sandbox]        2       2        1
bureau-pipeline      Pipeline Medic                       2       2        2
pause-sandbox        Reconcile [undeclared]               3       1        1  (3 line(s) unknown/rolled)
portico              Reconcile [undeclared]               4       1        1  (5 line(s) unknown/rolled)
agent-bureau         CI                                   3       0        0
agent-bureau         Console Release                      1       0        0
agent-bureau         Onboarding Plan                      4       0        0
agent-bureau         Parts Check                          4       0        0
agent-bureau         Reconcile [undeclared]               3       0        0  (3 line(s) unknown/rolled)
agent-bureau         Red-Main Repair                      1       0        0
agent-bureau         Standards Sync                       2       0        0
agent-bureau-demo    CI                                   1       0        0
agent-bureau-demo    Merge Gate                           1       0        0
agent-bureau-demo    Pipeline Medic                       3       0        0
agent-bureau-demo    Reconcile [undeclared]               3       0        0  (3 line(s) unknown/rolled)
agent-bureau-demo    Verify                               1       0        0
bureau-pipeline      Agent Fix #1532                      1       0        0
bureau-pipeline      Channel Watch                        4       0        0
bureau-pipeline      Groom Replay Gate                    6       0        0
bureau-pipeline      Model adoption                       1       0        0
bureau-pipeline      Nightly Watch                        1       0        0
bureau-pipeline      Pipeline Tests                       8       0        0
bureau-pipeline      Reconcile                            3       0        0
bureau-pipeline      Red-Main Repair                      6       0        0
bureau-pipeline      Release Gate                         2       0        0
foundry              Reconcile                            1       0        0
pause-sandbox        github_actions in /. - Update #1     1       0        0
atlas                UNKNOWN                          UNKNOWN UNKNOWN  UNKNOWN
deltasolv            UNKNOWN                          UNKNOWN UNKNOWN  UNKNOWN
----------------------------------------------------------------------------
TOTAL                                                   234    1392   (+ 2 repo(s) UNKNOWN)   (3 run(s) skipped: log not available after 3 attempts — agent-bureau 46714756862, agent-bureau 46720171253, agent-bureau 46720438563)   (354 run(s) empty log: no job ran)
runs listed, 1h to 2026-12-01T19:00:25Z: agent-bureau 160, agent-bureau-demo 20, atlas UNKNOWN, bureau-pipeline 354, delete-sandbox 8, deltasolv UNKNOWN, foundry 10, handover-sandbox 8, onboard-sandbox-6 6, pause-sandbox 7, portico 8
runs in progress, not read: agent-bureau 46717970841, agent-bureau 46718706663, agent-bureau 46719937643, agent-bureau 46719938739, agent-bureau 46720203991, agent-bureau 46720204955, agent-bureau 46720310300, agent-bureau 46720503177, agent-bureau 46720529015, agent-bureau 46720671130, agent-bureau 46720996202, agent-bureau-demo 46719670165, bureau-pipeline 46718310540, bureau-pipeline 46718310546, bureau-pipeline 46718795796, bureau-pipeline 46718918299, bureau-pipeline 46718919596, bureau-pipeline 46719810490, bureau-pipeline 46719915720, bureau-pipeline 46720312716, bureau-pipeline 46720312766, bureau-pipeline 46720313086, bureau-pipeline 46720538909

read fallbacks, last 1h — reads only: Linear writes and the console's own Linear sync never print the line
repo                 reader                                            read             reason          count
-------------------------------------------------------------------------------------------------------------
bureau-pipeline      Agent Task / execute / __main__.py                cards            stale              44
bureau-pipeline      Agent Task / execute / __main__.py                cards            pull-request       35
bureau-pipeline      Alarm Repair / select / alarm_repair.py           cards            not-found          28
bureau-pipeline      Agent Task / execute / __main__.py                board            pull-request       19
bureau-pipeline      Agent Task / execute / __main__.py                board            malformed          10
bureau-pipeline      Agent Task / execute / linear_ops.py              cards            older-than-needed     10
bureau-pipeline      Agent Task / execute / __main__.py                board            refused             9
bureau-pipeline      Agent Plan / plan / planning_route.py             cards            older-than-needed      6
bureau-pipeline      Agent Task / execute / __main__.py                cards            not-found           6
agent-bureau         Agent Plan / plan / linear_ops.py                 cards            stale               5
bureau-pipeline      Agent Task / execute / __main__.py                cards            unavailable         5
bureau-pipeline      Agent Task / execute / __main__.py                search           pull-request        5
foundry              Reconcile / sweep / proof_overdue_sweep.py        cards            stale               5
bureau-pipeline      Agent Task / execute / __main__.py                dependents       pull-request        4
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py cards            older-than-needed      4
bureau-pipeline      Agent Fix / fix / hold.py                         cards            older-than-needed      3
bureau-pipeline      Agent Task / execute / __main__.py                board            stale               3
bureau-pipeline      Agent Task / execute / __main__.py                board            throttled           3
bureau-pipeline      Agent Task / execute / __main__.py                board            unavailable         3
agent-bureau         Agent Task / execute / linear_ops.py              cards            stale               2
agent-bureau         Reconcile / sweep / reconcile.py                  dependents       missing-field       2
agent-bureau-demo    Agent Task / execute / dedupe_dispatch.py         cards            older-than-needed      2
bureau-pipeline      Agent Plan / plan / dedupe_dispatch.py            cards            older-than-needed      2
bureau-pipeline      Agent Plan / plan / linear_ops.py                 cards            older-than-needed      2
bureau-pipeline      Agent Task / execute / __main__.py                board            pipeline-ref-mismatch      2
bureau-pipeline      Alarm Repair / repair / -                         cards            older-than-needed      2
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           cards            older-than-needed      2
agent-bureau         Pipeline Medic / classify / medic_retry.py        cards            older-than-needed      1
agent-bureau         QA Review / review / card_snapshot.py             cards            thread-incomplete      1
bureau-pipeline      Agent Task / execute / __main__.py                board            closed              1
bureau-pipeline      Agent Task / execute / __main__.py                board            lane-not-held       1
bureau-pipeline      Agent Task / execute / __main__.py                board            no-token            1
bureau-pipeline      Agent Task / execute / __main__.py                board            timeout             1
bureau-pipeline      Agent Task / execute / __main__.py                cards            malformed           1
bureau-pipeline      Agent Task / execute / __main__.py                cards            thread-incomplete      1
bureau-pipeline      Agent Task / execute / __main__.py                dependents       malformed           1
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         cards            older-than-needed      1
bureau-pipeline      Agent Task / execute / linear_ops.py              cards            stale               1
bureau-pipeline      Pipeline Medic / classify / medic_retry.py        cards            older-than-needed      1
bureau-pipeline      Reconcile / sweep / reconcile.py                  dependents       missing-field       1
atlas                UNKNOWN                                           UNKNOWN          UNKNOWN        UNKNOWN
deltasolv            UNKNOWN                                           UNKNOWN          UNKNOWN        UNKNOWN
-------------------------------------------------------------------------------------------------------------
TOTAL                236 fallback(s) in 74 run(s) read in mode on
door off: delete-sandbox 4 run(s), handover-sandbox 4 run(s), onboard-sandbox-6 3 run(s), pause-sandbox 3 run(s) — mode off or shadow: those runs never asked the door, so their silence is not zero fallbacks

direct Linear reads, last 1h — per reader and site
repo                 reader                                            site                                 budget         count
--------------------------------------------------------------------------------------------------------------------------------
portico              Reconcile / sweep / reconcile.py                  reconcile.card_dependabot_prs        planner-oauth     32
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.card_dependabot_prs        planner-oauth     28
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.promote_ready              planner-oauth     26
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._blocker_epic              planner-oauth     22
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.card_dependabot_prs        planner-oauth     21
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.children-json             planner-oauth     19
bureau-pipeline      Hygiene / keep / hygiene.py                       hygiene.linear                       undeclared        19
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._lane_entry            planner-oauth     18
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.promote_ready              planner-oauth     18
bureau-pipeline      Alarm Repair / select / alarm_repair.py           alarm_repair.decide                  planner-oauth     16
foundry              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._epic_children         planner-oauth     15
foundry              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._lane_entry            planner-oauth     15
agent-bureau         Agent Plan / plan / plan_child_verdicts.py        plan_child_verdicts.adopt_children   planner-oauth     14
bureau-pipeline      Alarm Repair / select / alarm_repair.py           alarm_repair.read_card               planner-oauth     14
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._epic_children         planner-oauth     14
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile._read_epic_records         planner-oauth     12
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._read_epic_records         planner-oauth     12
delete-sandbox       Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        fleet             12
handover-sandbox     Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        fleet             12
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._lane_entry            planner-oauth     10
foundry              Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations planner-oauth     10
bureau-pipeline      Agent Fix / fix / linear_ops.py                   linear_ops.advance                   fleet              9
onboard-sandbox-6    Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        planner-oauth      9
pause-sandbox        Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        planner-oauth      9
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch.fix_card              planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  proof_dispatch.thread                planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  rereview_watch._state_history        planner-oauth      8
delete-sandbox       Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        fleet              8
delete-sandbox       Reconcile / sweep / reconcile.py                  repo_held_epics._paged               fleet              8
foundry              Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      8
handover-sandbox     Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        fleet              8
handover-sandbox     Reconcile / sweep / reconcile.py                  repo_held_epics._paged               fleet              8
portico              Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      8
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations planner-oauth      7
agent-bureau         Agent Task / execute / linear_ops.py              linear_ops.advance                   fleet              6
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._epic_children         planner-oauth      6
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile._proof_open_holds          planner-oauth      6
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.clock_planning_epics       planner-oauth      6
agent-bureau         Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      6
agent-bureau-demo    Agent Task / execute / linear_ops.py              linear_ops.advance                   fleet              6
agent-bureau-demo    Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      6
bureau-pipeline      Agent Plan / plan / planning_route.py             planning_route._cmd_exit             planner-oauth      6
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.dump-comments             fleet              6
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch._epic_children        planner-oauth      6
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.build_started              planner-oauth      6
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py pipeline_notice._file_card_quietly   planner-oauth      6
onboard-sandbox-6    Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        planner-oauth      6
onboard-sandbox-6    Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      6
pause-sandbox        Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        planner-oauth      6
pause-sandbox        Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      6
portico              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._epic_children         planner-oauth      6
portico              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._lane_entry            planner-oauth      6
portico              Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations planner-oauth      6
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.dump-comments             planner-oauth      5
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.set-description           planner-oauth      5
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.backlog_children           planner-oauth      5
agent-bureau         Reconcile / sweep / reconcile.py                  rereview_watch._state_history        planner-oauth      5
bureau-pipeline      Linear Sync / card-done / linear_ops.py           linear_ops.card-done                 fleet              5
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             linear_ops.advance                   fleet              5
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations planner-oauth      5
foundry              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue_sweep._tell            planner-oauth      5
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.children                  planner-oauth      4
agent-bureau         Reconcile / sweep / proof_dispatch.py             proof_dispatch._epic_children        planner-oauth      4
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile._blocker_epic              planner-oauth      4
bureau-pipeline      Agent Fix / fix / hold.py                         hold.apply                           fleet              4
bureau-pipeline      Agent Fix / fix / linear_ops.py                   linear_ops.remove-label              fleet              4
bureau-pipeline      Agent Fix / fix / turn_budget.py                  turn_budget._labels_of               fleet              4
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.count-comments            fleet              4
bureau-pipeline      Alarm Repair / repair / -                         <stdin>.<module>                     planner-oauth      4
bureau-pipeline      QA Review / review / design_answer.py             spoken_thread.read                   fleet              4
bureau-pipeline      Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch._with_relation_times  planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch.blocking              planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch.thread                planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          proof_overdue._linear_lane_proofs    planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          proof_overdue._viewer_id             planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._linear_lane_proofs    planner-oauth      4
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._viewer_id             planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  break_glass.counts                   planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._repo_held_read            planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.backlog_children           planner-oauth      4
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.report_intake_blockers     planner-oauth      4
delete-sandbox       Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        fleet              4
delete-sandbox       Reconcile / sweep / proof_dispatch.py             proof_dispatch.lane                  fleet              4
delete-sandbox       Reconcile / sweep / proof_overdue_act.py          proof_overdue.proofs                 fleet              4
delete-sandbox       Reconcile / sweep / proof_overdue_sweep.py        proof_overdue.proofs                 fleet              4
delete-sandbox       Reconcile / sweep / reconcile.py                  break_glass.counts                   fleet              4
delete-sandbox       Reconcile / sweep / reconcile.py                  epic_cap.counted                     fleet              4
delete-sandbox       Reconcile / sweep / reconcile.py                  reconcile._repo_held_read            fleet              4
delete-sandbox       Reconcile / sweep / reconcile.py                  reconcile.backlog_children           fleet              4
delete-sandbox       Reconcile / sweep / reconcile.py                  reconcile.clock_planning_epics       fleet              4
delete-sandbox       Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations fleet              4
delete-sandbox       Reconcile / sweep / reconcile.py                  reconcile.report_intake_blockers     fleet              4
delete-sandbox       Reconcile / sweep / reconcile.py                  reconcile.sweep_idle                 fleet              4
foundry              Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        planner-oauth      4
foundry              Reconcile / sweep / proof_dispatch.py             proof_dispatch._epic_children        planner-oauth      4
foundry              Reconcile / sweep / proof_dispatch.py             proof_dispatch._with_relation_times  planner-oauth      4
foundry              Reconcile / sweep / proof_dispatch.py             proof_dispatch.thread                planner-oauth      4
foundry              Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        planner-oauth      4
foundry              Reconcile / sweep / proof_overdue_act.py          proof_overdue._linear_lane_proofs    planner-oauth      4
foundry              Reconcile / sweep / proof_overdue_act.py          proof_overdue._viewer_id             planner-oauth      4
foundry              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._linear_lane_proofs    planner-oauth      4
foundry              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._viewer_id             planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                  break_glass.counts                   planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                  reconcile._blocker_epic              planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                  reconcile._read_epic_records         planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                  reconcile._repo_held_read            planner-oauth      4
foundry              Reconcile / sweep / reconcile.py                  reconcile.report_intake_blockers     planner-oauth      4
handover-sandbox     Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        fleet              4
handover-sandbox     Reconcile / sweep / proof_dispatch.py             proof_dispatch.lane                  fleet              4
handover-sandbox     Reconcile / sweep / proof_overdue_act.py          proof_overdue.proofs                 fleet              4
handover-sandbox     Reconcile / sweep / proof_overdue_sweep.py        proof_overdue.proofs                 fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                  break_glass.counts                   fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                  epic_cap.counted                     fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                  reconcile._repo_held_read            fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                  reconcile.backlog_children           fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                  reconcile.clock_planning_epics       fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                  reconcile.report_intake_blockers     fleet              4
handover-sandbox     Reconcile / sweep / reconcile.py                  reconcile.sweep_idle                 fleet              4
portico              Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        planner-oauth      4
portico              Reconcile / sweep / proof_dispatch.py             proof_dispatch._with_relation_times  planner-oauth      4
portico              Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        planner-oauth      4
portico              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._linear_lane_proofs    planner-oauth      4
portico              Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._viewer_id             planner-oauth      4
portico              Reconcile / sweep / reconcile.py                  break_glass.counts                   planner-oauth      4
portico              Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      4
portico              Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        planner-oauth      4
portico              Reconcile / sweep / reconcile.py                  reconcile._read_epic_records         planner-oauth      4
portico              Reconcile / sweep / reconcile.py                  reconcile._repo_held_read            planner-oauth      4
portico              Reconcile / sweep / reconcile.py                  reconcile.build_started              planner-oauth      4
portico              Reconcile / sweep / reconcile.py                  reconcile.report_intake_blockers     planner-oauth      4
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.children-detail           planner-oauth      3
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.comment                   planner-oauth      3
agent-bureau         Agent Plan / plan / validate_card.py              validate_card.cmd_check_children     planner-oauth      3
agent-bureau         Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        planner-oauth      3
agent-bureau         Reconcile / sweep / proof_dispatch.py             proof_dispatch._with_relation_times  planner-oauth      3
agent-bureau         Reconcile / sweep / proof_dispatch.py             proof_dispatch.thread                planner-oauth      3
agent-bureau         Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        planner-oauth      3
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._linear_lane_proofs    planner-oauth      3
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._viewer_id             planner-oauth      3
agent-bureau         Reconcile / sweep / reconcile.py                  break_glass.counts                   planner-oauth      3
agent-bureau         Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      3
agent-bureau         Reconcile / sweep / reconcile.py                  proof_record_stuck._one              planner-oauth      3
agent-bureau         Reconcile / sweep / reconcile.py                  proof_record_stuck._whole            planner-oauth      3
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        planner-oauth      3
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile._repo_held_read            planner-oauth      3
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.report_intake_blockers     planner-oauth      3
agent-bureau         Release train / plan / release_train.py           release_deferral._open_cards         undeclared         3
agent-bureau-demo    Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        planner-oauth      3
agent-bureau-demo    Reconcile / sweep / proof_dispatch.py             reconcile._fetch_active_cards        planner-oauth      3
agent-bureau-demo    Reconcile / sweep / proof_overdue_act.py          proof_overdue._linear_lane_proofs    planner-oauth      3
agent-bureau-demo    Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._linear_lane_proofs    planner-oauth      3
agent-bureau-demo    Reconcile / sweep / reconcile.py                  break_glass.counts                   planner-oauth      3
agent-bureau-demo    Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      3
agent-bureau-demo    Reconcile / sweep / reconcile.py                  reconcile._blocker_epic              planner-oauth      3
agent-bureau-demo    Reconcile / sweep / reconcile.py                  reconcile._fetch_active_cards        planner-oauth      3
agent-bureau-demo    Reconcile / sweep / reconcile.py                  reconcile._read_epic_records         planner-oauth      3
agent-bureau-demo    Reconcile / sweep / reconcile.py                  reconcile._repo_held_read            planner-oauth      3
agent-bureau-demo    Reconcile / sweep / reconcile.py                  reconcile.epic_thread                planner-oauth      3
agent-bureau-demo    Reconcile / sweep / reconcile.py                  reconcile.report_intake_blockers     planner-oauth      3
bureau-pipeline      Agent Fix / fix / hold.py                         hold._read_card                      fleet              3
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.advance                   fleet              3
bureau-pipeline      Hygiene / keep / hygiene.py                       hygiene.send                         undeclared         3
bureau-pipeline      Triage Repair / select / triage_repair.py         board_snapshot.counted               planner-oauth      3
bureau-pipeline      Triage Repair / select / triage_repair.py         triage_repair.select                 planner-oauth      3
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py board_snapshot.counted               planner-oauth      3
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py triage_unrepaired.read               planner-oauth      3
onboard-sandbox-6    Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        planner-oauth      3
onboard-sandbox-6    Reconcile / sweep / proof_dispatch.py             proof_dispatch.lane                  planner-oauth      3
onboard-sandbox-6    Reconcile / sweep / proof_overdue_act.py          proof_overdue.proofs                 planner-oauth      3
onboard-sandbox-6    Reconcile / sweep / proof_overdue_sweep.py        proof_overdue.proofs                 planner-oauth      3
onboard-sandbox-6    Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      3
onboard-sandbox-6    Reconcile / sweep / reconcile.py                  reconcile.card_dependabot_prs        planner-oauth      3
onboard-sandbox-6    Reconcile / sweep / reconcile.py                  reconcile.sweep_idle                 planner-oauth      3
pause-sandbox        Reconcile / sweep / green_light_reply.py          reconcile._fetch_active_cards        planner-oauth      3
pause-sandbox        Reconcile / sweep / proof_dispatch.py             proof_dispatch.lane                  planner-oauth      3
pause-sandbox        Reconcile / sweep / proof_overdue_act.py          proof_overdue.proofs                 planner-oauth      3
pause-sandbox        Reconcile / sweep / proof_overdue_sweep.py        proof_overdue.proofs                 planner-oauth      3
pause-sandbox        Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      3
pause-sandbox        Reconcile / sweep / reconcile.py                  reconcile.sweep_idle                 planner-oauth      3
agent-bureau         Agent Fix / fix / linear_ops.py                   linear_ops.remove-label              fleet              2
agent-bureau         Agent Fix / fix / turn_budget.py                  turn_budget._labels_of               fleet              2
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.state                     planner-oauth      2
agent-bureau         Agent Plan / plan / plan_proof_reach.py           plan_proof_reach.operator_cards      planner-oauth      2
agent-bureau         Agent Task / execute / linear_ops.py              linear_ops.state                     fleet              2
agent-bureau         Agent Task / execute / spoken_thread.py           spoken_thread.read                   fleet              2
agent-bureau         QA Review / review / design_answer.py             spoken_thread.read                   fleet              2
agent-bureau         QA Review / review / linear_ops.py                linear_ops.advance                   fleet              2
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.discharge_medic_stops      planner-oauth      2
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.epic_thread                planner-oauth      2
agent-bureau-demo    Agent Task / execute / dedupe_dispatch.py         dedupe_dispatch._live_card           fleet              2
agent-bureau-demo    Agent Task / execute / linear_ops.py              linear_ops.state                     fleet              2
agent-bureau-demo    Agent Task / execute / spoken_thread.py           spoken_thread.read                   fleet              2
agent-bureau-demo    Reconcile / sweep / reconcile.py                  reconcile._surface_once              planner-oauth      2
bureau-pipeline      Agent Plan / plan / answer_into_card.py           answer_into_card._read_description   planner-oauth      2
bureau-pipeline      Agent Plan / plan / answer_into_card.py           answer_into_card.write               planner-oauth      2
bureau-pipeline      Agent Plan / plan / dedupe_dispatch.py            dedupe_dispatch._live_card           planner-oauth      2
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.count-comments            planner-oauth      2
bureau-pipeline      Agent Plan / plan / planner_allowance.py          planner_allowance.read               planner-oauth      2
bureau-pipeline      Agent Plan / plan / planning_route.py             critic_score.read_card               planner-oauth      2
bureau-pipeline      Agent Plan / plan / planning_route.py             planning_route._cmd_decide           planner-oauth      2
bureau-pipeline      Agent Plan / plan / planning_route.py             planning_route._say_once             planner-oauth      2
bureau-pipeline      Agent Plan / plan / validate_card.py              validate_card.cmd_gate               planner-oauth      2
bureau-pipeline      Agent Task / execute / design_answer.py           spoken_thread.read                   fleet              2
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           alarm_repair.apply                   planner-oauth      2
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           alarm_repair.claim                   planner-oauth      2
bureau-pipeline      Hygiene / read / hygiene.py                       board_snapshot.counted               undeclared         2
bureau-pipeline      Integration Harness / harness / __main__.py       lane_contract.board_states           sandbox            2
bureau-pipeline      Promote Channel / promote / release_linear.py     release_linear._default_call         undeclared         2
bureau-pipeline      Reconcile / sweep / reconcile.py                  hold.lift                            planner-oauth      2
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.child-descriptions        planner-oauth      1
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.description               planner-oauth      1
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.epics-in-flight           planner-oauth      1
agent-bureau         Agent Plan / plan / linear_ops.py                 linear_ops.remove-label              planner-oauth      1
agent-bureau         Agent Plan / plan / planner_allowance.py          planner_allowance.read               planner-oauth      1
agent-bureau         Agent Plan / plan / planning_route.py             planning_route._read_epic_wait       planner-oauth      1
agent-bureau         Agent Plan / plan / review_rerun.py               review_rerun._cmd_dispatch           planner-oauth      1
agent-bureau         Agent Plan / plan / spoken_thread.py              spoken_thread.read                   planner-oauth      1
agent-bureau         Agent Plan / plan / validate_card.py              validate_card.cmd_gate               planner-oauth      1
agent-bureau         Agent Task / execute / linear_ops.py              linear_ops.actor                     fleet              1
agent-bureau         Agent Task / execute / linear_ops.py              linear_ops.comment                   fleet              1
agent-bureau         Linear Sync / card-done / linear_ops.py           linear_ops.card-done                 fleet              1
agent-bureau         Merge Gate / evaluate / linear_ops.py             linear_ops.advance                   fleet              1
agent-bureau         Pipeline Medic / classify / medic_retry.py        medic_retry.card_facts               fleet              1
agent-bureau         QA Review / review / card_snapshot.py             card_snapshot._from_linear           fleet              1
agent-bureau         Reconcile / sweep / proof_overdue_act.py          proof_overdue._linear_lane_proofs    planner-oauth      1
agent-bureau         Reconcile / sweep / proof_overdue_act.py          proof_overdue._viewer_id             planner-oauth      1
agent-bureau         Reconcile / sweep / reconcile.py                  merge_sweep_gate.decide              planner-oauth      1
agent-bureau         Reconcile / sweep / reconcile.py                  reconcile.merged_card_scope          planner-oauth      1
agent-bureau         Release train / release / release_train.py        release_deferral._open_cards         undeclared         1
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         dedupe_dispatch._live_card           fleet              1
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.comment                   fleet              1
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.state                     fleet              1
bureau-pipeline      Agent Task / execute / spoken_thread.py           spoken_thread.read                   fleet              1
bureau-pipeline      Pipeline Medic / classify / medic_retry.py        medic_retry.card_facts               fleet              1
bureau-pipeline      QA Review / review / linear_ops.py                linear_ops.advance                   fleet              1
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          proof_overdue_act.dispatch           planner-oauth      1
bureau-pipeline      Reconcile / sweep / reconcile.py                  merge_sweep_gate.decide              planner-oauth      1
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py triage_unrepaired.listed_on          planner-oauth      1
portico              Reconcile / sweep / proof_overdue_act.py          proof_overdue._linear_lane_proofs    planner-oauth      1
portico              Reconcile / sweep / proof_overdue_act.py          proof_overdue._viewer_id             planner-oauth      1
atlas                UNKNOWN                                           UNKNOWN                              UNKNOWN       UNKNOWN
deltasolv            UNKNOWN                                           UNKNOWN                              UNKNOWN       UNKNOWN
--------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Reconcile / sweep / reconcile.py                  TOTAL                                                 146
agent-bureau         Reconcile / sweep / reconcile.py                  TOTAL                                                 125
portico              Reconcile / sweep / reconcile.py                  TOTAL                                                  74
delete-sandbox       Reconcile / sweep / reconcile.py                  TOTAL                                                  48
handover-sandbox     Reconcile / sweep / reconcile.py                  TOTAL                                                  48
foundry              Reconcile / sweep / reconcile.py                  TOTAL                                                  46
agent-bureau         Agent Plan / plan / linear_ops.py                 TOTAL                                                  45
foundry              Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                  43
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                  40
agent-bureau-demo    Reconcile / sweep / reconcile.py                  TOTAL                                                  32
bureau-pipeline      Alarm Repair / select / alarm_repair.py           TOTAL                                                  30
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             TOTAL                                                  30
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                  22
bureau-pipeline      Hygiene / keep / hygiene.py                       TOTAL                                                  22
onboard-sandbox-6    Reconcile / sweep / reconcile.py                  TOTAL                                                  21
portico              Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                  20
pause-sandbox        Reconcile / sweep / reconcile.py                  TOTAL                                                  18
delete-sandbox       Reconcile / sweep / proof_dispatch.py             TOTAL                                                  16
foundry              Reconcile / sweep / proof_dispatch.py             TOTAL                                                  16
handover-sandbox     Reconcile / sweep / proof_dispatch.py             TOTAL                                                  16
bureau-pipeline      Agent Task / execute / linear_ops.py              TOTAL                                                  15
agent-bureau         Agent Plan / plan / plan_child_verdicts.py        TOTAL                                                  14
agent-bureau         Reconcile / sweep / proof_dispatch.py             TOTAL                                                  13
bureau-pipeline      Agent Fix / fix / linear_ops.py                   TOTAL                                                  13
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py TOTAL                                                  13
bureau-pipeline      Agent Plan / plan / planning_route.py             TOTAL                                                  12
onboard-sandbox-6    Reconcile / sweep / proof_dispatch.py             TOTAL                                                  12
pause-sandbox        Reconcile / sweep / proof_dispatch.py             TOTAL                                                  12
agent-bureau         Agent Task / execute / linear_ops.py              TOTAL                                                  10
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   9
agent-bureau-demo    Agent Task / execute / linear_ops.py              TOTAL                                                   8
foundry              Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   8
portico              Reconcile / sweep / proof_dispatch.py             TOTAL                                                   8
bureau-pipeline      Agent Fix / fix / hold.py                         TOTAL                                                   7
bureau-pipeline      Triage Repair / select / triage_repair.py         TOTAL                                                   6
bureau-pipeline      Linear Sync / card-done / linear_ops.py           TOTAL                                                   5
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             TOTAL                                                   5
agent-bureau         Agent Plan / plan / validate_card.py              TOTAL                                                   4
bureau-pipeline      Agent Fix / fix / turn_budget.py                  TOTAL                                                   4
bureau-pipeline      Agent Plan / plan / answer_into_card.py           TOTAL                                                   4
bureau-pipeline      Alarm Repair / repair / -                         TOTAL                                                   4
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           TOTAL                                                   4
bureau-pipeline      QA Review / review / design_answer.py             TOTAL                                                   4
bureau-pipeline      Reconcile / sweep / green_light_reply.py          TOTAL                                                   4
delete-sandbox       Reconcile / sweep / green_light_reply.py          TOTAL                                                   4
delete-sandbox       Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   4
delete-sandbox       Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                   4
foundry              Reconcile / sweep / green_light_reply.py          TOTAL                                                   4
handover-sandbox     Reconcile / sweep / green_light_reply.py          TOTAL                                                   4
handover-sandbox     Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   4
handover-sandbox     Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                   4
portico              Reconcile / sweep / green_light_reply.py          TOTAL                                                   4
agent-bureau         Reconcile / sweep / green_light_reply.py          TOTAL                                                   3
agent-bureau         Release train / plan / release_train.py           TOTAL                                                   3
agent-bureau-demo    Reconcile / sweep / green_light_reply.py          TOTAL                                                   3
agent-bureau-demo    Reconcile / sweep / proof_dispatch.py             TOTAL                                                   3
agent-bureau-demo    Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   3
agent-bureau-demo    Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                   3
onboard-sandbox-6    Reconcile / sweep / green_light_reply.py          TOTAL                                                   3
onboard-sandbox-6    Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   3
onboard-sandbox-6    Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                   3
pause-sandbox        Reconcile / sweep / green_light_reply.py          TOTAL                                                   3
pause-sandbox        Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   3
pause-sandbox        Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                   3
agent-bureau         Agent Fix / fix / linear_ops.py                   TOTAL                                                   2
agent-bureau         Agent Fix / fix / turn_budget.py                  TOTAL                                                   2
agent-bureau         Agent Plan / plan / plan_proof_reach.py           TOTAL                                                   2
agent-bureau         Agent Task / execute / spoken_thread.py           TOTAL                                                   2
agent-bureau         QA Review / review / design_answer.py             TOTAL                                                   2
agent-bureau         QA Review / review / linear_ops.py                TOTAL                                                   2
agent-bureau         Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   2
agent-bureau-demo    Agent Task / execute / dedupe_dispatch.py         TOTAL                                                   2
agent-bureau-demo    Agent Task / execute / spoken_thread.py           TOTAL                                                   2
bureau-pipeline      Agent Plan / plan / dedupe_dispatch.py            TOTAL                                                   2
bureau-pipeline      Agent Plan / plan / linear_ops.py                 TOTAL                                                   2
bureau-pipeline      Agent Plan / plan / planner_allowance.py          TOTAL                                                   2
bureau-pipeline      Agent Plan / plan / validate_card.py              TOTAL                                                   2
bureau-pipeline      Agent Task / execute / design_answer.py           TOTAL                                                   2
bureau-pipeline      Hygiene / read / hygiene.py                       TOTAL                                                   2
bureau-pipeline      Integration Harness / harness / __main__.py       TOTAL                                                   2
bureau-pipeline      Promote Channel / promote / release_linear.py     TOTAL                                                   2
portico              Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   2
agent-bureau         Agent Plan / plan / planner_allowance.py          TOTAL                                                   1
agent-bureau         Agent Plan / plan / planning_route.py             TOTAL                                                   1
agent-bureau         Agent Plan / plan / review_rerun.py               TOTAL                                                   1
agent-bureau         Agent Plan / plan / spoken_thread.py              TOTAL                                                   1
agent-bureau         Linear Sync / card-done / linear_ops.py           TOTAL                                                   1
agent-bureau         Merge Gate / evaluate / linear_ops.py             TOTAL                                                   1
agent-bureau         Pipeline Medic / classify / medic_retry.py        TOTAL                                                   1
agent-bureau         QA Review / review / card_snapshot.py             TOTAL                                                   1
agent-bureau         Release train / release / release_train.py        TOTAL                                                   1
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         TOTAL                                                   1
bureau-pipeline      Agent Task / execute / spoken_thread.py           TOTAL                                                   1
bureau-pipeline      Pipeline Medic / classify / medic_retry.py        TOTAL                                                   1
bureau-pipeline      QA Review / review / linear_ops.py                TOTAL                                                   1

door answers, last 1h — per reader and bucket
repo                 reader                                            budget         served cards/not-found cards/older-than-needed cards/stale cards/thread-incomplete dependents/missing-field
-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Reconcile / sweep / reconcile.py                  planner-oauth      83               0                       0           0                       0                        1
bureau-pipeline      Agent Task / execute / linear_ops.py              fleet              57               0                      20           1                       0                        0
agent-bureau         Reconcile / sweep / reconcile.py                  planner-oauth      54               0                       0           0                       0                        2
foundry              Reconcile / sweep / reconcile.py                  planner-oauth      39               0                       0           0                       0                        0
portico              Reconcile / sweep / reconcile.py                  planner-oauth      36               0                       0           0                       0                        0
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          planner-oauth      35               0                       0           0                       0                        0
agent-bureau-demo    Reconcile / sweep / reconcile.py                  planner-oauth      22               0                       0           0                       0                        0
agent-bureau         Agent Task / execute / linear_ops.py              fleet              18               0                       0           2                       0                        0
foundry              Reconcile / sweep / proof_overdue_sweep.py        planner-oauth      18               0                       0           5                       0                        0
agent-bureau-demo    Agent Task / execute / linear_ops.py              fleet              17               0                       0           0                       0                        0
bureau-pipeline      Agent Plan / plan / planning_route.py             planner-oauth      16               0                       6           0                       0                        0
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             planner-oauth      16               0                       0           0                       0                        0
bureau-pipeline      Alarm Repair / select / alarm_repair.py           planner-oauth      14              28                       0           0                       0                        0
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        planner-oauth      14               0                       0           0                       0                        0
agent-bureau         Agent Plan / plan / plan_child_verdicts.py        planner-oauth      13               0                       0           0                       0                        0
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           planner-oauth      12               0                       2           0                       0                        0
foundry              Reconcile / sweep / proof_dispatch.py             planner-oauth      12               0                       0           0                       0                        0
agent-bureau         Reconcile / sweep / proof_dispatch.py             planner-oauth      10               0                       0           0                       0                        0
agent-bureau         Agent Plan / plan / linear_ops.py                 planner-oauth       9               0                       0           5                       0                        0
bureau-pipeline      Agent Fix / fix / linear_ops.py                   fleet               9               0                       0           0                       0                        0
agent-bureau         Reconcile / sweep / proof_overdue_sweep.py        planner-oauth       8               0                       0           0                       0                        0
bureau-pipeline      Agent Plan / plan / planning_classify.py          planner-oauth       8               0                       0           0                       0                        0
foundry              Reconcile / sweep / proof_overdue_act.py          planner-oauth       8               0                       0           0                       0                        0
portico              Reconcile / sweep / proof_overdue_sweep.py        planner-oauth       8               0                       0           0                       0                        0
bureau-pipeline      Agent Fix / fix / hold.py                         fleet               6               0                       3           0                       0                        0
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py planner-oauth       6               0                       4           0                       0                        0
agent-bureau         Reconcile / sweep / proof_overdue_act.py          planner-oauth       5               0                       0           0                       0                        0
bureau-pipeline      Linear Sync / card-done / linear_ops.py           fleet               5               0                       0           0                       0                        0
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             fleet               5               0                       0           0                       0                        0
agent-bureau         Pipeline Medic / classify / medic_retry.py        fleet               4               0                       1           0                       0                        0
bureau-pipeline      QA Review / review / design_answer.py             fleet               4               0                       0           0                       0                        0
bureau-pipeline      QA Review / review / linear_ops.py                fleet               4               0                       0           0                       0                        0
portico              Reconcile / sweep / proof_dispatch.py             planner-oauth       4               0                       0           0                       0                        0
portico              Reconcile / sweep / proof_overdue_act.py          planner-oauth       4               0                       0           0                       0                        0
agent-bureau         Pipeline Medic / diagnose / linear_ops.py         fleet               3               0                       0           0                       0                        0
agent-bureau-demo    Reconcile / sweep / proof_dispatch.py             planner-oauth       3               0                       0           0                       0                        0
agent-bureau-demo    Reconcile / sweep / proof_overdue_act.py          planner-oauth       3               0                       0           0                       0                        0
agent-bureau-demo    Reconcile / sweep / proof_overdue_sweep.py        planner-oauth       3               0                       0           0                       0                        0
bureau-pipeline      Agent Task / execute / agent_task_snapshot.py     fleet               3               0                       0           0                       0                        0
bureau-pipeline      Triage Repair / select / triage_repair.py         planner-oauth       3               0                       0           0                       0                        0
agent-bureau         Agent Fix / fix / hold.py                         fleet               2               0                       0           0                       0                        0
agent-bureau         Agent Fix / fix / linear_ops.py                   fleet               2               0                       0           0                       0                        0
agent-bureau         Agent Plan / plan / planning_route.py             planner-oauth       2               0                       0           0                       0                        0
agent-bureau         Agent Task / execute / agent_task_snapshot.py     fleet               2               0                       0           0                       0                        0
agent-bureau         Agent Task / execute / dedupe_dispatch.py         fleet               2               0                       0           0                       0                        0
agent-bureau         QA Review / review / design_answer.py             fleet               2               0                       0           0                       0                        0
agent-bureau         QA Review / review / linear_ops.py                fleet               2               0                       0           0                       0                        0
agent-bureau         Verify / verify / linear_ops.py                   fleet               2               0                       0           0                       0                        0
agent-bureau-demo    Agent Task / execute / agent_task_snapshot.py     fleet               2               0                       0           0                       0                        0
agent-bureau-demo    Agent Task / execute / dedupe_dispatch.py         fleet               2               0                       2           0                       0                        0
bureau-pipeline      Agent Plan / plan / answer_into_card.py           planner-oauth       2               0                       0           0                       0                        0
bureau-pipeline      Agent Plan / plan / dedupe_dispatch.py            planner-oauth       2               0                       2           0                       0                        0
bureau-pipeline      Agent Plan / plan / linear_ops.py                 planner-oauth       2               0                       2           0                       0                        0
bureau-pipeline      Alarm Repair / repair / -                         planner-oauth       2               0                       2           0                       0                        0
bureau-pipeline      Hygiene / keep / hygiene.py                       undeclared          2               0                       0           0                       0                        0
agent-bureau         Agent Plan / plan / dedupe_dispatch.py            planner-oauth       1               0                       0           0                       0                        0
agent-bureau         Agent Plan / plan / proof_and_demo.py             planner-oauth       1               0                       0           0                       0                        0
agent-bureau         Agent Plan / plan / spoken_thread.py              planner-oauth       1               0                       0           0                       0                        0
agent-bureau         Agent Plan / publish / linear_ops.py              planner-oauth       1               0                       0           0                       0                        0
agent-bureau         Linear Sync / card-done / linear_ops.py           fleet               1               0                       0           0                       0                        0
agent-bureau         Merge Gate / evaluate / linear_ops.py             fleet               1               0                       0           0                       0                        0
agent-bureau         Pipeline Medic / diagnose / medic_retry.py        fleet               1               0                       0           0                       0                        0
bureau-pipeline      Hygiene / summary / hygiene.py                    undeclared          1               0                       0           0                       0                        0
bureau-pipeline      Pipeline Medic / backoff / linear_ops.py          fleet               1               0                       0           0                       0                        0
bureau-pipeline      Pipeline Medic / classify / medic_retry.py        fleet               1               0                       1           0                       0                        0
agent-bureau         Linear Sync / conflict-sweep / reconcile.py       fleet               0               0                       0           0                       0                        0
agent-bureau         QA Review / review / card_snapshot.py             fleet               0               0                       0           0                       1                        0
bureau-pipeline      Agent Task / execute / -c                         fleet               0               0                       0           0                       0                        0
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         fleet               0               0                       1           0                       0                        0
bureau-pipeline      Linear Sync / conflict-sweep / reconcile.py       fleet               0               0                       0           0                       0                        0
atlas                UNKNOWN                                           UNKNOWN       UNKNOWN         UNKNOWN                 UNKNOWN     UNKNOWN                 UNKNOWN                  UNKNOWN
deltasolv            UNKNOWN                                           UNKNOWN       UNKNOWN         UNKNOWN                 UNKNOWN     UNKNOWN                 UNKNOWN                  UNKNOWN
-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
```
