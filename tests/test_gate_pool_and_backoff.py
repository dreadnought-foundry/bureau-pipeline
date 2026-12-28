"""The two gate workflows and the API-quota bucket they run on (DRE-2427).

Live evidence (agent-bureau PR #2045, Verify run 31659904468):

    2026-08-13T02:27:07Z GET /users/agent-bureau-bot%5Bbot%5D - 403
    ##[error]Action failed with error: API rate limit exceeded for
    installation ID 123249480
    2026-08-13T02:27:08Z GET /users/agent-bureau-bot%5Bbot%5D - 403
    ##[error]API rate limit exceeded for installation ID 123249480

Two distinct defects, one symptom:

  1. verify.yml minted the agent's `github_token` from BUREAU_APP_ID — pool
     slot 1, installation 123249480 — so the Verifier died in
     claude-code-action's PREFLIGHT, before the model was ever reached. The
     4-app dispatch pool (DRE-2013) existed but only agent-task.yml and
     red-main-repair.yml used it. dispatch_pool.py picks the app with the
     MOST remaining core quota, so a pooled verify would have stepped off
     the drained bucket on its own.

  2. The two 403s above are 1.7 SECONDS apart: attempt 1 and its retry.
     A rate-limit 403 is a DETERMINISTIC failure for the rest of the hourly
     window — an immediate re-run with byte-identical parameters cannot
     succeed. It is pure waste, and it happened four times on that one PR.

qa-review.yml is deliberately NOT pooled — see
QaReviewKeepsItsOwnQuotaBucketTest. It already mints from the SEPARATE
qa-bot App (DRE-1921); moving it onto the pool would take the critic OFF a
healthy dedicated bucket and ONTO the contended one. Every QA Review run on
PR #2045 succeeded while Verify died, which is that split working.

These read the LIVE workflow YAML (same live-extraction pattern as
test_dispatch_pool_wiring.py — no copied fixtures).
"""

import os
import re
import sys
import unittest

import yaml

WORKFLOWS_DIR = os.path.join(
    os.path.dirname(__file__), "..", ".github", "workflows"
)

# The pool as provisioned today: original + agent-bureau-bot-2/3/4.
POOL_SLOTS = [2, 3, 4]

# A retry that fires faster than this is not a retry, it is a second copy of
# the same failed call. 60s is the floor the card sets; verify.yml uses more
# (see BACKOFF_SECONDS in the workflow comment).
MIN_BACKOFF_SECONDS = 60

# The login each verifier try uses, first and second (DRE-13828): the selected
# app's, and for the retry the same one minted afresh, since it lasts an hour.
WORKER_TOKENS = [
    "${{ steps.worker.outputs.token }}",
    "${{ steps.worker_retry.outputs.token || steps.worker.outputs.token }}",
]

_SLEEP_RE = re.compile(r"\bsleep\s+(\d+)\b")
_MAX_TURNS_RE = re.compile(r"--max-turns\s+(\d+)")

# Neither gate's budget may drop below this. The qa-review turn-budget PR
# asserts the same literal floor against verify.yml from its side, so the two
# changes cannot break each other: raising is always safe, lowering is not.
TURN_BUDGET_FLOOR = 60

# A crashed verify must reach its own crash handling. `timeout-minutes` is a
# JOB cap: when it fires, the runner cancels every remaining step — including
# the `if: always()` neutral-status post and the loud failure the medic reads.
# A timeout is therefore strictly WORSE than a clean error_max_turns, so the
# budget below has to fit inside the clock with room to spare.
MIN_JOB_TIMEOUT_MINUTES = 45


def load(filename):
    with open(os.path.join(WORKFLOWS_DIR, filename)) as f:
        return yaml.safe_load(f)


def steps(filename, job):
    return load(filename)["jobs"][job]["steps"]


def step_index(filename, job, pred, label):
    for i, s in enumerate(steps(filename, job)):
        if pred(s):
            return i, s
    raise AssertionError(f"{filename}: no step matching {label}")


def workflow_call_secrets(filename):
    wf = load(filename)
    # pyyaml parses a bare `on:` key as the boolean True.
    on = wf.get("on") or wf.get(True)
    return on["workflow_call"]["secrets"]


def sleep_seconds(step):
    """The longest `sleep N` in a step's run block, or None."""
    found = [int(n) for n in _SLEEP_RE.findall(step.get("run") or "")]
    return max(found) if found else None


