"""The heavy GitHub READERS mint through the dispatch pool (DRE-4282).

On 2026-09-18 at 15:14 PT the three spare worker Apps' secrets
(`BUREAU_APP_ID_2/3/4`, `BUREAU_APP_PRIVATE_KEY_2/3/4`) went org-level, so the
pool `scripts/dispatch_pool.py` selects from (DRE-2013) is live in every repo.
Measured fifteen minutes later: bot-1 (App 3350400) had spent 974 of its 5,000
requests twelve minutes into its hour; bots 2, 3 and 4 had spent 2, 5 and 4.
Four buckets existed and the heavy readers — the critic's context assembly and
PR reads, the reconcile sweep, agent-fix's repeated comment fetches, the
harness driver (DRE-4132's measurement) — all drew on one, because only
`agent-task.yml`, `verify.yml` and `red-main-repair.yml` consulted the pool.

What this suite pins, workflow by workflow:

  * the pool probe mints (`probe_2/3/4`, gated on the slot being configured,
    `continue-on-error`) run BEFORE the selector, the selector runs
    `dispatch_pool.py select` after the pipeline checkout and before the reader
    mint, and the reader mint (`id: reader`) maps every advertised slot to its
    secret pair and falls through to the workflow's OWN original pair — for
    qa-review that is the qa-bot App, its slot 1 (DRE-1921's bucket stays the
    fallback, the pool is capacity on top of it);
  * the heavy read steps consume `steps.reader.outputs.token`;
  * the identity-sensitive steps do NOT: the PR-authoring checkout and push,
    the worker-attributed comments the fix loop counts by login, the verdict
    comment merge-gate attributes to the qa-bot — each keeps the token it used
    before this card. `verify.yml`'s shape (DRE-2429) is the reference; none of
    it is invented here;
  * with no pool secrets the rendered mint inputs are the original pair, byte
    for byte — DRE-2013's graceful degradation, evaluated over the actual
    `${{ }}` chains rather than asserted from their shape;
  * medic.yml and linear-sync.yml join for their READS alone (DRE-11450). On
    2026-12-18 the worker login spent its whole hour (5,950 of 5,950) while
    the three spare logins carried a quarter of its load; Medic's `diagnose`
    and Linear Sync's `conflict-sweep` were two of its steadiest spenders.
    Medic's three pull-request readers (DRE-8004) — `Read the diagnosis
    verdict`, `Hold the card on an inherited red main` and `Write the medic's
    receipt` — read on the pick, because none of them writes to GitHub (their
    writes go to Linear). Every other Medic step, and the diagnosis agent's
    `github_token`, stays on `github.token`: the App has no `actions:read`
    (DRE-1346). The diagnosis agent never sees a pool secret or a pick output,
    so Medic's probe gate is STEP-scoped (`pool_slots`), never reconcile.yml's
    job-env mirror, which every step of the job — the agent's too — inherits.
    The conflict sweep reads on the pick as GH_READ_TOKEN; its comments stay
    on GH_TOKEN (the worker) and its dispatches on `github.token`.
    `PoolNeverReachesAWriteOrTheDiagnosisAgentTest` pins all of it, with a
    positive control for each refusal. Merge Gate is NOT a consumer and spends
    nothing of the worker's: it mints only the review bot, which is also the
    login that merges.

These read the LIVE workflow YAML (the test_dispatch_pool_wiring.py pattern —
no copied fixtures) and must FAIL on the tree before the wiring lands.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "scripts"))

import dispatch_pool  # noqa: E402

MINT = "actions/create-github-app-token"
MODEL = "anthropics/claude-code-action"
POOL_SLOTS = [2, 3, 4]
READER = "${{ steps.reader.outputs.token }}"
#: A soft reader mint's readers take this `GH_TOKEN`: the read pool's token, or,
#: when that mint failed (soft in medic's `diagnose`, DRE-11450 review), the worker's —
#: exactly what those steps read on before this card.
READER_OR_APP = "${{ steps.reader.outputs.token || steps.app.outputs.token }}"
APP = "${{ steps.app.outputs.token }}"
#: agent-fix's Report: the boot App again, minted fresh after the model step
#: (DRE-4320), falling back to the boot token itself.
REPORT_REMINT = "${{ steps.reporttoken.outputs.token || steps.app.outputs.token }}"

#: Every workflow that joins the pool with this card, and the contract each one
#: signs: which job, which secret pair is its slot 1 (the boot mint's App, the
#: identity the reader mint falls back to), which step's token is slot 1's
#: probe, which steps are the heavy readers (token field -> must be the
#: reader), and which steps keep their original token because WHO acts there
#: is checked by something downstream.
CONSUMERS = {
    "qa-review.yml": {
        "job": "review",
        # Slot 1 is the qa-bot App: DRE-1921 gave the critic its own bucket and
        # that bucket stays the fallback. The pool adds three more.
        "original": ("BUREAU_QA_APP_ID", "BUREAU_QA_APP_PRIVATE_KEY"),
        "boot": APP,
        "pipeline_checkout": True,
        "readers": {
            "Resolve PR": ("env", "GH_TOKEN"),
            "Size the diff and pick the review strategy": ("env", "GH_TOKEN"),
            "Plan visual QA": ("env", "GH_TOKEN"),
            "Build repair-PR review context": ("env", "GH_TOKEN"),
            "Does this PR change the act registry?": ("env", "GH_TOKEN"),
            "Build card review context": ("env", "GH_TOKEN"),
            "Critic review": ("with", "github_token"),
            "Critic review (retry)": ("with", "github_token"),
        },
        "stays": {
            # Runs before selection and decides whether to review at all.
            "Decide review": ("env", "GH_TOKEN", APP),
            # The verdict comment is ATTRIBUTED to the qa-bot: merge_gate.py
            # accepts a verdict only from that login (DRE-1987).
            "Post verdict or neutral status": ("env", "GH_TOKEN", APP),
        },
    },
    "reconcile.yml": {
        "job": "sweep",
        "original": ("BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"),
        "boot": APP,
        "pipeline_checkout": True,
        # The sweep is one step. Its reads go through reconcile.gh_read under
        # GH_READ_TOKEN; its writes — the receipts `_worker_receipt_count`
        # counts against the worker login, the merge-sweep commits — stay on
        # GH_TOKEN, the original App.
        "readers": {"Sweep": ("env", "GH_READ_TOKEN")},
        "stays": {"Sweep": ("env", "GH_TOKEN", APP)},
    },
    "agent-fix.yml": {
        "job": "fix",
        "original": ("BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"),
        "boot": APP,
        "pipeline_checkout": True,
        "readers": {
            "Decide a comment-triggered start": ("env", "GH_TOKEN"),
            "Resolve PR, mode, and attempt budget": ("env", "GH_TOKEN"),
            "Escalate checks the loop structurally cannot fix": ("env", "GH_TOKEN"),
            "Label failures inherited from the merge base": ("env", "GH_TOKEN"),
            "Fetch critic verdict (qa-bot authored only)": ("env", "GH_TOKEN"),
            "Fetch fix-loop thread (blockers + operator decisions)": ("env", "GH_TOKEN"),
        },
        "stays": {
            # The checkout step's DECLARED token input, unchanged. Which
            # credential is live in git when the fix agent pushes is
            # claude-code-action's runtime behaviour and is not pinned here or
            # anywhere — see tests/test_agent_fix_token_remint.py.
            "Checkout PR branch": ("with", "token", APP),
            # Worker-attributed comments: fix_budget.py counts attempt markers
            # by WORKER_LOGIN, so the author must be the App that login names.
            "Announce fix attempt": ("env", "GH_TOKEN", APP),
            "Receipt the operator-decision restart": ("env", "GH_TOKEN", APP),
            # `Fix` was here and is not any more (DRE-4412). Nothing
            # downstream reads whose token it is: the markers fix_budget.py
            # counts by login are written by `Announce fix attempt` above, and
            # the identity the fix commit is PUSHED under was never pinned by
            # this entry — that is runtime behaviour, it may now be any pool
            # member, and it is an accepted consequence (operator decision,
            # 2026-09-20; tests/test_agent_fix_token_remint.py spells it out).
            # This input is only the bucket the agent's own GitHub
            # calls are charged to, and on 2026-09-20 it was bot 1's spent
            # hour that killed two portico fix runs before any model turn.
            # It now reads the pool's own worker mint, pinned — with
            # agent-task.yml's and qa-review.yml's model steps, under one rule
            # — by tests/test_fix_worker_on_the_pool.py.
            # Same App, freshly minted (DRE-4320): the model step above it is
            # the one step here whose duration is not bounded in seconds, and
            # a token older than an hour is dead. The re-mint takes the boot
            # App's own pair — never the pool slot — so the login
            # fix_budget.py counts by is unchanged, and it falls back to the
            # boot token when the mint produced none. Its inputs are pinned
            # against `Mint bot token`'s in tests/test_agent_fix_token_remint.py.
            "Report": ("env", "GH_TOKEN", REPORT_REMINT),
        },
    },
    "plan.yml": {
        "job": "plan",
        "original": ("BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"),
        "boot": APP,
        "pipeline_checkout": True,
        # The one model step that reads a token minted before selection; every
        # other model step re-mints (DRE-3940), and those re-mints are pinned to
        # the reader's own pool map below.
        "readers": {"Pre-approval critic — the one-off exit": ("with", "github_token")},
        "stays": {},
    },
    "harness.yml": {
        "job": "harness",
        "original": ("BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"),
        # Slot 1's probe is the sandbox-scoped worker token the job already
        # mints; the probe calls the sandbox too (BUREAU_POOL_PROBE_REPO,
        # DRE-4290, pinned in test_dispatch_pool_real_meter.py).
        "boot": "${{ steps.worker.outputs.token }}",
        "pipeline_checkout": False,
        "readers": {"Run harness scenarios": ("env", "HARNESS_READER_TOKEN")},
        "stays": {
            # WHICH identity performs an action is the thing under test
            # (scripts/harness/github_api.py): the worker authors, the qa-bot
            # merges. Reads are not an action anyone attributes.
            "Run harness scenarios": ("env", "HARNESS_WORKER_TOKEN",
                                      "${{ steps.worker.outputs.token }}"),
        },
    },
    "medic.yml": {
        "job": "diagnose",
        "original": ("BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"),
        "boot": APP,
        "pipeline_checkout": True,
        # The probe gate is step-scoped (`pool_slots`), never a job-env mirror:
        # every step inherits job `env:`, the diagnosis agent's included
        # (DRE-11450, module doc).
        "gate": "step",
        # The one SOFT reader mint (DRE-11450 review): `diagnose` diagnoses
        # every other failed run and nothing re-runs a red medic, so a mint
        # that fails leaves the readers on the worker's token
        # (`|| steps.app.outputs.token`) — what they read on before — rather
        # than losing the diagnosis. Every other consumer goes red at the mint.
        "soft_reader": True,
        # The DRE-8004 pull-request readers. Each one's GitHub calls are reads
        # (`card_pr.py find`, `gh pr list`, `gh api` GETs of a pull request, a
        # compare and check runs); their writes go to Linear.
        "readers": {
            "Read the diagnosis verdict": ("env", "GH_TOKEN"),
            "Hold the card on an inherited red main": ("env", "GH_TOKEN"),
            "Write the medic's receipt": ("env", "GH_TOKEN"),
        },
        "stays": {
            # The App has no `actions:read` (DRE-1346): the diagnosis reads
            # the failed run's logs on the workflow's own token.
            "Diagnosis agent": ("with", "github_token", "${{ github.token }}"),
            # A write — the rerun — on the workflow's own token, as before.
            "Resume the failed run once": ("env", "GH_TOKEN", "${{ github.token }}"),
        },
    },
    "linear-sync.yml": {
        "job": "conflict-sweep",
        "original": ("BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"),
        "boot": APP,
        "pipeline_checkout": True,
        # `reconcile.py --conflicts-only`: the listing reads in
        # `unstick_conflicts` (`_gh_as_reader`) go out under GH_READ_TOKEN.
        "readers": {"Dispatch fix agents for newly conflicted PRs": ("env", "GH_READ_TOKEN")},
        # The sweep's comments and its `conflict-sweep-crashed` notice keep
        # the worker's login (`reconcile.is_worker_bot_comment`).
        "stays": {"Dispatch fix agents for newly conflicted PRs": ("env", "GH_TOKEN", APP)},
    },
}

#: The diagnosis agent's step in medic.yml, and the ids of the pick's steps.
MEDIC_JOB = "diagnose"
PICK_STEP_IDS = ("pool_slots", "probe_2", "probe_3", "probe_4", "pool", "reader")
#: A reference to any pick output, or any spare login's secret, by name.
PICK_OUTPUT_RE = re.compile(r"steps\.(?:pool_slots|probe_\d+|pool|reader)\.")
POOL_SECRET_RE = re.compile(r"BUREAU_APP_(?:ID|PRIVATE_KEY)_\d+")


def job_gated(spec: dict) -> bool:
    return spec.get("gate", "job") == "job"


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def steps(name: str) -> list[dict]:
    return load(name)["jobs"][CONSUMERS[name]["job"]]["steps"]


def action(step: dict) -> str:
    return str(step.get("uses") or "").split("@")[0]


def index(name: str, pred, label: str) -> tuple[int, dict]:
    for i, step in enumerate(steps(name)):
        if pred(step):
            return i, step
    raise AssertionError(f"{name} has no step: {label}")


def named(name: str, step_name: str) -> tuple[int, dict]:
    return index(name, lambda s: s.get("name") == step_name, repr(step_name))


def by_id(name: str, step_id: str) -> tuple[int, dict]:
    return index(name, lambda s: s.get("id") == step_id, f"id: {step_id}")


def selector(name: str) -> tuple[int, dict]:
    return index(
        name,
        lambda s: "dispatch_pool.py select" in (s.get("run") or ""),
        "selector (dispatch_pool.py select)",
    )


def reader_mint(name: str) -> tuple[int, dict]:
    i, step = by_id(name, "reader")
    assert action(step) == MINT, f"{name}: id: reader is not a {MINT} step"
    return i, step


def token_of(step: dict, where: str, key: str) -> str:
    block = step.get(where) or {}
    return str(block.get(key, ""))


# --------------------------------------------------------------------------- #
# The `${{ a == 'N' && x || b == 'M' && y || z }}` chain, evaluated             #
# --------------------------------------------------------------------------- #

_CLAUSE = re.compile(r"steps\.pool\.outputs\.n\s*==\s*'([^']*)'\s*&&\s*(\S+)")


def render_chain(expression: str, n: str) -> str:
    """What GitHub hands the mint for input `expression` when the selector
    wrote `n` — or when it never ran (`n == ''`, a skipped step's output).

    The chain is `cond && value || cond && value || fallback`: `&&` binds
    tighter than `||`, a false `cond` makes its clause '' (falsy), and the
    first truthy clause wins. That is the whole of the grammar these mints
    use, and it is evaluated here rather than pattern-matched so the test
    says what the RENDERED input is.
    """
    body = expression.strip()
    assert body.startswith("${{") and body.endswith("}}"), expression
    inner = body[3:-2].strip()
    clauses = [c.strip() for c in inner.split("||")]
    for clause in clauses[:-1]:
        m = _CLAUSE.fullmatch(clause)
        assert m, f"unrecognised clause {clause!r} in {expression!r}"
        if m.group(1) == n:
            return m.group(2)
    return clauses[-1]


class PoolProbesAndSelectorTest(unittest.TestCase):
    """verify.yml's shape, in every consumer."""

    def test_every_consumer_has_a_guarded_probe_per_slot_before_the_selector(self):
        for name, spec in CONSUMERS.items():
            with self.subTest(workflow=name):
                sel_i, _ = selector(name)
                for n in POOL_SLOTS:
                    i, probe = by_id(name, f"probe_{n}")
                    self.assertLess(i, sel_i, f"probe_{n} must precede the selector")
                    self.assertEqual(action(probe), MINT)
                    # Absent secrets SKIP the probe (pool shrinks), a broken
                    # pool app never fails the run.
                    if job_gated(spec):
                        self.assertIn(f"BUREAU_APP_ID_{n}", str(probe.get("if")))
                    else:
                        # The step-scoped gate (medic): the probe reads only
                        # the true/false that `pool_slots` wrote, after it.
                        gate_i, _ = by_id(name, "pool_slots")
                        self.assertLess(gate_i, i, f"pool_slots must precede probe_{n}")
                        self.assertEqual(
                            str(probe.get("if")).strip(),
                            f"steps.pool_slots.outputs.slot_{n} == 'true'",
                        )
                    self.assertTrue(probe.get("continue-on-error"), f"probe_{n}")
                    with_ = probe.get("with") or {}
                    self.assertIn(f"secrets.BUREAU_APP_ID_{n}", with_.get("app-id", ""))
                    self.assertIn(
                        f"secrets.BUREAU_APP_PRIVATE_KEY_{n}",
                        with_.get("private-key", ""),
                    )

    def test_the_probe_gate_reads_a_job_env_mirror_of_the_app_id(self):
        # The secrets context is unreadable in a step-level `if:`, so the gate
        # reads a job-env mirror — app ids only, never a key (verify.yml).
        for name, spec in CONSUMERS.items():
            if not job_gated(spec):
                continue
            with self.subTest(workflow=name):
                env = load(name)["jobs"][spec["job"]].get("env") or {}
                for n in POOL_SLOTS:
                    self.assertEqual(
                        env.get(f"BUREAU_APP_ID_{n}"),
                        f"${{{{ secrets.BUREAU_APP_ID_{n} }}}}",
                    )
                    self.assertNotIn(f"BUREAU_APP_PRIVATE_KEY_{n}", env)

    def test_the_step_gated_consumer_mirrors_the_ids_in_one_step_and_not_the_job(self):
        # Medic's diagnosis agent inherits job `env:`, so the mirror lives in
        # the `pool_slots` step alone — the three ids from `secrets.`, no key
        # — and that step writes only `slot_<n>=true|false` to its outputs.
        step_gated = [name for name, spec in CONSUMERS.items() if not job_gated(spec)]
        self.assertEqual(step_gated, ["medic.yml"])
        for name in step_gated:
            with self.subTest(workflow=name):
                job_env = load(name)["jobs"][CONSUMERS[name]["job"]].get("env") or {}
                self.assertEqual(
                    [k for k in job_env if POOL_SECRET_RE.fullmatch(str(k))], [])
                self.assertIsNone(POOL_SECRET_RE.search(yaml.safe_dump(job_env)))
                _, gate = by_id(name, "pool_slots")
                self.assertEqual(gate.get("name"), "Which pool slots are configured")
                self.assertEqual(
                    gate.get("env"),
                    {f"BUREAU_APP_ID_{n}": f"${{{{ secrets.BUREAU_APP_ID_{n} }}}}"
                     for n in POOL_SLOTS},
                )
                run = gate.get("run") or ""
                self.assertIn("GITHUB_OUTPUT", run)
                self.assertNotIn("GITHUB_ENV", run)
                self.assertNotIn("${{", run)
                self.assertIsNone(gate.get("with"))

    def test_the_step_gate_writes_only_true_or_false_per_slot(self):
        # The gate's own script, run: each slot is `true` when its id is set
        # and `false` when it is empty, and nothing else reaches the output.
        import subprocess
        import tempfile
        _, gate = by_id("medic.yml", "pool_slots")
        for ids, expected in (
            (("4266537", "", "4266539"), ["slot_2=true", "slot_3=false", "slot_4=true"]),
            (("", "", ""), ["slot_2=false", "slot_3=false", "slot_4=false"]),
        ):
            with self.subTest(ids=ids), tempfile.TemporaryDirectory() as raw:
                out = Path(raw) / "output"
                out.touch()
                env = {k: v for k, v in os.environ.items()
                       if not POOL_SECRET_RE.fullmatch(k)}
                env.update({f"BUREAU_APP_ID_{n}": v for n, v in zip(POOL_SLOTS, ids)})
                env["GITHUB_OUTPUT"] = str(out)
                proc = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", gate["run"]],
                                      env=env, capture_output=True, text=True, check=False)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(out.read_text(encoding="utf-8").split(), expected)
                for value in ids:
                    if value:
                        self.assertNotIn(value, proc.stdout + proc.stderr)

    def test_selector_runs_after_the_pipeline_checkout_and_before_the_reader(self):
        for name, spec in CONSUMERS.items():
            with self.subTest(workflow=name):
                sel_i, _ = selector(name)
                reader_i, _ = reader_mint(name)
                self.assertLess(sel_i, reader_i)
                if spec["pipeline_checkout"]:
                    co_i, _ = index(
                        name,
                        lambda s: (s.get("with") or {}).get("path") == ".bureau-pipeline",
                        "bureau-pipeline checkout",
                    )
                    self.assertGreater(sel_i, co_i)

    def test_selector_sees_slot_one_as_the_workflows_own_identity(self):
        for name, spec in CONSUMERS.items():
            with self.subTest(workflow=name):
                _, sel = selector(name)
                env = sel.get("env") or {}
                original_id, _ = spec["original"]
                self.assertEqual(env.get("BUREAU_APP_ID"), f"${{{{ secrets.{original_id} }}}}")
                self.assertEqual(env.get("BUREAU_POOL_TOKEN"), spec["boot"])
                self.assertTrue(env.get("BUREAU_POOL_KEY"), "deterministic fallback key")
                for n in POOL_SLOTS:
                    self.assertEqual(
                        env.get(f"BUREAU_APP_ID_{n}"), f"${{{{ secrets.BUREAU_APP_ID_{n} }}}}"
                    )
                    self.assertEqual(
                        env.get(f"BUREAU_POOL_TOKEN_{n}"),
                        f"${{{{ steps.probe_{n}.outputs.token }}}}",
                    )

    def test_selector_never_fails_the_run_on_its_own(self):
        # dispatch_pool.py exits 0 on any error; the step must not wrap it in
        # anything that could turn a selector hiccup into a red job.
        for name in CONSUMERS:
            with self.subTest(workflow=name):
                _, sel = selector(name)
                self.assertNotIn("set -e", sel.get("run") or "")


