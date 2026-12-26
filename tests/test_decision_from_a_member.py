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
                with mock.patch.object(hygiene_prs_held, "_named_checks", side_effect=stop):
                    if may is False:
                        with self.assertRaises(RuntimeError):
                            hygiene_prs_held.held("o/r", pull, mock.Mock(gh=gh), {})
                    else:
                        self.assertEqual(
                            hygiene_prs_held.held("o/r", pull, mock.Mock(gh=gh), {}), [])


class SweepTest(unittest.TestCase):
    """The sweep that restarts a held pull request on its answer."""

    def sweep(self, thread, access=ACCESS, told=(), down=False):
        self.dispatched, self.notes = [], []
        self.linear = mock.MagicMock()
        self.linear.comment_bodies.return_value = list(told)
        if down:
            self.linear.comment_bodies.side_effect = RuntimeError("down")

        def gh(*args):
            if args[:2] == ("run", "list"):
                return "[]"
            if args[:2] == ("pr", "list"):
                return json.dumps([{"number": 7, "headRefName": "agent/DRE-2409-x",
                                    "mergeStateStatus": "BLOCKED"}])
            joined = " ".join(args)
            m = re.search(r"collaborators/([^/]+)/permission", joined)
            if m:
                said = access[m[1]]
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
                if not may:
                    self.assertEqual(self.notes, [])

    def test_an_unread_answer_is_said_on_the_card_and_the_card_stays(self):
        log = self.sweep([hold(), says("unreadable", "CONTRIBUTOR")])
        (card, note), _ = self.linear.cmd_comment.call_args
        self.assertEqual(card, "DRE-2409")
        self.assertIn("has not been read", note)
        self.assertIn("PR #7", note)
        self.assertIn("could not be read", log)
        self.linear.cmd_advance.assert_not_called()
        self.linear.remove_label.assert_not_called()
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

    def test_a_card_that_cannot_be_told_does_not_stop_the_sweep(self):
        with mock.patch.object(reconcile, "_write_failures", []) as failures:
            self.sweep([hold(), says("unreadable", "CONTRIBUTOR")], down=True)
        self.assertEqual(self.dispatched, [])
        self.assertEqual(len(failures), 1)


class LookupTest(unittest.TestCase):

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
                self.assertEqual(asked, [("api", "repos/o/r/collaborators/helper/permission")])

    def test_a_failed_read_and_an_odd_name_are_not_read(self):
        def fails(*_a):
            raise OSError("no")
        self.assertIsNone(comment_access.reader("o/r", fails)("helper"))
        never = mock.Mock()
        for name in ("a/b", "", None, "x?y", "-R"):
            self.assertIsNone(comment_access.reader("o/r", never)(name))
        never.assert_not_called()

    def run_cli(self, thread, stub, *more, code=0):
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
                env={**os.environ, "PATH": td + os.pathsep + os.environ["PATH"]})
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

    def test_a_fix_run_stops_on_a_waiting_answer_it_could_not_read(self):
        stop = ("--stop-if-unread", WORKER)
        waiting = [[hold(), says("owner-as-less", "CONTRIBUTOR")]]
        raw, _ = self.run_cli(waiting, "exit 1\n", *stop, code=3)
        self.assertEqual(json.loads(raw)[0][1]["body"], ANSWER, "the answer is kept")
        self.run_cli(waiting, "echo '{\"permission\": \"admin\"}'\n", *stop)
        self.run_cli(waiting, "echo '{\"permission\": \"read\"}'\n", *stop)
        # Outside the window it answers nothing, so it stops nothing.
        self.run_cli([[says("owner-as-less", "NONE")]], "exit 1\n", *stop)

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
        for text, thread, reader in (
                (job, '--thread "$TMPD/decision-thread.json"', "--decision-trigger"),
                (job, "--thread /tmp/fix-thread-comments.json", "--out .bureau-pipeline/fix-thread.md"),
                (shell, '--thread "$TMPD/thread.json"', ".bureau-pipeline/scripts/fix_convergence.py halt")):
            with self.subTest(thread=thread):
                self.assertEqual(text.count(thread), 1)
                self.assertLess(text.index(thread), text.index(reader))
                # The comment's own start skips; a run already going stops.
                call = text[text.index(thread):].split("\n\n")[0][:260]
                self.assertEqual("--stop-if-unread" in call, "decision-thread" not in thread)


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
