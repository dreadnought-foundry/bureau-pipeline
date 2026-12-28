#!/usr/bin/env bash
set -e
#
# qa-review.yml's `Post verdict or neutral status` step, which runs it as
# `bash "$PIPELINE_DIR/scripts/post_verdict.sh"`. The shell moved here from
# the workflow's `run:` block unchanged (DRE-5384, by `scripts/step_shell.py
# move`), so it runs as the block ran: `set -e` alone, no pipefail.
#
# What this script does
# ─────────────────────
#
# It posts the critic's result on the pull request as one comment, and the
# same text on the card. Exactly one comment is composed, by the first of
# these that applies:
#
#   1. Oversized — the pull request was too big to review, so no review was
#      attempted. The comment is OVERSIZE_MESSAGE, verbatim.
#   2. Checkout missing — the pipeline checkout's gate script cannot be
#      read, so nothing the gates wrote can be trusted. The comment says
#      that, and blames no credential, install or model.
#   3. A real verdict — the critic's own verdict, its first line bound to
#      the head it reviewed (the verdict line, below), with a footer saying
#      which edit of the description the review read.
#   4. Install failed — Claude Code was never installed, so the critic
#      never started.
#   5. Evidence hold — the critic finished but blocked on a claim about a
#      run it did not carry. The comment is the hold message the evidence
#      gate wrote to /tmp/qa-evidence-hold.md, and its last line is the hold
#      line (below).
#   6. Out of turns — an attempt hit its turn ceiling. The comment says
#      what the attempts spent and asks for a split.
#   7. Finished without a verdict — an attempt ended cleanly and left
#      nothing readable. The comment names its turns, its cost and the
#      cause the gate found, the retry's cause winning when both have one.
#   8. Stopped mid-review — an attempt left no execution record yet ran
#      past 60 seconds. The comment names the runner, its class and both
#      running times, and says the machine ran out of memory only when the
#      back-off sleep was itself ended early.
#   9. Crashed, wall read — an attempt left a crash record. The comment
#      names the wall death_cause.py read off it: a rate limit that clears
#      by itself, the account's usage limit and its reset, or a refused
#      credential, which alone keeps the stale-credential wording. When it
#      read none, the comment says the cause could not be read and what was.
#      A review whose Claude token was renewed while it ran (DRE-9865) is
#      told that instead, and that a re-run is the remedy, with what each
#      attempt did and a class line of its own that the outage alert reads.
#  10. Crashed — nothing above explains it, and no attempt left a record.
#      The critic could not run, and whatever the attempts spent is appended.
#
# Every comment but 3 is a neutral status. It carries "QA Critic", so the
# merge gate reads it as the latest word and it supersedes a stale APPROVE,
# and it carries no "VERDICT:" line, so the merge is held and the fix agent
# is not woken for findings nobody made. When REFUTED is true a footer under
# any of the ten says why this head carries two verdicts.
#
# The hold line. On branch 5 alone, after every other footer, the comment
# ends with held_verdict.py's one line naming the head the review read and
# the run and attempt that held it:
#
#   🧷 evidence-hold @<reviewed-sha> · run <run id> attempt <attempt>
#
# The sweep reads it to tell a held verdict from a crashed review, and the
# next review of the same head reads it to learn why the last one was held.
# Both read only the last line, because the hold quotes the held review.
#
# The name guard. When NAME_GUARD_LIVE is `true`, the composed comment goes
# through name_redact.py's one redaction seam (`redact --in-place`), which
# replaces each form of a person's name with its role, and then its guard
# (`guard --text-file`). The verdict line is untouched: a sha and a content
# id are never a form. When the guard refuses — a form remains, or the
# roster is unreadable — the composed text is not posted: it is replaced by
# a neutral status opening `🔎 QA Critic — held at the name guard`, carrying
# the guard's own `name-guard:` line (a file, line and kind, or the roster's
# reason — never a name) and no "VERDICT:" line, and the formal review is
# left alone. The card's copy is built from the same file, after the seam.
# A held comment also writes `held=true` to the step's outputs, which the
# "Publish review check" step hands to publish_review_check.py, so the
# head's check fails closed instead of reporting the composed verdict. A result
# that could be shown nowhere (DRE-13906) writes `held_by=card` beside it.
#
# The comment is posted with `gh pr comment`, tried four times, because the
# merge gate reads it. When the pull request has a card, the same text plus
# a last line naming the selected model goes to the card through
# linear_ops.py, best-effort. On a real APPROVE, sync_review_state.py
# dismisses a stale "Changes requested" review and submits an approving
# one, best-effort. This script never fails the job on purpose: the job's
# `Fail if critic never really ran` step does that, after the comment is up.
#
# The verdict line. On a real verdict the comment's first line is
#
#   🔎 QA Critic — VERDICT: <X>[ cause:<tag>[ serious:<yes|no>]] @<reviewed-sha>[ content:<id>]
#
# `head -1` of this comment is what merge_gate's `VERDICT:` match,
# verdict_content.py's end-anchored `content:` read and the cause tag's
# readers all parse, so nothing is ever appended to it. `cause:` comes on a
# REQUEST_CHANGES line from the critic's own first line, and sits before the
# sha. `content:` is there when the reviewed commit's three-dot diff could be
# hashed, and stays last. Every footer goes below the body. `serious:` stays
# only in a prelaunch repo, on an ordinary agent/ branch: serious_word.py takes
# it off the verdict file anywhere else, before the line is composed
# (DRE-13702). A word that was posted is written to the step's outputs as
# `serious=<word>` for publish_review_check.py.
#
# Inputs. Every one arrives in the environment and is read as data: an env
# var expands to its value and is never re-parsed, so a value holding
# `$(...)` or a backtick inside a double-quoted string cannot run. Nothing
# here is a GitHub expression, and nothing may become one: a block holding
# one is compiled into one expression with a 21,000-character ceiling, and
# DRE-3484 moved the last one into the step's env.
#
#   GH_TOKEN          the App token `gh` posts and reads with
#   LINEAR_API_KEY    for the card's copy
#   PR                the pull request number
#   CARD              the card the pull request is for; empty when none
#   REPO              owner/name, for sync_review_state.py
#   REVIEWED_SHA      the head the review looked at, taken at its start
#   CONTENT_ID        the hash of that head's three-dot diff; may be empty
#   REAL              `true` when either gate saw a real verdict
#   A1_OUTCOME, A2_OUTCOME
#                     how each attempt ended: ok, turn_exhaustion, crash,
#                     completed_no_verdict or unknown; empty if it never ran
#   A1_TURNS, A2_TURNS, A1_COST, A2_COST
#                     turns and dollars, bare numbers, for an attempt that
#                     left an execution record
#   A1_CAUSE_TEXT, A2_CAUSE_TEXT
#                     a fixed sentence naming why the verdict file was
#                     unusable — never a byte of that file
#   A1_WALL, A2_WALL  which wall a crashed attempt hit, death_cause.py's
#                     word: throttled, capped or revoked; empty when it
#                     read none or the attempt did not crash
#   A1_WALL_RESET, A2_WALL_RESET
#                     when a capped attempt's limit resets, as the record
#                     states it (`YYYY-MM-DD HH:MM UTC`); empty otherwise
#   A1_ROTATION, A2_ROTATION
#                     `true` when credential_rotation.py read a crashed
#                     attempt as a token revoked under the run; empty
#                     otherwise. With A1_TURNS/A2_TURNS it decides the
#                     renewed-mid-review class, through
#                     check_critic_result.py --renewed-mid-review
#   A1_API_STATUS, A2_API_STATUS
#                     the three-digit API error status a crashed attempt's
#                     record carried; empty when it carried none
#   A1_EVIDENCE, A2_EVIDENCE
#                     `ok` or `defective`: did a finished verdict carry the
#                     evidence for the runs it asserts. The hold MESSAGE
#                     quotes the critic, so it arrives as a file, never here
#   BODY_READ_AT      when the review read the pull request's description
#   MODEL_ID          the model the critic ran on
#   MODEL_WHY         the one-line reason that model was selected
#   STRATEGY          `oversized` for a pull request too big to review
#   OVERSIZE_MESSAGE  the size message pr_size_strategy.py composed
#   REFUTED           `true` when this review read a refutation of its own
#                     previous finding on the same commit
#   INSTALL_FAILED    `true` when the shared Claude Code install failed
#   A1_ELAPSED, A2_ELAPSED
#                     each attempt's running time in bare seconds; empty
#                     when not measured
#   BACKOFF_OUTCOME   the back-off sleep's outcome; `failure` means the
#                     machine was ending new processes
#   PRIVATE_CASE      what `private_fix.py settle` said of this pull request;
#                     empty when it could not say; not set by a workflow from
#                     before the rule, which posts as it always did
#   RUN_URL           this run, named in a private fix's comment
#   NAME_GUARD_LIVE   `true` turns the name guard on; anything else is off
#   OWNER             the GitHub organization whose roster the guard reads;
#                     when empty, the owner half of REPO
#
# From the runner: PIPELINE_DIR (the pipeline checkout, outside the working
# tree), GITHUB_REPOSITORY (for the description's last-edit time),
# RUNNER_NAME (shown as data, its control characters and backticks dropped),
# and GITHUB_RUN_ID and GITHUB_RUN_ATTEMPT (named on the hold line; digits
# only, or left out).
# Files: it reads /tmp/qa-verdict.md and /tmp/qa-evidence-hold.md, and
# writes /tmp/qa-comment.md and /tmp/qa-linear.md.
#
# Incident history
# ────────────────
#
# One note per card, oldest first, each dated by when it reached
# qa-review.yml. Where a later card changed an earlier rule, the note states
# the rule as it holds now, once, and names the cards that got it there.
#
# 2026-06-13 · DRE-1330 (with DRE-1332). A critic that crashed on both
#   attempts used to post REQUEST_CHANGES, and that false rejection churned
#   good pull requests (#1441, #1442) into the fix loop. A crash posts a
#   neutral status instead, and the job goes red after it.
#
# 2026-06-24 · DRE-1874. When the critic flipped from REQUEST_CHANGES to
#   APPROVE it only posted a comment, and the stale formal review kept
#   reviewDecision at CHANGES_REQUESTED: nothing, not even --admin, could
#   merge until a person dismissed it. A real APPROVE now brings the formal
#   review into line, idempotently.
#
# 2026-07-09 · DRE-1990, then DRE-2340 (2026-08-10) and DRE-2489
#   (2026-08-18) — the verdict line. DRE-1990 bound a verdict to the commit
#   it reviewed, so a push after an APPROVE demotes it to no verdict; a line
#   with no `@sha`, as every verdict before it was, counts as none. DRE-2340
#   added the content id, so a base merge that changes the head but nothing
#   the pull request contributes keeps the verdict. DRE-2489 added the cause
#   tag, placed before the sha where merge_gate's match has already stopped.
#   The line as it holds now is under "The verdict line" above, and
#   tests/test_verdict_cause_tag.py pins every parser against both formats.
#
# 2026-08-09 · DRE-2317. The card's copy names the selected model, so
#   quality per model can be queried after run logs expire at about 90 days.
#   A line on the copy, not a separate heartbeat: the critic runs on every
#   push, and one more comment each time would add hundreds per repo.
#
# 2026-08-15 · DRE-2465, then DRE-2924 (2026-09-06), DRE-3304 (2026-09-07),
#   DRE-3414 with DRE-3416 (2026-09-14) and DRE-4885 (2026-09-28) — the
#   crash wording. Under DRE-1330 every attempt that left no verdict got the
#   comment blaming a startup or auth failure. Each of these cards found it
#   naming the wrong cause and gave that case its own branch:
#   - DRE-2465: portico PR #297 got it four times over four completed runs
#     (117 turns, about $12.40), and an operator rotated a healthy token
#     twice. A run that finished is branch 7, and an oversized pull request
#     gets its own message, branch 1.
#   - DRE-2924: portico PR #364's critic ran out of turns after 62 turns and
#     about $2.56 and was told it had crashed, which cost three days across
#     two repos. Turn exhaustion is branch 6, ahead of branch 7 because its
#     remedy is the one that acts. Every failing branch states what the
#     attempts spent: a real stale-credential death is instant, one turn and
#     $0, so anything more contradicts the crash wording out loud.
#   - DRE-3304: branch 7 names what was found in the verdict's place rather
#     than pointing at a log; the runner and the verdict file are gone by
#     the time anyone reads it.
#   - DRE-3414: a failed install skipped both attempts and fell into the
#     crash wording, sending an operator after a credential the critic never
#     reached — what the fleet's last install outage, DRE-3416, cost. It is
#     branch 4, right after a real verdict, so no verdict is swallowed and
#     no other failure wording claims the run first.
#   - DRE-4885: portico #717's first attempt reviewed for 1,238 seconds
#     before a light runner ran out of memory, and was told it had crashed.
#     Branch 8 tells a stopped attempt from one that never started by its
#     running time, and comes after every branch that reads an execution
#     record. Its first line is branch 10's byte for byte, because it is the
#     neutral marker medic_classify.CRITIC_NEUTRAL_MARKER and the merge gate
#     match on.
#   What holds now: the crash wording is branch 10, the last resort, and it
#   carries the attempts' numbers so a reader can see when it is wrong.
#   DRE-6701 (2026-10-10) took the crash records out from under it, below.
#
# 2026-09-04 · DRE-3005. A critic blocked two correct pull requests
#   overnight (agent-bureau #2247 among them) on claims about what a command
#   did, without carrying the run, and neither claim reproduced. Such a
#   verdict is held as branch 5 and does not post as REQUEST_CHANGES, which
#   would spend a fix attempt and an operator decision on a finding nobody
#   proved (the #1441/#1442 class). Rule 3 of the same card is the
#   description footer on branch 3. It reads `lastEditedAt`, which moves only
#   when the body or title is edited — `updatedAt` moves on any activity and
#   would flag every commented pull request — and an empty edit time is
#   rendered as no claim, never as freshness.
#
# 2026-09-04 · DRE-3084. A review that read a refutation of its own previous
#   finding on the same commit adds a footer saying so, on every branch,
#   since two verdicts on one head otherwise look like a bug to whoever
#   reads the thread next.
#
# 2026-09-17 · DRE-3226. On bureau-pipeline PR #279 the critic's own
#   experiment deleted the pipeline checkout out of the working tree; the
#   gates ran nothing, and this step blamed a startup failure on a reviewer
#   that had reviewed. The checkout moved outside the working tree, so every
#   pipeline script this file calls is addressed as "$PIPELINE_DIR"/scripts/
#   rather than through the old in-tree copy (DRE-4158 did the same for the
#   critic's context), and branch 2 says what was found when the gate's own
#   script is missing. What holds now: since DRE-5384 this file lives in that
#   checkout too, so branch 2 can speak only when the checkout is partly
#   there. If it is gone entirely the step fails before this file starts,
#   nothing is posted, and `Fail if critic never really ran` turns the job
#   red.
#
# 2026-10-10 · DRE-6701. Agent-bureau PR #3363's reviewer died on a rate
#   limit (run 37713749781) and the crash wording told the pull request
#   its one-turn, $0 run "IS the stale-credential signature"; the retry
#   reviewed eleven minutes later. 21 notices carried that sentence in
#   the ten days before. The gate now hands on death_cause.py's answer for
#   each crashed attempt (DRE-4129), and branch 9 words the notice by it,
#   the retry's answer winning when both have one. Only `revoked` keeps the
#   stale-credential wording and its pointer to DRE-2924; a crash no wall
#   explains says the cause could not be read and names no credential. The
#   job's red line says the same word. Branch 9 sits after branch 8, so an
#   attempt stopped mid-review is still told it was stopped.
#
# 2026-12-08 · DRE-9865. Two reviews on 2026-12-07 — DeltaSolv #57 (run
#   47993838531) and bureau-pipeline #1643 — were cut off because the
#   console renewed the Claude token chain under them. DeltaSolv's attempt 1
#   had written a verdict the evidence gate held, after 60 turns; attempt 2
#   was cut off after 56 turns on a revoked token. The notice said the
#   reviewer "crashed twice (startup/auth failure, no inference)" and that a
#   new credential was the only remedy, and the outage alert counted both.
#   A run in the renewed-mid-review class — a token credential_rotation.py
#   reads as revoked under the run, proven to have worked by an attempt of
#   more than one turn — now says the sign-in was renewed and a re-run is
#   the remedy, describes each attempt as what it did, and ends with
#   reviewer_down.RENEWED_MID_REVIEW_LINE on a line of its own, so the
#   alert does not count it. The first line is unchanged. A token that fails
#   both attempts on their first call keeps the stale-credential wording.
#
# 2026-11-05 · DRE-9230. Portico #1107's review was held by the evidence
#   gate twice in run 42016908858, and the sweep logged both as a crashed
#   review and re-ran the same review blind between them: nothing in the
#   hold said which head it held, and nothing told the next review why. A
#   hold now ends with the hold line above.
#
# 2026-10-27 · DRE-8170. On 2026-10-20 the critic's approval on
#   bureau-pipeline #985 quoted the `grep` it had run, and that command
#   carried a person's surname. Every composed comment now goes through the
#   redaction seam and the name guard DRE-8166 built before it posts, under
#   "The name guard" above; a comment the guard refuses is held.
#
# 2026-12-26 · DRE-13620. A private fix keeps its reason in chat, and this
#   comment is public. So on a private fix it holds the verdict and one fixed
#   sentence, and so it does when that can't be told.
# Is the pipeline checkout still there? It decides branch 2 (DRE-3226).
if [ -n "${PIPELINE_DIR:-}" ] \
   && [ -r "${PIPELINE_DIR}/scripts/check_critic_result.py" ]; then
  PIPELINE_OK=true
