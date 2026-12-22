"""DRE-9851 — each run says whether its tags were on, and a census reads the
epic's build pass rate and cost per finished card either side of the switch.

Two halves:

* THE LINE. `model_fallback.py select … --card <DRE-N>` prints
  `untrusted-tags: card=<DRE-N> state=<on|off>` on stderr after its
  `effort-level:` line (and after the `effort-sweep:` line while a sweep is
  declared), `state` being `untrusted_tags.active()` for that run. Without
  `--card` nothing new is printed, and every other byte of its output is what
  `main` printed before this card — compared against that commit's own file.
* THE CENSUS. `scripts/untrusted_tags_census.py count` reads those lines out
  of the six workflows' job logs, puts each card in the `before` or `after`
  arm through its FIRST Agent Task run, and prints the summary, the two arm
  lines, the effort line and one callers line per repo. `gh` is a stub
  executable answering from a JSON world (the effort census's own stub,
  imported), and Linear is a stub `linear_ops.py` that answers `state-of`.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
TESTS = ROOT / "tests"
DOC = ROOT / "docs" / "untrusted-tags-census.md"

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(TESTS))

import effort_sweep_census as esc  # noqa: E402
import proof_reach  # noqa: E402
import test_effort_sweep_census as harness  # noqa: E402

try:
    import untrusted_tags_census as census  # noqa: E402
except ImportError:  # RED: the census does not exist yet
    census = None

def base_source(case: unittest.TestCase, rel: str) -> str:
    """`rel` as it stands at this branch's merge base with `main`, resolved at
    run time — never a pinned sha, so a later card changing `rel` on `main`
    moves the base with it. On `main` after merge the base is HEAD and the
    comparison is with itself, which is what "unchanged by THIS card" means
    there. With no history to read: a failure where the job requires history
    (`BUREAU_REQUIRE_GIT_HISTORY`), a skip otherwise."""
    try:
        base = subprocess.run(["git", "merge-base", "HEAD", "origin/main"], cwd=ROOT,
                              capture_output=True, text=True, check=True,
                              timeout=60).stdout.strip()
        return subprocess.run(["git", "show", f"{base}:{rel}"], cwd=ROOT,
                              capture_output=True, text=True, check=True,
                              timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        if os.environ.get("BUREAU_REQUIRE_GIT_HISTORY"):
            case.fail(f"no merge base with origin/main for {rel}, and this job requires it")
        case.skipTest(f"no merge base with origin/main for {rel} (a shallow checkout)")

def base_config(case: unittest.TestCase) -> dict[str, str | None]:
    """Every `config/` file this branch changed against its merge base with
    `main`, mapped to its text at that base — None for a file the base does
    not have. Empty on `main`, where the base is HEAD. Without history, as
    `base_source`."""
    try:
        base = subprocess.run(["git", "merge-base", "HEAD", "origin/main"], cwd=ROOT,
                              capture_output=True, text=True, check=True,
                              timeout=60).stdout.strip()
        changed = subprocess.run(["git", "diff", "--name-only", base, "--", "config/"],
                                 cwd=ROOT, capture_output=True, text=True, check=True,
                                 timeout=60).stdout.split()
        files: dict[str, str | None] = {}
        for rel in changed:
            shown = subprocess.run(["git", "show", f"{base}:{rel}"], cwd=ROOT,
                                   capture_output=True, text=True, timeout=60)
            files[rel] = shown.stdout if shown.returncode == 0 else None
        return files
    except (OSError, subprocess.SubprocessError):
        if os.environ.get("BUREAU_REQUIRE_GIT_HISTORY"):
            case.fail("no merge base with origin/main for config/, and this job requires it")
        case.skipTest("no merge base with origin/main for config/ (a shallow checkout)")


FROM = "2026-11-16"
BEFORE = ("2026-11-02", "2026-11-15")
AFTER = ("2026-11-16", "2026-11-29")
TODAY = date(2026, 12, 2)
OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
REPO = "acme/prod"
JOB = "call / bureau-card: X"


# --------------------------------------------------------------------------- #
# 1. The line                                                                  #
# --------------------------------------------------------------------------- #

def _env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE",
                        "UNTRUSTED_TAGS_FORCE", "RUNNER_TEMP")}
    env["BUREAU_FAKE_AVAILABLE"] = json.dumps({})
    env.update(extra)
    return env


def layout(dest: Path, model_fallback_source: str | None = None,
           config: dict[str, str | None] | None = None) -> Path:
    """bureau-pipeline's `scripts/` and `config/` under
    `<dest>/.bureau-pipeline/`, the switch off and no sweep declared; with
    `model_fallback_source`, that text in place of `model_fallback.py`; with
    `config`, each `config/…` path it names written with its text, or removed
    where the text is None (`base_config`)."""
    pipeline = dest / ".bureau-pipeline"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(SCRIPTS, pipeline / "scripts", ignore=ignore)
    shutil.copytree(ROOT / "config", pipeline / "config", ignore=ignore)
    for rel, text in (config or {}).items():
        if text is None:
            (pipeline / rel).unlink(missing_ok=True)
        else:
            (pipeline / rel).parent.mkdir(parents=True, exist_ok=True)
            (pipeline / rel).write_text(text)
    (pipeline / "config" / "effort-sweep.json").unlink(missing_ok=True)
    (pipeline / "config" / "planner-sweep.json").unlink(missing_ok=True)
    (pipeline / "config" / "untrusted-tags.json").write_text('{"from": null}\n')
    if model_fallback_source is not None:
        (pipeline / "scripts" / "model_fallback.py").write_text(model_fallback_source)
    return dest


def select(product: Path, *extra, **env):
    """(stdout, stderr) of `select engineer --effort-file … [extra]`, run
    from the product root as the workflows run it."""
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [sys.executable, ".bureau-pipeline/scripts/model_fallback.py", "select",
               "engineer", "--effort-file", str(Path(tmp) / "effort.txt"), *extra]
        proc = subprocess.run(cmd, cwd=product, capture_output=True, text=True,
                              env=_env(**env), timeout=120)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout, proc.stderr


def tag_lines(err: str) -> list[str]:
    return [ln for ln in err.splitlines() if ln.startswith("untrusted-tags:")]


class TheLineTest(unittest.TestCase):
    """Criterion 1."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.product = layout(cls.tmp / "now")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_switch_off_prints_state_off_after_the_effort_line(self):
        _, err = select(self.product, "--card", "DRE-1")
        self.assertEqual(tag_lines(err), ["untrusted-tags: card=DRE-1 state=off"])
        lines = err.splitlines()
        effort = [i for i, ln in enumerate(lines) if ln.startswith("effort-level:")]
        self.assertEqual(len(effort), 1, err)
        self.assertGreater(lines.index("untrusted-tags: card=DRE-1 state=off"), effort[0])

    def test_forced_on_prints_state_on(self):
        _, err = select(self.product, "--card", "DRE-1", UNTRUSTED_TAGS_FORCE="on")
        self.assertEqual(tag_lines(err), ["untrusted-tags: card=DRE-1 state=on"])

    def test_a_dated_switch_reads_the_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            product = layout(Path(tmp))
            switch = product / ".bureau-pipeline" / "config" / "untrusted-tags.json"
            switch.write_text('{"from": "2026-01-01"}\n')
            _, err = select(product, "--card", "DRE-7")
            self.assertEqual(tag_lines(err), ["untrusted-tags: card=DRE-7 state=on"])
            switch.write_text('{"from": "2099-01-01"}\n')
            _, err = select(product, "--card", "DRE-7")
            self.assertEqual(tag_lines(err), ["untrusted-tags: card=DRE-7 state=off"])

    def test_without_card_nothing_new_is_printed(self):
        _, err = select(self.product)
        self.assertEqual(tag_lines(err), [])
        _, err = select(self.product, UNTRUSTED_TAGS_FORCE="on")
        self.assertEqual(tag_lines(err), [])

    def test_after_the_sweep_line_while_a_sweep_is_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            product = layout(Path(tmp))
            (product / ".bureau-pipeline" / "config" / "effort-sweep.json").write_text(
                json.dumps({"from": "2026-01-01", "until": "2099-12-31",
                            "level": "medium", "cohorts": ["workhorse"]}))
            _, err = select(product, "--card", "DRE-1")
            lines = err.splitlines()
            sweep = [i for i, ln in enumerate(lines) if ln.startswith("effort-sweep:")]
            self.assertEqual(len(sweep), 1, err)
            self.assertEqual(lines[sweep[0] + 1], "untrusted-tags: card=DRE-1 state=off")

    def test_a_malformed_switch_warns_and_never_fails_the_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            product = layout(Path(tmp))
            (product / ".bureau-pipeline" / "config" / "untrusted-tags.json").write_text(
                '{"from": "soon"}')
            out, err = select(product, "--card", "DRE-1")
            self.assertTrue(out.strip())
            self.assertEqual(tag_lines(err), [])
            self.assertIn("::warning::", err)

    def test_every_other_byte_matches_main_before_this_card(self):
        """`select`'s output at the merge base, against now, with the
        `untrusted-tags:` lines filtered out of both. That filter is the lines
        THIS card adds — out of both sides, because once it is on `main` the
        merge base prints them too (DRE-9930). A later card that adds its own
        line to `select` extends the filter for its own tag — it never
        deletes this test.

        Both sides read the merge base's `config/` (DRE-11848). What this
        compares is the CODE: a card that changes `config/models.yaml` changes
        `select`'s output by design — DRE-11848 moved the Builders' level —
        and the base's code may refuse a file written to a newer rule, so the
        base's code on the branch's config is not the output `main` printed."""
        before_source = base_source(self, "scripts/model_fallback.py")
        config = base_config(self)
        before = layout(self.tmp / "before", before_source, config)
        now = layout(self.tmp / "now-on-base-config", config=config)
        rest = lambda err: [ln for ln in err.splitlines()
                            if not ln.startswith("untrusted-tags:")]
        for extra, env in ((("--card", "DRE-1"), {}),
                           (("--card", "DRE-1"), {"UNTRUSTED_TAGS_FORCE": "on"}),
                           ((), {})):
            with self.subTest(extra=extra, env=env):
                was_out, was_err = select(before, *extra, **env)
                now_out, now_err = select(now, *extra, **env)
                self.assertEqual(was_out, now_out)
                self.assertEqual(rest(was_err), rest(now_err))
                self.assertEqual(len(tag_lines(now_err)), 1 if extra else 0)


