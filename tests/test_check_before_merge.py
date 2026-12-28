"""RED-first tests: a card labeled `check-before-merge` keeps its pull request a draft
until a person has checked it (DRE-11687).

One label, one rule for "someone has checked it", and one module that holds both. This
file drives the module, the label's write seam in `linear_ops.py`, and the two steps of
`agent-task.yml` that read it. The merge gate, the sweep and the two rescue routes have
their scenarios in the suites that already drive them:
tests/test_evaluate_and_merge.py, tests/test_reconcile_orphan_draft.py,
tests/test_deliver_rescue_open_pull_request.py and tests/test_blocker_branch_pr.py.

`World` is the pull request as GitHub keeps it, a draft flag and the ready marks, so
"the step makes it a draft" is read off its state and not off a call having been made.

Run: python3 -m pytest tests/test_check_before_merge.py -v
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import check_before_merge as cbm  # noqa: E402
import linear_ops  # noqa: E402
import push_rescue  # noqa: E402

CARD = "DRE-9001"
REPO = "dreadnought-foundry/deltasolv"
BRANCH = f"agent/{CARD}-the-phone-change"
PERSON, BOT = "User", "Bot"
WORKFLOW = ROOT / ".github" / "workflows" / "agent-task.yml"


class World:
    """The card in Linear and its pull requests on GitHub.

    `labels` is the card's label names, or an exception the read raises. `pulls` maps a
    number to `{"draft", "ready", "branch", "state"}`, `ready` being the actor types that
    marked it ready, oldest first (None for an account GitHub no longer names)."""

    def __init__(self, labels=(cbm.LABEL,), **pull):
        self.labels = labels
        self.others = {}
        self.pulls = {}
        if pull.pop("opened", True):
            self.pulls[629] = {"draft": False, "ready": [], "branch": BRANCH,
                               "state": "OPEN", **pull}
        self.comments: list[str] = []
        self.calls: list[list[str]] = []
        #: The pull request's comments, as REST answers them, and what asking for them
        #: or writing one answers instead.
        self.thread: list[dict] = []
        self.thread_answer = None
        self.post_rc = 0
        #: The labels GitHub's pull request carries, and what putting one on answers.
        self.marked: list[str] = []
        self.mark_rc = 0
        #: When it was last marked ready. A person did it knowing the label.
        self.ready_at = "2026-12-26T12:00:00Z"
        if PERSON in pull.get("ready", ()):
            self.say(cbm.seen_note(True))
        self.asked: list[str] = []
        self.undo_rc = 0
        self.undo_takes = True
        self.timeline = None
        self.listing_rc = 0
        self.comment_fails = None

    # ── Linear ──
    def get_issue(self, card, *, fresh=False):
        assert fresh, "the label is read live"
        self.asked.append(card)
        labels = self.labels if card == CARD else self.others[card]
        if isinstance(labels, Exception):
            raise labels
        return {"identifier": card, "labels": {"nodes": [{"name": n} for n in labels]}}

    def cmd_comment(self, card, body, *_flags):
        assert card == CARD
        if isinstance(self.comment_fails, Exception):
            raise self.comment_fails
        if self.comment_fails:
            return self.comment_fails
        self.comments.append(body)
        return None

    def count_comments(self, card, needle, **_kw):
        return sum(needle in body for body in self.comments)

    # ── GitHub ──
    def gh(self, argv, **_kw):
        argv = list(argv)
        self.calls.append(argv)
        if argv[1:3] == ["api", "graphql"]:
            if self.timeline is not None:
                return self.timeline
            assert "READY_FOR_REVIEW_EVENT" in " ".join(argv)
            assert "last: 1" in " ".join(argv), "only the newest ready mark is asked for"
            number = int(next(a for a in argv if a.startswith("number=")).split("=")[1])
            pull = self.pulls[number]
            newest = [{"createdAt": self.ready_at,
                       "actor": t and {"__typename": t, "login": f"a-{t.lower()}"}}
                      for t in pull["ready"][-1:]]
            return 0, json.dumps({"data": {"repository": {"pullRequest": {
                "state": pull["state"], "isDraft": pull["draft"],
                "timelineItems": {"nodes": newest}}}}}), ""
        if argv[1] == "api" and f"repos/{REPO}/issues/629/comments" in argv[-1] + argv[2]:
            if "--method" in argv:
                if self.post_rc:
                    return self.post_rc, "", "HTTP 403: Resource not accessible\n"
                body = next(a for a in argv if a.startswith("body="))
                self.say(body.removeprefix("body="))
                return 0, "{}", ""
            assert "--paginate" in argv and "--slurp" in argv
            return self.thread_answer or (0, json.dumps([self.thread[:2], self.thread[2:]]), "")
        if argv[1] == "api" and argv[2] == f"repos/{REPO}/issues/629/labels":
            if self.mark_rc:
                return self.mark_rc, "", "HTTP 403: Resource not accessible\n"
            self.marked.append(next(a for a in argv if a.startswith("labels[]=")).split("=")[1])
            return 0, "[]", ""
        if argv[1:3] == ["pr", "ready"]:
            assert "--undo" in argv, "nothing here ever marks one ready"
            if self.undo_rc:
                return self.undo_rc, "", "HTTP 403: Resource not accessible\n"
            if self.undo_takes:
                self.pulls[int(argv[3])]["draft"] = True
            return 0, "", ""
        if argv[1:3] == ["pr", "view"]:
            return 0, json.dumps({"isDraft": self.pulls[int(argv[3])]["draft"]}), ""
        if argv[1:3] == ["pr", "list"]:
            if self.listing_rc:
                return self.listing_rc, "", "HTTP 502\n"
            head = argv[argv.index("--head") + 1] if "--head" in argv else None
            return 0, json.dumps([
                {"number": n, "headRefName": p["branch"], "url": f"u/{n}"}
                for n, p in self.pulls.items()
                if p["state"] == "OPEN" and head in (None, p["branch"])]), ""
        if argv[1:3] == ["pr", "create"]:
            self.pulls[629] = {"draft": "--draft" in argv, "ready": [], "state": "OPEN",
                               "branch": argv[argv.index("--head") + 1]}
            return 0, f"https://github.com/{REPO}/pull/629\n", ""
        raise AssertionError(f"unexpected gh call {argv}")

    def say(self, body, login=cbm.PIPELINE_LOGINS[0], at="2026-12-26T11:00:00Z"):
        self.thread.append({"body": body, "user": {"login": login}, "created_at": at})

    def marks(self):
        return [c["body"].split(" — ")[0] for c in self.thread
                if c["body"].startswith(cbm.SEEN_KEY)]

    def undos(self):
        return [c for c in self.calls if c[1:3] == ["pr", "ready"]]

    def after_build(self, seen="") -> tuple[int, str]:
        said = io.StringIO()
        with self.live(), redirect_stdout(said), redirect_stderr(said):
            code = cbm.main(["after-build", "--card", CARD, "--repo", REPO,
                             "--seen-at-start", seen])
        return code, said.getvalue()

    def gate(self, body="", card=CARD, stage="prelaunch", files=(), compare=None) -> dict:
        """The gate's answer, with what it put in the log as `log`. It is handed the
        comments the gate has read already, as the gate keeps them: one flat list.
        `files` are the changed files of GitHub's compare record, or `compare` is it."""
        said, log = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as td, self.live(), \
                redirect_stdout(said), redirect_stderr(log):
            thread, view = Path(td) / "comments.json", Path(td) / "view.json"
            thread.write_text(json.dumps(self.thread))
            view.write_text(json.dumps({"body": body}))
            changed = Path(td) / "compare.json"
            changed.write_text(json.dumps({"files": list(files) or [CHANGED]} if compare is None else compare))
            assert cbm.main(["gate", "--card", card, "--view-file", str(view), "--repo", REPO,
                             "--pr", "629", "--comments-file", str(thread), "--stage", stage,
                             "--compare-file", str(changed)]) == 0
        lines = said.getvalue().splitlines()
        assert [line.split("=")[0] for line in lines] == ["answer", "reason"]
        return {**dict(line.split("=", 1) for line in lines), "log": log.getvalue()}

    @contextmanager
    def live(self):
        with patch.multiple(
                linear_ops, get_issue=self.get_issue, cmd_comment=self.cmd_comment,
                count_comments=self.count_comments), patch.object(cbm, "_run_gh", self.gh):
            yield


