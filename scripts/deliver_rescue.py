#!/usr/bin/env python3
"""Deliver the patch a refused rescue left behind (DRE-3262, stdlib only).

WHERE THIS STARTS. `push_rescue.py` closed the DRE-3043 ceiling — a run longer
than an hour cannot push with the credential it started with — and DRE-3098
gave that rescue two fresh mints of its own plus a patch artifact for the case
where GitHub refuses both. On 2026-09-06 (agent-bureau run 34045232203, card
DRE-3165) every one of those parts did its job and the work still did not ship:

  * the build ran 93 minutes and finished 5/5 green, four commits on the runner;
  * the job's start token had died at the hour, as designed;
  * the rescue pushed with its OWN fresh mint and GitHub answered
    `RESCUE_PUSH_STATUS: 400`, then again on the second mint;
  * the patch was written and uploaded — `rescue-DRE-3165.patch`, 235 KB, 4
    commits, 35 files — and NOBODY WAS TOLD. The card's last comments read "the
    push-rescue step delivers the branch and opens the PR" and then "Could not
    read this card's PR state from GitHub (API error), so this run is NOT being
    recorded as a dead agent". The same dead token had made the PR read a 401.

A person found the artifact by hand at 11:05 PT and delivered it
(`gh run download` → `git am -3` → push → PR). Without that the card would have
been rebuilt from nothing: ~90 minutes and the run's cost again. **A rescued
patch only a human knows about is the DRE-3043 loss with an extra step.**

So this module is the two halves of "the run still delivers":

  1. `handoff()` — what the run's LAST step calls. It says on the card, in one
     grammar a reader and a machine can both use, that the push failed and
     WHERE the work is, and it hands the delivery to a `deliver-rescue`
     workflow_dispatch carrying the run id. The comment is posted whatever the
     dispatch answers, and the card is the channel that always survives. In a
     repo with no stub the dispatch answers 403 under a token with no Actions
     permission and 404 under one holding `actions: write` — and the 403 is
     the same answer a present stub gets under that token — so a refused
     dispatch is followed by one read of the workflow file, and the card names
     the cause: missing, refused or unknown (DRE-7476).
  2. `deliver()` — what that follow-up run executes. A NEW job, a NEW token:
     download the artifact, apply it on a fresh branch off the base, push, open
     the pull request, say so on the card. Nothing it spends was minted by the
     run that failed, which is the whole reason it is a separate job.

TWO SHAPES OF WORK (DRE-6349). What is above is a BUILD run's: its commits
start a branch, so the delivery makes one, `agent/<CARD>-rescued-delivery`, and
opens the pull request. A FIX run's commits belong on the pull request it was
fixing, and a second pull request for one card is worse than the push it lost.
So the rescue leaves a sidecar beside the patch — `rescue-<CARD>.target.json`,
written by `push_rescue.py` (DRE-6348), keys exactly `card`, `branch`, `head`,
`remote_head` — and when `deliver()` finds one it replays onto that branch and
opens nothing. It asks first, in this order, because up to thirty minutes
have passed since the run and the only guard before it (the fix workflow's
pre-push hook, `stranded_fix.py guard`) held the run's own reader token and
fails open:

  * the pull request's state, with THIS job's token — merged or closed means
    nothing is replayed (the DRE-4486 shape), and an unreadable state is not
    an answer, so nothing is replayed and the job goes red for the medic's
    one retry;
  * the branch's head — at the sidecar's `head`, the work is already there; at
    neither `head` nor `remote_head`, a later hand pushed and the patch is
    stale by construction, so the replay is skipped rather than stacked on
    top; at `remote_head`, the patch is replayed with `git am -3
    --empty=keep` (the fix loop's one sanctioned empty commit, DRE-5632) and
    pushed to the same branch, never forced.

Every one of those outcomes is one `rescue-delivered` receipt on the card. The
branch travels in the artifact, never in a workflow input, so the dispatch and
every delivery stub are the same for both shapes; `handoff --branch` only makes
the card's wording true for a fix run and puts the branch in the marker.

THE CARD'S WORK MAY ALREADY BE UP (DRE-6868). On 2026-10-11 the build run for
DRE-6833 (run 38117134293) had its push refused and its commits saved as the
patch, and the work still reached GitHub twice: #997 on the agent's own branch
at 00:05 PT, and #998 on `agent/<CARD>-rescued-delivery` from this follow-up 21
minutes later — the same twelve files, a second review and a second test run.
The only pull request a build run's delivery looked for was one on its own
branch. So before it pushes, it lists the card's OPEN pull requests — head
`agent/<CARD>-…` or `repair/<CARD>-…`, any author — and compares each with the
local replay by patch id (`git cherry`), never by sha, because the replay
rewrites every sha:

  * one carries every replayed commit — the work is already up: nothing is
    pushed, nothing is opened, and the receipt names that pull request;
  * none does — the commits it lacks go onto the newest one's branch, pushed
    and never forced, as a fix run's do, and no second pull request is opened;
  * there is none — a merged or closed one does not count — today's delivery.

An unreadable listing is not "none": nothing is delivered and the job goes red.
Nor is one cut at its limit — the card's pull request could be past the cut.

A CARD MARKED FOR A CHECK BEFORE MERGE (DRE-11687, `check_before_merge.py`) gets
a draft: the pull request this job opens is one, and so is one it finds or adds to
that is ready and that no person has checked. When the card's label cannot be read
it opens a draft and leaves an open one alone.

The grammar is here and nowhere else. `parse_marker()` reads exactly what
`announcement()` writes, so the reconcile sweep's re-check (reconcile.py's
In-Progress-no-PR branch) reads the ARTIFACT FACT off the card rather than
concluding "dead agent, rebuild" from a pull request that was never opened.

CLI (the two forms the workflows call; `--branch` only for a fix run):

    python3 deliver_rescue.py handoff --card DRE-3165 --repo owner/name \\
        --run-id 34045232203 --artifact rescue-DRE-3165.patch --status 400 \\
        [--branch agent/DRE-3165-x]

    PUSH_TOKEN=<fresh> python3 deliver_rescue.py apply --card DRE-3165 \\
        --repo owner/name --run-id 34045232203 --patch-dir /tmp/rescue \\
        --base main --card-url <url>
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess  # nosec B404 — git and gh; argv lists, never a shell
import sys
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_before_merge  # noqa: E402  — who may release a labeled card's draft
import push_rescue  # noqa: E402  — one definition of the git credential re-point
import secret_shapes  # noqa: E402  — one declaration of what a credential looks like

# The three tags this module writes, and the two the sweep reads back. Strings,
# not an enum: they cross into Linear comment bodies and into a shell.
#: The run said its push failed and named where the work is.
FAILED_TAG = "rescue-push-failed"
#: The delivery follow-up was dispatched (by the run, or by a later sweep).
DISPATCH_TAG = "rescue-delivery-dispatched"
#: The follow-up landed the work — this card needs nothing further.
DELIVERED_TAG = "rescue-delivered"

#: The reusable delivery workflow, and the stub bureau-pipeline dispatches
#: instead. Same resolution as reconcile's review_workflow()/fix_workflow()
#: family (DRE-2056): in the self-host repo the reusable filename is
#: workflow_call-only and `gh workflow run` on it answers 422.
DELIVERY_WORKFLOW = "deliver-rescue.yml"
SELF_DELIVERY_WORKFLOW = "self-deliver-rescue.yml"

#: What `announcement()` writes, read back. Anchored on the tag and on the two
#: facts the follow-up needs — the artifact and the run that holds it — so
#: ordinary prose mentioning a patch file is not mistaken for a marker. The
#: `for branch` clause is a fix run's (DRE-6349) and optional, so a marker
#: written before it still parses.
_MARKER_RE = re.compile(
    rf"{FAILED_TAG}:.*?artifact (?P<artifact>[A-Za-z0-9][A-Za-z0-9._-]*) "
    rf"on run (?P<run_id>\d+)"
    rf"(?: for branch (?P<branch>[A-Za-z0-9][A-Za-z0-9._/-]*))?"
)

#: The four things a fix run's delivery can find (DRE-6349), one receipt each.
OUTCOME_REPLAYED = "replayed"
OUTCOME_PR_CLOSED = "pull-request-closed"
OUTCOME_ALREADY_THERE = "already-there"
OUTCOME_BRANCH_MOVED = "branch-moved"

#: The two a build run's delivery can reach when the card already has an open
#: pull request (DRE-6868): it carries the patch's commits, or it does not.
OUTCOME_ALREADY_UP = "already-up"
OUTCOME_ONTO_OPEN_PR = "onto-open-pull-request"

#: How many open pull requests the card-wide listing reads. Filtered here by
#: head, so this bounds the repository's open pull requests, not the card's —
#: and a listing that reaches it may have cut the card's off, so it is an
#: error, never "none".
_OPEN_PR_LIMIT = 200

#: The sidecar's keys, exactly — the contract with push_rescue.py (DRE-6348).
_TARGET_KEYS = ("card", "branch", "head", "remote_head")
#: What each sidecar value must look like before it reaches git's argv. The
#: branch is the marker's own branch grammar, so it can never open with `-`.
_TARGET_SHAPES = {
    "card": re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*"),
    "branch": re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*"),
    "head": re.compile(r"[0-9a-fA-F]{7,64}"),
    "remote_head": re.compile(r"[0-9a-fA-F]{7,64}"),
}

#: Anything shaped like a GitHub credential, removed before git's own words are
#: quoted onto a card. git does not echo the `http.extraheader` value, so this
#: has nothing to catch today — which is exactly when to put it in, because the
#: comment is public and the message it quotes is not ours to predict.
#: The pattern itself lives in `secret_shapes` (DRE-4268), shared with the
#: agent-log scrub, so a token shape is never known to one and not the other.
_TOKEN_RE = secret_shapes.SHAPES["github-token"]

#: How much of git's refusal reaches the card. One line, and short enough that
#: the receipt stays readable — the log has the rest.
_STDERR_LIMIT = 300

#: Why a dispatch was refused, as the workflow file's contents read decides it
#: (DRE-7476): a 404 means the stub is not in the repo, a 200 means it is and
#: the dispatch itself was turned down, and any other answer decides nothing.
CAUSE_MISSING = "missing"
CAUSE_REFUSED = "refused"
CAUSE_UNKNOWN = "unknown"

#: The status line `gh api --include` writes first, and the `(HTTP 404)` its
#: error line ends with — whichever the read left behind.
_PROBE_STATUS_RE = re.compile(r"^HTTP/[\d.]+\s+(\d{3})\b")
_PROBE_ERROR_RE = re.compile(r"\bHTTP (\d{3})\b")


class Marker(NamedTuple):
    """The artifact fact, as the card carries it."""

    run_id: str
    artifact: str
    #: The pull request's branch a fix run's work belongs on; "" for a build
    #: run's marker and for every marker written before DRE-6349.
    branch: str = ""


class Target(NamedTuple):
    """Where a fix run's rescued work goes: the sidecar beside the patch."""

    card: str
    branch: str
    #: The run's own finished head — the work.
    head: str
    #: The branch's head when the run started — what the patch applies to.
    remote_head: str


