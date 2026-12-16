#!/usr/bin/env python3
"""A held release deploys its own infrastructure change from GitHub Actions,
and a delete stops for one question (DRE-10150, epic DRE-10145).

THE GAP. A surface whose release changes infrastructure was deployed from a
person's Mac. The shared reusable workflow `.github/workflows/infra-deploy.yml`
deploys one surface at one commit instead, under the caller's own
infrastructure deploy role, assumed through OIDC in the caller's
`infra-deploy` GitHub Environment (DRE-10149). This module is its driver, and
`standards/infra-deploy.md` is what a product repo owes it.

THE GATES, THE TRAIN'S OWN, IN ORDER (`gate`). Each read goes through
`scripts/release_train.py`'s own functions, never a copy:

  1. The commit is newer than the surface's newest tag
     (`release_train.newest_tag`, `release_train.tag_contains`), on the
     default branch's first-parent line (`release_train.candidates`, within
     the train's `WALK_BOUND`), and green at its SHA
     (`release_train.fetch_checks`). That newest tag, or `none`, is the run's
     BASE: the release this commit would ship after, which scopes any
     question the run asks (DRE-10165).
  2. The surface's release.json entry declares `"infra": {"script": …}`.

A refusal prints one `infra-deploy: [<surface>] refused — <why>` line, exits
non-zero and posts no comment. It is made before the role is assumed: the
workflow's `gate` step runs this, its role step runs only after the gate
passed, and its `deploy` step runs `deploy` below under that role.

THE DEPLOY (`deploy`). The infra script plans every change set into one
directory (`--plan <dir>`), executing nothing, nested stacks' included;
`infra_stop_rule.classify` (DRE-10147) reads them.

  * PROCEED: the infra script applies exactly that directory (`--apply
    <dir>`), the tag it cut is verified with the train's checks
    (`verify_tag`), the release's three records are written as the train
    writes them, the open deferral card closes under `Released as <tag>`
    (`release_deferral.close_deferral`), and `infra_question.close_released`
    supersedes any question still open on the surface (`applied=None`).
  * STOP: nothing is applied. `ask_on_stop` files the question on a Green
    Light card of its own, or finds the one already asked for this surface,
    base and fingerprint (DRE-10165) — never on the deferral card, which is a
    notice (lane contract kind (g)). When a deferral card is open it gets ONE
    `🛑 infra-deploy-asked:` comment per question card. Then
    `infra_question.find` reads his answer: `deploy` applies at this run's
    commit and closes the question under `Released as <tag>` once the tag
    verifies, which spends the yes, because the tag moves the base; a held
    question (answered `hold`, or out of Green Light with no answer) prints
    the held line; no answer prints the stop line. All three exit 0: a stop is
    a decision, not a failure.
  * NOTHING TO APPLY: the plan wrote no change set, because CloudFormation had
    nothing to change. It prints the `nothing to apply` line and exits 0 with
    nothing applied, no tag cut, no question and no comment.
  * FAILURE: a failed plan, a plan the stop rule cannot read (a stop naming no
    stack, logical id and type — `failed at read`, its `infra-change: stop`
    line as what failed, no question asked), a failed apply, or a tag that
    fails the train's check exits non-zero after ONE `❌ infra-deploy-failed:` comment on the
    open deferral card — or, with none open, on the repo's open
    `RELEASE ROLLED BACK:` / `RELEASE BROKEN:` card — and, when the run was
    applying on the CEO's yes, on his question card too. Its try number comes
    from `run_state`, so it is the count the train retries on. The comment's
    "Production" line is one of four. A failed plan or read applied nothing.
    An apply whose `infra-apply-failed:` line names any step but `rollback`
    restored everything it changed (standards/infra-deploy.md section 2, "What
    the rollback restores"), so every stack and every part of the release are
    as they were, and only a database migration that ran stays applied, as on
    a hand deploy. One naming `rollback` did not restore everything — a stack
    the stop rule would not let it put back, or a restore that failed — so
    production may be partly changed and the operator reads the run. An apply
    that printed no such line leaves it unknown. A tag the train's check
    refuses, or one not on `origin` (`tag-not-pushed`), is an applied change
    with no release recorded. An `origin` that cannot be read after
    `ORIGIN_READS` tries (`tag-origin-unread`) is that too, and the line says
    whether the tag reached it is not known, never that it is absent; "Who
    acts next" is then the operator, now. A refused plan quotes the plan mode's own
    `infra-apply-failed:` line; when it also printed an `infra-needs:` line —
    `code-change` or `operator`, for a refusal retrying at a later commit
    cannot clear — "Who acts next" names the operator and quotes it on every
    try, where it would otherwise say nobody acts yet.

THE RETRY RULE (`run_state`). One pure function, which the train (DRE-10151)
calls to decide whether to start a deploy again at a commit and this driver
calls for its try number, so the two can never count differently. The sweep
(DRE-10155) starts a yes once and never retries.

NO COMMENT SENDS ANYONE TO DEPLOY BY HAND. While this path owns a surface, a
hand deploy would change the stacks the automatic deploy is changing. After a
failed rollback the operator is told to read the linked run. The one exception
is the infra script's own `infra-needs: operator` line naming a hand step:
plan mode then applied nothing, and the comment passes on the script's words.

THE RECORDS. The train writes a release's `whats-new.json`, its Linear release
and its decision message from `release_train._cmd_release`'s hooks, which this
driver cannot call. So once a tag verifies it makes the same three calls in
the same order with the same arguments. None raises past here and none
changes the run's decision or exit: each failure is one printed line.

VENDOR PREMORTEM (standards/vendor-boundaries.md). Q1: the train or the sweep
dispatches the caller's stub as `github-actions` or the worker App; nothing
here gates on the actor. Q2: the Linear key and the App pair come from the
caller's secrets through the stub; the role is the caller's own, assumable
only in its `infra-deploy` environment. Q3: GitHub keeps one pending run per
concurrency group, so a train lap queued behind a pending deploy cancels it;
`run_state` never counts a `cancelled` run as a try. The tag read on `origin`
(`git ls-remote`, DRE-10461) is a read, so asking again changes nothing on
GitHub: it is asked up to `ORIGIN_READS` times, `ORIGIN_READ_PAUSES` apart,
before the answer is "not known". A credential that has expired — the
tag-push token lives one hour and the job may run near its cap — fails every
try alike, and that is why "not known" is its own refusal
(`tag-origin-unread`) and never `tag-not-pushed`. Q4: `workflow_dispatch`
inputs are strings. Q5: a crash before the apply changes nothing; a crash
during it is the infra script's rollback; the question is found again by its
surface, base and fingerprint, so a re-run in the same release never asks
twice. A refusal at the tag comes after the apply succeeded, so the change is
live and no records are written: the second try's plan holds no change set,
and it ends green on `nothing to apply` with no tag, no records and no
comment, the deferral card still open. No run recovers that release's
record by itself, so every refusal at the tag names the operator, now, on
every try: they read the run, and `whats_new_release.py publish` writes the
release's `whats-new.json` by hand; its Linear release and decision message
are not written again.

CLI:

    python3 scripts/infra_deploy.py --repo <owner/name> gate \\
        --surface <name> --sha <sha> [--branch main] [--file <release.json>]
    python3 scripts/infra_deploy.py --repo <owner/name> deploy \\
        --surface <name> --sha <sha> --base <tag|none> [--branch main]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import infra_question  # noqa: E402 — the delete question's own card (DRE-10165)
import infra_stop_rule  # noqa: E402 — what stops for a person (DRE-10147)
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import release_decision  # noqa: E402 — the decision message (DRE-4771)
import release_deferral  # noqa: E402 — the deferral card (DRE-5235)
import release_linear  # noqa: E402 — the Linear release (DRE-3854)
import release_train  # noqa: E402 — the train's gates and tag check
import whats_new_release  # noqa: E402 — the release's whats-new.json (DRE-5516)

#: Every decision line opens with this (`config/proof-reach.json`).
TAG = "infra-deploy:"

#: The two acts this driver posts (`config/pipeline-acts.json`).
ASK_ACT = "infra-deploy-ask"
FAILURE_ACT = "infra-deploy-failure"
ASKED_OPENER = "🛑 infra-deploy-asked:"
FAILED_OPENER = "❌ infra-deploy-failed:"

#: The tries the train makes at one commit (DRE-10151).
TRIES = 2
#: `run_state`'s three answers.
STARTED, DISPATCH, NOT_RETRIED = "started", "dispatch", "not-retried"
#: Conclusions that are never a try.
_NOT_A_TRY = ("success", "cancelled", "skipped")

#: The caller's stub — the same file name as this reusable workflow.
STUB_WORKFLOW = "infra-deploy.yml"

#: The infra script's one failure line, and the step that says its rollback
#: itself failed.
APPLY_FAILED = "infra-apply-failed:"
ROLLBACK_STEP = "rollback"

#: The plan mode's one more line for a refusal retrying cannot clear, and the
#: two words it may carry (DRE-10461).
NEEDS = "infra-needs:"
NEEDS_CODE_CHANGE = "code-change"
NEEDS_OPERATOR = "operator"

#: The tag check's refusal when `origin` could not be read (DRE-10461).
TAG_ORIGIN_UNREAD = "tag-origin-unread"

#: What production is after each kind of failure.
_NOTHING_APPLIED = "Nothing was applied, so production is as it was."
_ROLLED_BACK = ("The change was rolled back: every stack and every part of the "
                "release are as they were. A database migration that ran stays "
                "applied, as on a hand deploy.")
_ROLLBACK_FAILED = ("Not as it was: the rollback did not restore everything, so "
                    "production may be partly changed.")
_NOT_KNOWN = ("The infra script printed no failure line, so whether it rolled "
              "back is not known.")
_APPLIED_UNTAGGED = ("The change was applied, but the release tag failed the "
                     "train's tag check, so the release is not recorded.")
_TAG_NOT_KNOWN = ("The change was applied and the release tag was cut, but origin "
                  "could not be read, so whether the tag reached it is not known, and "
                  "the release is not recorded.")

#: How many times the tag is read on `origin`, and the pauses between the
#: reads, before the answer is "not known" (DRE-10461). A read changes
#: nothing on GitHub, so asking again is safe.
ORIGIN_READS = 3
ORIGIN_READ_PAUSES = (2.0, 5.0)


# --------------------------------------------------------------------------- #
# the retry rule                                                               #
# --------------------------------------------------------------------------- #


class RunState(NamedTuple):
    """What the runs at one commit say: whether a deploy is `started`, owed
    a `dispatch`, or `not-retried`, how many tries failed, and the newest
    run's link."""

    action: str
    failed: int
    newest_url: str | None


