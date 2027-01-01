#!/usr/bin/env python3
"""A private fix: which pull request is one, and what the pipeline may say about it (DRE-13620).

A private fix says on GitHub only "Security fix, details in chat". Its tester
and its reviewer still read everything, and the merge gate still decides on
their verdicts, but their comments, their copies on the card and the medic's
words name what they found. So on a private fix each of them says the verdict,
one fixed sentence and a link to the run, and nothing else. What the check found goes on
the card (DRE-13906, `tell_card`), where no run of ours reads it back.

THIS FILE IS THE ONE PLACE THAT HOLDS THE RULE. Everything else asks it:

  * `qa-review.yml` and `verify.yml` settle the question once, early
    (`settle`), and hand the answer to every step after it as PRIVATE_CASE;
  * `post_verdict.sh` and the tester's posting step ask once more just before
    they post, put what was found on the card, then `shorten` the comment. When the
    card doesn't take it, no verdict is posted and the check goes red (`unwritten`),
    and the merge step merges nothing until a newer verdict (`told`). When the card or
    the pull request can't be read, there is no verdict either. A status the
    pipeline wrote itself ("could not run") holds no findings and stays whole,
    because the sweep reads the cause off it;
  * `check_critic_result.py` and `verdict_evidence.py` keep the review's own
    words out of the job log (`log_words`), and `execution_result.py` and
    `death_receipt.py` its last message (`last_words_may_stand`);
  * `review_follow_up.py` files one card for a person after a merge, with fixed
    words, `agent-fix.yml` doesn't start, and the sweep sends no fixer. While the
    pull request is open, the sweep keeps one open card for it, and a note on the
    pull request names each version;
  * the sweep starts a review without a verdict again, once per commit, as it does
    after any crash. A red verdict from before that rule which couldn't read the card
    or the pull request is asked for once too (`unread`, `reread_note`);
  * `medic.yml` puts fixed words in place of the diagnosis (`quiet-medic`).

docs/private-fixes.md says what the person who opens one does.

WHICH PULL REQUEST. The card's label `private-fix` counts (DRE-13906), and so do
the words. They count in the title, in the text, or on the card,
in any capitals and with any punctuation between them: somebody who forgets
them in one place has usually written them in another. When one of the three
can't be read, the answer is "can't tell", and that is treated like a private
fix, never like an ordinary one. The sentence then says which of the two it is.
A card that doesn't exist is asked for once, and the sentence says so.
A pull request whose branch names no card is judged by its own words.

An ordinary pull request keeps its comments word for word, with one exception.
Only `shorten` may write the mark that says a comment was shortened (`mark_of`).
So when an ordinary comment already holds one in the mark's place, `shorten` puts
it in backticks, and nobody reads the pull request as one no agent may work on.

Nothing here prints a word it read from a pull request, a card or a verdict.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed-arg calls to the gh CLI only
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import private_finding  # noqa: E402

ORDINARY = "no"
PRIVATE = "private"
CARD_UNREAD = "card-unread"
PULL_UNREAD = "pull-unread"
CARD_MISSING = "card-missing"
RUN_UNNAMED = "run-unnamed"
#: Of a comment, never of a pull request: the card didn't take what was found.
CARD_UNWRITTEN = "card-unwritten"
#: The card's label that says it is a private fix.
LABEL = "private-fix"
#: The most characters of a finding in one comment, well under what Linear takes.
CARD_PART = 30_000
CASES = (ORDINARY, PRIVATE, CARD_UNREAD, PULL_UNREAD, CARD_MISSING, RUN_UNNAMED)

#: What `read_card` answers when Linear says there is no such card. It is an
#: answer, so nobody asks again.
NO_SUCH_CARD = {"missing": True}

#: The checks that always belong to a pull request, by workflow name.
PULL_CHECKS = ("qa review", "verify", "agent fix")

#: The variable that carries the settled answer to the steps after it.
CASE_ENV = "PRIVATE_CASE"

#: The pauses between the tries of one read: about two minutes in all.
WAITS = (10, 20, 30, 60)

_WORDS = re.compile(r"security[\W_]+fix[\W_]+details[\W_]+in[\W_]+chat", re.I)
_CARD = re.compile(r"DRE-[0-9]+", re.I)

_PASSED = "Private fix. What the check found is on the card."
_NOT_PASSED = "Private fix. The check didn't pass. The reason is on the card. {run}"
_NO_VERDICT = ("Private fix. The check didn't finish, so there is no verdict. The reason is "
               "on the card. Run the review again. {run}")
_UNWRITTEN = ("Private fix. What the check found couldn't be written on the card, so there is "
              "no verdict. Run the check again. {run}")
#: The hidden line under a shortened comment's first line. Every reader goes by it
#: and never by the sentence, which any review may quote (`mark_of`).
_MARK = "<!-- private-fix-comment: {case} -->"
_MARKED = re.compile(r"<!-- private-fix-comment: ([a-z-]+) -->")
_UNREAD = {
    CARD_UNREAD: "The card couldn't be read, so the findings aren't shown here.",
    PULL_UNREAD: "The pull request couldn't be read, so the findings aren't shown here.",
}
_UNREAD_REST = " Run the review again once it can be read. {run}"
_MISSING = "The card this branch names doesn't exist, so the findings aren't shown here."
_MISSING_REST = " Open the pull request again from a branch that names the right card. {run}"
#: The sweep's note for the one new review; with the full commit it is the count.
REREAD_TAG = "review-asked-again-unread"
REREADS = 1
#: How long the sweep waits for that review before it asks a person.
REREAD_HOURS = 2
#: The sweep's note for the card a person gets; with the verdict's commit it is the count.
PERSON_TAG = "private-fix-for-a-person"
_NOT_SHOWN = "not shown here"
_LOG_LINE = "the review's own words are left out of this log"


# --- which pull request is private --------------------------------------------------


def says_so(text: str | None) -> bool:
    return bool(_WORDS.search(text or ""))


def card_in(branch: str | None) -> str:
    """The card a head branch names, or "" for none."""
    m = _CARD.search(branch or "")
    return m.group(0).upper() if m else ""


def untitled(workflow: str | None) -> str:
    """A workflow's name without the number of a titled run: GitHub gives the
    name of a run titled "Agent Fix #12" as that title."""
    return re.sub(r" #[1-9][0-9]*\Z", "", (workflow or "").strip())


def pull_in(title: str | None, workflow: str) -> str:
    """The pull request a check's run is titled for, or "" for none. The calling
    file sets it, as in "Agent Fix #12". Any other title is somebody's own words."""
    name = untitled(workflow)
    if name.lower() not in PULL_CHECKS:
        return ""
    m = re.fullmatch(re.escape(name) + r" #([1-9][0-9]*)", title or "")
    return m.group(1) if m else ""