class OpenPullRequest(NamedTuple):
    """An open pull request for the card, by its head (DRE-6868)."""

    number: str
    branch: str
    url: str


class Handoff(NamedTuple):
    """What the run's last step managed. `dispatched` gates every claim."""

    dispatched: bool
    workflow: str
    detail: str
    #: Why a refused dispatch was refused (DRE-7476): CAUSE_MISSING,
    #: CAUSE_REFUSED or CAUSE_UNKNOWN; "" when the dispatch went through.
    cause: str = ""


class Delivery:
    """What the follow-up run managed."""

    def __init__(self):
        self.branch = ""
        self.pushed = False
        self.pr_opened = False
        self.pr_url = ""
        self.error = ""
        #: Set when the artifact carried a sidecar: a fix run's delivery,
        #: which opens no pull request and has its own exit rule.
        self.target: Target | None = None
        #: Which of the four fix-run outcomes this was, or which of the two
        #: open-pull-request ones a build run reached (DRE-6868); "" when it
        #: failed and on today's fresh-branch delivery.
        self.outcome = ""
        self.pr_number = ""


def _log(message: str) -> None:
    print(message, file=sys.stderr)


def _run(argv, *, cwd=None, env=None):
    """(returncode, stdout, stderr) — push_rescue's seam, same discipline."""
    return push_rescue._subprocess_run(argv, cwd=cwd, env=env)


def redact(text: str) -> str:
    """git's own words, with anything credential-shaped removed."""
    return _TOKEN_RE.sub("<redacted>", text or "")


def delivery_workflow(repo: str) -> str:
    """The DISPATCHABLE delivery workflow's filename for `repo`."""
    slug = (repo or "").rsplit("/", 1)[-1]
    return SELF_DELIVERY_WORKFLOW if slug == "bureau-pipeline" else DELIVERY_WORKFLOW


def announcement(
    card: str,
    *,
    artifact: str,
    run_id: str,
    status: str = "",
    mints: int = 2,
    branch: str = "",
) -> str:
    """The line the card gets when the rescue push failed.

    Verbatim what DRE-3262 asked for, and load-bearing in three directions: a
    human reads it, `parse_marker()` reads it, and the sweep's re-check acts on
    it. An unnamed refusal says so rather than printing a number nobody saw —
    `push_rescue.http_status` answers "" for a message it cannot name.

    A fix run's line ends `for branch <name>` (DRE-6349) and makes no promise
    about opening a pull request: its pull request already exists.
    """
    named = f"status {status}" if str(status).strip() else "no HTTP status"
    where = "both mints" if mints >= 2 else "its only mint"
    if branch:
        return (
            f"🚨 {FAILED_TAG}: {named} on {where} — the work is in artifact "
            f"{artifact} on run {run_id} for branch {branch}"
        )
    return (
        f"🚨 {FAILED_TAG}: {named} on {where} — the work is in artifact "
        f"{artifact} on run {run_id}; nothing will open a PR until it is "
        f"delivered"
    )


