"""RED-first: a bug's P0 to P5 level is one label on the card, read and
written through one module, with the ADR's six definitions as data (DRE-9962).

A level is the label `bug-level:P<n>`, beside Linear's own priority and never
in it. Anyone can put such a label on a card, so the label alone routes
nothing: `bug_level.confirmed_level` returns it only when the newest
bug-level receipt in the card's comment window, in the PIPELINE voice, names
the same level. The CEO re-rates a bug with a console-signed comment whose
first line under the console's heading opens `bug-level: P<n>`; the same words
in any other voice are not his.

Run: cd bureau-pipeline && python3 -m pytest tests/test_bug_level.py -v
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import bug_level  # noqa: E402
import console_receipt  # noqa: E402
import linear_ops  # noqa: E402

FLEET = "user-the-fleet"
SOMEONE = "user-somebody-else"
RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/1"
CARD = "DRE-1"

#: The six definitions as the ADR words them, at the sha config/bug-levels.json
#: names. A change to any one of them in the config fails here.
ADR = [
    ("P0", "Emergency",
     "Production is down, data is lost or at risk, or there is a security "
     "exposure."),
    ("P1", "Critical",
     "A customer-facing feature is broken with no workaround, or the pipeline "
     "cannot build, merge or release."),
    ("P2", "Major",
     "A real defect with a workaround, or a wrong result that is contained. "
     "Affects users or agents regularly."),
    ("P3", "Minor", "Low impact; few people hit it; easy to live with."),
    ("P4", "Cosmetic", "Looks wrong, works right. Wording, spacing, polish."),
    ("P5", "Wish",
     "Not really a defect: a nice-to-have or an idea filed as a bug."),
]


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------
def at(minute: int) -> str:
    return f"2026-12-01T10:{minute:02d}:00.000Z"


def comment(body, minute, *, by=FLEET):
    return {"body": body, "createdAt": at(minute),
            "user": {"id": by} if by else None}


def receipt(level, minute, *, how="set by triage", by=FLEET):
    return comment(f"🐞 bug-level: {level} · {how} · run {RUN}", minute, by=by)


def card(*labels, comments=None, identifier=CARD):
    """A card as a board read returns it: the API's window is newest first."""
    row = {"identifier": identifier,
           "labels": {"nodes": [{"name": name} for name in labels]}}
    if comments is not None:
        row["comments"] = {"nodes": list(reversed(comments))}
    return row


def heading(lead="Answer from"):
    return (f"{lead} the CEO (signed in to the console), "
            "2026-12-01 09:00 PT:")


def console_comment(words, minute, *, lead="Answer from"):
    """The console's answer shape on the pipeline's key — a real heading
    line, his words and a well-formed trailer. Whether the signature holds is
    the fake verifier's to say."""
    trailer = console_receipt.answer_trailer(
        card=CARD, sha256="0" * 64, user="console-user",
        at=at(minute)[:19] + "Z", kid="0" * 16, sig="A" * 86)
    body = f"{heading(lead)}\n\n{words}\n\n{trailer}"
    return comment(body, minute, by=FLEET)


class FakeVerifier:
    """`console_receipt.Verifier`, answering every receipt one way."""

    def __init__(self, why=None):
        self.why = why

    def check_answer(self, body, *, card, created_at):
        return self.why


class FakeLinear:
    """The four calls the writer makes, each one recorded in order."""

    def __init__(self, labels=()):
        self.labels = list(labels)
        self.requests: list[tuple] = []

    def get_issue(self, identifier, *, fresh=False):
        self.requests.append(("get_issue", identifier))
        return {"identifier": identifier,
                "labels": {"nodes": [{"name": n} for n in self.labels]}}

    def add_label(self, identifier, name):
        self.requests.append(("add_label", identifier, name))
        self.labels.append(name)

    def remove_label(self, identifier, name):
        self.requests.append(("remove_label", identifier, name))
        self.labels = [n for n in self.labels if n.lower() != name.lower()]

    def cmd_comment(self, identifier, body, *flags):
        self.requests.append(("cmd_comment", identifier, body))
        return None

    def writes(self, kind):
        return [r for r in self.requests if r[0] == kind]


# --------------------------------------------------------------------------
# the contract
# --------------------------------------------------------------------------
def test_the_contract_names():
    assert bug_level.BUG_LABEL == "Bug"
    assert bug_level.LABEL_PREFIX == "bug-level:"
    assert bug_level.RECEIPT == "🐞 bug-level:"
    assert bug_level.LEVELS == ("P0", "P1", "P2", "P3", "P4", "P5")
    assert bug_level.HOWS == (
        "set by triage", "confirmed by the critic", "lowered by the critic",
        "re-rated by the CEO", "restored", "carried forward")


