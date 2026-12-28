"""A stand-in GitHub that merge sets are replayed against (DRE-12939).

It holds one repo in a JSON file: `main`, its branches and commits, its pull requests, the merge
slot's refs and tags, and the result of every test run. Each commit knows which pushes it holds, so
a replay can ask the one thing that matters: was the exact commit `main` moved to ever tested
green?

`gh()` answers a call as the `gh` command does. A call it doesn't know fails by name, so a new one
is never answered by accident. Run as a program it is that command, for a script that starts `gh`
itself, and hands a call it doesn't know to the `gh` named in OTHER_GH.

WHAT IT ASSUMES, AND DOES NOT PROVE. When `main` is moved to a commit that contains a pull request's
head, this stand-in marks that pull request as merged, the set's own one and every member's.
GitHub documents that for a push of a merged head, but nothing here shows it does so for a ref
moved through its API. A trial on a sandbox repo has to show it before a repo switches sets on.

Two pushes conflict only where a test says so with `conflict()`, and a commit's tests fail only
where a test says so with `clash()` or `break_push()`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess  # nosec B404 — fixed argv, a test stub
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

REPO = "demo/app"
GATE = "gate-qa-bot"
START = "0" * 39 + "1"
FIRST_DAY = datetime(2026, 12, 20, tzinfo=UTC)


class Unknown(AssertionError):
    """A call this file has no answer for."""


class Refused(Exception):
    """GitHub's answer to a call it won't carry out."""

    def __init__(self, status, message):
        super().__init__(f"gh: {message} (HTTP {status})")
        self.status = status


class GitHub:
    def __init__(self, path=None):
        """The repo saved at `path`, or a new one. With no path it lives in memory."""
        self.path = Path(path) if path else None
        self.now = json.loads(self.path.read_text()) if self.path and self.path.exists() else {
            "commits": {START: {"parents": [], "message": "The first commit", "holds": []}},
            "branches": {"main": START}, "pulls": {}, "refs": {}, "tags": {}, "runs": {},
            "moves": [], "clashes": [], "broken": [], "conflicts": [], "made": 0, "minute": 0,
            "wakes": [], "sent": [], "repo": REPO, "gate": GATE, "real_time": False,
            "refuses_moves": False, "locked": False}

    def save(self):
        self.path.write_text(json.dumps(self.now))

    # --- what a test sets up and reads ------------------------------------------------------

    def commit(self, parents, message, holds):
        self.now["made"] += 1
        sha = hashlib.sha1(f"{self.now['made']} {message}".encode(),
                           usedforsecurity=False).hexdigest()
        self.now["commits"][sha] = {
            "parents": list(parents), "message": message, "holds": sorted(set(holds))}
        return sha

    def holds(self, sha):
        return set(self.now["commits"][sha]["holds"])

    @property
    def clock(self):
        """The world's own time, which moves only when a test moves `minute`, or the real time
        for scripts that read the real clock."""
        if self.now["real_time"]:
            return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return (FIRST_DAY + timedelta(minutes=self.now["minute"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    def say(self, number, body, by=None):
        said = self.pull(number)["comments"]
        said.append({"id": len(said) + 1, "node_id": f"IC_{number}_{len(said) + 1}",
                     "user": {"login": by or self.now["gate"]}, "body": body,
                     "created_at": self.clock, "updated_at": self.clock})
        return said[-1]

    @property
    def main(self):
        return self.now["branches"]["main"]

    def pull(self, number):
        return self.now["pulls"][str(number)]

    def head(self, number):
        """Its last commit, which GitHub remembers when the branch is gone."""
        pull = self.pull(number)
        return pull.get("last") or self.now["branches"][pull["branch"]]

    def main_at(self, minute):
        """Where `main` was then."""
        moved = [m["to"] for m in self.now["moves"] if m["minute"] <= minute]
        return moved[-1] if moved else START

    def open(self, number, branch, files, *, author="worker", draft=False, base="main",
             made_from=None):
        """A push with its own pull request, made from `main` as it is now or `made_from` an
        older commit."""
        made_from = made_from or self.main
        self.now["branches"][branch] = self.commit(
            [made_from], f"Push {number}", self.holds(made_from) | {number})
        self.now["pulls"][str(number)] = {
            "branch": branch, "base": base, "files": list(files), "author": author,
            "draft": draft, "state": "open", "merged": False, "body": "", "title": f"Push {number}",
            "comments": [], "made": self.clock}

    def push(self, number, message="More work"):
        """A new commit on a pull request."""
        branch, old = self.pull(number)["branch"], self.head(number)
        self.now["branches"][branch] = self.commit([old], message, self.holds(old))
        return self.head(number)

    def refresh(self, number):
        """`main` brought into a pull request, as the update-branch button does."""
        self.now["branches"][self.pull(number)["branch"]] = self.merged(
            self.head(number), self.main, "Merge branch 'main'")

    def clash(self, one, other):
        """Each passes alone, and any commit that holds both fails its tests."""
        self.now["clashes"].append([one, other])

    def break_push(self, number, broken=True):
        """Any commit that holds this push fails its tests."""
        self.now["broken"] = [n for n in self.now["broken"] if n != number]
        if broken:
            self.now["broken"].append(number)

    def conflict(self, one, other):
        """The two can't be merged onto one branch."""
        self.now["conflicts"].append([one, other])

    def would_pass(self, sha):
        holds = self.holds(sha)
        return not (holds & set(self.now["broken"])
                    or any({one, other} <= holds for one, other in self.now["clashes"]))

    def test(self, sha):
        """One finished test run on exactly this commit."""
        green = self.would_pass(sha)
        self.now["runs"].setdefault(sha, []).append("success" if green else "failure")
        return green

    def tested_green(self, sha):
        return self.now["runs"].get(sha, [None])[-1] == "success"

    def contains(self, sha, older):
        """Whether `older` is `sha` or one of its ancestors."""
        seen, look = set(), [sha]
        while look:
            at = look.pop()
            if at == older:
                return True
            if at not in seen:
                seen.add(at)
                look.extend(self.now["commits"][at]["parents"])
        return False

    def merge_alone(self, number):
        """The gate's own merge of one pull request, which it makes only when the head holds all
        of `main` and passed. The merge commit then holds the same work as the tested head."""
        head, old = self.head(number), self.main
        new = self.merged(old, head, f"Merge pull request #{number} from demo/{number}")
        self.move("main", new, tested=head if self.contains(head, old) else None)

    def merged(self, onto, head, message):
        ours, theirs = self.holds(onto), self.holds(head)
        for one, other in self.now["conflicts"]:
            for a, b in ((one, other), (other, one)):
                if a in ours - theirs and b in theirs - ours:
                    raise Refused(409, "Merge conflict")
        return self.commit([onto, head], message, ours | theirs)

    def move(self, branch, new, tested):
        old = self.now["branches"][branch]
        self.now["branches"][branch] = new
        if branch != "main":
            return
        self.now["moves"].append({"from": old, "to": new, "tested": tested, "minute": self.now["minute"],
                                  "green": tested is not None and self.tested_green(tested)})
        # The assumption this file's docstring names.
        for number in self.now["pulls"]:
            pull = self.pull(number)
            if pull["state"] == "open" and pull["branch"] in self.now["branches"] \
                    and pull["base"] == "main" and self.contains(new, self.head(number)):
                pull.update(state="closed", merged=True)

    # --- what the `gh` command answers ------------------------------------------------------

    def gh(self, argv, stdin=""):
        if argv[:1] != ["api"]:
            for start, answer in COMMANDS:
                if argv[:2] == start:
                    return answer(self, argv[2:])
            raise Unknown(f"gh {' '.join(argv)}")
        if "--slurp" in argv:  # every page, as a list of pages; one here always holds them all
            return [self.gh([a for a in argv if a not in ("--slurp", "--paginate")])]
        method, path, fields = read_call(argv[1:], stdin)
        if (method, path) == ("POST", "graphql"):
            return self.when_edited(fields)
        url = urlsplit(path.removeprefix("https://api.github.com/").lstrip("/"))
        asked = {name: values[-1] for name, values in parse_qs(url.query).items()}
        start = f"repos/{self.now['repo']}/"
        if not url.path.startswith(start):
            raise Unknown(f"gh api {path}")
        for verb, pattern, answer in CALLS:
            found = re.fullmatch(pattern, url.path.removeprefix(start))
            if verb == method and found:
                given = {**asked, **fields} if method == "GET" else fields
                return answer(self, given, *found.groups())
        raise Unknown(f"{method} {path}")

    def _pull(self, number):
        pull, branches = self.now["pulls"].get(str(number)), self.now["branches"]
        if pull is None:
            raise Refused(404, "Not Found")
        return {"number": int(number), "node_id": f"PR_{number}",
                "state": pull["state"], "draft": pull["draft"],
                "html_url": f"https://github.com/{self.now['repo']}/pull/{number}",
                "merged": pull["merged"], "title": pull["title"], "body": pull["body"],
                "merged_at": self.clock if pull["merged"] else None, "created_at": pull["made"],
                "user": {"login": pull["author"]}, "changed_files": len(pull["files"]),
                "head": {"ref": pull["branch"], "sha": self.head(number),
                         "repo": {"full_name": self.now["repo"]}},
                "base": {"ref": pull["base"], "sha": branches[pull["base"]]}}

    def _commit(self, sha):
        found = self.now["commits"].get(sha)
        if found is None:
            raise Refused(404, "Not Found")
        return {"sha": sha, "parents": [{"sha": p} for p in found["parents"]], "found": found}

    def git_commit(self, _, sha):
        """`git/commits`: the message is at the top."""
        answer = self._commit(sha)
        return {**answer, "message": answer.pop("found")["message"]}

    def repo_commit(self, _, sha):
        """`commits`: the message is under `commit`."""
        answer = self._commit(sha)
        return {**answer, "commit": {"message": answer.pop("found")["message"]}}

    def matching_refs(self, _, start):
        every = {**{f"refs/heads/{b}": s for b, s in self.now["branches"].items()},
                 **self.now["refs"]}
        return [{"ref": ref, "object": {"sha": sha, "type": "commit" if "/heads/" in ref else "tag"}}
                for ref, sha in sorted(every.items()) if ref.startswith(f"refs/{start}")]

    def one_ref(self, _, branch):
        if branch not in self.now["branches"]:
            raise Refused(404, "Not Found")
        return {"ref": f"refs/heads/{branch}", "object": {
            "sha": self.now["branches"][branch], "type": "commit"}}

    def make_ref(self, given):
        ref, sha = given["ref"], given["sha"]
        where = self.now["branches"] if ref.startswith("refs/heads/") else self.now["refs"]
        name = ref.removeprefix("refs/heads/")
        if name in where:
            raise Refused(422, "Reference already exists")
        where[name] = sha
        return {"ref": ref, "object": {"sha": sha}}

    def drop_ref(self, _, name):
        where = self.now["branches"] if name.startswith("heads/") else self.now["refs"]
        key = name.removeprefix("heads/") if name.startswith("heads/") else f"refs/{name}"
        if key == "main":
            raise AssertionError("nothing may delete main")
        if key not in where:
            raise Refused(422, "Reference does not exist")
        if name.startswith("heads/"):  # GitHub closes the pull request of a deleted branch
            for pull in self.now["pulls"].values():
                if pull["branch"] == key and "last" not in pull:
                    pull.update(last=where[key], state="closed")
        del where[key]

    def move_ref(self, given, branch):
        new = given["sha"]
        if str(given.get("force", "false")).lower() != "false":
            raise AssertionError(f"{branch} was moved with force")
        self._commit(new)
        if branch == "main" and (self.now["refuses_moves"] or self.now["locked"]):
            # `locked` takes changes through a pull request only, `refuses_moves` takes none
            raise Refused(422, "Changes must be made through a pull request.")
        if not self.contains(new, self.now["branches"][branch]):
            raise Refused(422, "Update is not a fast forward")
        self.move(branch, new, tested=new)
        if self.now.pop("stops_the_run", False):  # the runner is lost just after the move
            self.save()
            os.kill(os.getppid(), signal.SIGKILL)
            os._exit(1)  # nothing waits for this call now, so a later save would race the test
        return self.one_ref(None, branch)

    def merge_pull(self, given, number):
        """The merge button, held to the head it names (DRE-13521). As on GitHub, nothing here
        holds it to the `main` the head was tested on."""
        pull, head = self.pull(number), self.head(number)
        if self.now["refuses_moves"] or pull["draft"] or pull["state"] != "open":
            raise Refused(405, "Pull Request is not mergeable")
        if given["sha"] != head:
            raise Refused(409, "Head branch was modified. Review and try the merge again.")
        assert given["merge_method"] == "merge"
        old = self.main
        new = self.merged(old, head, f"{given['commit_title']}\n\n{given['commit_message']}")
        self.move("main", new, tested=head if self.contains(head, old) else None)
        if self.now.pop("stops_the_run", False):  # the runner is lost just after the merge
            self.save()
            os.kill(os.getppid(), signal.SIGKILL)
            os._exit(1)
        return {"sha": new, "merged": True}

    def merge_branch(self, given):
        base, head = given["base"], given["head"]
        if base == "main":
            raise AssertionError("a set was merged straight onto main")
        onto, theirs = self.now["branches"][base], self.now["branches"].get(head, head)
        self._commit(theirs)
        if self.contains(onto, theirs):
            return None
        new = self.merged(onto, theirs, given.get("commit_message") or f"Merge {head} into {base}")
        self.now["branches"][base] = new
        return self.repo_commit(None, new)

    def make_pull(self, given):
        number = max(map(int, self.now["pulls"]), default=0) + 1
        if given["head"] not in self.now["branches"]:
            raise Refused(422, "Validation Failed")
        if any(p["branch"] == given["head"] and p["state"] == "open"
               for p in self.now["pulls"].values()):
            raise Refused(422, "A pull request already exists")
        self.now["pulls"][str(number)] = {
            "branch": given["head"], "base": given["base"], "files": [], "author": self.now["gate"],
            "draft": str(given.get("draft", "false")).lower() == "true", "state": "open",
            "merged": False, "title": given["title"], "body": given.get("body", ""), "comments": [],
            "made": self.clock}
        return self._pull(number)

    def change_pull(self, given, number):
        pull = self.pull(number)
        if unknown := set(given) - {"state", "title", "body"}:
            raise AssertionError(f"#{number} was given {unknown}")
        pull.update(given)
        return self._pull(number)

    def list_pulls(self, given):
        head = given.get("head", "").partition(":")[2]
        state = given.get("state", "open")
        # As GitHub's list does, it leaves out what only one pull request's own answer holds.
        found = [{k: v for k, v in self._pull(n).items() if k not in ("changed_files", "merged")}
                 for n, p in self.now["pulls"].items()
                 if state in ("all", p["state"]) and (not head or p["branch"] == head)
                 and given.get("base", p["base"]) == p["base"]]
        return a_page(found, given)

    def pull_files(self, given, number):
        return a_page([{"filename": f, "status": "modified"} for f in self.pull(number)["files"]],
                      given)

    def comments(self, given, number):
        return a_page(self.pull(number)["comments"], given)

    def when_edited(self, asked):
        """The GraphQL question a set asks, and its one change: the draft mark comes off.
        Nobody edits a comment here."""
        if "markPullRequestReadyForReview" in asked["query"]:
            self.pull(asked["variables"]["id"].removeprefix("PR_"))["draft"] = False
            return {"data": {"markPullRequestReadyForReview": {"pullRequest": {"isDraft": False}}}}
        if "lastEditedAt" not in asked["query"]:
            raise Unknown(f"graphql {asked['query']}")
        known = {c["node_id"] for p in self.now["pulls"].values() for c in p["comments"]}
        return {"data": {"nodes": [{"id": i, "lastEditedAt": None} if i in known else None
                                   for i in asked["variables"]["ids"]]}}

    def add_comment(self, given, number):
        return self.say(number, given["body"])

    def compare(self, given, old, new):
        old, new = (self.now["branches"].get(x, x) for x in (old, new))
        ahead, behind = self._only_in(new, old), self._only_in(old, new)
        status = ("diverged" if ahead and behind else "ahead" if ahead
                  else "behind" if behind else "identical")
        return {"status": status, "ahead_by": len(ahead), "behind_by": len(behind),
                "total_commits": len(ahead), "base_commit": {"sha": old},
                "merge_base_commit": {"sha": self._shared(old, new)},
                "files": [{"filename": f, "status": "modified", "sha": hash_of(f, new)}
                          for f in self._changed(old, new)],
                "commits": a_page([self.repo_commit(None, sha) for sha in ahead], given)}

    def _shared(self, one, other):
        """The newest commit both have."""
        return [c for c in self.now["commits"]
                if self.contains(one, c) and self.contains(other, c)][-1]

    def _changed(self, old, new):
        brought = self.holds(new) - self.holds(old)
        return sorted({f for n in brought if str(n) in self.now["pulls"]
                       for f in self.pull(n)["files"]})

    def branch_commits(self, given):
        """A branch's own line of commits, newest first."""
        at, found = self.now["branches"][given["sha"]], []
        while at:
            one = self.repo_commit(None, at)
            one["commit"]["committer"] = {"date": self.clock}
            found.append(one)
            at = one["parents"][0]["sha"] if one["parents"] else None
        return a_page(found, given)

    def pull_commits(self, given, number):
        head = self.head(number)
        return a_page([self.repo_commit(None, c) for c in self._only_in(head, self.main)], given)

    def update_branch(self, given, number):
        if given["expected_head_sha"] != self.head(number):
            raise Refused(422, "expected_head_sha does not match")
        self.refresh(number)
        return {"message": "Updating pull request branch."}

    # --- the few that are not `gh api` --------------------------------------------------------

    def pr_view(self, args):
        if "--jq" in args:
            return self.head(args[0])
        pull = self.pull(args[0])
        view = {"headRefName": pull["branch"], "headRefOid": self.head(args[0]),
                "state": "MERGED" if pull["merged"] else pull["state"].upper(),
                "isDraft": pull["draft"], "mergeStateStatus": "CLEAN",
                "isCrossRepository": False,
                "baseRefName": pull["base"], "body": pull["body"] or "What's new: none",
                "createdAt": pull["made"], "url": f"https://github.com/{self.now['repo']}/{args[0]}",
                "author": {"is_bot": True, "login": pull["author"]},
                "files": [{"path": f} for f in pull["files"]]}
        return {name: view[name] for name in args[args.index("--json") + 1].split(",")}

    def pr_merge(self, args):
        if args[args.index("--match-head-commit") + 1] != self.head(args[0]):
            raise Refused(409, "Head branch was modified")
        self.merge_alone(int(args[0]))

    def workflow_run(self, args):
        self.now["sent"] += [a.partition("=")[2] for a in args if a.startswith("pr_number=")]

    def _only_in(self, sha, other):
        """The commits `sha` has and `other` hasn't, oldest first."""
        return [c for c in self.now["commits"]
                if self.contains(sha, c) and not self.contains(other, c)]

    def own_checks(self, sha):
        """The two checks a card's pull request has and a set never does. The critic posts one
        itself, outside any workflow run, on the commit its verdict names. The Verifier's job
        runs on `agent/` branches, and is skipped on any other."""
        pull = next((p for n, p in self.now["pulls"].items() if self.head(n) == sha), None)
        if pull is None or not self.now["runs"].get(sha):
            return []
        cards = pull["branch"].startswith("agent/")
        found = [{"id": 1000, "name": "call / verify", "status": "completed",
                  "conclusion": "success" if cards else "skipped", "head_sha": sha,
                  "completed_at": self.clock, "app": {"slug": "github-actions"},
                  "check_suite": {"id": 1000}}]
        said = [c["body"].splitlines()[0] for c in pull["comments"]
                if c["body"].startswith("🔎 QA Critic — VERDICT: ") and f"@{sha}" in c["body"]]
        if said:
            found.append({**found[0], "id": 1001, "name": "QA critic review",
                          "conclusion": "success" if "APPROVE" in said[-1] else "failure",
                          "app": {"slug": "agent-bureau-bot"}, "check_suite": {"id": 1001}})
        return found

    def check_runs(self, given, sha):
        sha = self.now["branches"].get(sha, sha)
        runs = [{"id": i, "name": "Test", "status": "completed", "conclusion": ended,
                 "head_sha": sha, "completed_at": self.clock, "app": {"slug": "ci"},
                 "check_suite": {"id": i}}
                for i, ended in enumerate(self.now["runs"].get(sha, []), 1)] + self.own_checks(sha)
        return {"total_count": len(runs), "check_runs": a_page(runs, given)}

    def workflow_runs(self, given):
        runs = [{"id": i, "check_suite_id": i, "status": "completed", "conclusion": ended,
                 "event": "pull_request", "created_at": self.clock, "path": ".github/workflows/ci.yml"}
                for i, ended in enumerate(self.now["runs"].get(given["head_sha"], []), 1)]
        runs += [{"id": c["id"], "check_suite_id": c["id"], "status": "completed",
                  "conclusion": c["conclusion"], "event": "pull_request", "created_at": self.clock,
                  "path": ".github/workflows/verify.yml"}
                 for c in self.own_checks(given["head_sha"]) if c["name"] == "call / verify"]
        return {"total_count": len(runs), "workflow_runs": a_page(runs, given)}

    def wake(self, given):
        self.now["wakes"].append(given)

    def make_tag(self, given):
        self.now["made"] += 1
        sha = hashlib.sha1(f"tag {self.now['made']}".encode(), usedforsecurity=False).hexdigest()
        self.now["tags"][sha] = {"message": given["message"], "object": given["object"]}
        return {"sha": sha}

    def one_tag(self, _, sha):
        tag = self.now["tags"].get(sha)
        if tag is None:
            raise Refused(404, "Not Found")
        return {"sha": sha, "message": tag["message"] + "\n",
                "object": {"sha": tag["object"], "type": "commit"}}


