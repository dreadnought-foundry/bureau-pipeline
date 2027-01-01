#!/usr/bin/env python3
"""The per-repo merge slot: one pull request at a time is tested against main and merged (DRE-10711).

At most one pull request in a repo holds the slot, and only the holder may be
refreshed onto `main` by the merge gate or merged by it. That is what makes
merges into one repo's `main` happen one at a time, so two pull requests can
never each be tested against a `main` that lacks the other. The gate's own
concurrency group is per pull request (`merge-gate-pr-<N>`), and an Actions
concurrency group per repo cannot stand in for this: the slot is held across
workflow runs (refresh, CI, then merge), and GitHub keeps only one pending run
per group, so it would drop wakes (DRE-2810).

The slot is a numbered series of git refs in the product repo,
`refs/bureau/merge-slot/<generation>`, each pointing at an annotated tag
object whose one-line message is the record:

    merge-slot pr=<N> head=<40-hex sha> claimed=<YYYY-MM-DDTHH:MM:SSZ>
    merge-slot free after=<N> released=<YYYY-MM-DDTHH:MM:SSZ>

The ref with the highest generation is the slot. **Every change of holder is
one atomic write**: claiming a free slot, breaking a stale one, re-pointing
one's own and releasing it all create the next number, and GitHub answers 422
to a create of a ref name that already exists. Of two writers that read the
same slot, exactly one moves it and the other learns it lost. No write ever
deletes the current slot to change its holder: two claimants that each
deleted a stale record and created their own would both believe they held it.

Pure functions (importable with no `gh` anywhere — the cleanup agent's
refresh lane, DRE-10713, makes its own reads and imports only these):
`parse_record`, `current`, `holds_at`, `merge_first_parent`, `stale_reason`,
`merged_prs`, `waiting_note`, `waiting_marker`, `waiting_head`.

CLI — each command prints `key=value` lines and exits 0 on every answer
(exit 2 only for a caller that broke: a file that cannot be read):

    claim --repo R --pr N --head SHA
        slot=claimed generation=<g> [broke=<M> because=<why>]
        slot=held holder=<M>
        slot=unreadable reason=<why>
    release --repo R --pr N
        slot=released generation=<g> | slot=not-held | slot=unreadable
    holder --repo R
        holder=<N> head= claimed= generation= [stale=<why>]
        holder=<N> head= claimed= generation= staleness=unreadable: <why>
        holder=none | holder=unreadable reason=<why>
        A read that fails is tried `HOLDER_TRIES` times before either answer
        says so (DRE-15269); this command writes nothing.
    waiting-note --head SHA --holder <M|none|review>
    merged-prs --compare-file FILE          prs=<N>,<M>
    clash --repo R --pr N --head SHA --check-runs-file F
          --workflow-runs-file F --review-workflows PATHS
        clash=yes checks=<name>,<name> | clash=no reason=<why>

Reads and writes go through `gh api` under whatever `GH_TOKEN` the caller
passes; the merge gate passes the qa-bot App's token, the identity that
already merges. A read that fails never writes.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gh_read_retry  # noqa: E402 — the one classifier of a rate-limit refusal
import set_landing  # noqa: E402 — a set's own merge, read as its members

SLOT_REF_PREFIX = "refs/bureau/merge-slot/"
SLOT_TTL_MINUTES = 120
#: `holder` is read by the sweep that hands a free slot on, and a pass that
#: can't read it hands it to nobody. So its reads are tried this often, this
#: many seconds apart (DRE-15269). `claim` and `release` read once.
HOLDER_TRIES = 3
HOLDER_PAUSE_SECONDS = 2

#: A `claim` that answered `slot=claimed` at generation g deletes up to
#: `PRUNE_MAX` refs numbered g - `PRUNE_DISTANCE` or below. A pruned number is
#: always below the current one, so re-creating it later can never become the
#: current slot (the read-back after a 201 catches it).
PRUNE_DISTANCE = 10
PRUNE_MAX = 10

#: The opener of the gate's waiting note, up to the head it names.
WAITING_OPENER = "⏳ Merge gate: waiting for the merge slot @"
#: The opener of the one it posts when a review goes first (DRE-14311). Its own,
#: because `gate_note` posts nothing where a comment opens with the note's marker
#: already, and deletes any second one that does.
REVIEW_OPENER = "⏳ Merge gate: waiting for a review @"
_MAIN_UNREADABLE = "main could not be read after the slot was claimed"
#: The `holder` of a slot given back so that a review isn't cut off (DRE-14311).
REVIEW = "review"

_GENERATION = re.compile(r"[1-9][0-9]*")
_TIME = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_HELD = re.compile(
    rf"merge-slot pr=([1-9][0-9]*) head=([0-9a-f]{{40}}) claimed=({_TIME})")
_FREE = re.compile(rf"merge-slot free after=([1-9][0-9]*) released=({_TIME})")
_SHA = re.compile(r"[0-9a-f]{40}")
_WAITING = re.compile(
    rf"(?:{re.escape(WAITING_OPENER)}|{re.escape(REVIEW_OPENER)})([0-9a-f]{{40}})(?![0-9A-Za-z])")
_MERGE_PR = re.compile(r"Merge pull request #([1-9][0-9]*) ")
_SQUASH_PR = re.compile(r"\(#([1-9][0-9]*)\)$")
_HTTP_STATUS = re.compile(r"\(HTTP (\d{3})\)")


# ---------------------------------------------------------------------------
# Pure readers
# ---------------------------------------------------------------------------

def parse_record(message) -> Optional[dict]:
    """The slot record a tag message holds, or None when it is unreadable.

    Held: `{"held": True, "pr": N, "head": sha, "claimed": time}`.
    Free: `{"held": False, "after": N, "released": time}`.
    Exactly one line: the single newline git stores after a tag message is
    read through, and anything else after it — a second line — is None, as
    is a short sha, an unknown word or a missing field."""
    if not isinstance(message, str):
        return None
    if message.endswith("\n"):
        message = message[:-1]
    if "\n" in message or "\r" in message:
        return None
    m = _HELD.fullmatch(message)
    if m:
        return {"held": True, "pr": int(m.group(1)), "head": m.group(2),
                "claimed": m.group(3)}
    m = _FREE.fullmatch(message)
    if m:
        return {"held": False, "after": int(m.group(1)),
                "released": m.group(2)}
    return None


def _ref_generation(ref) -> Optional[int]:
    if not isinstance(ref, str) or not ref.startswith(SLOT_REF_PREFIX):
        return None
    segment = ref[len(SLOT_REF_PREFIX):]
    return int(segment) if _GENERATION.fullmatch(segment) else None


def generations(refs) -> list:
    """Every valid generation in a `git/matching-refs` listing, ascending.
    Raises ValueError when the listing is not a list."""
    if not isinstance(refs, list):
        raise ValueError("matching-refs payload is not a list")
    found = []
    for item in refs:
        if not isinstance(item, dict):
            continue
        g = _ref_generation(item.get("ref"))
        if g is not None:
            found.append(g)
    return sorted(found)


def current(refs) -> tuple:
    """`(generation, tag_sha)` of the current slot: the ref with the highest
    generation in a `GET repos/<repo>/git/matching-refs/bureau/merge-slot/`
    listing, its `object.sha`. A ref whose last segment is not a positive
    decimal with no leading zero is ignored. No ref at all is `(0, None)`, a
    free slot at generation 0. Raises ValueError when the listing is not a
    list, or when any slot ref names no object — whatever order the listing
    comes in — which every caller reads as unreadable."""
    if not isinstance(refs, list):
        raise ValueError("matching-refs payload is not a list")
    best = (0, None)
    for item in refs:
        if not isinstance(item, dict):
            continue
        g = _ref_generation(item.get("ref"))
        if g is None:
            continue
        sha = (item.get("object") or {}).get("sha")
        if not isinstance(sha, str) or not sha:
            raise ValueError(f"slot ref {item.get('ref')} names no object")
        if g > best[0]:
            best = (g, sha)
    return best


def holds_at(record, pr, head_sha, head_first_parent) -> bool:
    """Pull request `pr` holds the slot at head `head_sha`: the record is a
    held record naming `pr`, and `head_sha` is either the recorded head or a
    merge commit whose first parent is the recorded head — the head the
    gate's own `update-branch` makes right after it claims, and the head the
    fix agent makes when it merges `main` in. `head_first_parent` is that
    merge's first parent (`merge_first_parent`), or None when `head_sha` is
    not a merge or was not read."""
    if not record or not record.get("held"):
        return False
    if record.get("pr") != int(pr):
        return False
    recorded = record.get("head")
    return head_sha == recorded or (
        head_first_parent is not None and head_first_parent == recorded)


def merge_first_parent(commit) -> Optional[str]:
    """The first parent of a `GET repos/<repo>/commits/<sha>` payload when the
    commit is a merge (two or more parents), else None. A commit stacked on
    the recorded head with one parent is new content, not a merge of `main`,
    and does not hold the slot."""
    parents = (commit or {}).get("parents") if isinstance(commit, dict) else None
    if not isinstance(parents, list) or len(parents) < 2:
        return None
    sha = parents[0].get("sha") if isinstance(parents[0], dict) else None
    return sha if isinstance(sha, str) and _SHA.fullmatch(sha) else None


def _parse_time(value: str) -> datetime:
    return datetime.strptime(value, _TIME_FORMAT).replace(tzinfo=timezone.utc)


def _format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime(_TIME_FORMAT)


def stale_reason(record, holder_pull, now, head_first_parent) -> Optional[str]:
    """Why a held record is stale, or None when it is fresh.

    `holder_pull` is `GET repos/<repo>/pulls/<N>` for the holder;
    `head_first_parent` is `merge_first_parent` of the holder's current head
    when that head differs from the recorded one. A free record is never
    stale; it is free. A draft can't merge, so it gives the slot up and claims
    again once it is ready (DRE-14186)."""
    if not record or not record.get("held"):
        return None
    if holder_pull.get("merged") or holder_pull.get("merged_at"):
        return "holder-merged"
    if holder_pull.get("state") != "open":
        return "holder-closed"
    if holder_pull.get("draft"):
        return "holder-draft"
    if now - _parse_time(record["claimed"]) > timedelta(minutes=SLOT_TTL_MINUTES):
        return "claim-expired"
    head = (holder_pull.get("head") or {}).get("sha")
    if not holds_at(record, record["pr"], head, head_first_parent):
        return "holder-head-moved"
    return None


def merged_prs(compare) -> list:
    """The pull request numbers a compare payload's `commits[]` merged, in
    order, each once: a first line opening `Merge pull request #<N> ` or a
    first line ending `(#<N>)`. A set's own merge is left out, because its
    members' merges are in the list beside it (DRE-13521)."""
    commits = compare.get("commits") if isinstance(compare, dict) else None
    if not isinstance(commits, list):
        raise ValueError("compare payload has no commits list")
    found = []
    for c in commits:
        message = ((c or {}).get("commit") or {}).get("message") or ""
        first = message.split("\n", 1)[0].rstrip("\r")
        if set_landing.is_sets_merge(message, (c or {}).get("parents")):
            continue
        m = _MERGE_PR.match(first) or _SQUASH_PR.search(first)
        if m:
            n = int(m.group(1))
            if n not in found:
                found.append(n)
    return found


