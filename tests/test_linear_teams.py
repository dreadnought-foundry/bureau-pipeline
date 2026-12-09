"""RED-first: which Linear teams the pipeline reads (DRE-7162).

Each company gets its own Linear team (the CEO's decision of Oct. 9), and
until this card every reader filtered on the team `DRE` alone. One setting,
`config/linear-teams.json`, now names the teams: a `default` every repo's
cards live in, and `repos`, a repo slug (a key of `config/repo-map.json`) to
the team that repo's cards are filed in. `scripts/linear_teams.py` is the only
code that opens it:

  * `team_keys()` — the `default` first, then each other team once, in file
    order: every team a reader asks Linear for.
  * `team_for_repo(slug)` — the repo's team, or the `default`.

A missing or malformed file raises `LinearTeamsError`, never a default: a team
list nobody wrote would read a board nobody chose.

Run: cd bureau-pipeline && python3 -m pytest tests/test_linear_teams.py -v
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import linear_teams  # noqa: E402

REPO_MAP = json.loads((ROOT / "config" / "repo-map.json").read_text(encoding="utf-8"))


def _setting(tmp_path, monkeypatch, doc) -> Path:
    path = tmp_path / "linear-teams.json"
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    monkeypatch.setattr(linear_teams, "PATH", str(path))
    return path


# --------------------------------------------------------------------------
# the shipped file
# --------------------------------------------------------------------------
def test_the_reader_resolves_the_file_off_its_own_directory():
    assert Path(linear_teams.PATH) == ROOT / "config" / "linear-teams.json"
    assert Path(linear_teams.REPO_MAP_PATH) == ROOT / "config" / "repo-map.json"


def test_the_shipped_file_reads_dre_alone():
    assert linear_teams.team_keys() == ["DRE"]


def test_the_shipped_file_ships_with_no_repo_named():
    doc = json.loads((ROOT / "config" / "linear-teams.json").read_text(encoding="utf-8"))
    assert doc["default"] == "DRE"
    assert doc["repos"] == {}


@pytest.mark.parametrize("slug", sorted(REPO_MAP))
def test_the_shipped_file_files_every_repo_in_dre(slug):
    assert linear_teams.team_for_repo(slug) == "DRE"


# --------------------------------------------------------------------------
# a second team
# --------------------------------------------------------------------------
def test_a_repo_on_its_own_team_adds_that_team_after_the_default(tmp_path, monkeypatch):
    _setting(tmp_path, monkeypatch, {"default": "DRE", "repos": {"deltasolv": "DSV"}})
    assert linear_teams.team_keys() == ["DRE", "DSV"]
    assert linear_teams.team_for_repo("deltasolv") == "DSV"


def test_a_repo_not_named_is_filed_in_the_default(tmp_path, monkeypatch):
    _setting(tmp_path, monkeypatch, {"default": "DRE", "repos": {"deltasolv": "DSV"}})
    assert linear_teams.team_for_repo("bureau-pipeline") == "DRE"
    assert linear_teams.team_for_repo("no-such-repo") == "DRE"


def test_two_repos_on_one_team_list_that_team_once(tmp_path, monkeypatch):
    _setting(tmp_path, monkeypatch, {"default": "DRE", "repos": {
        "deltasolv": "DSV", "atlas": "DSV", "portico": "POR"}})
    assert linear_teams.team_keys() == ["DRE", "DSV", "POR"]
    assert linear_teams.team_for_repo("atlas") == "DSV"


def test_a_repo_filed_in_the_default_does_not_list_it_twice(tmp_path, monkeypatch):
    _setting(tmp_path, monkeypatch, {"default": "DRE", "repos": {
        "deltasolv": "DRE", "atlas": "ATL"}})
    assert linear_teams.team_keys() == ["DRE", "ATL"]


def test_a_path_handed_in_is_read_instead_of_the_shipped_one(tmp_path):
    path = tmp_path / "teams.json"
    path.write_text(json.dumps({"default": "DRE", "repos": {"deltasolv": "DSV"}}),
                    encoding="utf-8")
    assert linear_teams.team_keys(str(path)) == ["DRE", "DSV"]
    assert linear_teams.team_for_repo("deltasolv", str(path)) == "DSV"


# --------------------------------------------------------------------------
# refused, never defaulted
# --------------------------------------------------------------------------
def test_a_missing_file_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(linear_teams, "PATH", str(tmp_path / "absent.json"))
    with pytest.raises(linear_teams.LinearTeamsError, match="absent.json"):
        linear_teams.team_keys()
    with pytest.raises(linear_teams.LinearTeamsError):
        linear_teams.team_for_repo("deltasolv")


def test_a_file_that_is_not_json_raises(tmp_path, monkeypatch):
    _setting(tmp_path, monkeypatch, "{not json")
    with pytest.raises(linear_teams.LinearTeamsError):
        linear_teams.team_keys()


@pytest.mark.parametrize("doc, names", [
    ([], "object"),
    ({"repos": {}}, "default"),
    ({"default": "DRE"}, "repos"),
    ({"default": "DRE", "repos": []}, "repos"),
])
def test_a_file_missing_a_key_or_of_the_wrong_shape_raises(tmp_path, monkeypatch, doc, names):
    _setting(tmp_path, monkeypatch, doc)
    with pytest.raises(linear_teams.LinearTeamsError, match=names):
        linear_teams.team_keys()


@pytest.mark.parametrize("doc", [
    {"default": "dre", "repos": {}},
    {"default": "", "repos": {}},
    {"default": 7, "repos": {}},
    {"default": "DRE", "repos": {"deltasolv": "DS-V"}},
    {"default": "DRE", "repos": {"deltasolv": "dsv"}},
    {"default": "DRE", "repos": {"deltasolv": None}},
])
def test_a_malformed_team_key_raises(tmp_path, monkeypatch, doc):
    _setting(tmp_path, monkeypatch, doc)
    with pytest.raises(linear_teams.LinearTeamsError, match="team key"):
        linear_teams.team_keys()


def test_a_repo_not_in_the_repo_map_raises(tmp_path, monkeypatch):
    _setting(tmp_path, monkeypatch, {"default": "DRE", "repos": {"no-such-repo": "NSR"}})
    with pytest.raises(linear_teams.LinearTeamsError, match="no-such-repo"):
        linear_teams.team_keys()
    with pytest.raises(linear_teams.LinearTeamsError, match="repo-map.json"):
        linear_teams.team_for_repo("no-such-repo")
