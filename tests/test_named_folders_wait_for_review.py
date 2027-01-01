"""A prelaunch project can have every change wait for its review, except in the folders it opens.

It says so in `.github/bureau/merge-recheck.json`: `"review_first_except": ["docs/"]`. A change
that touches anything outside those folders needs the critic's APPROVE for its own version, as in
a live project. A folder nobody thought of, or one misspelled in the list, waits. Every other rule
of a prelaunch project stays: a red `main` with its repair in flight still holds the change. A
project without the setting works as before, and switching it on later is a change to that file
alone.
"""
import contextlib
import io
import json
import subprocess  # nosec B404 — fixed argv, our own script
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import merge_gate  # noqa: E402
import order_sensitive_refresh as settings  # noqa: E402
import private_fix  # noqa: E402
import release_stage  # noqa: E402
import serious_word  # noqa: E402
import test_merge_gate_prelaunch as gate_world  # noqa: E402
import test_merge_set_end_to_end as sets  # noqa: E402
import test_verdict_cause_tag as cause_world  # noqa: E402
from test_merge_gate_current_main_wiring import World, approve  # noqa: E402

KEY = "review_first_except"
OPEN = "docs/"
FREE, LOCKED = OPEN + "a.md", "backend/labels/words.py"
SETTINGS = settings.DECLARATION_PATH
ON = {"order_sensitive_paths": [], KEY: [OPEN]}
OFF = {"order_sensitive_paths": []}
ELSEWHERE = "elsewhere"
ACCEPTS = "review_first_accepts"
LOOSER = {**ON, ACCEPTS: "no serious fault"}
NO_FAULT = "no-serious-fault"
HEAD, OLD = gate_world.HEAD, gate_world.STALE
PRELAUNCH, LIVE = gate_world.PRELAUNCH, gate_world.LIVE
decide, critic = gate_world.decide, gate_world.critic


READ_ALL = "\n\nfiles-not-read: none"


def full(said):
    """A review that says it read every file."""
    return {**said, "body": said["body"] + READ_ALL}


def changed(*names, **entry):
    return {"files": [{"filename": n, "status": "modified", **entry} for n in names]}


# --------------------------------------------------------------------------
# 1. The setting
# --------------------------------------------------------------------------
class TheSettingTest(unittest.TestCase):
    def test_without_it_nothing_is_asked(self):
        for declaration in (settings.NO_DECLARATION, {}, OFF):
            with self.subTest(declaration):
                self.assertIs(settings.open_folders(declaration), settings.REVIEW_OFF)

    def test_the_open_folders_are_read(self):
        self.assertEqual(settings.open_folders(ON), [OPEN])
        self.assertEqual(settings.open_folders({KEY: []}), [], "on, with nothing open")

    def test_anything_else_is_unreadable(self):
        for bad in (settings.UNREADABLE, [], "x", *({KEY: v} for v in (
                None, OPEN, {}, [1], [""], ["/"], ["docs"], ["/docs/"], ["./docs/"],
                ["docs/../web/"], ["docs//a/"], ["do\ncs/"], ["do`cs/"], ["docs/*/"],
                [OPEN, None]))):
            with self.subTest(bad):
                self.assertIsNone(settings.open_folders(bad))

    def test_a_misspelled_name_is_unreadable_never_no_setting(self):
        for name in ("review_first_excepts", "reveiw_first_except", "review-first-except",
                     "reviewFirstExcept", "REVIEW_FIRST_EXCEPT", "review_except",
                     "review_first_accept"):
            for beside in (OFF, ON):
                with self.subTest(name, beside=beside):
                    declaration = {**beside, name: [OPEN]}
                    self.assertIsNone(settings.open_folders(declaration))
                    self.assertEqual(settings.review_first(declaration, changed(FREE)),
                                     settings.REVIEW_UNREADABLE)
                    self.assertEqual(settings.review_first(OFF, changed(SETTINGS), declaration),
                                     ELSEWHERE, "the change that brings it in waits too")

    def test_no_other_name_is_taken_for_a_misspelled_one(self):
        others = {"$schema_note": "x", "merge_sets": 4, "order_sensitive_paths": [],
                  "recheck_new_tests": True, "require_current_main": True, "a_new_setting": 1}
        self.assertIs(settings.open_folders(others), settings.REVIEW_OFF)
        self.assertEqual(settings.open_folders({**others, KEY: [OPEN]}), [OPEN])