def test_each_level_label_is_spelled_out_and_matches_the_prefix():
    """`set_level` writes the label from `LEVEL_LABEL`, spelled out so the
    label-writer guard (`scripts/label_writers.py`) can read every label it
    can write; it cannot drift from `LABEL_PREFIX`."""
    assert tuple(bug_level.LEVEL_LABEL) == bug_level.LEVELS
    for lv in bug_level.LEVELS:
        assert bug_level.LEVEL_LABEL[lv] == f"{bug_level.LABEL_PREFIX}{lv}"


@pytest.mark.parametrize("level,needs", [
    ("P0", True), ("P1", True), ("P2", True),
    ("P3", False), ("P4", False), ("P5", False),
])
def test_critic_confirms_reads_the_config_for_the_triage_pass(level, needs):
    """`critic_confirms` is the writer's question — whether the triage pass
    waits for the critic before it posts a receipt — read from the config."""
    assert bug_level.critic_confirms(level) is needs


def test_confirmed_level_does_not_read_how_the_receipt_came_to_be():
    """The critic's confirmation is enforced where the receipt is written
    (the triage pass), not where it is read: a PIPELINE receipt naming P1
    confirms P1 whatever its `how`."""
    row = card("Bug", "bug-level:P1",
               comments=[receipt("P1", 1, how="set by triage")])
    assert bug_level.critic_confirms("P1") is True
    assert bug_level.confirmed_level(row, FLEET) == "P1"
    assert bug_level.front_of_queue(row, FLEET) is True


def test_the_config_holds_the_six_adr_definitions_word_for_word():
    data = json.loads((ROOT / "config" / "bug-levels.json").read_text())
    assert set(data) == {"source", "levels", "critic_confirms",
                         "front_of_queue", "groomer_batches", "skip_limits"}
    assert data["source"]["repo"] == "dreadnought-foundry/agent-bureau"
    assert data["source"]["path"] == \
        "architecture/decisions/adr-bug-priority-scale.md"
    assert re.fullmatch(r"[0-9a-f]{40}", data["source"]["sha"])
    assert [(row["level"], row["name"], row["definition"])
            for row in data["levels"]] == ADR
    assert data["critic_confirms"] == ["P0", "P1", "P2"]
    assert data["front_of_queue"] == ["P0", "P1", "P2"]
    assert data["groomer_batches"] == ["P3", "P4", "P5"]
    assert data["skip_limits"] == ["P0", "P1"]


def test_definitions_returns_the_six_from_the_config():
    rows = bug_level.definitions()
    assert [(r["level"], r["name"], r["definition"]) for r in rows] == ADR
    rows[0]["definition"] = "changed by a caller"
    assert bug_level.definitions()[0]["definition"] == ADR[0][2]


def test_rank_orders_p0_first():
    assert [bug_level.rank(lv) for lv in bug_level.LEVELS] == [0, 1, 2, 3, 4, 5]
    with pytest.raises(ValueError):
        bug_level.rank("P6")


def test_is_bug_reads_the_bug_label():
    assert bug_level.is_bug(card("Bug", "repo:portico"))
    assert not bug_level.is_bug(card("repo:portico", "bug-level:P1"))
    assert not bug_level.is_bug({"identifier": CARD})


# --------------------------------------------------------------------------
# level_of — the label as it stands, confirmed or not
# --------------------------------------------------------------------------
def test_level_of_reads_exactly_one_label():
    assert bug_level.level_of(card("Bug", "bug-level:P2")) == "P2"


@pytest.mark.parametrize("labels", [
    ("Bug",),
    ("Bug", "bug-level:P1", "bug-level:P3"),
    ("Bug", "bug-level:P1", "bug-level:P1x"),
    ("Bug", "bug-level:P6"),
    ("Bug", "bug-level:urgent"),
])
def test_level_of_is_none_for_none_two_or_an_unknown_level(labels):
    assert bug_level.level_of(card(*labels)) is None


def test_level_of_reads_a_plain_list_of_label_names_too():
    assert bug_level.level_of({"labels": ["Bug", "bug-level:P4"]}) == "P4"


