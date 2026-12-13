# Switches — what each one is, why it is off, and when it may come on

A pipeline switch is a repository variable that a reusable workflow reads from
`vars.*`. The workflow treats it as live only when its value is exactly `true`.
Any other value is off, and so is no value at all. Off usually means a dry run:
the step prints what it would do and writes nothing.

Before DRE-6434 a switch that was off carried no reason. An off switch looked
like any normal dry run, and nothing could say when the reason for it was over.
Now `config/switches.json` lists every switch, and `scripts/switch_reason.py`
reads a switch's declared reason and composes the one line every reader prints.
`python3 scripts/switch_reason.py check` finds every `vars.<NAME>_LIVE` read
under `.github/workflows/` and fails on any read that has no row in the file.
This page is the version of that file a person reads.

## The switches

| Switch | Read by | What `true` does |
| -- | -- | -- |
| `PROOF_DISPATCH_LIVE` | `reconcile.yml`, `Dispatch proof runs` | The sweep starts a proof run at each PROOF card whose epic's build cards are Done and released. The sweep's `Close proof records that cannot merge` step reads it too: it closes each open record pull request whose record cannot merge, keeping its branch, instead of printing `would: close #<n>` lines (DRE-8452). So does its `Proof overdue` step: it tells each PROOF card open more than seven days, once a PT day, what it waits on and raises the day's console alert, instead of printing `would:` lines (DRE-8626). |
| `GREEN_LIGHT_REPLY_LIVE` | `reconcile.yml`, `Reply to the CEO's Green Light comments` | A comment the CEO leaves on an epic waiting in Green Light sends the plan back for a review. |
| `HYGIENE_LIVE` | `hygiene.yml`, `Decide dry run` | The scheduled hygiene run writes to the board. |
| `TRIAGE_REPAIR_LIVE` | `triage-repair.yml`, `Decide dry run` | The scheduled Triage Repair run claims parked cards and has the planner repair them. |
| `ALARM_REPAIR_LIVE` | `alarm-repair.yml`, `Decide dry run` | The scheduled Alarm Repair claims console alerts open for 2 hours and has an agent make one repair attempt on each alert's card. |
| `NAME_GUARD_LIVE` | `proof-task.yml`, `Install the name guard` | Every push the proof run makes (the agent's, the push rescue's and the shadow push) and the record pull request's body refresh refuse a person's name from the live roster. The proof run's `Push the shadow record` and `Refresh the record pull request's body` steps read it too. `Report proof result to Linear` carries it for the proof run's escalation comment, which nothing guards until its reporter reads the switch (DRE-8170); `qa-review.yml`'s `Post verdict or neutral status` reads it too: the critic's comment goes through the name redaction seam and guard before it posts, and a comment the guard still refuses is held behind a neutral status. `reconcile.yml`'s `Dispatch proof runs` reads it too (DRE-9603): the pull request it opens for a finished run's record that can merge carries the record's body, through the name redaction seam when the switch is on. |
| `MACHINE_STEPS_LIVE` | `machine-steps.yml`, `Decide dry run` | The Machine Steps run (`self-machine-steps.yml`, after every merge to `main` and once an hour) applies each merged rows file under `.github/bureau/machine-steps/` whose card carries no receipt yet: it runs the rows' commands and posts the receipt on the card (DRE-9722). Off, it prints `would run:` lines and the `shadow-run:` line, and posts nothing. No model is in the run. The first switch with an `arm` block: the sweep turns it on after five clean shadow runs ([The arm](#the-arm)). |
| `SELF_ANSWER_LIVE` | `delegated-acts.yml`, `Self-answer` | The self-answer act (DRE-9959) answers a build agent's question that waited four hours under the CEO's mandate with the agent's own recommendation, once a separate check agrees it can be undone, and posts its receipt. Off, it prints what it would do and answers and moves nothing (DRE-10082). The step's replay (`self_answer.py replay --post`) writes either way: it posts one `🔁 self-answer-replay:` comment on the epic per fingerprint, and moves no card. It runs only in bureau-pipeline, reading the whole fleet (DRE-10080). Only the CEO's go turns it on: the row carries `"go": "ceo"`, so the sweep never arms it ([The arm](#the-arm)). |
| `MANDATE_INTAKE_LIVE` | `delegated-acts.yml`, `Mandate Intake exit` | The mandate Intake exit (DRE-9959) moves a row of the newest Intake groom proposal filed under an initiative the CEO signed a mandate for from Intake to Planning, without waiting for his batch approval, and posts its receipt. Off, it prints what it would do and writes nothing. It runs only in bureau-pipeline, reading the whole fleet (DRE-10080; every act is a stub until its own card lands). Only the CEO's go turns it on: the row carries `"go": "ceo"`, so the sweep never arms it ([The arm](#the-arm)). |
| `MANDATE_CANCEL_LIVE` | `delegated-acts.yml`, `Mandate cancel` | The mandate cancel (DRE-9959) cancels a Cancel row of the newest Intake groom proposal under the CEO's mandate, restorable for 30 days, and posts its receipt and the week's tally. Off, it prints what it would do and writes nothing. It runs only in bureau-pipeline, reading the whole fleet (DRE-10080; every act is a stub until its own card lands). Only the CEO's go turns it on: the row carries `"go": "ceo"`, so the sweep never arms it ([The arm](#the-arm)). |

The Operator Agent's two switches, `OPERATOR_AGENT_LIVE` and `OPERATOR_AGENT_DO_LIVE`, left this table with its workflow (DRE-9729): the CEO's decision of 2026-11-14 retired the run in which a model plans a card's step, and the Machine Steps run applies a merged step with no model instead. Nothing reads either switch or its companion now, and the sweep plumbs none of the four variables. `config/operator-do.json`'s `never` list still names all four, so no plan or rows file may ever set one.

`config/switches.json` is the source. If this table and the file disagree, the
file is right.

The automatic epic start's switch is not in this table, and not a repository
variable (DRE-10074). It governs the CEO's own approvals, which are answered in
the plan run of whichever repository the epic lives in, and a variable reaches
only its own repository's workflows. So it is a committed file,
`config/auto-start.json`, read only through `scripts/auto_start_switch.py`, and
`python3 scripts/auto_start_switch.py show` prints its one line. It never arms
itself: its `arms` is `never`, the reader refuses any other value, and the arm
below reads only `config/switches.json`. The CEO turns it on after reading the
replay of his past approvals.

## The companion variable

A switch that is off says why in its companion, a second repository variable
named after the switch with `_OFF_UNTIL` on the end. `PROOF_DISPATCH_LIVE`'s
companion is `PROOF_DISPATCH_LIVE_OFF_UNTIL`. Its value names the cards the
switch is waiting on, as `DRE-<n>` ids separated by commas or spaces. Any other
text around the ids is kept as written.

One command declares a reason:

```
gh variable set PROOF_DISPATCH_LIVE_OFF_UNTIL --body "DRE-6141, DRE-6142, DRE-6143" -R <owner/repo>
```

To turn the switch on, set the switch to `true` and delete the companion
(`gh variable delete PROOF_DISPATCH_LIVE_OFF_UNTIL -R <owner/repo>`). A switch
that is on while its companion is still set is reported as stale.

## The step: `Read the switches`

`Read the switches` is the last phase of the `sweep` job in
`.github/workflows/reconcile.yml`; only `Settle the read-fallback alert`
(DRE-9251) runs after it. It runs on every full pass, which means
every scheduled Reconcile run, and never on a narrowed one. A failed `Sweep`
or a failed phase before it does not skip it; a gate before `Sweep` that
stops the job does (DRE-8000). The caller passes
in each switch and its companion. The step runs `python3
.bureau-pipeline/scripts/switch_reason.py`, which prints one line per switch in
the catalog, in the catalog's order, on every pass. A switch with nothing set
is still printed: it shows as `off — no reason given`. It is never left out.

Every line, plus the `linear-budget:` spend line, is copied into the run's step
summary under `### Switches — spend`.

