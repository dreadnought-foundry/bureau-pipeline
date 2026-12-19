"""RED-first tests: a mirror check that ran and failed says so (DRE-11449).

On 2026-12-18 the `stable` channel stopped for hours behind a message that
sent people the wrong way. Promote Channel run 50361021621 (candidate
46fe680) ran agent-bureau's 76 mirror tests, and two in
`console/backend/tests/test_release_row.py` failed for a real reason. While
the check was building its result it crashed: one of that test file's string
literals is a sentence of prose with a `/` in it, `mirrored_files` read it as
a path, and `Path.is_file()` raised `OSError: [Errno 36] File name too long`
on Python 3.12. No result file was written, so the promotion said the check
"could not run" and that "a person's force is the way past it" — and forcing
would have promoted the break.

These tests hold three things apart:

  * `mirrored_files` never raises on a literal that is not a usable path;
  * a crash while the result is built still leaves a result that says the
    tests ran and names every failing test id;
  * the promotion's refusal for a FAILED check names the failing tests and
    never offers a person's force, which belongs to a check that did not run.
"""

import contextlib
import errno
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import mirror_check  # noqa: E402
import promote_channel  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "mirror-check"

CANDIDATE = "c" * 40
STABLE = "5" * 40
AGENT_BUREAU = "a" * 40
VERDICTS = "config/routing-verdicts.json"

#: The failing test file of run 50361021621, and its two failing tests.
RELEASE_ROW = "console/backend/tests/test_release_row.py"
FAILING = (f"{RELEASE_ROW}::test_a_rollback_to_a_missing_tag_is_refused",
           f"{RELEASE_ROW}::test_a_rollback_names_the_release_it_returns_to")

#: A sentence of prose shaped like the one that crashed the check: longer
#: than the 255 characters a file name may be, with a `/` in it, and inside
#: the 300 characters `mirrored_files` will consider at all.
PROSE = (
    "console is not rolled back to `agent-bureau-console-v1.6.34`: "
    "`rollback_to` must name a tag that exists on the console's release "
    "train, and this one names a tag the train never cut, so the row says "
    "the rollback was refused and names the release it stays on instead"
    "/the train"
)

#: What marks the candidate's checkout, so the stand-in run can tell which
#: tree sits at `<agent-bureau>/.bureau-pipeline` when it is called.
CANDIDATE_MARK = "CANDIDATE_MARK"


def _test_file_text():
    return (
        "import os\n"
        "from pathlib import Path\n"
        "PIPELINE = Path(os.environ['BUREAU_PIPELINE_DIR'])\n"
        f"REFUSED = {PROSE!r}\n"
        "def test_a_rollback_to_a_missing_tag_is_refused():\n"
        "    assert (PIPELINE / 'config' / 'routing-verdicts.json').is_file()\n"
        "def test_a_rollback_names_the_release_it_returns_to():\n"
        "    assert REFUSED\n"
    )


class _Tree:
    """agent-bureau with the candidate inside it and `stable` beside it, and
    the release-row test file of run 50361021621 written in."""

    def __init__(self, test):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.agent_bureau = base / "agent-bureau"
        shutil.copytree(FIXTURES / "agent-bureau", self.agent_bureau)
        self.candidate = self.agent_bureau / mirror_check.PIPELINE_DIRNAME
        shutil.copytree(FIXTURES / "bureau-pipeline-new", self.candidate)
        (self.candidate / CANDIDATE_MARK).write_text("candidate\n")
        self.stable = base / "bureau-pipeline-stable"
        shutil.copytree(FIXTURES / "bureau-pipeline-old", self.stable)
        self.test_file = self.agent_bureau / RELEASE_ROW
        self.test_file.parent.mkdir(parents=True, exist_ok=True)
        self.test_file.write_text(_test_file_text())

    def check(self):
        return mirror_check.check(
            self.agent_bureau, self.stable, candidate=CANDIDATE,
            stable_sha=STABLE, agent_bureau_sha=AGENT_BUREAU,
            python=sys.executable)


def _fake_run(root, targets, *, python, timeout):
    """A stand-in pytest: the two release-row tests fail on the candidate and
    pass on `stable`; every other test passes on both."""
    on_candidate = (Path(root) / mirror_check.PIPELINE_DIRNAME
                    / CANDIDATE_MARK).is_file()
    results = {}
    for target in targets:
        if target == RELEASE_ROW:
            for nodeid in FAILING:
                results[nodeid] = "failed" if on_candidate else "passed"
        else:
            results[f"{target}::test_it"] = "passed"
    red = sum(1 for v in results.values() if v == "failed")
    return {"results": results,
            "totals": {"passed": len(results) - red, "failed": red,
                       "errors": 0, "skipped": 0}}


