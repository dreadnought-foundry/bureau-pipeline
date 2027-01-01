# `config/` — the data files the pipeline reads at run time

Everything here exists for the same reason: the workflows that read these files
run in a product repo's GitHub Actions with **no AWS credentials** and **no
token for a private repo**, so anything they need must be a file in the public
`bureau-pipeline` checkout they already do (`.bureau-pipeline` @ `main`). None
of it is ever a runtime lookup. The one exception is the model CHOICES, which
since DRE-6939 live in a repository variable every run reads with a token it
mints (see `models.yaml` below).

- **`models.yaml`** — the code-side facts of model selection, and nothing
  else: the choices live in the home, or with no home in `CODE_DEFAULTS`, and
  a person changes one on Settings › Agents & models (see below).
- **`model-prices.yaml`** — the declared price of each model id, in USD per
  million tokens (DRE-3895). An id absent from it has no price: it cannot be
  chosen — not in the home on Settings › Agents & models, the one way a
  choice is changed, and not in `CODE_DEFAULTS` — and it cannot adopt itself.
- **`turn-budgets.json`** — how many turns a build run gets (DRE-3097). A
  `turns:<n>` label picks a rung from a closed, reviewed set; absent that the
  `size:` label maps to one; absent both it is the default, **400 since
  DRE-4361** — every run gets the top rung, and every `size:` rung is 400 too.
  The lower rungs stay in `allowed` because a card may still ask DOWNWARDS
  (the PROOF card of that epic plants a turn-cap death with `turns:150`).
  `agent-task.yml` reads it through `scripts/turn_budget.py` in the same step
  that selects the model, and prints the result in the `🧠 model-attempt`
  receipt (`turns=400`). **The set is the guard**: a card picks a rung, it
  never names a number, so a label cannot vote itself an unbounded run — the
  same rule `models.yaml` states for membership of a ladder, and the job's
  120-minute wall clock is the real ceiling either way. The module also
  reads the other direction: `runs_progress()` is how far each run on the card
  got, and since DRE-4366 `scripts/dead_run.py` reads every turn-cap death off
  it before retrying — a death at or past implementation green is BUDGET
  (one retry at the same budget, then a park, which is always a budget park),
  and a death short of it is SIZE, which goes to Planning with no retry
  (`diagnose()` is the older two-death reading, no longer called) — and
  `decide_by(turns)` (`decide_by_fraction` × the ceiling, floored at 10) is
  the turn by which a build agent must have decided to continue or hand back,
  which is what replaces the ceiling as the guard on a lost run at 400.
- **`repo-map.json`** — the relay's routing snapshot (see further below).
- **`lane-contract.json`** — the board's lanes, their clauses and their
  permitted writers (DRE-2726). `docs/lane-contract.md` is rendered from it.
- **`ledger-files.json`** — the declared ledgers, per repo (DRE-8688): a repo
  slug maps to a list of path globs, each naming a file several cards share by
  design, such as agent-bureau's count ledger
  `console/web/src/theme/rawValues*.baseline.json`. Read only by
  `scripts/plan_blocker_footprint.py`, which reads each ledger from the plan
  run's checkout and lets two cards that share only a ledger be ordered only
  where their lines touch. A ledger renamed or split out of its glob is a
  one-line edit here.
- **`parts-count.json`** — the repos whose one-time parts count is switched on
  (DRE-8844): `repos`, one entry per repo with `repo` (a key of
  `repo-map.json`), the `agent` and `initiative` labels its cleanup cards
  carry, and an optional `owned_by`, the `DRE-<n>` epic already deleting the
  copies, handed to `scripts/parts_cleanup.py file` as `--owned-by`. A push to
  `main` that changes it runs `.github/workflows/parts-count.yml` over every
  repo listed; the filer files nothing twice, so a repo already counted is
  counted again and files nothing new.
- **`tdd-exemptions.json`** — the exemptions to the TDD commit rule
  (DRE-3009): every code commit needs a test commit since the previous code
  commit, and any code commit after the first may instead carry one of these.
  Four entries, each exactly `id`, `match`, `reason` and `critic_checks`:
  `deletion` (`match: deletion-only`, detected from the diff) and `refactor`,
  `config`, `generated` (`match: trailer`, claimed with a `TDD-Exempt: <id>`
  git trailer). Adding an entry is a data edit with no code change, and it is
  its own reviewed pull request: bureau-pipeline's own `tdd` job reads the list
  at the merge base, and every other caller reads the copy beside the script,
  so a branch is never judged by a list it edited. Read only by
  `scripts/check_tdd_commits.py`, which exits 2 on a file it cannot read or an
  unknown `match`; `tests/test_tdd_commit_check.py` loads this copy on every
  pull request so a break is caught where it is made.
- **`epic-cap.json`** — the cap on epics in motion and the roll-up switch
  (DRE-5129, DRE-5134): `cap`, how many epics may be In Progress at once, and
  `count_rollup_parents`, whether a roll-up parent takes a slot. Set by the
  CEO on 2026-09-28 (`decided`, `decided_by`, `why`): 45 epics were in motion,
  14 of them real builds, so the cap fits those plus one slot, and a roll-up
  parent holds no cards of its own. An epic takes a slot only while it has a
  card left to build (DRE-5918): an open child that is not an epic, not a
  `PROOF:` and carrying none of the person marks — `operator-step`,
  `no-code`, or the CEO's own `hand-built` (`routing_verdict.person_marks`,
  DRE-6226); the rule is
  `counts_against_cap`. Read on the pipeline side only through
  `scripts/epic_cap.py`, and by the console over the GitHub contents API —
  no second copy of the number lives anywhere else.
- **`auto-start.json`** — the automatic epic start's switch (DRE-10074,
  epic DRE-9943): `live`, `arms` (exactly `never`), `arms_why`, and
  `decided`, `decided_by` and `why` (null while off). A committed file, not a
  row of `switches.json`, because the CEO's approval gate it governs runs in
  every repository's plan run, and a repository variable reaches only its
  own. It never arms itself from clean shadow runs: the reader refuses any
  `arms` but `never`. Shipped off; live since 2026-12-09 19:10 PT on the
  CEO's go (DRE-10077). Read only through
  `scripts/auto_start_switch.py`, which reads a file it cannot read or
  refuses as off.
- **`docs-merge-close.json`** — the documents close's switch (DRE-11324):
  `live` and `why`. While `live` is anything but JSON `true`,
  `merge_close_ruling` never asks the documents case and costs no GitHub
  read. Live, a `no-code` card that is not a person's step, whose merged
  pull request changed documents only and was approved at the merged head on
  its own branch, gets the `✅ Merged, documents only:` note and then moves
  to Done, through both card-done and reconcile's merged-PR backstop. A
  committed file, not a repository variable, for the reason `auto-start.json`
  is one: both callers run in every product repo's workflows. Shipped off:
  it waits on agent-bureau's relay lane guard (DRE-7327) treating that note
  as a record. Read only through `linear_ops.docs_merge_close_live`, which
  reads a missing or unreadable file as off.
- **`linear-teams.json`** — which Linear teams the pipeline reads
  (DRE-7162): `default`, the team every repo's cards are filed in unless
  named otherwise, and `repos`, a repo slug (a key of `repo-map.json`) to the
  team that repo's cards are filed in. Per repo, not per company: each company
  reaches the pipeline through its repo, and the CEO's decision of Oct. 9
  gives each company its own Linear team. It ships with `repos` empty, so
  only `DRE` is read. Read only through `scripts/linear_teams.py`:
  `team_keys()` is the `default` then each other team once, and
  `team_for_repo(slug)` is a repo's team or the `default`. A missing or
  malformed file, a team key that is not capital letters and digits, or a
  slug not in `repo-map.json` raises, never defaults;
  `python3 scripts/linear_teams.py check` validates it. A reader asks Linear
  for every team named, as `team: {key: {in: $teams}}`. Converted so far:
  the epic cap's three reads and the groom pack's closed cards. The other
  scripts still filter on `DRE` written in, each listed with its line count
  in `tests/test_linear_team_literal_guard.py` until the card that converts
  it takes it off — so a company on its own team is not yet promoted,
  WIP-capped or created into by the sweep.
- **`epic-growth.json`** — when an epic has grown far enough past the size
  the CEO approved that the sweep asks him about it again (DRE-6414):
  `ratio` and `minimum_added`. An epic has crossed when its cards still open
  — children not in Done, Canceled or Duplicate (DRE-6501) — are more than
  `ratio` times the approved size AND at least `minimum_added` more — more
  than double, and at least ten more. The growth record on the epic still
  counts every card; only the question reads the open ones. The approved size is the
  green-lit count, or the count on his newest re-approval or withdrawn
  question. The numbers are the card's own example, not a CEO decision
  (`decided_by` says so), so changing them is an ordinary edit. Read only
  through `scripts/epic_growth.py`.
- **`planner-allowance.json`** — the one limit left on planners (DRE-8616,
  the CEO's "No limit, slow down near empty" of 2026-10-31, epic DRE-8539;
  `architecture/decisions/adr-planner-cap-removed.md`). Exactly five keys:
  `threshold_remaining`, the allowance at or above which a planner starts at
  once; `wait_minutes`, the boundary a held planner re-reads on;
  `hold_max_minutes`, after which it starts whatever the reading;
  `stagger_seconds`, the gap between held planners' starts, in the CEO's
  Planning order and then oldest `held` first, capped at `wait_minutes`; and
  `fixture_low_reading` (`repo`, `title_marker`, `remaining`), the live
  proof's one declared seam — the first read of a sandbox card whose title
  carries the marker reports that `remaining`. Read only through
  `scripts/planner_allowance.py`, which finds it beside itself and raises on a
  bad file rather than defaulting; `python3 scripts/planner_allowance.py check`
  validates it, and refuses `hold_max_minutes` plus `wait_minutes` at or above
  the Planning stall window in `lane-contract.json`, because a held card posts
  nothing between its `🪫 planner-hold: held` and `started` receipts.
  `plan.yml` reads it in its `Planner allowance — start or wait` step, after
  the duplicate-dispatch guard and before any model step (DRE-8617), and the
  plan job's `timeout-minutes` is the planner's own budget plus
  `hold_max_minutes` plus `wait_minutes`, so raising either means raising
  that clock too — `tests/test_planner_allowance_wiring.py` holds the sum.
- **`whats-new-cutover.json`** — the switch for the What's New rule
  (DRE-5576): `enforced_from`, the UTC instant from which the merge gate holds
  a pull request opened without a `What's new:` line, and `why`. Absent, the
  rule is off. Read only through `scripts/whats_new.py` (`enforced_from`,
  `enforced_for`); `standards/whats-new.md` says when it bites. The instant is
  the time the file was written, never a future date, so a pull request opened
  before it is never held. The critic reads no opening time: once the file is
  present it names a missing line on any pull request it reviews.
- **`routing-verdicts.json`** — the routing vocabulary (DRE-2724).
  `docs/routing-verdicts.md` is rendered from it.