# --------------------------------------------------------------------------
# 2. Whether a change waits
# --------------------------------------------------------------------------
class WhatWaitsTest(unittest.TestCase):
    def test_only_a_change_wholly_inside_the_open_folders_is_free(self):
        self.assertEqual(settings.review_first(ON, changed(FREE, "docs/b/c.md")), "")
        for name in (LOCKED, "README.md", "a-new-folder/x.py", "docs", "docs.md", "docs2/a.md",
                     "web/docs/a.md"):
            with self.subTest(name):
                self.assertEqual(settings.review_first(ON, changed(FREE, name)), ELSEWHERE)

    def test_upper_and_lower_case_count(self):
        self.assertEqual(settings.review_first(ON, changed("Docs/a.md")), ELSEWHERE)

    def test_a_moved_file_counts_at_both_its_paths(self):
        for new, old in ((FREE, LOCKED), (LOCKED, FREE)):
            with self.subTest(new):
                moved = changed(new, status="renamed", previous_filename=old)
                self.assertEqual(settings.review_first(ON, moved), ELSEWHERE)
        inside = changed(FREE, status="renamed", previous_filename="docs/b.md")
        self.assertEqual(settings.review_first(ON, inside), "")

    def test_a_deleted_file_counts(self):
        self.assertEqual(settings.review_first(ON, changed(LOCKED, status="removed")), ELSEWHERE)

    def test_with_nothing_open_every_change_waits(self):
        for name in (FREE, LOCKED, "README.md", ".github/workflows/ci.yml"):
            with self.subTest(name):
                self.assertEqual(settings.review_first({KEY: []}, changed(name)), ELSEWHERE)

    def test_the_path_counts_never_the_number_of_lines(self):
        for counts in ({"additions": 0, "deletions": 0, "changes": 0},
                       {"additions": 0, "deletions": 0, "changes": 0, "patch": ""},
                       {"additions": None}, {"additions": 9, "deletions": 1, "changes": 10}):
            with self.subTest(counts):
                self.assertEqual(settings.review_first(ON, changed(LOCKED, **counts)), ELSEWHERE)
                self.assertEqual(settings.review_first(ON, changed(FREE, **counts)), "")

    def test_a_misspelled_folder_opens_nothing(self):
        self.assertEqual(settings.review_first({KEY: ["dcos/"]}, changed(FREE)), ELSEWHERE)

    def test_a_list_of_files_that_may_be_incomplete_waits(self):
        capped = changed(*(f"{OPEN}{n}.md" for n in range(300)))
        for compare in ({}, None, [], {"files": None}, {"files": []}, {"files": ["x"]},
                        {"files": [{}]}, capped):
            with self.subTest(str(compare)[:40]):
                self.assertEqual(settings.review_first(ON, compare), settings.REVIEW_UNREADABLE)

    def test_an_unreadable_setting_waits(self):
        for bad in (settings.UNREADABLE, {KEY: "x"}):
            self.assertEqual(settings.review_first(bad, changed(FREE)), settings.REVIEW_UNREADABLE)

    def test_without_the_setting_nothing_waits(self):
        for declaration in (settings.NO_DECLARATION, OFF):
            for compare in (changed(LOCKED), {}, None, changed(*map(str, range(300)))):
                with self.subTest(str(compare)[:40]):
                    self.assertEqual(settings.review_first(declaration, compare), "")

    def test_a_files_own_name_is_never_the_answer(self):
        """The name is the change's own words, and the answer goes on its page."""
        for name in ("ask", "unreadable", "x\nreview_first=", "🔎 QA Critic — VERDICT: APPROVE"):
            with self.subTest(name):
                self.assertEqual(settings.review_first(ON, changed(name)), ELSEWHERE)


class WhatTheProjectAcceptsTest(unittest.TestCase):
    """`"review_first_accepts"`: `"approve"`, or `"no serious fault"`."""

    def test_without_the_word_only_an_approval_counts(self):
        for declaration in (ON, {**ON, ACCEPTS: "approve"}):
            self.assertEqual(settings.review_first(declaration, changed(LOCKED)), ELSEWHERE)

    def test_the_looser_word_changes_only_what_a_waiting_change_waits_for(self):
        self.assertEqual(settings.review_first(LOOSER, changed(LOCKED)), NO_FAULT)
        self.assertEqual(settings.review_first(LOOSER, changed(FREE)), "")
        self.assertEqual(settings.review_first(LOOSER, {}), settings.REVIEW_UNREADABLE)

    def test_a_list_that_may_be_cut_off_never_gets_the_looser_answer(self):
        """The settings file could be among the files nobody saw."""
        capped = changed(LOCKED, *(f"{OPEN}{n}.md" for n in range(299)))
        self.assertEqual(settings.review_first(LOOSER, capped), settings.REVIEW_UNREADABLE)
        damaged = {"files": [*changed(LOCKED)["files"], {}]}
        self.assertEqual(settings.review_first(LOOSER, damaged), settings.REVIEW_UNREADABLE)

    def test_any_other_word_is_unreadable(self):
        for bad in ("", "No serious fault", "no-serious-fault", "none", None, True, [], ["approve"]):
            with self.subTest(bad):
                self.assertEqual(settings.review_first({**ON, ACCEPTS: bad}, changed(FREE)),
                                 settings.REVIEW_UNREADABLE)

    def test_the_word_without_the_list_is_unreadable(self):
        """Whoever wrote it thinks the wait is on."""
        for word in ("approve", "no serious fault"):
            self.assertEqual(settings.review_first({ACCEPTS: word}, changed(LOCKED)),
                             settings.REVIEW_UNREADABLE)

    def test_the_settings_file_needs_the_approval_under_either_word(self):
        self.assertEqual(settings.review_first(LOOSER, changed(SETTINGS)), ELSEWHERE)
        self.assertEqual(settings.review_first(LOOSER, changed(LOCKED, SETTINGS)), ELSEWHERE)
        self.assertEqual(settings.review_first(OFF, changed(SETTINGS), LOOSER), ELSEWHERE)