def parse_marker(body: str) -> Marker | None:
    """The artifact fact carried by one comment, or None."""
    match = _MARKER_RE.search(body or "")
    if not match:
        return None
    return Marker(run_id=match.group("run_id"), artifact=match.group("artifact"),
                  branch=match.group("branch") or "")


def pending_delivery(bodies) -> Marker | None:
    """This card's undelivered rescue, newest first, or None.

    A `rescue-delivered` receipt anywhere in the window ends it: the follow-up
    landed the work, and nothing else is owed. Read off the card's own comments
    — never off a pull-request listing, which is the read that failed in the
    incident and told the pipeline the opposite of the truth.
    """
    bodies = list(bodies or [])
    if any(DELIVERED_TAG in (b or "") for b in bodies):
        return None
    for body in reversed(bodies):
        marker = parse_marker(body)
        if marker is not None:
            return marker
    return None


def dispatch_argv(repo: str, *, run_id: str, card: str, artifact: str) -> list[str]:
    """The `gh workflow run` call that hands the delivery to a new job."""
    return [
        "gh", "workflow", "run", delivery_workflow(repo), "--repo", repo,
        "-f", f"run_id={run_id}", "-f", f"card={card}",
        "-f", f"artifact={artifact}",
    ]


def dispatch_env() -> dict | None:
    """The environment the dispatch runs in, or None to inherit.

    WHICH CREDENTIAL MAY REACH THIS ENDPOINT (vendor-boundaries Q2). A
    `workflow_dispatch` needs `actions: write`, and the bureau App token — the
    `GH_TOKEN` every other call in the Report step spends — carries no Actions
    permission at all: *"HTTP 403: Resource not accessible by integration"*
    (DRE-1254). Only the workflow's own `github.token` can hold it, and only the
    calling stub can grant it, so the stub passes it in as `GH_DISPATCH_TOKEN`
    and this swaps it in — the same mechanism, spelled the same way, as
    `reconcile.gh_dispatch`.

    A stub that has not been updated simply has no such variable: the dispatch
    then runs under the App token, 403s, and the card says so beside the
    artifact — and the reconcile sweep, whose own stub DOES grant it, dispatches
    on its next pass. Degrades, never breaks.
    """
    token = os.environ.get("GH_DISPATCH_TOKEN", "").strip()
    if not token:
        return None
    return {**os.environ, "GH_TOKEN": token, "GITHUB_TOKEN": token}


def probe_argv(repo: str, workflow: str) -> list[str]:
    """The contents read that tells a missing stub from a refused dispatch."""
    return ["gh", "api", "--include",
            f"repos/{repo}/contents/.github/workflows/{workflow}"]


def probe_status(code, out, err) -> str:
    """The HTTP status the contents read answered, or "" when it named none.

    The status line `--include` writes is read first, then the `(HTTP 404)`
    gh's error line ends with. A 200 counts only when the read also exited 0:
    it is the one answer that claims the dispatch itself was turned down.
    """
    first = (str(out or "").lstrip().splitlines() or [""])[0]
    match = _PROBE_STATUS_RE.match(first) or _PROBE_ERROR_RE.search(str(err or ""))
    status = match.group(1) if match else ""
    if status == "200" and code != 0:
        return ""
    return status


def probe_cause(repo: str, workflow: str, *, env, run) -> tuple[str, str]:
    """(cause, status) for a dispatch GitHub refused (DRE-7476).

    The dispatch's own answer cannot say why. Under a token with no Actions
    permission — the App token when `GH_DISPATCH_TOKEN` is absent, or a job
    token whose calling stub does not grant `actions` — the workflow lookup
    answers 403 whether the file is there or not (DRE-1254); under one
    holding `actions: write` a missing file answers 404. The contents API
    answers by the file alone, so it is asked instead.

    `env` is the one `dispatch_env()` handed the dispatch, never the step's
    ambient `GH_TOKEN`: that is the job's start token, dead at the hour, and a
    rescue happens on exactly the runs that outlived it (DRE-3165's 401). The
    job token's scope is the calling stub's, and the README's templates grant
    `contents: write`. Never raises: an answer it cannot read is "unknown".
    """
    try:
        code, out, err = run(probe_argv(repo, workflow), env=env)
        status = probe_status(code, out, err)
    except Exception as exc:  # the probe must never cost the comment
        _log(f"rescue delivery: the contents read of {workflow} failed — {exc}")
        return CAUSE_UNKNOWN, ""
    if status == "404":
        return CAUSE_MISSING, status
    if status == "200":
        return CAUSE_REFUSED, status
    return CAUSE_UNKNOWN, status


def cause_sentence(cause: str, *, repo: str, workflow: str, status: str,
                   credential: str) -> str:
    """The card's cause paragraph — the contract the proof card reads."""
    read = f"a contents read as {credential} answered {status or 'no answer'}"
    if cause == CAUSE_MISSING:
        return (
            f"cause: missing — `{workflow}` is not in `{repo}` ({read}). "
            f"Install the Deliver Rescue stub, and check that the calling stub "
            f"grants `actions: write`, or the dispatch is still refused after "
            f"the install."
        )
    if cause == CAUSE_REFUSED:
        return (
            f"cause: refused — `{workflow}` is in `{repo}` ({read}), so the "
            f"dispatch itself was turned down. The calling `agent-task.yml` or "
            f"`agent-fix.yml` stub must grant `actions: write`, and "
            f"`GH_DISPATCH_TOKEN` must reach the step."
        )
    return (
        f"cause: unknown — could not tell whether `{workflow}` is missing from "
        f"`{repo}` or the dispatch was refused ({read})."
    )


def _post_comment(card: str, body: str) -> None:
    """The card write, through the pipeline's one Linear client."""
    import linear_ops

    linear_ops.cmd_comment(card, body)


