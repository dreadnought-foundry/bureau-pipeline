"""DRE-9759 — the effort sweep's census, driven end to end against a fake `gh`.

The census turns the sweep (DRE-9757) into the numbers the epic (DRE-9621)
decides on: for each swept group, at `held` and at `swept`, how many cards
finished and what a finished card cost. It reads each repo's own
`.github/workflows/` to find the stubs that call the six reusable workflows,
lists their runs one Pacific day at a time, reads each run's job log for its
`effort-sweep:` lines and its Claude sessions' `total_cost_usd`, and asks a
Linear reader each card's state.

`gh` is a STUB EXECUTABLE named by `gh=`, never a mock of `subprocess`: it
answers from a JSON "world" the test writes (repos, their workflow files,
their runs, each run's log) and records every argv, so a test can say which
workflows the census listed and which runs it read. Linear is a plain
function from card id to state name.
"""
from __future__ import annotations

import ast
import io
import json
import os
import re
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
SCRIPT = SCRIPTS / "effort_sweep_census.py"
DOC = ROOT / "docs" / "effort-sweep-census.md"
WORKFLOWS = ROOT / ".github" / "workflows"

sys.path.insert(0, str(SCRIPTS))

import effort_sweep  # noqa: E402
import effort_sweep_census as census  # noqa: E402

FROM, UNTIL = "2026-11-02", "2026-11-08"
TODAY = date(2026, 11, 14)
MODEL = "claude-opus-5-5"
SIX = ("agent-task.yml", "agent-fix.yml", "medic.yml", "verify.yml",
       "proof-task.yml", "qa-review.yml")

GH_STUB = r'''#!/usr/bin/env python3
import base64, json, os, sys
from datetime import datetime
from urllib.parse import urlsplit, parse_qs
argv = sys.argv[1:]
with open(os.environ["GH_LOG"], "a") as f:
    f.write(json.dumps(argv) + "\n")
world = json.load(open(os.environ["GH_WORLD"]))
def fail():
    sys.stderr.write("gh: Not Found (HTTP 404)\n")
    sys.exit(1)
def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))
if argv[:1] == ["api"]:
    parts = urlsplit(argv[1])
    path = parts.path.split("/")
    if len(path) < 4 or path[0] != "repos":
        fail()
    repo = world["repos"].get(path[1] + "/" + path[2])
    if repo is None or repo.get("refuse"):
        fail()
    rest = "/".join(path[3:])
    files = repo.get("files", {})
    if rest == "contents/.github/workflows":
        print(json.dumps([{"name": n, "path": ".github/workflows/" + n,
                           "type": "file"} for n in sorted(files)]))
        sys.exit(0)
    if rest.startswith("contents/.github/workflows/"):
        name = rest.rsplit("/", 1)[1]
        if name not in files or name in repo.get("unreadable", []):
            fail()
        print(json.dumps({"name": name, "encoding": "base64",
                          "content": base64.b64encode(files[name].encode()).decode()}))
        sys.exit(0)
    if rest.startswith("actions/workflows/") and rest.endswith("/runs"):
        name = path[5]
        q = parse_qs(parts.query)
        lo, hi = q["created"][0].split("..")
        page = int(q.get("page", ["1"])[0])
        per = int(q.get("per_page", ["30"])[0])
        runs = [r for r in repo.get("runs", {}).get(name, [])
                if when(lo) <= when(r["created_at"]) <= when(hi)]
        total = repo.get("total_count_override", {}).get(name, len(runs))
        print(json.dumps({"total_count": total,
                          "workflow_runs": runs[(page - 1) * per: page * per]}))
        sys.exit(0)
    fail()
if argv[:2] == ["run", "view"]:
    rid = argv[2]
    repo = argv[argv.index("--repo") + 1]
    key = repo + "#" + rid
    if "--attempt" in argv:
        key += "#" + argv[argv.index("--attempt") + 1]
    if key not in world["logs"]:
        fail()
    sys.stdout.write(world["logs"][key])
    sys.exit(0)
fail()
'''


# ----- building the world -------------------------------------------------

def caller(name: str, *jobs) -> str:
    """A caller stub's YAML: each job `(reusable, ref, shadow)`, where shadow
    is None (no `shadow:` input) or the YAML text after `shadow: `."""
    out = [f"name: {name}", "on:", "  workflow_dispatch:", "jobs:"]
    for i, (reusable, ref, shadow) in enumerate(jobs):
        out += [f"  call{i}:",
                f"    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/"
                f"{reusable}@{ref}"]
        if shadow is not None:
            out += ["    with:", "      pipeline_ref: main", f"      shadow: {shadow}"]
        out += ["    secrets: inherit"]
    return "\n".join(out) + "\n"


def sweep(card, cohort, arm_, level, window="open") -> str:
    return effort_sweep.sweep_line(card, cohort, arm_, level, MODEL, window)


def _stamp(created: str) -> str:
    return created.replace("Z", ".1234567Z")


def job_log(job: str, created: str, lines=(), costs=()) -> list[str]:
    """One job's lines as `gh run view --log` prints them. Each entry of
    `costs` is one Claude session: a number prints the action's init and
    result records, None prints an init and no result (a session that died
    before it reported)."""
    stamp = _stamp(created)
    out = [f"{job}\tUNKNOWN STEP\t{stamp} ##[group]Run python3 select"]
    out += [f"{job}\tUNKNOWN STEP\t{stamp} {line}" for line in lines]
    for cost in costs:
        block = ["{", '  "type": "system",', '  "subtype": "init",',
                 '  "message": "Claude Code initialized",', f'  "model": "{MODEL}"', "}"]
        if cost is not None:
            block += ["{", '  "type": "result",', '  "subtype": "success",',
                      '  "is_error": false,', '  "num_turns": 7,',
                      f'  "total_cost_usd": {cost},',
                      '  "modelUsage": {', f'    "{MODEL}": {{',
                      '      "contextWindow": 1000000', "    }", "  }", "}"]
        out += [f"{job}\tUNKNOWN STEP\t{stamp} {b}" for b in block]
    return out


