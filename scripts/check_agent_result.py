#!/usr/bin/env python3
"""Gate on the agent's execution result (DRE-1346 Fix 1, stdlib only).

The Claude execution result JSON can end {"subtype": "success",
"is_error": true} — a usage-limit or API death mid-run that the workflow
previously reported as success, hiding the dead card behind a green
conclusion until a staleness sweep noticed.

Called from agent-task.yml after the agent step:

    python3 check_agent_result.py <execution-json-path> <branch> <pr-url> \
        <blocker-file> [--escalation-file <path>] [--handback-file <path>]

Exit 1 (fail the job, loudly) when:
  - the execution result has is_error == true, OR
  - there is no agent branch, no PR, no blocker note, and no escalation note
    (silent death).
Exit 0 otherwise, naming the outcome it saw. An honest blocker note OR an
honest escalation note (the agent intentionally stopped to ask the CEO a
decision — DRE-1655) OR an honest hand-back note (DRE-4376, below) is
working-as-designed; absence of the result file alone is not failure (action
versions move it) when the run left real evidence (branch, PR, or note).

DRE-4376 — THE HAND-BACK IS THE FIFTH OUTCOME. A build agent that finds an
epic inside a one-off card hands it back to Planning: it writes the pieces it
found to `/tmp/agent-handback.txt`, opens no PR and pushes nothing
(`briefs/engineer.md` and the three other dispatched briefs; the "Report
result to Linear" step comments the list and moves the card). This gate knew
four outcomes and none of them was that, so on 2026-09-19 a correct hand-back
on DRE-4322 (run 35466962427) read here as "no agent branch, no PR, no blocker
note, and no escalation note", failed the run, woke the medic, and put a
"pipeline failure" diagnosis in the CEO's Green Light queue for 20 hours. A
non-empty note with no branch and no PR is green. Empty or whitespace is NOT
an outcome — the same rule the other two notes follow. A note ALONGSIDE a pull
request is a contradiction and fails: the agent either handed the card back or
shipped it, and the gate must not guess which.

Whenever the result says is_error, the gate also prints WHY, from the
execution file's own result record (DRE-2435, see execution_result.py) — a
whitelist of scalar fields, never the transcript. It prints on the
--ignore-is-error path too: that is the death the Report step REQUEUES
silently, so this log line is the only trace it leaves behind.

DRE-2312 — WHICH KIND OF DEATH. `is_error: true` is not one fact, it is two,
and this module is where every caller learns which:

  * `turn_exhaustion` — the agent hit claude-code-action's turn ceiling
    (`subtype: error_max_turns`, `terminal_reason: max_turns`, "Reached
    maximum number of turns (60)"). It RAN, it spent minutes and dollars, and
    it stopped mid-task. Nothing about the service, the model or the
    credentials failed.
  * `api_death` — everything else that ends is_error: the transport/auth
    failures and mid-run usage-limit deaths DRE-1354 was written for.

The split matters because the outage story is expensive: "the AI service was
unavailable" sends the reader to the credential chain (`make cred-doctor`
exists because that hunt is a known time sink), and the retry policies differ.
Callers ask classify_death() / is_turn_exhaustion() / is_api_death(); nobody
re-derives it from `is_error` locally (agent-task.yml did, and DRE-2695's
turn-exhausted BUILD run was reported as an API/model death with a
`model-error:` marker while the shared predicate sat one import away).

    python3 check_agent_result.py classify <execution-json-path> \
        [--work-on-runner true|false]

prints exactly one of `turn_exhaustion` / `credential_expiry` / `api_death` /
`none` — the form the workflows call, so a shell branch never needs its own
is_error test.

DRE-3043 — THE CREDENTIAL AGED OUT WITH THE WORK FINISHED. `credential_expiry`
is the third class, and the only one that can be true of a run whose record
does NOT say is_error: the agent finished cleanly, the branch was ready, and
the installation token every git credential on the runner is built from had
died ten minutes earlier (run 33822932627, card DRE-3029 — 5,001 tests green,
none of it pushed). Reported as a silent death it reads "agent died with no PR
and no blocker note", which is false in the one way that matters: the run did
the work. The evidence is either GitHub's own refusal in the record
(`push_credential_refused`) or the Push rescue step's observation that
committed work for this card is on the runner and GitHub does not have it,
passed in as `--work-on-runner`.

DRE-3262 — DID IT DELIVER? `is_failed_delivery()` answers a question none of
the death classes can: a run that finished CLEANLY and whose work GitHub never
received. On 2026-09-06 (agent-bureau run 34045232203, DRE-3165) the rescue
push was refused with 400 on both of its own fresh mints, and the same dead
token made the PR-state read a 401 — so the card's last word was "could not
read this card's PR state … so this run is NOT being recorded as a dead agent"
while 93 minutes of green work sat in a run artifact nobody was told about.
Unreadable is not emptiness (DRE-2034) and it is not innocence either: with
work on the runner and a push GitHub did not accept, the run IS a failed
delivery, and the Report step reads that BEFORE it reads the PR lookup.

    python3 check_agent_result.py delivery --work-on-runner true \
        --push-status 400 --pushed false

prints `failed` / `delivered`.

DRE-2931 — DID THE AGENT START AT ALL. classify_death() answers "which kind of
death", and every answer it can give presumes there WAS a run. A run that dies
before claude-code-action is reached — a Linear write refused at `Card → In
Progress`, a context assembly that blew up — has no death class, because
nothing died: no turn was taken, no model was called, nothing was spent. On
2026-09-01 DRE-2911 spent two of its three dead-run strikes on exactly that,
20 seconds and $0 each, and the third one parked the card as "a human must
split/fix this".

agent_started() is the discriminator, and it reads only facts:

  * GitHub's own outcome for the agent step — `skipped` means the platform is
    telling us the step never ran, which is the strongest evidence available;
  * the execution record's `num_turns` — 0 turns is no attempt at the work;
  * the absence of an execution record entirely, which is what a pre-agent
    failure leaves behind;
  * a pushed branch, which proves the agent ran whatever the record says (some
    action versions move the result file — see failure_reason below).

    python3 check_agent_result.py started <execution-json-path> \
        [--claude-outcome <outcome>] [--branch <ref>]

prints `yes` / `no`. The Report step branches on it BEFORE it counts anything.

DRE-9619 — OUT OF CONTINUATIONS. A build attempt that ended its turn with no
pull request, hand-back, escalation or blocker note — an EARLY STOP, by the
rule `scripts/early_stop_continue.py` imports from the census — is continued by
agent-task.yml, at most `EARLY_STOP_CONTINUATIONS` times. When the last
continuation stopped early too, its decision step says `exhausted=true` and the
gate is passed `--early-stop-exhausted true`. With no pull request on the card
after `Push rescue` ran, the gate fails with `EARLY_STOP_EXHAUSTED`, and a
failed Agent Task run is the medic's. With a pull request, or an unreadable
read, the flag changes nothing: the work was delivered, or it cannot be said
that it was not. Nor with `--work-on-runner true` (DRE-3262): the rescue push
was refused, the commits are an artifact and the Report step is dispatching
their delivery, so the run is not one with nothing to show.
"""

