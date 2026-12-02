"""A comment thread carries WHO wrote each comment (DRE-2721 review).

`comment_bodies()` asked Linear for a fifty-comment window of
`nodes { body }` — bodies and nothing else. Anything reading a record out of that thread therefore
believed every commenter on the card equally, and `plan_critic.py` reads this
gate's whole round history out of it: two stray comments carrying a forged
`plan-critic: ... result=SEND_BACK` line were enough to override a real
rejection and promote an epic's children to build.

The fix is authorship at the fetch seam, where the Linear client already lives.
Every unattended write goes through the FLEET key, which resolves to the one
fleet user `Agent-Bureau` (`config/linear-identities.json`, DRE-3172 — before
that it resolved to the operator's own user), so "the pipeline wrote this" is
exactly "the fleet user wrote this". It is computed from the key THIS process
runs under: on the operator's machine `viewer` is `bureau-tools` instead, and a
fleet-written comment then reads as somebody else's — the safe direction. A bot
actor's comment has no `user` at all and is somebody else's integration — the
same rule README already states for break-glass labels.

Run: cd bureau-pipeline && python3 -m pytest tests/test_linear_comment_authorship.py -v
"""
from __future__ import annotations

import io
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import linear_ops  # noqa: E402

ME = "user-the-pipelines-own-key"

# NEWEST FIRST, the order Linear answers a comment window in (DRE-3250) — the
# readers below reverse it once and report the thread oldest→newest.
NODES = [
    {"body": "an integration's post", "user": None},
    {"body": "a teammate's note", "user": {"id": "user-somebody-else"}},
    {"body": "the pipeline's own round marker", "user": {"id": ME}},
]


def _linear(viewer=ME, nodes=NODES, seen=None):
    """Linear as the thread read meets it since DRE-9310: the read door's
    Linear copy answers the card's comments (`number: {in: $numbers}`), and the
    viewer is its own `query { viewer { id } }`."""
    def gql(query, variables=None):
        if seen is not None:
            seen.append(query)
        if "number: {in: $numbers}" in query:
            return {"issues": {"nodes": [{
                "id": "uuid-2721", "identifier": "DRE-2721",
                "comments": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                             "nodes": list(nodes)}}]}}
        if query.strip() == "query { viewer { id } }":
            return {"viewer": {"id": viewer} if viewer else None}
        raise AssertionError(f"unexpected Linear read: {query}")
    return gql


def test_only_the_keys_own_comments_are_pipeline_authored():
    with patch.object(linear_ops, "gql", _linear()):
        rows = linear_ops.comment_records("DRE-2721")
    assert [r["body"] for r in rows] == [
        "the pipeline's own round marker",
        "a teammate's note",
        "an integration's post",
    ]
    assert [r["authored_by_pipeline"] for r in rows] == [True, False, False]


def test_the_query_actually_asks_who_wrote_each_comment():
    """The whole defect was a query that never selected an author — a filter
    written against data that is not fetched silently passes everything."""
    seen = []
    with patch.object(linear_ops, "gql", _linear(nodes=[], seen=seen)):
        linear_ops.comment_records("DRE-2721")
    (thread,) = [q for q in seen if "number: {in: $numbers}" in q]
    assert "user { id }" in thread
    assert any("viewer" in q for q in seen)


def test_an_unknown_viewer_trusts_nobody():
    """If the key cannot say who it is, it cannot vouch for anyone. Failing to
    'nothing is the pipeline's' is the safe direction: the round history reads
    as absent rather than as whatever a stranger wrote."""
    with patch.object(linear_ops, "gql", _linear(viewer=None)):
        rows = linear_ops.comment_records("DRE-2721")
    assert [r["authored_by_pipeline"] for r in rows] == [False, False, False]


def test_dump_comments_still_prints_bare_bodies_by_default():
    """model_fallback.py and reconcile.py read this shape — it must not move."""
    with patch.object(linear_ops, "gql", _linear()):
        buf = io.StringIO()
        with redirect_stdout(buf):
            linear_ops.cmd_dump_comments("DRE-2721")
    assert json.loads(buf.getvalue()) == [
        "the pipeline's own round marker",
        "a teammate's note",
        "an integration's post",
    ]


def test_dump_comments_with_authors_prints_records():
    with patch.object(linear_ops, "gql", _linear()):
        buf = io.StringIO()
        with redirect_stdout(buf):
            linear_ops.cmd_dump_comments("DRE-2721", "--with-authors")
    rows = json.loads(buf.getvalue())
    assert [r["authored_by_pipeline"] for r in rows] == [True, False, False]
    assert rows[0]["body"] == "the pipeline's own round marker"