def run_state(runs: list[dict]) -> RunState:
    """The one retry rule, pure: no read. `runs` are the caller's runs titled
    exactly `Infra deploy <surface> at <sha>`, each with `status`,
    `conclusion`, `created_at` and `html_url`, read newest first:

      1. a run not `completed` → `started`;
      2. the newest run concluded `success` → `started` (it released, or it
         stopped and asked, and the CEO's yes is the sweep's to start);
      3. otherwise `failed` counts the runs newer than the newest `success`
         run (all of them, with none) that concluded anything but `success`,
         `cancelled` or `skipped`: under `TRIES` → `dispatch`, else
         `not-retried`."""
    ordered = sorted(runs or [], key=lambda r: r.get("created_at") or "", reverse=True)
    newest_url = (ordered[0].get("html_url") or None) if ordered else None
    failed = 0
    for run in ordered:
        if run.get("status") != "completed":
            continue
        if run.get("conclusion") == "success":
            break
        if run.get("conclusion") not in _NOT_A_TRY:
            failed += 1
    if any(run.get("status") != "completed" for run in ordered):
        return RunState(STARTED, failed, newest_url)
    if ordered and ordered[0].get("conclusion") == "success":
        return RunState(STARTED, failed, newest_url)
    return RunState(DISPATCH if failed < TRIES else NOT_RETRIED, failed, newest_url)


