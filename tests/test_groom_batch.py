"""DRE-10833: in a pre-launch project the groomer keeps a batch as one piece.

Two readiness rules (`config/groom-readiness.json`, `scripts/groom_readiness.py`)
and one paragraph of `briefs/groomer.md`:

* `rides-in-batch` — an Intake card another open card in the same `prelaunch`
  repo names on its `Batch closes:` line (read through `batch_cards.parse`,
  DRE-10829) is closed by that card's pull request, so it is never planned on
  its own. The batch card is read in every open lane: Intake, the in-flight
  lanes, and `groom_readiness.BATCH_LANES`.
* `polish-list` — a card wearing the `polish-list` label in a `prelaunch` repo
  (`polish_list.frozen`, DRE-10831) waits.

The stage is read once per repo per morning through `scripts/release_stage.py
read --repo`, with that repo's owner's own token as `GH_TOKEN`. Every read here
is stubbed: `subprocess.run` inside `groom_readiness` stands in for the stage
reader, and a fake `lops` stands in for Linear's lane reads.

Run: cd bureau-pipeline && python3 -m pytest tests/test_groom_batch.py -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import groom_readiness  # noqa: E402
import groomer  # noqa: E402
import lane_contract  # noqa: E402

from test_groomer_population import CYCLES, card  # noqa: E402

NOW = "2026-09-20T12:00:00.000Z"
BRIEF = ROOT / "briefs" / "groomer.md"
REPO = "bureau-pipeline"
REPO_FULL = "dreadnought-foundry/bureau-pipeline"
LINE = "**Batch closes:** DRE-2, DRE-3, DRE-4"
ABSORBED = ("DRE-2", "DRE-3", "DRE-4")
#: `groom_readiness.BATCH_LANES` today, in the contract's order.
BATCH_LANES = ("Green Light", "Queued", "Hand-work", "Triage", "Backlog")
#: The in-flight lanes, which the morning read before this card.
IN_FLIGHT = ("Planning", "In Progress", "In Review")
#: The keys a `facts(...)["lanes"]` row carried before this card.
LANE_ROW_KEYS = {"identifier", "repo", "files", "title", "epic", "blocked_by"}


# --------------------------------------------------------------------------
# stubs
# --------------------------------------------------------------------------
class Stage:
    """`subprocess.run` as `groom_readiness` calls it for the stage reader:
    records the repo and the environment of every call and answers with the
    stage `stages` names for that repo (`live` when it names none). A stage
    of `None` fails the read."""

    def __init__(self, stages: dict | None = None):
        self.stages = dict(stages or {})
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, cmd, *args, **kwargs):
        repo = cmd[cmd.index("--repo") + 1]
        self.calls.append((repo, dict(kwargs.get("env") or {})))
        stage = self.stages.get(repo, "live")
        if stage is None:
            return subprocess.CompletedProcess(cmd, 1, "", "gh: Bad credentials")
        return subprocess.CompletedProcess(
            cmd, 0, f"stage={stage}\nreason=stubbed {stage}\n", "")

    def repos(self) -> list[str]:
        return [repo for repo, _ in self.calls]


@pytest.fixture
def stage(monkeypatch):
    """The stage reader, stubbed; every owner's token set to a stub value."""
    stub = Stage({REPO_FULL: "prelaunch"})
    monkeypatch.setattr(groom_readiness.subprocess, "run", stub)
    monkeypatch.setenv("GH_TOKEN", "token-dreadnought")
    monkeypatch.setenv("GH_TOKEN_DELTASOLV", "token-deltasolv")
    monkeypatch.setenv("GH_TOKEN_EVERYBITE", "token-everybite")
    return stub


class Board:
    """`lops` for `groomer._readiness`: each lane read through
    `read_population` answers with the cards `lanes` gives it, and every read
    is counted."""

    def __init__(self, lanes: dict | None = None):
        self.lanes = dict(lanes or {})
        self.reads: list[str] = []

    def gql_paged(self, query, variables=None, **_):
        lane = (variables or {}).get("lane")
        self.reads.append(lane)
        return [dict(c) for c in self.lanes.get(lane) or []]


