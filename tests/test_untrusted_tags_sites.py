"""Every fence site in the repo is declared (DRE-9850, epic of DRE-9847).

The untrusted tags (`scripts/untrusted_tags.py`) go inside the sentinel fence
at each place that writes one. A file that starts writing a fence after the
wiring cards have run would be a site nobody decided about, so this test reads
every file under `scripts/` and `.github/workflows/` and fails when one names
a BEGIN sentinel — any of the contract's three, `untrusted_tags.FENCES` — and
sits in neither list below.

  * EMITTERS write a fenced block into a prompt, a context file or a comment.
    Whether each one is tagged is the wiring cards' call; this list says only
    that the call was made.
  * READERS name a sentinel without writing a fenced block: the check, the
    sanitizer, the census that reads job logs and the dead-run reader.

A new fence site turns this red until somebody adds it to one list.

Run: cd bureau-pipeline && python3 -m pytest tests/test_untrusted_tags_sites.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import untrusted_tags  # noqa: E402

#: The directories read, relative to the repo's root.
SCANNED = ("scripts", ".github/workflows")

#: The files that write a fenced block.
EMITTERS = frozenset({
    ".github/workflows/agent-task.yml",
    ".github/workflows/plan.yml",
    ".github/workflows/proof-task.yml",
    ".github/workflows/triage-repair.yml",
    ".github/workflows/alarm-repair.yml",
    "scripts/fix_context.py",
    "scripts/review_card_context.py",
    "scripts/repair_context.py",
    "scripts/spoken_thread.py",
    "scripts/planning_classify.py",
    "scripts/plan_initiative_context.py",
    "scripts/groom_verify_agent.py",
    "scripts/groom_judgement.py",
    "scripts/alarm_repair.py",
    "scripts/bug_triage.py",
    "scripts/reversible_check.py",
})

#: The files that name a sentinel without writing a fenced block.
READERS = frozenset({
    "scripts/effort_sweep_census.py",
    "scripts/dead_run.py",
    "scripts/sanitize_untrusted.py",
    "scripts/untrusted_tags.py",
})


def begin_sentinels() -> tuple[str, ...]:
    """The contract's three BEGIN lines, read off the module that checks them."""
    return tuple(untrusted_tags.FENCES)


def fence_sites(root: Path) -> set[str]:
    """Every file under `SCANNED` in `root` whose text names a BEGIN
    sentinel, as a path relative to `root` with `/` separators. A file that
    is not UTF-8 text is read with its undecodable bytes replaced, so a
    sentinel in it is still found."""
    found = set()
    for top in SCANNED:
        base = root / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            # Python's byte-code cache holds a module's constants, sentinels
            # among them: it is a copy of a source file read here already.
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if any(begin in text for begin in begin_sentinels()):
                found.add(path.relative_to(root).as_posix())
    return found


def undeclared(root: Path) -> list[str]:
    """The fence sites in `root` that are in neither list."""
    return sorted(fence_sites(root) - EMITTERS - READERS)


def test_every_fence_site_on_this_branch_is_declared():
    assert undeclared(ROOT) == [], (
        "a file writes an untrusted-text fence but is in neither list of "
        "tests/test_untrusted_tags_sites.py — decide whether its fence is "
        "tagged (scripts/untrusted_tags.py) and add it to EMITTERS, or to "
        "READERS when it only names a sentinel")


def test_the_two_lists_name_files_that_exist_and_do_not_overlap():
    assert not EMITTERS & READERS
    missing = sorted(p for p in EMITTERS | READERS if not (ROOT / p).is_file())
    assert missing == [], f"a declared site no longer exists: {missing}"


def test_every_emitter_still_writes_a_fence():
    """An emitter that stopped writing a fence belongs on neither list, or on
    READERS: the list stays the record of where fences are."""
    sites = fence_sites(ROOT)
    assert sorted(EMITTERS - sites) == []


def test_the_scan_reads_the_contracts_three_sentinels():
    assert begin_sentinels() == (
        "===== BEGIN UNTRUSTED CARD TEXT =====",
        "===== BEGIN UNTRUSTED INITIATIVE CONTEXT =====",
        "===== BEGIN QUOTED COMMENT =====",
    )


def _tree(tmp_path: Path) -> Path:
    """A copy of the repo's scanned files, for adding a fixture to."""
    for rel in sorted(EMITTERS | READERS):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / rel).read_bytes())
    return tmp_path


@pytest.mark.parametrize("where, begin", [
    ("scripts/new_context.py", "===== BEGIN UNTRUSTED CARD TEXT ====="),
    ("scripts/nested/deeper.py", "===== BEGIN QUOTED COMMENT ====="),
    (".github/workflows/new-agent.yml", "===== BEGIN UNTRUSTED INITIATIVE CONTEXT ====="),
])
def test_a_new_fence_site_outside_both_lists_fails(tmp_path, where, begin):
    root = _tree(tmp_path)
    assert undeclared(root) == []
    fixture = root / where
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text(f'print("{begin}")\nprint("body")\n', encoding="utf-8")
    assert undeclared(root) == [where]


def test_a_file_naming_no_begin_sentinel_is_not_a_site(tmp_path):
    root = _tree(tmp_path)
    (root / "scripts" / "quiet.py").write_text(
        'END = "===== END UNTRUSTED CARD TEXT ====="\n', encoding="utf-8")
    assert undeclared(root) == []


def test_a_byte_code_cache_is_not_a_site(tmp_path):
    root = _tree(tmp_path)
    cache = root / "scripts" / "__pycache__"
    cache.mkdir()
    (cache / "new_context.cpython-312.pyc").write_bytes(
        b"\x00\x01===== BEGIN UNTRUSTED CARD TEXT =====\x00")
    assert undeclared(root) == []


def test_a_file_outside_the_scanned_directories_is_not_read(tmp_path):
    root = _tree(tmp_path)
    (root / "docs").mkdir()
    (root / "docs" / "fence.md").write_text(
        "===== BEGIN UNTRUSTED CARD TEXT =====\n", encoding="utf-8")
    assert undeclared(root) == []
