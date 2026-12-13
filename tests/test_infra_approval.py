"""RED-first: the CEO's yes to a delete question starts the same deploy, with
no one else acting (DRE-10155, epic DRE-10145).

The delete question (DRE-10165) carries no buttons: the CEO answers it by
typing `deploy` or `hold`, and his words move nothing. So the reconcile sweep,
which already runs every 15 minutes in every repo, gains one step,
`scripts/infra_approval.py`, that reads those answers and acts on them. What
is held here:

  * the read — nothing at all where no surface in the caller's release.json
    declares `infra`; where one does, ONE `door_reads.board(["Green Light",
    "Queued"], scope="repo", …)` read, never the title-prefix read and never a
    read per card, and only the repo's question cards for an `infra` surface,
    never a deferral card;
  * `deploy` — the caller's `infra-deploy.yml` started once at the question's
    current commit, the `🚀 infra-deploy-dispatched:` receipt posted, the card
    left where it is; read from a console-signed answer and from a Linear
    comment by a CEO id alike;
  * once per answer — a receipt newer than the answer starts nothing, whatever
    became of its run (the train owns every retry, `infra_deploy.run_state`),
    and a second `deploy` newer than the receipt starts one more;
  * `hold`, a card returned to Queued unanswered, and a superseded card — each
    moved to Canceled, only from the lane it was read in, the first two under
    one `⏸️ infra-delete-held:` comment;
  * failures — one `infra-approval:` line, never a red sweep;
  * the crash between a dispatch and its receipt — a second run is refused by
    the deploy's own gate once the first cut the tag;
  * the act rows, the lane contract's Canceled lane and the workflow step.

Run: cd bureau-pipeline && python3 -m pytest tests/test_infra_approval.py -v
"""
from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("GH_TOKEN", "x")

import infra_approval  # noqa: E402
import infra_deploy  # noqa: E402
import infra_question  # noqa: E402
import lane_contract  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import release_train  # noqa: E402
from test_infra_question import (  # noqa: E402, F401 — `console_key` is a fixture
    CEO,
    FP,
    NEWER,
    PIPE,
    SHA,
    SOMEONE,
    console_key,
    fixture,
    signed,
)

REPO = "dreadnought-foundry/agent-bureau"
SLUG = "agent-bureau"
SURFACE = "console"
RUN_URL = "https://github.com/dreadnought-foundry/agent-bureau/actions/runs/48700000001"
WORKFLOW = ROOT / ".github" / "workflows" / "reconcile.yml"
ACTS = ROOT / "config" / "pipeline-acts.json"
CONTRACT = ROOT / "config" / "lane-contract.json"
DOC = ROOT / "docs" / "lane-contract.md"
SCRIPT = ROOT / "scripts" / "infra_approval.py"
STEP = "Start the deploy the CEO answered"

INFRA_DATA = {"surfaces": {
    SURFACE: {"tag_series": ["console-v*"], "paths": [], "script": "infra/release.sh",
              "rollback": None, "spacing_minutes": 0, "auto": True, "identity": "release",
              "infra": {"script": "infra/infra.sh"}},
    "web": {"tag_series": ["web-v*"], "paths": [], "script": "infra/release.sh",
            "rollback": None, "spacing_minutes": 0, "auto": True, "identity": "release"},
}}
NO_INFRA_DATA = {"surfaces": {
    "web": {"tag_series": ["web-v*"], "paths": [], "script": "infra/release.sh",
            "rollback": None, "spacing_minutes": 0, "auto": True, "identity": "release"},
}}


# --------------------------------------------------------------------------- #
# the fakes                                                                    #
# --------------------------------------------------------------------------- #