def run_title(surface: str, sha: str) -> str:
    """The stub's `run-name`, which the train and this driver find runs by."""
    return f"Infra deploy {surface} at {sha}"


def read_runs(repo: str, title: str) -> list[dict]:
    """The caller's newest hundred runs of its stub titled exactly `title`.
    Raises RuntimeError on a read that failed."""
    done = subprocess.run(
        ["gh", "api", f"repos/{repo}/actions/workflows/{STUB_WORKFLOW}/runs?per_page=100",
         "--jq", ".workflow_runs[] | {id, status, conclusion, created_at, html_url, "
                 "display_title}"],
        capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"gh could not read the {STUB_WORKFLOW} runs: {done.stderr.strip()}")
    rows = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
    return [row for row in rows if row.get("display_title") == title]


# --------------------------------------------------------------------------- #
# the gates                                                                    #
# --------------------------------------------------------------------------- #


class Gate(NamedTuple):
    """The gates' answer: passed or not, and the run's base (the surface's
    newest tag, or None before its first)."""

    ok: bool
    base: str | None
    reason: str = ""


def infra_script(entry) -> str | None:
    """The surface's declared `infra.script`, or None."""
    infra = entry.get("infra") if isinstance(entry, dict) else None
    script = infra.get("script") if isinstance(infra, dict) else None
    return script.strip() if isinstance(script, str) and script.strip() else None


def _line(surface: str, said: str) -> str:
    return f"{TAG} [{surface}] {said}"


def _branch_head(repo_root, branch: str) -> str:
    """The default branch's tip on `origin` now. The checkout stays where it
    is: the infra script runs at the commit it was handed."""
    ref = f"refs/remotes/origin/{branch}"
    release_train._git(repo_root, "fetch", "--quiet", "--no-tags", "origin",
                       f"+refs/heads/{branch}:{ref}")
    return release_train._git(repo_root, "rev-parse", "--verify", f"{ref}^{{commit}}")


