#!/usr/bin/env python3
"""After a merge, retarget the pull requests based on the merged branch, then
delete the branch (DRE-10780).

Why. The merge gate merged with `gh pr merge … --delete-branch`, which
deletes the merged branch at once, even while another open pull request has
it as its base. Deleting a branch through the API does not retarget the pull
requests based on it: GitHub closes them (`base_ref_deleted`), and a closed
pull request cannot be reopened while its base is gone. On 2026-12-14
DeltaSolv #331 merged at 4:42:56 PM PT, its branch was deleted two seconds
later while it was still #348's base, and GitHub closed #348 unmerged,
stranding its review, its fix commits and its card.

What. scripts/evaluate_and_merge.sh merges with no `--delete-branch` and runs
this script as the qa-bot, as the last step of `merged()`. It:

  1. Lists every open pull request whose base is the merged branch, every
     page. The listing is read up to three times, a few seconds apart.
  2. Retargets each onto the merged pull request's own base (one PATCH).
  3. Confirms each retarget by reading the pull request again until GitHub
     shows the new base: at most three reads, a few seconds apart.
  4. Deletes the branch only once every retarget is confirmed. With no
     dependent pull request it deletes straight away, so the ordinary merge
     behaves as it did.

If any listing, retarget or confirmation fails, the branch stays: a kept
branch closes no pull request. A branch already gone at the delete (a repo
whose `delete_branch_on_merge` deleted it at the merge; GitHub answers 404 or
422) counts as done.

Where a failed retarget is said. Never on the merged pull request, whose card
is Done and which no lane reads. The dependent is the one left waiting: it
stays based on the kept branch, the gate holds it under condition B, and the
review lane's `reconcile.stacked_base_hold` spends nothing on it, so the word
has to reach whoever owns it. For each dependent whose retarget or
confirmation failed:

  * one line on the dependent, through gate_note.py, so it posts once:
    `Merge gate: kept <branch> — #<n> could not be retargeted to <base>: <answer>`.
    Its marker is the line up to the base (`kept_marker`): gate_note anchors
    a marker on a word boundary, and GitHub's answer usually ends in `)`.
    It does not open with `Merge gate: declined`, so the review lane's read
    of the gate's hold note (`reconcile.gate_hold_note_line`) is unchanged;
  * one comment on the card its head branch names (the first `DRE-<n>`, read
    as evaluate_and_merge.sh reads CARD), through `linear_ops.py comment`,
    opening with `⛓️ retarget-failed: #<n> <branch>`. The card's comments
    are counted for that marker first, so a re-run posts nothing new; a count
    that cannot be read posts anyway and says why, because a duplicate costs
    less than a lost one. A head branch naming no card gets the line only.

No sweep retries a refused retarget: the refusal is GitHub's answer to that
write, and the same write later gets the same answer. The comment puts it in
front of the person who can change the base. A listing that failed three
times knows no dependent, so nothing can be posted on one: the branch stays
and the log line names the failed read.

Every run prints ONE line naming the branch, how many open pull requests were
based on it, and what it did. It is plain log text; no proof reads it. The
script never fails the step: the merge has already happened, so every
outcome exits 0.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 — fixed-arg calls to gh and linear_ops.py only
import sys
import time
from pathlib import Path
from collections.abc import Callable
from urllib.parse import quote

import gate_note
import merge_gate

#: The most reads of the listing, and of each retarget's confirmation.
READS = 3
#: The pause between two reads, in production. The gate passes its own.
DEFAULT_WAIT_SECONDS = 5.0
#: How much of GitHub's answer a note quotes.
ANSWER_LIMIT = 300
#: The card comment's opener; `retarget_failed_marker` adds the pull request
#: and the branch.
RETARGET_FAILED = "⛓️ retarget-failed:"

_CARD_RE = re.compile(r"DRE-[0-9]+", re.IGNORECASE)
_GONE_RE = re.compile(r"\(HTTP (?:404|422)\)")

#: argv for gh (and its stdin) -> (exit code, stdout, stderr).
GhRunner = Callable[..., "tuple[int, str, str]"]
#: argv for linear_ops.py -> (exit code, stdout, stderr).
LinearRunner = Callable[[list], "tuple[int, str, str]"]


def gh_cli(args: list, stdin: str | None = None) -> tuple[int, str, str]:
    # B603/B607: fixed-arg gh call, shell=False; "gh" resolves via PATH.
    p = subprocess.run(  # nosec B603 B607
        ["gh", *args], capture_output=True, text=True, check=False, input=stdin)
    return p.returncode, p.stdout, p.stderr


def linear_cli(path: Path) -> LinearRunner:
    def run(args: list) -> tuple[int, str, str]:
        p = subprocess.run(  # nosec B603 — our own script, fixed argv
            [sys.executable, str(path), *args],
            capture_output=True, text=True, check=False)
        return p.returncode, p.stdout, p.stderr
    return run


def one_line(text: str) -> str:
    """GitHub's answer as one line a note can quote: whitespace collapsed,
    verdict markers taken out, at most ANSWER_LIMIT characters."""
    said = " ".join(merge_gate.without_verdict_markers(text or "").split())
    said = said or "no answer"
    return said if len(said) <= ANSWER_LIMIT else said[:ANSWER_LIMIT - 1] + "…"


def card_of(head_ref: str) -> str | None:
    """The card a head branch names: its first `DRE-<n>`, upper-cased."""
    found = _CARD_RE.search(head_ref or "")
    return found.group(0).upper() if found else None


def kept_marker(branch: str, dependent: int, base: str) -> str:
    """The line's opening, up to the base: its gate_note marker. The whole
    line cannot be one, because gate_note anchors a marker on a word
    boundary and GitHub's answer usually ends `(HTTP 422)`. So the line
    posts once per dependent, branch and base, whatever the answer says."""
    return (f"Merge gate: kept {branch} — #{dependent} could not be "
            f"retargeted to {base}")


def kept_line(branch: str, dependent: int, base: str, answer: str) -> str:
    """The one line on the dependent pull request."""
    return f"{kept_marker(branch, dependent, base)}: {answer}"


def retarget_failed_marker(dependent: int, branch: str) -> str:
    """The card comment's opener, and the key its count reads."""
    return f"{RETARGET_FAILED} #{dependent} {branch}"


