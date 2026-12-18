"""A documents card labeled `no-code` closes when its pull request merges (DRE-11324).

THE GAP: on 2026-12-17 at least eleven documents cards — a spec, a record or a
drawing whose whole deliverable was the merged file — stayed open after their
pull requests merged, because each carried `no-code` and the merge-close guard
(DRE-3119) leaves every `no-code` card open. Closing them by hand then tripped
agent-bureau's relay lane guard, which sends a `no-code` card reaching Done
with no record in the hour before back to Queued.

THE RULE UNDER TEST — one more case in `linear_ops.merge_close_ruling`, beside
the `PROOF:` case, asked only while `config/docs-merge-close.json` says
`live: true` (shipped off, until the lane guard treats the close as a record).
All three must hold:

  1. the card is not a person's step — none of `agent:ops`, `operator-step`,
     `needs-human`, `hand-built`, `break-glass`, no break-glass review owed,
     no `[OPERATOR]` / `OPERATOR` / `DEMO:` / `PROOF:` title, not an epic;
  2. every file the merged pull request changed is `docs` to
     `check_tdd_commits.classify_path(path)`, path alone;
  3. `_merge_evidence_gap` finds no gap — merged, on the card's own branch,
     the critic's latest verdict APPROVE at the merged head.

Then both callers (`_card_done` and reconcile's merged-PR backstop) post the
one close note FIRST and move the card to Done SECOND, so the lane guard can
find the record in the hour before the Done. Anything short of that, or the
switch off, is today's behavior exactly.

THE REPLAY: the six portico false closes the guard was written for
(`tests/fixtures/portico-false-closes.json`, seven rows) all stay open with
the switch on and a documents-only, approved stand-in pull request. Rule 1
alone holds the five `OPERATOR` rows, which carry `no-code`; the two `DEMO:`
rows carry no `no-code` label, so the documents case is never asked for them
and the `DEMO:` arm of the guard holds them, as it does today.

Run: cd bureau-pipeline && python3 -m pytest tests/test_card_done_documents_close.py -v
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")
os.environ.setdefault("GH_TOKEN", "x")

import linear_ops  # noqa: E402
import proof_record  # noqa: E402
import reconcile  # noqa: E402

CARD = "DRE-11298"
PR_URL = "https://github.com/dreadnought-foundry/portico/pull/40"
HEAD = "a" * 40
EARLIER = "b" * 40
MERGED_AT = "2026-12-17T18:45:00Z"
QA = "agent-bureau-qa-bot"

TITLE = "portico: client/brand/README.md records the CEO's ruling on artwork"
LABELS = ["repo:portico", "no-code", "agent:engineer"]
DOCS = [{"path": "client/brand/README.md"}, {"path": "docs/specs/brand.md"}]

OPENING = "✅ Merged, documents only: "
CLOSE_NOTE = (
    f"✅ Merged, documents only: {PR_URL}. This card's deliverable was the "
    "merged document, so it is closed."
)
HAND_CLOSE = (
    "To close it by hand, say in a comment what was done, then move it to "
    "Done — a card labeled no-code that is moved to Done with no comment from "
    "a person in the hour before is sent back to Queued."
)
NO_CODE_SENTENCE = f"carries the '{linear_ops.NO_CODE_LABEL}' label"


def _verdict(token: str, sha: str, login: str = QA) -> dict:
    return {
        "author": {"login": login},
        "body": f"🔎 QA Critic — VERDICT: {token} @{sha}\n\nThe document holds.",
        "createdAt": "2026-12-17T18:39:00Z",
    }


_COUNT = object()


def _merged_pr(
    comments=None, head_ref=None, head=HEAD, files=DOCS, card=CARD, changed=_COUNT
) -> dict:
    """`changed` is GitHub's `changedFiles`: by default the length of `files`,
    so the list is whole; None leaves the key out."""
    if changed is _COUNT:
        changed = len(files) if isinstance(files, list) else None
    pr = {
        "url": PR_URL,
        "headRefName": head_ref or f"agent/{card}-brand-readme",
        "headRefOid": head,
        "mergedAt": MERGED_AT,
        "state": "MERGED",
        "comments": [_verdict("APPROVE", HEAD)] if comments is None else comments,
        "files": files,
    }
    if changed is not None:
        pr["changedFiles"] = changed
    return pr


APPROVED = _merged_pr()


@pytest.fixture
def switch(tmp_path):
    """Point the reader at a switch file in a throwaway directory; the
    returned function writes the file's text (None leaves it missing)."""
    path = tmp_path / "docs-merge-close.json"

    def write(text):
        if text is not None:
            path.write_text(text)
        return path

    with patch.object(linear_ops, "DOCS_MERGE_CLOSE_SWITCH", str(path)):
        yield write


