"""DRE-10896: the fix loop picks conflict mode for a pull request whose declared
drawing changed on both sides.

`scripts/resolve_fix_pr.sh` picked conflict mode only for a pull request
GitHub reports `DIRTY` (step 6). Epic DRE-10648 sends a pull request GitHub can
merge cleanly to the conflict round when a server-side merge would settle a
declared drawing both sides changed line by line. Step 6 now asks the reader,
`scripts/server_merge_check.py decide` (DRE-10895), for every pull request that
reaches the mode and is not `DIRTY`:

- `declined` (either cause) is treated exactly as `DIRTY` in the mode `case`,
  so a standing critic REQUEST_CHANGES with no fix pushed since keeps fix mode,
  and the reader's `line=` is echoed once;
- `clear` picks the mode as before;
- `unknown` picks the mode as before and says, in one line, why the state could
  not be read.

A `DIRTY` pull request makes no new read. `merge_state=` stays GitHub's value.

Every case runs `bash scripts/resolve_fix_pr.sh` by path, through the pipeline
checkout the job takes, against a stub `gh` that serves the pull request, the
thread, the declaration and both compares, and records every call.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "resolve_fix_pr.sh"

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_hand_dispatch_no_work import ATTEMPT, WORKER, rest  # noqa: E402

REPO = "dreadnought-foundry/deltasolv"
QA = "agent-bureau-qa-bot[bot]"
PR = "193"
HEAD = "193a7c0d" + "0" * 32
BASE_REF = "main"

DECL_ENDPOINT = f"repos/{REPO}/contents/.github/bureau/conflict-paths.json?ref={BASE_REF}"
HEAD_SIDE = f"repos/{REPO}/compare/{BASE_REF}...{HEAD}"
BASE_SIDE = f"repos/{REPO}/compare/{HEAD}...{BASE_REF}"

DECLARATION = {"design_sources": ["design/app.pen"], "generated": ["web/build/"],
               "rebuild": "make build"}

#: The reader's own sentences (DRE-10895), word for word.
LEFT = ("GitHub's server-side merge was not made, and the pull request is left "
        "to the conflict round (DRE-10648)")
BOTH_SIDES_LINE = (f"server-merge: PR #{PR} — design/app.pen, a declared design "
                   f"source, changed on both sides since the merge base; {LEFT}")
AT_CAP_LINE = (f"server-merge: PR #{PR} — GitHub lists only its first 300 changed "
               "files, so whether a declared drawing changed on both sides "
               f"cannot be read without a checkout; {LEFT}")

STUB = r'''#!/usr/bin/env python3
"""Stand-in for `gh`: the PR view, the declaration, both compares, the stack
listing and the comments, each from a fixture; every call recorded."""
import json, os, sys

args = sys.argv[1:]
open(os.environ["GH_CALLS"], "a").write(json.dumps(args) + "\n")
path = next((a for a in args if a.startswith("repos/")), "")
reads = json.load(open(os.environ["GH_READS"]))
if args[:2] == ["pr", "view"]:
    print(json.dumps(json.load(open(os.environ["GH_PR_INFO"]))))
elif args[:2] == ["pr", "comment"]:
    body = args[args.index("--body") + 1] if "--body" in args else ""
    open(os.environ["GH_LOG"], "a").write(json.dumps(body) + "\n")
elif args[:1] == ["api"] and ("/contents/" in path or "/compare/" in path):
    if path not in reads:
        sys.stderr.write("unexpected read %r\n" % path)
        sys.exit(2)
    answer = reads[path]
    if isinstance(answer, dict) and "fail" in answer:
        sys.stderr.write(answer["fail"] + "\n")
        sys.exit(1)
    print(json.dumps(answer))
elif args[:1] == ["api"] and "/pulls?state=open" in path:
    pass
elif args[:1] == ["api"]:
    comments = json.load(open(os.environ["GH_COMMENTS"]))
    print(json.dumps([comments] if "--slurp" in args else comments))
else:
    sys.stderr.write("unexpected gh call: %r\n" % (args,))
    sys.exit(2)
'''


def contents(doc) -> dict:
    """GitHub's contents answer for a JSON file."""
    raw = json.dumps(doc).encode("utf-8")
    return {"type": "file", "encoding": "base64",
            "content": base64.b64encode(raw).decode("ascii")}


def entry(path, sha="1" * 40, status="modified") -> dict:
    return {"filename": path, "sha": sha, "status": status}


def filler(n: int) -> list:
    return [entry(f"src/f{i:04d}.py", sha=f"{i:040d}") for i in range(n)]


NOT_FOUND = {"fail": "gh: Not Found (HTTP 404)"}
SERVER_ERROR = {"fail": "gh: Server Error (HTTP 500)"}


def reads(head_files=None, base_files=None, declaration=None) -> dict:
    """The stub's table: the declaration, and each compare when given."""
    table = {DECL_ENDPOINT: declaration if declaration is not None
             else contents(DECLARATION)}
    if head_files is not None:
        table[HEAD_SIDE] = {"files": head_files}
    if base_files is not None:
        table[BASE_SIDE] = {"files": base_files}
    return table


