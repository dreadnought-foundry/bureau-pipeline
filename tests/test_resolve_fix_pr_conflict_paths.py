"""DRE-10638: a standing conflict stop ends the next fix dispatch before checkout.

DRE-10607's `conflict_paths.py prepare` stops a conflict round when both sides
changed the same drawing, when the declared rebuild fails, or when the repo's
declaration is broken, and the workflow posts a `✋ conflict-stop @<head8> on
<base8> — <cause>:` comment. A stop parks nothing, and the reconcile sweep
dispatches the fix agent for every conflicted agent pull request on every
pass, so without this card a standing stop would cost one full job per sweep.

`scripts/resolve_fix_pr.sh` now asks `conflict_paths.py standing` before the
budget, and only when the thread it already read holds a stop at this head.
The base it asks about is the base branch's tip, read with
`gh api repos/<repo>/git/ref/heads/<base_ref>`, never GitHub's `baseRefOid`,
which is the base as of the pull request's last sync. Its conflict-mode
instruction also gains the rule for a merge the declaration started
(`.bureau-pipeline/conflict-plan.md`).

Every case runs `bash scripts/resolve_fix_pr.sh` by path, through the
pipeline checkout the job takes, against a stub `gh` that records every call.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "resolve_fix_pr.sh"

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import conflict_paths  # noqa: E402
from test_hand_dispatch_no_work import ATTEMPT, WORKER, rest  # noqa: E402

REPO = "dreadnought-foundry/deltasolv"
QA = "agent-bureau-qa-bot[bot]"
#: The pool's other slots: the job's GH_TOKEN is any one of the four, so a
#: stop posted the way every sibling note is posted is authored by one of them.
POOL_BOTS = ("agent-bureau-bot-2[bot]", "agent-bureau-bot-3[bot]",
             "agent-bureau-bot-4[bot]")
PERSON = "a-person"


def sha(prefix: str) -> str:
    return prefix + "0" * (40 - len(prefix))


HEAD = sha("193a7c0d")
NEW_HEAD = sha("194b8e1f")
BASE_AT_STOP = sha("48fafde0")
BASE_MOVED = sha("51c0ffee")
STALE_BASE_OID = sha("66c127b1")

PLAN = ".bureau-pipeline/conflict-plan.md"

#: Today's lockfile sentence, word for word, for a pull request based on main.
LOCKFILE_SENTENCE = (
    "A GENERATED lockfile in conflict (package-lock.json, yarn.lock, "
    "pnpm-lock.yaml, poetry.lock, Cargo.lock) must NEVER be hand-merged — "
    "hand-merging one eats the whole turn budget: take the base branch's copy "
    "(git checkout origin/main -- <lockfile>) and regenerate it from this "
    "branch's manifest with the package manager (e.g. npm install).")

STUB = r'''#!/usr/bin/env python3
"""Stand-in for `gh`: the PR view, the base tip, the stack listing and the
comments, each from a fixture; every call and every write recorded."""
import json, os, sys

args = sys.argv[1:]
open(os.environ["GH_CALLS"], "a").write(json.dumps(args) + "\n")
path = next((a for a in args if a.startswith("repos/")), "")
if args[:2] == ["pr", "view"]:
    print(json.dumps(json.load(open(os.environ["GH_PR_INFO"]))))
elif args[:2] == ["pr", "comment"]:
    body = ""
    if "--body" in args:
        body = args[args.index("--body") + 1]
    elif "--body-file" in args:
        body = open(args[args.index("--body-file") + 1]).read()
    open(os.environ["GH_LOG"], "a").write(json.dumps(body) + "\n")
elif args[:1] == ["api"] and "/git/ref/heads/" in path:
    mode = os.environ.get("GH_TIP_FAIL", "")
    if mode == "throttle":
        sys.stderr.write("HTTP 429: API rate limit exceeded for installation\n")
        sys.exit(1)
    if mode == "missing":
        sys.stderr.write("HTTP 404: Not Found\n")
        sys.exit(1)
    print(os.environ["GH_TIP_BODY"])
elif args[:1] == ["api"] and "/pulls?state=open" in path:
    pass
elif args[:1] == ["api"]:
    comments = json.load(open(os.environ["GH_COMMENTS"]))
    print(json.dumps([comments] if "--slurp" in args else comments))
else:
    sys.stderr.write("unexpected gh call: %r\n" % (args,))
    sys.exit(2)
'''


def tip(sha_: str) -> str:
    """GitHub's `git/ref` answer for a branch whose tip is `sha_`."""
    return json.dumps({"ref": "refs/heads/main", "object": {"sha": sha_, "type": "commit"}})


