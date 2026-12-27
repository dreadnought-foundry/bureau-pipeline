"""A card that declares `Waits for stable:` is held until `stable` carries it (DRE-10856).

THE HOLE. Nothing in the pipeline could hold a card for the channel. A card
that needs a bureau-pipeline change live on `stable` could only be blocked by
that change merging to `main`, so the sweep promoted it the moment the merge
landed, and its build run found the change missing and parked for a person.
Epic DRE-10847 hit exactly this: four cards in four repos call a new shared
step at `@stable`, and on 2026-12-15 `stable` stood at a commit from
2026-12-13 15:22 PT while `main` was about 33 hours ahead.

WHAT IS UNDER TEST, and every one of these fails before the fix:

  * the parser (`stable_wait.declared`): the bold line, the bare line, a line
    inside a list item; a line inside fenced code is not read; two lines on
    one card, a line naming no id and a line naming two ids are malformed;
  * the reading (`stable_wait.reading`), against fixtures and no network: a
    compare status of `identical` or `behind` is carried, `ahead` and
    `diverged` are not; a named card with no merged pull request is not
    carried; a failed read is unknown, never carried;
  * `promote_ready` over fixture cards: a carried line promotes; a line not
    carried stays in Queued with exactly one `🧾 promotion-wait:
    waits-for-stable` comment across two passes and is never recorded as
    refused; a failed read stays in Queued with no comment, recorded on the
    read ledger — or as `DEGRADED:` for a rate limit; a line that does not
    parse, or names a card not labeled `repo:bureau-pipeline`, promotes
    with one comment saying the line was not read;
  * from any repo but bureau-pipeline (review of PR #1792): both reads go
    out as `GH_SIBLING_READ_TOKEN`, and only for their length; with that
    token empty nothing is read and the sweep's own reader is never swapped
    in; an empty pull request listing is probed before it is said to wait,
    and a repo the token cannot see reads `unknown`, never `has not merged
    yet`.

Run: python3 -m pytest tests/test_stable_wait.py -v
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import card_pr  # noqa: E402
import channel_record  # noqa: E402
import linear_ops  # noqa: E402
import promotion_stall  # noqa: E402
import promotion_wait  # noqa: E402
import reconcile  # noqa: E402
import stable_wait  # noqa: E402
from test_promotion_wait import CARD, _Board, _card  # noqa: E402

NAMED = "DRE-10856"
SHA = "a1b2c3d" + "0" * 33
BOLD = f"**Waits for stable:** {NAMED}"
KEY = "🧾 promotion-wait: waits-for-stable —"
PIPELINE = ("repo:bureau-pipeline",)


def _merged(identifier=NAMED, sha=SHA, number=1788):
    return {"number": number, "url": f"https://github.com/x/pull/{number}",
            "isCrossRepository": False, "headRefName": f"agent/{identifier}-waits-for-stable", "state": "MERGED",
            "mergeCommit": {"oid": sha}}


class _GitHub:
    """`gh`, as `card_pr.find` and the compare call it: the named card's pull
    requests and `compare/stable...<sha>`'s status, or a refusal."""

    def __init__(self, prs=None, status="behind", fail: str | None = None):
        self.prs = [_merged()] if prs is None else prs
        self.status = status
        self.fail = fail
        self.calls: list[list[str]] = []
        #: `GH_READ_TOKEN` as each call saw it — the identity the read went out as.
        self.tokens: list[str | None] = []

    def __call__(self, args):
        args = list(args)
        self.calls.append(args)
        self.tokens.append(os.environ.get("GH_READ_TOKEN"))
        if args[:2] == ["pr", "list"]:
            if self.fail == "pr":
                raise card_pr.PrLookupError("gh pr list failed rc=1: HTTP 502")
            return json.dumps(self.prs)
        if args[0] == "api" and "/compare/" in args[1]:
            if self.fail == "compare":
                raise RuntimeError("gh api failed rc=1: HTTP 403: rate limit")
            if self.fail == "compare-rate-limited":
                raise reconcile.ReconcileRateLimited(
                    "gh api failed rc=1: HTTP 403: API rate limit exceeded")
            return f"{self.status}\n"
        if args[0] == "api" and args[1] == f"repos/{stable_wait.REPO}":
            # A token that cannot see a private repo answers its pull request
            # listing as one with none, and the repo itself with a 404.
            if self.fail == "repo-404":
                raise RuntimeError("gh api failed rc=1: HTTP 404: Not Found")
            if self.fail == "repo-502":
                raise RuntimeError("gh api failed rc=1: HTTP 502: Bad Gateway")
            return stable_wait.REPO + "\n"
        raise AssertionError(f"unexpected gh call {args}")

    def compares(self) -> list[str]:
        return [a[1] for a in self.calls if a[0] == "api" and "/compare/" in a[1]]

    def probes(self) -> list[str]:
        return [a[1] for a in self.calls
                if a[0] == "api" and a[1] == f"repos/{stable_wait.REPO}"]


