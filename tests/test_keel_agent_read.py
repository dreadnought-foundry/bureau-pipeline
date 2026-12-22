"""A build or fix agent's run signs in to Keel's package registry (DRE-11784).

A repository that sets its variable `KEEL_AGENT_READ` to `on` gets one step in
`agent-task.yml` and `agent-fix.yml`, before `Product environment setup
(optional)`, that runs `scripts/keel_agent_read.py`. The script asks the
runner for the run's OIDC token, has the AWS command line assume
`keel-read-agent-sandbox` from it inside one subprocess, asks the registry for
a token for the domain `keel`, and writes exactly one line to `$GITHUB_ENV`:
`KEEL_INDEX_URL=<the address>`. A repository without the variable runs as it
did before.

WHAT THIS FILE PINS, and why each half is here:

  * THE WORKFLOWS, read from the files: the step's place and condition, the
    token lifetime against the job's `timeout-minutes`, and that neither file
    turns on Claude Code's subprocess scrub, which would take the address out
    of the agent's shell.
  * THE SCRIPT, EXECUTED against a stand-in OIDC endpoint and a stand-in `aws`
    that records what it was handed: the role, the domain and owner, the one
    environment line, the two mask lines and their order, nothing of an AWS
    session left behind, nothing written to the checkout or the home
    directory, and each soft failure.

The scrub of the run's working log (`SCRUB_KEEL_INDEX_URL`, `SCRUB_KEEL_TOKEN`)
is pinned in `tests/test_agent_log_upload.py`, beside the other scrub lines.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"
SCRIPT = REPO / "scripts" / "keel_agent_read.py"

#: The two reusable workflows the role admits (foundry's DRE-11764), and the
#: one job in each that runs the agent.
SIGNING_IN = {"agent-task.yml": "execute", "agent-fix.yml": "fix"}

SETUP_STEP = "Product environment setup (optional)"
CALL = "keel_agent_read.py"
SWITCH = "vars.KEEL_AGENT_READ == 'on'"

#: AWS's documented upper bound for `--duration-seconds` (GetAuthorizationToken).
MAX_LIFETIME = 43200

#: Stand-in values. The account is AWS's own documentation example, never a
#: real one.
ACCOUNT = "111122223333"
REGION = "us-west-2"
ROLE = "keel-read-agent-sandbox"
OIDC_JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJrZWVsLXN0YW5kLWluIn0.c2lnbmF0dXJl"
TOKEN = "eyJ2ZXIiOjEsImlzdSI6MTcwMH0.keel-stand-in-token_0123456789abcdefABCDEF"
ADDRESS = (f"https://aws:{TOKEN}@keel-{ACCOUNT}.d.codeartifact.{REGION}"
           f".amazonaws.com/pypi/keel-python/simple/")
MASK = re.compile(r"^::add-mask::")


def _job(filename):
    doc = yaml.safe_load((WORKFLOWS / filename).read_text())
    return doc["jobs"][SIGNING_IN[filename]]


def _steps(filename):
    return [s for s in _job(filename).get("steps") or [] if isinstance(s, dict)]


def _sign_in_steps(filename):
    """Every step that is part of the sign-in: the one calling the script, and
    any that names the switch."""
    return [s for s in _steps(filename)
            if CALL in str(s.get("run") or "")
            or "KEEL_AGENT_READ" in str(s.get("if") or "")]


def _strings(node):
    """Every string in a parsed workflow, keys included. Comments are gone
    after parsing, so a word a comment uses is not found here."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


