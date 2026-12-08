"""How many times each fleet prompt is written out (DRE-9628).

Thirty-two model steps across `.github/workflows/` carry a `prompt:`, and on
2026-12-05 only 23 of those texts were distinct: nine are byte-identical second
and third copies. Sibling cards replace each repeat with a YAML alias of the
first step's anchored prompt (`prompt: &build_prompt |` … `prompt:
*build_prompt`), which GitHub Actions has accepted since 2025-09-18.

`scripts/prompt_copies.py` is the reader those cards prove themselves with:

  * `list` says, per prompt step, whether its prompt is WRITTEN out or is an
    ALIAS — read from the composed node graph, because a loaded alias and a
    loaded copy are the same string;
  * `check` names every prompt written out whose text repeats one written out
    earlier, and `copies(workflow_paths)` is the same check as a function;
  * `compare --base <ref>` renders every prompt step at a git ref and in the
    working tree and says which ones changed. It is tested here against
    throwaway git repositories, never a mocked `git`.

Run: cd bureau-pipeline && python3 -m pytest tests/test_prompt_copies.py -v
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import prompt_copies as pc  # noqa: E402

SCRIPT = ROOT / "scripts" / "prompt_copies.py"
WORKFLOWS = ROOT / ".github" / "workflows"

ACTION = "anthropics/claude-code-action@9eb012b6d0900c2b9eede65ee1758cec4d2973e9"

PROSE = (
    "You are the build agent for card ${{ inputs.card }}.\n"
    "Read the brief, then build it. Run ${{ github.run_id }} owns the branch.\n"
)


def _workflow(*steps: str) -> str:
    """A workflow with one job whose steps are the given YAML snippets, each
    already indented for the `steps:` list."""
    return (
        "name: fixture\n"
        "on:\n"
        "  workflow_dispatch:\n"
        "jobs:\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Check out\n"
        "        uses: actions/checkout@v4\n"
        + "".join(steps)
    )


def _written(name: str, prose: str = PROSE, anchor: str | None = None) -> str:
    head = f"prompt: &{anchor} |" if anchor else "prompt: |"
    body = "".join(f"            {line}\n" for line in prose.splitlines())
    return (
        f"      - name: {name}\n"
        f"        uses: {ACTION}\n"
        "        with:\n"
        f"          {head}\n"
        f"{body}"
    )


def _alias(name: str, anchor: str) -> str:
    return (
        f"      - name: {name}\n"
        f"        uses: {ACTION}\n"
        "        with:\n"
        f"          prompt: *{anchor}\n"
    )


#: The first step anchors its prompt, the retry is an alias of it.
ALIASED = _workflow(
    _written("Implement card", anchor="build_prompt"),
    _alias("Implement card (retry 1)", "build_prompt"),
)

#: The same two steps with the text pasted in place of the alias.
PASTED = _workflow(
    _written("Implement card"),
    _written("Implement card (retry 1)"),
)


def _write(directory: Path, name: str, text: str) -> Path:
    path = directory / ".github" / "workflows" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True, text=True, cwd=cwd, timeout=120,
    )


def _git(repo: Path, *args: str) -> str:
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    })
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          text=True, env=env, check=True, timeout=60)
    return done.stdout


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    """A throwaway git repository whose one commit holds `files` under
    `.github/workflows/`, tagged `base`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    for name, text in files.items():
        _write(repo, name, text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "tag", "base")
    return repo


class TestList:
    def test_an_alias_is_reported_alias_and_the_anchor_written(self, tmp_path):
        path = _write(tmp_path, "agent-task.yml", ALIASED)
        steps = pc.prompt_steps([path])
        assert [(s.step, s.form) for s in steps] == [
            ("Implement card", "written"),
            ("Implement card (retry 1)", "alias"),
        ]

    def test_a_pasted_copy_is_reported_written(self, tmp_path):
        path = _write(tmp_path, "agent-task.yml", PASTED)
        assert [s.form for s in pc.prompt_steps([path])] == ["written", "written"]

    def test_the_list_line_names_workflow_job_step_digest_and_form(self, tmp_path):
        _write(tmp_path, "agent-task.yml", ALIASED)
        done = _run("list", "--root", str(tmp_path))
        assert done.returncode == 0, done.stderr
        digest = hashlib.sha256(
            pc.prompt_steps([tmp_path / ".github/workflows/agent-task.yml"])[0]
            .text.encode("utf-8")).hexdigest()[:12]
        assert done.stdout.splitlines() == [
            f"prompt-step: agent-task.yml | build | Implement card | {digest} | written",
            f"prompt-step: agent-task.yml | build | Implement card (retry 1) | {digest} | alias",
        ]

    def test_only_claude_code_action_steps_with_a_prompt_are_prompt_steps(self, tmp_path):
        other = (
            "      - name: Not a model step\n"
            "        uses: actions/github-script@v7\n"
            "        with:\n"
            "          prompt: |\n"
            "            not a prompt for a model\n"
            "      - name: A model step with no prompt\n"
            f"        uses: {ACTION}\n"
            "        with:\n"
            "          claude_args: --max-turns 3\n"
        )
        path = _write(tmp_path, "x.yml", _workflow(other, _written("Real one")))
        assert [s.step for s in pc.prompt_steps([path])] == ["Real one"]

    def test_the_repository_has_thirty_two_prompt_steps(self):
        # 32, and DRE-9619's two build continuations, which alias the build
        # prompt and so add no distinct text, less the Operator Agent's two
        # (its reader and its `do` planner), deleted with its workflow by
        # DRE-9729.
        steps = pc.prompt_steps(sorted(WORKFLOWS.glob("*.yml")))
        assert len(steps) == 32
        assert len({s.text for s in steps}) == 21