SHA = r"([0-9a-f]{40})"
CALLS = [
    ("GET", r"git/matching-refs/(.+?)/?", GitHub.matching_refs),
    ("GET", r"git/refs?/heads/(.+)", GitHub.one_ref),
    ("POST", r"git/refs", GitHub.make_ref),
    ("DELETE", r"git/refs/(.+)", GitHub.drop_ref),
    ("PATCH", r"git/refs/heads/(.+)", GitHub.move_ref),
    ("POST", r"git/tags", GitHub.make_tag),
    ("GET", rf"git/tags/{SHA}", GitHub.one_tag),
    ("GET", rf"git/commits/{SHA}", GitHub.git_commit),
    ("GET", rf"commits/{SHA}", GitHub.repo_commit),
    ("GET", r"commits/([^/]+)/check-runs", GitHub.check_runs),
    ("GET", r"actions/runs", GitHub.workflow_runs),
    ("POST", r"dispatches", GitHub.wake),
    ("GET", r"commits", GitHub.branch_commits),
    ("GET", r"pulls/(\d+)/commits", GitHub.pull_commits),
    ("PUT", r"pulls/(\d+)/update-branch", GitHub.update_branch),
    ("PUT", r"pulls/(\d+)/merge", GitHub.merge_pull),
    ("GET", r"compare/(.+?)\.\.\.(.+)", GitHub.compare),
    ("POST", r"merges", GitHub.merge_branch),
    ("GET", r"pulls", GitHub.list_pulls),
    ("POST", r"pulls", GitHub.make_pull),
    ("GET", r"pulls/(\d+)", lambda github, _, number: github._pull(number)),
    ("PATCH", r"pulls/(\d+)", GitHub.change_pull),
    ("GET", r"pulls/(\d+)/files", GitHub.pull_files),
    ("GET", r"issues/(\d+)/comments", GitHub.comments),
    ("POST", r"issues/(\d+)/comments", GitHub.add_comment),
]