def stop(cause: str, head: str = HEAD, base: str = BASE_AT_STOP, author: str = WORKER):
    """The workflow's stop comment, first line from DRE-10607's own writer."""
    return rest(author, conflict_paths.stop_line(head, base, cause)
                + "\n\nThe round stopped; nothing was pushed.")


def request_changes():
    return rest(QA, "🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect @"
                + "1" * 40 + "\n\n## For the fixing agent\nfoo.py:1 — fix it.")


def run(thread, *, merge_state="DIRTY", head=HEAD, base_ref="main",
        base_ref_oid=STALE_BASE_OID, tip_sha=BASE_AT_STOP, tip_body=None,
        tip_fail="", branch="agent/DRE-193-designs"):
    """Run the script by path; outputs, posted bodies, gh calls, the no-work
    line, whether the budget ran, and the exit status."""
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "bin").mkdir()
        stub = td / "bin" / "gh"
        stub.write_text(STUB)
        stub.chmod(0o755)
        (td / ".bureau-pipeline").symlink_to(ROOT)
        info = td / "pr-info.json"
        info.write_text(json.dumps({
            "state": "OPEN", "isCrossRepository": False, "headRefName": branch, "headRefOid": head,
            "baseRefName": base_ref, "baseRefOid": base_ref_oid,
            "mergeStateStatus": merge_state, "isDraft": False,
            "files": [], "body": "",
        }))
        comments = td / "comments.json"
        comments.write_text(json.dumps(thread))
        out_file = td / "step-output"
        out_file.write_text("")
        env = dict(
            os.environ,
            PATH=f"{td}/bin:{os.environ['PATH']}",
            GITHUB_OUTPUT=str(out_file), RUNNER_TEMP=str(td),
            GH_PR_INFO=str(info), GH_COMMENTS=str(comments),
            GH_LOG=str(td / "gh-writes.jsonl"), GH_CALLS=str(td / "gh-calls.jsonl"),
            GH_TIP_BODY=tip_body if tip_body is not None else tip(tip_sha),
            GH_TIP_FAIL=tip_fail, BUREAU_GH_READ_BACKOFF="0,0",
            GH_TOKEN="test-reader", WRITER_TOKEN="test-writer",
            WORKER_LOGIN=WORKER, EVENT_NAME="workflow_dispatch",
            TRIGGERING_ACTOR="github-actions",
            PR_NUMBER="193", REPO=REPO,
        )
        proc = subprocess.run(
            ["bash", ".bureau-pipeline/scripts/resolve_fix_pr.sh"],
            cwd=td, env=env, capture_output=True, text=True, timeout=120)
        outputs = dict(
            line.partition("=")[::2]
            for line in out_file.read_text().splitlines() if "=" in line)

        def lines(name):
            p = td / name
            return p.read_text().splitlines() if p.exists() else []

        return {
            "rc": proc.returncode, "stderr": proc.stderr, "stdout": proc.stdout,
            "outputs": outputs, "raw_outputs": out_file.read_text(),
            "posted": [json.loads(x) for x in lines("gh-writes.jsonl")],
            "calls": [json.loads(x) for x in lines("gh-calls.jsonl")],
            "no_work": (td / "fix-no-work.txt").read_text()
            if (td / "fix-no-work.txt").exists() else "",
            "budget_ran": (td / "fix-budget.env").exists(),
        }


def tip_reads(result):
    return [a for call in result["calls"] for a in call if "/git/ref/" in a]


