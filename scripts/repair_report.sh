#!/usr/bin/env bash
set -e
# What this script does
#
# The `Report` step of red-main-repair.yml runs this file once the repair
# agent has finished. It reads how the agent ended — a pull request, an
# escalation, a pushed branch with no pull request, or a note that the fault
# is already gone — and fails the run for the medic when it is none of them.
# Every input arrives through the step's `env:`. The history of each branch
# is in the comments beside it, and the step's own comment in the workflow.
#
# Shared predicate (DRE-2316): `gh pr list` defaults to --state open,
# so a repair PR that merged before this step ran read as "no PR" and
# this branch failed the run for the medic over work that had already
# landed. card_pr.py queries --state all and matches the head ref
# exactly (a repair/* ref carries no card id to anchor on).
PR_INFO=$(python3 .bureau-pipeline/scripts/card_pr.py find --branch "$BRANCH" || true)
PR_URL=$(printf '%s' "$PR_INFO" | cut -f2)
if [ -n "$PR_URL" ] && [ "$PR_URL" != "null" ]; then
  echo "repair PR opened: $PR_URL — the critic and the merge gate own it from here (author ≠ merger)."
elif [ -f /tmp/repair-escalation.txt ] && [ -s /tmp/repair-escalation.txt ]; then
  # Escalate-by-exception: the agent paused rather than guess on
  # main. Raised as a CRITICAL console alert (DRE-7454), never a
  # Triage card: the card used to land in the lane DRE-2723 keeps
  # for broken cards, and every one of these filed in the 30 days to
  # 2026-10-16 ended Canceled. One row per key is the duplicate
  # suppression while it is open; clear-notices closes it when main
  # is green again. The client cuts a long escalation to fit, and
  # files today's card — same title, Triage, repo:<slug> — only when
  # the door cannot take it. The repo slug is the same derivation as
  # the budget-exhausted step above (DRE-2680).
  REPO_SLUG=$(basename "$GITHUB_REPOSITORY" | tr '[:upper:]' '[:lower:]')
  # DRE-9227: main may already be green — on 2026-11-05 a re-run
  # passed nine minutes before the agent escalated, and the alert
  # raised after the only all-clear stayed open. The guard asks
  # clear-notices' question with its reads: `red_main_clear.py
  # decide` on the tip, with github.token (actions: read — DRE-1346).
  # Only go=true holds the alert; any other answer, or a guard that
  # cannot run, raises: a needless raise is closed by the next
  # all-clear, a needless suppression hides a red main. `repair
  # settle` cancels the repair card on a green main.
  if ! TIP_SHA=$(GH_TOKEN="$HISTORY_GH_TOKEN" gh api "repos/$GITHUB_REPOSITORY/commits/$DEFAULT_BRANCH" --jq .sha); then
    echo "the tip of $DEFAULT_BRANCH could not be read — raising the alert"
    TIP_SHA=""
  fi
  if [ -z "$TIP_SHA" ] || ! GH_TOKEN="$HISTORY_GH_TOKEN" gh run list --repo "$GITHUB_REPOSITORY" --commit "$TIP_SHA" --limit 200 \
      --json databaseId,workflowName,status,conclusion,event \
      > /tmp/repair-guard-runs.json; then
    echo "unreadable" > /tmp/repair-guard-runs.json
  fi
  GUARD=$(python3 .bureau-pipeline/scripts/red_main_clear.py decide \
    --runs-file /tmp/repair-guard-runs.json \
    --self-run-id "$GITHUB_RUN_ID" \
    --head-sha "$TIP_SHA" --tip-sha "$TIP_SHA") || GUARD=""
  GUARD_GO=$(printf '%s\n' "$GUARD" | sed -n 's/^go=//p' | head -1)
  GUARD_REASON=$(printf '%s\n' "$GUARD" | sed -n 's/^reason=//p' | head -1)
  if [ "$GUARD_GO" = "true" ]; then
    # The agent's words go out after a prefix, so no line of them
    # can start a workflow command.
    NOT_RAISED="red-main-escalation: not raised — main is green at ${TIP_SHA:0:7} ($GUARD_REASON); the repair agent asked:"
    echo "$NOT_RAISED"
    sed 's/^/question: /' /tmp/repair-escalation.txt
    {
      echo "$NOT_RAISED"
      echo ""
      cat /tmp/repair-escalation.txt
    } >> "$GITHUB_STEP_SUMMARY"
  else
    TITLE="Red main needs a decision — $WF_NAME failing on the default branch"
    {
      echo "🙋 The repair agent looked at the broken main build and paused rather than guess — it judged this needs a human call."
      echo ""
      cat /tmp/repair-escalation.txt
      echo ""
      echo "Failed run: $RUN_URL"
    } > /tmp/repair-question.md
    if ! python3 .bureau-pipeline/scripts/pipeline_notice.py raise \
        --notice "red_main:$REPO_SLUG:needs_decision" --severity CRITICAL \
        --title "Red main in $REPO_SLUG needs a decision — $WF_NAME failing on the default branch" \
        --body-file /tmp/repair-question.md \
        --action-url "$RUN_URL" --action-label "Open the failed run" \
        --fallback-title "$TITLE" --fallback-lane "Triage" \
        --fallback-label "repo:$REPO_SLUG"; then
      echo "::error::the repair agent's question reached neither the console nor Linear — failing for medic visibility"
      exit 1
    fi
  fi
