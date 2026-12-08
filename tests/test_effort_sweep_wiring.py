"""The effort sweep starts: six workflows pass each run's card to the selector,
and the sweep's 21-day window is declared (DRE-9758, epic DRE-9621).

DRE-9757 built the mechanism: `model_fallback.py select … --card <DRE-N>`
reads `config/effort-sweep.json` (`scripts/effort_sweep.py`) and, inside the
declared window, runs a swept cohort's card at the declared level on the
`swept` arm. This card wires it in and declares the window. What this file
pins:

* the six `Select model` steps whose runs land on a card — agent-task.yml,
  agent-fix.yml, medic.yml (`diagnose`), verify.yml, proof-task.yml and
  qa-review.yml (the critic) — each carry an `EFFORT_SWEEP_CARD` env entry
  and pass `--card` from it, built as
  `EFFORT_SWEEP_ARG="${EFFORT_SWEEP_CARD:+--card $EFFORT_SWEEP_CARD}"`
  and passed unquoted beside `--effort-file`; no other `select` call in
  `.github/workflows/` passes `--card`; verify.yml's and qa-review.yml's
  `CARD` entry, which `--built-on` reads, is unchanged. The name is not
  reconcile.yml's `SWEEP_CARD`, the sweep-scope input that
  tests/test_reconcile_workflow_spend_and_scope.py reserves;
* a shadow run passes no card: verify.yml's, proof-task.yml's and
  qa-review.yml's `EFFORT_SWEEP_CARD` renders empty under `inputs.shadow`
  and as the card on a live run, and each of the six `run:` blocks, run
  under bash with `model_fallback.py` replaced by a stub that logs its
  arguments, calls `select` with no `--card` when `EFFORT_SWEEP_CARD` is
  empty and with `--card <the card>` when it is set;
* the medic's `EFFORT_SWEEP_CARD` is the card the failed run names, read
  from the `target` step that runs before `Select model` in the `diagnose`
  job;
* `config/effort-sweep.json`, loaded through `effort_sweep.load()` (so through
  `effort_sweep.SWEEP_PATH`), passes its checks, names exactly the four
  cohorts, spans 21 days inclusive and opens no earlier than 2026-12-22 — the
  day after DRE-9774's early-stop count closes its window;
* `docs/effort-sweep.md` says what the sweep is and how it ends.

Run: python3 -m pytest tests/test_effort_sweep_wiring.py -v
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from datetime import date, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
WORKFLOWS = ROOT / ".github" / "workflows"
SWEEP_JSON = ROOT / "config" / "effort-sweep.json"
SWEEP_DOC = ROOT / "docs" / "effort-sweep.md"

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(TESTS))

import effort_sweep  # noqa: E402
import test_qa_review_shadow as qa  # noqa: E402

CARD = "DRE-4242"
SWEEP_ARG_LINE = 'EFFORT_SWEEP_ARG="${EFFORT_SWEEP_CARD:+--card $EFFORT_SWEEP_CARD}"'
SELECT_TAIL = '--effort-file "$EFFORT_FILE" $EFFORT_SWEEP_ARG)'
CARD_ENTRY = "${{ steps.pr.outputs.card }}"
MEDIC_SWEEP_CARD = ("${{ steps.target.outputs.kind == 'card' && "
                    "steps.target.outputs.target || '' }}")

# workflow file → (job, the `select` call's role argument, EFFORT_SWEEP_CARD).
SIX = {
    "agent-task.yml": (None, '"$ROLE"', "${{ github.event.client_payload.identifier }}"),
    "agent-fix.yml": (None, "fixer", CARD_ENTRY),
    "medic.yml": ("diagnose", "medic", MEDIC_SWEEP_CARD),
    "verify.yml": (None, "verifier", "${{ !inputs.shadow && steps.pr.outputs.card || '' }}"),
    "proof-task.yml": (None, "proof",
                       "${{ !inputs.shadow && github.event.client_payload.identifier || '' }}"),
    "qa-review.yml": (None, "critic", "${{ !inputs.shadow && steps.pr.outputs.card || '' }}"),
}
SHADOWED = ("verify.yml", "proof-task.yml", "qa-review.yml")

_SELECT = re.compile(r"model_fallback\.py select ")


def _doc(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _joined(run: str) -> list[str]:
    """`run:` with backslash continuations joined, one command per line."""
    return run.replace("\\\n", " ").splitlines()


def _select_calls(run: str) -> list[str]:
    return [ln for ln in _joined(run) if _SELECT.search(ln)]


def _model_step(name: str) -> tuple[str, dict]:
    """The job and the `Select model` step of `name` that runs `select <role>`."""
    job_want, role, _ = SIX[name]
    found = []
    for job_id, job in _doc(name)["jobs"].items():
        if job_want and job_id != job_want:
            continue
        for step in job.get("steps", []):
            run = step.get("run") or ""
            if step.get("name") == "Select model" and any(
                    f"model_fallback.py select {role} " in c for c in _select_calls(run)):
                found.append((job_id, step))
    assert len(found) == 1, f"{name}: {len(found)} Select model steps run select {role}"
    return found[0]


# --------------------------------------------------------------------------- #
# 1. The six steps pass `--card` from `EFFORT_SWEEP_CARD`                      #
# --------------------------------------------------------------------------- #

class SixStepsTest(unittest.TestCase):
    def test_each_step_carries_its_sweep_card_entry(self):
        for name, (_, _, expr) in SIX.items():
            with self.subTest(workflow=name):
                _, step = _model_step(name)
                self.assertEqual(expr, step["env"].get("EFFORT_SWEEP_CARD"))

    def test_each_select_call_passes_card_from_sweep_card(self):
        for name in SIX:
            with self.subTest(workflow=name):
                _, step = _model_step(name)
                run = step["run"]
                lines = [ln.strip() for ln in run.splitlines()]
                self.assertEqual(1, lines.count(SWEEP_ARG_LINE), run)
                calls = _select_calls(run)
                self.assertEqual(1, len(calls), calls)
                self.assertTrue(calls[0].rstrip().endswith(SELECT_TAIL), calls[0])
                self.assertLess(lines.index(SWEEP_ARG_LINE),
                                next(i for i, ln in enumerate(lines) if _SELECT.search(ln)))

    def test_no_other_select_call_passes_card(self):
        sweeping = []
        for path in sorted(WORKFLOWS.glob("*.yml")):
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
            for job_id, job in (doc.get("jobs") or {}).items():
                for step in job.get("steps", []) or []:
                    run = step.get("run") or ""
                    calls = _select_calls(run)
                    if not calls:
                        continue
                    if any("--card" in c or "SWEEP" in c for c in calls) \
                            or "EFFORT_SWEEP_CARD" in (step.get("env") or {}):
                        sweeping.append((path.name, job_id, step.get("name")))
        expected = sorted((name, _model_step(name)[0], "Select model") for name in SIX)
        self.assertEqual(expected, sorted(sweeping))

    def test_the_card_entry_built_on_reads_is_unchanged(self):
        for name in ("verify.yml", "qa-review.yml"):
            with self.subTest(workflow=name):
                _, step = _model_step(name)
                self.assertEqual(CARD_ENTRY, step["env"]["CARD"])
                self.assertIn('if [ -n "$CARD" ]', step["run"])

    def test_the_held_and_cardless_steps_are_untouched(self):
        """The planner's, the plan critics' and the groomer's verifier's
        `select` calls pass no card."""
        for name, role in (("plan.yml", "planner"), ("plan.yml", "plan-critic-pre"),
                           ("plan.yml", "plan-critic-post"), ("groomer.yml", "verifier")):
            text = (WORKFLOWS / name).read_text(encoding="utf-8")
            calls = [c for c in _select_calls(text) if f"select {role} " in c]
            with self.subTest(workflow=name, role=role):
                self.assertTrue(calls)
                for c in calls:
                    self.assertNotIn("--card", c)
                    self.assertNotIn("SWEEP", c)


# --------------------------------------------------------------------------- #
# 2. The medic's card                                                          #
# --------------------------------------------------------------------------- #

class MedicTest(unittest.TestCase):
    def test_the_diagnose_steps_sweep_card_is_the_target_card(self):
        steps = _doc("medic.yml")["jobs"]["diagnose"]["steps"]
        model = next(s for s in steps if s.get("name") == "Select model")
        self.assertEqual(MEDIC_SWEEP_CARD, model["env"]["EFFORT_SWEEP_CARD"])
        ids = [s.get("id") for s in steps]
        self.assertIn("target", ids)
        self.assertLess(ids.index("target"), steps.index(model))
        target = steps[ids.index("target")]
        self.assertEqual("Resolve the card the diagnosis goes to", target["name"])
        self.assertIn("medic_retry.py diagnosis-target", target["run"])

    def test_only_a_card_target_passes_a_card(self):
        for kind, want in (("card", CARD), ("repair-card", ""), ("notice", ""),
                           ("unknown", ""), ("", "")):
            with self.subTest(kind=kind):
                known = {"steps.target.outputs.kind": kind,
                         "steps.target.outputs.target": CARD}
                self.assertEqual(want, qa._render(MEDIC_SWEEP_CARD, known))


# --------------------------------------------------------------------------- #
# 3. A shadow run passes no card — the expression, then the block run          #
# --------------------------------------------------------------------------- #

STUB = textwrap.dedent("""\
    #!/usr/bin/env python3
    # A pipeline script stand-in: logs its arguments, answers like the real one.
    import json, os, sys
    name = os.path.basename(__file__)
    args = sys.argv[1:]
    with open(os.environ["STUB_LOG"], "a") as log:
        log.write(json.dumps([name, *args]) + "\\n")
    if name == "card_snapshot.py":
        sys.exit(1)
    if name == "turn_budget.py":
        if "--explain-file" in args:
            open(args[args.index("--explain-file") + 1], "w").write("turn-budget: stub")
        print("400")
        sys.exit(0)
    if args[:1] == ["select"]:
        for flag, text in (("--explain-file", "model-policy: stub"),
                           ("--effort-file", "high")):
            if flag in args:
                open(args[args.index(flag) + 1], "w").write(text)
        print("claude-stub-model")
    """)

# Expressions a block reads inline, rendered as a live run would see them.
INLINE = {"steps.gate.outputs.role": "engineer",
          "github.event.client_payload.identifier": CARD}


def _live(name: str, card: str = CARD) -> dict:
    return {"inputs.shadow": False, "steps.pr.outputs.card": card,
            "github.event.client_payload.identifier": card}


def _shadow(name: str, card: str = CARD) -> dict:
    return dict(_live(name, card), **{"inputs.shadow": True})


class ShadowExpressionTest(unittest.TestCase):
    def test_a_shadow_run_renders_no_card_and_a_live_run_the_card(self):
        for name in SHADOWED:
            expr = SIX[name][2]
            with self.subTest(workflow=name):
                self.assertEqual("", qa._render(expr, _shadow(name)))
                self.assertEqual(CARD, qa._render(expr, _live(name)))

    def test_a_live_run_with_no_card_renders_nothing(self):
        for name in SHADOWED:
            with self.subTest(workflow=name):
                self.assertEqual("", qa._render(SIX[name][2], _live(name, card="")))

    def test_the_rendering_reads_the_shadow_input(self):
        """The other half: every shadowed expression reads `inputs.shadow`, and
        the three that have no shadow mode read none."""
        for name, (_, _, expr) in SIX.items():
            with self.subTest(workflow=name):
                self.assertEqual(name in SHADOWED, "inputs.shadow" in expr)


class RunBlockTest(unittest.TestCase):
    """Each step's `run:` under Actions' own `bash -eo pipefail`, from a
    throwaway product root with every pipeline script it calls stubbed."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)
        scripts = self.dir / ".bureau-pipeline" / "scripts"
        scripts.mkdir(parents=True)
        for name in ("model_fallback.py", "card_snapshot.py", "turn_budget.py"):
            (scripts / name).write_text(STUB, encoding="utf-8")
        self.runner = self.dir / "runner"
        self.runner.mkdir()
        self.log = self.dir / "stub.log"

    def tearDown(self):
        self._td.cleanup()

    def run_block(self, name: str, sweep_card: str) -> list[str]:
        """The `select` call's arguments when the block runs with
        `EFFORT_SWEEP_CARD`."""
        _, step = _model_step(name)
        for f in ("stub.log", "output", "summary"):
            (self.dir / f).write_text("", encoding="utf-8")
        script = self.dir / "step.sh"
        script.write_text(qa._render(step["run"], INLINE), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
        env.update(
            RUNNER_TEMP=str(self.runner), GITHUB_OUTPUT=str(self.dir / "output"),
            GITHUB_STEP_SUMMARY=str(self.dir / "summary"),
            GITHUB_REPOSITORY="dreadnought-foundry/portico",
            PIPELINE_DIR=str(self.dir / ".bureau-pipeline"), STUB_LOG=str(self.log),
            CARD=CARD, MODE="fix", PR="4903", EFFORT_SWEEP_CARD=sweep_card)
        proc = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],
                              cwd=self.dir, capture_output=True, text=True, env=env,
                              timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        # agent-fix.yml writes `model_arg=--model <id>`, the rest `model=<id>`.
        self.assertRegex((self.dir / "output").read_text(encoding="utf-8"),
                         r"(?m)^model(?:=|_arg=--model )claude-stub-model$")
        calls = [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]
        selects = [c for c in calls if c[:2] == ["model_fallback.py", "select"]]
        self.assertEqual(1, len(selects), calls)
        return selects[0][2:]

    def test_a_shadow_run_calls_select_with_no_card_and_a_live_run_with_it(self):
        for name in SHADOWED:
            expr = SIX[name][2]
            for label, known, want in (("shadow", _shadow(name), None),
                                       ("live", _live(name), CARD)):
                with self.subTest(workflow=name, run=label):
                    args = self.run_block(name, qa._render(expr, known))
                    if want is None:
                        self.assertNotIn("--card", args)
                    else:
                        self.assertEqual(1, args.count("--card"), args)
                        self.assertEqual(want, args[args.index("--card") + 1])

    def test_every_step_passes_card_only_when_sweep_card_is_set(self):
        for name in SIX:
            role = SIX[name][1].strip('"').replace("$ROLE", "engineer")
            with self.subTest(workflow=name, sweep_card="empty"):
                args = self.run_block(name, "")
                self.assertEqual(role, args[0])
                self.assertNotIn("--card", args)
                self.assertIn("--effort-file", args)
            with self.subTest(workflow=name, sweep_card=CARD):
                args = self.run_block(name, CARD)
                self.assertEqual(role, args[0])
                self.assertEqual(["--card", CARD], args[-2:])
                self.assertIn("--effort-file", args)


