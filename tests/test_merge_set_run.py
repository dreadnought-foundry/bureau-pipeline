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


class Hub:
    """GitHub, as far as a set needs it."""

    def __init__(self):
        self.count = 0
        self.commits, self.refs, self.pulls = {}, {}, {}
        self.files, self.notes, self.checks = {}, {}, {}
        self.runs: list | None = []
        self.conflicts, self.broken, self.writes = set(), set(), []
        self.unmarked: set = set()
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
            "number": number, "state": "open", "draft": draft, "merged": False, "body": body,
            "title": f"feat: {number}", "user": {"login": author},
            "changed_files": len(paths or (1,)), "created_at": "2026-12-24T02:00:00Z",
            "head": {"sha": head, "ref": branch, "repo": {"full_name": REPO}},
            "base": {"ref": "main"}}
        self.files[number] = [{"filename": p} for p in (paths or (f"src/{number}.py",))]
        self.notes[number] = []
        if waiting:
            self.say(number, merge_slot.waiting_note(head, 1))
        return head

    def say(self, number, body, login=QA):
        self.count += 1
        self.notes[number].append({"id": self.count, "body": body, "user": {"login": login},
                                   "created_at": f"2026-12-24T02:{self.count % 60:02d}:00Z"})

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
            return {"sha": made}
        if (method, path) == ("POST", "pulls"):
            number = 9000 + len(self.pulls)
            self.pulls[number] = {
                "number": number, "state": "open", "draft": body["draft"], "merged": False,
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
            if not self.holds(body["sha"], self.refs["main"]):
                raise run.GitHubError(422, "Update is not a fast forward")
            self.refs["main"] = body["sha"]
            for n, p in self.pulls.items():
                if p["state"] == "open" and n not in self.unmarked \
                        and self.holds(body["sha"], p["head"]["sha"]):
                    p.update(state="closed", merged=True)
            return {}
        if method == "DELETE" and path.startswith("git/refs/heads/"):
            del self.refs[path.removeprefix("git/refs/heads/")]
            return {}
        if method == "POST" and path.startswith("issues/"):
            self.say(int(path.split("/")[1]), body["body"])
            return self.notes[int(path.split("/")[1])][-1]
        raise AssertionError(f"{method} {path}")

    def wrote(self, method, path):
        return [b for m, p, b in self.writes if (m, p) == (method, path)]


class Gate:
    """The gate's own script, asked about one member at a time."""

    def __init__(self):
        self.answers, self.checked, self.finished, self.released = {}, [], [], []

    def check(self, number):
        self.checked.append(number)
        return self.answers.get(number, "merge")

    def release(self, number):
        assert not self.finished, "the slot goes back before anything slow"
        self.released.append(number)

    def finish(self, number):
        self.finished.append(number)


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
    assert form(hub, gate)["members"] == [9, 7]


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
    assert "bot/merge-set" not in hub.refs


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


def test_the_rest_go_alone_until_they_change(hub, gate):
    pull, tip = formed(hub, gate, 3, 7, 5)
    hub.checks[tip] = RED
    hub.checks[hub.pulls[land(hub, gate, pull)["pull"]]["head"]["sha"]] = GREEN
    land(hub, gate, max(n for n in hub.pulls if hub.pulls[n]["state"] == "open"))
    hub.pull(20)
    assert form(hub, gate, leader=20)["set"] == "none", "neither 7 nor 5 may share"
    head = hub.commit([], "fixed")
    hub.pulls[7]["head"]["sha"] = head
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
