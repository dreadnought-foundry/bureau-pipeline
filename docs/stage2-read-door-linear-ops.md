# `linear_ops` reads a card through the read door first (DRE-8898)

`scripts/linear_ops.py` reads a card's comment thread, its description and the
`id` a comment is posted to. Until this card each of those went straight to
Linear even where `BUREAU_READ=on`; the only thing `linear_ops` asked the door
for was the workflow-state list. Now each of them asks the door first, in a
step that opts in. A step that does not opt in reads exactly as before.

The one function is `linear_ops.card_via_door`:

    card_via_door(identifier, *, comments=50, relations=False, seen_after=None, floor=True)
        -> (node, read) | None

It returns the door's node for that one card (the `bureau_read.CARD_FIELDS`
shape, plus `inverseRelations` with `relations=True`, asked under
`bureau_read.RELATIONS_MAX_AGE`) and the `DoorRead` it came in. On `None` the
caller reads Linear through the read door's Linear copy,
`door_reads.linear_cards` (DRE-9310), with the comment count it read before.

## The reads that ask the door

| Read | What it asks the door | Notes |
|---|---|---|
| `_fetch_thread`: `_thread`, `_thread_and_viewer`, `comment_timeline`, `count_comments`, `first_comment_at`, `comment_bodies`, `comment_records`, `dump-comments` (with and without `--with-authors`), `count-comments`, and `spoken_thread.py` through `_thread_and_viewer` | `comments=all` for a whole-thread read or inside a pass, else `comments=50` (`COMMENT_WINDOW`) | The door's comment nodes arrive newest first, as Linear's do, and go through `window_nodes`, so every reader still gets oldest→newest. `comments=all` is FRESH only on a thread the door marks whole (`thread-incomplete` otherwise), so a reader that asks for the whole thread never gets part of one. A caller passing `door=False` (`comment_records(door=False)`, read by `dedupe_dispatch._refused_on_card`, DRE-11553) skips the door — see "What stays on Linear, and why". |
| `cmd_comment`'s pre-read, `_comment_target(identifier)` | `comments=1`, no floor | `_card_read_once`'s memo answers first. When neither the memo nor the door answers, the card is read through `door_reads.linear_cards` with one comment (DRE-9310), and the `linear-read:` line names `caller=door_reads.linear_cards`. |
| `description` (`cmd_description`) | `comments=1` | The card's `description` off the door's node, else off `door_reads.linear_cards`' (DRE-9310). |

The comment fields every reader here selects (`COMMENT_FIELDS` =
`body createdAt user { id }`) are exactly the door's comment node.

## A step opts in: `BUREAU_READ_CARD_MAX_AGE`

The max-age is the step's own: the environment variable
`BUREAU_READ_CARD_MAX_AGE`, in whole seconds from 20 to 3600.

* Unset or empty: `card_via_door` returns `None` at once. It sends no door
  request and prints no `read-fallback:` line, and the caller reads Linear
  exactly as before.
* A value that is not whole seconds from 20 to 3600 (`abc`, `5`, `60s`) is
  treated the same way, and named once on stderr.
* A valid value is sent as the door request's `X-Bureau-Max-Age`.

The door's own variables are still needed for any of this: `BUREAU_READ`,
`BUREAU_READ_URL`, `BUREAU_READ_AUDIENCE` and `BUREAU_PIPELINE_REF`, set
exactly as `reconcile.yml` sets them (`${{ vars.BUREAU_READ || 'off' }}`,
`${{ vars.BUREAU_READ_URL }}`, `${{ vars.BUREAU_READ_AUDIENCE }}`,
`${{ inputs.pipeline_ref }}`). With `BUREAU_READ` other than `on` the door is
not asked, whatever the max-age says.

Every workflow that moves onto the door sets the variable on the jobs or steps
it moves. A workflow that does not set it reads as before.

**Agent Task, the Medic and Agent Fix (DRE-8900)** set the four variables and
the max-age in the job-level `env:` of every job that reads Linear:

| Job | Max-age | Floor (`BUREAU_READ_CARD_SEEN_AFTER`) |
|---|---|---|
| agent-task.yml `execute` | 120 (60 until DRE-9824) | the job's start |
| agent-fix.yml `fix` | 300 | the job's start |
| medic.yml `classify`, `retry`, `retry_declined`, `stall_record`, `backoff`, `environment_hold`, `diagnose` | 300 | the failed run's end, `${{ github.event.workflow_run.updated_at }}` |

The Medic's retry gate must see the park, the turn-cap receipt or the hold
receipt the failed run posted seconds before it ended. An age bound cannot
promise that, and the failed run's end can. In `execute` and `fix` the first
step, `Note the job's start for the read door`, writes the job's start (UTC,
to the second) to `$GITHUB_ENV`. No `env:` block in either job names the
variable, because a step-level entry would override it. An earlier run's
receipt was posted before that instant. A receipt the job posts itself, the
agent's ⏳ heartbeats included, is in the own-write record. Two of those jobs'
card reads ask the door through `card_via_door` directly:
`medic_retry.card_facts` (the retry gate and the diagnosis snapshot) and
`hold._read_card` (`hold.py reason`, and a lift that reads the live stamp).
Both read the same fifty-comment window as before and fall back to it on
`None`, through the door's Linear copy, `door_reads.linear_cards` (DRE-9312). The tests are `tests/test_agent_runs_read_door.py`,
`tests/test_medic_card_facts_door.py` and `tests/test_hold_read_door.py`.

