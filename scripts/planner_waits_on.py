#!/usr/bin/env python3
"""Does a planner no-plan wait in Queued on the blockers it named (DRE-10020)?

On 2026-12-08 the planner ran on the epic DRE-9616 and declined to plan it:
its open formal blocker DRE-9626, a PROOF in Hand-work whose epic DRE-9614 was
Done, was the only reason. It wrote its reason and no choices file. The
escalation step in `plan.yml` re-read the wait (`planning_route.py wait`), and
the strict rule released DRE-9626 — a proof of a Done epic does not hold a
waiting epic (DRE-7831) — so `escalate` found no choices file and parked the
epic in Triage under `🧹 planning-stall-park`. It had done the same twice on
2026-12-02. Nothing was broken and nobody had a decision to make: the epic
was waiting on a card, and the planner said which.

So the planner names the blockers it waits on, beside its reason, in
`$RUNNER_TEMP/planner-waits-on.json` (`briefs/planner.md`, `## When NOT to
plan`): one JSON object with exactly one key, `blockers`, a non-empty list of
unique card ids, `{"blockers": ["DRE-9626"]}`. `check` decides whether the
escalation step parks the epic in Queued under the route receipt, which
carries `(planner-named: <ID>, …)` so the sweep and `decide` hold each named
blocker until it is Done (DRE-10019). It writes `wait=true` only when:

  * the file exists and is that shape;
  * every id it names is an open `blockedBy` relation on the epic, read off
    the board (`prose_blockers.relation_blockers`), never off the planner's
    prose — any open kind, a built-out In Progress epic and a proof included;
  * every open `blockedBy` relation is named — a partial list would have the
    receipt predict the epic is planned while a blocker it left out still
    holds it;
  * the relations were read to the end (`prose_blockers.relations_unknown`);
  * the epic was never planned (`planning_route.planned_before` is ""): a
    re-planned epic is escalated as before.

Anything else — no file, a malformed one, an id that is not an open relation,
an open relation left unnamed, a re-planned epic, a read that failed (`planning_route.EpicUnread`) — writes
`wait=false` with the reason, and the step re-reads the wait as it always
has. It always exits 0.

The epic is read only through DRE-10019's seam,
`planning_route.read_epic_for_wait`, so this script adds no reader of its own.

Outputs (`--github-output`): `wait=true|false`,
`waits_on=<ID> (<state>)[, …]`, `named=<ID>[, …]` and `reason=<one line>`.

Run: python3 scripts/planner_waits_on.py check DRE-9616 \\
         --waits-on-file "$RUNNER_TEMP/planner-waits-on.json" \\
         --github-output "$GITHUB_OUTPUT"
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass

import planning_route
import prose_blockers

#: The one key the waits-on file carries.
KEY = "blockers"
#: A card id as the board writes it: `DRE-9626`.
_CARD_ID = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")


@dataclass(frozen=True)
class Route:
    """`check`'s answer: whether the epic waits on the blockers the planner
    named, the outputs the escalation step reads, and why."""

    wait: bool
    waits_on: str
    named: str
    reason: str


def _no_wait(reason: str) -> Route:
    return Route(wait=False, waits_on="", named="", reason=reason)


def read_waits_on(path: str) -> tuple[list[str] | None, str]:
    """`(ids, "")` for a waits-on file in the contract's shape, else
    `(None, why)`."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return None, "the planner wrote no waits-on file"
    except OSError as exc:
        return None, f"the planner's waits-on file could not be read ({exc})"
    try:
        doc = json.loads(text)
    except ValueError as exc:
        return None, f"the planner's waits-on file is not JSON ({exc})"
    if not isinstance(doc, dict) or set(doc) != {KEY}:
        return None, f"the planner's waits-on file is not one object with exactly the key `{KEY}`"
    ids = doc[KEY]
    if not isinstance(ids, list) or not ids:
        return None, f"the planner's waits-on file's `{KEY}` is not a non-empty list"
    if not all(isinstance(i, str) and _CARD_ID.fullmatch(i) for i in ids):
        return None, f"the planner's waits-on file's `{KEY}` holds something other than card ids"
    if len(set(ids)) != len(ids):
        return None, f"the planner's waits-on file's `{KEY}` names a card twice"
    return ids, ""


def route(card: dict, history, ids: list[str]) -> Route:
    """Does the epic `card`, with its lane `history`, wait on the blockers
    `ids` the planner named? `card` is `read_epic_for_wait`'s."""
    if prose_blockers.relations_unknown(card):
        return _no_wait("its formal relations were not read to the end, so the "
                        "blockers the planner named cannot be checked")
    open_ids = prose_blockers.relation_blockers(card)
    missing = sorted(set(ids) - open_ids)
    if missing:
        return _no_wait(f"the planner named {', '.join(missing)}, which is not an open "
                        f"formal blocker of the epic")
    unnamed = sorted(open_ids - set(ids))
    if unnamed:
        # The receipt says the epic is planned once every named blocker is
        # Done; an open blocker left out would still hold it then, so a
        # partial list is set aside and the recheck names what holds it.
        return _no_wait(f"the planner did not name {', '.join(unnamed)}, which is "
                        f"also an open formal blocker of the epic")
    planned = planning_route.planned_before(card, history)
    if planned:
        return _no_wait(planned)
    states = prose_blockers.blocker_states(card)
    named = sorted(ids)
    waits_on = ", ".join(f"{i} ({states[i]})" for i in named)
    return Route(
        wait=True,
        waits_on=waits_on,
        named=", ".join(named),
        reason=(f"the planner named {waits_on} as the open formal blocker(s) it "
                f"could not plan behind, so the epic waits in Queued until each is Done"),
    )


def check(lops, identifier: str, path: str) -> Route:
    """`route` for a live epic and the planner's waits-on file at `path`. The
    file is read first, so an escalation with no file reads nothing."""
    ids, why = read_waits_on(path)
    if ids is None:
        return _no_wait(why)
    try:
        card, history = planning_route.read_epic_for_wait(lops, identifier)
    except planning_route.EpicUnread as exc:
        return _no_wait(str(exc))
    return route(card, history, ids)


def _write_outputs(path: str | None, decided: Route) -> None:
    if not path:
        return
    pairs = (("wait", "true" if decided.wait else "false"),
             ("waits_on", decided.waits_on), ("named", decided.named),
             ("reason", decided.reason))
    try:
        with open(path, "a", encoding="utf-8") as fh:
            for key, value in pairs:
                fh.write(f"{key}={' '.join(str(value).split())}\n")
    except OSError as exc:
        print(f"planner waits-on: could not write step outputs: {exc}", file=sys.stderr)


def _cmd_check(identifier: str, waits_on_file: str, github_output: str | None) -> int:
    import linear_ops

    try:
        decided = check(linear_ops, identifier, waits_on_file)
    except Exception as exc:  # noqa: BLE001 — an unchecked file escalates as before
        decided = _no_wait(f"the planner's waits-on file could not be checked ({exc})")
    _write_outputs(github_output, decided)
    print(f"planner waits-on: {identifier} wait={'true' if decided.wait else 'false'}"
          f" — {decided.reason}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check", help="does the epic wait on the blockers the planner named?")
    p.add_argument("identifier")
    p.add_argument("--waits-on-file", required=True)
    p.add_argument("--github-output")
    args = parser.parse_args(argv)
    return _cmd_check(args.identifier, args.waits_on_file, args.github_output)


if __name__ == "__main__":
    sys.exit(main())
