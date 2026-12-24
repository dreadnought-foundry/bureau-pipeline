"""The mirror check installs agent-bureau's Keel packages (DRE-12703).

`promote-channel.yml` installs agent-bureau's requirements before its mirror
tests run. Once one of them pins a `keel-*` package the shared install cannot
fetch it: Keel's packages are on a private registry. So `discover` hands the
shared (and cached) install a copy with no `keel-*` line, and one step after
it, `scripts/mirror_keel_install.py`, signs in as the run and installs them.

Everything below is EXECUTED: the script as a process, a real pip in a
throwaway environment, two real HTTP package indexes (Keel's registry and the
public index, each keeping the names it was asked for), a stand-in OIDC
endpoint and a stand-in `aws`. The one seam is the interpreter pip runs under
(`--python`): a shim that swaps the registry's address for the stand-in's,
refuses any index it does not know, and then becomes the real interpreter.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import mirror_check  # noqa: E402

SCRIPT = REPO / "scripts" / "mirror_keel_install.py"
WORKFLOW = REPO / ".github" / "workflows" / "promote-channel.yml"
STEP = "Install agent-bureau's Keel packages"

#: Stand-ins. The account is AWS's own documentation example.
ACCOUNT = "111122223333"
REGION = "us-west-2"
ROLE = "keel-read-dreadnought-foundry-ci"
OIDC_JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJtaXJyb3IifQ.c2lnbmF0dXJl"
TOKEN = "eyJ2ZXIiOjEsImlzdSI6MTcwMH0.mirror-stand-in-token_0123456789abcdef"
ADDRESS = (f"https://aws:{TOKEN}@keel-{ACCOUNT}.d.codeartifact.{REGION}"
           f".amazonaws.com/pypi/keel-python/simple/")
SETTINGS = (f"print('KEEL_CODEARTIFACT_DOMAIN_OWNER={ACCOUNT}')\n"
            f"print('KEEL_AWS_REGION={REGION}')\n")
REFUSED_ROLE = ("An error occurred (AccessDenied) when calling the "
                "AssumeRoleWithWebIdentity operation: Not authorized for "
                f"arn:aws:iam::{ACCOUNT}:role/{ROLE}")
REQUIREMENTS = "console/backend/requirements.txt"


def _wheel(folder: Path, name: str, version: str, requires=(), extras=()):
    """A minimal real wheel."""
    stem = f"{name.replace('-', '_')}-{version}"
    files = {
        f"{name.replace('-', '_')}.py": f"VERSION = {version!r}\n",
        f"{stem}.dist-info/METADATA": "\n".join(
            ["Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}",
             *(f"Provides-Extra: {e}" for e in extras),
             *(f"Requires-Dist: {r}" for r in requires)]) + "\n",
        f"{stem}.dist-info/WHEEL": ("Wheel-Version: 1.0\nGenerator: test\n"
                                    "Root-Is-Purelib: true\nTag: py3-none-any\n"),
    }
    record = "".join(
        f"{path},sha256="
        + base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest())
        .rstrip(b"=").decode() + f",{len(text.encode())}\n"
        for path, text in files.items())
    files[f"{stem}.dist-info/RECORD"] = record + f"{stem}.dist-info/RECORD,,\n"
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(folder / f"{stem}-py3-none-any.whl", "w") as archive:
        for path, text in files.items():
            archive.writestr(path, text)


class _Quiet(BaseHTTPRequestHandler):
    def _answer(self, body: bytes, kind: str, status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _Server:
    def __init__(self, test, handler):
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        test.addCleanup(self.http.server_close)
        test.addCleanup(self.http.shutdown)
        self.url = f"http://127.0.0.1:{self.http.server_port}"


class _Index(_Server):
    """A package index over a folder of wheels, remembering what it was
    asked for, by package name."""

    def __init__(self, test, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        asked = self.asked = []

        class Handler(_Quiet):
            def do_GET(self):  # noqa: N802
                parts = [p for p in self.path.split("/") if p]
                if parts and parts[0] == "simple" and len(parts) == 2:
                    asked.append(parts[1])
                    found = [w.name for w in sorted(folder.glob("*.whl"))
                             if w.name.split("-")[0].replace("_", "-") == parts[1]]
                    if found:
                        links = "".join(f'<a href="/files/{n}">{n}</a>' for n in found)
                        return self._answer(
                            f"<!DOCTYPE html><html><body>{links}</body></html>".encode(),
                            "text/html")
                elif len(parts) == 2 and (folder / parts[1]).is_file():
                    return self._answer((folder / parts[1]).read_bytes(),
                                        "application/octet-stream")
                return self._answer(b"no such package", "text/plain", 404)

        super().__init__(test, Handler)
        self.simple = f"{self.url}/simple/"


class _Oidc(_Quiet):
    def do_GET(self):  # noqa: N802
        self._answer(json.dumps({"value": OIDC_JWT}).encode(), "application/json")


class _StandIns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="dre12703-venv-"))
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        subprocess.run([sys.executable, "-m", "venv", str(cls.base / "venv")],
                       check=True, capture_output=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dre12703-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.venv = self.tmp / "venv"
        shutil.copytree(self.base / "venv", self.venv, symlinks=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.agent_bureau = self.tmp / "agent-bureau"
        self.write("console/backend/tests/test_mirror.py",
                   "import os\nos.environ.get('BUREAU_PIPELINE_DIR')\n")
        self.settings(SETTINGS)
        self.registry_wheels = self.tmp / "registry"
        self.public_wheels = self.tmp / "public"
        self.registry = _Index(self, self.registry_wheels)
        self.public = _Index(self, self.public_wheels)
        self.oidc = _Server(self, _Oidc)
        self.aws_record = self.tmp / "aws.json"
        self.aws()
        self.pip_record = self.tmp / "pip.jsonl"
        self.python = self.bin / "python-shim"
        self._executable(self.python, (
            "import json, os, sys\n"
            f"with open({str(self.pip_record)!r}, 'a') as h:\n"
            "    h.write(json.dumps({'argv': sys.argv[1:], 'env': dict(os.environ)}) + '\\n')\n"
            "index = os.environ.get('PIP_INDEX_URL')\n"
            f"if index == {ADDRESS!r}:\n"
            f"    os.environ['PIP_INDEX_URL'] = {self.registry.simple!r}\n"
            "elif index is None:\n"
            f"    os.environ['PIP_INDEX_URL'] = {self.public.simple!r}\n"
            "else:\n"
            "    sys.exit('an index nobody named')\n"
            f"python = {str(self.venv / 'bin' / 'python')!r}\n"
            "os.execv(python, [python, *sys.argv[1:]])\n"))
        self.runner_temp = self.tmp / "runner-temp"
        self.runner_temp.mkdir()
        self.github_env = self.tmp / "github-env"
        self.github_env.write_text("")
        self.github_output = self.tmp / "github-output"
        self.github_output.write_text("")

    # ---- the stand-ins' shape ------------------------------------------- #

    @staticmethod
    def _executable(path: Path, body: str):
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)

    def write(self, rel, text):
        path = self.agent_bureau / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def settings(self, body):
        self.write("scripts/keel_registry_settings.py", body)

    def no_settings(self):
        (self.agent_bureau / "scripts" / "keel_registry_settings.py").unlink()

    def aws(self, stdout=TOKEN, stderr="", code=0):
        self._executable(self.bin / "aws", (
            "import json, os, sys\n"
            f"with open({str(self.aws_record)!r}, 'w') as h:\n"
            "    json.dump({'argv': sys.argv[1:], 'env': dict(os.environ)}, h)\n"
            f"sys.stdout.write({stdout!r})\n"
            f"sys.stderr.write({stderr!r})\n"
            f"sys.exit({code})\n"))

    def run_step(self, **overrides):
        env = {
            "PATH": str(self.bin), "HOME": str(self.tmp / "home"),
            "RUNNER_TEMP": str(self.runner_temp),
            "GITHUB_ENV": str(self.github_env),
            "GITHUB_OUTPUT": str(self.github_output),
            "ACTIONS_ID_TOKEN_REQUEST_URL": f"{self.oidc.url}/t?api-version=2.0",
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-token-stand-in",
            # A stray setting on the runner must not add an index.
            "PIP_EXTRA_INDEX_URL": "http://stray.invalid/simple/",
        }
        env.update(overrides)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--agent-bureau", str(self.agent_bureau),
             "--python", str(self.python)],
            capture_output=True, text=True, env=env, cwd=self.tmp, timeout=180)
        self.assert_nothing_leaked(result)
        return result

    def assert_nothing_leaked(self, result):
        """On every path: no secret outside the runner's mask lines, and
        nothing handed to a later step."""
        shown = [line for line in (result.stdout + result.stderr).splitlines()
                 if not line.startswith("::add-mask::")]
        for secret in (TOKEN, ADDRESS, ACCOUNT, OIDC_JWT):
            self.assertNotIn(secret, "\n".join(shown))
        self.assertEqual(self.github_env.read_text(), "")
        self.assertEqual(self.github_output.read_text(), "")
        self.assertEqual(list(self.runner_temp.iterdir()), [],
                         "the step left a file behind")

    def said(self, result):
        lines = [line for line in result.stdout.splitlines()
                 if not line.startswith("::add-mask::")]
        self.assertEqual(len(lines), 1, result.stdout + result.stderr)
        return lines[0]

    def installed(self):
        """The packages in the environment, pip's own aside."""
        found = {}
        for info in self.venv.glob("lib/python*/site-packages/*.dist-info"):
            name, version = info.name[:-len(".dist-info")].rsplit("-", 1)
            if name not in ("pip", "setuptools"):
                found[name.replace("_", "-")] = version
        return found


