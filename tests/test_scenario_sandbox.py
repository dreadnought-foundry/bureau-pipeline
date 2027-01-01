"""The scenario run's sandbox: its declaration, its start and its stop (DRE-15423).

`scripts/scenario_sandbox.py` reads `.github/bureau/scenarios.json`, starts the
product's test sandbox and stops it. Every test here but `WaitUp`'s runs the
script as the workflow does, as a command from a throwaway product's root,
against a stub product: a Python file that prints what it is told to, records
what it was handed, and makes a child of its own. Nothing here needs the
network.

The product and the people are made up.
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import scenario_sandbox  # noqa: E402

SCRIPT = ROOT / "scripts" / "scenario_sandbox.py"
PY = shlex.quote(sys.executable)
DECLARATION = ".github/bureau/scenarios.json"

WEB_ONE = "test-sandbox: web http://localhost:4101"
WEB_TWO = "test-sandbox: web http://127.0.0.1:4102/staff"
UP = "test-sandbox: up http://127.0.0.1:4100"

#: The stub product. Arguments: how it behaves, then the lines it prints.
#: It records its pid, its child's and its environment, one JSON line a start.
STUB = """\
import json, os, signal, subprocess, sys, time
how, lines = sys.argv[1], sys.argv[2:]
if how == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(300)"],
    start_new_session=(how == "own-session"))
with open("starts.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"pids": [os.getpid(), child.pid], "cwd": os.getcwd(),
                         "env": dict(os.environ),
                         "home": os.listdir(os.environ["HOME"])}) + "\\n")
for line in lines:
    print(line, flush=True)
if how == "exit":
    sys.exit(3)
time.sleep(300)
"""


def alive(pid: int) -> bool:
    """Is `pid` running? One that has ended and waits to be reaped is not."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return not Path("/proc/self").exists()
    return stat.rpartition(")")[2].split()[0] not in ("Z", "X")