class _Case(unittest.TestCase):
    def ok(self, result):
        self.assertEqual(result["rc"], 0, result["stdout"] + result["stderr"])
        return result

    def assert_stopped(self, result, cause_words):
        self.ok(result)
        out = result["outputs"]
        self.assertEqual(out.get("mode"), "conflict")
        self.assertEqual(out.get("go"), "false")
        self.assertEqual(out.get("no_work"), "true")
        self.assertNotIn("go=true", result["raw_outputs"].splitlines(),
                         "no go=true line is ever written, not even before go=false")
        self.assertEqual(result["posted"], [], "a standing stop posts nothing")
        self.assertFalse(result["budget_ran"], "fix_budget.py decide must not run")
        self.assertNotIn("attempt", out)
        lines = result["no_work"].splitlines()
        self.assertEqual(len(lines), 1, result["no_work"])
        self.assertTrue(lines[0].startswith("NO WORK DONE"), lines[0])
        for words in cause_words:
            self.assertIn(words, lines[0])
        return lines[0]

    def assert_goes(self, result, mode="conflict"):
        self.ok(result)
        self.assertEqual(result["outputs"].get("mode"), mode)
        self.assertEqual(result["outputs"].get("go"), "true", result["stdout"])
        self.assertTrue(result["budget_ran"])
        return result


class AStandingDrawingStopEndsTheDispatchTest(_Case):
    """AC1."""

    def test_the_workers_drawing_stop_at_this_head_ends_it(self):
        line = self.assert_stopped(run([stop("drawings")]), ["drawing"])
        self.assertIn("new commit", line)
        self.assertIn("Operator decision", line)

    def test_whatever_the_base_tip_says(self):
        for tip_sha in (BASE_AT_STOP, BASE_MOVED):
            with self.subTest(tip=tip_sha):
                self.assert_stopped(run([stop("drawings")], tip_sha=tip_sha), ["drawing"])

    def test_an_operator_decision_does_not_release_it(self):
        thread = [stop("drawings"),
                  rest("smeed652", "**Operator decision** — take theirs.")]
        self.assert_stopped(run(thread), ["drawing"])

    def test_a_new_head_goes(self):
        self.assert_goes(run([stop("drawings")], head=NEW_HEAD))

    def test_a_stop_by_any_pool_bot_ends_it(self):
        # The stop is posted on the pool-selected GH_TOKEN, like the draft
        # note and the stacked note, so it is read the DRE-7506 way: by
        # user.type, never by WORKER_LOGIN.
        for author in POOL_BOTS:
            with self.subTest(author=author):
                self.assert_stopped(run([stop("drawings", author=author)]), ["drawing"])

    def test_a_stop_line_a_person_wrote_goes_and_reads_no_tip(self):
        for cause in ("drawings", "rebuild", "declaration"):
            with self.subTest(cause=cause):
                result = self.assert_goes(run([stop(cause, author=PERSON)]))
                self.assertEqual(tip_reads(result), [],
                                 "a person's comment never costs a tip read")


class ARebuildOrDeclarationStopFollowsTheBaseTipTest(_Case):
    """AC2: released by the base branch's tip, never by `baseRefOid`."""

    WORDS = {"rebuild": "rebuild", "declaration": "declaration"}

    def test_it_stands_while_the_tip_is_the_stops_base(self):
        for cause in ("rebuild", "declaration"):
            with self.subTest(cause=cause):
                line = self.assert_stopped(
                    run([stop(cause)], base_ref_oid=STALE_BASE_OID, tip_sha=BASE_AT_STOP),
                    [self.WORDS[cause]])
                self.assertNotIn("drawing", line)

    def test_a_moved_tip_releases_it_whatever_base_ref_oid_says(self):
        for cause in ("rebuild", "declaration"):
            with self.subTest(cause=cause):
                self.assert_goes(run([stop(cause)], base_ref_oid=BASE_AT_STOP,
                                     tip_sha=BASE_MOVED))

    def test_a_new_head_releases_it(self):
        for cause in ("rebuild", "declaration"):
            with self.subTest(cause=cause):
                self.assert_goes(run([stop(cause)], head=NEW_HEAD))


