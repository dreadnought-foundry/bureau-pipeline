#!/usr/bin/env python3
"""The look afterward at a pull request that merged while its card couldn't be read (DRE-11687).

In a prelaunch project an hour without Linear stops no finished change, so the merge gate
lets one go on whose card was never seen with `check_before_merge.LABEL`. It puts
`check_before_merge.UNREAD_MARK` on that pull request first. Each sweep lists the merged
ones that carry it and reads their cards:

  * No card has the label: the mark comes off, and the look is over.
  * A card has it: one CRITICAL console alert names the person the card is assigned to, or
    the one who filed it, and the card gets one comment. Then the mark comes off.
  * A card has it, and a person checked the pull request before it merged after all: nobody
    is told, and the mark comes off. If GitHub can't say that, the person is told.
  * A card still can't be read: the mark stays, and the next sweep looks again. What the
    other cards say is said at once.

An alert that was lost, or a comment that was refused, keeps the mark on too, so it is
tried again: the alert's key and the comment's words are the same, and neither is said
twice. No line of the log names a person or repeats Linear's words, because it is public.

A request GitHub refuses because its hourly limit is used up is no failure (DRE-4214): the
step says so, the mark stays, and the next sweep looks again. Any other refusal is one.
"""
from __future__ import annotations

import json

import check_before_merge
import linear_ops
import pipeline_notice
import reconcile

TAG = "unread-card-look:"
LIST_LIMIT = 100


class UsedUp(Exception):
    """GitHub refused because its hourly limit is used up."""


def _said(err: str) -> str:
    """GitHub's reason for a refusal. Raises `UsedUp` with it when that is the limit."""
    said = check_before_merge._last_line(err)
    if reconcile._is_rate_limit_refusal(err):
        raise UsedUp(said)
    return said


def _gh(argv: list) -> tuple:
    """`check_before_merge`'s seam: reads through the sweep's loud read, writes on its App token."""
    if "--method" in argv:
        code, err = reconcile._gh_write(*argv[1:])
        return code, "", err
    try:
        return 0, reconcile.gh_read(*argv[1:]), ""
    except reconcile.ReconcileReadError as e:
        return 1, "", str(e)


def _merged() -> list[dict]:
    code, out, err = _gh(["gh", "pr", "list", "--repo", reconcile.REPO, "--state", "merged",
                          "--label", check_before_merge.UNREAD_MARK, "--limit", str(LIST_LIMIT),
                          "--json", "number,headRefName,body,url"])
    if code != 0:
        raise ValueError(_said(err))
    pulls = json.loads(out)
    if not isinstance(pulls, list) or not all(isinstance(p, dict) for p in pulls):
        raise ValueError("not a list of pull requests")
    return pulls


def cards(pull: dict) -> list[str]:
    """The cards it brought along: the one its build branch is for, and its batch line's."""
    import batch_cards

    branch = pull.get("headRefName") or ""
    own = reconcile.branch_card(branch) if branch.startswith("agent/") else None
    return list(dict.fromkeys(c for c in (own, *batch_cards.named(pull.get("body"))) if c))


def person(card: dict) -> str:
    for role in ("assignee", "creator"):
        if name := (card.get(role) or {}).get("name"):
            return name
    return "whoever is on duty"


def tell(card: dict, pull: dict) -> str | None:
    """The alert and the card's comment. What went wrong, or None."""
    ident, number = card["identifier"], pull["number"]
    label = check_before_merge.LABEL
    outcome = pipeline_notice.raise_notice(
        f"unchecked-merge:{reconcile.REPO.rsplit('/', 1)[-1]}:{number}:{ident}", severity="CRITICAL",
        title=f"{ident}: PR #{number} merged without the check its card asks for",
        body=(f"For {person(card)}: {ident} carries `{label}`, so a person had to check pull request "
              f"#{number} before it merged. It merged while Linear couldn't be read, and nobody "
              "had seen the label by then. Please check the change now, and take it back if it "
              "isn't right."),
        action_url=pull.get("url") or None,
        action_label="Open the pull request" if pull.get("url") else None)
    if outcome == "lost":
        return f"the alert for {ident} was not raised"
    key = f"merged-unchecked #{number} "
    try:
        if not linear_ops.count_comments(ident, key):
            refused = linear_ops.cmd_comment(
                ident,
                f"🚨 {key}— pull request #{number} merged without the check this card asks for "
                f"(`{label}`): Linear couldn't be read at that moment, and nobody had seen the "
                "label by then. Please check the change now.")
            if refused:
                return f"the comment on {ident} was refused"
    except Exception as e:  # noqa: BLE001 — tried again by the next sweep
        return f"{ident} was not told: {check_before_merge._linear_said(e)}"
    return None


def checked(number: int) -> bool:
    """Did a person mark it ready after the label was seen, by `gate`'s own rule?"""
    try:
        return check_before_merge.read_pull(reconcile.REPO, number, _gh).checked_since(
            check_before_merge.read_comments(reconcile.REPO, number, _gh))
    except check_before_merge.Unreadable as e:
        print(f"{TAG} PR #{number}: whether a person checked it is unknown: {e}")
        return False


def look(pull: dict) -> list[str]:
    """One merged pull request. The failures it leaves."""
    number, failures, over = pull["number"], [], True
    for ident in cards(pull):
        try:
            card = linear_ops.get_issue(ident, fresh=True)
            labeled = check_before_merge.card_labeled(card)
        except Exception as e:  # noqa: BLE001 — still unread, so the look isn't over
            print(f"{TAG} PR #{number}: {ident} still can't be read "
                  f"({check_before_merge._linear_said(e)})")
            over = False
            continue
        if labeled and not checked(number) and (failed := tell(card, pull)):
            failures.append(f"{TAG} PR #{number}: {failed}")
            over = False
        print(f"{TAG} PR #{number}: {ident} {'asked for the check' if labeled else 'asked for no check'}")
    if over:
        code, _, err = _gh(["gh", "api", f"repos/{reconcile.REPO}/issues/{number}/labels/"
                            f"{check_before_merge.UNREAD_MARK}", "--method", "DELETE"])
        if code != 0:
            failures.append(f"{TAG} PR #{number}: the mark stays on: {_said(err)}")
    return failures


def sweep(degrade=None) -> list[str]:
    """The failures the look leaves. `degrade` is the running sweep's own `_degrade`: that
    sweep is `__main__`, and `reconcile` here is a second copy with a ledger of its own."""
    def later(what: str, e: UsedUp) -> None:
        (degrade or reconcile._degrade)(
            TAG.rstrip(":"), what, e, "the next sweep looks again", "rate-limited")

    try:
        pulls = _merged()
    except UsedUp as e:
        later("the merged pull requests", e)
        return []
    except (ValueError, TypeError) as e:
        return [f"{TAG} the merged pull requests could not be listed: {e}"]
    failures = []
    for pull in pulls:
        try:
            failures += look(pull)
        except UsedUp as e:
            later(f"PR #{pull['number']}'s mark", e)
        except Exception as e:  # noqa: BLE001 — one odd row never costs the sweep the rest
            failures.append(f"{TAG} PR #{pull.get('number', '?')} could not be looked at: "
                            f"{type(e).__name__}")
    return failures