elif FINISH=$(python3 .bureau-pipeline/scripts/repair_finish.py finish \
    --repo "$GITHUB_REPOSITORY" --branch "$BRANCH" \
    --default-branch "$DEFAULT_BRANCH" --failed-run-url "$RUN_URL" \
    --workflow-name "$WF_NAME" --card-url "$CARD_URL"); then
  # Pushed and stopped (DRE-6525): on 2026-10-09 the agent pushed the
  # right fix to its branch and ended before `gh pr create`, and this
  # step failed the run over a finished repair. repair_finish.py opens
  # the pull request from that branch on this step's worker token —
  # an allowed bot of qa-review.yml, so the critic reviews it like any
  # repair — and tells the card. Exit 0 also covers a pull request of
  # any state already on the branch, which is what makes a re-run of
  # this step open nothing. Exit 2 (no branch, nothing ahead, a read
  # it could not make) falls through to the medic's error below.
  FINISHED_URL=$(printf '%s\n' "$FINISH" | sed -n 's/^pr_url=//p' | head -1)
  echo "repair PR opened by the workflow from $BRANCH: $FINISHED_URL — the critic and the merge gate own it from here (author ≠ merger)."
elif [ -f /tmp/repair-superseded.txt ] && [ -s /tmp/repair-superseded.txt ]; then
  # The agent says the fault is already gone (DRE-5700). Its first
  # line only, printed after a prefix so it can never start a
  # workflow command. The rule is the script's, never this shell's.
  CLAIM=$(head -n 1 /tmp/repair-superseded.txt | tr -d '\r' | cut -c1-300)
  rm -f /tmp/repair-history-report.json
  GH_TOKEN="$HISTORY_GH_TOKEN" python3 .bureau-pipeline/scripts/repair_history.py gather \
    --repo "$GITHUB_REPOSITORY" \
    --workflow-id "$WORKFLOW_ID" \
    --run-id "$RUN_ID" \
    --run-attempt "$RUN_ATTEMPT" \
    --run-created-at "$RUN_CREATED_AT" \
    --branch "$DEFAULT_BRANCH" \
    --workflow-path "$WORKFLOW_PATH" \
    --head-sha "$HEAD_SHA" \
    --current-log /tmp/red-main-log.txt \
    --out /tmp/repair-history-report.json || true
  if GREEN_RUN=$(python3 .bureau-pipeline/scripts/red_main_repair.py superseded \
      --history-file /tmp/repair-history-report.json); then
    GREEN_URL="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GREEN_RUN"
    echo "superseded: run $GREEN_RUN of this workflow went green on a later commit of the default branch ($GREEN_URL) — the agent: $CLAIM — no PR."
    echo "Superseded by [run $GREEN_RUN]($GREEN_URL) while the repair agent worked — the agent: $CLAIM" >> "$GITHUB_STEP_SUMMARY"
    # DRE-9217: the card this run filed closes here, not when the
    # sweep next laps it. A card already finished is left alone and
    # the helper says so; a close the board refused warns and stays
    # green — main is green, and settle is the backstop.
    if [ -z "$CARD" ]; then
      echo "no repair card was filed for this run — nothing to close"
    # The card read asks the read door first, at a max-age of 300 s.
    elif ! BUREAU_READ="$DOOR_READ" BUREAU_READ_AUDIENCE="$DOOR_READ_AUDIENCE" \
        BUREAU_PIPELINE_REF="$DOOR_PIPELINE_REF" BUREAU_READ_CARD_MAX_AGE=300 \
        python3 .bureau-pipeline/scripts/repair_card.py close-superseded \
        --card "$CARD" --green-run "$GREEN_RUN" --green-url "$GREEN_URL" \
        --workflow-name "$WF_NAME" \
        --repo "$(basename "$GITHUB_REPOSITORY" | tr '[:upper:]' '[:lower:]')" \
        --history-file /tmp/repair-history-report.json; then
      echo "::warning::the repair card $CARD could not be closed — the reconcile sweep's settle pass closes it"
    fi
  else
    echo "::error::the repair agent claimed the fault was superseded ($CLAIM), and the record shows no later green run of this workflow on the default branch — failing for medic visibility"
    exit 1
  fi
else
  echo "::error::repair agent produced neither a PR nor an escalation — failing for medic visibility"
  exit 1
fi
