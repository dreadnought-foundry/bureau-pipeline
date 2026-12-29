"""The merge gate tests a pull request against the latest main and merges one
at a time, where a repo switches it on (DRE-10712).

A repo whose `.github/bureau/merge-recheck.json` carries
`"require_current_main": true` merges a pull request only once its required
checks have passed against the `main` it is about to join, and only while it
holds the repo's merge slot (`scripts/merge_slot.py`, DRE-10711). The rule's
decision is `scripts/order_sensitive_refresh.py`'s rule 7 (DRE-10710); the
sweep hands a free slot on and sends its holder back (DRE-10713). This file
drives `scripts/evaluate_and_merge.sh` as a file, evaluation after
evaluation, against a stub `gh` that keeps a small world between calls:
`main`'s first-parent history, each pull request's heads, the slot's refs and
tag objects, every comment and every `repository_dispatch` it was sent. Only
`gh` is stubbed: `merge_slot.py` and `order_sensitive_refresh.py` are the
real scripts, run by the real gate.

The incident it replays: DeltaSolv #245 and #246 were each green and approved
against `main` at T; #245 merged, then #246 merged onto T plus #245, a pair
no test run had ever seen, and `main` went red.

A repo without the switch must not see any of this: the gh calls the gate
makes with no declaration, and with the key `false`, are compared with the
calls today's script made over the same fixtures, recorded before the change
in tests/fixtures/merge_gate_current_main_off_calls.json. Re-record them only
against the script before this change:

    python3 tests/test_merge_gate_current_main_wiring.py --record \\
        --script <path to the old evaluate_and_merge.sh>

DRE-10779 changed one of those calls in every sequence, in place: the
gatherer's open-pull-request listing became condition S's GraphQL candidate
listing, the call the old script makes with today's stacked_prs.py.
DRE-10897 added one call in place before every `gh pr merge` and every
`update-branch`: the drawing reader's declaration read, a 404 in this world.

Run: python3 -m pytest tests/test_merge_gate_current_main_wiring.py -v
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 — fixed argv, our own scripts
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "evaluate_and_merge.sh"
MERGE_SLOT = ROOT / "scripts" / "merge_slot.py"
# Each merge in the record ends with the branch cleanup's two calls, the
# listing and the delete, and its merge carries no --delete-branch: both
# edited in by DRE-10780, whose cleanup runs whatever the switch says.
GOLDEN = ROOT / "tests" / "fixtures" / "merge_gate_current_main_off_calls.json"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("REPO", "dreadnought-foundry/example")
os.environ.setdefault("REPO_SLUG", "example")

import check_before_merge  # noqa: E402
import merge_slot  # noqa: E402
import order_sensitive_refresh  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402
import verdict_content  # noqa: E402
from test_merge_gate_one_read import CI_RUN_DONE, PATCH_COMMIT, view  # noqa: E402
from test_merge_gate_prelaunch import (  # noqa: E402
    FOLLOW_UP_STUB, LINEAR_STUB, LIVE_TEXT, PRELAUNCH_TEXT, QA, REPO, STUB,
)
from test_merge_gate_red_main_hold import HOLD_STUB, answer  # noqa: E402

T = "a0" * 20          # main's tip when #245 and #246 were each tested
H245 = "45" * 20
H = "46" * 20          # #246's head
H3 = "47" * 20         # a new head pushed onto #246
OTHER = "50" * 20      # #500's head, the holder in the held-slot cases
PR_FILES = [{"filename": "scripts/a.py", "status": "modified", "sha": "0b" * 20}]
# A declaration as a consumer repo writes it, with the switch on.
ON = {"order_sensitive_paths": ["migrations/"], "require_current_main": True}
TESTING = "♻️ Merge gate: testing against main"
HELD = "⏸️ Merge gate: held — failed against main at"
CANCELED = "⏸️ Merge gate: held — tests canceled against main at"
WAITING = merge_slot.WAITING_OPENER
WAKE = {"event_type": "reconcile", "client_payload": {"reason": "merge-slot"}}


def check(name="unit", status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion,
            "check_suite": {"id": 1}}


GREEN = [check("unit"), check("lint")]
UNIT_RED = [check("unit", conclusion="failure"), check("lint")]
RUNNING = [check("unit", status="in_progress", conclusion=None), check("lint")]


def approve(head, cid=None):
    tail = f" content:{cid}" if cid else ""
    return f"🔎 QA Critic — VERDICT: APPROVE @{head}{tail}"


def verifier_fail(head):
    return f"🧪 QA Verifier — VERDICT: FAIL @{head}"


# ---------------------------------------------------------------------------
# The stub: the prelaunch suite's `gh`, taught the world below. Every call is
# logged first (GH_LOG); a call the world answers never reaches the rest.
# ---------------------------------------------------------------------------
WORLD_BLOCK = r'''
# ---- DRE-10712: the world kept between evaluations ----
import hashlib, re, subprocess
WORLD = os.environ["WORLD"]


def world():
    return json.load(open(WORLD))


def save(w):
    with open(WORLD, "w") as fh:
        json.dump(w, fh, indent=1)


def new_sha(*parts):
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()


def flag(name):
    for i, a in enumerate(args[:-1]):
        if a in ("-f", "-F") and args[i + 1].startswith(name + "="):
            return args[i + 1].split("=", 1)[1]
    return None


def land(w, number, files=()):
    main = w["main"]
    sha = new_sha("merge", number, main[-1]["sha"])
    main.append({"sha": sha, "parent": main[-1]["sha"],
                 "message": "Merge pull request #%s from dreadnought-foundry/pr-%s\n\nthe gate's merge" % (number, number),
                 "date": "2026-12-19T10:%02d:00Z" % len(main), "files": list(files)})
    w["heads"][sha] = {"base": sha, "parents": [main[-2]["sha"]]}
    pr = w["prs"].setdefault(str(number), {"head": sha})
    pr.update({"state": "closed", "merged": True})
    return sha


def main_index(w, sha):
    for i, c in enumerate(w["main"]):
        if c["sha"] == sha:
            return i
    return None


def head_compare(w, head):
    entry = w["heads"].get(head)
    if entry is None or main_index(w, entry["base"]) is None:
        return {}
    behind = len(w["main"]) - 1 - main_index(w, entry["base"])
    return {"status": "diverged" if behind else "ahead", "ahead_by": 1,
            "behind_by": behind, "base_commit": {"sha": w["main"][-1]["sha"]},
            "merge_base_commit": {"sha": entry["base"]},
            "commits": [{"sha": head, "commit": {"message": "the pull request's own commit"}}],
            "files": fx.get("pr_files", [])}


def range_compare(w, start):
    i = main_index(w, start)
    if i is None:
        return {}
    later = w["main"][i + 1:]
    return {"status": "ahead" if later else "identical", "ahead_by": len(later),
            "behind_by": 0, "base_commit": {"sha": start},
            "merge_base_commit": {"sha": start},
            "commits": [{"sha": c["sha"], "commit": {"message": c["message"]}} for c in later],
            "files": [f for c in later for f in c.get("files", [])]}


def logged(pred):
    return sum(1 for ln in open(os.environ["GH_LOG"]) if pred(json.loads(ln)))


if args[:2] == ["pr", "merge"]:
    tries = logged(lambda c: c[:2] == ["pr", "merge"])
    if not fx.get("merge_error") and tries > len(fx.get("merge_errors", [])):
        w = world()
        land(w, os.environ["PR"])
        save(w)

if args[:1] == ["api"] and args[1:2] != ["graphql"]:
    # `api graphql` (DRE-10779's candidate listing) falls through to the
    # suite's own answer: nothing else is filed.
    method = (opt("--method") or opt("-X") or "GET").upper()
    path = [a for a in args[1:] if "/" in a and not a.startswith("-")][0]
    w = world()
    if "/git/matching-refs/bureau/merge-slot/" in path:
        if fx.get("slot_unreadable"):
            fail("gh: Server Error (HTTP 502)")
        emit([{"ref": r, "object": {"sha": s, "type": "tag"}} for r, s in sorted(w["refs"].items())])
    if method == "GET" and "/git/tags/" in path:
        tag = w["tags"].get(path.rsplit("/", 1)[1])
        if tag is None:
            fail("gh: Not Found (HTTP 404)")
        emit({"sha": path.rsplit("/", 1)[1], "message": tag["message"] + "\n",
              "object": {"sha": tag["object"], "type": "commit"}})
    if method == "POST" and path.endswith("/git/tags"):
        w["seq"] += 1
        sha = new_sha("tag", w["seq"], flag("message"))
        w["tags"][sha] = {"message": flag("message"), "object": flag("object"), "tag": flag("tag")}
        save(w)
        emit({"sha": sha})
    if method == "POST" and path.endswith("/git/refs"):
        ref = flag("ref")
        if ref in w["refs"]:
            fail("gh: Reference already exists (HTTP 422)")
        w["refs"][ref] = flag("sha")
        save(w)
        emit({"ref": ref})
    if method == "DELETE" and "/git/refs/bureau/merge-slot/" in path:
        w["refs"].pop("refs/" + path.split("/git/refs/", 1)[1], None)
        save(w)
        emit("")
    # The branch cleanup after a merge (DRE-10780): no pull request in this
    # world is stacked, so the listing of those based on the merged branch is
    # empty, and the branch's delete is accepted.
    if method == "GET" and "/pulls?state=open&base=" in path:
        emit([[]])
    if method == "DELETE" and "/git/refs/heads/" in path:
        emit("")
    if method == "POST" and path.endswith("/dispatches"):
        body = json.loads(sys.stdin.read())
        if fx.get("dispatch_fails"):
            fail("gh: Resource not accessible by integration (HTTP 403)")
        w["dispatches"].append(body)
        save(w)
        emit("")
    if method == "PUT" and path.endswith("/update-branch"):
        if fx.get("update_branch_error"):
            fail(fx["update_branch_error"])
        number = path.split("/pulls/", 1)[1].split("/", 1)[0]
        old, tip = flag("expected_head_sha"), w["main"][-1]["sha"]
        new = new_sha("update", old, tip)
        w["heads"][new] = {"base": tip, "parents": [old, tip]}
        w["prs"][number]["head"] = new
        w["prs"][number]["heads"].append(new)
        save(w)
        emit({"message": "Updating pull request branch.", "url": "https://github.com/x"})
    if "/compare/" in path:
        left, right = path.split("/compare/", 1)[1].split("...", 1)
        if left == "main":
            n = logged(lambda c: c[:1] == ["api"] and any("/compare/main..." in a for a in c))
            plan = fx.get("head_compares", [])
            how = plan[n - 1] if n <= len(plan) else None
            if how == "fail":
                fail("gh: Server Error (HTTP 502)")
            if how == "empty":
                emit({})
            emit(head_compare(w, right))
        emit(range_compare(w, left))
    m = re.search(r"/commits\?sha=main&per_page=100&page=(\d+)$", path)
    if m:
        if m.group(1) != "1":
            emit([])
        emit([{"sha": c["sha"],
               "commit": {"message": c["message"], "committer": {"date": c["date"]}},
               "parents": [{"sha": c["parent"]}] if c.get("parent") else []}
              for c in reversed(w["main"])])
    m = re.search(r"/commits/([0-9a-f]{40})$", path)
    if m:
        entry = w["heads"].get(m.group(1))
        if entry is None:
            fail("gh: Not Found (HTTP 404)")
        emit({"sha": m.group(1), "parents": [{"sha": p} for p in entry.get("parents", [])]})
    m = re.search(r"/pulls/(\d+)$", path)
    if m and m.group(1) in w["prs"]:
        pr = w["prs"][m.group(1)]
        merged = bool(pr.get("merged"))
        emit({"number": int(m.group(1)), "state": pr.get("state", "open"), "merged": merged,
              "merged_at": "2026-12-19T10:00:00Z" if merged else None,
              "head": {"sha": pr["head"]}})
    if method == "GET" and "/issues/" in path and "/comments" in path and "--slurp" in args:
        if fx.get("comments_slurp_fails"):
            fail("gh: Server Error (HTTP 502)")
        hook = fx.get("land_at_comments_read")
        if hook and not w.get("hook_done"):
            # Another pull request merges and gives the slot back, between
            # this evaluation's first compare read and its claim.
            w["hook_done"] = True
            land(w, hook)
            save(w)
            subprocess.run([sys.executable, os.environ["REAL_MERGE_SLOT"], "release",
                            "--repo", os.environ["REPO_FULL"], "--pr", str(hook)],
                           env={**os.environ, "GH_LOG": os.environ["GH_LOG"] + ".side"},
                           check=True, capture_output=True)

'''
WORLD_STUB = STUB.replace('if args[:2] == ["pr", "view"]:\n',
                          WORLD_BLOCK + 'if args[:2] == ["pr", "view"]:\n', 1)
assert WORLD_STUB != STUB


class Eval:
    """One evaluation: the run, every gh call it made, and what it posted."""

    def __init__(self, proc, calls, posted, td):
        self.proc, self.calls, self.posted, self.td = proc, calls, posted, td

    def explain(self):
        return (f"stdout:\n{self.proc.stdout}\nstderr:\n{self.proc.stderr}\ncalls:\n"
                + "\n".join(map(str, self.calls)))

    def index(self, pred):
        return [i for i, c in enumerate(self.calls) if pred(c)]

    @staticmethod
    def path(c):
        found = [a for a in c[1:] if "/" in a and not a.startswith("-")] if c[:1] == ["api"] else []
        return found[0] if found else ""

    @property
    def merges(self):
        return self.index(lambda c: c[:2] == ["pr", "merge"])

    @property
    def updates(self):
        return self.index(lambda c: self.path(c).endswith("/update-branch"))

    @property
    def wakes(self):
        return self.index(lambda c: self.path(c).endswith("/dispatches"))

    @property
    def head_compares(self):
        return self.index(lambda c: "/compare/main..." in self.path(c))

    @property
    def comment_posts(self):
        return self.index(lambda c: "POST" in c and self.path(c).endswith("/comments"))

    def slot_cli(self, command):
        """The real merge_slot.py's calls, by what they touch: `claim` and
        `release` write a ref; every slot call reads the listing."""
        return self.index(lambda c: "/git/matching-refs/bureau/merge-slot/" in self.path(c))

    @property
    def slot_calls(self):
        # A branch's own ref (`/git/refs/heads/`) is the branch cleanup's
        # delete after the merge (DRE-10780), never the slot.
        return self.index(lambda c: any(k in self.path(c) for k in (
            "/git/matching-refs/bureau/merge-slot/", "/git/tags", "/git/refs"))
            and "/git/refs/heads/" not in self.path(c))

    @property
    def ref_writes(self):
        return self.index(lambda c: "POST" in c and self.path(c).endswith("/git/refs"))

    @property
    def cm_lines(self):
        return [ln for ln in self.proc.stdout.splitlines() if ln.startswith("current-main:")]

    def notes(self, opener):
        return [b for b in self.posted if b.startswith(opener)]


class World:
    """One repo: `main`, its pull requests, the slot and every comment,
    evaluated as many times as a test asks."""

    def __init__(self, test, declaration=ON, stage="live", script=SCRIPT, check_lines=True):
        self.test = test
        self.check_lines = check_lines
        self.td = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, self.td, True)
        td = self.td
        (td / "scratch").mkdir()
        self.script = td / "evaluate_and_merge.sh"
        self.script.write_text(Path(script).read_text().replace("/tmp/", f"{td / 'scratch'}/"))
        (td / "bin").mkdir()
        (td / "bin" / "gh").write_text(WORLD_STUB)
        (td / "bin" / "gh").chmod(0o755)  # nosec B103 — a test stub on PATH
        pipeline = td / ".bureau-pipeline"
        pipeline.mkdir()
        for entry in ROOT.iterdir():
            if entry.name != "scripts":
                os.symlink(entry, pipeline / entry.name)
        (pipeline / "scripts").mkdir()
        swapped = {"linear_ops.py": LINEAR_STUB, "review_follow_up.py": FOLLOW_UP_STUB,
                   "red_main_hold.py": HOLD_STUB}
        for entry in (ROOT / "scripts").iterdir():
            if entry.name not in swapped:
                os.symlink(entry, pipeline / "scripts" / entry.name)
        for name, text in swapped.items():
            (pipeline / "scripts" / name).write_text(text)
        # Every evaluation in a switched-on repo prints exactly one
        # `current-main:` line, and one without the switch prints none:
        # checked on every evaluation this file makes.
        self.lines_expected = 0 if declaration is None or (
            isinstance(declaration, dict) and declaration.get("require_current_main") is not True) else 1
        if declaration is not None:
            (td / ".github" / "bureau").mkdir(parents=True)
            (td / ".github" / "bureau" / "merge-recheck.json").write_text(
                declaration if isinstance(declaration, str) else json.dumps(declaration))
        self.release = {"main": PRELAUNCH_TEXT if stage == "prelaunch" else LIVE_TEXT}
        self.save({"main": [{"sha": T, "parent": None, "date": "2026-12-19T09:00:00Z",
                             "message": "Merge pull request #200 from dreadnought-foundry/pr-200",
                             "files": []}],
                   "heads": {T: {"base": T, "parents": []}},
                   "prs": {}, "refs": {}, "tags": {}, "dispatches": [], "seq": 0})

    # -- the world ---------------------------------------------------------
    def load(self):
        return json.loads((self.td / "world.json").read_text())

    def save(self, w):
        (self.td / "world.json").write_text(json.dumps(w, indent=1))

    @property
    def tip(self):
        return self.load()["main"][-1]["sha"]

    def open_pr(self, number, head, branch=None, base=None, author=None, commits=None):
        w = self.load()
        w["heads"][head] = {"base": base or w["main"][-1]["sha"], "parents": ["c0" * 20]}
        w["prs"][str(number)] = {"head": head, "heads": [head], "state": "open",
                                 "merged": False, "branch": branch or f"agent/pr-{number}",
                                 "author": author, "commits": commits}
        self.save(w)
        (self.td / f"comments-{number}.json").write_text("[]")

    def push(self, number, head, parents=None, base=None):
        """A new head on the pull request: a plain commit unless `parents`
        says it is a merge."""
        w = self.load()
        pr = w["prs"][str(number)]
        w["heads"][head] = {"base": base or w["heads"][pr["head"]]["base"],
                            "parents": parents or [pr["head"]]}
        pr["head"] = head
        pr["heads"].append(head)
        self.save(w)

    def land_on_main(self, number, files=()):
        """A merge onto main the gate did not make in this run."""
        w = self.load()
        main = w["main"]
        sha = f"{len(main):02x}" * 20
        main.append({"sha": sha, "parent": main[-1]["sha"], "files": list(files),
                     "date": f"2026-12-19T10:{len(main):02d}:00Z",
                     "message": f"Merge pull request #{number} from dreadnought-foundry/pr-{number}"})
        w["heads"][sha] = {"base": sha, "parents": [main[-2]["sha"]]}
        self.save(w)
        return sha

    def head(self, number):
        return self.load()["prs"][str(number)]["head"]

    def comment(self, number, body, login=QA):
        path = self.td / f"comments-{number}.json"
        rows = json.loads(path.read_text())
        rows.append({"id": 100 + len(rows), "user": {"login": login}, "body": body})
        path.write_text(json.dumps(rows))

    def comments(self, number):
        return [c["body"] for c in json.loads((self.td / f"comments-{number}.json").read_text())]

    def dispatches(self):
        return self.load()["dispatches"]

    def env(self, number, log):
        return {**os.environ,
                "PATH": f"{self.td / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "PR": str(number), "GH_TOKEN": "qa-token", "LINEAR_API_KEY": "test-key",
                "REPO_FULL": REPO, "WORKFLOW_TOKEN": "workflow-token", "QA_LOGIN": QA,
                "FIXTURE": str(self.td / "fixture.json"), "WORLD": str(self.td / "world.json"),
                "COMMENTS": str(self.td / f"comments-{number}.json"),
                "GH_LOG": str(log), "LINEAR_LOG": str(self.td / "linear.log"),
                "FOLLOW_UP_SAW": str(self.td / "saw.log"),
                "REAL_HOLD": str(ROOT / "scripts" / "red_main_hold.py"),
                "REAL_MERGE_SLOT": str(MERGE_SLOT),
                "MERGE_RETRY_SECONDS": "0", "READ_RETRY_SECONDS": "0",
                "FIX_LANE_RECHECK_SECONDS": "0", "FIX_LANE_RECHECK_CEILING_SECONDS": "0"}

    # -- the slot, through the real script ---------------------------------
    def slot_cli(self, *argv):
        (self.td / "fixture.json").write_text(json.dumps({"view": view()}))
        log = self.td / "cli.log"
        proc = subprocess.run(  # nosec B603 — fixed argv, our own script
            [sys.executable, str(MERGE_SLOT), *argv], cwd=self.td, capture_output=True,
            text=True, env=self.env(0, log))
        self.test.assertEqual(proc.returncode, 0, proc.stderr)
        return dict(ln.split("=", 1) for ln in proc.stdout.splitlines() if "=" in ln)

    def claim(self, number, head):
        out = self.slot_cli("claim", "--repo", REPO, "--pr", str(number), "--head", head)
        self.test.assertEqual(out.get("slot"), "claimed", out)

    def slot(self):
        """The current slot record, read off the world's refs."""
        w = self.load()
        generation, tag = merge_slot.current(
            [{"ref": r, "object": {"sha": s}} for r, s in w["refs"].items()])
        return merge_slot.parse_record(w["tags"][tag]["message"]) if tag else None

    # -- an evaluation ------------------------------------------------------
    def evaluate(self, number, checks=GREEN, main="green", view_over=None,
                 workflow_runs=None, **fx):
        pr = self.load()["prs"][str(number)]
        author = pr.get("author") or {"is_bot": True, "login": "app/agent-bureau-bot"}
        fixture = {"view": view(headRefName=pr["branch"], headRefOid=pr["head"], author=author,
                                url=f"https://github.com/{REPO}/pull/{number}",
                                files=[{"path": "scripts/a.py"}], **(view_over or {})),
                   "check_runs": checks,
                   "workflow_runs": workflow_runs if workflow_runs is not None else [CI_RUN_DONE],
                   "pr_files": PR_FILES, "release": self.release,
                   "pr_commits": pr.get("commits") or [{"sha": h} for h in pr["heads"]],
                   **fx}
        (self.td / "fixture.json").write_text(json.dumps(fixture))
        log = self.td / "gh.log"
        for name in ("gh.log", "gh.log.side", "linear.log", "saw.log"):
            (self.td / name).write_text("")
        before = self.comments(number)
        proc = subprocess.run(  # nosec B603 B607 — fixed argv, our own script
            ["bash", str(self.script)], cwd=self.td, capture_output=True, text=True,
            env={**self.env(number, log),
                 "RED_MAIN_ANSWER": json.dumps(answer(main) if isinstance(main, str) else main)})
        calls = [json.loads(ln) for ln in log.read_text().splitlines() if ln]
        posted = self.comments(number)[len(before):]
        ev = Eval(proc, calls, posted, self.td)
        if self.check_lines:
            self.test.assertEqual(len(ev.cm_lines), self.lines_expected, ev.explain())
        return ev


