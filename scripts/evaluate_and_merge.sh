#!/usr/bin/env bash
set -e
# The merge gate's `Evaluate and merge` step. .github/workflows/merge-gate.yml
# runs it as `bash .bureau-pipeline/scripts/evaluate_and_merge.sh`.
#
# ==== What this script does ====
#
# It decides whether one agent pull request merges now, and carries the
# decision out. It reads the pull request and its verdicts from GitHub, checks
# each merge condition through scripts/merge_gate.py, and then waits,
# dispatches the fix agent, holds for a person, refreshes a stale branch, or
# merges. Whenever it holds, it says so on the pull request. The rules live in
# merge_gate.py: this script gathers the records and acts on the answer, and
# restates no rule.
#
# Its inputs are the step's env:
#   PR              the pull request number, from the same expression the job's
#                   concurrency group is keyed on, so the serialization and the
#                   evaluation are always about the same pull request.
#   REPO_FULL       the calling repository, owner/name (github.repository).
#   GH_TOKEN        the qa-bot App's token. Every read, note, branch update and
#                   the merge itself run as the qa-bot, so author != merger.
#   WORKFLOW_TOKEN  the workflow's own token, for what the qa-bot App
#                   deliberately cannot do: list workflow runs, read the Agent
#                   Fix lane, dispatch the fix agent.
#   QA_LOGIN        the qa-bot's login, `<app-slug>[bot]`: the one author whose
#                   verdict counts, and the author of every note.
#   LINEAR_API_KEY  for the card writes linear_ops.py and code_owner_hold.py
#                   make.
# Its pauses, from the env too, each with a default; the tests set them to 0:
#   READ_RETRY_SECONDS                15, before the one read's one retry (step 0).
#   MERGE_RETRY_SECONDS               15, before a merge's one retry (step 7).
#   FIX_LANE_RECHECK_SECONDS          15, between Agent Fix lane re-reads (step 3).
#   FIX_LANE_RECHECK_CEILING_SECONDS  60, the most those re-reads wait in all.
#   BRANCH_CLEANUP_WAIT_SECONDS       5, between the branch cleanup's reads (step 8).
# It runs in the calling repo's checkout with the pipeline at .bureau-pipeline,
# writes its records under /tmp, and runs under `set -euo pipefail`, so a
# required read that fails kills the step.
#
# In order, it:
#  0. Reads the pull request ONCE, every field in one `gh pr view`, into
#     /tmp/pr-view.json. A failed read kills the step, and so does a field a
#     decision is made on that comes back absent or null. GitHub's own server
#     error earns one more read first (DRE-7026).
#  1. Stops at a pull request that is not open, or whose branch is not one of
#     the pipeline's own: agent/* (card work), repair/* (red-main repair),
#     dependabot/* (dependency bumps), the scheduled branch
#     bot/standards-sync, the onboarding branch bot/onboard and the nightly's
#     durations branch bot/test-durations, each matched as a literal, and the
#     per-slug onboarding branches bot/onboard-<slug>, whose whole name must
#     match ^bot/onboard-[a-z0-9][a-z0-9-]*$. The dependabot and bot branches carry no card. The set is
#     the one reconcile.PIPELINE_BRANCH_PREFIXES holds. It echoes the
#     `bureau-card` line when the branch names a card.
#  2. Gathers the records the decision reads, each from GitHub's own answer.
#     From the one read: mergeability, the draft flag, the head sha, the
#     author, the body and creation time, and the files it changes. Then
#     every page of the head's check runs and its workflow runs, and
#     where the repo switched the current-main rule on, `merge_slot.py clash`
#     asks whether this pull request holds the merge slot and its checks
#     failed against main (DRE-10712); then `merge_gate.py precheck` asks
#     whether condition 1 waits on those two alone; if it does, the step says
#     `decision=wait` and stops before reading anything else. Otherwise: the
#     three-dot compare of base against head, every page of the comments, the
#     commits, the repository's default branch, the Agent Fix lane, the open
#     pull requests this branch carries, the code-owner rules and, on a
#     proof-record branch, the proof
#     record at the head (`proof_record.py gather`; off one it reads
#     nothing). A record that cannot be read fails closed: it is written
#     empty or unreadable, and the decision waits or holds on it. The body
#     and creation time are the exception: they fail soft, an absent or null
#     one is empty and holds nothing (DRE-5511).
#  3. Runs merge_gate.py over them. It prints `decision=` (merge, hold, wait,
#     conflict or human) and `reason=`, and optional lines: `carried=` and
#     `carried_content_id=` when a verdict carried across a head change, and
#     `stacked_on=`, `code_owner_review=` and `owner_hold=`. Each optional line
#     is read with `|| true`, because under pipefail a grep that finds nothing
#     kills the step. No `decision=merge` line, no merge. A condition F wait,
#     whose reason cites DRE-4486, is looked at again: after each pause it
#     reads the Agent Fix lane once more and runs merge_gate.py over the same
#     records with the fresh lane, until the answer is anything else or the
#     ceiling is reached, logging one `fix-lane read <n>:` line per read. The
#     last answer is the one acted on. Before that, a hold on a Verifier verdict
#     for an older head (`verifier_scope=ask`) gets one second look: the card
#     is read once with `card_snapshot.py take`, the read the Verifier makes,
#     and merge_gate.py runs again with it, so it asks the Verifier's own
#     scope rule at this head. No other wake reads the card, and a failed read
#     writes no file, which holds and never fails the step.
#     A merge is held while the newest answer of the critic or the
#     Verifier says a private fix's card didn't take what it found (DRE-13906).
#     A `merge` on a card's own agent/* branch is asked about once more, by
#     `check_before_merge.py gate`: where the card wears that module's label
#     and no person has marked the pull request ready, the decision becomes a
#     hold, and where who marked it cannot be read, a wait. Where the label cannot
#     be read, only a card last seen with it waits; any other goes on, with a
#     warning in the log. A set's members get the same answer (DRE-11687).
#  4. Posts one carry note per content id when a verdict carried, and moves a
#     card it parked for a code-owner review back to In Review once that
#     review has landed.
#  5. Acts on the decision:
#     conflict  dispatches Agent Fix to reconcile the branch with its base,
#               except on a Dependabot branch, which Dependabot rebases.
#     human     posts one "waiting for human merge" note and stops.
#     hold      posts one note saying why: the open pull requests a stack hold
#               waits on; who must approve which folders, for a code-owner
#               hold, which also parks the card in Green Light; or, for any
#               other hold, `Merge gate: declined @<head> — <reason>`, once per
#               head and reason. A pull request whose base is not the
#               default branch is one of those: it waits to be retargeted.
#     wait      stops quietly. A live Agent Fix run on this pull request still
#               there after step 3's re-reads, or an unfinished CI run on the
#               head, is a wait.
#     Anything but merge exits 0 there. Where the current-main rule is on,
#     a hold, human, conflict or red-main wait gives the merge slot back
#     first, and a merge claims it and reads the compare record again.
#  6. Asks scripts/order_sensitive_refresh.py whether merging now could fork
#     the base, or, where the repo switched the new-test rule on, whether a
#     test one side added names a file the other changed since the last test
#     run: `refresh` updates the branch from the base and posts one note, per
#     base tip for a fork and once per pull request for new tests, `wait`
#     stops, `proceed` goes on. While a review of this pull request waits or
#     runs, or that can't be read, the branch isn't updated and the step exits
#     0 without merging (DRE-14311).
#  7. Moves the card to In Review if it is still In Progress, merges pinned to
#     the evaluated head, and comments the merge on the card. An epic is never
#     moved: a branch named for one merges with the epic left in its lane, so
#     an approved epic stays In Progress and its proof can still run (DRE-10098). A merge refused
#     because the head moved exits 0. With the head unmoved, GitHub's own
#     server error earns one more try at the same head, and that try's answer
#     is the one read from here. One refused with the head unmoved is a
#     real failure, explained and red, unless GitHub's text says the head
#     branch is out of date: then the branch is updated from the base once per
#     base tip, one note says so, and the step exits 0 without merging. That
#     update waits for a review the same way as step 6's.
#  8. Last of all, after every other after-merge write, runs
#     scripts/branch_cleanup.py on the merged branch. No merge call carries
#     --delete-branch: deleting a branch through the API makes GitHub close
#     every open pull request based on it. The cleanup retargets each of them
#     onto the merged pull request's own base, confirms each by reading it
#     back, and deletes the branch only once every one is confirmed, or at
#     once when there is none. A failed retarget keeps the branch and is said
#     on the dependent pull request and its card. Nothing it does can fail
#     the step: the merge has landed.
#
# Before each of its four server-side merges — the fork refresh's and the
# current-main refresh's update-branch (one PUT, step 6), the out-of-date
# update's (step 7) and the merge itself — it asks
# scripts/server_merge_check.py through server_merge_guard (DRE-10897).
# `declined`, a declared drawing changed on both sides or a compare at
# GitHub's 300-file cap, makes none of them: it logs the reader's
# `server-merge:` line, gives the merge slot back where the current-main rule
# is on, and dispatches Agent Fix, whose conflict round merges by the
# declaration, or, on a Dependabot branch, posts one note per head. `unknown`
# makes none and dispatches nothing. `clear` goes on as before.
#
# The merge method is read off the head branch, once, into MERGE_METHOD, and
# both merge calls (the first try and the one retry) use it. A proof
# record's branch, `agent/DRE-<n>-proof-record` as proof_record.proof_record_branch
# reads it, merges with --squash, so no commit on the branch, and no name in
# one, lands on the base: only the squash commit does. Every other branch
# merges with --merge, so the TDD split commits stay visible on the base.
# The script asks that reader and restates no branch rule. A record's method
# then follows the repository's own allow_squash_merge setting, read once:
# where it is false GitHub refuses every squash, so the record merges with
# --merge instead. That gives up nothing the squash was for, because the name
# hazard it closes is a public repository's, and the repository that turns
# squash off (agent-bureau) is private. A setting that cannot be read keeps
# --squash, and a refusal stays loud.
#
# No note carries verdict-shaped text, so none passes for an approval or wakes
# the gate's own comment trigger.
#
# ==== Incident history ====
#
# One note per card, in the order each card's first commit reached `main`.
# Where a later card changed what an earlier one did, the note states what
# holds now and names the cards that got it there.
#
# DRE-1990 (2026-07-09). A verdict counts only for the head it reviewed. The
#   merge itself is pinned to that head too (DRE-2117).
# DRE-1992 (2026-07-10). The merge rules moved out of this shell into
#   merge_gate.py, which this script only feeds. The check runs come from the
#   REST API, since `gh pr checks` needs the actions:read the qa-bot App
#   deliberately lacks.
# DRE-1994 (2026-07-10). CI green leaves out the review runs by VERIFIED
#   ORIGIN, never by name: a job calling itself "sneaky-review" still counts.
#   The runs listing says which workflow file produced each check suite, and
#   merge_gate.py drops only the check runs in a suite of qa-review.yml or
#   pr-review.yml. The listing needs actions:read, so WORKFLOW_TOKEN reads it.
# DRE-1927 (2026-07-11). repair/* branches, the red-main auto-repair pull
#   requests, merge here on the same terms as agent/*.
# DRE-2037 (2026-07-11). An update-branch by the qa-bot fires `synchronize` as
#   the qa-bot, which qa-review.yml and verify.yml admit; the workflow's own
#   token would fire nothing. That is why both branch updates, the fork
#   refresh and the out-of-date update (DRE-6195), run on GH_TOKEN.
# DRE-2039 (2026-07-11). Dependabot pull requests (dependabot/*) merge here,
#   minor and patch bumps only. The author is compared in REST's spelling,
#   the literal `dependabot[bot]`; since Stage 2 #19 it comes from the one
#   `gh pr view`, whose `app/<slug>` rendering of a bot is spelled back to
#   `<slug>[bot]`. The semver level is the update-type trailer in the commits,
#   or, when the commits carry none, the pull request's own diff: on a
#   dependabot/* branch the gate reads `pulls/<n>/files` and proves each
#   requirement or image tag stays inside its major (DRE-9525). An unreadable
#   record leaves the gate waiting. A major or an unprovable level is `human`:
#   one note, never a merge. The fix agent is never sent to a Dependabot
#   conflict; Dependabot rebases its own.
# DRE-2056 (2026-07-12). In the self-host repo agent-fix.yml is the reusable
#   workflow, workflow_call only, so dispatching it answers 422 (which the
#   `|| true` swallowed). There the conflict arm dispatches self-agent-fix.yml,
#   the resolution reconcile.fix_workflow() makes for the sweep.
# DRE-2117 (2026-07-16). The merge carries --match-head-commit for the head
#   every condition was evaluated against, so a push since makes GitHub refuse
#   it (405) rather than merge a head the critic never reviewed: the DRE-1990
#   skew at the last step. A refusal with the head moved, or unverifiable,
#   exits 0 and the new head's events re-run the gate; with the head unmoved
#   it is a real failure and the run goes red.
# DRE-2121 (2026-07-16). UNKNOWN mergeability is GitHub computing it lazily,
#   not a conflict; reconcile owns the re-read poll.
# DRE-2340 (2026-08-10). A verdict binds to the pull request's CONTENT.
#   merge_gate.py computes a content id from the files[] of the compare
#   record, which is passed whole, so a verdict survives a base merge that
#   touches nothing the pull request changes. A failed compare read is `{}`:
#   no content id, no carry, and a stale verdict needs a fresh review. A carry
#   posts one note, keyed on the note's own ASCII marker plus the content id;
#   the verdict comment carries the bare id too, so matching on it alone would
#   always read as posted. Its once-only check still reads the comments
#   fetched earlier rather than re-reading late like gate_note.py; the per-PR
#   concurrency group keeps two evaluations of one pull request from
#   overlapping. On 2026-08-10 an absent `carried=` line made grep exit 1,
#   killed the step under pipefail before any arm ran, and took the fleet's
#   gate down from 02:46:16. Every optional field is read with `|| true` since.
# DRE-2426 (2026-08-13). The branch set is the one
#   reconcile.PIPELINE_BRANCH_PREFIXES holds, and
#   tests/test_pipeline_ownership.py fails if they differ. Eight hand-copied answers to that question stranded
#   four pull requests for ten hours.
# DRE-2508 (2026-08-18). The `human` note goes through scripts/gate_note.py,
#   not a grep over the comments fetched earlier: two evaluations of one pull
#   request both read before either wrote, and both posted (bureau-pipeline
#   #157, 2026-08-17). gate_note.py reads as late as it can, posts, keeps the
#   earliest note, and counts only the gate's own login, so a person quoting
#   the marker cannot silence it. Every note added since posts through it.
# DRE-2416 (2026-08-20). A conflict is condition 0 of merge_gate.py, fed
#   GitHub's mergeStateStatus, and the `conflict` arm dispatches the fix agent:
#   `update-branch` cannot resolve a textual conflict, and the fix agent's
#   merge moves the head, so a fresh review follows. The shell used to branch
#   on mergeability itself. A branch only behind its base is no longer
#   refreshed or held: the compare record's status is a behind/ahead note and
#   gates nothing. The gate still makes two branch writes: the fork refresh
#   (DRE-4912) and the update on GitHub's out-of-date refusal (DRE-6195).
# DRE-2777 (2026-08-27). bot/standards-sync, the nightly dreadnought-standards
#   regeneration, merges here card-less like dependabot/*: a nightly job has no
#   card of its own, and a fixed id would have linear-sync re-close a long-done
#   card every night.
# DRE-2681 (2026-08-28). `?per_page=100` alone is the unpaginated defect with
#   a higher ceiling, so the comments read paginates (DRE-4139).
# DRE-3138 (2026-09-05). reconcile.py refreshes a stale merge ref with the same
#   loud update-branch write the fork refresh makes.
# DRE-3467 (2026-09-09). GitHub will not merge a draft ("Pull Request is still
#   a draft"), and PR #323 was decided `merge` twice and went red twice. The
#   draft flag is read from GitHub and handed to condition 4, with no
#   `|| true`: an unreadable draft state kills the step, because defaulting to
#   "not a draft" would re-arm the failure.
# DRE-3879 (2026-09-15). The CEO added two scheduled jobs' own branches as
#   literals (signed console answer), never `bot/*`, which would hand
#   auto-merge to any branch later named that way. Both left with their jobs:
#   the weekly catalog snapshot's (DRE-6049, 2026-10-07) and the daily split
#   ledger's (DRE-6056), once the planner derived the ledger at plan time.
# DRE-4139 (2026-09-17). The comments are read on every page, with
#   `--paginate --slurp`, and merge_gate.py flattens the per-page arrays.
#   Unpaginated, the read saw only the OLDEST 30, so past thirty comments no
#   new verdict entered the window and the run still reported success:
#   agent-bureau#2588 was stranded with APPROVE and PASS on a green head.
#   --slurp buffers, so a failure mid-pagination yields nothing and the `[]`
#   substitute reads as "no verdicts yet", never as a partial record. The
#   carry note's check reads the same record, so it sees every page too.
# DRE-4407 (2026-09-20). The run echoes a `bureau-card` line, so a run GitHub
#   records on `main` names its card; qa-review.yml says why. Only the echoed
#   line: this job's name is a check-run name the reconcile sweep and branch
#   protection read. The echo is the one line here carrying the marker with
#   its colon: tests/test_dispatched_run_names_its_card.py runs this file up
#   to the first such line, and a comment carrying it would end the run there.
# DRE-4486 (2026-09-21). Four times an Agent Fix run finished after the merge
#   and pushed onto a branch that had already merged. stranded_fix.py reads
#   which pull requests have a fix run queued or running, and condition F
#   waits on this one's. An unreadable lane is written into the record and
#   waited on, never read as idle. The why is
#   architecture/decisions/adr-stranded-fix-after-merge.md.
# DRE-5045 (2026-09-27). The runs listing also shows a CI run queued with no
#   jobs yet, so condition 1 waits while any non-review workflow run on the
#   head is unfinished. A failed listing writes `{"readable":false}`, never an
#   empty list.
# DRE-4103 (2026-09-28). On 2026-09-16 the gate merged an approved pull request
#   whose branch carried two open pull requests under REQUEST_CHANGES, and
#   GitHub marked those merged too. stacked_prs.py reads every open pull
#   request and the thread of each whose head this branch carries, and
#   condition S holds. The stack note names the blocking set in its marker, so
#   a changed set posts again and an unchanged one does not. An unreadable
#   record holds: a blip is never "no other open pull requests".
# DRE-10751 (2026-12-15). GitHub's compare lists at most 250 commits, so a
#   longer branch held on UNKNOWN forever (DeltaSolv #304, 305 commits,
#   2026-12-14). The gatherer is handed the head and, on a truncated record
#   only, asks once per other open pull request whether its head is an
#   ancestor of this one; condition S decides on those answers, and a note=
#   line says how many reads it cost — never the reason, the hold note's
#   marker, which must not change between wakes on one head. A failed read
#   holds.
# DRE-4341 (2026-09-28). code_owner_hold.py reads the base branch's rules,
#   this pull request's reviews and CODEOWNERS, and condition O holds while a
#   required code-owner review is missing. GitHub's refusal becomes one note
#   per head naming who must approve which folders, and the card parks in
#   Green Light once, where the calling stub wakes the gate on a review. A
#   failed read is UNKNOWN, which merges as before and stays loud if GitHub
#   refuses. Once the review lands (`code_owner_review=met`) the card goes back
#   to In Review, but only one carrying the gate's own hold marker. A real
#   merge failure runs `code_owner_hold.py explain`, so the medic diagnoses
#   from facts.
# DRE-4912, DRE-5070 (2026-09-29). Merging a branch that is behind can fork
#   `main` when both added a file under the same order-sensitive path. The fork
#   refresh is one of the gate's two branch writes (DRE-6195 is the other), and
#   not the freshness rule DRE-2416 retired. What `main` gained since the merge base is read only when the
#   branch is behind and the repo declares .github/bureau/merge-recheck.json,
#   so a current head or an undeclared repo costs no call; a failed read is
#   `{}`, answered `wait`. The refresh module rules on that, the compare
#   record and the receipts (the comments, flattened; unflattenable is
#   `unreadable`, so it waits rather than refresh twice). It exits 2 on an
#   unreadable compare record, which reads as `wait`; any other failure is red.
#   `refresh` updates the branch under the qa-bot token with
#   `expected_head_sha`, so a push since the read is a 422, not an update of an
#   unevaluated head, then posts one note keyed on the base tip. A refused
#   update posts nothing and the next evaluation decides again. A crash
#   between the two leaves a moved head and no note, and the next evaluation
#   reads `behind_by: 0` and goes on to CI's answer. Refresh and wait exit
#   before the card moves: neither is a merge.
# DRE-5228 (2026-10-01). Every hold now says so on the pull request. A verifier
#   FAIL, a critic REQUEST_CHANGES, a stale or unbound verdict or an unreadable
#   stack used to fall through to the merge guard: a green run and nothing on
#   the thread. The stack and code-owner holds already spoke, so one note goes
#   up for a hold carrying neither line, through gate_note.py, quoting
#   merge_gate.py's `reason=` verbatim. No reason carries verdict-shaped text
#   (tests/test_merge_gate_hold_note.py pins it). The marker is the head and
#   the reason, since gate_note.py treats a note as posted when its first line
#   opens with the marker, and a head-only marker would match a note for
#   another reason. That match also wants a word boundary after the marker
#   (merge_gate.opens_with_marker), so the marker drops trailing non-word
#   characters (the stack-UNKNOWN reasons end `(DRE-4103)`) while the note's
#   first line keeps them. A failed post leaves the hold standing; the next
#   wake retries. The same card made the gate wake on the Verifier's verdict
#   as well as the critic's (the job's `if:` in merge-gate.yml).
# DRE-2810, DRE-3130, DRE-5230 (2026-08-29 to 2026-10-01). The cost of that hold note is bounded. On a
#   stub that keys Agent Fix's concurrency group on the commenter's login, the
#   note queues a fix run that skips at its job gate, and GitHub keeps one
#   pending run per group, so it can evict a verdict-triggered fix run still
#   pending (DRE-2810). gate_note.py posts once per marker, so that is at most
#   one eviction per head and reason: once per critic rejection or verifier
#   FAIL, never per wake. The sweep's standing-verdict route re-dispatches an
#   evicted run twenty minutes after the verdict, for a critic rejection
#   (DRE-3130) and for a verifier FAIL (DRE-5230). A stub keying the group on
#   the comment body queues the note's run alone and evicts nothing.
# DRE-5383 (2026-10-02). The step's `run:` block moved into this file,
#   unchanged line for line. While it was a block, a single Actions
#   expression in it made Actions compile all of it into one format()
#   expression with a 21,000-character ceiling
#   (tests/test_workflow_expression_budget.py), and DRE-4407 and DRE-5045
#   trimmed their comments to fit. DRE-4486 moved every github.repository and
#   github.token expression into the step's env, and DRE-4103 moved the last
#   one, QA_LOGIN's app-slug derivation. This file holds no expression, so
#   there is no ceiling to trim for.
# Stage 2 #19, #20 (package BP-5, 2026-10-02). The gate woke 3–6 times per
#   head, 67–82% of its runs decided nothing, and each read the same pull
#   request eight times: seven `gh pr view` calls, one per field, and a REST
#   read for the author. Now one `gh pr view` carries all ten fields. Each old
#   read's failure survives: the read itself, and any field a decision is made
#   on, kills the step when absent or null (an unreadable draft state above
#   all, DRE-3467); the body and creation time stay soft (DRE-5511); the author
#   is spelled the REST way (DRE-2039). The re-read after a refused merge is
#   kept on purpose: it asks whether the head moved SINCE the evaluation
#   (DRE-2117), so it must be fresh. And when CI is still running, which is
#   most wakes, merge_gate.py's precheck answers condition 1's wait from the
#   check runs and the runs listing alone, so the run stops after three reads
#   instead of sixteen. It never answers a conflicted or dependabot/* branch,
#   because conditions 0 and D come before condition 1. One thing moves later:
#   releasing a card parked for a code-owner review waits for the next full
#   evaluation. The same package stopped the critic's own completion waking
#   the gate (merge-gate.yml's `if:`).
# DRE-6141 (2026-10-07). Three proof records whose rows read `Not observed.`
#   merged on green CI and the critic's APPROVE, and DRE-5919 closed their
#   cards. On a proof-record branch, proof_record.py gather now finds the one
#   .md file the pull request adds under architecture/proofs/ or
#   architecture/audits/ (`files` joined the one read), reads it at $SHA and
#   hands it over as --proof-record-file; condition P holds a record whose
#   rows are not all met, posted as an ordinary decline note once per head.
#   Off a proof-record branch it reads nothing, so the path to a merge is
#   still nine reads.
# DRE-7949. A `Not met. wording-only:` row is accepted by the critic's
#   verdict alone: condition P reads the `🔎 proof-row-accepted:` lines of
#   the verdict condition 2 bound, and its `html_url`, out of the same
#   /tmp/comments.json — no new read. The line in a comment the qa-bot did
#   not write is the reading run's own, and holds.
# DRE-6195 (2026-10-07). The gate decided `merge` on #785, green and approved,
#   and GitHub refused it: "Head branch is out of date". The head had not
#   moved, so the run went red, and the medic's retry hit the same refusal.
#   That is a rule on the base branch this gate deliberately does not enforce
#   (DRE-2416), and whether it is a strict status check or a ruleset cannot be
#   read with the pipeline's token, so the arm keys on GitHub's text, not the
#   cause. The merge's stderr goes to a file, still echoed to the log, and on
#   that text with the head unmoved the gate updates the branch from the base
#   under the qa-bot token with `expected_head_sha`, posts one
#   `Merge gate: updated onto <base tip>` note and exits 0. Not a merge: the
#   new head's CI wakes the gate, which evaluates it from the start, and the
#   review carries if the content id holds (DRE-2340). At most one update per
#   base tip, the fork refresh's discipline: the gate's own note for this tip
#   (read from the receipts, gate_note.matching_notes) means GitHub refuses
#   with nothing moved to explain it, and that is a real failure. So is a
#   compare record with no base tip (`{}`), unreadable receipts, and a refused
#   update, whose text goes to the log for the medic. Any other refusal text
#   with the head unmoved is a real failure as before, and a branch that is
#   behind but accepted still merges as it stands: the compare status is
#   never the trigger.
# DRE-6242 (2026-10-08). The sandbox gate decided `merge` on bureau-harness
#   #3556, green and approved, and GitHub answered the merge with its own
#   server error: "Something went wrong while executing your query". The head
#   had not moved, so the run went red. Nothing in the sandbox re-runs a red
#   gate, and main's harness waited 1200s for a merge that never came. Now,
#   with the head unmoved, that text earns ONE more merge pinned to the same
#   head after MERGE_RETRY_SECONDS (15 by default). It is a merge only if
#   GitHub accepts it; a second refusal is read by the arms below exactly as
#   a first one was, and a second server error is a real failure.
# DRE-6532 (2026-10-10). The check runs were read one page at a time and the
#   gate stopped after the first, which is 30. GitHub answers newest first,
#   so the runs that fall off are the oldest: the CI jobs. On 2026-10-09
#   agent-bureau's `main` commit 21ca627e carried 143, and no pull request
#   head carried more than 23, seven short of the cut. A red job off the
#   page was not in the file, so the gate could read a red head as green.
#   The read now takes every page of 100 in one `gh api --paginate --slurp`
#   call, merge_gate.py and `code_owner_hold.py explain` read the array of
#   pages it writes, and a read that fails on any page still stops the step.
# DRE-6577 (2026-10-10). The critic's APPROVE on bureau-pipeline #904 woke
#   the gate and an Agent Fix run in the same second, as every comment does.
#   The fix run skips itself on an APPROVE, ten seconds later; the gate's
#   lane read landed first, saw it queued, and answered condition F's wait
#   (DRE-4486). A skipped run pushes and posts nothing, so nothing woke the
#   gate again, and the pull request sat approved and green for 100 minutes
#   until a person dispatched the gate. Now a condition F wait is looked at
#   again inside the same run, FIX_LANE_RECHECK_SECONDS apart and at most
#   FIX_LANE_RECHECK_CEILING_SECONDS in all. Only the lane is re-read, so
#   only condition F can change the answer, and the merge stays pinned to
#   the evaluated head. A fix run still queued or running at the ceiling,
#   or a lane still unreadable, ends in today's wait. Nothing is posted: a
#   comment would wake both workflows and start the same race again.
# DRE-6871, DRE-6872 (2026-10-11). bureau-pipeline #871 merged green beside a
#   test `main` had gained since its last test run, naming a file it
#   changed: each side passed its own CI, and the pair never ran together.
#   With `"recheck_new_tests": true` in the declaration, and the branch
#   behind, the fork-refresh block also reads what `main` gained since the
#   pull request's last test run began. The anchor is `merge_gate.py
#   last-test-run` over the runs listing already read: the newest
#   `pull_request` run at a non-review path, so a review run created later on
#   `edited` never moves it. Its record does not name `main`'s tip, so the tip
#   at its `created_at` is read, then the compare from it to `main`, handed
#   over as --since-run-file. A head with no test run is
#   `{"no_test_run": true}`, which merges as today; a failed read is `{}`,
#   which waits. The key off or absent reads nothing more. On `rule=new-tests`,
#   read by its key because `prefix=` is empty there, the same pinned update
#   runs and the note is `Merge gate: refreshed for new tests onto <tip>`,
#   the receipt that holds the rule to one refresh per pull request.
#
# DRE-6966 (2026-10-11). bureau-pipeline #1032 merged without the refresh the
#   rule owed it. The tip was read as the newest-dated commit `main` held
#   before the run began, and #1029, merged during the run, had a branch
#   commit written before it: that commit was read as the tip, and #1029's
#   own change to scripts/reconcile.py dropped out of the comparison. The tip
#   is now `merge_gate.py tip-at` over `main`'s commit listing, walked on its
#   first-parent line, where every commit is a merge into `main` or a direct
#   push. `sha=none` keeps `{}`, which waits.
#
# DRE-7026 (2026-10-12). The sandbox gate woke on the critic's APPROVE on
#   bureau-harness #4440, green, and its one read of the pull request answered
#   DRE-6242's server error. The step died before deciding anything, and
#   main's harness waited 1200s for the merge. That text on the one read now
#   earns ONE more read, the same read, after READ_RETRY_SECONDS (15 by
#   default). GitHub's error still goes to the log. Any other failure, and a
#   second failure of any kind, kills the step as before.
# DRE-7209 (2026-10-13). bot/onboard, the onboarding process's routing pull
#   requests here and in agent-bureau, merges here card-less on the same
#   terms, as a second literal — never `bot/*`.
# DRE-7577 (2026-10-19). bot/test-durations, the nightly Pipeline Tests run's
#   re-measured config/unit-test-durations.json, merges here card-less on the
#   same terms, as a third literal — never `bot/*`.
# DRE-8658 (2026-11-01). The onboarding process moves to one routing branch
#   per declaration, bot/onboard-<slug> (agent-bureau's DRE-8613), so one
#   stuck onboarding stops blocking the others. The family merges here
#   card-less on the same terms beside the literal bot/onboard, which stays.
#   The case admits bot/onboard-*, and the line after it skips any such
#   branch whose whole name is not ^bot/onboard-[a-z0-9][a-z0-9-]*$, the slug
#   agent-bureau's onboarding.SLUG_RE allows — never `bot/*`.
# DRE-7165 (2026-10-13). On agent-bureau #3741 the Verifier passed 4a26218,
#   the pull request moved to 6b0dbca, and the Verifier's run there declined
#   it as single-system with no UI signal and posted nothing. The gate called
#   the earlier verdict stale and held for a fresh verify that could never
#   come. Now a stale-verifier hold prints `verifier_scope=ask`: the card is
#   read once, and merge_gate.py asks verify_scope.decide with the compare
#   record's files and that card. Out of scope merges with a note; in scope,
#   or an input it could not read, holds and says which.
# DRE-8171 (2026-10-27). Every pull request merged with --merge, so the last
#   four proof records (#1263, #1202, #1191, #1178) landed as two-parent merge
#   commits carrying every commit of their branch, and a record branch whose
#   commits named a person would have put that name on `main` for good. A
#   proof-record branch now merges with --squash (MERGE_METHOD, decided by
#   proof_record.proof_record_branch); the squash commit's message is the
#   branch's messages concatenated, which is why the epic's guard reads
#   commit messages too. The readers that bind to the record still hold on a
#   squash: the proof close binds the APPROVE to headRefOid and reads the
#   record there (DRE-5919, DRE-6141), and proof_release compares the tag with
#   mergeCommit.oid, the squash commit on `main`.
# DRE-8195 (2026-10-27). DRE-8171 read allow_squash_merge off bureau-pipeline
#   only. agent-bureau has it false, so its DRE-7825 record (#4132, all rows
#   met, APPROVE at fcb3bce) was refused at merge in gate run 40597073925 with
#   "Squash merges are not allowed on this repository", and every record there
#   would have gone red the same way. The script now reads the setting once,
#   off the repository it merges in, and a record branch squashes only where
#   it is true; where it is false the record merges with --merge, as before
#   DRE-8171. The log line names the setting and the method. An unreadable
#   setting keeps --squash; every other branch keeps --merge.
# DRE-8503 (2026-10-30). At 4:01 PM PT agent-bureau's gate merged #4373 into
#   agent/DRE-8273-initiatives-contract-pr and #4372 into
#   agent/DRE-7945-composer-at-foot-pr: stacked pull requests, green and
#   approved, merged into other agent branches. #4373's work landed on a
#   branch that then merged on and was deleted, so it never reached the
#   stack and was re-filed as #4383. The repository's default branch is now
#   read once, after the precheck, and handed over with the base as
#   --base-ref and --default-branch; condition B holds a base that is not
#   the default branch, posted as an ordinary decline note once per head.
#   A failed read is empty, which holds as UNKNOWN. The path to a merge is
#   ten reads now, off a proof-record branch. Neither of the gate's
#   two branch writes is reached on that hold, and both are update-branch,
#   which merges the pull request's own base, never the default branch.
# DRE-9123 (2026-11-03). At 7:56 AM PT the gate refreshed agent-bureau #4639
#   and #4641 for new tests. Both new heads were green by about 8:04 with the
#   APPROVE carried and the Verifier's check passed, and no gate run looked at
#   either again: the next look hung on a CI-completion wake those green
#   checks never raised. A person merged both at 9:19. Each branch write's
#   note opens with merge_gate.REFRESH_NOTE_OPENER, and that opener is now the
#   gate's ask to be evaluated again: reconcile.regate_green_unmerged
#   dispatches the gate for the pull request once every check on the new head
#   has finished green, and says so in one line on it. Each write also logs
#   one `regate:` line naming the pull request. The note bodies are unchanged.
# DRE-10733 (2026-12-19). In a prelaunch repo, while main is red and its
#   repair is in flight, only the repair merges (standards/release-stage.md).
#   Once the stage look reads prelaunch, `red_main_hold.py read` reads main's
#   head once and its answer reaches merge_gate.py as --main: red waits every
#   pull request but a repair/ one, and unknown gates it as live. A red-main
#   wait posts one held note per head and main sha. A later evaluation that
#   decides anything else posts one lifted note naming why. While a held note
#   stands for the head, the stage and main are read on every evaluation, an
#   it. A merge decided with no stage asks for one too (`stage=ask`), so an
#   approval that lands before any hold meets it as well. A stage read that
#   failed is gated as live, and the lifted note says it was not read. The
#   Actions half of the read is made as WORKFLOW_TOKEN: the qa-bot App has no
#   Actions access.
# DRE-10712 (2026-12-19). DeltaSolv #245 and #246 were each green against
#   main at T; #245 merged, and #246 merged onto T plus #245 untested. Where
#   a repo writes `"require_current_main": true`, every decision=merge on any
#   branch here claims the repo's merge slot (merge_slot.py) before the
#   currency read, and the compare record is read AGAIN after the claim — the
#   merge pins the head, never the base. Held by another: one waiting note
#   per head. Behind: rule 7 refreshes it with one `testing against main`
#   note, holding the slot. Current: merge, release, one sweep wake, then the
#   after-merge writes. A holder whose checks then fail against main
#   (`clash`) is held with a note and gives the slot up; so does a hold, a
#   person's call, a conflict and a red-main wait. Every give-back fires one
#   repository_dispatch `reconcile`, reason `merge-slot`. Each evaluation
#   prints one `current-main:` line. Off, the gh calls are today's
#   (tests/test_merge_gate_current_main_wiring.py). The why is
#   architecture/decisions/adr-merge-on-current-main.md.
# DRE-10780 (2026-12-21). On 2026-12-14 DeltaSolv #331 merged at 4:42:56 PM
#   PT with --delete-branch, and its branch was deleted two seconds later
#   while it was still #348's base. Deleting a branch through the API does
#   not retarget the pull requests based on it: GitHub closed #348 unmerged
#   (`base_ref_deleted`), stranding its review, fix commits and card. The
#   merge calls carry no --delete-branch now. The last step of merged() runs
#   scripts/branch_cleanup.py, which retargets every open pull request based
#   on the merged branch onto $BASE, confirms each, and deletes the branch
#   only then. A failed retarget keeps the branch, with one
#   `Merge gate: kept` line on the dependent and one `⛓️ retarget-failed:`
#   comment on its card, never on the merged pull request.
# DRE-10897 (2026-12-22). GitHub's server-side merge settles a declared
#   drawing both sides changed line by line, the loss conflict_paths.py
#   (DRE-10607) exists to prevent, and none of the gate's four server-side
#   merges read the declaration. Each now calls server_merge_guard right
#   before it, the script's one call of server_merge_check.py (DRE-10895);
#   the two branch updates ask about a review before that (DRE-14311). A declined one is
#   left to the conflict round, which merges in a checkout by the
#   declaration: the fix loop reads `declined` as DIRTY (DRE-10896). The slot
#   is released before that dispatch, because the round's merge commit has
#   the recorded head as its first parent and would keep holding it. Once the
#   round has merged the base in, nothing is changed on both sides and the
#   next evaluation merges as before. Off a declaration, each guarded point
#   costs one read, and one evaluation reaches at most two.
# DRE-11687 (2026-12-24). Some work must be tried by hand, or read by someone
#   outside, before it merges. A draft is not a hold by itself: the sweep
#   marks a dead build's draft ready, and a draft that could not be made left
#   nothing in the way. So a card's label holds here, in a prelaunch repo and
#   a live one, until a person's account marks the pull request ready. It is
#   asked only once the gate has decided to merge, one Linear read and, for a
#   labeled card, one GitHub read. The sweep then makes the draft.
# DRE-14311 (2026-12-29). A branch update makes a new commit, and that cuts off
#   the review running on the old one: the reading is lost, and a whole new
#   round follows. So review_goes_first asks review_running.py before each of
#   the two updates, and only a clear "no" goes on. It comes before
#   server_merge_guard, because a declined guard sends the fix agent, whose
#   commit would cut the review off as well. The guard before the merge itself
#   is unchanged: no branch is updated there, and an approved pull request
#   doesn't wait for a second review.