def _card(identifier: str, *, repo: str = REPO, description: str = "",
          state: str = "Intake", labels=()) -> dict:
    c = card(identifier, repo=repo, description=description)
    c["state"] = {"name": state}
    c["labels"]["nodes"] += [{"name": name} for name in labels]
    return c


def _batch(state: str = "Intake", *, repo: str = REPO, line: str = LINE,
           description: str = "") -> dict:
    return _card("DRE-1", repo=repo, state=state,
                 description=f"The batch.\n\n{line}\n\n{description}")


def _absorbed(*, repo: str = REPO) -> list[dict]:
    return [_card(i, repo=repo, description=f"{i} is one ruling.")
            for i in ABSORBED]


def _morning(lane: str | None, *, batch: dict | None = None, extra=(),
             repo: str = REPO):
    """The population, the board and the facts of one morning: DRE-2, DRE-3
    and DRE-4 in Intake, and the batch card DRE-1 in `lane` (Intake, or only
    in that lane's stubbed read; `None` leaves it out)."""
    batch = batch if batch is not None else _batch(lane or "Intake", repo=repo)
    population = _absorbed(repo=repo) + list(extra)
    lanes: dict = {}
    if lane == "Intake":
        population = [batch] + population
    elif lane is not None:
        lanes[lane] = [batch]
    board = Board(lanes)
    facts = groomer._readiness(board, population, None, population=population)
    return population, board, facts


def _propose(cards, facts, capacity=20):
    return groomer.propose(cards, cycles=CYCLES, capacity=capacity, now=NOW,
                           judgement=None, readiness=facts)


def _not_ready(proposal, rule: str | None = None) -> dict:
    return {r["identifier"]: r for r in proposal["outcomes"]["not-ready"]
            if rule is None or r["rule"] == rule}


def _planning(proposal) -> list[str]:
    return [r["identifier"] for r in proposal["outcomes"]["now"]]


def _every_list(proposal) -> list[str]:
    return [r["identifier"] for rows in proposal["outcomes"].values()
            for r in rows]


def _assert_held_by_dre1(proposal):
    held = _not_ready(proposal, "rides-in-batch")
    assert sorted(held) == sorted(ABSORBED), proposal["outcomes"]["not-ready"]
    for identifier in ABSORBED:
        row = held[identifier]
        assert row["names"] == ["DRE-1"]
        assert "DRE-1" in row["reason"]
        assert row["reason"] == ("closed by DRE-1's pull request, which names "
                                 "it on its Batch closes: line")
        assert row["condition"] == "DRE-1 is closed or drops it from its line"
        assert identifier not in _planning(proposal)


# --------------------------------------------------------------------------
# rule 1 — a batch stays one piece
# --------------------------------------------------------------------------
def test_an_intake_batch_card_is_one_row_and_holds_what_it_absorbs(stage):
    population, _, facts = _morning("Intake")
    proposal = _propose(population, facts)
    assert _planning(proposal).count("DRE-1") == 1
    assert "DRE-1" not in _not_ready(proposal)
    _assert_held_by_dre1(proposal)


def test_without_the_rule_the_absorbed_cards_are_planned(stage):
    """The rule is what holds them: with its record gone from the data file,
    all four are on the Planning list."""
    population, _, facts = _morning("Intake")
    rules = [r for r in groom_readiness.load() if r["id"] != "rides-in-batch"]
    original = groom_readiness.load
    try:
        groom_readiness.load = lambda path=None: [dict(r) for r in rules]
        proposal = _propose(population, facts)
    finally:
        groom_readiness.load = original
    assert sorted(_planning(proposal)) == ["DRE-1", *ABSORBED]


def test_a_queued_batch_card_holds_its_cards_and_is_on_no_list(stage):
    population, board, facts = _morning("Queued")
    proposal = _propose(population, facts)
    _assert_held_by_dre1(proposal)
    assert "DRE-1" not in _every_list(proposal)
    assert "DRE-1" not in [r["identifier"] for r in proposal["sequence"]]


def test_an_in_progress_batch_card_holds_its_cards(stage):
    population, _, facts = _morning("In Progress")
    _assert_held_by_dre1(_propose(population, facts))