class ReaderMintTest(unittest.TestCase):

    def test_reader_maps_every_slot_and_falls_back_to_the_original_pair(self):
        for name, spec in CONSUMERS.items():
            with self.subTest(workflow=name):
                _, reader = reader_mint(name)
                with_ = reader.get("with") or {}
                original_id, original_key = spec["original"]
                for n in POOL_SLOTS:
                    self.assertIn(f"secrets.BUREAU_APP_ID_{n}", with_.get("app-id", ""))
                    self.assertIn(
                        f"secrets.BUREAU_APP_PRIVATE_KEY_{n}", with_.get("private-key", "")
                    )
                self.assertIn("steps.pool.outputs.n", with_.get("app-id", ""))
                self.assertRegex(
                    with_.get("app-id", ""), rf"\|\|\s*secrets\.{original_id}\s*}}}}\s*$"
                )
                self.assertRegex(
                    with_.get("private-key", ""),
                    rf"\|\|\s*secrets\.{original_key}\s*}}}}\s*$",
                )
                if spec.get("soft_reader"):
                    self.assertIs(
                        reader.get("continue-on-error"), True,
                        "a soft reader mint must not fail the job",
                    )
                else:
                    self.assertFalse(
                        reader.get("continue-on-error"),
                        "a reader that cannot mint should go red AT the mint",
                    )

    def test_every_pool_mint_renders_the_original_pair_without_pool_secrets(self):
        """DRE-2013's degradation, evaluated: with no pool secrets the probes
        are skipped, the selector answers slot 1, and every mint whose inputs
        read the selector renders the ORIGINAL pair — today's inputs exactly.
        Also for `n == ''`: a mint that runs on a path where the selector was
        skipped (qa-review's carried-verdict path) must fall through too."""
        for name, spec in CONSUMERS.items():
            with self.subTest(workflow=name):
                env = {"BUREAU_APP_ID": "3350400"}
                for n in POOL_SLOTS:
                    env[f"BUREAU_APP_ID_{n}"] = ""  # an unset secret renders ''
                slot, reason = dispatch_pool.select(env)
                self.assertEqual((slot, reason), (1, "single-app"))
                pool_mints = [
                    s for s in steps(name)
                    if action(s) == MINT
                    and "steps.pool.outputs.n" in yaml.safe_dump(s.get("with") or {})
                ]
                self.assertTrue(pool_mints, f"{name}: no mint reads the selector")
                for mint in pool_mints:
                    with_ = mint["with"]
                    for n in (str(slot), ""):
                        rendered = (
                            render_chain(with_["app-id"], n),
                            render_chain(with_["private-key"], n),
                        )
                        self.assertEqual(
                            rendered,
                            tuple(f"secrets.{s}" for s in self._fallback_of(mint, spec)),
                            f"{name}: {mint.get('name')!r} with n={n!r}",
                        )
                    # And a selected spare slot renders THAT slot's pair.
                    self.assertEqual(
                        render_chain(with_["app-id"], "3"), "secrets.BUREAU_APP_ID_3"
                    )
                    self.assertEqual(
                        render_chain(with_["private-key"], "3"),
                        "secrets.BUREAU_APP_PRIVATE_KEY_3",
                    )

    @staticmethod
    def _fallback_of(mint: dict, spec: dict) -> tuple[str, str]:
        # Every pool mint falls back to the workflow's slot 1. (qa-review's
        # check-run mint is not a pool mint at all — see the writer pin below.)
        return spec["original"]

    def test_pool_secrets_are_declared_optional_on_every_reusable(self):
        # A stub that does not pass the pairs must stay valid (harness.yml is
        # not a reusable: it reads the repo's own secrets directly).
        for name in CONSUMERS:
            doc = load(name)
            on = doc.get("on") or doc.get(True)
            if "workflow_call" not in on:
                continue
            with self.subTest(workflow=name):
                declared = on["workflow_call"]["secrets"]
                for n in POOL_SLOTS:
                    for key in (f"BUREAU_APP_ID_{n}", f"BUREAU_APP_PRIVATE_KEY_{n}"):
                        self.assertIn(key, declared)
                        self.assertFalse((declared[key] or {}).get("required", False), key)


