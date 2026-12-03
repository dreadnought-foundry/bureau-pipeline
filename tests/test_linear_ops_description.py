"""Tests for `linear_ops.py description` (DRE-1481).

The visual-QA stage reads a card's description to find its **Design:** ref,
which is the authoritative source (the PR body is agent-authored). The command
must print the raw description to stdout and degrade quietly (empty output, no
crash) when a card has no description — so the planner reads "no design ref"
rather than the stage erroring out and wedging the gate.
"""

import io
import os
import sys
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import linear_ops  # noqa: E402


def _description(payload):
    buf = io.StringIO()
    with patch.object(linear_ops, "gql", return_value=payload):
        with redirect_stdout(buf):
            linear_ops.cmd_description("DRE-1481")
    return buf.getvalue()


def _card(description):
    """The read door's Linear copy answering for DRE-1481 (DRE-9310)."""
    return {"issues": {"nodes": [{"id": "uuid-1481", "identifier": "DRE-1481",
                                  "description": description}]}}


def test_prints_raw_description():
    body = "**Repo:** agent-bureau\n\n**Design:** console/design/images/screens/desktop/board.png"
    out = _description(_card(body))
    assert out == body
    assert "**Design:**" in out


def test_empty_description_prints_nothing():
    assert _description(_card(None)) == ""
    assert _description(_card("")) == ""


def test_missing_issue_prints_nothing_no_crash():
    assert _description({"issues": {"nodes": []}}) == ""
    assert _description({"issues": None}) == ""
    assert _description({}) == ""


# --- child-descriptions (DRE-2720) -------------------------------------------
#
# The plan run needs the epic's children's bodies to decide whether the epic
# is UI work — a card carrying a **Design:** ref is evidence, the planner's
# own say-so is not. A childless epic or a body-less child prints nothing, as
# `description` degrades. An epic Linear returns no card for is not childless:
# since DRE-9555 the children are `door_reads`' and its copy raises
# `LinearError` for it, so the step fails rather than read "no design refs".


def _children(nodes):
    """The command over `nodes`, as `door_reads.children` hands them back
    (DRE-9555): the door's read, else its Linear copy."""
    import door_reads

    asked = []

    def children(identifier, **kw):
        asked.append((identifier, kw.get("relations", False)))
        return nodes

    def no_linear(query, *_a, **_k):
        raise AssertionError(f"Linear was asked: {query[:80]!r}")

    buf = io.StringIO()
    with patch.object(door_reads, "children", side_effect=children), \
            patch.object(linear_ops, "gql", side_effect=no_linear):
        with redirect_stdout(buf):
            linear_ops.cmd_child_descriptions("DRE-2668")
    assert asked == [("DRE-2668", False)]
    return buf.getvalue()


def test_child_descriptions_prints_every_child_body():
    out = _children([
        {"description": "Build the board.\n**Design:** screens/board.png"},
        {"description": "Wire the relay."},
    ])
    assert "**Design:** screens/board.png" in out
    assert "Wire the relay." in out


def test_child_descriptions_survives_a_body_less_child():
    out = _children([
        {"description": None},
        {"description": "Wire the relay."},
    ])
    assert "Wire the relay." in out


def test_child_descriptions_on_a_childless_epic_prints_nothing():
    assert _children([]) == ""


def test_child_descriptions_raises_for_an_epic_linear_returns_no_card_for(monkeypatch):
    """The copy's answer for a card Linear returns no issue for (DRE-9555):
    its children cannot be read, and are never said to be none."""
    import pytest

    monkeypatch.setenv("BUREAU_READ", "off")
    buf = io.StringIO()
    with patch.object(linear_ops, "gql", return_value={"issue": None}):
        with redirect_stdout(buf), pytest.raises(linear_ops.LinearError,
                                                 match="no card"):
            linear_ops.cmd_child_descriptions("DRE-404")
    assert buf.getvalue() == ""


def test_child_descriptions_docstring_names_the_raise():
    doc = " ".join((linear_ops.cmd_child_descriptions.__doc__ or "").split())
    assert "rather than the step erroring out" not in doc
    assert "LinearError" in doc
