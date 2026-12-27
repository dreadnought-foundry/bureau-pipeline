#!/usr/bin/env python3
"""Make, land and take apart a set of pull requests (DRE-12939).

`merge_set.py` decides; this file reads GitHub, asks it, and acts. The merge gate
calls it at two points, and only where the repo switches sets on:

    form  The holder of the merge slot is behind `main`. Instead of testing it
          alone, merge it and up to three that wait onto the branch
          `bot/merge-set` and open it as a draft pull request, whose checks are the
          test.
    land  The gate woke for a set's own pull request. Green moves `main` up to
          exactly the commit that was tested, or merges the set's own pull request
          at it where `main` is protected. Red tests the first half again.
          Anything that changed since the test takes the set apart. A set that
          landed in a run that stopped too soon is finished here too.

The set's own pull request keeps the record, in comments the gate writes and nobody
has edited: the commit it made, that it is landing, and each member finished.

Each prints `key=value` lines. `set=` is the answer:

    form  formed | testing | none
    land  landed | waiting | split | dropped | none

`nudge=<n>` asks the caller to send that pull request back to the gate. `form` names the
next in line when the holder conflicts with `main`: the holder gives the slot back, and
that one makes a set with the rest.

Nothing here can merge more than the gate would. Each member is asked about again
just before the move, by the gate's own script, and `main` moves without force, so
GitHub refuses the move if `main` is no longer where the test started. A call that
fails always answers with less: no set, or no landing. A mistake in this file is not
caught: `form` then refreshes the holder alone with the error in the log, and `land`
stops the step red.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess  # nosec B404
import sys
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import Any, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import merge_gate  # noqa: E402
import merge_set  # noqa: E402
import merge_slot  # noqa: E402
import publish_review_check  # noqa: E402
import server_merge_check  # noqa: E402
import whats_new  # noqa: E402
from merge_set import Candidate, ChainError, Member  # noqa: E402

#: A set whose checks take longer than this is dropped, and its leader goes alone.
#: Well inside the slot's own limit (`merge_slot.SLOT_TTL_MINUTES`).
LONGEST_MINUTES = 45
#: The first line of the note that keeps a pull request out of sets at one commit.
ALONE = "🧪 Merge gate: testing alone @"
#: The first line of the note on each member of a set that was dropped, and how many of
#: them at one commit send that pull request alone.
DROPPED, MOST_DROPS = "🧪 Merge gate: its set was dropped @", 3
#: The first line of the note on one GitHub could not merge into a set, once at a commit.
LEFT_OUT = "🧪 Merge gate: left out of a set @"
#: How many that have not asked for their turn the gate is run for, to fill one set. Each is
#: a whole run of the gate's own script.
MOST_ASKED = 6
#: How long forming may take before nobody else is asked. The set is made of those found, so
#: the gate's own time limit never ends a run that holds the slot and has made nothing.
FORM_SECONDS = 180
#: The set's own record, on its own pull request: the commit the gate made, then that it
#: is landing, then each member finished, then that nothing is left.
MADE = "🧪 Merge gate: made this set @"
LANDING = "🧪 Merge gate: landing this set @"
FINISHED = "🧪 Merge gate: finished "
OVER = "🧪 Merge gate: nothing is left to do for this set @"
#: On a set that landed beside a change it was not tested with.
BESIDE = "🧪 Merge gate: main moved while this set landed @"
#: How often a member is asked about again because its reviews changed while others were.
MOST_LOOKS = 3
#: How often, and how long apart, GitHub is asked whether it marked the members merged.
MARK_READS, MARK_SECONDS = 6, 5
#: The folders `release/website_gate.py` reads in a product. Its check wants the
#: visitor's line first in the description of whatever pull request changes them.
WEBSITE = ("website/", "docs/help/")
#: The two checks that are about one pull request's own review, by name, the App that
#: posted it, and the workflow file that ran it. A set is never reviewed or verified, so it
#: never has them. The gate's decision on each member reads the verdicts themselves.
REVIEW_CHECKS = frozenset({
    (publish_review_check.CHECK_NAME, "agent-bureau-bot", None),
    ("call / verify", "github-actions", ".github/workflows/verify.yml"),
})

_PAGE, _PAGES = 100, 30
_STATUS = re.compile(r"\(HTTP (\d{3})\)")
_NUMBER = re.compile(r"#([1-9][0-9]*)")
_TIME = "%Y-%m-%dT%H:%M:%SZ"
_RECORD = re.compile(r"([0-9a-f]{40}) on main's ([0-9a-f]{40})(?![0-9a-f])")
_BEFORE_REVIEW = re.compile(r"^Merging before their review: (.+)$", re.MULTILINE)
_SKIPPED = re.compile(r"""\bSKIPPED_REVIEW=["']?yes\b""")
_CARD = re.compile(r"DRE-[0-9]+", re.IGNORECASE)
#: A draft can't merge, and only GraphQL takes the draft mark off.
_READY = """mutation($id: ID!) {
  markPullRequestReadyForReview(input: {pullRequestId: $id}) { pullRequest { isDraft } }
}"""
#: When each comment was last edited, or null for never. Only GraphQL says it.
_EDITED = """query($ids: [ID!]!) {
  nodes(ids: $ids) { ... on IssueComment { id lastEditedAt } }
}"""


class GitHubError(RuntimeError):
    """A call GitHub refused or did not answer. `status` is 0 when it gave none."""

    def __init__(self, status: int, what: str):
        super().__init__(f"{what} (HTTP {status})" if status else what)
        self.status = status


