#!/usr/bin/env python3
"""A review that dies after its pull request merged is re-run once, and a
second death files a card (DRE-10732).

    python3 scripts/merged_review_resend.py sweep --repo <owner/name>

In a `prelaunch` repo the merge gate merges a pull request before its review,
so the review usually runs on a pull request that has already merged. Nothing
else re-sends that review when it dies: `recover_crashed_reviews` in
`scripts/reconcile.py` reads only open pull requests, and the re-send after a
cleared cause (DRE-10708) re-sends only open heads. On 2026-12-14 a Claude
outage killed about 14 DeltaSolv reviews; under the fast lane each would have
been a merged pull request whose findings were lost with nobody told. This is
the backstop for merged pull requests, and only for them.

## What it reads

The pull requests merged in the last 72 hours (`WINDOW_HOURS`) on a card
branch (`reconcile.card_branch`), and for each its whole comment thread
(`review_follow_up.read_comments`). For each, at its merged head
(`headRefOid`), in this order:

1. **skip** — a critic `APPROVE` is the newest verdict bound to that head (the
   reading `review_follow_up.bound_verdict` makes, imported); the thread
   already carries the follow-up comment, in either mode (`has_follow_up`); a
   review run or review check at that head is still queued or in progress; or
   limit recovery owns the crashed run (`reconcile._limit_recovery_owns`,
   imported). A `live` repo merges only on a bound `APPROVE`, so its pull
   requests are all skipped by the first rule; the stage is never read.
2. **findings** — a critic `REQUEST_CHANGES` is the newest verdict bound to
   the head and no follow-up comment is there: the findings filer runs,
   `review_follow_up.py file --repo <r> --pr <n>`, and the pull request is not
   re-run. The third reader of a verdict landing while the gate merges; the
   gate's and qa-review's calls (DRE-10719, DRE-10717) are the first two.
3. **rerun** — the newest review run at the head concluded `failure`,
   `timed_out` or `cancelled` on its first attempt (the run
   `reconcile._crashed_review_run_at_head` finds): it is re-run with
   `gh run rerun <id> --failed`, the call `reconcile._retry_crashed_review`
   makes, once 60 minutes (`WAIT_MINUTES`) have passed since it completed or a
   critic verdict has landed in this repository since then. Before that it is
   a **wait**, because a re-run inside an outage meets the same wall. The
   run's own attempt number is the budget: a run on attempt 2 or later is
   never re-run again, so nothing is posted to count it and a crashed sweep
   cannot spend the budget twice. GitHub refuses a re-run it cannot make — a
   `cancelled` run with no failed job, or a run past its re-run window — and
   a refused re-run never reaches attempt 2, so the refusal itself runs the
   filer with `--unreviewed`, the fallback `_retry_crashed_review` makes on a
   refusal.
4. **spent** / **filed** — that run is on attempt 2 or later and crashed
   again (`spent`), or no review run exists at the head and the pull request
   merged more than 60 minutes ago (`filed`): the filer runs with
   `--unreviewed`, which files ONE card for the pull request, idempotently.

Every pull request read prints one line,
`merged-review-resend: #<pr> <skip|wait|rerun|spent|findings|filed> — <why>`.

## What it never does

It never dispatches the review stub, a fix agent or a build agent, never
merges, never touches an open pull request (`recover_crashed_reviews` owns
those), and never posts to a pull request itself: the one comment that
follows from it is the filer's own. Its only write of its own is the re-run.

## Failures

An unreadable listing acts on nothing and says so. A failure on one pull
request — an unreadable thread or run listing, a refused re-run (which still
files the unreviewed card), a filer that exits non-zero — is printed on that pull request's line and the rest are
still read. Either makes the exit 1; `reconcile.yml` runs this step with
`continue-on-error: true`, so it never fails the sweep.

## Tokens

The reads and the re-run go through `reconcile`'s own seams (`gh_read`,
`gh_actions_read`, `gh_dispatch`), so they ride the tokens the Sweep step
holds: the re-run and the Actions reads on `GH_DISPATCH_TOKEN`, which the stub
grants `actions: write`. The filer runs as a child process on `GH_TOKEN` and
the Linear key, the way `review_follow_up.py` always runs.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import linear_ops  # noqa: E402 — the card's comments, for limit recovery's marker
import merge_gate  # noqa: E402 — the verdict line's grammar
import pipeline_act  # noqa: E402 — the follow-up comment's trailer
import reconcile  # noqa: E402 — the card branch, the run reads, the re-run, limit recovery
import review_follow_up  # noqa: E402 — the bound-verdict reading and the filer

TAG = "merged-review-resend"
WINDOW_HOURS = 72
WAIT_MINUTES = 60
LISTING_LIMIT = "200"
CRASH_CONCLUSIONS = reconcile._REVIEW_CRASH_CONCLUSIONS
FILER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "review_follow_up.py")
APPROVE = "APPROVE"
REQUEST_CHANGES = review_follow_up.REQUEST_CHANGES
_BUSY = ("queued", "in_progress", "waiting", "pending", "requested")


def _now() -> datetime:
    return datetime.now(UTC)


def _at(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        at = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def _say(number, kind: str, why: str) -> None:
    print(f"{TAG}: #{number} {kind} — {why}")


# --------------------------------------------------------------------------- #
# reading                                                                      #
# --------------------------------------------------------------------------- #


def list_merged(repo: str, now: datetime) -> list[dict]:
    """The pull requests merged since the window opened. Raises when the
    listing cannot be read — never an empty answer for an unreadable one."""
    since = (now - timedelta(hours=WINDOW_HOURS)).date().isoformat()
    out = reconcile.gh_read(
        "pr", "list", "--repo", repo, "--state", "merged",
        "--search", f"merged:>={since}", "--limit", LISTING_LIMIT,
        "--json", "number,headRefName,headRefOid,mergedAt,state",
    )
    prs = json.loads(out or "[]")
    if not isinstance(prs, list):
        raise ValueError("the listing is not a list")
    return [p for p in prs if isinstance(p, dict)]


def review_runs(sha: str) -> list[dict] | None:
    """Every review run at `sha` with its attempt number, or None when the
    Actions listing cannot be read. The listing `_crashed_review_run_at_head`
    reads, with two more fields."""
    out = reconcile.gh_actions_read(
        "run", "list", "--repo", reconcile.REPO, "--workflow", reconcile.review_workflow(),
        "--commit", sha, "--limit", "20",
        "--json", "databaseId,status,conclusion,createdAt,updatedAt,attempt",
    )
    try:
        runs = json.loads(out or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(runs, list):
        return None
    return [r for r in runs if isinstance(r, dict)]


# --------------------------------------------------------------------------- #
# deciding                                                                     #
# --------------------------------------------------------------------------- #


def bound_verdicts(record: dict, comments: list, qa_login: str) -> list[dict]:
    """Every critic verdict bound to the merged head, oldest first — each one
    by `review_follow_up.bound_verdict`'s own reading."""
    return [c for c in comments
            if review_follow_up.bound_verdict(record, [c], qa_login) is not None]


