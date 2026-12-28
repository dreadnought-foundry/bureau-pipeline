#!/usr/bin/env python3
"""The `check-before-merge` label: a card's pull request stays a draft until a person has checked it (DRE-11687).

Some work must be tried by hand before it merges (on DeltaSolv a merged phone
change goes out to phones as an automatic update), and some must be read by
someone outside first: sign-in, a database change, anything about one company
seeing another's data. A person puts `LABEL` on the card in Linear, and only a
person takes it off: `linear_ops.agent_label_refusal` and `linear_ops.remove_label`
refuse it to the pipeline.

## The one rule for "someone has checked it"

`PullState.checked_since`, asked everywhere: the pull request is not a draft, and its
newest `ReadyForReviewEvent` was made by a person's account (GitHub's actor type
`User`), after the pipeline's comment that says the label is on (`remember`). One marked
ready before that was not marked with the label in view, so it goes back to a draft. A pull request opened ready and never made a draft has no such event, so
it has not been checked. An event whose account GitHub no longer names was not
shown to be a person's, so it does not count either. A fix pushed after the check
does not undo it.

## Who asks

  * `agent-task.yml` before the build (`prompt`) — the builder is told to open a
    draft. That is an instruction, not the control.
  * `agent-task.yml` after `Push rescue` (`after-build`) — a ready, unchecked pull
    request is made a draft, or the run fails and the card says so.
  * `evaluate_and_merge.sh` (`gate`) — the control. A labeled card's unchecked pull
    request is never merged, whether the card is the branch's own or one on the pull
    request's `Batch closes:` line; a timeline that cannot be read waits.
  * `reconcile.py` — the review lane makes a ready, unchecked one a draft, and never
    marks a labeled card's draft ready.
  * `deliver_rescue.py` and `blocker_branch_pr.py` — the two other routes that open a
    card's pull request.

Every read that fails raises `Unreadable`, and every caller says what that means:
unreadable is never "checked", and never "no label" without the log saying so.

## When Linear cannot be read

An hour without Linear may not stop every finished change. So what a card was last seen
with is kept on its pull request, as one comment each time it changes (`remember`), and
`last_seen` reads it back from the pipeline's own accounts only. Without Linear, the gate
and the build's step hold a pull request whose card was last seen with the label. For any
other the gate decides by the project:

  * It deletes something, by its own changed files (`deletes`): it waits, in every project.
  * The project is `live`, or has no mark, or its mark cannot be read: it waits.
  * The project is `prelaunch`: it goes on, with one `::warning` in the log and
    `UNREAD_MARK` on the pull request. One that cannot be marked waits.

`unread_card_look.py` looks once at every marked pull request that merged, as soon as its
cards can be read, and a card that asked for the check reaches a named person.

## The vendor boundary (standards/vendor-boundaries.md)

The draft is made with `gh pr ready --undo` on the pipeline's own App token, the kind
the sweep marks one ready with, and counts only when `isDraft` reads back `true`. On a
pull request that is already a draft nothing is written, so any of this can be repeated.

    check_before_merge.py prompt <CARD>
    check_before_merge.py after-build --card <CARD> --repo <owner/name> --seen-at-start <true|>
    check_before_merge.py gate --card <CARD or ""> --view-file <f> --repo <owner/name>
                               --pr <n> --comments-file <f> --stage <stage>
                               --compare-file <f>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 — fixed-arg gh calls, shell=False
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

#: Keeps the card's pull request a draft until a person has checked it; only a person puts it on or takes it off, in Linear.
LABEL = "check-before-merge"

#: What the card's one waiting comment is found by, followed by ` #<number> `. With the
#: space after the number, so #62's comment is not #629's.
WAITING_KEY = "check-before-merge-draft"

#: What opens the comment that keeps what a card was last seen with: ` on` or ` off` follows.
SEEN_KEY = f"🏷️ {LABEL}: last seen"

#: On a pull request that went on while a card it brings along could not be read. GitHub's
#: label, not Linear's: `unread_card_look.py` finds the merged ones by it and takes it off.
UNREAD_MARK = "card-not-read"

#: GitHub's compare record names at most this many files, so a list this long may be cut.
COMPARE_FILES = 300

#: A database step, a file that says what is built at the host, and the words in one that
#: delete. Generous on purpose: one wrongly taken for a deletion only waits until Linear
#: answers. So any line taken out of a file of the second kind counts.
_DATABASE = re.compile(r"(?:^|/)(?:alembic|migrations?|prisma)/|\.sql$", re.I)
_BUILT = re.compile(r"(?:^|/)(?:infra|infrastructure|cdk|terraform|cloudformation|pulumi)/"
                    r"|\.(?:tf|prisma)$|[-_]stack\.\w+$|(?:^|/)(?:template|serverless)\.ya?ml$", re.I)
_DELETES = re.compile(r"^\+.*(?:drop|delet|truncate|remov|destroy)", re.I | re.M)
_TAKEN_OUT = re.compile(r"^-", re.M)

#: The accounts whose word that is, as REST names them: the worker pool and the merger.
PIPELINE_LOGINS = ("agent-bureau-bot[bot]", "agent-bureau-bot-2[bot]",
                   "agent-bureau-bot-3[bot]", "agent-bureau-bot-4[bot]",
                   "agent-bureau-qa-bot[bot]")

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
        nodes { ... on ReadyForReviewEvent { createdAt actor { __typename login } } }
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
    whose account made the newest ready mark, or "" when no person's did; `checked_at` is
    when that was."""

    is_open: bool
    is_draft: bool
    checked_by: str
    checked_at: str = ""

    @property
    def checked(self) -> bool:
        """Half of the rule: a person marked it ready, and it still is."""
        return not self.is_draft and bool(self.checked_by)

    def checked_since(self, comments: list) -> bool:
        """THE rule: a person marked it ready after one of its `comments` said the label is
        on. Every caller asks this and none restates it."""
        seen, at = _newest_sight(comments)
        return self.checked and bool(seen) and _when(self.checked_at) > _when(at)


