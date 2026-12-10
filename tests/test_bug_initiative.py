"""RED-first: every project has a standing Bugs and defects initiative whose
mandate never expires, and a bug card reads as sitting under its own
project's one (DRE-10067).

The CEO accepted the bug priority decision on 2026-11-14 (agent-bureau's
`architecture/decisions/adr-bug-priority-scale.md`): every project has a
standing Bugs and defects initiative. That decision is the mandate, recorded
once in `config/bug-initiative.json` and read by `scripts/bug_initiative.py`.
No Linear initiative is made and nothing is sent to Linear. The projects are
the keys of `config/repo-map.json`, read off the file.

Run: cd bureau-pipeline && python3 -m pytest tests/test_bug_initiative.py -v
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import bug_initiative  # noqa: E402
import epic_initiative  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import operator_rules  # noqa: E402

CONFIG = ROOT / "config" / "bug-initiative.json"
REPO_MAP = ROOT / "config" / "repo-map.json"
KEYS = {"name", "epics", "cards_per_epic", "kept_acts", "ends", "decided",
        "decided_by", "source", "why"}


def repo_keys() -> list[str]:
    return list(json.loads(REPO_MAP.read_text(encoding="utf-8")))


def card(*labels, identifier="DRE-1"):
    return {"identifier": identifier,
            "labels": {"nodes": [{"name": name} for name in labels]}}


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def write(tmp_path, data) -> Path:
    path = tmp_path / "bug-initiative.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# the config file
# --------------------------------------------------------------------------
def test_the_config_records_the_ceos_decision_as_a_standing_mandate():
    data = config()
    assert set(data) == KEYS
    assert data["name"] == "Bugs and defects"
    assert data["epics"] == 1
    assert data["cards_per_epic"] == 12
    assert data["kept_acts"] == []
    assert data["ends"] == "standing"
    assert data["decided"] == "2026-11-14"
    assert data["decided_by"] == "the CEO"
    assert isinstance(data["why"], str) and data["why"].strip()


def test_the_config_names_the_same_source_as_the_bug_levels():
    levels = json.loads((ROOT / "config" / "bug-levels.json").read_text())
    assert config()["source"] == levels["source"]


def test_the_committed_config_loads():
    assert bug_initiative.load() == config()
    assert bug_initiative.load(CONFIG) == config()


@pytest.mark.parametrize("key", sorted(KEYS))
def test_a_config_missing_any_key_raises(tmp_path, key):
    data = config()
    del data[key]
    with pytest.raises(ValueError, match=key):
        bug_initiative.load(write(tmp_path, data))


@pytest.mark.parametrize("ends", ["2027-01-01", "never", "", None, "Standing"])
def test_a_config_whose_ends_is_not_standing_raises(tmp_path, ends):
    data = config()
    data["ends"] = ends
    with pytest.raises(ValueError, match="ends"):
        bug_initiative.load(write(tmp_path, data))


@pytest.mark.parametrize("cards", [13, 0, -1, 1.5, "12", True, None])
def test_a_config_whose_cards_per_epic_is_outside_1_to_12_raises(tmp_path, cards):
    data = config()
    data["cards_per_epic"] = cards
    with pytest.raises(ValueError, match="cards_per_epic"):
        bug_initiative.load(write(tmp_path, data))


@pytest.mark.parametrize("cards", [1, 12])
def test_cards_per_epic_at_either_end_of_1_to_12_loads(tmp_path, cards):
    data = config()
    data["cards_per_epic"] = cards
    assert bug_initiative.load(write(tmp_path, data))["cards_per_epic"] == cards


@pytest.mark.parametrize("epics", [0, -2, 1.0, "1", True, None])
def test_a_config_whose_epics_is_not_a_positive_whole_number_raises(tmp_path, epics):
    data = config()
    data["epics"] = epics
    with pytest.raises(ValueError, match="epics"):
        bug_initiative.load(write(tmp_path, data))


@pytest.mark.parametrize("acts", [["launch-the-rockets"], "aws-access",
                                  [operator_rules.KEPT_ACTS[0], 7], None])
def test_a_config_with_an_unknown_kept_act_raises(tmp_path, acts):
    data = config()
    data["kept_acts"] = acts
    with pytest.raises(ValueError, match="kept_acts"):
        bug_initiative.load(write(tmp_path, data))


def test_a_known_kept_act_loads(tmp_path):
    data = config()
    data["kept_acts"] = [operator_rules.KEPT_ACTS[0]]
    assert bug_initiative.load(write(tmp_path, data))["kept_acts"] == \
        [operator_rules.KEPT_ACTS[0]]


def test_a_config_that_is_not_one_json_object_raises(tmp_path):
    with pytest.raises(ValueError):
        bug_initiative.load(write(tmp_path, ["not", "an", "object"]))


# --------------------------------------------------------------------------
# projects and names
# --------------------------------------------------------------------------
def test_projects_are_the_repo_map_keys_in_file_order():
    assert bug_initiative.projects() == repo_keys()
    assert len(bug_initiative.projects()) >= 1


def test_projects_are_read_off_the_file_never_listed_in_the_module(
        tmp_path, monkeypatch):
    other = tmp_path / "repo-map.json"
    other.write_text(json.dumps({"zeta": "o/zeta", "alpha": "o/alpha"}))
    monkeypatch.setattr(bug_initiative, "REPO_MAP", other)
    assert bug_initiative.projects() == ["zeta", "alpha"]
    source = (ROOT / "scripts" / "bug_initiative.py").read_text()
    for key in repo_keys():
        assert f'"{key}"' not in source and f"'{key}'" not in source


def test_name_is_the_project_then_the_files_name():
    assert bug_initiative.name("portico") == "portico · Bugs and defects"


def test_name_reads_the_files_name(tmp_path, monkeypatch):
    data = config()
    data["name"] = "Defects"
    monkeypatch.setattr(bug_initiative, "CONFIG", write(tmp_path, data))
    assert bug_initiative.name("portico") == "portico · Defects"


# --------------------------------------------------------------------------
# project_of and initiative_of
# --------------------------------------------------------------------------
@pytest.mark.parametrize("project", repo_keys())
def test_project_of_reads_the_one_routable_repo_label(project):
    assert bug_initiative.project_of(card("Bug", f"repo:{project}")) == project


def test_project_of_lowercases_the_slug():
    assert bug_initiative.project_of(card("Bug", "repo:Portico")) == "portico"
    assert bug_initiative.project_of(card("Bug", "Repo:portico")) == "portico"


def test_project_of_reads_a_plain_list_of_label_names_too():
    assert bug_initiative.project_of({"labels": ["Bug", "repo:foundry"]}) == \
        "foundry"


@pytest.mark.parametrize("labels", [
    ("Bug",),
    ("Bug", "repo:not-a-project"),
    ("Bug", "repo:"),
    ("Bug", "repo:portico", "repo:foundry"),
    ("Bug", "portico"),
])
def test_project_of_is_none_for_no_routable_label_or_two(labels):
    assert bug_initiative.project_of(card(*labels)) is None


def test_an_unroutable_repo_label_beside_a_routable_one_does_not_count():
    assert bug_initiative.project_of(
        card("Bug", "repo:not-a-project", "repo:portico")) == "portico"


def test_initiative_of_a_bug_is_its_projects_standing_initiative():
    found = bug_initiative.initiative_of(card("Bug", "repo:portico"))
    assert found == epic_initiative.Initiative(
        id="bugs:portico", name="portico · Bugs and defects",
        status="standing", target_date=None)
    assert found.name == bug_initiative.name("portico")


@pytest.mark.parametrize("labels", [
    ("repo:portico",),
    ("bug-level:P0", "repo:portico"),
    ("Bug",),
    ("Bug", "repo:not-a-project"),
    ("Bug", "repo:portico", "repo:foundry"),
])
def test_initiative_of_is_none_for_a_non_bug_or_a_bug_with_no_one_project(labels):
    assert bug_initiative.initiative_of(card(*labels)) is None


def test_initiative_of_an_empty_card_is_none():
    assert bug_initiative.initiative_of({}) is None
    assert bug_initiative.initiative_of(None) is None


# --------------------------------------------------------------------------
# the mandates
# --------------------------------------------------------------------------
def test_mandates_hold_one_standing_mandate_per_project():
    found = bug_initiative.mandates()
    assert list(found) == [bug_initiative.name(p) for p in repo_keys()]
    for project in repo_keys():
        m = found[bug_initiative.name(project)]
        assert isinstance(m, mandate.Mandate)
        assert m.initiative == bug_initiative.name(project)
        assert m.standing is True
        assert m.ends == mandate.STANDING == "standing"
        assert m.repos == (project,)
        assert m.kept_acts == ()
        assert m.epics == 1
        assert m.cards_per_epic == 12
        assert m.comment_id == "config/bug-initiative.json"
        assert m.signed_at == "2026-11-14"


def test_every_mandate_is_one_a_signed_mandate_comment_could_carry():
    """`mandate.problem` reads a comment's object, with `status` and lists —
    never the `Mandate` it becomes."""
    for m in bug_initiative.mandates().values():
        obj = {"initiative": m.initiative, "status": "signed",
               "epics": m.epics, "cards_per_epic": m.cards_per_epic,
               "repos": list(m.repos), "ends": m.ends,
               "kept_acts": list(m.kept_acts)}
        assert mandate.problem(obj) is None


def test_mandate_of_reads_the_file(tmp_path, monkeypatch):
    data = config()
    data.update(epics=3, cards_per_epic=5,
                kept_acts=[operator_rules.KEPT_ACTS[1]], decided="2026-12-01")
    monkeypatch.setattr(bug_initiative, "CONFIG", write(tmp_path, data))
    m = bug_initiative.mandate_of("portico")
    assert (m.epics, m.cards_per_epic, m.kept_acts, m.signed_at) == \
        (3, 5, (operator_rules.KEPT_ACTS[1],), "2026-12-01")


def test_mandate_of_a_project_outside_the_repo_map_raises():
    with pytest.raises(ValueError):
        bug_initiative.mandate_of("not-a-project")


def test_the_initiative_and_the_mandate_carry_the_same_name():
    project = repo_keys()[0]
    initiative = bug_initiative.initiative_of(card("Bug", f"repo:{project}"))
    assert initiative.name == bug_initiative.mandate_of(project).initiative


# --------------------------------------------------------------------------
# the line and the CLI
# --------------------------------------------------------------------------
def test_the_tag():
    assert bug_initiative.TAG == "bug-initiative:"


def test_line_names_the_project_the_initiative_and_its_limits():
    assert bug_initiative.line("portico") == (
        "bug-initiative: portico — portico · Bugs and defects · standing · "
        "epics 1 · cards_per_epic 12 · kept_acts none")


def test_line_names_the_kept_acts_when_there_are_some(tmp_path, monkeypatch):
    data = config()
    data["kept_acts"] = list(operator_rules.KEPT_ACTS[:2])
    monkeypatch.setattr(bug_initiative, "CONFIG", write(tmp_path, data))
    assert bug_initiative.line("portico").endswith(
        f"kept_acts {operator_rules.KEPT_ACTS[0]}, {operator_rules.KEPT_ACTS[1]}")


def test_show_prints_one_line_per_project(capsys):
    assert bug_initiative.main(["show"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [bug_initiative.line(p) for p in repo_keys()]
    assert all(row.startswith("bug-initiative: ") for row in out)


def test_show_with_no_command_is_a_usage_error():
    with pytest.raises(SystemExit) as exc:
        bug_initiative.main([])
    assert exc.value.code == 2


# --------------------------------------------------------------------------
# it sends Linear nothing and writes nothing
# --------------------------------------------------------------------------
def test_nothing_here_sends_linear_anything(monkeypatch, capsys):
    def explode(*a, **k):
        raise AssertionError("Linear was asked")

    for name in ("gql", "gql_paged", "cmd_comment", "add_label",
                 "remove_label", "get_issue"):
        monkeypatch.setattr(linear_ops, name, explode, raising=False)
    bug_initiative.mandates()
    bug_initiative.initiative_of(card("Bug", "repo:portico"))
    assert bug_initiative.main(["show"]) == 0


def test_the_module_names_no_transport_and_no_writer():
    source = (ROOT / "scripts" / "bug_initiative.py").read_text()
    assert not re.search(r"\b(gql|gql_paged|cmd_comment|add_label|"
                         r"remove_label|write_text|urlopen)\b", source)
    assert "api.linear.app" not in source