ON = json.dumps({"live": True, "why": "test"})
OFF = json.dumps({"live": False, "why": "test"})


def _issue(title, labels, children=()):
    return {
        "id": "card-uuid",
        "identifier": CARD,
        "title": title,
        "team": {"id": "team-1"},
        "state": {"name": "In Review", "type": "started"},
        "labels": {"nodes": [{"name": n} for n in labels]},
        "children": {"nodes": [{"identifier": c} for c in children]},
    }


class _Writes:
    """`cmd_state` and `cmd_comment`, recording every write in order."""

    def __init__(self):
        self.order = []
        self.state = MagicMock(side_effect=lambda *a, **k: self.order.append(("state", a)))
        self.comment = MagicMock(side_effect=lambda *a, **k: self.order.append(("comment", a)))


def _proof_read_fails(args):
    raise RuntimeError("HTTP 502: Bad Gateway")


def _run_card_done(title=TITLE, labels=LABELS, pr=APPROVED, children=(), ident=CARD):
    """`cmd_card_done` against a faked card and a faked merged-PR read;
    returns (stdout, writes, read_merged_pr mock)."""
    buf = io.StringIO()
    writes = _Writes()
    issue = dict(_issue(title, labels, children), identifier=ident)
    with patch.object(linear_ops, "get_issue", return_value=issue), patch.object(
        linear_ops, "cmd_state", writes.state
    ), patch.object(linear_ops, "cmd_comment", writes.comment), patch.object(
        linear_ops, "read_merged_pr", return_value=pr
    ) as read, patch.object(proof_record, "_gh", _proof_read_fails), patch.object(
        linear_ops, "_thread_and_viewer", MagicMock(return_value=([], "me"))
    ), redirect_stdout(buf):
        linear_ops.cmd_card_done(ident, PR_URL)
    return buf.getvalue(), writes, read


def _left_open(title=TITLE, labels=LABELS):
    """Today's left-open comment for an ordinary no-code card."""
    reason = linear_ops.auto_done_skip_reason(title, labels)
    return linear_ops.merged_not_closed_comment(
        PR_URL, reason, linear_ops.skip_closing_sentence(title, labels)
    )


# --------------------------------------------------------------------------
# the note and the switch
# --------------------------------------------------------------------------
def test_close_note_is_one_constant_with_its_pinned_opening():
    """The agent-bureau lane guard card matches this opening exactly."""
    assert linear_ops.DOCS_MERGE_CLOSE_OPENING == OPENING
    assert linear_ops.DOCS_MERGE_CLOSE_NOTE.startswith("✅ Merged, documents only: ")
    assert linear_ops.docs_merge_close_note(PR_URL) == CLOSE_NOTE


def test_committed_switch_ships_off_and_says_what_it_waits_on():
    doc = json.loads((ROOT / "config" / "docs-merge-close.json").read_text())
    assert doc["live"] is False
    assert "lane guard" in doc["why"] and "agent-bureau" in doc["why"]
    assert linear_ops.docs_merge_close_live() is False
    assert Path(linear_ops.DOCS_MERGE_CLOSE_SWITCH) == ROOT / "config" / "docs-merge-close.json"


def test_config_readme_has_the_switch_entry():
    readme = (ROOT / "config" / "README.md").read_text()
    assert re.search(r"^- \*\*`docs-merge-close\.json`\*\*", readme, re.MULTILINE)


