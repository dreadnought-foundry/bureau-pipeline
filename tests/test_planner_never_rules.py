"""Every `never` rule a planner rewrite moved is still held (DRE-9682).

Each rewrite card of epic DRE-9620 ADDS one JSON file to
`tests/fixtures/planner-never-rules/` — a list of records
`{"rule", "now_in", "phrase"}` (the directory's README states the shape). A
record is held when its `phrase` is an exact substring of its `now_in` file and
contains the word `never`; `now_in` is `briefs/planner.md`,
`.github/workflows/plan.yml`, or `standards/<name>` for a name
`assemble_context.standards_for("planner")` returns.

This suite holds every committed record, and pins the rule itself against
throwaway trees. It passes with no fixture files — the state DRE-9682 leaves.
The rule lives once, in `planner_rules_once.never_rule_problems`, which the
script's `check` also reads.

Run: cd bureau-pipeline && python3 -m pytest tests/test_planner_never_rules.py -v
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import planner_rules_once as pro  # noqa: E402

NEVER_DIR = ROOT / "tests" / "fixtures" / "planner-never-rules"

BRIEF = "# Planner\n\nA builder never edits a file that a sibling card owns.\n"
STANDARD = "# Card quality\n\nA card NEVER names its parent epic as a blocker.\n"


def test_every_committed_record_is_held():
    assert pro.never_rule_problems(ROOT) == []


def test_readme_states_the_record_shape():
    readme = (NEVER_DIR / "README.md").read_text(encoding="utf-8")
    for key in ('"rule"', '"now_in"', '"phrase"'):
        assert key in readme


def _tree(tmp_path: Path, records, name: str = "card.json") -> Path:
    (tmp_path / "briefs").mkdir()
    (tmp_path / "briefs" / "planner.md").write_text(BRIEF, encoding="utf-8")
    (tmp_path / "standards").mkdir()
    (tmp_path / "standards" / "card-quality.md").write_text(STANDARD, encoding="utf-8")
    never = tmp_path / "tests" / "fixtures" / "planner-never-rules"
    never.mkdir(parents=True)
    body = records if isinstance(records, str) else json.dumps(records)
    (never / name).write_text(body, encoding="utf-8")
    return tmp_path


def _record(**kw) -> dict:
    record = {"rule": "A builder never edits a sibling's file.",
              "now_in": "briefs/planner.md",
              "phrase": "never edits a file that a sibling card owns"}
    record.update(kw)
    return record


def test_passes_with_no_fixture_files(tmp_path):
    (tmp_path / "tests" / "fixtures" / "planner-never-rules").mkdir(parents=True)
    assert pro.never_rule_problems(tmp_path) == []
    assert pro.never_rule_problems(tmp_path / "nowhere") == []


def test_a_held_record_passes(tmp_path):
    assert pro.never_rule_problems(_tree(tmp_path, [_record()])) == []


def test_a_phrase_missing_from_its_file_fails(tmp_path):
    root = _tree(tmp_path, [_record(phrase="never edits a file the planner owns")])
    problems = pro.never_rule_problems(root)
    assert len(problems) == 1 and "not in briefs/planner.md" in problems[0]


def test_a_phrase_without_never_fails(tmp_path):
    root = _tree(tmp_path, [_record(phrase="a file that a sibling card owns")])
    problems = pro.never_rule_problems(root)
    assert len(problems) == 1 and "never" in problems[0]


def test_never_is_matched_in_any_case(tmp_path):
    root = _tree(tmp_path, [_record(now_in="standards/card-quality.md",
                                    phrase="A card NEVER names its parent epic")])
    assert pro.never_rule_problems(root) == []


def test_the_standards_repo_path_is_accepted(tmp_path):
    root = _tree(tmp_path, [_record(now_in="standards/card-quality.md",
                                    phrase="NEVER names its parent epic")])
    assert pro.never_rule_problems(root) == []


def test_the_bare_standard_name_is_refused(tmp_path):
    (tmp_path / "card-quality.md").write_text(STANDARD, encoding="utf-8")
    root = _tree(tmp_path, [_record(now_in="card-quality.md",
                                    phrase="NEVER names its parent epic")])
    problems = pro.never_rule_problems(root)
    assert len(problems) == 1 and "card-quality.md" in problems[0]


@pytest.mark.parametrize("now_in", ["standards/comms-and-more.md", "README.md",
                                    "briefs/engineer.md", "standards/../briefs/planner.md"])
def test_a_path_outside_the_planners_instructions_is_refused(tmp_path, now_in):
    root = _tree(tmp_path, [_record(now_in=now_in)])
    assert len(pro.never_rule_problems(root)) == 1


@pytest.mark.parametrize("missing", ["rule", "now_in", "phrase"])
def test_a_record_missing_a_key_fails(tmp_path, missing):
    record = _record()
    del record[missing]
    problems = pro.never_rule_problems(_tree(tmp_path, [record]))
    assert len(problems) == 1 and missing in problems[0]


@pytest.mark.parametrize("body", ['{"rule": "x"}', "not json", '["a string"]'])
def test_a_file_that_is_not_a_list_of_records_fails(tmp_path, body):
    assert pro.never_rule_problems(_tree(tmp_path, body))


def test_only_json_files_are_read(tmp_path):
    root = _tree(tmp_path, "this is not json", name="NOTES.md")
    assert pro.never_rule_problems(root) == []
