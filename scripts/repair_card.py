#!/usr/bin/env python3
"""The card a Red-Main Repair files before it starts (DRE-3533, stdlib only).

Everything the board tracks has a card. Repair pull requests did not: the loop
opened its PR on `repair/<failing-sha>`, a ref with no card id — and the card id
in the head ref is what the rest of the pipeline reads. `linear-sync` closes a
card on merge by finding `DRE-<n>` there; the console shows a pull request's
card the same way. So a repair PR showed no card, closed no card, and nothing on
the board recorded that the repair had happened (PR #340, 2026-09-09: a real fix
for a real outage, invisible to the board, its bookkeeping filed by hand).

`red-main-repair.yml` calls this between the dispatch decision and the agent:

    repair_card.py open --repo <slug> --head-sha <sha> --workflow-name <name> \\
        --run-url <url> --attempt <n> --fallback-branch <repair/<sha>>

It prints `card=`, `card_url=`, `branch=` and `card_owed=` for `$GITHUB_OUTPUT`,
and the branch it prints is the one the agent creates and the Report step looks
for.

The second subcommand is `settle` (DRE-4411), which the reconcile sweep runs
once per pass — see the `settle` section below. `open` files a card with
exactly one way to close, and `settle` is every other ending.

The third is `close-superseded` (DRE-9217), the repair run's own close of the
card it filed when its Report step has verified main green past the failure
(DRE-5700). It cancels the card with one comment naming the green run and its
time in PT, and leaves a card something else already finished alone. Before
the cancel it runs settle's flaky-test step (DRE-6870), because a card it
closes is one `settle` never reads again. Until it
existed the card waited In Progress for the sweep: on 2026-11-04 DRE-9216
was filed at 17:22 PT, its run ended superseded, and a person canceled it at
17:29 PT. `settle` stays the backstop for a close the board refused.

Three properties, in the order they matter:

  * **A Linear failure never blocks a repair.** Main is red; the bookkeeping is
    worth less than the fix. Every failure path here returns the CALLER's
    fallback branch with `card_owed=true` and exit 0 — the PR opens on the old
    cardless shape and says the card is owed. Nothing in this file raises.
  * **One card per failing commit.** The title is anchored on the workflow and
    the abbreviated sha — never the run id, because attempt 2 is a DIFFERENT
    failed run at the SAME commit and must find the first attempt's card
    instead of minting a second.
  * **The card is created in its lane, never moved into it.** A card MOVED
    into `In Progress` from a waiting lane is a build dispatch (DRE-7107), which
    would put a second agent on work an agent is already doing; a card CREATED
    there has no lane before it and is never dispatched. The repair is in
    flight before this card exists, so the card is created where the work
    actually is, and the routing verdict — stamped
    through `routing_verdict.stamp_card`, the ONE writer of that vocabulary —
    says the fleet has nothing to dispatch for it.

## settle — the endings that are not a merge (DRE-4411)

The card `open` files promises *"closes when that pull request merges."* Three
endings have no pull request at all: the failure was a flake and a re-run
passed, another merge turned main green before the repair finished, or the
repair run died without opening one. The card's mark — `hand-built` then,
`automation` since DRE-6228 — keeps the stranded-card watchdog quiet by
design, so nothing moved those cards and a person
cancelled them: of the last seventeen on 2026-09-20, **nine by hand**, none
closed by the pipeline for any reason other than a merge.

`settle` is the other endings. Once per reconcile pass, for every open card
this module filed — found by `TITLE_ANCHOR`, the anchor `card_title` itself is
built from, never by a list somebody keeps — it reads the repo, the workflow
name and the failing sha back off the card and decides, IN THIS ORDER:

  1. a repair pull request is OPEN for that commit (either branch shape) →
     leave the card alone; the merge closes it;
  2. main is green for that workflow — the newest COMPLETED run of the named
     workflow on the default branch concluded `success` — → **Cancel**, with
     one plain-English comment naming the run that proves it. Canceled, never
     Done: nothing was delivered under the card, and a blocker clears at
     Canceled. A card whose body lists `## Failing tests` (DRE-6870, written
     by `open --log-file`) first reads this repo's repair cards of the last
     14 days: when an earlier Canceled one lists the same test, that test
     has turned main red twice and gone green unfixed both times, and ONE
     fix card is filed in Intake (DRE-9970) — before the cancel, found by its title
     so it is never filed twice — and the cancel comment names it. That
     read failing is an UNKNOWN like any other;
  3. main is still red and no pull request is open → leave the card's lane
     alone. That is the existing "the repair budget is spent, a human needs to
     look" path in `red-main-repair.yml`, and this does not touch it. One
     thing IS said (DRE-6524): a repair branch for this card and commit
     (`repair_refs`) that is on the remote, has no pull request of ANY state
     on it, and is ahead of the default branch is a finished fix nobody
     opened. The card gets ONE comment opening with `UNLANDED_MARKER` that
     names the branch and its head, and the decision is
     `SETTLED_RED_UNLANDED`. The comment is the record — it dispatches
     nothing, and the repair loop's own run or a person opens the pull
     request. A comment already carrying that branch and head means a later
     pass says nothing; a head that moved gets one new comment. The three
     reads behind it are made only here, after the red reading, so a card
     that settles at rule 1 or 2 pays for none of them;
  4. GitHub or Linear could not be read → **UNKNOWN**: do nothing, and say so
     with the card id. An unreadable answer is never "green" — and an
     unreadable branch read in rule 3 is never "unlanded" either.

Both seams arrive as `ops`, so the sweep hands in its own board snapshot and
its own `gh` helpers and a test hands in a fake. The decision is here; nothing
in this module knows how a run listing is fetched.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404 — the gh CLI, fixed args, shell=False
import sys
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import card_pr  # noqa: E402
import dependabot_card  # noqa: E402
import failed_tests  # noqa: E402
import github_output  # noqa: E402
import red_main_repair  # noqa: E402

#: Where the card is created — never moved here, which would dispatch a build
#: (see the module docstring).
LANE = "In Progress"

#: The verdict the fleet's promoter reads: nothing to dispatch here. The
#: repair's OWN run is the work, and it is already running.
VERDICT = "WORKBENCH"

#: Marks and filters every repair card carries beside its `repo:` label and its
#: role. `automation` (`dependabot_card.LABEL`) says automation filed this card
#: and the pipeline's own run owns it — no dispatched run is coming (the repair
#: run is not one of its dispatches) — and keeps it out of the WIP base and the
#: nudge loop. Never `hand-built`: that mark is the CEO's alone (DRE-6228).
#: `Bug` is what a red main is.
FIXED_LABELS = ("initiative:bureau", "Bug", dependabot_card.LABEL)

#: The repairer is an engineer-tier fixer (config/models.yaml puts it on the
#: workhorse ladder for exactly that reason), so the card carries the engineer
#: role wherever it is filed.
ROLE_LABEL = "agent:engineer"


class _Ops:
    """The Linear seam, in one object so the caller can hand a fake in.

    Imported lazily: this module's pure half (title, labels, body, branch) is
    read by tests and by the workflow's own dry paths without a Linear key.
    """

    def find_open(self, title):
        import linear_ops

        return linear_ops.find_open(title)

    def create_card(self, title, description, *, repo_slug, labels=(),
                    lane="Planning"):
        import linear_ops

        return linear_ops.create_card(title, description, repo_slug=repo_slug,
                                      labels=labels, lane=lane)

    def cmd_comment(self, identifier, body, *flags):
        import linear_ops

        return linear_ops.cmd_comment(identifier, body, *flags)

    def stamp_card(self, identifier, name, why):
        import routing_verdict

        return routing_verdict.stamp_card(identifier, name, why)


#: The stable half of every repair card's title, and the ONE anchor `settle`
#: finds its own cards by (DRE-4411). `card_title` is built from it rather than
#: repeating it, so a reworded title moves the anchor with it and the sweep
#: cannot silently stop finding the cards this module files — which is the
#: failure that would leave the whole of `settle` running and reporting nothing.
TITLE_ANCHOR = "Red main repaired — "

#: What separates the workflow name from the abbreviated sha in the title, so
#: `card_workflow` reads back exactly what `card_title` wrote.
_TITLE_JOIN = " failed at "


def card_title(workflow_name: str, head_sha: str) -> str:
    """The card's title — the workflow that went red and the commit it went red
    at, abbreviated. Deliberately NOT the run id: attempt 2 arrives from a
    different failed run at the same commit and finds this card by exact
    title."""
    return (
        f"{TITLE_ANCHOR}{workflow_name or 'CI'}{_TITLE_JOIN}"
        f"{head_sha[:red_main_repair.SHA_CHARS]}"
    )


def is_repair_card(title: str) -> bool:
    """Is this one of the cards this module files? The whole of `settle`'s
    discovery — a title test, never a list of card ids."""
    return (title or "").startswith(TITLE_ANCHOR)


def card_workflow(title: str) -> str:
    """The workflow name back off the card's own title, or "".

    `rpartition` on purpose: a workflow may legitimately be named "CI — failed
    at load", and the LAST join is the one `card_title` wrote.
    """
    if not is_repair_card(title):
        return ""
    name, joined, _ = title[len(TITLE_ANCHOR):].rpartition(_TITLE_JOIN)
    return name if joined else ""


#: The failing commit as `card_body` writes it — the FULL sha, which the title
#: only carries abbreviated. The body is where the whole answer lives.
_BODY_SHA = re.compile(r"failed at commit `([0-9a-f]{7,40})`")


def card_failing_sha(description: str) -> str | None:
    """The full failing sha off the card's body, or None when it is not there.

    None is a real answer and it is an UNKNOWN, never a green: a body somebody
    rewrote is a card `settle` cannot reason about, and it is left alone.
    """
    found = _BODY_SHA.search(description or "")
    return found.group(1) if found else None


#: The failed run's link as `card_body` writes it.
_BODY_RUN_URL = re.compile(r"^- The failed run: (\S+)$", re.MULTILINE)


def card_run_url(description: str) -> str:
    """The failed run's link off the card's body, or ""."""
    found = _BODY_RUN_URL.search(description or "")
    return found.group(1) if found else ""


#: The heading `card_body` lists the failing test ids under (DRE-6870). That
#: section is the WHOLE record of which test failed — no file, no variable,
#: no standing card — and `settle` reads it back off the cards.
FAILING_TESTS_HEADING = "## Failing tests"

#: One listed id: `- ` and the id as inline code, its fence one backtick
#: longer than any run of backticks inside it.
_LISTED_TEST = re.compile(r"^- (?P<fence>`+)(?P<id>.*)(?P=fence)$")


def _code(text: str) -> str:
    """`text` as inline code that survives a backtick inside it."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * (longest + 1)
    return f"{fence} {text} {fence}" if longest else f"{fence}{text}{fence}"