from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from execution_result import (  # noqa: E402
    load_execution as _load_execution,
    print_failure_detail,
)

# The death classes classify_death() returns. Strings, not an enum: they cross
# a shell boundary (the `classify` CLI) into workflow `if` tests.
DEATH_NONE = "none"
DEATH_TURN_EXHAUSTION = "turn_exhaustion"
DEATH_API = "api_death"
# DRE-3043: the work is finished ON THE RUNNER and GitHub refused the push.
# Not a death of the agent, the model or the service — the run did the work and
# could not deliver it, because the installation token every git credential on
# the runner is built from lives one hour.
DEATH_CREDENTIAL_EXPIRY = "credential_expiry"

# The `delivery` CLI's two answers (DRE-3262) — did this run's work reach
# GitHub? Distinct from the death classes above: a run can finish perfectly and
# still fail to deliver, which is exactly the DRE-3165 shape.
DELIVERY_FAILED = "failed"
DELIVERY_OK = "delivered"

# What the gate SAW, in its own words (DRE-4376). The green line used to say
# only "ok", which is why nobody could tell from a run's log whether the gate
# had understood the exit the agent took — the hand-back it had never been
# taught read identically to a run that simply had a branch.
OUTCOME_PR = "a pull request"
OUTCOME_HANDBACK = "a hand-back note (the card goes back to Planning)"
OUTCOME_ESCALATION = "an escalation note"
OUTCOME_BLOCKER = "a blocker note"
OUTCOME_BRANCH = "an agent branch"
OUTCOME_WORK_ON_RUNNER = "committed work on the runner"
# Green with nothing to show for it: the cancelled/skipped waiver (DRE-2074,
# DRE-2931), where no evidence is expected because the agent never finished or
# never ran.
OUTCOME_NONE = "no outcome (the agent step was cancelled or never ran)"