def gate(*, repo: str, surface: str, sha: str, repo_root, branch: str, data: dict,
         out=print, bound: int = release_train.WALK_BOUND) -> Gate:
    """The train's gates, in its order, before any role is assumed."""
    def refuse(why: str) -> Gate:
        out(_line(surface, f"refused — {why}"))
        return Gate(False, None, why)

    entry = (data.get("surfaces") or {}).get(surface) if isinstance(data, dict) else None
    if not isinstance(entry, dict):
        return refuse(f"release.json declares no surface {surface!r}")
    declared = release_train.surface(surface, entry)
    try:
        sha = release_train._git(repo_root, "rev-parse", "--verify", f"{sha}^{{commit}}")
        base, _ = release_train.newest_tag(repo_root, declared.tag_series)
        if base and release_train.tag_contains(repo_root, base, sha):
            return refuse(f"{sha[:7]} is already contained in {base}, the surface's "
                          "newest tag")
        head = _branch_head(repo_root, branch)
        line, _ = release_train.candidates(repo_root, head, base, bound)
        if sha not in line:
            after = f"newer than {base}" if base else "on it"
            return refuse(f"{sha[:7]} is not on {branch}'s first-parent line among the "
                          f"newest {bound} commits {after}")
        checks = release_train.fetch_checks(repo, sha)
    except RuntimeError as err:
        return refuse(f"the commit could not be read — {' '.join(str(err).split())}")
    if checks.state != "green":
        return refuse(f"{sha[:7]} is not green at its SHA ({checks.state}: {checks.detail})")
    if infra_script(entry) is None:
        return refuse("its release.json entry declares no `infra` script")
    return Gate(True, base)


# --------------------------------------------------------------------------- #
# the question                                                                 #
# --------------------------------------------------------------------------- #


def _descends(repo_root):
    """`descends(newer, older)`: `newer` is a later commit of the branch than
    `older` — what `infra_question` moves a card forward on."""
    def descends(newer: str, older: str) -> bool:
        if not newer or not older or newer == older:
            return False
        done = subprocess.run(["git", "-C", str(repo_root), "merge-base", "--is-ancestor",
                               older, newer], capture_output=True, text=True)
        return done.returncode == 0
    return descends


def ask_on_stop(*, repo: str, surface: str, base: str | None, sha: str, stops,
                run_url: str, repo_root) -> str:
    """The one place the driver asks: the question on a Green Light card of
    its own, filed or found for this surface, base and fingerprint, with the
    stop rule's recommendation. Returns the question card. Raises on a
    Linear failure, or on a stop nobody can name."""
    stops = list(stops)
    return infra_question.ask(
        repo=repo, surface=surface, base=base, sha=sha,
        fingerprint=infra_stop_rule.fingerprint(stops), stops=stops,
        recommendation=infra_stop_rule.recommend(stops), run_url=run_url,
        descends=_descends(repo_root))


def _post(card: str, act: str, detail: str) -> None:
    """One act's comment, composed through `pipeline_act.receipt`."""
    failed = linear_ops.cmd_comment(card, pipeline_act.receipt(act, detail))
    if failed:
        raise linear_ops.LinearError(f"{card} took no comment: {failed}")


def _why(error: BaseException) -> str:
    return " ".join(f"{type(error).__name__}: {error}".split())


def _open_deferral(key: str, surface: str) -> dict | None:
    return linear_ops.find_open_prefix(release_deferral.title_prefix(key, surface))


def _note_asked(*, key: str, surface: str, sha: str, card: str, out) -> None:
    """One `🛑 infra-deploy-asked:` comment on the open deferral card, once
    per question card. With none open, nothing. Never raises."""
    try:
        deferral = _open_deferral(key, surface)
        if deferral is None:
            return
        named = f"— {card}"
        for node in linear_ops.window_nodes(deferral.get("comments")):
            first = (node.get("body") or "").lstrip().split("\n", 1)[0].rstrip()
            if first.startswith(ASKED_OPENER) and first.endswith(named):
                return
        _post(deferral["identifier"], ASK_ACT, (
            f"{ASKED_OPENER} {surface} at {sha[:7]} {named}\n\n"
            f"The {surface} infrastructure deploy stopped at {sha[:7]}, because a "
            "change would delete or replace something, and nothing was applied. "
            f"The CEO's question is on {card}, and the deploy goes ahead only on "
            "his answer there."))
    except Exception as error:  # noqa: BLE001 — a notice never fails a run
        out(_line(surface, f"WARNING the asked comment was not posted ({_why(error)}) "
                           "— the question itself is asked"))


def _pt(answered_at: str | None) -> str:
    try:
        when = datetime.fromisoformat((answered_at or "").replace("Z", "+00:00"))
    except ValueError:
        return "an unread time"
    return when.astimezone(release_train.PT).strftime("%Y-%m-%d %H:%M")


# --------------------------------------------------------------------------- #
# the infra script, the tag and the records                                    #
# --------------------------------------------------------------------------- #