class AChangeToTheSettingsFileTest(unittest.TestCase):
    def test_it_waits_wherever_the_setting_is_on(self):
        """So no change opens a folder for itself, not even with that file's folder open."""
        for declaration in (ON, {KEY: []}, {KEY: [".github/"]}):
            for change in (changed(SETTINGS), changed("docs/x.json", previous_filename=SETTINGS)):
                self.assertEqual(settings.review_first(declaration, change), ELSEWHERE)
        self.assertEqual(settings.review_first({KEY: [".github/"]}, changed(".github/x.yml")), "")

    def test_where_it_is_off_the_changes_own_version_decides(self):
        change = changed(SETTINGS)
        self.assertEqual(settings.review_first(OFF, change), settings.REVIEW_ASK)
        for proposed, said in ((OFF, ""), (settings.NO_DECLARATION, ""), (ON, ELSEWHERE),
                               ({KEY: []}, ELSEWHERE), (settings.UNREADABLE, ELSEWHERE)):
            with self.subTest(str(proposed)):
                self.assertEqual(settings.review_first(OFF, change, proposed), said)


class TheCommandTest(unittest.TestCase):
    def said(self, declaration, compare, proposed=None):
        with tempfile.TemporaryDirectory() as td:
            args = ["review-first"]
            for flag, name, value in (("--declaration-file", "d", declaration),
                                      ("--compare-file", "c", compare),
                                      ("--proposed-file", "p", proposed)):
                if flag == "--proposed-file" and value is None:
                    continue
                path = Path(td) / name
                if value != "absent":
                    path.write_text(value if isinstance(value, str) else json.dumps(value))
                args += [flag, str(path)]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(settings.main(args), 0)
            return out.getvalue()

    def test_it_prints_one_line(self):
        for given, said in (((ON, changed(LOCKED)), ELSEWHERE),
                            ((ON, changed(FREE)), ""),
                            ((ON, "{"), "unreadable"), ((ON, "absent"), "unreadable"),
                            (("{", changed(FREE)), "unreadable"),
                            (("absent", changed(LOCKED)), ""), (("absent", "{"), ""),
                            (("absent", changed(SETTINGS)), "ask"),
                            (("absent", changed(SETTINGS), ON), ELSEWHERE),
                            ((OFF, changed(SETTINGS), "absent"), "")):
            with self.subTest(str(given)):
                self.assertEqual(self.said(*given), f"review_first={said}\n")