# --------------------------------------------------------------------------- #
# 4. The declaration                                                           #
# --------------------------------------------------------------------------- #

EARLIEST_FROM = date(2026, 12, 22)  # the day after DRE-9774's count closes


class DeclarationTest(unittest.TestCase):
    def setUp(self):
        self.doc = effort_sweep.load()

    def test_it_is_the_file_at_the_sweep_path(self):
        self.assertEqual(SWEEP_JSON.resolve(), effort_sweep.SWEEP_PATH)
        self.assertIsNotNone(self.doc, "config/effort-sweep.json is missing")
        self.assertEqual(json.loads(SWEEP_JSON.read_text(encoding="utf-8")), self.doc)

    def test_it_passes_its_checks(self):
        self.assertEqual([], effort_sweep.declaration_errors(self.doc))

    def test_its_shape_is_the_contracts(self):
        self.assertEqual(["level", "cohorts", "from", "until"], list(self.doc))
        self.assertEqual("medium", self.doc["level"])
        self.assertEqual(["workhorse", "proof", "medic", "verifier"], self.doc["cohorts"])

    def test_it_spans_21_days_both_ends_inclusive(self):
        start = date.fromisoformat(self.doc["from"])
        end = date.fromisoformat(self.doc["until"])
        self.assertEqual(timedelta(days=20), end - start)
        days = [d for d in (start + timedelta(n) for n in range(-1, 23))
                if effort_sweep.in_window(self.doc, d)]
        self.assertEqual(21, len(days))
        self.assertEqual((start, end), (days[0], days[-1]))

    def test_it_never_opens_before_the_early_stop_count_closes(self):
        self.assertGreaterEqual(date.fromisoformat(self.doc["from"]), EARLIEST_FROM)

    def test_no_held_role_is_a_cohort(self):
        for name in self.doc["cohorts"]:
            self.assertNotIn(name, effort_sweep.COHORT_ROLES_REFUSED)
            self.assertNotIn(name, effort_sweep.COHORT_GROUPS_REFUSED)