- **`planning-shapes.json`** — the planning shape vocabulary (DRE-2843):
  one-off, epic, roll-up, and per shape the lane it goes to, the actor accountable
  for it there, whether the sweep may promote it and the marks it applies. Read
  through `scripts/planning_shape.py`. Shape is **not** size — `size:XS`…`size:XL`
  mean effort, and a `size:L` one-off is legitimate. `scripts/planning_route.py`
  turns a shape into the route a card takes out of Planning (DRE-2844): the
  destinations below are the ones `plan.yml` sends cards to, and a card carrying
  no shape is refused rather than defaulted.
- **`pipeline-acts.json`** — every autonomous act the pipeline can take
  (DRE-2825): a refusal, a recovery, a hold or a progress act, and per act its
  tag, the state it leaves the work in, the next actor, what it discharges,
  the workflow expected to act on it, and its **cadence** — `cadence_s`, the
  longest silence in seconds after which that act's work reads as stuck, with
  `cadence_why` saying where the number came from (DRE-3298). A `dispatched`
  act takes the run's own job timeout; a `progress` act takes the number the
  console declared for it — MEASURED against live runs for DRE-3389's three,
  read off the bound the operation cannot exceed for DRE-3521's six release
  stages; every other act has handed the work to a person
  and declares `null`, which the console renders as "parked" and never as
  "overdue". There is no default — a missing field, a `cadence_s` that is
  neither a positive integer nor `null`, and an empty `cadence_why` each fail
  the check. **`progress`** is the fourth kind (DRE-3389) — the ⏳ build
  heartbeat, the review run, the gate's re-check on a pull request, i.e. the
  ordinary life of a card, and since DRE-3521 the six stages of a release-train
  run. It holds nothing and repairs nothing, its cadence comes from the console
  rather than from a timeout here (nothing times a healthy build),
  and the idempotency-key rule below does not apply to it because a heartbeat
  repeats by design. A `progress` act at the END of a journey declares `null`
  like anything else nothing follows — `release-live` is the one. Read and written through `scripts/pipeline_act.py`,
  which reproduces each existing receipt body **byte-identically** and only
  appends a trailer — the tags are live idempotency keys and per-sha budget
  counters, so rewording one makes every in-flight PR's receipts invisible.
  `python3 scripts/pipeline_act.py check` binds the file to the code both
  ways: a declared tag no code emits fails, and an emitted tag nothing
  declares fails. Since DRE-2826 every declared act EMITS its trailer, and the
  file carries a second block, **`unconverted`** — the receipt sites that do
  not, one row each with the reason. `python3 scripts/check_act_receipts.py`
  is the other direction of the binding: every call in `scripts/` and
  `.github/workflows/` that WRITES a comment — the `gh` forms, `_post_pr_note`,
  a card comment in either its Python or its shell spelling, and `gate_note.py`
  with the `gh api` POST it posts through — either composes through the writer
  or has a row there, and a row must match exactly one real site (by file,
  anchor, and the workflow step when one file posts the same command from
  several) — so the block is a countable debt, not a mute button.
  A third block, **`console`** (DRE-3091), names the file's reader in the OTHER
  repository — agent-bureau's `console/backend/receipts.py` and its `ACTS`.
  `python3 scripts/check_act_consumers.py check` fails when this file declares
  an act the console does not carry, so the sequencing rule is enforced rather
  than remembered: **a new act ships console-first**, and the pipeline PR
  cannot merge ahead of the console one. `docs/pipeline-acts.md` is that rule
  written down, with the two mornings that produced it. Offline the guard
  SKIPS with the reason printed — never a silent pass — and the `act registry
  consumers` job in `tests.yml` is where a skip is red.
- **`holds.json`** — every code path that applies the `needs-human` hold
  (DRE-6173). The contract's vocabulary first — `reasons` (each with its fixed
  `lifts`, its `why` and where its lift sends the card), `lift_kinds`,
  `universal_lift` (`card-closed`), `readers`, and the `stamp` and `lift_line`
  grammars — then `sites`, one row per writer: `file`, `scope` (the enclosing
  Python function, `<module>`, or the workflow step's `name`), `anchor` (a
  phrase in that scope's text that is never the label-write line), `reasons`
  (each `{reason, lifts, tried_first}`, where `tried_first` is
  `{step, receipt}` or `none — <reason>`), and `readers`. Read only through
  `scripts/hold.py`. `python3 scripts/hold.py check` DISCOVERS the writers in
  the tree and fails when one has no row, when a row's anchor matches nothing
  or two sites, when a row names a lift kind the contract does not fix for its
  reason, or when a `tried_first` receipt occurs nowhere under `scripts/` or
  `.github/workflows/`. `docs/holds.md` is the page a person reads.
- **`triage-reasons.json`** — every code path that moves a card into
  `Triage`, and the reason it writes on the card (DRE-7525). In `holds.json`'s
  shape — a `_readme`, `version`, then `reasons`, one row per unit that posts a
  reason: `unit` (`<file>#<function>` or `<file>#<step>`, as
  `green_light_rows.unit_of` names it), `reason_at` (the unit whose text
  carries the reason: the unit itself or a discovered caller of it), `anchor`
  (a phrase of that reason, or a constant the unit names, never the lane-write
  line) and `note` (what the reason tells a reader); and `unreasoned`, one row
  per unit that posts none, with its `why`. Read only through
  `scripts/triage_reasons.py`. `python3 scripts/triage_reasons.py check`
  DISCOVERS the Triage writes (`ready_lane_writers.writes`) and fails when a
  unit has no row, a row names a unit that no longer writes Triage, an anchor
  is not in its `reason_at` text, a `reason_at` is not a caller, an
  `unreasoned` row has no `why`, a unit is in both blocks, or a write's lane
  cannot be read. `docs/triage-reasons.md` is the page a person reads.
- **`switches.json`** — every pipeline switch (DRE-6434): a repository
  variable a reusable workflow reads from `vars.*` and treats as live only when
  it is exactly `true`. In `holds.json`'s shape — a `_readme`, `version`, the
  contract's `companion_suffix` (`_OFF_UNTIL`: a switch that is off says why in
  `<SWITCH>_OFF_UNTIL`, naming the `DRE-<n>` cards it waits on),
  `alarm_after_hours` (read by the sibling that alarms on a reason that has
  cleared), then `switches`, one row per switch: `name`, `reader` (the
  workflow file that reads it), `step` (the step name in that file) and
  `means` (one sentence). Read only through `scripts/switch_reason.py`, which
  also composes the one line every reader prints about a switch.
  `python3 scripts/switch_reason.py check` DISCOVERS every `vars.<NAME>_LIVE`
  read under `.github/workflows/` and fails, by name, on a read with no row
  and on a row whose `reader` does not read `vars.<name>` inside its `step` —
  the list is derived from the workflows, never restated. The sweep's
  `Read the switches` step prints every row on every full pass (DRE-6436), so
  a row added here also owes that step its variable and its `_OFF_UNTIL`
  companion — `tests/test_switch_reason.py` fails by name until it has them.
  `docs/switches.md` is the page a person reads.
- **`blocker-classes.json`** — the classes a build agent's blocker reason can
  belong to (DRE-6438). In `holds.json`'s shape — a `_readme`, `version`, the
  `stamp` the agent writes on the first line of its note (`blocker-class: `),
  the `marker` the poster opens its comment with (`🛑 Agent blocked:`), the
  `default` class (`question`), then `classes`: `nothing-to-change`,
  `wrong-repo`, `branch-without-pr` and `question`, each with `means` (one
  sentence), `phrases` (lower-case substrings that name the class when they
  appear in a reason) and `action` (the `scripts/<module>.py` that resolves it).
  Read only through `scripts/blocker_class.py`. `python3
  scripts/blocker_class.py check` fails, by name, on a class with no `means`, a
  non-default class with no phrase, a phrase under two classes, a `default`
  that is not a class, and an `action` missing or not a `[a-z_]+` module name.
  `docs/blocker-classes.md` is the page a person reads.
- **`bug-levels.json`** — a bug's P0 to P5 level (DRE-9962): `source`, the
  agent-bureau ADR and the commit its six definitions were copied from word
  for word, then `levels` (`level`, `name`, `definition`), `critic_confirms`
  (the levels the triage pass takes to the critic before it writes a receipt
  — a rule for the writer, never checked when a level is read),
  `front_of_queue` and `groomer_batches`. Read only through
  `scripts/bug_level.py`. `docs/bug-levels.md` is the page a person reads.
- **`operator-step-kinds.json`** — which operator steps in Hand-work a machine
  could do and which a person must (DRE-8650): a `_readme`, `person.phrases`
  (the phrases that name a person acting — a bare `sign-in` is not one), then
  `kinds`, an ordered list of the five machine kinds (`variable`,
  `linear-admin`, `bot-pr`, `deploy`, `script`), each with `why` and
  `phrases`. Read only through `scripts/operator_step_kind.py`, whose
  `classify` matches each phrase case-insensitively and whole: a person phrase
  wins, then the first kind matched, and no match is a person's. The hygiene
  lane `scripts/hygiene_hand_step.py` labels each Hand-work operator step
  `hand-step:machine` or `hand-step:person` by it, and nothing else reads it.
- **`operator-agent.json`** — the operator agent's fixed routes (DRE-8743,
  epic DRE-8738): exactly six keys, no `_readme`. `ceo_acts`, the six acts the
  CEO kept on 2026-10-30 (`{"id", "label", "phrases"}` each);
  `destructive_go`, two phrase lists that must both match; `studio_access`;
  `deploy`; `studio`, the `blocker`, `deploy_epic` and `never_blocker` ids the
  apply reads, and `host_limits`, this repo's one copy of what the studio host
  cannot do as built, with its `source` and the day it was `read_on`; and
  `leave_alone`, the cards the agent never takes (`{"card", "why"}`). Read only
  through `scripts/operator_rules.py`, whose `load_rules` refuses a table that
  breaks the shape. A kept act wins over `destructive-go`, which wins over
  studio access; no match is the model's to read. A phrase's last word matches
  in the singular or the plural, so each phrase is listed once, as its fixture
  sentence writes it. Every phrase is quoted from
  a sentence of `tests/fixtures/operator-agent-board-2026-11-01.json`, and
  `tests/test_operator_rules.py` pins every fixture card the table sends to
  the CEO or to the studio host.