# --------------------------------------------------------------------------- #
# 2. The census                                                                #
# --------------------------------------------------------------------------- #

LINEAR_STUB = r'''#!/usr/bin/env python3
import json, os, sys
states = json.load(open(os.environ["LINEAR_STUB_STATES"]))
if sys.argv[1:2] != ["state-of"] or sys.argv[2] not in states:
    sys.stderr.write("linear: no such card\n")
    sys.exit(1)
print(states[sys.argv[2]])
'''


def tagged(card: str, state: str) -> str:
    return f"untrusted-tags: card={card} state={state}"


def effort(level="high", model=OPUS, agent="engineer") -> str:
    return (f"effort-level: agent={agent} group=workhorse model={model} "
            f"level={level} source=group")


SHADOW_FILE = harness.caller("Verifier shadow", ("verify.yml", "main", "true"))
# Only the callers the plant runs: each caller is listed one day at a time
# from `from - 28` (Agent Task) or `from - 14` to the census day, a `gh` call
# per day, and the stub is a process per call.
FILES = {name: harness.PRODUCT_FILES[name]
         for name in ("agent-task.yml", "agent-fix.yml", "qa-review.yml", "tests.yml")}


class CensusCase(unittest.TestCase):
    def setUp(self):
        if census is None:
            self.fail("scripts/untrusted_tags_census.py does not exist")
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.gh = self.tmp / "gh"
        self.gh.write_text(harness.GH_STUB)
        self.gh.chmod(0o755)
        self.linear = self.tmp / "linear_ops.py"
        self.linear.write_text(LINEAR_STUB)
        self.world_path = self.tmp / "world.json"
        self.states_path = self.tmp / "states.json"
        self.log_path = self.tmp / "calls.jsonl"
        self.log_path.write_text("")
        env = mock.patch.dict(os.environ, {"GH_WORLD": str(self.world_path),
                                           "GH_LOG": str(self.log_path),
                                           "LINEAR_STUB_STATES": str(self.states_path)})
        env.start()
        self.addCleanup(env.stop)
        linear = mock.patch.object(esc, "LINEAR_OPS", self.linear)
        linear.start()
        self.addCleanup(linear.stop)
        self.world = harness.World()
        self.states: dict[str, str] = {}

    def run_one(self, file, created, card, state, level="high", model=OPUS,
                cost=1.00, job=JOB, extra=()):
        """A run of `file` on `card`: its Select model lines, one session."""
        lines = [*extra, effort(level, model), tagged(card, state)]
        return self.world.run(REPO, file, created, (job, lines, [cost]))

    def write(self):
        self.world_path.write_text(json.dumps({"repos": self.world.repos,
                                               "logs": self.world.logs}))
        self.states_path.write_text(json.dumps(self.states))

    def count(self, start=FROM):
        self.write()
        self.err = io.StringIO()
        result = census.count(start, gh=str(self.gh), repos=[REPO], today_=TODAY,
                              err=self.err)
        self.lines = census.render(result)
        return self.lines

    def main(self, *argv, repos=(REPO,)):
        self.write()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(census, "load_repos", return_value=list(repos)), \
                mock.patch.object(census.effort_sweep, "today", return_value=TODAY), \
                redirect_stdout(out), redirect_stderr(err):
            code = census.main(["count", "--gh", str(self.gh), *argv])
        return code, out.getvalue(), err.getvalue()

    def calls(self) -> list[list[str]]:
        return [json.loads(l) for l in self.log_path.read_text().splitlines() if l]

    def read_run_ids(self) -> set[str]:
        return {c[2] for c in self.calls() if c[:2] == ["run", "view"]}

    def listed_files(self) -> set[str]:
        return {c[1].split("/actions/workflows/")[1].split("/")[0]
                for c in self.calls()
                if c[:1] == ["api"] and "/actions/workflows/" in c[1]}

    def line(self, tag: str) -> str:
        found = [ln for ln in self.lines if ln.startswith(tag)]
        self.assertEqual(len(found), 1, self.lines)
        return found[0]

    def field(self, line: str, key: str) -> str:
        m = re.search(rf"(?:^| ){re.escape(key)}=(\S+)", line)
        self.assertIsNotNone(m, f"{key} missing from {line}")
        return m.group(1)