class VerifyIsPoolAwareTest(unittest.TestCase):
    """verify.yml must select from the dispatch pool, exactly as
    agent-task.yml does, and the VERIFIER must consume the selected token —
    a pool nothing draws from is dead weight."""

    WF, JOB = "verify.yml", "verify"

    def selector(self):
        return step_index(
            self.WF, self.JOB,
            lambda s: "dispatch_pool.py select" in (s.get("run") or ""),
            "selector (dispatch_pool.py select)",
        )

    def worker_mint(self):
        return step_index(
            self.WF, self.JOB,
            lambda s: s.get("id") == "worker"
            and "create-github-app-token" in (s.get("uses") or ""),
            "worker mint (id: worker)",
        )

    def advertised_slots(self):
        _, sel = self.selector()
        env = sel.get("env") or {}
        slots = set()
        for name in env:
            m = re.match(r"^BUREAU_(?:APP_ID|POOL_TOKEN)_([0-9]+)$", name)
            if m:
                slots.add(int(m.group(1)))
        return sorted(slots)

    def test_pool_slots_are_advertised(self):
        self.assertEqual(self.advertised_slots(), POOL_SLOTS)

    def test_selector_runs_after_the_pipeline_checkout(self):
        # dispatch_pool.py lives in the .bureau-pipeline checkout.
        co_i, _ = step_index(
            self.WF, self.JOB,
            lambda s: (s.get("with") or {}).get("path") == ".bureau-pipeline",
            "bureau-pipeline checkout",
        )
        sel_i, _ = self.selector()
        self.assertGreater(sel_i, co_i)

    def test_selector_runs_before_the_worker_mint(self):
        sel_i, _ = self.selector()
        mint_i, _ = self.worker_mint()
        self.assertLess(sel_i, mint_i)

    def test_selector_gets_tokens_ids_and_a_hash_key(self):
        _, sel = self.selector()
        env = sel.get("env") or {}
        # Slot 1 = the original app, probed with the already-minted boot token.
        self.assertIn("BUREAU_APP_ID", env)
        self.assertIn("BUREAU_POOL_TOKEN", env)
        self.assertIn("BUREAU_POOL_KEY", env)
        for n in self.advertised_slots():
            self.assertIn(f"BUREAU_APP_ID_{n}", env)
            self.assertIn(
                f"steps.probe_{n}.outputs.token", env[f"BUREAU_POOL_TOKEN_{n}"]
            )

    def test_every_advertised_slot_has_a_guarded_probe_mint(self):
        # Absent secrets must SKIP the probe (the pool shrinks), and a broken
        # pool app must never fail the build.
        sel_i, _ = self.selector()
        for n in self.advertised_slots():
            i, probe = step_index(
                self.WF, self.JOB,
                lambda s, n=n: s.get("id") == f"probe_{n}", f"probe_{n}",
            )
            self.assertLess(i, sel_i, f"probe_{n} must run before the selector")
            self.assertIn("create-github-app-token", probe.get("uses") or "")
            self.assertIn(f"BUREAU_APP_ID_{n}", str(probe.get("if")))
            self.assertTrue(
                probe.get("continue-on-error"),
                f"probe_{n} must not fail the build on a broken pool app",
            )
            with_ = probe.get("with") or {}
            self.assertIn(f"BUREAU_APP_ID_{n}", with_.get("app-id", ""))
            self.assertIn(
                f"BUREAU_APP_PRIVATE_KEY_{n}", with_.get("private-key", "")
            )

    def test_worker_mint_maps_every_advertised_slot(self):
        # Actions cannot index secrets dynamically — each N needs an explicit
        # clause or that slot silently routes to the wrong app.
        _, mint = self.worker_mint()
        with_ = mint.get("with") or {}
        for n in self.advertised_slots():
            self.assertIn(f"secrets.BUREAU_APP_ID_{n}", with_.get("app-id", ""))
            self.assertIn(
                f"secrets.BUREAU_APP_PRIVATE_KEY_{n}",
                with_.get("private-key", ""),
            )
        self.assertIn("steps.pool.outputs.n", with_.get("app-id", ""))
        self.assertIn("steps.pool.outputs.n", with_.get("private-key", ""))

    def test_worker_mint_falls_back_to_the_original_app(self):
        # Graceful degradation: a repo with no pool secrets behaves exactly
        # as it does today.
        _, mint = self.worker_mint()
        with_ = mint.get("with") or {}
        self.assertRegex(
            with_.get("app-id", ""), r"\|\|\s*secrets\.BUREAU_APP_ID\s*}}\s*$"
        )
        self.assertRegex(
            with_.get("private-key", ""),
            r"\|\|\s*secrets\.BUREAU_APP_PRIVATE_KEY\s*}}\s*$",
        )

    def test_pool_secrets_declared_optional_on_workflow_call(self):
        # A stub that does not pass the new secrets must stay valid.
        declared = workflow_call_secrets(self.WF)
        for n in POOL_SLOTS:
            for name in (f"BUREAU_APP_ID_{n}", f"BUREAU_APP_PRIVATE_KEY_{n}"):
                self.assertIn(name, declared, f"{name} must be declared")
                self.assertFalse(
                    (declared[name] or {}).get("required", False),
                    f"{name} must be optional (graceful degradation)",
                )

    def test_both_verifier_runs_use_the_selected_worker_token(self):
        # THE regression pin. claude-code-action's preflight authenticates
        # with github_token; on the boot token that is installation
        # 123249480, the bucket that 403'd four times on PR #2045. Both the
        # first attempt and the retry must draw from the SELECTED app.
        agent_steps = [
            s for s in steps(self.WF, self.JOB)
            if "claude-code-action" in (s.get("uses") or "")
        ]
        self.assertEqual(
            len(agent_steps), 2,
            "verify.yml should have exactly two claude-code-action steps "
            f"(attempt + retry); found {[s.get('id') for s in agent_steps]}",
        )
        for s, token in zip(agent_steps, WORKER_TOKENS):
            self.assertEqual(
                (s.get("with") or {}).get("github_token"),
                token,
                f"verify.yml step {s.get('id')!r} still mints its agent token "
                "from the single primary bucket (installation 123249480)",
            )

    def test_job_env_mirrors_pool_ids_for_the_probe_guards(self):
        # The secrets context is unreadable in a step-level `if:`, so the
        # probe presence checks read job-env mirrors (app ids only).
        env = load(self.WF)["jobs"][self.JOB].get("env") or {}
        for n in POOL_SLOTS:
            self.assertIn(f"BUREAU_APP_ID_{n}", env)
            self.assertNotIn(
                f"BUREAU_APP_PRIVATE_KEY_{n}", env,
                "private keys must never be mirrored into job env",
            )


