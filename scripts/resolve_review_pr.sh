#!/usr/bin/env bash
set -e
#
# qa-review.yml's `Resolve PR` step (id `pr`), which runs it as
# `bash "$PIPELINE_DIR/scripts/resolve_review_pr.sh"` — the `$PIPELINE_DIR`
# form, because that workflow moves its pipeline checkout out of the working
# tree (DRE-3226, DRE-4158). The shell moved here from the workflow's `run:`
# block unchanged (DRE-10717, by `scripts/step_shell.py move`) once DRE-10717's
# merged-review path took the block past the 8,000-character ceiling for a
# run block (DRE-3488), so it runs as the block ran: `set -e` alone, no
# pipefail. The block's four GitHub expressions became the two env inputs
# PR_NUMBER and REPO, in the same quoting.
#
# What this script does
# ─────────────────────
#
# It resolves what the critic is about to review, and writes it as the
# step's outputs: the pull request number, its card, the head commit the
# verdict binds, the moment the body read began, the content id of the
# compare, the size record for the review strategy, and — for a shadow
# replay (DRE-7193) or a pull request that has already merged (DRE-10717) —
# the diff on disk and the context block that tells the critic to read it.
#
PR=${PR_NUMBER}
if [ "$SHADOW" = "true" ]; then PR="$REPLAY_PR"; fi
echo "number=$PR" >> "$GITHUB_OUTPUT"
# The record is the job's ONE read (Stage 2 fix #21, PR_RECORD_FIELDS
# above): taken by Decide review on a pull_request run, here on a
# dispatch. A read that fails is not kept, so it is read again here,
# and fails this step loud exactly as `gh pr view` did.
BRANCH=$(python3 "$PIPELINE_DIR"/scripts/read_once.py pr "$PR" --fields "$PR_RECORD_FIELDS" --field headRefName)
CARD=$(printf '%s' "$BRANCH" | grep -oiE 'DRE-[0-9]+' | head -1 | tr '[:lower:]' '[:upper:]' || true)
echo "card=$CARD" >> "$GITHUB_OUTPUT"
# Say the card in the LOG too, plan.yml's line exactly (DRE-4407).
# A workflow_dispatch re-review is recorded by GitHub on the
# DEFAULT branch, not on the pull request's, so the medic's card
# resolution (`medic_retry.card_for_run`) got nothing from the
# branch and — until this line — nothing from the log either. On
# the 2026-09-08 incident's second and third crashes, both on
# re-dispatched run 34287604200, it found no card at all: no
# evidence note, no hold of its own, and no way to ask the card
# whether a retry was allowed. The ECHOED line only; plan.yml's
# other half, the job NAME, would rename this job's check run, and
# check-run names are load-bearing for the merge gate, the
# reconcile sweep and branch protection. Read off the head ref
# above the way linear-sync reads it, never typed — and silent
# when the head ref names no card, because absent must stay absent
# rather than become a guess.
if [ -n "$CARD" ]; then echo "bureau-card: $CARD"; fi
# DRE-1990: capture the head commit the critic is about to review.
# The verdict comment embeds it (`VERDICT: <X> @<sha>`) so
# merge-gate can refuse to apply the verdict to any LATER commit.
# Captured BEFORE the review starts — fail-closed: if code lands
# mid-review, the embedded SHA is already behind the new head and
# the gate holds for a fresh review instead of merging code the
# critic never saw.
SHA=$(python3 "$PIPELINE_DIR"/scripts/read_once.py pr "$PR" --fields "$PR_RECORD_FIELDS" --field headRefOid)
if [ "$SHADOW" = "true" ]; then SHA="$REPLAY_SHA"; fi
echo "sha=$SHA" >> "$GITHUB_OUTPUT"
# DRE-3005 rule 3: the moment this review's read of the pull
# request BODY begins. The critic reads the description through
# `gh pr view` during the run, and a description can be corrected
# while the review is in flight — portico #407's review
# snapshotted the body at 06:41, the author corrected it at
# 06:43, and the verdict posted at 06:48 demanding a change that
# had been in the body for five minutes. The race is not fixable
# (a review takes minutes) but a race with a signal costs a
# sentence instead of ten hours, so the verdict says which
# snapshot it read and the post step flags an edit that landed
# after it. Stamped by the WORKFLOW, never by the agent: the
# honesty of the agent's own read is the thing under audit.
echo "body_read_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$GITHUB_OUTPUT"
# DRE-2340: the CONTENT this review is about to read — the
# three-dot diff of the SAME sha captured above, hashed by
# scripts/verdict_content.py. It used to be fetched here rather
# than reused from the decide step so the id could never describe a
# different commit than the one the verdict binds. Since fix #21
# the sha IS the decide step's (one read of the record), and the
# compare read is keyed by `$BASE...$SHA`, so a read the decide step
# made is reused only when it is about exactly this sha. No id (a
# truncated 300-file record, or an API blip → `{}`) means the
# verdict binds the SHA alone, exactly as before this card.
BASE=$(python3 "$PIPELINE_DIR"/scripts/read_once.py pr "$PR" --fields "$PR_RECORD_FIELDS" --field baseRefName)
# DRE-7193: a replay compares against the base COMMIT the pull
# request recorded, not the base branch's tip today. Once a pull
# request has merged with a merge commit, its head is an ancestor of
# the base branch, and `<branch>...<head>` is empty — measured on
# bureau-pipeline #1081: `main...42d305b2` 0 files, `b2a6e726...
# 42d305b2` (its baseRefOid) 8, its own changedFiles. While a pull
# request is open the two have the same merge base, so they agree.
# Read through the same seam as the record, but on its own: it
# predates `baseRefOid` joining PR_RECORD_FIELDS (DRE-10717).
if [ "$SHADOW" = "true" ]; then
  BASE=$(python3 "$PIPELINE_DIR"/scripts/read_once.py pr "$PR" --fields baseRefOid --field baseRefOid)