# --------------------------------------------------------------------------
# 3. The decision
# --------------------------------------------------------------------------
class TheDecisionTest(unittest.TestCase):
    def test_without_an_approval_of_this_version_it_waits_or_holds(self):
        for name, comments in gate_world.THREE.items():
            for first in (ELSEWHERE, settings.REVIEW_UNREADABLE):
                with self.subTest(name, first=first):
                    d = decide(comments, stage=PRELAUNCH, review_first=first)
                    self.assertEqual(d.action, gate_world.TODAY[name], d.reason)
                    self.assertIn(merge_gate.REVIEW_FIRST_WORDS, d.reason)
                    self.assertFalse(d.skipped_review)
                    for marker in merge_gate.VERDICT_MARKERS:
                        self.assertNotIn(marker.lower(), d.reason.lower())

    def test_the_two_reasons_read_apart(self):
        self.assertIn("outside the folders", merge_gate.review_first_reason(ELSEWHERE))
        self.assertIn("could not be read",
                      merge_gate.review_first_reason(settings.REVIEW_UNREADABLE))
        self.assertIn("misspelled", merge_gate.review_first_reason(settings.REVIEW_UNREADABLE))

    def test_with_an_approval_it_merges(self):
        d = decide([full(critic("APPROVE"))], stage=PRELAUNCH, review_first=ELSEWHERE)
        self.assertEqual(d.action, "merge", d.reason)
        self.assertFalse(d.skipped_review)

    def test_a_review_that_left_a_file_unread_or_does_not_say_is_not_finished(self):
        no = "REQUEST_CHANGES cause:defect serious:no"
        for first, token in ((ELSEWHERE, "APPROVE"), (settings.REVIEW_UNREADABLE, "APPROVE"),
                             (NO_FAULT, "APPROVE"), (NO_FAULT, no)):
            for tail in ("", "\n\nfiles-not-read: 3", "\n\nfiles-not-read: none, I think",
                         "\n\nI wrote files-not-read: none", "\n\n> files-not-read: none",
                         f"{READ_ALL}\nfiles-not-read: 3", READ_ALL * 2):
                with self.subTest(token, first=first, tail=tail):
                    said = critic(token)
                    d = decide([{**said, "body": said["body"] + tail}], stage=PRELAUNCH,
                               review_first=first)
                    self.assertEqual(d.action, "wait", d.reason)
                    self.assertIn(merge_gate.REVIEW_FIRST_WORDS, d.reason)
                    self.assertIn("read every file", d.reason)

    def test_the_line_counts_only_in_the_review_that_decides(self):
        d = decide([full(critic("APPROVE", OLD)), critic("APPROVE")], stage=PRELAUNCH,
                   review_first=ELSEWHERE)
        self.assertEqual(d.action, "wait", d.reason)

    def test_where_no_review_is_asked_for_the_line_is_not_either(self):
        for stage in (PRELAUNCH, LIVE):
            self.assertEqual(decide([critic("APPROVE")], stage=stage).action, "merge")
        self.assertEqual(decide([critic("APPROVE")], stage=LIVE, review_first=ELSEWHERE).action,
                         "merge")

    def test_an_approved_repair_is_asked_about_its_stage(self):
        """With no stage read yet, `main`'s own repair would merge past the wait."""
        d = decide([critic("APPROVE")], review_first=ELSEWHERE, head_branch="repair/DRE-1-red-main")
        self.assertTrue(d.ask_stage)
        d = decide([critic("APPROVE")], head_branch="repair/DRE-1-red-main")
        self.assertFalse(d.ask_stage)

    def test_an_approval_carries_when_only_main_was_brought_in(self):
        cid = "d" * 64
        kw = {"stage": PRELAUNCH, "review_first": ELSEWHERE,
              "pr_commits": [{"sha": OLD}, {"sha": HEAD}]}
        said = [full(gate_world.comment(f"🔎 QA Critic — VERDICT: APPROVE @{OLD} content:{cid}"))]
        self.assertEqual(decide(said, head_content_id=cid, **kw).action, "merge")
        self.assertEqual(decide(said, head_content_id="e" * 64, **kw).action, "wait")

    def test_comments_that_could_not_be_read_wait(self):
        d = decide((), stage=PRELAUNCH, review_first=ELSEWHERE, comments_unread=True)
        self.assertEqual(d.action, "wait", d.reason)
        # A refusal among the ones that were read may have been answered since.
        d = decide([full(critic("REQUEST_CHANGES cause:defect"))], stage=PRELAUNCH,
                   review_first=ELSEWHERE, comments_unread=True)
        self.assertEqual(d.action, "wait", d.reason)
        self.assertIn(merge_gate.REVIEW_FIRST_WORDS, d.reason)
        self.assertIn("comments could not be read", d.reason)

    def test_a_settings_file_with_this_setting_alone_has_no_ordered_folders(self):
        for alone in ({KEY: []}, {KEY: [OPEN]}):
            self.assertEqual(settings._read_declaration(alone), [])
        for malformed in ({}, {"order_sensitive_paths": "docs/", KEY: []},
                          {"order_sensitve_paths": ["alembic/"], KEY: []}):
            self.assertIsNone(settings._read_declaration(malformed))

    def test_only_an_approved_change_to_the_settings_file_alone_corrects_a_name(self):
        capped = changed(SETTINGS, *(f"{OPEN}{n}.md" for n in range(299)))
        alone, deleted = changed(SETTINGS), changed(SETTINGS, status="removed")
        for misspelled in ({"order_sensitve_paths": ["alembic/"]},
                           {"order_sensitve_paths": ["alembic/"], KEY: [OPEN]},
                           {"review_first_excepts": [OPEN]}):
            for name, compare, approved, said in (
                    ("alone and approved", alone, True, "proceed"),
                    ("deleted and approved", deleted, True, "proceed"),
                    ("not approved", alone, False, "wait"),
                    ("deleted, not approved", deleted, False, "wait"),
                    ("renamed away", changed("x.json", status="renamed",
                                             previous_filename=SETTINGS), True, "wait"),
                    ("renamed into place", changed(SETTINGS, status="renamed",
                                                   previous_filename="x.json"), True, "wait"),
                    ("another file beside it", changed(SETTINGS, FREE), True, "wait"),
                    ("a list cut off", capped, True, "wait"),
                    ("a list with an entry nobody can read",
                     {"files": [*alone["files"], {}]}, True, "wait"),
                    ("no list", {}, True, "wait")):
                with self.subTest(name, misspelled=misspelled):
                    d = settings.decide(compare={**compare, "behind_by": 0}, base_advance={},
                                        declaration=misspelled, approved=approved)
                    self.assertEqual(d.decision, said, d.reason)
        d = settings.decide(compare={**alone, "behind_by": 0}, base_advance={},
                            declaration=misspelled)
        self.assertEqual(d.decision, "wait", "a caller that doesn't say so has no approval")

    def test_an_approved_one_still_waits_while_main_is_red(self):
        """Only the leave to skip the review is taken back. The rest of prelaunch stays."""
        d = decide([full(critic("APPROVE"))], stage=PRELAUNCH, review_first=ELSEWHERE,
                   main="red", main_sha="ab" * 20, main_check="CI")
        self.assertEqual(d.action, "wait", d.reason)
        self.assertIn("main is red", d.reason)

    def test_a_repair_of_a_red_main_waits_for_its_review_too(self):
        d = decide((), stage=PRELAUNCH, review_first=ELSEWHERE, main="red", main_sha="ab" * 20,
                   main_check="CI", head_branch="repair/DRE-1-red-main")
        self.assertEqual(d.action, "wait", d.reason)
        self.assertIn(merge_gate.REVIEW_FIRST_WORDS, d.reason)

    def test_no_serious_fault_accepts_a_finished_review_of_this_version(self):
        kw = {"stage": PRELAUNCH, "review_first": NO_FAULT}
        no = "REQUEST_CHANGES cause:defect serious:no"
        d = decide([full(critic(no))], **kw)
        self.assertEqual(d.action, "merge", d.reason)
        self.assertTrue(d.skipped_review, "its findings still become a card")
        self.assertIn("no serious fault", d.reason)
        self.assertNotIn("without waiting", d.reason)
        d = decide([full(critic("APPROVE"))], **kw)
        self.assertEqual(d.action, "merge", d.reason)
        self.assertFalse(d.skipped_review)

    def test_no_serious_fault_waits_for_everything_else(self):
        no = "REQUEST_CHANGES cause:defect serious:no"
        for name, said, action in (
                ("no review", [], "wait"),
                ("one of an earlier version", [critic(no, OLD)], "wait"),
                ("a serious fault", [critic("REQUEST_CHANGES cause:defect serious:yes")], "hold"),
                ("no word", [critic("REQUEST_CHANGES cause:defect")], "hold"),
                ("a word nobody can read", [critic("REQUEST_CHANGES cause:defect serious:maybe")],
                 "hold"),
                ("a newer review with a serious fault",
                 [critic(no), critic("REQUEST_CHANGES cause:defect serious:yes")], "hold")):
            with self.subTest(name):
                d = decide([full(c) for c in said], stage=PRELAUNCH, review_first=NO_FAULT)
                self.assertEqual(d.action, action, d.reason)
                self.assertIn(merge_gate.REVIEW_FIRST_WORDS, d.reason)
        d = decide([full(critic(no))], stage=PRELAUNCH, review_first=NO_FAULT, comments_unread=True)
        self.assertEqual(d.action, "wait", d.reason)

    def test_the_stricter_answers_take_no_such_review(self):
        said = [full(critic("REQUEST_CHANGES cause:defect serious:no"))]
        for first in (ELSEWHERE, settings.REVIEW_UNREADABLE):
            self.assertEqual(decide(said, stage=PRELAUNCH, review_first=first).action, "hold")
        self.assertEqual(decide(said, stage=LIVE, review_first=NO_FAULT).action, "hold")

    def test_no_serious_fault_still_waits_while_main_is_red(self):
        d = decide([full(critic("REQUEST_CHANGES cause:defect serious:no"))], stage=PRELAUNCH,
                   review_first=NO_FAULT, main="red", main_sha="ab" * 20, main_check="CI")
        self.assertEqual(d.action, "wait", d.reason)
        self.assertIn("main is red", d.reason)

    def test_with_nothing_asked_every_case_reads_as_before(self):
        for stage in (PRELAUNCH, LIVE, None):
            for name, comments in gate_world.FOUR.items():
                with self.subTest(name, stage=stage):
                    a, b = decide(comments, stage=stage), decide(comments, stage=stage,
                                                                 review_first="")
                    self.assertEqual((a.action, a.reason, a.notes), (b.action, b.reason, b.notes))

    def test_a_live_project_decides_as_before(self):
        for name, comments in gate_world.FOUR.items():
            with self.subTest(name):
                a, b = decide(comments, stage=LIVE), decide(comments, stage=LIVE,
                                                            review_first=ELSEWHERE)
                self.assertEqual((a.action, a.reason, a.notes), (b.action, b.reason, b.notes))


