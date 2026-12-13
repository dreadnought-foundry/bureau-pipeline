#!/usr/bin/env python3
"""The CEO's yes to a delete question starts the same deploy, with no one else
acting (DRE-10155, epic DRE-10145).

THE GAP. The shared infrastructure deploy (DRE-10150) stops before a delete
and asks the CEO on a question card of its own (DRE-10165). That card carries
no buttons: every console outcome moves a card out of the two lanes read here
— `proceed` to the start lane, which is a build dispatch, `replan` to
Planning, `close` to Canceled — so a clicked yes would never be seen. He answers by
typing `deploy` or `hold`, and his words move nothing. Something has to read
them. This is that step of the reconcile sweep, every 15 minutes.

THE READ, AND ONLY WHERE A SURFACE DECLARES `infra`. The caller's own
`.github/bureau/release.json`, from the sweep's checkout, is read first, which
costs no Linear read. With no surface declaring `infra` the step prints
`infra-approval: no infra surface — nothing read` and stops. Otherwise it
makes ONE board read, `door_reads.board(["Green Light", "Queued"],
scope="repo", …)` — the door serves it, and only with the door off does
`door_reads` fall back to its one Linear copy — and keeps the cards labeled
`repo:<repo>` whose title opens `infra_question.title_prefix(<repo>,
<surface>)` for a surface that declares `infra`. The deferral card, a notice
titled `<repo>: <surface> release deferred — …`, is never kept. Each kept card
is read by `infra_question.parse(node, viewer=linear_ops.viewer_id())` off the
comments the board read already carries, so there is no read per card; the
viewer, who the pipeline's own key is, is read once and only when a card was
kept. There is no title-prefix read here. The board read carries each card's
newest 50 comments, so a card whose window is not its whole thread
(`linear_ops.window_is_partial`) is not parsed and nothing is decided on it:
his answer, or the receipt it asks after, may lie beyond the window. It is
named in a warning and counted `unread`, never `waiting`, and the other cards
are still decided.

WHAT IT DOES WITH EACH QUESTION, IN THIS ORDER.

  * Superseded (an `↪️ infra-delete-superseded:` comment): moved to Canceled.
    That comment is the reason, and nothing is added.
  * Held (answered `hold`, or unanswered and in Queued, where the relay's lane
    guard returns a card he closed): moved to Canceled, then one
    `⏸️ infra-delete-held:` comment saying nothing was deleted and how he
    reverses it.
  * Answered `deploy`, with no `🚀 infra-deploy-dispatched:` receipt by the
    pipeline's own key newer than the answer: the caller's `infra-deploy.yml`
    is dispatched on the default branch with `surface` and `sha` set to the
    question's current commit (`Question.sha`), through the train's own
    `release_train.dispatch_infra_deploy`, then the receipt is posted. The
    card stays where it is: the deploy closes it Done when it releases.
  * Answered `deploy`, with a newer receipt: nothing, whatever became of that
    run. A yes is started once. Every retry at a commit is the release
    train's (DRE-10151), decided by `infra_deploy.run_state` (DRE-10150), so
    the two never both start one. A second `deploy` newer than the receipt
    starts one more.
  * Anything else — unanswered in Green Light, or released and waiting for
    the deploy to close it — waits.

Canceled is written only from the lane the card was read in
(`linear_ops.cmd_state(…, expect=(<lane>,))`), and no path here writes any
other lane. The step decides nothing about deploying: the deploy re-reads the
answer itself before it applies (`infra_question.find`).

ONE LINE PER PASS. `infra-approval: no infra surface — nothing read`, or
`infra-approval: <n> question(s) — <k> dispatched, <h> held, <s> superseded,
<w> waiting, <u> unread`, or `infra-approval: read failed — <why>`. A write
that fails, or a card left unread, is one `infra-approval: warning — …` line.
Nothing here fails the sweep.

VENDOR PREMORTEM (standards/vendor-boundaries.md). Q1: the dispatch goes out
on the workflow token the sweep already dispatches with (`GH_TOKEN` is set to
it in this step); the deploy stub has no actor gate. Q2: the caller's store,
as for the sweep's other dispatches; the board read uses the sweep's read-door
identity. Q3: a receipt newer than the answer makes a re-run or a second pass
a no-op; a door answer older than `bureau_read.BOARD_MAX_AGE` is refused by
`door_reads`, never read as an empty board. Q4: the inputs are strings. Q5: a
crash between the dispatch and the receipt can start a second run on the next
pass; the deploy's concurrency group queues it, and its gate finds the tag the
first cut and refuses, so nothing is applied twice. A crash between a Canceled
write and its comment leaves a Canceled card the next pass no longer reads;
the superseded comment is already on it, and for a held card his `hold` is.

CLI:

    python3 scripts/infra_approval.py [--file .github/bureau/release.json]

reading `REPO`, `REPO_SLUG` and `DEFAULT_BRANCH` from the environment.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bureau_read  # noqa: E402
import door_reads  # noqa: E402 — the read door, its one Linear copy behind it
import infra_question  # noqa: E402 — the question card's reader (DRE-10165)
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import release_train  # noqa: E402 — the release.json reader and the dispatch

#: Every line this step prints opens with this.
TAG = "infra-approval:"

#: The two lanes a question card waits in: Green Light, and Queued, where the
#: relay's lane guard returns a card the CEO closed.
LANES = (infra_question.QUESTION_LANE, "Queued")
#: The one lane this step writes.
CANCELED_LANE = "Canceled"

#: The two acts this step posts (`config/pipeline-acts.json`). The adopted
#: tags stand here because an adopted tag is read off the file that emits it.
DISPATCH_ACT = "infra-deploy-dispatch"
DISPATCHED_TAG = "infra-deploy-dispatched"
HOLD_ACT = "infra-delete-hold"
HELD_TAG = "infra-delete-held"
DISPATCHED_OPENER = "🚀 infra-deploy-dispatched:"
HELD_OPENER = "⏸️ infra-delete-held:"


def dispatch(repo: str, ref: str, *, surface: str, sha: str) -> str | None:
    """The caller's `infra-deploy.yml`, dispatched once on `ref` — the
    train's own function, so the two start the same deploy the same way."""
    return release_train.dispatch_infra_deploy(repo, ref, surface=surface, sha=sha)