def verdict_of(comment: dict) -> str:
    return merge_gate.verdict_token(merge_gate.first_line(comment.get("body")),
                                    merge_gate.CRITIC_MARKER) or ""


def has_follow_up(comments: list) -> bool:
    """Does the thread carry the follow-up comment, in either mode?

    Read by its trailer (`pipeline_act.read_trailer`), on a comment a GitHub
    App wrote: qa-review's step posts it as the qa-bot, the gate and this
    sweep's own filer as theirs. A person's login never ends in `[bot]`, so a
    pasted trailer cannot stand this backstop down."""
    for c in comments:
        if not str((c.get("user") or {}).get("login") or "").endswith("[bot]"):
            continue
        fields = pipeline_act.read_trailer(c.get("body") or "")
        if fields and fields.get("act") == review_follow_up.ACT:
            return True
    return False


def newest_verdict_in(comments: list, qa_login: str) -> datetime | None:
    """When the newest critic verdict in a REST comment thread landed."""
    newest = None
    for c in comments:
        if (c.get("user") or {}).get("login") != qa_login:
            continue
        if not merge_gate.opens_with_marker(c.get("body"), merge_gate.CRITIC_MARKER):
            continue
        if not verdict_of(c):
            continue
        at = _at(c.get("created_at"))
        if at is not None and (newest is None or at > newest):
            newest = at
    return newest


class _RepoVerdict:
    """When the newest critic verdict in this repository landed — read once,
    and only when a crash inside the hour asks: the merged threads already in
    hand, and the sweep's open pull request listing (`reconcile._wall_down_at`,
    the limit recovery's wall-down reading)."""

    def __init__(self, threads: dict, qa_login: str):
        self.threads, self.qa_login = threads, qa_login
        self._read, self._at = False, None

    def at(self) -> datetime | None:
        if not self._read:
            self._read = True
            times = [newest_verdict_in(c, self.qa_login) for c in self.threads.values()]
            try:
                times.append(reconcile._wall_down_at(reconcile._open_pr_listing()))
            except Exception as e:  # noqa: BLE001 — the hour still decides
                print(f"{TAG}: the open pull requests could not be read for a verdict ({e}); "
                      "the hour alone decides")
            times = [t for t in times if t is not None]
            self._at = max(times) if times else None
        return self._at