IN_SCOPE = "steps.scope.outputs.in_scope == 'true'"
READ_POOL_NAME = "Select read-pool app (changed-files read)"
READER_NAME = "Mint read token (selected read-pool app)"


def _expression(text):
    """The body of a `${{ … }}` input, whitespace folded, for the evaluator."""
    body = re.sub(r"\s+", " ", str(text)).strip()
    if body.startswith("${{") and body.endswith("}}"):
        body = body[3:-2]
    return body.strip()


class VerifyReadsTheChangedFilesOnTheReadPoolTest(unittest.TestCase):
    """DRE-9545: Verify's changed-files read went out on the main bot's token
    and failed with it — `could not read PR #…'s changed files after 3 tries:
    HTTP 403: API rate limit exceeded for installation ID 123249480` on
    agent-bureau #4784 and #4789 (runs 46719938428 and 46728798164,
    2026-12-01) — while the spares read 5,334 / 5,494 / 4,466. The read now
    goes out on a read-pool token chosen the way the sweep's and the critic's
    are (`BUREAU_POOL_READ_ONLY`, DRE-4576), and the worker pick is left as
    it was."""

    WF, JOB = "verify.yml", "verify"

    def by_id(self, step_id):
        return step_index(
            self.WF, self.JOB, lambda s: s.get("id") == step_id, f"id: {step_id}"
        )

    def test_the_read_selection_is_flagged_and_runs_in_every_live_run(self):
        i, sel = self.by_id("read_pool")
        self.assertEqual(sel.get("name"), READ_POOL_NAME)
        self.assertEqual(sel.get("if"), "!inputs.shadow")
        self.assertNotIn("in_scope", str(sel.get("if")))
        self.assertIn("dispatch_pool.py select", sel.get("run") or "")
        env = sel.get("env") or {}
        self.assertEqual(env.get("BUREAU_POOL_READ_ONLY"), "1")
        # The same slot, token and key inputs as the worker's selection.
        _, pool = self.by_id("pool")
        self.assertEqual(
            {k: v for k, v in env.items() if k != "BUREAU_POOL_READ_ONLY"},
            pool.get("env") or {},
        )

    def test_the_read_selection_runs_after_the_pipeline_checkout_and_before_reader(self):
        co_i, _ = step_index(
            self.WF, self.JOB,
            lambda s: (s.get("with") or {}).get("path") == ".bureau-pipeline",
            "bureau-pipeline checkout",
        )
        sel_i, _ = self.by_id("read_pool")
        reader_i, _ = self.by_id("reader")
        self.assertLess(co_i, sel_i)
        self.assertLess(sel_i, reader_i)

    def test_every_probe_runs_before_the_read_selection_whatever_the_scope(self):
        sel_i, _ = self.by_id("read_pool")
        for n in POOL_SLOTS:
            with self.subTest(slot=n):
                i, probe = self.by_id(f"probe_{n}")
                self.assertLess(i, sel_i)
                self.assertEqual(probe.get("if"), f"env.BUREAU_APP_ID_{n} != ''")
                self.assertTrue(probe.get("continue-on-error"))

    def test_the_read_mint_runs_before_the_scope_read_and_never_fails_the_run(self):
        reader_i, mint = self.by_id("reader")
        scope_i, _ = self.by_id("scope")
        self.assertLess(reader_i, scope_i)
        self.assertEqual(mint.get("name"), READER_NAME)
        self.assertIn("create-github-app-token", mint.get("uses") or "")
        self.assertEqual(mint.get("if"), "!inputs.shadow")
        self.assertNotIn("in_scope", str(mint.get("if")))
        self.assertIs(mint.get("continue-on-error"), True)

    def test_the_read_mint_maps_every_slot_from_the_read_pick_and_ends_on_the_original(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
        import fix_concurrency as fc

        _, mint = self.by_id("reader")
        with_ = mint.get("with") or {}
        secrets = {"BUREAU_APP_ID": "id-1", "BUREAU_APP_PRIVATE_KEY": "pk-1"}
        for n in POOL_SLOTS:
            secrets[f"BUREAU_APP_ID_{n}"] = f"id-{n}"
            secrets[f"BUREAU_APP_PRIVATE_KEY_{n}"] = f"pk-{n}"
        for field, prefix, last in (("app-id", "id", "BUREAU_APP_ID"),
                                    ("private-key", "pk", "BUREAU_APP_PRIVATE_KEY")):
            text = with_.get(field, "")
            self.assertNotIn("steps.pool.outputs.n", text, field)
            self.assertRegex(text, r"\|\|\s*secrets\." + last + r"\s*}}\s*$", field)
            for n in POOL_SLOTS:
                self.assertIn(f"steps.read_pool.outputs.n == '{n}'", text, field)
            for picked, expected in [(str(n), f"{prefix}-{n}") for n in POOL_SLOTS] + [
                ("1", f"{prefix}-1"), ("", f"{prefix}-1"),
            ]:
                ctx = {"steps": {"read_pool": {"outputs": {"n": picked}}},
                       "secrets": secrets}
                with self.subTest(field=field, n=picked):
                    self.assertEqual(fc.evaluate(_expression(text), ctx), expected)

    def test_the_worker_pick_stays_gated_on_scope_and_unflagged(self):
        sel_i, pool = self.by_id("pool")
        scope_i, _ = self.by_id("scope")
        worker_i, worker = self.by_id("worker")
        self.assertLess(scope_i, sel_i)
        self.assertLess(sel_i, worker_i)
        self.assertEqual(pool.get("if"), IN_SCOPE)
        self.assertEqual(worker.get("if"), IN_SCOPE)
        self.assertNotIn("BUREAU_POOL_READ_ONLY", pool.get("env") or {})
        agents = [s for s in steps(self.WF, self.JOB) if "claude-code-action" in (s.get("uses") or "")]
        self.assertEqual([(s.get("with") or {}).get("github_token") for s in agents], WORKER_TOKENS)
        # The retry's login comes from the same pick, for the same App (DRE-13828).
        self.assertEqual(self.by_id("worker_retry")[1]["with"], worker["with"])

    def test_the_comments_say_what_every_run_now_spends(self):
        with open(os.path.join(WORKFLOWS_DIR, self.WF)) as f:
            raw = f.read()
        boot = raw.split("      - name: Mint bot token", 1)[0].rsplit("\n\n", 1)[-1]
        self.assertNotIn("scope gate", boot)
        self.assertNotIn("must not spend", raw)
        self.assertNotIn("pool it will never use", raw)
        # ...and the block above the first probe says what it does spend.
        above = raw.split("      - name: Mint pool probe token (2)", 1)[0]
        block = above.rsplit("\n\n", 1)[-1]
        flat = re.sub(r"\s*\n\s*#\s*", " ", block)
        self.assertIn("PROBE_SAMPLES", flat)
        self.assertIn("every live run, in scope or not", flat)

    def test_the_pool_scripts_docstring_names_verifys_read_pick(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "scripts",
                               "dispatch_pool.py")) as f:
            doc = f.read().split('"""', 2)[1]
        flat = re.sub(r"\s+", " ", doc)
        self.assertNotIn(
            "``verify.yml`` and ``red-main-repair.yml`` have no separate reading step",
            flat,
        )
        self.assertIn("Select read-pool app (changed-files read)", flat)


