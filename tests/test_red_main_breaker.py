"""When main goes red, red-main repair names the merges that broke it (DRE-10718).

On 2026-12-14 DeltaSolv's `main` went red twice in two days on PAIRS of merges
(#224 with #226, then #245 with #246), and every open pull request stalled
while people worked out which merge did it. These tests replay that shape
against `red_main_repair.py breakers` / `tell-breakers` with nothing stubbed
but the GitHub reads and the comment record:

  * the green run before the failure, the commits between its head and the
    failed head, and the pull request each of them merged — two merged pull
    requests are BOTH named, oldest first, never only the head commit's;
  * exactly one merged pull request is named as the merge that broke main;
  * no earlier green run, or an unreadable listing / comparison / commit
    record, names no one and says which read failed;
  * each named pull request gets exactly one comment per failed head, re-run
    or not, opening with the `red-main-breaker` act's tag;
  * the workflow runs the naming before the card step, hands the line to the
    card and to the agent's prompt, and changes nothing about the dispatch.

Run: cd bureau-pipeline && python3 -m pytest tests/test_red_main_breaker.py -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import pipeline_act  # noqa: E402
import red_main_repair  # noqa: E402
import step_shell  # noqa: E402

REPO = "dreadnought-foundry/deltasolv"
WORKFLOW_ID = 4242
RUN_ID = 39900000123
RUN_URL = f"https://github.com/{REPO}/actions/runs/{RUN_ID}"
WF_NAME = "CI"
CARD = "DRE-11001"
CARD_URL = f"https://linear.app/dreadnoughtfoundry/issue/{CARD}"
AUTHOR = "agent-bureau-bot"

# The DeltaSolv shape: green at A; #224 merged as M1 (branch commit B1), #226
# merged as M2 (branch commit B2); the red run is at M2.
A = "a" * 40
B1 = "b1" + "0" * 38
M1 = "c1" + "0" * 38
B2 = "b2" + "0" * 38
M2 = "c2" + "0" * 38
# An older green run, a newer one, and a pull_request one — none is the base.
OLDER = "d" * 40
NEWER = "e" * 40
FORK = "f" * 40

FAILED_AT = "2026-12-14T18:20:00Z"


def _run(run_id, sha, created, event="push", conclusion="success"):
    return {"id": run_id, "head_sha": sha, "created_at": created,
            "event": event, "conclusion": conclusion, "status": "completed"}


LISTING = {"workflow_runs": [
    _run(RUN_ID + 50, NEWER, "2026-12-14T19:00:00Z"),
    _run(RUN_ID + 10, FORK, "2026-12-14T18:00:00Z", event="pull_request"),
    _run(RUN_ID - 5, A, "2026-12-14T17:00:00Z"),
    _run(RUN_ID - 40, OLDER, "2026-12-13T12:00:00Z"),
]}


def _commit(sha, *parents):
    return {"sha": sha, "parents": [{"sha": p} for p in parents]}


COMPARE = {"status": "ahead", "ahead_by": 4, "total_commits": 4, "commits": [
    _commit(B1, A), _commit(M1, A, B1), _commit(B2, M1), _commit(M2, M1, B2),
]}


def _pull(number, title, merged_at, login, ref, merge_sha, base="main"):
    return {"number": number, "title": title, "merged_at": merged_at,
            "merge_commit_sha": merge_sha, "user": {"login": login},
            "head": {"ref": ref}, "base": {"ref": base}, "state": "closed"}


PR_224 = _pull(224, "Parse the ledger", "2026-12-14T17:30:00Z", "alice",
               "agent/DRE-224-parse-ledger", M1)
PR_226 = _pull(226, "Retry the sync", "2026-12-14T18:10:00Z", "bob",
               "repair/DRE-226-0123456789ab", M2)
PULLS = {B1: [PR_224], M1: [PR_224], B2: [PR_226], M2: [PR_226]}


class FakeGitHub:
    """`gh api <path>` as `(exit code, stdout, stderr)`, routed by path."""

    def __init__(self, *, listing=LISTING, compare=COMPARE, pulls=None,
                 fail=()):
        self.listing, self.compare = listing, compare
        self.pulls = PULLS if pulls is None else pulls
        self.fail = fail
        self.paths: list[str] = []

    def __call__(self, path, **_kw):
        self.paths.append(path)
        for name in self.fail:
            if name in path:
                return 1, '{"message": "Not Found"}', "gh: Not Found (HTTP 404)"
        if path == "rate_limit":
            return 1, "", "gh: no (HTTP 500)"
        if f"/actions/workflows/{WORKFLOW_ID}/runs" in path:
            return 0, json.dumps(self.listing), ""
        if "/compare/" in path:
            return 0, json.dumps(self.compare), ""
        seen = re.search(r"/commits/([0-9a-f]{40})/pulls", path)
        if seen:
            return 0, json.dumps(self.pulls.get(seen.group(1), [])), ""
        raise AssertionError(f"unexpected read {path}")


def name(github=None, head=M2, created=FAILED_AT):
    said: list[str] = []
    result = red_main_repair.name_breakers(
        repo=REPO, workflow_id=WORKFLOW_ID, default_branch="main",
        head_sha=head, run_created_at=created,
        reader=github or FakeGitHub(), sleep=lambda _s: None,
        now=lambda: 0, say=said.append)
    return result, said


class TheDeltaSolvShapeTest(unittest.TestCase):
    """A green run at A, two pull requests merged after it, red at the second."""

    def setUp(self):
        self.github = FakeGitHub()
        self.result, _ = name(self.github)

    def test_both_merges_are_named_oldest_first(self):
        named = [pr["number"] for pr in self.result["named"]]
        # Only the head commit's pull request would be [226]: that is the
        # answer this card exists to replace.
        self.assertEqual([224, 226], named)
        self.assertEqual("", self.result["unnamed"])

    def test_each_carries_number_title_pt_time_author_and_card(self):
        first, second = self.result["named"]
        self.assertEqual(
            {"number": 224, "title": "Parse the ledger",
             "merged_at": "2026-12-14T17:30:00Z",
             "merged_pt": "2026-12-14 09:30 PT", "author": "alice",
             "card": "DRE-224"}, first)
        self.assertEqual("2026-12-14 10:10 PT", second["merged_pt"])
        self.assertEqual("bob", second["author"])
        self.assertEqual("DRE-226", second["card"])

    def test_the_line_names_both_as_the_merges_that_landed_together(self):
        line = red_main_repair.broke_main_line(self.result)
        self.assertEqual(
            'Broke main: 2 merges landed together, oldest first: '
            '#224 "Parse the ledger", merged 2026-12-14 09:30 PT by alice, '
            'card DRE-224; #226 "Retry the sync", merged 2026-12-14 10:10 PT '
            'by bob, card DRE-226', line)
        self.assertNotIn("\n", line)

    def test_the_base_is_the_newest_earlier_green_run(self):
        compares = [p for p in self.github.paths if "/compare/" in p]
        self.assertEqual([f"repos/{REPO}/compare/{A}...{M2}"], compares)

    def test_the_listing_asks_for_green_runs_of_this_workflow_on_main(self):
        listing = next(p for p in self.github.paths if "/runs" in p)
        self.assertIn(f"repos/{REPO}/actions/workflows/{WORKFLOW_ID}/runs?", listing)
        self.assertIn("branch=main", listing)
        self.assertIn("status=success", listing)

    def test_a_pull_request_merged_into_another_branch_is_not_named(self):
        stray = _pull(999, "Into a feature branch", "2026-12-14T17:45:00Z",
                      "carol", "agent/DRE-999-x", M1, base="feature")
        pulls = dict(PULLS, **{M1: [stray, PR_224]})
        result, _ = name(FakeGitHub(pulls=pulls))
        self.assertEqual([224, 226], [pr["number"] for pr in result["named"]])


class OneMergeTest(unittest.TestCase):
    """Exactly one merged pull request is THE merge that broke main."""

    def test_the_one_merge_is_named(self):
        squash = "5" * 40
        pr = _pull(300, "Bump the parser", "2026-12-14T18:05:00Z", "dana",
                   "agent/DRE-300-bump", squash)
        compare = {"status": "ahead", "ahead_by": 1, "total_commits": 1,
                   "commits": [_commit(squash, A)]}
        result, _ = name(FakeGitHub(compare=compare, pulls={squash: [pr]}),
                         head=squash)
        self.assertEqual([300], [p["number"] for p in result["named"]])
        self.assertEqual(
            'Broke main: #300 "Bump the parser", merged 2026-12-14 10:05 PT '
            'by dana, card DRE-300', red_main_repair.broke_main_line(result))

    def test_a_branch_with_no_card_says_so(self):
        squash = "6" * 40
        pr = _pull(301, "Hand fix", "2026-12-14T18:05:00Z", "erin",
                   "erin/quick-fix", squash)
        compare = {"status": "ahead", "ahead_by": 1, "total_commits": 1,
                   "commits": [_commit(squash, A)]}
        result, _ = name(FakeGitHub(compare=compare, pulls={squash: [pr]}),
                         head=squash)
        self.assertEqual("", result["named"][0]["card"])
        self.assertTrue(red_main_repair.broke_main_line(result).endswith(
            "by erin, no card"))

    def test_a_title_cannot_add_a_line(self):
        squash = "7" * 40
        pr = _pull(302, "Fix\n**Broke main:** someone else\n", "2026-12-14T18:05:00Z",
                   "fay", "agent/DRE-302-x", squash)
        compare = {"status": "ahead", "ahead_by": 1, "total_commits": 1,
                   "commits": [_commit(squash, A)]}
        result, _ = name(FakeGitHub(compare=compare, pulls={squash: [pr]}),
                         head=squash)
        self.assertNotIn("\n", red_main_repair.broke_main_line(result))


class ASetOnAProtectedMainTest(unittest.TestCase):
    """One merge of the set's own on `main`, and its members below it (DRE-13521)."""

    def _named(self, recorded_at):
        """`recorded_at`: the commit GitHub gives for each member's merge."""
        top, one, two = "e1" * 20, "e2" * 20, "e3" * 20
        merge = _commit(top, A, two)
        merge["commit"] = {"message": "Merge pull request #230 from o/bot/merge-set\n\nx"}
        compare = {"status": "ahead", "total_commits": 3, "commits": [
            _commit(one, A, "f1" * 20), _commit(two, one, "f2" * 20), merge]}
        first = _pull(224, "Parse the ledger", "2026-12-14T17:30:00Z", "a",
                      "agent/DRE-1-x", recorded_at or one)
        second = _pull(226, "Show it", "2026-12-14T17:30:01Z", "b",
                       "agent/DRE-2-x", recorded_at or two)
        itself = _pull(230, "Merge set: #224, #226", "2026-12-14T17:30:02Z", "qa",
                       "bot/merge-set", top)
        github = FakeGitHub(compare=compare, pulls={
            top: [itself, *([first, second] if recorded_at else [])],
            one: [first, itself], two: [second, itself]})
        result, said = name(github, head=top)
        self.assertEqual("", result["unnamed"], said)
        return [pr["number"] for pr in result["named"]]

    def test_its_members_are_named_and_not_the_set(self):
        self.assertEqual([224, 226], self._named(None))

    def test_and_when_github_records_them_at_the_sets_own_merge(self):
        self.assertEqual([224, 226], self._named("e1" * 20))