@pytest.mark.parametrize("lane", [*IN_FLIGHT, *BATCH_LANES])
def test_a_batch_card_in_any_open_lane_holds_its_cards(stage, lane):
    population, _, facts = _morning(lane)
    proposal = _propose(population, facts)
    _assert_held_by_dre1(proposal)
    assert "DRE-1" not in _every_list(proposal)


def test_batch_lanes_is_every_other_open_lane():
    assert groom_readiness.IN_FLIGHT_LANES == IN_FLIGHT
    assert groom_readiness.BATCH_LANES == BATCH_LANES
    for lane in groom_readiness.BATCH_LANES:
        assert lane not in groom_readiness.IN_FLIGHT_LANES
        assert lane not in groomer.CLOSED_STATES
        assert lane != "Intake"
    every = set(lane_contract.lane_names()) | set(lane_contract.QUEUE_LANES)
    assert set(groom_readiness.BATCH_LANES) == (
        every - set(groomer.CLOSED_STATES) - {"Intake"}
        - set(groom_readiness.IN_FLIGHT_LANES))


def test_the_facts_carry_the_batch_line_and_replay_from_json(stage):
    shared = "Edits `scripts/shared.py`."
    batch = _batch("Queued", description=shared)
    other = _card("DRE-5", description=shared)
    population, _, facts = _morning("Queued", batch=batch, extra=[other])
    assert facts["batches"] == [{"identifier": "DRE-1", "repo": REPO,
                                 "lane": "Queued",
                                 "closes": ["DRE-2", "DRE-3", "DRE-4"]}]
    first = _propose(population, facts)
    replayed = _propose(population, json.loads(json.dumps(facts)))
    assert first["outcomes"]["not-ready"] == replayed["outcomes"]["not-ready"]
    _assert_held_by_dre1(replayed)
    # The lanes rule 2 compares are the ones it compared before this card.
    assert set(facts["lanes"]) == set(groom_readiness.IN_FLIGHT_LANES)
    for rows in facts["lanes"].values():
        for row in rows:
            assert set(row) == LANE_ROW_KEYS
    assert not _not_ready(first, "file-named-by-in-flight-card")
    assert "DRE-5" in _planning(first)


def test_a_record_with_no_batches_key_holds_no_card(stage):
    population, _, facts = _morning("Queued")
    facts = {k: v for k, v in facts.items() if k != "batches"}
    assert not _not_ready(_propose(population, facts), "rides-in-batch")


def test_a_card_read_in_two_lanes_has_one_entry(stage):
    batch = _batch("Queued")
    board = Board({"Queued": [batch], "Backlog": [batch]})
    population = _absorbed()
    facts = groomer._readiness(board, population, None, population=population)
    assert [e["identifier"] for e in facts["batches"]] == ["DRE-1"]


def test_a_closed_batch_card_has_no_entry(stage):
    for state in groomer.CLOSED_STATES:
        batch = _batch(state)
        board = Board({"Queued": [batch]})
        population = _absorbed()
        facts = groomer._readiness(board, population, None,
                                   population=population)
        assert facts["batches"] == [], state
        assert not _not_ready(_propose(population, facts), "rides-in-batch")


def test_each_batch_lane_is_read_once_through_read_population(stage, monkeypatch):
    seen = []
    real = groomer.read_population

    def counting(lops, lane="Intake"):
        seen.append(lane)
        return real(lops, lane)

    monkeypatch.setattr(groomer, "read_population", counting)
    many = [_card(f"DRE-{n}", description="one ruling") for n in range(10, 40)]
    _, board, _ = _morning("Queued", extra=many)
    for lane in BATCH_LANES:
        assert seen.count(lane) == 1, lane
        assert board.reads.count(lane) == 1, lane
    for lane in groom_readiness.IN_FLIGHT_LANES:
        assert board.reads.count(lane) == 1, lane


def test_an_excluded_intake_batch_card_still_holds_what_it_absorbs(stage):
    """`_readiness` is handed the whole Intake population, so a batch card
    left off the offer still holds its cards."""
    batch = _batch("Intake")
    population = [batch] + _absorbed()
    on_offer = _absorbed()
    facts = groomer._readiness(Board(), on_offer, None, population=population)
    _assert_held_by_dre1(_propose(on_offer, facts))