class World:
    def __init__(self):
        self.repos: dict = {}
        self.logs: dict = {}
        self._id = 5000

    def repo(self, full: str, files: dict) -> None:
        self.repos[full] = {"files": dict(files), "runs": {}}

    def refuse(self, full: str) -> None:
        self.repos[full] = {"refuse": True}

    def run(self, full: str, file: str, created: str, *jobs, attempts=None) -> int:
        """A run of `file`, its log the jobs `(job, lines, costs)`. With
        `attempts`, a list of such job tuples per attempt."""
        self._id += 1
        rid = self._id
        n = len(attempts) if attempts else 1
        self.repos[full]["runs"].setdefault(file, []).append(
            {"id": rid, "created_at": created, "run_attempt": n})
        if attempts:
            for i, att in enumerate(attempts, 1):
                self.logs[f"{full}#{rid}#{i}"] = self._render(created, att)
        else:
            self.logs[f"{full}#{rid}"] = self._render(created, jobs)
        return rid

    @staticmethod
    def _render(created, jobs) -> str:
        lines = []
        for job, sweeps, costs in jobs:
            lines += job_log(job, created, sweeps, costs)
        return "\n".join(lines) + "\n"


PRODUCT_FILES = {
    "agent-task.yml": caller("Build", ("agent-task.yml", "main", None)),
    "agent-fix.yml": caller("Fix", ("agent-fix.yml", "main", None)),
    "medic.yml": caller("Medic", ("medic.yml", "main", None)),
    "verify.yml": caller("Verifier", ("verify.yml", "main", "false")),
    "proof.yml": caller("Proof", ("proof-task.yml", "main", None)),
    "qa-review.yml": caller("Critic", ("qa-review.yml", "main", None)),
    "tests.yml": "name: Tests\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                 "    steps:\n      - uses: actions/checkout@v4\n",
}


class CensusCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.gh = self.tmp / "gh"
        self.gh.write_text(GH_STUB)
        self.gh.chmod(0o755)
        self.world_path = self.tmp / "world.json"
        self.log_path = self.tmp / "calls.jsonl"
        self.log_path.write_text("")
        env = mock.patch.dict(os.environ, {"GH_WORLD": str(self.world_path),
                                           "GH_LOG": str(self.log_path)})
        env.start()
        self.addCleanup(env.stop)
        self.world = World()
        self.states: dict[str, str] = {}

    def count(self, repos, start=FROM, until=UNTIL):
        self.world_path.write_text(json.dumps({"repos": self.world.repos,
                                               "logs": self.world.logs}))
        self.err = io.StringIO()
        result = census.count(start, until, gh=str(self.gh), repos=list(repos),
                              state_of=self.state_of, today_=TODAY, err=self.err)
        self.lines = census.render(result)
        return self.lines

    def state_of(self, card: str) -> str:
        return self.states.get(card, "In Progress")

    def calls(self) -> list[list[str]]:
        return [json.loads(l) for l in self.log_path.read_text().splitlines() if l]

    def summary(self) -> str:
        return self.lines[0]

    def cohort(self, name: str, arm_: str) -> str:
        for line in self.lines:
            if line.startswith(f"{census.COHORT_TAG} {name} arm={arm_} "):
                return line
        self.fail(f"no cohort line for {name} {arm_}: {self.lines}")

    def field(self, line: str, key: str) -> str:
        m = re.search(rf"(?:^| ){re.escape(key)}=(\S+)", line)
        self.assertIsNotNone(m, f"{key} missing from {line}")
        return m.group(1)

    def callers(self, repo: str) -> str:
        for line in self.lines:
            if line.startswith(f"{census.CALLERS_TAG} {repo} "):
                return line
        self.fail(f"no callers line for {repo}: {self.lines}")

    def read_run_ids(self) -> set[str]:
        return {c[2] for c in self.calls() if c[:2] == ["run", "view"]}

    def listed_files(self) -> set[str]:
        out = set()
        for c in self.calls():
            if c[:1] == ["api"] and "/actions/workflows/" in c[1]:
                out.add(c[1].split("/actions/workflows/")[1].split("/")[0])
        return out


# ----- the planted set ----------------------------------------------------

