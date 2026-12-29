#!/usr/bin/env python3
"""The hygiene agent's second pull-request lane (DRE-5371): checks that flaked,
and pull requests that no longer matter.

A lane module of `hygiene.py` (DRE-5368), found by its glob and registered
nowhere. It reads the open pull requests the core hands every lane and returns
two acts, never a third:

1. **A check proven flaky is re-run once, with the evidence named.** A check
   on the head is red, and EITHER the same check concluded green on the same
   head sha in another run (`gh run list`), OR the failed run's log
   (`gh run view --log-failed`) carries a transient signature
   `medic_classify` already knows — `upstream_5xx`, `linear_ratelimited`.
   A real red test is never re-run. The cause names the check, the run ids
   and the head: `<check> red in run <id>, green in run <id2> at head <sha7>`
   or `<check> red in run <id>, <signature> at head <sha7>`.

   The lane's own stop, stricter than the core's key (DRE-1921 — a retry at a
   vendor boundary is bounded): a head that already carries ANY
   `hyg-check-rerun` receipt gets no second rerun. A later red run on the same
   head is a new run id, so a new cause, and the key alone would re-run it —
   the row is `Left` instead.

   And it looks first (DRE-14271). On 2026-12-28 it restarted a review that had
   failed because its base branch was gone, on the proof of a green run that had
   skipped the review, and so canceled the one a person had started since. Now a
   green run proves a flake only when it passed the very steps the red one
   failed, and nothing is restarted when a newer attempt of the check is
   waiting, running or finished, or when the base branch changed or is gone. A
   run started by hand whose title names no pull request stops a restart only
   until it has ended. It looks when it plans and again right before the
   restart. A look that can't be made, or a list that may be cut short, restarts
   nothing, and `hygiene.restarts_line` counts it in every run's log.

2.**A moot or superseded pull request is closed, with the evidence.** The
   card its branch names has a newer pull request that merged (`card_pr.find`,
   through `ctx.gh`), or the card is `Canceled` or `Duplicate`. Newer means a
   higher number: the card search sees only `agent/<card>` branches, so a
   rework on any other branch finds the card's OLDER merged pull request, and
   that supersedes nothing. And a newer merged pull request supersedes this
   one only when this one's own head is already on its base branch — 0 commits
   ahead, read off the compare (DRE-10697). A card may be split across several
   pull requests on purpose, and one of them merging says nothing about the
   others: on 2026-12-14 the card match alone closed eight open DeltaSolv pull
   requests of one card, each carrying commits that were nowhere else. A head
   that is ahead is not superseded, and the card's own lane still rules it. A
   `Done` card with no other merged pull request is
   LEFT: closing it could discard shipped work, and a person decides.

A read that fails — a 502, an expired run log, a payload that is not JSON, a
Linear read of a card's state that cannot reach Linear or that Linear answers
with an error — is not "no evidence". The pull request it was for gets a
`Left` row naming what could not be read, nothing is rerun or closed on it,
and every other pull request still gets its rows. A refusal by the core's
read-only wrapper is not a failed read: it is a lane bug, and it still stops
the pass.

It never merges. The only `gh` argv this module builds are reads handed to
`ctx.gh`; its writes are the core's constructors' argv, and the core's shape
guard is what keeps anything else out.
"""

from __future__ import annotations

import json
import os
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import card_pr  # noqa: E402 — the one "which pull request is this card's" seam
import hygiene  # noqa: E402
import linear_ops  # noqa: E402
import medic_classify  # noqa: E402 — the transient signatures, not a second copy

LANE = "Pull requests"

#: A check conclusion that is red. `statusCheckRollup` spells them upper case.
RED = ("FAILURE", "TIMED_OUT")
#: The conclusion `gh run list` gives a green run.
GREEN = "success"

#: The transient signatures a failed log may carry, by the class name
#: `medic_classify.classify` gives each — checked in this order.
SIGNATURES = (
    ("upstream_5xx", medic_classify.is_upstream_5xx),
    ("linear_ratelimited", medic_classify.is_linear_rate_limited),
)

#: The states that make a card's open pull request moot.
MOOT_STATES = ("Canceled", "Duplicate")
DONE = "Done"