class GitHub:
    """GitHub through `gh`. The qa-bot App may not read Actions, so those reads use
    the workflow's own token."""

    def _run(self, args: list, body: Optional[dict] = None, path: str = "") -> Any:
        env = dict(os.environ)
        if "/actions/" in path and env.get("WORKFLOW_TOKEN"):
            env["GH_TOKEN"] = env["WORKFLOW_TOKEN"]
        # B603/B607: fixed-arg gh call, shell=False; "gh" resolves via PATH on the
        # runner by design.
        try:
            done = subprocess.run(  # nosec B603 B607
                ["gh", "api", *args], capture_output=True, text=True, check=False,
                timeout=120, env=env, input=None if body is None else json.dumps(body))
        except (OSError, subprocess.SubprocessError) as e:
            raise GitHubError(0, f"gh did not answer for {path}: {e}") from e
        if done.returncode != 0:
            # All of what GitHub said: a rule's reason comes below its first line. A hint
            # is `gh`'s own.
            words = re.split(r"(?m)^hint:", done.stderr or "", maxsplit=1)[0]
            found = _STATUS.search(words)
            said = _line(_STATUS.sub("", words)).removeprefix("gh: ")
            raise GitHubError(int(found.group(1)) if found else 0,
                              f"{path} failed" + (f": {said}" if said else ""))
        if not done.stdout.strip():
            return {}
        try:
            return json.loads(done.stdout)
        except ValueError as e:
            raise GitHubError(0, f"{path} did not answer with JSON") from e

    def get(self, path: str) -> Any:
        return self._run([path], path=path)

    def send(self, method: str, path: str, body: Optional[dict]) -> Any:
        if body is None:
            return self._run(["-X", method, path], path=path)
        return self._run(["-X", method, path, "--input", "-"], body, path)


class GateScript:
    """The gate's own script, run again for one member (`evaluate_and_merge.sh`).

    `check` runs it up to its decision and no further. `finish` runs what follows a
    merge, with the facts that decision left behind."""

    def __init__(self, script: str, scratch: str, repo: str, github: Any):
        self.script, self.scratch, self.repo, self.github = script, scratch, repo, github

    def _facts(self, number: int) -> str:
        return os.path.join(self.scratch, f"merge-set-facts-{number}.sh")

    def _run(self, mode: str, number: int, **more: str) -> str:
        said = os.path.join(self.scratch, f"merge-set-{mode}-{number}.txt")
        if os.path.exists(said):
            os.unlink(said)
        env = {**os.environ, "PR": str(number), "MERGE_SET_MODE": mode, "MERGE_SET_SAYS": said,
               "MERGE_SET_FACTS": self._facts(number), **more}
        done = subprocess.run(  # nosec B603 B607
            ["bash", self.script], env=env, check=False, stdout=sys.stderr)
        if done.returncode != 0 or not os.path.exists(said):
            return ""
        with open(said, encoding="utf-8") as fh:
            return fh.read().strip()

    def check(self, number: int) -> str:
        return self._run("check", number)

    def skipped(self, number: int) -> bool:
        """Whether the decision `check` left was to merge it before its review."""
        try:
            with open(self._facts(number), encoding="utf-8") as fh:
                return bool(_SKIPPED.search(fh.read()))
        except OSError:
            return False

    def finish(self, number: int, facts: Optional[dict] = None) -> None:
        """`facts` stands in for what `check` left, when that run is gone."""
        if facts is None:
            self._run("finish", number)
            return
        with open(self._facts(number), "w", encoding="utf-8") as fh:
            fh.writelines(f"{k}={shlex.quote(v)}\n" for k, v in facts.items())
        self._run("finish", number, MERGE_SET_AGAIN="yes")

    def holds(self, number: int, head: str) -> bool:
        """Whether this pull request holds the merge slot at this commit now."""
        try:
            record = merge_slot.read_slot(self.repo).record
            if not record or not record["held"] or record["pr"] != number:
                return False
            return merge_slot.holds_at(record, number, head, merge_slot.first_parent_if_moved(
                self.repo, record["head"], head))
        except merge_slot.Unreadable as e:
            print(f"merge-set: the merge slot was not read: {_line(e)}", file=sys.stderr)
            return False

    def release(self, number: int) -> None:
        """The slot given back and the sweep woken, as after any merge. A wake that is
        lost costs minutes: the sweep's own clock hands the slot on."""
        slot = os.path.join(os.path.dirname(os.path.abspath(__file__)), "merge_slot.py")
        subprocess.run(  # nosec B603
            [sys.executable, slot, "release", "--repo", self.repo, "--pr", str(number)],
            check=False, stdout=sys.stderr)
        try:
            self.github.send("POST", f"repos/{self.repo}/dispatches", {
                "event_type": "reconcile", "client_payload": {"reason": "merge-slot"}})
        except GitHubError as e:
            print(f"merge-set: the sweep was not woken: {_line(e)}", file=sys.stderr)


