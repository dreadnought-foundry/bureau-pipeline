# PROOF record — DRE-9177: PROOF: the check refusing new direct Linear reads runs on main, the five readers that fell back on 2026-11-03 read through the door, and the budget check reads a whole hour (epic: part one of the Linear switch-off, whose id no Linear command this run holds reads)

**Status: FAIL.**

## How this was recorded

- Run: Proof Task run 46751008756, https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/46751008756, started 2026-12-01 13:38:02 PT. It was dispatched as a timed re-run after not-before 2026-12-01 13:00 PT at `5a47ab5`. The branch `agent/DRE-9177-proof-record` was on the remote at `5a47ab5`, so this run checked it out, merged `main` into it and amended the record. Every row was read again.
- The record's first run was Proof Task run 46687379585, started 2026-12-01 08:07 PT, at `main` and `stable` `34736c14`. It found no window closed yet and stamped its waiting rows `[not-before=2026-12-01T13:00:00-08:00]`.
- Commits observed: the released commit, the `stable` tag, at `44131864be77037a7accf2cc60f5159a96126d3b`, where the budget check ran. `main` at `a18d9ff29d3764645953433178fd6c36a7216f74` (committed 2026-12-01 13:28:26 PT) when this run started. The ledger check ran at `f51af44f1cf687ee2f028eaeae295e97498183da`, `main` at the window's end.
- The run read GitHub between 2026-12-01 13:39 PT and 13:55 PT. Every time below is Pacific (PST, UTC−8). The exceptions are the window's UTC name, which the card asks for, and log lines quoted as GitHub stamped them.
- `proof local run:` none. `PROOF_LOCAL_STATUS` was `none`, and no criterion is a `Local screen:` row.
- The epic: this card's parent is not read. No Linear command this run holds prints a card's parent, as the first run found.

### Live and the window

| Card | `state-of` | Pull request (head branch) | `mergedAt` (UTC) | In PT |
| -- | -- | -- | -- | -- |
| DRE-9164 | Done | bureau-pipeline #1494 (`agent/DRE-9164-linear-reads-check`) | 2026-11-06T00:17:16Z | 2026-11-05 16:17:16 PT |
| DRE-9165 | Done | bureau-pipeline #1493 (`agent/DRE-9165-budget-window-whole`) | 2026-11-05T23:06:43Z | 2026-11-05 15:06:43 PT |
| DRE-9166 | Done | agent-bureau #4746 (`agent/DRE-9166-read-door-more-callers`) | 2026-11-06T11:34:41Z | 2026-11-06 03:34:41 PT |
| DRE-9167 | Done | agent-bureau #4749 (`agent/DRE-9167-finished-card-fill`) | 2026-11-06T12:39:22Z | 2026-11-06 04:39:22 PT |
| DRE-9168 | Done | bureau-pipeline #1496 (`agent/DRE-9168-read-token-broker`) | 2026-11-06T01:04:23Z | 2026-11-05 17:04:23 PT |
| DRE-9169 | Done | bureau-pipeline #1498 (`agent/DRE-9169-plan-read-broker`) | 2026-11-06T02:45:51Z | 2026-11-05 18:45:51 PT |
| DRE-9170 | Done | bureau-pipeline #1500 (`agent/DRE-9170-pr-run-states-dependents`) | 2026-11-06T12:19:59Z | 2026-11-06 04:19:59 PT |
| DRE-9171 | Done | bureau-pipeline #1495 (`agent/DRE-9171-kept-write-reads`) | 2026-11-06T00:53:06Z | 2026-11-05 16:53:06 PT |
| DRE-9172 | Done | bureau-pipeline #1497 (`agent/DRE-9172-viewer-reads-kept`) | 2026-11-06T01:17:50Z | 2026-11-05 17:17:50 PT |
| DRE-9176 | Done | no pull request; the second dry run, quoted from the operator's comment | — | 2026-11-30 6:00:44 PM to 6:02:06 PM PT |

- Each pull request was read in this run with `GH_TOKEN=$GH_READ_TOKEN gh pr list --repo dreadnought-foundry/<repo> --state merged --search DRE-<n> --json number,url,headRefName,mergedAt` and taken as the one whose head branch opens `agent/DRE-<n>-`. Each state was read in this run with `linear_ops.py state-of DRE-<n>`.
- DRE-9176's time is from its comment read in this run with `linear_ops.py dump-comments DRE-9176`, the table row “| Second dry run | `make console-task TASK=finished_card_fill ARGS="--dry-run"` | 6:00:44 PM to 6:02:06 PM | 0 |”, under the heading “The runs, all on `1.6.774 · 80fb509f8`, under AWS profile `dreadnought`”, in the table headed “Time (PT, 2026-11-30)”. Its output line: “finished-card-fill: field=updatedAt,createdAt,id,priority,labels,inverseRelations selected=3 filled=0 unfilled=0 mode=dry-run”.
- **Live: 2026-11-30 18:02:06 PT** (2026-12-01T02:02:06Z, a Monday). It is the newest of the ten times, the second dry run, taken at its end, when the operator's fill had finished.
- **The Observe after line's time: 2026-11-07 04:39:22 PT** (a Saturday). The line reads “1 day after release”, and release is the newest merge of the build cards' pull requests, DRE-9167's at 2026-11-06 04:39:22 PT.
- **The start time: 2026-11-30 18:02:06 PT, which is Live.** Live is the later of the two, by 23 days.
- **The window: Tuesday 2026-12-01 10:00 to 11:00 PT, 2026-12-01T18:00:00Z to 19:00:00Z.** It begins after the start time, ends on the hour between 11:00 and 17:00 PT on a weekday, and ended 2 hours 38 minutes before this run started. The next qualifying hour, 11:00 to 12:00 PT, could be read only from 14:00 PT.
- No time in this record is read off Linear's `completedAt`.

## Identities

- **GitHub, observed: `GH_READ_TOKEN`.** Every GitHub read in this record was made as this token (`GH_TOKEN=$GH_READ_TOKEN gh …`): `gh pr list`, `gh api` for runs by window, by `head_sha`, by workflow and for commits, `gh run view --json` and `gh run view --log`, and the budget check's own `gh` calls. It read bureau-pipeline and agent-bureau, both in dreadnought-foundry.
  - The refused write: `GH_TOKEN=$GH_READ_TOKEN gh api -X POST repos/dreadnought-foundry/bureau-pipeline/git/refs -f ref="refs/heads/proof-write-probe-46751008756" -f sha=a18d9ff29d3764645953433178fd6c36a7216f74`, made at 2026-12-01 13:44:35 PT. GitHub answered `{"message":"Resource not accessible by integration","documentation_url":"https://docs.github.com/rest/git/refs#create-a-reference","status":"403"}` (`gh: Resource not accessible by integration (HTTP 403)`).
