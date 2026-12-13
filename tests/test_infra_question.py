"""RED-first: a delete the infrastructure deploy stops for is asked on its own
Green Light card (DRE-10165, epic DRE-10145).

The release train's deferral card is a notice (lane contract kind (g)): it
carries no Finding, Question or Recommendation lines, and the CEO closes it.
So the question a delete raises is never asked there. `scripts/infra_question.py`
files it on a `no-code` card of its own in Green Light, finds it again by its
surface, base tag and fingerprint, reads his typed answer on it, and records
the release that used it or outran it. It decides nothing about deploying.

What is held here:

  * the card — its title names no commit, its first line carries the surface,
    the commit, the base tag and the fingerprint, then one line per resource,
    the `commit:` line and the run, then the three lines with no reversible
    mark and no `escalation-choices` block;
  * once per release — a second `ask` on the same surface, base and
    fingerprint returns the first card, a newer commit of that release moves
    it with one `↻` comment, different deletes supersede it, and a later base
    tag files a new question whose answer is not the old card's;
  * the reads — the candidates by their title prefix, then ALL their threads
    in one `door_reads.cards(…, comments="all")` call, never one per card;
  * the answer — `deploy` or `hold` from the CEO's console-signed words or
    his declared Linear id, and what reads as held;
  * `close_released` — the release that used a yes, and every other question
    of the surface it outran.

The lane contract's kind (h) and the act registry's two rows are held in
`tests/test_green_light_rows.py`, `tests/test_green_light_writers_declare.py`
and the last class below.

Run: cd bureau-pipeline && python3 -m pytest tests/test_infra_question.py -v
"""
from __future__ import annotations

import copy
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import bureau_read  # noqa: E402
import console_escalation  # noqa: E402
import console_receipt  # noqa: E402
import console_receipt_vectors as V  # noqa: E402
import infra_question  # noqa: E402
import lane_contract  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_act  # noqa: E402
import planning_escalation  # noqa: E402
import spoken_thread  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "infra_question"

REPO = "agent-bureau"
SURFACE = "console"
BASE = "console/v1.4.0"
NEXT_BASE = "console/v1.5.0"
SHA = "3b11dec6" + "4f" * 16
NEWER = "9c0ffee1" + "2d" * 16
FP = "a1" * 32
OTHER_FP = "b2" * 32
RUN = "https://github.com/dreadnought-foundry/agent-bureau/actions/runs/48600000001"

PIPE = "user-pipeline"
CEO = "user-ceo"
SOMEONE = "user-someone"

STOPS = [
    {"stack": "ConsoleStack", "logical_id": "LegacyQueue", "type": "AWS::SQS::Queue",
     "action": "Remove", "replacement": None, "why": "removed"},
    {"stack": "ConsoleStack", "logical_id": "ApiFunction", "type": "AWS::Lambda::Function",
     "action": "Modify", "replacement": "True", "why": "replaced"},
]
NESTED_STOP = {"stack": "ConsoleStack", "logical_id": "DataNested",
               "type": "AWS::CloudFormation::Stack", "action": "Modify",
               "replacement": None, "why": "nested change set not read"}

PREFIX = "agent-bureau: console infrastructure delete waits for the CEO —"


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# the fake Linear and the fake read door                                       #
# --------------------------------------------------------------------------- #


