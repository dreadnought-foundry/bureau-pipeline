#!/usr/bin/env python3
"""Read the Claude execution result file, and say WHY a run died (stdlib only).

DRE-2435. Both result gates (check_agent_result.py, check_critic_result.py)
loaded this file with their own private copy of the same loader and reported a
death as a fixed string: "execution result has is_error=true". The run log
therefore showed only the shape of the corpse — `num_turns: 1,
total_cost_usd: 0` — which is the SAME shape for an expired token, an
overloaded API, a refusal and a bad model id. People guessed "credentials" and
were wrong repeatedly; it cost days.

The explanation was never missing. `anthropics/claude-code-action@v1` redacts
its own stdout (it rebuilds the result object from a small field whitelist
before echoing it), but it separately writes the RAW message array to
`$RUNNER_TEMP/claude-execution-output.json` — and the gates already read that
file and already held the full unredacted result dict in memory. This module
prints the handful of fields that answer the question.

WHAT IT WILL NOT DO. The action ships a `show_full_output` switch that dumps
the ENTIRE transcript: every assistant turn, every tool result — file
contents, command output, and whatever a hostile PR contrived to get echoed
back — into a log that is public on a public repo. That switch is not set
anywhere in this repo and a test in tests/test_execution_failure_detail.py
holds it that way. What we print instead is a whitelist of scalar fields
(_DIAGNOSTIC_FIELDS) taken from the FINAL RESULT MESSAGE ONLY, each capped at
_VALUE_CAP characters. Nothing else on the result record is printed either —
notably `env`, which carries the whole environment.

DRE-2465 — THE OTHER HALF. The above only ever fires on `is_error: true`, so
a run that ended CLEANLY and still produced nothing usable got no description
at all. That is not a hypothetical: portico PR #297 ran the critic four times
to completion (117 turns, $12.40) and the pull request was told four times
that the reviewer had died at startup on a credential error. completion_detail
/ completion_scalars describe that run — turns, cost, duration, subtype —
under the same whitelist discipline, minus `result`, which on a clean run is
the agent's own prose about the diff it just read.

One loader, one printer, imported by both gates: a second copy is how the two
gates quietly stop agreeing about what a death looks like.
"""

from __future__ import annotations

import json
import os

# Printed, in this order, when the final result message has is_error=true.
# Everything the action records about WHY it stopped; nothing about WHAT the
# agent read, ran or said. Adding a field here means auditing whether it can
# ever carry transcript or environment content — most of them can.
_DIAGNOSTIC_FIELDS = (
    "subtype",
    "api_error_status",
    "stop_reason",
    "terminal_reason",
    "errors",
    "result",
)

# Printed, in this order, when the final result message has is_error != true —
# a run that ENDED CLEANLY and whose caller still has nothing usable (DRE-2465).
# There is no error to quote here, so the question is not "why did it die" but
# "did it run at all, and how much did it do" — which is precisely the question
# portico PR #297 answered wrongly for a day.
#
# `result` is deliberately ABSENT. On the crash path it carries the provider's
# error string; on a clean run it is the agent's own closing message, which
# quotes the pull request it just read. Same discipline as above: every field
# here is a number or the action's own fixed subtype enum.
_COMPLETION_FIELDS = (
    "subtype",
    "num_turns",
    "total_cost_usd",
    "duration_ms",
)

# The header `print_failure_detail` writes above those fields. A CONSTANT
# because a second reader has to find the block in a log: the medic holds no
# execution file — it holds the failed run's log — and this line is where the
# run's own result record starts in it (DRE-2954). Two spellings of the same
# sentence is how that reader would silently stop finding anything.
FAILURE_HEADER = "what the agent itself reported (from the execution file):"

# Per-value ceiling. A provider death can hand back a page of HTML or a
# multi-kilobyte JSON body; the first few hundred characters always carry the
# error class, and the rest just buries the rest of the log.
_VALUE_CAP = 500


def load_execution(path: str) -> dict | None:
    """The final result record from an execution-output file, or None.

    The action writes either a single result object or the whole message list
    ending with the result record; absence/corruption is not an error here —
    action versions move the file around, and the callers each decide what a
    missing result means.
    """
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if isinstance(data, list):
        for entry in reversed(data):
            if isinstance(entry, dict) and "is_error" in entry:
                return entry
        return None
    return data if isinstance(data, dict) else None