@pytest.mark.parametrize(
    ("text", "live"),
    [
        pytest.param(ON, True, id="live-true"),
        pytest.param(OFF, False, id="live-false"),
        pytest.param(None, False, id="missing"),
        pytest.param("{not json", False, id="unreadable"),
        pytest.param(json.dumps({"live": "true"}), False, id="string-true"),
        pytest.param(json.dumps({"live": 1}), False, id="one"),
        pytest.param(json.dumps([True]), False, id="not-an-object"),
        pytest.param(json.dumps({"why": "no live key"}), False, id="no-live-key"),
    ],
)
def test_switch_reader_is_on_only_for_json_true(switch, text, live):
    switch(text)
    assert linear_ops.docs_merge_close_live() is live


# --------------------------------------------------------------------------
# card-done: the switch on, a documents-only approved merge closes the card
# --------------------------------------------------------------------------
def test_card_done_comments_then_closes_a_documents_card(switch):
    """MUTATION CHECK: drop the documents case from merge_close_ruling and the
    no-code guard leaves the card open — no state write, red here. Swap the
    two writes in `_card_done` and the order assertion goes red."""
    switch(ON)
    out, writes, read = _run_card_done()
    read.assert_called_once_with(PR_URL)
    assert writes.order == [("comment", (CARD, CLOSE_NOTE)), ("state", (CARD, "Done"))]
    assert "AUTO-DONE SKIPPED" not in out


# --------------------------------------------------------------------------
# the switch off: today's behavior, and no GitHub read
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [pytest.param(OFF, id="live-false"), pytest.param(None, id="missing"),
     pytest.param("{not json", id="unreadable")],
)
def test_switch_off_leaves_the_card_open_and_reads_nothing(switch, text):
    switch(text)
    out, writes, read = _run_card_done()
    read.assert_not_called()
    writes.state.assert_not_called()
    assert writes.order == [("comment", (CARD, _left_open()))]
    assert "AUTO-DONE SKIPPED" in out


# --------------------------------------------------------------------------
# rule 1: a person's step keeps today's behavior exactly
# --------------------------------------------------------------------------
PERSON_STEP = [
    pytest.param(TITLE, LABELS + ["agent:ops"], (), id="agent-ops"),
    pytest.param(TITLE, LABELS + ["operator-step"], (), id="operator-step"),
    pytest.param(TITLE, LABELS + ["needs-human"], (), id="needs-human"),
    pytest.param(TITLE, LABELS + ["Hand-Built"], (), id="hand-built"),
    pytest.param(TITLE, LABELS + ["break-glass"], (), id="break-glass"),
    pytest.param(TITLE, LABELS + ["break-glass:used"], (), id="break-glass-owed-marker-removed"),
    pytest.param("[OPERATOR] rotate the signing key", LABELS, (), id="bracket-operator-title"),
    pytest.param("  OPERATOR: rotate the signing key", LABELS, (), id="operator-colon-title"),
    pytest.param("OPERATOR MILESTONE 2 · Deploy Phase 2 dark", LABELS, (), id="operator-milestone-title"),
    pytest.param("demo: Phase 3 — folder access", LABELS, (), id="demo-title"),
    pytest.param("PROOF: folder access observed", LABELS, (), id="proof-title"),
    pytest.param("[EPIC] brand documents", LABELS, (), id="epic-title"),
    pytest.param(TITLE, LABELS, ("DRE-1", "DRE-2"), id="has-children"),
]


@pytest.mark.parametrize(("title", "labels", "children"), PERSON_STEP)
def test_a_persons_step_stays_open_exactly_as_today(switch, title, labels, children):
    """With the switch on and an approved, documents-only merge, each card
    rule 1 refuses does what it does with the switch off — a `PROOF:` card its
    `PROOF:` ruling, an epic the epic refusal, every other card today's
    comment."""
    switch(OFF)
    _, today, today_read = _run_card_done(title, labels, children=children)
    switch(ON)
    out, writes, read = _run_card_done(title, labels, children=children)
    writes.state.assert_not_called()
    assert writes.order == today.order
    assert read.call_args_list == today_read.call_args_list
    assert all(CLOSE_NOTE not in str(w) for w in writes.order)
    assert linear_ops.MERGED_NOT_CLOSED_MARKER in writes.order[-1][1][1]
    assert "AUTO-DONE SKIPPED" in out
    if title.startswith("PROOF:"):
        read.assert_called_once_with(PR_URL)  # the PROOF ruling read it
        assert NO_CODE_SENTENCE not in writes.order[-1][1][1]
    else:
        read.assert_not_called()  # rule 1 held it before any GitHub read
    if "EPIC" in title or children:
        assert linear_ops.CLOSED_BY_ITS_CHILDREN in writes.order[-1][1][1]