class PlantedCase(CensusCase):
    def plant(self):
        w = self.world
        w.repo(REPO, {**FILES, "verify-shadow.yml": SHADOW_FILE})
        # before (2026-11-02..15), switch off:
        # DRE-1 Done: build $2, fix $1, critic $0.50.
        self.run_one("agent-task.yml", "2026-11-03T18:00:00Z", "DRE-1", "off", cost=2.00)
        self.run_one("agent-fix.yml", "2026-11-05T18:00:00Z", "DRE-1", "off", cost=1.00)
        self.run_one("qa-review.yml", "2026-11-05T19:00:00Z", "DRE-1", "off", cost=0.50)
        # DRE-2 Canceled: build $1.50.
        self.run_one("agent-task.yml", "2026-11-10T18:00:00Z", "DRE-2", "off", cost=1.50)
        # DRE-3 still open: build $1.
        self.run_one("agent-task.yml", "2026-11-12T18:00:00Z", "DRE-3", "off", cost=1.00)
        # after (2026-11-16..29), switch on:
        # DRE-4 Done: build $3, critic $0.25 after the window closed.
        self.run_one("agent-task.yml", "2026-11-17T18:00:00Z", "DRE-4", "on", cost=3.00)
        self.run_one("qa-review.yml", "2026-12-01T18:00:00Z", "DRE-4", "on", cost=0.25)
        # DRE-5 Done: build $2.
        self.run_one("agent-task.yml", "2026-11-18T18:00:00Z", "DRE-5", "on", cost=2.00)
        # DRE-6: first build in the after window with the switch OFF — a repo
        # whose stable reached the switch late. Its level differs: it is
        # counted in no arm, so its effort is never read.
        self.run_one("agent-task.yml", "2026-11-20T18:00:00Z", "DRE-6", "off",
                     level="low", cost=4.00)
        # a run carrying no tags line (an older pipeline ref): read, not counted.
        w.run(REPO, "agent-task.yml", "2026-11-21T18:00:00Z",
              (JOB, [effort()], [7.00]))
        # a shadow caller: never listed, never read.
        self.shadow_id = self.run_one("verify-shadow.yml", "2026-11-19T18:00:00Z",
                                      "DRE-4", "on", level="max", cost=99.00)
        self.states.update({"DRE-1": "Done", "DRE-2": "Canceled",
                            "DRE-3": "In Progress", "DRE-4": "Done", "DRE-5": "Done",
                            "DRE-6": "Done"})