#: Both sides changed the declared drawing, to different content.
BOTH_SIDES = reads([entry("design/app.pen", sha="b" * 40)],
                   [entry("design/app.pen", sha="c" * 40)])


def request_changes():
    return rest(QA, "🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect @"
                + "1" * 40 + "\n\n## For the fixing agent\nfoo.py:1 — fix it.")


def run(table, *, thread=(), merge_state="CLEAN", branch="agent/DRE-193-designs"):
    """Run the script by path; its outputs, stdout, posted bodies and gh calls."""
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "bin").mkdir()
        stub = td / "bin" / "gh"
        stub.write_text(STUB)
        stub.chmod(0o755)
        (td / ".bureau-pipeline").symlink_to(ROOT)
        info = td / "pr-info.json"
        info.write_text(json.dumps({
            "state": "OPEN", "isCrossRepository": False, "headRefName": branch, "headRefOid": HEAD,
            "baseRefName": BASE_REF, "mergeStateStatus": merge_state,
            "isDraft": False, "files": [], "body": "",
        }))
        (td / "comments.json").write_text(json.dumps(list(thread)))
        (td / "reads.json").write_text(json.dumps(table))
        out_file = td / "step-output"
        out_file.write_text("")
        env = dict(
            os.environ,
            PATH=f"{td}/bin:{os.environ['PATH']}",
            GITHUB_OUTPUT=str(out_file), RUNNER_TEMP=str(td),
            GH_PR_INFO=str(info), GH_COMMENTS=str(td / "comments.json"),
            GH_READS=str(td / "reads.json"),
            GH_LOG=str(td / "gh-writes.jsonl"), GH_CALLS=str(td / "gh-calls.jsonl"),
            BUREAU_GH_READ_BACKOFF="0,0",
            GH_TOKEN="test-reader", WRITER_TOKEN="test-writer",
            WORKER_LOGIN=WORKER, EVENT_NAME="workflow_dispatch",
            TRIGGERING_ACTOR="github-actions",
            PR_NUMBER=PR, REPO=REPO,
        )
        proc = subprocess.run(
            ["bash", ".bureau-pipeline/scripts/resolve_fix_pr.sh"],
            cwd=td, env=env, capture_output=True, text=True, timeout=120)
        calls_file = td / "gh-calls.jsonl"
        writes_file = td / "gh-writes.jsonl"
        return {
            "rc": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr,
            "outputs": dict(line.partition("=")[::2]
                            for line in out_file.read_text().splitlines() if "=" in line),
            "raw_outputs": out_file.read_text(),
            "calls": [json.loads(x) for x in calls_file.read_text().splitlines()]
            if calls_file.exists() else [],
            "posted": [json.loads(x) for x in writes_file.read_text().splitlines()]
            if writes_file.exists() else [],
        }


def endpoint_reads(result, needle):
    return [a for call in result["calls"] for a in call
            if a.startswith("repos/") and needle in a]


class _Case(unittest.TestCase):
    def mode(self, result, mode):
        self.assertEqual(result["rc"], 0, result["stdout"] + result["stderr"])
        self.assertEqual(result["outputs"].get("mode"), mode,
                         result["stdout"] + result["stderr"])
        return result

    def server_merge_lines(self, result):
        return [ln for ln in result["stdout"].splitlines()
                if ln.startswith("server-merge:")]


class ADeclaredDrawingChangedOnBothSidesTest(_Case):
    """AC1: a CLEAN pull request goes to the conflict round."""

    def test_a_clean_pr_whose_declared_drawing_changed_on_both_sides_is_conflict_mode(self):
        result = self.mode(run(BOTH_SIDES), "conflict")
        self.assertEqual(self.server_merge_lines(result), [BOTH_SIDES_LINE],
                         "the reader's line is echoed exactly once")
        self.assertEqual(endpoint_reads(result, "/contents/"), [DECL_ENDPOINT])
        self.assertEqual(sorted(endpoint_reads(result, "/compare/")),
                         sorted([HEAD_SIDE, BASE_SIDE]))

    def test_it_runs_as_any_conflict_round(self):
        # Every step after 6 applies as to any conflict round: the round runs
        # with the conflict-only instruction naming the pull request's base.
        out = run(BOTH_SIDES)["outputs"]
        self.assertEqual(out.get("go"), "true")
        self.assertIn("MODE: merge-conflict resolution ONLY", out.get("escalation", ""))
        self.assertIn(f"git merge origin/{BASE_REF}", out.get("escalation", ""))

    def test_merge_state_stays_githubs_own_value(self):
        for state in ("CLEAN", "BEHIND", "UNSTABLE", "BLOCKED"):
            with self.subTest(state=state):
                result = self.mode(run(BOTH_SIDES, merge_state=state), "conflict")
                self.assertEqual(result["outputs"].get("merge_state"), state)

    def test_a_behind_red_pr_is_conflict_mode_too(self):
        # The sweep's conflict pass sends a BEHIND, red pull request whose
        # refresh hygiene declined; GitHub does not call it DIRTY either.
        self.mode(run(BOTH_SIDES, merge_state="BEHIND"), "conflict")