class TheCountTest(CensusCase):
    """Criterion 1: the summary and all eight cohort lines, with a card with a
    fix run, a run with two sessions, a canceled card and an open card."""

    REPO = "acme/prod"

    def plant(self):
        w, r = self.world, self.REPO
        w.repo(r, PRODUCT_FILES)
        job = "call / bureau-card: X"
        # DRE-1 workhorse swept, Done: build $2, fix $1, critic $0.50.
        w.run(r, "agent-task.yml", "2026-11-03T05:00:00Z",
              (job, [sweep("DRE-1", "workhorse", "swept", "medium")], [2.00]))
        w.run(r, "agent-fix.yml", "2026-11-04T18:00:00Z",
              (job, [sweep("DRE-1", "workhorse", "swept", "medium")], [1.00]))
        w.run(r, "qa-review.yml", "2026-11-04T19:00:00Z",
              (job, [sweep("DRE-1", None, None, None)], [0.50]))
        # DRE-2 workhorse held, Done: one build run with two sessions.
        w.run(r, "agent-task.yml", "2026-11-04T18:00:00Z",
              (job, [sweep("DRE-2", "workhorse", "held", "high")], [1.25, 0.75]))
        # DRE-3 workhorse swept, Canceled.
        w.run(r, "agent-task.yml", "2026-11-05T18:00:00Z",
              (job, [sweep("DRE-3", "workhorse", "swept", "medium")], [3.00]))
        # DRE-4 workhorse held, still open.
        w.run(r, "agent-task.yml", "2026-11-05T18:00:00Z",
              (job, [sweep("DRE-4", "workhorse", "held", "high")], [1.00]))
        # DRE-5 proof held + workhorse held, Done.
        w.run(r, "agent-task.yml", "2026-11-05T19:00:00Z",
              (job, [sweep("DRE-5", "workhorse", "held", "high")], [1.00]))
        w.run(r, "proof.yml", "2026-11-06T19:00:00Z",
              (job, [sweep("DRE-5", "proof", "held", "high")], [4.00]))
        # DRE-6 verifier swept + workhorse swept, Done.
        w.run(r, "agent-task.yml", "2026-11-06T19:00:00Z",
              (job, [sweep("DRE-6", "workhorse", "swept", "medium")], [2.00]))
        w.run(r, "verify.yml", "2026-11-07T19:00:00Z",
              (job, [sweep("DRE-6", "verifier", "swept", "medium")], [0.80]))
        # DRE-7 workhorse held build + medic swept, Done.
        w.run(r, "agent-task.yml", "2026-11-07T19:00:00Z",
              (job, [sweep("DRE-7", "workhorse", "held", "high")], [1.00]))
        w.run(r, "medic.yml", "2026-11-07T20:00:00Z",
              ("call / diagnose", [sweep("DRE-7", "medic", "swept", "medium")], [0.40]))
        self.states.update({"DRE-1": "Done", "DRE-2": "Done", "DRE-3": "Canceled",
                            "DRE-4": "In Progress", "DRE-5": "Done", "DRE-6": "Done",
                            "DRE-7": "Done"})

    def test_the_summary_line_and_the_eight_cohort_lines(self):
        self.plant()
        lines = self.count([self.REPO])
        self.assertEqual(lines[0], (
            "effort-sweep-census: window 2026-11-02..2026-11-08 · runs read 12 · "
            "cards 7 · unresolved 0 · cost unknown 0 · medic only 0 · "
            "first open line 2026-11-02 · model tokens spent by the census 0"))
        self.assertEqual(lines[1:9], [
            "effort-sweep-cohort: workhorse arm=held level=high cards=4 finished=3 "
            "finish_rate=75.0% cohort_cost_per_finished=$1.33 "
            "card_cost_per_finished=$2.80 fix_runs_per_finished=0.00 "
            "runs_after_until=0 cost_unknown=0",
            "effort-sweep-cohort: workhorse arm=swept level=medium cards=3 finished=2 "
            "finish_rate=66.7% cohort_cost_per_finished=$2.50 "
            "card_cost_per_finished=$3.15 fix_runs_per_finished=0.50 "
            "runs_after_until=0 cost_unknown=0",
            "effort-sweep-cohort: medic arm=held level=none cards=0 finished=0 "
            "finish_rate=n/a cohort_cost_per_finished=n/a "
            "card_cost_per_finished=n/a fix_runs_per_finished=n/a "
            "runs_after_until=0 cost_unknown=0",
            "effort-sweep-cohort: medic arm=swept level=medium cards=1 finished=1 "
            "finish_rate=100.0% cohort_cost_per_finished=$0.40 "
            "card_cost_per_finished=$1.40 fix_runs_per_finished=0.00 "
            "runs_after_until=0 cost_unknown=0",
            "effort-sweep-cohort: verifier arm=held level=none cards=0 finished=0 "
            "finish_rate=n/a cohort_cost_per_finished=n/a "
            "card_cost_per_finished=n/a fix_runs_per_finished=n/a "
            "runs_after_until=0 cost_unknown=0",
            "effort-sweep-cohort: verifier arm=swept level=medium cards=1 finished=1 "
            "finish_rate=100.0% cohort_cost_per_finished=$0.80 "
            "card_cost_per_finished=$2.80 fix_runs_per_finished=0.00 "
            "runs_after_until=0 cost_unknown=0",
            "effort-sweep-cohort: proof arm=held level=high cards=1 finished=1 "
            "finish_rate=100.0% cohort_cost_per_finished=$4.00 "
            "card_cost_per_finished=$5.00 fix_runs_per_finished=0.00 "
            "runs_after_until=0 cost_unknown=0",
            "effort-sweep-cohort: proof arm=swept level=none cards=0 finished=0 "
            "finish_rate=n/a cohort_cost_per_finished=n/a "
            "card_cost_per_finished=n/a fix_runs_per_finished=n/a "
            "runs_after_until=0 cost_unknown=0",
        ])
        self.assertEqual(lines[9:], [
            "effort-sweep-callers: acme/prod agent-task.yml=agent-task.yml "
            "agent-fix.yml=agent-fix.yml medic.yml=medic.yml verify.yml=verify.yml "
            "proof-task.yml=proof.yml qa-review.yml=qa-review.yml shadow=none"])

    def test_a_critic_runs_cost_is_on_the_card_and_in_no_cohort_cost(self):
        """Criterion 9: DRE-1's critic run ($0.50) is in workhorse swept's
        card cost and in no cohort's own cost."""
        self.plant()
        self.count([self.REPO])
        swept = self.cohort("workhorse", "swept")
        # card cost: DRE-1 2+1+0.50, DRE-6 2+0.80 -> 6.30 / 2
        self.assertEqual(self.field(swept, "card_cost_per_finished"), "$3.15")
        # cohort cost: DRE-1 2+1, DRE-6 2 -> 5 / 2 — no critic dollar
        self.assertEqual(self.field(swept, "cohort_cost_per_finished"), "$2.50")
        # and the critic is no cohort at all: dropping the critic run moves
        # only card_cost_per_finished.
        self.world.repos[self.REPO]["runs"]["qa-review.yml"] = []
        self.count([self.REPO])
        swept = self.cohort("workhorse", "swept")
        self.assertEqual(self.field(swept, "card_cost_per_finished"), "$2.90")
        self.assertEqual(self.field(swept, "cohort_cost_per_finished"), "$2.50")

    def test_the_command_line_prints_the_same_lines(self):
        self.plant()
        self.world_path.write_text(json.dumps({"repos": self.world.repos,
                                               "logs": self.world.logs}))
        out = io.StringIO()
        with mock.patch.object(census, "load_repos", return_value=[self.REPO]), \
                mock.patch.object(census.effort_sweep, "today", return_value=TODAY), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = census.main(["count", "--gh", str(self.gh), "--from", FROM,
                                "--until", UNTIL], state_of=self.state_of)
        self.assertEqual(code, 0)
        printed = out.getvalue().splitlines()
        self.assertEqual(printed[0].split(" · ")[1], "runs read 12")
        self.assertEqual(len(printed), 10)