CHANGED = {"filename": "mobile/app.tsx", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"}
LINEAR_DOWN = linear_ops.LinearError("HTTP 502 from Linear")


# ── the label ──────────────────────────────────────────────────────────────────
class TestTheLabelIsDeclaredOnce:
    def test_its_name(self):
        assert cbm.LABEL == "check-before-merge"

    def test_the_line_above_it_says_what_it_does_and_whose_it_is(self):
        lines = (ROOT / "scripts" / "check_before_merge.py").read_text().splitlines()
        line = lines[lines.index(f'LABEL = "{cbm.LABEL}"') - 1]
        assert line.startswith("#: ")
        assert "draft until a person has checked it" in line
        assert "only a person puts it on or takes it off" in line

    def test_no_other_script_spells_it(self):
        spelled = [p.name for p in (ROOT / "scripts").rglob("*")
                   if p.suffix in (".py", ".sh") and p.name != "check_before_merge.py"
                   and re.search(r"check-before-merge", p.read_text(encoding="utf-8"))]
        assert spelled == []

    def test_it_is_read_whatever_its_case(self):
        assert cbm.card_labeled({"labels": {"nodes": [{"name": "Check-Before-Merge"}]}})
        assert not cbm.card_labeled({"labels": {"nodes": [{"name": "polish-list"}]}})
        assert not cbm.card_labeled({"labels": {"nodes": []}})

    @pytest.mark.parametrize("card", [None, {}, {"labels": None}, {"labels": {}},
                                      {"labels": {"nodes": None}}, {"labels": {"nodes": [None]}},
                                      {"labels": {"nodes": [{"id": "a"}]}}, {"labels": {"nodes": [{"name": " "}]}},
                                      {"labels": {"nodes": [{"name": "polish-list"}, {"name": None}]}}])
    def test_no_list_of_labels_is_unreadable_not_unlabeled(self, card):
        with pytest.raises(cbm.Unreadable):
            cbm.card_labeled(card)


class TestOnlyAPersonWritesTheLabel:
    """`linear_ops` refuses it before any request, and says who does it and where."""

    @staticmethod
    def _refused(call, *args, **kwargs):
        with patch.object(linear_ops, "gql", side_effect=AssertionError("a request was made")):
            with pytest.raises(linear_ops.LinearError) as raised:
                call(*args, **kwargs)
        said = str(raised.value)
        assert cbm.LABEL in said and "person" in said and "in Linear" in said, said

    def test_adding_it(self):
        self._refused(linear_ops.add_label, CARD, cbm.LABEL)
        self._refused(linear_ops.add_label, CARD, " Check-Before-Merge ")

    def test_creating_a_card_with_it(self):
        self._refused(linear_ops.create_card, "a card", "body", repo_slug="deltasolv",
                      labels=("agent:engineer", cbm.LABEL), lane="Intake")

    def test_removing_it(self):
        self._refused(linear_ops.remove_label, CARD, cbm.LABEL)
        self._refused(linear_ops.remove_label, CARD, "CHECK-BEFORE-MERGE")

    def test_a_label_the_pipeline_clears_is_still_cleared(self):
        node = {"id": "i", "labels": {"nodes": [{"id": "a", "name": "needs-human"}]}}
        with patch.object(linear_ops, "gql", side_effect=[
                {"issue": node}, {"issueUpdate": {"success": True}}]) as sent:
            linear_ops.remove_label(CARD, "needs-human")
        assert sent.call_args_list[1].args[1]["input"] == {"labelIds": []}


# ── the one rule ───────────────────────────────────────────────────────────────
class TestSomeoneHasCheckedIt:
    @pytest.mark.parametrize("draft,ready,checked", [
        (False, [], False),              # opened ready, never a draft
        (False, [BOT], False),           # the pipeline marked it ready
        (False, [PERSON], True),
        (False, [BOT, PERSON], True),
        (False, [PERSON, BOT], False),   # the newest mark is what counts
        (False, [None], False),          # an account GitHub no longer names
        (False, ["Mannequin"], False),
        (True, [PERSON], False),         # put back to draft since
        (True, [], False),
    ])
    def test_the_rule(self, draft, ready, checked):
        world = World(draft=draft, ready=ready)
        assert cbm.read_pull(REPO, 629, world.gh).checked is checked

    @pytest.mark.parametrize("answer", [
        (1, "", "HTTP 502\n"), (0, "", ""), (0, "null", ""), (0, "[]", ""),
        (0, json.dumps({"errors": [{"message": "x"}], "data": None}), ""),
        (0, json.dumps({"data": {"repository": {"pullRequest": None}}}), ""),
        (0, json.dumps({"data": {"repository": {"pullRequest": {
            "state": "OPEN", "isDraft": None, "timelineItems": {"nodes": []}}}}}), ""),
        (0, json.dumps({"data": {"repository": {"pullRequest": {
            "state": "OPEN", "isDraft": False, "timelineItems": {"nodes": None}}}}}), ""),
        (0, json.dumps({"data": {"repository": {"pullRequest": {
            "state": "OPEN", "isDraft": False, "timelineItems": {"nodes": [{}]}}}}}), ""),
    ])
    def test_an_answer_that_cannot_be_read_is_neither(self, answer):
        world = World()
        world.timeline = answer
        with pytest.raises(cbm.Unreadable):
            cbm.read_pull(REPO, 629, world.gh)


# ── the merge gate's question ──────────────────────────────────────────────────
class TestTheGatesQuestion:
    def test_opened_ready_and_never_a_draft_holds_naming_the_way_out(self):
        said = World().gate()
        assert said["answer"] == "hold"
        for words in (cbm.LABEL, "draft", "mark it ready", "person take the label off"):
            assert words in said["reason"], said

    def test_marked_ready_by_a_bot_holds(self):
        assert World(ready=[BOT]).gate()["answer"] == "hold"

    def test_marked_ready_by_a_person_merges(self):
        assert World(ready=[PERSON]).gate()["answer"] == "merge"

    def test_label_off_merges_and_asks_github_nothing(self):
        world = World(labels=["agent:engineer"])
        assert world.gate()["answer"] == "merge"
        assert world.calls == []

    def test_an_unreadable_timeline_waits_and_says_why(self):
        world = World(ready=[PERSON])
        world.timeline = (1, "", "HTTP 502 from GitHub\n")
        said = world.gate()
        assert said["answer"] == "wait"
        assert "PR #629" in said["reason"] and "502" in said["reason"]


# ── when Linear cannot be read ─────────────────────────────────────────────────
class TestWhatTheCardWasLastSeenWith:
    """An hour without Linear may not stop every finished change in a prelaunch project: only
    one whose card was last seen with the label waits, and one that deletes something. What
    was seen is kept on the pull request."""

    ON, OFF = f"{cbm.SEEN_KEY} on", f"{cbm.SEEN_KEY} off"

    def _seen(self, *marks, labels=LINEAR_DOWN, **pull):
        world = World(labels=labels, **pull)
        for mark in marks:
            world.say(f"{mark} — said before")
        return world

    def test_never_seen_with_it_goes_on_and_leaves_a_line_in_the_log(self):
        said = self._seen().gate()
        assert said["answer"] == "merge"
        [line] = [ln for ln in said["log"].splitlines() if ln.startswith("::warning")]
        for words in (cbm.LABEL, CARD, "#629", "502", "goes on"):
            assert words in line, line

    def test_one_that_goes_on_is_marked_for_a_look_afterward(self):
        world = self._seen()
        world.gate()
        assert world.marked == [cbm.UNREAD_MARK]

    def test_one_that_cannot_be_marked_waits(self):
        world = self._seen()
        world.mark_rc = 1
        said = world.gate()
        assert said["answer"] == "wait" and "403" in said["reason"]

    @pytest.mark.parametrize("stage", ["live", "unread", ""])
    def test_a_live_or_unmarked_project_waits(self, stage):
        world = self._seen()
        said = world.gate(stage=stage)
        assert said["answer"] == "wait" and world.marked == []
        for words in (CARD, "502", "DRE-11687"):
            assert words in said["reason"], said

    @pytest.mark.parametrize("stage", ["prelaunch", "live"])
    @pytest.mark.parametrize("files", [
        [CHANGED, {"filename": "web/page.tsx", "status": "removed"}],
        [{"filename": "backend/alembic/versions/7.py", "status": "added",
          "patch": "@@ -0,0 +1 @@\n+    op.drop_column('jobs', 'note')"}],
        [{"filename": "db/migrations/7.sql", "status": "added", "patch": "@@ -0,0 +1 @@\n+DELETE FROM jobs;"}],
        [{"filename": "db/migrations/8.sql", "status": "added"}],
        *([{"filename": "db/migrations/9.js", "status": "added", "patch": f"@@ -0,0 +1 @@\n+  {step}"}]
          for step in ("await db.schema.dropTable('jobs')", "table.dropColumn('note')",
                       "migrations.DeleteModel('Job')", "migrations.RemoveField('job', 'note')")),
        *([{"filename": name, "status": "modified", "patch": "@@ -1,2 +1 @@\n a\n-  new Bucket(this, 'Photos')"}]
          for name in ("infra/lib/storage.ts", "deploy/main.tf", "cdk/app.py", "lib/database-stack.ts",
                       "ops/template.yaml", "db/schema.prisma")),
        [{"filename": "infra/lib/storage.ts", "status": "modified",
          "patch": "@@ -1 +1,2 @@\n a\n+  removalPolicy: RemovalPolicy.DESTROY"}],
        [{"filename": "infra/lib/storage.ts", "status": "modified"}],
        [{"filename": "docs/storage.ts", "previous_filename": "infra/lib/storage.ts", "status": "renamed",
          "patch": "@@ -1 +0,0 @@\n-  new Bucket(this, 'Photos')"}]])
    def test_one_that_deletes_something_waits_in_every_project(self, stage, files):
        world = self._seen()
        said = world.gate(stage=stage, files=files)
        assert said["answer"] == "wait" and world.marked == []

    @pytest.mark.parametrize("files", [
        [{"filename": "infra/lib/storage.ts", "status": "modified",
          "patch": "@@ -1 +1,2 @@\n a\n+  new Bucket(this, 'Photos')"}],
        [{"filename": "db/migrations/9.sql", "status": "added", "patch": "@@ -0,0 +1 @@\n+ALTER TABLE jobs ADD note text;"}],
        [{"filename": "web/list.tsx", "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+remove(item)"}]])
    def test_one_that_only_adds_goes_on(self, files):
        assert self._seen().gate(files=files)["answer"] == "merge"

    @pytest.mark.parametrize("compare", [
        {}, {"files": None}, {"files": []}, {"files": [1]}, {"files": [{"filename": "a"}]},
        {"files": [CHANGED] * 300}, []])
    def test_one_whose_files_cannot_be_read_whole_waits(self, compare):
        assert self._seen().gate(compare=compare)["answer"] == "wait"

    def test_a_card_that_can_be_read_is_not_asked_about_deleting(self):
        world = World(labels=())
        assert world.gate(stage="live", compare={})["answer"] == "merge" and world.marked == []

    def test_the_log_carries_no_word_of_linears_own(self):
        world = self._seen(labels=linear_ops.LinearError("HTTP 400: a private title"))
        said = world.gate()
        assert "400" in said["log"] and "private title" not in str(said)
        world.labels = RuntimeError("a private title")
        assert "private title" not in str(world.gate())

    def test_last_seen_with_it_waits_and_says_why(self):
        said = self._seen(self.ON).gate()
        assert said["answer"] == "wait"
        for words in (CARD, "502", "last seen with", cbm.LABEL):
            assert words in said["reason"], said

    def test_last_seen_with_it_and_checked_since_merges(self):
        """With the label on or off, a person's mark releases it."""
        assert self._seen(self.ON, ready=[PERSON]).gate()["answer"] == "merge"

    def test_the_newest_sight_is_the_one_that_counts(self):
        assert self._seen(self.ON, self.OFF).gate()["answer"] == "merge"
        assert self._seen(self.OFF, self.ON).gate()["answer"] == "wait"

    @pytest.mark.parametrize("login", ["a-person", "some-app[bot]", "github-actions[bot]",
                                       cbm.PIPELINE_LOGINS[0].removesuffix("[bot]")])
    def test_only_the_pipelines_own_accounts_say_what_was_seen(self, login):
        world = self._seen(self.ON)
        world.say(f"{self.OFF} — not ours", login=login)
        assert world.gate()["answer"] == "wait"

    @pytest.mark.parametrize("answer", [
        (1, "", "HTTP 502\n"), (0, "", ""), (0, "null", ""), (0, '{"a": 1}', ""),
        (0, "[[1]]", "")])
    def test_a_sight_that_cannot_be_read_waits(self, answer):
        world = self._seen()
        world.thread_answer = answer
        said = world.gate()
        assert said["answer"] == "wait" and "PR #629" in said["reason"]

    def test_the_gate_keeps_what_it_sees_once(self):
        world = World()
        assert world.gate()["answer"] == world.gate()["answer"] == "hold"
        assert world.marks() == [self.ON]
        world.labels = LINEAR_DOWN
        assert world.gate()["answer"] == "wait"

    def test_a_label_taken_off_is_kept_too(self):
        world = World()
        world.gate()
        world.labels = ["agent:engineer"]
        assert world.gate()["answer"] == world.gate()["answer"] == "merge"
        assert world.marks() == [self.ON, self.OFF]
        world.labels = LINEAR_DOWN
        assert world.gate()["answer"] == "merge"

    def test_a_sight_that_cannot_be_kept_changes_no_answer_and_is_said(self):
        world = World()
        world.post_rc = 1
        said = world.gate()
        assert said["answer"] == "hold" and "HTTP 403" in said["log"]

    def test_the_accounts_are_the_ones_the_sweep_knows(self):
        import reconcile

        assert set(cbm.PIPELINE_LOGINS) == {
            f"{login}[bot]" for login in (*reconcile.WORKER_BOT_POOL_LOGINS,
                                          reconcile.QA_BOT_LOGIN)}

    def test_a_comment_says_what_it_is_for(self):
        for on in (True, False):
            said = cbm.seen_note(on)
            assert said.startswith("🏷️ ") and cbm.LABEL in said and "\n" not in said


class TestAReadyMarkFromBeforeTheLabel:
    """A person's mark says "checked" only when the pull request already said that its
    card carries the label."""

    def test_an_older_mark_holds_and_says_so(self):
        world = World(ready=[PERSON])
        world.ready_at = "2026-12-26T10:59:59Z"
        said = world.gate()
        assert said["answer"] == "hold" and "before the label was seen" in said["reason"]
        world.ready_at = "2026-12-26T11:00:01Z"
        assert world.gate()["answer"] == "merge"

    def test_one_nobody_had_seen_yet_holds_and_is_kept(self):
        world = World(ready=[PERSON])
        world.thread.clear()
        assert world.gate()["answer"] == "hold"
        assert world.marks() == [f"{cbm.SEEN_KEY} on"]

    def test_the_label_seen_again_asks_again(self):
        world = World(ready=[PERSON])
        world.say(cbm.seen_note(False), at="2026-12-26T12:01:00Z")
        assert world.gate()["answer"] == "hold"
        world.say(cbm.seen_note(True), at="2026-12-26T12:02:00Z")
        assert world.gate()["answer"] == "hold"
        world.ready_at = "2026-12-26T12:03:00Z"
        assert world.gate()["answer"] == "merge"

    def test_only_the_pipelines_own_comment_counts(self):
        world = World(ready=[PERSON])
        world.thread.clear()
        world.say(cbm.seen_note(True), login="a-person")
        assert world.gate()["answer"] == "hold"

    @pytest.mark.parametrize("change", ["ready", "comment", "thread"])
    def test_a_time_that_cannot_be_read_waits(self, change):
        world = World(ready=[PERSON])
        if change == "ready":
            world.ready_at = None
        elif change == "comment":
            world.thread[0]["created_at"] = "soon"
        else:
            world.thread_answer = (1, "", "HTTP 502\n")
        assert world.gate()["answer"] == "wait"

    def test_it_is_the_same_without_linear(self):
        world = World(labels=LINEAR_DOWN, ready=[PERSON])
        world.ready_at = "2026-12-26T10:59:59Z"
        assert world.gate()["answer"] == "wait"
        world.ready_at = "2026-12-26T11:00:01Z"
        assert world.gate()["answer"] == "merge"

    def test_the_card_is_told_why_the_mark_did_not_count(self):
        world = World(ready=[PERSON])
        world.thread.clear()
        world.comments = [cbm.waiting_note(629)]
        world.after_build()
        assert len(world.comments) == 2
        assert "before the label was seen" in world.comments[1]
        assert "before the label was seen" not in cbm.waiting_note(629)

    def test_the_build_and_the_sweep_make_it_a_draft_again(self):
        world = World(ready=[PERSON])
        world.ready_at = "2026-12-26T09:00:00Z"
        code, _ = world.after_build()
        assert code == 0 and world.pulls[629]["draft"] is True


class TestTheCardsOnTheBatchLine:
    """A pull request that carries other cards is asked about each of them too."""

    LINE = "What's new: none\n\n**Batch closes:** DRE-701, DRE-702\n"

    def world(self, *, own=("agent:engineer",), second=(cbm.LABEL,), **pull):
        world = World(labels=own, **pull)
        world.others = {"DRE-701": ["agent:engineer"], "DRE-702": second}
        return world

    def test_one_that_carries_the_label_holds_and_is_named(self):
        world = self.world()
        said = world.gate(self.LINE)
        assert said["answer"] == "hold" and "DRE-702" in said["reason"]
        assert "DRE-701" not in said["reason"] and CARD not in said["reason"]
        assert world.asked == [CARD, "DRE-701", "DRE-702"]

    def test_a_persons_ready_mark_covers_them_all(self):
        assert self.world(own=(cbm.LABEL,), ready=[PERSON]).gate(self.LINE)["answer"] == "merge"

    def test_one_that_cannot_be_read_waits_only_when_last_seen_with_the_label(self):
        world = self.world(second=LINEAR_DOWN)
        said = world.gate(self.LINE)
        assert said["answer"] == "merge"
        assert "DRE-702 PR #629 goes on" in said["log"] and "DRE-701" not in said["log"]
        world.say(f"{cbm.SEEN_KEY} on — said before")
        said = world.gate(self.LINE)
        assert said["answer"] == "wait" and "DRE-702" in said["reason"]

    def test_one_that_cannot_be_read_hides_no_label_that_can(self):
        said = self.world(own=(cbm.LABEL,), second=LINEAR_DOWN).gate(self.LINE)
        assert said["answer"] == "hold" and CARD in said["reason"]

    def test_what_was_seen_is_kept_for_the_whole_pull_request(self):
        world = self.world()
        world.gate(self.LINE)
        world.others["DRE-702"] = LINEAR_DOWN
        assert world.gate(self.LINE)["answer"] == "wait"
        world.others["DRE-702"] = ()
        assert world.gate(self.LINE)["answer"] == "merge"
        assert [m.rsplit(" ", 1)[1] for m in world.marks()] == ["on", "off"]

    def test_a_description_that_cannot_be_read_waits(self):
        world = self.world()
        with world.live():
            assert cbm.gate(CARD, "/no/such/file", REPO, "629", [])[0] == "wait"

    def test_none_with_the_label_merges(self):
        world = self.world(second=())
        assert world.gate(self.LINE)["answer"] == "merge" and world.calls == []

    @pytest.mark.parametrize("line", [
        "Batch closes: DRE-701 and DRE-702",
        "Batch closes: DRE-701\nBatch closes: DRE-702",
        "- **Batch closes:** dre-702 (the phone change)",
        "Batch closes: " + ", ".join(f"DRE-{n}" for n in range(701, 716)),
    ])
    def test_a_line_the_close_refuses_still_names_its_cards(self, line):
        world = self.world()
        world.others |= {f"DRE-{n}": () for n in range(703, 716)}
        assert world.gate(line)["answer"] == "hold"

    @pytest.mark.parametrize("body", [
        "", "It follows DRE-702.", "```\nBatch closes: DRE-702\n```", None])
    def test_a_card_named_anywhere_else_is_not_asked_about(self, body):
        world = self.world()
        assert world.gate(body)["answer"] == "merge" and world.asked == [CARD]

    def test_with_no_card_of_its_own_only_the_line_is_asked_about(self):
        world = self.world(own=(cbm.LABEL,))
        assert world.gate(self.LINE, card="")["answer"] == "hold" and world.asked == ["DRE-701", "DRE-702"]
        assert self.world(own=(cbm.LABEL,)).gate("", card="")["answer"] == "merge"


# ── the step after the build ───────────────────────────────────────────────────
def _waiting(world, number=629):
    return [c for c in world.comments if f"{cbm.WAITING_KEY} #{number} " in c]


class TestAfterTheBuild:
    def test_label_on_and_already_a_draft_stays_one(self):
        world = World(draft=True)
        assert world.after_build()[0] == 0
        assert world.pulls[629]["draft"] is True
        assert world.undos() == [], "a draft is left as it is"
        assert len(_waiting(world)) == 1, "the card is told, whoever made the draft"

    def test_label_on_and_not_a_draft_is_made_one(self):
        world = World()
        assert world.after_build()[0] == 0
        assert world.pulls[629]["draft"] is True
        assert len(_waiting(world)) == 1

    def test_the_builder_marking_it_ready_does_not_count(self):
        world = World(ready=[BOT])
        assert world.after_build()[0] == 0
        assert world.pulls[629]["draft"] is True

    def test_label_off_leaves_it_ready(self):
        world = World(labels=["agent:engineer"])
        assert world.after_build()[0] == 0
        assert world.pulls[629]["draft"] is False
        assert (world.calls, world.comments) == ([], [])

    def test_one_a_person_has_checked_is_left_ready(self):
        world = World(ready=[PERSON])
        assert world.after_build()[0] == 0
        assert world.pulls[629]["draft"] is False
        assert world.comments == []

    def test_the_pull_request_keeps_that_the_label_was_on(self):
        for world in (World(), World(draft=True)):
            world.after_build()
            world.after_build()
            assert world.marks() == [f"{cbm.SEEN_KEY} on"]

    def test_unreadable_and_never_seen_with_it_goes_on_with_a_line_in_the_log(self):
        world = World(labels=LINEAR_DOWN)
        code, log = world.after_build()
        assert code == 0 and world.pulls[629]["draft"] is False and world.comments == []
        assert "::warning" in log and "502" in log and "goes on" in log

    def test_unreadable_and_on_when_the_build_began_is_made_a_draft(self):
        world = World(labels=LINEAR_DOWN)
        assert world.after_build(seen="true")[0] == 0
        assert world.pulls[629]["draft"] is True
        assert world.marks() == [f"{cbm.SEEN_KEY} on"]

    def test_unreadable_and_last_seen_with_it_is_made_a_draft(self):
        world = World(labels=LINEAR_DOWN)
        world.say(cbm.seen_note(True))
        assert world.after_build()[0] == 0
        assert world.pulls[629]["draft"] is True

    def test_what_is_read_now_stands_over_what_the_build_began_with(self):
        world = World(labels=["agent:engineer"])
        assert world.after_build(seen="true")[0] == 0
        assert world.pulls[629]["draft"] is False

    @pytest.mark.parametrize("labels", [(cbm.LABEL,), LINEAR_DOWN])
    def test_no_open_pull_request_does_nothing_and_passes(self, labels):
        for world in (World(labels=labels, opened=False),
                      World(labels=labels, state="MERGED"),
                      World(labels=labels, branch=f"agent/{CARD}1-another-card"),
                      World(labels=labels, branch=f"repair/{CARD}-red-main")):
            assert world.after_build()[0] == 0
            assert world.undos() == [] and world.comments == []

    def test_a_second_run_changes_and_says_nothing_more(self):
        world = World()
        world.after_build()
        assert world.after_build()[0] == 0
        assert len(world.undos()) == 1 and len(world.comments) == 1

    def test_the_comment_fits_both_kinds_of_check_and_names_the_way_out(self):
        world = World()
        world.after_build()
        [said] = world.comments
        for words in ("draft", "hands-on check", "someone outside reads it",
                      "ready for review", "releases it to review and merge"):
            assert words in said, said
        # The sweep reads a comment that opens any other way as a person's.
        assert said.startswith("🧹 ")

    def test_another_pull_requests_comment_is_not_this_ones(self):
        world = World()
        world.comments = [cbm.waiting_note(62), cbm.waiting_note(6290)]
        world.after_build()
        assert len(_waiting(world)) == 1


class TestAfterTheBuildNeverPassesSilently:
    @staticmethod
    def _red_and_said(world, *words):
        code, log = world.after_build()
        assert code == 1
        [said] = world.comments
        assert "merge gate is holding" in said
        for word in words:
            assert word in said, said
        assert "::error" in log
        return log

    def test_a_label_and_a_last_sight_that_cannot_be_read(self):
        world = World(labels=LINEAR_DOWN)
        world.thread_answer = (1, "", "HTTP 503\n")
        self._red_and_said(world, "labels", "could not be read", "HTTP 503")

    def test_a_draft_github_refuses(self):
        world = World()
        world.undo_rc = 1
        self._red_and_said(world, "PR #629", "HTTP 403")

    def test_a_draft_that_does_not_read_back(self):
        world = World()
        world.undo_takes = False
        self._red_and_said(world, "PR #629", "does not read back")

    def test_a_timeline_that_cannot_be_read(self):
        world = World()
        world.timeline = (1, "", "HTTP 502\n")
        self._red_and_said(world, "PR #629")

    @pytest.mark.parametrize("labels", [(cbm.LABEL,), LINEAR_DOWN])
    def test_a_listing_that_cannot_be_read(self, labels):
        world = World(labels=labels)
        world.listing_rc = 1
        self._red_and_said(world, "open pull requests")

    def test_a_listing_cut_at_its_limit_is_not_none(self, monkeypatch):
        monkeypatch.setattr(cbm, "LIST_LIMIT", 1)
        self._red_and_said(World(), "open pull requests")

    @pytest.mark.parametrize("refusal, words", [
        (linear_ops.LinearError("HTTP 500: a private title"), "HTTP 500"),
        ("the comment limit", "the comment limit")])
    def test_a_comment_linear_refuses_is_said_in_the_failed_runs_log(self, refusal, words):
        world = World()
        world.undo_rc, world.comment_fails = 1, refusal
        code, log = world.after_build()
        assert code == 1 and world.comments == []
        assert "Linear refused the comment" in log and words in log
        assert "private title" not in log
        assert "HTTP 403" in log

    def test_a_refused_waiting_comment_does_not_undo_the_draft(self):
        world = World()
        world.comment_fails = linear_ops.LinearError("Linear said 500")
        code, log = world.after_build()
        assert code == 0 and world.pulls[629]["draft"] is True
        assert "was not told" in log


# ── agent-task.yml ─────────────────────────────────────────────────────────────
def _steps():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]["execute"]["steps"]


