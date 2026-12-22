"""RED-first: the epic cap counts a second Linear team's epics (DRE-7162).

Each company gets its own Linear team. The cap stays ONE fleet-wide number —
`config/epic-cap.json` — and this card adds no per-repo cap. The committed
file holds 999 since the CEO took the cap out of the way on 2026-12-19
(DRE-11631); these tests read the copy holding 15 that `tests/conftest.py`
puts in its place. What changes is which epics it sees: its three reads
(`IN_MOTION_QUERY`, `WAITING_QUERY`, `LABELED_QUERY`) ask Linear for every
team `config/linear-teams.json` names, passed as the `$teams` variable, so an
In Progress `DSV` epic is counted among the epics in motion exactly like a
`DRE` one.

`linear_ops.gql` is faked. The fake answers a query only with the rows whose
team is in the `teams` variable sent with it, so a read that still asks for
`DRE` alone never sees the `DSV` epic.

Run: cd bureau-pipeline && python3 -m pytest tests/test_epic_cap_second_team.py -v
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import epic_cap  # noqa: E402
import linear_ops  # noqa: E402
import linear_teams  # noqa: E402

#: Kept at import, before `tests/conftest.py` answers both with an empty
#: line for every test (DRE-5152); the tests of the reads put them back.
REAL_WAITING_LINE = epic_cap.waiting_line
REAL_LABELED_ELSEWHERE = epic_cap.labeled_elsewhere

IN_PROGRESS = "In Progress"
GREEN_LIGHT = "Green Light"


def _norm(query: str) -> str:
    return " ".join((query or "").split())


def _child(identifier, *, state="Backlog"):
    return {"identifier": identifier, "title": "a card to build",
            "state": {"name": state},
            "labels": {"nodes": [], "pageInfo": {"hasNextPage": False}},
            "children": {"nodes": []}}


def _epic(identifier, *, repo, state=IN_PROGRESS, labels=()):
    team = identifier.split("-")[0]
    return {
        "identifier": identifier,
        "title": f"[EPIC] {repo}: {identifier}",
        "priority": 3,
        "createdAt": "2026-12-01T00:00:00.000Z",
        "state": {"name": state},
        "labels": {"nodes": [{"name": f"repo:{repo}"}, *({"name": n} for n in labels)]},
        "children": {"nodes": [_child(f"{team}-{int(identifier.split('-')[1]) + 1}")],
                     "pageInfo": {"hasNextPage": False}},
        "history": {"nodes": [
            {"createdAt": "2026-12-01T01:00:00.000Z", "toState": {"name": "Planning"}},
            {"createdAt": "2026-12-01T02:00:00.000Z", "toState": {"name": GREEN_LIGHT}},
        ]},
    }


class TeamFilteredLinear:
    """Linear, as far as the cap's three paged reads go: each query is
    answered with the rows of the teams its `teams` variable names, and
    nothing else."""

    def __init__(self, *, in_progress=(), waiting=(), labeled=()):
        self.rows = {"in_motion": list(in_progress), "waiting": list(waiting),
                     "labeled": list(labeled)}
        self.sent: list[tuple[str, str, dict]] = []

    @staticmethod
    def kind(query: str) -> str:
        q = _norm(query)
        if 'state: {name: {eq: "In Progress"}}' in q:
            return "in_motion"
        if 'state: {name: {eq: "Green Light"}}' in q:
            return "waiting"
        if "epic-queued" in q:
            return "labeled"
        raise AssertionError(f"unexpected query: {q}")

    def gql(self, query, variables=None):
        v = dict(variables or {})
        kind = self.kind(query)
        self.sent.append((kind, query, v))
        teams = v.get("teams")
        if teams is None:
            # The read the card replaces: a filter written into the query.
            teams = ["DRE"] if 'team: {key: {eq: "DRE"}}' in _norm(query) else []
        rows = [r for r in self.rows[kind] if r["identifier"].split("-")[0] in teams]
        return {"issues": {"nodes": rows,
                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}

    def teams_sent(self, kind: str) -> list:
        return [v.get("teams") for k, _, v in self.sent if k == kind]


@pytest.fixture
def deltasolv_on_its_own_team(tmp_path, monkeypatch):
    path = tmp_path / "linear-teams.json"
    path.write_text(json.dumps({"default": "DRE", "repos": {"deltasolv": "DSV"}}),
                    encoding="utf-8")
    monkeypatch.setattr(linear_teams, "PATH", str(path))
    return path


@pytest.fixture
def linear(monkeypatch):
    monkeypatch.setattr(epic_cap, "waiting_line", REAL_WAITING_LINE)
    monkeypatch.setattr(epic_cap, "labeled_elsewhere", REAL_LABELED_ELSEWHERE)

    def install(**kw):
        fake = TeamFilteredLinear(**kw)
        monkeypatch.setattr(linear_ops, "gql", fake.gql)
        return fake
    return install


# --------------------------------------------------------------------------
# the queries
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["IN_MOTION_QUERY", "WAITING_QUERY", "LABELED_QUERY"])
def test_each_query_filters_on_the_teams_variable_not_a_written_team(name):
    q = _norm(getattr(epic_cap, name))
    assert "team: {key: {in: $teams}}" in q
    assert "$teams: [String!]!" in q
    assert '"DRE"' not in q


def test_all_three_reads_are_sent_with_both_teams(deltasolv_on_its_own_team, linear):
    fake = linear()
    epic_cap.fleet_state()
    epic_cap.waiting_line()
    epic_cap.labeled_elsewhere()
    for kind in ("in_motion", "waiting", "labeled"):
        assert fake.teams_sent(kind), kind
        assert all(t == ["DRE", "DSV"] for t in fake.teams_sent(kind)), kind


def test_with_the_shipped_setting_the_reads_ask_for_dre_alone(linear):
    fake = linear()
    epic_cap.fleet_state()
    epic_cap.labeled_elsewhere()
    for kind in ("in_motion", "waiting", "labeled"):
        assert fake.teams_sent(kind) and all(t == ["DRE"] for t in fake.teams_sent(kind)), kind


# --------------------------------------------------------------------------
# counted against the one cap
# --------------------------------------------------------------------------
def test_an_in_progress_dsv_epic_is_counted_in_motion_like_a_dre_epic(
        deltasolv_on_its_own_team, linear):
    linear(in_progress=[_epic("DRE-100", repo="bureau-pipeline"),
                        _epic("DSV-10", repo="deltasolv")])
    fleet = epic_cap.fleet_state()
    assert [e["identifier"] for e in fleet["in_motion"]] == ["DRE-100", "DSV-10"]
    assert fleet["cap"] == epic_cap.load()["cap"] == 15


def test_the_dsv_epic_takes_the_last_slot_of_the_one_cap(deltasolv_on_its_own_team, linear):
    """14 `DRE` epics and one `DSV` epic are 15 in motion: the cap is full,
    so the next approval waits."""
    cap = epic_cap.load()["cap"]
    epics = [_epic(f"DRE-{200 + 2 * n}", repo="bureau-pipeline") for n in range(cap - 1)]
    linear(in_progress=[*epics, _epic("DSV-10", repo="deltasolv")])
    fleet = epic_cap.fleet_state()
    assert len(fleet["in_motion"]) == cap
    asked = _epic("DRE-900", repo="bureau-pipeline", state=GREEN_LIGHT)
    assert epic_cap.decision(fleet, "DRE-900", asked) == "queue"


def test_a_dsv_epic_waiting_and_labeled_elsewhere_is_read(deltasolv_on_its_own_team, linear):
    waiting = _epic("DSV-20", repo="deltasolv", state=GREEN_LIGHT, labels=("epic-queued",))
    labeled = _epic("DSV-30", repo="deltasolv", state="Planning", labels=("epic-queued",))
    linear(waiting=[waiting], labeled=[labeled])
    assert [e["identifier"] for e in epic_cap.waiting_line()] == ["DSV-20"]
    assert [e["identifier"] for e in epic_cap.labeled_elsewhere()] == ["DSV-30"]


# --------------------------------------------------------------------------
# an unreadable teams setting is the cap's own config defect, not a crash
# --------------------------------------------------------------------------
@pytest.fixture
def teams_setting_missing(tmp_path, monkeypatch, linear):
    """`config/linear-teams.json` gone, the reads behind it live: the setting
    is the second config file the cap reads, after `config/epic-cap.json`."""
    fake = linear(in_progress=[_epic("DRE-100", repo="bureau-pipeline")])
    monkeypatch.setattr(linear_teams, "PATH", str(tmp_path / "absent-linear-teams.json"))
    return fake


def test_each_read_names_an_unreadable_teams_setting_as_an_epic_cap_error(
        teams_setting_missing):
    for read in (epic_cap.fleet_state, epic_cap.waiting_line, epic_cap.labeled_elsewhere):
        with pytest.raises(epic_cap.EpicCapError, match="linear-teams"):
            read()
    assert teams_setting_missing.sent == []


def test_decide_exits_2_on_an_unreadable_teams_setting(teams_setting_missing, capsys):
    """The exit `plan.yml` reads as "a config defect" — never the traceback
    and exit 1 it reads as "the decision never ran", which starts the epic
    with the cap unchecked."""
    assert epic_cap.main(["decide", "--epic", "DRE-1"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("epic-cap: ") and "linear-teams" in err
    assert "Traceback" not in err


def test_the_sweep_skips_both_epic_phases_on_an_unreadable_teams_setting(
        teams_setting_missing, monkeypatch, capsys):
    os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
    os.environ.setdefault("GH_TOKEN", "x")
    import reconcile
    monkeypatch.setattr(reconcile, "REPO_SLUG", epic_cap.START_OWNER_SLUG)
    reconcile.tend_epic_queue()
    reconcile.start_queued_epics()
    out = capsys.readouterr().out
    assert "epic-queue: the epic cap could not be read" in out
    assert "epic-start: the epic cap could not be read" in out