class RetryBacksOffTest(unittest.TestCase):
    """A retry fired 1.7s after a deterministic failure is not a retry.

    Both gates run their agent, gate the result, and re-run on a crash. The
    re-run must be separated from the failed attempt by a real backoff, or a
    rate-limited / still-degraded upstream simply fails twice.
    """

    def assert_backoff_between(self, filename, job, gate_id, retry_id):
        gate_i, _ = step_index(
            filename, job, lambda s: s.get("id") == gate_id, f"id: {gate_id}"
        )
        retry_i, retry = step_index(
            filename, job, lambda s: s.get("id") == retry_id, f"id: {retry_id}"
        )
        backoffs = [
            (i, s, sleep_seconds(s))
            for i, s in enumerate(steps(filename, job))
            if gate_i < i < retry_i and sleep_seconds(s) is not None
        ]
        self.assertTrue(
            backoffs,
            f"{filename}: no backoff step between {gate_id!r} and "
            f"{retry_id!r} — the retry re-runs immediately against a failure "
            "that has not had time to clear",
        )
        i, step, seconds = backoffs[0]
        self.assertGreaterEqual(
            seconds, MIN_BACKOFF_SECONDS,
            f"{filename}: backoff before {retry_id!r} is {seconds}s, "
            f"below the {MIN_BACKOFF_SECONDS}s floor",
        )
        # It must be gated exactly like the retry it guards, or it sleeps on
        # every healthy run and burns the job's timeout budget for nothing.
        self.assertEqual(
            str(step.get("if")), str(retry.get("if")),
            f"{filename}: the backoff before {retry_id!r} must carry the "
            "same `if` as the retry — otherwise every successful run sleeps",
        )

    def test_verify_backs_off_before_the_verifier_retry(self):
        self.assert_backoff_between(
            "verify.yml", "verify", "gate1", "verifier_retry"
        )

    def test_qa_review_backs_off_before_the_critic_retry(self):
        self.assert_backoff_between(
            "qa-review.yml", "review", "gate1", "critic_retry"
        )