def card_failing_tests(description: str) -> list[str]:
    """The failing test ids off a repair card's body, in the order listed, or
    [] when the card has no `## Failing tests` section — which is every card
    filed before DRE-6870, and every one whose log named no test."""
    out: list[str] = []
    inside = False
    for line in (description or "").splitlines():
        if line.strip() == FAILING_TESTS_HEADING:
            inside = True
            continue
        if inside and line.startswith("#"):
            break
        found = _LISTED_TEST.match(line.strip()) if inside else None
        if found:
            test_id = found.group("id")
            if len(found.group("fence")) > 1 and test_id.startswith(" ") \
                    and test_id.endswith(" "):
                test_id = test_id[1:-1]
            out.append(test_id)
    return out


def card_labels(repo_slug: str) -> list[str]:
    """Every label the card carries, `repo:<slug>` first — the whole answer in
    one place, so a reader never has to know that `create_card` prepends the
    repo label itself and deduplicates by name."""
    return [f"repo:{repo_slug}", *FIXED_LABELS, ROLE_LABEL]


def card_body(*, workflow_name: str, run_url: str, head_sha: str,
              repo_slug: str, attempt: int, failing_tests=(),
              broke_main=None) -> str:
    """The card, in the plain English a person reads on the board.

    `failing_tests` are the ids `failed_tests.failed_tests` read off the
    failed log (DRE-6870). With none, the body is exactly what it was before
    they were read.

    `broke_main` is the one line `red_main_repair.py breakers` wrote — the
    merges that broke main, or why none is named (DRE-10718). It goes on its
    own line, as `**Broke main:** …`, directly under the "What happened"
    paragraph. With none, or an empty one, the body is exactly today's."""
    listed = [FAILING_TESTS_HEADING, "",
              *(f"- {_code(test_id)}" for test_id in failing_tests),
              ""] if failing_tests else []
    named = broke_main_markdown(broke_main)
    breaker = [named, ""] if named else []
    return "\n".join([
        f"**Repo:** {repo_slug}",
        "",
        "## What happened",
        "",
        f"CI went red on this repo's main branch: **{workflow_name or 'CI'}** "
        f"failed at commit `{head_sha}`. The Red-Main Repair loop is fixing it "
        "forward on its own branch, through the ordinary pull request the "
        "critic reviews and the merge gate merges — nobody merges it by hand "
        "(adr-red-main-auto-repair).",
        "",
        *breaker,
        f"- The failed run: {run_url}",
        f"- Repair attempt {attempt} of 2 for this commit.",
        "",
        "This card exists so the repair is on the board like everything else: "
        "it opens with the work, carries the pull request, and closes when that "
        "pull request merges.",
        "",
        *listed,
        "## Acceptance criteria",
        "",
        "- [ ] The repair pull request merges and main is green again.",
        "- [ ] Closed by the merge, through the card id in the branch name.",
        "",
        "## Not in this card",
        "",
        "- Any other failure at any other commit — each red main gets its own "
        "card.",
        "- A third repair attempt: after two, the loop stops and raises a card "
        "asking for a human.",
    ]) + "\n"