The step never changes a variable (only the `arm` job does, see
[The arm](#the-arm)). It writes to the board in only one case,
after a switch's reason clears: it posts one receipt. Later it may raise a
console alert, and a switch that reads on resolves its alert; only when the
console cannot take that alert does a card reach the board (see
[The receipt and the alarm](#the-receipt-and-the-alarm)).

### The line grammar

Every line opens `switches: `. The rest is exactly one of:

```
switches: <SWITCH> is on
switches: <SWITCH> is on — its off-reason is stale, delete <SWITCH>_OFF_UNTIL
switches: <SWITCH> is off — no reason given
switches: <SWITCH> is off — its reason names no card: <text>
switches: <SWITCH> is off — until DRE-A, DRE-B land: DRE-A <state>, DRE-B <state>
switches: <SWITCH> is off — its reason cleared: DRE-A <state>, DRE-B <state>; the switch may be turned on
```

For example:

```
switches: PROOF_DISPATCH_LIVE is off — until DRE-6141, DRE-6142, DRE-6143 land: DRE-6141 Done, DRE-6142 Done, DRE-6143 In Review
switches: PROOF_DISPATCH_LIVE is off — its reason cleared: DRE-6141 Done, DRE-6142 Done, DRE-6143 Done; the switch may be turned on
```

A reason clears only when every card it names is `Done`, `Canceled` or
`Duplicate`.

### Reading the cards' states

A switch's cards are read from Linear in one request, however many cards the
companion names. The step makes no request at all when the switch is on, when
its companion is unset, or when the companion names no card.

A card Linear did not return is shown as `unread`. An unread card never counts
as landed, so a reason with an unread card never reads as cleared. If the read
fails, every card of that switch shows as `unread`, the error is added to the
end of the line (`— the read failed: <error>`), and the pass still finishes
with exit code 0.

## The receipt and the alarm

When a switch is off and its reason has cleared, the same pass tells a person
where they will see it, so nobody has to read a run summary. It uses the
states it already read and makes no second read of them.

**The receipt.** The step reads the thread of the first card the companion
names, in the order written. If no receipt is there yet, it posts one:

```
🔀 switch-cleared: PROOF_DISPATCH_LIVE in agent-bureau — its reason cleared at 2026-10-09 05:00 PT: DRE-6141 Done, DRE-6142 Done, DRE-6143 Done. It may be turned on: gh variable set PROOF_DISPATCH_LIVE --body true -R dreadnought-foundry/agent-bureau
```

A receipt is posted once per switch per repository. The step checks the first
line of each comment for `🔀 switch-cleared: <SWITCH> in <repo-slug>`, so each
repository posts its own receipt and none repeats. The step's line says
`receipt posted on <card>` the first time and `the receipt already stands on
<card>` after that.

**The alarm.** The receipt's time is when the reason cleared. If the receipt
is at least `alarm_after_hours` old (12 in `config/switches.json`) and the
switch is still off, the step raises a console alert at WARN, keyed
`switch_off:<repo>:<SWITCH>` with `<repo>` the repository's slug, through the
notice client `scripts/pipeline_notice.py` (DRE-7455). It is titled:

```
Switch PROOF_DISPATCH_LIVE in agent-bureau is still off after its reason cleared
```

Every pass past the bound raises the same key again. The console keeps one
alert per key, so a raise while it is open is a repeat: the text is refreshed
and nothing is delivered again. A WARN alert stays on the console and is
never emailed.

The alarm names the switch, the repository, the receipt's time, the hours
since and the cards. It then gives the operator the step, as a step and never
a question: either turn the switch on and delete its reason, or give it a new
reason naming the cards it now waits on — each with its one command. It ends
with a `## Acceptance criteria` section of two items: the switch reads `true`
and its companion is deleted, or the companion names at least one open card;
and the card is Canceled or Done with a comment saying which.

**The fallback.** When the console door cannot be reached or refuses the
alert, the client files the card this step filed before the door existed:
the same title and body, into `Planning`, deduplicated on the exact title.
The alarm is an operator step, so that card is an operator card: beside
`repo:<slug>` it carries `agent:devops` and `no-code`. `no-code` is the label
the routing vocabulary reads as OPERATOR at precedence 1
(`config/routing-verdicts.json`, `labels.map`), so Planning's label route moves
the card to the operator's queue on the label and never asks a model, and the
sweep stamps `operator-step` when it carries the card to `Hand-work`. It never
carries `needs-human`: that label is a hold, and the alarm holds nothing.

**The resolve.** A switch that reads on resolves its `switch_off:<repo>:<SWITCH>`
alert on every pass, with no all-clear copy — the console answers `not-open`
when the switch never alarmed. A fallback card filed while the door was down
is still closed by a person.

The receipt is written first, and the alarm is timed only from the receipt. A
pass that stops between the two loses nothing: the next pass finds the receipt
and times the alarm from it.

The step reads no thread when the switch is on, when any named card is not yet
terminal or is `unread`, or when `REPO` names no repository. If a read, a post
or a raise fails, the step prints why and the pass still exits 0.

Outside GitHub Actions, or with `--dry-run`, the step writes nothing. It prints
`would: post <card> — <receipt line>`, `would: alarm — <title>` or
`would: resolve <key>` instead.

The receipt is the `switch-reason-cleared` act in `config/pipeline-acts.json`
(`docs/pipeline-acts.md`).

## The arm

A new capability ships in shadow: it runs, prints what it would write, and
writes nothing (epic DRE-9716). Its switch comes on by itself after a counted
number of clean shadow runs. That is the one case where a machine turns a
switch on; every other switch is turned on by a person. The rule is generic,
and a switch opts in with an `arm` block on its row in `config/switches.json`:

```
"arm": {"clean_runs": 5, "runs_of": ["self-machine-steps.yml"]}
```

`clean_runs` is a positive whole number and `runs_of` a non-empty list of
workflow file names. The catalog is refused when either is wrong, and when the
`arm` is on a switch that `config/operator-do.json`'s `never` list names
(`OPERATOR_AGENT_LIVE`, `OPERATOR_AGENT_DO_LIVE`, which have had no row since
DRE-9729): no machine turns those on.
`MACHINE_STEPS_LIVE` carries the first, the block above, added with the
Machine Steps run (DRE-9722).

**A switch only the CEO's go turns on** (DRE-10080). A row may carry
`"go": "ceo"` instead of an `arm` block.
`load` refuses an `arm` block on a row carrying `"go": "ceo"`, naming the
switch, and so does `switch_reason.py check`; a catalog handed to the arm past `load` still arms no
such row, and prints `switch-arm: <SWITCH> in <repo-slug> — not armed: only the
CEO's go turns it on` with nothing read. So no count of clean shadow runs turns
one on. The three delegated acts' switches carry it — `SELF_ANSWER_LIVE`,
`MANDATE_INTAKE_LIVE` and `MANDATE_CANCEL_LIVE`, each read by its own step of
`delegated-acts.yml` — and none carries an `arm` block, so the arm prints no
line for them. It is the same promise the automatic epic start's committed
file makes with `"arms": "never"`, in another form on purpose: these three run
only in bureau-pipeline, so one repository variable each reaches every
reader, while the automatic start's gate runs in every repository's plan run.

### The shadow line

A capability prints one line per run, which the count reads from the run's
log:

```
shadow-run: <SWITCH> clean would-write=<n>
shadow-run: <SWITCH> clean would-write=<n> refused=<n> held=<n>
shadow-run: <SWITCH> refused — <reason>
```

Anything after `would-write=<n>` is ignored by the count, field or not.
`refused` is a run-level failure (the capability could not read what it
applies), never one item it refused: an item it refused is a field on the
clean line.

### The job: `arm`, apart from `sweep`

`python3 .bureau-pipeline/scripts/switch_reason.py arm` runs in its own job of
`.github/workflows/reconcile.yml`, named `arm`, beside `sweep`, on every full
pass, whatever the `Sweep` step's outcome. Its concurrency group is
`reconcile-arm`, without cancel-in-progress. It holds no model credential:
the `sweep` job's `Sweep` step holds `CLAUDE_CODE_OAUTH_TOKEN` for its
promotion probe (DRE-9341), so a variable write there would share a job with
a model credential. Nothing in the `sweep` job arms a switch, and no step of
the `arm` job uses an Anthropic action or holds an Anthropic or Claude Code
credential (`tests/test_switch_arm_job.py`).

The step `Arm the switches` holds the bureau App token as `GH_TOKEN`, used
only for `gh variable get` and `gh variable set`; `github.token` as
`GH_RUNS_TOKEN`, used for `gh run list` and the run logs; the App's key, for
the grant read; and the read door's variables, equal to `Read the switches`'.
It sets no `BUREAU_READ_LINES_FILE`: that file is the `sweep` job's.

### What one pass does

For each switch with an `arm` block, in this order:

1. **The workflow test.** `config/switches.json` is one file for the whole
   fleet, so a product repository reads every `arm` block. A switch none of
   whose `runs_of` files is under the calling repository's
   `.github/workflows/` reads nothing, writes nothing, and prints
   `switch-arm: <SWITCH> in <repo-slug> — skipped: no runs_of workflow in this repository`.
2. **Armable.** The switch's variable, read fresh, is unset, empty or exactly
   `shadow`; its `_OFF_UNTIL` companion names no card that is not terminal,
   read through the read door exactly as `Read the switches` reads it; and
   `REPO` is set. A switch set to `false`, or to anything else, is a person's
   hard off and is never armed.
3. **The grant.** The bureau App must hold `actions_variables=write` on the
   repository, or the line says `not armed: the bureau App holds
   actions_variables=<level>, needs write` and nothing is counted.
4. **The count.** The newest completed runs of each `runs_of` workflow on the
   default branch, at most `clean_runs * 3`, are walked newest first. A run
   logging `clean would-write=<n>` with `n` of 1 or more counts. A
   `clean would-write=0` run, which would have written nothing, is skipped,
   and so is a `cancelled` run: neither counts nor ends the walk. Any other
   conclusion than `success`, a `refused` line, or no `shadow-run: <SWITCH>`
   line ends the walk.

At `clean_runs` the pass runs `gh variable set <SWITCH> --body true -R
<owner/repo>`. Every line opens `switch-arm:`:

```
switch-arm: armed <SWITCH> in <repo-slug> after <n> clean shadow runs — runs <id>, <id>, …
switch-arm: <SWITCH> in <repo-slug> — <n> of <clean_runs> clean shadow runs
switch-arm: <SWITCH> in <repo-slug> — skipped: no runs_of workflow in this repository
switch-arm: <SWITCH> in <repo-slug> — already on — nothing to arm
switch-arm: <SWITCH> in <repo-slug> — not armed: <what failed or held it>
switch-arm: nothing armed — the catalog was refused: <why>
```

Each switch with an `arm` block prints one of the first five, and
a pass with no `arm` row prints nothing. The last is the one line a pass
prints when `config/switches.json` itself is refused, and then no switch is
read.

A run list or log the token cannot read — a stub that grants no `actions`
read, as no product repository's stub is assumed to — prints `not armed: the
runs of <file> could not be read (<gh's first error line>)`. Every failure is
a line, and the command exits 0. Outside GitHub Actions, or with `--dry-run`,
it prints `switch-arm: would arm …` and writes nothing.
