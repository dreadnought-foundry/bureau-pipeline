"""Regression pin: DRE-2020 — the dispatch pool must pass every allowed_bots gate.

The 4-app dispatch pool (agent-bureau-bot-2/-3/-4, worker-identical GitHub
Apps added for API quota) authors PRs in product repos, but every
claude-code-action allowlist that admitted the worker bot hardcoded only
`agent-bureau-bot`. The QA critic and verifier therefore crashed on every
pool-authored PR:

    Workflow initiated by non-human actor: agent-bureau-bot-3 (type: Bot).
    Add bot to allowed_bots list

(observed live: dreadnought-foundry/agent-bureau PR #1901, QA Review run
29112893529).

This suite reads the LIVE workflow YAML at test time (same live-extraction
pattern as test_agent_fix_identity_gate.py — no copied fixtures) and pins:

  1. Wherever `agent-bureau-bot` appears in an allowed_bots value, ALL pool
     members (-2/-3/-4) appear too. Written generically over every workflow
     file, so a future workflow that allowlists the worker bot is caught the
     moment it lands without the pool.
  2. agent-fix.yml's allowlist stays EXACTLY `agent-bureau-qa-bot,github-actions`
     — that gate is a deliberate security lock (DRE-1988, see
     test_agent_fix_identity_gate.py) and must not be widened for the pool.
  3. No allowlist outside medic.yml is the `*` wildcard.

DRE-2037 extends the invariant: every bot identity that can LEGITIMATELY
trigger a workflow must be in that workflow's allowed_bots. The DRE-1924
merge gate updates a behind branch as agent-bureau-qa-bot, whose push fires
`pull_request: synchronize` on qa-review and verify — so those two must
admit the qa-bot (runs 29162737344/29162589799 crashed without it), while
agent-task and plan must NOT (the qa-bot never authors builds — two-robot
authorship separation).

DRE-2039 is the third occurrence of the class: dependabot[bot] opens and
rebases its own PRs, so its pushes fire `pull_request` on qa-review and
verify — both must admit `dependabot` (the action matches the actor slug
without GitHub's reserved "[bot]" suffix, same as every entry here) or the
critic crashes on every dependency PR and the merge gate waits forever.
Dependabot never authors card builds, so agent-task and plan must NOT
admit it, and agent-fix's deliberate exact list stays untouched.

DRE-2053 is the fourth: reconcile dispatches workflows with the workflow's
own GITHUB_TOKEN (GH_DISPATCH_TOKEN — the App token 403s on the dispatch
API, DRE-1254), so every reconcile-initiated `workflow_dispatch` run's
initiating actor is `github-actions` (type: Bot). The DRE-2047 dependabot
review dispatches all crashed on qa-review's actor gate (agent-bureau run
29197368605). Rather than chase the reachable-today subset, EVERY
allowed_bots site must admit `github-actions` — any workflow here can
become a `gh workflow run` target of reconcile/merge-gate tomorrow, and
this lockout class has now shipped four times. medic.yml's deliberate `*`
satisfies it trivially; no new wildcard is allowed (NoNewWildcardTest).
"""
import glob
import os
import re
import unittest

WORKFLOWS_DIR = os.path.join(
    os.path.dirname(__file__), "..", ".github", "workflows"
)

WORKER_BOT = "agent-bureau-bot"
POOL_BOTS = ["agent-bureau-bot-2", "agent-bureau-bot-3", "agent-bureau-bot-4"]
QA_BOT = "agent-bureau-qa-bot"

ALLOWED_BOTS_RE = re.compile(r"^\s*allowed_bots:\s*(.+?)\s*$", re.M)


def workflow_files():
    files = sorted(
        glob.glob(os.path.join(WORKFLOWS_DIR, "*.yml"))
        + glob.glob(os.path.join(WORKFLOWS_DIR, "*.yaml"))
    )
    assert files, f"no workflow files found under {WORKFLOWS_DIR}"
    return files


def allowed_bots_values(path):
    """All allowed_bots values in a live workflow file, as token lists.

    Values may be bare (`a,b`) or quoted (`"a,b"`); tokens are compared
    exactly (agent-bureau-bot-2 and agent-bureau-qa-bot are NOT the worker
    bot), so this survives whitespace/quoting churn but catches omissions.
    """
    values = []
    for raw in ALLOWED_BOTS_RE.findall(open(path).read()):
        value = raw.strip().strip("\"'")
        values.append([token.strip() for token in value.split(",")])
    return values


def all_sites():
    """(filename, token-list) for every allowed_bots site in the live repo."""
    sites = []
    for path in workflow_files():
        for tokens in allowed_bots_values(path):
            sites.append((os.path.basename(path), tokens))
    return sites