set -euo pipefail

# The two acts' tags (DRE-10719), ADOPTED: each is the per-head idempotency
# key of its note, `<tag> @<head>` — gate_note.py's marker, counted before it
# posts, so a second wake on a merged head posts nothing twice.
PRELAUNCH_MERGE_TAG=merged-before-review
STAGE_CHANGE_TAG=stage-changed
# The note a merge that skipped the review leaves, once per head (DRE-10719).
prelaunch_note() {
  local tag=$PRELAUNCH_MERGE_TAG
  if [ "${REVIEW_FIRST:-}" = no-serious-fault ]; then
    printf '%s @%s — merged on its green build after a review that names no serious fault, because %s is prelaunch (standards/release-stage.md).\n\n%s\n' \
      "$tag" "$SHA" "$REPO_FULL" \
      "The review's findings become one follow-up card, which blocks nothing." \
      > /tmp/prelaunch-body.md
  else
    printf '%s @%s — merged on its green build without waiting for review, because %s is prelaunch (standards/release-stage.md).\n\n%s\n' \
      "$tag" "$SHA" "$REPO_FULL" \
      "The review follows after the merge. If it asks for changes, its findings become one follow-up card, which blocks nothing." \
      > /tmp/prelaunch-body.md
  fi
  python3 .bureau-pipeline/scripts/pipeline_act.py receipt prelaunch-merge \
    --body-file /tmp/prelaunch-body.md --out /tmp/prelaunch-note.md || return 1
  python3 .bureau-pipeline/scripts/gate_note.py \
    --repo "$REPO_FULL" \
    --pr "$PR" \
    --author "$QA_LOGIN" \
    --marker "$tag @$SHA" \
    --body-file /tmp/prelaunch-note.md
}
# A merged change to the stage mark, announced on the pull request and on its
# card (DRE-10719). The two sides are the ones read before the decision.
announce_stage_change() {
  local tag=$STAGE_CHANGE_TAG
  python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import merge_gate, release_stage
def text(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return None
said = release_stage.announcement(sys.argv[2], release_stage.read(text(sys.argv[3])), release_stage.read(text(sys.argv[4])))
print(sys.argv[1] + " @" + sys.argv[5] + " — " + " ".join(merge_gate.without_verdict_markers(said).split()))' \
    "$tag" "$REPO_FULL" /tmp/release-before.json /tmp/release-after.json "$SHA" > /tmp/stage-body.md || return 1
  python3 .bureau-pipeline/scripts/pipeline_act.py receipt stage-change \
    --body-file /tmp/stage-body.md --out /tmp/stage-note.md || return 1
  python3 .bureau-pipeline/scripts/gate_note.py \
    --repo "$REPO_FULL" \
    --pr "$PR" \
    --author "$QA_LOGIN" \
    --marker "$tag @$SHA" \
    --body-file /tmp/stage-note.md \
    || echo "the stage announcement did not post on the pull request — the merge stands"
  if [ -n "$CARD" ]; then
    python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" --body-file=/tmp/stage-body.md --act=stage-change \
      || echo "the stage announcement did not post on $CARD — the merge stands"
  fi
}
# The merged path, from the merge or from its one second try (DRE-6242).
# Nothing after the merge can fail the step: it has merged.
merged() {
  cat /tmp/merge-error.txt >&2
  echo "merged PR #$PR"
  # The slot is given back and the sweep woken BEFORE any after-merge write
  # (DRE-10712), so a slow or failed note never keeps the next pull request
  # waiting.
  if [ "$CURRENT_MAIN" = on ]; then
    echo "merge slot: release after the merge — slot=$(slot_release)"
    sweep_wake
    CM_LINE="merged PR #$PR at main $(tip_of /tmp/compare.json)"
  fi
  MERGED_HOW="CI green + critic APPROVE"
  [ "$SKIPPED_REVIEW" = yes ] && MERGED_HOW="CI green, prelaunch: merged before the review"
  [ "$SKIPPED_REVIEW" = yes ] && [ "${REVIEW_FIRST:-}" = no-serious-fault ] \
    && MERGED_HOW="CI green + a review that names no serious fault"
  # A set's member finished again (DRE-12939): the run that stopped may have told its card.
  if [ "${MERGE_SET_AGAIN:-}" = yes ] && [ -n "$CARD" ] && [[ "$(python3 .bureau-pipeline/scripts/linear_ops.py \
      count-comments "$CARD" "🔀 Auto-merged by qa-bot: $MERGED_HOW. PR: $PR_URL" 2>/dev/null)" =~ ^[1-9] ]]; then
    echo "$CARD was told already"
  elif [ -n "$CARD" ]; then
    python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" \
      "🔀 Auto-merged by qa-bot: $MERGED_HOW. PR: $PR_URL" || true
  fi
  if [ "$SKIPPED_REVIEW" = yes ]; then
    prelaunch_note || echo "the prelaunch merge note did not post — the merge stands"
    # Every merge that skipped the review, whatever this run's own read of
    # the comments showed: the filer reads the record and the thread itself,
    # now that the merge has landed, so a verdict posted between that read
    # and the merge is filed here (DRE-10717, DRE-10732 is the backstop).
    python3 .bureau-pipeline/scripts/review_follow_up.py file \
      --repo "$REPO_FULL" --pr "$PR" --qa-login "$QA_LOGIN" \
      || echo "the review follow-up failed (exit $?) — the merge stands; the review's own step and the merged-review backstop read this pull request again"
  fi
  if [ "$STAGE_CHANGE" = yes ]; then
    announce_stage_change || echo "the stage announcement could not be composed — the merge stands"
  fi
  # The merged branch, LAST (DRE-10780): its dependents are retargeted onto
  # $BASE and confirmed before the branch is deleted, so GitHub closes none
  # of them. Its reads wait seconds apart, so it comes after the slot, the
  # wake and every note, and holds back none of them.
  python3 .bureau-pipeline/scripts/branch_cleanup.py \
    --repo "$REPO_FULL" --pr "$PR" --branch "$BRANCH" --base "$BASE" \
    --author "$QA_LOGIN" --wait-seconds "${BRANCH_CLEANUP_WAIT_SECONDS:-5}" \
    || echo "the branch cleanup failed (exit $?) — the merge stands, and $BRANCH stays"
  exit 0
}

# A set of pull requests (DRE-12939, scripts/merge_set_run.py) runs this script again
# for each member. `check` stops at the decision and changes nothing. `finish` runs
# what follows a merge, from what `check` left in MERGE_SET_FACTS. The set's leader
# holds the slot and it is given back once for them all, so CURRENT_MAIN is off here.
MERGE_SET_MODE=${MERGE_SET_MODE:-}
if [ "$MERGE_SET_MODE" = finish ]; then
  . "$MERGE_SET_FACTS"
  CURRENT_MAIN=off
  : > /tmp/merge-error.txt
  . .bureau-pipeline/scripts/merge_set_steps.sh
  set_member_moves_its_card
  merged
fi

# ONE read of the pull request (Stage 2 #19). No fallback: a failed read kills
# the step, as each of the eight reads it replaces did. GitHub's own server
# error is not an answer about the pull request: one more read, the same read,
# and any second failure kills the step (DRE-7026).
if ! gh pr view "$PR" --json headRefName,state,mergeStateStatus,isDraft,headRefOid,baseRefName,body,createdAt,author,url,files,isCrossRepository > /tmp/pr-view.json 2>/tmp/pr-view-error.txt; then
  cat /tmp/pr-view-error.txt >&2
  grep -qF 'Something went wrong while executing your query' /tmp/pr-view-error.txt || exit 1
  echo "GitHub answered the read with its own server error — reading once more"
  sleep "${READ_RETRY_SECONDS:-15}"
  gh pr view "$PR" --json headRefName,state,mergeStateStatus,isDraft,headRefOid,baseRefName,body,createdAt,author,url,files,isCrossRepository > /tmp/pr-view.json
fi
# A field a decision is made on: absent or null kills the step, never an empty value (DRE-3467).
pr_field() {
  jq -r --arg f "$1" 'if .[$f] == null then empty else .[$f] | tostring end' /tmp/pr-view.json | grep . \
    || { echo "the pull request record carries no $1 — stopping (fail-closed)" >&2; return 1; }
}
BRANCH=$(pr_field headRefName)
STATE=$(pr_field state)
# A set's own pull request (DRE-12939) goes on when it is closed too: one that landed in
# a run that stopped is finished by the same command.
[ "$STATE" != "OPEN" ] && ! { [ "$BRANCH" = bot/merge-set ] && [ -z "$MERGE_SET_MODE" ]; } \
  && { echo "PR #$PR is $STATE — nothing to do"; exit 0; }
# Only our own pull requests go on: GitHub says exactly false. A blank is not an answer.
[ "$(python3 .bureau-pipeline/scripts/card_pr.py whose < /tmp/pr-view.json)" = ours ] \
  || { echo "not our own pull request — nothing is merged"; exit 0; }
# A set's own is landed or taken apart by merge_set_run.py, and nothing below ever runs for it. A
# failure stops the step, and the sweep asks again.
if [ "$BRANCH" = bot/merge-set ] && [ -z "$MERGE_SET_MODE" ]; then
  . .bureau-pipeline/scripts/merge_set_steps.sh
  land_the_set
  exit 0
fi
# The pipeline's own branches, as literals (DRE-2426 keeps this set and reconcile's one).
case "$BRANCH" in agent/*|repair/*|dependabot/*|bot/standards-sync|bot/onboard|bot/onboard-*|bot/test-durations) ;; *) echo "not an agent branch — skip"; exit 0;; esac
# The one family, per-slug onboarding: the suffix must be a slug (DRE-8658).
case "$BRANCH" in bot/onboard-*) [[ "$BRANCH" =~ ^bot/onboard-[a-z0-9][a-z0-9-]*$ ]] || { echo "not an agent branch — skip"; exit 0; };; esac
CARD=$(printf '%s' "$BRANCH" | grep -oiE 'DRE-[0-9]+' | head -1 | tr '[:lower:]' '[:upper:]' || true)
# The ECHOED line only: this job's name is a check-run name (DRE-4407).
if [ -n "$CARD" ]; then echo "bureau-card: $CARD"; fi

# Condition 0; UNKNOWN is GitHub still computing, not a conflict (DRE-2416, DRE-2121).
MSTATE=$(pr_field mergeStateStatus)

# No fallback, on purpose: an unreadable draft state kills the step (DRE-3467).
IS_DRAFT=$(pr_field isDraft)

SHA=$(pr_field headRefOid)
BASE=$(pr_field baseRefName)
# REST's spelling (DRE-2039): gh renders a bot `app/<slug>`; a person's login holds no slash.
AUTHOR=$(jq -r '.author as $a | ($a.login // empty) | if startswith("app/") then ltrimstr("app/") + "[bot]" elif ($a.is_bot == true and (endswith("[bot]") | not)) then . + "[bot]" else . end' /tmp/pr-view.json | grep .) \
  || { echo "the pull request record names no author — stopping (fail-closed)" >&2; exit 1; }
PR_URL=$(jq -r '.url // ""' /tmp/pr-view.json 2>/dev/null || true)

# REST check runs, not `gh pr checks`, which needs actions:read (DRE-1992).
# Every page; a failed read on any page stops the step (DRE-6532).
gh api --paginate --slurp "repos/$REPO_FULL/commits/$SHA/check-runs?per_page=100" > /tmp/check-runs.json
# The workflow's own token; a blip is the unreadable marker (DRE-1994, DRE-5045).
GH_TOKEN="$WORKFLOW_TOKEN" gh api "repos/$REPO_FULL/actions/runs?head_sha=$SHA&per_page=100" > /tmp/workflow-runs.json 2>/dev/null \
  || echo '{"readable":false}' > /tmp/workflow-runs.json
REVIEW_WORKFLOWS=".github/workflows/qa-review.yml,.github/workflows/pr-review.yml,.github/workflows/scenario-run.yml"

# The current-main switch (DRE-10712): `"require_current_main": true` in the
# repo's declaration, read from the checkout with the rule's own reader. It
# is no GitHub call, so a repo without the switch makes no new read and no
# new write. `unreadable` merges nothing.
CURRENT_MAIN=off
if [ -f .github/bureau/merge-recheck.json ]; then
  CURRENT_MAIN=$(python3 .bureau-pipeline/scripts/order_sensitive_refresh.py current-main \
    --declaration-file .github/bureau/merge-recheck.json 2>/dev/null \
    | grep -m1 '^current_main=' | cut -d= -f2- || true)
  case "$CURRENT_MAIN" in on|off) ;; *) CURRENT_MAIN=unreadable ;; esac
fi
# Every evaluation in a switched-on repo prints exactly ONE `current-main:`
# line, on its way out, whichever exit it takes; each path sets CM_LINE.
CM_LINE=
current_main_line() {
  [ "$CURRENT_MAIN" = off ] || echo "current-main: ${CM_LINE:-waiting — no decision was reached}"
}
trap current_main_line EXIT
if [ "$CURRENT_MAIN" = unreadable ]; then
  CM_LINE="waiting — .github/bureau/merge-recheck.json could not be read, so whether this repo merges on the latest main is unknown; nothing merges"
  exit 0
fi
# The merge slot (DRE-10711): its one reader and writer, and the three acts
# this script makes around it. None runs with the switch off.
SLOT_SCRIPT=.bureau-pipeline/scripts/merge_slot.py
# Gives the slot back when this pull request holds it; prints released,
# not-held or unreadable — merge_slot.py decides which, never this script.
slot_release() {
  python3 "$SLOT_SCRIPT" release --repo "$REPO_FULL" --pr "$PR" 2>/dev/null \
    | grep -m1 '^slot=' | cut -d= -f2- || echo unreadable
}
# The sweep wake: one repository_dispatch of type `reconcile` with the
# sweep's scoped reason, reconcile.MERGE_SLOT_REASON (DRE-10713). It names no
# workflow file: every workflow on the default branch that takes the event
# starts. A failed wake is logged and never fails the step — the sweep's own
# */15 cron runs the same hand-off.
sweep_wake() {
  if printf '%s' '{"event_type": "reconcile", "client_payload": {"reason": "merge-slot"}}' \
      | gh api --method POST "repos/$REPO_FULL/dispatches" --input - >/dev/null 2>/tmp/wake-error.txt; then
    echo "merge slot: the sweep was woken (repository_dispatch reconcile, reason merge-slot)"
  else
    echo "merge slot: the sweep wake failed — $(head -c 300 /tmp/wake-error.txt | tr '\n' ' ')— the sweep's */15 cron hands the slot on"
  fi
}
# One note through gate_note.py, once per marker; the body is
# /tmp/current-main-note.md. A failed post is logged and the act stands.
current_main_note() {
  python3 .bureau-pipeline/scripts/gate_note.py \
    --repo "$REPO_FULL" \
    --pr "$PR" \
    --author "$QA_LOGIN" \
    --marker "$1" \
    --body-file /tmp/current-main-note.md \
    || echo "the merge slot's note did not post — the next evaluation tries again"
}
# The `base_commit` sha of a compare record — main's tip — or empty.
tip_of() {
  python3 -I -c 'import json, sys; print((json.load(open(sys.argv[1])).get("base_commit") or {}).get("sha") or "")' "$1" 2>/dev/null || true
}
# A `reason=` line's value, or empty; never fails the step.
reason_of() {
  grep -m1 '^reason=' "$1" 2>/dev/null | cut -d= -f2- || true
}

# The clash (DRE-10712): the slot's holder, refreshed onto main, whose
# required checks then failed there. Read before the precheck can stop the
# run, because a red check is exactly what it looks for. It is held with one
# note naming the failing checks and the merges it was tested against, gives
# the slot up, and wakes the sweep so the next pull request goes on.
if [ "$CURRENT_MAIN" = on ] && [ "$MERGE_SET_MODE" != check ]; then
  python3 "$SLOT_SCRIPT" clash --repo "$REPO_FULL" --pr "$PR" --head "$SHA" \
    --check-runs-file /tmp/check-runs.json \
    --workflow-runs-file /tmp/workflow-runs.json \
    --review-workflows "$REVIEW_WORKFLOWS" > /tmp/slot-clash.txt 2>/dev/null \
    || echo 'clash=no' > /tmp/slot-clash.txt
  sed 's/^/merge slot: /' /tmp/slot-clash.txt
  # Its tests were canceled and none failed, so nothing clashed (DRE-13521). It gives the
  # slot up as well, and the run that tests it again brings it back here.
  if grep -qx 'clash=canceled' /tmp/slot-clash.txt; then
    CLASH_CHECKS=$(grep -m1 '^checks=' /tmp/slot-clash.txt | cut -d= -f2- || true)
    CLASH_CHECKS=${CLASH_CHECKS//,/, }
    CLASH_TIP=
    if gh api "repos/$REPO_FULL/compare/$BASE...$SHA" > /tmp/clash-compare.json 2>/dev/null; then
      CLASH_TIP=$(tip_of /tmp/clash-compare.json)
    fi
    HELD_MARK="Merge gate: held — tests canceled against main at ${CLASH_TIP:-a tip that could not be read} @$SHA"
    printf '⏸️ %s — %s canceled, none failed\n\n%s\n' "$HELD_MARK" "$CLASH_CHECKS" \
      "Not merged. This pull request held the merge slot, and its checks were canceled before they finished, so nothing says it is wrong. It gives the slot up and the next pull request goes on. When its checks run again and pass, the merge gate looks at it again." \
      > /tmp/current-main-note.md
    current_main_note "$HELD_MARK"
    echo "merge slot: release after canceled tests — slot=$(slot_release)"
    sweep_wake
    CM_LINE="held PR #$PR — $CLASH_CHECKS canceled, none failed"
    exit 0
  fi
  if grep -qx 'clash=yes' /tmp/slot-clash.txt; then
    CLASH_CHECKS=$(grep -m1 '^checks=' /tmp/slot-clash.txt | cut -d= -f2- | sed 's/,/, /g' || true)
    CLASH_CHECKS=${CLASH_CHECKS:-a required check}
    # main's tip now, from one compare read; a failed read is said, never guessed.
    CLASH_TIP=
    if gh api "repos/$REPO_FULL/compare/$BASE...$SHA" > /tmp/clash-compare.json 2>/dev/null; then
      CLASH_TIP=$(tip_of /tmp/clash-compare.json)
    fi
    # The merges it was tested with: the newest `testing against main` note
    # the gate posted here, read off this pull request's own comments.
    gh api --paginate --slurp "repos/$REPO_FULL/issues/$PR/comments?per_page=100" \
      > /tmp/clash-comments.json 2>/dev/null || echo 'unreadable' > /tmp/clash-comments.json
    CLASHED=$(python3 -I -c 'import json, re, sys
sys.path.insert(0, ".bureau-pipeline/scripts")
import gate_note, merge_gate, order_sensitive_refresh
try:
    rows = merge_gate.flatten_pages(json.load(open(sys.argv[1])))
except (OSError, ValueError, TypeError, AttributeError):
    print("unread"); sys.exit(0)
opener = order_sensitive_refresh.current_main_receipt_marker("").strip()
notes = gate_note.matching_notes(rows, opener, sys.argv[2])
if not notes:
    print("unread"); sys.exit(0)
line = merge_gate.first_line(notes[-1].get("body"))
named = re.findall(r"#([1-9][0-9]*)", line)
print(", ".join("#" + n for n in dict.fromkeys(named)) or "none")' /tmp/clash-comments.json "$QA_LOGIN" 2>/dev/null || echo unread)
    case "$CLASHED" in
      unread) CLASH_WITH="the merges it clashed with could not be read" ;;
      none)   CLASH_WITH="main had gained no merged pull request when it was refreshed, only direct pushes" ;;
      *)      CLASH_WITH="it clashed with $CLASHED, which main gained before it was tested" ;;
    esac
    CLASH_AT=${CLASH_TIP:-a tip that could not be read}
    HELD_MARK="Merge gate: held — failed against main at $CLASH_AT @$SHA"
    printf '⏸️ %s — %s failed; %s\n\n%s\n' "$HELD_MARK" "$CLASH_CHECKS" "$CLASH_WITH" \
      "Not merged. This pull request held the merge slot and was refreshed onto the latest $BASE, and its required checks failed there, so it gives the slot up and the next pull request goes on (DRE-10712). A fix pushed to this branch is evaluated from the start." \
      > /tmp/current-main-note.md
    current_main_note "$HELD_MARK"
    echo "merge slot: release after the clash — slot=$(slot_release)"
    sweep_wake
    CM_LINE="held PR #$PR — $CLASH_CHECKS failed against main at $CLASH_AT"
    exit 0
  fi