class Linear:
    """`linear_ops` as the step reaches it: who the pipeline is, and the two
    writes. The title-prefix read is here only to prove it is never made."""

    LinearError = linear_ops.LinearError
    window_nodes = staticmethod(linear_ops.window_nodes)
    window_is_partial = staticmethod(linear_ops.window_is_partial)

    def __init__(self, board):
        self.board = board
        self.calls: list[tuple] = []
        self.viewer = PIPE
        self.comment_fails = False
        self.state_refused = False
        self._clock = 0

    def viewer_id(self):
        self.calls.append(("viewer_id",))
        return self.viewer

    def budget_line(self):
        return "linear-budget: test"

    def repo_cards_by_title_prefix(self, *a, **kw):
        self.calls.append(("repo_cards_by_title_prefix",))
        raise AssertionError("the step never reads by title prefix")

    def cmd_comment(self, ident, body, *flags):
        self.calls.append(("cmd_comment", ident, body))
        if self.comment_fails:
            return "HTTP 500"
        self._clock += 1
        self.board.say(ident, body, PIPE, at=f"2026-12-13T09:{self._clock:02d}:00.000Z")
        return None

    def cmd_state(self, ident, state, *flags, expect=None, **kw):
        self.calls.append(("cmd_state", ident, state, expect))
        if self.state_refused:
            return False
        self.board.nodes[ident]["state"] = {"name": state}
        return True

    def comments(self):
        return [c for c in self.calls if c[0] == "cmd_comment"]

    def moves(self):
        return [c for c in self.calls if c[0] == "cmd_state"]


class Board:
    """The read door's board read, and the cards on it."""

    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.calls: list[dict] = []
        self.fails: Exception | None = None

    def put(self, node: dict, *, lane: str | None = None,
            labels=(f"repo:{SLUG}", "no-code")) -> str:
        node = copy.deepcopy(node)
        if lane:
            node["state"] = {"name": lane}
        node["labels"] = {"nodes": [{"name": n} for n in labels]}
        self.nodes[node["identifier"]] = node
        return node["identifier"]

    def say(self, ident: str, body: str, by: str, *, at: str) -> None:
        """A comment, newest first as Linear's window answers it."""
        self.nodes[ident]["comments"]["nodes"].insert(
            0, {"body": body, "createdAt": at, "user": {"id": by}})

    # --- `door_reads` ------------------------------------------------------
    def board(self, lanes, *, scope, max_age, comments=50, relations=False, lops=None):
        self.calls.append({"lanes": list(lanes), "scope": scope, "max_age": max_age,
                           "comments": comments})
        if self.fails is not None:
            raise self.fails
        return [copy.deepcopy(n) for n in self.nodes.values()
                if n["state"]["name"] in lanes]

    def cards(self, *a, **kw):
        raise AssertionError("the step makes no read per card")


class Dispatcher:
    def __init__(self):
        self.calls: list[dict] = []
        self.fails: Exception | None = None

    def __call__(self, repo, ref, *, surface, sha):
        self.calls.append({"repo": repo, "ref": ref, "surface": surface, "sha": sha})
        if self.fails is not None:
            raise self.fails
        return RUN_URL


class Untouchable:
    """A module the step must not reach at all."""

    def __init__(self, name):
        self.name = name

    def __getattr__(self, attr):
        raise AssertionError(f"the step reached {self.name}.{attr}")


@pytest.fixture
def desk(monkeypatch, tmp_path):
    board = Board()
    linear = Linear(board)
    dispatch = Dispatcher()
    monkeypatch.setattr(infra_approval, "door_reads", board)
    monkeypatch.setattr(infra_approval, "linear_ops", linear)
    monkeypatch.setattr(infra_approval, "dispatch", dispatch)
    monkeypatch.setattr(infra_question, "ceo_ids", lambda: frozenset({CEO}))
    path = tmp_path / "release.json"
    path.write_text(json.dumps(INFRA_DATA), encoding="utf-8")

    class Desk:
        pass

    d = Desk()
    d.board, d.linear, d.dispatch, d.path = board, linear, dispatch, path
    return d


def run(desk, lines=None, *, path=None):
    out = lines if lines is not None else []
    code = infra_approval.run(repo=REPO, slug=SLUG, data_path=path or desk.path,
                              branch="main", out=out.append)
    return code, out


def tally(lines) -> list[str]:
    return [line for line in lines if line.startswith("infra-approval:")]


def receipt_line(fp=FP, sha=SHA) -> str:
    return f"🚀 infra-deploy-dispatched: fingerprint={fp} · at {sha[:7]}"


# --------------------------------------------------------------------------- #
# the read                                                                     #
# --------------------------------------------------------------------------- #


