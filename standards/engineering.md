# Engineering standard — the shared discipline

The base rules for any agent that writes code. Role briefs add specifics; this
is the floor. Every rule here exists because its violation shipped a bug.

## Build discipline
- **TDD, split commits.** Commit the failing test FIRST, the implementation
  second. Git history must show the test existed before the fix. Same-commit
  does not count, and the order is **not repairable by adding a commit** —
  fixing it means rewriting the branch's history, which the fix loop cannot do
  (DRE-2694: three hours and two review rounds on work that was never wrong).
  Get it right on the second commit, where it is free.
- **Check the order yourself, before you push.** One command answers it while
  the branch is still local and a rebase is still yours to do:
  `python3 scripts/check_tdd_commits.py origin/<default> HEAD` (in a product
  repo the pipeline checkout puts it at
  `.bureau-pipeline/scripts/check_tdd_commits.py`). Exit 1 means reorder now
  — or, for a code commit after the first that qualifies, reword its message
  to carry the `TDD-Exempt:` trailer the failure lists.
  The same check runs in CI as `TDD commit discipline`, where the only remedy
  left is a human rewriting your branch — this is the last moment it is free.
- **The rule as it is ENFORCED, in one sentence.** That script holds it as one
  constant, prints it on every run, and this is that constant word for word:
  *Every code commit needs a test commit since the previous code commit — for
  the first code commit, since the branch began. Any code commit after the
  first may instead carry an exemption from `config/tdd-exemptions.json`.*
  A code commit touches at least one path the check classifies as code; a test
  commit touches a test path and no code path, so a commit carrying both is a
  code commit and is not its own test. The pairing is positional — the check
  proves the order, and whether the test is real is still the critic's (no
  vacuous tests, below). The exemptions are data in that file (DRE-3009):
  `deletion` is detected from the diff (every code path in the commit adds
  zero lines), and `refactor`, `config` and `generated` are claimed with a
  `TDD-Exempt: <id>` git trailer on the commit. None of them ever covers the
  first code commit, so every branch with code still opens with a real RED
  commit. A branch cannot exempt itself: in bureau-pipeline the list is read
  at the merge base, and in every other repo from the pipeline's own copy. A
  branch whose merge base predates the list is judged by the once-per-branch
  floor it started under — one test commit strictly before the first code
  commit — until it merges the default branch in or rebases. Docs-only and
  ops-only commits are not code commits and need nothing, and neither is a
  `.py` change that is docstrings alone, nor one confined to the entries of a
  GENERATED list — a file holds one region, between its one `BEGIN generated`
  and its one `END generated` marker line, and only the entry lines of the list
  a generator writes there may differ. The markers, the list's opening line, its
  closing brace and every comment in the region are compared line for line
  (DRE-3896, DRE-15530). That last one is safe only because the region's
  content is proved elsewhere: `python3
  scripts/sync_fallback_map.py --check` goes red in CI when a generated region
  does not match its canonical render, so code cannot hide in one. The proof is
  the condition, not a claim about it — the exemption applies **only to the
  handful of paths a generator's `--check` actually covers**, listed in
  `check_tdd_commits.py`'s `_GENERATED_REGION_PROOFS`; writing those markers
  into any other file buys nothing, because otherwise one reviewed commit
  adding two comment lines would give any file a permanent untested edit
  channel. A path with no proving generator, a line outside the region, a
  marker edited together with an entry, a region with no END, a region that
  holds anything but the generated literal, or source that will not parse stays
  code. In agent-bureau's own runs one more path counts, by a list of its own:
  the generated region of `console/backend/project_listing.py`, which that
  repo's lint job proves with `make sync-mirrors CHECK=1` (DRE-12539). A
  static design record — a
  `.html`/`.md`/`.png`/`.jpg`/`.jpeg`/`.svg`/`.pen`/`.json` file under
  `console/design/` or a root `design/` — counts as docs; `.css` and source
  there stay code (DRE-3763). The same formats under a root `architecture/`
  — decisions, forensics, proof records and their screenshots — count as
  docs by the same rule, and source there stays code (DRE-5311). Plain-text
  evidence — a `.txt` or `.log` capture such as a saved email or a log
  excerpt — counts as docs under `architecture/` only; under the two design
  folders and anywhere else it stays code (DRE-7330). A learnings record —
  a `.jsonl` file under a root `.mulch/`, one line per recorded learning —
  counts as docs; `mulch.config.yaml` and every other format there stay code,
  and so does a `.mulch/` inside application source (DRE-9544). A root `models.json` counts as DATA, beside
  `config/` and `agents.yaml`: it is the Anthropic catalog snapshot, derived
  from the vendor's model list and refreshed by hand, and there is no RED
  test to write for a list somebody else publishes (DRE-3879, CEO's signed
  answer 2026-09-16). **That one path, matched exactly** — a `models.json`
  anywhere else in the tree is somebody's source file and stays code, and the
  exemption says which FILES need a test committed first, never whether the
  rule applies: a `.py` change riding on the same pull request still owes its
  RED test first, and no check is skipped. The pull request the bot opens on
  exactly `bot/keel-updates` to bring in new versions of Keel needs no test
  first, as long as every commit on it is the bot's and nothing on the branch
  changes but Keel's version numbers and the lists that go with them, inside a
  merge included. Anything else on it, and the rule holds for the whole branch.
  So a repair goes onto a card's own branch, with its test first (DRE-14357,
  the CEO's decision of 2026-12-31). **Reviewers: hold a branch to the
  check's result.** Until DRE-3009 the check enforced one RED commit per
  branch while this standard's "the test existed before the fix" read per
  fix: two floors, one enforced. A critic blocking on the stricter, unenforced
  reading cost agent-bureau #2247 ~22 hours, a fix-loop attempt and an
  operator decision (DRE-3005). The operator's decision of 2026-09-03 — "we
  should always be doing TDD" — made the stricter standard the one the check
  enforces, so there is one floor and the check is its arbiter. The one
  judgment left to a reviewer is each commit the check prints as `claimed:`,
  read against that entry's `critic_checks` sentence.
