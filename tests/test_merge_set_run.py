"""How a set is made, tested, landed and taken apart (DRE-12939).

`scripts/merge_set_run.py` makes every GitHub call a set needs. These tests run
it against `Hub`, a stand-in that keeps branches, commits and pull requests
between calls and records every write in order.

`Hub` marks a pull request as merged when `main` reaches a commit that holds its
head. That is what we expect of GitHub and not proof of it: a trial in a sandbox
repo proves it, and `test_a_member_github_did_not_mark_keeps_its_branch` is what
happens if it ever doesn't.
"""
from __future__ import annotations

import base64
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import merge_set_run as run  # noqa: E402
import merge_slot  # noqa: E402

REPO, QA = "acme/shop", "qa-bot[bot]"
ON = {"require_current_main": True, "merge_sets": 4}
NOW = datetime(2026, 12, 24, 3, 0, tzinfo=timezone.utc)
GREEN = [{"name": "CI", "status": "completed", "conclusion": "success"}]
RED = [{"name": "CI", "status": "completed", "conclusion": "failure"},
       {"name": "Lint", "status": "completed", "conclusion": "success"}]
RUNNING = [{"name": "CI", "status": "in_progress", "conclusion": None}]
#: The two checks GitHub has on a card's pull request and never on a set, as the sandbox's own
#: pull requests show them. The critic's is posted by the worker App, outside any workflow run.
#: The Verifier's is a job that runs on `agent/` branches only.
REVIEWED = {"name": "QA critic review", "status": "completed", "conclusion": "success",
            "app": {"slug": "agent-bureau-bot"}, "check_suite": {"id": 7000}}
VERIFIED = {"name": "call / verify", "status": "completed", "conclusion": "success",
            "app": {"slug": "github-actions"}, "check_suite": {"id": 7001}}
VERIFY_RUN = {"id": 1, "check_suite_id": 7001, "path": ".github/workflows/verify.yml",
              "event": "pull_request", "status": "completed", "conclusion": "success"}
MEMBER = [*GREEN, REVIEWED, VERIFIED]


class Hub:
    """GitHub, as far as a set needs it."""

    def __init__(self):
        self.count = 0
        self.commits, self.refs, self.pulls = {}, {}, {}
        self.files, self.notes, self.checks = {}, {}, {}
        self.runs: list | None = [VERIFY_RUN]
        self.conflicts, self.broken, self.writes = set(), set(), []
        self.unmarked: set = set()
        self.edited: dict = {}  # a comment's id, and when it was edited
        self.locked = False  # `main` takes a change only through a pull request
        self.refs["main"] = self.commit([], "start")

    def commit(self, parents, message):
        self.count += 1
        made = f"{self.count:040x}"
        self.commits[made] = {"sha": made, "message": message,
                              "parents": [{"sha": p} for p in parents]}
        return made

    def pull(self, number, *paths, branch=None, waiting=True, draft=False, body="", author="a"):
        branch = branch or f"agent/DRE-{number}-x"
        head = self.commit([self.refs["main"]], f"work {number}")
        self.refs[branch] = head
        self.pulls[number] = {
            "number": number, "node_id": f"PR_{number}",
            "state": "open", "draft": draft, "merged": False, "body": body,
            "title": f"feat: {number}", "user": {"login": author},
            "changed_files": len(paths or (1,)), "created_at": "2026-12-24T02:00:00Z",
            "head": {"sha": head, "ref": branch, "repo": {"full_name": REPO}},
            "base": {"ref": "main"}}
        self.files[number] = [{"filename": p} for p in (paths or (f"src/{number}.py",))]
        self.notes[number], self.checks[head] = [], MEMBER
        if waiting:
            self.say(number, merge_slot.waiting_note(head, 1))
        return head

    def say(self, number, body, login=QA):
        self.count += 1
        at = f"2026-12-24T02:{self.count % 60:02d}:00Z"
        self.notes[number].append({"id": self.count, "node_id": f"IC_{self.count}", "body": body,
                                   "user": {"login": login}, "created_at": at, "updated_at": at})

    def said(self, number, opener):
        return [c["body"] for c in self.notes[number] if c["body"].startswith(opener)]

    def holds(self, tip, wanted):
        seen, line = set(), [tip]
        while line:
            at = line.pop()
            if at == wanted:
                return True
            if at not in seen:
                seen.add(at)
                line += [p["sha"] for p in self.commits[at]["parents"]]
        return False

    # -- the calls ---------------------------------------------------------
    def get(self, path):
        path = path.removeprefix(f"repos/{REPO}/")
        if any(b in path for b in self.broken):
            raise run.GitHubError(500, f"GET {path}")
        name, _, query = path.partition("?")
        first = "page=1" in query or "page=" not in query
        if name == "pulls":
            return [p for p in self.pulls.values() if p["state"] == "open"] if first else []
        parts = name.split("/")
        if parts[0] == "pulls" and parts[-1] == "files":
            return self.files[int(parts[1])] if first else []
        if parts[0] == "pulls":
            return self.pulls[int(parts[1])]
        if parts[0] == "issues":
            return self.notes[int(parts[1])] if first else []
        if name.startswith("git/ref/heads/"):
            return {"object": {"sha": self.refs[name.removeprefix("git/ref/heads/")]}}
        if name.startswith("git/matching-refs/heads/"):
            start = name.removeprefix("git/matching-refs/heads/")
            return [{"ref": f"refs/heads/{b}", "object": {"sha": s}}
                    for b, s in self.refs.items() if b.startswith(start)]
        if name.startswith("git/commits/"):
            return self.commits[parts[-1]]
        if parts[0] == "compare":
            old, new = parts[1].split("...")
            return {"status": "identical" if old == new
                    else "ahead" if self.holds(new, old) else "diverged"}
        if parts[0] == "commits":
            return {"check_runs": self.checks.get(parts[1], RUNNING) if first else []}
        if name == "actions/runs":
            if self.runs is None:
                raise run.GitHubError(403, "runs")
            return {"workflow_runs": self.runs}
        raise AssertionError(f"GET {path}")

    def send(self, method, path, body):
        path = path.removeprefix(f"repos/{REPO}/")
        if any(b == f"{method} {path}" for b in self.broken):
            raise run.GitHubError(502, path)
        if (method, path) == ("POST", "graphql") and "markPullRequestReadyForReview" in body["query"]:
            self.writes.append((method, "ready", body["variables"]))
            [one] = [p for p in self.pulls.values() if p["node_id"] == body["variables"]["id"]]
            if not one["draft"]:
                return {"errors": [{"message": "Pull request is not a draft"}]}
            one["draft"] = False
            return {"data": {"markPullRequestReadyForReview": {"pullRequest": {"isDraft": False}}}}
        if (method, path) == ("POST", "graphql"):  # a read: when each comment was edited
            assert "lastEditedAt" in body["query"]
            known = {c["node_id"] for notes in self.notes.values() for c in notes}
            return {"data": {"nodes": [
                ({"id": i} if self.edited.get(i) == "unread" else
                 {"id": i, "lastEditedAt": self.edited.get(i)}) if i in known else None
                for i in body["variables"]["ids"]]}}
        self.writes.append((method, path, body))
        if (method, path) == ("POST", "git/refs"):
            name = body["ref"].removeprefix("refs/heads/")
            if name in self.refs:
                raise run.GitHubError(422, "Reference already exists")
            self.refs[name] = body["sha"]
            return {}
        if (method, path) == ("POST", "merges"):
            if body["head"] in self.conflicts:
                raise run.GitHubError(409, "Merge conflict")
            made = self.commit([self.refs[body["base"]], body["head"]], body["commit_message"])
            self.refs[body["base"]] = made
            return {"sha": made, "parents": self.commits[made]["parents"]}
        if (method, path) == ("POST", "pulls"):
            number = 9000 + len(self.pulls)
            self.pulls[number] = {
                "number": number, "node_id": f"PR_{number}",
                "state": "open", "draft": body["draft"], "merged": False,
                "body": body["body"], "title": body["title"], "user": {"login": QA},
                "changed_files": 1, "created_at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "head": {"sha": self.refs[body["head"]], "ref": body["head"],
                         "repo": {"full_name": REPO}}, "base": {"ref": body["base"]}}
            self.notes[number], self.files[number] = [], [{"filename": "x"}]
            return self.pulls[number]
        if method == "PATCH" and path.startswith("pulls/"):
            self.pulls[int(path.split("/")[1])].update(body)
            return {}
        if method == "PATCH" and path == "git/refs/heads/main":
            assert body["force"] is False
            if self.locked:
                raise run.GitHubError(422, "main: Changes must be made through a pull request.")
            if not self.holds(body["sha"], self.refs["main"]):
                raise run.GitHubError(422, "Update is not a fast forward")
            return self.main_is(body["sha"])
        if method == "PUT" and path.startswith("pulls/") and path.endswith("/merge"):
            one = self.pulls[int(path.split("/")[1])]
            if one["draft"]:
                raise run.GitHubError(405, "Pull Request is still a draft")
            if one["head"]["sha"] != body["sha"]:
                raise run.GitHubError(409, "Head branch was modified. Review and try the merge again.")
            assert body["merge_method"] == "merge"
            made = self.commit([self.refs["main"], body["sha"]],
                               f"{body['commit_title']}\n\n{body['commit_message']}")
            self.main_is(made)
            return {"sha": made, "merged": True}
        if method == "DELETE" and path.startswith("git/refs/heads/"):
            gone = path.removeprefix("git/refs/heads/")
            del self.refs[gone]
            for p in self.pulls.values():  # GitHub closes the pull request of a deleted branch
                if p["head"]["ref"] == gone:
                    p["state"] = "closed"
            return {}
        if method == "POST" and path.startswith("issues/"):
            self.say(int(path.split("/")[1]), body["body"])
            return self.notes[int(path.split("/")[1])][-1]
        raise AssertionError(f"{method} {path}")

    def main_is(self, sha):
        self.refs["main"] = sha
        for n, p in self.pulls.items():
            if p["state"] == "open" and n not in self.unmarked \
                    and self.holds(sha, p["head"]["sha"]):
                p.update(state="closed", merged=True)
        return {}

    def wrote(self, method, path):
        return [b for m, p, b in self.writes if (m, p) == (method, path)]