class TheCountTest(PlantedCase):
    """Criteria 2 and 3: the contract's lines, hand-computed."""

    SUMMARY = ("untrusted-tags-census: from 2026-11-16 · before 2026-11-02..2026-11-15"
               " · after 2026-11-16..2026-11-29 · runs read 10 · unresolved 0"
               " · cost unknown 0 · mismatched 1 · model tokens spent by the census 0")

    def test_the_contract_lines_in_order(self):
        self.plant()
        lines = self.count()
        self.assertEqual(lines, [
            self.SUMMARY,
            # before: DRE-1, 2, 3; one finished (DRE-1, 2+1+0.50 = $3.50,
            # one fix run); DRE-3 open, DRE-2 canceled. First builds 11-12,
            # 11-10 and 11-03 against the census day 12-02: 20 to 29 days.
            "untrusted-tags-arm: arm=before cards=3 finished=1 open=1 pass_rate=33.3% "
            "cost_per_finished=$3.50 fix_runs_per_finished=1.00 cost_unknown=0 "
            "days_to_census=20..29",
            # after: DRE-4 (3+0.25) and DRE-5 (2) -> 5.25 / 2 = 2.625 -> $2.63.
            # First builds 11-18 and 11-17: 14 to 15 days.
            "untrusted-tags-arm: arm=after cards=2 finished=2 open=0 pass_rate=100.0% "
            "cost_per_finished=$2.63 fix_runs_per_finished=0.00 cost_unknown=0 "
            "days_to_census=14..15",
            "untrusted-tags-effort: steady=yes pairs=1 moved=none",
            "untrusted-tags-callers: acme/prod agent-task.yml=agent-task.yml "
            "agent-fix.yml=agent-fix.yml medic.yml=none verify.yml=none "
            "proof-task.yml=none qa-review.yml=qa-review.yml "
            "shadow=verify-shadow.yml",
        ])

    def test_the_shadow_is_never_listed_or_read(self):
        self.plant()
        self.count()
        self.assertNotIn("verify-shadow.yml", self.listed_files())
        self.assertNotIn(str(self.shadow_id), self.read_run_ids())

    def test_the_mismatched_card_is_in_no_arm(self):
        self.plant()
        self.count()
        # DRE-6 is Done and $4: in either arm it would move finished and cost.
        before, after = (ln for ln in self.lines if ln.startswith("untrusted-tags-arm:"))
        self.assertEqual(self.field(before, "cards"), "3")
        self.assertEqual(self.field(after, "cards"), "2")
        self.assertIn("mismatched 1", self.lines[0])

    def test_the_command_line_prints_the_same_lines(self):
        self.plant()
        code, out, _ = self.main("--from", FROM)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], self.SUMMARY)
        self.assertEqual(len(out.splitlines()), 5)

    def test_a_card_rebuilt_inside_the_window_is_judged_by_its_first_build(self):
        self.plant()
        # DRE-5 was first built before the before window opened: its in-window
        # build is not its first, so it is in no arm.
        self.run_one("agent-task.yml", "2026-10-25T18:00:00Z", "DRE-5", "off")
        self.count()
        after = self.line("untrusted-tags-arm: arm=after")
        self.assertEqual(self.field(after, "cards"), "1")
        self.assertIn("mismatched 1", self.lines[0])

    def test_a_fix_run_alone_never_puts_a_card_in_an_arm(self):
        self.plant()
        self.run_one("agent-fix.yml", "2026-11-04T18:00:00Z", "DRE-8", "off")
        self.states["DRE-8"] = "Done"
        self.count()
        before = self.line("untrusted-tags-arm: arm=before")
        self.assertEqual(self.field(before, "cards"), "3")

    def test_a_card_closed_as_duplicate_is_not_open(self):
        """`Duplicate` is a terminal lane beside `Canceled`
        (config/lane-contract.json, DRE-6501): never counted as in flight."""
        for closed in ("Canceled", "Duplicate"):
            with self.subTest(state=closed):
                self.setUp()
                self.plant()
                self.states["DRE-2"] = closed  # the before arm's closed card
                self.count()
                before = self.line("untrusted-tags-arm: arm=before")
                self.assertEqual(self.field(before, "open"), "1")
                self.assertEqual(self.field(before, "finished"), "1")

    def test_the_closed_lanes_are_the_epic_caps(self):
        import epic_cap
        self.assertEqual(census.CLOSED_STATES, epic_cap.CLOSED_STATES)