def waiting_marker(head: str) -> str:
    """The once-per-head marker the gate posts its waiting note under."""
    return WAITING_OPENER + head


def waiting_note(head: str, holder) -> str:
    """The gate's one-line note for a pull request the slot stopped. `holder`
    None is the note posted when the gate's re-read of `main` after a claim
    failed and it gave the slot back (DRE-10712); `REVIEW` the one posted when
    it gave the slot back for a review."""
    if holder is None:
        return f"{waiting_marker(head)} — {_MAIN_UNREADABLE}"
    if holder == REVIEW:
        return f"{REVIEW_OPENER}{head} — a review of this pull request goes first"
    return f"{waiting_marker(head)} — held by #{int(holder)}"


def waiting_head(first_line) -> Optional[str]:
    """The 40-hex head a waiting note's first line names, or None when the
    line does not open with `WAITING_OPENER` or `REVIEW_OPENER` followed by a
    full sha."""
    if not isinstance(first_line, str):
        return None
    m = _WAITING.match(first_line)
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# The gh seam
# ---------------------------------------------------------------------------

def _run_gh(args) -> tuple:
    """`gh <args>` → (returncode, stdout, stderr). The tests replace this."""
    # B603/B607: fixed-arg gh call, shell=False; "gh" resolves via PATH on
    # the runner by design.
    p = subprocess.run(  # nosec B603 B607
        ["gh", *args], capture_output=True, text=True, check=False)
    return p.returncode, p.stdout, p.stderr


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Unreadable(Exception):
    """A read (or a write's own answer) that could not be had."""


