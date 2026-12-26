#!/usr/bin/env python3
"""The `check-before-merge` label: a card's pull request stays a draft until a person has checked it (DRE-11687).

Some work must be tried by hand before it merges (on DeltaSolv a merged phone
change goes out to phones as an automatic update), and some must be read by
someone outside first: sign-in, a database change, anything about one company
seeing another's data. A person puts `LABEL` on the card in Linear, and only a
person takes it off: `linear_ops.agent_label_refusal` and `linear_ops.remove_label`
refuse it to the pipeline.

## The one rule for "someone has checked it"

`PullState.checked`, asked everywhere: the pull request is not a draft, and its
newest `ReadyForReviewEvent` was made by a person's account (GitHub's actor type
`User`). A pull request opened ready and never made a draft has no such event, so
it has not been checked. An event whose account GitHub no longer names was not
shown to be a person's, so it does not count either. A fix pushed after the check
does not undo it.

## Who asks

  * `agent-task.yml` before the build (`prompt`) — the builder is told to open a
    draft. That is an instruction, not the control.
  * `agent-task.yml` after `Push rescue` (`after-build`) — a ready, unchecked pull
    request is made a draft, or the run fails and the card says so.
  * `evaluate_and_merge.sh` (`gate`) — the control. A labeled card's unchecked pull
    request is never merged; a label or a timeline that cannot be read waits.
  * `reconcile.py` — the review lane makes a ready, unchecked one a draft, and never
    marks a labeled card's draft ready.
  * `deliver_rescue.py` and `blocker_branch_pr.py` — the two other routes that open a
    card's pull request.

Every read that fails raises `Unreadable`, and every caller says what that means:
unreadable is never "no label" and never "checked".

## The vendor boundary (standards/vendor-boundaries.md)

The draft is made with `gh pr ready --undo` on the pipeline's own App token, the kind
the sweep marks one ready with, and counts only when `isDraft` reads back `true`. On a
pull request that is already a draft nothing is written, so any of this can be repeated.

    check_before_merge.py prompt <CARD>
    check_before_merge.py after-build --card <CARD> --repo <owner/name>
    check_before_merge.py gate --card <CARD> --repo <owner/name> --pr <n>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404 — fixed-arg gh calls, shell=False
import sys
from collections.abc import Callable
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

#: Keeps the card's pull request a draft until a person has checked it; only a person puts it on or takes it off, in Linear.
LABEL = "check-before-merge"

#: What the card's one waiting comment is found by, followed by ` #<number> `. With the
#: space after the number, so #62's comment is not #629's.
WAITING_KEY = "check-before-merge-draft"

#: The open pull requests one listing asks for. A listing that comes back full may have
#: cut this card's off, so it is unreadable rather than "none".
LIST_LIMIT = 500

_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      state
      isDraft
      timelineItems(itemTypes: [READY_FOR_REVIEW_EVENT], last: 1) {
        nodes { ... on ReadyForReviewEvent { actor { __typename login } } }
      }
    }
  }
}
"""

#: `(argv) -> (returncode, stdout, stderr)`, the seam every caller hands its own `gh` in by.
Run = Callable[[list], tuple]


class Unreadable(RuntimeError):
    """A fact the rule needs could not be read. Never "no label", never "checked"."""


class NotMade(RuntimeError):
    """The pull request could not be made a draft, or was not confirmed as one."""


class PullState(NamedTuple):
    """What GitHub says of one pull request. `checked_by` is the login of the person
    whose account made the newest ready mark, or "" when no person's did."""

    is_open: bool
    is_draft: bool
    checked_by: str

    @property
    def checked(self) -> bool:
        """THE rule. Every caller asks this and none restates it."""
        return not self.is_draft and bool(self.checked_by)


def _run_gh(argv: list) -> tuple:
    try:
        done = subprocess.run(  # nosec B603 — fixed-arg gh call, shell=False
            argv, capture_output=True, text=True, check=False, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, "", str(e)
    return done.returncode, done.stdout or "", done.stderr or ""


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1][:300] if lines else "no reason given"


# ── the label ────────────────────────────────────────────────────────────────
def card_labeled(card: dict | None) -> bool:
    """Does this card, as a caller already read it, wear `LABEL`? `Unreadable` when the
    record carries no list of labels."""
    labels = (card or {}).get("labels")
    nodes = labels.get("nodes") if isinstance(labels, dict) else None
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        raise Unreadable("the card's labels could not be read")
    return LABEL in {str(n.get("name") or "").strip().lower() for n in nodes}