class AStandingRequestChangesKeepsFixModeTest(_Case):
    """AC2: declined is treated exactly as DIRTY, critic and all."""

    def test_an_outstanding_request_changes_keeps_fix_mode(self):
        self.mode(run(BOTH_SIDES, thread=[request_changes()]), "fix")

    def test_as_a_dirty_pr_with_the_same_thread_does(self):
        self.mode(run(BOTH_SIDES, thread=[request_changes()], merge_state="DIRTY"), "fix")

    def test_a_fix_pushed_since_the_verdict_is_conflict_mode(self):
        thread = [request_changes(), rest(WORKER, ATTEMPT.format(n=1))]
        self.mode(run(BOTH_SIDES, thread=thread), "conflict")


class ClearPicksTheModeAsBeforeTest(_Case):
    """AC3: one side only, or no declaration at all, is fix mode."""

    def test_the_drawing_on_one_compare_only_is_fix_mode(self):
        for table in (reads([entry("design/app.pen")], [entry("README.md")]),
                      reads([entry("README.md")], [entry("design/app.pen")])):
            with self.subTest(table=sorted(table)):
                result = self.mode(run(table), "fix")
                self.assertEqual(self.server_merge_lines(result), [])

    def test_no_declaration_is_fix_mode_after_one_read_and_no_compare(self):
        result = self.mode(run(reads(declaration=NOT_FOUND)), "fix")
        self.assertEqual(endpoint_reads(result, "/contents/"), [DECL_ENDPOINT],
                         "exactly one declaration read")
        self.assertEqual(endpoint_reads(result, "/compare/"), [], "and no compare read")
        self.assertEqual(self.server_merge_lines(result), [])


class TheCompareCapTest(_Case):
    """AC4: GitHub's 300-file cap declines, never reads as unknown."""

    def test_a_capped_head_side_and_a_base_side_naming_the_drawing_is_conflict_mode(self):
        table = reads(filler(300), [entry("design/app.pen", sha="c" * 40)])
        result = self.mode(run(table), "conflict")
        self.assertEqual(self.server_merge_lines(result), [AT_CAP_LINE])

    def test_a_base_side_listing_no_files_is_fix_mode(self):
        table = reads(filler(300), [])
        result = self.mode(run(table), "fix")
        self.assertEqual(self.server_merge_lines(result), [])


class ADirtyPrMakesNoNewReadTest(_Case):
    """AC5."""

    def test_a_dirty_pr_is_conflict_mode_and_reads_no_declaration_or_compare(self):
        result = self.mode(run(BOTH_SIDES, merge_state="DIRTY"), "conflict")
        self.assertEqual(endpoint_reads(result, "/contents/"), [])
        self.assertEqual(endpoint_reads(result, "/compare/"), [])
        self.assertEqual(self.server_merge_lines(result), [])
        self.assertEqual(result["outputs"].get("merge_state"), "DIRTY")


class AnUnreadableStateTest(_Case):
    """AC6: unknown picks the mode as before and names the reason once."""

    def test_a_declaration_read_failing_500_is_fix_mode_and_names_the_reason(self):
        result = self.mode(run(reads(declaration=SERVER_ERROR)), "fix")
        said = self.server_merge_lines(result)
        self.assertEqual(len(said), 1, result["stdout"])
        self.assertIn("could not be read", said[0])
        self.assertIn("HTTP 500", said[0], "the line names the reason")
        self.assertIn(f"PR #{PR}", said[0])
        self.assertEqual(result["posted"], [], "an unknown answer posts nothing")

    def test_an_unreadable_compare_is_fix_mode_and_names_it(self):
        table = reads(declaration=contents(DECLARATION))
        table[BASE_SIDE] = SERVER_ERROR
        result = self.mode(run(table), "fix")
        said = self.server_merge_lines(result)
        self.assertEqual(len(said), 1, result["stdout"])
        self.assertIn("compare", said[0])

    def test_unknown_on_a_dirty_pr_never_arises(self):
        # The read is never made on DIRTY, so a failing declaration changes
        # nothing there.
        result = self.mode(run(reads(declaration=SERVER_ERROR), merge_state="DIRTY"),
                           "conflict")
        self.assertEqual(self.server_merge_lines(result), [])


class TheEscalationBlockIsUntouchedTest(unittest.TestCase):
    """AC7, the part a test can hold: step 6's read sits before the mode is
    written, apart from the conflict-mode escalation block."""

    def test_the_read_sits_in_step_6_before_the_mode_is_written(self):
        text = SCRIPT.read_text()
        read_at = text.find("server_merge_check.py decide")
        self.assertNotEqual(read_at, -1, "step 6 asks the reader")
        self.assertLess(read_at, text.index('echo "mode=$MODE"'))
        self.assertLess(read_at, text.index("DECLARED_CHECK_RULE="))


if __name__ == "__main__":
    unittest.main()
