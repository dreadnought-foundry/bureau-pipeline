"""DRE-9931 — the untrusted-tags census, driven end to end against a stub `gh`
and a stub `linear_ops.py`.

The census turns the `untrusted-tags: card=<DRE-N> state=<on|off>` run line
(the sibling card of epic DRE-9851) into the epic's reading: build pass rate
and cost per finished card for the cards first built in the 14 days before the
switch date and the 14 days from it. It reuses `effort_sweep_census.py` by
import — callers, run lists, sessions and cost — and reads its own two lines
with a reader of its own that applies the same rules as `read_log`.

`gh` is a STUB EXECUTABLE named by `--gh`, never a mock of `subprocess`: it
answers from a JSON "world" the test writes and records every argv. Linear is
a stub `linear_ops.py` that answers `state-of` from a JSON file and fails for
a card it does not know, put in place of the real one through
`effort_sweep_census.LINEAR_OPS` (which `linear_state` runs).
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
SCRIPT = SCRIPTS / "untrusted_tags_census.py"
DOC = ROOT / "docs" / "untrusted-tags-census.md"

sys.path.insert(0, str(SCRIPTS))

import effort_sweep_census  # noqa: E402
import untrusted_tags  # noqa: E402
import untrusted_tags_census as census  # noqa: E402
from effort_sweep_census import (  # noqa: E402
    FENCE_BEGIN, FENCE_END, PROMPT_ECHO, PROMPT_ECHO_END)

FROM = "2026-11-16"
BEFORE = "2026-11-02..2026-11-15"
AFTER = "2026-11-16..2026-11-29"
TODAY = date(2026, 11, 30)
MODEL = "claude-opus-5-5"
OTHER_MODEL = "claude-sonnet-5-5"
REPO = "acme/prod"
JOB = "call / bureau-card: X"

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
    if repo is None:
        fail()
    rest = "/".join(path[3:])
    files = repo.get("files", {})
    if rest == "contents/.github/workflows":
        print(json.dumps([{"name": n, "path": ".github/workflows/" + n,
                           "type": "file"} for n in sorted(files)]))
        sys.exit(0)
    if rest.startswith("contents/.github/workflows/"):
        name = rest.rsplit("/", 1)[1]
        if name not in files:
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
        print(json.dumps({"total_count": len(runs),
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

LINEAR_STUB = r'''#!/usr/bin/env python3
import json, os, sys
argv = sys.argv[1:]
with open(os.environ["LINEAR_LOG"], "a") as f:
    f.write(json.dumps(argv) + "\n")
states = json.load(open(os.environ["LINEAR_STATES"]))
if argv[:1] != ["state-of"] or len(argv) != 2 or argv[1] not in states:
    sys.stderr.write("linear_ops: cannot read the state\n")
    sys.exit(1)
print(states[argv[1]])
'''


# ----- building the world -------------------------------------------------

def caller(name: str, reusable: str, shadow: str | None = None) -> str:
    out = [f"name: {name}", "on:", "  workflow_dispatch:", "jobs:", "  call:",
           f"    uses: dreadnought-foundry/bureau-pipeline/.github/workflows/{reusable}@main"]
    if shadow is not None:
        out += ["    with:", "      pipeline_ref: main", f"      shadow: {shadow}"]
    out += ["    secrets: inherit"]
    return "\n".join(out) + "\n"


FILES = {
    "build.yml": caller("Agent Task", "agent-task.yml"),
    "fix.yml": caller("Agent Fix", "agent-fix.yml"),
    "shadow.yml": caller("Proof Shadow", "proof-task.yml", "true"),
    "tests.yml": "name: Tests\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                 "    steps:\n      - uses: actions/checkout@v4\n",
}


def tags(card: str, state: str) -> str:
    return f"untrusted-tags: card={card} state={state}"


def effort(level: str = "high", model: str = MODEL, agent: str = "engineer") -> str:
    return (f"effort-level: agent={agent} group=workhorse model={model} "
            f"level={level} source=group")


def _stamp(created: str) -> str:
    return created.replace("Z", ".1234567Z")


def job_log(job: str, created: str, lines=(), costs=()) -> list[str]:
    """One job's lines as `gh run view --log` prints them: `lines` in the
    `Select model` step, then one Claude session per entry of `costs` (a
    number prints the init and result records, None an init and no result)."""
    stamp = _stamp(created)
    out = [f"{job}\tSelect model\t{stamp} ##[group]Run python3 select"]
    out += [f"{job}\tSelect model\t{stamp} {line}" for line in lines]
    for cost in costs:
        block = ["{", '  "type": "system",', '  "subtype": "init",',
                 f'  "model": "{MODEL}"', "}"]
        if cost is not None:
            block += ["{", '  "type": "result",', '  "subtype": "success",',
                      f'  "total_cost_usd": {cost},', '  "num_turns": 7', "}"]
        out += [f"{job}\tRun Claude\t{stamp} {b}" for b in block]
    return out


class World:
    def __init__(self):
        self.repos: dict = {}
        self.logs: dict = {}
        self._id = 7000

    def repo(self, full: str, files: dict) -> None:
        self.repos[full] = {"files": dict(files), "runs": {}}

    def run(self, full: str, file: str, created: str, *jobs, attempts=None) -> int:
        """A run of `file`, its log the jobs `(job, lines, costs)`; with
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
        for job, picked, costs in jobs:
            lines += job_log(job, created, picked, costs)
        return "\n".join(lines) + "\n"


class CensusCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.gh = self.tmp / "gh"
        self.gh.write_text(GH_STUB)
        self.gh.chmod(0o755)
        self.linear = self.tmp / "linear_ops.py"
        self.linear.write_text(LINEAR_STUB)
        self.world_path = self.tmp / "world.json"
        self.states_path = self.tmp / "states.json"
        self.gh_log = self.tmp / "gh-calls.jsonl"
        self.linear_log = self.tmp / "linear-calls.jsonl"
        self.gh_log.write_text("")
        self.linear_log.write_text("")
        self.switch = self.tmp / "untrusted-tags.json"
        self.switch.write_text(json.dumps({"from": None}))
        patches = [
            mock.patch.dict(os.environ, {"GH_WORLD": str(self.world_path),
                                         "GH_LOG": str(self.gh_log),
                                         "LINEAR_STATES": str(self.states_path),
                                         "LINEAR_LOG": str(self.linear_log)}),
            mock.patch.object(effort_sweep_census, "LINEAR_OPS", self.linear),
            mock.patch.object(untrusted_tags, "TAGS_PATH", self.switch),
            mock.patch.object(census, "census_day", return_value=TODAY),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.world = World()
        self.states: dict[str, str] = {}
        self.repos = [REPO]

    def main(self, *args: str) -> int:
        self.world_path.write_text(json.dumps({"repos": self.world.repos,
                                               "logs": self.world.logs}))
        self.states_path.write_text(json.dumps(self.states))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(census, "load_repos", return_value=list(self.repos)), \
                redirect_stdout(out), redirect_stderr(err):
            code = census.main(["count", "--gh", str(self.gh), *args])
        self.out = out.getvalue()
        self.err = err.getvalue()
        self.lines = self.out.splitlines()
        return code

    def count(self, *args: str) -> list[str]:
        code = self.main("--from", FROM, *args)
        self.assertEqual(code, 0, self.err)
        return self.lines

    def gh_calls(self) -> list[list[str]]:
        return [json.loads(l) for l in self.gh_log.read_text().splitlines() if l]

    def linear_calls(self) -> list[list[str]]:
        return [json.loads(l) for l in self.linear_log.read_text().splitlines() if l]

    def read_run_ids(self) -> set[str]:
        return {c[2] for c in self.gh_calls() if c[:2] == ["run", "view"]}

    def listed(self) -> set[tuple[str, str]]:
        """(caller file, Pacific day) for every run list asked for."""
        out = set()
        for c in self.gh_calls():
            if c[:1] == ["api"] and "/actions/workflows/" in c[1]:
                file = c[1].split("/actions/workflows/")[1].split("/")[0]
                day = c[1].split("created=")[1][:10]
                out.add((file, day))
        return out

    def line(self, tag: str) -> str:
        for line in self.lines:
            if line.startswith(tag):
                return line
        self.fail(f"no {tag} line: {self.lines}")

    def arm(self, name: str) -> str:
        return self.line(f"untrusted-tags-arm: arm={name} ")

    def field(self, line: str, key: str) -> str:
        m = re.search(rf"(?:^| ){re.escape(key)}=(\S+)", line)
        self.assertIsNotNone(m, f"{key} missing from {line}")
        return m.group(1)


# ----- the planted set ----------------------------------------------------

class PlantedCase(CensusCase):
    """One repo: an Agent Task caller, an Agent Fix caller and a shadow
    caller. Cards on both sides of `from`, a wrong-state card, a look-back
    card, fix runs, a `bureau-shadow:` job and card text in the log."""

    def build(self, card, state, created, costs, *extra_jobs, extra=()):
        return self.world.run(REPO, "build.yml", created,
                              (JOB, [effort(), tags(card, state), *extra], costs),
                              *extra_jobs)

    def fix(self, card, state, created, costs, level="high", model=MODEL):
        return self.world.run(REPO, "fix.yml", created,
                              (JOB, [effort(level, model), tags(card, state)], costs))

    def plant(self):
        self.world.repo(REPO, FILES)
        # before window (11-02..11-15), state=off.
        self.build("DRE-101", "off", "2026-11-05T18:00:00Z", [2.00])
        self.fix("DRE-101", "off", "2026-11-06T18:00:00Z", [1.00])
        self.build("DRE-102", "off", "2026-11-10T18:00:00Z", [3.00])
        # DRE-103's build log carries card text quoting the lines: in the
        # prompt echo, in the fence inside it, and in a fence outside it.
        self.build("DRE-103", "off", "2026-11-12T18:00:00Z", [1.50], extra=[
            f"{PROMPT_ECHO} Read .bureau-pipeline/agent-context.md FIRST",
            tags("DRE-996", "off"), effort("low"),
            FENCE_BEGIN, tags("DRE-998", "off"), effort("low"), FENCE_END,
            f"{PROMPT_ECHO_END} /home/runner/work/_temp/claude-prompt.txt",
            FENCE_BEGIN, tags("DRE-997", "off"), effort("max"), FENCE_END,
        ])
        # after window (11-16..11-29), state=on. DRE-201's build run carries
        # a `bureau-shadow:` job whose lines and cost are never read.
        self.build("DRE-201", "on", "2026-11-17T18:00:00Z", [2.50],
                   ("call / bureau-shadow: DRE-201",
                    [effort("low", OTHER_MODEL), tags("DRE-999", "on")], [8.00]))
        self.fix("DRE-201", "on", "2026-11-18T18:00:00Z", [0.50])
        self.fix("DRE-201", "on", "2026-11-19T18:00:00Z", [0.50])
        self.build("DRE-202", "on", "2026-11-20T18:00:00Z", [4.00])
        self.build("DRE-203", "on", "2026-11-21T18:00:00Z", [1.00])
        # first run in the after window, but its line says off: mismatched.
        self.build("DRE-301", "off", "2026-11-18T18:00:00Z", [5.00])
        # first run in the look-back days: no arm, even with a later run.
        self.build("DRE-401", "off", "2026-10-25T18:00:00Z", [7.00])
        self.build("DRE-401", "on", "2026-11-17T19:00:00Z", [6.00])
        # the shadow caller's run: never listed, never read.
        self.shadow_run = self.world.run(
            REPO, "shadow.yml", "2026-11-17T18:00:00Z",
            ("call / bureau-shadow: DRE-202",
             [effort("low", OTHER_MODEL), tags("DRE-202", "on")], [9.00]))
        self.states.update({
            "DRE-101": "Done", "DRE-102": "In Progress", "DRE-103": "Done",
            "DRE-201": "Done", "DRE-202": "Done", "DRE-203": "Canceled",
            "DRE-301": "Done", "DRE-401": "Done"})


class TheCountTest(PlantedCase):
    """Criteria 1 and 2."""

    def test_the_lines_in_the_contracts_shapes_and_order(self):
        self.plant()
        self.assertEqual(self.count(), [
            f"untrusted-tags-census: from {FROM} · before {BEFORE} · after {AFTER} · "
            "runs read 12 · unresolved 0 · cost unknown 0 · mismatched 1 · "
            "model tokens spent by the census 0",
            # DRE-101 ($2 + $1 fix) and DRE-103 ($1.50) finished, DRE-102 open:
            # 4.50 / 2, one fix run over two finished cards.
            "untrusted-tags-arm: arm=before cards=3 finished=2 open=1 pass_rate=66.7% "
            "cost_per_finished=$2.25 fix_runs_per_finished=0.50 cost_unknown=0",
            # DRE-201 ($2.50 + 2 x $0.50 fix) and DRE-202 ($4) finished,
            # DRE-203 Canceled: 7.50 / 2, two fix runs over two finished cards.
            "untrusted-tags-arm: arm=after cards=3 finished=2 open=0 pass_rate=66.7% "
            "cost_per_finished=$3.75 fix_runs_per_finished=1.00 cost_unknown=0",
            "untrusted-tags-effort: steady=yes pairs=1 moved=none",
            "untrusted-tags-callers: acme/prod agent-task.yml=build.yml "
            "agent-fix.yml=fix.yml medic.yml=none verify.yml=none proof-task.yml=none "
            "qa-review.yml=none shadow=shadow.yml",
        ])
        self.assertEqual(self.err, "")

    def test_the_wrong_state_card_is_mismatched_only_and_the_look_back_card_in_no_arm(self):
        self.plant()
        self.count()
        self.assertIn("· mismatched 1 ·", self.lines[0])
        asked = {c[1] for c in self.linear_calls()}
        self.assertEqual(asked, {"DRE-101", "DRE-102", "DRE-103",
                                 "DRE-201", "DRE-202", "DRE-203"})
        joined = "\n".join(self.lines)
        for dollars in ("$5.", "$6.", "$7.", "$13.", "$8.", "$9."):
            self.assertNotIn(dollars, joined)

    def test_the_look_back_days_are_listed_for_the_agent_task_caller_alone(self):
        """Without the look-back, DRE-401's first run would be its 11-17 run
        and it would sit in the after arm."""
        self.plant()
        self.count()
        listed = self.listed()
        self.assertIn(("build.yml", "2026-10-19"), listed)
        self.assertIn(("build.yml", "2026-11-01"), listed)
        self.assertNotIn(("build.yml", "2026-10-18"), listed)
        self.assertNotIn(("fix.yml", "2026-11-01"), listed)
        self.assertIn(("fix.yml", "2026-11-02"), listed)
        self.assertIn(("fix.yml", TODAY.isoformat()), listed)
        self.assertNotIn(("fix.yml", "2026-12-01"), listed)
        self.assertEqual({f for f, _ in listed}, {"build.yml", "fix.yml"})
        self.assertEqual(len({d for f, d in listed if f == "build.yml"}), 14 + 29)
        self.assertEqual(len({d for f, d in listed if f == "fix.yml"}), 29)

    def test_the_shadow_caller_and_the_shadow_job_are_not_read(self):
        self.plant()
        self.count()
        self.assertNotIn(str(self.shadow_run), self.read_run_ids())
        self.assertNotIn("shadow.yml", {f for f, _ in self.listed()})
        # DRE-999's line and the $8 session ride a `bureau-shadow:` job; read,
        # it would make a fourth after card and a second (agent, model) pair.
        self.assertEqual(self.field(self.arm("after"), "cards"), "3")
        self.assertEqual(self.field(self.arm("after"), "cost_per_finished"), "$3.75")
        self.assertIn("pairs=1 ", self.line("untrusted-tags-effort:"))


class CardTextTest(PlantedCase):
    """Criterion 3: card text in the log is never read."""

    def test_lines_in_a_fence_or_a_prompt_echo_are_not_read(self):
        self.plant()
        self.count()
        before = self.arm("before")
        self.assertEqual(self.field(before, "cards"), "3")
        asked = {c[1] for c in self.linear_calls()}
        self.assertFalse(asked & {"DRE-996", "DRE-997", "DRE-998"}, asked)
        self.assertEqual(self.line("untrusted-tags-effort:"),
                         "untrusted-tags-effort: steady=yes pairs=1 moved=none")

    def test_the_reader_applies_read_logs_rules(self):
        stamp = "2026-11-03T18:00:00.1234567Z"
        text = "\n".join([
            f"j\tSelect model\t{stamp} {tags('DRE-1', 'on')}",
            f"j\tSelect model\t{tags('DRE-2', 'on')}",                 # no stamp
            f"j\tSelect model\t{stamp} untrusted-tags-check: card=DRE-3 state=on",
            f"j\tSelect model\t{stamp} {tags('DRE-4', 'on')} trailing",  # not whole
            f"j\tSelect model\t{stamp} {tags('dre-5', 'on')}",
            f"j\tSelect model\t{stamp} {tags('DRE-6', 'maybe')}",
            f"x / bureau-shadow: DRE-7\tSelect model\t{stamp} {tags('DRE-7', 'on')}",
            f"j\tSelect model\t{stamp} {FENCE_BEGIN}",
            f"j\tSelect model\t{stamp} {tags('DRE-8', 'on')}",
            f"k\tSelect model\t{stamp} {tags('DRE-9', 'off')}",        # another job
            f"j\tSelect model\t{stamp} {FENCE_END}",
            f"j\tSelect model\t{stamp} {PROMPT_ECHO} hi",
            f"j\tSelect model\t{stamp} {tags('DRE-10', 'on')}",
            f"j\tSelect model\t{stamp} {PROMPT_ECHO_END} /tmp/p.txt",
            f"j\tSelect model\t{stamp} {tags('DRE-11', 'off')}",
            f"j\tSelect model\t{stamp} {effort('medium')}",
        ]) + "\n"
        reading = census.read_lines(text)
        self.assertEqual(reading.tags, [("DRE-1", "on"), ("DRE-9", "off"),
                                        ("DRE-11", "off")])
        self.assertEqual(reading.efforts, [("engineer", MODEL, "medium")])

    def test_an_echo_that_never_hands_over_reads_nothing_after_it(self):
        stamp = "2026-11-03T18:00:00.1234567Z"
        text = "\n".join([
            f"j\tSelect model\t{stamp} {PROMPT_ECHO} hi",
            f"j\tSelect model\t{stamp} ##[error]Action failed",
            f"j\tSelect model\t{stamp} {tags('DRE-1', 'on')}",
        ]) + "\n"
        self.assertEqual(census.read_lines(text).tags, [])


class EffortTest(PlantedCase):
    """Criterion 4."""

    def test_one_level_per_pair_is_steady(self):
        self.plant()
        self.count()
        self.assertEqual(self.line("untrusted-tags-effort:"),
                         "untrusted-tags-effort: steady=yes pairs=1 moved=none")

    def test_one_after_run_at_medium_moves_the_pair(self):
        self.plant()
        self.fix("DRE-202", "on", "2026-11-22T18:00:00Z", [0.25], level="medium")
        self.count()
        self.assertEqual(
            self.line("untrusted-tags-effort:"),
            "untrusted-tags-effort: steady=no pairs=1 "
            "moved=engineer/claude-opus-5-5:high|medium")

    def test_high_on_another_model_only_raises_pairs(self):
        self.plant()
        self.fix("DRE-202", "on", "2026-11-22T18:00:00Z", [0.25], model=OTHER_MODEL)
        self.count()
        self.assertEqual(self.line("untrusted-tags-effort:"),
                         "untrusted-tags-effort: steady=yes pairs=2 moved=none")

    def test_levels_are_listed_in_the_order_the_runs_were_created(self):
        self.plant()
        # created before every other run on an arm card, at medium.
        self.world.run(REPO, "build.yml", "2026-11-03T18:00:00Z",
                       (JOB, [effort("medium"), tags("DRE-104", "off")], [1.00]))
        self.states["DRE-104"] = "Done"
        self.count()
        self.assertTrue(self.line("untrusted-tags-effort:").endswith(
            "moved=engineer/claude-opus-5-5:medium|high"), self.lines)

    def test_a_run_outside_both_windows_does_not_move_the_pair(self):
        self.plant()
        self.fix("DRE-202", "on", "2026-11-30T18:00:00Z", [0.25], level="medium")
        self.count()
        self.assertIn("steady=yes ", self.line("untrusted-tags-effort:"))
        # its cost is still the card's.
        self.assertEqual(self.field(self.arm("after"), "cost_per_finished"), "$3.88")

    def test_an_arm_run_with_no_effort_line_is_unresolved_by_name(self):
        self.plant()
        rid = self.world.run(REPO, "fix.yml", "2026-11-22T18:00:00Z",
                             (JOB, [tags("DRE-202", "on")], [0.25]))
        self.count()
        self.assertIn("· unresolved 1 ·", self.lines[0])
        self.assertIn(f"{REPO} run {rid}", self.err)
        self.assertIn("effort-level", self.err)


class CostUnknownTest(PlantedCase):
    """Criterion 5."""

    def test_a_session_with_no_cost_leaves_its_finished_card_out(self):
        self.plant()
        # DRE-103's fix run: a session that never printed `total_cost_usd`.
        self.fix("DRE-103", "off", "2026-11-13T18:00:00Z", [0.75, None])
        self.count()
        self.assertIn("· cost unknown 1 ·", self.lines[0])
        before = self.arm("before")
        self.assertEqual(self.field(before, "finished"), "2")
        self.assertEqual(self.field(before, "cost_unknown"), "1")
        # DRE-101 alone: never (3 + 1.50 + 0.75) / 2, never 3 / 2.
        self.assertEqual(self.field(before, "cost_per_finished"), "$3.00")
        # the fix figure still reads both finished cards.
        self.assertEqual(self.field(before, "fix_runs_per_finished"), "1.00")

    def test_a_run_carrying_no_card_line_is_not_counted_cost_unknown(self):
        self.plant()
        self.world.run(REPO, "fix.yml", "2026-11-13T18:00:00Z",
                       (JOB, [effort()], [None]))
        self.count()
        self.assertIn("· runs read 13 ·", self.lines[0])
        self.assertIn("· cost unknown 0 ·", self.lines[0])

    def test_every_attempt_of_a_re_run_is_read_and_added(self):
        self.world.repo(REPO, FILES)
        line = [effort(), tags("DRE-501", "on")]
        self.world.run(REPO, "build.yml", "2026-11-17T18:00:00Z",
                       attempts=[[(JOB, line, [1.50])], [(JOB, line, [0.50])]])
        self.states["DRE-501"] = "Done"
        self.count()
        self.assertIn("· runs read 1 ·", self.lines[0])
        self.assertEqual(self.field(self.arm("after"), "cost_per_finished"), "$2.00")


class LoudFailureTest(PlantedCase):
    """Criteria 6 and 7."""

    def test_a_card_whose_state_cannot_be_read_exits_2_with_no_summary(self):
        self.plant()
        del self.states["DRE-202"]
        self.assertEqual(self.main("--from", FROM), 2)
        self.assertEqual(self.out, "")
        self.assertIn("DRE-202", self.err)

    def test_no_date_declared_and_no_from_exits_2(self):
        self.plant()
        self.switch.write_text(json.dumps({"from": None}))
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.out, "")
        self.assertIn("no date is declared", self.err)
        self.assertIn("--from", self.err)

    def test_no_switch_file_and_no_from_exits_2(self):
        self.plant()
        self.switch.unlink()
        self.assertEqual(self.main(), 2)
        self.assertEqual(self.out, "")
        self.assertIn("no date is declared", self.err)

    def test_a_malformed_switch_file_exits_2_with_no_summary(self):
        self.plant()
        for bad in ('{"from": "soon"}', "not json", '{"from": "2026-02-30"}'):
            self.switch.write_text(bad)
            self.assertEqual(self.main(), 2, bad)
            self.assertEqual(self.out, "", bad)

    def test_a_date_that_is_not_real_exits_2_with_no_summary(self):
        self.plant()
        for bad in ("2026-02-30", "soon", "2026-1-5"):
            self.assertEqual(self.main("--from", bad), 2, bad)
            self.assertEqual(self.out, "", bad)

    def test_the_date_is_read_through_untrusted_tags_load(self):
        self.plant()
        self.switch.write_text(json.dumps({"from": FROM}))
        self.assertEqual(self.main(), 0, self.err)
        self.assertTrue(self.lines[0].startswith(
            f"untrusted-tags-census: from {FROM} · before {BEFORE} · after {AFTER} ·"))

    def test_a_gh_that_cannot_be_run_exits_2_with_no_summary(self):
        self.plant()
        self.gh = self.tmp / "no-such-gh"
        self.assertEqual(self.main("--from", FROM), 2)
        self.assertEqual(self.out, "")

    def test_an_unreadable_log_is_unresolved_by_name(self):
        self.plant()
        rid = self.world.run(REPO, "fix.yml", "2026-11-14T18:00:00Z")
        del self.world.logs[f"{REPO}#{rid}"]
        self.count()
        self.assertIn("· unresolved 1 ·", self.lines[0])
        self.assertIn("· runs read 12 ·", self.lines[0])
        self.assertIn(f"{REPO} run {rid}", self.err)