def decision(ev):
    found = [ln.split("=", 1)[1] for ln in ev.proc.stdout.splitlines()
             if ln.startswith("decision=")]
    return found[-1] if found else ""


class Base(unittest.TestCase):
    def assert_one_line(self, ev, opener=None):
        self.assertEqual(len(ev.cm_lines), 1, ev.explain())
        if opener:
            self.assertTrue(ev.cm_lines[0].startswith(opener), ev.cm_lines)

    def assert_no_merge_no_refresh(self, ev):
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(ev.updates, [], ev.explain())


# ---------------------------------------------------------------------------
# 1. The replay: #245 and #246
# ---------------------------------------------------------------------------
class TheReplayTest(Base):
    def test_246_is_tested_against_245_and_held_when_it_fails(self):
        w = World(self)
        w.open_pr(245, H245)
        w.open_pr(246, H)
        w.comment(245, approve(H245))
        w.comment(246, approve(H))

        # #245, current with main at T: claimed, merged, given back.
        first = w.evaluate(245)
        self.assertEqual(len(first.merges), 1, first.explain())
        self.assertNotEqual(w.tip, T)
        t2 = w.tip

        # #246 at H, main now at #245's merge: refreshed, never merged.
        ev = w.evaluate(246)
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(len(first.wakes), 1, first.explain())
        self.assertEqual(len(ev.updates), 1, ev.explain())
        self.assertIn(f"expected_head_sha={H}", ev.calls[ev.updates[0]], ev.explain())
        notes = ev.notes(TESTING)
        self.assertEqual(len(notes), 1, ev.explain())
        self.assertIn("#245", notes[0].splitlines()[0])
        self.assertIn(order_sensitive_refresh.current_main_receipt_marker(t2), notes[0])
        h2 = w.head(246)
        self.assertNotEqual(h2, H)
        self.assertEqual(w.load()["heads"][h2]["parents"][0], H)
        record = w.slot()
        self.assertEqual((record["pr"], record["head"]), (246, H), record)
        self.assert_one_line(ev, f"current-main: refreshed PR #246 onto {t2}")

        # At H2, CI finished with unit red: held, the slot given back, one wake.
        ev = w.evaluate(246, checks=UNIT_RED)
        self.assertEqual(ev.merges, [], ev.explain())
        held = ev.notes(HELD)
        self.assertEqual(len(held), 1, ev.explain())
        self.assertIn("unit", held[0].splitlines()[0])
        self.assertIn("#245", held[0].splitlines()[0])
        self.assertFalse(w.slot()["held"], w.slot())
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assertEqual(w.dispatches()[-1], WAKE)
        self.assertEqual(len(w.dispatches()), 2)
        self.assert_one_line(ev, "current-main: held PR #246 — unit failed against main at")

    def test_a_canceled_test_run_gives_the_slot_back_and_names_no_clash(self):
        w = World(self)
        w.open_pr(246, H)
        w.land_on_main(245)
        w.comment(246, approve(H))
        w.evaluate(246)
        ev = w.evaluate(246, checks=[check("unit", conclusion="cancelled"), check("lint")])
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(ev.notes(HELD), [], ev.explain())
        [note] = ev.notes(CANCELED)
        self.assertIn("unit", note.splitlines()[0])
        self.assertNotIn("clash", note)
        self.assertNotIn("#245", note)
        self.assertFalse(w.slot()["held"], w.slot())
        self.assertEqual(len(ev.wakes), 1, ev.explain())

    def test_a_refreshed_head_that_goes_green_merges_with_the_review_carried(self):
        w = World(self)
        w.open_pr(246, H)
        w.land_on_main(245)
        cid = verdict_content.content_id({"status": "ahead", "files": PR_FILES,
                                          "merge_base_commit": {"sha": T}})
        self.assertIsNotNone(cid)
        w.comment(246, approve(H, cid))
        refreshed = w.evaluate(246)
        self.assertEqual(len(refreshed.updates), 1, refreshed.explain())
        ev = w.evaluate(246)
        self.assertEqual(decision(ev), "merge", ev.explain())
        self.assertEqual(len(ev.merges), 1, ev.explain())
        self.assertIn(w.load()["prs"]["246"]["heads"][-1], ev.calls[ev.merges[0]])
        self.assertIn(f"carried=critic@{H}", ev.proc.stdout, ev.explain())
        self.assertFalse(w.slot()["held"])
        self.assert_one_line(ev, "current-main: merged PR #246 at main")


