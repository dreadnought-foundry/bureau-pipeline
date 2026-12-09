"""The Linear team key is read off the setting, never written in a script (DRE-7162).

Each company gets its own Linear team, and `config/linear-teams.json` — read
only through `scripts/linear_teams.py` — names every team the pipeline reads.
A quoted `"DRE"` or `'DRE'` in a script is the team key written in by hand: a
reader that sees one team however many the setting names.

On `main` at 211f4cc, 31 lines in 19 files held one. DRE-7162 converts the
epic cap and the groom context; the other lines — 28 in 17 files once `main`
at 454b5736 (DRE-9916) added a third to `proof_overdue.py` — belong to the
cards after it, and each is listed below with the exact number of lines it may
hold. A file holding MORE lines than its entry fails, and so does a file
holding FEWER, so the card that converts a file must lower or remove its entry
in the same pull request. An entry tracks what `main` holds today, so it rises
when another card adds a line to a file still on the list; what never happens
is a file off the list gaining one, or a converted file getting one back.

Card numbers written as `DRE-<digits>` are a separate gap (the identifier, not
the team) and are not matched: the pattern wants the quote right after `DRE`.

Run: cd bureau-pipeline && python3 -m pytest tests/test_linear_team_literal_guard.py -v
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

#: A quoted team key: `"DRE"` or `'DRE'`.
TEAM_LITERAL = re.compile(r"""(["'])DRE\1""")

#: The files a later card converts, each with the exact number of lines it
#: holds today. Lower or remove an entry in the pull request that converts it.
EXEMPT: dict[str, int] = {
    # the card WIP cap and promotion
    "reconcile.py": 2,
    "door_reads.py": 1,
    # card creation and look-ups
    "linear_ops.py": 6,
    # repair and hygiene
    "repair_card.py": 1,
    "structural_repair.py": 1,
    "medic_discharge.py": 1,
    "parts_cleanup.py": 1,
    "hygiene_blockers.py": 2,
    "check_prose_blockers.py": 1,
    "repo_held_epics.py": 1,
    # proof and board
    "proof_dispatch.py": 1,
    "proof_overdue.py": 3,
    "proof_shadow.py": 1,
    "board_snapshot.py": 2,
    "ready_lane_writers.py": 1,
    "backlog_cutover.py": 1,
    "hand_work_migration.py": 2,
}

#: Converted by DRE-7162, or the reader itself: never on the list.
CONVERTED = ("epic_cap.py", "groom_context.py", "linear_teams.py")


def literal_lines(directory: Path) -> dict[str, int]:
    """Each `*.py` file directly in `directory` that holds a quoted team key,
    and how many of its lines do."""
    counts: dict[str, int] = {}
    for path in sorted(directory.glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        n = sum(1 for line in text.splitlines() if TEAM_LITERAL.search(line))
        if n:
            counts[path.name] = n
    return counts


def violations(counts: dict[str, int], exempt: dict[str, int]) -> list[str]:
    """Every file that breaks the rule, each with why."""
    out = []
    for name, n in sorted(counts.items()):
        allowed = exempt.get(name)
        if allowed is None:
            out.append(f"scripts/{name}: {n} line(s) hold a quoted team key — "
                       "read it through linear_teams.team_keys() instead")
        elif n > allowed:
            out.append(f"scripts/{name}: {n} line(s) hold a quoted team key, "
                       f"{allowed} allowed — the exempt list only shrinks")
    for name, allowed in sorted(exempt.items()):
        n = counts.get(name, 0)
        if n < allowed:
            out.append(f"scripts/{name}: {n} line(s) hold a quoted team key, "
                       f"but its entry allows {allowed} — lower or remove the "
                       "entry so the list only shrinks")
    return out


# --------------------------------------------------------------------------
# the repo
# --------------------------------------------------------------------------
def test_no_script_holds_a_quoted_team_key_beyond_the_exempt_list():
    assert violations(literal_lines(SCRIPTS), EXEMPT) == []


@pytest.mark.parametrize("name", CONVERTED)
def test_the_converted_files_are_not_on_the_list(name):
    assert name not in EXEMPT
    assert (SCRIPTS / name).exists()
    assert literal_lines(SCRIPTS).get(name, 0) == 0


# --------------------------------------------------------------------------
# the rule, on fixtures
# --------------------------------------------------------------------------
def _scripts(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, body in files.items():
        (tmp_path / name).write_text(body, encoding="utf-8")
    return tmp_path


def test_a_fixture_inside_its_entries_passes(tmp_path):
    d = _scripts(tmp_path, {
        "old.py": 'TEAM = "DRE"\nQ = """team: {key: {eq: \'DRE\'}}"""\n',
        "clean.py": "TEAM = linear_teams.team_keys()\n",
    })
    assert violations(literal_lines(d), {"old.py": 2}) == []


def test_a_quoted_key_added_to_a_file_not_on_the_list_fails(tmp_path):
    d = _scripts(tmp_path, {"new.py": 'filter = {"team": {"key": {"eq": "DRE"}}}\n'})
    found = violations(literal_lines(d), {})
    assert len(found) == 1 and "scripts/new.py" in found[0]


def test_single_quotes_are_caught_too(tmp_path):
    d = _scripts(tmp_path, {"new.py": "TEAM = 'DRE'\n"})
    assert violations(literal_lines(d), {}) != []


def test_an_exempt_file_that_gains_a_line_fails(tmp_path):
    d = _scripts(tmp_path, {"old.py": 'A = "DRE"\nB = "DRE"\n'})
    found = violations(literal_lines(d), {"old.py": 1})
    assert len(found) == 1 and "2 line(s)" in found[0] and "1 allowed" in found[0]


def test_an_exempt_file_holding_fewer_lines_than_its_entry_fails(tmp_path):
    d = _scripts(tmp_path, {"old.py": 'A = "DRE"\n'})
    found = violations(literal_lines(d), {"old.py": 2})
    assert len(found) == 1 and "allows 2" in found[0]


def test_an_exempt_file_converted_whole_fails_until_its_entry_goes(tmp_path):
    d = _scripts(tmp_path, {"old.py": "A = linear_teams.team_keys()\n"})
    assert violations(literal_lines(d), {"old.py": 1}) != []
    assert violations(literal_lines(d), {}) == []


def test_two_keys_on_one_line_count_as_one_line(tmp_path):
    d = _scripts(tmp_path, {"old.py": 'A, B = "DRE", "DRE"\n'})
    assert literal_lines(d) == {"old.py": 1}


def test_a_card_number_is_not_a_team_key(tmp_path):
    d = _scripts(tmp_path, {"cards.py": 'CARD = "DRE-7162"\nPAT = r"DRE-\\d+"\n'})
    assert literal_lines(d) == {}