class SourceTest(unittest.TestCase):
    """Criterion 8 and the contract: reuse by import, the pattern spelled here."""

    def setUp(self):
        self.source = SCRIPT.read_text()
        self.tree = ast.parse(self.source)

    def imported_from(self, module: str) -> set[str]:
        return {a.name for n in ast.walk(self.tree)
                if isinstance(n, ast.ImportFrom) and n.module == module
                for a in n.names}

    def test_it_reuses_the_effort_census_by_import(self):
        wanted = {"CENSUS_WORKFLOWS", "FIX_WORKFLOW", "SHADOW_JOB", "PROMPT_ECHO",
                  "PROMPT_ECHO_END", "FENCE_BEGIN", "FENCE_END", "CensusError",
                  "Callers", "discover", "list_runs", "read_log", "load_repos",
                  "linear_state", "callers_line", "_gh", "_pacific_day", "_money",
                  "_ratio", "_pct"}
        self.assertLessEqual(wanted, self.imported_from("effort_sweep_census"))
        for name in ("FENCE_BEGIN", "FENCE_END", "PROMPT_ECHO", "PROMPT_ECHO_END",
                     "SHADOW_JOB"):
            self.assertIs(getattr(census, name), getattr(effort_sweep_census, name))
        literals = {n.value for n in ast.walk(self.tree)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        for retyped in (FENCE_BEGIN, FENCE_END, PROMPT_ECHO, PROMPT_ECHO_END,
                        effort_sweep_census.SHADOW_JOB):
            self.assertNotIn(retyped, literals)

    def test_the_contracts_pattern_spelled_here_and_no_model_fallback(self):
        self.assertEqual(
            census.TAGS_LINE.pattern,
            r"^untrusted-tags: card=(?P<card>[A-Z][A-Z0-9]*-\d+) state=(?P<state>on|off)$")
        modules = set()
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Import):
                modules.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module:
                modules.add(n.module.split(".")[0])
        self.assertFalse(modules & {"model_fallback", "anthropic", "claude_agent_sdk"},
                         modules)
        self.assertIsNone(census.TAGS_LINE.match("untrusted-tags-check: card=DRE-1 state=on"))

    def test_the_effort_census_is_unchanged_on_this_branch(self):
        try:
            done = subprocess.run(
                ["git", "-C", str(ROOT), "diff", "--quiet", "origin/main", "--",
                 "scripts/effort_sweep_census.py", "tests/test_effort_sweep_census.py"],
                capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as err:
            self.skipTest(f"git cannot be run: {err}")
        if done.returncode not in (0, 1):
            self.skipTest("origin/main is not available in this checkout")
        self.assertEqual(done.returncode, 0, "effort_sweep_census changed")


class DocTest(unittest.TestCase):
    """Criterion 9: the operator's page."""

    def test_the_page_gives_the_command_the_day_and_every_field(self):
        text = DOC.read_text()
        for want in ("gh auth login", "config/repo-map.json", "LINEAR_API_KEY",
                     "python3 scripts/untrusted_tags_census.py count",
                     "--from YYYY-MM-DD", "--gh", "from + 27",
                     "untrusted-tags-census:", "untrusted-tags-arm:",
                     "untrusted-tags-effort:", "untrusted-tags-callers:",
                     "runs read", "unresolved", "cost unknown", "mismatched",
                     "model tokens spent by the census 0",
                     "cards", "finished", "open", "pass_rate", "cost_per_finished",
                     "fix_runs_per_finished", "cost_unknown",
                     "steady", "pairs", "moved", "stable",
                     "linear_ops.py state-of", "bureau-shadow:"):
            self.assertIn(want, text, want)
        flat = " ".join(text.split())
        self.assertIn("`steady=no`", flat)
        self.assertIn("not run at the same effort", flat)
        self.assertIn("cannot be read as the tags' effect alone", flat)


if __name__ == "__main__":
    unittest.main()