class Gate:
    """The gate's own script, asked about one member at a time."""

    def __init__(self):
        self.answers, self.checked, self.finished, self.released = {}, [], [], []
        self.holding, self.early, self.facts = True, set(), {}

    def check(self, number):
        self.checked.append(number)
        return self.answers.get(number, "merge")

    def release(self, number):
        assert not self.finished, "the slot goes back before anything slow"
        self.released.append(number)

    def finish(self, number, facts=None):
        self.finished.append(number)
        self.facts[number] = facts

    def skipped(self, number):
        return number in self.early

    def holds(self, number, head):
        return self.holding


@pytest.fixture
def hub():
    return Hub()


@pytest.fixture
def gate():
    return Gate()


def sets(hub, gate, declaration=None, clear=lambda number, head: True, now=NOW):
    return run.Sets(repo=REPO, base="main", qa_login=QA, declaration=declaration or ON,
                    github=hub, gate=gate, clear=clear, now=lambda: now, pause=lambda s: None)


def form(hub, gate, leader=9, **kw):
    return sets(hub, gate, **kw).form(leader, hub.pulls[leader]["head"]["sha"])


def formed(hub, gate, *others, leader=9):
    hub.pull(leader)
    for n in others:
        hub.pull(n)
    answer = form(hub, gate, leader)
    assert answer["set"] == "formed", answer
    hub.writes.clear()
    return answer["pull"], hub.pulls[answer["pull"]]["head"]["sha"]


# ---------------------------------------------------------------------------
# Making one
# ---------------------------------------------------------------------------

def test_the_waiting_join_the_leader_on_one_branch_and_one_draft(hub, gate):
    heads = {n: hub.pull(n) for n in (9, 3, 7)}
    start = hub.refs["main"]
    answer = form(hub, gate)
    assert answer == {"set": "formed", "pull": answer["pull"], "members": [9, 3, 7], "tip": start}
    made = hub.pulls[answer["pull"]]
    assert made["draft"] is True and made["head"]["ref"] == "bot/merge-set"
    assert [m["head"] for m in hub.wrote("POST", "merges")] == [heads[n] for n in (9, 3, 7)]
    assert hub.wrote("POST", "merges")[1]["commit_message"].startswith(
        "Merge pull request #3 from acme/agent/DRE-3-x\n\n")
    assert hub.refs["main"] == start, "nothing reaches main while it is only made"
    for n, head in heads.items():
        assert f"| #{n} | `{head}` |" in made["body"]


def test_a_leader_that_moved_on_makes_no_set(hub, gate):
    asked = hub.pull(9)
    hub.pull(3)
    head = hub.pulls[9]["head"]["sha"] = hub.commit([asked], "more")
    hub.checks[head] = GREEN
    answer = sets(hub, gate).form(9, asked)
    assert answer["set"] == "none" and asked in answer["reason"]
    assert hub.writes == []


def test_the_line_is_by_who_has_waited_longest(hub, gate):
    hub.pull(9)
    hub.pull(3)
    hub.pull(7)
    hub.notes[3][0]["created_at"] = "2026-12-24T02:59:00Z"
    assert form(hub, gate)["members"] == [9, 7, 3]


@pytest.mark.parametrize("change", ["no note", "old note", "a person's note", "draft",
                                    "another base", "a fork"])
def test_only_one_the_gate_is_ready_to_merge_is_invited(hub, gate, change):
    hub.pull(9)
    hub.pull(3, waiting=change not in ("no note", "a person's note"), draft=change == "draft")
    if change == "old note":
        hub.pulls[3]["head"]["sha"] = hub.commit([], "newer work")
    if change == "a person's note":
        hub.say(3, merge_slot.waiting_note(hub.pulls[3]["head"]["sha"], 1), login="someone")
    if change == "another base":
        hub.pulls[3]["base"]["ref"] = "agent/DRE-1-x"
    if change == "a fork":
        hub.pulls[3]["head"]["repo"] = {"full_name": "other/shop"}
    hub.pull(7)
    gate.answers[3] = "wait"
    assert form(hub, gate)["members"] == [9, 7]
    if change in ("draft", "another base", "a fork"):
        assert gate.checked == [], "it isn't even asked about"


def test_a_persons_note_gives_no_place_in_the_line(hub, gate):
    hub.pull(9)
    hub.pull(3, waiting=False)
    hub.say(3, merge_slot.waiting_note(hub.pulls[3]["head"]["sha"], 1), login="someone")
    hub.pull(7)
    assert form(hub, gate)["members"] == [9, 7, 3]
    assert gate.checked == [3], "the gate decides, not the note"


def test_a_leader_alone_writes_nothing(hub, gate):
    hub.pull(9)
    assert form(hub, gate)["set"] == "none"
    assert hub.writes == []


def test_switched_off_reads_and_writes_nothing(hub, gate):
    hub.pull(9)
    hub.pull(3)
    hub.get = lambda path: pytest.fail("read " + path)
    assert form(hub, gate, declaration={"require_current_main": True})["set"] == "none"
    assert hub.writes == []


def test_a_conflict_leaves_that_one_out(hub, gate):
    hub.pull(9)
    hub.conflicts.add(hub.pull(3))
    hub.pull(7)
    answer = form(hub, gate)
    assert answer["members"] == [9, 7]
    assert "#3" not in hub.pulls[answer["pull"]]["body"]


def test_the_one_left_out_is_told_once_at_that_commit(hub, gate):
    hub.pull(9)
    head = hub.pull(3)
    hub.conflicts.add(head)
    hub.pull(7)
    first = form(hub, gate)
    [note] = hub.said(3, run.LEFT_OUT)
    assert note.startswith(f"{run.LEFT_OUT}{head}\n") and "#9" in note
    assert not hub.said(9, run.LEFT_OUT) and not hub.said(7, run.LEFT_OUT)
    hub.send("PATCH", f"pulls/{first['pull']}", {"state": "closed"})
    del hub.refs["bot/merge-set"]
    assert form(hub, gate)["members"] == [9, 7]
    assert len(hub.said(3, run.LEFT_OUT)) == 1


def test_a_first_one_that_conflicts_hands_the_lead_to_the_next(hub, gate):
    """The next one makes the set itself, once it holds the slot."""
    head = hub.pull(9)
    hub.conflicts.add(head)
    hub.pull(3)
    hub.pull(7)
    answer = form(hub, gate)
    assert answer["set"] == "none" and "#9" in answer["reason"]
    assert answer["nudge"] == 3, "the one that has waited longest"
    assert "bot/merge-set" not in hub.refs and not hub.wrote("POST", "pulls")
    [note] = hub.said(9, run.LEFT_OUT)
    assert "`main`" in note
    assert not hub.said(3, run.LEFT_OUT) and not hub.said(7, run.LEFT_OUT)
    assert form(hub, gate, leader=3)["members"] == [3, 7]


def test_one_that_is_ready_and_has_not_asked_joins(hub, gate):
    """Four marked ready together: the first is asked, the others have no note yet."""
    hub.pull(9, waiting=False)
    for n in (3, 5, 7):
        hub.pull(n, waiting=False)
    assert form(hub, gate)["members"] == [9, 3, 5, 7]
    assert gate.checked == [3, 5, 7], "the gate decides on each, never on the leader again"


