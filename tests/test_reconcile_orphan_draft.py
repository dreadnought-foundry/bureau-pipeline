"""A build that dies after opening its draft pull request is picked up by the
sweep, never left as a draft nobody owns (DRE-11613).

The build agent opens its pull request as a draft at its "pushed, CI running"
step. When the run dies after that, nothing finishes the card: the run's own
re-run is skipped as a duplicate because the pull request is open
(`dedupe_dispatch.py gate`, unchanged here), the critic and the fix loop skip a
draft by design (DRE-5801), the merge gate never merges one, and the sweep only
said once that it is a draft (`review-nudge-draft`, DRE-6423).

The sweep's review-lane branch now asks first whether the draft is an ORPHAN —
open, a draft, on the card's own `agent/` branch, written by a worker bot, no
build run alive for the card, no person's hold, never put in draft by a person,
and not the held-branch draft `blocker_branch_pr.py` opens — and if it is, it
marks it ready, reads `isDraft` back, starts the critic and says so on the card
in one `orphan-draft-ready #<pr>` line. Any other draft keeps today's one note.

Driven through the real `main()`, over a board that remembers what the sweep
posted, the way tests/test_review_lane_nudge_cap.py drives it. The GitHub seams
the check reads through are faked at their lowest level — the Actions read
(`_actions_read`), the loud read (`gh_read`) and the App-token write
(`_gh_write`) — so the predicate itself runs, not a stand-in for it.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import blocker_branch_pr  # noqa: E402
import check_before_merge  # noqa: E402
import reconcile  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

HEAD = "d" * 40
#: The worker bot as gh's `--json author` reports an App: `app/<slug>`.
BOT_AUTHOR = {"login": f"app/{reconcile.WORKER_BOT_LOGIN}", "is_bot": True}
#: GraphQL's spelling of the same App, as a timeline event's actor.
BOT_ACTOR = {"login": reconcile.WORKER_BOT_LOGIN}
PERSON = {"login": "some-engineer"}
UNREADABLE = object()


@pytest.fixture(autouse=True)
def _clean_failure_state(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    # No real credential reaches a test: every GitHub seam is faked below.
    for name in ("GH_DISPATCH_TOKEN", "GH_READ_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()


def _heartbeat(run_id: str) -> str:
    return (
        "🧠 model-attempt: claude-opus-5-5 — engineer agent starting. "
        f"Run: https://github.com/{reconcile.REPO}/actions/runs/{run_id}"
    )


def _pr(ident, number, *, draft=True, author=BOT_AUTHOR, branch=None, state="OPEN",
        comments=None):
    return {
        "number": number,
        "url": f"https://github.com/{reconcile.REPO}/pull/{number}",
        "headRefName": branch or f"agent/{ident}-the-work",
        "state": state,
        "comments": comments or [],
        "headRefOid": HEAD,
        "isDraft": draft,
        "author": author,
    }


def _body(ident: str) -> str:
    return (f"{ident} — https://linear.app/dreadnoughtfoundry/issue/{ident}\n\n"
            "The work so far.\n\nWhat's new: none")


class _World:
    """One card and its pull request, and what GitHub answers about both.

    `run_status` maps a run id to the REST status the run read answers (or
    UNREADABLE); `build_runs` is the build workflow's run listing (or
    UNREADABLE); `timeline_actors` are the actors of the pull request's
    `ConvertToDraftEvent`s (or UNREADABLE); `ready_rc` is what `gh pr ready`
    exits with; `read_back` is the `isDraft` GitHub answers after it."""

    def __init__(self, ident, pr, *, state="In Review", comments=(), labels=()):
        self.ident = ident
        self.pr = pr
        self.state = state
        self.comments: list[str] = list(comments)
        self.labels: list[str] = list(labels)
        self.run_status: dict = {}
        self.build_runs: object = []
        self.timeline_actors: object = []
        self.pr_labels: object = []
        self.body = _body(ident)
        self.ready_rc = 0
        self.read_back: object = False
        self.writes: list[tuple] = []
        self.actions_reads: list[tuple] = []
        self.timeline_raises: Exception | None = None
        #: When set, the timeline read answers this payload verbatim.
        self.timeline_answer: str | None = None
        #: Who marked it ready, oldest first, as GraphQL names an actor
        #: (DRE-11687), or UNREADABLE. `live_labels` is what a live read of the
        #: card's labels answers when it is not what the sweep's board holds.
        self.ready_marks: object = []
        self.live_labels: object = None
        self.board_labels: object = None
        #: What the pull request says its card was seen with, newest last.
        self.seen: list[str] = []

    def pr_labels_answer(self):
        """The pull request's own labels, as GraphQL answers them, or the odd answer a
        test put in their place (DRE-14328)."""
        if isinstance(self.pr_labels, list):
            return {"pageInfo": {"hasNextPage": False},
                    "nodes": [{"name": n} for n in self.pr_labels]}
        return self.pr_labels

    def card(self):
        return {
            "identifier": self.ident,
            "title": "the work",
            "description": "**Repo:** agent-bureau\nwork",
            "state": {"name": self.state},
            "labels": (self.board_labels if self.board_labels is not None
                       else {"nodes": [{"name": n} for n in self.labels]}),
            "updatedAt": "2026-12-19T08:23:00Z",
            "comments": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [{"body": b, "createdAt": "2026-12-19T08:23:00Z"}
                          for b in reversed(self.comments)],
            },
        }

    # ── GitHub ────────────────────────────────────────────────────────────
    def actions_read(self, args):
        self.actions_reads.append(tuple(args))
        if args[0] == "api" and "/actions/runs/" in args[1]:
            run_id = args[1].rsplit("/", 1)[-1]
            status = self.run_status.get(run_id, "")
            if status is UNREADABLE:
                return None, "rc=1: HTTP 403: Resource not accessible by integration"
            return status, None
        if (args[0] == "run" and args[1] == "list"
                and reconcile.build_workflow() in args):
            if self.build_runs is UNREADABLE:
                return None, "rc=1: HTTP 502"
            return json.dumps(self.build_runs), None
        return "", None

    def read_label(self, ident):
        assert ident == self.ident
        labels = self.labels if self.live_labels is None else self.live_labels
        if labels is UNREADABLE:
            raise check_before_merge.Unreadable("Linear said 502")
        return check_before_merge.LABEL in labels

    def gh_read(self, *args):
        if args[:2] == ("api", "graphql") and "READY_FOR_REVIEW_EVENT" in " ".join(args):
            if self.ready_marks is UNREADABLE:
                raise reconcile.ReconcileReadError("gh api graphql failed rc=1: HTTP 502")
            return json.dumps({"data": {"repository": {"pullRequest": {
                "state": self.pr["state"], "isDraft": self.pr["isDraft"],
                "timelineItems": {"nodes": [{"createdAt": "2026-12-26T12:00:00Z", "actor": a}
                                            for a in self.ready_marks[-1:]]},
            }}}})
        if args[:2] == ("api", "graphql"):
            if self.timeline_raises is not None:
                raise self.timeline_raises
            if self.timeline_answer is not None:
                return self.timeline_answer
            if self.timeline_actors is UNREADABLE:
                raise reconcile.ReconcileReadError("gh api graphql failed rc=1: HTTP 502")
            nodes = [{"actor": a} for a in self.timeline_actors]
            pull = {"body": self.body, "timelineItems": {"nodes": nodes}}
            # GitHub answers only what it was asked for.
            if re.search(r"labels\(first: 100\) \{\s*pageInfo \{ hasNextPage \}\s*"
                         r"nodes \{ name \}\s*\}", " ".join(args)):
                pull["labels"] = self.pr_labels_answer()
            return json.dumps({"data": {"repository": {"pullRequest": pull}}})
        if args[0] == "api" and args[-1].endswith("/comments?per_page=100"):
            return json.dumps([[{"body": b, "created_at": "2026-12-26T11:00:00Z",
                                 "user": {"login": "agent-bureau-bot[bot]"}}
                                for b in self.seen]])
        if args[:2] == ("pr", "view"):
            if self.read_back is UNREADABLE:
                raise reconcile.ReconcileReadError("gh pr view failed rc=1: HTTP 502")
            return json.dumps({"isDraft": self.read_back})
        return "[]"

    def gh_write(self, *args):
        if args[0] == "api" and args[1].endswith("/comments"):
            self.seen.append(args[-1].removeprefix("body="))
            return 0, ""
        self.writes.append(tuple(args))
        if "--undo" in args and self.ready_rc == 0:
            self.pr["isDraft"] = self.read_back = True
        return self.ready_rc, ("" if self.ready_rc == 0 else "HTTP 403: refused")

    def sweep(self):
        posted: list[str] = []

        def comment(ident, body, *_flags):
            assert ident == self.ident
            posted.append(body)
            self.comments.append(body)

        def advance(ident, to, from_csv, *_flags, **_kw):
            if self.state in from_csv.split(","):
                self.state = to

        def timeline(ident, **_kw):
            return [{"body": b, "createdAt": "2026-12-19T08:23:00Z"} for b in self.comments]

        mocks = {
            "unstick_conflicts": MagicMock(),
            "retrigger_dead_heads": MagicMock(),
            "check_dependabot_capacity": MagicMock(),
            "fix_approved_but_red": MagicMock(),
            "close_finished_epics": MagicMock(),
            "promote_ready": MagicMock(return_value=0),
            "age_minutes": MagicMock(return_value=999),
            "pr_for": MagicMock(return_value=self.pr),
            "redispatch": MagicMock(return_value=True),
            "active_cards": MagicMock(return_value=[self.card()]),
            "flag_stranded": MagicMock(return_value=set()),
            "_nudge": MagicMock(return_value=True),
            "gh": MagicMock(return_value=""),
            "gh_dispatch": MagicMock(),
            "gh_read": MagicMock(side_effect=self.gh_read),
            "_gh_write": MagicMock(side_effect=self.gh_write),
            "_actions_read": MagicMock(side_effect=self.actions_read),
            "report_fix_concurrency": MagicMock(),
            "_post_pr_note": MagicMock(return_value=True),
        }
        # Any other question to Linear is refused here, and never reaches the real one.
        refused = reconcile.linear_ops.LinearError("linear HTTP 401: a test has no key")
        with patch.multiple(reconcile, **mocks), patch.object(
            reconcile.linear_ops, "_send", side_effect=refused
        ), patch.object(
            reconcile.linear_ops, "cmd_comment", side_effect=comment
        ), patch.object(
            reconcile.linear_ops, "add_label", MagicMock()
        ), patch.object(
            reconcile.linear_ops, "cmd_advance", side_effect=advance
        ), patch.object(
            reconcile.linear_ops, "comment_timeline", side_effect=timeline
        ), patch.object(
            reconcile.linear_ops, "count_comments",
            side_effect=lambda _ident, needle, **_kw: sum(
                needle in body for body in self.comments)
        ), patch.object(
            check_before_merge, "read_label", side_effect=self.read_label
        ), patch.object(reconcile.linear_ops, "cmd_state") as cmd_state:
            # A recorded write or read failure ends the sweep red (a
            # SystemExit naming the count), which is how the next sweep
            # comes to try again. 0 green, 1 red.
            try:
                reconcile.main()
                self.exit_code = 0
            except SystemExit as e:
                self.exit_code = 0 if e.code in (0, None) else 1
        self.mocks = mocks
        self.cmd_state = cmd_state
        return posted


def _ready_writes(world):
    return [w for w in world.writes if w[:2] == ("pr", "ready")]


def _orphan_lines(bodies, number):
    return [b for b in bodies if f"orphan-draft-ready #{number}" in b]


def _draft_notes(bodies):
    return [b for b in bodies if f"review-nudge-draft @{HEAD}" in b]


def _critic_starts(world, number):
    return [c for c in world.mocks["_nudge"].call_args_list
            if c.args == (reconcile.review_workflow(), number)]


# ── The two cases the card was filed from ──────────────────────────────────────
DRE_11200_RUN = "50459164795"


def _case_1():
    """DeltaSolv DRE-11200, pull request #629 (2026-12-19): run 50459164795
    opened #629 as a draft at its 3/5 step, its agent step died 62 minutes in
    on a revoked token, the re-run was skipped as a duplicate, and the card
    sat In Progress → In Review with nothing moving it."""
    world = _World("DRE-11200", _pr("DRE-11200", 629), comments=[
        _heartbeat(DRE_11200_RUN),
        "⏳ 1/5 plan — continuing within 400 turns",
        "⏳ 2/5 failing tests written (RED)",
        "⏳ 3/5 green — pushed, CI running",
        "💀 api_death · wall revoked — credential-rotation: the run's Claude token "
        "was revoked under it ... a re-run on the renewed token is the remedy",
        "Could not read this card's PR state from GitHub (API error) ... the "
        "reconcile sweep will re-check",
    ])
    world.run_status[DRE_11200_RUN] = "completed"
    return world


class TestCase1ADeadBuildWithARerun:
    def test_the_draft_is_marked_ready_and_the_critic_is_started(self):
        world = _case_1()
        posted = world.sweep()

        ready = _ready_writes(world)
        assert ready == [("pr", "ready", "629", "--repo", reconcile.REPO)], world.writes
        # Only a read-back of `false` counts, and it was asked of GitHub.
        reads = [c.args for c in world.mocks["gh_read"].call_args_list
                 if c.args[:2] == ("pr", "view")]
        assert reads and "isDraft" in " ".join(reads[0]), reads
        assert len(_critic_starts(world, 629)) == 1
        world.mocks["_nudge"].assert_called_once_with(reconcile.review_workflow(), 629)

        lines = _orphan_lines(posted, 629)
        assert len(lines) == 1, posted
        line = lines[0]
        assert line.startswith("🧹 Reconcile: orphan-draft-ready #629 — ")
        assert f"https://github.com/{reconcile.REPO}/actions/runs/{DRE_11200_RUN}" in line
        assert "marked ready for review" in line and "critic was started" in line
        assert _draft_notes(posted) == []
        assert posted == lines, posted  # the one line, and nothing else
        assert reconcile._write_failures == []
        assert world.exit_code == 0

    def test_the_build_run_was_asked_about_before_anything_was_written(self):
        world = _case_1()
        world.sweep()
        asked = [r for r in world.actions_reads
                 if r[0] == "api" and r[1].endswith(f"/actions/runs/{DRE_11200_RUN}")]
        assert asked, world.actions_reads

    def test_without_the_orphan_check_it_would_be_only_noted(self):
        """The same records with the run still in progress are only noted:
        the run's liveness is what the check turns on, so a sweep that skips
        the check cannot pass the test above."""
        world = _case_1()
        world.run_status[DRE_11200_RUN] = "in_progress"
        posted = world.sweep()
        assert _ready_writes(world) == []
        assert _orphan_lines(posted, 629) == []
        assert len(_draft_notes(posted)) == 1

    def test_the_next_sweep_finds_a_ready_pull_request(self):
        world = _case_1()
        world.sweep()
        world.pr["isDraft"] = False
        posted = world.sweep()
        assert _orphan_lines(posted, 629) == []
        assert _ready_writes(world) == [("pr", "ready", "629", "--repo", reconcile.REPO)]

    def test_a_draft_picked_up_once_is_not_picked_up_again(self):
        """The card says so once: a pull request put back into draft after the
        sweep marked it ready — by anything, a bot included — is left to the
        one draft note, not marked ready and re-reviewed every sweep."""
        world = _case_1()
        world.sweep()
        assert len(_ready_writes(world)) == 1
        world.pr["isDraft"] = True
        posted = world.sweep()
        assert len(_ready_writes(world)) == 1, world.writes
        assert _orphan_lines(posted, 629) == [], posted
        assert len(_critic_starts(world, 629)) == 0
        assert len(_orphan_lines(world.comments, 629)) == 1, world.comments
        assert len(_draft_notes(posted)) == 1, posted

    def test_another_pull_requests_line_does_not_count_as_this_ones(self):
        # #62's line is not #629's: the number is read whole.
        world = _case_1()
        world.comments.append(
            "🧹 Reconcile: orphan-draft-ready #62 — an older pull request")
        posted = world.sweep()
        assert len(_orphan_lines(posted, 629)) == 1, posted

    def test_no_heartbeat_run_id_is_said_in_place_of_the_link(self):
        world = _case_1()
        world.comments = [c for c in world.comments if not c.startswith("🧠")]
        posted = world.sweep()
        line = _orphan_lines(posted, 629)[0]
        assert "/actions/runs/" not in line
        assert "no build run could be read off the card" in line


# ── Case 2: no re-run at all ───────────────────────────────────────────────────
def _case_2():
    """agent-bureau DRE-11134, pull request #5171: a bot-opened draft with
    failing checks the medic diagnosed `class=bad-code step=fix-path` on
    2026-12-16, five days In Review with nothing moving it."""
    medic = ("🩺 medic: class=bad-code step=fix-path — the failing checks are the "
             "code's; the fix loop is the next step.")
    pr = _pr("DRE-11134", 5171, comments=[
        {"author": {"login": reconcile.WORKER_BOT_LOGIN}, "body": medic},
    ])
    world = _World("DRE-11134", pr, comments=[
        _heartbeat("49000000001"),
        "⏳ 3/5 green — pushed, CI running",
        medic,
    ])
    world.run_status["49000000001"] = "completed"
    return world


class TestCase2NoRerunInvolved:
    def test_the_draft_is_marked_ready_and_the_critic_is_started(self):
        world = _case_2()
        posted = world.sweep()
        assert _ready_writes(world) == [("pr", "ready", "5171", "--repo", reconcile.REPO)]
        assert len(_critic_starts(world, 5171)) == 1
        assert len(_orphan_lines(posted, 5171)) == 1
        assert _draft_notes(posted) == []

    def test_no_build_is_rerun_or_dispatched(self):
        world = _case_2()
        world.sweep()
        for call in world.mocks["gh_dispatch"].call_args_list:
            assert "rerun" not in call.args, call
            assert reconcile.build_workflow() not in call.args, call
        for call in world.mocks["gh"].call_args_list:
            assert "rerun" not in call.args, call
        for write in world.writes:
            assert "rerun" not in write, write
        for call in world.mocks["_nudge"].call_args_list:
            assert call.args[0] == reconcile.review_workflow(), call
        world.mocks["redispatch"].assert_not_called()
        world.cmd_state.assert_not_called()


# ── The ready mark is what the card gets ───────────────────────────────────────
class TestTheReadyMarkIsTheAct:
    def test_a_refused_write_posts_nothing_and_starts_nothing(self):
        world = _case_1()
        world.ready_rc = 1
        posted = world.sweep()
        assert len(_ready_writes(world)) == 1
        assert _orphan_lines(posted, 629) == []
        assert _critic_starts(world, 629) == []
        assert any("629" in f and "ready" in f for f in reconcile._write_failures), \
            reconcile._write_failures
        assert world.exit_code == 1

    def test_a_read_back_still_draft_posts_nothing_and_starts_nothing(self):
        world = _case_1()
        world.read_back = True
        posted = world.sweep()
        assert _orphan_lines(posted, 629) == []
        assert _critic_starts(world, 629) == []
        assert any("629" in f for f in reconcile._write_failures), reconcile._write_failures
        assert world.exit_code == 1

    def test_an_unreadable_read_back_posts_nothing_and_starts_nothing(self):
        world = _case_1()
        world.read_back = UNREADABLE
        posted = world.sweep()
        assert _orphan_lines(posted, 629) == []
        assert _critic_starts(world, 629) == []
        assert any("629" in f for f in reconcile._write_failures), reconcile._write_failures
        assert world.exit_code == 1

    def test_the_next_sweep_tries_again(self):
        world = _case_1()
        world.ready_rc = 1
        world.sweep()
        reconcile._write_failures.clear()
        world.ready_rc = 0
        posted = world.sweep()
        assert len(_ready_writes(world)) == 2
        assert len(_orphan_lines(posted, 629)) == 1


# ── A live build is left alone ─────────────────────────────────────────────────
def _only_noted(world, posted, number=629):
    assert _ready_writes(world) == [], world.writes
    assert _orphan_lines(posted, number) == [], posted
    assert _critic_starts(world, number) == []
    assert len(_draft_notes(posted)) == 1, posted


class TestALiveBuildIsLeftAlone:
    @pytest.mark.parametrize("status", ["queued", "in_progress"])
    def test_a_run_still_going(self, status):
        # DRE-2057, DRE-2032: a queued run is as alive as a running one.
        world = _case_1()
        world.run_status[DRE_11200_RUN] = status
        _only_noted(world, world.sweep())

    def test_a_run_whose_status_cannot_be_read(self, monkeypatch):
        monkeypatch.setenv("GH_DISPATCH_TOKEN", "dispatch")
        world = _case_1()
        world.run_status[DRE_11200_RUN] = UNREADABLE
        _only_noted(world, world.sweep())

    def test_a_card_whose_thread_cannot_be_read_for_liveness(self):
        world = _case_1()
        with patch.object(reconcile, "agent_run_alive",
                          side_effect=RuntimeError("Linear said 500")):
            _only_noted(world, world.sweep())

    def test_a_build_listing_that_cannot_be_read(self):
        world = _case_1()
        world.build_runs = UNREADABLE
        _only_noted(world, world.sweep())


# ── A person's draft is never touched ──────────────────────────────────────────
class TestAPersonsDraftIsNeverTouched:
    def test_a_draft_a_person_wrote(self):
        world = _case_1()
        world.pr["author"] = PERSON
        _only_noted(world, world.sweep())

    def test_a_draft_with_no_author_read(self):
        world = _case_1()
        world.pr.pop("author")
        _only_noted(world, world.sweep())

    def test_a_card_carrying_needs_human(self):
        world = _case_1()
        world.labels.append(reconcile.HOLD_LABEL)
        posted = world.sweep()
        assert _ready_writes(world) == []
        assert _orphan_lines(posted, 629) == []
        assert _critic_starts(world, 629) == []

    def test_a_card_with_an_open_proof_waiting_hold(self):
        world = _case_1()
        world.comments.append(
            "🔬 proof-waiting: the CEO presses the button on the live site first")
        _only_noted(world, world.sweep())

    def test_a_card_whose_holds_cannot_be_read(self):
        world = _case_1()
        with patch.object(reconcile, "_proof_open_holds",
                          side_effect=reconcile.ReconcileReadError("unread")):
            _only_noted(world, world.sweep())

    def test_a_bot_pull_request_a_person_converted_to_draft(self):
        world = _case_1()
        world.timeline_actors = [PERSON]
        _only_noted(world, world.sweep())

    def test_a_bot_converting_its_own_pull_request_to_draft_is_still_an_orphan(self):
        world = _case_1()
        world.timeline_actors = [BOT_ACTOR, {"login": f"{reconcile.WORKER_BOT_LOGIN}-3[bot]"}]
        posted = world.sweep()
        assert len(_orphan_lines(posted, 629)) == 1

    def test_a_conversion_with_no_actor_is_a_persons(self):
        world = _case_1()
        world.timeline_actors = [None]
        _only_noted(world, world.sweep())

    def test_a_draft_whose_timeline_cannot_be_read(self):
        world = _case_1()
        world.timeline_actors = UNREADABLE
        _only_noted(world, world.sweep())

    @pytest.mark.parametrize("payload", [
        {"data": {"repository": {"pullRequest": {"body": "b", "timelineItems": None}}}},
        {"data": {"repository": {"pullRequest": {"body": "b", "timelineItems": []}}}},
        {"data": {"repository": {"pullRequest": {"body": "b", "timelineItems": {
            "pageInfo": None, "nodes": "not a list"}}}}},
        {"data": {"repository": {"pullRequest": {"body": "b", "timelineItems": {
            "nodes": ["not a node"]}}}}},
    ])
    def test_a_timeline_of_the_wrong_shape_is_refused_not_a_crash(self, payload):
        # `_draft_body_converters_and_labels` promises ReconcileReadError for any
        # answer it cannot read whole; an AttributeError would end the sweep
        # for every card instead of refusing this one.
        world = _case_1()
        world.timeline_answer = json.dumps(payload)
        _only_noted(world, world.sweep())
        assert any("orphan-draft timeline" in f for f in reconcile._read_failures), \
            reconcile._read_failures

    def test_a_sweep_opened_legacy_held_branch_draft(self):
        world = _case_1()
        card = {"identifier": "DRE-11200"}
        world.body = blocker_branch_pr.pr_body(
            card, "held on purpose", "agent/DRE-11200-the-work", legacy=True)
        _only_noted(world, world.sweep())

    def test_a_sweep_opened_non_legacy_pull_request_is_not_the_held_draft(self):
        # The other body blocker_branch_pr writes is a READY pull request's;
        # only the legacy opening marks the held draft.
        world = _case_1()
        world.body = blocker_branch_pr.pr_body(
            {"identifier": "DRE-11200"}, "pushed", "agent/DRE-11200-the-work",
            legacy=False)
        posted = world.sweep()
        assert len(_orphan_lines(posted, 629)) == 1

    def test_a_draft_off_the_cards_own_branch(self):
        world = _case_1()
        world.pr["headRefName"] = "repair/DRE-11200-something"
        _only_noted(world, world.sweep())


# ── A draft that waits on purpose (DRE-14328) ──────────────────────────────────
class TestADraftOnHoldIsLeftAlone:
    """`on-hold` on the pull request says that the draft is meant to wait. The records
    are those of TestCase1ADeadBuildWithARerun, which without it are marked ready."""

    @pytest.mark.parametrize("labels", [
        ["on-hold"], ["On-Hold"], ["dependencies", "on-hold"]])
    def test_it_stays_a_draft_and_no_review_starts(self, labels, capsys):
        world = _case_1()
        world.pr_labels = labels
        _only_noted(world, world.sweep())
        assert "PR #629 is left as a draft — it carries 'on-hold'" in capsys.readouterr().out
        assert reconcile._read_failures == [] and world.exit_code == 0

    def test_the_question_to_github_asks_for_the_labels(self):
        """Unasked, they come back unread: every forgotten draft would wait."""
        world = _case_1()
        assert len(_orphan_lines(world.sweep(), 629)) == 1
        asked = [" ".join(c.args) for c in world.mocks["gh_read"].call_args_list
                 if c.args[:2] == ("api", "graphql") and "CONVERT_TO_DRAFT" in " ".join(c.args)]
        assert len(asked) == 1 and "labels(first: 100)" in asked[0], asked
        without = reconcile._DRAFT_TIMELINE_QUERY.replace("labels(first: 100)", "other(first: 100)")
        world = _case_1()
        with patch.object(reconcile, "_DRAFT_TIMELINE_QUERY", without):
            _only_noted(world, world.sweep())

    def test_it_stays_one_on_every_later_sweep(self):
        world = _case_1()
        world.pr_labels = ["on-hold"]
        world.sweep()
        world.sweep()
        assert _ready_writes(world) == []

    def test_other_labels_hold_nothing(self):
        world = _case_1()
        world.pr_labels = ["dependencies", "not-on-hold"]
        assert len(_orphan_lines(world.sweep(), 629)) == 1

    def test_with_the_label_off_it_is_like_any_other(self):
        world = _case_1()
        world.pr_labels = ["on-hold"]
        world.sweep()
        world.pr_labels = []
        assert len(_orphan_lines(world.sweep(), 629)) == 1

    def test_the_label_is_read_live_and_not_off_the_sweeps_listing(self):
        """The listing was read minutes ago, and says that there is no label."""
        world = _case_1()
        world.pr["labels"] = []
        world.pr_labels = ["on-hold"]
        _only_noted(world, world.sweep())

    @pytest.mark.parametrize("answer", [
        None, {}, {"pageInfo": {"hasNextPage": False}, "nodes": None},
        {"pageInfo": {"hasNextPage": False}, "nodes": [None]},
        {"pageInfo": {"hasNextPage": False}, "nodes": [{"name": None}]},
        {"pageInfo": {"hasNextPage": True}, "nodes": [{"name": "dependencies"}]},
    ])
    def test_labels_that_cannot_be_read_whole_leave_it_a_draft(self, answer, capsys):
        world = _case_1()
        world.pr_labels = answer
        _only_noted(world, world.sweep())
        assert "PR #629's labels" in capsys.readouterr().out
        assert any("PR #629's labels" in f for f in reconcile._read_failures), \
            reconcile._read_failures
        assert world.exit_code == 1


# ── Not a draft: the existing branches, and no orphan check ────────────────────
class TestNotADraftIsUnchanged:
    def test_an_open_ready_pull_request_takes_the_review_nudge(self):
        world = _case_1()
        world.pr["isDraft"] = False
        posted = world.sweep()
        assert _ready_writes(world) == []
        assert _orphan_lines(posted, 629) == []
        assert [b for b in posted if f"review-nudge @{HEAD} (1/" in b], posted
        assert not [c for c in world.mocks["gh_read"].call_args_list
                    if c.args[:2] == ("api", "graphql")]

    def test_a_merged_pull_request_closes_the_card(self):
        # DRE-4830's merged case: the merged branch, untouched.
        world = _case_1()
        world.pr["state"] = "MERGED"
        world.pr["isDraft"] = False
        posted = world.sweep()
        assert _ready_writes(world) == []
        assert _orphan_lines(posted, 629) == []
        world.cmd_state.assert_any_call("DRE-11200", "Done")
        assert not [c for c in world.mocks["gh_read"].call_args_list
                    if c.args[:2] == ("api", "graphql")]


# ── The line is declared and is not a spend ────────────────────────────────────
class TestTheLineIsDeclared:
    def test_the_key_is_spelled_key(self):
        assert reconcile.ORPHAN_DRAFT_READY_KEY == "orphan-draft-ready"
        source = (ROOT / "scripts" / "reconcile.py").read_text(encoding="utf-8")
        assert "ORPHAN_DRAFT_READY_TAG" not in source

    def test_the_line_has_an_unconverted_row(self):
        acts = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
        rows = [r for r in acts["unconverted"]
                if r.get("file") == "scripts/reconcile.py"
                and "ORPHAN_DRAFT_READY_KEY" in (r.get("anchor") or "")]
        assert len(rows) == 1, rows
        assert rows[0]["kind"] == "undeclared-act"

    def test_the_line_is_no_review_spend(self):
        world = _case_1()
        world.sweep()
        card = world.card()
        for tag in (reconcile.REVIEW_NUDGE_KEY, reconcile.GATE_NUDGE_KEY):
            assert reconcile.review_nudges_spent(card, tag, HEAD) == 0


# ── A card marked `check-before-merge` (DRE-11687) ─────────────────────────────
def _marked(world):
    world.labels.append(check_before_merge.LABEL)
    return world


def _undo_writes(world):
    return [w for w in world.writes if "--undo" in w]


def _waiting_notes(bodies, number=629):
    return [b for b in bodies if f"{check_before_merge.WAITING_KEY} #{number} " in b]


class TestALabeledCardsDraftIsNeverMarkedReady:
    """The label is a person's hold, so no state of the build lifts it."""

    def _still_a_draft(self, world, posted):
        assert world.pr["isDraft"] is True
        assert world.writes == [], world.writes
        assert _orphan_lines(posted, 629) == [], posted
        assert _critic_starts(world, 629) == []

    def test_a_build_that_died_leaves_a_labeled_draft_a_draft(self):
        """The case the card was sent back for: these exact records, without
        the label, are marked ready (TestCase1ADeadBuildWithARerun)."""
        world = _marked(_case_1())
        self._still_a_draft(world, world.sweep())
        self._still_a_draft(world, world.sweep())  # nor on any later sweep

    def test_a_build_that_finished_leaves_it_a_draft(self):
        world = _marked(_World("DRE-11200", _pr("DRE-11200", 629), comments=[
            _heartbeat(DRE_11200_RUN), "⏳ 5/5 PR opened"]))
        world.run_status[DRE_11200_RUN] = "completed"
        self._still_a_draft(world, world.sweep())

    def test_the_refusal_names_the_label(self):
        world = _marked(_case_1())
        refusal = reconcile.orphan_draft_refusal(world.card(), world.pr)
        assert check_before_merge.LABEL in refusal

    def test_the_label_in_any_case(self):
        world = _case_1()
        world.labels.append("Check-Before-Merge")
        self._still_a_draft(world, world.sweep())

    def test_a_label_put_on_since_the_board_was_read(self):
        world = _case_1()
        world.live_labels = [check_before_merge.LABEL]
        self._still_a_draft(world, world.sweep())

    def test_a_card_whose_labels_cannot_be_read_now(self):
        world = _case_1()
        world.live_labels = UNREADABLE
        self._still_a_draft(world, world.sweep())
        assert any("DRE-11200" in f and "label" in f for f in reconcile._read_failures), \
            reconcile._read_failures

    @pytest.mark.parametrize("labels", [{}, {"nodes": None}])
    def test_a_board_answer_with_no_labels_in_it(self, labels):
        world = _case_1()
        world.board_labels = labels
        with patch.object(reconcile, "build_run_refusal", side_effect=AssertionError):
            refusal = reconcile.orphan_draft_refusal(world.card(), world.pr)
        assert "labels could not be read" in refusal

    def test_the_waiting_draft_is_not_a_dead_build(self):
        """Nothing is dispatched and the card keeps its lane, however long the
        draft waits, and the card is told once what it waits for."""
        world = _marked(_case_1())
        posted = world.sweep() + world.sweep()
        world.mocks["redispatch"].assert_not_called()
        world.cmd_state.assert_not_called()
        world.mocks["_nudge"].assert_not_called()
        assert world.state == "In Review"
        assert not any(reconcile.DEAD_TAG in b for b in posted), posted
        assert len(_waiting_notes(world.comments)) == 1, world.comments
        assert world.exit_code == 0

    def test_the_pull_request_keeps_that_the_label_was_on(self):
        world = _marked(_case_1())
        world.sweep()
        world.sweep()
        assert world.seen == [check_before_merge.seen_note(True)]

    def test_with_the_label_off_the_draft_is_like_any_other(self):
        world = _marked(_case_1())
        world.sweep()
        world.labels.remove(check_before_merge.LABEL)
        posted = world.sweep()
        assert _ready_writes(world) == [("pr", "ready", "629", "--repo", reconcile.REPO)]
        assert len(_orphan_lines(posted, 629)) == 1


