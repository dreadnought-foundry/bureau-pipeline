"""RED-first tests for DRE-2039 — Dependabot rides the merge-gate rail.

Policy under test (scripts/merge_gate.py + merge-gate.yml wiring):

  A `dependabot/**` PR is gate-mergeable ONLY when ALL of:
    (a) the latest critic verdict is APPROVE, SHA-bound to the current head
        (the existing condition 2 — unchanged, still gates),
    (b) CI is green (condition 1 — unchanged),
    (c) the PR is a minor/patch update — proven DETERMINISTICALLY from
        Dependabot's own machine-readable commit metadata (the
        `update-type: version-update:semver-<level>` lines Dependabot embeds
        in every version-update commit message — the same signal the
        official dependabot/fetch-metadata action parses). EVERY update in
        the (possibly grouped) PR must be semver-minor or semver-patch.

  A MAJOR update — or a PR whose semver level cannot be proven (no
  metadata), or a dependabot-named branch not actually authored by
  dependabot[bot] — gets the new `human` decision: the workflow posts the
  honest "waiting for human merge" state ONCE and does nothing. `human` is
  distinct from `wait` (no future event flips a major to auto-mergeable)
  and from `hold` (no negative verdict is standing).

  Fail-closed edges: an empty commit record (API blip substitute) is
  `wait` — never judge the semver level on unverifiable data. The policy
  applies ONLY to `dependabot/**` branches: agent/repair branches whose
  commit messages happen to contain update-type strings are untouched.
"""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "merge-gate.yml"
QA_REVIEW = ROOT / ".github" / "workflows" / "qa-review.yml"
SCRIPT = ROOT / "scripts" / "merge_gate.py"

sys.path.insert(0, str(ROOT / "scripts"))

import merge_gate  # noqa: E402
import should_review_pr  # noqa: E402
import step_shell  # noqa: E402

HEAD = "aa11" * 10
STALE = "bb22" * 10
QA_LOGIN = "agent-bureau-qa-bot[bot]"
DEPENDABOT = "dependabot[bot]"
MINOR_BRANCH = "dependabot/pip/pip-minor-patch-1a2b3c4"
MAJOR_BRANCH = "dependabot/pip/requests-3.0.0"

GREEN_CI = [{"name": "unit", "status": "completed", "conclusion": "success"}]
RED_CI = [{"name": "unit", "status": "completed", "conclusion": "failure"}]
APPROVE = [{
    "user": {"login": QA_LOGIN, "type": "Bot"},
    "body": f"🔎 QA Critic — VERDICT: APPROVE @{HEAD}",
}]
STALE_APPROVE = [{
    "user": {"login": QA_LOGIN, "type": "Bot"},
    "body": f"🔎 QA Critic — VERDICT: APPROVE @{STALE}",
}]
REQUEST_CHANGES = [{
    "user": {"login": QA_LOGIN, "type": "Bot"},
    "body": f"🔎 QA Critic — VERDICT: REQUEST_CHANGES @{HEAD}",
}]


def dependabot_commit(*update_types, subject="Bump the pip-minor-patch group with 2 updates"):
    """A commit shaped like Dependabot's, one updated-dependencies entry per
    update type — the exact trailer dependabot/fetch-metadata parses."""
    lines = [subject, "", "---", "updated-dependencies:"]
    for i, level in enumerate(update_types):
        lines += [
            f"- dependency-name: dep-{i}",
            "  dependency-type: direct:production",
            f"  update-type: version-update:semver-{level}",
        ]
    lines += ["...", "", f"Signed-off-by: {DEPENDABOT} <support@github.com>"]
    return {"sha": "c" * 40, "commit": {"message": "\n".join(lines)}}


def plain_commit(message="Merge branch 'main' into dependabot/pip/x"):
    return {"sha": "d" * 40, "commit": {"message": message}}


def decide(branch=MINOR_BRANCH, author=DEPENDABOT, commits=(),
           checks=None, comments=None, compare="ahead"):
    return merge_gate.decide(
        HEAD, QA_LOGIN,
        GREEN_CI if checks is None else checks,
        APPROVE if comments is None else comments,
        frozenset(), compare,
        head_branch=branch, pr_author=author, pr_commits=list(commits),
    )


class GroupedMinorPatchMergesTest(unittest.TestCase):
    """Acceptance: a simulated grouped minor/patch PR meets the gate's merge
    conditions — and ONLY with the existing conditions also satisfied."""

    def test_grouped_minor_patch_with_green_ci_and_bound_approve_merges(self):
        d = decide(commits=[dependabot_commit("minor", "patch")])
        self.assertEqual(d.action, "merge", d.reason)

    def test_single_patch_update_merges(self):
        d = decide(commits=[dependabot_commit("patch")])
        self.assertEqual(d.action, "merge", d.reason)

    def test_update_branch_merge_commit_does_not_spoil_the_signal(self):
        # A base merge into the branch (the fix agent reconciling a
        # conflict; historically the gate's own update-branch, DRE-1924)
        # leaves a metadata-less merge commit alongside Dependabot's —
        # still minor.
        d = decide(commits=[dependabot_commit("minor"), plain_commit()])
        self.assertEqual(d.action, "merge", d.reason)

    # The existing gate still gates — (c) never substitutes for (a)/(b).

    def test_minor_without_critic_verdict_waits(self):
        d = decide(commits=[dependabot_commit("minor")], comments=[])
        self.assertEqual(d.action, "wait")

    def test_minor_with_red_ci_waits(self):
        d = decide(commits=[dependabot_commit("minor")], checks=RED_CI)
        self.assertEqual(d.action, "wait")

    def test_minor_with_stale_approve_waits(self):
        d = decide(commits=[dependabot_commit("minor")], comments=STALE_APPROVE)
        self.assertEqual(d.action, "wait")

    def test_minor_with_request_changes_holds(self):
        d = decide(commits=[dependabot_commit("minor")], comments=REQUEST_CHANGES)
        self.assertEqual(d.action, "hold")

    def test_minor_on_stale_branch_merges_without_a_re_merge(self):
        # DRE-2416: freshness is not a gate for anyone, dependency PRs
        # included — a behind-base minor with green CI and a bound APPROVE
        # merges as it stands instead of paying for a re-merge and a fresh
        # CI suite. Previously `update`.
        d = decide(commits=[dependabot_commit("minor")], compare="behind")
        self.assertEqual(d.action, "merge", d.reason)


