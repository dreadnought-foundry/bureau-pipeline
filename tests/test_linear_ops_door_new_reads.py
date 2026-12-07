"""`linear_ops`' four children commands and its lane-history read move onto
the door's children and lane-history reads (DRE-9555).

Five read sites the first card of DRE-9299 marked `Moves onto the read door
under DRE-9555`:

* `cmd_children`, `cmd_child_descriptions`, `cmd_children_json` and
  `cmd_children_detail` — what the planner, the plan check and the critics
  read an epic's children through — read `door_reads.children`, at repo
  scope, archived children left out; only `children-detail` asks for the
  children's relations, because it is the one that prints a blocker;
* `lane_history` reads `door_reads.lane_history` and hands its caller the
  same `{"createdAt", "toState"}` moves, newest first.

Each falls back to Linear only through `door_reads`' copies, named once. A
`linear-hold` on the lane-history read is raised to the caller, which skips
its own phase as it skips any unread history, and Linear is not asked. The
four commands have no phase to skip: they answer a workflow step, and a hold
reads the copy under one `read-door:` line, as `card_via_door` does.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1;
Linear is `FamilyLinear` (`tests/test_door_reads_new_reads.py`), which answers
the copies' queries from the same cards, or a transport that fails the test
when anything reaches it.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env, lane_move  # noqa: E402
from test_door_reads import NoLinear, clean, fallback_lines, waits  # noqa: E402,F401
from test_door_reads_new_reads import FamilyLinear, entry  # noqa: E402

THIS_CARD = "DRE-9555"

#: The five rows DRE-9299's first card marked as moving under this card.
MOVED = (
    "linear_ops.cmd_children", "linear_ops.cmd_children_json",
    "linear_ops.cmd_children_detail", "linear_ops.cmd_child_descriptions",
    "linear_ops.lane_history",
)

PARENT = "DRE-20"
MINE = "repo:portico"


def family() -> dict:
    """An epic and three children, each with a parent, labels and a lane, one
    blocked by another. Linear returns them newest identifier first; the door
    and the copy oldest `createdAt` first: DRE-22, DRE-23, DRE-21."""
    return {c["identifier"]: c for c in (
        card(PARENT, "In Progress", labels=(MINE,), title="[EPIC] The epic", children=True,
             description="The epic."),
        card("DRE-21", "Queued", labels=(MINE, "ui"), parent=PARENT,
             created="2026-09-03T00:00:00.000Z", title="Build the board",
             description="Build the board.\n**Design:** screens/board.png\n"),
        card("DRE-22", "Done", labels=(MINE,), parent=PARENT,
             created="2026-09-01T00:00:00.000Z", title="Wire the relay",
             description="Wire the relay.", comments=("a note on the relay",),
             blockers=(("DRE-23", "In Progress"),)),
        card("DRE-23", "In Progress", labels=(MINE, "hand-built"), parent=PARENT,
             created="2026-09-02T00:00:00.000Z", title="Read the door",
             description=""),
    )}


#: An archived child: the door's store keeps it in the `Archived` lane.
ARCHIVED_CHILD = card("DRE-24", "Archived", labels=(MINE,), parent=PARENT,
                      created="2026-08-30T00:00:00.000Z", title="Retired work",
                      description="Archived body.")

#: DRE-21's lane moves, newest first, as the door serves them.
MOVES = [lane_move("2026-10-02T12:00:00.000Z", "Planning", "Green Light"),
         lane_move("2026-10-01T12:00:00.000Z", "Green Light", "Planning"),
         lane_move("2026-09-30T12:00:00.000Z", "Planning", None)]
#: What `lane_history` hands its caller off them: `createdAt` and `toState`.
WANT_MOVES = [{"createdAt": m["createdAt"], "toState": m["toState"]} for m in MOVES]

#: What each command prints for the three children, byte for byte.
WANT_JSON = json.dumps([
    {"identifier": "DRE-22", "body": "Wire the relay.", "labels": [MINE],
     "parent": PARENT, "state": "Done"},
    {"identifier": "DRE-23", "body": "", "labels": [MINE, "hand-built"],
     "parent": PARENT, "state": "In Progress"},
    {"identifier": "DRE-21", "body": "Build the board.\n**Design:** screens/board.png\n",
     "labels": [MINE, "ui"], "parent": PARENT, "state": "Queued"},
]) + "\n"
WANT_DETAIL = json.dumps([
    {"identifier": "DRE-22", "title": "Wire the relay", "body": "Wire the relay.",
     "labels": [MINE], "blocked_by": ["DRE-23"], "created_at": "2026-09-01T00:00:00.000Z"},
    {"identifier": "DRE-23", "title": "Read the door", "body": "",
     "labels": [MINE, "hand-built"], "blocked_by": [],
     "created_at": "2026-09-02T00:00:00.000Z"},
    {"identifier": "DRE-21", "title": "Build the board",
     "body": "Build the board.\n**Design:** screens/board.png\n",
     "labels": [MINE, "ui"], "blocked_by": [], "created_at": "2026-09-03T00:00:00.000Z"},
]) + "\n"
WANT_COUNT = "3\n"
WANT_DESCRIPTIONS = "Wire the relay.\nBuild the board.\n**Design:** screens/board.png\n"

#: Each command, what it prints, and whether its door read asks for relations.
COMMANDS = {
    "children": (linear_ops.cmd_children, WANT_COUNT, "0"),
    "child-descriptions": (linear_ops.cmd_child_descriptions, WANT_DESCRIPTIONS, "0"),
    "children-json": (linear_ops.cmd_children_json, WANT_JSON, "0"),
    "children-detail": (linear_ops.cmd_children_detail, WANT_DETAIL, "1"),
}


# ── the fakes ───────────────────────────────────────────────────────────────


@pytest.fixture
def no_linear(clean, monkeypatch):
    fake = NoLinear()
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", fake.gql_paged)
    return fake


@pytest.fixture
def linear(clean, monkeypatch):
    """Linear, answering the copies from the same three children."""
    fake = FamilyLinear(family())
    fake.archived = {}
    fake.history["DRE-21"] = [entry("2026-10-02T12:30:00.000Z"),  # a label, not a move
                              *(entry(m["createdAt"], m["toState"]["name"],
                                      (m["fromState"] or {}).get("name")) for m in MOVES)]
    monkeypatch.setattr(linear_ops, "gql", fake.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", NoLinear().gql_paged)
    return fake


@contextlib.contextmanager
def door_at(monkeypatch, mode="on", *, world=None):
    with FakeIssuer() as issuer, FakeDoor(world if world is not None else family()) as door:
        door.lane_history = {"DRE-21": list(MOVES)}
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode).items():
            monkeypatch.setenv(key, value)
        yield door


def _unknown(door: FakeDoor, endpoint: str, reason: str) -> None:
    door.routes[endpoint] = door.unknown(reason)


def _printed(capsys, command) -> str:
    capsys.readouterr()
    command(PARENT)
    return capsys.readouterr().out


# ── 1. the ledger and the scan ─────────────────────────────────────────────


def _rows() -> dict:
    data = json.loads((ROOT / clr.LEDGER).read_text(encoding="utf-8"))
    return {row["caller"]: row for row in data["reads"]}


def test_none_of_the_five_sends_linear_a_read_and_their_rows_are_gone():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller in MOVED:
        assert caller not in sites, caller
        assert caller not in rows, caller
    assert not [c for c, row in rows.items()
                if f"Moves onto the read door under {THIS_CARD}" in row["reason"]]
    # The read this card leaves by name is still on the ledger.
    assert "linear_ops.cmd_epics_in_flight" in sites
    assert "linear_ops.cmd_epics_in_flight" in rows


def test_the_stays_on_linear_sentences_are_gone_from_the_five():
    for caller in MOVED:
        doc = " ".join((getattr(linear_ops, caller.split(".")[-1]).__doc__ or "").split())
        assert "It stays on Linear" not in doc, caller
        assert "It reads Linear until DRE-9555" not in doc, caller


# ── 2. mode on, the door answering: no Linear request ──────────────────────


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_each_command_prints_off_the_door_with_no_linear_request(
        name, monkeypatch, no_linear, capsys):
    command, want, relations = COMMANDS[name]
    with door_at(monkeypatch) as door:
        got = _printed(capsys, command)
        asked = door.asked("/children")
    assert got == want
    assert no_linear.sent == []
    assert [(r["path"].split("/")[-2], r["query"]["scope"], r["query"]["relations"])
            for r in asked] == [(PARENT, "repo", relations)]


def test_children_json_asks_the_door_for_no_relations(monkeypatch, no_linear, capsys):
    with door_at(monkeypatch) as door:
        _printed(capsys, linear_ops.cmd_children_json)
        (asked,) = door.asked("/children")
    assert asked["query"]["relations"] == "0"


def test_lane_history_is_read_off_the_door_with_no_linear_request(
        monkeypatch, no_linear, capsys):
    with door_at(monkeypatch) as door:
        got = linear_ops.lane_history("DRE-21")
        again = linear_ops.lane_history("DRE-21", first=2)
        asked = door.asked("/lane-history")
    assert got == WANT_MOVES
    assert again == WANT_MOVES[:2]
    assert no_linear.sent == []
    assert [(r["query"]["ids"], r["query"]["first"], r["query"]["scope"]) for r in asked] == [
        ("DRE-21", "50", "repo"), ("DRE-21", "2", "repo")]
    assert fallback_lines(capsys.readouterr().err) == []


# ── 3. mode on, the door UNKNOWN: the copy, named once ─────────────────────


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_an_unknown_children_read_prints_off_the_copy_named_once(
        name, monkeypatch, linear, capsys):
    command, want, _relations = COMMANDS[name]
    with door_at(monkeypatch) as door:
        _unknown(door, "children", "children-unproved")
        capsys.readouterr()
        command(PARENT)
        out, err = capsys.readouterr()
    assert out == want
    assert len(linear.children_reads()) == 1
    (line,) = fallback_lines(err)
    assert "read=children" in line and "reason=children-unproved" in line


def test_an_unknown_lane_history_reads_the_copy_named_once(monkeypatch, linear, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", "history-unproved")
        got = linear_ops.lane_history("DRE-21")
    assert got == WANT_MOVES
    assert len(linear.history_reads()) == 1
    (line,) = fallback_lines(capsys.readouterr().err)
    assert "read=lane-history" in line and "reason=history-unproved" in line


# ── 4. linear-hold ─────────────────────────────────────────────────────────


def test_a_held_lane_history_is_raised_to_the_caller_and_linear_is_not_asked(
        monkeypatch, no_linear, capsys):
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            linear_ops.lane_history("DRE-21")
    assert held.value.skip
    assert no_linear.sent == []
    assert fallback_lines(capsys.readouterr().err) == []


def test_a_held_lane_history_skips_the_epic_wait_with_no_linear_request(
        monkeypatch, no_linear):
    """`planning_route`'s epic wait reads its card first, then the history:
    the history's hold ends the wait unread, as any unread history does."""
    import planning_route

    monkeypatch.setattr(planning_route, "_door_wait",
                        lambda _lops, ident: {"identifier": ident,
                                              "inverseRelations": {"nodes": []},
                                              "children": {"nodes": [{"id": "kid"}]}})
    with door_at(monkeypatch) as door:
        _unknown(door, "lane-history", bureau_read.LINEAR_HOLD)
        wait = planning_route._read_epic_wait(linear_ops, "DRE-21")
    assert not wait.wait
    assert "lane history could not be read" in wait.reason
    assert no_linear.sent == []


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_a_held_children_read_has_no_phase_to_skip_and_reads_the_copy(
        name, monkeypatch, linear, capsys):
    command, want, _relations = COMMANDS[name]
    with door_at(monkeypatch) as door:
        _unknown(door, "children", bureau_read.LINEAR_HOLD)
        capsys.readouterr()
        command(PARENT)
        out, err = capsys.readouterr()
    assert out == want
    assert len(linear.children_reads()) == 1
    (said,) = [ln for ln in err.splitlines() if ln.startswith("read-door:")
               and bureau_read.LINEAR_HOLD in ln]
    assert PARENT in said and "no phase to skip" in said