else
  PIPELINE_OK=false
  echo "::warning::the pipeline checkout at '${PIPELINE_DIR:-<unset>}' is gone — posting a neutral status instead of a verdict"
fi
if [ "${STRATEGY:-}" = "oversized" ]; then
  # Branch 1, oversized: no review was attempted.
  printf '%s\n' "${OVERSIZE_MESSAGE:-}" > /tmp/qa-comment.md
elif [ "$PIPELINE_OK" != "true" ]; then
  # Branch 2, checkout missing: blame no credential, install or model.
  printf '%s\n\n%s\n' \
    "🔎 QA Critic could not post a verdict — the pipeline checkout was missing, this is NOT a code rejection." \
    "The review workflow's own checkout of the pipeline was gone by the time the verdict was composed, so the step that reads the reviewer's output could not run and there is nothing to post. This is NOT an authentication, install or model failure — no credential needs rotating on the strength of this message — and it says nothing at all about the code in this pull request. The checkout lives outside this pull request's working tree (DRE-3226), so a command run inside the repository can no longer reach it; the job log names the path it looked for. Merge is held until a critic actually reviews this PR; this is not a request for changes." \
    > /tmp/qa-comment.md
else
# RAN: set only for an attempt that finished cleanly with no verdict.
RAN=""
EVIDENCE_HOLD=""
if [ "${A1_OUTCOME:-}" = "completed_no_verdict" ]; then
  RAN="the first attempt ran ${A1_TURNS:-?} turns and billed about \$${A1_COST:-?}"