class MajorNeverAutoMergesTest(unittest.TestCase):
    """Acceptance: a simulated major does not meet the merge conditions —
    the gate reports the honest `human` state even with CI green and a
    bound APPROVE standing."""

    def test_single_major_is_human_despite_green_ci_and_approve(self):
        d = decide(branch=MAJOR_BRANCH,
                   commits=[dependabot_commit("major", subject="Bump requests from 2.32.0 to 3.0.0")])
        self.assertEqual(d.action, "human")
        self.assertIn("major", d.reason)
        self.assertIn("human", d.reason)

    def test_one_major_poisons_a_group(self):
        d = decide(commits=[dependabot_commit("minor", "major", "patch")])
        self.assertEqual(d.action, "human")

    def test_major_is_human_even_on_a_stale_branch(self):
        # Never update-branch a major: the gate does NOTHING but report.
        d = decide(branch=MAJOR_BRANCH,
                   commits=[dependabot_commit("major")], compare="behind")
        self.assertEqual(d.action, "human")

    def test_no_update_type_metadata_is_human_fail_closed(self):
        # A dependabot PR whose semver level cannot be PROVEN minor/patch
        # must not auto-merge.
        d = decide(commits=[plain_commit("Bump something somehow")])
        self.assertEqual(d.action, "human")

    def test_unknown_update_type_level_is_human_fail_closed(self):
        # Only the two known-safe levels are mergeable; anything else
        # (including future vocabulary) reads as not-proven-safe.
        commit = {"sha": "e" * 40, "commit": {"message":
            "Bump x\n\n---\nupdated-dependencies:\n- dependency-name: x\n"
            "  update-type: version-update:semver-mega\n...\n"}}
        d = decide(commits=[commit])
        self.assertEqual(d.action, "human")

    def test_empty_commit_record_waits_fail_closed(self):
        # The workflow substitutes [] on an API blip — unverifiable data
        # must wait, not read as "no majors, merge" nor spam a human note.
        d = decide(commits=[])
        self.assertEqual(d.action, "wait")


class DependabotIdentityTest(unittest.TestCase):
    """Branch names are attacker-choosable; the semver leniency is for
    genuine Dependabot PRs only (the [bot] suffix is GitHub-reserved)."""

    def test_dependabot_branch_not_authored_by_dependabot_is_human(self):
        d = decide(author="agent-bureau-bot[bot]",
                   commits=[dependabot_commit("minor")])
        self.assertEqual(d.action, "human")

    def test_human_author_on_dependabot_branch_is_human(self):
        d = decide(author="someuser", commits=[dependabot_commit("patch")])
        self.assertEqual(d.action, "human")


class PolicyScopedToDependabotBranchesTest(unittest.TestCase):
    """agent/repair branches are untouched — even when their commit
    messages happen to contain semver-major metadata strings."""

    def test_agent_branch_with_major_looking_commits_still_merges(self):
        d = decide(branch="agent/DRE-2039-dependabot-wiring",
                   author="agent-bureau-bot[bot]",
                   commits=[dependabot_commit("major")])
        self.assertEqual(d.action, "merge", d.reason)

    def test_repair_branch_unaffected(self):
        d = decide(branch="repair/ab12cd3", author="agent-bureau-bot[bot]",
                   commits=[dependabot_commit("major")])
        self.assertEqual(d.action, "merge", d.reason)

    def test_decide_without_new_inputs_behaves_exactly_as_before(self):
        # Every pre-DRE-2039 caller passes no branch/author/commits — the
        # gate must decide exactly as it did.
        d = merge_gate.decide(HEAD, QA_LOGIN, GREEN_CI, APPROVE,
                              frozenset(), "ahead")
        self.assertEqual(d.action, "merge")


class CliContractTest(unittest.TestCase):
    """The workflow drives the script via new optional flags; the grep-able
    stdout contract extends with decision=human."""

    def run_cli(self, commits, branch=MINOR_BRANCH, author=DEPENDABOT):
        with tempfile.TemporaryDirectory() as td:
            cr = Path(td) / "check-runs.json"
            cm = Path(td) / "comments.json"
            wr = Path(td) / "workflow-runs.json"
            cp = Path(td) / "compare.json"
            pc = Path(td) / "pr-commits.json"
            cr.write_text(json.dumps({"check_runs": GREEN_CI}))
            cm.write_text(json.dumps(APPROVE))
            wr.write_text(json.dumps({"workflow_runs": []}))
            cp.write_text(json.dumps({"status": "ahead"}))
            # REST GET pulls/{pr}/commits returns a BARE array.
            pc.write_text(json.dumps(commits))
            return subprocess.run(
                [sys.executable, str(SCRIPT),
                 "--head-sha", HEAD, "--qa-login", QA_LOGIN,
                 "--check-runs-file", str(cr), "--comments-file", str(cm),
                 "--workflow-runs-file", str(wr), "--compare-file", str(cp),
                 "--head-branch", branch, "--pr-author", author,
                 "--pr-commits-file", str(pc)],
                capture_output=True, text=True,
            )

    def parse(self, stdout):
        return dict(ln.split("=", 1) for ln in stdout.splitlines() if "=" in ln)

    def test_minor_merges_end_to_end(self):
        proc = self.run_cli([dependabot_commit("minor", "patch")])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.parse(proc.stdout).get("decision"), "merge")

    def test_major_is_human_end_to_end(self):
        proc = self.run_cli([dependabot_commit("major")], branch=MAJOR_BRANCH)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        fields = self.parse(proc.stdout)
        self.assertEqual(fields.get("decision"), "human")
        self.assertIn("waiting for human merge", fields.get("reason", ""))


