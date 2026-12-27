#!/usr/bin/env python3
"""A private fix: which pull request is one, and what the pipeline may say about it (DRE-13620).

A private fix says on GitHub only "Security fix, details in chat". Its tester
and its reviewer still read everything, and the merge gate still decides on
their verdicts, but their comments, their copies on the card and the medic's
words name what they found. So on a private fix each of them says the verdict,
one fixed sentence and a link to the run, and nothing else. Two lines of an
approval are records another reader needs, and they stay with their reasons taken
out (`_records`): an accepted proof row and a provisional part.

THIS FILE IS THE ONE PLACE THAT HOLDS THE RULE. Everything else asks it:

  * `qa-review.yml` and `verify.yml` settle the question once, early
    (`settle`), and hand the answer to every step after it as PRIVATE_CASE;
  * `post_verdict.sh` and the tester's posting step ask once more just before
    they post, then `shorten` the comment and skip the card's copy. A status the
    pipeline wrote itself ("could not run") holds no findings and stays whole,
    because the sweep reads the cause off it;
  * `check_critic_result.py` and `verdict_evidence.py` keep the review's own
    words out of the job log (`log_words`), and `execution_result.py` and
    `death_receipt.py` its last message (`last_words_may_stand`);
  * `review_follow_up.py` files one card for a person, with fixed words, when a
    private fix is sent back and again when it merges that way, `agent-fix.yml`
    doesn't start, and the sweep sends no fixer;
  * the sweep asks once per commit for a red review that couldn't read the card
    or the pull request (`unread`, `reread_note`);
  * `medic.yml` puts fixed words in place of the diagnosis (`quiet-medic`).

docs/private-fixes.md says what the person who opens one does.

WHICH PULL REQUEST. The words count in the title, in the text, or on the card,
in any capitals and with any punctuation between them: somebody who forgets
them in one place has usually written them in another. When one of the three
can't be read, the answer is "can't tell", and that is treated like a private
fix, never like an ordinary one. The sentence then says which of the two it is.
A card that doesn't exist is asked for once, and the sentence says so.
A pull request whose branch names no card is judged by its own words.

An ordinary pull request changes in nothing: `shorten` doesn't open its file.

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
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ORDINARY = "no"
PRIVATE = "private"
CARD_UNREAD = "card-unread"
PULL_UNREAD = "pull-unread"
CARD_MISSING = "card-missing"
CASES = (ORDINARY, PRIVATE, CARD_UNREAD, PULL_UNREAD, CARD_MISSING)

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

_PASSED = "Private fix. Details are in chat."
_NOT_PASSED = ("Private fix. The check didn't pass. The run is linked here, but it doesn't "
               "show the reason. Run the same check on your own Mac. {run}")
_NO_VERDICT = ("Private fix. The check didn't finish, so there is no verdict. "
               "Run the review again. {run}")
#: One sentence says why nothing is shown.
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
_LOG_LINE = "the review's own words are left out of this log"
#: Ends the sentence of every shortened comment, and doesn't show on GitHub. The
#: readers know a short comment by this mark and its place, never by the sentence:
#: a review of this rule quotes the sentence, and must still get its fixer.
_MARK = "<!-- private-fix-comment: {case} -->"
_MARKED = re.compile(r" <!-- private-fix-comment: ([a-z-]+) -->$")


# --- which pull request is private --------------------------------------------------


def says_so(text: str | None) -> bool:
    return bool(_WORDS.search(text or ""))


def card_in(branch: str | None) -> str:
    """The card a head branch names, or "" for none."""
    m = _CARD.search(branch or "")
    return m.group(0).upper() if m else ""


def _card_case(card: dict | None) -> str:
    if card is NO_SUCH_CARD:
        return CARD_MISSING
    if not isinstance(card, dict) or "title" not in card or "description" not in card:
        return CARD_UNREAD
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


def once_more(settled: str, repo: str, pr: str, card: str) -> str:
    """The answer just before a comment is posted, which can be an hour after it
    was settled. Words added in the meantime count, and an outage that is over
    gives an ordinary pull request its findings. An outage that began in the
    meantime doesn't take them away again.

    It costs at most one GitHub read and one card read per posted verdict, with no
    second try. The card is asked at the read door where that is on, never during a
    Linear hold, and not at all once the pull request's own words settle it. The
    run's snapshot would be cheaper and can be an hour old, and a finding that is
    public once can't be taken back."""
    if settled == PRIVATE:
        return PRIVATE
    now = case_of(repo, pr, card)
    return settled if settled == ORDINARY and now != PRIVATE else now