def _when(stamp: str) -> datetime:
    try:
        moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    except ValueError as e:
        raise Unreadable(f"a time on the pull request could not be read ({stamp!r})") from e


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


def _linear_said(e: Exception) -> str:
    """What the log may say of an error from Linear: its status, or only its kind. Linear's
    own words can quote a card, and the log is public."""
    status = re.search(r"\bHTTP \d{3}\b", str(e))
    return status[0] if status else type(e).__name__


# ── the label ────────────────────────────────────────────────────────────────
def card_labeled(card: dict | None) -> bool:
    """Does this card, as a caller already read it, wear `LABEL`? `Unreadable` when the
    record carries no list of labels, or one without its name that may be this one."""
    labels = (card or {}).get("labels")
    nodes = labels.get("nodes") if isinstance(labels, dict) else None
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        raise Unreadable("the card's labels could not be read")
    names = {str(n.get("name") or "").strip().lower() for n in nodes}
    if LABEL not in names and "" in names:
        raise Unreadable("one of the card's labels came without its name")
    return LABEL in names


def read_label(card: str) -> bool:
    """Does the card wear `LABEL` now? One live Linear read, never a snapshot: a person
    may have put it on while the build ran."""
    try:
        import linear_ops

        found = linear_ops.get_issue(card, fresh=True)
    except Exception as e:  # noqa: BLE001 — any failed read is the same answer
        raise Unreadable(f"{card}'s labels could not be read from Linear: "
                         f"{_linear_said(e)}") from e
    try:
        return card_labeled(found)
    except Unreadable as e:
        raise Unreadable(f"{card}'s labels could not be read from Linear") from e


# ── what the card was last seen with ─────────────────────────────────────────
def seen_note(on: bool) -> str:
    return (f"{SEEN_KEY} on — if the card can't be read later, this pull request waits "
            "until a person has checked it." if on else
            f"{SEEN_KEY} off — if the card can't be read later, this pull request goes on.")