def test_the_replay_rows_split_five_by_rule_one_and_two_by_the_label():
    """The docstrings above say which rows rule 1 holds; this pins the split."""
    with_label = [c for c in FALSE_CLOSES if linear_ops.NO_CODE_LABEL in c["labels"]]
    without = [c for c in FALSE_CLOSES if linear_ops.NO_CODE_LABEL not in c["labels"]]
    assert len(with_label) == 5 and all(c["title"].startswith("OPERATOR") for c in with_label)
    assert len(without) == 2 and all(c["title"].startswith("DEMO:") for c in without)


# --------------------------------------------------------------------------
# rules 2 and 3: the pull request and the merge
# --------------------------------------------------------------------------
NOT_ELIGIBLE = [
    pytest.param(_merged_pr(files=DOCS + [{"path": "scripts/brand.py"}]), id="a-python-file"),
    pytest.param(_merged_pr(files=DOCS + [{"path": "tests/test_brand.py"}]), id="a-test-file"),
    pytest.param(_merged_pr(files=[]), id="no-files"),
    pytest.param(_merged_pr(files=None), id="files-not-read"),
    pytest.param(_merged_pr(changed=len(DOCS) + 1), id="files-short-of-changed-files"),
    pytest.param(_merged_pr(changed=None), id="changed-files-not-read"),
    pytest.param(_merged_pr(changed="2"), id="changed-files-not-a-number"),
    pytest.param(_merged_pr(comments=[]), id="no-critic-verdict"),
    pytest.param(
        _merged_pr(comments=[_verdict("APPROVE", HEAD), _verdict("REQUEST_CHANGES", HEAD)]),
        id="latest-verdict-not-approve",
    ),
    pytest.param(_merged_pr(comments=[_verdict("APPROVE", EARLIER)]), id="approve-at-an-earlier-sha"),
    pytest.param(_merged_pr(head_ref="agent/DRE-9999-brand-readme"), id="not-the-cards-own-branch"),
    pytest.param(None, id="github-read-failed"),
]


@pytest.mark.parametrize("pr", NOT_ELIGIBLE)
def test_an_ineligible_merge_stays_open_with_todays_comment(switch, pr):
    switch(ON)
    out, writes, read = _run_card_done(pr=pr)
    read.assert_called_once_with(PR_URL)  # the case WAS asked
    writes.state.assert_not_called()
    assert writes.order == [("comment", (CARD, _left_open()))]
    assert "AUTO-DONE SKIPPED" in out


def test_a_file_list_short_of_changed_files_is_not_documents():
    """`gh pr view --json files` may cap the list; a merged pull request whose
    first files are documents and whose rest is source must not read as
    documents. Only a list as long as GitHub's own `changedFiles` counts."""
    assert linear_ops.documents_only(DOCS, len(DOCS)) is True
    assert linear_ops.documents_only(DOCS, len(DOCS) + 1) is False
    assert linear_ops.documents_only(DOCS, None) is False
    assert linear_ops.documents_only(DOCS, True) is False
    assert "changedFiles" in linear_ops.MERGED_PR_FIELDS.split(",")


@pytest.mark.parametrize(
    ("pr", "said", "not_said"),
    [
        pytest.param(None, "could not be read from GitHub", "more than documents",
                     id="read-failed"),
        pytest.param(_merged_pr(files=DOCS + [{"path": "scripts/brand.py"}]),
                     "changed more than documents", "could not be read",
                     id="not-documents"),
        pytest.param(_merged_pr(changed=len(DOCS) + 1),
                     "listed 2 of its 3 changed files", "could not be read",
                     id="list-short"),
    ],
)
def test_the_refusal_line_names_its_one_cause(switch, pr, said, not_said):
    switch(ON)
    out, _, _ = _run_card_done(pr=pr)
    line = next(l for l in out.splitlines() if l.startswith(f"documents card {CARD} stays open"))
    assert said in line and not_said not in line