class TestTheRead:
    def test_no_infra_surface_reads_nothing(self, monkeypatch, tmp_path):
        monkeypatch.setattr(infra_approval, "door_reads", Untouchable("door_reads"))
        monkeypatch.setattr(infra_approval, "linear_ops", Untouchable("linear_ops"))
        path = tmp_path / "release.json"
        path.write_text(json.dumps(NO_INFRA_DATA), encoding="utf-8")
        lines: list = []
        code = infra_approval.run(repo=REPO, slug=SLUG, data_path=path, branch="main",
                                  out=lines.append)
        assert code == 0
        assert tally(lines) == ["infra-approval: no infra surface — nothing read"]

    def test_no_release_json_reads_nothing(self, monkeypatch, tmp_path):
        monkeypatch.setattr(infra_approval, "door_reads", Untouchable("door_reads"))
        monkeypatch.setattr(infra_approval, "linear_ops", Untouchable("linear_ops"))
        lines: list = []
        infra_approval.run(repo=REPO, slug=SLUG, data_path=tmp_path / "absent.json",
                           branch="main", out=lines.append)
        assert tally(lines) == ["infra-approval: no infra surface — nothing read"]

    def test_an_infra_surface_reads_the_board_once_through_the_door(self, desk):
        desk.board.put(fixture("unanswered-thread"))
        desk.board.put(fixture("hold-thread"))
        run(desk)
        assert [(c["lanes"], c["scope"]) for c in desk.board.calls] == [
            (["Green Light", "Queued"], "repo")]
        assert ("repo_cards_by_title_prefix",) not in desk.linear.calls
        # The viewer is read once, and only because there was a card to read.
        assert desk.linear.calls.count(("viewer_id",)) == 1

    def test_an_empty_board_reads_no_viewer(self, desk):
        _, lines = run(desk)
        assert desk.linear.calls == []
        assert tally(lines) == [
            "infra-approval: 0 question(s) — 0 dispatched, 0 held, 0 superseded, 0 waiting, 0 unread"]

    def test_the_step_never_names_the_title_prefix_read_or_a_card_read(self):
        source = SCRIPT.read_text(encoding="utf-8")
        assert "repo_cards_by_title_prefix" not in source
        assert "door_reads.cards(" not in source
        assert 'door_reads.board(list(LANES), scope="repo"' in source
        assert LANES_EXPECTED == infra_approval.LANES

    def test_a_card_of_another_repo_is_not_read(self, desk):
        desk.board.put(fixture("approved-thread"), labels=("repo:portico", "no-code"))
        run(desk)
        assert desk.dispatch.calls == []

    def test_a_question_for_a_surface_with_no_infra_is_not_read(self, desk):
        node = fixture("approved-thread")
        node["title"] = node["title"].replace("agent-bureau: console", "agent-bureau: web")
        node["description"] = node["description"].replace("question: console", "question: web")
        desk.board.put(node)
        run(desk)
        assert desk.dispatch.calls == []

    def test_a_deploy_on_a_deferral_card_dispatches_nothing(self, desk):
        node = fixture("approved-thread")
        node["title"] = ("agent-bureau: console release deferred — deferred: "
                         "infrastructure-changed: infra/ changed")
        desk.board.put(node)
        _, lines = run(desk)
        assert desk.dispatch.calls == []
        assert desk.linear.comments() == [] and desk.linear.moves() == []
        assert tally(lines)[-1].startswith("infra-approval: 0 question(s)")


LANES_EXPECTED = ("Green Light", "Queued")


# --------------------------------------------------------------------------- #
# deploy                                                                       #
# --------------------------------------------------------------------------- #


