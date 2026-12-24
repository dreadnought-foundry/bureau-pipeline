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
sys.path.insert(0, str(ROOT / "scripts"))

import merge_set_run  # noqa: E402
from test_reconcile_merge_slot import (  # noqa: E402,F401
    SWITCH_ON, WORKER, Fake, _check, _declare, _hand, _held, _note, _pr, _product_repo,
    _holder_opener, _run,
)

SET, HOLDER = "8" * 40, "6" * 40
SETS_ON = {**SWITCH_ON, "merge_sets": 4}


def minutes_ago(n):
    return (datetime.now(timezone.utc) - timedelta(minutes=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


class SetFake(Fake):
    """`gh pr list --head bot/merge-set` answers with the set, when there is one. As `gh`
    does, it gives the fields it was asked for, and the newest 30 unless told how many."""

    def __init__(self, sets=(), landed=(), holder_notes=(), **kw):
        super().__init__(holder=_held(301, HOLDER),
                         holder_pr=_pr(301, HOLDER, comments=holder_notes), **kw)
        self.sets, self.landed, self.set_reads = sets, landed, 0

    def __call__(self, argv, **kwargs):
        if argv[1:3] == ["pr", "list"]:
            assert argv[argv.index("--head") + 1] == "bot/merge-set"
            self.set_reads += 1
            self.calls.append(list(argv))
            found = self.landed if "all" in argv else self.sets
            if isinstance(found, dict):
                return self._ok(found)
            fields = argv[argv.index("--json") + 1].split(",")
            most = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 30
            return self._ok([{f: one[f] for f in fields} for one in found[:most]])
        return super().__call__(argv, **kwargs)


def a_set(comments=(), age=10, author="app/agent-bureau-qa-bot", number=900, fork=False):
    """The author is spelled as `gh pr list` spells an App."""
    return {**_pr(number, SET, branch="bot/merge-set", draft=True, comments=comments),
            "createdAt": minutes_ago(age), "isCrossRepository": fork,
            "author": {"login": author, "is_bot": author.startswith("app/")}}


#: Pull requests from a branch of the same name that are not the gate's.
NOT_THE_GATES = {
    "a person's": {"author": "someone"}, "from a fork": {"fork": True},
    "another bot's": {"author": "app/agent-bureau-bot"},
    "a person named like the bot": {"author": "agent-bureau-qa-bot"}}


@pytest.fixture(params=NOT_THE_GATES.values(), ids=NOT_THE_GATES)
def another(request):
    return request.param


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


def test_one_that_is_not_the_gates_own_is_no_set(sets_on, another):
    assert _hand(SetFake([a_set(**another)])).dispatched == [301]


def test_the_gates_own_is_found_behind_others(sets_on, another):
    others = [a_set(**another, number=901 + n) for n in range(40)]
    assert _hand(SetFake([*others, a_set()])).dispatched == [900]


def test_without_the_setting_no_set_is_looked_for(tmp_path):
    _declare(tmp_path, SWITCH_ON)
    fake = _hand(SetFake([a_set()]))
    assert fake.set_reads == 0 and fake.dispatched == [301]


def test_an_unread_list_sends_nothing(sets_on):
    fake = SetFake()
    fake.sets = {"message": "Server Error"}
    assert _hand(fake).dispatched == []


# ---------------------------------------------------------------------------
# A set that landed and was not finished
# ---------------------------------------------------------------------------

def landing(*more, ago=30):
    return a_set([_note(f"{merge_set_run.LANDING}{SET} on main's {HOLDER}", at=minutes_ago(ago)),
                  *more], age=60)


def sends(count, ago):
    line = f"🔁 regate @{SET} to finish a merge set: sent"
    return [_note(line, author=WORKER, at=minutes_ago(ago)) for _ in range(count)]


RUNNING = {"runs": [_run(status="in_progress")]}  # so nothing is sent for the holder


def test_a_landing_that_stopped_is_sent_to_be_finished(sets_on):
    fake = _hand(SetFake(landed=[landing()], **RUNNING))
    assert fake.dispatched == [900]
    assert fake.notes[0][1].startswith(f"🔁 regate @{SET} to finish a merge set:")


# Each is made as its test runs: made as the file loads, it would age with the whole run.
@pytest.mark.parametrize("one", [
    lambda: landing(ago=2), lambda: a_set(age=60),
    lambda: landing(_note(f"{merge_set_run.OVER}{SET}")),
    lambda: landing(*sends(1, ago=3)), lambda: landing(*sends(3, ago=30)),
    lambda: a_set([_note(f"{merge_set_run.LANDING}{SET}", author="someone", at=minutes_ago(30))]),
], ids=["still landing", "never landed", "finished", "just sent", "sent three times",
        "not the gate's word"])
def test_no_other_set_is(sets_on, one):
    assert _hand(SetFake(landed=[one()], **RUNNING)).dispatched == []


def test_only_the_gates_own_is_finished(sets_on, another):
    others = [{**landing(), **{k: a_set(**another)[k] for k in ("author", "isCrossRepository")},
               "number": 901 + n} for n in range(40)]
    assert _hand(SetFake(landed=others, **RUNNING)).dispatched == []
    assert _hand(SetFake(landed=[*others, landing()], **RUNNING)).dispatched == [900]


def test_it_is_sent_again_when_the_first_did_not_finish_it(sets_on):
    assert _hand(SetFake(landed=[landing(*sends(1, ago=15))], **RUNNING)).dispatched == [900]


def test_an_unread_list_of_them_stops_nothing_else(sets_on):
    assert _hand(SetFake(landed={"message": "Server Error"})).dispatched == [301]


# ---------------------------------------------------------------------------
# The holder's own turn, after its set ended
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("opener", [merge_set_run.DROPPED, merge_set_run.ALONE])
def test_a_holder_whose_set_ended_is_sent_once_more(sets_on, opener):
    """The gate asks for it itself. This is for when that wake is lost."""
    before = _note(_holder_opener(HOLDER) + " sent", author=WORKER, at=minutes_ago(40))
    ended = _note(f"{opener}{HOLDER}\n\nwhy", at=minutes_ago(20))
    after = _note(_holder_opener(HOLDER) + " sent", author=WORKER, at=minutes_ago(5))
    assert _hand(SetFake(holder_notes=[before])).dispatched == []
    assert _hand(SetFake(holder_notes=[before, ended])).dispatched == [301]
    assert _hand(SetFake(holder_notes=[before, ended, after])).dispatched == []