class FakeLinear:
    """`linear_ops` as `infra_question` reaches it: the title-prefix read,
    which carries NO comments, the viewer, and the three writes."""

    NO_CODE_LABEL = linear_ops.NO_CODE_LABEL
    LinearError = linear_ops.LinearError
    window_nodes = staticmethod(linear_ops.window_nodes)

    def __init__(self):
        self.cards: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.created: list[dict] = []
        self.comments: list[tuple] = []
        self.moves: list[tuple] = []
        self._next = 30000
        self._clock = 0

    # --- the board ---------------------------------------------------------
    def load(self, node: dict, *, repo: str = REPO) -> str:
        """A fixture node onto the board, its thread kept oldest first."""
        card = copy.deepcopy(node)
        card["repo"] = repo
        card["thread"] = list(reversed((card.pop("comments", None) or {}).get("nodes") or []))
        self.cards[card["identifier"]] = card
        return card["identifier"]

    def lane(self, ident: str) -> str:
        return self.cards[ident]["state"]["name"]

    def move(self, ident: str, lane: str) -> None:
        self.cards[ident]["state"] = {"name": lane}

    def say(self, ident: str, body: str, by: str) -> None:
        """A comment somebody other than the pipeline types on the card."""
        self.cards[ident]["thread"].append(
            {"body": body, "createdAt": self._now(), "user": {"id": by}})

    def _now(self) -> str:
        self._clock += 1
        return f"2026-12-13T{self._clock // 60:02d}:{self._clock % 60:02d}:00.000Z"

    # --- the module's reads ------------------------------------------------
    def repo_cards_by_title_prefix(self, prefix, *, repo_slug, since):
        self.calls.append(("repo_cards_by_title_prefix", prefix, repo_slug, since))
        return [{"identifier": c["identifier"], "title": c["title"],
                 "description": c["description"], "createdAt": c["createdAt"],
                 "completedAt": c.get("completedAt") or "",
                 "state": c["state"]["name"]}
                for c in self.cards.values()
                if c["title"].startswith(prefix) and c["repo"] == repo_slug
                and datetime.fromisoformat(c["createdAt"].replace("Z", "+00:00")) >= since]

    def viewer_id(self):
        self.calls.append(("viewer_id",))
        return PIPE

    # --- the module's writes -----------------------------------------------
    def create_card(self, title, description, *, repo_slug, labels=(), lane="Intake"):
        self.calls.append(("create_card", title))
        self._next += 1
        ident = f"DRE-{self._next}"
        self.cards[ident] = {"identifier": ident, "title": title, "description": description,
                             "createdAt": self._now(), "state": {"name": lane},
                             "repo": repo_slug, "thread": []}
        self.created.append({"identifier": ident, "title": title, "description": description,
                             "repo_slug": repo_slug, "labels": tuple(labels), "lane": lane})
        return {"identifier": ident, "url": f"https://linear.app/x/issue/{ident}"}

    def cmd_comment(self, ident, body, *flags):
        self.calls.append(("cmd_comment", ident))
        self.comments.append((ident, body))
        self.cards[ident]["thread"].append(
            {"body": body, "createdAt": self._now(), "user": {"id": PIPE}})
        return None

    def cmd_state(self, ident, state, *flags, **kw):
        self.calls.append(("cmd_state", ident, state))
        self.moves.append((ident, state))
        self.move(ident, state)
        return True

    def writes(self) -> list:
        return [c for c in self.calls if c[0] in ("create_card", "cmd_comment", "cmd_state")]

    def node(self, ident: str) -> dict:
        """The card as the door's `cards` read answers it: its whole thread,
        newest first, as Linear answers a comment window."""
        card = self.cards[ident]
        return {"identifier": ident, "title": card["title"], "description": card["description"],
                "createdAt": card["createdAt"], "state": dict(card["state"]),
                "comments": {"pageInfo": {"hasNextPage": False},
                             "nodes": list(reversed(card["thread"]))}}


class FakeDoor:
    """`door_reads` as `infra_question` reaches it: one `cards` read."""

    def __init__(self, linear: FakeLinear):
        self.linear = linear
        self.calls: list[dict] = []

    def cards(self, ids, *, max_age, comments=50, **kw):
        self.calls.append({"ids": list(ids), "max_age": max_age, "comments": comments, **kw})
        return [self.linear.node(i) for i in ids if i in self.linear.cards]


@pytest.fixture
def board(monkeypatch):
    linear = FakeLinear()
    door = FakeDoor(linear)
    monkeypatch.setattr(infra_question, "linear_ops", linear)
    monkeypatch.setattr(infra_question, "door_reads", door)
    monkeypatch.setattr(infra_question, "ceo_ids", lambda: frozenset({CEO}))
    linear.door = door
    return linear


@pytest.fixture
def ceo_ids(monkeypatch):
    monkeypatch.setattr(infra_question, "ceo_ids", lambda: frozenset({CEO}))


#: The release's commits, oldest first: `descends` below reads its order off
#: this line, as the deploy driver reads it off git.
LINE = (SHA, NEWER)


def descends(sha: str, of: str) -> bool:
    return LINE.index(sha) > LINE.index(of)


def ask(board=None, **over):
    kwargs = dict(repo=REPO, surface=SURFACE, base=BASE, sha=SHA, fingerprint=FP,
                  stops=STOPS, recommendation="hold", run_url=RUN, descends=descends)
    kwargs.update(over)
    return infra_question.ask(**kwargs)


def find(base=BASE, fingerprint=FP):
    return infra_question.find(REPO, SURFACE, base, fingerprint)


# --------------------------------------------------------------------------- #
# the card                                                                     #
# --------------------------------------------------------------------------- #