# ---------------------------------------------------------------------------
# 2. The claim comes before the currency read, and the read is made again
# ---------------------------------------------------------------------------
class TheClaimAfterAStaleReadTest(Base):
    def test_a_slot_freed_mid_run_is_claimed_and_main_is_read_again(self):
        w = World(self)
        w.open_pr(245, H245)
        w.open_pr(246, H)
        w.claim(245, H245)
        w.comment(246, approve(H))
        ev = w.evaluate(246, land_at_comments_read=245)
        self.assertEqual(ev.merges, [], ev.explain())
        t2 = w.tip
        self.assertNotEqual(t2, T)
        claims = ev.ref_writes
        self.assertTrue(claims, ev.explain())
        compares = ev.head_compares
        self.assertGreaterEqual(len(compares), 2, ev.explain())
        self.assertLess(compares[0], claims[0], ev.explain())
        second = [i for i in compares if i > claims[0]]
        self.assertTrue(second, ev.explain())
        self.assertEqual(len(ev.updates), 1, ev.explain())
        self.assertLess(second[0], ev.updates[0], ev.explain())
        notes = ev.notes(TESTING)
        self.assertEqual(len(notes), 1, ev.explain())
        self.assertIn(t2, notes[0].splitlines()[0])
        self.assertIn("#245", notes[0].splitlines()[0])
        self.assertEqual(w.slot()["pr"], 246)


