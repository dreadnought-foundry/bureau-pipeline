"""DRE-10760 — a conflict round does not start on a branch that carries
another open pull request's head.

THE INCIDENT (2026-12-14, DeltaSolv, reported by the Program Manager). PR
#315 was stacked on PR #303, still open. The fix agent's conflict round
merged `main` into #315; `main` did not have #303's screens, and the round
pushed a result that did not compile (`SignOffScreen` half-merged, four
modules missing). Nothing asked, before the round started, whether the
branch was built on another open pull request.

The rules these tests hold:

  1. `stacked_prs.py conflict-check` answers exactly one of `clear`,
     `stacked` (with the parents, ascending) or `unknown` (with a one-line
     detail). It never raises, always exits 0, reads no comment thread, and
     reads the compare record only when another pull request is open.
  2. `resolve_fix_pr.sh` runs it in conflict mode, when the budget says run,
     and only there. `clear` runs the round as today. `stacked` and
     `unknown` write go=false and no_work=true and post one
     `⏸️ Conflict round not started:` line ending with the head's commit.
  3. That line is posted once per head and answer, as the DRE-7506 hold is.
  4. Neither refusal spends a conflict round, holds, or parks the card.
  5. The merge gate's `gather` is unchanged.

Run: python3 -m pytest tests/test_conflict_round_stacked.py -v
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import fix_budget  # noqa: E402
import stacked_prs  # noqa: E402
from test_hand_dispatch_no_work import GH_STUB, WORKER, rest  # noqa: E402

REPO = "DeltaSolv/deltasolv"
HUMAN = "smeed652"
PREFIX = "⏸️ Conflict round not started:"
ROUND = "🔀 Conflict resolution round {n} pushed — CI and critic review re-running."
DECISION = "**Operator decision** — try the round again."


def sha(prefix: str) -> str:
    return (prefix + "0" * 40)[:40]


HEAD = sha("315aaaa1")
NEW_HEAD = sha("315bbbb2")
PARENT_HEAD = sha("303cccc3")
OTHER_HEAD = sha("400dddd4")
BASE_COMMIT = sha("1111eeee")


def compare_record(*shas):
    """A complete three-dot compare record carrying exactly `shas`."""
    return {"total_commits": len(shas),
            "commits": [{"sha": s} for s in shas]}


def listing(*prs):
    """The `--jq` lines `gather_stack`'s listing reads: one object a line."""
    return "".join(json.dumps({"number": n, "head_sha": h}) + "\n"
                   for n, h in prs)


# ── the reader, with `_gh` stood in ─────────────────────────────────────────


class FakeGh:
    """A stand-in for `stacked_prs._gh` that records every call."""

    def __init__(self, open_lines="", compare=None, fail=()):
        self.open_lines = open_lines
        self.compare = compare
        self.fail = fail
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        path = next((a for a in args if a.startswith("repos/")), "")
        for marker in self.fail:
            if marker in path:
                return None, f"HTTP 502 on {marker}"
        if "/pulls?state=open" in path:
            return self.open_lines, None
        if args[:2] == ["api", "graphql"]:
            # The merge gate's listing since DRE-10779 — the same open pull
            # requests, each one commit deep; the conflict round never asks.
            prs = [json.loads(ln) for ln in self.open_lines.splitlines() if ln]
            return json.dumps({"data": {"repository": {
                "pullRequest": {"headRefName": ""},
                "pullRequests": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [{"number": p["number"], "state": "OPEN",
                               "merged": False, "headRefName": "",
                               "headRefOid": p["head_sha"],
                               "updatedAt": "2026-12-20T00:00:00Z",
                               "commits": {"totalCount": 1, "nodes": [
                                   {"commit": {"oid": p["head_sha"]}}]}}
                              for p in prs]}}}}), None
        if "/compare/" in path:
            return json.dumps(self.compare), None
        return None, f"unexpected call {args!r}"


def check(fake, pr=315, base="main", head=HEAD):
    with mock.patch.object(stacked_prs, "_gh", fake):
        return stacked_prs.conflict_check(REPO, pr, base, head)