def last_seen(comments: list) -> bool | None:
    """With the label, without it, or None: no comment of the pipeline's says."""
    return _newest_sight(comments)[0]


def _newest_sight(comments: list) -> tuple[bool | None, str]:
    """`last_seen`'s answer, and when the comment that gives it was written."""
    seen, at = None, ""
    for comment in comments:
        if (comment.get("user") or {}).get("login") in PIPELINE_LOGINS:
            words = str(comment.get("body") or "").removeprefix(SEEN_KEY).split(" ", 2)
            if words[:1] == [""] and words[1:2] in (["on"], ["off"]):
                seen, at = words[1] == "on", str(comment.get("created_at"))
    return seen, at


def _flat(answer: list) -> list:
    """GitHub's comments, in pages or in one list."""
    return [r for page in answer for r in (page if isinstance(page, list) else [page])]


def read_comments(repo: str, number: int | str, run: Run | None = None) -> list:
    code, out, err = (run or _run_gh)(
        ["gh", "api", "--paginate", "--slurp",
         f"repos/{repo}/issues/{int(number)}/comments?per_page=100"])
    if code != 0:
        raise Unreadable(f"PR #{number}'s comments could not be read: {_last_line(err)}")
    try:
        rows = _flat(json.loads(out))
        if not all(isinstance(row, dict) for row in rows):
            raise TypeError("a comment of the wrong type")
    except (ValueError, TypeError) as e:
        raise Unreadable(f"PR #{number}'s comments could not be read ({e})") from e
    return rows


def remember(repo: str, number: int | str, on: bool, run: Run | None = None) -> None:
    """Keep on the pull request what its card was just seen with, once per change. Never
    raises: what was seen decides now, and this is for a time when Linear cannot say."""
    run = run or _run_gh
    try:
        if bool(last_seen(read_comments(repo, number, run))) is on:
            return
        code, _, err = run(["gh", "api", f"repos/{repo}/issues/{int(number)}/comments",
                            "--method", "POST", "-f", f"body={seen_note(on)}"])
        why = _last_line(err) if code != 0 else ""
    except Unreadable as e:
        why = str(e)
    if why:
        print(f"{LABEL}: what the card was seen with is not kept on PR #{number}: {why}",
              file=sys.stderr)


def goes_on(card: str, number: int | str, why: str) -> None:
    """The line in the log for one that goes on while its card cannot be read."""
    print(f"::warning title={LABEL}::{card} PR #{number} goes on without the label being "
          f"read, and it was not last seen with it: {why}", file=sys.stderr)


def deletes(compare_file: str) -> str:
    """What this pull request deletes by its own changed files, or "". A file, something a
    database step deletes, or something taken out of a file that says what is built.
    `Unreadable` when the list of files is not whole, or when such a file's lines are not
    in it."""
    try:
        with open(compare_file, encoding="utf-8") as fh:
            files = json.load(fh)["files"]
        if not files or len(files) >= COMPARE_FILES:
            raise ValueError("not a whole list")
        for one in files:
            name, how = one["filename"], one["status"]
            if how == "removed":
                return f"it deletes {name}"
            names = (name, one.get("previous_filename") or "")
            built = any(map(_BUILT.search, names))
            if built or any(map(_DATABASE.search, names)):
                if _DELETES.search(one["patch"]) or (built and _TAKEN_OUT.search(one["patch"])):
                    return f"{name} may delete something in the database or at the host"
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Unreadable(f"its changed files could not be read ({type(e).__name__})") from e
    return ""