def _issue(labels=PIPELINE, fail: Exception | None = None, missing=False):
    def read(identifier):
        if fail is not None:
            raise fail
        if missing:
            return None
        return {"identifier": identifier,
                "labels": {"nodes": [{"name": n} for n in labels]}}
    return read


# --------------------------------------------------------------------------- #
# 1. the parser                                                               #
# --------------------------------------------------------------------------- #


class TestTheParser:
    def test_the_bold_line(self):
        found = stable_wait.declared(f"Some prose.\n\n{BOLD}\n\nMore prose.")
        assert found is not None and found.card == NAMED and found.line == BOLD

    def test_the_bare_line(self):
        found = stable_wait.declared(f"Waits for stable: {NAMED}")
        assert found.card == NAMED

    def test_a_line_inside_a_list_item(self):
        assert stable_wait.declared(f"* {BOLD}").card == NAMED
        assert stable_wait.declared(f"- Waits for stable: {NAMED}").card == NAMED
        assert stable_wait.declared(f"1. {BOLD}").card == NAMED

    def test_closing_bold_before_the_colon(self):
        assert stable_wait.declared(f"**Waits for stable**: {NAMED}").card == NAMED

    def test_a_line_inside_fenced_code_is_not_read(self):
        assert stable_wait.declared(f"```\n{BOLD}\n```") is None
        assert stable_wait.declared(f"~~~md\n{BOLD}\n~~~") is None

    def test_no_line(self):
        assert stable_wait.declared("A card with no wait.") is None
        assert stable_wait.declared("") is None
        assert stable_wait.declared(None) is None

    def test_a_sentence_mentioning_it_is_prose(self):
        assert stable_wait.declared(
            f"This card never waits for stable: {NAMED} is unrelated.") is None

    def test_two_lines_are_malformed(self):
        with pytest.raises(stable_wait.Malformed) as caught:
            stable_wait.declared(f"{BOLD}\n\nWaits for stable: DRE-10850")
        assert "2" in str(caught.value)

    def test_a_line_naming_no_id_is_malformed(self):
        with pytest.raises(stable_wait.Malformed) as caught:
            stable_wait.declared("**Waits for stable:** the shared step")
        assert caught.value.line == "**Waits for stable:** the shared step"

    def test_an_empty_line_is_malformed(self):
        with pytest.raises(stable_wait.Malformed):
            stable_wait.declared("**Waits for stable:**")

    def test_a_line_naming_two_ids_is_malformed(self):
        with pytest.raises(stable_wait.Malformed):
            stable_wait.declared(f"**Waits for stable:** {NAMED}, DRE-10850")
        with pytest.raises(stable_wait.Malformed):
            stable_wait.declared(f"**Waits for stable:** {NAMED} and DRE-10850")

    @pytest.mark.parametrize("line", [
        f"**Waits for stable:** {NAMED} (the shared step)",
        f"Waits for stable: see {NAMED}",
    ])
    def test_one_id_with_other_text_says_so(self, line):
        # The likeliest real mistake — prose after the id, as an `Observe
        # after:` line invites — is told what is true: one card is named,
        # and the line carries other text besides it.
        with pytest.raises(stable_wait.Malformed) as caught:
            stable_wait.declared(line)
        said = str(caught.value)
        assert caught.value.line == line
        assert f"names {NAMED} but carries other text after the colon" in said
        assert "the card id alone" in said
        assert "more than one" not in said


