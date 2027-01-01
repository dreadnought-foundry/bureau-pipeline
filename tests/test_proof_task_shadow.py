"""The proof run's shadow mode — the same proof card on a named model, writing only a throwaway branch (DRE-7286).

The critic and the verifier already have a shadow mode (`qa-review.yml`,
`verify.yml`; DRE-7193, DRE-7194). This file holds the proof half of it: two
`workflow_call` inputs on `proof-task.yml`, `shadow` and `model`, and what
each of them may and may not change. The design is the critic's, copied, and
so is the reading: `tests/test_qa_review_shadow.py`'s three-valued evaluator
of Actions expressions is imported rather than re-derived.

What is pinned here, and why each one is executed or evaluated rather than
grepped:

  * that a run with NEITHER input set is the job `main` ran before this card:
    the same steps, the same `if:`s, the same Select model command, the same
    `--model` on all three agent attempts, the same prompt and the job name
    `bureau-card: <CARD>` — compared to a snapshot of the pre-change job taken
    from `main` at 16becdd2, re-taken by DRE-8441 so the record pull request's
    decision step and the prompt's push-only step 3 are the baseline;
  * that a shadow run is named `bureau-shadow: <CARD>`, which none of the
    three readers of the card's own run (`dedupe_dispatch`, the sweep through
    it, and the medic's `card_from_log`) reads as the card's run;
  * that in shadow mode every agent attempt runs on the `model` input, holds
    `BUREAU_LINEAR_READ_ONLY=1` and a `github_token` minted read-only, and is
    told to read Linear only through `linear_ops.py` and `spoken_thread.py`;
  * that a bad request is refused before any agent step, by running the two
    refusing steps and walking the job after the failure;
  * that no writing step can run in shadow mode, with the writers discovered
    by what their `run:` calls — never by a list of names, and
    `proof_record_pr.py decide`, the one step that can open a pull request,
    among them — and a planted,
    unguarded writer in a copy of the workflow turning the check red;
  * that `Push the shadow record`, the one writer a shadow runs, runs after
    every agent attempt whatever their outcome, never after a refused model,
    and hands `proof_shadow.py push` the contract's five values — by running
    the step against a real git repository and reading the branch it pushed.
"""

from __future__ import annotations

import ast
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(ROOT / "scripts"))

# The critic's shadow test owns the expression reading; this file reuses it.
import test_qa_review_shadow as qa  # noqa: E402
import dedupe_dispatch  # noqa: E402
import linear_ops  # noqa: E402
import medic_retry  # noqa: E402
import proof_shadow  # noqa: E402

PROOF_TASK = ROOT / ".github" / "workflows" / "proof-task.yml"

Sym, _Eval, _truth = qa.Sym, qa._Eval, qa._truth

CARD = "DRE-1234"
RUN_ID = "38638006167"
DISPATCHED_AT = "2026-10-18T09:15:00Z"
REPO = "dreadnought-foundry/bureau-pipeline"
SHADOW_MODEL = "claude-sonnet-5-5"
AGENT_USES = "anthropics/claude-code-action@"
APP_TOKEN = "actions/create-github-app-token@"


def _doc() -> dict:
    return yaml.safe_load(PROOF_TASK.read_text())


def _on(doc: dict) -> dict:
    # PyYAML reads the bare key `on` as the boolean True.
    return doc.get("on", doc.get(True))


def _job(doc: dict | None = None) -> dict:
    return (doc or _doc())["jobs"]["execute"]


def _steps(doc: dict | None = None) -> list[dict]:
    return _job(doc)["steps"]


def _key(step: dict) -> str:
    return step.get("name") or step.get("uses") or ""


def _step(**match) -> dict:
    for s in _steps():
        if all(s.get(k) == v for k, v in match.items()):
            return s
    raise AssertionError(f"proof-task.yml has no step matching {match}")


def _index(step: dict, steps: list[dict] | None = None) -> int:
    steps = steps if steps is not None else _steps()
    return next(i for i, s in enumerate(steps) if s == step)


def _agent_steps(doc: dict | None = None) -> list[dict]:
    return [s for s in _steps(doc) if str(s.get("uses", "")).startswith(AGENT_USES)]


LIVE = {"inputs.shadow": False, "inputs.model": ""}


def _shadow(model: str = SHADOW_MODEL) -> dict:
    return {"inputs.shadow": True, "inputs.model": model}


def _gate(step: dict, known: dict, **kw):
    return _Eval(known, **kw)(step.get("if"))


def _render(text, known: dict) -> str:
    return qa._render(text, known)