# ── 5. mode off: the copies, and no line ───────────────────────────────────


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_mode_off_prints_each_command_off_the_copy_with_no_line(
        name, monkeypatch, linear, capsys):
    command, want, _relations = COMMANDS[name]
    monkeypatch.setenv("BUREAU_READ", "off")
    capsys.readouterr()
    command(PARENT)
    out, err = capsys.readouterr()
    assert out == want
    assert len(linear.children_reads()) == 1
    assert fallback_lines(err) == []


def test_mode_off_reads_lane_history_off_the_copy_with_no_line(monkeypatch, linear, capsys):
    monkeypatch.setenv("BUREAU_READ", "off")
    assert linear_ops.lane_history("DRE-21") == WANT_MOVES
    assert len(linear.history_reads()) == 1
    assert fallback_lines(capsys.readouterr().err) == []


# ── 6. the same bytes both ways, and no archived child ─────────────────────


@pytest.mark.parametrize("name", ["children-detail", "children-json"])
def test_the_door_and_linear_print_the_same_bytes(name, monkeypatch, linear, capsys):
    command, want, _relations = COMMANDS[name]
    with door_at(monkeypatch):
        from_door = _printed(capsys, command)
    assert linear.children_reads() == []
    monkeypatch.setenv("BUREAU_READ", "off")
    from_linear = _printed(capsys, command)
    assert len(linear.children_reads()) == 1
    assert from_door == from_linear == want


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_an_archived_child_is_printed_by_none_of_the_commands(
        name, monkeypatch, no_linear, capsys):
    command, want, _relations = COMMANDS[name]
    world = {**family(), ARCHIVED_CHILD["identifier"]: ARCHIVED_CHILD}
    with door_at(monkeypatch, world=world) as door:
        got = _printed(capsys, command)
        served = door.world
    assert ARCHIVED_CHILD["identifier"] in served  # the door holds it
    assert got == want
    assert "DRE-24" not in got and "Archived body" not in got