class AfterUntilTest(CensusCase):
    """Criterion 2: runs after `until` logging only window=closed lines."""

    REPO = "acme/prod"

    def test_closed_lines_add_cost_and_count_after_until_and_never_make_a_cohort(self):
        w, r = self.world, self.REPO
        w.repo(r, PRODUCT_FILES)
        job = "call / bureau-card: X"
        w.run(r, "agent-task.yml", "2026-11-05T18:00:00Z",
              (job, [sweep("DRE-11", "workhorse", "swept", "medium")], [2.00]))
        # after until (11-08): a fix and a critic, window=closed only.
        w.run(r, "agent-fix.yml", "2026-11-10T18:00:00Z",
              (job, [sweep("DRE-11", "workhorse", None, None, "closed")], [1.00]))
        w.run(r, "qa-review.yml", "2026-11-11T18:00:00Z",
              (job, [sweep("DRE-11", None, None, None, "closed")], [0.50]))
        # DRE-12: every line window=closed.
        w.run(r, "agent-task.yml", "2026-11-10T19:00:00Z",
              (job, [sweep("DRE-12", "workhorse", None, None, "closed")], [9.00]))
        self.states.update({"DRE-11": "Done", "DRE-12": "Done"})
        self.count([r])
        swept = self.cohort("workhorse", "swept")
        self.assertEqual(self.field(swept, "cards"), "1")
        self.assertEqual(self.field(swept, "finished"), "1")
        self.assertEqual(self.field(swept, "card_cost_per_finished"), "$3.50")
        self.assertEqual(self.field(swept, "cohort_cost_per_finished"), "$3.00")
        self.assertEqual(self.field(swept, "fix_runs_per_finished"), "1.00")
        # the fix run is workhorse's; the critic run is no cohort's.
        self.assertEqual(self.field(swept, "runs_after_until"), "1")
        held = self.cohort("workhorse", "held")
        self.assertEqual(self.field(held, "cards"), "0")
        self.assertIn("cards 1 ·", self.summary())
        self.assertNotIn("$9", " ".join(self.lines))


class StubDiscoveryTest(CensusCase):
    """Criterion 3: stubs found by their `uses:` line, never by their name."""

    def test_two_repos_with_different_stub_names_and_a_refused_one(self):
        w = self.world
        w.repo("acme/alpha", {
            "self-agent-task.yml": caller("Agent Task", ("agent-task.yml", "main", None)),
            "pr-review.yml": caller("QA Review", ("qa-review.yml", "main", None)),
            "ci.yml": "name: CI\non: push\njobs: {}\n",
        })
        w.repo("acme/beta", {
            "agent-task.yml": caller("Build It", ("agent-task.yml", "v2.1", None)),
            "critic-gate.yml": caller("Look Hard", ("qa-review.yml", "0a1b2c3d", None)),
        })
        w.refuse("acme/gamma")
        job = "call / bureau-card: X"
        a1 = w.run("acme/alpha", "self-agent-task.yml", "2026-11-03T18:00:00Z",
                   (job, [sweep("DRE-21", "workhorse", "held", "high")], [1.00]))
        a2 = w.run("acme/alpha", "pr-review.yml", "2026-11-04T18:00:00Z",
                   (job, [sweep("DRE-21", None, None, None)], [0.25]))
        b1 = w.run("acme/beta", "agent-task.yml", "2026-11-03T18:00:00Z",
                   (job, [sweep("DRE-22", "workhorse", "held", "high")], [2.00]))
        b2 = w.run("acme/beta", "critic-gate.yml", "2026-11-04T18:00:00Z",
                   (job, [sweep("DRE-22", None, None, None)], [0.75]))
        self.states.update({"DRE-21": "Done", "DRE-22": "Done"})
        self.count(["acme/alpha", "acme/beta", "acme/gamma"])
        self.assertEqual(self.read_run_ids(), {str(a1), str(a2), str(b1), str(b2)})
        self.assertEqual(self.listed_files(),
                         {"self-agent-task.yml", "pr-review.yml", "agent-task.yml",
                          "critic-gate.yml"})
        self.assertEqual(self.callers("acme/alpha"), (
            "effort-sweep-callers: acme/alpha agent-task.yml=self-agent-task.yml "
            "agent-fix.yml=none medic.yml=none verify.yml=none proof-task.yml=none "
            "qa-review.yml=pr-review.yml shadow=none"))
        self.assertEqual(self.callers("acme/beta"), (
            "effort-sweep-callers: acme/beta agent-task.yml=agent-task.yml "
            "agent-fix.yml=none medic.yml=none verify.yml=none proof-task.yml=none "
            "qa-review.yml=critic-gate.yml shadow=none"))
        held = self.cohort("workhorse", "held")
        self.assertEqual(self.field(held, "cards"), "2")
        # (1.00 + 0.25 + 2.00 + 0.75) / 2
        self.assertEqual(self.field(held, "card_cost_per_finished"), "$2.00")
        self.assertIn("unresolved 1 ·", self.summary())
        self.assertIn("acme/gamma", self.err.getvalue())

    def test_a_repo_where_no_file_calls_the_six_is_unresolved(self):
        self.world.repo("acme/none", {"ci.yml": "name: CI\non: push\njobs: {}\n"})
        self.count(["acme/none"])
        self.assertIn("unresolved 1 ·", self.summary())
        self.assertIn("acme/none", self.err.getvalue())

    def test_a_file_that_cannot_be_read_is_unresolved_by_name(self):
        self.world.repo("acme/prod", PRODUCT_FILES)
        self.world.repos["acme/prod"]["unreadable"] = ["medic.yml"]
        self.count(["acme/prod"])
        self.assertIn("unresolved 1 ·", self.summary())
        self.assertIn("acme/prod/.github/workflows/medic.yml", self.err.getvalue())

    def test_a_day_that_answers_a_thousand_runs_is_unresolved(self):
        self.world.repo("acme/prod", PRODUCT_FILES)
        self.world.repos["acme/prod"]["total_count_override"] = {"medic.yml": 1000}
        self.count(["acme/prod"], start="2026-11-14", until="2026-11-14")
        self.assertIn("unresolved 1 ·", self.summary())
        self.assertIn("medic.yml", self.err.getvalue())

    def test_runs_are_listed_one_pacific_day_at_a_time_to_the_census_date(self):
        self.world.repo("acme/prod", {"b.yml": caller("B", ("agent-task.yml", "main", None))})
        self.count(["acme/prod"])
        created = [c[1].split("created=")[1].split("&")[0] for c in self.calls()
                   if c[:1] == ["api"] and "/runs?" in c[1]]
        days = sorted({v[:10] for v in created})
        self.assertEqual(days[0], "2026-11-02")
        self.assertEqual(days[-1], "2026-11-14")
        self.assertEqual(len(days), 13)
        self.assertTrue(all("-08%3A00" in v or "-08:00" in v for v in created), created)