def handoff(
    card: str,
    *,
    repo: str,
    run_id: str,
    artifact: str,
    status: str = "",
    mints: int = 2,
    stderr: str = "",
    branch: str = "",
    run=None,
    post=None,
) -> Handoff:
    """Say the push failed, and hand the delivery to something that can do it.

    The comment goes out WHATEVER the dispatch answers. A product repo with no
    `deliver-rescue` stub refuses the dispatch — 403 under a token with no
    Actions permission, 404 under one holding `actions: write` — and in that
    repo the card is the only channel left: reporting the artifact there is
    the difference between a human who can recover the work in two minutes and
    a card that gets rebuilt from nothing. Since that 403 is also what a repo
    WITH the stub answers under such a token, a refused dispatch is followed
    by `probe_cause()`, and the card names the cause — missing, refused or
    unknown — so its reader knows which fix applies (DRE-7476).

    Never raises: this runs in the run's last step, after something has already
    gone wrong, and a crash here would replace a recoverable loss with a red
    step that summons the medic to re-run work that is already done.

    `branch` is a fix run's: the follow-up replays onto that branch of the
    existing pull request rather than opening one, and the card says so. The
    dispatch is the same either way — the branch rides in the artifact.
    """
    run = run or _run
    post = post or (lambda body: _post_comment(card, body))
    line = announcement(card, artifact=artifact, run_id=run_id, status=status,
                        mints=mints, branch=branch)
    workflow = delivery_workflow(repo)
    argv = dispatch_argv(repo, run_id=run_id, card=card, artifact=artifact)
    env = dispatch_env()
    code, _, err = run(argv, env=env)
    detail = (redact(err).strip().splitlines() or [""])[-1][:_STDERR_LIMIT]
    dispatched = code == 0
    cause, why = "", ""
    if not dispatched:
        cause, status = probe_cause(repo, workflow, env=env, run=run)
        why = cause_sentence(
            cause, repo=repo, workflow=workflow, status=status,
            credential=("the job's own token (GH_DISPATCH_TOKEN)" if env
                        else "the App token (no GH_DISPATCH_TOKEN)"),
        )

    parts = [line, ""]
    if dispatched and branch:
        parts.append(
            f"🚚 {DISPATCH_TAG}: dispatched `{workflow}` on `{repo}` with "
            f"`run_id={run_id}` — that run downloads {artifact} with its own "
            f"freshly minted token and, once it has checked the pull request is "
            f"still open and `{branch}` has not moved, applies the patch onto "
            f"`{branch}`, the existing pull request's branch. No new pull "
            f"request is opened. Nobody needs to do this by hand."
        )
    elif branch:
        parts.append(
            f"⚠️ the delivery follow-up could NOT be dispatched "
            f"(`{workflow}` on `{repo}`: {detail or 'no reason given'}), so this "
            f"card needs a human: `gh run download {run_id} --name {artifact}`, "
            f"then `git am -3 --empty=keep` it onto `{branch}` and push that "
            f"branch, if its pull request is still open and the branch has not "
            f"moved since the run. The reconcile sweep re-checks this card off "
            f"the artifact fact above."
        )
    elif dispatched:
        parts.append(
            f"🚚 {DISPATCH_TAG}: dispatched `{workflow}` on `{repo}` with "
            f"`run_id={run_id}` — that run downloads {artifact} with its own "
            f"freshly minted token, applies it on a fresh branch and opens the "
            f"pull request. Nobody needs to do this by hand."
        )
    else:
        parts.append(
            f"⚠️ the delivery follow-up could NOT be dispatched "
            f"(`{workflow}` on `{repo}`: {detail or 'no reason given'}), so this "
            f"card needs a human: `gh run download {run_id} --name {artifact}`, "
            f"then `git am -3` it on a branch off the default branch. The "
            f"reconcile sweep re-checks this card off the artifact fact above."
        )
    if why:
        parts.append(why)
    if stderr.strip():
        parts += ["", f"GitHub refused the push with: `{redact(stderr).strip()[:_STDERR_LIMIT]}`"]
    body = "\n\n".join(parts)
    try:
        post(body)
    except Exception as exc:  # a reporting failure must not fail the run
        _log(f"rescue delivery: could not comment on {card} — {exc}")
    _log(
        f"rescue delivery: {'dispatched' if dispatched else 'COULD NOT dispatch'} "
        f"{workflow} for {card} (run {run_id}, artifact {artifact})"
        f"{'' if dispatched else ' — cause: ' + cause}"
    )
    return Handoff(dispatched=dispatched, workflow=workflow, detail=detail,
                   cause=cause)


# --------------------------------------------------------------------------
# the follow-up run: the artifact becomes a branch and a pull request
# --------------------------------------------------------------------------
def patch_file(directory: str) -> str:
    """The downloaded patch, or "".

    `gh run download` unpacks the artifact into a directory, and what it holds
    is whatever `push_rescue.write_patch` wrote — a `format-patch` series or,
    on a shallow clone, a plain diff. Either way it is the one `.patch` file
    there; anything else means the download did not produce what we asked for
    and the caller must say so rather than guess.
    """
    matches = sorted(glob.glob(os.path.join(directory or ".", "**", "*.patch"),
                               recursive=True))
    return matches[0] if matches else ""


def read_target(directory: str, card: str) -> Target | None:
    """The fix run's sidecar under the download, or None when there is none.

    None means a build run's artifact, and today's delivery. A sidecar that IS
    there and cannot be used raises ValueError rather than answering None:
    falling back to the build-run path would open a second pull request for a
    card that already has one, which is the thing this exists to prevent.
    """
    name = f"rescue-{card}.target.json"
    matches = sorted(glob.glob(os.path.join(directory or ".", "**", name),
                               recursive=True))
    if not matches:
        return None
    try:
        with open(matches[0], encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as exc:
        raise ValueError(f"{name} could not be read: {exc}") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"{name} is not a JSON object")
    missing = [k for k in _TARGET_KEYS
               if not isinstance(doc.get(k), str) or not doc[k].strip()]
    if missing:
        raise ValueError(f"{name} has no {', '.join(missing)}")
    target = Target(**{k: doc[k].strip() for k in _TARGET_KEYS})
    for key in _TARGET_KEYS:
        if not _TARGET_SHAPES[key].fullmatch(getattr(target, key)):
            raise ValueError(f"{name} carries an unusable {key}")
    if target.card != card:
        raise ValueError(f"{name} names {target.card}, not {card}")
    return target


def delivery_branch(card: str) -> str:
    """The branch the delivery pushes.

    `agent/<CARD>-…`, because every gate in the pipeline reads that shape,
    anchored to the card (DRE-1343) — and named `rescued` so a reader of the
    branch list knows the commits arrived by artifact rather than by push.
    """
    return f"agent/{card}-rescued-delivery"


def _pr_body(card: str, card_url: str, *, run_id: str, artifact: str) -> str:
    """The body for a pull request neither the agent nor the run opened.

    It says exactly where the commits came from and claims nothing about
    whether the card is finished — this job knows only that a patch existed and
    applied cleanly. The critic reads this.
    """
    head = f"{card_url}\n\n" if card_url.strip() else ""
    return (
        f"{head}**Opened by the rescue-delivery follow-up, not by the agent** "
        f"(DRE-3262). The build run for {card} finished with its work committed "
        f"on the runner, and GitHub refused the push on both of the rescue "
        f"step's own freshly minted credentials — so the commits were uploaded "
        f"as `{artifact}` on run {run_id} and this job applied them with a "
        f"credential of its own.\n\n"
        f"The commits are the agent's; the branch, the patch replay and this "
        f"pull request are not. Nothing here asserts the card is complete: read "
        f"the diff and the checks, and expect no author-written summary.\n"
    )