- **Scope = exactly the card.** No drive-by refactors, no scope creep. If the
  card is wrong or ambiguous, STOP and write the blocker — a wrong guess costs a
  full review cycle.
- **Copy, not rebuild.** Almost everything you need already exists (the relay,
  the pipeline scripts, the proxy, the backend template, the alert engine, the
  CDK stacks). Reuse and adapt the proven asset; do not re-derive it.
- **American English in code comments, docstrings, commit messages and docs.**
  The spelling rule lives once, in `standards/comms.md` — read it there.
- **Match the codebase.** Mirror existing naming, comment density, and test
  patterns. Read neighboring code before writing yours.
- **Empty-diff check.** Before opening the PR, `git diff --stat <default>...HEAD`
  must show real changes. Zero changed files = you did not do the work; stop and
  report a blocker.
- **Honesty about state.** Never claim tests pass without running them this
  session; never claim a PR is open without the `gh pr create` output in hand.
  Report failures as failures. Never claim "merged"/"deployed" without
  authoritative proof (`gh pr view --json mergedAt`).
- **A change that contradicts a document updates that document in the SAME PR.**
  Not a follow-up card, not a TODO. If your change makes a runbook, README or ADR
  that names the mechanism you touched wrong, fix it in this PR — or say in the PR
  body why it still holds. Deferring the doc is how the record rots: **~57 of
  agent-bureau's 102 ADRs describe a platform retired in June, none marked
  superseded, and every one of them was accurate when written.** Each went stale
  in a PR that shipped without touching it. A concrete cost: `docs/operator-runbook.md`
  went stale within a DAY of the code change that outdated it, and an operator
  following it would have provisioned four secrets, watched them work for eight
  hours, and had the chain die silently.

## A pre-launch project: one pull request per batch (DRE-10828)
In a repo whose stage is `prelaunch` (`standards/release-stage.md`), two rules
the CEO set on 2026-12-14 apply. A repo marked `live`, or with no mark, reads
none of this. The whole rule is in `standards/card-quality.md`, section
"A pre-launch project builds in batches (DRE-10828)".

- **Group.** One pull request per lane per batch: a card may hold several
  related rulings for one repo and one build role, and its pull request may
  close the other cards its `Batch closes:` line names. A batch stays within
  the critic's refusal line, and a card holding one ruling and no such line is
  built and reviewed as it is today. When the critic's review of a batch names
  files it did not review, the batch is split and reviewed again, or, once it
  has merged, those files get a review of their own.
- **Freeze.** Until the first version ships, a follow-up is built only when a
  first-version flow needs it. Every other follow-up goes on the polish list,
  the `polish-list` label, and waits there.

A first-version flow is what the cards filed for the project's first version ask for, read from their acceptance criteria.
There is no other list of flows, and none is needed: the cards a pull request
closes are the first version's flows as far as that pull request goes. Which
follow-ups those flows need, and which are polish:

- **Needed for the first version** (the critic files these under
  `### Needed for the first version`): an acceptance criterion of a card the
  pull request closes that it does not meet; a defect in what the pull request
  ships that a user of those flows would meet (a wrong result, a crash, lost,
  corrupted or exposed data, a security hole, a failing test); and a test a
  criterion asks for that is missing.
- **Polish** (filed under `### Polish`): everything else, such as behavior no
  criterion asks for, naming, structure, style, comments and documentation,
  refactoring, and cases outside every criterion.
- **When it is unclear, it is needed.** A polish card is frozen, so a needed
  finding filed as polish leaves a closed card undelivered until launch. A
  polish finding filed as needed costs one fix run.

**For the fix agent.** A fix run on a prelaunch pull request builds only the findings under ### Needed for the first version.
The fix agent's prompt (`.github/workflows/agent-fix.yml`) makes the verdict's
`For the fixing agent` section its spec, and the merge gate waits while a fix
run is in flight, in every stage (condition F, DRE-4486). So a fix run
that built the Polish findings would build polish and hold the merge for it,
which is the freeze broken on its costliest path. The findings under the
Polish heading are not the fix run's work: the review follow-up writer,
`scripts/review_follow_up.py`, files them on the polish list (DRE-10842).

## Delegating work that will commit
**Every gate the work must pass goes in the brief, at the moment of handoff.**
A dispatched agent receives this standard through workflow context injection.
Every other writer — a coordinating agent, an operator session, a sub-agent
handed a task brief — receives nothing but the repo, the tools and the
credentials. **Habit does not travel.** If you are applying a rule because you
know it, the writer you hand the work to does not.

The evidence (DRE-2694, 2026-08-23): the `tdd` job has been unchanged since
2026-07-11 and hand-built work honoured it flawlessly for six weeks, in-session,
where the discipline was already in context. The day hand-built CODE work was
first handed to a sub-agent working from a brief that never mentioned the rule,
two PRs broke it within hours — one blocked three hours on a change whose
content was never wrong. Nothing regressed; the delegation did.

So when you hand off work that will commit, write down: the test-first commit
order, the local checks that must be green, and any required check the CI
publishes. **Authorship will not tell you afterwards** — a sub-agent's commits
carry the delegating human's git identity, so the record cannot distinguish
"the operator worked in-session" from "the operator dispatched a sub-agent".

## Test rigor — no vacuous tests
Every test must FAIL if the behavior it claims to verify is removed. Before the
PR, mentally revert your change and confirm the test goes red. A test that
passes against the unmodified codebase proves nothing and the critic rejects it.
- **Scenario + adversarial tests are mandatory when a feature touches ≥2
  systems** — unit-green ≠ live-working. Codify the hand-walk as a test.
- **Integration harnesses in Python, never bash.**
- **Repro a CI failure before claiming a fix** — local `gh`/tooling is authed
  and gives a false green; stub the live tool to fail and run the WHOLE suite.
- **A test never asserts a card number that can move.** Where the number is
  read live — from the board, the branch, or an open card's own state —
  assert the shape ("an open card", "the card this pull request closes"), not
  the identifier. A number the test itself supplies, and a number a committed
  file records as a past decision, are both exact and stay exact
  (`briefs/critic.md`, "A fixture is a snapshot, never the card"). Tests that
  asserted one live card's id went red every time work moved to another card,
  and each move cost a test-only pull request to follow it (DRE-10846).

## CI: narrow per change, whole every night
The CEO's decision, 2026-09-24. Over 2026-09-17 to 09-24, counting only jobs
that got a runner, the fleet spent about 16,800 CI minutes — roughly 40% of all
its runner time. Portico spent 8,850 of those running every suite on every
change, although 83% of its pull requests touched only one side or only docs.
The ask was at least 10% off with no coverage traded away. These five rules are
the shape that buys it, and they apply to every repo in the fleet.

1. **Per change, run only the suites the diff can reach.** A pull request, or a
   push to `main`, runs the suites its changed files can affect and skips the
   rest. The narrowing is a **script the repo's own tests execute against
   throwaway repositories** — Portico's `visual-paths-gate.sh`, agent-bureau's
   `ci_suite_filters.py` — and it **fails open**: any input it cannot read (a
   compare API that errors, a file list it cannot parse) runs everything.

   **A workflow `on: paths:` filter is NOT an acceptable narrowing**, and the
   reason is mechanical rather than stylistic: when the filter excludes a
   change GitHub **creates no check run at all** — the job is not skipped, it
   never exists — so a required check on that job never reports and the merge
   gate waits forever on a result nothing will post. A script that runs and
   decides to skip produces a check run concluding `skipped`, which rule 5
   admits. The filter produces nothing to admit.