fi
# DRE-10717: a LIVE review of a pull request whose record reads
# merged has the same empty compare — in a `prelaunch` repo the gate
# merges on a green build, so a review often finishes after the
# merge, and sometimes starts after it. Whenever the record reads
# MERGED, the compare, the content id and the TDD range use the base
# commit the pull request recorded, exactly as a replay's do. Both
# fields ride the job's one record read (PR_RECORD_FIELDS), so this
# costs no call; read softly, a state that cannot be read is an open
# pull request, whose compare is unchanged.
MERGED=false
if [ "$SHADOW" != "true" ]; then
  STATE=$(python3 "$PIPELINE_DIR"/scripts/read_once.py pr "$PR" --fields "$PR_RECORD_FIELDS" --field state 2>/dev/null || true)
  if [ "$STATE" = "MERGED" ] && OID=$(python3 "$PIPELINE_DIR"/scripts/read_once.py pr "$PR" --fields "$PR_RECORD_FIELDS" --field baseRefOid 2>/dev/null) && [ -n "$OID" ]; then
    MERGED=true
    BASE="$OID"
  fi
fi
# Nothing in this job reads `merged` today: it is the signal for the
# merge gate's and the backstop's cards (DRE-10719, DRE-10732). Never
# gate the follow-up step on it — it was read before the review ran,
# and that step must also file for a pull request that merged DURING
# the review; the writer reads the record itself.
echo "merged=$MERGED" >> "$GITHUB_OUTPUT"
python3 "$PIPELINE_DIR"/scripts/read_once.py once "compare-$BASE...$SHA" -- \
  gh api "repos/${REPO}/compare/$BASE...$SHA" > /tmp/qa-compare.json 2>/dev/null \
  || echo '{}' > /tmp/qa-compare.json