class ReadsMoveWritesStayTest(unittest.TestCase):

    def test_heavy_reads_consume_the_reader_token(self):
        for name, spec in CONSUMERS.items():
            for step_name, (where, key) in spec["readers"].items():
                with self.subTest(workflow=name, step=step_name):
                    i, step = named(name, step_name)
                    # A soft reader mint's readers fall back to the boot token
                    # — the very token they read on before the pool.
                    expected = READER_OR_APP if spec.get("soft_reader") else READER
                    self.assertEqual(token_of(step, where, key), expected)
                    reader_i, _ = reader_mint(name)
                    self.assertGreater(i, reader_i, "reads before the mint that feeds them")

    def test_identity_sensitive_steps_keep_their_original_token(self):
        for name, spec in CONSUMERS.items():
            for step_name, (where, key, expected) in spec["stays"].items():
                with self.subTest(workflow=name, step=step_name):
                    _, step = named(name, step_name)
                    self.assertEqual(token_of(step, where, key), expected)

    def test_the_fix_loops_own_login_is_still_the_writers(self):
        # The reader fetches the thread; the login it counts markers by is
        # the App that WRITES them (DRE-1988's app-slug derivation).
        for step_name in (
            "Decide a comment-triggered start",
            "Resolve PR, mode, and attempt budget",
            "Fetch fix-loop thread (blockers + operator decisions)",
        ):
            with self.subTest(step=step_name):
                _, step = named("agent-fix.yml", step_name)
                self.assertEqual(
                    (step.get("env") or {}).get("WORKER_LOGIN"),
                    "${{ steps.app.outputs.app-slug }}[bot]",
                )

    def test_qa_reviews_boot_mint_is_still_the_qa_app(self):
        # DRE-1921 is not undone: slot 1 IS the qa-bot's bucket.
        _, app = by_id("qa-review.yml", "app")
        self.assertEqual(
            (app.get("with") or {}).get("app-id"), "${{ secrets.BUREAU_QA_APP_ID }}"
        )

    def test_qa_reviews_check_run_writer_is_one_app_and_never_the_pool_slot(self):
        # Critic finding on DRE-4282, round 1. publish_review_check.py UPDATES
        # the head's review check run in place, and GitHub lets only the App
        # that CREATED a check run update it. A mint that followed the pool
        # slot would fail at the last step of any re-review that landed on a
        # different slot, leave the head with a stale check, and make the
        # crash-recovery loop read a working reviewer as broken. So the
        # check-run writer is ONE App — the dispatch App, which has always
        # written it — for both the publish and the carried re-publish.
        _, mint = by_id("qa-review.yml", "checks_app")
        with_ = mint.get("with") or {}
        self.assertEqual(with_.get("app-id"), "${{ secrets.BUREAU_APP_ID }}")
        self.assertEqual(with_.get("private-key"), "${{ secrets.BUREAU_APP_PRIVATE_KEY }}")
        self.assertNotIn("steps.pool", yaml.safe_dump(with_))
        writers = [
            s for s in steps("qa-review.yml")
            if "publish_review_check.py" in (s.get("run") or "")
        ]
        self.assertEqual(len(writers), 2, "the publish and the carried re-publish")
        for step in writers:
            self.assertEqual(
                token_of(step, "env", "GH_TOKEN"), "${{ steps.checks_app.outputs.token }}"
            )

    def test_no_document_still_calls_the_check_run_write_pooled(self):
        # standards/engineering.md: a change that contradicts a document
        # updates that document in the SAME PR. Both of these named
        # qa-review's check-run write as having moved to the pool, which the
        # test above makes false — and the vendor-boundary audit owes the
        # refusal it turns on (Q3), not just the conclusion.
        pool_doc = (ROOT / "scripts" / "dispatch_pool.py").read_text(encoding="utf-8")
        audit = (ROOT / "docs" / "vendor-boundary-audit-2026-07.md").read_text(
            encoding="utf-8"
        )
        for label, text in (("dispatch_pool.py", pool_doc), ("the audit", audit)):
            with self.subTest(doc=label):
                self.assertNotIn("and its check-run write", text)
        self.assertIn("403", audit, "the audit must name what GitHub answers")

    def test_plans_model_steps_all_read_a_pool_selected_token(self):
        # plan.yml re-mints before every model step (DRE-3940). Each of those
        # re-mints must be the READER mint again — same pool map, same
        # fallback — so the twelve planner/critic runs read through the slot
        # the selector chose, not through slot 1 by habit.
        _, reader = reader_mint("plan.yml")
        for i, step in enumerate(steps("plan.yml")):
            if action(step) != MODEL:
                continue
            with self.subTest(step=step.get("name")):
                token = token_of(step, "with", "github_token")
                m = re.fullmatch(r"\$\{\{ steps\.([A-Za-z0-9_]+)\.outputs\.token \}\}", token)
                self.assertIsNotNone(m, token)
                _, mint = by_id("plan.yml", m.group(1))
                self.assertEqual(mint.get("with"), reader.get("with"), step.get("name"))

    def test_plans_checkout_and_publish_job_are_untouched(self):
        # The PR-side writes: the checkout credential and the portal push.
        doc = load("plan.yml")
        _, checkout = index(
            "plan.yml",
            lambda s: action(s) == "actions/checkout" and "token" in (s.get("with") or {}),
            "checkout with token",
        )
        self.assertEqual(checkout["with"]["token"], APP)
        publish = doc["jobs"]["publish"]["steps"]
        self.assertFalse(
            any("steps.pool" in yaml.safe_dump(s) for s in publish),
            "the publish job mints and pushes as the original App",
        )