def _card_case(card: dict | None) -> str:
    if card is NO_SUCH_CARD:
        return CARD_MISSING
    if not isinstance(card, dict) or "title" not in card or "description" not in card:
        return CARD_UNREAD
    if LABEL in (card.get("labels") or []):
        return PRIVATE
    words = f"{card['title'] or ''}\n\n{card['description'] or ''}"
    return PRIVATE if says_so(words) else ORDINARY


def decide(pull: dict | None, *, card: str, read_card: Callable[[], dict | None]) -> str:
    """`pull` holds the title and the text, and `card` is the card's number, ""
    for none. The card is read only when the pull request's words don't settle it."""
    if not isinstance(pull, dict) or not pull.get("title") or pull.get("body") is None:
        return PULL_UNREAD
    if says_so(pull["title"]) or says_so(pull["body"]):
        return PRIVATE
    return _card_case(read_card()) if card else ORDINARY


def read_patiently(read: Callable[[], Any], *, wait: Callable[[float], None] = time.sleep) -> Any:
    """What `read` answers, asked again over about two minutes while it raises or
    answers None. A short outage must not cost an ordinary pull request its findings."""
    for pause in (*WAITS, None):
        found = _or_none(read)
        if found is not None or pause is None:
            return found
        wait(pause)
    return None  # pragma: no cover - the loop returns


def _or_none(read: Callable[[], Any]) -> Any:
    try:
        return read()
    except Exception as e:  # noqa: BLE001 - whatever failed, the answer is "can't tell"
        # The kind only: an error's own text can quote what was asked for.
        print(f"private-fix: a read failed ({type(e).__name__})", file=sys.stderr)
        return None


# --- the reads ----------------------------------------------------------------------


def _gh_json(path: str) -> Any:
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True,  # nosec B603 B607
                          timeout=60, check=True)
    return json.loads(done.stdout)