class Product(unittest.TestCase):
    """A throwaway product repository with the stub in it."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "orchard"
        (self.root / ".github/bureau").mkdir(parents=True)
        (self.root / "docs").mkdir()
        (self.root / "docs/tour.md").write_text("Sign in first.\n")
        (self.root / "stub.py").write_text(STUB)
        self.state = self.base / "state.json"
        # The script's own temporary folders go where the test's go.
        self.temp = self.base / "tmp"
        self.temp.mkdir()
        self.addCleanup(self.kill_everything)

    def kill_everything(self):
        for start in self.starts():
            for pid in start["pids"]:
                if alive(pid):
                    os.kill(pid, signal.SIGKILL)

    def starts(self) -> list:
        path = self.root / "starts.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def good(self, **changes) -> dict:
        data = {
            "start": f"{PY} stub.py serve {shlex.quote(WEB_ONE)} "
                     f"{shlex.quote(WEB_TWO)} {shlex.quote(UP)}",
            "start_seconds": 60,
            "people": [{"key": "picker", "kind": "a fruit picker"},
                       {"key": "owner", "kind": "the orchard's owner"}],
            "paths": ["web/", "api/**/*.py"],
            "guide": "docs/tour.md",
        }
        data.update(changes)
        return data

    def declare(self, data=None, **changes):
        data = self.good(**changes) if data is None else data
        (self.root / DECLARATION).write_text(json.dumps(data))

    def stub(self, how, *lines, **changes):
        words = " ".join(shlex.quote(line) for line in lines)
        self.declare(start=f"{PY} stub.py {how} {words}", **changes)

    def caller(self, env=None) -> dict:
        return {**(os.environ if env is None else env), "TMPDIR": str(self.temp)}

    def run_script(self, *args, env=None, python=(), cwd=None):
        return subprocess.run(
            [sys.executable, *python, str(SCRIPT), *map(str, args)],
            cwd=cwd or self.root, env=self.caller(env), capture_output=True, text=True, timeout=90)

    def start(self, *args, **kwargs):
        return self.run_script("start", "--state", self.state, *args, **kwargs)

    def stop(self):
        return self.run_script("stop", "--state", self.state)

    def read_state(self) -> dict:
        return json.loads(self.state.read_text())

    def assert_gone(self, start):
        left = [pid for pid in start["pids"] if alive(pid)]
        self.assertEqual(left, [], "a process of the start is still running")


class Check(Product):

    def refused(self, *named, data=None, **changes):
        self.declare(data, **changes)
        done = self.run_script("check")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        for name in named:
            self.assertIn(name, done.stderr)

    def test_a_good_file_passes(self):
        self.declare()
        done = self.run_script("check")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_guide_is_optional(self):
        data = self.good()
        del data["guide"]
        self.declare(data)
        self.assertEqual(self.run_script("check").returncode, 0)

    def test_the_file_can_be_named(self):
        self.declare()
        elsewhere = self.base / "other.json"
        elsewhere.write_text(json.dumps(self.good(start_seconds=901)))
        done = self.run_script("check", "--file", elsewhere)
        self.assertEqual(done.returncode, 1)
        self.assertIn(str(elsewhere), done.stderr)

    def test_a_missing_file_is_refused_by_path(self):
        done = self.run_script("check")
        self.assertEqual(done.returncode, 1)
        self.assertIn(DECLARATION, done.stderr)

    def test_a_file_that_is_not_json_is_refused(self):
        (self.root / DECLARATION).write_text("{")
        done = self.run_script("check")
        self.assertEqual(done.returncode, 1)
        self.assertIn(DECLARATION, done.stderr)

    def test_an_unknown_key_is_named(self):
        self.refused("color", color="red")

    def test_every_missing_key_is_named(self):
        for key in ("start", "start_seconds", "people", "paths"):
            with self.subTest(key=key):
                data = self.good()
                del data[key]
                self.refused(f"`{key}`", data=data)

    def test_a_person_with_an_unknown_or_missing_key_is_named(self):
        self.refused("people[0]", "shoe", people=[
            {"key": "picker", "kind": "a picker", "shoe": "boot"}])
        self.refused("people[1]", "kind", people=[
            {"key": "picker", "kind": "a picker"}, {"key": "owner"}])

    def test_a_repeated_person_key_is_named(self):
        self.refused("picker", "twice", people=[
            {"key": "picker", "kind": "a picker"},
            {"key": "picker", "kind": "another"}])

    def test_no_people_is_refused(self):
        self.refused("`people`", people=[])

    def test_empty_paths_are_refused(self):
        self.refused("`paths`", paths=[])

    def test_a_path_that_could_never_match_is_named(self):
        for path in ("/web", "../web", "./web", ""):
            with self.subTest(path=path):
                self.refused("paths[1]", paths=["web/", path])

    def test_start_seconds_over_900_or_not_a_positive_whole_number(self):
        for seconds in (901, 0, -1, 1.5, True, "60"):
            with self.subTest(seconds=seconds):
                self.refused("`start_seconds`", "900", start_seconds=seconds)
        self.declare(start_seconds=900)
        self.assertEqual(self.run_script("check").returncode, 0)

    def test_a_start_no_command_can_be_read_from_is_named(self):
        for start in ("", "   ", "run 'unclosed", 7):
            with self.subTest(start=start):
                self.refused("`start`", start=start)

    def test_a_guide_outside_the_repository_or_not_there_is_named(self):
        (self.base / "secret.md").write_text("no\n")
        for guide in ("docs/nowhere.md", "../secret.md", str(self.base / "secret.md")):
            with self.subTest(guide=guide):
                self.refused("`guide`", guide, guide=guide)


class Scope(Product):

    def scope(self, text, **kwargs):
        self.declare()
        changed = self.base / "changed.txt"
        if text is not None:
            changed.write_text(text)
        return self.run_script("scope", "--changed", changed, **kwargs)

    def test_a_match_is_in_scope(self):
        for path in ("web/src/app.ts", "api/v1/orders/list.py"):
            with self.subTest(path=path):
                done = self.scope(f"README.md\n{path}\n")
                self.assertEqual((done.returncode, done.stdout), (0, "in_scope=true\n"))

    def test_no_match_is_out_of_scope(self):
        done = self.scope("README.md\nwebsite/index.html\napi/v1/notes.txt\n")
        self.assertEqual((done.returncode, done.stdout), (0, "in_scope=false\n"))

    def test_the_globs_are_the_release_trains(self):
        # A surface's `paths` are plain git pathspecs: `*` crosses `/`.
        self.declare()
        changed = self.base / "changed.txt"
        changed.write_text("site/a/b/c.css\n")
        (self.root / DECLARATION).write_text(json.dumps(self.good(paths=["site/*.css"])))
        done = self.run_script("scope", "--changed", changed)
        self.assertEqual(done.stdout, "in_scope=true\n")

    def test_it_runs_with_nothing_pip_installed(self):
        done = self.scope("web/app.ts\n", python=("-S",))
        self.assertEqual((done.returncode, done.stdout), (0, "in_scope=true\n"), done.stderr)

    def test_a_missing_list_is_refused_and_answers_nothing(self):
        done = self.scope(None)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("changed.txt", done.stderr)

    def test_an_empty_list_is_refused_and_answers_nothing(self):
        for text in ("", "\n  \n"):
            with self.subTest(text=text):
                done = self.scope(text)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertIn("changed.txt", done.stderr)


class Start(Product):

    def test_the_state_file_holds_every_address_and_the_sandbox_runs_on(self):
        self.declare()
        done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        state = self.read_state()
        self.assertEqual(state["up"], "http://127.0.0.1:4100")
        self.assertEqual(state["web"], ["http://localhost:4101",
                                        "http://127.0.0.1:4102/staff"])
        (started,) = self.starts()
        self.assertEqual([alive(pid) for pid in started["pids"]], [True, True])
        self.assertEqual(Path(started["cwd"]), self.root)
        self.assertEqual(os.getpgid(started["pids"][0]), started["pids"][0])

    def failed(self, *said):
        done = self.start()
        self.assertEqual(done.returncode, 1, done.stdout)
        for text in said:
            self.assertIn(text, done.stderr)
        (started,) = self.starts()
        self.assert_gone(started)
        self.assertEqual(list(self.temp.iterdir()), [])
        self.assertNotIn("up", self.read_state())
        self.assertEqual(self.stop().returncode, 0)

    def test_an_early_exit_fails_with_the_last_lines(self):
        self.stub("exit", WEB_ONE, "the plum table is missing")
        self.failed("exited 3", "the plum table is missing")

    def test_no_up_line_in_time_fails_with_the_last_lines(self):
        self.stub("serve", WEB_ONE, "still planting", start_seconds=2)
        self.failed("2", "still planting")

    def test_an_up_line_with_no_address_fails(self):
        self.stub("serve", "test-sandbox: up")
        self.failed("test-sandbox: up")

    def test_an_address_on_another_machine_fails_with_the_host_named(self):
        for line, host in (
                ("test-sandbox: up https://orchard.example/", "orchard.example"),
                ("test-sandbox: web http://10.0.0.7:80", "10.0.0.7"),
                ("test-sandbox: up http://localhost.orchard.example:1/", "localhost.orchard.example"),
                ("test-sandbox: up http://localhost@orchard.example/", "orchard.example"),
                ("test-sandbox: up http://orchard.example\\@localhost/", "orchard.example"),
                ("test-sandbox: up ftp://localhost/", "ftp://localhost/")):
            with self.subTest(line=line):
                (self.root / "starts.jsonl").unlink(missing_ok=True)
                self.stub("serve", "planting", line)
                self.failed(host, "planting")

    def test_a_command_that_is_not_there_fails(self):
        self.declare(start="./no-such-sandbox")
        done = self.start()
        self.assertEqual(done.returncode, 1)
        self.assertIn("./no-such-sandbox", done.stderr)

    def test_a_bad_file_starts_nothing(self):
        self.declare(color="red")
        done = self.start()
        self.assertEqual(done.returncode, 1)
        self.assertIn("color", done.stderr)
        self.assertEqual(self.starts(), [])

    def test_a_second_start_over_a_running_one_is_refused(self):
        self.declare()
        self.assertEqual(self.start().returncode, 0)
        before = self.state.read_text()
        done = self.start()
        self.assertEqual(done.returncode, 1)
        self.assertIn("restart", done.stderr)
        self.assertEqual(self.state.read_text(), before)
        self.assertEqual(len(self.starts()), 1)


class WaitUp(unittest.TestCase):
    """An up line counts only while the start still runs. Called directly: a
    stub that prints and then exits would race the script's own poll."""

    def wait_up(self, code):
        """Wait on a start whose output holds the up line and whose exit code
        is `code`, None while it runs."""
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "output.log"
            output.write_text(UP + "\n")
            proc = mock.Mock(**{"poll.return_value": code})
            return scenario_sandbox._wait_up(proc, output, 60)

    def test_an_exit_after_the_up_line_has_failed(self):
        for code in (3, 0):
            with self.subTest(code=code):
                with self.assertRaisesRegex(scenario_sandbox.Failed, f"exited {code}"):
                    self.wait_up(code)

    def test_the_same_line_from_a_running_start_is_up(self):
        self.assertEqual(self.wait_up(None), {"up": "http://127.0.0.1:4100", "web": []})


