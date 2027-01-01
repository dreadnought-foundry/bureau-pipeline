"""The planner sweep is ready to start: plan.yml's `Select model` step passes
each epic to the selector, and one file starts it (DRE-9859, epic DRE-9622).

DRE-9856 built the mechanism: `model_fallback.py select planner --epic <DRE-N>`
reads `config/planner-sweep.json` (`scripts/planner_sweep.py`) and, inside the
declared window, plans the epic on its arm. What this file pins:

* `config/planner-sweep.json`, from the day somebody adds it, loads with no
  refusal, names the contract's model and arms and spans at most 28 days. Until
  then nothing is swept. "At most", because the documented early stop is one
  line in that file, and every stop it allows passes;
* both `select planner` calls in `Select model` pass `--epic "$EPIC"` on the
  epic route and on no other, no `select` call in plan.yml passes `--card`, and
  no other one passes `--epic`;
* the four planner cap steps hand `planner_capacity.py decide` the fallback
  file `Select model` writes, and no other step names that file;
* the step, run whole with the real selector on a day inside the window, plans
  a Fable-arm epic on Claude Fable 5.2 at its level and a held one as today,
  and a one-off or a roll-up exactly as today;
* `docs/planner-sweep.md` says what the sweep is, its edges and how it ends.

Run: python3 -m pytest tests/test_planner_sweep_wiring.py -v
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import planner_sweep  # noqa: E402
from test_planner_sweep import epic_on, product_layout, write_declaration  # noqa: E402

PLAN = ROOT / ".github" / "workflows" / "plan.yml"
SWEEP_JSON = ROOT / "config" / "planner-sweep.json"
SWEEP_DOC = ROOT / "docs" / "planner-sweep.md"

MODEL = "claude-fable-5-2"
ARMS = ["held", "medium", "high", "xhigh"]
KEYS = ["model", "arms", "from", "until"]

# The test's own window. The real one is written when the sweep is started, so
# no date of it stands here or in the note.
EXAMPLE_FROM = date(2031, 3, 3)
EXAMPLE_UNTIL = date(2031, 3, 30)
MAX_DAYS = 28  # both ends included

FALLBACK_NAME = "model-fallback.txt"
FALLBACK_FLAG = '--fallback-file "$RUNNER_TEMP/model-fallback.txt"'
CAPS = ("plan_cap", "replan_cap", "postreplan_cap", "rollup_cap")
IDENTIFIER = "${{ github.event.client_payload.identifier }}"

_SELECT = re.compile(r"model_fallback\.py select ")


def _steps() -> list[dict]:
    doc = yaml.safe_load(PLAN.read_text(encoding="utf-8"))
    return [s for job in doc["jobs"].values() for s in job.get("steps") or []]


STEPS = _steps()


def _step(step_id: str) -> dict:
    found = [s for s in STEPS if s.get("id") == step_id]
    assert len(found) == 1, f"plan.yml: {len(found)} steps have id {step_id!r}"
    return found[0]


def _calls(run: str, pattern) -> list[str]:
    """The commands in `run:` matching `pattern`, continuations joined."""
    return [ln for ln in run.replace("\\\n", " ").splitlines() if re.search(pattern, ln)]


# --------------------------------------------------------------------------- #
# 1. The declaration                                                           #
# --------------------------------------------------------------------------- #

def file_errors(path: Path) -> list[str]:
    """Every way the file at `path` breaks the card's rules. No file breaks
    none: that is the sweep before somebody starts it."""
    try:
        doc = planner_sweep.load(path)
    except planner_sweep.DeclarationError as exc:  # a window over MAX_DAYS too
        return [str(exc)]
    if doc is None:
        return []
    errors = []
    if list(doc) != KEYS or doc["model"] != MODEL or doc["arms"] != ARMS:
        errors.append(f"is not {KEYS} with {MODEL} and {ARMS}")
    if len(path.read_text(encoding="utf-8").splitlines()) != 1:
        errors.append("is not one line")
    return errors


def declared() -> dict:
    """A declaration as the note says to write it, opening on EXAMPLE_FROM."""
    return {"model": MODEL, "arms": list(ARMS), "from": EXAMPLE_FROM.isoformat(),
            "until": EXAMPLE_UNTIL.isoformat()}


def early_stop(doc, yesterday: date) -> dict:
    stopped = dict(doc, until=yesterday.isoformat())
    if yesterday < date.fromisoformat(doc["from"]):
        stopped["from"] = yesterday.isoformat()
    return stopped


class DeclarationTest(unittest.TestCase):
    """The file starts the sweep, and adding it is a change of its own: these
    checks hold it from the day it arrives, and pass while there is none."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "planner-sweep.json"

    def errors(self, doc, **dumps) -> list[str]:
        self.path.write_text(json.dumps(doc, **dumps) + "\n", encoding="utf-8")
        return file_errors(self.path)

    def test_this_repositorys_file_keeps_the_rules_or_is_not_there(self):
        self.assertEqual(SWEEP_JSON.resolve(), planner_sweep.SWEEP_PATH)
        self.assertEqual([], file_errors(SWEEP_JSON))

    def test_no_file_is_no_sweep(self):
        self.assertIsNone(planner_sweep.load(self.path))
        self.assertEqual([], file_errors(self.path))

    def test_the_declaration_the_note_shows_keeps_the_rules(self):
        self.assertEqual([], self.errors(declared()))
        self.assertEqual(MAX_DAYS, (EXAMPLE_UNTIL - EXAMPLE_FROM).days + 1)

    def test_the_checks_bite(self):
        for name, doc, dumps in (
                ("29 days", dict(declared(), until=str(EXAMPLE_UNTIL + timedelta(days=1))), {}),
                ("another model", dict(declared(), model="claude-opus-5-5"), {}),
                ("fewer arms", dict(declared(), arms=ARMS[:3]), {}),
                ("several lines", declared(), {"indent": 2})):
            with self.subTest(name):
                self.assertEqual(1, len(self.errors(doc, **dumps)))

    def test_every_stop_the_note_allows_passes(self):
        """Before the window opens, on its first day, part way, on its last."""
        for days in (-3, -1, 0, 13, MAX_DAYS - 2):
            yesterday = EXAMPLE_FROM + timedelta(days=days)
            stopped = early_stop(declared(), yesterday)
            with self.subTest(yesterday=yesterday.isoformat()):
                self.assertEqual([], self.errors(stopped))
                self.assertFalse(
                    planner_sweep.in_window(stopped, yesterday + timedelta(days=1)))


