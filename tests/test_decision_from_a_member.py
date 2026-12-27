"""A decision comes from a member of the project.

GitHub describes a comment's writer in `author_association`, and that word
depends on what the reading token may see: one person reads MEMBER to one
token and CONTRIBUTOR to another. So an owner, member or collaborator is
accepted on that word, and anyone else on the access GitHub says they have to
the project: write or admin. When neither can be read, nothing starts, the
card stays where it is, and it says once that the answer was not read.
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import comment_access  # noqa: E402
import fix_budget  # noqa: E402
import fix_context  # noqa: E402
import fix_convergence  # noqa: E402
import hygiene_prs_held  # noqa: E402
import reconcile  # noqa: E402
import triage_repair  # noqa: E402

WORKER = "agent-bureau-bot[bot]"
HOLD = "🛑 Fix attempt 5 blocked: which table wins?"
ANSWER = "**Operator decision** — the second table wins."
SHA8 = "abcdef12"

#: What GitHub answers about each person's access; None is a failed read.
ACCESS = {
    "owner-as-member": "admin",
    "owner-as-less": "admin",
    "helper": "write",
    "passer-by": "read",
    "unreadable": None,
}

#: (who, the association GitHub gives, may their answer be acted on?)
FIVE_PEOPLE = (
    ("owner-as-member", "MEMBER", True),
    ("owner-as-less", "CONTRIBUTOR", True),
    ("helper", "COLLABORATOR", True),
    ("passer-by", "CONTRIBUTOR", False),
    ("unreadable", "CONTRIBUTOR", None),
)


def hold(body=HOLD):
    return {"id": 1, "user": {"login": WORKER, "type": "Bot"}, "body": body,
            "author_association": "NONE", "created_at": "2026-12-26T00:00:00Z"}


def says(login, association, body=ANSWER, number=2):
    return {"id": number, "user": {"login": login, "type": "User"}, "body": body,
            "author_association": association, "created_at": "2026-12-26T01:00:00Z"}


def looked_up(comments, asked=None):
    def read(login):
        if asked is not None:
            asked.append(login)
        return ACCESS[login]
    return comment_access.annotate(comments, read)


class FivePeopleTest(unittest.TestCase):

    def test_whose_answer_is_acted_on(self):
        for who, association, wanted in FIVE_PEOPLE:
            with self.subTest(who=who):
                thread = looked_up([hold(), says(who, association)])
                self.assertIs(fix_context.from_member(thread[1]), wanted)
                got = fix_context.operator_decision(thread, WORKER)
                self.assertIs(got, thread[1] if wanted else None)
                unread = fix_context.unread_decision(thread, WORKER)
                self.assertIs(unread, thread[1] if wanted is None else None)

    def test_the_word_alone_needs_no_lookup(self):
        for association in ("OWNER", "MEMBER", "COLLABORATOR"):
            asked = []
            thread = looked_up([hold(), says("helper", association)], asked)
            self.assertEqual(asked, [])
            self.assertIs(fix_context.from_member(thread[1]), True)

    def test_contributor_alone_is_never_enough(self):
        for association in ("CONTRIBUTOR", "NONE", "FIRST_TIME_CONTRIBUTOR", "", None):
            with self.subTest(association=association):
                self.assertIsNone(
                    fix_context.from_member(says("owner-as-less", association)))

    def test_a_missing_word_is_looked_up(self):
        c = says("owner-as-less", "x")
        del c["author_association"]
        self.assertIs(fix_context.from_member(looked_up([c])[0]), True)

    def test_a_bot_is_never_a_member(self):
        c = {**hold(ANSWER), "author_association": "MEMBER"}
        self.assertIs(fix_context.from_member(c), False)
        self.assertIs(fix_context.from_member({"user": None, "body": ANSWER}), False)

    def test_only_answers_are_looked_up_and_each_person_once(self):
        asked = []
        looked_up([hold(), says("passer-by", "NONE", "any news?"),
                   says("owner-as-less", "NONE"), says("owner-as-less", "NONE")], asked)
        self.assertEqual(asked, ["owner-as-less"])

    def test_the_lookups_are_capped_and_the_newest_go_first(self):
        asked = []

        def read(login):
            asked.append(login)
            return "write"
        many = [says(f"p{i}", "NONE", number=i) for i in range(comment_access.LOOKUPS + 3)]
        comment_access.annotate(many, read)
        self.assertEqual(len(asked), comment_access.LOOKUPS)
        self.assertEqual(asked[0], many[-1]["user"]["login"])
        self.assertIsNone(fix_context.from_member(many[0]), "past the cap is not read")

    def test_a_long_thread_is_read(self):
        thread = [hold(), says("helper", "COLLABORATOR"),
                  *(says(f"p{i}", "NONE", number=i) for i in range(3, 53))]
        comment_access.annotate(thread, lambda login: "read")
        self.assertIs(fix_context.operator_decision(thread, WORKER), thread[1])

    def test_reads_that_do_not_answer_end_the_asking(self):
        asked = []
        many = [says(f"p{i}", "NONE", number=i) for i in range(20)]
        comment_access.annotate(many, asked.append)
        self.assertEqual(len(asked), comment_access.FAILED_LOOKUPS)
        self.assertTrue(all(fix_context.from_member(c) is None for c in many))


class MixedThreadTest(unittest.TestCase):

    def test_a_refused_comment_never_hides_an_accepted_one(self):
        thread = looked_up([hold(), says("helper", "COLLABORATOR"),
                            says("passer-by", "NONE")])
        self.assertIs(fix_context.operator_decision(thread, WORKER), thread[1])

    def test_an_unread_answer_newer_than_an_accepted_one_starts_nothing(self):
        thread = looked_up([hold(), says("helper", "COLLABORATOR"),
                            says("unreadable", "NONE")])
        self.assertIsNone(fix_context.operator_decision(thread, WORKER))
        self.assertIs(fix_context.unread_decision(thread, WORKER), thread[2])

    def test_an_accepted_answer_newer_than_an_unread_one_stands(self):
        thread = looked_up([hold(), says("unreadable", "NONE"),
                            says("helper", "COLLABORATOR")])
        self.assertIs(fix_context.operator_decision(thread, WORKER), thread[2])
        self.assertIsNone(fix_context.unread_decision(thread, WORKER))


class EveryReaderTest(unittest.TestCase):

    def test_the_comment_start(self):
        wanted = {True: ("PROCEED", fix_context.TRIGGER_STANDING),
                  False: ("SKIP", fix_context.SKIP_NOT_A_MEMBER),
                  None: ("SKIP", fix_context.SKIP_ACCESS_UNREAD)}
        for who, association, may in FIVE_PEOPLE:
            with self.subTest(who=who):
                thread = looked_up([hold(), says(who, association)])
                self.assertEqual(fix_context.decision_trigger(thread, WORKER), wanted[may])
                self.assertIn(wanted[may][1], fix_context.trigger_report(thread, WORKER))

    def test_the_rendered_thread(self):
        for who, association, may in FIVE_PEOPLE:
            with self.subTest(who=who):
                thread = looked_up([hold(), says(who, association)])
                self.assertEqual("## Operator decision" in fix_context.render(thread, WORKER),
                                 may is True)

    def test_the_convergence_halt(self):
        spent = [hold(f"{fix_convergence.NO_PROGRESS} (head `{SHA8}`)")] * \
            fix_convergence.HALT_AFTER
        for who, association, may in FIVE_PEOPLE:
            with self.subTest(who=who):
                got = fix_convergence.halt(
                    looked_up([*spent, says(who, association)]), SHA8, WORKER)
                self.assertEqual(got.halted, may is not True)
                self.assertEqual(got.cleared, may is True)

    def test_answered_as_the_shell_reads_it(self):
        for who, association, may in FIVE_PEOPLE:
            with self.subTest(who=who):
                self.assertIs(
                    fix_context.answered(looked_up([says(who, association)])), may is True)
        self.assertIs(fix_context.answered([]), False)
        with open(os.path.join(SCRIPTS, "resolve_fix_pr.sh"), encoding="utf-8") as fh:
            shell = fh.read()
        self.assertEqual(shell.count("fc.answered(newer)"), 2)
        self.assertNotIn("_is_human", shell)

    def test_no_place_decides_on_its_own(self):
        """The rule's two halves, a person and the phrase, are joined in
        fix_context alone; comment_access asks it only whom to look up."""
        found = {}
        for folder, ends in (("scripts", (".py", ".sh")), (".github/workflows", (".yml",))):
            for name in sorted(os.listdir(os.path.join(ROOT, folder))):
                if name == "fix_context.py" or not name.endswith(ends):
                    continue
                with open(os.path.join(ROOT, folder, name), encoding="utf-8") as fh:
                    used = set(re.findall(
                        r"\b(_is_human|is_decision_body|DECISION_PHRASE|_DECISION_RE)\b(?=[(.])",
                        fh.read()))
                if used:
                    found[name] = used
        self.assertEqual(found, {"comment_access.py": {"is_decision_body"}})

    def test_the_held_lane_leaves_an_unread_answer_to_the_sweep(self):
        for who, association, may in FIVE_PEOPLE:
            with self.subTest(who=who):
                thread = [hold(), says(who, association)]

                def gh(argv):
                    m = re.search(r"collaborators/([^/]+)/permission", argv[2])
                    if m:
                        if ACCESS[m[1]] is None:
                            raise RuntimeError("refused")
                        return json.dumps({"permission": ACCESS[m[1]]})
                    return json.dumps([thread])
                pull = {"number": 7, "headRefOid": "a" * 40, "comments": [
                    {"author": {"login": "agent-bureau-bot"}, "body": HOLD}]}
                stop = RuntimeError("read on past the answer")
                with mock.patch.object(comment_access.time, "sleep"), mock.patch.object(hygiene_prs_held, "_named_checks", side_effect=stop):
                    if may is False:
                        with self.assertRaises(RuntimeError):
                            hygiene_prs_held.held("o/r", pull, mock.Mock(gh=gh), {})
                    else:
                        self.assertEqual(
                            hygiene_prs_held.held("o/r", pull, mock.Mock(gh=gh), {}), [])


class UsedOnlyOnceReadTest(unittest.TestCase):
    """An answer is used up by a run that read it, never by one that could not."""

    #: No time on it: `RECEIPT_LAG` has its own test below.
    RESTART = {**hold(f"🔓 {reconcile.DECISION_RESTART_TAG}: picked up."), "created_at": None}

    def thread(self, *after):
        return [hold(), says("helper", "COLLABORATOR"), *after]

    def used(self, *after):
        t = self.thread(*after)
        return fix_context.decision_consumed(t, t[1], WORKER)

    def test_a_run_that_could_not_read_it_puts_it_back(self):
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        report = hold("🤖 pushed no new commit")
        self.assertEqual(fix_context.RESTART_TAG, reconcile.DECISION_RESTART_TAG)
        self.assertTrue(self.used(self.RESTART))
        self.assertFalse(self.used(self.RESTART, unread))
        self.assertFalse(self.used(self.RESTART, unread, report),
                         "what that run says next does not use it")
        self.assertTrue(self.used(self.RESTART, unread, self.RESTART))
        self.assertFalse(self.used(self.RESTART, unread, self.RESTART, unread))

    def test_a_later_note_never_takes_back_a_use(self):
        """A run read the answer and worked on it. A later run that could not
        read it says so, and the answer stays used: one answer, one start."""
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        attempt = hold("🔧 Fix attempt 6 pushed")
        self.assertTrue(self.used(self.RESTART, attempt, unread))
        self.assertTrue(self.used(attempt, unread))
        self.assertTrue(self.used(self.RESTART, attempt, unread, unread))
        self.assertTrue(self.used(self.RESTART, unread, self.RESTART, attempt, unread))
        self.assertFalse(self.used(self.RESTART, unread, attempt, self.RESTART, unread),
                         "a run that could not read it did not use it")

    def test_only_a_fix_runs_own_report_uses_it_before_a_note(self):
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        other = hold("♻️ The branch was brought up to date.")
        self.assertFalse(self.used(self.RESTART, other, unread))

    def test_words_about_doing_nothing_do_not_use_it(self):
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        refused = hold(fix_context.refused_notice([says("passer-by", "NONE", number=8)]))
        idle = hold(f"🟡 {fix_context.NOOP_TAG}: did nothing")
        self.assertFalse(self.used(refused))
        self.assertFalse(self.used(self.RESTART, refused, idle, unread))
        self.assertTrue(self.used(says("passer-by", "NONE", refused["body"]), self.RESTART))

    def test_the_note_is_the_loops_own_and_names_the_answer(self):
        note = fix_context.unread_notice(says("helper", "x"))
        self.assertTrue(self.used(self.RESTART, says("passer-by", "NONE", note)))
        other = fix_context.unread_notice(says("helper", "x", number=22))
        self.assertTrue(self.used(self.RESTART, hold(other)))

    def test_a_receipt_on_the_heels_of_the_note_is_for_the_run_that_wrote_it(self):
        def at(c, second):
            return {**c, "created_at": f"2026-12-01T00:{second // 60:02}:{second % 60:02}Z"}
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        self.assertFalse(self.used(at(unread, 0), at(self.RESTART, 20)))
        self.assertTrue(self.used(at(unread, 0), at(self.RESTART, 90)))
        self.assertTrue(self.used(at(unread, 0), at(self.RESTART, 20), at(self.RESTART, 900)))

    def test_an_answer_the_loop_moved_past_is_left_behind(self):
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        def behind(*after):
            t = self.thread(*after)
            got = fix_context.left_behind(t, WORKER)
            return got is t[1]
        self.assertTrue(behind(unread, hold()), "a new escalation after the note")
        self.assertFalse(behind(unread), "still in the window")
        self.assertFalse(behind(hold()), "never noted: an answer to an earlier round")
        self.assertFalse(behind(unread, self.RESTART, hold()), "a run was started on it")
        self.assertFalse(behind(unread, hold(), says("helper", "x")), "answered again")

    def test_after_the_last_try_it_stays_used_and_the_sweep_can_tell(self):
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        tries = [self.RESTART, unread] * fix_context.UNREAD_RUNS
        self.assertTrue(self.used(*tries))
        t = self.thread(*tries)
        self.assertTrue(fix_context.unread_runs_spent(t, t[1], WORKER))
        t = self.thread(*tries[:-2])
        self.assertFalse(fix_context.unread_runs_spent(t, t[1], WORKER))


class NoMoreStartsTest(unittest.TestCase):
    """After the last note no sweep starts another run, until there is
    something new to run on. Every sweep asks this one gate."""

    def blocked(self, *thread, read=True):
        """The gate's answer, and how many times it read the whole thread."""
        pr = {"number": 7, "headRefName": "agent/DRE-2409-x", "comments": [
            {"author": {"login": c["user"]["login"].removesuffix("[bot]")}, "body": c["body"]}
            for c in thread]}
        whole = mock.Mock(return_value=looked_up(list(thread)) if read else [])
        with mock.patch.object(reconcile, "card_parked_for_human", return_value=False), \
                mock.patch.object(reconcile, "_pr_thread", whole), \
                contextlib.redirect_stdout(io.StringIO()):
            return reconcile.fix_dispatch_blocked(pr), whole.call_count

    def test_the_gate(self):
        note = hold(fix_context.unread_notice({"id": 2}))
        other = hold(fix_context.unread_notice({"id": 3}))
        spent = [note] * fix_context.UNREAD_RUNS
        self.assertEqual(self.blocked(hold()), (False, 0))
        self.assertEqual(self.blocked(*spent[1:]), (False, 0))
        self.assertEqual(self.blocked(*spent[1:], other), (False, 1), "counted apart")
        self.assertEqual(self.blocked(*spent), (True, 1))
        self.assertEqual(self.blocked(*spent, says("helper", "NONE", "any news?")), (True, 1))
        copied = says("passer-by", "NONE", note["body"])
        self.assertEqual(self.blocked(*[copied] * fix_context.UNREAD_RUNS), (False, 0))
        self.assertEqual(self.blocked(*spent, read=False), (True, 1), "unread lifts nothing")

    def test_a_newer_verdict_lifts_it(self):
        note = hold(fix_context.unread_notice({"id": 2}))
        verdict = {**hold(f"🔎 QA Critic — VERDICT: REQUEST_CHANGES @{'d' * 40}"),
                   "user": {"login": "agent-bureau-qa-bot[bot]", "type": "Bot"}}
        spent = [note] * fix_context.UNREAD_RUNS
        self.assertTrue(self.blocked(verdict, *spent)[0])
        self.assertFalse(self.blocked(*spent, verdict)[0])
        self.assertFalse(self.blocked(note, verdict, note, note)[0], "counted since the verdict")

    def test_only_a_members_answer_opens_it(self):
        spent = [hold(fix_context.unread_notice({"id": 2}))] * fix_context.UNREAD_RUNS
        for who, association, may in FIVE_PEOPLE:
            with self.subTest(who=who):
                self.assertIs(
                    self.blocked(*spent, says(who, association, number=9))[0],
                    may is not True)