def _gh_env(token: str) -> dict:
    env = dict(os.environ)
    if token:
        env["GH_TOKEN"] = token
        env["GITHUB_TOKEN"] = token
    return env


def _replay(patch: str, *, card: str, run_id: str, artifact: str, am: list,
            prefix: str, run, workdir: str) -> str:
    """Replay `patch` onto the checked-out branch; "" on success, else why.

    `git am` first: it replays the agent's own commits, messages and
    authorship. A plain diff is what write_patch falls back to on a shallow
    clone, and `am` refuses it — so the fallback is applied and committed as
    one commit rather than losing the work a second time.
    """
    code, _, am_err = run(["git", "-C", workdir, *am, patch])
    if code == 0:
        return ""
    run(["git", "-C", workdir, "am", "--abort"])
    code, _, apply_err = run(["git", "-C", workdir, "apply", "--3way", patch])
    if code != 0:
        return (f"neither `git am` nor `git apply` could replay "
                f"{os.path.basename(patch)}: "
                f"{redact(apply_err).strip() or redact(am_err).strip()}")
    run(["git", "-C", workdir, "add", "-A"])
    code, _, err = run([
        "git", "-C", workdir, "commit", "-m",
        f"{prefix}({card}): work rescued from run {run_id} ({artifact})",
    ])
    if code != 0:
        return f"the applied patch produced no commit: {redact(err).strip()}"
    return ""


def _must_be_draft(card: str) -> bool:
    """Is a pull request opened for this card opened as a draft (DRE-11687)? Yes when
    the card wears the label, and when nobody could read whether it does: the sweep
    marks an unlabeled card's leftover draft ready, and nothing undoes a merge."""
    try:
        return check_before_merge.read_label(card)
    except check_before_merge.Unreadable as exc:
        _log(f"rescue delivery: {exc} — opening a draft")
        return True


def _hold_open_pull_request(card: str, number: str, branch: str, *, repo: str,
                            token: str, run, workdir: str) -> None:
    """A labeled card's pull request that is already open is made a draft, unless a
    person has checked it (DRE-11687). The delivery stands whatever this answers: a
    draft that could not be made is said on the card, where the merge gate holds the
    pull request and the sweep tries again. A label that could not be read changes
    nothing here, and the merge gate waits on it by itself."""
    if not check_before_merge.own_branch(card, branch):
        return
    try:
        if not check_before_merge.read_label(card):
            return
    except check_before_merge.Unreadable as exc:
        _log(f"rescue delivery: {exc} — #{number} is left as it is")
        return
    try:
        held = check_before_merge.hold(
            card, repo, number,
            lambda argv: run(argv, cwd=workdir, env=_gh_env(token)))
    except (check_before_merge.Unreadable, check_before_merge.NotMade) as exc:
        check_before_merge.report_failure(card, str(exc))
        return
    _log(f"rescue delivery: {check_before_merge.LABEL} — pull request #{number}: {held}")


def _number_of(pr_url: str) -> str:
    """The pull request number a GitHub url ends in, or ""."""
    tail = (pr_url or "").rstrip("/").rsplit("/", 1)[-1]
    return tail if tail.isdigit() else ""


def deliver(
    card: str,
    *,
    repo: str,
    run_id: str,
    patch_dir: str,
    base: str = "main",
    token: str = "",
    card_url: str = "",
    artifact: str = "",
    workdir: str = ".",
    run=None,
    post=None,
) -> Delivery:
    """Turn the downloaded patch into a branch and a pull request.

    Runs in the follow-up job, with that job's OWN token: the credential the
    failed run held is not read here, and cannot be — it belongs to a run that
    has finished. Idempotent by construction, because the sweep may dispatch
    this twice: a card that already has a pull request is left completely alone
    (a second PR for one card is worse than the bug it fixes).
    """
    run = run or _run
    post = post or (lambda body: _post_comment(card, body))
    out = Delivery()
    artifact = artifact or f"rescue-{card}.patch"

    # The sidecar first: a fix run's work goes onto its own pull request's
    # branch, and nothing below — a fresh branch, a new pull request — applies.
    try:
        target = read_target(patch_dir, card)
    except ValueError as exc:
        out.error = f"the rescue's target sidecar is unusable — {exc}"
        _log(f"rescue delivery: {out.error}")
        return out
    if target is not None:
        out = _deliver_to_branch(
            out, card, target, repo=repo, run_id=run_id, patch_dir=patch_dir,
            token=token, artifact=artifact, workdir=workdir, run=run,
            post=post,
        )
        if out.outcome and out.outcome != OUTCOME_PR_CLOSED:
            _hold_open_pull_request(card, out.pr_number, out.branch, repo=repo,
                                    token=token, run=run, workdir=workdir)
        return out

    out.branch = delivery_branch(card)

    existing = push_rescue._existing_pr(out.branch, repo, token, run=run,
                                        workdir=workdir)
    if existing:
        out.pr_url = "" if existing == "unreadable" else existing
        out.error = ("could not read this branch's PR state"
                     if existing == "unreadable" else "")
        _log(f"rescue delivery: {out.branch} already has a pull request "
             f"({existing}) — nothing to deliver")
        if _number_of(out.pr_url):
            _hold_open_pull_request(card, _number_of(out.pr_url), out.branch, repo=repo,
                                    token=token, run=run, workdir=workdir)
        return out

    patch = patch_file(patch_dir)
    if not patch:
        out.error = f"no .patch file in {patch_dir} — the artifact did not arrive"
        _log(f"rescue delivery: {out.error}")
        return out

    # The card's open pull requests, whoever opened them (DRE-6868): the
    # agent's own push may have landed after all, or a person may have
    # delivered the work by hand, and a second pull request for one build is
    # the duplicate this exists to prevent. Unreadable is not "none".
    open_prs, error = open_card_pull_requests(card, repo, token, run=run,
                                              workdir=workdir)
    if error:
        out.error = error
        _log(f"rescue delivery: {out.error}")
        return out

    # The fresh credential must reach GIT, not only `gh` — the same
    # multi-valued `http.extraheader` trap push_rescue documents, and the same
    # one definition of the fix.
    if token:
        push_rescue.repoint_git_credential(token, run=run, workdir=workdir)
    run(["git", "-C", workdir, "fetch", "origin", base])
    code, _, err = run(["git", "-C", workdir, "checkout", "-B", out.branch,
                        f"origin/{base}"])
    if code != 0:
        out.error = f"could not branch off origin/{base}: {redact(err).strip()}"
        _log(f"rescue delivery: {out.error}")
        return out

    error = _replay(patch, card=card, run_id=run_id, artifact=artifact,
                    am=["am", "-3"], prefix="feat", run=run, workdir=workdir)
    if error:
        out.error = error
        _log(f"rescue delivery: {out.error}")
        return out

    # The replay stays local until the open pull requests have been compared
    # with it: it is what their commits are compared against, by patch id.
    if open_prs:
        out = _deliver_beside_open_pull_requests(
            out, card, open_prs, base=base, run_id=run_id, artifact=artifact,
            workdir=workdir, run=run, post=post,
        )
        if out.outcome:
            _hold_open_pull_request(card, out.pr_number, out.branch, repo=repo,
                                    token=token, run=run, workdir=workdir)
        return out

    code, _, err = run(["git", "-C", workdir, "push", "origin",
                        f"{out.branch}:refs/heads/{out.branch}"])
    if code != 0:
        out.error = f"pushing {out.branch} failed: {redact(err).strip()}"
        _log(f"rescue delivery: {out.error}")
        return out
    out.pushed = True

    draft = _must_be_draft(card)
    title = f"feat({card}): rescued delivery of run {run_id}"
    code, created, err = run(
        ["gh", "pr", "create", "--repo", repo, "--base", base,
         "--head", out.branch, "--title", title,
         "--body", _pr_body(card, card_url, run_id=run_id, artifact=artifact)]
        + (["--draft"] if draft else []),
        cwd=workdir, env=_gh_env(token),
    )
    if code != 0:
        out.error = f"opening the pull request failed: {redact(err).strip()}"
        _log(f"rescue delivery: {out.error}")
    else:
        out.pr_opened = True
        out.pr_url = (created or "").strip().splitlines()[-1] if created.strip() else ""

    try:
        post(
            f"🚚 {DELIVERED_TAG}: run {run_id}'s artifact {artifact} is now "
            f"`{out.branch}`{' → ' + out.pr_url if out.pr_url else ''}. The "
            f"commits are the build agent's; only the replay and the pull "
            f"request are this job's."
        )
    except Exception as exc:
        _log(f"rescue delivery: could not comment on {card} — {exc}")
    if draft and _number_of(out.pr_url):
        # The draft it already is; this tells a labeled card what it waits for.
        _hold_open_pull_request(card, _number_of(out.pr_url), out.branch, repo=repo,
                                token=token, run=run, workdir=workdir)
    return out