class VerifyRetryChangesTheTurnBudgetTest(unittest.TestCase):
    """The turn-budget half of 'a retry must change something'.

    verify.yml ran both attempts at `--max-turns 60`. A verifier that dies of
    error_max_turns has proved the ceiling is too low for that card, and
    re-running it against the same ceiling on the same diff dies in the same
    place — the failure that burned $4.05 on portico #273 for the critic,
    whose sampled turn counts that hour were 12, 18, 19, 31, 41 (survived
    with zero margin), 41 (died), 41 (died). One survivor was luck.

    --max-turns is a CEILING, not a target: a run that finishes in 18 turns
    costs exactly what it costs today. Raising it only moves the bill for
    runs that currently die having produced nothing at all.
    """

    WF, JOB = "verify.yml", "verify"

    def budgets(self):
        """[(step id, max-turns)] for both agent steps, in step order."""
        out = []
        for s in steps(self.WF, self.JOB):
            if "claude-code-action" not in (s.get("uses") or ""):
                continue
            found = _MAX_TURNS_RE.findall((s.get("with") or {}).get("claude_args", ""))
            self.assertEqual(
                len(found), 1,
                f"{self.WF}: step {s.get('id')!r} must set --max-turns once",
            )
            out.append((s.get("id"), int(found[0])))
        self.assertEqual(len(out), 2, f"{self.WF}: expected attempt + retry")
        return out

    def test_the_retry_budget_is_strictly_higher_than_the_first_attempt(self):
        (first_id, first), (retry_id, retry) = self.budgets()
        self.assertGreater(
            retry, first,
            f"{self.WF}: {retry_id} retries at --max-turns {retry} while "
            f"{first_id} already failed at {first}. Against error_max_turns "
            "an identical budget cannot succeed — the retry re-runs the same "
            "review, on the same diff, into the same ceiling.",
        )

    def test_neither_budget_drops_below_the_floor(self):
        for step_id, budget in self.budgets():
            self.assertGreaterEqual(
                budget, TURN_BUDGET_FLOOR,
                f"{self.WF}: {step_id} budget {budget} is below the agreed "
                f"floor of {TURN_BUDGET_FLOOR}",
            )

    def test_the_job_clock_can_actually_reach_the_larger_budget(self):
        # Raising the budget without raising the clock just trades an
        # error_max_turns crash for a job timeout — and a timeout is worse:
        # it cancels the neutral-status post, so the PR strands with no
        # verdict and no explanation instead of a loud, medic-visible one.
        timeout = load(self.WF)["jobs"][self.JOB].get("timeout-minutes")
        self.assertIsNotNone(timeout, f"{self.WF}: job must cap its runtime")
        self.assertGreaterEqual(
            timeout, MIN_JOB_TIMEOUT_MINUTES,
            f"{self.WF}: timeout-minutes={timeout} cannot fit an attempt, a "
            "backoff and a strictly larger retry",
        )