def _facts(pull: Any) -> dict:
    """The title, the text and the branch. GitHub writes null for a pull request
    without a text, which is an answer and not a failed read."""
    if not isinstance(pull, dict) or "title" not in pull or "body" not in pull:
        raise ValueError("not a pull request")
    return {"title": pull["title"], "body": pull["body"] or "",
            "branch": (pull.get("head") or {}).get("ref") or ""}


def read_pull(repo: str, pr: str) -> dict:
    return _facts(_gh_json(f"repos/{repo}/pulls/{int(pr)}"))


def read_change(repo: str, pr: str) -> tuple[str, str]:
    """The pull request's branch and its diff, which is as public as the comment."""
    diff = subprocess.run(["gh", "api", f"repos/{repo}/pulls/{int(pr)}", "-H",  # nosec B603 B607
                           "Accept: application/vnd.github.diff"], capture_output=True,
                          text=True, errors="replace", timeout=60, check=True).stdout
    return read_pull(repo, pr)["branch"], diff


def read_pulls_of_branch(repo: str, branch: str) -> list[dict]:
    owner = repo.split("/")[0]
    return [_facts(p) for p in _gh_json(
        f"repos/{repo}/pulls?state=all&per_page=100&head={owner}:"
        f"{urllib.parse.quote(branch, safe='')}")]


def read_pulls_of_commit(repo: str, sha: str) -> list[dict]:
    return [_facts(p) for p in _gh_json(f"repos/{repo}/commits/{sha}/pulls")]


def read_commit(repo: str, sha: str) -> str:
    return _gh_json(f"repos/{repo}/commits/{sha}")["commit"]["message"]


def read_card(card: str) -> dict | None:
    """The card's title and text: the read door first where it is on, and never
    Linear during a hold (`card_snapshot.take`). `NO_SUCH_CARD` when there is none."""
    import card_snapshot

    return card_snapshot.take(card, absent=NO_SUCH_CARD)


def case_of(repo: str, pr: str, card: str = "", *, snapshot: str = "",
            patient: bool = False) -> str:
    """The answer for one pull request, read now. Without `card` it is the one
    the head branch names."""
    ask = read_patiently if patient else _or_none
    pull = ask(lambda: read_pull(repo, pr))
    card = card or card_in((pull or {}).get("branch"))
    taken = _snapshot(snapshot) if card and snapshot else None
    return decide(pull, card=card,
                  read_card=lambda: taken if taken is not None else ask(lambda: read_card(card)))


def case_of_record(record: dict) -> str:
    """The same for a pull request the caller has read with `gh pr view`."""
    return decide(record, card=card_in(record.get("headRefName")),
                  read_card=lambda: _or_none(lambda: read_card(card_in(record.get("headRefName")))))


def _snapshot(path: str) -> dict | None:
    """The card as this run has already read it, when it holds the title."""
    import card_snapshot

    taken = card_snapshot.load(path)
    return taken if taken is not None and "title" in taken else None


def once_more(settled: str, repo: str, pr: str, card: str, *, patient: bool = True) -> str:
    """The answer just before a comment is posted, which can be an hour after it
    was settled. What was added in the meantime counts, and an outage that is over
    gives an ordinary pull request its findings. What can't be read by then, after
    about two minutes of tries, is "can't tell", whatever the answer was before."""
    if settled == PRIVATE:
        return PRIVATE
    return case_of(repo, pr, card, patient=patient)


def decide_run(repo: str, *, event: str, branch: str, default: str, sha: str, card: str,
               words: str = "", workflow: str = "", title: str = "") -> str:
    """The same question about a failed run, for the medic: the run's own pull
    request, or after a merge the one its commit came from, and every card named.

    `words` is the run's log and the diagnosis. They count only for a run that
    belongs to no pull request and no card, such as one a comment started. A
    test run's log can quote the words without being about a private fix.

    A check of a pull request (`PULL_CHECKS`) that was started by hand or by a
    comment stands on no branch of its own. The run's `title` says which pull
    request it is for (`pull_in`). Without one the answer is "can't tell"."""
    pulls: list[dict] | None = []
    if branch and branch != default:
        pulls = read_patiently(lambda: read_pulls_of_branch(repo, branch))
    elif event == "push":
        pulls = read_patiently(lambda: read_pulls_of_commit(repo, sha))
        message = read_patiently(lambda: read_commit(repo, sha))
        if says_so(message):
            return PRIVATE
        if message is None:
            pulls = None
    if pulls == [] and event != "push" and (number := pull_in(title, workflow)):
        named = read_patiently(lambda: read_pull(repo, number))
        pulls = None if named is None else [named]
    if pulls is None:
        return PULL_UNREAD
    cards = {c for c in (card.upper(), card_in(branch), *(card_in(p["branch"]) for p in pulls)) if c}
    if any(says_so(p["title"]) or says_so(p["body"]) for p in pulls):
        return PRIVATE
    if not cards and not pulls and event != "push" and says_so(words):
        return PRIVATE
    if not pulls and event.startswith("pull_request"):
        return PULL_UNREAD
    if not pulls and event != "push" and untitled(workflow).lower() in PULL_CHECKS:
        return RUN_UNNAMED
    cases = {_card_case(read_patiently(lambda c=c: read_card(c))) for c in sorted(cards)}
    return next((c for c in (PRIVATE, CARD_UNREAD, CARD_MISSING) if c in cases), ORDINARY)


