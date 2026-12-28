#!/usr/bin/env python3
"""The merge gate's DECISION — the fleet's single highest-privilege call.

Extracted from inline shell in .github/workflows/merge-gate.yml (DRE-1992);
the pre-extraction shell is frozen at tests/fixtures/merge-gate.ba4305d.yml
and tests/test_merge_gate_decision_table.py proves this module reproduces
its decisions case-for-case. The workflow is now a thin caller: it gathers
the inputs from GitHub's own records and acts on this module's verdict —
no agent claims trusted, no human in the loop.

The conditions (all must pass), evaluated 0 → D → 1 → 2 → 3 → B → P → S → F
→ 4 → W → O.

FRESHNESS IS NOT A GATE (DRE-2416, CEO decision 2026-08-20 recorded on
DRE-2597; the rule lives in agent-bureau's
`architecture/decisions/adr-one-writer-per-fact.md`). The fleet does not
require up-to-date branches, and THIS GATE is the single writer of that
rule — not branch protection, which cannot hold it fleet-wide (the
reference deployment `EveryBite/atlas` returns 403 on its protection
endpoint) and which reads `required_status_checks.strict=false` on every
repo checked anyway. Condition 0 used to be BRANCH CURRENCY (DRE-1924) and
returned `update`, which re-merged the base into the branch; the new head
restarted the full CI suite, and on a busy repo the base moved again
before that suite finished. Portico PR 268 (DRE-2393, 2026-08-12) burned
four full CI runs in thirteen minutes on unchanged source, all green, and
still read BLOCKED — one restart per merge to main, on every open branch.
DRE-2274 (currency evaluated last) had already cut that to one restart per
readiness cycle; this card removes the restart for the case that never
needed it. Condition 0 is now CONFLICT: the only state a re-merge can
actually change.

THE ACCEPTED COST, named rather than left to be discovered: two
individually-green PRs can break the base together — the `asana` class
DRE-1924 existed for. It is caught in minutes by the push-to-main run
going red plus medic.yml filing a repair card
(`architecture/decisions/adr-red-main-auto-repair.md`), and made rare by
the disjoint-file-ownership rule. Nothing else about the gate relaxes: red
CI, a missing verdict, a stale verdict and a standing REQUEST_CHANGES all
still block exactly as before.

D. DEPENDABOT POLICY (DRE-2039) — applies ONLY to `dependabot/**`
   branches; agent/repair branches skip straight to condition 0 even if
   their commit messages happen to contain update-type strings. Branch
   names are attacker-choosable, so the PR author must be the literal
   `dependabot[bot]` (GitHub-reserved suffix — unforgeable); anything else
   on a dependabot-named branch is `human`. The semver level is proven
   DETERMINISTICALLY from Dependabot's own machine-readable commit
   metadata — the `update-type: version-update:semver-<level>` lines it
   embeds in every version-update commit message (the signal the official
   dependabot/fetch-metadata action parses; grouped PRs list one entry per
   updated dependency). EVERY update must be semver-minor or semver-patch
   to proceed to conditions 0-3 (currency, CI, bound critic APPROVE and
   the verifier all still gate — this condition never merges by itself).
   Dependabot writes no `update-type` line for a requirement-range update
   or a Docker tag (DRE-9525: seven such PRs waited on a person on
   2026-12-01, four green and approved), so when the commits carry none at
   all the level is proved from the second source, the PR's own diff
   (`pulls/{pr}/files`, `diff_proof`): every changed line must pair up as
   an old and new form of one requirement or one `FROM` image, each pair
   inside its major. The proof is a `note=` line in the run log on every
   decision after this condition; a pair that crosses or newly admits a
   major, or a line the gate cannot pair, is `human`, and files that
   cannot be read are `wait`. Commits that carry any `update-type` line
   are judged by those lines alone, and the diff is not read.
   Any semver-major — or NO provable level at all — is `human`: majors
   are a person's call, the gate posts the honest "waiting for human
   merge" state once and does nothing (no update-branch either). An empty
   commit record (listing-API blip → the workflow substitutes `[]`) is
   `wait`, fail-closed — never judge the semver level on unverifiable
   data, and never post the human state over a blip.

0. CONFLICT (DRE-2416) — GitHub's own `mergeStateStatus` for the PR. The
   literal `DIRTY` (a textual merge conflict) is `conflict`: the branch
   must be reconciled with its base before any answer can change, and
   `update-branch` cannot resolve a conflict — the FIX AGENT can, so the
   workflow dispatches it. Every other state proceeds; in particular
   `UNKNOWN` is GitHub still computing mergeability lazily (DRE-2121,
   which owns the re-read poll in reconcile), never a conflict — treating
   it as one would reintroduce the indefinite stall this card removes.
   This is a faithful move of the shell's `[ "$MSTATE" = "DIRTY" ]` arm
   into the tested decision, evaluated FIRST so it keeps the position it
   held in the shell: a conflicted branch reached the fix agent whatever
   its CI or verdict state, and still does.

   The branch-CURRENCY record (GET compare/{base}...{head_sha}, `.status`)
   is still read, but it no longer gates anything — a behind/diverged head
   merges like a current one, and the status is emitted as a `note=` so
   the run log says plainly that a behind-base head was merged on purpose.
   An unverifiable status is no longer `wait`: with currency out of the
   rule set, waiting on a record that decides nothing is pure starvation.
   The fail-closed direction that DOES still matter for that payload is
   the CONTENT id (DRE-2340): a blipped or truncated record yields no id,
   no carry, and a stale verdict then needs a fresh review.

1. CI — every check run on the PR's head SHA has completed green
   (conclusion success/skipped/neutral). The REVIEW workflow's own check
   runs are EXCLUDED: the critic's verdict COMMENT is the review's source
   of truth (condition 2), and a review run killed by an API blip must not
   deadlock the merge. Exclusion is by VERIFIED ORIGIN, never by name
   (DRE-1994): the old `endswith("review")` name test was attacker-nameable
   — check names come from PR-authored workflow files, so a failing job
   named `sneaky-review` was invisible to the all-green rule. Now a check
   run is excluded only if its check suite belongs to a workflow run that
   GitHub's own workflow-runs record attributes to an allowlisted review
   workflow FILE (path). GitHub gives every workflow run its own check
   suite, so a PR-authored workflow — whatever its jobs are named — can
   never place a check run inside the review workflow's suite. Residual
   (documented in tests/test_merge_gate_check_origin.py): a PR modifying
   the review stub at its own path still gets excluded — exactly the run
   class the exclusion targets, and exclusion grants no approval power
   (condition 2 still gates). No counted runs at all → wait (checks
   haven't reported yet).

   CI STILL RUNNING (DRE-5045). Check runs are not the whole record: a
   workflow run GitHub has QUEUED but not yet given any jobs has no check
   runs, so a rule that reads only check runs cannot see it. Portico #748
   (2026-09-26 22:45 PT) read "CI green" off Specimen (success) and prune
   (skipped) while its CI run sat queued with no jobs, asked to merge, and
   GitHub refused — the six required checks did not exist yet; #724 and
   #739 had the same signature. So condition 1 also reads the head's
   workflow-runs record (the same listing the exclusion above uses): a run
   that is not an allowlisted review workflow, was triggered by the commit
   (`COMMIT_EVENTS` — the gate's own run and a fix agent's are not CI of
   the head) and is not `completed` means CI is still running, and the gate
   waits exactly as it does for a pending check. A listing the workflow
   could not read (`UNREADABLE_WORKFLOW_RUNS`) waits too — it never reads
   as green. Every run completed evaluates exactly as before: the check
   runs alone still decide green or red.

   A CHECK GITHUB LEFT LISTED UNFINISHED (DRE-6570). On 2026-10-09
   GitHub left check run 114111594633 at `in_progress` for good, with
   `conclusion: success` and a `completed_at`, while its run read
   `completed`; the gate read only the status word and held an approved,
   all-green pull request (#894) for two and a half hours. So a check run
   counts as finished and green, whatever its `status`, when its conclusion
   is green, its `completed_at` is set and the workflow run it belongs to
   (by check suite, else by the run id in its `details_url`) reads
   `completed` in that same workflow-runs record. Any piece missing, or an
   unreadable record, waits as before. A read, never a write — nothing is
   re-run — and every decision past condition 1 carries a `note=` line
   naming each check read this way.

2. QA Critic — the latest critic verdict comment is APPROVE, bound to the
   PR's current head:
   - AUTHORSHIP (DRE-1987 / #57): only comments authored by the qa-bot App
     count. GitHub reserves the "[bot]" suffix, so no user account can
     impersonate it; the workflow derives the login from the same App key
     it merges with (app-slug of the minted token).
   - SHA BINDING (DRE-1990 / #60): qa-review.yml embeds the reviewed
     commit on the verdict line (`VERDICT: <X> @<full-sha>`). A verdict
     whose SHA is MISSING (pre-DRE-1990, or the neutral could-not-run
     status) or STALE (≠ the current head) is NO verdict — fail-closed,
     the gate waits for a fresh review. Code pushed after a genuine
     APPROVE must not ride that approval into main (PRs #13/#25 did).
   - CONTENT BINDING (DRE-2340): a verdict whose SHA is stale STILL binds
     when the PR's own contribution is provably unchanged — see the note
     below. Everything else about the SHA arm is untouched.
   - The SHA check runs BEFORE the APPROVE check, so a stale
     REQUEST_CHANGES reads as "no verdict — wait", not "hold".

CONTENT BINDING (DRE-2340) — what a branch update may NOT destroy.
The old conditions 0 and 2 were each right and together they livelocked:
the gate updated a stale branch, the update moved the head, the head move
unbound the verdict the gate was waiting for, and the critic re-reviewed a
branch that was stale again before it finished. Portico PR #205
(2026-08-09) earned seven APPROVE verdicts in 47 minutes and threw six
away — six complete, fully paid-for reviews — because `main` took 30
commits from other work in that window. DRE-2274 (currency evaluated last)
converted that waste; DRE-2416 removed the gate-initiated update that
caused it. The carry still matters: a head moves whenever the FIX AGENT
reconciles a conflicted branch, and that merge must not throw away a
verdict for a diff it did not touch.

So a verdict now also binds the CONTENT it was earned against: the sha256
of the three-dot compare record's `files[]` (scripts/verdict_content.py,
which documents the two properties this rests on). When the verdict's SHA
is no longer the head, it binds ONLY when ALL of:

  1. the verdict line carries a `content:<64-hex>` id, and
  2. the gate computed a non-None id for the CURRENT head (from the same
     compare payload condition 0 reads — no extra API call, and no chance
     of being handed an id for a different head), and
  3. the two ids are equal, and
  4. the verdict's SHA appears in the PR's own commit record
     (--pr-commits-file) — proof the reviewed commit is still in THIS PR's
     history and was not rewritten away. Record unavailable → no carry.

Anything else is today's `wait` (critic) / `hold` (verifier), unchanged.
The guarantee is intact: you cannot add code without changing content, so
any change to the PR's own diff kills the verdict; the id comes from
GitHub's own record, not from anything the author writes; authorship still
filters first. The one thing given up, stated plainly: after a clean base
merge the critic no longer re-reads its own unchanged diff in the light of
the new base. That residual is bounded — every commit on the base carried
its own bound APPROVE, and interaction risk is what CI on the base branch
exists to catch (DRE-1924's own motivating `asana` incident was a CI catch,
not a critic catch).

3. QA Verifier — scope-gated stage; it may simply never have run:
   - ABSENT verdict → not a gate (falls through).
   - PRESENT verdict proves the PR is in Verifier scope, so a MISSING or
     STALE SHA must HOLD for a fresh verify (DRE-1990 asymmetry — treating
     it as absent would fail OPEN and merge code the Verifier never ran).
   - STALE, ASKED AGAIN (DRE-7165). A verdict proves the scope of the head
     it was for, not of this one: the Verifier decides afresh on every head
     (`verify_scope.decide`, the rule's one writer) and, out of scope, posts
     nothing. agent-bureau #3741 (2026-10-12) had a PASS for 4a26218, a
     head 6b0dbca the Verifier declined as single-system with no UI signal,
     and a gate holding for a fresh verify that would never come. So the
     stale arm — a verdict for an older head that does not carry — asks
     that same function with the Verifier's two inputs at the CURRENT head:
     the compare record's `files[]` and the card snapshot. In scope holds,
     naming the signal; out of scope ignores the earlier verdict (never
     carried) and a merge says so in a `note=`; an input the gate cannot
     read — a failed compare read, a record at the 300-file cap, a card on
     the branch with no snapshot — holds, naming it. The Verifier reads an
     unreadable input as out of scope; the gate is the merge and holds. The
     card is read only after the stale hold, once per run, by the workflow.
   - Bound to the current head: PASS proceeds; SKIP is advisory and
     proceeds too (DRE-1991 / #61 — the Verifier brief promises a SKIP
     never blocks); anything else (FAIL, neutral) holds.
   - Same authorship rule as the critic: a forged FAIL could stall merges,
     a forged PASS could mask a real FAIL.

B. BASE (DRE-8503) — the pull request's own base branch, against the
   repository's default branch. On 2026-10-30 at 4:01 PM PT agent-bureau's
   gate merged #4373 into `agent/DRE-8273-initiatives-contract-pr` and #4372
   into `agent/DRE-7945-composer-at-foot-pr`: a stacked pull request, green
   and approved, merged into another agent branch. #4373's work landed on a
   branch that then merged on and was deleted, so it never reached the
   stack, and it was re-filed. A merge into a branch that is not the default
   is not a landing, so the gate never makes one: a base that is not the
   default branch is `hold`, naming both, until the pull request is
   retargeted — when the parent merges, the merge gate retargets it onto the
   parent's own base before it deletes the parent's branch, and deletes the
   branch only once GitHub confirms the retarget (DRE-10780,
   scripts/branch_cleanup.py). The workflow posts the hold once per head
   and reason, like any other hold. Either name missing or unreadable is
   UNKNOWN and holds: a blip is never "the base is the default branch".
   Evaluated after 2 and 3, so the pull request's own verdicts still speak
   first, and before every later condition, whose notes would say something
   else is all that is left. Condition 0 still comes first: a stacked pull
   request in conflict goes to the fix agent, which merges its OWN base.

P. PROOF RECORD (DRE-6141) — on a proof-record branch
   (`agent/DRE-<n>-proof-record`), the record `proof_record.py gather` read
   at the head: the one `.md` file the pull request adds under `docs/` or
   `architecture/`. On 2026-10-07 three records whose rows read
   `Not observed.` merged on green CI and an
   APPROVE — the critic approved them because they were honest about what
   they had not seen — and their cards closed Done. Every judged row of the
   criterion table must be met, by the reader the hygiene lane and the PROOF
   close share (`proof_record.shortfall`); a row not met, no table, no
   judged row, no record found or a record unread is `hold`, naming why.
   A `Not met. wording-only:` row counts as accepted only when the critic
   verdict condition 2 bound carries a matching `🔎 proof-row-accepted:`
   line (DRE-7949): the critic posts as the qa-bot and the proof run as the
   main bureau App, so the run that took the reading cannot accept its own
   row. The line anywhere else — another comment, the record itself — or a
   row opening `ACCEPTED by checker` holds, named the reading run's own.
   Not `wait`, which posts nothing, and not `human`, which invites a person
   to merge an unproven record by hand. After 2 and 3, so the critic's own
   REQUEST_CHANGES still reads as the critic's hold (DRE-5931 re-runs on
   it); a re-run that amends the record until every row is met lifts it.

S. STACK (DRE-4103) — the OTHER open pull requests this branch carries.
   On 2026-09-16 17:08 PT agent-bureau #2585 (APPROVE) was merged by gate
   run 35165261547 with a branch built on #2583 and #2582, both standing
   under REQUEST_CHANGES. The merge commit made all three heads reachable
   from `main`, GitHub marked the two rejected pull requests merged, and
   linear-sync closed all three cards Done. Every condition above is about
   the pull request the event named; none asked what else its branch
   carries, so any rejected pull request could be landed by opening one
   approved pull request on top of it.

   This asks. `stacked_prs.py gather` (the workflow) lists the repo's open
   pull requests and reads the thread of each one whose HEAD is among the
   commits this merge would bring into the base — the `commits[]` of the
   same compare record condition 0 reads. For each, the critic's latest
   verdict must be APPROVE bound to that pull request's own head, read with
   the same authorship and anchored-marker rules as condition 2. Anything
   else — REQUEST_CHANGES, no review, an approval of an older commit — is
   `hold`, naming each blocking pull request and what stands on it; the
   workflow posts that on the PR. A parent that has merged is not open and
   blocks nothing, so an all-approved stack merges exactly as before.

   UNKNOWN holds: a listing that failed is never "no open pull requests",
   and a blipped or truncated commit record is never "carries none of
   them" (with nothing else open, the commit record is not needed at all).

   Past 250 commits (DRE-10751) the compare's list is always truncated, so
   on 2026-12-14 DeltaSolv #304 (305 commits, approved, green) held on
   UNKNOWN with nothing that would ever clear it. There the gatherer asks
   the same question another way — one ancestor read per other open pull
   request — and this condition decides over those answers by the same
   rule. A read that failed, an open pull request it never asked about, or
   an answer for another head is UNKNOWN and holds. What the longer check
   cost, and where it stopped, is said in a note — never in the reason,
   which is the hold note's marker and must not change between wakes on
   one head.
   Rejected work on a pull request that has not merged (DRE-10779). On
   2026-12-14 DeltaSolv #349 landed #348's rejected commit `2c3c6117`: #348
   had closed one second earlier and its head had moved on to the fix, so
   the rule above never asked about it. The condition now also reads every
   other pull request that has not merged, open or closed, whose history
   this branch shares: R is the commit its newest critic REQUEST_CHANGES
   names, A the commit of the newest APPROVE after that, H its final head.
   With A, the branch holds while it carries R and not A. Without A, it
   holds while it carries C's oldest commit or R — and, for a closed pull
   request, does not carry H, or H is R (a bundle that absorbed a pull
   request rejected at its final head clears only by a rebuild). A closed
   pull request is no candidate when it was filed from this pull request's
   own head branch. "Carries" leaves out a commit already in the base, so
   every hold names a route that lifts it, and the reason says which
   (`rejected_reading`). A carried open pull request this rule and the one
   above both hold is named once, by the rule above. With any closed pull
   request among the blockers, the stack note's marker (`stack_mark`) is
   bound to the head: DRE-10802's review lane reads it, because nothing
   but a new head lifts that hold. A read that cannot be proved holds as
   UNKNOWN. The residuals of both readings are in stacked_prs.py's
   docstring. Evaluated after 2 and 3 (the pull request's
   own REQUEST_CHANGES is the more direct answer) and before F and 4, whose
   notes would otherwise say a merge is all that is left.

F. FIX RUN IN FLIGHT (DRE-4486) — the Agent Fix lane's own record for this
   pull request. A fix run can still be working a PR when this gate merges
   it; when the fix finishes it pushes to the PR's branch, which has
   already merged, and the commit is on `origin` and on no path to `main`
   while the card reads Done. It has happened at least four times:
   portico #611 (DRE-4183) merged 08:34:12Z and took `9f1b7542` nine
   minutes later — the live bug that fix was for is now DRE-4460; portico
   #351 (DRE-2637) merged 18:55:47Z and took `72964abd` four minutes
   later; DRE-2227 was recovered as DRE-2989 ("stranded on its branch, and
   the card reads Done"); DRE-2591 "stranded a better version on a dead
   branch". Every one was handled as a recovery and none filed the
   prevention.

   `--match-head-commit` (condition below, in the workflow) already stops
   the other direction — a fix that pushes BEFORE the merge moves the head
   and GitHub refuses the merge. Nothing asked the opposite question, so
   this does: a run queued or running FOR this PR is `wait`. The CEO chose
   the gate as the primary remedy on 2026-09-21 (signed console answer);
   the fix loop's own refusal to push onto a merged branch and the
   reappearing-branch detector are the belt and the net, in
   scripts/stranded_fix.py.

   Attribution is exact where GitHub gives it and bounded where it does
   not: a run in flight that GitHub attributes to NO pull request (zero
   jobs while pending on its concurrency group, or a repo riding a release
   tag older than DRE-2908) reads as "could be any PR" and waits.
   Unreadable waits too — a blip that read as "no fix run running" is
   precisely this failure.

   One unattributed run is not waited on (DRE-9773): a run GitHub will
   never start — `queued`, its job list read and empty, and created more
   than `stranded_fix.DEAD_QUEUED_RUN_MINUTES` ago. GitHub's Actions
   incident of 2026-12-07 left Agent Fix run 47899844889 exactly so, and
   every gate in bureau-pipeline waited on it for two hours. Such a run is
   passed over and named on stderr, one `fix-lane: passed over …` line per
   run; `stranded_fix.dead_queued_minutes` is the one judgment, and the
   sweep's `dead_fix_run:<repo>` alert asks it too.

   Evaluated after 1-3 and BEFORE condition 4, because condition 4's note
   claims "everything else is green, so marking it ready for review is all
   that is left", and with a fix run in flight that sentence is false.
   After condition 0 for the mirror reason: a conflicted branch must still
   reach the fix agent, or a DIRTY pull request with a queued fix run has
   nothing left that can move it. And after condition 2, so a standing
   REQUEST_CHANGES still reads `hold` — the run in flight is the one
   working that very verdict, and `hold` is the more informative answer.

4. DRAFT (DRE-3467) — GitHub's own `isDraft` for the PR. GitHub will not
   merge a draft under any circumstances: `mergePullRequest` answers
   "Pull Request is still a draft" and `gh pr merge` exits 1. The gate
   asked every other question about the head and never that one, so on
   2026-09-08 it decided `merge` for PR #323 (head 09b52e93, `isDraft:
   true`) twice, and the run went red twice on a pull request whose code
   nothing was wrong with. A draft is `human` — the not-ready arm
   condition D already built: merge-gate.yml posts the honest
   "waiting for human merge" state ONCE, exits 0, and touches nothing.
   Marking the PR ready for review is the human act, and the gate merges
   it on its next wake; nothing about the decision is remembered.

   Evaluated LAST, after 1-3, deliberately: a draft with red CI or no
   bound verdict is ordinary work in progress — the rest of this pipeline
   already reads a draft that way (reconcile.py skips drafts in its
   conflict sweep, its no-checks watchdog and its no-verdict sweep: "a
   draft is work in progress, not a stranding") — and it reads as today's
   `wait`, with no note posted. The note lands only for the case this
   condition exists for, where the draft flag is the ONE thing standing
   between the pull request and `main`. Condition 0 keeps its position
   ahead of it: the gate still dispatches the fix agent on a conflicted
   draft, and the fix agent waits on a draft until it is marked ready
   for review, ending with no work (DRE-10791, `resolve_fix_pr.sh` step
   6b).

W. WHAT'S NEW LINE (DRE-5511) — the pull request body's `What's new:` line
   (`standards/whats-new.md`), read by `whats_new.py`. The critic sends a
   lineless pull request back first; this is the deterministic backstop for
   a review that was carried or skipped. A branch that owes a line
   (`required_for`), opened after the cutover (`enforced_for`), whose body
   has no line, any line that does not parse, or `none` beside a real line
   (DRE-12678) is `hold`, its reason opening `What's new: `.
   OFF — never a hold — when no body was passed or the body file is empty,
   and when the creation time is empty or unparseable or there is no cutover
   file: a blip never holds a pull request on a fact nobody read. Evaluated
   after condition 4, so it never pre-empts a pending review, a stack hold
   or a fix in flight. Wording is the critic's, not the gate's.

O. CODE-OWNER REVIEW (DRE-4341) — the base branch's rules, the pull
   request's reviews and CODEOWNERS, gathered by `code_owner_hold.py gather`
   and read by `code_owner_hold.read_owners`. On 2026-09-19 Portico #616 was
   green and approved, the gate decided `merge`, and GitHub refused it five
   times over nine hours — "the base branch policy prohibits the merge" —
   because a ruleset requires the review of the owner CODEOWNERS names for a
   folder the pull request touched. Each refusal was logged as a real
   failure and nobody was asked for anything.

   UNMET is `hold`, naming whose review is missing and for which folders;
   the workflow posts that once per head on the PR and parks the card in
   Green Light for that person (`code_owner_hold.py hold`). UNKNOWN — any
   read that failed, or an approval that cannot be proved to be an owner's —
   is NOT a hold: the gate merges as before, so a refusal still fails the
   step loudly, never a silent hold. Evaluated LAST, after conditions 4 and
   W, so the approval the note asks for is the one thing left.

A. THE OWNER'S ANSWER (DRE-13710) — under `prelaunch` only, and only when every
   condition above, G and R included, would merge: `owner_answer_gate.py` says
   whether the pull request changes something the owner has to say yes to.
   `clear` merges as before, `hold` holds, and `wait` or any word it does not
   know waits. The gate asks for the answer (`owner_answer=ask`) where none was
   passed, and the workflow merges nothing until it has one. The answer can stop
   a merge and never cause one. It follows the project's own stage, so an unread
   `main`, which is gated as `live`, does not skip it.

STRUCTURED / ANCHORED verdict parsing (DRE-1992 scope note, 2026-07-09):
a comment merely QUOTING a verdict marker must not count as one. A comment
is a verdict comment only if its FIRST LINE starts with the marker
(optionally preceded by the producer's emoji — never by a quote prefix like
"> "), and the verdict token only counts in the structured position the
producers emit: `<marker> — VERDICT: <TOKEN> … @<sha>`. The old shell's
contains()/glob matching could be satisfied by quotation or prose; the
four sanctioned differences are documented as delta rows in
tests/test_merge_gate_decision_table.py.

Contract with merge-gate.yml:
  stdin/argv: --head-sha, --qa-login, --check-runs-file (the raw REST
    payload of GET /repos/{repo}/commits/{sha}/check-runs, every page of it
    as `gh api --paginate --slurp` writes it, DRE-6532), --comments-file
    (the raw REST payload of GET /repos/{repo}/issues/{pr}/comments),
    --workflow-runs-file (the raw REST payload of
    GET /repos/{repo}/actions/runs?head_sha={sha} — the verified-origin
    record for the review-run exclusion and the unfinished-run record,
    DRE-5045; `UNREADABLE_WORKFLOW_RUNS` when the read failed), --compare-file (the raw payload
    of GET /repos/{repo}/compare/{base}...{head_sha} — the content-binding
    record, DRE-2340; its `.status` is reported as a note and gates
    nothing, DRE-2416), --merge-state (GitHub's own `mergeStateStatus` for
    the PR — the conflict record, DRE-2416), --is-draft (GitHub's own
    `isDraft` for the PR as the JSON literal `true`/`false` — the draft
    record, DRE-3467; omitted claims not-a-draft, anything else is exit 2),
    --review-workflows (optional
    comma-separated allowlist of review workflow paths), --head-branch /
    --pr-author / --pr-commits-file (the raw REST payload of GET
    pulls/{pr}/commits) — the dependabot-policy record (DRE-2039) AND the
    content-binding commit record (DRE-2340 condition 4), --stack-file
    (the record `stacked_prs.py gather` writes — condition S, DRE-4103;
    unreadable holds), --owners-file (the record `code_owner_hold.py
    gather` writes — condition O, DRE-4341; unreadable is UNKNOWN and merges
    as before), --pr-body-file / --pr-created-at (the pull request's body
    and GitHub's `createdAt` — condition W, DRE-5511; an empty or unreadable
    body, or an empty or unparseable time, is OFF), --proof-record-file (the
    record `proof_record.py gather` writes — condition P, DRE-6141; on a
    proof-record branch unreadable holds, elsewhere it is not read),
    --card / --card-snapshot-file (the card the branch names and the
    snapshot `card_snapshot.py take` wrote — condition 3's scope record,
    DRE-7165; a card with no readable snapshot holds), all optional;
    omitted = the pre-DRE-2039/2416 behavior for every caller that never
    passes them. The compare payload must NOT be trimmed (DRE-2340): its
    `files[]` is what the head's content id is computed from.
  stdout: zero or more `note=` lines, then exactly one `decision=` line
    (merge | conflict | wait | hold | human) and one `reason=` line (plain
    English), then — only when a verdict was honoured across a head change
    — a `carried=` line naming the reviewed commits and a
    `carried_content_id=` line, which the workflow turns into the PR
    comment that explains the carry; and — only on a stack hold — a
    `stacked_on=` line naming the blocking pull requests (`#2582, #2583`),
    which the workflow turns into the note it posts on the PR; and —
    whenever --owners-file was passed (condition O, DRE-4341) — a
    `code_owner_review=` line (met | unmet | not_required | unknown), plus,
    only on a code-owner hold, an `owner_hold=` line carrying JSON
    `[{"owners": […], "folders": […]}, …]` for the note and the card; and —
    only on the stale-verifier hold decided with no --card-snapshot-file —
    a `verifier_scope=ask` line, on which the workflow reads the card once
    and runs the decision again with it (DRE-7165).
  exit 0 = decided; exit 2 = malformed input (the job fails loudly and
    nothing merges — never fail open).

wait vs hold vs conflict vs human: `wait` means the gate expects a future
event to change the answer (CI finishing, a fresh review of the current
head); `hold` means an explicit negative verdict is standing
(REQUEST_CHANGES, Verifier FAIL — or, since DRE-4103, anything short of an
APPROVE on an open pull request this branch carries) and only a new
verdict, or that pull request's own merge, lifts it — or, since DRE-4341, a
required code-owner review is missing and only that person's approval
lifts it — or, since DRE-6141, a proof record is not proven and only a new
head whose record is lifts it;
`conflict` means the branch cannot merge until it is reconciled with its
base (DRE-2416) and the workflow dispatches the fix agent; `human` means
the gate will not merge this PR as it stands and no event it watches will
change that — a person must act, by merging a dependabot major by hand
(DRE-2039) or by marking a draft ready for review (DRE-3467): the workflow
posts that state once and stops. None of the four merges.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

# The verdict↔content binding lives in ONE module (DRE-2340, trap 4):
# should_review_pr and reconcile read it from here too, so the gate, the
# review-skip and the sweep can never drift about what a verdict binds.
from verdict_cause import verdict_serious
from verdict_content import content_id, verdict_content_id  # noqa: F401

# Condition F's record (DRE-4486). The lane parse, the refusal wording and the
# fix loop's own two halves live in ONE module, for the reason the import
# above exists: the gate, the fix run and the sweep must never drift about
# what "a fix run is in flight for this pull request" means.
from stranded_fix import lane_refusal, passed_over_line, read_lane  # noqa: E402

# Condition S's record (DRE-4103). "Which open pull requests does this branch
# carry" lives in ONE module, read by the gatherer that fetches their threads
# and by this gate that reads their verdicts — the same reason as above.
import stacked_prs  # noqa: E402

# Condition O's record (DRE-4341). What the base branch's rules, the pull
# request's reviews and CODEOWNERS say about a required code-owner review is
# read in ONE module, by the gatherer, the gate and the hold arm alike.
import code_owner_hold  # noqa: E402

# Condition W's record (DRE-5511). Which branches owe a `What's new:` line,
# when the rule is on and what a line must look like live in ONE module, read
# by the gate, the critic's context, the collector and the train alike.
import whats_new  # noqa: E402

# Condition 3's scope question (DRE-7165). Whether the Verifier gates a pull
# request is decided in ONE function, `verify_scope.decide`, which verify.yml's
# scope step calls too: the gate asks it and restates no part of the rule.
import verify_scope  # noqa: E402
from verdict_content import COMPARE_STATUSES, MAX_COMPARE_FILES  # noqa: E402

# Condition 1's record (DRE-6532). Every shape `gh api` writes for a commit's
# check runs — the bare object, a flat list, the array of pages
# `--paginate --slurp` writes — is read in ONE function, the one the fix
# loop's unfixable-check rule and the sweep already read through.
from unfixable_checks import _check_runs  # noqa: E402

CRITIC_MARKER = "QA Critic"
VERIFIER_MARKER = "QA Verifier"

# Every note the gate posts names itself with this on its first line —
# `⏸️ Merge gate: declined @…`, `♻️ Merge gate: refreshed onto …` — and every
# note a branch write of its own leaves opens with the second: the two
# refreshes (DRE-4912, DRE-6871) and the out-of-date update (DRE-6195). That
# opener is the gate's ask to be evaluated again once the new head's checks
# finish (DRE-9123): its next look hangs on a CI-completion wake that the
# refreshed heads of agent-bureau #4639 and #4641 never raised, so the
# reconcile sweep keeps the ask (`reconcile.refresh_pending`). Written by
# scripts/evaluate_and_merge.sh, whose three notes
# tests/test_regate_green_unmerged.py holds to this spelling.
GATE_NOTE_MARK = "Merge gate: "
REFRESH_NOTE_OPENER = "♻️ " + GATE_NOTE_MARK

# Workflow FILES whose runs are the review stage — their check runs are
# excluded from condition 1 by verified origin (DRE-1994). Paths as GitHub
# records them on the workflow RUN, not names a PR can choose.
DEFAULT_REVIEW_WORKFLOWS = (
    ".github/workflows/qa-review.yml",  # the product-repo critic stub
    ".github/workflows/pr-review.yml",  # bureau-pipeline's own critic
)

# The events whose runs are checks OF a commit — the ones the commit itself
# triggered (DRE-3263). On a PR head every run is one of these, so condition
# 1 never needed to ask. On the DEFAULT branch's head the same SHA also
# carries every `workflow_run` / `issue_comment` / `workflow_dispatch` /
# `schedule` / `repository_dispatch` run in the repository — a fix agent on
# an unrelated PR, the medic, the sweep — because that is the ref GitHub
# runs them on. Those runs say nothing about the commit, and the release
# train's green-at-SHA read them as pending: on 2026-09-06 11:36 PT the
# console's first supervised release waited on `call / fix PR #2325` and
# `call / fix PR #2328`. `gating_check_runs` below is the ONE classifier the
# gate and the train share, and it reads the event from GitHub's own
# workflow-runs record — never a check's name, which for every reusable
# stub is just `call / <job>`.
COMMIT_EVENTS = frozenset({"push", "pull_request", "pull_request_target"})

# Green = completed with a conclusion GitHub treats as non-blocking.
GREEN_CONCLUSIONS = frozenset({"success", "skipped", "neutral"})

# What merge-gate.yml writes in place of the workflow-runs listing when the
# read FAILS (DRE-5045). Deliberately not `{"workflow_runs":[]}`: that is a
# read that succeeded and found no runs, and a blip must never look like "no
# workflow run is still running" — the queued run a blip hides is exactly
# the one condition 1 has to wait for.
UNREADABLE_WORKFLOW_RUNS = '{"readable":false}'

# The run a check run belongs to, read off its `details_url` when it carries no
# check suite (DRE-6570): GitHub writes `…/actions/runs/<run id>/job/<job id>`.
_RUN_URL_RE = re.compile(r"/actions/runs/(\d+)(?:/|$)")
# The clock the run-log line reads in, as the incident timelines are written.
_PT = ZoneInfo("America/Los_Angeles")

# GitHub compare/{base}...{head} status values: the head is current when it
# contains the base's tip, behind when the base has commits the head lacks.
# Since DRE-2416 this decides NOTHING — it only shapes the note that records
# a behind-base merge in the run log.
CURRENT_STATUSES = frozenset({"ahead", "identical"})
STALE_STATUSES = frozenset({"behind", "diverged"})

# GitHub's `mergeStateStatus` for a textual merge conflict (DRE-2416). The
# other states (CLEAN / UNSTABLE / BLOCKED / BEHIND / HAS_HOOKS / DRAFT /
# UNKNOWN) are not conflicts and never route to the fix agent — matching the
# shell arm this replaced, which tested this one literal.
CONFLICTING_MERGE_STATE = "DIRTY"

# The draft record (DRE-3467) as `gh pr view --json isDraft` renders it: the
# JSON literal, lower-cased. Omitted ('') is not-a-draft — the pre-DRE-3467
# behavior for every caller that never passes it. Anything ELSE is a caller
# that broke, and main() exits 2 rather than guessing: a mistyped value must
# not read as "not a draft" and re-arm the very failure this condition is
# here to stop.
DRAFT_VALUES = {"": False, "true": True, "false": False}

# Dependabot policy (DRE-2039). The author check anchors the leniency to
# the real Dependabot App — GitHub reserves the "[bot]" suffix, so no user
# account can wear this login; branch names, by contrast, are free text.
DEPENDABOT_BRANCH_PREFIX = "dependabot/"
DEPENDABOT_LOGIN = "dependabot[bot]"

# Dependabot's machine-readable semver signal: one `update-type:` line per
# updated dependency in the commit-message trailer (grouped PRs list them
# all) — the same record dependabot/fetch-metadata parses. Level captured
# permissively so an unknown future level is SEEN (and refused as
# not-provably-safe) rather than invisible.
_UPDATE_TYPE_RE = re.compile(
    r"^\s*update-type:\s*[\"']?version-update:semver-([a-z]+)[\"']?\s*$", re.M
)
MERGEABLE_UPDATE_TYPES = frozenset({"minor", "patch"})

# Condition D's second source (DRE-9525): Dependabot writes no `update-type:`
# line for a requirement-range update or a Docker tag, so the level is proved
# from the pull request's own diff — the `-`/`+` lines of `pulls/{pr}/files`.
# A requirement line (requirements*.txt, or a quoted string in a
# pyproject.toml): name, optional extras, comma-separated clauses.
_REQUIREMENT_RE = re.compile(
    r"^\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*"
    r"(\[[^\]]*\])?\s*([^;]*?)\s*(;.*)?$"
)
_PYPROJECT_STRING_RE = re.compile(r"""^\s*(["'])([^"']*)\1\s*,?\s*$""")
_CLAUSE_RE = re.compile(r"^(~=|==|!=|<=|>=|<|>)\s*(\d+(?:\.\d+)*)(\.\*)?$")
# `FROM [--platform=…] <image>:<tag> [AS <stage>]`.
_FROM_RE = re.compile(
    r"^\s*FROM\s+((?:--platform=\S+\s+)?)(\S+)((?:\s+AS\s+\S+)?)\s*$", re.I
)
# A dotted numeric version, then a suffix that opens with a separator.
_IMAGE_TAG_RE = re.compile(r"^(\d+(?:\.\d+)*)((?:[-_][A-Za-z0-9._-]*)?)$")

# A full 40-hex SHA anywhere on the verdict line (`@<sha>`), as the
# producers append it. Abbreviated SHAs deliberately do not bind.
_SHA_RE = re.compile(r"@([0-9a-f]{40})")

# Anchor: the marker must OPEN the first line, allowing only the producer's
# short emoji/badge prefix ("🔎 ", "🧪 ") — never a markdown quote (">") or
# leading prose. This is what makes quoting a verdict inert.
_ANCHOR = r"^\s*(?:[^\w\s>]{1,4}\s+)?"
_HEAD_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _marker_re(marker: str) -> re.Pattern:
    return re.compile(_ANCHOR + re.escape(marker) + r"\b")


def _verdict_re(marker: str) -> re.Pattern:
    # The structured position the producers emit:
    #   { echo "🔎 QA Critic — $(head -1 verdict.md) @${REVIEWED_SHA}"; … }
    # i.e. `<marker> — VERDICT: <TOKEN>` (em-dash), optional trailing prose.
    return re.compile(_ANCHOR + re.escape(marker) + r"\s+—\s+VERDICT:\s*([A-Z_]+)")


@dataclass
class Decision:
    action: str  # merge | update | wait | hold | human
    reason: str
    notes: list = field(default_factory=list)
    #: Verdicts honoured across a head change (DRE-2340), as
    #: "critic@<reviewed-sha>" / "verifier@<reviewed-sha>". Empty on every
    #: ordinary decision. The workflow posts a PR comment when it is not —
    #: today `decision=update` posts nothing at all, which is why PR #205's
    #: six merge commits look inexplicable on the timeline.
    carried: list = field(default_factory=list)
    #: The head content id the carry was proved against; None when nothing
    #: was carried.
    content_id: Optional[str] = None
    #: Condition S (DRE-4103): the open pull requests this branch carries
    #: that are not approved, by number. Non-empty only on a stack hold; the
    #: workflow posts the refusal on the PR when it is.
    stacked_on: list = field(default_factory=list)
    #: The stack note's marker on that hold (DRE-10779, `stack_mark`): today's
    #: text with every blocker open, the head-bound closed form otherwise.
    stack_mark: str = ""
    #: Condition O (DRE-4341): `code_owner_hold`'s reading of the code-owner
    #: requirement (met / unmet / not_required / unknown), or None when the
    #: caller passed no owners record.
    code_owner_review: Optional[str] = None
    #: On a code-owner hold, whose review is missing and for which folders —
    #: `(((owner, …), (folder, …)), …)`. Empty on every other decision.
    owner_hold: tuple = ()
    #: Condition 3 (DRE-7165): True only on the stale-verifier hold decided
    #: with no scope record. The workflow then reads the card once and asks
    #: again with it (`verifier_scope=ask`).
    ask_verifier_scope: bool = False
    #: The release stage (DRE-10719): True only when the caller passed no
    #: stage and the decision stopped at condition 2 or is a merge that is
    #: not a repair's (DRE-10733's condition R), the places a `prelaunch`
    #: reading could change it. The workflow then reads the stage once and
    #: asks again with it (`stage=ask`).
    ask_stage: bool = False
    #: True only on a `prelaunch` merge with no critic APPROVE bound to the
    #: head: the review was not waited for, and the workflow says so after
    #: the merge and runs the follow-up filer (`skipped_review=true`).
    skipped_review: bool = False
    #: Condition A (DRE-13710): True only on a `prelaunch` merge decided with no
    #: owner's answer. The workflow asks for it and decides again
    #: (`owner_answer=ask`); it never merges on a decision that still asks.
    ask_owner_answer: bool = False


#: The release stages (DRE-10719, `standards/release-stage.md`), spelled as
#: `release_stage.py read` prints them. Anything but `prelaunch` is `live`.
STAGE_PRELAUNCH = "prelaunch"
STAGE_LIVE = "live"
#: No stage could be read: gated as `live`, and a merge waits (DRE-13710).
STAGE_UNREAD = "unread"
#: The one decision-check answer a stage change merges on.
STAGE_DECISION_VERIFIED = "verified"
STAGE_DECISION_UNVERIFIED = "unverified"
STAGE_DECISION_UNKNOWN = "unknown"

#: What `red_main_hold.py read` answers about the default branch (DRE-10733).
#: `red` is red with its repair in flight, the one answer that holds;
#: `unrepaired` is red with no repair coming, and holds nothing; `unknown` is
#: a failed read, and gates the pull request as `live`.
MAIN_GREEN = "green"
MAIN_RED = "red"
MAIN_UNREPAIRED = "unrepaired"
MAIN_UNKNOWN = "unknown"
MAIN_STATES = (MAIN_GREEN, MAIN_RED, MAIN_UNREPAIRED, MAIN_UNKNOWN)
#: The repair's head branch prefix: the one pull request the hold lets merge.
REPAIR_BRANCH_PREFIX = "repair/"
#: How the red-main wait's reason opens. DRE-10712's merge slot reads it.
RED_MAIN_WAIT_OPENER = "main is red at"

#: What `owner_answer_gate.py` says about a pull request (DRE-13710). Only the
#: first merges; any word that is not one of the three waits.
OWNER_CLEAR = "clear"
OWNER_WAIT = "wait"
OWNER_HOLD = "hold"
OWNER_ANSWERS = (OWNER_CLEAR, OWNER_WAIT, OWNER_HOLD)
#: How condition A's reason opens. The merge slot reads it.
OWNER_ANSWER_OPENER = "owner answer: "
#: Condition A's reason while the stage is unread. evaluate_and_merge.sh reads its
#: first words, and leaves the note below, which the sweep answers
#: (`reconcile.regate_unread_stage`).
STAGE_UNREAD_WHY = ("the project's stage could not be read, so whether the "
                    "owner has to say yes is unknown")
STAGE_UNREAD_NOTE = "⏳ " + GATE_NOTE_MARK + "stage unread"


@dataclass(frozen=True)
class VerifierScope:
    """`verify_scope.decide`'s answer at the current head (DRE-7165), or why
    the gate could not ask it: `decision` is None and `unreadable` names the
    input it could not read."""
    decision: Optional[verify_scope.Decision] = None
    unreadable: str = ""


def read_verifier_scope(compare_payload, card: str, snapshot_path: str) -> VerifierScope:
    """Ask the Verifier's own rule whether it gates the current head, with the
    two inputs the Verifier reads (DRE-7165): the changed paths — every
    `filename` in the three-dot compare record's `files[]`, the diff `gh pr
    diff --name-only` lists — and the card, out of the snapshot
    `card_snapshot.py take` wrote.

    An input that cannot be read is NOT "no signal" here, although the
    Verifier reads it so: the gate is the merge, and an unreadable input must
    never admit one. A failed compare read (`{}`), a record at GitHub's
    300-file cap (the list may be cut off) and a card on the branch with no
    snapshot are each `unreadable`. A branch naming no card (`card` empty)
    gives no card signal, as it does the Verifier, and the paths decide; so
    does a snapshot with an empty description (`card_from_snapshot`'s rule).
    """
    if not isinstance(compare_payload, dict) or compare_payload.get("status") not in COMPARE_STATUSES:
        return VerifierScope(unreadable="the compare record is unreadable (a failed read), "
                                        "so there are no changed paths to ask with")
    files = compare_payload.get("files")
    if not isinstance(files, list) or not all(
            isinstance(f, dict) and f.get("filename") for f in files):
        return VerifierScope(unreadable="the compare record carries no readable files list")
    if len(files) >= MAX_COMPARE_FILES:
        return VerifierScope(unreadable=f"the compare record lists {len(files)} files, "
                                        "GitHub's cap, so the list may be cut off")
    snap = None
    if card:
        import card_snapshot  # only on this path, as verify_scope reads it

        if card_snapshot.load(snapshot_path) is None:
            return VerifierScope(unreadable=f"no snapshot of {card} — a failed Linear "
                                            "read or a Linear hold")
        snap = verify_scope.card_from_snapshot(snapshot_path)
    changed = [str(f["filename"]) for f in files]
    return VerifierScope(decision=verify_scope.decide(changed, snap))


def _scope_signals(decision) -> str:
    """The signals that put a head in the Verifier's scope, for a reason."""
    signals = []
    if decision.design:
        signals.append("design: the card carries a design line")
    if decision.ui_role:
        signals.append("ui_role: a UI role label on a frontend diff")
    if decision.multi:
        signals.append("multi: " + ", ".join(sorted(decision.buckets)))
    return "; ".join(signals) or "in scope"


def first_line(body: Optional[str]) -> str:
    body = body or ""
    return body.splitlines()[0] if body else ""


def opens_with_marker(body: Optional[str], marker: str) -> bool:
    """True when `body`'s FIRST line OPENS with `marker` (only the producer's
    short emoji/badge prefix allowed) — the one predicate that separates a
    comment that IS a thing from a comment that MENTIONS one.

    Every producer on the PR — the critic, the verifier, the merge gate's
    status note — writes under the SAME qa-bot login, because they are steps
    of one App and not distinct identities. Authorship therefore cannot tell
    them apart, and `marker in body` cannot either: prose quoting a marker
    satisfies it. This anchor is what makes a quote inert, and it is shared
    rather than restated because both readers of it decide whether a comment
    survives (`gate_note.matching_notes` prunes what it selects, and it
    pruned the critic's verdict for quoting the gate's status line — run
    34417968508, red main).
    """
    return bool(_marker_re(marker).match(first_line(body)))


def flatten_pages(data) -> list:
    """One comment list from either payload shape (DRE-2030, DRE-4139).

    `gh api --paginate --slurp` emits one array PER PAGE, so the record a
    workflow writes is an array of arrays; a caller that already holds a flat
    array passes it through unchanged. Lived in fix_context until DRE-4139
    made the gate a reader of the same record — fix_context imports this
    module, so the definition moved down rather than being copied, and
    `fix_context.flatten_pages` is this function.

    Why the gate needs it at all: the unpaginated fetch it used to make saw
    GitHub's default page size of 30 — the OLDEST 30 comments — so on any PR
    past thirty the verdict window was frozen and no new verdict could ever
    enter it (agent-bureau#2588). Bare `--paginate` is not the fix: it prints
    one JSON array per page back to back and `json.load` raises. `--slurp`
    without this is not either: the gate would then call `.get` on an inner
    LIST. Both are a red run, which is worse than the wait they replace.

    Raises ValueError on anything that is not provably a comment record, so
    an unreadable payload fails closed at the caller rather than arriving as
    a partial list.
    """
    if not isinstance(data, list):
        raise ValueError("comments payload must be a JSON array")
    if data and all(isinstance(page, list) for page in data):
        data = [c for page in data for c in page]
    if not all(isinstance(c, dict) for c in data):
        raise ValueError("comments payload must contain comment objects")
    return data


def latest_verdict_comment(comments, qa_login: str, marker: str) -> Optional[str]:
    """Body of the LATEST comment that (a) is authored by the qa-bot App and
    (b) opens with the marker on its first line. None if no such comment —
    forged, human, deleted-account, and quoting/prose comments are invisible,
    not merely non-approving."""
    latest = latest_verdict_record(comments, qa_login, marker)
    return None if latest is None else latest.get("body") or ""


def latest_verdict_record(comments, qa_login: str, marker: str) -> Optional[dict]:
    """The comment record `latest_verdict_comment` reads the body of — for
    condition P, which also needs its `html_url` (DRE-7949)."""
    latest = None
    for c in comments:
        user = c.get("user") or {}
        if user.get("login") != qa_login:
            continue
        if not opens_with_marker(c.get("body"), marker):
            continue
        latest = c
    return latest


def verdict_sha(line: str) -> Optional[str]:
    m = _SHA_RE.search(line)
    return m.group(1) if m else None


def verdict_token(line: str, marker: str) -> Optional[str]:
    """The structured verdict token (APPROVE / REQUEST_CHANGES / PASS /
    FAIL / SKIP), or None when the line carries no structured verdict
    (neutral could-not-run status, prose)."""
    m = _verdict_re(marker).match(line)
    return m.group(1) if m else None


def review_suite_ids(workflow_runs, review_workflows) -> frozenset:
    """Check-suite ids of the runs produced by the review workflow files —
    the verified-origin record (DRE-1994). GitHub attributes every workflow
    run to its workflow FILE (`path`) and gives it its own check suite
    (`check_suite_id`), so a check run ties back to its producing file by
    suite membership; the names a PR chooses for its jobs never enter into
    it. Runs without a suite id never match (a suite-less check run must
    not be excludable via a None match)."""
    return frozenset(
        r["check_suite_id"]
        for r in workflow_runs
        if r.get("path") in review_workflows
        and r.get("check_suite_id") is not None
    )


def gating_check_runs(check_runs, workflow_runs,
                      excluded_workflows=DEFAULT_REVIEW_WORKFLOWS):
    """Split a SHA's check runs into the ones that gate and the ones that do
    not: `(counted, ignored)`, where each ignored entry is `(check_run,
    path)` naming the workflow FILE that produced it (DRE-3263).

    A check run is IGNORED when GitHub's own workflow-runs record ties its
    check suite to a run that either sits at an excluded path (the review
    workflows — the critic's verdict COMMENT is its record, condition 2 —
    and whatever the caller adds, e.g. the release train's own file) or was
    triggered by an event outside `COMMIT_EVENTS` (a fix agent, the medic,
    the sweep, a hand dispatch: runs that happen ON the default branch's
    head without being ABOUT it). Everything else COUNTS, including a check
    run with no suite or whose suite is absent from the record — the same
    fail-closed direction `evaluate_checks` takes: an empty origin record
    excludes nothing.

    On a PR head every run's event is in `COMMIT_EVENTS`, so this reduces
    exactly to condition 1's rule (pinned in
    tests/test_merge_gate_check_origin.py); the gate keeps calling
    `evaluate_checks` and the train calls this — one set, read from here.
    """
    excluded = frozenset(excluded_workflows)
    by_suite = {
        r["check_suite_id"]: r
        for r in workflow_runs
        if r.get("check_suite_id") is not None
    }
    counted, ignored = [], []
    for run in check_runs:
        origin = by_suite.get((run.get("check_suite") or {}).get("id"))
        if origin is None:
            counted.append(run)
        elif origin.get("path") in excluded:
            ignored.append((run, origin.get("path")))
        elif origin.get("event") not in COMMIT_EVENTS:
            ignored.append((run, origin.get("path")))
        else:
            counted.append(run)
    return counted, ignored


def unfinished_runs(workflow_runs,
                    review_workflows=DEFAULT_REVIEW_WORKFLOWS):
    """The head's workflow runs that are CI of the commit and have not
    finished — condition 1's second record (DRE-5045). `None` in (the
    listing could not be read) is `None` out, and condition 1 waits on it.

    A run is unfinished CI when it sits at no review path (the critic's
    verdict COMMENT is its record, as for the check-run exclusion), was
    triggered by one of `COMMIT_EVENTS` (the gate's own run, a fix agent or
    the medic can sit on the same SHA without being about it — DRE-3263's
    classifier) and GitHub does not call it `completed`. A run missing its
    status counts as unfinished: fail-closed, like a suite-less check run.
    Its conclusion is never read here — a completed run's jobs are check
    runs, and the check runs are what decide green or red.
    """
    if workflow_runs is None:
        return None
    excluded = frozenset(review_workflows)
    return [
        r for r in workflow_runs
        if r.get("path") not in excluded
        and r.get("event") in COMMIT_EVENTS
        and r.get("status") != "completed"
    ]


def last_test_run(workflow_runs,
                  review_workflows=DEFAULT_REVIEW_WORKFLOWS) -> Optional[dict]:
    """The pull request's last test run (DRE-6872): the run with the latest
    `created_at` among the head's `pull_request` runs at no review path, or
    None when there is none. It is the anchor of the new-test rule
    (order_sensitive_refresh.py, DRE-6871): `main`'s tip when it was created
    is the `main` its result was earned against. That tip is read on `main`'s
    first-parent line (`tip_at`, DRE-6966), never as the newest-dated commit
    before the run: a pull request that merged after the run began but was
    written before it put a side-branch commit there, and bureau-pipeline
    #1032 merged without the refresh it was owed.

    The review exclusion is `unfinished_runs`'s, because a review run is
    created later than the tests whenever a description is edited or a draft
    is marked ready, and would move the anchor past the run the gate is
    about to merge on. A `push` run tests the head alone, not its merge with
    `main`, so it is never a candidate. The newest candidate wins: it is the
    run whose result the gate reads.
    """
    excluded = frozenset(review_workflows)
    candidates = [
        r for r in workflow_runs
        if r.get("path") not in excluded and r.get("event") == "pull_request"
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda r: str(r.get("created_at") or ""))


def _instant(value) -> Optional[datetime]:
    """An ISO-8601 timestamp carrying its offset, or None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def tip_at(commits, start, at) -> Optional[str]:
    """`main`'s tip at `at` (DRE-6966): the first commit on the first-parent
    line from `start` whose committer date is not later than `at`, or None.

    `commits` is GitHub's commit listing for the branch, in page order. Every
    commit on `main`'s first-parent line is a merge into `main` or a direct
    push, so the first one dated by then is the tip `main` stood at. The
    listing's own order is no answer: it holds every commit reachable from
    the branch, side branches included, so the newest-dated commit before
    `at` is a side branch's whenever a pull request merged later was written
    earlier (bureau-pipeline #1032).

    None when the walk leaves the listing before it finds one, when a commit
    on the way has no parents, or when a date cannot be read — the gate then
    waits rather than merging on a tip it could not find.
    """
    when = _instant(at)
    if when is None:
        return None
    by_sha = {c["sha"]: c for c in commits
              if isinstance(c, dict) and isinstance(c.get("sha"), str)}
    sha, seen = start, set()
    while isinstance(sha, str) and sha in by_sha and sha not in seen:
        seen.add(sha)
        entry = by_sha[sha]
        committer = (entry.get("commit") or {}).get("committer") or {}
        dated = _instant(committer.get("date"))
        if dated is None:
            return None
        if dated <= when:
            return sha
        parents = entry.get("parents") or []
        if not isinstance(parents[0] if parents else None, dict):
            return None
        sha = parents[0].get("sha")
    return None


def owning_run(check_run, workflow_runs) -> Optional[dict]:
    """The workflow run a check run belongs to, from the head's workflow-runs
    record (DRE-6570): the run whose check suite holds it, else the run its
    `details_url` names. None when neither ties it to a listed run."""
    suite = (check_run.get("check_suite") or {}).get("id")
    if suite is not None:
        for run in workflow_runs:
            if run.get("check_suite_id") == suite:
                return run
    m = _RUN_URL_RE.search(check_run.get("details_url") or "")
    if m:
        for run in workflow_runs:
            if str(run.get("id")) == m.group(1):
                return run
    return None


def _completed_at(check_run) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(
            str(check_run.get("completed_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def finished_by_record(check_run, workflow_runs) -> bool:
    """DRE-6570: a check run GitHub still lists as not `completed` is
    finished and green when all three hold — its conclusion is in
    GREEN_CONCLUSIONS, its `completed_at` is set, and the workflow run it
    belongs to reads `completed` in the head's workflow-runs record.

    On 2026-10-09 GitHub left check run 114111594633 at `in_progress` for
    good, with `conclusion: success` and a finish time, while its run read
    `completed`; condition 1 read only the status word and held an approved,
    all-green pull request for two and a half hours. Any piece missing, or a
    record that could not be read (`None`), is False and condition 1 waits
    exactly as before. A read, never a write: nothing is re-run."""
    if workflow_runs is None:
        return False
    if (check_run.get("conclusion") or "") not in GREEN_CONCLUSIONS:
        return False
    if _completed_at(check_run) is None:
        return False
    run = owning_run(check_run, workflow_runs)
    return run is not None and run.get("status") == "completed"


def finished_check_note(check_run) -> str:
    """The run-log line for a check read as finished by DRE-6570's rule, so
    a merge made on it can be traced."""
    when = _completed_at(check_run)
    clock = when.astimezone(_PT).strftime("%H:%M PT") if when else "at an unknown time"
    status = str(check_run.get("status") or "unfinished").replace("_", " ")
    return (
        f'check "{check_run.get("name")}" read as finished: conclusion '
        f"{check_run.get('conclusion')}, completed {clock}, its run completed "
        f"— GitHub still lists it {status}"
    )


def dependabot_update_types(commits) -> list:
    """Every semver level named in the PR's commit messages (Dependabot's
    `update-type: version-update:semver-<level>` trailer lines), in order.
    Merge commits (e.g. the gate's own update-branch, DRE-1924) carry no
    trailer and contribute nothing."""
    levels = []
    for c in commits:
        message = ((c.get("commit") or {}).get("message")) or ""
        levels.extend(_UPDATE_TYPE_RE.findall(message))
    return levels


def _majors(spec: str) -> Optional[tuple]:
    """The majors a requirement's clauses admit, as (lowest, highest) with
    None for no ceiling — or None when the gate cannot read a clause. The
    order of the clauses does not matter. A version with anything but dotted
    numbers (a pre-release, an epoch, `===`) is not read: fail closed."""
    lowest, highest = 0, None
    for clause in (c.strip() for c in spec.split(",")) if spec.strip() else ():
        m = _CLAUSE_RE.match(clause)
        if not m:
            return None
        op, version, star = m.groups()
        release = [int(part) for part in version.split(".")]
        major = release[0]
        if star and op != "==":
            return None
        if op == "!=":
            continue
        if op == "~=" and len(release) < 2:
            return None
        if op in (">=", ">", "==", "~="):
            lowest = max(lowest, major)
        if op in ("<=", "==", "~="):
            top = major
        elif op == "<":
            # `<2` and `<2.0` stop below major 2; `<2.1` admits some of it.
            top = major - 1 if not any(release[1:]) else major
        else:
            continue
        highest = top if highest is None else min(highest, top)
    if highest is not None and lowest > highest:
        return None
    return lowest, highest


def _requirement(text: str) -> Optional[tuple]:
    """(pairing key, label, range) for a requirement line, or None."""
    m = _REQUIREMENT_RE.match(text)
    if not m:
        return None
    name, extras, spec, marker = m.groups()
    if _majors(spec) is None:
        return None
    extra_names = tuple(sorted(
        e.strip().lower() for e in (extras or "[]")[1:-1].split(",") if e.strip()))
    key = ("requirement", re.sub(r"[-_.]+", "-", name).lower(), extra_names,
           (marker or "").strip())
    return key, name + (extras or ""), spec


def _pyproject_requirement(text: str) -> Optional[tuple]:
    m = _PYPROJECT_STRING_RE.match(text)
    return _requirement(m.group(2)) if m else None


def _image(text: str) -> Optional[tuple]:
    """(pairing key, image, tag) for a `FROM` line, or None. A digest stays
    on the tag so the pair is found and then refused."""
    m = _FROM_RE.match(text)
    if not m:
        return None
    platform, ref, stage = m.groups()
    base = ref.split("@", 1)[0]
    name, sep, tag = base.rpartition(":")
    if not sep or "/" in tag:
        name = base
    key = ("image", name, platform.strip(), stage.strip().lower())
    return key, name, ref[len(name):].lstrip(":")


def _line_reader(filename: str):
    """The reader for a changed file's lines, or None for a file the gate
    does not read — any changed line in it is unproven."""
    base = filename.rsplit("/", 1)[-1]
    if base == "Dockerfile" or base.endswith(".Dockerfile") or base.startswith("Dockerfile."):
        return _image
    if base == "pyproject.toml":
        return _pyproject_requirement
    if "requirements" in base and base.endswith(".txt"):
        return _requirement
    return None


def _changed_lines(patch: str) -> list:
    """The patch's `-` and `+` lines, in order, as (sign, text). Context
    lines, `@@` headers and `\\ No newline` markers are not changes."""
    return [(line[0], line[1:]) for line in patch.splitlines()
            if line[:1] in ("-", "+")]


def _crosses_major(key, before: str, after: str) -> Optional[str]:
    """Why the pair is not proved same-major, or None when it is."""
    if key[0] == "requirement":
        old_low, old_high = _majors(before)
        new_low, new_high = _majors(after)
        if new_low != old_low:
            return (f"moves the lowest admitted version from major {old_low} "
                    f"to major {new_low}")
        if old_high is not None and (new_high is None or new_high > old_high):
            return (f"newly admits major {old_high + 1}"
                    + (" and above" if new_high is None or new_high > old_high + 1 else ""))
        return None
    if "@" in before or "@" in after:
        return "pins a digest, not a version tag — not proven"
    old, new = _IMAGE_TAG_RE.match(before), _IMAGE_TAG_RE.match(after)
    if not (old and new):
        return "is not a dotted numeric version tag — not proven"
    if old.group(2) != new.group(2):
        return "changes the tag's suffix — not proven"
    if old.group(1).split(".")[0] != new.group(1).split(".")[0]:
        return "changes the tag's first number — a major"
    return None


def _not_proven(detail: str) -> Decision:
    return Decision(
        "human",
        "dependabot PR carries no machine-readable update-type metadata, and "
        f"its diff does not prove it minor/patch-only: {detail}; waiting for "
        "human merge",
    )


def diff_proof(files) -> tuple[Optional[Decision], list]:
    """Condition D's second source (DRE-9525): the semver level proved from
    the pull request's changed files, `GET pulls/{pr}/files`. Every changed
    line in every file must be one side of an old/new pair of the same
    requirement (name and extras; a requirements*.txt line or a quoted
    pyproject.toml string) or the same image (`FROM <image>:<tag>`), and
    every pair must stay inside its major:

      * a requirement range: the lowest version it admits keeps its major,
        and the new range admits no major the old one excluded — an upper
        bound raised past a major, or removed, is not proved;
      * an image tag: both a dotted numeric version with the same suffix,
        and the same first number — a digest or `latest` is not proved.

    Returns (None, one `proved from the diff:` note per pair) when every pair
    is proved; `human` naming the pair, the file or the line when one is not;
    `wait` when there are no files to read — a failed read is never judged."""
    if not isinstance(files, list) or not files or not all(
            isinstance(f, dict) and isinstance(f.get("filename"), str)
            and f["filename"] for f in files):
        return Decision(
            "wait",
            "the dependabot PR's changed files could not be read (a failed "
            "read, or no files) — wait; never judge the semver level on "
            "unverifiable data",
        ), []
    notes = []
    for f in files:
        filename = f["filename"]
        patch = f.get("patch")
        if not isinstance(patch, str) or not patch:
            return _not_proven(f"{filename} carries no patch"), []
        reader = _line_reader(filename)
        pairs = {}
        for sign, text in _changed_lines(patch):
            read = reader(text) if reader else None
            if read is None:
                return _not_proven(
                    f"{filename} changes `{sign}{text}`, which is not a "
                    "requirement or image tag the gate reads"), []
            key, label, form = read
            pairs.setdefault(key, ([], []))[sign == "+"].append((text, label, form))
        for key, (old, new) in pairs.items():
            if len(old) != len(new):
                sign, (text, _, _) = (("-", old[len(new)]) if len(old) > len(new)
                                      else ("+", new[len(old)]))
                return _not_proven(
                    f"{filename} changes `{sign}{text}`, which is not one side "
                    "of an old and new form of the same requirement or image"), []
            for (_, label, before), (_, _, after) in zip(old, new):
                pair = f"{label} {before or '(any version)'} → {after or '(any version)'}"
                problem = _crosses_major(key, before, after)
                if problem:
                    return _not_proven(f"{filename}: {pair} {problem}"), []
                notes.append(f"proved from the diff: {pair}")
    if not notes:
        return _not_proven("the diff changes no line"), []
    return None, notes


def evaluate_dependabot(head_branch, pr_author, commits,
                        files=None) -> tuple[Optional[Decision], list]:
    """Condition D (DRE-2039). Returns (decision-or-None, notes), the shape
    `evaluate_verifier` returns. None = not a dependabot branch, or a genuine
    Dependabot PR whose EVERY update is provably semver-minor/patch —
    proceed to conditions 0-3 (which all still gate; this never merges by
    itself). `human` = the gate will never merge this PR (major /
    unprovable level / not really Dependabot); the workflow posts the
    honest waiting-for-human state once and stops — no update-branch, no
    fix-agent, nothing.

    `files` is the pull request's changed files (DRE-9525), read only when
    the commits carry no `update-type:` line at all: `diff_proof` then
    decides, and its `proved from the diff:` lines are the notes — empty on
    every other answer. The default (None) reproduces the pre-DRE-9525
    behavior: no level is `human`."""
    if not (head_branch or "").startswith(DEPENDABOT_BRANCH_PREFIX):
        return None, []
    if pr_author != DEPENDABOT_LOGIN:
        return Decision(
            "human",
            f"branch {head_branch!r} is dependabot-named but the PR author "
            f"is {pr_author!r}, not {DEPENDABOT_LOGIN} — the gate only "
            "auto-merges genuine Dependabot PRs; waiting for human merge",
        ), []
    if not commits:
        return Decision(
            "wait",
            "no commit record for the dependabot PR (listing blip?) — wait; "
            "never judge the semver level on unverifiable data",
        ), []
    levels = dependabot_update_types(commits)
    if not levels:
        if files is not None:
            return diff_proof(files)
        return Decision(
            "human",
            "dependabot PR carries no machine-readable update-type metadata "
            "— cannot prove it is minor/patch-only; waiting for human merge",
        ), []
    unsafe = sorted({lv for lv in levels if lv not in MERGEABLE_UPDATE_TYPES})
    if unsafe:
        return Decision(
            "human",
            f"dependabot PR includes a semver-{'/'.join(unsafe)} update — "
            "major version bumps are a human decision; waiting for human merge",
        ), []
    return None, []


def evaluate_conflict(merge_state) -> Optional[Decision]:
    """Condition 0 (DRE-2416). None = the branch does not conflict with its
    base, proceed. `DIRTY` → `conflict`: only reconciling the branch can
    change the answer, and `update-branch` cannot resolve a textual
    conflict, so the workflow dispatches the fix agent.

    Evaluated FIRST, keeping the position the shell arm held: a conflicted
    branch reached the fix agent whatever its CI or verdict state. Every
    other state — including `UNKNOWN`, which is GitHub computing
    mergeability lazily (DRE-2121) rather than a conflict — proceeds; the
    default ('' — nothing passed) reproduces the pre-DRE-2416 behavior on
    this axis for every caller that never passes it.
    """
    if (merge_state or "").upper() == CONFLICTING_MERGE_STATE:
        return Decision(
            "conflict",
            "the branch has a merge conflict with its base — update-branch "
            "cannot resolve it; the fix agent reconciles the branch and a "
            "fresh review binds the result",
        )
    return None


def evaluate_draft(is_draft) -> Optional[Decision]:
    """Condition 4 (DRE-3467). None = not a draft, proceed. A draft is
    `human`: GitHub refuses to merge one at all, so no wake of this gate can
    ever change the answer, and the honest state belongs on the PR rather
    than in a failed merge command.

    Evaluated LAST (see the module docstring): reaching it means CI is
    green, the critic's APPROVE is bound to this head and the verifier is
    satisfied — the draft flag is the only thing left, which is exactly what
    the note says.
    """
    if is_draft:
        return Decision(
            "human",
            "the pull request is still a draft — GitHub refuses to merge a "
            "draft (mergePullRequest), so the gate cannot either; everything "
            "else is green, so marking it ready for review is all that is "
            "left and the gate merges it on its next wake",
        )
    return None


def evaluate_fix_lane(fix_lane, pr_number) -> Optional[Decision]:
    """Condition F (DRE-4486). None = no fix run is in flight for this pull
    request, proceed. Otherwise `wait`: a fix run that finishes after the
    merge pushes onto a dead branch, and the gate is the one place that can
    stop the race before it starts.

    `None` for `fix_lane` is the pre-DRE-4486 caller and gates nothing —
    the same default-to-old-behaviour shape conditions D, 0 and 4 take. An
    UNREADABLE lane and an unattributable in-flight run both wait; the
    wording of each comes from `stranded_fix.lane_refusal`, which is also
    what reconcile reads, so the gate and the sweep can never disagree
    about the lane.

    This is `wait` and never `human`: the fix run finishing is exactly the
    future event that changes the answer, and it arrives without anybody
    being asked.
    """
    reason = lane_refusal(fix_lane, pr_number)
    return Decision("wait", reason) if reason else None


#: A branch name as GitHub reports one — what the default-branch read must
#: look like before it is compared. `{}` or `null` from a blipped read is not
#: a branch, and comparing it would read as "not the default branch" (DRE-8503).
_BRANCH_NAME_RE = re.compile(r"^[A-Za-z0-9._/-]+$")

#: Condition B's hold reason, as `stacked_base_named` reads it back off the
#: gate's note. A branch name holds no comma or space, so the base ends where
#: the comma begins (DRE-8503).
_STACKED_BASE_REASON_RE = re.compile(
    r"^this pull request's base is (?P<base>[A-Za-z0-9._/-]+), "
    r"not the default branch [A-Za-z0-9._/-]+ — waiting for it to be retargeted")


def evaluate_base(base_ref, default_branch) -> Optional[Decision]:
    """Condition B (DRE-8503). None = the pull request's base is the
    repository's default branch, proceed. Otherwise `hold`: a merge into
    another branch is not a landing, and on 2026-10-30 one lost #4373's work
    when the branch it merged into merged on and was deleted.

    `hold`, never `wait` or `human`: retargeting the pull request is what
    changes the answer — when the parent merges, the merge gate retargets it
    onto the parent's own base before it deletes the parent's branch, and
    deletes the branch only once GitHub confirms the retarget (DRE-10780) —
    and the held pull request is reconsidered the way any held one is. The
    reason is the note's text and its once-per-head marker, so it names only
    the two branches and never a verdict marker.

    `None` for `base_ref` is the pre-DRE-8503 caller and gates nothing, the
    default-to-old-behaviour shape the other conditions take. A name that is
    empty or not a branch name is UNKNOWN and holds.
    """
    if base_ref is None:
        return None
    base = (base_ref or "").strip()
    default = (default_branch or "").strip()
    # `null` is what a jq filter prints for a field the record lacks.
    if not all(_BRANCH_NAME_RE.match(name) and name != "null"
               for name in (base, default)):
        return Decision(
            "hold",
            f"UNKNOWN: the base branch ({base or 'unread'}) or the "
            f"repository's default branch ({default or 'unread'}) could not "
            "be read — the gate cannot tell whether this merge would land on "
            "the default branch, so it holds rather than merge into another "
            "pull request's branch (DRE-8503)",
        )
    if base == default:
        return None
    return Decision(
        "hold",
        f"this pull request's base is {base}, not the default branch "
        f"{default} — waiting for it to be retargeted to {default}. A merge "
        f"into another branch never reaches {default} on its own, so the "
        "gate does not make one (DRE-8503)",
    )


def stacked_base_named(reason) -> Optional[str]:
    """The base condition B's hold `reason` names, or None when `reason` is
    not that hold — the UNKNOWN hold included, which a re-read can answer
    (DRE-8503). The sweep reads the gate's note through this, so a stack
    held on its parent spends no re-trigger: only a retarget changes the
    answer, and a re-trigger cannot make one."""
    found = _STACKED_BASE_REASON_RE.match(reason or "")
    return found.group("base") if found else None


def stacked_reading(comments, qa_login: str, head_sha: str) -> Optional[str]:
    """Condition S's reading of ONE open pull request this branch carries:
    None when the critic's latest verdict is APPROVE bound to that pull
    request's own head, else what stands there instead, in plain English.

    The same authorship and anchored-marker reads the gate applies to the
    pull request it is gating (`latest_verdict_comment`, `verdict_token`,
    `verdict_sha`) — never a second parse. No content carry here: an
    approval of an older commit is not an approval of the code this merge
    would land, and the price of that strictness is only order — the parent
    merges through its own gate first, and then it is no longer open.

    The words are posted on the PR under the qa-bot login, so they must
    carry no verdict marker: a body naming the critic's marker would re-wake
    the gate's own issue_comment leg and would BE a verdict-shaped
    credential (standards/untrusted-content.md).
    """
    if comments is None:
        return "UNKNOWN: its comment thread could not be read"
    try:
        comments = flatten_pages(comments)
    except ValueError:
        return "UNKNOWN: its comment thread is not a comment record"
    line = first_line(latest_verdict_comment(comments, qa_login, CRITIC_MARKER))
    if not line:
        return "the critic has not reviewed it"
    token = verdict_token(line, CRITIC_MARKER)
    sha = verdict_sha(line)
    if sha is None:
        return "the critic's latest word on it names no reviewed commit"
    if sha != head_sha:
        return (
            f"the critic's latest verdict ({token or 'no verdict'}) is for an "
            f"older commit ({sha[:8]}), not its current head ({head_sha[:8]})"
        )
    if token == "APPROVE":
        return None
    if token == "REQUEST_CHANGES":
        return "the critic asked for changes (REQUEST_CHANGES)"
    return f"the critic's latest verdict is {token or 'unreadable'}, not APPROVE"


def rejected_marks(comments, qa_login: str) -> tuple:
    """`(R, A)` for one pull request's thread (DRE-10779): R is the commit
    the critic's newest REQUEST_CHANGES names, A the commit its newest
    APPROVE after that names — either None when there is none. The same
    authorship and anchored-marker reads as condition 2; a verdict line
    naming no commit names nothing. Raises ValueError on a thread that is
    not a comment record. `qa_login` None reads any author's verdict line —
    only the gatherer does, when it was given no login."""
    r = a = None
    for c in flatten_pages(comments):
        if qa_login is not None and (c.get("user") or {}).get("login") != qa_login:
            continue
        if not opens_with_marker(c.get("body"), CRITIC_MARKER):
            continue
        line = first_line(c.get("body"))
        token, sha = verdict_token(line, CRITIC_MARKER), verdict_sha(line)
        if sha is None:
            continue
        if token == "REQUEST_CHANGES":
            r, a = sha, None
        elif token == "APPROVE" and r is not None:
            a = sha
    return r, a


def rejected_shas(candidate, r, a) -> list:
    """The commits whose carry decides `candidate`'s hold — C's oldest, R,
    A and H, each only where the table reads it. Nothing when the critic
    never sent it back. The gatherer reads these on a truncated record."""
    if r is None:
        return []
    if a is not None:
        return [r, a]
    shas = [s for s in (candidate.oldest, r) if s]
    if candidate.state == "closed" and candidate.head_sha != r:
        shas.append(candidate.head_sha)
    return list(dict.fromkeys(shas))


def carries_reader(branch_commits, rejected):
    """`carries(sha)` → True, False or None (unread). On a complete record
    it is membership in the three-dot compare's commits, which hold none
    already in the base; on a truncated one, the gatherer's answers to
    point 4's two reads (DRE-10779)."""
    if branch_commits is not None:
        return lambda sha: sha in branch_commits
    return lambda sha: rejected.carries.get(sha)


def rejected_reading(candidate, comments, qa_login: str, carries) -> Optional[str]:
    """Condition S's widened reading of ONE other pull request that has not
    merged (DRE-10779): None when this branch carries none of the work the
    critic rejected on it, else what holds and what clears it, in plain
    English. A reading that cannot be taken opens `UNKNOWN:`.

    The table: with an APPROVE after the REQUEST_CHANGES, the branch holds
    when it carries R and not A. With none, it holds when it carries C's
    oldest commit or R — and, for a closed pull request, does not carry its
    final head H, or H is R. Like `stacked_reading`, the words carry no
    verdict marker: they are posted under the qa-bot login."""
    if comments is None:
        return "UNKNOWN: its comment thread could not be read"
    try:
        r, a = rejected_marks(comments, qa_login)
    except ValueError:
        return "UNKNOWN: its comment thread is not a comment record"
    if r is None:
        return None
    n, closed = candidate.number, candidate.state == "closed"
    gone = ("; no new review of a closed pull request will come"
            if closed else "")

    def unread(sha):
        return f"UNKNOWN: whether this branch carries {sha[:8]} could not be read"

    if a is not None:
        has_r = carries(r)
        if has_r is False:
            return None
        has_a = carries(a)
        if has_a is True:
            return None
        if has_r is None or has_a is None:
            return unread(r if has_r is None else a)
        return (f"this branch carries {r[:8]}, the commit the critic sent "
                f"back, and not {a[:8]}, the one it approved after that; this "
                f"clears when this branch carries {a[:8]}, or is rebuilt "
                f"without {r[:8]}{gone}")
    has_oldest = carries(candidate.oldest) if candidate.oldest else False
    has_r = carries(r)
    if has_oldest is not True and has_r is not True:
        if has_oldest is None or has_r is None:
            return unread(r if has_r is None else candidate.oldest)
        return None
    which = (f"{r[:8]}, the commit the critic sent back" if has_r is True
             else f"{candidate.oldest[:8]}, one of its commits up to the one "
                  "the critic sent back")
    if not closed:
        return (f"this branch carries {which}; this clears when the critic "
                f"approves #{n} at a newer head and this branch carries it, or "
                f"when this branch is rebuilt without #{n}'s commits")
    head = candidate.head_sha
    if head == r:
        return (f"this branch carries {which}, and its final head is that "
                f"commit; this clears only when this branch is rebuilt "
                f"without #{n}'s commits{gone}")
    has_head = carries(head)
    if has_head is True:
        return None
    if has_head is None:
        return unread(head)
    return (f"this branch carries {which}, and not {head[:8]}, its final "
            f"head; this clears when this branch carries {head[:8]} (all of "
            f"#{n}'s later work, its fixes included), or is rebuilt without "
            f"#{n}'s commits{gone}")


#: Condition S's hold when the widened reading cannot be proved. It names
#: no failing read: that changes from wake to wake on one head, and the
#: reason is the hold note's marker. The gatherer's log says it.
REJECTED_UNKNOWN = (
    "UNKNOWN: the gate could not read every pull request that was sent back "
    "and has not merged — it cannot prove this branch carries none of their "
    "rejected work, so it holds (DRE-10779)"
)


def _rejected_carried(stack, branch_commits, pr_number, qa_login, head_sha,
                      already):
    """`(blockers, unknown)` for the widened reading (DRE-10779):
    `[(number, reading, closed), …]` for each other pull request whose
    rejected work this branch carries, skipping `already` (held by today's
    reading); or None and the UNKNOWN reason. A record with no `rejected`
    entry is the pre-DRE-10779 shape and reads nothing."""
    rejected = stack.rejected
    if rejected is None:
        return [], None
    if rejected.failed:
        return None, REJECTED_UNKNOWN
    if branch_commits is None and rejected.head_sha != head_sha:
        return None, REJECTED_UNKNOWN
    carries = carries_reader(branch_commits, rejected)
    own = stacked_prs.own_number(pr_number)
    blockers = []
    for cand in sorted(rejected.candidates, key=lambda c: c.number):
        if cand.number == own or cand.number in already:
            continue
        if cand.number not in stack.comments:
            reading = "UNKNOWN: its comment thread was never read"
        else:
            reading = rejected_reading(cand, stack.comments[cand.number],
                                       qa_login, carries)
        if reading:
            blockers.append((cand.number, reading, cand.state == "closed"))
    return blockers, None


def stack_mark(numbers, any_closed: bool, head_sha) -> str:
    """The stack note's marker (DRE-10779). With every blocker open it is
    today's, so a hold already noted does not post again; with one closed
    it names the head, so it is posted once per head, and so DRE-10802's
    review lane will be able to tell it stands — nothing reads it yet."""
    named = ", ".join(f"#{n}" for n in numbers)
    if not any_closed:
        return f"Merge gate: held for {named} until approved"
    return (f"Merge gate: held @{head_sha or ''} for {named} until the "
            "rejected commits are fixed or dropped")


def _ancestry_cost(ancestry) -> str:
    """The sentence that says what the longer check cost (DRE-10751)."""
    return (
        "this branch has more commits than GitHub's compare lists, so the "
        "gate asked once per other open pull request whether this branch "
        f"carries its head — {ancestry.reads} reads"
    )


def _unasked(stack, pr_number) -> list:
    """The other open pull requests the longer check has no answer for."""
    own = stacked_prs.own_number(pr_number)
    return sorted(n for n, _ in stack.open_prs
                  if n != own and n not in stack.ancestry.checked)


def stack_note(stack, branch_commits, pr_number=None,
               head_sha=None) -> Optional[str]:
    """The run-log note for a decision taken after the longer check ran for
    this head (DRE-10751) — what it cost, and what it found or where it
    stopped; None when it did not run. The cost lives HERE and never in a
    hold's reason: the reason is the hold note's marker, and the count of
    other open pull requests changes from wake to wake on one head."""
    if (stack is None or not stack.readable or branch_commits is not None
            or stack.ancestry is None
            or stack.ancestry.head_sha != head_sha):
        return None
    cost = _ancestry_cost(stack.ancestry)
    if stack.ancestry.failed:
        return f"{cost}, and a read failed ({stack.ancestry.failed}) (DRE-10751)"
    unasked = _unasked(stack, pr_number)
    if unasked:
        named = ", ".join(f"#{n}" for n in unasked)
        return f"{cost}, but never asked about {named} (DRE-10751)"
    carried = sorted(n for n, c in stack.ancestry.checked.items() if c)
    named = ", ".join(f"#{n}" for n in carried) or "none"
    return f"{cost}; it carries {named} (DRE-10751)"


def _carried(stack, branch_commits, pr_number, head_sha):
    """`(carried, unknown)` — the open pull requests this branch carries,
    from its commit list or, past the compare's cap, from the longer check's
    answers (DRE-10751); or None and the UNKNOWN reason when neither can
    say."""
    if branch_commits is not None:
        return stacked_prs.stacked_on(
            stack.open_prs, pr_number, branch_commits), None
    ancestry = stack.ancestry
    if ancestry is None:
        return None, (
            "UNKNOWN: the record of this branch's commits is missing or "
            "truncated, and other pull requests are open — the gate cannot "
            "prove this branch carries none of their unapproved work, so it "
            "holds (DRE-4103)"
        )
    # The two reasons below name no count and no failing read: both change
    # from wake to wake on one head, and the reason is the hold note's
    # marker. `stack_note` says them on the run log (DRE-10751).
    if ancestry.failed:
        return None, (
            "UNKNOWN: this branch has more commits than GitHub's compare "
            "lists, and a read failed while the gate asked the other open "
            "pull requests about it — the gate cannot prove this branch "
            "carries none of their unapproved work, so it holds (DRE-4103)"
        )
    if ancestry.head_sha != head_sha:
        return None, (
            f"UNKNOWN: the longer check was asked about {ancestry.head_sha[:8]}, "
            f"not this head ({(head_sha or '?')[:8]}) — the gate cannot prove "
            "this branch carries none of their unapproved work, so it holds "
            "(DRE-4103)"
        )
    if _unasked(stack, pr_number):
        return None, (
            "UNKNOWN: this branch has more commits than GitHub's compare "
            "lists, and the gate never asked about some of the other open "
            "pull requests — the gate cannot prove this branch carries none "
            "of their unapproved work, so it holds (DRE-4103)"
        )
    return stacked_prs.carried_by_ancestry(
        stack.open_prs, pr_number, ancestry.checked), None


def evaluate_stack(stack, branch_commits, pr_number,
                   qa_login: str, head_sha=None) -> Optional[Decision]:
    """Condition S (DRE-4103). None = no open pull request this branch
    carries stands unapproved, proceed. Otherwise `hold`, naming each one
    and what stands on it: merging would land that work in the base too,
    and GitHub would then mark those pull requests merged — the 2026-09-16
    incident, where #2585's approval landed #2582 and #2583 under
    REQUEST_CHANGES.

    `hold`, never `wait` or a failure: only a new verdict on a pull request
    below (or its merge) changes the answer, and the pull request is
    reconsidered the way any held one is — its own verdict still binds its
    head, so reconcile's sweep keeps re-triggering the gate for it.

    `None` for `stack` is the pre-DRE-4103 caller and gates nothing, the
    default-to-old-behaviour shape conditions D, 0, F and 4 take. Every
    reading that cannot be taken says UNKNOWN and holds: an unreadable
    listing is never "no open pull requests", and an incomplete commit
    record is never "carries none of them".

    Past the compare's 250-commit cap the stack record's `ancestry` answers
    instead (DRE-10751), only for `head_sha` — the head being decided.
    """
    if stack is None:
        return None
    if not stack.readable:
        return Decision(
            "hold",
            f"UNKNOWN: the open pull requests could not be read "
            f"({stack.detail}) — the gate cannot tell whether this branch "
            "carries another pull request's unapproved work into the base, "
            "so it holds rather than assume it carries none (DRE-4103)",
        )
    own = stacked_prs.own_number(pr_number)
    blockers = []
    # Today's reading: an open pull request whose head this branch carries
    # (with nothing else open, nothing can be stacked under it).
    if any(number != own for number, _ in stack.open_prs):
        carried, unknown = _carried(stack, branch_commits, pr_number, head_sha)
        if unknown:
            return Decision("hold", unknown)
        for number, head in carried:
            if number not in stack.comments:
                reading = "UNKNOWN: its comment thread was never read"
            else:
                reading = stacked_reading(stack.comments[number], qa_login, head)
            if reading:
                blockers.append((number, reading))
    # The widened reading (DRE-10779): rejected work on a pull request that
    # has not merged, open or closed, current head or not.
    rejected, unknown = _rejected_carried(
        stack, branch_commits, pr_number, qa_login, head_sha,
        {number for number, _ in blockers})
    if unknown:
        return Decision("hold", unknown)
    if not blockers and not rejected:
        return None
    parts = []
    if blockers:
        named = "; ".join(f"#{number} — {reading}" for number, reading in blockers)
        parts.append(
            "this branch also carries other open pull requests, and merging it "
            f"would land their work in the base unapproved: {named}. Holding "
            "until each of them is approved or has merged on its own (DRE-4103)")
    # A reading the gate could not take is said as unknown, never under the
    # sentence that states the carry (standards/console-honesty.md rule 1).
    known = [b for b in rejected if not b[1].startswith("UNKNOWN")]
    unread = [b for b in rejected if b[1].startswith("UNKNOWN")]

    def _named(group):
        return "; ".join(
            f"#{number} ({'closed without merging' if closed else 'open'}) — "
            f"{reading}" for number, reading, closed in group)

    if known:
        parts.append(
            "this branch carries work the critic rejected on another pull "
            "request that has not merged, and merging it would land that work "
            f"in the base: {_named(known)}. Holding until each is cleared "
            "(DRE-10779)")
    if unread:
        parts.append(
            "the gate could not read whether this branch carries work the "
            "critic rejected on another pull request that has not merged: "
            f"{_named(unread)}. Holding until each can be read (DRE-10779)")
    decision = Decision("hold", " ".join(parts))
    decision.stacked_on = sorted(
        [number for number, _ in blockers]
        + [number for number, _, _ in rejected])
    decision.stack_mark = stack_mark(
        decision.stacked_on, any(closed for _, _, closed in rejected), head_sha)
    return decision


def currency_note(compare_status) -> Optional[str]:
    """The audit line for a head that is behind its base (DRE-2416).

    Nobody in this pipeline reads diffs, so a merge that GitHub's own
    compare record calls `behind` has to say so in the run log. It is a
    NOTE, never a decision: the fleet does not require up-to-date branches
    and this gate is the single writer of that rule. None when the head is
    current (nothing to record) or the status is unverifiable (nothing
    provable to say).
    """
    if compare_status in STALE_STATUSES:
        return (
            f"head is {compare_status} relative to its base — merged as it "
            "stands: the fleet does not require up-to-date branches "
            "(DRE-2416), and CI on the base branch is what catches a "
            "green-alone-red-together interaction"
        )
    return None


def _counted(check_runs, review_suites) -> list:
    return [
        r
        for r in check_runs
        if (r.get("check_suite") or {}).get("id") not in review_suites
    ]


def finished_check_notes(check_runs, review_suites=frozenset(),
                         workflow_runs=None) -> list:
    """One run-log line per counted check run condition 1 read as finished
    by DRE-6570's rule rather than by GitHub's `status` — none when the rule
    was not used."""
    return [
        finished_check_note(r)
        for r in _counted(check_runs, review_suites)
        if r.get("status") != "completed"
        and finished_by_record(r, workflow_runs)
    ]


def evaluate_checks(check_runs, review_suites=frozenset(),
                    unfinished=(), workflow_runs=None) -> Optional[Decision]:
    """Condition 1. None = green, proceed. Only check runs sitting in a
    verified review workflow's check suite are excluded — an empty origin
    record excludes nothing and the gate waits, fail-closed.

    `unfinished` is `unfinished_runs()`'s answer (DRE-5045), asked only once
    the check runs read green: any entry is CI still running, and `None` (the
    listing could not be read) waits rather than read as green. The default
    (empty) reproduces the pre-DRE-5045 decision for every caller that never
    passes it.

    `workflow_runs` is the head's workflow-runs record itself (DRE-6570): a
    check run GitHub still lists as unfinished is green when
    `finished_by_record` says so. The default (None — no record, or one that
    could not be read) reads `status` alone, the pre-DRE-6570 decision."""
    counted = _counted(check_runs, review_suites)
    total = len(counted)
    if total == 0:
        return Decision("wait", "no checks reported yet — wait")
    not_green = [
        r
        for r in counted
        if (r.get("conclusion") or "") not in GREEN_CONCLUSIONS
        or (r.get("status") != "completed"
            and not finished_by_record(r, workflow_runs))
    ]
    if not_green:
        return Decision(
            "wait", f"{len(not_green)} of {total} check runs not green — wait"
        )
    if unfinished is None:
        return Decision(
            "wait",
            "the head's workflow runs could not be read — a queued CI run "
            "with no check runs yet cannot be ruled out; wait, never read "
            "as green",
        )
    if unfinished:
        named = ", ".join(
            f"{r.get('name') or r.get('path') or r.get('id')}: "
            f"{r.get('status')}"
            for r in unfinished
        )
        return Decision(
            "wait",
            f"CI still running: {len(unfinished)} workflow run(s) on the head "
            f"not finished ({named}) — wait",
        )
    return None


def precheck(check_runs, workflow_runs, merge_state: str = "",
             head_branch: str = "",
             review_workflows=DEFAULT_REVIEW_WORKFLOWS) -> Optional[Decision]:
    """Condition 1's `wait`, answered before the gate reads anything else
    (Stage 2 #19). Returns that wait, or None: evaluate in full.

    The gate woke 3–6 times per head and most of those wakes found CI still
    running, after reading the compare record, every page of comments, the
    commits, the fix lane, the open pull requests and the owner rules — none
    of which condition 1 looks at. It needs only the check runs and the runs
    listing, so evaluate_and_merge.sh reads those two first and asks here.

    The order of `_decide` is kept, which is what makes the early answer the
    full answer (tests/test_merge_gate_one_read.py proves the parity):
    condition 0 runs first and DIRTY is `conflict` whatever CI says, so a
    conflict is never answered early; condition D runs next and needs the
    commits and the author, so a dependabot/* branch is never answered early
    (for any other branch condition D is None by construction). What is left
    is condition 1 itself, over the same records with the same review-path
    exclusion by verified origin (DRE-1994), the same unfinished-run rule
    (DRE-5045) and the same finished-by-record rule (DRE-6570).
    `workflow_runs` None is the unreadable listing, and condition 1 waits on
    it exactly as the full decision does."""
    if evaluate_conflict(merge_state):
        return None
    if (head_branch or "").startswith(DEPENDABOT_BRANCH_PREFIX):
        return None
    paths = frozenset(review_workflows)
    if workflow_runs is None:
        review_suites, unfinished = frozenset(), None
    else:
        review_suites = review_suite_ids(workflow_runs, paths)
        unfinished = unfinished_runs(workflow_runs, paths)
    return evaluate_checks(check_runs, review_suites, unfinished,
                           workflow_runs=workflow_runs)


def commit_shas(pr_commits) -> frozenset:
    """The sha set of a `GET pulls/{pr}/commits` payload — the carry's
    condition 4 record.

    One implementation (DRE-2340, trap 4): the gate, the review-skip
    (should_review_pr) and the review-lane sweep (reconcile) all read the same
    payload shape, and a hand-rolled second copy is exactly how the three
    drifted into disagreeing about the same state. A blip substitute (`[]`),
    a payload that is not a list at all, or a shapeless entry contributes
    nothing, so the set comes out empty and carries_content refuses — fail
    closed, never a crash on the decision path.
    """
    if not isinstance(pr_commits, (list, tuple)):
        return frozenset()
    return frozenset(
        c.get("sha") for c in pr_commits
        if isinstance(c, dict) and c.get("sha")
    )


def carries_content(
    line: str, sha: str, head_content_id: Optional[str], pr_commit_shas
) -> bool:
    """DRE-2340: does a verdict for an OLDER commit still bind this head?

    True only when all four conditions hold (see the module docstring):
    the line carries a content id, the gate computed one for the current
    head, they are equal, and the reviewed commit is still in this PR's own
    commit record. Every unprovable case is False — the caller then takes
    today's stale-verdict path, unchanged.
    """
    if not head_content_id:
        return False  # truncated / blipped compare record → SHA binding only
    carried = verdict_content_id(line)
    if not carried or carried != head_content_id:
        return False
    if not pr_commit_shas:
        return False  # `[]` blip substitute — never carry on unverifiable data
    return sha in pr_commit_shas


def evaluate_critic(
    line: str,
    head_sha: str,
    head_content_id: Optional[str] = None,
    pr_commit_shas=frozenset(),
) -> Optional[Decision]:
    """Condition 2, given the first line of the latest counted critic
    comment ('' if none). None = APPROVE bound to head, proceed.

    The `sha == head_sha` path is unchanged, byte for byte — it is the
    common path. `head_content_id` / `pr_commit_shas` default to the
    no-content-binding case, which reproduces the pre-DRE-2340 behavior
    exactly for every caller that never passes them.
    """
    if not line:
        return Decision("wait", "no critic verdict yet — wait")
    sha = verdict_sha(line)
    if sha is None:
        return Decision(
            "wait",
            "critic verdict names no reviewed commit (pre-DRE-1990 format or "
            f"neutral status) — treated as NO verdict; waiting for a fresh "
            f"review of {head_sha}",
        )
    if sha != head_sha and not carries_content(
        line, sha, head_content_id, pr_commit_shas
    ):
        return Decision(
            "wait",
            f"critic verdict is for {sha} but head is now {head_sha} — stale; "
            "treated as NO verdict, waiting for a fresh review",
        )
    if verdict_token(line, CRITIC_MARKER) != "APPROVE":
        return Decision("hold", "latest verdict is not APPROVE — holding")
    return None


def evaluate_serious(comments, qa_login: str) -> Optional[Decision]:
    """Condition 2 under `prelaunch` (DRE-13702): None = nothing serious
    stands, proceed.

    The newest verdict the critic really gave decides, whichever commit it
    names: a commit pushed after it is not an answer to it, and neither is a
    note that a review could not run. It holds unless it is an APPROVE, or a
    request for changes that says `serious:no` in its one place on the line
    (`verdict_cause.verdict_serious`). No verdict yet is not waited for, and a
    crashed or oversized review holds at condition 1, by its red check."""
    line = ""
    for c in comments:
        if (c.get("user") or {}).get("login") != qa_login:
            continue
        if not opens_with_marker(c.get("body"), CRITIC_MARKER):
            continue
        opening = first_line(c.get("body"))
        if verdict_token(opening, CRITIC_MARKER):
            line = opening
    if (not line or verdict_token(line, CRITIC_MARKER) == "APPROVE"
            or verdict_serious(line) == "no"):
        return None
    return Decision(
        "hold",
        "the review asks for changes and does not say `serious:no`, so the "
        "merge waits for a newer review (DRE-13702)",
    )


def evaluate_verifier(
    line: str,
    head_sha: str,
    head_content_id: Optional[str] = None,
    pr_commit_shas=frozenset(),
    scope: Optional[VerifierScope] = None,
) -> tuple[Optional[Decision], str]:
    """Condition 3, given the first line of the latest counted verifier
    comment ('' if none). Returns (decision-or-None, advisory note);
    None = not a gate / satisfied, proceed.

    Carries exactly like the critic (DRE-2340, trap 1: carrying only the
    critic would trade the livelock for a VERIFIER DEADLOCK on any repo in
    verifier scope — a present-but-stale verifier verdict HOLDs, and a hold
    is not lifted by a fresh gate wake). The present-but-stale HOLD
    asymmetry is preserved for every case where the ids do not match.

    `scope` (DRE-7165) is `read_verifier_scope`'s answer, and it is read on
    the stale arm alone: a verdict for an older head that does not carry.
    In scope at the current head holds for a fresh verify, naming the
    signal; out of scope proceeds with a note, because the Verifier will
    decline this head and no fresh verdict would ever come (agent-bureau
    #3741); unreadable holds, naming the input. The default (None) is
    today's hold, marked `ask_verifier_scope` so the workflow reads the card
    and asks again.
    """
    if not line:
        return None, "no verifier verdict (verify out of scope / not run) — not a gate"
    sha = verdict_sha(line)
    if sha is None:
        return (
            Decision(
                "hold",
                "verifier verdict names no verified commit (pre-DRE-1990 "
                "format or neutral status) — holding for a fresh verify",
            ),
            "",
        )
    if sha != head_sha and not carries_content(
        line, sha, head_content_id, pr_commit_shas
    ):
        if scope is None:
            return (
                Decision(
                    "hold",
                    f"verifier verdict is for {sha} but head is now {head_sha} — "
                    "stale; holding for a fresh verify",
                    ask_verifier_scope=True,
                ),
                "",
            )
        if scope.decision is None:
            return (
                Decision(
                    "hold",
                    f"the gate could not ask whether the verifier gates head "
                    f"{head_sha} ({scope.unreadable}); its verdict is for {sha} — "
                    "stale; holding for a fresh verify",
                ),
                "",
            )
        if scope.decision.in_scope:
            return (
                Decision(
                    "hold",
                    f"verifier gates head {head_sha} "
                    f"({_scope_signals(scope.decision)}); its verdict is for "
                    f"{sha} — stale; holding for a fresh verify",
                ),
                "",
            )
        buckets = ", ".join(sorted(scope.decision.buckets)) or "none"
        return None, (
            f"verifier does not gate head {head_sha} (single-system, no UI "
            f"signal; buckets: {buckets}); its earlier verdict for {sha} is "
            "not a requirement"
        )
    token = verdict_token(line, VERIFIER_MARKER)
    if token == "PASS":
        return None, ""
    if token == "SKIP":
        return None, "verifier verdict is SKIP for the current head — advisory, not a gate"
    return Decision("hold", "latest verifier verdict is not PASS — holding"), ""


def evaluate_owners(owners) -> tuple:
    """Condition O (DRE-4341): `(blocked, note)`.

    UNMET is a `hold` naming whose review is missing and for which folders —
    GitHub would refuse the merge, and only that person's review lifts it.
    UNKNOWN (a read failed, or an approval cannot be proved to be an
    owner's) is NOT a hold: the gate merges as it did before this condition
    existed, so a refusal still fails the step loudly, and the note says why
    the gate could not tell. MET, NOT_REQUIRED and no record at all proceed.
    """
    if owners is None:
        return None, None
    if owners.state == code_owner_hold.UNMET:
        who = " and ".join(
            f"{' or '.join(o)} for {', '.join(f)}" for o, f in owners.groups
        )
        blocked = Decision(
            "hold",
            f"a required code-owner review is missing — waiting on {who} "
            "(DRE-4341)",
        )
        blocked.owner_hold = owners.groups
        return blocked, None
    if owners.state == code_owner_hold.UNKNOWN:
        return None, (
            f"code-owner review UNKNOWN ({owners.detail}) — merging as before; "
            "a refusal from GitHub stays a loud failure (DRE-4341)"
        )
    return None, None


def evaluate_whats_new(head_branch, pr_body, pr_created_at) -> Optional[Decision]:
    """Condition W (DRE-5511). None = proceed. A pull request that owes a
    `What's new:` line (`standards/whats-new.md`), opened after the rule was
    switched on, whose body has no line, any line that does not parse, or
    `none` beside a real line is a `hold`: only an edited body and a new head
    lift it.

    Every fact nobody read is OFF, never a hold — an empty creation time, one
    that does not parse, no cutover file — because a blip must not hold a
    pull request on a fact nobody read. Wording is not judged here: lines
    that parse pass, and their wording is the critic's finding.
    """
    if not whats_new.required_for(head_branch or ""):
        return None
    if not pr_created_at:
        return None
    try:
        if not whats_new.enforced_for(pr_created_at):
            return None
    except whats_new.WhatsNewError:
        return None
    try:
        whats_new.parse_lines(pr_body)
    except whats_new.WhatsNewError as error:
        problem = error.problem
        # The workflow posts this reason as a comment by the qa-bot, and the
        # problem quotes the author's own line: never let it carry a marker.
        if any(m.lower() in problem.lower()
               for m in ("VERDICT:", CRITIC_MARKER, VERIFIER_MARKER)):
            problem = "The `What's new:` line does not fit either accepted form."
        return Decision("hold", f"What's new: {problem} (standards/whats-new.md)")
    return None


#: The verdict markers a gate note quotes from untrusted text must never carry
#: (standards/untrusted-content.md).
VERDICT_MARKERS = ("VERDICT:", CRITIC_MARKER, VERIFIER_MARKER)


def without_verdict_markers(text: str) -> str:
    """`text` with every verdict marker taken out, in any case, until none is
    left — so `VERVERDICT:DICT:` cannot reassemble one."""
    pattern = re.compile("|".join(re.escape(m) for m in VERDICT_MARKERS), re.IGNORECASE)
    while True:
        stripped = pattern.sub("", text)
        if stripped == text:
            return text
        text = stripped


def evaluate_proof_record(head_branch, proof, verdict=None, others=()) -> Optional[Decision]:
    """Condition P (DRE-6141). None = proceed. `proof` is the record
    `proof_record.py gather` wrote, parsed (`read_payload`'s input), or None
    when the caller passed no record — which reproduces the pre-DRE-6141
    behavior.

    On a proof-record branch the record must prove its card: every judged
    row of its criterion table met — or accepted by operator decision with
    the decision linked, a link whose shape alone is read (DRE-6244), or a
    wording-only row the checker accepted (DRE-7949) — or every unmet row a
    gap row, a cause word or a history row the PROOF close files as one fix
    card (`proof_record.all_unmet_gaps`, DRE-7952) — by the
    same reader the hygiene lane and the PROOF close judge it with. `verdict`
    is the critic verdict condition 2 bound to the head, `{"body", "url"}`,
    and `others` the body of every comment not authored by the qa-bot: an
    acceptance line counts only in the first, and one in the second is named
    the reading run's own. Anything else is a `hold` naming why —
    a row not met, no criterion table, no judged row, no record found, a
    record that could not be read. Never a `wait`, which says nothing on the
    pull request, and never `human`, which invites a person to merge an
    unproven record by hand. The hold is posted once per head, and a re-run
    that amends the record until every row is met lifts it.

    The reason quotes the record, which is untrusted text the qa-bot posts:
    it is one line and carries no verdict marker.
    """
    import proof_record  # lazy: the leaf the PROOF close reads too

    if proof is None or not proof_record.proof_record_branch(head_branch):
        return None
    record = proof_record.read_payload(proof)
    if record is None:
        record = proof_record.Record(
            None, None, "the record was gathered as if this were not a "
            "proof-record branch")
    why = proof_record.shortfall(record, verdict, others)
    if why is None:
        return None
    why = " ".join(without_verdict_markers(why).split())
    return Decision("hold", f"proof record not proven: {why} (DRE-6141)")


def gated_as_prelaunch(stage, stage_change: bool, head_branch) -> bool:
    """Does the prelaunch rule apply to this pull request (DRE-10719)?

    Only when the stage reads exactly `prelaunch`. Some pull requests are
    gated as `live` all the same, so no review is skipped for them. Whether the
    owner is asked is a question of its own (`owner_has_a_say`)."""
    import proof_record  # lazy: the leaf the PROOF close reads too

    if stage != STAGE_PRELAUNCH or stage_change:
        return False
    return not proof_record.proof_record_branch(head_branch)


def owner_has_a_say(head_branch, proof) -> bool:
    """Does condition A apply to this pull request (DRE-13710)? To every one
    but a proof record that changes its record file and nothing else, which
    `proof_record.py gather` says with `alone`."""
    import proof_record  # lazy: the leaf the PROOF close reads too

    return not (proof_record.proof_record_branch(head_branch)
                and isinstance(proof, dict) and proof.get("alone") is True)


def evaluate_stage_decision(stage_decision, reason="",
                            unread: bool = False) -> Optional[Decision]:
    """Condition G (DRE-10719): a pull request that changes `stage` or
    `stage_decisions` merges only when the CEO's decision it proposes reads
    `verified` (`release_stage.py verify-decision`). None = proceed.

    Anything else — `unverified`, `unknown`, an unrecognized answer or no
    answer at all — is `human`, the way condition D decides a change that
    waits for a person: the critic judges the change as code and holds no
    Linear key, so no verdict and no wake changes this answer. The reader's
    reason is quoted on one line, and the pull request supplies part of what
    it quotes (the decision's words), so no verdict marker survives in it.

    `unread` is a pull request whose file list may name the release.json and
    one side of which could not be read, so whether it changes the stage is
    not known. That is a `hold`, never `human`: nothing needs a person, and
    the next evaluation reads both sides again (as condition 3's unreadable
    scope holds)."""
    if unread:
        why = " ".join(without_verdict_markers(reason or "").split())
        return Decision("hold", "stage mark unread: "
                        + (why or "the release.json could not be read")
                        + " — holding; the next evaluation reads it again")
    if stage_decision == STAGE_DECISION_VERIFIED:
        return None
    status = (STAGE_DECISION_UNVERIFIED if stage_decision == STAGE_DECISION_UNVERIFIED
              else STAGE_DECISION_UNKNOWN)
    why = " ".join(without_verdict_markers(reason or "").split())
    if not why:
        why = ("no decision check was read" if stage_decision is None
               else f"the check answered {stage_decision!r}")
    return Decision("human", f"stage change: the CEO's decision is {status} — {why}")


def evaluate_red_main(stage, main, main_sha="", main_check="",
                      head_branch="") -> Optional[Decision]:
    """The red-main hold (DRE-10733): in a `prelaunch` repo, while `main` is
    red and its repair is in flight, the gate merges the repair and nothing
    else. None = proceed.

    `stage` is the stage the pull request is GATED as, which `_decide` passes
    from `gated_as_prelaunch`: a pull request that changes the stage mark and
    a proof-record branch are always gated as `live`, so the hold no more
    holds them than any pull request in a `live` repo — one answer to "gated
    as live" for every prelaunch rule. Only `main` red holds. `unrepaired` holds nothing, because no repair is
    coming to clear it, and `unknown` is gated as `live` by the caller. The
    repair is a pull request on a `repair/` branch. The check name is GitHub's
    and the repo's, so the reason carries no verdict marker and one line."""
    if stage != STAGE_PRELAUNCH or main != MAIN_RED:
        return None
    if (head_branch or "").startswith(REPAIR_BRANCH_PREFIX):
        return None
    check = " ".join(without_verdict_markers(main_check or "").split())
    named = f" ({check})" if check else ""
    return Decision("wait", f"{RED_MAIN_WAIT_OPENER} {(main_sha or '?')[:12]}{named} — "
                            "in a prelaunch repo only the repair merges until main is green")


def evaluate_owner_answer(answer, reason="") -> Optional[Decision]:
    """Condition A (DRE-13710). None = `clear`, proceed. The reason may be
    posted on the pull request, so it is one line and carries no verdict marker."""
    if answer == OWNER_CLEAR:
        return None
    why = " ".join(without_verdict_markers(reason or "").split())
    return Decision("hold" if answer == OWNER_HOLD else "wait",
                    f"{OWNER_ANSWER_OPENER}{why or 'no reason was given'} (DRE-13710)")


def decide(*args, owners=None, **kwargs) -> Decision:
    """The whole gate — `_decide`'s conditions, then condition O (DRE-4341)
    over `owners`, `code_owner_hold.read_owners`'s answer. Every decision
    carries that answer as `code_owner_review`, whatever it decided, so the
    workflow can release a card the gate parked on any evaluation where the
    review has landed. The default (None) reproduces the pre-DRE-4341
    behavior for every caller that never passes it."""
    decision = _decide(*args, owners=owners, **kwargs)
    if owners is not None:
        decision.code_owner_review = owners.state
    return decision


def _decide(
    head_sha: str,
    qa_login: str,
    check_runs,
    comments,
    review_suites=frozenset(),
    compare_status=None,
    head_branch: str = "",
    pr_author: str = "",
    pr_commits=(),
    head_content_id: Optional[str] = None,
    merge_state: str = "",
    is_draft: bool = False,
    fix_lane=None,
    pr_number=None,
    unfinished_runs=(),
    stack=None,
    branch_commits=None,
    owners=None,
    pr_body=None,
    pr_created_at=None,
    proof=None,
    workflow_runs=None,
    verifier_scope: Optional[VerifierScope] = None,
    base_ref=None,
    default_branch=None,
    pr_files=None,
    stage=None,
    stage_change: bool = False,
    stage_decision=None,
    stage_decision_reason: str = "",
    stage_unread: bool = False,
    comments_unread: bool = False,
    main=MAIN_GREEN,
    main_sha: str = "",
    main_check: str = "",
    owner_answer: Optional[str] = None,
    owner_answer_reason: str = "",
) -> Decision:
    """The whole gate: conditions 0 → D → 1 → 2 → 3 → B → P → S → F → 4 → W
    → O → G → R → A, first blocker wins.
    `review_suites` is the verified-origin record from review_suite_ids();
    the default (empty — nothing excluded) is the fail-closed direction.
    `head_branch` / `pr_author` / `pr_commits` are the dependabot-policy
    record (DRE-2039); the defaults reproduce the pre-DRE-2039 behavior
    exactly.

    `merge_state` is the conflict record — GitHub's own `mergeStateStatus`
    (DRE-2416). Condition 0 runs FIRST, exactly where the shell arm it
    replaces sat: a conflicted branch routes to the fix agent whatever its
    CI or verdict state says, and it does so BEFORE condition D so a
    conflicted Dependabot PR keeps its exemption (Dependabot rebases and
    recreates its own conflicts; the fix agent has no card to work).

    `compare_status` is the branch-currency record. Since DRE-2416 it
    decides NOTHING — behind, diverged, unverifiable and current all merge
    alike; a behind head is recorded as a note so the run log says so. The
    fleet does not require up-to-date branches and this gate is the single
    writer of that rule (CEO decision 2026-08-20, DRE-2597).

    `head_content_id` is the content-binding record (DRE-2340) — the id of
    the PR's own contribution at the CURRENT head, computed by main() from
    the compare payload. None (the default, and the fail-closed direction
    on a truncated or blipped record) means verdicts bind the head SHA
    alone. `pr_commits` doubles as the carry's condition 4.

    `is_draft` is the draft record (DRE-3467) — condition 4, evaluated LAST
    so a draft that is not otherwise ready keeps reading as today's `wait`.
    The default (False) reproduces the pre-DRE-3467 behavior for every
    caller that never passes it.

    `fix_lane` / `pr_number` are the fix-lane record (DRE-4486) — condition
    F, evaluated after 1-3 and before condition 4. The defaults (None)
    reproduce the pre-DRE-4486 behavior exactly for every caller that never
    passes them, which is what `test_the_race_merges_today_without_
    condition_f` drives to prove this condition is the thing being
    tested.

    `unfinished_runs` is condition 1's workflow-runs record (DRE-5045), as
    the module-level `unfinished_runs()` computes it: a run on the head that
    has not finished is CI still running, and `None` (the listing could not
    be read) waits. The default (empty) reproduces the pre-DRE-5045 behavior
    for every caller that never passes it.

    `stack` / `branch_commits` are condition S's record (DRE-4103):
    `stacked_prs.read_stack`'s answer and `stacked_prs.branch_commits` over
    the same compare payload `head_content_id` comes from. Evaluated after
    the pull request's OWN verdicts (its own REQUEST_CHANGES is the more
    direct answer) and before F and 4, whose notes would otherwise claim a
    merge is all that is left. The default (None) reproduces the
    pre-DRE-4103 behavior for every caller that never passes it.

    `owners` is condition O's reading (DRE-4341), evaluated after condition
    4: reaching it means every other condition said merge, so the one thing
    the hold's note asks for — the code owner's approval — is the one thing
    left.

    `pr_body` / `pr_created_at` are condition W's record (DRE-5511), the
    pull request's body and GitHub's `createdAt` for it, evaluated after
    condition 4 and before O so it never pre-empts a pending review, a stack
    hold or a fix in flight. The defaults (None), and an empty body,
    reproduce the pre-DRE-5511 behavior for every caller that never passes
    them.

    `proof` is condition P's record (DRE-6141), what `proof_record.py
    gather` wrote, parsed. Evaluated after the critic and verifier
    conditions, so the critic's own REQUEST_CHANGES still reads as the
    critic's hold (the DRE-5931 re-run acts on it), and before S. The
    default (None) reproduces the pre-DRE-6141 behavior.

    `workflow_runs` is the head's workflow-runs record itself (DRE-6570),
    which condition 1 reads to call a check run finished that GitHub still
    lists as unfinished. Every decision past condition 1 then carries one
    note per such check, so a merge made on the rule can be traced. The
    default (None) reproduces the pre-DRE-6570 behavior.

    `verifier_scope` is condition 3's scope record (DRE-7165),
    `read_verifier_scope`'s answer at the current head, read only when the
    Verifier's verdict is for an older head and does not carry. A verdict
    the Verifier no longer gates is ignored, never carried. The default
    (None) reproduces the pre-DRE-7165 behavior.

    `base_ref` / `default_branch` are condition B's record (DRE-8503), the
    pull request's `baseRefName` and the repository's `default_branch`,
    evaluated after 3 and before P. The defaults (None) reproduce the
    pre-DRE-8503 behavior for every caller that never passes them.

    `pr_files` is condition D's second source (DRE-9525), the pull request's
    changed files, read only for a genuine Dependabot PR whose commits name
    no update type. Its `proved from the diff:` notes lead the notes of every
    decision after D, ahead of the finished-check notes. The default (None)
    reproduces the pre-DRE-9525 behavior.

    `stage` is the repo's effective release stage (DRE-10719), as
    `release_stage.py read` prints it from the default branch. `prelaunch`
    makes condition 2 not required — the critic verdict's absence or
    staleness, or a standing rejection that says `serious:no`, neither waits
    nor holds; any other rejection holds until a newer verdict replaces it
    (`evaluate_serious`, DRE-13702), and `comments_unread`, a thread that
    could not be read, waits — and leaves every other condition as it is, in
    its place. Condition 3 decides as
    under `live` once the critic's APPROVE is bound; with none, only a
    Verifier verdict bound to the head is read, and one that does not pass
    holds. `gated_as_prelaunch` names the pull requests always gated as
    `live` whatever the stage. Any other value is `live`. The default (None)
    is `live` too, and a decision then asks for the stage (`ask_stage`) in
    the two places a `prelaunch` reading changes the answer: a stop at
    condition 2, and — since DRE-10733's condition R holds a merge while
    `main` is red, and condition A decides there too — a merge. Every stop
    between them decides alike in both stages. `unread` is a stage nobody
    could read: gated as `live`, and a merge waits (DRE-13710).

    `stage_change` / `stage_decision` / `stage_decision_reason` are condition
    G's record: whether the pull request changes `stage` or
    `stage_decisions` in its release.json (`release_stage.changes_stage`), and
    the decision check's answer for the decision it proposes. A decision
    passed alone is a stage change. `stage_unread` is one whose release.json
    could not be read on both sides: gated as a stage change, and held. Evaluated LAST, after O, so a stage
    change waits for a person only once every other condition said merge.
    The defaults reproduce the pre-DRE-10719 behavior.

    `main` / `main_sha` / `main_check` are condition R's record (DRE-10733),
    what `red_main_hold.py read` answered about the default branch's head.
    Under `prelaunch`, `red` makes every pull request but a `repair/` one
    wait, evaluated after G so it holds only a pull request every other
    condition would merge; `unknown`, or any value that is not one of the
    four, gates the pull request as `live`, the way every doubt reads. Under
    `live` it changes nothing. The default (`green`) reproduces the
    pre-DRE-10733 behavior.

    `owner_answer` / `owner_answer_reason` are condition A's record (DRE-13710),
    what `owner_answer_gate.py` answered. Read only in a `prelaunch` project,
    however the pull request itself is gated, and only on a merge. The default (None) is "not asked yet": the merge is decided as
    before and asks (`ask_owner_answer`)."""
    stage_change = bool(stage_change or stage_unread
                        or stage_decision is not None)
    prelaunch = gated_as_prelaunch(stage, stage_change, head_branch)
    # DRE-13710: read off the stage alone, not off how the pull request is gated.
    owner_decides = (stage == STAGE_PRELAUNCH
                     and owner_has_a_say(head_branch, proof))
    if main not in (MAIN_GREEN, MAIN_RED, MAIN_UNREPAIRED):
        prelaunch = False
    blocked = evaluate_conflict(merge_state)
    if blocked:
        return blocked

    blocked, proof_notes = evaluate_dependabot(head_branch, pr_author,
                                               pr_commits, pr_files)
    if blocked:
        return blocked

    blocked = evaluate_checks(check_runs, review_suites, unfinished_runs,
                              workflow_runs=workflow_runs)
    if blocked:
        blocked.notes[:0] = proof_notes
        return blocked
    finished_notes = finished_check_notes(check_runs, review_suites,
                                          workflow_runs)

    def _noted(decision: Decision) -> Decision:
        """DRE-6570: the checks condition 1 read as finished by record —
        behind DRE-9525's diff proof, which leads every decision after D."""
        decision.notes[:0] = [*proof_notes, *finished_notes]
        return decision

    pr_commit_shas = commit_shas(pr_commits)
    # Verdicts honoured across a head change, collected as they are read so
    # the carry can be reported wherever the decision lands.
    carried = []
    # Notes a later condition owes every decision after it (DRE-10751).
    late_notes = []

    def _unread_stage(decision: Decision) -> Decision:
        """DRE-10719: a stop at condition 2 with no stage read asks for it —
        one of the two places a `prelaunch` reading decides differently (the
        other is the merge, DRE-10733, asked for where it is decided). A stop
        at 3 never asks: condition 3 decides alike in both stages whenever
        the critic's APPROVE is bound to the head."""
        if stage is None and gated_as_prelaunch(STAGE_PRELAUNCH, stage_change,
                                                head_branch):
            decision.ask_stage = True
        return _noted(decision)

    critic = latest_verdict_record(comments, qa_login, CRITIC_MARKER)
    critic_line = first_line(None if critic is None else critic.get("body"))
    blocked = evaluate_critic(
        critic_line, head_sha, head_content_id, pr_commit_shas
    )
    # DRE-10719: under `prelaunch` condition 2 is not required. A critic
    # APPROVE bound to the head is still honoured exactly as under `live`;
    # anything short of one is a merge that skipped the review, which honours
    # no critic verdict, so nothing is carried.
    reviewed = blocked is None
    if blocked and not prelaunch:
        return _unread_stage(blocked)
    if blocked:
        # DRE-13702: what is not required is an APPROVE. A serious fault still
        # holds, and a thread nobody could read may carry one.
        blocked = (Decision("wait", "the pull request's comments could not be "
                            "read, so whether a serious fault stands is "
                            "unknown — wait (DRE-13702)")
                   if comments_unread else evaluate_serious(comments, qa_login))
        if blocked:
            return _noted(blocked)
    verifier_line = first_line(
        latest_verdict_comment(comments, qa_login, VERIFIER_MARKER)
    )
    verifier_sha = verdict_sha(verifier_line)
    note = ""
    if reviewed:
        critic_sha = verdict_sha(critic_line)
        if critic_sha and critic_sha != head_sha:
            carried.append(f"critic@{critic_sha}")

        # Condition 3 decides exactly as under `live` in both stages once the
        # critic's APPROVE is bound: `standards/release-stage.md` lets a
        # prelaunch merge go without the critic, never past a Verifier FAIL.
        blocked, note = evaluate_verifier(
            verifier_line, head_sha, head_content_id, pr_commit_shas,
            scope=verifier_scope,
        )
        if blocked:
            return _noted(blocked)
        # Only a verdict that CARRIED is reported as carried: one the Verifier
        # no longer gates was ignored, not honoured (DRE-7165).
        if verifier_sha and verifier_sha != head_sha and carries_content(
            verifier_line, verifier_sha, head_content_id, pr_commit_shas
        ):
            carried.append(f"verifier@{verifier_sha}")
    elif verifier_sha and (verifier_sha == head_sha or carries_content(
            verifier_line, verifier_sha, head_content_id, pr_commit_shas)):
        # A prelaunch merge that skipped the review still stops at a Verifier
        # verdict bound to this head that does not pass: the review is not
        # waited for, but a standing FAIL of this very head is never merged
        # past. A verdict for an earlier head, or none, is the review not yet
        # done — the Verifier verifies an approved head — and is not read.
        blocked, _ = evaluate_verifier(
            verifier_line, head_sha, head_content_id, pr_commit_shas,
            scope=verifier_scope,
        )
        if blocked:
            return _noted(blocked)

    def _decided(decision: Decision) -> Decision:
        """Attach the carry record to whatever the gate finally decides —
        the PR gets its explanation however the evaluation ends."""
        if carried:
            decision.carried = carried
            decision.content_id = head_content_id
        decision.notes.extend(late_notes)
        return _noted(decision)

    # Condition B (DRE-8503): the verdicts say merge, but a merge into a
    # branch that is not the default lands nothing.
    blocked = evaluate_base(base_ref, default_branch)
    if blocked:
        return _decided(blocked)

    # Condition P (DRE-6141): the critic approved a proof record, but a
    # record whose rows were not all seen working proves nothing.
    # The critic's acceptance of a wording-only row is read only in the
    # verdict condition 2 just bound (DRE-7949).
    # DRE-10719: built only from a verdict that is there. A prelaunch merge
    # can reach here with none, and P acts only on a proof-record branch,
    # which is always gated as `live`, so the empty record never decides.
    bound = ({} if critic is None
             else {"body": critic.get("body") or "", "url": critic.get("html_url")})
    others = [c.get("body") or "" for c in comments
              if (c.get("user") or {}).get("login") != qa_login]
    blocked = evaluate_proof_record(head_branch, proof, bound, others)
    if blocked:
        return _decided(blocked)

    # Condition S (DRE-4103): this pull request's own verdicts say merge, but
    # a merge also lands every open pull request its branch carries.
    blocked = evaluate_stack(stack, branch_commits, pr_number, qa_login,
                             head_sha)
    # DRE-10751: past the compare's cap, what the longer check cost is said
    # on whatever is decided from here on.
    late_note = stack_note(stack, branch_commits, pr_number, head_sha)
    if late_note:
        late_notes.append(late_note)
    if blocked:
        return _decided(blocked)

    # Condition F (DRE-4486), before the draft note: a fix run in flight for
    # this pull request would be stranded on a dead branch by a merge now.
    blocked = evaluate_fix_lane(fix_lane, pr_number)
    if blocked:
        return _decided(blocked)

    # Condition 4 LAST (DRE-3467): reaching it means every other condition
    # said merge, so the note the workflow posts is about the draft flag and
    # nothing else. Routed through _decided so a verdict carried across a
    # head change is still explained on the PR.
    blocked = evaluate_draft(is_draft)
    if blocked:
        return _decided(blocked)

    # Condition W (DRE-5511): the body's `What's new:` line, only when a
    # caller passed the body — the backstop for a review carried or skipped.
    if pr_body:
        blocked = evaluate_whats_new(head_branch, pr_body, pr_created_at)
        if blocked:
            return _decided(blocked)

    # Condition O (DRE-4341), last: GitHub would refuse this merge for a
    # missing code-owner review, so it is a hold that names who, not a merge
    # that fails "for real" on every wake.
    blocked, owners_note = evaluate_owners(owners)
    if blocked:
        return _decided(blocked)

    # Condition G (DRE-10719), last: a change to the stage mark merges only
    # on a verified CEO decision, in every repo, whatever its stage.
    if stage_change:
        blocked = evaluate_stage_decision(stage_decision, stage_decision_reason,
                                          unread=stage_unread)
        if blocked:
            return _decided(blocked)

    # Condition R (DRE-10733), after G: in a prelaunch repo, while main is red
    # and its repair is in flight, only the repair merges. It reads the stage
    # as gated — `gated_as_prelaunch`, as every other prelaunch rule does.
    blocked = evaluate_red_main(STAGE_PRELAUNCH if prelaunch else STAGE_LIVE,
                                main, main_sha, main_check, head_branch)
    if blocked:
        return _decided(blocked)

    # Condition A (DRE-13710), last: every other condition would merge.
    if stage == STAGE_UNREAD and owner_has_a_say(head_branch, proof):
        return _decided(evaluate_owner_answer(OWNER_WAIT, STAGE_UNREAD_WHY))
    if owner_decides and owner_answer is not None:
        blocked = evaluate_owner_answer(owner_answer, owner_answer_reason)
        if blocked:
            return _decided(blocked)

    if not reviewed:
        # The verdict is named by its first line with every verdict marker
        # taken out: this reason may be quoted into a comment the gate reads.
        named = " ".join(without_verdict_markers(critic_line or "").split())
        reason = (
            "CI green — prelaunch: merged without waiting for review "
            f"(critic: {named or 'no verdict'}) — merge as qa-bot"
        )
    elif carried:
        reason = (
            f"CI green + critic APPROVE bound to {critic_sha or head_sha}, "
            f"carried to head {head_sha}: the PR's own changes are unchanged "
            f"(content:{head_content_id}) — merge as qa-bot"
        )
    else:
        reason = f"CI green + critic APPROVE bound to {head_sha} — merge as qa-bot"
    decision = _decided(Decision("merge", reason))
    decision.skipped_review = not reviewed
    decision.ask_owner_answer = owner_decides and owner_answer is None
    # DRE-10733: with no stage read, the merge path asks for it too, because
    # condition R decides here — an approval that landed before any hold was
    # posted would otherwise merge past a red main — and so does condition A
    # (DRE-13710).
    if stage is None and owner_has_a_say(head_branch, proof):
        decision.ask_stage = True
    if note:
        decision.notes.append(note)
    # DRE-2416: freshness is not a gate, but a behind-base merge is
    # deliberate and the run log has to say so.
    stale_note = currency_note(compare_status)
    if stale_note:
        decision.notes.append(stale_note)
    if owners_note:
        decision.notes.append(owners_note)
    return decision


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--head-sha", required=True,
                        help="the PR's current headRefOid (full 40-hex)")
    parser.add_argument("--qa-login", required=True,
                        help="trusted verdict author, e.g. agent-bureau-qa-bot[bot]")
    parser.add_argument("--check-runs-file", required=True,
                        help="raw REST payload of GET commits/{sha}/check-runs")
    parser.add_argument("--comments-file", required=True,
                        help="raw REST payload of GET issues/{pr}/comments")
    parser.add_argument("--workflow-runs-file", required=True,
                        help="raw REST payload of GET actions/runs?head_sha=<sha> "
                             "— the verified-origin record for the review-run "
                             "exclusion (DRE-1994)")
    parser.add_argument("--comments-unread", action="store_true",
                        help="the comments read failed, so --comments-file is "
                             "a substitute: a prelaunch merge waits (DRE-13702)")
    parser.add_argument("--compare-file", required=True,
                        help="raw REST payload of GET "
                             "compare/{base}...{head_sha} — the head's "
                             "content-binding record (DRE-2340, .files[]); "
                             "its .status is reported as a note and gates "
                             "nothing (DRE-2416). Must NOT be trimmed")
    parser.add_argument("--merge-state", default="",
                        help="GitHub's mergeStateStatus for the PR — the "
                             "conflict record (DRE-2416). DIRTY routes to "
                             "the fix agent; omitted claims no conflict")
    parser.add_argument("--is-draft", default="",
                        help="GitHub's own isDraft for the PR (the JSON "
                             "literal true/false) — the draft record "
                             "(DRE-3467). GitHub never merges a draft, so a "
                             "draft is `human`; omitted claims not-a-draft")
    parser.add_argument("--review-workflows",
                        default=",".join(DEFAULT_REVIEW_WORKFLOWS),
                        help="comma-separated paths of the review workflow "
                             "files whose check runs are excluded from the "
                             "all-green rule")
    # Dependabot-policy record (DRE-2039) — optional; omitting all three
    # reproduces the pre-DRE-2039 behavior (no dependabot leniency, no
    # dependabot refusal).
    parser.add_argument("--head-branch", default="",
                        help="the PR's head branch ref (condition D applies "
                             "only to dependabot/** branches)")
    parser.add_argument("--pr-author", default="",
                        help="the PR author's login per GET pulls/{pr} "
                             ".user.login, e.g. dependabot[bot]")
    parser.add_argument("--pr-commits-file", default=None,
                        help="raw REST payload of GET pulls/{pr}/commits — "
                             "carries Dependabot's update-type metadata "
                             "(DRE-2039) and proves a carried verdict's "
                             "commit is still in this PR's history "
                             "(DRE-2340); an empty list is fail-closed")
    parser.add_argument("--pr-files-file", default=None,
                        help="raw `gh api --paginate --slurp` payload of GET "
                             "pulls/{pr}/files — a Dependabot PR's diff, read "
                             "when its commits name no update type (DRE-9525). "
                             "Missing, not JSON or empty is `wait`; omitted "
                             "reproduces the pre-DRE-9525 behavior")
    # Condition F's record (DRE-4486) — optional; omitting both reproduces
    # the pre-DRE-4486 behavior for every caller that never passes them.
    parser.add_argument("--fix-lane-file", default=None,
                        help="the Agent Fix lane record written by "
                             "`stranded_fix.py lane` — which pull requests "
                             "have a fix run queued or running (DRE-4486). A "
                             "file that cannot be read is fail-closed: the "
                             "gate waits rather than strand a late fix")
    parser.add_argument("--pr-number", default=None,
                        help="the pull request being gated — condition F "
                             "attributes in-flight fix runs to it (DRE-4486)")
    # Condition S's record (DRE-4103) — optional; omitting it reproduces the
    # pre-DRE-4103 behavior for every caller that never passes it.
    parser.add_argument("--stack-file", default=None,
                        help="the stack record written by `stacked_prs.py "
                             "gather` — the repo's open pull requests and the "
                             "threads of those this branch carries (DRE-4103). "
                             "A file that cannot be read is fail-closed: the "
                             "gate holds rather than assume nothing is "
                             "stacked under this pull request")
    # Condition O's record (DRE-4341) — optional; omitting it reproduces the
    # pre-DRE-4341 behavior for every caller that never passes it.
    parser.add_argument("--owners-file", default=None,
                        help="the owners record written by `code_owner_hold.py "
                             "gather` — the base branch's rules, the PR's "
                             "reviews and CODEOWNERS (DRE-4341). A file that "
                             "cannot be read is UNKNOWN: the gate merges as "
                             "before and a refusal stays loud")
    # Condition W's record (DRE-5511) — optional; omitting the body, or an
    # empty body file, reproduces the pre-DRE-5511 behavior.
    parser.add_argument("--pr-body-file", default="",
                        help="the pull request's body as text — condition W "
                             "holds a body with no `What's new:` line "
                             "(standards/whats-new.md). Empty or unreadable "
                             "is OFF: the gate decides as it did before")
    parser.add_argument("--pr-created-at", default="",
                        help="GitHub's createdAt for the pull request (ISO "
                             "8601) — the rule binds only pull requests "
                             "opened after the cutover. Empty or unparseable "
                             "is OFF, never a hold")
    # Condition P's record (DRE-6141) — optional; omitting it reproduces the
    # pre-DRE-6141 behavior for every caller that never passes it.
    parser.add_argument("--proof-record-file", default=None,
                        help="the proof record written by `proof_record.py "
                             "gather` (DRE-6141). On a proof-record branch a "
                             "record not fully met is a hold, and so is a "
                             "file that cannot be read; on any other branch "
                             "it is not read")
    # Condition 3's scope record (DRE-7165) — optional; omitting the snapshot
    # flag reproduces the pre-DRE-7165 behavior for every caller.
    parser.add_argument("--card", default="",
                        help="the card the branch names (DRE-N), as the "
                             "workflow derives it; empty = the branch names "
                             "no card, so the card gives no scope signal")
    parser.add_argument("--card-snapshot-file", default=None,
                        help="the card snapshot `card_snapshot.py take` wrote "
                             "(DRE-7165). Passed, a verifier verdict for an "
                             "older head is judged by verify_scope.decide at "
                             "the current head; a card with no readable "
                             "snapshot holds")
    # Condition B's record (DRE-8503) — optional; omitting --base-ref
    # reproduces the pre-DRE-8503 behavior for every caller.
    parser.add_argument("--base-ref", default=None,
                        help="the pull request's baseRefName. Passed, a base "
                             "that is not --default-branch holds until the "
                             "pull request is retargeted (DRE-8503)")
    parser.add_argument("--default-branch", default="",
                        help="the repository's default_branch, as GitHub "
                             "reports it. Empty or unreadable with --base-ref "
                             "passed is UNKNOWN, and holds")
    # The release stage (DRE-10719) — optional; omitting it decides as
    # `live` and, on a stop at condition 2 or a merge, prints `stage=ask`.
    parser.add_argument("--stage", default=None,
                        help="the repo's effective stage as `release_stage.py "
                             "read --repo` prints it from the default branch: "
                             "prelaunch does not wait for the critic; "
                             "anything else is live, and under `unread`, a "
                             "stage that could not be read, a merge waits")
    parser.add_argument("--stage-change", action="store_true",
                        help="the pull request changes `stage` or "
                             "`stage_decisions` in its release.json "
                             "(release_stage.changes_stage) — gated as live, "
                             "and merged only on a verified decision")
    parser.add_argument("--stage-decision", default=None,
                        help="`release_stage.py verify-decision`'s answer for "
                             "the decision the pull request proposes "
                             "(verified | unverified | unknown), passed only "
                             "on a stage change; passed, it is one. Anything "
                             "but verified waits for a person")
    parser.add_argument("--stage-decision-reason", default="",
                        help="the decision check's own reason= line, quoted "
                             "in the decision's reason")
    parser.add_argument("--stage-unread", action="store_true",
                        help="the pull request's release.json could not be "
                             "read on both sides, so whether it changes the "
                             "stage is unknown — gated as a stage change, and "
                             "held until a read succeeds")
    # The red-main hold (DRE-10733) — optional; omitted, main reads green.
    parser.add_argument("--main", default=MAIN_GREEN, choices=MAIN_STATES,
                        help="`red_main_hold.py read`'s answer for the default "
                             "branch: under prelaunch, red waits every pull "
                             "request but a repair/ one, and unknown gates it "
                             "as live. Changes nothing under live")
    parser.add_argument("--main-sha", default="",
                        help="the default branch's head, named in the wait's reason")
    parser.add_argument("--main-check", default="",
                        help="the first failing check at that head, named in "
                             "the wait's reason")
    # Condition A's record (DRE-13710) — optional; omitted, a prelaunch merge
    # prints `owner_answer=ask`.
    parser.add_argument("--owner-answer", default=None, choices=OWNER_ANSWERS,
                        help="`owner_answer_gate.py`'s answer: under prelaunch "
                             "only clear merges. Changes nothing under live")
    parser.add_argument("--owner-answer-reason", default="",
                        help="that script's reason= line, quoted in the "
                             "decision's reason")
    return parser


def build_precheck_parser() -> argparse.ArgumentParser:
    """`merge_gate.py precheck`: condition 1's wait from its two records."""
    parser = argparse.ArgumentParser(
        prog="merge_gate.py precheck",
        description="Answer condition 1's wait from the check runs and the "
                    "runs listing alone (Stage 2 #19); prints precheck=wait "
                    "or precheck=evaluate, then reason=.",
    )
    parser.add_argument("--check-runs-file", required=True,
                        help="raw REST payload of GET commits/{sha}/check-runs")
    parser.add_argument("--workflow-runs-file", required=True,
                        help="raw REST payload of GET actions/runs?head_sha=<sha>, "
                             f"or {UNREADABLE_WORKFLOW_RUNS} when the read failed")
    parser.add_argument("--review-workflows",
                        default=",".join(DEFAULT_REVIEW_WORKFLOWS),
                        help="the same review paths the full decision excludes")
    parser.add_argument("--merge-state", default="",
                        help="GitHub's mergeStateStatus — DIRTY is never "
                             "answered early (condition 0 comes first)")
    parser.add_argument("--head-branch", default="",
                        help="dependabot/* is never answered early "
                             "(condition D comes first and needs the commits)")
    return parser


_CREATED_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T[0-9:.]+(?:Z|[+-]\d{2}:\d{2})$")


def build_last_test_run_parser() -> argparse.ArgumentParser:
    """`merge_gate.py last-test-run`: the anchor of the new-test rule."""
    parser = argparse.ArgumentParser(
        prog="merge_gate.py last-test-run",
        description="Print the created_at of the head's last test run — its "
                    "newest pull_request run at a non-review workflow path "
                    "(DRE-6872) — as created_at=<value>, or created_at=none.",
    )
    parser.add_argument("--workflow-runs-file", required=True,
                        help="raw REST payload of GET actions/runs?head_sha=<sha>; "
                             f"{UNREADABLE_WORKFLOW_RUNS} exits 2 with no line")
    parser.add_argument("--review-workflows",
                        default=",".join(DEFAULT_REVIEW_WORKFLOWS),
                        help="the same review paths condition 1 excludes")
    return parser


def build_tip_at_parser() -> argparse.ArgumentParser:
    """`merge_gate.py tip-at`: `main`'s tip when the last test run began."""
    parser = argparse.ArgumentParser(
        prog="merge_gate.py tip-at",
        description="Print the commit the branch's tip stood at a moment, "
                    "walked on its first-parent line from the listing's "
                    "first commit (DRE-6966), as sha=<40 hex>, or sha=none.",
    )
    parser.add_argument("--commits-file", required=True,
                        help="raw REST payload of GET commits?sha=<branch>: "
                             "one page, or an array of pages in order; a "
                             "file that cannot be read exits 2 with no line")
    parser.add_argument("--at", required=True,
                        help="the moment — the last test run's created_at")
    return parser


def _die(msg: str) -> "NoReturn":  # noqa: F821
    print(f"merge_gate: {msg}", file=sys.stderr)
    sys.exit(2)


def _read_check_runs(path: str) -> list:
    """The check-runs record, or exit 2 — a caller that broke.

    Every run on every page (DRE-6532): the bare object, a flat list of runs,
    or the array of pages `gh api --paginate --slurp` writes. GitHub pages
    the runs 30 at a time, newest first, so a reader that stops at one page
    loses the oldest — the CI jobs — and counts a red head green."""
    try:
        with open(path) as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        _die(f"cannot read check runs: {e}")
    if isinstance(payload, dict) and not isinstance(payload.get("check_runs"), list):
        _die("check-runs payload has no check_runs list")
    try:
        return _check_runs(payload)
    except ValueError as e:
        _die(f"cannot read check runs: {e}")


def _read_workflow_runs(path: str):
    """The runs listing as a list, or None for the workflow's substitute for
    a failed read (DRE-5045). It is not a listing and is not judged as one —
    condition 1 waits on it. Anything ELSE without a list is still a caller
    that broke, and exits 2."""
    try:
        with open(path) as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        _die(f"cannot read workflow runs: {e}")
    if payload == json.loads(UNREADABLE_WORKFLOW_RUNS):
        return None
    workflow_runs = (
        payload.get("workflow_runs") if isinstance(payload, dict) else payload
    )
    if not isinstance(workflow_runs, list):
        _die("workflow-runs payload has no workflow_runs list")
    return workflow_runs


def _review_paths(raw: str) -> frozenset:
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def precheck_main(argv) -> int:
    """Exit 0 with `precheck=wait` or `precheck=evaluate`; exit 2 on a
    record that cannot be read, which evaluate_and_merge.sh reads as
    `evaluate` — the full decision then meets the same record and answers
    exactly as it did before there was a precheck."""
    args = build_precheck_parser().parse_args(argv)
    decision = precheck(
        _read_check_runs(args.check_runs_file),
        _read_workflow_runs(args.workflow_runs_file),
        merge_state=args.merge_state,
        head_branch=args.head_branch,
        review_workflows=_review_paths(args.review_workflows),
    )
    if decision is None:
        print("precheck=evaluate")
        print("reason=condition 1 does not wait on these records — the full "
              "decision reads the rest")
    else:
        print("precheck=wait")
        print(f"reason={decision.reason}")
    return 0


def last_test_run_main(argv) -> int:
    """Exit 0 with `created_at=<value>` or `created_at=none`. An unreadable
    listing, or an anchor with no `created_at`, exits 2 and prints no line:
    the gate then writes `{}`, and the decision waits rather than reading it
    as "no test run" (DRE-6872)."""
    args = build_last_test_run_parser().parse_args(argv)
    workflow_runs = _read_workflow_runs(args.workflow_runs_file)
    if workflow_runs is None:
        _die("the workflow-runs listing could not be read — no anchor run")
    anchor = last_test_run(workflow_runs,
                           review_workflows=_review_paths(args.review_workflows))
    if anchor is None:
        print("created_at=none")
        return 0
    created_at = anchor.get("created_at")
    # It goes into a URL's query, so only a timestamp's characters pass.
    if not isinstance(created_at, str) or not _CREATED_AT_RE.match(created_at):
        _die(f"the last test run (id {anchor.get('id')}) carries no readable "
             f"created_at: {created_at!r}")
    print(f"created_at={created_at}")
    return 0


def tip_at_main(argv) -> int:
    """Exit 0 with `sha=<40 hex>` or `sha=none`. A listing that cannot be
    read, or a tip that is not a full sha, exits 2 and prints no line: the
    gate then keeps `{}`, and the decision waits (DRE-6966)."""
    args = build_tip_at_parser().parse_args(argv)
    try:
        with open(args.commits_file) as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        _die(f"cannot read the commit listing: {e}")
    if not isinstance(payload, list):
        _die("the commit listing is not an array")
    if payload and all(isinstance(page, list) for page in payload):
        payload = [c for page in payload for c in page]
    start = payload[0].get("sha") if payload and isinstance(payload[0], dict) else None
    tip = tip_at(payload, start, args.at)
    if tip is None:
        print("sha=none")
        return 0
    # It goes into the compare's URL, so only a full sha passes.
    if not _HEAD_SHA_RE.match(tip):
        _die(f"the tip the walk found is not a full sha: {tip!r}")
    print(f"sha={tip}")
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["precheck"]:
        return precheck_main(argv[1:])
    if argv[:1] == ["last-test-run"]:
        return last_test_run_main(argv[1:])
    if argv[:1] == ["tip-at"]:
        return tip_at_main(argv[1:])
    args = build_parser().parse_args(argv)

    if not _HEAD_SHA_RE.match(args.head_sha or ""):
        _die(f"--head-sha must be a full 40-hex SHA, got {args.head_sha!r}")
    # The [bot] suffix is GitHub-reserved; an empty or non-App login here
    # means the token minting step broke — fail loud, never fail open.
    if not args.qa_login.endswith("[bot]") or len(args.qa_login) <= len("[bot]"):
        _die(f"--qa-login must be a GitHub App login (…[bot]), got {args.qa_login!r}")
    # DRE-3467: a value that is neither the JSON literal nor absent means the
    # caller broke. Fail LOUD (exit 2, nothing merges) rather than reading it
    # as "not a draft" — a silent default here is the failure this condition
    # exists to stop, wearing a typo.
    draft_raw = (args.is_draft or "").strip().lower()
    if draft_raw not in DRAFT_VALUES:
        _die(f"--is-draft must be true or false (GitHub's own isDraft), "
             f"got {args.is_draft!r}")
    is_draft = DRAFT_VALUES[draft_raw]

    check_runs = _read_check_runs(args.check_runs_file)

    # DRE-4139: the workflow writes `gh api --paginate --slurp`'s array of
    # PAGES, so it is flattened here — one flat list, every page of it.
    try:
        with open(args.comments_file) as f:
            comments = flatten_pages(json.load(f))
    except (OSError, json.JSONDecodeError) as e:
        _die(f"cannot read comments: {e}")
    except ValueError as e:
        _die(f"comments payload is not a comment record: {e}")

    workflow_runs = _read_workflow_runs(args.workflow_runs_file)
    review_paths = _review_paths(args.review_workflows)
    # DRE-5045: None is the workflow's substitute for a failed read, and
    # condition 1 waits on it.
    if workflow_runs is None:
        review_suites = frozenset()
        unfinished = None
    else:
        review_suites = review_suite_ids(workflow_runs, review_paths)
        unfinished = unfinished_runs(workflow_runs, review_paths)

    try:
        with open(args.compare_file) as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        _die(f"cannot read compare record: {e}")
    if not isinstance(payload, dict):
        _die("compare payload is not an object")
    # `{}` (the workflow's blip substitute) yields None. Since DRE-2416 that
    # gates nothing — it just means there is no behind-base note to make.
    compare_status = payload.get("status")
    # DRE-2340: the head's content id comes from the payload the gate has
    # ALREADY read — no new API call on the decision path, and no way for
    # the caller to hand the gate an id computed for a different head. A
    # trimmed, truncated (300-file cap) or blipped record yields None, and
    # None means verdicts bind the head SHA alone, exactly as before.
    head_content_id = content_id(payload)
    # DRE-4103: condition S's commit record, from the same payload.
    branch_commits = stacked_prs.branch_commits(payload)

    pr_commits = []
    if args.pr_commits_file:
        try:
            with open(args.pr_commits_file) as f:
                pr_commits = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            _die(f"cannot read PR commits: {e}")
        if not isinstance(pr_commits, list):
            _die("pr-commits payload is not a list")

    # DRE-9525: a files record that cannot be read is no files, and condition
    # D waits on it — never `human`, never a merge.
    pr_files = None
    if args.pr_files_file:
        try:
            with open(args.pr_files_file) as f:
                pr_files = flatten_pages(json.load(f))
        except (OSError, ValueError):
            pr_files = []

    # DRE-4486: an unreadable lane file is NOT an idle lane. `read_lane`
    # turns every unprovable shape into the fail-closed Lane, and a file the
    # workflow never managed to write is handed to it as exactly that — the
    # gate then waits, which costs one wake, instead of merging past a fix
    # run that is still working.
    fix_lane = None
    if args.fix_lane_file:
        try:
            with open(args.fix_lane_file) as f:
                lane_payload = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            lane_payload = {"readable": False,
                            "detail": f"cannot read the fix-lane record: {e}"}
        fix_lane = read_lane(lane_payload)
        # DRE-9773: a run GitHub will never start is passed over, and the
        # log says so — on stderr, so it reaches the run log on the first
        # read and every recheck while the decision file stays as it was.
        for run_id, age in fix_lane.passed_over:
            print(passed_over_line(run_id, age), file=sys.stderr)

    # DRE-4103: an unreadable stack file is NOT an empty stack — it reads as
    # the fail-closed record and condition S holds on it. The branch's
    # commits came from the compare payload read above, so the gate and the
    # gatherer judge "carried" over the very same record.
    stack = None
    if args.stack_file:
        try:
            with open(args.stack_file) as f:
                stack_payload = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            stack_payload = {"readable": False,
                             "detail": f"cannot read the stack record: {e}"}
        stack = stacked_prs.read_stack(stack_payload)

    # DRE-4341: an unreadable owners file is UNKNOWN, never a hold — the gate
    # merges as it did before condition O, so a refusal stays loud.
    owners = None
    if args.owners_file:
        try:
            with open(args.owners_file) as f:
                owners = code_owner_hold.read_owners(json.load(f), args.pr_author)
        except (OSError, json.JSONDecodeError) as e:
            owners = code_owner_hold.unknown(f"cannot read the owners record: {e}")

    # DRE-5511: a body nobody could read is no body — condition W is off and
    # the note says so. A blip never holds a pull request on a fact unread.
    pr_body, body_note = None, None
    if args.pr_body_file:
        try:
            with open(args.pr_body_file) as f:
                pr_body = f.read() or None
        except (OSError, UnicodeDecodeError) as e:
            body_note = (f"cannot read the pull request body ({e}) — the "
                         "What's new: condition is off (DRE-5511)")

    # DRE-6141: an unreadable proof record file is NOT "no record" — on a
    # proof-record branch condition P holds on it; elsewhere it is not read.
    proof = None
    if args.proof_record_file:
        try:
            with open(args.proof_record_file, encoding="utf-8") as f:
                proof = json.load(f)
        except (OSError, ValueError) as e:
            proof = {"applies": True, "text": None,
                     "detail": f"cannot read the proof record file: {e}"}

    # DRE-7165: the Verifier's own rule at the current head, over the compare
    # record read above and the card snapshot — only when one was passed.
    verifier_scope = None
    if args.card_snapshot_file is not None:
        verifier_scope = read_verifier_scope(
            payload, (args.card or "").strip(), args.card_snapshot_file)

    decision = decide(
        args.head_sha, args.qa_login, check_runs, comments, review_suites,
        compare_status, args.head_branch, args.pr_author, pr_commits,
        head_content_id, args.merge_state, is_draft, fix_lane, args.pr_number,
        unfinished, stack, branch_commits, owners=owners,
        pr_body=pr_body, pr_created_at=args.pr_created_at or None,
        proof=proof, workflow_runs=workflow_runs,
        verifier_scope=verifier_scope,
        base_ref=args.base_ref, default_branch=args.default_branch,
        pr_files=pr_files,
        stage=args.stage, stage_change=args.stage_change,
        stage_decision=args.stage_decision,
        stage_decision_reason=args.stage_decision_reason,
        stage_unread=args.stage_unread,
        comments_unread=args.comments_unread,
        main=args.main, main_sha=args.main_sha, main_check=args.main_check,
        owner_answer=args.owner_answer,
        owner_answer_reason=args.owner_answer_reason,
    )
    if body_note:
        decision.notes.append(body_note)
    for note in decision.notes:
        print(f"note={note}")
    print(f"decision={decision.action}")
    print(f"reason={decision.reason}")
    # DRE-2340: only when a verdict was honoured across a head change. The
    # workflow turns these two lines into the PR comment that explains it —
    # nobody reads diffs here, so the audit trail has to explain itself.
    if decision.carried:
        print(f"carried={','.join(decision.carried)}")
        print(f"carried_content_id={decision.content_id}")
    # DRE-4103: only on a stack hold. The workflow names these pull requests
    # in the note it posts on the PR; the reason= line says why each blocks.
    if decision.stacked_on:
        print(f"stacked_on={', '.join(f'#{n}' for n in decision.stacked_on)}")
        # DRE-10779: the note's marker, which the workflow posts it under.
        if decision.stack_mark:
            print(f"stack_mark={decision.stack_mark}")
    # DRE-4341: whenever an owners record was passed — the workflow releases
    # a card the gate parked when this reads `met` — and, on a code-owner
    # hold, whose review is missing, for the note the workflow posts.
    if decision.code_owner_review is not None:
        print(f"code_owner_review={decision.code_owner_review}")
    if decision.owner_hold:
        print("owner_hold=" + json.dumps(
            [{"owners": list(o), "folders": list(f)} for o, f in decision.owner_hold]
        ))
    # DRE-7165: only on the stale-verifier hold decided with no card snapshot.
    # The workflow reads the card once and runs the decision again with it.
    if decision.ask_verifier_scope:
        print("verifier_scope=ask")
    # DRE-10719: only on a stop at condition 2, or (DRE-10733) a merge that
    # is not a repair's, decided with no --stage.
    # The workflow reads the stage once and runs the decision again with it.
    if decision.ask_stage:
        print("stage=ask")
    # DRE-10719: only on a prelaunch merge with no critic APPROVE bound to
    # the head — the workflow's after-merge note and follow-up filer.
    if decision.skipped_review:
        print("skipped_review=true")
    # DRE-13710: the workflow asks owner_answer_gate.py and decides again.
    if decision.ask_owner_answer:
        print("owner_answer=ask")
    return 0


if __name__ == "__main__":
    sys.exit(main())