class ConflictCheckTest(unittest.TestCase):
    """(AC1, AC3, AC7) The three answers, from the reader alone."""

    def test_a_branch_carrying_an_open_parents_head_is_stacked(self):
        fake = FakeGh(listing((303, PARENT_HEAD), (315, HEAD)),
                      compare_record(PARENT_HEAD, HEAD))
        answer = check(fake)
        self.assertEqual(answer["STACK"], "stacked")
        self.assertEqual(answer["STACK_ON"], "303")

    def test_several_parents_are_named_ascending(self):
        fake = FakeGh(listing((410, OTHER_HEAD), (303, PARENT_HEAD), (315, HEAD)),
                      compare_record(OTHER_HEAD, PARENT_HEAD, HEAD))
        self.assertEqual(check(fake)["STACK_ON"], "303,410")

    def test_an_unrelated_open_pull_request_is_clear(self):
        fake = FakeGh(listing((400, OTHER_HEAD), (315, HEAD)),
                      compare_record(HEAD))
        self.assertEqual(check(fake)["STACK"], "clear")

    def test_a_branch_targeting_its_parent_directly_is_clear(self):
        # The parent is the base, so its head is not one of the branch's own
        # compare commits — the properly retargeted stack.
        fake = FakeGh(listing((303, PARENT_HEAD), (315, HEAD)),
                      compare_record(HEAD))
        answer = check(fake, base="agent/DRE-303-screens")
        self.assertEqual(answer["STACK"], "clear")
        compare_paths = [a for c in fake.calls for a in c if "/compare/" in a]
        self.assertEqual(compare_paths,
                         [f"repos/{REPO}/compare/agent/DRE-303-screens...{HEAD}"])

    def test_nothing_else_open_is_clear_without_reading_the_compare(self):
        fake = FakeGh(listing((315, HEAD)), compare=None, fail=("/compare/",))
        self.assertEqual(check(fake)["STACK"], "clear")
        self.assertFalse([c for c in fake.calls
                          if any("/compare/" in a for a in c)])

    def test_an_empty_listing_is_clear(self):
        fake = FakeGh("", fail=("/compare/",))
        self.assertEqual(check(fake)["STACK"], "clear")

    def test_a_failed_listing_is_unknown(self):
        answer = check(FakeGh(fail=("/pulls",)))
        self.assertEqual(answer["STACK"], "unknown")
        self.assertIn("listing", answer["STACK_DETAIL"])

    def test_an_unparseable_listing_is_unknown(self):
        self.assertEqual(check(FakeGh("not json\n"))["STACK"], "unknown")

    def test_a_shapeless_listing_is_unknown(self):
        lines = json.dumps({"number": None, "head_sha": None}) + "\n"
        self.assertEqual(check(FakeGh(lines))["STACK"], "unknown")

    def test_a_truncated_compare_while_another_is_open_is_unknown(self):
        truncated = {"total_commits": 300,
                     "commits": [{"sha": PARENT_HEAD}, {"sha": HEAD}]}
        fake = FakeGh(listing((303, PARENT_HEAD), (315, HEAD)), truncated)
        answer = check(fake)
        self.assertEqual(answer["STACK"], "unknown")
        self.assertTrue(answer["STACK_DETAIL"])

    def test_a_blipped_or_failed_compare_is_unknown(self):
        for fake in (FakeGh(listing((303, PARENT_HEAD)), {}),
                     FakeGh(listing((303, PARENT_HEAD)), fail=("/compare/",))):
            with self.subTest(calls=fake.fail):
                self.assertEqual(check(fake)["STACK"], "unknown")

    def test_a_crash_in_the_reader_is_unknown(self):
        def boom(args):
            raise RuntimeError("the reader fell over")

        answer = check(boom)
        self.assertEqual(answer["STACK"], "unknown")
        self.assertIn("RuntimeError", answer["STACK_DETAIL"])

    def test_no_comment_thread_is_read(self):
        fake = FakeGh(listing((303, PARENT_HEAD), (315, HEAD)),
                      compare_record(PARENT_HEAD, HEAD))
        check(fake)
        self.assertFalse([c for c in fake.calls
                          if any("/comments" in a for a in c)])


