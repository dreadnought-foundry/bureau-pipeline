"""The real merge gate and the real set commands, run together (DRE-12939).

Every other test plays one side of a merge set. Here `evaluate_and_merge.sh`, `merge_set_run.py`
and `merge_slot.py` are the real scripts, started as commands, and they share one stand-in GitHub
(tests/merge_set_world.py). A test does only what people, CI and GitHub's wakes do: it opens pull
requests, runs their checks and wakes the gate.

GITHUB MARKING A SET AND ITS MEMBERS AS MERGED IS AN ASSUMPTION of that stand-in, not something
these tests show. A trial on a sandbox repo has to show it.

Run: python3 -m pytest tests/test_merge_set_end_to_end.py -v
"""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404 — fixed argv, our own scripts
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import merge_set
import merge_set_run
import merge_slot
from merge_set_world import GitHub
from test_merge_gate_current_main_wiring import ON, QA, REPO, World, answer, approve

WORKER = "app/agent-bureau-bot"


def reject(head):
    return f"🔎 QA Critic — VERDICT: REQUEST_CHANGES @{head}"


def fail_verification(head):
    return f"🧪 QA Verifier — VERDICT: FAIL @{head}"


class Repo(World):
    """The gate's own test repo, with its `gh` answered from one world for every pull request."""

    def __init__(self, test, sets=4):
        super().__init__(test, declaration={**ON, "merge_sets": sets}, check_lines=False)
        self.state = self.td / "github.json"
        (self.td / "bin" / "gh").rename(self.td / "bin" / "gh-gate")
        (self.td / "bin" / "gh").write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{ROOT / "tests" / "merge_set_world.py"}" "$@"\n')
        (self.td / "bin" / "gh").chmod(0o755)  # nosec B103 — a test stub on PATH
        world = GitHub(self.state)
        world.now.update(repo=REPO, gate=QA, real_time=True)
        world.save()
        self.output = ""

    @property
    def github(self):
        return GitHub(self.state)

    def do(self, what, *args):
        """One thing done to the repo by somebody else, saved."""
        world = self.github
        done = getattr(world, what)(*args)
        world.save()
        return done

    def push(self, number, *files):
        """A pull request whose checks passed and whose review approved it."""
        world = self.github
        world.open(number, f"agent/DRE-{number}-x", files or [f"src/{number}.py"], author=WORKER)
        world.test(world.head(number))
        world.say(number, approve(world.head(number)))
        world.save()

    def test_and_wake(self, number):
        """Its checks run on its head now, and CI wakes the gate."""
        self.do("test", self.github.head(number))
        self.wake(number)

    def pass_alone(self, number):
        """One the gate refreshed: approved at its new commit, tested and woken. A real repo
        carries the approval over by its content; that rule has its own tests."""
        self.do("say", number, approve(self.github.head(number)))
        self.test_and_wake(number)

    def wake(self, number, stops=False):
        """The gate, for this pull request, and for each one it asks to have sent back. With
        `stops` the run is lost partway."""
        world = self.github
        (self.td / "fixture.json").write_text(json.dumps({
            "view": world.pr_view([str(number), "--json", "headRefName,headRefOid"]),
            "release": self.release, "check_runs": []}))
        (self.td / f"comments-{number}.json").write_text("[]")
        done = subprocess.run(  # nosec B603 B607 — fixed argv, our own script
            ["bash", str(self.script)], cwd=self.td, capture_output=True, text=True, check=False,
            env={**self.env(number, self.td / "gh.log"), "GITHUB_STATE": str(self.state),
                 "OTHER_GH": str(self.td / "bin" / "gh-gate"), "BRANCH_CLEANUP_WAIT_SECONDS": "0",
                 "RED_MAIN_ANSWER": json.dumps(answer("green"))})
        self.output += f"\n===== the gate, for #{number}\n{done.stdout}\n{done.stderr}"
        self.test.assertEqual(done.returncode != 0, stops, self.output)
        world = self.github
        sent, world.now["sent"] = world.now["sent"], []
        world.save()
        for again in sent:
            self.wake(int(again))

    def the_set(self):
        """The open set's own pull request, or None."""
        return next((int(n) for n, p in self.github.now["pulls"].items()
                     if p["branch"] == merge_set.BRANCH and p["state"] == "open"), None)

    def members(self):
        """What the open set's branch holds that `main` doesn't."""
        world = self.github
        return sorted(world.holds(world.head(self.the_set())) - world.holds(world.main))

    def merged(self, *numbers):
        return [n for n in numbers if self.github.pull(n)["merged"]]

    def holder(self):
        world = self.github
        _, tag = merge_slot.current([{"ref": r, "object": {"sha": s}}
                                     for r, s in world.now["refs"].items()])
        record = merge_slot.parse_record(world.now["tags"][tag]["message"]) if tag else None
        return record["pr"] if record and record["held"] else None

    def notes(self, number, opener):
        return [c["body"] for c in self.github.pull(number)["comments"]
                if c["body"].startswith(opener)]

    def told_merged(self):
        """The cards told that their pull request merged."""
        return [card for card, body in self.card_writes if "Auto-merged" in body]

    @property
    def card_writes(self):
        rows = [json.loads(line) for line in (self.td / "linear.log").read_text().splitlines()]
        return [(r["args"][1], " ".join(r["args"][2:])) for r in rows if r["args"][0] == "comment"]