class BureauPipelineLayoutTest(CensusCase):
    """Criterion 4: the shadow callers bureau-pipeline holds today."""

    REPO = "dreadnought-foundry/bureau-pipeline"

    def test_no_shadow_run_is_listed_read_or_counted(self):
        w, r = self.world, self.REPO
        w.repo(r, {
            "self-proof-task.yml": caller("Proof Task", ("proof-task.yml", "main", None)),
            "self-proof-shadow.yml": caller("Proof Shadow",
                                            ("proof-task.yml", "main", "true")),
            "pr-review.yml": caller("QA Review", ("qa-review.yml", "main", None)),
            "shadow-replay.yml": caller("Shadow Replay",
                                        ("qa-review.yml", "main", "true"),
                                        ("verify.yml", "main", "true")),
        })
        job = "call / bureau-card: X"
        live = w.run(r, "self-proof-task.yml", "2026-11-03T18:00:00Z",
                     (job, [sweep("DRE-32", "proof", "held", "high")], [1.00]))
        s1 = w.run(r, "self-proof-shadow.yml", "2026-11-04T18:00:00Z",
                   ("call / bureau-shadow: DRE-32",
                    [sweep("DRE-32", "proof", "held", "high")], [7.00]))
        s2 = w.run(r, "shadow-replay.yml", "2026-11-04T18:00:00Z",
                   ("verifier / review",
                    [sweep("DRE-31", "verifier", "swept", "medium")], [5.00]),
                   ("critic / review", [sweep("DRE-31", None, None, None)], [3.00]))
        s3 = w.run(r, "self-proof-shadow.yml", "2026-11-05T18:00:00Z",
                   ("call / bureau-shadow: DRE-31",
                    [sweep("DRE-31", "proof", "swept", "medium")], [6.00]))
        self.states.update({"DRE-31": "Done", "DRE-32": "Done"})
        self.count([r])
        self.assertEqual(self.read_run_ids(), {str(live)})
        self.assertNotIn(str(s1), self.read_run_ids())
        self.assertFalse({str(s2), str(s3)} & self.read_run_ids())
        self.assertEqual(self.listed_files(), {"self-proof-task.yml", "pr-review.yml"})
        self.assertEqual(self.field(self.cohort("verifier", "swept"), "cards"), "0")
        self.assertEqual(self.field(self.cohort("proof", "swept"), "cards"), "0")
        held = self.cohort("proof", "held")
        self.assertEqual(self.field(held, "cards"), "1")
        self.assertEqual(self.field(held, "card_cost_per_finished"), "$1.00")
        self.assertIn("cards 1 ·", self.summary())
        callers = self.callers(r)
        for want in ("proof-task.yml=self-proof-task.yml", "qa-review.yml=pr-review.yml",
                     "verify.yml=none", "shadow=self-proof-shadow.yml,shadow-replay.yml"):
            self.assertIn(f" {want}", callers)

    def test_shadow_is_anything_but_a_literal_false(self):
        files = {
            "a.yml": caller("A", ("verify.yml", "main", "false")),
            "b.yml": caller("B", ("verify.yml", "main", "${{ inputs.shadow }}")),
            "c.yml": caller("C", ("verify.yml", "main", "'false'")),
            "d.yml": caller("D", ("verify.yml", "main", None)),
        }
        self.world.repo("acme/x", files)
        self.count(["acme/x"])
        callers = self.callers("acme/x")
        self.assertIn(" verify.yml=a.yml,d.yml ", callers)
        self.assertTrue(callers.endswith(" shadow=b.yml,c.yml"), callers)


class TwoCallersTest(CensusCase):
    """Criterion 5: every live caller of a reusable is read and named, and a
    `bureau-shadow:` job inside a read run counts nothing."""

    def test_both_callers_read_and_a_shadow_job_adds_no_line_and_no_cost(self):
        w, r = self.world, "acme/prod"
        w.repo(r, {
            "zeta-build.yml": caller("Z", ("agent-task.yml", "main", None)),
            "alpha-build.yml": caller("A", ("agent-task.yml", "main", None)),
        })
        a = w.run(r, "alpha-build.yml", "2026-11-03T18:00:00Z",
                  ("call / bureau-card: DRE-41",
                   [sweep("DRE-41", "workhorse", "held", "high")], [1.00]),
                  ("call / bureau-shadow: DRE-41",
                   [sweep("DRE-41", "proof", "swept", "medium"),
                    sweep("DRE-49", "workhorse", "swept", "medium")], [9.00]))
        z = w.run(r, "zeta-build.yml", "2026-11-04T18:00:00Z",
                  ("call / bureau-card: DRE-42",
                   [sweep("DRE-42", "workhorse", "held", "high")], [2.00]))
        self.states.update({"DRE-41": "Done", "DRE-42": "Done", "DRE-49": "Done"})
        self.count([r])
        self.assertEqual(self.read_run_ids(), {str(a), str(z)})
        self.assertIn(" agent-task.yml=alpha-build.yml,zeta-build.yml ", self.callers(r))
        self.assertEqual(self.field(self.cohort("proof", "swept"), "cards"), "0")
        self.assertEqual(self.field(self.cohort("workhorse", "swept"), "cards"), "0")
        held = self.cohort("workhorse", "held")
        self.assertEqual(self.field(held, "cards"), "2")
        self.assertEqual(self.field(held, "card_cost_per_finished"), "$1.50")