def test_those_that_wait_come_before_those_that_have_not_asked(hub, gate):
    hub.pull(9)
    hub.pull(3, waiting=False)
    hub.pull(7)
    assert form(hub, gate, declaration={**ON, "merge_sets": 2})["members"] == [9, 7]
    assert gate.checked == [], "a full set asks about no other"


@pytest.mark.parametrize("says", ["wait", "hold", "fix", ""])
def test_one_the_gate_would_not_merge_does_not_join(hub, gate, says):
    hub.pull(9)
    hub.pull(3, waiting=False)
    hub.pull(5, waiting=False)
    gate.answers[3] = says
    assert form(hub, gate)["members"] == [9, 5]


def test_the_limits_are_the_same_for_one_that_has_not_asked(hub, gate):
    hub.pull(9, "src/a.py")
    hub.pull(3, waiting=False, draft=True)
    hub.pull(4, "src/a.py", waiting=False)
    hub.pull(5, waiting=False, branch="repair/DRE-5-x")
    hub.pull(6, "migrations/2.sql", waiting=False)
    hub.pull(7, waiting=False)
    hub.checks[hub.pulls[7]["head"]["sha"]] = RUNNING
    hub.pull(8, waiting=False)
    hub.say(8, run.ALONE + hub.pulls[8]["head"]["sha"])
    assert form(hub, gate)["set"] == "none"
    assert gate.checked == []


def test_only_so_many_are_asked_about(hub, gate):
    hub.pull(9)
    for n in range(20, 40):
        hub.pull(n, waiting=False)
        gate.answers[n] = "wait"
    assert form(hub, gate)["set"] == "none"
    assert len(gate.checked) == run.MOST_ASKED


def test_a_note_that_does_not_post_stops_no_set(hub, gate):
    hub.pull(9)
    hub.conflicts.add(hub.pull(3))
    hub.pull(7)
    hub.broken.add("POST issues/3/comments")
    assert form(hub, gate)["members"] == [9, 7]


def test_when_only_the_leader_merges_the_branch_goes(hub, gate):
    hub.pull(9)
    hub.conflicts.add(hub.pull(3))
    assert form(hub, gate)["set"] == "none"
    assert "bot/merge-set" not in hub.refs


@pytest.mark.parametrize("blocked, members", [(3, [9, 7]), (9, None)])
def test_a_drawing_main_changed_too_is_never_merged_by_github(hub, gate, blocked, members):
    for n in (9, 3, 7):
        hub.pull(n)
    answer = form(hub, gate, clear=lambda number, head: number != blocked)
    assert answer.get("members") == members


@pytest.mark.parametrize("broken", [
    "pulls?", "pulls/3/files", "issues/3/comments", "git/ref/heads/main",
    "POST merges", "POST pulls", "POST git/refs"])
def test_a_call_that_fails_leaves_no_half_made_set(hub, gate, broken):
    hub.pull(9)
    hub.pull(3)
    hub.broken.add(broken)
    assert form(hub, gate)["set"] == "none"
    assert not [b for b in hub.refs if b.startswith("bot/")]


def test_the_leaders_own_set_is_left_to_finish(hub, gate):
    pull, _ = formed(hub, gate, 3)
    answer = form(hub, gate)
    assert answer == {"set": "testing", "pull": pull}
    assert hub.writes == []


def test_a_set_an_earlier_holder_left_is_cleared_first(hub, gate):
    pull, _ = formed(hub, gate, 3)
    hub.pull(5)
    answer = form(hub, gate, leader=5)
    assert answer["set"] == "formed" and answer["members"] == [5, 9, 3]
    assert hub.pulls[pull]["state"] == "closed"


def test_a_branch_left_with_no_pull_request_is_cleared(hub, gate):
    hub.pull(9)
    hub.pull(3)
    hub.refs["bot/merge-set"] = hub.refs["main"]
    assert form(hub, gate)["set"] == "formed"


def test_a_website_changes_own_line_comes_first(hub, gate):
    line = "What's new: improved, everyone: The page is clearer."
    hub.pull(9)
    hub.pull(3, "website/index.html", body=line + "\n\nmore")
    hub.pull(7, body="What's new: new, everyone: Something else.")
    body = hub.pulls[form(hub, gate)["pull"]]["body"]
    assert body.splitlines()[0] == line
    assert "Something else" not in body


@pytest.mark.parametrize("label", [
    "**What's new:**", "What\u2019s new:", "**What\u2019s new:**", "What's new:",
])
def test_every_way_the_pipeline_reads_that_line_comes_first(hub, gate, label):
    """The pipeline takes the line in bold and with a curly apostrophe, so a member
    written that way is approved. Its set must open with the line too."""
    said = "improved, everyone: The page is clearer. It loads sooner. (open: /help)"
    hub.pull(9)
    hub.pull(3, "docs/help/page.md", body=f"{label} {said}\r\n\r\nmore")
    body = hub.pulls[form(hub, gate)["pull"]]["body"]
    assert body.splitlines()[0] == f"What's new: {said}"


@pytest.mark.parametrize("said", [
    "", "What's new: none", "**What's new:** none", "What's new: a line that does not fit",
])
def test_with_no_line_the_pipeline_reads_the_set_opens_with_its_own_words(hub, gate, said):
    hub.pull(9)
    hub.pull(3, "website/index.html", body=said)
    body = hub.pulls[form(hub, gate)["pull"]]["body"]
    assert body.startswith("The merge gate is testing these 2 pull requests together")


def test_it_names_who_approved_each_one(hub, gate):
    head = hub.pull(9)
    hub.pull(3)
    hub.say(9, f"🔎 QA Critic — VERDICT: APPROVE @{head}")
    body = hub.pulls[form(hub, gate)["pull"]]["body"]
    assert f"| #9 | `{head}` | {QA} |" in body
    assert "not reviewed yet" in body


# ---------------------------------------------------------------------------
# Landing it
# ---------------------------------------------------------------------------

def land(hub, gate, pull, **kw):
    return sets(hub, gate, **kw).land(pull)


def test_green_moves_main_to_exactly_what_was_tested(hub, gate):
    pull, tip = formed(hub, gate, 3, 7)
    hub.checks[tip] = GREEN
    answer = land(hub, gate, pull)
    assert answer == {"set": "landed", "sha": tip, "members": [9, 3, 7]}
    assert gate.released == [9]
    assert hub.refs["main"] == tip
    assert hub.wrote("PATCH", "git/refs/heads/main") == [{"sha": tip, "force": False}]
    assert all(hub.pulls[n]["merged"] for n in (9, 3, 7, pull))
    assert gate.checked == [9, 3, 7] and gate.finished == [9, 3, 7]
    assert gate.facts == {9: None, 3: None, 7: None}, "what each check left is still there"
    assert "bot/merge-set" not in hub.refs


# -- where `main` takes a change only through a pull request (DRE-13521) -----

def locked(hub, gate, *others):
    pull, tip = formed(hub, gate, *others)
    hub.checks[tip], hub.locked = GREEN, True
    return pull, tip, hub.refs["main"]


def test_on_a_locked_main_it_lands_through_its_own_pull_request(hub, gate):
    pull, tip, start = locked(hub, gate, 3, 7)
    answer = land(hub, gate, pull)
    assert answer == {"set": "landed", "sha": tip, "members": [9, 3, 7]}
    made = hub.commits[hub.refs["main"]]
    assert [p["sha"] for p in made["parents"]] == [start, tip]
    [sent] = hub.wrote("PUT", f"pulls/{pull}/merge")
    assert (sent["sha"], sent["merge_method"]) == (tip, "merge"), "only the tested commit"
    assert made["message"].startswith(f"Merge pull request #{pull} from acme/bot/merge-set\n\n")
    assert "Merge set: #9, #3, #7" in made["message"]
    assert all(hub.pulls[n]["merged"] for n in (9, 3, 7, pull))
    assert gate.released == [9] and gate.finished == [9, 3, 7]
    assert "bot/merge-set" not in hub.refs
    assert land(hub, gate, pull)["set"] == "none" and gate.finished == [9, 3, 7]