class WorkflowPlacementTest(unittest.TestCase):
    def test_each_file_carries_exactly_one_sign_in_step(self):
        for filename in SIGNING_IN:
            with self.subTest(workflow=filename):
                calls = [s for s in _steps(filename) if CALL in str(s.get("run") or "")]
                self.assertEqual(
                    len(calls), 1,
                    f"{filename}: expected one step running `{CALL}`, found {len(calls)}")

    def test_the_sign_in_comes_just_before_the_product_setup(self):
        """So the repository's own setup script and the agent both find the
        registry signed in."""
        for filename in SIGNING_IN:
            with self.subTest(workflow=filename):
                steps = _steps(filename)
                names = [s.get("name") for s in steps]
                self.assertIn(SETUP_STEP, names)
                setup = names.index(SETUP_STEP)
                sign_in = [i for i, s in enumerate(steps)
                           if CALL in str(s.get("run") or "")]
                self.assertTrue(sign_in, f"{filename}: no step runs `{CALL}`")
                self.assertEqual(
                    sign_in[0], setup - 1,
                    f"{filename}: the sign-in must be the step right before "
                    f"`{SETUP_STEP}`")

    def test_every_sign_in_step_runs_only_when_the_repository_opts_in(self):
        for filename in SIGNING_IN:
            with self.subTest(workflow=filename):
                steps = _sign_in_steps(filename)
                self.assertTrue(steps, f"{filename}: no sign-in step")
                for step in steps:
                    self.assertIn(
                        SWITCH, str(step.get("if") or ""),
                        f"{filename}: `{step.get('name')}` must run only when "
                        f"`{SWITCH}`")

    def test_the_sign_in_shares_the_product_setups_own_condition(self):
        """In agent-fix.yml the setup step has its own `if:`; a sign-in that
        ran where the setup does not would sign in a run that never starts
        the agent."""
        for filename in SIGNING_IN:
            with self.subTest(workflow=filename):
                steps = _steps(filename)
                setup = next(s for s in steps if s.get("name") == SETUP_STEP)
                setup_if = str(setup.get("if") or "").strip()
                sign_in = next(s for s in steps if CALL in str(s.get("run") or ""))
                sign_in_if = str(sign_in.get("if") or "")
                if setup_if:
                    self.assertIn(
                        setup_if, sign_in_if,
                        f"{filename}: the sign-in must carry the setup step's "
                        f"own condition `{setup_if}`")
        # Not vacuous: agent-fix.yml's setup step does carry one.
        fix_setup = next(s for s in _steps("agent-fix.yml")
                         if s.get("name") == SETUP_STEP)
        self.assertTrue(str(fix_setup.get("if") or "").strip())

    def test_the_sign_in_can_never_fail_the_job(self):
        for filename in SIGNING_IN:
            with self.subTest(workflow=filename):
                step = next(s for s in _steps(filename)
                            if CALL in str(s.get("run") or ""))
                self.assertIs(step.get("continue-on-error"), True,
                              f"{filename}: a failed sign-in must not stop a build")

    def test_the_sign_in_interpolates_nothing_inside_its_run_body(self):
        """The account and region reach the script through `env:`, never as
        `${{ }}` text spliced into the shell."""
        for filename in SIGNING_IN:
            with self.subTest(workflow=filename):
                step = next(s for s in _steps(filename)
                            if CALL in str(s.get("run") or ""))
                self.assertNotIn("${{", str(step.get("run")))
                env = step.get("env") or {}
                self.assertEqual(
                    str(env.get("KEEL_CODEARTIFACT_DOMAIN_OWNER", "")).replace(" ", ""),
                    "${{vars.KEEL_CODEARTIFACT_DOMAIN_OWNER}}")
                self.assertEqual(
                    str(env.get("KEEL_AWS_REGION", "")).replace(" ", ""),
                    "${{vars.KEEL_AWS_REGION}}")
                for key, value in env.items():
                    self.assertNotRegex(
                        str(value), r"\bsecrets\.",
                        f"{filename}: `{key}` hands the sign-in a secret; it "
                        f"holds no stored key")


DURATION = re.compile(r"--duration-seconds[\s=]+(\S+)")


class TokenLifetimeTest(unittest.TestCase):
    """The token must outlast the longest job, and AWS allows 900 to 43,200
    seconds or `0`, which would tie it to the role's one-hour session."""

    def _lifetime(self, filename):
        step = next(s for s in _steps(filename) if CALL in str(s.get("run") or ""))
        found = DURATION.findall(str(step.get("run") or ""))
        self.assertEqual(
            len(found), 1,
            f"{filename}: the sign-in must ask for an explicit "
            f"`--duration-seconds <n>`; found {found}")
        self.assertRegex(found[0], r"^\d+$",
                         f"{filename}: the lifetime must be a number in the file")
        return int(found[0])

    def test_the_lifetime_covers_the_job_and_stays_in_bounds(self):
        for filename in SIGNING_IN:
            with self.subTest(workflow=filename):
                seconds = self._lifetime(filename)
                minutes = _job(filename).get("timeout-minutes")
                self.assertIsInstance(minutes, int,
                                      f"{filename}: no `timeout-minutes` on the job")
                self.assertNotEqual(seconds, 0, "`0` ends the token with the "
                                                "role's one-hour session")
                self.assertLessEqual(seconds, MAX_LIFETIME)
                self.assertGreaterEqual(
                    seconds, minutes * 60,
                    f"{filename}: a {seconds}-second token ends before a "
                    f"{minutes}-minute job may")