class WorkflowWiringTest(unittest.TestCase):
    """merge-gate.yml must wake on dependabot branches, gather the identity
    + semver inputs from GitHub's own records, act on `human` by posting the
    honest state (once), and never dispatch the fix agent at Dependabot."""

    @classmethod
    def setUpClass(cls):
        cls.doc = yaml.safe_load(step_shell.workflow_source(WORKFLOW))
        steps = cls.doc["jobs"]["evaluate"]["steps"]
        runs = [step_shell.step_shell(s) for s in steps if s.get("name") == "Evaluate and merge"]
        assert len(runs) == 1
        cls.run_block = runs[0]

    def test_workflow_run_leg_wakes_on_dependabot_branches(self):
        # DRE-2508 put the event-leg filter on the entry job (`resolve`);
        # since DRE-4279 an event that names its PR skips that lookup, so the
        # filter sits on `evaluate` — the one job every leg reaches.
        cond = self.doc["jobs"]["evaluate"]["if"]
        self.assertIn(
            "startsWith(github.event.workflow_run.head_branch, 'dependabot/')",
            cond,
            "CI finishing on a dependabot/** branch never wakes the gate",
        )

    def test_branch_case_admits_dependabot(self):
        self.assertIn("agent/*|repair/*|dependabot/*", self.run_block)

    def test_pr_author_comes_from_githubs_own_pr_record(self):
        # Since Stage 2 #19 the author rides the gate's one `gh pr view`, and
        # gh's `app/<slug>` rendering of a bot is turned back into REST's
        # `<slug>[bot]` ("dependabot[bot]") before condition D compares it.
        # tests/test_merge_gate_one_read.py runs every rendering.
        m = re.search(r'gh pr view "\$PR" --json (\S+) > /tmp/pr-view\.json',
                      self.run_block)
        self.assertIsNotNone(m, "the gate's one pull request read is gone")
        self.assertIn("author", m.group(1).split(","))
        self.assertNotIn('pulls/$PR" --jq .user.login', self.run_block)
        self.assertIn('ltrimstr("app/")', self.run_block)
        self.assertIn('--pr-author "$AUTHOR"', self.run_block)

    def test_commit_record_is_gathered_and_passed_fail_closed(self):
        self.assertIn("pulls/$PR/commits", self.run_block)
        m = re.search(r"--pr-commits-file (\S+)", self.run_block)
        self.assertIsNotNone(m, "workflow does not pass --pr-commits-file")
        self.assertIn(f"> {m.group(1)}", self.run_block)
        # API blip substitute: an empty record (script → wait, fail-closed).
        self.assertIn("echo '[]'", self.run_block)

    def test_head_branch_is_passed(self):
        self.assertIn('--head-branch "$BRANCH"', self.run_block)

    def test_human_decision_posts_waiting_state_once_and_never_merges(self):
        human = self.run_block.find('"$DECISION" = "human"')
        # DRE-10733: the red-main notes post through gate_note.py ahead of
        # every arm, so the human arm's post is the first one after it.
        comment = self.run_block.find("python3 .bureau-pipeline/scripts/gate_note.py", human)
        merge_guard = self.run_block.find('[ "$DECISION" = "merge" ] || exit 0')
        merge = self.run_block.find("gh pr merge")
        self.assertGreater(human, -1, "no human-decision arm")
        self.assertGreater(comment, human, "honest state not posted")
        self.assertGreater(merge_guard, comment,
                           "human arm must exit before the merge guard")
        self.assertGreater(merge, merge_guard)
        self.assertIn("waiting for human merge", self.run_block)
        # Idempotence: re-evaluations must not spam the PR. DRE-2508 moved
        # this off the run's own (already stale) comments snapshot — the
        # grep was check-then-act and two overlapping runs both posted.
        # scripts/gate_note.py re-reads late, posts, and converges on the
        # earliest note; tests/test_merge_gate_note_idempotent.py races it.
        self.assertNotIn(
            'grep -q "Merge gate: waiting for human merge" /tmp/comments.json',
            self.run_block,
            "the human note is guarded by a stale snapshot again (DRE-2508)",
        )
        self.assertIn("--marker", self.run_block[human:merge_guard])

    def test_dependabot_conflicts_never_dispatch_the_fix_agent(self):
        # Dependabot rebases/recreates its own conflicted PRs; the fix agent
        # has no card to work and would thrash.
        guard = self.run_block.find('case "$BRANCH" in dependabot/*')
        # $FIX_WF, not a literal: the stub filename resolves per repo
        # (DRE-2056 — agent-fix.yml is the workflow_call-only reusable in
        # bureau-pipeline itself; test_self_stub_dispatch_parity.py).
        dispatch = self.run_block.find('gh workflow run "$FIX_WF"')
        self.assertGreater(guard, -1, "no dependabot guard in the DIRTY arm")
        self.assertLess(guard, dispatch,
                        "dependabot guard must precede the fix-agent dispatch")


