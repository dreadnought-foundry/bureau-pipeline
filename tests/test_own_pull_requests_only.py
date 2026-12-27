"""The shared pull request lookup and its callers.

`card_pr.whose` is the one reading of `isCrossRepository`: ours on exactly
false. A blank, or a read that failed, is not an answer.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("REPO", "o/r")

import card_pr  # noqa: E402
import dedupe_dispatch  # noqa: E402
import reconcile  # noqa: E402

REVIEW = yaml.safe_load((ROOT / ".github/workflows/qa-review.yml").read_text())["jobs"]["review"]

GH = r"""#!/bin/sh
case "$*" in
  "pr view"*) echo x >> "$GH_READS"
    if [ "$(wc -l < "$GH_READS")" -le "${GH_FAILS:-0}" ] || [ ! -s "$GH_PR" ]; then
      echo "HTTP 502: made up" >&2; exit 1
    fi; cat "$GH_PR" ;;
  "pr comment"*) echo "$*" >> "$GH_WROTE" ;;
  *"/comments"*) printf '[[]]\n' ;;
  *"/pulls"*|*"/commits?"*) printf '[]\n' ;;
  *) printf '{}\n' ;;
esac
"""

#: What is not "ours": said so, blank, a word, and not said at all.
NOT_OURS = ({"isCrossRepository": True}, {"isCrossRepository": None},
            {"isCrossRepository": "false"}, {})
OURS = {"isCrossRepository": False}


def record(branch, said):
    return {"state": "OPEN", "headRefName": branch, "headRefOid": "d" * 40,
            "mergeStateStatus": "BLOCKED", "baseRefName": "main", "baseRefOid": "b" * 40,
            "isDraft": False, "files": [], "body": "", "changedFiles": 1,
            "additions": 1, "deletions": 0, **said}


def run(command, pull, env):
    """The step's outputs, what it printed, and whether it wrote anything."""
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "bin").mkdir()
        (td / "bin" / "gh").write_text(GH)
        (td / "bin" / "gh").chmod(0o755)
        (td / ".bureau-pipeline").symlink_to(ROOT)
        (td / "pr.json").write_text(json.dumps(pull) if pull is not None else "")
        (td / "out").write_text("")
        proc = subprocess.run(command, cwd=td, capture_output=True, text=True, timeout=120, env={
            **os.environ, "PATH": f"{td}/bin:{os.environ['PATH']}", "HOME": raw,
            "GH_PR": f"{td}/pr.json", "GH_WROTE": f"{td}/wrote",
            "GH_READS": f"{td}/reads", "READ_RETRY_SECONDS": "0", "GITHUB_OUTPUT": f"{td}/out",
            "RUNNER_TEMP": raw, "GH_TOKEN": "t", "GITHUB_ACTIONS": "true", **env})
        out = dict(line.split("=", 1) for line in (td / "out").read_text().splitlines()
                   if "=" in line)
        return proc, out, (td / "wrote").exists()


def fix(pull):
    return run(["bash", str(ROOT / "scripts/resolve_fix_pr.sh")], pull, {
        "WRITER_TOKEN": "w", "WORKER_LOGIN": "agent-bureau-bot[bot]",
        "EVENT_NAME": "workflow_dispatch", "TRIGGERING_ACTOR": "agent-bureau-bot[bot]",
        "PR_NUMBER": "7", "REPO": "o/r"})


def review(pull, fails=0):
    step = next(s for s in REVIEW["steps"] if s.get("id") == "decide")
    shell = step["run"].replace("${{ github.repository }}", "o/r")
    assert "${{" not in shell
    return run(["bash", "-e", "-c", shell], pull, {
        "PIPELINE_DIR": str(ROOT), "PR": "7", "EVENT": "workflow_dispatch", "HEAD_REF": "",
        "GH_FAILS": str(fails), "QA_LOGIN": "agent-bureau-qa-bot[bot]", "GITHUB_REPOSITORY": "o/r",
        "PR_RECORD_FIELDS": REVIEW["env"]["PR_RECORD_FIELDS"]})


