"""The sweep sends a set back to the gate when GitHub's own wake is lost (DRE-12939).

While the slot's holder is being tested in a set, the checks that matter are on the
set's pull request and not on the holder's. The stand-in and the holder cases are
tests/test_reconcile_merge_slot.py's.

Run: python3 -m pytest tests/test_reconcile_merge_set.py -v
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from test_reconcile_merge_slot import (  # noqa: E402,F401
    SWITCH_ON, WORKER, Fake, _check, _declare, _hand, _held, _note, _pr, _product_repo,
    _run,
)

SET = "8" * 40
SETS_ON = {**SWITCH_ON, "merge_sets": 4}


def minutes_ago(n):
    return (datetime.now(timezone.utc) - timedelta(minutes=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


class SetFake(Fake):
    """`gh pr list --head bot/merge-set` answers with the set, when there is one."""

    def __init__(self, sets=(), **kw):
        super().__init__(holder=_held(301, "6" * 40), holder_pr=_pr(301, "6" * 40), **kw)
        self.sets, self.set_reads = sets, 0

    def __call__(self, argv, **kwargs):
        if argv[1:3] == ["pr", "list"]:
            assert argv[argv.index("--head") + 1] == "bot/merge-set"
            self.set_reads += 1
            self.calls.append(list(argv))
            return self._ok(self.sets)
        return super().__call__(argv, **kwargs)


def a_set(comments=(), age=10):
    return {**_pr(900, SET, branch="bot/merge-set", draft=True, comments=comments),
            "createdAt": minutes_ago(age)}


@pytest.fixture
def sets_on(tmp_path):
    _declare(tmp_path, SETS_ON)


def test_a_finished_set_is_sent_and_the_holder_is_not(sets_on):
    fake = _hand(SetFake([a_set()]))
    assert fake.dispatched == [900]
    assert [n for n, _ in fake.notes] == [900]


def test_a_red_set_is_sent_the_same_way(sets_on):
    assert _hand(SetFake([a_set()], checks=[_check(conclusion="failure")])).dispatched == [900]


def test_a_running_set_waits_and_so_does_its_holder(sets_on):
    assert _hand(SetFake([a_set()], runs=[_run(status="in_progress")])).dispatched == []


def test_it_is_sent_once_for_one_commit(sets_on):
    line = _hand(SetFake([a_set()])).notes[0][1]
    assert _hand(SetFake([a_set([_note(line, author=WORKER)])])).dispatched == []


def test_one_past_its_time_is_sent_once_more_even_while_it_runs(sets_on):
    line = _hand(SetFake([a_set()])).notes[0][1]
    late = a_set([_note(line, author=WORKER)], age=50)
    fake = _hand(SetFake([late], runs=[_run(status="in_progress")]))
    assert fake.dispatched == [900]
    late["comments"].append(_note(fake.notes[0][1], author=WORKER))
    assert _hand(SetFake([late])).dispatched == []


def test_with_no_set_the_holder_is_sent_as_before(sets_on):
    assert _hand(SetFake([])).dispatched == [301]


def test_without_the_setting_no_set_is_looked_for(tmp_path):
    _declare(tmp_path, SWITCH_ON)
    fake = _hand(SetFake([a_set()]))
    assert fake.set_reads == 0 and fake.dispatched == [301]


def test_an_unread_list_sends_nothing(sets_on):
    fake = SetFake()
    fake.sets = {"message": "Server Error"}
    assert _hand(fake).dispatched == []