class CriticReachabilityTest(unittest.TestCase):
    """Condition (a) requires a critic verdict, so the review job must be
    REACHABLE for dependabot PRs — otherwise the gate waits forever."""

    def test_qa_review_job_starts_on_dependabot_branches(self):
        """The invariant is REACHABILITY, not the spelling of the condition.

        DRE-2250 removed the head-ref allowlist from the job gate, so this no
        longer checks for a `dependabot/` clause. It checks the thing that
        actually matters: nothing in the gate excludes a run on the basis of
        its branch, so a dependabot head reaches the critic and the merge gate
        gets the verdict it waits on.
        """
        doc = yaml.safe_load(step_shell.workflow_source(QA_REVIEW))
        cond = " ".join((doc["jobs"]["review"]["if"] or "").split())
        self.assertNotIn(
            "head.ref", cond,
            "qa-review's job gate must not exclude any branch — a head-ref "
            "allowlist that forgets dependabot/** leaves the merge gate "
            "waiting forever on a verdict that can't exist",
        )
        self.assertTrue(
            should_review_pr.should_review(
                "dependabot/pip/pip-minor-patch-1a2b3c4"
            ),
            "the decision helper must review dependabot branches — the merge "
            "gate's minor/patch auto-merge requires a bound critic APPROVE",
        )


# ---------------------------------------------------------------------------
# DRE-9525: the level proved from the pull request's own diff when the commit
# names no update type. The fixtures are the card's, copied as written: the
# changed lines are the real pull requests' (2026-12-01); paths, directories
# and context lines the card marks as stand-ins.
# ---------------------------------------------------------------------------

def message_commit(message: str) -> dict:
    return {"sha": "f" * 40, "commit": {"message": message}}


def requirement_message(package: str, old: str, new: str, directory: str,
                        name: str, version: str, url: str) -> str:
    where = f" in {directory}" if directory else ""
    return (
        f"chore(deps): update {package} requirement from {old} to {new}{where}\n"
        "\n"
        f"Updates the requirements on [{package}]({url}) to permit the latest version.\n"
        "\n"
        "---\n"
        "updated-dependencies:\n"
        f"- dependency-name: {name}\n"
        f"  dependency-version: {version}\n"
        "  dependency-type: direct:production\n"
        "...\n"
        "\n"
        "Signed-off-by: dependabot[bot] <support@github.com>"
    )


def docker_message(directory: str, count: int) -> str:
    updates = "1 update" if count == 1 else f"{count} updates"
    return (
        f"chore(deps): bump python from 3.14-slim to 3.15-slim in {directory} in the docker group\n"
        "\n"
        f"Bumps the docker group in {directory} with {updates}: python.\n"
        "\n"
        "---\n"
        "updated-dependencies:\n"
        "- dependency-name: python\n"
        "  dependency-version: 3.15-slim\n"
        "  dependency-type: direct:production\n"
        "  dependency-group: docker\n"
        "...\n"
        "\n"
        "Signed-off-by: dependabot[bot] <support@github.com>"
    )


def changed_file(filename: str, patch: str) -> dict:
    return {"filename": filename, "status": "modified", "patch": patch}


DOCKER_PATCH_4773 = (
    "@@ -1,3 +1,3 @@\n"
    "-FROM python:3.14-slim\n"
    "+FROM python:3.15-slim\n"
    " \n"
    " WORKDIR /app"
)

