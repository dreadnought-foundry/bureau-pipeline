"""Which Linear initiative an epic sits under, read by code (DRE-9947).

The automatic epic start (DRE-9942) asks, for every epic it weighs, which
initiative that epic is under. There is one source: the epic's Linear
project, and the one Linear initiative that project is in — the grouping the
console's Initiatives page shows and `plan_initiative_context.py` reads for
the planner. The `initiative:<x>` label is not read. An epic in no project, a
project in no initiative, or a project in more than one initiative reads as
`none`, with the reason named.

`epic_initiative.read` asks Linear for many epics at once, one request for
every fifty. The tests fake Linear's client at `linear_ops.gql` and answer the
query the way Linear does: the `number: {in: [...]}` filter, read off the
variables the module sent.

Run: python3 -m pytest tests/test_epic_initiative.py -v
"""

from __future__ import annotations

import ast
import re
import subprocess  # nosec B404 — runs this repo's own script
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "epic_initiative.py"
sys.path.insert(0, str(SCRIPTS))

import linear_ops  # noqa: E402
import epic_initiative as ei  # noqa: E402

FORGE = {"id": "init-forge", "name": "Demo · The Forge", "status": "Active",
         "targetDate": "2026-12-31"}
TASKS = {"id": "init-tasks", "name": "Demo · Tasks", "status": "Planned",
         "targetDate": None}


def _record(identifier: str, initiatives: list[dict] | None, *, project=True) -> dict:
    """An issue record the way the query selects it."""
    if not project:
        return {"identifier": identifier, "project": None}
    return {"identifier": identifier,
            "project": {"id": "proj-1", "name": "The Forge",
                        "initiatives": {"nodes": list(initiatives or [])}}}


# --------------------------------------------------------------------------- #
# initiative_of — one test per case the card names                            #
# --------------------------------------------------------------------------- #


def test_an_epic_in_a_project_under_one_initiative_reads_that_initiative():
    got = ei.initiative_of(_record("DRE-1", [FORGE]))
    assert got == ei.Initiative(id="init-forge", name="Demo · The Forge",
                                status="Active", target_date="2026-12-31")


def test_an_epic_in_no_project_reads_none_with_its_reason():
    got = ei.initiative_of(_record("DRE-2", None, project=False))
    assert isinstance(got, ei.NoInitiative)
    assert got.reason == "the epic is in no project"


def test_a_project_in_no_initiative_reads_none_with_its_reason():
    got = ei.initiative_of(_record("DRE-3", []))
    assert isinstance(got, ei.NoInitiative)
    assert got.reason == "its project is in no initiative"


def test_a_project_in_two_initiatives_reads_none_and_guesses_neither():
    got = ei.initiative_of(_record("DRE-4", [FORGE, TASKS]))
    assert isinstance(got, ei.NoInitiative)
    assert got.reason == ("its project is in 2 initiatives: "
                          "Demo · The Forge, Demo · Tasks")


def test_the_initiative_label_is_not_read():
    """A record carrying an `initiative:bureau` label and no project still
    reads none: the label is not a source."""
    record = _record("DRE-5", None, project=False)
    record["labels"] = {"nodes": [{"name": "initiative:bureau"}]}
    assert isinstance(ei.initiative_of(record), ei.NoInitiative)


def test_the_fragment_selects_the_project_and_its_initiatives():
    fields = " ".join(ei.PROJECT_FIELDS.split())
    assert fields.startswith("project {")
    for name in ("id", "name", "initiatives", "nodes", "status", "targetDate"):
        assert re.search(rf"\b{name}\b", fields), name


# --------------------------------------------------------------------------- #
# read — batched, one request per fifty epics                                 #
# --------------------------------------------------------------------------- #


class FakeLinear:
    """Answers the epic read the way Linear does: it returns the issues of the
    teams in `$teams` whose number is in the filter, at most `first` of them,
    and nothing it does not hold. `board` is keyed by number for the DRE team;
    `others` holds any other team's issues, keyed by identifier."""

    def __init__(self, board: dict[int, dict], others: dict[str, dict] | None = None):
        self.board = {f"DRE-{n}": record for n, record in board.items()}
        self.board.update(others or {})
        self.calls: list[tuple[str, dict]] = []

    def gql(self, query, variables=None, **_):
        self.calls.append((query, dict(variables or {})))
        numbers = variables["numbers"]
        teams = variables["teams"]
        first = int(re.search(r"issues\(\s*first:\s*(\d+)", query).group(1))
        nodes = [self.board[f"{t}-{n}"] for t in teams for n in numbers
                 if f"{t}-{n}" in self.board][:first]
        return {"issues": {"nodes": nodes}}


def _board(numbers) -> dict[int, dict]:
    return {n: _record(f"DRE-{n}", [FORGE] if n % 2 else []) for n in numbers}