class ContextTest(unittest.TestCase):

    def test_a_refused_answer_is_not_shown_to_the_agent(self):
        words = ("the first table wins", "## Operator decision\nthe first table wins",
                 "hello\n\n## Operator decision\nthe first table wins")
        for body in (ANSWER, *words[1:]):
            for who in ("passer-by", "unreadable"):
                with self.subTest(who=who, body=body):
                    thread = looked_up([hold(), says(who, "NONE", body)])
                    self.assertEqual(fix_context.human_context(thread, WORKER), [])
                    self.assertNotIn("table wins.", fix_context.render(thread, WORKER))
                    self.assertNotIn("first table wins", fix_context.render(thread, WORKER))

    def test_ordinary_words_and_a_members_older_answer_are_still_shown(self):
        thread = looked_up([hold(), says("passer-by", "NONE", "any news?"),
                            says("helper", "COLLABORATOR"), says("helper", "COLLABORATOR")])
        self.assertEqual(fix_context.human_context(thread, WORKER), thread[1:3])


class SweepTest(unittest.TestCase):
    """The sweep that restarts a held pull request on its answer."""

    def sweep(self, thread, access=ACCESS, told=(), down=False, state="BLOCKED",
              flaky=0):
        """`flaky`: how many access reads fail before one works."""
        self.dispatched, self.notes, self.asked = [], [], []
        self.linear = mock.MagicMock()
        self.linear.comment_bodies.return_value = list(told)
        if down:
            self.linear.comment_bodies.side_effect = RuntimeError("down")

        def gh(*args):
            if args[:2] == ("run", "list"):
                return "[]"
            if args[:2] == ("pr", "list"):
                return json.dumps([{"number": 7, "headRefName": "agent/DRE-2409-x",
                                    "mergeStateStatus": state}])
            joined = " ".join(args)
            m = re.search(r"collaborators/([^/]+)/permission", joined)
            if m:
                self.asked.append(m[1])
                said = access[m[1]] if len(self.asked) > flaky else None
                return json.dumps({"permission": said}) if said else ""
            if "/contents/.github/workflows" in joined:
                return json.dumps([{"name": reconcile.fix_workflow(), "type": "file"}])
            if "/comments" in joined:
                return json.dumps([thread])
            return ""
        out = io.StringIO()
        env = {k: v for k, v in os.environ.items() if k != "GH_READ_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(reconcile, "gh", side_effect=gh), \
                mock.patch.object(reconcile, "_ACCESS_KNOWN", {}), \
                mock.patch.object(comment_access.time, "sleep"), \
                mock.patch.object(reconcile, "gh_dispatch",
                                  side_effect=lambda *a: self.dispatched.append(a)), \
                mock.patch.object(reconcile, "_post_pr_note",
                                  side_effect=lambda n, b: self.notes.append(b) or True), \
                mock.patch.object(reconcile, "_release_card") as self.released, \
                mock.patch.object(reconcile, "linear_ops", self.linear), \
                contextlib.redirect_stdout(out):
            reconcile.restart_answered_blockers()
        return out.getvalue()

    def test_the_five_people(self):
        for who, association, may in FIVE_PEOPLE:
            with self.subTest(who=who):
                self.sweep([hold(), says(who, association)])
                self.assertEqual(len(self.dispatched), 1 if may else 0)
                self.assertEqual(self.released.called, may is True)
                self.assertEqual(self.linear.cmd_comment.called, may is None)
                if may is None:
                    self.assertEqual(self.notes, [])

    def test_a_refused_answer_is_said_once_on_the_pull_request(self):
        thread = [hold(), says("passer-by", "CONTRIBUTOR")]
        self.sweep(thread)
        (note,) = self.notes
        self.assertIn("not a member of the project", note)
        self.assertIn("(comment 2)", note)
        self.assertNotIn("second table", note, "never the comment's own words")
        self.linear.cmd_comment.assert_not_called()
        self.linear.cmd_advance.assert_not_called()
        self.sweep([*thread, hold(note)])
        self.assertEqual(self.notes, [], "said once")
        self.sweep([*thread, hold(note), says("passer-by", "NONE", number=5)])
        self.assertEqual(len(self.notes), 1, "a newer one is said too")
        copied = says("passer-by", "NONE", note, number=6)
        self.sweep([*thread, copied])
        self.assertEqual(len(self.notes), 1, "only the loop's own note counts")

    def test_one_pull_request_gets_a_few_of_those_replies(self):
        thread = [hold()]
        for number in range(10, 16):
            thread.append(says("passer-by", "NONE", number=number))
            self.sweep(thread)
            thread += [hold(note) for note in self.notes]
        said = [c for c in thread if fix_context.REFUSED_TAG in c["body"]]
        self.assertEqual(len(said), fix_context.REFUSED_NOTES)
        self.sweep([*thread, says("helper", "MEMBER", number=20)])
        self.assertEqual(len(self.dispatched), 1, "a member's answer still counts")

    def test_the_refusal_never_stands_in_a_members_way(self):
        note = hold(fix_context.refused_notice([says("passer-by", "NONE", number=9)]))
        self.sweep([hold(), says("helper", "COLLABORATOR"),
                    says("passer-by", "NONE", number=9), note])
        self.assertEqual(len(self.dispatched), 1)
        # Someone given access later: the same answer counts from then on.
        note = hold(fix_context.refused_notice([says("helper", "NONE")]))
        self.sweep([hold(), says("helper", "NONE"), note])
        self.assertEqual(len(self.dispatched), 1)

    def test_the_refusal_is_not_the_loops_word(self):
        """A passer-by cannot quiet the sweep or the held lane."""
        body = fix_context.refused_notice([says("passer-by", "NONE")])
        self.assertFalse(reconcile.is_fix_loop_word(
            {"author": {"login": "agent-bureau-bot"}, "body": body}))
        first = hold()
        self.assertIs(hygiene_prs_held.standing_hold(
            [first, says("passer-by", "NONE"), hold(body)]), first)

    def test_one_failed_read_is_not_news(self):
        self.sweep([hold(), says("owner-as-less", "CONTRIBUTOR")], flaky=2)
        self.linear.cmd_comment.assert_not_called()
        self.assertEqual(len(self.dispatched), 1)
        self.sweep([hold(), says("unreadable", "NONE")])
        self.assertEqual(len(self.asked), 3)

    def test_an_unread_answer_is_said_on_the_card_and_the_card_stays(self):
        log = self.sweep([hold(), says("unreadable", "CONTRIBUTOR")])
        (card, note), _ = self.linear.cmd_comment.call_args
        self.assertEqual(card, "DRE-2409")
        self.assertIn("has not been read", note)
        self.assertIn("PR #7", note)
        self.assertIn("could not be read", log)
        self.linear.cmd_advance.assert_not_called()
        self.linear.remove_label.assert_not_called()
        # The sweep reads it again, so this note parks nothing: whatever puts
        # the card in Triage later is not answered as if this had.
        self.assertIsNone(triage_repair.arrival_row({}, [note]))
        # Said once for each answer.
        self.sweep([hold(), says("unreadable", "CONTRIBUTOR")], told=[note])
        self.linear.cmd_comment.assert_not_called()
        self.sweep([hold(), says("unreadable", "CONTRIBUTOR", number=22)], told=[note])
        self.linear.cmd_comment.assert_called_once()

    def test_the_answer_is_still_there_once_it_can_be_read(self):
        thread = [hold(), says("unreadable", "CONTRIBUTOR")]
        self.sweep(thread)
        self.assertEqual((self.dispatched, self.notes), ([], []))
        self.sweep(thread, access={"unreadable": "admin"})
        self.assertEqual(len(self.dispatched), 1)
        self.assertTrue(self.released.called)

    def test_an_old_unread_answer_the_loop_moved_past_says_nothing(self):
        self.sweep([hold(), says("unreadable", "CONTRIBUTOR"),
                    hold(f"🔓 {reconcile.DECISION_RESTART_TAG}: picked up.")])
        self.linear.cmd_comment.assert_not_called()

    def test_an_answer_no_run_could_read_goes_back_to_the_queue_once(self):
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        restart = hold(f"🔓 {reconcile.DECISION_RESTART_TAG}: picked up.")
        thread = [hold(), says("helper", "COLLABORATOR"), restart, unread]
        self.sweep(thread)
        self.assertEqual(len(self.dispatched), 1, "one more run reads it")
        thread = thread[:2] + [restart, unread] * fix_context.UNREAD_RUNS
        self.sweep(thread)
        self.assertEqual(self.dispatched, [])
        (card, note), _ = self.linear.cmd_comment.call_args
        self.assertIn("answer again", note)
        self.linear.cmd_advance.assert_called_once_with(
            "DRE-2409", reconcile.PARKED_STATE, reconcile.REVIEW_LANE)
        # Triage Repair knows who sent the card, and rewrites nothing.
        row = triage_repair.arrival_row({}, [note])
        self.assertEqual((row or {}).get("unit"), "reconcile.py#_say_answer_not_read")
        self.assertEqual(row["repair"], "none")
        self.sweep(thread, told=[note])
        self.linear.cmd_comment.assert_not_called()
        self.linear.cmd_advance.assert_not_called()

    def test_the_last_try_is_said_even_while_it_still_cannot_be_read(self):
        """A conflicted pull request whose card was never parked: the conflict
        sweep's runs left the notes, and the lookup keeps failing."""
        note = hold(fix_context.unread_notice(says("unreadable", "NONE")))
        thread = [hold(), says("unreadable", "NONE"), *[note] * fix_context.UNREAD_RUNS]
        self.sweep(thread, state="DIRTY")
        self.assertIn("answer again", self.linear.cmd_comment.call_args[0][1])
        self.linear.cmd_advance.assert_called_once()

    def test_a_run_that_ended_without_a_word_is_not_called_unread(self):
        """The answer was read, and why the run ended is not known here, so
        the card is told nothing and stays in its lane."""
        old = {**hold(f"🔓 {reconcile.DECISION_RESTART_TAG}: picked up."),
               "created_at": "2026-12-01T00:00:00Z"}
        for state in ("BLOCKED", "DIRTY"):
            with self.subTest(state=state):
                self.sweep([hold(), says("owner-as-less", "CONTRIBUTOR"), old], state=state)
                self.assertEqual((self.dispatched, self.notes), ([], []))
                self.linear.cmd_comment.assert_not_called()
                self.linear.cmd_advance.assert_not_called()

    def test_an_answer_left_behind_is_asked_for_again(self):
        unread = hold(fix_context.unread_notice(says("helper", "x")))
        thread = [hold(), says("helper", "COLLABORATOR"), unread, hold()]
        self.sweep(thread)
        self.assertEqual(self.dispatched, [])
        note = self.linear.cmd_comment.call_args[0][1]
        self.assertIn("answer again", note)
        self.linear.cmd_advance.assert_not_called()
        self.sweep(thread, told=[note])
        self.linear.cmd_comment.assert_not_called()

    def test_a_newer_unread_answer_over_a_members_asks_to_answer_again(self):
        self.sweep([hold(), says("helper", "COLLABORATOR"),
                    says("unreadable", "NONE", number=9)])
        self.assertEqual(self.dispatched, [])
        self.assertIn("answer again", self.linear.cmd_comment.call_args[0][1])

    def test_a_card_that_cannot_be_told_does_not_stop_the_sweep(self):
        with mock.patch.object(reconcile, "_write_failures", []) as failures:
            self.sweep([hold(), says("unreadable", "CONTRIBUTOR")], down=True)
        self.assertEqual(self.dispatched, [])
        self.assertEqual(len(failures), 1)