class RealGateTest(unittest.TestCase):
    """#1 is tested alone while #2 to #5 wait behind it. It merges, and #2 has the slot next."""

    def setUp(self):
        self.repo = Repo(self)
        (self.repo.td / "linear.log").write_text("")
        self.assertIsNone(os.environ.get("MERGE_SET_MODE"))

    def four_waiting(self):
        repo = self.repo
        repo.push(1)
        repo.push(6, "docs/note.md")
        repo.do("merge_alone", 6)  # `main` moves, so #1 is behind it
        repo.wake(1)
        self.assertEqual(repo.holder(), 1, repo.output)
        self.assertIsNone(repo.the_set(), "nothing else was ready yet")
        for number in range(2, 6):
            repo.push(number)
        for number in range(2, 6):
            repo.wake(number)
            self.assertEqual(len(repo.notes(number, merge_slot.WAITING_OPENER)), 1, repo.output)
        repo.pass_alone(1)
        self.assertEqual(repo.merged(1), [1], repo.output)
        self.assertIsNone(repo.holder())
        (repo.td / "linear.log").write_text("")
        repo.wake(2)
        self.assertIsNotNone(repo.the_set(), repo.output)
        self.assertEqual(repo.members(), [2, 3, 4, 5], repo.output)
        self.assertEqual(repo.holder(), 2, "the leader keeps the slot while its set is tested")
        return repo

    def test_the_ready_ones_that_never_asked_join_the_first_to_wake(self):
        """DRE-13521: they are ready, so the first one doesn't go alone ahead of them."""
        repo = self.repo
        for number in range(1, 6):
            repo.push(number)
        repo.push(6, "docs/note.md")
        repo.do("merge_alone", 6)
        repo.wake(1)
        self.assertIsNotNone(repo.the_set(), repo.output)
        self.assertEqual(repo.members(), [1, 2, 3, 4], repo.output)
        self.assertEqual(repo.holder(), 1)
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.merged(1, 2, 3, 4, 5), [1, 2, 3, 4], repo.output)
        self.every_move_was_tested()

    def every_move_was_tested(self):
        for move in self.repo.github.now["moves"]:
            self.assertTrue(move["green"], move)

    def test_four_go_green_and_main_lands_on_the_tested_commit(self):
        repo = self.four_waiting()
        tested, number = repo.github.head(repo.the_set()), repo.the_set()
        wakes = len(repo.github.now["wakes"])
        slots = len(repo.github.now["tags"])
        repo.test_and_wake(number)
        self.assertEqual(repo.merged(2, 3, 4, 5), [2, 3, 4, 5], repo.output)
        self.assertEqual(repo.github.main, tested, "exactly the commit its checks ran on")
        self.every_move_was_tested()
        # Finished once each.
        self.assertEqual(sorted(repo.told_merged()), ["DRE-2", "DRE-3", "DRE-4", "DRE-5"])
        # The slot given back once, and the sweep woken once.
        self.assertIsNone(repo.holder(), repo.output)
        self.assertEqual(len(repo.github.now["tags"]) - slots, 1)
        self.assertEqual(len(repo.github.now["wakes"]) - wakes, 1)
        # Nothing of the set's is left, and each member's own branch is gone.
        self.assertIsNone(repo.the_set())
        self.assertEqual(set(repo.github.now["branches"]), {"main", "agent/DRE-6-x"})

    def test_one_breaks_the_set_and_the_rest_still_land(self):
        repo = self.four_waiting()
        repo.do("break_push", 5)
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.merged(2, 3, 4, 5), [], repo.output)
        self.assertEqual(repo.members(), [2, 3], "the first half again")
        for number in (4, 5):
            self.assertEqual(len(repo.notes(number, merge_set_run.ALONE)), 1, repo.output)
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.merged(2, 3, 4, 5), [2, 3], repo.output)
        repo.wake(4)
        self.assertIsNone(repo.the_set(), "#4 goes alone at this commit")
        repo.pass_alone(4)
        self.assertEqual(repo.merged(4, 5), [4], repo.output)
        repo.wake(5)
        self.assertIsNone(repo.the_set())
        repo.pass_alone(5)
        self.assertEqual(repo.merged(5), [], repo.output)
        self.assertEqual(sorted(repo.told_merged()), ["DRE-2", "DRE-3", "DRE-4"])
        self.assertIsNone(repo.holder(), "a red one doesn't keep the slot")
        self.every_move_was_tested()

    def nothing_lands_and_the_next_set_leaves_it_out(self, repo, number):
        before = repo.github.main
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.github.main, before, repo.output)
        self.assertEqual(repo.merged(2, 3, 4, 5), [], repo.output)
        # The leader was sent back, and leads a new set without it.
        rest = [n for n in (2, 3, 4, 5) if n != number]
        self.assertIsNotNone(repo.the_set(), repo.output)
        self.assertEqual(repo.members(), rest, repo.output)
        self.assertEqual(repo.holder(), 2)
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.merged(2, 3, 4, 5), rest, repo.output)
        self.every_move_was_tested()

    def test_a_member_gets_a_new_commit_while_the_set_is_tested(self):
        repo = self.four_waiting()
        repo.do("push", 4)
        self.nothing_lands_and_the_next_set_leaves_it_out(repo, 4)

    def test_a_reviewer_rejects_a_member_while_the_set_is_tested(self):
        repo = self.four_waiting()
        repo.do("say", 4, reject(repo.github.head(4)))
        self.nothing_lands_and_the_next_set_leaves_it_out(repo, 4)

    def test_a_members_review_is_gone_when_the_set_lands(self):
        """Its review check is gone with it, and the set never had one to compare. Only the
        gate's own read of the member's review stops this."""
        repo = self.four_waiting()
        world = repo.github
        said = world.pull(4)["comments"]
        said[:] = [c for c in said if not c["body"].startswith("🔎 QA Critic")]
        world.save()
        self.nothing_lands_and_the_next_set_leaves_it_out(repo, 4)

    def test_a_members_verification_fails_while_the_set_is_tested(self):
        """The Verifier's job is green when its verdict is FAIL, so only the gate's own read of
        the verdict stops this."""
        repo = self.four_waiting()
        repo.do("say", 4, fail_verification(repo.github.head(4)))
        self.nothing_lands_and_the_next_set_leaves_it_out(repo, 4)

    def test_a_members_own_checks_go_red_while_the_set_is_tested(self):
        repo = self.four_waiting()
        world = repo.github
        world.now["runs"][world.head(4)].append("failure")
        world.save()
        self.nothing_lands_and_the_next_set_leaves_it_out(repo, 4)
        self.assertEqual(len(repo.notes(4, merge_set_run.ALONE)), 1, repo.output)

    def test_a_run_lost_just_after_the_move_is_finished_by_the_next(self):
        repo = self.four_waiting()
        number, tested = repo.the_set(), repo.github.head(repo.the_set())
        repo.do("test", tested)
        world = repo.github
        world.now["stops_the_run"] = True
        world.save()
        repo.wake(number, stops=True)
        self.assertEqual(repo.github.main, tested, repo.output)
        self.assertEqual(repo.told_merged(), [])
        for _ in range(2):  # and once more, which finds nothing to do
            repo.wake(number)
            self.assertEqual(sorted(repo.told_merged()), ["DRE-2", "DRE-3", "DRE-4", "DRE-5"],
                             repo.output)
        self.assertIsNone(repo.holder(), repo.output)
        self.assertEqual(set(repo.github.now["branches"]), {"main", "agent/DRE-6-x"})

    def test_main_moves_while_the_set_is_tested(self):
        repo = self.four_waiting()
        repo.push(50, "docs/other.md")
        repo.do("refresh", 50)
        repo.do("test", repo.github.head(50))
        repo.do("merge_alone", 50)
        before = repo.github.main
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.github.main, before, repo.output)
        self.assertEqual(repo.members(), [2, 3, 4, 5], "made again on the new main")
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.merged(2, 3, 4, 5), [2, 3, 4, 5], repo.output)
        self.every_move_was_tested()

    def test_a_main_that_takes_pull_requests_only_lands_the_sets_own(self):
        """DRE-13521: at the tested commit, with one merge above the members' own."""
        repo = self.four_waiting()
        world = repo.github
        world.now["locked"] = True
        world.save()
        number, before = repo.the_set(), repo.github.main
        tip = repo.github.head(number)
        repo.test_and_wake(number)
        world = repo.github
        self.assertEqual(world.now["commits"][world.main]["parents"], [before, tip], repo.output)
        self.assertEqual(repo.merged(number, 2, 3, 4, 5), [number, 2, 3, 4, 5])
        self.assertEqual(sorted(repo.told_merged()), ["DRE-2", "DRE-3", "DRE-4", "DRE-5"])
        self.assertIsNone(repo.the_set())
        self.assertIsNone(repo.holder(), repo.output)
        self.every_move_was_tested()

    def test_a_run_lost_just_after_the_sets_own_merge_is_finished_by_the_next(self):
        repo = self.four_waiting()
        world = repo.github
        world.now.update(locked=True, stops_the_run=True)
        world.save()
        number = repo.the_set()
        repo.do("test", repo.github.head(number))
        repo.wake(number, stops=True)
        self.assertEqual(repo.merged(number, 2, 3, 4, 5), [number, 2, 3, 4, 5], repo.output)
        self.assertEqual(repo.told_merged(), [], "nobody was told yet")
        repo.wake(number)
        self.assertEqual(sorted(repo.told_merged()), ["DRE-2", "DRE-3", "DRE-4", "DRE-5"],
                         repo.output)
        self.assertIsNone(repo.holder(), repo.output)

    def test_github_refuses_to_move_main(self):
        """The leader then goes alone, so the same set is not tested again and again."""
        repo = self.four_waiting()
        world = repo.github
        world.now["refuses_moves"] = True
        world.save()
        before = repo.github.main
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.github.main, before, repo.output)
        self.assertEqual(repo.merged(2, 3, 4, 5), [])
        self.assertIsNone(repo.the_set(), repo.output)
        self.assertEqual(len(repo.notes(2, merge_set_run.ALONE)), 1, repo.output)
        self.assertEqual(repo.holder(), 2)
        repo.pass_alone(2)
        self.assertEqual(repo.merged(2), [2], repo.output)
        self.every_move_was_tested()


if __name__ == "__main__":
    unittest.main()