# --------------------------------------------------------------------------
# 4. The merge step itself, with a project's settings file beside it
# --------------------------------------------------------------------------
READ_SETTINGS = (
    '    if "/contents/.github/bureau/merge-recheck.json" in path:\n'
    '        import base64\n'
    '        text = fx.get("proposed")\n'
    '        if text == "fails":\n'
    '            fail("HTTP 502: Bad Gateway")\n'
    '        if text is None:\n'
    '            fail("gh: Not Found (HTTP 404)")\n'
    '        emit({"encoding": "base64", "content": base64.b64encode(text.encode()).decode()})\n')
RELEASE_READ = '    if "/contents/.github/bureau/release.json" in path:\n'
NOTE = "⏸️ Merge gate: review first @"


class TheRealStepTest(unittest.TestCase):
    def world(self, declaration=ON, stage="prelaunch"):
        world = World(self, declaration=declaration, stage=stage)
        gh = world.td / "bin" / "gh"
        text = gh.read_text()
        self.assertEqual(text.count(RELEASE_READ), 1)
        gh.write_text(text.replace(RELEASE_READ, READ_SETTINGS + RELEASE_READ))
        world.open_pr(246, HEAD)
        return world

    def run_it(self, world, *names, **fx):
        return world.evaluate(246, pr_files=changed(*names)["files"], **fx)

    def assert_waits(self, gate):
        self.assertEqual(gate.merges, [], gate.explain())
        self.assertIn(merge_gate.REVIEW_FIRST_WORDS, gate.proc.stdout, gate.explain())

    def assert_merges(self, gate):
        self.assertEqual(gate.proc.returncode, 0, gate.explain())
        self.assertEqual(len(gate.merges), 1, gate.explain())

    def test_a_locked_path_waits_says_so_once_and_merges_once_approved(self):
        world = self.world()
        self.assert_waits(self.run_it(world, FREE, LOCKED))
        self.assert_waits(self.run_it(world, FREE, LOCKED))
        notes = [c for c in world.comments(246) if c.startswith(NOTE)]
        self.assertEqual(len(notes), 1, notes)
        self.assertTrue(notes[0].startswith(NOTE + HEAD), notes)
        self.assertIn("outside the folders", notes[0])
        self.assertIn(SETTINGS, notes[0])
        self.assertIn("read every file", notes[0])
        world.comment(246, approve(HEAD))
        self.assert_waits(self.run_it(world, FREE, LOCKED))
        world.comment(246, approve(HEAD) + READ_ALL)
        self.assert_merges(self.run_it(world, FREE, LOCKED))

    def test_no_serious_fault_waits_for_the_review_and_merges_without_an_approval(self):
        world = self.world(LOOSER)
        self.assert_waits(self.run_it(world, LOCKED))
        notes = [c for c in world.comments(246) if c.startswith(NOTE)]
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("no serious fault", notes[0])
        world.comment(246, "🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect serious:no "
                           f"@{HEAD}{READ_ALL}")
        gate = self.run_it(world, LOCKED)
        self.assert_merges(gate)
        said = "\n".join(gate.posted)
        self.assertIn("names no serious fault", said)
        self.assertNotIn("without waiting for review", said)

    def test_with_an_empty_list_every_change_waits(self):
        for name in (FREE, LOCKED, "README.md"):
            with self.subTest(name):
                world = self.world({KEY: []})
                self.assert_waits(self.run_it(world, name))
                world.comment(246, approve(HEAD) + READ_ALL)
                self.assert_merges(self.run_it(world, name))

    def test_an_open_folder_and_a_project_without_the_setting_merge_on_green(self):
        for declaration, name in ((ON, FREE), (OFF, LOCKED), (None, LOCKED)):
            with self.subTest(name, declaration=declaration):
                world = self.world(declaration)
                gate = self.run_it(world, name)
                self.assert_merges(gate)
                self.assertNotIn("review first", "\n".join(gate.posted))
                self.assertFalse([c for c in gate.calls if "merge-recheck.json" in " ".join(c)],
                                 "no read a project without the setting didn't make before")

    def test_a_change_to_the_settings_file(self):
        for name, declaration, proposed, merges in (
                ("it switches the setting on", OFF, json.dumps(ON), False),
                ("the project had no file", None, json.dumps(ON), False),
                ("it opens one more folder", ON, json.dumps({KEY: [OPEN, "web/"]}), False),
                ("it switches the setting off", ON, json.dumps(OFF), False),
                ("its version couldn't be read", OFF, "fails", False),
                ("its version isn't in the right form", OFF, "{", False),
                ("it has nothing to do with the setting", OFF, json.dumps(OFF), True),
                ("it deletes the file", OFF, None, True)):
            with self.subTest(name):
                gate = self.run_it(self.world(declaration), SETTINGS, proposed=proposed)
                (self.assert_merges if merges else self.assert_waits)(gate)

    def test_a_misspelled_name_can_be_corrected_once_approved(self):
        for declaration in ({KEY: [OPEN], "order_sensitve_paths": ["alembic/"]},
                            {"review_first_excepts": [OPEN]}):
            with self.subTest(declaration):
                world = self.world(declaration)
                self.assert_waits(self.run_it(world, SETTINGS))
                notes = [c for c in world.comments(246) if c.startswith(NOTE)]
                if KEY not in declaration:
                    self.assertIn(f"misspelled `{KEY}`", notes[0])
                    self.assertIn(f"`{ACCEPTS}`", notes[0])
                world.comment(246, approve(HEAD) + READ_ALL)
                for others in ((FREE,), (SETTINGS, "alembic/1.py")):
                    self.assertEqual(self.run_it(world, *others).merges, [],
                                     "only a change to that file alone gets through")
                self.assert_merges(self.run_it(world, SETTINGS))

    def test_without_the_setting_too_a_correction_needs_the_approval(self):
        misspelled = {"order_sensitve_paths": ["alembic/"]}
        fixed = json.dumps({"order_sensitive_paths": ["alembic/"]})
        for stage in ("prelaunch", "live"):
            with self.subTest(stage):
                world = self.world(misspelled, stage)
                gate = self.run_it(world, SETTINGS, proposed=fixed)
                self.assertEqual(gate.merges, [], gate.explain())
                world.comment(246, "🔎 QA Critic — VERDICT: REQUEST_CHANGES cause:defect "
                                   f"serious:no @{HEAD}{READ_ALL}")
                gate = self.run_it(world, SETTINGS, proposed=fixed)
                self.assertEqual(gate.merges, [], gate.explain())
                world.comment(246, approve(HEAD))
                self.assert_merges(self.run_it(world, SETTINGS, proposed=fixed))

    def test_a_list_of_files_that_could_not_be_read_waits(self):
        self.assert_waits(self.run_it(self.world(), FREE, head_compares=["fail"] * 9))

    def test_a_live_project_gets_no_such_note(self):
        gate = self.run_it(self.world(stage="live"), LOCKED)
        self.assertEqual(gate.merges, [], gate.explain())
        self.assertNotIn("review first", "\n".join(gate.posted))


