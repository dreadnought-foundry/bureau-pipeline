#!/usr/bin/env bash
set -e
# What this script does
#
# The `Report` step of agent-fix.yml runs this file once the fix agent
# has finished. It says on the pull request what the round did, or why
# it did nothing, and moves the card when a person has to step in. It
# posts nothing it cannot prove belongs to this run.
#
# 1. It proves the critic verdict the run worked from is this run's:
#    `fix_handoff.py check` reads the handoff the job opened, keyed to
#    (repo, PR, head). When that fails the script prints an error, posts
#    nothing and exits 1. `fix_handoff.py attribution` then gives the
#    one line every comment it posts ends with, naming the card and the
#    pull request the comment answers. One exception (DRE-9862): when the
#    Resolve step left a `fix-no-card:` line in fix-no-card.txt — an
#    onboarding pull request, which in practice names no card — that line
#    rides the attribution line, so every comment ends with it, after this
#    one. With no card, `park_for_human` has nothing to park, and that
#    comment on the pull request is the stop's only report.
# 2. It handles a pull request that merged while the run was working.
#    `stranded_fix.py local-compare` lists the local commits the base
#    does not hold, and `stranded_fix.py route` decides whether any work
#    is stranded and whether the push reached the branch. When work is
#    stranded it hands the card to `failure_tally.py file`, which files it,
#    or adds a count to the card already filed for that branch in the last
#    30 days in any state, or does nothing when that card already names the
#    same newest commit. It posts nothing on the merged pull request and
#    exits 0.
# 3. It reads the agent's three handoff files through `fix_handoff.py
#    read`: the refutation, the blocker and the conflict agent's no-push
#    reason. Exit 4 means the file is not this run's, and the script
#    refuses.
# 4. It reads the answer format from `fix_context.py --answer-format`.
#    Every comment that holds the pull request quotes it.
# 4a. It reads what the run left behind before any handoff file is read as
#    an exit: the runner's own head (`git rev-parse HEAD` in the checkout)
#    beside the pull request's live head. When the runner holds a commit
#    beyond PRE_SHA, one of three routes takes the round and exits 0:
#    - Delivered: the pull request's head is the runner's. It posts
#      `fix-attempt-landed` as in 5, plus one line after the trailer when
#      RESCUE_PUSHED says the `Push rescue` step made the push, quoting the
#      first line of the agent's blocker when it left one.
#    - Committed, not pushed: the head is still PRE_SHA. `fix_dead_run.py
#      committed-not-pushed` counts the worker-bot markers for this head.
#      Under the cap it hands RESCUE_PATCH's artifact to the follow-up with
#      `deliver_rescue.py handoff` (on DISPATCH_TOKEN, as GH_DISPATCH_TOKEN),
#      unless there is no patch, posts ONE marker composed by `fix_budget.py
#      committed-not-pushed` and opening `fix-run-committed-not-pushed`, and
#      a plain card note. It parks nobody and spends no fix attempt. At the
#      cap it posts `fix-attempt-disputed` opening "finished its fix and
#      GitHub refused the push again", notes the card and parks it.
#    - Overtaken: the head is neither. One quiet line, nothing else.
#    No checkout to read, or no commit, takes the routes below unchanged.
#    Read before all three, in conflict mode only: Refused (DRE-10750). The
#    pre-push guard left conflict-push-refused.json in RUNNER_TEMP — it
#    holds only the round's latest word, since an allowed push removes it —
#    and the refused commit it names is not part of the pull request's head,
#    which may be PRE_SHA or a merge this round pushed before the refusal.
#    It posts one line, composed by
#    `conflict_push_guard.py line` and opening `⛔ Conflict round N
#    refused:`, naming the refused commit and the rule it broke, and exits 0.
#    The line is no round marker and no push marker, it hands nothing to
#    `deliver_rescue.py` and it parks nobody; `fix_budget.decide` counts it
#    on its own and holds the conflict loop at two.
#    Read after Delivered and before the other two, in both modes:
#    Conflict-refused (DRE-10641). RESCUE_CONFLICT_REFUSED holds the line
#    `conflict_paths.py guard` refused the rescue's push with: the run's merge
#    kept one whole side of a declared file, and nothing was pushed or saved.
#    It posts one comment opening `🔀 Conflict resolution round N refused by
#    the declared-file guard` (conflict mode) or `🔧 Fix attempt N refused by
#    the declared-file guard` (fix mode), the mode's own attempt marker, so
#    the round is counted. It quotes the guard's line, says the work must not
#    be pushed by hand, and names no credential and no artifact. With a card,
#    one plain card note says the same. No `deliver_rescue.py`, no
#    `fix_budget.py committed-not-pushed`, no park; exits 0.
#    Guard-failed (DRE-10641), read right after it. RESCUE_GUARD_FAILED holds
#    the last line a `conflict_paths.py guard` that exited non-zero WITHOUT a
#    `guard refused` line wrote: it died before judging the merge, and the
#    rescue pushed nothing but kept the work as a patch (RESCUE_PATCH, the
#    artifact the comment names). One comment opening `🔀 Conflict resolution round
#    N stopped: the declared-file guard failed` (conflict mode) or `🔧 Fix
#    attempt N stopped: the declared-file guard failed` (fix mode), the mode's
#    own attempt marker, quoting that line and saying the guard could not
#    judge the merge — never that it kept one whole side. With a card, one
#    plain card note. No delivery, no committed-not-pushed marker, no park.
# 4b. In fix mode, a round that wrote a refutation or a blocker, or left
#    the head where it started, is classified first by `fix_exit.py
#    classify`, over the thread as it stands now. A critic APPROVE at the
#    current head newer than the verdict the run was sent with, or the
#    fixer's own "Nothing to fix" with no blocking finding open at the
#    head, posts one quiet line on the PR and exits 0: no card comment,
#    no `needs-human`, no lane move, no re-review. Anything else, an
#    unreadable thread included, routes below exactly as before.
# 5. It routes the round. The first of these that holds takes it:
#    - Refutation: the agent answered the finding with evidence. The
#      first one on this head posts `fix-finding-refuted`, then
#      dispatches the critic once more on DISPATCH_TOKEN (pr-review.yml
#      in this repo, qa-review.yml elsewhere). While a review is waiting
#      or running it only posts the evidence, under `refutation-waits`
#      and without the key that spends the second look; the next round or
#      the sweep takes it (DRE-14286). If the dispatch fails, it
#      posts `fix-attempt-disputed` naming `actions: write` and the stub
#      that grants it, deletes the `fix-finding-refuted` comment by the id
#      its post printed (a refused delete is a warning), and parks the
#      card. A second one on the same head, the hold's included, posts
#      `fix-attempt-disputed` with both quoted and parks the card.
#    - Design question: the agent stopped on a critic verdict, stored in
#      `.bureau-pipeline/critic-verdict.md`, that is a REQUEST_CHANGES
#      carrying the `🎨 design-question:` block with its three lines in
#      order. `park_for_question` reads `design_answer.py state` for the
#      part and path the block names. On `none` or `unknown` it posts the
#      question on the card (the block's first line, then the three lines
#      `console_escalation.render` writes) and moves the card to Green
#      Light; on `asked` it only moves it; on `answered` it parks nothing and
#      runs `design_answer.py handback`. Each says so in one line on the PR.
#      `handed-back` is a broken loop and takes the blocker route below.
#    - Blocker: the agent stopped and pushed nothing. `fix_exit.py cause`
#      reads the thread and the head's check runs for the one cause, and
#      it posts `fix-attempt-disputed` with the answer format and that
#      cause, then parks with the same cause opening the card receipt.
#    - The head did not move: `fix_dead_run.py decide` reads every page
#      of the thread and answers retry (an outage), retry-turns (out of
#      turns, retried once), hold-turns, hold, retry-runner-lost (the
#      machine was taken away, retried once per head), hold-runner-lost,
#      or anything else, which is no progress. A lost machine needs all
#      three facts: no result record (`fix_dead_run.py has-record`), an
#      agent step that ended `failure` or `cancelled` (AGENT_STEP_OUTCOME),
#      and the job's annotations naming it. Only that run reads them: this
#      attempt's jobs on DISPATCH_TOKEN, the one whose `runner_name` is
#      RUNNER_NAME, then its check run's annotations on GH_TOKEN. A read
#      that fails is not a lost machine. The no-progress body comes from
#      `fix_budget.py no-push`. Every answer but the three retries parks
#      the card.
#    - The head moved: it posts `fix-attempt-landed`, worded as a fix
#      attempt or, in conflict mode, a conflict resolution round. In fix
#      mode the round's convergence classification from
#      `fix_convergence.py` is appended.
#    Every receipt is composed by `pipeline_act.py receipt`, its body piped
#    in on `--body-file=-`, and falls back to the bare body with `|| printf`
#    when composition fails.
# 6. Parking means the `needs-human` label and a move to Triage through
#    `linear_ops.py advance`, falling back to `state --park`. Each park
#    also posts a plain-English note on the card. A draft's card is never
#    parked: `park_for_human` reads the PR's `isDraft` first and leaves the
#    card where it is when it is `true`. A note that asks a person offers
#    the start lane to try again or Queued to drop the card. Queued is
#    `lane_contract.QUEUE_LANE`, read once through `python3 -c` like every
#    other pipeline constant a step shell reads: the lane `Queued` replaces
#    until the planning exit moves (DRE-6742), then `Queued` (DRE-6745).
#    The start lane is `lane_contract.START_LANE`, and the Triage park's
#    from-list reads `lane_contract.START_LANES` beside In Review, both
#    read the same way (DRE-7111). The one park that is not this one is the
#    design question's, in Green Light with no hold and no label (DRE-8735).
#
# Inputs, all from the step's `env:`:
#   GH_TOKEN         the worker App's token: every PR read and comment
#   LINEAR_API_KEY   Linear's key, read by linear_ops.py
#   CARD             the card's identifier; empty skips every card write
#   PRE_SHA          the PR head the run started from, the handoff's key
#                    and the "did the head move" baseline
#   DISPATCH_TOKEN   the workflow's own github.token, used only for the
#                    re-review dispatch
#   CLASSIFICATION   the round's convergence classification, composed by
#                    fix_convergence.py
#   REPO             the repository, owner/name
#   PR               the pull request number
#   ATTEMPT          this round's attempt number
#   MODE             `fix` or `conflict`
#   EXEC_FILE        the agent's execution record (default: the runner's
#                    claude-execution-output.json)
#   AGENT_STEP_OUTCOME  how the agent step ended (`steps.claude.outcome`):
#                    with no record, `failure` or `cancelled` is one of the
#                    three facts of a lost machine
#   RUN_URL          this run's URL, named in the dead-run and no-push
#                    bodies
#   RUN_ID           this run's id, the run the delivery follow-up downloads
#                    the artifact from
#   RESCUE_LOCAL_WORK  the Push rescue step's `local_work`: commits GitHub
#                    does not have
#   RESCUE_PUSHED    `true` when the Push rescue step made the push
#   RESCUE_PATCH     the patch it wrote when GitHub refused, empty when none
#   RESCUE_ARTIFACT  the artifact that patch is uploaded as,
#                    rescue-<CARD>.patch
#   RESCUE_PUSH_STATUS  GitHub's HTTP status on the refused push
#   RESCUE_ERROR     GitHub's words on it, one line
#   RESCUE_TARGET_BRANCH  the pull request's branch the patch belongs on
#   RESCUE_CONFLICT_REFUSED  the declared-file guard's first refusal line
#                    when it refused the rescue's push, empty otherwise
#   RESCUE_GUARD_FAILED  the last line the declared-file guard wrote when it
#                    exited non-zero with no refusal line, empty otherwise
# RUNNER_TEMP, which the runner sets, holds the handoff. GITHUB_RUN_ATTEMPT
# and RUNNER_NAME, which it also sets, find this job among the attempt's jobs.
#
# Incident history
#
# One note per rule, in the date order git history gives for when it
# reached this block. Where a later card changed a rule, its note states
# the rule as it holds now and names every card that shaped it.
#
# 2026-06-28, DeltaSolv PR #64/#74. Only a new commit re-runs CI and the
#   critic. A dispute or a fix that pushed nothing leaves the latest
#   verdict at REQUEST_CHANGES, the critic never re-fires and the merge
#   gate holds for good: a ~20h stall that ended in a hand merge. So a
#   round with no forward progress goes to a person, never to a "review
#   re-running" receipt.
# 2026-07-10, DRE-1995. Every marker the script counts is read only when
#   the worker bot wrote it. Anyone can comment a marker, and a planted
#   one would burn a re-review or park a healthy PR.
# 2026-07-11, DRE-2018, DRE-4139. A model death is not a failed fix. The
#   2026-07-10 DeltaSolv token outage read as agent failures in the CEO's
#   queue. `fix_dead_run.py` answers retry for an outage (a marker the
#   reconcile sweep re-dispatches on, with no park and no attempt spent)
#   and hold after the cap. The cap counts consecutive worker-bot deaths
#   since the last push, so a recovered outage does not pre-exhaust it
#   (DRE-2018). It reads every page of the thread: unpaginated, the read
#   saw GitHub's oldest 30 comments, and on a long PR a dead loop kept
#   being retried (DRE-4139, 2026-09-17).
# 2026-08-12, DRE-2409, DRE-2199, DRE-2399, DRE-3951. Every comment that
#   holds the PR quotes the answer format from its one source,
#   `fix_context.py`, or the operator writes a sentence the loop never
#   sees: portico #132 (DRE-2199) and agent-bureau #2034 (DRE-2399) each
#   needed a hand dispatch (DRE-2409). Since 2026-09-15 every comment
#   also ends with the attribution line, after the format and after the
#   act's trailer, so the body the registry froze is untouched (DRE-3951).
#   Since DRE-9862 a card-less onboarding round's comment ends with the
#   `fix-no-card:` line instead, one line after the attribution line.
# 2026-08-25, DRE-2312. Running out of turns is not an outage. It used to
#   post the outage line, which sent the operator to the credential chain
#   for a run that never had a service problem. It now says so and
#   retries once. A second exhaustion holds and names the remedy: split
#   the fix or raise the budget, not a third run into the same wall.
# 2026-08-26, DRE-2722, DRE-2776. A card this script parks goes to
#   Triage with `needs-human`. DRE-2722 split the one "needs you" lane
#   in two: Green Light approves plans, and Triage holds what went wrong
#   (DRE-2723). DRE-2776 (2026-08-27) then moved the engineer's
#   escalate-by-exception question to Green Light, so the reason is the
#   state of the card, not what the lane is for. Everything parked here is
#   a card whose pipeline went wrong. A card waiting on a judgement goes to
#   Green Light. Both stop the loop (reconcile's PARKED_STATES).
# 2026-08-29, DRE-2813, DRE-2817. The round's classification rides the
#   push marker rather than a comment of its own (DRE-2817, 2026-09-08). A
#   further worker-bot comment would outrank a standing operator decision
#   (DRE-2813). The budget counts on "🔧 Fix attempt" and the
#   fix-vs-conflict read-back keys on "pushed — CI and critic review
#   re-running", and both still open the body. The classification is a
#   fixed vocabulary and integers, never thread text.
# 2026-09-01, DRE-2826. Every receipt goes through the one writer,
#   `pipeline_act.py receipt`, which returns the body byte for byte and
#   appends the act's trailer. The two push wordings are one act,
#   fix-attempt-landed. `|| printf` keeps the comment when composition
#   fails: a lost trailer is a missing machine-readable line, while a lost
#   comment is a disputed fix nobody is told about.
# 2026-09-04, DRE-3084, DRE-2696, DRE-2056, DRE-1254. The fixer may answer
#   the critic instead of obeying it. Its evidence is often what the
#   critic cannot read, such as the live card, since the critic holds no
#   Linear key on purpose (DRE-2696). Before this, the verdict stood, the
#   card went to Triage and a person re-ran the review by hand: three PRs
#   on 2026-09-03. A refutation is read before the blocker. It earns one
#   re-review per head, and the receipt is the counter: `refuted-finding
#   @<sha8>`, the key qa-review.yml reads back. The receipt is posted
#   before the dispatch, because the re-review reads it off the thread.
#   The dispatch targets pr-review.yml in this repo, where qa-review.yml
#   is workflow_call-only and a dispatch 422s (DRE-2056). It rides the
#   workflow's own token, because the App token holds no Actions
#   permission (DRE-1254). A stub without `actions: write` 403s, and the
#   card is parked rather than promised a re-review that will not run.
#   Since DRE-3576 (2026-10-25) the PR is not left promising it either:
#   on agent-bureau PR #2433 (2026-09-10) the receipt still said
#   `state: dispatched` after the 403, and the console read it as a
#   recovery in flight. A refused dispatch posts `fix-attempt-disputed`
#   first and then deletes the receipt, so the thread is never without
#   one. The hold keeps `refuted-finding @<sha8>`, so the review a person
#   starts is the commit's one re-review and reads the evidence.
# 2026-09-15, DRE-3951, DRE-3484. The handoff is keyed to (repo, PR,
#   head). The agent used to write fixed paths under /tmp, which any
#   earlier run could leave behind. What cannot be proved to be this
#   run's is refused, because a comment on the wrong pull request is
#   worse than no comment. Every value the step hands the script rides
#   `env:`, and the block carried no Actions expression. That was to stay
#   under the expression ceiling: GitHub compiles a block holding one
#   expression into a single format() call capped at 21,000 characters,
#   and this block had passed 18,000 (DRE-3484). That reason is history
#   now that the block is this file, where Actions substitutes nothing.
# 2026-09-21, DRE-4486, DRE-4183, DRE-4460. A PR that merged while the run
#   worked it gets nothing on the PR and a card for any stranded work.
#   portico #611 took its fix nine minutes after the merge (DRE-4183),
#   nobody knew until an audit six weeks later, and the bug was refiled as
#   DRE-4460. The commits are read from the local clone, because the push
#   may have been refused (the work exists only here) or may have
#   recreated a deleted branch. `--pushed` says which. A card, not a
#   comment: the CEO's answer of 2026-09-21. `find-open` makes it one card
#   per branch.
# 2026-09-25, DRE-4849. The conflict agent may leave a reason for ending
#   without a push. It is read with the other two handoff files, so a
#   foreign one refuses before anything is posted, and quoted only on the
#   no-progress escalation. `fix_budget.no_push_body` owns the wording,
#   and the reason travels by file so none of it meets the shell.
# 2026-10-02, DRE-5225. The block moved here from the step's `run:`,
#   verbatim, with `step_shell.py move`.
# 2026-10-04, DRE-5801. A draft's card is never parked. Five hand-built
#   drafts drew REQUEST_CHANGES, the fix agent disputed each finding, and
#   each card went to Triage with `needs-human` and had to be moved back to
#   Hand-work by hand. The critic now skips drafts and the Resolve step
#   refuses fix mode on one; this is the last line, for a conflict round on
#   a draft and for a PR put back to draft while the run worked it. An
#   unreadable flag parks as before.
# 2026-10-07, DRE-6018, DRE-5654, DRE-5969. Only a real disagreement with
#   an open blocking finding at the current head reaches a person. On
#   2026-10-06 two fix runs with nothing left to fix were parked as
#   disputes: portico #931's fixer wrote "Nothing to fix" while the critic
#   approved around it (DRE-5654), and agent-bureau #3274's crossed a newer
#   APPROVE and a Verifier PASS (DRE-5969), where the label then stopped
#   the medic retrying its CI. The quiet line carries "pushed no new
#   commit" and the head, so the convergence halt still bounds a loop of
#   them. A conflict round is never classified: an APPROVE says nothing
#   about a merge conflict.
# 2026-10-07, DRE-5745, DRE-5659. A blocked attempt names one cause, on
#   the PR and on the card. On portico #883 (2026-10-02) the critic had
#   approved the head and the only red check was a CI time limit, yet the
#   card got a fixed disagreement template while the PR comment had the
#   real reason. `fix_exit.py cause` gives
#   the sentence; the PR carries it after the act's trailer, so the body
#   the registry froze is untouched, and the card receipt opens with it.
# 2026-10-08, DRE-6351, DRE-4883, DRE-3898, DRE-6350, DRE-6352. A
#   committed fix is never an escalation and never lost. The DRE-4883 run
#   ended on a blocker written after its push answered 401 and was parked as
#   blocked. The DRE-3898 run left no file and was parked as pushing no new
#   commit. Both had a commit, and both parks were final, because the sweep
#   reads a park as the end of the loop. So the runner's head is read before
#   the files. The marker is not a `RETRY_MARKERS` tag, because the sweep
#   would re-dispatch a fresh agent while the delivery replays the patch.
#   DRE-6352's sweep reads it after 30 minutes instead and restarts the loop
#   once per head; the marker says so rather than asking for a hand restart.
#   The overtaken line says only that the branch differs from the run's
#   commit, never who moved it: the run's own earlier push looks the same.
# 2026-10-10, DRE-6571. A proof record red on a check gets one fix run, told
#   the record is not its file; the Resolve step names the record in
#   proof-record-fix.txt. A pushed commit that changes that file anyway
#   carries one `proof-record-changed:` line after the trailer, so the
#   critic's next review reads it. A run told no record says nothing of one.
#
# 2026-12-08, DRE-9862. The onboarding run's own pull request,
#   bot/onboard-<slug>, gets the fix agent. Its card would come off the
#   pull request's description, but no onboarding description has named
#   one, so the run normally goes with no card, and the Resolve step writes
#   one `fix-no-card:` line to fix-no-card.txt. It rides the answers line,
#   so every comment here ends with it — a blocker's, a dispute's, a hold's
#   as well as a push's — because a card-less stop parks nothing on the
#   board and the pull request is where a person learns of it.
#
# 2026-10-09, DRE-6572, DRE-6556. A machine taken away is not a failed fix.
#   Twelve minutes into run 38025638252 AWS reclaimed the Spot machine. The
#   agent step ended `failure` with no result file, and the Report read "no
#   result" as "ran and changed nothing": "pushed no new commit … Escalating
#   to a human", and DRE-6556 went to Triage. A second fix run on the same
#   commit said no person was needed fifteen minutes later. Now no record,
#   an unfinished agent step and the job's own words retry once per head
#   with a `fix-run-runner-lost` marker, which the sweep re-dispatches on
#   after ten minutes, so RunsOn's own retry gets there first. Short of all
#   three facts the run escalates as before, and the log says which fact was
#   missing. Neither new line says "pushed no new commit", which the
#   convergence halt counts.
#
# 2026-11-02, DRE-8779. Every receipt body is piped to `pipeline_act.py
#   receipt --body-file=-`, never passed as `--body "$VAR"`. Linux refuses
#   any single argument over 128 KiB with "Argument list too long" (exit
#   126), so a long hold body made the receipt call fail and the
#   `|| printf` fallback posted it without the act trailer the sweep and
#   qa-review.yml read back. DRE-8758 hit the same limit on a plan note.
# 2026-11-02, DRE-8635. `find-open` saw only an OPEN card, so a stranded-fix
#   card a person canceled was filed again on the next sweep: DRE-4828,
#   DRE-4831 and DRE-4861 were one branch filed three times.
#   `failure_tally.py file` replaced the `find-open` and `oneoff` pair, with
#   `<branch>@<sha8>` from `stranded_fix.py route` as the occurrence.
# 2026-12-14, DRE-10750. A conflict round's refused commit is never
#   delivered. DeltaSolv PR #303's round 3 pushed `8df0b8a2` under a merge
#   message with one parent, and `TDD commit discipline`, which no added
#   commit clears, went red for good. The pre-push hook now refuses such a
#   commit, `Push rescue` asks the same question and pushes nothing, and
#   this script's refused route says so in one line before the committed
#   route could hand the commit to the delivery follow-up.
# 2026-12-21, DRE-10641. A merge that kept one whole side of a declared file
#   (DeltaSolv PR #193 and #194) is refused by `conflict_paths.py guard` in
#   the pre-push hook and again in `Push rescue`, which then pushes and saves
#   nothing. Without a route of its own the committed route would have called
#   it a push GitHub refused and handed nothing to the delivery. It is now
#   read ahead of that route off RESCUE_CONFLICT_REFUSED, and spends the
#   mode's attempt.

