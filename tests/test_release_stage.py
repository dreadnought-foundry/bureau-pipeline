"""A repo's stage, read from one field in its release.json (DRE-10716, epic DRE-10702).

`scripts/release_stage.py` reads the `stage` mark beside the CEO's recorded
decision in `.github/bureau/release.json`. The effective stage is `prelaunch`
only when the file is a JSON object, `stage` is exactly `"prelaunch"` and the
LAST `stage_decisions` entry is well-formed, says `prelaunch` and was decided
by the CEO. Every other reading is `live`, the full gate.

What this file proves, one section per acceptance criterion:

  1. Each doubtful file reads `live`, with a reason naming what was wrong.
  2. A well-formed prelaunch mark reads `prelaunch`; a `live` mark reads
     `live` whatever its decisions say.
  3. `changes_stage` sees a changed stage, an appended decision, an added or
     removed file carrying `stage`, and one side unparseable — and not a
     change to `surfaces` alone.
  4. `read --repo` reads the default branch's head, never a pull request's,
     and a failed `gh` prints `stage=live` with the error, exit 0.
  5. `verify_decision`: the signed console comment, the epic the CEO moved
     to `In Progress`, and every way short of them.
  6. The CEO's ruling of 2026-12-18 — only his signed answer counts: a
     console Approve never verifies a decision, the press author check and
     `CONSOLE_APPROVE_LINE` are gone, the quoted words have a floor and match
     on word boundaries, and `release_train.check_schema` accepts the two
     new keys.
  7. `verify-decision --file` with no `LINEAR_API_KEY` prints
     `decision=unknown`, exit 0.

Run: cd bureau-pipeline && python3 -m pytest tests/test_release_stage.py -v
"""
from __future__ import annotations

import base64
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))

import green_light_reply  # noqa: E402
import release_stage as rs  # noqa: E402
import release_train  # noqa: E402
import spoken_thread  # noqa: E402

SCRIPT = str(SCRIPTS / "release_stage.py")

WORDS = "If it's not in production we should be running it hot and fast"
DECISION = {"stage": "prelaunch", "decided_at": "2026-12-14T08:30:00-08:00",
            "decided_by": "CEO", "words": WORDS, "source": "DRE-10702"}


def _doc(**top) -> str:
    base = {"surfaces": {}, "linear_pipelines": {}}
    base.update(top)
    return json.dumps(base)


def _with(**changes) -> dict:
    entry = dict(DECISION)
    entry.update(changes)
    return entry


# --------------------------------------------------------------------------- #
# 1-2. the reader                                                              #
# --------------------------------------------------------------------------- #

class ReadIsLiveOnEveryDoubt(unittest.TestCase):
    """Every doubt reads `live`, with a reason naming the doubt."""

    def assertLive(self, text, *named):
        reading = rs.read(text)
        self.assertEqual(reading.stage, rs.LIVE, (text, reading))
        self.assertEqual(reading.stage, "live")
        self.assertNotIn("\n", reading.reason)
        for word in named:
            self.assertIn(word, reading.reason, (text, reading.reason))
        return reading

    def test_no_file(self):
        self.assertLive(None, "no release.json")

    def test_unparseable_json(self):
        self.assertLive('{"stage": "prelaunch",', "not valid JSON")

    def test_a_json_array_instead_of_an_object(self):
        self.assertLive(json.dumps([{"stage": "prelaunch"}]), "array", "not an object")

    def test_no_stage(self):
        self.assertLive(_doc(stage_decisions=[DECISION]), "no stage field")

    def test_stage_values_that_are_not_exactly_prelaunch(self):
        for value, shown in (("Prelaunch", '"Prelaunch"'), ("beta", '"beta"'),
                             (True, "true"), (None, "null")):
            with self.subTest(value=value):
                self.assertLive(_doc(stage=value, stage_decisions=[DECISION]), shown)

    def test_prelaunch_with_no_stage_decisions(self):
        self.assertLive(_doc(stage="prelaunch"), "no stage_decisions")

    def test_prelaunch_with_an_empty_list(self):
        self.assertLive(_doc(stage="prelaunch", stage_decisions=[]),
                        "stage_decisions is empty")

    def test_prelaunch_whose_last_decision_says_live(self):
        reading = self.assertLive(
            _doc(stage="prelaunch", stage_decisions=[DECISION, _with(stage="live")]),
            "last stage decision says live")
        self.assertEqual(reading.decision, _with(stage="live"))

    def test_prelaunch_whose_last_decision_is_missing_words(self):
        entry = dict(DECISION)
        del entry["words"]
        self.assertLive(_doc(stage="prelaunch", stage_decisions=[DECISION, entry]),
                        "malformed", "words")

    def test_prelaunch_decided_by_the_pm(self):
        self.assertLive(_doc(stage="prelaunch", stage_decisions=[_with(decided_by="PM")]),
                        '"PM"', "not the CEO")

    def test_more_malformed_last_decisions(self):
        for entry, named in ((_with(decided_at="2026-12-14T08:30:00"), "decided_at"),
                             (_with(decided_at="yesterday"), "decided_at"),
                             (_with(words="  "), "words"),
                             (_with(source=7), "source"),
                             ("prelaunch", "not an object")):
            with self.subTest(entry=entry):
                self.assertLive(_doc(stage="prelaunch", stage_decisions=[entry]), named)

    def test_stage_decisions_not_a_list(self):
        self.assertLive(_doc(stage="prelaunch", stage_decisions=DECISION),
                        "stage_decisions is not a list")


