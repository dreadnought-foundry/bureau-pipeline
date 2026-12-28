"""DRE-13906: what a private fix's review found stands on its card, and no run of ours reads it.

A run that hands a card's comments to an agent, or prints them, would carry the reason
into a public log or a public comment. So both ways a card is read hide it.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import bureau_read  # noqa: E402
import linear_ops  # noqa: E402
import private_finding  # noqa: E402

REASON = "the made-up door opens without a key"
FOUND = private_finding.note(REASON)


def test_the_note_says_what_it_is_and_hides_as_one():
    assert FOUND.startswith(private_finding.OPENING) and FOUND.endswith(REASON)
    assert private_finding.hide({"body": FOUND}) == {"body": private_finding.HIDDEN}
    assert private_finding.HIDDEN.startswith(private_finding.OPENING), "it still counts as one"


@pytest.mark.parametrize("found", [FOUND, f"\n  {FOUND}", f"**{FOUND}", f"> {FOUND}"])
def test_it_is_hidden_wherever_it_stands_in_an_answer(found):
    answer = {"issues": {"nodes": [{"comments": {"nodes": [
        {"body": "ordinary"}, {"body": found, "createdAt": "x"}]}}]}}
    hidden = private_finding.hide(answer)
    assert REASON not in json.dumps(hidden)
    assert hidden["issues"]["nodes"][0]["comments"]["nodes"][0] == {"body": "ordinary"}
    assert hidden["issues"]["nodes"][0]["comments"]["nodes"][1]["createdAt"] == "x"


@pytest.mark.parametrize("other", [None, 3, [], {}, {"body": None}, {"body": "x"}, {"title": FOUND}])
def test_anything_else_is_left_as_it_is(other):
    assert private_finding.hide(other) == other


def test_a_comment_that_only_speaks_of_one_is_left_alone():
    said = {"body": f"See the comment that opens {private_finding.OPENING!r}."}
    assert private_finding.hide(dict(said)) == said


def test_every_answer_of_linears_is_hidden(monkeypatch):
    monkeypatch.setattr(linear_ops, "_send", lambda *a, **k: {"data": {"issue": {"comments": {
        "nodes": [{"body": FOUND}]}}}})
    said = linear_ops.gql("query { issue(id: \"DRE-1\") { comments { nodes { body } } } }")
    assert said["issue"]["comments"]["nodes"] == [{"body": private_finding.HIDDEN}]


def test_every_answer_of_the_doors_is_hidden():
    node = {"identifier": "DRE-1", "comments": {"nodes": [{"body": FOUND}]}}
    read = bureau_read._accept(
        {"schema": bureau_read.SCHEMA, "verdict": "FRESH",
         "freshness": {"as_of": "2026-12-27T00:00:00Z", "age_seconds": 1},
         "issues": {"nodes": [node]}},
        max_age=60, shape={"identifier": None}, relations=False)
    assert read.nodes[0]["comments"]["nodes"] == [{"body": private_finding.HIDDEN}]


def test_a_note_linear_refuses_for_its_size_is_not_split(monkeypatch):
    """A later part would open with a number and not with what it is, so nothing would hide it."""
    sent = []

    def refuse(_card, _id, body):
        sent.append(body)
        raise linear_ops.BodyTooLong("too long", limit=1000)

    monkeypatch.setattr(linear_ops, "_comment_target", lambda _card: "id")
    monkeypatch.setattr(linear_ops, "_create_comment", refuse)
    with pytest.raises(linear_ops.BodyTooLong):
        linear_ops.cmd_comment("DRE-1", private_finding.note(REASON * 90))
    assert len(sent) == 1