def test_files_are_classified_by_path_alone():
    """A docstring-only Python edit is code here: the strict, path-only
    answer, with no file content passed."""
    calls = []
    import check_tdd_commits

    real = check_tdd_commits.classify_path

    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return real(*args, **kwargs)

    with patch.object(check_tdd_commits, "classify_path", spy):
        assert linear_ops.documents_only(DOCS, len(DOCS)) is True
        assert linear_ops.documents_only([{"path": "scripts/brand.py"}], 1) is False
    assert calls and all(len(a) == 1 and not k for a, k in calls)


# --------------------------------------------------------------------------
# the left-open comment's hand-close sentence
# --------------------------------------------------------------------------
def test_left_open_comment_ends_with_the_hand_close_sentence_except_on_an_epic():
    assert linear_ops.CLOSED_BY_OPERATOR.endswith(HAND_CLOSE)
    ordinary = _left_open()
    assert ordinary.endswith(HAND_CLOSE)
    epic_title = "[EPIC] brand documents"
    epic = linear_ops.merged_not_closed_comment(
        PR_URL,
        linear_ops.auto_done_skip_reason(epic_title, LABELS),
        linear_ops.skip_closing_sentence(epic_title, LABELS),
    )
    assert epic.endswith(linear_ops.CLOSED_BY_ITS_CHILDREN)
    assert HAND_CLOSE not in epic
    # reconcile's two-argument call takes the operator sentence too.
    assert linear_ops.merged_not_closed_comment(PR_URL, "x").endswith(HAND_CLOSE)


def test_card_quality_standard_says_a_documents_card_needs_no_label():
    text = " ".join((ROOT / "standards" / "card-quality.md").read_text().split())
    assert (
        "a documents card that ships as a pull request does not need the label"
        in text
    )
    labels = text[text.index("**Labels:**"):text.index("**`break-glass`**")]
    assert "does not need the label" in labels


# --------------------------------------------------------------------------
# reconcile's merged-PR backstop: the same ruling, the same write order
# --------------------------------------------------------------------------
def _sweep_card(title=TITLE, labels=LABELS):
    return {
        "id": f"uuid-{CARD}",
        "identifier": CARD,
        "title": title,
        "description": "brand readme",
        "updatedAt": "2026-07-01T00:00:00Z",  # long stale
        "state": {"name": "In Review"},
        "labels": {"nodes": [{"name": n} for n in labels]},
    }


def _run_merged_sweep(pr=APPROVED, card=None, already_posted=()):
    """Full-sweep main() with the card's pull request already MERGED; the
    sweep's PR lookup and the ruling's GitHub read both answer `pr`.
    `already_posted` names the needles `count_comments` finds on the card."""
    reconcile._write_failures.clear()
    writes = _Writes()
    listed = dict(pr or APPROVED, number=40)
    mocks = {
        "unstick_conflicts": MagicMock(),
        "retrigger_dead_heads": MagicMock(),
        "check_dependabot_capacity": MagicMock(),
        "fix_approved_but_red": MagicMock(),
        "retry_dead_fix_runs": MagicMock(),
        "review_dependabot_prs": MagicMock(),
        "card_dependabot_prs": MagicMock(),
        "file_dependabot_takeovers": MagicMock(),
        "settle_dependabot_takeovers": MagicMock(),
        "close_finished_epics": MagicMock(),
        "flag_stranded": MagicMock(return_value=set()),
        "promote_ready": MagicMock(return_value=0),
        "active_cards": MagicMock(return_value=[card or _sweep_card()]),
        "pr_for": MagicMock(return_value=dict(listed, state="MERGED")),
    }
    counted = MagicMock(
        side_effect=lambda ident, needle, **k: int(needle in already_posted)
    )
    with patch.multiple(reconcile, **mocks), patch.object(
        reconcile, "REPO_SLUG", "portico"
    ), patch.object(reconcile, "REPO", "dreadnought-foundry/portico"), patch.object(
        reconcile.linear_ops, "cmd_state", writes.state
    ), patch.object(reconcile.linear_ops, "cmd_comment", writes.comment), patch.object(
        reconcile.linear_ops, "count_comments", counted
    ), patch.object(
        reconcile.linear_ops, "read_merged_pr", return_value=pr
    ) as read:
        reconcile.main()
    return writes, read, counted