#: How the card body opens the line `red_main_repair.breakers` writes.
BROKE_MAIN_LABEL = "**Broke main:**"


def broke_main_markdown(line) -> str:
    """`**Broke main:** …` for one `Broke main:` line, or "" for none.

    One line, always: whatever followed a newline is dropped, so the file
    can never add a second line to the card."""
    first = (str(line or "").strip().splitlines() or [""])[0].strip()
    for label in (BROKE_MAIN_LABEL, red_main_repair.BROKE_MAIN):
        first = first.removeprefix(label).strip()
    return f"{BROKE_MAIN_LABEL} {first}" if first else ""


def verdict_why(run_url: str, attempt: int) -> str:
    """Why this card is not the fleet's to dispatch, in one sentence."""
    return (
        f"Filed by the Red-Main Repair loop (run {run_url}) for repair attempt "
        f"{attempt}. The repair agent is ALREADY running and opens the pull "
        "request itself, so there is nothing here to dispatch — the card is "
        "the board's record of a repair in flight."
    )


def attempt_note(run_url: str, attempt: int) -> str:
    """What a reused card is told when a later attempt starts."""
    return (
        f"🔁 Repair attempt {attempt} of 2 at this commit has started — the "
        f"previous attempt's pull request did not merge. Failed run: {run_url}"
    )


def open_card(*, repo_slug: str, workflow_name: str, head_sha: str,
              run_url: str, attempt: int, fallback_branch: str,
              ops=None, failing_tests=(), broke_main=None) -> dict:
    """File (or find) the repair's card and name its branch. NEVER raises.

    Returns `{card, card_url, branch, card_owed, note}`. `card_owed` is the
    honest half: with it true the repair still happens, on `fallback_branch`,
    and the pull request says the card is owed.

    `failing_tests` ride into a NEW card's body (DRE-6870). A card found open
    is attempt 2 at the same commit, and keeps the list attempt 1 wrote.
    `broke_main` rides into a new card's body the same way, and a card found
    open keeps the body it was filed with (DRE-10718).
    """
    ops = ops or _Ops()
    title = card_title(workflow_name, head_sha)

    try:
        existing = ops.find_open(title)
    except Exception as exc:  # noqa: BLE001 — Linear is never worth a red main
        existing = None
        print(f"repair card: could not search for an existing card ({exc})",
              file=sys.stderr)

    if existing:
        try:
            ops.cmd_comment(existing, attempt_note(run_url, attempt))
        except Exception as exc:  # noqa: BLE001
            print(f"repair card: could not comment on {existing} ({exc})",
                  file=sys.stderr)
        return _found(existing, "", head_sha, attempt)

    try:
        issue = ops.create_card(
            title,
            card_body(workflow_name=workflow_name, run_url=run_url,
                      head_sha=head_sha, repo_slug=repo_slug, attempt=attempt,
                      failing_tests=failing_tests,
                      broke_main=broke_main),
            repo_slug=repo_slug,
            labels=card_labels(repo_slug),
            lane=LANE,
        )
    except Exception as exc:  # noqa: BLE001 — the ONE thing that must not fail
        print(f"repair card: NOT filed ({exc}) — the repair proceeds on "
              f"{fallback_branch} and the pull request says the card is owed",
              file=sys.stderr)
        return {"card": "", "card_url": "", "branch": fallback_branch,
                "card_owed": True, "note": str(exc).replace("\n", " ")[:300]}

    card = issue["identifier"]
    try:
        # The one writer of the routing vocabulary — it posts the verdict
        # comment AND applies the marks the verdict declares. A failure here
        # loses a comment, not the card, so the card still names the branch.
        ops.stamp_card(card, VERDICT, verdict_why(run_url, attempt))
    except Exception as exc:  # noqa: BLE001
        print(f"repair card: {card} filed but its routing verdict did not "
              f"stamp ({exc})", file=sys.stderr)
    return _found(card, issue.get("url") or "", head_sha, attempt)


def _found(card: str, url: str, head_sha: str, attempt: int) -> dict:
    return {
        "card": card,
        "card_url": url,
        "branch": red_main_repair.repair_branch(head_sha, attempt, card=card),
        "card_owed": False,
        "note": "",
    }


# --------------------------------------------------------------------------- #
# settle — the endings that are not a merge (DRE-4411)                         #
# --------------------------------------------------------------------------- #

#: The four answers, in the order `settle` asks them. Named so the sweep log,
#: the tests and any later reader all say the same word for the same decision.
SETTLED_PR_OPEN = "pull-request-open"
SETTLED_GREEN = "main-green"
SETTLED_RED = "main-still-red"
SETTLED_UNKNOWN = "unknown"
#: Rule 3 with something to say: main is red and a repair branch holds a
#: pushed fix under no pull request, and the card was told so THIS pass.
SETTLED_RED_UNLANDED = "main-still-red-unlanded"

#: States a card is already finished in. A card in one of them is nobody's to
#: settle — and since the sweep's board read covers the working lanes only, a
#: card that reaches here in one has been read some other way. Checked anyway:
#: "at most one comment per card ever" must not rest on which query found it.
TERMINAL_STATES = ("Done", "Canceled", "Duplicate")

#: The first words of the settle comment, and its idempotency key. A pass that
#: finds this on the card writes nothing — belt to the terminal-state brace
#: above, for the case where the cancel landed and the comment did not.
SETTLE_MARKER = "🧹 Canceled: main is green again"

#: The first words of rule 3's unlanded-branch comment (DRE-6524), and — read
#: back with the branch and its head — its idempotency key.
UNLANDED_MARKER = "📌 Repair branch pushed, no pull request"


class Settled(NamedTuple):
    """What `settle` decided about one card, and why, in one row."""

    card: str
    decision: str
    why: str


class SettleReport(NamedTuple):
    """One pass. `failures` is what Linear refused — the caller's to record on
    its own rail; `settle` never decides a run's exit code."""

    decisions: list
    failures: list


def repair_refs(card: str, head_sha: str) -> set:
    """Every head ref that IS a repair attempt at this commit for this card.

    Derived from `red_main_repair.repair_branch`, the one namer, in both
    shapes it produces: `repair/DRE-<n>-<sha12>` (the normal path since
    DRE-3533) and the cardless `repair/<sha>` fallback a repair whose card
    could not be filed rides. Attempts 1 and 2 are the whole budget
    `red_main_repair.decide` allows, so the set is closed.
    """
    return {
        red_main_repair.repair_branch(head_sha, attempt, card=named)
        for attempt in (1, 2)
        for named in (card, None)
    }


