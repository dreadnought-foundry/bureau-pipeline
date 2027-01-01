"""The CI check that refuses any new direct Linear read (DRE-9164).

`scripts/check_linear_reads.py` finds every function in `scripts/` that hands
Linear a read itself, and every workflow step that does, and compares
them with `config/linear-direct-reads.json`, read at the merge base. These
tests pin, in order:

  * this repo's own ledger: every site the scan finds is listed, each row in
    the shape the card wrote, and the check passes on the branch;
  * the sort of its 134 `move` rows (DRE-9306), the card's four tables read
    row by row against the ledger — every fact about a row a build card
    removes held only while that row stands, and every pending row asserted
    pending only while the scan finds no site of its name;
  * the last sort, of the 58 `move` rows left at `76c935e` (DRE-9551): 24
    moving onto the read door's children and lane-history reads under a named
    reader card, each held only while its row stands, and the rest kept by
    name — the read door's seven Linear copies until DRE-9828 removes the
    fallback;
  * the rows kept by name after both sorts, each a table of its own: the
    planning census's two (DRE-9688), the sweep's four named reads
    (DRE-9915), the automatic start's two (DRE-9975), the
    sandbox-initiative step's one (DRE-10506) and the success reading's five
    (DRE-10451), each pending until a later card lands its function;
  * each transport the scanner recognizes, on throwaway `scripts/` trees — and
    the shapes that are not sites (a mutation, a request to another host,
    `linear_ops`'s own plumbing, a new caller of a listed site);
  * which files the scan walks, and how a nested file's site is named;
  * the workflow transport, on a throwaway workflow and on this repo's own;
  * the four ledger rules, over throwaway git repositories;
  * the Pipeline Tests job, the proof-reach declaration and the docstring.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_linear_reads.py"
LEDGER = ROOT / "config" / "linear-direct-reads.json"
TESTS_YML = ROOT / ".github" / "workflows" / "tests.yml"
PROOF_REACH = ROOT / "config" / "proof-reach.json"

sys.path.insert(0, str(ROOT / "scripts"))

import check_linear_reads as clr  # noqa: E402
import linear_ops  # noqa: E402

THIS_CARD = "DRE-9164"
SUMMARY = re.compile(
    r"^linear-reads-check: (\d+) read site\(s\) found, (\d+) listed \((\d+) kept\), "
    r"(\d+) pending, (\d+) new, (\d+) gone$", re.M)
CHILDREN_ROWS = ("linear_ops.cmd_children", "linear_ops.cmd_child_descriptions",
                 "linear_ops.cmd_children_json", "linear_ops.cmd_children_detail")
NAMED_ROWS = ("check_linear_identities.viewer_of", "plan_initiative_context.block",
              "harness.scenarios.lane_contract.board_states", "planner_score.collect",
              "groomer.read_population", "hand_work_migration.read_population",
              "groom_verify._card")
ALARM_ROW = "alarm-repair.yml#repair/Assemble the alarm's context"
#: The reads that decide or confirm a write, kept on Linear by name (DRE-9171).
WRITE_READ_CARD = "DRE-9171"
WRITE_READ_ROWS = ("linear_ops.get_issue", "linear_ops.landed",
                   "linear_ops._clobbered_terminal_state", "linear_ops.find_open",
                   "linear_ops.find_open_prefix", "linear_ops._comment_look")
#: The reads that ask Linear who a key is, or what it has left, kept on Linear
#: by name (DRE-9172): only Linear can answer either for a given key.
VIEWER_CARD = "DRE-9172"
VIEWER_ROWS = ("linear_ops.viewer_id", "operator_do._linear_user",
               "planner_allowance.read", "check_linear_identities.viewer_of")
#: A kept row whose function's docstring carries no reason opens with this.
KEPT_OPENING = "Kept on Linear by name: only Linear can say"

# ── the sort of the 134 `move` rows (DRE-9306) ───────────────────────────────
#
# On 2026-11-13, at `d8ae3bc`, the ledger held 134 `move` rows. DRE-9306 sorted
# every one of them into the three tables below, wrote the two kept reads the
# sweep keeps under names of their own, and the five rows of the read door's
# Linear copy. These tables are the card's own, row by row.

SORT_CARD = "DRE-9306"
MOVE_SENTENCE = "Moves onto the read door under {card}: the door's {read} read answers it whole."
KEPT_SENTENCE = "Kept on Linear by name: {reason}."
#: What the four children rows say after their sentence: why DRE-8898 kept
#: them on Linear, in the past, so the sentence before it is the live verdict.
CHILDREN_REASON = (
    "It stayed on Linear under DRE-8898, because the door's node lists a card's children "
    "by internal id, not identifier. The store holds a card's children, and the door's "
    "`children` read serves each one whole, identifier included.")
#: What the four children functions' docstrings say in place of their old
#: `It stays on Linear (DRE-8898)` reason, which no longer holds (DRE-9551).
CHILDREN_DOC = (
    "It reads Linear until DRE-9555 moves it onto the door's `children` read, which "
    "serves each child whole, identifier included (DRE-9551). It stayed on Linear under "
    "DRE-8898 because the door's node lists a card's children by internal id.")

#: The 40 rows the door already answers whole: the door read that answers
#: each, and the build card that moves it. That card removes the row.
MOVING = {
    "reconcile.backlog_children": ("board", "DRE-9308"),
    "reconcile.sweep_idle": ("board", "DRE-9308"),
    "reconcile.report_intake_blockers": ("board", "DRE-9308"),
    "reconcile._blocker_card": ("cards", "DRE-9308"),
    "reconcile._redispatch_epic_start": ("cards", "DRE-9308"),
    "reconcile._release_card": ("cards", "DRE-9308"),
    "reconcile.card_parked_for_human": ("cards", "DRE-9308"),
    "reconcile.merged_card_scope": ("dependents", "DRE-9308"),
    "reconcile.advance_unblocked_epics": ("dependents", "DRE-9308"),
    "linear_ops._comment_target": ("cards", "DRE-9310"),
    "linear_ops._fetch_thread": ("cards", "DRE-9310"),
    "linear_ops.cmd_description": ("cards", "DRE-9310"),
    "linear_ops._redispatch_in_place": ("cards", "DRE-9310"),
    "linear_ops.comment_count": ("cards", "DRE-9310"),
    "linear_ops._linear_state_list": ("workflow-states", "DRE-9310"),
    "proof_dispatch.states": ("cards", "DRE-9309"),
    "proof_gap.epic_of": ("cards", "DRE-9309"),
    "proof_record_stuck._one": ("cards", "DRE-9309"),
    "switch_reason.read_states": ("cards", "DRE-9309"),
    "hygiene.newest_summary_digest": ("cards", "DRE-9309"),
    "planning_classify.roll_up_parent": ("cards", "DRE-9311"),
    "planning_route._read_epic_wait": ("cards", "DRE-9311"),
    "planning_route._read_returned_child": ("cards", "DRE-9311"),
    "review_rerun._cmd_dispatch": ("cards", "DRE-9311"),
    "dedupe_dispatch._one_off_card": ("cards", "DRE-9311"),
    "agent_task_snapshot._from_linear": ("cards", "DRE-9311"),
    "card_snapshot._from_linear": ("cards", "DRE-9311"),
    "validate_card._fetch_card": ("cards", "DRE-9311"),
    "alarm-repair.yml#repair/Assemble the alarm's context": ("cards", "DRE-9312"),
    "alarm_repair.read_card": ("cards", "DRE-9312"),
    "triage_repair._lineage": ("cards", "DRE-9312"),
    "hold._read_card": ("cards", "DRE-9312"),
    "medic_retry.card_facts": ("cards", "DRE-9312"),
    "repair_card.read_card": ("cards", "DRE-9312"),
    "groom_context.read_epics": ("board", "DRE-9313"),
    "groom_readiness.read_named": ("cards", "DRE-9313"),
    "groom_verify._card": ("cards", "DRE-9313"),
    "groomer._drafts_to_post": ("cards", "DRE-9313"),
    "groomer.hold_states": ("cards", "DRE-9313"),
    "groom_lookups._search": ("search", "DRE-9313"),
}

TERMINAL = ("it runs only from an operator's terminal, which holds no GitHub Actions "
            "token, and the door admits only a workflow's OIDC token")
TRAILS = ("the console's store trails Linear by its sync's delay, and this read "
          "decides a write")
HOLDS = "the console's store holds cards, and "
BOARD_ITSELF = ("it asserts what Linear itself holds — the lanes on Linear's own board, "
                "and the cards in each — so the console's copy of the board cannot answer "
                "for it")

#: The 39 rows kept on Linear by name on this card: what follows
#: `Kept on Linear by name:` in each one's reason. The card kept 41; DRE-9730
#: removed two with their functions, `operator_do.read_card` and
#: `operator_agent_apply.blockers`, whose only runner was the Operator Agent's
#: deleted workflow.
KEPT_BY_NAME = {
    "backlog_cutover.read_population": TERMINAL,
    "check_prose_blockers.live_identifiers": TERMINAL,
    "check_prose_blockers.read_card": TERMINAL,
    "classifier_cost.main": TERMINAL,
    "hand_work_migration.current_lane": TERMINAL,
    "hand_work_migration.read_operator_backlog": TERMINAL,
    "hand_work_migration.read_population": TERMINAL,
    "hand_work_migration.read_relations": TERMINAL,
    "hand_work_migration.read_thread": TERMINAL,
    "proof_shadow.__call__":
        TERMINAL + (" — no workflow step runs `proof_shadow.py compare --linear-check`, the "
                    "one command that reads Linear through it, and Proof Task runs only "
                    "`proof_shadow.py push`, which makes no Linear read"),
    "proof_shadow.read_cards":
        TERMINAL + (" — no workflow step runs `proof_shadow.py compare --linear-check`, the "
                    "one command that reads Linear through it, and Proof Task runs only "
                    "`proof_shadow.py push`, which makes no Linear read"),
    "rereview_watch._lane":
        TERMINAL + (" — no workflow step runs `rereview_watch.py check`, the one command that "
                    "calls it"),
    "planner_score.collect": TERMINAL,
    "planner_score.collect_month": TERMINAL,
    "structural_repair.fetch_backlog": TERMINAL,
    "repair_card.repair_cards":
        TERMINAL + (" — no workflow step runs `repair_card.py settle`, and the sweep hands "
                    "`settle` its own board (`reconcile._RepairSettleOps`)"),
    "verify_scope.read_card":
        TERMINAL + (" — the one workflow step that runs `verify_scope.py`, Verify's `Decide "
                    "scope`, always passes `--snapshot`, which reads the job's card snapshot "
                    "instead"),
    "operator_agent_apply._linear_card":
        ("its one caller, `_read_close`, reads Linear through it only when the read door is "
         "off or answers UNKNOWN — the close reads its card through the door first, and this "
         "is the read that stands in for it"),
    "harness.scenarios.lane_contract.board_states": BOARD_ITSELF,
    "lane_contract._live_board": BOARD_ITSELF,
    "groom_context.read_initiatives": HOLDS + "Linear's initiatives are not cards",
    "groomer.cycle_ids": HOLDS + "Linear's cycles are not cards",
    "groomer.read_cycles": HOLDS + "Linear's cycles are not cards",
    "name_roster._linear_users": HOLDS + "Linear's users are not cards",
    "operator_do.project_status": HOLDS + "Linear's projects and their statuses are not cards",
    "plan_initiative_context.block":
        HOLDS + ("a card's project, its initiatives and its attachments are not on the card it"
                 " holds"),
    "ready_lane_writers.observed_default":
        HOLDS + "the team's default lane is a team setting, not a card",
    "release_linear._default_call":
        HOLDS + ("Linear's releases are not cards; the release train's workflow holds no OIDC "
                 "token either"),
    "linear_ops._team_label_id": HOLDS + "the team's label ids are not on a card",
    "answer_into_card._read_description":
        TRAILS + " — it reads the description it then rewrites",
    "groomer.accepted_draft": TRAILS + " — it reads the description it then rewrites",
    "linear_ops._issue_has_children":
        TRAILS + (" — the create seam reads the parent it files a child under, whose labels "
                  "the child inherits"),
    "linear_ops._issue_label_names":
        TRAILS + (" — the create seam reads the parent it files a child under, whose labels "
                  "the child inherits"),
    "linear_ops.add_label": TRAILS + " — it reads the label ids it then adds or removes",
    "linear_ops.remove_label": TRAILS + " — it reads the label ids it then adds or removes",
    "linear_ops.cmd_oneoff": TRAILS + " — it reads the team id a create is sent with",
    "linear_ops.create_card": TRAILS + " — it reads the team id a create is sent with",
    "reconcile.card_state":
        TRAILS + " — it is the live re-check before a promotion or a lane move",
    "stacked_landing.card_state":
        ("it runs on a pull_request event, whose token the door refuses for any card but the "
         "one the branch names (review S7), and it reads other cards"),
}

#: The two new rows kept by name on this card, none of the 134: each pending
#: until DRE-9308 gives its read the function its row names.
NEW_KEPT = {
    "reconcile._live_queued_card":
        TRAILS + (" — it is the live re-check of one Queued card before a promotion, a "
                  "prose-claim refusal and an agent-blocker resolve, the read "
                  "`backlog_children` made for one card before DRE-9308 gave it this name"),
    "reconcile._unrouted_watchdog_cards":
        ("the console's store holds no card without a `repo:` label (design D1), and the door "
         "serves this repo's work lanes alone, so the stranded watchdog reads the cards no "
         "repo can route, with no label or a slug off the sweep's map, from Linear — the read "
         "`_fetch_active_cards` made for it before DRE-9308 gave it this name"),
}


# ── the last sort: the 58 `move` rows left at `76c935e` (DRE-9551) ──────────
#
# On 2026-12-02, at `76c935e`, the ledger still held 58 `move` rows: the 53
# DRE-9306 left waiting for a read the console did not serve, and the five rows
# of the read door's Linear copy. DRE-9298 then added three reads to the door —
# a card's children by identifier, a card's lane history, and comment search —
# and DRE-9551 sorted all 58 against them, adding the two copy rows the door's
# new reads need. These tables are the card's own, row by row. After it no row
# waits: each is kept by name, or moves under a reader card of DRE-9299 that
# removes its row.

LAST_SORT_CARD = "DRE-9551"
#: The opening a row waiting for the console carried before the last sort.
WAITING_OPENING = "Waits for the console to serve "
DOOR_KEPT_SENTENCE = ("Kept on Linear by name: the console does not serve {what}, which "
                      "DRE-9258 does not add.")
COPY_SENTENCE = (
    "Kept on Linear by name until DRE-9828: the read door's Linear copy of its `{read}` "
    "read. A reader moved onto the door reads it when the door cannot answer, and its run "
    "names that in a read-fallback: line. A reader may also read it on purpose, where it "
    "needs Linear's own answer, and names no fallback. DRE-9828 removes the fallback, and "
    "names each read made on purpose before the copy goes.")
SHADOW_ROW = "shadow_replay.linear_critic_comments"
SHADOW_SENTENCE = (
    "Kept on Linear by name: it asks for every comment holding a model id on the cards "
    "carrying one label, over all time, and the door's comment search answers only inside "
    "a time window and never past 250 matches. It runs in Shadow Replay, and in "
    "`scenario_record.py find`, which asks it for another text and reads who wrote each.")

CHILDREN = ("children",)
HISTORY = ("lane-history",)
BOTH = ("children", "lane-history")


def door_move_sentence(reads: tuple[str, ...], card: str) -> str:
    """The moving sentence, for one door read or two."""
    opening = f"Moves onto the read door under {card}: the door's "
    if len(reads) == 1:
        return f"{opening}`{reads[0]}` read answers it whole."
    first, second = reads
    return f"{opening}`{first}` and `{second}` reads answer it whole."

#: The 24 rows the door's children and lane-history reads answer whole, at
#: repo scope: the door reads that answer each, and the reader card that moves
#: it. That card removes the row.
DOOR_MOVING = {
    "critic_score.read_card": (CHILDREN, "DRE-9558"),
    "epic_cap.read_epic": (BOTH, "DRE-9557"),
    "epic_todo_gate.lane_before_todo": (HISTORY, "DRE-9557"),
    "groom_readiness.read_epics": (CHILDREN, "DRE-9558"),
    "linear_ops.cmd_child_descriptions": (CHILDREN, "DRE-9555"),
    "linear_ops.cmd_children": (CHILDREN, "DRE-9555"),
    "linear_ops.cmd_children_detail": (CHILDREN, "DRE-9555"),
    "linear_ops.cmd_children_json": (CHILDREN, "DRE-9555"),
    "linear_ops.lane_history": (HISTORY, "DRE-9555"),
    "merge_sweep_gate.decide": (CHILDREN, "DRE-9558"),
    "mid_epic.read_epic": (BOTH, "DRE-9557"),
    "proof_dispatch._epic_children": (CHILDREN, "DRE-9556"),
    "proof_dispatch.card": (CHILDREN, "DRE-9556"),
    "proof_overdue._epic_children": (CHILDREN, "DRE-9556"),
    "proof_overdue._lane_entry": (HISTORY, "DRE-9556"),
    "proof_overdue.card": (BOTH, "DRE-9556"),
    "proof_overdue_act.card": (CHILDREN, "DRE-9556"),
    "reconcile._blocker_epic": (CHILDREN, "DRE-9554"),
    "reconcile._read_epic_records": (BOTH, "DRE-9554"),
    "reconcile._read_one_epic_record": (BOTH, "DRE-9554"),
    "reconcile._repo_held_read": (HISTORY, "DRE-9554"),
    "repo_held_epics._paged": (HISTORY, "DRE-9554"),
    "rereview_watch._state_history": (HISTORY, "DRE-9557"),
    "validate_card.cmd_check_children": (CHILDREN, "DRE-9558"),
}

#: A moving row its reader card kept by name instead of removing, under the
#: card's own rule for a read the door cannot answer whole: the card, and the
#: row's reason. `repo_held_epics._paged` (DRE-9554): the held-repo pass no
#: longer reads through it, and two readers outside that pass still page a
#: board the console does not serve through it.
READER_KEPT = {
    "repo_held_epics._paged": ("DRE-9554", (
        "Kept on Linear by name: the console does not serve the closed lanes (Done, "
        "Canceled) on the board, nor the Triage lane (as `reconcile._fetch_active_cards` "
        "says), which DRE-9258 does not add. The held-repo pass no "
        "longer reads through it (DRE-9554): `reconcile.medic_discharge_cards` pages "
        "this repo's Queued cards and the Done cards closed in the last day through it, "
        "and `inherited_red_main.held_cards` this repo's held Triage cards.")),
}

WHOLE_BOARD = "the whole team's board to every repo, not only to steward repos"
WHOLE_COMMENTS = (
    "the whole workspace's comment search to every repo, not only to steward repos, nor a "
    "repo-scope comment search it has proved whole (this repo's answers `thread-unproved`)")
CLOSED = "the closed lanes (Done, Canceled) on the board"
DESCRIPTIONS = "a search of card descriptions for an exact text"
RELATION_TIME = "when a relation was made"
FORWARD = "a card's forward relations"

#: The 28 rows kept by name on DRE-9551 with a `<what>`: what the console does
#: not serve, word for word.
DOOR_KEPT = {
    "board_snapshot.read_board": FORWARD,
    "break_glass.counts": CLOSED,
    "break_glass.marker_provenance": "a card's label history, with who added each label",
    "epic_cap._paged": WHOLE_BOARD,
    "groom_context.read_closed_cards": CLOSED + ", with when each card closed",
    "groom_lookups._matched_work":
        "when a card closed; a card's attachments; the parent of a card's parent",
    "groom_priority.annotate": "a card's priority history; a comment's bot author",
    "groom_verify.read_card": "a card's attachments; a card's forward relations",
    "groom_verify_agent._read_card": "a comment's bot author",
    "groomer.read_population":
        ("a card's project and cycle; a card's forward relations; when a card was "
         "archived"),
    "hygiene.linear": FORWARD,
    "linear_ops.cmd_epics_in_flight": WHOLE_BOARD,
    "linear_ops.find_by_pr_url": DESCRIPTIONS,
    "linear_ops.repo_cards_by_title_prefix":
        "a search of card titles by prefix, closed lanes included, with when each card closed",
    "operator_agent_apply._receipt_url": "a comment's url",
    "parts_cleanup.filed": DESCRIPTIONS,
    "plan_proof_reach.operator_cards": WHOLE_BOARD,
    "planner_allowance.held_line": WHOLE_COMMENTS,
    "proof_dispatch._with_relation_times": RELATION_TIME,
    "proof_dispatch.blocking": RELATION_TIME,
    "proof_dispatch.fix_card": FORWARD,
    "proof_dispatch.lane": RELATION_TIME,
    "proof_overdue._linear_lane_proofs":
        "the Intake, Planning, Green Light and Triage lanes at repo scope",
    "proof_overdue.proofs":
        "the board narrowed to the cards whose title opens with a given prefix",
    "reconcile._fetch_active_cards":
        "the Green Light and Triage lanes, the whole team's, to every repo",
    "reconcile._recent_urgent_moves": WHOLE_COMMENTS,
    "reconcile.advance_urgent_intake": "a card's priority history",
    "reconcile.complete_inverse_relations": "a card's relations past their first page",
}

#: A row of `DOOR_KEPT` whose reason a later card extended, because the same
#: function makes a second read the console does not serve this sweep: the
#: card, and what replaces the sentence's closing period. The Urgent fast
#: path's team-wide search for `Batch closes:` lines (DRE-10831).
DOOR_KEPT_EXTENDED = {
    "reconcile.advance_urgent_intake": ("DRE-10831", (
        ", and the fast path's team-wide search of open cards' descriptions for a "
        "Batch closes: line (DRE-10831) is read fresh because another repo's batch "
        "card sits in that repo's work lanes, which the console does not serve to "
        "this sweep.")),
}

#: The three reads the door does not serve this repo's runs today, probed
#: from the plan workflow on 2026-12-02: each would fall back to Linear on
#: every run were it moved.
UNSERVED_HERE = ("planner_allowance.held_line", "reconcile._recent_urgent_moves",
                 "epic_cap._paged")

#: The seven rows of the read door's Linear copy, each kept by name until
#: DRE-9828 removes the fallback and names each read made on purpose, such as
#: the four children commands' `--fresh` read: the five `door_reads` holds and
#: the two DRE-9553 adds, pending until their functions land.
COPY_ROWS = {
    "door_reads.linear_board": "board",
    "door_reads.linear_cards": "cards",
    "door_reads.linear_dependents": "dependents",
    "door_reads.linear_search": "search",
    "door_reads.linear_workflow_states": "workflow-states",
    "door_reads.linear_children": "children",
    "door_reads.linear_lane_history": "lane-history",
}
NEW_COPY_ROWS = ("door_reads.linear_children", "door_reads.linear_lane_history")

#: The planning census's two reads (DRE-9620), kept on Linear by name on
#: DRE-9688 ahead of the census itself: each pending until DRE-9681 lands
#: `scripts/planning_census.py` with the function its row names. Each reason,
#: word for word.
CENSUS_CARD = "DRE-9688"
CENSUS_KEPT = {
    "planning_census.read_comments": (
        "Kept on Linear by name: the console does not serve the whole workspace's comment "
        "search to every repo, not only to steward repos, nor a comment search past 250 "
        "matches, which DRE-9258 does not add. The planning census reads its window's "
        "plan-critic:, plan-cycle: start and planner model-attempt: comments, 338 "
        "plan-critic: markers in the 30 days to 2026-12-06, and runs only in DRE-9620's "
        "proof run and by hand."),
    "planning_census.read_children": (
        "Kept on Linear by name: the console does not serve the children of many cards in "
        "one read, nor the whole team's cards to every repo, not only to steward repos, "
        "which DRE-9258 does not add. The planning census reads the children of every epic "
        "planned in its window in one paginated query, and runs only in DRE-9620's proof "
        "run and by hand."),
}

#: The four named direct reads the sweep and the merge follow-up need, kept
#: on Linear by name on DRE-9915 ahead of the code that makes them: each
#: pending until one of the two reader cards cut from DRE-9825 lands the
#: function its row names. Each row's cause, the door's UNKNOWN reason that
#: sends its read to Linear, and each reason, word for word. None of the four
#: functions carries a docstring reason, so each row opens with the sort's
#: kept opening.
SWEEP_CARD = "DRE-9915"
SWEEP_CAUSES = {
    "proof_overdue._linear_named_lanes": "not-found",
    "reconcile._epic_lane_moves": "history-unproved",
    "reconcile._busy_threads": "thread-incomplete",
    "reconcile._pull_request_card": "pull-request",
}
SWEEP_KEPT = {
    "proof_overdue._linear_named_lanes": (
        "Kept on Linear by name: the read door answers `not-found` for a card of another "
        "repository, because it answers a card only at this repo's scope. In Reconcile run "
        "47926682788 on 2026-12-07, proof card DRE-8357's states read named four cards and "
        "the door answered three of them not-found (DRE-8336 is portico's). A hold or a row "
        "needs Linear's own lane for those cards, so they are read by name, and only the "
        "cards the door answered not-found are read here."),
    "reconcile._epic_lane_moves": (
        "Kept on Linear by name: the read door answers `history-unproved` for these epics' "
        "lane moves, because the console's store has never proved their lane history whole "
        "(DRE-9768's alarm shows the console's standing proof refusing every card it tried "
        "on 2026-12-06 and 2026-12-07). The store proves a card's history all at once or "
        "not at all, so asking for fewer moves would not help. This is the console's to "
        "fix."),
    "reconcile._busy_threads": (
        "Kept on Linear by name: the read door answers `thread-incomplete` for the sweep's "
        "look-ahead read of busy threads (`_door_busy_threads`, the `comments=\"all\"` "
        "read), which needs whole threads. The door serves a thread whole only after the "
        "console has marked it so, and some threads the console can never mark, by its own "
        "design. A smaller window would not serve the readers in a sweep pass. This is the "
        "console's to fix."),
    "reconcile._pull_request_card": (
        "Kept on Linear by name: the read door answers `pull-request` for a conflicted pull "
        "request's card. `reconcile.py --conflicts-only` runs in "
        "`.github/workflows/linear-sync.yml`'s `conflict-sweep` job on the merged pull "
        "request's own `pull_request` event, and on that event the door serves only the "
        "card the head branch names (`bureau_read`'s `CARD_BRANCH`), so every other "
        "conflicted pull request's card falls back. The job has to stay on that event."),
}

#: The automatic epic start's named reads (DRE-9942), kept on Linear by name
#: on DRE-9975 ahead of the code that makes them: each pending until DRE-9947
#: lands `epic_initiative.read`, and DRE-9948 lands `admission.read_between`.
#: Each reason, word for word. DRE-9975 kept a third, `mandate.read`, which
#: DRE-10263 removed with its read: the mandates are the read door's
#: `/mandates` now, the console's own record, and no Linear comment.
AUTO_START_CARD = "DRE-9975"
AUTO_START_KEPT = {
    "epic_initiative.read": (
        "Kept on Linear by name: the console's store holds cards, and a card's project and "
        "that project's initiatives are not on the card it holds. It reads the initiative of "
        "many epics in one request per 50 epics, for the automatic epic start's shadow and "
        "its replay (DRE-9942)."),
    "admission.read_between": (
        "Kept on Linear by name: the console does not serve the closed lanes (Done, "
        "Canceled) on the board, nor when a card closed, which DRE-9258 does not add. It "
        "reads every card open at some moment in the replay's window, 1,602 cards on "
        "2026-12-09, and only when the replay's result has changed (DRE-9942)."),
}

#: The sandbox-initiative step's read (DRE-10355), kept on Linear by name on
#: DRE-10506 ahead of the code that makes it: pending until DRE-10355 lands
#: `operator_do.sandbox_initiative`. The reason, word for word.
SANDBOX_CARD = "DRE-10355"
SANDBOX_KEPT = {
    "operator_do.sandbox_initiative": (
        "Kept on Linear by name: the console's store holds cards, and Linear's initiatives "
        "and their labels are not cards. It reads one initiative by its exact name and "
        "reads it back after the one initiativeUpdate it makes."),
}

#: The success reading's five reads (DRE-9960), kept on Linear by name on
#: DRE-10451 ahead of the code that makes them: each pending until DRE-10439
#: lands `scripts/ceo_identity_acts.py`'s three, DRE-10441 lands
#: `person_waits.read_day_moves` and DRE-10442 lands
#: `success_reading.read_completed`. Each reason, word for word.
SUCCESS_READING_CARD = "DRE-10451"
SUCCESS_READING_KEPT = {
    "ceo_identity_acts.read_comments": (
        "Kept on Linear by name: the console's store holds cards, and it serves no team-wide "
        "read of comments by the time they were made. It reads one Pacific day's comments "
        "once a day, for the count of acts by the CEO's identities (DRE-9960)."),
    "ceo_identity_acts.read_created": (
        "Kept on Linear by name: the console's store serves no team-wide read of cards by the "
        "time they were created, with their creator. It reads one Pacific day's new cards "
        "once a day, for the same count (DRE-9960)."),
    "ceo_identity_acts.read_history": (
        "Kept on Linear by name: the console's store does not hold a card's change history or "
        "who made each change. It reads one Pacific day's changes once a day, for the same "
        "count (DRE-9960)."),
    "person_waits.read_day_moves": (
        "Kept on Linear by name: it reads Linear's own history on purpose, never the read "
        "door's Linear copy `door_reads.linear_lane_history`, which DRE-9828 removes, and the "
        "console's store serves no team-wide read of the lane moves and label changes made in "
        "a day. It reads one Pacific day's moves once a day, for what waited on a person "
        "(DRE-9960)."),
    "success_reading.read_completed": (
        "Kept on Linear by name: the console does not serve the closed lanes (Done, "
        "Canceled), nor when a card closed. It reads one Pacific day's closed cards once a "
        "day, for the cards under a mandate that reached Done (DRE-9960)."),
}

#: Every row DRE-9551 names with its own identifier: 28 + 1 + 7.
LAST_SORT_KEPT = frozenset({*DOOR_KEPT, SHADOW_ROW, *COPY_ROWS})
#: The 53 rows DRE-9306 left waiting, which DRE-9551 sorted.
WAITING = frozenset({*DOOR_MOVING, *DOOR_KEPT, SHADOW_ROW})

#: The rows with no site yet, each admitted by its row alone (rule 2,
#: pending) until a later card lands its read: `_comment_look` reads through
#: `_fetch_thread` today (DRE-9310), DRE-9308 named the sweep's two kept
#: reads, DRE-9297's second card wrote the door's first five Linear copies,
#: DRE-9553 writes its last two, DRE-9681 lands the planning census's two
#: reads (DRE-9688), the two reader cards cut from DRE-9825 land the sweep's
#: four (DRE-9915), DRE-9947 and DRE-9948 land the automatic epic start's
#: three (DRE-9975), DRE-10355 lands the sandbox-initiative step's one
#: (DRE-10506), and DRE-10439, DRE-10441 and DRE-10442 land the success
#: reading's five (DRE-10451). Each is asserted pending only while the scan
#: finds no site of its name, so no reader card edits this file.
PENDING_ROWS = ("linear_ops._comment_look", *NEW_KEPT, *COPY_ROWS, *CENSUS_KEPT,
                *SWEEP_KEPT, *AUTO_START_KEPT, *SANDBOX_KEPT, *SUCCESS_READING_KEPT)
#: The sentence `_comment_look`'s reason carries while it is pending, and the
#: one DRE-9310 writes in its place when the look sends its own read.
LOOK_PENDING_SENTENCE = (
    "It reads through `_fetch_thread` with `door=False` today, so this row is pending: "
    "when part two moves `_fetch_thread`, the look keeps a read of its own under this "
    "name rather than moving with it.")
LOOK_OWN_READ_SENTENCE = (
    "It reads the thread in its own body, so its read stays on Linear when DRE-9310 "
    "moves `_fetch_thread` onto the read door's copy.")

QUERY = '"query($id: String!) { issue(id: $id) { id title } }"'
MUTATION = '"mutation($id: String!) { issueArchive(id: $id) { success } }"'

#: A throwaway `linear_ops`: the transport and its plumbing, in the real one's
#: shape — `_send` builds the `Request` with the key, `gql_paged` calls `gql`.
FAKE_OPS = '''
import urllib.request

API = "https://api.linear.app/graphql"


def api_key():
    return "lin_api_test"


def _send(payload):
    req = urllib.request.Request(API, data=payload,
                                 headers={"Authorization": api_key()})
    with urllib.request.urlopen(req) as resp:
        return resp.read()


def gql(query, variables=None):
    return _send(query.encode())


def gql_paged(query, variables=None):
    return [gql(query, variables)]


def get_issue(identifier):
    return gql("query($id: String!) { issue(id: $id) { id } }", {"id": identifier})
'''


# ── helpers ──────────────────────────────────────────────────────────────────


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")


def site_names(root: Path) -> set[str]:
    return set(clr.scan(root))


def tree(tmp_path: Path, files: dict[str, str], with_ops: bool = True) -> Path:
    if with_ops:
        files = {"scripts/linear_ops.py": FAKE_OPS, **files}
    write(tmp_path, files)
    return tmp_path


def ledger_text(names, kept: dict | None = None) -> str:
    rows = [{"caller": n, "class": "move", "reason": clr.DEFAULT_REASON, "card": None}
            for n in sorted(names)]
    for row in rows:
        if row["caller"] in (kept or {}):
            row.update(kept[row["caller"]])
    return json.dumps({"schema": clr.SCHEMA, "reads": rows}, indent=2) + "\n"


def git(root: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True, env=env).stdout


def commit_all(root: Path, message: str = "change") -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", message)


def init_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    return root


def run_check(root: Path, base: str | None = None) -> tuple[int, str]:
    argv = [sys.executable, str(SCRIPT), "--root", str(root)]
    if base:
        argv += ["--base", base]
    done = subprocess.run(argv, capture_output=True, text=True, cwd=root)
    return done.returncode, done.stdout + done.stderr


def summary(out: str) -> tuple[int, ...]:
    m = SUMMARY.search(out)
    assert m, f"no summary line in:\n{out}"
    return tuple(int(x) for x in m.groups())


def listed_repo(tmp_path: Path, files: dict[str, str] | None = None) -> Path:
    """A throwaway repo on `main` whose ledger lists every site it holds."""
    root = init_repo(tmp_path / "repo")
    tree(root, files or {})
    (root / "config").mkdir(exist_ok=True)
    (root / clr.LEDGER).write_text(ledger_text(site_names(root)))
    commit_all(root, "base")
    return root


# ── this repo's own ledger ───────────────────────────────────────────────────


def _rows(path: Path = LEDGER) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema"] == "linear-direct-reads/1"
    return {row["caller"]: row for row in data["reads"]}


#: Every row a build or reader card removes with its read: DRE-9306's 40,
#: and DRE-9551's 24 less the ones a reader card kept by name.
REMOVED_BY_A_MOVE = frozenset({*MOVING, *DOOR_MOVING} - set(READER_KEPT))


@pytest.fixture(params=["as it stands", "with every moving row removed"])
def rows(request) -> dict[str, dict]:
    """The ledger, and the ledger as it stands once DRE-9297's build cards and
    DRE-9299's reader cards have removed every row they move: a fact about a
    row one of them removes holds only while that row stands, so no build or
    reader card edits a test here."""
    rows = _rows()
    if request.param == "as it stands":
        return rows
    return {caller: row for caller, row in rows.items() if caller not in REMOVED_BY_A_MOVE}


#: The eleven rows that were `kept` before the sort, which it leaves as they are.
KEPT_BEFORE_THE_SORT = frozenset(
    {"plan_initiative_context.fetch", *WRITE_READ_ROWS, *VIEWER_ROWS})

#: The sentence each combined read's row gains, and where (DRE-9172).
VIEWER_HALVES = {
    "hygiene.linear": (
        "Its two viewer reads, hygiene_green_light.pipeline_user and "
        "hygiene_triage's pipeline_user, stay on Linear under DRE-9172 when the "
        "rest moves."),
    "linear_ops._fetch_thread": (
        "Its viewer half, the viewer { id } it reads beside the card's comments, "
        "stays on Linear under DRE-9172 when the card half moves, through viewer_id."),
    "agent_task_snapshot._from_linear": (
        "Its viewer half, the viewer { id } it reads beside the card, stays on "
        "Linear under DRE-9172 when the card half moves, through linear_ops.viewer_id."),
}


def _sorted_row(caller: str) -> dict:
    """The row DRE-9306's and DRE-9551's tables give `caller`: its class, its
    card, and its reason — the four children rows' docstring reason first, then
    the sort's sentence, then a viewer half, then the new-caller sentence."""
    if caller in READER_KEPT:
        klass, (card, sentence) = "kept", READER_KEPT[caller]
    elif caller in MOVING:
        read, mover = MOVING[caller]
        klass, card, sentence = "move", None, MOVE_SENTENCE.format(card=mover, read=read)
    elif caller in KEPT_BY_NAME or caller in NEW_KEPT:
        why = KEPT_BY_NAME.get(caller) or NEW_KEPT[caller]
        klass, card, sentence = "kept", SORT_CARD, KEPT_SENTENCE.format(reason=why)
    elif caller in DOOR_MOVING:
        reads, mover = DOOR_MOVING[caller]
        klass, card, sentence = "move", None, door_move_sentence(reads, mover)
    elif caller in DOOR_KEPT:
        klass, card = "kept", LAST_SORT_CARD
        sentence = DOOR_KEPT_SENTENCE.format(what=DOOR_KEPT[caller])
        if caller in DOOR_KEPT_EXTENDED:
            sentence = sentence.removesuffix(".") + DOOR_KEPT_EXTENDED[caller][1]
    elif caller == SHADOW_ROW:
        klass, card, sentence = "kept", LAST_SORT_CARD, SHADOW_SENTENCE
    else:
        klass, card = "kept", LAST_SORT_CARD
        sentence = COPY_SENTENCE.format(read=COPY_ROWS[caller])
    parts = [sentence]
    if caller in CHILDREN_ROWS:
        parts.append(CHILDREN_REASON)
    if caller in VIEWER_HALVES:
        parts.append(VIEWER_HALVES[caller])
    if clr.calls_into(caller):
        parts.append(clr.NEW_CALLER_SENTENCE)
    return {"caller": caller, "class": klass, "reason": " ".join(parts), "card": card}


