"""Every agent workflow uploads its scrubbed working log (DRE-4269, epic DRE-4267).

The epic keeps every agent run's transcript for six months in our own storage,
and the runs that matter most are the ones that DIED — turn cap, 429, timeout.
So the step that does it runs `always()`, and it can never be allowed to fail
the agent's own run: a log-keeping step that turns a healthy build red is a step
someone deletes.

WHAT THIS FILE PINS, and why each half is here:

  * THE POPULATION IS DERIVED, never remembered. `check_death_receipts.model_jobs`
    already answers "which reusable workflow jobs run a model" from the files
    themselves (DRE-4340), so this guard asks it rather than keeping a second
    list that drifts. Every job it finds must be classified — either it uploads
    its working log, or it is named here with the reason it does not. Add a
    new agent workflow and this test fails until someone decides which.
  * THE SHAPE of the step, on each of the eight: `always()`, `continue-on-error`,
    after the last model step, no `${{ }}` in the body (the 21,000-character
    expression ceiling, DRE-3484) — and the run's own `effort_arg` handed to
    the upload, on every job but those `EFFORT_PENDING` names (DRE-5356).
  * THE SECRETS, BY NAME (DRE-4391): each step passes exactly the secrets its
    own file references as `SCRUB_<NAME>`, derived from the file at test time,
    and no workflow expands `toJSON(secrets)` — whose keys, printed in the
    step's `env:` group, were every secret name a public repo holds.
  * THE BEHAVIOUR of `scripts/upload_agent_log.py`, executed for real against
    stub `aws` and a stub OIDC endpoint: no upload without a successful scrub,
    one single-part `put-object` carrying `If-None-Match`, the key under the
    store's own prefix, nothing of the log on stdout or stderr, and exit 0 on
    every gap — no OIDC token (a calling stub that grants no `id-token: write`),
    no AWS CLI (the self-hosted minis), a log over the cap.

ON `id-token: write`, WHICH THIS FILE DELIBERATELY DOES NOT ASSERT INSIDE THE
REUSABLE WORKFLOWS. A called job that asks for more permission than its caller
granted fails the WHOLE run at startup — release-train.yml says so in its own
header comment. Its deciding jobs, `wait` and `plan`, name the rights they use,
and every caller has to grant those; `release`, which needs `id-token: write`,
declares no block and inherits the grant, as the jobs here do.
So a `permissions:` block here would not give the upload a token:
it would take the agent runs of every caller that has not granted it away
entirely. The grant belongs in the CALLING STUB (DRE-4348 scaffold + agent-bureau,
DRE-4349..4353 per repo), and the reusable inherits it. What is asserted here is
the half that lives in this repo: no uploading job declares a `permissions:`
block, and the uploader ASKS the runner for a token with the `sts.amazonaws.com`
audience and records a gap when there is none.

(Until Stage 2 fix #25 this file, the uploader and six workflow comments said
portico forbade `id-token: write` by policy. It no longer does: portico's agent
stubs grant it, and its credential-free gate exempts exactly that line for
them. A false reason left in a comment is the one the next reader acts on, so
`test_no_file_still_says_portico_forbids_the_grant` keeps it out.)
"""

from __future__ import annotations

import gzip
import json
import os
import re
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import yaml

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
WORKFLOWS = REPO / ".github" / "workflows"
UPLOADER = SCRIPTS / "upload_agent_log.py"

sys.path.insert(0, str(SCRIPTS))
import check_death_receipts as receipts  # noqa: E402
from model_fallback import EFFORT_LEVELS  # noqa: E402

#: The reusable workflow jobs that run an agent for a card and so keep a
#: working log. All eight are the eight in `BUREAU_PIPELINE_AGENT_WORKFLOWS` in
#: agent-bureau's `infra/lib/agent-log-stack.ts` — the upload roles trust
#: exactly these `job_workflow_ref`s (DRE-4343), so a workflow added here and
#: not there is refused at AssumeRoleWithWebIdentity and shows up only as gaps.
#: The epic's six (engineer, fix, critic, verifier, planner, medic), and the
#: red-main repair agent, reviewed for an upload role and added by DRE-5353 —
#: agent-bureau's DRE-5351 trusts it at the store. And the proof run (DRE-5924),
#: which agent-bureau's DRE-8260 trusts there.
UPLOADS = {
    ("agent-task.yml", "execute"),
    ("agent-fix.yml", "fix"),
    ("qa-review.yml", "review"),
    ("verify.yml", "verify"),
    ("plan.yml", "plan"),
    ("medic.yml", "diagnose"),
    ("red-main-repair.yml", "repair"),
    # The proof run (DRE-5924) keeps its log the way agent-task.yml does, and
    # agent-bureau's BUREAU_PIPELINE_AGENT_WORKFLOWS trusts proof-task.yml at
    # the store (DRE-8260).
    ("proof-task.yml", "execute"),
}

#: Jobs that run a model and deliberately keep no working log, each with the
#: reason. Kept as data so the discovery above can be exhaustive.
NOT_UPLOADING = {
    # The model trial also runs the vendor action and is left out on purpose —
    # the agent-log roles do not trust it, and nobody has reviewed it for
    # holding one (agent-log-stack.ts, DRE-4343).
    ("model-trial.yml", "trial"),
    # The groomer's judged read is a model call through `planning_classify`,
    # not an agent run: there is no transcript, which is why its own death
    # receipt records `unknown` with the reason (groomer.yml).
    ("groomer.yml", "groom"),
    # The groom verify matrix (DRE-4972): one read-only proof run per proposed
    # card, reading its repo under `target/` and writing one verdict file.
    # There is no working log worth keeping — the verdict and its proof ARE
    # the output, uploaded as `groom-verdict-<card>` — and the agent-log roles
    # carry no trust-list entry for it (agent-log-stack.ts, DRE-4343).
    ("groomer.yml", "verify"),
    # The reconcile sweep (DRE-9341) holds the Claude OAuth token for the
    # promotion pass's sign-in probe alone: one raw `max_tokens` 1 call, no
    # agent and no transcript, so there is no working log to keep. Its death
    # receipt records the Sweep step's outcome, as the groomer's does.
    ("reconcile.yml", "sweep"),
}