class AllowanceUsedUp(Unreadable):
    """GitHub declined a read because its request allowance is used up. It
    reads as the `Unreadable` it is everywhere but in `holder`, which names it
    and doesn't ask again (DRE-15269)."""


class _Lost(Exception):
    """A ref create answered 422: another writer moved the slot first."""


def _status(stderr: str) -> Optional[int]:
    m = _HTTP_STATUS.search(stderr or "")
    return int(m.group(1)) if m else None


def _get(path: str):
    rc, out, err = _run_gh(["api", path])
    if rc != 0:
        kind = (AllowanceUsedUp if gh_read_retry.is_rate_limit_refusal(err)
                else Unreadable)
        raise kind(f"GET {path} failed (HTTP {_status(err) or '?'})")
    try:
        return json.loads(out)
    except json.JSONDecodeError as e:
        raise Unreadable(f"GET {path} answered no JSON: {e}") from e


def _post(path: str, fields: dict):
    args = ["api", "--method", "POST", path]
    for k, v in fields.items():
        args += ["-f", f"{k}={v}"]
    rc, out, err = _run_gh(args)
    if rc != 0:
        if _status(err) == 422 and path.endswith("/git/refs"):
            raise _Lost()
        raise Unreadable(f"POST {path} failed (HTTP {_status(err) or '?'})")
    try:
        return json.loads(out)
    except json.JSONDecodeError as e:
        raise Unreadable(f"POST {path} answered no JSON: {e}") from e