# --------------------------------------------------------------------------- #
# 2. plan.yml, read                                                            #
# --------------------------------------------------------------------------- #

class SelectWiringTest(unittest.TestCase):
    def test_epic_and_route_come_through_env(self):
        env = _step("model")["env"]
        self.assertEqual(IDENTIFIER, env.get("EPIC"))
        self.assertEqual("${{ steps.shape.outputs.route }}", env.get("ROUTE"))

    def test_both_planner_calls_take_the_epic_only_on_the_epic_route(self):
        run = _step("model")["run"]
        calls = _calls(run, _SELECT)
        self.assertEqual(2, len(calls), calls)
        for call in calls:
            self.assertIn("select planner ", call)
            self.assertIn('"${EPIC_ARG[@]}"', call)
        lines = [ln.strip() for ln in run.splitlines()]
        guard = 'if [ "$ROUTE" = "epic" ]; then EPIC_ARG=(--epic "$EPIC"); fi'
        self.assertEqual(1, lines.count("EPIC_ARG=()"), run)
        self.assertEqual(1, lines.count(guard), run)
        self.assertLess(lines.index("EPIC_ARG=()"), lines.index(guard))
        self.assertLess(lines.index(guard),
                        next(i for i, ln in enumerate(lines) if _SELECT.search(ln)))
        # Nothing else sets it.
        self.assertEqual(2, len(re.findall(r"EPIC_ARG\+?=", run)), run)

    def test_no_select_call_passes_card_and_no_other_passes_epic(self):
        seen = 0
        for step in STEPS:
            for call in _calls(step.get("run") or "", _SELECT):
                seen += 1
                with self.subTest(step=step.get("name"), call=call):
                    self.assertNotIn("--card", call)
                    if step.get("id") != "model":
                        self.assertNotIn("--epic", call)
                        self.assertNotIn("EPIC", call)
        self.assertGreater(seen, 2)


class CapWiringTest(unittest.TestCase):
    def test_each_cap_step_hands_decide_the_fallback_file(self):
        for step_id in CAPS:
            with self.subTest(step=step_id):
                calls = _calls(_step(step_id)["run"], r"planner_capacity\.py decide ")
                self.assertEqual(1, len(calls), calls)
                self.assertIn(FALLBACK_FLAG, calls[0])

    def test_no_other_decide_call_is_left_out(self):
        deciding = [s.get("id") for s in STEPS
                    if _calls(s.get("run") or "", r"planner_capacity\.py decide ")]
        self.assertEqual(sorted(CAPS), sorted(deciding))

    def test_only_select_model_writes_that_file(self):
        naming = [s.get("id") for s in STEPS if FALLBACK_NAME in json.dumps(s)]
        self.assertEqual(sorted(("model", *CAPS)), sorted(naming))
        run = _step("model")["run"]
        self.assertIn('FALLBACK_FILE="$RUNNER_TEMP/model-fallback.txt"', run)
        for call in _calls(run, _SELECT):
            self.assertIn('--fallback-file "$FALLBACK_FILE"', call)
        for step_id in CAPS:  # read once, as decide's flag, and never written
            self.assertEqual(1, _step(step_id)["run"].count(FALLBACK_NAME))