class PinnedInstallTest(_StandIns):
    def setUp(self):
        super().setUp()
        self.write(REQUIREMENTS, "sidecar>=1\nkeel-key-store==1.0.0  # the vault\n")
        _wheel(self.registry_wheels, "keel-key-store", "1.0.0",
               ["ordinary>=2", 'keel-mock; extra == "test"'], ["test"])
        _wheel(self.registry_wheels, "keel-key-store", "1.1.0")
        _wheel(self.public_wheels, "ordinary", "2.1")
        # What a squatter would publish. Installing it is the failure.
        _wheel(self.public_wheels, "keel-key-store", "1.0.0")
        _wheel(self.public_wheels, "keel-db", "9.9.9")
        _wheel(self.public_wheels, "keel-mock", "9.9.9")

    def test_it_installs_exactly_the_pinned_version(self):
        result = self.run_step()
        self.assertEqual(self.said(result),
                         "mirror keel: installed keel-key-store==1.0.0")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.installed(),
                         {"keel-key-store": "1.0.0", "ordinary": "2.1"})

    def test_the_registry_is_asked_only_for_keel_names_and_the_public_index_never(self):
        self.run_step()
        self.assertEqual(set(self.registry.asked), {"keel-key-store"})
        self.assertEqual(set(self.public.asked), {"ordinary"})

    def test_the_address_reaches_only_the_download(self):
        self.run_step()
        calls = [json.loads(l) for l in self.pip_record.read_text().splitlines()]
        held = [c for c in calls if TOKEN in json.dumps(c)]
        self.assertEqual(len(held), 1)
        self.assertIn("download", held[0]["argv"])
        self.assertIn("--no-deps", held[0]["argv"])
        self.assertNotIn(TOKEN, " ".join(held[0]["argv"]))
        for call in calls:
            self.assertFalse([k for k in call["env"]
                              if k.startswith("ACTIONS_ID_TOKEN")])

    def test_it_signs_in_as_the_organizations_ci_reader_for_fifteen_minutes(self):
        self.run_step()
        seen = json.loads(self.aws_record.read_text())
        self.assertEqual(seen["env"]["AWS_ROLE_ARN"],
                         f"arn:aws:iam::{ACCOUNT}:role/{ROLE}")
        argv = seen["argv"]
        self.assertEqual(argv[argv.index("--duration-seconds") + 1], "900")
        self.assertEqual(argv[argv.index("--domain-owner") + 1], ACCOUNT)
        self.assertEqual(argv[argv.index("--region") + 1], REGION)

    def test_the_masks_come_before_anything_else(self):
        lines = self.run_step().stdout.splitlines()
        self.assertEqual(lines[:3], [f"::add-mask::{ACCOUNT}",
                                     f"::add-mask::{TOKEN}",
                                     f"::add-mask::{ADDRESS}"])

    def test_several_pins_are_named_after_commas(self):
        self.write("requirements.txt", "Keel_DB == 2.0.0\n")
        _wheel(self.registry_wheels, "keel-db", "2.0.0")
        result = self.run_step()
        self.assertEqual(self.said(result), "mirror keel: installed "
                         "keel-db==2.0.0, keel-key-store==1.0.0")
        self.assertEqual(self.installed()["keel-db"], "2.0.0")

    def test_a_keel_dependency_nobody_pinned_stops_the_step_by_name(self):
        _wheel(self.registry_wheels, "keel-key-store", "1.0.0",
               ["ordinary>=2", "keel-db>=1"])
        result = self.run_step()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.said(result).startswith("mirror keel: not installed — "))
        self.assertIn("keel-db", self.said(result))
        self.assertEqual(self.public.asked, [])
        self.assertEqual(self.installed(), {})

    def test_a_keel_dependency_behind_another_packages_extra_is_found(self):
        self.write(REQUIREMENTS, "keel-key-store==1.0.0\nkeel-files[store]==1.0.0\n")
        _wheel(self.registry_wheels, "keel-files", "1.0.0",
               ['keel-key-store[test]; extra == "store"'], ["store"])
        result = self.run_step()
        self.assertEqual(result.returncode, 1)
        self.assertIn("keel-mock", self.said(result))
        self.assertEqual(self.public.asked, [])

    def test_a_pin_that_is_not_exact_is_refused(self):
        for line in ("keel-key-store>=1.0.0", "keel-key-store", "keel-key-store==1.*"):
            with self.subTest(line=line):
                self.write(REQUIREMENTS, line + "\n")
                result = self.run_step()
                self.assertEqual(result.returncode, 1)
                self.assertIn("not installed — keel-key-store", self.said(result))
        self.assertEqual(self.registry.asked + self.public.asked, [])

    # ---- the three failures the check must read as blocked --------------- #

    def assert_blocks(self, result, *words):
        line = self.said(result)
        self.assertTrue(line.startswith("mirror keel: not installed — "), line)
        for word in words:
            self.assertIn(word, line)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.installed(), {})
        self.assertEqual(self.public.asked, [])

    def test_no_settings_script(self):
        self.no_settings()
        self.assert_blocks(self.run_step(), "keel_registry_settings.py")

    def test_a_refused_sign_in(self):
        self.aws(stdout="", stderr=REFUSED_ROLE, code=254)
        self.assert_blocks(self.run_step(), ROLE, "AccessDenied")

    def test_a_missing_version(self):
        self.write(REQUIREMENTS, "keel-key-store==7.7.7\n")
        self.assert_blocks(self.run_step(), "keel-key-store==7.7.7")

    def test_settings_that_are_not_the_two_lines(self):
        for body in ("print('hello')\n", SETTINGS + "print('and more')\n",
                     f"print('KEEL_CODEARTIFACT_DOMAIN_OWNER={ACCOUNT}')\n",
                     f"raise SystemExit('no: {ACCOUNT}')\n"):
            with self.subTest(body=body):
                self.settings(body)
                self.assert_blocks(self.run_step(), "keel_registry_settings.py")