class AFailedReadAfterTheClaimTest(Base):
    def run_case(self, how, already_waiting=False):
        w = World(self)
        w.open_pr(246, H)
        w.comment(246, approve(H))
        if already_waiting:
            w.comment(246, merge_slot.waiting_note(H, 500))
        ev = w.evaluate(246, head_compares=[None, how])
        self.assert_no_merge_no_refresh(ev)
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assertFalse(w.slot()["held"], w.slot())
        self.assert_one_line(ev)
        self.assertEqual(ev.cm_lines[0],
                         "current-main: waiting — main could not be read after the claim")
        return w, ev

    def test_an_error_gives_the_slot_back(self):
        _, ev = self.run_case("fail")
        self.assertEqual(ev.posted, [merge_slot.waiting_note(H, None)], ev.explain())
        self.assertTrue(ev.posted[0].endswith("— main could not be read after the slot was claimed"))

    def test_an_empty_record_gives_the_slot_back(self):
        _, ev = self.run_case("empty")
        self.assertEqual(ev.posted, [merge_slot.waiting_note(H, None)], ev.explain())

    def test_a_head_already_waiting_keeps_its_first_note(self):
        w, ev = self.run_case("fail", already_waiting=True)
        self.assertEqual(ev.posted, [], ev.explain())
        self.assertEqual(sum(1 for b in w.comments(246) if b.startswith(WAITING)), 1)