RUN_FIELDS = "databaseId,name,conclusion,headSha"
RUN_LIMIT = "50"

_CARD = re.compile(r"\b(DRE-\d+)\b")
_RUN_URL = re.compile(r"/actions/runs/(\d+)\b")
#: The head a `hyg-check-rerun` cause names — the last words of every one.
_SPENT_HEAD = re.compile(r" at head ([0-9a-f]{7})$")
#: The pull request a run's title names, where the calling file titles its runs
#: ("QA Review #1940"). Without a title of its own a run shows its workflow's name.
_TITLED = re.compile(r" #(\d+)$")

#: What a look found that stops a restart, as `hygiene.restarts_line` counts it.
NEWER_RUN, BASE_CHANGED, MOVED_ON = "newer run", "base changed", "closed or pushed to"

_ISSUE_STATE = "query($id: String!) { issue(id: $id) { identifier state { name } } }"


def run_list_argv(repo: str, branch: str) -> list:
    return ["gh", "run", "list", "--repo", repo, "--branch", branch,
            "--json", RUN_FIELDS, "--limit", RUN_LIMIT]


def run_log_argv(repo: str, run_id: int | str) -> list:
    return ["gh", "run", "view", str(run_id), "--repo", repo, "--log-failed"]


def run_argv(repo: str, run_id: int | str) -> list:
    return ["gh", "api", f"repos/{repo}/actions/runs/{run_id}"]