class CardsOwnPullRequestTest(unittest.TestCase):
    """A card's pull request is one of our own. A listing that does not say is
    unreadable, never "none": a card must not be built twice on a blank."""

    CARD = "DRE-1"

    @staticmethod
    def pull(number, **said):
        return {"number": number, "headRefName": "agent/DRE-1-x", "state": "OPEN", **said}

    def finders(self, *pulls):
        """Each of the two finders, over one listing, and the fields it asked."""
        asked = []

        def listing(*args):
            asked.append(args[args.index("--json") + 1].split(","))
            return json.dumps(pulls)
        yield "card_pr", lambda: card_pr.find(self.CARD, run=lambda args: listing(*args)), asked
        with mock.patch.object(reconcile, "gh_read", listing):
            yield "reconcile", lambda: reconcile.pr_for(self.CARD), asked

    def test_the_newest_of_our_own(self):
        for name, find, asked in self.finders(
                self.pull(5, **OURS), self.pull(6, **OURS),
                self.pull(9, isCrossRepository=True)):
            with self.subTest(name):
                self.assertEqual(find()["number"], 6)
                self.assertTrue(all("isCrossRepository" in f for f in asked))

    def test_none_of_our_own_is_none(self):
        for name, find, _ in self.finders(self.pull(9, isCrossRepository=True)):
            with self.subTest(name):
                self.assertIsNone(find())

    def test_a_full_listing_without_one_of_ours_is_unreadable(self):
        others = [self.pull(100 + n, isCrossRepository=True) for n in range(30)]
        for name, find, _ in self.finders(*others):
            with self.subTest(name):
                with self.assertRaises(
                        (card_pr.PrLookupError, reconcile.ReconcileReadError)) as said_so:
                    find()
                self.assertIn(self.CARD, str(said_so.exception))
        for name, find, _ in self.finders(*others[1:]):
            with self.subTest(name, said="one short of full"):
                self.assertIsNone(find())
        for name, find, _ in self.finders(*others[1:], self.pull(5, **OURS)):
            with self.subTest(name, said="ours is in it"):
                self.assertEqual(find()["number"], 5)

    def test_a_full_listing_of_our_own_other_cards_is_none(self):
        near = [{**self.pull(100 + n, **OURS), "headRefName": f"agent/DRE-1{n}-y"}
                for n in range(30)]
        for name, find, _ in self.finders(*near):
            with self.subTest(name):
                self.assertIsNone(find())

    def test_a_full_branch_listing_without_one_of_ours_is_unreadable(self):
        others = json.dumps([self.pull(100 + n, isCrossRepository=True) for n in range(30)])
        with self.assertRaises(card_pr.PrLookupError):
            card_pr.find(branch="agent/DRE-1-x", run=lambda args: others)

    def test_a_blank_is_unreadable(self):
        for said in ({}, {"isCrossRepository": None}, {"isCrossRepository": "false"}):
            for name, find, _ in self.finders(self.pull(5, **OURS), self.pull(9, **said)):
                with self.subTest(name, said=said):
                    with self.assertRaises(
                            (card_pr.PrLookupError, reconcile.ReconcileReadError)) as said_so:
                        find()
                    self.assertIn("#9", str(said_so.exception))
                    if name == "reconcile":
                        self.assertIn(self.CARD, str(said_so.exception))

    def test_a_blank_on_another_cards_is_nothing_to_this_one(self):
        other = {**self.pull(9), "headRefName": "agent/DRE-12-y"}
        for name, find, _ in self.finders(self.pull(5, **OURS), other):
            with self.subTest(name):
                self.assertEqual(find()["number"], 5)