# --- what is left of a comment --------------------------------------------------------


#: Who writes a comment: its badge, its name, its verdicts, and what a line
#: without a verdict says it is not.
_KINDS = {
    "critic": ("🔎", "QA Critic", ("APPROVE", "REQUEST_CHANGES"), "code"),
    "tester": ("🧪", "QA Verifier", ("PASS", "FAIL", "SKIP"), "feature"),
}
_PASSES = ("APPROVE", "PASS", "SKIP")
_UNREADABLE_LINE = ("left a first line that isn't shown here — re-review needed, "
                    "this is NOT a {what} rejection.")
_CONTENT = re.compile(r" content:([0-9a-f]{64})$")


def _first_line(line: str, by: str, case: str) -> tuple[str, str]:
    """The first line as it may stand, and its verdict ("" for none). A verdict's
    line is put together again from the parts the readers use, because it began
    as the first line of a file the reviewer wrote. A line nobody can read gets
    the badge of `by`, the check that posts it."""
    import held_verdict
    import merge_gate
    import verdict_cause

    if line.startswith(held_verdict.HOLD_OPENING):  # the evidence gate's own line
        return (f"{held_verdict.HOLD_OPENING} — re-review needed, "
                "this is not a code rejection."), ""
    for badge, name, words, _ in _KINDS.values():
        if not merge_gate.opens_with_marker(line, name):
            continue
        verdict = merge_gate.verdict_token(line, name)
        if verdict in words:
            cause = verdict_cause.verdict_cause(line)
            sha = merge_gate.verdict_sha(line)
            content = _CONTENT.search(line)
            # The merge step goes on after `serious:no` alone (DRE-13702), so the word
            # stays only for PRIVATE, the one case that puts the finding on a card.
            small = case == PRIVATE and verdict_cause.verdict_serious(line) == "no"
            return "".join((
                f"{badge} {name} — VERDICT: {verdict}",
                f" {verdict_cause.CAUSE_PREFIX}{cause}" if cause else "",
                f" {verdict_cause.SERIOUS_PREFIX}no" if small else "",
                f" @{sha}" if sha else "",
                f" content:{content.group(1)}" if content else "")), verdict
    badge, name, _, what = _KINDS[by]
    return f"{badge} {name} {_UNREADABLE_LINE.format(what=what)}", ""


def _hold_line(body: str) -> list[str]:
    """The evidence gate's hold line, which the sweep reads off the last line only."""
    import held_verdict

    last = body.rstrip().splitlines()[-1:]
    return last if last and held_verdict.is_footer(last[0]) else []


def sentence(case: str, verdict: str, run: str) -> str:
    if case in _UNREAD:
        said = _UNREAD[case] + _UNREAD_REST
    elif case == CARD_MISSING:
        said = _MISSING + _MISSING_REST
    elif verdict in _PASSES:
        said = _PASSED
    else:
        said = _NOT_PASSED if verdict else _NO_VERDICT
    return said.format(run=run).rstrip()