class Environment(Product):

    CALLER = {
        "PATH": os.environ["PATH"], "LANG": "C.UTF-8", "HOME": "/home/caller",
        "TEST_SANDBOX_PORT": "8080", "KEEL_FIND_LINKS": "/caller/wheels",
        "GITHUB_TOKEN": "planted-github", "GH_TOKEN": "planted-gh",
        "LINEAR_API_KEY": "planted-linear", "ANTHROPIC_API_KEY": "planted-claude",
        "CLAUDE_CODE_OAUTH_TOKEN": "planted-oauth", "GITHUB_ENV": "/planted/env",
    }

    def seen(self) -> dict:
        return self.starts()[-1]["env"]

    def test_it_sees_exactly_the_named_variables(self):
        self.declare()
        packages = self.root / "wheels"
        packages.mkdir()
        # Relative on purpose: the sandbox may change directory.
        done = self.start("--packages", "wheels", env=self.CALLER)
        self.assertEqual(done.returncode, 0, done.stderr)
        seen = self.seen()
        self.assertEqual(set(seen), {"PATH", "LANG", "HOME", "TEST_SANDBOX_PORT",
                                     "KEEL_FIND_LINKS"})
        self.assertEqual(seen["PATH"], self.CALLER["PATH"])
        self.assertEqual(seen["LANG"], "C.UTF-8")
        self.assertEqual(seen["TEST_SANDBOX_PORT"], "0")
        self.assertEqual(seen["KEEL_FIND_LINKS"], str(packages))
        self.assertNotEqual(seen["HOME"], "/home/caller")
        self.assertEqual(self.starts()[-1]["home"], [])

        # A restart hands over the same, from its own caller's environment.
        again = self.run_script("restart", "--state", self.state, env=self.CALLER)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(set(self.seen()), set(seen))
        self.assertEqual(self.seen()["KEEL_FIND_LINKS"], str(packages))

    def test_the_packages_are_absent_when_none_are_given(self):
        self.declare()
        self.assertEqual(self.start(env=self.CALLER).returncode, 0)
        self.assertEqual(set(self.seen()), {"PATH", "LANG", "HOME", "TEST_SANDBOX_PORT"})

    def test_a_packages_folder_that_is_not_there_is_named(self):
        self.declare()
        done = self.start("--packages", "no-wheels")
        self.assertEqual(done.returncode, 1)
        self.assertIn("no-wheels", done.stderr)
        self.assertEqual(self.starts(), [])