COMMANDS = [(["pr", "view"], GitHub.pr_view), (["pr", "merge"], GitHub.pr_merge),
            (["workflow", "run"], GitHub.workflow_run)]


def hash_of(*parts):
    return hashlib.sha1(" ".join(parts).encode(), usedforsecurity=False).hexdigest()


def a_page(rows, given):
    size, page = int(given.get("per_page", 30)), int(given.get("page", 1))
    return rows[(page - 1) * size:page * size]


def read_call(args, stdin):
    """The method, the path and the fields of one `gh api` call."""
    method, path, fields, body, rest = None, None, {}, {}, iter(args)
    for arg in rest:
        if arg in ("--method", "-X"):
            method = next(rest)
        elif arg in ("-f", "--raw-field", "-F", "--field"):
            name, _, value = next(rest).partition("=")
            typed = arg in ("-F", "--field") and value in ("true", "false")
            if arg in ("-F", "--field") and value.startswith("@"):
                value = Path(value[1:]).read_text()
            fields[name] = value == "true" if typed else value
        elif arg == "--input":
            assert next(rest) == "-", "only a body on standard input is read"
            body = json.loads(stdin)
        elif arg.startswith("-"):
            raise Unknown(f"gh api {arg}")
        else:
            assert path is None, f"two paths in one call: {args}"
            path = arg
    sends = {**body, **fields}
    return (method or ("POST" if sends else "GET")).upper(), path, sends


def main(state, argv):
    github, body = GitHub(state), sys.stdin.read() if "--input" in argv else ""
    try:
        said = github.gh(argv, body)
    except Refused as refused:
        github.save()
        return str(refused)
    except Unknown:
        return subprocess.run([sys.executable, os.environ["OTHER_GH"], *argv],
                              input=body, text=True, check=False).returncode
    github.save()
    if said is not None:
        print(said if isinstance(said, str) else json.dumps(said))
    return 0


if __name__ == "__main__":
    sys.exit(main(os.environ["GITHUB_STATE"], sys.argv[1:]))
