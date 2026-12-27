#!/usr/bin/env python3
"""Should the medic retry this failed run? (DRE-2954, stdlib only.)

`medic.yml` re-runs a failed run once, for a transient infrastructure flake.
`dead_run.py` counts a card's deaths and, when a cap is spent, PARKS the card
for a human. Both are right on their own, and until this module nothing joined
them — so on 2026-09-01 they contradicted each other inside a minute:

    16:36  DRE-2937's second turn-cap death spends the `turn-exhaustion-requeue`
           cap. The card is parked in the queue with `needs-human`: "this card
           does not fit inside one run; split it".
    16:37  the medic re-runs the FIRST dead run as attempt 2. The card returns
           to In Progress and a third ~$16 build starts on a card the pipeline
           itself declared unbuildable thirty seconds earlier.
    16:48  an operator kills it by hand.

The park says stop; the retry says go; the retry won. Two rules close it, and
this module is where the medic asks them:

  1. **THE CARD IS PARKED.** A card carrying `needs-human`, or sitting in
     the queue lane — `Queued`, or the lane it replaces (`QUEUE_LANES`,
     DRE-6745) — with a `held-for-human` receipt NEWER than the run, is a card a
     person now owns. Nothing may dispatch at it — that is already the rule the
     reconcile sweep and `agent-fix.yml` both obey, and the medic was the one
     door left open.
  2. **THE DEATH WAS TURN EXHAUSTION.** A turn-cap death is deterministic on
     the card's SIZE. Re-running the same run with the same parameters cannot
     succeed, so it is not a transient failure at all: it belongs to the
     dead-run cap's path (which already classifies it — DRE-2312/DRE-2931) and
     nowhere else. Exactly the rule DRE-1921 wrote for a rate-limited critic —
     do not retry into the same wall.

  3. **THE MACHINE RAN OUT OF MEMORY TWICE IN ONE RUN** (DRE-4847, rewritten
     by DRE-8239). A run the kernel killed at the runner's memory limit —
     `##[error]Process completed with exit code 137.`, read by
     `out_of_memory.from_log` off the same log — keeps the medic's one retry
     for its FIRST kill, on any runner, and is refused a rerun for its
     second. "First" is counted per run, not by attempt number: on attempt 2
     the medic reads attempt 1's failed log (`--prior-log`) with the same
     reader, so a kill that follows a cancellation keeps its retry
     (`RULE_OUT_OF_MEMORY_FIRST`, which medic.yml's `retry` job admits on
     attempt 2), and a kill that follows a kill is refused. Attempt 3 or
     later is never retried. DRE-4847 retried only a light runner's first
     kill; DRE-8239 dropped that because a 4 GB heavy runner's kill is not
     deterministic — on 10-27 and 10-28 a plain re-run of the refused jobs
     passed every time, on the same class of machine — and a refused retry
     cost a stall of hours where a wasted one costs one CI run. The receipt
     names the machine off the Jobs API (`--jobs`), then the log.

  4. **THE DEFAULT BRANCH HAS MOVED PAST THE RUN** (DRE-6882). A failed `push`
     run on the default branch whose commit is no longer that branch's tip is
     not retried: the commit is no longer the branch's tip, so a rerun's
     result, red or green, says nothing about `main` — on 2026-10-10 the
     retry of a red agent-bureau `main` run finished red ten minutes after the
     fix (#3618) had merged. medic.yml reads the tip (one call, only for such
     a run) and says the skip in its own run summary; it files no receipt and
     no failure card. DRE-10783 widened the rule to a `pull_request` run
     whose head repository is this one: its commit is no longer its head
     BRANCH's tip once the pull request has moved on — on 2026-12-14 the
     medic parked DeltaSolv's DRE-10544 over the red test-first commit of a
     pull request already at its next head. medic.yml reads that branch's
     tip, and reads it again after a diagnosis (`superseded`), so a head that
     lands during the diagnosis moves nothing on the card either. A commit
     still at the tip, a tip that could not be read (said as a warning), a
     fork's `pull_request` run, and every `schedule` or `workflow_dispatch`
     run keep the retry.

  5. **THE RETRY WOULD GO BACK ONTO THE SERVICE THAT FAILED IT** (DRE-8817).
     A failed or canceled job that had a hang (canceled at its own time
     limit), an out-of-memory kill or a lost runner is not retried while the
     column its run's workflow file reads (`runner_service.column_of`) still
     names the runner service it ran on, or while either is unknown —
     `RULE_FAILED_SERVICE`, asked after every refusal above and before a
     first kill's retry is admitted on attempt 2. GitHub evaluates `runs-on`
     again at re-run time, so a retry lands wherever the console's order
     rests; the medic asks once per failed attempt and never again, so its
     hold is final and the receipt says an operator re-runs it once the
     column names another service. medic.yml reads the run's workflow file,
     the Jobs API's answer for this attempt and each failed job's
     annotations; a read that fails keeps the retry with a `::warning::`,
     the way an unreadable card does, and a file that reads no single column
     keeps it too, saying why.

ONE RETRY PAST ATTEMPT 1 THAT IS NOT A REFUSAL — **A PLAN RUN THE TOKEN
RENEWAL KILLED IS RE-RUN ONCE** (DRE-9487). On 2026-12-01 agent-bureau `Agent
Plan` run 46696542091 (epic DRE-9339) died on attempt 2 because the console's
Claude token renewal revoked the token under its planner, and the run's
receipt step printed the `credential-rotation:` line
(`credential_rotation.in_log`), which says a re-run on the renewed token is
the remedy. The gate answered `retry=true`, and medic.yml's `retry` job still
declined attempt 2: the medic's one retry had been spent on attempt 1's
unrelated failure. So a rotation death of an `Agent Plan` run (the run's name,
compared without case) is `RULE_ROTATION` on attempt 1 or 2, which the `retry`
job admits on attempt 2, once per run: the card's thread carrying a
`plan_restart` receipt for the run with cause `credential-rotation` — which
the `retry` job posts after the rerun — spends it, read over the card's WHOLE
thread (`rotation_thread`). Every refusal above
outranks it. It needs the card read: with the card unread there is no receipt,
no `needs-human` and no `hand-built` to read, so the rule is not considered
and the warning says so. A `hand-built` card declines it as parked — that
label is read for this rule alone, and every other workflow on such a card
gets the answer it always got.

Rule 1 is for runs that START WORK (Stage 2 fix #23). A build, a fix or a plan
rerun is new agent work on a card a person has said stop to. A Linear Sync
rerun starts no agent: it finishes bookkeeping for work that already merged.
A Merge Gate rerun re-evaluates and merges only on critic APPROVE and green
CI, with one exception that IS agent work: on a conflicted PR its conflict arm
dispatches Agent Fix in conflict mode, and Agent Fix clears `needs-human` when
it starts. The gate's own wakes (CI completion, the critic's comment) already
do that on a held card, so exempting the rerun adds no path that did not exist;
it replays what the dead run would have done. On 2026-10-02 the card-done runs for DRE-5620 and DRE-5622 died on the
fleet's exhausted Linear quota, the gate refused them over a leftover
`needs-human` label, and the refusal receipt it posted landed after the
`🪦 limit-death` marker, which `limit_recovery.waiting()` reads as closing it.
The medic's own refusal took both cards off the path that brings a limit death
back. So the gate takes the failed workflow's name, and rule 1 applies to every
workflow except the ones `BOOKKEEPING_WORKFLOWS` names. An empty or unknown
name keeps rule 1: an unknown run is not evidence that the rerun starts no
agent work. Merge Gate is exempt by the CEO's decision of 2026-10-02 (about
17:37 PT, Stage 2 review item 44, M12): a `needs-human` hold does not block
merging.

Everything else keeps the retry it has always had. An infra error, a run that
died before the agent (`num_turns: 0`), a run with no execution record at all:
those are what the one retry is FOR, and this module must not take it away.

## Where each fact comes from

The two facts have different owners, and neither is inferred from the other
(`standards/console-honesty.md` rule 1):

  * **the park** is read from the CARD — its state, its labels, and the receipt
    `dead_run.decide()` wrote when the cap was spent;
  * **the death class** is read from the RUN. The medic holds no execution
    file, but it already fetches the failed run's log, and the agent-result
    gate prints that record into it (`execution_result.print_failure_detail`).
    `execution_from_log()` reconstructs it from there and hands it to
    `check_agent_result` — the shared predicate — rather than re-deriving an
    `is_error` test here. Re-deriving it is precisely how DRE-2695's
    turn-exhausted build run came to be reported as a model death.

A second witness for the death class comes free with the park read: the card's
own `turn-exhaustion-requeue` receipt from this run. It exists because
`gh run view --log-failed` can come back EMPTY — a 403, an outage — and an
empty log has always classified as `normal`, which means retry.

## The direction each unknown fails

  * **the card cannot be read** → RETRY. Fail-open on purpose. A retry into a
    dead Linear costs a cheap pre-agent death (DRE-2931 charges the card
    nothing for it), whereas a Linear blip that disabled every retry in the
    fleet would be a new stall of exactly the kind this pipeline exists to end.
    Rule 2 still holds without Linear, and rule 2 is the mechanism DRE-2937
    actually died of.
  * **the run carries no card** (the sweep, the test suite, the release gate)
    → RETRY, unchanged. There is no park to honour.

CLI:

    python3 medic_retry.py decide --branch <head-ref> --log <file> \
        [--run-started-at <iso>] [--workflow <failed workflow's name>] \
        [--failed-step <failed step's name>] \
        [--snapshot <file to leave the card read in>] \
        [--event <event>] [--head-sha <sha>] [--default-branch <name>] \
        [--tip-sha <the tip of the branch the rule reads>] \
        [--head-repository <a pull-request run's head repository>] \
        [--repository <this repository; $GITHUB_REPOSITORY>] \
        [--jobs <the Jobs API's answer for this attempt>] \
        [--prior-log <attempt 1's failed log>] \
        [--workflow-file <the run's workflow file at its head>] \
        [--annotations <each failed job's annotations>] \
        [--ci-runs-on <value>] [--short-runs-on <value>] [--long-runs-on <value>]
    python3 medic_retry.py superseded --event <event> --branch <head-ref> \
        --head-sha <sha> --tip-sha <the branch's tip> \
        [--default-branch <name>] [--head-repository <slug>] \
        [--repository <slug>] [--run-id <id>]
    python3 medic_retry.py failed-jobs --jobs <the Jobs API's answer>
    python3 medic_retry.py post --card <DRE-N> --rule <rule> --detail <text> \
        [--run-url <url>]
    python3 medic_retry.py diagnosis-target --branch <head-ref> \
        --workflow <failed workflow's name> --snapshot <file> \
        [--log <the failed run's log>] \
        [--head-sha <sha>] [--default-branch <name>]
    python3 medic_retry.py attempt-current --run-id <id> --attempt <n> \
        --repo <owner/name>
    python3 medic_retry.py restart-receipt --card <DRE-N> --run-id <id> \
        --attempt <n> --cause <credential-rotation|transient-infrastructure>
    python3 medic_retry.py repair-card --workflow <name> --head-sha <sha> \
        --branch <head-ref> --default-branch <name>
    python3 medic_retry.py failure-card-body --report <file> --workflow <name> \
        --branch <head-ref> --head-sha <sha> --run-url <url>
    python3 medic_retry.py notice-workflow-file --path <workflow file path> \
        --repo <slug>

`diagnosis-target` prints `kind`, `target` and `title` for the diagnosis job
and leaves the target card's facts in the snapshot file the agent reads (see
`diagnosis_target`). `repair-card` prints the open red-main repair card for the
run, or nothing, and exits 1 when the search did not answer; `failure-card-body`
prints the diagnosis the medic raises, criteria appended, which is also its
fallback card's description (DRE-6521, `failure_card_body`);
`notice-workflow-file` prints the workflow part of the medic's notice key
(DRE-7453, `notice_key`).

`attempt-current` (DRE-9487) prints `current=true` when the run's newest
attempt is still the failed one, and `current=false latest=<n|unread>`
otherwise — medic.yml asks it before either rerun of a plan run, so a run a
person or another medic run already re-ran is not re-run again
(`attempt_current`). `restart-receipt` posts `plan_restart`'s shared receipt on
the card once, after a rerun of a plan run (`restart_receipt`).

`superseded` (DRE-10783) prints `superseded=true|false` and `detail=<the
rule's sentence>` — medic.yml's `diagnose` job asks it after the verdict, so
a pull request that moved past the failed run during the diagnosis gets no
move, note or re-run on its card. A tip that was not read is
`superseded=false` with a `::warning::`.

`decide` prints four `key=value` lines for `$GITHUB_OUTPUT` — `retry`, `rule`,
`card`, `detail` — one line each, and exits 0 whatever it decides. `post`
composes the refusal through `pipeline_act.receipt()` and writes it to the
card: the body lives here, so the act composes here too, exactly as
`reconcile.py`'s ten sites do.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_agent_result  # noqa: E402
import credential_rotation  # noqa: E402
import dead_run  # noqa: E402
from lane_contract import QUEUE_LANES  # noqa: E402 — the park lane, under either name (DRE-6745)
import execution_result  # noqa: E402
import hold  # noqa: E402
import out_of_memory  # noqa: E402
import pipeline_act  # noqa: E402
import plan_restart  # noqa: E402
import private_fix  # noqa: E402 — the name of a titled run
from routing_verdict import HAND_BUILT_LABEL  # noqa: E402
import runner_service  # noqa: E402
import stream_watchdog  # noqa: E402

# The act this decision is announced as, and its idempotency key. The tag is
# the key every reader counts on (`tag in body`), so it lives here — in the
# module that composes the body — and is declared in config/pipeline-acts.json.
DECLINED_ACT = "retry-declined"
DECLINED_TAG = "medic-retry-declined"

# What decide() answers.
RETRY = "retry"
DECLINE = "decline"

# WHICH rule was applied, named on the receipt so the next operator reading the
# run knows it was a decision rather than a miss.
RULE_NONE = "none"
RULE_PARKED = "card-parked"
RULE_TURN_EXHAUSTION = "turn-exhaustion"
# DRE-3991. The THIRD rule: this run went silent and was stopped, and so did
# the last one on this card. The first stall keeps its retry — a stall really
# can be a passing blip in the network path — but a second in a row is not a
# blip, and a third build would be DRE-1921's loop wearing a new name.
RULE_STALLED_REPEAT = "stalled-no-stream-repeat"
# DRE-4847, rewritten by DRE-8239. The FOURTH rule: the machine ran out of
# memory a second time in the same run. The run's first kill keeps the medic's
# one retry on any runner — a suite whose peak sits near a 4 GB cap is killed
# on some runs and not others — and the second has spent it.
RULE_OUT_OF_MEMORY = "out-of-memory"
# DRE-8239. Not a refusal: the run's FIRST out-of-memory kill, retried. Named
# because medic.yml's `retry` job admits it on attempt 2 — the one case the
# medic retries past attempt 1 — and reads it off this rule.
RULE_OUT_OF_MEMORY_FIRST = "out-of-memory-first-kill"
# DRE-6851. The word of a rule that read a refused change set off the console's
# old pull-request save route. DRE-8021 deleted the route and the reader with
# it, so nothing hands `decide` a refusal now; the word stays because
# medic.yml's `refused_by_design` job and its diagnosis gates still name it.
RULE_REFUSED_BY_DESIGN = "refused-by-design"
# DRE-6882. The SIXTH rule: the run's commit is no longer the default branch's
# tip. On 2026-10-10 the retry of a failed agent-bureau `main` run finished red
# at 23:47 PT, ten minutes after the fix (#3618) had merged — a fresh red run
# on `main` for a commit that was no longer its tip. A rerun of a superseded
# commit says nothing about the branch, red or green; medic.yml says the skip
# in its own run summary, because a run on the default branch has no card.
# DRE-10783: the same string now covers a pull request's branch too — a
# same-repository `pull_request` run whose commit is no longer its head
# branch's tip. The name stays, because medic.yml's `retry_declined`,
# `superseded` and `diagnose` gates and the tests that pin them name it.
RULE_SUPERSEDED = "superseded-on-default"

# DRE-8817. The SEVENTH rule: a job hung, was killed out of memory or lost its
# runner on a service the column its run reads still names, so a retry would
# land back on it — GitHub evaluates `runs-on` again at re-run time.
RULE_FAILED_SERVICE = "failed-service-still-named"

# DRE-9487. Not a refusal: a plan run the token renewal killed, re-run once on
# the renewed token. Named because medic.yml's `retry` job admits it on
# attempt 2, beside a first kill, and posts the shared receipt after it.
RULE_ROTATION = "credential-rotation-rerun"

# The one workflow the rotation rule re-runs: the plan run's calling stub,
# "Agent Plan". Matched whole and without case, the way medic.yml's `==`
# compares it — a build run's rotation death is DRE-7802's wait, not a rerun.
PLAN_WORKFLOW = "agent plan"

# DRE-13625. Not a refusal either: a review or a tester's run that lost its
# sign-in, started again once. Named because medic.yml's `retry` job admits it
# past the reviewer-down back-off.
RULE_REVIEW = "review-sign-in-rerun"

# DRE-13625. The same run when it may not be started: it was started again once
# already, or the commit its pull request stands at could not be read. No other
# rule retries it.
RULE_REVIEW_LOST = "review-sign-in-lost"

# The only workflows that rule starts again, by the exact names of their calling
# stubs, compared the way PLAN_WORKFLOW is, but without a titled run's number. A
# list and never a pattern: nothing that releases, deploys or writes to a live
# system can come to match it.
REVIEW_WORKFLOWS = frozenset({"qa review", "verify"})

# The two events the superseded rule reads. A `push` run on the default branch
# (DRE-6882), and — DRE-10783 — a `pull_request` run whose head repository is
# this one: its commit is the pull request's own only until the branch moves
# on, and a test-first branch pushes a red commit by rule and then the commit
# that turns it green. A fork's `pull_request` run keeps the retry, because
# its branch cannot be read here. A `schedule` or `workflow_dispatch` run asks
# about the branch as it stood when it started, so it is not "behind"
# anything, and keeps the retry too.
SUPERSEDED_EVENT = "push"
SUPERSEDED_PR_EVENT = "pull_request"

# How much of a commit the sentence names — red_main_repair.SHA_CHARS's width.
SHORT_SHA = 12

# The park receipt's own marker — `dead_run.decide()`'s hold sentence, which
# both caps reach ("🚨 held-for-human (dead-run-requeue cap reached)" and
# "… (turn-exhaustion-requeue cap reached)"). Deliberately NOT the unlanded
# receipt's wording: `park_unlanded_comment()` says the park did not land, and
# a card that is not in the queue lane and carries no label is not parked.
# tests/test_medic_retry_honours_the_park.py pins this against a real
# `dead_run.decide()` hold, so a reword there fails at the diff.
HELD_RECEIPT_MARK = "held-for-human ("

# DRE-4366. The receipt a turn-cap death BEFORE implementation green writes:
# no retry, the card goes to Planning to be split. Beside the park marker
# because it is the same question one lane over — a card the pipeline has
# just decided not to retry is not the medic's to re-run a minute later.
# `dead_run`'s own constant, so a reword there cannot leave this matching a
# string nobody writes.
REPLAN_RECEIPT_MARK = dead_run.REPLAN_MARK

# DRE-6178. The receipt the dead-run cap writes when it hands a card to the
# planner instead of holding it — the same question as the replan receipt, so
# rule 3 reads both. `hold`'s own constant, never a copy.
DEAD_SPLIT_RECEIPT_MARK = hold.DEAD_SPLIT_MARK

# The lane those receipts send the card to.
REPLAN_STATE = "Planning"

# Stage 2 fix #23. The workflows whose rerun starts NO AGENT WORK, so the
# park rule does not apply to them:
#
#   * Linear Sync — bookkeeping for a PR that already merged (card-done).
#   * Merge Gate — re-running it starts no agent work; the gate re-evaluates
#     and merges only on critic APPROVE and green CI. It is not exempt
#     because it "does not merge" — it does. It is exempt because the gate's
#     safety is the critic and CI, not the hold label, which is mostly
#     applied mechanically when a robot loop gives up and often lingers
#     stale (Stage 2 review item 44, M12). The CEO DECIDED this on
#     2026-10-02 at about 17:37 PT: "needs a human" does NOT block merging.
#     Making the hold itself smarter (reasons, self-clearing, trying without
#     a person first) is a dated entry on roll-up DRE-4915, not this list.
#
# The constant keeps its name, but "bookkeeping" is not quite "no agent work":
# a Merge Gate rerun on a conflicted PR dispatches Agent Fix (conflict mode),
# which clears `needs-human`, exactly as the gate's own wakes already do on a
# held card. Exempting the rerun replays that; it opens no new path.
# Matched the way `dead_run._STAGE_BY_WORKFLOW` matches: a prefix,
# case-insensitively, because `github.event.workflow_run.name` is the calling
# stub's name ("Linear Sync") and the reusable is "Linear Sync (reusable)".
#
# Named as the EXCEPTION on purpose. The dispatching workflows below are the
# ones the rule was written for, but every workflow NOT named here keeps the
# rule too: an empty name (an old stub, a missing input) or one this list has
# never heard of is not evidence that the rerun starts no work, and dropping
# the rule on a guess is how DRE-2937's third build would come back.
BOOKKEEPING_WORKFLOWS = ("linear sync", "merge gate")

# The workflows the park rule exists for: a rerun starts agent work.
# Documentation as data; `park_rule_applies` keeps the rule for these by
# not naming them above, and the tests read this to prove it.
DISPATCHING_WORKFLOWS = ("agent task", "agent fix", "agent plan")

# The DRE-N a head ref carries. Same shape `reconcile.branch_card` reads and the
# same shape medic.yml's own back-off step greps for; a branch with no card
# (repair/*, main, a scheduled sweep's ref) has no park to consult.
_BRANCH_CARD = re.compile(r"DRE-[0-9]+", re.I)

# A GitHub Actions log line is `job\tstep\t<ISO timestamp> <content>`. Strip the
# prefix so the gate's own indented `  field: value` lines can be matched; a
# plain log with no prefix passes through untouched.
_LOG_PREFIX = re.compile(r"^.*?\d{4}-\d{2}-\d{2}T[\d:.]+Z\s?")

# `  subtype: error_max_turns` — one whitelisted field of the result record as
# execution_result prints it. Lower-case identifier only, so the header line
# and ordinary prose cannot be read as a field.
_RESULT_FIELD = re.compile(r"^\s{1,4}(?P<field>[a-z][a-z0-9_]*):\s*(?P<value>.*\S)\s*$")


class Decision:
    """Whether to retry, which rule decided it, and the one line that says so.

    `detail` is a SINGLE line: it crosses a `$GITHUB_OUTPUT` boundary into the
    job that posts the receipt, and a newline there would write a stray key.
    """

    def __init__(self, action: str, rule: str, detail: str = ""):
        self.action = action
        self.rule = rule
        self.detail = " ".join((detail or "").split())

    @property
    def retry(self) -> bool:
        return self.action == RETRY

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Decision)
            and self.action == other.action
            and self.rule == other.rule
            and self.detail == other.detail
        )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Decision({self.action!r}, {self.rule!r}, {self.detail!r})"


# --------------------------------------------------------------------------- #
# the decision (no I/O)                                                        #
# --------------------------------------------------------------------------- #


def is_turn_exhaustion(execution: dict | None) -> bool:
    """Did this run die by running out of turns?

    A thin pass-through to the shared classifier, on purpose. There is exactly
    one `is_error` test in this codebase (`check_agent_result.classify_death`)
    and every caller goes through it; a local re-derivation here is how the two
    would quietly stop agreeing about what a turn-cap death looks like.
    """
    return check_agent_result.is_turn_exhaustion(execution)


def _attempt(value) -> int:
    """Which attempt of the failed run this is; 1 when it cannot be read.

    Unreadable reads as the FIRST attempt on purpose: the rule below would
    otherwise refuse a first kill's one retry on a missing workflow input,
    and `medic.yml`'s `retry` job reads the attempt off the run itself, so an
    unreadable attempt here can never spend a build past attempt 2.
    """
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 1


def out_of_memory_refusal(kill, *, attempt, earlier_log=None) -> str:
    """Why this out-of-memory kill gets no retry, or "" when it keeps its one.

    DRE-8239: the run's FIRST kill keeps the medic's one retry, on any runner,
    and the class of machine decides nothing. The kill is read from the RUN
    (`out_of_memory.from_log`, off the log the medic already fetched), and
    "first" is counted per run, not by attempt number:

      * attempt 1 — a first kill by construction: "";
      * attempt 2 — `earlier_log` is attempt 1's failed log, read with the
        same reader. A kill there makes this the run's second, refused; no
        kill there (a cancellation, a test failure, a stall) leaves this one
        its retry. None — attempt 1's log could not be read — keeps the
        retry too, the way an unreadable card does: a wasted retry costs one
        CI run, and the `retry` job never runs past attempt 2;
      * attempt 3 or later — refused: the medic never re-runs one.
    """
    if kill is None:
        return ""
    number = _attempt(attempt)
    said = out_of_memory.describe(kill)
    if number <= 1:
        return ""
    if number == 2:
        if out_of_memory.from_log(earlier_log) is None:
            return ""
        return (
            f"{said}, and attempt 1 of this run was killed out of memory too: "
            f"this is the run's second out-of-memory kill, and the one retry "
            f"a first kill keeps is already spent"
        )
    return (
        f"{said}, and this is attempt {number}: the medic re-runs a run's "
        f"first out-of-memory kill once, and never re-runs attempt 3 or later"
    )


def tip_branch(event, branch, default_branch, head_repository="",
               repository="") -> str:
    """The branch whose tip the superseded rule reads for this run, or "".

    A `push` run on the default branch reads the default branch (DRE-6882).
    A `pull_request` run whose head repository is this repository — compared
    without case — reads its own head branch (DRE-10783). A fork's run, an
    unknown head repository, and every other event read nothing.
    """
    event = (event or "").strip()
    branch = (branch or "").strip()
    default = (default_branch or "").strip()
    if event == SUPERSEDED_EVENT and default and branch == default:
        return default
    head_repo = (head_repository or "").strip().lower()
    if (event == SUPERSEDED_PR_EVENT and branch and head_repo
            and head_repo == (repository or "").strip().lower()):
        return branch
    return ""


def reads_the_tip(event, branch, default_branch, head_repository="",
                  repository="") -> bool:
    """Is this a run the superseded rule reads — a `push` run on the default
    branch, or a same-repository `pull_request` run (DRE-10783)?

    The one question medic.yml's gate step asks before it makes the tip read,
    so a fork's `pull_request`, a `schedule` or a `workflow_dispatch` run
    costs no call.
    """
    return bool(tip_branch(event, branch, default_branch,
                           head_repository, repository))


def superseded_on_default(event, branch, default_branch, head_sha, tip_sha, *,
                          run_id="", head_repository="", repository="") -> str:
    """The one sentence that says this run's commit is no longer the tip of
    the branch the rule reads, or "" when the run keeps its retry (DRE-6882;
    a pull request's branch since DRE-10783).

    Fails toward the retry: an empty commit or tip (a read that did not
    answer) is "", never a guess — `_decide_cli` says that case out loud.
    """
    head = (head_sha or "").strip().lower()
    tip = (tip_sha or "").strip().lower()
    which = tip_branch(event, branch, default_branch, head_repository, repository)
    if not which or not head or not tip:
        return ""
    if head == tip:
        return ""
    run = f"Run {run_id}".strip() if str(run_id or "").strip() else "This run"
    if (event or "").strip() == SUPERSEDED_PR_EVENT:
        return (
            f"{run} failed on commit {head[:SHORT_SHA]}, which is no longer "
            f"the tip of its pull request's branch {which} (now "
            f"{tip[:SHORT_SHA]}): a failure of a commit the pull request has "
            f"moved past says nothing about the pull request, so the medic "
            f"neither re-runs it nor touches the card — the newer head's own "
            f"run is the one that counts."
        )
    default = which
    return (
        f"{run} failed on commit {head[:SHORT_SHA]}, which is no longer the "
        f"tip of {default} (now {tip[:SHORT_SHA]}): a rerun of a commit "
        f"{default} has moved past says nothing about {default}, red or "
        f"green, so it was not retried."
    )


def is_plan_workflow(workflow_name) -> bool:
    """Is the failed run a plan run — `Agent Plan`, compared without case?"""
    return str(workflow_name or "").strip().lower() == PLAN_WORKFLOW


def review_starts_again(*, rotation: bool, workflow, attempt, event: str,
                        head_sha: str, tip_sha: str) -> bool:
    """Is this a review or a tester's run to start again after a lost sign-in
    (DRE-13625)? The log's own line has to say so, on the run's FIRST attempt,
    so a second loss is never answered here. And the pull request's branch has
    to be read, still at this commit: an unread tip, or a run that no pull
    request started, is left to the sweep."""
    head, tip = (head_sha or "").strip(), (tip_sha or "").strip()
    return bool(
        rotation and private_fix.untitled(workflow).lower() in REVIEW_WORKFLOWS
        and str(attempt or "").strip() == "1"
        and (event or "").strip() == SUPERSEDED_PR_EVENT and head and head == tip)


def lost_sign_in_refusal(attempt, event: str) -> str:
    """Why a review or a tester's run that lost its sign-in is not started: the
    first of `review_starts_again`'s conditions that it didn't meet. A pull
    request that moved on is refused earlier, by the superseded rule."""
    number = str(attempt or "").strip()
    if not number.isdigit():
        return ("it lost its sign-in, and which attempt it was could not be read, "
                "so nothing was started")
    if number != "1":
        return "it was started again once already, and it lost its sign-in again"
    if (event or "").strip() != SUPERSEDED_PR_EVENT:
        return "it lost its sign-in, and no pull request started it, so it is left to the sweep"
    return ("it lost its sign-in, and the commit its pull request stands at could "
            "not be read, so nothing was started")


def rotation_spent(bodies, run_id) -> bool:
    """Has this run's one rotation rerun been spent? True when the card's
    thread carries a `plan_restart` receipt for the run with cause
    `credential-rotation`. Another cause — the medic's own resume after a
    diagnosis — spends nothing here."""
    return plan_restart.restarted(list(bodies or ()), str(run_id or "").strip() or None,
                                  cause=plan_restart.CAUSE_ROTATION)


def rotation_thread(card: str, window) -> list:
    """The thread `rotation_spent` reads: the card's WHOLE thread, oldest→
    newest. Unlike the park and the turn-cap witness, the rotation receipt is
    an idempotency mark rather than the newest of its kind, so on a busy epic
    it can sit past `card_facts`'s fifty newest comments — read there, the run
    would take a second rotation rerun. A read that fails falls back to
    `window`, said out loud: the worst a buried receipt then costs is that one
    extra rerun, since the gate admits attempts 1 and 2 only."""
    import linear_ops  # local: only the Linear seam needs it

    try:
        return linear_ops.comment_bodies(card, whole_thread=True)
    except Exception as e:  # noqa: BLE001 — any Linear/transport failure
        print(f"::warning::medic retry gate: could not read {card}'s whole "
              f"thread ({e}) — the rotation receipt was looked for in its "
              f"fifty newest comments only.", file=sys.stderr)
        return list(window)


def decide(
    *,
    parked_because: str = "",
    execution: dict | None = None,
    turn_receipt: str = "",
    repeat_stall: str = "",
    out_of_memory: str = "",
    refused_by_design: str = "",
    superseded: str = "",
    first_kill: bool = False,
    failed_service: str = "",
    rotation: bool = False,
    workflow: str = "",
    card: str = "",
    attempt="",
    run_id: str = "",
    card_read: bool = False,
    labels=(),
    thread=(),
    review_again: bool = False,
    review_lost: str = "",
) -> Decision:
    """Retry this failed run, or decline and say why.

    The park is read FIRST. Every rule declines, so the order changes only
    which one the receipt names — and when a card has been parked, "a person
    owns this card now" is the fact the next reader needs, with the turn cap
    or the stall as the reason it was parked rather than a finding of its own.

    `first_kill` (DRE-8239) declines nothing: a retry of the run's first
    out-of-memory kill is named `RULE_OUT_OF_MEMORY_FIRST` rather than
    `RULE_NONE`, because medic.yml's `retry` job admits that rule on attempt
    2. Every refusal above still outranks it.

    `failed_service` (DRE-8817) is `failed_service_refusal`'s sentence: asked
    after every refusal above and before a first kill's retry is admitted.

    `rotation` (DRE-9487) is the failed log's `credential-rotation:` line. It
    is `RULE_ROTATION` — a retry medic.yml admits on attempt 2 — when the
    failed workflow is `Agent Plan`, a `card` was resolved and its facts were
    read (`card_read`), the `attempt` is 1 or 2, and the card's `thread`
    carries no rotation receipt for `run_id` (`rotation_spent`). Every
    refusal above outranks it. Where it would fire and the card's `labels`
    carry `hand-built`, it declines as parked instead: that label is read
    here and nowhere else. With the card unread, or the rerun spent, the
    answer is exactly the one this function gave before the rule.

    `review_again` (DRE-13625) is `review_starts_again`'s answer: `RULE_REVIEW`,
    after every refusal above. `review_lost` is why the same loss may not start
    the run, and it ends here: no rule below retries it.
    """
    if parked_because:
        return Decision(
            DECLINE,
            RULE_PARKED,
            f"the card is parked for a human: {parked_because}",
        )
    # DRE-6851: not a failure at all, so no other rule's finding applies.
    if refused_by_design:
        return Decision(DECLINE, RULE_REFUSED_BY_DESIGN, refused_by_design)
    # DRE-6882: the branch has moved on, so no finding about THIS commit's
    # death — a stall, a kill, a turn cap — is worth a rerun either.
    if superseded:
        return Decision(DECLINE, RULE_SUPERSEDED, superseded)
    if repeat_stall:
        return Decision(DECLINE, RULE_STALLED_REPEAT, repeat_stall)
    # `out_of_memory` here is the REFUSAL SENTENCE (empty when the kill still
    # has its retry), not the module of that name — `out_of_memory_refusal`
    # below is what reads the log and decides which it is.
    if out_of_memory:
        return Decision(DECLINE, RULE_OUT_OF_MEMORY, out_of_memory)
    if is_turn_exhaustion(execution):
        facts = check_agent_result.turn_exhaustion_facts(execution)
        return Decision(
            DECLINE,
            RULE_TURN_EXHAUSTION,
            f"this run ran out of steps: it hit {facts}, which is a budget "
            f"ceiling on the card's size and not a flake — the same run "
            f"re-run hits the same wall",
        )
    if turn_receipt:
        return Decision(
            DECLINE,
            RULE_TURN_EXHAUSTION,
            f"this run ran out of steps: the card's own "
            f"'{dead_run.TURN_TAG}' receipt from this run says so, and a "
            f"budget ceiling is not a flake to retry into",
        )
    if failed_service:
        return Decision(DECLINE, RULE_FAILED_SERVICE, failed_service)
    if review_again:
        return Decision(RETRY, RULE_REVIEW)
    if review_lost:
        return Decision(DECLINE, RULE_REVIEW_LOST, review_lost)
    if (rotation and card_read and card and is_plan_workflow(workflow)
            and _attempt(attempt) in (1, 2) and not rotation_spent(thread, run_id)):
        if HAND_BUILT_LABEL in [(name or "").strip() for name in labels or ()]:
            return Decision(
                DECLINE,
                RULE_PARKED,
                f"the card is parked for a human: it carries the "
                f"'{HAND_BUILT_LABEL}' label, so a person builds it and the "
                f"medic does not re-run its plan run on the renewed token",
            )
        return Decision(RETRY, RULE_ROTATION)
    return Decision(RETRY, RULE_OUT_OF_MEMORY_FIRST if first_kill else RULE_NONE)


def declined_comment(decision: Decision, run_url: str = "") -> str:
    """The receipt a declined retry posts on the card.

    Raises on a RETRY decision rather than composing an empty refusal: a
    receipt announcing a refusal that did not happen is worse than none, and it
    would burn this act's idempotency key against a run that was retried.
    """
    if decision.retry:
        raise ValueError(
            "a retry is not an act — declined_comment() composes the refusal, "
            "and there is nothing to refuse when the run was retried"
        )
    run_suffix = f" Run: {run_url}" if run_url else ""
    return (
        f"🩺 {DECLINED_TAG}: not retried — {decision.detail}. "
        f"{_WHY_NOT.get(decision.rule, _WHY_NOT_DEFAULT)} "
        f"Rule applied: {decision.rule}.{run_suffix}"
    )


#: Why no retry was issued, per rule. The default is the sentence this receipt
#: has always carried, byte for byte; a rule for which it would be WRONG gets
#: its own, because a receipt that misdescribes the decision is worse than a
#: terse one. A repeat stall is not "not a transient flake" — it is a
#: transient-looking failure that already SPENT its one retry, and the next
#: reader needs to know a person is now the only thing that moves it.
_WHY_NOT_DEFAULT = (
    "The medic re-runs a failed run once, for a transient infrastructure "
    "flake; this failure is not one, so no second build was started and "
    "nothing was charged to this card."
)
_WHY_NOT = {
    RULE_STALLED_REPEAT: (
        "The medic re-runs a stalled run once, and it already did: this is "
        "the second run in a row on this card that started up and then went "
        "quiet. Two in a row is not a passing blip, so no third build was "
        "started and nothing more was charged to this card. Nothing is wrong "
        "with the work — nothing was reviewed and nothing was rejected — "
        "and nothing else is coming until someone looks at why the runs are "
        "going silent."
    ),
    RULE_OUT_OF_MEMORY: (
        "The medic re-runs a run's first out-of-memory kill once, because a "
        "job near its machine's memory limit can pass on the next try; this "
        "run has been killed again, so no further build was started and "
        "nothing more was charged to this card. Nothing is wrong with the "
        "work — the system killed it, nothing was rejected. What moves it now "
        "is a bigger machine or a smaller card, and neither of those is a "
        "retry."
    ),
    RULE_FAILED_SERVICE: (
        "The medic never re-runs a job onto the runner service it just failed "
        "on, and it asks once per failed attempt, never again — so nothing "
        "automatic is coming. An operator re-runs this run once that column "
        "names another service."
    ),
}


# --------------------------------------------------------------------------- #
# the runner service (DRE-8817)                                                #
# --------------------------------------------------------------------------- #


def failed_jobs(jobs_text) -> list:
    """The failed, canceled and timed-out jobs of a Jobs API answer, or [] for
    an answer that does not read."""
    try:
        payload = json.loads(jobs_text or "")
    except (TypeError, ValueError):
        return []
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    return [j for j in jobs or () if isinstance(j, dict)
            and j.get("conclusion") in runner_service.FAILED]


def read_annotations(text) -> dict:
    """The annotations file medic.yml writes — one `{"id": …, "annotations":
    […]}` object after another — as job id (a string) → its annotations. A
    job whose read failed is missing; reading stops at the first object that
    does not parse, so a torn file loses only what follows it."""
    found: dict = {}
    decoder = json.JSONDecoder()
    text = str(text or "")
    at = 0
    while True:
        while at < len(text) and text[at].isspace():
            at += 1
        if at >= len(text):
            return found
        try:
            value, at = decoder.raw_decode(text, at)
        except ValueError:
            return found
        if (isinstance(value, dict) and value.get("id") is not None
                and isinstance(value.get("annotations"), list)):
            found[str(value["id"])] = value["annotations"]


def failed_service_refusal(*, workflow_text, jobs_text, annotations, log_text,
                           columns: dict) -> tuple:
    """(the refusal sentence or "", the read that failed or "", a note).

    The first is `decide`'s `failed_service`. A read that failed — the
    workflow file, the Jobs API's answer, `annotations` None or missing a
    failed job — is the second, and the gate is not asked: the caller keeps
    the retry and says so (DRE-8817 section 3). A file that reads no single
    column is the note, and the retry is kept. An out-of-memory kill in the
    failed log is the job it names, else the first failed job that names a
    runner (`out_of_memory.machine_from_jobs`'s choice)."""
    if not str(workflow_text or "").strip():
        return "", "the run's workflow file could not be read", ""
    column, why = runner_service.read_column(workflow_text)
    if column is None:
        return "", "", f"the run's workflow file reads no single runner column ({why})"
    try:
        payload = json.loads(jobs_text or "")
    except (TypeError, ValueError):
        payload = None
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        return "", "the Jobs API's answer for this attempt could not be read", ""
    if annotations is None:
        return "", "the failed jobs' annotations could not be read", ""
    jobs = failed_jobs(jobs_text)
    kill = out_of_memory.from_log(log_text)
    killed = None
    if kill is not None:
        killed = next((j for j in jobs if kill.job and j.get("name") == kill.job), None) \
            or next((j for j in jobs if j.get("conclusion") == "failure"
                     and str(j.get("runner_name") or "").strip()), None)
    pairs = []
    for job in jobs:
        notes = annotations.get(str(job.get("id")))
        if notes is None:
            name = job.get("name") or f"job {job.get('id')}"
            return "", f"the annotations of {name!r} could not be read", ""
        end = runner_service.bad_end(job, notes)
        if end is None and job is killed:
            end = runner_service.OUT_OF_MEMORY
        pairs.append((job, end))
    answer = runner_service.gate(pairs, column, columns)
    if answer.allow:
        return "", "", answer.why
    return (f"{answer.why}: GitHub re-runs a job wherever that column points, so "
            f"the retry would land back on the service that just failed it, and "
            f"the medic does not ask again — an operator re-runs it once the "
            f"`{column}` column names another service"), "", ""


# --------------------------------------------------------------------------- #
# reading the card's receipts                                                  #
# --------------------------------------------------------------------------- #


def _moment(value: str):
    """An ISO timestamp as a comparable instant, or None when it is not one."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        return _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def park_rule_applies(workflow_name) -> bool:
    """Does the park rule govern a rerun of this workflow?

    False only for a workflow `BOOKKEEPING_WORKFLOWS` names. True for every
    other name, including an empty one: see that constant for why the rule
    fails closed.
    """
    name = " ".join(str(workflow_name or "").split()).lower()
    if not name:
        return True
    return not any(name.startswith(prefix) for prefix in BOOKKEEPING_WORKFLOWS)


def _newest_after(receipts, needle: str, run_started_at: str) -> dict | None:
    """The newest receipt carrying `needle` that was posted after the run began.

    "After the run began" is what makes the receipt THIS run's: a park from a
    previous life of the card (since un-parked, the label cleared, the card back
    in a start lane, `lane_contract.START_LANES` — DRE-7111) says nothing about
    the failure in hand, and reading it as one would freeze every later retry.
    An unreadable timestamp on either side is treated as in range — the
    ordering is unknown, and the fact the receipt exists at all is the
    stronger signal.
    """
    started = _moment(run_started_at)
    found = None
    for receipt in receipts or ():
        if needle not in (receipt.get("body") or ""):
            continue
        posted = _moment(receipt.get("created_at") or "")
        if started is not None and posted is not None and posted < started:
            continue
        found = receipt
    return found


def park_reason(
    *,
    state: str = "",
    labels=(),
    receipts=(),
    run_started_at: str = "",
) -> str:
    """Why this card is parked for a human, or "" when it is not.

    Two signals, in the order the card's own evidence gets weaker:

      1. the `needs-human` label — the native "a person owns this now" marker
         every sweep already reads, and enough on its own, whatever lane the
         card is in (`dead_run.park()` writes the label first for exactly this
         reason: it is what stops the pipeline re-dispatching). Asked of
         `hold.respects(…, "medic")` (DRE-6182): the reason on the card's
         live stamp decides, the label with no live stamp or a reason the
         registry does not know is held, and the sentence names the reason;
      2. the park LANE plus the hold receipt that put the card there, newer
         than the run. The lane is the queue under either of its names,
         `QUEUE_LANES` (DRE-6745): the park writes `QUEUE_LANE`, which moves to
         `Queued` with the planning exit, and a card parked before that move
         still sits under the old name. The receipt is required because the
         queue is not by itself a hold — it is also where a blocked card and a
         PARKED routing verdict sit, and neither of those is this run's
         business;
      3. Planning plus the replan receipt that sent the card there, newer
         than the run (DRE-4366) — or the dead-run cap's hand-off to the
         planner, `DEAD_SPLIT_RECEIPT_MARK` (DRE-6178). Required for the same
         reason: Planning is also where a hand-back and a NEEDS WORK verdict
         send a card.
    """
    bodies = [receipt.get("body") or "" for receipt in receipts or ()]
    names = [(name or "").strip() for name in labels or ()]
    if hold.respects(names, bodies, "medic"):
        stamp = hold.read_stamp(bodies)
        reason, lifts = (stamp["reason"], stamp["lifts"]) if stamp else ("manual", "manual")
        return (f"the '{dead_run.HOLD_LABEL}' label is on it — reason {reason}, "
                f"lifts when {lifts}")
    if (state or "").strip().lower() == REPLAN_STATE.lower():
        replanned = _newest_after(receipts, REPLAN_RECEIPT_MARK, run_started_at)
        if not replanned:
            handed = _newest_after(receipts, DEAD_SPLIT_RECEIPT_MARK, run_started_at)
            if not handed:
                return ""
            when = (handed.get("created_at") or "").strip()
            at = f" at {when}" if when else ""
            return (
                f"it was handed to the planner in {REPLAN_STATE}{at} by the "
                f"pipeline's own dead-run cap, after this run started — the "
                f"planner owns the card now, and it owes a split or a verdict, "
                f"not a rerun"
            )
        when = (replanned.get("created_at") or "").strip()
        at = f" at {when}" if when else ""
        return (
            f"it was sent to {REPLAN_STATE}{at} by the pipeline's own "
            f"turn-cap reading, after this run started — the run stopped "
            f"before implementation green, so the card owes a split, not a "
            f"rerun"
        )
    lane = (state or "").strip()
    if lane.lower() not in {name.lower() for name in QUEUE_LANES}:
        return ""
    held = _newest_after(receipts, HELD_RECEIPT_MARK, run_started_at)
    if not held:
        return ""
    when = (held.get("created_at") or "").strip()
    at = f" at {when}" if when else ""
    return (
        f"it was moved to {lane}{at} by the pipeline's own "
        f"hold, after this run started"
    )


def repeat_stall(stall, receipt_bodies, *, run_id: str, attempt: str) -> str:
    """Why this stall is the SECOND one in a row on this card, or "".

    Two facts, from the two places that hold them and neither inferred from
    the other (`standards/console-honesty.md` rule 1): the RUN says it went
    silent (`stream_watchdog.stall_from_log`, off the log the medic already
    fetched), and the CARD says the last one did too (`prior_stalls`, off its
    own records). A run that did not stall is never a repeat, whatever the
    card carries, and a card with no earlier record keeps its one retry.

    The exclusion of this run-attempt lives in `prior_stalls` and matters:
    the card carries THIS stall's record within seconds of the classification,
    so counting it would have the first stall refuse its own retry.
    """
    if stall is None:
        return ""
    earlier = stream_watchdog.prior_stalls(
        receipt_bodies, run_id=run_id, attempt=attempt
    )
    if not earlier:
        return ""
    # What was measured, and nothing more (DRE-6995): "after it started up"
    # only when nothing arrived after `system/init`, the time it worked when
    # the stall carries it, and neither when the log predates the measure.
    streamed = stall.streamed_seconds
    if streamed is None:
        quiet = f"emitted nothing for {stall.silence_seconds} seconds"
    elif streamed > 0:
        quiet = (f"had been working for {streamed / 60.0:.1f} minutes and "
                 f"then emitted nothing for {stall.silence_seconds} seconds")
    else:
        quiet = (f"emitted nothing for {stall.silence_seconds} seconds after "
                 f"it started up")
    return (
        f"this run went silent too: “{stall.step}” {quiet}, and this card "
        f"already carries {len(earlier)} stall record(s) from an earlier run"
    )


def turn_receipt(receipts, *, run_started_at: str = "") -> str:
    """This run's own turn-exhaustion receipt on the card, or "".

    The second witness for rule 2, and the one that survives an unreadable run
    log: whichever way the turn cap ended — a requeue or a hold — the receipt
    carries `dead_run.TURN_TAG`, and it was written by the run that just
    failed.
    """
    found = _newest_after(receipts, dead_run.TURN_TAG, run_started_at)
    return (found or {}).get("body") or ""


# --------------------------------------------------------------------------- #
# reading the failed run's own execution record out of its log                 #
# --------------------------------------------------------------------------- #


def execution_from_log(log_text: str) -> dict | None:
    """The failed run's execution record, as far as its log reports it.

    The agent-result gate prints the record's whitelisted fields under
    `execution_result.FAILURE_HEADER` whenever the run died, so the block is
    the run's OWN account of its death rather than an inference from the shape
    of the log. Only lines inside that block are read: the completion printer
    writes a `subtype:` line too, under a different header, for a run that did
    NOT die — and reading one as the other would report a healthy run as a
    death.

    None when the log carries no such block, which is what a pre-agent failure,
    an infra flake and an unreadable log all leave behind. Every one of those
    keeps its retry.
    """
    record: dict = {}
    collecting = False
    for raw in (log_text or "").splitlines():
        line = _LOG_PREFIX.sub("", raw, count=1)
        if execution_result.FAILURE_HEADER in line:
            collecting = True
            record = {}  # a rerun in the same log: the LAST block is this run's
            continue
        if not collecting:
            continue
        match = _RESULT_FIELD.match(line)
        if not match:
            collecting = False
            continue
        record[match.group("field")] = match.group("value")
    if not record:
        return None
    # The header is printed only for a death, so the record is one by
    # construction — `is_error` is the block's meaning, not a field it carries.
    record["is_error"] = True
    return record


# --------------------------------------------------------------------------- #
# the Linear seam                                                              #
# --------------------------------------------------------------------------- #


def card_from_branch(branch: str) -> str | None:
    """The DRE-N a head ref carries (upper-cased), or None."""
    match = _BRANCH_CARD.search(branch or "")
    return match.group(0).upper() if match else None


# The card a failed PLANNER run was working on (DRE-3223). A planner runs on
# the default branch — there is no card branch yet — so the head branch names
# nothing, and on 2026-09-05 every planner limit death (DRE-3162, 3130, 3072,
# 3169, 3168 ×2) had the medic's gate and no card to mark. plan.yml now says
# which card it is running for in two places the failed log carries: its job
# NAME, which `gh run view --log-failed` prints as the first field of every
# line (`call / bureau-card: DRE-3162<TAB>…` — survives a gh that prints only
# failed steps), and one echoed line at the top of the job (`…Z bureau-card:
# DRE-3162`). Matched ONLY in those structural positions — the job-name
# field, or the text right after the timestamp — or at the start of a bare
# line, never as a substring: a planner log quotes card bodies, and
# DRE-2923's lesson is that quoted prose must not classify. The echoed
# SCRIPT line (`\x1b[36;1mecho "bureau-card: …"`) has an escape code before
# the words and does not match either.
_LOG_CARD = re.compile(
    r"(?m)^(?:[^\t\n]*/ |[^\t\n]*\t[^\t\n]*\t\S+ )?bureau-card: (DRE-[0-9]+)\b",
    re.I,
)


def card_from_log(log_text: str) -> str | None:
    """The card a run's own log names (`bureau-card: DRE-n`), upper-cased, or None."""
    match = _LOG_CARD.search(log_text or "")
    return match.group(1).upper() if match else None


def own_run(event: str, head_repository: str, repository: str) -> bool:
    """Is the failed run one of our own? Its head repository is this one. A
    pull-request run that does not say is not; any other run that does not say
    is, because only a pull request brings a head from elsewhere."""
    if not head_repository:
        return not (event or "").startswith("pull_request")
    return head_repository.casefold() == (repository or "").casefold()


def card_for_run(branch: str, log_text: str = "", *, own: bool = True) -> str | None:
    """THE card resolution for a failed run — one function, two sources.

    The head branch first, exactly as before (`agent/DRE-n-…` is the card for
    every build, fix, review and sync run); then the run's own log, for a
    planner run whose head is the default branch. The branch wins when both
    speak: a build run's log can quote any card, its branch names one. A run
    that is not our own (`own_run`) names no card.
    """
    if not own:
        return None
    return card_from_branch(branch) or card_from_log(log_text)


def card_facts(identifier: str, *, detail: bool = False) -> dict:
    """`{"state", "labels", "comments"}` for a card — one read, both rules.

    `detail` adds the card's `title` and `description`, in the SAME request:
    the diagnosis agent's snapshot wants them (`diagnosis_target`), the retry
    gate does not, and neither is worth a second read.

    The comment window is `linear_ops.COMMENT_WINDOW_GQL` and the order is
    `linear_ops.window_nodes`'s: the card's fifty NEWEST comments, oldest→
    newest (DRE-3250). Both rules below read the NEWEST receipt carrying a
    marker — this run's park, this run's turn-cap witness — so a window taken
    from the other end of a busy card's thread would answer with a park from a
    previous life of the card, or with nothing at all, and the medic would
    retry a card the pipeline had just parked. The third reader, the rotation
    rule's `rotation_spent` (DRE-9487), is not a newest-marker read — it asks
    whether a receipt exists at all — so it reads the whole thread instead
    (`rotation_thread`) and falls back to this window only when that read fails.

    The read door answers first (DRE-8900): `linear_ops.card_via_door` with
    the same fifty-comment window, under the job's
    `BUREAU_READ_CARD_SEEN_AFTER` — the failed run's end, so a park the run
    posted seconds before it ended is never missing from the answer. Its node
    carries every field read below, in Linear's shape. On None this is one
    read of the door's Linear copy, `door_reads.linear_cards` (DRE-9312),
    whose node is the door's own shape, title and description included.

    Imported locally so the decision core above stays importable (and testable)
    with no Linear key and no network.
    """
    import door_reads  # local: only this function needs the Linear seam
    import linear_ops  # local: only this function needs the Linear seam

    served = linear_ops.card_via_door(identifier, comments=linear_ops.COMMENT_WINDOW)
    if served is not None:
        data = served[0]
    else:
        found = door_reads.linear_cards([identifier], comments=linear_ops.COMMENT_WINDOW)
        data = found[0] if found else {}
    facts = {
        "state": (data.get("state") or {}).get("name") or "",
        "labels": [
            (label.get("name") or "")
            for label in (data.get("labels") or {}).get("nodes") or []
        ],
        "comments": [
            {"body": node.get("body") or "", "created_at": node.get("createdAt") or ""}
            for node in linear_ops.window_nodes(data.get("comments"))
        ],
    }
    if detail:
        facts["title"] = data.get("title") or ""
        facts["description"] = data.get("description") or ""
    return facts


# --------------------------------------------------------------------------- #
# the diagnosis agent's card, read before it starts (Stage 2 fix #23)          #
# --------------------------------------------------------------------------- #

# Where a diagnosis lands, as `diagnosis_target` answers it:
TARGET_CARD = "card"  # the run names a card (`card_for_run`): comment on it
TARGET_REPAIR_CARD = "repair-card"  # the red-main repair card is open: comment on it
TARGET_NOTICE = "notice"  # no card: raise the medic's console alert (DRE-7453)
TARGET_UNKNOWN = "unknown"  # the repair search did not answer: ask again first

#: The medic's notice key is `medic:<repo>:<workflow file>` (DRE-7453, the
#: epic's contract). medic.yml writes the `medic:` and the colons itself, so
#: `notice_writers.py report` reads the key off the step; this module makes the
#: workflow part and `notice_key` the whole, which the tests hold equal.
NOTICE_PREFIX = "medic"
#: The contract's key: `^[A-Za-z0-9_.:-]{1,120}$`.
NOTICE_KEY_LIMIT = 120
_NOT_IN_A_KEY = re.compile(r"[^A-Za-z0-9_.-]")


def failure_card_title(workflow) -> str:
    """The title a workflow's pipeline-failure card carries — ONE line, because
    it crosses a `$GITHUB_OUTPUT` boundary and the run name is agent-influenced
    text."""
    return "Pipeline failure: " + " ".join(str(workflow or "").split())


def notice_workflow_file(path, repo: str = "") -> str:
    """The workflow part of the medic's notice key: the base name of the failed
    run's workflow file (`.github/workflows/agent-task.yml` → `agent-task.yml`),
    every character outside `[A-Za-z0-9_.-]` replaced by `_`.

    The FILE, not the run's display name: the console's Record keys a
    workflow's runs by its file, and the closer monitor (DRE-7459) finds the
    passing run that clears the alert by it. Cut so that the whole key,
    `medic:<repo>:<this>`, fits the contract's 120 characters — a key the
    client refuses would raise nothing and file no fallback card either.
    """
    name = str(path or "").rstrip("/").rsplit("/", 1)[-1]
    part = _NOT_IN_A_KEY.sub("_", name) or "unknown"
    room = NOTICE_KEY_LIMIT - len(f"{NOTICE_PREFIX}:{repo}:")
    return part[:max(room, 1)]


def notice_key(repo: str, workflow_path) -> str:
    """`medic:<repo>:<workflow file>` — the key medic.yml raises under."""
    return f"{NOTICE_PREFIX}:{repo}:{notice_workflow_file(workflow_path, repo)}"


def repair_card_title(branch: str, workflow: str, head_sha: str,
                      default_branch: str) -> str:
    """The title of the red-main repair card for this run, or "" when the run
    is not one the repair loop files for.

    DRE-6521. A failed run on the default branch wakes the medic and Red-Main
    Repair together, and the repair loop files its card under
    `repair_card.card_title(workflow, head_sha)`. On 2026-10-09 the medic did
    not know that title, and one failed Pipeline Tests run became DRE-6511 and
    DRE-6512. Any other branch, or a run with no sha or no known default
    branch, gets "" — and no read.
    """
    if not (branch and head_sha and default_branch) or branch != default_branch:
        return ""
    import repair_card  # local: its own imports are the repair loop's, not ours

    return repair_card.card_title(workflow, head_sha)


def open_repair_card(branch: str, workflow: str, head_sha: str,
                     default_branch: str) -> str | None:
    """The open repair card for this workflow and commit, or None. Raises when
    the search does not answer — the callers decide what that costs."""
    title = repair_card_title(branch, workflow, head_sha, default_branch)
    if not title:
        return None
    import linear_ops  # local: only the Linear seam needs it

    return linear_ops.find_open(title)


def diagnosis_target(branch: str, workflow: str, snapshot_path: str = "", *,
                     head_sha: str = "", default_branch: str = "",
                     log_text: str = "", own: bool = True) -> dict:
    """Which card the diagnosis goes to, and that card as the agent will see it.

    Before Stage 2 fix #23 the diagnosis agent held the fleet's Linear key and
    found its card itself, with whatever queries it chose. Everything it needed
    is knowable before it starts: the run's card, or the red-main repair card
    open for this run, or no card at all.

    The run's card is `card_for_run(branch, log_text)` — the retry gate's own
    function, so the gate and the diagnosis never name different cards
    (DRE-9487). A plan run is a `repository_dispatch` on the default branch,
    so its head names nothing, and its failed log names the epic
    (`bureau-card: DRE-N` on the plan job's name, DRE-3223). On 2026-12-01 run
    46696542091's diagnosis read the branch alone, resolved to `notice`, and
    the medic's one resume never ran. A build run's branch still wins over
    any card its log quotes.

    On the default branch the red-main repair card is looked for (DRE-6521):
    an open one is the target, as `repair-card`, and the diagnosis is a
    comment there. That costs one read, and only on the default branch.

    No card is `notice` (DRE-7453): the delivery step raises the medic's
    console alert, `medic:<repo>:<workflow file>`. There is no search for an
    open "Pipeline failure: <workflow>" card any more — a second failure while
    the alert is open is a raise of the same key, which the console answers
    `repeat`, so the duplicate suppression lives there. `failure_title` is
    still carried: it is the title of the card the client files when the
    console cannot be reached.

    A repair search that FAILED is `unknown`, never `notice`: the delivery
    step asks again before it raises, because a raise beside an open repair
    card is the duplicate DRE-6521 removed. A card that could not be read
    still names its target; the snapshot says why it carries no history.
    Never raises — no answer here must not cost the diagnosis.
    """
    title = failure_card_title(workflow)
    card = card_for_run(branch, log_text, own=own)
    snapshot: dict = {"failure_title": title}
    if card:
        kind, target = TARGET_CARD, card
    else:
        kind, target = TARGET_NOTICE, ""
        searched = repair_card_title(branch, workflow, head_sha, default_branch)
        if searched:
            try:
                import linear_ops  # local: only the Linear seam needs it

                found = linear_ops.find_open(searched)
            except Exception as e:  # noqa: BLE001 — any Linear/transport failure
                print(f"::warning::medic diagnosis: could not search for "
                      f"'{searched}' ({e}) — the delivery step will search "
                      f"again.", file=sys.stderr)
                kind = TARGET_UNKNOWN
            else:
                if found:
                    kind, target = TARGET_REPAIR_CARD, found
    snapshot.update(kind=kind, target=target)
    if target:
        try:
            snapshot.update(card_facts(target, detail=True))
        except Exception as e:  # noqa: BLE001
            snapshot["unreadable"] = f"the card could not be read from Linear ({e})"
    if snapshot_path:
        try:
            with open(snapshot_path, "w", encoding="utf-8") as f:
                json.dump(snapshot, f, indent=1, ensure_ascii=False)
        except OSError as e:
            print(f"::warning::medic diagnosis: snapshot not written ({e})",
                  file=sys.stderr)
    return snapshot


#: The heading the planning exit reads a card's criteria under
#: (`routing_verdict.acceptance_criteria` reads the `- [ ]` items beneath it).
CRITERIA_HEADING = "## Acceptance criteria"


def _one_line(text) -> str:
    """Run-supplied text as one line that cannot close a code span: the
    workflow name and the branch are agent-influenced (DRE-1996)."""
    return " ".join(str(text or "").split()).replace("`", "'")


def failure_card_body(report: str, *, workflow: str, branch: str,
                      head_sha: str, run_url: str) -> str:
    """The diagnosis the medic raises when no card is open: the agent's report,
    byte for byte, then an acceptance-criteria section this script writes.
    It is also the description of the fallback card the notice client files
    when the console cannot take the raise (DRE-7453), so that card is the
    one the medic filed before.

    DRE-6521. `linear_ops.py create` lands the card in Planning as new work
    owing a classification, and on 2026-10-09 the planning exit refused
    DRE-6512 because the report stated no exit condition: "the card states no
    acceptance criteria". The agent is never asked for the section. It is
    written here from the run's own facts, as checks a reviewer can make on
    the fixing pull request before it merges. A report posted as a comment on
    a card that already exists gets none of this.
    """
    import red_main_repair  # local: only the short sha needs it

    sha = _one_line(head_sha)[:red_main_repair.SHA_CHARS]
    criteria = (
        f"- [ ] The check that failed in `{_one_line(workflow)}` (run "
        f"`{_one_line(run_url)}`, commit `{sha}` on `{_one_line(branch)}`) "
        f"passes on the fixing pull request.",
        "- [ ] The pull request names this card and says what was wrong and "
        "what changed.",
    )
    gap = "\n" if report.endswith("\n") else "\n\n"
    return report + gap + CRITERIA_HEADING + "\n\n" + "\n".join(criteria) + "\n"


def post_declined(identifier: str, decision: Decision, run_url: str = "") -> None:
    """Write the refusal to the card, composed through the one receipt writer.

    The trailer is added HERE rather than at the CLI's `--act=` seam because
    this module owns the body: an act whose wording and whose composition live
    in one place is the shape every `reconcile.py` site has, and it is what
    lets `tests/test_act_emission.py` drive the real emission instead of
    proving only that a shell flag was spelled correctly.
    """
    import linear_ops  # local: only this function needs the Linear seam

    # The act name is a LITERAL here rather than `DECLINED_ACT`: the emission
    # guard reads this call statically (`check_act_receipts._receipt_act`) and
    # a constant reads back as "<computed>" — which proves the call is wrapped
    # but not WHICH act it wraps, so the registry's other direction (every
    # declared act is composed somewhere the guard can see) goes blind. Every
    # `reconcile.py` site spells it the same way. The two are pinned equal in
    # tests/test_medic_retry_honours_the_park.py.
    body = pipeline_act.receipt("retry-declined", declined_comment(decision, run_url))
    linear_ops.cmd_comment(identifier, body)


# --------------------------------------------------------------------------- #
# a plan run, re-run once (DRE-9487)                                           #
# --------------------------------------------------------------------------- #

#: What `attempt-current` prints when the newest attempt could not be read.
#: Never read as "someone re-ran it": the `retry` job's rerun fails open on it,
#: and the diagnosis, which resumes nothing on it, still raises its notice.
LATEST_UNREAD = "unread"

#: The causes the medic restarts a plan run for (`plan_restart`'s own words).
MEDIC_CAUSES = (plan_restart.CAUSE_ROTATION, plan_restart.CAUSE_TRANSIENT)


def latest_attempt(run_id: str, repo: str) -> int | None:
    """The run's newest attempt off `gh run view <id> --json attempt`, or None
    when the read fails or answers no whole number."""
    import subprocess  # local: only this read shells out

    try:
        done = subprocess.run(
            ["gh", "run", "view", str(run_id), "--repo", str(repo), "--json", "attempt"],
            capture_output=True, text=True, check=False, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        value = json.loads(done.stdout or "")
    except ValueError:
        return None
    attempt = value.get("attempt") if isinstance(value, dict) else None
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        return None
    return attempt


def attempt_current(run_id: str, failed_attempt, repo: str) -> str:
    """`current=true` when the run's newest attempt is still the failed one,
    else `current=false latest=<n|unread>`.

    Asked before either medic rerun of a plan run. The diagnosis can run for
    twenty minutes before the resume fires, and a person — or the sweep, once
    DRE-9492 builds its restart, which is not live yet — may have re-run the
    run meanwhile, so without it their attempt 3 could end and the medic
    re-run it as attempt 4. It reads GitHub only, never the receipt: the
    medic's own `transient-infrastructure` receipt from attempt 1 must not stop
    attempt 2's rotation rerun. What an unread attempt costs is medic.yml's to
    say: the `retry` job re-runs anyway, the diagnosis resumes nothing and
    raises its notice."""
    latest = latest_attempt(run_id, repo)
    if latest is None:
        print(f"::warning::medic: could not read the newest attempt of run "
              f"{run_id or '?'} — whether anyone re-ran it is unknown.",
              file=sys.stderr)
        return f"current=false latest={LATEST_UNREAD}"
    if latest == _attempt(failed_attempt):
        return "current=true"
    return f"current=false latest={latest}"


def restart_receipt(card: str, run_id: str, *, attempt, cause: str) -> bool:
    """Post `plan_restart`'s shared receipt on the card once — by the medic,
    for `cause`, naming the failed attempt. True when it was posted or was
    already there; False, with a `::warning::`, when the thread could not be
    read or the post did not land, so medic.yml warns and never fails.

    "Once" is a comment that already opens with `plan_restart.once_key`, read
    over the WHOLE thread: a busy epic must not bury the receipt
    `rotation_spent` reads before the next rotation rerun. A card or run id
    the key cannot name is the same warning, and nothing is read or posted."""
    import linear_ops  # local: only the Linear seam needs it
    # `plan_restart.receipt` composes through `pipeline_act.receipt` (the
    # act's declared emission, DRE-9486). Bound by that name so the act guard
    # (`check_act_receipts`) reads the body below as composed, which it is.
    from plan_restart import receipt

    try:
        key = plan_restart.once_key(card, run_id)
    except ValueError as e:
        print(f"::warning::medic: no restart receipt for card {card!r}, run "
              f"{run_id!r} — {e}.", file=sys.stderr)
        return False
    body = receipt(card, run_id, by=plan_restart.BY_MEDIC, cause=cause,
                   attempt=_attempt(attempt))
    try:
        bodies = linear_ops.comment_bodies(card, whole_thread=True)
    except Exception as e:  # noqa: BLE001 — any Linear/transport failure
        print(f"::warning::medic: could not read {card}'s thread ({e}), so the "
              f"'{key}' receipt was not posted.", file=sys.stderr)
        return False
    if any((existing or "").startswith(key) for existing in bodies):
        print(f"{card} already carries '{key}' — not posting a second.")
        return True
    try:
        landed = linear_ops.cmd_comment(card, body)
    except Exception as e:  # noqa: BLE001
        print(f"::warning::medic: the '{key}' receipt could not be posted on "
              f"{card} ({e}).", file=sys.stderr)
        return False
    if landed is not None:
        print(f"::warning::medic: the '{key}' receipt could not be posted on "
              f"{card} ({landed}).", file=sys.stderr)
        return False
    return True


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def write_snapshot(path: str, card: str, facts: dict | None) -> None:
    """Leave the gate's card read behind for the steps after it, or clear it.

    Stage 2 fix #23. The limit step de-duplicates its marker against the
    card's comments, and used to ask Linear for the same window this gate had
    just read. The file is `json.dumps` of the bodies' window, so the step's
    grep reads it the way it read `dump-comments`, over a narrower window: the
    gate's snapshot holds the 50 newest comments (`card_facts`), where
    `dump-comments` read the whole thread (DRE-5639). A marker for the same
    run that fell out of the newest 50 between attempts would be written a
    second time; that is unlikely, and a duplicate marker is harmless.

    `facts` None (no card, or a read that failed open) REMOVES the file: a
    stale snapshot from an earlier job on the same machine must never stand in
    for this card's read, and a missing file is what sends the step back to
    Linear. Never raises: telemetry for a later step must not take the gate
    down (every medic job `needs: classify`).
    """
    if not path:
        return
    try:
        if facts is None:
            if os.path.exists(path):
                os.remove(path)
            return
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(facts, card=card), f)
    except OSError as e:
        print(f"::warning::medic retry gate: card snapshot not written ({e})",
              file=sys.stderr)


def _decide_cli(args) -> int:
    log_text = _read(args.log)
    card = card_for_run(args.branch, log_text, own=own_run(
        args.event, args.head_repository, args.repository))
    stall = stream_watchdog.stall_from_log(log_text)
    # DRE-9487: the one reader of the rotation line the receipt step prints.
    rotation = credential_rotation.in_log(log_text)
    parked, witness, repeat = "", "", ""
    facts = None
    write_snapshot(args.snapshot, card or "", None)
    if card:
        try:
            facts = card_facts(card)
        except Exception as e:  # noqa: BLE001 — any Linear/transport failure
            # Fail OPEN: see the module docstring. Loud, because a retry taken
            # without the park read is the one this card exists to prevent.
            # The rotation rerun is the exception, and the line says so: it
            # reads its receipt, `needs-human` and `hand-built` off the card.
            unconsidered = (
                " The credential-rotation rerun was not considered because the "
                "card could not be read."
                if rotation and is_plan_workflow(args.workflow) else "")
            print(
                f"::warning::medic retry gate: could not read {card} ({e}) — "
                f"deciding on the run's own log alone.{unconsidered}",
                file=sys.stderr,
            )
            facts = None
        else:
            write_snapshot(args.snapshot, card, facts)
            # Stage 2 fix #23: a bookkeeping rerun is not new work, so the park
            # is not its business. The card is still read and still named —
            # the other two rules read its receipts, and medic.yml's limit
            # step writes its marker to the card printed below.
            if park_rule_applies(args.workflow):
                parked = park_reason(
                    state=facts["state"],
                    labels=facts["labels"],
                    receipts=facts["comments"],
                    run_started_at=args.run_started_at,
                )
            witness = turn_receipt(
                facts["comments"], run_started_at=args.run_started_at
            )
            repeat = repeat_stall(
                stall,
                [receipt.get("body") or "" for receipt in facts["comments"]],
                run_id=args.run_id,
                attempt=args.run_attempt,
            )
    # DRE-4847: the kill is read off the SAME log, no second fetch and no card
    # read. DRE-8239: its machine is named off the Jobs API reading medic.yml
    # made for this attempt, then the log; and on attempt 2 attempt 1's failed
    # log says whether this is the run's first kill or its second.
    kill = out_of_memory.from_log(log_text)
    if kill is not None:
        kill = out_of_memory.named(
            kill, *out_of_memory.machine_from_jobs(_read(args.jobs), job=kill.job))
    earlier_log = _read(args.prior_log) if args.prior_log else ""
    earlier_log = earlier_log if earlier_log.strip() else None
    refusal = out_of_memory_refusal(
        kill, attempt=args.run_attempt, earlier_log=earlier_log)
    if kill is not None and not refusal and _attempt(args.run_attempt) == 2 \
            and earlier_log is None:
        # Fail OPEN, out loud, the way an unreadable card is said above.
        print(
            f"::warning::medic retry gate: run {args.run_id or '?'} was killed "
            f"out of memory on attempt 2, and attempt 1's log could not be "
            f"read — counted as the run's first kill, so the retry was taken.",
            file=sys.stderr,
        )
    # DRE-8817: never back onto the runner service the run just failed on.
    # Asked on every attempt up to 2, whether or not the medic would still
    # retry, and only when medic.yml handed the workflow file: a hold also
    # skips the resume after a diagnosis (medic.yml's ninth exception).
    failed_service = ""
    if args.workflow_file and _attempt(args.run_attempt) <= 2:
        notes = (read_annotations(_read(args.annotations))
                 if args.annotations and os.path.exists(args.annotations) else None)
        failed_service, unreadable, note = failed_service_refusal(
            workflow_text=_read(args.workflow_file), jobs_text=_read(args.jobs),
            annotations=notes, log_text=log_text,
            columns={"ci": args.ci_runs_on, "short": args.short_runs_on,
                     "long": args.long_runs_on})
        if unreadable:
            print(f"::warning::medic retry gate: run {args.run_id or '?'} — "
                  f"{unreadable}, so the runner-service gate was not asked and "
                  f"the retry was taken as before.", file=sys.stderr)
        elif note:
            print(f"medic retry gate: {note}, so the retry is taken as before.",
                  file=sys.stderr)
    # DRE-9487: the rotation receipt is looked for over the whole thread, and
    # only where the rotation rule could fire — every other read is the window.
    thread = [receipt.get("body") or "" for receipt in (facts or {}).get("comments") or ()]
    if (rotation and card and facts is not None and is_plan_workflow(args.workflow)
            and _attempt(args.run_attempt) in (1, 2)):
        thread = rotation_thread(card, thread)
    lost = rotation and private_fix.untitled(args.workflow).lower() in REVIEW_WORKFLOWS
    decision = decide(
        parked_because=parked,
        execution=execution_from_log(log_text),
        turn_receipt=witness,
        repeat_stall=repeat,
        out_of_memory=refusal,
        first_kill=kill is not None and not refusal,
        # DRE-6882: the default branch's tip, read by medic.yml's gate step
        # for a push run on that branch and handed over as a flag — or, since
        # DRE-10783, a same-repository pull-request run's head branch's tip.
        superseded=superseded_on_default(
            args.event, args.branch, args.default_branch, args.head_sha,
            args.tip_sha, run_id=args.run_id,
            head_repository=args.head_repository, repository=args.repository,
        ),
        failed_service=failed_service,
        # DRE-9487: a plan run the token renewal killed, re-run once — only
        # on a card whose facts were read.
        rotation=rotation,
        workflow=args.workflow,
        card=card or "",
        attempt=args.run_attempt,
        run_id=args.run_id,
        card_read=facts is not None,
        labels=(facts or {}).get("labels") or (),
        thread=thread,
        review_again=review_starts_again(
            rotation=rotation, workflow=args.workflow, attempt=args.run_attempt,
            event=args.event, head_sha=args.head_sha, tip_sha=args.tip_sha),
        review_lost=lost_sign_in_refusal(args.run_attempt, args.event) if lost else "",
    )
    which = tip_branch(args.event, args.branch, args.default_branch,
                       args.head_repository, args.repository)
    if decision.retry and which and args.head_sha.strip() and not args.tip_sha.strip():
        # Fail OPEN, out loud, the way an unreadable card is said above: a
        # blip in one read must not silence a retry.
        print(
            f"::warning::medic retry gate: run {args.run_id or '?'} on commit "
            f"{args.head_sha.strip()[:SHORT_SHA]} — the "
            f"{which} branch's tip could not be read, "
            f"so the retry was taken.",
            file=sys.stderr,
        )
    print(f"retry={'true' if decision.retry else 'false'}")
    print(f"rule={decision.rule}")
    print(f"card={card or ''}")
    print(f"detail={decision.detail}")
    if not decision.retry:
        print(
            f"medic retry gate: NOT retrying — {decision.detail} "
            f"(rule: {decision.rule}).",
            file=sys.stderr,
        )
    return 0


def _superseded_cli(args) -> int:
    """`superseded` (DRE-10783): has the branch moved past the failed run
    since the retry gate asked? Two `key=value` lines for `$GITHUB_OUTPUT`,
    exit 0 whatever it read. A tip that was not read is `superseded=false`,
    said as a warning, so the diagnosis is delivered as it would be."""
    said = superseded_on_default(
        args.event, args.branch, args.default_branch, args.head_sha,
        args.tip_sha, run_id=args.run_id,
        head_repository=args.head_repository, repository=args.repository)
    which = tip_branch(args.event, args.branch, args.default_branch,
                       args.head_repository, args.repository)
    if which and args.head_sha.strip() and not args.tip_sha.strip():
        print(
            f"::warning::medic diagnosis: run {args.run_id or '?'} on commit "
            f"{args.head_sha.strip()[:SHORT_SHA]} — the {which} branch's tip "
            f"could not be read, so the diagnosis is delivered as it would be.",
            file=sys.stderr,
        )
    print(f"superseded={'true' if said else 'false'}")
    print(f"detail={said}")
    return 0


def _add_superseded_facts(parser) -> None:
    """The facts the superseded rule reads (DRE-6882, DRE-10783): the event
    that started the failed run, its commit, the repository's default branch,
    the tip of the branch the rule reads — which medic.yml reads only for a
    push run on the default branch or a same-repository pull-request run —
    and that run's head repository against this one. Absent means the rule
    does not apply."""
    parser.add_argument("--event", default="")
    parser.add_argument("--head-sha", default="")
    parser.add_argument("--default-branch", default="")
    parser.add_argument("--tip-sha", default="")
    parser.add_argument("--head-repository", default="")
    # This repository — medic.yml passes `$GITHUB_REPOSITORY`. Absent is "",
    # which reads no pull request's branch: the rule fails toward the retry.
    parser.add_argument("--repository", default="")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command")

    gate = sub.add_parser("decide")
    gate.add_argument("--branch", default="")
    gate.add_argument("--log", default="")
    gate.add_argument("--run-started-at", default="")
    # DRE-3991. Which run-attempt is asking — the one thing that tells this
    # run's own stall record from the last one's. `gh run rerun --failed`
    # reuses the run id, so the attempt is half of the answer, not a detail.
    gate.add_argument("--run-id", default="")
    gate.add_argument("--run-attempt", default="")
    # Stage 2 fix #23. The failed workflow's name, which decides whether the
    # park rule applies (`park_rule_applies`). Absent means the rule applies.
    gate.add_argument("--workflow", default="")
    # DRE-6851. The failed step's name off the Jobs API. The rule that read it
    # went with the change-set route (DRE-8021); medic.yml still passes it, so
    # it is still taken, and read by nothing.
    gate.add_argument("--failed-step", default="")
    # Stage 2 fix #23. Where to leave the card read for the limit step, so it
    # does not ask Linear for the same comments again (`write_snapshot`).
    gate.add_argument("--snapshot", default="")
    # DRE-6882, DRE-10783: the facts the superseded rule reads.
    _add_superseded_facts(gate)
    # DRE-8239. Two reads medic.yml makes only for a run whose log carries a
    # kill: the Jobs API's answer for this attempt, which names the machine,
    # and — on attempt 2 — attempt 1's failed log, which says whether this is
    # the run's first kill. A missing or empty file is a read that failed.
    gate.add_argument("--jobs", default="")
    gate.add_argument("--prior-log", default="")
    # DRE-8817. The runner-service gate's reads: the run's workflow file at its
    # head, each failed job's annotations (`read_annotations`), and the three
    # columns' effective values. With no workflow file the gate is not asked.
    gate.add_argument("--workflow-file", default="")
    gate.add_argument("--annotations", default="")
    gate.add_argument("--ci-runs-on", default="")
    gate.add_argument("--short-runs-on", default="")
    gate.add_argument("--long-runs-on", default="")

    # DRE-10783: the superseded rule, asked again after the diagnosis.
    moved = sub.add_parser("superseded")
    moved.add_argument("--branch", default="")
    moved.add_argument("--run-id", default="")
    _add_superseded_facts(moved)

    # DRE-8817: the ids whose annotations medic.yml reads, one per line.
    failed = sub.add_parser("failed-jobs")
    failed.add_argument("--jobs", default="")

    # Stage 2 fix #23: the diagnosis agent's card, read before it starts.
    target = sub.add_parser("diagnosis-target")
    target.add_argument("--branch", default="")
    target.add_argument("--workflow", default="")
    target.add_argument("--snapshot", default="")
    # DRE-6521: on the default branch the red-main repair card is looked for
    # first, by the title the repair loop files it under.
    target.add_argument("--head-sha", default="")
    target.add_argument("--default-branch", default="")
    # DRE-9487: the failed run's log, so a plan run's diagnosis finds its
    # epic the way the retry gate does (`card_for_run`). A missing or empty
    # file is a log that names no card.
    target.add_argument("--log", default="")
    # Whose run it is (`own_run`): one that is not our own names no card.
    target.add_argument("--event", default="")
    target.add_argument("--head-repository", default="")
    target.add_argument("--repository", default="")

    # DRE-9487: is the failed attempt still the run's newest?
    current = sub.add_parser("attempt-current")
    current.add_argument("--run-id", required=True)
    current.add_argument("--attempt", required=True)
    current.add_argument("--repo", required=True)

    # DRE-9487: the shared plan-run restart receipt, posted once.
    restart = sub.add_parser("restart-receipt")
    restart.add_argument("--card", required=True)
    restart.add_argument("--run-id", required=True)
    restart.add_argument("--attempt", required=True)
    restart.add_argument("--cause", required=True, choices=MEDIC_CAUSES)

    # DRE-6521: the same repair-card lookup, asked again by the delivery step
    # immediately before it creates a card.
    repair = sub.add_parser("repair-card")
    repair.add_argument("--workflow", default="")
    repair.add_argument("--head-sha", default="")
    repair.add_argument("--branch", default="")
    repair.add_argument("--default-branch", default="")

    # DRE-6521: a new failure card's description, criteria appended.
    body = sub.add_parser("failure-card-body")
    body.add_argument("--report", required=True)
    body.add_argument("--workflow", default="")
    body.add_argument("--branch", default="")
    body.add_argument("--head-sha", default="")
    body.add_argument("--run-url", default="")

    # DRE-7453: the workflow part of the medic's notice key.
    wf_file = sub.add_parser("notice-workflow-file")
    wf_file.add_argument("--path", default="")
    wf_file.add_argument("--repo", default="")

    note = sub.add_parser("post")
    note.add_argument("--card", required=True)
    note.add_argument("--rule", required=True)
    note.add_argument("--detail", required=True)
    note.add_argument("--run-url", default="")

    args = parser.parse_args(argv)
    if args.command == "decide":
        return _decide_cli(args)
    if args.command == "superseded":
        return _superseded_cli(args)
    if args.command == "failed-jobs":
        for job in failed_jobs(_read(args.jobs)):
            if isinstance(job.get("id"), int):
                print(job["id"])
        return 0
    if args.command == "diagnosis-target":
        found = diagnosis_target(args.branch, args.workflow, args.snapshot,
                                 head_sha=args.head_sha,
                                 default_branch=args.default_branch,
                                 log_text=_read(args.log) if args.log else "",
                                 own=own_run(args.event, args.head_repository,
                                             args.repository))
        # Three `key=value` lines for $GITHUB_OUTPUT, each one line.
        print(f"kind={found['kind']}")
        print(f"target={found['target']}")
        print(f"title={found['failure_title']}")
        return 0
    if args.command == "repair-card":
        # Prints the open repair card's identifier or nothing; exit 1 when the
        # search did not answer, so the step creates nothing on it.
        try:
            found = open_repair_card(args.branch, args.workflow, args.head_sha,
                                     args.default_branch)
        except Exception as e:  # noqa: BLE001 — any Linear/transport failure
            print(f"::warning::medic diagnosis: could not search for the "
                  f"red-main repair card ({e}).", file=sys.stderr)
            return 1
        if found:
            print(found)
        return 0
    if args.command == "failure-card-body":
        with open(args.report, encoding="utf-8") as f:
            report = f.read()
        sys.stdout.write(failure_card_body(
            report, workflow=args.workflow, branch=args.branch,
            head_sha=args.head_sha, run_url=args.run_url))
        return 0
    if args.command == "notice-workflow-file":
        print(notice_workflow_file(args.path, args.repo))
        return 0
    if args.command == "attempt-current":
        # One line, exit 0 whatever it read: the step reads the line.
        print(attempt_current(args.run_id, args.attempt, args.repo))
        return 0
    if args.command == "restart-receipt":
        return 0 if restart_receipt(args.card, args.run_id, attempt=args.attempt,
                                    cause=args.cause) else 1
    if args.command == "post":
        decision = Decision(DECLINE, args.rule, args.detail)
        print(declined_comment(decision, run_url=args.run_url))
        post_declined(args.card, decision, run_url=args.run_url)
        return 0
    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
