#!/usr/bin/env python3
"""One receipt for a restarted plan run, shared by the medic and the sweep (DRE-9486).

On 2026-12-01 epic DRE-9339's plan run (agent-bureau run 46696542091) died,
and two recoveries could each restart it: the medic, reading the failed run,
and the reconcile sweep, reading the epic its children wait on
(`promotion_stall.run_dead`). Restarted by both, an epic gets two plan runs
racing to post one plan. Epic DRE-9481 gives them ONE receipt, posted on the
epic, that both write and both read — so a dead run is restarted by one of
them and never both.

This module is that receipt and nothing else: constants, a writer, a parser
and one question. Like `promotion_stall.py` it imports no Linear and no GitHub
code; the medic and sweep cards read the epic's comments and post the body.

## The once-key

`once_key(epic, run_id)` is the head of the receipt's first line —
`🔁 plan-run-restarted: DRE-9339 [run 46696542091]`, or `[no-run]` when the
epic had no plan run to restart. A caller restarts and posts only when no
comment on the epic opens with it, which `restarted` answers — given the
epic, it compares the epic as well as the run. The key names the run, so a
later run of the same epic that dies is restarted again.

## Only a first line is a receipt

`parse` reads the FIRST line of a comment and nothing else. A person quoting
the receipt, or a diagnosis pasting it further down, has restarted nothing,
and reading it as a receipt would stand a real restart down.

## The causes

Spelled here because this module imports neither of their sources;
`tests/test_plan_restart.py` holds `CAUSE_ROTATION` equal to
`credential_rotation.ROTATION_TAG` and `CAUSE_TRANSIENT` a member of
`medic_next_step.CLASSES`.
"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# The act writer. Import-safe: it reads the registry and the lane contract and
# nothing else.
import pipeline_act  # noqa: E402 — after the path insert, by design

#: The act's name and its tag (config/pipeline-acts.json).
RESTART_TAG = "plan-run-restarted"
RESTART_MARK = f"🔁 {RESTART_TAG}:"

#: Who restarted the run.
BY_MEDIC = "medic"
BY_SWEEP = "sweep"
BYS = (BY_MEDIC, BY_SWEEP)

#: Why it was restarted.
CAUSE_ROTATION = "credential-rotation"
CAUSE_TRANSIENT = "transient-infrastructure"
CAUSE_DEAD_RUN = "dead-plan-run"
CAUSE_NO_RUN = "no-plan-run"
CAUSES = (CAUSE_ROTATION, CAUSE_TRANSIENT, CAUSE_DEAD_RUN, CAUSE_NO_RUN)

NO_RUN = "no-run"

_WHO = {BY_MEDIC: "The medic", BY_SWEEP: "The reconcile sweep"}

_WHY = {
    CAUSE_ROTATION: "it died while the pipeline's credentials were being rotated",
    CAUSE_TRANSIENT: "it died of a transient infrastructure failure, not of anything in the epic",
    CAUSE_DEAD_RUN: "it ended without finishing the plan and nothing else was going to start it",
    CAUSE_NO_RUN: "no plan run for the epic was ever found",
}

# `\Z`, never `$`: `$` also matches before a trailing newline, and a key with
# one in it is a receipt nothing can read back.
_EPIC = re.compile(r"^[A-Z][A-Z0-9]*-\d+\Z")
_RUN = re.compile(r"^\d+\Z")
_LINE = re.compile(
    rf"^{re.escape(RESTART_MARK)} (?P<epic>[A-Z][A-Z0-9]*-\d+) "
    rf"\[(?:run (?P<run>\d+)|{NO_RUN})\] by=(?P<by>[a-z-]+) cause=(?P<cause>[a-z-]+)\Z"
)


def _token(run_id) -> str:
    """`run <id>`, or `no-run` for None. Raises on an id `parse` could not read back."""
    if run_id is None:
        return NO_RUN
    if not _RUN.match(str(run_id)):
        raise ValueError(f"a plan run id is a number, not {run_id!r}")
    return f"run {run_id}"


def once_key(epic: str, run_id) -> str:
    """The receipt's idempotency key, the head of its first line.

    Raises on an epic or run id `parse` could not read back: a key nothing
    can find burns nothing, and the next pass would restart the run again."""
    if not _EPIC.match(epic or ""):
        raise ValueError(f"an epic is an identifier like DRE-9339, not {epic!r}")
    return f"{RESTART_MARK} {epic} [{_token(run_id)}]"


def receipt(epic: str, run_id, *, by: str, cause: str, attempt: int | None = None) -> str:
    """The `🔁 plan-run-restarted:` receipt body, posted on the epic.

    First line `<once_key> by=<by> cause=<cause>`, a blank line, one paragraph
    saying who restarted which run and why, then the act trailer. An unknown
    `by` or `cause`, or an attempt that is not a positive whole number, raises
    before anything is composed."""
    if by not in BYS:
        raise ValueError(f"a plan run is restarted by one of {', '.join(BYS)}, not {by!r}")
    if cause not in CAUSES:
        raise ValueError(f"a plan run is restarted for one of {', '.join(CAUSES)}, not {cause!r}")
    if attempt is not None and (isinstance(attempt, bool) or not isinstance(attempt, int)
                                or attempt < 1):
        raise ValueError(f"an attempt is a positive whole number, not {attempt!r}")
    key = once_key(epic, run_id)
    if run_id is None:
        what = f"started a plan run for epic {epic}"
        that = "an epic with no plan run"
    else:
        what = f"restarted plan run {run_id} of epic {epic}"
        that = "that run"
    on = f" (attempt {attempt})" if attempt is not None else ""
    detail = (
        f"{key} by={by} cause={cause}\n\n"
        f"{_WHO[by]} {what}{on}, because {_WHY[cause]}. The medic and the sweep "
        f"both read this receipt before they restart anything, so a later pass "
        f"finding it restarts nothing more for {that} (DRE-9481)."
    )
    return pipeline_act.receipt(RESTART_TAG, detail)


def parse(body: str | None) -> dict | None:
    """`{"epic", "run", "by", "cause"}` when the body's FIRST line is a receipt
    line, else None. `run` is the id as written, or None for `[no-run]`. A
    `by` or `cause` that `receipt` would refuse is no receipt."""
    first = (body or "").split("\n", 1)[0].rstrip()
    found = _LINE.match(first)
    if not found or found["by"] not in BYS or found["cause"] not in CAUSES:
        return None
    return {"epic": found["epic"], "run": found["run"], "by": found["by"],
            "cause": found["cause"]}


def restarted(bodies, run_id, *, epic: str | None = None,
              cause: str | None = None) -> bool:
    """Has this run been restarted already? True when any body parses with
    `run_id` (None matches `[no-run]`), with `epic` and with `cause` when each
    is given. Without `epic` it keys on the run within the thread it is handed."""
    want = None if run_id is None else str(run_id)
    for body in bodies:
        found = parse(body)
        if found is None or found["run"] != want:
            continue
        if epic is not None and found["epic"] != epic:
            continue
        if cause is None or found["cause"] == cause:
            return True
    return False