def test_the_direct_move_is_tried_first_and_nothing_else_follows_it(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    land(hub, gate, pull)
    assert hub.wrote("PUT", f"pulls/{pull}/merge") == [] and hub.wrote("POST", "ready") == []


class Renamed:
    """The same Hub for a project whose main branch is `team/main`."""

    def __init__(self, hub):
        self.hub, self.asked = hub, []

    def _path(self, path):
        self.asked.append(path)
        assert "heads/main" not in path, path
        return path.replace("heads/team/main", "heads/main")

    def get(self, path):
        return self.hub.get(self._path(path))

    def send(self, method, path, body):
        if (body or {}).get("base") == "team/main" and path.endswith("/merges"):
            raise AssertionError("a member is merged onto the set's branch, never main")
        answer = self.hub.send(method, self._path(path), body)
        return answer


def test_it_lands_where_the_main_branch_has_another_name(hub, gate):
    for n in (9, 3):
        hub.pull(n)
        hub.pulls[n]["base"]["ref"] = "team/main"
    hub.locked, github = True, Renamed(hub)
    other = run.Sets(repo=REPO, base="team/main", qa_login=QA, declaration=ON, github=github,
                     gate=gate, clear=lambda number, head: True, now=lambda: NOW,
                     pause=lambda s: None)
    answer = other.form(9, hub.pulls[9]["head"]["sha"])
    pull = answer["pull"]
    tip = hub.pulls[pull]["head"]["sha"]
    hub.checks[tip] = GREEN
    assert hub.pulls[pull]["base"]["ref"] == "team/main"
    assert other.land(pull)["set"] == "landed" and gate.finished == [9, 3]
    assert any("heads/team/main" in path for path in github.asked)


@pytest.mark.parametrize("step", ["ready", "merge"])
def test_refused_that_way_too_it_is_dropped_and_they_go_one_by_one(hub, gate, step):
    pull, _, start = locked(hub, gate, 3)
    send = hub.send

    def refuse(method, path, body):
        if (step == "merge" and method == "PUT") or (
                step == "ready" and "markPullRequestReady" in str(body)):
            raise run.GitHubError(405, "At least 1 approving review is required.")
        return send(method, path, body)
    hub.send = refuse
    answer = land(hub, gate, pull)
    assert (answer["set"], answer["nudge"]) == ("dropped", 9)
    assert "At least 1 approving review is required." in answer["reason"]
    assert hub.refs["main"] == start and gate.finished == [] and gate.released == []
    assert hub.pulls[pull]["state"] == "closed" and "bot/merge-set" not in hub.refs
    for number in (9, 3):
        [note] = hub.said(number, run.ALONE)
        assert "At least 1 approving review is required." in str(note)
        assert not hub.said(number, run.DROPPED)
    for leader in (9, 3):
        assert form(hub, gate, leader)["set"] == "none", "it would only be refused again"


def test_a_note_that_does_not_post_stops_no_other(hub, gate):
    pull, _, _ = locked(hub, gate, 3)
    send, lost = hub.send, []

    def refuse(method, path, body):
        if method == "PUT":
            raise run.GitHubError(422, "At least 1 approving review is required.")
        if "issues/9/comments" in path and run.ALONE in str(body):
            lost.append(path)
            raise run.GitHubError(502, "Bad gateway")
        return send(method, path, body)
    hub.send = refuse
    assert land(hub, gate, pull)["set"] == "dropped" and lost
    assert hub.pulls[pull]["state"] == "closed" and "bot/merge-set" not in hub.refs
    assert hub.said(3, run.ALONE) and not hub.said(3, run.DROPPED)
    assert hub.said(9, run.DROPPED), "it hears it the other way"


def test_no_answer_to_the_merge_sends_only_the_leader_alone(hub, gate):
    pull, _, _ = locked(hub, gate, 3)
    send = hub.send

    def silent(method, path, body):
        if method == "PUT":
            raise run.GitHubError(502, "Bad gateway")
        return send(method, path, body)
    hub.send = silent
    assert land(hub, gate, pull)["set"] == "dropped"
    assert hub.said(9, run.ALONE) and hub.said(3, run.DROPPED) and not hub.said(3, run.ALONE)


def test_all_of_githubs_refusal_is_kept_and_none_of_ghs_hint():
    said = ("gh: Repository rule violations found\n\nRequired status check \"parts\" is "
            "expected.\n\n (HTTP 405)\nhint: made up\nmore of the hint\n")
    done = mock.Mock(returncode=1, stdout="", stderr=said)
    with mock.patch.object(run.subprocess, "run", return_value=done):
        with pytest.raises(run.GitHubError) as e:
            run.GitHub().get("repos/o/r/x")
    assert e.value.status == 405
    assert str(e.value) == ("repos/o/r/x failed: Repository rule violations found Required "
                            "status check \"parts\" is expected. (HTTP 405)")


def test_a_canceled_check_drops_the_set_and_marks_nobody(hub, gate):
    pull, tip = formed(hub, gate, 3, 7)
    canceled = [{**GREEN[0], "name": "unit", "conclusion": "cancelled"}]
    hub.checks[tip] = GREEN + canceled
    answer = land(hub, gate, pull)
    assert answer["set"] == "dropped"
    assert "`unit` was canceled and none failed" in answer["reason"]
    for number in (9, 3, 7):
        assert hub.said(number, run.DROPPED) and not hub.said(number, run.ALONE)


def test_a_canceled_check_beside_a_failed_one_is_not_named_as_failed(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN + [{**GREEN[0], "name": "unit", "conclusion": "cancelled"},
                               {**GREEN[0], "name": "lint", "conclusion": "failure"}]
    assert land(hub, gate, pull)["set"] == "split"
    [note] = hub.said(9, run.ALONE)
    assert "failed `lint`." in str(note)


def test_asking_stops_when_forming_has_taken_too_long(hub, gate):
    hub.pull(9)
    for number in (3, 5, 7):
        hub.pull(number, waiting=False)
    at = [NOW]

    def slow(number):
        gate.checked.append(number)
        at[0] += timedelta(seconds=run.FORM_SECONDS)
        return "merge"
    gate.check = slow
    s = sets(hub, gate)
    s.now = lambda: at[0]
    assert s.form(9, hub.pulls[9]["head"]["sha"])["set"] == "formed"
    assert len(gate.checked) == 1, "the set is made of those found in time"


def test_a_check_that_starts_when_it_is_marked_ready_is_waited_for(hub, gate):
    """Where the protection requires such a check, GitHub refuses until it has finished."""
    pull, tip, start = locked(hub, gate, 3)
    send = hub.send

    def starts_one(method, path, body):
        if method == "PUT" and hub.checks[tip] != GREEN:
            raise run.GitHubError(405, "Required status check \"parts\" is expected.")
        answer = send(method, path, body)
        if "markPullRequestReady" in str(body):
            hub.checks[tip] = GREEN + RUNNING
        return answer
    hub.send = starts_one
    assert land(hub, gate, pull)["set"] == "waiting"
    assert hub.refs["main"] == start and hub.pulls[pull]["state"] == "open"
    assert hub.said(9, run.ALONE) == hub.said(3, run.DROPPED) == [] and gate.released == []
    assert land(hub, gate, pull)["set"] == "waiting"
    hub.checks[tip] = GREEN
    assert land(hub, gate, pull)["set"] == "landed" and gate.finished == [9, 3]


def test_a_check_that_never_finishes_ends_the_wait_and_is_named(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN + [{"name": "Parts", "status": "queued", "conclusion": None}]
    late = NOW + timedelta(minutes=run.LONGEST_MINUTES + 1)
    answer = land(hub, gate, pull, now=late)
    assert answer["set"] == "dropped" and answer["nudge"] == 9
    assert answer["reason"].endswith("It was still waiting for `Parts`")
    assert "`Parts`" in str(hub.said(9, run.ALONE)) and "`Parts`" in str(hub.said(3, run.DROPPED))


def test_a_main_that_moves_after_the_refusal_is_never_merged_into(hub, gate):
    pull, tip, _ = locked(hub, gate, 3)
    send = hub.send

    def late(method, path, body):
        answer = send(method, path, body)
        if "markPullRequestReady" in str(body):
            hub.refs["main"] = hub.commit([hub.refs["main"]], "someone else's merge")
        return answer
    hub.send = late
    answer = land(hub, gate, pull)
    assert answer["set"] == "dropped" and not hub.holds(hub.refs["main"], tip)
    assert hub.wrote("PUT", f"pulls/{pull}/merge") == [] and gate.finished == []


def test_a_main_that_moves_in_the_same_moment_is_said_and_its_members_finished(hub, gate):
    """GitHub checks the set's commit and not `main`'s, unless the lock asks for an
    up-to-date branch. The members did merge, so they are finished, and the set says it."""
    pull, tip, _ = locked(hub, gate, 3)
    send = hub.send

    def late(method, path, body):
        if method == "PUT":
            hub.refs["main"] = hub.commit([hub.refs["main"]], "someone else's merge")
        return send(method, path, body)
    hub.send = late
    answer = land(hub, gate, pull)
    assert answer["set"] == "landed" and gate.finished == [9, 3]
    [note] = hub.said(pull, run.BESIDE)
    assert tip in note


def test_a_merge_github_made_but_did_not_confirm_is_finished(hub, gate):
    pull, _, _ = locked(hub, gate, 3)
    send = hub.send

    def lost(method, path, body):
        answer = send(method, path, body)
        if method == "PUT":
            raise run.GitHubError(502, "merge")
        return answer
    hub.send = lost
    assert land(hub, gate, pull)["set"] == "landed" and gate.finished == [9, 3]


def test_a_run_that_stops_before_that_merge_is_tried_again(hub, gate):
    pull, tip, _ = locked(hub, gate, 3)
    send = hub.send

    def end(method, path, body):
        if method == "PUT":
            raise Stopped
        return send(method, path, body)
    hub.send = end
    with pytest.raises(Stopped):
        land(hub, gate, pull)
    assert not hub.pulls[pull]["draft"]
    hub.send = send
    assert land(hub, gate, pull)["set"] == "landed" and hub.holds(hub.refs["main"], tip)
    assert gate.finished == [9, 3] and gate.released == [9]


def test_a_run_that_stops_after_that_merge_is_finished_by_the_next(hub, gate):
    pull, _, _ = locked(hub, gate, 3, 7)
    stopped(hub, gate, pull, 3)
    assert land(hub, gate, pull)["set"] == "landed"
    assert gate.finished == [9, 3, 7] and gate.released == [9]


def test_running_checks_wait_and_write_nothing(hub, gate):
    pull, _ = formed(hub, gate, 3)
    assert land(hub, gate, pull)["set"] == "waiting"
    assert hub.writes == [] and gate.checked == []


def test_a_queued_run_with_no_checks_yet_is_not_green(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    hub.runs = [{"id": 1, "path": "ci.yml", "event": "pull_request", "status": "queued"}]
    assert land(hub, gate, pull)["set"] == "waiting"
    hub.runs = None
    assert land(hub, gate, pull)["set"] == "waiting"
    assert hub.refs["main"] != tip


def test_a_red_check_waits_for_the_others_to_finish(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = RED + RUNNING
    assert land(hub, gate, pull)["set"] == "waiting"


def test_one_that_takes_too_long_is_dropped(hub, gate):
    pull, _ = formed(hub, gate, 3)
    late = NOW + timedelta(minutes=run.LONGEST_MINUTES + 1)
    answer = land(hub, gate, pull, now=late)
    assert answer["set"] == "dropped" and answer["nudge"] == 9
    assert hub.pulls[pull]["state"] == "closed"
    assert form(hub, gate)["set"] == "none", "the leader is tested alone now"


def test_a_leader_asked_again_after_too_long_goes_alone(hub, gate):
    pull, _ = formed(hub, gate, 3)
    late = NOW + timedelta(minutes=run.LONGEST_MINUTES + 1)
    assert form(hub, gate, now=late)["set"] == "none"
    assert hub.pulls[pull]["state"] == "closed" and "bot/merge-set" not in hub.refs


def test_a_move_github_made_but_did_not_confirm_is_finished(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    send = hub.send

    def lost(method, path, body):
        answer = send(method, path, body)
        if path.endswith("git/refs/heads/main"):
            raise run.GitHubError(502, "main")
        return answer
    hub.send = lost
    assert land(hub, gate, pull)["set"] == "landed" and gate.finished == [9, 3]


def nothing_landed(hub, pull, answer, start):
    assert answer["set"] == "dropped", answer
    assert hub.refs["main"] == start
    assert hub.wrote("PATCH", "git/refs/heads/main") == []
    assert hub.pulls[pull]["state"] == "closed" and not hub.pulls[pull]["merged"]
    assert "bot/merge-set" not in hub.refs


@pytest.mark.parametrize("change", ["closed", "draft", "moved", "retargeted", "held", "waits"])
def test_one_member_that_changed_stops_them_all(hub, gate, change):
    pull, tip = formed(hub, gate, 3, 7)
    start, three = hub.refs["main"], hub.pulls[3]
    hub.checks[tip] = GREEN
    if change == "closed":
        three["state"] = "closed"
    elif change == "draft":
        three["draft"] = True
    elif change == "moved":
        three["head"]["sha"] = hub.commit([], "more")
    elif change == "retargeted":
        three["base"]["ref"] = "other"
    else:
        gate.answers[3] = {"held": "hold", "waits": "wait"}[change]
    answer = land(hub, gate, pull)
    nothing_landed(hub, pull, answer, start)
    assert "#3" in answer["reason"] and answer["nudge"] == 9 and gate.finished == []
    assert form(hub, gate)["members"] == [9, 7], "it is not invited again at this commit"


def test_a_member_that_moves_while_the_others_are_checked_stops_them(hub, gate):
    pull, tip = formed(hub, gate, 3)
    start = hub.refs["main"]
    hub.checks[tip] = GREEN
    ask = gate.check

    def check(number):
        if number == 3:
            hub.pulls[9]["head"]["sha"] = hub.commit([], "slipped in")
        return ask(number)
    gate.check = check
    nothing_landed(hub, pull, land(hub, gate, pull), start)


def test_a_main_that_moved_drops_it(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    hub.refs["main"] = hub.commit([hub.refs["main"]], "a direct push")
    nothing_landed(hub, pull, land(hub, gate, pull), hub.refs["main"])


def test_a_main_that_moves_at_the_last_moment_is_refused_by_github(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    send = hub.send

    def late(method, path, body):
        if path.endswith("git/refs/heads/main"):
            hub.refs["main"] = hub.commit([hub.refs["main"]], "a direct push")
        return send(method, path, body)
    hub.send = late
    answer = land(hub, gate, pull)
    assert answer["set"] == "dropped" and hub.refs["main"] != tip and gate.finished == []


def test_switched_off_while_it_runs_drops_it(hub, gate):
    pull, tip = formed(hub, gate, 3)
    start = hub.refs["main"]
    hub.checks[tip] = GREEN
    answer = land(hub, gate, pull, declaration={"require_current_main": True})
    nothing_landed(hub, pull, answer, start)


def test_switched_off_it_is_dropped_before_its_checks_finish(hub, gate):
    pull, _ = formed(hub, gate, 3)
    answer = land(hub, gate, pull, declaration={"require_current_main": True})
    nothing_landed(hub, pull, answer, hub.refs["main"])
    assert "switched off" in answer["reason"] and gate.checked == []


def test_a_commit_somebody_added_to_its_branch_never_lands(hub, gate):
    pull, tip = formed(hub, gate, 3)
    start = hub.refs["main"]
    extra = hub.commit([tip], "one more thing")
    hub.refs["bot/merge-set"] = hub.pulls[pull]["head"]["sha"] = extra
    hub.checks[extra] = GREEN
    answer = land(hub, gate, pull)
    nothing_landed(hub, pull, answer, start)


def test_a_members_list_somebody_edited_changes_nothing(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.pulls[pull]["body"] = "| #666 | `abc` | someone |"
    hub.checks[tip] = GREEN
    assert land(hub, gate, pull)["members"] == [9, 3]


def test_a_look_alike_nobody_here_opened_is_left_alone(hub, gate):
    hub.pull(3, branch="bot/merge-set", author="someone")
    hub.checks[hub.pulls[3]["head"]["sha"]] = GREEN
    assert land(hub, gate, 3)["set"] == "none"
    assert hub.writes == []


def test_a_set_is_only_ever_from_this_repo(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    hub.pulls[pull]["head"]["repo"] = {"full_name": "other/shop"}
    assert land(hub, gate, pull)["set"] == "none"
    assert hub.writes == []


def test_one_already_closed_is_left_alone(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    land(hub, gate, pull)
    hub.writes.clear()
    gate.finished.clear()
    assert land(hub, gate, pull)["set"] == "none"
    assert hub.writes == [] and gate.finished == []


def test_a_member_github_did_not_mark_keeps_its_branch(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    hub.unmarked.add(3)
    answer = land(hub, gate, pull)
    assert answer["set"] == "landed" and answer["unmarked"] == [3]
    assert gate.finished == [9]


# ---------------------------------------------------------------------------
# One member never holds up the others
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("checks", [RED, RUNNING, []])
def test_one_whose_own_checks_are_not_green_now_is_not_invited(hub, gate, checks):
    for n in (9, 3, 7):
        hub.pull(n)
    hub.checks[hub.pulls[3]["head"]["sha"]] = checks
    assert form(hub, gate)["members"] == [9, 7]
    assert hub.said(3, run.ALONE) == [], "it may share again once they are green"


def test_one_the_gate_gives_no_answer_on_goes_alone(hub, gate):
    pull, tip = formed(hub, gate, 3, 7)
    start = hub.refs["main"]
    hub.checks[tip], gate.answers[3] = GREEN, ""
    nothing_landed(hub, pull, land(hub, gate, pull), start)
    assert len(hub.said(3, run.ALONE)) == 1
    assert form(hub, gate)["members"] == [9, 7]


def test_a_leader_the_gate_gives_no_answer_on_goes_alone(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip], gate.answers[9] = GREEN, ""
    assert land(hub, gate, pull)["nudge"] == 9
    assert form(hub, gate)["set"] == "none"


def test_each_member_hears_that_its_set_was_dropped(hub, gate):
    pull, tip = formed(hub, gate, 3, 7)
    hub.checks[tip], gate.answers[3] = GREEN, "hold"
    land(hub, gate, pull)
    assert [len(hub.said(n, run.DROPPED)) for n in (9, 3, 7)] == [1, 0, 1]
    assert len(hub.said(3, run.ALONE)) == 1, "it hears once, and why"


def test_the_same_one_leads_dropped_sets_only_so_often(hub, gate):
    hub.pull(9)
    hub.pull(3)
    for _ in range(run.MOST_DROPS):
        pull = form(hub, gate)["pull"]
        hub.refs["main"] = hub.commit([hub.refs["main"]], "a direct push")
        assert land(hub, gate, pull)["set"] == "dropped"
    hub.writes.clear()
    assert form(hub, gate)["set"] == "none"
    assert hub.writes == []
    head = hub.commit([], "a new commit")
    hub.pulls[9]["head"]["sha"], hub.checks[head] = head, GREEN
    hub.pull(7)
    assert form(hub, gate)["set"] == "formed", "a new commit starts the count again"


def test_a_set_cleared_away_counts_too(hub, gate):
    formed(hub, gate, 3)
    hub.refs["main"] = hub.commit([hub.refs["main"]], "a direct push")
    form(hub, gate)
    assert [len(hub.said(n, run.DROPPED)) for n in (9, 3)] == [1, 1]


# ---------------------------------------------------------------------------
# What is read again just before the move
# ---------------------------------------------------------------------------

def test_a_review_that_arrives_while_the_set_lands_is_heard(hub, gate):
    """It comes after the gate's answer on that member, while another is asked about."""
    pull, tip = formed(hub, gate, 3, 7)
    start, ask = hub.refs["main"], gate.check
    hub.checks[tip] = GREEN

    def check(number):
        if number == 7:
            hub.say(3, f"🔎 QA Critic — VERDICT: REQUEST_CHANGES @{hub.pulls[3]['head']['sha']}")
            gate.answers[3] = "hold"
        return ask(number)
    gate.check = check
    nothing_landed(hub, pull, land(hub, gate, pull), start)
    assert gate.checked == [9, 3, 7, 3]
    assert len(hub.said(3, run.ALONE)) == 1


def test_a_failed_verification_that_arrives_then_is_heard_too(hub, gate):
    pull, tip = formed(hub, gate, 3, 7)
    start, ask = hub.refs["main"], gate.check
    hub.checks[tip] = GREEN

    def check(number):
        if number == 7:
            hub.say(3, f"🧪 QA Verifier — VERDICT: FAIL @{hub.pulls[3]['head']['sha']}")
            gate.answers[3] = "hold"
        return ask(number)
    gate.check = check
    nothing_landed(hub, pull, land(hub, gate, pull), start)
    assert gate.checked == [9, 3, 7, 3]


def test_an_approval_that_arrives_then_changes_nothing(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip], ask = GREEN, gate.check

    def check(number):
        if gate.checked == []:
            hub.say(9, f"🔎 QA Critic — VERDICT: APPROVE @{hub.pulls[9]['head']['sha']}")
        return ask(number)
    gate.check = check
    assert land(hub, gate, pull)["set"] == "landed"


def test_reviews_that_keep_changing_land_nothing(hub, gate):
    pull, tip = formed(hub, gate, 3)
    start, ask = hub.refs["main"], gate.check
    hub.checks[tip] = GREEN

    def check(number):
        hub.say(number, f"🔎 QA Critic — VERDICT: APPROVE @{hub.pulls[number]['head']['sha']}")
        return ask(number)
    gate.check = check
    answer = land(hub, gate, pull)
    nothing_landed(hub, pull, answer, start)
    assert "keep changing" in answer["reason"]
    assert gate.checked == [9, 3] * (1 + run.MOST_LOOKS), "it stops asking"


def test_it_lands_only_while_its_leader_holds_the_slot(hub, gate):
    pull, tip = formed(hub, gate, 3)
    start = hub.refs["main"]
    hub.checks[tip], gate.holding = GREEN, False
    answer = land(hub, gate, pull)
    nothing_landed(hub, pull, answer, start)
    assert "slot" in answer["reason"]


# ---------------------------------------------------------------------------
# Every check a member had runs on the set
# ---------------------------------------------------------------------------

LINT = {"name": "Lint", "status": "completed", "conclusion": "success"}


@pytest.mark.parametrize("on_the_set", [GREEN, [*GREEN, {**LINT, "conclusion": "skipped"}]])
def test_a_check_the_set_left_out_sends_its_members_alone(hub, gate, on_the_set):
    pull, tip = formed(hub, gate, 3)
    start = hub.refs["main"]
    hub.checks[hub.pulls[3]["head"]["sha"]] = [*GREEN, LINT]
    hub.checks[tip] = on_the_set
    answer = land(hub, gate, pull)
    nothing_landed(hub, pull, answer, start)
    assert "Lint" in answer["reason"]
    assert form(hub, gate)["set"] == "none"


@pytest.mark.parametrize("on_the_set", [GREEN, [*GREEN, {**VERIFIED, "conclusion": "skipped"}]])
def test_a_members_own_review_and_verification_are_not_asked_of_the_set(hub, gate, on_the_set):
    """The gate reads both on each member. Neither ever runs on a set."""
    pull, tip = formed(hub, gate, 3)
    assert {c["name"] for c in hub.checks[hub.pulls[3]["head"]["sha"]]} == {
        "CI", "QA critic review", "call / verify"}
    hub.checks[tip] = on_the_set
    assert land(hub, gate, pull)["set"] == "landed"
    assert gate.checked == [9, 3], "each member's own were read, by the gate's own decision"


ANOTHER = {**VERIFY_RUN, "id": 2, "check_suite_id": 7002, "path": ".github/workflows/ci.yml"}


@pytest.mark.parametrize("like", [
    {**REVIEWED, "app": {"slug": "github-actions"}},
    {**REVIEWED, "app": {"slug": "agent-bureau-bot-2"}},
    {**REVIEWED, "app": None},
    {**REVIEWED, "name": "QA critic review 2"},
    {**VERIFIED, "app": {"slug": "agent-bureau-bot"}},
    {**VERIFIED, "check_suite": {"id": 7002}},
    {**VERIFIED, "check_suite": None},
    {**VERIFIED, "name": "call / verify more"},
], ids=["a job of that name", "another App", "no App", "another name", "the wrong App",
        "another workflow", "no workflow", "another job"])
def test_a_check_that_only_looks_like_one_of_the_two_still_counts(hub, gate, like):
    pull, tip = formed(hub, gate, 3)
    start = hub.refs["main"]
    hub.runs = [VERIFY_RUN, ANOTHER]
    hub.checks[hub.pulls[3]["head"]["sha"]] = [*GREEN, like]
    hub.checks[tip] = GREEN
    answer = land(hub, gate, pull)
    nothing_landed(hub, pull, answer, start)
    assert like["name"] in answer["reason"]


def test_a_check_skipped_on_both_is_no_matter(hub, gate):
    pull, tip = formed(hub, gate, 3)
    both = [*GREEN, {**LINT, "conclusion": "skipped"}]
    hub.checks[hub.pulls[3]["head"]["sha"]] = hub.checks[tip] = both
    assert land(hub, gate, pull)["set"] == "landed"


# ---------------------------------------------------------------------------
# Only the commit the gate recorded lands
# ---------------------------------------------------------------------------

def test_the_commit_recorded_is_the_one_the_merge_answered_with(hub, gate):
    pull, tip = formed(hub, gate, 3)
    assert len(hub.said(pull, run.MADE)) == 1
    assert hub.said(pull, run.MADE)[0].startswith(run.MADE + tip)


@pytest.mark.parametrize("change", ["another commit", "no record", "edited", "no edit time",
                                    "someone's",
                                    "a login like the bot's"])
def test_nothing_but_the_recorded_commit_lands(hub, gate, change):
    pull, tip = formed(hub, gate, 3)
    start, note = hub.refs["main"], hub.notes[pull][0]
    if change == "another commit":
        first = hub.commits[tip]["parents"][0]["sha"]
        tip = hub.commit([first, hub.pulls[3]["head"]["sha"]], hub.commits[tip]["message"])
        hub.refs["bot/merge-set"] = hub.pulls[pull]["head"]["sha"] = tip
    elif change == "no record":
        hub.notes[pull].clear()
    elif change == "edited":
        hub.edited[note["node_id"]] = note["created_at"]
    elif change == "no edit time":  # GitHub answers for the comment and leaves the time out
        hub.edited[note["node_id"]] = "unread"
    else:
        note["user"]["login"] = "someone" if change == "someone's" else QA.removesuffix("[bot]")
    hub.checks[tip] = GREEN
    nothing_landed(hub, pull, land(hub, gate, pull), start)


def test_an_unread_record_waits(hub, gate):
    pull, tip = formed(hub, gate, 3)
    start = hub.refs["main"]
    hub.checks[tip] = GREEN
    hub.broken.add("POST graphql")
    assert land(hub, gate, pull)["set"] == "waiting"
    assert hub.refs["main"] == start and hub.writes == []


def test_a_set_is_the_gates_own_by_its_whole_login(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    hub.pulls[pull]["user"]["login"] = QA.removesuffix("[bot]")
    assert land(hub, gate, pull)["set"] == "none"
    assert hub.writes == []


def merging(hub, head, before=None, after=None):
    """`before` runs just before GitHub merges `head`, and `after` changes its answer."""
    send = hub.send

    def changed(method, path, body):
        this = path.endswith("/merges") and body["head"] == head
        if this and before:
            before()
        answer = send(method, path, body)
        return after(answer) if this and after else answer
    hub.send = changed


def one_more_on_the_branch(hub):
    hub.refs["bot/merge-set"] = hub.commit([hub.refs["bot/merge-set"]], "one more")


def no_set_is_left(hub, answer, start):
    assert answer["set"] == "none", answer
    assert "bot/merge-set" not in hub.refs and hub.refs["main"] == start
    assert not [p for p in hub.pulls.values() if p["head"]["ref"] == "bot/merge-set"]


@pytest.mark.parametrize("number", [9, 3, 7])
def test_each_merge_is_made_on_the_one_before_it(hub, gate, number):
    """The first is made on `main`'s tip."""
    heads = {n: hub.pull(n) for n in (9, 3, 7)}
    start = hub.refs["main"]
    merging(hub, heads[number], before=lambda: one_more_on_the_branch(hub))
    no_set_is_left(hub, form(hub, gate), start)


@pytest.mark.parametrize("parents", [
    lambda was, other: [was[0], {"sha": other}], lambda was, other: was[:1],
    lambda was, other: [*was, {"sha": other}], lambda was, other: was[::-1],
    lambda was, other: None,
], ids=["another head", "one parent", "three parents", "the other way round", "not said"])
def test_each_merge_is_of_exactly_its_members_head(hub, gate, parents):
    hub.pull(9)
    head, start = hub.pull(3), hub.refs["main"]
    merging(hub, head, after=lambda answer: {
        **answer, "parents": parents(answer["parents"], start)})
    no_set_is_left(hub, form(hub, gate), start)


def test_a_first_half_is_made_again_by_the_same_rule(hub, gate):
    pull, tip = formed(hub, gate, 3, 7, 5)
    hub.checks[tip] = RED
    merging(hub, hub.pulls[3]["head"]["sha"], before=lambda: one_more_on_the_branch(hub))
    answer = land(hub, gate, pull)
    assert answer["set"] == "split" and answer["members"] == [] and answer["nudge"] == 9
    assert "bot/merge-set" not in hub.refs
    assert [len(hub.said(n, run.DROPPED)) for n in (9, 3)] == [1, 1]


def test_a_record_that_does_not_post_leaves_no_set(hub, gate):
    hub.pull(9)
    hub.pull(3)
    hub.broken.add("POST issues/9002/comments")
    assert form(hub, gate)["set"] == "none"
    assert "bot/merge-set" not in hub.refs and hub.pulls[9002]["state"] == "closed"


# ---------------------------------------------------------------------------
# A landing that stopped partway is finished
# ---------------------------------------------------------------------------

class Stopped(BaseException):
    """The run ended here."""


def stopped(hub, gate, pull, where):
    """The run ends right after `main` moves, or while it finishes #`where`."""
    def end(*_):
        raise Stopped
    kept = gate.release, gate.finish
    if where == "the move":
        gate.release = end
    else:
        gate.finish = lambda n, facts=None: end() if n == where else kept[1](n, facts)
    with pytest.raises(Stopped):
        land(hub, gate, pull)
    gate.release, gate.finish = kept


def test_a_run_that_stops_after_the_move_is_finished_by_the_next(hub, gate):
    pull, tip = formed(hub, gate, 3, 7)
    hub.checks[tip], gate.early = GREEN, {7}
    stopped(hub, gate, pull, "the move")
    assert hub.refs["main"] == tip and gate.finished == []
    assert land(hub, gate, pull)["set"] == "landed"
    assert gate.released == [9] and gate.finished == [9, 3, 7]
    assert gate.facts[3] == {
        "SHA": hub.pulls[3]["head"]["sha"], "BRANCH": "agent/DRE-3-x", "BASE": "main",
        "CARD": "DRE-3", "PR_URL": "", "SKIPPED_REVIEW": "no", "STAGE_CHANGE": "no"}
    assert gate.facts[7]["SKIPPED_REVIEW"] == "yes"
    assert "bot/merge-set" not in hub.refs
    assert land(hub, gate, pull)["set"] == "none" and gate.finished == [9, 3, 7]


def test_each_member_is_finished_once_across_two_runs(hub, gate):
    pull, tip = formed(hub, gate, 3, 7)
    hub.checks[tip] = GREEN
    stopped(hub, gate, pull, 3)
    land(hub, gate, pull)
    assert gate.finished == [9, 3, 7] and gate.released == [9]


def test_a_member_marked_later_is_finished_later(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    hub.unmarked.add(3)
    land(hub, gate, pull)
    assert hub.said(pull, run.OVER) == []
    hub.pulls[3].update(state="closed", merged=True)
    assert "unmarked" not in land(hub, gate, pull)
    assert gate.finished == [9, 3] and len(hub.said(pull, run.OVER)) == 1


def test_finishing_never_touches_the_next_set(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    stopped(hub, gate, pull, 9)
    hub.pull(20)
    hub.pull(21)
    del hub.refs["bot/merge-set"]
    assert form(hub, gate, leader=20)["set"] == "formed"
    after = hub.refs["bot/merge-set"]
    land(hub, gate, pull)
    assert hub.refs["bot/merge-set"] == after and gate.finished == [9, 3]


def test_a_landed_set_cleared_away_is_not_called_dropped(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    hub.unmarked |= {9, 3, pull}
    stopped(hub, gate, pull, "the move")
    hub.pull(20)
    form(hub, gate, leader=20)
    assert hub.said(9, run.DROPPED) == hub.said(3, run.DROPPED) == []
    for n in (9, 3):
        hub.pulls[n].update(state="closed", merged=True)
    land(hub, gate, pull)
    assert gate.finished == [9, 3]


def test_one_that_stopped_before_the_move_has_nothing_to_finish(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.say(pull, f"{run.LANDING}{tip} on main's {hub.refs['main']}")
    hub.pulls[pull]["state"] = "closed"
    assert land(hub, gate, pull)["set"] == "none"
    assert gate.finished == [] and len(hub.said(pull, run.OVER)) == 1


def test_a_move_that_was_made_and_built_on_is_finished(hub, gate):
    """GitHub answered the move with an error, and somebody pushed on top at once."""
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip], send = GREEN, hub.send

    def lost(method, path, body):
        answer = send(method, path, body)
        if path.endswith("git/refs/heads/main"):
            hub.refs["main"] = hub.commit([tip], "a direct push")
            raise run.GitHubError(502, "main")
        return answer
    hub.send = lost
    assert land(hub, gate, pull)["set"] == "landed" and gate.finished == [9, 3]


# ---------------------------------------------------------------------------
# A red one
# ---------------------------------------------------------------------------

def test_a_red_set_tests_its_first_half_again(hub, gate):
    pull, tip = formed(hub, gate, 3, 7, 5)
    hub.checks[tip] = RED
    answer = land(hub, gate, pull)
    assert answer["set"] == "split"
    assert answer["members"] == [9, 3] and answer["alone"] == [7, 5]
    assert hub.pulls[pull]["state"] == "closed"
    again = hub.pulls[answer["pull"]]
    assert again["state"] == "open" and again["head"]["ref"] == "bot/merge-set"
    assert "CI" in hub.notes[7][-1]["body"]


@pytest.mark.parametrize("change", ["closed", "a new commit"])
def test_a_first_half_that_changed_is_not_made_again(hub, gate, change):
    pull, tip = formed(hub, gate, 3, 7, 5)
    hub.checks[tip] = RED
    if change == "closed":
        hub.pulls[3]["state"] = "closed"
    else:
        hub.pulls[3]["head"]["sha"] = hub.commit([], "more")
    answer = land(hub, gate, pull)
    assert answer["set"] == "split" and answer["members"] == [] and answer["nudge"] == 9
    assert hub.wrote("POST", "merges") == []


def test_the_rest_go_alone_until_they_change(hub, gate):
    pull, tip = formed(hub, gate, 3, 7, 5)
    hub.checks[tip] = RED
    hub.checks[hub.pulls[land(hub, gate, pull)["pull"]]["head"]["sha"]] = GREEN
    land(hub, gate, max(n for n in hub.pulls if hub.pulls[n]["state"] == "open"))
    hub.pull(20)
    assert form(hub, gate, leader=20)["set"] == "none", "neither 7 nor 5 may share"
    head = hub.commit([], "fixed")
    hub.pulls[7]["head"]["sha"], hub.checks[head] = head, GREEN
    hub.say(7, merge_slot.waiting_note(head, 1))
    assert form(hub, gate, leader=20)["members"] == [20, 7]


def test_a_red_pair_goes_back_to_one_at_a_time(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = RED
    answer = land(hub, gate, pull)
    assert answer["set"] == "split" and answer["members"] == []
    assert answer["alone"] == [9, 3] and answer["nudge"] == 9
    assert not [b for b in hub.refs if b.startswith("bot/")]
    assert form(hub, gate)["set"] == "none", "the leader is tested alone now"


def test_a_first_half_that_cannot_be_made_again_sends_the_leader_back(hub, gate):
    pull, tip = formed(hub, gate, 3, 7)
    hub.checks[tip] = RED
    hub.conflicts.add(hub.pulls[3]["head"]["sha"])
    answer = land(hub, gate, pull)
    assert answer["set"] == "split" and answer["members"] == [] and answer["nudge"] == 9


def test_a_pull_request_someone_else_opened_on_the_sets_branch_is_left_alone(hub, gate):
    hub.pull(9)
    hub.pull(3)
    hub.pull(4, branch="bot/merge-set", waiting=False)
    assert form(hub, gate)["set"] == "none"
    assert hub.writes == []


def test_a_move_github_will_not_allow_is_not_tried_with_a_set_again(hub, gate):
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip] = GREEN
    hub.broken.add("PATCH git/refs/heads/main")
    answer = land(hub, gate, pull)
    assert answer["set"] == "dropped" and answer["nudge"] == 9
    assert form(hub, gate)["set"] == "none", "the same set would only be refused again"


# ---------------------------------------------------------------------------
# A set that is not all cleared away
# ---------------------------------------------------------------------------

def uncleared(hub, pull):
    return {"the pull request": f"PATCH pulls/{pull}",
            "the branch": "DELETE git/refs/heads/bot/merge-set"}


@pytest.mark.parametrize("what", ["the pull request", "the branch"])
@pytest.mark.parametrize("checks, answered", [(GREEN, "dropped"), (RED, "split")])
def test_one_step_that_fails_is_logged_and_the_leader_still_goes_back(
        hub, gate, capsys, what, checks, answered):
    """Without its branch GitHub closes it, and a branch left alone goes before the next set."""
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip], gate.holding = checks, False
    call = uncleared(hub, pull)[what]
    hub.broken.add(call)
    answer = land(hub, gate, pull)
    assert (answer["set"], answer["nudge"]) == (answered, 9)
    assert hub.pulls[pull]["state"] == "closed"
    assert call.split(" ", 1)[1] in capsys.readouterr().err
    hub.broken.clear()
    hub.pull(20)
    hub.pull(21)
    assert form(hub, gate, leader=20)["set"] == "formed"


def test_when_neither_step_works_it_waits_and_says_so(hub, gate, capsys):
    """Nobody is told it was dropped: it is still there, and the sweep asks again."""
    pull, tip = formed(hub, gate, 3)
    hub.checks[tip], gate.holding = GREEN, False
    hub.broken |= set(uncleared(hub, pull).values())
    assert land(hub, gate, pull)["set"] == "waiting"
    said = capsys.readouterr().err
    assert f"pulls/{pull}" in said and "git/refs/heads/bot/merge-set" in said
    assert hub.said(9, run.DROPPED) == []


# ---------------------------------------------------------------------------
# The programs it starts
# ---------------------------------------------------------------------------

@pytest.fixture
def few_programs(monkeypatch):
    """Each program started here has ten seconds, and a test starts at most four."""
    start, started = run.subprocess.run, []

    def limited(argv, **kw):
        started.append(argv)
        assert len(started) <= 4, started
        return start(argv, **{**kw, "timeout": 10})
    monkeypatch.setattr(run.subprocess, "run", limited)


@pytest.fixture
def the_script(tmp_path, few_programs):
    """The gate's script, played by the lines a test gives it."""
    script = tmp_path / "gate.sh"

    def says(lines):
        script.write_text(lines + "\n")
        return run.GateScript(str(script), str(tmp_path), REPO, None)
    return says


SAYS_MERGE = 'echo merge > "$MERGE_SET_SAYS"'


def test_no_answer_now_is_no_answer_whatever_it_said_before(the_script):
    assert the_script(SAYS_MERGE).check(3) == "merge"
    assert the_script("exit 0").check(3) == ""


def test_an_answer_from_a_script_that_failed_is_none(the_script):
    assert the_script(SAYS_MERGE + "; exit 1").check(3) == ""


def test_only_a_member_finished_again_is_marked_so(the_script, tmp_path):
    gate = the_script('echo "$MERGE_SET_MODE $PR again=${MERGE_SET_AGAIN:-no}"'
                      f' >> "{tmp_path}/log"')
    gate.finish(3)
    gate.finish(3, {"SHA": "abc"})
    assert (tmp_path / "log").read_text().splitlines() == [
        "finish 3 again=no", "finish 3 again=yes"]


def test_what_github_said_is_kept(tmp_path, monkeypatch, few_programs):
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\necho "gh: Changes must be made through a pull request. (HTTP 422)"'
                  ' >&2\nexit 1\n')
    gh.chmod(0o755)  # nosec B103 — a test stub on PATH
    monkeypatch.setenv("PATH", f"{tmp_path}{run.os.pathsep}{run.os.environ['PATH']}")
    with pytest.raises(run.GitHubError) as e:
        run.GitHub().send("PATCH", "repos/a/b/git/refs/heads/main", {"sha": "x"})
    assert e.value.status == 422
    assert "Changes must be made through a pull request." in str(e.value)
    assert str(e.value).count("HTTP 422") == 1


@pytest.mark.parametrize("path, token", [
    (f"repos/{REPO}/actions/runs?head_sha=abc", "the workflow's"),
    (f"repos/{REPO}/pulls/3", "the bot's")])
def test_only_a_read_of_actions_uses_the_workflows_own_token(
        tmp_path, monkeypatch, few_programs, path, token):
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\nprintf \'{"token": "%s"}\' "$GH_TOKEN"\n')
    gh.chmod(0o755)  # nosec B103 — a test stub on PATH
    monkeypatch.setenv("PATH", f"{tmp_path}{run.os.pathsep}{run.os.environ['PATH']}")
    monkeypatch.setenv("GH_TOKEN", "the bot's")
    monkeypatch.setenv("WORKFLOW_TOKEN", "the workflow's")
    assert run.GitHub().get(path) == {"token": token}


# ---------------------------------------------------------------------------
# The command itself
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("answer, expected", [("clear", "formed"), ("declined", "none")])
def test_the_command_asks_the_real_reader_what_github_may_merge(
        hub, tmp_path, monkeypatch, capsys, answer, expected):
    """Everything here is what the gate runs, but for the answers GitHub gives."""
    head = hub.pull(9)
    hub.pull(3)
    changed = {"files": [{"filename": "design/a.svg", "status": "modified", "sha": "1" * 40}]}
    other = {"files": [{"filename": "design/a.svg", "status": "modified", "sha": "2" * 40}]}

    def read(path):
        if "/contents/" in path:
            if answer == "clear":
                raise run.server_merge_check.NotFound(path)
            text = '{"design_sources": ["design/"]}'
            return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}
        return changed if path.split("/compare/")[1].startswith("main...") else other
    monkeypatch.setattr(run.server_merge_check, "gh_read", read)
    monkeypatch.setattr(run, "GitHub", lambda: hub)
    declared = tmp_path / "merge-recheck.json"
    declared.write_text(json.dumps(ON))
    assert run.main(["form", "--repo", REPO, "--pr", "9", "--head", head, "--base", "main",
                     "--qa-login", QA, "--declaration-file", str(declared)]) == 0
    said = capsys.readouterr().out
    assert f"set={expected}\n" in said, said
    assert "no set was made" not in said, said
