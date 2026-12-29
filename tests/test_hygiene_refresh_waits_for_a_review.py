"""DRE-14286: the cleanup asks for a review in the slot right before it updates a
branch from its base. The update makes a new head, whose review cancels the one
that is waiting or running. While one is there the update waits, with one line in
the log and nothing on the pull request or in the summary.

Run: python3 -m pytest tests/test_hygiene_refresh_waits_for_a_review.py -v
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_hygiene_prs_held_merge_slot as hslot  # noqa: E402 — sets the import path

import hygiene  # noqa: E402
import hygiene_prs_held as lane  # noqa: E402

FREE = "merge-slot free after=2799 released=2026-12-19T18:40:00Z"
STAMP = "%Y-%m-%dT%H:%M:%SZ"


def a_run(**over):
    made = hslot.NOW.strftime(STAMP)
    return {"id": 7, "status": "queued", "event": "pull_request", "created_at": made,
            "head_branch": "agent/DRE-2801-behind", "head_sha": "8" * 40,
            "display_title": "a title", **over}


def leg(monkeypatch, answer):
    """The whole pass on #2801, with `answer` for every list of review runs."""
    doc = hslot._doc(record=FREE)
    seen, sent = [], []

    class Gh(hslot.Gh):
        def __call__(self, argv):
            if "/actions/workflows/qa-review.yml/runs?" in str(argv[-1]):
                assert hygiene.read_gh_refusal([str(a) for a in argv]) is None
                seen.append(argv[-1])
                if isinstance(answer, Exception):
                    raise answer
                return json.dumps({"total_count": len(answer), "workflow_runs": answer})
            return super().__call__(argv)

    ctx = hygiene.make_context(hslot.HOME, gh=Gh(doc), linear=lambda q, v=None: {},
                               dry_run=False, now=hslot.NOW, summary_card="DRE-900")
    pull = next(p for p in doc["prs"][hslot.AB] if p["number"] == 2801)
    planned = lane.branch_refresh(hslot.AB, pull, ctx, {})
    assert planned is not None and seen == [], "it looks right before the write, not before"

    class Lane:
        LANE = lane.LANE

        @staticmethod
        def plan(_board, _ctx):
            return [planned]

    monkeypatch.setattr(hygiene, "discover", lambda lane_dir=None: [Lane])
    monkeypatch.setattr(hygiene, "read_board", lambda *_a, **_k: None, raising=False)
    monkeypatch.setattr(hygiene, "send", lambda write, _ctx: sent.append(write.kind))
    for repo in sorted(ctx.repos):
        ctx.gh.answers[" ".join(hygiene.pr_list_argv(repo))] = "[]"
    return hygiene.run_leg({"lanes": doc["lanes"]}, ctx), sent, seen


def test_nothing_in_the_slot_updates_it_as_before(monkeypatch):
    ledger, sent, seen = leg(monkeypatch, [])
    assert sent == ["gh_update_branch", "gh_pr_comment"] and len(seen) == 2
    assert [a["outcome"] for a in ledger["actions"]] == ["executed"]


@pytest.mark.parametrize("answer", [
    pytest.param([a_run()], id="waiting"),
    pytest.param([a_run(event="workflow_dispatch", head_branch="main",
                        display_title="QA Review")], id="by-hand")])
def test_a_review_in_the_slot_leaves_one_log_line_and_no_more(monkeypatch, capsys, answer):
    ledger, sent, _ = leg(monkeypatch, answer)
    assert sent == [] and ledger["actions"] == [] and ledger["left"] == []
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "#2801" in ln]
    assert len(lines) == 1 and lines[0].startswith("waits: ")


def test_an_answer_that_could_not_be_read_is_named_in_the_report(monkeypatch):
    """Else a cleanup that lost its right to read would wait for ever, unseen."""
    ledger, sent, _ = leg(monkeypatch, RuntimeError("gh exited 1: HTTP 502"))
    assert sent == [] and ledger["actions"] == []
    [row] = ledger["left"]
    assert row["target"].endswith("#2801") and "could not read" in row["why"]
    assert "look" not in row, "it is no look before a restart"


def test_a_review_of_another_change_holds_nothing(monkeypatch):
    other = a_run(event="workflow_dispatch", head_branch="main", display_title="QA Review #2802")
    _, sent, _ = leg(monkeypatch, [other])
    assert sent[:1] == ["gh_update_branch"]


def test_the_pipelines_own_reviews_have_another_file():
    import review_running
    assert review_running.workflow_file("dreadnought-foundry/bureau-pipeline") == "pr-review.yml"
    assert review_running.workflow_file("DeltaSolv/deltasolv") == "qa-review.yml"