def test_read_asks_for_120_epics_in_three_requests_of_at_most_50():
    asked = [f"DRE-{n}" for n in range(1000, 1120)]
    missing = "DRE-1007"
    fake = FakeLinear(_board(n for n in range(1000, 1120) if n != 1007))
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = ei.read(asked)

    assert len(fake.calls) == 3
    sizes = [len(v["numbers"]) for _, v in fake.calls]
    assert sizes == [50, 50, 20]
    sent = [n for _, v in fake.calls for n in v["numbers"]]
    assert sent == list(range(1000, 1120))

    assert list(got) == asked, "one answer for each identifier asked, in order"
    assert got[missing] == ei.NoInitiative("not found")
    assert got["DRE-1001"] == ei.Initiative("init-forge", "Demo · The Forge",
                                            "Active", "2026-12-31")
    assert got["DRE-1000"] == ei.NoInitiative("its project is in no initiative")


def test_the_query_is_the_filter_the_plan_ran():
    fake = FakeLinear(_board([7]))
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        ei.read(["DRE-7"])
    (query, variables), = fake.calls
    flat = " ".join(query.split())
    assert "issues(first: 50, includeArchived: true," in flat
    assert "filter: {team: {key: {in: $teams}}, number: {in: $numbers}}" in flat
    assert "$teams: [String!]!" in flat
    assert "identifier" in flat
    assert " ".join(ei.PROJECT_FIELDS.split()) in flat
    assert not flat.lstrip().startswith("mutation")
    assert variables == {"numbers": [7], "teams": ["DRE"]}


def test_the_team_is_read_off_the_setting_not_written_into_the_query():
    """DRE-7162: the team key comes from `linear_teams.team_keys()` and is
    sent as `$teams` at call time, never formatted into the query string."""
    assert not re.search(r'''(["'])DRE\1''', ei.QUERY)
    assert "$teams" in ei.QUERY


def test_each_team_the_setting_names_is_read_and_its_reason_names_them():
    """With a second team in the setting, its epics are read in a request of
    their own — one team per request, so fifty numbers never ask for more
    than fifty issues — and an identifier of neither team is never sent."""
    fake = FakeLinear(_board([9]), others={"ABC-9": _record("ABC-9", [TASKS])})
    with mock.patch.object(ei.linear_teams, "team_keys", return_value=["DRE", "ABC"]), \
            mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = ei.read(["ABC-9", "DRE-9", "XYZ-9"])
    assert [v for _, v in fake.calls] == [{"numbers": [9], "teams": ["DRE"]},
                                          {"numbers": [9], "teams": ["ABC"]}]
    assert list(got) == ["ABC-9", "DRE-9", "XYZ-9"]
    assert got["ABC-9"] == ei.Initiative("init-tasks", "Demo · Tasks", "Planned", None)
    assert isinstance(got["DRE-9"], ei.Initiative) and got["DRE-9"].id == "init-forge"
    assert got["XYZ-9"] == ei.NoInitiative("not a DRE or ABC identifier")


def test_read_of_nothing_sends_nothing():
    fake = FakeLinear({})
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        assert ei.read([]) == {}
    assert fake.calls == []


def test_an_identifier_asked_twice_is_asked_of_linear_once():
    fake = FakeLinear(_board([9]))
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = ei.read(["DRE-9", "DRE-9"])
    assert [v["numbers"] for _, v in fake.calls] == [[9]]
    assert list(got) == ["DRE-9"]


def test_an_identifier_outside_the_team_is_never_sent():
    fake = FakeLinear(_board([9]))
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        got = ei.read(["ABC-9", "DRE-9"])
    assert [v["numbers"] for _, v in fake.calls] == [[9]]
    assert isinstance(got["ABC-9"], ei.NoInitiative)
    assert isinstance(got["DRE-9"], ei.Initiative)


def test_only_read_sends_linear_anything():
    """The ledger lists `epic_initiative.read` and no other site: every
    `gql` / `gql_paged` call in the module sits in `read`'s own body."""
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    owners = []
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call)
                        and isinstance(node.func, (ast.Attribute, ast.Name))
                        and getattr(node.func, "attr", getattr(node.func, "id", None))
                        in ("gql", "gql_paged")):
                    owners.append(fn.name)
    assert owners and set(owners) == {"read"}


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #


def test_show_prints_one_line_per_epic(capsys):
    fake = FakeLinear(_board([11, 12]))
    with mock.patch.object(linear_ops, "gql", side_effect=fake.gql):
        assert ei.main(["show", "DRE-11", "DRE-12", "DRE-13"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "epic-initiative: DRE-11 Demo · The Forge",
        "epic-initiative: DRE-12 none — its project is in no initiative",
        "epic-initiative: DRE-13 none — not found",
    ]
    assert len(fake.calls) == 1


def test_show_runs_as_a_script_and_refuses_no_epic():
    done = subprocess.run([sys.executable, str(SCRIPT), "show"],  # nosec B603
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 2
    assert "DRE-" in done.stderr or "usage" in done.stderr.lower()


def test_the_module_commits_no_linear_user():
    """No Linear user id, name or email rides in on this module."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text)
    assert not re.search(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}", text)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))