FIXTURES = {
    "4777": {
        "branch": "dependabot/pip/console/backend/psycopg-binary-gte-3.3.9",
        "commits": [message_commit(requirement_message(
            "psycopg", ">=3.3.6", ">=3.3.9", "/console/backend",
            "psycopg[binary]", "3.3.9", "https://github.com/psycopg/psycopg"))],
        "files": [changed_file("console/backend/requirements.txt", (
            "@@ -1,4 +1,4 @@\n"
            " fastapi>=0.115\n"
            "-psycopg[binary]>=3.3.6\n"
            "+psycopg[binary]>=3.3.9\n"
            " pydantic>=2.9,<3\n"
            " uvicorn>=0.32"))],
        "proved": ["proved from the diff: psycopg[binary] >=3.3.6 → >=3.3.9"],
    },
    "4779": {
        "branch": "dependabot/pip/infra/boto3-gte-1.44.13-and-lt-2",
        "commits": [message_commit(requirement_message(
            "boto3", ">=1.43.121,<2", ">=1.44.13,<2", "/infra",
            "boto3", "1.44.13", "https://github.com/boto/boto3"))],
        "files": [changed_file("infra/requirements.txt", (
            "@@ -1,3 +1,3 @@\n"
            "-boto3>=1.43.121,<2\n"
            "+boto3>=1.44.13,<2\n"
            " click>=8.1\n"
            " pyyaml>=6.0"))],
        "proved": ["proved from the diff: boto3 >=1.43.121,<2 → >=1.44.13,<2"],
    },
    "4780": {
        "branch": "dependabot/pip/e2e/playwright-gte-1.65.2-and-lt-2",
        "commits": [message_commit(requirement_message(
            "playwright", "<2,>=1.64.1", ">=1.65.2,<2", "/e2e",
            "playwright", "1.65.2", "https://github.com/microsoft/playwright-python"))],
        "files": [changed_file("e2e/requirements.txt", (
            "@@ -1,3 +1,3 @@\n"
            "-playwright<2,>=1.64.1\n"
            "+playwright>=1.65.2,<2\n"
            " pytest>=8.3\n"
            " pytest-playwright>=0.6"))],
        "proved": ["proved from the diff: playwright <2,>=1.64.1 → >=1.65.2,<2"],
    },
    "4781": {
        "branch": "dependabot/pip/console/backend/sqlalchemy-gte-2.1.9-and-lt-3",
        "commits": [message_commit(requirement_message(
            "sqlalchemy", ">=2.1.6,<3", ">=2.1.9,<3", "/console/backend",
            "sqlalchemy", "2.1.9", "https://github.com/sqlalchemy/sqlalchemy"))],
        "files": [changed_file("console/backend/requirements.txt", (
            "@@ -3,4 +3,4 @@ psycopg[binary]>=3.3.9\n"
            " pydantic>=2.9,<3\n"
            "-SQLAlchemy>=2.1.6,<3\n"
            "+SQLAlchemy>=2.1.9,<3\n"
            " uvicorn>=0.32"))],
        "proved": ["proved from the diff: SQLAlchemy >=2.1.6,<3 → >=2.1.9,<3"],
    },
    "4772": {
        "branch": "dependabot/docker/console/backend/docker-a1b2c3d4e5",
        "commits": [message_commit(docker_message("/console/backend", 1))],
        "files": [changed_file("console/backend/Dockerfile", (
            "@@ -1,4 +1,4 @@\n"
            "-FROM python:3.14-slim\n"
            "+FROM python:3.15-slim\n"
            " \n"
            " WORKDIR /app\n"
            " COPY requirements.txt ."))],
        "proved": ["proved from the diff: python 3.14-slim → 3.15-slim"],
    },
    "4773": {
        "branch": "dependabot/docker/docker/docker-f6e7d8c9b0",
        "commits": [message_commit(docker_message("/docker", 3))],
        "files": [changed_file(f"docker/{name}.Dockerfile", DOCKER_PATCH_4773)
                  for name in ("api", "worker", "migrate")],
        "proved": ["proved from the diff: python 3.14-slim → 3.15-slim"] * 3,
    },
    "foundry-207": {
        "branch": "dependabot/pip/sentry-sdk-gte-2.40-and-lt-4",
        "commits": [message_commit(requirement_message(
            "sentry-sdk", "<3,>=2.40", ">=2.40,<4", "",
            "sentry-sdk", "3.0.0", "https://github.com/getsentry/sentry-python"))],
        "files": [changed_file("pyproject.toml", (
            '@@ -8,7 +8,7 @@ requires-python = ">=3.12"\n'
            " dependencies = [\n"
            '     "httpx>=0.27,<1",\n'
            '     "pydantic>=2.9,<3",\n'
            '-    "sentry-sdk>=2.40,<3",\n'
            '+    "sentry-sdk>=2.40,<4",\n'
            " ]"))],
    },
    "4775": {
        "branch": "dependabot/npm_and_yarn/infra/infra-npm-minor-patch-0a1b2c3d4e",
        "commits": [message_commit(
            "chore(deps): bump the infra-npm-minor-patch group in /infra with 2 updates\n"
            "\n"
            "Bumps the infra-npm-minor-patch group in /infra with 2 updates: aws-cdk-lib and constructs.\n"
            "\n"
            "---\n"
            "updated-dependencies:\n"
            "- dependency-name: aws-cdk-lib\n"
            "  dependency-version: 2.180.0\n"
            "  dependency-type: direct:production\n"
            "  update-type: version-update:semver-minor\n"
            "  dependency-group: infra-npm-minor-patch\n"
            "- dependency-name: constructs\n"
            "  dependency-version: 10.5.0\n"
            "  dependency-type: direct:production\n"
            "  update-type: version-update:semver-minor\n"
            "  dependency-group: infra-npm-minor-patch\n"
            "...\n"
            "\n"
            "Signed-off-by: dependabot[bot] <support@github.com>")],
        "files": [changed_file("infra/package.json", (
            "@@ -10,8 +10,8 @@\n"
            '   "dependencies": {\n'
            '-    "aws-cdk-lib": "^2.170.0",\n'
            '-    "constructs": "^10.4.2"\n'
            '+    "aws-cdk-lib": "^2.180.0",\n'
            '+    "constructs": "^10.5.0"\n'
            "   }"))],
    },
}

SAME_MAJOR = ("4777", "4779", "4780", "4781")
IMAGE_TAGS = ("4772", "4773")


def fixture(key: str) -> dict:
    """A deep copy, so a test that edits one cannot leak into another."""
    return json.loads(json.dumps(FIXTURES[key]))


def with_patch(key: str, patch: str, filename=None) -> dict:
    """The fixture's one file, its patch replaced — how the card builds its
    made-up cases."""
    fx = fixture(key)
    fx["files"][0]["patch"] = patch
    if filename:
        fx["files"][0]["filename"] = filename
    return fx


def requirement_pair(old: str, new: str, filename="infra/requirements.txt") -> dict:
    return with_patch("4779", f"@@ -1,2 +1,2 @@\n-{old}\n+{new}\n click>=8.1",
                      filename)


def image_pair(old: str, new: str) -> dict:
    return with_patch("4772", f"@@ -1,2 +1,2 @@\n-FROM {old}\n+FROM {new}\n WORKDIR /app")


def judge(fx: dict, author=DEPENDABOT, files="fixture"):
    return merge_gate.evaluate_dependabot(
        fx["branch"], author, fx["commits"],
        fx["files"] if files == "fixture" else files)


def gate(fx: dict, comments=None, files="fixture", author=DEPENDABOT):
    return merge_gate.decide(
        HEAD, QA_LOGIN, GREEN_CI, APPROVE if comments is None else comments,
        frozenset(), "ahead",
        head_branch=fx["branch"], pr_author=author, pr_commits=fx["commits"],
        pr_files=fx["files"] if files == "fixture" else files,
    )