class HarnessReaderWiringTest(unittest.TestCase):

    def test_pool_mints_are_scoped_to_the_sandbox(self):
        for step_id in ("probe_2", "probe_3", "probe_4", "reader"):
            with self.subTest(step=step_id):
                _, step = by_id("harness.yml", step_id)
                with_ = step.get("with") or {}
                self.assertEqual(with_.get("owner"), "dreadnought-foundry")
                self.assertEqual(with_.get("repositories"), "bureau-harness")

    def test_the_driver_gets_the_readers_app_credentials_and_the_slot(self):
        _, run = named("harness.yml", "Run harness scenarios")
        _, reader = reader_mint("harness.yml")
        env = run.get("env") or {}
        # The same pool map the mint uses, so the driver's mid-run re-mint
        # (app_token.py, run 29795108949) comes from the SELECTED App's key.
        self.assertEqual(env.get("HARNESS_READER_APP_ID"), reader["with"]["app-id"])
        self.assertEqual(
            env.get("HARNESS_READER_APP_PRIVATE_KEY"), reader["with"]["private-key"]
        )
        self.assertEqual(env.get("HARNESS_POOL_SLOT"), "${{ steps.pool.outputs.n }}")
        # The identities under test are still the named ones.
        self.assertEqual(env.get("HARNESS_WORKER_APP_ID"), "${{ secrets.BUREAU_APP_ID }}")
        self.assertEqual(env.get("HARNESS_QA_TOKEN"), "${{ steps.qa.outputs.token }}")


class ReconcileReadTokenTest(unittest.TestCase):
    """The sweep's reads go out under GH_READ_TOKEN; its writes do not."""

    def setUp(self):
        os.environ.setdefault("LINEAR_API_KEY", "test-key")
        os.environ.setdefault("REPO", "test/test")
        os.environ.setdefault("GH_TOKEN", "test")
        import reconcile  # noqa: F401  (env above satisfies its import)
        import gh_read_retry  # noqa: F401
        self.reconcile = reconcile
        self.gh_read_retry = gh_read_retry

    def _run_capturing(self, fn, env, absent=()):
        """Run `fn` with `env` layered on the process env and `absent` removed,
        recording every gh subprocess as (argv, env passed to subprocess)."""
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs.get("env")))
            return mock.Mock(returncode=0, stdout="[]\n", stderr="")

        with mock.patch.dict(os.environ, env), mock.patch.object(
            self.gh_read_retry.subprocess, "run", fake_run
        ), mock.patch.object(self.reconcile.subprocess, "run", fake_run):
            for key in absent:
                os.environ.pop(key, None)
            fn()
        return calls

    def test_gh_read_swaps_in_the_read_token_when_it_is_set(self):
        calls = self._run_capturing(
            lambda: self.reconcile.gh_read("pr", "list"),
            {"GH_TOKEN": "ghs_app", "GH_READ_TOKEN": "ghs_reader"},
        )
        self.assertEqual(len(calls), 1)
        self.assertIsNotNone(calls[0][1], "gh_read must pass an env with the read token")
        self.assertEqual(calls[0][1]["GH_TOKEN"], "ghs_reader")

    def test_gh_read_without_a_read_token_is_exactly_today(self):
        calls = self._run_capturing(
            lambda: self.reconcile.gh_read("pr", "list"),
            {"GH_TOKEN": "ghs_app"},
            absent=("GH_READ_TOKEN",),
        )
        self.assertEqual(len(calls), 1)
        self.assertIsNone(calls[0][1])

    def test_writes_never_use_the_read_token(self):
        calls = self._run_capturing(
            lambda: (
                self.reconcile.gh("pr", "comment", "1", "--body", "x"),
                self.reconcile.gh_dispatch("workflow", "run", "x.yml"),
            ),
            {"GH_TOKEN": "ghs_app", "GH_READ_TOKEN": "ghs_reader"},
            absent=("GH_DISPATCH_TOKEN",),
        )
        self.assertEqual(len(calls), 2)
        for argv, env_used in calls:
            self.assertTrue(
                env_used is None or env_used.get("GH_TOKEN") == "ghs_app",
                f"{argv} went out under {env_used and env_used.get('GH_TOKEN')}",
            )

    def test_the_read_token_is_optional_at_every_call_site(self):
        # Optional by construction: plan.yml's reconcile step selects no slot,
        # and a linear-sync.yml conflict sweep whose reader mint fell back
        # still sweeps (it selects one since DRE-11450). Both must keep
        # passing check_reconcile_env.py. Absent, the sweep reads on GH_TOKEN
        # as today.
        self.assertNotIn("GH_READ_TOKEN", self.reconcile.REQUIRED_ENV)