# ── the job as it stood on main before this card (16becdd2) ─────────────────
#
# (name, or `uses` for the two unnamed checkouts) and the step's `if:`.
PRE_CHANGE_STEPS = [
    ('Mint bot token', None),
    ('actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1', None),
    ('actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1', None),
    ('Hide pipeline checkout from product git', None),
    ('Mint pool probe token (2)', "${{ env.BUREAU_APP_ID_2 != '' }}"),
    ('Mint pool probe token (3)', "${{ env.BUREAU_APP_ID_3 != '' }}"),
    ('Mint pool probe token (4)', "${{ env.BUREAU_APP_ID_4 != '' }}"),
    ('Select dispatch-pool app', None),
    ('Mint worker token (selected pool app)', None),
    ('Product environment setup (optional)', None),
    ('Mint the model-home read token', None),
    ('Select model', None),
    ('Assemble agent context', None),
    ('Sanitize untrusted card text', None),
    ('Record the model attempt', None),
    ("Return from Green Light on the CEO's answer", None),
    ("Select the read-only proof identity's pool app", None),
    ('Mint the read-only proof identity', None),
    ('Mint the read-only proof identity without variables', "steps.reader.outcome != 'success'"),
    ('Hand the read-only proof identity to the agent', None),
    ('Record the read-only proof identity', None),
    # DRE-9836: the sandbox read from its declaration, before the staging gate.
    ("Read the proof's declared sandbox", None),
    # DRE-9733: a proof's setup staged on the sandbox by the staging identity.
    ("Check the proof's staging block", None),
    ("Mint the proof's staging identity", "steps.stage_gate.outputs.stage == 'true'"),
    ("Stage the proof's setup on the sandbox", "steps.stage_gate.outputs.stage == 'true'"),
    ('Read whether the caller provides a proof role', None),
    ("Assume the caller's proof identity", "steps.proof_role.outputs.provided == 'true'"),
    ("Record the caller's proof identity", None),
    ('Read the local-run declaration', None),
    ("Resolve the consumer's node for the local run", "steps.local_decl.outputs.declared == 'true' && steps.local_decl.outputs.node_dir != ''"),
    ("Set up the consumer's node for the local run", "steps.local_decl.outputs.declared == 'true' && steps.local_decl.outputs.node_dir != '' && steps.local_node.outputs.setup == 'true'"),
    # DRE-9467: the consumer's Python for the local run's `setup` and `start`.
    ("Resolve the consumer's Python for the local run", "steps.local_decl.outputs.declared == 'true' && steps.local_decl.outputs.python_dir != ''"),
    ("Set up the consumer's Python for the local run", "steps.local_decl.outputs.declared == 'true' && steps.local_decl.outputs.python_dir != '' && steps.local_python.outputs.version != ''"),
    ('Stand up a local run of the released commit', "steps.local_decl.outputs.declared == 'true' || steps.local_decl.outcome == 'failure'"),
    ('Install Claude Code (asserted)', None),
    # DRE-9253: the read token broker for the agent sessions' door reads.
    ('Read token broker — start it for the agent sessions', "steps.install_claude.outcome == 'success'"),
    ('Set the git identity every proof run commits as', None),
    # DRE-8168: the name guard, written as a pre-push hook before the agent.
    ('Install the name guard', None),
    # DRE-8259: the record file's blob as the run found it, read before the agent.
    ('Read the record as the run found it', None),
    ('Implement proof card', "steps.install_claude.outcome == 'success'"),
    ('Retry decision (attempt 1)', 'always()'),
    ('Back off before the agent retry (attempt 1)', "always() && steps.install_claude.outcome == 'success' && steps.retry1.outputs.retry == 'true'"),
    ('Implement proof card (retry 1)', "always() && steps.install_claude.outcome == 'success' && steps.retry1.outputs.retry == 'true'"),
    ('Retry decision (attempt 2)', 'always()'),
    ('Back off before the agent retry (attempt 2)', "always() && steps.install_claude.outcome == 'success' && steps.retry2.outputs.retry == 'true'"),
    ('Implement proof card (retry 2)', "always() && steps.install_claude.outcome == 'success' && steps.retry2.outputs.retry == 'true'"),
    # DRE-9733: the staging identity's cleanup, with a fresh mint.
    ("Mint the proof's staging identity for the cleanup", "always() && steps.stage_gate.outputs.stage == 'true'"),
    ("Clean up the proof's setup on the sandbox", "always() && steps.stage_gate.outputs.stage == 'true'"),
    # DRE-9253: the sessions' read lines printed, and the broker stopped.
    ("Read token broker — print the sessions' read lines, and stop", 'always()'),
    ('Resolve agent step result', 'always()'),
    ("Keep the run's Claude usage reading", 'always()'),
    ('Upload the usage reading', "always() && steps.usage.outputs.path != ''"),
    ("Keep the run's death-cause receipt", 'always()'),
    ('Upload the death-cause receipt', "always() && steps.death.outputs.path != ''"),
    ("Keep the run's working log", 'always()'),
    ('Mint fresh push token', 'always()'),
    ('Mint rescue retry token', 'always()'),
    ('Push rescue', 'always()'),
    ('Upload rescued work', "always() && steps.rescue.outputs.patch != ''"),
    # DRE-8441: the record pull request opens only when the record can merge.
    ('Open the record pull request only when it can merge', 'always()'),
    # DRE-7813: the record pull request's body rebuilt from the record.
    ("Refresh the record pull request's body", 'always()'),
    ('Report proof result to Linear', 'always()'),
    ('Stop the local run', 'always()'),
    # DRE-13670: a missing screen, or a canceled or skipped reading, ends red.
    ('Read whether the card asks for a screen', 'always()'),
    ('Fail if the proof saw no screen or never finished its reading', 'always()'),
    ('Fail if the agent step failed', "always() && steps.claude_result.outputs.outcome == 'failure'"),
]

PRE_CHANGE_JOB_NAME = "bureau-card: ${{ github.event.client_payload.identifier }}"

# The Select model step's `run:` on main at 16becdd2, byte for byte. DRE-9758
# moved it for its added `EFFORT_SWEEP_CARD` env entry and the `--card`
# argument built from it (`EFFORT_SWEEP_ARG`); nothing else in the step
# changed
# (tests/test_effort_sweep_wiring.py). Any other edit still fails here.
PRE_CHANGE_SELECT_RUN = '''\
WHY_FILE="$RUNNER_TEMP/model-why.txt"
EFFORT_FILE="$RUNNER_TEMP/model-effort.txt"
EFFORT_SWEEP_ARG="${EFFORT_SWEEP_CARD:+--card $EFFORT_SWEEP_CARD}"
MODEL=$(python3 .bureau-pipeline/scripts/model_fallback.py select proof \\
  --repo "$GITHUB_REPOSITORY" \\
  --explain-file "$WHY_FILE" --effort-file "$EFFORT_FILE" $EFFORT_SWEEP_ARG)
WHY=$(cat "$WHY_FILE")
# DRE-4836: the effort level the CHOSEN model runs at, if it declares one.
EFFORT=$(cat "$EFFORT_FILE" 2>/dev/null || true)
echo "model=$MODEL" >> "$GITHUB_OUTPUT"
echo "effort_arg=${EFFORT:+--effort $EFFORT}" >> "$GITHUB_OUTPUT"
echo "why=$WHY" >> "$GITHUB_OUTPUT"
echo "selected model: $MODEL (role: proof)"
echo "$WHY" >> "$GITHUB_STEP_SUMMARY"
# Never silent: a run that did NOT get the top of its ladder says so.
case "$WHY" in DEGRADED*) echo "::warning::$WHY" ;; esac
'''

# Every agent attempt's `with:` and `env:` on main at 16becdd2 (the three
# were identical then, as tests/test_proof_task_workflow.py requires).
PRE_CHANGE_CLAUDE_ARGS = (
    '--max-turns 400\n'
    '--model ${{ steps.model.outputs.model }}\n'
    '${{ steps.model.outputs.effort_arg }}\n'
    '--allowedTools "Bash,Edit,Write,Read,Glob,Grep,WebSearch,WebFetch"\n')