class Stop(Product):

    def test_stop_leaves_no_process_and_is_safe_twice(self):
        self.declare()
        self.assertEqual(self.start().returncode, 0)
        done = self.stop()
        self.assertEqual(done.returncode, 0, done.stderr)
        (started,) = self.starts()
        self.assert_gone(started)
        self.assertEqual(list(self.temp.iterdir()), [])
        self.assertNotIn("up", self.read_state())
        self.assertEqual(self.stop().returncode, 0)

    def test_stop_with_no_state_file_has_nothing_to_do(self):
        self.assertEqual(self.stop().returncode, 0)

    def test_a_sandbox_that_ignores_sigterm_is_killed(self):
        self.stub("stubborn", UP)
        self.assertEqual(self.start().returncode, 0)
        self.assertEqual(self.stop().returncode, 0)
        self.assert_gone(self.starts()[0])

    @unittest.skipUnless(Path("/proc/self/environ").exists(), "needs /proc")
    def test_a_child_in_a_session_of_its_own_is_ended_too(self):
        # What a database server does when it puts itself in the background.
        self.stub("own-session", UP)
        self.assertEqual(self.start().returncode, 0)
        self.assertEqual(self.stop().returncode, 0)
        self.assert_gone(self.starts()[0])

    def test_a_start_that_was_cut_off_can_still_be_stopped(self):
        # A canceled job kills `start` while it waits for the up line.
        self.stub("serve", WEB_ONE)
        waiting = subprocess.Popen(
            [sys.executable, str(SCRIPT), "start", "--state", str(self.state)],
            cwd=self.root, env=self.caller(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 30
        while not self.starts() and time.monotonic() < deadline:
            time.sleep(0.05)
        waiting.kill()
        waiting.wait()
        self.assertTrue(alive(self.starts()[0]["pids"][0]))
        self.assertEqual(self.stop().returncode, 0)
        self.assert_gone(self.starts()[0])

    def test_a_state_file_nobody_can_read_is_an_error(self):
        for text in ("{", "[]", '{"pgid": 1}', '{"pgid": "x"}'):
            with self.subTest(text=text):
                self.state.write_text(text)
                done = self.stop()
                self.assertEqual(done.returncode, 1)
                self.assertIn(str(self.state), done.stderr)


class Restart(Product):

    def restart(self, **kwargs):
        return self.run_script("restart", "--state", self.state, **kwargs)

    def test_restart_ends_the_first_and_writes_the_new_addresses(self):
        self.declare()
        self.assertEqual(self.start().returncode, 0)
        self.stub("serve", "test-sandbox: up http://localhost:5200")
        # From anywhere: the agent's own directory is not the repository's root.
        done = self.restart(cwd=self.base)
        self.assertEqual(done.returncode, 0, done.stderr)
        first, second = self.starts()
        self.assert_gone(first)
        self.assertEqual([alive(pid) for pid in second["pids"]], [True, True])
        self.assertEqual(Path(second["cwd"]), self.root)
        self.assertNotEqual(first["env"]["HOME"], second["env"]["HOME"])
        state = self.read_state()
        self.assertEqual((state["up"], state["web"]), ("http://localhost:5200", []))
        self.assertEqual(self.stop().returncode, 0)
        self.assert_gone(second)

    def test_a_restart_that_fails_leaves_nothing_and_can_be_tried_again(self):
        self.declare()
        self.assertEqual(self.start().returncode, 0)
        self.stub("exit", "no fruit")
        done = self.restart()
        self.assertEqual(done.returncode, 1)
        self.assertIn("no fruit", done.stderr)
        for started in self.starts():
            self.assert_gone(started)
        self.assertNotIn("up", self.read_state())
        self.declare()
        self.assertEqual(self.restart().returncode, 0)
        self.assertIn("up", self.read_state())

    def test_restart_with_no_state_file_is_an_error(self):
        self.declare()
        done = self.restart()
        self.assertEqual(done.returncode, 1)
        self.assertIn(str(self.state), done.stderr)


class TheDocument(unittest.TestCase):

    def test_it_holds_the_schema_the_two_lines_and_the_rule(self):
        text = (ROOT / "docs/scenario-run.md").read_text(encoding="utf-8")
        for said in (DECLARATION, '"start"', '"start_seconds"', '"people"', '"paths"',
                     '"guide"', "test-sandbox: web <url>", "test-sandbox: up <url>",
                     "This is a record. It holds no merge and no release."):
            with self.subTest(said=said):
                self.assertIn(said, text)


if __name__ == "__main__":
    unittest.main()