# 2026-11-02, DRE-8735, DRE-8722, DRE-2776. The critic's design question is a
#   decision, not a broken card. Its REQUEST_CHANGES carries the
#   `🎨 design-question:` block, the fix agent writes it to its blocker file,
#   and this script parked it in Triage under `fix-dispute`, the failure
#   DRE-2776 removed for the engineer's question. It now goes to Green Light,
#   asked once per part: `design_answer.py state` says whether the card
#   already holds it, and an answer the CEO has given goes back to the critic
#   through `design_answer.py handback` rather than being asked again. The
#   question is posted before the move, because a card in his queue with
#   nothing to answer is a silent park. Asked again after its hand-back, it is
#   a loop that went wrong and parks in Triage as before. The PR line says
#   "pushed nothing", never "pushed no new commit", which the convergence
#   halt counts: Green Light stops the loop by itself.

# Every read and comment belongs to this (repo, PR, head) or nothing posts (DRE-3951).
handoff() { CMD=$1; shift; python3 .bureau-pipeline/scripts/fix_handoff.py \
  "$CMD" --base "$RUNNER_TEMP" --repo "$REPO" --pr "$PR" --sha "$PRE_SHA" "$@"; }
refuse() { echo "::error::$1 — posting nothing on $REPO#$PR (DRE-3951)"; exit 1; }
handoff check || refuse "the critic verdict is not this run's"
# The one-line trailer every comment below carries: what it answers.
ANSWERS=$(handoff attribution --card "$CARD")
# An onboarding pull request whose description names no card goes card-less
# (DRE-9862): the Resolve step's one line rides the trailer, so it ends every
# comment below, a stop's as well as a push's — with no card, this pull
# request is the only place the loop reports.
NO_CARD=$(head -1 "$RUNNER_TEMP/fix-no-card.txt" 2>/dev/null || true)
case "$NO_CARD" in
  fix-no-card:*) ANSWERS="$ANSWERS

