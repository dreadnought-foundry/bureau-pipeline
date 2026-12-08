"""A plan's machine step is a checked row, and a plan whose machine step no
operation covers goes back to the planner (DRE-9728, epic DRE-9716).

A machine step in a plan is a ```` ```machine-steps ```` block on the card
whose pull request carries it — a JSON list of plans in `operator_do_ops`'
shape, without `card`. `scripts/plan_machine_steps.py findings` checks every
open child of the plan: each block's rows through `operator_do_ops.check(...,
row=True)` against the child's own prose; a block on a product repository's
card is moved to a `repo:bureau-pipeline` sibling; and an OPERATOR card a
machine could do is refused. Each finding is one `machine-step: <CARD> — `
line appended to the structural file, so the seam gate sends the round back
at the first critic.

Run: python3 -m pytest tests/test_plan_machine_steps.py -v
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess  # nosec B404 — runs this repo's own script
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import plan_machine_steps  # noqa: E402

SCRIPT = SCRIPTS / "plan_machine_steps.py"
WORKFLOW = ROOT / ".github" / "workflows" / "plan.yml"
PLANNER = ROOT / "briefs" / "planner.md"
STANDARD = ROOT / "standards" / "card-quality.md"

CEO = "plan_ceo_steps.py findings"
MACHINE = "plan_machine_steps.py findings"
HEADING = "A machine step is a row, never an operator card"

PRODUCT_SHAPE = ("a machine-steps block rides on a repo:bureau-pipeline card, whose "
                 "merge the Machine Steps workflow applies; move it to a "
                 "repo:bureau-pipeline sibling blocked by this card, quoting {repo} "
                 "in its prose")

SET_FOO = "Set the repository variable `FOO_LIVE` to `true` once this ships."


def _body(prose: str, *blocks, criteria=("The step is done.",)) -> str:
    text = f"## Problem\n\n{prose}\n"
    for block in blocks:
        raw = block if isinstance(block, str) else json.dumps(block, indent=2)
        text += f"\n```machine-steps\n{raw}\n```\n"
    rows = "\n".join(f"- [ ] {c}" for c in criteria)
    return text + f"\n## Acceptance criteria\n\n{rows}\n"


def _row(repo: str, name: str = "FOO_LIVE", value: str = "true", **extra) -> dict:
    row = {"kind": "variable", "step": f"set {name}", "reason": "the switch turns it on",
           "ops": [{"op": "variable-set", "repo": repo, "name": name, "value": value}],
           "continues": None}
    row.update(extra)
    return row


def child(ident: str, title: str, body: str, labels, state: str = "Queued",
          blocked_by=()) -> dict:
    return {"identifier": ident, "title": title, "body": body, "labels": list(labels),
            "state": state, "blocked_by": list(blocked_by)}


def operator(ident: str = "DRE-9201", repo: str = "bureau-pipeline",
             prose: str = SET_FOO) -> dict:
    return child(ident, "OPERATOR: turn the switch on", _body(prose),
                 ["operator-step", "no-code", f"repo:{repo}"])


def split(records):
    """The two board reads: `children-json` (state, body, labels) and
    `children-detail` (title, body, labels, blocked_by)."""
    cards = [{"identifier": r["identifier"], "body": r["body"], "labels": r["labels"],
              "parent": "DRE-9200", "state": r["state"]} for r in records]
    details = [{"identifier": r["identifier"], "title": r["title"], "body": r["body"],
                "labels": r["labels"], "blocked_by": r["blocked_by"]} for r in records]
    return cards, details


class Run:
    """The CLI as the workflow calls it, over scratch files."""

    def __init__(self, records, structural: str = "", with_structural: bool = True):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        cards, details = split(records)
        self.detail = base / "detail.json"
        self.detail.write_text(json.dumps(details), encoding="utf-8")
        self.structural = base / "structural.txt"
        if structural:
            self.structural.write_text(structural, encoding="utf-8")
        self.note = base / "note.md"
        self.note.write_text("Mechanical findings\n", encoding="utf-8")
        argv = [sys.executable, str(SCRIPT), "findings", "--detail-file", str(self.detail),
                "--note-file", str(self.note)]
        if with_structural:
            argv += ["--structural-file", str(self.structural)]
        self.done = subprocess.run(  # nosec B603 — this repo's own script
            argv, input=json.dumps(cards), capture_output=True, text=True, timeout=60,
            cwd=ROOT)

    def structural_text(self) -> str:
        return (self.structural.read_text(encoding="utf-8")
                if self.structural.exists() else "")

    def lines(self) -> list[str]:
        return [line for line in self.structural_text().splitlines()
                if line.startswith(plan_machine_steps.FINDING_PREFIX)]

    def note_text(self) -> str:
        return self.note.read_text(encoding="utf-8")

    def close(self):
        self.tmp.cleanup()


class CliCase(unittest.TestCase):

    def run_cli(self, records, structural: str = "", with_structural: bool = True) -> Run:
        run = Run(records, structural, with_structural)
        self.addCleanup(run.close)
        self.assertEqual(0, run.done.returncode, run.done.stderr)
        return run


# --- An operator card that is a machine step --------------------------------

class AnOperatorCardThatIsAMachineStep(CliCase):

    def test_a_variable_step_is_one_line(self):
        run = self.run_cli([operator()])
        lines = run.lines()
        self.assertEqual(1, len(lines), run.structural_text())
        self.assertTrue(lines[0].startswith("machine-step: DRE-9201 — a variable step is a row"),
                        lines[0])
        self.assertIn("a variable step is a row on the card whose pull request carries it, "
                      "never an operator card", lines[0])
        self.assertNotIn("repo:bureau-pipeline sibling", lines[0])

    def test_the_same_child_classed_deploy_is_none(self):
        run = self.run_cli([operator(prose="Deploy the relay stack once this ships.")])
        self.assertEqual([], run.lines(), run.structural_text())

    def test_a_persons_step_is_none(self):
        prose = "The CEO signs in and sets the repository variable `FOO_LIVE`."
        run = self.run_cli([operator(prose=prose)])
        self.assertEqual([], run.lines(), run.structural_text())

    def test_a_delivered_operator_card_is_not_read(self):
        done = dict(operator(), state="Done")
        run = self.run_cli([done])
        self.assertEqual([], run.lines(), run.structural_text())

    def test_a_product_repo_operator_card_names_the_legal_shape(self):
        run = self.run_cli([operator(repo="agent-bureau")])
        lines = run.lines()
        self.assertEqual(1, len(lines), run.structural_text())
        step = lines[0].index("a variable step is a row on the card whose pull request "
                              "carries it, never an operator card")
        shape = lines[0].index(PRODUCT_SHAPE.format(repo="dreadnought-foundry/agent-bureau"))
        self.assertLess(step, shape, lines[0])

    def test_a_repo_outside_the_org_is_no_line_and_counted_in_the_note(self):
        run = self.run_cli([operator(repo="deltasolv")])
        self.assertEqual([], run.lines(), run.structural_text())
        self.assertNotIn("machine-step:", run.structural_text())
        note = run.note_text()
        self.assertIn("Machine steps:", note)
        self.assertIn("outside the operation table's org", note)
        self.assertIn("DRE-9201", note)


# --- A machine-steps block --------------------------------------------------

class ARowBlock(CliCase):

    def bp(self, prose: str, *blocks, ident: str = "DRE-9211") -> dict:
        return child(ident, "bureau-pipeline: turn FOO on", _body(prose, *blocks),
                     ["agent:devops", "repo:bureau-pipeline"])

    def test_a_well_formed_block_appends_nothing(self):
        run = self.run_cli([self.bp(SET_FOO, [_row("dreadnought-foundry/bureau-pipeline")])])
        self.assertEqual([], run.lines(), run.structural_text())
        self.assertFalse(run.structural.exists(), "a clean plan opened the structural file")
        self.assertIn("Machine steps: 1 checked, 0 refused", run.note_text())

    def test_an_unknown_op_is_refused_by_name(self):
        row = _row("dreadnought-foundry/bureau-pipeline")
        row["ops"][0]["op"] = "variable-rename"
        run = self.run_cli([self.bp(SET_FOO, [row])])
        lines = run.lines()
        self.assertTrue(lines, run.structural_text())
        self.assertTrue(all(line.startswith("machine-step: DRE-9211 — ") for line in lines))
        self.assertTrue(any("not an op in config/operator-do.json" in line for line in lines),
                        lines)
        self.assertIn("Machine steps: 1 checked, 1 refused", run.note_text())

    def test_a_variable_the_prose_does_not_quote_is_refused(self):
        row = _row("dreadnought-foundry/bureau-pipeline", name="BAR_LIVE")
        run = self.run_cli([self.bp(SET_FOO, [row])])
        lines = run.lines()
        self.assertEqual(1, len(lines), run.structural_text())
        self.assertIn("op 1 variable-set: `BAR_LIVE` is not quoted in the card's text",
                      lines[0])

    def test_a_name_quoted_only_inside_the_block_is_not_quoted(self):
        """The fenced code is taken out of the text the row is checked against."""
        prose = "Turn the switch on once this ships."
        run = self.run_cli([self.bp(prose, [_row("dreadnought-foundry/bureau-pipeline")])])
        self.assertTrue(any("`FOO_LIVE` is not quoted" in line for line in run.lines()),
                        run.structural_text())

    def test_a_block_that_is_not_json_is_a_finding(self):
        run = self.run_cli([self.bp(SET_FOO, "{not json")])
        lines = run.lines()
        self.assertEqual(1, len(lines), run.structural_text())
        self.assertIn("not a JSON list of objects", lines[0])

    def test_a_block_that_is_not_a_list_of_objects_is_a_finding(self):
        for raw in ([1, 2], _row("dreadnought-foundry/bureau-pipeline")):
            with self.subTest(raw=raw):
                run = self.run_cli([self.bp(SET_FOO, raw)])
                lines = run.lines()
                self.assertEqual(1, len(lines), run.structural_text())
                self.assertIn("not a JSON list of objects", lines[0])

    def test_the_card_is_the_childs_own_identifier(self):
        """A branch named for the card is the card's own: `card` is set."""
        row = {"kind": "bot-pr", "step": "open a branch", "reason": "a control",
               "ops": [{"op": "branch-delete", "repo": "dreadnought-foundry/bureau-pipeline",
                        "branch": "agent/DRE-9211-control"}], "continues": None}
        run = self.run_cli([self.bp("Delete the control branch.", [row])])
        self.assertEqual([], run.lines(), run.structural_text())

    def test_a_block_on_a_product_repo_card_names_the_legal_shape(self):
        block = [_row("dreadnought-foundry/agent-bureau")]
        rec = child("DRE-9221", "agent-bureau: turn FOO on", _body(SET_FOO, block),
                    ["agent:engineer", "repo:agent-bureau"])
        run = self.run_cli([rec])
        lines = run.lines()
        self.assertEqual(1, len(lines), run.structural_text())
        self.assertEqual(
            "machine-step: DRE-9221 — "
            + PRODUCT_SHAPE.format(repo="dreadnought-foundry/agent-bureau"), lines[0])

    def test_the_sibling_shape_appends_nothing(self):
        build = child("DRE-9231", "agent-bureau: build the FOO switch",
                      _body("Read `FOO_LIVE` before acting."),
                      ["agent:engineer", "repo:agent-bureau"])
        prose = ("Set the repository variable `FOO_LIVE` on "
                 "`dreadnought-foundry/agent-bureau` once DRE-9231 merges.")
        sibling = child("DRE-9232", "bureau-pipeline: turn FOO on in agent-bureau",
                        _body(prose, [_row("dreadnought-foundry/agent-bureau")]),
                        ["agent:devops", "repo:bureau-pipeline"], blocked_by=["DRE-9231"])
        # `blocked_by` draws the criterion's plan; the check does not read it —
        # refusing an unblocked sibling is not among DRE-9728's criteria.
        run = self.run_cli([build, sibling])
        self.assertEqual([], run.lines(), run.structural_text())

    def test_an_unquoted_product_repo_on_the_sibling_is_refused(self):
        sibling = child("DRE-9232", "bureau-pipeline: turn FOO on",
                        _body(SET_FOO, [_row("dreadnought-foundry/agent-bureau")]),
                        ["agent:devops", "repo:bureau-pipeline"])
        run = self.run_cli([sibling])
        self.assertTrue(any("`dreadnought-foundry/agent-bureau` is neither" in line
                            for line in run.lines()), run.structural_text())

    def test_a_block_on_a_card_outside_the_org_is_one_line(self):
        prose = SET_FOO + " The switch lives on `DeltaSolv/deltasolv`."
        rec = child("DRE-9241", "deltasolv: turn FOO on",
                    _body(prose, [_row("DeltaSolv/deltasolv")]),
                    ["agent:engineer", "repo:deltasolv"])
        run = self.run_cli([rec])
        lines = run.lines()
        self.assertEqual(1, len(lines), run.structural_text())
        self.assertTrue(lines[0].startswith("machine-step: DRE-9241 — "), lines[0])
        self.assertIn("is applied by nothing", lines[0])
        self.assertIn("DeltaSolv/deltasolv", lines[0])
        self.assertIn("dreadnought-foundry/", lines[0])
        self.assertIn("1 outside the operation table's org (DRE-9241)", run.note_text())

    def test_a_block_on_a_card_with_no_mapped_repo_is_one_line(self):
        for labels in (["agent:devops"], ["agent:devops", "repo:nowhere-mapped"]):
            with self.subTest(labels=labels):
                rec = child("DRE-9251", "turn FOO on",
                            _body(SET_FOO, [_row("dreadnought-foundry/bureau-pipeline")]),
                            labels)
                run = self.run_cli([rec])
                lines = run.lines()
                self.assertEqual(1, len(lines), run.structural_text())
                self.assertIn("where the step acts is unread", lines[0])
                self.assertNotIn("repo:bureau-pipeline sibling", lines[0])

    def test_one_line_per_refusal(self):
        row = _row("dreadnought-foundry/bureau-pipeline", name="BAR_LIVE")
        row["ops"].append({"op": "variable-rename"})
        run = self.run_cli([self.bp(SET_FOO, [row])])
        self.assertEqual(2, len(run.lines()), run.structural_text())


