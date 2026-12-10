"""RED-first: a bug's type is one label from the CEO's approved list, and the
open bugs are counted per project by type (DRE-10070).

The list lives once, in `config/bug-types.json`; `scripts/bug_type.py` reads
it, writes the one `bug-type:<slug>` label, and counts open bugs per project,
each project named by its standing Bugs and defects initiative
(`bug_initiative.name`, DRE-10067). A type routes nothing.

Run: cd bureau-pipeline && python3 -m pytest tests/test_bug_type.py -v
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
import bug_type  # noqa: E402

CONFIG = ROOT / "config" / "bug-types.json"
KEYS = {"types", "decided", "decided_by", "why"}
PLAN_LIST = ["broken-build", "wrong-on-screen", "copy-drift",
             "wrong-pipeline-decision", "missing-setup", "other"]


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def card(*labels, identifier="DRE-1"):
    return {"identifier": identifier,
            "labels": {"nodes": [{"name": name} for name in labels]}}


def bug(*labels, identifier="DRE-1"):
    return card("Bug", *labels, identifier=identifier)


def write(tmp_path, data) -> Path:
    path = tmp_path / "bug-types.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class FakeLinear:
    """The three calls the writer makes, each one recorded in order."""

    def __init__(self, labels=()):
        self.labels = list(labels)
        self.requests: list[tuple] = []

    def get_issue(self, identifier, *, fresh=False):
        self.requests.append(("get_issue", identifier))
        return {"identifier": identifier,
                "labels": {"nodes": [{"name": n} for n in self.labels]}}

    def add_label(self, identifier, name):
        self.requests.append(("add_label", identifier, name))
        self.labels.append(name)

    def remove_label(self, identifier, name):
        self.requests.append(("remove_label", identifier, name))
        self.labels = [n for n in self.labels if n.lower() != name.lower()]

    def cmd_comment(self, identifier, body, *flags):
        self.requests.append(("cmd_comment", identifier, body))
        return None

    def writes(self, kind):
        return [r for r in self.requests if r[0] == kind]


# --------------------------------------------------------------------------
# the contract
# --------------------------------------------------------------------------
def test_the_contract_names():
    assert bug_type.LABEL_PREFIX == "bug-type:"
    assert bug_type.TAG == "bug-count:"
    assert bug_type.UNTYPED == "untyped"
    assert bug_type.UNROUTED == "unrouted"


# --------------------------------------------------------------------------
# the config file
# --------------------------------------------------------------------------
def test_the_config_holds_the_plans_list_the_ceo_approved():
    """No signed console answer from the CEO is on DRE-9958, so the plan's
    table stands, in its order, with `other` last."""
    data = config()
    assert set(data) == KEYS
    assert [t["slug"] for t in data["types"]] == PLAN_LIST
    assert [t["name"] for t in data["types"]] == [
        "Broken build", "Wrong on screen", "Copy drift",
        "Wrong pipeline decision", "Missing setup", "Other"]
    for row in data["types"]:
        assert set(row) == {"slug", "name", "covers"}
        assert row["covers"].strip()
    assert data["decided_by"] == "the CEO"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} PT", data["decided"])
    # DRE-9958 moved Green Light -> In Progress at 2026-12-10T03:10:09Z.
    assert data["decided"] == "2026-12-09 19:10 PT"
    assert "DRE-9958" in data["why"]


def test_types_are_the_slugs_read_from_the_file_in_its_order():
    assert bug_type.TYPES == tuple(PLAN_LIST)
    assert "other" in bug_type.TYPES


def test_definitions_are_copies_of_the_files_rows():
    rows = bug_type.definitions()
    assert rows == config()["types"]
    rows[0]["name"] = "changed"
    assert bug_type.definitions()[0]["name"] == "Broken build"


def _good() -> dict:
    return {"types": [{"slug": "broken-build", "name": "Broken build",
                       "covers": "main went red"},
                      {"slug": "other", "name": "Other",
                       "covers": "fits none of the above"}],
            "decided": "2026-12-09 19:10 PT", "decided_by": "the CEO",
            "why": "approved with the plan"}


def test_a_good_file_loads(tmp_path):
    assert bug_type.load(write(tmp_path, _good()))["types"][0]["slug"] == \
        "broken-build"


def test_a_file_without_other_raises(tmp_path):
    data = _good()
    data["types"] = data["types"][:1]
    with pytest.raises(ValueError, match="other"):
        bug_type.load(write(tmp_path, data))


def test_a_file_with_a_repeated_slug_raises(tmp_path):
    data = _good()
    data["types"].append(dict(data["types"][0]))
    with pytest.raises(ValueError, match="broken-build"):
        bug_type.load(write(tmp_path, data))


@pytest.mark.parametrize("key", sorted(KEYS))
def test_a_file_missing_a_key_raises(tmp_path, key):
    data = _good()
    del data[key]
    with pytest.raises(ValueError, match=key):
        bug_type.load(write(tmp_path, data))


@pytest.mark.parametrize("key", ["slug", "name", "covers"])
def test_a_type_missing_a_key_raises(tmp_path, key):
    data = _good()
    del data["types"][0][key]
    with pytest.raises(ValueError, match=key):
        bug_type.load(write(tmp_path, data))


@pytest.mark.parametrize("decided", ["2026-12-09", "2026-12-09 19:10",
                                     "2026-12-09 7:10 PT", ""])
def test_a_decided_not_in_pt_minutes_raises(tmp_path, decided):
    data = _good()
    data["decided"] = decided
    with pytest.raises(ValueError, match="decided"):
        bug_type.load(write(tmp_path, data))


@pytest.mark.parametrize("slug", ["Broken-Build", "broken build", "", 7])
def test_a_slug_that_is_not_a_slug_raises(tmp_path, slug):
    data = _good()
    data["types"][0]["slug"] = slug
    with pytest.raises(ValueError, match="slug"):
        bug_type.load(write(tmp_path, data))


# --------------------------------------------------------------------------
# type_of
# --------------------------------------------------------------------------
def test_type_of_reads_the_one_label():
    assert bug_type.type_of(bug("bug-type:copy-drift")) == "copy-drift"
    assert bug_type.type_of(bug("Bug-Type:Copy-Drift")) == "copy-drift"


def test_type_of_takes_labels_as_a_plain_list_too():
    assert bug_type.type_of({"labels": ["Bug", "bug-type:other"]}) == "other"


def test_type_of_is_none_for_none_two_or_one_outside_the_list():
    assert bug_type.type_of(bug()) is None
    assert bug_type.type_of(bug("bug-type:copy-drift",
                                "bug-type:broken-build")) is None
    assert bug_type.type_of(bug("bug-type:flaky")) is None
    assert bug_type.type_of(bug("bug-type:other", "bug-type:flaky")) is None
    assert bug_type.type_of(None) is None
    assert bug_type.type_of({}) is None


# --------------------------------------------------------------------------
# set_type
# --------------------------------------------------------------------------
def test_set_type_adds_the_label_and_takes_every_other_off():
    lops = FakeLinear(["Bug", "bug-type:other", "bug-type:flaky",
                       "repo:atlas"])
    bug_type.set_type("DRE-7", "broken-build", lops=lops)
    assert lops.writes("add_label") == [
        ("add_label", "DRE-7", "bug-type:broken-build")]
    assert sorted(r[2] for r in lops.writes("remove_label")) == [
        "bug-type:flaky", "bug-type:other"]
    assert [n for n in lops.labels if n.startswith("bug-type:")] == [
        "bug-type:broken-build"]
    assert "Bug" in lops.labels and "repo:atlas" in lops.labels


def test_set_type_posts_no_comment():
    lops = FakeLinear(["Bug"])
    bug_type.set_type("DRE-7", "other", lops=lops)
    assert lops.writes("cmd_comment") == []


def test_set_type_on_a_card_already_carrying_it_writes_no_label():
    lops = FakeLinear(["Bug", "bug-type:copy-drift"])
    bug_type.set_type("DRE-7", "copy-drift", lops=lops)
    assert lops.writes("add_label") == []
    assert lops.writes("remove_label") == []


def test_set_type_on_a_card_carrying_it_and_another_takes_the_other_off():
    lops = FakeLinear(["bug-type:copy-drift", "bug-type:other"])
    bug_type.set_type("DRE-7", "copy-drift", lops=lops)
    assert lops.writes("add_label") == []
    assert lops.writes("remove_label") == [
        ("remove_label", "DRE-7", "bug-type:other")]
    assert bug_type.type_of({"labels": lops.labels}) == "copy-drift"


@pytest.mark.parametrize("slug", ["flaky", "Broken-Build", "", None,
                                  "untyped"])
def test_set_type_refuses_a_slug_outside_the_list_before_any_request(slug):
    lops = FakeLinear(["Bug"])
    with pytest.raises(ValueError):
        bug_type.set_type("DRE-7", slug, lops=lops)
    assert lops.requests == []


def test_set_type_writes_through_linear_ops_by_default(monkeypatch):
    import linear_ops
    fake = FakeLinear(["Bug"])
    monkeypatch.setattr(linear_ops, "get_issue", fake.get_issue)
    monkeypatch.setattr(linear_ops, "add_label", fake.add_label)
    monkeypatch.setattr(linear_ops, "remove_label", fake.remove_label)
    bug_type.set_type("DRE-7", "missing-setup")
    assert fake.writes("add_label") == [
        ("add_label", "DRE-7", "bug-type:missing-setup")]


# --------------------------------------------------------------------------
# count
# --------------------------------------------------------------------------
def fixture_board() -> list[dict]:
    return [
        bug("repo:atlas", "bug-type:broken-build", identifier="DRE-1"),
        bug("repo:atlas", "bug-type:broken-build", identifier="DRE-2"),
        bug("repo:atlas", "bug-type:copy-drift", identifier="DRE-3"),
        bug("repo:atlas", identifier="DRE-4"),                    # no type
        bug("repo:atlas", "bug-type:other", "bug-type:copy-drift",
            identifier="DRE-5"),                                   # two
        bug("repo:portico", "bug-type:flaky", identifier="DRE-6"),  # outside
        bug("repo:portico", "bug-type:other", identifier="DRE-7"),
        bug("bug-type:wrong-on-screen", identifier="DRE-8"),       # no repo
        bug("repo:nowhere", identifier="DRE-9"),                   # unroutable
        card("repo:atlas", "bug-type:broken-build", identifier="DRE-10"),
    ]


def test_count_counts_bugs_per_project_by_type():
    assert bug_type.count(fixture_board()) == {
        "atlas": {"broken-build": 2, "copy-drift": 1, "untyped": 2},
        "portico": {"untyped": 1, "other": 1},
        "unrouted": {"wrong-on-screen": 1, "untyped": 1},
    }


def test_count_leaves_a_card_that_is_not_a_bug_out():
    assert bug_type.count([card("repo:atlas", "bug-type:other")]) == {}


def test_count_keys_each_project_by_the_initiatives_reader(monkeypatch):
    seen = []

    def project_of(c):
        seen.append(c["identifier"])
        return "foundry"

    monkeypatch.setattr(bug_initiative, "project_of", project_of)
    assert bug_type.count([bug("repo:atlas", identifier="DRE-1")]) == {
        "foundry": {"untyped": 1}}
    assert seen == ["DRE-1"]


def test_count_is_pure_and_takes_nothing_but_the_cards():
    cards = fixture_board()
    before = json.dumps(cards)
    bug_type.count(cards)
    assert json.dumps(cards) == before


# --------------------------------------------------------------------------
# lines
# --------------------------------------------------------------------------
def test_lines_prints_the_exact_shapes():
    assert bug_type.lines(bug_type.count(fixture_board())) == [
        "bug-count: atlas · Bugs and defects — broken-build 2 · "
        "copy-drift 1 · untyped 2",
        "bug-count: portico · Bugs and defects — other 1 · untyped 1",
        "bug-count: unrouted — wrong-on-screen 1 · untyped 1",
        "bug-count: 9 open bug(s) across 3 project(s)",
    ]


def test_each_project_line_names_its_initiative():
    for line in bug_type.lines({"portico": {"other": 1}})[:-1]:
        assert line.startswith(f"bug-count: {bug_initiative.name('portico')} — ")
        assert "portico · Bugs and defects" in line


def test_lines_put_the_types_in_the_files_order_and_leave_zeros_out():
    counts = {"atlas": {"untyped": 1, "other": 3, "missing-setup": 0,
                        "broken-build": 1}}
    assert bug_type.lines(counts) == [
        "bug-count: atlas · Bugs and defects — broken-build 1 · other 3 · "
        "untyped 1",
        "bug-count: 5 open bug(s) across 1 project(s)",
    ]


def test_lines_order_projects_as_the_repo_map_does_with_unrouted_last():
    counts = {"unrouted": {"other": 1}, "portico": {"other": 1},
              "atlas": {"other": 1}}
    got = bug_type.lines(counts)
    assert [ln.split(" — ")[0] for ln in got[:-1]] == [
        "bug-count: atlas · Bugs and defects",
        "bug-count: portico · Bugs and defects",
        "bug-count: unrouted"]


def test_lines_leave_out_a_project_with_no_open_bug():
    assert bug_type.lines({"atlas": {"other": 0}}) == [
        "bug-count: 0 open bug(s) across 0 project(s)"]


def test_lines_with_no_bugs_is_the_total_alone():
    assert bug_type.lines({}) == ["bug-count: 0 open bug(s) across 0 project(s)"]


def test_every_line_opens_with_the_tag():
    for line in bug_type.lines(bug_type.count(fixture_board())):
        assert line.startswith(bug_type.TAG + " ")


# --------------------------------------------------------------------------
# the CLI
# --------------------------------------------------------------------------
def test_the_cli_reads_the_open_board_through_the_door_and_prints_lines(
        monkeypatch, capsys):
    import door_reads
    asked = {}

    def board(lanes, *, scope, max_age, comments=50, relations=False,
              lops=None):
        asked.update(lanes=list(lanes), scope=scope, comments=comments)
        return fixture_board()

    monkeypatch.setattr(door_reads, "board", board)
    assert bug_type.main(["count"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == bug_type.lines(bug_type.count(fixture_board()))
    assert asked["scope"] == "fleet"
    assert "Intake" in asked["lanes"] and "In Progress" in asked["lanes"]
    assert "Done" not in asked["lanes"] and "Canceled" not in asked["lanes"]


def test_the_cli_exits_3_when_the_board_cannot_be_read(monkeypatch, capsys):
    import door_reads

    def board(*a, **kw):
        raise RuntimeError("Linear is down")

    monkeypatch.setattr(door_reads, "board", board)
    assert bug_type.main(["count"]) == 3
    captured = capsys.readouterr()
    assert "bug-count:" not in captured.out
    assert "could not be read" in captured.err


def test_the_cli_refuses_no_command():
    with pytest.raises(SystemExit) as raised:
        bug_type.main([])
    assert raised.value.code == 2
