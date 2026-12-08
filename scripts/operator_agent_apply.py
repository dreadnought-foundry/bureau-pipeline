#!/usr/bin/env python3
"""The Operator Agent's close: the one command left of its writes (DRE-8925,
epic DRE-8738; the rest retired by DRE-9730, epic DRE-9716).

The CEO's decision of 2026-11-14 retired the run in which a model reads a card
and decides its step: a machine step is a typed row in the card's own pull
request, applied by fixed code with a receipt (`scripts/machine_steps.py`,
DRE-9721). DRE-9729 deleted the Operator Agent's workflow, and DRE-9730
removed what only it ran here — `claim` and `apply`, which wrote a `studio`,
`ceo` or `done-already` decision and its one write, and `do-claim` and
`do-post`, which posted a `do` card's claim and receipt. The Machine Steps
receipt is composed by `machine_steps.py` itself. What is left is the close a
standing `do` receipt names, which `machine_steps.py` calls directly through
`close_by_rule`:

    operator_agent_apply.py do-close <CARD>

## do-close

`do-close` reads the card and its whole thread through the read door,
`bureau_read.cards([card], max_age=DISPATCH_CARDS_MAX_AGE, comments="all",
relations=False)`, as `agent_task_snapshot.py` does, and from Linear
(`_linear_card`) in any other mode or on a `ReadUnknown` (the client prints
its `read-fallback:` line, and `_read_close` prints it for a `linear-hold`,
DRE-9823). It acts only when the newest `do` comment the
pipeline wrote over the card's current fingerprint is a receipt ending
`close: record-outcome`, `card-done` or `own-pr-merge`, with no
`GUARD_RETURN_TAG` comment after it, and the card is not in Done; otherwise
`operator-agent: <CARD> close — nothing owed`, exit 0. `own-pr-merge` first
reads the receipt's `pull request:` with `gh pr view <url> --json
state,mergedAt`: merged closes; open prints `close waits — pull request <url>
is open` and exits 0 until `pr_wait_days` (`config/operator-do.json`) after
the receipt. The close itself: a `no-code` card through the console's outcome
door, `console_outcome.record`, with `<rule>: <step>` and the receipt
comment's URL — the console writes its own `Outcome:` record, so the lane
guard never returns it, which a bare move to Done (and
`linear_ops.cmd_card_done`, which leaves a `no-code` card alone) would not
give; any other card by `linear_ops.cmd_state(card, "Done", expect=(<its
lane>,))`. Either prints `operator-agent: <CARD> closed — <rule> ·
<console|state>`.

The close itself, once the receipt is found, is `close_by_rule(card, issue,
rule, step, receipt_url, receipt_at, pull_request=None) -> (word, what)`
(DRE-9782), which the rows applier (DRE-9783) calls too, under its own
receipt: it writes nothing but the close and posts no comment, and
`do_close` turns its answer into the lines and exits below. `do_close`
hands it `lambda: _receipt_url(card, receipt)`, so the receipt's URL is read
only for a `no-code` close, after the `own-pr-merge` wait.

A close that may land on a later pass — the door unreachable, no
`BUREAU_READ_URL` or OIDC token, a 401, 403, 404 or 5xx, a pull request read
that failed, a `cmd_state` that answered False — writes nothing, prints
`operator-agent: <CARD> write refused — do · <what>` and exits 4: the
receipt stands, so the next `do-close` reads the same close as owed. A close
that never can — the door's 400 or 409, a pull request closed unmerged or
open past `pr_wait_days`, a receipt naming no pull request — posts one
`do-close` line through the act registry, as the act `operator-agent`,
`failed: <what> — the card is left where it was`, and exits 0: the card
waits for a person from then on. Nothing here ever writes an `Outcome:` line
itself.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bureau_read  # noqa: E402
import console_outcome  # noqa: E402
import lane_contract  # noqa: E402
import linear_ops  # noqa: E402
import operator_agent  # noqa: E402 — `_when`, the receipt's time
import operator_decide  # noqa: E402
import operator_do_ops  # noqa: E402
import pipeline_act  # noqa: E402

EXIT_OK = 0
EXIT_REFUSED = 4

DONE_LANE = "Done"
NO_CODE = "no-code"

_CARD_QUERY = """query($id: String!) { issue(id: $id) {
     identifier title description state { name } labels { nodes { name } }
   } }"""
#: The receipt's own URL, for the console's record: neither the door nor
#: `comment_records` carries one. The newest hundred comments hold it.
_COMMENT_URLS_QUERY = """query($id: String!) { issue(id: $id) {
     comments(first: 100) { nodes { body createdAt url } }
   } }"""


def _now() -> datetime:
    return datetime.now(UTC)


def _say(card: str, what: str) -> None:
    print(f"{operator_decide.LOG_TAG} {card} {what}")


def refusal_line(card: str, outcome: str, what: str) -> str:
    """The one line a write that did not land prints."""
    return f"{operator_decide.LOG_TAG} {card} write refused — {outcome} · {what}"


def _refused(card: str, outcome: str, what: str) -> int:
    print(refusal_line(card, outcome, what))
    return EXIT_REFUSED


def _post(card: str, body: str) -> None:
    """Post the receipt through the act registry. Raises on any failure, so a
    receipt that did not land is never read as posted."""
    problem = linear_ops.cmd_comment(card, pipeline_act.receipt("operator-agent", body))
    if problem:
        raise RuntimeError(problem)


def _lane(issue: dict | None) -> str:
    return ((issue or {}).get("state") or {}).get("name") or ""


def _same_lane(a: str, b: str) -> bool:
    aliases = lane_contract.aliases()
    return aliases.get(a, a) == aliases.get(b, b)


# --------------------------------------------------------------------------- #
# a do card's close (DRE-8925)                                                 #
# --------------------------------------------------------------------------- #


def _do_comments(records, fingerprint: str) -> list:
    """The pipeline's claims, receipts and close-failure lines over
    `fingerprint`, oldest first — the comments `_owed` reads."""
    return [r for r in records or [] if isinstance(r, dict) and r.get("authored_by_pipeline")
            and operator_decide.do_word(r) and operator_decide.do_fingerprint(r) == fingerprint]


def _ran_failed(transcript: dict) -> bool:
    return bool(transcript.get("failed")) or any(
        isinstance(ran, dict) and ran.get("exit") != 0
        for ran in transcript.get("commands") or [])


def _continues(plan) -> dict | None:
    """The plan's `continues`, as a receipt's ending, or None."""
    said = plan.get("continues") if isinstance(plan, dict) else None
    if not isinstance(said, dict) or not isinstance(said.get("remains"), str):
        return None
    try:
        after = datetime.strptime(str(said.get("after")), "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC)
    except ValueError:
        return None
    return {"ending": operator_decide.CONTINUES, "after": after, "remains": said["remains"]}


def _linear_card(card: str) -> dict:
    """The card's title, description, lane and labels, read from Linear."""
    issue = (linear_ops.gql(_CARD_QUERY, {"id": card}) or {}).get("issue")
    if not isinstance(issue, dict):
        raise linear_ops.LinearError(f"{card}: no such card")
    return issue