def newest_completed_run(runs) -> dict | None:
    """The newest run that has actually FINISHED, or None.

    `runs` is newest-first, the order GitHub's own run listing answers in. A
    queued or in-progress run at the top is NOT an answer — main was neither
    proved green nor proved red by a run that has not finished — so it is
    skipped and the newest completed one below it decides. That ordering is
    also what makes "at that sha or a later one" true without comparing shas:
    the failing run is itself a completed run at the card's sha, so anything
    above it in this listing started later.
    """
    for run in runs or ():
        if (run.get("status") or "") == "completed":
            return run
    return None


def settle_note(workflow_name: str, run: dict, fix=None) -> str:
    """The ONE comment a settled card gets: what proves main is green, and
    that nothing was delivered under the card.

    `fix` is the flaky test's fix card (DRE-6870), when this is the second
    time its test turned main red and went green unfixed. It adds one
    sentence naming that card; without it the comment is unchanged."""
    where = run.get("url") or ""
    at = (run.get("headSha") or "")[:red_main_repair.SHA_CHARS]
    proof = f"**{workflow_name or 'CI'}**"
    if at:
        proof += f" at commit `{at}`"
    if where:
        proof += f" — {where}"
    flaky = ""
    if fix is not None:
        flaky = (
            f"\n\nThe test {_code(fix.test)} has now turned main red twice in "
            f"{FLAKY_WINDOW_DAYS} days and passed on its own both times, so it "
            f"is a flaky test to fix — {fix.card} carries that work."
        )
    return (
        f"{SETTLE_MARKER}. The newest completed run of {proof} concluded "
        "success on the default branch, so there is nothing left to repair.\n\n"
        "No repair pull request was ever opened against this card, so nothing "
        "was delivered under it and there is nothing to merge. That is why it "
        "is cancelled rather than finished — and cancelling it also clears any "
        "work this card was blocking.\n\n"
        "If the branch goes red again, the repair loop files a fresh card for "
        "that commit."
        f"{flaky}"
    )


# --------------------------------------------------------------------------- #
# The flaky test's fix card — the second green cancel (DRE-6870)               #
# --------------------------------------------------------------------------- #

#: How far back `settle` looks for an earlier repair card naming the same
#: failing test.
FLAKY_WINDOW_DAYS = 14

#: The fix card's title carries at most this much of the test id.
FIX_TITLE_ID_CHARS = 150


class FlakyFix(NamedTuple):
    """The fix card a settled repair card's comment names, and its test."""

    card: str
    test: str


class _Failure(NamedTuple):
    """One of the two failures a fix card names."""

    card: str
    sha: str
    run_url: str
    filed: object  # datetime | None


def fix_card_title(repo_slug: str, test_id: str) -> str:
    """The fix card's title — and its idempotency key, through `find_open`."""
    return (f"{repo_slug}: flaky test turned main red twice in "
            f"{FLAKY_WINDOW_DAYS} days — {test_id[:FIX_TITLE_ID_CHARS]}")


def fix_card_labels(repo_slug: str) -> list[str]:
    """The fix card's labels: the repo, the engineer's role, and `Bug`."""
    return [f"repo:{repo_slug}", ROLE_LABEL, "Bug"]