# ── 7. --fresh: a read that checks this job's own creates reads Linear ─────
#
# The door's `children` read takes an age bound and no floor, and its `as_of`
# trails real time: a FRESH answer can predate a create sent seconds before
# it. The plan job's gates read the children the planner just created, so they
# pass `--fresh` and read Linear — the mechanical findings among them, because
# their structural lines force a send-back — and so does `epic_split.activate`,
# which reads them from Python rather than from a step's text. The critics'
# prompts, the turn ceilings and the sweeps stay on the door (DRE-9555's
# review, round 1 finding 1 and round 2 findings 1 and 2).


def _before_the_creates() -> dict:
    """The door's copy as it stood before the planner created DRE-21."""
    world = family()
    del world["DRE-21"]
    return world


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_fresh_reads_linear_past_a_door_answer_from_before_the_creates(
        name, monkeypatch, linear, capsys):
    command, want, _relations = COMMANDS[name]
    with door_at(monkeypatch, world=_before_the_creates()) as door:
        behind = _printed(capsys, command)
        capsys.readouterr()
        command("--fresh", PARENT)
        out, err = capsys.readouterr()
        asked = door.asked("/children")
    assert behind != want, "the door's answer predates the create"
    assert out == want
    assert len(asked) == 1, "only the plain read asked the door"
    assert len(linear.children_reads()) == 1
    assert fallback_lines(err) == []


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_fresh_after_the_identifier_reads_linear_too(name, monkeypatch, linear, capsys):
    command, want, _relations = COMMANDS[name]
    with door_at(monkeypatch, world=_before_the_creates()) as door:
        capsys.readouterr()
        command(PARENT, "--fresh")
        out = capsys.readouterr().out
        assert door.asked("/children") == []
    assert out == want


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_an_unknown_flag_is_refused_before_anything_is_read(name, monkeypatch, no_linear):
    command, _want, _relations = COMMANDS[name]
    with door_at(monkeypatch) as door:
        with pytest.raises(linear_ops.LinearError, match="--stale"):
            command("--stale", PARENT)
        with pytest.raises(linear_ops.LinearError, match="one card"):
            command("--fresh")
        assert door.asked("/children") == []
    assert no_linear.sent == []