class TestDeploy:
    def test_a_ceo_deploy_in_linear_dispatches_once_and_posts_the_receipt(self, desk):
        ident = desk.board.put(fixture("approved-thread"))
        _, lines = run(desk)
        assert desk.dispatch.calls == [
            {"repo": REPO, "ref": "main", "surface": SURFACE, "sha": SHA}]
        [comment] = desk.linear.comments()
        assert comment[1] == ident
        body = comment[2]
        assert body.startswith(receipt_line())
        assert RUN_URL in body
        assert pipeline_act.read_trailer(body)["act"] == "infra-deploy-dispatch"
        # The card stays where it is: the deploy closes it.
        assert desk.linear.moves() == []
        assert tally(lines)[-1] == (
            "infra-approval: 1 question(s) — 1 dispatched, 0 held, 0 superseded, 0 waiting, 0 unread")

    def test_the_receipt_says_the_deploy_started_and_the_card_closes_itself(self, desk):
        desk.board.put(fixture("approved-thread"))
        run(desk)
        body = desk.linear.comments()[0][2]
        assert "started" in body
        assert "closes by itself" in body

    def test_a_second_pass_starts_nothing_more(self, desk):
        desk.board.put(fixture("approved-thread"))
        run(desk)
        _, lines = run(desk)
        assert len(desk.dispatch.calls) == 1
        assert len(desk.linear.comments()) == 1
        assert tally(lines)[-1].endswith("0 dispatched, 0 held, 0 superseded, 1 waiting, 0 unread")

    def test_a_deploy_by_someone_else_in_linear_dispatches_nothing(self, desk):
        node = fixture("approved-thread")
        node["comments"]["nodes"][0]["user"] = {"id": SOMEONE}
        desk.board.put(node)
        run(desk)
        assert desk.dispatch.calls == []

    @pytest.mark.usefixtures("console_key")
    def test_a_console_signed_deploy_dispatches_once(self, desk):
        node = fixture("unanswered-thread")
        node["comments"]["nodes"].insert(0, {
            "body": signed("deploy", node["identifier"]),
            "createdAt": "2026-12-12T19:00:05.000Z", "user": {"id": PIPE}})
        ident = desk.board.put(node)
        assert desk.board.nodes[ident]["state"]["name"] == "Green Light"
        run(desk)
        assert desk.dispatch.calls == [
            {"repo": REPO, "ref": "main", "surface": SURFACE, "sha": SHA}]
        assert desk.linear.comments()[0][2].startswith(receipt_line())

    def test_the_newer_commit_a_move_comment_names_is_dispatched(self, desk):
        node = fixture("approved-thread")
        node["comments"]["nodes"].insert(0, {
            "body": pipeline_act.receipt(
                infra_question.MOVE_ACT, infra_question._moved_detail(NEWER)),
            "createdAt": "2026-12-12T18:40:00.000Z", "user": {"id": PIPE}})
        desk.board.put(node)
        run(desk)
        assert [c["sha"] for c in desk.dispatch.calls] == [NEWER]
        assert desk.linear.comments()[0][2].startswith(receipt_line(sha=NEWER))

    def test_an_unknown_viewer_is_a_read_failure_and_starts_nothing(self, desk):
        desk.board.put(fixture("approved-thread"))
        desk.linear.viewer = None
        code, lines = run(desk)
        assert code == 0
        assert desk.dispatch.calls == []
        assert tally(lines)[-1].startswith("infra-approval: read failed — ")


class TestNothingToDo:
    def test_an_unanswered_question_in_green_light_waits(self, desk):
        desk.board.put(fixture("unanswered-thread"))
        _, lines = run(desk)
        assert desk.dispatch.calls == []
        assert desk.linear.comments() == [] and desk.linear.moves() == []
        assert tally(lines)[-1].endswith("0 dispatched, 0 held, 0 superseded, 1 waiting, 0 unread")

    def test_a_deploy_with_a_newer_receipt_starts_nothing(self, desk):
        ident = desk.board.put(fixture("approved-thread"))
        desk.board.say(ident, receipt_line(), PIPE, at="2026-12-12T18:45:00.000Z")
        run(desk)
        assert desk.dispatch.calls == []
        assert desk.linear.comments() == [] and desk.linear.moves() == []

    def test_a_receipt_older_than_the_answer_does_not_count(self, desk):
        node = fixture("approved-thread")
        node["comments"]["nodes"].append({"body": receipt_line(),
                                          "createdAt": "2026-12-12T18:10:00.000Z",
                                          "user": {"id": PIPE}})
        desk.board.put(node)
        run(desk)
        assert len(desk.dispatch.calls) == 1

    def test_no_path_writes_in_progress(self, desk):
        for name in ("approved-thread", "hold-thread", "unanswered-thread",
                     "superseded-thread", "guard-returned-thread"):
            desk.board.put(fixture(name))
        run(desk)
        assert desk.linear.moves()
        assert {m[2] for m in desk.linear.moves()} == {"Canceled"}
        source = SCRIPT.read_text(encoding="utf-8")
        assert "In Progress" not in source