def read_label(card: str) -> bool:
    """Does the card wear `LABEL` now? One live Linear read, never a snapshot: a person
    may have put it on while the build ran."""
    try:
        import linear_ops

        found = linear_ops.get_issue(card, fresh=True)
    except Exception as e:  # noqa: BLE001 — any failed read is the same answer
        raise Unreadable(f"{card}'s labels could not be read from Linear: "
                         f"{_last_line(str(e))}") from e
    try:
        return card_labeled(found)
    except Unreadable as e:
        raise Unreadable(f"{card}'s labels could not be read from Linear") from e


# ── the pull request ─────────────────────────────────────────────────────────
def read_pull(repo: str, number: int | str, run: Run | None = None) -> PullState:
    """The pull request's state and who last marked it ready, in one read."""
    owner, _, name = repo.partition("/")
    code, out, err = (run or _run_gh)(
        ["gh", "api", "graphql", "-f", f"query={_QUERY}", "-f", f"owner={owner}",
         "-f", f"name={name}", "-F", f"number={int(number)}"])
    if code != 0:
        raise Unreadable(f"PR #{number} could not be read from GitHub: {_last_line(err)}")
    try:
        data = json.loads(out)
        if data.get("errors"):
            raise ValueError("the answer carries errors")
        pull = data["data"]["repository"]["pullRequest"]
        state, draft = pull["state"], pull["isDraft"]
        nodes = pull["timelineItems"]["nodes"]
        if not isinstance(draft, bool) or not isinstance(state, str) or not isinstance(nodes, list):
            raise TypeError("a field of the wrong type")
        who = ""
        if nodes:
            actor = nodes[-1]["actor"]
            if actor is not None and actor["__typename"] == "User":
                who = str(actor["login"])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Unreadable(f"PR #{number}'s answer from GitHub could not be read ({e})") from e
    return PullState(state.upper() == "OPEN", draft, who)


def make_draft(repo: str, number: int | str, run: Run | None = None) -> None:
    """Make it a draft. Returns only when GitHub reads `isDraft` back `true`."""
    run = run or _run_gh
    code, _, err = run(["gh", "pr", "ready", str(number), "--undo", "--repo", repo])
    if code != 0:
        raise NotMade(f"GitHub refused to make PR #{number} a draft: {_last_line(err)}")
    code, out, err = run(["gh", "pr", "view", str(number), "--repo", repo, "--json", "isDraft"])
    try:
        draft = json.loads(out).get("isDraft") if code == 0 else None
    except (ValueError, AttributeError):
        draft = None
    if draft is not True:
        raise NotMade(f"PR #{number} was asked to be a draft and does not read back as one")


def open_pulls(card: str, repo: str, run: Run | None = None) -> list[dict]:
    """The open pull requests on this card's own `agent/<CARD>-…` branches."""
    code, out, err = (run or _run_gh)(
        ["gh", "pr", "list", "--repo", repo, "--state", "open",
         "--json", "number,headRefName", "--limit", str(LIST_LIMIT)])
    if code != 0:
        raise Unreadable(f"{card}'s open pull requests could not be read: {_last_line(err)}")
    try:
        rows = json.loads(out)
        if not isinstance(rows, list) or len(rows) >= LIST_LIMIT:
            raise ValueError("not a whole list")
        return [row for row in rows if own_branch(card, row["headRefName"])]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Unreadable(f"{card}'s open pull requests could not be read ({e})") from e


def own_branch(card: str, branch: str | None) -> bool:
    """Is this one of the card's own build branches? Red-Main Repair's, Dependabot's and
    the housekeeping branches are not, and none of this applies to them."""
    import card_pr  # here, not above: `deliver_rescue.py`'s handoff imports this module

    return (branch or "").startswith("agent/") and card_pr.matches_card(branch, card)


# ── what the card is told ────────────────────────────────────────────────────
def waiting_note(number: int | str) -> str:
    return (
        f"🧹 {WAITING_KEY} #{number} — pull request #{number} is a draft, waiting for a "
        "hands-on check: a person tries the change, or someone outside reads it, whichever "
        f"this card's `{LABEL}` label was put on for. Once that is done, a person marks the "
        "pull request ready for review on GitHub, and that releases it to review and merge."
    )


def announce(card: str, number: int | str) -> None:
    """Say it once per pull request, whichever route made the draft. Never raises: the
    draft stands without the comment, and the sweep's next pass tries it again."""
    try:
        import linear_ops

        if linear_ops.count_comments(card, f"{WAITING_KEY} #{number} "):
            return
        linear_ops.cmd_comment(card, waiting_note(number))
    except Exception as e:  # noqa: BLE001 — the draft is the hold, the comment is the notice
        print(f"{LABEL}: {card} was not told that PR #{number} waits as a draft: "
              f"{_last_line(str(e))}", file=sys.stderr)