- **GitHub, written: `GH_TOKEN`.** Used only to push this record's branch. It made no observation and touched no pull request.
- **Linear: `LINEAR_API_KEY`.** Used for reads and this run's own heartbeats and marker, and nothing else. The reads: `state-of` for DRE-9164 to DRE-9172 and DRE-9176, and `dump-comments` for DRE-9176. The writes: the `⏳ n/5` heartbeats and the `actor` marker on DRE-9177. Each `state-of` and each heartbeat printed `linear-calls: 1 request(s) this run`. The `dump-comments` was served by the read door (`linear-door: reader="Proof Task / execute / linear_ops.py" served=1 fallbacks=-`) and printed no `linear-calls:` line. The pre-push name guard (`name_redact.py`, `name_roster._linear_users`) read Linear once on each of the run's two pushes, printing `linear-calls: 1 request(s) this run`. linear requests: 18 of 40, counting the second push's guard read, the `⏳ 5/5` heartbeat and the `actor` marker made after this record was committed, at one request each.
- **aws: none.** This repo provides no proof role, and no row needed one.
- **Console proof-reader: none.** No criterion is a `Sandbox press:` row, and this checkout holds no `scripts/console_proof_reader.py`. No press was made, and no scratch state was created.

## Criteria

| Criterion | Result |
| -- | -- |
| Live: the record names, for every build card, its `state-of` reading and its merged pull request with the `mergedAt` time in PT from `gh pr list … --json number,url,headRefName,mergedAt`; for the operator's fill card DRE-9176, its `state-of` reading and the second dry run's time in PT quoted from the operator's comment read with `dump-comments`; Live, the newest of those; the time this card's Observe after line gives; the start time, the later of that time and Live, saying which one it is; and the window it derived, which begins at or after the start time. No time in the record is attributed to Linear's `completedAt`. | Met. The window is **Tuesday 2026-12-01 10:00 to 11:00 PT** (2026-12-01T18:00:00Z to 19:00:00Z), the newest hour that ends on the hour between 11:00 and 17:00 PT on a weekday, begins at or after the start time, and ended at least two hours before this run read it (the run started at 13:38 PT, so the newest qualifying end was 11:00 PT). The start time is **Live, 2026-11-30 18:02:06 PT**, the end of DRE-9176's second dry run, which is later than the Observe after line's 2026-11-07 04:39:22 PT by 23 days. All ten cards read `Done` with `state-of` in this run, and the nine build cards' pull requests and `mergedAt` times, read again with `gh pr list … --json number,url,headRefName,mergedAt`, are the table under “Live and the window” above. DRE-9176's second dry run is quoted from `dump-comments DRE-9176`: “| Second dry run | `make console-task TASK=finished_card_fill ARGS="--dry-run"` | 6:00:44 PM to 6:02:06 PM | 0 |”. No time in this record is read off Linear's `completedAt`. |
| The gate on pull requests: of the bureau-pipeline pull requests merged after Live, the newest three each had a Pipeline Tests run on the `pull_request` event at their final head commit that ran the job DRE-9164 added for the check, job id `linear-reads-check`, shown as `linear reads check`, and that job concluded `success`, read with `gh run view <run id> --json jobs` and quoted with the run id, the job's name and conclusion, the pull request and the head commit. A run with no job of that name is not such a run. Fewer than three such pull requests since Live is Not observed, never met. A run on a push to `main` is not read for this row: DRE-9164's push run refuses nothing. | Met. The newest three bureau-pipeline pull requests merged after Live, read with `gh pr list --repo dreadnought-foundry/bureau-pipeline --state merged --json number,headRefName,mergedAt,headRefOid`, are #1550, #1548 and #1543. Each run was found with `gh api "repos/dreadnought-foundry/bureau-pipeline/actions/runs?head_sha=<head>&event=pull_request"` and read with `gh run view <run id> --json jobs,headSha,event`. **#1550** (`dependabot/pip/pip-minor-patch-3e08f12360`, merged 2026-12-01 13:28:27 PT), head `e1cbf3556a9c135b260ed3d53f9fa4b20f944948`: Pipeline Tests run 46744993779, `event=pull_request`, `headSha` the same, created 13:05:36 PT, job “linear reads check” conclusion `success`. **#1548** (`agent/DRE-9503-steady-gate-set`, merged 12:54:27 PT), head `00a8d6cebb7ba69b2729371d7d0e631ccfbefc5e`: run 46738343249, `event=pull_request`, created 12:29:49 PT, job “linear reads check” conclusion `success`. **#1543** (`agent/DRE-9468-sibling-read-token`, merged 12:17:08 PT), head `c0d677e8c325098e9523b23296adef3ab966a99e`: run 46730171529, `event=pull_request`, created 11:46:43 PT, job “linear reads check” conclusion `success`. The next one, #1546 (head `1a5ad8be`), also had one: run 46729475221, “linear reads check” `success`. The job is id `linear-reads-check` in `.github/workflows/tests.yml` at line 674. No push run was read. |
| The ledger on `main`: the run executes `python3 scripts/check_linear_reads.py` itself, with no `--base`, at the newest `main` commit at the window's end, and quotes the commit and the command's whole output. Its summary counts 0 new and 0 gone, and its listed count plus its pending count equals the number of rows in `config/linear-direct-reads.json` at that commit. The record says this reading shows the ledger lists `main`'s reads and is not evidence that a new read is refused, which the row above and DRE-9164's tests carry. It states that the `kept` rows are exactly those naming DRE-9171 and DRE-9172, and the one row naming DRE-9164, `plan_initiative_context.fetch`. | Not met. wording-only: seen “linear-reads-check: 149 read site(s) found, 149 listed (51 kept), 3 pending, 0 new, 0 gone” — differs: the `kept` rows are not exactly those naming DRE-9171 and DRE-9172 and the one naming DRE-9164. Of the 54 `kept` rows in `config/linear-direct-reads.json` at the commit, 6 name DRE-9171, 4 name DRE-9172, 1 names DRE-9164 (`plan_initiative_context.fetch`) and 43 name DRE-9306, which sorted the ledger's move rows after Live (bureau-pipeline #1534, `agent/DRE-9306-direct-reads-sort`, merged 2026-12-01 08:12:29 PT), a later shipped decision. The rest of the row was seen as worded. The run executed `python3 scripts/check_linear_reads.py`, with no `--base`, at `f51af44f1cf687ee2f028eaeae295e97498183da` (the merge of #1538 at 10:52:59 PT, the newest `main` commit at the window's 11:00 PT end, read with `gh api "repos/dreadnought-foundry/bureau-pipeline/commits?sha=main&until=2026-12-01T19:00:00Z"`). It exited 0, and its whole output is quoted under “The ledger check's whole output” below. Its summary counts 0 new and 0 gone, and 149 listed plus 3 pending is 152, the number of rows in the file at that commit. This reading shows the ledger lists `main`'s reads. It is not evidence that a new read is refused, which the row above and DRE-9164's tests carry. The DRE-9171 rows: `linear_ops._clobbered_terminal_state`, `_comment_look`, `find_open`, `find_open_prefix`, `get_issue`, `landed`. The DRE-9172 rows: `check_linear_identities.viewer_of`, `linear_ops.viewer_id`, `operator_do._linear_user`, `planner_allowance.read`. |
| The budget check reads the whole hour, inside the run's ceiling: the run executes `timeout 540 python3 scripts/check_linear_budget.py --hours 1 --end <window end> --repo bureau-pipeline --deadline 480` at the released commit, and quotes the command, its start and end times in PT, its exit code and its whole stdout. It exits 0 inside the 540 seconds, its spend table's footer carries no `stopped at the deadline` note, and its in-progress line reads `runs in progress, not read: none`. The count on its runs-listed line, `runs listed, 1h to <window end>: bureau-pipeline <count>`, equals the `total_count` GitHub gives for the same hour, read with `gh api "repos/dreadnought-foundry/bureau-pipeline/actions/runs?created=<window start>..<window end less one second>&per_page=1" --jq .total_count`, both quoted. GitHub's `created` range includes both its ends while the budget check keeps runs created before the window's end, so the range stops one second short of the end (for the hour ending 19:00 UTC, `created=2026-11-04T18:00:00Z..2026-11-04T18:59:59Z`), the same range DRE-9165 asks GitHub for. Then a run created in the very second the window ends is in neither count. `total_count` is the number compared, never the length of a returned page, which is at most 30 runs without `--paginate`. | Met. The run executed `GH_TOKEN=$GH_READ_TOKEN timeout 540 python3 scripts/check_linear_budget.py --hours 1 --end 2026-12-01T19:00:00Z --repo bureau-pipeline --deadline 480` at the released commit, the `stable` tag `44131864be77037a7accf2cc60f5159a96126d3b`, from 2026-12-01 13:39:24 PT to 13:41:02 PT. It exited 0, inside the 540 seconds. Its whole stdout is quoted under “The budget check's whole output” below, and its one stderr line was “budget-check: bureau-pipeline 358 run log(s) read in 93.5s”. Its spend table's footer, “TOTAL 124 790 (239 run(s) empty log: no job ran)”, carries no `stopped at the deadline` note, and its in-progress line reads “runs in progress, not read: none”. Its runs-listed line reads “runs listed, 1h to 2026-12-01T19:00:00Z: bureau-pipeline 358”. `GH_TOKEN=$GH_READ_TOKEN gh api "repos/dreadnought-foundry/bureau-pipeline/actions/runs?created=2026-12-01T18:00:00Z..2026-12-01T18:59:59Z&per_page=1" --jq .total_count` printed `358`. The two counts are equal. |
| Hygiene: every Hygiene run in the window whose `keep` job ran carries, in its `keep` legs, a `linear-door:` line for `reader="Hygiene / keep / hygiene.py"` with `served=` at least 1, and no Hygiene run in the window carries a `read-fallback:` line with `reason=refused`. The record lists every Hygiene run in the window by run id and says, from `gh run view <run id> --json jobs`, whether its `keep` job ran. A run whose `keep` job was skipped, because its `read` job found no work (`if: needs.read.outputs.go == 'true'` in `hygiene.yml`), has no `keep` line to read: the record quotes its `read` job's `linear-door:` line for `reader="Hygiene / read / hygiene.py"`, or says it has none, and that run counts neither for nor against the row. For each run whose `keep` job ran, the record quotes one `keep` `linear-door:` line with its run id, and the same log's `read-door: mode on` line as the positive control. When no Hygiene run in the window ran its `keep` job, the run reads the newest Hygiene run after Live whose `keep` job ran instead, and says so. With none since Live the row is Not observed. | Met. The window holds one Hygiene run, listed with `gh api --paginate "repos/dreadnought-foundry/bureau-pipeline/actions/runs?created=2026-12-01T18:00:00Z..2026-12-01T18:59:59Z&per_page=100"`: **46718794937** (`schedule`, created 10:47:15 PT, `success`). `gh run view 46718794937 --json jobs` shows its `keep` job ran, in three legs: “Keep dreadnought-foundry” `success` (10:47:33 to 10:49:29 PT), “Keep DeltaSolv” `success` and “Keep EveryBite” `success`, after “Read the board” `success`. Its `keep` leg “Keep dreadnought-foundry” carries “2026-12-01T18:49:24.8438012Z linear-door: reader="Hygiene / keep / hygiene.py" served=2 fallbacks=- budget=undeclared process=2217@__run_2-e397a6”, and the same leg's log carries the positive control “2026-12-01T18:49:23.0434404Z read-door: mode on (BUREAU_READ=on, read once for this run)”. The run's log, read with `gh run view 46718794937 --log`, holds no `read-fallback:` line and no `reason=refused` text. The DeltaSolv and EveryBite legs printed no `linear-door:` line: each read Linear directly, “linear-read: reader="Hygiene / keep / hygiene.py" site=hygiene.linear count=7 …” and “… count=1 …”. |
| Proof Task: the newest completed Proof Task or Proof Shadow run that started after Live, other than this proof's own run, carries a `linear-door:` line with `reader="Proof Task / …"` or `"Proof Shadow / …"` and `served=` at least 1, and no `read-fallback:` line with `reason=refused`, quoted with its run id. | Met. Proof Task run **46748418976** (DRE-8905's record, started 2026-12-01 13:24:07 PT, completed `success` at 13:35:16 PT) is the newest completed Proof Task or Proof Shadow run that started after Live, other than this proof's own runs. The only newer one is this run, 46751008756, and Proof Shadow's newest run was created on 2026-11-08, before Live. Read with `gh run view 46748418976 --log`, it printed 9 `linear-door:` lines, all `served=1 fallbacks=-`, for example “2026-12-01T21:24:34.0036798Z linear-door: reader="Proof Task / execute / linear_ops.py" served=1 fallbacks=- budget=fleet process=2608@attempt-b92f41” and “2026-12-01T21:24:33.1451055Z linear-door: reader="Proof Task / execute / spoken_thread.py" served=1 fallbacks=- budget=fleet process=2600@ctx-7b913e”. It printed no `read-fallback:` line, and its log holds no `reason=refused` text. |
| Linear Sync: of the Linear Sync runs on the `pull_request` event created after Live whose head branch names a card the way DRE-9170's contract reads it (`agent/DRE-<n>-<slug>` or `repair/DRE-<n>-<slug>`), each read with `gh run view <run id> --json event,headBranch,createdAt` and quoted, the newest three each carry `linear-door:` lines for `reader="Linear Sync / card-done / linear_ops.py"` and `reader="Linear Sync / card-done / merge_sweep_gate.py"` with `served=` at least 1, and no `read-fallback:` line with `reason=pull-request`, quoted with their run ids. A Linear Sync run for a pull request whose head branch names no card, such as dependabot's, is not read for this row: DRE-9170 keeps refusing its reads by design, so its `reason=pull-request` fallback is expected and is not a finding. The record lists each such run it passed over by run id and head branch. Fewer than three card-branch runs since Live is Not observed, never met. | Not met. wording-only: seen “linear-door: reader="Linear Sync / card-done / linear_ops.py" served=1 fallbacks=- budget=fleet process=2343@__run_2-11635b” and no `read-fallback:` line, in the newest of the three card-branch runs and the same kind of line in the other two — differs: no run carries a `reader="Linear Sync / card-done / merge_sweep_gate.py"` line, because DRE-9254 (bureau-pipeline #1516, merged 2026-11-12 17:03:01 PT) moved `merge_sweep_gate.py` out of Linear Sync into the Reconcile pass, a later shipped decision. `.github/workflows/linear-sync.yml` at `a18d9ff2`, line 232, says “`/cards/<it>/dependents` was `merge_sweep_gate.py`'s, which runs here no longer (DRE-9254)”, and this window's budget output shows its read in Reconcile, “Reconcile / sweep / reconcile.py merge_sweep_gate.decide planner-oauth 1”. The runs, listed with `gh api "repos/dreadnought-foundry/bureau-pipeline/actions/workflows/311319117/runs?created=>2026-12-01T02:02:06Z"` and each read with `gh run view <id> --json event,headBranch,createdAt` and `--log`. Passed over, naming no card: **46749237683**, `event=pull_request headBranch=dependabot/pip/pip-minor-patch-3e08f12360 createdAt=2026-12-01T21:28:32Z` (13:28:32 PT), whose “read-fallback: reader="Linear Sync / card-done / linear_ops.py" read=workflow-states reason=pull-request” is the refusal DRE-9170 keeps by design. The newest three card-branch runs: **46742960926**, `event=pull_request headBranch=agent/DRE-9503-steady-gate-set createdAt=2026-12-01T20:54:33Z` (12:54:33 PT), with the line quoted above. **46735976374**, `event=pull_request headBranch=agent/DRE-9468-sibling-read-token createdAt=2026-12-01T20:17:14Z` (12:17:14 PT), with “linear-door: reader="Linear Sync / card-done / linear_ops.py" served=1 fallbacks=- budget=fleet process=2329@__run_2-dd4f0b”. **46734229750**, `event=pull_request headBranch=agent/DRE-9499-proof-act-rate-limit-skip createdAt=2026-12-01T20:08:06Z` (12:08:06 PT), with “linear-door: reader="Linear Sync / card-done / linear_ops.py" served=1 fallbacks=- budget=fleet process=2346@__run_2-4cdd4d”. None of the three printed a `read-fallback:` line, and none holds the text `reason=pull-request`. Each also carries two `reader="Linear Sync / conflict-sweep / reconcile.py" served=0 fallbacks=-` lines. |
| Proof overdue: of the full Reconcile passes in the window, the record gives the number of passes and of `read-door: read decision=proof-overdue-states` lines, and every such line reads `verdict=FRESH`. No `read-fallback:` line in those passes reads `reason=missing-field`. Any that does is quoted with its run id. | Met. The window holds nine Reconcile runs, each read with `gh run view <id> --log`, and four are full passes, by their own “sweep-scope: full pass (schedule)” line: **46710656864** (created 10:05:20 PT, 9 lines), **46714885554** (10:27:09 PT, 9 lines), **46718282533** (10:44:34 PT, 9 lines) and **46720304947** (10:55:07 PT, 6 lines). That is 4 full passes and 33 `read-door: read decision=proof-overdue-states` lines, and every one reads `verdict=FRESH`, for example “2026-12-01T18:57:13.1403970Z read-door: read decision=proof-overdue-states verdict=FRESH age=39 max-age=900 reason=-” in 46720304947 (ages 35 to 52 seconds, `max-age=900`). The four full passes print no `read-fallback:` line at all, so none reads `reason=missing-field`. The other five are card-done passes scoped to one card (“sweep-scope: card-done DRE-<n> — scoped to its dependents and parent”): 46712991285, 46714314556, 46715473754, 46718386023 and 46719987509. One of them, 46719987509 (DRE-9459, created 10:53:26 PT), printed “2026-12-01T18:53:45.1973884Z read-fallback: reader="Reconcile / sweep / reconcile.py" read=dependents reason=missing-field”, a `dependents` read, not the Proof overdue step's, in a pass that is not full. |
| The planning run's sessions: the newest Agent Plan run that finished after Live carries, from its model steps' processes (the `process=<pid>@<step>-<nonce>` token naming one of the thirteen model steps DRE-9169 wires), at least one `linear-door:` line with `served=` at least 1 and no `read-fallback:` line with `reason=no-token`, quoted with the run id, and the same log's `agent read lines: kept <k>, dropped <d>` line. The record says these lines reach the log through the print step's filter (DRE-9168, DRE-9169), which prints only the planning job's own reader's lines, so they are the sessions' own report about themselves. | Met. Agent Plan run **46740961297** (DRE-9508, created 2026-12-01 12:43:50 PT, finished 13:06:46 PT, concluded `failure`) is the newest Agent Plan run that had finished after Live, read with `gh api "repos/dreadnought-foundry/bureau-pipeline/actions/workflows/311319121/runs"`; no newer run was listed. Read with `gh run view 46740961297 --log`, its print step carries “2026-12-01T21:06:26.8209834Z agent read lines: kept 88, dropped 0”, and the lines just before it come from model steps' processes, for example “2026-12-01T21:06:26.8141127Z linear-door: reader="Agent Plan / plan / linear_ops.py" served=1 fallbacks=- budget=planner-oauth process=3252@claude-5110ba” and “linear-door: reader="Agent Plan / plan / linear_ops.py" served=1 fallbacks=- budget=planner-oauth process=3370@claude-523bea”. `claude` and `prea` are among the thirteen model steps `.github/workflows/plan.yml` names at lines 1504 to 1507. The whole log holds no `no-token` text. The sessions' fallbacks are `reason=stale` (two `claude` and two `prea` processes) and `reason=older-than-needed` (two `claude` processes), for example “read-fallback: reader="Agent Plan / plan / linear_ops.py" read=cards reason=stale”. These lines reach the log through the print step's filter (DRE-9168, DRE-9169), which prints only the planning job's own reader's lines, so they are the sessions' own report about themselves. |
| The hour against the baseline: from the budget output above, which covers bureau-pipeline's window alone, the record gives the window's `read-fallback:` total for bureau-pipeline beside the baseline of 16, and names every reader, read and reason still in its fallback table. It gives the direct-reads total beside the baseline of 318. | Met. From the budget output above, for bureau-pipeline's window alone: **244 `read-fallback:` lines**, “TOTAL 244 fallback(s) in 41 run(s) read in mode on”, beside the baseline of 16. **610 direct Linear reads**, the sum of the direct-reads table's rows (it prints per-reader totals, no grand total), beside the baseline of 318. The window is larger than the baseline's: 358 runs listed against 183. Of the 244, 167 are one Agent Task run's (46714415263, created 10:24:45 PT), 32 Alarm Repair's, 22 Agent Plan's, 14 Groom Replay Gate's, 4 Triage Repair's, 3 Agent Fix's, 1 Reconcile's and 1 Pipeline Medic's. None is a Linear Sync `pull-request`, Proof Task, Proof Shadow or Hygiene `refused`, or Proof overdue `missing-field` fallback, the baseline's five readers. Every row of the fallback table, as reader · read · reason · count: Agent Task / execute / __main__.py · cards · stale · 44; Agent Task / execute / __main__.py · cards · pull-request · 35; Alarm Repair / select / alarm_repair.py · cards · not-found · 28; Agent Task / execute / __main__.py · board · pull-request · 19; Groom Replay Gate / groom / groom_verify_agent.py · search · pull-request · 14; Agent Task / execute / __main__.py · board · malformed · 10; Agent Task / execute / linear_ops.py · cards · older-than-needed · 10; Agent Task / execute / __main__.py · board · refused · 9; Agent Plan / plan / linear_ops.py · cards · older-than-needed · 8; Agent Plan / plan / planning_route.py · cards · older-than-needed · 7; Agent Task / execute / __main__.py · cards · not-found · 6; Agent Task / execute / __main__.py · cards · unavailable · 5; Agent Task / execute / __main__.py · search · pull-request · 5; Agent Task / execute / __main__.py · dependents · pull-request · 4; Triage Repair / unrepaired / triage_unrepaired.py · cards · older-than-needed · 4; Agent Fix / fix / hold.py · cards · older-than-needed · 3; Agent Task / execute / __main__.py · board · stale · 3; Agent Task / execute / __main__.py · board · throttled · 3; Agent Task / execute / __main__.py · board · unavailable · 3; Agent Plan / plan / dedupe_dispatch.py · cards · older-than-needed · 2; Agent Task / execute / __main__.py · board · pipeline-ref-mismatch · 2; Alarm Repair / repair / - · cards · older-than-needed · 2; Alarm Repair / repair / alarm_repair.py · cards · older-than-needed · 2; Agent Plan / plan / escalation_answers.py · cards · thread-incomplete · 1; Agent Plan / plan / plan_bound.py · cards · thread-incomplete · 1; Agent Plan / plan / planning_route.py · cards · missing-field · 1; Agent Plan / plan / proof_and_demo.py · cards · older-than-needed · 1; Agent Plan / plan / spoken_thread.py · cards · older-than-needed · 1; Agent Task / execute / __main__.py · board · closed · 1; Agent Task / execute / __main__.py · board · lane-not-held · 1; Agent Task / execute / __main__.py · board · no-token · 1; Agent Task / execute / __main__.py · board · timeout · 1; Agent Task / execute / __main__.py · cards · malformed · 1; Agent Task / execute / __main__.py · cards · thread-incomplete · 1; Agent Task / execute / __main__.py · dependents · malformed · 1; Agent Task / execute / dedupe_dispatch.py · cards · older-than-needed · 1; Agent Task / execute / linear_ops.py · cards · stale · 1; Pipeline Medic / classify / medic_retry.py · cards · older-than-needed · 1; Reconcile / sweep / reconcile.py · dependents · missing-field · 1. |

## The ledger check's whole output

`python3 scripts/check_linear_reads.py` at `f51af44f1cf687ee2f028eaeae295e97498183da`, exit 0:

```
linear-reads-check: 149 read site(s) found, 149 listed (51 kept), 3 pending, 0 new, 0 gone
linear-reads-check: pending linear_ops._comment_look
linear-reads-check: pending reconcile._live_queued_card
linear-reads-check: pending reconcile._unrouted_watchdog_cards
```

## The budget check's whole output

`GH_TOKEN=$GH_READ_TOKEN timeout 540 python3 scripts/check_linear_budget.py --hours 1 --end 2026-12-01T19:00:00Z --repo bureau-pipeline --deadline 480` at `44131864be77037a7accf2cc60f5159a96126d3b`, 2026-12-01 13:39:24 PT to 13:41:02 PT, exit 0. Its stdout:

```
linear budget, last 1h
repo                 workflow                          runs   spent  max/run
----------------------------------------------------------------------------
bureau-pipeline      Reconcile [planner-oauth]            6     241       64
bureau-pipeline      Agent Plan [planner-oauth]           3     216      184
bureau-pipeline      Groom Replay Gate                    7      61       61
bureau-pipeline      Agent Task                           1      59       59
bureau-pipeline      Alarm Repair [planner-oauth]         2      42       21
bureau-pipeline      Agent Fix #1535                      2      32       18
bureau-pipeline      Hygiene                              1      29       29
bureau-pipeline      Triage Repair [planner-oauth]        3      20       10
bureau-pipeline      Proof Task                           1      19       19
bureau-pipeline      Linear Sync                          5      15        3
bureau-pipeline      Promote Channel                      6      12        4
bureau-pipeline      QA Review                           18      12        3
bureau-pipeline      Merge Gate                          27      10        2
bureau-pipeline      Reconcile [undeclared]               4       8        5  (4 line(s) unknown/rolled)
bureau-pipeline      Agent Fix #1540                      2       7        4
bureau-pipeline      Integration Harness [sandbox]        3       3        1
bureau-pipeline      Agent Task [planner-oauth]           1       2        2
bureau-pipeline      Pipeline Medic                       2       2        2
bureau-pipeline      Agent Fix #1532                      1       0        0
bureau-pipeline      Channel Watch                        4       0        0
bureau-pipeline      Model adoption                       1       0        0
bureau-pipeline      Nightly Watch                        1       0        0
bureau-pipeline      Pipeline Tests                      12       0        0
bureau-pipeline      Reconcile                            3       0        0
bureau-pipeline      Red-Main Repair                      6       0        0
bureau-pipeline      Release Gate                         2       0        0
----------------------------------------------------------------------------
TOTAL                                                   124     790   (239 run(s) empty log: no job ran)
runs listed, 1h to 2026-12-01T19:00:00Z: bureau-pipeline 358
runs in progress, not read: none

read fallbacks, last 1h — reads only: Linear writes and the console's own Linear sync never print the line
repo                 reader                                            read             reason          count
-------------------------------------------------------------------------------------------------------------
bureau-pipeline      Agent Task / execute / __main__.py                cards            stale              44
bureau-pipeline      Agent Task / execute / __main__.py                cards            pull-request       35
bureau-pipeline      Alarm Repair / select / alarm_repair.py           cards            not-found          28
bureau-pipeline      Agent Task / execute / __main__.py                board            pull-request       19
bureau-pipeline      Groom Replay Gate / groom / groom_verify_agent.py search           pull-request       14
bureau-pipeline      Agent Task / execute / __main__.py                board            malformed          10
bureau-pipeline      Agent Task / execute / linear_ops.py              cards            older-than-needed     10
bureau-pipeline      Agent Task / execute / __main__.py                board            refused             9
bureau-pipeline      Agent Plan / plan / linear_ops.py                 cards            older-than-needed      8
bureau-pipeline      Agent Plan / plan / planning_route.py             cards            older-than-needed      7
bureau-pipeline      Agent Task / execute / __main__.py                cards            not-found           6
bureau-pipeline      Agent Task / execute / __main__.py                cards            unavailable         5
bureau-pipeline      Agent Task / execute / __main__.py                search           pull-request        5
bureau-pipeline      Agent Task / execute / __main__.py                dependents       pull-request        4
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py cards            older-than-needed      4
bureau-pipeline      Agent Fix / fix / hold.py                         cards            older-than-needed      3
bureau-pipeline      Agent Task / execute / __main__.py                board            stale               3
bureau-pipeline      Agent Task / execute / __main__.py                board            throttled           3
bureau-pipeline      Agent Task / execute / __main__.py                board            unavailable         3
bureau-pipeline      Agent Plan / plan / dedupe_dispatch.py            cards            older-than-needed      2
bureau-pipeline      Agent Task / execute / __main__.py                board            pipeline-ref-mismatch      2
bureau-pipeline      Alarm Repair / repair / -                         cards            older-than-needed      2
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           cards            older-than-needed      2
bureau-pipeline      Agent Plan / plan / escalation_answers.py         cards            thread-incomplete      1
bureau-pipeline      Agent Plan / plan / plan_bound.py                 cards            thread-incomplete      1
bureau-pipeline      Agent Plan / plan / planning_route.py             cards            missing-field       1
bureau-pipeline      Agent Plan / plan / proof_and_demo.py             cards            older-than-needed      1
bureau-pipeline      Agent Plan / plan / spoken_thread.py              cards            older-than-needed      1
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
-------------------------------------------------------------------------------------------------------------
TOTAL                244 fallback(s) in 41 run(s) read in mode on

direct Linear reads, last 1h — per reader and site
repo                 reader                                            site                                 budget         count
--------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.subissue                  planner-oauth     50
bureau-pipeline      Groom Replay Gate / groom / groom_verify_agent.py groom_lookups._search                undeclared        32
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.card_dependabot_prs        planner-oauth     28
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._blocker_epic              planner-oauth     22
bureau-pipeline      Hygiene / keep / hygiene.py                       hygiene.linear                       undeclared        19
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._lane_entry            planner-oauth     18
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.promote_ready              planner-oauth     18
bureau-pipeline      Alarm Repair / select / alarm_repair.py           alarm_repair.decide                  planner-oauth     16
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.children-detail           planner-oauth     14
bureau-pipeline      Alarm Repair / select / alarm_repair.py           alarm_repair.read_card               planner-oauth     14
bureau-pipeline      Groom Replay Gate / groom / groom_verify_agent.py groom_lookups._matched_work          undeclared        14
bureau-pipeline      Groom Replay Gate / groom / groom_verify_agent.py groom_verify_agent._read_card        undeclared        14
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        proof_overdue._epic_children         planner-oauth     14
bureau-pipeline      Agent Plan / plan / plan_child_verdicts.py        plan_child_verdicts.adopt_children   planner-oauth     12
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile._read_epic_records         planner-oauth     12
bureau-pipeline      Agent Fix / fix / linear_ops.py                   linear_ops.advance                   fleet              9
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.children-json             planner-oauth      8
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch.fix_card              planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  epic_cap.counted                     planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  proof_dispatch.thread                planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  repo_held_epics._paged               planner-oauth      8
bureau-pipeline      Reconcile / sweep / reconcile.py                  rereview_watch._state_history        planner-oauth      8
bureau-pipeline      Agent Plan / plan / planning_route.py             planning_route._cmd_exit             planner-oauth      6
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.dump-comments             fleet              6
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             proof_dispatch._epic_children        planner-oauth      6
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.build_started              planner-oauth      6
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py pipeline_notice._file_card_quietly   planner-oauth      6
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.description               planner-oauth      5
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.set-description           planner-oauth      5
bureau-pipeline      Agent Plan / plan / plan_child_verdicts.py        routing_verdict.stamp_card           planner-oauth      5
bureau-pipeline      Linear Sync / card-done / linear_ops.py           linear_ops.card-done                 fleet              5
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             linear_ops.advance                   fleet              5
bureau-pipeline      QA Review / review / design_answer.py             spoken_thread.read                   fleet              5
bureau-pipeline      Reconcile / sweep / reconcile.py                  reconcile.complete_inverse_relations planner-oauth      5
bureau-pipeline      Agent Fix / fix / hold.py                         hold.apply                           fleet              4
bureau-pipeline      Agent Fix / fix / linear_ops.py                   linear_ops.remove-label              fleet              4
bureau-pipeline      Agent Fix / fix / turn_budget.py                  turn_budget._labels_of               fleet              4
bureau-pipeline      Agent Plan / plan / plan_proof_reach.py           plan_proof_reach.operator_cards      planner-oauth      4
bureau-pipeline      Agent Plan / plan / proof_and_demo.py             routing_verdict.stamp_card           planner-oauth      4
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.count-comments            fleet              4
bureau-pipeline      Alarm Repair / repair / -                         <stdin>.<module>                     planner-oauth      4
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
bureau-pipeline      Agent Fix / fix / hold.py                         hold._read_card                      fleet              3
bureau-pipeline      Agent Plan / plan / answer_into_card.py           answer_into_card._read_description   planner-oauth      3
bureau-pipeline      Agent Plan / plan / answer_into_card.py           answer_into_card.write               planner-oauth      3
bureau-pipeline      Agent Plan / plan / dedupe_dispatch.py            dedupe_dispatch._live_card           planner-oauth      3
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.children                  planner-oauth      3
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.count-comments            planner-oauth      3
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.remove-label              planner-oauth      3
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.state                     planner-oauth      3
bureau-pipeline      Agent Plan / plan / planner_allowance.py          planner_allowance.read               planner-oauth      3
bureau-pipeline      Agent Plan / plan / planning_route.py             planning_route._cmd_decide           planner-oauth      3
bureau-pipeline      Agent Plan / plan / validate_card.py              validate_card.cmd_check_children     planner-oauth      3
bureau-pipeline      Agent Plan / plan / validate_card.py              validate_card.cmd_gate               planner-oauth      3
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.advance                   fleet              3
bureau-pipeline      Hygiene / keep / hygiene.py                       hygiene.send                         undeclared         3
bureau-pipeline      Integration Harness / harness / __main__.py       lane_contract.board_states           sandbox            3
bureau-pipeline      Promote Channel / promote / release_linear.py     release_linear._default_call         undeclared         3
bureau-pipeline      Proof Task / execute / linear_ops.py              linear_ops.advance                   fleet              3
bureau-pipeline      Triage Repair / select / triage_repair.py         board_snapshot.counted               planner-oauth      3
bureau-pipeline      Triage Repair / select / triage_repair.py         triage_repair.select                 planner-oauth      3
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py board_snapshot.counted               planner-oauth      3
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py triage_unrepaired.read               planner-oauth      3
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.dump-comments             planner-oauth      2
bureau-pipeline      Agent Plan / plan / planning_classify.py          planning_shape.stamp                 planner-oauth      2
bureau-pipeline      Agent Plan / plan / planning_route.py             critic_score.read_card               planner-oauth      2
bureau-pipeline      Agent Plan / plan / planning_route.py             planning_route._read_epic_wait       planner-oauth      2
bureau-pipeline      Agent Plan / plan / planning_route.py             planning_route._say_once             planner-oauth      2
bureau-pipeline      Agent Task / execute / design_answer.py           spoken_thread.read                   fleet              2
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           alarm_repair.apply                   planner-oauth      2
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           alarm_repair.claim                   planner-oauth      2
bureau-pipeline      Hygiene / read / hygiene.py                       board_snapshot.counted               undeclared         2
bureau-pipeline      Proof Task / execute / -c                         <string>.<module>                    fleet              2
bureau-pipeline      Proof Task / execute / name_redact.py             name_roster._linear_users            fleet              2
bureau-pipeline      Proof Task / execute / spoken_thread.py           spoken_thread.read                   fleet              2
bureau-pipeline      QA Review / review / linear_ops.py                linear_ops.advance                   fleet              2
bureau-pipeline      Reconcile / sweep / reconcile.py                  hold.lift                            planner-oauth      2
bureau-pipeline      Agent Plan / plan / escalation_answers.py         escalation_answers.compose           planner-oauth      1
bureau-pipeline      Agent Plan / plan / linear_ops.py                 linear_ops.child-descriptions        planner-oauth      1
bureau-pipeline      Agent Plan / plan / plan_bound.py                 plan_bound._read_records             planner-oauth      1
bureau-pipeline      Agent Plan / plan / plan_initiative_context.py    plan_initiative_context.block        planner-oauth      1
bureau-pipeline      Agent Plan / plan / review_rerun.py               review_rerun._cmd_dispatch           planner-oauth      1
bureau-pipeline      Agent Plan / plan / spoken_thread.py              spoken_thread.read                   planner-oauth      1
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         dedupe_dispatch._live_card           fleet              1
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.comment                   fleet              1
bureau-pipeline      Agent Task / execute / linear_ops.py              linear_ops.state                     fleet              1
bureau-pipeline      Agent Task / execute / spoken_thread.py           spoken_thread.read                   fleet              1
bureau-pipeline      Groom Replay Gate / groom / groom_verify_agent.py groom_verify_agent._viewer           undeclared         1
bureau-pipeline      Pipeline Medic / classify / medic_retry.py        medic_retry.card_facts               fleet              1
bureau-pipeline      Proof Task / execute / linear_ops.py              linear_ops.state-of                  fleet              1
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          proof_overdue_act.dispatch           planner-oauth      1
bureau-pipeline      Reconcile / sweep / reconcile.py                  merge_sweep_gate.decide              planner-oauth      1
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py triage_unrepaired.listed_on          planner-oauth      1
--------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Reconcile / sweep / reconcile.py                  TOTAL                                                 146
bureau-pipeline      Agent Plan / plan / linear_ops.py                 TOTAL                                                  97
bureau-pipeline      Groom Replay Gate / groom / groom_verify_agent.py TOTAL                                                  61
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        TOTAL                                                  40
bureau-pipeline      Alarm Repair / select / alarm_repair.py           TOTAL                                                  30
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             TOTAL                                                  30
bureau-pipeline      Hygiene / keep / hygiene.py                       TOTAL                                                  22
bureau-pipeline      Agent Plan / plan / plan_child_verdicts.py        TOTAL                                                  17
bureau-pipeline      Agent Plan / plan / planning_route.py             TOTAL                                                  15
bureau-pipeline      Agent Task / execute / linear_ops.py              TOTAL                                                  15
bureau-pipeline      Agent Fix / fix / linear_ops.py                   TOTAL                                                  13
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py TOTAL                                                  13
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          TOTAL                                                   9
bureau-pipeline      Agent Fix / fix / hold.py                         TOTAL                                                   7
bureau-pipeline      Agent Plan / plan / answer_into_card.py           TOTAL                                                   6
bureau-pipeline      Agent Plan / plan / validate_card.py              TOTAL                                                   6
bureau-pipeline      Triage Repair / select / triage_repair.py         TOTAL                                                   6
bureau-pipeline      Linear Sync / card-done / linear_ops.py           TOTAL                                                   5
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             TOTAL                                                   5
bureau-pipeline      QA Review / review / design_answer.py             TOTAL                                                   5
bureau-pipeline      Agent Fix / fix / turn_budget.py                  TOTAL                                                   4
bureau-pipeline      Agent Plan / plan / plan_proof_reach.py           TOTAL                                                   4
bureau-pipeline      Agent Plan / plan / proof_and_demo.py             TOTAL                                                   4
bureau-pipeline      Alarm Repair / repair / -                         TOTAL                                                   4
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           TOTAL                                                   4
bureau-pipeline      Proof Task / execute / linear_ops.py              TOTAL                                                   4
bureau-pipeline      Reconcile / sweep / green_light_reply.py          TOTAL                                                   4
bureau-pipeline      Agent Plan / plan / dedupe_dispatch.py            TOTAL                                                   3
bureau-pipeline      Agent Plan / plan / planner_allowance.py          TOTAL                                                   3
bureau-pipeline      Integration Harness / harness / __main__.py       TOTAL                                                   3
bureau-pipeline      Promote Channel / promote / release_linear.py     TOTAL                                                   3
bureau-pipeline      Agent Plan / plan / planning_classify.py          TOTAL                                                   2
bureau-pipeline      Agent Task / execute / design_answer.py           TOTAL                                                   2
bureau-pipeline      Hygiene / read / hygiene.py                       TOTAL                                                   2
bureau-pipeline      Proof Task / execute / -c                         TOTAL                                                   2
bureau-pipeline      Proof Task / execute / name_redact.py             TOTAL                                                   2
bureau-pipeline      Proof Task / execute / spoken_thread.py           TOTAL                                                   2
bureau-pipeline      QA Review / review / linear_ops.py                TOTAL                                                   2
bureau-pipeline      Agent Plan / plan / escalation_answers.py         TOTAL                                                   1
bureau-pipeline      Agent Plan / plan / plan_bound.py                 TOTAL                                                   1
bureau-pipeline      Agent Plan / plan / plan_initiative_context.py    TOTAL                                                   1
bureau-pipeline      Agent Plan / plan / review_rerun.py               TOTAL                                                   1
bureau-pipeline      Agent Plan / plan / spoken_thread.py              TOTAL                                                   1
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         TOTAL                                                   1
bureau-pipeline      Agent Task / execute / spoken_thread.py           TOTAL                                                   1
bureau-pipeline      Pipeline Medic / classify / medic_retry.py        TOTAL                                                   1

door answers, last 1h — per reader and bucket
repo                 reader                                            budget         served cards/missing-field cards/not-found cards/older-than-needed cards/stale cards/thread-incomplete dependents/missing-field search/pull-request
-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
bureau-pipeline      Reconcile / sweep / reconcile.py                  planner-oauth      83                   0               0                       0           0                       0                        1                   0
bureau-pipeline      Agent Task / execute / linear_ops.py              fleet              57                   0               0                      20           1                       0                        0                   0
bureau-pipeline      Agent Plan / plan / linear_ops.py                 planner-oauth      42                   0               0                       8           0                       0                        0                   0
bureau-pipeline      Reconcile / sweep / proof_overdue_act.py          planner-oauth      35                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Plan / plan / planning_route.py             planner-oauth      16                   1               0                       7           0                       0                        0                   0
bureau-pipeline      Reconcile / sweep / proof_dispatch.py             planner-oauth      16                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Plan / plan / plan_child_verdicts.py        planner-oauth      15                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Alarm Repair / select / alarm_repair.py           planner-oauth      14                   0              28                       0           0                       0                        0                   0
bureau-pipeline      Reconcile / sweep / proof_overdue_sweep.py        planner-oauth      14                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Plan / plan / planning_classify.py          planner-oauth      13                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Alarm Repair / repair / alarm_repair.py           planner-oauth      12                   0               0                       2           0                       0                        0                   0
bureau-pipeline      Proof Task / execute / linear_ops.py              fleet              11                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Fix / fix / linear_ops.py                   fleet               9                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Fix / fix / hold.py                         fleet               6                   0               0                       3           0                       0                        0                   0
bureau-pipeline      Triage Repair / unrepaired / triage_unrepaired.py planner-oauth       6                   0               0                       4           0                       0                        0                   0
bureau-pipeline      Linear Sync / card-done / linear_ops.py           fleet               5                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Merge Gate / evaluate / linear_ops.py             fleet               5                   0               0                       0           0                       0                        0                   0
bureau-pipeline      QA Review / review / design_answer.py             fleet               5                   0               0                       0           0                       0                        0                   0
bureau-pipeline      QA Review / review / linear_ops.py                fleet               5                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Plan / plan / answer_into_card.py           planner-oauth       3                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Plan / plan / proof_and_demo.py             planner-oauth       3                   0               0                       1           0                       0                        0                   0
bureau-pipeline      Agent Task / execute / agent_task_snapshot.py     fleet               3                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Triage Repair / select / triage_repair.py         planner-oauth       3                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Plan / plan / dedupe_dispatch.py            planner-oauth       2                   0               0                       2           0                       0                        0                   0
bureau-pipeline      Alarm Repair / repair / -                         planner-oauth       2                   0               0                       2           0                       0                        0                   0
bureau-pipeline      Hygiene / keep / hygiene.py                       undeclared          2                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Proof Task / execute / spoken_thread.py           fleet               2                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Plan / plan / spoken_thread.py              planner-oauth       1                   0               0                       1           0                       0                        0                   0
bureau-pipeline      Agent Plan / publish / linear_ops.py              planner-oauth       1                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Hygiene / summary / hygiene.py                    undeclared          1                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Pipeline Medic / backoff / linear_ops.py          fleet               1                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Pipeline Medic / classify / medic_retry.py        fleet               1                   0               0                       1           0                       0                        0                   0
bureau-pipeline      Agent Plan / plan / escalation_answers.py         planner-oauth       0                   0               0                       0           0                       1                        0                   0
bureau-pipeline      Agent Plan / plan / plan_bound.py                 planner-oauth       0                   0               0                       0           0                       1                        0                   0
bureau-pipeline      Agent Task / execute / -c                         fleet               0                   0               0                       0           0                       0                        0                   0
bureau-pipeline      Agent Task / execute / dedupe_dispatch.py         fleet               0                   0               0                       1           0                       0                        0                   0
bureau-pipeline      Groom Replay Gate / groom / groom_verify_agent.py undeclared          0                   0               0                       0           0                       0                        0                  14
bureau-pipeline      Linear Sync / conflict-sweep / reconcile.py       fleet               0                   0               0                       0           0                       0                        0                   0
-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
```