def _file(repo: str, number, qa_login: str, *, unreviewed: bool) -> tuple[bool, str]:
    """Run the follow-up filer; (it exited 0, what it said)."""
    argv = [sys.executable, FILER, "file", "--repo", repo, "--pr", str(number)]
    if unreviewed:
        argv.append("--unreviewed")
    argv += ["--qa-login", qa_login]
    res = subprocess.run(argv, capture_output=True, text=True, check=False)  # nosec B603
    said = " / ".join(line.strip() for line in (res.stdout or "").splitlines() if line.strip())
    for line in (res.stdout or "").splitlines():
        print(line)
    if res.returncode != 0:
        detail = said or (res.stderr or "").strip()[:300] or "no output"
        return False, f"rc={res.returncode}: {detail}"
    return True, said or "the filer said nothing"


def read_one(repo: str, pr: dict, comments: list, *, now: datetime, qa_login: str,
             verdict: _RepoVerdict) -> bool:
    """Decide and act on one merged pull request; print its line. False when
    something it needed failed."""
    number, head = pr.get("number"), pr.get("headRefOid") or ""

    bound = bound_verdicts(pr, comments, qa_login)
    newest = verdict_of(bound[-1]) if bound else ""
    if newest == APPROVE:
        _say(number, "skip", f"a critic APPROVE is bound to its merged head {head[:8]}")
        return True
    if has_follow_up(comments):
        _say(number, "skip", "it already carries the review follow-up comment")
        return True

    runs = review_runs(head)
    if runs is None:
        _say(number, "skip", f"the review runs at {head[:8]} could not be read, so nothing "
             "was done")
        return False
    checks = reconcile._review_checks_at_head(head)
    if checks is None:
        _say(number, "skip", f"the review checks at {head[:8]} could not be read, so nothing "
             "was done")
        return False
    busy = sorted({str(r.get("status")) for r in runs if r.get("status") != "completed"}
                  | {str(c[0]) for c in checks if c[0] in _BUSY})
    if busy:
        _say(number, "skip", f"a review at {head[:8]} is still "
             f"{' / '.join(s.replace('_', ' ') for s in busy)}")
        return True

    newest_run = max(runs, key=lambda r: r.get("createdAt") or "") if runs else None
    crashed = (newest_run if newest_run is not None
               and newest_run.get("conclusion") in CRASH_CONCLUSIONS
               and str(newest_run.get("databaseId") or "").isdigit() else None)
    run_id = str(crashed["databaseId"]) if crashed else ""

    if crashed:
        card = reconcile.branch_card(pr.get("headRefName") or "")
        if card:
            try:
                bodies = linear_ops.comment_bodies(card)
            except Exception as e:  # noqa: BLE001 — act on nothing unread
                _say(number, "skip", f"{card}'s comments could not be read for a limit "
                     f"marker ({e}), so nothing was done")
                return False
            if reconcile._limit_recovery_owns(pr, bodies, run_id):
                _say(number, "skip", f"limit recovery owns run {run_id} and re-runs it once "
                     "the wall is down")
                return True

    if newest == REQUEST_CHANGES:
        ok, said = _file(repo, number, qa_login, unreviewed=False)
        if not ok:
            _say(number, "findings", f"the findings filer failed ({said})")
            return False
        _say(number, "findings", f"a critic REQUEST_CHANGES is bound to {head[:8]} — {said}")
        return True

    if newest_run is None:
        merged_at = _at(pr.get("mergedAt"))
        if merged_at is not None and now - merged_at < timedelta(minutes=WAIT_MINUTES):
            _say(number, "wait", f"no review run at {head[:8]} yet, merged "
                 f"{int((now - merged_at).total_seconds() // 60)} minutes ago")
            return True
        ok, said = _file(repo, number, qa_login, unreviewed=True)
        if not ok:
            _say(number, "filed", f"the unreviewed filer failed ({said})")
            return False
        _say(number, "filed", f"no review run exists at {head[:8]} over an hour after the "
             f"merge — {said}")
        return True

    if crashed is None:
        _say(number, "skip", f"the newest review run at {head[:8]} concluded "
             f"{newest_run.get('conclusion') or 'nothing'}, not a crash")
        return True

    attempt = int(crashed.get("attempt") or 1)
    if attempt >= 2:
        ok, said = _file(repo, number, qa_login, unreviewed=True)
        if not ok:
            _say(number, "spent", f"run {run_id} died again on attempt {attempt}, and the "
                 f"unreviewed filer failed ({said})")
            return False
        _say(number, "spent", f"run {run_id} died again on attempt {attempt}, so it is never "
             f"re-run — {said}")
        return True

    completed = _at(crashed.get("updatedAt"))
    if completed is not None and now - completed >= timedelta(minutes=WAIT_MINUTES):
        why = f"an hour has passed since run {run_id} crashed"
    elif completed is not None and (landed := verdict.at()) is not None and landed > completed:
        why = f"a critic verdict landed in this repository since run {run_id} crashed"
    elif completed is None:
        why = f"run {run_id} names no completion time"
    else:
        _say(number, "wait", f"run {run_id} crashed "
             f"{int((now - completed).total_seconds() // 60)} minutes ago and no critic "
             "verdict has landed in this repository since — a re-run now meets the same wall")
        return True
    try:
        reconcile.gh_dispatch("run", "rerun", run_id, "--failed", "--repo", repo)
    except reconcile.ReconcileWriteError as e:
        # GitHub refuses a re-run it cannot make — a `cancelled` run with no
        # failed job to re-run, or a run past its re-run window — and a refused
        # re-run never comes back as attempt 2, so the `spent` path above is
        # never reached. The refusal files the unreviewed card itself, as
        # `reconcile._retry_crashed_review` falls back on a refusal; the filer
        # is idempotent, so a refusal repeated every sweep files one card.
        ok, said = _file(repo, number, qa_login, unreviewed=True)
        _say(number, "rerun", f"the re-run of run {run_id} was refused ({e}) — "
             + ("the unreviewed card is filed: " + said if ok
                else f"and the filer failed ({said})"))
        return False
    _say(number, "rerun", f"re-ran the crashed review run {run_id} — {why}; its next death "
         "files a card")
    return True