def _records(nodes, me) -> list:
    """Comment nodes, oldest first, as `linear_ops.comment_records` writes them."""
    return [{"body": n.get("body") or "",
             "authored_by_pipeline": bool(me) and ((n.get("user") or {}).get("id")) == me,
             "created_at": n.get("createdAt") or None} for n in nodes]


def _read_close(card: str) -> tuple:
    """`(issue, records)`: the card and its whole thread — through the read
    door in mode `on`, else, and on a `ReadUnknown`, from Linear. The door's
    client names every UNKNOWN it falls back on with a `read-fallback:` line
    but a skip, so a `linear-hold` — the close has no phase to skip — is
    named here, `read=cards`, before Linear is read (DRE-9823; DRE-9565 found
    it silent, and left it outside its three readers)."""
    if bureau_read.mode() == "on":
        try:
            read = bureau_read.cards([card], max_age=bureau_read.DISPATCH_CARDS_MAX_AGE,
                                     comments="all", relations=False)
        except bureau_read.ReadUnknown as held:
            if held.skip:
                bureau_read.note_fallback("cards", held.reason)
            return _linear_card(card), linear_ops.comment_records(card, whole_thread=True)
        node = read.nodes[0]
        # The authorship fact is this key's, never the door's (the
        # console's key): `linear_ops.comment_records`' rule.
        return node, _records(linear_ops.window_nodes(node.get("comments")),
                              linear_ops.viewer_id())
    return _linear_card(card), linear_ops.comment_records(card, whole_thread=True)