def card_comment(dependent: int, branch: str, base: str, merged_pr: int,
                 answer: str, repo: str) -> str:
    """The comment on the dependent's card. Its first line is the marker."""
    return (
        f"{retarget_failed_marker(dependent, branch)}\n\n"
        f"#{dependent} in {repo} is still based on `{branch}`, whose pull "
        f"request #{merged_pr} merged. The merge gate tried to retarget it to "
        f"`{base}`, and GitHub answered: {answer}\n\n"
        f"The gate kept `{branch}`, so #{dependent} stays open, and it holds "
        f"#{dependent} until its base changes. What clears it: change "
        f"#{dependent}'s base to `{base}` on GitHub. Once its base moves, the "
        f"review lane re-triggers the merge gate as it does for any "
        f"retargeted stack, and `{branch}` can then be deleted."
    )


class _Comments(gate_note.GateComments):
    """gate_note's comments record for one pull request, through the
    injected gh runner."""

    def __init__(self, repo: str, pr: int, gh: GhRunner):
        super().__init__(repo, pr)
        self._run = gh

    def _gh(self, *args: str, stdin: str | None = None) -> str:
        code, out, err = self._run(list(args), stdin)
        if code != 0:
            raise gate_note.GateNoteError(
                f"gh {' '.join(args)} failed rc={code}: {err.strip()[:400]}")
        return out