PRE_CHANGE_GITHUB_TOKEN = "${{ steps.worker.outputs.token }}"
PRE_CHANGE_WITH_REST = {
    "path_to_claude_code_executable": "${{ steps.install_claude.outputs.executable }}",
    "anthropic_api_key": "${{ vars.CLAUDE_AUTH_MODE != 'subscription' && secrets.ANTHROPIC_API_KEY || '' }}",
    "claude_code_oauth_token": "${{ vars.CLAUDE_AUTH_MODE == 'subscription' && secrets.CLAUDE_CODE_OAUTH_TOKEN || '' }}",
    "allowed_bots": "agent-bureau-bot,agent-bureau-bot-2,agent-bureau-bot-3,agent-bureau-bot-4,github-actions",
}
PRE_CHANGE_AGENT_ENV = {
    "LINEAR_API_KEY": "${{ vars.LINEAR_AGENT_BUCKET == 'planner' && secrets.LINEAR_PLANNER_KEY || secrets.LINEAR_API_KEY }}",
    "LINEAR_API_KEY_FALLBACK": "${{ secrets.LINEAR_API_KEY }}",
    "GH_READ_TOKEN": "${{ steps.readtoken.outputs.token }}",
    "PROOF_LINEAR_REQUESTS": "40",
    "PROOF_LOCAL_STATUS": "${{ steps.local.outputs.status || 'none' }}",
    "PROOF_LOCAL_NOTE": "${{ steps.local.outputs.note }}",
    "PROOF_LOCAL_URL": "${{ steps.local.outputs.url }}",
    "PROOF_LOCAL_COMMIT": "${{ steps.local.outputs.commit }}",
    "PROOF_LOCAL_TAG": "${{ steps.local.outputs.tag }}",
    "PROOF_PYTHON": "${{ steps.local.outputs.python || '' }}",
    "PROOF_LOGIN_FILE": "${{ runner.temp }}/proof-login.json",
    "PROOF_SESSION_SECONDS": "${{ vars.PROOF_ROLE_DURATION_SECONDS || '3600' }}",
    # DRE-8258: background tasks off, so a live run never ends its turn on one.
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    # DRE-9253: the session's door reads through the read token broker, and
    # its read lines to a file the job prints.
    "BUREAU_READ_TOKEN_BROKER": "${{ steps.read_broker.outputs.url }}",
    "BUREAU_READ_TOKEN_BROKER_SECRET": "${{ steps.read_broker.outputs.secret }}",
    "BUREAU_READ_LINES_FILE": "${{ runner.temp }}/agent-read-lines.log",
}

# PRE_CHANGE_PROMPT — the agent's prompt on main at 16becdd2, byte for byte,
# re-taken by DRE-8441 with step 3 pushing and never opening a pull request. It
# lives in a fixture, not here: it names the agent's fixed escalation path,
# which no test source may name outside an assertion (test_agent_notes_dir.py).
PRE_CHANGE_PROMPT = (TESTS / "fixtures" / "proof-task-prompt-16becdd2.txt").read_text(encoding="utf-8")


# ── 1. the contract ─────────────────────────────────────────────────────────


class InputsContractTest(unittest.TestCase):
    def test_shadow_and_model_are_declared_as_the_contract_states(self):
        inputs = _on(_doc())["workflow_call"]["inputs"]
        for name, (kind, default) in {"shadow": ("boolean", False),
                                      "model": ("string", "")}.items():
            with self.subTest(input=name):
                self.assertIn(name, inputs)
                self.assertEqual(inputs[name].get("type"), kind)
                self.assertIs(inputs[name].get("required"), False)
                self.assertIn("default", inputs[name])
                self.assertEqual(inputs[name]["default"], default)
                self.assertIs(type(inputs[name]["default"]), type(default))

    def test_proof_task_stays_workflow_call_only(self):
        self.assertEqual(set(_on(_doc())), {"workflow_call"})


# ── 2. neither input set: the job main ran before this card ────────────────


def _strip_shadow(cond):
    """A live gate with the shadow guard taken off: `&& !inputs.shadow`, or a
    gate that is the guard alone (with `shadow` false, `&& true`)."""
    if cond is None:
        return None
    text = str(cond).strip()
    if re.fullmatch(r"(?:\$\{\{\s*)?!inputs\.shadow(?:\s*\}\})?", text):
        return None
    return re.sub(r"\s*&&\s*!inputs\.shadow\b", "", text)


def _live_running_steps(doc: dict | None = None) -> list[dict]:
    """The steps a run with neither input set can reach: every step whose
    gate is not KNOWN false once the two inputs read their defaults."""
    return [s for s in _steps(doc) if _truth(_gate(s, LIVE)) is not False]


# The prompt as a live run renders it: the shadow instructions' output is
# empty, because the step that writes it is skipped. The card fence's
# per-run tags (DRE-9848) are empty too while config/untrusted-tags.json
# names no start date — the sanitizer writes "" for both — so the prompt a
# live run gets is still main's, byte for byte.
LIVE_PROMPT = dict(LIVE, **{"steps.shadow_prompt.outputs.text": "",
                            "steps.card.outputs.tag_open": "",
                            "steps.card.outputs.tag_close": ""})