fi
if [ "${A2_OUTCOME:-}" = "completed_no_verdict" ]; then
  if [ -n "$RAN" ]; then
    RAN="$RAN, the retry ${A2_TURNS:-?} turns and about \$${A2_COST:-?}"
  else
    RAN="the retry ran ${A2_TURNS:-?} turns and billed about \$${A2_COST:-?}"
  fi
fi
# SPENT: what the attempts billed, stated on every failing branch.
SPENT=""
if [ -n "${A1_TURNS:-}" ]; then
  SPENT="the first attempt ran ${A1_TURNS} turns and billed about \$${A1_COST:-?}"
fi
if [ -n "${A2_TURNS:-}" ]; then
  if [ -n "$SPENT" ]; then
    SPENT="$SPENT, the retry ${A2_TURNS} turns and about \$${A2_COST:-?}"
  else
    SPENT="the retry ran ${A2_TURNS} turns and billed about \$${A2_COST:-?}"
  fi
fi
# An attempt with no execution record that ran past 60s was stopped.
A1_SECS=""; A2_SECS=""
case "${A1_ELAPSED:-}" in ''|*[!0-9]*) ;; *) A1_SECS=$((10#$A1_ELAPSED)) ;; esac
case "${A2_ELAPSED:-}" in ''|*[!0-9]*) ;; *) A2_SECS=$((10#$A2_ELAPSED)) ;; esac
A1_STOPPED=""; A2_STOPPED=""
if [ "${A1_OUTCOME:-}" = "unknown" ] && [ -n "$A1_SECS" ] && [ "$A1_SECS" -gt 60 ]; then
  A1_STOPPED=true
fi
if [ "${A2_OUTCOME:-}" = "unknown" ] && [ -n "$A2_SECS" ] && [ "$A2_SECS" -gt 60 ]; then
  A2_STOPPED=true
fi
if [ "$REAL" = "true" ]; then
  # Branch 3, a real verdict, bound to its head (the verdict line).
  SERIOUS=$(python3 "$PIPELINE_DIR"/scripts/serious_word.py settle \
    --repo "$REPO" --pr "$PR" --verdict-file /tmp/qa-verdict.md | awk -F= '/^serious=/ { print $2 }') || SERIOUS=""
  # No word confirmed, the script not starting included: none is posted.
  if [ -z "$SERIOUS" ] && grep -qE '^[[:blank:]]*VERDICT:.*serious:' /tmp/qa-verdict.md; then
    sed -E '/^[[:blank:]]*VERDICT:/s/[[:blank:]]*serious:[^[:space:]]*//g' /tmp/qa-verdict.md > /tmp/qa-verdict.bare \
      && cat /tmp/qa-verdict.bare > /tmp/qa-verdict.md
  fi
  { echo "🔎 QA Critic — $(head -1 /tmp/qa-verdict.md) @${REVIEWED_SHA}${CONTENT_ID:+ content:$CONTENT_ID}"; echo; tail -n +2 /tmp/qa-verdict.md; } > /tmp/qa-comment.md
  # The description footer, below the body, never on the parsed line.
  BODY_EDITED=$(gh api graphql -f query='query($owner:String!,$name:String!,$pr:Int!){repository(owner:$owner,name:$name){pullRequest(number:$pr){lastEditedAt}}}' \
    -F owner="${GITHUB_REPOSITORY%%/*}" -F name="${GITHUB_REPOSITORY#*/}" -F pr="$PR" \
    --jq '.data.repository.pullRequest.lastEditedAt // ""' 2>/dev/null || true)
  FOOTER=$(python3 "$PIPELINE_DIR"/scripts/verdict_evidence.py snapshot \
    --reviewed-at "${BODY_READ_AT:-}" --edited-at "${BODY_EDITED:-}" || true)
  if [ -n "$FOOTER" ]; then
    printf '\n%s\n' "$FOOTER" >> /tmp/qa-comment.md
  fi
elif [ "${INSTALL_FAILED:-}" = "true" ]; then
  # Branch 4, install failed: the critic never started.
  printf '%s\n\n%s\n' \
    "🔎 QA Critic could not run — the Claude Code install failed, this is NOT a code rejection." \
    "The shared install step could not produce a Claude Code binary that runs, so the adversarial reviewer never started and no findings were produced. This is an install failure: it is not an authentication failure and not a model failure, so no credential needs rotating and no model is degraded on the strength of this message — the install step's own error on this run names what it tried. Merge is held until a critic actually reviews this PR; this is not a request for changes." \
    > /tmp/qa-comment.md
elif [ "${A2_EVIDENCE:-${A1_EVIDENCE:-}}" = "defective" ] && [ -s /tmp/qa-evidence-hold.md ]; then
  # Branch 5, evidence hold: the message arrives as a file, never env.
  cp /tmp/qa-evidence-hold.md /tmp/qa-comment.md
  EVIDENCE_HOLD=true
elif [ "${A1_OUTCOME:-}" = "turn_exhaustion" ] || [ "${A2_OUTCOME:-}" = "turn_exhaustion" ]; then
  # Branch 6, out of turns. Not medic's infra-error marker: no infra failed.
  printf '%s\n\n%s\n' \
    "🔎 QA Critic ran out of turns before it could finish — re-review needed, this is NOT a code rejection." \
    "The adversarial reviewer hit its turn ceiling mid-review and stopped, so there is no verdict to post — ${SPENT:-no turn count was recorded}. This is NOT an authentication or startup failure: it authenticated, did real work, and was billed for it, so no credential needs rotating on the strength of this message. A retry hits the same wall, because the budget it exhausted is the same one — the fix is a smaller change: split this pull request into independently reviewable parts, and each part gets a full review. Merge is held until a critic actually reviews this PR; this is not a request for changes." \
    > /tmp/qa-comment.md
elif [ -n "$RAN" ]; then
  # Branch 7, finished without a verdict; the retry's cause wins.
  WHY="${A2_CAUSE_TEXT:-${A1_CAUSE_TEXT:-}}"
  printf '%s\n\n%s\n' \
    "🔎 QA Critic ran but produced no verdict — re-review needed, this is NOT a code rejection." \
    "The adversarial reviewer completed its run and then left no verdict we could read — $RAN.${WHY:+ What was found in its place: $WHY.} This is NOT an authentication or startup failure: it authenticated, did real work, and was billed for it, so no credential needs rotating on the strength of this message. Merge is held until a critic actually reviews this PR; this is not a request for changes." \
    > /tmp/qa-comment.md
elif [ -n "$A1_STOPPED$A2_STOPPED" ]; then
  # Branch 8, stopped mid-review. Line 1 is branch 10's, byte for byte.
  _took() {
    if [ "$1" -eq 1 ]; then printf '1 second'
    elif [ "$1" -lt 120 ]; then printf '%s seconds' "$1"
    else printf '%s minutes (%s seconds)' "$(( $1 / 60 ))" "$1"
    fi
  }
  if [ -n "$A1_STOPPED" ]; then
    TOOK="the first attempt was stopped after $(_took "$A1_SECS")"
  elif [ -n "$A1_SECS" ]; then
    TOOK="the first attempt ended after $(_took "$A1_SECS")"
  else
    TOOK="the first attempt's running time was not recorded"
  fi
  if [ -n "$A2_STOPPED" ]; then
    TOOK="$TOOK; the retry was stopped after $(_took "$A2_SECS") on the same machine"
  elif [ -n "$A2_SECS" ]; then
    TOOK="$TOOK; the retry ended after $(_took "$A2_SECS") on the same machine"
  else
    TOOK="$TOOK; the retry's running time was not recorded"
  fi
  RUNNER_SHOWN=$(printf '%s' "${RUNNER_NAME:-}" | tr -d '\000-\037`')
  RUNNER_CLASS=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import out_of_memory; print(out_of_memory.runner_class(sys.argv[2]))' \
    "$PIPELINE_DIR/scripts" "$RUNNER_SHOWN" 2>/dev/null || true)
  WHERE="runner \`${RUNNER_SHOWN:-unnamed}\` (class \`${RUNNER_CLASS:-unknown}\`)"
  if [ "${BACKOFF_OUTCOME:-}" = "failure" ]; then
    WHY="The adversarial reviewer was stopped mid-review because the machine ran out of memory. It was reviewing on $WHERE: $TOOK. The 120-second wait before the retry was itself ended early, which a sleep never does on its own, so the machine was killing new processes."
  else
    WHY="The adversarial reviewer was stopped mid-review, cause unknown. It was reviewing on $WHERE: $TOOK. An attempt that runs for more than a minute has started and was working when it stopped."
  fi
  printf '%s\n\n%s\n' \
    "🔎 QA Critic could not run (infra error) — re-review needed, this is NOT a code rejection." \
    "$WHY No verdict was produced and nothing was rejected. This was NOT an authentication or startup failure, so no credential needs rotating on the strength of this message.${SPENT:+ What the execution records report: $SPENT.} Merge is held until a critic actually reviews this PR; this is not a request for changes." \
    > /tmp/qa-comment.md
elif [ "${A1_OUTCOME:-}" = "crash" ] || [ "${A2_OUTCOME:-}" = "crash" ]; then
  # Branch 9, crashed: worded by the wall death_cause.py read (DRE-6701).
  # The retry's answer wins, as WHY's does on branch 7. Line 1 is branch
  # 10's, byte for byte: the medic and the merge gate match on it.
  if [ -n "${A2_WALL:-}" ]; then
    WALL="$A2_WALL"; RESET="${A2_WALL_RESET:-}"
  else
    WALL="${A1_WALL:-}"; RESET="${A1_WALL_RESET:-}"
  fi
  # DRE-9865: a token renewed mid-review is asked of the one class test,
  # which the red-line step asks too, and it wins over every wall.
  RENEWED=""
  if python3 "$PIPELINE_DIR"/scripts/check_critic_result.py --renewed-mid-review \
       "${A1_ROTATION:-}" "${A1_TURNS:-}" "${A2_ROTATION:-}" "${A2_TURNS:-}"; then
    RENEWED=true
  fi
  # One attempt, described as what it did (check_critic_result.attempt_clause,
  # which the red line prints too).
  _did() {
    [ -n "$2" ] || return 0
    python3 "$PIPELINE_DIR"/scripts/check_critic_result.py --attempt-clause "$@" || true
  }
  if [ -n "$RENEWED" ]; then WALL=renewed; fi
  case "$WALL" in
    renewed)
      DID=$(_did "the first attempt" "${A1_OUTCOME:-}" "${A1_TURNS:-}" "${A1_EVIDENCE:-}" "${A1_ROTATION:-}")
      DID2=$(_did "the retry" "${A2_OUTCOME:-}" "${A2_TURNS:-}" "${A2_EVIDENCE:-}" "${A2_ROTATION:-}")
      if [ -n "$DID2" ]; then DID="${DID:+$DID; }$DID2"; fi
      WHY="The review's Claude sign-in was renewed while it ran: the console renews the token chain and revokes the token before it, and this review was still using that token. Nothing is wrong with the reviewer or the credential, and a re-run on the renewed sign-in is the remedy. What each attempt did: $DID." ;;
    throttled)
      WHY="The adversarial reviewer hit a rate limit before it could review — death_cause.py read the execution records as \`throttled\`. A rate limit clears by itself, usually within minutes, and the review will be retried. No credential action is needed on the strength of this message.${SPENT:+ What the execution records report: $SPENT.}" ;;
    capped)
      if [ -n "$RESET" ]; then
        WHEN="The limit resets at $RESET, and a retry before then meets the same wall."
      else
        WHEN="The record does not say when it resets."
      fi
      WHY="The adversarial reviewer hit the account's usage limit before it could review — death_cause.py read the execution records as \`capped\`. $WHEN No other model on the same account gets past it, and no credential action is needed on the strength of this message.${SPENT:+ What the execution records report: $SPENT.}" ;;
    revoked)
      WHY="The adversarial reviewer crashed twice (startup/auth failure, no inference): the credential was refused — death_cause.py read the execution records as \`revoked\`. That is the stale-credential signature, nothing resets it, and a new credential is the only remedy (DRE-2924).${SPENT:+ What the execution records report for those attempts: $SPENT — an instant, one-turn, \$0 run IS the stale-credential signature, and anything more than that means the reviewer did real work and this notice is naming the wrong cause.}" ;;
    *)
      # No wall read: say so, say what was read, and guess nothing.
      _read() {
        [ -n "$2" ] || return 0
        if [ "$2" = "unknown" ]; then
          printf '%s left no execution record' "$1"
          return 0
        fi
        printf '%s ran %s turns and billed about $%s' "$1" "${3:-?}" "${4:-?}"
        if [ -n "$5" ]; then
          printf ', API error status %s' "$5"
        else
          printf ', no API error status'
        fi
      }
      READ=$(_read "the first attempt" "${A1_OUTCOME:-}" "${A1_TURNS:-}" "${A1_COST:-}" "${A1_API_STATUS:-}")
      READ2=$(_read "the retry" "${A2_OUTCOME:-}" "${A2_TURNS:-}" "${A2_COST:-}" "${A2_API_STATUS:-}")
      if [ -n "$READ2" ]; then READ="${READ:+$READ; }$READ2"; fi
      WHY="The adversarial reviewer stopped before it could review, and the cause could not be read: death_cause.py found no rate limit, usage limit or refusal in the execution records. What was read: $READ. This notice does not guess at a cause — the job log carries each attempt's own error lines." ;;
  esac
  printf '%s\n\n%s\n' \
    "🔎 QA Critic could not run (infra error) — re-review needed, this is NOT a code rejection." \
    "$WHY No findings were produced. Merge is held until a critic actually reviews this PR; this is not a request for changes." \
    > /tmp/qa-comment.md
  # The class line, on a line of its own: reviewer_down.RENEWED_MID_REVIEW_LINE,
  # byte for byte, so the outage alert does not count this review.
  if [ -n "$RENEWED" ]; then
    printf '\n%s\n' "review-ended: token-renewed-mid-review" >> /tmp/qa-comment.md
  fi