def mark_unread(repo: str, number: int | str, run: Run | None = None) -> None:
    """Put `UNREAD_MARK` on the pull request, for the look afterward."""
    code, _, err = (run or _run_gh)(
        ["gh", "api", f"repos/{repo}/issues/{int(number)}/labels", "--method", "POST",
         "-f", f"labels[]={UNREAD_MARK}"])
    if code != 0:
        raise Unreadable(f"PR #{number} could not be marked for a look afterward: {_last_line(err)}")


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
        who = at = ""
        if nodes:
            actor = nodes[-1]["actor"]
            if actor is not None and actor["__typename"] == "User":
                who, at = str(actor["login"]), str(nodes[-1]["createdAt"])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Unreadable(f"PR #{number}'s answer from GitHub could not be read ({e})") from e
    return PullState(state.upper() == "OPEN", draft, who, at)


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
def waiting_note(number: int | str, undone: bool = False) -> str:
    """`undone`: a person had marked it ready, before the label was seen."""
    why = ("It had been marked ready before the label was seen, so that mark didn't count. "
           if undone else "")
    return (
        f"🧹 {WAITING_KEY} #{number} — {why}Pull request #{number} is a draft, waiting for a "
        "hands-on check: a person tries the change, or someone outside reads it, whichever "
        f"this card's `{LABEL}` label was put on for. Once that is done, a person marks the "
        "pull request ready for review on GitHub, and that releases it to review and merge."
    )


def announce(card: str, number: int | str, undone: bool = False) -> None:
    """Say it once per pull request, whichever route made the draft, and again when a
    person's ready mark was undone. Never raises: the draft stands without the comment, and
    the sweep's next pass tries it again."""
    try:
        import linear_ops

        if not undone and linear_ops.count_comments(card, f"{WAITING_KEY} #{number} "):
            return
        linear_ops.cmd_comment(card, waiting_note(number, undone))
    except Exception as e:  # noqa: BLE001 — the draft is the hold, the comment is the notice
        print(f"{LABEL}: {card} was not told that PR #{number} waits as a draft: "
              f"{_linear_said(e)}", file=sys.stderr)


def report_failure(card: str, why: str) -> None:
    """The draft could not be made, or could not be asked about: the card says so, and a
    comment Linear refuses is said in the log beside it."""
    print(f"::error title={LABEL}::{card}: {why}. The merge gate is holding the pull request.")
    try:
        import linear_ops

        refused = linear_ops.cmd_comment(
            card,
            f"🚨 {LABEL}: {why}. The merge gate is holding the pull request: it merges "
            f"nothing while this card's `{LABEL}` label is on, and no person has marked "
            "the pull request ready. The sweep tries the draft again.")
    except Exception as e:  # noqa: BLE001 — the log is the channel that is left
        refused = _linear_said(e)
    if refused:
        print(f"::error title={LABEL}::Linear refused the comment on {card} that says so: {refused}")


# ── the hold ─────────────────────────────────────────────────────────────────
def hold(card: str, repo: str, number: int | str, run: Run | None = None) -> str:
    """For a card that wears `LABEL`: make its pull request a draft unless a person has
    checked it since. `checked`, `closed`, `draft` (it already was) or `made`. `Unreadable` or
    `NotMade` when neither could be shown."""
    pull = read_pull(repo, number, run)
    if not pull.is_open:
        return "closed"
    if pull.checked and pull.checked_since(read_comments(repo, number, run)):
        return "checked"
    if not pull.is_draft:
        make_draft(repo, number, run)
    remember(repo, number, True, run)
    announce(card, number, undone=pull.checked)
    return "draft" if pull.is_draft else "made"


def after_build(card: str, repo: str, seen_at_start: bool = False) -> int:
    """The build's own step. 0 when the card has no label, no open pull request, or one
    that is a draft or checked; 1, with the card told, when that could not be shown. A
    label that cannot be read now is the one the build began with, or the one last seen."""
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
    failed = []
    for row in pulls:
        try:
            if why and not seen_at_start and not last_seen(read_comments(repo, row["number"])):
                goes_on(card, row["number"], why)
                continue
            print(f"{LABEL}: {card} PR #{row['number']}: {hold(card, repo, row['number'])}")
        except (Unreadable, NotMade) as e:
            failed.append("; ".join(filter(None, (why, str(e)))))
    if failed:
        report_failure(card, "; ".join(failed))
    return 1 if failed else 0