fi

# Condition 1's wait from its two records, before any other read (Stage 2 #19).
# A precheck that cannot run is `evaluate`: the full decision answers as before.
python3 .bureau-pipeline/scripts/merge_gate.py precheck \
  --check-runs-file /tmp/check-runs.json \
  --workflow-runs-file /tmp/workflow-runs.json \
  --review-workflows "$REVIEW_WORKFLOWS" \
  --merge-state "$MSTATE" \
  --head-branch "$BRANCH" \
  > /tmp/precheck || echo 'precheck=evaluate' > /tmp/precheck
if grep -qx 'precheck=wait' /tmp/precheck; then
  echo "decision=wait"
  grep -m1 '^reason=' /tmp/precheck || true
  CM_LINE="waiting — $(reason_of /tmp/precheck)"
  echo "stopped before the compare, comment, commit, fix-lane, stack and owner reads"
  exit 0
fi

# The compare record, passed whole; a blip is `{}` and carries nothing (DRE-2340).
gh api "repos/$REPO_FULL/compare/$BASE...$SHA" > /tmp/compare.json 2>/dev/null \
  || echo '{}' > /tmp/compare.json
# The body and createdAt for the What's new: condition (DRE-5511), from the one
# read. Absent, null or unparseable is an empty file and an empty time, never
# omitted flags: either reads as "nothing was read" and the gate decides as
# before. DRE-5576 switches the rule on.
jq -r '.body // ""' /tmp/pr-view.json > /tmp/pr-body.txt 2>/dev/null || : > /tmp/pr-body.txt
CREATED_AT=$(jq -r '.createdAt // ""' /tmp/pr-view.json 2>/dev/null || true)
# Every page, slurped; a failed read is "no verdicts yet" (DRE-4139, DRE-2681),
# and the gate is told, because a prelaunch merge waits on it (DRE-13702).
COMMENTS_ARGS=(--comments-unread)
gh api --paginate --slurp \
  "repos/$REPO_FULL/issues/$PR/comments?per_page=100" \
  > /tmp/comments.json 2>/dev/null \
  && COMMENTS_ARGS=() \
  || echo '[]' > /tmp/comments.json