def jobs_argv(repo: str, run_id: int | str) -> list:
    return ["gh", "api", f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"]


def pull_argv(repo: str, number: int | str) -> list:
    return ["gh", "api", f"repos/{repo}/pulls/{number}"]


def base_argv(repo: str, branch: str) -> list:
    """The branches whose names begin like this one. An empty list, not an
    error, when there is none, so "gone" and "unread" stay apart."""
    return ["gh", "api", f"repos/{repo}/git/matching-refs/heads/{quote(branch)}",
            "--jq", ".[].ref"]


def base_moves_argv(repo: str, number: int | str) -> list:
    """When the pull request's base branch changed, one time a line."""
    return ["gh", "api", "--paginate", f"repos/{repo}/issues/{number}/timeline?per_page=100",
            "--jq", '.[] | select(.event == "base_ref_changed" or '
                    '.event == "automatic_base_change_succeeded") | .created_at']


def head_runs_argv(repo: str, workflow: int | str, head: str) -> list:
    return ["gh", "api",
            f"repos/{repo}/actions/workflows/{workflow}/runs?head_sha={head}&per_page=100"]


def hand_runs_argv(repo: str, workflow: int | str) -> list:
    """The runs started by hand, which GitHub lists under the default branch
    whatever pull request they are for."""
    return ["gh", "api", f"repos/{repo}/actions/workflows/{workflow}/runs"
                         "?event=workflow_dispatch&per_page=100"]


def ahead_argv(repo: str, base: str, head: str) -> list:
    """How many commits `head` carries that `base` does not."""
    return ["gh", "api", f"repos/{repo}/compare/{base}...{head}", "--jq", ".ahead_by"]


class Unreadable(Exception):
    """A read a decision rests on could not be made. Never "no evidence"."""

    def __init__(self, what: str, error: BaseException):
        super().__init__(what)
        self.what = what
        self.error = error
        self.look: str | None = None  # `hygiene.UNREAD` when it stopped a look


def plan(board: hygiene.Board, ctx: hygiene.Context) -> list:
    out: list = []
    for repo in sorted(board.prs):
        if repo not in ctx.repos:
            continue
        for pull in board.prs[repo]:
            rows: list = []
            try:
                closing = _moot(board, ctx, repo, pull)
                if closing is not None:
                    rows.append(closing)
                if not isinstance(closing, hygiene.Action):  # a closed one is not also re-run
                    rerun = _flaky(ctx, repo, pull)
                    if rerun is not None:
                        rows.append(rerun)
            except Unreadable as e:
                rows.append(_unreadable(repo, pull, e))
            out.extend(rows)
    return out


def _target(repo: str, pull: dict) -> str:
    return f"{repo}#{pull['number']}"


def _read(ctx: hygiene.Context, argv: list, what: str) -> str:
    """`ctx.gh`, a failed read raised as `Unreadable` — a refusal is not one."""
    try:
        return ctx.gh(argv)
    except hygiene.Forbidden:
        raise
    except (RuntimeError, OSError) as e:
        raise Unreadable(what, e) from e


def _unreadable(repo: str, pull: dict, e: Unreadable) -> hygiene.Left:
    error = (str(e.error).splitlines() or [type(e.error).__name__])[0][:200]
    return hygiene.Left(
        lane=LANE, target=_target(repo, pull),
        why=f"could not read {e.what}", look=e.look,
        recommendation=f"{error} — nothing was rerun or closed on it; the next pass "
                       "reads it again, so read it by hand only if this row repeats",
    )


# --------------------------------------------------------------------------- #
# (1) a check proven flaky                                                     #
# --------------------------------------------------------------------------- #


def _red_checks(pull: dict) -> list:
    """(check name, run id) for each red Actions check on the head, one per
    run, in the rollup's order."""
    seen: set = set()
    out = []
    for check in pull.get("statusCheckRollup") or []:
        if (check.get("conclusion") or "").upper() not in RED:
            continue
        match = _RUN_URL.search(check.get("detailsUrl") or "")
        if match is None or match.group(1) in seen:
            continue
        seen.add(match.group(1))
        out.append((check.get("name") or check.get("workflowName") or "check",
                    match.group(1), check.get("workflowName")))
    return out


def _spent(pull: dict, sha7: str) -> bool:
    """Does this head already carry a `hyg-check-rerun` receipt, whatever its
    cause?"""
    tag = hygiene.TAGS["hygiene-check-rerun"]
    for comment in pull.get("comments") or []:
        head = hygiene.read_receipt((comment or {}).get("body") or "")
        if head and head["tag"] == tag:
            match = _SPENT_HEAD.search(head["cause"])
            if match and match.group(1) == sha7:
                return True
    return False


@contextmanager
def _looking():
    """A read that fails in here stopped a look, and `restarts_line` counts it."""
    try:
        yield
    except Unreadable as e:
        e.look = hygiene.UNREAD
        raise


def _json(ctx: hygiene.Context, argv: list, what: str, *needs: str) -> dict:
    """An object carrying every one of `needs`, or `Unreadable`."""
    try:
        found = json.loads(_read(ctx, argv, what) or "null")
    except ValueError as e:
        raise Unreadable(what, e) from e
    missing = [n for n in needs if not isinstance(found, dict) or found.get(n) is None]
    if missing:
        raise Unreadable(what, ValueError(f"the answer names no {', '.join(missing)}"))
    return found


def _job(ctx: hygiene.Context, repo: str, run_id: str, check: str) -> dict:
    """The job of that name in the run's newest attempt, {} when it has none.
    `Unreadable` when it is not on a list that was cut short."""
    what = f"the jobs of run {run_id}"
    with _looking():
        page = _json(ctx, jobs_argv(repo, run_id), what, "total_count", "jobs")
        job = next((j for j in page["jobs"] if j.get("name") == check), None)
        if job is None and page["total_count"] > len(page["jobs"]):
            raise Unreadable(what, ValueError(
                f"only {len(page['jobs'])} of {page['total_count']} jobs were listed, "
                f"and {check} is not among them"))
    return job or {}


def _did_the_work(red: dict, green: dict) -> bool:
    """Did the green job pass every step the red one failed? A review of a draft
    is green with every step that reviews skipped, and proves nothing. Nor does
    one that worked when the red one failed at the review's own alarm, "Fail if
    critic never really ran", which a good review skips. That one is restarted
    only on an outage in its log, and it holds no merge: the gate leaves the
    review's checks out and reads the verdict."""
    failed = [s.get("name") for s in red.get("steps") or []
              if s.get("conclusion") in ("failure", "timed_out", "cancelled")]
    passed = {s.get("name") for s in green.get("steps") or [] if s.get("conclusion") == GREEN}
    return bool(failed) and green.get("conclusion") == GREEN and passed.issuperset(failed)


def _newer(ctx: hygiene.Context, repo: str, argv: list, what: str, run_id: str,
           started: str, proof: str | None = None, by_hand_for: int | None = None) -> dict | None:
    """A run on this list, other than `run_id`, that has not ended or began after
    `started`; None when there is none. The green run that proves the flake is
    not one of them while it stands as it was read: ended, and green.

    On the list of runs started by hand, which holds those of every pull
    request, `by_hand_for` is this one's number. A run titled for another is not
    one of them, and one that names none is only while it has not ended."""
    page = _json(ctx, argv, what, "total_count", "workflow_runs")
    runs = page["workflow_runs"]
    for r in runs:
        if str(r.get("id")) == run_id:
            continue
        if not r.get("status") or not r.get("created_at"):
            raise Unreadable(what, ValueError("a run on the list names no status or time"))
        if (str(r.get("id")) == proof and r["status"] == "completed"
                and r.get("conclusion") == GREEN):
            continue
        titled = _titled(r)
        if by_hand_for is not None and titled not in (None, by_hand_for):
            continue
        if r["status"] != "completed":
            return r
        if by_hand_for is not None and titled is None:
            continue
        if (r.get("run_started_at") or r["created_at"]) >= started:
            return r
    if page["total_count"] > len(runs):  # newest first: the rest are older
        day_before = (_when(started, what) - timedelta(days=1))
        if not runs or _when(runs[-1]["created_at"], what) > day_before:
            raise Unreadable(what, ValueError(
                f"only {len(runs)} of {page['total_count']} runs were listed, and they "
                "reach back less than a day, so one that still runs could be missing"))
    return None


def _titled(run: dict) -> int | None:
    """The number of the pull request the run's title names, or None."""
    match = _TITLED.search(run.get("display_title") or "")
    return int(match.group(1)) if match else None


def _as_it_stands(ctx: hygiene.Context, repo: str, pull: dict) -> tuple[tuple | None, str]:
    """((kind, why) when it was closed or has another head, or None; its base branch)."""
    number, head = pull["number"], pull["headRefOid"]
    what = f"#{number} as it stands"
    now = _json(ctx, pull_argv(repo, number), what, "state", "head", "base")
    if now["state"] != "open" or now["head"].get("sha") != head:
        return (MOVED_ON, f"#{number} was closed or moved on from head {head[:7]}"), ""
    if not now["base"].get("ref"):
        raise Unreadable(what, ValueError("the pull request names no base branch"))
    return None, now["base"]["ref"]


def _when(stamp: str, what: str) -> datetime:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (ValueError, AttributeError) as e:
        raise Unreadable(what, e) from e


def _standing(ctx: hygiene.Context, repo: str, pull: dict, check: str,
              run_id: str, proof: str | None = None) -> tuple[tuple | None, str]:
    """((kind, why) this red run may not be restarted, or None; what the look
    read, to compare with the next one). DRE-14271: a restart takes the slot its
    check shares with every other run for the pull request, so it cancels a
    newer one. The pull request is read first, and again last: the reads in
    between take time, and a push is one more reason to stand back."""
    number, head = pull["number"], pull["headRefOid"]
    why, branch = _as_it_stands(ctx, repo, pull)
    if why is not None:
        return why, ""
    own = _json(ctx, run_argv(repo, run_id), f"run {run_id}",
                "status", "created_at", "run_started_at", "run_attempt", "workflow_id")
    if own["status"] != "completed" or own.get("conclusion") == GREEN:
        return (NEWER_RUN, f"{check} was already started again in run {run_id}"), ""
    seen = f"attempt {own['run_attempt']}"
    old_base = (BASE_CHANGED, f"the base branch changed after run {run_id} was made, and a "
                              "restart keeps the old one")
    what = f"whether the base branch {branch} is there"
    if f"refs/heads/{branch}" not in _read(ctx, base_argv(repo, branch), what).split():
        return (BASE_CHANGED,
                f"the base branch {branch} is gone, so run {run_id} can't work again"), seen
    what = f"when #{number}'s base branch changed"
    for moved in _read(ctx, base_moves_argv(repo, number), what).split():
        if _when(moved, what) >= _when(own["created_at"], what):
            return old_base, seen
    started, workflow = own["run_started_at"], own["workflow_id"]
    run = _newer(ctx, repo, head_runs_argv(repo, workflow, head),
                 f"the runs of {check} at head {head[:7]}", run_id, started, proof)
    if run is not None:
        return (NEWER_RUN,
                f"a newer or unfinished attempt of {check} is there: run {run['id']}"), seen
    run = _newer(ctx, repo, hand_runs_argv(repo, workflow),
                 f"the runs of {check} started by hand", run_id, started, by_hand_for=number)
    if run is not None:
        about = (f"is for #{number}, and is newer or unfinished" if _titled(run) else
                 "has not ended, and its title names no pull request, so it may be for "
                 f"#{number}")
        return (NEWER_RUN, f"run {run['id']} of {check} was started by hand, by a person or "
                           f"by the pipeline. It {about}"), seen
    why, last = _as_it_stands(ctx, repo, pull)
    if why is None and last != branch:
        why = old_base
    return why, seen


def _stands_back(repo: str, pull: dict, found: tuple) -> hygiene.Left:
    look, why = found
    return hygiene.Left(
        lane=LANE, target=_target(repo, pull), why=why, look=look,
        recommendation="nothing was restarted — start the check by hand only when no run of "
                       "it for this pull request is waiting or running",
    )


def _still(ctx: hygiene.Context, repo: str, pull: dict, check: str, run_id: str, seen: str,
           proof: str | None):
    """The same look again, made by the core right before the restart is sent."""
    def look() -> hygiene.Left | None:
        try:
            with _looking():
                why, now = _standing(ctx, repo, pull, check, run_id, proof)
        except Unreadable as e:
            return _unreadable(repo, pull, e)
        if why is None and now != seen:
            why = NEWER_RUN, f"{check} was already started again in run {run_id}"
        return None if why is None else _stands_back(repo, pull, why)
    return look


def _proof(ctx: hygiene.Context, repo: str, head: str, runs: list,
           check: str, run_id: str, workflow: str | None) -> tuple | None:
    """(cause tail, evidence, the green run or None) proving this red run a
    flake, or None."""
    own = next((r for r in runs if str(r.get("databaseId")) == run_id), None)
    name = (own or {}).get("name") or workflow
    red = None
    for r in runs:
        if (str(r.get("databaseId")) != run_id and r.get("name") == name
                and r.get("headSha") == head and r.get("conclusion") == GREEN):
            green = str(r["databaseId"])
            red = _job(ctx, repo, run_id, check) if red is None else red
            if not _did_the_work(red, _job(ctx, repo, green, check)):
                continue
            return f"green in run {green}", [f"run {run_id}", f"run {green}"], green
    log = _read(ctx, run_log_argv(repo, run_id), f"the log of run {run_id}")
    for signature, matches in SIGNATURES:
        if matches(log):
            return signature, [f"run {run_id}", f"log {signature}"], None
    return None


def _flaky(ctx: hygiene.Context, repo: str, pull: dict):
    red = _red_checks(pull)
    head = pull.get("headRefOid") or ""
    if not red or not head:
        return None
    sha7 = head[:7]
    branch = pull["headRefName"]
    what = f"the runs of {branch}"
    try:
        runs = json.loads(_read(ctx, run_list_argv(repo, branch), what) or "[]")
    except ValueError as e:  # a payload that is not JSON is unreadable, not empty
        raise Unreadable(what, e) from e
    stood_back = None
    for check, run_id, workflow in red:
        proof = _proof(ctx, repo, head, runs, check, run_id, workflow)
        if proof is None:
            continue  # a real red test — never re-run
        if _spent(pull, sha7):
            return hygiene.Left(
                lane=LANE, target=_target(repo, pull),
                why=f"rerun already spent on head {sha7}",
                recommendation=f"read the run — {check} is red again in run {run_id} "
                               "after this head's one rerun",
            )
        tail, evidence, green = proof
        with _looking():
            why, seen = _standing(ctx, repo, pull, check, run_id, green)
        if why is not None:
            stood_back = stood_back or _stands_back(repo, pull, why)
            continue  # another red check on this head may still be a fluke
        cause = f"{check} red in run {run_id}, {tail} at head {sha7}"
        evidence = [*evidence, f"check {check}", f"head {sha7}"]
        act = "hygiene-check-rerun"
        return hygiene.Action(
            lane=LANE, target=_target(repo, pull), act=act, cause=cause, evidence=evidence,
            writes=[hygiene.gh_rerun(repo, run_id),
                    hygiene.gh_pr_comment(repo, pull["number"],
                                          hygiene.receipt(act, cause, evidence, ctx.now))],
            still=_still(ctx, repo, pull, check, run_id, seen, green),
        )
    return stood_back


# --------------------------------------------------------------------------- #
# (2) a moot or superseded pull request                                        #
# --------------------------------------------------------------------------- #


def _card_state(board: hygiene.Board, ctx: hygiene.Context, ident: str) -> str | None:
    """The card's lane: off the board read when the card is on it, else one
    counted `ctx.linear` read. None when Linear answers that it does not know
    the card; a read that fails — the network, a 5xx, the rate limit — is
    `Unreadable`, never "no state"."""
    for cards in board.lanes.values():
        for card in cards:
            if card.get("identifier") == ident:
                return (card.get("state") or {}).get("name")
    what = f"the state of {ident}"
    try:
        data = ctx.linear(_ISSUE_STATE, {"id": ident})
    except (linear_ops.LinearError, OSError) as e:  # LinearRateLimited is one too
        raise Unreadable(what, e) from e
    return (((data or {}).get("issue") or {}).get("state") or {}).get("name")


def _moot(board: hygiene.Board, ctx: hygiene.Context, repo: str, pull: dict):
    match = _CARD.search(pull.get("headRefName") or "")
    if match is None:
        return None
    ident = match.group(1)
    number = pull["number"]
    what = f"the pull requests of {ident}"
    try:
        newest = card_pr.find(ident, repo=repo,
                              run=lambda args: _read(ctx, ["gh", *args], what))
    except card_pr.PrLookupError as e:  # its bad-JSON answer — never "none"
        raise Unreadable(what, e) from e
    if (card_pr.pr_state(newest) == card_pr.MERGED and (newest.get("number") or 0) > number
            and _on_its_base(ctx, repo, pull)):
        merged = newest["number"]
        return _close(ctx, repo, pull, f"superseded by merged #{merged}",
                      [f"{repo}#{merged}", ident, f"{repo}#{number}"])
    state = _card_state(board, ctx, ident)
    if state in MOOT_STATES:
        return _close(ctx, repo, pull, f"card {ident} is {state}",
                      [ident, f"{repo}#{number}", pull.get("headRefName")])
    if state == DONE:
        return hygiene.Left(
            lane=LANE, target=_target(repo, pull),
            why="Done card, open pull request — a person decides",
            recommendation=f"{ident} is Done and no other pull request of it merged — "
                           "read this one: close it if the work shipped elsewhere, "
                           "or reopen the card if it still carries work",
        )
    return None


def _on_its_base(ctx: hygiene.Context, repo: str, pull: dict) -> bool:
    """Is this pull request's head already on its base branch — 0 commits
    ahead? A head or base the board did not carry is "no": nothing proves the
    work landed. A compare that fails, or answers anything but a whole number,
    is `Unreadable`, never "yes"."""
    base, head = pull.get("baseRefName") or "", pull.get("headRefOid") or ""
    if not base or not head:
        return False
    what = f"whether #{pull['number']}'s commits are on {base}"
    answer = _read(ctx, ahead_argv(repo, base, head), what).strip()
    if not answer.isdigit():
        raise Unreadable(what, ValueError(f"the compare answered {answer[:80]!r}, not a count"))
    return int(answer) == 0


def _close(ctx: hygiene.Context, repo: str, pull: dict, cause: str, evidence: list):
    act = "hygiene-pr-close"
    return hygiene.Action(
        lane=LANE, target=_target(repo, pull), act=act, cause=cause, evidence=evidence,
        writes=[hygiene.gh_pr_close(repo, pull["number"],
                                    hygiene.receipt(act, cause, evidence, ctx.now))],
    )