PLAN = ROOT / ".github" / "workflows" / "plan.yml"
CHILDREN_CALL = re.compile(
    r"linear_ops\.py\s+(child-descriptions|children-json|children-detail|children)"
    r"(\s+--fresh)?(?=[\s\"'\\)])")

#: The plan job's steps that read an epic's children after the planner wrote
#: them in this job — its gates, its activation, and the planner's own reads
#: before it creates (vendor-boundaries Q5: nothing is created twice).
AFTER_THE_CREATES = frozenset({
    "Plan epic", "Plan epic — on the next rung",
    "Validate created children", "Proof card — the epic's last child",
    "Plan artifact — UI epic?",
    "Re-check the revised plan", "Routing verdicts — the epic's children",
    "Epic → Green Light — both critics passed",
    "Re-plan after the second critic sent it back",
    "Re-plan after the second critic sent it back — on the next rung",
    "Re-check the revised plan — review mode", "Activate the approved epic",
    "Roll-up route — split into child epics",
    "Roll-up route — split into child epics — on the next rung",
    "Roll-up route — check the split",
    "Mechanical findings — posted before the critic reads them",
    "Mechanical findings — the revised plan",
    "Mechanical findings — the revised plan (review)",
})


def _plan_steps() -> list[tuple[str, list[tuple[str, str]]]]:
    import yaml

    doc = yaml.safe_load(PLAN.read_text(encoding="utf-8"))
    steps = []
    for step in doc["jobs"]["plan"]["steps"]:
        text = "\n".join([step.get("run") or "",
                          *(str(v) for v in (step.get("with") or {}).values())])
        steps.append((step.get("name") or "", CHILDREN_CALL.findall(text)))
    return steps