def _records(body: str, read_change: Callable[[], tuple[str, str]] | None) -> list[str]:
    """The two lines of an approval that something else reads: an accepted proof
    row (the merge gate, on a proof record's branch) and a provisional part (the
    weekly list). Each is put together again from its quotes, and stays only when
    the pull request's own change adds what it quotes. A change that can't be
    read raises, because dropping the line would lose the record without a word."""
    if not re.search(r"proof-row-accepted:|part-provisional:", body):
        return []  # almost every approval: nothing to import, nothing to read
    import parts_review
    import proof_record

    rows, parts = proof_record.acceptances(body), parts_review.provisional_records(body)
    if not (rows or parts) or read_change is None:
        return []
    found = read_patiently(read_change)
    if found is None:
        raise RuntimeError("the pull request's change couldn't be read")
    branch, change = found
    if not proof_record.proof_record_branch(branch):
        rows = []
    lines = change.splitlines()
    added = " ".join(line[1:] for line in lines if line.startswith("+") and not line.startswith("+++ "))
    flat = proof_record._folded(added)
    names = set(re.findall(r"[A-Za-z0-9_$]+", added))
    paths = {line[len("+++ b/"):].strip() for line in lines if line.startswith("+++ b/")}

    def stands(quote: str) -> bool:
        words = proof_record._folded(quote).removesuffix("…").strip()
        return bool(words) and words in flat

    return [f"{proof_record.ACCEPTANCE_MARK} “{criterion}” — seen: “{seen}” — "
            f"differs: {_NOT_SHOWN} — reason: {_NOT_SHOWN}"
            for criterion, seen in rows if stands(criterion) and stands(seen)
            ] + [f"{parts_review.PROVISIONAL_MARK} `{p.name}` at `{p.path}` — reasoning: {_NOT_SHOWN}"
                 for p in parts if p.path in paths and p.name in names
                 and re.fullmatch(r"[A-Z][A-Za-z0-9]*", p.name)]


def shorten(body: str, case: str, run: str,
            read_change: Callable[[], tuple[str, str]] | None = None, *, by: str = "critic") -> str:
    """The comment a private fix gets in place of `body`, which `by` wrote. `read_change`
    answers the pull request's branch and diff, and is asked only when an approval
    holds a line of `_records`."""
    import merge_gate

    first, verdict = _first_line(body.splitlines()[0] if body.strip() else "", by, case)
    kept = _records(body, read_change) if verdict == "APPROVE" else []
    if verdict and merge_gate.read_every_file(body):
        kept.append(merge_gate.READ_EVERY_FILE)  # the merge step waits for this fixed line
    return "\n\n".join([first, _MARK.format(case=case), sentence(case, verdict, run),
                        *kept, *_hold_line(body)]) + "\n"


def mark_of(body: str | None) -> str:
    """The case a comment was shortened for, "" for a comment that wasn't. The mark
    counts on its own line in its own place alone, so quoting it changes nothing.
    Whose comment it is, the caller settles: the sweep and the follow-up read the
    reviewing robot's alone."""
    lines = (body or "").splitlines()
    found = _MARKED.fullmatch(lines[2]) if len(lines) > 2 and not lines[1] else None
    return found.group(1) if found and found.group(1) in (*CASES[1:], CARD_UNWRITTEN) else ""


def unread(body: str | None) -> bool:
    """Was this comment shortened because a read failed, one that can work now?"""
    return mark_of(body) in _UNREAD


def findings_withheld(body: str | None) -> bool:
    """Was this comment shortened only because nobody could tell? Then it holds
    nothing a fixer could work from."""
    return mark_of(body) not in ("", PRIVATE)


def is_short(body: str | None) -> bool:
    """Is this a comment `shorten` wrote, for whichever reason?"""
    return bool(mark_of(body))


def tell_card(card: str, found: str) -> bool:
    """Put what the check found on the card. True only when every part of it is there.

    The words go through a file and never through the log: whatever the comment command
    says is kept back, because a refusal can quote what it was given."""
    if not card or not found.strip():
        return False
    pieces = [found[i:i + CARD_PART] for i in range(0, len(found), CARD_PART)]
    here = Path(__file__).resolve().parent
    for n, piece in enumerate(pieces, 1):
        with tempfile.TemporaryDirectory() as held:
            body = Path(held) / "found.md"
            body.write_text(private_finding.note(piece, n, len(pieces)), encoding="utf-8")
            try:
                done = subprocess.run(  # nosec B603 - fixed arguments
                    [sys.executable, str(here / "linear_ops.py"), "comment", card,
                     f"--body-file={body}"], capture_output=True, text=True, timeout=120)
            except (OSError, subprocess.SubprocessError) as e:
                print(f"private-fix: {card} wasn't told ({type(e).__name__})", file=sys.stderr)
                return False
        # A card that takes no more comments ends the command with 0 and no such line.
        if done.returncode or f"commented on {card}" not in done.stdout:
            print(f"private-fix: {card} didn't take what the check found "
                  f"(exit {done.returncode})", file=sys.stderr)
            return False
    print(f"private-fix: what the check found is on {card}", file=sys.stderr)
    return True