# --------------------------------------------------------------------------- #
# once per answer — the train owns every retry                                 #
# --------------------------------------------------------------------------- #


def _runs(newest_conclusion: str) -> list[dict]:
    """The runs at the commit, newest first: the receipt's run concluded
    `newest_conclusion`, after an earlier run at the same commit that
    concluded `success` (it stopped and asked)."""
    return [
        {"status": "completed", "conclusion": newest_conclusion,
         "created_at": "2026-12-12T18:46:00Z", "html_url": RUN_URL},
        {"status": "completed", "conclusion": "success",
         "created_at": "2026-12-12T17:00:00Z",
         "html_url": RUN_URL.replace("48700000001", "48600000001")},
    ]


class TestOncePerAnswer:
    @pytest.mark.parametrize("conclusion", ["cancelled", "failure"])
    def test_a_run_that_did_not_release_is_the_train_s_to_start_again(self, desk, conclusion):
        ident = desk.board.put(fixture("approved-thread"))
        desk.board.say(ident, f"{receipt_line()}\n\nThe deploy started: {RUN_URL}", PIPE,
                       at="2026-12-12T18:45:00.000Z")
        run(desk)
        assert desk.dispatch.calls == []
        assert desk.linear.comments() == []
        # The same runs, handed to the one retry rule, say the train starts it.
        assert infra_deploy.run_state(_runs(conclusion)).action == infra_deploy.DISPATCH

    def test_a_second_deploy_newer_than_the_receipt_starts_one_more(self, desk):
        ident = desk.board.put(fixture("approved-thread"))
        desk.board.say(ident, receipt_line(), PIPE, at="2026-12-12T18:45:00.000Z")
        desk.board.say(ident, "deploy", CEO, at="2026-12-12T20:00:00.000Z")
        run(desk)
        assert len(desk.dispatch.calls) == 1
        assert len(desk.linear.comments()) == 1
        run(desk)
        assert len(desk.dispatch.calls) == 1

    def test_a_receipt_by_someone_else_does_not_count(self, desk):
        ident = desk.board.put(fixture("approved-thread"))
        desk.board.say(ident, receipt_line(), SOMEONE, at="2026-12-12T18:45:00.000Z")
        run(desk)
        assert len(desk.dispatch.calls) == 1


# --------------------------------------------------------------------------- #
# hold and superseded                                                          #
# --------------------------------------------------------------------------- #


class TestCanceled:
    def test_a_hold_is_canceled_under_one_held_comment(self, desk):
        ident = desk.board.put(fixture("hold-thread"))
        _, lines = run(desk)
        assert desk.dispatch.calls == []
        assert desk.linear.moves() == [("cmd_state", ident, "Canceled", ("Green Light",))]
        [comment] = desk.linear.comments()
        body = comment[2]
        assert body.startswith(f"⏸️ infra-delete-held: {SURFACE} at {SHA[:7]}")
        assert pipeline_act.read_trailer(body)["act"] == "infra-delete-hold"
        assert "Nothing was deleted" in body
        assert "Green Light" in body and "deploy" in body
        assert tally(lines)[-1].endswith("0 dispatched, 1 held, 0 superseded, 0 waiting, 0 unread")

    def test_an_unanswered_card_returned_to_queued_is_held(self, desk):
        ident = desk.board.put(fixture("guard-returned-thread"))
        run(desk)
        assert desk.dispatch.calls == []
        assert desk.linear.moves() == [("cmd_state", ident, "Canceled", ("Queued",))]
        assert desk.linear.comments()[0][2].startswith("⏸️ infra-delete-held:")

    def test_a_superseded_card_is_canceled_with_nothing_added(self, desk):
        ident = desk.board.put(fixture("superseded-thread"))
        _, lines = run(desk)
        assert desk.dispatch.calls == []
        assert desk.linear.moves() == [("cmd_state", ident, "Canceled", ("Green Light",))]
        assert desk.linear.comments() == []
        assert tally(lines)[-1].endswith("0 dispatched, 0 held, 1 superseded, 0 waiting, 0 unread")

    def test_a_superseded_card_answered_deploy_is_canceled_not_dispatched(self, desk):
        ident = desk.board.put(fixture("superseded-thread"))
        desk.board.say(ident, "deploy", CEO, at="2026-12-12T19:00:00.000Z")
        run(desk)
        assert desk.dispatch.calls == []
        assert [m[2] for m in desk.linear.moves()] == ["Canceled"]

    def test_a_card_that_left_its_lane_takes_no_comment(self, desk):
        desk.board.put(fixture("hold-thread"))
        desk.linear.state_refused = True
        code, lines = run(desk)
        assert code == 0
        assert desk.linear.comments() == []
        assert any("warning" in line for line in tally(lines))