class LiveRunUnchangedTest(unittest.TestCase):
    def test_the_steps_that_run_and_their_conditions_match_main(self):
        running = [(_key(s), s.get("if")) for s in _live_running_steps()]
        self.assertEqual([k for k, _ in running], [k for k, _ in PRE_CHANGE_STEPS],
                         "the steps a live proof run runs are not main's")
        for (key, cond), (_, before) in zip(running, PRE_CHANGE_STEPS):
            with self.subTest(step=key):
                # A shadow guard is the only thing allowed onto a live gate.
                self.assertEqual(_strip_shadow(cond), before)

    def test_every_added_step_is_unreachable_with_neither_input_set(self):
        before = {k for k, _ in PRE_CHANGE_STEPS}
        added = [s for s in _steps() if _key(s) not in before]
        self.assertTrue(added, "the shadow steps are missing")
        for s in added:
            with self.subTest(step=_key(s)):
                self.assertIs(_truth(_gate(s, LIVE)), False)

    def test_the_job_is_named_bureau_card(self):
        self.assertEqual(_render(_job()["name"], LIVE), _render(PRE_CHANGE_JOB_NAME, LIVE))
        named = dict(LIVE, **{"github.event.client_payload.identifier": CARD})
        self.assertEqual(_render(_job()["name"], named), f"bureau-card: {CARD}")

    def test_the_select_model_command_is_unchanged(self):
        step = _step(id="model")
        self.assertEqual(step["run"], PRE_CHANGE_SELECT_RUN)
        self.assertIsNone(step.get("if"))

    def test_every_agent_attempt_runs_the_selected_model(self):
        agents = _agent_steps()
        self.assertEqual(len(agents), 3)
        for step in agents:
            with self.subTest(step=step["id"]):
                self.assertEqual(_render(step["with"]["claude_args"], LIVE),
                                 _render(PRE_CHANGE_CLAUDE_ARGS, LIVE))
                m = re.search(r"--model (\$\{\{.*?\}\})", step["with"]["claude_args"])
                live = _Eval(LIVE)(m.group(1))
                self.assertIsInstance(live, Sym)
                self.assertEqual(live.name, "steps.model.outputs.model")

    def test_every_agent_attempt_gets_the_prompt_main_gave_it(self):
        self.assertIsInstance(PRE_CHANGE_PROMPT, str)
        for step in _agent_steps():
            with self.subTest(step=step["id"]):
                self.assertEqual(_render(step["with"]["prompt"], LIVE_PROMPT),
                                 _render(PRE_CHANGE_PROMPT, LIVE_PROMPT))

    def test_every_agent_attempt_holds_the_worker_token_and_mains_inputs(self):
        for step in _agent_steps():
            with self.subTest(step=step["id"]):
                w = step["with"]
                self.assertEqual(_render(w["github_token"], LIVE),
                                 _render(PRE_CHANGE_GITHUB_TOKEN, LIVE))
                rest = {k: v for k, v in w.items()
                        if k not in ("claude_args", "prompt", "github_token")}
                self.assertEqual(rest, PRE_CHANGE_WITH_REST)

    def test_every_agent_attempt_holds_mains_env_and_the_switch_off(self):
        for step in _agent_steps():
            with self.subTest(step=step["id"]):
                env = dict(step.get("env") or {})
                switch = env.pop(linear_ops.READ_ONLY_ENV, None)
                self.assertEqual(env, PRE_CHANGE_AGENT_ENV)
                self.assertIsNotNone(switch)
                off = _render(switch, LIVE)
                self.assertEqual(off, "")
                # Empty is off: a live run's Linear writes go out as before.
                with unittest.mock.patch.dict(os.environ, {linear_ops.READ_ONLY_ENV: off}):
                    linear_ops._refuse_a_write_when_read_only(
                        'mutation { commentCreate(input: {}) { success } }')


# ── 3. the shadow's own name, model, token, switch and prompt ───────────────


class ShadowJobNameTest(unittest.TestCase):
    def test_the_job_is_named_bureau_shadow(self):
        named = dict(_shadow(), **{"github.event.client_payload.identifier": CARD})
        self.assertEqual(_render(_job()["name"], named), f"bureau-shadow: {CARD}")

    def test_no_reader_of_the_cards_own_run_reads_the_shadow_as_one(self):
        shadow = _render(_job()["name"], dict(
            _shadow(), **{"github.event.client_payload.identifier": CARD}))
        live = _render(_job()["name"], dict(
            LIVE, **{"github.event.client_payload.identifier": CARD}))
        # The live name is read as the card's run — the readers work at all.
        self.assertTrue(dedupe_dispatch.job_names_this_card([live], CARD))
        self.assertEqual(medic_retry.card_from_log(f"{live}\tSet up job\tok\n"), CARD)
        # The shadow's is read by none of them.
        self.assertFalse(dedupe_dispatch.job_names_this_card([shadow], CARD))
        self.assertIsNone(medic_retry.card_from_log(f"{shadow}\tSet up job\tok\n"))