def cards_of(card: str, view_file: str) -> list[str]:
    """The cards a pull request brings along: its own, if it has one, and every card on its
    `Batch closes:` line. `view_file` is the pull request as the merge gate read it."""
    import batch_cards

    try:
        with open(view_file, encoding="utf-8") as fh:
            named = batch_cards.named(json.load(fh)["body"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Unreadable(f"the pull request's description could not be read ({e})") from e
    return list(dict.fromkeys(c for c in (card, *named) if c))


def gate(card: str, view_file: str, repo: str, number: str, comments: list,
         stage: str = "", compare_file: str = "") -> tuple[str, str]:
    """`(merge | hold | wait, reason)` for a pull request the merge gate decided to merge.
    `comments` are the ones the gate read. They only spare a label that is off a read: when
    Linear cannot say, the pull request is asked again. `stage` is the project's mark, read
    here when it is empty, and `compare_file` GitHub's compare record: both count only when
    Linear cannot say."""
    labeled, unread = [], {}
    try:
        for one in cards_of(card, view_file):
            try:
                if read_label(one):
                    labeled.append(one)
            except Unreadable as e:
                unread[one] = str(e)
        if not labeled and not unread:
            if last_seen(comments):
                remember(repo, number, False)
            return "merge", f"no card it brings along carries {LABEL}"
        if not labeled and not last_seen(read_comments(repo, number)):
            stop = deletes(compare_file)
            if not stop and not stage:  # an approved one: the merge step hasn't asked yet
                import release_stage

                stage = release_stage.read_repo(repo).stage
            if not stop and stage != "prelaunch":
                stop = "this project isn't marked prelaunch"
            if stop:
                return "wait", (f"{'; '.join(unread.values())}, and {stop}, so it waits until "
                                "the card can be read (DRE-11687)")
            mark_unread(repo, number)
            for one, why in unread.items():
                goes_on(one, number, why)
            return "merge", f"{'; '.join(unread.values())}, and it was not last seen with {LABEL}"
        pull = read_pull(repo, number)
        if pull.checked and pull.checked_since(read_comments(repo, number)):
            return "merge", "a person marked it ready for review"
    except Unreadable as e:
        return "wait", (f"{'; '.join((*unread.values(), str(e)))}, so whether a person "
                        "must check this pull request first is unknown (DRE-11687)")
    if not labeled:
        return "wait", (f"{'; '.join(unread.values())}. It was last seen with {LABEL}, and no "
                        "person has checked this pull request (DRE-11687)")
    remember(repo, number, True)
    return "hold", (
        f"{' and '.join(labeled)} carries the {LABEL} label and no person has checked this pull "
        f"request{' since: it was marked ready before the label was seen' * pull.checked}: "
        "make it a draft and mark it ready for review once it has been checked, "
        "or have a person take the label off the card (DRE-11687)")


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


def _given(path: str) -> list:
    """The comments the merge gate keeps in a file, in pages or flat. None, when that is
    not what the file holds."""
    try:
        with open(path, encoding="utf-8") as fh:
            rows = json.load(fh)
        return [r for r in _flat(rows) if isinstance(r, dict)]
    except (OSError, ValueError, TypeError):
        return []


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
            p.add_argument("--view-file", required=True)
            p.add_argument("--comments-file", required=True)
            p.add_argument("--stage", required=True)
            p.add_argument("--compare-file", required=True)
        else:
            p.add_argument("--seen-at-start", default="")
    args = parser.parse_args(argv)
    if args.command == "prompt":
        print(f"prompt={prompt(args.card)}")
        return 0
    if args.command == "after-build":
        return after_build(args.card, args.repo, args.seen_at_start == "true")
    answer, reason = gate(args.card, args.view_file, args.repo, args.pr, _given(args.comments_file),
                          args.stage, args.compare_file)
    print(f"answer={answer}\nreason={' '.join(reason.split())}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