def decide_run(repo: str, *, event: str, branch: str, default: str, sha: str, card: str,
               words: str = "", workflow: str = "") -> str:
    """The same question about a failed run, for the medic: the run's own pull
    request, or after a merge the one its commit came from, and every card named.

    `words` is the run's log and the diagnosis. They count only for a run that
    belongs to no pull request and no card, such as one a comment started. A
    test run's log can quote the words without being about a private fix.

    A check of a pull request (`PULL_CHECKS`) that was started by hand or by a
    comment doesn't say which one it was. Then the answer is "can't tell"."""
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
    if pulls is None:
        return PULL_UNREAD
    cards = {c for c in (card.upper(), card_in(branch), *(card_in(p["branch"]) for p in pulls)) if c}
    if any(says_so(p["title"]) or says_so(p["body"]) for p in pulls):
        return PRIVATE
    if not cards and not pulls and event != "push" and says_so(words):
        return PRIVATE
    if not pulls and (event.startswith("pull_request") or (
            event != "push" and workflow.strip().lower() in PULL_CHECKS)):
        return PULL_UNREAD
    cases = {_card_case(read_patiently(lambda c=c: read_card(c))) for c in sorted(cards)}
    return next((c for c in (PRIVATE, CARD_UNREAD, CARD_MISSING) if c in cases), ORDINARY)


# --- what is left of a comment --------------------------------------------------------


#: Who writes a comment: the badge, the name, the verdicts and what a neutral
#: line says it is not.
_KINDS = {
    "critic": ("🔎", "QA Critic", ("APPROVE", "REQUEST_CHANGES"), "code"),
    "tester": ("🧪", "QA Verifier", ("PASS", "FAIL", "SKIP"), "feature"),
}
_PASSES = ("APPROVE", "PASS", "SKIP")
_UNREADABLE_LINE = ("left a first line that isn't shown here — re-review needed, "
                    "this is NOT a {what} rejection.")
_CONTENT = re.compile(r" content:([0-9a-f]{64})$")


def _first_line(line: str, by: str) -> tuple[str, str]:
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
    for badge, name, words, _what in _KINDS.values():
        if not merge_gate.opens_with_marker(line, name):
            continue
        verdict = merge_gate.verdict_token(line, name)
        if verdict in words:
            cause = verdict_cause.verdict_cause(line)
            sha = merge_gate.verdict_sha(line)
            content = _CONTENT.search(line)
            return "".join((
                f"{badge} {name} — VERDICT: {verdict}",
                f" {verdict_cause.CAUSE_PREFIX}{cause}" if cause else "",
                f" @{sha}" if sha else "",
                f" content:{content.group(1)}" if content else "")), verdict
    badge, name, _words, what = _KINDS[by]
    return f"{badge} {name} {_UNREADABLE_LINE.format(what=what)}", ""


def _hold_line(body: str) -> list[str]:
    """The evidence gate's hold line, which the sweep reads off the last line only."""
    import held_verdict

    last = body.rstrip().splitlines()[-1:]
    return last if last and held_verdict.is_footer(last[0]) else []


_NOT_SHOWN = "not shown here"
#: What a part's name and its file look like, so no prose passes for either.
_PART_NAME, _PART_PATH = re.compile(r"[\w.]+"), re.compile(r"[\w./@()\[\]-]+")