class TestCheck:
    def test_an_alias_is_not_a_copy(self, tmp_path):
        path = _write(tmp_path, "agent-task.yml", ALIASED)
        assert pc.copies([path]) == []
        done = _run("check", "--root", str(tmp_path))
        assert done.returncode == 0, done.stdout + done.stderr
        assert "prompt-copy:" not in done.stdout
        assert done.stdout.strip() == "prompt-copies: 0 copies across 2 prompt steps"

    def test_the_pasted_text_is_exactly_one_copy(self, tmp_path):
        path = _write(tmp_path, "agent-task.yml", PASTED)
        found = pc.copies([path])
        assert len(found) == 1
        done = _run("check", "--root", str(tmp_path))
        assert done.returncode == 1
        assert [ln for ln in done.stdout.splitlines() if ln.startswith("prompt-copy:")] == [
            "prompt-copy: agent-task.yml | Implement card (retry 1) "
            "| repeats agent-task.yml | Implement card",
        ]

    def test_a_copy_is_found_across_workflows(self, tmp_path):
        first = _write(tmp_path, "a.yml", _workflow(_written("Build in a")))
        second = _write(tmp_path, "b.yml", _workflow(_written("Build in b")))
        found = pc.copies([first, second])
        assert [str(c) for c in found] == [
            "prompt-copy: b.yml | Build in b | repeats a.yml | Build in a",
        ]

    def test_one_character_apart_is_not_a_copy(self, tmp_path):
        path = _write(tmp_path, "x.yml", _workflow(
            _written("One"), _written("Two", prose=PROSE.replace("brief", "Brief"))))
        assert pc.copies([path]) == []

    def test_the_third_copy_repeats_the_first_written(self, tmp_path):
        path = _write(tmp_path, "x.yml", _workflow(
            _written("One"), _written("Two"), _written("Three")))
        assert [(c.step, c.first_step) for c in pc.copies([path])] == [
            ("Two", "One"), ("Three", "One"),
        ]

    def test_workflow_option_narrows_the_files_read(self, tmp_path):
        _write(tmp_path, "a.yml", PASTED)
        _write(tmp_path, "b.yml", _workflow(_written("Alone", prose="Other text.\n")))
        done = _run("check", "--root", str(tmp_path), "--workflow", "b.yml")
        assert done.returncode == 0, done.stdout
        assert done.stdout.strip() == "prompt-copies: 0 copies across 1 prompt steps"

    def test_the_repository_today_holds_no_copies(self):
        done = _run("check")
        assert done.returncode == 0, done.stdout
        lines = [ln for ln in done.stdout.splitlines() if ln.startswith("prompt-copy:")]
        per_file: dict[str, int] = {}
        for line in lines:
            workflow = line.split(": ", 1)[1].split(" | ")[0]
            per_file[workflow] = per_file.get(workflow, 0) + 1
        # This card measured nine copies on 2026-12-05. The sibling cards
        # that write the aliases (DRE-9629, DRE-9630) brought them to zero.
        # DRE-9629: the build, proof and verifier retries alias their first
        # step's prompt. DRE-9630: plan.yml's four next-rung retries alias
        # theirs, so no workflow holds a copy. A copy that comes back is
        # named here by its workflow. DRE-9619's two build continuations
        # alias the build prompt too, bringing the steps to 34, and DRE-9729
        # deleted the Operator Agent's two, bringing them to 32.
        assert per_file == {}
        assert done.stdout.strip() == "prompt-copies: 0 copies across 32 prompt steps"