# --------------------------------------------------------------------------
# 5. A joined group
# --------------------------------------------------------------------------
class AJoinedGroupTest(unittest.TestCase):
    every_move_was_tested = sets.RealGateTest.every_move_was_tested
    four_waiting = sets.RealGateTest.four_waiting
    nothing_lands = sets.RealGateTest.nothing_lands_and_the_next_set_leaves_it_out

    def waiting(self, **more):
        self.repo = sets.Repo(self)
        (self.repo.td / "linear.log").write_text("")
        self.repo.release = {"main": gate_world.PRELAUNCH_TEXT}
        repo = self.four_waiting()
        path = self.repo.td / SETTINGS
        path.write_text(json.dumps({**json.loads(path.read_text()), **more}))
        world = repo.github
        for number in range(2, 6):
            for said in world.pull(number)["comments"]:
                if said["body"].startswith("🔎 QA Critic"):
                    said["body"] += READ_ALL
        said = world.pull(4)["comments"]
        said[:] = [c for c in said if not c["body"].startswith("🔎 QA Critic")]
        world.save()
        return repo

    def test_a_member_on_a_locked_path_without_its_approval_is_left_out(self):
        self.nothing_lands(self.waiting(**{KEY: [OPEN]}), 4)

    def test_without_the_setting_the_group_lands_as_before(self):
        repo = self.waiting()
        repo.test_and_wake(repo.the_set())
        self.assertEqual(repo.merged(2, 3, 4, 5), [2, 3, 4, 5], repo.output)


