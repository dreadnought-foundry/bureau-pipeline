"""117 real pushes, replayed through merge sets against a stand-in GitHub (DRE-12939).

The pushes are one product's, December 20 to 22, 2026: when each was ready, which files it shares
with another, and what kind it is. Only numbers are kept (tests/fixtures/merge_set_pushes.json).
`merge_set_run.py`'s own `form` and `land` make, test and land every set. What the merge gate does
around them is played here: who has the slot, a waiting note for each that waits, and one pull
request tested alone where no set was made.

What has to hold, however the pushes fall:

  1. `main` only ever moves to work whose tests passed, and for a set to exactly the tested commit.
  2. Two pushes that pass apart and fail together never both land. In the real three days #23 and
     #38 of these did, and broke `main`.
  3. Every push ends merged, or named as the one that failed.

THE STAND-IN IS NOT PROOF OF GITHUB. That GitHub marks a set and each of its members as merged when
`main` is moved to the set's commit is an assumption, made in tests/merge_set_world.py. A trial on a
sandbox repo has to show it.

Run: python3 -m pytest tests/test_merge_set_replay.py -v
"""

from __future__ import annotations

import json
import random
import sys
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import merge_set
import merge_set_run
import merge_slot
from merge_set_world import FIRST_DAY, GATE, REPO, GitHub, Refused

SAVED = json.loads((ROOT / "tests" / "fixtures" / "merge_set_pushes.json").read_text())
PUSHES, CLASH = SAVED["pushes"], SAVED["clash"]
#: Minutes: one run of the tests, and the gate's work on either side of it.
RUN, HANDOVER = 9.5, 2
#: How long before it was ready a push last had `main` brought in.
AGE = 60
SETS_OF_FOUR = {"require_current_main": True, "merge_sets": 4,
                "order_sensitive_paths": ["migrations/"]}


class Calls:
    """`merge_set_run.GitHub`, answered by the stand-in. `drop` is how often a call fails, before
    or after GitHub acted on it."""

    def __init__(self, world, drop=0.0, rng=None):
        self.world, self.drop, self.rng = world, drop, rng

    def _ask(self, argv, body=""):
        lost = self.drop and self.rng.random() < self.drop
        if lost and self.rng.random() < 0.5:
            raise merge_set_run.GitHubError(502, "Server Error")
        try:
            answer = self.world.gh(argv, body)
        except Refused as refused:
            raise merge_set_run.GitHubError(refused.status, str(refused)) from refused
        if lost:
            raise merge_set_run.GitHubError(502, "Server Error")
        return {} if answer is None else json.loads(json.dumps(answer))

    def get(self, path):
        return self._ask(["api", path])

    def send(self, method, path, body):
        if body is None:
            return self._ask(["api", "-X", method, path])
        return self._ask(["api", "-X", method, path, "--input", "-"], json.dumps(body))


class Gate:
    """The gate's answer on one member, asked again just before a set lands."""

    def __init__(self, replay):
        self.replay, self.finished, self.released = replay, [], []

    def check(self, number):
        return "hold" if number in self.replay.held else "merge"

    def finish(self, number, facts=None):
        self.finished.append(number)

    def skipped(self, number):
        return False

    def holds(self, number, head):
        return True

    def release(self, number):
        self.released.append(number)