class TheTipReadTest(_Case):
    """AC3: the right read, only when a stop is there, and never a pass on failure."""

    def test_a_stacked_base_is_read_by_its_whole_name(self):
        result = run([stop("rebuild")], base_ref="agent/DRE-1-x")
        self.ok(result)
        self.assertEqual(tip_reads(result), [f"repos/{REPO}/git/ref/heads/agent/DRE-1-x"])

    def test_fix_mode_makes_no_tip_read(self):
        result = self.assert_goes(run([stop("drawings")], merge_state="CLEAN"), mode="fix")
        self.assertEqual(tip_reads(result), [])

    def test_a_thread_with_no_stop_at_this_head_makes_no_tip_read(self):
        for thread in ([], [stop("drawings", head=sha("0ddba11"))]):
            with self.subTest(thread=len(thread)):
                result = self.assert_goes(run(thread))
                self.assertEqual(tip_reads(result), [])

    def test_a_throttled_tip_read_is_retried_then_stops_the_step(self):
        result = run([stop("drawings")], tip_fail="throttle")
        self.assertNotEqual(result["rc"], 0)
        self.assertNotEqual(result["outputs"].get("go"), "true")
        self.assertGreater(len(tip_reads(result)), 1, "the read goes through gh_read_retry.py")

    def test_a_failed_tip_read_stops_the_step(self):
        result = run([stop("rebuild")], tip_fail="missing")
        self.assertNotEqual(result["rc"], 0)
        self.assertNotEqual(result["outputs"].get("go"), "true")

    def test_an_answer_with_no_sha_stops_the_step(self):
        for body in ('{"ref": "refs/heads/main"}', '{"object": {}}', "not json"):
            with self.subTest(body=body):
                result = run([stop("rebuild")], tip_body=body)
                self.assertNotEqual(result["rc"], 0)
                self.assertNotEqual(result["outputs"].get("go"), "true")

    def test_the_script_never_reads_base_ref_oid(self):
        code = [ln for ln in SCRIPT.read_text().splitlines()
                if ln.strip() and not ln.lstrip().startswith("#")]
        self.assertEqual([ln for ln in code if "baseRefOid" in ln], [])


#: What today's `main` (9f20cf5d) writes for these stubs, escalation aside,
#: captured by running it (AC4).
TODAY_FIX = {
    "head_sha": HEAD, "merge_state": "CLEAN", "base_ref": "main", "mode": "fix",
    "number": "193", "branch": "agent/DRE-193-designs", "card": "DRE-193",
    "attempt": "1", "rearmed": "false", "stopped_by": "none",
    "classification": (
        "📊 fix-convergence: no review round has landed here yet, so there is "
        "nothing to measure. Non-converging rounds in a row: 0 of 3 — the loop "
        "stops at 2 when one of them says it is circling, and at 3 when none "
        "of them says either way. Attempts so far: 0 of a 6-attempt ceiling."),
    "fresh_eyes": "false", "nonconverging": "0", "stop": "2", "ceiling": "6",
    "go": "true",
}
TODAY_CONFLICT = dict(TODAY_FIX, merge_state="DIRTY", mode="conflict",
                      classification="", ceiling="5")


class NoStopNoChangeTest(_Case):
    """AC4: with no stop, and in fix mode whatever the thread holds, the
    outputs are today's."""

    def compare(self, result, expected):
        self.ok(result)
        out = dict(result["outputs"])
        out.pop("escalation", None)
        self.assertEqual(out, expected)
        self.assertEqual(result["posted"], [])
        self.assertEqual(tip_reads(result), [])

    def test_conflict_mode_with_no_stop(self):
        self.compare(run([]), TODAY_CONFLICT)

    def test_fix_mode_with_a_stop_in_the_thread(self):
        for cause in ("drawings", "rebuild", "declaration"):
            with self.subTest(cause=cause):
                result = run([stop(cause)], merge_state="CLEAN")
                self.compare(result, TODAY_FIX)
                self.assertEqual(result["outputs"]["escalation"], "")