# --- The fence reader: a block is never walked past -------------------------

def _bad_row() -> dict:
    row = _row("dreadnought-foundry/bureau-pipeline")
    row["ops"][0]["op"] = "variable-rename"
    return row


#: How the brief and the standard NAME the block in prose: a four-backtick
#: span opening a line, which CommonMark reads as a paragraph, not a fence.
PROSE_SPAN = "```` ```machine-steps ```` blocks carry the step as rows."


class TheFenceReader(CliCase):

    def bp(self, body: str) -> dict:
        return child("DRE-9261", "bureau-pipeline: turn FOO on", body,
                     ["agent:devops", "repo:bureau-pipeline"])

    def assert_refused_by_name(self, run):
        self.assertTrue(any("not an op in config/operator-do.json" in line
                            for line in run.lines()), run.structural_text())
        self.assertIn("Machine steps: 1 checked, 1 refused (DRE-9261)", run.note_text())

    def test_a_prose_span_naming_the_block_leaves_the_block_read(self):
        run = self.run_cli([self.bp(_body(PROSE_SPAN + "\n\n" + SET_FOO, [_bad_row()]))])
        self.assert_refused_by_name(run)

    def test_an_uppercase_info_string_is_read(self):
        body = _body(SET_FOO, [_bad_row()]).replace("```machine-steps", "```MACHINE-STEPS")
        self.assertIn("```MACHINE-STEPS", body)
        self.assert_refused_by_name(self.run_cli([self.bp(body)]))

    def test_a_tilde_fence_is_read(self):
        raw = json.dumps([_bad_row()], indent=2)
        body = f"## Problem\n\n{SET_FOO}\n\n~~~machine-steps\n{raw}\n~~~\n"
        self.assert_refused_by_name(self.run_cli([self.bp(body)]))

    def test_a_block_an_unclosed_fence_swallows_is_a_finding(self):
        """A fence above that never closes takes the block in as its own text,
        so no reader sees a block — and the check says so, never "nothing"."""
        raw = json.dumps([_row("dreadnought-foundry/bureau-pipeline")], indent=2)
        body = (f"## Problem\n\n{SET_FOO}\n\n```\nthe log, never closed\n\n"
                f"```machine-steps\n{raw}\n```\n")
        run = self.run_cli([self.bp(body)])
        lines = run.lines()
        self.assertEqual(1, len(lines), run.structural_text())
        self.assertTrue(lines[0].startswith("machine-step: DRE-9261 — "), lines[0])
        self.assertIn("inside another fenced block", lines[0])
        self.assertIn("an unclosed fence above", lines[0])
        self.assertNotIn("inside a closed", lines[0])
        self.assertIn("Machine steps: 1 checked, 1 refused (DRE-9261)", run.note_text())

    def assert_named_as_an_example(self, line: str, fence: str):
        """The finding for an opener inside a CLOSED fence names that fence
        and a remedy the planner can perform — never "close that fence"."""
        self.assertTrue(line.startswith("machine-step: DRE-9261 — 1 "), line)
        self.assertIn(f"inside a closed fenced block ({fence})", line)
        self.assertIn("give the example another info string", line)
        self.assertNotIn("unclosed", line)
        self.assertNotIn("close that fence", line)

    def test_a_closed_example_beside_a_real_block_is_named_as_an_example(self):
        """A real block, read and checked, and an illustrative block shown
        inside a closed outer fence: one finding, naming the example — and the
        real block's own rows are still checked."""
        example = ("The shape, for reference:\n\n"
                   "````markdown\n```machine-steps\n[ ... one row per step ... ]\n```\n"
                   "````\n")
        for real, refused in ((_row("dreadnought-foundry/bureau-pipeline"), False),
                              (_bad_row(), True)):
            with self.subTest(refused=refused):
                body = _body(SET_FOO, [real]) + "\n" + example
                run = self.run_cli([self.bp(body)])
                lines = run.lines()
                self.assertEqual(2 if refused else 1, len(lines), run.structural_text())
                self.assert_named_as_an_example(lines[0], "```markdown")
                self.assertEqual(refused, any("not an op in config/operator-do.json" in x
                                              for x in lines), lines)
                self.assertIn("Machine steps: 1 checked, 1 refused (DRE-9261)",
                              run.note_text())

    def test_a_closed_example_alone_is_named_as_an_example(self):
        """No real block at all, only one shown inside a closed fence: still
        one finding (never "nothing to check"), and it names the example."""
        raw = json.dumps([_row("dreadnought-foundry/bureau-pipeline")], indent=2)
        for outer, close, named in (("````markdown", "````", "```markdown"),
                                    ("~~~", "~~~", "no info string")):
            with self.subTest(outer=outer):
                body = (f"## Problem\n\n{SET_FOO}\n\n{outer}\n```machine-steps\n{raw}\n"
                        f"```\n{close}\n")
                run = self.run_cli([self.bp(body)])
                lines = run.lines()
                self.assertEqual(1, len(lines), run.structural_text())
                self.assert_named_as_an_example(lines[0], named)
                self.assertIn("Machine steps: 1 checked, 1 refused (DRE-9261)",
                              run.note_text())

    def test_there_is_one_fence_reader(self):
        """`plan_artifact.fenced_blocks` is the reader; this check keeps none."""
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("plan_artifact.fenced_blocks(", source)
        self.assertNotIn("re.compile", source)


