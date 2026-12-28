# shellcheck shell=bash
# The steps of a merge set that belong to the gate's script (DRE-12939), read in by
# scripts/evaluate_and_merge.sh only when it runs for a set. They are here so that script
# keeps one advance line and one merge, which its own tests read.

# A member whose set has landed: its card moves as it does before any merge.
set_member_moves_its_card() {
  [ -n "$CARD" ] && python3 .bureau-pipeline/scripts/linear_ops.py advance "$CARD" "In Review" "In Progress" --not-epic || true
}

# A set's own pull request is landed, taken apart or finished.
land_the_set() {
  python3 .bureau-pipeline/scripts/merge_set_run.py land \
    --repo "$REPO_FULL" --pr "$PR" --base "$(pr_field baseRefName)" --qa-login "$QA_LOGIN" \
    --declaration-file .github/bureau/merge-recheck.json \
    --script "$0" --scratch /tmp/ > /tmp/merge-set.txt
  sed 's/^/merge set: /' /tmp/merge-set.txt
  echo "current-main: set #$PR — $(grep -m1 '^set=' /tmp/merge-set.txt | cut -d= -f2- || true)"
  send_to_the_gate "$(grep -m1 '^nudge=' /tmp/merge-set.txt | cut -d= -f2- || true)"
}

# The one the answer named, if it named one, goes to the gate.
send_to_the_gate() {
  NUDGE=$1
  if [[ "$NUDGE" =~ ^[1-9][0-9]*$ ]]; then
    GATE_WF=merge-gate.yml
    [ "$REPO_FULL" = "dreadnought-foundry/bureau-pipeline" ] && GATE_WF=self-merge-gate.yml
    # The workflow's own token: the qa-bot App has no Actions permissions.
    GH_TOKEN="$WORKFLOW_TOKEN" gh workflow run "$GATE_WF" --repo "$REPO_FULL" -f pr_number="$NUDGE" \
      || echo "merge set: #$NUDGE was not sent back to the gate; the sweep sends it"
  fi
}