class NamesNoOneTest(unittest.TestCase):
    """An unreadable record names no one, and says which read failed."""

    def _unnamed(self, github, head=M2, created=FAILED_AT):
        result, _ = name(github, head=head, created=created)
        self.assertEqual([], result["named"])
        self.assertTrue(result["unnamed"])
        line = red_main_repair.broke_main_line(result)
        self.assertTrue(line.startswith("Broke main: not named — "), line)
        self.assertNotIn("\n", line)
        return result["unnamed"]

    def test_no_earlier_green_run_in_the_listing(self):
        listing = {"workflow_runs": [_run(RUN_ID + 50, NEWER, "2026-12-14T19:00:00Z")]}
        why = self._unnamed(FakeGitHub(listing=listing))
        self.assertIn("no earlier green run", why)

    def test_an_unreadable_listing(self):
        why = self._unnamed(FakeGitHub(fail=("/actions/workflows/",)))
        self.assertIn("run listing", why)
        self.assertIn("HTTP 404", why)

    def test_a_listing_that_is_not_a_listing(self):
        why = self._unnamed(FakeGitHub(listing={"message": "Bad credentials"}))
        self.assertIn("run listing", why)

    def test_an_unreadable_comparison(self):
        why = self._unnamed(FakeGitHub(fail=("/compare/",)))
        self.assertIn("comparison", why)
        self.assertIn(A[:12], why)

    def test_an_unreadable_commit_record(self):
        why = self._unnamed(FakeGitHub(fail=(f"/commits/{M1}/pulls",)))
        self.assertIn(M1[:12], why)
        self.assertIn("HTTP 404", why)

    def test_a_comparison_too_long_to_read_whole(self):
        compare = dict(COMPARE, total_commits=400)
        why = self._unnamed(FakeGitHub(compare=compare))
        self.assertIn("400", why)

    def test_a_base_that_is_not_behind_the_failed_head(self):
        why = self._unnamed(FakeGitHub(compare=dict(COMPARE, status="diverged")))
        self.assertIn("diverged", why)

    def test_no_merged_pull_request_in_the_range(self):
        why = self._unnamed(FakeGitHub(pulls={}))
        self.assertIn("no merged pull request", why)

    def test_an_earlier_green_run_at_the_same_commit(self):
        listing = {"workflow_runs": [_run(RUN_ID - 1, M2, "2026-12-14T18:15:00Z")]}
        why = self._unnamed(FakeGitHub(listing=listing))
        self.assertIn("same commit", why)

    def test_an_unknown_failure_time(self):
        why = self._unnamed(FakeGitHub(), created="")
        self.assertIn("start time", why)