def unwritten(by: str, run: str, case: str = CARD_UNWRITTEN) -> str:
    """The comment when what was found can be shown nowhere: no verdict, and why. The
    card didn't take it, or the card or the pull request couldn't be read."""
    badge, name, _, what = _KINDS[by]
    why = _UNREAD[case] + _UNREAD_REST if case in _UNREAD else _UNWRITTEN
    again = "re-review" if by == "critic" else "re-verify"
    if case in (CARD_UNREAD, CARD_UNWRITTEN):
        why = "Waiting for Linear, this isn't a fault in the change. " + why
    return (f"{badge} {name} could not run (infra error) — {again} needed, this is NOT a "
            f"{what} rejection.\n\n{_MARK.format(case=case)}\n\n"
            f"{why.format(run=run).rstrip()}\n")


def told(comments: Any, author: str) -> bool:
    """May this pull request merge, as far as its card goes? No while the newest answer of
    either check, by `author`, is one its card didn't take. A crash is no answer, and neither
    is a check that couldn't read the card. `comments` are GitHub's, as pages or as one list."""
    import merge_gate

    newest: dict[str, str] = {}
    rows = [c for page in comments for c in (page if isinstance(page, list) else [page])]
    for row in rows:
        body = row.get("body") or ""
        if (row.get("user") or {}).get("login") != author:
            continue
        line = body.splitlines()[0] if body.strip() else ""
        for by, (_, name, words, _what) in _KINDS.items():
            if merge_gate.opens_with_marker(line, name) and (
                    merge_gate.verdict_token(line, name) in words
                    or mark_of(body) and not unread(body)):
                newest[by] = body
    return all(mark_of(body) != CARD_UNWRITTEN for body in newest.values())


def reread_note(sha: str) -> str:
    """The sweep's note on the pull request for the one new review."""
    return (f"🔁 {REREAD_TAG} @{sha}: the last review of this commit asked for changes, but "
            "the card or the pull request couldn't be read, so its findings weren't shown. "
            "The reconcile sweep started the review again. It does that once per commit.")


def person_note(sha: str, card: str) -> str:
    """The sweep's note on the pull request for the card a person gets."""
    return (f"📌 {PERSON_TAG} @{sha}: this commit needs a change, and no agent makes it "
            f"from here. {card} asks a person to.")


# --- the job's log ---------------------------------------------------------------------


def settled_case(env: dict | None = None) -> str:
    """The answer the job settled. Not set at all: a caller that settles none, as
    before. Set and empty or unknown: the settling step failed, so "can't tell"."""
    said = (os.environ if env is None else env).get(CASE_ENV)
    if said is None:
        return ORDINARY
    return said if said in CASES else PULL_UNREAD


def log_words(words: str) -> str:
    """`words` for the job's log, or the fixed line on a private fix."""
    return words if settled_case() == ORDINARY else _LOG_LINE


def last_words_may_stand(record: dict | None) -> bool:
    """May a public log or file quote a run's last message? On a private fix only
    when a limit or a refused sign-in ended the run. Then the words are the
    provider's, and the recovery reads them. A run that ended by itself says
    there what it found."""
    if settled_case() == ORDINARY:
        return True
    import death_cause

    return isinstance(record, dict) and record.get("is_error") is True \
        and death_cause.cause(record) is not None


# --- the medic ----------------------------------------------------------------------------


_MEDIC_WHY = {
    CARD_UNREAD: "The card couldn't be read",
    PULL_UNREAD: "The pull request couldn't be read",
    CARD_MISSING: "The card this run names doesn't exist",
    RUN_UNNAMED: "The run doesn't name its pull request",
}


def settle_medic(case: str, run: str, words: Path, files: tuple[Path, Path, Path]) -> None:
    """Put the medic's files back, or fixed words in their place. The step moved
    them into `words` before it asked, so a step that is stopped shows nothing."""
    kept = [(words / f.name, f) for f in files if (words / f.name).is_file()]
    if kept:
        files[0].unlink(missing_ok=True)  # the step's own fixed words
        if case == ORDINARY:
            for was, f in kept:
                shutil.move(was, f)
        else:
            quiet_medic(case, run, report=files[0], question=files[1], choices=files[2])
    shutil.rmtree(words, ignore_errors=True)