# Both are true and they cannot both be true (DRE-4376). Kept as a constant so
# the sentence a run fails with is one string, not a formatted guess.
# DRE-9619: the build harness continues an early stop this many times
# (agent-task.yml's `claude_continue1` and `claude_continue2`). Held here so
# the gate's sentence and scripts/early_stop_continue.py name one number.
EARLY_STOP_CONTINUATIONS = 2
EARLY_STOP_EXHAUSTED = (
    "the build stopped early — it ended its turn with no pull request, "
    "hand-back, escalation or blocker note — and was still unfinished after "
    f"the {EARLY_STOP_CONTINUATIONS} continuations it was given"
)

HANDBACK_CONTRADICTION = (
    "a hand-back note AND a pull request — the agent both handed this card "
    "back to Planning and shipped it; the gate will not pick one"
)

# claude-code-action's own names for hitting the turn ceiling. `subtype` is the
# canonical one; `terminal_reason`/`stop_reason` and the human sentence in
# `result` are carried too, because the observed payloads (portico PR #170,
# agent-bureau run 32791846359) did not all set the same field.
_TURN_CAP_SUBTYPES = ("error_max_turns",)
_TURN_CAP_REASONS = ("max_turns",)
_TURN_CAP_TEXT = "maximum number of turns"
# "Reached maximum number of turns (60)" — the cap the message can be built on.
_TURN_CAP_NUMBER = re.compile(r"maximum number of turns\s*\((\d+)\)", re.I)

# The POSITIVE signature of a genuine transport/auth failure (DRE-2365): it
# returns in well under a second, on one turn, having spent nothing. A run that
# spent money and took minutes did not fail to reach the service.
_OUTAGE_MAX_DURATION_MS = 1000

# What GitHub and git say when the credential is dead (DRE-3043). git's two
# sentences are what `git push` prints over HTTPS; `bad credentials` and
# `http 401`/`http 403` are `gh`'s. All GitHub-specific on purpose: a bare
# "401" would swallow an Anthropic auth failure, which is an api_death.
_PUSH_REFUSAL_TEXT = (
    "fatal: authentication failed",
    "remote: invalid username or password",
    "could not read username for 'https://github.com'",
    "bad credentials",
    "http 401",
    "http 403",
)


def _truthy(value: str) -> bool:
    """A shell boolean. The workflow passes a step output, which is the string
    "true"/"false" (or empty when the step was skipped)."""
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def _number(execution: dict, field: str) -> int | float | None:
    """A numeric whitelist field, or None. bools are not numbers here — none of
    these fields is ever legitimately one."""
    value = execution.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def has_service_outage_signature(execution: dict | None) -> bool:
    """True when the record carries the positive signature of a REAL outage.

    This is what makes the split safe rather than guesswork: rather than
    inferring an outage from the ABSENCE of `error_max_turns`, we can point at
    what a failure to reach the service actually looks like — sub-second
    `duration_ms`, `num_turns: 1`, `total_cost_usd: 0`. Used as a guard: a run
    that never got a turn and spent nothing cannot have exhausted a 60-turn
    budget, whatever else its record says.
    """
    if not isinstance(execution, dict):
        return False
    turns = _number(execution, "num_turns")
    cost = _number(execution, "total_cost_usd")
    duration = _number(execution, "duration_ms")
    if turns is None or cost is None or duration is None:
        return False
    return turns <= 1 and cost == 0 and duration < _OUTAGE_MAX_DURATION_MS