class Slot:
    """The current slot as read: generation, record (None at generation 0),
    and the listing it came from."""

    def __init__(self, generation, record, listing):
        self.generation, self.record, self.listing = generation, record, listing


def read_slot(repo: str) -> Slot:
    """List the slot refs and read the current record. Raises Unreadable on a
    failed read or a record `parse_record` cannot read."""
    listing = _get(f"repos/{repo}/git/matching-refs/bureau/merge-slot/")
    try:
        generation, tag_sha = current(listing)
    except ValueError as e:
        raise Unreadable(str(e)) from e
    if generation == 0:
        return Slot(0, None, listing)
    tag = _get(f"repos/{repo}/git/tags/{tag_sha}")
    record = parse_record(tag.get("message") if isinstance(tag, dict) else None)
    if record is None:
        raise Unreadable(f"the record at generation {generation} is unreadable")
    return Slot(generation, record, listing)


def first_parent_if_moved(repo: str, recorded: str, head: str) -> Optional[str]:
    """The merge first parent of `head`, read only when it differs from the
    recorded head."""
    if head == recorded:
        return None
    return merge_first_parent(_get(f"repos/{repo}/commits/{head}"))


def staleness(repo: str, record) -> Optional[str]:
    """Why the held record is stale, reading the holder's pull request and,
    when its head moved, that head's commit. Raises Unreadable."""
    pull = _get(f"repos/{repo}/pulls/{record['pr']}")
    if not isinstance(pull, dict):
        raise Unreadable("the holder's pull request is not an object")
    head = (pull.get("head") or {}).get("sha")
    parent = None
    if (pull.get("state") == "open" and not pull.get("merged")
            and isinstance(head, str) and head != record["head"]):
        parent = first_parent_if_moved(repo, record["head"], head)
    return stale_reason(record, pull, _now(), parent)