def sweep(repo: str, *, qa_login: str = review_follow_up.DEFAULT_QA_LOGIN) -> int:
    reconcile.REPO = repo
    now = _now()
    try:
        prs = list_merged(repo, now)
    except Exception as e:  # noqa: BLE001 — an unreadable listing acts on nothing
        print(f"{TAG}: the merged pull request listing could not be read, so nothing was "
              f"done ({e})")
        return 1

    ok = True
    threads: dict = {}
    eligible: list[dict] = []
    for pr in sorted(prs, key=lambda p: p.get("mergedAt") or ""):
        number = pr.get("number")
        merged_at = _at(pr.get("mergedAt"))
        if not reconcile.card_branch(pr.get("headRefName")):
            _say(number, "skip", f"{pr.get('headRefName')!r} is not a card branch")
        elif not review_follow_up.merged(pr) or merged_at is None:
            _say(number, "skip", "it is open — recover_crashed_reviews owns it")
        elif now - merged_at > timedelta(hours=WINDOW_HOURS):
            _say(number, "skip", f"it merged more than {WINDOW_HOURS} hours ago")
        else:
            try:
                threads[number] = review_follow_up.read_comments(repo, str(number))
                eligible.append(pr)
            except review_follow_up.ReadError as e:
                _say(number, "skip", f"its comments could not be read, so nothing was done ({e})")
                ok = False

    verdict = _RepoVerdict(threads, qa_login)
    for pr in eligible:
        number = pr.get("number")
        try:
            ok = read_one(repo, pr, threads[number], now=now, qa_login=qa_login,
                          verdict=verdict) and ok
        except Exception as e:  # noqa: BLE001 — one pull request never stops the rest
            _say(number, "skip", f"failed ({type(e).__name__}: {e})")
            ok = False
    print(f"{TAG}: {len(prs)} merged pull request(s) read from the last {WINDOW_HOURS} hours")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sweep", help="re-run or file the merged pull requests' dead reviews")
    p.add_argument("--repo", required=True, help="owner/name")
    p.add_argument("--qa-login", default=review_follow_up.DEFAULT_QA_LOGIN,
                   help=f"the trusted verdict author (default "
                        f"{review_follow_up.DEFAULT_QA_LOGIN})")
    args = parser.parse_args(argv)
    return sweep(args.repo, qa_login=args.qa_login)


if __name__ == "__main__":
    sys.exit(main())
