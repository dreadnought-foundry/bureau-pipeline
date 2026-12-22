"""RED-first: the cleanup agent's branch refresh leaves the merge slot's
holder alone (DRE-10713).

`scripts/hygiene_prs_held.py`'s "behind a changed workflow file" lane
(`branch_refresh`) runs a pinned `update-branch` on a pull request it picks.
In a repo that tests one pull request at a time against `main`, the slot's
holder (`scripts/merge_slot.py`, DRE-10711) is the one pull request whose head
must not move while its tests run — so the lane skips it.

Every read the lane makes goes through `ctx.gh`, the hygiene core's read-only
seam its tests and dry run record (`scripts/hygiene.py`). So the slot is read
there too — `gh api repos/<repo>/git/matching-refs/bureau/merge-slot/`, then
`gh api repos/<repo>/git/tags/<tag sha>` — and decided with `merge_slot`'s pure
functions, never by running `merge_slot.py`. Once per repo per pass, at the
first pull request the lane is about to refresh there.

Run: cd bureau-pipeline && python3 -m pytest tests/test_hygiene_prs_held_merge_slot.py -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import hygiene  # noqa: E402
import hygiene_prs_held as lane  # noqa: E402

NOW = datetime(2026, 12, 19, 19, 0, tzinfo=UTC)
HOME = "dreadnought-foundry"
AB = "dreadnought-foundry/agent-bureau"
PO = "dreadnought-foundry/portico"
TAG = "f" * 40
REFS = f"gh api repos/{AB}/git/matching-refs/bureau/merge-slot/"
TAGS = f"gh api repos/{AB}/git/tags/{TAG}"


def _head(number):
    return f"{number:040d}"


def _pull(number, branch=None, red=True):
    return {
        "number": number,
        "title": "synthetic", "body": "synthetic",
        "headRefName": branch or f"agent/DRE-{number}-behind",
        "headRefOid": _head(number),
        "baseRefName": "main",
        "mergeStateStatus": "BEHIND",
        "isDraft": False,
        "updatedAt": "2026-12-19T18:00:00Z",
        "comments": [],
        "statusCheckRollup": [{
            "__typename": "CheckRun", "name": "unit tests",
            "status": "COMPLETED", "conclusion": "FAILURE" if red else "SUCCESS",
        }],
    }


def _refresh_reads(repo, number, run_id):
    """The three reads that make `branch_refresh` decide to refresh."""
    return {
        f"gh pr checks {number} --repo {repo} --required --json name,bucket,link,workflow":
            json.dumps([{"name": "unit tests", "bucket": "fail", "workflow": "Tests",
                         "link": f"https://github.com/{repo}/actions/runs/{run_id}/job/1"}]),
        f"gh api repos/{repo}/compare/{_head(number)}...main":
            json.dumps({"files": [{"filename": ".github/workflows/tests.yml"}]}),
        f"gh api repos/{repo}/actions/runs/{run_id}":
            json.dumps({"path": ".github/workflows/tests.yml"}),
        # The drawing reader's declaration read (DRE-10898): no declaration.
        f"gh api repos/{repo}/contents/.github/bureau/conflict-paths.json?ref=main":
            RuntimeError("gh api exited 1: gh: Not Found (HTTP 404)"),
    }


def _gate_list(repo, branch):
    return (f"gh run list --repo {repo} --workflow merge-gate.yml --branch {branch} "
            "--json databaseId,status,conclusion,createdAt --limit 20")


def _held(pr):
    return f"merge-slot pr={pr} head={_head(pr)} claimed=2026-12-19T18:30:00Z\n"


def _doc(*, record=_held(2801), refs=None):
    """#2801 and #2802 in agent-bureau, both refreshable."""
    gh = {}
    gh.update(_refresh_reads(AB, 2801, 901))
    gh.update(_refresh_reads(AB, 2802, 902))
    gh[_gate_list(AB, "agent/DRE-2801-behind")] = "[]"
    gh[_gate_list(AB, "agent/DRE-2802-behind")] = "[]"
    gh[REFS] = refs if refs is not None else json.dumps([
        {"ref": "refs/bureau/merge-slot/6", "object": {"sha": "e" * 40}},
        {"ref": "refs/bureau/merge-slot/7", "object": {"sha": TAG}},
    ])
    gh[TAGS] = json.dumps({"sha": TAG, "message": record})
    return {"prs": {AB: [_pull(2801), _pull(2802)]}, "gh": gh,
            "lanes": {"In Review": []}}


class Gh:
    """`ctx.gh`: answers from the doc, records every read, and — like the
    core's real seam — raises on a read that fails."""

    def __init__(self, doc):
        self.answers = doc["gh"]
        self.calls: list = []

    def __call__(self, argv):
        argv = [str(a) for a in argv]
        assert hygiene.read_gh_refusal(argv) is None, argv
        key = " ".join(argv)
        self.calls.append(key)
        if key not in self.answers:
            raise AssertionError(f"no answer for {key!r}")
        answer = self.answers[key]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture(autouse=True)