$NO_CARD" ;;
esac

# Merged while this run worked it: a card for stranded work, nothing on the PR (DRE-4486).
PRSTATE=$(gh pr view "$PR" --repo "$REPO" --json state --jq .state 2>/dev/null || true)
if [ "$PRSTATE" = "MERGED" ]; then
  BASEREF=$(gh pr view "$PR" --repo "$REPO" --json baseRefName --jq .baseRefName 2>/dev/null || true)
  BRANCHREF=$(gh pr view "$PR" --repo "$REPO" --json headRefName --jq .headRefName 2>/dev/null || true)
  git fetch origin "$BASEREF" --quiet 2>/dev/null || true
  python3 .bureau-pipeline/scripts/stranded_fix.py local-compare \
    --base "origin/$BASEREF" --out /tmp/stranded-compare.json || true
  LANDED=no
  if git fetch origin "$BRANCHREF" --quiet 2>/dev/null \
     && [ "$(git rev-parse HEAD)" = "$(git rev-parse FETCH_HEAD)" ]; then
    LANDED=yes
  fi
  SLUG=$(python3 .bureau-pipeline/scripts/stranded_fix.py slug --repo "$REPO" || true)
  if [ -n "$SLUG" ] && python3 .bureau-pipeline/scripts/stranded_fix.py route \
       --repo "$REPO" --pr "$PR" \
       --compare-file /tmp/stranded-compare.json \
       --card "$CARD" --pushed "$LANDED" \
       --out-title /tmp/stranded-title.txt \
       --out-body /tmp/stranded-body.md \
       --out-occurrence /tmp/stranded-occurrence.txt; then
    TITLE=$(cat /tmp/stranded-title.txt)
    python3 .bureau-pipeline/scripts/failure_tally.py file --title "$TITLE" \
      --body-file /tmp/stranded-body.md --occurrence "$(cat /tmp/stranded-occurrence.txt)" \
      --repo "$SLUG" --label "repo:$SLUG" --label agent:engineer \
      || echo "::error::could not file or count the stranded-fix card for $REPO#$PR — the commits are named in this run's log above"
  else
    echo "::warning::PR #$PR merged during this fix run and nothing provable is stranded on ${BRANCHREF:-its branch} — filing no card"
  fi
  echo "PR #$PR merged while this fix run was working it — reporting nothing on it (DRE-4486)"
  exit 0