def report_failure(card: str, why: str) -> None:
    """The draft could not be made, or could not be asked about: the card says so, and a
    comment Linear refuses is said in the log beside it."""
    print(f"::error title={LABEL}::{card}: {why}. The merge gate is holding the pull request.")
    try:
        import linear_ops

        refused = linear_ops.cmd_comment(
            card,
            f"🚨 {LABEL}: {why}. The merge gate is holding the pull request: it merges "
            f"nothing while this card's `{LABEL}` label is on, or cannot be read, and no "
            "person has marked the pull request ready. The sweep tries the draft again.")
    except Exception as e:  # noqa: BLE001 — the log is the channel that is left
        refused = _last_line(str(e))
    if refused:
        print(f"::error title={LABEL}::Linear refused the comment on {card} that says so: {refused}")


# ── the hold ─────────────────────────────────────────────────────────────────
def hold(card: str, repo: str, number: int | str, run: Run | None = None) -> str:
    """For a card that wears `LABEL`: make its pull request a draft unless a person has
    checked it. `checked`, `closed`, `draft` (it already was) or `made`. `Unreadable` or
    `NotMade` when neither could be shown."""
    pull = read_pull(repo, number, run)
    if not pull.is_open:
        return "closed"
    if pull.checked:
        return "checked"
    if not pull.is_draft:
        make_draft(repo, number, run)
    announce(card, number)
    return "draft" if pull.is_draft else "made"


def after_build(card: str, repo: str) -> int:
    """The build's own step. 0 when the card has no label, no open pull request, or one
    that is a draft or checked; 1, with the card told, when that could not be shown."""
    why = ""
    try:
        if not read_label(card):
            print(f"{LABEL}: {card} does not carry the label")
            return 0
    except Unreadable as e:
        why = str(e)
    try:
        pulls = open_pulls(card, repo)
    except Unreadable as e:
        report_failure(card, "; ".join(filter(None, (why, str(e)))))
        return 1
    if not pulls:
        print(f"{LABEL}: {card} has no open pull request")
        return 0
    if why:
        report_failure(card, f"{why}, so whether its pull request must be a draft is unknown")
        return 1
    failed = []
    for row in pulls:
        try:
            print(f"{LABEL}: {card} PR #{row['number']}: {hold(card, repo, row['number'])}")
        except (Unreadable, NotMade) as e:
            failed.append(str(e))
    if failed:
        report_failure(card, "; ".join(failed))
    return 1 if failed else 0


def gate(card: str, repo: str, number: str) -> tuple[str, str]:
    """`(merge | hold | wait, reason)` for a pull request the merge gate decided to merge."""
    try:
        if not read_label(card):
            return "merge", f"{card} does not carry {LABEL}"
        pull = read_pull(repo, number)
    except Unreadable as e:
        return "wait", (f"{e}, so whether a person must check this pull request first is "
                        "unknown (DRE-11687)")
    if pull.checked:
        return "merge", f"{pull.checked_by} marked it ready for review"
    return "hold", (
        f"{card} carries the {LABEL} label and no person has checked this pull request: make "
        "it a draft and mark it ready for review once it has been checked, or have a person "
        "take the label off the card (DRE-11687)")


def prompt(card: str) -> str:
    """What step 5 of the build prompt adds for a labeled card, or "". A label that cannot
    be read here adds nothing: the step after the build asks again."""
    import agent_task_snapshot

    try:
        snap = agent_task_snapshot.load(card)
        labeled = card_labeled(snap["issue"]) if snap else read_label(card)
    except Unreadable as e:
        print(f"{LABEL}: {e} — the builder is told nothing", file=sys.stderr)
        return ""
    if not labeled:
        return ""
    return (f"This card carries the `{LABEL}` label: open the pull request as a draft "
            "(`gh pr create --draft`) and leave it a draft. A person marks it ready for "
            "review once it has been checked; you never do.")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="check_before_merge.py")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prompt").add_argument("card")
    for name in ("after-build", "gate"):
        p = sub.add_parser(name)
        p.add_argument("--card", required=True)
        p.add_argument("--repo", required=True)
        if name == "gate":
            p.add_argument("--pr", required=True)
    args = parser.parse_args(argv)
    if args.command == "prompt":
        print(f"prompt={prompt(args.card)}")
        return 0
    if args.command == "after-build":
        return after_build(args.card, args.repo)
    answer, reason = gate(args.card, args.repo, args.pr)
    print(f"answer={answer}\nreason={' '.join(reason.split())}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