# --------------------------------------------------------------------------
# the follow-up run, build-run shape, when the card already has an open pull
# request (DRE-6868)
# --------------------------------------------------------------------------
def open_card_pull_requests(card: str, repo: str, token: str, *, run,
                            workdir: str) -> tuple[list[OpenPullRequest], str]:
    """(the card's open pull requests, error), newest first as `gh` lists them.

    The card's are the ones whose head is `agent/<CARD>-…` or `repair/<CARD>-…`
    — the build route's and the repair route's — whoever authored them, so the
    listing names no author. Only our own count (`card_pr.ours`). The state is checked here as well as asked for:
    a merged or closed pull request is not the work being up. An unreadable
    listing is an error, never an empty one (DRE-2034), and so is one that
    reached `_OPEN_PR_LIMIT`: what lies past the cut is unread.
    """
    import card_pr  # the one reading of whose a pull request is

    code, out, err = run(
        ["gh", "pr", "list", "--repo", repo, "--state", "open",
         "--json", "number,headRefName,state,url,isCrossRepository",
         "--limit", str(_OPEN_PR_LIMIT)],
        cwd=workdir, env=_gh_env(token),
    )
    if code != 0:
        why = (redact(err).strip().splitlines() or ["no reason given"])[-1]
        return [], f"could not read {card}'s open pull requests: {why[:_STDERR_LIMIT]}"
    try:
        rows = json.loads(out or "[]")
    except (ValueError, TypeError):
        rows = None
    if not isinstance(rows, list):
        return [], f"could not parse the open pull request listing for {card}"
    if len(rows) >= _OPEN_PR_LIMIT:
        return [], (f"the open pull request listing was truncated at "
                    f"{_OPEN_PR_LIMIT}, so {card}'s may be past the cut")
    head = re.compile(rf"(?:agent|repair)/{re.escape(card)}-")
    found = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        branch = str(row.get("headRefName") or "")
        if (str(row.get("state") or "").upper() != "OPEN"
                or not head.match(branch)
                or not _TARGET_SHAPES["branch"].fullmatch(branch)):
            continue
        try:
            if not card_pr.ours(row):
                continue
        except card_pr.PrLookupError as e:
            return [], f"could not read {card}'s open pull requests: {e}"
        found.append(OpenPullRequest(number=str(row.get("number") or ""),
                                     branch=branch, url=str(row.get("url") or "")))
    return found, ""


def _open_pr_receipt(outcome: str, pr: OpenPullRequest, *, card: str,
                     run_id: str, artifact: str) -> str:
    """The one `rescue-delivered` line for a card with an open pull request.

    `rescue-delivered`, because either way the work is up for review and the
    sweep's re-check must stop dispatching this delivery.
    """
    lead = f"🚚 {DELIVERED_TAG}: run {run_id}'s artifact {artifact}"
    where = f"pull request #{pr.number} on `{pr.branch}`"
    if outcome == OUTCOME_ALREADY_UP:
        return (
            f"{lead} is already up as {where}{' (' + pr.url + ')' if pr.url else ''}"
            f" — its commits carry the same patch ids, so no branch was pushed "
            f"and no pull request was opened."
        )
    return (
        f"{lead} is replayed onto `{pr.branch}`, the branch of pull request "
        f"#{pr.number}, already open for {card}, and pushed — no second pull "
        f"request was opened. The commits are the build agent's; only the "
        f"replay is this job's."
    )