class ConflictCheckCliTest(unittest.TestCase):
    """(AC1) The CLI writes the answer as sourceable `STACK` lines, always
    exits 0, and keeps its detail to one shell-safe line."""

    def run_cli(self, fake, head=HEAD):
        with tempfile.TemporaryDirectory() as td:
            env_out = os.path.join(td, "stack.env")
            with mock.patch.object(stacked_prs, "_gh", fake):
                code = stacked_prs.main([
                    "conflict-check", "--repo", REPO, "--pr", "315",
                    "--base-ref", "main", "--head-sha", head,
                    "--env-out", env_out])
            text = open(env_out, encoding="utf-8").read()
            sourced = subprocess.run(
                ["bash", "-c", f'. "{env_out}"; printf "%s|%s|%s" '
                 '"$STACK" "$STACK_ON" "$STACK_DETAIL"'],
                capture_output=True, text=True, check=True).stdout
        return code, text, sourced.split("|")

    def test_stacked_on_disk(self):
        code, text, (stack, on, _) = self.run_cli(
            FakeGh(listing((303, PARENT_HEAD), (315, HEAD)),
                   compare_record(PARENT_HEAD, HEAD)))
        self.assertEqual(code, 0)
        self.assertEqual((stack, on), ("stacked", "303"))
        self.assertTrue(all(line.startswith("STACK") for line in text.splitlines()))

    def test_unknown_on_disk_is_one_safe_line(self):
        def hostile(args):
            return None, 'boom `id` $(whoami) "quoted"\nsecond line'

        code, text, (stack, _, detail) = self.run_cli(hostile)
        self.assertEqual(code, 0)
        self.assertEqual(stack, "unknown")
        self.assertNotIn("\n", detail)
        for ch in ("`", "$", '"', "\\"):
            self.assertNotIn(ch, detail)

    def test_a_crash_still_exits_zero(self):
        def boom(args):
            raise ValueError("nope")

        code, _, (stack, _, _) = self.run_cli(boom)
        self.assertEqual((code, stack), (0, "unknown"))


class MergeGateGatherUnchangedTest(unittest.TestCase):
    """(AC7) The merge gate's call keeps reading the stacked threads."""

    def test_gather_still_reads_stacked_threads_by_default(self):
        fake = FakeGh(listing((303, PARENT_HEAD), (315, HEAD)))
        threads = []

        def gh(args):
            if any("/comments" in a for a in args):
                threads.append(args)
                return json.dumps([[]]), None
            return fake(args)

        with mock.patch.object(stacked_prs, "_gh", gh):
            record = stacked_prs.gather_stack(
                REPO, 315, compare_record(PARENT_HEAD, HEAD))
        self.assertEqual(list(record["comments"]), ["303"])
        self.assertEqual(len(threads), 1)

    def test_thread_reads_can_be_turned_off(self):
        fake = FakeGh(listing((303, PARENT_HEAD), (315, HEAD)))
        with mock.patch.object(stacked_prs, "_gh", fake):
            record = stacked_prs.gather_stack(
                REPO, 315, compare_record(PARENT_HEAD, HEAD), read_threads=False)
        self.assertEqual(record["comments"], {})
        self.assertFalse([c for c in fake.calls
                          if any("/comments" in a for a in c)])


# ── the Resolve step's script, executed for real ───────────────────────────
#
# tests/test_hand_dispatch_no_work.py's `gh` stub, with two more answers in
# front of it: the open pull request listing and the compare record, each
# from a fixture file, and every call logged so a test can say what was NOT
# read.

STUB_HEAD = '''#!/usr/bin/env python3
import json, os, subprocess, sys

args = sys.argv[1:]
open(os.environ["GH_CALLS"], "a").write(json.dumps(args) + "\\n")
_path = next((a for a in args if a.startswith("repos/")), "")
if args[:1] == ["api"] and "/pulls?state=open" in _path:
    if os.environ.get("GH_OPEN_FAIL"):
        sys.stderr.write("HTTP 502: Bad Gateway\\n")
        sys.exit(1)
    prs = json.load(open(os.environ["GH_OPEN_PRS"]))
    expr = args[args.index("--jq") + 1]
    out = subprocess.run(["jq", "-c", expr], input=json.dumps(prs),
                         capture_output=True, text=True)
    sys.stdout.write(out.stdout)
    sys.exit(out.returncode)
if args[:1] == ["api"] and "/compare/" in _path:
    print(json.dumps(json.load(open(os.environ["GH_COMPARE"]))))
    sys.exit(0)
'''

STUB = STUB_HEAD + GH_STUB.split("\n", 1)[1]


def open_pr(number, head):
    return {"number": number, "head": {"sha": head}}