#: The Sweep step's silent reads that moved off the main bot (DRE-9510): each
#: enclosing function, with how many `_gh_as_reader` reads it makes. Named by
#: function, never by line — line numbers drift as other cards land.
MOVED_SILENT_READS = {
    "live_rail_slugs": 1,
    "head_content_id_for": 1,
    "pr_commit_shas_for": 1,
    "_repush_depth": 1,
    "retrigger_dead_heads": 2,
    "_flag_one_silent_pr": 1,
    "default_branch": 1,
    "_flag_one_unlanded_branch": 2,
    "_stranded_on": 1,
    "_head_check_runs": 1,
    "_read_job_limit": 1,
    "_runner_gate": 1,
    "fix_approved_but_red": 2,
    "_pr_thread": 1,
    "unstick_conflicts": 2,
    # DRE-10707, DRE-14286: the refresh and `redispatch_standing_verdicts` list
    # through `_every_open_pr`.
    "_every_open_pr": 1,
    "_repush_refusal": 1,
    "resync_desynced_heads": 1,
    "open_prs": 1,
    "flag_no_checks_prs": 1,
    "pr_head_refs": 1,
    "merged_prs": 1,
    "retry_dead_fix_runs": 1,
    "restart_answered_blockers": 1,
    "review_dependabot_prs": 1,
    "_dependabot_pr_listing": 1,
    "_open_pr_listing": 1,
}

#: Reads of `scripts/reconcile.py` that stay on the main bot through `gh()`,
#: by enclosing function, each with the permission the pool lacks. Empty: the
#: pool Apps declare every permission these reads need (the DRE-9510 pull
#: request names what was read and when). An entry is added only with the
#: permission it is missing, said again in a one-line comment at the call.
READS_LEFT_ON_THE_MAIN_BOT: dict[str, str] = {}

#: A `gh api` argument that makes the call a write.
_WRITE_FLAGS = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "--input"}

RECONCILE = ROOT / "scripts" / "reconcile.py"


def _literal_args(call) -> list:
    """A call's positional arguments, each its string when it is a literal
    and None when it is not."""
    import ast
    return [a.value if isinstance(a, ast.Constant) and isinstance(a.value, str)
            else None for a in call.args]


def _is_read(args: list) -> bool:
    if args[:1] == ["api"]:
        return not _WRITE_FLAGS & {a for a in args if a is not None}
    return args[:2] in (["pr", "list"], ["pr", "view"])


def _calls_by_function(name: str) -> list[tuple[str, int, list]]:
    """Every call of `name(...)` in reconcile.py, as (innermost enclosing
    function, line, literal args)."""
    import ast
    tree = ast.parse(RECONCILE.read_text(encoding="utf-8"))
    found = []

    def walk(node, enclosing):
        for child in ast.iter_child_nodes(node):
            inner = enclosing
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner = child.name
            if (isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
                    and child.func.id == name):
                found.append((inner, child.lineno, _literal_args(child)))
            walk(child, inner)

    walk(tree, "<module>")
    return found