class SubprocessScrubTest(unittest.TestCase):
    """Claude Code's `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` removes an address
    carrying a password from the agent's shell; the pinned action turns it on
    when `allowed_non_write_users` is set."""

    FORBIDDEN = ("allowed_non_write_users", "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB")

    def test_neither_file_turns_on_the_subprocess_scrub(self):
        for filename in SIGNING_IN:
            doc = yaml.safe_load((WORKFLOWS / filename).read_text())
            if not _sign_in_steps(filename):
                continue
            for word in self.FORBIDDEN:
                with self.subTest(workflow=filename, word=word):
                    hits = [s[:80] for s in _strings(doc) if word in s]
                    self.assertEqual(
                        hits, [],
                        f"{filename} names `{word}` outside a comment. That turns "
                        f"on Claude Code's subprocess scrub, which would remove "
                        f"KEEL_INDEX_URL from the agent's shell and break the "
                        f"registry sign-in (DRE-11784)")

    def test_the_check_sees_a_value_and_not_a_comment(self):
        """Not vacuous: the walk finds the word in a value, and not in a
        comment."""
        doc = yaml.safe_load("a:\n  # allowed_non_write_users: x\n"
                             "  b: '1'\n  allowed_non_write_users: '*'\n")
        self.assertTrue(any("allowed_non_write_users" in s for s in _strings(doc)))
        doc = yaml.safe_load("a:\n  # allowed_non_write_users: x\n  b: '1'\n")
        self.assertFalse(any("allowed_non_write_users" in s for s in _strings(doc)))