def _run_script(*, repo_root, script: str, surface: str, mode: str, plan_dir: Path,
                sha: str, env, out) -> tuple[int, list[str]]:
    """`bash <script> --surface <name> <mode> <dir>`, with `RELEASE_SHA` in
    its environment, as the train runs a surface script."""
    done = subprocess.run(
        ["bash", str(Path(repo_root) / script), "--surface", surface, mode, str(plan_dir)],
        cwd=str(repo_root), text=True, capture_output=True,
        env=release_train.script_env(env, sha=sha, surface_name=surface))
    lines = (done.stdout or "").splitlines() + (done.stderr or "").splitlines()
    for line in lines:
        out(f"[{surface}] {line}")
    return done.returncode, lines


def _apply_failure(lines: list[str]) -> tuple[str | None, str | None]:
    """(step, the line) off the infra script's `infra-apply-failed:` line."""
    for line in reversed(lines):
        text = line.strip()
        if text.startswith(APPLY_FAILED):
            rest = text[len(APPLY_FAILED):].strip()
            step = rest.split(" — ", 1)[0].strip() or None
            return step, text
    return None, None


def _plan_needs(lines: list[str]) -> tuple[str, str] | None:
    """(word, text) off the plan mode's last `infra-needs: <word> — <text>`
    line whose word is `code-change` or `operator`. Any other word is no
    marker at all, so a misspelled one never hides the failure."""
    for line in reversed(lines):
        text = line.strip()
        if not text.startswith(NEEDS):
            continue
        word, sep, said = text[len(NEEDS):].strip().partition(" — ")
        if sep and word.strip() in (NEEDS_CODE_CHANGE, NEEDS_OPERATOR) and said.strip():
            return word.strip(), said.strip()
    return None


class OriginRead(NamedTuple):
    """Why `origin` does not hold the tag: `read` False when `origin` could
    not be read at all, so whether it holds the tag is not known."""
    read: bool
    why: str


def _on_origin(repo_root, tag: str, *, sleep=None) -> OriginRead | None:
    """None when `origin` holds `tag` at the object the checkout holds it at;
    otherwise why not. The train reads the tag on `origin`, never on this
    checkout, so a tag cut and never pushed is no release. A read that fails
    is asked again, `ORIGIN_READS` times in all, and one that never answers
    is `read=False` — not known, never absent."""
    sleep = time.sleep if sleep is None else sleep
    ref = f"refs/tags/{tag}"
    for attempt in range(ORIGIN_READS):
        if attempt:
            sleep(ORIGIN_READ_PAUSES[min(attempt - 1, len(ORIGIN_READ_PAUSES) - 1)])
        done = subprocess.run(
            ["git", "-C", str(repo_root), "ls-remote", "--tags", "origin", ref],
            capture_output=True, text=True)
        if done.returncode == 0:
            break
    else:
        return OriginRead(False, f"git ls-remote could not read origin in {ORIGIN_READS} "
                                 f"tries: {' '.join(done.stderr.split())}")
    remote = [row.split("\t", 1)[0] for row in done.stdout.splitlines()
              if row.split("\t", 1)[-1].strip() == ref]
    if not remote:
        return OriginRead(True, "origin holds no such tag")
    local = release_train._git(repo_root, "rev-parse", ref, check=False)
    if remote[0] != local:
        return OriginRead(True, f"origin holds it at {remote[0][:7]}, not at {local[:7]}")
    return None


def verify_tag(declared, *, repo_root, sha: str, before: str | None, sleep=None):
    """The train's tag check, through its own reads: a NEW tag in the
    surface's series, annotated, at `sha` — the same three refusals
    `release_train.run_surface` makes after a surface script — and then on
    `origin` at the same object, or `tag-not-pushed` — or `tag-origin-unread`
    when `origin` could not be read, because that is not known (DRE-10461)."""
    after, _ = release_train.newest_tag(repo_root, declared.tag_series)
    if not after or after == before:
        return release_train.Decision(
            release_train.REFUSE, "no-tag",
            f"the infra script exited 0 and cut no new tag in "
            f"{', '.join(declared.tag_series)} — the tag IS the deployment record")
    if not release_train.tag_is_annotated(repo_root, after):
        return release_train.Decision(
            release_train.REFUSE, "tag-not-annotated", f"{after} is a lightweight tag")
    target = release_train.tag_target(repo_root, after)
    if target != sha:
        return release_train.Decision(
            release_train.REFUSE, "tag-elsewhere",
            f"{after} points at {target[:7]}, not at the released commit {sha[:7]}")
    missing = _on_origin(repo_root, after, sleep=sleep)
    if missing is not None and not missing.read:
        return release_train.Decision(
            release_train.REFUSE, TAG_ORIGIN_UNREAD,
            f"whether {after} is on origin is not known — the tag IS the deployment "
            f"record, and the train reads it there ({missing.why})")
    if missing is not None:
        return release_train.Decision(
            release_train.REFUSE, "tag-not-pushed",
            f"{after} is not on origin — the tag IS the deployment record, and the train "
            f"reads it there ({missing.why})")
    return release_train.Decision(
        release_train.RELEASE, "released",
        f"{declared.name} released at {sha[:7]} as {after}", tag=after, sha=sha)


