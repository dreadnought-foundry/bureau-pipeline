"""RED-first tests for the library update's exception from the commit order
(DRE-14357).

A job will bring each new version of Keel, the shared library, into every app:
it raises the version numbers and rewrites the lists that go with them. There
is no test to write first for a version number, and the finding is the commit
ORDER, which no added commit clears (DRE-2694).

The CEO decided it on 2026-12-31 (DRE-14357), within these limits: only the
robot's own commits, on its own branch, and only version numbers, the
library's packed files and the lists that go with them. As soon as anybody else adds something, the check applies
again. So every test here that isn't the plain update expects the check.

The files are the five the job may write today. It writes no web or phone
package yet, so those are checked like anything else.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import check_tdd_commits  # noqa: E402
from test_tdd_commit_check import BOT, GitRepoMixin  # noqa: E402

BRANCH = "bot/keel-updates"

PYPROJECT = '''[project]
name = "example"
dependencies = [
    "fastapi>=0.120",
    # Keel's events.
    "keel-events==1.4.0",
    "keel-email-kit==1.1.0",
]

[tool.pytest.ini_options]
addopts = "-q"
'''
PINNED = PYPROJECT.replace("keel-events==1.4.0", "keel-events==1.5.0")

CLI = '''[project]
name = "example-cli"
dependencies = [
    "keel-cli==1.1.0",
]
'''

ROOT_LIST = '''[dependency-groups]
dev = [
    "keel-testing==0.4.0"
]
'''

WHEELS = (
    "# The checksum of each Keel package, by its file.\n"
    + "a" * 64 + "  keel_email_kit-1.1.0-py3-none-any.whl\n"
    + "b" * 64 + "  keel_events-1.4.0-py3-none-any.whl\n")
NEW_WHEELS = WHEELS.replace(
    "b" * 64 + "  keel_events-1.4.0", "c" * 64 + "  keel_events-1.5.0")

VERSIONS = '''{
  "server": {
    "keel-email-kit": "1.1.0",
    "keel-events": "1.4.0"
  },
  "web": {
    "@keel/design-system": "2.20.1"
  },
  "phone": {}
}
'''
NEW_VERSIONS = VERSIONS.replace('"1.4.0"', '"1.5.0"')

BEFORE = {
    "backend/pyproject.toml": PYPROJECT,
    "cli/pyproject.toml": CLI,
    "pyproject.toml": ROOT_LIST,
    "backend/keel-wheels.txt": WHEELS,
    "keel.json": VERSIONS,
}


class KeelUpdatesTest(GitRepoMixin, unittest.TestCase):
    """Against a real (temp) git repo, through the script CI runs."""

    def setUp(self):
        super().setUp()
        for path, text in BEFORE.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "the app before the update")
        self.git("checkout", "-q", "-b", BRANCH)

    def start_again(self):
        self.git("checkout", "-q", "-B", BRANCH, "main")

    def commit_as(self, author, msg="chore: Keel updates"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg,
                 "--author", f"{author} <{author}@users.noreply.github.com>")

    def write_update(self):
        """What one update changes: the pins and the two lists."""
        self.write("backend/pyproject.toml", PINNED)
        self.write("cli/pyproject.toml", CLI.replace("1.1.0", "1.2.0"))
        self.write("pyproject.toml", ROOT_LIST.replace("0.4.0", "0.4.1"))
        self.write("backend/keel-wheels.txt", NEW_WHEELS)
        self.write("keel.json", NEW_VERSIONS)

    def check(self, head_ref=BRANCH, author=BOT):
        return self.run_check(head_ref=head_ref, author=author)

    def assert_excused(self, p):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("exempt: the library update", p.stdout)
        self.assertIn(BRANCH, p.stdout)

    def assert_checked(self, p):
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(check_tdd_commits.FAILURE_MESSAGE, p.stdout)
        self.assertNotIn("exempt: the library update", p.stdout)

    # --- the plain update ------------------------------------------------

    def test_the_robots_update_needs_no_test_first(self):
        self.write_update()
        self.commit_as(BOT)
        self.assert_excused(self.check())

    def test_a_second_version_added_to_the_open_update_is_excused_too(self):
        self.write_update()
        self.commit_as(BOT)
        self.write("backend/pyproject.toml",
                   PINNED.replace("keel-email-kit==1.1.0",
                                  "keel-email-kit==1.1.1"))
        self.commit_as(BOT, "chore: one more Keel update")
        self.assert_excused(self.check())

    # --- who and where ---------------------------------------------------

    def test_anybody_elses_pull_request_is_checked(self):
        # The branch name and the commits' author are free text. Who opened
        # the pull request is GitHub's answer, so a borrowed name buys nothing.
        self.write_update()
        self.commit_as(BOT)
        for opener in ("mallory", "agent-bureau-bot-3", "agent-bureau-qa-bot",
                       "not-agent-bureau-bot"):
            with self.subTest(opener=opener):
                self.assert_checked(self.check(author=opener))

    def test_an_unknown_opener_is_checked(self):
        self.write_update()
        self.commit_as(BOT)
        self.assert_checked(self.check(author=None))

    def test_any_other_branch_is_checked(self):
        # `bot/keel-waiting` holds what a person has to look at first, and a
        # crew takes a version over onto a card's own branch. The CEO's yes
        # covers neither.
        self.write_update()
        self.commit_as(BOT)
        for ref in ("bot/keel-waiting", "bot/keel-updates-2",
                    "bot/keel-updates/x", "x/bot/keel-updates",
                    "agent/DRE-1-keel-updates", "main", None):
            with self.subTest(ref=ref):
                self.assert_checked(self.check(head_ref=ref))

    def test_one_commit_by_anybody_else_ends_it(self):
        self.write_update()
        self.commit_as(BOT)
        self.write("keel.json", VERSIONS.replace('"1.4.0"', '"1.5.1"'))
        self.commit_as("alice", "fix: the list by hand")
        self.assert_checked(self.check())

    # --- what ------------------------------------------------------------
    # The robot's name stands on other crews' commits as well, so the name
    # alone can't tell an update from a repair. What changed can.

    def test_any_other_file_ends_it_even_under_the_robots_name(self):
        for path in (
            "backend/app/main.py",
            "web/src/App.tsx",
            "backend/keel_wheels.py",
            "backend/keel-wheels.txt.py",
            "backend/keel.json",
            "keel-wheels.txt",
            "backend/requirements.txt",
            "sandbox/pyproject.toml",
            "x/backend/pyproject.toml",
            # Not written by the job yet.
            "web/package.json",
            "web/package-lock.json",
            "web/keel/keel-design-system-2.21.0.tgz",
            "mobile/package.json",
        ):
            with self.subTest(path=path):
                self.start_again()
                self.write_update()
                self.commit_as(BOT)
                self.write(path, "something else")
                self.commit_as(BOT, "fix: something else")
                p = self.check()
                self.assert_checked(p)
                self.assertIn(path, p.stdout)

    def test_files_that_need_no_test_by_themselves_end_it_too(self):
        # A workflow, a document or a test isn't code to this check, so it
        # could ride along unseen. The update carries none of them.
        for path in (".github/workflows/ci.yml", "docs/notes.md",
                     "config/x.json", "tests/test_x.py"):
            with self.subTest(path=path):
                self.start_again()
                self.write_update()
                self.write(path, "something else")
                self.commit_as(BOT)
                self.assert_checked(self.check())

    def test_another_line_in_a_package_list_ends_it(self):
        for name, text in (
            ("another package",
             PINNED.replace("fastapi>=0.120", "fastapi>=0.121")),
            ("a setting", PINNED.replace('"-q"', '"-q -x"')),
            ("a comment", PINNED.replace("# Keel's events.", "# Events.")),
            ("a new Keel package",
             PINNED.replace('    "keel-email-kit',
                            '    "keel-push==1.0.0",\n    "keel-email-kit')),
            ("a Keel package taken out",
             PINNED.replace('    "keel-email-kit==1.1.0",\n', "")),
            ("another name on the line",
             PINNED.replace("keel-events==", "keel-event==")),
            ("a range for a version",
             PINNED.replace("keel-events==1.5.0", "keel-events>=1.5.0")),
            ("something behind the version",
             PINNED.replace("keel-events==1.5.0",
                            "keel-events==1.5.0 @ https://example.com/x")),
            ("a second package on the line",
             PINNED.replace('"keel-events==1.5.0",',
                            '"keel-events==1.5.0", "other==1.0.0",')),
        ):
            with self.subTest(name):
                self.assertNotEqual(text, PINNED)
                self.start_again()
                self.write_update()
                self.write("backend/pyproject.toml", text)
                self.commit_as(BOT)
                p = self.check()
                self.assert_checked(p)
                self.assertIn("backend/pyproject.toml", p.stdout)

    def test_the_two_other_package_lists_are_read_the_same_way(self):
        for path, text in (("cli/pyproject.toml", CLI),
                           ("pyproject.toml", ROOT_LIST)):
            with self.subTest(path=path):
                self.start_again()
                self.write_update()
                self.write(path, text + '\n[tool.x]\ny = "z"\n')
                self.commit_as(BOT)
                p = self.check()
                self.assert_checked(p)
                self.assertIn(path, p.stdout)

    def test_a_package_list_that_is_new_or_gone_ends_it(self):
        # Nothing to compare it with, so nothing shows that only a version
        # number changed.
        (self.repo / "cli/pyproject.toml").unlink()
        self.commit_as(BOT)
        self.assertNotIn("exempt: the library update", self.check().stdout)
        self.git("branch", "-f", "main", "HEAD")
        self.write_update()
        self.commit_as(BOT)
        p = self.check()
        self.assert_checked(p)
        self.assertIn("cli/pyproject.toml", p.stdout)

    def test_a_change_put_in_and_taken_out_again_ends_it(self):
        # Each commit is read, not only the sum of them.
        self.write_update()
        self.commit_as(BOT)
        self.write("backend/app/main.py", "x = 1\n")
        self.commit_as(BOT, "fix: try something")
        (self.repo / "backend/app/main.py").unlink()
        self.commit_as(BOT, "fix: take it out again")
        self.assert_checked(self.check())

    # --- the two lists ---------------------------------------------------

    def assert_list_ends_it(self, path, cases):
        for name, text in cases:
            with self.subTest(name):
                self.start_again()
                self.write_update()
                self.assertNotEqual((self.repo / path).read_text(), text)
                self.write(path, text)
                self.commit_as(BOT)
                p = self.check()
                self.assert_checked(p)
                self.assertIn(path, p.stdout)

    def test_the_list_of_versions_changes_only_in_its_versions(self):
        self.assert_list_ends_it("keel.json", (
            ("a package added", NEW_VERSIONS.replace(
                '    "keel-events"', '    "keel-db": "1.0.0",\n'
                                     '    "keel-events"')),
            ("a package taken out", NEW_VERSIONS.replace(
                '    "keel-email-kit": "1.1.0",\n', "")),
            ("another key", NEW_VERSIONS.replace(
                '  "phone": {}', '  "phone": {},\n  "x": "y"')),
            ("no version number", NEW_VERSIONS.replace("1.5.0", "latest")),
            ("another name", NEW_VERSIONS.replace("keel-events", "events")),
            ("something else altogether", "x = 1\n"),
        ))

    def test_the_list_of_checksums_holds_nothing_else(self):
        self.assert_list_ends_it("backend/keel-wheels.txt", (
            ("a line of another kind", NEW_WHEELS + "x = 1\n"),
            ("another package", NEW_WHEELS + "d" * 64
             + "  other-1.0.0-py3-none-any.whl\n"),
            ("a short checksum", NEW_WHEELS + "d" * 12
             + "  keel_db-1.0.0-py3-none-any.whl\n"),
            ("a comment added", "# one more\n" + NEW_WHEELS),
            ("a comment changed", NEW_WHEELS.replace("# The", "# A")),
        ))

    def test_checksums_may_come_go_and_move(self):
        # A raised package's old file goes, and the list is sorted anew.
        header, *files = NEW_WHEELS.splitlines(keepends=True)
        self.write_update()
        self.write("backend/keel-wheels.txt",
                   header + files[1] + "d" * 64
                   + "  keel_db-1.0.0-py3-none-any.whl\n")
        self.commit_as(BOT)
        self.assert_excused(self.check())

    def test_a_list_that_is_gone_or_a_link_ends_it(self):
        for path in BEFORE:
            for name in ("gone", "a link", "a program"):
                with self.subTest(path=path, now=name):
                    self.start_again()
                    self.write_update()
                    there = self.repo / path
                    text = there.read_text()
                    if name == "a program":
                        there.chmod(0o755)
                    else:
                        there.unlink()
                    if name == "a link":
                        # It reads like the list and leads somewhere else.
                        there.symlink_to(text if len(text) < 200 else "x")
                    self.commit_as(BOT)
                    p = self.check()
                    self.assert_checked(p)
                    self.assertIn(path, p.stdout)

    def test_a_list_that_is_new_ends_it(self):
        for path in ("keel.json", "backend/keel-wheels.txt"):
            (self.repo / path).unlink()
        self.commit_as(BOT)
        self.git("branch", "-f", "main", "HEAD")
        self.write_update()
        self.commit_as(BOT)
        self.assert_checked(self.check())

    def test_program_code_beside_a_version_number_ends_it(self):
        self.write_update()
        self.write("backend/app/main.py", "x = 1\n")
        self.commit_as(BOT)
        p = self.check()
        self.assert_checked(p)
        self.assertIn("backend/app/main.py", p.stdout)

    def test_a_persons_commit_before_the_robots_ends_it(self):
        self.write("keel.json", BEFORE["keel.json"].replace("1.4.0", "1.4.1"))
        self.commit_as("alice", "fix: the list by hand")
        self.write_update()
        self.commit_as(BOT)
        self.assert_checked(self.check())

    # --- the branch as a whole -------------------------------------------
    # `main` moves while an update is open, and "Update branch" merges it in.
    # The whole difference to `main` has to stay a library update as well.

    def update_with_main_merged(self, also=()):
        """An update, then `main`, which has moved on, merged into it. `also`
        names files and their text, written inside the merge commit itself."""
        self.write_update()
        self.commit_as(BOT)
        self.git("checkout", "-q", "main")
        self.write("backend/app/other.py", "y = 2\n")
        self.write("backend/pyproject.toml",
                   PYPROJECT.replace("fastapi>=0.120", "fastapi>=0.121"))
        self.commit_as("alice", "feat: somebody else's work, already in main")
        self.git("checkout", "-q", BRANCH)
        self.git("merge", "-q", "--no-ff", "--no-commit", "main")
        for path, text in dict(also).items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Merge branch 'main'")

    def test_main_merged_in_as_it_is_stays_excused(self):
        self.update_with_main_merged()
        self.assert_excused(self.check())

    def test_program_code_added_inside_the_merge_ends_it(self):
        self.update_with_main_merged({"backend/app/main.py": "x = 1\n"})
        p = self.check()
        self.assert_checked(p)
        self.assertIn("backend/app/main.py", p.stdout)

    def test_another_line_changed_inside_the_merge_ends_it(self):
        self.update_with_main_merged({
            "backend/pyproject.toml":
                PINNED.replace("fastapi>=0.120", "fastapi>=0.121")
                      .replace('"-q"', '"-q -x"')})
        p = self.check()
        self.assert_checked(p)
        self.assertIn("backend/pyproject.toml", p.stdout)

    def test_mains_own_work_changed_inside_the_merge_ends_it(self):
        self.update_with_main_merged({"backend/app/other.py": "y = 3\n"})
        p = self.check()
        self.assert_checked(p)
        self.assertIn("backend/app/other.py", p.stdout)

    def test_a_repair_passes_on_a_cards_branch_with_its_test_first(self):
        # On the robot's branch the first code commit is the robot's own, with
        # no test before it. So a repair goes onto a card's branch.
        self.git("checkout", "-q", "-b", "agent/DRE-1-keel-by-hand")
        self.write("tests/test_update.py", "def test_x(): assert False\n")
        self.commit_as(BOT, "test(DRE-1): RED")
        self.write_update()
        self.write("backend/app/main.py", "x = 1\n")
        self.commit_as(BOT, "feat(DRE-1): the update and its repair")
        p = self.check(head_ref="agent/DRE-1-keel-by-hand")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("exempt: the library update", p.stdout)

    def test_a_copy_without_the_common_commit_cannot_be_judged(self):
        # A shortened copy can hold both ends and not the commit they share.
        # That is "cannot evaluate", never a broken rule on the branch.
        self.write_update()
        self.commit_as(BOT)
        self.git("checkout", "-q", "--orphan", "elsewhere")
        self.git("commit", "-q", "-m", "a start of its own")
        self.git("checkout", "-q", BRANCH)
        p = self.run_check(base="elsewhere", head_ref=BRANCH, author=BOT)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertRegex(p.stderr, r"git failed: \S")
        self.assertNotIn("Traceback", p.stdout + p.stderr)

    def test_a_branch_with_no_commits_is_not_called_an_update(self):
        self.assertNotIn("exempt: the library update", self.check().stdout)


class StandardTest(unittest.TestCase):
    def test_the_written_standard_says_it_too(self):
        text = " ".join((ROOT / "standards" / "engineering.md")
                        .read_text(encoding="utf-8").split())
        self.assertIn("`bot/keel-updates`", text)
        self.assertIn("DRE-14357", text)


if __name__ == "__main__":
    unittest.main()