# --------------------------------------------------------------------------- #
# failures                                                                     #
# --------------------------------------------------------------------------- #


class TestFailures:
    def test_a_board_read_that_fails_is_one_line(self, desk):
        desk.board.put(fixture("approved-thread"))
        desk.board.fails = RuntimeError("door said 503")
        code, lines = run(desk)
        assert code == 0
        assert tally(lines) == ["infra-approval: read failed — RuntimeError: door said 503"]
        assert desk.dispatch.calls == []

    def test_a_dispatch_that_fails_posts_no_receipt_and_never_fails(self, desk):
        desk.board.put(fixture("approved-thread"))
        desk.dispatch.fails = RuntimeError("HTTP 403: Resource not accessible by integration")
        code, lines = run(desk)
        assert code == 0
        assert desk.linear.comments() == []
        assert any("warning" in line and "HTTP 403" in line for line in tally(lines))
        assert tally(lines)[-1].endswith("0 dispatched, 0 held, 0 superseded, 1 waiting, 0 unread")

    def test_a_receipt_that_fails_is_a_warning(self, desk):
        desk.board.put(fixture("approved-thread"))
        desk.linear.comment_fails = True
        code, lines = run(desk)
        assert code == 0
        assert len(desk.dispatch.calls) == 1
        assert any("warning" in line for line in tally(lines))

    def test_a_thread_longer_than_the_window_is_not_decided(self, desk):
        """His `deploy` lies beyond the newest-50 window: the card is named as
        unread, never counted as waiting, and nothing is started."""
        node = fixture("approved-thread")
        moves = [{"body": pipeline_act.receipt(
                      infra_question.MOVE_ACT, infra_question._moved_detail(NEWER)),
                  "createdAt": f"2026-12-12T19:{i:02d}:00.000Z", "user": {"id": PIPE}}
                 for i in range(linear_ops.COMMENT_WINDOW)]
        node["comments"] = {"pageInfo": {"hasNextPage": True},
                            "nodes": list(reversed(moves))}
        ident = desk.board.put(node)
        code, lines = run(desk)
        assert code == 0
        assert desk.dispatch.calls == []
        assert desk.linear.comments() == [] and desk.linear.moves() == []
        assert any(line.startswith("infra-approval: warning — ") and ident in line
                   and "whole thread could not be read" in line for line in tally(lines))
        assert tally(lines)[-1] == ("infra-approval: 1 question(s) — 0 dispatched, "
                                    "0 held, 0 superseded, 0 waiting, 1 unread")

    def test_a_partial_thread_is_not_canceled_either(self, desk):
        node = fixture("hold-thread")
        node["comments"]["pageInfo"] = {"hasNextPage": True}
        desk.board.put(node)
        _, lines = run(desk)
        assert desk.linear.moves() == [] and desk.linear.comments() == []
        assert tally(lines)[-1].endswith("0 held, 0 superseded, 0 waiting, 1 unread")

    def test_one_partial_thread_does_not_blind_the_others(self, desk):
        long = fixture("hold-thread")
        long["comments"]["pageInfo"] = {"hasNextPage": True}
        desk.board.put(long)
        desk.board.put(fixture("approved-thread"))
        _, lines = run(desk)
        assert [c["sha"] for c in desk.dispatch.calls] == [SHA]
        assert tally(lines)[-1] == ("infra-approval: 2 question(s) — 1 dispatched, "
                                    "0 held, 0 superseded, 0 waiting, 1 unread")

    def test_an_unreadable_release_json_is_one_line(self, desk):
        desk.path.write_text("{not json", encoding="utf-8")
        code, lines = run(desk)
        assert code == 0
        assert tally(lines)[0].startswith("infra-approval: read failed — ")
        assert desk.board.calls == []

    def test_main_exits_zero_on_a_read_failure(self, desk, monkeypatch, capsys):
        desk.board.fails = RuntimeError("boom")
        monkeypatch.setenv("REPO", REPO)
        monkeypatch.setenv("REPO_SLUG", SLUG)
        monkeypatch.setenv("DEFAULT_BRANCH", "main")
        assert infra_approval.main(["--file", str(desk.path)]) == 0
        assert "infra-approval: read failed — " in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# the crash between a dispatch and its receipt (vendor premortem Q5)           #