def test_every_children_read_after_the_creates_is_fresh():
    steps = _plan_steps()
    for name in AFTER_THE_CREATES:
        calls = [call for step, found in steps if step == name for call in found]
        assert calls, f"{name!r} reads no children"
        assert all(fresh for _cmd, fresh in calls), (name, calls)


#: Where an agent is told what to run: the briefs and standards its assembled
#: context carries. `briefs/planner.md` is in the planner's own context, and
#: its self-checks run after it created the children — a reader no `plan.yml`
#: step text shows.
INSTRUCTED = ("briefs", "standards")
#: A children read written as a command an agent runs: a line opening
#: `python3 …linear_ops.py <children command>`, not prose naming the command.
CHILDREN_COMMAND = re.compile(r"^[ \t]*python3[ \t]+\S*" + CHILDREN_CALL.pattern, re.MULTILINE)


def _instructed_children_reads() -> list[tuple[str, str]]:
    found = []
    for folder in INSTRUCTED:
        for path in sorted((ROOT / folder).rglob("*.md")):
            text = path.read_text(encoding="utf-8")
            for match in CHILDREN_COMMAND.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                found.append((f"{path.relative_to(ROOT)}:{line}", match.group(2) or ""))
    return found


def test_every_children_read_a_brief_or_standard_instructs_is_fresh():
    """The planner's self-checks (`briefs/planner.md`) read the children it
    just created, and `standards/plan-critic.md` documents the `--fresh`
    mechanical-findings step: none of them may read a door copy that trails
    the creates."""
    reads = _instructed_children_reads()
    assert {site.split(":")[0] for site, _ in reads} >= {
        "briefs/planner.md", "standards/plan-critic.md"}, reads
    assert [site for site, fresh in reads if not fresh] == []


def test_the_critics_ceilings_and_route_stay_on_the_door():
    fresh = {name for name, calls in _plan_steps() if any(f for _c, f in calls)}
    assert fresh == AFTER_THE_CREATES
    on_door = {name for name, calls in _plan_steps() if calls and not any(f for _c, f in calls)}
    assert {"Route — plan or activate", "Turn ceiling — first critic's re-plan",
            "First critic — round 1 (before the CEO reads it)"} <= on_door


def test_the_split_activation_reads_linear_past_a_door_answer_from_before_the_creates(
        monkeypatch, linear):
    """`epic_split.activate` reads the children it sends to be planned through
    `epic_split.read_children` — a Python call no `plan.yml` step text shows.
    It reads Linear, so a child the door's copy has not caught up with is still
    among them, and it reads what the `--fresh` split check before it read."""
    import epic_split

    with door_at(monkeypatch, world=_before_the_creates()) as door:
        records = epic_split.read_children(linear_ops, PARENT)
        assert door.asked("/children") == []
    assert json.dumps(records) + "\n" == WANT_DETAIL
    assert len(linear.children_reads()) == 1


def test_the_doc_no_longer_keeps_the_children_and_history_on_linear():
    doc = " ".join((ROOT / "docs" / "stage2-read-door-linear-ops.md")
                   .read_text(encoding="utf-8").split())
    stale = "an epic's children, issue history" in doc
    assert not stale, "the doc still says the children and the history stay on Linear"
    named = "--fresh" in doc
    assert named, "the doc does not name --fresh"


def test_the_doc_names_the_mechanical_findings_and_the_activation_as_fresh():
    """The doc's `--fresh` paragraph names every post-create reader that reads
    Linear — the mechanical findings and `epic_split.activate` included — and
    no longer says a minute-behind list costs a finding at worst: a structural
    line from the mechanical findings is a send-back (DRE-9555's review, round
    2, finding 2)."""
    doc = " ".join((ROOT / "docs" / "stage2-read-door-linear-ops.md")
                   .read_text(encoding="utf-8").split())
    assert "mechanical findings" in doc
    assert "epic_split.read_children" in doc
    assert "costs a finding at worst, never a park" not in doc