class PoolCoversEveryWorkerAllowlistTest(unittest.TestCase):
    """Wherever the worker bot is allowed, the whole pool must be allowed."""

    def test_worker_allowlists_exist(self):
        # Sanity: the invariant below is vacuous if extraction finds nothing.
        worker_sites = [s for s in all_sites() if WORKER_BOT in s[1]]
        self.assertGreaterEqual(
            len(worker_sites), 6,
            "expected worker-bot allowlists in qa-review.yml (x2), "
            f"verify.yml (x2), agent-task.yml, plan.yml (x6); found {worker_sites}",
        )

    def test_every_worker_allowlist_includes_the_full_pool(self):
        failures = []
        for filename, tokens in all_sites():
            if WORKER_BOT not in tokens:
                continue
            missing = [bot for bot in POOL_BOTS if bot not in tokens]
            if missing:
                failures.append(f"{filename}: allowed_bots={tokens} missing {missing}")
        self.assertEqual(
            failures, [],
            "every allowed_bots that admits agent-bureau-bot must admit the "
            "whole dispatch pool (bot-2/3/4), or pool-authored PRs crash the "
            "critic/verifier:\n" + "\n".join(failures),
        )

    def test_expected_files_each_carry_a_pooled_worker_allowlist(self):
        # The known sites, pinned per-file so a file-level regression is
        # named directly in the failure. plan.yml carries EIGHT: the planner,
        # its re-plan pass after a send-back at either critic (the post-approval
        # one since DRE-3088), the first critic's two
        # rounds and the post-approval critic (DRE-2721), the wave planner on
        # the wave route (DRE-2845), and the pre-approval critic on the
        # one-off route (DRE-3041). 8 → 12 with DRE-3970: each of the four
        # planner steps has its same-step re-run on the next rung. 12 → 13
        # with DRE-5376: the one-off revision step, where the planner
        # rewrites a one-off the pre-approval critic sent back.
        expected = {
            "qa-review.yml": 2,
            "verify.yml": 2,
            # Three since DRE-4108: the agent step and its two retries
            # for a pre-model GitHub rate-limit refusal. Every one of
            # them is checked for the whole pool below, which is the
            # point — a retry admitting a narrower set than the attempt
            # it repeats would crash on the actor the first one allowed.
            # Three rate-limit attempts and two early-stop continuations
            # (DRE-9619).
            "agent-task.yml": 5,
            "plan.yml": 13,
        }
        for filename, count in expected.items():
            sites = [
                tokens for name, tokens in all_sites()
                if name == filename and WORKER_BOT in tokens
            ]
            self.assertEqual(
                len(sites), count,
                f"{filename}: expected {count} worker allowed_bots site(s), found {sites}",
            )
            for tokens in sites:
                for bot in POOL_BOTS:
                    self.assertIn(
                        bot, tokens,
                        f"{filename}: allowed_bots={tokens} is missing {bot}",
                    )


class QaBotTriggersReviewButNeverAuthorsTest(unittest.TestCase):
    """DRE-2037: the DRE-1924 merge gate updated a behind PR branch as the
    qa-bot; that push fired `pull_request: synchronize` on qa-review and
    verify, so both must admit agent-bureau-qa-bot or every gate-freshened PR
    got a crashed critic instead of a fresh review.

    DRE-2416 removed that push, and for a while the entries were defence in
    depth. Since DRE-4912 they are LOAD-BEARING again: the merge gate's
    order-sensitive refresh (DRE-5070) updates a branch whose merge would
    fork `main`, under the qa-bot token, and the `synchronize` it fires must
    reach a review and CI that refuse the second head. The qa-bot must never
    author builds, so agent-task and plan must NOT admit it (two-robot
    authorship separation)."""

    def test_qa_review_and_verify_admit_the_qa_bot(self):
        expected = {"qa-review.yml": 2, "verify.yml": 2}
        for filename, count in expected.items():
            sites = [
                tokens for name, tokens in all_sites() if name == filename
            ]
            self.assertEqual(
                len(sites), count,
                f"{filename}: expected {count} allowed_bots site(s), found {sites}",
            )
            for tokens in sites:
                self.assertIn(
                    QA_BOT, tokens,
                    f"{filename}: allowed_bots={tokens} is missing {QA_BOT} — "
                    "any qa-bot-authored push triggers this workflow as the "
                    "qa-bot and crashes it (the DRE-2037 class)",
                )

    def test_agent_task_and_plan_exclude_the_qa_bot(self):
        for filename in ("agent-task.yml", "plan.yml"):
            sites = [
                tokens for name, tokens in all_sites() if name == filename
            ]
            self.assertTrue(sites, f"{filename}: no allowed_bots site found")
            for tokens in sites:
                self.assertNotIn(
                    QA_BOT, tokens,
                    f"{filename}: allowed_bots={tokens} must not admit "
                    f"{QA_BOT} — the qa-bot never authors builds",
                )