class SweepReadsOnThePoolTest(unittest.TestCase):
    """DRE-9510: the Sweep step's silent reads go out on GH_READ_TOKEN, its
    writes stay on GH_TOKEN, and with no read token every read is GH_TOKEN's
    exactly as before."""

    APP, READER = "ghs_main_app", "ghs_pool_reader"

    def setUp(self):
        os.environ.setdefault("LINEAR_API_KEY", "test-key")
        os.environ.setdefault("REPO", "test/test")
        os.environ.setdefault("GH_TOKEN", "test")
        import reconcile  # noqa: F401  (env above satisfies its import)
        self.reconcile = reconcile
        reconcile.reset_sweep_cards()
        self.addCleanup(reconcile.reset_sweep_cards)

    def _record(self, fn, *, read_token, answer=lambda argv: (0, "", "")):
        """Run `fn` with GH_TOKEN set to APP and GH_READ_TOKEN to `read_token`
        (unset when None), and `subprocess.run` recorded: one
        (argv, the GH_TOKEN the call went out with, kwargs) per call. A call
        with no `env=` goes out with the ambient GH_TOKEN, read at that
        moment."""
        calls = []

        def fake_run(argv, **kwargs):
            env = kwargs.get("env")
            token = (env if env is not None else os.environ).get("GH_TOKEN")
            calls.append((list(argv), token, kwargs))
            rc, out, err = answer(argv)
            return mock.Mock(returncode=rc, stdout=out, stderr=err)

        env = {"GH_TOKEN": self.APP}
        if read_token is not None:
            env["GH_READ_TOKEN"] = read_token
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(self.reconcile.subprocess, "run", fake_run), \
                mock.patch.object(self.reconcile, "_default_branch", None), \
                mock.patch.object(self.reconcile, "_write_failures", []), \
                mock.patch.object(self.reconcile, "_degraded", []):
            if read_token is None:
                os.environ.pop("GH_READ_TOKEN", None)
            result = fn()
        return result, calls

    def _drivable_reads(self):
        """(label, call, the answer gh gives) for every moved read a test can
        start on its own — the rest are held by the syntax-tree pins below."""
        r = self.reconcile
        return [
            ("_head_check_runs", lambda: r._head_check_runs("abc123"), "[]"),
            ("_pr_thread", lambda: r._pr_thread(7), "[]"),
            ("head_content_id_for",
             lambda: r.head_content_id_for({"baseRefName": "main", "headRefOid": "abc"}),
             "{}"),
            ("pr_commit_shas_for", lambda: r.pr_commit_shas_for({"number": 7}), "[]"),
            ("_repush_depth",
             lambda: r._repush_depth({"message": r.RETRIGGER_MESSAGE,
                                      "parents": [{"sha": "p1"}]}), "{}"),
            ("_stranded_on",
             lambda: r._stranded_on({"headRefName": "b", "baseRefName": "main"}), "{}"),
            ("_read_job_limit", lambda: r._read_job_limit({"id": 5}), "[]"),
            ("default_branch", r.default_branch, "main"),
            ("live_rail_slugs", r.live_rail_slugs, '{"bureau-pipeline": {}}'),
            ("open_prs", r.open_prs, "[]"),
            ("merged_prs", r.merged_prs, "[]"),
            ("pr_head_refs", r.pr_head_refs, "[]"),
            ("_open_pr_listing", r._open_pr_listing, "[]"),
            ("_every_open_pr", lambda: r._every_open_pr("stale-merge-ref"), "[]"),
            ("_dependabot_pr_listing", r._dependabot_pr_listing, "[]"),
            ("_check_run_annotations", lambda: r._check_run_annotations(5), "[]"),
            ("_reread_default_branch", r._reread_default_branch,
             'HTTP/2.0 200 OK\r\n\r\n{"default_branch": "main"}'),
        ]

    # -- the failing test the card opens with ------------------------------- #

    def test_the_three_named_reads_go_out_on_the_read_token(self):
        r = self.reconcile
        for label, fn in (
            ("_head_check_runs", lambda: r._head_check_runs("abc123")),
            ("_pr_thread", lambda: r._pr_thread(7)),
            ("head_content_id_for",
             lambda: r.head_content_id_for({"baseRefName": "main", "headRefOid": "abc"})),
        ):
            with self.subTest(read=label):
                _, calls = self._record(fn, read_token=self.READER,
                                        answer=lambda argv: (0, "[]", ""))
                self.assertEqual(len(calls), 1, calls)
                self.assertEqual(calls[0][0][:2], ["gh", "api"])
                self.assertEqual(calls[0][1], self.READER,
                                 f"{label} went out on the main bot's GH_TOKEN")

    # -- every read a test can start ----------------------------------------- #

    def test_every_drivable_moved_read_goes_out_on_the_read_token(self):
        for label, fn, out in self._drivable_reads():
            with self.subTest(read=label):
                _, calls = self._record(fn, read_token=self.READER,
                                        answer=lambda argv, out=out: (0, out, ""))
                self.assertTrue(calls, f"{label} started no gh")
                for argv, token, _ in calls:
                    self.assertEqual(token, self.READER, f"{label}: {argv}")

    def test_without_a_read_token_every_moved_read_is_the_ambient_gh_token(self):
        for label, fn, out in self._drivable_reads():
            with self.subTest(read=label):
                _, calls = self._record(fn, read_token=None,
                                        answer=lambda argv, out=out: (0, out, ""))
                self.assertTrue(calls, f"{label} started no gh")
                for argv, token, kwargs in calls:
                    self.assertEqual(token, self.APP, f"{label}: {argv}")

    def test_without_a_read_token_the_seam_is_gh_itself(self):
        # So every existing test that stubs `reconcile.gh` for these callers
        # still reaches its stub.
        with mock.patch.dict(os.environ, {"GH_TOKEN": self.APP}), \
                mock.patch.object(self.reconcile, "gh", return_value="stubbed") as stub:
            os.environ.pop("GH_READ_TOKEN", None)
            self.assertEqual(self.reconcile._gh_as_reader("api", "x"), "stubbed")
            self.assertEqual(self.reconcile._head_check_runs("abc"), None)
        self.assertEqual(stub.call_count, 2)

    # -- the two direct subprocess reads ------------------------------------- #

    def test_the_direct_reads_swap_the_token_and_keep_their_own_shape(self):
        r = self.reconcile
        answer = 'HTTP/2.0 200 OK\r\n\r\n{"default_branch": "trunk"}'
        for read_token, expected in ((self.READER, self.READER), (None, self.APP)):
            with self.subTest(read_token=read_token):
                notes, calls = self._record(lambda: r._check_run_annotations(5),
                                            read_token=read_token,
                                            answer=lambda argv: (0, "[]", ""))
                self.assertEqual(notes, [])
                self.assertEqual([c[1] for c in calls], [expected])
                self.assertIn("check-runs/5/annotations", calls[0][0][2])

                found, calls = self._record(r._reread_default_branch,
                                            read_token=read_token,
                                            answer=lambda argv: (0, answer, ""))
                self.assertEqual(found[0], "trunk")
                self.assertEqual(len(calls), 1)
                argv, token, kwargs = calls[0]
                self.assertEqual(token, expected)
                self.assertEqual(argv[:3], ["gh", "api", "-i"])
                self.assertEqual(kwargs.get("timeout"), r.RUNNER_LOST_READ_TIMEOUT)

    def test_reread_and_default_branch_read_on_one_token(self):
        # `_reread_default_branch` must stay on the token `default_branch()`
        # reads with: both on the pool with a read token, both on GH_TOKEN
        # without one.
        r = self.reconcile
        for read_token in (self.READER, None):
            with self.subTest(read_token=read_token):
                _, calls = self._record(
                    lambda: (r.default_branch(), r._reread_default_branch()),
                    read_token=read_token, answer=lambda argv: (0, "main", ""))
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0][1], calls[1][1])

    # -- a refusal keeps its meaning ----------------------------------------- #

    def test_a_refused_read_keeps_the_callers_outcome_and_names_no_main_bot(self):
        import contextlib
        import io
        r = self.reconcile
        refusal = ("gh: API rate limit exceeded for installation ID 4266600. "
                   "(HTTP 403)")
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            notes, calls = self._record(lambda: r._check_run_annotations(9),
                                        read_token=self.READER,
                                        answer=lambda argv: (1, "", refusal))
            branch, branch_calls = self._record(r.default_branch,
                                                read_token=self.READER,
                                                answer=lambda argv: (1, "", refusal))
        self.assertIsNone(notes)
        self.assertEqual(branch, "main")
        self.assertEqual([c[1] for c in calls + branch_calls], [self.READER] * 2)
        out = printed.getvalue()
        self.assertIn("DEGRADED: runner-lost: job 9's annotations unreadable", out)
        self.assertIn("4266600", out, "the refusal names the bot that refused")
        for main_bot in ("123249480", "main bot", "main App", "on GH_TOKEN"):
            self.assertNotIn(main_bot, out)

    # -- live_rail_slugs: another repository, public ------------------------- #

    def test_live_rail_slugs_reads_on_the_read_token_and_answers_the_slug_set(self):
        r = self.reconcile
        slugs, calls = self._record(
            r.live_rail_slugs, read_token=self.READER,
            answer=lambda argv: (0, '{"Portico": {}, "bureau-pipeline": {}}', ""))
        self.assertEqual(slugs, frozenset({"portico", "bureau-pipeline"}))
        self.assertEqual([c[1] for c in calls], [self.READER])
        self.assertIn(r._CANONICAL_SNAPSHOT_ENDPOINT, calls[0][0])
        empty, calls = self._record(r.live_rail_slugs, read_token=self.READER,
                                    answer=lambda argv: (1, "", "HTTP 404"))
        self.assertIsNone(empty)
        self.assertEqual([c[1] for c in calls], [self.READER])

    # -- the writes stay on the main bot ------------------------------------- #

    def test_the_writes_stay_on_gh_token(self):
        r = self.reconcile
        old = "2020-01-01T00:00:00Z"

        def answer(argv):
            joined = " ".join(argv)
            if argv[1:3] == ["pr", "list"]:
                return 0, json.dumps([{
                    "number": 7, "headRefName": "agent/DRE-1-x",
                    "mergeStateStatus": "CLEAN", "headRefOid": "deadbeef1234",
                    "isCrossRepository": False}]), ""
            if "check-runs" in joined:
                return 0, json.dumps([{"total_count": 0, "check_runs": []}]), ""
            if "-X" in argv and "POST" in argv:
                return 0, "newsha", ""
            if "git/commits/deadbeef1234" in joined:
                return 0, json.dumps({"committer": {"date": old},
                                      "tree": {"sha": "tree1"}}), ""
            return 0, "", ""

        with mock.patch.object(r, "_repush_refusal", return_value=None):
            _, calls = self._record(r.retrigger_dead_heads, read_token=self.READER,
                                    answer=answer)
        writes = [c for c in calls if "-X" in c[0]]
        self.assertEqual([w[0][w[0].index("-X") + 1] for w in writes], ["POST", "PATCH"])
        for argv, token, _ in writes:
            self.assertEqual(token, self.APP, argv)
        reads = [c for c in calls if "-X" not in c[0]]
        # The re-push's workflow-run read (DRE-9772) is an Actions read, made
        # through `_actions_read` and never the reader seam: named apart.
        workflow_reads = [c for c in reads if "actions/runs" in " ".join(c[0])]
        self.assertEqual(len(workflow_reads), 1)
        self.assertIn("head_sha=deadbeef1234", " ".join(workflow_reads[0][0]))
        reads = [c for c in reads if c not in workflow_reads]
        self.assertEqual(len(reads), 3)
        for argv, token, _ in reads:
            self.assertEqual(token, self.READER, argv)

        _, calls = self._record(lambda: r.comment_on_pr(7, "hello"),
                                read_token=self.READER)
        self.assertEqual([(c[0][1:3], c[1]) for c in calls],
                         [(["pr", "comment"], self.APP)])

        from types import SimpleNamespace
        decision = SimpleNamespace(reason="behind", main_sha="cafef00d1234")
        # The drawing reader's declaration read (DRE-10898) is a read and
        # rides the pool; it answers 404, so the refresh's PUT is made, as
        # the App, and refused.
        def answer(argv):
            if any("/contents/.github/bureau/conflict-paths.json" in a for a in argv):
                return (1, "", "gh: Not Found (HTTP 404)")
            return (1, "", "refused")

        _, calls = self._record(
            lambda: r._refresh_one_merge_ref(
                {"number": 7, "headRefOid": "deadbeef1234", "baseRefName": "main"},
                decision),
            read_token=self.READER, answer=answer)
        puts = [c for c in calls if "pulls/7/update-branch" in " ".join(c[0])]
        reads = [c for c in calls if c not in puts]
        self.assertEqual(len(puts), 1)
        self.assertEqual(puts[0][1], self.APP)
        self.assertEqual(len(reads), 1)
        self.assertIn("conflict-paths.json", " ".join(reads[0][0]))
        self.assertEqual(reads[0][1], self.READER)

    # -- the syntax-tree pins ------------------------------------------------- #

    def test_no_gh_read_in_reconcile_outside_the_named_list(self):
        strays = [
            f"{fn} (line {line}): gh({', '.join(repr(a) for a in args[:3])}, …)"
            for fn, line, args in _calls_by_function("gh")
            if _is_read(args) and fn not in READS_LEFT_ON_THE_MAIN_BOT
        ]
        self.assertEqual(
            strays, [],
            "a silent read in scripts/reconcile.py goes out on the main bot — "
            "make it through `_gh_as_reader()`, or name it in "
            "READS_LEFT_ON_THE_MAIN_BOT with the permission the pool lacks")

    def test_the_named_list_is_short_and_every_entry_says_why(self):
        self.assertLessEqual(len(READS_LEFT_ON_THE_MAIN_BOT), 5)
        for fn, reason in READS_LEFT_ON_THE_MAIN_BOT.items():
            with self.subTest(function=fn):
                self.assertTrue(reason.strip(), f"{fn} is left on the main bot "
                                "with no permission named")

    def test_the_classifier_tells_reads_from_writes(self):
        self.assertTrue(_is_read(["api", "repos/x/compare/a...b"]))
        self.assertTrue(_is_read(["api", "--paginate", None]))
        self.assertTrue(_is_read(["pr", "list", "--repo", None]))
        self.assertTrue(_is_read(["pr", "view", None, "--json", "x"]))
        for flag in sorted(_WRITE_FLAGS):
            self.assertFalse(_is_read(["api", flag, "x"]), flag)
        self.assertFalse(_is_read(["pr", "comment", None]))
        self.assertFalse(_is_read([None]))

    def test_every_named_read_goes_through_the_reader_seam(self):
        found: dict[str, int] = {}
        for fn, _, args in _calls_by_function("_gh_as_reader"):
            if _is_read(args):
                found[fn] = found.get(fn, 0) + 1
        for fn, count in MOVED_SILENT_READS.items():
            with self.subTest(function=fn):
                self.assertEqual(found.get(fn, 0), count)
        # 32 until DRE-14286, when two listings became one shared read.
        self.assertEqual(sum(MOVED_SILENT_READS.values()), 31)

    def test_the_writes_named_by_the_card_are_still_gh(self):
        writes = {fn for fn, _, args in _calls_by_function("gh")
                  if args[:1] == ["api"] and not _is_read(args)}
        self.assertIn("retrigger_dead_heads", writes)
        comments = [fn for fn, _, args in _calls_by_function("gh")
                    if args[:2] == ["pr", "comment"]]
        self.assertIn("comment_on_pr", comments)