def test_the_one_caller_passes_the_whole_population():
    """`_build`'s one call of `_readiness` hands it `cards`, the Intake
    population after the sandbox scope, as the `population` keyword."""
    import ast

    tree = ast.parse(Path(groomer.__file__).read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "_readiness"]
    assert len(calls) == 1
    keywords = {k.arg: k.value for k in calls[0].keywords}
    assert isinstance(keywords.get("population"), ast.Name)
    assert keywords["population"].id == "cards"
    assert [a.id for a in calls[0].args if isinstance(a, ast.Name)] == [
        "linear_ops", "on_offer", "judgement"]


# --------------------------------------------------------------------------
# live repos, refused lines, other repos
# --------------------------------------------------------------------------
def _outcomes(proposal) -> dict:
    return {key: [(r["identifier"], r.get("rule")) for r in rows]
            for key, rows in proposal["outcomes"].items()}


@pytest.mark.parametrize("lane", ["Intake", "Queued", "In Progress"])
def test_a_live_repo_reads_every_card_as_today(stage, lane):
    stage.stages[REPO_FULL] = "live"
    population, _, facts = _morning(lane)
    with_line = _propose(population, facts)
    plain = _batch(lane, line="")
    bare, _, bare_facts = _morning(lane, batch=plain)
    without = _propose(bare, bare_facts)
    assert not _not_ready(with_line, "rides-in-batch")
    assert _outcomes(with_line) == _outcomes(without)


@pytest.mark.parametrize("line", [
    "**Batch closes:** DRE-2, DRE-3\nBatch closes: DRE-4",
    "**Batch closes:** DRE-2, DRE-3, DRE-4 and the rest",
])
def test_a_refused_line_holds_no_card_and_has_no_entry(stage, line):
    population, _, facts = _morning("Queued", batch=_batch("Queued", line=line))
    assert facts["batches"] == []
    assert not _not_ready(_propose(population, facts), "rides-in-batch")


def test_a_batch_card_labeled_for_another_repo_holds_nothing(stage):
    stage.stages["dreadnought-foundry/portico"] = "prelaunch"
    population, _, facts = _morning("Queued",
                                    batch=_batch("Queued", repo="portico"))
    assert not _not_ready(_propose(population, facts), "rides-in-batch")


# --------------------------------------------------------------------------
# rule 2 — a polish card waits
# --------------------------------------------------------------------------
def _polish(labels=("polish-list",)) -> dict:
    return _card("DRE-9", description="A follow-up.", labels=labels)


def test_a_polish_card_in_a_prelaunch_repo_is_not_ready(stage):
    c = _polish()
    facts = groomer._readiness(Board(), [c], None, population=[c])
    row = _not_ready(_propose([c], facts), "polish-list")["DRE-9"]
    assert row["reason"] == f"on {REPO}'s polish list while it is pre-launch"
    assert row["condition"] == ("the project is marked live, or a person "
                                "removes the polish-list label")
    assert "DRE-9" not in _planning(_propose([c], facts))


def test_a_polish_card_in_a_live_repo_or_unlabeled_is_read_as_today(stage):
    labeled = _polish()
    bare = _polish(labels=())
    facts = groomer._readiness(Board(), [bare], None, population=[bare])
    assert _not_ready(_propose([bare], facts)) == {}
    assert _planning(_propose([bare], facts)) == ["DRE-9"]
    stage.stages[REPO_FULL] = "live"
    facts = groomer._readiness(Board(), [labeled], None, population=[labeled])
    assert _not_ready(_propose([labeled], facts)) == {}
    assert _planning(_propose([labeled], facts)) == ["DRE-9"]


# --------------------------------------------------------------------------
# the stage: once per repo, the owner's own token, failing toward today
# --------------------------------------------------------------------------
def test_the_stage_is_read_once_per_repo(stage):
    many = [_card(f"DRE-{n}", description="one ruling") for n in range(10, 60)]
    others = [_card(f"DRE-{n}", repo="portico") for n in range(60, 80)]
    population, _, facts = _morning("Queued", extra=many + others)
    assert sorted(stage.repos()) == ["dreadnought-foundry/bureau-pipeline",
                                     "dreadnought-foundry/portico"]
    assert facts["stages"][REPO] == "prelaunch"
    assert facts["stages"]["portico"] == "live"