def _why(error: BaseException) -> str:
    return " ".join(f"{type(error).__name__}: {error}".split())


def infra_surfaces(data: dict) -> list[str]:
    """The surfaces whose release.json entry declares an `infra` script."""
    return [name for name, entry in release_train.surfaces(data).items() if entry.infra]


def _labels(node: dict) -> set[str]:
    labels = node.get("labels")
    nodes = labels.get("nodes") if isinstance(labels, dict) else labels
    return {(n or {}).get("name") for n in (nodes or []) if isinstance(n, dict)}


def _lane(node: dict) -> str:
    state = node.get("state")
    return (state.get("name") if isinstance(state, dict) else state) or ""


def _questions_on(nodes: list[dict], *, slug: str, surfaces: list[str]) -> list[dict]:
    """The repo's question cards for a surface that declares `infra`, in one
    of the two lanes. A deferral card's title opens otherwise and is never
    kept."""
    prefixes = [infra_question.title_prefix(slug, surface) for surface in surfaces]
    return [node for node in nodes or []
            if f"repo:{slug}" in _labels(node)
            and _lane(node) in LANES
            and any((node.get("title") or "").startswith(p) for p in prefixes)]


def _receipted_after(node: dict, *, viewer: str, since: str) -> bool:
    """A `🚀 infra-deploy-dispatched:` receipt the pipeline's own key wrote
    after `since` — the deploy this answer asked for is already started."""
    for comment in infra_question._thread(node):
        if (infra_question._opens(comment.get("body"), DISPATCHED_OPENER)
                and (comment.get("user") or {}).get("id") == viewer
                and (comment.get("createdAt") or "") > since):
            return True
    return False


def _dispatched_detail(question, url: str) -> str:
    short = question.sha[:7]
    return (f"{DISPATCHED_OPENER} fingerprint={question.fingerprint} · at {short}\n\n"
            f"The CEO answered deploy, so the {question.surface} infrastructure "
            f"deploy has started at {short}, with these deletes: {url}\n\n"
            "No one needs to do anything. This card closes by itself once the "
            "release is out, and a deploy that fails says so here.")


def _held_detail(question) -> str:
    short = question.sha[:7]
    return (f"{HELD_OPENER} {question.surface} at {short}\n\n"
            "Nothing was deleted. The CEO held this release, so it stays held "
            "until its code changes. To reverse this, move this card back to "
            "Green Light and answer deploy.")


class _Tally:
    def __init__(self):
        self.questions = self.dispatched = self.held = self.superseded = 0
        self.waiting = self.unread = 0

    def line(self) -> str:
        return (f"{TAG} {self.questions} question(s) — {self.dispatched} dispatched, "
                f"{self.held} held, {self.superseded} superseded, {self.waiting} waiting, "
                f"{self.unread} unread")