class SameMajorProvedFromTheDiffTest(unittest.TestCase):
    """#4777, #4779, #4780 and #4781: a requirement range whose lowest major
    and admitted majors are unchanged is proved, condition D does not block,
    and the proof rides every later decision's notes into the run log."""

    def test_evaluate_dependabot_proves_each_from_the_diff(self):
        for key in SAME_MAJOR:
            with self.subTest(pr=key):
                fx = fixture(key)
                blocked, notes = judge(fx)
                self.assertIsNone(blocked, blocked and blocked.reason)
                self.assertEqual(notes, fx["proved"])

    def test_each_merges_with_green_checks_and_a_bound_approve(self):
        for key in SAME_MAJOR:
            with self.subTest(pr=key):
                fx = fixture(key)
                d = gate(fx)
                self.assertEqual(d.action, "merge", d.reason)
                self.assertEqual(d.notes[:len(fx["proved"])], fx["proved"])

    def test_without_the_files_each_still_waits_for_a_person(self):
        # The argument absent is today's behavior, exactly.
        for key in SAME_MAJOR:
            with self.subTest(pr=key):
                fx = fixture(key)
                blocked, notes = judge(fx, files=None)
                self.assertEqual(blocked.action, "human")
                self.assertIn("no machine-readable update-type", blocked.reason)
                self.assertEqual(notes, [])
                self.assertEqual(gate(fx, files=None).action, "human")

    def test_the_proof_leads_a_checks_wait_too(self):
        fx = fixture("4779")
        d = merge_gate.decide(
            HEAD, QA_LOGIN, RED_CI, APPROVE, frozenset(), "ahead",
            head_branch=fx["branch"], pr_author=DEPENDABOT,
            pr_commits=fx["commits"], pr_files=fx["files"])
        self.assertEqual(d.action, "wait", d.reason)
        self.assertEqual(d.notes, fx["proved"])

    def test_the_proof_comes_ahead_of_the_finished_check_notes(self):
        fx = fixture("4779")
        lagging = [{"name": "unit", "status": "in_progress",
                    "conclusion": "success",
                    "completed_at": "2026-12-01T15:39:00Z",
                    "check_suite": {"id": 7}}]
        runs = [{"id": 70, "name": "CI", "path": ".github/workflows/ci.yml",
                 "event": "pull_request", "status": "completed",
                 "check_suite_id": 7}]
        d = merge_gate.decide(
            HEAD, QA_LOGIN, lagging, APPROVE, frozenset(), "ahead",
            head_branch=fx["branch"], pr_author=DEPENDABOT,
            pr_commits=fx["commits"], pr_files=fx["files"],
            workflow_runs=runs)
        self.assertEqual(d.action, "merge", d.reason)
        self.assertEqual(d.notes[0], fx["proved"][0])
        self.assertIn('check "unit" read as finished', d.notes[1])


class ImageTagProvedFromTheDiffTest(unittest.TestCase):
    """#4772 and #4773: `python:3.14-slim` → `python:3.15-slim` is the same
    major, so condition D does not hold it — the critic's REQUEST_CHANGES
    does, and the proof is still in that decision's notes."""

    def test_one_proof_line_per_from_line(self):
        for key in IMAGE_TAGS:
            with self.subTest(pr=key):
                fx = fixture(key)
                blocked, notes = judge(fx)
                self.assertIsNone(blocked, blocked and blocked.reason)
                self.assertEqual(notes, fx["proved"])
        self.assertEqual(len(FIXTURES["4773"]["proved"]), 3)

    def test_the_critics_request_changes_still_holds_it(self):
        for key in IMAGE_TAGS:
            with self.subTest(pr=key):
                fx = fixture(key)
                d = gate(fx, comments=REQUEST_CHANGES)
                self.assertNotIn(d.action, ("merge", "human"), d.reason)
                self.assertEqual(d.action, "hold", d.reason)
                self.assertEqual(d.notes[:len(fx["proved"])], fx["proved"])


class MajorOrUnreadableFromTheDiffTest(unittest.TestCase):
    """Anything that crosses or newly admits a major, and anything the gate
    cannot pair, is a person's call — and the reason says which line."""

    def assertHuman(self, fx, *named):
        blocked, notes = judge(fx)
        self.assertIsNotNone(blocked, "condition D proved it")
        self.assertEqual(blocked.action, "human", blocked.reason)
        self.assertIn("waiting for human merge", blocked.reason)
        for text in named:
            self.assertIn(text, blocked.reason)
        self.assertEqual(notes, [])
        self.assertEqual(gate(fx).action, "human")
        return blocked

    def test_foundry_207_newly_admits_a_major(self):
        self.assertHuman(fixture("foundry-207"), "sentry-sdk", "<3", "<4")

    def test_a_lower_bound_that_crosses_a_major(self):
        self.assertHuman(requirement_pair("pydantic>=2.9,<3", "pydantic>=3.0,<4"),
                         "pydantic", ">=2.9,<3", ">=3.0,<4")

    def test_an_upper_bound_removed(self):
        self.assertHuman(requirement_pair("sentry-sdk>=2.40,<3", "sentry-sdk>=2.40"),
                         "sentry-sdk", ">=2.40,<3", ">=2.40")

    def test_the_swapped_4779_is_still_the_same_major(self):
        # The card's example edit: the `-`/`+` lines of #4779 swapped is a
        # downgrade inside major 1, and nothing about it crosses a major.
        fx = requirement_pair("boto3>=1.44.13,<2", "boto3>=1.43.121,<2")
        blocked, notes = judge(fx)
        self.assertIsNone(blocked, blocked and blocked.reason)
        self.assertEqual(notes, ["proved from the diff: boto3 >=1.44.13,<2 → >=1.43.121,<2"])

    def test_an_image_whose_first_number_changes(self):
        self.assertHuman(image_pair("node:22-alpine", "node:24-alpine"),
                         "node", "22-alpine", "24-alpine")

    def test_an_image_whose_suffix_changes(self):
        self.assertHuman(image_pair("python:3.14-slim", "python:3.14-alpine"),
                         "python", "3.14-slim", "3.14-alpine")

    def test_an_image_tag_that_is_not_numeric(self):
        self.assertHuman(image_pair("python:3.14-slim", "python:latest"),
                         "python", "latest")

    def test_an_image_pinned_by_digest(self):
        self.assertHuman(image_pair("python:3.14-slim",
                                    "python:3.15-slim@sha256:" + "ab" * 32),
                         "python")

    def test_a_different_image(self):
        self.assertHuman(image_pair("python:3.14-slim", "pypy:3.15-slim"),
                         "console/backend/Dockerfile")

    def test_a_different_package(self):
        self.assertHuman(requirement_pair("boto3>=1.43.121,<2", "botocore>=1.44.13,<2"),
                         "infra/requirements.txt", "boto3")

    def test_different_extras(self):
        self.assertHuman(requirement_pair("psycopg[binary]>=3.3.6", "psycopg[c]>=3.3.9"),
                         "infra/requirements.txt", "psycopg")

    def test_one_pair_and_one_unrelated_line(self):
        fx = with_patch("4779", (
            "@@ -1,3 +1,4 @@\n"
            "-boto3>=1.43.121,<2\n"
            "+boto3>=1.44.13,<2\n"
            "+--extra-index-url https://example.invalid/simple\n"
            " click>=8.1\n"
            " pyyaml>=6.0"))
        self.assertHuman(fx, "infra/requirements.txt",
                         "--extra-index-url https://example.invalid/simple")

    def test_one_pair_and_one_unpaired_requirement(self):
        fx = with_patch("4779", (
            "@@ -1,3 +1,4 @@\n"
            "-boto3>=1.43.121,<2\n"
            "+boto3>=1.44.13,<2\n"
            "+requests>=2.32\n"
            " click>=8.1"))
        self.assertHuman(fx, "infra/requirements.txt", "requests>=2.32")

    def test_an_unrelated_line_in_a_dockerfile(self):
        fx = with_patch("4772", (
            "@@ -1,4 +1,4 @@\n"
            "-FROM python:3.14-slim\n"
            "+FROM python:3.15-slim\n"
            " \n"
            "-WORKDIR /app\n"
            "+WORKDIR /srv\n"
            " COPY requirements.txt ."))
        self.assertHuman(fx, "console/backend/Dockerfile", "WORKDIR /app")

    def test_a_file_with_no_patch(self):
        fx = fixture("4773")
        del fx["files"][1]["patch"]
        self.assertHuman(fx, "docker/worker.Dockerfile")

    def test_a_file_the_gate_does_not_read(self):
        # npm stays a person's call until one is seen with no level (card:
        # not in this card), so #4775's diff stripped of its trailers is
        # not proved.
        fx = fixture("4775")
        fx["commits"] = [message_commit(
            fx["commits"][0]["commit"]["message"].replace(
                "  update-type: version-update:semver-minor\n", ""))]
        self.assertHuman(fx, "infra/package.json")


