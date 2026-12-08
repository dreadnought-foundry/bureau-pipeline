"""RED-first tests: the close by rule is a function of its own (DRE-9782).

`operator_agent_apply.close_by_rule(card, issue, rule, step, receipt_url,
receipt_at, pull_request=None) -> (word, what)` holds what `do_close` does
once it has found its receipt: the `own-pr-merge` wait on the pull request,
then a `no-code` card through `console_outcome.record` and any other card by
`linear_ops.cmd_state(card, "Done", expect=(<its lane>,))`. It writes nothing
but the close and posts no comment; `word` is `closed`, `waits`, `later` or
`never`. `receipt_url` is a URL or a zero-argument callable answering one,
called only on the `no-code` path after the `own-pr-merge` wait. `do_close`
passes it `lambda: _receipt_url(card, receipt)` and reads no URL itself.

The rows applier (DRE-9783) calls it under its own receipt.

Run: cd bureau-pipeline && python3 -m pytest tests/test_close_by_rule.py -v
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import console_outcome  # noqa: E402
import linear_ops  # noqa: E402
import operator_agent_apply  # noqa: E402
import operator_decide  # noqa: E402
import operator_do_ops  # noqa: E402

CARD = "DRE-9001"
LANE = "In Progress"
STEP = "set the repository variable SOME_FLAG to true"
URL = "https://linear.app/dreadnoughtfoundry/issue/DRE-9001#comment-0001"
PR = "https://github.com/dreadnought-foundry/bureau-pipeline/pull/4242"


def _now() -> datetime:
    return datetime.now(UTC)


def _issue(labels=("no-code",), lane=LANE) -> dict:
    return {"identifier": CARD, "state": {"name": lane},
            "labels": {"nodes": [{"name": n} for n in labels]}}


def _close(issue, rule, receipt_url=URL, receipt_at=None, pull_request=None):
    return operator_agent_apply.close_by_rule(
        CARD, issue, rule, STEP, receipt_url,
        _now() if receipt_at is None else receipt_at, pull_request)


# --------------------------------------------------------------------------- #
# the stubs                                                                    #
# --------------------------------------------------------------------------- #


class Console:
    """`console_outcome.record`, answering one status for every call."""

    def __init__(self, status=200):
        self.status = status
        self.calls: list = []

    def record(self, card, outcome, receipt_url):
        self.calls.append((card, outcome, receipt_url))
        if self.status == 200:
            return console_outcome.Answer(200, "recorded", "recorded")
        if self.status is None:
            return console_outcome.Answer(None, None, "unreachable", "ConnectionRefusedError")
        return console_outcome.Answer(self.status, None, f"http-{self.status}", "refused")


class Gh:
    """`gh pr view <url> --json state,mergedAt`, answering one pull request."""

    def __init__(self, said=None, exit_code=0):
        self.said = said if said is not None else {"state": "OPEN", "mergedAt": None}
        self.exit_code = exit_code
        self.calls: list = []

    def run(self, argv, *args, **kwargs):
        assert argv[:3] == ["gh", "pr", "view"], argv
        self.calls.append(list(argv))
        if self.exit_code:
            return subprocess.CompletedProcess(argv, self.exit_code, "", "HTTP 502")
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.said), "")


@pytest.fixture
def world():
    """Console, gh and `cmd_state` stubbed; every comment path watched; any
    other Linear call refused, so a test proves the close posts nothing."""
    console, gh = Console(), Gh()
    comments = MagicMock(name="cmd_comment", return_value=None)
    created = MagicMock(name="_create_comment", return_value=None)
    posted = MagicMock(name="_post", return_value=None)
    state = MagicMock(name="cmd_state", return_value=True)

    def no_gql(*args, **kwargs):
        raise AssertionError(f"close_by_rule reached Linear: {args[:1]}")

    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(console_outcome, "record", side_effect=console.record))
        stack.enter_context(patch.object(operator_agent_apply.subprocess, "run",
                                         side_effect=gh.run))
        stack.enter_context(patch.object(linear_ops, "cmd_comment", comments))
        stack.enter_context(patch.object(linear_ops, "_create_comment", created))
        stack.enter_context(patch.object(operator_agent_apply, "_post", posted))
        stack.enter_context(patch.object(linear_ops, "cmd_state", state))
        stack.enter_context(patch.object(linear_ops, "gql", side_effect=no_gql))
        yield SimpleNamespace(console=console, gh=gh, state=state,
                              comments=(comments, created, posted))
    for spy in (comments, created, posted):
        assert spy.call_count == 0, f"close_by_rule posted a comment through {spy}"


# --------------------------------------------------------------------------- #
# a no-code card closes through the console                                    #
# --------------------------------------------------------------------------- #


def test_an_open_no_code_card_closes_through_the_console(world):
    assert _close(_issue(), "record-outcome") == ("closed", "record-outcome · console")
    assert world.console.calls == [(CARD, f"record-outcome: {STEP}", URL)]
    assert world.state.call_count == 0


@pytest.mark.parametrize("status", [503, 500, 401, 403, 404, None])
def test_a_console_answer_a_later_pass_may_land_answers_later(world, status):
    world.console.status = status
    word, what = _close(_issue(), "record-outcome")
    assert word == "later"
    assert what.startswith("the outcome through the console (")
    assert world.console.calls == [(CARD, f"record-outcome: {STEP}", URL)]


@pytest.mark.parametrize("status", [409, 400])
def test_a_console_refusal_for_good_answers_never(world, status):
    world.console.status = status
    word, what = _close(_issue(), "record-outcome")
    assert word == "never"
    assert what == f"the console refused the outcome ({status}: refused)"
    assert len(world.console.calls) == 1


# --------------------------------------------------------------------------- #
# any other card closes by state                                               #
# --------------------------------------------------------------------------- #


def test_a_card_without_no_code_moves_to_done_from_its_lane(world):
    assert _close(_issue(labels=(), lane="In Review"), "card-done") == (
        "closed", "card-done · state")
    world.state.assert_called_once_with(CARD, "Done", expect=("In Review",))
    assert world.console.calls == []


def test_a_cmd_state_that_answers_false_answers_later(world):
    world.state.return_value = False
    assert _close(_issue(labels=()), "card-done") == ("later", "the move to Done")


def test_a_cmd_state_that_raises_answers_later(world):
    world.state.side_effect = RuntimeError("Linear 500")
    word, what = _close(_issue(labels=()), "card-done")
    assert word == "later"
    assert "Linear 500" in what


# --------------------------------------------------------------------------- #
# own-pr-merge waits on its pull request                                       #
# --------------------------------------------------------------------------- #


def test_an_open_pull_request_inside_the_wait_answers_waits(world):
    assert _close(_issue(), "own-pr-merge", pull_request=PR) == (
        "waits", f"pull request {PR} is open")
    assert world.gh.calls == [["gh", "pr", "view", PR, "--json", "state,mergedAt"]]
    assert world.console.calls == [] and world.state.call_count == 0


def test_an_open_pull_request_with_no_receipt_time_waits():
    with patch.object(operator_agent_apply.subprocess, "run", side_effect=Gh().run):
        assert operator_agent_apply.close_by_rule(
            CARD, _issue(), "own-pr-merge", STEP, URL, None, PR) == (
            "waits", f"pull request {PR} is open")


def test_a_pull_request_closed_unmerged_answers_never(world):
    world.gh.said = {"state": "CLOSED", "mergedAt": None}
    assert _close(_issue(), "own-pr-merge", pull_request=PR) == (
        "never", f"pull request {PR} was closed unmerged")
    assert world.console.calls == [] and world.state.call_count == 0


def test_a_pull_request_open_past_pr_wait_days_answers_never(world):
    days = operator_do_ops.load()["pr_wait_days"]
    at = _now() - timedelta(days=days, hours=1)
    assert _close(_issue(), "own-pr-merge", receipt_at=at, pull_request=PR) == (
        "never", f"pull request {PR} is still open {days} days after the receipt")


def test_no_pull_request_named_answers_never(world):
    assert _close(_issue(), "own-pr-merge") == (
        "never", "the receipt names no pull request to wait on")
    assert world.gh.calls == []


def test_a_failed_pull_request_read_answers_later(world):
    world.gh.exit_code = 1
    word, what = _close(_issue(), "own-pr-merge", pull_request=PR)
    assert word == "later"
    assert what.startswith(f"the read of pull request {PR} (")


@pytest.mark.parametrize("said", [{"state": "MERGED", "mergedAt": "2026-12-01T00:00:00Z"},
                                  {"state": "MERGED", "mergedAt": None}])
def test_a_merged_pull_request_closes_the_card(world, said):
    world.gh.said = said
    assert _close(_issue(), "own-pr-merge", pull_request=PR) == (
        "closed", "own-pr-merge · console")
    assert world.console.calls == [(CARD, f"own-pr-merge: {STEP}", URL)]
    assert _close(_issue(labels=()), "own-pr-merge", pull_request=PR) == (
        "closed", "own-pr-merge · state")
    world.state.assert_called_once_with(CARD, "Done", expect=(LANE,))


# --------------------------------------------------------------------------- #
# the receipt URL, when it is a callable                                       #
# --------------------------------------------------------------------------- #


def test_a_callable_receipt_url_is_called_once_and_its_answer_reaches_record(world):
    url = MagicMock(return_value=URL)
    assert _close(_issue(), "record-outcome", receipt_url=url) == (
        "closed", "record-outcome · console")
    url.assert_called_once_with()
    assert world.console.calls == [(CARD, f"record-outcome: {STEP}", URL)]


def test_a_callable_receipt_url_is_never_called_for_a_close_by_state(world):
    url = MagicMock(return_value=URL)
    assert _close(_issue(labels=()), "card-done", receipt_url=url)[0] == "closed"
    assert url.call_count == 0


@pytest.mark.parametrize("said, word", [({"state": "OPEN", "mergedAt": None}, "waits"),
                                        ({"state": "CLOSED", "mergedAt": None}, "never")])
def test_a_callable_receipt_url_is_never_called_for_a_close_that_waits_or_never_lands(
        world, said, word):
    world.gh.said = said
    url = MagicMock(return_value=URL)
    assert _close(_issue(), "own-pr-merge", receipt_url=url, pull_request=PR)[0] == word
    assert url.call_count == 0
    assert world.console.calls == []


def test_a_callable_receipt_url_is_never_called_when_no_pull_request_is_named(world):
    url = MagicMock(return_value=URL)
    assert _close(_issue(), "own-pr-merge", receipt_url=url)[0] == "never"
    assert url.call_count == 0


def test_a_callable_receipt_url_that_raises_answers_later(world):
    url = MagicMock(side_effect=RuntimeError("Linear timed out"))
    word, what = _close(_issue(), "record-outcome", receipt_url=url)
    assert word == "later"
    assert "Linear timed out" in what
    assert world.console.calls == []


@pytest.mark.parametrize("empty", ["", None])
def test_an_empty_receipt_url_answers_later(world, empty):
    url = MagicMock(return_value=empty)
    assert _close(_issue(), "record-outcome", receipt_url=url) == (
        "later", "the receipt's URL — Linear named none")
    url.assert_called_once_with()
    assert world.console.calls == []
    assert _close(_issue(), "record-outcome", receipt_url=empty)[0] == "later"


# --------------------------------------------------------------------------- #
# do_close hands it a callable                                                 #
# --------------------------------------------------------------------------- #


RECEIPT = {"body": "operator-agent: do receipt", "created_at": "2026-12-01T10:00:00.000Z"}


@pytest.mark.parametrize("rule, labels", [("record-outcome", ("no-code",)),
                                          ("card-done", ()),
                                          ("own-pr-merge", ("no-code",))])
def test_do_close_passes_a_callable_and_reads_no_receipt_url_itself(rule, labels, capsys):
    issue = _issue(labels=labels)
    ending = {"rule": rule, "pull_request": PR}
    seen: dict = {}
    reads = MagicMock(name="_receipt_url", return_value=URL)

    def close(card, got_issue, got_rule, step, receipt_url, receipt_at, pull_request=None):
        seen["reads_before"] = reads.call_count
        seen.update(card=card, issue=got_issue, rule=got_rule, step=step,
                    receipt_url=receipt_url, receipt_at=receipt_at, pull_request=pull_request)
        return "closed", f"{got_rule} · state"

    decision = SimpleNamespace(step=STEP)
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(operator_agent_apply, "_read_close",
                                         return_value=(issue, [])))
        stack.enter_context(patch.object(operator_agent_apply, "_owed",
                                         return_value=(RECEIPT, ending)))
        stack.enter_context(patch.object(operator_decide, "do_decision_from_receipt",
                                         return_value=decision))
        stack.enter_context(patch.object(operator_agent_apply, "_receipt_url", reads))
        stack.enter_context(patch.object(operator_agent_apply, "close_by_rule",
                                         side_effect=close))
        assert operator_agent_apply.do_close(CARD) == operator_agent_apply.EXIT_OK
        assert reads.call_count == 0
        # The callable is the receipt's own read, made only when called.
        assert seen["receipt_url"]() == URL

    assert seen["reads_before"] == 0
    assert callable(seen["receipt_url"]) and not isinstance(seen["receipt_url"], str)
    assert (seen["card"], seen["issue"], seen["rule"], seen["step"], seen["pull_request"]) == (
        CARD, issue, rule, STEP, PR)
    assert seen["receipt_at"] == datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    reads.assert_called_once_with(CARD, RECEIPT)
    assert capsys.readouterr().out.splitlines() == [
        f"operator-agent: {CARD} closed — {rule} · state"]


@pytest.mark.parametrize("word, what, line, code", [
    ("waits", f"pull request {PR} is open", f"close waits — pull request {PR} is open", 0),
    ("later", "the move to Done", None, 4),
])
def test_do_close_prints_the_answer_close_by_rule_gives(word, what, line, code, capsys):
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(operator_agent_apply, "_read_close",
                                         return_value=(_issue(), [])))
        stack.enter_context(patch.object(operator_agent_apply, "_owed",
                                         return_value=(RECEIPT, {"rule": "card-done"})))
        stack.enter_context(patch.object(operator_decide, "do_decision_from_receipt",
                                         return_value=SimpleNamespace(step=STEP)))
        stack.enter_context(patch.object(operator_agent_apply, "close_by_rule",
                                         return_value=(word, what)))
        assert operator_agent_apply.do_close(CARD) == code
    out = capsys.readouterr().out
    if line:
        assert out.splitlines() == [f"operator-agent: {CARD} {line}"]
    else:
        assert out.splitlines() == [operator_agent_apply.refusal_line(
            CARD, operator_decide.DO, what)]