def run_script(td, thread, open_prs, compare, head=HEAD, base="main",
               merge_state="DIRTY", open_fail=False):
    """Run `bash scripts/resolve_fix_pr.sh` (through the pipeline checkout
    the job takes) for PR #315. Returns (outputs, posted bodies, gh calls,
    the no-work line)."""
    os.makedirs(os.path.join(td, "bin"), exist_ok=True)
    stub = os.path.join(td, "bin", "gh")
    with open(stub, "w") as f:
        f.write(STUB)
    os.chmod(stub, 0o755)
    link = os.path.join(td, ".bureau-pipeline")
    if not os.path.exists(link):
        os.symlink(ROOT, link)
    files = {}
    for name, payload in (
        ("pr-info.json", {"state": "OPEN", "isCrossRepository": False,
                          "headRefName": "agent/DRE-315-sign-off",
                          "headRefOid": head, "baseRefName": base,
                          "mergeStateStatus": merge_state, "isDraft": False,
                          "files": [], "body": ""}),
        ("comments.json", thread),
        ("open-prs.json", open_prs),
        ("compare.json", compare),
    ):
        files[name] = os.path.join(td, name)
        with open(files[name], "w") as f:
            json.dump(payload, f)
    out_file = os.path.join(td, "step-output")
    open(out_file, "w").close()
    for name in ("gh-writes.jsonl", "gh-calls.jsonl", "fix-no-work.txt"):
        if os.path.exists(os.path.join(td, name)):
            os.remove(os.path.join(td, name))
    env = dict(
        os.environ,
        PATH=f"{td}/bin:{os.environ['PATH']}",
        GITHUB_OUTPUT=out_file, RUNNER_TEMP=td,
        GH_PR_INFO=files["pr-info.json"], GH_COMMENTS=files["comments.json"],
        GH_OPEN_PRS=files["open-prs.json"], GH_COMPARE=files["compare.json"],
        GH_LOG=os.path.join(td, "gh-writes.jsonl"),
        GH_CALLS=os.path.join(td, "gh-calls.jsonl"),
        GH_TOKEN="test", WRITER_TOKEN="test", WORKER_LOGIN=WORKER,
        EVENT_NAME="workflow_dispatch", TRIGGERING_ACTOR="github-actions",
        PR_NUMBER="315", REPO=REPO,
    )
    env.pop("GH_OPEN_FAIL", None)
    if open_fail:
        env["GH_OPEN_FAIL"] = "1"
    proc = subprocess.run(
        ["bash", ".bureau-pipeline/scripts/resolve_fix_pr.sh"],
        cwd=td, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    outputs = {}
    for line in open(out_file).read().splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            outputs[key] = value

    def lines(name):
        path = os.path.join(td, name)
        return open(path).read().splitlines() if os.path.exists(path) else []

    posted = [json.loads(line) for line in lines("gh-writes.jsonl")]
    calls = [json.loads(line) for line in lines("gh-calls.jsonl")]
    no_work = "\n".join(lines("fix-no-work.txt"))
    return outputs, posted, calls, no_work


def called(calls, fragment):
    return [c for c in calls if any(fragment in a for a in c)]


STACKED = dict(open_prs=[open_pr(303, PARENT_HEAD), open_pr(315, HEAD)],
               compare=compare_record(PARENT_HEAD, HEAD))


class ResolveStackedTest(unittest.TestCase):
    """(AC1, AC2) A stacked branch's conflict round does not start, and
    says so once per head."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def run_it(self, thread, **kw):
        merged = dict(STACKED)
        merged.update(kw)
        return run_script(self.td, thread, **merged)

    def test_the_round_does_not_start(self):
        outputs, posted, _, no_work = self.run_it([])
        self.assertEqual(outputs["mode"], "conflict")
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(outputs["no_work"], "true")
        self.assertNotIn("held", outputs)
        self.assertNotIn("go=true", open(os.path.join(self.td, "step-output")).read())
        self.assertEqual(len(posted), 1)
        body = posted[0]
        self.assertTrue(body.startswith(PREFIX))
        self.assertIn("#303", body)
        self.assertIn("merging main into it", body)
        self.assertTrue(body.rstrip().endswith(f"Held at commit {HEAD}."))
        self.assertNotIn("🔀 Conflict resolution", body)
        self.assertNotIn("pushed — CI and critic review re-running", body)
        self.assertTrue(no_work.startswith("NO WORK DONE:"))
        self.assertIn("#303", no_work)

    def test_the_same_head_and_parent_post_nothing_again(self):
        _, posted, _, _ = self.run_it([])
        thread = [rest(WORKER, posted[0])]
        outputs, again, _, _ = self.run_it(thread)
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(outputs["no_work"], "true")
        self.assertEqual(again, [], "the refusal was repeated at the same head")

    def test_a_note_posted_by_another_pool_bot_still_counts(self):
        _, posted, _, _ = self.run_it([])
        thread = [rest("agent-bureau-bot-3[bot]", posted[0])]
        self.assertEqual(self.run_it(thread)[1], [])

    def test_a_new_head_posts_once_more(self):
        _, posted, _, _ = self.run_it([])
        thread = [rest(WORKER, posted[0])]
        outputs, again, _, _ = self.run_it(
            thread, head=NEW_HEAD,
            compare=compare_record(PARENT_HEAD, HEAD, NEW_HEAD),
            open_prs=[open_pr(303, PARENT_HEAD), open_pr(315, NEW_HEAD)])
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(len(again), 1)
        self.assertTrue(again[0].rstrip().endswith(f"Held at commit {NEW_HEAD}."))

    def test_a_different_set_of_parents_posts_once_more(self):
        _, posted, _, _ = self.run_it([])
        thread = [rest(WORKER, posted[0])]
        _, again, _, _ = self.run_it(
            thread,
            open_prs=[open_pr(303, PARENT_HEAD), open_pr(410, OTHER_HEAD),
                      open_pr(315, HEAD)],
            compare=compare_record(OTHER_HEAD, PARENT_HEAD, HEAD))
        self.assertEqual(len(again), 1)
        self.assertIn("#303, #410", again[0])

    def test_a_human_planted_note_does_not_silence_it(self):
        _, posted, _, _ = self.run_it([])
        self.assertEqual(len(self.run_it([rest(HUMAN, posted[0])])[1]), 1)

    def test_a_newer_operator_decision_posts_once_more(self):
        _, posted, _, _ = self.run_it([])
        thread = [rest(WORKER, posted[0]), rest(HUMAN, DECISION)]
        self.assertEqual(len(self.run_it(thread)[1]), 1)


class ResolveUnknownTest(unittest.TestCase):
    """(AC3) An unread stack is never read as "nothing else is open"."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = self._td.name

    def tearDown(self):
        self._td.cleanup()

    def test_a_failed_listing_refuses_once(self):
        outputs, posted, _, no_work = run_script(
            self.td, [], open_prs=[], compare={}, open_fail=True)
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(outputs["no_work"], "true")
        self.assertNotIn("held", outputs)
        self.assertEqual(len(posted), 1)
        self.assertTrue(posted[0].startswith(PREFIX + " could not read"))
        self.assertIn("next pass reads again", posted[0])
        self.assertTrue(posted[0].rstrip().endswith(f"Held at commit {HEAD}."))
        self.assertTrue(no_work.startswith("NO WORK DONE:"))
        outputs, again, _, _ = run_script(
            self.td, [rest(WORKER, posted[0])], open_prs=[], compare={},
            open_fail=True)
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(again, [])

    def test_a_truncated_compare_while_another_is_open_refuses(self):
        truncated = {"total_commits": 400, "commits": [{"sha": HEAD}]}
        outputs, posted, _, _ = run_script(
            self.td, [], open_prs=[open_pr(303, PARENT_HEAD), open_pr(315, HEAD)],
            compare=truncated)
        self.assertEqual(outputs["go"], "false")
        self.assertEqual(len(posted), 1)
        self.assertTrue(posted[0].startswith(PREFIX + " could not read"))

    def test_a_change_from_stacked_to_unknown_posts_once_more(self):
        _, posted, _, _ = run_script(self.td, [], **STACKED)
        _, again, _, _ = run_script(
            self.td, [rest(WORKER, posted[0])], open_prs=[], compare={},
            open_fail=True)
        self.assertEqual(len(again), 1)
        self.assertIn("could not read", again[0])

    def test_nothing_else_open_runs_without_reading_the_compare(self):
        outputs, posted, calls, _ = run_script(
            self.td, [], open_prs=[open_pr(315, HEAD)], compare={})
        self.assertEqual(outputs["go"], "true")
        self.assertEqual(posted, [])
        self.assertTrue(called(calls, "/pulls?state=open"))
        self.assertFalse(called(calls, "/compare/"))


class ResolveClearTest(unittest.TestCase):
    """(AC5, AC6) A clear branch runs exactly as today; fix mode never asks."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = self._td.name

    def tearDown(self):
        self._td.cleanup()

    #: The instruction opens with the mode; the plan-file rule (DRE-10638)
    #: comes next, then the merge of the pull request's own base.
    OPENING = ("MODE: merge-conflict resolution ONLY. The critic has not "
               "requested changes — do NOT rework the diff. ")

    def escalation(self, base):
        return (
            "merge the pull "
            f"request's own base branch into this branch (git fetch origin && "
            f"git merge origin/{base}), never the default branch unless it is "
            "the base")

    def assert_merges_own_base(self, text, base):
        self.assertTrue(text.startswith(self.OPENING), text[:120])
        self.assertIn(self.escalation(base), text)

    def test_a_branch_carrying_no_other_head_runs(self):
        outputs, posted, calls, _ = run_script(
            self.td, [], open_prs=[open_pr(400, OTHER_HEAD), open_pr(315, HEAD)],
            compare=compare_record(HEAD))
        self.assertEqual(outputs["go"], "true")
        self.assertEqual(posted, [])
        self.assertTrue(called(calls, "/compare/main..."))
        self.assert_merges_own_base(outputs["escalation"], "main")
        self.assertIn('"merge: resolve conflicts with main (round 1)"',
                      outputs["escalation"])

    def test_a_branch_whose_base_is_its_parent_runs(self):
        base = "agent/DRE-303-screens"
        outputs, posted, calls, _ = run_script(
            self.td, [], open_prs=[open_pr(303, PARENT_HEAD), open_pr(315, HEAD)],
            compare=compare_record(HEAD), base=base)
        self.assertEqual(outputs["go"], "true")
        self.assertEqual(posted, [])
        self.assertTrue(called(calls, f"/compare/{base}..."))
        self.assert_merges_own_base(outputs["escalation"], base)

    def test_fix_mode_never_calls_the_check(self):
        outputs, _, calls, _ = run_script(
            self.td, [], merge_state="CLEAN", **STACKED)
        self.assertEqual(outputs["mode"], "fix")
        self.assertEqual(outputs["go"], "true")
        self.assertFalse(called(calls, "/pulls?state=open"))
        self.assertFalse(called(calls, "/compare/"))

    def test_the_script_names_the_check_only_under_conflict_run(self):
        src = open(os.path.join(ROOT, "scripts", "resolve_fix_pr.sh"),
                   encoding="utf-8").read()
        self.assertEqual(src.count("stacked_prs.py conflict-check"), 1)


class BudgetUntouchedTest(unittest.TestCase):
    """(AC4) Neither refusal is counted."""

    def notes(self):
        with tempfile.TemporaryDirectory() as td:
            _, stacked, _, _ = run_script(td, [], **STACKED)
        with tempfile.TemporaryDirectory() as td:
            _, unknown, _, _ = run_script(td, [], open_prs=[], compare={},
                                          open_fail=True)
        return stacked + unknown

    def test_refusals_spend_no_conflict_round(self):
        notes = self.notes()
        self.assertEqual(len(notes), 2)
        thread = [rest(WORKER, ROUND.format(n=n)) for n in (1, 2, 3)]
        thread += [rest(WORKER, note) for note in notes * 3]
        outcome = fix_budget.decide(thread, WORKER, mode="conflict",
                                    hand_dispatch=False, pr=315)
        self.assertEqual(outcome.action, "run")
        self.assertEqual(outcome.attempt, 4)

    def test_refusals_spend_no_fix_attempt(self):
        thread = [rest(WORKER, note) for note in self.notes()]
        outcome = fix_budget.decide(thread, WORKER, mode="fix",
                                    hand_dispatch=False, pr=315)
        self.assertEqual((outcome.action, outcome.attempt), ("run", 1))

    def test_the_next_round_keeps_its_number(self):
        with tempfile.TemporaryDirectory() as td:
            thread = [rest(WORKER, ROUND.format(n=n)) for n in (1, 2)]
            _, posted, _, _ = run_script(td, thread, **STACKED)
            thread += [rest(WORKER, posted[0])]
            outputs, _, _, _ = run_script(
                td, thread, open_prs=[open_pr(315, HEAD)], compare={})
        self.assertEqual(outputs["go"], "true")
        self.assertEqual(outputs["attempt"], "3")


if __name__ == "__main__":
    unittest.main()