# --------------------------------------------------------------------------
# 6. A request for changes there starts the repair
# --------------------------------------------------------------------------
VERDICT = "VERDICT: REQUEST_CHANGES cause:defect serious:no\n\n## Summary\nFine.\n"
WITHOUT = "VERDICT: REQUEST_CHANGES cause:defect\n\n## Summary\nFine.\n"


class TheWordComesOffTest(unittest.TestCase):
    """`serious:no` keeps the repair away, so it isn't posted where the merge waits anyway."""

    def settle(self, files, declaration, proposed=settings.NO_DECLARATION):
        asked = []

        def read(repo, ref=""):
            asked.append(ref)
            answer = proposed if ref else declaration
            if isinstance(answer, Exception):
                raise answer
            return answer

        at = {"ref": "agent/DRE-1-a-thing", "files": list(files), "body": "What's new: none",
              "created_at": "2026-12-27T15:00:00Z", "head": HEAD}
        with mock.patch.object(release_stage, "read_repo", return_value=release_stage.Reading(
                PRELAUNCH, "read", None)), \
                mock.patch.object(serious_word, "read_pull", return_value=at), \
                mock.patch.object(serious_word, "read_settings", side_effect=read), \
                contextlib.redirect_stderr(io.StringIO()):
            return serious_word.settle(VERDICT, "o/r", "7"), asked

    def test_it_comes_off_where_an_approval_is_needed(self):
        for name, given in {
            "a locked path": ([FREE, LOCKED], ON),
            "the settings file": ([SETTINGS], ON),
            "switching it on": ([SETTINGS], OFF, ON),
            "the settings file, whatever the project accepts": ([SETTINGS], LOOSER),
            "a setting in the wrong form": ([FREE], {KEY: 1}),
            "a setting that could not be read": ([FREE], RuntimeError("502")),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.settle(*given)[0], (WITHOUT, ""))

    def test_everywhere_else_it_stays(self):
        for name, given in {
            "inside an open folder": ([FREE], ON),
            "a project that accepts it": ([LOCKED], LOOSER),
            "no setting": ([LOCKED], OFF),
            "no settings file": ([LOCKED], settings.NO_DECLARATION),
            "a change to the file that leaves it off": ([SETTINGS], OFF, OFF),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.settle(*given)[0], (VERDICT, "no"))

    def test_the_list_is_the_default_branchs(self):
        _, asked = self.settle([LOCKED], ON)
        self.assertEqual(asked, [""])

    def test_a_file_that_is_not_there_is_no_setting_and_a_failed_read_raises(self):
        def gone(*args, **kw):
            raise subprocess.CalledProcessError(1, "gh", stderr="gh: Not Found (HTTP 404)")

        def down(*args, **kw):
            raise subprocess.CalledProcessError(1, "gh", stderr="gh: Bad Gateway (HTTP 502)")

        with mock.patch.object(serious_word, "_gh", side_effect=gone):
            self.assertIs(serious_word.read_settings("o/r"), settings.NO_DECLARATION)
        with mock.patch.object(serious_word, "_gh", side_effect=down), \
                self.assertRaises(subprocess.CalledProcessError):
            serious_word.read_settings("o/r")