def _named(name):
    found = [(i, s) for i, s in enumerate(_steps()) if s.get("name") == name]
    assert len(found) == 1, name
    return found[0]


STEP = "Keep a card marked for a check a draft"


class TestTheStepsPlace:
    def test_it_sits_after_push_rescue_and_before_the_gate_on_the_agents_result(self):
        assert _named("Push rescue")[0] < _named(STEP)[0] < _named("Gate on agent result")[0]
        assert _named(STEP)[0] == _named("Push rescue")[0] + 1, "right after it"

    def test_it_runs_when_the_build_failed_or_was_stopped(self):
        step = _named(STEP)[1]
        assert step["if"] == ("always() && steps.gate.outputs.bounced != 'true' "
                              "&& steps.dedupe.outputs.skip != 'true'")

    def test_its_failure_fails_the_run(self):
        assert "continue-on-error" not in _named(STEP)[1]
        assert "|| true" not in _named(STEP)[1]["run"]

    def test_it_spends_the_rescues_fresh_credential_not_the_builders(self):
        env = _named(STEP)[1]["env"]
        assert env["GH_TOKEN"] == ("${{ steps.pushtoken.outputs.token "
                                   "|| steps.pushtoken2.outputs.token }}")
        for key in ("LINEAR_API_KEY", "LINEAR_API_KEY_FALLBACK"):
            assert env[key] == _named("Report result to Linear")[1]["env"][key]
        # The label is read live: a person may have put it on during the build.
        assert "BUREAU_CARD_SNAPSHOT" not in env

    def test_what_it_runs(self):
        run = " ".join(_named(STEP)[1]["run"].replace("\\\n", " ").split())
        assert run == ("python3 .bureau-pipeline/scripts/check_before_merge.py after-build "
                       '--card "$CARD" --repo "$REPO" --seen-at-start "$SEEN_AT_START"')
        assert _named(STEP)[1]["env"]["SEEN_AT_START"] == (
            "${{ steps.hands_on.outputs.prompt != '' }}")

    def test_a_pull_request_push_rescue_opens_ready_ends_as_a_draft(self, tmp_path):
        """The two steps in the workflow's order, on a real branch no one pushed."""
        def git(*args, cwd):
            subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.invalid",
                            *args], cwd=cwd, check=True, capture_output=True)

        git("init", "--bare", "-q", "-b", "main", "origin.git", cwd=tmp_path)
        git("clone", "-q", "origin.git", "work", cwd=tmp_path)
        work = tmp_path / "work"
        git("commit", "-q", "--allow-empty", "-m", "base", cwd=work)
        git("push", "-q", "origin", "HEAD:main", cwd=work)
        git("checkout", "-q", "-b", BRANCH, cwd=work)
        git("commit", "-q", "--allow-empty", "-m", "the work", cwd=work)
        world = World(opened=False)

        def run(argv, *, cwd=None, env=None):
            if argv[0] == "gh":
                return world.gh(argv)
            return push_rescue._subprocess_run(argv, cwd=cwd, env=env)

        delivered = push_rescue.rescue(CARD, REPO, "t", workdir=str(work), run=run,
                                       stop_notes=(), log=lambda _m: None)
        assert delivered.pr_opened and world.pulls[629]["draft"] is False, vars(delivered)
        assert world.after_build()[0] == 0
        assert world.pulls[629]["draft"] is True