def test_levels_on_lists_every_level_label_in_order():
    assert bug_level.levels_on(card("bug-level:P3", "Bug", "bug-level:P0",
                                    "bug-level:P9")) == ["P3", "P0"]


# --------------------------------------------------------------------------
# receipts — only the PIPELINE voice
# --------------------------------------------------------------------------
def test_receipts_are_oldest_to_newest_with_level_how_and_time():
    nodes = [receipt("P1", 1), comment("unrelated", 2),
             receipt("P3", 3, how="lowered by the critic from P1: rare")]
    found = bug_level.receipts(nodes, FLEET, card=CARD)
    assert [(r.level, r.how, r.created_at) for r in found] == [
        ("P1", "set by triage", at(1)),
        ("P3", "lowered by the critic from P1: rare", at(3))]


def test_a_hand_typed_receipt_from_a_persons_account_is_not_counted():
    nodes = [receipt("P1", 1), receipt("P0", 2, by=SOMEONE)]
    assert [r.level for r in bug_level.receipts(nodes, FLEET, card=CARD)] \
        == ["P1"]


def test_a_receipt_from_an_integration_or_an_unknown_viewer_is_not_counted():
    assert bug_level.receipts([receipt("P1", 1, by=None)], FLEET,
                              card=CARD) == []
    assert bug_level.receipts([receipt("P1", 1)], None, card=CARD) == []


def test_a_receipt_must_open_the_first_line():
    nodes = [comment(f"note\n🐞 bug-level: P1 · set by triage · run {RUN}", 1)]
    assert bug_level.receipts(nodes, FLEET, card=CARD) == []


# --------------------------------------------------------------------------
# confirmed_level and front_of_queue — only a confirmed level routes
# --------------------------------------------------------------------------
@pytest.mark.parametrize("comments", [
    [],
    [receipt("P4", 1)],
    [receipt("P1", 1, by=SOMEONE)],
    None,
])
def test_a_p1_label_without_a_matching_pipeline_receipt_is_unconfirmed(comments):
    row = card("Bug", "bug-level:P1", comments=comments)
    assert bug_level.level_of(row) == "P1"
    assert bug_level.confirmed_level(row, FLEET) is None
    assert bug_level.front_of_queue(row, FLEET) is False


def test_the_newest_pipeline_receipt_naming_p1_confirms_it():
    row = card("Bug", "bug-level:P1",
               comments=[receipt("P4", 1), receipt("P1", 2),
                         receipt("P0", 3, by=SOMEONE)])
    assert bug_level.confirmed_level(row, FLEET) == "P1"
    assert bug_level.front_of_queue(row, FLEET) is True


def test_a_newer_p3_receipt_unconfirms_the_same_p1_label():
    row = card("Bug", "bug-level:P1",
               comments=[receipt("P1", 1), receipt("P3", 2)])
    assert bug_level.confirmed_level(row, FLEET) is None
    assert bug_level.front_of_queue(row, FLEET) is False


def test_a_confirmed_level_on_a_card_that_is_not_a_bug_is_not_front_of_queue():
    row = card("bug-level:P1", comments=[receipt("P1", 1)])
    assert bug_level.confirmed_level(row, FLEET) == "P1"
    assert bug_level.front_of_queue(row, FLEET) is False


def test_the_window_order_is_linears_newest_first():
    """`card()` reverses the list the way the API serves it; a reader that
    took the API's order as oldest first would see P1 as the newest here."""
    row = card("Bug", "bug-level:P3",
               comments=[receipt("P1", 1), receipt("P3", 2)])
    assert bug_level.confirmed_level(row, FLEET) == "P3"


def test_a_receipt_carrying_a_console_trailer_never_asks_the_verifier():
    """A comment with an answer trailer is never the PIPELINE voice, so the
    confirmed read never fetches the console's key."""
    body = (f"🐞 bug-level: P1 · set by triage · run {RUN}\n\n"
            + console_receipt.answer_trailer(
                card=CARD, sha256="0" * 64, user="console-user",
                at="2026-12-01T10:01:00Z", kid="0" * 16, sig="A" * 86))

    class Exploding:
        def check_answer(self, *a, **k):
            raise AssertionError("the console's key was asked for")

    nodes = [comment(body, 1)]
    assert bug_level.receipts(nodes, FLEET, card=CARD,
                              verifier=Exploding()) == []
    row = card("Bug", "bug-level:P1", comments=nodes)
    assert bug_level.confirmed_level(row, FLEET) is None


