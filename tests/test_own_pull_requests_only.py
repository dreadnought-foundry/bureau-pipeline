"""The fix and review runs read only our own pull requests.

Both read `isCrossRepository` off the pull request they already read, and go
on only when GitHub says exactly false. A blank, or a read that failed, is not
an answer, and the run does nothing.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
REVIEW = yaml.safe_load((ROOT / ".github/workflows/qa-review.yml").read_text())["jobs"]["review"]

GH = r"""#!/bin/sh
case "$*" in
  "pr view"*) [ -s "$GH_PR" ] || exit 1; cat "$GH_PR" ;;
  "pr comment"*) echo "$*" >> "$GH_WROTE" ;;
  *"/comments"*) printf '[[]]\n' ;;
  *"/pulls"*|*"/commits?"*) printf '[]\n' ;;
  *) printf '{}\n' ;;
esac
"""

#: What is not "ours": said so, blank, a word, and not said at all.
NOT_OURS = ({"isCrossRepository": True}, {"isCrossRepository": None},
            {"isCrossRepository": "false"}, {})
OURS = {"isCrossRepository": False}


def record(branch, said):
    return {"state": "OPEN", "headRefName": branch, "headRefOid": "d" * 40,
            "mergeStateStatus": "BLOCKED", "baseRefName": "main", "baseRefOid": "b" * 40,
            "isDraft": False, "files": [], "body": "", "changedFiles": 1,
            "additions": 1, "deletions": 0, **said}


def run(command, pull, env):
    """The step's outputs, what it printed, and whether it wrote anything."""
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "bin").mkdir()
        (td / "bin" / "gh").write_text(GH)
        (td / "bin" / "gh").chmod(0o755)
        (td / ".bureau-pipeline").symlink_to(ROOT)
        (td / "pr.json").write_text(json.dumps(pull) if pull is not None else "")
        (td / "out").write_text("")
        proc = subprocess.run(command, cwd=td, capture_output=True, text=True, timeout=120, env={
            **os.environ, "PATH": f"{td}/bin:{os.environ['PATH']}", "HOME": raw,
            "GH_PR": f"{td}/pr.json", "GH_WROTE": f"{td}/wrote", "GITHUB_OUTPUT": f"{td}/out",
            "RUNNER_TEMP": raw, "GH_TOKEN": "t", "GITHUB_ACTIONS": "true", **env})
        out = dict(line.split("=", 1) for line in (td / "out").read_text().splitlines()
                   if "=" in line)
        return proc, out, (td / "wrote").exists()


def fix(pull):
    return run(["bash", str(ROOT / "scripts/resolve_fix_pr.sh")], pull, {
        "WRITER_TOKEN": "w", "WORKER_LOGIN": "agent-bureau-bot[bot]",
        "EVENT_NAME": "workflow_dispatch", "TRIGGERING_ACTOR": "agent-bureau-bot[bot]",
        "PR_NUMBER": "7", "REPO": "o/r"})


def review(pull):
    step = next(s for s in REVIEW["steps"] if s.get("id") == "decide")
    shell = step["run"].replace("${{ github.repository }}", "o/r")
    assert "${{" not in shell
    return run(["bash", "-e", "-c", shell], pull, {
        "PIPELINE_DIR": str(ROOT), "PR": "7", "EVENT": "workflow_dispatch", "HEAD_REF": "",
        "QA_LOGIN": "agent-bureau-qa-bot[bot]", "GITHUB_REPOSITORY": "o/r",
        "PR_RECORD_FIELDS": REVIEW["env"]["PR_RECORD_FIELDS"]})


class FixRunTest(unittest.TestCase):

    def test_our_own_get_through(self):
        for branch in ("agent/DRE-1-a-person-built-it", "agent/dre-2-a-bot-built-it",
                       "repair/red-main-1", "bot/onboard-acme"):
            with self.subTest(branch=branch):
                proc, out, _ = fix(record(branch, OURS))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(out.get("go"), "true", proc.stdout)

    def test_dependabots_answer_is_the_branch_rules_as_before(self):
        proc, out, _ = fix(record("dependabot/pip/x", OURS))
        self.assertEqual(out.get("go"), "false")
        self.assertIn("not an agent branch", proc.stdout)

    def test_anything_else_does_nothing(self):
        for branch in ("agent/DRE-1-x", "agent/DRE-1-proof-record"):
            for said in NOT_OURS:
                with self.subTest(branch=branch, said=said):
                    proc, out, wrote = fix(record(branch, said))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(out, {"go": "false"})
                    self.assertIn("not our own pull request", proc.stdout)
                    self.assertFalse(wrote)

    def test_a_failed_read_does_nothing(self):
        proc, out, wrote = fix(None)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotEqual(out.get("go"), "true")
        self.assertFalse(wrote)


class ReviewRunTest(unittest.TestCase):

    def test_our_own_get_through(self):
        for branch in ("agent/DRE-1-a-person-built-it", "agent/dre-2-a-bot-built-it",
                       "repair/red-main-1", "bot/mulch-sync", "dependabot/pip/x"):
            with self.subTest(branch=branch):
                proc, out, _ = review(record(branch, OURS))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(out.get("review"), "true", proc.stdout)

    def test_anything_else_does_nothing(self):
        # The read-once seam prints a value bare, so the word "false" and the
        # answer false are one text there; GitHub only ever answers the second.
        said_so = [said for said in NOT_OURS if said.get("isCrossRepository") != "false"]
        for pull in [record("agent/DRE-1-x", said) for said in said_so] + [None]:
            with self.subTest(pull=pull and pull.get("isCrossRepository", "not said")):
                proc, out, _ = review(pull)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(out, {"review": "false"})
                # An answer that never came is said as that, never as a refusal.
                unread = pull is None or "isCrossRepository" not in pull
                said = "could not be read" if unread else "not our own pull request"
                self.assertIn(said, proc.stdout)


if __name__ == "__main__":
    unittest.main()