else
  # Branch 10, crashed with no record: the last resort.
  printf '%s\n\n%s\n' \
    "🔎 QA Critic could not run (infra error) — re-review needed, this is NOT a code rejection." \
    "The adversarial reviewer crashed twice (startup/auth failure, no inference). No findings were produced.${SPENT:+ What the execution records report for those attempts: $SPENT.} Merge is held until a critic actually reviews this PR; this is not a request for changes." \
    > /tmp/qa-comment.md
fi
fi
# The refutation footer, on every branch, below the parsed line.
if [ "${REFUTED:-}" = "true" ]; then
  printf '\n%s\n' "♻️ re-review after refutation — the fixing agent contested this reviewer's previous finding on this same commit with evidence, so the pipeline ordered one more look. Nothing was pushed between the two verdicts; this one is the answer." \
    >> /tmp/qa-comment.md
fi
# The hold line (DRE-9230), last on an evidence hold: the head this review
# read and the run and attempt that held it. The sweep and the next review
# read only the last line, so it goes after every other footer.
if [ -n "${EVIDENCE_HOLD:-}" ]; then
  if HOLD_LINE=$(python3 "$PIPELINE_DIR"/scripts/held_verdict.py footer \
       --sha "${REVIEWED_SHA:-}" --run "${GITHUB_RUN_ID:-}" --attempt "${GITHUB_RUN_ATTEMPT:-}"); then
    printf '\n%s\n' "$HOLD_LINE" >> /tmp/qa-comment.md
  fi
