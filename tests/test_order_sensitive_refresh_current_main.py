"""The merge gate's current-main rule (DRE-10710).

Two pull requests that each passed alone broke DeltaSolv's `main` twice in two
days: the merge gate merges a head that is behind `main` as it stands
(DRE-2416), so the pair never ran together before both had landed. The
current-main rule is the decision half of the remedy. With it engaged, a head
the gate is about to merge must be current with `main`: any head that is
behind is refreshed, whatever either side changed, and a current head
proceeds.

The rule engages only when the CALLER asks — `decide(…, current_main=True)`,
`--current-main on` on the CLI — never on the declaration's
`"require_current_main": true` alone. A consumer repo rides the pipeline's
`stable` channel, which can carry this rule for many merges before it carries
the wiring that passes the flag, and the gate it runs in that window must
decide exactly as today whatever the declaration says. `OlderGateViewTest`
proves that half: it replays every case in `test_order_sensitive_refresh.py`
under five declarations and compares the output line for line.

Every rule's test is written so removing that rule turns it red.
"""

import contextlib
import functools
import inspect
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import order_sensitive_refresh as osr  # noqa: E402
import test_order_sensitive_refresh as today  # noqa: E402

MODULE = ROOT / "scripts" / "order_sensitive_refresh.py"

BASE_SHA = "b" * 40    # the merge base
TIP_SHA = "c" * 40     # the tip of main now
OLD_TIP = "d" * 40     # a tip of main the gate tested against earlier
VERSIONS = "console/backend/alembic/versions/"

# Files no other rule refreshes for: no order-sensitive prefix, no test file.
OURS = {"filename": "console/web/src/app.tsx", "status": "modified"}
THEIRS = {"filename": "docs/roadmap.md", "status": "modified"}

ON = {"require_current_main": True}


def compare(behind_by=1, tip=TIP_SHA, files=None, **extra):
    """GET compare/{base}...{head_sha}. `behind_by=None` omits the key, and
    `tip=None` omits `base_commit`."""
    payload = {"status": "diverged", "ahead_by": 1,
               "merge_base_commit": {"sha": BASE_SHA},
               "files": files if files is not None else [OURS], **extra}
    if tip is not None:
        payload["base_commit"] = {"sha": tip}
    if behind_by is not None:
        payload["behind_by"] = behind_by
    return payload


def decide(**overrides):
    """The flag ON, a head behind `main` by one, unrelated files on both
    sides, no receipts."""
    kwargs = {"compare": compare(),
              "base_advance": {"files": [THEIRS]},
              "declaration": dict(ON),
              "receipts": None,
              "current_main": True}
    kwargs.update(overrides)
    return osr.decide(**kwargs)


