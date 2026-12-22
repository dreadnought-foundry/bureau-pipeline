"""Every passage the planner's instructions state twice (DRE-9682).

Epic DRE-9620 rewrites `briefs/planner.md` and the `Plan epic` prompt so each
rule is stated once. `scripts/planner_rules_once.py` is the instrument the
rewrite is measured with:

  * `report [--at <ref>]` prints one summary line opening with `TAG`, then one
    `repeated-run:` line per run of 12 consecutive words found in two places,
    at least one of them the brief (minus its classification section) or the
    prompt;
  * `check [--at <ref>]` exits 1 on any repeated run or any `never` rule record
    in `tests/fixtures/planner-never-rules/*.json` that is not held.

Everything here runs against throwaway git repositories built from
`tests/fixtures/planner_rules_once/`, never against a mocked `git`.

Run: cd bureau-pipeline && python3 -m pytest tests/test_planner_rules_once.py -v
"""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import assemble_context  # noqa: E402
import planning_classify  # noqa: E402
import prompt_copies  # noqa: E402
import planner_rules_once as pro  # noqa: E402

SCRIPT = ROOT / "scripts" / "planner_rules_once.py"
FIXTURES = ROOT / "tests" / "fixtures" / "planner_rules_once"
ACTION = "anthropics/claude-code-action@9eb012b6d0900c2b9eede65ee1758cec4d2973e9"

PHRASE_A = ("the planner sizes each card against the ledger before it cuts a "
            "single sub issue for the builder")
PHRASE_B = ("every proof card reads the merged work against the promise the "
            "epic made to the chief executive")
PHRASE_C = ("a builder never edits a file that a sibling card owns because the "
            "two pull requests would conflict")


# --------------------------------------------------------------------------- #
# throwaway repositories                                                       #
# --------------------------------------------------------------------------- #


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, check=True).stdout.strip()


def _init(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "fixture@example.com")
    _git(root, "config", "user.name", "fixture")
    _git(root, "config", "commit.gpgsign", "false")


def _commit(root: Path, message: str) -> str:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _plan_yml(prompt: str) -> str:
    body = "".join(f"            {line}\n" for line in prompt.splitlines())
    return (
        "name: fixture plan\n"
        "on:\n"
        "  workflow_dispatch:\n"
        "jobs:\n"
        "  plan:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Plan epic\n"
        f"        uses: {ACTION}\n"
        "        with:\n"
        "          prompt: |\n"
        f"{body}"
    )


def _write(root: Path, brief: str, prompt: str, standards: dict[str, str],
           records: list | None = None) -> None:
    (root / "briefs").mkdir(parents=True, exist_ok=True)
    (root / "briefs" / "planner.md").write_text(brief, encoding="utf-8")
    workflows = root / ".github" / "workflows"
    workflows.mkdir(parents=True, exist_ok=True)
    (workflows / "plan.yml").write_text(_plan_yml(prompt), encoding="utf-8")
    shutil.rmtree(root / "standards", ignore_errors=True)
    (root / "standards").mkdir()
    for name, text in standards.items():
        (root / "standards" / name).write_text(text, encoding="utf-8")
    never = root / "tests" / "fixtures" / "planner-never-rules"
    shutil.rmtree(never, ignore_errors=True)
    never.mkdir(parents=True)
    if records is not None:
        (never / "card.json").write_text(json.dumps(records), encoding="utf-8")


def _repo(tmp_path: Path, brief: str, prompt: str, standards: dict[str, str],
          records: list | None = None) -> Path:
    root = tmp_path / "repo"
    _init(root)
    _write(root, brief, prompt, standards, records)
    _commit(root, "fixture")
    return root


def _fixture_repo(tmp_path: Path) -> Path:
    """The committed fixture tree, laid out as a repository."""
    root = tmp_path / "repo"
    _init(root)
    (root / "briefs").mkdir()
    brief = (FIXTURES / "brief.md").read_text(encoding="utf-8")
    (root / "briefs" / "planner.md").write_text(
        brief.replace("@@PROMPT_HEADING@@", planning_classify.PROMPT_HEADING),
        encoding="utf-8")
    (root / ".github" / "workflows").mkdir(parents=True)
    shutil.copy(FIXTURES / "plan.yml", root / ".github" / "workflows" / "plan.yml")
    shutil.copytree(FIXTURES / "standards", root / "standards")
    never = root / "tests" / "fixtures" / "planner-never-rules"
    never.mkdir(parents=True)
    shutil.copy(FIXTURES / "never-rules.json", never / "fixture.json")
    _commit(root, "fixture")
    return root