def advance(repo: str, read_generation: int, message: str, object_sha: str):
    """The one write that changes the slot: create the tag object, then the
    ref `refs/bureau/merge-slot/<read_generation + 1>` pointing at it.

    Returns `("moved", slot)` on a 201 whose read-back shows no higher
    generation; `("superseded", slot)` on a 201 whose read-back shows a
    higher one (this writer's number was a pruned one, below the real slot);
    `("lost", slot)` on a 422 — another writer already moved it from the same
    generation. `slot` is the listing read once more afterwards. Raises
    Unreadable on any other failure; a failed tag create changes no ref."""
    generation = read_generation + 1
    tag = _post(f"repos/{repo}/git/tags", {
        "tag": f"merge-slot-{generation}",
        "message": message,
        "object": object_sha,
        "type": "commit",
    })
    tag_sha = tag.get("sha") if isinstance(tag, dict) else None
    if not isinstance(tag_sha, str) or not tag_sha:
        raise Unreadable("the tag create answered no sha")
    try:
        _post(f"repos/{repo}/git/refs",
              {"ref": f"{SLOT_REF_PREFIX}{generation}", "sha": tag_sha})
    except _Lost:
        return "lost", read_slot(repo)
    after = read_slot(repo)
    if after.generation > generation:
        return "superseded", after
    return "moved", after


def prune(repo: str, listing, generation: int) -> list:
    """Delete up to PRUNE_MAX slot refs numbered PRUNE_DISTANCE or more below
    `generation`, lowest first. Best effort: a failed delete is skipped."""
    old = [g for g in generations(listing) if g <= generation - PRUNE_DISTANCE]
    deleted = []
    for g in old[:PRUNE_MAX]:
        rc, _, _ = _run_gh(["api", "--method", "DELETE",
                            f"repos/{repo}/git/refs/bureau/merge-slot/{g}"])
        if rc == 0:
            deleted.append(g)
    return deleted


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def _emit(*pairs) -> int:
    for k, v in pairs:
        print(f"{k}={v}")
    return 0


def _held_message(pr: int, head: str) -> str:
    return f"merge-slot pr={pr} head={head} claimed={_format_time(_now())}"


def _answer_after_loss(slot: Slot, pr: int, head: str) -> int:
    """Answer a claim from a slot another writer moved, writing nothing."""
    record = slot.record
    if record and record.get("held"):
        if record["pr"] == pr and record["head"] == head:
            return _emit(("slot", "claimed"), ("generation", slot.generation))
        return _emit(("slot", "held"), ("holder", record["pr"]))
    return _emit(("slot", "held"), ("holder", "none"))