@contextlib.contextmanager
def _stand_in_pytest():
    with mock.patch.object(mirror_check, "run_pytest", _fake_run), \
            mock.patch.object(mirror_check, "pytest_starts", lambda *a, **k: None):
        yield


class ProseIsNotAPathTest(unittest.TestCase):
    def test_a_long_sentence_with_a_slash_is_not_a_mirrored_file(self):
        self.assertGreater(len(PROSE), 255)
        self.assertIn("/", PROSE)
        self.assertGreater(len(PROSE.split("/")[0]), 255)
        # Inside the length `mirrored_files` considers, so the path is tried.
        self.assertLessEqual(len(PROSE), 300)
        tree = _Tree(self)
        found = mirror_check.mirrored_files(tree.test_file, tree.candidate)
        self.assertNotIn(PROSE, found)
        # The real path the same file names is still read.
        self.assertEqual(found, [VERDICTS])

    def test_a_name_the_file_system_refuses_is_simply_not_a_file(self):
        """Python 3.13 onward swallows ENAMETOOLONG inside `is_file`; 3.12,
        the interpreter the check runs on, raises it. Raised here on every
        interpreter, an OSError or a ValueError reads as `not a file`."""
        tree = _Tree(self)
        for exc in (OSError(errno.ENAMETOOLONG, "File name too long"),
                    ValueError("embedded null byte")):
            with self.subTest(exc=type(exc).__name__), \
                    mock.patch.object(Path, "is_file", side_effect=exc):
                self.assertEqual(
                    mirror_check.mirrored_files(tree.test_file, tree.candidate),
                    [])

    def test_a_genuine_io_fault_is_reported_not_swallowed(self):
        """A permission error on the candidate checkout is a real fault, not
        a name the file system refuses: the entry still degrades, but the
        fault reaches the log rather than the silent list."""
        tree = _Tree(self)
        fault = OSError(errno.EACCES, "Permission denied")
        err = io.StringIO()
        with mock.patch.object(Path, "is_file", side_effect=fault), \
                contextlib.redirect_stderr(err):
            found = mirror_check.mirrored_files(tree.test_file, tree.candidate)
        self.assertEqual(found, [])
        self.assertIn("Permission denied", err.getvalue())

    def test_a_name_too_long_is_not_reported_as_a_fault(self):
        """Prose that is too long to be a file name is expected, every run;
        logging it would bury the real faults."""
        tree = _Tree(self)
        refused = OSError(errno.ENAMETOOLONG, "File name too long")
        err = io.StringIO()
        with mock.patch.object(Path, "is_file", side_effect=refused), \
                contextlib.redirect_stderr(err):
            mirror_check.mirrored_files(tree.test_file, tree.candidate)
        self.assertEqual(err.getvalue(), "")


class FailedNotBlockedTest(unittest.TestCase):
    def _assert_failed_naming_both(self, result):
        self.assertEqual(result["status"], mirror_check.MIRROR_FAILED, result["why"])
        self.assertNotEqual(result["status"], mirror_check.MIRROR_BLOCKED)
        self.assertEqual(sorted(e["test"] for e in result["failing"]),
                         sorted(FAILING))

    def test_two_failing_tests_in_a_file_holding_prose_read_as_failed(self):
        tree = _Tree(self)
        with _stand_in_pytest():
            result = tree.check()
        self._assert_failed_naming_both(result)
        for entry in result["failing"]:
            self.assertNotIn(PROSE, entry["mirrors"])

    def test_a_crash_building_one_entry_still_names_every_failing_test(self):
        tree = _Tree(self)
        real = mirror_check._entry

        def crashing(root, nodeid):
            if nodeid == FAILING[0]:
                raise OSError(errno.ENAMETOOLONG, "File name too long")
            return real(root, nodeid)

        with _stand_in_pytest(), mock.patch.object(mirror_check, "_entry", crashing):
            result = tree.check()
        self._assert_failed_naming_both(result)

    def test_the_run_command_writes_a_failed_result_when_an_entry_crashes(self):
        """The promotion reads the result file; a crash that leaves none is
        what read as `the check did not run`."""
        tree = _Tree(self)
        out = tree.agent_bureau.parent / "mirror_result.json"

        def crashing(root, nodeid):
            raise OSError(errno.ENAMETOOLONG, "File name too long")

        with _stand_in_pytest(), \
                mock.patch.object(mirror_check, "_entry", crashing), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code = mirror_check.main([
                "run", "--agent-bureau", str(tree.agent_bureau),
                "--stable", str(tree.stable), "--candidate", CANDIDATE,
                "--stable-sha", STABLE, "--agent-bureau-sha", AGENT_BUREAU,
                "--out", str(out)])
        self.assertEqual(code, 0)
        self._assert_failed_naming_both(json.loads(out.read_text()))