fi
REFUTED_RC=0; REFUTATION=$(handoff read --kind refutation) || REFUTED_RC=$?
if [ "$REFUTED_RC" -eq 4 ]; then refuse "the refutation is not this run's"; fi
BLOCKED_RC=0; BLOCKER=$(handoff read --kind blocker) || BLOCKED_RC=$?
if [ "$BLOCKED_RC" -eq 4 ]; then refuse "the blocker is not this run's"; fi
# The conflict agent's no-push reason, read with the other two (DRE-4849).
REASON_RC=0; REASON=$(handoff read --kind reason) || REASON_RC=$?
if [ "$REASON_RC" -eq 4 ]; then refuse "the no-push reason is not this run's"; fi

# The answer format, from its one source (DRE-2409).
FORMAT=$(python3 .bureau-pipeline/scripts/fix_context.py --answer-format)
# The lane a person drops the card in, from its one source (DRE-6745).
QUEUE_LANE=$(python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import lane_contract; print(lane_contract.QUEUE_LANE)')
# The start lanes a card may sit in once its build started, and the one a
# person's retry writes, read the same way (DRE-7111).
START_LANES=$(python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import lane_contract; print(",".join(lane_contract.START_LANES))')
START_LANE=$(python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import lane_contract; print(lane_contract.START_LANE)')

# Broken card: Triage plus needs-human. A judgement call is Green Light (DRE-2722, DRE-2776).
# Never a draft's card (DRE-5801): read live, at the park, since it can go back to draft mid-run.
park_for_human() {
  # No card, no board to park on: the comment already posted, which ends with
  # the fix-no-card line on an onboarding pull request, is the escalation.
  if [ -z "$CARD" ]; then
    echo "no card to park — the comment on PR #$PR is this stop's only report"
    return 0
  fi
  if [ "$(gh pr view "$PR" --repo "$REPO" --json isDraft --jq .isDraft 2>/dev/null || true)" = "true" ]; then
    echo "PR #$PR is a draft — leaving $CARD where it is: no needs-human, no Triage (DRE-5801)"
    return 0
  fi
  # The hold carries its reason and the head it stands on — the pull
  # request's head when it was read, the run's starting head when not (DRE-6179).
  python3 .bureau-pipeline/scripts/hold.py apply "$CARD" --reason fix-dispute --at "${HEAD_NOW:-$PRE_SHA}" --by agent-fix.yml || true
  python3 .bureau-pipeline/scripts/linear_ops.py advance "$CARD" "Triage" "In Review,$START_LANES" || \
    python3 .bureau-pipeline/scripts/linear_ops.py state "$CARD" "Triage" --park || true
}

# The critic's design question (rule 4c of DRE-8708), read off the stored
# verdict: a REQUEST_CHANGES whose block is its first line and the three lines,
# one each, in order. Sets DQ_PART, DQ_PATH and DQ_LINES (the three lines as
# console_escalation renders them); anything else leaves DQ_PART empty.
read_design_question() {
  DQ_OUT=$(python3 -I -c '
import re, sys
sys.path.insert(0, ".bureau-pipeline/scripts")
import console_escalation as ce
import merge_gate
text = open(sys.argv[1], encoding="utf-8").read()
lines = text.lstrip().split("\n")
if merge_gate.verdict_token(lines[0], merge_gate.CRITIC_MARKER) != "REQUEST_CHANGES":
    sys.exit(0)
mark = re.compile(r"^🎨 design-question: `([^`\n]+)` at `([^`\n]+)`\s*$")
prefixes = (ce.FINDING_PREFIX, ce.QUESTION_PREFIX, ce.RECOMMENDATION_PREFIX)
for at, line in enumerate(lines):
    found = mark.match(line.strip())
    after = [kept.strip() for kept in lines[at + 1:at + 4]]
    if found and len(after) == 3 and all(
            kept.startswith(p) and kept[len(p):].strip() for kept, p in zip(after, prefixes)):
        esc = ce.parse("\n".join(after))
        print(found.group(1))
        print(found.group(2))
        print(ce.render(ce.Escalation(esc.finding, esc.question, esc.recommendation,
                                      esc.why or "the reviewer stated no why")))
        break
' .bureau-pipeline/critic-verdict.md 2>/dev/null || true)
  DQ_PART=$(printf '%s\n' "$DQ_OUT" | sed -n 1p)
  DQ_PATH=$(printf '%s\n' "$DQ_OUT" | sed -n 2p)
  DQ_LINES=$(printf '%s\n' "$DQ_OUT" | sed -n '3,5p')
}

# Whether a blocker is the critic's design question for the CEO, and its state
# on the card (DRE-8735). A question raised again after its hand-back is a
# broken loop, not a decision, so `handed-back` is not this route's.
design_question_owns_it() {
  [ -n "$CARD" ] || return 1
  read_design_question
  [ -n "$DQ_PART" ] && [ -n "$DQ_PATH" ] || return 1
  DQ_STATE=$(python3 .bureau-pipeline/scripts/design_answer.py state "$CARD" \
    --part "$DQ_PART" --path "$DQ_PATH" || true)
  [ -n "$DQ_STATE" ] || DQ_STATE=unknown
  echo "design question: \`$DQ_PART\` at \`$DQ_PATH\` is $DQ_STATE on $CARD"
  [ "$DQ_STATE" != "handed-back" ]
}

# The CEO's decision, asked in Green Light once per part (DRE-8735): no
# fix-dispute hold and no needs-human, because nothing went wrong. An answer
# already on the card goes back to the critic instead.
park_for_question() {
  if [ "$DQ_STATE" = "answered" ]; then
    gh pr comment "$PR" --repo "$REPO" --body "🎨 Fix attempt $ATTEMPT pushed nothing: the reviewer's finding is a design question about \`$DQ_PART\` at \`$DQ_PATH\`, and the CEO has answered it on the card, so his answer goes back to the reviewer as one more look at this commit.

$ANSWERS"
    python3 .bureau-pipeline/scripts/design_answer.py handback "$CARD" --repo "$REPO" || true
    return 0
  fi
  gh pr comment "$PR" --repo "$REPO" --body "🎨 Fix attempt $ATTEMPT pushed nothing: the reviewer's finding is a design question about \`$DQ_PART\` at \`$DQ_PATH\`, which is the CEO's to answer. It is asked on the card, in Green Light.

$ANSWERS"
  # On `unknown` it asks: a second copy is visible, a lost question is a stall nobody sees.
  if [ "$DQ_STATE" != "asked" ]; then
    DQ_FILE=$(mktemp)
    {
      echo "🎨 design-question: \`$DQ_PART\` at \`$DQ_PATH\`"
      printf '%s\n' "$DQ_LINES"
    } > "$DQ_FILE"
    python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" --body-file="$DQ_FILE" || true
  fi
  python3 .bureau-pipeline/scripts/linear_ops.py advance "$CARD" "Green Light" "In Review,$START_LANES" || true
}

# The head moved: one fix-attempt-landed receipt for both wordings (DRE-2826).
report_landed() {
  if [ "$MODE" = "conflict" ]; then
    BODY="🔀 Conflict resolution round $ATTEMPT pushed — CI and critic review re-running."
  else
    BODY="🔧 Fix attempt $ATTEMPT pushed — CI and critic review re-running."
    # The classification rides this marker (DRE-2817, DRE-2813).
    [ -n "$CLASSIFICATION" ] && BODY="$BODY

$CLASSIFICATION"
  fi
  # Both wordings are one act, fix-attempt-landed (DRE-2826).
  printf '%s' "$BODY" | python3 .bureau-pipeline/scripts/pipeline_act.py receipt fix-attempt-landed \
    --body-file=- --out /tmp/act-fix-pushed.md \
    || printf '%s' "$BODY" > /tmp/act-fix-pushed.md
  # Who made the push, after the trailer like the cause (DRE-6351).
  [ -n "${RESCUE_LINE:-}" ] && printf '\n\n%s' "$RESCUE_LINE" >> /tmp/act-fix-pushed.md
  # A proof record's fix run was told the record is not its file (DRE-6571):
  # a commit that changes it anyway is named, so the critic's next review reads it.
  # Exit 1 is "differs"; an unreadable diff (128) names nothing.
  RECORD_TOLD=$(head -1 "$RUNNER_TEMP/proof-record-fix.txt" 2>/dev/null || true)
  RECORD_RC=0
  if [ -n "$RECORD_TOLD" ] && [ -n "$PRE_SHA" ]; then
    git --literal-pathspecs diff --quiet "$PRE_SHA" "${LOCAL:-HEAD}" -- "$RECORD_TOLD" 2>/dev/null || RECORD_RC=$?
  fi
  if [ "$RECORD_RC" -eq 1 ]; then
    printf '\n\n%s' "proof-record-changed: this fix commit changed the proof record $RECORD_TOLD, which the fix run was told is the proof run's file and not its own — the critic's next review should read that change." >> /tmp/act-fix-pushed.md
  fi
  printf '\n\n%s\n' "$ANSWERS" >> /tmp/act-fix-pushed.md
  gh pr comment "$PR" --repo $REPO --body-file /tmp/act-fix-pushed.md
}

HEAD_NOW=$(gh pr view "$PR" --repo "$REPO" --json headRefOid --jq .headRefOid 2>/dev/null || true)

# What the run left behind is read before any handoff file is read as an exit (DRE-6351).
# No checkout to read, or no commit beyond PRE_SHA, takes the routes below unchanged.
LOCAL=$(git rev-parse HEAD 2>/dev/null || true)
POST_SHA=$HEAD_NOW
ROUTE=""
if [ -n "$LOCAL" ] && [ -n "$PRE_SHA" ] && [ -n "$POST_SHA" ] && [ "$LOCAL" != "$PRE_SHA" ]; then
  if [ "$POST_SHA" = "$LOCAL" ]; then ROUTE=delivered
  elif [ "$POST_SHA" = "$PRE_SHA" ]; then ROUTE=committed
  else ROUTE=overtaken; fi
fi
echo "fix route: ${ROUTE:-by the handoff files} (runner ${LOCAL:0:8}, pull request ${POST_SHA:0:8}, started ${PRE_SHA:0:8})"
# The first line of the agent's blocker, its note and never its exit here; an absent one reads empty.
NOTE_FILE=$(mktemp)
printf '%s' "$BLOCKER" > "$NOTE_FILE"
NOTE_LINE=$(sed '/^[[:space:]]*$/d' "$NOTE_FILE" | head -1)
KEPT="This run kept no copy of the work — its log is $RUN_URL."
[ -n "$RESCUE_PATCH" ] && KEPT="The work is saved in artifact $RESCUE_ARTIFACT on $RUN_URL."

# A refused conflict round, read before every route (DRE-10750, DRE-10810):
# the pre-push hook refused a commit, either as not a real merge with the base
# (conflict_push_guard.py) or as a result that fails the repo's declared check
# (conflict_round_check.py), and that commit is not part of the pull
# request's head — whether the head is still where the round started or is a
# merge this round pushed before the refused commit. `line --head` composes nothing when the refused commit is on the
# head. One line, no round counted, nothing delivered, nothing parked.
REFUSAL_FILE="$RUNNER_TEMP/conflict-push-refused.json"
if [ "$MODE" = "conflict" ] && [ -s "$REFUSAL_FILE" ] && [ -n "$PRE_SHA" ] \
   && [ -n "$HEAD_NOW" ]; then
  REFUSED_LINE=$(python3 .bureau-pipeline/scripts/conflict_push_guard.py line \
    --refusal-file "$REFUSAL_FILE" --round "$ATTEMPT" --head "$HEAD_NOW" || true)
  if [ -n "$REFUSED_LINE" ]; then
    echo "fix route: refused (the conflict round's commit was refused at the push, as not a real merge with its base or as a result that fails the repo's declared check; the ⛔ line names which)"
    gh pr comment "$PR" --repo "$REPO" --body "$REFUSED_LINE

$ANSWERS"
    exit 0
  fi
fi

if [ "$ROUTE" = "delivered" ]; then
  # The branch holds this run's commit, whoever pushed it.
  if [ "$RESCUE_PUSHED" = "true" ]; then
    RESCUE_LINE="The push was made by the \`Push rescue\` step after the agent's own push was refused."
    [ -n "$NOTE_LINE" ] && RESCUE_LINE="$RESCUE_LINE The agent's note on it: $NOTE_LINE"
  fi
  report_landed
  exit 0
fi

# A merge the declared-file guard refused (DRE-10641): `Push rescue` ran
# `conflict_paths.py guard` on the push it would make, and the guard refused a
# merge that kept one whole side of a file the repo declares, so the rescue
# pushed nothing and saved nothing. Read after `delivered` (a commit on the
# branch is reported as landed) and ahead of every other route. The mode's own
# attempt marker opens it, so a refused round spends its attempt and repeated
# refusals end at that mode's budget. No delivery, no committed-not-pushed
# marker and no park: there is nothing to deliver and nothing for a person to push.
if [ -n "${RESCUE_CONFLICT_REFUSED:-}" ]; then
  echo "fix route: conflict-refused (the declared-file guard refused this run's merge)"
  if [ "$MODE" = "conflict" ]; then
    OPENING="🔀 Conflict resolution round $ATTEMPT refused by the declared-file guard"
    WHAT="conflict round $ATTEMPT"
  else
    OPENING="🔧 Fix attempt $ATTEMPT refused by the declared-file guard"
    WHAT="fix attempt $ATTEMPT"
  fi
  GUARD_BODY=$(mktemp)
  {
    printf '%s\n\n' "$OPENING — nothing was pushed."
    printf '> %s\n\n' "$RESCUE_CONFLICT_REFUSED"
    printf '%s\n\n' "This run's merge kept one whole side of a file the repo declares in \`.github/bureau/conflict-paths.json\`, so nothing was pushed and no copy of the work was kept, on purpose."
    printf '%s\n\n' "The work must not be pushed by hand: it would put that one-sided copy on the branch. The next conflict round merges the base by the declaration."
    printf '%s\n' "$ANSWERS"
  } > "$GUARD_BODY"
  gh pr comment "$PR" --repo "$REPO" --body-file "$GUARD_BODY"
  if [ -n "$CARD" ]; then
    python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
      "🤖 PR #$PR's $WHAT was refused by the declared-file guard because its merge kept one whole side of a file this repo declares, so nothing was pushed or kept, on purpose — it must not be pushed by hand, and the next conflict round merges by the declaration." || true
  fi
  exit 0
fi

# The declared-file guard died before it judged the merge (DRE-10641): it
# exited non-zero with no `guard refused` line, so `Push rescue` pushed
# nothing — the pre-push hook would refuse the same push — and handed on the
# error's last line instead of a refusal. Unlike a refusal the work is kept:
# the rescue wrote its patch with no credential in hand, and only the push is
# withheld, so the comment names the artifact. Nothing goes to
# `deliver_rescue.py`, which would push work the guard never judged. This
# route says the guard failed and claims nothing about the merge. The mode's own attempt marker opens it, so a
# guard that keeps dying ends at that mode's budget rather than looping.
if [ -n "${RESCUE_GUARD_FAILED:-}" ]; then
  echo "fix route: guard-failed (the declared-file guard died before judging this run's merge)"
  if [ "$MODE" = "conflict" ]; then
    FAILED_OPENING="🔀 Conflict resolution round $ATTEMPT stopped: the declared-file guard failed"
    FAILED_WHAT="conflict round $ATTEMPT"
  else
    FAILED_OPENING="🔧 Fix attempt $ATTEMPT stopped: the declared-file guard failed"
    FAILED_WHAT="fix attempt $ATTEMPT"
  fi
  FAILED_BODY=$(mktemp)
  {
    printf '%s\n\n' "$FAILED_OPENING — nothing was pushed."
    printf '> %s\n\n' "$RESCUE_GUARD_FAILED"
    printf '%s\n\n' "The guard that checks this run's merge against \`.github/bureau/conflict-paths.json\` stopped with an error, so it could not judge the work, and nothing was pushed rather than deliver work it never checked. Whether the merge kept the declared files intact is not known."
    if [ -n "$RESCUE_PATCH" ]; then
      printf '%s\n\n' "The work is kept in artifact \`$RESCUE_ARTIFACT\` on $RUN_URL — only the push was withheld."
    fi
    printf '%s\n\n' "The error and the guard's full output are in this run's log: $RUN_URL"
    printf '%s\n' "$ANSWERS"
  } > "$FAILED_BODY"
  gh pr comment "$PR" --repo "$REPO" --body-file "$FAILED_BODY"
  if [ -n "$CARD" ]; then
    python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
      "🤖 PR #$PR's $FAILED_WHAT stopped because the declared-file guard failed before it could check the work, so nothing was pushed${RESCUE_PATCH:+ and the work is kept as a run artifact} — the error is in the run log, $RUN_URL." || true
  fi
  exit 0
fi

if [ "$ROUTE" = "overtaken" ]; then
  # The branch moved, to a head that is not the run's; the review of that head owns the next word.
  OVERTAKEN="🔕 Fix attempt $ATTEMPT's commit \`${LOCAL:0:8}\` was not delivered: the branch moved to \`${POST_SHA:0:8}\` while this run worked, and that head differs from this run's commit, so the review of that head has the next word."
  [ -n "$RESCUE_PATCH" ] && OVERTAKEN="$OVERTAKEN The commit is preserved in artifact \`$RESCUE_ARTIFACT\` on $RUN_URL."
  gh pr comment "$PR" --repo "$REPO" --body "$OVERTAKEN

$ANSWERS"
  exit 0
fi

if [ "$ROUTE" = "committed" ]; then
  # The fix is on the runner and GitHub does not have it, whatever file the agent wrote.
  CNP_THREAD=$(mktemp)
  gh api --paginate --slurp "repos/$REPO/issues/$PR/comments?per_page=100" \
    > "$CNP_THREAD" 2>/dev/null || echo '[]' > "$CNP_THREAD"
  CAP=$(python3 .bureau-pipeline/scripts/fix_dead_run.py committed-not-pushed \
    --comments-json "$CNP_THREAD" --head "$PRE_SHA" || echo restart)
  ERROR_FILE=$(mktemp)
  printf '%s' "$RESCUE_ERROR" > "$ERROR_FILE"
  ARTIFACT=""
  [ -n "$RESCUE_PATCH" ] && ARTIFACT=$RESCUE_ARTIFACT
  CNP_BODY=$(mktemp)
  if [ "$CAP" = "hold" ]; then
    # Restarted once for this head and refused again: a person decides, and no
    # third delivery into the same refusal is handed over.
    python3 .bureau-pipeline/scripts/fix_budget.py committed-not-pushed --hold \
      --attempt "$ATTEMPT" --head "$PRE_SHA" --commit "$LOCAL" \
      --status "$RESCUE_PUSH_STATUS" --error-file "$ERROR_FILE" \
      --artifact "$ARTIFACT" --run-url "$RUN_URL" --out "$CNP_BODY" \
      || printf '%s' "🛑 Fix attempt $ATTEMPT finished its fix and GitHub refused the push again. $KEPT" > "$CNP_BODY"
    HOLD_BODY="$(cat "$CNP_BODY")

$FORMAT"
    # The fixer pushed nothing the reviewer can see: the dispute act, which
    # the sweep discharges on an operator's answer as it does every one.
    printf '%s' "$HOLD_BODY" | python3 .bureau-pipeline/scripts/pipeline_act.py receipt fix-attempt-disputed \
      --body-file=- --out /tmp/act-fix-refused-again.md \
      || printf '%s' "$HOLD_BODY" > /tmp/act-fix-refused-again.md
    printf '\n\n%s\n' "$ANSWERS" >> /tmp/act-fix-refused-again.md
    gh pr comment "$PR" --repo "$REPO" --body-file /tmp/act-fix-refused-again.md
    if [ -n "$CARD" ]; then
      python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
        "🙋 Two fix runs finished this fix and GitHub refused both pushes, so the pipeline has stopped trying. $KEPT This needs your call. Details on PR #$PR. Answer on the PR with a first line starting Operator decision, or move this card to **$START_LANE** to try again or to **$QUEUE_LANE** to drop it." || true
    fi
    park_for_human
    exit 0
  fi
  # Under the cap: the artifact goes to the delivery follow-up, on the
  # workflow's own token — the App token holds no Actions permission (DRE-1254).
  DELIVERY=skipped
  REASON_FILE=$(mktemp)
  if [ -n "$RESCUE_PATCH" ] && [ -z "$CARD" ]; then
    DELIVERY=failed
    printf '%s' "this pull request names no card to deliver it under" > "$REASON_FILE"
  elif [ -n "$RESCUE_PATCH" ]; then
    HANDOFF_LOG=$(mktemp)
    GH_DISPATCH_TOKEN="$DISPATCH_TOKEN" python3 .bureau-pipeline/scripts/deliver_rescue.py handoff \
      --card "$CARD" --repo "$REPO" --run-id "$RUN_ID" --artifact "$RESCUE_ARTIFACT" \
      --status "$RESCUE_PUSH_STATUS" --stderr "$RESCUE_ERROR" --branch "$RESCUE_TARGET_BRANCH" \
      2> "$HANDOFF_LOG" || true
    cat "$HANDOFF_LOG" >&2
    if grep -q '^rescue delivery: dispatched ' "$HANDOFF_LOG"; then
      DELIVERY=dispatched
    elif grep -q '^rescue delivery: COULD NOT dispatch ' "$HANDOFF_LOG"; then
      DELIVERY=failed
      printf '%s' "GitHub refused to start it, and the rescue-push-failed comment on the card quotes GitHub's answer and the remedy" > "$REASON_FILE"
    else
      DELIVERY=failed
      sed '/^[[:space:]]*$/d' "$HANDOFF_LOG" | tail -1 > "$REASON_FILE"
    fi
  fi
  python3 .bureau-pipeline/scripts/fix_budget.py committed-not-pushed \
    --attempt "$ATTEMPT" --head "$PRE_SHA" --commit "$LOCAL" \
    --status "$RESCUE_PUSH_STATUS" --error-file "$ERROR_FILE" \
    --artifact "$ARTIFACT" --run-url "$RUN_URL" --delivery "$DELIVERY" \
    --delivery-reason-file "$REASON_FILE" --note-file "$NOTE_FILE" \
    --pr-state "$PRSTATE" --out "$CNP_BODY" \
    || printf '%s' "fix-run-committed-not-pushed: fix attempt $ATTEMPT finished its fix and GitHub refused the push — head still at ${PRE_SHA:0:8}" > "$CNP_BODY"
  printf '\n\n%s\n' "$ANSWERS" >> "$CNP_BODY"
  gh pr comment "$PR" --repo "$REPO" --body-file "$CNP_BODY"
  # Park nobody: no needs-human, no lane move, and no fix attempt spent.
  if [ -n "$CARD" ]; then
    CARD_NOTE="🤖 The fix for PR #$PR is finished, but GitHub refused the push and the run kept no saved copy of it. This card stays where it is — details on PR #$PR."
    [ "$DELIVERY" = "dispatched" ] && CARD_NOTE="🤖 The fix for PR #$PR is finished and preserved. GitHub refused the push, so the pipeline saved the work and is delivering it onto the pull request. Nothing is needed from you, and this card stays where it is."
    [ "$DELIVERY" = "failed" ] && CARD_NOTE="🤖 The fix for PR #$PR is finished and preserved in a saved copy on the run, but GitHub refused the push and the pipeline could not start the delivery by itself — details on PR #$PR. This card stays where it is."
    python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" "$CARD_NOTE" || true
  fi
  exit 0
fi

# A fix round that pushed nothing is classified before any escalation is written (DRE-6018).
if [ "$MODE" = "fix" ] && { [ "$REFUTED_RC" -eq 0 ] || [ "$BLOCKED_RC" -eq 0 ] \
     || { [ -n "$PRE_SHA" ] && [ "$HEAD_NOW" = "$PRE_SHA" ]; }; }; then
  EXIT_THREAD=$(mktemp)
  gh api --paginate --slurp "repos/$REPO/issues/$PR/comments?per_page=100" \
    > "$EXIT_THREAD" 2>/dev/null || : > "$EXIT_THREAD"
  EXIT_TEXT=$(mktemp)
  if [ "$REFUTED_RC" -eq 0 ]; then printf '%s' "$REFUTATION" > "$EXIT_TEXT"
  elif [ "$BLOCKED_RC" -eq 0 ]; then printf '%s' "$BLOCKER" > "$EXIT_TEXT"; fi
  rm -f /tmp/fix-nothing-to-fix.md
  EXIT_KIND=$(python3 .bureau-pipeline/scripts/fix_exit.py classify \
    --comments-json "$EXIT_THREAD" --head "$HEAD_NOW" \
    --verdict-file .bureau-pipeline/critic-verdict.md --text-file "$EXIT_TEXT" \
    --attempt "$ATTEMPT" --out /tmp/fix-nothing-to-fix.md || echo escalate)
  echo "fix exit: $(printf '%s\n' "$EXIT_KIND" | tr '\n' ' ')"
  if [ "$(printf '%s\n' "$EXIT_KIND" | head -1)" != "escalate" ] && [ -s /tmp/fix-nothing-to-fix.md ]; then
    printf '\n\n%s\n' "$ANSWERS" >> /tmp/fix-nothing-to-fix.md
    gh pr comment "$PR" --repo "$REPO" --body-file /tmp/fix-nothing-to-fix.md
    exit 0
  fi
fi

# A refutation, read before the blocker: one re-review per head (DRE-3084).
if [ "$REFUTED_RC" -eq 0 ]; then
  SHA8=${PRE_SHA:0:8}
  REFUTE_KEY="refuted-finding @$SHA8"
  gh api --paginate --slurp \
    "repos/$REPO/issues/$PR/comments?per_page=100" \
    > /tmp/refuted-thread.json 2>/dev/null \
    || echo '[]' > /tmp/refuted-thread.json
  # Worker-bot authored only (DRE-1995).
  PRIOR=$(jq -r --arg sha8 "$SHA8" '[add[] | select(.user.login == "agent-bureau-bot[bot]") | select(.body | contains("refuted-finding @" + $sha8))] | last | .body // ""' < /tmp/refuted-thread.json || true)
  if [ -z "${PRIOR:-}" ]; then
    REFUTED_TAIL="Nothing was pushed and nothing needs to be. The pipeline is having the reviewer look at this same commit once more with the evidence above attached to its context as untrusted data: if the evidence stands the reviewer says so, and if it does not it says which part fails."
  else
    REFUTED_TAIL="This is the SECOND refutation on this same commit and the one automatic re-review is already spent, so this stops here rather than looping. The first one, quoted:

$(printf '%s\n' "${PRIOR:-}" | sed 's/^/> /')

A person decides which reading is right.

$FORMAT"
  fi
  REFUTED_OPENING="🛑 Fix attempt $ATTEMPT refuted the finding: $REFUTATION"
  REFUTED_BODY="$REFUTED_OPENING

$REFUTED_TAIL

$REFUTE_KEY"
  # pr-review.yml in this repo, where qa-review.yml cannot be dispatched (DRE-2056).
  REVIEW_WF=qa-review.yml
  FIX_STUB=.github/workflows/agent-fix.yml
  if [ "$REPO" = "dreadnought-foundry/bureau-pipeline" ]; then
    REVIEW_WF=pr-review.yml
    FIX_STUB=.github/workflows/self-agent-fix.yml
  fi
  # A review started now would cancel one that is waiting or running (DRE-14286).
  # Only `go` goes: no answer at all is a wait.
  REVIEW_SLOT=go
  if [ -z "${PRIOR:-}" ]; then
    REVIEW_BRANCH=$(gh pr view "$PR" --repo "$REPO" --json headRefName --jq .headRefName 2>/dev/null || true)
    REVIEW_SLOT=$(GH_TOKEN="$DISPATCH_TOKEN" python3 .bureau-pipeline/scripts/review_running.py \
      --repo "$REPO" --workflow "$REVIEW_WF" --number "$PR" --branch "$REVIEW_BRANCH" --head "$PRE_SHA" \
      || echo "wait: the look for a running review failed")
    REVIEW_SLOT=$(printf '%s\n' "$REVIEW_SLOT" | head -1)
    echo "second look: ${REVIEW_SLOT:-no answer}"
  fi
  if [ "$REVIEW_SLOT" != "go" ]; then
    # The evidence, without the key that spends the second look. The opening is
    # the run's own report, and neither an attempt nor a blocker.
    printf '%s' "🔧 Evidence from fix attempt $ATTEMPT against the reviewer's finding: $REFUTATION

Nothing was pushed. The reviewer's second look at this commit isn't started now, because it would cancel a review that is waiting or running (${REVIEW_SLOT#wait: }). It isn't used up: if that review blocks again, the next fix round still has it, and if no verdict comes, the sweep starts it with the evidence above.

refutation-waits @$SHA8" > /tmp/fix-refutation-waits.md
    printf '\n\n%s\n' "$ANSWERS" >> /tmp/fix-refutation-waits.md
    gh pr comment "$PR" --repo $REPO \
      --body-file /tmp/fix-refutation-waits.md
  elif [ -z "${PRIOR:-}" ]; then
    printf '%s' "$REFUTED_BODY" | python3 .bureau-pipeline/scripts/pipeline_act.py receipt fix-finding-refuted \
      --body-file=- --out /tmp/act-fix-refuted.md \
      || printf '%s' "$REFUTED_BODY" > /tmp/act-fix-refuted.md
    # Posted before the dispatch: the re-review reads it off the thread.
    printf '\n\n%s\n' "$ANSWERS" >> /tmp/act-fix-refuted.md
    gh pr comment "$PR" --repo $REPO \
      --body-file /tmp/act-fix-refuted.md > /tmp/act-fix-refuted.url
    REFUTED_URL=$(cat /tmp/act-fix-refuted.url)
    printf '%s\n' "$REFUTED_URL"
    # Its id, so a refused dispatch can take the promise back (DRE-3576).
    REFUTED_ID=$(printf '%s\n' "$REFUTED_URL" | sed -n 's/.*#issuecomment-\([0-9][0-9]*\).*/\1/p' | tail -1)
    # The workflow's own token: the App token holds no Actions permission (DRE-1254).
    if GH_TOKEN="$DISPATCH_TOKEN" gh workflow run "$REVIEW_WF" \
         --repo "$REPO" \
         -f pr_number="$PR"; then
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🔁 The fix agent answered the reviewer's finding with evidence instead of changing the code, so the reviewer is taking one more look at the same work with that evidence in hand. Nothing is needed from you — this is one automatic re-review, not a loop." || true
      fi
    else
      echo "::warning::could not dispatch $REVIEW_WF for PR #$PR — this repo's agent-fix stub needs \`actions: write\`; parking for a human instead of promising a re-review that will not run"
      # The receipt above promised a second look nobody will take. A hold
      # replaces it: the hold first, so the thread is never without a
      # receipt, then the delete (DRE-3576). The hold keeps the per-commit
      # key, so the review a person starts is this commit's one re-review.
      HOLD_BODY="$REFUTED_OPENING

Nothing was pushed. The pipeline could not start the reviewer's second look at this commit, because GitHub refused the dispatch of the review workflow ($REVIEW_WF). That dispatch rides the workflow's own token, which needs the \`actions: write\` permission granted by $FIX_STUB in this repo.

A person decides which reading is right.

$FORMAT

$REFUTE_KEY"
      printf '%s' "$HOLD_BODY" | python3 .bureau-pipeline/scripts/pipeline_act.py receipt fix-attempt-disputed \
        --body-file=- --out /tmp/act-fix-refuted-hold.md \
        || printf '%s' "$HOLD_BODY" > /tmp/act-fix-refuted-hold.md
      printf '\n\n%s\n' "$ANSWERS" >> /tmp/act-fix-refuted-hold.md
      gh pr comment "$PR" --repo $REPO \
        --body-file /tmp/act-fix-refuted-hold.md
      # The same delete scripts/gate_note.py makes.
      if [ -z "$REFUTED_ID" ]; then
        echo "::warning::could not read the id of the fix-finding-refuted comment on PR #$PR ($REFUTED_URL) — it stays on the thread, under the hold"
      elif ! gh api --method DELETE "repos/$REPO/issues/comments/$REFUTED_ID"; then
        echo "::warning::could not delete the fix-finding-refuted comment $REFUTED_ID on PR #$PR — it stays on the thread, under the hold"
      fi
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🙋 The fix agent answered the reviewer's finding with evidence, but the pipeline could not start the second look by itself. This needs your look. Details on PR #$PR. Move it to **$START_LANE** to retry or to **$QUEUE_LANE** to drop it." || true
      fi
      park_for_human
    fi
  else
    # Capped. Same act the ordinary dispute posts — the fixer pushed
    # nothing, the branch holds a stale REQUEST_CHANGES, and the
    # answer is picked up by the sweep and discharged by
    # `fix-loop-restarted` exactly as it is there.
    printf '%s' "$REFUTED_BODY" | python3 .bureau-pipeline/scripts/pipeline_act.py receipt fix-attempt-disputed \
      --body-file=- --out /tmp/act-fix-refuted-capped.md \
      || printf '%s' "$REFUTED_BODY" > /tmp/act-fix-refuted-capped.md
    printf '\n\n%s\n' "$ANSWERS" >> /tmp/act-fix-refuted-capped.md
    gh pr comment "$PR" --repo $REPO \
      --body-file /tmp/act-fix-refuted-capped.md
    if [ -n "$CARD" ]; then
      python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
        "🙋 The fix agent and the reviewer disagree about the same point twice on the same work, and the automatic second look is already spent. This needs your call. Details on PR #$PR — both sides are quoted there. Answer on the PR with a first line starting Operator decision, or move this card to **$START_LANE** to try again or to **$QUEUE_LANE** to drop it." || true
    fi
    park_for_human
  fi
elif [ "$BLOCKED_RC" -eq 0 ] && design_question_owns_it; then
  # The critic asked the CEO a design question: Green Light, not Triage (DRE-8735).
  park_for_question
elif [ "$BLOCKED_RC" -eq 0 ]; then
  # One cause, said on the PR and on the card alike (DRE-5745).
  if [ -z "${EXIT_THREAD:-}" ]; then
    EXIT_THREAD=$(mktemp)
    gh api --paginate --slurp "repos/$REPO/issues/$PR/comments?per_page=100" \
      > "$EXIT_THREAD" 2>/dev/null || : > "$EXIT_THREAD"
  fi
  CAUSE_CHECKS=$(mktemp)
  [ -n "$HEAD_NOW" ] && gh api --paginate --slurp \
    "repos/$REPO/commits/$HEAD_NOW/check-runs?per_page=100" \
    > "$CAUSE_CHECKS" 2>/dev/null || : > "$CAUSE_CHECKS"
  CAUSE=$(python3 .bureau-pipeline/scripts/fix_exit.py cause \
    --comments-json "$EXIT_THREAD" --head "$HEAD_NOW" --checks-json "$CAUSE_CHECKS") || CAUSE=""
  [ -n "$CAUSE" ] || CAUSE="The fix agent stopped without changing anything — its reason is on the pull request."
  # One receipt writer, and `|| printf` keeps the comment if it fails (DRE-2826).
  BLOCKED_BODY="🛑 Fix attempt $ATTEMPT blocked: $BLOCKER

$FORMAT"
  printf '%s' "$BLOCKED_BODY" | python3 .bureau-pipeline/scripts/pipeline_act.py receipt fix-attempt-disputed \
    --body-file=- --out /tmp/act-fix-blocked.md \
    || printf '%s' "$BLOCKED_BODY" > /tmp/act-fix-blocked.md
  # The cause rides after the trailer, so the body the registry froze is untouched.
  printf '\n\nWhy it stopped: %s\n\n%s\n' "$CAUSE" "$ANSWERS" >> /tmp/act-fix-blocked.md
  gh pr comment "$PR" --repo $REPO \
    --body-file /tmp/act-fix-blocked.md
  # The fixer pushed nothing, so the card parks rather than stall in review.
  if [ -n "$CARD" ]; then
    python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
      "🙋 $CAUSE This needs your call. Details on PR #$PR. Answer on the PR — comment there with a first line starting Operator decision, for example: **Operator decision** — <your answer here>. What happens next: your comment starts the fix loop on its own, normally within a minute. If that run never arrives, the pipeline sweep picks your answer up on its next pass, normally within about 15 minutes. You do not need to run anything by hand. Or move this card to **$START_LANE** to have the reviewer take another look, or to **$QUEUE_LANE** to drop it." || true
  fi
  park_for_human
else
  # Only a new commit re-runs CI and the critic, so an unmoved head escalates.
  POST_SHA=$(gh pr view "$PR" --repo $REPO --json headRefOid --jq .headRefOid)
  if [ -n "$PRE_SHA" ] && [ "$POST_SHA" = "$PRE_SHA" ]; then
    # Death or no progress: fix_dead_run.py decides over every page (DRE-2018, DRE-4139).
    [ -n "$EXEC_FILE" ] || EXEC_FILE="${RUNNER_TEMP:-/tmp}/claude-execution-output.json"
    COMMENTS_JSON=$(mktemp)
    gh api --paginate --slurp \
      "repos/$REPO/issues/$PR/comments?per_page=100" \
      > "$COMMENTS_JSON" || echo '[]' > "$COMMENTS_JSON"
    # A lost machine's third fact, read only with no record and an unfinished
    # agent step; an empty file is an unread one, never "no annotations" (DRE-6572).
    ANNOTATIONS_JSON=$(mktemp)
    if [ "$(python3 .bureau-pipeline/scripts/fix_dead_run.py has-record "$EXEC_FILE" || true)" = "no" ]; then
      case "${AGENT_STEP_OUTCOME:-}" in
        failure|cancelled)
          # The jobs listing on the workflow's own token: the App token holds no Actions permission (DRE-1254).
          JOBS_JSON=$(mktemp)
          GH_TOKEN="$DISPATCH_TOKEN" gh api \
            "repos/$REPO/actions/runs/$RUN_ID/attempts/${GITHUB_RUN_ATTEMPT:-1}/jobs?per_page=100" \
            > "$JOBS_JSON" 2>/dev/null || : > "$JOBS_JSON"
          JOB_ID=$(jq -r --arg name "${RUNNER_NAME:-}" \
            'first(.jobs[] | select(.runner_name == $name) | .id) // empty' \
            < "$JOBS_JSON" 2>/dev/null || true)
          if [ -n "$JOB_ID" ]; then
            gh api "repos/$REPO/check-runs/$JOB_ID/annotations?per_page=100" \
              > "$ANNOTATIONS_JSON" 2>/dev/null || : > "$ANNOTATIONS_JSON"
          else
            echo "lost machine: this job was not found among attempt ${GITHUB_RUN_ATTEMPT:-1}'s jobs — its annotations could not be read"
          fi
          ;;
      esac
    fi
    DECISION=$(python3 .bureau-pipeline/scripts/fix_dead_run.py decide \
      "$EXEC_FILE" --comments-json "$COMMENTS_JSON" --run-url "$RUN_URL" \
      --head "$POST_SHA" --agent-step-outcome "${AGENT_STEP_OUTCOME:-}" \
      --annotations-json "$ANNOTATIONS_JSON")
    ACTION=$(printf '%s\n' "$DECISION" | head -1)
    BODY=$(printf '%s\n' "$DECISION" | tail -n +3)
    if [ "$ACTION" = "retry" ]; then
      gh pr comment "$PR" --repo $REPO --body "$BODY

$ANSWERS"
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🤖 The AI service was unavailable during the last fix run — an outage, not a problem with the work. The pipeline retries automatically; no action needed." || true
      fi
    elif [ "$ACTION" = "retry-turns" ]; then
      # Out of turns, not an outage: one retry (DRE-2312).
      gh pr comment "$PR" --repo $REPO --body "$BODY

$ANSWERS"
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🤖 The last fix run ran out of steps before it could finish — it used a full run of real work and stopped at its step limit. Nothing is wrong with the setup. The pipeline retries once automatically; no action needed." || true
      fi
    elif [ "$ACTION" = "hold-turns" ]; then
      # Second exhaustion: stop buying identical attempts and tell
      # the operator the actual remedy (split it, or raise the
      # budget) instead of a third $5 run into the same wall.
      gh pr comment "$PR" --repo $REPO --body "$BODY

$FORMAT

$ANSWERS"
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🙋 Two fix runs in a row ran out of steps on this PR before finishing — both did real work and hit their step limit. That means the remaining fix is too big for one sitting, so it needs breaking into smaller pieces rather than another retry. This needs your look. Details on PR #$PR. Move it to **$START_LANE** to try again anyway, or to **$QUEUE_LANE** to drop it." || true
      fi
      park_for_human
    elif [ "$ACTION" = "retry-runner-lost" ]; then
      # The machine was taken away, not a failed fix: one retry per head (DRE-6572).
      gh pr comment "$PR" --repo $REPO --body "$BODY

$ANSWERS"
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🤖 The last fix run's machine was taken away by the cloud provider before the agent finished — nothing is wrong with the work. The pipeline retries once automatically; no action needed." || true
      fi
    elif [ "$ACTION" = "hold-runner-lost" ]; then
      # The second lost machine in a row on this head: a person decides, not a third run.
      gh pr comment "$PR" --repo $REPO --body "$BODY

$FORMAT

$ANSWERS"
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🙋 Two fix runs in a row on PR #$PR lost their machine before the agent finished — the work itself has not failed. The pipeline is holding for a person rather than starting another run on the same commit. Move this card to **$START_LANE** to try again, or to **$QUEUE_LANE** to drop it." || true
      fi
      park_for_human
    elif [ "$ACTION" = "hold" ]; then
      gh pr comment "$PR" --repo $REPO --body "$BODY

$FORMAT

$ANSWERS"
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🙋 The AI service failed several fix runs in a row on this PR — that looks like an outage or account problem, not bad work. This needs your look. Details on PR #$PR. Move it to **$START_LANE** to retry or to **$QUEUE_LANE** to drop it." || true
      fi
      park_for_human
    else
      # fix_budget.py owns the no-push wording; the reason travels by file (DRE-4849).
      REASON_FILE=$(mktemp)
      printf '%s' "$REASON" > "$REASON_FILE"
      NO_PUSH_FILE=$(mktemp)
      python3 .bureau-pipeline/scripts/fix_budget.py no-push \
        --mode "$MODE" --attempt "$ATTEMPT" --head "$POST_SHA" \
        --reason-file "$REASON_FILE" --run-url "$RUN_URL" \
        --out "$NO_PUSH_FILE" \
        || printf '%s' "🛑 Fix attempt $ATTEMPT pushed no new commit (branch still at \`${POST_SHA:0:8}\`) — the reviewer will not re-run and the last verdict stands. Escalating to a human rather than leaving this PR stuck." > "$NO_PUSH_FILE"
      printf '\n\n%s\n\n%s\n' "$FORMAT" "$ANSWERS" >> "$NO_PUSH_FILE"
      gh pr comment "$PR" --repo $REPO --body-file "$NO_PUSH_FILE"
      if [ -n "$CARD" ]; then
        python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
          "🙋 The fix agent ran but produced no change the reviewer can re-check, so this card can't move on its own. This needs your look. Details on PR #$PR. Move it to **$START_LANE** to retry or to **$QUEUE_LANE** to drop it." || true
      fi
      park_for_human
    fi
  else
    report_landed
  fi
fi