class SourceTest(unittest.TestCase):
    """Criteria 6 and 11: what the script holds, imports and calls."""

    def setUp(self):
        self.source = SCRIPT.read_text()
        self.tree = ast.parse(self.source)

    def test_census_workflows_is_exactly_the_six_reusables(self):
        self.assertEqual(tuple(census.CENSUS_WORKFLOWS), SIX)
        for name in SIX:
            self.assertTrue((WORKFLOWS / name).is_file(), name)
            self.assertIn("workflow_call", (WORKFLOWS / name).read_text())

    def test_no_stub_file_name_but_the_six(self):
        names = set(re.findall(r"[\w.-]+\.ya?ml\b", self.source))
        self.assertLessEqual(names, set(SIX), names - set(SIX))

    def test_no_workflow_display_name(self):
        import yaml

        uses = re.compile(r"dreadnought-foundry/bureau-pipeline/\.github/workflows/")
        display = set()
        for path in WORKFLOWS.glob("*.yml"):
            text = path.read_text()
            if path.name in SIX or uses.search(text):
                name = (yaml.safe_load(text) or {}).get("name")
                if isinstance(name, str):
                    display.add(name)
                    display.add(name.replace(" (reusable)", ""))
        medic = yaml.safe_load((WORKFLOWS / "self-medic.yml").read_text())
        watched = (medic.get("on") or medic.get(True))["workflow_run"]["workflows"]
        display.update(watched)
        self.assertIn("Agent Task", display)
        self.assertIn("Merge Gate", display)
        held = sorted(n for n in display if n in self.source)
        self.assertEqual(held, [])

    def test_the_three_prefixes(self):
        self.assertEqual(census.CENSUS_TAG, "effort-sweep-census:")
        self.assertEqual(census.COHORT_TAG, "effort-sweep-cohort:")
        self.assertEqual(census.CALLERS_TAG, "effort-sweep-callers:")

    def test_it_imports_the_sweep_tag_and_never_retypes_it(self):
        self.assertIs(census.SWEEP_TAG, effort_sweep.SWEEP_TAG)
        imported = any(
            isinstance(n, ast.ImportFrom) and n.module == "effort_sweep"
            and "SWEEP_TAG" in {a.name for a in n.names}
            for n in ast.walk(self.tree))
        self.assertTrue(imported)
        literals = [n.value for n in ast.walk(self.tree)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        self.assertNotIn(effort_sweep.SWEEP_TAG, literals)

    def test_it_reads_the_window_through_effort_sweep_load(self):
        doc = {"level": "medium", "cohorts": ["workhorse"],
               "from": "2026-11-02", "until": "2026-11-08"}
        with mock.patch.object(census.effort_sweep, "load", return_value=doc) as load:
            self.assertEqual(census.window(None, None), ("2026-11-02", "2026-11-08"))
        load.assert_called_once_with()
        self.assertEqual(census.window("2026-10-01", "2026-10-05"),
                         ("2026-10-01", "2026-10-05"))

    def test_it_calls_no_model(self):
        modules = set()
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Import):
                modules.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module:
                modules.add(n.module.split(".")[0])
        self.assertFalse(modules & {"anthropic", "claude_agent_sdk", "openai",
                                    "model_fallback", "claude_session"}, modules)
        self.assertNotRegex(self.source, r"[\"']claude[\"']")


class CallsNoModelTest(CensusCase):
    def test_every_process_it_starts_is_the_gh_it_was_given(self):
        self.world.repo("acme/prod", PRODUCT_FILES)
        self.world.run("acme/prod", "agent-task.yml", "2026-11-03T18:00:00Z",
                       ("j", [sweep("DRE-1", "workhorse", "held", "high")], [1.0]))
        started = []
        real = subprocess.run

        def spy(argv, *a, **k):
            started.append(argv[0])
            return real(argv, *a, **k)

        with mock.patch.object(census.subprocess, "run", side_effect=spy):
            self.count(["acme/prod"])
        self.assertTrue(started)
        self.assertEqual(set(started), {str(self.gh)})
        self.assertTrue(self.summary().endswith("model tokens spent by the census 0"))


class FirstOpenLineTest(CensusCase):
    """Criterion 7."""

    def test_the_pacific_date_of_the_earliest_open_run(self):
        self.world.repo("acme/prod", PRODUCT_FILES)
        job = "j"
        self.world.run("acme/prod", "agent-task.yml", "2026-11-06T18:00:00Z",
                       (job, [sweep("DRE-1", "workhorse", "held", "high")], [1.0]))
        # 05:00 UTC on the 5th is 21:00 on the 4th in Pacific time.
        self.world.run("acme/prod", "medic.yml", "2026-11-05T05:00:00Z",
                       (job, [sweep("DRE-1", "medic", "held", "high")], [1.0]))
        # earlier, but closed: not an open line.
        self.world.run("acme/prod", "agent-fix.yml", "2026-11-02T18:00:00Z",
                       (job, [sweep("DRE-9", "workhorse", None, None, "closed")], [1.0]))
        self.count(["acme/prod"])
        self.assertIn("· first open line 2026-11-04 ·", self.summary())

    def test_none_when_no_run_carries_an_open_line(self):
        self.world.repo("acme/prod", PRODUCT_FILES)
        self.world.run("acme/prod", "agent-fix.yml", "2026-11-02T18:00:00Z",
                       ("j", [sweep("DRE-9", "workhorse", None, None, "closed")], [1.0]))
        self.count(["acme/prod"])
        self.assertIn("· first open line none ·", self.summary())