SHA = "b" * 40
FORCE = "a person's force"


def _refusal(mirror):
    promoting = promote_channel.Decision(
        True, f"promoting stable to {SHA}.", promote_channel.OUTCOME_PROMOTING)
    return promote_channel.with_mirror(promoting, mirror, sha=SHA)


def _mirror(status, *, failing=(), why=""):
    return {"status": status, "why": why, "candidate": SHA, "stable": STABLE,
            "agent_bureau_sha": AGENT_BUREAU, "tests": 76, "seconds": 240,
            "failing": [{"test": t, "mirrors": []} for t in failing],
            "already_red": []}


class RefusalWordingTest(unittest.TestCase):
    def test_a_failed_check_names_the_tests_and_offers_no_force(self):
        d = _refusal(_mirror(mirror_check.MIRROR_FAILED, failing=FAILING))
        self.assertFalse(d.promote)
        self.assertEqual(d.outcome, promote_channel.OUTCOME_MIRROR_FAILED)
        for nodeid in FAILING:
            self.assertIn(nodeid, d.reason)
        self.assertNotIn("force", d.reason.lower())
        self.assertNotIn("could not run", d.reason)

    def test_only_a_check_that_did_not_run_offers_a_persons_force(self):
        for mirror in (None, _mirror(mirror_check.MIRROR_BLOCKED,
                                     why="pytest ran past its time limit of 60s")):
            with self.subTest(mirror=bool(mirror)):
                d = _refusal(mirror)
                self.assertFalse(d.promote)
                self.assertEqual(d.outcome, promote_channel.OUTCOME_MIRROR_BLOCKED)
                self.assertIn(f"{FORCE} is the way past it", d.reason)
                self.assertIn("could not run", d.reason)

    def test_the_two_wordings_are_held_apart(self):
        failed = _refusal(_mirror(mirror_check.MIRROR_FAILED, failing=FAILING))
        blocked = _refusal(_mirror(mirror_check.MIRROR_BLOCKED, why="no checkout"))
        self.assertNotEqual(failed.outcome, blocked.outcome)
        self.assertIn(FORCE, blocked.reason)
        self.assertNotIn(FORCE, failed.reason)

    def test_a_crash_building_the_result_reaches_the_refusal(self):
        """The sentence a crash while building the result writes into `why`
        is carried into the summary every reader sees, not left in stdout
        and the artifact alone."""
        why = ("the tests ran; building the result crashed "
               "(OSError: [Errno 36] File name too long)")
        mirror = _mirror(mirror_check.MIRROR_FAILED, failing=FAILING, why=why)
        summary = promote_channel.mirror_summary(mirror)
        self.assertIn(why, summary)
        for nodeid in FAILING:
            self.assertIn(nodeid, summary)
        self.assertLessEqual(len(summary.encode("utf-8")),
                             promote_channel.MIRROR_SUMMARY_MAX_BYTES)
        d = _refusal(mirror)
        self.assertIn(why, d.reason)
        self.assertNotIn(FORCE, d.reason)

    def test_a_crash_sentence_of_any_length_stays_inside_the_bound(self):
        mirror = _mirror(mirror_check.MIRROR_FAILED, failing=FAILING,
                         why="the tests ran; building the result crashed (" +
                             "x" * 5000 + ")")
        summary = promote_channel.mirror_summary(mirror)
        self.assertIn(promote_channel.OUTCOME_MIRROR_FAILED, summary)
        self.assertIn(promote_channel.MIRROR_RESULT_FILE, summary)
        self.assertLessEqual(len(summary.encode("utf-8")),
                             promote_channel.MIRROR_SUMMARY_MAX_BYTES)


if __name__ == "__main__":
    unittest.main()