class FollowUpTest(CensusCase):
    """An arm's cards are compared at the age they reached by the census day:
    a card built earlier has had longer to finish, so each arm line names the
    span of its cards' follow-up days."""

    def one_card(self, built: str) -> str:
        self.world.repo(REPO, FILES)
        self.run_one("agent-task.yml", built, "DRE-1", "off")
        self.states["DRE-1"] = "In Progress"
        self.count()
        return self.field(self.line("untrusted-tags-arm: arm=before"), "days_to_census")

    def test_two_plants_differing_only_in_the_first_build_day(self):
        # TODAY is 2026-12-02 (Pacific); 18:00Z is the same Pacific day.
        self.assertEqual(self.one_card("2026-11-02T18:00:00Z"), "30..30")
        self.setUp()
        self.assertEqual(self.one_card("2026-11-15T18:00:00Z"), "17..17")

    def test_an_arm_with_no_cards_prints_n_a(self):
        self.one_card("2026-11-02T18:00:00Z")
        after = self.line("untrusted-tags-arm: arm=after")
        self.assertEqual(self.field(after, "days_to_census"), "n/a")

    def test_the_page_says_the_before_arm_has_had_longer(self):
        text = re.sub(r"\s+", " ", DOC.read_text())
        self.assertIn("`days_to_census", text)
        self.assertRegex(text, r"before.{0,80}had longer")