def _render(value: object) -> str:
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, default=str)
        except (TypeError, ValueError):
            text = str(value)
    if len(text) > _VALUE_CAP:
        return f"{text[:_VALUE_CAP]}... [truncated, {len(text)} chars total]"
    return text


def _field_lines(execution: dict, fields: tuple[str, ...]) -> list[str]:
    """`  field: value` lines for the whitelisted fields that carry a value.

    Empty/absent fields are skipped so the log carries signal, not a column
    of `None`s.
    """
    lines = []
    for field in fields:
        value = execution.get(field)
        if value is None or value == "" or value == [] or value == {}:
            continue
        lines.append(f"  {field}: {_render(value)}")
    return lines


def failure_detail(execution: dict | None) -> list[str]:
    """`field: value` lines explaining a death, or [] when nothing died.

    Only ever reads the final result message, and only the whitelisted fields
    of it.
    """
    if not isinstance(execution, dict) or execution.get("is_error") is not True:
        return []
    fields = _DIAGNOSTIC_FIELDS
    if "PRIVATE_CASE" in os.environ:  # DRE-13620: only a job that settled the question
        import private_fix

        if not private_fix.last_words_may_stand(execution):
            fields = tuple(f for f in fields if f not in ("result", "errors"))
    return _field_lines(execution, fields)


def completion_detail(execution: dict | None) -> list[str]:
    """`field: value` lines describing a run that ENDED WITHOUT AN ERROR.

    The other half of failure_detail (DRE-2465). A gate can fail on a run
    that never errored — the critic that finishes 25 turns and leaves no
    verdict file is the case this exists for — and until now the printer
    was structurally incapable of describing it, so the log showed nothing
    and the operator was told the reviewer had never started.

    [] when the run DID die (failure_detail owns that, with its own wording)
    and [] when there is no result record at all: a missing execution file is
    not evidence that anything ran, and callers key their message off exactly
    that distinction.
    """
    if not isinstance(execution, dict) or execution.get("is_error") is True:
        return []
    return _field_lines(execution, _COMPLETION_FIELDS)


def spend_scalars(execution: dict | None) -> dict:
    """What a run SPENT, as NUMBERS, whether or not it ended in an error.

    qa-review.yml puts these in a PR comment, by way of a step output and a
    shell string. Strings are dropped rather than escaped: a number cannot
    carry a newline (which would write a second `$GITHUB_OUTPUT` key), a
    quote, or a command substitution, so the value is safe by construction
    instead of safe by careful quoting. bools are numbers in Python and are
    excluded on purpose — none of these fields is ever legitimately one. The
    agent's own `result` prose is not on this whitelist and never was.

    DRE-2924 split this out of completion_scalars, which refuses an errored
    run. That refusal was right while the only error it described was the
    auth death — 1 turn, $0, nothing to report. A turn-ceiling death is the
    opposite and is also `is_error`: portico PR #364's first attempt spent 62
    turns and ~$2.56 and was then told the pull request it had done no
    inference. Turns and dollars are the evidence that tells those two apart,
    so every failing path gets to publish them — including the auth death,
    whose instant 1-turn/$0 shape IS its fingerprint.
    """
    if not isinstance(execution, dict):
        return {}
    scalars = {}
    for field in _COMPLETION_FIELDS:
        value = execution.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        scalars[field] = value
    return scalars


def completion_scalars(execution: dict | None) -> dict:
    """spend_scalars, restricted to a run that ended WITHOUT an error.

    The DRE-2465 caller: a `completed_no_verdict` message may only quote
    numbers from a run that actually completed, so the emptiness on a crash
    is the property, not an oversight.
    """
    if not isinstance(execution, dict) or execution.get("is_error") is True:
        return {}
    return spend_scalars(execution)