def quiet_medic(case: str, run: str, *, report: Path, question: Path, choices: Path) -> None:
    """Fixed words in place of the medic's three files."""
    why = "Private fix." if case == PRIVATE else (
        f"{_MEDIC_WHY.get(case, _MEDIC_WHY[PULL_UNREAD])}, so the diagnosis isn't shown here.")
    said = f"{why} A check failed, and the reason isn't written here."
    do = "Run the same check on your own Mac."
    report.write_text(f"{said} {do}\n\nThe failed run: {run}\n", encoding="utf-8")
    question.write_text(json.dumps({
        "finding": said, "question": "none", "recommendation": do,
        "why": "The reason is not written on the card."}), encoding="utf-8")
    choices.unlink(missing_ok=True)


# --- the command line ----------------------------------------------------------------------


def _say(case: str, output: str = "") -> int:
    print(f"private={case}")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"case={case}\n")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="mode", required=True)

    def mode(name: str, *flags: str, **required: bool) -> argparse.ArgumentParser:
        p = sub.add_parser(name)
        for flag in flags:
            p.add_argument(flag, default="", required=required.get(flag[2:].replace("-", "_"), False))
        return p

    mode("settle", "--repo", "--pr", "--card", "--snapshot", "--github-output", repo=True, pr=True)
    p = mode("shorten", "--repo", "--pr", "--card", "--file", "--run-url",
             repo=True, pr=True, file=True)
    p.add_argument("--settled", default=None)
    p.add_argument("--by", choices=sorted(_KINDS), default="critic", help="whose comment it is")
    p.add_argument("--whole", action="store_true",
                   help="the pipeline wrote this status itself: say the case, keep the text")
    mode("withheld", "--file", file=True)
    mode("told", "--comments-file", "--author", comments_file=True, author=True)
    mode("quiet-medic", "--repo", "--event", "--branch", "--default-branch", "--sha", "--card",
         "--workflow", "--title", "--log", "--run-url", "--words", "--report", "--question", "--choices",
         "--github-output", repo=True, words=True, report=True, question=True, choices=True)
    args = ap.parse_args(argv)

    if args.mode == "settle":
        return _say(case_of(args.repo, args.pr, args.card, snapshot=args.snapshot, patient=True),
                    args.github_output)
    if args.mode == "withheld":
        print("true" if findings_withheld(Path(args.file).read_text(encoding="utf-8")) else "false")
        return 0
    if args.mode == "told":
        comments = json.loads(Path(args.comments_file).read_text(encoding="utf-8"))
        print(f"told={'yes' if told(comments, args.author) else 'no'}")
        return 0
    if args.mode == "shorten":
        settled = settled_case({} if args.settled is None else {CASE_ENV: args.settled})
        case = once_more(settled, args.repo, args.pr, args.card, patient=not args.whole)
        path = Path(args.file)
        if case == ORDINARY:
            said = path.read_bytes().decode("utf-8", errors="surrogateescape")
            if mark_of(said):  # only `shorten` puts a mark there
                was = said.splitlines()[2]
                path.write_bytes(said.replace(was, f"`{was}`", 1).encode("utf-8", errors="surrogateescape"))
        elif not args.whole:
            body = path.read_text(encoding="utf-8", errors="replace")
            short = unwritten(args.by, args.run_url, case) if case in _UNREAD else shorten(
                body, case, args.run_url, lambda: read_change(args.repo, args.pr), by=args.by)
            if case == PRIVATE and not tell_card(args.card, body):
                case, short = CARD_UNWRITTEN, unwritten(args.by, args.run_url)
            path.write_text(short, encoding="utf-8")
        return _say(case)

    kept, files = Path(args.words), (Path(args.report), Path(args.question), Path(args.choices))
    words = "\n".join(f.read_text(encoding="utf-8", errors="replace")
                      for f in (Path(args.log or os.devnull), kept / files[0].name) if f.is_file())
    case = decide_run(args.repo, event=args.event, branch=args.branch,
                      default=args.default_branch, sha=args.sha, card=args.card,
                      words=words, workflow=args.workflow, title=args.title)
    settle_medic(case, args.run_url, kept, files)
    return _say(case, args.github_output)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