# ---------------------------------------------------------------------------
# 3. The merge path's order, and the wake
# ---------------------------------------------------------------------------
class TheMergeOrderTest(Base):
    def test_claim_read_merge_release_wake(self):
        w = World(self)
        w.open_pr(246, H)
        w.comment(246, approve(H))
        ev = w.evaluate(246)
        self.assertEqual(len(ev.merges), 1, ev.explain())
        merge = ev.merges[0]
        self.assertIn(H, ev.calls[merge])
        claim = ev.ref_writes[0]
        reread = [i for i in ev.head_compares if i > claim]
        self.assertTrue(reread, ev.explain())
        self.assertLess(reread[0], merge)
        release = [i for i in ev.ref_writes if i > merge]
        self.assertEqual(len(release), 1, ev.explain())
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assertLess(release[0], ev.wakes[0])
        self.assertEqual([i for i in ev.slot_calls if i > ev.wakes[0]], [], ev.explain())
        self.assertEqual(ev.calls[ev.wakes[0]][:4],
                         ["api", "--method", "POST", f"repos/{REPO}/dispatches"])
        for c in ev.calls:
            self.assertFalse("actions/workflows" in " ".join(c) and "dispatches" in " ".join(c), c)
            self.assertNotEqual(c[:2], ["workflow", "run"], c)
        self.assertFalse(w.slot()["held"])
        self.assert_one_line(ev, f"current-main: merged PR #246 at main {T}")

    def test_the_wake_body_and_its_reason(self):
        self.assertEqual(reconcile.MERGE_SLOT_REASON, "merge-slot")
        w = World(self)
        w.open_pr(246, H)
        w.comment(246, approve(H))
        w.evaluate(246)
        self.assertEqual(w.dispatches(), [
            {"event_type": "reconcile",
             "client_payload": {"reason": reconcile.MERGE_SLOT_REASON}}])

    def test_a_failed_wake_is_logged_and_the_step_still_passes(self):
        w = World(self)
        w.open_pr(246, H)
        w.comment(246, approve(H))
        ev = w.evaluate(246, dispatch_fails=True)
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        self.assertEqual(len(ev.merges), 1, ev.explain())
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assertIn("the sweep wake failed", ev.proc.stdout + ev.proc.stderr, ev.explain())

    def test_a_real_merge_failure_gives_the_slot_back_before_it_goes_red(self):
        w = World(self)
        w.open_pr(246, H)
        w.comment(246, approve(H))
        ev = w.evaluate(246, merge_error="GraphQL: Pull Request is not mergeable")
        self.assertNotEqual(ev.proc.returncode, 0, ev.explain())
        self.assertFalse(w.slot()["held"], ev.explain())
        self.assertEqual(len(ev.wakes), 1, ev.explain())