class FixPoolIsUngatedOnPurposeTest(unittest.TestCase):
    """agent-fix selects the pool with no skip gate, and says why.

    qa-review and plan gate every probe on the step that decides whether the
    run does any work, so a skipped run spends no mints. agent-fix cannot:
    the step that decides — `Decide a comment-triggered start` — is itself a
    pool READER, and its paginated thread fetch is one of the DRE-4132 reads
    this card moves off slot 1. Pinned here so the missing gate reads as a
    decision rather than a copy that dropped a line (the rule
    PoolNeverReachesAWriteOrTheDiagnosisAgentTest applies to medic's
    step-scoped gate: a departure from the shape is named and tested).
    """

    def test_the_decision_step_reads_through_the_pool_so_it_cannot_gate_it(self):
        reader_i, _ = reader_mint("agent-fix.yml")
        dec_i, decision = named("agent-fix.yml", "Decide a comment-triggered start")
        self.assertGreater(dec_i, reader_i, "the decision runs AFTER the reader mint")
        self.assertEqual(token_of(decision, "env", "GH_TOKEN"), READER)

    def test_the_pool_block_carries_no_decision_gate_and_says_so(self):
        for n in POOL_SLOTS:
            _, probe = by_id("agent-fix.yml", f"probe_{n}")
            self.assertNotIn("steps.decision", str(probe.get("if")))
        for step_id in ("pool", "reader"):
            with self.subTest(step=step_id):
                _, step = by_id("agent-fix.yml", step_id)
                self.assertIsNone(step.get("if"))
        text = (WORKFLOWS / "agent-fix.yml").read_text(encoding="utf-8")
        self.assertIn("DELIBERATELY UNGATED", text)

    def test_the_siblings_that_can_gate_still_do(self):
        # The contrast is the whole point: if these ever lost their gates the
        # comment above would be describing a rule nobody follows.
        for name, gate in (
            ("qa-review.yml", "steps.decide.outputs.review"),
            ("plan.yml", "steps.gate.outputs.bounced"),
        ):
            with self.subTest(workflow=name):
                for step_id in ("probe_2", "probe_3", "probe_4", "pool", "reader"):
                    _, step = by_id(name, step_id)
                    self.assertIn(gate, str(step.get("if")), step_id)


#: Medic's pull-request readers (DRE-8004): the three steps whose GitHub calls
#: are pull-request and check-run READS the workflow's own token cannot make in
#: a product repo. Since DRE-11450 they read on the pick (`steps.reader`); their
#: writes go to Linear (`linear_ops.py`, `hold.py`), never to GitHub. The hold on
#: an inherited red main reads the card's pull request, its merge base and both
#: commits' check runs (DRE-8849).
MEDIC_PR_READERS = ("Read the diagnosis verdict", "Hold the card on an inherited red main",
                    "Write the medic's receipt",
                    # DRE-13620: reads the failed run's pull request, writes nothing.
                    "Is the failed run a private fix's?")
#: The two steps that take Medic's `github-calls:` points. They only READ the
#: allowance, and they name the reader's token by env var (DRE-6916).
MEDIC_GITHUB_CALLS = ("github_calls_reading.py before", "github_calls_reading.py emit")
GITHUB_TOKEN = "${{ github.token }}"
READER_REF = "steps.reader.outputs.token"
#: A write through `gh api`: a method other than GET, or a body.
GH_API_WRITE_FLAGS = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")
LOGIN_TOKEN_VAR = re.compile(r'--login\s+"\$\w+:\$\w+:(\w+)"')


