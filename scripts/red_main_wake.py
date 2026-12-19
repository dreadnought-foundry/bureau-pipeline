#!/usr/bin/env python3
"""The sweep sends a pull request the red-main hold kept back to the gate once
the hold lifts (DRE-10737).

    python3 scripts/red_main_wake.py sweep --repo <owner/name>

In a `prelaunch` repo the merge gate holds every pull request but the repair
while `main` is red and its repair is in flight (DRE-10733,
`scripts/red_main_hold.py`). Nothing wakes a held pull request when that hold
lifts: the gate wakes on a pull request's own CI runs, comments and reviews,
never on `main`'s CI, and `reconcile._regate_reason` sends a pull request back
only when its newest critic verdict is APPROVE, and never sends one head a
third time. So a held pull request with a `REQUEST_CHANGES` review — which the
prelaunch rule merges over, with no fix coming — or with an APPROVE already
sent back twice during a long red would be stranded. This is the wake.

## What it does, in order

1. **The stage**, read by `scripts/release_stage.py read --repo` as a child
   process: the default branch's mark, the read the gate makes. Anything but
   `prelaunch` prints one line and acts on nothing.
2. **`main`**, read by `red_main_hold.read`, imported. `red` — the hold still
   stands — and `unknown` — nothing can be judged — print one line and act on
   nothing. `green` and `unrepaired` both mean the hold has lifted.
3. **The held pull requests.** Every open pull request, listed once with its
   comments. The listing carries only a thread's first 100 comments, so the
   threads that long are read whole by `reconcile._read_whole_threads`,
   imported: `gh pr view <n> --json comments`, the listing's own
   `author.login` / `body` / `createdAt` shape, the one
   `reconcile.is_qa_bot_comment` reads. A thread whose re-read failed comes
   back `reconcile.THREAD_UNREADABLE` and is sent nothing — its held note may
   be on the page that could not be read — and the next pass reads it again.
   A pull request is held when it is not a draft, its branch is one the gate
   evaluates (`reconcile.pipeline_owns`), and `red_main_hold.standing_hold`
   finds the newest red-main note the qa-bot wrote for its current head is a
   held note.
4. **Send it back**: one `gh workflow run <gate stub> -f pr_number=<n>` per
   held pull request, under `GH_DISPATCH_TOKEN` (`reconcile.gh_dispatch`), to
   the stub `reconcile.gate_workflow()` names. The wake posts nothing itself:
   the gate run it starts posts DRE-10733's lifted note, which ends the
   standing hold, so the next pass does not send it again. A run that never
   reached the note leaves the hold standing, and the next pass sends it once
   more.

It reads no critic verdict, no Verifier verdict and no regate receipt: a held
pull request goes back however its review stands, and the gate decides again
under the repo's stage.

Each pull request it keeps prints `red-main-wake: #<pr> sent — <why>` (or the
dispatch's failure), and the pass ends with
`red-main-wake: <stage>, main=<answer>, <n> held, <n> sent`.

## Failures

An unreadable listing acts on nothing and says so. A failed dispatch, or a
thread that could not be read whole, is printed and the rest are still sent.
Any of them makes the exit 1; `reconcile.yml` runs this step with
`continue-on-error: true`, so it never fails the sweep.

## Tokens

The stage and listing reads go out on `GH_TOKEN` (the sweep's App token, or
`GH_READ_TOKEN` through `reconcile.gh_read` when set). `main`'s Actions reads
and the dispatch ride `GH_DISPATCH_TOKEN`, the workflow token the calling stub
grants `actions: write`: the App token cannot read the Actions API, and a
`main` whose runs cannot be read reads `unknown`, which would wake nothing.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404 — fixed argv: our own stage reader
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import red_main_hold  # noqa: E402 — main's reader and the standing hold
import reconcile  # noqa: E402 — the listing seam, the whole-thread read, the gate stub

TAG = "red-main-wake"
PRELAUNCH = "prelaunch"
LISTING_LIMIT = "1000"
LISTING_FIELDS = "number,headRefName,headRefOid,isDraft,comments"
STAGE_READER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "release_stage.py")
STAGE_TIMEOUT = 120
#: The answers that mean the hold has lifted.
LIFTED = (red_main_hold.MAIN_GREEN, red_main_hold.MAIN_UNREPAIRED)


def _flat(text) -> str:
    return " ".join(str(text or "").split())


def read_stage(repo: str) -> tuple[str, str]:
    """`(stage, reason)`, as `release_stage.py read --repo` prints it. A reader
    that fails or prints no stage is `live`, the reader's own rule."""
    try:
        run = subprocess.run(  # nosec B603 — fixed argv, no shell
            [sys.executable, STAGE_READER, "read", "--repo", repo],
            capture_output=True, text=True, timeout=STAGE_TIMEOUT, check=False)
    except Exception as e:  # noqa: BLE001 — an unread stage is live
        return "live", f"the stage could not be read ({_flat(e)})"
    said = dict(line.split("=", 1) for line in (run.stdout or "").splitlines() if "=" in line)
    stage = said.get("stage")
    if run.returncode != 0 or not stage:
        why = _flat(run.stderr or run.stdout) or f"the reader exited {run.returncode}"
        return "live", f"the stage could not be read ({why})"
    return stage, said.get("reason") or ""