fi
# The name guard (DRE-8170), once the comment is composed and before
# anything posts it: the one redaction seam, then the guard. A comment the
# guard refuses is held — replaced by a neutral status that carries the
# guard's own line and never the composed text.
HELD=""
if [ "${NAME_GUARD_LIVE:-}" = "true" ]; then
  GUARD_OWNER="${OWNER:-${REPO%%/*}}"
  python3 "$PIPELINE_DIR"/scripts/name_redact.py redact --file /tmp/qa-comment.md --in-place --owner "$GUARD_OWNER" || true
  if GUARD_SAID=$(python3 "$PIPELINE_DIR"/scripts/name_redact.py guard --text-file /tmp/qa-comment.md --owner "$GUARD_OWNER"); then
    printf '%s\n' "$GUARD_SAID"
  else
    printf '%s\n' "$GUARD_SAID"
    HELD=true
    # /tmp/qa-verdict.md still holds the composed verdict; the publish step
    # reads this, so the head's review check fails closed rather than green.
    if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "held=true" >> "$GITHUB_OUTPUT"; fi
    GUARD_LINE=$(printf '%s\n' "$GUARD_SAID" | awk '/^name-guard:/ { printf "%s%s", sep, $0; sep = "; " }')
    echo "::warning::the critic's comment was held at the name guard — posting a neutral status instead"
    printf '%s\n\n%s\n' \
      "🔎 QA Critic — held at the name guard — the critic's comment was not posted, this is NOT a code rejection." \
      "The critic's comment on this head was composed and then held at the name guard before it was posted: after the redaction seam ran, the guard still refused the text, because a form of a person's name remained in it or the roster of names could not be read. The guard said: ${GUARD_LINE:-nothing — it printed no line}. The composed comment is posted nowhere, so no verdict stands on this head and no findings go to the fix agent. Merge is held until a critic's comment passes the guard; this is not a request for changes." \
      > /tmp/qa-comment.md
  fi