def _turn_cap_evidence(execution: dict) -> bool:
    """True when the record positively says the run hit the turn ceiling."""
    if str(execution.get("subtype") or "").strip() in _TURN_CAP_SUBTYPES:
        return True
    for field in ("terminal_reason", "stop_reason"):
        if str(execution.get(field) or "").strip() in _TURN_CAP_REASONS:
            return True
    for field in ("result", "errors", "error"):
        value = execution.get(field)
        if not value:
            continue
        text = value if isinstance(value, str) else json.dumps(value, default=str)
        if _TURN_CAP_TEXT in text.lower():
            return True
    return False


def push_credential_refused(execution: dict | None) -> bool:
    """True when the record positively says GitHub refused a credentialed
    write (DRE-3043).

    The strings are GitHub's and git's own, never a generic "401": an
    Anthropic 401 is an api_death and reads nothing like these. Same shape as
    _turn_cap_evidence — a POSITIVE signature, so the class is never inferred
    from the absence of another one.
    """
    if not isinstance(execution, dict):
        return False
    for field in ("result", "errors", "error"):
        value = execution.get(field)
        if not value:
            continue
        text = value if isinstance(value, str) else json.dumps(value, default=str)
        lowered = text.lower()
        if any(marker in lowered for marker in _PUSH_REFUSAL_TEXT):
            return True
    return False


def classify_death(execution: dict | None, *, work_on_runner: bool = False) -> str:
    """Which kind of death this execution result records (DRE-2312).

    DEATH_TURN_EXHAUSTION — it ran out of turns: a failed ATTEMPT, retried at
    most once and then escalated with the real reason.
    DEATH_CREDENTIAL_EXPIRY — the work is on the runner and GitHub refused the
    push (DRE-3043).
    DEATH_API — an API/model death: the outage path, unchanged (bounded
    retries, model fallback, outage wording).
    DEATH_NONE — it did not die (or there is no result record to say so).

    `work_on_runner` is what the Push rescue step OBSERVED — committed work for
    this card that GitHub does not have — never something read out of the
    transcript. It is a keyword with a False default so every existing caller
    (fix_dead_run, medic_retry, dead_run) keeps the answer it had.

    ORDER MATTERS, and it is the order of the evidence's strength:

      * an OUTAGE signature first — a run that returned in 400ms on one turn
        having spent nothing did not push anything and did not exhaust a
        budget, whatever else its record says (DRE-2365);
      * TURN EXHAUSTION next, because an agent that commits its RED tests and
        then runs out of steps ALSO leaves work on the runner. The budget
        ceiling is the honest story there, and it is the one with a remedy;
      * the CREDENTIAL last of the three. GitHub's own refusal in the record
        beats an api_death, because a push GitHub refused is not the service
        being unreachable — but it is only read on a record that already says
        is_error, so no existing caller's answer moves. `work_on_runner` is
        the route that does not need the record to say anything at all, and it
        is the one the incident needed: the DRE-3029 agent finished CLEANLY and
        reported in prose that it could not push, so its record carries no
        error string to match on.
    """
    if is_error_death(execution):
        if has_service_outage_signature(execution):
            # Nothing that returned in 400ms on one turn exhausted 60 turns.
            return DEATH_API
        if _turn_cap_evidence(execution):
            return DEATH_TURN_EXHAUSTION
        if push_credential_refused(execution):
            return DEATH_CREDENTIAL_EXPIRY
    if work_on_runner:
        return DEATH_CREDENTIAL_EXPIRY
    if is_error_death(execution):
        return DEATH_API
    return DEATH_NONE