def refusal_reading(execution: dict | None) -> str | None:
    """None when `execution` is a call that came back EMPTY (the internal
    word is "refused"); else the first condition it fails, in the words
    `plan_critic.py refused` prints (DRE-10531).

    Such a call ended in an error before a token was read, with no model
    billed and nothing said. The record carries no statement of its cause —
    it is named entirely by absence — so nothing built on this reading may
    tell a person why it happened, only what was observed. Run 49137447078's
    record is the shape: an error, one turn, $0, an empty `modelUsage`, and
    no `result`, `errors` or `api_error_status` at all. Every one-off critic of a ten-card burst on
    2026-12-13 ended that way, and each was told "the critic produced no
    result" — one more away from parking in Triage for the operator under a
    reason that blamed the card.

    It is named by what has to be PRESENT, checked in this order:

      (a) `is_error` is true;
      (b) `total_cost_usd` is 0;
      (c) `modelUsage` is present and an empty object — an object in which
          `planning_classify.answered_model`, the one reader of which model a
          run billed, finds none;
      (d) no existing reader names a cause waiting does not clear — a Claude
          usage or spend wall (`dead_run.limit_kind` over the `result` text or
          the record as JSON), a capped or revoked account
          (`death_cause.cause`), a sign-in or a rotation (`vendor_wait.kind`,
          which also reads a sign-in off the CLI's `API Error: 401/403`
          wording alone). Each is used as its module answers it; a
          `throttled` or `vendor-transient` reading is the busy case;
      (e) `api_error_status` is absent, or a busy status — the throttle
          statuses `death_cause` owns and the transient ones `vendor_wait`
          owns, compared as strings the way they compare them;
      (f) the record carries no text: `result` absent or blank, `errors`
          absent or empty. An error with words is a different death.

    A record that misses any one keeps today's `NO_RESULT` handling, so a
    dead sign-in, a bad request and a usage wall reach a person as before.

    The readers are imported HERE: `death_cause` and `dead_run` import this
    module (through `check_agent_result`), so importing them at the top would
    be a cycle.
    """
    import dead_run
    import death_cause
    import vendor_wait
    from planning_classify import answered_model

    if not isinstance(execution, dict) or execution.get("is_error") is not True:
        return "is_error is not true"
    cost = execution.get("total_cost_usd")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or cost != 0:
        return "total_cost_usd is not 0"
    if (not isinstance(execution.get("modelUsage"), dict)
            or answered_model(execution) is not None):
        return "modelUsage is not an empty object"
    result = execution.get("result")
    text = result if isinstance(result, str) else ""
    if (dead_run.limit_kind(text) == "claude"
            or dead_run.limit_kind(json.dumps(execution, default=str)) == "claude"):
        return "a Claude limit (dead_run.limit_kind)"
    cause = death_cause.cause(execution)
    if cause in (death_cause.CAPPED, death_cause.REVOKED):
        return f"death_cause.cause={cause}"
    kind = vendor_wait.kind(execution)
    if kind in (vendor_wait.SIGN_IN, vendor_wait.ROTATION):
        return f"vendor_wait.kind={kind}"
    status = execution.get("api_error_status")
    if status is not None:
        busy = death_cause.THROTTLED_STATUSES + vendor_wait.TRANSIENT_STATUSES
        if str(status).strip() not in busy:
            return f"api_error_status={str(status).strip()} is not a busy status"
    if result is not None and not (isinstance(result, str) and not result.strip()):
        return "the record carries result text"
    errors = execution.get("errors")
    if errors is not None and errors not in ([], "", {}):
        return "the record carries errors"
    return None


def refused_call(execution: dict | None) -> bool:
    """Is `execution` — the final result record `load_execution` returns — a
    call that came back empty before it read a token? `refusal_reading`
    decides."""
    return refusal_reading(execution) is None


def print_failure_detail(execution: dict | None, prefix: str) -> None:
    """Print the death's own explanation under a one-line header.

    `prefix` names the gate doing the reporting so the lines are greppable
    next to its verdict line.
    """
    lines = failure_detail(execution)
    if not lines:
        return
    print(f"{prefix}: {FAILURE_HEADER}")
    for line in lines:
        print(line)


def print_completion_detail(execution: dict | None, prefix: str) -> None:
    """Print what a run that did NOT die actually did.

    The counterpart header to print_failure_detail's. It exists to be read by
    someone holding a failing gate and a theory that the agent never started:
    turns and dollars are the evidence that settles it.
    """
    lines = completion_detail(execution)
    if not lines:
        return
    print(
        f"{prefix}: the run did NOT error — this is what it did "
        f"(from the execution file):"
    )
    for line in lines:
        print(line)