def test_a_failed_stage_read_trips_neither_rule(stage):
    stage.stages[REPO_FULL] = None
    polish = _polish()
    population, _, facts = _morning("Queued", extra=[polish])
    assert facts["stages"][REPO] == "live"
    proposal = _propose(population, facts)
    assert not _not_ready(proposal, "rides-in-batch")
    assert not _not_ready(proposal, "polish-list")


def test_a_stage_read_that_raises_reads_live(stage, monkeypatch):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("release_stage.py", 1)

    monkeypatch.setattr(groom_readiness.subprocess, "run", boom)
    population, _, facts = _morning("Queued")
    assert facts["stages"][REPO] == "live"
    assert not _not_ready(_propose(population, facts), "rides-in-batch")


def test_each_owners_stage_is_read_with_its_own_token(stage):
    stage.stages["DeltaSolv/deltasolv"] = "prelaunch"
    ours = _polish()
    theirs = _card("DRE-20", repo="deltasolv", labels=("polish-list",))
    facts = groomer._readiness(Board(), [ours, theirs], None,
                               population=[ours, theirs])
    envs = dict(stage.calls)
    assert envs["DeltaSolv/deltasolv"]["GH_TOKEN"] == "token-deltasolv"
    assert envs["DeltaSolv/deltasolv"]["GH_TOKEN"] != "token-dreadnought"
    assert envs[REPO_FULL]["GH_TOKEN"] == "token-dreadnought"
    assert facts["stages"] == {"bureau-pipeline": "prelaunch",
                               "deltasolv": "prelaunch"}
    held = _not_ready(_propose([ours, theirs], facts), "polish-list")
    assert sorted(held) == ["DRE-20", "DRE-9"]


def test_an_owner_with_no_token_is_not_read_and_reads_live(stage, monkeypatch):
    monkeypatch.delenv("GH_TOKEN_DELTASOLV")
    stage.stages["DeltaSolv/deltasolv"] = "prelaunch"
    theirs = _card("DRE-20", repo="deltasolv", labels=("polish-list",))
    batch = _batch("Queued", repo="deltasolv")
    population = [theirs] + _absorbed(repo="deltasolv")
    facts = groomer._readiness(Board({"Queued": [batch]}), population, None,
                               population=population)
    assert "DeltaSolv/deltasolv" not in stage.repos()
    assert facts["stages"]["deltasolv"] == "live"
    assert "GH_TOKEN_DELTASOLV" in facts["stage_reasons"]["deltasolv"]
    proposal = _propose(population, facts)
    assert not _not_ready(proposal, "rides-in-batch")
    assert not _not_ready(proposal, "polish-list")


def test_a_live_morning_reads_no_batch_lane(stage):
    """No repo pre-launch, nothing a batch line could hold: the morning's
    reads are the in-flight lanes, exactly as before this card."""
    stage.stages[REPO_FULL] = "live"
    _, board, _ = _morning("Queued")
    assert board.reads == list(groom_readiness.IN_FLIGHT_LANES)


# --------------------------------------------------------------------------
# the data file and the brief
# --------------------------------------------------------------------------
def test_the_data_file_carries_both_rules():
    rules = {r["id"]: r for r in groom_readiness.load()}
    for rule in ("rides-in-batch", "polish-list"):
        assert rules[rule]["applied_by"] == "groom_readiness"
        assert rules[rule]["reason"].strip() and rules[rule]["condition"].strip()
        assert rule in groom_readiness.EVALUATORS
    assert groom_readiness.check() == []


def _rules_section() -> str:
    text = BRIEF.read_text(encoding="utf-8")
    heading = "## What the rules do to your answer"
    assert heading in text
    after = text.split(heading, 1)[1]
    return after.split("\n## ", 1)[0]


def test_the_brief_keeps_a_prelaunch_batch_as_one_piece():
    paragraphs = [" ".join(p.split()) for p in _rules_section().split("\n\n")]
    found = [p for p in paragraphs if "pre-launch" in p]
    assert found, "no pre-launch paragraph under the rules section"
    paragraph = found[0]
    for word in ("pre-launch", "batch", "split", "`not-now`", "`unranked`"):
        assert word in paragraph, word