def is_failed_delivery(
    *,
    work_on_runner: bool,
    push_status: str = "",
    pushed: bool = False,
) -> bool:
    """Did this run fail to DELIVER work it had (DRE-3262)?

    The question `classify_death` cannot answer, because it is not about a
    death: the run may have finished perfectly. It is about whether committed
    work for this card is sitting on a disk GitHub never received — which on
    2026-09-06 (agent-bureau run 34045232203, DRE-3165) was true while the
    card's own last comment said the run was "NOT being recorded as a dead
    agent", because the PR-state read had 401'd on the same expired token.

    Read from the RUNNER'S OWN FACTS and nothing else:

      * `work_on_runner` — the Push rescue step's observation that commits for
        this card exist and GitHub does not have them;
      * `pushed` / `push_status` — what that step's push actually did. Both are
        needed: `local_work` is computed BEFORE the push and stays true after a
        SUCCESSFUL rescue, so a predicate reading it alone would report a failed
        delivery for every run the rescue saved.

    An unnamed refusal still counts. `push_rescue.http_status` answers "" for a
    message it cannot name, and "we could not name GitHub's refusal" is not
    "the push worked" — the same rule the PR read gets in the other direction
    (DRE-2034: unreadable is never emptiness).

    Deliberately NOT a function of the PR list. That read is what failed in the
    incident, and a fact from the disk must never be overturned by a lookup
    that could not answer.
    """
    if not work_on_runner:
        return False
    if pushed:
        return False
    return str(push_status or "").strip() != "200"


def agent_started(
    execution: dict | None,
    *,
    claude_outcome: str = "",
    branch_exists: bool = False,
) -> bool:
    """True when this run actually consumed an attempt at the card's work.

    False means the run died BEFORE the agent — a platform fault against the
    RUN, never a strike against the card (DRE-2931). Read in this order, most
    authoritative first:

      1. `claude_outcome == "skipped"` — GitHub itself saying the agent step
         never ran, because a step before it failed. Nothing else can override
         that, so it is checked first.
      2. `branch_exists` — the agent pushed. It ran, whatever the record says.
         This guard is why the absence of a result file cannot silently stop a
         genuine silent death from counting.
      3. `num_turns` — 0 turns is no attempt; 1 or more is one. A record with
         no turn count at all (the DRE-1346 legacy shape) still proves the
         action produced a result, so it counts as started.
      4. No record at all — the shape a pre-agent failure leaves behind.

    Note the boundary against DRE-2365's outage signature: a transport/auth
    death returns in 400ms on ONE turn having spent nothing. One turn means the
    model WAS called and refused, so that run started and still counts.
    """
    if (claude_outcome or "").strip().lower() == "skipped":
        return False
    if branch_exists:
        return True
    if not isinstance(execution, dict):
        return False
    turns = _number(execution, "num_turns")
    if turns is None:
        return True
    return turns >= 1


def is_error_death(execution: dict | None) -> bool:
    """True when the execution result records a mid-run DEATH ({"is_error":
    true}) — either class. The single source of truth for is_error detection.

    It says the run died, NOT why: the docstring here used to assert that
    is_error MEANS an API/model death, and every reader downstream inherited
    that (DRE-2312). Ask classify_death() before telling anyone a story about
    the AI service.
    """
    return execution is not None and execution.get("is_error") is True


def is_turn_exhaustion(execution: dict | None) -> bool:
    """True when the run died by hitting the turn cap."""
    return classify_death(execution) == DEATH_TURN_EXHAUSTION


def is_api_death(execution: dict | None) -> bool:
    """True when the run died of an API/model failure — the outage path."""
    return classify_death(execution) == DEATH_API


def turn_exhaustion_facts(execution: dict | None) -> str:
    """A human clause naming the cap and what the run actually spent, e.g.
    "the 60-turn cap after 60 turns and $4.72".

    Every turn-exhaustion message is built on this: the operator needs the
    number the run hit and the budget it burned to judge whether the card needs
    splitting. Degrades to "the turn cap" when the record carries no numbers —
    it never prints a None.
    """
    execution = execution if isinstance(execution, dict) else {}
    cap = None
    for field in ("result", "errors", "error"):
        value = execution.get(field)
        if not value:
            continue
        text = value if isinstance(value, str) else json.dumps(value, default=str)
        m = _TURN_CAP_NUMBER.search(text)
        if m:
            cap = m.group(1)
            break
    if cap is None:
        turns = _number(execution, "num_turns")
        cap = str(int(turns)) if turns else None
    head = f"the {cap}-turn cap" if cap else "the turn cap"
    spent = []
    turns = _number(execution, "num_turns")
    if turns:
        spent.append(f"{int(turns)} turns")
    cost = _number(execution, "total_cost_usd")
    if cost:
        spent.append(f"${cost:.2f}")
    return f"{head} after {' and '.join(spent)}" if spent else head