class DependabotTriggersReviewButNeverAuthorsTest(unittest.TestCase):
    """DRE-2039: dependabot[bot]'s own pushes (open, rebase, recreate) fire
    `pull_request` on qa-review and verify, so both must admit `dependabot`
    — the review a dependabot PR MUST get before the merge gate will touch
    it. Dependabot never authors card builds, so agent-task and plan must
    NOT admit it (same authorship separation as the qa-bot)."""

    DEPENDABOT = "dependabot"

    def test_qa_review_and_verify_admit_dependabot(self):
        expected = {"qa-review.yml": 2, "verify.yml": 2}
        for filename, count in expected.items():
            sites = [
                tokens for name, tokens in all_sites() if name == filename
            ]
            self.assertEqual(
                len(sites), count,
                f"{filename}: expected {count} allowed_bots site(s), found {sites}",
            )
            for tokens in sites:
                self.assertIn(
                    self.DEPENDABOT, tokens,
                    f"{filename}: allowed_bots={tokens} is missing "
                    f"{self.DEPENDABOT} — dependabot's own PR events crash "
                    "the critic/verifier without it (DRE-2039)",
                )

    def test_agent_task_and_plan_exclude_dependabot(self):
        for filename in ("agent-task.yml", "plan.yml"):
            sites = [
                tokens for name, tokens in all_sites() if name == filename
            ]
            self.assertTrue(sites, f"{filename}: no allowed_bots site found")
            for tokens in sites:
                self.assertNotIn(
                    self.DEPENDABOT, tokens,
                    f"{filename}: allowed_bots={tokens} must not admit "
                    f"{self.DEPENDABOT} — dependabot never authors builds",
                )

    def test_agent_fix_excludes_dependabot(self):
        # Redundant with AgentFixGateUnchangedTest's exact-equality pin, but
        # names the DRE-2039 requirement directly if that list ever widens.
        path = os.path.join(WORKFLOWS_DIR, "agent-fix.yml")
        for tokens in allowed_bots_values(path):
            self.assertNotIn(self.DEPENDABOT, tokens)


class EverySiteAdmitsGithubActionsTest(unittest.TestCase):
    """DRE-2053: reconcile's `gh workflow run` dispatches carry the
    workflow's own GITHUB_TOKEN, so the dispatched run's initiating actor is
    `github-actions` — every allowed_bots site must admit it or the next
    reconcile-reachable call site crashes before reviewing (4th lockout of
    this class). The wildcard counts as admitting (medic.yml only —
    NoNewWildcardTest keeps `*` from spreading)."""

    GITHUB_ACTIONS = "github-actions"

    def test_every_allowed_bots_site_admits_github_actions(self):
        failures = []
        for filename, tokens in all_sites():
            if self.GITHUB_ACTIONS not in tokens and "*" not in tokens:
                failures.append(f"{filename}: allowed_bots={tokens}")
        self.assertEqual(
            failures, [],
            "every allowed_bots must admit github-actions — reconcile's "
            "workflow_dispatch runs initiate as github-actions (type: Bot) "
            "and crash the action's actor gate without it (DRE-2053):\n"
            + "\n".join(failures),
        )


class AgentFixGateUnchangedTest(unittest.TestCase):
    """agent-fix's allowlist is a security gate (DRE-1988) — the pool never
    triggers agent-fix (the qa-bot verdict comment does), so it must stay
    exactly as-is."""

    def test_agent_fix_allowlist_is_exactly_qa_bot_and_github_actions(self):
        path = os.path.join(WORKFLOWS_DIR, "agent-fix.yml")
        values = allowed_bots_values(path)
        self.assertEqual(
            values, [["agent-bureau-qa-bot", "github-actions"]],
            "agent-fix.yml allowed_bots must remain exactly "
            "'agent-bureau-qa-bot,github-actions' (identity gate, DRE-1988)",
        )


class NoNewWildcardTest(unittest.TestCase):
    """Only medic.yml may run for any bot actor."""

    def test_no_wildcard_allowlist_outside_medic(self):
        offenders = [
            (filename, tokens) for filename, tokens in all_sites()
            if filename != "medic.yml" and "*" in tokens
        ]
        self.assertEqual(
            offenders, [],
            f"wildcard allowed_bots is only permitted in medic.yml: {offenders}",
        )


if __name__ == "__main__":
    unittest.main()