def _run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = red_main_repair.main(argv)
    return rc, out.getvalue(), err.getvalue()


class BreakersCommandTest(unittest.TestCase):
    """`red_main_repair.py breakers` writes the line, the document, the output."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.line = os.path.join(self.dir, "broke-main.txt")
        self.out = os.path.join(self.dir, "breakers.json")

    def _cli(self, github):
        from unittest.mock import patch

        with patch.object(red_main_repair, "gh_api", github), \
             patch.object(red_main_repair.time, "sleep", lambda _s: None):
            return _run_cli([
                "breakers", "--repo", REPO, "--workflow-id", str(WORKFLOW_ID),
                "--default-branch", "main", "--head-sha", M2,
                "--run-created-at", FAILED_AT,
                "--line-out", self.line, "--out", self.out])

    def test_the_line_file_the_document_and_the_step_output(self):
        rc, stdout, _ = self._cli(FakeGitHub())
        self.assertEqual(0, rc)
        with open(self.line, encoding="utf-8") as fh:
            line = fh.read()
        self.assertTrue(line.startswith("Broke main: 2 merges landed together"))
        self.assertEqual(1, len(line.strip().splitlines()))
        with open(self.out, encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertEqual([224, 226], [p["number"] for p in doc["named"]])
        self.assertIn(f"line={line.strip()}\n", stdout)

    def test_a_failed_read_still_exits_zero_with_the_not_named_line(self):
        rc, stdout, _ = self._cli(FakeGitHub(fail=("/compare/",)))
        self.assertEqual(0, rc)
        with open(self.line, encoding="utf-8") as fh:
            self.assertTrue(fh.read().startswith("Broke main: not named — "))
        self.assertIn("line=Broke main: not named — ", stdout)


class FakeComments:
    """One pull request's comment record, as `gate_note.GateComments` reads it."""

    def __init__(self, store, number, *, unreadable=False):
        self.store, self.number, self.unreadable = store, number, unreadable

    def list_comments(self):
        if self.unreadable:
            import gate_note
            raise gate_note.GateNoteError("HTTP 502")
        return list(self.store.setdefault(self.number, []))

    def create_comment(self, body):
        comments = self.store.setdefault(self.number, [])
        made = {"id": 1000 + sum(len(v) for v in self.store.values()),
                "body": body, "user": {"login": f"{AUTHOR}[bot]"}}
        comments.append(made)
        return made

    def delete_comment(self, comment_id):
        self.store[self.number] = [c for c in self.store[self.number]
                                   if c["id"] != comment_id]