def cmd_claim(repo: str, pr: int, head: str) -> int:
    try:
        slot = read_slot(repo)
        record = slot.record
        broke = because = None
        if record and record.get("held") and record["pr"] != pr:
            because = staleness(repo, record)
            if because is None:
                return _emit(("slot", "held"), ("holder", record["pr"]))
            broke = record["pr"]
        outcome, after = advance(repo, slot.generation,
                                 _held_message(pr, head), head)
        if outcome == "lost" and after.record and not after.record.get("held"):
            broke = because = None
            outcome, after = advance(repo, after.generation,
                                     _held_message(pr, head), head)
            if outcome == "lost":
                record = after.record
                holder = record["pr"] if record and record.get("held") else "none"
                return _emit(("slot", "held"), ("holder", holder))
        if outcome != "moved":
            return _answer_after_loss(after, pr, head)
    except Unreadable as e:
        return _emit(("slot", "unreadable"), ("reason", _one_line(e)))
    prune(repo, after.listing, after.generation)
    pairs = [("slot", "claimed"), ("generation", after.generation)]
    if broke is not None:
        pairs += [("broke", broke), ("because", because)]
    return _emit(*pairs)


def cmd_release(repo: str, pr: int) -> int:
    try:
        slot = read_slot(repo)
        record = slot.record
        if not record or not record.get("held") or record["pr"] != pr:
            return _emit(("slot", "not-held"))
        message = (f"merge-slot free after={pr} "
                   f"released={_format_time(_now())}")
        outcome, after = advance(repo, slot.generation, message, record["head"])
    except Unreadable as e:
        return _emit(("slot", "unreadable"), ("reason", _one_line(e)))
    if outcome != "moved":
        return _emit(("slot", "not-held"))
    return _emit(("slot", "released"), ("generation", after.generation))


def _sleep(seconds: float) -> None:
    """The pause between two tries. The tests replace this."""
    time.sleep(seconds)


def _tried_again(read):
    """`read()`, tried `HOLDER_TRIES` times; the last `Unreadable` is raised.
    A used-up allowance is raised at once: a short wait doesn't fill it."""
    for _ in range(HOLDER_TRIES - 1):
        try:
            return read()
        except AllowanceUsedUp:
            raise
        except Unreadable:
            _sleep(HOLDER_PAUSE_SECONDS)
    return read()


def _why_unreadable(e: Unreadable) -> str:
    used_up = ": GitHub's request allowance is used up"
    return _one_line(e) + (used_up if isinstance(e, AllowanceUsedUp) else "")


def cmd_holder(repo: str) -> int:
    try:
        slot = _tried_again(lambda: read_slot(repo))
    except Unreadable as e:
        return _emit(("holder", "unreadable"), ("reason", _why_unreadable(e)))
    record = slot.record
    if not record or not record.get("held"):
        return _emit(("holder", "none"))
    pairs = [("holder", record["pr"]), ("head", record["head"]),
             ("claimed", record["claimed"]), ("generation", slot.generation)]
    try:
        why = _tried_again(lambda: staleness(repo, record))
    except Unreadable as e:
        # Unknown renders as unknown: never the lines of a holder read and
        # found fresh (standards/console-honesty.md).
        pairs.append(("staleness", f"unreadable: {_why_unreadable(e)}"))
        return _emit(*pairs)
    if why:
        pairs.append(("stale", why))
    return _emit(*pairs)


def cmd_merged_prs(path: str) -> int:
    try:
        payload = json.loads(Path(path).read_text())
        prs = merged_prs(payload)
    except (OSError, ValueError) as e:
        print(f"merge_slot: cannot read the compare payload: {e}",
              file=sys.stderr)
        return 2
    return _emit(("prs", ",".join(str(n) for n in prs)))