def _write_records(*, repo: str, surface: str, declared, data: dict, repo_root, sha: str,
                   base: str | None, decision, env, now, out) -> None:
    """The train's three after-release calls, in its order. Never raises."""
    tag = decision.tag
    said = lambda line: out(_line(surface, line))  # noqa: E731
    released = dict(data=data, surface_name=surface, repo=repo, repo_root=repo_root,
                    version=tag, sha=sha, previous_tag=base, out=said)
    items: list = []
    try:
        collected = whats_new_release.write(**released) or {}
        items = collected.get("items") or []
        if collected.get("problem"):
            release_train._whats_new_not_published(surface, tag, collected["problem"])
    except Exception as error:  # noqa: BLE001 — the surface is already live
        said(f"WARNING the what's-new record failed ({_why(error)}) — the release "
             "itself is unaffected")
    try:
        release_linear.write(**released, whats_new=items)
    except Exception as error:  # noqa: BLE001
        said(f"WARNING the Linear release failed ({_why(error)}) — the release itself "
             "is unaffected")
    try:
        record = release_decision.record(
            decision, repo=repo, surface=declared, phase="release", sha=sha, head=sha,
            deployed=base, now=now, env=env)
        said(release_decision.write(record, repo=repo, out=said))
    except Exception as error:  # noqa: BLE001 — a report never fails a run
        said(f"WARNING the decision message failed ({_why(error)}) — the release "
             "itself is unaffected")


# --------------------------------------------------------------------------- #
# failure                                                                      #
# --------------------------------------------------------------------------- #


def _try_number(*, repo: str, surface: str, sha: str, env, out) -> int:
    """One more than the failed tries `run_state` counts among the earlier
    runs at the commit, this run left out."""
    own = str(env.get("GITHUB_RUN_ID") or "")
    try:
        runs = [r for r in read_runs(repo, run_title(surface, sha))
                if not own or str(r.get("id") or "") != own]
    except Exception as error:  # noqa: BLE001 — counted as the first try
        out(_line(surface, f"WARNING the earlier runs could not be read ({_why(error)}) "
                           "— this failure is counted as the first try"))
        runs = []
    return run_state(runs).failed + 1


def _who_next(*, n: int, production: str, branch: str) -> str:
    if production == _TAG_NOT_KNOWN:
        return ("the operator, now: read the linked run to see whether the tag reached "
                "origin. The change is live, and a later try finds nothing to apply, so "
                "no run records this release by itself.")
    if production == _APPLIED_UNTAGGED:
        return ("the operator, now: read the linked run to see why the release tag failed "
                "the check. The change is live, and a later try finds nothing to apply, so "
                "no run records this release by itself.")
    if production in (_ROLLBACK_FAILED, _NOT_KNOWN):
        return ("the operator, now: read the linked run to see what is live in "
                "production.")
    if n < TRIES:
        return ("nobody yet. The release train starts this deploy once more by itself "
                f"on its next lap, which comes after the next merge to {branch} or, at "
                "the latest, at the next morning's scheduled lap.")
    return ("nobody at this commit. The release train will not try this commit again, "
            f"and the next commit merged to {branch} is tried by itself, because a fix "
            "arrives as a new commit.")


def _needs_next(needs: tuple[str, str]) -> str:
    """"Who acts next" for a plan refusal the infra script marked
    `infra-needs:` — on every try, because retrying cannot clear it."""
    word, said = needs
    said = said.rstrip(".")
    if word == NEEDS_CODE_CHANGE:
        return (f"the operator, to file this code change as a card: {said}. This release "
                "cannot deploy at this commit or at any later commit that carries the same "
                "change, so this surface releases nothing until that change merges.")
    return (f"the operator: {said}. Until then, every later commit that carries the same "
            "change fails here the same way.")


def _failure_detail(*, surface: str, repo: str, sha: str, n: int, what: str,
                    production: str, branch: str, run_url: str, for_question: bool,
                    needs: tuple[str, str] | None = None) -> str:
    who = (_needs_next(needs) if needs is not None
           else _who_next(n=n, production=production, branch=branch))
    lines = [
        f"{FAILED_OPENER} {surface} at {sha[:7]} · try {n} of {TRIES}",
        "",
        f"The {surface} infrastructure deploy of {repo} failed at {sha[:7]}.",
        "",
        f"What failed: {what}",
        f"Production: {production}",
        f"Who acts next: {who}",
    ]
    if for_question and n >= TRIES and production in (_APPLIED_UNTAGGED, _TAG_NOT_KNOWN):
        # His yes applied the change: a further try at this commit finds
        # nothing to apply and posts nothing, so none is offered (DRE-10461).
        lines += ["", "Your yes did its work: the change you approved is live. What is "
                      "missing is the release's record, and the operator named above "
                      "makes it."]
    elif for_question and n >= TRIES:
        lines += ["", f"Your yes still stands: the next merge to {branch} deploys on it "
                      "by itself. If you want one more try at this commit before then, "
                      "reply deploy again on this card, and the sweep starts it once."]
    lines += ["", f"Run: {run_url}"]
    return "\n".join(lines)