CONTENT=$(python3 "$PIPELINE_DIR"/scripts/verdict_content.py --compare-file /tmp/qa-compare.json 2>/dev/null || true)
echo "content=$CONTENT" >> "$GITHUB_OUTPUT"
if [ "$SHADOW" = "true" ]; then
  # The diff the replay is handed: the same compare, as a diff, on
  # disk. `gh pr diff` would show today's head. The prompt names
  # this file, and the block below tells the critic to read it in
  # place of every `gh pr diff` its strategy names.
  DIFF=/tmp/qa-shadow.diff
  gh api -H "Accept: application/vnd.github.diff" \
    "repos/${REPO}/compare/$BASE...$SHA" > "$DIFF" 2>/dev/null \
    || : > "$DIFF"
  echo "diff_file=$DIFF" >> "$GITHUB_OUTPUT"
  echo "shadow diff: $(wc -l < "$DIFF") lines of $BASE...$SHA"
  {
    echo "shadow_context<<SHADOW_EOF"
    echo
    echo
    echo "SHADOW REPLAY (DRE-7193). This review replays PR #$PR as it stood at"
    echo "commit $SHA — the working tree is checked out there. The diff to review"
    echo "is the file $DIFF — the compare of the pull request's base ($BASE)"
    echo "and that commit. Read it wherever the REVIEW STRATEGY block below says"
    echo "\`gh pr diff\`, which shows today's head and not this one. If the file"
    echo "is empty, fetch both commits and run \`git diff $BASE...$SHA\` yourself."
    echo "The TDD check runs against that base commit too, not origin/<base branch> —"
    echo "a merged head is already in the branch, so the range would be empty:"
    echo "\`git fetch --unshallow origin $BASE\`, then"
    echo "\`python3 \"\$PIPELINE_DIR\"/scripts/check_tdd_commits.py $BASE HEAD\`."
    echo "Its exit code is the TDD verdict, as your brief says."
    echo "Do not read the pull request's comments — judge the change, not an earlier verdict on it."
    echo "Write your verdict file exactly as below — nothing is posted."
    echo "SHADOW_EOF"
  } >> "$GITHUB_OUTPUT"
fi
if [ "$MERGED" = "true" ]; then
  # DRE-10717: the critic is told the pull request has merged and
  # that its diff is the base commit's compare, on disk, as a
  # replay is. A verdict asking for changes is still posted: the
  # step after the post files it as one follow-up card.
  DIFF=/tmp/qa-merged.diff
  gh api -H "Accept: application/vnd.github.diff" \
    "repos/${REPO}/compare/$BASE...$SHA" > "$DIFF" 2>/dev/null \
    || : > "$DIFF"
  echo "diff_file=$DIFF" >> "$GITHUB_OUTPUT"
  echo "merged diff: $(wc -l < "$DIFF") lines of $BASE...$SHA"
  {
    echo "merged_context<<MERGED_EOF"
    echo
    echo
    echo "THIS PULL REQUEST HAS ALREADY MERGED (DRE-10717). PR #$PR merged before this review"
    echo "finished, so its head is already in the base branch and \`<base branch>...<head>\`"
    echo "is empty. Its diff is the compare $BASE...$SHA — the base commit the pull request"
    echo "recorded and its head — on disk as the file $DIFF. Read it wherever the REVIEW"
    echo "STRATEGY block below says \`gh pr diff\`. If the file is empty, fetch both commits"
    echo "and run \`git diff $BASE...$SHA\` yourself."
    echo "The TDD check runs over that same range, base commit to the pull request's head —"
    echo "never to HEAD, which in this checkout is the base branch and carries other pull"
    echo "requests' commits: \`git fetch --unshallow origin $BASE $SHA\`, then"
    echo "\`python3 \"\$PIPELINE_DIR\"/scripts/check_tdd_commits.py $BASE $SHA\`."
    echo "Its exit code is the TDD verdict, as your brief says. Judge the change exactly as"
    echo "you would an open pull request: nothing can fix a merged one, so a verdict that"
    echo "requests changes is filed as one follow-up card after it is posted."
    echo "MERGED_EOF"
  } >> "$GITHUB_OUTPUT"
fi
# DRE-2466: the PR's own size totals, for the review-strategy step
# below. The compare record above already carries per-file counts
# but caps at 300 files and does not paginate (verdict_content.py
# documents the same cap), and under-counting is the direction
# that sends a 17k-line diff down the one-pass path that cannot
# review it. Three fields of the job's one record read (fix #21);
# a blip leaves `{}` and the sizing degrades to the compare record
# alone.
python3 "$PIPELINE_DIR"/scripts/read_once.py pr "$PR" --fields "$PR_RECORD_FIELDS" \
  --pick changedFiles,additions,deletions > /tmp/qa-size.json 2>/dev/null \
  || echo '{}' > /tmp/qa-size.json
# A replay is sized by the commit it replays: the record's totals
# are today's head, so they give way to the compare record alone.
if [ "$SHADOW" = "true" ]; then echo '{}' > /tmp/qa-size.json; fi