class _OidcHandler(BaseHTTPRequestHandler):
    """The runner's OIDC endpoint, as `ACTIONS_ID_TOKEN_REQUEST_URL` serves it."""

    seen: list = []

    def do_GET(self):  # noqa: N802 (BaseHTTPRequestHandler's spelling)
        query = parse_qs(urlparse(self.path).query)
        _OidcHandler.seen.append((query.get("audience") or [""])[0])
        body = json.dumps({"value": OIDC_JWT, "count": 1}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


REFUSED_ROLE = ("An error occurred (AccessDenied) when calling the "
                "AssumeRoleWithWebIdentity operation: Not authorized to perform "
                "sts:AssumeRoleWithWebIdentity")


class SignInBehaviourTest(unittest.TestCase):
    """The script, EXECUTED — against a stand-in `aws` and a real HTTP
    endpoint. "It assumes the role" means the stand-in was handed it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dre11784-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.record = self.tmp / "aws-record.json"
        self.checkout = self.tmp / "checkout"
        self.checkout.mkdir()
        (self.checkout / "README.md").write_text("a product\n")
        (self.checkout / ".github").mkdir()
        (self.checkout / ".github" / "ci.yml").write_text("on: push\n")
        self.home = self.tmp / "home"
        self.home.mkdir()
        (self.home / ".bashrc").write_text("# shell\n")
        self.runner_temp = self.tmp / "runner-temp"
        self.runner_temp.mkdir()
        self.github_env = self.runner_temp / "github-env"
        self.github_env.write_text("")
        self.github_output = self.runner_temp / "github-output"
        self.github_output.write_text("")
        self.github_path = self.runner_temp / "github-path"
        self.github_path.write_text("")
        self._write_aws()

        _OidcHandler.seen = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _OidcHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.token_url = f"http://127.0.0.1:{self.server.server_port}/t?api-version=2.0"

    def _write_aws(self, stdout=TOKEN, stderr="", exit_code=0):
        """The stand-in records its argv, every `AWS_*` variable it was
        handed, its HOME, and what the web-identity token file held — then
        answers as the registry would."""
        script = self.bin / "aws"
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "token_file = os.environ.get('AWS_WEB_IDENTITY_TOKEN_FILE', '')\n"
            "try:\n"
            "    jwt = open(token_file).read()\n"
            "    mode = oct(os.stat(token_file).st_mode & 0o777)\n"
            "except OSError:\n"
            "    jwt, mode = '', ''\n"
            f"with open({str(self.record)!r}, 'w') as h:\n"
            "    json.dump({'argv': sys.argv[1:], 'home': os.environ.get('HOME'),\n"
            "               'aws_env': {k: v for k, v in os.environ.items()\n"
            "                           if k.startswith('AWS_')},\n"
            "               'jwt': jwt, 'mode': mode}, h)\n"
            f"sys.stdout.write({stdout + chr(10) if stdout else ''!r})\n"
            f"sys.stderr.write({stderr!r})\n"
            f"sys.exit({exit_code})\n")
        script.chmod(0o755)

    def _env(self, **overrides):
        env = {
            "PATH": str(self.bin),
            "HOME": str(self.home),
            "RUNNER_TEMP": str(self.runner_temp),
            "GITHUB_ENV": str(self.github_env),
            "GITHUB_OUTPUT": str(self.github_output),
            "GITHUB_PATH": str(self.github_path),
            "ACTIONS_ID_TOKEN_REQUEST_URL": self.token_url,
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-token-stand-in",
            "KEEL_CODEARTIFACT_DOMAIN_OWNER": ACCOUNT,
            "KEEL_AWS_REGION": REGION,
            # A leftover session on the runner must not reach the CLI.
            "AWS_ACCESS_KEY_ID": "AKIALEFTOVERSTANDIN0",
            "AWS_SECRET_ACCESS_KEY": "leftover-secret-stand-in",
            "AWS_ENDPOINT_URL": "http://leftover.invalid",
        }
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        return env

    def _run(self, env=None, extra=("--duration-seconds", "10800")):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *extra],
            capture_output=True, text=True, cwd=self.checkout,
            env=env or self._env(), timeout=60)

    def _recorded(self):
        return json.loads(self.record.read_text()) if self.record.exists() else None

    @staticmethod
    def _unmasked(text):
        return [line for line in text.splitlines() if not MASK.match(line)]

    # ---- the sign-in that works ----------------------------------------

    def test_it_assumes_the_role_in_the_accounts_registry(self):
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        rec = self._recorded()
        self.assertIsNotNone(rec, "the AWS command line was never run")
        self.assertEqual(rec["aws_env"].get("AWS_ROLE_ARN"),
                         f"arn:aws:iam::{ACCOUNT}:role/{ROLE}")
        self.assertEqual(rec["jwt"], OIDC_JWT,
                         "the CLI must be pointed at the run's own OIDC token")
        self.assertEqual(rec["mode"], "0o600")
        self.assertEqual(_OidcHandler.seen, ["sts.amazonaws.com"])

    def test_it_asks_for_the_domain_keel_with_the_account_as_owner(self):
        self._run()
        argv = self._recorded()["argv"]
        self.assertEqual(argv[:2], ["codeartifact", "get-authorization-token"])

        def flag(name):
            self.assertIn(name, argv)
            return argv[argv.index(name) + 1]

        self.assertEqual(flag("--domain"), "keel")
        self.assertEqual(flag("--domain-owner"), ACCOUNT)
        self.assertEqual(flag("--region"), REGION)
        self.assertEqual(flag("--duration-seconds"), "10800")
        self.assertEqual(flag("--query"), "authorizationToken")
        self.assertEqual(flag("--output"), "text")

    def test_it_writes_exactly_one_line_to_the_jobs_environment(self):
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.github_env.read_text().splitlines(),
                         [f"KEEL_INDEX_URL={ADDRESS}"])

    def test_it_appends_to_what_the_job_already_wrote(self):
        self.github_env.write_text("BUREAU_READ_CARD_SEEN_AFTER=2026-12-21T00:00:00Z\n")
        self._run()
        self.assertEqual(self.github_env.read_text().splitlines(),
                         ["BUREAU_READ_CARD_SEEN_AFTER=2026-12-21T00:00:00Z",
                          f"KEEL_INDEX_URL={ADDRESS}"])

    def test_it_masks_the_token_and_the_address_before_it_writes(self):
        """An audit hook prints a marker the moment the script opens
        `$GITHUB_ENV`; both mask lines must already be on stdout by then."""
        hook = self.tmp / "audit"
        hook.mkdir()
        (hook / "sitecustomize.py").write_text(
            "import sys, os\n"
            "_target = os.environ.get('GITHUB_ENV')\n"
            "def _hook(event, args):\n"
            "    if event == 'open' and _target and str(args[0]) == _target:\n"
            "        sys.stdout.write('<<GITHUB_ENV OPENED>>\\n')\n"
            "        sys.stdout.flush()\n"
            "sys.addaudithook(_hook)\n")
        result = self._run(env=self._env(PYTHONPATH=str(hook)))
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertIn("<<GITHUB_ENV OPENED>>", lines)
        opened = lines.index("<<GITHUB_ENV OPENED>>")
        self.assertIn(f"::add-mask::{TOKEN}", lines[:opened])
        self.assertIn(f"::add-mask::{ADDRESS}", lines[:opened])

    def test_a_working_sign_in_prints_one_line_saying_so(self):
        result = self._run()
        lines = self._unmasked(result.stdout)
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn("signed in", lines[0].lower())
        self.assertEqual(result.stderr, "")

    # ---- what it must not leave or print -------------------------------

    def test_no_aws_key_session_or_role_reaches_the_jobs_environment(self):
        self._run()
        written = self.github_env.read_text()
        self.assertNotIn("AWS_", written)
        self.assertNotIn(ROLE, written)
        self.assertNotIn("arn:aws", written)
        self.assertNotIn(OIDC_JWT, written)
        keys = [line.split("=", 1)[0] for line in written.splitlines()]
        self.assertEqual(keys, ["KEEL_INDEX_URL"])
        self.assertEqual(self.github_output.read_text(), "")
        self.assertEqual(self.github_path.read_text(), "")

    def test_no_leftover_session_or_endpoint_reaches_the_cli(self):
        self._run()
        aws_env = self._recorded()["aws_env"]
        self.assertNotIn("AWS_ACCESS_KEY_ID", aws_env)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", aws_env)
        self.assertNotIn("AWS_ENDPOINT_URL", aws_env)
        self.assertNotEqual(self._recorded()["home"], str(self.home),
                            "the CLI's credential cache must not land in HOME")

    def test_the_token_is_never_in_a_commands_arguments(self):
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
        result = self._run(env=self._env(PYTHONPATH=str(hook)))
        self.assertEqual(result.returncode, 0, result.stderr)
        recorded = argv_log.read_text()
        self.assertIn("get-authorization-token", recorded,
                      "the audit hook saw no CLI call — the check is vacuous")
        self.assertNotIn(TOKEN, recorded)
        self.assertNotIn(OIDC_JWT, recorded)
        self.assertNotIn(TOKEN, " ".join(self._recorded()["argv"]))

    def test_outside_the_mask_lines_nothing_printed_holds_the_token(self):
        result = self._run()
        rest = "\n".join(self._unmasked(result.stdout)) + result.stderr
        self.assertNotIn(TOKEN, rest)
        self.assertNotIn(ADDRESS, rest)
        self.assertNotIn(OIDC_JWT, rest)
        masks = [line for line in result.stdout.splitlines() if MASK.match(line)]
        self.assertEqual(sorted(masks),
                         sorted([f"::add-mask::{TOKEN}", f"::add-mask::{ADDRESS}"]))

    def _tree(self, root):
        return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(root.rglob("*")) if p.is_file()}

    def test_nothing_is_written_to_the_checkout_or_the_home_directory(self):
        before = (self._tree(self.checkout), self._tree(self.home))
        dirs_before = (sorted(p for p in self.checkout.rglob("*")),
                       sorted(p for p in self.home.rglob("*")))
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self._tree(self.checkout), self._tree(self.home)), before)
        self.assertEqual((sorted(p for p in self.checkout.rglob("*")),
                          sorted(p for p in self.home.rglob("*"))), dirs_before)

    def test_no_file_left_under_the_runner_temp_holds_the_token(self):
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        leftovers = []
        for path in self.runner_temp.rglob("*"):
            if not path.is_file() or path == self.github_env:
                continue
            data = path.read_bytes()
            if TOKEN.encode() in data or OIDC_JWT.encode() in data:
                leftovers.append(str(path))
        self.assertEqual(leftovers, [])
        # The scratch HOME the CLI used is gone too.
        self.assertFalse(Path(self._recorded()["home"]).exists())

    # ---- the soft failures ---------------------------------------------

    def _assert_soft_failure(self, result, *cause_words):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.github_env.read_text(), "",
                         "a failed sign-in must leave KEEL_INDEX_URL unset")
        lines = self._unmasked(result.stdout)
        self.assertEqual(len(lines), 1, f"expected one result line: {result.stdout!r}")
        line = lines[0]
        self.assertIn("not signed in", line.lower())
        for word in cause_words:
            self.assertIn(word.lower(), line.lower(), line)
        everything = result.stdout + result.stderr
        self.assertNotIn(TOKEN, everything)
        self.assertNotIn(ADDRESS, everything)
        self.assertNotIn(ACCOUNT, everything, "the account number reached the log")
        return line

    def test_a_missing_account_is_named(self):
        result = self._run(env=self._env(KEEL_CODEARTIFACT_DOMAIN_OWNER=None))
        self._assert_soft_failure(result, "KEEL_CODEARTIFACT_DOMAIN_OWNER")
        self.assertIsNone(self._recorded())

    def test_a_missing_region_is_named(self):
        result = self._run(env=self._env(KEEL_AWS_REGION=""))
        self._assert_soft_failure(result, "KEEL_AWS_REGION")
        self.assertIsNone(self._recorded())

    def test_a_job_with_no_oidc_grant_is_named(self):
        result = self._run(env=self._env(ACTIONS_ID_TOKEN_REQUEST_URL=None))
        self._assert_soft_failure(result, "id-token")
        self.assertIsNone(self._recorded())

    def test_a_malformed_account_is_refused_before_any_call(self):
        result = self._run(env=self._env(KEEL_CODEARTIFACT_DOMAIN_OWNER="12/../x"))
        self._assert_soft_failure(result, "KEEL_CODEARTIFACT_DOMAIN_OWNER")
        self.assertIsNone(self._recorded())

    def test_a_refused_role_is_named(self):
        self._write_aws(stdout="", stderr=REFUSED_ROLE + "\n", exit_code=254)
        result = self._run()
        self._assert_soft_failure(result, "refused")
        self.assertIn(ROLE, self._unmasked(result.stdout)[0])

    def test_a_registry_that_refuses_the_token_is_named(self):
        self._write_aws(stdout="", exit_code=254, stderr=(
            "An error occurred (AccessDeniedException) when calling the "
            f"GetAuthorizationToken operation: User: arn:aws:sts::{ACCOUNT}:x "
            "is not authorized\n"))
        result = self._run()
        self._assert_soft_failure(result, "refused")

    def test_a_machine_with_no_aws_command_line_is_named(self):
        (self.bin / "aws").unlink()
        result = self._run()
        self._assert_soft_failure(result, "AWS command line")

    def test_a_token_that_would_break_the_environment_line_is_refused(self):
        """A newline would let the answer write a second variable; an `@`
        would break the cut the log step makes."""
        for bad in (f"{TOKEN}\nAWS_ACCESS_KEY_ID=x", f"abc@{TOKEN}"):
            with self.subTest(token=bad[:12]):
                self.github_env.write_text("")
                self._write_aws(stdout=bad)
                result = self._run()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.github_env.read_text(), "")
                lines = self._unmasked(result.stdout)
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertIn("not signed in", lines[0].lower())

    def test_a_lifetime_outside_what_aws_allows_is_refused(self):
        for seconds in ("0", "899", "43201", "soon"):
            with self.subTest(seconds=seconds):
                result = self._run(extra=("--duration-seconds", seconds))
                self._assert_soft_failure(result, "lifetime")
                self.assertIsNone(self._recorded())

    def test_a_missing_lifetime_is_refused(self):
        result = self._run(extra=())
        self._assert_soft_failure(result, "lifetime")
        self.assertIsNone(self._recorded())


if __name__ == "__main__":
    unittest.main()