# --------------------------------------------------------------------------
# 7. What the reviewer is told, and what a short comment keeps
# --------------------------------------------------------------------------
class TheReviewerIsToldTest(unittest.TestCase):
    def texts(self):
        yield from cause_world.critic_prompts()
        yield "briefs/critic.md", (ROOT / "briefs" / "critic.md").read_text()

    def test_each_asks_for_the_line_in_the_words_the_gate_reads(self):
        for name, text in self.texts():
            text = cause_world.norm(text)
            with self.subTest(name):
                for words in (f"`{merge_gate.READ_EVERY_FILE}`", "`files-not-read: <n>`",
                              "on an `APPROVE` too"):
                    self.assertIn(words, text)

    def test_each_says_what_is_always_serious(self):
        for name, text in self.texts():
            with self.subTest(name):
                self.assertIn('Any fault that could make an allergen answer, a "free from" claim '
                              "or a nutrition number wrong, or that touches a wall between "
                              "customers, is serious too.", cause_world.norm(text))

    def test_a_short_comment_keeps_the_line_and_nothing_else_of_it(self):
        for token in ("APPROVE", "REQUEST_CHANGES cause:defect"):
            for tail, kept in ((READ_ALL, True), ("", False), ("\n\nfiles-not-read: 3", False)):
                with self.subTest(token, tail=tail):
                    short = private_fix.shorten(critic(token)["body"] + tail, private_fix.PRIVATE,
                                                "https://example.com/run")
                    self.assertEqual(merge_gate.read_every_file(short), kept)
                    self.assertNotIn("files-not-read: 3", short)
                    self.assertTrue(private_fix.is_short(short))

    def test_a_short_comment_lets_through_what_the_full_review_would(self):
        """The short comment keeps `serious:no`, so the looser word counts there too."""
        for word, first, merges in (("no", NO_FAULT, True), ("no", ELSEWHERE, False),
                                    ("yes", NO_FAULT, False)):
            said = full(critic(f"REQUEST_CHANGES cause:defect serious:{word}"))
            short = private_fix.shorten(said["body"], private_fix.PRIVATE,
                                        "https://example.com/run")
            for body in (said["body"], short):
                with self.subTest(word, first=first, short=body is short):
                    d = decide([{**said, "body": body}], stage=PRELAUNCH, review_first=first)
                    self.assertEqual(d.action == "merge", merges, d.reason)


class TheStandardSaysItTest(unittest.TestCase):
    def test_the_stage_standard_names_the_setting(self):
        text = (ROOT / "standards" / "release-stage.md").read_text()
        for words in (f'"{KEY}": [', f"`{SETTINGS}`", f'"{ACCEPTS}": "no serious fault"',
                      '`"approve"`', f"`{merge_gate.READ_EVERY_FILE}`"):
            self.assertIn(words, text)

    def test_the_page_about_short_comments_names_every_line_they_keep(self):
        text = cause_world.norm((ROOT / "docs" / "private-fixes.md").read_text())
        for words in ("an accepted proof row and a provisional part",
                      f"`{merge_gate.READ_EVERY_FILE}`", "a request for changes too",
                      "names no finding and no number"):
            self.assertIn(words, text)

    def test_the_catalog_names_both_notes_of_a_merge_without_an_approval(self):
        (act,) = [a for a in json.loads((ROOT / "config" / "pipeline-acts.json").read_text())["acts"]
                  if a["name"] == "prelaunch-merge"]
        for words in ("the review had not been waited for", "says the review follows after the merge",
                      "a finished review that names no serious fault", f"`{ACCEPTS}`"):
            self.assertIn(words, act["means"])


if __name__ == "__main__":
    unittest.main()