def has_handback_note(path: str) -> bool:
    """True when a hand-back note with actual words in it is on disk (DRE-4376).

    Stricter than the byte-count test the blocker and escalation notes get, and
    deliberately so: this note is a LIST OF PIECES a planner reads, so a file
    of three spaces is not one. The rule it shares with them is the one that
    matters — an empty note is not an outcome, and a run that left one is still
    a silent death.
    """
    if not path or not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return bool(fh.read().strip())
    except OSError:
        return False


def outcome_seen(
    *,
    branch_exists: bool = False,
    pr_exists: bool = False,
    blocker_note: bool = False,
    escalation_note: bool = False,
    handback_note: bool = False,
    work_on_runner: bool = False,
) -> str:
    """What this run left behind, named — the green line's second half.

    Read in the "Report result to Linear" step's OWN order (agent-task.yml): a
    merged/open PR first, then the hand-back, then the escalation, then the
    blocker. So the name the gate prints is the branch the Report step will
    take, rather than a second opinion about the same facts.
    """
    if pr_exists:
        return OUTCOME_PR
    if handback_note:
        return OUTCOME_HANDBACK
    if escalation_note:
        return OUTCOME_ESCALATION
    if blocker_note:
        return OUTCOME_BLOCKER
    if branch_exists:
        return OUTCOME_BRANCH
    if work_on_runner:
        return OUTCOME_WORK_ON_RUNNER
    return OUTCOME_NONE


def failure_reason(
    execution: dict | None,
    *,
    branch_exists: bool,
    pr_exists: bool = False,
    blocker_note: bool = False,
    escalation_note: bool = False,
    handback_note: bool = False,
    ignore_is_error: bool = False,
    claude_outcome: str = "",
    work_on_runner: bool = False,
    early_stop_exhausted: bool = False,
) -> str | None:
    """Why this run should fail, or None if it is acceptable.

    `ignore_is_error` (DRE-1354): an is_error death is now handled by the Report
    step's model-fallback requeue (it switches model + counts toward the hold
    cap), so the agent-task gate no longer hard-fails on it — a hard fail would
    trigger the medic to re-run the job on the SAME model, bypassing the cap
    (the DRE-1300 18×-loop bug). The gate still fails on a no-evidence silent
    death so a truly lost run stays loud.

    `claude_outcome` (DRE-2074): the agent step's Actions outcome. "cancelled"
    means the agent was KILLED (job timeout / external cancel) while still
    working — no evidence is expected, so it is not a silent death and must
    not fail the gate (a red gate summons the medic to re-run a healthy-but-
    slow card). "skipped" (DRE-2931) is the same shape from the other end: a
    step BEFORE the agent failed, so the agent never ran and no branch, PR or
    note was ever possible. Failing the gate there sends the medic to re-run a
    job whose only fault was the platform's — and on 2026-09-01 that platform
    fault was an exhausted Linear quota, which a rerun can only deepen (the
    DRE-1921 loop). Both waive ONLY the silent-death reason: an is_error record
    is affirmative evidence of a model death and still fails without the ignore
    flag. The reconcile sweep owns the requeue off the run's real conclusion.

    `handback_note` (DRE-4376): the agent handed the card back to Planning,
    the fifth honest outcome. Like the two notes above it waives the
    silent-death reason and nothing else — but unlike them it can CONTRADICT
    the run's other evidence, because a hand-back is the agent saying it did
    not ship. A note alongside a pull request fails, loudly, rather than the
    gate choosing which half of that to believe. Callers pass the note's
    presence as `has_handback_note()` reads it: whitespace is not a list of
    pieces.

    `early_stop_exhausted` (DRE-9619): the last continuation of an early stop
    stopped early too. It fails the run only when the card has no pull
    request — `pr_exists` is also true for an unreadable read — and the work
    is not on the runner. It is affirmative evidence the agent ran and ended,
    so the outcome and branch waivers below do not apply to it; DRE-3262's
    `work_on_runner` waiver does, because there the work exists and its
    delivery is already in flight (`rescue-<card>.patch`, then
    `deliver-rescue`), and failing the run would send the medic to redo it.
    """
    if not ignore_is_error and is_error_death(execution):
        return "execution result has is_error=true"
    # DRE-4376: affirmative evidence of two mutually exclusive outcomes, so it
    # is read with the is_error death rather than after the waivers below. A
    # hand-back means the agent opened no PR; a PR means it shipped. Reporting
    # this loudly is the point — silently preferring either one would send a
    # shipped card back to Planning or bury a hand-back the planner needs.
    if handback_note and pr_exists:
        return HANDBACK_CONTRADICTION
    # Not over DRE-3262's waiver: work committed on the runner that `Push
    # rescue` could not push is already an artifact whose delivery the Report
    # step is dispatching — that run did the work, and the medic would redo it.
    if early_stop_exhausted and not pr_exists and not work_on_runner:
        return EARLY_STOP_EXHAUSTED
    if claude_outcome in ("cancelled", "skipped"):
        return None
    if (
        not branch_exists
        and not pr_exists
        and not blocker_note
        and not escalation_note
        # DRE-4376: the fifth outcome. A hand-back to Planning leaves no
        # branch and no PR BY DESIGN — the agent found an epic inside a
        # one-off and stopped rather than sprawl — so without this the gate
        # reads the exit its own briefs define as a silent death.
        and not handback_note
        # DRE-3262: committed work on the runner IS evidence, and it is the one
        # kind this gate could not see. A refused rescue push leaves no branch
        # and no PR BY DEFINITION — that is what "refused" means — so the
        # DRE-3165 shape reads here as "no agent branch, no PR, no note", fails
        # the job, and summons the medic to re-run a run that did the work and
        # whose patch is already uploaded. The Report step owns the response
        # (it says so on the card and dispatches the delivery); this gate's
        # only job is not to call it a silent death.
        and not work_on_runner
    ):
        return "no agent branch, no PR, no blocker note, and no escalation note"
    return None