class WhatTheCheckReadsOnce(unittest.TestCase):

    def test_the_row_kinds_are_the_operation_tables_kinds_but_script(self):
        import operator_do_ops
        doc = operator_do_ops.load()
        self.assertEqual(tuple(k for k in doc["kinds"] if k != "script"),
                         plan_machine_steps.row_kinds(doc))
        self.assertEqual(plan_machine_steps.row_kinds(doc),
                         plan_machine_steps.load_rules()["row_kinds"])

    def test_a_kind_added_to_the_table_is_a_row_kind(self):
        doc = {"kinds": {"variable": {}, "script": {}, "dns": {}}}
        self.assertEqual(("variable", "dns"), plan_machine_steps.row_kinds(doc))

    def test_the_step_kinds_are_read_once_for_the_plan(self):
        import operator_step_kind
        from unittest import mock
        records = [operator("DRE-9201"), operator("DRE-9202"), operator("DRE-9203")]
        with mock.patch.object(operator_step_kind, "load",
                               wraps=operator_step_kind.load) as load:
            lines = plan_machine_steps.findings(*split(records))
        self.assertEqual(3, len(lines), lines)
        self.assertEqual(1, load.call_count)


# --- The structural file and the note ---------------------------------------

class TheStructuralFile(CliCase):

    def test_it_is_appended_to_and_never_truncated(self):
        before = "ceo-step: DRE-1 needs the CEO\n"
        run = self.run_cli([operator()], structural=before)
        text = run.structural_text()
        self.assertTrue(text.startswith(before), text)
        self.assertEqual(1, len(run.lines()), text)

    def test_the_note_gets_one_line_either_way(self):
        for records in ([], [operator()]):
            with self.subTest(records=len(records)):
                run = self.run_cli(records)
                note = run.note_text()
                self.assertTrue(note.startswith("Mechanical findings\n"), note)
                self.assertEqual(1, note.count("Machine steps:"), note)

    def test_with_no_structural_file_the_note_still_names_the_card(self):
        run = self.run_cli([operator()], with_structural=False)
        self.assertFalse(run.structural.exists())
        self.assertIn("DRE-9201", run.note_text())
        self.assertIn("1 refused", run.note_text())

    def test_a_write_failure_names_this_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            cards, details = split([operator()])
            detail = os.path.join(tmp, "detail.json")
            with open(detail, "w", encoding="utf-8") as fh:
                json.dump(details, fh)
            done = subprocess.run(  # nosec B603 — this repo's own script
                [sys.executable, str(SCRIPT), "findings", "--detail-file", detail,
                 "--structural-file", tmp],
                input=json.dumps(cards), capture_output=True, text=True, timeout=60,
                cwd=ROOT)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("plan machine steps: could not append to the structural file",
                      done.stderr)
        self.assertNotIn("plan ceo steps", done.stderr)

    def test_no_input_at_all_still_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run(  # nosec B603 — this repo's own script
                [sys.executable, str(SCRIPT), "findings",
                 "--detail-file", os.path.join(tmp, "missing.json"),
                 "--structural-file", os.path.join(tmp, "s.txt")],
                input="", capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertFalse(os.path.exists(os.path.join(tmp, "s.txt")))


class TheFirstCriticGateSendsItBack(unittest.TestCase):

    def test_a_machine_step_line_is_a_structural_finding(self):
        import plan_critic
        import plan_seam_gate
        lines = plan_machine_steps.findings(*split([operator()]))
        self.assertEqual(1, len(lines))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "structural.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(lines[0] + "\n")
            read = plan_seam_gate.structural_lines(path)
            self.assertEqual(1, len(read))
            result, _ = plan_critic.read_result(plan_seam_gate.rewrite("", read))
            self.assertEqual(plan_critic.SEND_BACK, result)


# --- Wiring: plan.yml runs it wherever it runs the CEO-step check ----------

FIRST = "Mechanical findings — posted before the critic reads them"
REVISED = "Mechanical findings — the revised plan"
REVIEW = "Mechanical findings — the revised plan (review)"


def _steps() -> list[dict]:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return [s for job in (doc.get("jobs") or {}).values()
            for s in (job or {}).get("steps") or [] if isinstance(s, dict)]


def _commands(run: str) -> list[str]:
    return [line.strip() for line in re.sub(r"\\\n\s*", " ", run).splitlines()
            if line.strip()]


def _index_of(lines: list[str], needle: str) -> int:
    hits = [i for i, line in enumerate(lines) if needle in line]
    if len(hits) != 1:
        raise AssertionError(f"{len(hits)} lines run {needle!r}: {lines}")
    return hits[0]


def _flag(line: str, name: str):
    words = shlex.split(line)
    return words[words.index(name) + 1] if name in words else None


class EveryCeoStepStepRunsTheMachineStepCheck(unittest.TestCase):

    def ceo(self) -> list[dict]:
        return [s for s in _steps() if CEO in str(s.get("run") or "")]

    def test_the_three_places_by_name(self):
        names = [s.get("name") for s in self.ceo()]
        self.assertEqual(sorted([FIRST, REVISED, REVIEW]), sorted(names))
        machine = [s.get("name") for s in _steps() if MACHINE in str(s.get("run") or "")]
        self.assertEqual(names, machine)

    def test_every_step_that_runs_the_ceo_check_runs_this_one(self):
        for step in self.ceo():
            self.assertIn(MACHINE, str(step.get("run")), step.get("name"))

    def test_the_same_flags_as_the_ceo_check(self):
        for step in self.ceo():
            lines = _commands(step["run"])
            ceo, machine = lines[_index_of(lines, CEO)], lines[_index_of(lines, MACHINE)]
            for name in ("--note-file", "--structural-file", "--detail-file"):
                self.assertEqual(_flag(ceo, name), _flag(machine, name),
                                 f"{step.get('name')}: {name}")
            self.assertTrue(_flag(machine, "--note-file"), step.get("name"))
            self.assertEqual("$DETAIL", _flag(machine, "--detail-file"), step.get("name"))
            words = shlex.split(machine)
            self.assertEqual("$CHILDREN", words[words.index("<") + 1], machine)

    def test_the_first_two_append_to_the_structural_file_and_review_does_not(self):
        by_name = {s.get("name"): s for s in self.ceo()}
        for name in (FIRST, REVISED):
            lines = _commands(by_name[name]["run"])
            self.assertEqual("${{ runner.temp }}/plan-structural.txt",
                             _flag(lines[_index_of(lines, MACHINE)], "--structural-file"),
                             name)
        lines = _commands(by_name[REVIEW]["run"])
        machine = lines[_index_of(lines, MACHINE)]
        self.assertIsNone(_flag(machine, "--structural-file"), machine)
        self.assertTrue(_flag(machine, "--note-file"), machine)

    def test_before_the_note_is_posted(self):
        for step in self.ceo():
            lines = _commands(step["run"])
            self.assertLess(_index_of(lines, MACHINE),
                            _index_of(lines, "linear_ops.py comment"), step.get("name"))


#: The reduced `linear_ops.py` a plan-step harness installs: the one board read
#: `plan_proof_reach` makes, and nothing else (`tests/test_ledger_context_wiring.py`).
REDUCED_LINEAR_OPS = """\
def gql_paged(query, variables=None):
    return []
"""


class TheCheckRunsWhereThePlanStepRuns(unittest.TestCase):
    """The step's TEXT is proved above; this proves the script RUNS in a
    checkout whose `linear_ops` is reduced. A `bash -e` step ends at a
    non-zero exit, so an import that fails there stops the plan step and every
    check behind it (the round-3 review of DRE-9728)."""

    def test_it_exits_zero_and_writes_its_note_beside_a_reduced_linear_ops(self):
        with tempfile.TemporaryDirectory() as tmp:
            scripts = os.path.join(tmp, "scripts")
            os.makedirs(scripts)
            for entry in os.listdir(SCRIPTS):
                if entry != "linear_ops.py":
                    os.symlink(SCRIPTS / entry, os.path.join(scripts, entry))
            with open(os.path.join(scripts, "linear_ops.py"), "w", encoding="utf-8") as fh:
                fh.write(REDUCED_LINEAR_OPS)
            os.symlink(ROOT / "config", os.path.join(tmp, "config"))
            cards, details = split([operator()])
            detail = os.path.join(tmp, "detail.json")
            with open(detail, "w", encoding="utf-8") as fh:
                json.dump(details, fh)
            note = os.path.join(tmp, "note.md")
            done = subprocess.run(  # nosec B603 — this repo's own script
                [sys.executable, os.path.join(scripts, "plan_machine_steps.py"),
                 "findings", "--detail-file", detail, "--note-file", note],
                input=json.dumps(cards), capture_output=True, text=True, timeout=60,
                cwd=tmp)
            self.assertEqual(0, done.returncode, done.stderr)
            text = open(note, encoding="utf-8").read()
        self.assertIn("Machine steps: 1 checked, 1 refused (DRE-9201)", text)
        self.assertNotIn("UNKNOWN", text)

    def test_it_reads_the_same_applied_in_the_applier_reads(self):
        import machine_steps
        self.assertEqual(list(machine_steps.load_config()["applied_in"]),
                         plan_machine_steps.load_rules()["applied_in"])


# --- The rule is stated once, in the brief and the standard -----------------

class TheRuleIsWrittenDown(unittest.TestCase):

    def test_the_planner_brief_has_the_section(self):
        text = PLANNER.read_text(encoding="utf-8")
        heads = [line for line in text.splitlines() if line.startswith("## ")
                 and HEADING in line]
        self.assertEqual(1, len(heads), heads)
        section = text.split(heads[0], 1)[1].split("\n## ", 1)[0]
        self.assertIn("```machine-steps", section)
        self.assertIn("applied_in", section)
        self.assertIn("repo:bureau-pipeline", section)
        self.assertIn("Step that needs the CEO:", section)
        self.assertIn("config/operator-do.json", section)

    def test_the_standard_points_at_the_brief_once(self):
        text = STANDARD.read_text(encoding="utf-8")
        self.assertEqual(1, text.count(HEADING), "the standard names the brief's section once")
        para = next(p for p in text.split("\n\n") if HEADING in p)
        self.assertIn("machine-steps", para)
        self.assertIn("briefs/planner.md", para)
        routing = text.split("## Routing verdicts", 1)[1].split("\n## ", 1)[0]
        self.assertIn(HEADING, routing, "the paragraph sits under the operator verdict")


if __name__ == "__main__":
    unittest.main()