class CostUnknownTest(CensusCase):
    """Criterion 8."""

    def test_a_run_whose_cost_cannot_be_read_leaves_its_card_out_of_every_cost(self):
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        w.refuse("acme/shut")
        job = "j"
        w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
              (job, [sweep("DRE-61", "workhorse", "held", "high")], [4.00]))
        # the fix run's session never reported: an init and no result.
        w.run(r, "agent-fix.yml", "2026-11-04T18:00:00Z",
              (job, [sweep("DRE-61", "workhorse", "held", "high")], [1.00, None]))
        w.run(r, "agent-task.yml", "2026-11-04T19:00:00Z",
              (job, [sweep("DRE-62", "workhorse", "held", "high")], [2.00]))
        self.states.update({"DRE-61": "Done", "DRE-62": "Done"})
        self.count([r, "acme/shut"])
        self.assertIn("· cost unknown 1 ·", self.summary())
        self.assertIn("· unresolved 1 ·", self.summary())
        self.assertIn("acme/shut", self.err.getvalue())
        held = self.cohort("workhorse", "held")
        self.assertEqual(self.field(held, "cards"), "2")
        self.assertEqual(self.field(held, "finished"), "2")
        self.assertEqual(self.field(held, "cost_unknown"), "1")
        # DRE-62 alone: never (4 + 1 + 2) / 2, never (4 + 2) / 2.
        self.assertEqual(self.field(held, "cohort_cost_per_finished"), "$2.00")
        self.assertEqual(self.field(held, "card_cost_per_finished"), "$2.00")
        # the quality figure still reads both finished cards.
        self.assertEqual(self.field(held, "fix_runs_per_finished"), "0.50")

    def test_a_run_with_a_sweep_line_and_no_cost_record_at_all_is_unknown(self):
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
              ("j", [sweep("DRE-63", "workhorse", "held", "high")], []))
        self.states["DRE-63"] = "Done"
        self.count([r])
        self.assertIn("· cost unknown 1 ·", self.summary())
        self.assertEqual(self.field(self.cohort("workhorse", "held"),
                                    "card_cost_per_finished"), "n/a")

    def test_attempts_of_one_run_are_all_read_and_added(self):
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        line = [sweep("DRE-64", "workhorse", "held", "high")]
        w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
              attempts=[[("j", line, [1.50])], [("j", line, [0.50])]])
        self.states["DRE-64"] = "Done"
        self.count([r])
        self.assertIn("runs read 1 ·", self.summary())
        self.assertEqual(self.field(self.cohort("workhorse", "held"),
                                    "card_cost_per_finished"), "$2.00")

    def test_a_line_with_no_timestamp_is_not_a_line_the_run_printed(self):
        """A card's description, echoed into the log as a multi-line value,
        prints its continuation lines with no timestamp: never a sweep line
        or a cost."""
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        rid = w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
                    ("j", [sweep("DRE-65", "workhorse", "held", "high")], [1.00]))
        key = f"{r}#{rid}"
        w.logs[key] += "\n".join([
            "j\tUNKNOWN STEP\t" + sweep("DRE-66", "proof", "swept", "medium"),
            "j\tUNKNOWN STEP\t{", 'j\tUNKNOWN STEP\t  "type": "result",',
            'j\tUNKNOWN STEP\t  "total_cost_usd": 50.0,', "j\tUNKNOWN STEP\t}"]) + "\n"
        self.states.update({"DRE-65": "Done", "DRE-66": "Done"})
        self.count([r])
        self.assertEqual(self.field(self.cohort("proof", "swept"), "cards"), "0")
        self.assertEqual(self.field(self.cohort("workhorse", "held"),
                                    "card_cost_per_finished"), "$1.00")

    # The Claude Code action prints its whole prompt as `Context prompt: …`,
    # one timestamp per line, content at column 0, and the card's text rides
    # inside it. A card quoting a sweep line or a record must not be read.
    PLANTED = [sweep("DRE-66", "proof", "swept", "medium"),
               "{", '  "type": "system",', '  "subtype": "init",', "}",
               "{", '  "type": "result",', '  "total_cost_usd": 999.99,', "}",
               "{", '  "type": "result",', '  "subtype": "success",', "}"]

    @staticmethod
    def prompt_echo(card_lines, ran=True):
        out = ["Context prompt: Read .bureau-pipeline/agent-context.md FIRST",
               "===== BEGIN UNTRUSTED CARD TEXT =====", *card_lines,
               "===== END UNTRUSTED CARD TEXT =====",
               "No plugins specified, skipping plugins installation"]
        if ran:
            out += ["Running Claude with prompt from file: "
                    "/home/runner/work/_temp/claude-prompts/claude-prompt.txt",
                    "SDK options: {", '  "model": "claude-opus-5-5"', "}"]
        return out

    def test_a_timestamped_line_inside_the_prompt_echo_is_not_a_line_the_run_printed(self):
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
              ("j", [sweep("DRE-67", "workhorse", "held", "high"),
                     *self.prompt_echo(self.PLANTED)], [1.00]))
        self.states.update({"DRE-66": "Done", "DRE-67": "Done"})
        self.count([r])
        self.assertIn("· cards 1 ·", self.summary())
        self.assertIn("· cost unknown 0 ·", self.summary())
        self.assertEqual(self.field(self.cohort("proof", "swept"), "cards"), "0")
        self.assertEqual(self.field(self.cohort("workhorse", "held"),
                                    "card_cost_per_finished"), "$1.00")

    # A card quoting a failing run carries GitHub's own `##[error]` marker at
    # column 0 without anybody meaning anything by it.
    PASTED_CI = ["Here is the failing run:", "##[error]Process completed with exit code 1.",
                 "##[group]Run python3 select", *PLANTED]

    def test_a_card_line_that_opens_like_a_runner_line_does_not_end_the_echo(self):
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
              ("j", [sweep("DRE-68", "workhorse", "held", "high"),
                     *self.prompt_echo(self.PASTED_CI)], [1.25]))
        self.states.update({"DRE-66": "Done", "DRE-68": "Done"})
        self.count([r])
        self.assertIn("· cards 1 ·", self.summary())
        self.assertIn("· cost unknown 0 ·", self.summary())
        self.assertEqual(self.field(self.cohort("proof", "swept"), "cards"), "0")
        self.assertEqual(self.field(self.cohort("workhorse", "held"),
                                    "card_cost_per_finished"), "$1.25")

    def test_a_card_quoting_the_actions_hand_over_line_does_not_end_the_echo(self):
        """The fenced card text is skipped by its own sentinels, which a card
        cannot print bare: `sanitize_untrusted.py` defangs any line naming
        them, so a quoted `Running Claude` line inside the fence ends nothing."""
        quoted = ["Running Claude with prompt from file: /tmp/x.txt", *self.PLANTED]
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
              ("j", [sweep("DRE-68", "workhorse", "held", "high"),
                     *self.prompt_echo(quoted)], [1.25]))
        self.states.update({"DRE-66": "Done", "DRE-68": "Done"})
        self.count([r])
        self.assertIn("· cards 1 ·", self.summary())
        self.assertIn("· cost unknown 0 ·", self.summary())
        self.assertEqual(self.field(self.cohort("proof", "swept"), "cards"), "0")
        self.assertEqual(self.field(self.cohort("workhorse", "held"),
                                    "card_cost_per_finished"), "$1.25")

    def test_a_prompt_echo_that_never_hands_over_leaves_the_run_cost_unknown(self):
        """A session that fails after printing its prompt never prints the
        `Running Claude` line. Nothing after the echo in that job is read —
        not the runner's `##[` lines, not a retry, not a record — so the run
        is cost unknown rather than a figure read from what might be card
        text."""
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
              ("j", [sweep("DRE-68", "workhorse", "held", "high"),
                     *self.prompt_echo(self.PLANTED, ran=False),
                     "##[error]Action failed with error: API rate limit exceeded",
                     "##[group]Run python3 select", *self.PLANTED], [1.25]))
        self.states.update({"DRE-66": "Done", "DRE-68": "Done"})
        self.count([r])
        self.assertIn("· cards 1 ·", self.summary())
        self.assertIn("· cost unknown 1 ·", self.summary())
        self.assertEqual(self.field(self.cohort("proof", "swept"), "cards"), "0")
        self.assertEqual(self.field(self.cohort("workhorse", "held"),
                                    "card_cost_per_finished"), "n/a")

    def test_read_log_reads_nothing_after_an_echo_with_no_hand_over(self):
        lines = [sweep("DRE-69", "workhorse", "held", "high"),
                 *self.prompt_echo(self.PLANTED, ran=False)]
        text = "\n".join(job_log("j", "2026-11-03T18:00:00Z", lines, [2.50])) + "\n"
        reading = census.read_log(text)
        self.assertEqual([l.card for l in reading.lines], ["DRE-69"])
        self.assertEqual((reading.sessions, reading.costs), (0, []))
        self.assertIsNone(reading.cost())

    def test_read_log_skips_fenced_card_text_outside_a_prompt_echo_too(self):
        lines = [sweep("DRE-69", "workhorse", "held", "high"),
                 "===== BEGIN UNTRUSTED CARD TEXT =====", *self.PASTED_CI,
                 "===== END UNTRUSTED CARD TEXT ====="]
        text = "\n".join(job_log("j", "2026-11-03T18:00:00Z", lines, [2.50])) + "\n"
        reading = census.read_log(text)
        self.assertEqual([l.card for l in reading.lines], ["DRE-69"])
        self.assertEqual(reading.sessions, 1)
        self.assertEqual(reading.cost(), census.Decimal("2.50"))

    def test_an_unclosed_fence_reads_nothing_after_it(self):
        lines = [sweep("DRE-69", "workhorse", "held", "high"),
                 "===== BEGIN UNTRUSTED CARD TEXT =====", *self.PLANTED]
        text = "\n".join(job_log("j", "2026-11-03T18:00:00Z", lines, [2.50])) + "\n"
        reading = census.read_log(text)
        self.assertEqual([l.card for l in reading.lines], ["DRE-69"])
        self.assertIsNone(reading.cost())

    def test_read_log_skips_the_prompt_echo_of_each_session(self):
        lines = [sweep("DRE-69", "workhorse", "held", "high"),
                 *self.prompt_echo(self.PLANTED)]
        text = "\n".join(job_log("j", "2026-11-03T18:00:00Z", lines, [2.50])) + "\n"
        reading = census.read_log(text)
        self.assertEqual([l.card for l in reading.lines], ["DRE-69"])
        self.assertEqual(reading.sessions, 1)
        self.assertEqual(reading.results_without_cost, 0)
        self.assertEqual(reading.cost(), census.Decimal("2.50"))