class TestALabeledCardsReadyPullRequest:
    def _ready(self, *marks, labeled=True):
        world = _World("DRE-11200", _pr("DRE-11200", 629, draft=False),
                       comments=[_heartbeat(DRE_11200_RUN)])
        world.run_status[DRE_11200_RUN] = "completed"
        world.ready_marks = list(marks)
        return _marked(world) if labeled else world

    BOT = {"__typename": "Bot", "login": reconcile.WORKER_BOT_LOGIN}
    PERSON = {"__typename": "User", "login": "some-engineer"}

    @pytest.mark.parametrize("marks", [(), (BOT,), (PERSON, BOT)])
    def test_unchecked_is_made_a_draft_and_nothing_is_nudged(self, marks):
        world = self._ready(*marks)
        posted = world.sweep()
        assert _undo_writes(world) == [
            ("pr", "ready", "629", "--undo", "--repo", reconcile.REPO)]
        assert world.pr["isDraft"] is True
        world.mocks["_nudge"].assert_not_called()
        assert len(_waiting_notes(posted)) == 1 and posted == _waiting_notes(posted)
        assert world.seen == [check_before_merge.seen_note(True)]
        assert world.exit_code == 0

    def test_a_verdict_on_the_head_changes_nothing(self):
        """The merge gate's nudge is not spent on it either."""
        world = self._ready()
        with patch.object(reconcile, "review_standing",
                          return_value=(reconcile.GATE_NUDGE_KEY, "APPROVE", "none")):
            world.sweep()
        assert world.pr["isDraft"] is True
        world.mocks["_nudge"].assert_not_called()

    def test_one_a_person_marked_ready_is_left_alone_and_reviewed(self):
        world = self._ready(self.BOT, self.PERSON)
        world.seen = [check_before_merge.seen_note(True)]
        posted = world.sweep()
        assert world.writes == [] and world.pr["isDraft"] is False
        assert _waiting_notes(posted) == []
        assert len(_critic_starts(world, 629)) == 1

    def test_an_unlabeled_cards_is_reviewed_as_today(self):
        world = self._ready(labeled=False)
        world.ready_marks = UNREADABLE  # never asked
        world.sweep()
        assert world.writes == [] and world.pr["isDraft"] is False
        assert len(_critic_starts(world, 629)) == 1
        assert world.exit_code == 0

    def test_a_refused_draft_is_red_and_tried_again(self):
        world = self._ready()
        world.ready_rc = 1
        posted = world.sweep()
        assert posted == [] and world.exit_code == 1
        assert any("629" in f for f in reconcile._write_failures), reconcile._write_failures
        world.mocks["_nudge"].assert_not_called()
        reconcile._write_failures.clear()
        world.ready_rc = 0
        assert len(_waiting_notes(world.sweep())) == 1

    def test_an_unreadable_timeline_is_red_and_changes_nothing(self):
        world = self._ready()
        world.ready_marks = UNREADABLE
        assert world.sweep() == []
        assert world.writes == [] and world.exit_code == 1
        world.mocks["_nudge"].assert_not_called()
