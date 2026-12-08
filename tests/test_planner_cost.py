"""Every plan run posts one receipt saying what planning cost (DRE-9857).

The planner sweep is judged on cost per planned epic, and the plan run's log
does not reliably print a cost: run 47712986841 (DRE-9620) holds no
`total_cost_usd` at all, so `scripts/planning_census.py` reads it as
`uncosted`. The cost goes on Linear instead, as one `💵 planner-cost:` line on
the card, where the census can read it for every repo with no `gh` call.

`claude-code-action` writes every step's transcript to ONE fixed path,
`$RUNNER_TEMP/claude-execution-output.json` (the DRE-5350 comment in
`plan.yml`). So each model step is followed by a capture step that copies it to
`$RUNNER_TEMP/exec-<step id>.json` before the next model step overwrites it,
and `planner_cost.py receipt` reads only those copies.

WHAT THIS FILE PINS:

  * THE RECEIPT, by running `planner_cost.py receipt` on captured
    transcripts: tokens and dollars per side, `unread` for a step that ran
    and could not be read (never a zero cost), a byte-identical copy counted
    once, the shared path never read, and the models asked for
    (`planner_models`) apart from the models that answered
    (`planner_answered`).
  * THE WIRING, read off `plan.yml` rather than restated: the planner's and
    the critics' steps are derived from each `claude-code-action` step's own
    `--model`, so a new model step that is in neither list goes red here.
  * THE STEP'S BODY, executed under `bash -e` with a stub Linear writer.

No model id here is a console choice (DRE-6866): the ids are this test's own
stand-ins, handed to the command and read back from its output.

Run: cd bureau-pipeline && python3 -m pytest tests/test_planner_cost.py -v
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
SCRIPT = SCRIPTS / "planner_cost.py"
PLAN = REPO / ".github" / "workflows" / "plan.yml"
sys.path.insert(0, str(SCRIPTS))

JOB = "plan"
ACTION = "anthropics/claude-code-action"
RECEIPT_ID = "cost_receipt"
HEARTBEAT = "Plan heartbeat"
SHARED = "claude-execution-output.json"

#: The steps the card names, in workflow order.
PLANNER = ["oorevise", "claude", "claude_retry", "replan", "replan_retry",
           "postreplan", "postreplan_retry", "rollup", "rollup_retry"]
CRITICS = ["oocritic", "prea", "preb", "posta"]
FIRST_RUNG = ["oorevise", "claude", "replan", "postreplan", "rollup"]

#: The selection step a model step's `--model` reads decides its side.
PLANNER_SELECTORS = {"model", "plan_cap", "replan_cap", "postreplan_cap",
                     "rollup_cap"}
CRITIC_SELECTORS = {"oomodel", "premodel", "postmodel"}

MODEL_READ = re.compile(
    r"--model\s+\$\{\{\s*steps\.([A-Za-z0-9_-]+)\.outputs\.model\s*\}\}")
FALLBACK_READ = re.compile(
    r"\$\{\{\s*steps\.[A-Za-z0-9_-]+\.outputs\.fallback_arg\s*\}\}")

# Stand-in model ids (DRE-6866): the test's own input, read back from output.
GIVEN = "fable-rung-under-test"
BELOW = "opus-rung-under-test"
SIDE = "haiku-side-work-under-test"

OPENER = "💵 planner-cost:"
LINE = re.compile(
    r"^💵 planner-cost: epic=(?P<epic>\S+) run=(?P<run>\S+) "
    r"attempt=(?P<attempt>\S+) planner_models=(?P<planner_models>\S+) "
    r"planner_answered=(?P<planner_answered>\S+) "
    r"planner_input_tokens=(?P<planner_input_tokens>\d+) "
    r"planner_output_tokens=(?P<planner_output_tokens>\d+) "
    r"planner_cache_read_tokens=(?P<planner_cache_read_tokens>\d+) "
    r"planner_cache_write_tokens=(?P<planner_cache_write_tokens>\d+) "
    r"planner_cost_usd=(?P<planner_cost_usd>\d+\.\d{4}) "
    r"critics_cost_usd=(?P<critics_cost_usd>\d+\.\d{4}) "
    r"unread=(?P<unread>\d+)$")


# --------------------------------------------------------------------------- #
# Transcripts and the command                                                  #
# --------------------------------------------------------------------------- #

def transcript(cost, *, inp=0, out=0, cache_read=0, cache_write=0,
               model_usage=None, session="s"):
    """The message list `claude-code-action` writes, ending in its result."""
    return [
        {"type": "system", "subtype": "init", "session_id": session},
        {"type": "assistant", "message": {"content": "…"}},
        {"type": "result", "subtype": "success", "is_error": False,
         "session_id": session, "total_cost_usd": cost,
         "usage": {"input_tokens": inp, "output_tokens": out,
                   "cache_read_input_tokens": cache_read,
                   "cache_creation_input_tokens": cache_write},
         "modelUsage": model_usage or {}},
    ]


def usage(output_tokens, cost=0.1):
    return {"inputTokens": 10, "outputTokens": output_tokens,
            "costUSD": cost}


class Run:
    """One `receipt` call: captured files in a temp dir, then the command."""

    def __init__(self, tc: unittest.TestCase):
        self.tc = tc
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        tc.addCleanup(self._tmp.cleanup)
        self.args: list[str] = []

    def capture(self, sid, data):
        path = self.dir / f"exec-{sid}.json"
        if isinstance(data, (bytes, str)):
            path.write_bytes(data if isinstance(data, bytes) else data.encode())
        else:
            path.write_text(json.dumps(data))
        return path

    def planner(self, sid, outcome, model="", fallback=""):
        self.args += ["--planner", sid, outcome, model, fallback]
        return self

    def critic(self, sid, outcome):
        self.args += ["--critic", sid, outcome]
        return self

    def run(self, epic="DRE-9857", run="47712986841", attempt="2"):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "receipt", "--epic", epic,
             "--run", run, "--attempt", attempt,
             "--capture-dir", str(self.dir), *self.args],
            capture_output=True, text=True)
        self.tc.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def line(self, **kw) -> dict:
        out = self.run(**kw)
        lines = out.splitlines()
        self.tc.assertEqual(len(lines), 1, f"exactly one line: {out!r}")
        m = LINE.match(lines[0])
        self.tc.assertIsNotNone(m, f"not in the contract's shape: {lines[0]!r}")
        return m.groupdict()


def every_step(run: Run, outcomes=None, models=None, fallbacks=None) -> Run:
    """Every listed step, in workflow order, skipped unless named."""
    outcomes, models, fallbacks = outcomes or {}, models or {}, fallbacks or {}
    for sid in ["oocritic", "oorevise", "claude", "claude_retry", "prea",
                "replan", "replan_retry", "preb", "posta", "postreplan",
                "postreplan_retry", "rollup", "rollup_retry"]:
        outcome = outcomes.get(sid, "skipped")
        if sid in PLANNER:
            run.planner(sid, outcome, models.get(sid, GIVEN if outcome != "skipped" else ""),
                        fallbacks.get(sid, ""))
        else:
            run.critic(sid, outcome)
    return run


# --------------------------------------------------------------------------- #
# The receipt                                                                  #
# --------------------------------------------------------------------------- #

class ReceiptTest(unittest.TestCase):

    def test_the_opener_is_the_contracts(self):
        import planner_cost
        self.assertEqual(planner_cost.OPENER, OPENER)

    def test_one_planner_and_one_critic_read(self):
        r = Run(self)
        r.capture("claude", transcript(1.23456, inp=100, out=2000,
                                       cache_read=300000, cache_write=40000,
                                       model_usage={GIVEN: usage(2000)}))
        r.capture("prea", transcript(0.5, inp=7, out=8, cache_read=9,
                                     cache_write=10, session="p"))
        every_step(r, {"claude": "success", "prea": "success"})
        got = r.line(epic="DRE-9620", run="47712986841", attempt="1")
        self.assertEqual(got, {
            "epic": "DRE-9620", "run": "47712986841", "attempt": "1",
            "planner_models": GIVEN, "planner_answered": GIVEN,
            "planner_input_tokens": "100", "planner_output_tokens": "2000",
            "planner_cache_read_tokens": "300000",
            "planner_cache_write_tokens": "40000",
            "planner_cost_usd": "1.2346", "critics_cost_usd": "0.5000",
            "unread": "0"})

    def test_sums_over_the_planners_steps_and_the_critics(self):
        r = Run(self)
        r.capture("claude", transcript(1.0, inp=1, out=2, cache_read=3,
                                       cache_write=4, session="a",
                                       model_usage={GIVEN: usage(2)}))
        r.capture("replan", transcript(0.25, inp=10, out=20, cache_read=30,
                                       cache_write=40, session="b",
                                       model_usage={GIVEN: usage(20)}))
        r.capture("prea", transcript(0.1, session="c"))
        r.capture("preb", transcript(0.2, session="d"))
        every_step(r, {"claude": "success", "replan": "success",
                       "prea": "success", "preb": "failure"})
        got = r.line()
        self.assertEqual(got["planner_input_tokens"], "11")
        self.assertEqual(got["planner_output_tokens"], "22")
        self.assertEqual(got["planner_cache_read_tokens"], "33")
        self.assertEqual(got["planner_cache_write_tokens"], "44")
        self.assertEqual(got["planner_cost_usd"], "1.2500")
        self.assertEqual(got["critics_cost_usd"], "0.3000")
        self.assertEqual(got["unread"], "0")

    def test_a_ran_step_with_no_captured_file_is_unread(self):
        r = Run(self)
        r.capture("prea", transcript(0.5))
        every_step(r, {"claude": "failure", "prea": "success"})
        got = r.line()
        self.assertEqual(got["unread"], "1")
        self.assertEqual(got["planner_cost_usd"], "0.0000")
        self.assertEqual(got["planner_input_tokens"], "0")
        self.assertEqual(got["planner_output_tokens"], "0")
        self.assertEqual(got["critics_cost_usd"], "0.5000")
        self.assertEqual(got["planner_models"], GIVEN,
                         "the model the step was given is still listed")
        self.assertEqual(got["planner_answered"], "none")

    def test_a_captured_file_with_no_result_entry_is_unread(self):
        for body in ([{"type": "system", "subtype": "init"}],
                     "not json at all", {"type": "assistant"}):
            with self.subTest(body=body):
                r = Run(self)
                r.capture("claude", body)
                r.capture("posta", transcript(0.75))
                every_step(r, {"claude": "success", "posta": "success"})
                got = r.line()
                self.assertEqual(got["unread"], "1")
                self.assertEqual(got["planner_cost_usd"], "0.0000")
                self.assertEqual(got["planner_cache_read_tokens"], "0")
                self.assertEqual(got["critics_cost_usd"], "0.7500")

    def test_a_critic_with_no_file_is_unread_too(self):
        r = Run(self)
        r.capture("claude", transcript(2.0, model_usage={GIVEN: usage(5)}))
        every_step(r, {"claude": "success", "oocritic": "success"})
        got = r.line()
        self.assertEqual(got["unread"], "1")
        self.assertEqual(got["critics_cost_usd"], "0.0000")
        self.assertEqual(got["planner_cost_usd"], "2.0000")

    def test_a_byte_identical_copy_is_summed_once(self):
        r = Run(self)
        same = json.dumps(transcript(3.0, inp=5, out=6, cache_read=7,
                                     cache_write=8,
                                     model_usage={GIVEN: usage(6)}))
        r.capture("claude", same)
        r.capture("prea", same)
        every_step(r, {"claude": "success", "prea": "success"})
        got = r.line()
        self.assertEqual(got["planner_cost_usd"], "3.0000")
        self.assertEqual(got["planner_input_tokens"], "5")
        self.assertEqual(got["critics_cost_usd"], "0.0000",
                         "prea's copy is claude's transcript, so it adds nothing")
        self.assertEqual(got["unread"], "1")

    def test_a_copy_of_an_earlier_planner_step_is_unread_on_the_planner_side(self):
        r = Run(self)
        same = json.dumps(transcript(3.0, inp=5, model_usage={GIVEN: usage(6)}))
        r.capture("claude", same)
        r.capture("claude_retry", same)
        every_step(r, {"claude": "failure", "claude_retry": "failure"},
                   models={"claude": GIVEN, "claude_retry": BELOW})
        got = r.line()
        self.assertEqual(got["planner_cost_usd"], "3.0000")
        self.assertEqual(got["planner_input_tokens"], "5")
        self.assertEqual(got["unread"], "1")

    def test_the_shared_path_is_never_read(self):
        r = Run(self)
        (r.dir / SHARED).write_text(json.dumps(
            transcript(9.0, inp=1, out=1, model_usage={GIVEN: usage(1)})))
        every_step(r, {"claude": "success"})
        got = r.line()
        self.assertEqual(got["unread"], "1")
        self.assertEqual(got["planner_cost_usd"], "0.0000")
        self.assertEqual(got["planner_input_tokens"], "0")

    def test_a_skipped_steps_file_adds_nothing(self):
        r = Run(self)
        r.capture("claude", transcript(1.0, model_usage={GIVEN: usage(1)}))
        r.capture("rollup", transcript(5.0, session="other",
                                       model_usage={BELOW: usage(1)}))
        every_step(r, {"claude": "success"})
        got = r.line()
        self.assertEqual(got["planner_cost_usd"], "1.0000")
        self.assertEqual(got["unread"], "0")

    def test_planner_models_follows_the_models_passed(self):
        r = Run(self)
        r.capture("claude", transcript(0.1, session="a",
                                       model_usage={GIVEN: usage(0)}))
        r.capture("claude_retry", transcript(0.2, session="b",
                                             model_usage={BELOW: usage(3)}))
        every_step(r, {"claude": "failure", "claude_retry": "success"},
                   models={"claude": GIVEN, "claude_retry": BELOW})
        self.assertEqual(r.line()["planner_models"], f"{GIVEN},{BELOW}")

    def test_a_model_repeated_across_steps_is_listed_once(self):
        r = Run(self)
        r.capture("claude", transcript(0.1, session="a",
                                       model_usage={GIVEN: usage(1)}))
        r.capture("replan", transcript(0.2, session="b",
                                       model_usage={GIVEN: usage(1)}))
        every_step(r, {"claude": "success", "replan": "success"},
                   models={"claude": GIVEN, "replan": GIVEN})
        got = r.line()
        self.assertEqual(got["planner_models"], GIVEN)
        self.assertEqual(got["planner_answered"], GIVEN)

    def test_a_skipped_steps_model_is_not_listed(self):
        r = Run(self)
        r.capture("claude", transcript(0.1, model_usage={GIVEN: usage(1)}))
        every_step(r, {"claude": "success", "rollup": "skipped"},
                   models={"claude": GIVEN, "rollup": BELOW})
        self.assertEqual(r.line()["planner_models"], GIVEN)

    def test_no_planner_step_ran_reads_none(self):
        r = Run(self)
        r.capture("posta", transcript(0.4))
        every_step(r, {"posta": "success"})
        got = r.line()
        self.assertEqual(got["planner_models"], "none")
        self.assertEqual(got["planner_answered"], "none")
        self.assertEqual(got["critics_cost_usd"], "0.4000")

    def test_nothing_ran_prints_nothing(self):
        r = Run(self)
        r.capture("claude", transcript(1.0))
        every_step(r, {})
        self.assertEqual(r.run(), "")

    def test_an_empty_outcome_counts_as_not_run(self):
        r = Run(self)
        every_step(r, {"claude": ""})
        self.assertEqual(r.run(), "")


class AnsweredTest(unittest.TestCase):
    """`planner_answered` reads the transcript's `modelUsage`, not the request."""

    def _answered(self, model_usage, *, fallback=f"--fallback-model {BELOW}",
                  outcome="success"):
        r = Run(self)
        r.capture("claude", transcript(1.0, model_usage=model_usage))
        every_step(r, {"claude": outcome}, models={"claude": GIVEN},
                   fallbacks={"claude": fallback})
        return r.line()

    def test_a_fall_inside_the_step_names_the_model_that_answered(self):
        got = self._answered({GIVEN: usage(0), BELOW: usage(900),
                              SIDE: usage(40)})
        self.assertEqual(got["planner_models"], GIVEN)
        self.assertEqual(got["planner_answered"], BELOW)

    def test_both_rungs_wrote_output(self):
        got = self._answered({GIVEN: usage(10), BELOW: usage(900),
                              SIDE: usage(40)})
        self.assertEqual(got["planner_answered"], f"{GIVEN},{BELOW}")

    def test_the_given_model_alone(self):
        got = self._answered({GIVEN: usage(10), SIDE: usage(40)})
        self.assertEqual(got["planner_answered"], GIVEN)

    def test_side_work_is_never_listed(self):
        for mu in ({GIVEN: usage(0), BELOW: usage(9), SIDE: usage(40)},
                   {GIVEN: usage(9), BELOW: usage(9), SIDE: usage(40)},
                   {GIVEN: usage(9), SIDE: usage(400)}):
            with self.subTest(mu=mu):
                self.assertNotIn(SIDE, self._answered(mu)["planner_answered"])

    def test_a_step_given_no_fallback_lists_only_its_given_model(self):
        got = self._answered({GIVEN: usage(10), BELOW: usage(900)},
                             fallback="")
        self.assertEqual(got["planner_answered"], GIVEN)

    def test_neither_rung_wrote_output_asks_planner_capacity(self):
        import planner_capacity
        mu = {GIVEN: usage(0), BELOW: usage(0), SIDE: usage(40)}
        expected = planner_capacity.answered(
            transcript(1.0, model_usage=mu)[-1], GIVEN)
        self.assertEqual(expected, SIDE, "the fixture's premise")
        self.assertEqual(self._answered(mu)["planner_answered"], expected)

    def test_an_empty_model_usage_is_unknown(self):
        self.assertEqual(self._answered({})["planner_answered"], "unknown")

    def test_an_unread_step_adds_nothing(self):
        r = Run(self)
        r.capture("replan", transcript(1.0, model_usage={BELOW: usage(5)}))
        every_step(r, {"claude": "success", "replan": "success"},
                   models={"claude": GIVEN, "replan": BELOW},
                   fallbacks={"claude": f"--fallback-model {BELOW}"})
        got = r.line()
        self.assertEqual(got["unread"], "1")
        self.assertEqual(got["planner_models"], f"{GIVEN},{BELOW}")
        self.assertEqual(got["planner_answered"], BELOW)

    def test_answered_follows_step_order_without_repeats(self):
        r = Run(self)
        r.capture("claude", transcript(1.0, session="a",
                                       model_usage={GIVEN: usage(0),
                                                    BELOW: usage(5)}))
        r.capture("replan", transcript(1.0, session="b",
                                       model_usage={GIVEN: usage(5),
                                                    BELOW: usage(5)}))
        every_step(r, {"claude": "success", "replan": "success"},
                   fallbacks={"claude": f"--fallback-model {BELOW}",
                              "replan": f"--fallback-model {BELOW}"})
        self.assertEqual(r.line()["planner_answered"], f"{BELOW},{GIVEN}")