class TestTheCard:
    def test_ask_with_no_card_files_one_in_green_light(self, board):
        ident = ask()
        assert [c["identifier"] for c in board.created] == [ident]
        made = board.created[0]
        assert made["lane"] == "Green Light"
        assert made["repo_slug"] == REPO
        # `create_card` puts `repo:<repo>` first and always: no-code is the
        # only other label — no `agent:*` role, nothing to build.
        assert made["labels"] == ("no-code",)

    def test_the_title_names_the_count_and_no_commit(self, board):
        ask()
        title = board.created[0]["title"]
        assert title == "agent-bureau: console infrastructure delete waits for the CEO — 2 resource(s)"
        assert title.startswith(PREFIX)
        assert SHA[:7] not in title and SHA not in title
        assert infra_question.title_prefix(REPO, SURFACE) == PREFIX

    def test_the_first_line_carries_surface_commit_base_and_fingerprint(self, board):
        ask()
        first = board.created[0]["description"].split("\n")[0]
        assert first == (f"🛑 infra-delete-question: console at {SHA[:7]} · "
                         f"base={BASE} · fingerprint={FP}")

    def test_a_surface_with_no_tag_yet_reads_base_none(self, board):
        ask(base=None)
        first = board.created[0]["description"].split("\n")[0]
        assert "· base=none ·" in first

    def test_one_line_per_resource_then_the_commit_and_the_run(self, board):
        ask(stops=[*STOPS, NESTED_STOP], recommendation="hold")
        text = board.created[0]["description"]
        lines = text.split("\n")
        for needle in ("ConsoleStack/LegacyQueue (AWS::SQS::Queue, removed)",
                       "ConsoleStack/ApiFunction (AWS::Lambda::Function, replaced)",
                       "ConsoleStack/DataNested (AWS::CloudFormation::Stack, "
                       "nested change set not read)"):
            assert sum(needle in line for line in lines) >= 1, needle
        assert f"commit: {SHA}" in lines
        assert any(RUN in line for line in lines)
        assert board.created[0]["title"].endswith("— 3 resource(s)")

    def test_the_three_lines_with_no_choices_block(self, board):
        ask()
        text = board.created[0]["description"]
        assert console_escalation.problems(text) == []
        esc = console_escalation.parse(text)
        assert esc.recommendation == "hold" and esc.why.strip()
        # No buttons: every console choice moves the card out of Green Light.
        assert planning_escalation.parse_choices(text) is None
        assert planning_escalation.CHOICES_FENCE not in text
        assert "```" not in text

    def test_the_question_says_a_yes_is_this_release_only_and_how_to_answer(self, board):
        ask()
        esc = console_escalation.parse(board.created[0]["description"])
        assert "this release only" in esc.question
        assert "asks again" in esc.question
        assert esc.question.endswith(
            "Reply deploy or hold in words, and leave this card where it is, "
            "because it closes by itself.")

    @pytest.mark.parametrize("pick", ["deploy", "hold"])
    def test_the_recommendation_is_the_one_passed(self, board, pick):
        ask(recommendation=pick)
        assert console_escalation.parse(board.created[0]["description"]).recommendation == pick

    def test_a_recommendation_outside_the_two_words_is_refused(self, board):
        with pytest.raises(ValueError):
            ask(recommendation="maybe")
        assert board.writes() == []

    def test_no_stops_is_refused(self, board):
        with pytest.raises(ValueError):
            ask(stops=[])
        assert board.writes() == []

    @pytest.mark.parametrize("missing", ["stack", "logical_id", "type"])
    @pytest.mark.parametrize("how", ["absent", "None", "blank"])
    def test_a_resource_it_cannot_name_is_refused(self, board, missing, how):
        stop = dict(STOPS[0])
        if how == "absent":
            del stop[missing]
        else:
            stop[missing] = None if how == "None" else "  "
        with pytest.raises(ValueError, match="names a resource it can read"):
            ask(stops=[STOPS[1], stop])
        assert board.writes() == []

    def test_a_record_in_another_shape_is_refused_not_rendered_none(self, board):
        odd = {"stack_name": "ConsoleStack", "LogicalResourceId": "VaultRootKey",
               "ResourceType": "AWS::KMS::Key", "Action": "Remove", "Replacement": "True"}
        with pytest.raises(ValueError):
            infra_question.resource_line(odd)
        with pytest.raises(ValueError):
            ask(stops=[odd])
        assert board.writes() == []

    def test_a_change_neither_removed_nor_replaced_is_never_said_removed(self, board):
        modify = {"stack": "ConsoleStack", "logical_id": "ApiFunction",
                  "type": "AWS::Lambda::Function", "action": "Modify",
                  "replacement": "False", "why": ""}
        assert infra_question.resource_line(modify) == (
            "ConsoleStack/ApiFunction (AWS::Lambda::Function, could not be read)")
        ask(stops=[modify])
        text = board.created[0]["description"]
        assert "- ConsoleStack/ApiFunction (AWS::Lambda::Function, could not be read)" in text
        assert "removed" not in text

    def test_the_question_is_never_reversible(self, board):
        ask(recommendation="deploy")
        text = board.created[0]["description"]
        assert console_escalation.reversible(text) is False
        assert console_escalation.REVERSIBLE_PREFIX not in text

    def test_a_filed_card_is_read_unanswered_with_no_thread_read(self, board):
        ident = ask()
        assert board.door.calls == [], "nothing to read before the first card"
        question = infra_question.parse(board.node(ident), viewer=PIPE)
        assert question.card == ident and question.answer is None
        assert question.lane == "Green Light" and not question.held


# --------------------------------------------------------------------------- #
# once per release                                                             #
# --------------------------------------------------------------------------- #


