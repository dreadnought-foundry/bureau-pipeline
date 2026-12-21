"""The shared action that keeps pytest's temp folder in memory (DRE-10849).

DeltaSolv measured pytest's temporary files on a network disk making its
backend suite about three times slower (1,459 s against 493 s with the temp
folder on `/dev/shm`, DRE-10844). The fleet's RunsOn runners write to a network
disk too, and some self-hosted machines have no usable `/dev/shm`, so
`.github/actions/pytest-temp-in-memory` decides on the runner, as the job runs.

Every decision is driven here through the script's own command line, against a
fake mount table and a fake shm directory under the test's own temporary
folder — never the real `/dev/shm` or `/proc/mounts`. The last class runs a
real pytest session to prove pytest honors `PYTEST_DEBUG_TEMPROOT` at all: if
it ever stopped, every export this action makes would be a no-op that still
reports `in-memory`.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ACTION_DIR = ROOT / ".github" / "actions" / "pytest-temp-in-memory"
ACTION = ACTION_DIR / "action.yml"
SCRIPT = ACTION_DIR / "pytest_temp.py"
PROOF_REACH = ROOT / "config" / "proof-reach.json"
README = ROOT / "README.md"

STEP_NAME = "Keep pytest's temp folder in memory"
REASONS = ("no-dev-shm", "not-tmpfs", "noexec", "not-writable", "too-small",
           "already-set", "error")

IN_MEMORY_LINE = re.compile(r"^pytest-temp: in-memory root=(\S+) free_mb=(\d+)$")


def _load_script():
    spec = importlib.util.spec_from_file_location("pytest_temp", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Runner(unittest.TestCase):
    """A fake runner: a shm directory, a mount table naming it, and the two
    files GitHub hands a step — all under one throwaway folder."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.shm = self.base / "shm"
        self.shm.mkdir()
        self.mounts = self.base / "mounts"
        self.env_file = self.base / "github_env"
        self.output_file = self.base / "github_output"
        self.env_file.write_text("")
        self.output_file.write_text("")
        self.write_mounts("tmpfs", "rw,nosuid,nodev")

    def write_mounts(self, fstype, options, mount_point=None):
        point = mount_point or os.path.realpath(self.shm)
        self.mounts.write_text(
            "proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0\n"
            "/dev/root / ext4 rw,relatime 0 0\n"
            f"shm {point} {fstype} {options} 0 0\n"
        )

    def run_script(self, *extra, min_free_mb="1", env_overrides=None,
                   shm=None, mounts=None):
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTEST_DEBUG_TEMPROOT", "GITHUB_ENV", "GITHUB_OUTPUT")}
        env.update(env_overrides or {})
        args = [sys.executable, str(SCRIPT),
                "--shm-dir", str(shm or self.shm),
                "--mounts", str(mounts or self.mounts),
                "--env-file", str(self.env_file),
                "--output-file", str(self.output_file)]
        if min_free_mb is not None:
            args += ["--min-free-mb", str(min_free_mb)]
        args += list(extra)
        return subprocess.run(args, capture_output=True, text=True, env=env,
                              timeout=60)

    def assert_on_disk(self, proc, reason):
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual([f"pytest-temp: on-disk reason={reason}"],
                         proc.stdout.splitlines(), proc.stderr)
        self.assertEqual("", self.env_file.read_text())
        self.assertEqual("in-memory=false\n", self.output_file.read_text())


class InMemory(_Runner):

    def test_a_usable_tmpfs_exports_the_temproot(self):
        proc = self.run_script()
        self.assertEqual(0, proc.returncode, proc.stderr)
        root = f"{self.shm}/pytest-temp"
        self.assertEqual(f"PYTEST_DEBUG_TEMPROOT={root}\n", self.env_file.read_text())
        self.assertEqual("in-memory=true\n", self.output_file.read_text())
        lines = proc.stdout.splitlines()
        self.assertEqual(1, len(lines), proc.stdout)
        match = IN_MEMORY_LINE.match(lines[0])
        self.assertIsNotNone(match, lines[0])
        self.assertEqual(root, match.group(1))
        self.assertGreater(int(match.group(2)), 0)
        self.assertTrue(Path(root).is_dir())
        self.assertEqual(0o700, Path(root).stat().st_mode & 0o777)

    def test_an_existing_temp_directory_is_reused(self):
        (self.shm / "pytest-temp").mkdir(mode=0o700)
        proc = self.run_script()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("in-memory=true", self.output_file.read_text())

    def test_the_env_file_is_appended_to_never_overwritten(self):
        self.env_file.write_text("EARLIER=1\n")
        self.run_script()
        self.assertEqual(f"EARLIER=1\nPYTEST_DEBUG_TEMPROOT={self.shm}/pytest-temp\n",
                         self.env_file.read_text())

    def test_the_mount_point_is_matched_after_resolving_a_symlink(self):
        link = self.base / "shm-link"
        link.symlink_to(self.shm)
        proc = self.run_script(shm=link)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("in-memory=true\n", self.output_file.read_text())

    def test_the_last_mount_on_a_point_wins(self):
        point = os.path.realpath(self.shm)
        self.mounts.write_text(f"shm {point} tmpfs rw 0 0\n"
                               f"/dev/sdb {point} ext4 rw 0 0\n")
        self.assert_on_disk(self.run_script(), "not-tmpfs")