# --------------------------------------------------------------------------- #
# The wiring in plan.yml                                                       #
# --------------------------------------------------------------------------- #

def _steps():
    return yaml.safe_load(PLAN.read_text())["jobs"][JOB]["steps"]


def _is_model(step):
    return str(step.get("uses") or "").startswith(ACTION)


def _model_steps(steps):
    """(index, id, selection step its `--model` reads), in workflow order."""
    found = []
    for i, step in enumerate(steps):
        if not _is_model(step):
            continue
        args = str((step.get("with") or {}).get("claude_args") or "")
        sels = MODEL_READ.findall(args)
        found.append((i, step.get("id"), sels[0] if len(sels) == 1 else None))
    return found


def _step(steps, sid):
    hits = [s for s in steps if s.get("id") == sid]
    return hits[0] if len(hits) == 1 else None


def _named(steps, name):
    hits = [s for s in steps if s.get("name") == name]
    return hits[0] if len(hits) == 1 else None


class WiringTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.steps = _steps()
        cls.models = _model_steps(cls.steps)
        cls.receipt = _step(cls.steps, RECEIPT_ID)

    def _receipt(self):
        self.assertIsNotNone(self.receipt,
                             f"plan.yml [{JOB}] needs one step `id: {RECEIPT_ID}`")
        return self.receipt

    def _run_tokens(self):
        body = str(self._receipt().get("run") or "").replace("\\\n", " ")
        return shlex.split(body, comments=True)

    def _given(self):
        """Each `--planner`/`--critic` group in the `run:` script, in order."""
        tokens = self._run_tokens()
        groups = []
        for i, tok in enumerate(tokens):
            if tok == "--planner":
                groups.append(("planner", tokens[i + 1:i + 5]))
            elif tok == "--critic":
                groups.append(("critic", tokens[i + 1:i + 3]))
        return groups

    def _raw_groups(self):
        """The same groups, unexpanded, so `"$FALLBACK_x"` and `""` differ."""
        body = str(self._receipt().get("run") or "")
        return re.findall(r'--(planner|critic)\s+(\S+)((?:\s+"[^"\n]*")+)', body)

    # -- the two lists, derived from the workflow ------------------------------

    def test_every_model_step_is_the_planners_or_a_critics(self):
        self.assertEqual(len(self.models), 13)
        planner, critics = [], []
        for _, sid, sel in self.models:
            with self.subTest(step=sid):
                self.assertIn(sel, PLANNER_SELECTORS | CRITIC_SELECTORS,
                              f"model step `{sid}` reads its model from "
                              f"`{sel}`, which is neither the planner's "
                              f"selection nor a critic's — place it in "
                              f"planner_cost's lists and the receipt step")
            (planner if sel in PLANNER_SELECTORS else critics).append(sid)
        self.assertEqual(planner, PLANNER)
        self.assertEqual(critics, CRITICS)
        import planner_cost
        self.assertEqual(list(planner_cost.PLANNER_STEPS), PLANNER)
        self.assertEqual(list(planner_cost.CRITIC_STEPS), CRITICS)

    # -- the capture steps -----------------------------------------------------

    def test_each_model_step_is_followed_by_its_capture_before_the_next(self):
        bounds = [i for i, _, _ in self.models] + [len(self.steps)]
        for n, (i, sid, _) in enumerate(self.models):
            with self.subTest(step=sid):
                between = self.steps[i + 1:bounds[n + 1]]
                hits = [s for s in between if s.get("id") == f"capture_{sid}"]
                self.assertEqual(len(hits), 1,
                                 f"`capture_{sid}` must sit after `{sid}` and "
                                 f"before the next model step")
                cap = hits[0]
                self.assertEqual(cap.get("name"), f"Keep {sid}'s transcript")
                self.assertEqual(
                    " ".join(str(cap.get("if") or "").split()),
                    f"always() && steps.{sid}.outcome != 'skipped'")
                self.assertIs(cap.get("continue-on-error"), True)
                body = str(cap.get("run") or "")
                self.assertNotIn("${{", body)
                self.assertIn(f"$RUNNER_TEMP/{SHARED}", body)
                self.assertIn(f"$RUNNER_TEMP/exec-{sid}.json", body)
                self.assertRegex(body, r"\bcp\b")
                self.assertNotRegex(body, r"\b(mv|rm|unlink|truncate)\b",
                                    "a capture copies; the shared file is "
                                    "still read after it")

    def _capture_bodies(self):
        return [(sid, str(_step(self.steps, f"capture_{sid}").get("run") or ""))
                for _, sid, _ in self.models
                if _step(self.steps, f"capture_{sid}") is not None]

    def test_a_capture_copies_and_leaves_the_shared_file(self):
        bodies = self._capture_bodies()
        self.assertEqual(len(bodies), 13)
        for sid, body in bodies:
            with self.subTest(step=sid), tempfile.TemporaryDirectory() as tmp:
                shared = Path(tmp) / SHARED
                shared.write_bytes(b'[{"type":"result","total_cost_usd":1}]')
                res = subprocess.run(
                    ["bash", "-e", "-o", "pipefail", "-c", body],
                    env={"PATH": os.environ["PATH"], "RUNNER_TEMP": tmp},
                    capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual((Path(tmp) / f"exec-{sid}.json").read_bytes(),
                                 shared.read_bytes())
                self.assertTrue(shared.exists())

    def test_a_capture_writes_nothing_when_the_shared_file_is_missing(self):
        bodies = self._capture_bodies()
        self.assertEqual(len(bodies), 13)
        for sid, body in bodies:
            with self.subTest(step=sid), tempfile.TemporaryDirectory() as tmp:
                res = subprocess.run(
                    ["bash", "-e", "-o", "pipefail", "-c", body],
                    env={"PATH": os.environ["PATH"], "RUNNER_TEMP": tmp},
                    capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(list(Path(tmp).iterdir()), [])

    # -- the receipt step ------------------------------------------------------

    def test_the_receipt_step_runs_however_the_run_ended(self):
        step = self._receipt()
        self.assertIn("always()", str(step.get("if") or ""))
        self.assertIs(step.get("continue-on-error"), True)
        body = str(step.get("run") or "")
        self.assertNotIn("${{", body)
        self.assertNotIn(SHARED, body)
        for key, value in (step.get("env") or {}).items():
            self.assertNotIn("execution_file", str(value), key)

    def test_the_receipt_step_sits_after_the_last_model_step(self):
        at = next(i for i, s in enumerate(self.steps) if s is self._receipt())
        self.assertGreater(at, max(i for i, _, _ in self.models))
        for _, sid, _ in self.models:
            cap = _step(self.steps, f"capture_{sid}")
            if cap is not None:
                self.assertGreater(at, self.steps.index(cap))

    def test_the_receipt_step_lists_every_model_step_and_no_other(self):
        env = self._receipt().get("env") or {}
        want = {f"OUTCOME_{sid}": f"${{{{ steps.{sid}.outcome }}}}"
                for _, sid, _ in self.models}
        have = {k: str(v).strip() for k, v in env.items()
                if k.startswith("OUTCOME_")}
        self.assertEqual(have, want)
        given = self._given()
        self.assertEqual([(kind, args[0]) for kind, args in given],
                         [("planner" if sid in PLANNER else "critic", sid)
                          for _, sid, _ in self.models],
                         "one `--planner`/`--critic` per model step, in "
                         "workflow order")
        for kind, args in given:
            with self.subTest(step=args[0]):
                self.assertEqual(args[1], f"$OUTCOME_{args[0]}")
                if kind == "planner":
                    self.assertEqual(args[2], f"$MODEL_{args[0]}")

    def test_each_planner_model_is_what_its_own_model_flag_reads(self):
        env = self._receipt().get("env") or {}
        want = {f"MODEL_{sid}": f"${{{{ steps.{sel}.outputs.model }}}}"
                for _, sid, sel in self.models if sid in PLANNER}
        have = {k: str(v).strip() for k, v in env.items()
                if k.startswith("MODEL_")}
        self.assertEqual(have, want)
        for sid in FIRST_RUNG:
            self.assertEqual(have[f"MODEL_{sid}"],
                             "${{ steps.model.outputs.model }}")
        for sid, cap in (("claude_retry", "plan_cap"),
                         ("replan_retry", "replan_cap"),
                         ("postreplan_retry", "postreplan_cap"),
                         ("rollup_retry", "rollup_cap")):
            self.assertEqual(have[f"MODEL_{sid}"],
                             f"${{{{ steps.{cap}.outputs.model }}}}")

    def test_each_first_rung_fallback_is_what_its_own_claude_args_read(self):
        env = self._receipt().get("env") or {}
        have = {k: str(v).strip() for k, v in env.items()
                if k.startswith("FALLBACK_")}
        want = {}
        for i, sid, _ in self.models:
            if sid not in PLANNER:
                continue
            args = str((self.steps[i].get("with") or {}).get("claude_args") or "")
            reads = FALLBACK_READ.findall(args)
            if reads:
                self.assertEqual(len(reads), 1, sid)
                want[f"FALLBACK_{sid}"] = reads[0]
        self.assertEqual(sorted(want), sorted(f"FALLBACK_{s}" for s in FIRST_RUNG))
        self.assertEqual(have, want)
        for sid in FIRST_RUNG:
            self.assertEqual(have[f"FALLBACK_{sid}"],
                             "${{ steps.model.outputs.fallback_arg }}")
        self.assertFalse([k for k in have if k.endswith("_retry")])

    def test_the_run_script_passes_each_fallback_fourth(self):
        raw = {sid: rest for kind, sid, rest in self._raw_groups()
               if kind == "planner"}
        self.assertEqual(sorted(raw), sorted(PLANNER))
        for sid in PLANNER:
            with self.subTest(step=sid):
                values = re.findall(r'"([^"\n]*)"', raw[sid])
                self.assertEqual(len(values), 3, raw[sid])
                fourth = values[2]
                if sid in FIRST_RUNG:
                    self.assertEqual(fourth, f"$FALLBACK_{sid}")
                else:
                    self.assertEqual(fourth, "", "a retry has no fallback")

    def test_the_receipt_posts_with_the_heartbeats_keys(self):
        heartbeat = _named(self.steps, HEARTBEAT)
        self.assertIsNotNone(heartbeat)
        hb = heartbeat.get("env") or {}
        env = self._receipt().get("env") or {}
        for key in ("LINEAR_API_KEY", "LINEAR_API_KEY_FALLBACK"):
            self.assertEqual(str(env.get(key)), str(hb.get(key)), key)
        self.assertEqual(
            str(env["LINEAR_API_KEY"]),
            "${{ secrets.LINEAR_PLANNER_KEY || secrets.LINEAR_API_KEY }}")
        self.assertEqual(str(env["LINEAR_API_KEY_FALLBACK"]),
                         "${{ secrets.LINEAR_API_KEY }}")

    def test_the_run_script_reads_the_capture_dir(self):
        tokens = self._run_tokens()
        self.assertIn("--capture-dir", tokens)
        self.assertEqual(tokens[tokens.index("--capture-dir") + 1],
                         "$RUNNER_TEMP")


# --------------------------------------------------------------------------- #
# The step's body, executed                                                    #
# --------------------------------------------------------------------------- #

# The stub logs its argv and, for `--body-file=PATH`, the body that file held
# when it ran — the receipt must reach linear_ops.py as a path, never as one
# argv string (scripts/check_argv_bodies.py: Linux refuses one over 128 KiB).
STUB_LINEAR = """\
import json, os, sys
args = sys.argv[1:]
body = None
for a in args:
    if a.startswith("--body-file="):
        with open(a[len("--body-file="):]) as f:
            body = f.read().rstrip("\\n")
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps({"argv": args, "body": body}) + "\\n")
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
"""


class BodyTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        step = _step(_steps(), RECEIPT_ID)
        cls.body = str(step.get("run") or "") if step else None
        cls.env = dict(step.get("env") or {}) if step else {}

    def setUp(self):
        if self.body is None:
            self.fail(f"plan.yml [{JOB}] has no `{RECEIPT_ID}` step to run")

    def _run(self, outcomes, captures=None, stub_exit=0):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "work"
            scripts = root / ".bureau-pipeline" / "scripts"
            scripts.mkdir(parents=True)
            for src in SCRIPTS.iterdir():
                if src.suffix == ".py" and src.name != "linear_ops.py":
                    (scripts / src.name).symlink_to(src)
            (scripts / "linear_ops.py").write_text(STUB_LINEAR)
            temp = Path(tmp) / "runner-temp"
            temp.mkdir()
            for sid, data in (captures or {}).items():
                (temp / f"exec-{sid}.json").write_text(json.dumps(data))
            log = Path(tmp) / "posts"
            env = {"PATH": os.environ["PATH"], "RUNNER_TEMP": str(temp),
                   "STUB_LOG": str(log), "STUB_EXIT": str(stub_exit),
                   "GITHUB_STEP_SUMMARY": str(Path(tmp) / "summary")}
            for key in self.env:
                env[key] = ""
            env.update({"CARD": "DRE-9857", "RUN_ID": "123",
                        "RUN_ATTEMPT": "1"})
            for _, sid, _ in _model_steps(_steps()):
                env[f"OUTCOME_{sid}"] = outcomes.get(sid, "skipped")
                if sid in PLANNER:
                    env[f"MODEL_{sid}"] = GIVEN
            res = subprocess.run(["bash", "-e", "-o", "pipefail", "-c",
                                  self.body], cwd=root, env=env,
                                 capture_output=True, text=True)
            posts = ([json.loads(ln) for ln in log.read_text().splitlines()]
                     if log.exists() else [])
            return res, posts

    def test_the_env_names_the_card_run_and_attempt(self):
        self.assertEqual(str(self.env.get("CARD")),
                         "${{ github.event.client_payload.identifier }}")
        self.assertEqual(str(self.env.get("RUN_ID")), "${{ github.run_id }}")
        self.assertEqual(str(self.env.get("RUN_ATTEMPT")),
                         "${{ github.run_attempt }}")

    def test_posts_nothing_when_no_listed_step_ran(self):
        res, posts = self._run({}, {"claude": transcript(1.0)})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(posts, [])

    def test_posts_one_receipt_alone_on_the_card(self):
        res, posts = self._run(
            {"claude": "success"},
            {"claude": transcript(1.5, model_usage={GIVEN: usage(3)})})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(posts), 1, posts)
        argv = posts[0]["argv"]
        self.assertEqual(argv[:2], ["comment", "DRE-9857"])
        self.assertEqual(len(argv), 3, "the receipt is alone in its comment")
        self.assertTrue(argv[2].startswith("--body-file="),
                        "the receipt goes by path, never as one argv string")
        m = LINE.match(posts[0]["body"] or "")
        self.assertIsNotNone(m, posts[0]["body"])
        self.assertEqual(m["planner_cost_usd"], "1.5000")
        self.assertEqual(m["run"], "123")

    def test_a_failed_post_is_a_warning_and_never_fails_the_run(self):
        res, posts = self._run(
            {"claude": "success"},
            {"claude": transcript(1.5, model_usage={GIVEN: usage(3)})},
            stub_exit=1)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(posts), 1)
        self.assertIn("::warning::", res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
