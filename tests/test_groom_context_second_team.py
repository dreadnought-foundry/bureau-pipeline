"""RED-first: the groom pack reads a second Linear team's closed cards (DRE-7162).

The groom pack's "Done and Canceled in the last 30 days" section is read by
`groom_context.read_closed_cards`. Until this card its query filtered on the
team `DRE` alone, so a card closed in another company's team was never in the
pack. Its filter is now `team: {key: {in: $teams}}`, the keys read off
`config/linear-teams.json` at call time and sent as the `teams` variable.

The stub answers only the rows whose team the `teams` variable names, so a
read that still asks for `DRE` alone never sees the `DSV` card.

Run: cd bureau-pipeline && python3 -m pytest tests/test_groom_context_second_team.py -v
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

import groom_context  # noqa: E402
import linear_teams  # noqa: E402

NOW = "2026-12-08T12:00:00Z"


def _norm(query: str) -> str:
    return " ".join((query or "").split())


def _closed(identifier, *, state="Done"):
    return {"identifier": identifier, "title": f"{identifier} did a thing",
            "description": "", "state": {"name": state},
            "completedAt": "2026-12-07T12:00:00Z", "canceledAt": None}


class TeamFilteredLops:
    """Just enough of `linear_ops` for `read_closed_cards`."""

    def __init__(self, rows):
        self.rows = list(rows)
        self.sent: list[tuple[str, dict]] = []

    def gql_paged(self, query, variables=None):
        v = dict(variables or {})
        self.sent.append((query, v))
        teams = v.get("teams")
        if teams is None:
            teams = ["DRE"] if 'team: {key: {eq: "DRE"}}' in _norm(query) else []
        return [r for r in self.rows if r["identifier"].split("-")[0] in teams]


@pytest.fixture
def deltasolv_on_its_own_team(tmp_path, monkeypatch):
    path = tmp_path / "linear-teams.json"
    path.write_text(json.dumps({"default": "DRE", "repos": {"deltasolv": "DSV"}}),
                    encoding="utf-8")
    monkeypatch.setattr(linear_teams, "PATH", str(path))
    return path


def test_the_closed_query_filters_on_the_teams_variable_not_a_written_team():
    q = _norm(groom_context.CLOSED_QUERY)
    assert "team: {key: {in: $teams}}" in q
    assert "$teams: [String!]!" in q
    assert '"DRE"' not in q


def test_read_closed_cards_sends_both_teams(deltasolv_on_its_own_team):
    lops = TeamFilteredLops([])
    groom_context.read_closed_cards(lops, now=NOW)
    assert len(lops.sent) == 1
    _, variables = lops.sent[0]
    assert variables["teams"] == ["DRE", "DSV"]
    assert variables["since"]


def test_a_closed_dsv_card_is_in_the_groom_pack(deltasolv_on_its_own_team):
    lops = TeamFilteredLops([_closed("DRE-7000"), _closed("DSV-12", state="Canceled")])
    rows = groom_context.read_closed_cards(lops, now=NOW)
    built = groom_context.pack(closed_cards=rows, now=NOW)
    ids = [row["identifier"] for row in built["closed_cards"]]
    assert "DSV-12" in ids and "DRE-7000" in ids
    assert "DSV-12" in groom_context.render(built)


def test_with_the_shipped_setting_the_read_asks_for_dre_alone():
    lops = TeamFilteredLops([_closed("DRE-7000"), _closed("DSV-12")])
    rows = groom_context.read_closed_cards(lops, now=NOW)
    assert [variables["teams"] for _, variables in lops.sent] == [["DRE"]]
    assert [row["identifier"] for row in rows] == ["DRE-7000"]