A standalone workflow — one that runs in bureau-pipeline and checks out no
`pipeline_ref` — sets no `BUREAU_PIPELINE_REF`, and the client then makes no
ref check (`bureau_read.pipeline_ref_problem`). Triage Repair, Alarm Repair
and Hygiene are three (DRE-8902): `BUREAU_READ`, `BUREAU_READ_URL`,
`BUREAU_READ_AUDIENCE` and `BUREAU_READ_CARD_MAX_AGE: 300` on the job-level
`env:` of triage-repair.yml's `select`, `repair` and `unrepaired`,
alarm-repair.yml's `select` and `repair`, and hygiene.yml's `read`, `keep`
and `summary`, each of which can mint the OIDC token. The jobs that read a
receipt posted before they began — triage-repair.yml's `repair` and
`unrepaired`, alarm-repair.yml's `repair`, hygiene.yml's `keep` — open with
the step `Note the job's start for the read door`, which writes
`BUREAU_READ_CARD_SEEN_AFTER` to `$GITHUB_ENV`: a re-run's `claim` then finds
the claim an earlier attempt posted, and a Hygiene pass finds the receipts
the pass queued ahead of it posted. Hygiene's one door-reachable thread read
is the seam's idempotency check (`hygiene._receipts_on`) on a card the board
does not carry or whose window is partial; `read` reads the board and
`summary` the standing card's window off Linear, and `summary`'s comment asks
the door only for the card's `id`, which never changes. `alarm_repair.read_card` asks `card_via_door(card, comments=50,
relations=True)` first, and on `None` reads `door_reads.linear_cards` (DRE-9312). Those runs read cards of every repo; a card the door
does not serve them reads Linear after one `read=cards reason=not-found` line.

**Inside the Reconcile sweep, `card_via_door` is never asked.** `reconcile.yml` sets no
`BUREAU_READ_CARD_MAX_AGE`, so `card_via_door` is never asked in its steps.
The sweep's epic records, blocker epic and held-repo passes do ask the door,
through `door_reads` and not through `card_via_door` — see "The sweep's epic,
lane and held-repo reads (DRE-9554)" below.
The pass cache answers first, as before, and a cache miss reaches
`_fetch_thread`, which reads Linear through the read door's copy
(`caller=door_reads.linear_cards`, DRE-9310). Linear
Sync's after-merge sweep, `reconcile.py --conflicts-only`, does set the
variable (DRE-8899). There a thread read asks the door. A `pull_request` run's
token is refused for any card but the one its head branch names, so that read
goes to Linear with `reason=pull-request`.

**Merge Gate, Proof Task and Deliver Rescue** set it at job level, at 300
(DRE-8901): merge-gate.yml's `evaluate`, proof-task.yml's `execute` and
deliver-rescue.yml's `deliver` carry the four door variables and
`BUREAU_READ_CARD_MAX_AGE: 300` in their job `env:`. The gate's job also opens
with `Note the job's start for the read door`, which writes
`BUREAU_READ_CARD_SEEN_AFTER` to `$GITHUB_ENV`. `code_owner_hold.park` and
`release` read the thread for the marker an earlier gate run posted, and the
job's concurrency group means that run finished before this job began, so a
door answer from before the job's start is read from Linear instead (the floor,
below). No `env:` block in that job names the variable, because one that did
would override it. Proof Task and Deliver Rescue get no such step: nothing they
read was posted by an earlier run moments before. The door itself must name
`proof-task` and `deliver-rescue` among the workflows it serves (agent-bureau's
`github_oidc.ALLOWED_WORKFLOWS`). Until it does, their first card read is
refused with `workflow` and they read Linear for the rest of the run, exactly
as before.