class InAPrelaunchRepoTest(Base):
    def test_a_green_head_with_no_verdict_merges_and_the_note_follows_the_wake(self):
        w = World(self, stage="prelaunch")
        w.open_pr(246, H)
        ev = w.evaluate(246)
        self.assertEqual(len(ev.merges), 1, ev.explain())
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        release = [i for i in ev.ref_writes if i > ev.merges[0]]
        self.assertTrue(release, ev.explain())
        tag = pipeline_act.tag("prelaunch-merge")
        note = [b for b in ev.posted if tag in b or "merged-before-review" in b]
        self.assertEqual(len(note), 1, ev.explain())
        self.assertTrue(ev.comment_posts, ev.explain())
        self.assertLess(ev.wakes[0], ev.comment_posts[-1], ev.explain())
        self.assertLess(release[0], ev.wakes[0])
        follow = ev.index(lambda c: c[:1] == ["<review_follow_up>"])
        self.assertTrue(follow and follow[0] > ev.wakes[0], ev.explain())

    def test_a_behind_head_with_no_verdict_is_refreshed(self):
        w = World(self, stage="prelaunch")
        w.open_pr(246, H)
        w.land_on_main(245)
        ev = w.evaluate(246)
        self.assert_no_merge_no_refresh_but_one_update(ev)
        self.assertEqual(len(ev.notes(TESTING)), 1, ev.explain())
        self.assertEqual(w.slot()["pr"], 246)

    def assert_no_merge_no_refresh_but_one_update(self, ev):
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(len(ev.updates), 1, ev.explain())


class RedMainTest(Base):
    MAIN_RED = "9f" * 20

    def test_the_holder_gives_the_slot_back_and_the_repair_takes_it(self):
        w = World(self, stage="prelaunch")
        w.open_pr(300, H)
        repair = f"repair/DRE-1-{self.MAIN_RED[:12]}"
        w.open_pr(301, H3, branch=repair)
        w.claim(300, H)
        ev = w.evaluate(300, main=answer("red", sha=self.MAIN_RED))
        self.assertEqual(decision(ev), "wait", ev.explain())
        self.assert_no_merge_no_refresh(ev)
        self.assertFalse(w.slot()["held"])
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assert_one_line(ev)
        self.assertEqual(ev.cm_lines[0], "current-main: released PR #300 — main is red")

        ev = w.evaluate(301, main=answer("red", sha=self.MAIN_RED))
        self.assertEqual(len(ev.merges), 1, ev.explain())
        self.assertTrue(ev.ref_writes and ev.ref_writes[0] < ev.merges[0], ev.explain())

    def test_a_behind_repair_is_refreshed(self):
        w = World(self, stage="prelaunch")
        w.open_pr(301, H3, branch=f"repair/DRE-1-{self.MAIN_RED[:12]}")
        w.land_on_main(245)
        ev = w.evaluate(301, main=answer("red", sha=self.MAIN_RED))
        self.assertEqual(ev.merges, [], ev.explain())
        self.assertEqual(len(ev.updates), 1, ev.explain())
        self.assertEqual(w.slot()["pr"], 301)

    def test_a_wait_for_a_running_check_keeps_the_slot(self):
        w = World(self, stage="prelaunch")
        w.open_pr(300, H)
        w.claim(300, H)
        ev = w.evaluate(300, checks=RUNNING, main=answer("red", sha=self.MAIN_RED))
        self.assertEqual(decision(ev), "wait", ev.explain())
        self.assertEqual(ev.wakes, [], ev.explain())
        self.assertEqual(ev.ref_writes, [], ev.explain())
        self.assertEqual(w.slot()["pr"], 300)
        self.assert_one_line(ev, "current-main: waiting — ")


