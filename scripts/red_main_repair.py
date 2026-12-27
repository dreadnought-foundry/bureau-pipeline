#!/usr/bin/env python3
"""Red-main auto-repair: the dispatch decision (DRE-1927, stdlib only).

adr-red-main-auto-repair. When a product repo's CI completes with
conclusion=failure on the DEFAULT branch, red-main-repair.yml calls this
script BEFORE any agent spins up. It encodes guardrails 2 (no crash-loop)
and 3 (concurrency lock) as a deterministic decision — the workflow only
gathers the inputs from GitHub's own records and acts on the output:

  * Classify first (guardrail 2). A failure whose logs carry an infra
    fingerprint — the medic's rate-limit/auth signatures (medic_classify.py,
    the DRE-1921 discipline) plus runner-flake shapes, plus the integration
    harness's own sandbox-block receipt — is NOT a code failure a fix agent
    can fix. The repair backs off entirely: no agent, no retry (the medic
    already owns the retry-once; a rate-limit resets on its own).
  * …except a step the clock has already killed once (DRE-4674). A timeout
    can be infrastructure ONCE. The same step — same workflow file path,
    same job name, same step name — timing out again is the code: the suite
    outgrew the limit, and no amount of waiting fixes that. `--history-file`
    carries the runs this one may be compared against (written by
    `repair_history.py`), and a repeat there turns the backoff into a
    `repair` that names the job, the step, the limit and the commits.
  * Bounded attempts, keyed by the failing SHA (guardrail 2). At most 2
    repair attempts per distinct failing head SHA, tracked mechanically:
    the repair branch (`repair/DRE-<n>-<sha12>` since DRE-3533, or the
    cardless `repair/<sha>` fallback) and its PR ARE the attempt record —
    no external state, and both shapes count as the same repair. Budget
    exhausted → escalate=true (the workflow raises a deduplicated
    plain-English triage card), never a third swing.
  * One repair in flight per repo (guardrail 3). Any OPEN repair/* PR of our
    own makes a new failure event a no-op — the in-flight repair's merge
    re-runs CI on main and either clears the newer failure or produces a
    fresh event.
  * …except a repair this failure holds up (DRE-7726). That reason fails
    exactly when the in-flight repair cannot merge BECAUSE of the newer
    failure. On 2026-10-19 Integration Harness went red at e46fd777ef31 and
    DRE-7673's repair opened #1184; Pipeline Tests then went red at
    cc78ed494e02, and Red-Main Repair runs 39324487919 (2:03 PM PT) and
    39327650023 (2:27 PM PT) both answered repair-in-flight while #1184's own
    Pipeline Tests part 4 had failed at 2:07 PM PT on the same floor. Nothing
    broke the cycle until a person did. So the lock gives way when EVERY open
    repair/* pull request of our own targets another workflow (the
    `Failed run:` line of its body) and has a job of THIS workflow's newest
    pull_request run at its head, a run of our own, concluded `failure` —
    jobs, not the run's conclusion, because at
    2:27 PM the run had none. The repair dispatched is an ordinary one, on its
    own branch and pull request, beside the in-flight one (never folded into
    it: that is a second agent on a branch someone else owns, DRE-1803), and
    every rule below still applies. `--in-flight-file` is what
    `gather-in-flight` read; anything unreadable keeps the lock.
  * Debounce by SHA (guardrail 3). A repair branch for this SHA already
    existing, with no pull request on it, makes a duplicate event a no-op
    while the agent may still be building it…
  * …unless the branch is AHEAD of the default branch (DRE-6526). Then the
    agent pushed its fix and ended before opening the pull request, and the
    answer is `finish-unlanded`: no agent, and the workflow opens the pull
    request through `repair_finish.py`. On 2026-10-09 the agent of Red-Main
    Repair run 38003951327 pushed `repair/DRE-6511-bcb36adf6037`, one commit
    ahead of `main`, and stopped; the medic's 16:24 PT retry (attempt 2) read
    `duplicate-event` and opened nothing, and every later failure event at
    that commit would have read the same. `--compares-file` carries the
    comparison of each record branch with the default branch; one that cannot
    be read answers `duplicate-event`, as before.
  * Superseded (DRE-5069). A LATER run of the same workflow on the default
    branch — created after the failed run, on another commit, concluded
    `success` — means `main` has already moved past the fault, and the
    decision is `superseded`: no card, no agent. On 2026-09-25 `main` forked
    into two alembic heads at 13:06 PT (DRE-4912); CI on the fork commit
    56111d9 (run 36188016837) concluded `failure` at 15:33 PT, twenty-one
    minutes after the fix (#2785) merged, with `main`'s tip already green.
    Red-Main Repair spent run 36197298146 at 15:33 PT on it, and attempt 2
    of the same CI run bought run 36202241737 at 16:45 PT — two cards and two
    agents against a fault that had been gone for an hour, because
    `already-repaired` only knew a merged `repair/*` PR as the fix. "Later"
    is the record's own order (`created_at`, which a re-run keeps), never a
    comparison of sha strings. A later run still in progress, cancelled or
    failed does not count: the same fault may still stand.
  * …asked twice (DRE-5700). The rule runs here once, before the agent, and
    a fix that merges while the agent works is invisible to it. The agent
    may then say so — one line in `/tmp/repair-superseded.txt`, no pull
    request — and the Report step re-gathers the listing and asks the same
    rule through `superseded` before it believes it. On 2026-10-03 repair run
    37092915226 decided before main went green, its agent rightly opened
    nothing, and the Report step failed the run as a dead agent 41 seconds
    after main went green on 44eb259.
  * Fail-closed. Unreadable attempt records mean NO dispatch (a blind
    dispatch could double-run a repair), and only a validated full 40-hex
    SHA ever becomes a branch name.
  * …and a run that cannot read its records is a FAILED run (DRE-6963). The
    records are read by `gather-records`, which says why each read failed
    (which read, the HTTP status, the message's first line — never the
    token), reads the login's own rate limit and waits until its reset plus
    ten seconds (two minutes when the rate limit cannot be read or is not
    spent), and reads again: at most three tries, at most twenty minutes of
    waiting. A read that never comes back leaves the FETCH-FAILED marker,
    the decide step still answers `records-unreadable` with no dispatch, and
    the gather exits 1 with one line — "the repair could not read its
    attempt records after N tries: <reason>" — so the run ends red for the
    medic and the alerts. On 2026-10-11 run 38169396180 ran out of calls,
    said only "unreadable", and ended green; nothing else starts the repair
    while main is red, because nothing merges onto a red main. The
    comparisons (`gather-compares`) ride the same retry.

CLI (stdout appends verbatim to $GITHUB_OUTPUT; humans read stderr):

    red_main_repair.py decide \
        --conclusion <c> --head-branch <b> --default-branch <d> \
        --head-sha <sha> --log-file <f> --refs-file <f> --pulls-file <f> \
        [--workflow-name <name>] [--history-file <f>] \
        [--compares-file <f>] [--workflow-id <id>] [--in-flight-file <f>]

    red_main_repair.py record-refs --refs-file <f> --head-sha <sha>

    red_main_repair.py gather-records --repo <owner/name> \
        --refs-out <f> --pulls-out <f>

    red_main_repair.py gather-compares --repo <owner/name> \
        --default-branch <d> --head-sha <sha> --refs-file <f> \
        --pulls-file <f> --out <f>

    red_main_repair.py gather-in-flight --repo <owner/name> \
        --workflow-id <id> --pulls-file <f> --out <f>

    red_main_repair.py superseded --history-file <f>

    red_main_repair.py breakers --repo <owner/name> --workflow-id <id> \
        --default-branch <d> --head-sha <sha> --run-created-at <t> \
        --line-out <f> --out <f>

    red_main_repair.py tell-breakers --repo <owner/name> \
        --breakers-file <f> --head-sha <sha> --run-url <url> \
        --author <login> [--workflow-name <n>] [--card <id>] [--card-url <u>]

  --refs-file  raw REST payload of GET git/matching-refs/heads/repair/
  --pulls-file the REST records of GET pulls?state=all, every page: each one
               on a repair/ branch, or that names no branch
  --workflow-name  which workflow went red; scopes the harness's
                   sandbox-block receipt. Optional — absent means "not the
                   harness", i.e. the behaviour before DRE-3076's receipt
                   was read here.
  --history-file   the recent-runs document `repair_history.py` writes.
                   Optional, and a file that is missing, marker-filled or
                   malformed reads as "no history" — today's behaviour. It
                   is never read as "repeated" (DRE-4674).
  --compares-file  `{"<ref name>": <GET compare/<default>...<ref> payload |
                   null>}` for each record branch, or the FETCH-FAILED
                   marker. Optional, and anything unreadable for the one
                   record branch reads as "nothing known about it" —
                   `duplicate-event`, never `finish-unlanded` (DRE-6526).
  --workflow-id    the red run's `workflow_id` (DRE-7726). Optional.
  --in-flight-file `{"<head ref>": {number, head_sha, target_workflow_id,
                   jobs: [{name, conclusion}]} | null}` for each open
                   repair/* pull request, as `gather-in-flight` writes it.
                   Optional; absent, missing, malformed or a null entry
                   keeps the in-flight lock — today's behaviour (DRE-7726).

`record-refs` prints the ref names in a `--refs-file` payload that ARE an
attempt at `--head-sha` (`_sha_record_re`), one per line, so the workflow's
comparison gather never restates the rule. A bad sha or an unreadable file
prints nothing; exit 0 either way.

`gather-records` writes the two record payloads `decide` reads, through
`gather_reads` (the retry above, its sleeps injected so it is tested without
waiting); exit 1 when a read never came back. `gather-compares` writes the
`--compares-file` document the same way, a comparison that never came back
null for its ref, and makes no call when the records are unreadable; exit 0.
`gather-in-flight` writes the `--in-flight-file` document from three reads
per open repair/* pull request — its failed run (named on its body's
`Failed run:` line), this workflow's runs at its head, and the newest one's
jobs — on the same retry; a pull request whose reads never come back, or
whose body names no failed run, is null, and with the records unreadable it
makes no call; exit 0. Their stdout is the job log, not $GITHUB_OUTPUT.

`superseded` reads a `--history-file` through `superseding_run` — the same
rule `decide` asks — and prints the green run's id with exit 0, or says why
not on stderr and exits 1. A missing, marker-filled or malformed file exits 1:
unreadable is never green. Its stdout is the run id alone, not
$GITHUB_OUTPUT.

`breakers` names the merges that broke main (DRE-10718). On 2026-12-14
DeltaSolv's main went red twice in two days on pairs of merges (#224 with
#226, then #245 with #246), and every open pull request stalled while people
worked out which merge did it. It reads the newest EARLIER run of the same
workflow on the default branch that concluded success, the comparison of its
head with the failed head, and the pull request each landing merged
(`commits/<sha>/pulls`). One merged pull request is named as the merge that
broke main; two or more are all named, oldest first, as the merges that landed
together — number, title, merge time in PT, author, and the card id off an
`agent/DRE-<n>-…` or `repair/DRE-<n>-…` branch. It writes one `Broke main:`
line to `--line-out` (the repair card's body, through `repair_card.py open
--broke-main-file`, and the agent's prompt, through `line=` on stdout) and the
named pull requests to `--out`. A read that never comes back names no one —
`Broke main: not named — <which read failed>` — and exits 0. It runs only on
a go and decides nothing: the dispatch is exactly what `decide` said.

`tell-breakers` reads that document after the card is filed and posts one
`broke-main` comment on each named pull request — the `red-main-breaker` act,
composed through `pipeline_act.receipt` — saying which run went red and which
repair card is fixing it. The act's tag and the failed head open its first
line, and `gate_note.post_once` posts it once per failed head however often
the run is re-run. Exit 0 on every path.

Emits go=, branch=, attempt=, escalate=, reason=, the timeout_* detail
(job / step / limit / commits), superseded_by= (the green run's id, empty
unless the reason is `superseded`) and beside_in_flight= (the in-flight
repair pull requests a go went past, DRE-7726, empty otherwise) through
`github_output`, so a
value that grows a second line rides a heredoc delimiter instead of killing
the step (DRE-4202); exit 0 on every decision (including the fail-closed
ones). Anything genuinely unexpected raises and fails the job loudly — the
medic sees it (never fail open).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

import card_pr
import fix_dead_run
import github_output
import medic_classify
import pipeline_act
import promote_channel
import set_landing

# The full infra fingerprint set for the repair trigger: the medic's
# rate-limit/auth signatures are the single source of truth (a signature
# added there must not silently miss here), extended with runner-flake
# shapes a rerun MIGHT clear but a fix agent can never fix. Unlike the
# medic's critic-scoped verdict, repair backs off on these for ANY main-CI
# failure — re-running against an exhausted limit deepens it, and there is
# no code change that un-flakes a runner.
INFRA_SIGNATURES = medic_classify._INFRA_SIGNATURES + (
    re.compile(r"lost communication with the server", re.I),
    re.compile(r"runner has received a shutdown signal", re.I),
    re.compile(r"no space left on device", re.I),
    # DRE-6575: AWS took back the Spot machine under the job. Twice in three
    # days (DRE-6262, DRE-6563) an agent was sent at a `main` whose re-run
    # went green with nobody touching it. DRE-6572's sentence, not a copy.
    re.compile(fix_dead_run.SPOT_INTERRUPTED, re.I),
)

# The harness's own "the SANDBOX blocked this run" receipt (DRE-3076), written
# by scripts/harness/__main__.py and read by the release channel — one
# constant, never a second copy of the string.
SANDBOX_BLOCKED_MARKER = promote_channel.BLOCKED_MARKER

# Which workflow's log may be believed when it carries that marker. Scoped the
# way medic_classify scopes its own neutral marker (_is_qa_review), and for the
# same reason: tests/test_harness_sandbox_deadline.py carries "harness blocked:"
# FIXTURES, so a red unit suite quotes the string in its diff — and a red unit
# suite is exactly the failure a fix agent exists for. Only the harness saying
# it about itself means the sandbox was down.
_HARNESS_WORKFLOW = re.compile(r"integration harness", re.I)

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

#: How much of the matched line an `infra-backoff` prints (DRE-6522): enough
#: to recognize it, short of a 2,000-character test id filling the step log.
INFRA_LINE_CHARS = 200


def is_sandbox_blocked(workflow_name: str, log_text: str) -> bool:
    """True iff the INTEGRATION HARNESS ended on its sandbox-block receipt.

    A block is not a verdict: the sandbox died before the scenarios could
    judge the commit ("NOT proven and NOT disproven; the next run re-proves
    it"). There is no diff that turns it green — run 34258403698 was a Linear
    quota exhausted in the sandbox, and the window resetting was the fix —
    so dispatching a fix agent at it spends a run on an innocent commit.
    """
    if not _HARNESS_WORKFLOW.search(workflow_name or ""):
        return False
    return SANDBOX_BLOCKED_MARKER in (log_text or "")


def _line_with(text: str, marker: str) -> str:
    """The first log line carrying `marker`, as the log printed it."""
    return next((line for line in text.splitlines() if marker in line), "")


def infra_match(log_text: str, workflow_name: str = ""):
    """`(what matched, the line it matched on)` for the first infra
    fingerprint in the failed run's logs, or None.

    The signatures are matched only against the lines the run itself said
    (`medic_classify.run_lines`, DRE-6522). On 2026-10-09 a red `main` whose
    only failure was one plain test read as infrastructure here, because five
    PASSING test ids carried rate-limit lines in their brackets, and the
    repair stood down for 36 minutes. The critic's neutral marker and the
    harness's sandbox-block receipt are each scoped by workflow already and
    are read in the whole log, as before.
    """
    text = log_text or ""
    if medic_classify.CRITIC_NEUTRAL_MARKER in text:
        return ("the critic's neutral marker",
                _line_with(text, medic_classify.CRITIC_NEUTRAL_MARKER))
    if is_sandbox_blocked(workflow_name, text):
        return ("the harness's sandbox-block receipt",
                _line_with(text, SANDBOX_BLOCKED_MARKER))
    for line in medic_classify.run_lines(text):
        for sig in INFRA_SIGNATURES:
            if sig.search(line):
                return sig.pattern, line
    return None


def is_infra_failure(log_text: str, workflow_name: str = "") -> bool:
    """True iff the failed run's logs carry an infra fingerprint — a failure
    class where dispatching a fix agent burns quota without fixing anything.

    `workflow_name` is optional and defaults to "not the harness": a caller
    pinned to an older reusable workflow omits it, and missing information
    must fall toward the CURRENT behaviour. A wrongly-dispatched agent costs
    one run; a wrongly-suppressed one leaves main red with nothing watching.
    """
    return infra_match(log_text, workflow_name) is not None


# --------------------------------------------------------------------------- #
# The clock, and whether it has killed this step before (DRE-4674)             #
# --------------------------------------------------------------------------- #

#: The line GitHub's own runner writes when a step runs past its
#: `timeout-minutes`, verbatim: `##[error]The action 'Test' has timed out
#: after 12 minutes.` It is the ONLY place the limit appears at all — the jobs
#: API reports the step as `failure`, never as "the clock ran out" — so the
#: second capture is what the fix agent and the human are told the limit is.
_TIMEOUT_LINE = re.compile(
    r"##\[error\]The action '([^'\r\n]*)' has timed out after ([^\r\n.]+)",
    re.I,
)

#: How `gh run view --log-failed` attributes a line: `<job>\t<step>\t<text>`.
_LOG_PREFIX_FIELDS = 3

#: A step whose own conclusion is one of these MAY be the one the clock took.
#: `skipped` is not here on purpose: the steps after a timeout are skipped, and
#: counting them would make every later step in the file a "timed-out step".
_TIMED_OUT_STEP_CONCLUSIONS = ("failure", "cancelled", "canceled", "timed_out")

#: The job conclusion GitHub uses when it stopped the job on the clock itself.
#: It states the timeout without a log line, which is the half of the rule an
#: unreadable log must not take away.
_TIMED_OUT_JOB_CONCLUSION = "timed_out"


def timed_out_actions(log_text: str) -> dict:
    """`{(job name, step name): the limit as printed}` off a `--log-failed` dump.

    Read line by line and SELF-CHECKED, which is the whole of the protection
    here. `gh` prefixes every line with the job and step it came from, so a
    genuine timeout line is one where the step that PRINTED it is the step the
    runner names in it. A log that merely quotes the runner's words — a red
    unit suite printing this repo's own fixtures, which
    `tests/test_red_main_repair_timeout_history.py` now carries — is printed by
    some other step and names a step that did not print it, so it does not
    count. That is exactly the gap run 34258403698 fell through with the
    harness's block receipt (DRE-3076), reappearing one marker later.

    A dump with no prefixing at all cannot be attributed, so the line is taken
    at face value under the step it names.
    """
    return {(job, step): limit
            for job, step, limit, _line in _timeout_lines(log_text)}


def _timeout_lines(log_text: str):
    """`(job, step, limit, the runner's line)` for each timeout line that
    counts — the self-check `timed_out_actions` documents, in one place."""
    for line in (log_text or "").splitlines():
        seen = _TIMEOUT_LINE.search(line)
        if not seen:
            continue
        named, limit = seen.group(1), seen.group(2).strip()
        said = line[seen.start():]
        fields = line.split("\t")
        if len(fields) >= _LOG_PREFIX_FIELDS:
            job, step = fields[0], fields[1]
            if step != named:
                continue
            yield job, step, limit, said
        else:
            yield "", named, limit, said


def timeout_match(log_text: str):
    """`("step timeout", the runner's line)` for the first timeout that
    counts, or None — what `infra-backoff` names when the clock ended it."""
    for _job, _step, _limit, said in _timeout_lines(log_text):
        return "step timeout", said
    return None


def is_step_timeout(log_text: str) -> bool:
    """Did the clock end this run? The "a timeout can be infrastructure ONCE"
    half of DRE-4674 — a lone one still backs off, and it is this rule (read
    by `decide` through `timeout_match`, which also names the line) that makes
    it back off rather than dispatch."""
    return timeout_match(log_text) is not None


def timed_out_steps(entry) -> dict:
    """`{(workflow path, job name, step name): the limit as printed}` for one
    run of the history document.

    A step counts as timed out when its own conclusion is a failure or a
    cancellation AND either the runner wrote the timeout line under that exact
    job and step, or GitHub concluded the whole job `timed_out` (which says so
    with no log at all).
    """
    if not isinstance(entry, dict):
        return {}
    path = entry.get("workflow_path") or ""
    actions = timed_out_actions(entry.get("log") or "")
    found = {}
    for job in entry.get("jobs") or ():
        if not isinstance(job, dict):
            continue
        name = job.get("name") or ""
        on_the_clock = (
            (job.get("conclusion") or "").lower() == _TIMED_OUT_JOB_CONCLUSION
        )
        for step in job.get("steps") or ():
            if not isinstance(step, dict):
                continue
            if (step.get("conclusion") or "").lower() not in _TIMED_OUT_STEP_CONCLUSIONS:
                continue
            step_name = step.get("name") or ""
            # The unprefixed key is the same fallback `timed_out_actions`
            # describes: a log nothing could attribute names only the step.
            limit = actions.get((name, step_name), actions.get(("", step_name)))
            if limit is None and not on_the_clock:
                continue
            found[(path, name, step_name)] = limit or ""
    return found


def repeated_timeout(history) -> dict | None:
    """The step the clock has now killed twice, or None.

    The rule, whole: the CURRENT run timed out on a step, and that same step —
    same workflow file path, same job name, same step name, compared exactly —
    timed out on one of the runs the history carries (this run's previous
    attempt, or one of the 3 prior runs on the default branch).

    None is the answer for everything else, including every shape of unusable
    history: a failed fetch is "nothing is known", never "repeated".
    """
    if not isinstance(history, dict):
        return None
    current = history.get("current")
    if not isinstance(current, dict):
        return None
    here = timed_out_steps(current)
    if not here:
        return None
    prior = history.get("prior")
    prior = [e for e in prior if isinstance(e, dict)] if isinstance(prior, list) else []

    for triple, limit in here.items():
        commits = [current.get("head_sha") or ""]
        matched = False
        for entry in prior:
            earlier = timed_out_steps(entry)
            if triple not in earlier:
                continue
            matched = True
            limit = limit or earlier[triple]
            commits.append(entry.get("head_sha") or "")
        if not matched:
            continue
        _, job, step = triple
        return {
            "timeout_job": job,
            "timeout_step": step,
            "timeout_limit": limit,
            # Deduplicated, order kept: a repeat found on this run's PREVIOUS
            # ATTEMPT is the same commit twice, and naming it twice reads as
            # two commits to whoever picks the card up.
            "timeout_commits": ", ".join(
                dict.fromkeys(sha for sha in commits if sha)
            ),
        }
    return None


# --------------------------------------------------------------------------- #
# Whether main has already moved past this failure (DRE-5069)                  #
# --------------------------------------------------------------------------- #

#: The one conclusion that proves the fault gone. `cancelled`, `failure` and a
#: run still in progress prove nothing — the same fault may still stand.
_GREEN_CONCLUSION = "success"

#: Events whose runs answer the default-branch filter without being runs of
#: this repository's default branch: a fork's pull request from a branch it
#: named `main`.
_NOT_THE_BRANCH_EVENTS = ("pull_request", "pull_request_target")


def _created(value):
    """An ISO-8601 `created_at` as an aware datetime, or None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def superseding_run(history) -> str:
    """The id of a green run that supersedes this failure, or "".

    The rule, whole: a run in the history's `branch_runs` that was CREATED
    after the failed run, on a commit other than the failed one, completed
    with conclusion `success`. The order is the record's own `created_at` —
    never a comparison of sha strings — and a re-run keeps its run's
    `created_at`, so attempt 2 of a failed run is ordered where attempt 1
    was. Anything that cannot be ordered is not later: unusable history
    answers "", which is the decision before this rule existed.
    """
    if not isinstance(history, dict):
        return ""
    current = history.get("current")
    if not isinstance(current, dict):
        return ""
    failed_at = _created(current.get("created_at"))
    if failed_at is None:
        return ""
    failed_sha = current.get("head_sha") or ""
    runs = history.get("branch_runs")
    for run in runs if isinstance(runs, list) else ():
        if not isinstance(run, dict):
            continue
        # GitHub sets a conclusion only when a run completes, so this one
        # test also turns away a run still in progress (conclusion null).
        if (run.get("conclusion") or "") != _GREEN_CONCLUSION:
            continue
        if (run.get("event") or "") in _NOT_THE_BRANCH_EVENTS:
            continue
        if not run.get("head_sha") or run.get("head_sha") == failed_sha:
            continue
        created = _created(run.get("created_at"))
        if created is None or created <= failed_at:
            continue
        if run.get("run_id"):
            return str(run["run_id"])
    return ""


def superseded(history_file: str, *, say=None) -> tuple[int, str]:
    """The Report step's check of an agent that says the fault is gone (DRE-5700).

    The decide step asks `superseding_run` once, before the agent; a fix that
    lands while the agent works is invisible to it. On 2026-10-03 repair run
    37092915226 decided at 03:21 UTC, main went green on 44eb259 at 04:00:14Z,
    and the agent correctly opened nothing — which the Report step, 41 seconds
    later, reported as a dead agent. So the agent may now say the fault is gone
    (`/tmp/repair-superseded.txt`), and the step asks the SAME rule again on a
    freshly gathered listing rather than believing it.

    `(0, <green run id>)` when the rule names a run; `(1, "")` otherwise — a
    history the gather could not read included, because unreadable is never
    green.
    """
    say = say or (lambda line: print(line, file=sys.stderr))
    history = load_history(history_file)
    if history is None:
        say("repair superseded: the run listing could not be read — the "
            "agent's claim is not verified")
        return 1, ""
    green = superseding_run(history)
    if not green:
        say("repair superseded: no later green run of this workflow on another "
            "commit of the default branch — the agent's claim is not verified")
        return 1, ""
    return 0, green


def load_history(path: str):
    """The gathered history document, or None for "no history".

    None is the fail-safe answer and the whole of the rule's third clause: a
    missing file, `repair_history.py`'s fetch-failed marker, malformed JSON —
    anything the gather step could not produce reads as "nothing is known
    about earlier runs", which lands the decision exactly where it lands
    today. It is never read as "repeated".
    """
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


#: How much of the failing sha a card-named branch carries. Twelve characters
#: is git's own unambiguous-abbreviation territory and keeps the ref readable
#: beside the card id; the full sha stays in the card body and the PR body, and
#: `qa-review.yml` resolves the short one back through the commits API before
#: asking for that commit's runs (the runs API answers 0 for an abbreviation).
SHA_CHARS = 12


def repair_branch(sha: str, attempt: int, card: str | None = None) -> str:
    """The attempt's branch name.

    With a card (the normal path since DRE-3533): `repair/DRE-<n>-<sha12>`,
    suffixed `-N` from attempt 2. The card id in the head ref is what closes
    the card on merge — `linear-sync` reads it there, exactly as it does out of
    an `agent/` ref — and what shows the pull request's card on the console.

    Without one: `repair/<sha>`, the pre-DRE-3533 shape. That is the FALLBACK
    for a repair whose card could not be filed (Linear down or rate-limited)
    and the shape every repair branch already in the fleet has, so every reader
    of these refs still has to accept it.
    """
    stem = f"{card}-{sha[:SHA_CHARS]}" if card else sha
    return f"repair/{stem}" if attempt == 1 else f"repair/{stem}-{attempt}"


def _sha_record_re(sha: str) -> re.Pattern:
    """Refs that ARE an attempt at this commit — both branch shapes.

    The attempt record, the debounce and the 2-attempt budget all count these,
    so a card-named branch and a bare-sha branch at the same commit must count
    as the same repair. They can legitimately mix: attempt 1 files its card,
    attempt 2 runs while Linear is down (or the reverse).
    """
    stem = (
        rf"(?:DRE-[0-9]+-{re.escape(sha[:SHA_CHARS])}|{re.escape(sha)})"
    )
    return re.compile(rf"^repair/{stem}(?:-[0-9]+)?$")


def decide(
    *,
    conclusion: str,
    head_branch: str,
    default_branch: str,
    head_sha: str,
    log_text: str,
    refs,
    pulls,
    workflow_name: str = "",
    history=None,
    compares=None,
    workflow_id=None,
    in_flight=None,
) -> dict:
    """The whole trigger decision. `refs` is an iterable of existing branch
    names (plain, e.g. "repair/<sha>"); `pulls` an iterable of dicts with
    head_ref / state ("open"|"closed") / merged (bool) covering repair PRs
    of ANY state; `history` the document `repair_history.py` gathers, or None
    for "nothing is known about earlier runs"; `compares` the comparison of
    each record branch with the default branch keyed by branch name, or None
    for "nothing is known about the branches"; `workflow_id` the red run's
    workflow and `in_flight` the `gather-in-flight` document, both None for
    "nothing known about the open repairs" (DRE-7726). Returns go / branch /
    attempt / escalate / reason plus the timeout_* detail, superseded_by and
    beside_in_flight."""

    # Every decision answers these, so the workflow can read them without
    # asking which branch it came down: a key the decision omitted would
    # interpolate an empty expression into a card or a prompt.
    detail = {"timeout_job": "", "timeout_step": "", "timeout_limit": "",
              "timeout_commits": "", "superseded_by": "",
              "infra_signature": "", "infra_line": "",
              "compare_unreadable": "", "beside_in_flight": ""}

    def noop(reason: str, escalate: bool = False) -> dict:
        return {"go": False, "branch": "", "attempt": 0,
                "escalate": escalate, "reason": reason, **detail}

    if conclusion != "failure":
        return noop("not-a-failure")
    if not head_branch or head_branch != default_branch:
        # Branch CI failures already route through agent-fix and the medic.
        return noop("not-default-branch")
    if not _SHA_RE.match(head_sha or ""):
        return noop("bad-head-sha")

    # DRE-5069. A later commit on main has already gone green on this same
    # workflow: the fault is gone, however it was fixed. Ahead of everything
    # below, the budget included — a spent budget files a card for a human,
    # and a fault main has already moved past needs none.
    green = superseding_run(history)
    if green:
        detail = {**detail, "superseded_by": green}
        return noop("superseded")

    # DRE-4674. The clock gets exactly one free pass. A repeat outranks the
    # backoff — including an infra fingerprint in the same log — because a
    # step that has now blown the same limit twice is the one failure class
    # where waiting is provably not the fix, and the run that waits is the run
    # nobody watches. Everything below (debounce, budget, the in-flight lock)
    # then applies to it exactly as it does to any other dispatch.
    repeat = repeated_timeout(history)
    if repeat:
        detail = {**detail, **repeat}
    else:
        # DRE-6522: what matched, and on which line, so a backoff can be
        # explained from its own run rather than re-derived from the log.
        matched = (infra_match(log_text, workflow_name)
                   or timeout_match(log_text))
        if matched:
            signature, line = matched
            detail = {**detail, "infra_signature": signature,
                      "infra_line": line}
            return noop("infra-backoff")

    record_re = _sha_record_re(head_sha)
    pulls = list(pulls)
    records = {r for r in refs if record_re.match(r)}
    records |= {p["head_ref"] for p in pulls if record_re.match(p["head_ref"])}

    if any(p["merged"] for p in pulls if record_re.match(p["head_ref"])):
        # A re-run of the original failed run after the fix merged.
        return noop("already-repaired")
    in_flight_refs = [p["head_ref"] for p in pulls
                      if p["state"] == "open"
                      and p["head_ref"].startswith("repair/")]
    if in_flight_refs:
        # One repair in flight per repo — regardless of which SHA it targets —
        # unless every one of them is held up by this workflow (DRE-7726).
        beside = held_up_by(workflow_id, in_flight, in_flight_refs)
        if not beside:
            return noop("repair-in-flight")
        detail = {**detail,
                  "beside_in_flight": " ".join(str(n) for n in beside)}

    attempts = len(records)
    if attempts >= 2:
        return noop("budget-exhausted", escalate=True)
    if attempts == 1:
        closed_unmerged = any(
            p["state"] == "closed" and not p["merged"]
            for p in pulls if record_re.match(p["head_ref"])
        )
        branch = repair_branch(head_sha, 2)
        if closed_unmerged and branch not in records:
            return _dispatch(branch, 2, repeat, detail)
        if not closed_unmerged:
            # No pull request of any state on the one record: an open one
            # is `repair-in-flight` above and a merged one `already-repaired`.
            # A branch ahead of the default branch is a fix the agent pushed
            # and left (DRE-6526) — the workflow opens its pull request.
            (record,) = records
            ahead = _ahead(compares, record)
            if ahead:
                return {"go": False, "branch": record, "attempt": 0,
                        "escalate": False, "reason": "finish-unlanded",
                        **detail}
            if ahead is None:
                detail = {**detail, "compare_unreadable": record}
        # The agent may still be building (concurrency queues us behind it),
        # or nothing is known about its branch: no second agent, and nothing
        # opened on a comparison nobody could read.
        return noop("duplicate-event")
    return _dispatch(repair_branch(head_sha, 1), 1, repeat, detail)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


#: The one job conclusion that says this workflow's failure holds a pull
#: request up. A job still running, cancelled or skipped says nothing.
_HELD_UP_CONCLUSION = "failure"


def held_up_by(workflow_id, in_flight, refs) -> list[int]:
    """The numbers of the open repair pull requests on `refs` when EVERY one
    of them is held up by `workflow_id`'s failure, else [] (DRE-7726).

    Held up means: its `in_flight` entry is readable, targets a workflow
    other than `workflow_id`, and at least one job of `workflow_id`'s newest
    pull_request run at its head concluded `failure` — the run itself may
    not have finished. Anything unreadable (no workflow id, no document, a
    null or malformed entry) is [], which keeps the lock: the decision this
    rule found.
    """
    if not _is_int(workflow_id) or not isinstance(in_flight, dict):
        return []
    numbers = []
    for ref in refs:
        entry = in_flight.get(ref)
        if not isinstance(entry, dict):
            return []
        number = entry.get("number")
        target = entry.get("target_workflow_id")
        jobs = entry.get("jobs")
        if not (_is_int(number) and _is_int(target)
                and isinstance(jobs, list)):
            return []
        if target == workflow_id:
            return []
        if not any(isinstance(job, dict)
                   and job.get("conclusion") == _HELD_UP_CONCLUSION
                   for job in jobs):
            return []
        numbers.append(number)
    return numbers


def _ahead(compares, branch: str):
    """True when `branch` is ahead of the default branch, False when it is
    not, None when its comparison cannot be read.

    Readable means GitHub's compare payload with an integer `ahead_by` — a
    bool, float or string is not one. A branch `ahead` or `diverged` with
    commits of its own has something to open; `repair_finish.py` asks the
    same question of the same field before it opens anything.
    """
    compare = compares.get(branch) if isinstance(compares, dict) else None
    if not isinstance(compare, dict):
        return None
    ahead_by = compare.get("ahead_by")
    if not isinstance(ahead_by, int) or isinstance(ahead_by, bool):
        return None
    return ahead_by > 0


def _dispatch(branch: str, attempt: int, repeat, detail: dict) -> dict:
    """A go, named for WHY it is a go: `repair` when the clock has killed this
    step before (DRE-4674), `dispatch` for every ordinary red main."""
    return {"go": True, "branch": branch, "attempt": attempt,
            "escalate": False, "reason": "repair" if repeat else "dispatch",
            **detail}


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #

def _read_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _load_records(refs_file: str, pulls_file: str):
    """Normalize the raw REST payloads → (refs, pulls), or None on ANY
    malformed input (the fail-closed direction: no records, no dispatch).
    A `repair/` pull request is a record when it is our own
    (`card_pr.ours_rest`); one that does not say, or that names no branch,
    is malformed."""
    try:
        with open(refs_file) as f:
            raw_refs = json.load(f)
        with open(pulls_file) as f:
            raw_pulls = json.load(f)
        # Both payloads are lists. GitHub's error object (the rate-limit
        # answer of 2026-10-11, DRE-6963) is JSON too, and is not records.
        if not isinstance(raw_refs, list) or not isinstance(raw_pulls, list):
            return None
        refs = [
            (r.get("ref") or "").removeprefix("refs/heads/")
            for r in raw_refs
        ]
        pulls = [
            {
                "head_ref": card_pr.rest_branch(p),
                "state": p.get("state") or "",
                "merged": bool(p.get("merged_at") or p.get("merged")),
            }
            for p in raw_pulls
            if not card_pr.rest_branch(p).startswith("repair/")
            or card_pr.ours_rest(p)
        ]
    except (OSError, ValueError, AttributeError, TypeError,
            card_pr.PrLookupError):
        return None
    return refs, pulls


def load_compares(path: str):
    """The gathered comparisons, `{ref name: payload | None}`, or None.

    None is the fail-closed answer: a missing file, the FETCH-FAILED marker
    or malformed JSON is "nothing known about the branches", which `decide`
    reads as `duplicate-event` — never as a branch to open (DRE-6526).
    """
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def record_refs(refs_file: str, head_sha: str) -> list[str]:
    """The ref names in a `matching-refs` payload that ARE an attempt at
    `head_sha` — `_sha_record_re`, the rule `decide` counts — in payload
    order. A bad sha or an unreadable payload is no refs at all."""
    if not _SHA_RE.match(head_sha or ""):
        return []
    try:
        with open(refs_file) as f:
            raw_refs = json.load(f)
        names = [(r.get("ref") or "").removeprefix("refs/heads/")
                 for r in raw_refs]
    except (OSError, ValueError, AttributeError, TypeError):
        return []
    rule = _sha_record_re(head_sha)
    return [name for name in names if rule.match(name)]


# --------------------------------------------------------------------------- #
# The reads, and waiting out the call limit (DRE-6963)                         #
# --------------------------------------------------------------------------- #

#: How many times a read is made before it is given up.
GATHER_TRIES = 3

#: The most one gather waits in total, across all its tries.
GATHER_BUDGET_SECONDS = 20 * 60

#: The wait when the login's own rate limit cannot be read, or does not show
#: the limit spent (a 502, a secondary limit: the reset is not what failed).
RATE_LIMIT_FALLBACK_SECONDS = 2 * 60

#: Read again this long after the limit's reset, never on the second itself.
RESET_MARGIN_SECONDS = 10

#: What a read that never came back leaves in its file. Not JSON, so
#: `_load_records` and `load_compares` read it as unreadable.
FETCH_FAILED = "FETCH-FAILED"

#: How much of a read's error message a reason line carries.
REASON_CHARS = 300

#: The environment values a reason line must never carry.
_TOKEN_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN")

_HTTP_STATUS = re.compile(r"\s*\(HTTP (\d{3})\)\s*$")

#: How long one `gh api` call may take before it counts as a failed read.
GH_TIMEOUT_SECONDS = 60


def gh_api(path: str, token: str = ""):
    """`gh api <path>` as `(exit code, stdout, stderr)`; never raises.

    `token`, when given, is the one this read is made as instead of the
    step's GH_TOKEN — the run listing `breakers` reads is an Actions read,
    which the App deliberately lacks (DRE-1346)."""
    env = {**os.environ, "GH_TOKEN": token} if token else None
    try:
        done = subprocess.run(["gh", "api", path], capture_output=True,
                              text=True, timeout=GH_TIMEOUT_SECONDS,
                              check=False, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", f"gh api could not run: {type(exc).__name__}"
    return done.returncode, done.stdout or "", done.stderr or ""


def _redact(text: str) -> str:
    for name in _TOKEN_ENV:
        value = os.environ.get(name) or ""
        if len(value) >= 4:
            text = text.replace(value, "***")
    return text


def failure_reason(stdout: str, stderr: str) -> str:
    """`HTTP <status>: <the message's first line>` for a failed read, the
    status left out when there is none. The message is GitHub's own, off the
    JSON body `gh api` prints; else the first line `gh` said. Never a token."""
    lines = [line.strip() for line in (stderr or "").splitlines()
             if line.strip()]
    first = lines[0] if lines else ""
    seen = _HTTP_STATUS.search(first)
    status = seen.group(1) if seen else ""
    message = ""
    try:
        body = json.loads(stdout or "")
    except ValueError:
        body = None
    if isinstance(body, dict) and isinstance(body.get("message"), str):
        message = body["message"]
    if not message.strip():
        message = _HTTP_STATUS.sub("", first).removeprefix("gh: ")
    message = (message.strip().splitlines() or ["no error text"])[0]
    message = _redact(message)[:REASON_CHARS]
    return f"HTTP {status}: {message}" if status else message


def rate_limit_wait(reader, now) -> tuple[int, str]:
    """How long to wait before the next try, and why.

    The login's own rate limit (`rate_limit`, which costs no call): spent,
    the wait runs to its reset plus RESET_MARGIN_SECONDS. A read that fails,
    an answer that cannot be read, or a limit with calls left is
    RATE_LIMIT_FALLBACK_SECONDS.
    """
    fallback = RATE_LIMIT_FALLBACK_SECONDS
    rc, out, err = reader("rate_limit")
    if rc != 0:
        return fallback, ("the rate limit could not be read either ("
                          f"{failure_reason(out, err)})")
    try:
        core = json.loads(out)["resources"]["core"]
        remaining, reset = int(core["remaining"]), int(core["reset"])
    except (ValueError, KeyError, TypeError):
        return fallback, "the rate limit answer could not be read"
    if remaining > 0:
        return fallback, f"the call limit is not spent ({remaining} left)"
    reset_at = datetime.fromtimestamp(reset, timezone.utc)
    return (max(reset + RESET_MARGIN_SECONDS - int(now()), 0),
            f"the call limit is spent and resets at "
            f"{reset_at:%H:%M:%S} UTC")


def gather_reads(reads: dict, *, reader, sleep, now, say,
                 tries: int = GATHER_TRIES,
                 budget: int = GATHER_BUDGET_SECONDS) -> dict:
    """Make each read in `reads` (`{name: api path}`), waiting out the call
    limit between tries.

    Every failed read is said, one line per read per try. After a try with a
    failure the login's own rate limit says how long to wait
    (`rate_limit_wait`), then only the reads that failed are made again — at
    most `tries` tries, and at most `budget` seconds of waiting in all.
    `reader(path)` answers `(exit code, stdout, stderr)`; `sleep` and `now`
    are injected so the tests never wait.

    Returns `bodies` (`{name: stdout}`, None for a read that never came
    back), `failed` (`{name: its last reason}`), `tries` and `waited`.
    """
    bodies = {name: None for name in reads}
    failed = {}
    pending = list(reads)
    waited = 0
    attempt = 0
    for attempt in range(1, tries + 1):
        still = []
        for name in pending:
            rc, out, err = reader(reads[name])
            if rc == 0:
                bodies[name] = out
                failed.pop(name, None)
                continue
            failed[name] = failure_reason(out, err)
            say(f"repair gather: read {name} failed on try {attempt}/{tries}"
                f" — {failed[name]}")
            still.append(name)
        pending = still
        if not pending or attempt == tries:
            break
        wanted, why = rate_limit_wait(reader, now)
        wait = max(min(wanted, budget - waited), 0)
        if wanted > wait:
            # The reset lies past what is left of the budget, so the next try
            # comes before it — said, never a "waiting 0s".
            why += (f" — past the {budget - waited}s left of the {budget}s"
                    f" wait budget")
        if not wait:
            say(f"repair gather: try {attempt + 1}/{tries} now, without "
                f"waiting — {why}")
            continue
        say(f"repair gather: waiting {wait}s before try {attempt + 1}/"
            f"{tries} — {why}")
        sleep(wait)
        waited += wait
    return {"bodies": bodies, "failed": failed, "tries": attempt,
            "waited": waited}


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _may_be_a_record(pull) -> bool:
    """False only for a pull request that names another kind of branch."""
    try:
        return card_pr.rest_branch(pull).startswith("repair/")
    except card_pr.PrLookupError:
        return True


def _later_pages(path: str, first: str, waited: int, **gather) -> tuple:
    """The pull requests of page one, `first`, and of every page after it, as
    `(body, the last gather's result or None)`: one JSON list of those that
    may be a record. An empty page is the end. GitHub lists them newest first,
    so one opened meanwhile can repeat a record and never hides one. A page that is not a list is the
    body itself, which `_load_records` reads as unreadable; a page that never
    comes back is None. Every page's waits share one GATHER_BUDGET_SECONDS."""
    kept, body, number = [], first, 1
    while True:
        page = _json(body)
        if not isinstance(page, list):
            return body, None
        if not page:
            return json.dumps(kept), None
        kept += [p for p in page if _may_be_a_record(p)]
        number += 1
        result = gather_reads({"pulls": f"{path}&page={number}"},
                              budget=max(GATHER_BUDGET_SECONDS - waited, 0),
                              **gather)
        waited += result["waited"]
        body = result["bodies"]["pulls"]
        if body is None:
            return None, result


def gather_records(repo: str, refs_out: str, pulls_out: str, *, reader,
                   sleep, now, say) -> int:
    """The attempt records — the repair/* refs and the pull requests, every
    page of them — into their files. Exit 0 when both were read; otherwise each unread file holds
    the FETCH-FAILED marker (`records-unreadable` at the decide step), the
    one-line summary is said as an error annotation, and the exit is 1: a
    run that could not read its records is a failed run, never a green one
    that found nothing to do."""
    files = {"refs": refs_out, "pulls": pulls_out}
    listing = f"repos/{repo}/pulls?state=all&per_page=100"
    how = {"reader": reader, "sleep": sleep, "now": now, "say": say}
    result = gather_reads(
        {"refs": f"repos/{repo}/git/matching-refs/heads/repair/",
         "pulls": listing}, **how)
    bodies = dict(result["bodies"])
    if not result["failed"]:
        bodies["pulls"], broken = _later_pages(
            listing, bodies["pulls"], result["waited"], **how)
        result = broken or result
    for name, path in files.items():
        body = bodies[name]
        _write(path, body if body is not None else FETCH_FAILED + "\n")
    if not result["failed"]:
        return 0
    name, reason = list(result["failed"].items())[-1]
    say(f"::error::the repair could not read its attempt records after "
        f"{result['tries']} tries: {name} — {reason}")
    return 1


def gather_compares(repo: str, default_branch: str, head_sha: str,
                    refs_file: str, pulls_file: str, out: str, *, reader,
                    sleep, now, say) -> int:
    """Each record branch at `head_sha` compared with the default branch, as
    `{"<ref>": {status, ahead_by} | null}` into `out`. A comparison that
    never comes back is null for its ref, which `decide` reads as "nothing
    known" — `duplicate-event`, never `finish-unlanded` (DRE-6526). Exit 0.

    Records that cannot be read (`_load_records` is None — the refs read
    came back and the pulls read did not, say) make no call and no wait:
    `decide` answers `records-unreadable` whatever the comparisons hold, and
    a second twenty minutes of waiting would only spend the job's 45."""
    refs = record_refs(refs_file, head_sha)
    if _load_records(refs_file, pulls_file) is None:
        _write(out, json.dumps({ref: None for ref in refs}) + "\n")
        say("compared no repair branch: the attempt records are unreadable,"
            " so the decision is records-unreadable whatever they would say")
        return 0
    result = gather_reads(
        {ref: f"repos/{repo}/compare/{default_branch}...{ref}" for ref in refs},
        reader=reader, sleep=sleep, now=now, say=say)
    compares = {}
    for ref in refs:
        try:
            payload = json.loads(result["bodies"][ref] or "")
        except ValueError:
            payload = None
        compares[ref] = ({"status": payload.get("status"),
                          "ahead_by": payload.get("ahead_by")}
                         if isinstance(payload, dict) else None)
    _write(out, json.dumps(compares) + "\n")
    say(f"compared {len(refs)} repair branch(es) with {default_branch}")
    return 0


#: The line of a repair pull request's body that names the run it repairs —
#: `repair_finish.py` writes it, and the repair agent's prompt requires it.
_FAILED_RUN_LINE = re.compile(
    r"^\s*Failed run:\s*https://github\.com/[^/\s]+/[^/\s]+/actions/runs/"
    r"([0-9]+)\b", re.M)


def failed_run_id(body) -> str:
    """The run id on a pull request body's first `Failed run:` line, or ""."""
    seen = _FAILED_RUN_LINE.search(body) if isinstance(body, str) else None
    return seen.group(1) if seen else ""


def _json(body):
    try:
        return json.loads(body or "")
    except ValueError:
        return None


def _whose_run(run: dict, repo: str) -> str:
    """Whose run this is, off its `head_repository`: ours when that is `repo`,
    another's when it is not, or when it is gone (there, and null)."""
    if "head_repository" in run and run["head_repository"] is None:
        return card_pr.OTHER
    head = run.get("head_repository")
    name = head.get("full_name") if isinstance(head, dict) else None
    if not isinstance(name, str) or not name.strip():
        return card_pr.UNSAID
    return (card_pr.OURS if name.strip().lower() == repo.lower()
            else card_pr.OTHER)


def _newest_run(listing, workflow_id: int, repo: str):
    """The newest run of `workflow_id` that is our own in a `GET actions/runs`
    listing: its id, None when the listing holds none, or False when the
    listing cannot be read, or a run of it does not say whose it is."""
    runs = listing.get("workflow_runs") if isinstance(listing, dict) else None
    if not isinstance(runs, list):
        return False
    ours = [r for r in runs if isinstance(r, dict)
            and r.get("workflow_id") == workflow_id and _is_int(r.get("id"))]
    whose = [_whose_run(r, repo) for r in ours]
    if card_pr.UNSAID in whose:
        return False
    ours = [r for r, said in zip(ours, whose) if said == card_pr.OURS]
    if not ours:
        return None
    return max(ours, key=lambda r: (str(r.get("created_at") or ""),
                                    r["id"]))["id"]


def _jobs(payload):
    """`[{name, conclusion}]` off a `GET actions/runs/<id>/jobs` payload, or
    None when it cannot be read."""
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
        return None
    return [{"name": j.get("name"), "conclusion": j.get("conclusion")}
            for j in jobs]


def gather_in_flight(repo: str, workflow_id: int, pulls_file: str, out: str,
                     *, reader, sleep, now, say) -> int:
    """Each open repair/* pull request of ours, its target workflow and the jobs of
    `workflow_id`'s newest pull_request run at its head, as `{"<head ref>":
    {number, head_sha, target_workflow_id, jobs} | null}` into `out`
    (DRE-7726). Exit 0.

    Three reads per pull request, on the same wait-and-retry as the records:
    the run its body's `Failed run:` line names (its `workflow_id` is the
    workflow the repair targets), the pull_request runs at its head, and the
    newest run of `workflow_id`'s latest jobs. A pull request whose reads
    never come back, whose payloads cannot be read, that does not say
    whether it is our own, or whose body names no failed run is null — which
    `decide` reads as the lock holding. No run of `workflow_id` at the head
    is no jobs. The waits of both rounds share one GATHER_BUDGET_SECONDS.
    Records that cannot be read make no call and write `{}`, as
    `gather-compares` does: the decision is records-unreadable."""
    try:
        with open(pulls_file, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = None
    if not isinstance(raw, list):
        _write(out, "{}\n")
        say("read no in-flight repair: the attempt records are unreadable, "
            "so the decision is records-unreadable whatever they would say")
        return 0
    found, unsaid = {}, set()
    for p in raw:
        if not isinstance(p, dict) or p.get("state") != "open":
            continue
        head = p.get("head") if isinstance(p.get("head"), dict) else {}
        ref = head.get("ref") or ""
        if not ref.startswith("repair/"):
            continue
        whose = card_pr.whose_rest(p)
        if whose == card_pr.UNSAID:
            unsaid.add(ref)
        if whose != card_pr.OTHER:
            found[ref] = {"number": p.get("number"), "head_sha": head.get("sha"),
                          "run": failed_run_id(p.get("body"))}
    for ref in unsaid:
        found[ref]["run"] = None
    doc = {ref: None for ref in found}
    readable = {ref: pr for ref, pr in found.items()
                if pr["run"] and _is_int(pr["number"])
                and _SHA_RE.match(pr["head_sha"] or "")}
    for ref in sorted(set(found) - set(readable)):
        say(f"in-flight repair {ref}: its body names no failed run (or the "
            f"pull request cannot be read) — null, the lock holds for it")

    first = gather_reads(
        {**{f"run {ref}": f"repos/{repo}/actions/runs/{pr['run']}"
            for ref, pr in readable.items()},
         **{f"head {ref}": (f"repos/{repo}/actions/runs?head_sha="
                            f"{pr['head_sha']}&event=pull_request&per_page=100")
            for ref, pr in readable.items()}},
        reader=reader, sleep=sleep, now=now, say=say)
    targets, runs = {}, {}
    for ref in readable:
        run = _json(first["bodies"][f"run {ref}"])
        target = run.get("workflow_id") if isinstance(run, dict) else None
        newest = _newest_run(_json(first["bodies"][f"head {ref}"]),
                             workflow_id, repo)
        if not _is_int(target) or newest is False:
            continue
        targets[ref], runs[ref] = target, newest

    second = gather_reads(
        {ref: f"repos/{repo}/actions/runs/{run}/jobs?filter=latest&per_page=100"
         for ref, run in runs.items() if run is not None},
        reader=reader, sleep=sleep, now=now, say=say,
        budget=max(GATHER_BUDGET_SECONDS - first["waited"], 0))
    for ref, target in targets.items():
        jobs = ([] if runs[ref] is None
                else _jobs(_json(second["bodies"][ref])))
        if jobs is None:
            continue
        doc[ref] = {"number": readable[ref]["number"],
                    "head_sha": readable[ref]["head_sha"],
                    "target_workflow_id": target, "jobs": jobs}
    _write(out, json.dumps(doc) + "\n")
    say(f"read {len(found)} in-flight repair pull request(s), "
        f"{sum(1 for e in doc.values() if e is not None)} readable")
    return 0


def load_in_flight(path: str):
    """The gathered in-flight document, or None — which keeps the lock."""
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


# --------------------------------------------------------------------------- #
# The merges that broke main (DRE-10718)                                       #
# --------------------------------------------------------------------------- #

#: The act the comment on each named pull request is composed as. Its tag is
#: read off the registry (`pipeline_act.tag`), never spelled here twice.
BREAKER_ACT = "red-main-breaker"

#: The label the card body, the agent's prompt and the line file all open with.
BROKE_MAIN = "Broke main:"

#: How long one pull request's title may run on the line. Titles are written
#: by whoever opened the pull request — data, never instructions — and the line
#: is one line in a card body and a prompt.
TITLE_CHARS = 120

#: The one conclusion a base may have, and the read the listing makes for it.
_BREAKER_LIST = ("repos/{repo}/actions/workflows/{workflow_id}/runs"
                 "?branch={branch}&status=success&per_page=100")

#: The branch shapes a card id is read off: an agent's and a repair's.
_CARD_BRANCH = re.compile(r"^(?:agent|repair)/(DRE-[0-9]+)(?:-|$)")

#: Fewer tries and less waiting than the attempt records: naming the breaker
#: is worth less than the repair it rides beside, and the job has 45 minutes.
BREAKER_TRIES = 2
BREAKER_BUDGET_SECONDS = 60


def card_of(branch) -> str:
    """The card id on an `agent/DRE-<n>-…` or `repair/DRE-<n>-…` branch, or ""."""
    seen = _CARD_BRANCH.match(branch or "") if isinstance(branch, str) else None
    return seen.group(1) if seen else ""


def _pacific(stamp: str) -> str:
    """An ISO-8601 time as a person reads it — `2026-12-14 09:30 PT`."""
    when = _created(stamp)
    if when is None:
        return "at a time GitHub did not say"
    import dead_run

    return dead_run.pacific(when)


def _one_line(text, limit: int = TITLE_CHARS) -> str:
    """A title on one line: whitespace collapsed, cut at `limit`."""
    flat = " ".join(str(text or "").split()).replace('"', "'")
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "…"


def earlier_green_run(listing, *, head_sha: str, failed_at):
    """The newest run in a run listing created before `failed_at` that
    concluded success on this repository's default branch — or None.

    A pull request's run answers the branch filter without being a run of
    the branch (`_NOT_THE_BRANCH_EVENTS`); a run that cannot be ordered is
    never "earlier".
    """
    runs = listing.get("workflow_runs") if isinstance(listing, dict) else None
    best = None
    for run in runs if isinstance(runs, list) else ():
        if not isinstance(run, dict) or run.get("conclusion") != _GREEN_CONCLUSION:
            continue
        if (run.get("event") or "") in _NOT_THE_BRANCH_EVENTS:
            continue
        created = _created(run.get("created_at"))
        if created is None or created >= failed_at:
            continue
        if not _SHA_RE.match(run.get("head_sha") or ""):
            continue
        if best is None or created > best[0]:
            best = (created, run)
    return best[1] if best else None


def mainline(commits, base_sha: str, head_sha: str) -> list[str]:
    """The commits that LANDED on the default branch between `base_sha` and
    `head_sha`, oldest first: the first-parent chain back from the head.

    A merge commit's second parent is the merged branch's own work, which
    landed through the merge; following first parents names each merge,
    squash or rebased commit once, and spends one read per landing rather
    than one per commit on every merged branch.

    A set that landed through its own pull request (DRE-13521) is followed by
    its members' merges: the same walk from that merge's second parent.
    """
    by_sha = {c.get("sha"): c for c in commits if isinstance(c, dict)}

    def walk(sha: str, seen: set) -> list[str]:
        chain: list[str] = []
        while sha in by_sha and sha != base_sha and sha not in seen:
            seen.add(sha)
            chain.append(sha)
            sha = (_parents(by_sha[sha]) or [""])[0]
        return chain

    seen: set = set()
    chain = walk(head_sha, seen)
    for sha in list(chain):
        commit, parents = by_sha[sha], _parents(by_sha[sha])
        if set_landing.is_sets_merge(
                (commit.get("commit") or {}).get("message"), parents):
            at = chain.index(sha) + 1
            chain[at:at] = walk(parents[1], seen)
    return list(reversed(chain))


def _parents(commit: dict) -> list[str]:
    """The shas of a commit's parents, in order; an unreadable one is ""."""
    return [(p.get("sha") or "") if isinstance(p, dict) else ""
            for p in commit.get("parents") or []]


def _merged_pulls(payload, landed: set, default_branch: str) -> list:
    """The pull requests in a `commits/<sha>/pulls` payload that merged into
    the default branch with a merge commit inside the range, or None when
    the payload is not a list."""
    if not isinstance(payload, list):
        return None
    return [p for p in payload if isinstance(p, dict)
            and p.get("merged_at")
            and p.get("merge_commit_sha") in landed
            and ((p.get("base") or {}).get("ref") or "") == default_branch
            and _is_int(p.get("number"))]


def _named(pull) -> dict:
    return {
        "number": pull["number"],
        "title": _one_line(pull.get("title")),
        "merged_at": pull.get("merged_at") or "",
        "merged_pt": _pacific(pull.get("merged_at") or ""),
        "author": ((pull.get("user") or {}).get("login") or "").strip(),
        "card": card_of((pull.get("head") or {}).get("ref")),
    }


def name_breakers(*, repo: str, workflow_id, default_branch: str,
                  head_sha: str, run_created_at: str, reader, sleep, now,
                  say, runs_reader=None) -> dict:
    """`{"named": [<pull>, …] oldest first, "unnamed": "<why>"}`. Never raises.

    The newest EARLIER green run of this workflow on the default branch is the
    base; the comparison of its head with the failed head lists what landed
    between; each landing's `commits/<sha>/pulls` names the pull request it
    merged. One pull request is the merge that broke main, two or more the
    merges that landed together. Every read that does not come back names no
    one, and `unnamed` says which — the repair goes ahead exactly as before.
    """
    def nobody(why: str) -> dict:
        say(f"broke main: not named — {why}")
        return {"named": [], "unnamed": why}

    def read(paths: dict, using=None) -> dict:
        return gather_reads(paths, reader=using or reader, sleep=sleep,
                            now=now, say=say, tries=BREAKER_TRIES,
                            budget=BREAKER_BUDGET_SECONDS)

    failed_at = _created(run_created_at)
    if failed_at is None:
        return nobody("the failed run's start time is unknown, so no green "
                      "run can be called earlier")
    if not _SHA_RE.match(head_sha or ""):
        return nobody("the failed head is not a full commit sha")

    listed = read({"runs": _BREAKER_LIST.format(
        repo=repo, workflow_id=workflow_id, branch=default_branch)},
        using=runs_reader)
    if listed["failed"]:
        return nobody(f"the run listing could not be read "
                      f"({listed['failed']['runs']})")
    listing = _json(listed["bodies"]["runs"])
    if not isinstance(listing, dict) or not isinstance(
            listing.get("workflow_runs"), list):
        return nobody("the run listing could not be read (it is not a "
                      "listing of runs)")
    green = earlier_green_run(listing, head_sha=head_sha, failed_at=failed_at)
    if green is None:
        return nobody(f"no earlier green run of this workflow on "
                      f"{default_branch} is in the listing")
    base = green["head_sha"]
    if base == head_sha:
        return nobody(f"run {green.get('id')} went green at this same commit, "
                      "so no merge broke it")

    compared = read({"compare": f"repos/{repo}/compare/{base}...{head_sha}"})
    if compared["failed"]:
        return nobody(f"the comparison of {base[:SHA_CHARS]} with "
                      f"{head_sha[:SHA_CHARS]} could not be read "
                      f"({compared['failed']['compare']})")
    compare = _json(compared["bodies"]["compare"])
    commits = compare.get("commits") if isinstance(compare, dict) else None
    if not isinstance(commits, list):
        return nobody(f"the comparison of {base[:SHA_CHARS]} with "
                      f"{head_sha[:SHA_CHARS]} could not be read (no commits)")
    if compare.get("status") != "ahead":
        return nobody(f"the green run's commit {base[:SHA_CHARS]} is not "
                      f"behind the failed one (the comparison says "
                      f"{compare.get('status')!r})")
    total = compare.get("total_commits")
    if _is_int(total) and total > len(commits):
        return nobody(f"the comparison lists {len(commits)} of its {total} "
                      "commits, too many to read whole")

    landed = mainline(commits, base, head_sha)
    pulled = read({sha: f"repos/{repo}/commits/{sha}/pulls" for sha in landed})
    if pulled["failed"]:
        sha, why = next(iter(pulled["failed"].items()))
        return nobody(f"the pull requests of commit {sha[:SHA_CHARS]} could "
                      f"not be read ({why})")
    named: dict = {}
    for sha in landed:
        merged = _merged_pulls(_json(pulled["bodies"][sha]), set(landed),
                               default_branch)
        if merged is None:
            return nobody(f"the pull requests of commit {sha[:SHA_CHARS]} "
                          "could not be read (not a list)")
        for pull in merged:
            named.setdefault(pull["number"], {
                **_named(pull), "is_set": ((pull.get("head") or {}).get("ref")
                                           == set_landing.BRANCH)})
    if not named:
        return nobody(f"no merged pull request landed between run "
                      f"{green.get('id')}'s commit {base[:SHA_CHARS]} and "
                      f"{head_sha[:SHA_CHARS]}")
    # A set's own pull request is named only when none of its members is.
    of_sets = {n for n, p in named.items() if p.pop("is_set")}
    if set(named) - of_sets:
        named = {n: p for n, p in named.items() if n not in of_sets}
    ordered = sorted(named.values(),
                     key=lambda p: (str(p["merged_at"]), p["number"]))
    say("broke main: " + ", ".join(f"#{p['number']}" for p in ordered))
    return {"named": ordered, "unnamed": ""}


def _breaker_entry(pull: dict) -> str:
    card = f"card {pull['card']}" if pull.get("card") else "no card"
    return (f"#{pull['number']} \"{pull['title']}\", merged "
            f"{pull['merged_pt']} by {pull['author'] or 'an unknown author'}, "
            f"{card}")


def broke_main_line(result) -> str:
    """The one `Broke main:` line — the card's, the prompt's and the file's."""
    named = (result or {}).get("named") or []
    if not named:
        why = (result or {}).get("unnamed") or "the naming did not run"
        return f"{BROKE_MAIN} not named — {_one_line(why, 400)}"
    if len(named) == 1:
        return f"{BROKE_MAIN} {_breaker_entry(named[0])}"
    return (f"{BROKE_MAIN} {len(named)} merges landed together, oldest first: "
            + "; ".join(_breaker_entry(p) for p in named))


def breaker_comment(pull: dict, named: list, *, head_sha: str,
                    workflow_name: str, run_url: str, card: str,
                    card_url: str) -> tuple[str, str]:
    """`(marker, body)` for one named pull request. The marker — the act's
    tag and the failed head — is the first thing on the body's first line,
    so `gate_note.post_once` posts it once per failed head."""
    marker = f"{pipeline_act.tag(BREAKER_ACT)} @{head_sha[:SHA_CHARS]}"
    others = [f"#{p['number']}" for p in named if p["number"] != pull["number"]]
    together = ""
    if others:
        together = (
            f"\n\nIt landed together with {', '.join(others)} after the last "
            "green run, so every one of them is named, oldest first: "
            + ", ".join(f"#{p['number']}" for p in named) + ".")
    if card:
        fixing = (f"The repair card fixing it is [{card}]({card_url})"
                  if card_url else f"The repair card fixing it is {card}")
    else:
        fixing = ("The repair card could not be filed (Linear did not answer), "
                  "and the repair goes ahead without one")
    detail = (
        f"{marker} — `main` went red after this pull request merged."
        f"\n\n**{workflow_name or 'CI'}** failed on the default branch at "
        f"commit `{head_sha}`: {run_url}"
        f"{together}"
        f"\n\n{fixing}; the repair agent starts from this change. Nothing "
        "else is held back by this note."
    )
    return marker, pipeline_act.receipt(BREAKER_ACT, detail)


def tell_breakers(doc, *, repo: str, head_sha: str, workflow_name: str,
                  run_url: str, card: str, card_url: str, author: str,
                  comments_for=None, say=None) -> int:
    """One comment on each named pull request, once per failed head, through
    `gate_note.post_once` — a re-run finds its own comment standing and
    posts nothing. Exit 0 on every path: telling is worth less than the fix.
    """
    import gate_note

    say = say or (lambda line: print(line, file=sys.stderr))
    comments_for = comments_for or (
        lambda number: gate_note.GateComments(repo, number))
    named = (doc or {}).get("named") if isinstance(doc, dict) else None
    if not named:
        say("broke main: names no one, so no pull request is told")
        return 0
    for pull in named:
        marker, body = breaker_comment(
            pull, named, head_sha=head_sha, workflow_name=workflow_name,
            run_url=run_url, card=card, card_url=card_url)
        try:
            result = gate_note.post_once(comments_for(pull["number"]), marker,
                                         body, author, log=say)
        except Exception as exc:  # noqa: BLE001 — never worth a red repair
            say(f"broke main: #{pull['number']} could not be told ({exc})")
            continue
        say(f"broke main: #{pull['number']} {result['action']} "
            f"(id={result['id']})")
    return 0


def load_breakers(path: str):
    """The `breakers --out` document, or None."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _workflow_id(value: str):
    """`--workflow-id` as an int, or None when it is not one."""
    return int(value) if re.fullmatch(r"[0-9]+", value or "") else None


def outputs(decision: dict) -> str:
    """The block the workflow appends to `$GITHUB_OUTPUT` for `decision`.

    Every key goes through the safe writer, not only `reason`: `branch` and
    `attempt` were single-line on the run that died by accident rather than by
    construction, and the next key added here inherits the safety instead of
    owing a review of whether its value can wrap (DRE-4202).
    """
    return github_output.render([
        ("go", "true" if decision["go"] else "false"),
        ("branch", decision["branch"]),
        ("attempt", decision["attempt"]),
        ("escalate", "true" if decision["escalate"] else "false"),
        ("reason", decision["reason"]),
        # DRE-4674: what the repeat was, so the agent starts at the named step
        # with the named clock and the budget-exhausted card hands a human the
        # same four facts. Empty on every decision that is not a repeat.
        ("timeout_job", decision["timeout_job"]),
        ("timeout_step", decision["timeout_step"]),
        ("timeout_limit", decision["timeout_limit"]),
        ("timeout_commits", decision["timeout_commits"]),
        # DRE-5069: the green run that superseded this failure, so the skip
        # names what proved main green. Empty unless the reason is superseded.
        ("superseded_by", decision.get("superseded_by", "")),
        # DRE-7726: the in-flight repair pull requests this go was dispatched
        # beside. Empty on every other decision.
        ("beside_in_flight", decision.get("beside_in_flight", "")),
    ])


def _breakers_cli(args) -> int:
    """`breakers`: the line to `--line-out`, the document to `--out`, and
    `line=` on stdout for $GITHUB_OUTPUT. Exit 0 on every path — a read that
    failed is the `not named` line, never a failed step."""
    runs_token = os.environ.get("RUNS_GH_TOKEN") or ""
    say = lambda line: print(line, file=sys.stderr, flush=True)  # noqa: E731
    with github_output.only_outputs():
        try:
            result = name_breakers(
                repo=args.repo, workflow_id=args.workflow_id,
                default_branch=args.default_branch, head_sha=args.head_sha,
                run_created_at=args.run_created_at,
                reader=lambda path: gh_api(path),
                runs_reader=lambda path: gh_api(path, token=runs_token),
                sleep=time.sleep, now=time.time, say=say)
        except Exception as exc:  # noqa: BLE001 — naming never fails a repair
            result = {"named": [], "unnamed": f"the naming failed "
                      f"({type(exc).__name__}: {exc})"}
        line = broke_main_line(result)
    _write(args.line_out, line + "\n")
    _write(args.out, json.dumps(result) + "\n")
    sys.stdout.write(github_output.render([("line", line)]))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decide")
    d.add_argument("--conclusion", required=True)
    d.add_argument("--head-branch", required=True)
    d.add_argument("--default-branch", required=True)
    d.add_argument("--head-sha", required=True)
    d.add_argument("--log-file", required=True)
    d.add_argument("--refs-file", required=True)
    d.add_argument("--pulls-file", required=True)
    # Optional: which workflow went red, so the sandbox-block receipt is only
    # believed from the harness. Absent ⇒ "not the harness" ⇒ today's
    # behaviour, which is the safe direction for missing information.
    d.add_argument("--workflow-name", default="")
    # Optional: the runs this one may be compared against (DRE-4674). Absent,
    # unreadable or marker-filled ⇒ "no history" ⇒ today's behaviour.
    d.add_argument("--history-file", default="")
    # Optional: each record branch compared with the default branch
    # (DRE-6526). Absent or unreadable ⇒ "nothing known" ⇒ duplicate-event.
    d.add_argument("--compares-file", default="")
    # Optional (DRE-7726): the red run's workflow, and the open repairs'
    # checks at their heads. Absent or unreadable ⇒ the lock holds.
    d.add_argument("--workflow-id", default="")
    d.add_argument("--in-flight-file", default="")
    r = sub.add_parser("record-refs")
    r.add_argument("--refs-file", required=True)
    r.add_argument("--head-sha", required=True)
    g = sub.add_parser("gather-records")
    g.add_argument("--repo", required=True)
    g.add_argument("--refs-out", required=True)
    g.add_argument("--pulls-out", required=True)
    c = sub.add_parser("gather-compares")
    c.add_argument("--repo", required=True)
    c.add_argument("--default-branch", required=True)
    c.add_argument("--head-sha", required=True)
    c.add_argument("--refs-file", required=True)
    c.add_argument("--pulls-file", required=True)
    c.add_argument("--out", required=True)
    i = sub.add_parser("gather-in-flight")
    i.add_argument("--repo", required=True)
    i.add_argument("--workflow-id", required=True, type=int)
    i.add_argument("--pulls-file", required=True)
    i.add_argument("--out", required=True)
    # DRE-5700: the Report step's re-ask of the superseded rule. Prints the
    # green run's id and exits 0, or exits 1.
    s = sub.add_parser("superseded")
    s.add_argument("--history-file", required=True)
    # DRE-10718: the merges that broke main, before the card is filed, and
    # the comment on each of them once it is.
    b = sub.add_parser("breakers")
    b.add_argument("--repo", required=True)
    b.add_argument("--workflow-id", required=True)
    b.add_argument("--default-branch", required=True)
    b.add_argument("--head-sha", required=True)
    b.add_argument("--run-created-at", default="")
    b.add_argument("--line-out", required=True)
    b.add_argument("--out", required=True)
    t = sub.add_parser("tell-breakers")
    t.add_argument("--repo", required=True)
    t.add_argument("--breakers-file", required=True)
    t.add_argument("--head-sha", required=True)
    t.add_argument("--workflow-name", default="")
    t.add_argument("--run-url", required=True)
    t.add_argument("--card", default="")
    t.add_argument("--card-url", default="")
    t.add_argument("--author", required=True)
    args = parser.parse_args(argv)

    if args.cmd == "tell-breakers":
        return tell_breakers(
            load_breakers(args.breakers_file), repo=args.repo,
            head_sha=args.head_sha, workflow_name=args.workflow_name,
            run_url=args.run_url, card=args.card, card_url=args.card_url,
            author=args.author)

    if args.cmd == "breakers":
        return _breakers_cli(args)

    if args.cmd == "superseded":
        code, green = superseded(args.history_file)
        if green:
            print(green)
        return code

    if args.cmd == "record-refs":
        for name in record_refs(args.refs_file, args.head_sha):
            print(name)
        return 0

    # DRE-6963: the reads, on the real `gh` and the real clock.
    live = {"reader": gh_api, "sleep": time.sleep, "now": time.time,
            "say": lambda line: print(line, flush=True)}
    if args.cmd == "gather-records":
        return gather_records(args.repo, args.refs_out, args.pulls_out,
                              **live)
    if args.cmd == "gather-compares":
        return gather_compares(args.repo, args.default_branch, args.head_sha,
                               args.refs_file, args.pulls_file, args.out,
                               **live)
    if args.cmd == "gather-in-flight":
        return gather_in_flight(args.repo, args.workflow_id, args.pulls_file,
                                args.out, **live)

    # Stdout is the output FILE for this step, so the decision is made with
    # that channel shut: anything this module or anything it imports prints
    # would otherwise be a line the runner has to read as an output (DRE-4202).
    with github_output.only_outputs():
        records = _load_records(args.refs_file, args.pulls_file)
        if records is None:
            decision = {"go": False, "branch": "", "attempt": 0,
                        "escalate": False, "reason": "records-unreadable",
                        "timeout_job": "", "timeout_step": "",
                        "timeout_limit": "", "timeout_commits": "",
                        "superseded_by": "", "infra_signature": "",
                        "infra_line": "", "compare_unreadable": "",
                        "beside_in_flight": ""}
            print("repair decide: attempt records unreadable — fail-closed, no "
                  "dispatch (the gather step already waited out the call "
                  "limit, said why each read failed, and fails this run)",
                  file=sys.stderr)
        else:
            refs, pulls = records
            history = load_history(args.history_file)
            if args.history_file and history is None:
                print("repair decide: no usable repair history — the clock "
                      "rule (DRE-4674) and the superseded rule (DRE-5069) "
                      "fall back to today's behaviour",
                      file=sys.stderr)
            decision = decide(
                conclusion=args.conclusion,
                head_branch=args.head_branch,
                default_branch=args.default_branch,
                head_sha=args.head_sha,
                log_text=_read_text(args.log_file),
                refs=refs,
                pulls=pulls,
                workflow_name=args.workflow_name,
                history=history,
                compares=load_compares(args.compares_file),
                workflow_id=_workflow_id(args.workflow_id),
                in_flight=load_in_flight(args.in_flight_file),
            )
            # The branch a go dispatches to, or the one `finish-unlanded`
            # opens; every other decision names none.
            print(f"repair decide: {decision['reason']}"
                  + (f" → {decision['branch']}" if decision["branch"] else ""),
                  file=sys.stderr)
            if decision["compare_unreadable"]:
                print(f"repair decide: the comparison of "
                      f"{decision['compare_unreadable']} with "
                      f"{args.default_branch} could not be read — fail-closed, "
                      f"nothing opened (the next failure event retries with a "
                      f"fresh comparison)", file=sys.stderr)
            if decision["beside_in_flight"]:
                numbers = ", ".join(
                    f"#{n}" for n in decision["beside_in_flight"].split())
                print(f"repair decide: the open repair pull request(s) "
                      f"{numbers} target another workflow and are red on "
                      f"this one — repairing beside them, never folded in "
                      f"(DRE-7726)", file=sys.stderr)
            if decision["infra_signature"]:
                # DRE-6522: the 16:07 PT backoff of 2026-10-09 could not be
                # explained from its own run. This line is the explanation.
                print(f"repair decide: infra-backoff matched "
                      f"{decision['infra_signature']!r} on the line: "
                      f"{decision['infra_line'][:INFRA_LINE_CHARS]}",
                      file=sys.stderr)
            if decision["superseded_by"]:
                print(f"repair decide: run {decision['superseded_by']} of this "
                      f"workflow went green on a later commit of "
                      f"{args.default_branch} — this failure is superseded, "
                      f"no card and no agent (DRE-5069)", file=sys.stderr)
            if decision["timeout_step"]:
                print(f"repair decide: the step "
                      f"{decision['timeout_step']!r} of job "
                      f"{decision['timeout_job']!r} has now run past its "
                      f"limit ({decision['timeout_limit'] or 'unstated'}) on "
                      f"{decision['timeout_commits']}", file=sys.stderr)

    sys.stdout.write(outputs(decision))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