def _when(stamp) -> object:
    """A Linear `createdAt` as an aware datetime, or None."""
    from datetime import datetime

    try:
        when = datetime.fromisoformat((stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _filed(when) -> str:
    """The time a card was filed, as a person reads it — Pacific."""
    if when is None:
        return "at a time Linear did not answer"
    import dead_run

    return dead_run.pacific(when)


def fix_card_body(*, test_id: str, first: _Failure, second: _Failure) -> str:
    """The fix card, in plain English: the test, the two failures, and what a
    fix has to show."""
    def failure(which: str, f: _Failure) -> str:
        return (f"- The {which} failure: commit `{f.sha}`, failed run "
                f"{f.run_url or '(not on its repair card)'}, repair card "
                f"{f.card}, filed {_filed(f.filed)}.")

    return "\n".join([
        "## What happened",
        "",
        f"The test {_code(test_id)} turned this repo's main branch red twice "
        f"in {FLAKY_WINDOW_DAYS} days, and both times main went green again "
        "with nothing fixed — a re-run or a later commit passed, and the "
        "repair card was canceled. A failure seen twice that passed on its "
        "own both times is a flaky test to fix, never an incident to close.",
        "",
        failure("first", first),
        failure("second", second),
        "",
        "## Acceptance criteria",
        "",
        "- [ ] The pull request says why the test fails now and then, with "
        "evidence from the two failed runs named above.",
        "- [ ] The test no longer depends on that cause, and it is not "
        "skipped, marked as expected to fail, wrapped in a retry or given a "
        "looser assertion.",
        "- [ ] The pull request names this card.",
        "",
        "## Not in this card",
        "",
        "- Any other test. Each one gets its own card the second time it "
        "turns main red and passes on its own.",
    ]) + "\n"


def _earlier_failure(history, identifier: str, tests, since):
    """`(test_id, card)` for the first listed test an earlier Canceled repair
    card of this repo, filed since `since`, also lists — the newest such card
    — or None."""
    def within(row) -> bool:
        filed = _when(row.get("createdAt"))
        return filed is not None and filed >= since

    for test_id in tests:
        found = [
            row for row in history
            if (row.get("identifier") or "") != identifier
            and (row.get("state") or "") == "Canceled"
            and within(row)
            and test_id in card_failing_tests(row.get("description") or "")
        ]
        if found:
            return test_id, max(found, key=lambda row: row.get("createdAt") or "")
    return None


def _flaky_fix(card: dict, identifier: str, head_sha: str, tests, repo_slug,
               ops, now, fatal):
    """The fix card for a repair card about to be canceled green, or None the
    first time, or a string naming what could not be read.

    Files the card when none of that title is open — BEFORE the caller
    cancels, so a pass that dies between the two finds it by its title next
    time and files nothing twice. A create Linear refuses raises, and the
    caller then cancels nothing this pass.
    """
    from datetime import timedelta

    since = now - timedelta(days=FLAKY_WINDOW_DAYS)
    try:
        history = ops.repair_card_history(repo_slug, since)
    except Exception as exc:  # noqa: BLE001 — an unreadable read is an UNKNOWN
        if fatal and isinstance(exc, tuple(fatal)):
            raise
        return f"the earlier repair cards could not be read ({exc})"
    if history is None:
        return "the earlier repair cards could not be read"
    earlier = _earlier_failure(history, identifier, tests, since)
    if earlier is None:
        return None
    test_id, first = earlier

    title = fix_card_title(repo_slug, test_id)
    try:
        existing = ops.find_open(title)
    except Exception as exc:  # noqa: BLE001
        if fatal and isinstance(exc, tuple(fatal)):
            raise
        return f"whether a fix card is already open could not be read ({exc})"
    if existing:
        return FlakyFix(existing, test_id)

    filed = _when(card.get("created_at")) or next(
        (_when(row.get("createdAt")) for row in history
         if (row.get("identifier") or "") == identifier), None)
    description = card.get("description") or ""
    first_body = first.get("description") or ""
    issue = ops.create_card(
        title,
        fix_card_body(
            test_id=test_id,
            first=_Failure(first.get("identifier") or "",
                           card_failing_sha(first_body) or "(not on its card)",
                           card_run_url(first_body),
                           _when(first.get("createdAt"))),
            second=_Failure(identifier, head_sha, card_run_url(description),
                            filed),
        ),
        repo_slug=repo_slug,
        labels=fix_card_labels(repo_slug),
        # Intake, the groomer's lane (DRE-9970): a fix card waits for work,
        # so its confirmed bug level routes it — never Planning, where a P3
        # would be promoted by itself as a one-off.
        lane="Intake",
    )
    return FlakyFix(issue["identifier"], test_id)


def unlanded_note(branch: str, head_sha: str, base: str) -> str:
    """The comment rule 3 posts when a repair branch holds a pushed fix that
    no pull request was ever opened on (DRE-6524). It reports a fact to a
    person; nothing downstream reads it."""
    at = head_sha[:red_main_repair.SHA_CHARS]
    return (
        f"{UNLANDED_MARKER}: `{branch}` is on the remote at commit `{at}`, "
        f"ahead of `{base}`. The repair agent pushed a fix there and no pull "
        "request was opened on it, so the fix has not landed and main is "
        "still red.\n\n"
        "The repair loop's own run opens that pull request, or a person opens "
        f"it by hand from `{branch}` into `{base}`."
    )


def _said_unlanded(comments, branch: str, head_sha: str) -> bool:
    """Has the card already been told this branch is unlanded at this head?"""
    at = head_sha[:red_main_repair.SHA_CHARS]
    return any(
        UNLANDED_MARKER in body and f"`{branch}`" in body and f"`{at}`" in body
        for body in comments or ()
    )


def _unlanded_branches(identifier: str, head_sha: str, ops, base: str):
    """Every repair branch for this card and commit that is pushed, under no
    pull request of any state, and ahead of `base` — `[(branch, head)]` — or
    a string naming what could not be read. Unreadable is never a yes."""
    try:
        heads = ops.branch_heads()
        if heads is None:
            return "the repair branches on the remote could not be read"
        found = []
        for branch in sorted(repair_refs(identifier, head_sha)):
            at = heads.get(branch)
            if not at:
                continue
            pulls = ops.pulls_for_head(branch)
            if pulls is None:
                return f"the pull requests on {branch} could not be read"
            if pulls:
                continue
            compared = ops.compare(base, branch)
            ahead = compared.get("ahead_by") if isinstance(compared, dict) else None
            if not isinstance(ahead, int) or isinstance(ahead, bool):
                return f"how far {branch} is ahead of {base} could not be read"
            if ahead > 0:
                found.append((branch, at))
    except Exception as exc:  # noqa: BLE001 — an unreadable read is an UNKNOWN
        return f"the repair branches could not be read ({exc})"
    return found


def _settle_one(card: dict, repo_slug: str, ops, log,
                base: str = "main", now=None, fatal=()) -> Settled | None:
    """Decide one card, and act. None when the card is not this pass's."""
    identifier = card.get("identifier") or ""

    repo = card.get("repo")
    if repo and repo != repo_slug:
        # Every repo runs its own sweep against its own GitHub. Settling
        # another repo's card off this repo's runs would read one estate's
        # green main as another's.
        return None
    if (card.get("state") or "") in TERMINAL_STATES:
        return None
    if any(SETTLE_MARKER in body for body in card.get("comments") or ()):
        return None

    workflow_name = card_workflow(card.get("title") or "")
    head_sha = card_failing_sha(card.get("description") or "")
    if not head_sha:
        return _unknown(identifier, "the failing commit is not on the card", log)

    try:
        refs = ops.open_pull_head_refs()
        runs = ops.workflow_runs(workflow_name)
    except Exception as exc:  # noqa: BLE001 — an unreadable read is an UNKNOWN
        return _unknown(identifier, f"GitHub could not be read ({exc})", log)
    if refs is None:
        return _unknown(identifier, "the open pull requests could not be read", log)
    if runs is None:
        return _unknown(
            identifier, f"the runs of {workflow_name or 'CI'} could not be read", log)

    open_repair = sorted(set(refs) & repair_refs(identifier, head_sha))
    if open_repair:
        why = (f"a repair pull request is open on {open_repair[0]} — its merge "
               "closes the card")
        log(f"repair settle: {identifier} left alone — {why}")
        return Settled(identifier, SETTLED_PR_OPEN, why)

    run = newest_completed_run(runs)
    if run is None:
        return _unknown(
            identifier,
            f"no completed run of {workflow_name or 'CI'} on the default "
            "branch — nothing proves this either way",
            log,
        )
    if (run.get("conclusion") or "") != "success":
        why = (
            f"the newest completed run of {workflow_name or 'CI'} on the "
            f"default branch concluded {run.get('conclusion') or 'nothing'} "
            f"({run.get('url') or 'no url'}) — main is still red, and the "
            "repair budget path in red-main-repair.yml owns what happens next"
        )
        unlanded = _unlanded_branches(identifier, head_sha, ops, base)
        if isinstance(unlanded, str):
            return _unknown(identifier, unlanded, log)
        comments = card.get("comments") or ()
        unsaid = [(branch, at) for branch, at in unlanded
                  if not _said_unlanded(comments, branch, at)]
        for branch, at in unsaid:
            ops.cmd_comment(identifier, unlanded_note(branch, at, base))
        if unsaid:
            named = ", ".join(
                f"{branch} at {at[:red_main_repair.SHA_CHARS]}"
                for branch, at in unsaid)
            said = (f"{why}; said on the card that the repair branch {named} "
                    "is pushed, ahead of the default branch and under no pull "
                    "request")
            log(f"repair settle: {identifier} left alone — {said}")
            return Settled(identifier, SETTLED_RED_UNLANDED, said)
        if unlanded:
            named = ", ".join(
                f"{branch} at {at[:red_main_repair.SHA_CHARS]}"
                for branch, at in unlanded)
            why += (f"; the unlanded repair branch {named} was already said "
                    "on the card")
        log(f"repair settle: {identifier} left alone — {why}")
        return Settled(identifier, SETTLED_RED, why)

    # The second green cancel of a card naming the same failing test files
    # that test's fix card FIRST (DRE-6870). The read is made only here, so a
    # card with no `## Failing tests` section — or one rule 1 or rule 3 left
    # alone — pays for nothing.
    fix = None
    tests = card_failing_tests(card.get("description") or "")
    if tests:
        fix = _flaky_fix(card, identifier, head_sha, tests, repo_slug, ops,
                         now, fatal)
        if isinstance(fix, str):
            return _unknown(identifier, fix, log)

    # Cancel FIRST, then say why: a comment claiming a cancellation that
    # Linear refused is the DRE-1254 shape, and the state change is the half
    # the board, the console and the blocker gates actually read.
    ops.cancel(identifier)
    ops.cmd_comment(identifier, settle_note(workflow_name, run, fix))
    why = (f"main is green again — {run.get('url') or 'the newest completed run'}"
           " concluded success, and no repair pull request was ever opened")
    if fix is not None:
        why += (f"; {fix.test} turned main red twice in {FLAKY_WINDOW_DAYS} "
                f"days, and {fix.card} is its fix card")
    log(f"repair settle: {identifier} Canceled — {why}")
    return Settled(identifier, SETTLED_GREEN, why)


def _unknown(identifier: str, why: str, log) -> Settled:
    """Say what could not be read, with the card id, and touch nothing."""
    log(f"repair settle: UNKNOWN {identifier} — {why}; the card is left "
        "exactly as it is and re-read next sweep")
    return Settled(identifier, SETTLED_UNKNOWN, why)


def settle(*, repo_slug: str, ops, log=print, fatal=(),
           base: str = "main", now=None) -> SettleReport:
    """Close every repair card whose repair is over by other means.

    One pass over the cards `ops.repair_cards()` hands back — the sweep's own
    board snapshot, already filtered to this module's title anchor. Every
    decision is logged; nothing is inferred from silence.

    `fatal` is the exceptions that must NOT be swallowed — the sweep passes
    `linear_ops.LinearRateLimited`, which is the run's own exit code and never
    one card's problem (DRE-2923). Everything else Linear refuses is recorded
    in `failures` and the pass carries on to the next card: one card the board
    would not write must not cost the others their reading.

    `base` is the default branch rule 3 compares a repair branch against.
    `now` is the clock the flaky test's 14-day window is read on (DRE-6870).
    """
    if now is None:
        from datetime import UTC, datetime

        now = datetime.now(UTC)
    try:
        cards = list(ops.repair_cards())
    except Exception as exc:  # noqa: BLE001
        if fatal and isinstance(exc, tuple(fatal)):
            raise
        # UNKNOWN, not a failure: an unreadable board is a reading this pass
        # did not get, said out loud, and the next pass asks again. What it is
        # NOT is an empty board — nothing is settled off it (DRE-2034).
        log(f"repair settle: UNKNOWN — the board could not be read ({exc}); "
            "no card is settled this pass")
        return SettleReport([], [])

    decisions: list = []
    failures: list = []
    for card in cards:
        identifier = card.get("identifier") or "?"
        try:
            settled = _settle_one(card, repo_slug, ops, log, base, now,
                                  fatal)
        except Exception as exc:  # noqa: BLE001
            if fatal and isinstance(exc, tuple(fatal)):
                raise
            failures.append(f"repair settle: {identifier}: {exc}")
            log(f"ERROR: repair settle: {identifier} could not be settled: {exc}")
            continue
        if settled is not None:
            decisions.append(settled)
    if cards:
        log(f"repair settle: {len(cards)} repair card(s) read, "
            f"{sum(1 for d in decisions if d.decision == SETTLED_GREEN)} cancelled")
    return SettleReport(decisions, failures)


def _label_repo(card: dict) -> str | None:
    """A card's repo slug off its `repo:<slug>` label — the canonical signal
    (DRE-1879). The sweep reads it through `reconcile.card_repo`, which also
    falls back to the legacy `**Repo:**` stamp; a repair card is minted by
    `card_labels` above and always carries the label."""
    for node in (card.get("labels") or {}).get("nodes") or ():
        name = (node.get("name") or "").lower()
        if name.startswith("repo:"):
            return name[len("repo:"):].rsplit("/", 1)[-1] or None
    return None


class _SettleOps:
    """The default seams for a CLI `settle`: Linear's board and `gh`.

    The sweep hands in its OWN (`reconcile._RepairSettleOps`) so a pass pays
    for one board read and one pull-request listing however many cards it
    settles. This one is for a person running the subcommand by hand.
    """

    #: Open cards whose title starts with the anchor. `first: 50` is a fleet's
    #: whole plausible range of live repair cards — seventeen was the count of
    #: the last SEVENTEEN EVER on 2026-09-20 — and a listing that filled this
    #: would itself be the finding.
    _QUERY = """query($prefix: String!) {
         issues(first: 50, filter: {
           team: {key: {eq: "DRE"}},
           title: {startsWith: $prefix},
           state: {type: {nin: ["completed", "canceled"]}}
         }) { nodes {
           identifier title description createdAt
           state { name } labels { nodes { name } }
           %s
         } } }"""

    def __init__(self, github_repo: str, branch: str = "") -> None:
        self.github_repo = github_repo
        self.branch = branch

    def repair_cards(self) -> list:
        import linear_ops

        data = linear_ops.gql(
            self._QUERY % linear_ops.COMMENT_WINDOW_GQL, {"prefix": TITLE_ANCHOR}
        )
        return [
            {
                "identifier": card.get("identifier") or "",
                "title": card.get("title") or "",
                "description": card.get("description") or "",
                "state": ((card.get("state") or {}).get("name") or ""),
                "repo": _label_repo(card),
                "created_at": card.get("createdAt") or "",
                "comments": [
                    node.get("body") or ""
                    for node in linear_ops.window_nodes(card.get("comments"))
                ],
            }
            for card in (data.get("issues") or {}).get("nodes") or ()
        ]

    def open_pull_head_refs(self):
        return [
            pr.get("headRefName") or ""
            for pr in card_pr.every_own(self._json(
                "pr", "list", "--repo", self.github_repo, "--state", "open",
                "--limit", "50", "--json", "number,headRefName,isCrossRepository",
            ), 50)
        ]

    def workflow_runs(self, workflow_name: str):
        args = ["run", "list", "--repo", self.github_repo,
                "--workflow", workflow_name, "--limit", "20",
                "--json", "status,conclusion,headSha,url"]
        if self.branch:
            args += ["--branch", self.branch]
        return self._json(*args)

    def branch_heads(self):
        """Every `repair/` branch on the remote → its head sha, or None."""
        listing = self._json_or_none(
            "api", f"repos/{self.github_repo}/git/matching-refs/heads/repair/")
        if not isinstance(listing, list):
            return None
        return {
            (ref.get("ref") or "")[len("refs/heads/"):]:
                (ref.get("object") or {}).get("sha") or ""
            for ref in listing if isinstance(ref, dict)
        }

    def pulls_for_head(self, branch: str):
        """The state of every pull request of ANY state on `branch`, or None."""
        listing = self._json_or_none(
            "pr", "list", "--repo", self.github_repo, "--head", branch,
            "--state", "all", "--json", "number,state,isCrossRepository")
        if not isinstance(listing, list):
            return None
        try:
            return [pr.get("state") or "" for pr in card_pr.our_own(
                [pr for pr in listing if isinstance(pr, dict)])]
        except card_pr.PrLookupError:
            return None

    def compare(self, base: str, head: str):
        """GitHub's compare payload for `base...head`, or None."""
        payload = self._json_or_none(
            "api", f"repos/{self.github_repo}/compare/{base}...{head}")
        return payload if isinstance(payload, dict) else None

    def cancel(self, identifier: str) -> None:
        import linear_ops

        linear_ops.cmd_state(identifier, "Canceled")

    def repair_card_history(self, repo_slug: str, since):
        """This repo's repair cards filed since `since`, in any state
        (DRE-6870) — read only when a card listing failing tests is about to
        be canceled green."""
        import linear_ops

        return linear_ops.repo_cards_by_title_prefix(
            TITLE_ANCHOR, repo_slug=repo_slug, since=since)

    def find_open(self, title: str):
        import linear_ops

        return linear_ops.find_open(title)

    def create_card(self, title, description, *, repo_slug, labels=(),
                    lane="Planning"):
        import linear_ops

        return linear_ops.create_card(title, description, repo_slug=repo_slug,
                                      labels=labels, lane=lane)

    # Named for the seam it IS, exactly as `_Ops.cmd_comment` above is: the
    # completeness guard (scripts/check_act_receipts.py) reads a function
    # called `cmd_comment` as a pass-through it cannot judge, and reads its
    # CALLERS instead — which is where the body is actually composed.
    def cmd_comment(self, identifier: str, body: str) -> None:
        import linear_ops

        linear_ops.cmd_comment(identifier, body)

    @staticmethod
    def _json(*args: str):
        # B603/B607: program-constructed args, shell=False, gh resolves via
        # PATH by design — the same call shape reconcile.py makes.
        done = subprocess.run(  # nosec B603 B607
            ["gh", *args], capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise RuntimeError(
                f"gh {' '.join(args)} failed rc={done.returncode}: "
                f"{done.stderr.strip()[:300]}")
        return json.loads(done.stdout or "[]")

    @classmethod
    def _json_or_none(cls, *args: str):
        # None, never [] or {}: the rule-3 reads must tell "GitHub said no"
        # from "GitHub would not answer".
        try:
            return cls._json(*args)
        except (RuntimeError, ValueError, OSError):
            return None


# --------------------------------------------------------------------------- #
# close-superseded — the run's own ending when main is already green (DRE-9217)#
# --------------------------------------------------------------------------- #

#: What `close_superseded` did, named for the run log and the tests.
CLOSED_SUPERSEDED = "closed-superseded"
CLOSE_ALREADY_FINISHED = "already-finished"
CLOSE_FAILED = "close-failed"


def green_run_time(history, run_id) -> str:
    """When the green run that superseded this failure finished, off the run
    listing the Report step already gathered — its `updated_at`, else its
    `created_at`, else "" when the listing does not hold it."""
    runs = history.get("branch_runs") if isinstance(history, dict) else None
    for run in runs if isinstance(runs, list) else ():
        if isinstance(run, dict) and str(run.get("run_id")) == str(run_id):
            return run.get("updated_at") or run.get("created_at") or ""
    return ""


def superseded_note(workflow_name: str, green_run: str, green_url: str,
                    green_at: str, fix=None) -> str:
    """The ONE comment the run's own close posts. It opens with
    `SETTLE_MARKER`, so the sweep's `settle` reads the card as already said.

    `fix` is the flaky test's fix card, named in one sentence exactly as
    `settle_note` names it."""
    when = _when(green_at)
    at = (f"at {_filed(when)}" if when is not None
          else "at a time the run listing did not answer")
    flaky = ""
    if fix is not None:
        flaky = (
            f"\n\nThe test {_code(fix.test)} has now turned main red twice in "
            f"{FLAKY_WINDOW_DAYS} days and passed on its own both times, so it "
            f"is a flaky test to fix — {fix.card} carries that work."
        )
    return (
        f"{SETTLE_MARKER}. The repair run for this card found main already "
        f"green before it opened anything: run {green_run} of "
        f"**{workflow_name or 'CI'}** concluded success on a later commit of "
        f"the default branch {at} — {green_url}.\n\n"
        "No repair pull request was opened against this card, so nothing was "
        "delivered under it and there is nothing to merge. That is why it is "
        "canceled rather than finished — and canceling it also clears any "
        "work this card was blocking.\n\n"
        "If the branch goes red again, the repair loop files a fresh card for "
        "that commit."
        f"{flaky}"
    )


def close_superseded(*, card: str, green_run: str, green_url: str,
                     green_at: str, workflow_name: str, repo_slug: str, ops,
                     log=print, now=None) -> str:
    """Cancel the card this repair run filed, now that the run has verified
    main green past the failure. Never raises.

    A card already in a finished state was moved by something else — a merge,
    the sweep, a person — and is left exactly as it is, said in the log. The
    cancel is conditional on the lane read here, and lands before the
    comment: a comment claiming a cancel Linear refused is the DRE-1254 shape.

    Before the cancel it runs the step `settle` runs before its own (DRE-6870):
    a card listing a failing test that an earlier Canceled repair card of this
    repo also lists gets that test's fix card first, named in the comment. A
    card canceled here is one the sweep never reads again, so skipping the
    step would file no fix card at all. What `_flaky_fix` could not read
    closes nothing, exactly as it settles nothing — the sweep asks again.
    """
    if now is None:
        from datetime import UTC, datetime

        now = datetime.now(UTC)
    try:
        read = ops.read_card(card) or {}
    except Exception as exc:  # noqa: BLE001 — main is green; this is bookkeeping
        log(f"repair card: {card} could not be read ({exc}) — not closed; the "
            "sweep's settle pass closes it")
        return CLOSE_FAILED
    state = read.get("state") or ""
    if state in TERMINAL_STATES:
        log(f"repair card: {card} left alone — it is already {state}, moved by "
            "something other than this run")
        return CLOSE_ALREADY_FINISHED
    description = read.get("description") or ""
    try:
        fix = None
        tests = card_failing_tests(description)
        if tests:
            fix = _flaky_fix(
                read, card, card_failing_sha(description) or "(not on its card)",
                tests, repo_slug, ops, now, ())
            if isinstance(fix, str):
                log(f"repair card: {card} not closed — {fix}; the sweep's "
                    "settle pass closes it")
                return CLOSE_FAILED
        if not ops.cancel(card, state):
            log(f"repair card: {card} left alone — it left {state!r} before "
                "the cancel landed")
            return CLOSE_ALREADY_FINISHED
        ops.cmd_comment(card, superseded_note(
            workflow_name, green_run, green_url, green_at, fix))
    except Exception as exc:  # noqa: BLE001
        log(f"repair card: {card} could not be closed ({exc}) — the sweep's "
            "settle pass closes it")
        return CLOSE_FAILED
    why = (f"main is green past the failure: run {green_run} concluded "
           f"success ({green_url}), and no repair pull request was opened")
    if fix is not None:
        why += (f"; {fix.test} turned main red twice in {FLAKY_WINDOW_DAYS} "
                f"days, and {fix.card} is its fix card")
    log(f"repair card: {card} Canceled — {why}")
    return CLOSED_SUPERSEDED


class _CloseOps:
    """The Linear seam `close-superseded` writes through."""

    def read_card(self, identifier: str) -> dict:
        """The card as it is now: its lane, its body and when it was filed —
        what the close and `_flaky_fix` decide on.

        Off the read door first (DRE-9312), at the `BUREAU_READ_CARD_MAX_AGE`
        Red-Main Repair's `Report` step hands this command, and held to the
        card's floor; else the door's Linear copy, `door_reads.linear_cards`.
        A `linear-hold` reads the copy too, as `card_via_door` does: the close
        has no phase to skip."""
        import bureau_read
        import door_reads

        try:
            found = door_reads.cards([identifier], max_age=None, comments=1)
        except bureau_read.ReadUnknown as held:
            print(f"read-door: {identifier} unknown ({held.reason}) — read from "
                  "Linear: the close has no phase to skip", file=sys.stderr)
            bureau_read.note_fallback("cards", held.reason)
            found = door_reads.linear_cards([identifier], comments=1)
        issue = found[0] if found else {}
        return {
            "state": (issue.get("state") or {}).get("name") or "",
            "description": issue.get("description") or "",
            "created_at": issue.get("createdAt") or "",
        }

    def cancel(self, identifier: str, lane: str) -> bool:
        import linear_ops

        return linear_ops.cmd_state(identifier, "Canceled", expect=(lane,))

    def cmd_comment(self, identifier: str, body: str) -> None:
        import linear_ops

        linear_ops.cmd_comment(identifier, body)

    # The flaky test's three seams, exactly the ones a CLI `settle` uses.
    repair_card_history = _SettleOps.repair_card_history
    find_open = _SettleOps.find_open
    create_card = _SettleOps.create_card


def _close_superseded_cli(args) -> int:
    """Exit 1 only when the board would not take the close — the Report
    step warns, and the sweep's `settle` is the backstop."""
    result = close_superseded(
        card=args.card, green_run=args.green_run, green_url=args.green_url,
        green_at=green_run_time(red_main_repair.load_history(args.history_file),
                                args.green_run),
        workflow_name=args.workflow_name, repo_slug=args.repo,
        ops=_CloseOps(),
    )
    return 1 if result == CLOSE_FAILED else 0


def outputs(result: dict) -> str:
    """`$GITHUB_OUTPUT` lines, through the writer that survives a value with
    a newline in it (DRE-4202).

    This used to collapse every value to one line, which made a multi-line
    value safe by squashing it — and left the safety resting on somebody
    remembering to wrap the NEXT key added here. `github_output.render` moves
    that guarantee into the writer: a value that fits on a line still emits as
    plain `key=value`, and one that does not rides a heredoc delimiter it
    cannot close, so the failure note arrives whole instead of leaking into
    another key or killing the step.
    """
    return github_output.render([
        ("card", result["card"]),
        ("card_url", result["card_url"]),
        ("branch", result["branch"]),
        ("card_owed", "true" if result["card_owed"] else "false"),
        ("card_note", result.get("note")),
    ])


def _logged_failing_tests(path: str) -> list[str]:
    """The failing test ids in the saved log at `path`, or [] — never a
    raise: a log the fetch step could not write must not cost the repair its
    card."""
    if not path:
        return []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            log_text = handle.read()
    except OSError as exc:
        print(f"repair card: the failed log {path} could not be read ({exc}) "
              "— no failing test is listed", file=sys.stderr)
        return []
    return failed_tests.failed_tests(log_text)


def _broke_main_line(path: str):
    """The `Broke main:` line in the file at `path`, or None — never a raise:
    a naming step that wrote nothing must not cost the repair its card."""
    if not path:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as exc:
        print(f"repair card: the Broke main line {path} could not be read "
              f"({exc}) — the card names no merge", file=sys.stderr)
        return None


def _settle_cli(args) -> int:
    """`settle` by hand. Exit 1 only on a write the board refused — an UNKNOWN
    is a reading this run did not get, said out loud, and not a failure."""
    report = settle(
        repo_slug=args.repo,
        ops=_SettleOps(args.github_repo, args.branch),
        base=args.branch or "main",
    )
    for failure in report.failures:
        print(f"ERROR: {failure}", file=sys.stderr)
    return 1 if report.failures else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open")
    o.add_argument("--repo", required=True)
    o.add_argument("--head-sha", required=True)
    o.add_argument("--run-url", required=True)
    o.add_argument("--fallback-branch", required=True)
    o.add_argument("--workflow-name", default="")
    o.add_argument("--attempt", type=int, default=1)
    o.add_argument("--log-file", default="",
                   help="the failed run's saved log; its failing test ids "
                        "are listed on a new card (DRE-6870)")
    o.add_argument("--broke-main-file", default="",
                   help="the line `red_main_repair.py breakers` wrote; it "
                        "goes under What happened on a new card (DRE-10718)")
    s = sub.add_parser("settle")
    s.add_argument("--repo", required=True, help="the card's repo slug")
    s.add_argument("--github-repo", default=os.environ.get("REPO", ""),
                   help="owner/name; defaults to $REPO")
    s.add_argument("--branch", default="main",
                   help="the default branch whose runs prove main is green")
    c = sub.add_parser("close-superseded")
    c.add_argument("--card", required=True, help="the card this run filed")
    c.add_argument("--green-run", required=True,
                   help="the green run's id, as `red_main_repair.py "
                        "superseded` printed it")
    c.add_argument("--green-url", required=True)
    c.add_argument("--workflow-name", default="")
    c.add_argument("--repo", required=True,
                   help="the card's repo slug — the flaky test's fix card "
                        "is filed and looked up under it")
    c.add_argument("--history-file", default="",
                   help="the run listing the Report step gathered; the green "
                        "run's time is read off it")
    args = parser.parse_args(argv)

    if args.cmd == "settle":
        return _settle_cli(args)
    if args.cmd == "close-superseded":
        return _close_superseded_cli(args)

    # Stdout is the output FILE for this step. `open_card` talks to Linear,
    # and the Linear seam talks BACK on stdout — `linear_ops.cmd_comment`
    # prints `commented on DRE-4200`, which is the line portico run
    # 35314499681 died on: a card filed, budget spent, main still red, and a
    # death wearing the fingerprint of a dead credential (DRE-4202/DRE-4201).
    # Human text belongs on stderr whoever wrote it.
    with github_output.only_outputs():
        result = open_card(
            repo_slug=args.repo, workflow_name=args.workflow_name,
            head_sha=args.head_sha, run_url=args.run_url, attempt=args.attempt,
            fallback_branch=args.fallback_branch,
            failing_tests=_logged_failing_tests(args.log_file),
            broke_main=_broke_main_line(args.broke_main_file),
        )
    sys.stdout.write(outputs(result))
    print(
        f"repair card: {result['card'] or 'NOT FILED'} → branch "
        f"{result['branch']}", file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