**Agent Plan opts in (DRE-8903).** `plan.yml`'s `plan` job sets the four door
variables and `BUREAU_READ_CARD_MAX_AGE: 120` in its job-level `env:`, so every
`linear_ops` thread read and comment pre-read in it asks the door first — the
classifier's and router's whole-thread reads, `spoken_thread.py thread`,
`plan_bound`, `escalation_answers` and `answer_into_card`'s thread among them.
One thread read in that job never asks: the duplicate-dispatch guard's
`dedupe_dispatch._refused_on_card` reads the card's skip receipts through
`comment_records(door=False)`, off Linear (DRE-11553, "What stays on Linear,
and why" below). Two of the classifier's own reads ask too: `planning_classify.roll_up_parent`
reads the card's `parent.identifier` off `card_via_door(card, comments=1)`, and
`critic_score.read_card` reads a card through `door_reads.cards` and, when the
door's node shows a child, its children through `door_reads.children`
(DRE-9558; until then a card with children read Linear, because the door's
node lists them by internal id). In the `publish` job only the `Plan artifact — announce` step
sets the five, for its `linear_ops.py comment` pre-read. 120 seconds, the age
the store serves (DRE-9824, below — until then 60, which the store's age
passed every canary cycle). The planner's reads that stay on
Linear — the card-validation gate's read, the review re-dispatch's read, the
fleet-wide reads, the initiative context, the allowance's rate-limit probe and
the write path's reads — are listed on DRE-8903, each by its `linear-read:`
caller. An epic's children and its lane history moved onto the door under
DRE-9555 (below), except where a step checks the children this job created:
those reads pass `--fresh` and read Linear.

## The floor: a read sees every write it must see

An age bound cannot vouch for a write made seconds before the read. The door's
`as_of` trails real time, so a receipt posted a moment ago can be missing from
a FRESH answer. So a door answer is taken only when its `DoorRead.as_of` is at
or after the card's floor. The floor is the latest of three instants:

1. the `seen_after` argument, an ISO-8601 instant with a UTC offset;
2. the step variable `BUREAU_READ_CARD_SEEN_AFTER`, when the argument is not
   passed (empty or unset means none);
3. the newest write this job made to that card through `linear_ops`, from the
   job's own-write record (below).

An `as_of` before the floor is asked again before the fallback (the second
ask, below), as a bounded wait for the door to reach the floor (DRE-9448): the
first wait is the gap plus `ASK_AGAIN_SLACK_SECONDS`, capped at
`ASK_AGAIN_MAX_WAIT_SECONDS`, and while the newest answer is still before the
floor the door is asked again after that answer's gap plus the slack, capped
the same, so no single wait is longer than 10 seconds. The first answer at or
after the floor is taken. The waits stop when the floor's lag and the job's
`ASK_AGAIN_JOB_MAX_WAIT_SECONDS` (below) are spent, and the read falls back. The
door's `as_of` moves in steps, not every second — Triage Repair run 46515882296
saw a 30-second gap on two reads 11 seconds apart — so one wait was not enough:
in the hour of DRE-9257's record every one of its gaps, 21 to 79 seconds, fell
back after one 10-second wait. An answer still before the floor when the
budget is spent, an `as_of` that cannot be read, or a `seen_after` that cannot
be read (`soon`, or an instant with no offset) is refused. The refusal is one `read-fallback:` line with `read=cards
reason=older-than-needed`, and the caller reads Linear. With none of the three
there is no floor.

**The floor's lag (DRE-9824).** The store reaches an instant some tens of
seconds after it, and a job that wrote a card and then reads it waits that long
every time: every floor wait served in 2026-12-07's 13:00 PT hour reached the
job's own write 38 to 50 seconds after it. With every one of those waits charged
to the job's 90 seconds, the plan job's third such read and the build session's
second found the budget spent and fell back. So a floor wait spends
`bureau_read.FLOOR_LAG_SECONDS` (60) after its floor first, uncharged to the
job's budget (`bureau_read.floor_lag_left`), and only then the budget. A read
made 15 seconds after the job's own write has 45 seconds of the lag left; a
floor more than a minute old has none, and its waits spend the budget exactly
as before. The wait is bounded by the write itself, never by the read: a job
that waits for its own write waits at most a minute past it, and a later step
finds the budget the earlier ones left. The lag is the job's, once, not each
floor's: every write the job makes moves its floor to now, so a lag per floor
would let a job that writes a card and reads it back again and again wait a
fresh minute each time — nine such pairs over three steps waited 560 seconds
before this ceiling. So a job's floor waits go uncharged for
`FLOOR_LAG_SECONDS` in all (`bureau_read._free_left`, the sum of the record's
`"free"`), and past that every floor wait spends the budget. The floor is
never lowered: an answer before it is still never taken, and a store that
never reaches it falls back in one `older-than-needed` line once the lag and
the budget are spent. The tests are `tests/test_plan_lag_reads.py`.
`floor=False` skips it, for a read of what never changes: the card's `id`,
which `_comment_target` reads.

## The second ask: once more before the fallback (DRE-9250)

Most of the fallbacks still standing were an answer a few seconds behind or
one token refused: over the 14 hours to 10:06 AM PT on 2026-11-06,
bureau-pipeline's run logs held 29 `read-fallback:` lines, and 24 of them were
`older-than-needed` (20), `stale` (2) or `refused` (2). Each of those is now
asked once more before the read falls back to Linear. Three reasons are asked
again, and nothing else:

| Reason | Where | The wait before the second ask |
|---|---|---|
| `older-than-needed` | `linear_ops.card_via_door`, when the door's `as_of` is before the card's floor | the gap (the floor minus `as_of`) plus `ASK_AGAIN_SLACK_SECONDS`; then re-asked at most every 10 s, each wait the newest answer's gap plus the slack, until an answer reaches the floor or the job's budget is spent (DRE-9448) |
| `stale` | `bureau_read`'s four reads with a Linear copy — `board`, `cards`, `dependents`, `workflow_states` — answered the door's own UNKNOWN with `freshness.reason` `stale`, or past the reader's max-age by the client's own check in `_accept` | the overage (the age minus the max-age) plus the slack; the door's UNKNOWN carries no age, so its wait is the slack alone |
| `refused` | `bureau_read._get`, a 401 on one of those four reads that is not a `scope=fleet` refusal (those already leave the door in use, DRE-5848) | none: it is asked again at once |

The constants live in `scripts/bureau_read.py`, and `linear_ops` reads them
from there: `ASK_AGAIN_SLACK_SECONDS = 2`, `ASK_AGAIN_MAX_WAIT_SECONDS = 10`
(no single wait is longer), `ASK_AGAIN_LIMIT = 3` and
`ASK_AGAIN_JOB_MAX_WAIT_SECONDS = 90`, the most one GitHub Actions job waits
in total across every second ask in every one of its steps. 90 covers the
largest gap on record, 79 seconds, plus the slack and one more 10-second ask.
The job's waits are recorded in `$RUNNER_TEMP/read-door-waits.jsonl`
(`ASK_AGAIN_WAITS_FILE`), one JSON line per wait, written before the wait
starts: every step of a job shares `RUNNER_TEMP` and GitHub empties it at the
start of each job, as with the own-write record below. With `RUNNER_TEMP`
unset the record is kept in the process's memory. A gap is counted in whole
seconds, rounded up.

The `refused` ask is a plain retry: a second request, with its own fresh token
from `_token()`, as every request has. It carries nothing the first did not,
and nothing on record says it cures Hygiene's 401 ("This is not a token the
read door accepts."), which came at 08:39 and 04:39 UTC and not at 13:39 UTC
on the same job. Its line's `first=` words are there to diagnose a 401 it does
not cure: the first 80 characters of the first 401's body, so a clock-skew,
audience or replay answer is on the line. Before this, that body was printed
only by the answer that stopped the door, on its `read-door: unavailable`
line, and was lost once a second ask was made. A `refused` row still standing
in the epic's proof hour is expected to need its own follow-up card, which
starts from the `first=` words.

**The bounds.**

* At most one second ask per read: a read asked again for a 401 is not asked
  again for a `stale` second answer, and `card_via_door` does not ask again
  after a read that already has.
* At most `ASK_AGAIN_LIMIT` (3) second asks per process, the three reasons
  together, and a floor read counts once however many times the door is
  asked. After the third, every later read falls back at once, exactly as
  before, with no `asked again` line.
* At most `ASK_AGAIN_JOB_MAX_WAIT_SECONDS` (90) seconds of waiting per job,
  beside the job's one floor lag (DRE-9824, above): a floor wait spends what is
  left of `FLOOR_LAG_SECONDS` after its floor — and of the job's one
  `FLOOR_LAG_SECONDS` in all — before it spends the budget, and that part is
  recorded as `"free"` in the wait's line, outside `"seconds"`. The client
  reads `"free"` back as it reads `"seconds"`, and a line whose either field
  is not a non-negative number makes the record unreadable.
  The budget is the job's, not the process's — a job runs at least one
  process per step, and `medic.yml`'s 5-minute `classify` job runs nine — and
  every wait past a floor's lag counts against it, a served one as much as a
  fell-back one, a `stale` one as much as an `older-than-needed` one: a job
  whose first floor read, made long after its floor, is served after 80
  seconds has 10 left for every later read. Before
  each wait the client sums `read-door-waits.jsonl` and waits at most what is
  left. Once it is spent, a second ask that would wait falls back at once, as
  after `ASK_AGAIN_LIMIT`: no wait, no `asked again` line, and no count
  against the limit. A record that cannot be read or written is named once on
  stderr, and the process then makes no second ask that would wait;
  `refused`, which waits nothing, is still asked again at once. So no job
  waits more than 90 + 60 = 150 seconds for second asks, however many steps,
  reads and writes it has: at most 90 charged to the budget, and at most 60
  in all inside its floors' lags, each only inside the minute after its floor,
  a write the job made or the instant it was handed. That is against the
  5-minute `timeout-minutes` that is the shortest of any job in
  `.github/workflows/` (28 jobs, `test_the_job_budget_fits_every_job_timeout`
  holds the budget plus the lag to half of it, 150 seconds — exactly on the
  line, so neither constant can grow without the other shrinking).
  `reconcile.yml`'s sweep job, six door-reading steps that could add up to
  6 × 3 × `ASK_AGAIN_MAX_WAIT_SECONDS` before DRE-9448, now waits at most
  those same 150 seconds.
* A served read counts once on the exit line, `read-door: served <n>`,
  however many times it was asked: each earlier answer of the read is taken
  back as the next is counted.
* A `linear-hold` skip is never asked again, and neither is an `as_of` that
  cannot be read. In mode `off` or `shadow` nothing changes.
* A second ask spends no Linear request.

**Nothing is switched off.** A second answer that is still older than the
floor, still stale or still refused falls back to Linear exactly as before. It
prints the same one `read-fallback:` line, with the reason of the first answer,
so the budget check counts it as before, and the door is stopped for the run
after a second 401 as it was after a first one. The exit line counts the read
once, by its last answer: a read the door served adds exactly 1 to
`read-door: served <n>`, however many times it was asked.

**The line.** Every second ask prints one line through `bureau_read._say`, so
it reaches stderr and the lines file (`BUREAU_READ_LINES_FILE`):

```
read-door: asked again read=<read> reason=<reason> trailing <s>s after <w>s — served
read-door: asked again read=<read> reason=<reason> trailing <s>s after <w>s — fell back
read-door: asked again read=<read> reason=refused trailing 0s after 0s — <served|fell back> first="HTTP 401 <body>"
```

* `<read>` is `board`, `cards`, `dependents` or `workflow-states`, as on the
  `read-fallback:` line, and `<reason>` is `older-than-needed`, `stale` or
  `refused`.
* `<s>` is how far the first answer trailed, in whole seconds: the floor minus
  `as_of`, or the age minus the max-age, and `0` for `refused` and for a door
  UNKNOWN that gives no age. `<w>` is the read's total wait, every wait of a
  floor read added up.
* `served` means the second answer was taken (for `refused`, that the second
  request was answered 200); `fell back` means the read went to Linear.
* `<body>` is the first 80 characters of the first 401's body, with each line
  break, control character and `"` written as a space, so the line stays one
  line. Only a `refused` line carries `first=`.

The line opens with the `read-door:` tag that `config/proof-reach.json`
already declares. The tests are `tests/test_read_door_ask_again.py`.

## The job's own-write record

Every card write `linear_ops` makes appends one line to
`$RUNNER_TEMP/linear-own-writes.jsonl` (`linear_ops.OWN_WRITES_FILE`):

    {"card": "DRE-7", "at": "2026-11-03T18:00:00.123456Z"}

* The writes are `_create_comment`, `_set_state`, `set_description`,
  `set_title`, `add_label` and `remove_label`.
* The line is written once Linear has answered the write with
  `success: true`. A write that fails or answers `success: false` adds none.
  `at` is the runner's clock in UTC, read after that answer. The identifier
  is upper-cased.
* GitHub empties `RUNNER_TEMP` at the start of every job, and every step of a
  job shares it. So a write made in one step's process sets the floor of a
  later step's read of the same card, and never of another job's. A write to
  DRE-8 sets no floor on DRE-7.
* Off a runner, with `RUNNER_TEMP` unset, the record is kept in the process's
  memory only.
* A record that cannot be written or read is named once on stderr, and the
  floor is then set by `seen_after` alone.

This is what lets Triage Repair's `apply` see the `started` claim its `claim`
step posted seconds earlier (DRE-8902), and an agent's report step see the ⏳
receipts the agent posted (DRE-8900).

## The viewer is never the door's

The door's `viewer.id` is the console's key. Authorship is judged against this
process's own key, and `authored_by_pipeline` is the credential the plan
critic's round counting trusts (DRE-2721). So:

* `_fetch_thread` returns `(nodes, None)` on a door answer and, since
  DRE-9310, on a read of the door's Linear copy too, which reads no viewer
  (DRE-9172); `_thread_and_viewer` takes the viewer from `viewer_id()`,
  Linear's `viewer { id }`, named `caller=linear_ops.viewer_id` on the
  `linear-read:` line;
* a reader that needs no viewer (`_thread`, `comment_bodies`,
  `count_comments`, `comment_timeline`) makes no viewer read;
* agent-task's card snapshot keeps the door's viewer as it came, so
  `spoken_thread.read` never judges a door-served snapshot's comments against
  it: it takes the viewer from `viewer_id()` instead (DRE-8900). A snapshot
  read from Linear keeps the viewer it was read with;
* outside a pass `viewer_id()` asks at most once per process and bucket, keyed
  by `spending_bucket()`, so a process that fell back to another key mid-run
  asks again. Inside a pass it asks once per pass, as before.

Two whole-thread reads of two cards off the door in one process therefore send
one Linear request, the viewer query.

## What stays on Linear, and why

| Read | Why it stays on Linear |
|---|---|
| `get_issue` | It is the write path's read now, and it selects `team { id }`, `state { id type }` and `project { id }`, which the door's node does not carry. |
| `get_issue(fresh=True)` | It is the DRE-2316 pre-write re-read, which must be live. |
| `_clobbered_terminal_state` | It is the DRE-1877 history read-back of a write made seconds ago, and the door serves no history. |
| `_card_look`, `_comment_look` | They ask whether a create or a comment landed seconds ago, which an answer that trails real time cannot say. Since DRE-9310 `_comment_look` reads the thread and the viewer in its own body, never through `_fetch_thread` or the door's copy. |
| `find_open`, `find_open_prefix` | The door serves its fleet-wide search to the sweeps alone. |
| `viewer_id` | Authorship is judged against this process's own key, and the door's viewer is the console's. |
| `dedupe_dispatch._refused_on_card`, through `comment_records(door=False)` | It reads the plan gate's `— duplicate dispatch` skip receipts (DRE-11553). A receipt is seconds old and written by another job, so no floor of this job's can demand it, and the door's copy would routinely predate it. |

Each one's docstring says the same in one sentence.

## The children commands and the lane history (DRE-9555)

`children`, `child-descriptions`, `children-json` and `children-detail` read
an epic's children through `children_of`: the door's `children` read at repo
scope, archived children left out, else its Linear copy,
`door_reads.linear_children`. Only `children-detail` asks for the children's
relations, because it is the one that prints a blocker. The children come
oldest `createdAt` first, then identifier, off the door and off the copy
alike, so both print the same bytes for the same children. None of the four
has a phase to skip, so a `linear-hold` reads the copy under one `read-door:`
line, as `card_via_door` does. DRE-8898 kept them on Linear because the
door's node listed a card's children by internal id; DRE-9302 serves them
by identifier.

**`--fresh`: a read that checks this job's own creates.** The door's
`children` read takes an age bound (`CHILDREN_MAX_AGE`, 120 seconds) and no
floor: `bureau_read.children` takes no `seen_after`, and the job's own-write
record notes no create, so nothing it holds covers a new child.
Its `as_of` trails real time, so a FRESH answer can predate a child created
seconds earlier, and a gate reading it would see no children, or not all of
them. Each command takes `--fresh`, before or after the card, which reads
`door_reads.linear_children` and never the door; any other flag is refused
before anything is read. In `plan.yml`'s `plan` job every step that reads the
children after the planner wrote them passes it: the planner's own reads
before it creates and its self-checks, `Validate created children`, the proof
card, UI epic, re-check and routing-verdict gates, the three mechanical
findings steps, the Green Light hand-off, the activation and the roll-up
route's split check. The mechanical findings read fresh because their
structural lines are not advice: `plan_seam_gate.py gate` turns them into a
send-back whatever the critic wrote, so a child the copy lacked would bounce a
sound plan, and two such rounds park the epic. The roll-up route's activation
reads the children from Python, not from a step's text:
`epic_split.read_children` calls `cmd_children_detail("--fresh", parent)`, the
same read the split check before it takes, so a child the copy lacked is still
named in the receipt and sent to be planned. The planner's self-checks are
also written in `briefs/planner.md`, which is in its assembled context, and
`standards/plan-critic.md` shows the mechanical half: both pass `--fresh` too,
and `test_every_children_read_a_brief_or_standard_instructs_is_fresh` holds
every children command in `briefs/` and `standards/` to it. Those reads cost Linear what they
cost before this card. The critics' prompt reads, the turn ceilings, the
route's opening count and the sweeps' reads stay on the door, where the saving
is. A critic's prompt read is the model's input, not a gate: a list a minute
behind can cost the critic's opinion of a card it did not see, and the
critic's verdict is still the critic's. The ceilings and the opening count
already read an unreadable count as unknown. The reads that stay on the door
take `children_of`'s own `CHILDREN_MAX_AGE` (120 seconds), not the plan job's
`BUREAU_READ_CARD_MAX_AGE` (120): none of them checks a write this job made.

On the Linear copy `children` costs more than the one-field count it used to
send: `linear_children` reads each child's whole node and its newest comment.
It is still one request under 100 children, and it is the fallback, or a
`--fresh` read — and with the plan job's post-create reads on `--fresh`, that
is paid on every plan run, not only on a fallback.

`child-descriptions` no longer prints nothing for an epic Linear returns no
card for: the copy raises `LinearError` there, so the step fails rather than
read "no design refs" off a card it could not read. A childless epic and a
body-less child still print nothing.

`lane_history` reads the door's `lane-history` read at repo scope, else
`door_reads.linear_lane_history`, and hands its callers the same
`{"createdAt", "toState"}` moves, newest first. A `linear-hold` is raised to
the caller with Linear not asked; each caller already reads a history it
could not read as unread, and decides nothing from it this pass.

## Readers outside `linear_ops` (DRE-8904)

Two of the planner's lookups call `card_via_door` themselves, in a step that
names the max-age:

* `planning_route._read_returned_child` reads the card, and its parent when it
  has one, with `comments=1`. `_read_epic_wait` reads the epic with
  `relations=True`, under `bureau_read.RELATIONS_MAX_AGE`. Either falls back to
  the door's Linear copy, `door_reads.linear_cards`, on `None` (DRE-9311) — the
  card and then its parent; the epic with its relations, read to the end — and
  the epic's also on `inverseRelations.pageInfo.hasNextPage`. The epic's lane
  history and its blockers' own reads are unchanged.
* `dedupe_dispatch`'s lane and label reads ask whether the card moved while
  the dispatch sat in the queue. They pass the run's `created_at` as
  `seen_after`, so the door's node is taken only when its `as_of` is at or
  after the dispatch. A re-run, an unreadable `created_at` or no door answer
  makes the live `get_issue(fresh=True)` read as before. `_one_off_card` reads
  the card and its whole thread with `comments="all"`, under the same
  `seen_after`, because its card is what the build is dispatched with. A
  re-run or an unreadable `created_at` skips the door. If the door cannot
  vouch for the thread, or its `as_of` is older than the dispatch, the card
  and its whole thread are one read of `door_reads.linear_cards` with
  `comments="all"` (DRE-9311), with one `read-fallback:` line. The run's
  `created_at` is read off GitHub once per process. `_refused_on_card`, the
  plan gate's read of the card's duplicate-dispatch skip receipts, never asks
  the door: it reads the thread through `comment_records(door=False)`, off
  Linear, and only when one of the card's runs is in flight (DRE-11553).

## The fallback lines

Three door answers in the sweep are no fallback and print no line
(DRE-9917): each is read from Linear by name instead, through a function of
its own that is a `kept` row on `config/linear-direct-reads.json`, never a
`door_reads.linear_*` copy. Lane history the door answers `history-unproved`
for the epic record is read by `reconcile._epic_lane_moves`; busy threads it
answers `thread-incomplete` for are read whole by `reconcile._busy_threads`
and cached for the pass; and on a `pull_request` run the conflict sweep's park
check reads any card but the head branch's own through
`reconcile._pull_request_card`, without asking the door. The first two ask
the door past the client's naming wrapper (`door_reads._or_kept`), so only
that one answer goes unnamed; the park check asks the door nothing for another
card, so it has nothing to name. Every other answer is named exactly as below.

`bureau_read.cards` prints the `read-fallback:` line for a refusal or an
UNKNOWN (`thread-incomplete`, `stale`, `not-found`, `no-token`,
`pull-request`, …). A door that stopped earlier in the run is named by
`card_via_door` itself with the reason it stopped, the way `_door_state_list`
names its own. `linear-hold` returns `None`, because a card read has no
phase to skip, and the caller reads the copy, so `_cards_via_door` names that
read too, `reason=linear-hold` — or the first answer's reason when the hold
came on the second ask (DRE-9565; until then it printed only its `read-door:`
line, and the copy read was silent). The tests are
`tests/test_linear_ops_card_via_door.py` and
`tests/test_linear_ops_own_writes.py`.

## The Linear reads go through the door's copy (DRE-9310)

None of these readers sends Linear a read of its own any more; each reads
through `scripts/door_reads.py`, and their rows left
`config/linear-direct-reads.json` with the code:

* `_fetch_thread`, `_comment_target` and `cmd_description` keep
  `card_via_door` as their door branch and read their fallback through
  `door_reads.linear_cards`, with the comment count they read before;
* the lane lookup's Linear list, `_linear_state_list`, reads through
  `door_reads.linear_workflow_states(team_id=…, team_key=…)` — the state
  cache, the door's own list and the rename fallbacks are unchanged;
* `_redispatch_in_place` reads the card a restart re-dispatches through
  `door_reads.cards` at `bureau_read.DISPATCH_CARDS_MAX_AGE`; a `linear-hold`
  reads the copy, since a re-dispatch has no phase to skip;
* `comment_count` takes the card's identifier, not its UUID, and reads its
  whole thread through `door_reads.cards` at `bureau_read.BOARD_MAX_AGE`
  (`comments="all"`). A skip, an absent card, a thread that says there is
  more, or any error is None with its `comment-count: unknown` line.

A step that passes no `BUREAU_READ` at all is named by the copy's own
`read-fallback: … reason=mode-unset` line.

## The planning, build and review steps' card reads (DRE-9311)

Eight more readers outside `linear_ops` send Linear no read of their own; their
rows left `config/linear-direct-reads.json` with the code:

* `planning_classify.roll_up_parent`, `planning_route._read_returned_child`,
  `planning_route._read_epic_wait` and `dedupe_dispatch._one_off_card` keep
  `card_via_door` as their door branch (above) and read their fallback through
  `door_reads.linear_cards`;
* `agent_task_snapshot._from_linear` and `card_snapshot._from_linear`, the
  Linear halves of a `take` that asks the door first, read the card through
  `door_reads.linear_cards` at the fifty-newest window. The build snapshot's
  viewer stays on Linear through `linear_ops.viewer_id` (DRE-9172), and its
  lane's id and type, and the team's lanes, come from
  `door_reads.workflow_states`;
* `review_rerun._cmd_dispatch` reads through `door_reads.cards` at
  `bureau_read.DISPATCH_CARDS_MAX_AGE`, because Reconcile's `Sweep` step runs
  it through `rereview_watch` and names no max-age;
* `validate_card._fetch_card` reads through `door_reads.cards` at the step's
  own `BUREAU_READ_CARD_MAX_AGE` (`max_age=None`), held to the card's floor.

The two that never asked the door read the copy on a `linear-hold`, as
`card_via_door` does: neither has a phase to skip. The review snapshot keeps
its skip. The tests are `tests/test_planning_door_served_reads.py`.

## The repair and medic paths' card reads (DRE-9312)

Six more readers send Linear no read of their own; their rows left
`config/linear-direct-reads.json` with the code:

* `alarm_repair.read_card`, `hold._read_card` and `medic_retry.card_facts`
  keep `card_via_door` as their door branch (above) and read their fallback
  through `door_reads.linear_cards`;
* alarm-repair.yml's `Assemble the alarm's context` step reads the card's
  description through `door_reads.cards([card], max_age=None, comments=1)`; its thread
  read, `linear_ops.comment_records`, is unchanged;
* `triage_repair._lineage` reads through `door_reads.cards` at the step's own
  `BUREAU_READ_CARD_MAX_AGE`, held to the card's floor;
* `repair_card.read_card` (`_CloseOps`, `repair_card.py close-superseded`)
  reads through `door_reads.cards` at the max-age Red-Main Repair's `Report`
  step hands that one command. The step's `env:` names the door's settings
  `DOOR_READ`, `DOOR_READ_AUDIENCE` and `DOOR_PIPELINE_REF`, which no script
  reads, and the command is prefixed `BUREAU_READ="$DOOR_READ"
  BUREAU_READ_AUDIENCE="$DOOR_READ_AUDIENCE"
  BUREAU_PIPELINE_REF="$DOOR_PIPELINE_REF" BUREAU_READ_CARD_MAX_AGE=300`, the
  way groomer.yml's `Groom` step hands `targets` its own, so no other command
  in the step changes how it reads.
  The step's shell is `scripts/repair_report.sh`, moved out of the workflow
  with `step_shell.py move` when these lines took it past the run-block
  ceiling. No `BUREAU_READ_CARD_SEEN_AFTER` floor is handed: a card missing
  from the door's snapshot falls to the Linear copy, and a stale lane is
  refused by the cancel itself.

None of the six has a phase to skip, so each reads the copy on a
`linear-hold`, as `card_via_door` does. Four rows stay as DRE-9306 sorted
them: `operator_agent_apply.blockers`, `operator_do.read_card`,
`operator_agent_apply._linear_card` and `repair_card.repair_cards` are kept.
DRE-9306 left `merge_sweep_gate.decide` waiting for the console to serve a
card's children by identifier; DRE-9551 marked it as moving onto the door's
`children` read under DRE-9558, which removed its row (below). The tests are
`tests/test_repair_door_served_reads.py`.

## The morning groom's reads (DRE-9313)

Six more readers send Linear no read of their own; their rows left
`config/linear-direct-reads.json` with the code. No groom step names a
`BUREAU_READ_CARD_MAX_AGE`, so each card and board read passes
`bureau_read.BOARD_MAX_AGE`, and each keeps passing the Linear module it is
handed (`lops`):

* `groom_context.read_epics` reads the in-flight epic lanes through
  `door_reads.board(..., scope="fleet")`. The groomer runs only in
  bureau-pipeline; a `fleet` read the door declines there reads the copy
  under its `read-fallback:` line;
* `groom_readiness.read_named`, `groom_verify`'s replacement read
  (`_Replacements._card`) and `groomer.hold_states` read through
  `door_reads.cards`, and `read_named` keeps the four fields its light read
  selected;
* `groomer._drafts_to_post` reads each Rewrite first card's description
  through `door_reads.cards`. The drain's own description read,
  `groomer.accepted_draft`, stays on Linear: it reads the description it
  then rewrites;
* `groom_lookups._search` keeps its wait and its one second ask on
  `LinearSearchTooFast`, and sends its search through
  `door_reads.linear_search`. Both its callers ask the door first: the
  problem search as it did, and the newer-cards lookup, which never asked,
  through the same `_door_search` over its paths.

`read_epics`, `read_named`, the replacement read, `hold_states` and the
newer-cards lookup skip their phase on a `linear-hold`, exactly as a failed
Linear read skips it, and ask Linear nothing. `_drafts_to_post` has no phase
to skip, so it reads the copy, as `card_via_door` does.

groomer.yml hands `groomer.py propose` and `groomer.py post` the door's four
settings. Until now `propose` got every one but `BUREAU_READ` (DRE-7821). The
`Post the verified proposal` step's `env:` names them `DOOR_READ`,
`DOOR_READ_URL`, `DOOR_READ_AUDIENCE` and `DOOR_PIPELINE_REF`, which no script
reads, and only `post` is prefixed with them, as the `Groom` step hands
`targets` its own. The tests are `tests/test_groomer_door_served_reads.py`
and `tests/test_groomer_verify_wiring.py`.

## The sweep's epic, lane and held-repo reads (DRE-9554)

Five readers in the Reconcile sweep send Linear no read of their own; their
rows left `config/linear-direct-reads.json` with the code, and
`repo_held_epics._paged` stays as a `kept` row:

* `reconcile._read_epic_records`, the pass's batched epic record, reads each
  epic's own fields through `door_reads.cards` (`EPIC_RECORD_PAGE` epics a
  read, with the first relation page), their lane moves through
  `door_reads.lane_history` (up to fifty a read) and each epic's children
  through `door_reads.children`. `_epic_record` puts the three together in
  `EPIC_RECORD_GQL`'s shape — the record's contract, which no request sends
  any more. The cards read asks the door for every comment
  (`EPIC_RECORD_DOOR_COMMENTS`, `all`) and its Linear copy for the newest 250
  (`copy_comments=EPIC_RECORD_COMMENTS`): the door's `/cards` serves 0 to 50
  or `all` and answers anything else HTTP 400, which closes it for the rest
  of the run. Until DRE-9704 the door was sent 250, and every sweep from
  2026-12-02 lost it that way. `bureau_read.check_cards_comments` now refuses
  such a window before any request, in `bureau_read.cards`,
  `door_reads.cards` and `linear_ops.card_via_door`, and
  `tests/test_card_read_comment_windows.py` fails on any call site in
  `scripts/` that sends one;
* `reconcile._read_one_epic_record`, the batch's one-at-a-time retry, reads
  the same three for one epic;
* `reconcile._blocker_epic` reads the blocker epic through `door_reads.cards`
  and its children through `door_reads.children`;
* `repo_held_epics`' held and lift passes read this repo's cards through
  `door_reads.board` and the epics' lane moves through
  `door_reads.lane_history`, so `reconcile._repo_held_read` hands them a seam
  that sends Linear nothing. `_paged` stays for
  `reconcile.medic_discharge_cards` and `inherited_red_main.held_cards`, which
  page lanes the console does not serve (Done, Canceled and Triage).

The board, children and lane-history reads ask with `scope="repo"` (the
cards read takes no scope; it names its cards), and the children read passes
`include_archived=False`, the set the Linear reads had. A door `UNKNOWN`
reads the Linear copy (`door_reads.linear_cards`, `linear_children`,
`linear_lane_history`, `linear_board`) under one `read-fallback:` line naming
the read. That fallback costs more requests than the one query it replaces —
one per epic's children — and only when the door cannot answer.

A `linear-hold` answer skips the phase and asks Linear nothing. The read
raises `BoardHeld`, the pass remembers the hold so every later read in it
asks nothing either, and `SweepSpend.phase` prints the one `read-door:
skipped` line. The two phases that swallow every other failure —
`report_epic_growth`, which would otherwise read each epic alone, and
`close_finished_epics`' per-epic guard — let the hold through. The urgent
fast path's receipt search, `reconcile._recent_urgent_moves`, does not move:
it searches the whole workspace's comments, which the door refuses this
repo, and DRE-9551 keeps it on Linear by name. No reader calls the door's
comment search yet. The tests are `tests/test_reconcile_door_new_reads.py`.

## The last four children reads (DRE-9558)

Four more readers send Linear no read of their own; their rows left
`config/linear-direct-reads.json` with the code, and after them no row there
is marked `move`. `planner_allowance.held_line` does not move: it searches the
whole workspace's comments, which the door refuses this repo, and its row
stays `kept` on DRE-9551.

* `critic_score.read_card` reads the card through `door_reads.cards` (the
  step's `BUREAU_READ_CARD_MAX_AGE`) and, when its node shows a child, its
  children through `door_reads.children`, so `has_children` counts what
  Linear's `children { … }` counted. The copy's description is whole: on
  2026-12-08 DRE-9558's 8,114 characters came back the same off Linear's
  `issues(filter: {number: …})` as off `issue(id:)`;
* `groom_readiness.read_epics` reads each named In Progress epic's children
  through `door_reads.children` and its own fields through
  `door_reads.cards` (`BOARD_MAX_AGE`), rebuilt into
  `epic_cap.IN_MOTION_NODE`'s shape (`_epic_record`);
* `merge_sweep_gate.decide` reads the merged card and the cards it blocks off
  the door as before (`door_card`), else through `door_reads.linear_cards`
  and `door_reads.linear_dependents` (`linear_card`), and an open parent's
  children through `door_reads.children` (`with_children`). The door used to
  serve no child states, so in `on` a live parent always ran the close pass;
  now `finished_an_epic` decides it on the children, from the door as from
  Linear. The merged card's own entry among them is read as `Done` unless the
  door already shows it closed, since the door's copy can predate the write
  `card-done` just made;
* `validate_card.cmd_check_children` reads the epic's children through
  `door_reads.children`.

Every children read passes `scope="repo"` and `include_archived=False`, the
set Linear's `children { … }` had. A door `UNKNOWN` reads the Linear copy
under one `read-fallback:` line naming the read. With the door off the gate
costs four requests where its one query was — the card, its relations, the
cards they name and the parent's children — so the card-done and merge-sync
request budgets in `tests/test_sweep_dispatch_scope.py` and
`tests/test_sweep_request_cuts.py` rose by three; with the door on, none of
them is a Linear request.

A `linear-hold` asks Linear nothing. The readiness read leaves the epic
unread, as the light read leaves a named card; the gate runs no pass; the card
check fails, unread, as it fails on any read it could not make. The critic's
card read has no phase to skip, so it names the hold and reads the copy, as
`card_via_door` does. The tests are `tests/test_last_door_new_reads.py`.