def read_main(repo: str) -> red_main_hold.MainState:
    """`red_main_hold.read` for the repo's default branch. A default branch
    that cannot be named is `unknown`, with the failure as its reason."""
    try:
        branch = reconcile.gh_read("api", f"repos/{repo}", "--jq", ".default_branch").strip()
    except Exception as e:  # noqa: BLE001 — unknown, never a guess
        return red_main_hold.MainState(
            red_main_hold.MAIN_UNKNOWN, "", "", red_main_hold.NO_REPAIR,
            f"the default branch of {repo} could not be read ({_flat(e)})")
    token = os.environ.get("GH_DISPATCH_TOKEN") or None
    return red_main_hold.read(repo, branch, actions_token=token)


def list_open(repo: str) -> list[dict]:
    """Every open pull request with its first page of comments. Raises when the
    listing cannot be read — never an empty answer for an unreadable one."""
    prs = json.loads(reconcile.gh_read(
        "pr", "list", "--repo", repo, "--state", "open", "--limit", LISTING_LIMIT,
        "--json", LISTING_FIELDS) or "[]")
    if not isinstance(prs, list):
        raise ValueError("the listing is not a list")
    return [p for p in prs if isinstance(p, dict)]


def sweep(repo: str) -> int:
    reconcile.REPO = repo
    stage, why = read_stage(repo)
    if stage != PRELAUNCH:
        print(f"{TAG}: the stage reads {stage}, so nothing is held to wake ({_flat(why)})")
        return 0

    state = read_main(repo)
    if state.main not in LIFTED:
        print(f"{TAG}: {stage}, main={state.main} — the hold "
              + ("still stands" if state.main == red_main_hold.MAIN_RED
                 else "cannot be judged")
              + f", so nothing was sent ({_flat(state.reason)})")
        return 0

    try:
        prs = list_open(repo)
    except Exception as e:  # noqa: BLE001 — an unreadable listing acts on nothing
        print(f"{TAG}: the open pull request listing could not be read, so nothing was "
              f"sent ({_flat(e)})")
        return 1

    candidates = [p for p in prs
                  if not p.get("isDraft") and reconcile.pipeline_owns(p.get("headRefName"))]
    reconcile._read_whole_threads(candidates, step=TAG)

    ok = True
    held = sent = 0
    for pr in candidates:
        number, head = pr.get("number"), pr.get("headRefOid") or ""
        if pr.get(reconcile.THREAD_UNREADABLE):
            print(f"{TAG}: #{number} skipped — its thread could not be read whole")
            ok = False
            continue
        sha12 = red_main_hold.standing_hold(pr.get("comments") or [], head,
                                            reconcile.is_qa_bot_comment)
        if sha12 is None:
            continue
        held += 1
        try:
            reconcile.gh_dispatch("workflow", "run", reconcile.gate_workflow(), "--repo", repo,
                                  "-f", f"pr_number={number}")
        except reconcile.ReconcileWriteError as e:
            print(f"{TAG}: #{number} failed — the gate could not be dispatched ({_flat(e)})")
            ok = False
            continue
        sent += 1
        print(f"{TAG}: #{number} sent — held @{head[:8]} while main was red at {sha12}, "
              f"and main now reads {state.main} at {(state.sha or '?')[:12]}")

    print(f"{TAG}: {stage}, main={state.main}, {held} held, {sent} sent")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sweep", help="send held pull requests back to the gate once "
                                     "the hold lifts")
    p.add_argument("--repo", required=True, help="owner/name — the step's REPO")
    args = parser.parse_args(argv)
    return sweep(args.repo)


if __name__ == "__main__":
    sys.exit(main())