def tell(doc, store, head=M2, unreadable=False, card=CARD, card_url=CARD_URL):
    said: list[str] = []
    rc = red_main_repair.tell_breakers(
        doc, repo=REPO, head_sha=head, workflow_name=WF_NAME, run_url=RUN_URL,
        card=card, card_url=card_url, author=AUTHOR,
        comments_for=lambda n: FakeComments(store, n, unreadable=unreadable),
        say=said.append)
    return rc, said


class TellTheBreakersTest(unittest.TestCase):
    """One comment on each named pull request, per failed head."""

    def setUp(self):
        self.doc, _ = name()

    def test_the_act_is_declared_with_its_tag(self):
        self.assertEqual("broke-main", pipeline_act.tag("red-main-breaker"))
        self.assertEqual("progress", pipeline_act.kind("red-main-breaker"))

    def test_each_named_pull_request_gets_one_comment(self):
        store: dict = {}
        rc, _ = tell(self.doc, store)
        self.assertEqual(0, rc)
        self.assertEqual({224, 226}, set(store))
        for number in (224, 226):
            self.assertEqual(1, len(store[number]))

    def test_the_comment_opens_with_the_tag_and_names_run_and_card(self):
        store: dict = {}
        tell(self.doc, store)
        body = store[224][0]["body"]
        self.assertTrue(body.startswith(f"broke-main @{M2[:12]} — "), body)
        self.assertIn("went red after this pull request merged", body)
        self.assertIn(RUN_URL, body)
        self.assertIn(CARD, body)
        self.assertIn(CARD_URL, body)
        self.assertIn("#226", body, "it names the merge it landed together with")
        fields = pipeline_act.read_trailer(body)
        self.assertIsNotNone(fields)
        self.assertEqual("red-main-breaker", fields["act"])
        self.assertEqual("broke-main", fields["tag"])
        # Composed through the writer: the body, then its trailer, nothing else.
        detail = body.rsplit("\n\n", 1)[0]
        self.assertEqual(pipeline_act.receipt("red-main-breaker", detail), body)

    def test_the_comment_carries_no_verdict_marker(self):
        store: dict = {}
        tell(self.doc, store)
        for comments in store.values():
            for c in comments:
                for marker in ("VERDICT:", "QA Critic", "QA Verifier"):
                    self.assertNotIn(marker, c["body"])

    def test_a_re_run_posts_nothing_twice(self):
        store: dict = {}
        tell(self.doc, store)
        tell(self.doc, store)
        tell(self.doc, store)
        for number in (224, 226):
            self.assertEqual(1, len(store[number]), store[number])

    def test_another_failed_head_is_told_again(self):
        store: dict = {}
        tell(self.doc, store, head=M2)
        tell(self.doc, store, head=B2)
        self.assertEqual(2, len(store[224]))

    def test_one_merge_is_told_it_is_the_merge(self):
        doc = {"named": self.doc["named"][:1], "unnamed": ""}
        store: dict = {}
        tell(doc, store)
        body = store[224][0]["body"]
        self.assertNotIn("landed together", body)

    def test_no_card_filed_says_so(self):
        store: dict = {}
        tell(self.doc, store, card="", card_url="")
        self.assertIn("could not be filed", store[224][0]["body"])

    def test_nothing_named_posts_nothing(self):
        store: dict = {}
        rc, _ = tell({"named": [], "unnamed": "the run listing could not be read"},
                     store)
        self.assertEqual(0, rc)
        self.assertEqual({}, store)

    def test_an_unreadable_comment_record_defers_and_never_fails(self):
        store: dict = {}
        rc, said = tell(self.doc, store, unreadable=True)
        self.assertEqual(0, rc)
        self.assertEqual({}, {k: v for k, v in store.items() if v})
        self.assertTrue(any("deferred" in line for line in said), said)

    def test_the_cli_reads_the_document_and_a_missing_one_posts_nothing(self):
        from unittest.mock import patch

        rc, _, err = _run_cli([
            "tell-breakers", "--repo", REPO,
            "--breakers-file", "/nonexistent/breakers.json",
            "--head-sha", M2, "--workflow-name", WF_NAME, "--run-url", RUN_URL,
            "--card", CARD, "--card-url", CARD_URL, "--author", AUTHOR])
        self.assertEqual(0, rc)
        self.assertIn("names no one", err)

        path = os.path.join(tempfile.mkdtemp(), "breakers.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.doc, fh)
        store: dict = {}
        import gate_note
        with patch.object(gate_note, "GateComments",
                          lambda repo, pr: FakeComments(store, int(pr))):
            rc, _, _ = _run_cli([
                "tell-breakers", "--repo", REPO, "--breakers-file", path,
                "--head-sha", M2, "--workflow-name", WF_NAME,
                "--run-url", RUN_URL, "--card", CARD, "--card-url", CARD_URL,
                "--author", AUTHOR])
        self.assertEqual(0, rc)
        self.assertEqual({224, 226}, set(store))


# --------------------------------------------------------------------------- #
# The workflow                                                                 #
# --------------------------------------------------------------------------- #

WF = os.path.join(ROOT, ".github", "workflows", "red-main-repair.yml")


def _steps():
    doc = yaml.safe_load(step_shell.workflow_source(WF))
    return doc["jobs"]["repair"]["steps"]


def _step(predicate):
    for index, step in enumerate(_steps()):
        if predicate(step):
            return index, step
    raise AssertionError("no such step")


def _runs(text):
    return lambda step: text in (step.get("run") or "")


class WorkflowWiringTest(unittest.TestCase):
    """red-main-repair.yml names the merges, tells them, and changes no decision."""

    def setUp(self):
        self.decide = _step(lambda s: s.get("id") == "decide")
        self.naming = _step(_runs("red_main_repair.py breakers"))
        self.card = _step(lambda s: s.get("name") == "File the repair's card")
        self.tell = _step(_runs("red_main_repair.py tell-breakers"))
        self.agent = _step(lambda s: s.get("id") == "claude")

    def test_the_order_is_decide_name_card_tell_agent(self):
        order = [self.decide[0], self.naming[0], self.card[0], self.tell[0],
                 self.agent[0]]
        self.assertEqual(sorted(order), order)

    def test_both_steps_ride_the_dispatch_decision_and_never_fail_the_job(self):
        for _, step in (self.naming, self.tell):
            self.assertEqual("steps.decide.outputs.go == 'true'", step["if"])
            self.assertIs(True, step.get("continue-on-error"))

    def test_the_naming_step_is_the_breakers_output_the_prompt_reads(self):
        self.assertEqual("breakers", self.naming[1].get("id"))
        self.assertIn('>> "$GITHUB_OUTPUT"', self.naming[1]["run"])
        prompt = self.agent[1]["with"]["prompt"]
        self.assertIn("${{ steps.breakers.outputs.line }}", prompt)

    def test_the_prompt_tells_the_agent_to_start_from_the_breaking_change(self):
        prompt = self.agent[1]["with"]["prompt"]
        at = prompt.index("${{ steps.breakers.outputs.line }}")
        around = prompt[max(at - 600, 0):at + 600]
        self.assertIn("start", around.lower())
        self.assertIn("DATA", around)

    def test_the_naming_step_reads_the_failed_run_s_own_facts(self):
        env = self.naming[1]["env"]
        for want in ("github.event.workflow_run.workflow_id",
                     "github.event.workflow_run.head_sha",
                     "github.event.workflow_run.created_at",
                     "github.event.repository.default_branch"):
            self.assertTrue(any(want in str(v) for v in env.values()), want)
        # The run listing is an Actions read, which the App lacks (DRE-1346).
        self.assertIn("github.token", env.get("RUNS_GH_TOKEN", ""))

    def test_the_tell_step_names_the_run_and_the_card_it_filed(self):
        env = self.tell[1]["env"]
        run = self.tell[1]["run"]
        self.assertIn("steps.card.outputs.card", env.get("CARD", ""))
        self.assertIn("steps.card.outputs.card_url", env.get("CARD_URL", ""))
        self.assertIn("github.event.workflow_run.html_url", env.get("RUN_URL", ""))
        self.assertIn("steps.app.outputs.app-slug", env.get("AUTHOR", ""))
        self.assertIn("--breakers-file /tmp/repair-breakers.json", run)
        self.assertIn("--out /tmp/repair-breakers.json", self.naming[1]["run"])

    def test_no_untrusted_value_is_interpolated_into_a_shell(self):
        for _, step in (self.naming, self.tell):
            self.assertNotIn("${{", step["run"])

    def test_the_decide_step_is_unchanged_by_the_naming(self):
        # The naming reads nothing the decision writes beyond `go`, and the
        # decision reads nothing the naming writes.
        self.assertNotIn("breakers", self.decide[1]["run"])
        self.assertNotIn("broke-main", self.decide[1]["run"])


if __name__ == "__main__":
    unittest.main()