class RehearsalTest(_StandIns):
    def setUp(self):
        super().setUp()
        self.write(REQUIREMENTS, "sidecar>=1\n# keel-key-store==1.0.0 comes later\n")
        _wheel(self.registry_wheels, "keel-connections", "1.1.0")

    def test_it_downloads_one_package_and_installs_nothing(self):
        result = self.run_step()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.said(result), "mirror keel: rehearsal ok — "
                         "keel-connections==1.1.0 downloaded, nothing installed")
        self.assertEqual(set(self.registry.asked), {"keel-connections"})
        self.assertEqual(self.public.asked, [])
        self.assertEqual(self.installed(), {})

    def assert_failed_quietly(self, result, *words):
        line = self.said(result)
        self.assertTrue(line.startswith("mirror keel: rehearsal failed — "), line)
        for word in words:
            self.assertIn(word, line)
        self.assertEqual(result.returncode, 0)

    def test_no_settings_script_yet(self):
        self.no_settings()
        self.assert_failed_quietly(self.run_step(), "keel_registry_settings.py")

    def test_a_refused_sign_in(self):
        self.aws(stdout="", stderr=REFUSED_ROLE, code=254)
        self.assert_failed_quietly(self.run_step(), ROLE, "AccessDenied")

    def test_every_other_failure_exits_0_too(self):
        cases = {
            "no identity": lambda: self.run_step(ACTIONS_ID_TOKEN_REQUEST_URL=""),
            "no aws": lambda: ((self.bin / "aws").unlink(), self.run_step())[1],
            "no checkout": lambda: (shutil.rmtree(self.agent_bureau),
                                    self.run_step())[1],
        }
        for name, case in cases.items():
            with self.subTest(case=name):
                self.assert_failed_quietly(case())

    def test_an_empty_registry(self):
        shutil.rmtree(self.registry_wheels)
        self.registry_wheels.mkdir()
        self.assert_failed_quietly(self.run_step(), "keel-connections")


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.doc = yaml.safe_load(WORKFLOW.read_text())
        self.steps = self.doc["jobs"]["promote"]["steps"]
        self.names = [s.get("name") for s in self.steps]
        self.assertIn(STEP, self.names)
        self.step = self.steps[self.names.index(STEP)]

    def test_the_step_follows_the_shared_install_and_precedes_the_check(self):
        at = self.names.index(STEP)
        self.assertEqual(self.names[at - 1], "Install agent-bureau's dependencies")
        self.assertEqual(self.steps[at + 1].get("id"), "mirror")

    def test_nothing_saves_the_environment_after_the_keel_install(self):
        for step in self.steps[self.names.index(STEP):]:
            self.assertNotRegex(str(step.get("uses", "")),
                                r"actions/cache|setup-python-cached")

    def test_its_outcome_reaches_the_check_by_name(self):
        self.assertTrue(self.step["continue-on-error"])
        check = next(s for s in self.steps if s.get("id") == "mirror")
        found = re.search(r'--setup "keel packages=\$(\w+)"', check["run"])
        self.assertIsNotNone(found, check["run"])
        self.assertEqual(check["env"][found.group(1)],
                         "${{ steps.%s.outcome }}" % self.step["id"])

    def test_it_is_handed_no_secret_and_no_variable(self):
        self.assertNotIn("${{", str(self.step.get("env", "")) + self.step["run"])
        self.assertIn("scripts/mirror_keel_install.py", self.step["run"])

    def test_the_script_stops_itself_inside_the_steps_limit(self):
        """A step the runner kills concludes `failure`, which would hold a
        promotion the rehearsal must not hold."""
        import mirror_keel_install
        self.assertLessEqual(mirror_keel_install.BUDGET_SECONDS + 30,
                             self.step["timeout-minutes"] * 60)

    def test_only_the_promotion_job_may_ask_for_an_identity(self):
        self.assertEqual(self.doc["jobs"]["promote"]["permissions"], {
            "contents": "read", "statuses": "read", "actions": "read",
            "deployments": "write", "id-token": "write"})
        self.assertNotIn("id-token", self.doc["permissions"])
        for name, job in self.doc["jobs"].items():
            if name != "promote":
                self.assertNotIn("id-token", job.get("permissions") or {}, name)