class TestCompare:
    def test_replacing_a_copy_with_an_alias_of_the_same_text_is_identical(self, tmp_path):
        repo = _repo(tmp_path, {"agent-task.yml": PASTED})
        _write(repo, "agent-task.yml", ALIASED)
        done = _run("compare", "--base", "base", "--root", str(repo))
        assert done.returncode == 0, done.stdout + done.stderr
        assert done.stdout.splitlines() == [
            "prompt-compare: agent-task.yml | Implement card | identical",
            "prompt-compare: agent-task.yml | Implement card (retry 1) | identical",
            "prompt-compare: 2 identical, 0 changed, 0 added, 0 removed",
        ]

    def test_one_character_changed_in_one_prompt_is_changed(self, tmp_path):
        repo = _repo(tmp_path, {"agent-task.yml": ALIASED})
        _write(repo, "agent-task.yml", _workflow(
            _written("Implement card", anchor="build_prompt"),
            _written("Implement card (retry 1)", prose=PROSE.replace("brief", "Brief")),
        ))
        done = _run("compare", "--base", "base", "--root", str(repo))
        assert done.returncode == 1, done.stdout + done.stderr
        assert done.stdout.splitlines() == [
            "prompt-compare: agent-task.yml | Implement card | identical",
            "prompt-compare: agent-task.yml | Implement card (retry 1) | changed",
            "prompt-compare: 1 identical, 1 changed, 0 added, 0 removed",
        ]

    def test_an_added_step_passes_and_a_removed_one_fails(self, tmp_path):
        repo = _repo(tmp_path, {"a.yml": _workflow(_written("Kept"), _written("Gone"))})
        _write(repo, "a.yml", _workflow(_written("Kept"), _written("New")))
        done = _run("compare", "--base", "base", "--root", str(repo))
        assert done.returncode == 1
        assert done.stdout.splitlines() == [
            "prompt-compare: a.yml | Kept | identical",
            "prompt-compare: a.yml | New | added",
            "prompt-compare: a.yml | Gone | removed",
            "prompt-compare: 1 identical, 0 changed, 1 added, 1 removed",
        ]

        _write(repo, "a.yml", _workflow(_written("Kept"), _written("Gone"),
                                        _written("New")))
        done = _run("compare", "--base", "base", "--root", str(repo))
        assert done.returncode == 0, done.stdout
        assert done.stdout.splitlines()[-1] == (
            "prompt-compare: 2 identical, 0 changed, 1 added, 0 removed")

    def test_a_workflow_deleted_from_the_tree_is_removed(self, tmp_path):
        repo = _repo(tmp_path, {"a.yml": _workflow(_written("Only"))})
        (repo / ".github" / "workflows" / "a.yml").unlink()
        done = _run("compare", "--base", "base", "--root", str(repo))
        assert done.returncode == 1
        assert "prompt-compare: a.yml | Only | removed" in done.stdout

    def test_a_changed_expression_is_changed(self, tmp_path):
        repo = _repo(tmp_path, {"a.yml": _workflow(_written("Only"))})
        _write(repo, "a.yml", _workflow(_written(
            "Only", prose=PROSE.replace("inputs.card", "inputs.card_id"))))
        done = _run("compare", "--base", "base", "--root", str(repo))
        assert done.returncode == 1
        assert "prompt-compare: a.yml | Only | changed" in done.stdout


class TestRender:
    def test_every_expression_is_replaced_by_a_value_from_its_own_text(self):
        rendered = pc.render("card ${{ inputs.card }} run ${{ github.run_id }}")
        assert "${{" not in rendered
        assert rendered == pc.render("card ${{ inputs.card }} run ${{ github.run_id }}")
        assert pc.render("${{ inputs.card }}") != pc.render("${{ inputs.other }}")

    def test_the_same_expression_renders_the_same_wherever_it_sits(self):
        one = pc.render("a ${{ inputs.card }}")
        two = pc.render("b ${{ inputs.card }}")
        assert one[2:] == two[2:]

    def test_text_outside_expressions_is_untouched(self):
        assert pc.render("plain prose\nno expressions\n") == "plain prose\nno expressions\n"


@pytest.mark.parametrize("anchor", ["build_prompt", "proof_prompt", "verifier_prompt",
                                    "plan_prompt", "replan_prompt", "postreplan_prompt",
                                    "rollup_prompt"])
def test_each_contract_anchor_name_reads_as_written_then_alias(tmp_path, anchor):
    # The anchor names the sibling cards will write; none may trip the reader.
    path = _write(tmp_path, "x.yml", _workflow(
        _written("First", anchor=anchor), _alias("Second", anchor)))
    assert [s.form for s in pc.prompt_steps([path])] == ["written", "alias"]
    assert pc.copies([path]) == []