def _fail(*, repo: str, key: str | None, surface: str, sha: str, step: str, what: str,
          production: str, question: str | None, branch: str, env, out,
          needs: tuple[str, str] | None = None) -> int:
    """One `❌ infra-deploy-failed:` comment on the card that speaks for the
    deferral, and on the question card when the run applied his yes; then
    the failed line. Returns the run's non-zero exit."""
    n = _try_number(repo=repo, surface=surface, sha=sha, env=env, out=out)
    url = release_deferral.run_url(repo, env)
    if key is not None:
        targets: list[tuple[str, bool]] = []
        try:
            card = _open_deferral(key, surface) or release_deferral.surface_card(key)
            if card is not None:
                targets.append((card["identifier"], False))
        except Exception as error:  # noqa: BLE001 — the red run still says it
            out(_line(surface, f"WARNING the deferral card could not be read "
                               f"({_why(error)})"))
        if question:
            targets.append((question, True))
        for card, for_question in targets:
            try:
                _post(card, FAILURE_ACT, _failure_detail(
                    surface=surface, repo=repo, sha=sha, n=n, what=what,
                    production=production, branch=branch, run_url=url,
                    for_question=for_question, needs=needs))
            except Exception as error:  # noqa: BLE001
                out(_line(surface, f"WARNING {card} took no failure comment "
                                   f"({_why(error)})"))
    out(_line(surface, f"failed at {step} — try {n} of {TRIES}"))
    return 1


# --------------------------------------------------------------------------- #
# the deploy                                                                   #
# --------------------------------------------------------------------------- #


def _plan_dir(env, surface: str, sha: str) -> Path:
    root = Path(env.get("RUNNER_TEMP") or tempfile.gettempdir())
    plan = root / f"infra-plan-{surface}-{sha[:12]}"
    shutil.rmtree(plan, ignore_errors=True)
    plan.mkdir(parents=True)
    return plan


def _classify(plan_dir: Path):
    """The stop rule's verdict on the directory — failing closed, as its CLI
    does, on anything it raises."""
    try:
        return infra_stop_rule.classify(infra_stop_rule.read_paths([plan_dir]))
    except Exception as error:  # noqa: BLE001 — nothing unexpected reads as proceed
        return infra_stop_rule.Verdict(False, [], [infra_stop_rule.Stop(
            "classify", "", "", "", "", f"error: {_why(error)}", True)])


def _nothing_planned(verdict) -> bool:
    """The plan wrote no change set: CloudFormation had nothing to change."""
    return (len(verdict.stops) == 1 and verdict.stops[0].fail_closed
            and verdict.stops[0].why == infra_stop_rule.NO_CHANGE_SETS)


def _nameable(stop) -> bool:
    """A stop the question can name — its stack, logical id and type, read by
    `infra_question.resource_line` itself. Any other is a plan nobody could read."""
    try:
        infra_question.resource_line(stop)
    except ValueError:
        return False
    return True