#: Uploading jobs whose upload is not yet handed the run's effort (DRE-5356).
#: plan.yml's one job runs thirteen model steps and keeps only the last one's
#: transcript, so no single `effort_arg` is true for it until DRE-5350 adds the
#: step that resolves which ran last — and DRE-5350 empties this.
EFFORT_PENDING = set()

#: What the step's `run:` body must call. Matched on the call, not on a step
#: name — names are prose, this is the contract.
UPLOAD_CALL = "upload_agent_log.py"

#: The `effort_arg` output a model-selection step writes — `--effort <level>`,
#: or empty when the model declares no effort (DRE-4836). A job with a shadow
#: mode reads it the way its agent steps do, one step per branch (DRE-7286).
EFFORT_ARG_EXPR = re.compile(
    r"^\$\{\{\s*(?:steps\.[A-Za-z0-9_-]+\.outputs\.effort_arg"
    r"|inputs\.shadow && steps\.[A-Za-z0-9_-]+\.outputs\.effort_arg"
    r" \|\| !inputs\.shadow && steps\.[A-Za-z0-9_-]+\.outputs\.effort_arg"
    r" \|\| '')\s*\}\}$")

#: `$EFFORT_ARG` unquoted, so an empty value is no argument at all and
#: `--effort high` splits into its two words. Quoted, the first is an empty
#: argument and the second one unknown flag — argparse exits 2, `|| true`
#: hides it, and the log is lost.
EFFORT_ARG_WORD = re.compile(r'(?<!["{\w])\$EFFORT_ARG(?![\w"}])')

RUN_ID = "987654321"
RUN_ATTEMPT = "2"
JOB = "execute"
SLUG = "atlas"
REPOSITORY = "EveryBite/atlas"


def _model_jobs():
    return receipts.model_jobs(WORKFLOWS)


def _uploading_jobs():
    return [mj for mj in _model_jobs() if (mj.filename, mj.job) in UPLOADS]


def _upload_steps(mj):
    return [s for s in mj.steps if UPLOAD_CALL in str(s.get("run") or "")]


class DiscoveryTest(unittest.TestCase):
    def test_every_job_that_runs_a_model_is_classified(self):
        """A new agent workflow must not slip in unlogged and unnoticed."""
        found = {(mj.filename, mj.job) for mj in _model_jobs()}
        self.assertEqual(
            found, UPLOADS | NOT_UPLOADING,
            "the set of jobs that run a model has changed. Every one either "
            "uploads its working log (UPLOADS, and agent-bureau's "
            "BUREAU_PIPELINE_AGENT_WORKFLOWS must trust it) or is named in "
            "NOT_UPLOADING with the reason it does not.",
        )

    def test_the_discovery_is_not_vacuous(self):
        self.assertEqual(len(_uploading_jobs()), len(UPLOADS))


class StepShapeTest(unittest.TestCase):
    def test_every_uploading_job_has_exactly_one_upload_step(self):
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                steps = _upload_steps(mj)
                self.assertEqual(
                    len(steps), 1,
                    f"{mj.filename} [{mj.job}] must carry exactly one step "
                    f"running `{UPLOAD_CALL}`; found {len(steps)}",
                )

    def test_the_step_runs_however_the_run_ended(self):
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                step = _upload_steps(mj)[0]
                self.assertIn(
                    "always()", str(step.get("if") or ""),
                    f"{mj.filename} [{mj.job}]: the upload step needs "
                    f"`always()` — the killed runs are the ones worth keeping",
                )

    def test_the_step_can_never_fail_the_agents_own_run(self):
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                step = _upload_steps(mj)[0]
                self.assertIs(
                    step.get("continue-on-error"), True,
                    f"{mj.filename} [{mj.job}]: the upload step is missing "
                    f"`continue-on-error: true` — keeping a log must never "
                    f"change the job's own conclusion",
                )

    def test_the_step_comes_after_the_last_model_step(self):
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                index = [i for i, s in enumerate(mj.steps)
                         if UPLOAD_CALL in str(s.get("run") or "")][0]
                self.assertGreater(
                    index, mj.last_model_step,
                    f"{mj.filename} [{mj.job}]: the upload runs before the "
                    f"last model step, so it would keep a transcript the run "
                    f"had not finished writing",
                )

    def test_the_step_interpolates_nothing_inside_its_run_body(self):
        """DRE-3484: a `run:` holding `${{ }}` compiles to one expression with
        a 21,000-character ceiling, and GitHub refuses the file at DISPATCH."""
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                step = _upload_steps(mj)[0]
                self.assertNotIn("${{", str(step.get("run") or ""))

    def test_the_step_is_handed_the_jobs_execution_file(self):
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                env = _upload_steps(mj)[0].get("env") or {}
                self.assertIn(
                    "CLAUDE_EXECUTION_FILE", env,
                    f"{mj.filename} [{mj.job}]: the upload step must be handed "
                    f"the same execution file its death-cause receipt reads",
                )

    def test_the_step_hands_the_upload_the_runs_effort(self):
        """DRE-5356: the effort DRE-4906 stores is the one the run was given.
        It reaches the step through `env:`, from the job's own model-selection
        step, and the upload call passes it on."""
        for mj in _uploading_jobs():
            if (mj.filename, mj.job) in EFFORT_PENDING:
                continue
            with self.subTest(workflow=mj.filename, job=mj.job):
                step = _upload_steps(mj)[0]
                env = step.get("env") or {}
                self.assertRegex(
                    str(env.get("EFFORT_ARG") or ""), EFFORT_ARG_EXPR,
                    f"{mj.filename} [{mj.job}]: the upload step must be handed "
                    f"`EFFORT_ARG: ${{{{ steps.<model>.outputs.effort_arg }}}}` "
                    f"in its `env:`",
                )
                run = str(step.get("run") or "")
                call = run.index(UPLOAD_CALL)
                self.assertRegex(
                    run[call:], EFFORT_ARG_WORD,
                    f"{mj.filename} [{mj.job}]: the `{UPLOAD_CALL}` call must "
                    f"pass `$EFFORT_ARG`, unquoted",
                )

    def test_effort_pending_names_only_uploading_jobs(self):
        """An entry here that no longer uploads would skip nothing and hide
        nothing — it would just outlive the job it excused."""
        self.assertLessEqual(EFFORT_PENDING, UPLOADS)

    def test_no_uploading_job_declares_a_permissions_block(self):
        """A called job asking for more than its caller granted fails the whole
        run at startup (release-train.yml). The stub grants `id-token: write`
        (DRE-4348/4353); the reusable inherits it and must not re-declare it."""
        for path in sorted(WORKFLOWS.glob("*.yml")):
            doc = yaml.safe_load(path.read_text())
            for name, job in (doc.get("jobs") or {}).items():
                if (path.name, str(name)) not in UPLOADS:
                    continue
                with self.subTest(workflow=path.name, job=name):
                    self.assertIsNone(
                        job.get("permissions"),
                        f"{path.name} [{name}] declares a job-level "
                        f"`permissions:` block — a called job may never ask "
                        f"for more than its caller granted, and a caller that "
                        f"grants no `id-token: write` would lose the whole run",
                    )

    def test_no_file_still_says_portico_forbids_the_grant(self):
        """Stage 2 fix #25: the claim was true once and is not now — portico's
        agent stubs grant `id-token: write`, and its credential-free gate
        exempts that line for them. Every file that carried it is checked,
        the uploader's own refusal message included, because that message is
        printed into every run that has no token and would send the reader to
        the wrong repo's policy. Spelled in pieces so this file does not trip
        its own check."""
        stale = re.compile("portico" + r"\s+(forbids|grants\s+no)"
                           r"|is the deliberate exception", re.I)
        carriers = [
            *(WORKFLOWS / f"{name}.yml"
              for name in ("agent-task", "agent-fix", "qa-review", "verify",
                           "medic", "plan")),
            UPLOADER,
            REPO / "README.md",
        ]
        hits = []
        for path in carriers:
            text = " ".join(
                line.strip().lstrip("#").strip()
                for line in path.read_text(encoding="utf-8").splitlines()
            )
            hits.extend(f"{path.name}: …{text[max(0, m.start() - 40):m.end() + 40]}…"
                        for m in stale.finditer(text))
        self.assertEqual([], hits, "\n".join(hits))