class BlockedByNameTest(unittest.TestCase):
    def test_a_failed_keel_install_blocks_the_check_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            with contextlib.redirect_stdout(io.StringIO()):
                mirror_check.main([
                    "run", "--agent-bureau", tmp, "--stable", tmp,
                    "--candidate", "c" * 40, "--agent-bureau-sha", "a" * 40,
                    "--out", str(out), "--setup", "install=success",
                    "--setup", "keel packages=failure"])
            result = json.loads(out.read_text())
        self.assertEqual(result["status"], mirror_check.MIRROR_BLOCKED)
        self.assertIn("keel packages", result["why"])
        self.assertEqual(result["failing"], [])


class NoAccountNumberTest(unittest.TestCase):
    def test_no_file_of_this_change_holds_an_account_number(self):
        for rel in (".github/workflows/promote-channel.yml", "scripts/mirror_check.py",
                    "scripts/mirror_keel_install.py", "scripts/keel_agent_read.py",
                    "tests/test_mirror_check.py", "tests/test_mirror_keel_install.py",
                    "docs/self-hosting.md", "standards/infra-deploy.md"):
            found = set(re.findall(r"(?<![0-9a-f])\d{12}(?![0-9a-f])",
                                   (REPO / rel).read_text()))
            self.assertLessEqual(found, {ACCOUNT}, rel)


if __name__ == "__main__":
    unittest.main()