2. **Every repo whose PR CI narrows carries a nightly `schedule:` run on
   `main` that runs every suite.** Narrowing is only safe where something still
   runs the whole thing: agent-bureau (DRE-3656), Portico (DRE-4804), and
   bureau-pipeline in `.github/workflows/tests.yml` under its own card. Crons
   stay off the hour and apart from each other, and at least an hour clear of
   the train stubs' own 05:00 PT crons (`0 13` and `0 12` UTC, in each repo's
   `release-train.yml`, `standards/release-train.md`) — the fleet default
   window is round the clock (DRE-5266), so the minute that wakes every train
   at once is the one to stay clear of, and a nightly competing with a train
   for runners delays both.

3. **A red nightly is repaired.** The repo's Red-Main Repair stub
   (`.github/workflows/red-main-repair.yml`) is the rail, and it **must not
   filter `schedule` runs out**: it keys on `workflow_run.conclusion ==
   'failure'` and the head branch being the default branch, never on the event
   that started the run. A nightly nobody repairs is a nightly nobody reads.

4. **A missing nightly alarms.** The fleet watcher (DRE-4805) raises when a
   repo's nightly full run on `main` did not happen. It finds the nightlies by
   reading the workflow files, so **no list of repos is kept anywhere** — a
   repo that narrows its PR CI and forgets the nightly is caught by its own
   workflow file, not by somebody remembering to add it to a list.

5. **Skipped is green, and every narrowing depends on it.** The merge gate and
   the release train already count a `skipped` job as green —
   `GREEN_CONCLUSIONS` in `scripts/merge_gate.py`, which
   `scripts/release_train.py` imports rather than restates. Rule 1's narrowing
   relies on exactly that: the job runs, decides the diff cannot reach its
   suite, and concludes `skipped`. Drop `skipped` from that set and every
   narrowed pull request in the fleet stops merging — change it only with that
   consequence in hand.

**Planned, by stage.** A `prelaunch` repo may narrow further, to single tests,
once its small run is built and the CEO has said yes for that repo. A `live`
repo will run every test on a group of changes, which is not the `Batch closes:`
batch above, before the group merges (the CEO's decision, 2026-12-26). Neither is
built, so today these five rules are all there is. What runs when, by stage, is
in `standards/test-switch-rollout.md`.

## Don't fight over shared files
- **Each card/agent owns DISJOINT files, and that is checked at PLAN TIME.** It
  is not a request made of the builder — by the time a builder could honour it
  the cards are already cut, already parallel, and the collision is already
  paid for. The planner runs a contention pre-flight before it creates the
  cards: list the files each proposed card will create or edit, and where two
  lists intersect on a file that cannot be made append-only, carve a foundation
  card that OWNS that file first and block the others on it
  (`briefs/planner.md`). The plan critic reads the same question before the
  plan reaches the CEO. As a builder you inherit the answer: if you find
  yourself editing a file a sibling card also owns, that is a planning defect —
  say so rather than racing for it. The reverse holds too: a blocker between
  two cards whose footprints share no file, or share only a declared ledger
  (`config/ledger-files.json`) where their lines are apart, needs
  `because <reason>` on its `**Blocked by:**` line, naming no card id, or
  `scripts/plan_blocker_footprint.py` sends the plan back (DRE-8688).
- A shared barrel, registry, route table, or gallery index edited by two open
  PRs conflicts every sibling. If registration would touch a shared file, make
  discovery convention-based (glob) so later work only ADDS files — or
  serialize with a formal blocker.
- **A generated file that changes with every merge is not committed.** A count,
  an index or a render the build can produce belongs in the build, not in git.
  Two open pull requests that each commit their own copy cannot both be right:
  whichever merges second is stale or conflicts, and when neither notices the
  default branch goes red. It did, for 81 minutes, over one generated count
  (DRE-10846, `adr-first-build-mode.md` in agent-bureau). Where the file must
  be in git, one writer owns it — one card, or one bot branch with a `--check`
  that goes red when the copy drifts from its source.
- **AST-sweep all call sites when you add a kwarg** — not one sentinel call site.
- **Producer-consumer drift:** extract a shared module OR update all callers in
  the same commit.
- **Nobody brings a branch up to date by hand unless it conflicts.** Each
  merge of the default branch into a pull request's branch costs a full test
  run, and a review wherever no approval is standing to carry it (DRE-2340):
  in one evening of one card per pull request, most of 328 test runs and 294
  reviews for 49 merges were that churn (DRE-10858). A conflict is the one
  reason to do it by hand. Where a repo has switched on testing against the
  latest default branch, the gate brings the branch up to date once, at merge
  (DRE-10700); until a repo has, the rule for a builder is the same. Work that
  depends on another open pull request is a `blockedBy` relation on the card,
  not a branch kept fresh by hand — the dependent card is not dispatched until
  that one lands. Refreshes the pipeline makes itself are not "by hand" and
  are unchanged: the sweep's refresh of a pull request red only because the
  default branch was red (DRE-3138), and the gate's refresh of a branch that
  would fork the default branch, of one whose new tests have never run against
  the other side's source, or of one GitHub refuses as out of date (DRE-4912,
  DRE-6871, DRE-6195).