# --------------------------------------------------------------------------
# batched_by_groomer
# --------------------------------------------------------------------------
@pytest.mark.parametrize("level", ["P3", "P4", "P5"])
def test_a_confirmed_p3_to_p5_bug_is_batched_by_the_groomer(level):
    row = card("Bug", f"bug-level:{level}", comments=[receipt(level, 1)])
    assert bug_level.batched_by_groomer(row, FLEET) is True
    assert bug_level.front_of_queue(row, FLEET) is False


def test_a_p4_label_with_no_receipt_is_not_batched():
    row = card("Bug", "bug-level:P4", comments=[])
    assert bug_level.batched_by_groomer(row, FLEET) is False


@pytest.mark.parametrize("level", ["P0", "P1", "P2"])
def test_a_confirmed_p0_to_p2_is_not_batched(level):
    row = card("Bug", f"bug-level:{level}", comments=[receipt(level, 1)])
    assert bug_level.batched_by_groomer(row, FLEET) is False


def test_a_confirmed_p4_on_a_card_that_is_not_a_bug_is_not_batched():
    row = card("bug-level:P4", comments=[receipt("P4", 1)])
    assert bug_level.batched_by_groomer(row, FLEET) is False


# --------------------------------------------------------------------------
# skips and skips_limits — P0 and P1 skip the limits (DRE-10067)
# --------------------------------------------------------------------------
def test_skip_limits_is_read_from_the_config():
    data = json.loads((ROOT / "config" / "bug-levels.json").read_text())
    assert bug_level.SKIP_LIMITS == tuple(data["skip_limits"]) == ("P0", "P1")


@pytest.mark.parametrize("level, skips", [
    ("P0", True), ("P1", True), ("P2", False), ("P3", False),
    ("P4", False), ("P5", False), (None, False), ("P6", False), ("", False),
])
def test_skips_is_true_for_p0_and_p1_alone(level, skips):
    assert bug_level.skips(level) is skips


def test_skips_follows_the_config_not_a_list_in_code(monkeypatch):
    """Drop P1 from the file's `skip_limits` and P1 no longer skips."""
    data = json.loads((ROOT / "config" / "bug-levels.json").read_text())
    data["skip_limits"] = ["P0"]
    monkeypatch.setattr(bug_level, "_config", lambda: data)
    assert bug_level.skips("P0") is True
    assert bug_level.skips("P1") is False


@pytest.mark.parametrize("level", ["P0", "P1"])
def test_a_confirmed_p0_or_p1_bug_skips_the_limits(level):
    row = card("Bug", f"bug-level:{level}", comments=[receipt(level, 1)])
    assert bug_level.skips_limits(row, FLEET) is True


def test_a_confirmed_p2_bug_does_not_skip_the_limits():
    row = card("Bug", "bug-level:P2", comments=[receipt("P2", 1)])
    assert bug_level.front_of_queue(row, FLEET) is True
    assert bug_level.skips_limits(row, FLEET) is False


def test_a_p0_label_with_no_receipt_does_not_skip_the_limits():
    row = card("Bug", "bug-level:P0", comments=[])
    assert bug_level.skips_limits(row, FLEET) is False


def test_a_p0_label_whose_newest_receipt_names_another_level_does_not_skip():
    row = card("Bug", "bug-level:P0",
               comments=[receipt("P0", 1), receipt("P2", 2)])
    assert bug_level.skips_limits(row, FLEET) is False


def test_a_p0_label_read_with_no_comment_window_does_not_skip():
    row = card("Bug", "bug-level:P0", comments=None)
    assert bug_level.skips_limits(row, FLEET) is False


def test_a_confirmed_p0_on_a_card_with_no_bug_label_does_not_skip():
    row = card("bug-level:P0", comments=[receipt("P0", 1)])
    assert bug_level.confirmed_level(row, FLEET) == "P0"
    assert bug_level.skips_limits(row, FLEET) is False


def test_a_hand_typed_p0_receipt_from_a_persons_account_does_not_skip():
    row = card("Bug", "bug-level:P0", comments=[receipt("P0", 1, by=SOMEONE)])
    assert bug_level.skips_limits(row, FLEET) is False


# --------------------------------------------------------------------------
# set_level — the one writer
# --------------------------------------------------------------------------
def test_set_level_leaves_exactly_the_one_label_and_posts_one_receipt():
    lin = FakeLinear(["Bug", "bug-level:P1", "bug-level:P5"])
    body = bug_level.set_level(CARD, "P3", "set by triage", run_url=RUN,
                               lops=lin)
    assert [n for n in lin.labels if n.startswith("bug-level:")] \
        == ["bug-level:P3"]
    assert "Bug" in lin.labels
    comments = lin.writes("cmd_comment")
    assert comments == [("cmd_comment", CARD,
                         f"🐞 bug-level: P3 · set by triage · run {RUN}")]
    assert body == comments[0][2]