class Replay:
    def __init__(self, pushes=PUSHES, declaration=SETS_OF_FOUR, drop=0.0, seed=0, locked=False):
        self.world, self.rng = GitHub(), random.Random(seed)
        self.world.now["locked"] = locked
        self.pushes = {p["push"]: p for p in pushes}
        # A set's own pull request takes the next free number, so these are out of its way.
        self.arriving = sorted(pushes, key=lambda p: (p["minute"], p["push"]))
        self.gate = Gate(self)
        self.sets = merge_set_run.Sets(
            repo=REPO, base="main", qa_login=GATE, declaration=declaration,
            github=Calls(self.world, drop, self.rng), gate=self.gate, clear=self.clear,
            now=lambda: FIRST_DAY + timedelta(minutes=self.world.now["minute"]),
            pause=lambda _: None)
        self.line, self.failed, self.held = [], [], set()
        self.made, self.answers, self.waited = [], [], {}
        self.runs = 0
        self.spoiled = {}  # each set that may no longer land, and why
        self.while_testing = lambda replay, pull: None

    def clear(self, number, head):
        return True

    @property
    def minute(self):
        return self.world.now["minute"]

    def wait(self, minutes):
        self.world.now["minute"] += minutes
        while self.arriving and self.arriving[0]["minute"] <= self.minute:
            self.arrive(self.arriving.pop(0))

    def arrive(self, push):
        """Its own tests passed, on `main` as it was then, and the gate said merge. It takes its
        place in the line, with the gate's waiting note for its commit."""
        number = push["push"]
        self.world.open(number, f"{push['kind']}/{number}",
                        [*push["changes"], f"own/{number}"],
                        made_from=self.world.main_at(self.minute - AGE))
        self.world.test(self.world.head(number))
        self.world.say(number, merge_slot.waiting_note(self.world.head(number), 1))
        self.line.append(number)
        self.waited[number] = -push["minute"]

    def test(self, sha):
        self.runs += 1
        self.wait(RUN)
        return self.world.test(sha)

    def go(self, most=3000):
        """Hand the slot on until every push has merged or failed."""
        while self.line or self.arriving:
            most -= 1
            assert most, f"the line stopped moving: {self.line}, last {self.answers[-3:]}"
            if not self.line:
                self.wait(self.arriving[0]["minute"] - self.minute)
            self.wait(HANDOVER)
            repairs = [n for n in self.line if self.pushes[n]["kind"] == "repair"]
            self.turn((repairs or self.line)[0])
            for number in [n for n in self.line if self.world.pull(n)["merged"]]:
                self.line.remove(number)
                self.waited[number] += self.minute
        return self

    def turn(self, leader):
        """One holder of the slot, as the gate takes it through."""
        head = self.world.head(leader)
        if not self.world.contains(head, self.world.main):
            answer = self.sets.form(leader, head)
            self.answers.append(answer)
            if answer["set"] in ("formed", "testing"):
                return self.see_through(answer)
            try:
                self.world.refresh(leader)
            except Refused:
                return self.fail(leader)
            if not self.test(self.world.head(leader)):
                return self.fail(leader)
        if self.world.contains(self.world.head(leader), self.world.main):
            self.world.merge_alone(leader)

    def see_through(self, answer):
        """A set's own checks, and the gate's wake when they end, until it lands or is gone."""
        tests = 0
        while answer.get("pull"):
            number, tests = answer["pull"], tests + 1
            assert tests <= 3, f"one set was tested again and again: {self.answers[-3:]}"
            if answer.get("members"):
                self.made.append(answer["members"])
            self.while_testing(self, number)
            self.test(self.world.head(number))
            again = 0
            while (answer := self.sets.land(number))["set"] == "waiting":
                again += 1  # GitHub didn't answer: the gate wakes again
                assert again < 500, answer
            self.answers.append(answer)
            assert not (number in self.spoiled and answer["set"] == "landed"), (
                f"a set landed after it changed: {self.spoiled[number]}")
            if answer.get("pull"):
                self.wait(HANDOVER)

    def fail(self, number):
        """It fails by itself, on the latest `main`. Its author is told, and it leaves the line."""
        self.line.remove(number)
        self.failed.append(number)
        del self.waited[number]


def nothing_untested_landed(replay):
    world = replay.world
    assert world.now["moves"], "main never moved"
    for move in world.now["moves"]:
        assert move["green"], f"main moved to work no test passed: {move}"
        assert world.would_pass(move["to"]), f"main was moved to work that fails: {move}"
        # A pull request's own merge holds just what its tested head held.
        assert world.holds(move["to"]) == world.holds(move["tested"])


def everyone_is_accounted_for(replay):
    merged = {n for n in replay.pushes if replay.world.pull(n)["merged"]}
    assert merged | set(replay.failed) == set(replay.pushes)
    assert not merged & set(replay.failed)
    assert replay.world.holds(replay.world.main) == merged, "what main holds and what shows merged"


def every_set_kept_the_rules(replay):
    for members in replay.made:
        assert 2 <= len(members) <= 4
        pushes = [replay.pushes[n] for n in members]
        assert all(p["kind"] == "agent" for p in pushes), members
        files = [f for p in pushes for f in p["changes"]]
        assert len(files) == len(set(files)), f"two of {members} change one file"
        assert not any(f.startswith((".github/", "migrations/")) for f in files), members


def nothing_was_left_behind(replay):
    assert merge_set.BRANCH not in replay.world.now["branches"]
    assert not [n for n, p in replay.world.now["pulls"].items() if p["state"] == "open"
                and int(n) not in replay.failed]


def holds_up(replay):
    nothing_untested_landed(replay)
    everyone_is_accounted_for(replay)
    every_set_kept_the_rules(replay)
    nothing_was_left_behind(replay)


def average(replay):
    return sum(replay.waited.values()) / len(replay.waited)


#: The same pushes, arriving twice as fast: a longer line, and so more and bigger sets.
BUSY = [{**p, "minute": p["minute"] / 2} for p in PUSHES]


def as_they_were(**how):
    replay = Replay(**how)
    replay.world.clash(*CLASH)
    return replay