class OnDisk(_Runner):

    def test_a_missing_shm_directory(self):
        self.assert_on_disk(self.run_script(shm=self.base / "absent"), "no-dev-shm")

    def test_a_shm_path_that_is_a_file(self):
        f = self.base / "file"
        f.write_text("")
        self.assert_on_disk(self.run_script(shm=f), "no-dev-shm")

    def test_a_non_tmpfs_entry(self):
        self.write_mounts("ext4", "rw,relatime")
        self.assert_on_disk(self.run_script(), "not-tmpfs")

    def test_no_entry_for_the_shm_directory(self):
        self.write_mounts("tmpfs", "rw", mount_point="/somewhere/else")
        self.assert_on_disk(self.run_script(), "not-tmpfs")

    def test_a_noexec_entry(self):
        self.write_mounts("tmpfs", "rw,nosuid,nodev,noexec")
        self.assert_on_disk(self.run_script(), "noexec")
        self.assertFalse((self.shm / "pytest-temp").exists())

    def test_an_option_that_merely_contains_noexec_is_not_noexec(self):
        self.write_mounts("tmpfs", "rw,xnoexecx")
        proc = self.run_script()
        self.assertEqual("in-memory=true\n", self.output_file.read_text(), proc.stdout)

    def test_too_little_free_space(self):
        self.assert_on_disk(self.run_script(min_free_mb=10 ** 12), "too-small")

    def test_an_already_set_temproot(self):
        proc = self.run_script(env_overrides={"PYTEST_DEBUG_TEMPROOT": "/elsewhere"})
        self.assert_on_disk(proc, "already-set")

    def test_not_writable(self):
        if os.geteuid() != 0:
            self.shm.chmod(0o555)
            self.addCleanup(self.shm.chmod, 0o755)
            self.assert_on_disk(self.run_script(), "not-writable")
            return
        # Root writes through a 0555 directory, so the subprocess cannot be
        # made to fail here; the decision function is held directly instead.
        module = _load_script()
        decision = module.decide(
            shm_dir=str(self.shm), mounts_path=str(self.mounts), min_free_mb=1,
            environ={}, make_root=lambda root: False)
        self.assertEqual((False, "not-writable"), decision[:2])

    def test_not_writable_through_the_decision_function(self):
        module = _load_script()
        decision = module.decide(
            shm_dir=str(self.shm), mounts_path=str(self.mounts), min_free_mb=1,
            environ={}, make_root=lambda root: False)
        self.assertEqual((False, "not-writable"), decision[:2])

    def test_a_file_where_the_temp_directory_goes(self):
        (self.shm / "pytest-temp").write_text("")
        self.assert_on_disk(self.run_script(), "not-writable")


class NeverFailsTheJob(_Runner):

    def test_an_unreadable_mount_table_is_an_error_not_a_failure(self):
        proc = self.run_script(mounts=self.base / "no-such-mounts")
        self.assert_on_disk(proc, "error")

    def test_a_bad_flag_value_is_an_error_not_a_failure(self):
        self.assert_on_disk(self.run_script(min_free_mb="lots"), "error")

    def test_an_unwritable_env_file_is_an_error_not_a_failure(self):
        self.env_file.unlink()
        self.env_file.mkdir()
        proc = self.run_script()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(["pytest-temp: on-disk reason=error"], proc.stdout.splitlines())
        self.assertEqual("in-memory=false\n", self.output_file.read_text())

    def test_no_env_or_output_file_writes_nothing_and_still_prints(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTEST_DEBUG_TEMPROOT", "GITHUB_ENV", "GITHUB_OUTPUT")}
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--shm-dir", str(self.shm),
             "--mounts", str(self.mounts), "--min-free-mb", "1"],
            capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertRegex(proc.stdout, IN_MEMORY_LINE)
        self.assertEqual("", self.env_file.read_text())

    def test_the_defaults_come_from_the_github_environment(self):
        env = {k: v for k, v in os.environ.items() if k != "PYTEST_DEBUG_TEMPROOT"}
        env.update(GITHUB_ENV=str(self.env_file), GITHUB_OUTPUT=str(self.output_file))
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--shm-dir", str(self.shm),
             "--mounts", str(self.mounts), "--min-free-mb", "1"],
            capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(f"PYTEST_DEBUG_TEMPROOT={self.shm}/pytest-temp\n",
                         self.env_file.read_text())
        self.assertEqual("in-memory=true\n", self.output_file.read_text())