class ACheckAPersonMakesFirstTest(Base):
    def test_a_card_that_cannot_be_read_gives_the_slot_back(self):
        """It can take as long as Linear does, and others wait behind it (DRE-11687)."""
        w = World(self)
        w.open_pr(300, H, branch="agent/DRE-300-one")
        w.comment(300, approve(H))
        w.comment(300, check_before_merge.seen_note(True))
        w.claim(300, H)
        with patch.dict(os.environ, {"CARD_LABELS": "unreadable"}):
            ev = w.evaluate(300)
        self.assertEqual(decision(ev), "wait", ev.explain())
        self.assert_no_merge_no_refresh(ev)
        self.assertFalse(w.slot()["held"], ev.explain())
        self.assertEqual(len(ev.wakes), 1, ev.explain())
        self.assert_one_line(ev, "current-main: waiting — decided wait, and the merge slot was given back")

        ev = w.evaluate(300)
        self.assertEqual(len(ev.merges), 1, ev.explain())


# ---------------------------------------------------------------------------
# 4. Every branch the gate merges goes through the slot
# ---------------------------------------------------------------------------
BRANCHES = {
    "repair": dict(branch="repair/DRE-1-0123456789ab"),
    "dependabot": dict(branch="dependabot/pip/requests-2.32.4",
                       author={"is_bot": True, "login": "app/dependabot"},
                       commits=[dict(PATCH_COMMIT, sha=H)]),
    "standards-sync": dict(branch="bot/standards-sync"),
}


class EveryBranchTest(Base):
    def test_each_waits_while_another_holds_the_slot(self):
        for name, kw in BRANCHES.items():
            with self.subTest(branch=name):
                w = World(self)
                w.open_pr(500, OTHER)
                w.claim(500, OTHER)
                w.open_pr(246, H, **kw)
                w.comment(246, approve(H))
                ev = w.evaluate(246)
                self.assert_no_merge_no_refresh(ev)
                self.assertEqual(ev.posted, [merge_slot.waiting_note(H, 500)], ev.explain())

    def test_each_claims_a_free_slot_and_merges(self):
        for name, kw in BRANCHES.items():
            with self.subTest(branch=name):
                w = World(self)
                w.open_pr(246, H, **kw)
                w.comment(246, approve(H))
                ev = w.evaluate(246)
                self.assertEqual(len(ev.merges), 1, ev.explain())
                self.assertLess(ev.ref_writes[0], ev.merges[0], ev.explain())
                self.assertEqual(len(ev.wakes), 1, ev.explain())


class TheSlotIsHeldTest(Base):
    def test_one_waiting_note_per_head(self):
        w = World(self)
        w.open_pr(500, OTHER)
        w.claim(500, OTHER)
        w.open_pr(246, H)
        w.comment(246, approve(H))
        ev = w.evaluate(246)
        self.assert_no_merge_no_refresh(ev)
        self.assertEqual(ev.posted,
                         [f"⏳ Merge gate: waiting for the merge slot @{H} — held by #500"],
                         ev.explain())
        self.assertEqual(ev.cm_lines, ["current-main: waiting — slot held by #500"], ev.explain())
        again = w.evaluate(246)
        self.assertEqual(again.posted, [], again.explain())
        self.assert_no_merge_no_refresh(again)
        w.push(246, H3)
        w.comment(246, approve(H3))
        new = w.evaluate(246)
        self.assertEqual(new.posted, [merge_slot.waiting_note(H3, 500)], new.explain())


class UnreadableTest(Base):
    def test_an_unreadable_slot_merges_nothing(self):
        w = World(self)
        w.open_pr(246, H)
        w.comment(246, approve(H))
        ev = w.evaluate(246, slot_unreadable=True)
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        self.assert_no_merge_no_refresh(ev)
        self.assertEqual(ev.posted, [], ev.explain())
        self.assert_one_line(ev, "current-main: waiting — ")

    def test_an_unreadable_switch_merges_nothing(self):
        w = World(self, declaration='{"require_current_main": "yes"}')
        w.open_pr(246, H)
        w.comment(246, approve(H))
        ev = w.evaluate(246)
        self.assertEqual(ev.proc.returncode, 0, ev.explain())
        self.assert_no_merge_no_refresh(ev)
        self.assertEqual(ev.slot_calls, [], ev.explain())
        self.assert_one_line(ev, "current-main: waiting — ")


class TheHolderReleasesOnAStopTest(Base):
    def holder(self, **kw):
        w = World(self)
        w.open_pr(246, H)
        w.claim(246, H)
        return w

    def test_hold_human_and_conflict_release(self):
        cases = {
            "hold": dict(seed=[approve(H), verifier_fail(H)]),
            "human": dict(seed=[approve(H)], view_over={"isDraft": True}),
            "conflict": dict(seed=[approve(H)], view_over={"mergeStateStatus": "DIRTY"}),
        }
        for want, case in cases.items():
            with self.subTest(decision=want):
                w = self.holder()
                for body in case["seed"]:
                    w.comment(246, body)
                ev = w.evaluate(246, view_over=case.get("view_over"))
                self.assertEqual(decision(ev), want, ev.explain())
                self.assert_no_merge_no_refresh(ev)
                self.assertFalse(w.slot()["held"], ev.explain())
                self.assertEqual(len(ev.wakes), 1, ev.explain())
                self.assert_one_line(ev)

    def test_another_wait_keeps_the_slot(self):
        w = self.holder()
        ev = w.evaluate(246)          # live, no verdict: waits for the critic
        self.assertEqual(decision(ev), "wait", ev.explain())
        self.assertEqual(w.slot()["pr"], 246)
        self.assertEqual(ev.wakes, [], ev.explain())
        self.assert_one_line(ev, "current-main: waiting — ")