class AskedForRunTest(unittest.TestCase):
    """A review replay and a verify run somebody asked for read only our own
    pull requests, and say so before the checkout."""

    WHEN = {"qa-review.yml": "inputs.shadow",
            "verify.yml": "inputs.shadow || github.event_name == 'workflow_dispatch'"}

    def steps(self):
        for name, when in self.WHEN.items():
            jobs = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())["jobs"]
            steps = jobs["review" if name.startswith("qa") else "verify"]["steps"]
            at = [i for i, s in enumerate(steps)
                  if s.get("name") == "Read only our own pull requests"]
            self.assertEqual(len(at), 1, name)
            yield name, when, steps, at[0]

    def test_it_runs_before_any_checkout(self):
        for name, when, steps, at in self.steps():
            with self.subTest(name):
                self.assertEqual(steps[at]["if"], when)
                first = next(i for i, s in enumerate(steps)
                             if str(s.get("uses", "")).startswith("actions/checkout"))
                self.assertLess(at, first)
                self.assertNotIn("${{", steps[at]["run"])

    def test_only_our_own_go_on(self):
        for name, _, steps, at in self.steps():
            command = ["bash", "-e", "-c", steps[at]["run"]]
            env = {"PR": "7", "GH_REPO": "o/r"}
            with self.subTest(name):
                proc, _, _ = run(command, record("agent/DRE-1-x", OURS), env)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                for pull in (*(record("agent/DRE-1-x", said) for said in NOT_OURS), None):
                    proc, _, _ = run(command, pull, env)
                    self.assertEqual(proc.returncode, 1, pull)
                    self.assertIn("not our own pull request", proc.stdout)


class FixRunTest(unittest.TestCase):

    def test_our_own_get_through(self):
        for branch in ("agent/DRE-1-a-person-built-it", "agent/dre-2-a-bot-built-it",
                       "repair/red-main-1", "bot/onboard-acme"):
            with self.subTest(branch=branch):
                proc, out, _ = fix(record(branch, OURS))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(out.get("go"), "true", proc.stdout)

    def test_dependabots_answer_is_the_branch_rules_as_before(self):
        proc, out, _ = fix(record("dependabot/pip/x", OURS))
        self.assertEqual(out.get("go"), "false")
        self.assertIn("not an agent branch", proc.stdout)

    def test_anything_else_does_nothing(self):
        for branch in ("agent/DRE-1-x", "agent/DRE-1-proof-record"):
            for said in NOT_OURS:
                with self.subTest(branch=branch, said=said):
                    proc, out, wrote = fix(record(branch, said))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(out, {"go": "false"})
                    self.assertIn("not our own pull request", proc.stdout)
                    self.assertFalse(wrote)

    def test_a_failed_read_does_nothing(self):
        proc, out, wrote = fix(None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotEqual(out.get("go"), "true")
        self.assertFalse(wrote)


class ReviewRunTest(unittest.TestCase):

    def test_our_own_get_through(self):
        for branch in ("agent/DRE-1-a-person-built-it", "agent/dre-2-a-bot-built-it",
                       "repair/red-main-1", "bot/mulch-sync", "dependabot/pip/x"):
            with self.subTest(branch=branch):
                proc, out, _ = review(record(branch, OURS))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(out.get("review"), "true", proc.stdout)

    def test_another_ones_is_skipped_quietly(self):
        proc, out, _ = review(record("agent/DRE-1-x", {"isCrossRepository": True}))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out, {"review": "false"})
        self.assertIn("not our own pull request", proc.stdout)

    def test_no_answer_stops_red_and_shows_the_error(self):
        blanks = [record("agent/DRE-1-x", said) for said in NOT_OURS[1:]]
        for pull in [*blanks, None]:
            with self.subTest(pull=pull and pull.get("isCrossRepository", "not said")):
                proc, out, _ = review(pull)
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertNotIn("review", out)
                self.assertIn("GitHub did not answer, so nothing was reviewed", proc.stdout)
        self.assertIn("HTTP 502: made up", proc.stderr)

    def test_it_is_asked_three_times(self):
        """The draft flag's own read comes first, so three failures leave two tries."""
        for fails, code in ((1, 0), (3, 0), (4, 1)):
            with self.subTest(fails=fails):
                proc, out, _ = review(record("agent/DRE-1-x", OURS), fails)
                self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
                self.assertEqual(out.get("review"), "true" if code == 0 else None)