class Sets:
    """Every step of a set in one repo. `clear(number, head)` answers whether GitHub may
    merge that head server-side (`server_merge_check.py`)."""

    def __init__(self, *, repo: str, base: str, qa_login: str, declaration: Any,
                 github: Any, gate: Any, clear: Callable[[int, str], bool],
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 pause: Callable[[float], None] = time.sleep):
        self.repo, self.base, self.qa = repo, base, qa_login
        self.declaration, self.size = declaration, merge_set.set_size(declaration)
        self.github, self.gate, self.clear = github, gate, clear
        self.now, self.pause = now, pause

    # -- reads -------------------------------------------------------------

    def _get(self, path: str) -> Any:
        return self.github.get(f"repos/{self.repo}/{path}")

    def _send(self, method: str, path: str, body: Optional[dict] = None) -> Any:
        return self.github.send(method, f"repos/{self.repo}/{path}", body)

    def _all(self, path: str, key: str = "") -> list:
        """Every page of a list. A list too long to read whole is an error, never a part."""
        found: list = []
        joint = "&" if "?" in path else "?"
        for page in range(1, _PAGES + 1):
            answer = self._get(f"{path}{joint}per_page={_PAGE}&page={page}")
            batch = answer.get(key) if key else answer
            if not isinstance(batch, list):
                raise GitHubError(0, f"{path} did not answer with a list")
            found += batch
            if len(batch) < _PAGE:
                return found
        raise GitHubError(0, f"{path} is longer than {_PAGES} pages")

    def _tip(self) -> str:
        return self._get(f"git/ref/heads/{self.base}")["object"]["sha"]

    def _ours(self, pull: dict) -> bool:
        return (pull["head"]["ref"] == merge_set.BRANCH
                and self._same_repo(pull)
                and self._by_the_gate(pull))

    def _by_the_gate(self, one: dict) -> bool:
        """Whether the merge bot wrote this. REST gives an App's login with its `[bot]`, as
        `--qa-login` does, and the two must be the same to the letter."""
        return bool(self.qa) and (one.get("user") or {}).get("login") == self.qa

    def _same_repo(self, pull: dict) -> bool:
        return ((pull["head"].get("repo") or {}).get("full_name") or "") == self.repo

    def _chain(self, tip: str, base: str) -> list[Member]:
        """What the branch holds, commit by commit from its tip back to `base`."""
        commits, at = [], tip
        while at != base and len(commits) <= merge_set.MOST:
            one = self._get(f"git/commits/{at}")
            commits.append({"sha": one["sha"], "parents": one["parents"],
                            "commit": {"message": one["message"]}})
            if not one["parents"]:
                break
            at = one["parents"][0]["sha"]
        return merge_set.read_chain(commits, base, tip)

    def _notes(self, number: int) -> list:
        return [c for c in self._all(f"issues/{number}/comments")
                if self._by_the_gate(c)]

    @staticmethod
    def _waiting_since(notes: Sequence[dict], head: str) -> str:
        """When the gate first said this commit waits, or "" when it never did."""
        found = [c["created_at"] for c in notes
                 if merge_slot.waiting_head(merge_gate.first_line(c.get("body"))) == head]
        return min(found) if found else ""

    @staticmethod
    def _goes_alone(notes: Sequence[dict], head: str) -> bool:
        """It was told so at this commit, or its sets there were dropped too often."""
        def told(opener: str) -> int:
            return sum(merge_gate.opens_with_marker(c.get("body"), opener + head) for c in notes)
        return told(ALONE) > 0 or told(DROPPED) >= MOST_DROPS

    def _record(self, number: int) -> list:
        """What the gate wrote on a set's own pull request, and nobody has edited. A comment
        GitHub does not answer for is left out."""
        notes, never = self._notes(number), set()
        for start in range(0, len(notes), _PAGE):
            answer = self.github.send("POST", "graphql", {"query": _EDITED, "variables": {
                "ids": [c["node_id"] for c in notes[start:start + _PAGE]]}})
            nodes = (answer.get("data") or {}).get("nodes")
            if not isinstance(nodes, list):
                raise GitHubError(0, f"#{number}'s record did not say whether it was edited")
            never |= {n["id"] for n in nodes if n and "id" in n
                      and n.get("lastEditedAt", "unread") is None}
        return [c for c in notes if c["node_id"] in never]

    @staticmethod
    def _recorded(record: Sequence[dict], opener: str) -> Optional[tuple[str, str, str]]:
        """The newest `opener` line: the set's commit, the `main` it was made on, and the
        whole note."""
        for note in sorted(record, key=lambda c: c["id"], reverse=True):
            line = merge_gate.first_line(note.get("body"))
            found = _RECORD.fullmatch(line.removeprefix(opener)) if line.startswith(opener) else None
            if found:
                return found.group(1), found.group(2), note["body"]
        return None

    def _members_of(self, made: Optional[tuple]) -> list[Member]:
        """The members of the set the gate made, or none when they can't be read."""
        try:
            return self._chain(made[0], made[1]) if made else []
        except (GitHubError, ChainError):
            return []

    def _on_main(self, sha: str, main: str) -> bool:
        return self._get(f"compare/{sha}...{main}").get("status") in ("ahead", "identical")

    def _reviews(self, number: int) -> list:
        """The newest review and the newest verification, to see whether either changed."""
        notes = self._notes(number)
        found = [merge_gate.latest_verdict_record(notes, self.qa, marker)
                 for marker in (merge_gate.CRITIC_MARKER, merge_gate.VERIFIER_MARKER)]
        return [(c["id"], c.get("body")) if c else None for c in found]

    def _approver(self, notes: Sequence[dict], head: str) -> str:
        """Who approved it, and at which commit when that was an earlier one."""
        line = merge_gate.first_line(merge_gate.latest_verdict_comment(
            notes, self.qa, merge_gate.CRITIC_MARKER))
        if merge_gate.verdict_token(line, merge_gate.CRITIC_MARKER) != "APPROVE":
            return ""
        seen = merge_gate.verdict_sha(line) or ""
        return self.qa if seen and head.startswith(seen) else f"{self.qa}, at `{seen[:12]}`"

    def _candidate(self, pull: dict) -> Candidate:
        files = self._all(f"pulls/{pull['number']}/files")
        paths = {f["filename"] for f in files}
        paths |= {f["previous_filename"] for f in files if f.get("previous_filename")}
        count = pull.get("changed_files")
        if count is None:  # the list of pull requests leaves it out
            count = self._get(f"pulls/{pull['number']}").get("changed_files")
        return Candidate(pull["number"], pull["head"]["sha"], pull["head"]["ref"],
                         (pull.get("user") or {}).get("login") or "", frozenset(paths),
                         count == len(files))

    # -- writes ------------------------------------------------------------

    def _close(self, number: int) -> None:
        self._send("PATCH", f"pulls/{number}", {"state": "closed"})

    def _delete(self, branch: str) -> None:
        self._send("DELETE", f"git/refs/heads/{branch}")

    def _take_apart(self, pull: dict) -> None:
        """Closed, and its branch deleted. Either is enough: GitHub closes the pull request of
        a deleted branch, and the next set deletes a branch left alone. Each that fails is
        logged, and only both failing is an error."""
        failed = []
        for step, what in ((self._close, pull["number"]), (self._delete, pull["head"]["ref"])):
            try:
                step(what)
            except GitHubError as e:
                failed.append(e)
                print(f"merge-set: #{pull['number']} was not all cleared away: {_line(e)}",
                      file=sys.stderr)
        if len(failed) == 2:
            raise failed[0]

    def _go_alone(self, member: Any, why: str) -> None:
        """Keep it out of sets at this commit. A new commit may share again."""
        self._send("POST", f"issues/{member.number}/comments", {"body": (
            f"{ALONE}{member.head}\n\n{why} The merge gate tests this one on its own when "
            "its turn comes. A new commit may share a set again.")})

    def _leave_out(self, member: Member, others: Sequence[Member], notes: Sequence[dict]) -> None:
        """It hears once at each commit. A note that does not post never stops the run."""
        if any(merge_gate.opens_with_marker(c.get("body"), LEFT_OUT + member.head) for c in notes):
            return
        why = f"it conflicts with `{self.base}`"
        if others:
            why += f" or with {', '.join(f'#{m.number}' for m in others)}, already in the set"
        try:
            self._write(member.number, (
                f"{LEFT_OUT}{member.head}\n\nThis pull request was left out of a set because "
                f"{why}. The others go on without it. It keeps its place in line, and a new "
                "commit without the conflict may share a set again."))
        except GitHubError as e:
            print(f"merge-set: #{member.number} was not told: {_line(e)}", file=sys.stderr)

    def _went_alone(self, member: Any, why: str) -> bool:
        """`_go_alone`, and whether its note posted. The caller tells one that did not get it
        that its set was dropped."""
        try:
            self._go_alone(member, why)
            return True
        except GitHubError as e:
            print(f"merge-set: #{member.number} was not sent alone: {_line(e)}", file=sys.stderr)
            return False

    def _tell(self, members: Sequence[Member], why: str) -> None:
        """Each one hears that its set was dropped. The notes also count how often. One that
        does not post never stops the run."""
        for member in members:
            try:
                self._send("POST", f"issues/{member.number}/comments", {"body": (
                    f"{DROPPED}{member.head}\n\nThis pull request was being tested with others "
                    f"and nothing merged: {why}. It keeps its place in line.")})
            except GitHubError as e:
                print(f"merge-set: #{member.number} was not told: {_line(e)}", file=sys.stderr)

    def _write(self, number: int, body: str) -> None:
        self._send("POST", f"issues/{number}/comments", {"body": body})

    # -- form --------------------------------------------------------------

    def form(self, leader: int, head: str) -> dict:
        if self.size < 2:
            return {"set": "none", "reason": "sets are switched off in this repo"}
        try:
            return self._form(leader, head)
        except (GitHubError, ChainError) as e:
            return {"set": "none", "reason": f"no set was made: {_line(e)}"}

    def _form(self, leader: int, head: str) -> dict:
        started = self.now()
        pulls = [p for p in self._all("pulls?state=open")
                 if p["base"]["ref"] == self.base and self._same_repo(p)]
        first = next((p for p in pulls if p["number"] == leader), None)
        if first is None or first["head"]["sha"] != head:
            return {"set": "none", "reason": f"#{leader} is no longer open at {head}"}
        notes = {leader: self._notes(leader)}
        testing = self._clear_away(leader, head, pulls)
        if testing:
            return testing
        if self._goes_alone(notes[leader], head):
            return {"set": "none", "reason": f"#{leader} goes alone at this commit"}
        lead = self._candidate(first)
        if merge_set.alone_because(lead, self._folders()):
            return {"set": "none",
                    "reason": merge_set.alone_because(lead, self._folders())}

        line, unasked = [], []
        for pull in pulls:
            number, at = pull["number"], pull["head"]["sha"]
            if number == leader or pull.get("draft") is not False or self._ours(pull):
                continue
            notes[number] = self._notes(number)
            if self._goes_alone(notes[number], at):
                continue
            since = self._waiting_since(notes[number], at)
            if since:
                line.append((since, number, pull))
            else:
                unasked.append((not self._approver(notes[number], at), number, pull))
        line.sort(key=lambda one: one[:2])
        unasked.sort(key=lambda one: one[:2])
        waiting = [self._candidate(p) for _, _, p in line]
        chosen = self._choose(lead, waiting)
        if len(chosen) < self.size:
            ready = self._ready(chosen, [p for _, _, p in unasked], started)
            if ready:
                chosen = self._choose(lead, waiting + ready)
        by_number = {p["number"]: p for p in pulls}
        return self._make(leader, [(by_number[c.number], c.paths) for c in chosen], notes)

    def _folders(self) -> tuple:
        named = self.declaration.get("order_sensitive_paths") or []
        return tuple(f for f in named if isinstance(f, str) and f)

    def _ready(self, chosen: list[Candidate], unasked: list[dict],
               started: datetime) -> list[Candidate]:
        """Those that fill the set and have not asked for their turn yet (DRE-13521), the
        approved first. The gate's own script decides on each, as it does at the landing, so
        one it holds never joins and costs the others their run."""
        found: list[Candidate] = []
        asked = 0
        for pull in unasked:
            if len(chosen) + len(found) >= self.size or asked >= MOST_ASKED or (
                    self.now() - started).total_seconds() >= FORM_SECONDS:
                break
            if not pull["head"]["ref"].startswith(merge_set.CARD_PREFIX):
                continue
            one = self._candidate(pull)
            together = [*chosen, *found]
            fits = merge_set.choose(together[0], [*together[1:], one], self.size, self._folders())
            if one.number in fits.left or self._checks(one.head)[0] != "green":
                continue
            asked += 1
            if self.gate.check(one.number) == "merge":
                found.append(one)
        return found

    def _choose(self, lead: Candidate, waiting: list[Candidate]) -> list[Candidate]:
        """The members GitHub may merge. One it may not is left out and the next asked."""
        asked: dict[int, bool] = {}
        while True:
            members = merge_set.choose(lead, waiting, self.size, self._folders()).members
            if len(members) < 2:
                return members
            for one in members:
                if one.number not in asked:
                    # The gate has just read the leader's checks. The others' may have been
                    # started again, or gone red, since their waiting notes.
                    asked[one.number] = self.clear(one.number, one.head) and (
                        one is lead or self._checks(one.head)[0] == "green")
            if not asked[lead.number]:
                return [lead]
            refused = {n for n, good in asked.items() if not good}
            if not refused & {m.number for m in members}:
                return members
            waiting = [w for w in waiting if w.number not in refused]

    def _clear_away(self, leader: int, head: str, pulls: list) -> Optional[dict]:
        """The leader's own set still being tested, as an answer. Any other set is one an
        earlier holder left behind, and goes."""
        refs = self._get(f"git/matching-refs/heads/{merge_set.BRANCH}")
        if not any(r["ref"] == f"refs/heads/{merge_set.BRANCH}" for r in refs):
            return None
        pull = next((p for p in pulls if p["head"]["ref"] == merge_set.BRANCH), None)
        if pull is None:
            self._delete(merge_set.BRANCH)
            return None
        if not self._ours(pull):
            return {"set": "none", "reason": f"#{pull['number']} holds {merge_set.BRANCH}, "
                    "and the merge gate did not open it"}
        if not self._still_good(pull, Member(leader, head)):
            record = self._record(pull["number"])
            made, landing = self._recorded(record, MADE), self._recorded(record, LANDING)
            landed = landing is not None and self._on_main(landing[0], self._tip())
            self._take_apart(pull)
            if not landed:  # a landed one is finished when the sweep sends it to the gate
                self._tell(self._members_of(made), "it was no longer current")
            return None
        if not self._late(pull):
            return {"set": "testing", "pull": pull["number"]}
        self._take_apart(pull)
        self._go_alone(Member(leader, head), self._too_long())
        return {"set": "none", "reason": self._too_long()}

    def _still_good(self, pull: dict, leader: Member) -> bool:
        try:
            return self._chain(pull["head"]["sha"], self._tip())[0] == leader
        except ChainError:
            return False

    def _late(self, pull: dict) -> bool:
        made = datetime.strptime(pull["created_at"], _TIME).replace(tzinfo=timezone.utc)
        return (self.now() - made).total_seconds() > LONGEST_MINUTES * 60

    @staticmethod
    def _too_long() -> str:
        return f"Its set's checks took more than {LONGEST_MINUTES} minutes."

    def _make(self, leader: int, wanted: list, notes: dict) -> dict:
        """The branch, one merge per member, and its draft. `wanted` is each member's pull
        request and the paths it changes, leader first."""
        if len(wanted) < 2:
            return {"set": "none", "reason": f"nothing that waits may share with #{leader}"}
        tip, branch = self._tip(), merge_set.BRANCH
        self._send("POST", "git/refs", {"ref": f"refs/heads/{branch}", "sha": tip})
        made: dict = {}
        try:
            members, at = self._merge_each(branch, wanted, tip, notes)
            if not members:
                self._delete(branch)
                return {"set": "none", "reason": f"#{leader} conflicts with {self.base}",
                        "nudge": wanted[1][0]["number"]}
            if len(members) < 2:
                self._delete(branch)
                return {"set": "none", "reason": "GitHub could not merge them together"}
            approvers = {m.number: self._approver(notes[m.number], m.head) for m in members}
            body = merge_set.describe(members, approvers, tip, self._visitors(members, wanted))
            named = ", ".join(f"#{m.number}" for m in members)
            made = self._send("POST", "pulls", {
                "title": f"Merge set: {named}", "head": branch, "base": self.base,
                "body": body, "draft": True})
            # The commit is the one the merge itself answered with. Only it may land.
            self._write(made["number"], f"{MADE}{at} on main's {tip}")
        except (GitHubError, ChainError):
            if made:
                self._take_apart(made)
            else:
                self._delete(branch)
            raise
        return {"set": "formed", "pull": made["number"],
                "members": [m.number for m in members], "tip": tip}

    def _merge_each(self, branch: str, wanted: list, tip: str,
                    notes: dict) -> tuple[list[Member], str]:
        """The members, and the commit the last merge answered with. One that conflicts is
        told and left out, and there are no members when that is the leader. Each merge must be made
        of exactly the commit before it, `main`'s `tip` for the first, and its member's head.
        Anything else is a ChainError, and no set is made."""
        members: list[Member] = []
        at = tip
        owner = self.repo.split("/")[0]
        for pull, _ in wanted:
            number, head = pull["number"], pull["head"]["sha"]
            subject = merge_set.merge_subject(number, f"{owner}/{pull['head']['ref']}")
            try:
                made = self._send("POST", "merges", {
                    "base": branch, "head": head,
                    "commit_message": f"{subject}\n\n{pull.get('title') or ''}"})
            except GitHubError as e:
                if e.status != 409:
                    raise
                self._leave_out(Member(number, head), members, notes[number])
                if not members:
                    return [], ""
                continue
            if made.get("sha"):  # GitHub answers with nothing when there is nothing to merge
                if [p.get("sha") for p in made.get("parents") or []] != [at, head]:
                    raise ChainError(f"#{number}'s merge is not of {at} and {head}")
                members.append(Member(number, head))
                at = made["sha"]
            elif not members:
                raise ChainError(f"#{number} has nothing left to merge")
        return members, at

    @staticmethod
    def _visitors(members: list[Member], wanted: list) -> str:
        """The What's new line of the member that changes the website, read by the
        pipeline's own reader and written in its plain form. There is at most one member:
        two would both change the record of who read it, and never share."""
        kept = {m.number for m in members}
        for pull, paths in wanted:
            if pull["number"] in kept and any(p.startswith(WEBSITE) for p in paths):
                try:
                    entries = whats_new.parse_lines(pull.get("body") or "")
                except whats_new.WhatsNewError:
                    return ""
                if not entries:  # it says `none`
                    return ""
                one = entries[0]
                said = [f"What's new: {one.kind}, {one.audience}: {one.title}", one.body,
                        f"(open: {one.open})" if one.open else ""]
                return " ".join(part for part in said if part)
        return ""

    # -- land --------------------------------------------------------------

    def land(self, number: int) -> dict:
        try:
            pull = self._get(f"pulls/{number}")
            if not self._ours(pull):
                return {"set": "none", "reason": f"#{number} is not a set"}
            record = self._record(number)
            landing = self._recorded(record, LANDING)
            if landing and self._on_main(landing[0], self._tip()):
                return self._finish_again(pull, record, landing)
            if pull.get("state") != "open":
                if landing and not self._is_over(record, landing[0]):
                    self._write(number, f"{OVER}{landing[0]}\n\nIt never landed.")
                return {"set": "none", "reason": f"#{number} is not an open set"}
            return self._land(pull, self._recorded(record, MADE))
        except GitHubError as e:
            return {"set": "waiting", "reason": _line(e)}

    def _drop(self, pull: dict, reason: str, tell: Sequence[Member] = ()) -> dict:
        """The set taken apart, and its leader sent back to the gate. The leader is read
        from the title, which anyone may edit: it picks who is asked about next, and
        never what may merge. `tell` is every member with no other note about it."""
        self._take_apart(pull)
        self._tell(tell, reason)
        first = _NUMBER.search(pull.get("title") or "")
        answer = {"set": "dropped", "reason": reason}
        return {**answer, "nudge": int(first.group(1))} if first else answer

    def _land(self, pull: dict, made: Optional[tuple]) -> dict:
        if self.size < 2:
            return self._drop(pull, "sets are switched off in this repo", self._members_of(made))
        tip, main = pull["head"]["sha"], self._tip()
        if made is None or made[0] != tip:
            return self._drop(pull, "its branch is not at the commit the merge gate recorded",
                              self._members_of(made))
        try:
            members = self._chain(tip, main)
        except ChainError as e:
            return self._drop(pull, f"it is no longer {self.base} and its members: {_line(e)}",
                              self._members_of(made))
        state, red = self._checks(tip)
        if state == "waiting":
            if self._late(pull):
                why = f"{self._too_long()} It was {self._waited_for(tip)}."
                self._go_alone(members[0], why)
                return self._drop(pull, why.rstrip("."), members[1:])
            return {"set": "waiting", "reason": "its checks have not all finished"}
        if state == "canceled":
            named = ", ".join(f"`{_line(n).replace('`', '')}`" for n in red)
            return self._drop(pull, f"{named} was canceled and none failed", members)
        if state == "red":
            return self._split(pull, members, red)
        missed = self._not_run(tip, members)
        if missed:
            # A smaller set would leave the same ones out, so none is tried.
            named = ", ".join(f"`{_line(n).replace('`', '')}`" for n in missed)
            for one in members:
                self._go_alone(one, f"Its set's own checks left out {named}.")
            return self._drop(pull, f"its checks left out {', '.join(missed)}")
        return self._move(pull, members, main)

    def _reports(self, sha: str) -> tuple[list, list]:
        return (self._all(f"commits/{sha}/check-runs", "check_runs"),
                self._all(f"actions/runs?head_sha={sha}", "workflow_runs"))

    def _not_run(self, tip: str, members: list[Member]) -> list:
        """The checks that ran on a member and did not run on the set. A skipped one did
        not run. The member's own review and verification are not asked of the set."""
        def ran(sha: str) -> set:
            checks, runs = self._reports(sha)
            counted, _ = merge_gate.gating_check_runs(checks, runs)
            return {c.get("name") or "a check" for c in counted
                    if c.get("status") == "completed" and c.get("conclusion") != "skipped"
                    and not self._reviews_one(c, runs)}
        wanted: set = set().union(*(ran(m.head) for m in members))
        return sorted(wanted - ran(tip))

    @staticmethod
    def _reviews_one(check: dict, runs: list) -> bool:
        """Whether this check is one of REVIEW_CHECKS, all three facts the same."""
        suite = (check.get("check_suite") or {}).get("id")
        path = next((r.get("path") for r in runs
                     if suite is not None and r.get("check_suite_id") == suite), None)
        return (check.get("name"), (check.get("app") or {}).get("slug"), path) in REVIEW_CHECKS

    def _checks(self, sha: str) -> tuple[str, list]:
        """`green`, `red` with the names that failed, `canceled` with the names when nothing
        failed, or `waiting`. Green is the gate's own reading (`merge_gate.precheck`). Red
        waits for every check, so the note names all."""
        checks, runs = self._reports(sha)
        if merge_gate.precheck(checks, runs) is None:
            return "green", []
        counted, _ = merge_gate.gating_check_runs(checks, runs)
        if not counted or merge_gate.unfinished_runs(runs) or any(
                c.get("status") != "completed" for c in counted):
            return "waiting", []
        ended = [(c.get("name") or "a check", c.get("conclusion") or "") for c in counted
                 if (c.get("conclusion") or "") not in merge_gate.GREEN_CONCLUSIONS]
        # A canceled check is unknown, not red (canceled_check.py).
        failed = sorted({name for name, how in ended if how != "cancelled"})
        if ended and not failed:
            return "canceled", sorted({name for name, _ in ended})
        return "red", failed

    def _waited_for(self, sha: str) -> str:
        """The checks that have not finished, by name, for the note that ends the wait."""
        checks, runs = self._reports(sha)
        counted, _ = merge_gate.gating_check_runs(checks, runs)
        names = {c.get("name") or "a check" for c in counted if c.get("status") != "completed"}
        names = names or {r.get("path") or "a run" for r in merge_gate.unfinished_runs(runs)}
        named = ", ".join(f"`{_line(n).replace('`', '')}`" for n in sorted(names))
        return f"still waiting for {named or 'its first check'}"

    def _starts_late(self, sha: str) -> bool:
        """Whether a check runs again on a set that was green: one that starts when a pull
        request is marked ready. GitHub may take a moment to list it."""
        for look in range(MOST_LOOKS):
            if look:
                self.pause(MARK_SECONDS)
            if self._checks(sha)[0] == "waiting":
                return True
        return False

    def _split(self, pull: dict, members: list[Member], red: list) -> dict:
        halves = merge_set.split(members)
        again, alone = halves if halves else ([], members)
        named = ", ".join(f"#{m.number}" for m in members)
        failed = ", ".join(f"`{_line(n).replace('`', '')}`" for n in red)
        for one in alone:
            self._go_alone(one, f"{named} were tested together and failed {failed}.")
        self._take_apart(pull)
        answer = {"set": "split", "members": [], "alone": [m.number for m in alone]}
        if again:
            made = self._again(again)
            if made["set"] == "formed":
                return {**answer, "members": made["members"], "pull": made["pull"]}
            self._tell(again, "its first half could not be tested again")
        return {**answer, "nudge": members[0].number}

    def _again(self, members: list[Member]) -> dict:
        """The same members at the same commits, or no set."""
        try:
            wanted, notes = [], {}
            for member in members:
                pull = self._get(f"pulls/{member.number}")
                if pull["state"] != "open" or pull["head"]["sha"] != member.head:
                    return {"set": "none"}
                wanted.append((pull, self._candidate(pull).paths))
                notes[member.number] = self._notes(member.number)
            return self._make(members[0].number, wanted, notes)
        except (GitHubError, ChainError) as e:
            print(f"merge-set: the first half was not made again: {_line(e)}", file=sys.stderr)
            return {"set": "none"}

    def _decide(self, members: list[Member]) -> dict[int, str]:
        """The gate's decision on each member, slow because it is the whole gate. Asking
        stops at the first that may not merge."""
        decided: dict[int, str] = {}
        for member in members:
            decided[member.number] = self.gate.check(member.number)
            if decided[member.number] != "merge":
                break
        return decided

    def _still_agreed(self, members: list[Member], seen: dict, decided: dict) -> bool:
        """Every member's reviews read again. The gate is asked again about one whose
        reviews changed since it answered, until a whole look finds no change."""
        for _ in range(MOST_LOOKS):
            changed = False
            for member in members:
                now = self._reviews(member.number)
                if now != seen[member.number]:
                    changed, seen[member.number] = True, now
                    decided[member.number] = self.gate.check(member.number)
                    if decided[member.number] != "merge":
                        return True  # landing_refusal names it
            if not changed:
                return True
        return False

    def _move(self, pull: dict, members: list[Member], tested_on: str) -> dict:
        """`main` to the tested commit. The gate's decision on each comes first, because it
        is slow. The reviews, what GitHub says of each, whose turn it is and where `main`
        is are read last."""
        number, tip = pull["number"], pull["head"]["sha"]
        seen = {m.number: self._reviews(m.number) for m in members}
        decided = self._decide(members)
        agreed, landing = True, len(decided) == len(members) and set(decided.values()) == {"merge"}
        if landing:
            early = ", ".join(f"#{m.number}" for m in members if self.gate.skipped(m.number))
            self._write(number, f"{LANDING}{tip} on main's {tested_on}\n\n"
                        f"Merging before their review: {early or 'none'}")
            agreed = self._still_agreed(members, seen, decided)
        live = {}
        for member in members:
            now = self._get(f"pulls/{member.number}")
            live[member.number] = {
                "state": now["state"], "draft": now["draft"], "head": now["head"]["sha"],
                "base": now["base"]["ref"], "decision": decided.get(member.number)}
        lead = members[0]
        why = "" if agreed else "its members' reviews keep changing"
        if not why and landing and not self.gate.holds(lead.number, lead.head):
            why = f"#{lead.number} no longer holds the merge slot"
        why = why or merge_set.landing_refusal(
            members, live, size=self.size, tested_on=tested_on, main_now=self._tip(),
            base_ref=self.base)
        if why:
            # Asked again it would answer the same, and the next set would be tested for
            # nothing. The leader needs no note for an answer: its own turn at the gate says
            # why. With no answer its turn would only bring it back here.
            alone = [m for m in members if m.number in decided and decided[m.number] != "merge"
                     and live[m.number]["head"] == m.head
                     and (m is not lead or not decided[m.number])]
            if landing:
                self._write(number, f"{OVER}{tip}\n\nIt did not land.")
            alone = [m for m in alone if self._went_alone(
                m, "The merge gate would not merge it with its set." if decided[m.number] else
                "The merge gate gave no answer on it when its set was ready to land.")]
            return self._drop(pull, why, [m for m in members if m not in alone])
        try:
            self._send("PATCH", f"git/refs/heads/{self.base}", {"sha": tip, "force": False})
        except GitHubError as e:
            # An error can hide a move that was made. Only `main` itself says.
            at = self._tip()
            if e.status == 422 and at == tested_on:
                return self._through_its_pull(pull, members, tested_on)
            refused = at == tested_on
            if refused:  # `main` never moved, so the same set would be refused again
                self._go_alone(lead, "GitHub would not move main to its tested set.")
            if refused or not self._on_main(tip, at):
                return self._drop(pull, f"GitHub refused the move: {_line(e)}",
                                  members[1:] if refused else members)
        return self._finish(pull, members, tip)

    def _through_its_pull(self, pull: dict, members: list[Member], tested_on: str) -> dict:
        """Where `main` takes a change only through a pull request, the set's own is merged
        (DRE-13521), at the tested commit and no other. That adds one merge commit, and its
        files are the tested ones, because the set was made on `main`'s last commit.

        GitHub holds the set's commit to the one named here, and not `main`'s. So `main` is
        read last, and again from the merge: a change that slipped in between is said on the
        set. A lock that also asks for an up-to-date branch leaves no such moment.

        Where the lock requires a check that starts when a pull request is marked ready,
        GitHub refuses until it has finished. The set then waits as it did for its other
        checks, no longer than `LONGEST_MINUTES` in all, and is merged by the next run."""
        number, tip = pull["number"], pull["head"]["sha"]
        named = ", ".join(f"#{m.number}" for m in members)
        try:
            if pull["draft"]:  # a run that stopped here has taken the mark off already
                answer = self.github.send("POST", "graphql", {
                    "query": _READY, "variables": {"id": pull["node_id"]}})
                if answer.get("errors"):
                    raise GitHubError(0, f"#{number} stayed a draft: {_line(answer['errors'])}")
            if self._tip() != tested_on:
                return self._drop(pull, f"{self.base} moved while it was landing", members)
            self._send("PUT", f"pulls/{number}/merge", {
                "sha": tip, "merge_method": "merge",
                "commit_title": merge_set.merge_subject(
                    number, f"{self.repo.partition('/')[0]}/{merge_set.BRANCH}"),
                "commit_message": f"Merge set: {named}"})
        except GitHubError as e:
            at = self._tip()
            refused = at == tested_on
            if refused and self._starts_late(tip):
                return {"set": "waiting", "reason": "a check started when it was marked ready"}
            # A rule's refusal would meet the next set of them too, so none shares again at
            # this commit. Any other error, such as no answer, sends only the leader alone.
            alone = members if refused and e.status in (405, 422) else (
                members[:1] if refused else [])
            why = f"GitHub would not merge its tested set: {_line(e)}."
            alone = [m for m in alone if self._went_alone(m, why)]
            if refused or not self._on_main(tip, at):
                return self._drop(pull, f"GitHub refused the merge: {_line(e)}",
                                  [m for m in members if m not in alone])
        self._say_what_it_joined(number, tip, tested_on)
        return self._finish(pull, members, tip)

    def _say_what_it_joined(self, number: int, tip: str, tested_on: str) -> None:
        """A line on the set when `main` had moved under it. It has landed, so nothing here
        may stop the run: `main`'s own checks test what came of it."""
        try:
            made = self._get(f"git/commits/{self._tip()}")
            parents = [p["sha"] for p in made["parents"]]
            if parents[1:] == [tip] and parents[0] != tested_on:
                self._write(number, f"{BESIDE}{tip}\n\nIt was tested on {tested_on} and merged "
                            f"onto {parents[0]}. The checks on {self.base} test the two together.")
        except GitHubError as e:
            print(f"merge-set: what the set joined was not read: {_line(e)}", file=sys.stderr)

    def _finish_again(self, pull: dict, record: list, landing: tuple) -> dict:
        """A set that landed, in a run that stopped before every member was finished, or
        before GitHub marked them all. Its members are read from the merges on `main`."""
        tip, tested_on, note = landing
        if self._is_over(record, tip):
            return {"set": "none", "reason": f"#{pull['number']} landed and is finished"}
        try:
            members = self._chain(tip, tested_on)
        except ChainError as e:
            return {"set": "none", "reason": f"what landed was not read: {_line(e)}"}
        done = {m.number for m in members if any(merge_gate.opens_with_marker(
            c.get("body"), self._finished(m.number, tip)) for c in record)}
        early = _BEFORE_REVIEW.search(note)
        skipped = {int(n) for n in _NUMBER.findall(early.group(1))} if early else set()
        return self._finish(pull, members, tip, done=done, skipped=skipped)

    @staticmethod
    def _finished(number: int, tip: str) -> str:
        return f"{FINISHED}#{number} of this set @{tip}"

    @staticmethod
    def _is_over(record: Sequence[dict], tip: str) -> bool:
        return any(merge_gate.opens_with_marker(c.get("body"), OVER + tip) for c in record)

    def _finish(self, pull: dict, members: list[Member], tip: str,
                done: Optional[set] = None, skipped: Optional[set] = None) -> dict:
        """`main` has moved, so nothing here may fail the run. `done` and `skipped` come
        with a set an earlier run landed: the members it finished, and those that merged
        before their review."""
        again, done = done is not None, done or set()
        if not done:
            self.gate.release(members[0].number)
        left = [m.number for m in members if m.number not in done] + [pull["number"]]
        for read in range(MARK_READS):
            if read:
                self.pause(MARK_SECONDS)
            left = [n for n in left if not self._merged(n)]
            if not left:
                break
        for member in members:
            if member.number not in done and member.number not in left:
                self._finish_one(pull["number"], member, tip, skipped if again else None)
        unmarked = [m.number for m in members if m.number in left]
        try:
            if not unmarked:
                self._write(pull["number"], f"{OVER}{tip}\n\nEvery member is finished.")
            if pull["number"] in left:
                self._close(pull["number"])
            self._delete_at(pull["head"]["ref"], tip)
        except GitHubError as e:
            print(f"merge-set: the set was not cleared away: {_line(e)}", file=sys.stderr)
        answer = {"set": "landed", "sha": tip, "members": [m.number for m in members]}
        return {**answer, "unmarked": unmarked} if unmarked else answer

    def _finish_one(self, number: int, member: Member, tip: str, skipped: Optional[set]) -> None:
        """What follows a merge, for one member, and the line that says it was done."""
        try:
            facts = None
            if skipped is not None:
                pull = self._get(f"pulls/{member.number}")
                card = _CARD.search(pull["head"]["ref"])
                facts = {"SHA": member.head, "BRANCH": pull["head"]["ref"], "BASE": self.base,
                         "CARD": card.group(0).upper() if card else "",
                         "PR_URL": pull.get("html_url") or "",
                         "SKIPPED_REVIEW": "yes" if member.number in skipped else "no",
                         # The stage mark is under .github/, which never shares a set.
                         "STAGE_CHANGE": "no"}
            self.gate.finish(member.number, facts)
            self._write(number, self._finished(member.number, tip))
        except GitHubError as e:
            print(f"merge-set: #{member.number} was not all finished: {_line(e)}", file=sys.stderr)

    def _delete_at(self, branch: str, tip: str) -> None:
        """The branch, only while it is this set's: the slot has gone back, so the next
        holder may have made its own by now."""
        refs = self._get(f"git/matching-refs/heads/{branch}")
        if any(r["ref"] == f"refs/heads/{branch}" and r["object"]["sha"] == tip for r in refs):
            self._delete(branch)

    def _merged(self, number: int) -> bool:
        try:
            return self._get(f"pulls/{number}").get("merged") is True
        except GitHubError:
            return False