class ReadPrelaunchAndLive(unittest.TestCase):

    def test_a_well_formed_prelaunch_mark_reads_prelaunch(self):
        older = _with(stage="live", decided_at="2026-12-01T09:00:00-08:00")
        reading = rs.read(_doc(stage="prelaunch", stage_decisions=[older, DECISION]))
        self.assertEqual(reading.stage, rs.PRELAUNCH)
        self.assertEqual(reading.stage, "prelaunch")
        self.assertEqual(reading.decision, DECISION)
        self.assertIn("DRE-10702", reading.reason)

    def test_live_reads_live_whatever_its_decisions_say(self):
        for decisions in ([], [DECISION], [_with(stage="live")], "junk"):
            with self.subTest(decisions=decisions):
                reading = rs.read(_doc(stage="live", stage_decisions=decisions))
                self.assertEqual(reading.stage, rs.LIVE)
        self.assertEqual(rs.read(_doc(stage="live")).stage, rs.LIVE)

    def test_the_constants(self):
        self.assertEqual((rs.LIVE, rs.PRELAUNCH, rs.DATA_PATH),
                         ("live", "prelaunch", ".github/bureau/release.json"))
        self.assertEqual(rs.Reading._fields, ("stage", "reason", "decision"))
        self.assertEqual(rs.Verification._fields, ("status", "reason"))

    def test_the_cli_reads_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "release.json"
            path.write_text(_doc(stage="prelaunch", stage_decisions=[DECISION]))
            run = subprocess.run([sys.executable, SCRIPT, "read", "--file", str(path)],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            lines = run.stdout.splitlines()
            self.assertEqual(lines[0], "stage=prelaunch")
            self.assertTrue(lines[1].startswith("reason="), lines)
            missing = subprocess.run(
                [sys.executable, SCRIPT, "read", "--file", str(Path(tmp) / "absent.json")],
                capture_output=True, text=True)
            self.assertEqual(missing.returncode, 0, missing.stderr)
            self.assertEqual(missing.stdout.splitlines()[0], "stage=live")


# --------------------------------------------------------------------------- #
# 3. changes_stage                                                             #
# --------------------------------------------------------------------------- #

class ChangesStage(unittest.TestCase):
    BEFORE = _doc(stage="live", stage_decisions=[_with(stage="live")])

    def test_a_changed_stage(self):
        after = _doc(stage="prelaunch", stage_decisions=[_with(stage="live")])
        self.assertTrue(rs.changes_stage(self.BEFORE, after))

    def test_an_appended_decision(self):
        after = _doc(stage="live", stage_decisions=[_with(stage="live"), DECISION])
        self.assertTrue(rs.changes_stage(self.BEFORE, after))

    def test_an_added_or_removed_file_carrying_stage(self):
        self.assertTrue(rs.changes_stage(None, self.BEFORE))
        self.assertTrue(rs.changes_stage(self.BEFORE, None))

    def test_one_side_unparseable(self):
        self.assertTrue(rs.changes_stage(self.BEFORE, "{not json"))
        self.assertTrue(rs.changes_stage("{not json", self.BEFORE))
        self.assertTrue(rs.changes_stage(self.BEFORE, "[]"))

    def test_a_change_to_surfaces_alone_is_not_a_stage_change(self):
        doc = json.loads(self.BEFORE)
        doc["surfaces"] = {"api": {"tag_series": ["api-v"]}}
        doc["sandbox"] = {"x": 1}
        self.assertFalse(rs.changes_stage(self.BEFORE, json.dumps(doc, indent=2)))
        self.assertFalse(rs.changes_stage(None, None))

    def test_stage_null_and_no_stage_differ(self):
        self.assertTrue(rs.changes_stage(_doc(), _doc(stage=None)))


class Announcement(unittest.TestCase):

    def test_names_the_repo_both_stages_who_when_words_and_source(self):
        before = rs.read(_doc(stage="live"))
        after = rs.read(_doc(stage="prelaunch", stage_decisions=[DECISION]))
        text = rs.announcement("DeltaSolv/deltasolv", before, after)
        for part in ("DeltaSolv/deltasolv", "live", "prelaunch", "the CEO",
                     "2026-12-14 08:30 PT", WORDS, "DRE-10702"):
            self.assertIn(part, text)
        self.assertNotIn("\n", text)

    def test_times_are_said_in_pacific_time(self):
        after = rs.read(_doc(stage="prelaunch", stage_decisions=[
            _with(decided_at="2026-12-14T16:30:00+00:00")]))
        text = rs.announcement("o/r", rs.read(None), after)
        self.assertIn("2026-12-14 08:30 PT", text)

    def test_a_change_with_no_decision_says_so(self):
        text = rs.announcement("o/r", rs.read(_doc(stage="prelaunch", stage_decisions=[DECISION])),
                               rs.read(None))
        self.assertIn("o/r", text)
        self.assertIn("no decision", text)


# --------------------------------------------------------------------------- #
# 4. read --repo                                                               #
# --------------------------------------------------------------------------- #

FAKE_GH = textwrap.dedent("""\
    #!{python}
    import base64, json, os, sys
    with open(os.environ["FAKE_GH_LOG"], "a") as fh:
        fh.write(json.dumps(sys.argv[1:]) + "\\n")
    if os.environ.get("FAKE_GH_FAIL"):
        sys.stderr.write("HTTP 502: Bad Gateway\\n")
        sys.exit(1)
    args = sys.argv[1:]
    path = next(a for a in args if a.startswith("repos/"))
    if "/contents/" in path:
        body = open(os.environ["FAKE_GH_FILE"]).read()
        print(json.dumps({{"content": base64.b64encode(body.encode()).decode(),
                           "encoding": "base64"}}))
    elif "--jq" in args:
        print("trunk")
    else:
        print(json.dumps({{"default_branch": "trunk"}}))
    """)


class ReadRepo(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        gh = root / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(FAKE_GH.format(python=sys.executable))
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.log = root / "gh.log"
        self.file = root / "release.json"
        self.file.write_text(_doc(stage="prelaunch", stage_decisions=[DECISION]))
        self.env = {**os.environ, "PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}",
                    "FAKE_GH_LOG": str(self.log), "FAKE_GH_FILE": str(self.file),
                    "READ_RETRY_SECONDS": "0"}
        quick = mock.patch.dict(os.environ, {"READ_RETRY_SECONDS": "0"})
        quick.start()
        self.addCleanup(quick.stop)

    def _run(self, **env):
        return subprocess.run([sys.executable, SCRIPT, "read", "--repo", "owner/name"],
                              capture_output=True, text=True, env={**self.env, **env})

    def _calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_reads_the_default_branch_head_never_a_pull_request(self):
        run = self._run()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.splitlines()[0], "stage=prelaunch", run.stdout)
        calls = self._calls()
        contents = [c for c in calls if any("/contents/" in a for a in c)]
        self.assertEqual(len(contents), 1, calls)
        path = next(a for a in contents[0] if "/contents/" in a)
        self.assertEqual(
            path, "repos/owner/name/contents/.github/bureau/release.json?ref=trunk")
        for call in calls:
            for arg in call:
                self.assertNotIn("pulls", arg)
                self.assertNotIn("refs/pull", arg)
                self.assertNotIn("GITHUB_HEAD_REF", arg)

    def test_a_failed_gh_prints_live_with_the_error_and_exits_0(self):
        run = self._run(FAKE_GH_FAIL="1")
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = run.stdout.splitlines()
        self.assertEqual(lines[0], "stage=live")
        self.assertTrue(lines[1].startswith("reason="), lines)
        self.assertIn("HTTP 502: Bad Gateway", lines[1])

    def test_the_reader_stubbed_in_process(self):
        def boom(args):
            raise RuntimeError("gh: Not Found (HTTP 404)")

        with mock.patch.object(rs, "_gh", boom):
            reading = rs.read_repo("owner/name")
        self.assertEqual(reading.stage, rs.LIVE)
        self.assertIn("Not Found (HTTP 404)", reading.reason)

    def test_no_file_is_an_answer_and_a_failed_read_is_not(self):
        """A repo whose default branch reads and has no release.json has no
        mark. Any other failure leaves the stage unread, and says so."""
        for error, unread in (("gh: Not Found (HTTP 404)", False),
                              ("HTTP 502: Bad Gateway", True),
                              ("HTTP 403: rate limit", True)):
            def answers(args, error=error):
                if any("/contents/" in a for a in args):
                    raise RuntimeError(error)
                return "main\n"

            with self.subTest(error=error), mock.patch.object(rs, "_gh", answers):
                reading = rs.read_repo("owner/name")
                self.assertEqual(reading.stage, rs.LIVE)
                self.assertEqual("could not be read" in reading.reason, unread, reading.reason)
                if not unread:
                    self.assertEqual(reading, rs.read(None))

    def test_a_read_is_tried_again_before_it_counts(self):
        """One bad answer decides nothing: not a failure, and not "no file"."""
        found = json.dumps({"content": base64.b64encode(self.file.read_bytes()).decode()})
        missing, bad = "gh: Not Found (HTTP 404)", "HTTP 502: Bad Gateway"
        for answers, stage, unread, waits in (
                ([bad, found], rs.PRELAUNCH, False, 1), ([bad, bad, found], rs.PRELAUNCH, False, 2),
                ([missing, found], rs.PRELAUNCH, False, 1), ([missing, missing], rs.LIVE, False, 1),
                ([missing, bad, missing], rs.LIVE, False, 2), ([missing, bad, bad], rs.LIVE, True, 2),
                ([bad, bad, bad], rs.LIVE, True, 2), ([bad, bad, missing], rs.LIVE, True, 2)):
            left = list(answers)

            def gh(args, left=left):
                if not any("/contents/" in a for a in args):
                    return "main\n"
                said = left.pop(0)
                if said is not found:
                    raise RuntimeError(said)
                return said

            with self.subTest(answers=[a[:20] for a in answers]), \
                    mock.patch.dict(os.environ, {"READ_RETRY_SECONDS": "7"}), \
                    mock.patch.object(rs.time, "sleep") as slept, mock.patch.object(rs, "_gh", gh):
                reading = rs.read_repo("owner/name")
                self.assertEqual((reading.stage, left), (stage, []), reading.reason)
                self.assertEqual("could not be read" in reading.reason, unread, reading.reason)
                self.assertEqual([c.args for c in slept.call_args_list], [(7.0,)] * waits)

    def test_the_default_branch_is_what_is_read(self):
        def answers(args):
            path = next(a for a in args if a.startswith("repos/"))
            if "/contents/" in path:
                self.assertTrue(path.endswith("?ref=release%2F1"), path)
                return json.dumps({"content": base64.b64encode(b"{}").decode()})
            return "release/1\n"

        with mock.patch.object(rs, "_gh", answers):
            self.assertEqual(rs.read_repo("owner/name").stage, rs.LIVE)


# --------------------------------------------------------------------------- #
# 5-6. verify_decision                                                         #
# --------------------------------------------------------------------------- #

SLUG = "deltasolv"
APPROVE = "Approved by Pat Example (pat@example.invalid) via the console"
PARKED = "Parked by Pat Example (pat@example.invalid) via the console"
CEO_ID = "ceo-user-1"


def voice(kind, body):
    return spoken_thread.Voice(kind, f"{kind} label", "2026-12-14T16:40:00Z", body)


def signed(body):
    return voice(spoken_thread.CEO_VIA_CONSOLE, body)


def pipeline(body):
    return voice(spoken_thread.PIPELINE, body)


def person(body):
    return voice(spoken_thread.PERSON, body)


def card(*, description="", labels=(f"repo:{SLUG}",), children=()):
    return {"description": description, "labels": list(labels), "children": list(children)}


def moved_by(actor, to="In Progress"):
    return {"createdAt": "2026-12-14T16:45:00Z", "toState": {"name": to},
            "actor": {"id": actor}}


class VerifyHarness(unittest.TestCase):
    """Stubs every read `verify_decision` makes: the card, its history, its
    children's labels, its thread and the CEO's ids."""

    def setUp(self):
        self.card = card()
        self.history = []
        self.child_labels = []
        self.thread = []

        def read_card(source):
            if isinstance(self.card, BaseException):
                raise self.card
            return self.card

        def read_history(source):
            if isinstance(self.history, BaseException):
                raise self.history
            return self.history

        def read_child_labels(source):
            if isinstance(self.child_labels, BaseException):
                raise self.child_labels
            return self.child_labels

        def read_thread(source):
            if isinstance(self.thread, BaseException):
                raise self.thread
            return self.thread

        self._patch(rs, "read_card", read_card)
        self._patch(rs, "read_history", read_history)
        self._patch(rs, "read_child_labels", read_child_labels)
        self._patch(spoken_thread, "read", read_thread)
        self._patch(green_light_reply, "ceo_user_ids", lambda *a, **k: frozenset({CEO_ID}))

    def _patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def verify(self, entry=None):
        got = rs.verify_decision(DECISION if entry is None else entry, SLUG)
        self.assertIn(got.status, ("verified", "unverified", "unknown"))
        self.assertTrue(got.reason)
        self.assertNotIn("\n", got.reason)
        return got

    def epic(self, *, description=f"The CEO said: {WORDS}.", labels=(f"repo:{SLUG}",)):
        self.card = card(description=description, labels=labels, children=["DRE-10716"])


class VerifyDecision(VerifyHarness):

    # ---- verified ---------------------------------------------------------

    def test_a_signed_console_comment_containing_the_words(self):
        self.thread = [signed(f"Answer from Pat\n\n{WORDS.replace(' ', '  ')}\n\n— receipt")]
        got = self.verify()
        self.assertEqual(got.status, rs.VERIFIED, got)

    def test_a_console_approve_alone_never_verifies(self):
        """The CEO's ruling of 2026-12-18: only his signed answer counts.

        The console posts its Approve as the pipeline's own Linear user,
        unsigned, so any agent holding the fleet key can post the same line.
        An epic that holds the words and carries only that Approve is not
        proof he decided anything."""
        self.epic(description=f"Decision:\n{WORDS.replace(' ', chr(10))}")
        self.thread = [pipeline(f"\n  {APPROVE}\n\nmore")]
        got = self.verify()
        self.assertEqual(got.status, rs.UNVERIFIED, got)
        self.assertIn(f"no move to {rs.IN_PROGRESS} by him", got.reason)
        self.assertNotIn("Approve", got.reason)

    def test_an_approve_never_verifies_whoever_s_key_reads_it(self):
        # The Approve is the pipeline's own user's comment, or a comment whose
        # author this key cannot name; under the ruling neither proves a thing,
        # and no press author check is made to tell them apart.
        self.epic()
        for kind in (spoken_thread.PIPELINE, spoken_thread.UNKNOWN):
            with self.subTest(kind=kind):
                self.thread = [voice(kind, APPROVE)]
                got = self.verify()
                self.assertEqual(got.status, rs.UNVERIFIED, got)

    def test_an_epic_the_ceo_moved_to_in_progress(self):
        self.epic()
        self.history = [moved_by("someone-else", "Planning"), moved_by(CEO_ID)]
        got = self.verify()
        self.assertEqual(got.status, rs.VERIFIED, got)

    def test_the_repo_label_on_a_child_card_is_enough(self):
        self.epic(labels=("initiative:x",))
        self.child_labels = [["agent:engineer"], [f"repo:{SLUG}", "agent:devops"]]
        self.history = [moved_by(CEO_ID)]
        self.assertEqual(self.verify().status, rs.VERIFIED)

    # ---- unverified -------------------------------------------------------

    def test_the_same_words_in_a_comment_by_anyone_else(self):
        for who in (person, pipeline):
            with self.subTest(who=who.__name__):
                self.thread = [who(WORDS)]
                got = self.verify()
                self.assertEqual(got.status, rs.UNVERIFIED, got)

    def test_an_epic_with_the_words_but_no_approval(self):
        self.epic()
        self.history = [moved_by("someone-else")]
        self.thread = [person(APPROVE)]
        got = self.verify()
        self.assertEqual(got.status, rs.UNVERIFIED, got)
        self.assertIn("approved", got.reason)

    def test_an_epic_whose_only_console_press_is_not_an_approve(self):
        self.epic()
        self.thread = [pipeline(PARKED), pipeline("Started by Pat Example (…) via the console")]
        got = self.verify()
        self.assertEqual(got.status, rs.UNVERIFIED, got)

    def test_an_approval_whose_description_lacks_the_words(self):
        self.epic(description="We are going prelaunch.")
        self.thread = [pipeline(APPROVE)]
        self.history = [moved_by(CEO_ID)]
        got = self.verify()
        self.assertEqual(got.status, rs.UNVERIFIED, got)
        self.assertIn("description", got.reason)

    def test_a_source_card_without_this_repos_label(self):
        self.card = card(labels=("repo:portico",))
        self.thread = [signed(WORDS)]
        got = self.verify()
        self.assertEqual(got.status, rs.UNVERIFIED, got)
        self.assertIn(f"repo:{SLUG}", got.reason)
        self.epic(labels=("repo:portico",))
        self.child_labels = [["repo:portico"], ["repo:deltasolv-docs"]]
        self.history = [moved_by(CEO_ID)]
        got = self.verify()
        self.assertEqual(got.status, rs.UNVERIFIED, got)

    def test_decided_by_the_pm(self):
        self.thread = [signed(WORDS)]
        got = self.verify(_with(decided_by="PM"))
        self.assertEqual(got.status, rs.UNVERIFIED, got)

    def test_a_malformed_entry_or_a_source_that_is_no_card(self):
        self.thread = [signed(WORDS)]
        entry = dict(DECISION)
        del entry["decided_at"]
        for bad in (entry, _with(source="the console"), "prelaunch", None):
            with self.subTest(bad=bad):
                got = rs.verify_decision(bad, SLUG)
                self.assertEqual(got.status, rs.UNVERIFIED, got)

    def test_a_source_card_that_does_not_exist(self):
        self.card = LookupError("DRE-10702 was not found")
        got = self.verify()
        self.assertEqual(got.status, rs.UNVERIFIED, got)
        self.assertIn("DRE-10702", got.reason)

    def test_words_only_in_a_non_epic_description(self):
        self.card = card(description=WORDS)
        self.thread = [pipeline(APPROVE)]
        self.history = [moved_by(CEO_ID)]
        self.assertEqual(self.verify().status, rs.UNVERIFIED)

    def test_a_ceo_move_to_another_lane_is_not_an_approval(self):
        self.epic()
        self.history = [moved_by(CEO_ID, "Green Light")]
        self.assertEqual(self.verify().status, rs.UNVERIFIED)

    # ---- unknown ----------------------------------------------------------

    def test_a_failed_linear_read_is_unknown(self):
        failures = {"card": "card", "thread": "thread", "child_labels": "child_labels"}
        for which in failures:
            with self.subTest(which=which):
                self.setUp()
                self.epic(labels=("initiative:x",))
                self.child_labels = [[f"repo:{SLUG}"]]
                setattr(self, which, RuntimeError("Linear said 503"))
                got = self.verify()
                self.assertEqual(got.status, rs.UNKNOWN, got)

    def test_a_failed_history_read_with_nothing_else_is_unknown(self):
        self.epic()
        self.history = RuntimeError("Linear said 503")
        self.assertEqual(self.verify().status, rs.UNKNOWN)

    def test_an_unchecked_console_answer_is_unknown_not_unverified(self):
        self.thread = [voice(spoken_thread.UNCHECKED, None)]
        self.assertEqual(self.verify().status, rs.UNKNOWN)

    def test_no_unverified_case_reads_verified(self):
        # Belt and braces over the cases above: none of them may verify.
        cases = []
        self.thread = [person(WORDS)]
        cases.append(self.verify())
        self.epic()
        self.thread = [pipeline(PARKED)]
        cases.append(self.verify())
        self.thread = [signed(WORDS)]
        cases.append(self.verify(_with(decided_by="PM")))
        for got in cases:
            self.assertNotEqual(got.status, rs.VERIFIED, got)


class OnlyHisSignedAnswerCounts(VerifyHarness):
    """The CEO's ruling of 2026-12-18 (DRE-10716's closing section): the
    console Approve path, and the press author check that guarded it, are
    gone. A decision verifies from his signed answer, or his own move of the
    epic to `In Progress`, and from nothing else."""

    def test_the_ceos_move_verifies(self):
        self.epic()
        self.thread = [pipeline(APPROVE)]
        self.history = [moved_by(CEO_ID)]
        got = self.verify()
        self.assertEqual(got.status, rs.VERIFIED, got)
        self.assertIn(f"the CEO moved it to {rs.IN_PROGRESS}", got.reason)

    def test_a_signed_console_comment_verifies(self):
        self.thread = [signed(WORDS)]
        got = self.verify()
        self.assertEqual(got.status, rs.VERIFIED, got)
        self.assertIn("signed as the CEO's", got.reason)

    def test_the_approve_line_and_the_press_author_check_are_gone(self):
        self.assertFalse(hasattr(rs, "CONSOLE_APPROVE_LINE"))
        source = (SCRIPTS / "release_stage.py").read_text()
        self.assertNotIn("CONSOLE_APPROVE_LINE", source)
        self.assertNotIn("_check_anchor", source)
        self.assertNotIn("ceo_identity_acts", source)
        self.assertNotIn("CONSOLE_PRESS_LINE", source)


class TheWordsHaveAFloor(VerifyHarness):
    """In the decision check only, the quoted words must be at least
    `WORDS_FLOOR_CHARS` characters and `WORDS_FLOOR_WORDS` words once
    whitespace is collapsed, and must match on word boundaries."""

    def assertFloored(self, words):
        # Every source that could otherwise verify carries the short quote.
        self.epic(description=f"The CEO said: {WORDS}. we a")
        self.history = [moved_by(CEO_ID)]
        self.thread = [signed(f"{WORDS} — we, a, I")]
        got = self.verify(_with(words=words))
        self.assertEqual(got.status, rs.UNVERIFIED, got)
        self.assertIn(f"{rs.WORDS_FLOOR_CHARS} characters", got.reason)
        self.assertIn(f"{rs.WORDS_FLOOR_WORDS} words", got.reason)
        return got

    def test_the_floor(self):
        self.assertEqual((rs.WORDS_FLOOR_CHARS, rs.WORDS_FLOOR_WORDS), (40, 6))

    def test_a_one_letter_quote(self):
        self.assertFloored("a")

    def test_a_two_word_quote(self):
        self.assertFloored("we  should")

    def test_a_long_quote_of_too_few_words(self):
        self.assertFloored("Supercalifragilistic expialidocious-and-more-and-more")

    def test_many_short_words_under_the_character_floor(self):
        self.assertFloored("we a I it be on")

    def test_a_quote_landing_mid_word(self):
        # Long enough, but it starts inside "If" and ends inside "fast".
        mid = WORDS[1:-1]
        self.assertGreaterEqual(len(mid), rs.WORDS_FLOOR_CHARS)
        self.thread = [signed(WORDS)]
        got = self.verify(_with(words=mid))
        self.assertEqual(got.status, rs.UNVERIFIED, got)
        self.assertIn("word boundaries", got.reason)
        self.epic()
        self.thread = []
        self.history = [moved_by(CEO_ID)]
        got = self.verify(_with(words=mid))
        self.assertEqual(got.status, rs.UNVERIFIED, got)
        self.assertIn("word boundaries", got.reason)

    def test_a_whole_word_quote_at_the_floor_still_verifies(self):
        quote = "we should be running it hot and fast"
        self.assertGreaterEqual(len(quote.split()), rs.WORDS_FLOOR_WORDS)
        quote = "production we should be running it hot and fast"
        self.assertGreaterEqual(len(quote), rs.WORDS_FLOOR_CHARS)
        self.thread = [signed(f"He said: {WORDS}.")]
        self.assertEqual(self.verify(_with(words=quote)).status, rs.VERIFIED)

    def test_the_shared_reader_has_no_floor(self):
        # `read` and `changes_stage` are the contract the epic's other cards
        # read; the floor is the decision check's alone.
        reading = rs.read(_doc(stage="prelaunch", stage_decisions=[_with(words="go")]))
        self.assertEqual(reading.stage, rs.PRELAUNCH, reading)


class TheReleaseTrainIgnoresTheStageKeys(unittest.TestCase):
    """The module's claim that adding `stage` and `stage_decisions` breaks no
    repo's train, pinned against `release_train.check_schema` itself."""

    def test_check_schema_names_neither_key(self):
        for doc in (_doc(stage="prelaunch", stage_decisions=[DECISION]),
                    _doc(stage="live", stage_decisions=[DECISION, _with(stage="live")])):
            with self.subTest(doc=doc):
                problems = release_train.check_schema(json.loads(doc))
                self.assertEqual(problems, [], problems)
                for problem in problems:
                    self.assertNotIn("stage", problem)


# --------------------------------------------------------------------------- #
# 7. verify-decision CLI                                                       #
# --------------------------------------------------------------------------- #

class VerifyDecisionCli(unittest.TestCase):

    def test_no_linear_key_prints_unknown_and_exits_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "release.json"
            path.write_text(_doc(stage="prelaunch", stage_decisions=[DECISION]))
            env = {k: v for k, v in os.environ.items() if k != "LINEAR_API_KEY"}
            run = subprocess.run(
                [sys.executable, SCRIPT, "verify-decision", "--file", str(path),
                 "--repo", "DeltaSolv/deltasolv"],
                capture_output=True, text=True, env=env)
            self.assertEqual(run.returncode, 0, run.stderr)
            lines = run.stdout.splitlines()
            self.assertEqual(lines[0], "decision=unknown")
            self.assertTrue(lines[1].startswith("reason="), lines)
            self.assertIn("LINEAR_API_KEY", lines[1])

    def test_the_slug_is_the_repo_map_key_whose_value_is_the_repo(self):
        self.assertEqual(rs.slug_for("DeltaSolv/deltasolv"), "deltasolv")
        self.assertEqual(rs.slug_for("dreadnought-foundry/bureau-pipeline"),
                         "bureau-pipeline")
        self.assertIsNone(rs.slug_for("nobody/nothing"))

    def test_the_cli_verifies_the_last_decision_with_the_mapped_slug(self):
        seen = []

        def fake(entry, slug):
            seen.append((entry, slug))
            return rs.Verification(rs.VERIFIED, "stubbed")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "release.json"
            path.write_text(_doc(stage="prelaunch",
                                 stage_decisions=[_with(stage="live"), DECISION]))
            with mock.patch.dict(os.environ, {"LINEAR_API_KEY": "k"}), \
                    mock.patch.object(rs, "verify_decision", fake), \
                    mock.patch("sys.stdout") as out:
                code = rs.main(["verify-decision", "--file", str(path),
                                "--repo", "DeltaSolv/deltasolv"])
        self.assertEqual(code, 0)
        self.assertEqual(seen, [(DECISION, "deltasolv")])
        printed = "".join(c.args[0] for c in out.write.call_args_list)
        self.assertIn("decision=verified\n", printed)


if __name__ == "__main__":
    unittest.main()