class EffortTest(PlantedCase):
    """Criterion 3: the effort line is read off the runs."""

    def effort_line(self) -> str:
        self.count()
        return self.line("untrusted-tags-effort:")

    def test_one_pair_at_one_level_is_steady(self):
        self.plant()
        self.assertEqual(self.effort_line(),
                         "untrusted-tags-effort: steady=yes pairs=1 moved=none")

    def test_one_after_run_at_another_level_moves_the_pair(self):
        self.plant()
        self.run_one("agent-fix.yml", "2026-11-19T18:00:00Z", "DRE-5", "on",
                     level="medium")
        self.assertEqual(
            self.effort_line(),
            "untrusted-tags-effort: steady=no pairs=1 "
            "moved=engineer/claude-opus-5-5:high|medium")

    def test_the_same_level_on_another_model_only_raises_pairs(self):
        self.plant()
        self.run_one("agent-fix.yml", "2026-11-19T18:00:00Z", "DRE-5", "on",
                     model=SONNET)
        self.assertEqual(self.effort_line(),
                         "untrusted-tags-effort: steady=yes pairs=2 moved=none")

    def test_a_run_after_both_windows_is_not_read_for_effort(self):
        self.plant()
        # DRE-4's critic on 2026-12-01 is past the after window.
        self.run_one("qa-review.yml", "2026-12-02T18:00:00Z", "DRE-4", "on",
                     level="xhigh")
        self.assertEqual(self.effort_line(),
                         "untrusted-tags-effort: steady=yes pairs=1 moved=none")

    def test_a_counted_window_run_with_no_effort_line_is_unresolved(self):
        self.plant()
        self.world.run(REPO, "agent-fix.yml", "2026-11-19T18:00:00Z",
                       (JOB, [tagged("DRE-5", "on")], [0.10]))
        self.count()
        self.assertIn("unresolved 1", self.lines[0])
        self.assertIn("effort-level", self.err.getvalue())