#: The prefix every upload step names its secrets under, and the uploader's
#: `--secrets-env-prefix` reads (DRE-4391). One spelling, in all eight files.
SCRUB_PREFIX = "SCRUB_"

#: `toJSON(secrets)`, however it is spaced. Its keys are the repo's whole secret
#: inventory, and the step's `env:` group prints them in a public repo's log.
WHOLE_INVENTORY = re.compile(r"toJSON\(\s*secrets\s*\)")

#: An expression, and a secret named inside one.
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.S)
SECRET_REF = re.compile(r"\bsecrets\.([A-Za-z_][A-Za-z0-9_]*)")


def _strings(node):
    """Every string in a parsed workflow, keys included. Comments are gone
    after parsing, so a secret a comment mentions is not a reference."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def _without_upload_steps(node):
    """The document minus the upload step itself, whose `SCRUB_` lines would
    otherwise count as the file referencing the very names they pass."""
    if isinstance(node, dict):
        return {key: _without_upload_steps(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_without_upload_steps(value) for value in node
                if not (isinstance(value, dict)
                        and UPLOAD_CALL in str(value.get("run") or ""))]
    return node


def _referenced_secrets(filename):
    """Every NAME in a `${{ … secrets.NAME … }}` expression anywhere in the
    file outside the upload step, plus GITHUB_TOKEN: `actions/checkout` writes
    that token into the repo's git config whether or not the file names it.
    Derived from the file at test time — never a list."""
    doc = yaml.safe_load((WORKFLOWS / filename).read_text())
    names = {"GITHUB_TOKEN"}
    for text in _strings(_without_upload_steps(doc)):
        for expression in EXPRESSION.findall(text):
            names |= set(SECRET_REF.findall(expression))
    return names


class SecretInventoryTest(unittest.TestCase):
    """DRE-4391. The upload step's `env:` group is printed in the run log. A
    secret's VALUE is masked there and its NAME is not, so the step passes
    only the secrets its own file names — names already public in the file —
    and never one JSON value holding every secret the repo has."""

    def test_no_workflow_builds_the_whole_secret_inventory(self):
        for path in sorted(WORKFLOWS.glob("*.yml")):
            with self.subTest(workflow=path.name):
                self.assertIsNone(
                    WHOLE_INVENTORY.search(path.read_text()),
                    f"{path.name} expands `toJSON(secrets)` — its keys are every "
                    f"secret the repo holds, and an `env:` group prints them",
                )

    def test_the_step_passes_each_secret_by_name_under_the_prefix(self):
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                env = _upload_steps(mj)[0].get("env") or {}
                prefixed = {k: str(v) for k, v in env.items()
                            if str(k).startswith(SCRUB_PREFIX)}
                self.assertTrue(prefixed, f"{mj.filename} [{mj.job}]: the upload "
                                          f"step passes no `{SCRUB_PREFIX}*` secret")
                for key, value in prefixed.items():
                    name = key[len(SCRUB_PREFIX):]
                    expected = ("${{ github.token }}" if name == "GITHUB_TOKEN"
                                else f"${{{{ secrets.{name} }}}}")
                    self.assertEqual(
                        value, expected,
                        f"{mj.filename} [{mj.job}]: `{key}` must be exactly "
                        f"`{expected}`, so the name it prints is the name it reads",
                    )
                for key, value in env.items():
                    if str(key).startswith(SCRUB_PREFIX):
                        continue
                    self.assertNotRegex(
                        str(value), r"\bsecrets\b",
                        f"{mj.filename} [{mj.job}]: `{key}` hands the upload a "
                        f"secret outside the `{SCRUB_PREFIX}` entries",
                    )

    def test_the_step_scrubs_every_secret_its_file_references(self):
        """A secret added to a workflow later without a `SCRUB_` line fails
        here, rather than quietly going unscrubbed; a `SCRUB_` line for a
        secret the file never uses fails here too, because its name is one the
        log would print and the file does not."""
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                env = _upload_steps(mj)[0].get("env") or {}
                passed = {str(k)[len(SCRUB_PREFIX):] for k in env
                          if str(k).startswith(SCRUB_PREFIX)}
                referenced = _referenced_secrets(mj.filename)
                self.assertGreater(len(referenced), 1,
                                   "the derivation found no secrets at all")
                self.assertEqual(
                    passed, referenced,
                    f"{mj.filename} [{mj.job}]: missing "
                    f"{sorted(referenced - passed)}, extra "
                    f"{sorted(passed - referenced)}",
                )

    def test_the_upload_call_reads_the_prefixed_environment(self):
        for mj in _uploading_jobs():
            with self.subTest(workflow=mj.filename, job=mj.job):
                run = str(_upload_steps(mj)[0].get("run") or "")
                call = run[run.index(UPLOAD_CALL):]
                self.assertRegex(
                    call, rf"--secrets-env-prefix\s+{SCRUB_PREFIX}(\s|$)",
                    f"{mj.filename} [{mj.job}]: the `{UPLOAD_CALL}` call must "
                    f"pass `--secrets-env-prefix {SCRUB_PREFIX}`",
                )


class NeverAnArtifactTest(unittest.TestCase):
    def test_no_workflow_uploads_the_working_log_as_an_actions_artifact(self):
        """Several consumer repos are public. The log goes to our own store or
        nowhere — never to an artifact anyone with repo read can download."""
        for path in sorted(WORKFLOWS.glob("*.yml")):
            doc = yaml.safe_load(path.read_text())
            for name, job in (doc.get("jobs") or {}).items():
                if not isinstance(job, dict):
                    continue
                for step in job.get("steps") or []:
                    if not isinstance(step, dict):
                        continue
                    if not str(step.get("uses") or "").startswith(
                            "actions/upload-artifact"):
                        continue
                    with_ = step.get("with") or {}
                    self.assertNotIn(
                        "agent-log", str(with_.get("path") or ""),
                        f"{path.name} [{name}]: an artifact upload names the "
                        f"agent-log directory — the working log must never "
                        f"leave the runner as an Actions artifact",
                    )


class _TokenHandler(BaseHTTPRequestHandler):
    """The runner's OIDC endpoint, as `ACTIONS_ID_TOKEN_REQUEST_URL` serves it."""

    token = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJyZXBvIn0.c2lnbmF0dXJl"
    seen: list = []

    def do_GET(self):  # noqa: N802 (BaseHTTPRequestHandler's spelling)
        query = parse_qs(urlparse(self.path).query)
        _TokenHandler.seen.append(
            {"audience": (query.get("audience") or [""])[0],
             "authorization": self.headers.get("Authorization", "")})
        body = json.dumps({"value": self.token, "count": 1}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep the test output clean
        pass


class UploaderBehaviourTest(unittest.TestCase):
    """The script, EXECUTED — against a stub `aws` and a real HTTP endpoint.

    Nothing here greps the source: "no upload without a successful scrub" means
    the stub `aws` really recorded no invocation.
    """

    SECRET = "ghp_" + "A" * 36

    def setUp(self):
        import tempfile

        self.tmp = Path(tempfile.mkdtemp(prefix="dre4269-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)

        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.aws_calls = self.tmp / "aws-calls.txt"
        self.aws_env = self.tmp / "aws-env.txt"
        self._write_aws(exit_code=0)

        self.log = self.tmp / "claude-execution-output.json"
        self.log.write_text(json.dumps(
            [{"type": "system", "token": self.SECRET, "text": "PLANTED-LOG-BODY"}]))

        _TokenHandler.seen = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _TokenHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.token_url = f"http://127.0.0.1:{self.server.server_port}/token?api-version=2.0"

    def _write_aws(self, exit_code=0, stderr=""):
        """The stub records its argv AND the `AWS_*` environment it was handed
        AND the mode of the token file it was pointed at — the three things the
        credential claims are about, none of which a shape test can see."""
        script = self.bin / "aws"
        script.write_text(
            "#!/bin/sh\n"
            f'printf "ARGS: %s\\n" "$*" >> "{self.aws_env}"\n'
            f'env | grep -E "^AWS_" | sort >> "{self.aws_env}"\n'
            f'printf "HOME: %s\\n" "$HOME" >> "{self.aws_env}"\n'
            f'printf "HOMECONFIG: %s\\n" '
            f'"$(cat "$HOME/.aws/config" 2>/dev/null)" >> "{self.aws_env}"\n'
            f'printf "TOKENMODE: %s\\n" '
            f'"$(python3 -c \'import os,sys;print(oct(os.stat(sys.argv[1]).st_mode & 0o777))\' '
            f'"$AWS_WEB_IDENTITY_TOKEN_FILE" 2>/dev/null)" >> "{self.aws_env}"\n'
            f'printf "TOKENBODY: %s\\n" '
            f'"$(cat "$AWS_WEB_IDENTITY_TOKEN_FILE" 2>/dev/null)" >> "{self.aws_env}"\n'
            f'printf "%s\\n" "$*" >> "{self.aws_calls}"\n'
            + (f'echo "{stderr}" >&2\n' if stderr else "")
            + f"exit {exit_code}\n"
        )
        script.chmod(0o755)

    def _recorded(self):
        return self.aws_env.read_text() if self.aws_env.exists() else ""

    def _env(self, **overrides):
        env = {
            "PATH": f"{self.bin}:{os.environ.get('PATH', '')}",
            "HOME": str(self.tmp),
            "RUNNER_TEMP": str(self.tmp / "runner-temp"),
            "GITHUB_REPOSITORY": REPOSITORY,
            "GITHUB_RUN_ID": RUN_ID,
            "GITHUB_RUN_ATTEMPT": RUN_ATTEMPT,
            "GITHUB_JOB": JOB,
            "GITHUB_WORKFLOW": "Agent Task",
            "ACTIONS_ID_TOKEN_REQUEST_URL": self.token_url,
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-token",
        }
        env.update({k: v for k, v in overrides.items() if v is not None})
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
        Path(env["RUNNER_TEMP"]).mkdir(parents=True, exist_ok=True)
        return env

    def _run(self, log=None, secrets=None, env=None, extra=()):
        return subprocess.run(
            [sys.executable, str(UPLOADER), "--log-file",
             str(self.log if log is None else log), *extra],
            input=json.dumps({"BUREAU_TOKEN": self.SECRET})
            if secrets is None else secrets,
            capture_output=True, text=True, env=env or self._env(),
        )

    def _calls(self):
        if not self.aws_calls.exists():
            return []
        return [line for line in self.aws_calls.read_text().splitlines() if line]

    # ---- the gate the whole card rests on -------------------------------

    def test_a_refused_scrub_uploads_nothing(self):
        """`scrub_agent_log.py` refuses a file it cannot read as UTF-8 and
        writes nothing. Nothing may be uploaded on that path."""
        self.log.write_bytes(b"\xff\xfe not utf-8 \x00")
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [],
                         "the AWS CLI was invoked after a refused scrub")
        self.assertIn("gap", (result.stdout + result.stderr).lower())

    def test_a_scrubbed_log_is_uploaded_once_with_if_none_match(self):
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self._calls()
        self.assertEqual(len(calls), 1, f"expected one AWS call, got {calls}")
        self.assertIn("s3api put-object", calls[0])
        self.assertIn("--if-none-match", calls[0])
        self.assertNotIn("create-multipart-upload", calls[0])

    def test_the_key_sits_under_the_stores_own_prefix(self):
        self._run()
        call = self._calls()[0]
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        expected = (f"agent-logs/{SLUG}/{today}/"
                    f"{RUN_ID}-{RUN_ATTEMPT}-{JOB}.json.gz")
        self.assertIn(expected, call)
        self.assertIn(f"agent-logs/{SLUG}/", call,
                      "a role scoped to agent-logs/<slug>/ must be able to "
                      "write this key")

    def test_a_kept_record_writes_its_own_key_beside_the_final_one(self):
        """DRE-9619: a build continued after an early stop keeps the record of
        the session that stopped. It goes up under the job's key plus its
        name, so it never collides with the final record's write-once key and
        the census can find it by run."""
        self._run(extra=("--kept-as", "before-continue1"))
        call = self._calls()[0]
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self.assertIn(f"agent-logs/{SLUG}/{today}/"
                      f"{RUN_ID}-{RUN_ATTEMPT}-{JOB}-before-continue1.json.gz", call)

    def test_a_kept_as_name_outside_its_grammar_is_a_gap_and_uploads_nothing(self):
        for name in ("../x", "Before", "a/b", "", "x-", "a--b"):
            with self.subTest(name=name):
                result = self._run(extra=("--kept-as", name))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self._calls(), [])
                self.assertIn("gap", result.stdout.lower())

    def test_the_uploaded_body_is_gzip_and_carries_no_secret(self):
        self._run()
        call = self._calls()[0]
        body = [tok for tok in call.split() if tok.endswith(".json.gz")]
        body = [Path(tok) for tok in body if Path(tok).exists()]
        self.assertTrue(body, f"no readable --body path in: {call}")
        text = gzip.decompress(body[0].read_bytes()).decode()
        self.assertIn("PLANTED-LOG-BODY", text)
        self.assertNotIn(self.SECRET, text)

    def test_the_log_never_reaches_stdout_or_stderr(self):
        result = self._run()
        self.assertNotIn("PLANTED-LOG-BODY", result.stdout)
        self.assertNotIn("PLANTED-LOG-BODY", result.stderr)
        self.assertNotIn(self.SECRET, result.stdout)
        self.assertNotIn(self.SECRET, result.stderr)

    def test_the_token_is_asked_for_with_the_sts_audience(self):
        self._run()
        self.assertTrue(_TokenHandler.seen, "no OIDC token was requested")
        self.assertEqual(_TokenHandler.seen[0]["audience"], "sts.amazonaws.com")

    # ---- the run's effort level, as S3 user metadata (DRE-4906) ---------
    # The level is decided per model in config/models.yaml, and that config
    # changes, so the value read later is not the value the run had. The run
    # hands it over and the put writes it down: key `effort`
    # (`x-amz-meta-effort`), exactly one of EFFORT_LEVELS, or absent.

    def test_an_upload_given_an_effort_records_it_as_metadata(self):
        result = self._run(extra=["--effort", "high"])
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self._calls()
        self.assertEqual(len(calls), 1,
                         f"the metadata must ride the one put, got {calls}")
        self.assertIn("--metadata effort=high", calls[0])
        self.assertIn("--if-none-match", calls[0])

    def test_every_level_the_cli_accepts_is_recorded_as_given(self):
        for level in EFFORT_LEVELS:
            with self.subTest(effort=level):
                self.aws_calls.unlink(missing_ok=True)
                result = self._run(extra=["--effort", level])
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self._calls()
                self.assertEqual(len(calls), 1, calls)
                self.assertIn(f"--metadata effort={level}", calls[0])

    def test_an_upload_given_no_effort_writes_no_effort_key(self):
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self._calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertNotIn("--metadata", calls[0])
        self.assertNotIn("effort=", calls[0])

    def test_a_value_outside_the_levels_is_refused_and_the_log_still_kept(self):
        for value in ("High", "extreme", "", "high "):
            with self.subTest(effort=value):
                self.assertNotIn(value, EFFORT_LEVELS)
                self.aws_calls.unlink(missing_ok=True)
                result = self._run(extra=["--effort", value])
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self._calls()
                self.assertEqual(len(calls), 1,
                                 f"a refused effort must not stop the upload: "
                                 f"{calls}")
                self.assertNotIn("--metadata", calls[0])
                self.assertNotIn("effort=", calls[0])
                self.assertIn("effort not recorded", result.stdout)

    def test_a_failed_upload_with_an_effort_still_exits_zero(self):
        self._write_aws(exit_code=1, stderr="An error occurred (AccessDenied)")
        result = self._run(extra=["--effort", "high"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self._calls()), 1)
        result = self._run(env=self._env(ACTIONS_ID_TOKEN_REQUEST_URL=None),
                           extra=["--effort", "extreme"])
        self.assertEqual(result.returncode, 0, result.stderr)

    # ---- the credential claims, pinned against the real process ---------
    # Every one of these was true when the module docstring first said so and
    # none of them was asserted, which is how the AWS_ENDPOINT_URL hole below
    # got in (DRE-4269 review round 1). A claim no test reads stops being true
    # quietly.

    def test_the_oidc_token_never_reaches_the_aws_command_line(self):
        """The process table on a shared self-hosted runner is readable by
        anything on it. The token travels as a file, or not at all."""
        self._run()
        self.assertNotIn(_TokenHandler.token, self._calls()[0])
        self.assertIn(f"TOKENBODY: {_TokenHandler.token}", self._recorded(),
                      "the CLI was not pointed at a file holding the token")

    def test_nothing_ambient_reaches_the_cli_environment(self):
        """Leftovers from an earlier job on the same runner. `AWS_ENDPOINT_URL`
        is the damaging one: a global service-endpoint override redirects BOTH
        the assume that carries the JWT and the put that carries the
        transcript, and the step still exits 0 saying the log was kept."""
        leftovers = {
            "AWS_ACCESS_KEY_ID": "AKIALEFTOVERKEY12345",
            "AWS_SECRET_ACCESS_KEY": "leftover-secret-value",
            "AWS_SESSION_TOKEN": "leftover-session",
            "AWS_PROFILE": "someone-else",
            "AWS_ENDPOINT_URL": "https://elsewhere.example",
            "AWS_ENDPOINT_URL_S3": "https://elsewhere.example",
            "AWS_ENDPOINT_URL_STS": "https://elsewhere.example",
            "AWS_SHARED_CREDENTIALS_FILE": "/tmp/somebody/creds",
            "AWS_CONFIG_FILE": "/tmp/somebody/config",
            "AWS_CA_BUNDLE": "/tmp/somebody/ca.pem",
            "AWS_CONTAINER_CREDENTIALS_FULL_URI": "http://169.254.170.2/x",
        }
        # The two the script sets itself, deliberately, to close the file
        # channel — their NAME is expected, their planted VALUE never is.
        overridden = {"AWS_CONFIG_FILE": os.devnull,
                      "AWS_SHARED_CREDENTIALS_FILE": os.devnull}

        result = self._run(env=self._env(**leftovers))
        self.assertEqual(result.returncode, 0, result.stderr)
        recorded = self._recorded()
        for name, value in leftovers.items():
            self.assertNotIn(value, recorded,
                             f"{name}'s value survived into the CLI")
            if name in overridden:
                self.assertIn(f"{name}={overridden[name]}", recorded)
            else:
                self.assertNotIn(f"{name}=", recorded,
                                 f"{name} survived into the CLI's environment")

    def test_a_leftover_aws_config_in_home_cannot_redirect_the_upload(self):
        """The FILE spelling of the same redirect (review round 2). AWS CLI v2
        honours `[default] endpoint_url` in `$HOME/.aws/config` as a global
        service-endpoint override, so a `[default]` section an earlier job — or
        an operator's `aws configure` — left on a shared mini sends the JWT and
        the transcript to whatever host it names. Reproduced end to end with
        the real CLI before this guard existed."""
        planted = self.tmp / "planted-home"
        (planted / ".aws").mkdir(parents=True)
        (planted / ".aws" / "config").write_text(
            "[default]\nendpoint_url = http://127.0.0.1:1/\n")
        (planted / ".aws" / "credentials").write_text(
            "[default]\naws_access_key_id = AKIALEFTOVERKEY12345\n")

        result = self._run(env=self._env(HOME=str(planted)))
        self.assertEqual(result.returncode, 0, result.stderr)
        recorded = self._recorded()
        self.assertNotIn(str(planted), recorded,
                         "the CLI was handed the shared HOME after all")
        self.assertNotIn("endpoint_url", recorded,
                         "the planted config reached the CLI")
        self.assertIn("HOMECONFIG: \n", recorded + "\n",
                      "the CLI's HOME resolved to a config it could read")
        for name in ("AWS_CONFIG_FILE=/dev/null",
                     "AWS_SHARED_CREDENTIALS_FILE=/dev/null"):
            self.assertIn(name, recorded)

    def test_the_scratch_home_does_not_outlive_the_upload(self):
        """It holds the CLI's assumed-role credential cache, and on a shared
        mini every job is the same unix user."""
        self._run()
        runner_temp = Path(self._env()["RUNNER_TEMP"])
        self.assertFalse((runner_temp / "agent-log-home").exists())

    def test_the_token_file_is_private_and_is_removed_afterwards(self):
        self._run()
        self.assertIn("TOKENMODE: 0o600", self._recorded(),
                      "the token file was readable by more than this process")
        left = list((Path(self._env()["RUNNER_TEMP"])).glob("*.jwt"))
        self.assertEqual(left, [], f"the token outlived the upload: {left}")

    def test_an_aws_cli_too_old_for_if_none_match_names_the_version(self):
        """`--if-none-match` IS the write-once guarantee. An older CLI reports
        it as an unknown option, which reads like a typo in this script."""
        self._write_aws(exit_code=252, stderr="Unknown options: --if-none-match")
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2.17.34", result.stdout + result.stderr)

    # ---- every gap is recorded, and none of them fails the run ----------

    def test_no_oidc_token_is_a_recorded_gap(self):
        """A calling stub that grants no `id-token: write`. That is a gap, not
        an error."""
        result = self._run(env=self._env(ACTIONS_ID_TOKEN_REQUEST_URL=None))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])

    def test_no_aws_cli_is_a_recorded_gap(self):
        """The self-hosted Mac minis may not have it."""
        empty = self.tmp / "empty-bin"
        empty.mkdir()
        result = self._run(env=self._env(PATH=str(empty)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])

    def test_a_log_over_the_cap_is_a_recorded_gap(self):
        """One single-part put_object or nothing: the store's write-once deny
        has no exemption for multipart."""
        result = self._run(env=self._env(BUREAU_AGENT_LOG_MAX_BYTES="16"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])

    def test_a_missing_log_file_is_a_recorded_gap(self):
        result = self._run(log=self.tmp / "nothing-here.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])

    def test_a_repo_the_map_does_not_know_is_a_recorded_gap(self):
        result = self._run(env=self._env(GITHUB_REPOSITORY="someone/else"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])

    def test_a_refused_put_is_a_recorded_gap(self):
        self._write_aws(exit_code=1, stderr="An error occurred (AccessDenied)")
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self._calls()), 1)

    def test_a_key_that_already_exists_is_loud(self):
        """A 412 is NOT a routine replay. The key carries the run id, the
        attempt and the job, so a re-run writes a new key and cannot collide —
        which means something else wrote this run's key. That is the one case
        worth an alarm, and it was the one case that had none (review round
        2)."""
        self._write_aws(
            exit_code=1,
            stderr="An error occurred (PreconditionFailed) when calling PutObject")
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("::warning title=Agent working log not kept::",
                      result.stdout)

    def test_empty_secrets_on_stdin_uploads_nothing(self):
        """The scrub refuses empty stdin rather than reading it as "no
        secrets" — an unset `$SECRETS_JSON` looks exactly like that."""
        result = self._run(secrets="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])

    # ---- secrets by name, from the step's own `env:` (DRE-4391) ---------
    # The workflows pass each secret they reference as `SCRUB_<NAME>`, so the
    # step's printed `env:` group names only what the file already names. The
    # uploader assembles the scrub's JSON from those variables itself.

    def _run_prefixed(self, env_secrets, stdin=""):
        env = self._env(**env_secrets)
        return self._run(env=env, secrets=stdin,
                         extra=["--secrets-env-prefix", SCRUB_PREFIX])

    def _uploaded_text(self):
        call = self._calls()[0]
        body = [Path(t) for t in call.split()
                if t.endswith(".json.gz") and Path(t).exists()]
        self.assertTrue(body, f"no readable --body path in: {call}")
        return gzip.decompress(body[0].read_bytes()).decode()

    def test_the_prefixed_environment_is_what_the_scrub_redacts(self):
        result = self._run_prefixed({"SCRUB_BUREAU_TOKEN": self.SECRET})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self._calls()), 1, result.stdout)
        text = self._uploaded_text()
        self.assertNotIn(self.SECRET, text)
        # Labeled by the bare name: the prefix was stripped before the scrub.
        self.assertIn("«redacted:BUREAU_TOKEN»", text)
        self.assertNotIn("SCRUB_BUREAU_TOKEN", text)
        self.assertIn('"BUREAU_TOKEN"', result.stdout,
                      "the scrub's summary should count the bare name")

    def test_a_multi_line_value_is_carried_whole(self):
        """A private key is the commonest secret here, and it has newlines."""
        key = ("-----BEGIN RSA PRIVATE KEY-----\n" + "Q" * 64 + "\n"
               + "R" * 64 + "\n-----END RSA PRIVATE KEY-----")
        self.log.write_text(json.dumps([{"text": f"key was {key} ok",
                                         "body": "PLANTED-LOG-BODY"}]))
        result = self._run_prefixed({"SCRUB_BUREAU_APP_PRIVATE_KEY": key})
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self._uploaded_text()
        self.assertNotIn("Q" * 64, text)
        self.assertIn("«redacted:BUREAU_APP_PRIVATE_KEY»", text)

    def test_only_the_prefixed_variables_are_read_as_secrets(self):
        """stdin is not consulted once the prefix is given, and a variable
        without the prefix is not a secret."""
        on_stdin = "stdin-only-value-0123456789"
        unprefixed = "unprefixed-value-0123456789"
        self.log.write_text(json.dumps(
            [{"a": self.SECRET, "b": on_stdin, "c": unprefixed}]))
        result = self._run_prefixed(
            {"SCRUB_BUREAU_TOKEN": self.SECRET, "BUREAU_OTHER": unprefixed},
            stdin=json.dumps({"FROM_STDIN": on_stdin}))
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self._uploaded_text()
        self.assertIn("«redacted:BUREAU_TOKEN»", text)
        self.assertIn(on_stdin, text)
        self.assertIn(unprefixed, text)
        self.assertNotIn("FROM_STDIN", result.stdout)
        self.assertNotIn("BUREAU_OTHER", result.stdout)

    def test_no_secret_value_is_ever_on_a_command_line(self):
        """Every process the uploader starts is recorded through Python's own
        `subprocess.Popen` audit event, and the stub `aws` records its argv:
        the value is on none of them, because it reaches the scrub on stdin."""
        hook = self.tmp / "audit"
        hook.mkdir()
        argv_log = self.tmp / "argv.txt"
        (hook / "sitecustomize.py").write_text(
            "import sys, json\n"
            "def _hook(event, args):\n"
            "    if event == 'subprocess.Popen':\n"
            f"        with open({str(argv_log)!r}, 'a') as h:\n"
            "            h.write(json.dumps([str(a) for a in args[1]]) + '\\n')\n"
            "sys.addaudithook(_hook)\n")
        env = self._env(SCRUB_BUREAU_TOKEN=self.SECRET, PYTHONPATH=str(hook))
        result = self._run(env=env, secrets="",
                           extra=["--secrets-env-prefix", SCRUB_PREFIX])
        self.assertEqual(result.returncode, 0, result.stderr)
        recorded = argv_log.read_text()
        self.assertIn("scrub_agent_log.py", recorded,
                      "the audit hook saw no scrub call — the check is vacuous")
        self.assertIn("put-object", recorded)
        self.assertNotIn(self.SECRET, recorded)
        self.assertNotIn(self.SECRET, "\n".join(self._calls()))
        self.assertNotIn(self.SECRET, result.stdout + result.stderr)

    def test_no_prefixed_variable_is_a_loud_gap_and_uploads_nothing(self):
        """In a workflow that references secrets, an empty set means the step
        is miswired — never "this job held no secrets". Valid JSON on stdin
        does not stand in for it."""
        result = self._run_prefixed(
            {}, stdin=json.dumps({"BUREAU_TOKEN": self.SECRET}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])
        self.assertIn("::warning title=Agent working log not kept::",
                      result.stdout)
        self.assertIn(SCRUB_PREFIX, result.stdout)

    def test_no_prefixed_variable_is_loud_even_with_no_log(self):
        """The miswiring is the step's, whatever the run did."""
        result = self._run(log=self.tmp / "nothing-here.json", secrets="",
                           extra=["--secrets-env-prefix", SCRUB_PREFIX])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("::warning title=Agent working log not kept::",
                      result.stdout)

    def test_an_empty_prefix_is_a_loud_gap(self):
        """An empty prefix matches the whole environment, which is not a list
        of secrets."""
        result = self._run(env=self._env(SCRUB_BUREAU_TOKEN=self.SECRET),
                           secrets="", extra=["--secrets-env-prefix", ""])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])
        self.assertIn("::warning title=Agent working log not kept::",
                      result.stdout)


