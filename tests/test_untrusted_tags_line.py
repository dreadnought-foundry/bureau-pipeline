"""Every model selection made for a card says whether the untrusted-text tags
were on for that run (DRE-9930, epic DRE-9851).

What this pins shut
-------------------
`model_fallback.py select … --card <DRE-N>` runs in the `Select model` step of
every workflow a card passes through. On each such run it prints one stderr
line, `untrusted-tags: card=<DRE-N> state=<on|off>`, as the LAST line `select`
prints. The census card of the same epic reads that line out of the job logs
with the contract's regex, so its shape and its place are a contract:

  * after `effort-level:`, and after `effort-sweep:` when that prints;
  * printed with or without `--effort-file`, and never without `--card`;
  * selection never fails on the switch — a bad `UNTRUSTED_TAGS_FORCE` names
    itself once as a `::warning::` and prints no line, and a copy of
    `model_fallback.py` alone (the console's) prints nothing at all;
  * stdout, the effort file and every other stderr line are the same whether
    the tags are on or off.

The CLI runs the way the workflows run it: from a throwaway product root,
through `.bureau-pipeline/scripts/model_fallback.py`.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import model_fallback as mf  # noqa: E402

# The contract's regex, word for word (shared with the census card).
CONTRACT = re.compile(
    r"^untrusted-tags: card=(?P<card>[A-Z][A-Z0-9]*-\d+) state=(?P<state>on|off)$")
TAG = "untrusted-tags:"
WARNING = "::warning::model_fallback: no untrusted-tags line"
FORCE = "UNTRUSTED_TAGS_FORCE"
BUILDER = "engineer"


def _env(force=None) -> dict:
    """No home named, every model up without a network call, and the switch
    forced as `force` says (unset when None)."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE", FORCE)}
    env["BUREAU_FAKE_AVAILABLE"] = json.dumps({})
    if force is not None:
        env[FORCE] = force
    return env


def product_layout(dest: Path) -> Path:
    """A throwaway product repo with bureau-pipeline's `scripts/` and
    `config/` under `.bureau-pipeline/`, no sweep declared, and the switch
    off as it is today."""
    pipeline = dest / ".bureau-pipeline"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "scripts", pipeline / "scripts", ignore=ignore)
    shutil.copytree(ROOT / "config", pipeline / "config", ignore=ignore)
    for name in ("effort-sweep.json", "planner-sweep.json"):
        (pipeline / "config" / name).unlink(missing_ok=True)
    (pipeline / "config" / "untrusted-tags.json").write_text('{"from": null}')
    (dest / "config").mkdir(parents=True, exist_ok=True)
    return dest


class Run:
    def __init__(self, proc, effort):
        self.code = proc.returncode
        self.stdout = proc.stdout
        self.stderr = proc.stderr
        self.err = proc.stderr.splitlines()
        self.effort = effort

    def lines(self, prefix: str) -> list:
        return [ln for ln in self.err if ln.startswith(prefix)]


def select(product: Path, *flags, agent=BUILDER, effort=True, force=None,
           script=".bureau-pipeline/scripts/model_fallback.py") -> Run:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "effort.txt"
        cmd = [sys.executable, script, "select", agent]
        if effort:
            cmd += ["--effort-file", str(path)]
        cmd += list(flags)
        proc = subprocess.run(cmd, cwd=product, capture_output=True, text=True,
                              env=_env(force), timeout=120)
        written = path.read_text() if effort and path.exists() else None
        return Run(proc, written)


class UntrustedTagsLineTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.product = product_layout(Path(cls._tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_the_constant_spells_the_tag(self):
        self.assertEqual(mf.UNTRUSTED_TAGS_TAG, "untrusted-tags:")

    def test_off_is_the_last_line_after_effort_level(self):
        run = select(self.product, "--card", "DRE-1", force="off")
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.err[-1], "untrusted-tags: card=DRE-1 state=off")
        self.assertTrue(CONTRACT.match(run.err[-1]))
        levels = [i for i, ln in enumerate(run.err) if ln.startswith("effort-level:")]
        self.assertEqual(len(levels), 1, run.stderr)
        self.assertLess(levels[0], len(run.err) - 1)
        self.assertEqual(len(run.lines(TAG)), 1)

    def test_on_prints_state_on(self):
        run = select(self.product, "--card", "DRE-1", force="on")
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.err[-1], "untrusted-tags: card=DRE-1 state=on")
        self.assertEqual(len(run.lines(TAG)), 1)

    def test_switch_file_decides_with_no_force(self):
        # Today's switch, `{"from": null}`, is off.
        run = select(self.product, "--card", "DRE-1")
        self.assertEqual(run.err[-1], "untrusted-tags: card=DRE-1 state=off")

    def test_the_card_is_normalized_as_the_sweep_line_normalizes_it(self):
        run = select(self.product, "--card", " dre-77 ", force="off")
        self.assertEqual(run.err[-1], "untrusted-tags: card=DRE-77 state=off")

    def test_no_card_prints_no_line(self):
        for force in ("on", "off", None):
            with self.subTest(force=force):
                run = select(self.product, force=force)
                self.assertEqual(run.code, 0, run.stderr)
                self.assertEqual(run.lines(TAG), [])
                self.assertEqual(run.lines(WARNING), [])

    def test_no_effort_file_still_prints_it_last(self):
        run = select(self.product, "--card", "DRE-1", effort=False, force="off")
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.lines("effort-level:"), [])
        self.assertEqual(run.err[-1], "untrusted-tags: card=DRE-1 state=off")

    def test_on_and_off_differ_in_that_line_alone(self):
        on = select(self.product, "--card", "DRE-1", force="on")
        off = select(self.product, "--card", "DRE-1", force="off")
        self.assertEqual(on.stdout, off.stdout)
        self.assertTrue(on.stdout.strip())
        self.assertEqual(on.effort, off.effort)
        self.assertIsNotNone(on.effort)
        self.assertEqual(on.code, off.code)
        rest = lambda run: [ln for ln in run.err if not ln.startswith(TAG)]
        self.assertEqual(rest(on), rest(off))
        self.assertEqual(on.err[:-1], off.err[:-1])

    def test_on_and_off_match_a_run_without_the_line(self):
        # Selection is what it would have been without the switch: with the
        # line taken off, a --card run says what an unforced run says.
        for force in ("on", "off"):
            with self.subTest(force=force):
                got = select(self.product, "--card", "DRE-1", force=force)
                bad = select(self.product, "--card", "DRE-1", force="maybe")
                self.assertEqual(got.stdout, bad.stdout)
                self.assertEqual(got.effort, bad.effort)
                self.assertEqual(got.err[:-1],
                                 [ln for ln in bad.err if not ln.startswith(WARNING)])

    def test_effort_sweep_line_comes_before_it(self):
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date()
        decl = {"level": "medium",
                "cohorts": ["workhorse", "proof", "medic", "verifier"],
                "from": (today - timedelta(days=5)).isoformat(),
                "until": (today + timedelta(days=5)).isoformat()}
        with tempfile.TemporaryDirectory() as tmp:
            product = product_layout(Path(tmp))
            (product / ".bureau-pipeline" / "config" / "effort-sweep.json").write_text(
                json.dumps(decl))
            run = select(product, "--card", "DRE-1", force="off")
            self.assertEqual(run.code, 0, run.stderr)
            sweeps = [i for i, ln in enumerate(run.err) if ln.startswith("effort-sweep:")]
            self.assertEqual(len(sweeps), 1, run.stderr)
            self.assertEqual(run.err[-1], "untrusted-tags: card=DRE-1 state=off")
            self.assertLess(sweeps[0], len(run.err) - 1)

    def test_a_bad_force_warns_once_and_selects_as_unset(self):
        bad = select(self.product, "--card", "DRE-1", force="maybe")
        unset = select(self.product, "--card", "DRE-1")
        self.assertEqual(bad.code, 0, bad.stderr)
        self.assertEqual(bad.stdout, unset.stdout)
        self.assertEqual(bad.effort, unset.effort)
        self.assertEqual(len(bad.lines(WARNING)), 1, bad.stderr)
        self.assertIn("UNTRUSTED_TAGS_FORCE", bad.lines(WARNING)[0])
        self.assertEqual(bad.lines(TAG), [])

    def test_a_malformed_switch_file_warns_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            product = product_layout(Path(tmp))
            (product / ".bureau-pipeline" / "config" / "untrusted-tags.json").write_text(
                '{"from": "soon"}')
            run = select(product, "--card", "DRE-1")
            self.assertEqual(run.code, 0, run.stderr)
            self.assertTrue(run.stdout.strip())
            self.assertEqual(len(run.lines(WARNING)), 1, run.stderr)
            self.assertEqual(run.lines(TAG), [])

    def test_a_copy_alone_prints_nothing_about_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(ROOT / "scripts" / "model_fallback.py", Path(tmp) / "model_fallback.py")
            for force in ("on", "maybe"):
                with self.subTest(force=force):
                    run = select(Path(tmp), "--card", "DRE-1", force=force,
                                 script="model_fallback.py")
                    self.assertEqual(run.code, 0, run.stderr)
                    self.assertTrue(run.stdout.strip())
                    self.assertEqual(run.lines(TAG), [])
                    self.assertEqual([ln for ln in run.err if "untrusted-tags" in ln], [])

    def test_the_check_line_never_matches_the_contract(self):
        self.assertIsNone(CONTRACT.match("untrusted-tags-check: card=DRE-1 state=on"))


class ProofReachDeclarationTest(unittest.TestCase):

    def test_proof_reach_declares_the_line(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
        entries = [e for e in doc["log_lines"] if e["tag"] == "untrusted-tags:"]
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["printed_by"], "scripts/model_fallback.py")
        self.assertEqual(entry["constant"], "UNTRUSTED_TAGS_TAG")
        for word in ("--card", "Select model", "untrusted-tags: card=<DRE-N> state=<on|off>"):
            self.assertIn(word, entry["when"])

    def test_usage_names_the_line(self):
        self.assertIn("untrusted-tags:", mf.main.__doc__)


if __name__ == "__main__":
    unittest.main()
