"""The sweep hands the merge slot on exactly as it did until a repo switches merge sets on.

The gate's half is test_merge_set_off_is_unchanged.py. This is the sweep's: every call
`reconcile.hand_merge_slot()` makes and every line it prints, with no `merge_sets` in
`.github/bureau/merge-recheck.json` and with each value that still means one at a time, compared
with what it did before merge sets existed, recorded at cd87caf5 in
tests/fixtures/merge_set_off_sweep_calls.json. One thing in the record was changed since, by hand:
its six listings also ask for `isCrossRepository`, as the sweep's do now (DRE-13657). The stand-in
for `gh` and for `merge_slot.py holder` is test_reconcile_merge_slot.py's, which refuses any call
it doesn't know.

Re-record only from `scripts/reconcile.py` as it was before merge sets, in a copy of the repo at
that commit:

    python3 tests/test_merge_set_off_sweep_is_unchanged.py --record

and add that field to its six listings again.

Run: python3 -m pytest tests/test_merge_set_off_sweep_is_unchanged.py -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "fixtures" / "merge_set_off_sweep_calls.json"
sys.path.insert(0, str(ROOT / "tests"))

import test_reconcile_merge_slot as slot  # noqa: E402
from test_merge_set_off_is_unchanged import NO_SLOT, OFF, ONE_AT_A_TIME  # noqa: E402

reconcile = slot.reconcile
STALE = "holder-merged"
RUNNING = {"checks": [slot._check(status="in_progress", conclusion=None)],
           "runs": [slot._run(status="in_progress")]}
RED = {"checks": [slot._check(), slot._check(name="CI / lint", conclusion="failure")]}


def held(**answers):
    return slot._holder_case("agent/DRE-301-work", **answers)


def sent_once():
    """#245 was sent at this tip already, so #246 is next."""
    prs = slot._three_waiting()
    prs[0]["comments"].append(slot._note(
        slot._handoff_opener(slot.HEAD_245) + " sent", author=slot.WORKER))
    return prs


def a_repair_waits():
    return [*slot._three_waiting(),
            slot._pr(250, slot.HEAD_250, branch="repair/main-red-ci",
                     comments=[slot._waiting(slot.HEAD_250, slot.AT_1020)])]


# Each pass of the sweep, by what it finds.
PASSES = {
    "free, three open and two waiting": lambda: slot.Fake(prs=slot._three_waiting()),
    "free, a repair waiting": lambda: slot.Fake(prs=a_repair_waits()),
    "free, the first already sent": lambda: slot.Fake(prs=sent_once()),
    "free, nobody waiting": lambda: slot.Fake(prs=[]),
    "held fresh, checks finished green": lambda: held(),
    "held fresh, checks finished red": lambda: held(**RED),
    "held fresh, checks running": lambda: held(**RUNNING),
    "held fresh, nothing reported yet": lambda: held(checks=[], runs=[]),
    "held fresh, already sent back": lambda: held(comments=[slot._note(
        slot._holder_opener(slot.REFRESHED) + " sent", author=slot.WORKER)]),
    "stale": lambda: slot.Fake(holder=slot._held(301, slot.OLD_HEAD, STALE),
                               prs=slot._three_waiting()),
    "stale, nobody waiting": lambda: slot.Fake(
        holder=slot._held(301, slot.OLD_HEAD, STALE), prs=[]),
    "unreadable": lambda: slot.Fake(holder=slot.UNREADABLE, prs=slot._three_waiting()),
}


def steady(argv):
    """The call without what differs between two machines: which Python, and where the repo is."""
    return ["<python>" if a == sys.executable
            else "merge_slot.py" if a.endswith("merge_slot.py") else a for a in argv]


def one_pass(name, declaration):
    """What the sweep calls and prints in one pass, in a repo that declares `declaration`."""
    fake, said, back = PASSES[name](), io.StringIO(), os.getcwd()
    with tempfile.TemporaryDirectory() as repo, \
            mock.patch.object(reconcile, "REPO", slot.REPO), \
            mock.patch.object(reconcile, "REPO_SLUG", "agent-bureau"), \
            mock.patch.dict(os.environ), contextlib.redirect_stdout(said):
        for token in ("GH_DISPATCH_TOKEN", "GH_READ_TOKEN"):
            os.environ.pop(token, None)
        slot._declare(Path(repo), declaration)
        os.chdir(repo)
        try:
            slot._hand(fake)
        finally:
            os.chdir(back)
    return {"calls": [steady(call) for call in fake.calls],
            "said": said.getvalue().splitlines(), "dispatched": fake.dispatched}


def record():
    return {base: {name: one_pass(name, declaration) for name in PASSES}
            for base, declaration in (("one-at-a-time", ONE_AT_A_TIME), ("no-slot", NO_SLOT))}


@pytest.fixture(scope="module")
def golden():
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_the_record_shows_the_sweep_at_work(golden):
    """A record of nothing would match a sweep that does nothing."""
    assert {base: set(passes) for base, passes in golden.items()} == {
        "one-at-a-time": set(PASSES), "no-slot": set(PASSES)}
    sent = {name: seen["dispatched"] for name, seen in golden["one-at-a-time"].items()}
    assert sent == {
        "free, three open and two waiting": [245], "free, a repair waiting": [250],
        "free, the first already sent": [246], "free, nobody waiting": [],
        "held fresh, checks finished green": [301], "held fresh, checks finished red": [301],
        "held fresh, checks running": [], "held fresh, nothing reported yet": [],
        "held fresh, already sent back": [], "stale": [245], "stale, nobody waiting": [],
        "unreadable": []}
    for seen in golden["no-slot"].values():
        assert seen["calls"] == [] and len(seen["said"]) == 1


@pytest.mark.parametrize("name", PASSES)
def test_with_no_merge_sets_the_sweep_is_as_it_was(golden, name):
    assert one_pass(name, ONE_AT_A_TIME) == golden["one-at-a-time"][name]


@pytest.mark.parametrize("value", OFF)
@pytest.mark.parametrize("name", PASSES)
def test_a_value_that_means_one_at_a_time_changes_nothing(golden, name, value):
    declared = {**ONE_AT_A_TIME, "merge_sets": OFF[value]}
    assert one_pass(name, declared) == golden["one-at-a-time"][name]


@pytest.mark.parametrize("name", PASSES)
def test_the_key_alone_reads_no_slot(golden, name):
    assert one_pass(name, {**NO_SLOT, "merge_sets": 4}) == golden["no-slot"][name]


if __name__ == "__main__":
    if sys.argv[1:] != ["--record"]:
        sys.exit("usage: python3 tests/test_merge_set_off_sweep_is_unchanged.py --record")
    GOLDEN.write_text(json.dumps(record(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"recorded {2 * len(PASSES)} passes into {GOLDEN}")