# --------------------------------------------------------------------------- #
# 5. The note                                                                  #
# --------------------------------------------------------------------------- #

class DocTest(unittest.TestCase):
    def setUp(self):
        self.text = SWEEP_DOC.read_text(encoding="utf-8")
        self.flat = " ".join(self.text.split())
        self.doc = json.loads(SWEEP_JSON.read_text(encoding="utf-8"))

    def test_it_names_the_window_and_counts_from_from(self):
        self.assertIn(self.doc["from"], self.text)
        self.assertIn(self.doc["until"], self.text)
        self.assertIn("21 days", self.flat)
        self.assertIn("three days", self.flat)

    def test_it_says_why_from_is_never_before_the_22nd(self):
        for word in ("2026-12-22", "DRE-9774", "DRE-9619", "2026-12-08", "2026-12-21"):
            self.assertIn(word, self.text)

    def test_it_names_the_cohorts_and_the_never_swept(self):
        for word in ("`workhorse`", "`proof`", "`medic`", "`verifier`",
                     "planner", "critic", "plan critics", "shadow", "epic"):
            self.assertIn(word, self.flat)

    def test_it_says_how_it_ends(self):
        for word in ("window=closed", "`until`", "yesterday", "census", "late",
                     "`stable`"):
            self.assertIn(word, self.flat)


if __name__ == "__main__":
    unittest.main()