def _no_subprocess(monkeypatch):
    """The lane reads through `ctx.gh` only: any process it starts — a
    `merge_slot.py` run, a bare `gh` — fails the test."""
    def boom(*args, **kwargs):
        raise AssertionError(f"the lane started a process: {args!r}")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)


def _plan(doc):
    gh = Gh(doc)
    ctx = hygiene.make_context(HOME, gh=gh, linear=lambda q, v=None: {},
                               dry_run=False, now=NOW, summary_card="DRE-900")
    items = lane.plan(hygiene.Board(lanes=doc["lanes"], prs=doc["prs"]), ctx)
    return items, gh


def _refreshes(items):
    return [i.target for i in items if isinstance(i, hygiene.Action)
            and any(w.kind == "gh_update_branch" for w in i.writes)]


def _slot_reads(gh, repo=AB):
    return ([c for c in gh.calls if c == f"gh api repos/{repo}/git/matching-refs/bureau/merge-slot/"],
            [c for c in gh.calls if c.startswith(f"gh api repos/{repo}/git/tags/")])


def test_the_holder_is_not_refreshed_and_another_pull_request_is():
    """ACCEPTANCE: no `gh_update_branch` for the holder, one for #2802, and
    exactly one `matching-refs` and one `tags` read for the repo."""
    items, gh = _plan(_doc())
    assert _refreshes(items) == [f"{AB}#2802"]
    refs, tags = _slot_reads(gh)
    assert refs == [REFS]
    assert tags == [TAGS]


def test_the_holder_second_in_line_is_skipped_on_the_cached_read():
    items, gh = _plan(_doc(record=_held(2802)))
    assert _refreshes(items) == [f"{AB}#2801"]
    refs, tags = _slot_reads(gh)
    assert len(refs) == 1 and len(tags) == 1


def test_a_slot_held_by_another_pull_request_changes_nothing():
    items, _gh = _plan(_doc(record=_held(3000)))
    assert _refreshes(items) == [f"{AB}#2801", f"{AB}#2802"]


def test_a_free_record_changes_nothing():
    items, _gh = _plan(_doc(record="merge-slot free after=2801 released=2026-12-19T18:40:00Z"))
    assert _refreshes(items) == [f"{AB}#2801", f"{AB}#2802"]


def test_no_slot_ref_at_all_changes_nothing_and_reads_no_tag():
    items, gh = _plan(_doc(refs="[]"))
    assert _refreshes(items) == [f"{AB}#2801", f"{AB}#2802"]
    refs, tags = _slot_reads(gh)
    assert len(refs) == 1 and tags == []


def test_a_failed_matching_refs_read_refreshes_nothing_in_that_repo():
    """ACCEPTANCE: a failed read through `ctx.gh` returns no refresh action
    for that repo this pass."""
    doc = _doc()
    doc["gh"][REFS] = RuntimeError(f"{REFS} exited 1: HTTP 502")
    items, gh = _plan(doc)
    assert _refreshes(items) == []
    refs, _tags = _slot_reads(gh)
    assert len(refs) == 1, "the failed read is not retried within the pass"


def test_an_unparseable_listing_refreshes_nothing_in_that_repo():
    items, _gh = _plan(_doc(refs=json.dumps({"message": "Not Found"})))
    assert _refreshes(items) == []


def test_a_tag_parse_record_cannot_read_refreshes_nothing_in_that_repo():
    """ACCEPTANCE: a tag whose message `parse_record` answers None for."""
    items, _gh = _plan(_doc(record="merge-slot pr=2801 head=short claimed=?\n"))
    assert _refreshes(items) == []


def test_a_failed_tag_read_refreshes_nothing_in_that_repo():
    doc = _doc()
    doc["gh"][TAGS] = RuntimeError(f"{TAGS} exited 1: HTTP 404")
    items, _gh = _plan(doc)
    assert _refreshes(items) == []


def test_a_repo_with_nothing_to_refresh_reads_no_slot():
    """ACCEPTANCE: the slot is read only where the lane is about to refresh."""
    doc = _doc()
    doc["prs"][AB] = [_pull(2801, red=False), _pull(2802, red=False)]
    doc["gh"][_gate_list(AB, "agent/DRE-2801-behind")] = "[]"
    items, gh = _plan(doc)
    assert _refreshes(items) == []
    refs, tags = _slot_reads(gh)
    assert refs == [] and tags == []


def test_the_read_is_once_per_repo():
    """A second repo the lane refreshes in reads its own slot, once."""
    doc = _doc()
    doc["prs"][PO] = [_pull(640)]
    doc["gh"].update(_refresh_reads(PO, 640, 903))
    doc["gh"][f"gh api repos/{PO}/git/matching-refs/bureau/merge-slot/"] = "[]"
    items, gh = _plan(doc)
    assert f"{PO}#640" in _refreshes(items)
    assert len(_slot_reads(gh, PO)[0]) == 1
    assert len(_slot_reads(gh, AB)[0]) == 1