# --------------------------------------------------------------------------- #


class TestACrashBetweenDispatchAndReceipt:
    def test_the_next_pass_starts_a_second_run(self, desk):
        desk.board.put(fixture("approved-thread"))
        desk.linear.comment_fails = True
        run(desk)
        desk.linear.comment_fails = False
        run(desk)
        assert [c["sha"] for c in desk.dispatch.calls] == [SHA, SHA]

    def test_the_second_run_is_refused_once_the_first_cut_the_tag(self, tmp_path, monkeypatch):
        from test_infra_deploy import Caller, _git  # noqa: PLC0415

        caller = Caller(tmp_path / "caller")
        monkeypatch.setattr(release_train, "fetch_checks", lambda repo, sha: release_train.Checks(
            "green", "3 gating check runs green"))

        def gate():
            lines: list = []
            return infra_deploy.gate(repo=REPO, surface=SURFACE, sha=caller.c2,
                                     repo_root=caller.root, branch="main", data=caller.data,
                                     out=lines.append), lines

        first, _ = gate()
        assert first.ok
        # The first run applied and cut the release's tag at that commit.
        _git(caller.root, "tag", "-a", "console-v1.1.0", "-m", "release", caller.c2)
        second, lines = gate()
        assert not second.ok
        assert "already contained in console-v1.1.0" in lines[0]


# --------------------------------------------------------------------------- #
# the dispatch is the train's own                                              #
# --------------------------------------------------------------------------- #


class TestTheDispatch:
    def test_it_dispatches_through_the_train_s_function(self, monkeypatch):
        seen = []
        monkeypatch.setattr(release_train, "dispatch_infra_deploy",
                            lambda repo, ref, *, surface, sha: seen.append(
                                (repo, ref, surface, sha)) or RUN_URL)
        assert infra_approval.dispatch(REPO, "main", surface=SURFACE, sha=SHA) == RUN_URL
        assert seen == [(REPO, "main", SURFACE, SHA)]


# --------------------------------------------------------------------------- #
# the act rows                                                                 #
# --------------------------------------------------------------------------- #


ROWS = {
    "infra-deploy-dispatch": {
        "tag": "infra-deploy-dispatched", "kind": "recovery", "state": "dispatched",
        "next_actor": "infra-deploy.yml", "subscriber": "reconcile.yml",
        "opener": "🚀 infra-deploy-dispatched:"},
    "infra-delete-hold": {
        "tag": "infra-delete-held", "kind": "hold", "state": "unchanged",
        "next_actor": "operator", "subscriber": "reconcile.yml",
        "opener": "⏸️ infra-delete-held:"},
}


def _acts() -> list[dict]:
    return json.loads(ACTS.read_text(encoding="utf-8"))["acts"]


class TestTheActs:
    @pytest.mark.parametrize("name", sorted(ROWS))
    def test_each_row_is_declared_as_the_console_declares_it(self, name):
        row = next(a for a in _acts() if a["name"] == name)
        want = ROWS[name]
        for field in ("tag", "kind", "state", "next_actor", "subscriber"):
            assert row[field] == want[field], field
        assert row["cadence_s"] is None and row["cadence_why"]
        assert row["emits"]["file"] == "scripts/infra_approval.py"
        source = SCRIPT.read_text(encoding="utf-8")
        assert source.count(row["emits"]["anchor"]) == 1
        assert want["opener"] in row["emits"]["anchor"]

    def test_both_rows_sit_before_hand_work_overdue(self):
        names = [a["name"] for a in _acts()]
        assert names[-2:] == ["hand-work-overdue", "promotion-stalled"]
        assert names.index("infra-deploy-dispatch") < names.index("hand-work-overdue")
        assert names.index("infra-delete-hold") < names.index("hand-work-overdue")
        assert names.index("reviewer-outage-fleet-wide") < names.index("infra-deploy-dispatch")
        assert names.index("infra-deploy-start") < names.index("infra-deploy-dispatch")

    def test_the_registry_check_passes(self):
        assert pipeline_act.problems() == []

    def test_the_module_names_the_acts_it_posts(self):
        assert infra_approval.DISPATCH_ACT == "infra-deploy-dispatch"
        assert infra_approval.HOLD_ACT == "infra-delete-hold"
        assert pipeline_act.tag(infra_approval.DISPATCH_ACT) == infra_approval.DISPATCHED_TAG
        assert pipeline_act.tag(infra_approval.HOLD_ACT) == infra_approval.HELD_TAG