def _line(e: Any) -> str:
    return " ".join(str(e).split())[:300]


def lines(answer: dict) -> str:
    return "\n".join(
        f"{k}={','.join(map(str, v)) if isinstance(v, list) else _line(v)}"
        for k, v in answer.items())


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Make or land a set of pull requests.")
    parser.add_argument("command", choices=("form", "land"))
    parser.add_argument("--repo", required=True)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--head", default="")
    parser.add_argument("--base", required=True)
    parser.add_argument("--qa-login", required=True)
    parser.add_argument("--declaration-file", required=True)
    parser.add_argument("--script", default="", help="the gate's own script")
    parser.add_argument("--scratch", default="", help="a folder for what that script says")
    args = parser.parse_args(argv)
    try:
        with open(args.declaration_file, encoding="utf-8") as fh:
            declaration = json.load(fh)
    except (OSError, ValueError):
        declaration = {}  # unread is switched off: no set forms, and a waiting one is dropped

    def clear(number: int, head: str) -> bool:
        answer = server_merge_check.decide(args.repo, args.base, head, server_merge_check.gh_read)
        return answer.kind == server_merge_check.CLEAR

    github = GitHub()
    gate = GateScript(args.script, args.scratch, args.repo, github)
    sets = Sets(repo=args.repo, base=args.base, qa_login=args.qa_login, declaration=declaration,
                github=github, gate=gate, clear=clear)
    answer = sets.form(args.pr, args.head) if args.command == "form" else sets.land(args.pr)
    print(lines(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