class TheScriptsDefaults(unittest.TestCase):

    def test_the_contract_defaults(self):
        module = _load_script()
        args = module.parse_args([])
        self.assertEqual("/dev/shm", args.shm_dir)
        self.assertEqual("/proc/mounts", args.mounts)
        self.assertEqual(1024, args.min_free_mb)

    def test_the_tag_is_spelled_once_and_both_lines_use_it(self):
        module = _load_script()
        self.assertEqual("pytest-temp:", module.TAG)
        source = SCRIPT.read_text()
        self.assertEqual(1, source.count("pytest-temp:"), "the tag has a second spelling")
        module.TAG = "zz-tag:"
        self.assertTrue(module.in_memory_line("/r", 5).startswith("zz-tag: in-memory "))
        self.assertTrue(module.on_disk_line("noexec").startswith("zz-tag: on-disk "))

    def test_every_reason_is_one_the_contract_names(self):
        module = _load_script()
        self.assertEqual(set(REASONS), set(module.REASONS))


class PytestHonorsTheTemproot(unittest.TestCase):
    """Fails if pytest stops reading PYTEST_DEBUG_TEMPROOT."""

    def _tmp_path_of_a_real_session(self, work, temproot):
        (work / "pytest.ini").write_text("[pytest]\n")
        (work / "test_throwaway.py").write_text(textwrap.dedent("""
            def test_where(tmp_path):
                (tmp_path / "x").write_text("x")
                with open("where.txt", "w") as f:
                    f.write(str(tmp_path))
        """))
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTEST_DEBUG_TEMPROOT", "PYTEST_ADDOPTS")}
        if temproot is not None:
            env["PYTEST_DEBUG_TEMPROOT"] = str(temproot)
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
             "test_throwaway.py"],
            cwd=work, capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return Path((work / "where.txt").read_text())

    def test_tmp_path_lands_under_the_temproot_only_when_it_is_set(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            root = base / "root"
            root.mkdir()
            with_var = base / "with"
            with_var.mkdir()
            without = base / "without"
            without.mkdir()

            got = self._tmp_path_of_a_real_session(with_var, root)
            self.assertTrue(got.is_relative_to(root.resolve())
                            or got.is_relative_to(root), got)

            got = self._tmp_path_of_a_real_session(without, None)
            self.assertFalse(got.is_relative_to(root.resolve())
                             or got.is_relative_to(root), got)


class TheAction(unittest.TestCase):

    def setUp(self):
        self.doc = yaml.safe_load(ACTION.read_text())

    def _run_steps(self):
        return [s for s in self.doc["runs"]["steps"] if "run" in s]

    def test_is_composite_with_the_contract_input_and_output(self):
        self.assertEqual("composite", self.doc["runs"]["using"])
        self.assertEqual("1024", str(self.doc["inputs"]["min-free-mb"]["default"]))
        self.assertIn("in-memory", self.doc["outputs"])
        self.assertIn("outputs.in-memory", self.doc["outputs"]["in-memory"]["value"])

    def test_runs_the_script_with_no_path_flags_and_passes_min_free_mb(self):
        steps = self._run_steps()
        self.assertEqual(1, len(steps))
        step = steps[0]
        self.assertEqual("bash", step.get("shell"))
        run = step["run"]
        self.assertIn("python3", run)
        self.assertIn("pytest_temp.py", run)
        self.assertIn("github.action_path", run)
        for flag in ("--shm-dir", "--mounts", "--env-file", "--output-file"):
            self.assertNotIn(flag, run)
        self.assertIn("--min-free-mb", run)
        self.assertIn("inputs.min-free-mb", str(step.get("env", {})))
        self.assertNotIn("inputs.", run, "caller input interpolated into the shell")
        self.assertTrue(step.get("id"))
        self.assertIn(f"steps.{step['id']}.outputs.in-memory",
                      self.doc["outputs"]["in-memory"]["value"])

    def test_the_step_never_fails_the_job(self):
        step = self._run_steps()[0]
        # The script exits 0 in every case; nothing around it may turn a
        # failed side command into a red step.
        self.assertNotRegex(step["run"], r"\bset\s+-[a-z]*e")
        self.assertNotIn("exit 1", step["run"])


class TheProofCanQuoteTheLine(unittest.TestCase):

    def test_proof_reach_declares_the_tag(self):
        doc = json.loads(PROOF_REACH.read_text())
        entries = [e for e in doc["log_lines"] if e["tag"] == "pytest-temp:"]
        self.assertEqual(1, len(entries))
        self.assertEqual(".github/actions/pytest-temp-in-memory/pytest_temp.py",
                         entries[0]["printed_by"])
        self.assertEqual("TAG", entries[0]["constant"])
        self.assertIn(STEP_NAME, entries[0]["when"])


class TheReadme(unittest.TestCase):

    def test_documents_both_callers_and_the_step_name(self):
        text = README.read_text()
        self.assertIn("dreadnought-foundry/bureau-pipeline/.github/actions/"
                      "pytest-temp-in-memory@stable", text)
        self.assertIn("uses: ./.github/actions/pytest-temp-in-memory", text)
        self.assertIn(f"name: {STEP_NAME}", text)


if __name__ == "__main__":
    unittest.main()