fi
# A private fix (DRE-13620): the comment keeps its verdict and one fixed
# sentence, and the script puts what was found on the card (DRE-13906). When the
# card doesn't take it, or can't be read, the comment holds no verdict and the check goes red. A
# status composed above without a reviewer's words stays whole. If the script
# can't say, nothing the reviewer wrote is posted. PRIVATE_CASE is not set by a workflow from before the rule.
PRIVATE=no
if [ -n "${PRIVATE_CASE+set}" ]; then
  WHOLE=--whole
  if [ -z "$HELD" ] && { [ "$REAL" = "true" ] || [ -n "${EVIDENCE_HOLD:-}" ]; }; then WHOLE=""; fi
  PRIVATE=$(python3 "${PIPELINE_DIR:-.}"/scripts/private_fix.py shorten --settled "$PRIVATE_CASE" \
    --repo "$REPO" --pr "$PR" --card "${CARD:-}" --file /tmp/qa-comment.md --run-url "${RUN_URL:-}" $WHOLE) \
    || PRIVATE=failed
  PRIVATE=${PRIVATE#private=}
  if [ "$PRIVATE" = failed ] && [ -z "$WHOLE" ]; then
    printf '%s\n\n%s\n' \
      "🔎 QA Critic could not run (infra error) — re-review needed, this is NOT a code rejection." \
      "The review ran, but the pipeline couldn't tell whether its findings may be shown here, so none are. Run the review again." \
      > /tmp/qa-comment.md
  fi
  # Nothing found can be shown, here or on the card: no verdict, and a red check. A
  # status without a reviewer's words is no such case.
  if [ -z "$WHOLE" ]; then case "$PRIVATE" in failed|card-unwritten|card-unread|pull-unread)
    HELD=true
    if [ -n "${GITHUB_OUTPUT:-}" ]; then printf 'held=true\nheld_by=card\n' >> "$GITHUB_OUTPUT"; fi ;;
  esac; fi