# --------------------------------------------------------------------------- #
# 2. the reading — fixtures, no network                                       #
# --------------------------------------------------------------------------- #


def _read(github, issue=None, description=BOLD, own=True):
    return stable_wait.reading(description, run=github, issue=issue or _issue(), own=own)


class TestTheReading:
    @pytest.mark.parametrize("status", ["identical", "behind"])
    def test_identical_or_behind_is_carried(self, status):
        github = _GitHub(status=status)
        got = _read(github)
        assert got.outcome == stable_wait.CARRIED_OUT
        assert got.card == NAMED and got.sha == SHA
        assert github.compares() == [
            f"repos/dreadnought-foundry/bureau-pipeline/compare/stable...{SHA}"]

    def test_the_carried_statuses_are_the_channel_s(self):
        assert channel_record.CARRIED == ("identical", "behind")

    @pytest.mark.parametrize("status", ["ahead", "diverged"])
    def test_ahead_or_diverged_is_not_carried(self, status):
        got = _read(_GitHub(status=status))
        assert got.outcome == stable_wait.WAITS and got.sha == SHA

    def test_the_pull_request_is_read_on_bureau_pipeline(self):
        github = _GitHub()
        _read(github)
        [listing] = [a for a in github.calls if a[:2] == ["pr", "list"]]
        assert listing[listing.index("--repo") + 1] == "dreadnought-foundry/bureau-pipeline"
        assert "mergeCommit" in listing[listing.index("--json") + 1]

    def test_a_named_card_with_no_pull_request_is_not_carried(self):
        github = _GitHub(prs=[])
        got = _read(github)
        assert got.outcome == stable_wait.WAITS and got.sha == ""
        assert github.compares() == []
        # Read on bureau-pipeline itself: its own reader sees it, no probe.
        assert github.probes() == []

    def test_from_another_repo_an_empty_listing_is_probed_before_it_waits(self):
        github = _GitHub(prs=[])
        got = _read(github, own=False)
        assert got.outcome == stable_wait.WAITS and got.sha == ""
        assert github.probes() == [f"repos/{stable_wait.REPO}"]

    def test_from_another_repo_an_unseen_repo_is_unknown_never_waits(self):
        # Unread is never unmerged (DRE-9468): a token that cannot see
        # bureau-pipeline answers the listing empty, and that is no proof
        # the named card has not merged.
        github = _GitHub(prs=[], fail="repo-404")
        got = _read(github, own=False)
        assert got.outcome == stable_wait.UNKNOWN
        assert f"the read token cannot see {stable_wait.REPO}" in got.why
        assert got.error is not None and "404" in str(got.error)

    def test_from_another_repo_a_failed_probe_is_unknown_in_github_s_words(self):
        got = _read(_GitHub(prs=[], fail="repo-502"), own=False)
        assert got.outcome == stable_wait.UNKNOWN
        assert f"reading {stable_wait.REPO} failed" in got.why and "502" in got.why
        assert got.error is not None

    def test_a_pull_request_read_out_of_the_repo_needs_no_probe(self):
        github = _GitHub(status="ahead")
        got = _read(github, own=False)
        assert got.outcome == stable_wait.WAITS
        assert github.probes() == []

    def test_a_named_card_whose_pull_request_is_open_is_not_carried(self):
        pr = dict(_merged(), state="OPEN", mergeCommit=None)
        got = _read(_GitHub(prs=[pr]))
        assert got.outcome == stable_wait.WAITS and got.sha == ""

    def test_a_failed_pull_request_read_is_unknown(self):
        got = _read(_GitHub(fail="pr"))
        assert got.outcome == stable_wait.UNKNOWN and "502" in got.why
        assert isinstance(got.error, card_pr.PrLookupError)

    def test_a_failed_compare_is_unknown(self):
        got = _read(_GitHub(fail="compare"))
        assert got.outcome == stable_wait.UNKNOWN and "403" in got.why
        assert got.error is not None and "403" in str(got.error)

    def test_a_rate_limited_compare_keeps_its_fault(self):
        got = _read(_GitHub(fail="compare-rate-limited"))
        assert got.outcome == stable_wait.UNKNOWN
        assert isinstance(got.error, reconcile.ReconcileRateLimited)

    def test_a_compare_status_nobody_knows_is_unknown(self):
        got = _read(_GitHub(status="sideways"))
        assert got.outcome == stable_wait.UNKNOWN
        assert got.error is not None

    def test_a_merged_pull_request_with_no_merge_commit_is_unknown(self):
        pr = dict(_merged(), mergeCommit=None)
        got = _read(_GitHub(prs=[pr]))
        assert got.outcome == stable_wait.UNKNOWN
        assert got.error is not None

    def test_a_failed_label_read_is_unknown(self):
        github = _GitHub()
        got = _read(github, _issue(fail=linear_ops.LinearError("HTTP 500")))
        assert got.outcome == stable_wait.UNKNOWN
        assert isinstance(got.error, linear_ops.LinearError)
        assert github.calls == []

    def test_a_rate_limit_is_the_run_s_own(self):
        with pytest.raises(linear_ops.LinearRateLimited):
            _read(_GitHub(), _issue(fail=linear_ops.LinearRateLimited("quota")))

    def test_a_card_not_labeled_bureau_pipeline_is_unread(self):
        github = _GitHub()
        got = _read(github, _issue(labels=("repo:portico",)))
        assert got.outcome == stable_wait.UNREAD and "repo:bureau-pipeline" in got.why
        assert github.calls == []

    def test_a_card_that_does_not_exist_is_unread(self):
        got = _read(_GitHub(), _issue(missing=True))
        assert got.outcome == stable_wait.UNREAD

    def test_a_line_that_does_not_parse_is_unread(self):
        github = _GitHub()
        got = _read(github, description="Waits for stable: soon")
        assert got.outcome == stable_wait.UNREAD and github.calls == []

    def test_no_line_reads_nothing(self):
        github = _GitHub()
        got = _read(github, _issue(fail=AssertionError("no read")), description="prose")
        assert got.outcome == stable_wait.NONE and github.calls == []


