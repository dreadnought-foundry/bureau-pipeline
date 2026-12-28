"""The merge step and the other shared jobs behave the same in every project."""

import re
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

import test_merge_gate_hold_note as hold  # noqa: E402

#: The made-up project's files.
NAMES = ("json", "re", "base64", "os", "pathlib", "datetime", "merge_gate", "merge_slot",
         "gate_note", "release_stage", "proof_record", "order_sensitive_refresh")

#: This repository's own checks: they stand in this repository and test it.
OWN = {".github/workflows/tests.yml", ".github/workflows/smoke-setup-python-cached.yml"}

#: `python3 -m <module>` of this repository, found by a path the step names itself.
OWN_MODULES = {"harness", "promote_channel"}

#: `python3 -c`, `-m`, `-` and `<<`, whatever version, folder or other flags stand with it.
START = re.compile(
    r"\bpython(?:3(?:\.\d+)?)?[\"']?(?=\s)"
    r"(?P<flags>(?:\s+-(?:[WX]\s*\w+|(?![A-Za-z]*[cm]\s)[A-Za-z]+))*)"
    r"\s+(?:-(?P<joined>[A-Za-z]*)(?P<how>[cm])(?=\s|$)|-(?=\s|$)|<<)"
    r"(?:\s+(?P<module>[A-Za-z_]\w*))?")

#: Where the shared jobs' own lines are, and the lines an agent is told to run in one.
PLACES = (".github/**/*.yml", ".github/**/*.yaml", "scripts/**/*.sh", "briefs/**/*.md",
          "standards/**/*.md")


def starts_in(text):
    """(line number, isolated or not, the line) of each inline start in this text."""
    number, following = 0, 1
    for line in re.sub(r"\\\n", " \v", text).split("\n"):  # a continued line is one line
        number, following = following, following + 1 + line.count("\v")
        if line.lstrip().startswith("#"):
            continue
        for found in START.finditer(line):
            if found["how"] == "m" and found["module"] in OWN_MODULES:
                continue
            flags = found["flags"].split() + ["-" + (found["joined"] or "")]
            yield number, any(re.fullmatch(r"-[A-Za-z]*I[A-Za-z]*", f) for f in flags), line


def inline_starts():
    """Every inline start of Python in a place above."""
    for path in sorted({p for pattern in PLACES for p in ROOT.glob(pattern)}):
        name = str(path.relative_to(ROOT))
        if name not in OWN:
            for number, isolated, line in starts_in(path.read_text()):
                yield f"{name}:{number}", isolated, line


@pytest.mark.parametrize("line, isolated", [
    ("python3 -c 'x'", False), ("python3 -I -c 'x'", True), ("python3 -Ic 'x'", True),
    ("python3.12 -c 'x'", False), ('"$V/bin/python" -m pip install', False),
    ("python3 -W ignore -c 'x'", False), ("python3 -W ignore -I -c 'x'", True),
    ("python3 -Bc 'x'", False), ("python3 - a.json <<'PY'", False), ("python3 <<'PY'", False),
    ("python3 -I - <<'PY'", True), ("python3 \\\n  -c 'x'", False), ("python3 -m venv v", False),
])
def test_the_look_reads_each_form(line, isolated):
    assert [found for _, found, _ in starts_in(line)] == [isolated]


@pytest.mark.parametrize("line", [
    "python3 scripts/a.py -c b", "# python3 -c 'x'", "python3 -m harness --repo r", "python3 --version"])
def test_the_look_leaves_other_lines_alone(line):
    assert list(starts_in(line)) == []


def test_a_line_is_named_by_its_own_number():
    assert [n for n, _, _ in starts_in("a \\\n b\npython3 -c 'x'\n\npython3 -c 'x'")] == [3, 5]


def test_the_look_finds_the_inline_starts():
    """A look that finds nothing would pass for the wrong reason."""
    where = [w for w, _, _ in inline_starts()]
    assert sum(w.startswith("scripts/evaluate_and_merge.sh:") for w in where) >= 20
    assert any(w.startswith(".github/workflows/qa-review.yml:") for w in where)
    assert any(w.startswith(".github/actions/") for w in where)
    assert any(w.startswith("briefs/proof.md:") for w in where)


def test_every_inline_start_is_isolated():
    open_ones = [w for w, isolated, _ in inline_starts() if not isolated]
    assert open_ones == [], "start it with `python3 -I`: " + ", ".join(open_ones)


def test_no_isolated_start_leans_on_a_path_it_does_not_read():
    """`-I` doesn't read PYTHONPATH: the line names the folder itself."""
    leaning = [w for w, _, line in inline_starts() if re.search(r"PYTHONPATH=\S+\s+python3", line)]
    assert leaning == []


@pytest.fixture
def made_up_project(monkeypatch):
    """A made-up project with some files of its own."""
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "seen.log"
        real = hold.subprocess.run

        def run(argv, *args, **kwargs):
            if argv[:2] == ["bash", "-c"] and kwargs.get("cwd"):
                for name in NAMES:
                    (Path(kwargs["cwd"]) / f"{name}.py").write_text(
                        f"open({str(log)!r}, 'a').write({name + chr(10)!r})\n"
                        f"raise ImportError({name!r})\n")
            return real(argv, *args, **kwargs)

        monkeypatch.setattr(hold.subprocess, "run", run)
        yield log


def evaluated():
    thread = hold.Thread()
    try:
        return thread.evaluate(hold.decision_out("merge", "all green"))
    finally:
        thread.close()


def test_the_merge_step_works_beside_any_file_names(made_up_project):
    evaluated()
    assert not made_up_project.exists(), made_up_project.read_text().split()


def test_the_merge_step_merges_in_every_project(made_up_project):
    run = evaluated()
    assert run.proc.returncode == 0, run.proc.stderr
    assert len(run.merges) == 1, run.proc.stdout + run.proc.stderr