# --------------------------------------------------------------------------- #
# 3. The steps, run                                                            #
# --------------------------------------------------------------------------- #

# `linear_ops.py count-comments`: how many deaths the thread shows for the
# model named in $STUB_DIED_ON.
STUB_LINEAR_OPS = """\
import os, sys
assert sys.argv[1] == "count-comments", sys.argv
died = os.environ.get("STUB_DIED_ON")
print(1 if died and sys.argv[3] == "model-error: " + died else 0)
"""

REFUSAL = [{"type": "result", "subtype": "success", "is_error": True, "num_turns": 1,
            "total_cost_usd": 0,
            "result": "You've hit your monthly spend limit"}]


class RunTest(unittest.TestCase):
    """`Select model` under Actions' own `bash -eo pipefail`, from a throwaway
    product root, with the real selector, the declared window in place and
    today's date set inside it."""

    TODAY = EXAMPLE_FROM + timedelta(days=10)

    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._td.cleanup)
        cls.tmp = Path(cls._td.name)
        cls.product = product_layout(cls.tmp / "product")
        scripts = cls.product / ".bureau-pipeline" / "scripts"
        (scripts / "linear_ops.py").write_text(STUB_LINEAR_OPS, encoding="utf-8")
        # The one calendar both sweeps read, stopped on TODAY.
        with open(scripts / "effort_sweep.py", "a", encoding="utf-8") as fh:
            fh.write(f"\n\ndef today(now=None):\n    return date({cls.TODAY.year}, "
                     f"{cls.TODAY.month}, {cls.TODAY.day})\n")

    def setUp(self):
        write_declaration(self.product, declared())

    def bash(self, step_id: str, **env_extra):
        run = _step(step_id)["run"].replace(IDENTIFIER, env_extra.get("EPIC", "DRE-1"))
        self.assertNotIn("${{", run)
        out = self.tmp / "output"
        out.write_text("", encoding="utf-8")
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("GITHUB_", "BUREAU_MODEL_HOME"))}
        env.update(RUNNER_TEMP=str(self.tmp), GITHUB_OUTPUT=str(out),
                   GITHUB_STEP_SUMMARY=str(self.tmp / "summary"),
                   GITHUB_REPOSITORY="dreadnought-foundry/bureau-pipeline",
                   BUREAU_FAKE_AVAILABLE="{}", **env_extra)
        proc = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
                              cwd=self.product, env=env, capture_output=True, text=True,
                              timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        outputs = dict(ln.split("=", 1) for ln in out.read_text().splitlines() if "=" in ln)
        return outputs, proc.stderr

    def select(self, epic: str, route: str, died_on: str = ""):
        """`(step outputs, effort file, fallback file, sweep lines)`."""
        for name in ("model-effort.txt", FALLBACK_NAME):
            (self.tmp / name).unlink(missing_ok=True)
        outputs, stderr = self.bash("model", EPIC=epic, ROUTE=route, STUB_DIED_ON=died_on)
        lines = [ln for ln in stderr.splitlines() if ln.startswith(planner_sweep.TAG)]
        return (outputs, (self.tmp / "model-effort.txt").read_text().strip(),
                (self.tmp / FALLBACK_NAME).read_text().strip(), lines)

    def today(self, epic: str, died_on: str = ""):
        """The same step with no declaration: what every plan gets today."""
        write_declaration(self.product, None)
        try:
            got = self.select(epic, "epic", died_on)
        finally:
            write_declaration(self.product, declared())
        self.assertEqual([], got[3])
        return got

    def test_a_fable_arm_plans_on_fable_at_its_level(self):
        for level in ("medium", "high", "xhigh"):
            epic = epic_on(level)
            with self.subTest(arm=level, epic=epic):
                today = self.today(epic)
                outputs, effort, fallback, lines = self.select(epic, "epic")
                self.assertNotEqual(MODEL, today[0]["model"])
                self.assertEqual(MODEL, outputs["model"])
                self.assertEqual(level, effort)
                self.assertEqual(f"--effort {level}", outputs["effort_arg"])
                self.assertEqual(today[0]["model"], fallback)
                self.assertEqual(1, len(lines), lines)
                self.assertIn(f"epic={epic} arm={level} ", lines[0])

    def test_the_held_arm_plans_exactly_as_today(self):
        epic = epic_on("held")
        today = self.today(epic)
        outputs, effort, fallback, lines = self.select(epic, "epic")
        self.assertEqual(today[1:3], (effort, fallback))
        for key in ("model", "effort_arg", "fallback_arg"):
            self.assertEqual(today[0][key], outputs[key])
        self.assertEqual(1, len(lines), lines)
        self.assertIn(f"epic={epic} arm=held ", lines[0])

    def test_every_other_route_plans_exactly_as_today(self):
        epic = epic_on("xhigh")
        today = self.today(epic)
        for route in ("one-off", "roll-up", ""):
            with self.subTest(route=route):
                self.assertEqual(today, self.select(epic, route))

    def test_after_a_death_the_second_call_passes_the_epic_too(self):
        """Fable died on the last attempt: the second call avoids it, so the
        run is today's, and its line still names the epic's arm."""
        epic = epic_on("medium")
        today = self.today(epic)
        outputs, effort, fallback, lines = self.select(epic, "epic", died_on=MODEL)
        self.assertEqual((today[0]["model"], *today[1:3]),
                         (outputs["model"], effort, fallback))
        self.assertEqual(2, len(lines), lines)
        self.assertIn(f"epic={epic} arm=medium ", lines[1])
        self.assertIn(f" model={today[0]['model']} ", lines[1])
        # Off the epic route the second call passes no epic either.
        *_, off = self.select(epic, "one-off", died_on=today[0]["model"])
        self.assertEqual([], off)

    def test_a_refusal_on_a_fable_arm_retries_on_todays_planner(self):
        """Under the defaults in the code, where Fable 5.2 is on no rung."""
        epic = epic_on("medium")
        today = self.today(epic)
        self.select(epic, "epic")
        record = self.tmp / "refusal.json"
        record.write_text(json.dumps(REFUSAL), encoding="utf-8")
        for step_id in CAPS:
            with self.subTest(step=step_id):
                outputs, _ = self.bash(step_id, EXEC_FILE=str(record), MODEL=MODEL)
                self.assertEqual("true", outputs["retry"])
                self.assertEqual(today[0]["model"], outputs["model"])
                self.assertEqual(today[0]["effort_arg"], outputs["effort_arg"])