- **No case-colliding filenames** (`agentDetail.ts` beside `AgentDetail.tsx`):
  on macOS/Windows the WRONG file imports and the app renders blank while Linux
  CI stays green. Differ by more than case; a CI guard enforces this.

## Migrations
- **Renumber immediately before the PR.** `git fetch origin <default>`, set your
  revision to (highest merged head)+1 with `down_revision` at that head. Sibling
  cards merge migrations while you work — a stale number breaks the chain.
- **A migration is part of every deploy** (`upgrade head` on the just-built
  image, before new code rolls out, abort on failure). One canonical head — a
  double-head makes `upgrade head` ambiguous.
- **`NOT NULL` backfill crashes a live system.** Add nullable → backfill →
  separate release sets `NOT NULL`. Widen `alembic_version` to `varchar(255)`.

## Blockers & heartbeats
- **Blocked-by is a relation, not prose.** Every dependency is a real Linear
  `blockedBy` relation, never just English in the description (prose leaves the
  reconcile/auto-close gates blind). Never name the parent epic as a blocker —
  epics stay In Progress and would deadlock. A `**Blocked by:**` line is
  documentation of the relation and cannot create one: since DRE-2676 a line
  claiming a dependency the board does not hold is a defect in the card, and
  the sweep routes it to `Triage` (`standards/card-quality.md`).
- **Heartbeats:** post one line per phase to the card
  (`⏳ <n>/5 <label>`): 1/5 plan · 2/5 RED · 3/5 green · 4/5 local checks ·
  5/5 PR opened. Never skip 1/5 (it is your "alive" signal). Reporting must
  never block the build.

## Self-hosting convention (supersedes the retired Operator-card convention, 2026-07-11)
bureau-pipeline IS a dispatch target (DRE-1929 Option A; ADR
`adr-bureau-pipeline-self-host.md` in agent-bureau — "agents author, human
promotes", CEO sign-off recorded on DRE-1925). Agent-authored PRs to this repo
are the DESIGNED path: cards dispatch, engineer agents build, the critic
reviews, the gate merges to `main`. The trust boundary is NOT authorship — it
is (1) the authenticated critic + gate (sha-bound verdicts, author ≠ merger
enforced by separate App identities), and (2) THE PROVEN CHANNEL: the fleet
consumes `@stable` (paired `pipeline_ref: stable`, required since DRE-2689),
never this repo's live `main` — bureau-pipeline itself rides `@main` as the
canary channel, and every other repo rides the `expected_ref` agent-bureau's
`config/pipeline-channel.json` gives it. `stable` is a moving tag this repo advances by
itself (DRE-2551), only to a commit on `main` carrying a green
`integration-harness` stamp and only once agent-bureau's mirror tests accept
it (DRE-6496), and `release-gate.yml` validates every move. The fleet has
ridden it since DRE-2553 (2026-08-23), so a bad merge here reaches the fleet
only by passing that proof. What stays a human call is `CHANNEL_HOLD`, the
repository variable that pauses the channel, and the `vN` cut, which nothing
rides. When a plan wants the channel paused, the act is a machine-step row
setting `CHANNEL_HOLD`, never a card for a person, and the call stays the
CEO's, made by approving that plan (DRE-9734, `standards/card-quality.md`). Which repo is on which ref is computed by agent-bureau's
`make check-channel-fleet`, never written here (`docs/self-hosting.md`).
Until DRE-2553 this section named the hand-cut tag as the fleet's gate, and
that held while the fleet rode it (DRE-2709).

Reviewers: verify the verdict binds the head sha and the gate identities held.
Do NOT block on agent authorship — that convention is retired.

## Acceptance
Your PR merges only when every check is green AND the critic verdict is APPROVE
(and, for UI/multi-system cards, the verifier PASSes). Optimize for first-pass
green: run everything you can locally before pushing.

See also: `standards/card-quality.md`, `standards/architecture.md`,
`standards/comms.md` (for any message you post to the CEO).