def _run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(root)],
                          capture_output=True, text=True, timeout=120)


def _main(capsys, root: Path, *args: str) -> tuple[int, list[str]]:
    code = pro.main([*args, "--root", str(root)])
    return code, capsys.readouterr().out.splitlines()


def _brief(*sections: tuple[str, str]) -> str:
    out = ["# Planner", ""]
    for heading, body in sections:
        out += [heading, "", body, ""]
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# report — the fixture tree gives exactly the lines it was built to give       #
# --------------------------------------------------------------------------- #


def test_report_prints_the_lines_the_fixtures_were_built_to_give(tmp_path):
    root = _fixture_repo(tmp_path)
    result = _run(root, "report")
    assert result.returncode == 0, result.stderr
    expected = (FIXTURES / "expected-report.txt").read_text(encoding="utf-8")
    assert result.stdout == expected


def test_report_skips_standard_pairs_the_classification_section_and_11_words(tmp_path):
    root = _fixture_repo(tmp_path)
    out = _run(root, "report").stdout
    # standard–standard: both copies are in the standards.
    assert "standards/comms.md" not in out and "standards/engineering.md" not in out
    # the classifier's own prompt is not the planner's to deduplicate.
    assert "classifier reads" not in out
    # 11 consecutive words are not a run.
    assert "orange violin" not in out


def test_report_merges_an_overlapping_run_into_one_line(tmp_path):
    # 19 shared words are 8 overlapping 12-word windows, and one line.
    root = _fixture_repo(tmp_path)
    lines = [l for l in _run(root, "report").stdout.splitlines()
             if "the planner writes" in l or "planner writes every" in l]
    assert len(lines) == 1


def test_report_always_exits_zero(tmp_path):
    brief = _brief(("## One", PHRASE_A))
    root = _repo(tmp_path, brief, PHRASE_A, {},
                 [{"rule": "x", "now_in": "briefs/planner.md", "phrase": "absent never"}])
    result = _run(root, "report")
    assert result.returncode == 0, result.stderr
    assert "repeated runs 1" in result.stdout
    assert "never rules held 0 of 1" in result.stdout


def test_tag_is_pinned_and_opens_the_summary_line(tmp_path):
    assert pro.TAG == "planner-instructions:"
    root = _fixture_repo(tmp_path)
    first = _run(root, "report").stdout.splitlines()[0]
    assert first.startswith(pro.TAG)
    assert first.startswith(pro.TAG + " brief words ")


# --------------------------------------------------------------------------- #
# check                                                                        #
# --------------------------------------------------------------------------- #


def test_check_exits_1_on_one_repeated_run(tmp_path):
    root = _repo(tmp_path, _brief(("## One", PHRASE_A)), PHRASE_A, {}, [])
    result = _run(root, "check")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "repeated runs 1" in result.stdout
    assert "never rules held 0 of 0" in result.stdout


def test_check_exits_1_on_one_record_not_held(tmp_path):
    root = _repo(tmp_path, _brief(("## One", PHRASE_C)), PHRASE_B, {},
                 [{"rule": "gone", "now_in": "briefs/planner.md",
                   "phrase": "a builder always edits"}])
    result = _run(root, "check")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "repeated runs 0" in result.stdout
    assert "never rules held 0 of 1" in result.stdout


def test_check_exits_0_with_no_run_and_every_record_held(tmp_path):
    root = _repo(tmp_path, _brief(("## One", PHRASE_C)), PHRASE_B, {},
                 [{"rule": "kept", "now_in": "briefs/planner.md",
                   "phrase": "a builder never edits a file"}])
    result = _run(root, "check")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "repeated runs 0" in result.stdout
    assert "never rules held 1 of 1" in result.stdout


def test_check_refuses_a_bare_standard_name_and_accepts_the_repo_path(tmp_path):
    standards = {"card-quality.md": f"# Card quality\n\n{PHRASE_C}\n"}
    record = {"rule": "r", "phrase": "a builder never edits a file"}
    root = _repo(tmp_path, _brief(("## One", PHRASE_A)), PHRASE_B, standards,
                 [dict(record, now_in="standards/card-quality.md")])
    assert _run(root, "check").returncode == 0
    _write(root, _brief(("## One", PHRASE_A)), PHRASE_B, standards,
           [dict(record, now_in="card-quality.md")])
    assert _run(root, "check").returncode == 1