class CostAndStateTest(PlantedCase):
    """Criterion 4."""

    def test_a_session_with_no_cost_makes_the_card_cost_unknown(self):
        self.plant()
        # DRE-5's second run: one session that never reported its dollars.
        self.world.run(REPO, "qa-review.yml", "2026-11-19T18:00:00Z",
                       (JOB, [effort(), tagged("DRE-5", "on")], [None]))
        self.count()
        after = self.line("untrusted-tags-arm: arm=after")
        self.assertEqual(self.field(after, "cost_unknown"), "1")
        # DRE-4 alone: $3.25 — DRE-5 is left out, never counted at zero.
        self.assertEqual(self.field(after, "cost_per_finished"), "$3.25")
        self.assertEqual(self.field(after, "finished"), "2")
        self.assertEqual(self.field(after, "pass_rate"), "100.0%")
        self.assertIn("cost unknown 1", self.lines[0])

    def test_a_card_whose_state_cannot_be_read_exits_2_with_no_summary(self):
        self.plant()
        del self.states["DRE-4"]
        code, out, err = self.main("--from", FROM)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("DRE-4", err)
        self.assertNotIn("untrusted-tags-census: from", err)

    def test_card_text_in_a_fence_or_the_prompt_echo_is_never_read(self):
        self.plant()
        planted = [tagged("DRE-99", "on"), effort("max")]
        self.world.run(REPO, "agent-task.yml", "2026-11-22T18:00:00Z",
                       (JOB, [esc.FENCE_BEGIN, *planted, esc.FENCE_END,
                              esc.PROMPT_ECHO + " build this", *planted,
                              esc.PROMPT_ECHO_END + " /tmp/p"], [1.00]))
        self.states["DRE-99"] = "Done"
        self.count()
        after = self.line("untrusted-tags-arm: arm=after")
        self.assertEqual(self.field(after, "cards"), "2")
        self.assertEqual(self.line("untrusted-tags-effort:"),
                         "untrusted-tags-effort: steady=yes pairs=1 moved=none")