def _deliver_beside_open_pull_requests(
    out: Delivery,
    card: str,
    open_prs: list[OpenPullRequest],
    *,
    base: str,
    run_id: str,
    artifact: str,
    workdir: str,
    run,
    post,
) -> Delivery:
    """The patch is replayed locally; the card has open pull requests.

    Each is compared with the replay by PATCH ID (`git cherry`), never by sha:
    the replay rewrote every committer, so the same work on the agent's own
    branch has other shas (DRE-6833, #997 and #998). One that carries every
    replayed commit means the work is already up — nothing is pushed or
    opened. Otherwise the commits it lacks are put on the newest one's branch
    and pushed, never forced, as a fix run's are (DRE-6349): one pull request
    per card.
    """
    def fail(error: str) -> Delivery:
        out.error = error
        _log(f"rescue delivery: {error}")
        return out

    code, replayed, err = run(["git", "-C", workdir, "rev-parse", "HEAD"])
    replayed = (replayed or "").strip()
    if code != 0 or not replayed:
        return fail(f"could not read the replayed head: {redact(err).strip()}")

    lacking = []
    for pr in open_prs:
        tracking = f"refs/remotes/origin/{pr.branch}"
        code, _, err = run(["git", "-C", workdir, "fetch", "origin",
                            f"+refs/heads/{pr.branch}:{tracking}"])
        if code != 0:
            return fail(f"could not fetch {pr.branch}: {redact(err).strip()}")
        code, listing, err = run(["git", "-C", workdir, "cherry", tracking,
                                  replayed, f"origin/{base}"])
        if code != 0:
            return fail(f"could not compare the replay with {pr.branch}: "
                        f"{redact(err).strip()}")
        lines = [line.split() for line in (listing or "").splitlines()
                 if line.strip()]
        if not lines:
            return fail(f"replaying {artifact} added no commit to compare")
        missing = [parts[1] for parts in lines
                   if parts[0] == "+" and len(parts) > 1]
        if not missing:
            out.branch = pr.branch
            out.pr_number = pr.number
            out.pr_url = pr.url
            return _open_pr_outcome(out, OUTCOME_ALREADY_UP, pr, card=card,
                                    run_id=run_id, artifact=artifact, post=post)
        lacking.append((pr, tracking, missing))

    pr, tracking, missing = lacking[0]
    out.branch = pr.branch
    out.pr_number = pr.number
    code, _, err = run(["git", "-C", workdir, "checkout", "-B", pr.branch,
                        tracking])
    if code != 0:
        return fail(f"could not check out {pr.branch}: {redact(err).strip()}")
    code, before, _ = run(["git", "-C", workdir, "rev-parse", "HEAD"])
    code, _, err = run(["git", "-C", workdir, "cherry-pick", *missing])
    if code != 0:
        run(["git", "-C", workdir, "cherry-pick", "--abort"])
        return fail(f"the replayed commits do not apply to {pr.branch}: "
                    f"{redact(err).strip()}")
    code, after, _ = run(["git", "-C", workdir, "rev-parse", "HEAD"])
    if code != 0 or _same_sha(after, before):
        return fail(f"replaying {artifact} added no commit to {pr.branch}, so "
                    f"there is nothing to push")
    # The SAME branch, never forced: had anything pushed since the fetch, the
    # remote refuses the push rather than this job overwriting it.
    code, _, err = run(["git", "-C", workdir, "push", "origin",
                        f"{pr.branch}:refs/heads/{pr.branch}"])
    if code != 0:
        return fail(f"pushing {pr.branch} failed: {redact(err).strip()}")
    out.pushed = True
    out.pr_url = pr.url
    return _open_pr_outcome(out, OUTCOME_ONTO_OPEN_PR, pr, card=card,
                            run_id=run_id, artifact=artifact, post=post)


def _open_pr_outcome(out: Delivery, outcome: str, pr: OpenPullRequest, *,
                     card: str, run_id: str, artifact: str, post) -> Delivery:
    out.outcome = outcome
    try:
        post(_open_pr_receipt(outcome, pr, card=card, run_id=run_id,
                              artifact=artifact))
    except Exception as exc:  # the receipt must not undo the outcome
        _log(f"rescue delivery: could not comment on {card} — {exc}")
    _log(f"rescue delivery: {outcome} — pull request #{pr.number} on {pr.branch}")
    return out


# --------------------------------------------------------------------------
# the follow-up run, fix-run shape: the artifact lands on the pull request's
# own branch (DRE-6349)
# --------------------------------------------------------------------------
def _same_sha(a: str, b: str) -> bool:
    """One commit named twice, tolerating an abbreviated side."""
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    if len(a) < 7 or len(b) < 7:
        return False
    return a.startswith(b) or b.startswith(a)


def _branch_pull_request(branch: str, repo: str, token: str, *, run,
                         workdir: str) -> tuple[str, str, str]:
    """(number, state, error) of the pull request on `branch`.

    Read with THIS job's token. `--state all`, so a pull request merged or
    closed since the run is seen as exactly that; when the branch has had more
    than one, an open one is the one that counts. An unreadable answer, and an
    empty one, are errors: a fix run's branch has a pull request by definition,
    and "could not tell" is never "go ahead" (DRE-2034).
    """
    import card_pr  # the one reading of whose a pull request is

    code, out, err = run(
        ["gh", "pr", "list", "--repo", repo, "--head", branch, "--state", "all",
         "--json", "number,state,headRefOid,isCrossRepository", "--limit", "30"],
        cwd=workdir, env=_gh_env(token),
    )
    if code != 0:
        why = (redact(err).strip().splitlines() or ["no reason given"])[-1]
        return "", "", f"could not read the pull request on {branch}: {why[:_STDERR_LIMIT]}"
    try:
        rows = card_pr.our_own([r for r in json.loads(out or "[]") if isinstance(r, dict)])
    except (ValueError, TypeError):
        return "", "", f"could not parse the pull request listing for {branch}"
    except card_pr.PrLookupError as e:
        return "", "", f"could not read the pull request on {branch}: {e}"
    if not rows:
        return "", "", f"no pull request found on {branch}"
    row = next((r for r in rows if str(r.get("state", "")).upper() == "OPEN"),
               rows[0])
    return str(row.get("number") or ""), str(row.get("state") or "").upper(), ""


def _fix_receipt(outcome: str, *, branch: str, pr_number: str, run_id: str,
                 artifact: str, target: Target, actual: str = "",
                 state: str = "") -> str:
    """The one `rescue-delivered` receipt a fix run's delivery posts."""
    pr = f"pull request #{pr_number}" if pr_number else "its pull request"
    lead = f"🚚 {DELIVERED_TAG}: run {run_id}'s artifact {artifact}"
    if outcome == OUTCOME_REPLAYED:
        return (
            f"{lead} is replayed onto `{branch}`, the branch of {pr}, and "
            f"pushed — no new pull request was opened. The commits are the "
            f"fix agent's; only the replay is this job's."
        )
    if outcome == OUTCOME_PR_CLOSED:
        return (
            f"{lead} was not delivered: {pr} on `{branch}` is "
            f"{state.lower() or 'not open'}, so nothing was replayed or pushed. "
            f"The work is still in artifact {artifact} on run {run_id} for a "
            f"person who wants it: `gh run download {run_id} --name {artifact}`."
        )
    if outcome == OUTCOME_ALREADY_THERE:
        return (
            f"{lead} is already there: `{branch}` ({pr}) is at {target.head}, "
            f"the run's own head, so nothing was applied or pushed."
        )
    return (
        f"{lead} was not replayed — the replay was skipped because the branch "
        f"moved: `{branch}` ({pr}) is at {actual}, which is neither the head "
        f"the run started from ({target.remote_head}) nor the head it finished "
        f"at ({target.head}). A later push redid or replaced the work, and "
        f"replaying a stale patch on top of it would duplicate it. The artifact "
        f"is still on run {run_id} for a person who wants it."
    )