class TheClashTest(Base):
    def holder_at_a_refreshed_head(self):
        w = World(self)
        w.open_pr(246, H)
        w.claim(246, H)
        t2 = w.land_on_main(245)
        h2 = "48" * 20
        w.push(246, h2, parents=[H, t2], base=t2)
        w.comment(246, f"{TESTING} {t2} — main gained #245 since this branch's merge base")
        return w, t2

    def test_a_failed_comments_read_still_holds(self):
        w, t2 = self.holder_at_a_refreshed_head()
        ev = w.evaluate(246, checks=UNIT_RED, comments_slurp_fails=True)
        self.assertEqual(ev.merges, [], ev.explain())
        held = ev.notes(HELD)
        self.assertEqual(len(held), 1, ev.explain())
        self.assertIn("unit", held[0].splitlines()[0])
        self.assertIn("could not be read", held[0].splitlines()[0])
        self.assertFalse(w.slot()["held"])
        self.assertEqual(len(ev.wakes), 1, ev.explain())

    def test_the_held_note_names_main_s_tip(self):
        w, t2 = self.holder_at_a_refreshed_head()
        ev = w.evaluate(246, checks=UNIT_RED)
        held = ev.notes(HELD)
        self.assertEqual(len(held), 1, ev.explain())
        self.assertTrue(held[0].startswith(f"{HELD} {t2}"), held[0])
        self.assertIn("#245", held[0].splitlines()[0])


# ---------------------------------------------------------------------------
# 5. A repo without the switch: the same gh calls as before the change
# ---------------------------------------------------------------------------
DECLARATIONS = {"absent": None, "false": "false"}
COMBOS = [("live", "green"), ("live", "red"), ("prelaunch", "green"), ("prelaunch", "red")]
PATHS = ("merge", "hold", "wait", "conflict", "order-sensitive-refresh")
MIGRATION_PR = [{"filename": "migrations/0002_pr.py", "status": "added", "sha": "0c" * 20}]


def off_run(test, script, declaration, stage, main, path):
    if declaration == "false":
        # A declaration as a consumer repo writes it: its order-sensitive
        # paths, and the new key switched off.
        decl = {"order_sensitive_paths": ["migrations/"], "require_current_main": False}
    else:
        decl = None
    w = World(test, declaration=decl, stage=stage, script=script, check_lines=False)
    w.open_pr(246, H)
    w.comment(246, approve(H))
    fx = {"main": answer(main, sha="9f" * 20)}
    if path == "hold":
        w.comment(246, verifier_fail(H))
    elif path == "wait":
        fx["checks"] = RUNNING
    elif path == "conflict":
        fx["view_over"] = {"mergeStateStatus": "DIRTY"}
    elif path == "order-sensitive-refresh":
        w.land_on_main(245, files=[{"filename": "migrations/0002_main.py", "status": "added"}])
        fx["pr_files"] = MIGRATION_PR
    ev = w.evaluate(246, **fx)
    td = str(w.td)
    return [[a.replace(td, "<TD>") for a in c] for c in without_the_review_look(ev.calls)], ev


def without_the_review_look(calls):
    """The records are older than the question whether a review is running, which only
    reads (DRE-14311, test_merge_gate_asks_before_an_update.py)."""
    return [c for c in calls if not any(f"/actions/workflows/qa-review.yml/runs?{key}=" in a
                                        for a in c for key in ("created", "head_sha"))]


def off_key(declaration, stage, main, path):
    return f"{declaration}/{stage}/main-{main}/{path}"


class ASwitchedOffRepoIsUnchangedTest(unittest.TestCase):
    def test_the_gh_calls_match_the_record_made_before_the_change(self):
        golden = json.loads(GOLDEN.read_text())
        self.assertEqual(len(golden), len(DECLARATIONS) * len(COMBOS) * len(PATHS))
        for declaration in DECLARATIONS:
            for stage, main in COMBOS:
                for path in PATHS:
                    key = off_key(declaration, stage, main, path)
                    with self.subTest(key):
                        calls, ev = off_run(self, SCRIPT, declaration, stage, main, path)
                        self.assertEqual(calls, golden[key], ev.explain())
                        self.assertEqual(ev.cm_lines, [], ev.explain())

    def test_the_record_covers_every_path(self):
        golden = json.loads(GOLDEN.read_text())
        self.assertTrue(any(c[:2] == ["pr", "merge"] for c in golden["absent/live/main-green/merge"]))
        self.assertTrue(any("update-branch" in " ".join(c)
                            for c in golden["false/live/main-green/order-sensitive-refresh"]))
        self.assertTrue(any(c[:2] == ["workflow", "run"]
                            for c in golden["absent/live/main-green/conflict"]))


# ---------------------------------------------------------------------------
# 6. The log tag and the documents
# ---------------------------------------------------------------------------
class TheLogTagIsRegisteredTest(unittest.TestCase):
    def test_proof_reach_keeps_the_tag(self):
        import proof_reach
        doc = proof_reach.load()
        entries = [e for e in doc["log_lines"] if e["tag"] == "current-main:"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["printed_by"], "scripts/evaluate_and_merge.sh")
        self.assertIsNone(entries[0]["constant"])
        self.assertEqual(proof_reach.check(ROOT), [])


class TheDocumentsTest(unittest.TestCase):
    def test_the_workflow_header_names_the_fourth_exception(self):
        text = (ROOT / ".github" / "workflows" / "merge-gate.yml").read_text()
        header = text.split("\non:", 1)[0]
        self.assertIn("four exceptions", header)
        self.assertIn("DRE-10712", header)
        self.assertIn("require_current_main", header)
        self.assertIn("merge slot", header)

    def test_the_adr_says_why(self):
        adr = (ROOT / "architecture" / "decisions" / "adr-merge-on-current-main.md").read_text()
        for phrase in ("merge queue", "branch protection", "merge_group", "bisect",
                       "repair/", "refs/bureau/merge-slot/", "before the currency read",
                       "a person's merge", "repository_dispatch", "reconcile-merge-slot",
                       "fix agent", "cleanup"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, adr)


def record(script):
    """Write the switched-off record from `script` (the one before the change)."""
    class Recorder(unittest.TestCase):
        def runTest(self):
            pass
    recorder = Recorder()
    golden = {}
    for declaration in DECLARATIONS:
        for stage, main in COMBOS:
            for path in PATHS:
                calls, _ = off_run(recorder, script, declaration, stage, main, path)
                golden[off_key(declaration, stage, main, path)] = calls
    recorder.doCleanups()
    GOLDEN.write_text(json.dumps(golden, indent=1, ensure_ascii=False) + "\n")
    print(f"recorded {len(golden)} sequences into {GOLDEN}")


if __name__ == "__main__":
    if "--record" in sys.argv:
        at = sys.argv.index("--script") + 1 if "--script" in sys.argv else None
        record(Path(sys.argv[at]) if at else SCRIPT)
    else:
        unittest.main()