class TheTrailerStillDecidesTest(unittest.TestCase):
    """#4775, the control: judged by its update-type lines exactly as before,
    with the files argument absent and present, and no diff proof either way."""

    def test_the_control_answers_as_before(self):
        fx = fixture("4775")
        for files in (None, fx["files"], []):
            with self.subTest(files=files):
                blocked, notes = judge(fx, files=files)
                self.assertIsNone(blocked)
                self.assertEqual(notes, [])
                d = gate(fx, files=files)
                self.assertEqual(d.action, "merge", d.reason)
                self.assertFalse(any("proved from the diff" in n for n in d.notes))

    def test_a_major_trailer_is_not_rescued_by_a_same_major_diff(self):
        fx = fixture("4779")
        fx["commits"] = [dependabot_commit("major")]
        blocked, notes = judge(fx)
        self.assertEqual(blocked.action, "human")
        self.assertIn("semver-major", blocked.reason)
        self.assertEqual(notes, [])


class UnreadableFilesWaitTest(unittest.TestCase):
    """Files the gate was handed but cannot read are never `human` and never
    a merge: the next wake reads them again."""

    def test_no_files_waits(self):
        for files in ([], [[]], [{"status": "modified"}], [{"filename": ""}]):
            with self.subTest(files=files):
                blocked, notes = judge(fixture("4779"), files=files)
                self.assertEqual(blocked.action, "wait", blocked.reason)
                self.assertEqual(notes, [])
                self.assertEqual(gate(fixture("4779"), files=files).action, "wait")


class NotDependabotNeverReadsTheFilesTest(unittest.TestCase):
    """A dependabot-named branch another author opened is `human` as before,
    and its files are never consulted."""

    class Untouchable(list):
        def __iter__(self):
            raise AssertionError("the files were consulted")

        def __len__(self):
            raise AssertionError("the files were consulted")

        def __bool__(self):
            raise AssertionError("the files were consulted")

    def test_the_author_decides_first(self):
        fx = fixture("4779")
        files = self.Untouchable(fx["files"])
        for author in ("agent-bureau-bot[bot]", "someuser"):
            with self.subTest(author=author):
                blocked, notes = judge(fx, author=author, files=files)
                self.assertEqual(blocked.action, "human")
                self.assertIn("not dependabot[bot]", blocked.reason)
                self.assertEqual(notes, [])

    def test_an_agent_branch_ignores_them(self):
        fx = fixture("foundry-207")
        fx["branch"] = "agent/DRE-9525-x"
        blocked, notes = judge(fx, author="agent-bureau-bot[bot]",
                               files=self.Untouchable(fx["files"]))
        self.assertIsNone(blocked)
        self.assertEqual(notes, [])


