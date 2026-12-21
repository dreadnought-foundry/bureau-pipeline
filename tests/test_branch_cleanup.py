"""After a merge, the gate retargets the pull requests based on the merged
branch, then deletes the branch (DRE-10780).

The merge gate merged with `gh pr merge … --delete-branch`, which deletes the
merged branch at once. Deleting a branch through the API does not retarget
the pull requests based on it: GitHub closes them (`base_ref_deleted`), and a
closed pull request cannot be reopened while its base is gone. That is how
DeltaSolv #348 was lost on 2026-12-14: #331 merged at 4:42:56 PM PT and its
branch was deleted two seconds later while it was still #348's base.

The merge now carries no `--delete-branch`. The last step of `merged()` in
scripts/evaluate_and_merge.sh runs scripts/branch_cleanup.py, which lists the
open pull requests based on the merged branch, retargets each onto the merged
pull request's own base, confirms each retarget by reading it back, and
deletes the branch only once every retarget is confirmed. A failed retarget
keeps the branch and is said on the dependent pull request and on its card,
never on the merged one.

Two layers here: the script against an in-process GitHub and Linear (every
case the card names), and the gate script by path against the stub `gh` of
tests/test_merge_gate_one_read.py, extended with the cleanup's calls.

Run: python3 -m pytest tests/test_branch_cleanup.py -v
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import branch_cleanup  # noqa: E402
import merge_gate  # noqa: E402
import reconcile  # noqa: E402
import test_merge_gate_one_read as one_read  # noqa: E402

SCRIPT = ROOT / "scripts" / "evaluate_and_merge.sh"
REPO = "dreadnought-foundry/example"
QA = "agent-bureau-qa-bot[bot]"
MERGED = 331
PARENT = "agent/DRE-10500-parent-work"
BASE = "main"
CHILD = 348
CHILD_HEAD = "agent/DRE-10501-child-work"
CHILD_CARD = "DRE-10501"
REFUSED = "gh: Validation Failed (HTTP 422)\nbase: the base branch is protected"


class World:
    """GitHub and Linear as the script meets them: the gh CLI's argv in,
    (exit code, stdout, stderr) out, and every call recorded."""

    def __init__(self, dependents=(), *, list_failures=0, retarget_error=None,
                 never_moves=(), confirm_fails=False, delete_answer=None,
                 count_fails=False, comment_fails=False):
        # number -> {"head": ref, "base": ref}
        self.prs = {n: {"head": head, "base": PARENT} for n, head in dependents}
        self.list_failures = list_failures
        self.retarget_error = retarget_error
        self.never_moves = set(never_moves)
        self.confirm_fails = confirm_fails
        self.delete_answer = delete_answer
        self.count_fails = count_fails
        self.comment_fails = comment_fails
        self.calls: list[list[str]] = []
        self.pr_comments: dict[int, list[dict]] = {}
        self.card_comments: dict[str, list[str]] = {}
        self.linear_calls: list[list[str]] = []
        self.sleeps: list[float] = []
        self.refs = {PARENT}

    # -- the gh CLI --------------------------------------------------------
    def gh(self, args, stdin=None):
        self.calls.append(list(args))
        method = "GET"
        for flag in ("--method", "-X"):
            if flag in args:
                method = args[args.index(flag) + 1]
        path = next(a for a in args if a.startswith("repos/"))
        if "/pulls?" in path:
            assert method == "GET"
            assert "--paginate" in args and "--slurp" in args, args
            if self.list_failures:
                self.list_failures -= 1
                return 1, "", "gh: Server Error (HTTP 502)"
            base = unquote(re.search(r"[?&]base=([^&]+)", path).group(1))
            assert "state=open" in path
            page = [{"number": n, "head": {"ref": pr["head"]},
                     "base": {"ref": pr["base"]}}
                    for n, pr in sorted(self.prs.items()) if pr["base"] == base]
            return 0, json.dumps([page]), ""
        m = re.fullmatch(rf"repos/{REPO}/pulls/(\d+)", path)
        if m and method == "PATCH":
            n = int(m.group(1))
            if self.retarget_error:
                return 1, "", self.retarget_error
            field = args[args.index("-f") + 1]
            assert field.startswith("base="), args
            if n not in self.never_moves:
                self.prs[n]["base"] = field.split("=", 1)[1]
            return 0, json.dumps({"number": n}), ""
        if m and method == "GET":
            if self.confirm_fails:
                return 1, "", "gh: Server Error (HTTP 502)"
            assert args[args.index("--jq") + 1] == ".base.ref", args
            return 0, self.prs[int(m.group(1))]["base"] + "\n", ""
        m = re.fullmatch(rf"repos/{REPO}/git/refs/heads/(.+)", path)
        if m and method == "DELETE":
            if self.delete_answer:
                return 1, "", self.delete_answer
            self.refs.discard(unquote(m.group(1)))
            return 0, "", ""
        m = re.fullmatch(rf"repos/{REPO}/issues/(\d+)/comments(\?.*)?", path)
        if m:
            n = int(m.group(1))
            rows = self.pr_comments.setdefault(n, [])
            if method == "POST":
                row = {"id": 1000 + sum(map(len, self.pr_comments.values())),
                       "user": {"login": QA}, "body": json.loads(stdin)["body"]}
                rows.append(row)
                return 0, json.dumps(row), ""
            return 0, json.dumps(rows), ""
        m = re.fullmatch(rf"repos/{REPO}/issues/comments/(\d+)", path)
        if m and method == "DELETE":
            for rows in self.pr_comments.values():
                rows[:] = [r for r in rows if r["id"] != int(m.group(1))]
            return 0, "", ""
        raise AssertionError(f"unexpected gh call: {args}")

    # -- linear_ops.py -----------------------------------------------------
    def linear(self, args):
        self.linear_calls.append(list(args))
        if args[0] == "count-comments":
            if self.count_fails:
                return 1, "", "linear: HTTP 503"
            card, needle = args[1], args[2]
            return 0, f"{sum(needle in b for b in self.card_comments.get(card, []))}\n", ""
        if args[0] == "comment":
            if self.comment_fails:
                return 1, "", "linear: HTTP 503"
            self.card_comments.setdefault(args[1], []).append(args[2])
            return 0, "", ""
        raise AssertionError(f"unexpected linear call: {args}")

    # -- what the test reads ------------------------------------------------
    def run(self):
        out = []
        line = branch_cleanup.run(
            repo=REPO, merged_pr=MERGED, branch=PARENT, base=BASE, author=QA,
            gh=self.gh, linear=self.linear, sleep=self.sleeps.append,
            wait_seconds=4, log=out.append)
        self.log = out
        return line

    def of(self, kind):
        """The recorded calls of one kind, in order."""
        return [c for c in self.calls if classify(c) == kind]

    def kinds(self):
        return [classify(c) for c in self.calls]

    def notes_on(self, n):
        return [r["body"] for r in self.pr_comments.get(n, [])]


def classify(args) -> str:
    """One word for a recorded gh call: merge, list, retarget, confirm,
    delete, comment-read, comment-post, or other."""
    if args[:2] == ["pr", "merge"]:
        return "merge"
    method = "GET"
    for flag in ("--method", "-X"):
        if flag in args:
            method = args[args.index(flag) + 1]
    path = next((a for a in args if a.startswith("repos/")), "")
    if re.search(r"/pulls\?.*\bbase=", path) and "state=open" in path:
        return "list"
    if re.search(r"/pulls/\d+$", path):
        if method == "PATCH":
            return "retarget"
        if "--jq" in args and args[args.index("--jq") + 1] == ".base.ref":
            return "confirm"
    if "/git/refs/heads/" in path and method == "DELETE":
        return "delete"
    if "/comments" in path:
        return "comment-post" if method == "POST" else "comment-read"
    return "other"


def is_subsequence(wanted, seen) -> bool:
    it = iter(seen)
    return all(any(w == s for s in it) for w in wanted)


KEPT_LINE = (f"Merge gate: kept {PARENT} — #{CHILD} could not be retargeted "
             f"to {BASE}: ")
CARD_MARKER = f"⛓️ retarget-failed: #{CHILD} {PARENT}"


# --------------------------------------------------------------------------
# 1. The order: retarget, confirm, then delete
# --------------------------------------------------------------------------
class ADependentIsRetargetedBeforeTheDeleteTest(unittest.TestCase):
    def setUp(self):
        self.world = World([(CHILD, CHILD_HEAD)])
        self.line = self.world.run()

    def test_the_calls_are_list_retarget_confirm_delete(self):
        self.assertTrue(is_subsequence(["list", "retarget", "confirm", "delete"],
                                       self.world.kinds()), self.world.calls)

    def test_the_retarget_names_the_merged_pull_requests_base(self):
        patch_call = self.world.of("retarget")[0]
        self.assertIn(f"repos/{REPO}/pulls/{CHILD}", patch_call)
        self.assertIn(f"base={BASE}", patch_call)

    def test_the_child_ends_on_the_base_and_the_branch_is_gone(self):
        self.assertEqual(self.world.prs[CHILD]["base"], BASE)
        self.assertNotIn(PARENT, self.world.refs)

    def test_the_delete_names_the_merged_branch(self):
        delete = self.world.of("delete")[0]
        path = next(a for a in delete if a.startswith("repos/"))
        self.assertEqual(unquote(path), f"repos/{REPO}/git/refs/heads/{PARENT}")

    def test_nothing_is_posted_anywhere(self):
        self.assertEqual(self.world.pr_comments, {})
        self.assertEqual(self.world.card_comments, {})

    def test_one_log_line_names_the_branch_the_count_and_what_it_did(self):
        self.assertEqual(len(self.world.log), 1, self.world.log)
        line = self.world.log[0]
        self.assertNotIn("\n", line)
        self.assertIn(PARENT, line)
        self.assertRegex(line, r"\b1 open pull request\b")
        self.assertIn(f"#{CHILD}", line)
        self.assertIn("deleted", line)

    def test_the_listing_reads_every_page(self):
        listing = self.world.of("list")[0]
        self.assertIn("--paginate", listing)
        self.assertIn("--slurp", listing)


class EveryDependentIsRetargetedTest(unittest.TestCase):
    def test_two_dependents_both_confirmed_before_the_delete(self):
        world = World([(CHILD, CHILD_HEAD), (CHILD + 1, "agent/DRE-10502-other")])
        world.run()
        kinds = world.kinds()
        self.assertEqual(kinds.count("retarget"), 2, world.calls)
        last_confirm = max(i for i, k in enumerate(kinds) if k == "confirm")
        self.assertLess(last_confirm, kinds.index("delete"), world.calls)
        self.assertEqual({pr["base"] for pr in world.prs.values()}, {BASE})


class AConfirmationWaitsAndRereadsTest(unittest.TestCase):
    """GitHub may answer the PATCH before a read shows it: the confirmation
    reads again, a few seconds apart, at most three times."""

    def test_a_base_that_shows_on_the_second_read_is_confirmed(self):
        world = World([(CHILD, CHILD_HEAD)])
        real = world.gh
        shown = {"reads": 0}

        def lagging(args, stdin=None):
            if classify(args) == "confirm":
                shown["reads"] += 1
                if shown["reads"] == 1:
                    world.calls.append(list(args))
                    return 0, PARENT + "\n", ""
            return real(args, stdin)

        world.gh = lagging
        world.run()
        self.assertEqual(shown["reads"], 2)
        self.assertEqual(world.sleeps, [4])
        self.assertEqual(len(world.of("delete")), 1, world.calls)


# --------------------------------------------------------------------------
# 2. A failed retarget keeps the branch and says so where it can be acted on
# --------------------------------------------------------------------------
class ARefusedRetargetTest(unittest.TestCase):
    def setUp(self):
        self.world = World([(CHILD, CHILD_HEAD)], retarget_error=REFUSED)
        self.world.run()

    def test_no_delete_is_made(self):
        self.assertEqual(self.world.of("delete"), [], self.world.calls)
        self.assertIn(PARENT, self.world.refs)

    def test_exactly_one_line_on_the_dependent(self):
        notes = self.world.notes_on(CHILD)
        self.assertEqual(len(notes), 1, notes)
        self.assertTrue(notes[0].startswith(KEPT_LINE), notes[0])
        # GitHub's answer, on the one line.
        self.assertIn("Validation Failed (HTTP 422)", notes[0])
        self.assertIn("the base branch is protected", notes[0])
        self.assertNotIn("\n", notes[0].strip())

    def test_the_line_is_not_the_gates_hold_note(self):
        note = self.world.notes_on(CHILD)[0]
        self.assertFalse(merge_gate.opens_with_marker(
            note, reconcile.GATE_HOLD_NOTE_MARKER))

    def test_nothing_on_the_merged_pull_request(self):
        self.assertEqual(self.world.notes_on(MERGED), [])
        self.assertEqual(set(self.world.pr_comments), {CHILD})

    def test_exactly_one_comment_on_the_dependents_card(self):
        comments = self.world.card_comments.get(CHILD_CARD, [])
        self.assertEqual(len(comments), 1, self.world.card_comments)
        self.assertEqual(set(self.world.card_comments), {CHILD_CARD})
        body = comments[0]
        self.assertTrue(body.startswith(CARD_MARKER), body)
        # Quotes GitHub's answer and names the base to change it to.
        self.assertIn("the base branch is protected", body)
        self.assertIn(f"#{CHILD}", body)
        self.assertRegex(body, rf"change #{CHILD}'s base to `?{BASE}`?")
        self.assertIn(PARENT, body)

    def test_the_card_comment_carries_no_verdict_marker(self):
        for marker in merge_gate.VERDICT_MARKERS:
            self.assertNotIn(marker, self.world.card_comments[CHILD_CARD][0])
            self.assertNotIn(marker, self.world.notes_on(CHILD)[0])

    def test_the_count_is_read_before_the_comment(self):
        kinds = [c[0] for c in self.world.linear_calls]
        self.assertEqual(kinds, ["count-comments", "comment"])
        self.assertEqual(self.world.linear_calls[0][1:], [CHILD_CARD, CARD_MARKER])

    def test_the_log_line_says_the_branch_was_kept(self):
        self.assertEqual(len(self.world.log), 1, self.world.log)
        self.assertIn("kept", self.world.log[0])
        self.assertIn(CHILD_CARD, self.world.log[0])

    def test_a_second_run_posts_neither_again(self):
        self.world.run()
        self.assertEqual(len(self.world.notes_on(CHILD)), 1)
        self.assertEqual(len(self.world.card_comments[CHILD_CARD]), 1)
        self.assertEqual(self.world.of("delete"), [])


class GitHubsAnswerIsScrubbedAndCutTest(unittest.TestCase):
    """GitHub's answer is vendor text the gate re-publishes, so it reaches
    the note and the card with every verdict marker taken out, and cut to
    ANSWER_LIMIT characters with a `…` tail (standards/untrusted-content.md)."""

    def run_with(self, answer):
        world = World([(CHILD, CHILD_HEAD)], retarget_error=answer)
        world.run()
        return world.notes_on(CHILD)[0], world.card_comments[CHILD_CARD][0]

    def test_no_verdict_marker_in_the_answer_reaches_either_post(self):
        # Every marker, in its own case and lowered, plus one split by
        # another so a single pass would reassemble it.
        said = " ".join(
            f"{m} {m.lower()}" for m in merge_gate.VERDICT_MARKERS)
        verdict = merge_gate.VERDICT_MARKERS[0]
        split = verdict[:3] + verdict + verdict[3:]
        answer = f"gh: Validation Failed (HTTP 422)\nbase: {said} {split} APPROVE"
        note, comment = self.run_with(answer)
        for marker in merge_gate.VERDICT_MARKERS:
            with self.subTest(marker=marker):
                self.assertNotIn(marker.lower(), note.lower())
                self.assertNotIn(marker.lower(), comment.lower())
        # The scrub takes out the markers, not GitHub's answer.
        self.assertIn("Validation Failed (HTTP 422)", note)
        self.assertIn("Validation Failed (HTTP 422)", comment)

    def test_a_long_answer_is_cut_with_an_ellipsis(self):
        answer = "gh: Validation Failed (HTTP 422)\nbase: " + "x" * 600
        note, comment = self.run_with(answer)
        quoted = note[len(KEPT_LINE):]
        self.assertEqual(len(quoted), branch_cleanup.ANSWER_LIMIT, note)
        self.assertTrue(quoted.endswith("…"), note)
        self.assertNotIn("x" * branch_cleanup.ANSWER_LIMIT, comment)
        self.assertIn(quoted, comment)


class AConfirmationThatNeverShowsTheBaseTest(unittest.TestCase):
    def setUp(self):
        self.world = World([(CHILD, CHILD_HEAD)], never_moves=[CHILD])
        self.world.run()

    def test_three_reads_two_waits_and_no_delete(self):
        self.assertEqual(len(self.world.of("confirm")), 3, self.world.calls)
        self.assertEqual(self.world.sleeps, [4, 4])
        self.assertEqual(self.world.of("delete"), [])

    def test_one_line_and_one_card_comment(self):
        notes = self.world.notes_on(CHILD)
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].startswith(KEPT_LINE), notes)
        self.assertIn(PARENT, notes[0][len(KEPT_LINE):])
        self.assertEqual(len(self.world.card_comments[CHILD_CARD]), 1)
        self.assertTrue(self.world.card_comments[CHILD_CARD][0].startswith(CARD_MARKER))

    def test_a_second_run_posts_neither_again(self):
        self.world.run()
        self.assertEqual(len(self.world.notes_on(CHILD)), 1)
        self.assertEqual(len(self.world.card_comments[CHILD_CARD]), 1)

    def test_unreadable_confirmations_also_keep_the_branch(self):
        world = World([(CHILD, CHILD_HEAD)], confirm_fails=True)
        world.run()
        self.assertEqual(len(world.of("confirm")), 3)
        self.assertEqual(world.of("delete"), [])
        self.assertEqual(len(world.notes_on(CHILD)), 1)


class ADependentWithNoCardTest(unittest.TestCase):
    def test_it_gets_the_pull_request_line_only(self):
        world = World([(CHILD, "agent/no-card-here")], retarget_error=REFUSED)
        world.run()
        self.assertEqual(len(world.notes_on(CHILD)), 1)
        self.assertEqual(world.card_comments, {})
        self.assertEqual(world.linear_calls, [])
        self.assertIn("no card", world.log[0])


class TheCardsCountTest(unittest.TestCase):
    def test_an_unreadable_count_posts_anyway_and_says_why(self):
        world = World([(CHILD, CHILD_HEAD)], retarget_error=REFUSED, count_fails=True)
        world.run()
        self.assertEqual(len(world.card_comments[CHILD_CARD]), 1)
        self.assertIn("count", world.log[0])

    def test_a_refused_card_comment_is_logged_and_the_run_ends_cleanly(self):
        world = World([(CHILD, CHILD_HEAD)], retarget_error=REFUSED, comment_fails=True)
        world.run()
        self.assertEqual(world.card_comments, {})
        self.assertEqual(len(world.notes_on(CHILD)), 1)
        self.assertIn("did not post", world.log[0])


# --------------------------------------------------------------------------
# 3. The listing, the ordinary merge and a branch already gone
# --------------------------------------------------------------------------
class AListingThatFailsThreeTimesTest(unittest.TestCase):
    def setUp(self):
        self.world = World([(CHILD, CHILD_HEAD)], list_failures=3)
        self.world.run()

    def test_three_reads_two_waits(self):
        self.assertEqual(len(self.world.of("list")), 3)
        self.assertEqual(self.world.sleeps, [4, 4])

    def test_no_delete_and_nothing_posted(self):
        self.assertEqual(self.world.of("delete"), [])
        self.assertEqual(self.world.of("retarget"), [])
        self.assertEqual(self.world.pr_comments, {})
        self.assertEqual(self.world.linear_calls, [])

    def test_the_log_line_names_the_failed_read(self):
        self.assertEqual(len(self.world.log), 1)
        self.assertIn("could not be listed", self.world.log[0])
        self.assertIn("HTTP 502", self.world.log[0])
        self.assertIn("kept", self.world.log[0])

    def test_a_listing_that_answers_on_the_third_read_goes_on(self):
        world = World([(CHILD, CHILD_HEAD)], list_failures=2)
        world.run()
        self.assertEqual(len(world.of("list")), 3)
        self.assertEqual(len(world.of("delete")), 1)

    def test_a_listing_that_is_not_pages_of_pull_requests_is_a_failed_read(self):
        world = World()
        world.gh = lambda args, stdin=None: (
            world.calls.append(list(args)) or (0, '{"number": 1}', ""))
        world.run()
        self.assertEqual(len(world.of("list")), 3)
        self.assertEqual(world.of("delete"), [])


class NoDependentTest(unittest.TestCase):
    def test_the_branch_is_deleted_and_nothing_is_retargeted(self):
        world = World()
        world.run()
        self.assertEqual(world.kinds(), ["list", "delete"])
        self.assertNotIn(PARENT, world.refs)
        self.assertEqual(world.sleeps, [])
        self.assertRegex(world.log[0], r"\b0 open pull requests\b")


class ABranchAlreadyGoneTest(unittest.TestCase):
    def test_404_and_422_end_cleanly_with_no_note(self):
        for answer in ("gh: Not Found (HTTP 404)",
                       "gh: Reference does not exist (HTTP 422)"):
            with self.subTest(answer=answer):
                world = World(delete_answer=answer)
                world.run()
                self.assertEqual(world.pr_comments, {})
                self.assertEqual(world.linear_calls, [])
                self.assertIn("already gone", world.log[0])

    def test_another_delete_failure_is_logged_and_the_branch_stays(self):
        world = World(delete_answer="gh: Server Error (HTTP 500)")
        world.run()
        self.assertIn("HTTP 500", world.log[0])
        self.assertNotIn("already gone", world.log[0])


class TheCommandLineTest(unittest.TestCase):
    """`main` always exits 0 once it has its arguments: the merge has landed."""

    def test_a_crash_inside_the_run_exits_zero(self):
        with mock.patch.object(branch_cleanup, "run", side_effect=RuntimeError("boom")):
            code = branch_cleanup.main([
                "--repo", REPO, "--pr", str(MERGED), "--branch", PARENT,
                "--base", BASE, "--author", QA, "--wait-seconds", "0"])
        self.assertEqual(code, 0)


# --------------------------------------------------------------------------
# 4. The review lane still reads the dependent as held on the kept branch
# --------------------------------------------------------------------------
def _qa(body):
    return {"author": {"login": reconcile.QA_BOT_LOGIN}, "body": body,
            "createdAt": "2026-12-14T00:00:00Z"}


class TheReviewLaneStillHoldsTheDependentTest(unittest.TestCase):
    def test_the_kept_line_is_not_read_as_the_gates_hold_note(self):
        head = "a" * 40
        world = World([(CHILD, CHILD_HEAD)], retarget_error=REFUSED)
        world.run()
        kept = world.notes_on(CHILD)[0]
        reason = merge_gate.evaluate_base(PARENT, "main").reason
        pr = {"number": CHILD, "headRefName": CHILD_HEAD, "headRefOid": head,
              "baseRefName": PARENT, "state": "OPEN",
              "comments": [_qa(f"⏸️ Merge gate: declined @{head} — {reason}\n\nNot merged."),
                           _qa(kept)]}
        self.assertEqual(reconcile.stacked_base_hold(pr), PARENT)

    def test_the_docstring_says_what_happens_when_the_retarget_failed(self):
        doc = " ".join(reconcile.stacked_base_hold.__doc__.split())
        self.assertNotIn("GitHub retargets the child", doc)
        self.assertIn("merge gate retargets", doc)
        self.assertIn("retarget-failed:", doc)
        self.assertRegex(doc, r"branch is kept")
        self.assertRegex(doc, r"listing of dependents that failed three times")


# --------------------------------------------------------------------------
# 5. The gate script by path: the merge, then the cleanup, last of all
# --------------------------------------------------------------------------
STATE_PREFIX = r'''
_STATE = os.environ["CLEANUP_STATE"]
def _state():
    return json.load(open(_STATE))
def _save(s):
    json.dump(s, open(_STATE, "w"))
if args[:1] == ["api"]:
    _m = opt("--method") or opt("-X") or "GET"
    _p = next((a for a in args if a.startswith("repos/")), "")
    _s = _state()
    if "/pulls?" in _p and "base=" in _p:
        _base = __import__("urllib.parse").parse.unquote(_p.split("base=")[1].split("&")[0])
        emit([[{"number": int(n), "head": {"ref": d["head"]}, "base": {"ref": d["base"]}}
               for n, d in sorted(_s["prs"].items()) if d["base"] == _base]])
    _n = _p.rsplit("/", 1)[-1]
    if _p.startswith("repos/") and "/pulls/" in _p and _n in _s["prs"]:
        if _m == "PATCH":
            if _s.get("refuse"):
                fail(_s["refuse"])
            _s["prs"][_n]["base"] = opt("-f").split("=", 1)[1]
            _save(_s)
            emit({"number": int(_n)})
        emit(_s["prs"][_n]["base"])
    if "/git/refs/heads/" in _p and _m == "DELETE":
        _s["deleted"].append(_p.split("/git/refs/heads/", 1)[1])
        _save(_s)
        emit("")
    if "/issues/" in _p and "/comments" in _p and _p.split("/issues/")[1].split("/")[0] in _s["prs"]:
        _k = _p.split("/issues/")[1].split("/")[0]
        _rows = _s["notes"].setdefault(_k, [])
        if _m == "POST":
            _row = {"id": 5000 + len(_rows), "user": {"login": os.environ["QA_LOGIN"]},
                    "body": json.loads(sys.stdin.read())["body"]}
            _rows.append(_row)
            _save(_s)
            emit(_row)
        emit(_rows)

'''
ANCHOR = 'if args[:2] == ["pr", "view"]:'
assert one_read.GH_STUB.count(ANCHOR) == 1
CLEANUP_STUB = one_read.GH_STUB.replace(ANCHOR, STATE_PREFIX + ANCHOR, 1)


def run_gate_with_cleanup(dependents, refuse=None):
    with tempfile.TemporaryDirectory() as td:
        state = Path(td) / "state.json"
        state.write_text(json.dumps({
            "prs": {str(n): {"head": head, "base": PARENT} for n, head in dependents},
            "refuse": refuse, "deleted": [], "notes": {}}))
        env = {"CLEANUP_STATE": str(state), "BRANCH_CLEANUP_WAIT_SECONDS": "0"}
        with mock.patch.object(one_read, "GH_STUB", CLEANUP_STUB), \
                mock.patch.dict(os.environ, env):
            run = one_read.run_gate(one_read.green_fixture(headRefName=PARENT),
                                    linear_stub=True)
        run.state = json.loads(state.read_text())
    return run


class TheGateRetargetsBeforeItDeletesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gate = run_gate_with_cleanup([(CHILD, CHILD_HEAD)])

    def test_it_merges_and_exits_clean(self):
        self.assertEqual(self.gate.proc.returncode, 0, self.gate.explain())
        self.assertIn("merged PR", self.gate.proc.stdout, self.gate.explain())

    def test_the_merge_carries_no_delete_branch(self):
        self.assertEqual(len(self.gate.merges), 1, self.gate.explain())
        self.assertNotIn("--delete-branch", self.gate.merges[0])
        self.assertIn("--match-head-commit", self.gate.merges[0])

    def test_merge_retarget_confirm_delete_in_that_order(self):
        kinds = [classify(c) for c in self.gate.calls]
        self.assertTrue(is_subsequence(["merge", "retarget", "confirm", "delete"], kinds),
                        self.gate.explain())

    def test_the_confirming_read_shows_the_new_base_and_the_branch_goes(self):
        self.assertEqual(self.gate.state["prs"][str(CHILD)]["base"], "main")
        self.assertEqual([unquote(d) for d in self.gate.state["deleted"]], [PARENT])

    def test_the_log_carries_the_cleanup_line(self):
        self.assertIn("branch cleanup:", self.gate.proc.stdout, self.gate.explain())


class TheGateKeepsTheBranchWhenTheRetargetIsRefusedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gate = run_gate_with_cleanup([(CHILD, CHILD_HEAD)], refuse=REFUSED)

    def test_the_merge_still_reads_as_a_merge(self):
        self.assertEqual(self.gate.proc.returncode, 0, self.gate.explain())

    def test_no_delete(self):
        self.assertEqual(self.gate.state["deleted"], [], self.gate.explain())
        self.assertNotIn("delete", [classify(c) for c in self.gate.calls
                                    if "/git/refs/" in " ".join(c)])

    def test_one_line_on_the_dependent_and_none_on_the_merged_pull_request(self):
        notes = [r["body"] for r in self.gate.state["notes"].get(str(CHILD), [])]
        self.assertEqual(len(notes), 1, self.gate.explain())
        self.assertTrue(notes[0].startswith(KEPT_LINE), notes)
        self.assertFalse([c for c in self.gate.comments
                          if "Merge gate: kept" in c["body"]], self.gate.comments)

    def test_one_comment_on_the_dependents_card_and_none_on_the_merged_card(self):
        comments = [c for c in self.gate.linear if c[:1] == ["comment"]]
        failed = [c for c in comments if any("retarget-failed" in a for a in c)]
        self.assertEqual(len(failed), 1, self.gate.linear)
        self.assertEqual(failed[0][1], CHILD_CARD)
        self.assertTrue(failed[0][2].startswith(CARD_MARKER))


class TheGateWithNoDependentTest(unittest.TestCase):
    def test_the_branch_is_deleted_after_the_merge_and_nothing_retargeted(self):
        run = run_gate_with_cleanup([])
        kinds = [classify(c) for c in run.calls]
        self.assertEqual(run.proc.returncode, 0, run.explain())
        self.assertTrue(is_subsequence(["merge", "list", "delete"], kinds), run.explain())
        self.assertNotIn("retarget", kinds)
        self.assertEqual([unquote(d) for d in run.state["deleted"]], [PARENT])


class AFailedCleanupNeverFailsTheStepTest(unittest.TestCase):
    """A cleanup that exits non-zero leaves the step's exit status what the
    merge made it: a merged pull request never reads as a failed gate run."""

    def test_a_cleanup_that_fails_leaves_the_merge_green(self):
        with tempfile.TemporaryDirectory() as td:
            pipeline = Path(td) / ".bureau-pipeline"
            (pipeline / "scripts").mkdir(parents=True)
            for entry in ROOT.iterdir():
                if entry.name != "scripts":
                    os.symlink(entry, pipeline / entry.name)
            for entry in (ROOT / "scripts").iterdir():
                if entry.name != "branch_cleanup.py":
                    os.symlink(entry, pipeline / "scripts" / entry.name)
            (pipeline / "scripts" / "branch_cleanup.py").write_text("raise SystemExit(3)\n")
            run = run_from(Path(td))
        self.assertEqual(run.proc.returncode, 0, run.explain())
        self.assertIn("merged PR", run.proc.stdout)
        self.assertIn("branch cleanup failed", run.proc.stdout, run.explain())


def run_from(pipeline_root: Path):
    """run_gate, with `.bureau-pipeline` taken from `pipeline_root`."""
    real_symlink = os.symlink

    def into(src, dst, *a, **k):
        if Path(dst).name == ".bureau-pipeline" and Path(src) == ROOT:
            src = pipeline_root / ".bureau-pipeline"
        return real_symlink(src, dst, *a, **k)

    with mock.patch.object(os, "symlink", into), \
            mock.patch.dict(os.environ, {"BRANCH_CLEANUP_WAIT_SECONDS": "0"}):
        # The default branch names no card, so the real linear_ops.py is
        # never reached.
        return one_read.run_gate(one_read.green_fixture())


class TheCleanupIsTheLastStepOfMergedTest(unittest.TestCase):
    """The script's text: the `branch_cleanup.py` call comes after the card
    comment and every other after-merge write, and only `exit 0` follows."""

    @classmethod
    def setUpClass(cls):
        text = SCRIPT.read_text()
        start = text.index("\nmerged() {")
        end = text.index("\n}\n", start)
        cls.body = text[start:end]
        cls.code = [ln.strip() for ln in cls.body.splitlines()
                    if ln.strip() and not ln.strip().startswith("#")]

    def test_one_cleanup_call(self):
        calls = [i for i, ln in enumerate(self.code) if "branch_cleanup.py" in ln]
        self.assertEqual(len(calls), 1, self.code)

    def test_it_follows_every_other_after_merge_write(self):
        cleanup = self.body.index("branch_cleanup.py")
        for write in ("🔀 Auto-merged", "prelaunch_note", "review_follow_up.py",
                      "announce_stage_change", "slot_release", "sweep_wake"):
            with self.subTest(write=write):
                self.assertLess(self.body.index(write), cleanup)

    def test_only_exit_0_follows_it(self):
        at = next(i for i, ln in enumerate(self.code) if "branch_cleanup.py" in ln)
        rest = self.code[at + 1:]
        # The call's own continuation lines, then the exit.
        tail = [ln for ln in rest if not ln.startswith("--") and not ln.startswith("||")]
        self.assertEqual(tail, ["exit 0"], rest)

    def test_its_failure_never_fails_the_step(self):
        at = next(i for i, ln in enumerate(self.code) if "branch_cleanup.py" in ln)
        call = " ".join(self.code[at:self.code.index("exit 0", at)])
        self.assertIn("|| echo", call)

    def test_it_runs_on_the_merged_branch_and_base(self):
        at = self.body.index("branch_cleanup.py")
        call = self.body[at:self.body.index("exit 0", at)]
        for arg in ('--branch "$BRANCH"', '--base "$BASE"', '--repo "$REPO_FULL"',
                    '--author "$QA_LOGIN"', "BRANCH_CLEANUP_WAIT_SECONDS"):
            with self.subTest(arg=arg):
                self.assertIn(arg, call)

    def test_no_merge_call_deletes_the_branch(self):
        text = SCRIPT.read_text()
        calls = [ln for ln in text.splitlines()
                 if re.search(r"\bgh pr merge\b", ln) and not ln.lstrip().startswith("#")]
        self.assertEqual(len(calls), 2, calls)
        for call in calls:
            self.assertNotIn("--delete-branch", call)


# --------------------------------------------------------------------------
# 6. The three places that said GitHub retargets the child
# --------------------------------------------------------------------------
class TheRecordSaysTheGateRetargetsTest(unittest.TestCase):
    def test_merge_gate_condition_b_paragraph(self):
        doc = " ".join(merge_gate.__doc__.split())
        para = doc[doc.index("B. BASE (DRE-8503)"):doc.index("P. PROOF RECORD")]
        self.assertNotIn("GitHub does that itself", para)
        self.assertIn("merge gate retargets", para)
        self.assertIn("before it deletes", para)

    def test_evaluate_base_docstring(self):
        doc = " ".join(merge_gate.evaluate_base.__doc__.split())
        self.assertNotIn("GitHub does it when", doc)
        self.assertIn("merge gate retargets", doc)
        self.assertIn("before it deletes", doc)

    def test_the_nudge_cap_test_comment(self):
        text = (ROOT / "tests" / "test_review_lane_nudge_cap.py").read_text()
        self.assertNotIn("GitHub retargets the child", text)
        self.assertIn("the merge gate retargets the child", text)

    def test_the_readme(self):
        text = " ".join((ROOT / "README.md").read_text().split())
        self.assertNotIn("GitHub retargets the child", text)


if __name__ == "__main__":
    unittest.main()