# --------------------------------------------------------------------------- #
# 3. promote_ready over fixture cards                                         #
# --------------------------------------------------------------------------- #


class _StableBoard(_Board):
    """`test_promotion_wait._Board`, with `gh` and the named card's labels
    served by fixtures, the sign-in probe answering healthy, and every
    refused-or-held record the pass makes kept in `stood`."""

    def __init__(self, *cards, github=None, issue=None,
                 repo=stable_wait.REPO, sibling_token="sibling-token"):
        super().__init__(*cards)
        self.github = github or _GitHub()
        self.issue = issue or _issue()
        self.repo = repo
        self.sibling_token = sibling_token
        self.stood: list[str] = []
        self.read_failures: list[str] = []
        self.degraded: list[str] = []

    def promote(self, active_count: int = 0, **kw) -> int:
        real = promotion_stall.Refused

        def stand(identifier, *rest):
            self.stood.append(identifier)
            return real(identifier, *rest)

        env = {"GH_READ_TOKEN": "own-reader",
               reconcile.SANDBOX_READ_TOKEN: self.sibling_token}
        with patch.object(reconcile, "gh_read", side_effect=lambda *a: self.github(a)), \
                patch.object(reconcile, "REPO", self.repo), \
                patch.object(reconcile, "_read_failures", self.read_failures), \
                patch.object(reconcile, "_degraded", self.degraded), \
                patch.dict(os.environ, env), \
                patch.object(reconcile.linear_ops, "get_issue", side_effect=self.issue), \
                patch.object(promotion_stall, "Refused", side_effect=stand), \
                patch.object(reconcile.sign_in_health, "check",
                             return_value=reconcile.sign_in_health.Answer("healthy", 200, "")):
            return super().promote(active_count, **kw)

    def advanced(self, identifier=CARD) -> list[str]:
        return [what for k, what in self.on(identifier) if k == "advance"]

    def stable_waits(self, identifier=CARD) -> list[str]:
        return [c for c in self.comments_on(identifier) if c.startswith(KEY)]

    def unread(self, identifier=CARD) -> list[str]:
        return [c for c in self.comments_on(identifier)
                if c.startswith(stable_wait.UNREAD_KEY)]