# --------------------------------------------------------------------------- #
# --at <ref>                                                                   #
# --------------------------------------------------------------------------- #


def test_report_at_ref_reads_brief_prompt_and_standards_as_they_stood(tmp_path):
    # v1: brief and prompt share A; brief and card-quality share C.
    root = _repo(tmp_path, _brief(("## One", PHRASE_A), ("## Two", PHRASE_C)),
                 PHRASE_A, {"card-quality.md": f"# CQ\n\n{PHRASE_C}\n"})
    v1 = _git(root, "rev-parse", "HEAD")
    # v2: brief and prompt share B; the standard no longer carries C.
    _write(root, _brief(("## One", PHRASE_B), ("## Two", PHRASE_C)),
           PHRASE_B, {"card-quality.md": "# CQ\n\nNothing shared here.\n"})
    _commit(root, "v2")

    at_v1 = _run(root, "report", "--at", v1).stdout
    assert "repeated runs 2" in at_v1
    assert "| prompt:1 | the planner sizes each card" in at_v1
    assert "| standards/card-quality.md:3 | a builder never edits" in at_v1
    assert "proof card reads" not in at_v1

    now = _run(root, "report").stdout
    assert "repeated runs 1" in now
    assert "| prompt:1 | every proof card reads" in now
    assert "card-quality" not in now


def test_at_ref_reads_the_working_tree_fixtures(tmp_path):
    root = _repo(tmp_path, _brief(("## One", PHRASE_C)), PHRASE_B, {}, [])
    v1 = _git(root, "rev-parse", "HEAD")
    never = root / "tests" / "fixtures" / "planner-never-rules"
    (never / "later.json").write_text(json.dumps([
        {"rule": "r", "now_in": "briefs/planner.md", "phrase": "a builder never edits"}
    ]), encoding="utf-8")
    out = _run(root, "report", "--at", v1).stdout
    assert "never rules held 1 of 1" in out


def _spy(monkeypatch, name: str) -> list:
    calls: list = []
    real = getattr(prompt_copies, name)

    def spy(*args):
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(prompt_copies, name, spy)
    return calls


def test_at_ref_reads_the_prompt_through_steps_in(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path, _brief(("## One", PHRASE_A)), PHRASE_A, {})
    head = _git(root, "rev-parse", "HEAD")
    steps_in = _spy(monkeypatch, "steps_in")
    prompt_steps = _spy(monkeypatch, "prompt_steps")
    code, lines = _main(capsys, root, "report", "--at", head)
    assert code == 0
    assert prompt_steps == []
    assert len(steps_in) == 1
    text, workflow = steps_in[0]
    assert workflow == "plan.yml"
    assert text == (root / ".github" / "workflows" / "plan.yml").read_text(encoding="utf-8")
    assert "repeated runs 1" in lines[0]


def test_working_tree_reads_the_prompt_through_prompt_steps(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path, _brief(("## One", PHRASE_A)), PHRASE_A, {})
    prompt_steps = _spy(monkeypatch, "prompt_steps")
    code, lines = _main(capsys, root, "report")
    assert code == 0
    assert len(prompt_steps) == 1
    (paths,) = prompt_steps[0]
    assert [Path(p) for p in paths] == [root / ".github" / "workflows" / "plan.yml"]
    assert "repeated runs 1" in lines[0]


def test_the_prompt_is_the_written_plan_epic_step_prompt_copies_returns(
        tmp_path, monkeypatch, capsys):
    # The workflow on disk shares nothing with the brief; the step lookup is
    # prompt_copies', so what it returns is the prompt the script measures.
    root = _repo(tmp_path, _brief(("## One", PHRASE_A)), PHRASE_B, {})
    steps = [
        prompt_copies.PromptStep("plan.yml", "plan", "Plan epic — on the next rung",
                                 PHRASE_C, "written"),
        prompt_copies.PromptStep("plan.yml", "plan", "Plan epic", PHRASE_A, "written"),
        prompt_copies.PromptStep("plan.yml", "plan", "Plan epic", PHRASE_C, "alias"),
    ]
    monkeypatch.setattr(prompt_copies, "prompt_steps", lambda paths: steps)
    code, lines = _main(capsys, root, "report")
    assert code == 0
    assert "prompt words 18" in lines[0]
    assert "repeated runs 1" in lines[0]
    assert any("| prompt:1 | the planner sizes" in line for line in lines)