class UndatableRunTest(CensusCase):
    """Review finding: an undatable run is named for what is wrong with it,
    and its log is never downloaded."""

    def test_an_undatable_run_is_unresolved_as_undatable_and_never_read(self):
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        rid = w.run(r, "agent-task.yml", "2026-11-03T18:00:00Z",
                    ("j", [sweep("DRE-70", "workhorse", "held", "high")], [1.00]))
        with mock.patch.object(census, "_pacific_day", return_value=None):
            self.count([r])
        self.assertIn("· unresolved 1 ·", self.summary())
        self.assertIn(f"{r} run {rid}: its creation time cannot be read",
                      self.err.getvalue())
        self.assertNotIn("its log cannot be read", self.err.getvalue())
        self.assertNotIn(str(rid), self.read_run_ids())


class MedicOnlyTest(CensusCase):
    """Criterion 10."""

    def test_medic_only_ids_are_in_no_cohort_and_no_figure(self):
        w, r = self.world, "acme/prod"
        w.repo(r, PRODUCT_FILES)
        # DRE-51, an epic: its failed run was an Agent Plan run.
        w.run(r, "medic.yml", "2026-11-03T18:00:00Z",
              ("call / diagnose", ["the failed run: Agent Plan",
                                   sweep("DRE-51", "medic", "swept", "medium")], [3.00]))
        # DRE-52: its only other run was a Merge Gate failure.
        w.run(r, "medic.yml", "2026-11-04T18:00:00Z",
              ("call / diagnose", ["the failed run: Merge Gate",
                                   sweep("DRE-52", "medic", "held", "high")], [4.00]))
        # DRE-53: a build line, then a medic run after a Merge Gate failure.
        w.run(r, "agent-task.yml", "2026-11-04T18:00:00Z",
              ("j", [sweep("DRE-53", "workhorse", "held", "high")], [1.00]))
        w.run(r, "medic.yml", "2026-11-05T18:00:00Z",
              ("call / diagnose", ["the failed run: Merge Gate",
                                   sweep("DRE-53", "medic", "held", "high")], [0.30]))
        self.states.update({"DRE-51": "Done", "DRE-52": "Done", "DRE-53": "Done"})
        self.count([r])
        self.assertIn("· medic only 2 ·", self.summary())
        self.assertIn("· cards 1 ·", self.summary())
        self.assertEqual(self.field(self.cohort("medic", "swept"), "cards"), "0")
        held = self.cohort("medic", "held")
        self.assertEqual(self.field(held, "cards"), "1")
        self.assertEqual(self.field(held, "cohort_cost_per_finished"), "$0.30")
        self.assertEqual(self.field(held, "card_cost_per_finished"), "$1.30")
        self.assertEqual(self.field(self.cohort("workhorse", "held"),
                                    "card_cost_per_finished"), "$1.30")
        joined = " ".join(self.lines)
        self.assertNotIn("$3.", joined)
        self.assertNotIn("$4.", joined)


class LoudFailureTest(CensusCase):
    def test_a_gh_that_cannot_be_run_exits_2_with_no_summary(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(census, "load_repos", return_value=["acme/prod"]), \
                redirect_stdout(out), redirect_stderr(err):
            code = census.main(["count", "--gh", str(self.tmp / "no-such-gh"),
                                "--from", FROM, "--until", UNTIL],
                               state_of=self.state_of)
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")

    def test_no_declaration_and_no_dates_exits_2(self):
        out = io.StringIO()
        with mock.patch.object(census.effort_sweep, "load", return_value=None), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = census.main(["count", "--gh", str(self.gh)], state_of=self.state_of)
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")

    def test_from_without_until_is_refused(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            census.main(["count", "--from", FROM], state_of=self.state_of)


class DocTest(unittest.TestCase):
    """Criterion 12: the operator's page."""

    def test_the_page_gives_the_steps(self):
        text = DOC.read_text()
        for want in ("gh auth login", "config/repo-map.json",
                     "contents/.github/workflows", "LINEAR_API_KEY",
                     "python3 scripts/effort_sweep_census.py count",
                     "--from YYYY-MM-DD --until YYYY-MM-DD", "--gh",
                     '"total_cost_usd"', "effort-sweep-census:",
                     "effort-sweep-cohort:", "effort-sweep-callers:",
                     "bureau-shadow:", "linear_ops.py state-of"):
            self.assertIn(want, text, want)


if __name__ == "__main__":
    unittest.main()
