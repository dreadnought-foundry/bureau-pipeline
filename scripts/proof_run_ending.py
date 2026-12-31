#!/usr/bin/env python3
"""How a proof run ends when its work was not done (DRE-13670, stdlib only).

A green run means the work was done. Two proof runs ended green without it:

  1. **The card asks for a screen and no app was started.** A repository with
     no `.github/bureau/proof-local.json`, or one whose declared app did not
     start, gives the proof no screen, and its `Local screen:` rows can only
     read `Not observed.` The run ends red and says why. The medic treats it
     like any red run: one re-run, then a diagnosis.
  2. **The reading was canceled or skipped.** The run ends red and names which
     of the two it was. Nothing is wrong with the work, so when no other step
     of the run failed the check prints one line, `NO_REPAIR_MARK`, which
     `medic_retry.py` answers with `refused-by-design`: no re-run and no
     diagnosis. When another step failed, a token or the Claude install, that
     step is why the reading was skipped and a re-run can help, so the line is
     not printed.

A run that is both is handled as the first. A reading that FAILED is not this
check's: `Fail if the agent step failed`, the job's last step, reports it.

The card's text is read by `screens`, a step of its own, because the medic
classifies the failed step's log and that log opens with the step's env.

CLI, both called by `proof-task.yml`:
  screens --github-output F   reads CARD_DESCRIPTION, writes `asked=true|false`
  check                       reads the names in `check`, exit 1 when red
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# The proof run's own modules are imported inside the functions that need them:
# medic_retry.py imports this module, and they would bring `release_train` and
# `linear_ops` into the medic's gate.

#: The proof run's workflow, as every calling stub names it.
PROOF_WORKFLOW = "proof task"

#: Opens the line the medic reads. The run's id follows it, so text quoted into
#: a log (a card, a note) cannot stand in for the check's own answer.
NO_REPAIR_MARK = "proof-run-ending: no-repair"

#: The step outcomes that mean the reading never finished, in the words the
#: run and the card say them in.
UNFINISHED = {"cancelled": "canceled", "skipped": "skipped"}

_SCREEN = re.compile(r"[\s*_`]*local screen[\s*_`]*:", re.I)
_LOG_PREFIX = re.compile(r"^.*?\d{4}-\d{2}-\d{2}T[\d:.]+Z\s?")


def asks_for_screen(description: str) -> bool:
    """Does the card carry a criterion that opens `Local screen:`?"""
    import plan_proof_reach
    return any(_SCREEN.match(c) for c in plan_proof_reach.criteria(description or ""))


def missing_screen(*, asked: bool, declared: str, status: str, note: str) -> str:
    """Why the proof saw no screen its card asks for, or "" when it could."""
    if not asked or status == "up":
        return ""
    import proof_local
    if status == "failed":
        why = f"the app did not start: {note or 'no reason was given'}"
    elif status == "none" or declared == "false":
        why = f"this repository has no {proof_local.DECLARATION}, so no app was started"
    else:
        why = "the step that starts the app left no status, so no app was started"
    return f"The card has a `Local screen:` criterion and the proof saw no screen: {why}."


def no_repair_line(run_id: str, word: str) -> str:
    return f"{NO_REPAIR_MARK} run={run_id} reading={word}"


def no_repair(log_text: str, *, run_id: str, workflow: str) -> str:
    """Why this failed proof run gets no repair, or "" when it keeps its own.

    Only a line that is exactly the check's own, for this run, counts.
    """
    if not run_id or (workflow or "").strip().lower() != PROOF_WORKFLOW:
        return ""
    said = {_LOG_PREFIX.sub("", line).strip() for line in (log_text or "").splitlines()}
    for word in UNFINISHED.values():
        if no_repair_line(run_id, word) in said:
            return (f"the proof's reading was {word} and no other step of the run "
                    f"failed, so there is nothing to repair: the run stays red and "
                    f"is neither re-run nor diagnosed.")
    return ""


def check(env) -> int:
    """Print why the run is red and return 1, or return 0."""
    screen = missing_screen(
        asked=env.get("SCREEN_ASKED") == "true", declared=env.get("LOCAL_DECLARED", ""),
        status=env.get("LOCAL_STATUS", ""), note=env.get("LOCAL_NOTE", ""))
    word = UNFINISHED.get(env.get("READING_OUTCOME", ""), "")
    if screen:
        print(f"::error::{screen}")
    if word:
        print(f"::error::The proof's reading was {word}, so this run did not do its work.")
        # `job.status` reads `cancelled` for a canceled job even when a step had
        # failed, so the steps' own conclusions are read beside it. Anything
        # unread keeps the repair.
        nothing_failed = (env.get("JOB_STATUS") in ("success", "cancelled")
                          and env.get("STEP_FAILED") == "false")
        if nothing_failed and not screen:
            print(no_repair_line(env.get("RUN_ID", ""), word))
    if screen or word:
        return 1
    print("proof run ending: nothing to fail on")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    screens = sub.add_parser("screens")
    screens.add_argument("--github-output", required=True)
    sub.add_parser("check")
    args = parser.parse_args(argv)
    if args.command == "check":
        return check(os.environ)
    asked = "true" if asks_for_screen(os.environ.get("CARD_DESCRIPTION", "")) else "false"
    with open(args.github_output, "a", encoding="utf-8") as fh:
        fh.write(f"asked={asked}\n")
    print(f"proof run ending: the card asks for a screen: {asked}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