class QaReviewKeepsItsOwnQuotaBucketTest(unittest.TestCase):
    """DRE-1921, re-pinned — and widened by DRE-4282. qa-review.yml mints its
    boot token from the qa-bot App, whose installation has its OWN 5,000
    req/hr bucket. That is why every QA Review run on agent-bureau PR #2045
    succeeded while Verify died on installation 123249480.

    Until DRE-4282 this class also pinned that qa-review must NOT join the
    pool: the fear was that pooling would move the critic OFF a healthy
    dedicated bucket and ONTO the contended one. The pool does the opposite
    when the qa bucket is its slot 1: the selector reads every bucket's
    headroom and takes the largest, so the critic leaves its own bucket only
    for one with MORE room, and with no pool secrets it renders exactly the
    single-App shape this class always pinned. On 2026-09-18 at 15:29 PT the
    spares had 2, 5 and 4 requests spent against slot 1's 974 — capacity that
    every heavy reader now draws on (tests/test_readers_on_the_pool.py).
    """

    def test_critic_token_is_minted_from_the_qa_app(self):
        _, app = step_index(
            "qa-review.yml", "review",
            lambda s: s.get("id") == "app", "id: app",
        )
        self.assertIn(
            "BUREAU_QA_APP_ID", (app.get("with") or {}).get("app-id", ""),
            "qa-review's boot token must stay on the qa-bot App's separate "
            "quota bucket (DRE-1921) — it is the pool's slot 1 here",
        )

    def test_both_critic_runs_use_the_pool_selected_reader_token(self):
        agent_steps = [
            s for s in steps("qa-review.yml", "review")
            if "claude-code-action" in (s.get("uses") or "")
        ]
        self.assertEqual(len(agent_steps), 2)
        for s in agent_steps:
            self.assertEqual(
                (s.get("with") or {}).get("github_token"),
                "${{ steps.reader.outputs.token }}",
                "the critic's reads ride the slot with the most headroom "
                "(DRE-4282); the qa bucket is that slot's fallback",
            )

    def test_qa_reviews_pool_falls_back_to_the_qa_app(self):
        # The pool secrets are declared OPTIONAL and the reader mint's chain
        # ends at the qa-bot pair — a repo without the pairs is DRE-1921
        # exactly as it was.
        declared = workflow_call_secrets("qa-review.yml")
        for n in POOL_SLOTS:
            self.assertIn(f"BUREAU_APP_ID_{n}", declared)
            self.assertFalse((declared[f"BUREAU_APP_ID_{n}"] or {}).get("required", False))
        _, reader = step_index(
            "qa-review.yml", "review",
            lambda s: s.get("id") == "reader", "id: reader",
        )
        self.assertRegex(
            (reader.get("with") or {}).get("app-id", ""),
            r"\|\|\s*secrets\.BUREAU_QA_APP_ID\s*}}\s*$",
        )


if __name__ == "__main__":
    unittest.main()