class TestOncePerRelease:
    def test_a_second_ask_returns_the_first_card(self, board):
        first = ask()
        assert ask() == first
        assert len(board.created) == 1
        assert [c for c in board.writes() if c[0] == "cmd_comment"] == []

    @pytest.mark.parametrize("lane", ["Done", "Canceled", "Queued"])
    def test_a_second_ask_against_a_closed_card_files_nothing(self, board, lane):
        first = ask()
        board.move(first, lane)
        assert ask() == first
        assert len(board.created) == 1

    @pytest.mark.parametrize("words", ["deploy", "hold"])
    def test_a_later_base_tag_is_a_new_question(self, board, words):
        old = ask()
        board.say(old, words, CEO)
        assert find().answer == words
        new = ask(base=NEXT_BASE)
        assert new != old and len(board.created) == 2
        found = find(base=NEXT_BASE)
        assert found.card == new
        assert found.answer is None and not found.held

    def test_the_other_base_fixture_is_not_returned(self, board):
        board.load(fixture("other-base-thread"))
        assert find() is None

    @pytest.mark.parametrize("no_tag", [None, "", "  ", "none"])
    def test_no_tag_yet_is_never_handed_a_tagged_release_s_yes(self, board, no_tag):
        """`None` is "this surface has no tag yet", exactly as `""` is and as
        the first line writes it: it matches the `base=none` cards and
        nothing else — never his yes to a tagged release."""
        board.load(fixture("approved-thread"))
        assert find().answer == "deploy", "the yes is there, under its own base"
        assert find(base=no_tag) is None
        ident = ask(base=no_tag)
        assert [c["identifier"] for c in board.created] == [ident]
        assert "· base=none ·" in board.created[0]["description"].split("\n")[0]
        assert find(base=no_tag).answer is None

    @pytest.mark.parametrize("asked, read", [(None, ""), ("", None), (None, "none"),
                                              ("none", None)])
    def test_every_spelling_of_no_tag_reads_the_same_card(self, board, asked, read):
        ident = ask(base=asked)
        assert find(base=read).card == ident
        assert ask(base=read) == ident and len(board.created) == 1

    def test_no_tag_yet_never_supersedes_a_tagged_release_s_question(self, board):
        tagged = ask(fingerprint=OTHER_FP, stops=STOPS[:1])
        new = ask(base=None)
        assert new != tagged and len(board.created) == 2
        assert [b for i, b in board.comments if i == tagged] == []
        assert find(fingerprint=OTHER_FP).card == tagged, "still live, still his to answer"

    def test_the_other_fingerprint_fixture_is_not_returned(self, board):
        board.load(fixture("other-fingerprint-thread"))
        assert find() is None

    def test_a_newer_commit_moves_the_card_once(self, board):
        ident = ask()
        title = board.cards[ident]["title"]
        assert find().sha == SHA
        assert ask(sha=NEWER) == ident
        moved = [b for i, b in board.comments if i == ident]
        assert len(moved) == 1
        assert moved[0].startswith(
            f"↻ infra-delete-question: now at {NEWER[:7]} · commit={NEWER}")
        assert find().sha == NEWER
        assert board.cards[ident]["title"] == title, "nothing rewrites the title"
        # A third call at that same commit posts nothing.
        assert ask(sha=NEWER) == ident
        assert len([b for i, b in board.comments if i == ident]) == 1

    def test_an_older_commit_never_moves_the_card_back(self, board):
        ident = ask()
        ask(sha=NEWER)
        assert find().sha == NEWER
        assert ask(sha=SHA) == ident
        assert len([b for i, b in board.comments if i == ident]) == 1
        assert find().sha == NEWER, "a yes still deploys the newer commit"

    def test_a_commit_that_does_not_descend_moves_nothing(self, board):
        ident = ask()
        asked = []

        def unrelated(sha, of):
            asked.append((sha, of))
            return False
        assert ask(sha=NEWER, descends=unrelated) == ident
        assert asked == [(NEWER, SHA)], "asked once, the new commit first"
        assert [c for c in board.writes() if c[0] == "cmd_comment"] == []
        assert find().sha == SHA

    def test_descends_is_not_asked_when_the_commit_is_the_card_s(self, board):
        ask()

        def never(*_a):
            raise AssertionError("no move to judge")
        ask(descends=never)

    def test_the_moved_tag_is_the_registry_row_s(self):
        """The registry reads an adopted tag off the file that emits it, so
        the constant stays, and it may never drift from the row."""
        assert infra_question.MOVED_TAG == pipeline_act.tag(infra_question.MOVE_ACT)

    def test_the_moved_comment_is_composed_as_its_act(self, board):
        ident = ask()
        ask(sha=NEWER)
        body = board.comments[-1][1]
        fields = pipeline_act.read_trailer(body)
        assert fields["act"] == "infra-delete-question-move"
        assert fields["tag"] == "infra-delete-question-moved"
        assert board.comments[-1][0] == ident

    def test_a_newer_commit_moves_a_held_card_too(self, board):
        ident = ask()
        board.say(ident, "hold", CEO)
        ask(sha=NEWER)
        question = find()
        assert question.sha == NEWER and question.answer == "hold" and question.held

    def test_different_deletes_supersede_the_open_question(self, board):
        old = ask()
        new = ask(fingerprint=OTHER_FP, stops=STOPS[:1])
        assert new != old
        superseded = [b for i, b in board.comments if i == old]
        assert len(superseded) == 1
        assert superseded[0].startswith(
            f"↪️ infra-delete-superseded: console — {new} asks about this release's deletes now")
        assert pipeline_act.read_trailer(superseded[0])["act"] == "infra-delete-supersede"
        assert find() is None, "a superseded question is never returned"
        assert find(fingerprint=OTHER_FP).card == new

    def test_a_closed_question_is_not_superseded(self, board):
        old = ask()
        board.move(old, "Canceled")
        ask(fingerprint=OTHER_FP)
        assert [b for i, b in board.comments if i == old] == []

    def test_the_superseded_fixture_is_never_returned(self, board):
        board.load(fixture("superseded-thread"))
        assert find() is None

    def test_the_candidates_are_read_from_the_day_the_kind_began(self, board):
        ask()
        read = [c for c in board.calls if c[0] == "repo_cards_by_title_prefix"][0]
        assert read[1] == PREFIX and read[2] == REPO
        assert read[3] == datetime(2026, 12, 12, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# the reads                                                                    #
# --------------------------------------------------------------------------- #


class TestTheReads:
    def test_every_candidate_thread_comes_from_one_door_read(self, board):
        for name in ("approved-thread", "released-thread", "superseded-thread",
                     "other-fingerprint-thread", "other-base-thread"):
            board.load(fixture(name))
        found = find()
        assert len(board.door.calls) == 1, "one read for every candidate, never one per card"
        call = board.door.calls[0]
        assert call["comments"] == "all"
        assert call["max_age"] == bureau_read.BOARD_MAX_AGE
        # The other base is dropped off the first line, before any thread read.
        assert "DRE-20007" not in call["ids"]
        assert set(call["ids"]) == {"DRE-20001", "DRE-20008", "DRE-20009", "DRE-20006"}
        assert found.card == "DRE-20001" and found.answer == "deploy"

    def test_a_released_card_is_dropped_off_its_thread_alone(self, board):
        # The title-prefix read carries no comments: the `Released as` comment
        # is on the thread read, and only there.
        board.load(fixture("released-thread"))
        listed = board.repo_cards_by_title_prefix(PREFIX, repo_slug=REPO,
                                                  since=datetime(2026, 12, 12, tzinfo=UTC))
        assert all("comments" not in c for c in listed)
        assert find() is None

    def test_the_answer_and_the_moved_commit_are_read_off_the_thread(self, board):
        ident = board.load(fixture("unanswered-thread"))
        board.cards[ident]["thread"].append({
            "body": f"↻ infra-delete-question: now at {NEWER[:7]} · commit={NEWER}\n\nmoved",
            "createdAt": "2026-12-12T20:00:00.000Z", "user": {"id": PIPE}})
        board.say(ident, "Approved!", CEO)
        question = find()
        assert question.sha == NEWER and question.answer == "deploy"
        assert len(board.door.calls) == 1

    def test_a_moved_line_typed_by_a_person_moves_nothing(self, board):
        ident = board.load(fixture("unanswered-thread"))
        board.say(ident, f"↻ infra-delete-question: now at {NEWER[:7]} · commit={NEWER}", SOMEONE)
        assert find().sha == SHA

    def test_the_viewer_is_read_once_per_call(self, board):
        board.load(fixture("approved-thread"))
        find()
        assert [c for c in board.calls if c[0] == "viewer_id"] == [("viewer_id",)]

    def test_a_partial_thread_is_never_read_as_whole(self, board):
        ident = board.load(fixture("approved-thread"))
        real = board.node

        def partial(i):
            node = real(i)
            node["comments"]["pageInfo"]["hasNextPage"] = True
            return node
        board.node = partial
        with pytest.raises(linear_ops.LinearError):
            find()
        assert ident in board.door.calls[0]["ids"]

    def test_the_ceo_ids_are_green_light_replys(self):
        import green_light_reply
        assert infra_question.ceo_ids() == green_light_reply.ceo_user_ids()


# --------------------------------------------------------------------------- #
# the answer                                                                   #
# --------------------------------------------------------------------------- #


@pytest.mark.usefixtures("ceo_ids")
class TestTheAnswer:
    @pytest.mark.parametrize("name, answer, held, lane", [
        ("approved-thread", "deploy", False, "Green Light"),
        ("hold-thread", "hold", True, "Green Light"),
        ("unanswered-thread", None, False, "Green Light"),
        ("closed-unanswered-thread", None, True, "Done"),
        ("guard-returned-thread", None, True, "Queued"),
    ])
    def test_the_fixtures(self, name, answer, held, lane):
        question = infra_question.parse(fixture(name), viewer=PIPE)
        assert (question.answer, question.held, question.lane) == (answer, held, lane)
        assert (question.surface, question.base, question.fingerprint, question.sha) == (
            SURFACE, BASE, FP, SHA)
        assert not question.superseded and not question.released

    def test_answered_at_is_his_comments_time(self):
        question = infra_question.parse(fixture("approved-thread"), viewer=PIPE)
        assert question.answered_at == "2026-12-12T18:30:00.000Z"

    def test_released_and_superseded_are_never_held(self):
        released = infra_question.parse(fixture("released-thread"), viewer=PIPE)
        assert released.released and not released.held
        superseded = infra_question.parse(fixture("superseded-thread"), viewer=PIPE)
        assert superseded.superseded and not superseded.held

    def test_a_deploy_by_anyone_else_is_no_answer(self):
        node = fixture("unanswered-thread")
        node["comments"]["nodes"].insert(0, {"body": "deploy", "createdAt": "2026-12-12T19:00:00.000Z",
                                             "user": {"id": SOMEONE}})
        assert infra_question.parse(node, viewer=PIPE).answer is None

    def test_the_pipeline_saying_deploy_is_no_answer(self):
        node = fixture("unanswered-thread")
        node["comments"]["nodes"].insert(0, {"body": "deploy", "createdAt": "2026-12-12T19:00:00.000Z",
                                             "user": {"id": PIPE}})
        assert infra_question.parse(node, viewer=PIPE).answer is None

    @pytest.mark.parametrize("words, answer", [
        ("deploy", "deploy"), ("Deploy.", "deploy"), ("  YES!  ", "deploy"),
        ("approve", "deploy"), ("Approved", "deploy"),
        ("hold", "hold"), ("No.", "hold"), ("wait", "hold"),
        ("deploy it", None), ("not sure yet", None), ("", None),
        ("let me think\ndeploy", None),  # only the first line is read
        ("deploy\nbut tell me first", "deploy"),
    ])
    def test_the_words(self, words, answer):
        assert infra_question.read_words(words) == answer

    def test_his_newest_word_decides(self):
        node = fixture("hold-thread")
        node["comments"]["nodes"].insert(0, {"body": "deploy", "createdAt": "2026-12-12T20:00:00.000Z",
                                             "user": {"id": CEO}})
        question = infra_question.parse(node, viewer=PIPE)
        assert question.answer == "deploy" and not question.held

    def test_a_card_whose_title_is_not_a_question_is_none(self):
        node = fixture("approved-thread")
        node["title"] = "agent-bureau: console release deferred — waiting on a delete"
        assert infra_question.parse(node, viewer=PIPE) is None

    def test_a_question_title_with_no_first_line_is_none(self):
        node = fixture("approved-thread")
        node["description"] = "Something else entirely."
        assert infra_question.parse(node, viewer=PIPE) is None

    def test_a_board_read_node_reads_as_the_fixture_thread(self):
        """The sweep's board read: the identifier, title, description, lane
        and each comment's body, time and author id, with no other field."""
        whole = fixture("approved-thread")
        node = {"identifier": whole["identifier"], "title": whole["title"],
                "description": whole["description"], "state": {"name": "Green Light"},
                "comments": {"nodes": [
                    {"body": c["body"], "createdAt": c["createdAt"], "user": {"id": c["user"]["id"]}}
                    for c in whole["comments"]["nodes"]]}}
        assert infra_question.parse(node, viewer=PIPE) == infra_question.parse(whole, viewer=PIPE)

    def test_a_linear_escaped_first_line_still_reads(self):
        node = fixture("approved-thread")
        node["description"] = node["description"].replace(
            "base=console/v1.4.0", "base=console/v1\\.4\\.0")
        assert infra_question.parse(node, viewer=PIPE).base == BASE


# --------------------------------------------------------------------------- #
# the console-signed answer                                                    #
# --------------------------------------------------------------------------- #

OPENSSL = V.capable_openssl()
SIGNED_AT = "2026-12-12T19:00:00Z"
POSTED = "2026-12-12T19:00:05.000Z"


@pytest.fixture
def console_key(monkeypatch):
    if OPENSSL is None:
        if os.environ.get("CI"):
            pytest.fail("no Ed25519-capable openssl on a CI runner")
        pytest.skip("no Ed25519-capable openssl on this machine")
    monkeypatch.setenv("OPENSSL_BIN", OPENSSL)
    monkeypatch.setattr(console_receipt, "_OPENSSL", None, raising=False)
    monkeypatch.setattr(spoken_thread, "_VERIFIER", console_receipt.Verifier(
        key_loader=lambda: console_receipt.PublicKey.from_b64(V.PUBLIC_KEY_B64)))
    monkeypatch.setattr(infra_question, "ceo_ids", lambda: frozenset())


def signed(words: str, card: str) -> str:
    """His answer from the console, signed with the TEST key, posted by the
    pipeline's own key — the console's shape."""
    text = f"Answer from Test Owner (signed in to the console), 2026-12-12 11:00 PT:\n\n{words}"
    digest = console_receipt.answer_sha256(text)
    sig = V.b64url(V.sign(console_receipt.answer_signed_bytes(card, digest, V.ANSWER_USER,
                                                              SIGNED_AT), openssl=OPENSSL))
    return f"{text}\n\n" + console_receipt.answer_trailer(
        card=card, sha256=digest, user=V.ANSWER_USER, at=SIGNED_AT, kid=V.KID, sig=sig)


@pytest.mark.usefixtures("console_key")
class TestTheConsoleAnswer:
    def _node(self, words: str) -> dict:
        node = fixture("unanswered-thread")
        node["comments"]["nodes"].insert(0, {"body": signed(words, node["identifier"]),
                                             "createdAt": POSTED, "user": {"id": PIPE}})
        return node

    def test_a_signed_deploy_in_green_light_reads_deploy(self):
        question = infra_question.parse(self._node("deploy"), viewer=PIPE)
        assert question.answer == "deploy"
        assert question.lane == "Green Light" and not question.held
        assert question.answered_at == POSTED

    def test_a_signed_hold_reads_hold(self):
        assert infra_question.parse(self._node("Hold."), viewer=PIPE).answer == "hold"

    def test_a_signed_answer_edited_after_signing_is_no_answer(self):
        node = self._node("hold")
        top = node["comments"]["nodes"][0]
        top["body"] = top["body"].replace("\n\nhold\n", "\n\ndeploy\n", 1)
        assert infra_question.parse(node, viewer=PIPE).answer is None

    def test_find_reads_a_signed_answer_through_the_viewer(self, board):
        ident = board.load(fixture("unanswered-thread"))
        board.cards[ident]["thread"].append(
            {"body": signed("deploy", ident), "createdAt": POSTED, "user": {"id": PIPE}})
        assert find().answer == "deploy"


class _CouldNotCheck:
    """The console's key could not be read: every receipt is UNCHECKED."""

    def check_answer(self, body, *, card, created_at):
        return console_receipt.CouldNotCheck("the console's key could not be read")


def receipted(words: str, card: str) -> str:
    """A console answer carrying a receipt nobody could check — the signature
    is never read, so it needs no key."""
    text = f"Answer from Test Owner (signed in to the console), 2026-12-12 11:00 PT:\n\n{words}"
    return f"{text}\n\n" + console_receipt.answer_trailer(
        card=card, sha256=console_receipt.answer_sha256(text), user=V.ANSWER_USER,
        at=SIGNED_AT, kid=V.KID, sig="AAAA")


class TestAnUncheckedAnswer:
    """An answer whose receipt could not be checked is not his voice and its
    words are never read — but it is NEWER than what he said before it, so it
    withholds that too, rather than letting an older yes stand."""

    @pytest.fixture(autouse=True)
    def _unchecked(self, monkeypatch):
        monkeypatch.setattr(spoken_thread, "_VERIFIER", _CouldNotCheck())
        monkeypatch.setattr(infra_question, "ceo_ids", lambda: frozenset({CEO}))

    def _node(self, *comments: dict) -> dict:
        node = fixture("unanswered-thread")
        for comment in comments:
            node["comments"]["nodes"].insert(0, comment)
        return node

    def test_an_unchecked_deploy_is_no_answer_and_its_words_are_never_read(self):
        node = fixture("unanswered-thread")
        node = self._node({"body": receipted("deploy", node["identifier"]),
                           "createdAt": POSTED, "user": {"id": PIPE}})
        question = infra_question.parse(node, viewer=PIPE)
        assert question.answer is None
        assert question.lane == "Green Light" and not question.held

    def test_an_unchecked_answer_after_his_deploy_withholds_it(self):
        node = fixture("unanswered-thread")
        node = self._node(
            {"body": "deploy", "createdAt": "2026-12-12T18:59:00.000Z",
             "user": {"id": CEO}},
            {"body": receipted("hold", node["identifier"]),
             "createdAt": POSTED, "user": {"id": PIPE}})
        assert infra_question.parse(node, viewer=PIPE).answer is None

    def test_his_deploy_after_an_unchecked_answer_still_reads(self):
        node = fixture("unanswered-thread")
        node = self._node(
            {"body": receipted("hold", node["identifier"]),
             "createdAt": POSTED, "user": {"id": PIPE}},
            {"body": "deploy", "createdAt": "2026-12-12T19:01:00.000Z",
             "user": {"id": CEO}})
        assert infra_question.parse(node, viewer=PIPE).answer == "deploy"


# --------------------------------------------------------------------------- #
# the release that used it                                                     #
# --------------------------------------------------------------------------- #


class TestCloseReleased:
    def test_the_applied_card_is_released_and_done(self, board):
        ident = ask()
        board.say(ident, "deploy", CEO)
        infra_question.close_released(REPO, SURFACE, NEXT_BASE, applied=ident)
        assert (ident, f"Released as {NEXT_BASE}") in board.comments
        assert board.moves == [(ident, "Done")]
        assert find() is None, "a released question is never returned"

    def test_every_other_open_question_of_the_surface_is_superseded(self, board):
        applied = ask()
        other_base = ask(base="console/v1.3.0", fingerprint=OTHER_FP)
        closed = ask(base="console/v1.2.0")
        board.move(closed, "Canceled")
        other_surface = ask(surface="portal")
        infra_question.close_released(REPO, SURFACE, NEXT_BASE, applied=applied)
        said = {i: b for i, b in board.comments}
        assert said[other_base].startswith(
            f"↪️ infra-delete-superseded: console released as {NEXT_BASE} — "
            "this question no longer applies")
        assert pipeline_act.read_trailer(said[other_base])["act"] == "infra-delete-supersede"
        assert closed not in said and other_surface not in said
        assert board.lane(other_base) == "Green Light", "the sweep cancels it, not this"

    def test_a_question_from_before_the_first_tag_is_superseded_too(self, board):
        untagged = ask(base=None, fingerprint=OTHER_FP)
        infra_question.close_released(REPO, SURFACE, BASE, applied=None)
        assert [b for i, b in board.comments if i == untagged][0].startswith(
            f"↪️ infra-delete-superseded: console released as {BASE}")

    def test_a_release_with_no_yes_supersedes_every_open_question(self, board):
        ident = ask()
        infra_question.close_released(REPO, SURFACE, NEXT_BASE, applied=None)
        assert board.moves == []
        assert [b for i, b in board.comments if i == ident][0].startswith(
            "↪️ infra-delete-superseded: console released as")
        assert find() is None

    def test_a_second_close_writes_nothing_more(self, board):
        ident = ask()
        other = ask(fingerprint=OTHER_FP)
        infra_question.close_released(REPO, SURFACE, NEXT_BASE, applied=other)
        before = list(board.writes())
        infra_question.close_released(REPO, SURFACE, NEXT_BASE, applied=other)
        assert board.writes()[len(before):] == []
        assert ident in {i for i, _ in board.comments}

    def test_the_released_fixture_is_never_returned(self, board):
        board.load(fixture("released-thread"))
        assert find() is None


# --------------------------------------------------------------------------- #
# the act registry and the writer glossary                                     #
# --------------------------------------------------------------------------- #


class TestTheRegistry:
    ROWS = {
        "infra-delete-question-move": ("infra-delete-question-moved", "hold", "operator",
                                       "↻ infra-delete-question: now at"),
        "infra-delete-supersede": ("infra-delete-superseded", "recovery", "reconcile.py",
                                   "↪️ infra-delete-superseded:"),
    }

    def test_the_two_rows_sit_before_hand_work_overdue(self):
        doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
        names = [a["name"] for a in doc["acts"]]
        assert names[-2:] == ["hand-work-overdue", "promotion-stalled"]
        at = names.index("infra-delete-question-move")
        assert names[at + 1] == "infra-delete-supersede"
        assert names.index("reviewer-outage-fleet-wide") < at < names.index("hand-work-overdue")

    @pytest.mark.parametrize("name", sorted(ROWS))
    def test_each_row_is_the_console_s_table(self, name):
        tag, kind, actor, anchor = self.ROWS[name]
        row = pipeline_act.record(name)
        assert (row["tag"], row["kind"], row["state"], row["next_actor"]) == (
            tag, kind, "unchanged", actor)
        assert row["subscriber"] == "reconcile.yml"
        assert row["cadence_s"] is None and row["cadence_why"].strip()
        assert row["emits"] == {"file": "scripts/infra_question.py", "anchor": anchor}
        source = (ROOT / "scripts" / "infra_question.py").read_text(encoding="utf-8")
        assert source.count(anchor) == 1

    def test_released_as_is_declared_not_an_act(self):
        doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
        entries = [u for u in doc["unconverted"] if u["file"] == "scripts/infra_question.py"]
        assert len(entries) == 1
        assert entries[0]["kind"] == "not-an-act"
        assert "Released as" in entries[0]["anchor"]

    def test_the_registry_has_no_problem(self):
        assert pipeline_act.problems() == []

    def test_the_writer_glossary_defines_the_deploy_workflow_and_two_lanes_permit_it(self):
        """DRE-10150 landed the workflow and permitted it in the two lanes it
        writes: Green Light, where it files the question, and Done, where it
        closes the question its yes released."""
        contract = lane_contract.load()
        entry = contract["writers"]["infra-deploy.yml"]
        assert entry["path"] == ".github/workflows/infra-deploy.yml"
        assert "infra_question.ask" in entry["what"]
        permitted = []
        for lane in contract["lanes"]:
            who = ((lane.get("clauses") or {}).get("writers") or {}).get("who") or []
            if "infra-deploy.yml" in who:
                permitted.append(lane["name"])
        assert sorted(permitted) == ["Done", "Green Light"]