def main(argv: list[str]) -> int:
    # `classify <execution-json-path>` (DRE-2312): print the death class and
    # exit 0. This is the form the workflows call — one shared predicate, no
    # inline `is_error` test in a shell step. Handled before the positional
    # parsing below; "classify" is not a plausible execution-file path.
    #
    # `--work-on-runner <bool>` (DRE-3043) is the Push rescue step's own
    # observation — committed work for this card that GitHub does not have —
    # passed in rather than guessed at here.
    if argv and argv[0] == "classify":
        rest = argv[1:]
        work_on_runner = False
        if "--work-on-runner" in rest:
            i = rest.index("--work-on-runner")
            work_on_runner = _truthy(rest[i + 1] if i + 1 < len(rest) else "")
            del rest[i : i + 2]
        print(classify_death(
            _load_execution(rest[0] if rest else ""),
            work_on_runner=work_on_runner,
        ))
        return 0
    # `delivery --work-on-runner X --push-status Y --pushed Z` (DRE-3262):
    # `failed` when the run had work GitHub never took, `delivered` otherwise.
    # Same shape and same reason as `classify` and `started` — the Report step
    # must not re-derive it from a shell test, which is how the incident's
    # unreadable PR read came to be the last word on a run that had plainly
    # failed to deliver.
    if argv and argv[0] == "delivery":
        rest = argv[1:]
        values = {"--work-on-runner": "", "--push-status": "", "--pushed": ""}
        for flag in list(values):
            if flag in rest:
                i = rest.index(flag)
                values[flag] = rest[i + 1] if i + 1 < len(rest) else ""
                del rest[i : i + 2]
        print(DELIVERY_FAILED if is_failed_delivery(
            work_on_runner=_truthy(values["--work-on-runner"]),
            push_status=values["--push-status"],
            pushed=_truthy(values["--pushed"]),
        ) else DELIVERY_OK)
        return 0
    # `started <execution-json-path> [--claude-outcome X] [--branch REF]`
    # (DRE-2931): did this run consume an attempt at the work? Same shape and
    # same reason as `classify` — the Report step must not re-derive it from a
    # shell test, which is how DRE-2695's turn exhaustion got the wrong story.
    if argv and argv[0] == "started":
        rest = argv[1:]
        outcome, branch = "", ""
        for flag in ("--claude-outcome", "--branch"):
            if flag in rest:
                i = rest.index(flag)
                value = rest[i + 1] if i + 1 < len(rest) else ""
                if flag == "--claude-outcome":
                    outcome = value
                else:
                    branch = value
                del rest[i : i + 2]
        print("yes" if agent_started(
            _load_execution(rest[0] if rest else ""),
            claude_outcome=outcome,
            branch_exists=bool(branch.strip()),
        ) else "no")
        return 0
    # Optional trailing --ignore-is-error flag (DRE-1354): the Report step owns
    # the is_error→model-fallback requeue, so the gate should not hard-fail on it
    # (a hard fail re-runs the job on the same model via the medic).
    ignore_is_error = "--ignore-is-error" in argv
    argv = [a for a in argv if a != "--ignore-is-error"]
    # Optional --escalation-file <path> (DRE-1655): the agent intentionally
    # stopped to ask the CEO a decision. Like a blocker note, it is an honest,
    # designed outcome — not a silent death — so its presence keeps the gate green.
    escalation_file = ""
    if "--escalation-file" in argv:
        i = argv.index("--escalation-file")
        escalation_file = (argv[i + 1] if i + 1 < len(argv) else "")
        del argv[i : i + 2]
    # Optional --handback-file <path> (DRE-4376): the agent found an epic
    # inside a one-off card and handed it back to Planning. The fifth honest
    # outcome — a designed exit that opens no PR, not a silent death.
    handback_file = ""
    if "--handback-file" in argv:
        i = argv.index("--handback-file")
        handback_file = (argv[i + 1] if i + 1 < len(argv) else "")
        del argv[i : i + 2]
    # Optional --claude-outcome <outcome> (DRE-2074): the agent step's Actions
    # outcome. "cancelled" = the run was killed externally mid-build, not a
    # silent death — the gate stays green and reconcile owns the follow-up.
    claude_outcome = ""
    if "--claude-outcome" in argv:
        i = argv.index("--claude-outcome")
        claude_outcome = (argv[i + 1] if i + 1 < len(argv) else "")
        del argv[i : i + 2]
    # Optional --work-on-runner <bool> (DRE-3262): the Push rescue step's
    # observation. A refused rescue push leaves no branch and no PR by
    # definition, so without this the gate reads a run that FINISHED as a
    # silent death and the medic re-runs work whose patch is already uploaded.
    work_on_runner = False
    if "--work-on-runner" in argv:
        i = argv.index("--work-on-runner")
        work_on_runner = _truthy(argv[i + 1] if i + 1 < len(argv) else "")
        del argv[i : i + 2]
    # Optional --early-stop-exhausted <bool> (DRE-9619): `early_stop3`'s
    # `exhausted` output — the build's continuations ran out on an early stop.
    early_stop_exhausted = False
    if "--early-stop-exhausted" in argv:
        i = argv.index("--early-stop-exhausted")
        early_stop_exhausted = _truthy(argv[i + 1] if i + 1 < len(argv) else "")
        del argv[i : i + 2]
    exec_path, branch, pr_url, blocker_file = (argv + ["", "", "", ""])[:4]

    def _has_note(path: str) -> bool:
        return bool(path) and os.path.isfile(path) and os.path.getsize(path) > 0

    execution = _load_execution(exec_path)
    # DRE-2435: say why the run died before saying what we do about it. This
    # runs whatever the gate decides — an is_error the Report step requeues
    # (--ignore-is-error) still leaves the log as its only evidence, and
    # "1 turn, $0" alone reads identically for an expired token, an
    # overloaded API, a refusal and a bad model id.
    print_failure_detail(execution, "agent result gate")
    facts = dict(
        branch_exists=bool(branch.strip()),
        pr_exists=bool(pr_url.strip()) and pr_url.strip() != "null",
        blocker_note=bool(blocker_file) and os.path.isfile(blocker_file),
        escalation_note=_has_note(escalation_file),
        handback_note=has_handback_note(handback_file),
        work_on_runner=work_on_runner,
    )
    reason = failure_reason(
        execution,
        ignore_is_error=ignore_is_error,
        claude_outcome=claude_outcome,
        early_stop_exhausted=early_stop_exhausted,
        **facts,
    )
    if reason:
        print(f"agent result gate: FAIL — {reason}")
        return 1
    print(f"agent result gate: ok — {outcome_seen(**facts)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