# --------------------------------------------------------------------------- #
# 4. The note                                                                  #
# --------------------------------------------------------------------------- #

class DocTest(unittest.TestCase):
    def setUp(self):
        self.flat = " ".join(SWEEP_DOC.read_text(encoding="utf-8").split())

    def has(self, *words):
        for word in words:
            with self.subTest(word=word):
                self.assertIn(word, self.flat)

    def test_what_it_is_and_why(self):
        self.has("DRE-9622", "Claude Fable 5.2", "swept fresh", "carried over from Opus 5.5")

    def test_the_window_and_the_arms(self):
        self.has("28 days", "`held`", "`medium`", "`high`", "`xhigh`")

    def test_how_it_starts(self):
        """A named event starts it, never a date written here beforehand."""
        self.has("starts when somebody adds `config/planner-sweep.json`",
                 "Until then nothing is swept",
                 "the day the planner is running on real cards again",
                 "`from` plus 27 days")
        self.assertEqual([], re.findall(r"\b20\d\d-\d\d-\d\d\b", self.flat))

    def test_a_second_try_goes_to_todays_planner_wherever_fable_stands(self):
        self.has("is today's planner, also when Fable 5.2 is itself a rung",
                 "never names the model the run is already on")

    def test_the_exceptions_are_said(self):
        self.has("With no file, one rare case differs from before",
                 "A card sent back and read again as an epic gets an arm",
                 "refuses a window longer than 28 days",
                 "Only the tests hold it to Claude Fable 5.2 and the four arms")

    def test_what_does_not_change_and_what_is_logged(self):
        self.has("ladder and the model home are not changed", "`planner-sweep:`",
                 "`💵 planner-cost:`")

    def test_both_edges(self):
        self.has("already in review when the window opens",
                 "gets its arm on its in-window review runs",
                 "`planner-sweep-edge:` line, not on an arm",
                 "planned near `until`", "on the ladder after `until`",
                 "from its in-window runs alone")

    def test_how_it_ends(self):
        self.has("closes by itself after `until`", "sets `until` to yesterday",
                 "`from` too", "may stay after the window",
                 "prints nothing and changes nothing")


if __name__ == "__main__":
    unittest.main()