fi
# Tried four times: the merge gate reads this comment.
POSTED=""
for i in 1 2 3 4; do
  gh pr comment "$PR" --body-file /tmp/qa-comment.md && { POSTED=true; break; }
  echo "comment attempt $i failed; retrying in $((i*10))s"; sleep $((i*10))
done
# The word that was posted, for the review check (DRE-13702): never one from a
# comment that was held or did not go up.
if [ -n "${SERIOUS:-}" ] && [ -z "$HELD" ] && [ -n "$POSTED" ] && [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "serious=$SERIOUS" >> "$GITHUB_OUTPUT"
fi
# The card's copy names the model; the pull request's stays byte-identical.
if [ -n "$CARD" ] && [ "$PRIVATE" = no ]; then
  { cat /tmp/qa-comment.md
    printf '\n\n🧠 model: %s — %s\n' "$MODEL_ID" "$MODEL_WHY"
  } > /tmp/qa-linear.md
  python3 "$PIPELINE_DIR"/scripts/linear_ops.py comment "$CARD" --body-file=/tmp/qa-linear.md || true
fi

# On a real APPROVE, bring the formal review into line (DRE-1874).
# A comment held at the name guard posted no APPROVE, so nothing is synced.
if [ -z "$HELD" ] && [ "$REAL" = "true" ] && head -1 /tmp/qa-verdict.md | grep -q "VERDICT: APPROVE"; then
  python3 "$PIPELINE_DIR"/scripts/sync_review_state.py "$REPO" "$PR" || true
fi