def test_set_level_on_a_card_already_carrying_that_label_writes_no_label():
    lin = FakeLinear(["Bug", "bug-level:P2"])
    bug_level.set_level(CARD, "P2", "confirmed by the critic", run_url=RUN,
                        lops=lin)
    assert lin.writes("add_label") == []
    assert lin.writes("remove_label") == []
    assert len(lin.writes("cmd_comment")) == 1


def test_set_level_posts_one_receipt_per_call():
    lin = FakeLinear(["Bug"])
    bug_level.set_level(CARD, "P1", "set by triage", run_url=RUN, lops=lin)
    bug_level.set_level(CARD, "P1", "carried forward", run_url=RUN, lops=lin)
    assert [r[2] for r in lin.writes("cmd_comment")] == [
        f"🐞 bug-level: P1 · set by triage · run {RUN}",
        f"🐞 bug-level: P1 · carried forward · run {RUN}"]
    assert lin.writes("add_label") == [("add_label", CARD, "bug-level:P1")]


def test_the_lowered_receipt_names_the_level_it_came_from_and_why():
    lin = FakeLinear(["Bug", "bug-level:P1"])
    bug_level.set_level(CARD, "P3", "lowered by the critic from P1",
                        reason="one user, once, with a workaround",
                        run_url=RUN, lops=lin)
    (posted,) = lin.writes("cmd_comment")
    assert posted[2] == ("🐞 bug-level: P3 · lowered by the critic from P1: "
                         f"one user, once, with a workaround · run {RUN}")


def test_every_receipt_set_level_writes_is_read_back_by_receipts():
    for how, reason in [("set by triage", None),
                        ("confirmed by the critic", None),
                        ("lowered by the critic from P0", "contained"),
                        ("re-rated by the CEO", None),
                        ("restored", None), ("carried forward", None)]:
        lin = FakeLinear(["Bug"])
        bug_level.set_level(CARD, "P2", how, reason=reason, run_url=RUN,
                            lops=lin)
        (posted,) = lin.writes("cmd_comment")
        (found,) = bug_level.receipts([comment(posted[2], 1)], FLEET,
                                      card=CARD)
        assert found.level == "P2"
        assert found.how == (f"{how}: {reason}" if reason else how)


def test_set_level_reads_the_run_url_from_the_environment(monkeypatch):
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "dreadnought-foundry/x")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    lin = FakeLinear(["Bug"])
    bug_level.set_level(CARD, "P4", "set by triage", lops=lin)
    (posted,) = lin.writes("cmd_comment")
    assert posted[2].endswith(
        "· run https://github.com/dreadnought-foundry/x/actions/runs/42")


@pytest.mark.parametrize("level,how,reason", [
    ("P2", "guessed", None),
    ("P2", "set by the filer", None),
    ("P2", "Set by triage", None),
    ("P3", "lowered by the critic from P1", None),
    ("P3", "lowered by the critic from P1", "   "),
    ("P3", "lowered by the critic", "no from-level named"),
    ("P1", "lowered by the critic from P3", "that is raising it"),
    ("P1", "lowered by the critic from P1", "the same level"),
    ("P2", "set by triage", "a reason only a lowering carries"),
    ("P6", "set by triage", None),
    ("P3", "lowered by the critic from P1", "two\nlines"),
])
def test_set_level_refuses_before_any_request(level, how, reason):
    lin = FakeLinear(["Bug", "bug-level:P1"])
    with pytest.raises(ValueError):
        bug_level.set_level(CARD, level, how, reason=reason, run_url=RUN,
                            lops=lin)
    assert lin.requests == []


def test_set_level_says_when_the_receipt_did_not_land():
    class Full(FakeLinear):
        def cmd_comment(self, identifier, body, *flags):
            super().cmd_comment(identifier, body)
            return linear_ops.COMMENT_CAP_CONDITION

    lin = Full(["Bug"])
    with pytest.raises(RuntimeError):
        bug_level.set_level(CARD, "P2", "set by triage", run_url=RUN,
                            lops=lin)