class TheConflictInstructionTest(_Case):
    """AC5: the rule for a merge the declaration started."""

    @classmethod
    def setUpClass(cls):
        result = run([])
        assert result["rc"] == 0, result["stderr"]
        cls.text = result["outputs"]["escalation"]

    def plan_rule(self):
        start = self.text.find(PLAN)
        self.assertNotEqual(start, -1, f"the instruction never names {PLAN}")
        end = self.text.find("Otherwise merge", start)
        self.assertNotEqual(end, -1, "the merge-it-yourself case follows the plan rule")
        return self.text[self.text.rfind(". ", 0, start) + 2:end]

    def test_the_plan_rule_comes_before_any_merge_command(self):
        plan = self.text.find(PLAN)
        merge = self.text.find("git merge origin/")
        self.assertNotEqual(merge, -1)
        self.assertLess(plan, merge, "an agent reading in order must meet the plan rule first")
        self.assertTrue(self.plan_rule().startswith(f"If {PLAN} exists"),
                        self.plan_rule()[:80])

    def test_it_forbids_aborting_the_merge_the_declaration_started(self):
        rule = self.plan_rule()
        self.assertIn("already in progress", rule)
        self.assertIn("do NOT run git merge --abort", rule)

    def test_it_names_the_plan_and_says_not_to_merge_again(self):
        rule = self.plan_rule()
        self.assertIn("follow that file", rule)
        self.assertIn("do NOT run git merge again", rule)

    def test_it_never_takes_one_whole_side_of_a_file_the_plan_names(self):
        rule = self.plan_rule()
        never = "never resolve a file it names by taking one whole side"
        self.assertIn(never, rule)
        # Every way of taking a side is named inside that one prohibition.
        tail = rule[rule.find(never):]
        clause = tail[:tail.find(")") + 1]
        for way in ("git checkout --ours", "--theirs", "the base's copy"):
            self.assertIn(way, clause)
        self.assertEqual(self.text.count("--ours"), 1)
        self.assertEqual(self.text.count("--theirs"), 1)
        for taking in ("take theirs", "take ours", "keep theirs", "keep ours"):
            self.assertNotIn(taking, self.text.lower())

    def test_it_runs_the_rebuild_before_committing_with_the_long_timeout(self):
        rule = self.plan_rule()
        self.assertIn(
            "python3 .bureau-pipeline/scripts/conflict_paths.py rebuild --base origin/main",
            rule)
        self.assertIn("before committing", rule)
        self.assertIn("timeout", rule)
        self.assertIn("600000", rule)
        self.assertEqual(conflict_paths.AGENT_COMMAND_CEILING_SECONDS * 1000, 600000)

    def test_the_rebuild_limit_sits_below_the_tools_ceiling(self):
        self.assertLess(conflict_paths.REBUILD_LIMIT_SECONDS, 600)
        limit = re.search(r"(\d+)-second limit", self.plan_rule())
        self.assertIsNotNone(limit, "the rule names the rebuild's own limit")
        self.assertEqual(int(limit.group(1)), conflict_paths.REBUILD_LIMIT_SECONDS)

    def test_the_lockfile_sentence_is_todays(self):
        self.assertIn(LOCKFILE_SENTENCE, self.text)

    def test_a_stacked_base_is_named_in_the_rebuild(self):
        result = run([], base_ref="agent/DRE-1-x")
        self.ok(result)
        self.assertIn("conflict_paths.py rebuild --base origin/agent/DRE-1-x",
                      result["outputs"]["escalation"])


class TheRoundAfterAFixPushIsAConflictRoundTest(_Case):
    """AC6: pins today's mode pick, which DRE-10640 relies on."""

    def test_request_changes_then_a_push_marker_is_conflict_mode(self):
        thread = [request_changes(), rest(WORKER, ATTEMPT.format(n=1))]
        self.assert_goes(run(thread))

    def test_an_outstanding_request_changes_is_still_fix_mode(self):
        self.assert_goes(run([request_changes()]), mode="fix")


if __name__ == "__main__":
    unittest.main()