def gh_api_write_flags(run: str) -> list[str]:
    """Every write flag a `gh api` invocation in a `run:` script carries.

    Read as the shell reads it, not line by line: continuation lines are
    joined (`gh api … \\` with `-X POST` on the next line is ONE invocation),
    quoting is honoured, and an invocation ends at the shell's own `|`, `;`,
    `&`, `)` or an unescaped newline, so a flag of a later command is not
    charged to it. A script the tokenizer cannot read is a finding, never a
    pass."""
    import shlex
    # Genuine continuations are folded first, so every newline left is a
    # command boundary: it becomes a `;` of its own line (on its own line, so
    # a `#` comment, which ends at the newline, cannot swallow it).
    folded = re.sub(r"\\\n", " ", run or "").replace("\n", "\n;\n")
    lexer = shlex.shlex(folded, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError as exc:
        return [f"unreadable script: {exc}"]
    found, in_api = [], False
    for prev, tok in zip([""] + tokens, tokens):
        if tok and set(tok) <= set("|;&()"):
            in_api = False
        elif prev.rsplit("(", 1)[-1] == "gh" and tok == "api":
            in_api = True
        elif in_api and (tok in GH_API_WRITE_FLAGS
                         or tok.split("=", 1)[0] in GH_API_WRITE_FLAGS
                         or (tok.startswith("-X") and len(tok) > 2)):
            found.append(tok)
    return found


def _is_github_calls_step(step: dict) -> bool:
    return any(marker in (step.get("run") or "") for marker in MEDIC_GITHUB_CALLS)


def reader_token_strays(doc: dict) -> list[str]:
    """Every place in a medic.yml document the reader's token reaches that is
    not one of the routes the card allows: `GH_TOKEN` of the three named
    readers, and a token variable a `github-calls` step names in its
    `--login`. Read across every job and every step, in `env:`, `with:`,
    `run:` and every other key, so the token routed under another key — or
    echoed by a script — is a stray. And every other `GH_TOKEN` and
    `github_token` is the workflow's own token."""
    strays = []
    if READER_REF in yaml.safe_dump(doc.get("env") or {}):
        strays.append("workflow env:")
    for job_id, job in (doc.get("jobs") or {}).items():
        if READER_REF in yaml.safe_dump({k: v for k, v in job.items() if k != "steps"}):
            strays.append(f"{job_id}: the job's own keys")
        for i, step in enumerate(job.get("steps") or []):
            label = f"{job_id}: {step.get('name') or step.get('id') or i}"
            allowed: set[tuple[str, str]] = set()
            if step.get("name") in MEDIC_PR_READERS:
                allowed.add(("env", "GH_TOKEN"))
            if _is_github_calls_step(step):
                allowed |= {("env", var) for var in LOGIN_TOKEN_VAR.findall(step["run"])}
            for block in ("env", "with"):
                for key, value in (step.get(block) or {}).items():
                    if READER_REF in str(value) and (block, str(key)) not in allowed:
                        strays.append(f"{label}: {block}.{key}")
                    if str(key) in ("GH_TOKEN", "github_token") and \
                            (block, str(key)) not in allowed and str(value) != GITHUB_TOKEN:
                        strays.append(f"{label}: {block}.{key} is {value!r}")
            rest = {k: v for k, v in step.items() if k not in ("env", "with")}
            if READER_REF in yaml.safe_dump(rest):
                strays.append(f"{label}: outside env:/with: (run: or another key)")
    return strays


def agent_pool_reach(doc: dict) -> list[str]:
    """Every route by which a spare login's secret or a pick output reaches a
    medic.yml diagnosis agent: the env chain GitHub builds for the agent step
    (workflow `env:`, job `env:`, step `env:`) and its `with:`, keys and
    values both. And any `diagnose` step that holds a pool secret or a pick
    output and writes `$GITHUB_ENV`, which would hand it to every later
    step, the agent's included."""
    reach = []
    for job_id, job in (doc.get("jobs") or {}).items():
        for i, step in enumerate(job.get("steps") or []):
            if action(step) != MODEL:
                continue
            label = f"{job_id}: {step.get('name') or i}"
            for where, block in (("workflow env", doc.get("env")),
                                 ("job env", job.get("env")),
                                 ("step env", step.get("env")),
                                 ("with", step.get("with"))):
                text = yaml.safe_dump(block or {})
                for found in POOL_SECRET_RE.findall(text) + PICK_OUTPUT_RE.findall(text):
                    reach.append(f"{label}: {where} names {found}")
    for i, step in enumerate((doc.get("jobs") or {}).get(MEDIC_JOB, {}).get("steps") or []):
        held = yaml.safe_dump({k: step.get(k) for k in ("env", "with", "run")})
        if (POOL_SECRET_RE.search(held) or PICK_OUTPUT_RE.search(held)
                or step.get("id") in PICK_STEP_IDS) and "GITHUB_ENV" in (step.get("run") or ""):
            reach.append(f"{MEDIC_JOB}: {step.get('name') or i} writes $GITHUB_ENV")
    return reach


class PoolNeverReachesAWriteOrTheDiagnosisAgentTest(unittest.TestCase):
    """DRE-11450: Medic and Linear Sync read on the pool, and only read.

    Replaces the rule that medic.yml was not a consumer. The writes keep the
    login they had — the pipeline recognizes its own comments by slot 1 alone
    (`reconcile.is_worker_bot_comment`), so a write on a spare login would go
    unrecognized — and the diagnosis agent keeps exactly the two credentials
    agents.yaml declares for it."""

    def setUp(self):
        self.medic = load("medic.yml")

    # -- writes --------------------------------------------------------------- #

    def test_the_conflict_sweep_writes_as_the_worker_and_dispatches_on_the_workflow_token(self):
        _, sweep = named("linear-sync.yml", "Dispatch fix agents for newly conflicted PRs")
        env = sweep.get("env") or {}
        self.assertEqual(env.get("GH_TOKEN"), APP)
        self.assertEqual(env.get("GH_DISPATCH_TOKEN"), GITHUB_TOKEN)
        self.assertEqual(env.get("GH_READ_TOKEN"), READER)
        self.assertIn("reconcile.py --conflicts-only", sweep.get("run") or "")

    def test_the_reader_token_reaches_medic_only_by_the_allowed_routes(self):
        self.assertEqual(reader_token_strays(self.medic), [])

    def test_the_three_readers_and_both_github_calls_steps_do_hold_it(self):
        # The allowed routes are used, so the check above is not vacuous.
        steps = self.medic["jobs"][MEDIC_JOB]["steps"]
        for name in MEDIC_PR_READERS:
            with self.subTest(step=name):
                step = next(s for s in steps if s.get("name") == name)
                self.assertEqual((step.get("env") or {}).get("GH_TOKEN"), READER_OR_APP)
        calls = [s for s in steps if _is_github_calls_step(s)]
        self.assertEqual(len(calls), 2)
        for step in calls:
            with self.subTest(step=step.get("name")):
                self.assertIn(READER, (step.get("env") or {}).values())

    def test_the_three_readers_write_nothing_to_github(self):
        # Their GitHub calls are reads; their writes go to Linear.
        steps = self.medic["jobs"][MEDIC_JOB]["steps"]
        for name in MEDIC_PR_READERS:
            with self.subTest(step=name):
                run = next(s for s in steps if s.get("name") == name)["run"]
                self.assertNotRegex(run, r"gh\s+pr\s+(comment|create|edit|merge|close|review)")
                self.assertNotRegex(run, r"gh\s+(issue|workflow|run|label|release)\s")
                self.assertEqual(gh_api_write_flags(run), [], name)

    def test_control_a_write_flag_on_a_continued_line_is_seen(self):
        # The scan once read only lines that themselves said `gh api`, so a
        # flag on the next line of the same invocation went unseen.
        for run in ('gh api "repos/$REPO/issues/1/comments" \\\n  -X POST -f body=hi\n',
                    'gh api "repos/$REPO/pulls/1" \\\n  --method PATCH\n',
                    'out=$(gh api repos/$REPO/labels --input body.json)\n',
                    'gh api repos/$REPO/issues/1/labels -f "labels[]=x" || true\n'):
            with self.subTest(run=run):
                self.assertTrue(gh_api_write_flags(run))
        for run in ('gh api "repos/$REPO/pulls/$PR" --jq .head.sha\n',
                    'gh api --paginate "repos/$REPO/commits/$SHA/check-runs" \\\n'
                    '  --jq \'.check_runs[] | .name\' 2>/dev/null || true\n',
                    'X=$(gh api repos/$REPO/compare/a...b --jq .status) && echo "-f"\n',
                    # A later command's flag, on its own line, is not this
                    # invocation's (DRE-11450 review).
                    'gh api "repos/$REPO/pulls/1" --jq .head.sha\ngh pr comment 1 -F body.txt\n',
                    'gh api "repos/$REPO/pulls/1" --jq .head.sha  # read\ncat -f x\n'):
            with self.subTest(run=run):
                self.assertEqual(gh_api_write_flags(run), [])

    def test_a_failed_reader_mint_does_not_fail_the_diagnosis(self):
        # `diagnose` diagnoses every other failed run, and nothing re-runs a
        # red medic (self-medic.yml omits Pipeline Medic on purpose). A mint
        # that 5xxs, or a spare whose installation changed after its probe,
        # is a read on the worker as before — never a diagnosis lost.
        steps = self.medic["jobs"][MEDIC_JOB]["steps"]
        reader = next(s for s in steps if s.get("id") == "reader")
        self.assertIs(reader.get("continue-on-error"), True)
        for name in MEDIC_PR_READERS:
            with self.subTest(step=name):
                step = next(s for s in steps if s.get("name") == name)
                self.assertTrue((step.get("env") or {}).get("GH_TOKEN", "").endswith(
                    "|| steps.app.outputs.token }}"))

    # -- the diagnosis agent -------------------------------------------------- #

    def test_no_pool_secret_or_pick_output_reaches_the_diagnosis_agent(self):
        agents = [s for j in self.medic["jobs"].values() for s in j.get("steps") or []
                  if action(s) == MODEL]
        self.assertTrue(agents, "medic.yml runs no diagnosis agent?")
        self.assertEqual(agent_pool_reach(self.medic), [])

    def test_the_roster_still_gives_the_diagnosis_agent_two_credentials(self):
        roster = yaml.safe_load((ROOT / "agents.yaml").read_text(encoding="utf-8"))
        medic = next(a for a in roster["agents"] if a["name"] == "medic")
        self.assertEqual(sorted(medic["credentials"]),
                         ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"])

    # -- positive controls ---------------------------------------------------- #

    def test_control_reconciles_job_env_mirror_in_diagnose_is_refused(self):
        import copy
        doc = copy.deepcopy(self.medic)
        mirror = {k: v for k, v in (load("reconcile.yml")["jobs"]["sweep"].get("env") or {}).items()
                  if POOL_SECRET_RE.fullmatch(str(k))}
        self.assertEqual(len(mirror), 3, "reconcile.yml's sweep no longer carries the mirror")
        doc["jobs"][MEDIC_JOB].setdefault("env", {}).update(mirror)
        reach = agent_pool_reach(doc)
        self.assertTrue(reach)
        self.assertTrue(all("job env" in r for r in reach), reach)

    def test_control_a_pick_step_writing_github_env_is_refused(self):
        import copy
        doc = copy.deepcopy(self.medic)
        steps = doc["jobs"][MEDIC_JOB]["steps"]
        gate = next(s for s in steps if s.get("id") == "pool_slots")
        gate["run"] = gate["run"] + 'echo "BUREAU_APP_ID_2=$BUREAU_APP_ID_2" >> "$GITHUB_ENV"\n'
        self.assertTrue(agent_pool_reach(doc))

    def test_control_the_reader_token_under_a_new_key_is_refused(self):
        import copy
        for block, key in (("env", "SOME_NEW_TOKEN"), ("env", "GH_TOKEN")):
            with self.subTest(block=block, key=key):
                doc = copy.deepcopy(self.medic)
                steps = doc["jobs"][MEDIC_JOB]["steps"]
                other = next(s for s in steps
                             if s.get("name") == "Resolve the card the diagnosis goes to")
                other.setdefault(block, {})[key] = READER
                self.assertTrue(reader_token_strays(doc))

    def test_control_the_reader_token_echoed_by_a_script_is_refused(self):
        import copy
        doc = copy.deepcopy(self.medic)
        steps = doc["jobs"][MEDIC_JOB]["steps"]
        other = next(s for s in steps if s.get("name") == "Resume the failed run once")
        other["run"] = f'echo "{READER}"\n' + other["run"]
        self.assertTrue(reader_token_strays(doc))

    # -- out of scope stays out ----------------------------------------------- #

    def test_merge_gate_and_card_done_mint_only_the_review_bot(self):
        # The review bot is the login that merges, so a pull request's author
        # is never its merger. Neither file joins the pool.
        for name, jobs in (("merge-gate.yml", None), ("linear-sync.yml", ("card-done",))):
            with self.subTest(workflow=name):
                doc = load(name)
                mints = [s for job_id, job in doc["jobs"].items()
                         if jobs is None or job_id in jobs
                         for s in job.get("steps") or [] if action(s) == MINT]
                self.assertTrue(mints, f"{name}: no mint at all?")
                for mint in mints:
                    with_ = mint.get("with") or {}
                    self.assertEqual(with_.get("app-id"), "${{ secrets.BUREAU_QA_APP_ID }}",
                                     mint.get("name"))
                    self.assertEqual(with_.get("private-key"),
                                     "${{ secrets.BUREAU_QA_APP_PRIVATE_KEY }}", mint.get("name"))
                scoped = {j: doc["jobs"][j] for j in (jobs or doc["jobs"])}
                text = yaml.safe_dump(scoped)
                self.assertNotIn("dispatch_pool.py", text)
                self.assertIsNone(PICK_OUTPUT_RE.search(text))


if __name__ == "__main__":
    unittest.main()