class LookupTest(unittest.TestCase):

    def setUp(self):
        patched = mock.patch.object(comment_access.time, "sleep")
        patched.start()
        self.addCleanup(patched.stop)

    def test_a_failed_read_is_tried_again_and_a_good_one_is_kept(self):
        said, asked, known = [None, "", '{"permission": "write"}'], [], {}

        def run(*args):
            asked.append(args)
            got = said.pop(0)
            if got is None:
                raise OSError("no")
            return got
        self.assertEqual(comment_access.reader("o/r", run, known)("helper"), "write")
        self.assertEqual(len(asked), 3)
        self.assertEqual(comment_access.reader("o/r", run, known)("helper"), "write")
        self.assertEqual(len(asked), 3, "one read for each person in a job")
        said[:] = [""] * 6
        self.assertIsNone(comment_access.reader("o/other", run, known)("helper"),
                          "another project is another answer")
        self.assertIsNone(comment_access.reader("o/other", run, known)("helper"))
        self.assertEqual(len(asked), 9, "a failed read is never kept")

    def test_what_counts_as_an_answer_from_github(self):
        for raw, wanted in (('{"permission": "admin"}', "admin"),
                            ('{"permission": "none"}', "none"),
                            ('{"permission": "owner"}', None), ("{}", None),
                            ("[]", None), ("", None), ("not json", None), (None, None)):
            with self.subTest(raw=raw):
                asked = []
                read = comment_access.reader(
                    "o/r", lambda *a: asked.append(a) or raw)
                self.assertEqual(read("helper"), wanted)
                self.assertEqual(asked, [("api", "repos/o/r/collaborators/helper/permission")]
                                 * (1 if wanted else 3))

    def test_a_failed_read_and_an_odd_name_are_not_read(self):
        def fails(*_a):
            raise OSError("no")
        self.assertIsNone(comment_access.reader("o/r", fails)("helper"))
        never = mock.Mock()
        for name in ("a/b", "", None, "x?y", "-R"):
            self.assertIsNone(comment_access.reader("o/r", never)(name))
        never.assert_not_called()

    def run_cli(self, thread, stub, *more, code=0, job=None):
        with tempfile.TemporaryDirectory() as td:
            gh = os.path.join(td, "gh")
            with open(gh, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\n" + stub)
            os.chmod(gh, 0o755)  # nosec B103 — a test stub on PATH
            path = os.path.join(td, "thread.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(thread if isinstance(thread, str) else json.dumps(thread))
            proc = subprocess.run(  # nosec B603
                [sys.executable, os.path.join(SCRIPTS, "comment_access.py"),
                 "--thread", path, "--repo", "o/r", *more], capture_output=True, text=True,
                env={**os.environ, "PATH": td + os.pathsep + os.environ["PATH"],
                     "GH_TOKEN": "reader-token", "WRITER_TOKEN": "writer-token",
                     "WROTE": os.path.join(td, "wrote"), "RUNNER_TEMP": job or td})
            wrote = os.path.join(td, "wrote")
            self.wrote = open(wrote, encoding="utf-8").read() if os.path.exists(wrote) else ""
            self.assertEqual(proc.returncode, code, proc.stderr)
            with open(path, encoding="utf-8") as fh:
                return fh.read(), proc.stdout + proc.stderr

    def test_the_command_writes_the_access_beside_the_comment(self):
        thread = [[hold()], [says("owner-as-less", "CONTRIBUTOR")]]
        raw, _ = self.run_cli(thread, "echo '{\"permission\": \"admin\"}'\n")
        pages = json.loads(raw)
        self.assertEqual([len(p) for p in pages], [1, 1], "the pages keep their shape")
        self.assertIsNotNone(
            fix_context.operator_decision(fix_context.flatten_pages(pages), WORKER))

    def test_the_command_says_what_it_could_not_read_and_starts_nothing(self):
        raw, said = self.run_cli(
            [[hold(), says("owner-as-less", "CONTRIBUTOR")]], "exit 1\n")
        self.assertIn("could not be read", said)
        self.assertNotIn("the second table wins", said)
        self.assertIsNone(fix_context.operator_decision(
            fix_context.flatten_pages(json.loads(raw)), WORKER))
        raw, said = self.run_cli("not json", "exit 1\n")
        self.assertEqual(raw, "not json")

    STOP = ("--unread", "stop", "--pr", "7", "--worker-login", WORKER)
    ASIDE = ("--unread", "set-aside", "--pr", "7", "--worker-login", WORKER)
    #: Refuses the access read; keeps what was posted, and with whose sign-in.
    REFUSES = 'case "$*" in *permission*) exit 1;; esac\necho "$GH_TOKEN $*" >> "$WROTE"\n'

    def test_a_fix_run_stops_on_a_waiting_answer_it_could_not_read(self):
        waiting = [[hold(), says("owner-as-less", "CONTRIBUTOR")]]
        raw, _ = self.run_cli(waiting, self.REFUSES, *self.STOP, code=3)
        self.assertEqual(json.loads(raw)[0][1]["body"], ANSWER, "the answer is kept")
        self.assertIn("writer-token pr comment 7 --repo o/r", self.wrote)
        self.assertIn(f"{fix_context.UNREAD_TAG} (comment 2)", self.wrote)
        for said in ("admin", "read"):
            self.run_cli(waiting, f"echo '{{\"permission\": \"{said}\"}}'\n", *self.STOP)
            self.assertEqual(self.wrote, "")
        # Outside the window it answers nothing, so it stops nothing.
        self.run_cli([[says("owner-as-less", "NONE")]], self.REFUSES, *self.STOP)
        self.assertEqual(self.wrote, "")

    def test_the_last_note_is_the_last(self):
        note = hold(fix_context.unread_notice(says("unreadable", "NONE")))
        waiting = [hold(), says("unreadable", "NONE")]
        for before, posts in ((fix_context.UNREAD_RUNS - 1, True),
                              (fix_context.UNREAD_RUNS, False)):
            with self.subTest(notes=before):
                self.run_cli([[*waiting, *[note] * before]], self.REFUSES, *self.STOP, code=3)
                self.assertEqual(fix_context.UNREAD_TAG in self.wrote, posts)

    def test_a_run_that_reads_a_noted_answer_says_it_was_picked_up(self):
        """Started by hand or by the medic, with no sweep to post the receipt."""
        note = hold(fix_context.unread_notice(says("helper", "x")))
        restart = {**hold(f"🔓 {fix_context.RESTART_TAG}: picked up."), "created_at": None}
        yes = "echo \"$GH_TOKEN $*\" >> \"$WROTE\"; echo '{\"permission\": \"write\"}'\n"
        for after, posts in (([note], True), ([note, restart], False), ([], False)):
            with self.subTest(after=len(after)):
                self.run_cli([[hold(), says("helper", "COLLABORATOR"), *after]], yes, *self.STOP)
                self.assertEqual("writer-token pr comment 7" in self.wrote, posts)
                self.assertEqual(fix_context.RESTART_TAG in self.wrote, posts)

    def test_a_run_already_going_keeps_to_the_answer_it_read(self):
        raw, _ = self.run_cli(
            [[hold(), says("helper", "COLLABORATOR")], [says("unreadable", "NONE", number=9)]],
            self.REFUSES, *self.ASIDE)
        pages = json.loads(raw)
        self.assertEqual([[c["id"] for c in p] for p in pages], [[1, 2], []])
        self.assertEqual(fix_context.operator_decision(
            fix_context.flatten_pages(pages), WORKER)["id"], 2)
        self.assertIn(f"{fix_context.UNREAD_TAG} (comment 9)", self.wrote)

    def test_a_read_that_worked_is_kept_for_the_whole_job(self):
        with tempfile.TemporaryDirectory() as job:
            thread = [[hold(), says("owner-as-less", "CONTRIBUTOR")]]
            self.run_cli(thread, "echo '{\"permission\": \"admin\"}'\n", job=job)
            raw, _ = self.run_cli(thread, self.REFUSES, *self.STOP, job=job)
            self.assertIs(fix_context.from_member(json.loads(raw)[0][1]), True)
            # A failed read is never kept.
            other = [[hold(), says("helper", "NONE")]]
            self.run_cli(other, self.REFUSES, *self.STOP, job=job, code=3)
            self.run_cli(other, "echo '{\"permission\": \"write\"}'\n", *self.STOP, job=job)

    def test_a_refused_read_is_tried_again(self):
        with tempfile.TemporaryDirectory() as td:
            once = os.path.join(td, "asked")
            raw, _ = self.run_cli(
                [[hold(), says("owner-as-less", "CONTRIBUTOR")]],
                f"[ -e {once} ] || {{ touch {once}; exit 1; }}\n"
                "echo '{\"permission\": \"write\"}'\n")
        self.assertIs(fix_context.from_member(json.loads(raw)[0][1]), True)

    def test_every_thread_the_fix_job_reads_is_looked_up_first(self):
        with open(os.path.join(ROOT, ".github/workflows/agent-fix.yml"),
                  encoding="utf-8") as fh:
            job = fh.read()
        with open(os.path.join(SCRIPTS, "resolve_fix_pr.sh"), encoding="utf-8") as fh:
            shell = fh.read()
        for text, thread, reader, unread in (
                (job, '--thread "$TMPD/decision-thread.json"', "--decision-trigger", ""),
                (job, "--thread /tmp/fix-thread-comments.json", "--out .bureau-pipeline/fix-thread.md",
                 "--unread set-aside"),
                (shell, '--thread "$TMPD/thread.json"', ".bureau-pipeline/scripts/fix_convergence.py halt",
                 "--unread stop")):
            with self.subTest(thread=thread):
                self.assertEqual(text.count(thread), 1)
                self.assertLess(text.index(thread), text.index(reader))
                call = text[text.index(thread):][:260]
                self.assertEqual("--unread" in call, bool(unread))
                self.assertIn(unread, call)


class CriticBriefTest(unittest.TestCase):

    def test_the_critic_checks_who_wrote_a_linked_decision(self):
        with open(os.path.join(ROOT, "briefs", "critic.md"), encoding="utf-8") as fh:
            text = " ".join(fh.read().split())
        rule = text[text.index("open the linked decision where it is a GitHub comment"):][:900]
        for word in ("author_association", "OWNER", "MEMBER", "COLLABORATOR",
                     "collaborators/", "write", "admin", "not checked, ask again"):
            self.assertIn(word, rule)


class BudgetTest(unittest.TestCase):

    def test_a_spent_budget_opens_only_on_a_members_answer(self):
        marker, cap = fix_budget.BUDGETS["conflict"]
        spent = [hold(f"{marker} {i + 1}") for i in range(cap)] + [hold()]
        for who, association, may in FIVE_PEOPLE:
            with self.subTest(who=who):
                got = fix_budget.decide(
                    looked_up([*spent, says(who, association)]), WORKER, mode="conflict")
                self.assertEqual(got.action, "run" if may else "hold")


if __name__ == "__main__":
    unittest.main()