def _labels(issue: dict) -> list:
    return [(n or {}).get("name") or "" for n in ((issue.get("labels") or {}).get("nodes") or [])]


def _owed(card: str, issue: dict, records) -> tuple:
    """`(receipt, ending)` when the newest `do` comment over the card's
    current fingerprint is a receipt naming a close the agent makes, no
    lane-guard return follows it and the card is not in Done; else None."""
    fingerprint = operator_decide.fingerprint(issue)
    mine = _do_comments(records, fingerprint)
    if not mine or _same_lane(_lane(issue), DONE_LANE):
        return None
    receipt = mine[-1]
    ending = operator_decide.do_ending_from_receipt(receipt.get("body"))
    if (ending is None or ending["word"] != operator_decide.DO
            or ending["ending"] != operator_decide.CLOSED
            or ending["rule"] not in operator_decide.CLOSING_RULES):
        return None
    if operator_decide.guard_returned(records, receipt):
        return None
    return receipt, ending


def _pull_request(url: str) -> dict:
    """`gh pr view <url> --json state,mergedAt`, on the job's read-only token."""
    done = subprocess.run(["gh", "pr", "view", url, "--json", "state,mergedAt"],
                          capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "").strip()[:200]
                           or f"gh exited {done.returncode}")
    said = json.loads(done.stdout)
    if not isinstance(said, dict):
        raise RuntimeError("gh answered no pull request")
    return said


def _receipt_url(card: str, receipt: dict) -> str | None:
    data = linear_ops.gql(_COMMENT_URLS_QUERY, {"id": card}) or {}
    nodes = (((data.get("issue") or {}).get("comments")) or {}).get("nodes") or []
    stamp = receipt.get("created_at")
    for node in nodes:
        if node.get("body") == receipt.get("body") and (
                not stamp or node.get("createdAt") == stamp):
            return node.get("url") or None
    return None


def _close_failed(card: str, decision, what: str) -> int:
    """The one `do-close` line a close that can never land gets."""
    try:
        _post(card, operator_decide.do_close_failed_text(decision, what, _now()))
    except Exception as exc:  # noqa: BLE001 — not posted: the next pass reads it again
        return _refused(card, operator_decide.DO, f"the close-failure line ({exc})")
    _say(card, f"close failed — {what}; left for a person")
    return EXIT_OK


#: The four words `close_by_rule` answers (DRE-9782).
CLOSE_CLOSED, CLOSE_WAITS, CLOSE_LATER, CLOSE_NEVER = "closed", "waits", "later", "never"