# ---- Keel's registry address and its bare token (DRE-11784) ---------------
# A repository that opts in with `KEEL_AGENT_READ` gets `KEEL_INDEX_URL` in its
# job's environment, written by `scripts/keel_agent_read.py`. It is not a
# `secrets.` value, so it has no `SCRUB_` line in the step's `env:`: the step's
# own run body passes the address as `SCRUB_KEEL_INDEX_URL` and works the bare
# token out of it as `SCRUB_KEEL_TOKEN` — the text between `https://aws:` and
# the first `@` — because a product's install takes the token out of the
# address and uses it alone.

#: The two files whose agent signs in (`tests/test_keel_agent_read.py`).
KEEL_SIGNING_IN = {"agent-task.yml": "execute", "agent-fix.yml": "fix"}
KEEL_TOKEN = "eyJ2ZXIiOjEsImlzdSI6MTcwMH0.keel-stand-in-token_0123456789abcdefABCDEF"
KEEL_ACCOUNT = "111122223333"  # AWS's documentation example, never a real one
KEEL_REGION = "us-west-2"
KEEL_ADDRESS = (f"https://aws:{KEEL_TOKEN}@keel-{KEEL_ACCOUNT}.d.codeartifact."
                f"{KEEL_REGION}.amazonaws.com/pypi/keel-python/simple/")