class DiffProofCliTest(unittest.TestCase):
    """main() reads `--pr-files-file` through flatten_pages and prints the
    proof as `note=` lines; a file it cannot read waits."""

    def run_cli(self, fx, files_payload=None, files_raw=None, comments=None,
                omit_files=False):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "cr.json").write_text(json.dumps({"check_runs": GREEN_CI}))
            (td / "cm.json").write_text(json.dumps(APPROVE if comments is None else comments))
            (td / "wr.json").write_text(json.dumps({"workflow_runs": []}))
            (td / "cp.json").write_text(json.dumps({"status": "ahead"}))
            (td / "pc.json").write_text(json.dumps(fx["commits"]))
            argv = [
                "--head-sha", HEAD, "--qa-login", QA_LOGIN,
                "--check-runs-file", str(td / "cr.json"),
                "--comments-file", str(td / "cm.json"),
                "--workflow-runs-file", str(td / "wr.json"),
                "--compare-file", str(td / "cp.json"),
                "--head-branch", fx["branch"], "--pr-author", DEPENDABOT,
                "--pr-commits-file", str(td / "pc.json"),
            ]
            if not omit_files:
                pf = td / "pf.json"
                if files_raw is not None:
                    pf.write_text(files_raw)
                elif files_payload is not None:
                    pf.write_text(json.dumps(files_payload))
                argv += ["--pr-files-file", str(pf)]
            return subprocess.run([sys.executable, str(SCRIPT), *argv],
                                  capture_output=True, text=True)

    @staticmethod
    def notes(stdout):
        return [ln[len("note="):] for ln in stdout.splitlines() if ln.startswith("note=")]

    @staticmethod
    def decision(stdout):
        return dict(ln.split("=", 1) for ln in stdout.splitlines()
                    if ln.startswith(("decision=", "reason=")))

    def test_each_same_major_pr_merges_with_its_proof_as_a_note(self):
        for key in SAME_MAJOR:
            with self.subTest(pr=key):
                fx = fixture(key)
                # `gh api --paginate --slurp` writes one array per page.
                proc = self.run_cli(fx, files_payload=[fx["files"]])
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.decision(proc.stdout)["decision"], "merge", proc.stdout)
                for line in fx["proved"]:
                    self.assertIn(line, self.notes(proc.stdout))

    def test_main_called_in_process_prints_the_note(self):
        fx = fixture("4777")
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            paths = {}
            for name, payload in (("cr", {"check_runs": GREEN_CI}), ("cm", APPROVE),
                                  ("wr", {"workflow_runs": []}), ("cp", {"status": "ahead"}),
                                  ("pc", fx["commits"]), ("pf", [fx["files"]])):
                paths[name] = td / f"{name}.json"
                paths[name].write_text(json.dumps(payload))
            import contextlib
            import io
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = merge_gate.main([
                    "--head-sha", HEAD, "--qa-login", QA_LOGIN,
                    "--check-runs-file", str(paths["cr"]),
                    "--comments-file", str(paths["cm"]),
                    "--workflow-runs-file", str(paths["wr"]),
                    "--compare-file", str(paths["cp"]),
                    "--head-branch", fx["branch"], "--pr-author", DEPENDABOT,
                    "--pr-commits-file", str(paths["pc"]),
                    "--pr-files-file", str(paths["pf"]),
                ])
        self.assertEqual(rc, 0)
        self.assertIn(f"note={fx['proved'][0]}", out.getvalue().splitlines())
        self.assertIn("decision=merge", out.getvalue().splitlines())

    def test_a_flat_list_reads_too(self):
        fx = fixture("4779")
        proc = self.run_cli(fx, files_payload=fx["files"])
        self.assertEqual(self.decision(proc.stdout)["decision"], "merge", proc.stdout)

    def test_omitting_the_argument_is_todays_human(self):
        proc = self.run_cli(fixture("4779"), omit_files=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.decision(proc.stdout)["decision"], "human")
        self.assertEqual(self.notes(proc.stdout), [])

    def test_unreadable_files_wait(self):
        cases = {"missing": dict(), "not json": dict(files_raw="<html>"),
                 "empty": dict(files_payload=[]), "an object": dict(files_payload={})}
        for label, kwargs in cases.items():
            with self.subTest(case=label):
                proc = self.run_cli(fixture("4779"), **kwargs)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.decision(proc.stdout)["decision"], "wait", proc.stdout)


class EvaluateAndMergeReadsTheFilesTest(unittest.TestCase):
    """evaluate_and_merge.sh reads `pulls/<n>/files` on a dependabot/* branch
    only, every page, and hands the file to the gate."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tests"))
        import test_merge_gate_one_read as one_read
        cls.one_read = one_read

    def files_reads(self, run):
        return [c for c in run.calls if c[:1] == ["api"]
                and any(f"/pulls/{self.one_read.PR}/files" in a for a in c)]

    def test_an_agent_branch_never_reads_the_files(self):
        run = self.one_read.run_gate(self.one_read.green_fixture())
        self.assertEqual(run.decision(), "merge", run.explain())
        self.assertEqual(self.files_reads(run), [], run.explain())

    def test_a_dependabot_branch_reads_every_page_and_passes_it_through(self):
        # No update-type line: today's answer is `human`. The stub answers
        # the files read with `{}`, which is not a files record, so the
        # gate — handed the file — waits instead. That is the pass-through.
        fx = fixture("4779")
        run = self.one_read.run_gate({
            "view": self.one_read.view(headRefName=fx["branch"],
                                       author={"is_bot": True, "login": "app/dependabot"}),
            "check_runs": self.one_read.GREEN_CI,
            "workflow_runs": [self.one_read.CI_RUN_DONE],
            "pr_commits": fx["commits"],
        })
        reads = self.files_reads(run)
        self.assertEqual(len(reads), 1, run.explain())
        self.assertIn("--paginate", reads[0])
        self.assertIn("--slurp", reads[0])
        self.assertIn(f"repos/{self.one_read.REPO}/pulls/{self.one_read.PR}/files?per_page=100",
                      reads[0])
        self.assertEqual(run.decision(), "wait", run.explain())
        self.assertEqual(run.merges, [])

    def test_the_read_sits_inside_the_dependabot_case_and_falls_back_to_empty(self):
        text = (ROOT / "scripts" / "evaluate_and_merge.sh").read_text()
        read = text.find('pulls/$PR/files?per_page=100')
        self.assertGreater(read, -1)
        guard = text.rfind("dependabot/*)", 0, read)
        self.assertGreater(guard, -1, "the files read is not inside a dependabot/* case")
        self.assertNotIn("esac", text[guard:read])
        self.assertIn("|| echo '[]' > /tmp/pr-files.json", text[read:read + 300])
        self.assertIn("--pr-files-file /tmp/pr-files.json", text)


if __name__ == "__main__":
    unittest.main()