def _deliver_to_branch(
    out: Delivery,
    card: str,
    target: Target,
    *,
    repo: str,
    run_id: str,
    patch_dir: str,
    token: str,
    artifact: str,
    workdir: str,
    run,
    post,
) -> Delivery:
    """Replay a fix run's patch onto its own pull request's branch.

    Asks before it acts, in the module docstring's order: the pull request's
    state, then the branch's head. Every answer it reaches is one receipt on
    the card and `out.outcome`; a question it could not answer, a replay that
    failed and a push that was refused leave `out.outcome` empty and say why
    in `out.error`, and post no `rescue-delivered` — that tag ends the sweep's
    interest in the card, and the work has not been delivered.
    """
    out.target = target
    out.branch = target.branch
    branch = target.branch

    def receipt(outcome: str, **kw) -> Delivery:
        out.outcome = outcome
        try:
            post(_fix_receipt(outcome, branch=branch, pr_number=out.pr_number,
                              run_id=run_id, artifact=artifact, target=target,
                              **kw))
        except Exception as exc:  # the receipt must not undo the outcome
            _log(f"rescue delivery: could not comment on {card} — {exc}")
        _log(f"rescue delivery: {outcome} on {branch}")
        return out

    def fail(error: str) -> Delivery:
        out.error = error
        _log(f"rescue delivery: {error}")
        return out

    # 1. The pull request's state, with this job's own token — before any git.
    number, state, error = _branch_pull_request(branch, repo, token, run=run,
                                                workdir=workdir)
    if error:
        return fail(error)
    out.pr_number = number
    if state in ("MERGED", "CLOSED"):
        return receipt(OUTCOME_PR_CLOSED, state=state)
    if state != "OPEN":
        return fail(f"the pull request on {branch} answered state "
                    f"{state or 'nothing'}, which is not an answer")

    # 2-4. The branch's head, as the remote holds it now.
    if token:
        push_rescue.repoint_git_credential(token, run=run, workdir=workdir)
    tracking = f"refs/remotes/origin/{branch}"
    code, _, err = run(["git", "-C", workdir, "fetch", "origin",
                        f"+refs/heads/{branch}:{tracking}"])
    if code != 0:
        return fail(f"could not fetch {branch}: {redact(err).strip()}")
    code, actual, err = run(["git", "-C", workdir, "rev-parse", "--verify",
                             f"{tracking}^{{commit}}"])
    actual = (actual or "").strip()
    if code != 0 or not actual:
        return fail(f"could not read the head of {branch}: {redact(err).strip()}")
    if _same_sha(actual, target.head):
        return receipt(OUTCOME_ALREADY_THERE)
    if not _same_sha(actual, target.remote_head):
        return receipt(OUTCOME_BRANCH_MOVED, actual=actual)

    patch = patch_file(patch_dir)
    if not patch:
        return fail(f"no .patch file in {patch_dir} — the artifact did not arrive")
    code, _, err = run(["git", "-C", workdir, "checkout", "-B", branch, tracking])
    if code != 0:
        return fail(f"could not check out {branch}: {redact(err).strip()}")
    error = _replay(patch, card=card, run_id=run_id, artifact=artifact,
                    am=["am", "-3", "--empty=keep"], prefix="fix", run=run,
                    workdir=workdir)
    if error:
        return fail(error)
    code, replayed, _ = run(["git", "-C", workdir, "rev-parse", "HEAD"])
    if code != 0 or _same_sha(replayed, actual):
        return fail(f"replaying {os.path.basename(patch)} added no commit to "
                    f"{branch}, so there is nothing to push")
    # The SAME branch, never forced: had anything pushed since the fetch, the
    # remote refuses the push rather than this job overwriting it.
    code, _, err = run(["git", "-C", workdir, "push", "origin",
                        f"{branch}:refs/heads/{branch}"])
    if code != 0:
        return fail(f"pushing {branch} failed: {redact(err).strip()}")
    out.pushed = True
    return receipt(OUTCOME_REPLAYED)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    h = sub.add_parser("handoff", help="say the push failed and dispatch the delivery")
    h.add_argument("--card", required=True)
    h.add_argument("--repo", required=True)
    h.add_argument("--run-id", required=True)
    h.add_argument("--artifact", default="")
    h.add_argument("--status", default="")
    h.add_argument("--mints", type=int, default=2)
    h.add_argument("--stderr", default="",
                   help="git's own refusal, quoted onto the card (redacted)")
    h.add_argument("--branch", default="",
                   help="a fix run's pull-request branch the work belongs on")

    a = sub.add_parser("apply", help="deliver a downloaded rescue patch")
    a.add_argument("--card", required=True)
    a.add_argument("--repo", required=True)
    a.add_argument("--run-id", required=True)
    a.add_argument("--patch-dir", required=True)
    a.add_argument("--artifact", default="")
    a.add_argument("--base", default="main")
    a.add_argument("--card-url", default="")
    a.add_argument("--workdir", default=".")

    args = parser.parse_args(argv)
    if args.command == "handoff":
        handoff(
            args.card, repo=args.repo, run_id=args.run_id,
            artifact=args.artifact or f"rescue-{args.card}.patch",
            status=args.status, mints=args.mints, stderr=args.stderr,
            branch=args.branch,
        )
        # ALWAYS 0, for push_rescue.py's reason: a red step here summons the
        # medic to re-run a run that already did the work. The card carries
        # the outcome, and the sweep re-checks it.
        return 0

    outcome = deliver(
        args.card, repo=args.repo, run_id=args.run_id,
        patch_dir=args.patch_dir, base=args.base,
        token=os.environ.get(push_rescue.TOKEN_ENV, "").strip(),
        card_url=args.card_url,
        artifact=args.artifact or f"rescue-{args.card}.patch",
        workdir=args.workdir,
    )
    # A fix run's delivery opens no pull request by design, so it has its own
    # rule: green when it reached one of its four answers, red when it could
    # not (an unread state, a failed replay or push) — the medic's one retry
    # asks again.
    if outcome.target is not None:
        if not outcome.outcome:
            print(f"rescue delivery FAILED: {outcome.error or 'no outcome'}")
            return 1
        print(f"rescue delivery: {outcome.outcome} on {outcome.branch}")
        return 0
    # This one DOES fail loudly: it is a job whose only purpose is the
    # delivery, so a delivery that did not happen must be red — the medic and
    # the next sweep are the retry, and a green run here would claim the work
    # shipped. A card whose work is already up as an open pull request, or now
    # is on one (DRE-6868), reached its answer: green.
    if outcome.outcome:
        print(f"rescue delivery: {outcome.outcome} — pull request "
              f"#{outcome.pr_number} on {outcome.branch}")
        return 0
    if not outcome.pr_opened and not outcome.pr_url:
        print(f"rescue delivery FAILED: {outcome.error or 'no pull request'}")
        return 1
    print(f"rescue delivery: {outcome.pr_url or 'the pull request'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