def deploy(*, repo: str, surface: str, sha: str, base: str | None, repo_root, data: dict,
           branch: str = "main", env=None, out=print, now=None) -> int:
    """Plan, read, and apply or ask. Returns the run's exit code."""
    env = os.environ if env is None else env
    now = now or datetime.now(tz=release_train.PT)
    entry = data["surfaces"][surface]
    declared = release_train.surface(surface, entry)
    script = infra_script(entry)
    key = release_deferral.repo_key(repo)
    plan_dir = _plan_dir(env, surface, sha)

    def fail(step, what, production, question=None, needs=None) -> int:
        return _fail(repo=repo, key=key, surface=surface, sha=sha, step=step, what=what,
                     production=production, question=question, branch=branch, env=env,
                     out=out, needs=needs)

    def apply(question: str | None) -> int:
        code, lines = _run_script(repo_root=repo_root, script=script, surface=surface,
                                  mode="--apply", plan_dir=plan_dir, sha=sha, env=env,
                                  out=out)
        if code != 0:
            step, said = _apply_failure(lines)
            if said is None:
                return fail("apply", f"applying the change — the infra script exited "
                                     f"{code} with no `{APPLY_FAILED}` line", _NOT_KNOWN,
                            question)
            production = _ROLLBACK_FAILED if step == ROLLBACK_STEP else _ROLLED_BACK
            return fail(step or "apply", f"`{said}`", production, question)
        decision = verify_tag(declared, repo_root=repo_root, sha=sha, before=base)
        # A refusal never reaches `release_decision.record` — only a RELEASE
        # does, below — so `tag-not-pushed` and `tag-origin-unread` need no
        # place in `release_decision.CODES`.
        if decision.act != release_train.RELEASE:
            production = (_TAG_NOT_KNOWN if decision.code == TAG_ORIGIN_UNREAD
                          else _APPLIED_UNTAGGED)
            return fail("tag", f"the release tag — {decision.reason}", production,
                        question)
        tag = decision.tag
        _write_records(repo=repo, surface=surface, declared=declared, data=data,
                       repo_root=repo_root, sha=sha, base=base, decision=decision,
                       env=env, now=now, out=out)
        if key is not None:
            try:
                release_deferral.close_deferral(repo=key, surface=surface, tag=tag, out=out)
            except Exception as error:  # noqa: BLE001 — the surface is already live
                out(_line(surface, f"WARNING the deferral card was not closed "
                                   f"({_why(error)})"))
            try:
                infra_question.close_released(key, surface, tag, applied=question)
            except Exception as error:  # noqa: BLE001
                out(_line(surface, f"WARNING the question cards were not closed "
                                   f"({_why(error)})"))
        out(_line(surface, f"released {tag}"))
        return 0

    code, lines = _run_script(repo_root=repo_root, script=script, surface=surface,
                              mode="--plan", plan_dir=plan_dir, sha=sha, env=env, out=out)
    if code != 0:
        _, said = _apply_failure(lines)
        what = (f"planning the change — `{said}`" if said is not None else
                f"planning the change — the infra script's plan mode exited {code} with no "
                f"`{APPLY_FAILED}` line")
        return fail("plan", what, _NOTHING_APPLIED, needs=_plan_needs(lines))
    verdict = _classify(plan_dir)
    out(infra_stop_rule.render(verdict))
    if verdict.proceed:
        out(_line(surface, f"proceed — {len(verdict.changes)} change(s) at {sha[:7]}, "
                           f"{infra_stop_rule.proceed_clause(verdict)} — applying"))
        return apply(None)
    if _nothing_planned(verdict):
        out(_line(surface, f"nothing to apply — the plan holds no change set at {sha[:7]}"))
        return 0
    if not all(_nameable(stop) for stop in verdict.stops):
        return fail("read", f"reading the plan — `{infra_stop_rule.render(verdict)}`",
                    _NOTHING_APPLIED)

    try:
        if key is None:
            raise LookupError(f"{repo} is not named in config/repo-map.json")
        card = ask_on_stop(repo=key, surface=surface, base=base, sha=sha,
                           stops=verdict.stops, run_url=release_deferral.run_url(repo, env),
                           repo_root=repo_root)
    except Exception as error:  # noqa: BLE001 — no question asked is a red run
        return fail("ask", f"asking the CEO about the deletes — {_why(error)}",
                    _NOTHING_APPLIED)
    _note_asked(key=key, surface=surface, sha=sha, card=card, out=out)
    stopped = _line(surface, f"stop — asked on {card} (base {base or infra_question.NO_BASE})")
    try:
        question = infra_question.find(key, surface, base,
                                       infra_stop_rule.fingerprint(verdict.stops))
    except Exception as error:  # noqa: BLE001 — unread is no answer, never a yes
        out(_line(surface, f"WARNING the answer could not be read ({_why(error)})"))
        question = None
    if question is not None and question.held:
        out(_line(surface, f"held — {question.card} answered hold or left Green Light "
                           "without a yes"))
        return 0
    if question is not None and question.answer == infra_question.DEPLOY:
        out(_line(surface, f"approved by the CEO on {question.card} at "
                           f"{_pt(question.answered_at)} PT — applying"))
        return apply(question.card)
    out(stopped)
    return 0


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def _emit_output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{name}={value}\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True, help="the caller, owner/name")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("gate", "deploy"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--surface", required=True)
        cmd.add_argument("--sha", required=True)
        cmd.add_argument("--branch", default="main")
        cmd.add_argument("--file", default=release_train.DATA_PATH)
        cmd.add_argument("--repo-root", default=".")
        if name == "deploy":
            cmd.add_argument("--base", required=True,
                             help="the gate's base: the newest tag, or `none`")
    args = parser.parse_args(argv)
    data = release_train.load(args.file)
    if args.command == "gate":
        passed = gate(repo=args.repo, surface=args.surface, sha=args.sha,
                      repo_root=args.repo_root, branch=args.branch, data=data)
        if not passed.ok:
            return 1
        _emit_output("base", passed.base or infra_question.NO_BASE)
        return 0
    base = None if args.base in ("", infra_question.NO_BASE) else args.base
    return deploy(repo=args.repo, surface=args.surface, sha=args.sha, base=base,
                  repo_root=args.repo_root, data=data, branch=args.branch)


if __name__ == "__main__":
    sys.exit(main())