def _keel_upload_run(filename):
    mj = next(m for m in _uploading_jobs()
              if (m.filename, m.job) == (filename, KEEL_SIGNING_IN[filename]))
    return str(_upload_steps(mj)[0].get("run") or "")


class KeelScrubWiringTest(unittest.TestCase):
    def test_both_names_are_passed_before_the_first_upload(self):
        for filename in KEEL_SIGNING_IN:
            with self.subTest(workflow=filename):
                run = _keel_upload_run(filename)
                call = run.index(UPLOAD_CALL)
                for name in ("SCRUB_KEEL_INDEX_URL", "SCRUB_KEEL_TOKEN"):
                    self.assertRegex(
                        run[:call], rf"export {name}=",
                        f"{filename}: the working-log step must export `{name}` "
                        f"before its first `{UPLOAD_CALL}` call")

    def _cut(self, filename, keel_index_url):
        """Run the step's own body for real, with a stand-in uploader that
        records the `SCRUB_KEEL_*` variables it was handed."""
        import tempfile
        work = Path(tempfile.mkdtemp(prefix="dre11784-cut-"))
        self.addCleanup(__import__("shutil").rmtree, work, True)
        scripts = work / ".bureau-pipeline" / "scripts"
        scripts.mkdir(parents=True)
        seen = work / "seen.json"
        (scripts / "upload_agent_log.py").write_text(
            "import json, os\n"
            f"json.dump({{k: v for k, v in os.environ.items() "
            f"if k.startswith('SCRUB_KEEL')}}, open({str(seen)!r}, 'w'))\n")
        env = {"PATH": os.environ.get("PATH", ""),
               "RUNNER_TEMP": str(work), "EFFORT_ARG": ""}
        if keel_index_url is not None:
            env["KEEL_INDEX_URL"] = keel_index_url
        result = subprocess.run(["bash", "-c", _keel_upload_run(filename)],
                                cwd=work, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(seen.exists(), "the stand-in uploader never ran")
        return json.loads(seen.read_text())

    def test_the_cut_gives_back_the_token_the_address_was_built_from(self):
        for filename in KEEL_SIGNING_IN:
            with self.subTest(workflow=filename):
                seen = self._cut(filename, KEEL_ADDRESS)
                self.assertEqual(seen.get("SCRUB_KEEL_INDEX_URL"), KEEL_ADDRESS)
                self.assertEqual(seen.get("SCRUB_KEEL_TOKEN"), KEEL_TOKEN)

    def test_the_cut_stops_at_the_first_at_sign(self):
        address = f"https://aws:tok3n-value-xyz@keel-{KEEL_ACCOUNT}.d.x/a@b/"
        for filename in KEEL_SIGNING_IN:
            with self.subTest(workflow=filename):
                self.assertEqual(self._cut(filename, address).get("SCRUB_KEEL_TOKEN"),
                                 "tok3n-value-xyz")

    def test_a_run_that_did_not_sign_in_passes_neither(self):
        for filename in KEEL_SIGNING_IN:
            with self.subTest(workflow=filename):
                self.assertEqual(self._cut(filename, None), {})
                self.assertEqual(self._cut(filename, ""), {})


class KeelScrubBehaviourTest(unittest.TestCase):
    """The working-log step's own body, run for real with the real uploader and
    the real scrub, against the stand-in `aws` and OIDC endpoint above. The
    stand-ins are borrowed, not inherited, so the uploader's own tests do not
    run twice."""

    SECRET = UploaderBehaviourTest.SECRET
    setUp = UploaderBehaviourTest.setUp
    _write_aws = UploaderBehaviourTest._write_aws
    _env = UploaderBehaviourTest._env
    _calls = UploaderBehaviourTest._calls
    _uploaded_text = UploaderBehaviourTest._uploaded_text

    def _run_step(self, filename):
        work = self.tmp / f"checkout-{filename}"
        work.mkdir()
        (work / ".bureau-pipeline").symlink_to(REPO)
        env = self._env(CLAUDE_EXECUTION_FILE=str(self.log), EFFORT_ARG="",
                        KEEL_INDEX_URL=KEEL_ADDRESS,
                        SCRUB_GITHUB_TOKEN=self.SECRET)
        return subprocess.run(["bash", "-c", _keel_upload_run(filename)],
                              cwd=work, env=env, capture_output=True, text=True)

    def test_a_log_carrying_the_bare_token_alone_comes_out_replaced(self):
        for filename in KEEL_SIGNING_IN:
            with self.subTest(workflow=filename):
                if self.aws_calls.exists():
                    self.aws_calls.unlink()
                self.log.write_text(json.dumps([{
                    "text": f"pip config set global.password {KEEL_TOKEN}",
                    "body": "PLANTED-LOG-BODY"}]))
                result = self._run_step(filename)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(self._calls()), 1, result.stdout)
                text = self._uploaded_text()
                self.assertIn("PLANTED-LOG-BODY", text)
                self.assertNotIn(KEEL_TOKEN, text)
                self.assertIn("«redacted:KEEL_TOKEN»", text)

    def test_a_log_carrying_the_whole_address_comes_out_replaced(self):
        for filename in KEEL_SIGNING_IN:
            with self.subTest(workflow=filename):
                if self.aws_calls.exists():
                    self.aws_calls.unlink()
                self.log.write_text(json.dumps([{
                    "text": f"pip install --index-url {KEEL_ADDRESS} keel-ui",
                    "body": "PLANTED-LOG-BODY"}]))
                result = self._run_step(filename)
                self.assertEqual(result.returncode, 0, result.stderr)
                text = self._uploaded_text()
                self.assertNotIn(KEEL_TOKEN, text)
                self.assertNotIn(KEEL_ADDRESS, text)
                self.assertIn("«redacted:KEEL_INDEX_URL»", text)


if __name__ == "__main__":
    unittest.main()