def run(*, repo: str, slug: str, data_path, branch: str | Callable[[], str],
        out=print) -> int:
    """One pass. Always 0: a failure is a line, never a red sweep. `branch`
    is the default branch, or a function that reads it, called only when a
    deploy is to be dispatched."""
    def warn(said: str) -> None:
        out(f"{TAG} warning — {said}")

    try:
        surfaces = infra_surfaces(release_train.load(data_path))
    except Exception as error:  # noqa: BLE001 — a notice never fails the sweep
        out(f"{TAG} read failed — {data_path} could not be read ({_why(error)})")
        return 0
    if not surfaces:
        out(f"{TAG} no infra surface — nothing read")
        return 0
    try:
        nodes = _questions_on(
            door_reads.board(list(LANES), scope="repo", max_age=bureau_read.BOARD_MAX_AGE),
            slug=slug, surfaces=surfaces)
        viewer = linear_ops.viewer_id() if nodes else None
        if nodes and not viewer:
            raise linear_ops.LinearError(
                "the pipeline's own Linear id could not be read, so its receipts "
                "and the console's answers cannot be told apart")
        # A card whose newest-50 window is not its whole thread is never
        # parsed: his answer, or the receipt it asks after, may lie beyond it.
        partial, whole = [], []
        for node in nodes:
            (partial if linear_ops.window_is_partial(node.get("comments")) else whole).append(node)
        read = [(node, infra_question.parse(node, viewer=viewer)) for node in whole]
    except Exception as error:  # noqa: BLE001 — a notice never fails the sweep
        out(f"{TAG} read failed — {_why(error)}")
        return 0

    tally = _Tally()
    for node in partial:
        tally.questions += 1
        tally.unread += 1
        warn(f"{node.get('identifier')}: its whole thread could not be read, so it "
             "was not decided")
    for node, question in read:
        if question is None:
            continue
        tally.questions += 1
        card = question.card
        try:
            if question.superseded:
                if linear_ops.cmd_state(card, CANCELED_LANE, expect=(question.lane,)):
                    tally.superseded += 1
                else:
                    warn(f"{card} was not moved to {CANCELED_LANE}: it left "
                         f"{question.lane} since it was read")
                continue
            if question.held:
                if not linear_ops.cmd_state(card, CANCELED_LANE, expect=(question.lane,)):
                    warn(f"{card} was not moved to {CANCELED_LANE}: it left "
                         f"{question.lane} since it was read")
                    continue
                tally.held += 1
                failed = linear_ops.cmd_comment(
                    card, pipeline_act.receipt(HOLD_ACT, _held_detail(question)))
                if failed:
                    warn(f"{card} was canceled, and took no held comment: {failed}")
                continue
            if (question.answer != infra_question.DEPLOY or question.released
                    or _receipted_after(node, viewer=viewer,
                                        since=question.answered_at or "")):
                tally.waiting += 1
                continue
            if not question.sha:
                tally.waiting += 1
                warn(f"{card} names no commit, so no deploy was started")
                continue
            ref = branch() if callable(branch) else branch
            try:
                url = dispatch(repo, ref, surface=question.surface, sha=question.sha)
            except Exception as error:  # noqa: BLE001 — the next pass tries again
                tally.waiting += 1
                warn(f"{card}: the {question.surface} deploy at {question.sha[:7]} was "
                     f"not started, and the next pass tries again — {_why(error)}")
                continue
            tally.dispatched += 1
            url = url or (f"https://github.com/{repo}/actions/workflows/"
                          f"{release_train.INFRA_STUB}")
            failed = linear_ops.cmd_comment(
                card, pipeline_act.receipt(DISPATCH_ACT, _dispatched_detail(question, url)))
            if failed:
                warn(f"{card}: the deploy started ({url}), and its receipt was not "
                     f"posted: {failed}")
        except Exception as error:  # noqa: BLE001 — one card never stops the pass
            warn(f"{card}: {_why(error)}")
    out(tally.line())
    return 0


def default_branch(repo: str) -> str:
    """`DEFAULT_BRANCH`, else the repository's own answer."""
    named = (os.environ.get("DEFAULT_BRANCH") or "").strip()
    if named:
        return named
    done = subprocess.run(["gh", "api", f"repos/{repo}", "--jq", ".default_branch"],
                          capture_output=True, text=True)
    if done.returncode != 0 or not done.stdout.strip():
        raise RuntimeError(f"the default branch could not be read: {done.stderr.strip()}")
    return done.stdout.strip()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--file", default=release_train.DATA_PATH)
    args = parser.parse_args(argv)
    try:
        repo = os.environ.get("REPO") or ""
        slug = (os.environ.get("REPO_SLUG") or repo.rsplit("/", 1)[-1]).lower()
        if not repo:
            print(f"{TAG} read failed — REPO is not set")
            return 0
        return run(repo=repo, slug=slug, data_path=Path(args.file),
                   branch=lambda: default_branch(repo))
    finally:
        print(linear_ops.budget_line())


if __name__ == "__main__":
    sys.exit(main())