class Cleanup:
    def __init__(self, *, repo, merged_pr, branch, base, author, gh, linear,
                 sleep, wait_seconds):
        self.repo, self.merged_pr = repo, int(merged_pr)
        self.branch, self.base, self.author = branch, base, author
        self.gh, self.linear = gh, linear
        self.sleep, self.wait = sleep, wait_seconds
        self.said: list[str] = []

    # -- GitHub ------------------------------------------------------------
    def dependents(self) -> tuple[list | None, str]:
        """[(number, head ref)] of every open pull request based on the
        branch, or (None, why) after READS failed reads."""
        path = (f"repos/{self.repo}/pulls?state=open"
                f"&base={quote(self.branch, safe='')}&per_page=100")
        why = ""
        for attempt in range(READS):
            if attempt:
                self.sleep(self.wait)
            code, out, err = self.gh(["api", "--paginate", "--slurp", path])
            if code != 0:
                why = one_line(err or out)
                continue
            try:
                pages = json.loads(out)
                if not isinstance(pages, list) or not all(isinstance(p, list) for p in pages):
                    raise ValueError("not a list of pages")
                found = [(int(pr["number"]), str((pr.get("head") or {}).get("ref") or ""))
                         for page in pages for pr in page]
            except (ValueError, TypeError, KeyError, AttributeError) as e:
                why = f"the answer was not a listing of pull requests ({e})"
                continue
            return found, ""
        return None, why

    def retarget(self, number: int) -> str | None:
        """None once GitHub shows the new base; otherwise GitHub's answer."""
        code, out, err = self.gh([
            "api", "--method", "PATCH", f"repos/{self.repo}/pulls/{number}",
            "-f", f"base={self.base}"])
        if code != 0:
            return one_line(err or out)
        seen, why = None, ""
        for attempt in range(READS):
            if attempt:
                self.sleep(self.wait)
            code, out, err = self.gh([
                "api", f"repos/{self.repo}/pulls/{number}", "--jq", ".base.ref"])
            if code != 0:
                why = one_line(err or out)
                continue
            seen = out.strip()
            if seen == self.base:
                return None
        if seen is not None:
            return one_line(f"GitHub accepted the change, but {READS} reads "
                            f"still showed the base as {seen or 'nothing'}")
        return one_line(f"GitHub accepted the change, but {READS} reads to "
                        f"confirm it failed: {why}")

    def delete(self) -> str:
        code, out, err = self.gh([
            "api", "--method", "DELETE",
            f"repos/{self.repo}/git/refs/heads/{quote(self.branch, safe='/')}"])
        if code == 0:
            return "deleted the branch"
        answer = one_line(err or out)
        if _GONE_RE.search(err or out or ""):
            return f"the branch was already gone ({answer})"
        return f"the delete failed ({answer}), so the branch stays"

    # -- the notes ---------------------------------------------------------
    def note_pull_request(self, number: int, answer: str) -> str:
        try:
            result = gate_note.post_once(
                _Comments(self.repo, number, self.gh),
                kept_marker(self.branch, number, self.base),
                kept_line(self.branch, number, self.base, answer), self.author,
                log=self.said.append)
            return f"the line on #{number}: {result['action']}"
        except (gate_note.GateNoteError, ValueError, KeyError) as e:
            return f"the line on #{number} did not post ({one_line(str(e))})"

    def note_card(self, card: str, number: int, answer: str) -> str:
        marker = retarget_failed_marker(number, self.branch)
        code, out, err = self.linear(["count-comments", card, marker])
        count = out.strip()
        prefix = ""
        if code == 0 and count.isdigit():
            if int(count) > 0:
                return f"{card} already carries it"
        else:
            prefix = (f"{card}'s comments could not be counted "
                      f"({one_line(err or out or f'exit {code}')}), so it posts anyway; ")
        code, out, err = self.linear([
            "comment", card,
            card_comment(number, self.branch, self.base, self.merged_pr, answer,
                         self.repo)])
        if code != 0:
            return (prefix + f"the comment on {card} did not post "
                    f"({one_line(err or out or f'exit {code}')})")
        return prefix + f"commented on {card}"

    # -- the run -----------------------------------------------------------
    def run(self) -> str:
        head = f"branch cleanup: {self.branch} (#{self.merged_pr} merged into {self.base})"
        found, why = self.dependents()
        if found is None:
            return (f"{head} — the open pull requests based on it could not be "
                    f"listed after {READS} reads ({why}); kept the branch, and "
                    f"no pull request was noted")
        plural = "" if len(found) == 1 else "s"
        parts = [f"{head} — {len(found)} open pull request{plural} based on it"]
        confirmed, failed = [], []
        for number, ref in found:
            answer = self.retarget(number)
            if answer is None:
                confirmed.append(number)
            else:
                failed.append((number, ref, answer))
        if confirmed:
            parts.append("retargeted " + ", ".join(f"#{n}" for n in confirmed)
                         + f" to {self.base}")
        for number, ref, answer in failed:
            said = [f"#{number} could not be retargeted to {self.base}: {answer}",
                    self.note_pull_request(number, answer)]
            card = card_of(ref)
            said.append(self.note_card(card, number, answer) if card else
                        f"its head branch {ref or '(unread)'} names no card, "
                        f"so only the pull request was noted")
            parts.append(" — ".join(said))
        if failed:
            parts.append("kept the branch")
        else:
            parts.append(self.delete())
        if self.said:
            parts.append(" / ".join(one_line(s) for s in self.said))
        return "; ".join(parts)


def run(*, repo, merged_pr, branch, base, author, gh: GhRunner = gh_cli,
        linear: LinearRunner | None = None, sleep=time.sleep,
        wait_seconds: float = DEFAULT_WAIT_SECONDS, log=print) -> str:
    """Retarget, confirm, then delete; log and return the one line."""
    if linear is None:
        linear = linear_cli(Path(__file__).parent / "linear_ops.py")
    line = Cleanup(repo=repo, merged_pr=merged_pr, branch=branch, base=base,
                   author=author, gh=gh, linear=linear, sleep=sleep,
                   wait_seconds=wait_seconds).run()
    log(line)
    return line


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--repo", required=True, help="owner/name")
    p.add_argument("--pr", required=True, type=int,
                   help="the pull request that merged")
    p.add_argument("--branch", required=True, help="its head branch, merged")
    p.add_argument("--base", required=True,
                   help="its base: where every dependent is retargeted")
    p.add_argument("--author", required=True,
                   help="the gate's own login, which the line is scoped to")
    p.add_argument("--wait-seconds", type=float, default=DEFAULT_WAIT_SECONDS,
                   help="the pause between two reads")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        run(repo=args.repo, merged_pr=args.pr, branch=args.branch,
            base=args.base, author=args.author, wait_seconds=args.wait_seconds)
    except Exception as e:  # noqa: BLE001 — the merge has landed; never fail it
        print(f"branch cleanup: {args.branch} — stopped on {type(e).__name__}: "
              f"{one_line(str(e))}; the branch stays")
    return 0


if __name__ == "__main__":
    sys.exit(main())