class TestThePrompt:
    ASK = "${{ steps.hands_on.outputs.prompt }}"

    def _told(self, labels):
        said = io.StringIO()
        with World(labels=labels).live(), redirect_stdout(said), redirect_stderr(io.StringIO()):
            with patch.dict(os.environ, {"BUREAU_CARD_SNAPSHOT": ""}):
                assert cbm.main(["prompt", CARD]) == 0
        [line] = said.getvalue().splitlines()
        return line.removeprefix("prompt=")

    def test_a_labeled_cards_builder_is_told_to_open_a_draft(self):
        told = self._told((cbm.LABEL,))
        assert "gh pr create --draft" in told and "leave it a draft" in told

    @pytest.mark.parametrize("labels", [("agent:engineer",), LINEAR_DOWN])
    def test_any_other_cards_builder_is_told_nothing(self, labels):
        assert self._told(labels) == ""

    def test_the_snapshot_answers_where_there_is_one(self, tmp_path):
        snap = tmp_path / "snap.json"
        snap.write_text(json.dumps({
            "schema": "agent-task-snapshot/1", "identifier": CARD, "comments": [],
            "issue": {"labels": {"nodes": [{"name": cbm.LABEL}]}}}))
        with patch.dict(os.environ, {"BUREAU_CARD_SNAPSHOT": str(snap)}), \
                patch.object(linear_ops, "gql", side_effect=AssertionError("a request")):
            assert "--draft" in cbm.prompt(CARD)

    def test_step_five_of_every_attempts_prompt_carries_it_and_nothing_else_moved(self):
        prompts = [s["with"]["prompt"] for s in _steps()
                   if s.get("name", "").startswith("Implement card")]
        assert len(prompts) == 5
        for prompt in prompts:
            five = prompt.split("\n5. ", 1)[1].split("\n6. ", 1)[0]
            assert five.endswith("GH_TOKEN is already in your env." + self.ASK), five
            assert prompt.count(self.ASK) == 1
            # An unlabeled card's prompt is today's, to the character.
            assert "draft" not in prompt.replace(self.ASK, "")

    def test_the_step_that_reads_it_comes_first_and_stops_no_build(self):
        at, step = _named("Read whether a person must check this first")
        assert step["id"] == "hands_on"
        assert at < _named("Implement card")[0]
        assert step["if"] == _named("Implement card")[1]["if"]
        assert step["continue-on-error"] is True

    def test_the_step_writes_the_line_and_only_the_line(self, tmp_path):
        script = _named("Read whether a person must check this first")[1]["run"]
        fake = tmp_path / ".bureau-pipeline" / "scripts"
        fake.mkdir(parents=True)
        (fake / "check_before_merge.py").write_text(
            "print('linear-budget: 1'); print('prompt=open a draft')")
        out = tmp_path / "out"
        subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, check=True,
                       env={**os.environ, "GITHUB_OUTPUT": str(out), "CARD": CARD})
        # The space is step 5's own: the sentence follows it on the same line.
        assert out.read_text() == "prompt= open a draft\n"


# ── the words people read ──────────────────────────────────────────────────────
class TestTheDocuments:
    def test_card_quality_describes_it_in_its_labels_list(self):
        text = (ROOT / "standards" / "card-quality.md").read_text(encoding="utf-8")
        labels = text.split("- **Labels:**", 1)[1].split("\n## ", 1)[0]
        entry = labels.split(f"- **`{cbm.LABEL}`**", 1)[1]
        assert "\n\n" not in entry.strip(), "one short paragraph"
        said = " ".join(entry.split())
        for words in ("draft", "a person", "no agent", "ready for review", "label off"):
            assert words in said, words

    def test_the_readme_names_it_where_it_says_which_drafts_the_sweep_picks_up(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        [passage] = [p for p in text.split("\n\n") if "a draft nobody owns" in p]
        assert f"`{cbm.LABEL}`" in passage