# A blip is an empty record, and the gate waits on it (DRE-2039).
gh api "repos/$REPO_FULL/pulls/$PR/commits?per_page=100" > /tmp/pr-commits.json 2>/dev/null \
  || echo '[]' > /tmp/pr-commits.json
# A Dependabot pull request's changed files, every page, for condition D's
# second source; read on dependabot/* only. A blip is `[]`, waited on (DRE-9525).
FILES_ARGS=()
case "$BRANCH" in
  dependabot/*)
    gh api --paginate --slurp "repos/$REPO_FULL/pulls/$PR/files?per_page=100" \
      > /tmp/pr-files.json 2>/dev/null \
      || echo '[]' > /tmp/pr-files.json
    FILES_ARGS=(--pr-files-file /tmp/pr-files.json) ;;
esac
# The default branch, for condition B; a failed read is empty and holds (DRE-8503).
DEFAULT_BRANCH=$(gh api "repos/$REPO_FULL" --jq .default_branch 2>/dev/null || true)
# The workflow's own token; an unreadable lane is written in and waited on (DRE-4486).
GH_TOKEN="$WORKFLOW_TOKEN" python3 .bureau-pipeline/scripts/stranded_fix.py lane \
  --repo "$REPO_FULL" --out /tmp/fix-lane.json
# An unreadable stack is written in and held on (DRE-4103); past 250 commits
# the head is asked about once per other open pull request (DRE-10751).
python3 .bureau-pipeline/scripts/stacked_prs.py gather \
  --repo "$REPO_FULL" --pr "$PR" --head-sha "$SHA" \
  --compare-file /tmp/compare.json --out /tmp/stack.json
# A failed owners read is UNKNOWN (DRE-4341).
python3 .bureau-pipeline/scripts/code_owner_hold.py gather \
  --repo "$REPO_FULL" --pr "$PR" --base "$BASE" \
  --compare-file /tmp/compare.json --out /tmp/owners.json
# The proof record at the head; off a proof-record branch, no read (DRE-6141).
python3 .bureau-pipeline/scripts/proof_record.py gather \
  --repo "$REPO_FULL" --pr-view-file /tmp/pr-view.json \
  --head-sha "$SHA" --out /tmp/proof-record.json

# The stage mark (DRE-10719): does this pull request change `stage` or
# `stage_decisions` in its own release.json? Read at its merge base and its
# head, only where its files may include the file. Two lists answer that: the
# one read's (`files[].path`, cut at 100) and the compare record's
# (`files[].filename` or `previous_filename`, cut at 300). A list that names
# the file is a yes; else a whole list that does not is a no; else — neither
# is a list, or each may be cut short — it is a yes, and the file is read.
RELEASE_PATH=.github/bureau/release.json
STAGE_CHANGE=no
STAGE_CHANGE_ARGS=()
# One side of the pull request's release.json, or of the file $3 names,
# decoded into $2: prints present, absent (GitHub's 404) or unreadable.
release_at() {
  rm -f "$2"
  if gh api "repos/$REPO_FULL/contents/${3:-$RELEASE_PATH}?ref=$1" > "$2.raw" 2>"$2.err"; then
    python3 -I -c 'import base64, json, sys; open(sys.argv[2], "wb").write(base64.b64decode(json.load(open(sys.argv[1]))["content"]))' "$2.raw" "$2" 2>/dev/null \
      && echo present || echo unreadable
  elif grep -q 'HTTP 404' "$2.err"; then
    echo absent
  else
    cat "$2.err" >&2
    echo unreadable
  fi
}
TOUCHES_RELEASE=$(python3 -I -c 'import json, sys
def listed(path, keys, cap):
    try:
        f = json.load(open(path)).get("files")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(f, list):
        return None
    if any(isinstance(x, dict) and sys.argv[3] in (x.get(k) for k in keys) for x in f):
        return True
    return None if len(f) >= cap else False
said = [listed(sys.argv[1], ("path",), 100), listed(sys.argv[2], ("filename", "previous_filename"), 300)]
print("yes" if True in said or False not in said else "no")' /tmp/pr-view.json /tmp/compare.json "$RELEASE_PATH" 2>/dev/null || echo yes)
if [ "$TOUCHES_RELEASE" = yes ]; then
  BEFORE_REF=$(python3 -I -c 'import json, sys; print((json.load(open(sys.argv[1])).get("merge_base_commit") or {}).get("sha") or "")' /tmp/compare.json 2>/dev/null || true)
  [ -n "$BEFORE_REF" ] || BEFORE_REF=$BASE
  RELEASE_BEFORE=$(release_at "$BEFORE_REF" /tmp/release-before.json)
  RELEASE_AFTER=$(release_at "$SHA" /tmp/release-after.json)
  STAGE_CHANGE=$(python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import release_stage
sides = []
for state, path in ((sys.argv[1], sys.argv[2]), (sys.argv[3], sys.argv[4])):
    if state not in ("present", "absent"):
        print("unknown")
        sys.exit(0)
    sides.append(open(path, encoding="utf-8").read() if state == "present" else None)
print("yes" if release_stage.changes_stage(*sides) else "no")' \
    "$RELEASE_BEFORE" /tmp/release-before.json "$RELEASE_AFTER" /tmp/release-after.json 2>/dev/null || echo unknown)
  echo "release.json at $BEFORE_REF: $RELEASE_BEFORE; at $SHA: $RELEASE_AFTER — changes the stage: $STAGE_CHANGE"
  if [ "$STAGE_CHANGE" = yes ]; then
    # The decision the pull request proposes, checked against Linear with the
    # gate's own key — nothing the pull request controls answers it.
    python3 .bureau-pipeline/scripts/release_stage.py verify-decision \
      --file /tmp/release-after.json --repo "$REPO_FULL" > /tmp/stage-decision.txt 2>/dev/null || true
    CHECKED=$(grep -m1 '^decision=' /tmp/stage-decision.txt | cut -d= -f2- || true)
    CHECKED_WHY=$(grep -m1 '^reason=' /tmp/stage-decision.txt | cut -d= -f2- || true)
    echo "stage decision: ${CHECKED:-unknown} — ${CHECKED_WHY:-the decision check printed no answer}"
    STAGE_CHANGE_ARGS=(--stage-change --stage-decision "${CHECKED:-unknown}"
                       --stage-decision-reason "${CHECKED_WHY:-the decision check printed no answer}")
  elif [ "$STAGE_CHANGE" != no ]; then
    # Unread is a hold, not a person's call: the next wake reads it again.
    STAGE_CHANGE_ARGS=(--stage-unread
                       --stage-decision-reason "$RELEASE_PATH could not be read on both sides of this pull request, so whether it changes the stage is unknown")
  fi
fi

# Whether this change waits for an approving review in a prelaunch project
# (standards/release-stage.md), by the settings on the default branch: it does
# when it touches anything outside the folders the project opened. Empty asks
# for no review. The compare record is already here, so the one read this makes
# is the change's own version of the settings, and only for a change to that
# file where the setting is off.
MERGE_SETTINGS=.github/bureau/merge-recheck.json
review_first() {
  python3 .bureau-pipeline/scripts/order_sensitive_refresh.py review-first \
    --declaration-file "$MERGE_SETTINGS" --compare-file /tmp/compare.json "$@" 2>/dev/null \
    || echo 'review_first=unreadable'
}
REVIEW_FIRST=$(review_first)
if [ "$REVIEW_FIRST" = review_first=ask ]; then
  case "$(release_at "$SHA" /tmp/merge-settings-after.json "$MERGE_SETTINGS")" in
    present|absent) REVIEW_FIRST=$(review_first --proposed-file /tmp/merge-settings-after.json) ;;
    *) REVIEW_FIRST=review_first=unreadable ;;
  esac
fi
case "$REVIEW_FIRST" in
  review_first=*) REVIEW_FIRST=${REVIEW_FIRST#review_first=} ;;
  *) REVIEW_FIRST=unreadable ;;
esac

# Empty until the scope second look below fills it (DRE-7165).
SCOPE_ARGS=()
# Empty until the stage look below reads the stage (DRE-10719).
STAGE_ARGS=()
gate_decision() {
  python3 .bureau-pipeline/scripts/merge_gate.py \
    --head-sha "$SHA" \
    --qa-login "$QA_LOGIN" \
    --check-runs-file /tmp/check-runs.json \
    --comments-file /tmp/comments.json \
    --workflow-runs-file /tmp/workflow-runs.json \
    --compare-file /tmp/compare.json \
    --merge-state "$MSTATE" \
    --is-draft "$IS_DRAFT" \
    --review-workflows "$REVIEW_WORKFLOWS" \
    --head-branch "$BRANCH" \
    --pr-author "$AUTHOR" \
    --pr-commits-file /tmp/pr-commits.json \
    --fix-lane-file /tmp/fix-lane.json \
    --pr-number "$PR" \
    --stack-file /tmp/stack.json \
    --owners-file /tmp/owners.json \
    --pr-body-file /tmp/pr-body.txt \
    --pr-created-at "$CREATED_AT" \
    --proof-record-file /tmp/proof-record.json \
    --base-ref "$BASE" \
    --default-branch "$DEFAULT_BRANCH" \
    "--review-first=$REVIEW_FIRST" \
    ${COMMENTS_ARGS[@]+"${COMMENTS_ARGS[@]}"} \
    ${FILES_ARGS[@]+"${FILES_ARGS[@]}"} \
    ${SCOPE_ARGS[@]+"${SCOPE_ARGS[@]}"} \
    ${STAGE_CHANGE_ARGS[@]+"${STAGE_CHANGE_ARGS[@]}"} \
    ${STAGE_ARGS[@]+"${STAGE_ARGS[@]}"}
}
# The first pass's stderr is held back: when a second look decides again, the
# log carries the stderr of the decision acted on, and a line the gate writes
# on every evaluation (DRE-9773's passed-over run) is not said twice. With no
# second look it is replayed below; a pass that fails replays it at once.
GATE_RC=0
gate_decision > /tmp/gate-decision 2> /tmp/gate-decision-first.err || GATE_RC=$?
if [ "$GATE_RC" -ne 0 ]; then
  cat /tmp/gate-decision-first.err >&2
  exit "$GATE_RC"
fi

# The red-main hold this head stands under, if any (DRE-10733): the `main`
# sha12 of the gate's own held note for this head when it is newer than any
# lift, out of the comments read above. Empty is none.
STANDING_HOLD=$(python3 .bureau-pipeline/scripts/red_main_hold.py standing \
  --comments-file /tmp/comments.json --head "$SHA" --author "$QA_LOGIN" 2>/dev/null || true)
STAGE=
STAGE_SAID=
MAIN=
MAIN_SHA=
MAIN_REPAIR=

# The stage look (DRE-10719): only on a stop at the critic or a merge
# (`stage=ask`), the places a prelaunch stage changes the answer, the repo's
# stage is read ONCE, from its default branch, and the decision runs again
# with it. A read that fails, or prints anything but prelaunch, is live. The
# first pass is never printed, so a run still prints ONE decision before its
# second looks (tests/test_fix_lane_recheck_scenario.py): the look costs one
# contents read and one local evaluation, on a stop at the critic or a merge
# only — a stop at any other condition, and a repair's merge, reads no stage.
# DRE-10733 added the merge: condition R holds an approved pull request while
# main is red, so an approval that lands before any hold still meets it.
# DRE-10733: and on any evaluation of a head the gate holds while main is
# red, so an approval that lands during the hold never merges past it, and
# the lifted note can say why the hold lifted. A second look below that
# decides again and asks (`stage_look_if_asked`) takes the same look, once
# per run, so a merge decided there meets the hold too.
stage_look() {
  python3 .bureau-pipeline/scripts/release_stage.py read --repo "$REPO_FULL" \
    > /tmp/release-stage.txt 2>/dev/null || true
  STAGE=$(grep -m1 '^stage=' /tmp/release-stage.txt | cut -d= -f2- || true)
  STAGE_WHY=$(grep -m1 '^reason=' /tmp/release-stage.txt | cut -d= -f2- || true)
  # What the lifted note may say about the stage: the reading when there was
  # one, `unread` when the reader printed no stage or said the read failed —
  # gated as live all the same, but never said to read live.
  case "$STAGE" in
    prelaunch|live) STAGE_SAID=$STAGE ;;
    *) STAGE_SAID=unread ;;
  esac
  case "$STAGE_WHY" in *"could not be read"*) STAGE_SAID=unread ;; esac
  [ "$STAGE" = prelaunch ] || STAGE=live
  echo "release stage: $STAGE — ${STAGE_WHY:-the stage reader printed no answer}"
  STAGE_ARGS=(--stage "$STAGE")
  # The red-main read (DRE-10733), under prelaunch only: `main`'s head read
  # once, its Actions half as the workflow token (the qa-bot App has no
  # Actions access). A read that fails, or prints no answer, is unknown, which
  # the gate gates as live.
  if [ "$STAGE" = prelaunch ]; then
    python3 .bureau-pipeline/scripts/red_main_hold.py read \
      --repo "$REPO_FULL" --default-branch "$DEFAULT_BRANCH" \
      --actions-token-env WORKFLOW_TOKEN > /tmp/red-main.txt 2>/dev/null || true
    MAIN=$(grep -m1 '^main=' /tmp/red-main.txt | cut -d= -f2- || true)
    case "$MAIN" in green|red|unrepaired|unknown) ;; *) MAIN=unknown ;; esac
    MAIN_SHA=$(grep -m1 '^sha=' /tmp/red-main.txt | cut -d= -f2- || true)
    MAIN_CHECK=$(grep -m1 '^check=' /tmp/red-main.txt | cut -d= -f2- || true)
    MAIN_REPAIR=$(grep -m1 '^repair=' /tmp/red-main.txt | cut -d= -f2- || true)
    MAIN_WHY=$(grep -m1 '^reason=' /tmp/red-main.txt | cut -d= -f2- || true)
    echo "main: $MAIN — ${MAIN_WHY:-the red-main reader printed no answer}"
    STAGE_ARGS+=("--main=$MAIN" "--main-sha=$MAIN_SHA" "--main-check=$MAIN_CHECK")
  fi
}
# After a second look's decision: the stage look and one more decision, only
# when that decision asks (`stage=ask`) and no look has run yet this run.
stage_look_if_asked() {
  if [ -z "$STAGE" ] && grep -qx 'stage=ask' /tmp/gate-decision; then
    stage_look
    gate_decision > /tmp/gate-decision
  fi
}
if grep -qx 'stage=ask' /tmp/gate-decision || [ -n "$STANDING_HOLD" ]; then
  stage_look
  gate_decision > /tmp/gate-decision
else
  cat /tmp/gate-decision-first.err >&2
fi
cat /tmp/gate-decision

# The Verifier scope second look (DRE-7165): only after the stale-verifier
# hold (`verifier_scope=ask`), the card is read ONCE, the read the Verifier
# makes, and the decision runs again with it. A failed read writes no file,
# and the gate holds on it; it never fails the step.
if grep -qx 'verifier_scope=ask' /tmp/gate-decision; then
  rm -f /tmp/card-snapshot.json
  if [ -n "$CARD" ]; then
    python3 .bureau-pipeline/scripts/card_snapshot.py take "$CARD" /tmp/card-snapshot.json \
      || echo "no snapshot of $CARD — the gate cannot ask the Verifier's rule and holds"
  fi
  SCOPE_ARGS=(--card "$CARD" --card-snapshot-file /tmp/card-snapshot.json)
  gate_decision > /tmp/gate-decision
  stage_look_if_asked
  echo "verifier scope: the stale verdict judged by the Verifier's rule at $SHA"
  cat /tmp/gate-decision
fi

# Condition F's second look (DRE-6577): only a wait whose reason cites
# DRE-4486, every wording stranded_fix.lane_refusal emits, and only the lane
# is read again. Every other record stays as first gathered.
fix_lane_wait() {
  grep -qx 'decision=wait' /tmp/gate-decision \
    && grep -qE '^reason=.*DRE-4486([^0-9]|$)' /tmp/gate-decision
}
# What the lane answered, in one phrase for the log.
fix_lane_answer() {
  python3 -I -c 'import json, sys
try: r = json.load(open(sys.argv[1]))
except (OSError, ValueError) as e: r = {"readable": False, "detail": str(e)}
if not isinstance(r, dict) or not r.get("readable"):
    print("unreadable — %s" % (r.get("detail") if isinstance(r, dict) else "not a lane record"))
else:
    runs = [x for x in r.get("runs") or [] if isinstance(x, dict)]
    print("; ".join("run %s %s (%s)" % (x.get("id"), x.get("status"), x.get("display_title") or "no run-name") for x in runs) or "no Agent Fix run in flight")' \
    /tmp/fix-lane.json 2>/dev/null || echo "unreadable"
}
if fix_lane_wait; then
  RECHECK_PAUSE=${FIX_LANE_RECHECK_SECONDS:-15}
  RECHECK_CEILING=${FIX_LANE_RECHECK_CEILING_SECONDS:-60}
  case "$RECHECK_PAUSE" in ''|*[!0-9]*) RECHECK_PAUSE=15;; esac
  case "$RECHECK_CEILING" in ''|*[!0-9]*) RECHECK_CEILING=60;; esac
  # Never a pause past the ceiling; with no pause to spend, one more read.
  [ "$RECHECK_PAUSE" -gt "$RECHECK_CEILING" ] && RECHECK_PAUSE=$RECHECK_CEILING
  RECHECKS=1
  [ "$RECHECK_PAUSE" -gt 0 ] && RECHECKS=$((RECHECK_CEILING / RECHECK_PAUSE))
  LANE_READ=1
  while fix_lane_wait && [ "$LANE_READ" -le "$RECHECKS" ]; do
    sleep "$RECHECK_PAUSE"
    LANE_READ=$((LANE_READ + 1))
    GH_TOKEN="$WORKFLOW_TOKEN" python3 .bureau-pipeline/scripts/stranded_fix.py lane \
      --repo "$REPO_FULL" --out /tmp/fix-lane.json > /dev/null
    gate_decision > /tmp/gate-decision
    stage_look_if_asked
    echo "fix-lane read $LANE_READ: $(fix_lane_answer) — the gate answers $(grep -m1 '^decision=' /tmp/gate-decision | cut -d= -f2-)"
  done
  # The answer acted on, last in the log where a reader looks for it.
  cat /tmp/gate-decision
fi
# Fail-closed on shape drift: no `decision=merge` line, no merge.
DECISION=$(grep -m1 '^decision=' /tmp/gate-decision | cut -d= -f2-)

# A private fix whose card didn't take what a check found (DRE-13906): nothing merges
# until a newer verdict, under prelaunch either, where a merge waits for no review. Read
# off the comments already here. Anything but `told=yes`, a crash included, holds.
if [ "$DECISION" = merge ] && ! python3 .bureau-pipeline/scripts/private_fix.py told \
    --comments-file /tmp/comments.json --author "$QA_LOGIN" 2>/dev/null | grep -qx 'told=yes'; then
  { printf 'decision=hold\nreason=%s\n' \
      "waiting for Linear: what a check found isn't on the card yet, so the check must run again (DRE-13906)"
    grep -vE '^(decision|reason|skipped_review)=' /tmp/gate-decision || true
  } > /tmp/told-decision
  mv /tmp/told-decision /tmp/gate-decision
  cat /tmp/gate-decision
  DECISION=hold
fi

# The check a person makes first (DRE-11687): one question, on a merge of a card's or a
# repair's branch, before a set is answered and before the slot, the refresh or the merge.
# It asks about the card whose build the branch is, and about every card on the pull
# request's `Batch closes:` line. Only `answer=merge` goes on. `hold` is written over the
# decision and takes the ordinary hold note below. Anything else, a question that died
# included, waits.
case "$DECISION:$BRANCH" in merge:agent/*|merge:repair/*)
  CHECK_OWN=$CARD
  case "$BRANCH" in repair/*) CHECK_OWN= ;; esac
  python3 .bureau-pipeline/scripts/check_before_merge.py gate --card "$CHECK_OWN" \
    --view-file /tmp/pr-view.json --repo "$REPO_FULL" --pr "$PR" \
    --comments-file /tmp/comments.json --stage "${STAGE:-}" \
    --compare-file /tmp/compare.json > /tmp/person-check.txt || true
  CHECK_SAID=$(grep -m1 '^answer=' /tmp/person-check.txt | cut -d= -f2- || true)
  if [ "$CHECK_SAID" != merge ]; then
    [ "$CHECK_SAID" = hold ] || CHECK_SAID=wait
    CHECK_WHY=$(reason_of /tmp/person-check.txt)
    { printf 'decision=%s\nreason=%s\n' "$CHECK_SAID" \
        "${CHECK_WHY:-whether a person must check this pull request first could not be asked (DRE-11687)}"
      grep -vE '^(decision|reason|skipped_review)=' /tmp/gate-decision || true
    } > /tmp/person-decision
    mv /tmp/person-decision /tmp/gate-decision
    echo "check before merge: the gate decided merge, and the answer is $CHECK_SAID"
    cat /tmp/gate-decision
    DECISION=$CHECK_SAID
  fi ;;
esac
CM_LINE="waiting — decided $DECISION: $(reason_of /tmp/gate-decision)"

# Asked about one member of a set (DRE-12939): the decision, and what `finish` needs.
if [ "$MERGE_SET_MODE" = check ]; then
  SKIPPED_REVIEW=no
  grep -qx 'skipped_review=true' /tmp/gate-decision && SKIPPED_REVIEW=yes
  declare -p SHA BRANCH BASE CARD PR_URL SKIPPED_REVIEW STAGE_CHANGE REVIEW_FIRST > "$MERGE_SET_FACTS"
  printf '%s\n' "$DECISION" > "$MERGE_SET_SAYS"
  exit 0
fi

# The red-main notes (DRE-10733), before any decision's arm, each through
# gate_note.py under the gate's own login. Held: once per head and main sha,
# naming the repair it waits on. Lifted: once, when this evaluation did not
# decide the red-main wait and the newest of this head's held and lifted
# notes is a held one — and only when this evaluation's reading says why (a
# reading that is still red, or none at all, lifts nothing). The sweep
# (DRE-10737) sends a pull request whose newest note is a held one back here.
if [ "$DECISION" = wait ] && grep -q '^reason=main is red at ' /tmp/gate-decision; then
  HELD_MARK=$(python3 .bureau-pipeline/scripts/red_main_hold.py held-note \
    --head "$SHA" --main-sha "$MAIN_SHA" --repair "${MAIN_REPAIR:-none}" \
    --out /tmp/red-main-held-note.md | grep -m1 '^marker=' | cut -d= -f2- || true)
  if [ -n "$HELD_MARK" ]; then
    python3 .bureau-pipeline/scripts/gate_note.py \
      --repo "$REPO_FULL" \
      --pr "$PR" \
      --author "$QA_LOGIN" \
      --marker "$HELD_MARK" \
      --body-file /tmp/red-main-held-note.md \
      || echo "the red-main held note did not post — the hold stands; the next evaluation tries again"
  fi
elif [ -n "$STANDING_HOLD" ]; then
  LIFTED_MARK=$(python3 .bureau-pipeline/scripts/red_main_hold.py lifted-note \
    --comments-file /tmp/comments.json --head "$SHA" --author "$QA_LOGIN" \
    --stage "$STAGE_SAID" --main "$MAIN" --main-sha "$MAIN_SHA" \
    --out /tmp/red-main-lifted-note.md | grep -m1 '^marker=' | cut -d= -f2- || true)
  if [ -n "$LIFTED_MARK" ]; then
    python3 .bureau-pipeline/scripts/gate_note.py \
      --repo "$REPO_FULL" \
      --pr "$PR" \
      --author "$QA_LOGIN" \
      --marker "$LIFTED_MARK" \
      --body-file /tmp/red-main-lifted-note.md \
      || echo "the red-main lifted note did not post — the next evaluation tries again"
  else
    echo "red-main hold on $STANDING_HOLD still stands: main reads ${MAIN:-unread}"
  fi
fi

# That wait for the review, said once per version. A `hold` says its reason in
# the hold note below.
if [ "$DECISION" = wait ] && grep -q '^reason=this change needs its review first' /tmp/gate-decision; then
  REVIEW_MARK="Merge gate: review first @$SHA"
  WHERE="This change touches something outside the folders it opened in \`$MERGE_SETTINGS\`."
  [ "$REVIEW_FIRST" != unreadable ] \
    || WHERE="Whether this change stays inside the folders it opened in \`$MERGE_SETTINGS\` could not be read. If this comes back, look in that file for a misspelled \`review_first_except\` or \`review_first_accepts\`."
  UNTIL="has approved this version"
  [ "$REVIEW_FIRST" != no-serious-fault ] \
    || UNTIL="of this version has finished and names no serious fault"
  printf '⏸️ %s\n\n%s\n' "$REVIEW_MARK" \
    "This project has a change wait for its review. $WHERE It merges once the review $UNTIL. The review also has to say that it read every file: \`files-not-read: none\`. If it left that line out, start QA Review again by hand; nothing else does. If it names a number, split the change." \
    > /tmp/review-first-note.md
  python3 .bureau-pipeline/scripts/gate_note.py \
    --repo "$REPO_FULL" \
    --pr "$PR" \
    --author "$QA_LOGIN" \
    --marker "$REVIEW_MARK" \
    --body-file /tmp/review-first-note.md \
    || echo "the review-first note did not post — the wait stands; the next evaluation tries again"
fi

# The slot given back on a stop (DRE-10712), before any arm runs: a hold, a
# person's call or a conflict ends this pull request's turn, and so does
# DRE-10733's red-main wait — a holder kept back by a red main cannot merge
# until the repair has, and the repair cannot merge without the slot. So does the
# wait for a card whose label cannot be read (DRE-11687): it lasts as long as Linear
# does. Any other wait keeps it. merge_slot.py frees it only when it names this pull
# request, whatever its head, and answers `not-held` otherwise.
if [ "$CURRENT_MAIN" = on ]; then
  GIVE_BACK=
  case "$DECISION" in
    hold|human|conflict) GIVE_BACK=$DECISION ;;
    wait) if grep -q '^reason=main is red at ' /tmp/gate-decision; then GIVE_BACK=red-main
          elif [ "${CHECK_SAID:-}" = wait ]; then GIVE_BACK=person-check; fi ;;
  esac
  if [ -n "$GIVE_BACK" ]; then
    GAVE=$(slot_release)
    echo "merge slot: release on $GIVE_BACK — slot=$GAVE"
    if [ "$GAVE" = released ]; then
      sweep_wake
      if [ "$GIVE_BACK" = red-main ]; then
        CM_LINE="released PR #$PR — main is red"
      else
        CM_LINE="waiting — decided $DECISION, and the merge slot was given back: $(reason_of /tmp/gate-decision)"
      fi
    fi
  fi
fi

# A prelaunch merge that did not wait for the critic (DRE-10719).
SKIPPED_REVIEW=no
grep -qx 'skipped_review=true' /tmp/gate-decision && SKIPPED_REVIEW=yes

# Optional fields: `|| true`, or an absent line kills the step (DRE-2340).
CARRIED=$(grep -m1 '^carried=' /tmp/gate-decision | cut -d= -f2- || true)
CARRIED_ID=$(grep -m1 '^carried_content_id=' /tmp/gate-decision | cut -d= -f2- || true)
# Idempotent on the content id, read from the comments record above (DRE-2340, DRE-2508).
CARRY_MARK="carried verdict content:$CARRIED_ID"
if [ -n "$CARRIED" ] && ! grep -q "$CARRY_MARK" /tmp/comments.json; then
  printf '%s\n\n%s\n\n%s\n' \
    "♻️ Merge gate: $CARRY_MARK — the standing review verdict was carried across a branch update." \
    "Reviewed at $CARRIED; current head $SHA. This branch's own changes are byte-identical to what was reviewed: the head moved only because $BASE was merged in, and that merge touched nothing this pull request changes." \
    "Any change to this pull request's own diff changes the fingerprint above and the verdict dies (DRE-2340). CI still re-runs on the merged result." \
    > /tmp/carry-note.md
  gh api "repos/$REPO_FULL/issues/$PR/comments" \
    -F body=@/tmp/carry-note.md >/dev/null || true
fi

# Release a card the gate parked for a code-owner review (DRE-4341).
COR=$(grep -m1 '^code_owner_review=' /tmp/gate-decision | cut -d= -f2- || true)
if [ -n "$CARD" ] && [ "$COR" = "met" ]; then
  python3 .bureau-pipeline/scripts/code_owner_hold.py release --card "$CARD" --pr "$PR"
fi

# conflict: the fix agent reconciles the branch with its base (DRE-2416).
if [ "$DECISION" = "conflict" ]; then
  # Dependabot rebases its own pull requests (DRE-2039).
  case "$BRANCH" in dependabot/*)
    echo "dependabot PR has a conflict — dependabot rebases its own PRs; not dispatching the fix agent"
    exit 0;;
  esac
  echo "merge conflict with $BASE — dispatching fix agent"
  # The self-host repo dispatches its stub, self-agent-fix.yml (DRE-2056).
  FIX_WF=agent-fix.yml
  [ "$REPO_FULL" = "dreadnought-foundry/bureau-pipeline" ] && FIX_WF=self-agent-fix.yml
  # The workflow's own token: the qa-bot App has no Actions permissions.
  GH_TOKEN="$WORKFLOW_TOKEN" gh workflow run "$FIX_WF" \
    --repo "$REPO_FULL" \
    --ref "$(gh api repos/$REPO_FULL --jq .default_branch)" \
    -f pr_number="$PR" || true
  exit 0
fi
# human: one note, through gate_note.py (DRE-2039, DRE-2508).
if [ "$DECISION" = "human" ]; then
  REASON=$(grep -m1 '^reason=' /tmp/gate-decision | cut -d= -f2-)
  HUMAN_MARK="Merge gate: waiting for human merge"
  printf '⏸️ %s — %s\n' "$HUMAN_MARK" "$REASON" > /tmp/human-note.md
  python3 .bureau-pipeline/scripts/gate_note.py \
    --repo "$REPO_FULL" \
    --pr "$PR" \
    --author "$QA_LOGIN" \
    --marker "$HUMAN_MARK" \
    --body-file /tmp/human-note.md
  exit 0
fi
# A stack hold names the pull requests it waits on (DRE-4103). Its marker is
# the gate's `stack_mark=` line: today's text while every blocker is open, and
# one bound to the head once one is closed (DRE-10779), so DRE-10802's review
# lane can tell it stands at the current head. Absent, today's text.
STACKED=$(grep -m1 '^stacked_on=' /tmp/gate-decision | cut -d= -f2- || true)
if [ -n "$STACKED" ]; then
  REASON=$(grep -m1 '^reason=' /tmp/gate-decision | cut -d= -f2-)
  STACK_MARK=$(grep -m1 '^stack_mark=' /tmp/gate-decision | cut -d= -f2- || true)
  [ -n "$STACK_MARK" ] || STACK_MARK="Merge gate: held for $STACKED until approved"
  printf '⏸️ %s — %s\n' "$STACK_MARK" "$REASON" > /tmp/stack-note.md
  python3 .bureau-pipeline/scripts/gate_note.py \
    --repo "$REPO_FULL" \
    --pr "$PR" \
    --author "$QA_LOGIN" \
    --marker "$STACK_MARK" \
    --body-file /tmp/stack-note.md
fi
# A code-owner hold notes who must approve and parks the card (DRE-4341).
OWNER_HOLD=$(grep -m1 '^owner_hold=' /tmp/gate-decision | cut -d= -f2- || true)
if [ -n "$OWNER_HOLD" ]; then
  python3 .bureau-pipeline/scripts/code_owner_hold.py hold \
    --repo "$REPO_FULL" --pr "$PR" --author "$QA_LOGIN" \
    --head-sha "$SHA" --card "$CARD" --groups "$OWNER_HOLD"
  exit 0
fi
# Any other hold: one note per head and reason (DRE-5228, DRE-2810, DRE-3130, DRE-5230).
if [ "$DECISION" = "hold" ] && [ -z "$STACKED" ] && [ -z "$OWNER_HOLD" ]; then
  REASON=$(grep -m1 '^reason=' /tmp/gate-decision | cut -d= -f2-)
  HOLD_LINE="Merge gate: declined @$SHA — $REASON"
  HOLD_MARK=$(python3 -I -c 'import re, sys; print(re.sub(r"\W+$", "", sys.argv[1]))' "$HOLD_LINE")
  printf '⏸️ %s\n\n%s\n' "$HOLD_LINE" \
    "Not merged. The gate looks again on the next CI completion, review or sweep, and merges once nothing holds it." \
    > /tmp/hold-note.md
  python3 .bureau-pipeline/scripts/gate_note.py \
    --repo "$REPO_FULL" \
    --pr "$PR" \
    --author "$QA_LOGIN" \
    --marker "$HOLD_MARK" \
    --body-file /tmp/hold-note.md \
    || echo "the hold note did not post — the hold stands; the next evaluation tries again"
fi
# The server-merge guard (DRE-10897): the script's one call of
# server_merge_check.py (DRE-10895), made before each of its four
# server-side merges. Those are the fork refresh's and the current-main
# refresh's update-branch (one PUT), the out-of-date update's update-branch
# and the merge itself. `clear` returns and the caller goes on. Otherwise it
# exits 0 with no server-side merge, so nothing after the call runs:
#   declined  a declared drawing or generated file changed on both sides since
#             the merge base, or GitHub's 300-file compare limit hides whether
#             one did. The reader's line is logged. Where the current-main rule
#             is on, the slot is given back BEFORE the dispatch: the conflict
#             round's merge commit has the recorded head as its first parent,
#             so a slot left held would still name this pull request
#             (merge_slot.holds_at) and stop every other merge. Then the fix
#             loop is dispatched as the conflict arm does, whose conflict round
#             merges by the declaration, or, on a Dependabot branch, which no
#             fix agent touches, one note per head says how a person clears it.
#   unknown   the declaration or a compare could not be read. Nothing merges
#             blind: no dispatch, and where the rule is on the slot goes back
#             with a waiting note so the sweep hands it over again. The next
#             evaluation asks again.
server_merge_guard() {
  python3 .bureau-pipeline/scripts/server_merge_check.py decide \
    --repo "$REPO_FULL" --base "$BASE" --head "$SHA" --pr "$PR" \
    > /tmp/server-merge.txt 2>/tmp/server-merge-error.txt || true
  local answer line why gave
  answer=$(grep -m1 '^answer=' /tmp/server-merge.txt | cut -d= -f2- || true)
  [ "$answer" = clear ] && return 0
  if [ "$answer" = declined ]; then
    line=$(grep -m1 '^line=' /tmp/server-merge.txt | cut -d= -f2- || true)
    [ -n "$line" ] || line="server-merge: PR #$PR — GitHub's server-side merge was not made, and the pull request is left to the conflict round (DRE-10648)"
    echo "$line"
    if [ "$CURRENT_MAIN" = on ]; then
      gave=$(slot_release)
      echo "merge slot: release after the declined server-side merge — slot=$gave"
      case "$gave" in
        released)
          sweep_wake
          CM_LINE="released PR #$PR — server-side merge declined" ;;
        not-held)
          CM_LINE="waiting — server-side merge declined" ;;
        *)
          CM_LINE="waiting — server-side merge declined, and the merge slot could not be read" ;;
      esac
    fi
    case "$BRANCH" in
      dependabot/*)
        # Dependabot rebases only on a textual conflict, and its pull request
        # has no card: the pull request is told, once per head.
        local mark="Merge gate: server-side merge declined @$SHA"
        printf '%s\n\n%s\n\n%s\n' "$mark" "> $line" \
          "Not merged. The merge gate will not merge this pull request while its branch is behind $BASE on a declared file, and no fix agent works on a Dependabot branch. A person clears it in one of two ways: comment \`@dependabot recreate\` so Dependabot rebuilds the branch on the current $BASE, or close this pull request (DRE-10897)." \
          > /tmp/server-merge-note.md
        python3 .bureau-pipeline/scripts/gate_note.py \
          --repo "$REPO_FULL" \
          --pr "$PR" \
          --author "$QA_LOGIN" \
          --marker "$mark" \
          --body-file /tmp/server-merge-note.md \
          || echo "the server-side merge note did not post — nothing was merged; the next evaluation tries again" ;;
      *)
        echo "server-side merge declined — dispatching fix agent for the conflict round"
        # Exactly the conflict arm's dispatch: the same stub per repo
        # (DRE-2056), on the workflow's own token.
        FIX_WF=agent-fix.yml
        [ "$REPO_FULL" = "dreadnought-foundry/bureau-pipeline" ] && FIX_WF=self-agent-fix.yml
        GH_TOKEN="$WORKFLOW_TOKEN" gh workflow run "$FIX_WF" \
          --repo "$REPO_FULL" \
          --ref "$(gh api repos/$REPO_FULL --jq .default_branch)" \
          -f pr_number="$PR" || true ;;
    esac
    exit 0
  fi
  why=$(grep -m1 '^reason=' /tmp/server-merge.txt | cut -d= -f2- || true)
  [ -n "$why" ] || why="the reader printed no answer: $(head -c 300 /tmp/server-merge-error.txt 2>/dev/null | tr '\n' ' ')"
  echo "server-merge: PR #$PR — the drawing declaration could not be read ($why); no server-side merge this evaluation, the next one decides again"
  if [ "$CURRENT_MAIN" = on ]; then
    gave=$(slot_release)
    echo "merge slot: release after the unread declaration — slot=$gave"
    if [ "$gave" = released ]; then
      sweep_wake
      printf '%s' "$(python3 "$SLOT_SCRIPT" waiting-note --head "$SHA" --holder none)" > /tmp/current-main-note.md
      current_main_note "$(python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import merge_slot; print(merge_slot.waiting_marker(sys.argv[1]))' "$SHA")"
    fi
    CM_LINE="waiting — the drawing declaration could not be read"
  fi
  exit 0
}

# A new commit cuts off a review of the old one, so each of the two branch updates
# asks before it (DRE-14311, review_running.py), and before server_merge_guard, which
# sends the fix agent when it declines. Only `go` goes: a review that
# waits or runs, a list that can't be read and no answer at all update nothing. The
# slot goes back with a waiting note, which keeps this one's turn for the sweep. That
# note has its own opener (`merge_slot.REVIEW_OPENER`) and its whole line as the marker,
# so it and the slot's other waiting notes at this head neither swallow nor delete each
# other. An empty marker would match every comment of the
# gate's own, so with no line nothing is posted. The runs are read with the workflow's
# own token: the qa-bot App has no right to them.
review_goes_first() {
  local said gave note
  said=$(GH_TOKEN="$WORKFLOW_TOKEN" python3 .bureau-pipeline/scripts/review_running.py \
    --repo "$REPO_FULL" --number "$PR" --branch "$BRANCH" --head "$SHA" \
    || echo "wait: the look for a running review failed")
  said=$(printf '%s\n' "$said" | head -1)
  [ "$said" = go ] && return 0
  said=${said#wait: }
  echo "update-branch: PR #$PR isn't updated now, because it would cut off a review (${said:-no answer}); the next evaluation decides again"
  if [ "$CURRENT_MAIN" = on ]; then
    gave=$(slot_release)
    echo "merge slot: release for the review — slot=$gave"
    if [ "$gave" = released ]; then
      sweep_wake
      note=$(python3 "$SLOT_SCRIPT" waiting-note --head "$SHA" --holder review || true)
      if [ -n "$note" ]; then
        printf '%s' "$note" > /tmp/current-main-note.md
        current_main_note "$note"
      fi
    fi
    CM_LINE="waiting — a review goes first (${said:-no answer})"
  fi
  exit 0
}

[ "$DECISION" = "merge" ] || exit 0

# The slot, then main read again (DRE-10712). Every branch the gate merges
# claims it before anything else on the way to a merge: a merge that skipped
# it could land while the holder is mid-test against the main before it.
# Held by another: one waiting note for this head, the record the sweep hands
# a free slot by (DRE-10713). Claimed: the compare record is read AGAIN and
# replaces the one read early in the run, because main may have moved since —
# another holder merged and released in between — and the merge pins the
# head, never the base. Every gate merge in this repo is made by the holder,
# which releases only after its merge has landed, so a read made after a
# claim sees every gate merge before it.
CURRENT_MAIN_ARGS=()
if [ "$CURRENT_MAIN" = on ]; then
  CURRENT_MAIN_ARGS=(--current-main on)
  python3 "$SLOT_SCRIPT" claim --repo "$REPO_FULL" --pr "$PR" --head "$SHA" \
    > /tmp/slot-claim.txt 2>/dev/null || true
  sed 's/^/merge slot: /' /tmp/slot-claim.txt
  CLAIM=$(grep -m1 '^slot=' /tmp/slot-claim.txt | cut -d= -f2- || true)
  WAIT_MARK=$(python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import merge_slot; print(merge_slot.waiting_marker(sys.argv[1]))' "$SHA")
  case "$CLAIM" in
    claimed) ;;
    held)
      HOLDER=$(grep -m1 '^holder=' /tmp/slot-claim.txt | cut -d= -f2- || true)
      if [[ "$HOLDER" =~ ^[1-9][0-9]*$ ]]; then
        printf '%s' "$(python3 "$SLOT_SCRIPT" waiting-note --head "$SHA" --holder "$HOLDER")" > /tmp/current-main-note.md
        current_main_note "$WAIT_MARK"
        CM_LINE="waiting — slot held by #$HOLDER"
      else
        CM_LINE="waiting — the merge slot moved while it was being claimed; the next evaluation tries again"
      fi
      exit 0 ;;
    *)
      CM_LINE="waiting — the merge slot could not be read ($(grep -m1 '^reason=' /tmp/slot-claim.txt | cut -d= -f2- || echo 'no answer')); nothing merges"
      exit 0 ;;
  esac
  if ! gh api "repos/$REPO_FULL/compare/$BASE...$SHA" > /tmp/compare.json 2>/dev/null \
      || ! python3 -I -c 'import json, sys; b = json.load(open(sys.argv[1])).get("behind_by"); sys.exit(0 if type(b) is int and b >= 0 else 1)' /tmp/compare.json 2>/dev/null; then
    echo "merge slot: main could not be read after the claim — giving the slot back (slot=$(slot_release))"
    sweep_wake
    printf '%s' "$(python3 "$SLOT_SCRIPT" waiting-note --head "$SHA" --holder none)" > /tmp/current-main-note.md
    current_main_note "$WAIT_MARK"
    CM_LINE="waiting — main could not be read after the claim"
    exit 0
  fi
  echo "merge slot: main read again after the claim — tip $(tip_of /tmp/compare.json)"
fi

# The fork refresh, the first of the gate's two branch writes (DRE-4912, DRE-5070),
# and the new-test refresh through the same write (DRE-6871, DRE-6872).
BEHIND=$(python3 -I -c 'import json, sys; b = json.load(open(sys.argv[1])).get("behind_by"); print(b if type(b) is int and b > 0 else 0)' /tmp/compare.json 2>/dev/null || echo 0)
echo '{}' > /tmp/base-advance.json
echo '{}' > /tmp/since-run.json
if [ "$BEHIND" -gt 0 ] && [ -f .github/bureau/merge-recheck.json ]; then
  MERGE_BASE=$(python3 -I -c 'import json, sys; print((json.load(open(sys.argv[1])).get("merge_base_commit") or {}).get("sha") or "")' /tmp/compare.json 2>/dev/null || true)
  if [ -n "$MERGE_BASE" ]; then
    gh api "repos/$REPO_FULL/compare/$MERGE_BASE...$BASE" > /tmp/base-advance.json 2>/dev/null \
      || echo '{}' > /tmp/base-advance.json
  fi
  # The new-test rule's payload, only under `"recheck_new_tests": true`
  # (DRE-6872): what $BASE gained since the last test run began. A failed
  # read leaves `{}`, which the decision answers `wait`.
  # Read too where the current-main rule is on: its note names the merges
  # main gained since the last test run (DRE-10712).
  if [ "$CURRENT_MAIN" = on ] || python3 -I -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1])).get("recheck_new_tests") is True else 1)' .github/bureau/merge-recheck.json 2>/dev/null; then
    ANCHOR=$(python3 .bureau-pipeline/scripts/merge_gate.py last-test-run --workflow-runs-file /tmp/workflow-runs.json --review-workflows "$REVIEW_WORKFLOWS" 2>/dev/null \
      | grep -m1 '^created_at=' | cut -d= -f2- || true)
    if [ "$ANCHOR" = "none" ]; then
      echo '{"no_test_run": true}' > /tmp/since-run.json
    elif [ -n "$ANCHOR" ]; then
      # $BASE's tip at the anchor, walked on its first-parent line (DRE-6966):
      # 100 commits a page, a next page only while a full one has not reached
      # the anchor, at most three. `sha=none` or a failed read leaves `{}`.
      TIP_THEN=""
      echo '[]' > /tmp/main-commits.json
      for PAGE in 1 2 3; do
        gh api "repos/$REPO_FULL/commits?sha=$BASE&per_page=100&page=$PAGE" > /tmp/main-commits-page.json 2>/dev/null || break
        python3 -I -c 'import json, sys; page = json.load(open(sys.argv[2])); assert isinstance(page, list); json.dump(json.load(open(sys.argv[1])) + [page], open(sys.argv[1], "w"))' \
          /tmp/main-commits.json /tmp/main-commits-page.json 2>/dev/null || break
        TIP_THEN=$(python3 .bureau-pipeline/scripts/merge_gate.py tip-at --commits-file /tmp/main-commits.json --at "$ANCHOR" 2>/dev/null \
          | grep -m1 '^sha=' | cut -d= -f2- || true)
        [ "$TIP_THEN" = "none" ] || break
        python3 -I -c 'import json, sys; sys.exit(0 if len(json.load(open(sys.argv[1]))) >= 100 else 1)' /tmp/main-commits-page.json 2>/dev/null || break
      done
      if [ -n "$TIP_THEN" ] && [ "$TIP_THEN" != "none" ]; then
        gh api "repos/$REPO_FULL/compare/$TIP_THEN...$BASE" > /tmp/since-run.json 2>/dev/null \
          || echo '{}' > /tmp/since-run.json
      fi
    fi
  fi
fi
python3 -I -c 'import json, sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import merge_gate; json.dump(merge_gate.flatten_pages(json.load(open("/tmp/comments.json"))), sys.stdout)' \
  > /tmp/receipts.json 2>/dev/null || echo 'unreadable' > /tmp/receipts.json
APPROVED_ARGS=()
[ "$SKIPPED_REVIEW" = yes ] || APPROVED_ARGS=(--approved)
REFRESH_RC=0
python3 .bureau-pipeline/scripts/order_sensitive_refresh.py decide \
  --compare-file /tmp/compare.json \
  --base-advance-file /tmp/base-advance.json \
  --declaration-file .github/bureau/merge-recheck.json \
  --receipts-file /tmp/receipts.json \
  --since-run-file /tmp/since-run.json \
  ${CURRENT_MAIN_ARGS[@]+"${CURRENT_MAIN_ARGS[@]}"} \
  ${APPROVED_ARGS[@]+"${APPROVED_ARGS[@]}"} \
  > /tmp/refresh-decision || REFRESH_RC=$?
# Exit 2 is an unreadable compare record, read as `wait`; any other failure is loud.
if [ "$REFRESH_RC" = 2 ]; then
  printf 'decision=wait\nreason=the compare record could not be read\n' > /tmp/refresh-decision
elif [ "$REFRESH_RC" != 0 ]; then
  echo "order_sensitive_refresh.py failed (exit $REFRESH_RC) — not merging"
  exit 1
fi
sed 's/^/fork-refresh: /' /tmp/refresh-decision
REFRESH=$(grep -m1 '^decision=' /tmp/refresh-decision | cut -d= -f2- || true)
REFRESH_REASON=$(grep -m1 '^reason=' /tmp/refresh-decision | cut -d= -f2- || true)
# refresh: update-branch as the qa-bot, pinned to the evaluated head (DRE-3138, DRE-2037).
if [ "$REFRESH" = "refresh" ]; then
  TIP=$(python3 -I -c 'import json, sys; print((json.load(open(sys.argv[1])).get("base_commit") or {}).get("sha") or "")' /tmp/compare.json 2>/dev/null || true)
  # By its key, never its line: `prefix=` is empty on a new-tests refresh (DRE-6872).
  REFRESH_RULE=$(grep -m1 '^rule=' /tmp/refresh-decision | cut -d= -f2- || true)
  # Where the repo switches sets on (DRE-12939), the holder is tested with others that
  # wait, on a branch of the set's own. Any answer but these two, a failure included,
  # refreshes it alone below, as in a repo without sets.
  SET_NEXT=""
  if [ "$REFRESH_RULE" = current-main ] && grep -q '"merge_sets"' .github/bureau/merge-recheck.json; then
    # It runs this script again, up to the decision, for one that has not asked for its
    # turn (DRE-13521). That writes /tmp files this run has read; none is read below, where
    # this branch ends.
    python3 .bureau-pipeline/scripts/merge_set_run.py form \
      --script "$0" --scratch /tmp/ \
      --repo "$REPO_FULL" --pr "$PR" --head "$SHA" --base "$BASE" --qa-login "$QA_LOGIN" \
      --declaration-file .github/bureau/merge-recheck.json > /tmp/merge-set.txt || : > /tmp/merge-set.txt
    sed 's/^/merge set: /' /tmp/merge-set.txt
    if grep -qxE 'set=(formed|testing)' /tmp/merge-set.txt; then
      CM_LINE="testing PR #$PR in set #$(grep -m1 '^pull=' /tmp/merge-set.txt | cut -d= -f2- || true)"
      exit 0
    fi
    SET_NEXT=$(grep -m1 '^nudge=' /tmp/merge-set.txt | cut -d= -f2- || true)
  fi
  # One PUT for every rule, bound to the evaluated head. It merges the base in
  # on GitHub's servers — the fork refresh and the current-main refresh both —
  # so the guard asks first (DRE-10897).
  review_goes_first
  server_merge_guard
  if gh api -X PUT "repos/$REPO_FULL/pulls/$PR/update-branch" -f expected_head_sha="$SHA" >/dev/null; then
    if [ "$REFRESH_RULE" = "current-main" ]; then
      # The current-main rule (DRE-10712): the holder is brought onto main so
      # its required checks run against the main it is about to join. It
      # keeps the slot, which stays recorded at $SHA: the new head is a merge
      # whose first parent is $SHA, which still holds it (merge_slot.holds_at).
      # What main gained since this branch's last test run began, or since
      # its merge base when that tip could not be read — and the note says which.
      GAINED_SINCE="since this branch's last test run began"
      GAINED=$(python3 "$SLOT_SCRIPT" merged-prs --compare-file /tmp/since-run.json 2>/dev/null | grep -m1 '^prs=' | cut -d= -f2-) || {
        GAINED_SINCE="since this branch's merge base (main's tip when its last test run began could not be read)"
        GAINED=$(python3 "$SLOT_SCRIPT" merged-prs --compare-file /tmp/base-advance.json 2>/dev/null | grep -m1 '^prs=' | cut -d= -f2-) || GAINED_SINCE=
      }
      if [ -z "$GAINED_SINCE" ]; then
        GAINED_LINE="the merges main gained since this branch was last tested could not be read"
      elif [ -z "$GAINED" ]; then
        GAINED_LINE="main gained no merged pull request $GAINED_SINCE, only direct pushes"
      else
        GAINED_LINE="main gained $(printf '%s' "$GAINED" | sed 's/^/#/; s/,/, #/g') $GAINED_SINCE"
      fi
      TESTING_MARK=$(python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import order_sensitive_refresh; print(order_sensitive_refresh.current_main_receipt_marker(sys.argv[1]))' "$TIP")
      printf '♻️ %s — %s\n\n%s\n' "$TESTING_MARK" "$GAINED_LINE" \
        "Not merged yet: this pull request holds the merge slot, so it merges next, and the branch was updated from $BASE so its required checks run against the $BASE it is about to join (DRE-10712). Green, it merges; red, it gives the slot up with a note naming the failing checks. The standing review carries if this pull request's own changes are unchanged (DRE-2340)." \
        > /tmp/current-main-note.md
      current_main_note "$TESTING_MARK"
      CM_LINE="refreshed PR #$PR onto $TIP"
      REGATE_BY="the sweep's merge-slot pass sends the holder back to the merge gate once the new head's checks finish (DRE-10713)"
    else
      if [ "$REFRESH_RULE" = "new-tests" ]; then
        REFRESH_MARK="Merge gate: refreshed for new tests onto $TIP"
        printf '♻️ %s — %s\n\n%s\n' "$REFRESH_MARK" "$REFRESH_REASON" \
          "Not merged: $BASE gained a test since this pull request's last test run began, and one side's new test names a file the other side changed (DRE-6871). The branch was updated from $BASE so the tests run on the combined result. The standing review carries if this pull request's own changes are unchanged (DRE-2340). This rule refreshes a pull request once, never a second time." \
          > /tmp/refresh-note.md
      else
        REFRESH_MARK="Merge gate: refreshed onto $TIP"
        printf '♻️ %s — %s\n\n%s\n' "$REFRESH_MARK" "$REFRESH_REASON" \
          "Not merged: $BASE gained a file under the same order-sensitive path since this branch's merge base, so merging now could fork $BASE (DRE-4912). The branch was updated from $BASE and CI re-runs on the result, where the repo's own check sees both files together. The standing review carries if this pull request's own changes are unchanged (DRE-2340)." \
          > /tmp/refresh-note.md
      fi
      python3 .bureau-pipeline/scripts/gate_note.py \
        --repo "$REPO_FULL" \
        --pr "$PR" \
        --author "$QA_LOGIN" \
        --marker "$REFRESH_MARK" \
        --body-file /tmp/refresh-note.md \
        || echo "the refresh note did not post — the branch update stands"
      # The note is the ask to be evaluated again, kept by the sweep (DRE-9123).
      REGATE_BY="the reconcile sweep sends it back to the merge gate once the new head's checks finish green (DRE-9123)"
    fi
    echo "regate: PR #$PR refreshed onto $TIP — $REGATE_BY"
  elif [ "$REFRESH_RULE" = "current-main" ]; then
    echo "update-branch refused for $SHA — not merging; giving the merge slot back (slot=$(slot_release))"
    sweep_wake
    # A set's leader that conflicts names the next in line, which may lead now (DRE-13521).
    if [ -n "$SET_NEXT" ]; then
      . .bureau-pipeline/scripts/merge_set_steps.sh
      send_to_the_gate "$SET_NEXT"
    fi
    CM_LINE="waiting — update-branch was refused for $SHA, and the merge slot was given back"
  else
    echo "update-branch refused for $SHA — not merging; the next evaluation decides again"
  fi
  exit 0
fi
[ "$REFRESH" = "proceed" ] || {
  echo "fork refresh: waiting — ${REFRESH_REASON:-no decision read}"
  CM_LINE="waiting — ${REFRESH_REASON:-no refresh decision read}"
  exit 0
}
# The merge is a server-side merge too: the guard asks before the card moves
# or anything merges, so a declined merge moves no card (DRE-10897).
server_merge_guard

# Both gates green: advance card, merge as qa-bot.
# A proof record squashes, every other branch keeps its merge commit (DRE-8171).
# Asked of the one reader, never restated; a failed ask kills the step unmerged.
MERGE_METHOD=$(python3 -I -c 'import sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import proof_record; print("--squash" if proof_record.proof_record_branch(sys.argv[1]) else "--merge")' "$BRANCH")
# ...but only where the repository allows squash: GitHub refuses it where it
# does not, so there the record merges as before. Unreadable keeps the squash (DRE-8195).
if [ "$MERGE_METHOD" = "--squash" ]; then
  ALLOW_SQUASH=$(gh api "repos/$REPO_FULL" --jq .allow_squash_merge 2>/dev/null || true)
  case "$ALLOW_SQUASH" in
    true)  echo "merge method: --squash — $REPO_FULL has allow_squash_merge: true, so this proof record squashes" ;;
    false) MERGE_METHOD=--merge
           echo "merge method: --merge — $REPO_FULL has allow_squash_merge: false, so this proof record merges with a merge commit" ;;
    *)     echo "merge method: --squash — allow_squash_merge could not be read for $REPO_FULL, so this proof record squashes as before" ;;
  esac
else
  echo "merge method: --merge — not a proof-record branch"
fi
# --not-epic (DRE-10098): $CARD is read off the branch name, and an epic whose
# own branch merges keeps its lane — an approved one stays In Progress, where
# the sweep promotes its proof. qa-review.yml's lane step refuses it the same way (DRE-4179).
[ -n "$CARD" ] && python3 .bureau-pipeline/scripts/linear_ops.py advance "$CARD" "In Review" "In Progress" --not-epic || true
# Pinned to the evaluated head; a moved head is benign (DRE-2117, DRE-1990).
# GitHub's refusal text is kept for the out-of-date arm and still logged (DRE-6195).
if ! gh pr merge "$PR" "$MERGE_METHOD" --match-head-commit "$SHA" 2>/tmp/merge-error.txt; then
  cat /tmp/merge-error.txt >&2
  NOW=$(gh pr view "$PR" --json headRefOid --jq .headRefOid 2>/dev/null || true)
  if [ -n "$NOW" ] && [ "$NOW" = "$SHA" ]; then
    # GitHub's own server error is not a refusal: one more try, the same pin,
    # and the arms below read that try's answer (DRE-6242).
    if grep -qF 'Something went wrong while executing your query' /tmp/merge-error.txt; then
      echo "GitHub answered the merge with its own server error, the head still at $SHA — trying once more"
      sleep "${MERGE_RETRY_SECONDS:-15}"
      gh pr merge "$PR" "$MERGE_METHOD" --match-head-commit "$SHA" 2>/tmp/merge-error.txt && merged
      cat /tmp/merge-error.txt >&2
    fi
    # GitHub's up-to-date rule, which this gate does not enforce: one update
    # per base tip, pinned to the evaluated head, as the qa-bot (DRE-6195).
    if grep -qF 'Head branch is out of date' /tmp/merge-error.txt; then
      TIP=$(python3 -I -c 'import json, sys; print((json.load(open(sys.argv[1])).get("base_commit") or {}).get("sha") or "")' /tmp/compare.json 2>/dev/null || true)
      UPDATE_MARK="Merge gate: updated onto $TIP"
      UPDATED=$(python3 -I -c 'import json, sys; sys.path.insert(0, ".bureau-pipeline/scripts"); import gate_note; print("yes" if gate_note.matching_notes(json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]) else "no")' /tmp/receipts.json "$UPDATE_MARK" "$QA_LOGIN" 2>/dev/null || echo unreadable)
      if [ -z "$TIP" ]; then
        echo "GitHub says the head branch is out of date, and the compare record names no $BASE tip — an update could not be bounded, so none was made"
      elif [ "$UPDATED" = "yes" ]; then
        echo "GitHub still refuses the merge as out of date at $BASE $TIP, a tip the gate already updated onto — not updating again"
      elif [ "$UPDATED" != "no" ]; then
        echo "GitHub says the head branch is out of date, and the comments could not be read to tell whether the gate already updated onto $TIP — not updating"
      else
        # The update merges the base in on GitHub's servers: asked first, after
        # the tip and receipt checks (DRE-10897).
        review_goes_first
        server_merge_guard
        if gh api -X PUT "repos/$REPO_FULL/pulls/$PR/update-branch" -f expected_head_sha="$SHA" >/dev/null 2>/tmp/update-error.txt; then
          printf '♻️ %s — GitHub refused the merge because the head branch is out of date.\n\n%s\n' "$UPDATE_MARK" \
            "Not merged: GitHub answered \"Head branch is out of date\" and the head was still $SHA, so the branch was updated from $BASE (DRE-6195). CI re-runs on the result. The standing review carries if this pull request's own changes are unchanged (DRE-2340). The gate looks again on the next CI completion." \
            > /tmp/update-note.md
          python3 .bureau-pipeline/scripts/gate_note.py \
            --repo "$REPO_FULL" \
            --pr "$PR" \
            --author "$QA_LOGIN" \
            --marker "$UPDATE_MARK" \
            --body-file /tmp/update-note.md \
            || echo "the update note did not post — the branch update stands"
          echo "regate: PR #$PR updated onto $TIP — the reconcile sweep sends it back to the merge gate once the new head's checks finish green (DRE-9123)"
          exit 0
        else
          echo "update-branch refused for $SHA: $(cat /tmp/update-error.txt)"
        fi
      fi
    fi
    echo "merge failed with the head still at $SHA — real failure"
    # Name what the base branch requires and what is met, for the medic (DRE-4341).
    python3 .bureau-pipeline/scripts/code_owner_hold.py explain \
      --owners-file /tmp/owners.json \
      --check-runs-file /tmp/check-runs.json --author "$AUTHOR" || true
    # The slot goes back before the step goes red (DRE-10712).
    if [ "$CURRENT_MAIN" = on ]; then
      echo "merge slot: release after the failed merge — slot=$(slot_release)"
      sweep_wake
      CM_LINE="waiting — the merge failed with the head still at $SHA, and the merge slot was given back"
    fi
    exit 1
  fi
  echo "head moved since evaluation (was $SHA, now ${NOW:-unverifiable}) — not merging; the gate re-runs on the new head's events"
  exit 0
fi
merged