class WhoseTest(unittest.TestCase):

    def test_one_reading_and_its_command(self):
        cases = [(OURS, "ours"), ({"isCrossRepository": True}, "other"),
                 *((said, "unsaid") for said in NOT_OURS[1:]), (None, "unsaid"), ([], "unsaid")]
        for pull, word in cases:
            with self.subTest(pull=pull):
                self.assertEqual(card_pr.whose(pull), word)
                self.assertEqual(self.command(json.dumps(pull)), word)
        self.assertEqual(self.command(""), "unsaid")

    @staticmethod
    def command(text):
        return subprocess.run([sys.executable, str(ROOT / "scripts/card_pr.py"), "whose"],
                              input=text, capture_output=True, text=True, check=True).stdout.strip()


class BuildGuardTest(unittest.TestCase):
    """Only our own pull request says that a card is already being built."""

    def decide(self, *said):
        pulls = [{"number": n, "headRefName": "agent/DRE-1-x", "state": "OPEN", **s}
                 for n, s in enumerate(said, 5)]
        with mock.patch.object(dedupe_dispatch, "_pr_list", side_effect=[pulls, []]) as listing:
            prs = dedupe_dispatch._card_prs("DRE-1")
        self.reads = listing.call_count
        return dedupe_dispatch.decide("DRE-1", "1", [], lambda _: "", prs).skip

    def test_the_guard(self):
        other = {"isCrossRepository": True}
        self.assertTrue(self.decide(OURS))
        self.assertTrue(self.decide(OURS, other), "the newest of ours is found")
        self.assertFalse(self.decide(other))
        self.assertEqual(self.reads, 2, "another's does not end the search for ours")
        self.assertTrue(self.decide({}), "unsaid still counts: a card is not built twice")
        self.assertIn("isCrossRepository", dedupe_dispatch._PR_FIELDS.split(","))


class ConflictSweepTest(unittest.TestCase):

    def test_only_our_own_get_a_conflict_round(self):
        pulls = [{"number": n, "headRefName": "agent/DRE-1-x", "mergeStateStatus": "DIRTY", **said}
                 for n, said in enumerate((OURS, *NOT_OURS), 5)]
        asked = []

        def listing(*args):
            asked.append(args[args.index("--json") + 1].split(","))
            return json.dumps(pulls)
        with mock.patch.object(reconcile, "_gh_as_reader", listing), \
                mock.patch.object(reconcile, "fix_lane_state", return_value=object()), \
                mock.patch.object(reconcile, "_dispatch_conflict_fix") as sent:
            reconcile.unstick_conflicts()
        self.assertEqual([c.args[0]["number"] for c in sent.call_args_list], [5])
        self.assertIn("isCrossRepository", asked[0])


class GateLookupTest(unittest.TestCase):
    """The gate's lookup by branch name picks our own."""

    def test_it_picks_ours(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/merge-gate.yml").read_text())["jobs"]
        run_block = next(s for s in jobs["resolve"]["steps"] if s.get("id") == "pr")["run"]
        query = run_block.split("--jq '", 1)[1].split("'", 1)[0]
        self.assertIn("--json number,isCrossRepository ", run_block)
        for listed, picked in (([(9, True), (5, False)], "5"), ([(9, True), (8, None)], "null"),
                               ([], "null")):
            rows = [{"number": n, "isCrossRepository": c} for n, c in listed]
            got = subprocess.run(["jq", query], input=json.dumps(rows), capture_output=True,
                                 text=True, check=True).stdout.strip()
            self.assertEqual(got, picked)


if __name__ == "__main__":
    unittest.main()
