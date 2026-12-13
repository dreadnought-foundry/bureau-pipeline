"""A one-off critic call the model refuses is read again after a backoff, and
never sent to the operator for it (DRE-10531).

On 2026-12-13 ten DeltaSolv one-off critics were turned away in one burst,
each with the same result record — run 49137447078's, kept verbatim in
`tests/fixtures/refused-critic-49137447078.json`: `is_error: true`, one turn,
`total_cost_usd: 0`, an empty `modelUsage`, and no `result`, `errors` or
`api_error_status` at all. Every card was told "the critic produced no
result", and each was one more refusal away from parking in Triage for the
operator under a reason that blamed the card.

The rule under test:

  * `execution_result.refusal_reading` names a refused call by six conditions
    that have to be present, and every existing reader of a death that waiting
    does not clear (a Claude limit, a capped or revoked account, a sign-in, a
    rotation) is asked first and wins;
  * `plan_critic.py decide --stage one-off` records such a round
    `result=MODEL_REFUSED`, answers `retry-later` with a growing backoff, and
    never parks it — while the precheck still decides first, and every death
    that is not a refusal keeps today's `NO_RESULT` handling;
  * eight refusals in a row raise one console alert, and the first call that
    is not refused resolves it.

Run: cd bureau-pipeline && python3 -m pytest tests/test_plan_critic_one_off_refused.py -v
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

ROOT = os.path.join(os.path.dirname(__file__), "..")
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
WF = os.path.join(ROOT, ".github", "workflows", "plan.yml")
STANDARD = os.path.join(ROOT, "standards", "plan-critic.md")
CONTRACT = os.path.join(ROOT, "config", "lane-contract.json")
PROOF_REACH = os.path.join(ROOT, "config", "proof-reach.json")

sys.path.insert(0, SCRIPTS)

import execution_result  # noqa: E402
import plan_critic as pc  # noqa: E402

CARD = "DRE-10531"
REFUSED = os.path.join(FIXTURES, "refused-critic-49137447078.json")
CONTROL = os.path.join(FIXTURES, "refused-critic-control.json")
LIMIT = os.path.join(FIXTURES, "refused-critic-limit.json")
SIGN_IN = os.path.join(FIXTURES, "refused-critic-signin-wording.json")
BAD_REQUEST = os.path.join(FIXTURES, "refused-critic-bad-request.json")

#: Run 49137447078's whole result block, as the epic quotes it.
THE_BLOCK = {
    "type": "result", "subtype": "success", "is_error": True,
    "duration_ms": 2136, "num_turns": 1, "total_cost_usd": 0,
    "permission_denials_count": 0, "modelUsage": {},
}

#: A card body with no acceptance criteria — the shape
#: `tests/test_plan_critic_one_off_precheck.py` sends to the planner.
NO_CRITERIA = (
    "The plan run for DRE-4100 failed at the critic step.\n\n"
    "Run: https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/1\n"
)


def _record(path: str) -> dict:
    return execution_result.load_execution(path)


def _block(**changes) -> dict:
    block = copy.deepcopy(THE_BLOCK)
    for key, value in changes.items():
        if value is _DROP:
            block.pop(key, None)
        else:
            block[key] = value
    return block


_DROP = object()


def _round(result: str, n: int = 1, run: int | None = None) -> str:
    return pc.marker(pc.STAGE_ONE_OFF, n, result, run_id=run)


def _refusals(k: int, start: int = 1) -> list[str]:
    return [_round(pc.MODEL_REFUSED, start + i, 1000 + start + i) for i in range(k)]


# --- The fixtures -------------------------------------------------------------

class TheFixtures(unittest.TestCase):

    def test_the_refused_block_is_exactly_the_eight_keys_quoted(self):
        data = json.load(open(REFUSED, encoding="utf-8"))
        self.assertIsInstance(data, list)
        self.assertEqual(1, len(data))
        self.assertEqual(THE_BLOCK, data[0])

    def test_the_control_is_a_call_that_ran(self):
        rec = _record(CONTROL)
        self.assertEqual(0.0548, rec["total_cost_usd"])
        self.assertTrue(rec["modelUsage"])
        self.assertEqual({k: v for k, v in THE_BLOCK.items()
                          if k not in ("total_cost_usd", "modelUsage")},
                         {k: v for k, v in rec.items()
                          if k not in ("total_cost_usd", "modelUsage")})

    def test_each_wall_is_the_block_with_its_own_words_added(self):
        for path, extra in ((LIMIT, {"result"}), (SIGN_IN, {"result"}),
                            (BAD_REQUEST, {"result", "api_error_status"})):
            rec = _record(path)
            self.assertEqual(set(THE_BLOCK) | extra, set(rec), path)
            for key, value in THE_BLOCK.items():
                self.assertEqual(value, rec[key], (path, key))
        self.assertEqual(400, _record(BAD_REQUEST)["api_error_status"])
        self.assertNotIn("api_error_status", _record(SIGN_IN))


# --- The rule -----------------------------------------------------------------

class TheRule(unittest.TestCase):

    def test_run_49137447078_is_a_refused_call(self):
        self.assertIsNone(execution_result.refusal_reading(_record(REFUSED)))
        self.assertTrue(execution_result.refused_call(_record(REFUSED)))

    def test_a_busy_status_is_still_a_refusal(self):
        for status in (429, 529, "429", "529", 500, 502, 503, 504):
            block = _block(api_error_status=status)
            self.assertTrue(execution_result.refused_call(block), status)

    def test_what_is_not_a_refusal(self):
        for name, record in (
                ("control", _record(CONTROL)),
                ("limit", _record(LIMIT)),
                ("sign-in wording", _record(SIGN_IN)),
                ("bad request", _record(BAD_REQUEST)),
                ("401", _block(api_error_status=401)),
                ("404 and no text", _block(api_error_status=404)),
                ("no modelUsage", _block(modelUsage=_DROP)),
                ("result text", _block(result="I read the card.")),
                ("errors", _block(errors=["something went wrong"])),
                ("no record", None),
                ("not an error", _block(is_error=False)),
                ("a cost", _block(total_cost_usd=0.01)),
                ("no cost", _block(total_cost_usd=_DROP)),
                ("usage present", _block(modelUsage={"m": {"inputTokens": 1}}))):
            self.assertFalse(execution_result.refused_call(record), name)
            self.assertIsNotNone(execution_result.refusal_reading(record), name)

    def test_the_readings_name_the_condition_that_failed(self):
        reading = execution_result.refusal_reading
        self.assertEqual("vendor_wait.kind=sign-in", reading(_record(SIGN_IN)))
        self.assertEqual("api_error_status=400 is not a busy status",
                         reading(_record(BAD_REQUEST)))
        self.assertEqual("a Claude limit (dead_run.limit_kind)",
                         reading(_record(LIMIT)))
        self.assertEqual("is_error is not true", reading(_block(is_error=False)))
        self.assertEqual("is_error is not true", reading(None))
        self.assertEqual("total_cost_usd is not 0", reading(_record(CONTROL)))
        self.assertEqual("modelUsage is not an empty object",
                         reading(_block(modelUsage=_DROP)))
        self.assertEqual("api_error_status=404 is not a busy status",
                         reading(_block(api_error_status=404)))
        self.assertEqual("the record carries result text",
                         reading(_block(result="words")))
        self.assertEqual("the record carries errors",
                         reading(_block(errors=["words"])))

    def test_a_blank_result_and_empty_errors_carry_no_text(self):
        self.assertTrue(execution_result.refused_call(_block(result="  \n", errors=[])))

    def test_the_conditions_are_checked_in_order(self):
        # (a) before (b) before (c): a record failing all three names (a).
        self.assertEqual("is_error is not true", execution_result.refusal_reading(
            _block(is_error=False, total_cost_usd=1, modelUsage=_DROP)))
        self.assertEqual("total_cost_usd is not 0", execution_result.refusal_reading(
            _block(total_cost_usd=1, modelUsage=_DROP)))
        # (d) before (e): a revoked credential answers as death_cause reads it.
        revoked = _block(api_error_status=401,
                         result="API Error: 401 OAuth token revoked: invalid_grant")
        self.assertEqual("death_cause.cause=revoked",
                         execution_result.refusal_reading(revoked))
        # (e) before (f): a 400 with words names its status.
        self.assertEqual("api_error_status=400 is not a busy status",
                         execution_result.refusal_reading(_record(BAD_REQUEST)))

    def test_the_busy_statuses_are_read_from_the_modules_that_own_them(self):
        import death_cause
        import vendor_wait

        with mock.patch.object(death_cause, "THROTTLED_STATUSES", ()):
            self.assertFalse(execution_result.refused_call(_block(api_error_status=429)))
        with mock.patch.object(vendor_wait, "TRANSIENT_STATUSES", ()):
            self.assertFalse(execution_result.refused_call(_block(api_error_status=529)))

    def test_an_empty_usage_is_read_through_the_one_model_seam(self):
        """Which model a run billed is `planning_classify.answered_model`'s
        reading (DRE-3083); condition (c) asks it rather than re-deriving it."""
        import planning_classify

        with mock.patch.object(planning_classify, "answered_model",
                               return_value="claude-opus-5-5"):
            self.assertEqual("modelUsage is not an empty object",
                             execution_result.refusal_reading(_record(REFUSED)))

    def test_the_three_readers_are_imported_inside_the_function(self):
        source = open(os.path.join(SCRIPTS, "execution_result.py"), encoding="utf-8").read()
        top = source.split("def ", 1)[0]
        for module in ("dead_run", "death_cause", "vendor_wait"):
            self.assertNotIn(f"import {module}", top, module)


# --- The decision -------------------------------------------------------------

def _outputs(path: str) -> dict:
    out = {}
    if not os.path.exists(path):
        return out
    for line in open(path, encoding="utf-8"):
        if "=" in line and not line.startswith(" "):
            key, value = line.rstrip("\n").split("=", 1)
            out.setdefault(key, value)
    return out


class _Decide:

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.n = 0

    def decide(self, *, thread=(), execution=REFUSED, run_id="1",
               result_text="", card_file=None, labels=None) -> dict:
        self.n += 1
        p = lambda name: os.path.join(self.tmp, f"{self.n}-{name}")  # noqa: E731
        with open(p("result"), "w", encoding="utf-8") as f:
            f.write(result_text)
        argv = ["decide", "--stage", pc.STAGE_ONE_OFF, "--epic", CARD,
                "--result-file", p("result"), "--github-output", p("out"),
                "--note-file", p("note"), "--record-file", p("record"),
                "--escalation-file", p("escalation")]
        if execution is not None:
            argv += ["--execution-file", execution]
        if run_id is not _NO_FLAG:
            argv += ["--run-id", run_id] if run_id is not None else []
        if card_file is not None:
            with open(p("body"), "w", encoding="utf-8") as f:
                f.write(card_file)
            argv += ["--card-file", p("body")]
        if labels is not None:
            argv += ["--card-labels", labels]
        stdout = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(list(thread)))), \
                contextlib.redirect_stdout(stdout):
            rc = pc.main(argv)
        self.assertEqual(0, rc)
        read = lambda name: (open(p(name), encoding="utf-8").read()  # noqa: E731
                             if os.path.exists(p(name)) else "")
        return {"outputs": _outputs(p("out")), "note": read("note"),
                "record": read("record").strip(), "escalation": read("escalation")}


_NO_FLAG = object()


class ARefusedCallWaits(_Decide, unittest.TestCase):

    def test_the_actions_and_words(self):
        self.assertEqual("MODEL_REFUSED", pc.MODEL_REFUSED)
        self.assertEqual("retry-later", pc.RETRY_LATER)
        self.assertIn(pc.RETRY_LATER, pc.ONE_OFF_ACTIONS)
        self.assertEqual(8, pc.REFUSED_NOTICE_AFTER)
        self.assertEqual("critic-refused:", pc.REFUSED_TAG)

    def test_a_first_refusal_retries_later(self):
        got = self.decide()
        out = got["outputs"]
        self.assertEqual(pc.RETRY_LATER, out["action"])
        self.assertEqual("1", out["refused_streak"])
        self.assertEqual("none", out["refused_notice"])
        self.assertEqual("121", out["backoff_seconds"])
        self.assertEqual("false", out["ran_out"])
        self.assertIn("result=MODEL_REFUSED", got["record"])
        self.assertIn("came back with nothing at all", got["note"])
        self.assertNotIn("produced no result", got["note"])
        self.assertEqual("", got["escalation"])

    def test_a_missing_run_id_is_no_jitter(self):
        for run_id in (_NO_FLAG, "", "abc"):
            out = self.decide(run_id=run_id)["outputs"]
            self.assertEqual(pc.RETRY_LATER, out["action"], run_id)
            self.assertEqual("120", out["backoff_seconds"], run_id)

    def test_the_thread_comment_opens_with_the_hourglass_and_its_own_closing(self):
        note = self.decide()["note"]
        self.assertTrue(note.startswith("⏳"), note)
        self.assertNotIn("⚠️", note)
        self.assertIn(pc.RETRY_LATER_CLOSING, note)
        self.assertNotIn("decision queue", note)

    def test_the_note_says_it_is_no_judgment_and_names_the_wait(self):
        note = self.decide()["note"]
        self.assertIn("not a judgment", note)
        self.assertIn("about 2 minutes", note)
        self.assertIn("operator", note)

    def test_the_note_states_only_what_the_record_shows(self):
        """The record names this call by absence — an error, nothing billed,
        nothing said — and carries no statement of its cause, so neither the
        card nor the alert may name one (`standards/console-honesty.md` rules
        1 and 2). "Busy", "refused" and "turned away" are causes. The
        `critic-refused:` log tag the alert points at is an internal name,
        not a claim, so it is read past."""
        texts = {
            "note": self.decide()["note"],
            "closing": pc.RETRY_LATER_CLOSING,
            "title": pc.refused_notice_title(CARD, 9),
            "body": pc.refused_notice_body(9, RUN_URL),
        }
        for where, text in texts.items():
            lowered = text.replace(pc.REFUSED_TAG, "").lower()
            for cause in ("busy", "refus", "turned", "turn away", "turns away"):
                with self.subTest(where=where, cause=cause):
                    self.assertNotIn(cause, lowered)
        self.assertIn("no model was billed", texts["note"])
        self.assertIn("nothing was said", texts["note"])
        self.assertIn("come back empty", texts["body"])
        self.assertIn("names no cause", texts["body"])

    def test_a_refusal_spends_no_send_back_round(self):
        got = self.decide()
        self.assertEqual(0, pc.send_backs([got["record"]], pc.STAGE_ONE_OFF))
        self.assertEqual("false", got["outputs"]["bound"])

    def test_a_refusal_after_a_no_result_still_retries_later(self):
        thread = [_round(pc.NO_RESULT, 1, 11), _round(pc.MODEL_REFUSED, 2, 12)]
        self.assertEqual(pc.RETRY_LATER,
                         self.decide(thread=thread)["outputs"]["action"])

    def test_a_refusal_neither_starts_nor_breaks_a_run_of_no_results(self):
        thread = [_round(pc.NO_RESULT, 1, 11), _round(pc.MODEL_REFUSED, 2, 12)]
        got = self.decide(thread=thread, execution=None)
        self.assertEqual(pc.PARK, got["outputs"]["action"])
        # The earlier run named in the park note is the no-result's, not the
        # refusal's.
        self.assertIn("run 11", got["outputs"]["note"])
        self.assertNotIn("run 12", got["outputs"]["note"])
        # ...and a refusal alone never spends the re-read.
        only = self.decide(thread=[_round(pc.MODEL_REFUSED, 1, 12)], execution=None)
        self.assertEqual(pc.RERUN, only["outputs"]["action"])

    def test_six_refusals_in_a_row_still_wait_at_the_cap(self):
        out = self.decide(thread=_refusals(6))["outputs"]
        self.assertEqual(pc.RETRY_LATER, out["action"])
        self.assertEqual("901", out["backoff_seconds"])
        self.assertEqual("7", out["refused_streak"])
        self.assertEqual("none", out["refused_notice"])

    def test_two_runs_wait_different_lengths(self):
        a = self.decide(run_id="49137447078")["outputs"]["backoff_seconds"]
        b = self.decide(run_id="49137447079")["outputs"]["backoff_seconds"]
        self.assertNotEqual(a, b)


class TheBackoff(unittest.TestCase):

    def test_it_doubles_to_the_cap(self):
        self.assertEqual(120, pc.refused_backoff(1, None))
        self.assertEqual(240, pc.refused_backoff(2, None))
        self.assertEqual(480, pc.refused_backoff(3, None))
        self.assertEqual(900, pc.refused_backoff(4, None))
        self.assertEqual(900, pc.refused_backoff(50, None))
        self.assertEqual(121, pc.refused_backoff(1, "1"))
        self.assertEqual(120 + 49137447078 % 120, pc.refused_backoff(1, "49137447078"))

    def test_no_wait_holds_a_runner_longer_than_about_17_minutes(self):
        for streak in range(1, 21):
            for run_id in range(240):
                self.assertLessEqual(pc.refused_backoff(streak, str(run_id)), 1019,
                                     (streak, run_id))

    def test_the_first_wait_is_two_to_four_minutes(self):
        waits = {pc.refused_backoff(1, str(r)) for r in range(240)}
        self.assertEqual(120, min(waits))
        self.assertEqual(239, max(waits))


class WhatIsNotARefusalKeepsTodaysHandling(_Decide, unittest.TestCase):

    def _keeps_no_result(self, execution):
        first = self.decide(execution=execution)
        self.assertEqual(pc.RERUN, first["outputs"]["action"], execution)
        self.assertEqual(pc.NO_CRITIC_RERUN_NOTE, first["outputs"]["note"])
        self.assertIn("result=NO_RESULT", first["record"])
        self.assertEqual("0", first["outputs"]["refused_streak"])
        second = self.decide(execution=execution,
                             thread=[_round(pc.NO_RESULT, 1, 7)])
        self.assertEqual(pc.PARK, second["outputs"]["action"], execution)

    def test_the_control(self):
        self._keeps_no_result(CONTROL)

    def test_a_sign_in_with_only_the_wording(self):
        self._keeps_no_result(SIGN_IN)

    def test_a_bad_request(self):
        self._keeps_no_result(BAD_REQUEST)

    def test_a_usage_wall(self):
        self._keeps_no_result(LIMIT)

    def test_an_empty_or_missing_execution_file_is_never_a_refusal(self):
        for execution in (None, "", os.path.join(self.tmp, "absent.json")):
            out = self.decide(execution=execution)["outputs"]
            self.assertEqual(pc.RERUN, out["action"], execution)

    def test_a_decided_round_is_never_read_as_refused(self):
        passed = self.decide(result_text=pc.result_line(pc.PASS, "one PR") + "\n")
        self.assertEqual(pc.PROCEED, passed["outputs"]["action"])
        self.assertIn("result=PASS", passed["record"])


class ThePrecheckStillDecidesFirst(_Decide, unittest.TestCase):

    def test_a_criteria_less_card_is_revised_not_retried(self):
        got = self.decide(card_file=NO_CRITERIA,
                          labels="repo:bureau-pipeline,agent:engineer")
        out = got["outputs"]
        self.assertEqual(pc.REVISE, out["action"])
        self.assertEqual("0", out["refused_streak"])
        self.assertIn("result=SEND_BACK", got["record"])
        self.assertTrue(out["note"].startswith(pc.ONE_OFF_PRECHECK_OPENING), out["note"])

    def test_the_unit_answer_is_the_same_refused_or_not(self):
        finding = "the card states no acceptance criteria"
        for prior in (0, pc.MAX_ROUNDS):
            self.assertEqual(
                pc.one_off_decide(pc.NO_RESULT, precheck=finding,
                                  prior_send_backs=prior, refused=False),
                pc.one_off_decide(pc.NO_RESULT, precheck=finding,
                                  prior_send_backs=prior, refused=True))

    def test_a_decided_verdict_wins_over_refused(self):
        self.assertEqual(pc.PROCEED, pc.one_off_decide(pc.PASS, refused=True)[0])
        self.assertEqual(pc.REVISE,
                         pc.one_off_decide(pc.SEND_BACK, "a finding", refused=True)[0])
        self.assertEqual(pc.RETRY_LATER,
                         pc.one_off_decide(pc.NO_RESULT, refused=True)[0])
        self.assertEqual(pc.RETRY_LATER,
                         pc.one_off_decide(pc.NO_RESULT, refused=True,
                                           rerun_spent=True)[0])


class TheAlertBound(_Decide, unittest.TestCase):

    def test_seven_in_a_row_says_nothing(self):
        out = self.decide(thread=_refusals(6))["outputs"]
        self.assertEqual(("7", "none"), (out["refused_streak"], out["refused_notice"]))

    def test_the_eighth_raises(self):
        out = self.decide(thread=_refusals(7))["outputs"]
        self.assertEqual(("8", "raise"), (out["refused_streak"], out["refused_notice"]))

    def test_every_one_past_the_bound_raises_again(self):
        out = self.decide(thread=_refusals(12))["outputs"]
        self.assertEqual("raise", out["refused_notice"])

    def test_the_first_call_not_refused_resolves(self):
        out = self.decide(thread=_refusals(8), execution=CONTROL)["outputs"]
        self.assertEqual(pc.RERUN, out["action"])
        self.assertEqual("resolve", out["refused_notice"])
        self.assertEqual("0", out["refused_streak"])

    def test_a_short_run_has_nothing_to_resolve(self):
        out = self.decide(thread=_refusals(3), execution=CONTROL)["outputs"]
        self.assertEqual("none", out["refused_notice"])

    def test_the_streak_counts_only_the_end_of_the_thread(self):
        thread = _refusals(7) + [_round(pc.NO_RESULT, 8, 99)] + _refusals(2, start=9)
        out = self.decide(thread=thread)["outputs"]
        self.assertEqual(("3", "none"), (out["refused_streak"], out["refused_notice"]))


# --- The two subcommands ------------------------------------------------------

class _FakeNotice:

    def __init__(self, outcome="raised"):
        self.outcome = outcome
        self.raised: list[tuple] = []
        self.resolved: list[tuple] = []

    def raise_notice(self, notice, **kw):
        self.raised.append((notice, kw))
        return self.outcome

    def resolve_notice(self, notice, **kw):
        self.resolved.append((notice, kw))
        return "resolved"


RUN_URL = "https://github.com/dreadnought-foundry/DeltaSolv/actions/runs/49137447078"


def _notice(fake, mode, streak="8"):
    stdout = io.StringIO()
    with mock.patch.dict(sys.modules, {"pipeline_notice": fake}), \
            contextlib.redirect_stdout(stdout):
        rc = pc.main(["refused-notice", "--mode", mode, "--card", CARD,
                      "--repo", "dreadnought-foundry/DeltaSolv",
                      "--streak", streak, "--run-url", RUN_URL])
    return rc, stdout.getvalue()


class TheRefusedNotice(unittest.TestCase):

    def test_raise(self):
        fake = _FakeNotice()
        rc, _ = _notice(fake, "raise", "9")
        self.assertEqual(0, rc)
        self.assertEqual(1, len(fake.raised))
        self.assertEqual([], fake.resolved)
        key, kw = fake.raised[0]
        self.assertEqual(f"critic-refusals:deltasolv:{CARD}", key)
        self.assertEqual("WARN", kw["severity"])
        self.assertEqual(
            f"{CARD}: its critic's call has come back empty 9 times in a row",
            kw["title"])
        self.assertIn(RUN_URL, kw["body"])
        self.assertIn("stays in Planning", kw["body"])
        self.assertIn("critic-refused:", kw["body"])
        self.assertIn("not at fault", kw["body"])
        self.assertIn("resolves itself", kw["body"])
        self.assertEqual(RUN_URL, kw["action_url"])
        self.assertIsNone(kw.get("fallback"))

    def test_resolve(self):
        fake = _FakeNotice()
        rc, _ = _notice(fake, "resolve")
        self.assertEqual(0, rc)
        self.assertEqual([], fake.raised)
        self.assertEqual(1, len(fake.resolved))
        self.assertEqual(f"critic-refusals:deltasolv:{CARD}", fake.resolved[0][0])

    def test_a_lost_raise_still_exits_0_and_warns(self):
        rc, out = _notice(_FakeNotice("lost"), "raise")
        self.assertEqual(0, rc)
        self.assertIn("::warning title=Refused-call alert not raised::", out)
        self.assertIn(CARD, out)

    def test_a_raise_that_throws_still_exits_0(self):
        fake = _FakeNotice()
        fake.raise_notice = mock.Mock(side_effect=RuntimeError("door down"))
        rc, out = _notice(fake, "raise")
        self.assertEqual(0, rc)
        self.assertIn("::warning title=Refused-call alert not raised::", out)


class TheRefusedLine(unittest.TestCase):

    def _run(self, path):
        out = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "plan_critic.py"),
             "refused", "--execution-file", path],
            capture_output=True, text=True)
        self.assertEqual(0, out.returncode, out.stderr)
        lines = [line for line in out.stdout.splitlines() if line.strip()]
        self.assertEqual(1, len(lines), out.stdout)
        return lines[0]

    def test_each_fixture(self):
        self.assertEqual(
            "critic-refused: yes · is_error=true · total_cost_usd=0 · modelUsage={}",
            self._run(REFUSED))
        self.assertTrue(self._run(CONTROL).startswith("critic-refused: no"))
        self.assertEqual("critic-refused: no · a Claude limit (dead_run.limit_kind)",
                         self._run(LIMIT))
        self.assertEqual("critic-refused: no · vendor_wait.kind=sign-in",
                         self._run(SIGN_IN))
        self.assertEqual("critic-refused: no · api_error_status=400 is not a busy status",
                         self._run(BAD_REQUEST))

    def test_a_missing_file_is_no(self):
        self.assertEqual("critic-refused: no · is_error is not true",
                         self._run(os.path.join(tempfile.mkdtemp(), "absent.json")))


# --- The workflow -------------------------------------------------------------

DECISION_STEP = "One-off critic — decision"
NOTICE_STEP = "One-off critic — a refusal that has not cleared"
REMINT_STEP = "Re-mint bot token — one-off no-result re-read"
RERUN_STEP = "One-off critic — read it again after no result"
WIDENED = (f"steps.oneoff.outputs.action == '{pc.RERUN}' || "
           f"steps.oneoff.outputs.action == '{pc.RETRY_LATER}'")


def _steps() -> list[dict]:
    return yaml.safe_load(open(WF, encoding="utf-8").read())["jobs"]["plan"]["steps"]


def _index(name: str) -> int:
    for i, step in enumerate(_steps()):
        if str(step.get("name") or "") == name:
            return i
    raise AssertionError(f"no step named {name!r}")


class TheWorkflow(unittest.TestCase):

    def test_both_re_read_steps_carry_the_widened_gate(self):
        for name in (REMINT_STEP, RERUN_STEP):
            self.assertEqual(WIDENED, str(_steps()[_index(name)].get("if")).strip(), name)

    def test_the_re_read_sleeps_the_backoff_only_on_retry_later(self):
        run = str(_steps()[_index(RERUN_STEP)].get("run"))
        self.assertIn("steps.oneoff.outputs.backoff_seconds", run)
        self.assertIn("sleep", run)
        self.assertIn(f"\"{pc.RETRY_LATER}\"", run)
        self.assertLess(run.index("sleep"), run.index("review_rerun.py dispatch"))
        self.assertIn("--reason one-off-rerun", run)

    def test_no_backoff_number_is_written_in_the_workflow(self):
        run = str(_steps()[_index(RERUN_STEP)].get("run"))
        for number in ("120", "900", "1019"):
            self.assertNotIn(number, run)
        notice = str(_steps()[_index(NOTICE_STEP)].get("run"))
        self.assertNotIn("--streak 8", notice)
        self.assertIn("--streak \"${{ steps.oneoff.outputs.refused_streak }}\"", notice)

    def test_the_notice_step(self):
        step = _steps()[_index(NOTICE_STEP)]
        self.assertEqual(
            "${{ !cancelled() && (steps.oneoff.outputs.refused_notice == 'raise' "
            "|| steps.oneoff.outputs.refused_notice == 'resolve') }}",
            str(step.get("if")).strip())
        run = str(step.get("run"))
        self.assertIn("plan_critic.py refused-notice", run)
        self.assertIn("steps.oneoff.outputs.refused_notice", run)
        self.assertIn("steps.oneoff.outputs.refused_streak", run)
        self.assertIn("$GITHUB_REPOSITORY", run)
        self.assertIn("--run-url", run)
        self.assertNotIn("secrets.", json.dumps(step))
        self.assertLess(_index(DECISION_STEP), _index(NOTICE_STEP))
        self.assertLess(_index(NOTICE_STEP), _index(REMINT_STEP))

    def test_the_decision_step_logs_the_refused_line(self):
        run = str(_steps()[_index(DECISION_STEP)].get("run"))
        self.assertIn("plan_critic.py refused", run)
        self.assertIn('--execution-file "$EXEC_FILE"', run)


# --- The documents ------------------------------------------------------------

LANE_SENTENCE = (
    "A critic call that came back empty before reading a word — an error "
    "with no model billed and nothing said — is not one of "
    "those: it is recorded `MODEL_REFUSED` and read again after a growing "
    "backoff, it counts toward neither the read once more nor the park, it "
    "never leaves for Triage on that account, and after "
    "`REFUSED_NOTICE_AFTER` refusals in a row a console alert names the card "
    "while it waits in Planning (DRE-10531)."
)
LANE_BEFORE = "re-running a review is housekeeping, not a decision (DRE-8772)."


class TheDocuments(unittest.TestCase):

    def test_the_lane_contract_carries_the_sentence_after_the_no_result_one(self):
        lanes = json.load(open(CONTRACT, encoding="utf-8"))["lanes"]
        exit_ = next(l for l in lanes if l["name"] == "Planning")["clauses"]["exit"]["text"]
        self.assertIn(f"{LANE_BEFORE} {LANE_SENTENCE}", exit_)

    def test_the_rendered_contract_carries_it(self):
        import lane_contract

        doc = open(os.path.join(ROOT, "docs", "lane-contract.md"), encoding="utf-8").read()
        self.assertEqual(lane_contract.render_markdown(), doc)
        self.assertIn(LANE_SENTENCE, doc)

    def test_the_proof_reads_the_refused_line_after_the_drain_pace_line(self):
        lines = json.load(open(PROOF_REACH, encoding="utf-8"))["log_lines"]
        tags = [e["tag"] for e in lines]
        self.assertIn("drain-pace:", tags)
        self.assertEqual(tags.index("drain-pace:") + 1, tags.index("critic-refused:"))
        entry = lines[tags.index("critic-refused:")]
        self.assertEqual("scripts/plan_critic.py", entry["printed_by"])
        self.assertEqual("REFUSED_TAG", entry["constant"])
        drain = lines[tags.index("drain-pace:")]
        self.assertEqual({"tag": "drain-pace:", "printed_by": "scripts/groomer.py",
                          "constant": "DRAIN_PACE_TAG",
                          "when": "every groom drain since DRE-10530, one line on "
                                  "stdout in the Groom step's log of a drain run, "
                                  "before the first move"}, drain)

    def test_the_standard_describes_the_refused_call(self):
        text = open(STANDARD, encoding="utf-8").read()
        section = text.split("## The same first critic reads a one-off", 1)[1]
        section = section.split("\n## ", 1)[0]
        paragraph = section[section.index("**It fails CLOSED"):].split("\n\n", 1)[0]
        for needed in ("DRE-10531", "`MODEL_REFUSED`", "`retry-later`",
                       "`is_error`", "`total_cost_usd`", "`modelUsage`",
                       "`api_error_status`", "sign-in", "bad request",
                       "usage wall", "never parks", "`critic-refusals:`",
                       "`REFUSED_NOTICE_AFTER`", "eight", "plan job",
                       "runner", "plan-restart"):
            self.assertIn(needed, paragraph, needed)
        self.assertNotIn("Green Light", paragraph)


if __name__ == "__main__":
    unittest.main()