# --------------------------------------------------------------------------- #
# the one step lookup, the one standards list, the one heading                 #
# --------------------------------------------------------------------------- #


def _tree() -> ast.Module:
    return ast.parse(SCRIPT.read_text(encoding="utf-8"))


def _strings(tree: ast.Module) -> list[str]:
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def test_script_imports_no_yaml_parser():
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        else:
            continue
        assert not {"yaml", "ruamel"} & set(names), names


def test_script_finds_the_step_only_through_prompt_copies():
    tree = _tree()
    attrs = {(n.value.id, n.attr) for n in ast.walk(tree)
             if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    assert ("prompt_copies", "prompt_steps") in attrs
    assert ("prompt_copies", "steps_in") in attrs
    # No other way into a workflow: not prompt_copies' private helpers, not a
    # node graph, not a step's `name:`/`uses:`/`steps:` read off the text.
    used = {attr for mod, attr in attrs if mod == "prompt_copies"}
    assert used <= {"prompt_steps", "steps_in", "PromptStep"}, used
    for text in _strings(tree):
        for marker in ("name:", "uses:", "steps:", "jobs:", "with:", "claude-code-action"):
            assert marker not in text, (marker, text)
    source = SCRIPT.read_text(encoding="utf-8")
    assert "compose(" not in source and "safe_load" not in source


def test_standards_list_and_heading_are_not_copied_into_the_script():
    source = SCRIPT.read_text(encoding="utf-8")
    assert planning_classify.PROMPT_HEADING not in source
    assert "Classifying the card" not in source
    for name in assemble_context.standards_for("planner"):
        assert name not in source, name
    attrs = {(n.value.id, n.attr) for n in ast.walk(_tree())
             if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    assert ("assemble_context", "standards_for") in attrs
    assert ("planning_classify", "PROMPT_HEADING") in attrs


def test_standards_are_the_ones_standards_for_returns(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path, _brief(("## One", PHRASE_A), ("## Two", PHRASE_C)),
                 PHRASE_B, {"elsewhere.md": f"# E\n\n{PHRASE_A}\n",
                            "card-quality.md": f"# CQ\n\n{PHRASE_C}\n"})
    asked: list[str] = []

    def standards_for(role):
        asked.append(role)
        return ["elsewhere.md"]

    monkeypatch.setattr(assemble_context, "standards_for", standards_for)
    code, lines = _main(capsys, root, "report")
    assert code == 0
    assert "planner" in asked
    assert "repeated runs 1" in lines[0]
    assert any("| standards/elsewhere.md:3 |" in line for line in lines)
    assert not any("card-quality" in line for line in lines)


def test_classification_section_is_the_one_prompt_heading_names(
        tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path, _brief(("## Sorting the card", f"{PHRASE_A}\n\n{PHRASE_A}"),
                                  ("## After", "Words after.")),
                 PHRASE_B, {})
    code, lines = _main(capsys, root, "report")
    assert "repeated runs 1" in lines[0]
    monkeypatch.setattr(planning_classify, "PROMPT_HEADING", "## Sorting the card")
    code, lines = _main(capsys, root, "report")
    assert code == 0
    assert "repeated runs 0" in lines[0]
    assert "brief words 4 " in lines[0]


# --------------------------------------------------------------------------- #
# normalization                                                                #
# --------------------------------------------------------------------------- #


def test_emphasis_backticks_markers_and_expressions_do_not_hide_a_repeat(tmp_path):
    brief = _brief(("## One",
                    "- **The planner** sizes `each` card against the _ledger_ "
                    "before it cuts a single sub issue for the builder."))
    prompt = ("1. The planner sizes ${{ inputs.card }} each card, against the "
              "ledger before it cuts a single sub issue for the builder!")
    root = _repo(tmp_path, brief, prompt, {})
    out = _run(root, "report").stdout
    assert "repeated runs 1" in out
    assert any(line.endswith("| prompt:1 | the planner sizes each card against the "
                             "ledger before it cuts a") for line in out.splitlines())