class ShadowAgentTest(unittest.TestCase):
    def test_every_attempt_runs_on_the_model_the_check_handed_on(self):
        checked = dict(_shadow(), **{
            "steps.shadow_model.outputs.model": "the-checked-model",
            "steps.shadow_model.outputs.effort_arg": "--effort high",
            "steps.model.outputs.model": "the-selected-model",
            "steps.model.outputs.effort_arg": "--effort low"})
        for step in _agent_steps():
            with self.subTest(step=step["id"]):
                args = step["with"]["claude_args"]
                self.assertNotRegex(args, r"--model\s+claude-")
                rendered = _render(args, checked)
                self.assertIn("--model the-checked-model\n--effort high\n", rendered)
                self.assertNotIn("the-selected-model", rendered)
                self.assertNotIn("--effort low", rendered)

    # upload_agent_log.py stamps --effort onto the log object as the only
    # record of the effort the agent ran at, so the shadow's log must carry
    # the checked model's effort and a live run's the selected model's.
    def test_the_working_log_records_the_effort_the_agent_ran_at(self):
        efforts = {"steps.shadow_model.outputs.effort_arg": "--effort high",
                   "steps.model.outputs.effort_arg": "--effort low"}
        arg = _step(name="Keep the run's working log")["env"]["EFFORT_ARG"]
        self.assertEqual(_render(arg, dict(_shadow(), **efforts)), "--effort high")
        self.assertEqual(_render(arg, dict(LIVE, **efforts)), "--effort low")

    def test_every_attempt_holds_the_linear_switch_on(self):
        for step in _agent_steps():
            with self.subTest(step=step["id"]):
                env = step.get("env") or {}
                self.assertEqual(_render(env.get(linear_ops.READ_ONLY_ENV, ""), _shadow()), "1")
                # The key stays: a shadow reads the card the way the real run does.
                self.assertIn("LINEAR_API_KEY", env)

    def test_every_attempt_holds_a_token_minted_read_only(self):
        mint = _step(id="shadow_token")
        self.assertTrue(mint["uses"].startswith(APP_TOKEN))
        perms = {k: v for k, v in mint["with"].items() if k.startswith("permission-")}
        self.assertEqual(perms, {"permission-contents": "read",
                                 "permission-pull-requests": "read"})
        # A refused mint stops the run: a shadow never falls back to a token
        # that can write.
        self.assertNotIn("continue-on-error", mint)
        self.assertIs(_truth(_gate(mint, _shadow())), True)
        self.assertIs(_truth(_gate(mint, LIVE)), False)
        first = min(_index(s) for s in _agent_steps())
        self.assertLess(_index(mint), first)
        for step in _agent_steps():
            with self.subTest(step=step["id"]):
                token = step["with"]["github_token"]
                got = _Eval(_shadow())(re.fullmatch(r"\s*(\$\{\{.*\}\})\s*", token).group(1))
                self.assertIsInstance(got, Sym)
                self.assertEqual(got.name, "steps.shadow_token.outputs.token")
                # An empty read-only token is never replaced by the worker's.
                empty = dict(_shadow(), **{"steps.shadow_token.outputs.token": ""})
                self.assertEqual(_render(token, empty), "")

    def test_the_name_guards_hook_holds_no_write_token_in_a_shadow(self):
        # DRE-8168: the hook is written before the agent, where the shadow's
        # agent can read it, so a shadow bakes no token — never the worker's.
        token = _step(name="Install the name guard")["env"]["GH_TOKEN"]
        known = dict(_shadow(), **{"steps.worker.outputs.token": "ghs_worker"})
        self.assertEqual(_render(token, known), "")
        live = dict(LIVE, **{"steps.worker.outputs.token": "ghs_worker"})
        self.assertEqual(_render(token, live), "ghs_worker")

    def test_the_read_only_token_comes_from_the_workers_pool_app(self):
        mint, worker = _step(id="shadow_token"), _step(id="worker")
        for k in ("app-id", "private-key"):
            self.assertEqual(mint["with"][k], worker["with"][k])

    def _shadow_prompt(self) -> str:
        step = _step(id="shadow_prompt")
        self.assertIs(_truth(_gate(step, _shadow())), True)
        self.assertIs(_truth(_gate(step, LIVE)), False)
        self.assertNotIn("${{", step["run"])
        with tempfile.TemporaryDirectory() as td:
            res, out = _run_step(step, Path(td), _shadow())
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        text = out.get("text", "")
        self.assertTrue(text.strip())
        return text

    def test_the_shadow_prompt_says_observe_write_the_one_file_and_nothing_else(self):
        text = " ".join(self._shadow_prompt().split())
        for phrase in ("`**Files:**`", "linear_ops.py", "spoken_thread.py",
                       "Never send a request to Linear any other way",
                       "no `⏳` heartbeats", "no actor marker",
                       "no /tmp/agent-escalation.txt", "no branch", "no commit",
                       "no push", "no pull request", SHADOW_MODEL,
                       "a guard on those two commands, not a lock on Linear"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_every_attempt_carries_the_shadow_prompt(self):
        text = self._shadow_prompt()
        known = dict(_shadow(), **{"steps.shadow_prompt.outputs.text": text})
        for step in _agent_steps():
            with self.subTest(step=step["id"]):
                self.assertIn("${{ steps.shadow_prompt.outputs.text }}", step["with"]["prompt"])
                rendered = _render(step["with"]["prompt"], known)
                self.assertIn(text, rendered)
                # Before the process it overrides, so it is read first.
                self.assertLess(rendered.index(text), rendered.index("Process (mandatory):"))


# ── running a step's `run:` block ───────────────────────────────────────────


def _outputs(path: Path) -> dict:
    """GITHUB_OUTPUT read back, heredoc values included."""
    out, lines, i = {}, path.read_text().splitlines(), 0
    while i < len(lines):
        m = re.match(r"^([A-Za-z_][\w-]*)<<(\S+)$", lines[i])
        if m:
            end = lines.index(m.group(2), i + 1)
            out[m.group(1)] = "\n".join(lines[i + 1:end])
            i = end + 1
            continue
        if "=" in lines[i]:
            k, v = lines[i].split("=", 1)
            out[k] = v
        i += 1
    return out


# What a dispatched proof run's context holds, unless a test says otherwise.
RUN_CONTEXT = {
    "github.event.client_payload.identifier": CARD,
    "github.event.client_payload.dispatched_at": DISPATCHED_AT,
    "github.run_id": RUN_ID,
    "github.server_url": "https://github.com",
    "github.repository": REPO,
}


def _run_step(step: dict, cwd: Path, known: dict, env: dict | None = None):
    """Runs a step's block as Actions would, in `cwd`, with `.bureau-pipeline`
    there pointing at this checkout. Returns the process and its outputs."""
    pipeline = cwd / ".bureau-pipeline"
    if not pipeline.exists():
        pipeline.symlink_to(ROOT)
    out = cwd.parent / f"{cwd.name}-github-output"
    out.write_text("")
    known = dict(RUN_CONTEXT, **known)
    script = _render(step["run"], known)
    leftover = re.findall(r"<(?:[\w-]+(?:\.[\w-]+)+|\?|\w+\(\))>", script)
    assert not leftover, f"unresolved expressions in the block: {leftover}"
    full_env = {"PATH": os.environ["PATH"], "HOME": str(cwd.parent),
                "GITHUB_OUTPUT": str(out),
                "GITHUB_STEP_SUMMARY": str(cwd.parent / "summary"),
                "RUNNER_TEMP": str(cwd.parent)}
    for k, v in (step.get("env") or {}).items():
        rendered = _render(v, known)
        assert not re.search(r"<[\w.-]+>", rendered), f"{k} unresolved: {rendered}"
        full_env[k] = rendered
    full_env.update(env or {})
    res = subprocess.run(["bash", "-e", "-c", script], cwd=cwd, env=full_env,
                         capture_output=True, text=True, timeout=120)
    return res, _outputs(out)


# ── 4. a bad request is refused before any agent step ──────────────────────


def _refusers() -> list[dict]:
    return [_step(id="shadow_shape"), _step(id="shadow_model")]


def _walk_after_failure(failed: dict, known: dict, doc: dict | None = None) -> list[dict]:
    """The steps that still run once `failed` fails: Actions skips every
    later step whose `if:` holds no status function, and evaluates the rest
    with every skipped step's outputs empty and the failed step's outcome
    `failure`."""
    steps = _steps(doc)
    at = _index(failed, steps)
    known = dict(known)
    if failed.get("id"):
        known[f"steps.{failed['id']}.outcome"] = "failure"
        known[f"steps.{failed['id']}.conclusion"] = "failure"
    skipped = {s.get("id") for s in steps[at + 1:] if s.get("id")}
    ran = []
    for s in steps[at + 1:]:
        cond = str(s.get("if") or "")
        if not re.search(r"\b(always|failure)\(\)", cond):
            continue
        if _truth(_Eval(known, skipped, failed=True)(cond)) is not False:
            ran.append(s)
            skipped.discard(s.get("id"))
    return ran


class RefusalTest(unittest.TestCase):
    def _refused(self, known: dict) -> dict:
        """Runs the refusing steps in order and returns the one that failed."""
        for step in _refusers():
            if _truth(_gate(step, known)) is False:
                continue
            with tempfile.TemporaryDirectory() as td:
                work = Path(td) / "work"
                work.mkdir()
                res, _ = _run_step(step, work, known)
            if res.returncode != 0:
                self.said = res.stdout + res.stderr
                self.assertIn("::error::", self.said)
                return step
        self.fail(f"nothing refused {known}")

    def _assert_refused_before_any_agent(self, known: dict) -> dict:
        step = self._refused(known)
        first_agent = min(_index(s) for s in _agent_steps())
        self.assertLess(_index(step), first_agent)
        self.assertLess(_index(step), _index(_step(id="install_claude")))
        still = [_key(s) for s in _walk_after_failure(step, known)]
        for agent in _agent_steps():
            self.assertNotIn(_key(agent), still, "an agent step still runs after the refusal")
        if known["inputs.shadow"]:
            for writer in _writers():
                self.assertNotIn(_key(writer), still, "a shadow refusal still writes")
        return step

    def test_a_shadow_with_no_model_is_refused(self):
        step = self._assert_refused_before_any_agent(_shadow(""))
        self.assertEqual(step.get("id"), "shadow_shape")
        self.assertIn("model", self.said)

    def test_a_proof_run_on_a_named_model_is_refused(self):
        step = self._assert_refused_before_any_agent(dict(LIVE, **{"inputs.model": SHADOW_MODEL}))
        self.assertEqual(step.get("id"), "shadow_shape")
        self.assertIn("shadow", self.said)

    def test_a_shadow_model_with_no_declared_price_is_refused(self):
        prices = yaml.safe_load((ROOT / "config" / "model-prices.yaml").read_text())["prices"]
        unpriced = "claude-nobody-priced-this-1"
        self.assertNotIn(unpriced, prices)
        step = self._assert_refused_before_any_agent(_shadow(unpriced))
        self.assertEqual(step.get("id"), "shadow_model")
        self.assertIn("no declared price", self.said)

    def test_a_retired_or_excluded_model_is_refused(self):
        models = yaml.safe_load((ROOT / "config" / "models.yaml").read_text())
        prices = yaml.safe_load((ROOT / "config" / "model-prices.yaml").read_text())["prices"]
        named = 0
        for block in ("excluded", "retired"):
            for entry in models.get(block) or []:
                with self.subTest(block=block, model=entry["model"]):
                    step = self._assert_refused_before_any_agent(_shadow(entry["model"]))
                    self.assertEqual(step.get("id"), "shadow_model")
                    # An unpriced one is refused on its price first.
                    if entry["model"] in prices:
                        self.assertIn(block, self.said)
                        named += 1
        # At least one is priced, so the out-of-use refusal itself is run.
        self.assertGreater(named, 0)

    def test_a_model_that_is_not_a_model_id_is_refused(self):
        for model in ("Claude Sonnet", "claude-sonnet-5-5; rm -rf /", "-x"):
            with self.subTest(model=model):
                step = self._assert_refused_before_any_agent(_shadow(model))
                self.assertEqual(step.get("id"), "shadow_shape")

    def test_a_good_request_passes_and_names_the_models_effort(self):
        models = yaml.safe_load((ROOT / "config" / "models.yaml").read_text())
        model, level = next(iter((models.get("effort") or {}).items()))
        known = _shadow(model)
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / "work"
            work.mkdir()
            for step in _refusers():
                res, out = _run_step(step, work, known)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(out.get("model"), model)
        self.assertEqual(out.get("effort_arg"), f"--effort {level}")

    def test_the_refusers_do_not_run_on_a_live_proof_run(self):
        for step in _refusers():
            self.assertIs(_truth(_gate(step, LIVE)), False)

    def test_the_shape_check_is_the_first_step(self):
        self.assertEqual(_steps()[0], _refusers()[0])

    def test_the_model_check_reads_the_pipeline_checkout(self):
        step = _step(id="shadow_model")
        checkout = next(s for s in _steps() if (s.get("with") or {}).get("path") == ".bureau-pipeline")
        self.assertGreater(_index(step), _index(checkout))


# ── 5. no writing step can run in shadow mode ───────────────────────────────

#: The `linear_ops.py` subcommands that only read. Every OTHER subcommand in
#: its command table is a write — so a subcommand added later is a writer
#: until it is named here.
LINEAR_READS = {
    "find-open", "find-open-prefix", "children", "state-of", "count-comments",
    "dump-comments", "description", "child-descriptions", "children-json",
    "children-detail", "epics-in-flight",
}


def _linear_ops_commands() -> set[str]:
    """The subcommand names in `linear_ops.py`'s `__main__` command table."""
    tree = ast.parse((ROOT / "scripts" / "linear_ops.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict) and node.keys and all(
                isinstance(k, ast.Constant) and isinstance(k.value, str) for k in node.keys):
            names = {k.value for k in node.keys}
            if {"comment", "advance", "state-of"} <= names:
                return names
    raise AssertionError("linear_ops.py has no command table")


def _linear_writes() -> set[str]:
    return _linear_ops_commands() - LINEAR_READS


def _writer_pattern() -> re.Pattern:
    writes = "|".join(re.escape(c) for c in sorted(_linear_writes(), key=len, reverse=True))
    return re.compile(rf"""
        linear_ops\.py["']?\s+(?:"[^"\n]*"\s+)?(?:{writes})(?![\w-])
      | report_proof_result\.sh
      | \bgit\s+(?:-[Cc]\s+\S+\s+)*push\b
      | \bgh\s+pr\s+create\b
      | proof_shadow\.py["']?\s+push\b
      | push_rescue\.py
      | proof_record_pr\.py["']?\s+(?:decide|sweep)\b
    """, re.X)


_GH_API_WRITE = re.compile(
    r"\bgh\s+api\b[^\n]*(?:(?:-X\s*|--method[\s=]+)(?:POST|PATCH|PUT|DELETE)\b"
    r"|\s(?:-f|-F|--field|--raw-field|--input)\s)", re.I)

SHADOW_PUSH = "Push the shadow record"
#: The step that opens, reopens or closes the record's pull request (DRE-8441).
DECIDE_STEP = "Open the record pull request only when it can merge"


def _writers(doc: dict | None = None) -> list[dict]:
    """Every step whose `run:` writes to GitHub or Linear, found by what it
    calls — the shell `step_shell.py move` took out of the file included."""
    import step_shell
    pattern = _writer_pattern()
    out = []
    for s in _steps(doc):
        if not s.get("run"):
            continue
        run = step_shell.step_shell(s)
        flat = re.sub(r"\\\n\s*", " ", run)
        if pattern.search(flat) or _GH_API_WRITE.search(flat):
            out.append(s)
    return out


def _shadow_contexts() -> list[dict]:
    """The shadow run in every state its gates can read: the job green or
    red, and the model check passed (anything else is refused, section 4)."""
    known = dict(_shadow(), **{"steps.shadow_model.outcome": "success"})
    return [{"known": known, "failed": False}, {"known": known, "failed": True},
            {"known": _shadow(), "failed": None}]


def shadow_write_violations(doc: dict) -> list[str]:
    """Why a writing step can run where it must not: any writer but
    `Push the shadow record` that a shadow run can reach, and that one step
    wherever a live run can reach it."""
    found = []
    for s in _writers(doc):
        if _key(s) == SHADOW_PUSH:
            if _truth(_gate(s, LIVE)) is not False:
                found.append(f"{SHADOW_PUSH} can run in a live proof run: {s.get('if')}")
            continue
        for ctx in _shadow_contexts():
            if _truth(_Eval(ctx["known"], failed=ctx["failed"])(s.get("if"))) is not False:
                found.append(f"{_key(s)} can run in shadow mode: {s.get('if')}")
                break
    return found


PLANTED = {
    "a Linear comment": 'python3 .bureau-pipeline/scripts/linear_ops.py comment "$CARD" "hello"',
    "a Linear lane move": 'python3 .bureau-pipeline/scripts/linear_ops.py advance "$CARD" "In Review" "Hand-work"',
    "an actor marker": 'python3 .bureau-pipeline/scripts/linear_ops.py actor "$CARD" proof',
    "the result script": "bash .bureau-pipeline/scripts/report_proof_result.sh",
    "a git push": "git push origin HEAD:refs/heads/agent/DRE-1-x",
    "a pull request": 'gh pr create --title t --body b',
    "a shadow push": "python3 .bureau-pipeline/scripts/proof_shadow.py push --card X",
    "a gh api POST": "gh api -X POST repos/o/r/issues/1/comments -f body=x",
    "a gh api field": "gh api repos/o/r/issues/1/labels -f labels[]=x",
    "a push rescue": "python3 .bureau-pipeline/scripts/push_rescue.py rescue --card X",
    "a record pull request": 'python3 .bureau-pipeline/scripts/proof_record_pr.py decide --card "$CARD"',
}


class ShadowWritesNothingButItsBranchTest(unittest.TestCase):
    def test_the_linear_reads_are_all_real_subcommands(self):
        # A read renamed in linear_ops.py must not quietly drop out of the
        # list and leave a write unclassified.
        self.assertLessEqual(LINEAR_READS, _linear_ops_commands())
        for write in ("comment", "advance", "actor", "proof-observed",
                      "proof-waiting", "state", "add-label"):
            self.assertIn(write, _linear_writes())

    def test_discovery_finds_todays_writers(self):
        found = {_key(s) for s in _writers()}
        for name in ("Record the model attempt",
                     "Return from Green Light on the CEO's answer",
                     "Push rescue",
                     DECIDE_STEP,
                     "Report proof result to Linear",
                     SHADOW_PUSH):
            self.assertIn(name, found)
        # A read is not a write.
        self.assertNotIn("Assemble agent context", found)

    def test_no_writer_can_run_where_it_must_not(self):
        self.assertEqual(shadow_write_violations(_doc()), [])

    def test_a_planted_unguarded_writer_turns_the_check_red(self):
        for what, run in PLANTED.items():
            for cond in (None, "always()", "always() && !cancelled()"):
                with self.subTest(writer=what, cond=cond):
                    doc = copy.deepcopy(_doc())
                    planted = {"name": f"Planted: {what}", "run": run,
                               "env": {"CARD": "${{ github.event.client_payload.identifier }}"}}
                    if cond:
                        planted["if"] = cond
                    steps = _steps(doc)
                    steps.insert(_index(_step(id="claude_result"), steps) + 1, planted)
                    found = shadow_write_violations(doc)
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(f"Planted: {what}", found[0])

    def test_a_shadow_guard_dropped_from_a_real_writer_turns_the_check_red(self):
        for name in ("Report proof result to Linear", "Push rescue",
                     DECIDE_STEP, "Record the model attempt"):
            with self.subTest(step=name):
                doc = copy.deepcopy(_doc())
                step = next(s for s in _steps(doc) if s.get("name") == name)
                step["if"] = _strip_shadow(step.get("if"))
                if step["if"] is None:
                    del step["if"]
                self.assertTrue(shadow_write_violations(doc))

    def test_the_shadow_push_planted_into_a_live_run_turns_the_check_red(self):
        doc = copy.deepcopy(_doc())
        step = next(s for s in _steps(doc) if s.get("name") == SHADOW_PUSH)
        step["if"] = "always() && steps.shadow_model.outcome != 'failure'"
        self.assertTrue(shadow_write_violations(doc))

    def test_the_measurements_keep_running_in_shadow(self):
        for name in ("Keep the run's Claude usage reading",
                     "Keep the run's death-cause receipt",
                     "Keep the run's working log",
                     "Stop the local run"):
            with self.subTest(step=name):
                self.assertIsNot(_truth(_gate(_step(name=name), _shadow())), False)


# ── 6. the one writer: Push the shadow record ───────────────────────────────


def _after_the_agents(*, shadow_model: str = "success", attempts=("failure",) * 3,
                      failed: bool = True) -> bool | None:
    known = dict(_shadow(), **{"steps.shadow_model.outcome": shadow_model,
                               "steps.claude_result.outputs.outcome": attempts[-1]})
    for sid, outcome in zip(("claude", "claude_retry1", "claude_retry2"), attempts):
        known[f"steps.{sid}.outcome"] = outcome
    return _truth(_Eval(known, failed=failed)(_step(name=SHADOW_PUSH).get("if")))


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c",
         "init.defaultBranch=main", "-c", "protocol.file.allow=always", *args],
        cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class ShadowPushTest(unittest.TestCase):
    def test_it_runs_after_every_agent_attempt_and_their_resolution(self):
        step = _step(name=SHADOW_PUSH)
        for agent in _agent_steps():
            self.assertGreater(_index(step), _index(agent))
        self.assertGreater(_index(step), _index(_step(id="claude_result")))

    def test_it_runs_whatever_the_agent_did(self):
        self.assertIs(_after_the_agents(attempts=("failure", "failure", "failure")), True)
        self.assertIs(_after_the_agents(attempts=("success", "skipped", "skipped"),
                                        failed=False), True)
        self.assertIs(_after_the_agents(attempts=("skipped", "skipped", "skipped")), True)

    def test_it_is_skipped_when_the_model_check_refused_the_run(self):
        self.assertIs(_after_the_agents(shadow_model="failure"), False)
        self.assertIs(_after_the_agents(shadow_model="skipped"), False)
        for refuser in _refusers():
            with self.subTest(refused_by=refuser["id"]):
                self.assertNotIn(SHADOW_PUSH, [_key(s) for s in _walk_after_failure(refuser, _shadow())])

    def test_it_never_runs_in_a_live_proof_run(self):
        self.assertIs(_truth(_gate(_step(name=SHADOW_PUSH), LIVE)), False)

    def test_it_is_the_only_step_that_calls_the_shadow_push(self):
        callers = [_key(s) for s in _steps() if "proof_shadow.py" in str(s.get("run") or "")]
        self.assertEqual(callers, [SHADOW_PUSH])

    def test_it_pushes_with_the_worker_apps_token(self):
        env = _step(name=SHADOW_PUSH)["env"]
        self.assertEqual(env["PUSH_TOKEN"],
                         "${{ steps.pushtoken.outputs.token || steps.worker.outputs.token }}")
        # The fresh mint is the worker's own App, re-minted (DRE-3043).
        mint, worker = _step(id="pushtoken"), _step(id="worker")
        for k in ("app-id", "private-key"):
            self.assertEqual(mint["with"][k], worker["with"][k])
        self.assertLess(_index(mint), _index(_step(name=SHADOW_PUSH)))

    KNOWN = dict(_shadow(), **{
        "github.event.client_payload.identifier": CARD,
        "github.event.client_payload.dispatched_at": DISPATCHED_AT,
        "github.run_id": RUN_ID,
        "github.server_url": "https://github.com",
        "github.repository": REPO,
        "steps.shadow_model.outputs.model": SHADOW_MODEL,
        "steps.pushtoken.outputs.token": "ghs_fresh",
        "steps.worker.outputs.token": "ghs_worker",
        # The name guard's switch (DRE-8168), off as the repository holds it.
        "vars.NAME_GUARD_LIVE": "",
        # The keys the step reads the roster with (DRE-9802).
        "vars.LINEAR_AGENT_BUCKET": "",
        "secrets.LINEAR_API_KEY": "lin_api_synth",
        "secrets.LINEAR_PLANNER_KEY": "lin_api_synth_planner",
    })

    def _push(self, record: str | None):
        """Runs the step in a clone of a real repository and returns the
        sidecar on the branch it pushed, with the remote's branch names."""
        with tempfile.TemporaryDirectory() as raw:
            td = Path(raw)
            remote = td / "remote.git"
            _git(td, "init", "-q", "--bare", str(remote))
            seed = td / "seed"
            _git(td, "clone", "-q", str(remote), str(seed))
            (seed / "README.md").write_text("product\n")
            _git(seed, "add", "-A")
            _git(seed, "commit", "-q", "-m", "seed")
            _git(seed, "push", "-q", "origin", "HEAD:refs/heads/main")
            work = td / "work"
            _git(td, "clone", "-q", str(remote), str(work))
            if record:
                path = work / record
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("# the shadow's record\n")
            res, _ = _run_step(_step(name=SHADOW_PUSH), work, self.KNOWN)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            branches = _git(remote, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
            branch = f"proof-shadow/{CARD}-{RUN_ID}"
            sidecar = json.loads(_git(remote, "show", f"{branch}:{proof_shadow.SIDECAR}"))
            files = _git(remote, "ls-tree", "-r", "--name-only", branch).split()
            # Git is pointed at the token the step was handed, never the
            # credential the agent's action left behind.
            header = _git(work, "config", "--local", "--get-all",
                          "http.https://github.com/.extraheader")
            return sidecar, set(branches.split()), files, header

    def test_it_hands_proof_shadow_push_the_contracts_five_values(self):
        record = "docs/proof/dre-1234-record.md"
        sidecar, branches, files, header = self._push(record)
        self.assertEqual(branches, {"main", f"proof-shadow/{CARD}-{RUN_ID}"})
        self.assertEqual(sidecar, {
            "card": CARD,
            "model": SHADOW_MODEL,
            "run_url": f"https://github.com/{REPO}/actions/runs/{RUN_ID}",
            "dispatched_at": DISPATCHED_AT,
            "record_path": record,
        })
        self.assertIn(record, files)
        import push_rescue
        self.assertEqual(header, push_rescue.basic_auth_header("ghs_fresh"))

    def test_a_shadow_whose_agent_wrote_nothing_still_leaves_its_branch(self):
        sidecar, branches, _files, _header = self._push(None)
        self.assertIn(f"proof-shadow/{CARD}-{RUN_ID}", branches)
        self.assertIsNone(sidecar["record_path"])
        self.assertEqual(sidecar["card"], CARD)

    def test_the_values_come_from_the_run_and_the_payload(self):
        step = _step(name=SHADOW_PUSH)
        self.assertNotIn("${{", step["run"], "every value arrives through env")
        env = step["env"]
        self.assertEqual(env["CARD"], "${{ github.event.client_payload.identifier }}")
        self.assertEqual(env["RUN_ID"], "${{ github.run_id }}")
        self.assertEqual(env["MODEL"], "${{ steps.shadow_model.outputs.model }}")
        self.assertEqual(env["RUN_URL"],
                         "${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}")
        self.assertEqual(env["DISPATCHED_AT"], "${{ github.event.client_payload.dispatched_at }}")
        flat = re.sub(r"\\\n\s*", " ", step["run"])
        for flag, var in (("--card", "CARD"), ("--run-id", "RUN_ID"), ("--model", "MODEL"),
                          ("--run-url", "RUN_URL"), ("--dispatched-at", "DISPATCHED_AT")):
            self.assertIn(f'{flag} "${var}"', flat)


# ── 7. the comment above Select model ───────────────────────────────────────


class SelectModelCommentTest(unittest.TestCase):
    def test_it_names_the_proof_group_not_the_workhorse_ladder(self):
        lines = PROOF_TASK.read_text().splitlines()
        at = lines.index("      - name: Select model")
        comment = []
        for line in reversed(lines[:at]):
            if not line.strip().startswith("#"):
                break
            comment.insert(0, line)
        text = " ".join(" ".join(comment).replace("#", " ").split())
        self.assertIn("Proof group", text)
        self.assertNotIn("WORKHORSE", text.upper())



if __name__ == "__main__":
    unittest.main()