@pytest.mark.parametrize("locked", [False, True], ids=["open main", "locked main"])
@pytest.mark.parametrize("pushes", [PUSHES, BUSY], ids=["as they were", "twice as fast"])
def test_the_three_days(pushes, locked):
    """On a `main` that takes pull requests only, the same sets land (DRE-13521)."""
    replay = as_they_were(pushes=pushes, locked=locked).go()
    holds_up(replay)
    assert replay.failed == [CLASH[1]], "the later of the two that clash is the one sent back"
    landed = [a["members"] for a in replay.answers if a["set"] == "landed"]
    assert len(landed) > 10 and max(map(len, landed)) == 4, "sets were made, and filled"
    # Each landing gave the slot back once, for its leader, and finished every member.
    assert replay.gate.released == [m[0] for m in landed]
    assert sorted(replay.gate.finished) == sorted(n for m in landed for n in m)


@pytest.mark.parametrize("pushes", [PUSHES, BUSY], ids=["as they were", "twice as fast"])
def test_sets_save_test_runs_and_waiting(pushes):
    one_at_a_time = as_they_were(pushes=pushes, declaration={"require_current_main": True}).go()
    holds_up(one_at_a_time)
    assert one_at_a_time.made == []
    fours = as_they_were(pushes=pushes).go()
    assert fours.runs < one_at_a_time.runs
    assert average(fours) < average(one_at_a_time)


@pytest.mark.parametrize("seed", range(12))
def test_when_some_pushes_fail_only_with_the_latest_main(seed):
    """One in twelve fails, in a set or alone, and only those are sent back."""
    replay = as_they_were(pushes=BUSY)
    bad = {p["push"] for p in PUSHES if random.Random(f"{seed} {p['push']}").random() < 1 / 12}
    for number in bad:
        replay.world.break_push(number)
    replay.go()
    holds_up(replay)
    assert set(replay.failed) - {CLASH[1]} == bad - {CLASH[1]}


@pytest.mark.parametrize("seed", range(8))
def test_when_pushes_clash_in_pairs(seed):
    rng, replay = random.Random(seed), as_they_were(pushes=BUSY)
    pairs = [sorted(rng.sample(range(1, len(PUSHES) + 1), 2)) for _ in range(15)]
    for pair in pairs:
        replay.world.clash(*pair)
    replay.go()
    holds_up(replay)
    for one, other in [*pairs, CLASH]:
        assert {one, other} & set(replay.failed), f"#{one} and #{other} both landed"


@pytest.mark.parametrize("seed", range(8))
def test_when_git_cant_merge_some_together(seed):
    rng, replay = random.Random(seed), as_they_were(pushes=BUSY)
    for _ in range(25):
        replay.world.conflict(*rng.sample(range(1, len(PUSHES) + 1), 2))
    replay.go()
    holds_up(replay)


@pytest.mark.parametrize("locked", [False, True], ids=["open main", "locked main"])
@pytest.mark.parametrize("seed", range(12))
def test_when_the_world_moves_while_a_set_is_tested(seed, locked):
    """A new commit on a member, a member held, closed or made a draft, or `main` moved by hand."""
    rng, replay = random.Random(seed), as_they_were(pushes=BUSY, locked=locked)

    def meddle(replay, pull):
        world, members = replay.world, replay.made[-1]
        number, what = rng.choice(members), rng.randrange(8)
        if what == 0:
            head = world.push(number)
            world.test(head)
            world.say(number, merge_slot.waiting_note(head, 1))
        elif what == 1:
            replay.held.add(number)
        elif what == 2:
            world.pull(number)["draft"] = True
        elif what == 3:
            tip = world.commit([world.main], "By hand", world.holds(world.main))
            world.test(tip)
            world.move("main", tip, tested=tip)
        else:
            return
        meddled.append(what)
        replay.spoiled[pull] = ("a new commit", "held", "made a draft", "main moved")[what], number

    meddled = []
    replay.while_testing = meddle
    replay.go()
    assert set(meddled) == {0, 1, 2, 3}
    holds_up(replay)


def test_when_main_can_never_be_moved_to_a_set():
    """Every push still merges, one at a time: a refused set's leader goes alone."""
    replay = as_they_were()
    replay.world.now["refuses_moves"] = True
    replay.go()
    holds_up(replay)
    assert replay.failed == [CLASH[1]]
    assert replay.made and not [a for a in replay.answers if a["set"] == "landed"]


@pytest.mark.parametrize("locked", [False, True], ids=["open main", "locked main"])
@pytest.mark.parametrize("seed", range(20))
def test_when_github_drops_calls(seed, locked):
    """One call in fifteen fails, half of them after GitHub has acted. Whatever is lost, nothing
    untested lands."""
    replay = as_they_were(pushes=BUSY, drop=1 / 15, seed=seed, locked=locked)
    replay.go()
    nothing_untested_landed(replay)
    everyone_is_accounted_for(replay)
    every_set_kept_the_rules(replay)