# --------------------------------------------------------------------------- #
# the lane contract                                                            #
# --------------------------------------------------------------------------- #


def _canceled() -> dict:
    data = json.loads(CONTRACT.read_text(encoding="utf-8"))
    return next(lane for lane in data["lanes"] if lane["name"] == "Canceled")


class TestTheLaneContract:
    def test_the_canceled_lane_names_the_step_as_a_writer(self):
        lane = _canceled()
        assert "infra_approval.py" in lane["clauses"]["writers"]["who"]
        text = lane["clauses"]["writers"]["text"]
        assert "infra_approval.py" in text
        assert "infra-delete-superseded" in text and "hold" in text

    def test_the_entrance_names_both_classes(self):
        text = _canceled()["clauses"]["entrance"]["text"]
        assert "infra_approval.py" in text
        assert "↪️ infra-delete-superseded:" in text
        assert "`hold`" in text

    def test_the_glossary_points_at_the_script(self):
        data = json.loads(CONTRACT.read_text(encoding="utf-8"))
        entry = data["writers"]["infra_approval.py"]
        assert entry["path"] == "scripts/infra_approval.py"

    def test_the_document_is_rendered_from_the_contract(self):
        assert DOC.read_text(encoding="utf-8") == lane_contract.render_markdown()
        assert "infra_approval.py" in DOC.read_text(encoding="utf-8")

    def test_the_module_writes_canceled_only(self):
        assert infra_approval.CANCELED_LANE == "Canceled"


# --------------------------------------------------------------------------- #
# the workflow step                                                            #
# --------------------------------------------------------------------------- #


def _steps() -> list[dict]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["sweep"]["steps"]


def _step() -> dict:
    found = [s for s in _steps() if s.get("name") == STEP]
    assert len(found) == 1, f"no single step named {STEP!r}"
    return found[0]


class TestTheWorkflowStep:
    def test_the_step_runs_the_script(self):
        assert "scripts/infra_approval.py" in _step()["run"]

    def test_it_runs_after_the_sweep_on_a_full_pass_whether_the_sweep_passed(self):
        names = [s.get("name") for s in _steps()]
        assert names.index("Sweep") < names.index(STEP)
        sweep_reply = next(s for s in _steps()
                           if s.get("name") == "Reply to the CEO's Green Light comments")
        assert _step()["if"] == sweep_reply["if"]

    @pytest.mark.parametrize("variable", ["BUREAU_READ", "BUREAU_READ_URL",
                                          "BUREAU_READ_AUDIENCE", "BUREAU_PIPELINE_REF",
                                          "BUREAU_READ_LINES_FILE", "LINEAR_API_KEY",
                                          "LINEAR_API_KEY_FALLBACK"])
    def test_it_carries_the_read_door_environment_the_sweep_carries(self, variable):
        sweep = next(s for s in _steps() if s.get("name") == "Sweep")
        assert _step()["env"][variable] == sweep["env"][variable]

    def test_it_dispatches_with_the_token_the_sweep_dispatches_with(self):
        sweep = next(s for s in _steps() if s.get("name") == "Sweep")
        assert _step()["env"]["GH_TOKEN"] == sweep["env"]["GH_DISPATCH_TOKEN"]

    def test_it_is_told_the_default_branch(self):
        assert "default_branch" in _step()["env"]["DEFAULT_BRANCH"]

    def test_its_lines_reach_the_step_summary(self):
        assert "grep '^infra-approval:'" in _step()["run"]