def _site_or_pending(sites: dict, caller: str):
    """The scan's site, or for a pending row the function it names, or None
    when the row names a function no file defines yet."""
    if caller in sites:
        return sites[caller]
    path = "scripts/" + caller.split(".")[0] + ".py"
    if not (ROOT / path).is_file():
        return None
    for node in ast.walk(ast.parse((ROOT / path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.FunctionDef) and node.name == caller.split(".")[-1]:
            return clr.Site(caller, path, node.lineno)
    return None


def _assert_pending_rows(out: str, sites: dict, rows: dict) -> None:
    """Each row of `PENDING_ROWS` is pending while the scan finds no site of
    its name, and listed once it does: never pending, counted kept where its
    row is kept."""
    found, listed, kept, pending, new, gone = summary(out)
    assert (new, gone) == (0, 0), out
    assert found == listed, out
    lines = out.splitlines()
    for caller in PENDING_ROWS:
        assert caller in rows, caller
        line = f"linear-reads-check: pending {caller}"
        if caller in sites:
            assert line not in lines, caller
        else:
            assert line in lines, caller
    assert pending == sum(1 for caller in PENDING_ROWS if caller not in sites), out
    assert kept == sum(1 for caller, row in rows.items()
                       if row["class"] == "kept" and caller in sites), out


def test_the_check_passes_on_this_branch_and_prints_its_summary():
    code, out = run_check(ROOT)
    assert code == 0, out
    _assert_pending_rows(out, clr.scan(ROOT), _rows())


def test_the_ledger_lists_every_site_the_scan_finds_and_nothing_else():
    sites = clr.scan(ROOT)
    rows = _rows()
    assert set(rows) == set(sites) | {c for c in PENDING_ROWS if c not in sites}
    assert set(PENDING_ROWS) <= set(rows)


def test_the_sort_holds_the_132_move_rows_it_still_names_once_each():
    tables = (MOVING, KEPT_BY_NAME, WAITING)
    assert [len(t) for t in tables] == [40, 39, 53]
    names = [caller for table in tables for caller in table]
    assert len(set(names)) == 132
    assert not {"operator_do.read_card", "operator_agent_apply.blockers"} & set(names)
    assert not set(names) & (set(NEW_KEPT) | set(COPY_ROWS) | KEPT_BEFORE_THE_SORT)
    assert {read for read, _ in MOVING.values()} <= {
        "board", "cards", "dependents", "search", "workflow-states"}


def test_the_last_sort_holds_the_58_move_rows_once_each_and_the_two_new_copies():
    tables = (DOOR_MOVING, DOOR_KEPT, (SHADOW_ROW,), COPY_ROWS)
    assert [len(t) for t in tables] == [24, 28, 1, 7]
    names = [caller for table in tables for caller in table]
    assert len(names) == len(set(names)) == 60
    assert set(names) - set(NEW_COPY_ROWS) == WAITING | (set(COPY_ROWS) - set(NEW_COPY_ROWS))
    assert len(LAST_SORT_KEPT) == 36
    assert set(UNSERVED_HERE) <= set(DOOR_KEPT)
    assert {read for reads, _ in DOOR_MOVING.values() for read in reads} == {
        "children", "lane-history"}
    assert {card for _, card in DOOR_MOVING.values()} == {
        "DRE-9554", "DRE-9555", "DRE-9556", "DRE-9557", "DRE-9558"}
    assert set(COPY_ROWS.values()) == {"board", "cards", "dependents", "search",
                                       "workflow-states", "children", "lane-history"}


def test_every_sorted_row_carries_its_tables_class_card_and_reason(rows):
    for caller in [*MOVING, *KEPT_BY_NAME, *WAITING, *NEW_KEPT, *COPY_ROWS]:
        if caller in REMOVED_BY_A_MOVE and caller not in rows:
            continue  # its build or reader card removed it with its read
        assert rows.get(caller) == _sorted_row(caller), caller


def test_the_ledgers_other_rows_are_the_eleven_kept_before_the_sort(rows):
    sorted_rows = {*MOVING, *KEPT_BY_NAME, *WAITING, *NEW_KEPT, *COPY_ROWS}
    # The census's two rows, the sweep's four, the automatic start's two, the
    # sandbox-initiative step's one and the success reading's five came after
    # both sorts, each a table of its own.
    tables = (CENSUS_KEPT, SWEEP_KEPT, AUTO_START_KEPT, SANDBOX_KEPT, SUCCESS_READING_KEPT)
    for table in tables:
        assert set(table) <= set(rows)
        assert not set(table) & (sorted_rows | KEPT_BEFORE_THE_SORT)
    assert len({c for table in tables for c in table}) == sum(len(t) for t in tables)
    assert (set(rows) - sorted_rows - set(CENSUS_KEPT) - set(SWEEP_KEPT)
            - set(AUTO_START_KEPT) - set(SANDBOX_KEPT) - set(SUCCESS_READING_KEPT)
            == KEPT_BEFORE_THE_SORT)
    assert len(KEPT_BEFORE_THE_SORT) == 11
    for caller in KEPT_BEFORE_THE_SORT:
        assert rows[caller]["class"] == "kept", caller
        assert clr.DEFAULT_REASON not in rows[caller]["reason"], caller


def test_the_ledger_holds_126_rows_24_moving_and_103_kept_until_a_reader_removes_one(rows):
    # The 112 rows at `76c935e` and the two new copy rows, less the two kept
    # rows DRE-9730 removed with their functions; each reader card of DRE-9299
    # removes the moving rows it moves, and no other row. The census's two
    # kept rows (DRE-9688), the sweep's four (DRE-9915), the automatic start's
    # two (DRE-9975, less the `mandate.read` DRE-10263 removed), the
    # sandbox-initiative step's one (DRE-10506) and the success reading's five
    # (DRE-10451) are counted on top, each a table of its own. The name holds
    # the totals this body asserts: 112 + 14 rows, 24 moving, 88 + 1 + 14 kept.
    assert len(SWEEP_KEPT) == 4
    assert len(AUTO_START_KEPT) == 2
    assert len(SANDBOX_KEPT) == 1
    assert len(SUCCESS_READING_KEPT) == 5
    assert len(DOOR_MOVING) == 24
    after_the_sorts = (len(CENSUS_KEPT) + len(SWEEP_KEPT) + len(AUTO_START_KEPT)
                       + len(SANDBOX_KEPT) + len(SUCCESS_READING_KEPT))
    assert 112 + after_the_sorts == 126
    assert len(set(rows) | set(DOOR_MOVING)) == 112 + after_the_sorts
    assert not set(rows) & set(MOVING)
    moving = {caller for caller, row in rows.items() if row["class"] == "move"}
    assert moving == (set(DOOR_MOVING) - set(READER_KEPT)) & set(rows)
    kept = {caller for caller, row in rows.items() if row["class"] == "kept"}
    assert len(kept) == 88 + len(READER_KEPT) + after_the_sorts
    assert len(kept) == 103
    assert {c for c in kept if rows[c]["card"] == LAST_SORT_CARD} == LAST_SORT_KEPT
    assert {c for c in kept if rows[c]["card"] == CENSUS_CARD} == set(CENSUS_KEPT)
    assert {c for c in kept if rows[c]["card"] == SWEEP_CARD} == set(SWEEP_KEPT)
    assert {c for c in kept if rows[c]["card"] == AUTO_START_CARD} == set(AUTO_START_KEPT)
    assert {c for c in kept if rows[c]["card"] == SANDBOX_CARD} == set(SANDBOX_KEPT)
    assert ({c for c in kept if rows[c]["card"] == SUCCESS_READING_CARD}
            == set(SUCCESS_READING_KEPT))
    # The 54 kept at `76c935e` less DRE-9730's two, which the last sort leaves
    # as they were, the moving rows a reader card kept by name, the census's
    # two, the sweep's four, the automatic start's two, the
    # sandbox-initiative step's one and the success reading's five.
    assert kept - LAST_SORT_KEPT == {*KEPT_BY_NAME, *NEW_KEPT, *KEPT_BEFORE_THE_SORT,
                                     *READER_KEPT, *CENSUS_KEPT, *SWEEP_KEPT,
                                     *AUTO_START_KEPT, *SANDBOX_KEPT,
                                     *SUCCESS_READING_KEPT}
    assert len(kept - LAST_SORT_KEPT) == 52 + len(READER_KEPT) + after_the_sorts


def test_every_kept_row_of_the_sort_names_this_card_and_opens_kept_on_linear(rows):
    for caller in [*KEPT_BY_NAME, *NEW_KEPT]:
        row = rows[caller]
        assert (row["class"], row["card"]) == ("kept", SORT_CARD), caller
        assert row["reason"].startswith("Kept on Linear by name: "), caller


def test_no_row_waits_for_the_console_any_more(rows):
    for caller, row in rows.items():
        assert WAITING_OPENING not in row["reason"], caller
        assert "Waits for the console" not in row["reason"], caller


def test_every_row_the_door_now_answers_names_its_reader_card_while_it_stands(rows):
    for caller, (reads, mover) in DOOR_MOVING.items():
        if caller not in rows or caller in READER_KEPT:
            continue  # its reader card removed it with its read, or kept it by name
        row = rows[caller]
        assert (row["class"], row["card"]) == ("move", None), caller
        assert row["reason"].startswith(door_move_sentence(reads, mover)), caller
        assert clr.STAYS_MARK not in row["reason"], caller
    assert door_move_sentence(CHILDREN, "DRE-9558") == (
        "Moves onto the read door under DRE-9558: the door's `children` read answers it whole.")
    assert door_move_sentence(BOTH, "DRE-9557") == (
        "Moves onto the read door under DRE-9557: the door's `children` and `lane-history` "
        "reads answer it whole.")


def test_a_moving_row_its_reader_card_kept_names_that_card_and_opens_kept_on_linear(rows):
    for caller, (card, reason) in READER_KEPT.items():
        assert caller in DOOR_MOVING and DOOR_MOVING[caller][1] == card, caller
        assert rows[caller] == {"caller": caller, "class": "kept", "card": card,
                                "reason": reason}, caller
        assert reason.startswith("Kept on Linear by name: the console does not serve "), caller


def test_every_row_the_door_does_not_answer_is_kept_by_name_on_this_card(rows):
    for caller, what in DOOR_KEPT.items():
        row = rows[caller]
        assert (row["class"], row["card"]) == ("kept", LAST_SORT_CARD), caller
        closing = ", and " if caller in DOOR_KEPT_EXTENDED else "."
        assert row["reason"].startswith(
            f"Kept on Linear by name: the console does not serve {what}, which DRE-9258 "
            "does not add" + closing), caller
    shadow = rows[SHADOW_ROW]
    assert shadow == {"caller": SHADOW_ROW, "class": "kept", "card": LAST_SORT_CARD,
                      "reason": SHADOW_SENTENCE}


def test_the_three_reads_the_door_does_not_serve_this_repo_are_kept_word_for_word(rows):
    assert rows["epic_cap._paged"]["reason"] == (
        "Kept on Linear by name: the console does not serve the whole team's board to every "
        "repo, not only to steward repos, which DRE-9258 does not add.")
    for caller in ("planner_allowance.held_line", "reconcile._recent_urgent_moves"):
        assert rows[caller]["reason"] == (
            "Kept on Linear by name: the console does not serve the whole workspace's comment "
            "search to every repo, not only to steward repos, nor a repo-scope comment search "
            "it has proved whole (this repo's answers `thread-unproved`), which DRE-9258 does "
            "not add."), caller
    for caller in UNSERVED_HERE:
        assert (rows[caller]["class"], rows[caller]["card"]) == ("kept", LAST_SORT_CARD)


def test_the_door_copy_rows_are_kept_until_dre_9828_in_the_cards_words(rows):
    # DRE-9915: the epic brings the fallbacks to zero and removes nothing, and
    # some readers read a copy on purpose — DRE-9828 removes the fallback.
    for caller, read in COPY_ROWS.items():
        assert rows[caller] == {"caller": caller, "class": "kept", "card": LAST_SORT_CARD,
                                "reason": COPY_SENTENCE.format(read=read)}, caller
    assert COPY_SENTENCE.format(read="cards") == (
        "Kept on Linear by name until DRE-9828: the read door's Linear copy of its `cards` "
        "read. A reader moved onto the door reads it when the door cannot answer, and its "
        "run names that in a read-fallback: line. A reader may also read it on purpose, "
        "where it needs Linear's own answer, and names no fallback. DRE-9828 removes the "
        "fallback, and names each read made on purpose before the copy goes.")
    for caller, row in rows.items():
        assert "DRE-9179" not in json.dumps(row), caller


def test_the_sweeps_four_named_reads_are_kept_by_name_word_for_word(rows):
    # DRE-9915 lands the rows alone; the two reader cards cut from DRE-9825
    # then land the four functions they name and touch no row, so each reads
    # pending until then.
    assert set(SWEEP_KEPT) == set(SWEEP_CAUSES)
    sites = clr.scan(ROOT)
    for caller, reason in SWEEP_KEPT.items():
        assert rows[caller] == {"caller": caller, "class": "kept", "card": SWEEP_CARD,
                                "reason": reason}, caller
        assert reason.startswith(SORT_OPENINGS[1]), caller
        assert f"`{SWEEP_CAUSES[caller]}`" in reason, caller
        assert caller in PENDING_ROWS, caller
        site = _site_or_pending(sites, caller)
        if site:
            # A function that lands carries no docstring reason of its own.
            assert clr.stays_reason(ROOT, site) is None, caller
    assert not any(row["class"] == "move" for row in _rows().values())
    callers = [row["caller"] for row in json.loads(LEDGER.read_text(encoding="utf-8"))["reads"]]
    assert callers == sorted(callers)


def test_the_planning_censuss_two_reads_are_kept_by_name_word_for_word(rows):
    # DRE-9688 lands the rows alone; DRE-9681 then lands the two functions they
    # name and touches no row, so each reads pending until then.
    for caller, reason in CENSUS_KEPT.items():
        assert rows[caller] == {"caller": caller, "class": "kept", "card": CENSUS_CARD,
                                "reason": reason}, caller
        assert reason.startswith("Kept on Linear by name: the console does not serve "), caller
        assert reason.startswith(SORT_OPENINGS), caller
        assert caller in PENDING_ROWS, caller
    callers = [row["caller"] for row in json.loads(LEDGER.read_text(encoding="utf-8"))["reads"]]
    assert callers == sorted(callers)
    assert set(CENSUS_KEPT) <= set(callers)


def test_the_automatic_starts_two_named_reads_are_kept_by_name_word_for_word(rows):
    # DRE-9975 lands the rows alone; DRE-9947 and DRE-9948 then land the
    # functions they name and touch no row, so each reads pending until then.
    assert set(AUTO_START_KEPT) == {"epic_initiative.read", "admission.read_between"}
    for caller, reason in AUTO_START_KEPT.items():
        assert rows[caller] == {"caller": caller, "class": "kept", "card": AUTO_START_CARD,
                                "reason": reason}, caller
        assert reason.startswith(SORT_OPENINGS[1]), caller
        assert reason.endswith("(DRE-9942)."), caller
        assert caller in PENDING_ROWS, caller
    callers = [row["caller"] for row in json.loads(LEDGER.read_text(encoding="utf-8"))["reads"]]
    assert callers == sorted(callers)
    assert set(AUTO_START_KEPT) <= set(callers)


def test_the_sandbox_initiative_steps_read_is_kept_by_name_word_for_word(rows):
    # DRE-10506 lands the row alone; DRE-10355 then lands the function it
    # names and touches no row, so it reads pending until then.
    assert set(SANDBOX_KEPT) == {"operator_do.sandbox_initiative"}
    for caller, reason in SANDBOX_KEPT.items():
        assert rows[caller] == {"caller": caller, "class": "kept", "card": SANDBOX_CARD,
                                "reason": reason}, caller
        assert reason.startswith(SORT_OPENINGS[1]), caller
        assert caller in PENDING_ROWS, caller
    callers = [row["caller"] for row in json.loads(LEDGER.read_text(encoding="utf-8"))["reads"]]
    assert callers == sorted(callers)
    assert set(SANDBOX_KEPT) <= set(callers)


def test_the_success_readings_five_named_reads_are_kept_by_name_word_for_word(rows):
    # DRE-10451 lands the rows alone; DRE-10439, DRE-10441 and DRE-10442 then
    # land the functions they name and touch no row, so each reads pending
    # until then.
    assert set(SUCCESS_READING_KEPT) == {
        "ceo_identity_acts.read_comments", "ceo_identity_acts.read_created",
        "ceo_identity_acts.read_history", "person_waits.read_day_moves",
        "success_reading.read_completed"}
    for caller, reason in SUCCESS_READING_KEPT.items():
        assert rows[caller] == {"caller": caller, "class": "kept",
                                "card": SUCCESS_READING_CARD, "reason": reason}, caller
        assert reason.startswith(SORT_OPENINGS[1]), caller
        assert reason.endswith("(DRE-9960)."), caller
        assert caller in PENDING_ROWS, caller
    callers = [row["caller"] for row in json.loads(LEDGER.read_text(encoding="utf-8"))["reads"]]
    assert callers == sorted(callers)
    assert set(SUCCESS_READING_KEPT) <= set(callers)


def test_the_mandates_are_no_linear_read_any_more(rows):
    """DRE-10263: `mandate.read` reads the console's record through the read
    door's `/mandates`, so the ledger holds no row for it and the scan finds
    no Linear site of that name — the sweep's `linear-read:` lines never
    name `site=mandate.read` again."""
    assert "mandate.read" not in rows
    assert "mandate.read" not in clr.scan(ROOT)


def test_the_three_door_served_test_files_assert_no_waiting_reason():
    for name in ("test_repair_door_served_reads.py", "test_reconcile_door_served_reads.py",
                 "test_proof_sweep_door_served_reads.py"):
        text = (ROOT / "tests" / name).read_text(encoding="utf-8")
        assert "Waits for the console" not in text, name


def test_no_row_is_kept_without_a_card_no_reason_is_empty_and_none_is_unsorted(rows):
    for caller, row in rows.items():
        assert set(row) == {"caller", "class", "reason", "card"}, caller
        assert row["reason"].strip(), caller
        assert row["class"] in ("move", "kept"), caller
        if row["class"] == "kept":
            assert row["card"], caller
        assert clr.DEFAULT_REASON not in row["reason"], caller


def test_every_row_carries_the_class_and_card_it_was_sorted_or_kept_with(rows):
    for caller, row in rows.items():
        if caller == "plan_initiative_context.fetch":
            assert row == {"caller": caller, "class": "kept", "card": THIS_CARD,
                           "reason": clr.KEPT_FETCH_REASON}
        elif caller in WRITE_READ_ROWS:
            assert (row["class"], row["card"]) == ("kept", WRITE_READ_CARD), caller
        elif caller in VIEWER_ROWS:
            assert (row["class"], row["card"]) == ("kept", VIEWER_CARD), caller
        elif caller in CENSUS_KEPT:
            assert (row["class"], row["card"]) == ("kept", CENSUS_CARD), caller
        elif caller in SWEEP_KEPT:
            assert (row["class"], row["card"]) == ("kept", SWEEP_CARD), caller
        elif caller in AUTO_START_KEPT:
            assert (row["class"], row["card"]) == ("kept", AUTO_START_CARD), caller
        elif caller in SANDBOX_KEPT:
            assert (row["class"], row["card"]) == ("kept", SANDBOX_CARD), caller
        elif caller in SUCCESS_READING_KEPT:
            assert (row["class"], row["card"]) == ("kept", SUCCESS_READING_CARD), caller
        else:
            expected = _sorted_row(caller)
            assert (row["class"], row["card"]) == (expected["class"], expected["card"]), caller


def test_a_writes_own_reads_are_kept_because_the_store_trails_linear():
    # DRE-9171's six reads, as the scan names them: `_card_look`'s read is
    # its inner `landed`. `_comment_look` reads through `_fetch_thread`, every
    # thread read's site, so its row is pending until it sends its own.
    sites = clr.scan(ROOT)
    rows = _rows()
    assert "linear_ops._card_look" not in sites
    for caller in WRITE_READ_ROWS:
        reason = rows[caller]["reason"]
        assert reason.startswith(clr.stays_reason(ROOT, _site_or_pending(sites, caller))), caller
        assert "store trails Linear" in reason, caller
        assert ("decides a write" in reason) != ("confirms a write" in reason), caller
        assert reason.endswith(" " + clr.NEW_CALLER_SENTENCE), caller


def _assert_the_comment_look(rows: dict, sites: dict) -> None:
    """Kept by name either way. While the scan finds no site of its name, its
    reason says it reads through `_fetch_thread` and is pending; once the scan
    finds one, it no longer calls itself pending."""
    look = rows["linear_ops._comment_look"]
    assert (look["class"], look["card"]) == ("kept", WRITE_READ_CARD)
    if "linear_ops._comment_look" in sites:
        assert "pending" not in look["reason"]
    else:
        assert "`_fetch_thread`" in look["reason"] and "`door=False`" in look["reason"]
        assert "a read of its own under this name" in look["reason"]
    if "linear_ops._fetch_thread" in rows:
        assert rows["linear_ops._fetch_thread"]["class"] == "move"


def test_the_comment_look_is_kept_by_name_though_it_reads_through_the_thread_site(rows):
    # Part two moving `_fetch_thread` must leave the look a live read of its own.
    _assert_the_comment_look(rows, clr.scan(ROOT))


def test_a_keys_who_am_i_reads_are_kept_because_only_linear_can_say():
    rows = _rows()
    for caller in VIEWER_ROWS:
        reason = rows[caller]["reason"]
        assert "only Linear can say who a key is" in reason or \
            "only Linear can say what a key has left" in reason, caller
        assert "store holds the console's own key" in reason, caller
    assert "what a key has left" in rows["planner_allowance.read"]["reason"]
    # viewer_id keeps its docstring's opening and the sentence DRE-9164 ends it with.
    viewer = rows["linear_ops.viewer_id"]["reason"]
    assert viewer.startswith(
        "It stays on Linear (DRE-8898): authorship is judged against this "
        "process's own key, and the door's viewer is the console's. ")
    assert viewer.endswith(" " + clr.NEW_CALLER_SENTENCE)


def test_a_combined_reads_viewer_half_follows_the_sorts_sentence(rows):
    for caller, sentence in VIEWER_HALVES.items():
        if caller not in rows:
            continue  # its build card removed it with its read
        row = rows[caller]
        expected = _sorted_row(caller)
        assert (row["class"], row["card"]) == (expected["class"], expected["card"]), caller
        opening = expected["reason"].split(" " + sentence)[0]
        if caller == "agent_task_snapshot._from_linear":
            expected = f"{opening} {sentence}"
        else:
            expected = f"{opening} {sentence} {clr.NEW_CALLER_SENTENCE}"
        assert row["reason"] == expected, caller
        assert opening.startswith(("Moves onto the read door under ",
                                   "Kept on Linear by name: ")), caller
    assert "hygiene.linear" in rows
    # Hygiene is kept on this card, and its viewer sentence still follows the sort's.
    assert rows["hygiene.linear"]["reason"].startswith(
        "Kept on Linear by name: the console does not serve a card's forward relations, "
        "which DRE-9258 does not add. Its two viewer reads, ")
    # Hygiene's two viewer reads ride on its one sender's row, never their own.
    assert not any("pipeline_user" in caller for caller in rows)


def test_kept_fetch_reason_is_the_cards_words():
    assert clr.KEPT_FETCH_REASON == (
        "Downloads an approved design file from Linear's upload host with the "
        "pipeline's Linear key. The console's store holds no file bytes, so only "
        "Linear can serve it.")


#: The openings a row with no docstring reason may carry.
SORT_OPENINGS = ("Moves onto the read door under ", "Kept on Linear by name: ",
                 "Kept on Linear by name until DRE-9828: ")


def test_every_reason_opens_with_its_docstring_reason_or_one_of_the_sorts(rows):
    sites = clr.scan(ROOT)
    stays = 0
    for caller, row in rows.items():
        if caller == "plan_initiative_context.fetch":
            assert row["reason"] == clr.KEPT_FETCH_REASON
            continue
        site = _site_or_pending(sites, caller)
        own = clr.stays_reason(ROOT, site) if site else None
        if own:
            stays += 1
            assert own.startswith(clr.STAYS_MARK)
            assert row["reason"].startswith(own), caller
        else:
            assert row["reason"].startswith(SORT_OPENINGS), caller
    # get_issue, _clobbered_terminal_state, find_open, find_open_prefix,
    # viewer_id, `landed` (the look `_card_look` returns) and the pending
    # `_comment_look` carry the mark. The four children reads no longer do:
    # DRE-9551 moves them, so their rows open with the moving sentence.
    assert stays == 7
    assert clr.DEFAULT_REASON == "Not yet moved to the door; part two of the switch-off decides."


def test_rows_other_code_calls_end_with_the_new_caller_sentence_and_no_other_row_does(rows):
    sentence = "A new caller of this function is not a new read site."
    assert clr.NEW_CALLER_SENTENCE == sentence
    for caller, row in rows.items():
        if caller.startswith("linear_ops.") or caller == "hygiene.linear":
            assert row["reason"].endswith(" " + sentence), caller
            assert row["reason"].count(sentence) == 1, caller
        else:
            assert sentence not in row["reason"], caller
    assert "hygiene.linear" in rows


def test_a_linear_ops_row_without_a_docstring_reason_is_its_sentence_then_the_new_caller_one(rows):
    for caller in ("linear_ops.comment_count", "linear_ops.lane_history",
                   "linear_ops.add_label"):
        if caller not in rows:
            continue  # its build or reader card removed it with its read
        assert rows[caller]["reason"].endswith(
            ". " + clr.NEW_CALLER_SENTENCE), caller
        assert rows[caller]["reason"] == _sorted_row(caller)["reason"], caller
    assert "linear_ops.add_label" in rows


def test_the_ledger_names_the_shapes_the_card_names(rows):
    for caller in NAMED_ROWS + ("plan_initiative_context.fetch",):
        if caller in REMOVED_BY_A_MOVE and caller not in rows:
            continue  # its build card removed it with its read
        assert caller in rows, caller


def test_the_children_rows_move_and_say_dre_8898_kept_them_in_the_past(rows):
    sites = clr.scan(ROOT)
    for caller in CHILDREN_ROWS:
        if caller not in rows:
            continue  # DRE-9555 removed it with its read
        reason = rows[caller]["reason"]
        sentence = door_move_sentence(CHILDREN, "DRE-9555")
        assert reason == f"{sentence} {CHILDREN_REASON} {clr.NEW_CALLER_SENTENCE}", caller
        assert "It stays on Linear" not in reason, caller
        assert "store holds a card's children" in reason, caller
        # The function's own docstring says the same, so the ledger and the
        # code tell one story: no `It stays on Linear (DRE-8898)` reason.
        assert clr.stays_reason(ROOT, sites[caller]) is None, caller
        doc = getattr(linear_ops, caller.split(".")[-1]).__doc__ or ""
        assert CHILDREN_DOC in " ".join(doc.split()), caller


def test_the_ledgers_only_workflow_row_is_the_alarms_while_it_stands(rows):
    assert [c for c in rows if "#" in c] in ([ALARM_ROW], [])
    assert ALARM_ROW in MOVING


def test_this_repos_workflows_hold_a_read_site_only_while_the_alarms_row_stands():
    sites = clr.scan_workflows(ROOT)
    expected = [(ALARM_ROW, ".github/workflows/alarm-repair.yml", 302)]
    assert [(s.name, s.path, s.line) for s in sites] == (
        expected if ALARM_ROW in _rows() else [])


# ── transport 1: a call of gql / gql_paged, whatever it is read off ──────────


def test_a_query_through_linear_ops_gql_is_a_site_and_a_mutation_is_not(tmp_path):
    root = tree(tmp_path, {
        "scripts/reader.py": f"""
            import linear_ops

            def look(card):
                return linear_ops.gql({QUERY}, {{"id": card}})

            def archive(card):
                return linear_ops.gql({MUTATION}, {{"id": card}})

            def every_card():
                return linear_ops.gql_paged("{{ issues {{ nodes {{ id }} }} }}")
        """})
    names = site_names(root)
    assert {"reader.look", "reader.every_card"} <= names
    assert "reader.archive" not in names


def test_gql_or_linear_ops_gql_is_a_site(tmp_path):
    root = tree(tmp_path, {
        "scripts/picker.py": f"""
            import linear_ops

            def block(card, *, gql=None):
                return (gql or linear_ops.gql)({QUERY}, {{"id": card}})

            def chosen(card, gql=None):
                return (gql if gql else linear_ops.gql)({QUERY}, {{"id": card}})

            def block_write(card, *, gql=None):
                return (gql or linear_ops.gql)({MUTATION}, {{"id": card}})

            def chosen_write(card, gql=None):
                return (gql if gql else linear_ops.gql)({MUTATION}, {{"id": card}})
        """})
    names = site_names(root)
    assert {"picker.block", "picker.chosen"} <= names
    assert not {"picker.block_write", "picker.chosen_write"} & names


SPELLINGS = {
    "scripts/spellings.py": """
        import linear_ops

        def by_param(lops, card):
            return lops.gql({doc}, {{"id": card}})

        def by_ops(ops):
            return ops.gql_paged({doc})

        class Replacements:
            def __init__(self, lops):
                self.lops = lops

            def _card(self, card):
                return self.lops.gql({doc}, {{"id": card}})
    """,
    "scripts/aliased.py": """
        import linear_ops as lops

        def collect(card):
            return lops.gql({doc}, {{"id": card}})
    """,
}


def _spellings(doc: str) -> dict[str, str]:
    return {k: v.replace("{doc}", doc).replace("{{", "{").replace("}}", "}")
            for k, v in SPELLINGS.items()}


def test_the_module_under_any_other_name_is_a_transport(tmp_path):
    root = listed_repo(tmp_path)
    write(root, _spellings(QUERY))
    code, out = run_check(root)
    assert code == 1, out
    for name, rel in (("spellings.by_param", "scripts/spellings.py"),
                      ("spellings.by_ops", "scripts/spellings.py"),
                      ("spellings._card", "scripts/spellings.py"),
                      ("aliased.collect", "scripts/aliased.py")):
        assert re.search(rf"^linear-reads-check: new {re.escape(name)} — {rel}:\d+$", out, re.M), out
    assert "Replacements" not in out


def test_the_same_spellings_sending_a_mutation_are_not_sites(tmp_path):
    root = tree(tmp_path, _spellings(MUTATION))
    names = site_names(root)
    assert not {n for n in names if n.split(".")[0] in ("spellings", "aliased")}


def test_a_document_the_check_cannot_resolve_counts_as_a_read(tmp_path):
    root = tree(tmp_path, {
        "scripts/handed.py": f"""
            import linear_ops

            def send(doc, variables=None):
                return linear_ops.gql(doc, variables)

            def built(n):
                return linear_ops.gql(make_query(n))

            def placeholder(op):
                return linear_ops.gql(f"{{op}} {{{{ viewer {{{{ id }}}} }}}}")

            WRITE = {MUTATION}
            READ = {QUERY}

            def constant_write(card):
                return linear_ops.gql(WRITE, {{"id": card}})

            def constant_read(card):
                return linear_ops.gql(READ, {{"id": card}})

            def local_write(card):
                doc = {MUTATION}
                return linear_ops.gql(doc, {{"id": card}})
        """})
    names = site_names(root)
    assert {"handed.send", "handed.built", "handed.placeholder", "handed.constant_read"} <= names
    assert not {"handed.constant_write", "handed.local_write"} & names


#: Every spelling the critic sent on review of #1494 that the first scanner
#: missed, plus their neighbors. `{doc}` is the document each one sends.
RESOLVED_SPELLINGS = """
    import functools
    import subprocess
    from functools import partial
    from urllib.request import urlopen

    import linear_ops
    import linear_ops as lo
    from linear_ops import gql as q
    from linear_ops import gql_paged as pages

    SEND = linear_ops.gql
    HOST = "api.linear" + ".app"
    URL = "https://" + HOST + "/graphql"

    def aliased_import(card):
        return q({doc}, {{"id": card}})

    def aliased_paged():
        return pages({doc})

    def assigned_alias(card):
        run = linear_ops.gql
        return run({doc}, {{"id": card}})

    def module_alias(card):
        return SEND({doc}, {{"id": card}})

    def default_alias(card, *, send=lo.gql_paged):
        return send({doc}, {{"id": card}})

    def partial_call():
        return functools.partial(linear_ops.gql, {doc})()

    def partial_bound(card):
        ask = partial(lo.gql)
        return ask({doc}, {{"id": card}})

    def getattr_call(card):
        return getattr(linear_ops, "gql")({doc}, {{"id": card}})

    def subscript_call(card):
        return vars(linear_ops)["gql_paged"]({doc}, {{"id": card}})
"""


def _resolved(doc: str) -> dict[str, str]:
    return {"scripts/resolved.py": RESOLVED_SPELLINGS.replace("{doc}", doc)
            .replace("{{", "{").replace("}}", "}")}


RESOLVED_SITES = {f"resolved.{n}" for n in (
    "aliased_import", "aliased_paged", "assigned_alias", "module_alias",
    "default_alias", "partial_call", "partial_bound", "getattr_call",
    "subscript_call")}


def test_an_aliased_assigned_partial_or_getattr_transport_is_a_site(tmp_path):
    names = site_names(tree(tmp_path, _resolved(QUERY)))
    assert RESOLVED_SITES <= names, sorted(RESOLVED_SITES - names)


def test_the_same_resolved_spellings_sending_a_mutation_are_not_sites(tmp_path):
    names = site_names(tree(tmp_path, _resolved(MUTATION)))
    assert not {n for n in names if n.startswith("resolved.")}, sorted(names)


def test_an_aliased_import_is_refused_as_new_by_the_check(tmp_path):
    root = listed_repo(tmp_path)
    write(root, {"scripts/a.py": f"""
        from linear_ops import gql as q

        def peek():
            return q({QUERY})
    """})
    code, out = run_check(root)
    assert code == 1, out
    assert re.search(r"^linear-reads-check: new a\.peek — scripts/a\.py:5$", out, re.M), out


def test_a_getattr_off_linear_ops_by_a_name_the_check_cannot_read_is_a_site(tmp_path):
    root = tree(tmp_path, {"scripts/dynamic.py": """
        import linear_ops

        def by_name(which, doc):
            return getattr(linear_ops, which)(doc)

        def door(lops):
            via_door = getattr(lops, "card_via_door", None)
            return via_door("DRE-1") if via_door else None
    """})
    names = site_names(root)
    assert "dynamic.by_name" in names
    assert "dynamic.door" not in names


def test_anything_aimed_at_linears_host_is_a_site_however_it_is_sent(tmp_path):
    root = tree(tmp_path, {"scripts/raw.py": """
        import os
        import subprocess
        from urllib.request import urlopen

        import linear_ops

        HOST = "api.linear" + ".app"
        URL = "https://api.linear.app/graphql"
        _LINEAR_API_HOST = "api.linear.app"

        def curl_literal():
            return subprocess.run(["curl", "-s", "https://api.linear.app/graphql",
                                   "-d", '{"query":"{ viewer { id } }"}'])

        def curl_constant():
            return subprocess.run(["curl", "-s", URL], check=True)

        def curl_linear_ops_api():
            return subprocess.check_output(["curl", "-s", linear_ops.API])

        def shell():
            return os.system("curl -s https://api.linear.app/graphql")

        def built_host():
            return urlopen("https://" + HOST + "/graphql")

        def built_locally():
            host = "api.linear" + ".app"
            return urlopen(f"https://{host}/graphql")

        def other_client(session):
            return session.post("https://api.linear.app/graphql", json={})

        def classify(line):
            '''A log line naming api.linear.app is a Linear fault.'''
            return _LINEAR_API_HOST in line

        def elsewhere():
            return subprocess.run(["curl", "-s", "https://example.com/graphql"])
    """})
    names = site_names(root)
    expected = {f"raw.{n}" for n in (
        "curl_literal", "curl_constant", "curl_linear_ops_api", "shell",
        "built_host", "built_locally", "other_client")}
    assert expected <= names, sorted(expected - names)
    assert not {"raw.classify", "raw.elsewhere", "raw.<module>"} & names, sorted(names)
    assert not {"linear_ops.<module>", "linear_ops._send"} & names


def test_a_function_patched_in_as_gql_is_plumbing_and_a_closure_over_gql_is_a_site(tmp_path):
    root = tree(tmp_path, {"scripts/seam.py": f"""
        import linear_ops

        def counting():
            real = linear_ops.gql

            def counted(query, variables=None):
                return real(query, variables)

            linear_ops.gql = counted
            try:
                return linear_ops.gql({QUERY})
            finally:
                linear_ops.gql = real

        def forwarding():
            real = linear_ops.gql

            def forward(query):
                return real(query)
            return forward
    """})
    names = site_names(root)
    assert {"seam.counting", "seam.forward"} <= names
    assert not {"seam.counted", "seam.forwarding"} & names


def test_a_message_naming_the_endpoint_by_its_constant_is_not_a_site_and_a_literal_is(tmp_path):
    root = tree(tmp_path, {
        "scripts/linear_ops.py": FAKE_OPS + '''

def _refusal():
    return RuntimeError(f"linear error from {API}: refused, no request sent")
''',
        "scripts/loud.py": """
            def complain():
                raise RuntimeError("could not reach https://api.linear.app/graphql")
        """})
    names = site_names(root)
    assert "linear_ops._refusal" not in names
    assert "loud.complain" in names


def test_an_inner_function_is_named_by_its_own_name(tmp_path):
    root = tree(tmp_path, {
        "scripts/hygiene.py": """
            def read_only_linear(gql):
                def linear(query, variables=None):
                    return gql(query, variables)
                return linear
        """})
    names = site_names(root)
    assert "hygiene.linear" in names
    assert "hygiene.read_only_linear" not in names


# ── transports 2 and 3: a request aimed at Linear, or carrying its key ───────


def test_a_request_to_linear_ops_api_or_the_host_is_a_site(tmp_path):
    root = tree(tmp_path, {
        "scripts/identities.py": """
            import json
            import urllib.request
            from urllib.request import Request, urlopen

            import linear_ops

            VIEWER_QUERY = "{ viewer { id name admin } }"

            def viewer_of(key):
                payload = json.dumps({"query": VIEWER_QUERY}).encode()
                req = urllib.request.Request(linear_ops.API, data=payload,
                                             headers={"Authorization": key})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    return json.loads(resp.read())

            def by_host(key):
                req = Request("https://api.linear.app/graphql", data=b"{}",
                              headers={"Authorization": key})
                return urlopen(req)

            def elsewhere(key):
                req = urllib.request.Request("https://example.com/graphql", data=b"{}",
                                             headers={"Authorization": key})
                return urllib.request.urlopen(req)
        """})
    names = site_names(root)
    assert {"identities.viewer_of", "identities.by_host"} <= names
    assert "identities.elsewhere" not in names
    assert not {"linear_ops.gql", "linear_ops.gql_paged", "linear_ops._send"} & names


def test_a_request_carrying_the_linear_key_is_a_site_whatever_its_url(tmp_path):
    root = tree(tmp_path, {
        "scripts/designs.py": """
            import urllib.request

            import linear_ops

            def fetch_inline(url):
                request = urllib.request.Request(
                    url, headers={"Authorization": linear_ops.api_key()})
                with urllib.request.urlopen(request, timeout=60) as resp:
                    return resp.read()

            def fetch(url, dest, *, opener=None):
                key = linear_ops.api_key()
                request = urllib.request.Request(url, headers={"Authorization": key})
                opener = opener or urllib.request.build_opener().open
                with opener(request, timeout=60) as resp:
                    return resp.read()

            def keyless(url):
                request = urllib.request.Request(url)
                with urllib.request.urlopen(request) as resp:
                    return resp.read()
        """})
    names = site_names(root)
    assert {"designs.fetch_inline", "designs.fetch"} <= names
    assert "designs.keyless" not in names
    assert "linear_ops._send" not in names


# ── a new caller of a listed site ────────────────────────────────────────────


def test_a_new_caller_of_a_listed_site_is_not_a_finding(tmp_path):
    root = listed_repo(tmp_path, {
        "scripts/hygiene.py": """
            def read_only_linear(gql):
                def linear(query, variables=None):
                    return gql(query, variables)
                return linear
        """})
    assert {"linear_ops.get_issue", "hygiene.linear"} <= site_names(root)
    write(root, {
        "scripts/new_reader.py": """
            import linear_ops

            def title(card):
                return linear_ops.get_issue(card)["title"]
        """,
        "scripts/hygiene_new_leg.py": """
            def check(ctx):
                return ctx.linear("query { issues { nodes { id } } }")
        """})
    code, out = run_check(root)
    assert code == 0, out
    assert "linear-reads-check: new" not in out


# ── which files the scan walks ───────────────────────────────────────────────


def test_the_scan_walks_scripts_recursively_and_names_a_nested_file_by_its_path(tmp_path):
    board = """
        def board_states(gql):
            return gql("query { workflowStates { nodes { id name } } }")
    """
    root = tree(tmp_path, {
        "scripts/lane_contract.py": board,
        "scripts/harness/scenarios/lane_contract.py": board,
        # Never read: neither parses, so reading one would raise.
        "scripts/__pycache__/stale.py": "def board_states(gql:\n",
        "scripts/harness/__pycache__/stale.py": "def board_states(gql:\n",
        "tests/test_reader.py": "def board_states(gql:\n",
    }, with_ops=False)
    assert site_names(root) == {"lane_contract.board_states",
                                "harness.scenarios.lane_contract.board_states"}


def test_a_nested_site_name_can_never_equal_a_top_level_one():
    assert clr.module_name(Path("lane_contract.py")) == "lane_contract"
    assert clr.module_name(Path("harness/scenarios/lane_contract.py")) == \
        "harness.scenarios.lane_contract"


# ── transport 6: a workflow step ─────────────────────────────────────────────

WORKFLOW = """
name: Throwaway
on: push
jobs:
  sweep:
    runs-on: ubuntu-latest
    steps:
      - name: Ask Linear by hand
        run: |
          curl -s https://api.linear.app/graphql -d '{"query":"{ viewer { id } }"}'
      - name: Inline read
        run: |
          python3 - <<'PY'
          import linear_ops
          print(linear_ops.gql("query { viewer { id } }"))
          PY
      - name: Inline write
        run: |
          python3 - <<'PY'
          import linear_ops
          linear_ops.gql("mutation { issueArchive(id: \\"x\\") { success } }")
          PY
      - name: Run a script
        run: python3 scripts/linear_ops.py get DRE-1
"""


def test_a_workflow_run_block_that_talks_to_linear_is_a_site(tmp_path):
    write(tmp_path, {".github/workflows/throwaway.yml": WORKFLOW})
    sites = {s.name: s for s in clr.scan_workflows(tmp_path)}
    assert set(sites) == {"throwaway.yml#sweep/Ask Linear by hand",
                          "throwaway.yml#sweep/Inline read"}
    assert sites["throwaway.yml#sweep/Ask Linear by hand"].path == \
        ".github/workflows/throwaway.yml"
    assert sites["throwaway.yml#sweep/Ask Linear by hand"].line == 10


INLINE_WORKFLOW = """
name: Inline
on: push
env:
  LINEAR_GRAPHQL: https://api.linear.app/graphql
jobs:
  sweep:
    runs-on: ubuntu-latest
    env:
      ENDPOINT: https://api.linear.app/graphql
    steps:
      - name: Script step
        uses: actions/github-script@v7
        with:
          script: |
            const r = await fetch("https://api.linear.app/graphql", {method: "POST"});
      - name: Env-held URL
        env:
          URL: https://api.linear.app/graphql
        run: |
          curl -s "$URL" -d '{"query":"{ viewer { id } }"}'
      - name: Elsewhere
        uses: actions/github-script@v7
        with:
          script: |
            const r = await fetch("https://example.com/graphql");
"""


def test_a_workflow_step_talks_to_linear_through_with_or_env_too(tmp_path):
    write(tmp_path, {".github/workflows/inline.yml": INLINE_WORKFLOW})
    sites = {s.name: s for s in clr.scan_workflows(tmp_path)}
    assert set(sites) == {"inline.yml#env", "inline.yml#sweep/env",
                          "inline.yml#sweep/Script step",
                          "inline.yml#sweep/Env-held URL"}
    assert sites["inline.yml#sweep/Script step"].line == 16
    assert sites["inline.yml#sweep/Env-held URL"].line == 19
    assert sites["inline.yml#env"].line == 5
    assert sites["inline.yml#sweep/env"].line == 10


# ── the four ledger rules, over throwaway git repositories ───────────────────

READER = f"""
    import linear_ops

    def look(card):
        return linear_ops.gql({QUERY}, {{"id": card}})
"""


def feature(root: Path) -> None:
    git(root, "checkout", "-q", "-b", "feature")


def set_ledger(root: Path, names, kept=None) -> None:
    (root / clr.LEDGER).write_text(ledger_text(names, kept))


def test_a_row_added_beside_its_new_site_fails_as_new(tmp_path):
    root = listed_repo(tmp_path)
    feature(root)
    write(root, {"scripts/reader.py": READER})
    set_ledger(root, site_names(root))
    commit_all(root)
    code, out = run_check(root, "main")
    assert code == 1, out
    assert re.search(r"^linear-reads-check: new reader\.look — scripts/reader\.py:5$", out, re.M)


def test_a_row_alone_is_pending_and_the_site_lands_on_a_base_that_holds_it(tmp_path):
    root = listed_repo(tmp_path)
    feature(root)
    set_ledger(root, site_names(root) | {"reader.look"})
    commit_all(root, "the row alone")
    code, out = run_check(root, "main")
    assert code == 0, out
    assert "linear-reads-check: pending reader.look" in out.splitlines()
    assert summary(out)[3] == 1
    git(root, "checkout", "-q", "main")
    git(root, "merge", "-q", "--ff-only", "feature")
    git(root, "checkout", "-q", "-b", "the-site")
    write(root, {"scripts/reader.py": READER})
    commit_all(root, "the site")
    code, out = run_check(root, "main")
    assert code == 0, out
    assert summary(out)[3:] == (0, 0, 0)


def test_a_rename_in_one_change_fails_as_new(tmp_path):
    root = listed_repo(tmp_path, {"scripts/reader.py": READER})
    feature(root)
    write(root, {"scripts/reader.py": READER.replace("def look", "def peek")})
    names = (site_names(root) - {"reader.look"}) | {"reader.peek"}
    set_ledger(root, names)
    commit_all(root, "rename")
    code, out = run_check(root, "main")
    assert code == 1, out
    assert re.search(r"^linear-reads-check: new reader\.peek — ", out, re.M)


def test_deleting_a_site_with_its_row_passes_and_without_it_fails_as_gone(tmp_path):
    root = listed_repo(tmp_path, {"scripts/reader.py": READER})
    feature(root)
    (root / "scripts" / "reader.py").unlink()
    commit_all(root, "delete the site, keep the row")
    code, out = run_check(root, "main")
    assert code == 1, out
    assert "linear-reads-check: gone reader.look" in out.splitlines()
    set_ledger(root, site_names(root))
    commit_all(root, "and its row")
    code, out = run_check(root, "main")
    assert code == 0, out
    assert summary(out)[5] == 0


def test_removing_the_row_of_a_site_that_stays_fails_as_new(tmp_path):
    root = listed_repo(tmp_path, {"scripts/reader.py": READER})
    feature(root)
    set_ledger(root, site_names(root) - {"reader.look"})
    commit_all(root, "drop the row")
    code, out = run_check(root, "main")
    assert code == 1, out
    assert re.search(r"^linear-reads-check: new reader\.look — scripts/reader\.py:5$", out, re.M)


def test_no_ledger_at_the_merge_base_is_judged_against_the_heads(tmp_path):
    root = init_repo(tmp_path / "repo")
    tree(root, {"scripts/reader.py": READER})
    commit_all(root, "before the ledger")
    base = git(root, "rev-parse", "HEAD").strip()
    feature(root)
    (root / "config").mkdir()
    set_ledger(root, site_names(root))
    commit_all(root, "the ledger")
    code, out = run_check(root, "main")
    assert code == 0, out
    assert (f"linear-reads-check: no ledger at the merge base {base[:7]} — judged "
            "against the head's ledger") in out.splitlines()


def test_a_head_with_no_ledger_fails(tmp_path):
    root = listed_repo(tmp_path)
    feature(root)
    (root / clr.LEDGER).unlink()
    commit_all(root, "drop the ledger")
    code, out = run_check(root, "main")
    assert code == 1, out
    assert summary(out)


@pytest.mark.parametrize("row", [
    {"class": "kept", "card": None, "reason": "The store cannot serve it."},
    {"class": "kept", "card": "DRE-1", "reason": ""},
    {"class": "kept", "card": "DRE-1", "reason": "   "},
])
def test_a_kept_row_without_a_card_or_a_reason_fails(tmp_path, row):
    root = listed_repo(tmp_path)
    feature(root)
    set_ledger(root, site_names(root), kept={"linear_ops.get_issue": row})
    commit_all(root, "keep it")
    code, out = run_check(root, "main")
    assert code == 1, out
    assert "linear-reads-check: invalid linear_ops.get_issue" in out


def test_a_well_formed_kept_row_passes(tmp_path):
    root = listed_repo(tmp_path)
    feature(root)
    set_ledger(root, site_names(root), kept={"linear_ops.get_issue": {
        "class": "kept", "card": "DRE-1", "reason": "Decides a write."}})
    commit_all(root, "keep it")
    code, out = run_check(root, "main")
    assert code == 0, out
    assert summary(out)[2] == 1


def test_with_no_base_the_merge_base_is_head(tmp_path):
    root = listed_repo(tmp_path)
    code, out = run_check(root)
    assert code == 0, out
    assert "no ledger at the merge base" not in out


# ── a throwaway copy of this repo's scripts ──────────────────────────────────


@pytest.fixture(scope="module")
def real_copy(tmp_path_factory):
    root = init_repo(tmp_path_factory.mktemp("real") / "repo")
    shutil.copytree(ROOT / "scripts", root / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / ".github" / "workflows", root / ".github" / "workflows")
    (root / "config").mkdir()
    shutil.copy(LEDGER, root / clr.LEDGER)
    commit_all(root, "a copy of this repo's reads")
    return root


@pytest.fixture
def scripts_copy(real_copy, tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(real_copy, root)
    return root


@pytest.mark.parametrize("doc,expected", [(QUERY, 1), (MUTATION, 0)])
def test_a_new_function_in_a_copy_of_the_scripts(scripts_copy, doc, expected):
    write(scripts_copy, {"scripts/brand_new_reader.py": f"""
        import linear_ops

        def peek(card):
            return linear_ops.gql({doc}, {{"id": card}})
    """})
    code, out = run_check(scripts_copy)
    assert code == expected, out
    new = [l for l in out.splitlines() if l.startswith("linear-reads-check: new ")]
    if expected:
        assert new == ["linear-reads-check: new brand_new_reader.peek — "
                       "scripts/brand_new_reader.py:5"]
    else:
        assert new == []


def test_a_new_caller_in_a_copy_of_the_scripts_is_not_a_finding(scripts_copy):
    write(scripts_copy, {
        "scripts/brand_new_caller.py": """
            import linear_ops

            def title(card):
                return linear_ops.get_issue(card)["title"]
        """,
        "scripts/hygiene_brand_new.py": """
            def leg(ctx):
                return ctx.linear("query { issues { nodes { id } } }")
        """})
    code, out = run_check(scripts_copy)
    assert code == 0, out
    assert "linear-reads-check: new" not in out


def _give_its_own_read(path: Path, function: str) -> None:
    """Have `function` in `path` send Linear a read in its own body, right
    after its docstring, as the card that lands its read will."""
    text = path.read_text(encoding="utf-8")
    node = next(n for n in ast.walk(ast.parse(text))
                if isinstance(n, ast.FunctionDef) and n.name == function)
    lines = text.splitlines(keepends=True)
    indent = " " * node.body[0].col_offset
    lines.insert(node.body[0].end_lineno, f'{indent}gql("query {{ viewer {{ id }} }}")\n')
    path.write_text("".join(lines), encoding="utf-8")


def test_the_comment_look_sending_its_own_read_is_listed_kept_and_no_longer_pending(
        scripts_copy):
    # DRE-9310 gives the look a read of its own and rewrites the one sentence
    # of its reason that calls it pending; it edits no test in this file.
    _give_its_own_read(scripts_copy / "scripts" / "linear_ops.py", "_comment_look")
    ledger = scripts_copy / clr.LEDGER
    data = json.loads(ledger.read_text(encoding="utf-8"))
    for row in data["reads"]:
        if row["caller"] == "linear_ops._comment_look":
            # Pending until DRE-9310 rewrites the sentence; after it, the row
            # already carries the look's own read.
            assert (LOOK_PENDING_SENTENCE in row["reason"]) != (
                LOOK_OWN_READ_SENTENCE in row["reason"])
            row["reason"] = row["reason"].replace(LOOK_PENDING_SENTENCE, LOOK_OWN_READ_SENTENCE)
    ledger.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    code, out = run_check(scripts_copy)
    assert code == 0, out
    sites = clr.scan(scripts_copy)
    rows = _rows(ledger)
    assert "linear_ops._comment_look" in sites
    assert "linear-reads-check: pending linear_ops._comment_look" not in out.splitlines()
    _assert_pending_rows(out, sites, rows)
    _assert_the_comment_look(rows, sites)


def test_the_sweeps_two_kept_reads_landing_are_listed_kept_and_no_longer_pending(scripts_copy):
    # DRE-9308 gives each read the function its row names; it edits no test here.
    with (scripts_copy / "scripts" / "reconcile.py").open("a", encoding="utf-8") as f:
        f.write(textwrap.dedent('''


            def _live_queued_card(identifier):
                return linear_ops.gql("query($id: String!) { issue(id: $id) { id } }",
                                      {"id": identifier})


            def _unrouted_watchdog_cards():
                return linear_ops.gql_paged("query { issues { nodes { id } } }")
        '''))
    code, out = run_check(scripts_copy)
    assert code == 0, out
    sites = clr.scan(scripts_copy)
    assert set(NEW_KEPT) <= set(sites)
    for caller in NEW_KEPT:
        assert f"linear-reads-check: pending {caller}" not in out.splitlines()
    _assert_pending_rows(out, sites, _rows(scripts_copy / clr.LEDGER))


def test_the_doors_two_new_copies_landing_are_listed_kept_and_no_longer_pending(scripts_copy):
    # DRE-9553 lands each copy under the name its row gives; it edits no test here.
    with (scripts_copy / "scripts" / "door_reads.py").open("a", encoding="utf-8") as f:
        f.write(textwrap.dedent('''


            def linear_children(identifier, *, lops=None):
                return linear_ops.gql("query($id: String!) { issue(id: $id) { id } }",
                                      {"id": identifier})


            def linear_lane_history(identifier, *, lops=None):
                return linear_ops.gql("query($id: String!) { issue(id: $id) { id } }",
                                      {"id": identifier})
        '''))
    code, out = run_check(scripts_copy)
    assert code == 0, out
    sites = clr.scan(scripts_copy)
    assert set(NEW_COPY_ROWS) <= set(sites)
    for caller in NEW_COPY_ROWS:
        assert f"linear-reads-check: pending {caller}" not in out.splitlines()
    rows = _rows(scripts_copy / clr.LEDGER)
    _assert_pending_rows(out, sites, rows)
    found, listed, kept, pending, new, gone = summary(out)
    assert kept == sum(1 for caller, row in rows.items()
                       if row["class"] == "kept" and caller in sites)
    assert all(rows[caller]["class"] == "kept" for caller in NEW_COPY_ROWS)


# ── the CI job ───────────────────────────────────────────────────────────────


def _job() -> dict:
    jobs = yaml.safe_load(TESTS_YML.read_text(encoding="utf-8"))["jobs"]
    assert "linear-reads-check" in jobs
    return jobs["linear-reads-check"]


def test_the_job_is_named_unnarrowed_and_carries_no_job_level_if():
    job = _job()
    assert job["name"] == "linear reads check"
    assert "if" not in job
    assert "continue-on-error" not in job
    for step in job["steps"]:
        assert "if" not in step and "continue-on-error" not in step, step


def test_the_job_checks_out_full_history():
    checkout = [s for s in _job()["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkout) == 1
    assert checkout[0]["with"]["fetch-depth"] == 0


def test_the_job_passes_base_only_on_a_pull_request_through_env():
    runs = [s for s in _job()["steps"] if "check_linear_reads.py" in str(s.get("run", ""))]
    assert len(runs) == 1
    step = runs[0]
    assert step["env"]["BASE_REF"] == "${{ github.base_ref }}"
    run = step["run"]
    assert "${{" not in run
    assert re.search(r'if \[ -n "\$BASE_REF" \]', run)
    assert '--base "origin/$BASE_REF"' in run
    assert re.search(r"^\s*python3 scripts/check_linear_reads\.py\s*$", run, re.M)


def test_the_jobs_comment_says_the_gate_the_runs_that_refuse_nothing_and_the_scope():
    text = TESTS_YML.read_text(encoding="utf-8")
    at = text.index("  linear-reads-check:")
    comment = []
    for line in reversed(text[:at].splitlines()):
        if not line.strip().startswith("#"):
            break
        comment.append(line.strip().lstrip("#").strip())
    said = " ".join(reversed(comment))
    assert "pull-request run is the gate" in said
    assert "refuse nothing" in said
    assert "this repo alone" in said


# ── proof reach and the docstring ────────────────────────────────────────────


def test_proof_reach_declares_the_tag():
    lines = json.loads(PROOF_REACH.read_text(encoding="utf-8"))["log_lines"]
    rows = [r for r in lines if r["tag"] == "linear-reads-check:"]
    assert len(rows) == 1
    assert rows[0]["printed_by"] == "scripts/check_linear_reads.py"
    assert rows[0]["constant"] == "TAG"
    assert clr.TAG == "linear-reads-check:"


def test_the_module_docstring_says_what_the_card_asks():
    doc = " ".join(clr.__doc__.split())
    for phrase in (
        "innermost function or method",
        "`groom_verify._card`",
        "`hygiene.linear`",
        "`lops`", "`ops`", "`self.lops`",
        "`plan_initiative_context.fetch`",
        "`api_key()`",
        "plumbing is not a site",
        "`<workflow file>#<job id>/<step name>`",
        "`__pycache__` skipped",
        "`harness.scenarios.lane_contract.board_states`",
        "SCOPE: THIS REPO ALONE",
        "agent-bureau's scripts and workflows are not scanned",
        "A NEW CALLER OF A LISTED SITE IS NOT A FINDING",
        "A Linear write is allowed",
        "THE LEDGER IS READ AT THE MERGE BASE",
        "Listed.", "Pending.", "Gone.", "No ledger at the merge base",
    ):
        assert phrase in doc, phrase
