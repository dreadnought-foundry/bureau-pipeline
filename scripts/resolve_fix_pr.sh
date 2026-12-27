#!/usr/bin/env bash
set -e
#
# agent-fix.yml's `Resolve PR, mode, and attempt budget` step (id `pr`),
# which runs it as `bash .bureau-pipeline/scripts/resolve_fix_pr.sh`. The
# shell moved here from the workflow's `run:` block unchanged (DRE-5224, by
# `scripts/step_shell.py move`), so it runs as the block ran: `set -e`
# alone, no pipefail. The block's seven GitHub expressions became the two
# env inputs PR_NUMBER and REPO, in the same quoting.
#
# What this script does
# ─────────────────────
#
# It decides whether this fix run does any work, and in which mode. Every
# later step in the job is gated on `steps.pr.outputs.*`, so a run that
# stops here with go=false stops the whole job. In order:
#
#   1. Reads the pull request once with `gh pr view`: its state, head
#      branch, head sha, merge state, base branch, draft flag, changed
#      files, description and whether it comes from another repository
#      (`isCrossRepository`). The head sha goes out
#      as `head_sha` first, because the Report step compares it with the head
#      after the run to tell a fix that pushed nothing from one that did. The
#      merge state goes out beside it as `merge_state`: the thread step reads
#      both to tell a conflict hold a push answered (DRE-10840). The
#      base branch goes out as `base_ref` for the inherited-failure step,
#      which used to read the pull request again for it (Stage 2 fix #21).
#  1a. Refuses a pull request that is not our own, with go=false and one log
#      line, before any other output is written: anything but a plain false
#      in `isCrossRepository` is not ours, a blank included. It writes no
#      no_work and posts nothing. A read that failed has already stopped the
#      step in 1, so it is never taken for this refusal.
#  1b. Refuses a proof record, a head ref `proof_dispatch.proof_record_branch`
#      reads as `agent/DRE-<n>-proof-record`, with go=false, no_work=true
#      and a `fix-refused:` line, in every mode and on every leg, before
#      the thread is read or a mode or budget is resolved. One start is
#      admitted (DRE-6571): a workflow_dispatch on a clean head at a record
#      `proof_dispatch.record_red_checks` reads as red on a check. It reads
#      the head's check runs and the thread into record-checks.json and
#      thread.json (step 4 keeps that read, so the thread is still
#      read once), writes the record's path to proof-record-fix.txt for the
#      Report step, and carries the run's note in `escalation`.
#   2. Refuses anything that is not an `agent/*`, `repair/*` or
#      `bot/onboard-<slug>` branch, and any pull request that is not OPEN,
#      with go=false. The onboarding family's whole name must match
#      ^bot/onboard-[a-z0-9][a-z0-9-]*$, the merge gate's own re-check in
#      evaluate_and_merge.sh, character for character; the literal
#      `bot/onboard` and every other `bot/*` branch stay out (DRE-9862).
#      reconcile.FIX_BRANCH_PREFIXES is this case's Python copy, and
#      tests/test_pipeline_ownership.py fails when the two differ.
#   3. Derives the card from the branch name, the first DRE-<n> in any
#      case, upper-cased; empty for a repair branch, and every card write
#      downstream is guarded on it. A `bot/onboard-<slug>` head's name
#      carries none, and in practice neither does its description: the
#      onboarding engine's template names its declaration file, not a card,
#      so an onboarding run normally goes card-less. It still goes, with an
#      empty card, and the one `fix-no-card:` line it writes to
#      fix-no-card.txt ends every comment this loop posts on that pull
#      request — this step's halt, hold and no-work note, and every
#      comment of the Report step — because with no card the pull request
#      is the only place a stop is reported. Only if the description does
#      name a DRE-<n>, the same pattern read off it, is that the card. It
#      prints the card line the medic reads to the log (DRE-4407).
#   4. Reads the whole comment thread ONCE, every page, through
#      gh_read_retry.py into $TMPD/thread.json. A refusal is retried; one
#      that persists stops the step with its reason and writes no go=true.
#      An unreadable thread is never replaced by an empty list, because an
#      empty list reads as no halt, a fresh budget and no standing hold.
#      Everything below reads that one file.
#   5. Applies the convergence halt (`fix_convergence.py halt`). When
#      enough fix runs on THIS head sha already ended with nothing to
#      show, it refuses with go=false and, once per round, posts a
#      `🧯 fix-convergence-halt @<sha8>` comment with WRITER_TOKEN. Only
#      the worker bot's own markers count, and a new commit resets the
#      count. A person's `Operator decision`, newer than the newest halt on
#      this commit, allows exactly one more run there; if that run pushes
#      nothing too, the halt stands again and is posted once for the new
#      round.
#   6. Picks the mode. A DIRTY pull request is in conflict mode unless the
#      critic's standing verdict is REQUEST_CHANGES with no fix pushed
#      since it landed; anything else is fix mode. Only verdicts the
#      qa-bot authored and push markers the worker bot authored count.
#      A pull request that is not DIRTY is first put to
#      `server_merge_check.py decide` (DRE-10896): `declined`, either cause,
#      is read exactly as DIRTY and its `line=` echoed once; `clear` changes
#      nothing; `unknown` changes nothing and says why in one line. A DIRTY
#      pull request makes no such read, and `merge_state` stays GitHub's.
#  6b. Refuses a DRAFT, in either mode, with go=false and no_work=true,
#      before the budget is read: a draft is a person's work in progress.
#      Fix mode posts nothing. Conflict mode spends no round, posts no hold
#      and writes nothing to the card; it posts one `⏸️ Conflict round not
#      started:` line saying the round waits for the pull request to be
#      marked ready, never once per commit: it is said again only after a
#      round ran or another not-started note was posted (DRE-10791). Marked
#      ready, the next wake resolves it as before.
#  6c. Ends a conflict-mode dispatch whose stop still stands (DRE-10638),
#      with go=false, no_work=true and one `NO WORK DONE` line naming the
#      cause and what releases it, posting nothing and reading no budget.
#      Only when the thread holds a Bot-typed `✋ conflict-stop @<head8>`
#      comment does it read the base branch's tip (`git/ref/heads/<base_ref>`,
#      through gh_read_retry.py) and ask `conflict_paths.py standing
#      --any-bot` — any pool bot's stop counts, a person's never does; a
#      read that fails stops the step and never reads as go=true.
#   7. Tells a hand dispatch from a machine one. A workflow_dispatch is by
#      hand only when TRIGGERING_ACTOR is a plain login; `github-actions`
#      and any `[bot]` actor is the pipeline restarting itself.
#   8. Applies the attempt budget (`fix_budget.py decide`), which answers
#      ACTION run, noop or hold, with the attempt number, whether this
#      attempt is re-armed by an operator's answer, and the convergence
#      counts. Fix mode stops on consecutive non-converging review rounds
#      or at a hard ceiling; conflict mode has its own count of five
#      rounds, and stops too at two rounds the pre-push hook refused
#      (DRE-10750, DRE-10810). Its env file is sourced: every value in it is a word or an
#      integer, never thread text.
#  8b. Asks, in conflict mode when the budget says run and only then,
#      whether the branch carries another open pull request's head
#      (the conflict-check of scripts/stacked_prs.py, DRE-10760). `clear` runs the round
#      as before. `stacked` and `unknown` write go=false and no_work=true,
#      a `NO WORK DONE:` line, and one `⏸️ Conflict round not started:`
#      note ending with the commit, posted once per head and answer, with
#      no round spent, no hold and no card write.
#   9. Composes the next agent's escalation line: conflict-only
#      instructions in conflict mode, with the rule for a merge the repo's
#      declaration started (`.bureau-pipeline/conflict-plan.md`), a
#      fresh-eyes re-derivation on fix
#      mode's last budgeted non-converging round, else empty.
#  10. Ends. ACTION=run writes go=true. Otherwise it writes go=false and
#      no_work=true, and then: noop (an answer is standing and the sweep
#      owns the restart) posts at most one tagged notice and never a hold;
#      hold posts the 🛑 hold that asks for an Operator decision and
#      writes held=true — unless that hold is already standing at this
#      head with no newer decision, when it posts nothing, writes no
#      held and says so in the log and fix-no-work.txt (DRE-7506).
#
# Outputs, to $GITHUB_OUTPUT, for the steps that read `steps.pr.outputs.*`:
# head_sha, merge_state, go, mode, number, branch, card, attempt, rearmed, stopped_by,
# classification, fresh_eyes, nonconverging, stop, ceiling, escalation,
# and on the no-work paths no_work and held.
#
# Inputs, all from the step's env, each read as data:
#
#   GH_TOKEN          the pool-selected reader token every read uses, and
#                     the noop notice and the 🛑 hold are posted with
#   WRITER_TOKEN      the App token the convergence halt is posted with, so
#                     it is authored by the login WORKER_LOGIN names
#   WORKER_LOGIN      the loop's own identity, `<app-slug>[bot]`, from this
#                     run's minted token; the markers it counts are its own
#   EVENT_NAME        how the run started (workflow_dispatch, issue_comment…)
#   TRIGGERING_ACTOR  who started it, read from the event, never from text
#                     a commenter can write
#   PR_NUMBER         the pull request: the comment's issue number, or the
#                     dispatch's pr_number input
#   REPO              owner/name, for every `gh` call
#
# From the runner: GITHUB_OUTPUT and RUNNER_TEMP ($TMPD, /tmp without it).
# Files it leaves in $TMPD: thread.json, halt.env, fix-budget.env,
# stack.env (a conflict round that would run), base-tip.json (a conflict
# dispatch whose thread holds a stop at this head),
# fix-no-work-note.md, fix-classification.txt, and fix-no-work.txt, which
# the job's no-work report step reads; on a proof record's admitted dispatch,
# record-checks.json and proof-record-fix.txt too; on an onboarding head
# whose description names no card — today, every onboarding head —
# fix-no-card.txt.
#
# Incident history
# ────────────────
#
# One note per card, oldest first, each dated by when it reached
# agent-fix.yml. Where a later card changed an earlier rule, the note states
# the rule as it holds now, once, and names the cards that got it there.
#
# 2026-07-09 · DRE-1988. The loop takes instructions only from the qa-bot:
#   a "QA Critic" verdict counts toward the mode only when the QA bot
#   identity authored it, because any commenter can type the marker. The same card set the discipline WORKER_LOGIN follows: the
#   identity comes from this run's minted token, never a hardcoded name an
#   App rename outdates.
#
# 2026-07-10 · DRE-1995. The worker bot's own bookkeeping (the push
#   marker and the attempt counters) is posted as agent-bureau-bot[bot],
#   which DRE-1988's qa-bot filter did not cover. Every read-back of it —
#   the push marker here, the markers the halt and the budgets count — is
#   filtered to that author, so a planted marker can neither flip
#   fix-versus-conflict routing, freeze the loop on a healthy pull request,
#   burn a budget, nor free one.
#
# 2026-07-10 · DRE-1996. No agent-influenced field reaches the shell raw.
#   The convergence receipt carried to the Report step is one line
#   fix_budget composes from a fixed vocabulary and integers; nothing here
#   echoes a comment body. WHY and CLASSIFICATION carry no backtick,
#   dollar, quote or backslash (pinned by tests/test_fix_convergence.py),
#   which is what makes them safe inside the hold's double-quoted body.
#
# 2026-07-11 · DRE-1927. repair/* branches join agent/*: a repair pull
#   request's REQUEST_CHANGES runs through this loop with its existing
#   budgets, the ADR's no-new-retry-loop guardrail. A repair branch carries
#   no card, which is why every card write is guarded on CARD.
#
# 2026-07-11 · DRE-2024, then DRE-1995 and DRE-4848 (2026-09-25) — the
#   convergence halt. DeltaSolv PR #120 died at "Reached maximum number of
#   turns (60)" five times in one evening; another identical run was a
#   token bonfire, not a retry. DRE-2024 refused a run on a head sha where
#   earlier fix runs ended with the no-progress marker, saying so once per
#   sha; is_error deaths keep their own cap in fix_dead_run.py, and this
#   closed the uncapped escalate path. DRE-1995's filter means only worker
#   bot markers count. DRE-4848 moved the halt's one write to WRITER_TOKEN:
#   posted on the pool reader, the halt was authored by whichever pool bot
#   was selected, its own once-per-commit check never found it, and portico
#   #687 got forty identical halts. The rule as it holds now is step 5
#   above, and lives in fix_convergence.halt().
#
# 2026-08-09 · DRE-2316. Every fix attempt rides the workhorse ladder, and
#   the model id is not pinned here: the job's "Select model" step resolves
#   it from config/models.yaml. The last budgeted non-converging round
#   changes the framing, never the model.
#
# 2026-08-12 · DRE-2409, then DRE-2548 (2026-08-27), DRE-2813 (2026-08-29)
#   and DRE-3451 (2026-09-09) — the hold message. DRE-2409 made the hold
#   state its own way out: an Operator decision comment, matched by intent.
#   The message stays inline rather than reading `fix_context.py
#   --answer-format`, and tests pin each sentence to its fix_context
#   constant so the two cannot drift: the example to DECISION_EXAMPLE
#   (tests/test_operator_decision_restart.py), the next two to
#   RESTART_PROMISE and SKIP_NOTICE (DRE-2548, which tells the operator
#   what actually starts the loop), and the last to HAND_DISPATCH_NOTICE
#   (DRE-2813). What starts the loop, since DRE-3451, is the comment
#   itself: the job's gate admits it and its decision step validates it,
#   with the 15-minute reconcile sweep as the backstop rather than the only
#   route. DRE-4848 made that promise hold through the convergence halt
#   too, for one run.
#
# 2026-08-29 · DRE-2813 (with DRE-2053) — the budgets and the hand
#   dispatch. On PR #199 an operator answered a spent budget at 15:27; a
#   hand dispatch at 15:29 did no work but posted a fresh 🛑 hold; the hold
#   was newer than the answer, and at 15:33 the reconcile sweep stood down
#   for good. Both budgets and what a spent one may do about a standing
#   answer are now fix_budget.py's to decide, through the same fix_context
#   predicates the sweep reads, so "the sweep is armed" and "this dispatch
#   may act" cannot disagree. A hand dispatch on an answered pull request
#   is a noop that posts no hold. The pipeline's own dispatch runs on one
#   re-armed attempt. A run that did nothing writes no_work, which the
#   job's last step turns into a notice and a summary. Hand versus machine
#   is read from the event: `gh workflow run` under a workflow's
#   github.token initiates as `github-actions` (DRE-2053), and the
#   incident's run records show `github-actions[bot]` on all four machine
#   dispatches and a person's login on the hand one
#   (tests/fixtures/agent-fix-runs-2026-08-29.json). Any bot-shaped actor
#   counts as machine. That is the safe direction: reading the sweep's own
#   restart as a hand dispatch would strand the pull request with its one
#   answer spent, while reading a hand dispatch as machine only buys one
#   attempt of real work. The two budgets were split long before, after
#   PR #13 nearly reached a human hold on conflict churn while holding an
#   APPROVE, and PR #25 spent review attempts on a fix the critic never
#   saw — which is why a REQUEST_CHANGES verdict is outstanding only if no
#   fix was pushed since.
#
# 2026-09-08 · DRE-2817. The fix budget measures convergence, not
#   attempts. Fix mode stops on consecutive non-converging review rounds,
#   with a hard ceiling as the runaway backstop. fix_budget's env file
#   gained STOPPED_BY, NONCONVERGING, STOP and CEILING under the same
#   fixed-vocabulary rule, and its one line of prose went to its own file,
#   carried to the Report step as the attempt's classification. The
#   fresh-eyes re-derivation moved off "attempt 3", where a converging loop
#   was told to throw a good approach away, onto the last budgeted
#   non-converging round. The 🛑 hold says which stop it was —
#   non-convergence (the loop was circling) or the ceiling (it kept
#   finding new work and ran out of runway) — after the unchanged "🛑 Fix
#   budget exhausted" prefix that linear_ops.CONSOLE_HOLD_MARKERS and the
#   act registry's `unconverted` row key on.
#
# 2026-09-17 · DRE-4139, then DRE-4157 with DRE-4109 (2026-09-18) — one
#   read. DRE-4139 found three unpaginated reads of the thread, each seeing
#   only GitHub's default page of the oldest 30 comments, so on a long pull
#   request the standing verdict and the last push marker were invisible
#   and a DIRTY pull request picked the wrong mode; it made them one
#   paginated read, so both indexes point into the same list. DRE-4157
#   found four reads in all, the first piped straight into jq, and a
#   throttled `gh` put its error page on stdout and killed jq (portico
#   #582). The thread is now read once, for the halt, the mode and the
#   budgets, through gh_read_retry.py, the sweep's DRE-4109 retry seam, and
#   an unreadable thread stops the step rather than reading as empty.
#
# 2026-09-20 · DRE-4407. A run GitHub records on the default branch, as a
#   dispatch is, names its card in its log on the card line below, so the
#   medic can find the card for it; qa-review.yml carries the full reason.
#   Only that line may carry the card prefix: the medic's test cuts the
#   step at the first line that does.
#
# 2026-10-02 · DRE-5224. The step's shell moved to this file. In the
#   workflow it was a 17,921-character block holding seven expressions,
#   which compiles to one expression against the 18,000-character budget
#   in tests/test_workflow_expression_budget.py (DRE-3484). Its comments
#   were kept short and pointed elsewhere for that reason, and the note on
#   the card-in-the-log line called the block "expression-budget tight".
#   That budget no longer applies here: this file holds no expression.
#
# 2026-10-04 · DRE-5801. A draft gets no fix-mode run. Five hand-built
#   drafts drew a critic REQUEST_CHANGES that day; the fix agent disputed
#   each finding and each card was parked in Triage, to be moved back to
#   Hand-work by hand (agent-bureau #3134, #3142, #3139, bureau-pipeline
#   #714, #713). The critic now skips a draft, and this refusal covers a
#   verdict that was already standing, or that landed before the PR went
#   back to draft. The refusal reads GitHub's own `isDraft` off the one
#   PR read in step 1, and the Report step never parks a draft's card.
#   Conflict mode was left running on a draft here, because the branch
#   had to be reconciled with its base whatever the flag said (DRE-3467);
#   DRE-10791 reversed that exception, below.
#
# 2026-10-06 · DRE-5927. A proof record gets no fix run in any mode. On
#   portico #911 (DRE-5591) the critic sent a record back for rows that were
#   not observed; the fix agent was dispatched, found it held no AWS
#   credentials and stopped, and a person chased the pull request. A
#   record's defects are rows only the proof run, holding the proof
#   identities, can observe again. Every leg reaches this step — the
#   comment-triggered start and every workflow_dispatch, which skips the
#   decision step — so the refusal sits here, at step 1b, and the sweep's
#   `fix_dispatch_blocked` refuses the dispatch before it is made. An
#   operator's answer on a record still dispatches one run, by design, and
#   that run ends here with one no-work notice. The branch is the signal:
#   a record opened by hand on an ordinary card branch keeps today's path.
#
# 2026-10-10 · DRE-6571. A record red on a check gets one fix run. On
#   bureau-pipeline #896 (2026-10-09) the critic approved a record at
#   a89e0ba1 and a unit test failed on it for two hours. The fix agent was
#   kept off it, the proof dispatcher found no decline note and said there
#   was nothing to answer, and a person pushed the one-file test fix by
#   hand. A failed check is not a row, and the proof run never changes code.
#   So step 1b admits a workflow_dispatch on a clean head when
#   `proof_dispatch.record_red_checks` — the rule the approved-but-red sweep
#   reads too, never a copy — names a failed non-review check and the gate
#   has not declined the record at that head as not proven. The run is told
#   the record's path and that the record is not its file, and the Report
#   step names a commit that changes it anyway. A critic send-back (the
#   comment leg) and a conflict are still refused: those are the proof
#   run's.
#
# 2026-10-10 · DRE-6533. The hold has a third arm. A streak of re-reviews
#   that said nothing about convergence now spends a budget of its own and
#   stops as STOPPED_BY=silence, one round later than before, so the
#   person is told the reviews did not say whether they found new ground —
#   not that the reviewer kept landing on the same ground (agent-bureau
#   #3481: three reviews, three different findings, stopped as circling).
#   The non-convergence and ceiling wordings are unchanged.
#
# 2026-10-18 · DRE-7506. One hold notice per hold. Bureau-pipeline PR
#   #1134 (DRE-7284) got 58 identical conflict holds between 23:15Z on
#   10-17 and 09:05Z on 10-18, one per fix run, until the operator merged
#   main by hand (ddfef792); it later got the fix-budget hold three times
#   at one head. The hold is posted on GH_TOKEN, so its author is
#   whichever pool bot was selected (agent-bureau-bot-4[bot] and -3 there)
#   and a check filtered to WORKER_LOGIN would find none of them — the
#   DRE-4848 failure in a new place. A hold now ends with the commit it
#   was posted at, after its pinned sentences. Before posting, the newest
#   Bot-typed comment that opens with this hold's own words is read: at
#   this head, with no person's Operator decision newer, it is standing
#   and this run posts nothing and writes no held=true, so the card gets
#   no repeat either. A new commit, including a hand-pushed merge that
#   leaves no push marker, or a newer decision releases it. A hold from
#   before this change carries no commit and reads as released, once.
#
# 2026-10-30 · DRE-8503. Conflict mode merges the pull request's own base.
#   At 3:44 and 3:46 PM PT a fix run committed `merge: resolve conflicts
#   with main (round 1/2)` onto agent-bureau's
#   agent/DRE-8281-send-to-planning-pr, whose base is
#   agent/DRE-8277-initiatives-drafts-pr. The diff against that base then
#   carried main's own work, 251 files and 13,343 lines, and the critic
#   refused it as too large. The conflict-mode instruction now names
#   origin/<base_ref> from the same read, and for an ordinary pull request
#   that is the default branch, as before.
#
# 2026-12-14 · DRE-10750. DeltaSolv PR #303's conflict round 3 pushed an
#   ordinary one-parent commit under the merge message, and the TDD
#   commit-order check went red with no way back. The pre-push hook now
#   refuses a conflict-round commit that is not a real merge with the base,
#   and the conflict-mode instruction says so in one sentence, with the
#   remedy, so the agent expects it. A refused round spends no round;
#   fix_budget's STOPPED_BY=refused, at two refusals, takes its own hold,
#   "Conflict rounds refused", which names the refusals rather than five
#   spent rounds. Its REFUSED count comes from the same env file.
#
# 2026-12-21 · DRE-10810. DeltaSolv PR #315's conflict round pushed a
#   merged tree that does not compile. The same hook now runs the repo's
#   declared check (conflict_round_check.py) after the merge guard, and the
#   conflict-mode instruction carries one more sentence, DECLARED_CHECK_RULE,
#   on lines of its own so a card that edits the long echo line does not
#   collide with this one. A check refusal is counted like a non-merge
#   refusal, so the "Conflict rounds refused" hold names both causes.
#
# 2026-12-08 · DRE-9862. The onboarding run's own pull request gets the fix
#   agent. At 11:13 PM PT on 2026-12-07 the onboarding run for proof-trial
#   (agent-bureau run 48008802110, card DRE-9798) opened agent-bureau #4899
#   on bot/onboard-proof-trial-sandbox; the critic asked for changes over
#   three tests that pinned the roster's size, and Agent Fix run 48015588043
#   ran 31 seconds and stopped here as "not an agent branch". The merge gate
#   merges that family on APPROVE, so the two gates disagreed about one
#   branch, and the onboarding run polling for the merge would have timed
#   out; a person fixed the tests by hand. Step 2 now admits
#   bot/onboard-<slug> by the merge gate's own slug regex, and step 3 looks
#   for its card in the description the step 1 read now carries. None of
#   the twenty onboarding pull requests bureau-pipeline had by then named a
#   card there (the critic's count on #1654), so the run is card-less as a
#   rule: nothing moves on the board, and the `fix-no-card:` line on every
#   comment the loop posts — a halt and a hold too, not only a push — is
#   what tells a person on the pull request that the stop is theirs. The
#   literal bot/onboard and every other card-less branch the gate merges
#   stay out.
#
# 2026-12-15 · DRE-10760. A conflict round leaves a stacked branch alone.
#   On 2026-12-14 DeltaSolv PR #315 was stacked on PR #303, still open. Its
#   conflict round merged main into it; main did not have #303's screens,
#   and the round pushed a result that did not compile. Step 8b now asks the
#   merge gate's own stack question (scripts/stacked_prs.py) before go=true:
#   a branch that carries another open pull request's head is not merged
#   until that pull request merges, and an unread stack is never read as
#   clear. It sits here, not in the merge gate, because every conflict round
#   reaches this step whoever dispatched it. The note it posts is not a
#   `🔀 Conflict resolution` marker, so fix_budget counts no round for it.
#   Not seen, and named on the card: a parent closed without merging (no
#   longer listed open), a parent that moved on after the child branched,
#   and a pull request targeting its parent whose round merges main anyway.
#
# 2026-12-15 · DRE-10791. A conflict round waits on a draft. This reverses
#   the exception DRE-5801 kept above. On 2026-12-14 DeltaSolv PR #372 had
#   been a draft since 5:13 PM PT and the Designer was merging main into it
#   by hand (5:19 and 5:21 PM) when a conflict round pushed "merge: resolve
#   conflicts with main (round 1)" at 5:22 PM; the Designer's next merge
#   landed on top of it at 5:23 PM. Two writers on one branch; the same
#   shape cost DeltaSolv PR #304 work that day. A draft is never merged (the
#   merge gate's condition 4 holds every draft), so reconciling it buys
#   nothing while a person is still on it. Step 6b now refuses conflict
#   mode too, before the budget is read, so a draft whose five rounds are
#   spent gets no 🛑 hold. Its one waiting line carries DRE-10760's prefix
#   and is not keyed on the head: it stands until a Bot-typed `🔀 Conflict
#   resolution` round marker, or another not-started note, is newer, read
#   off the thread step 4 already read by `fix_budget.
#   draft_conflict_note_standing`. That is not "once per stretch as a
#   draft": a second stretch after a person resolved the conflict by hand
#   (no round marker, no new note) gets no fresh line, by choice — the
#   standing one still says the same thing. The round marker counts from
#   any Bot-typed author on its FIRST line, not only this run's
#   WORKER_LOGIN: the pool posts it from whichever slot ran the round, the
#   reconcile sweep reads it the same way, and a verdict quoting the marker
#   in its body never matches a first line.
#   Two dispatchers reach a DIRTY draft here. The merge gate fires on pull
#   request events, which a conflicted pull request rarely emits. The
#   reconcile conflict sweep (`unstick_conflicts`) wakes every pass, about
#   96 a day, and once held a slot under CONFLICT_FIX_CAP each time for a
#   run that did nothing; it now asks the same reader and skips a DIRTY
#   draft whose line stands, so a draft is dispatched once to post the
#   line and then not again until it is re-armed. The step-8b stacked read
#   reads past a draft note, so a draft stretch does not make the stacked
#   note repeat at a head where it was already said.
#
# 2026-12-15 · DRE-10840. A conflict hold a person's push answered is read
#   as answered. On DeltaSolv PRs #378 and #350 the conflict budget ran
#   out, a person merged main in by hand and the conflict was gone, but the
#   fix agent still stopped on the hold. This file now writes the merge
#   state it already read as `merge_state`, and fix_context.py releases the
#   conflict-budget hold when the head is no longer its held commit and
#   that state says no conflict. Nothing here reads it; the hold's opening
#   words, fix_context.CONFLICT_HOLD_PREFIX, are what that rule keys on.
#
# 2026-12-15 · DRE-10638. A standing conflict stop ends the next dispatch.
#   On 2026-12-13 DeltaSolv PRs #193 and #194 lost drawings to conflict
#   rounds that took one whole side of a file. DRE-10607 merges by the repo's
#   declaration and writes a stop's `✋ conflict-stop` report; nothing posts
#   one yet — the wiring card DRE-10640 is to. A stop parks nothing, and the
#   reconcile sweep dispatches every conflicted agent pull request on every
#   pass, so each stop would cost a full job per sweep. Step 6c ends that
#   dispatch before checkout. It reads a stop from any Bot-typed author
#   (`conflict_paths.py standing --any-bot`), never from WORKER_LOGIN alone,
#   so DRE-10640 may post it on GH_TOKEN, the pool-selected identity, like
#   the draft note and the stacked note; a person's comment never counts.
#   The reconcile sweep still dispatches a stopped pull request on every
#   pass, which step 6c ends cheaply; a sweep-side skip like DRE-10791's for
#   drafts is owed as a follow-up. A `drawings` stop
#   stands at its commit whatever the base does; a `rebuild` or
#   `declaration` stop stands only while both the commit and the base
#   branch's tip are the ones it was posted for. The tip is read now, never
#   off baseRefOid: on 2026-12-14, with main at 48fafde, open PR #1769
#   reported 66c127b1 (43 commits behind) and #1766 reported 643ec183 (51
#   behind), so a stop would never read as standing and never be released
#   by the base moving. The conflict instruction also tells the agent to
#   follow the plan file a declared merge leaves, never to take one whole
#   side of a file it names, and to run `conflict_paths.py rebuild` with the
#   Bash tool's 600000 ms timeout. That rule comes first, before any merge
#   command, and forbids `git merge --abort`: an agent told to merge first
#   meets the merge `prepare` left in progress, and aborting it throws away
#   the drawing-by-drawing merge the declaration built.
#
# 2026-12-21 · DRE-10896. A pull request GitHub can merge cleanly goes to the
#   conflict round when a server-side merge would settle a declared drawing
#   both sides changed line by line — the loss DRE-10607 exists to prevent.
#   Epic DRE-10648's merge gate and sweep send such a pull request here, and
#   GitHub does not call it DIRTY, so step 6 asks the same reader they do,
#   `server_merge_check.py decide`, and reads `declined` as DIRTY: a standing
#   REQUEST_CHANGES still keeps fix mode, and 6b, 6c and 8b apply as to any
#   conflict round. The cost, in a repo with no declaration, is one
#   declaration read per non-DIRTY dispatch that reaches step 6.
#
PR=${PR_NUMBER}
INFO=$(gh pr view "$PR" --repo ${REPO} --json state,headRefName,headRefOid,mergeStateStatus,baseRefName,isDraft,files,body,isCrossRepository)
# The fix run reads only our own pull requests (step 1a): anything but a plain false is
# not ours, a blank included. A read that failed has already stopped the step.
OWN=$(echo "$INFO" | python3 -c "import json,sys; print(json.load(sys.stdin).get('isCrossRepository') is False)")
[ "$OWN" = "True" ] || { echo "not our own pull request"; echo "go=false" >> "$GITHUB_OUTPUT"; exit 0; }
STATE=$(echo "$INFO" | python3 -c "import json,sys; print(json.load(sys.stdin)['state'])")
BRANCH=$(echo "$INFO" | python3 -c "import json,sys; print(json.load(sys.stdin)['headRefName'])")
MSTATE=$(echo "$INFO" | python3 -c "import json,sys; print(json.load(sys.stdin)['mergeStateStatus'])")
# Read by the Report step: did the fix push a new commit (step 1).
HEAD_SHA=$(echo "$INFO" | python3 -c "import json,sys; print(json.load(sys.stdin)['headRefOid'])")
echo "head_sha=$HEAD_SHA" >> "$GITHUB_OUTPUT"
# GitHub's merge state, off the same read, for the thread step: a conflict
# hold a push answered is read as answered only when it says no conflict
# (DRE-10840).
echo "merge_state=$MSTATE" >> "$GITHUB_OUTPUT"
# The base branch, off the same read (Stage 2 fix #21): the inherited-failure
# step used to read the pull request again for it. Empty when absent, and the
# step then reads it itself.
BASE_REF=$(echo "$INFO" | python3 -c "import json,sys; print(json.load(sys.stdin).get('baseRefName') or '')")
echo "base_ref=$BASE_REF" >> "$GITHUB_OUTPUT"
# A proof record is the proof run's to re-observe, never the fix agent's to
# patch (step 1b, DRE-5927). The head ref reaches the predicate as argv, and
# a predicate that cannot run stops the step (bash -e) rather than read as no.
IS_RECORD=$(python3 -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import proof_dispatch; print(str(proof_dispatch.proof_record_branch(sys.argv[1])).lower())' "$BRANCH")
# The thread's one read, every page (step 4, DRE-4157): step 1b's admitted
# record reads it here, and step 4 keeps that read rather than read twice.
TMPD="${RUNNER_TEMP:-/tmp}"
read_thread() {
  python3 .bureau-pipeline/scripts/gh_read_retry.py --out "$TMPD/thread.json" \
    gh api --paginate --slurp \
    "repos/${REPO}/issues/$PR/comments?per_page=100"
}
RECORD_NOTE=""
if [ "$IS_RECORD" = "true" ]; then
  # The one exception (DRE-6571): a dispatch on a clean head, at a record
  # proof_dispatch.record_red_checks reads as red on a check, is the
  # approved-but-red sweep's and runs — for the check only. The rule is read
  # off the head's check runs and the thread, never restated here, and an
  # unreadable read stops the step (bash -e) rather than admit or refuse.
  if [ "$EVENT_NAME" = "workflow_dispatch" ] && [ "$MSTATE" != "DIRTY" ]; then
    python3 .bureau-pipeline/scripts/gh_read_retry.py --out "${RUNNER_TEMP:-/tmp}/record-checks.json" \
      gh api --paginate --slurp \
      "repos/${REPO}/commits/$HEAD_SHA/check-runs?per_page=100"
    read_thread
    RECORD_NOTE=$(echo "$INFO" | python3 -c 'import json, sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import proof_dispatch; red = proof_dispatch.record_red_checks_read(*sys.argv[1:5]); print(proof_dispatch.admit_record_fix(red, json.load(sys.stdin).get("files"), sys.argv[5]) if red else "")' \
      "$BRANCH" "$HEAD_SHA" "${RUNNER_TEMP:-/tmp}/record-checks.json" \
      "$TMPD/thread.json" "${RUNNER_TEMP:-/tmp}/proof-record-fix.txt")
  fi
  if [ -z "$RECORD_NOTE" ]; then
    # A refused record leaves no thread behind: nothing past here reads it.
    rm -f "$TMPD/thread.json"
    echo "fix-refused: #$PR is a proof record ($BRANCH) — the proof run re-observes it, the fix agent does not patch it" \
      | tee "${RUNNER_TEMP:-/tmp}/fix-no-work.txt"
    echo "go=false" >> "$GITHUB_OUTPUT"
    echo "no_work=true" >> "$GITHUB_OUTPUT"
    exit 0
  fi
  echo "proof record #$PR is red on a check — the fix agent has it, for the check only (DRE-6571)"
fi
# agent/* and repair/* (DRE-1927), and the onboarding run's own per-slug
# branch (DRE-9862); a repair branch has no card.
case "$BRANCH" in agent/*|repair/*|bot/onboard-*) ;; *) echo "not an agent branch"; echo "go=false" >> "$GITHUB_OUTPUT"; exit 0;; esac
# The one family: the suffix must be a slug, by the merge gate's own regex.
case "$BRANCH" in bot/onboard-*) [[ "$BRANCH" =~ ^bot/onboard-[a-z0-9][a-z0-9-]*$ ]] || { echo "not an agent branch"; echo "go=false" >> "$GITHUB_OUTPUT"; exit 0; };; esac
[ "$STATE" != "OPEN" ] && { echo "PR is $STATE"; echo "go=false" >> "$GITHUB_OUTPUT"; exit 0; }
CARD=$(printf '%s' "$BRANCH" | grep -oiE 'DRE-[0-9]+' | head -1 | tr '[:lower:]' '[:upper:]' || true)
# An onboarding branch names no card. Its description may, by the same
# pattern; only the matched DRE-<n> leaves the read, never the text around
# it. No onboarding description has named one yet, so the card-less run is
# today's case: every comment this loop posts on the pull request then ends
# with the one line below, the only place a stop can reach a person.
NO_CARD_LINE=""
case "$BRANCH" in
  bot/onboard-*)
    CARD=$(printf '%s' "$INFO" | jq -r '.body // ""' | grep -oiE 'DRE-[0-9]+' | head -1 | tr '[:lower:]' '[:upper:]' || true)
    if [ -z "$CARD" ]; then
      NO_CARD_LINE="fix-no-card: #$PR on $BRANCH is the onboarding run's own pull request, and its description names no card — this fix loop moves and comments on no card, so this pull request is the only place it reports, a stop included."
      printf '%s\n' "$NO_CARD_LINE" | tee "$TMPD/fix-no-card.txt"
    fi
    ;;
esac
# What a card-less onboarding run's comments end with: nothing, or the line.
NO_CARD_TAIL=${NO_CARD_LINE:+$'\n\n'$NO_CARD_LINE}
# The card in the log (DRE-4407).
if [ -n "$CARD" ]; then echo "bureau-card: $CARD"; fi

# One read of the thread, then the convergence halt (steps 4 and 5;
# DRE-4157, DRE-2024, DRE-4848).
# Step 1b read every page of it already on an admitted record (DRE-6571).
if [ -z "$RECORD_NOTE" ]; then
  read_thread
fi
SHA8=${HEAD_SHA:0:8}
# Sourced: words and an integer. Unreadable stops the step (bash -e).
python3 .bureau-pipeline/scripts/fix_convergence.py halt \
  --comments-file "$TMPD/thread.json" --worker-login "$WORKER_LOGIN" \
  --sha8 "$SHA8" --env-out "$TMPD/halt.env"
. "$TMPD/halt.env"
if [ "$HALT" = "true" ]; then
  if [ "$POST_HALT" = "true" ]; then
    GH_TOKEN="$WRITER_TOKEN" gh pr comment "$PR" --repo ${REPO} \
      --body "🧯 fix-convergence-halt @$SHA8: $NOPROG fix runs on this exact commit already ended with nothing to show — the loop is not converging, so the pipeline refuses to dispatch another identical run. A new commit on the branch, or a comment from your own account whose first line starts with the words Operator decision, is needed to move this PR. A decision allows one more run on this commit.$NO_CARD_TAIL"
  fi
  echo "convergence halt: $NOPROG no-push fix runs at $SHA8 — refusing to run again"
  echo "go=false" >> "$GITHUB_OUTPUT"
  exit 0
fi
if [ "$CLEARED" = "true" ]; then
  echo "convergence halt cleared: a person's Operator decision allows one more run at $SHA8"
fi

# The mode (step 6). Only qa-bot verdicts count (DRE-1988).
VERDICT=$(jq -r '[(add // [])[] | select(.user.login == "agent-bureau-qa-bot[bot]") | select(.body | contains("QA Critic"))] | last | .body // empty' \
  "$TMPD/thread.json" 2>/dev/null | head -1 || true)
# REQUEST_CHANGES is outstanding only if no fix was pushed since.
LAST_VERDICT_IDX=$(jq -r '[(add // []) | to_entries[] | select(.value.user.login == "agent-bureau-qa-bot[bot]") | select(.value.body | contains("QA Critic"))] | last | .key // -1' \
  "$TMPD/thread.json")
# Worker-bot push markers only (DRE-1995).
LAST_PUSH_IDX=$(jq -r '[(add // []) | to_entries[] | select(.value.user.login == "agent-bureau-bot[bot]") | select(.value.body | contains("pushed — CI and critic review re-running"))] | last | .key // -1' \
  "$TMPD/thread.json")
MODE=fix
# A pull request GitHub can merge cleanly is still the conflict round's when
# a server-side merge would settle a declared drawing both sides changed
# (DRE-10896): the reader's `declined`, either cause, reads as DIRTY below.
# A DIRTY pull request makes no read. The reader exits 0 for every answer,
# so a run that writes none (or fails) reads as unknown, never as declined.
CONFLICTED=false
[ "$MSTATE" = "DIRTY" ] && CONFLICTED=true
if [ "$CONFLICTED" = "false" ]; then
  SMC=$(python3 .bureau-pipeline/scripts/server_merge_check.py decide \
    --repo "${REPO}" --base "$BASE_REF" --head "$HEAD_SHA" --pr "$PR" 2>&1) || true
  SMC_ANSWER=$(printf '%s\n' "$SMC" | sed -n 's/^answer=//p' | head -1)
  case "$SMC_ANSWER" in
    declined)
      CONFLICTED=true
      printf '%s\n' "$SMC" | sed -n 's/^line=//p' | head -1 ;;
    clear) ;;
    *)
      SMC_REASON=$(printf '%s\n' "$SMC" | sed -n 's/^reason=//p' | head -1)
      [ -n "$SMC_REASON" ] || SMC_REASON="the reader wrote no answer: $(printf '%s' "$SMC" | tr '\n' ' ' | cut -c1-300)"
      echo "server-merge: PR #$PR — whether a declared drawing changed on both sides could not be read ($SMC_REASON); the mode is picked from GitHub's merge state, $MSTATE" ;;
  esac
fi
if [ "$CONFLICTED" = "true" ]; then
  case "$VERDICT" in
    *"VERDICT: REQUEST_CHANGES"*)
      [ "$LAST_PUSH_IDX" -gt "$LAST_VERDICT_IDX" ] && MODE=conflict || MODE=fix;;
    *) MODE=conflict;;
  esac
fi
echo "mode=$MODE" >> "$GITHUB_OUTPUT"

# A draft gets no run in either mode, before the budgets can post a hold
# (step 6b): no fix-mode run (DRE-5801), and no conflict round either
# (DRE-10791), because a person is still writing to the branch.
IS_DRAFT=$(echo "$INFO" | python3 -c "import json,sys; print(str(json.load(sys.stdin).get('isDraft') is True).lower())")
if [ "$IS_DRAFT" = "true" ]; then
  echo "go=false" >> "$GITHUB_OUTPUT"
  echo "no_work=true" >> "$GITHUB_OUTPUT"
  if [ "$MODE" = "fix" ]; then
    echo "PR is a draft — the fix loop waits until it is marked ready for review"
    echo "NO WORK DONE: PR #$PR is a draft, a person's work in progress — the fix loop starts nothing on it and moves no card; marking it ready for review starts the normal review (DRE-5801)." \
      > "${RUNNER_TEMP:-/tmp}/fix-no-work.txt"
    exit 0
  fi
  # Conflict mode: no round spent, no hold, no card write, and the waiting
  # line said once — never once per commit, because a person pushing to a
  # draft makes a commit every few minutes. It stands while the newest
  # Bot-typed not-started note or `🔀 Conflict resolution` round marker is a
  # draft note: a round that really ran, or a stacked or unknown note
  # (DRE-10760) since, posts the line once more. The reconcile conflict
  # sweep asks the same reader before it dispatches a draft at all.
  DRAFT_BASE=${BASE_REF:-its base branch}
  echo "NO WORK DONE: PR #$PR is a draft, a person's work in progress — its conflict round was not started and spends no round; the conflict with $DRAFT_BASE waits until it is marked ready for review (DRE-10791)." \
    > "$TMPD/fix-no-work.txt"
  STANDING=$(python3 -c 'import json, sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import fix_budget, fix_context as fc
comments = fc.flatten_pages(json.load(open(sys.argv[1], encoding="utf-8")))
print(str(fix_budget.draft_conflict_note_standing(comments, lambda c: (c.get("user") or {}).get("type") == "Bot")).lower())' \
    "$TMPD/thread.json")
  if [ "$STANDING" = "true" ]; then
    echo "PR is a draft — the conflict round waits until it is marked ready; the waiting line is already standing, so this run posts nothing (DRE-10791)" \
      | tee -a "$TMPD/fix-no-work.txt"
    exit 0
  fi
  DRAFT_NOTE="⏸️ Conflict round not started: this pull request is a draft, so the conflict with $DRAFT_BASE waits until it is marked ready for review."
  gh pr comment "$PR" --repo ${REPO} \
    --body "$DRAFT_NOTE$NO_CARD_TAIL"
  echo "conflict round not started on #$PR: it is a draft (DRE-10791)"
  exit 0
fi

# A conflict stop that still stands ends the dispatch before checkout (step
# 6c, DRE-10638), the DRE-7506 way: no post, no round, no budget read. Only a
# thread holding a stop at this head is asked, so every other dispatch makes
# no extra read. The base is the base branch's tip read now, never
# baseRefOid, which is the base as of the pull request's last sync; the stop's
# own base is the tip its round fetched. A failed tip read, an answer with no
# sha, or a failed `standing` read stops the step (bash -e).
# The stop is read from ANY Bot-typed author (`standing --any-bot`), never
# filtered to WORKER_LOGIN: like the draft note and the stacked note, the
# stop is posted on GH_TOKEN, the pool-selected identity, so its author is
# whichever of the four pool bots ran the round — the DRE-7506 reading. A
# person's comment that opens with the stop's words is never read as one,
# and costs no tip read.
if [ "$MODE" = "conflict" ]; then
  STOP_HERE=$(jq -r --arg p "✋ conflict-stop @$SHA8" \
    '[(add // [])[] | select(((.user // {}).type == "Bot") and ((.body // "") | startswith($p)))] | length' \
    "$TMPD/thread.json")
  if [ "$STOP_HERE" != "0" ]; then
    python3 .bureau-pipeline/scripts/gh_read_retry.py --out "$TMPD/base-tip.json" \
      gh api "repos/${REPO}/git/ref/heads/${BASE_REF}"
    BASE_SHA=$(python3 -c 'import json, re, sys
sha = ((json.load(open(sys.argv[1], encoding="utf-8")) or {}).get("object") or {}).get("sha")
if not re.fullmatch(r"[0-9a-f]{40}", str(sha or "")):
    sys.exit("the base tip answer carries no object.sha")
print(sha)' \
      "$TMPD/base-tip.json")
    STOP_ANSWER=$(python3 .bureau-pipeline/scripts/conflict_paths.py standing \
      --comments-file "$TMPD/thread.json" --any-bot \
      --head "$HEAD_SHA" --base-sha "$BASE_SHA")
    case "$STOP_ANSWER" in
      no) ;;
      "yes drawings")
        STOP_LINE="NO WORK DONE: PR #$PR's conflict round was not started — a conflict stop stands at $SHA8: both sides changed the same drawing, and only a merge that keeps both sets of drawings resolves it. A new commit on the branch releases it; a new commit on $BASE_REF or an Operator decision does not (DRE-10638)." ;;
      "yes rebuild")
        STOP_LINE="NO WORK DONE: PR #$PR's conflict round was not started — a conflict stop stands at $SHA8 on $BASE_REF at ${BASE_SHA:0:8}: the repo's declared rebuild failed on this merge. A new commit on the branch or on $BASE_REF releases it (DRE-10638)." ;;
      "yes declaration")
        STOP_LINE="NO WORK DONE: PR #$PR's conflict round was not started — a conflict stop stands at $SHA8 on $BASE_REF at ${BASE_SHA:0:8}: the repo's conflict-paths declaration is broken. A new commit on the branch or on $BASE_REF releases it (DRE-10638)." ;;
      *) echo "conflict_paths.py standing answered '$STOP_ANSWER', which is not an answer" >&2; exit 1 ;;
    esac
    if [ "$STOP_ANSWER" != "no" ]; then
      echo "go=false" >> "$GITHUB_OUTPUT"
      echo "no_work=true" >> "$GITHUB_OUTPUT"
      echo "$STOP_LINE" | tee "$TMPD/fix-no-work.txt"
      exit 0
    fi
  fi
fi

# Hand dispatch or machine one, then the budgets (steps 7 and 8;
# DRE-2813).
HAND=false
if [ "$EVENT_NAME" = "workflow_dispatch" ]; then
  HAND=true
  case "$TRIGGERING_ACTOR" in
    github-actions|*'[bot]') HAND=false ;;
  esac
fi
python3 .bureau-pipeline/scripts/fix_budget.py decide \
  --comments-file "$TMPD/thread.json" \
  --worker-login "$WORKER_LOGIN" --mode "$MODE" \
  --hand-dispatch "$HAND" --pr "$PR" \
  --env-out "$TMPD/fix-budget.env" \
  --note-out "$TMPD/fix-no-work-note.md" \
  --summary-out "$TMPD/fix-no-work.txt" \
  --classification-out "$TMPD/fix-classification.txt"
# Sourced: every value is a word or an integer (DRE-2817).
. "$TMPD/fix-budget.env"
# The convergence receipt, never a comment body (DRE-1996).
CLASSIFICATION=$(cat "$TMPD/fix-classification.txt" 2>/dev/null || true)
# Fresh eyes on the last budgeted non-converging round (DRE-2817).
FRESH_EYES=false
if [ "$MODE" = "fix" ] && [ "${NONCONVERGING:-0}" -ge $(( ${STOP:-2} - 1 )) ]; then
  FRESH_EYES=true
fi
{
  echo "number=$PR"; echo "branch=$BRANCH"; echo "card=$CARD"
  echo "attempt=$ATTEMPT"; echo "rearmed=$REARMED"
  echo "stopped_by=$STOPPED_BY"; echo "classification=$CLASSIFICATION"
  echo "fresh_eyes=$FRESH_EYES"; echo "nonconverging=$NONCONVERGING"
  echo "stop=$STOP"; echo "ceiling=$CEILING"
} >> "$GITHUB_OUTPUT"

# A conflict round that would run asks first whether the branch carries
# another open pull request's head (step 8b, DRE-10760). Every conflict
# round reaches this point, whoever dispatched it, and fix mode never does.
# Sourced: STACK and STACK_ON are words and numbers, STACK_DETAIL is reduced
# to a fixed character set and quoted. No answer reads as unknown.
if [ "$MODE" = "conflict" ] && [ "$ACTION" = "run" ]; then
  STACK=""; STACK_ON=""; STACK_DETAIL=""
  rm -f "$TMPD/stack.env"
  python3 .bureau-pipeline/scripts/stacked_prs.py conflict-check \
    --repo "${REPO}" --pr "$PR" --base-ref "$BASE_REF" \
    --head-sha "$HEAD_SHA" --env-out "$TMPD/stack.env" || true
  [ -f "$TMPD/stack.env" ] && . "$TMPD/stack.env"
  case "$STACK" in
    clear) ;;
    stacked) [ -n "$STACK_ON" ] || { STACK=unknown; STACK_DETAIL="the stack check named no pull request"; } ;;
    *) STACK=unknown; STACK_DETAIL=${STACK_DETAIL:-"the stack check wrote no answer"} ;;
  esac
  if [ "$STACK" != "clear" ]; then
    # Neither refusal spends a conflict round, holds, or touches the card:
    # the parent merging is what changes the answer, and the merge gate
    # keeps waking this loop while the pull request stays conflicted.
    echo "go=false" >> "$GITHUB_OUTPUT"
    echo "no_work=true" >> "$GITHUB_OUTPUT"
    if [ "$STACK" = "stacked" ]; then
      PARENTS=$(printf '#%s' "$STACK_ON" | sed 's/,/, #/g')
      FIRST="#${STACK_ON%%,*}"
      case "$STACK_ON" in
        *,*) WHOSE="open pull requests $PARENTS"; ONCE="once $PARENTS merge" ;;
        *) WHOSE="open pull request $PARENTS"; ONCE="once $FIRST merges" ;;
      esac
      ANSWER="stacked:$STACK_ON"
      NOTE="⏸️ Conflict round not started: this branch carries the head of $WHOSE, so merging $BASE_REF into it would leave that work half-merged. It will be resolved $ONCE."
      echo "NO WORK DONE: PR #$PR's conflict round was not started — its branch carries the head of $WHOSE, and merging $BASE_REF into it would leave that work half-merged; it is resolved once the stack below it merges (DRE-10760)." \
        > "$TMPD/fix-no-work.txt"
    else
      ANSWER="unknown"
      NOTE="⏸️ Conflict round not started: could not read whether this branch is stacked on another open pull request ($STACK_DETAIL). The next pass reads again."
      echo "NO WORK DONE: PR #$PR's conflict round was not started — whether its branch is stacked on another open pull request could not be read ($STACK_DETAIL); the next pass reads again (DRE-10760)." \
        > "$TMPD/fix-no-work.txt"
    fi
    # Posted once per head and answer, the DRE-7506 way: the newest
    # Bot-typed note of this kind is standing when its commit line names
    # this head, it gave the same answer, and no person's Operator decision
    # is newer. A draft note (DRE-10791) shares the prefix but is not of this
    # kind and is read past, so a draft stretch never displaces the stacked
    # note's own record at this head.
    STANDING=$(python3 -c 'import json, re, sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import fix_budget, fix_context as fc
comments = fc.flatten_pages(json.load(open(sys.argv[1], encoding="utf-8")))
prefix = fix_budget.CONFLICT_NOT_STARTED
notes = [i for i, c in enumerate(comments) if (c.get("user") or {}).get("type") == "Bot" and fc.first_line(c.get("body")).startswith(prefix) and not fix_budget.is_draft_conflict_note(c.get("body"))]
body = comments[notes[-1]].get("body") or "" if notes else ""
at = re.search(r"^Held at commit ([0-9a-f]{40})\.", body, re.M)
first = fc.first_line(body)
parents = re.search(r"carries the head of open pull requests? ((?:#\d+(?:, )?)+)", first)
answer = "unknown" if first.startswith(prefix + " could not read") else ("stacked:" + ",".join(sorted(re.findall(r"\d+", parents.group(1)), key=int)) if parents else "")
newer = comments[notes[-1] + 1:] if notes else []
print(str(bool(notes) and bool(at) and at.group(1) == sys.argv[2] and answer == sys.argv[3] and not any(fc._is_human(c) and fc.is_decision_body(c.get("body")) for c in newer)).lower())' \
      "$TMPD/thread.json" "$HEAD_SHA" "$ANSWER")
    if [ "$STANDING" = "true" ]; then
      echo "conflict round not started, already said at $SHA8 with the same answer ($ANSWER) — this run posts nothing (DRE-10760)" \
        | tee -a "$TMPD/fix-no-work.txt"
      exit 0
    fi
    gh pr comment "$PR" --repo ${REPO} \
      --body "$NOTE$NO_CARD_TAIL

Held at commit $HEAD_SHA."
    echo "conflict round not started on #$PR at $SHA8: $ANSWER (DRE-10760)"
    exit 0
  fi
fi

if [ "$MODE" = "conflict" ]; then
  # The pull request's OWN base, never the default branch: a stacked pull
  # request's base is another agent branch, and merging main into it put
  # main's own work into the diff (DRE-8503). Unread, the agent reads it.
  MERGE_FROM=${BASE_REF:-"<its base branch: gh pr view $PR --json baseRefName>"}
  # The repo's declared check runs inside the agent's own push (DRE-10810).
  DECLARED_CHECK_RULE="When the repo declares a conflict-round check, your git push runs it first, so push with the Bash tool's timeout: 600000. If the push is refused, the refusal quotes the first failing line: fix the resolution, stage it, and amend the merge commit with git commit --amend --no-edit, never adding a commit on top. If the failure is the runner's rather than the resolution's (a module that is not installed), fix that and push the same commit again. If you cannot make the check pass, push nothing."
  {
    echo "escalation=MODE: merge-conflict resolution ONLY. The critic has not requested changes — do NOT rework the diff. If .bureau-pipeline/conflict-plan.md exists, the merge is already in progress, started for you by the repo's declaration: do NOT run git merge again, and do NOT run git merge --abort, which throws away the merge it built; follow that file, and never resolve a file it names by taking one whole side (git checkout --ours or --theirs, or checking out the base's copy, except a generated lockfile, which is resolved as below). When it says files remain, resolve them, then run python3 .bureau-pipeline/scripts/conflict_paths.py rebuild --base origin/$MERGE_FROM before committing, with the Bash tool's timeout set to 600000: the default of 120 seconds is shorter than a rebuild may take, and rebuild stops the command itself at its 540-second limit and reports why. Otherwise merge the pull request's own base branch into this branch (git fetch origin && git merge origin/$MERGE_FROM), never the default branch unless it is the base, and resolve conflicts preserving BOTH sides' intent (renumber this branch's alembic migration to the base's head + 1 if that is the conflict). A GENERATED lockfile in conflict (package-lock.json, yarn.lock, pnpm-lock.yaml, poetry.lock, Cargo.lock) must NEVER be hand-merged — hand-merging one eats the whole turn budget: take the base branch's copy (git checkout origin/$MERGE_FROM -- <lockfile>) and regenerate it from this branch's manifest with the package manager (e.g. npm install). Then run local checks and push. Commit message: \"merge: resolve conflicts with $MERGE_FROM (round $ATTEMPT)\". The pipeline's guard checks every push in this round before GitHub sees it and refuses any commit that is not a real merge of origin/$MERGE_FROM — an ordinary commit under any message, or a merge on top of one; if it refuses yours, reset to the head this round started from (the refusal names it), redo the resolution as git merge origin/$MERGE_FROM, and push again. Pushing past the guard with git push --no-verify, or any flag or setting that skips git hooks, is forbidden: the commit would land and break a required check that no later commit can clear. ${DECLARED_CHECK_RULE} Nothing else."
  } >> "$GITHUB_OUTPUT"
# The model id is not pinned here (DRE-2316).
elif [ "$FRESH_EYES" = "true" ]; then
  echo "escalation=${RECORD_NOTE:+$RECORD_NOTE }ESCALATION CONTEXT: the last review round did not read as progress — the reviewer re-found something an earlier round already named, reported that an earlier fix came undone, or said nothing about it either way. One more round like that stops this loop. Do NOT assume the previous attempt's approach was right — re-read the card, the spec, the critic's full review history on this PR, and the current diff, then re-derive the correct fix from scratch. If you conclude the critic is wrong or the card itself is flawed, say so in the blocker file named in step 6 below rather than forcing a bad fix." >> "$GITHUB_OUTPUT"
else
  # A proof record admitted at step 1b is told what it may touch (DRE-6571).
  echo "escalation=$RECORD_NOTE" >> "$GITHUB_OUTPUT"
fi

if [ "$ACTION" = "run" ]; then
  echo "go=true" >> "$GITHUB_OUTPUT"
  exit 0
fi

# Nothing to do: no_work becomes the run's notice (DRE-2813).
echo "go=false" >> "$GITHUB_OUTPUT"
echo "no_work=true" >> "$GITHUB_OUTPUT"

if [ "$ACTION" = "noop" ]; then
  # An answer is standing and the sweep owns the restart: no hold.
  if [ -s "$TMPD/fix-no-work-note.md" ]; then
    [ -n "$NO_CARD_LINE" ] && printf '\n\n%s\n' "$NO_CARD_LINE" >> "$TMPD/fix-no-work-note.md"
    gh pr comment "$PR" --repo ${REPO} \
      --body-file "$TMPD/fix-no-work-note.md"
  fi
  exit 0
fi

# ACTION=hold, posted once per hold (DRE-7506). The newest hold of this
# kind is standing when GitHub types its author a Bot, whichever pool bot
# GH_TOKEN selected, its commit line names this head, and no person's
# Operator decision is newer. A hold that carries no commit reads as
# released. Each kind is matched by its own words, never by the other's.
if [ "$MODE" = "conflict" ] && [ "$STOPPED_BY" = "refused" ]; then
  HOLD_WORDS="Conflict rounds refused"
elif [ "$MODE" = "conflict" ]; then
  HOLD_WORDS="Conflict-resolution budget exhausted"
else
  HOLD_WORDS="Fix budget exhausted"
fi
STANDING=$(python3 -c 'import json, re, sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import fix_context as fc
comments = fc.flatten_pages(json.load(open(sys.argv[1], encoding="utf-8")))
prefix = fc.BLOCKER_PREFIX + " " + sys.argv[2]
holds = [i for i, c in enumerate(comments) if (c.get("user") or {}).get("type") == "Bot" and fc.first_line(c.get("body")).startswith(prefix)]
at = re.search(r"^Held at commit ([0-9a-f]{40})\.", comments[holds[-1]].get("body") or "", re.M) if holds else None
newer = comments[holds[-1] + 1:] if holds else []
print(str(bool(at) and at.group(1) == sys.argv[3] and not any(fc._is_human(c) and fc.is_decision_body(c.get("body")) for c in newer)).lower())' \
  "$TMPD/thread.json" "$HOLD_WORDS" "$HEAD_SHA")
if [ "$STANDING" = "true" ]; then
  echo "hold already standing: the $HOLD_WORDS hold on #$PR was posted at $SHA8 and no Operator decision is newer — this run posts nothing (DRE-7506)" \
    | tee -a "$TMPD/fix-no-work.txt"
  exit 0
fi
# Its sentences are pinned to fix_context (DRE-2409, DRE-2548, DRE-3451,
# DRE-2813); the commit line after them is what the check above reads.
# Each body spells the release paragraph out in full, never through a
# shell variable: the tests that pin those sentences read the body text
# itself, so a variable would hide them.
if [ "$MODE" = "conflict" ] && [ "$STOPPED_BY" = "refused" ]; then
  # Two rounds the pre-push hook refused (DRE-10750): a non-merge, or a
  # result that fails the repo's declared check (DRE-10810). No round was
  # spent, so the hold names the refusals, never five rounds.
  gh pr comment "$PR" --repo ${REPO} \
    --body "🛑 Conflict rounds refused ($REFUSED rounds) — $REFUSED conflict-resolution rounds on this branch were refused before anything was pushed, and each round's ⛔ line names the commit and why: either not a real merge with its base, or a result that fails the repo's declared check; holding for a human decision.

To release this PR, comment here with a first line that starts with the words Operator decision, for example: **Operator decision** — <your answer here>. Any casing works and your answer can continue on that line. What happens next: your comment starts the fix loop on its own, normally within a minute. If that run never arrives, the pipeline sweep picks your answer up on its next pass, normally within about 15 minutes. You do not need to run anything by hand. If your wording is not recognised as a decision the run skips instead of starting the loop, and the pipeline posts a note here telling you how to re-post it. A skip means the wording was not recognised, never that your answer was rejected. Dispatching the fix workflow by hand is not a second way out: with the budget spent it cannot add an attempt, and while your answer is standing it deliberately does nothing rather than post over it.$NO_CARD_TAIL

Held at commit $HEAD_SHA."
elif [ "$MODE" = "conflict" ]; then
  gh pr comment "$PR" --repo ${REPO} \
    --body "🛑 Conflict-resolution budget exhausted ($ATTEMPTS rounds) — main keeps moving under this branch; holding for a human decision.

To release this PR, comment here with a first line that starts with the words Operator decision, for example: **Operator decision** — <your answer here>. Any casing works and your answer can continue on that line. What happens next: your comment starts the fix loop on its own, normally within a minute. If that run never arrives, the pipeline sweep picks your answer up on its next pass, normally within about 15 minutes. You do not need to run anything by hand. If your wording is not recognised as a decision the run skips instead of starting the loop, and the pipeline posts a note here telling you how to re-post it. A skip means the wording was not recognised, never that your answer was rejected. Dispatching the fix workflow by hand is not a second way out: with the budget spent it cannot add an attempt, and while your answer is standing it deliberately does nothing rather than post over it.$NO_CARD_TAIL

Held at commit $HEAD_SHA."
else
  # Which stop this was (DRE-2817); WHY and CLASSIFICATION are
  # quote-safe (DRE-1996).
  if [ "$STOPPED_BY" = "ceiling" ]; then
    WHY="it reached the hard ceiling of $CEILING fix attempts. That is the runaway backstop, not a judgement that the loop stopped making progress — it kept finding new work and never finished"
  elif [ "$STOPPED_BY" = "silence" ]; then
    WHY="$NONCONVERGING reviews in a row did not say whether they found new ground or repeated themselves, so none of them could be read as progress and the loop stopped rather than run on blind. The reviewer may have found something new each time — the record cannot show it"
  else
    WHY="$NONCONVERGING review rounds in a row made no progress (the stop budget is $STOP). A round that finds something new, leaves the earlier fixes working and stays in scope does not spend that budget"
  fi
  gh pr comment "$PR" --repo ${REPO} \
    --body "🛑 Fix budget exhausted — $WHY. Holding for a human decision.

$CLASSIFICATION

To release this PR, comment here with a first line that starts with the words Operator decision, for example: **Operator decision** — <your answer here>. Any casing works and your answer can continue on that line. What happens next: your comment starts the fix loop on its own, normally within a minute. If that run never arrives, the pipeline sweep picks your answer up on its next pass, normally within about 15 minutes. You do not need to run anything by hand. If your wording is not recognised as a decision the run skips instead of starting the loop, and the pipeline posts a note here telling you how to re-post it. A skip means the wording was not recognised, never that your answer was rejected. Dispatching the fix workflow by hand is not a second way out: with the budget spent it cannot add an attempt, and while your answer is standing it deliberately does nothing rather than post over it.$NO_CARD_TAIL

Held at commit $HEAD_SHA."
fi
echo "held=true" >> "$GITHUB_OUTPUT"