def close_by_rule(card: str, issue: dict, rule: str, step: str, receipt_url, receipt_at,
                  pull_request: str | None = None) -> tuple:
    """`(word, what)`: the close a receipt names, made — what `do_close` does
    once it has found its receipt, and what the rows applier (DRE-9783) does
    once its own receipt lands (DRE-9782). It writes nothing but the close
    itself and posts no comment.

    `own-pr-merge` first waits on `pull_request`. Then a `no-code` card
    closes through the console's outcome door, `console_outcome.record(card,
    "<rule>: <step>", <receipt URL>)`, and any other card by
    `linear_ops.cmd_state(card, "Done", expect=(<its lane>,))`.
    `receipt_url` is the receipt comment's URL, or a zero-argument callable
    answering it, called only on the `no-code` path after the `own-pr-merge`
    wait; one that raises, or a URL that is empty, answers `later`.
    `receipt_at` is the receipt's time, or None, which never runs out
    `pr_wait_days`.

    `word` is `closed` (`what` is `<rule> · console|state`), `waits` (the
    pull request is open), `later` for a close a later pass may land — the
    door unreachable, no OIDC token, a 401, 403, 404 or 5xx, a failed read, a
    `cmd_state` that answered False — and `never` for one that never can: the
    door's 400 or 409, a pull request closed unmerged or open past
    `pr_wait_days`, no pull request named."""
    lane = _lane(issue)
    if rule == "own-pr-merge":
        if not pull_request:
            return CLOSE_NEVER, "the receipt names no pull request to wait on"
        try:
            said = _pull_request(pull_request)
        except Exception as exc:  # noqa: BLE001 — a read that failed may answer next pass
            return CLOSE_LATER, f"the read of pull request {pull_request} ({exc})"
        state = str(said.get("state") or "").upper()
        if not (said.get("mergedAt") or state == "MERGED"):
            if state == "CLOSED":
                return CLOSE_NEVER, f"pull request {pull_request} was closed unmerged"
            days = operator_do_ops.load()["pr_wait_days"]
            if receipt_at is not None and _now() - receipt_at >= timedelta(days=days):
                return CLOSE_NEVER, (f"pull request {pull_request} is still open "
                                     f"{days} days after the receipt")
            return CLOSE_WAITS, f"pull request {pull_request} is open"
    if NO_CODE in _labels(issue):
        try:
            url = receipt_url() if callable(receipt_url) else receipt_url
        except Exception as exc:  # noqa: BLE001 — a read that failed may answer next pass
            return CLOSE_LATER, f"the receipt's URL ({exc})"
        if not url:
            return CLOSE_LATER, "the receipt's URL — Linear named none"
        answer = console_outcome.record(card, f"{rule}: {step}", url)
        if answer.recorded:
            return CLOSE_CLOSED, f"{rule} · console"
        if answer.never:
            return CLOSE_NEVER, (f"the console refused the outcome "
                                 f"({answer.status}: {answer.detail or 'no body'})")
        return CLOSE_LATER, f"the outcome through the console ({answer.reason})"
    what = f"the move to {DONE_LANE}"
    try:
        moved = linear_ops.cmd_state(card, DONE_LANE, expect=(lane,))
    except Exception as exc:  # noqa: BLE001 — a write that raised did not land
        return CLOSE_LATER, f"{what} ({exc})"
    if not moved:
        return CLOSE_LATER, what
    return CLOSE_CLOSED, f"{rule} · state"


def do_close(card: str) -> int:
    issue, records = _read_close(card)
    owed = _owed(card, issue, records)
    if owed is None:
        _say(card, "close — nothing owed")
        return EXIT_OK
    receipt, ending = owed
    rule, lane = ending["rule"], _lane(issue)
    decision = operator_decide.do_decision_from_receipt({"card": card, "lane": lane}, receipt)
    word, what = close_by_rule(card, issue, rule, decision.step,
                               lambda: _receipt_url(card, receipt),
                               operator_agent._when(receipt.get("created_at")),
                               ending.get("pull_request"))
    if word == CLOSE_CLOSED:
        _say(card, f"closed — {what}")
        return EXIT_OK
    if word == CLOSE_WAITS:
        _say(card, f"close waits — {what}")
        return EXIT_OK
    if word == CLOSE_NEVER:
        return _close_failed(card, decision, what)
    return _refused(card, operator_decide.DO, what)


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def _cmd_do_close(args) -> int:
    try:
        return do_close(args.card)
    except Exception as exc:  # noqa: BLE001 — a read failed before any write
        print(refusal_line(args.card, operator_decide.DO, f"the close's read ({exc})"))
        return EXIT_REFUSED


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    dx = sub.add_parser("do-close", help="make the close a do card's receipt names")
    dx.add_argument("card")
    dx.set_defaults(fn=_cmd_do_close)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