def _waiting(description=f"Build the gate.\n\n{BOLD}\n"):
    return _card(description=description)


def _log(capsys) -> list[str]:
    return [line for line in capsys.readouterr().out.splitlines()
            if line.startswith(f"promotion: {CARD}")]


class TestPromoteReady:
    def test_a_carried_line_is_promoted(self):
        board = _StableBoard(_waiting(), github=_GitHub(status="behind"))
        assert board.promote() == 1
        assert board.advanced() == ["In Progress"]
        assert board.stable_waits() == [] and board.unread() == []

    def test_a_line_not_carried_stays_in_queued_told_once_across_two_passes(self, capsys):
        board = _StableBoard(_waiting(), github=_GitHub(status="ahead"))
        assert board.promote() == 0
        assert board.promote() == 0
        assert board.advanced() == []
        [said] = board.stable_waits()
        assert said.splitlines()[0].startswith(f"{KEY} {CARD} ")
        assert NAMED in said and SHA[:7] in said
        assert board.stood == []
        lines = _log(capsys)
        assert any(line.startswith(f"promotion: {CARD} waits for stable to carry "
                                   f"{NAMED}'s merge {SHA[:7]}") and "skipping" in line
                   for line in lines), lines

    def test_a_named_card_not_merged_yet_waits_the_same_way(self, capsys):
        board = _StableBoard(_waiting(), github=_GitHub(prs=[]))
        assert board.promote() == 0
        assert board.advanced() == []
        assert len(board.stable_waits()) == 1
        assert board.stood == []
        assert any(line.startswith(f"promotion: {CARD} waits for stable to carry {NAMED}")
                   for line in _log(capsys))

    def test_a_failed_read_stays_in_queued_with_no_comment(self, capsys):
        board = _StableBoard(_waiting(), github=_GitHub(fail="compare"))
        assert board.promote() == 0
        assert board.advanced() == []
        assert board.comments_on() == []
        assert board.stood == []
        lines = _log(capsys)
        assert any("Waits for stable" in line and "403" in line and "skipping" in line
                   for line in lines), lines
        # Said on the read ledger, the one that turns the run red (DRE-2034),
        # as the `Observe after:` wait routes the same fault.
        assert len(board.read_failures) == 1
        assert board.read_failures[0].startswith(f"waits-for-stable on {CARD}: ")
        assert "403" in board.read_failures[0]
        assert board.degraded == []

    def test_a_rate_limited_read_is_degraded_not_failed(self, capsys):
        board = _StableBoard(_waiting(), github=_GitHub(fail="compare-rate-limited"))
        assert board.promote() == 0
        assert board.advanced() == [] and board.comments_on() == []
        assert board.read_failures == []
        [entry] = board.degraded
        assert entry.startswith(f"waits-for-stable: {CARD} rate-limited — "
                                "left in Queued; the next sweep reads it again")
        assert any(line.startswith("DEGRADED: waits-for-stable:")
                   for line in capsys.readouterr().out.splitlines())

    def test_from_another_repo_the_reads_go_out_as_the_sibling_reader(self):
        board = _StableBoard(_waiting(), github=_GitHub(status="behind"),
                             repo="dreadnought-foundry/portico")
        assert board.promote() == 1
        assert board.advanced() == ["In Progress"]
        assert board.github.calls
        assert set(board.github.tokens) == {"sibling-token"}
        # ...and only for the length of the read.
        assert os.environ.get("GH_READ_TOKEN") != "sibling-token"

    def test_on_bureau_pipeline_the_reads_stay_on_its_own_reader(self):
        board = _StableBoard(_waiting(), github=_GitHub(status="behind"))
        assert board.promote() == 1
        assert set(board.github.tokens) == {"own-reader"}

    def test_from_another_repo_an_unseen_repo_is_never_told_not_merged(self, capsys):
        board = _StableBoard(_waiting(), github=_GitHub(prs=[], fail="repo-404"),
                             repo="dreadnought-foundry/portico")
        assert board.promote() == 0
        assert board.advanced() == []
        assert board.stable_waits() == []
        assert not any("has not merged yet" in c for c in board.comments_on())
        assert board.stood == []
        [failure] = board.read_failures
        assert failure.startswith(f"waits-for-stable on {CARD}: ") and "404" in failure
        lines = _log(capsys)
        assert any(f"the read token cannot see {stable_wait.REPO}" in line
                   for line in lines), lines

    def test_from_another_repo_with_no_sibling_reader_nothing_is_read(self, capsys):
        board = _StableBoard(_waiting(), github=_GitHub(status="behind"),
                             repo="dreadnought-foundry/portico", sibling_token="")
        assert board.promote() == 0
        assert board.advanced() == [] and board.comments_on() == []
        # The sweep's own reader is never swapped in for the sibling's.
        assert board.github.calls == []
        assert board.read_failures == []
        [entry] = board.degraded
        assert entry.startswith(f"waits-for-stable: {CARD} unreadable — ")
        assert reconcile.SANDBOX_READ_TOKEN in entry
        assert any(reconcile.SANDBOX_READ_TOKEN in line for line in _log(capsys))

    def test_a_line_that_does_not_parse_is_promoted_with_one_comment(self):
        board = _StableBoard(_waiting("**Waits for stable:** the shared step"))
        assert board.promote() == 1
        assert board.advanced() == ["In Progress"]
        [said] = board.unread()
        assert "the shared step" in said
        assert board.stable_waits() == []

    def test_one_id_with_other_text_is_told_what_is_wrong(self):
        line = f"**Waits for stable:** {NAMED} (the shared step)"
        board = _StableBoard(_waiting(line))
        assert board.promote() == 1
        [said] = board.unread()
        assert f"names {NAMED} but carries other text after the colon" in said
        assert "more than one card id" not in said

    def test_a_named_card_on_another_repo_is_promoted_with_one_comment(self):
        board = _StableBoard(_waiting(), issue=_issue(labels=("repo:portico",)))
        assert board.promote() == 1
        assert board.advanced() == ["In Progress"]
        [said] = board.unread()
        assert NAMED in said and "repo:bureau-pipeline" in said
        assert board.github.calls == []

    def test_the_unread_comment_is_said_once(self):
        board = _StableBoard(_waiting("Waits for stable: soon"),
                             _card("DRE-7910", description="Waits for stable: soon"))
        board.promote()
        board.promote()
        assert len(board.unread()) == 1

    def test_a_card_with_no_line_reads_nothing(self):
        board = _StableBoard(_card(), github=_GitHub(fail="pr"),
                             issue=_issue(fail=AssertionError("no read")))
        assert board.promote() == 1
        assert board.github.calls == []
        assert board.comments_on() == [c for c in board.comments_on()
                                       if c.startswith("🧹 Auto-promoted")]


class TestTheReason:
    def test_it_is_a_promotion_wait_reason(self):
        assert promotion_wait.WAITS_FOR_STABLE == "waits-for-stable"
        assert promotion_wait.WAITS_FOR_STABLE in promotion_wait.REASONS
        assert promotion_wait.key(promotion_wait.WAITS_FOR_STABLE) == KEY

    def test_it_is_never_clocked(self):
        assert promotion_wait.WAITS_FOR_STABLE not in promotion_stall.CLOCKED_TAGS
        assert promotion_wait.WAITS_FOR_STABLE not in promotion_stall.HELD_TAGS