def test_backstop_comments_then_closes_a_documents_card(switch):
    switch(ON)
    writes, read, counted = _run_merged_sweep()
    read.assert_called_once_with(PR_URL)
    assert [(kind, args[:2]) for kind, args in writes.order] == [
        ("comment", (CARD, CLOSE_NOTE)), ("state", (CARD, "Done"))
    ]
    assert any(c.args[1] == OPENING for c in counted.call_args_list)


def test_backstop_posts_the_close_note_at_most_once(switch):
    """card-done already posted the note and its Done failed; the sweep that
    follows counts the note first and only moves the card."""
    switch(ON)
    writes, _, _ = _run_merged_sweep(already_posted=(OPENING,))
    assert [(kind, args[:2]) for kind, args in writes.order] == [("state", (CARD, "Done"))]


def test_backstop_leaves_the_card_open_with_the_switch_off(switch):
    switch(OFF)
    writes, read, _ = _run_merged_sweep()
    read.assert_not_called()
    writes.state.assert_not_called()
    assert [(kind, args[:2]) for kind, args in writes.order] == [
        ("comment", (CARD, linear_ops.merged_not_closed_comment(
            PR_URL, linear_ops.auto_done_skip_reason(TITLE, LABELS))))
    ]


def test_backstop_leaves_an_ineligible_merge_open(switch):
    switch(ON)
    pr = _merged_pr(files=DOCS + [{"path": "scripts/brand.py"}])
    writes, read, _ = _run_merged_sweep(pr=pr)
    read.assert_called_once_with(PR_URL)
    writes.state.assert_not_called()
    assert linear_ops.MERGED_NOT_CLOSED_MARKER in writes.order[-1][1][1]


# --------------------------------------------------------------------------
# the replay: the six portico false closes stay open
# --------------------------------------------------------------------------
FALSE_CLOSES = json.loads(
    (ROOT / "tests" / "fixtures" / "portico-false-closes.json").read_text()
)["closes"]


def test_the_fixture_holds_the_six_closes_and_both_dre_2241_shapes():
    assert [c["card"] for c in FALSE_CLOSES] == [
        "DRE-2242", "DRE-2242", "DRE-2241", "DRE-2241", "DRE-2218", "DRE-2253", "DRE-2252",
    ]
    shapes_2241 = [set(c["labels"]) for c in FALSE_CLOSES if c["card"] == "DRE-2241"]
    assert shapes_2241[1] - shapes_2241[0] == {"needs-human"}


@pytest.mark.parametrize(
    "close", FALSE_CLOSES, ids=[f"{c['card']}@{c['closed']}" for c in FALSE_CLOSES]
)
def test_each_portico_false_close_stays_open(switch, close):
    """The switch on, a stand-in pull request on the card's own branch that is
    documents-only and approved at the merged head: rules 2 and 3 hold. For
    the five `OPERATOR` rows, which carry `no-code`, rule 1 alone keeps the
    card open; the two `DEMO:` rows carry no `no-code`, so the documents case
    is never asked and the guard's `DEMO:` arm holds them."""
    switch(ON)
    ident = close["card"]
    pr = _merged_pr(card=ident, files=[{"path": "docs/runbooks/operator.md"}])
    assert linear_ops.documents_only(pr["files"], pr["changedFiles"])
    assert linear_ops._merge_evidence_gap(ident, pr) is None
    out, writes, read = _run_card_done(close["title"], close["labels"], pr=pr, ident=ident)
    writes.state.assert_not_called()
    read.assert_not_called()
    assert all(CLOSE_NOTE not in str(w) for w in writes.order)
    assert linear_ops.MERGED_NOT_CLOSED_MARKER in writes.order[-1][1][1]
    assert "AUTO-DONE SKIPPED" in out
    with patch.object(linear_ops, "read_merged_pr", return_value=pr):
        reason, note = linear_ops.merge_close_ruling(
            ident, close["title"], close["labels"], PR_URL
        )
    assert reason is not None and note is None