def _records(body: str) -> list[str]:
    """The lines of an approval that other readers act on, put together again without
    their reasons. The merge gate reads an accepted proof row, whose two quotes are
    of the committed record. The weekly sweep reads a provisional part, whose name
    and file are in the diff."""
    import parts_review
    import proof_record

    return [f"{proof_record.ACCEPTANCE_MARK} “{criterion}” — seen: “{seen}” — "
            f"differs: {_NOT_SHOWN} — reason: {_NOT_SHOWN}"
            for criterion, seen in proof_record.acceptances(body)] + [
        f"{parts_review.PROVISIONAL_MARK} `{part.name}` at `{part.path}` — reasoning: {_NOT_SHOWN}"
        for part in parts_review.provisional_records(body)
        if _PART_NAME.fullmatch(part.name) and _PART_PATH.fullmatch(part.path)]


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


def shorten(body: str, case: str, run: str, *, by: str = "critic") -> str:
    """The comment a private fix gets in place of `body`, which `by` wrote."""
    first, verdict = _first_line(body.splitlines()[0] if body.strip() else "", by)
    return "\n\n".join([first, f"{sentence(case, verdict, run)} {_MARK.format(case=case)}",
                        *(_records(body) if verdict == "APPROVE" else []), *_hold_line(body)]) + "\n"


def short_case(body: str | None) -> str:
    """The case `shorten` wrote this comment for, or "" for any other comment. Its
    mark ends the third line and counts nowhere else, so a quoted one doesn't."""
    lines = (body or "").splitlines()
    m = _MARKED.search(lines[2].rstrip()) if len(lines) > 2 and not lines[1].strip() else None
    return m.group(1) if m and m.group(1) in CASES else ""


def unread(body: str | None) -> bool:
    """Was this comment shortened because a read failed, one that can work now?"""
    return short_case(body) in _UNREAD


def findings_withheld(body: str | None) -> bool:
    """Was this comment shortened only because nobody could tell? Then it holds
    nothing a fixer could work from."""
    return unread(body) or short_case(body) == CARD_MISSING


def is_short(body: str | None) -> bool:
    """Is this a comment `shorten` wrote, for whichever reason?"""
    return short_case(body) != ""


def reread_note(sha: str) -> str:
    """The sweep's note on the pull request for the one new review."""
    return (f"🔁 {REREAD_TAG} @{sha}: the last review of this commit asked for changes, but "
            "the card or the pull request couldn't be read, so its findings weren't shown. "
            "The reconcile sweep started the review again. It does that once per commit.")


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
        "The card or the pull request couldn't be read, so the diagnosis isn't shown here.")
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
    mode("quiet-medic", "--repo", "--event", "--branch", "--default-branch", "--sha", "--card",
         "--workflow", "--log", "--run-url", "--words", "--report", "--question", "--choices",
         "--github-output", repo=True, words=True, report=True, question=True, choices=True)
    args = ap.parse_args(argv)

    if args.mode == "settle":
        return _say(case_of(args.repo, args.pr, args.card, snapshot=args.snapshot, patient=True),
                    args.github_output)
    if args.mode == "withheld":
        print("true" if findings_withheld(Path(args.file).read_text(encoding="utf-8")) else "false")
        return 0
    if args.mode == "shorten":
        settled = settled_case({} if args.settled is None else {CASE_ENV: args.settled})
        case = once_more(settled, args.repo, args.pr, args.card)
        if case != ORDINARY and not args.whole:
            path = Path(args.file)
            body = path.read_text(encoding="utf-8", errors="replace")
            path.write_text(shorten(body, case, args.run_url, by=args.by), encoding="utf-8")
        return _say(case)

    kept, files = Path(args.words), (Path(args.report), Path(args.question), Path(args.choices))
    words = "\n".join(f.read_text(encoding="utf-8", errors="replace")
                      for f in (Path(args.log or os.devnull), kept / files[0].name) if f.is_file())
    case = decide_run(args.repo, event=args.event, branch=args.branch,
                      default=args.default_branch, sha=args.sha, card=args.card,
                      words=words, workflow=args.workflow)
    settle_medic(case, args.run_url, kept, files)
    return _say(case, args.github_output)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