class TheDateTest(CensusCase):
    """Criterion 5."""

    def test_no_declared_date_and_no_from_exits_2(self):
        switch = self.tmp / "untrusted-tags.json"
        switch.write_text('{"from": null}')
        self.world.repo(REPO, FILES)
        with mock.patch.object(census.untrusted_tags, "TAGS_PATH", switch):
            code, out, err = self.main()
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("no date is declared", err)
        self.assertEqual(self.calls(), [], "nothing is read without a date")

    def test_an_absent_switch_file_is_named_absent_not_null(self):
        switch = self.tmp / "no-such-untrusted-tags.json"
        self.world.repo(REPO, FILES)
        with mock.patch.object(census.untrusted_tags, "TAGS_PATH", switch):
            code, out, err = self.main()
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("is absent", err)
        self.assertIn(str(switch), err)
        self.assertNotIn("is null", err)

    def test_the_declared_date_is_read_when_from_is_not_given(self):
        switch = self.tmp / "untrusted-tags.json"
        switch.write_text('{"from": "2026-11-16"}')
        self.world.repo(REPO, FILES)
        with mock.patch.object(census.untrusted_tags, "TAGS_PATH", switch):
            code, out, _ = self.main()
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(
            "untrusted-tags-census: from 2026-11-16 · before 2026-11-02..2026-11-15 · "
            "after 2026-11-16..2026-11-29 · "))

    def test_a_malformed_switch_exits_2(self):
        switch = self.tmp / "untrusted-tags.json"
        switch.write_text('{"from": "soon"}')
        with mock.patch.object(census.untrusted_tags, "TAGS_PATH", switch):
            code, out, _ = self.main()
        self.assertEqual(code, 2)
        self.assertEqual(out, "")

    def test_the_windows_are_fourteen_pacific_days_each_side(self):
        self.assertEqual(census.windows("2026-03-08"),
                         ((date(2026, 2, 22), date(2026, 3, 7)),
                          (date(2026, 3, 8), date(2026, 3, 21))))


class SourceTest(unittest.TestCase):
    """The census reuses the effort census by import and calls no model."""

    def test_it_imports_the_effort_census_and_restates_none_of_it(self):
        source = (SCRIPTS / "untrusted_tags_census.py").read_text()
        self.assertIn("import effort_sweep_census", source)
        for restated in ("def discover(", "def list_runs(", "def workflow_calls(",
                         "def day_range(", "def _close_record("):
            self.assertNotIn(restated, source)
        for model_call in ("anthropic", "claude_code", "api.anthropic.com"):
            self.assertNotIn(model_call, source.lower())

    def test_the_effort_census_is_unchanged_by_this_card(self):
        was = base_source(self, "scripts/effort_sweep_census.py")
        self.assertEqual(was, (SCRIPTS / "effort_sweep_census.py").read_text())

    def test_no_test_pins_the_base_commit(self):
        """The base is resolved at run time, so a later card changing either
        compared file on `main` never turns this file red."""
        source = Path(__file__).read_text()
        self.assertNotRegex(source, r"\b[0-9a-f]{40}\b")
        self.assertIn('"merge-base", "HEAD", "origin/main"', source)


# --------------------------------------------------------------------------- #
# 3. The proof-reach declaration and the operator's page                       #
# --------------------------------------------------------------------------- #

class ProofReachTest(unittest.TestCase):
    """Criterion 6."""

    def test_the_line_is_declared_as_printed_by_model_fallback(self):
        doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
        entries = [e for e in doc["log_lines"] if e["tag"] == "untrusted-tags:"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["printed_by"], "scripts/model_fallback.py")
        self.assertEqual(entries[0]["constant"], "UNTRUSTED_TAGS_TAG")
        self.assertIn("--card", entries[0]["when"])

    def test_the_declarations_own_check_passes(self):
        self.assertEqual(proof_reach.check(ROOT), [])


class DocTest(unittest.TestCase):
    """Criterion 7."""

    def setUp(self):
        self.assertTrue(DOC.is_file(), f"{DOC} is missing")
        self.text = DOC.read_text()

    def test_it_gives_the_command_and_the_earliest_day(self):
        self.assertIn("python3 scripts/untrusted_tags_census.py count", self.text)
        self.assertIn("from + 27", self.text)

    def test_it_explains_every_field(self):
        for name in ("runs read", "unresolved", "cost unknown", "mismatched",
                     "model tokens spent by the census", "cards", "finished", "open",
                     "pass_rate", "cost_per_finished", "fix_runs_per_finished",
                     "cost_unknown", "steady", "pairs", "moved",
                     "untrusted-tags-callers"):
            self.assertIn(f"`{name}", self.text, name)

    def test_it_says_unsteady_effort_spoils_the_reading(self):
        self.assertIn("steady=no", self.text)
        self.assertRegex(re.sub(r"\s+", " ", self.text),
                         r"not run at the same effort.*tags' effect alone")


if __name__ == "__main__":
    unittest.main()