- **`machine-steps.json`** — machine steps as rows (DRE-9783, epic
  DRE-9716): a `_readme`; `dir`, where a card's pull request commits its rows
  files (`.github/bureau/machine-steps/`, each `DRE-<n>-<slug>.json` holding
  one plan in `operator-do.json`'s shape); `switch`, the repository variable
  that keeps the applier in shadow (`MACHINE_STEPS_LIVE`); and `applied_in`,
  the repo slugs whose pull requests carry rows that get applied
  (`bureau-pipeline` only). Read through `scripts/machine_steps.py`,
  whose `load_config` refuses a `dir` without its trailing `/`, an empty
  `switch` or an `applied_in` that is not a list of slugs; its `check` runs in
  CI over the committed directory (`tests/test_machine_steps_files.py`).
  `applied_in`'s one other consumer is DRE-9728's plan check, which reads it
  to decide where a plan's `machine-steps` block may go.
- **`operator-do.json`** — the steps the operator agent may carry out itself
  (DRE-8922, epic DRE-8738; grown by DRE-9719): a `_readme`; `max_ops` (20,
  one plan's cap), `max_repos` (3, the repositories one plan may name),
  `max_do_per_pass` (3), `max_close_per_pass` (10) and `pr_wait_days` (14);
  `org`, the one organization a plan's repository may open; `never`, the
  agent's own switches and their `_OFF_UNTIL` companions; `never_branches`;
  `scripts`, the one script a `script` op may run and its one argument form;
  `workflows`, the workflows a `workflow-dispatch` op may run, each with the
  `repos` it may run on and a `why`; and `kinds` — exactly `variable`,
  `bot-pr`, `linear-admin`, `script` and `workflow`, each with its
  `credential` (`GH_TOKEN`, `LINEAR_API_KEY` or `GH_DISPATCH_TOKEN`), its
  `mint`, its `grants` (the bureau App permissions its commands need on each
  repository the plan names) and its `ops`, each op with `fields` (name to
  type), `writes` and the argv `command` it becomes. Read only through
  `scripts/operator_do_ops.py`, whose `load` refuses `deploy`, a kind outside
  `operator_step_kind.MACHINE_KINDS`, any other credential, a kind with no
  `grants` or a level other than `read` or `write`, and a command naming an
  undeclared field, and whose `check` refuses a plan that names an op not in
  the file, more than `max_repos` repositories, or a target the card's own
  text does not quote. `check(..., row=True)` checks a row as declared: it
  never classifies the card's text and compares each op with the plan's own
  `kind`.
- **`notice-writers.json`** — every writer that files a Linear card
  automatically (DRE-7452): a `_readme`, `found`, then `writers`, one row per
  writer with `id`, `repo` (`bureau-pipeline` or `agent-bureau`), `file`,
  `title` (the pattern it files), `disposition` and `reason`. `notice` is a
  writer the pipeline-notices epic repoints to a console alert, carrying its
  `notice_key` from that epic's contract; `kept` stays a card, and its `reason`
  opens with `work`, `decision` or `record`. A row may name a `site` — the
  function or workflow step that files its card — when its file holds other
  writers too. `python3 scripts/notice_writers.py check` DISCOVERS every
  card-creating file and fails, by name, on one no row declares for its repo;
  it reads agent-bureau only when given `--agent-bureau-dir`, and this
  repository's CI runs it without that flag (`tests/test_notice_writers.py`).
  `report` reads each notice row as `repointed`, `still-files-cards` or
  `unread`, and always exits 0.
- **`decided-for-you.json`** — the decisions the pipeline already makes for
  the CEO, declared once as the table his emailed "decided for you" list is
  read from (DRE-9963): `schema` (`decided-for-you/1`), then `kinds`, one row
  per kind with `id`, `opener`, `requires` and `words`, the sentence the email
  shows. A comment body is of a kind when its first non-blank line starts with
  the `opener` and every `requires` string starts one of its lines — exact,
  case-sensitive line prefixes, first match in table order wins. Today's kinds
  are `one-off`, `parked`, `mid-epic-addition` and `alarm-repaired`, each read
  from a receipt a pipeline writer already posts, then the three delegated
  acts' (DRE-10079, epic DRE-9959): `self-answered`, `intake-exit` and
  `groomer-canceled`, read from the `🤝 self-answer:`, `🚪 mandate-intake:` and
  `🗑 mandate-cancel:` receipts. Their posters are `scripts/self_answer.py`
  (DRE-10082), `scripts/mandate_intake.py` (DRE-10083) and
  `scripts/mandate_cancel.py` (DRE-10084), and the suite reads their live
  render. `scripts/decided_for_you.py`
  reads it (`kinds()`, `kind_of(body)`, and `decisions_on(comment_records)` for
  a whole thread). A body of a kind is an entry only when a pipeline writer
  authored it and its decision still stands: a `parked` verdict named by
  `routing_verdict.retired_fingerprints` is not, nor a planner `one-off` once
  `planning_shape.shape_on` no longer reads `one-off` (a hand stamp overrode
  it); `mid-epic-addition`, `alarm-repaired` and the three delegated acts'
  kinds are events with no liveness question — a later restore does not
  un-happen a cancellation. A reader of its own copy owes both checks. agent-bureau's morning
  briefing reads its copy (DRE-9966). `tests/test_decided_for_you.py` holds
  every opener and requires string to what its writer prints, so a writer that
  rewords its receipt turns the suite red. It names no person.
- **`delegated-acts.json`** — what the three delegated acts of epic DRE-9959
  (the self-answer, the mandate Intake exit and the groomer's cancellation)
  read, declared once (DRE-10079): `window` (`from`, `to`, `zone`) and
  `post_on`, the window the three replays read and the card they post on;
  `self_answer` (`wait_hours` a question waits, `per_pass`, and the
  `spending_phrases` that keep a question for the CEO); `mandate_intake`
  (`per_pass`); `mandate_cancel` (`weekly_cap` per initiative, `restore_days`
  a cancellation stays restorable, `per_pass`); and `reversible_check`
  (`per_run`). Read only through `scripts/delegated_acts.py`'s
  `delegated_acts.config()`, which refuses a file missing any of those keys,
  carrying any other, or holding a value of the wrong kind. The drafts a
  replay uses for an initiative with no signed mandate are not copied here:
  `delegated_acts.draft_mandates()` reads them from `auto-start-replay.json`.
  The same module holds the acts' shared reads — each card's mandate off its
  Linear initiative (`mandates_for`), the CEO's decline of one proposal
  (`declined`), and which comment is a card's question and which receipt is
  the reversible check's verdict on it (`question_of`, `verdict_for`). The
  acts' three switches are repository variables (DRE-10080), never keys here.
- **`proof-reach.json`** — what a dispatched proof run can read, declared once
  (DRE-6605). Four keys, in order: `github` (the proof workflow, its two mint
  steps, the `owner` they are scoped by with no `repositories`, the
  `permissions` both ask for and the `optional_permissions` only the wide one
  asks for — no organization is listed, the unreachable repos are derived from
  `repo-map.json` by owner), `readings` (each `held` true, false or
  `"optional"`, an optional one held only for the slugs its `held_for` names,
  with the patterns that find it in one criterion, the card it was read off and
  the sentence `briefs/proof.md` carries for it; `queries_declared_by` points at
  the product's own script rather than copying its list), `log_lines` (the
  tagged lines a criterion may quote and what prints each) and `causes` (the
  four cause words a proof row is filed under). Read only through
  `scripts/proof_reach.py`: `out_of_reach(criterion, …)` names each reading a
  criterion asks for that the run cannot make, and `python3
  scripts/proof_reach.py check` fails, by step and input, when either mint in
  `proof-task.yml` drifts from `github`, by reading when the brief loses its
  sentence, and by tag when a printer's constant changes.
  `tests/test_proof_task_workflow.py` derives the mints' permission sets from
  it rather than restating them.
- **`critic-audit-dre2649.json`** — the held-back review the critic is scored
  against (DRE-2685), transcribed once with a quote per judgement.
  `docs/critic-score-dre2649.md` records the run.
- **`planner-audit.json`** — the dimensions the PLANNER is scored on (DRE-3016),
  read by `scripts/planner_score.py`. It carries no judgement rows and that is
  the difference from the file above: the planner's held-out answer is
  **history** — the merged PR's file list, the turn-cap receipts, the readiness
  guard's returns, the escalations, the plan critic's send-backs — read live on
  every run rather than transcribed. One dimension, `proof-and-demo`, is
  excluded as contaminated because `plan.yml` runs `scripts/proof_and_demo.py`
  and the planner cannot leave the workflow without the answer; the exclusion
  names that gate in `enforced_by` and `planner_score.py check` fails if the
  workflow stops running it. `docs/planner-audit.md` records the first run.
  The `split-rate` dimension (DRE-3079) is the one that reads the split ledger
  rather than a receipt — see **The split ledger** below — so it names it in
  `ledger` (the path the ledger was committed at until DRE-6056, kept as the
  record it is; `planner_score.py check` asks only that a ledger is named),
  and `ledger_injected_at` is the date that ledger reached the planner. It is
  set: `2026-09-10T22:16:25Z` — 2026-09-10 15:16 PT — the merge of DRE-3359
  (PR #359), which is the injection that actually shipped. Bucketing is by
  month: every month earlier than 2026-09 reports BEFORE, and 2026-09 itself
  and everything after it report AFTER. The caveat the boundary carries is
  that the `after` side is not a clean month yet: September straddles it and
  the shipped reader has two sides, not three, so September's `after`
  figure includes cards cut before the planner had ever seen the ledger. A
  bucket with no finished cards still reports UNKNOWN rather than an empty
  bucket that would read as an improvement. `docs/split-ledger-audit.md`
  records the reading the date was set from.
- **`groomer-audit.json`** — the dimensions the GROOMER'S JUDGEMENT is scored on
  (DRE-3155), read by `scripts/groomer_score.py`. Like the two files above it
  carries no answers, only the vocabulary: the audit table's exact header (one
  contract, shared with DRE-3151 which records the table and DRE-3150 which
  writes the proposal), the calls a column may take, and the dimensions —
  `placement` and `likely-done` scored, `trigger` and `unranked` counted and
  never scored. The held-out answer is the CEO's own, written on DRE-3151 before
  he reads the model's reasons, and it arrives on stdin: nothing in the scorer
  reads Linear or GitHub. One dimension, `constraints`, is excluded as
  contaminated because `groomer.sequence` applies collisions, blockers, epic
  units and capacity after the model's order; the exclusion names those
  functions in `enforces` and `groomer_score.py check` fails if
  `scripts/groomer.py` stops defining one of them.
- **The split ledger** — every card that did not fit one run (DRE-3077) — is
  **no longer a file here** (DRE-6056). The CEO decided on 2026-10-06 that the
  planner reads the split history from our own database, so the daily job that
  derived it and committed it through a bot pull request is retired, and so is
  the committed copy. The plan job derives it at the start of each run, on
  both the `plan` and the `review` route, with `python3 scripts/split_ledger.py
  derive --out "$RUNNER_TEMP/split-ledger.json"`, and exports
  `SPLIT_LEDGER_PATH`, which `split_ledger.load()`, the planner's context and
  the critics read. `derive` makes ONE read-door call, `GET
  /api/v1/pipeline/split-history` (agent-bureau DRE-6054, since DRE-6055),
  which serves the rows the console derives from its own record of the board
  with its copy of the readers (`console/backend/split_history.py`) — derived
  rows only, never a description or a comment body — and adds each row's `url`
  and `piece_files` (read from GitHub; a repo this token cannot see records
  `UNKNOWN`, never `0`). A derive that fails leaves the path unset, and with no
  path `load()` raises `LedgerError`: every reader says the ledger could not
  be read, never a stale file. **The population DISCOVERS itself** (DRE-3356):
  the turn-cap and hold receipts, the hand-back receipt and a successor's
  citation of the card it was cut from, plus the seed cards, bounded by
  **`--window-days`** on `createdAt` (90 by default, recorded as
  `window_days`). A read the door could not make, and a card it could not
  place in the window, are named in the ledger's own `source` sentence. Every
  row carries **`created_at`** (ISO-8601 UTC or `UNKNOWN`, never `""`), and
  **`monthly`** carries one record per calendar month the window touches —
  `planner_children`, `split`, `died` and `complete`, where an incomplete month
  is a PARTIAL count, not a low one. Every field the ledger carried before
  DRE-3356 keeps its name and its type, because the context renderer
  (DRE-3358) and the plan critic's ledger check (DRE-3079) read them.
  `docs/split-ledger-audit.md` is the historical record of the committed file.
- **`linear-identities.json`** — the three non-human Linear users (DRE-3172,
  DRE-3628): `fleet` (`Agent-Bureau` — every sweep, planner, merge-sync, the
  relay and the console), `operator-tools` (`bureau-tools` — the operator's
  scripts and assistant sessions) and `sandbox` (`bureau-sandbox` —
  `bureau-harness`'s stubs and this repo's `harness.yml` driver). Per
  identity: the display name it must resolve to, the environment variable the
  check reads its key from, where the key actually lives, what it is for, and
  the rules `must_not_be_admin` and `must_differ_from` the others. Linear's
  2,500 requests/hour limit is PER USER, so three users are three budgets —
  that is the point, and it is what silently stops being true when a key lands
  on an admin or two keys land on one user (probe traffic on `main` spent the
  fleet's hour that way on 2026-09-09, wave DRE-3530). **No ids in the file**: an id pinned in a file is what goes stale
  on rotation; the check prints the id it resolved. Read by
  `scripts/check_linear_identities.py`, and by `scripts/linear_ops.py` for the
  one thing it needs from it: the set of names a run may DECLARE in
  `LINEAR_IDENTITY` (DRE-3321), which the seam prints as the last part of its
  rate-limit refusal and its `linear-budget:` line so a dry bucket names its
  owner. `linear-sync.yml`, `plan.yml`, `agent-fix.yml` and `verify.yml`
  declare `LINEAR_IDENTITY: fleet` at job level; `reconcile.yml`,
  `agent-task.yml` and `qa-review.yml` take the word from their CALLER
  instead, as the `linear_identity` workflow_call input defaulting to `fleet`
  (DRE-3630), so a stub on its own Linear key — the sandbox's — names its own
  budget rather than printing the fleet's while spending its own hour. A run that declares
  nothing prints `undeclared`, never a guess. No workflow reads the file itself — CI holds
  the fleet key, as `secrets.LINEAR_API_KEY`, which is the name the
  operator-tools key wears on the operator's machine, and — where the console
  has published it — the planner's OAuth token as `secrets.LINEAR_PLANNER_KEY`
  (below).
  **An identity may have several HOMES** (DRE-3334): one key is not kept in
  one place, so `homes` declares the extra copies, each with its own `name`,
  `env` and `lives_in`, and the identity's own `env`/`lives_in` are its first
  home. The fleet declares two. `relay`, read from `LINEAR_API_KEY_RELAY`, is
  the relay Lambda's own key in AWS Secrets Manager
  `bureau/relay/linear-api-key` — because the relay's deploy used to copy the
  operator's key into that secret, which would silently put every parking
  reason and escalation the relay writes on the operator's budget.
  `planner-oauth`, read from `LINEAR_PLANNER_KEY`, is the planner's OAuth
  token (DRE-5589): the same Agent-Bureau user on its own 5,000-an-hour
  bucket, kept fresh by the agent-bureau console in Secrets Manager
  `bureau/linear-oauth-planner/agent-bureau-token` and published as the repo
  Actions secret `LINEAR_PLANNER_KEY` in the form `Bearer <access token>`
  (DRE-5587). Linear meters it at 5,000 requests an hour against the API
  key's 2,500, but at only 2,000,000 complexity points against the API key's
  3,000,000. `plan.yml` — and since Stage 2 (fix #12) `agent-task.yml`,
  `agent-fix.yml`, `qa-review.yml`, `verify.yml` and `proof-task.yml` in a
  repo that sets the variable `LINEAR_AGENT_BUCKET=planner` (review item 29),
  and since DRE-8716 `reconcile.yml` in every repo whose variable
  `LINEAR_SWEEP_BUCKET` is not `fleet` (an opt-out, where the agents' is an
  opt-in), and no other workflow — reads it ahead of the fleet key, steps back onto the
  fleet key on a 401 — never on a rate limit — and its `linear-budget:` line names
  `budget: planner-oauth` while the token is what it spends, which is
  how `scripts/check_linear_budget.py` keeps that spend out of the fleet
  key's row. Nothing in this repository refreshes the token; the console is
  its only refresher (DRE-2532). Every home
  is resolved and judged, and `one_user_per_identity` says every home of an
  identity is the same user as its first. An identity's user IS its first
  home's user, so the two rules that judge the identity — `display_name` and
  `must_differ_from` — are asked of first homes only and a second home
  answers to `one_user_per_identity` instead; otherwise a bad relay copy
  prints the fleet's name as the key that collided, which is the one key the
  reader would then wrongly rotate. `must_not_be_admin` is asked of every
  home: it is a fact about the key in front of it. The operator runs, with
  `LINEAR_API_KEY_FLEET`, `LINEAR_API_KEY_RELAY`, `LINEAR_PLANNER_KEY`,
  `LINEAR_API_KEY_SANDBOX` and `LINEAR_API_KEY` in the environment:
  `python3 scripts/check_linear_identities.py check`. A key that
  is absent is `UNKNOWN` and exits non-zero, never OK.
- **`untrusted-tags.json`** — the switch for the untrusted-text tags
  (DRE-9847): `{"from": null}` (off) or `{"from": "YYYY-MM-DD"}`, on from that
  date in America/Los_Angeles. Read only through `scripts/untrusted_tags.py`,
  whose `TAGS_PATH` resolves against the script's location like
  `effort_sweep.SWEEP_PATH` — never the working directory. A missing file is
  off; a present, malformed one is refused (`ValueError`, exit 2), never read
  as off. While off, the tag helper and the sanitizer's `tags` mode return
  empty tags and `sanitize_untrusted.py` defangs exactly what it did before,
  so every prompt renders byte for byte as it did. While on, each fence's
  text sits between `<untrusted-text id="<ID>" source="<SOURCE>">` and
  `</untrusted-text id="<ID>">`, the ID one per job, and a card line opening
  with that shape is defanged. `python3 scripts/untrusted_tags.py check
  [--log] FILE...` says whether every fence in a rendered prompt is tagged,
  prints `files=<read>/<given>` on its line, and exits 2 naming every file
  it could not read or that yielded no prompt — a partial read is never a
  pass.
  It ships off: a later card of the epic sets the date, once the effort levels
  have settled, so the pass rate before and after the tags is read at one
  effort (agent-bureau's ADR `adr-prompting-opus-5-5-and-fable-5-2.md`, D5).
  Every `model_fallback.py select … --card <DRE-N>` prints one stderr line
  after its `effort-level:` line, `untrusted-tags: card=<DRE-N> state=<on|off>`
  (DRE-9851), and `scripts/untrusted_tags_census.py count` reads those lines
  into the build pass rate and cost per finished card for the 14 days before
  `from` and the 14 days from it (`docs/untrusted-tags-census.md`).

---

# `models.yaml` — the model config's code-side facts (DRE-2316 / DRE-2317 / DRE-3015 / DRE-6983)

## The choices live in the home (DRE-6939)

The CHOICES — which models a group runs on and in what order, which group an
agent is in, a group's name and purpose, a project's own model — live in
**the home**, and this file holds none of them (DRE-6983):
the GitHub Actions repository variable **`BUREAU_MODEL_CHOICES`** on
**`dreadnought-foundry/bureau-pipeline`**, one JSON document for the whole
fleet, written by the console through the bureau App. Every selecting run reads
it when it first asks which model to use (`scripts/model_home.py`, through
`model_fallback.use_home`): the home first, and **the defaults in the code**
(`model_fallback.code_defaults()`, which returns `CODE_DEFAULTS` in
`scripts/model_fallback.py`) otherwise. **A choice is changed on the console's
Settings › Agents & models page**, which writes the home, and it is in force
from the next agent run — a configuration value, with no pull request (the
CEO's decision of 2026-10-11).

Which of the two is in force is read off a run's `model-home:` line, never
assumed. **`docs/model-choice-levers.md`** (DRE-7195) records the reading with
the run lines that show it, when a change to this file reaches the fleet, and
the one-step rollback each sibling of DRE-7184 pulls, and says which runs it
could read. While a run reads `unreadable` or `not set`, the defaults in the
code are in force. Once a run reads `read`, a change
written to the home is in force on the next run in each organization, with
no pull request.

Two environment names point a process at the home:
**`BUREAU_MODEL_HOME_TOKEN`** (a bureau App installation token for this
repository that can read its variables; the reader makes one GET with it) and
**`BUREAU_MODEL_HOME_FILE`** (a path to a local copy, read instead of the API).
A name counts as set when it is in the environment, even empty — an empty token
is a mint that failed, and the reader's line says `the token mint was refused`
and `the built-in defaults are in use`. With neither, nobody asked for a home: the run is on the
defaults in the code, exactly as before the home.

A run gets the token from its own job (DRE-6940). A run's boot token is
minted for the calling repository only, so each job holding a step whose
process reads the home carries a `Mint the model-home read token` step (id
`model_home`, owner `dreadnought-foundry`, repository `bureau-pipeline`,
`continue-on-error: true`, and no `permission-*` input), and hands
`${{ steps.model_home.outputs.token }}` to those steps alone — never a job
output or `$GITHUB_ENV`, so the agent steps beside them never hold it (and the
harness hands it to its selector child, never to the agent it launches). A
token lives an hour and a model step can pass it, so a reading step after a
model step reads a re-mint placed after that step instead, id
`model_home_<suffix>`, gated as the step is — plan.yml's capacity checks and
critic selections do. Which
steps read the home is declared in the scripts: a module-level
`READS_MODEL_HOME` names the CLI commands whose process reads it, or `("*",)`
for every one. `scripts/check_model_home_scope.py`, a step of Pipeline Tests,
fails a reading step without the token and a script that reaches the home
without the declaration.

**Why the mint asks for no permission subset (DRE-7230).** The pinned
`actions/create-github-app-token` (v3.2.0, and v3.3.0 and v3.4.0 after it,
whose `action.yml` is byte-identical to v3.3.0's) declares no input for
repository variables. Handed the undeclared `permission-variables`,
it warned, forwarded it anyway, and GitHub refused every mint, so every run
read the home as unreadable. Each model-home mint — the reads, their
re-mints, and the two write mints (`model_home_write`, in Model Home Carry
and Model Adoption) — therefore asks for no subset, and its token carries
every permission the bureau App's installation grants on `bureau-pipeline`,
variables included. Two limits hold it: the token is scoped to that one
repository, and it reaches only the steps that read (or, for a write token,
write) the home, by the rule above. `scripts/check_model_home_scope.py` fails
any model-home mint that asks for a subset without variables, or for another
owner or repository, and `tests/test_app_token_inputs.py` fails any step that
hands the action an input its pinned release does not declare, read from a
copy of that release's inputs in
`tests/fixtures/create-github-app-token-inputs.json`. The write mints keep no
`continue-on-error`, so a refused write is red.

Every read prints one line tagged `model-home:` to stderr, above the selection
note, and the note ends with the home's clause:

- ` · model-home: read` — the home's choices are in force. Entries this
  release cannot judge (a model it holds no price for or holds `excluded` or
  `retired`, an agent it does not know, a project slug not in `repo-map.json`)
  are set aside and named on the tagged line; the rest is in force.
- ` · model-home: unreadable (<reason>), running on the defaults in the code` —
  and the note opens `DEGRADED`, so every selecting workflow raises its
  `::warning::`. The reason is one safe line (`model_home.one_line`).
- nothing, when neither name is set.

`python3 scripts/model_home.py check <file>` holds a document to every rule
(what each writer runs before it writes), and `render-defaults` prints the
defaults in the code as a home document — what the operator seeds it with.

What this file carries is the **code-side facts** — `effort`,
`review_separation`, `discovery`, `retired`, `excluded`, `session_agents`,
`about` and `rules` — and nothing else. Nothing renders the defaults in the
code from it (DRE-6982): `CODE_DEFAULTS` is hand-written, and a test holds its
code-side facts to this file's (below).

**The `rules` block (DRE-6992).** `reviewers_only` (today `[critic,
verifier]`) and `planners_may_hold` (today `[planner]`): the agents that must stay Reviewers
(rule 3) and the ones that may sit with the Planners (rule 10).
`model_fallback` reads them into `BACKSTOP_ROLES` and `JUDGEMENT_ROLES` when
it loads, and the console reads them to know what its page may offer. A
file with no block, or a key that is not a non-empty list of names, reads
today's values. It is a different key from the `rules` under
`review_separation`. A reviewer added here must be bound by
`review_separation.roles` too (rule 8).

A marker naming a model the defaults do not — one the home names, say — still
attributes when the model has a declared price: `model_fallback.attributable`
answers for `last_attempt_model` and `last_error_model`, and reads
`config/model-prices.yaml` only for an id outside `KNOWN_MODELS`. That set does
not grow to every priced id, because the adoption reads it as the models
already adopted (DRE-6992).

## The file

`models.yaml` was **the only file a human edited to change which model an agent
uses**, until the home above. Since DRE-6983 it carries no choice: the named,
ordered **ladders**, the **role kind** of each agent, the groups' labels and
purposes, the default ladder, the ungrouped roster and the per-project
exceptions all left it — the six keys `kinds`, `ladders`, `default_ladder`,
`agents`, `ungrouped` and `projects`. What it keeps is the ids that stay
*readable but not selectable* (retired ids, and ids excluded by cost policy or
because the CEO has said we do not use them) and the other code-side facts
below. A choice key written back into it is refused by `policy_errors` with
`<key> is a choice and lives in the home, not in this file`, the selector then
runs on the facts in the code rather than read the file, and
`tests/test_no_choice_copies.py` — the guard naming every place a choice was
once copied — goes red.

A retired id is named by no rung and no project exception of the defaults in
the code — `policy_errors` refuses one that is (DRE-6785) — and the home's
reader sets one aside wherever the home names it. **The daily adoption retires
nothing** (DRE-6943): it writes the home and edits no file, so the old id stays
priced and unretired. When it has left every group and every project of the
home, the adoption's record card says so in one sentence, and retiring it is a
code change a person makes here, beside `CODE_DEFAULTS`.

## The role kinds — workhorse, advisory, judgement

| kind | who | model | why |
|---|---|---|---|
| `workhorse` | engineer, frontend, devops, database-architect, fixer, repairer | cost-appropriate (Opus 5.5 in the defaults in the code) | The hot path. Hundreds of turns per card, every card, every repo — this is what drains the shared rolling session window. |
| `advisory` | critic, verifier, medic, both plan critics | Sonnet 5.5 in the defaults in the code | Bounded consults at decision points. The critic gates **every unattended merge**; nobody human reads a diff, so a shallow review is a *silent* failure. Sonnet 5 since 2026-08-12, on measured cost — the critic fires on every PR push, which is not the bounded volume the ladder was designed around — and Sonnet 5.5, its same-price successor, since 2026-09-28 (DRE-5116), with Sonnet 5 kept as the rung below. |
| `judgement` | the planner, alone | a **strong** model (`claude-opus-5-5`, falling to `claude-fable-5-1`, in the defaults in the code) | One run per epic, at a decision point, and the plan it writes is the specification every child card is built from — so a bad output costs a fix loop per child, not a retry. Low volume, highest leverage (CEO decision, 2026-09-03). |

The allocation used to be exactly inverted — the cheapest model judging the most
expensive one's work — and the priciest model sat on the hot path where it could
drain the account. Both halves are fixed by the split, and the second half is
also the structural cost fix: **nothing automatic puts the strongest model on
the build path, so it is never consumed at build volume by accident.** That is
what makes the planner's promotion affordable: it is a decision point, not a
hot path. Since 2026-10-10 a person may still choose it for the Builders (see
*An explicit choice is admissible* below) — a spend decision made in the open.

A role is assigned a **kind**, never a ladder name. That indirection is what
stops a future edit from inventing a ladder of its own and quietly putting build
work on the strongest model — and it is why adding `judgement` was a reviewed
change to the schema and the policy, not a one-line ladder edit.

## Availability is not permission

On 2026-08-09 Anthropic enabled `claude-fable-5`, the availability probe stopped
returning 404, and a best-first ladder promoted the **entire fleet** onto it
inside one TTL window with no human deciding anything. Usage drained and agents
started dying mid-run.

So **nothing moves the fleet in a TTL window.** Adoption is a choice written
to the home — by a person on Settings › Agents & models, or by the daily
adoption under the rule of 2026-09-14 — never a probe flip. The probe decides
how far *down* a ladder we walk, never how far up. That incident is why
`excluded` exists, and why nothing automatic climbs a list.

What stands between an available model and the fleet, enforced by schema
validation in `model_fallback.policy_errors()` rather than by convention — a
config that breaks any of these is **refused**: the home's reader sets aside a
home that breaks one (`model_home.home_errors`), and the selector keeps running
the last-known-good facts in the code instead of honoring a file that does —
or a file that carries a choice at all:

- every rung of every ladder, and every project exception, has a **declared
  price** in `model-prices.yaml`. A price is never guessed, so an id with none
  is refused in plain words: `<id> has no declared price, so it cannot be
  chosen.`;
- an `excluded` id must not appear on **any** ladder, enforced on its own terms:
  the change that chooses an excluded model lifts it from `excluded` in the
  same pull request;
- an id under `retired` is named by no ladder and no project exception;
- the critic and verifier must stay `advisory`;
- only the planner may be `judgement` — **rule 10** (DRE-6633), see *The
  console's keys* below; a session agent is exempt (DRE-6833);
- the default ladder of the defaults in the code must be the workhorse ladder,
  so an unrecognized role lands on the cheap side of the fence;
- `discovery.on_new_model` may be `advisory` or `none`, and `advisory` now
  means a **new family** may be proposed for the advisory ladder at most, after
  the CEO answers its `ask` question. `on_new_model: workhorse` and
  `on_new_model: judgement` remain rejected — a newly seen family auto-joining
  the build path *is* the incident, and the planning ladder is the strongest
  one we run, which makes it the most attractive place for an unattended
  promotion to land. A newer version of a family already on a ladder is the
  `adopt` rule, not this key: after a trial it replaces its own family's model
  in the home, and never adds one. `discovery.alert` must be true.

### An explicit choice is admissible (DRE-6785, CEO decision 2026-10-10)

The CEO, 2026-10-10 17:54 PT, looking at the Planners' dropdown with five of
seven models grayed out: *"It shouldn't gray out these models. I should be able
to set it to anything I want. Fix this."* So a person's explicit choice of
**any model with a declared price** is admissible for any group and for any
project. That day relaxed three rules that used to sit in the list above: the
top of the advisory or judgement ladder is no longer refused on a build ladder
(Opus 5.5 may lead the Planners, Fable 5.1 the Builders); a dearer model may
sit below a ladder's fallback; and a model on both the advisory and a build
ladder needs no written rule (*The declared overlaps* below). What is left of
them is the price. Nothing automatic changed: the probe still walks only down,
discovery still proposes nothing for a build or planning ladder, and the daily
adoption still adopts only a same-family successor at no higher price.

What a choice from the console writes, in the home: the chosen model
**first** on that group's list or that project's walk, and **no reviewer
rule**, because a reviewer skips the model that built the pull request on that
project's walk (`model_fallback.reviewers_for`). An excluded model cannot be
chosen there until a person lifts it from `excluded` in this file, a code
change.

**A group added from the console is a build group (DRE-6834).** The CEO's
approved design has "+ Add a group" — a name, what it is for, a model — and
the console writes it into the home as a new group with its `label`,
`purpose` and models, the one chosen first; rule 1 now asks
for the three kinds and admits any kind beside them whose name is lowercase
letters, digits and dashes, starting with a letter, on a ladder of its own
name. Every safety rule has one answer for it: it is treated as the Builders
are (`model_fallback.build_kinds`). Every rule that refuses a model on the
Builders' ladder — no declared price, excluded, retired, a model the pinned
Claude Code cannot run — refuses it on the added group's ladder; a pull request
built by a role in it is never reviewed by the model that built it, because
`separated_walk` takes that model off the reviewer's walk and the fail-closed
`--built-on-unknown` walk counts the added group's models as build models; a
`review_separation` rule may name a model the Reviewers share with it. The
critic and the verifier still may not leave Reviewers, and only the planner may
be in Planners, exactly as before. Any agent that may move into Builders may
move into an added group, pipeline-run or session-run; a pipeline role there
selects from that group's ladder with a project's exception in front, and the
group's default model and a project's exception for it are set and cleared by
the same operations as any group's. Removing or renaming a group is not built.

## The three rules — `adopt`, `ignore`, `ask` (CEO decision, 2026-09-14)

Ladder membership is a spend decision, and since 2026-09-14 some of those
decisions are made by rule. `scripts/model_adoption.py` sorts every model the
catalog offers that no ladder names into exactly one of three:

- **`adopt`** — a newer version of a family already on a ladder, at the same or
  a lower declared price in `config/model-prices.yaml` (input *and* output),
  takes that family's place automatically, and since DRE-11847 the rung it
  replaces stays directly below it as its fallback. The daily
  `.github/workflows/model-adoption.yml` gives it one real agent run on the new
  model (`.github/workflows/model-trial.yml`), then writes the home — the
  ladders it read the candidate against — under its own name,
  `daily-adoption`, and files a record card saying what moved where (DRE-6943).
  It reads the home again right before the write and writes nothing when a
  console save moved it during the trial. The record card lands in Done when
  the home was written and in Canceled when nothing was. No human decision —
  the rule was the decision.
- **`ignore`** — a model older than, or superseded by, what we run gets nothing:
  a line in the run summary, no card, no pull request.
- **`ask`** — a new family, a model whose declared price is above the rung it
  would join, or a model with no declared price is still **the CEO's spending
  decision**. The workflow files one plain-English question and adopts nothing
  until it is answered.

## The declared overlaps — a pull request is never reviewed by the model that built it

Since 2026-09-16 (CEO decision, DRE-3880) `claude-sonnet-5` **topped the
advisory ladder and backed the workhorse one**. One model, two ladders — so the
build / review fence the rule above used to buy by keeping those two lists
disjoint is bought at **selection time**, per pull request, instead. Since
2026-10-10 (DRE-6785) that takes **no written rule**: on the walk a project's
reviewers really make — its Reviewers exception first, then the fleet's
Reviewers ladder — the model that built the pull request comes off and the
next model leads (`model_fallback.reviewers_for`, `separated_walk`). A bare
overlap is no longer refused. Since 2026-09-28 (DRE-5116) there are **two**
models on both ladders: `claude-sonnet-5-5` tops the advisory ladder and is the
workhorse ladder's Sonnet rung, and `claude-sonnet-5` is the rung below it on
both. Each carries a declared rule saying which model leads instead:

```yaml
review_separation:
  roles: [critic, verifier]          # the roles that REVIEW a pull request
  rules:
    - built_on: claude-sonnet-5-5      # …when the build ran on this…
      reviewers_use: claude-opus-5-5   # …those roles run on this instead
    - built_on: claude-sonnet-5
      reviewers_use: claude-opus-5-5
```

**No overlap needs a rule.** Until 2026-10-10 every advisory rung above the
ladder's last that also sat on a build ladder needed one, and a config without
it was refused. Now a declared rule is honored where it applies — when it names
the build model and its `reviewers_use` is on what is left, that model leads —
and none is required. A reviewer **never falls onto the build model**, even when
every other model on its walk is unavailable: an Opus 5.5 build whose two
Sonnet reviewers are both down walks `claude-sonnet-5-5, claude-sonnet-5`, the
note says the build model was skipped for separation, and the review fails
loudly until a Sonnet returns. `tests/test_model_choice_policy.py` holds the
four scenarios the decision named.

The critic's and the verifier's Select-model steps read **every** model the
card records as having built the change (`model_fallback.py build-model`,
DRE-7303) and pass them as `--built-on <a>,<b>`, which takes each of those rungs
off the reviewer's walk. A build line is `🧠 model-attempt: <model-id> — <role>
agent starting` with any role but `planner`; an authoring line is one whose role
is not `fixer`. `build-model` prints the build lines' models oldest first,
comma-joined, and **nothing** when the thread holds no authoring line — a fixer's
line alone does not say who built the change. When the barred models are every
rung on the reviewer's walk, `select` chooses no reviewer: it exits non-zero
with one `::error::build/review separation: …` line, the Select model step
fails, and a person decides. A card they cannot read, or one with no authoring
line, is `--built-on-unknown`,
which bars **every** model on the reviewer's walk that also sits on that
project's build walk, **except the walk's last rung**, which stays whatever
other walk it sits on: absence of evidence that the build ran on something else
is not evidence that it did, every rung might have built it, and the dispatch
may not strand. The note says so — `; <model>, the walk's last rung, also
builds for <the fleet | slug> and reviews this one because nothing else was
left`. The cost of that fail-closed default is a reviewer on Opus rather than
Sonnet on any pull request whose card cannot be read; with the Reviewers led by
Opus 5.5 it would be `claude-sonnet-5`, the Builders' own last rung.

**A cardless pull request is the everyday case of that.** A bot PR has no card,
so its critic runs `--built-on-unknown`, skips both Sonnet rungs and lands on
the Opus rung — `claude-opus-5-5` since DRE-4836. A hand-built PR on an
`agent/DRE-<n>-*` branch whose card carries an authoring line naming any model
but a Sonnet is reviewed on Sonnet 5.5 as usual.
`tests/test_review_separation.py::test_an_unknown_build_model_still_never_reviews_on_an_overlap_model`
is what holds it.

**One exception: a harness probe (DRE-7618).** In the test harness's sandbox,
`dreadnought-foundry/bureau-harness` (`model_fallback.SANDBOX_REPO`) and nowhere
else, the critic's Select model step reads a cardless pull request's build line
out of its own description — `model_fallback.py probe-build-model`, the same
`build_models` reading, and only when the author is the worker App
(`agent-bureau-bot[bot]` or `app/agent-bureau-bot`). The harness writes nothing
to Linear, so the description is where a probe says what built it; an
Opus-built probe is then reviewed on Sonnet 5.5 and the step logs
`probe-builder: <models> read from the pull request description`. Every other
repo, author or unreadable description still runs `--built-on-unknown`, and a
pull request with a card never reads its description for this.
`tests/test_probe_builder_line.py` holds it. The verifier's step is unchanged:
no verifier runs on a probe.

The overlap is not new in principle — the advisory ladder's own fallback is
`claude-opus-5-5`, the workhorse **primary**, so reviewer and worker could
coincide whenever the critic fell back. What is new is that the guarantee is
explicit per run instead of incidental.

A declaration is not decoration. `policy_errors` refuses a rule that sends the
reviewer back to the build model, a `reviewers_use` that is not on the advisory
ladder, and a **stale** rule describing an overlap that no longer exists. That
last one is the DRE-3892 carry-forward: a same-family successor replaces a
Sonnet rung on *both* ladders at once, so an adoption that leaves the rule
behind fails `--check` — the old rule names a model that is no longer one.
**DRE-4836 (2026-09-25) is the first adoption that hit it**: Opus 5.5 replaced
Opus 5 on all three ladders at once, and the rule moved with the rung.

The separation binds reviewers and **only** reviewers. The medic is advisory too
and is deliberately absent: it diagnoses a failed run and reviews nothing.

Recording it is **not** a degradation: the selection note names the separation
and never carries the `DEGRADED` prefix. A `::warning::` on every Sonnet build
would teach the fleet to ignore the warning that means a reviewer did not get
its model.

## The console's keys and the per-project exception (DRE-6633)

The console's Settings › Agents & models page shows a group's name and purpose,
the agents in no group and each project's own model. Those are choices, and
they are in the home (a group's `label` and `purpose`, the agents it leaves
out of `agents`, and `projects`) or, with no home, in `CODE_DEFAULTS`. Of
them only a project's own model reaches selection (DRE-6634, below). This file
keeps the two keys that are code-side facts:

- **`session_agents`** (DRE-6833) — the agents that run in a person's session
  rather than a pipeline workflow: today the console's interactive agents
  (`designer`, `ux-ui-engineer`, `fullstack-engineer`, `mobile`,
  `product-lead`). A name stays here whatever group it is given, so the
  pipeline still knows it is not a pipeline role. Each must be an agent the
  defaults in the code name (a record for nobody is refused). A session agent may join any group, an added
  one too (DRE-6834), and its group never makes it a pipeline role: it has no
  `agents.yaml` entry, `model_fallback.AGENT_KINDS` leaves it out, and
  `kind_for`, `ladder_for` and `select` answer it exactly as an unknown name —
  the top of the Builders ladder, from the home or from `CODE_DEFAULTS`.
  Its group is a published fact for the console; making it run on that group's
  model is DRE-6784 in agent-bureau. `add_agent` appends every agent it adds.
- **`about`** — agent name → one line, for every agent the defaults in the
  code name. A line for a name they do not is refused.

A project's own model, in the home, is the per-project exception: repo slug →
`{ <group>: <model id> }`. The slug must be a key of `config/repo-map.json`;
when that file
  cannot be read every entry is refused, naming it (fail closed). A model a
  project names is a **known model** (`model_fallback.KNOWN_MODELS`,
  `model_adoption._known_ids`), so an adoption never asks about it and a
  reviewer reads a build's `model-attempt:` marker for it.

**The walk rule.** A project's runs of that kind walk `[the exception]` followed
by the kind's ladder with the exception removed
(`model_fallback.project_walk`); `model_fallback.effective_ladders(cfg, slug)`
is the fleet ladders with each named kind's ladder replaced that way. So
`projects: {atlas: {workhorse: claude-sonnet-5-5}}` has atlas's builders walk
`claude-sonnet-5-5, claude-opus-5-5, claude-opus-5, claude-sonnet-5`, and every
other repo and kind walks the fleet ladder.

**Selection honors it (DRE-6634).** `model_fallback.py select <role> --repo
<value>` walks that project's walk, and so do `planning_classify.py classify
--repo` and `planner_capacity.py decide --repo`. The value is a slug of
`config/repo-map.json` or an `owner/name` such as `$GITHUB_REPOSITORY`
(`model_fallback.resolve_repo_slug`). No flag, an empty value or an unknown
repo walks the fleet ladder, review separation is applied to the project walk
exactly as to the fleet's, and the selection note names the project and its
exception. Every workflow step that runs one of the three passes `--repo
"$GITHUB_REPOSITORY"`, the repo whose stub called it (DRE-6637). The groomer's
verifier is the one exception: a groomer run serves cards from many repos, so
that step passes the card's own repo off its matrix row as `--repo
"$REPOSITORY"`. `tests/test_select_passes_repo.py` finds every site by regex and
holds each to its flag.

**Any priced model (DRE-6785).** The own-kind reading — an exception had to be
a rung of that kind's own ladder, and never added a model to it — was lifted
by the CEO's decision of 2026-10-10 (*An explicit choice is admissible*,
above). An exception may name any model with a declared price; when it is not
a rung of that kind's ladder the walk is one longer, so
`projects: {atlas: {workhorse: claude-sonnet-4-6}}` has atlas's builders walk
`claude-sonnet-4-6, claude-opus-5-5, claude-opus-5, claude-sonnet-5-5,
claude-sonnet-5`. A model with no declared price is refused with that one
plain reason:

```
projects.atlas.workhorse: claude-nova-9 has no declared price, so it cannot be chosen.
```

An exception that passes is then held to rules 7 and 8 on the walk it makes,
and every finding the fleet's own ladders do not already carry is reported as
`projects.<slug>.<kind>: breaks rule <n> …` — the prefix the console filters
on. `judgement: claude-opus-5-5`, `advisory: claude-opus-5-5` and
`workhorse: claude-fable-5-1` are all admitted; an excluded model is refused
until the same change lifts it from `excluded`. A model the pinned Claude Code
cannot run is caught in CI by
`tests/test_model_cli_support.py::ProjectExceptionSupportTest`.

The daily adoption carries a project's choice with its rung, in the home
(`model_adoption_actions.adopted_document`, DRE-6943): when a same-family
successor replaces a rung, every project choice naming a replaced id moves to
the successor too. The document it would write is judged by
`model_home.home_errors` first, and a refused one is never written.

**Rule 10 — `judgement` is the planner's kind.** `JUDGEMENT_ROLES` in
`scripts/model_fallback.py` is `("planner",)`, read from `rules.planners_may_hold`
(DRE-6992), and any other role assigned `judgement` is refused: the engineer
in the Planners would put the strongest model on every build card, which is
volume on the strongest model — the 2026-08-09 incident. The judgement kind
was "ONE role, deliberately" from DRE-3015 on and nothing enforced it.
The rule is one-directional: the planner moving to `advisory` or `workhorse` is
a spend decrease and stays admissible. `agents.critic: judgement` is refused by
rule 3 and rule 10, each with its own reason. A name in `session_agents` is
exempt, and nobody else (DRE-6833): the selector never reads a session agent's
group, so a designer in Planners puts no run on Fable 5.1 and the volume this
rule guards against cannot arise. Every pipeline role is held to it exactly as
before.

## Every run says which model it used, and why anything above it was skipped

`model_fallback.py select <agent> --explain-file <path>` writes a one-line note
next to the selected id: the model, its kind, and every higher rung that was
skipped with the reason (confirmed unavailable vs. an inconclusive probe). Every
agent workflow records that note in its step summary and, on card-driven runs,
in the `model-attempt:` heartbeat on the Linear card.

A note that starts with `DEGRADED` becomes a `::warning::`. That is the alert
half of the policy: if an advisory or judgement role ever falls off the model it
was promised — because it is unavailable, or because a budget is introduced and
exhausted — the fallback is a **workhorse** model (both ladders end on one, by
construction) and the run says so. A silently weakened critic is the exact
failure this policy exists to prevent, and so is a planner that quietly ran on
the build model: nothing about the plan would look different.

Whether `claude-fable-5-1` is enabled on this fleet's subscription is decided by
the probe at run time (404 → skip, loudly). The **first planner run** after a
ladder change is a thing to read, not to assume.

No budget accounting exists today, and none is introduced here. If one is ever
added it must be **per-account**: accounts are per repo, not one fleet-wide
pool — on 2026-08-09 this repo's critic ran green while two other repos' agents
died. The availability cache is in-process, so it already has that property.

The wider design is recorded in `architecture/decisions/adr-model-policy.md` in
**agent-bureau** (PR #2026).

## Who reads it

- **The CI path.** `scripts/model_fallback.py` loads this file's code-side
  facts and `select()` walks the ladder the home (or, with no home, the
  defaults in the code) names for that agent, returning the first model a
  runtime availability probe says is up. Every agent workflow — build agents *and* the
  critic, verifier and medic — takes its `--model` from that step. No workflow
  pins a model id; a test reads the workflow files and fails if one does.
- **Not the console roster.** `agents.yaml` carries no `model:` or `kind:`
  line since DRE-6982: the roster reads each agent's group and model from the
  home (DRE-8022).
- **`model-prices.yaml`**, the other way round: schema validation reads the
  declared price of every rung (DRE-3880, DRE-6785), so an entry deleted there
  makes the defaults in the code fail `policy_errors`, the home's reader sets
  aside a home model with no price, and the page offers no model without
  one. Importing `model_fallback` does not
  read it (DRE-6992): the load-time check keeps only this file's code-side
  facts, and the price rule is about the choices it does not keep.

## The defaults in the code are `CODE_DEFAULTS`

The defaults in the code are `CODE_DEFAULTS` in `scripts/model_fallback.py`,
returned by `model_fallback.code_defaults()`: the document the fleet runs on
only when the home cannot be read, or none is named. It is **hand-written**,
never edited to change a choice, and never consulted while the home answers.
Until DRE-6982 it was a literal a generator rendered from this file between
`BEGIN generated` / `END generated` markers, beside a `model:` and `kind:`
line per agent in `agents.yaml`; the generator, its markers and both copies
are gone, and since DRE-6983 this file carries no choice either.
`tests/test_no_choice_copies.py` names every place a copy once lived — this
file, `agents.yaml`, the selector, the deleted snapshot, scripts and
workflows, and any ladder list under `scripts/` or `config/` — and fails if a
choice is back in one; `CODE_DEFAULTS` is the one document literal it allows.

With no generator, nothing writes this file's code-side facts into the
literal, so `tests/test_model_fallback.py` holds them together: it fails,
naming the key, when `CODE_DEFAULTS`' `effort`, `review_separation`,
`discovery`, `retired`, `excluded`, `session_agents` or `about` differs from
this file's, or the code's `rules` defaults from this file's `rules:` block.
Change a code-side fact in both places in one pull request.
`python3 scripts/model_home.py render-defaults` renders `CODE_DEFAULTS` as a
home document.

The literal carries `review_separation` (DRE-3880) because a degrade that
dropped the fence would review a Sonnet build on the same Sonnet and look
exactly like a healthy run. It carries the console's `groups`, `ungrouped`,
`about` and `projects` (DRE-6633), and `session_agents` beside `ungrouped`
(DRE-6833), so the degrade path gives a whole answer.

Until DRE-8020 the generator had a third target, a whole generated file the
console's Settings › Agents & models page read. Nothing reads it now — the
console reads the home and the pipeline's own facts (DRE-7876) — so the file is
gone, and the generator no longer judges the moves and choices the page could
offer. The plain-English caution words a choice carried
(`scripts/model_choice.py`) went with their last caller, the old save route
(DRE-8021).

**A save on Settings › Agents & models writes the home** (DRE-6977). It opens
no pull request and edits no file here: the console writes the one document
under a lock, held to `model_home.home_errors`, and the change is in force from
the next agent run, which reads the home when it selects. The route that turned
a save into a pull request editing this file (DRE-6624), and the bridge that
carried such a merge into the home (DRE-6986), were deleted by DRE-8021.

## The effort level (DRE-4836)

`models.yaml` carries an `effort:` block — model id → the level every run on
that model asks for, passed to the CLI as `--effort`:

```yaml
effort:
  claude-opus-5-6: medium
  claude-opus-5-5: high
  claude-sonnet-5-5: high
```

It exists because **Claude Opus 5.5 defaults to `medium`**, one level below
Claude Opus 5's `high`. Adopting the id and saying nothing about effort would
have every build agent in the fleet thinking one level less, on every card, with
nothing in any log saying so. The CEO's decision of 2026-09-24 is that wherever
the fleet runs Opus 5.5 it runs it at `high`, explicitly — not the model's own
default, and not the harness's.

`claude-sonnet-5-5` is declared at `high` too (DRE-5116). That is the level the
fleet runs Sonnet 5 at — Sonnet 5 has no entry because its default is `high` —
and Sonnet 5.5's default is still `high`, but its levels are recalibrated, so
the level is written down rather than left to a default that may move.

A model that is **not named here gets no `--effort` argument at all**, which is
what keeps an adoption of one model's level from moving another model's spend.
The level travels with the model actually CHOSEN: `select --effort-file <path>`
writes the chosen rung's level for that agent (empty when the rung declares
none; which level, the agent's group decides — "The level per group" below), so
a run that *fell* to a lower rung gets that rung's answer, never the top of the
ladder's.
`model_fallback.py effort <model>` answers the same question by id, for the one
step whose model arrives as an input rather than off a ladder (the trial run).

`claude-opus-5-6` is declared at `medium` (DRE-11848, epic DRE-11829), the
Builders' level. Its own default is `medium` too, but without an entry no
group, agent or held level below would reach it. The entry's own level is the
one the daily trial runs the candidate at — `effort <model>` is the trial's
lookup — so it is the Builders', the level most of the fleet will run it at;
the held roles, the verifier, the medic and proof answer before it, so it moves
none of theirs. No ladder of the defaults in the code names it yet: the
daily adoption trials it and writes it into the home with Opus 5.5 directly
below, and DRE-11856 moves the defaults afterwards
(`docs/opus-5-6-model-record.md`).

Validation refuses a level the CLI does not accept (`low`, `medium`, `high`,
`xhigh`, `max`) and an entry for an id that no ladder of the defaults in the
code names and `config/model-prices.yaml` does not price — the likeliest cause
of the second being a typo in the id the fleet is meant to be running at that
level. A priced id on no ladder is accepted (DRE-11848): the home may run it
before the defaults in the code name it, so its level is set before its first
run. The price half is judged only where real prices are read: the loader on
the dispatch path (`_load_code_side`) reads none and does not judge it, so what
refuses a typo in the committed file is CI, whose tests judge it on the
declared prices.

### The level per group (DRE-9756)

Since DRE-9756 the level a run asks for comes from its group. `effort:` keeps
its shape and its meaning — which models take an `--effort` argument at all,
and the fallback level — and three code-side facts sit beside it:
`effort_groups` (group → level), `effort_agents` (an agent whose level differs
from its group's: the medic and the verifier) and `effort_held` (the planner,
the critic and the two plan critics, always `high`). `effort_for(model, role)`
stops at the first that answers: a model `effort:` does not name gets no level;
a held role gets `high`; then the agent's own entry; then its group's
(`kind_for`); then `effort[model]`. With no role it answers as before, so the
`effort <model>` command is unchanged. Every level started at `high`, so no
run's level moved when it landed.

Since the CEO's decision of 2026-12-21 (DRE-11848, epic DRE-11829) the
Builders' group runs at `medium`. He approved the plan as it stood, which took
its pick of each of three questions: the Builders at `medium`; planning and
review unchanged, the four held roles at `high` and the verifier's own entry
at `high`; and Claude Sonnet 5.6 left to its own price question. On
`claude-opus-5-6` that reads:

| Role | Level | Decided by |
| -- | -- | -- |
| engineer, frontend, devops, database-architect, fixer, repairer | `medium` | group (`effort_groups.workhorse`) |
| planner, critic, plan-critic-pre, plan-critic-post | `high` | held (`effort_held`) |
| verifier, medic | `high` | agent (`effort_agents`) |
| proof | `high` | group (`effort_groups.proof`) |

A group's level is not per model, so a build that falls to Claude Opus 5.5 or
Claude Sonnet 5.5 runs at `medium` as well.

`select <agent> --effort-file <path>` writes that agent's level and prints one
line to stderr, `effort-level: agent=… group=… model=… level=… source=…`, the
source being `held`, `agent`, `group`, `model`, `none`, or `sweep` when the
effort sweep below set it. Validation refuses a
level outside the CLI's set, a group or an agent the defaults in the code do
not name (in `effort_held` as in `effort_agents`), an `effort_held` missing any
of the four held roles, and a held role in `effort_agents`. A file that
declares none of the three still validates: it reads as declaring nothing, with
the four held roles held.

`effort_groups` names only the groups the defaults in the code name, so a group
added from the console (DRE-6834) cannot be given a level here: an agent the
home places in it takes `effort[model]`, the model's own level, unless it is
held or has an `effort_agents` entry.

### The effort sweep (DRE-9757)

During a declared window, each swept cohort's level on a card is decided by a
fixed coin per card and cohort, so about half of a cohort's cards run at the
declared level and half at the cohort's own, side by side over the same weeks.
The declaration is `config/effort-sweep.json` in bureau-pipeline's own
checkout, read through `effort_sweep.SWEEP_PATH`, which resolves against the
script's location like `models.yaml` does — never the working directory, so a
file a product repo carries is never read:

    {"level": "medium", "cohorts": ["workhorse", "proof", "medic", "verifier"],
     "from": "YYYY-MM-DD", "until": "YYYY-MM-DD"}

No file means no sweep. DRE-9758 committed the file, declaring the window
2026-12-22..2027-01-11, and wired six `Select model` steps to pass `--card`
(none on a shadow run) — `docs/effort-sweep.md` says which, why the window
opens when it does, and how it ends. A cohort is an `effort_agents` key when
the agent is one, its group otherwise; the coin is `sha256("<CARD>:<cohort>")`,
odd for `swept`. The checks refuse a
level outside the CLI's set, a cohort neither `effort_groups` nor
`effort_agents` names, any held role or the `judgement` and `advisory` groups
as a cohort, and dates that are not `YYYY-MM-DD` or run backwards.

The `held` arm keeps the cohort's own level (`effort_sweep.decide`). Since the
Builders' own level is `medium` (above), both arms of the `workhorse` cohort
run at `medium` until 2027-01-11, and its cards after that change are not a
comparison; the medic, the verifier and proof keep a `held` arm at `high`.

`select <agent> --card <DRE-N>` applies it: inside the window (both dates
inclusive, read in America/Los_Angeles), a swept cohort's run on a `swept`
card on a model `effort:` names takes the declared level, source `sweep`; a
held role never does, since `effort_held` is checked first. Whenever `--card`
is given and the declaration loads, on any date, one more stderr line follows
the `effort-level:` one:
`effort-sweep: card=… cohort=… arm=… level=… model=… window=open|closed`.
After `until` a swept card's runs are back at their own level and the line
reads `window=closed arm=none level=none`, still tying the run's cost to its
card. A declaration the checks refuse sweeps nothing and says why in a
`::warning::`; a checkout with no `scripts/effort_sweep.py` selects as if
there were no sweep.

### The planner sweep (DRE-9856)

During a declared window, each epic is planned on one arm, chosen by a fixed
coin per epic: `arms[int(sha256("<EPIC>:planner-sweep"), 16) % len(arms)]`.
The declaration is `config/planner-sweep.json` in bureau-pipeline's own
checkout, read through `planner_sweep.SWEEP_PATH` exactly as the effort
sweep's is. No file means no sweep, and none is committed yet: adding it
starts the sweep. DRE-9859 wired `plan.yml` — `docs/planner-sweep.md` says how
it starts, what each arm runs, the window's two edges and how it ends. Its
keys:

    {"model": "<model id>", "arms": ["held", "<level>", …],
     "from": "YYYY-MM-DD", "until": "YYYY-MM-DD"}

Only `select planner --epic <DRE-N>` applies it, never `--card` and never
another agent. Inside the window (both dates inclusive, in
America/Los_Angeles) the `held` arm selects exactly as today. Any other arm
runs the declared model at the arm's level, source `planner-sweep`, and writes
the ladder's own choice as the fallback (the rung below it when that is the
declared model itself), so a capacity refusal falls to today's planner — the in-step `--fallback-model` and, through
`planner_capacity.py decide --fallback-file`, the same-job retry. A model
passed in `--avoid` or `--out-of-capacity` selects as today. The note's
`DEGRADED` prefix follows the ladder's own choice, never the arm, and one
stderr line follows the `effort-level:` one, also appended to the note:
`planner-sweep: epic=… arm=… sweep_model=… model=… level=… walk=… window=open`.
The checks refuse a missing or extra key, an unpriced model, a `retired` or
`excluded` one, an arm that is neither `held` nor a level, a repeated arm,
fewer than two arms, dates that run backwards and a window longer than 28
days; a refused declaration
sweeps nothing and says why in a `::warning::`. `scripts/planner_sweep.py`'s
docstring says why an in-step fall on a level arm runs at the arm's level.

### Whether the untrusted-text tags were on (DRE-9851, placed by DRE-9930)

`select <agent> --card <DRE-N>` prints one more stderr line, always the LAST
line `select` prints — after `effort-level:`, `effort-sweep:` and
`planner-sweep:` when those print, and with or without `--effort-file`:
`untrusted-tags: card=<DRE-N> state=<on|off>`. `state` is
`untrusted_tags.active()` for the run (`config/untrusted-tags.json`, or
`UNTRUSTED_TAGS_FORCE`), and `scripts/untrusted_tags_census.py` reads the
line out of the job logs. No `--card` prints none. A switch `active()` refuses prints
one `::warning::model_fallback: no untrusted-tags line — <error>` instead,
and a checkout with no `scripts/untrusted_tags.py` prints neither. Stdout, the
files `select` writes and its exit code never depend on the switch.

**A model also needs a Claude Code new enough to run it.** On 2026-09-25 every
run on Opus 5.5 died with `400 Claude Code 2.1.263 does not support this model;
version 2.1.280 or newer is required`, because the pinned installer predated it.
DRE-4852 took Opus 5.5 off the ladders that morning, and DRE-3417 put it back
in the same PR that raised the pin to 2.1.282 (`claude-code-action` v1.0.234).
`tests/test_model_cli_support.py` now fails any ladder that names a model the
pinned Claude Code (`.github/actions/install-claude-code/action.yml`
`default:`) cannot run, so an adoption like DRE-4836 and the pin it needs have
to land together.

**"Runs" means runs as intended, not just "is accepted".** On 2026-09-28
Claude Code 2.1.282 ran `claude-sonnet-5-5` without error, but it had no
registry entry for the model and gave it its unknown-model defaults — a 200K
context window and a 32K output ceiling, against the model's 1M and 128K. The
critic tops the advisory ladder, so that would have cost it four fifths of its
context with nothing failing. DRE-5116 raised the pin to 2.1.284
(`claude-code-action` v1.0.236), the first release that knows the model, in the
same PR as the ladder move, and the table's row for it names 2.1.284.

`model-trial.yml` now reads that for itself (DRE-5121): it compares the context
window and output cap the run recorded in `modelUsage.<model>` with the Models
API's `max_input_tokens` and `max_tokens`, and a run below either is
`degraded`, never `passed`. The model adoption workflow
(`.github/workflows/model-adoption.yml`, DRE-3898) treats `degraded` like
`failed` for the ladders and raises the Claude Code pin first, through its own
trial-gated PR (`scripts/claude_code_pin.py`); the adoption follows on the
first daily run after that PR merges.

## Changing a model

Where a change takes effect depends on which regime a run's `model-home:` line
shows, and `docs/model-choice-levers.md` says which one held when it was last
read. Once the home reads, a change written to it is in force on the next run
(DRE-6939). `models.yaml` holds no choice to edit — one written back is
refused (DRE-6983) — and `CODE_DEFAULTS` is never edited to change a choice
(DRE-6982). A
change to a code-side fact here — with the same change to `CODE_DEFAULTS` —
reaches `@main` callers on the merge and tag-pinned callers when `stable` or
the next `vN` moves past it, so treat it as a production change. Remember that
availability decides how far *down* a ladder we walk, never how far up: a model
that is not on a ladder is never selected, however available it becomes. Ladder
membership is the spend decision, and a person makes it in the home, on
Settings › Agents & models.

One kind of change is made for you: the `adopt` rule above. The daily model
adoption workflow (`.github/workflows/model-adoption.yml`, DRE-3898) trials a
same-family successor at the same or a lower declared price and writes it into
the home under its own name, `daily-adoption` (DRE-6943); the console's history
shows the write, and its record card says what moved where. It edits no file.
Every other ladder change — a new family, a pricier tier, an unpriced model —
waits on the CEO's answer to the one question that workflow files, which he can
give on Settings › Agents & models, where the model is offered the day it is
priced.

---

# `repo-map.json` — the gate's routing snapshot (DRE-1626)

`repo-map.json` is the bureau pipeline's bundled copy of the **canonical routing
snapshot** — `slug → "owner/repo"` — that the Linear→GitHub relay routes on. It
is the read path the start-of-build card-validation gate (`scripts/validate_card.py`)
uses to derive what a *valid* repo slug is, so onboarding a customer is a **data
edit**, not a two-file code change.

## Why a copy lives here

There is ONE source of truth for routing: the relay's SSM parameter
`/bureau/relay/repo-map` in the dreadnought account (us-west-2), seeded from and
mirrored by `config/repo-map.json` in **agent-bureau** (a PRIVATE repo).

The gate runs inside each product repo's GitHub Actions with **no AWS
credentials** and **no token to read agent-bureau's private contents** —
`bureau-pipeline` is checked out as a public repo with no auth. So the gate
cannot read SSM or the private canonical file at runtime. Instead it reads this
**bundled, published JSON** and derives `VALID_SLUGS` = the snapshot's keys.

This mirrors what the relay does (`_infer_slug` in
`agent-bureau/cloud/relay/lambda_function.py`), so the relay and the gate stay
byte-aligned by reading the same shape.

A second structure — `_PROJECT_PREFIX_TO_SLUG`, identity over those slugs plus
the product nicknames `bureau→agent-bureau` and `demo→agent-bureau-demo` — was
derived here too, until **DRE-2874** deleted the inference route that read it. A
Linear project's display name is not a product's identity, and seven of twenty
projects carried a prefix that resolved to no repo. The relay's byte-aligned
twin is deleted in DRE-2875, in agent-bureau.

## Lockstep is enforced, not hoped for

`tests/test_repo_map_snapshot.py` fails CI if:

- `VALID_SLUGS` drifts from this snapshot, or
- the last-known-good fallback literal baked into `validate_card.py` disagrees
  with this file (its two copies of the routing map must agree on an SSM-read
  failure).

The cross-repo half — that this file equals agent-bureau's canonical
`config/repo-map.json` — is enforced on the agent-bureau side, where both files
sit in one checkout.

## Onboarding a customer (updating this file)

When you onboard a repo, the relay's SSM map and agent-bureau's canonical
snapshot are updated by `scripts/onboard-customer.py` (in agent-bureau). To keep
the gate in lockstep, add the **same** `slug → "owner/repo"` entry here in a
`bureau-pipeline` PR (and CI's divergence test will hold you to it). A safe
fallback in `validate_card.py` means a briefly-missing entry degrades to the
last-known slug set rather than hard-failing the gate.