# --------------------------------------------------------------------------
# clear_level
# --------------------------------------------------------------------------
def test_clear_level_takes_every_level_label_off_and_posts_nothing():
    lin = FakeLinear(["Bug", "bug-level:P1", "repo:portico", "bug-level:P9"])
    removed = bug_level.clear_level(CARD, lops=lin)
    assert removed == ["bug-level:P1", "bug-level:P9"]
    assert lin.labels == ["Bug", "repo:portico"]
    assert lin.writes("cmd_comment") == []
    assert lin.writes("add_label") == []


def test_clear_level_on_a_card_with_none_writes_nothing():
    lin = FakeLinear(["Bug"])
    assert bug_level.clear_level(CARD, lops=lin) == []
    assert lin.writes("remove_label") == []


# --------------------------------------------------------------------------
# ceo_rerating — the console-signed voice and no other
# --------------------------------------------------------------------------
@pytest.mark.parametrize("lead", console_receipt.HEADING_LEADS)
def test_a_console_signed_rerating_under_a_real_heading_reads_as_his(lead):
    nodes = [console_comment("bug-level: P2\n\nIt only hits one portal.", 5,
                             lead=lead)]
    assert console_receipt.HEADING_LINE.match(heading(lead))
    assert bug_level.ceo_rerating(nodes, FLEET, card=CARD,
                                  verifier=FakeVerifier()) == ("P2", at(5))


def test_the_newest_rerating_wins():
    nodes = [console_comment("bug-level: P4", 1),
             console_comment("bug-level: P1", 2)]
    assert bug_level.ceo_rerating(nodes, FLEET, card=CARD,
                                  verifier=FakeVerifier()) == ("P1", at(2))


def test_the_level_is_never_read_off_the_heading_line():
    nodes = [console_comment("Thanks, leave it as it is.", 1)]
    assert bug_level.ceo_rerating(nodes, FLEET, card=CARD,
                                  verifier=FakeVerifier()) is None


@pytest.mark.parametrize("by", [SOMEONE, FLEET, None])
def test_the_same_words_in_any_other_voice_are_not_his(by):
    body = f"{heading()}\n\nbug-level: P2"
    for nodes in ([comment(body, 1, by=by)],
                  [comment("bug-level: P2", 1, by=by)]):
        assert bug_level.ceo_rerating(nodes, FLEET, card=CARD,
                                      verifier=FakeVerifier()) is None


def test_a_refused_console_rerating_is_not_his():
    nodes = [console_comment("bug-level: P0", 1)]
    assert bug_level.ceo_rerating(
        nodes, FLEET, card=CARD,
        verifier=FakeVerifier(why="the signature does not verify")) is None


def test_an_unchecked_rerating_raises_cannot_tell():
    nodes = [console_comment("bug-level: P0", 1)]
    with pytest.raises(bug_level.CannotTell):
        bug_level.ceo_rerating(
            nodes, FLEET, card=CARD,
            verifier=FakeVerifier(why=console_receipt.CouldNotCheck("timeout")))


def test_an_unchecked_rerating_newer_than_his_verified_one_raises():
    nodes = [console_comment("bug-level: P3", 1),
             console_comment("bug-level: P0", 2)]
    verdicts = iter([None, console_receipt.CouldNotCheck("timeout")])

    class Mixed:
        def check_answer(self, body, *, card, created_at):
            return next(verdicts)

    with pytest.raises(bug_level.CannotTell):
        bug_level.ceo_rerating(nodes, FLEET, card=CARD, verifier=Mixed())


def test_an_unchecked_comment_about_anything_else_is_ignored():
    nodes = [console_comment("bug-level: P3", 1),
             console_comment("Ship it.", 2)]
    verdicts = iter([None, console_receipt.CouldNotCheck("timeout")])

    class Mixed:
        def check_answer(self, body, *, card, created_at):
            return next(verdicts)

    assert bug_level.ceo_rerating(nodes, FLEET, card=CARD,
                                  verifier=Mixed()) == ("P3", at(1))


def test_the_module_reads_the_first_line_through_groom_priority():
    source = (ROOT / "scripts" / "bug_level.py").read_text()
    assert "groom_priority._first_line(" in source
    assert "COUNTED" not in source


def test_the_module_holds_no_user_id_email_or_persons_name():
    source = (ROOT / "scripts" / "bug_level.py").read_text()
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", source)
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
                         r"[0-9a-f]{4}-[0-9a-f]{12}", source, re.I)
    assert not re.search(r"\b(?:Sid|Siddharth|Frederick)\b", source)
    assert "user-" not in source