def cmd_clash(repo: str, pr: int, head: str, check_runs_file: str,
              workflow_runs_file: str, review_workflows: str) -> int:
    # The gate's own readers and classifier — one set, read from there.
    import merge_gate

    check_runs = merge_gate._read_check_runs(check_runs_file)
    workflow_runs = merge_gate._read_workflow_runs(workflow_runs_file)
    if workflow_runs is None:
        return _emit(("clash", "no"), ("reason", "workflow-runs-unreadable"))
    try:
        slot = read_slot(repo)
        record = slot.record
        if not record or not record.get("held"):
            return _emit(("clash", "no"), ("reason", "slot-free"))
        if record["pr"] != pr:
            return _emit(("clash", "no"),
                         ("reason", f"slot-held-by-#{record['pr']}"))
        parent = first_parent_if_moved(repo, record["head"], head)
    except Unreadable as e:
        return _emit(("clash", "no"),
                     ("reason", f"slot-unreadable: {_one_line(e)}"))
    if not holds_at(record, pr, head, parent):
        return _emit(("clash", "no"),
                     ("reason", f"the slot is not held at {head}"))
    counted, _ignored = merge_gate.gating_check_runs(
        check_runs, workflow_runs, merge_gate._review_paths(review_workflows))
    if not counted:
        return _emit(("clash", "no"), ("reason", "no-gating-checks"))
    if any(r.get("status") != "completed" for r in counted):
        return _emit(("clash", "no"), ("reason", "checks-running"))
    failing = [r.get("name") or "?" for r in counted
               if (r.get("conclusion") or "") not in merge_gate.GREEN_CONCLUSIONS]
    if not failing:
        return _emit(("clash", "no"), ("reason", "checks-green"))
    # A canceled check is unknown, not red (canceled_check.py): on its own it is no clash.
    red = [r.get("name") or "?" for r in counted if (r.get("conclusion") or "")
           not in {*merge_gate.GREEN_CONCLUSIONS, "cancelled"}]
    if not red:
        return _emit(("clash", "canceled"), ("checks", ",".join(failing)))
    return _emit(("clash", "yes"), ("checks", ",".join(red)))


def _one_line(e) -> str:
    return " ".join(str(e).split())


def _pr_number(value: str) -> int:
    if not _GENERATION.fullmatch(value or ""):
        raise argparse.ArgumentTypeError(f"not a pull request number: {value}")
    return int(value)


def _sha(value: str) -> str:
    if not _SHA.fullmatch(value or ""):
        raise argparse.ArgumentTypeError(f"not a 40-hex sha: {value}")
    return value


def _holder(value: str):
    if value == REVIEW:
        return REVIEW
    return None if value == "none" else _pr_number(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("claim", help="claim, re-point or break the slot")
    p.add_argument("--repo", required=True)
    p.add_argument("--pr", required=True, type=_pr_number)
    p.add_argument("--head", required=True, type=_sha)

    p = sub.add_parser("release", help="give the slot back")
    p.add_argument("--repo", required=True)
    p.add_argument("--pr", required=True, type=_pr_number)

    p = sub.add_parser("holder", help="who holds the slot")
    p.add_argument("--repo", required=True)

    p = sub.add_parser("waiting-note", help="the gate's waiting note")
    p.add_argument("--head", required=True, type=_sha)
    p.add_argument("--holder", required=True, type=_holder)

    p = sub.add_parser("merged-prs",
                       help="pull requests a compare payload merged")
    p.add_argument("--compare-file", required=True)

    p = sub.add_parser("clash", help="did the slot holder go red at its head")
    p.add_argument("--repo", required=True)
    p.add_argument("--pr", required=True, type=_pr_number)
    p.add_argument("--head", required=True, type=_sha)
    p.add_argument("--check-runs-file", required=True)
    p.add_argument("--workflow-runs-file", required=True)
    p.add_argument("--review-workflows", required=True)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "claim":
        return cmd_claim(args.repo, args.pr, args.head)
    if args.command == "release":
        return cmd_release(args.repo, args.pr)
    if args.command == "holder":
        return cmd_holder(args.repo)
    if args.command == "waiting-note":
        print(waiting_note(args.head, args.holder))
        return 0
    if args.command == "merged-prs":
        return cmd_merged_prs(args.compare_file)
    return cmd_clash(args.repo, args.pr, args.head, args.check_runs_file,
                     args.workflow_runs_file, args.review_workflows)


if __name__ == "__main__":
    sys.exit(main())