class _Cli:
    """A temp directory and a runner for the CLI."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def _file(self, name, payload=None, raw=None):
        path = self.tmp / name
        path.write_text(raw if raw is not None else json.dumps(payload))
        return str(path)

    def _main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = osr.main(argv)
        return code, out.getvalue().splitlines(), err.getvalue()

    def _decide(self, *, compare_payload=None, compare_raw=None, decl=ON,
                decl_file=None, receipts=None, flag=("--current-main", "on")):
        argv = ["decide",
                "--compare-file", self._file(
                    "compare.json",
                    compare_payload if compare_payload is not None
                    else compare(), compare_raw),
                "--base-advance-file", self._file("advance.json",
                                                  {"files": [THEIRS]}),
                "--declaration-file", decl_file or self._file("decl.json",
                                                              decl),
                *flag]
        if receipts is not None:
            argv += ["--receipts-file", self._file("receipts.json", receipts)]
        return self._main(argv)


# --------------------------------------------------------------------------- #
# The contract shared with the wiring and the sweep                            #
# --------------------------------------------------------------------------- #


class ContractTest(unittest.TestCase):
    def test_the_key_is_the_agreed_word(self):
        self.assertEqual("require_current_main", osr.CURRENT_MAIN_KEY)

    def test_the_rule_name_is_the_agreed_word(self):
        self.assertEqual("current-main", osr.RULE_CURRENT_MAIN)

    def test_the_receipt_marker_is_the_agreed_wording(self):
        self.assertEqual(f"Merge gate: testing against main {TIP_SHA}",
                         osr.current_main_receipt_marker(TIP_SHA))

    def test_current_main_is_a_keyword_defaulting_to_off(self):
        param = inspect.signature(osr.decide).parameters["current_main"]
        self.assertEqual(inspect.Parameter.KEYWORD_ONLY, param.kind)
        self.assertIs(False, param.default)

    def test_the_module_docstring_states_the_rule_and_its_flag(self):
        doc = " ".join((osr.__doc__ or "").split())
        self.assertIn("DRE-10710", doc)
        self.assertIn("`--current-main on`", doc)
        self.assertIn('"require_current_main": true', doc)
        self.assertIn("supersedes rules 5 and 6", doc)
        self.assertIn("only the flag engages it", doc)
        self.assertLess(doc.index(" 6. "), doc.index(" 7. "))
        self.assertLess(doc.index(" 7. "), doc.index("Known limit"))


# --------------------------------------------------------------------------- #
# The rule, with the flag on                                                   #
# --------------------------------------------------------------------------- #


class RefreshTest(unittest.TestCase):
    def test_a_behind_head_with_unrelated_files_refreshes(self):
        for behind_by in (1, 2, 40):
            with self.subTest(behind_by=behind_by):
                got = decide(compare=compare(behind_by))
                self.assertEqual(osr.REFRESH, got.decision)
                self.assertEqual(osr.RULE_CURRENT_MAIN, got.rule)
                self.assertEqual("", got.prefix)
                self.assertIn(str(behind_by), got.reason)
                self.assertIn(TIP_SHA[:8], got.reason)

    def test_the_rule_supersedes_the_order_sensitive_rule(self):
        # Both sides added under a declared prefix: rule 5 would refresh, and
        # with the flag on this rule refreshes in its place.
        mig = {"filename": VERSIONS + "0062_a.py", "status": "added"}
        got = decide(compare=compare(files=[mig]),
                     base_advance={"files": [dict(mig, filename=VERSIONS
                                                  + "0062_b.py")]},
                     declaration={**ON, "order_sensitive_paths": [VERSIONS]})
        self.assertEqual(osr.REFRESH, got.decision)
        self.assertEqual(osr.RULE_CURRENT_MAIN, got.rule)
        self.assertEqual("", got.prefix)

    def test_the_rule_reads_neither_the_base_advance_nor_since_run(self):
        got = decide(base_advance=today.Untouchable(),
                     since_run=today.Untouchable())
        self.assertEqual(osr.REFRESH, got.decision)

    def test_decide_never_reads_the_key_itself(self):
        # The caller engaged the rule: the key's value is the caller's to
        # read, with `current_main_on`, before it passes the flag.
        for decl in ({}, {"require_current_main": False},
                     {"require_current_main": "yes"},
                     {"require_current_main": None},
                     {"order_sensitive_paths": []}):
            with self.subTest(decl=decl):
                got = decide(declaration=decl)
                self.assertEqual(osr.REFRESH, got.decision)
                self.assertEqual(osr.RULE_CURRENT_MAIN, got.rule)

    def test_the_flag_off_keyword_decides_as_today(self):
        got = decide(current_main=False,
                     declaration={**ON, "order_sensitive_paths": []})
        self.assertEqual(osr.PROCEED, got.decision)
        self.assertEqual("", got.rule)


class ReceiptTest(unittest.TestCase):
    """Never a second write for one tip."""

    def test_a_receipt_for_the_current_tip_waits(self):
        got = decide(receipts=[
            f"🔄 {osr.current_main_receipt_marker(TIP_SHA)}\n\nwhy"])
        self.assertEqual(osr.WAIT, got.decision)
        self.assertEqual("", got.rule)
        self.assertIn(f"already testing against main {TIP_SHA[:8]}",
                      got.reason)

    def test_a_receipt_as_a_comment_object_is_read(self):
        got = decide(receipts=[
            {"body": osr.current_main_receipt_marker(TIP_SHA)}])
        self.assertEqual(osr.WAIT, got.decision)

    def test_a_receipt_for_an_older_tip_refreshes(self):
        got = decide(receipts=[osr.current_main_receipt_marker(OLD_TIP)])
        self.assertEqual(osr.REFRESH, got.decision)
        self.assertEqual(osr.RULE_CURRENT_MAIN, got.rule)

    def test_the_other_rules_receipts_do_not_hold_this_one(self):
        got = decide(receipts=[osr.new_tests_receipt_marker(TIP_SHA)])
        self.assertEqual(osr.REFRESH, got.decision)

    def test_a_receipt_that_landed_proceeds(self):
        got = decide(compare=compare(0),
                     receipts=[osr.current_main_receipt_marker(TIP_SHA)])
        self.assertEqual(osr.PROCEED, got.decision)

    def test_unreadable_receipts_wait(self):
        for receipts in (osr.UNREADABLE, {"body": "x"}, [7], "a string"):
            with self.subTest(receipts=receipts):
                got = decide(receipts=receipts)
                self.assertEqual(osr.WAIT, got.decision)
                self.assertIn("receipts", got.reason)


class CurrentTest(unittest.TestCase):
    def test_behind_by_zero_proceeds_as_current_with_main(self):
        got = decide(compare=compare(0))
        self.assertEqual(osr.PROCEED, got.decision)
        self.assertIn("current with main", got.reason)
        self.assertEqual("", got.rule)

    def test_current_proceeds_without_reading_anything_else(self):
        got = decide(compare=compare(0, tip=None),
                     base_advance=today.Untouchable(),
                     since_run=today.Untouchable(),
                     receipts=osr.UNREADABLE)
        self.assertEqual(osr.PROCEED, got.decision)


class MissingBehindByTest(unittest.TestCase):
    """The gate writes `{}` when its compare read fails. Under this rule that
    is a head nobody knows is current, never one that may merge."""

    SHAPES = {
        "an empty object": {},
        "null": compare(behind_by=None) | {"behind_by": None},
        "a string": compare("1"),
        "true": compare(True),
        "false": compare(False),
        "negative": compare(-1),
        "a float": compare(1.0),
        "no key, a base_commit": compare(behind_by=None),
    }

    def test_each_shape_waits_naming_the_missing_behind_by(self):
        for label, payload in self.SHAPES.items():
            with self.subTest(label):
                got = decide(compare=payload)
                self.assertEqual(osr.WAIT, got.decision)
                self.assertIn("compare record carries no `behind_by`",
                              got.reason)

    def test_a_compare_that_is_not_an_object_waits(self):
        for payload in (None, [], "x", osr.UNREADABLE):
            with self.subTest(payload=payload):
                self.assertEqual(osr.WAIT, decide(compare=payload).decision)

    def test_without_the_flag_the_empty_object_still_proceeds(self):
        got = osr.decide(compare={}, base_advance=today.Untouchable(),
                         declaration={**ON, "order_sensitive_paths": []})
        self.assertEqual(osr.PROCEED, got.decision)


class NoTipTest(unittest.TestCase):
    def test_a_behind_head_with_no_base_commit_waits(self):
        for tip in (None, "", 7):
            with self.subTest(tip=tip):
                payload = compare(tip=None)
                if tip is not None:
                    payload["base_commit"] = {"sha": tip}
                got = decide(compare=payload)
                self.assertEqual(osr.WAIT, got.decision)
                self.assertIn("base_commit", got.reason)

    def test_no_tip_never_matches_an_empty_receipt(self):
        got = decide(compare=compare(tip=None),
                     receipts=[osr.current_main_receipt_marker("")])
        self.assertEqual(osr.WAIT, got.decision)


class DeclarationTest(unittest.TestCase):
    """Fail closed: the caller said the repo is switched on."""

    def test_the_key_alone_is_a_valid_declaration(self):
        got = decide(declaration={"require_current_main": True})
        self.assertEqual(osr.REFRESH, got.decision)

    def test_no_declaration_waits_naming_the_file(self):
        got = decide(declaration=osr.NO_DECLARATION,
                     declaration_path="/tmp/co/merge-recheck.json")
        self.assertEqual(osr.WAIT, got.decision)
        self.assertIn("/tmp/co/merge-recheck.json", got.reason)

    def test_a_declaration_that_does_not_parse_waits_naming_it(self):
        for decl in (osr.UNREADABLE, None, [ON], "x"):
            with self.subTest(decl=decl):
                got = decide(declaration=decl)
                self.assertEqual(osr.WAIT, got.decision)
                self.assertIn(osr.DECLARATION_PATH, got.reason)

    def test_malformed_paths_wait_naming_the_file(self):
        for paths in (VERSIONS, [7], ["no-slash"], [""], None, ["a\nb/"]):
            with self.subTest(paths=paths):
                got = decide(declaration={**ON,
                                          "order_sensitive_paths": paths})
                self.assertEqual(osr.WAIT, got.decision)
                self.assertIn(osr.DECLARATION_PATH, got.reason)

    def test_a_declaration_problem_waits_even_when_current(self):
        got = decide(declaration=osr.NO_DECLARATION, compare=compare(0))
        self.assertEqual(osr.WAIT, got.decision)


class ReasonAndPurityTest(unittest.TestCase):
    def test_every_reason_is_one_line(self):
        for got in (decide(), decide(compare=compare(0)), decide(compare={}),
                    decide(compare=compare(tip=None)),
                    decide(receipts=osr.UNREADABLE),
                    decide(receipts=[osr.current_main_receipt_marker(TIP_SHA)]),
                    decide(declaration=osr.NO_DECLARATION,
                           declaration_path="x\ndecision=proceed")):
            with self.subTest(got.decision):
                self.assertNotIn("\n", got.reason)
                self.assertNotIn("\r", got.reason)
                self.assertTrue(got.reason)

    def test_decide_with_the_flag_on_does_no_io(self):
        import builtins
        forbidden = mock.Mock(side_effect=AssertionError("decide() did I/O"))
        with mock.patch.object(builtins, "open", forbidden), \
                mock.patch.object(osr, "_load", forbidden):
            self.assertEqual(osr.REFRESH, decide().decision)
            decide(compare={})
            decide(declaration=osr.NO_DECLARATION)
        forbidden.assert_not_called()


# --------------------------------------------------------------------------- #
# The CLI                                                                      #
# --------------------------------------------------------------------------- #


class DecideCliTest(_Cli, unittest.TestCase):
    def test_a_refresh_prints_four_lines_prefix_empty(self):
        code, lines, _ = self._decide()
        self.assertEqual(0, code)
        self.assertEqual(4, len(lines), lines)
        self.assertEqual("decision=refresh", lines[0])
        self.assertTrue(lines[1].startswith("reason="))
        self.assertEqual("prefix=", lines[2])
        self.assertEqual("rule=current-main", lines[3])

    def test_a_receipt_for_the_current_tip_waits_and_an_older_refreshes(self):
        code, lines, _ = self._decide(
            receipts=[osr.current_main_receipt_marker(TIP_SHA)])
        self.assertEqual((0, "decision=wait"), (code, lines[0]))
        self.assertEqual(2, len(lines), lines)
        code, lines, _ = self._decide(
            receipts=[osr.current_main_receipt_marker(OLD_TIP)])
        self.assertEqual((0, "decision=refresh"), (code, lines[0]))
        self.assertEqual("rule=current-main", lines[3])

    def test_a_current_head_proceeds(self):
        code, lines, _ = self._decide(compare_payload=compare(0))
        self.assertEqual(0, code)
        self.assertEqual(["decision=proceed"], lines[:1])
        self.assertEqual(2, len(lines), lines)

    def test_each_missing_behind_by_waits_naming_it(self):
        for label, payload in MissingBehindByTest.SHAPES.items():
            with self.subTest(label):
                code, lines, _ = self._decide(compare_payload=payload)
                self.assertEqual(0, code)
                self.assertEqual("decision=wait", lines[0])
                self.assertIn("behind_by", lines[1])
                self.assertEqual(2, len(lines), lines)

    def test_the_empty_compare_file_without_the_flag_prints_todays_lines(self):
        decl = {"order_sensitive_paths": [], "require_current_main": True}
        for flag in ((), ("--current-main", "off")):
            with self.subTest(flag=flag):
                code, lines, _ = self._decide(compare_payload={}, decl=decl,
                                              flag=flag)
                self.assertEqual(0, code)
                self.assertEqual(
                    ["decision=proceed",
                     "reason=not behind `main` — nothing a refresh could "
                     "change"], lines)

    def test_unreadable_receipts_or_no_base_commit_wait(self):
        code, lines, _ = self._decide(receipts={"not": "a list"})
        self.assertEqual((0, "decision=wait"), (code, lines[0]))
        code, lines, _ = self._decide(compare_payload=compare(tip=None))
        self.assertEqual((0, "decision=wait"), (code, lines[0]))

    def test_an_absent_declaration_file_waits_naming_it(self):
        absent = str(self.tmp / "merge-recheck.json")
        code, lines, _ = self._decide(decl_file=absent)
        self.assertEqual(0, code)
        self.assertEqual("decision=wait", lines[0])
        self.assertIn(absent, lines[1])

    def test_the_key_alone_is_a_valid_declaration_file(self):
        code, lines, _ = self._decide(decl={"require_current_main": True})
        self.assertEqual("decision=refresh", lines[0])

    def test_a_behind_head_with_the_key_true_and_no_flag_proceeds(self):
        # The older gate's view: the declaration alone engages nothing.
        decl = {"order_sensitive_paths": [], "require_current_main": True}
        for flag in ((), ("--current-main", "off")):
            with self.subTest(flag=flag):
                code, lines, _ = self._decide(decl=decl, flag=flag)
                self.assertEqual(0, code)
                self.assertEqual("decision=proceed", lines[0])
                self.assertEqual(2, len(lines), lines)

    def test_the_unreadable_compare_file_still_exits_two(self):
        code, lines, err = self._decide(compare_raw="{not json")
        self.assertEqual(2, code)
        self.assertEqual([], lines)
        self.assertIn("compare", err.lower())

    def test_the_flag_takes_only_on_or_off(self):
        with self.assertRaises(SystemExit) as caught, \
                contextlib.redirect_stderr(io.StringIO()):
            self._decide(flag=("--current-main", "yes"))
        self.assertEqual(2, caught.exception.code)


class CurrentMainReaderTest(unittest.TestCase):
    def test_the_reader_answers_true_false_or_none(self):
        cases = [
            ({"require_current_main": True}, True),
            ({"require_current_main": False}, False),
            ({}, False),
            ({"order_sensitive_paths": []}, False),
            (osr.NO_DECLARATION, False),
            ({"require_current_main": "yes"}, None),
            ({"require_current_main": "true"}, None),
            ({"require_current_main": 1}, None),
            ({"require_current_main": 0}, None),
            ({"require_current_main": None}, None),
            ({"require_current_main": []}, None),
            (osr.UNREADABLE, None),
        ]
        for decl, want in cases:
            with self.subTest(decl=decl):
                self.assertIs(want, osr.current_main_on(decl))


class CurrentMainCliTest(_Cli, unittest.TestCase):
    def _read(self, path):
        return self._main(["current-main", "--declaration-file", path])

    def test_each_declaration_prints_its_one_line_at_exit_zero(self):
        cases = {
            "true": ({"require_current_main": True}, None, "on"),
            "false": ({"require_current_main": False}, None, "off"),
            "key absent": ({"order_sensitive_paths": []}, None, "off"),
            "not json": (None, "{not json", "unreadable"),
            "yes": ({"require_current_main": "yes"}, None, "unreadable"),
            "one": ({"require_current_main": 1}, None, "unreadable"),
            "null": ({"require_current_main": None}, None, "unreadable"),
        }
        for label, (payload, raw, want) in cases.items():
            with self.subTest(label):
                code, lines, _ = self._read(self._file("d.json", payload, raw))
                self.assertEqual(0, code)
                self.assertEqual([f"current_main={want}"], lines)

    def test_a_missing_file_is_off(self):
        code, lines, _ = self._read(str(self.tmp / "absent.json"))
        self.assertEqual(0, code)
        self.assertEqual(["current_main=off"], lines)


# --------------------------------------------------------------------------- #
# The older gate's view — every case already written, under five declarations  #
# --------------------------------------------------------------------------- #

_ABSENT = object()
VARIANTS = {"absent": _ABSENT, "true": True, "false": False, "yes": "yes",
            "null": None}
_REAL_DECIDE = osr.decide
_REAL_MAIN = osr.main


def _with_key(declaration, value):
    """`declaration` with the key added (or removed), when it is an object.
    Any other declaration — absent, unreadable, a list — is left as it is."""
    if not isinstance(declaration, dict):
        return declaration
    out = dict(declaration)
    out.pop(osr.CURRENT_MAIN_KEY, None)
    if value is not _ABSENT:
        out[osr.CURRENT_MAIN_KEY] = value
    return out


def _decision_lines(got):
    return [f"decision={got.decision}", f"reason={got.reason}",
            f"prefix={got.prefix}", f"rule={got.rule}"]


def _cli(argv):
    """`(exit code, stdout lines, stderr, raised SystemExit)`."""
    out, err = io.StringIO(), io.StringIO()
    raised = False
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = _REAL_MAIN(list(argv))
        except SystemExit as exc:
            code, raised = exc.code, True
    return code, out.getvalue().splitlines(), err.getvalue(), raised


class _Replay:
    """Runs one existing case with `decide` and `main` wrapped. Each call the
    case makes is answered by the real function, as before, and then made
    again with the key set to one variant in the declaration — without the
    flag, and with it off — and any line that differs is recorded."""

    def __init__(self, value):
        self.value = value
        self.mismatches = []
        self.calls = 0
        self.replaying = False

    def decide(self, **kwargs):
        if self.replaying:
            return _REAL_DECIDE(**kwargs)
        before = _REAL_DECIDE(**kwargs)
        self.calls += 1
        self.replaying = True
        try:
            varied = dict(kwargs, declaration=_with_key(
                kwargs.get("declaration"), self.value))
            for extra in ({}, {"current_main": False}):
                try:
                    after = _decision_lines(
                        _REAL_DECIDE(**dict(varied, **extra)))
                except Exception as exc:  # noqa: BLE001 — recorded, not lost
                    after = [f"raised {exc!r}"]
                if after != _decision_lines(before):
                    self.mismatches.append(
                        ("decide", varied.get("declaration"), extra,
                         _decision_lines(before), after))
        finally:
            self.replaying = False
        return before

    def main(self, argv=None):
        if self.replaying:
            return _REAL_MAIN(argv)
        self.calls += 1
        before = _cli(argv)
        sys.stdout.write("".join(f"{line}\n" for line in before[1]))
        sys.stderr.write(before[2])
        self.replaying = True
        try:
            self._replay_main(list(argv), before)
        finally:
            self.replaying = False
        if before[3]:
            raise SystemExit(before[0])
        return before[0]

    def _replay_main(self, argv, before):
        decl_path = None
        if "--declaration-file" in argv:
            decl_path = Path(argv[argv.index("--declaration-file") + 1])
        try:
            raw = decl_path.read_text(encoding="utf-8") if decl_path else None
            parsed = json.loads(raw) if raw is not None else None
        except (OSError, ValueError):
            raw, parsed = None, None
        try:
            if isinstance(parsed, dict):
                decl_path.write_text(json.dumps(_with_key(parsed, self.value)),
                                     encoding="utf-8")
            for extra in ([], ["--current-main", "off"]):
                after = _cli(argv + extra)
                if after[:2] != before[:2]:
                    self.mismatches.append(("main", parsed, extra,
                                            before[:2], after[:2]))
        finally:
            if isinstance(parsed, dict):
                decl_path.write_text(raw, encoding="utf-8")


def _todays_cases():
    loader = unittest.TestLoader()
    ids = []
    for test in loader.loadTestsFromModule(today):
        for case in test:
            ids.append(case.id().split(".", 1)[1])
    return sorted(ids)


TODAYS_CASES = _todays_cases()


def _run_case(case_id, value):
    replay = _Replay(value)
    suite = unittest.TestLoader().loadTestsFromName(case_id, today)
    result = unittest.TestResult()

    # Plain functions carrying the real signatures: a case that inspects
    # `decide` (`since_run` is keyword-only) must see what it sees today.
    @functools.wraps(_REAL_DECIDE)
    def decide(**kwargs):
        return replay.decide(**kwargs)

    @functools.wraps(_REAL_MAIN)
    def main(argv=None):
        return replay.main(argv)

    with mock.patch.object(osr, "decide", decide), \
            mock.patch.object(osr, "main", main):
        suite.run(result)
    return replay, result


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("case_id", TODAYS_CASES)
def test_the_older_gate_prints_todays_lines(case_id, variant):
    """Without the flag, and with it off, the case passes as it does today
    and every call it makes prints the same lines with the key set."""
    replay, result = _run_case(case_id, VARIANTS[variant])
    problems = [text for _case, text in result.failures + result.errors]
    assert problems == [], problems
    assert replay.mismatches == [], replay.mismatches


class OlderGateViewTest(unittest.TestCase):
    def test_the_replay_reaches_todays_cases(self):
        # The harness is not vacuous: it found the module's cases, and they
        # made calls through both wrapped entry points.
        self.assertGreater(len(TODAYS_CASES), 100)
        decides = mains = 0
        for case_id in TODAYS_CASES:
            replay, result = _run_case(case_id, True)
            self.assertTrue(result.wasSuccessful(), case_id)
            if "Cli" in case_id:
                mains += replay.calls
            else:
                decides += replay.calls
        self.assertGreater(decides, 150)
        self.assertGreater(mains, 20)

    def test_the_replay_catches_a_decision_that_reads_the_key(self):
        # A `decide` that let the key engage the rule would differ: prove the
        # comparison sees it, so a green replay means something.
        real = _REAL_DECIDE

        def reads_the_key(**kwargs):
            decl = kwargs.get("declaration")
            if isinstance(decl, dict) and decl.get(
                    osr.CURRENT_MAIN_KEY) is True:
                kwargs = dict(kwargs, current_main=True)
            return real(**kwargs)

        with mock.patch(f"{__name__}._REAL_DECIDE", reads_the_key):
            replay, result = _run_case(
                "CliTest.test_proceed_prints_two_lines", True)
        self.assertTrue(result.wasSuccessful())
        self.assertTrue(replay.mismatches)
