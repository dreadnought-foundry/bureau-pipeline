"""The proof sweep's, the switch catalog's and Hygiene's five door-answerable
reads read through the door (DRE-9309).

Five read sites read something the read door already answers whole:

* `proof_dispatch.states` — already asks the door first (`DoorReads.states`);
  its Linear query, `LinearReads.states`, is now `door_reads.linear_cards`;
* `proof_gap.epic_of`, `proof_record_stuck._one`, `switch_reason.read_states`
  and `hygiene.newest_summary_digest` — never asked the door; each now reads
  through `door_reads.cards`.

`proof_overdue.py`, `proof_shadow.py` and `rereview_watch.py` keep their reads:
their rows stand as DRE-9306 sorted them. `proof_shadow.py`'s one change is a
comment that named `switch_reason._STATES_QUERY`, which this card removes.

The door and the issuer are `tests/bureau_read_fakes.py`, on 127.0.0.1. The
copy is a recorder answering from the same cards, and Linear's own transport
records every request, so a read that reaches it is seen.
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/portico")
os.environ.setdefault("REPO_SLUG", "portico")

import bureau_read  # noqa: E402
import check_linear_reads as clr  # noqa: E402
import door_reads  # noqa: E402
import hygiene  # noqa: E402
import linear_ops  # noqa: E402
import proof_dispatch  # noqa: E402
import proof_gap  # noqa: E402
import proof_overdue  # noqa: E402
import proof_record_stuck  # noqa: E402
import switch_reason  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, card, door_env  # noqa: E402

MINE = "repo:portico"
NOW = datetime(2026, 10, 2, 21, 0, tzinfo=timezone.utc)

#: The five rows DRE-9306 marked as moving under this card.
MOVED = ("proof_dispatch.states", "proof_gap.epic_of", "proof_record_stuck._one",
         "switch_reason.read_states", "hygiene.newest_summary_digest")
#: The rows this card once held and does not move, as DRE-9306 sorted them.
STANDING = {
    "proof_shadow.__call__": "kept",
    "proof_shadow.read_cards": "kept",
    "rereview_watch._lane": "kept",
    "proof_overdue.proofs": "move",
    "proof_overdue._linear_lane_proofs": "move",
}

DIGEST = "abcdef012345"
WORLD = (
    # A PROOF card in its epic, and the epic.
    card("DRE-8", "In Progress", labels=(MINE,), title="Proof: the thing works",
         parent="DRE-9", parent_lane="In Progress", comments=("promoted", "ran")),
    card("DRE-9", "In Progress", labels=(MINE,), children=True),
    # Two cards a switch's reason, or a proof's hold, names.
    card("DRE-10", "Done", labels=(MINE,)),
    card("DRE-11", "In Review", labels=(MINE,)),
    # A stacked card, its epic DRE-40.
    card("DRE-20", "In Progress", labels=(MINE,), parent="DRE-40"),
    # Hygiene's standing card: its newest summary carries DIGEST.
    card("DRE-30", "In Progress", labels=(MINE,), comments=(
        f"{hygiene.SUMMARY_MARK} 000000000000 · 12:00 PT",
        f"{hygiene.SUMMARY_MARK} {DIGEST} · 13:00 PT",
        "an ordinary comment")),
)


class Transport:
    """Linear's own transport: every request recorded and answered from the
    world as `issues(filter: {number: {in: …}})` answers, so a read that
    reaches it is seen."""

    def __init__(self, *cards):
        self.world = {c["identifier"]: c for c in cards}
        self.reads: list[tuple[str, dict]] = []

    def gql(self, query, variables=None, **_kw):
        self.reads.append((" ".join(query.split()), dict(variables or {})))
        numbers = set((variables or {}).get("numbers") or ())
        nodes = [copy.deepcopy(c) for i, c in self.world.items()
                 if int(i.split("-")[1]) in numbers]
        for node in nodes:
            node.pop("inverseRelations", None)
        return {"issues": {"nodes": nodes,
                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}


class Copies:
    """`door_reads.linear_cards`, answered from the same cards and recorded."""

    def __init__(self, *cards):
        self.world = {c["identifier"]: c for c in cards}
        self.calls: list[tuple] = []

    def linear_cards(self, ids, *, comments=50, relations=False, lops=None):
        self.calls.append(("cards", tuple(ids)))
        out = []
        for i in ids:
            if i in self.world:
                node = copy.deepcopy(self.world[i])
                node.pop("inverseRelations", None)
                out.append(node)
        return out


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "GITHUB_HEAD_REF", "BUREAU_READ_CARD_MAX_AGE",
                 "BUREAU_READ_CARD_SEEN_AFTER", "BUREAU_READ_LINES_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 2.0)
    bureau_read.reset_for_tests()
    linear_ops.open_pass()
    yield
    linear_ops.reset_pass_cache()
    bureau_read.reset_for_tests()


@pytest.fixture
def linear(monkeypatch):
    stub = Transport(*WORLD)
    monkeypatch.setattr(linear_ops, "gql", stub.gql)
    return stub


@pytest.fixture
def copies(monkeypatch):
    fake = Copies(*WORLD)
    monkeypatch.setattr(door_reads, "linear_cards", fake.linear_cards)
    return fake


@contextlib.contextmanager
def door_at(monkeypatch, *cards, mode="on"):
    world = {c["identifier"]: c for c in cards}
    with FakeIssuer() as issuer, FakeDoor(world) as door:
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode).items():
            monkeypatch.setenv(key, value)
        yield door


def _fallbacks(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("read-fallback:")]


def _unknown(door: FakeDoor, reason: str = "lane-not-held") -> None:
    door.routes["/cards"] = door.unknown(reason)


# ── each read, one runner per reader ───────────────────────────────────────
#
# Each runner calls the reader as its caller does and returns what that
# caller is given; `WANT` is what Linear's own read gave it.


def _states(gql):
    return proof_dispatch.DoorReads().states(["DRE-10", "DRE-11"])


def _epic(gql):
    return proof_gap.epic_of("DRE-8")


class _Shapes:
    """`proof_record_stuck.shapes`, recording the card `_one` read."""

    def __init__(self):
        self.cards: list[dict] = []

    def __call__(self, card, pr):
        self.cards.append(card)
        return []


PR = {"number": 7, "headRefName": "agent/DRE-8-proof-record",
      "createdAt": (NOW - timedelta(hours=2)).isoformat()}


def _stuck_with(monkeypatch):
    seen = _Shapes()
    monkeypatch.setattr(proof_record_stuck, "shapes", seen)

    def run(gql):
        assert proof_record_stuck._one(dict(PR), NOW) is None
        got = seen.cards[-1] if seen.cards else None
        return None if got is None else {
            "identifier": got["identifier"], "state": got["state"],
            "labels": got["labels"],
            "comments": [n["body"] for n in got["comments"]["nodes"]]}
    return run


def _switch(gql):
    return switch_reason.read_states(("DRE-10", "DRE-11"), gql=gql)


def _digest(gql):
    return hygiene.newest_summary_digest("DRE-30")


WANT = {
    "states": {"DRE-10": "Done", "DRE-11": "In Review"},
    "epic": "DRE-9",
    "stuck": {"identifier": "DRE-8", "state": {"name": "In Progress"},
              "labels": {"nodes": [{"name": MINE}]}, "comments": ["ran", "promoted"]},
    "switch": {"DRE-10": "Done", "DRE-11": "In Review"},
    "digest": DIGEST,
}
#: The cards each reader asks for, in one request.
ASKED = {"states": ("DRE-10", "DRE-11"), "epic": ("DRE-8",), "stuck": ("DRE-8",),
         "switch": ("DRE-10", "DRE-11"), "digest": ("DRE-30",)}
#: The max-age each reader sends the door: the dispatcher's own, the board's,
#: or Hygiene's job's `BUREAU_READ_CARD_MAX_AGE`.
MAX_AGE = {"states": proof_dispatch.DISPATCH_MAX_AGE, "epic": bureau_read.BOARD_MAX_AGE,
           "stuck": bureau_read.BOARD_MAX_AGE, "switch": bureau_read.BOARD_MAX_AGE,
           "digest": 300}
READERS = ("states", "epic", "stuck", "switch", "digest")


@pytest.fixture
def runner(monkeypatch):
    """`runner(name)` — the reader's runner, Hygiene's job's max-age set."""
    monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", "300")

    def get(name):
        return {"states": _states, "epic": _epic, "stuck": _stuck_with(monkeypatch),
                "switch": _switch, "digest": _digest}[name]
    return get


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


def test_the_rows_this_card_does_not_move_stand_as_dre_9306_sorted_them():
    sites = clr.scan(ROOT)
    rows = _rows()
    for caller, klass in STANDING.items():
        assert caller in sites, caller
        assert rows[caller]["class"] == klass, caller
        if klass == "kept":
            assert rows[caller]["card"] == "DRE-9306", caller
            assert rows[caller]["reason"].startswith("Kept on Linear by name: "), caller
        else:
            assert rows[caller]["reason"].startswith("Waits for the console to serve "), caller


def test_the_dispatchers_card_states_query_is_gone():
    assert not hasattr(proof_dispatch, "CARD_STATES_QUERY")
    assert not hasattr(switch_reason, "_STATES_QUERY")
    assert not hasattr(proof_record_stuck, "CARD_QUERY")


# ── 2. mode on, the door answering: no Linear request ──────────────────────


@pytest.mark.parametrize("name", READERS)
def test_each_read_is_read_off_the_door_with_no_linear_request(monkeypatch, linear, copies,
                                                               runner, name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        assert runner(name)(linear_ops.gql) == WANT[name]
    assert linear.reads == [] and copies.calls == []
    [asked] = door.asked("/cards")
    assert tuple(asked["query"]["ids"].split(",")) == ASKED[name]
    assert asked["headers"]["x-bureau-max-age"] == str(MAX_AGE[name])
    assert _fallbacks(capsys.readouterr().err) == []


# ── 3. mode on, the door UNKNOWN: one copy read, one fallback line ─────────


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reads_the_cards_copy_once(monkeypatch, linear, copies, runner,
                                                   name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert runner(name)(linear_ops.gql) == WANT[name]
    assert copies.calls == [("cards", ASKED[name])]
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=cards" in line and "reason=lane-not-held" in line


@pytest.mark.parametrize("name", READERS)
def test_an_unknown_read_reaches_linear_once_through_the_real_copy(monkeypatch, linear,
                                                                   runner, name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert runner(name)(linear_ops.gql) == WANT[name]
    [(query, variables)] = linear.reads
    assert "number: {in: $numbers}" in query and 'team: {key: {eq: "DRE"}}' in query
    assert sorted(variables["numbers"]) == sorted(int(i.split("-")[1]) for i in ASKED[name])
    assert len(_fallbacks(capsys.readouterr().err)) == 1


def test_the_overdue_steps_states_fall_back_to_the_dispatchers_copy(monkeypatch, linear,
                                                                    copies, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        got = proof_overdue.DoorReads().states(["DRE-10", "DRE-11"])
    assert got == WANT["states"]
    assert copies.calls == [("cards", ("DRE-10", "DRE-11"))]
    assert linear.reads == []
    assert len(_fallbacks(capsys.readouterr().err)) == 1


def test_a_card_neither_the_door_nor_linear_returns_is_what_linear_gave(monkeypatch, linear,
                                                                       copies, capsys):
    with door_at(monkeypatch, *WORLD):
        assert proof_gap.epic_of("DRE-99") is None
        assert proof_dispatch.DoorReads().states(["DRE-10", "DRE-99"]) == {"DRE-10": "Done"}
        assert switch_reason.read_states(("DRE-10", "DRE-99"), gql=linear_ops.gql) == {
            "DRE-10": "Done"}
        assert hygiene.newest_summary_digest("DRE-99") is None
    assert linear.reads == []
    assert copies.calls == [("cards", ("DRE-99",)), ("cards", ("DRE-10", "DRE-99")),
                            ("cards", ("DRE-10", "DRE-99")), ("cards", ("DRE-99",))]


def test_an_epic_read_linear_refuses_is_none_with_its_proof_gap_line(monkeypatch, capsys):
    def refuse(query, variables=None, **_kw):
        raise linear_ops.LinearError("Linear refused")

    monkeypatch.setattr(linear_ops, "gql", refuse)
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door)
        assert proof_gap.epic_of("DRE-8") is None
    assert "proof-gap: DRE-8's epic could not be read: Linear refused" in capsys.readouterr().err


def test_hygiene_with_no_max_age_names_the_read_and_reads_the_copy(monkeypatch, linear,
                                                                   copies, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        assert hygiene.newest_summary_digest("DRE-30") == DIGEST
    assert door.asked("/cards") == []
    assert copies.calls == [("cards", ("DRE-30",))]
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=cards reason=no-max-age" in line


# ── 4. linear-hold: a phase skipped, or the copy read as card_via_door does ──


def test_a_held_dispatcher_states_read_skips_with_no_linear_request(monkeypatch, linear,
                                                                    copies):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        with pytest.raises(bureau_read.ReadUnknown) as held:
            proof_dispatch.DoorReads().states(["DRE-10", "DRE-11"])
    assert held.value.skip
    assert linear.reads == [] and copies.calls == []


def test_a_held_stuck_record_read_names_nothing_and_asks_linear_nothing(monkeypatch, linear,
                                                                        copies, capsys):
    seen = _Shapes()
    monkeypatch.setattr(proof_record_stuck, "shapes", seen)
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        assert proof_record_stuck._one(dict(PR), NOW) is None
    assert seen.cards == []
    assert linear.reads == [] and copies.calls == []
    captured = capsys.readouterr()
    assert "read-door: skipped" in captured.err and bureau_read.LINEAR_HOLD in captured.err
    assert _fallbacks(captured.err) == []


def test_a_held_switch_read_leaves_its_cards_unread_and_asks_linear_nothing(
        monkeypatch, linear, copies, capsys):
    env = {"SOME_LIVE": "false", "SOME_LIVE_OFF_UNTIL": "DRE-10, DRE-11"}
    catalog = {"switches": [{"name": "SOME_LIVE", "reader": "x.yml", "step": "s",
                             "means": "m"}]}
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        [line] = switch_reason.read_switches(env, gql=linear_ops.gql, now=NOW,
                                             catalog=catalog)
    assert "the read failed" in line and bureau_read.LINEAR_HOLD in line
    assert linear.reads == [] and copies.calls == []
    assert "read-door: skipped" in capsys.readouterr().err


@pytest.mark.parametrize("name", ("epic", "digest"))
def test_a_held_read_with_no_phase_reads_the_copy_as_card_via_door_does(
        monkeypatch, linear, copies, runner, name, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        _unknown(door, reason=bureau_read.LINEAR_HOLD)
        assert runner(name)(linear_ops.gql) == WANT[name]
    assert copies.calls == [("cards", ASKED[name])]
    assert linear.reads == []
    assert "a card read has no phase to skip" in capsys.readouterr().err


# ── 5. mode off: the copy, and no fallback line ────────────────────────────


@pytest.mark.parametrize("name", READERS)
def test_off_reads_each_through_its_copy_and_prints_no_fallback_line(
        monkeypatch, linear, copies, runner, name, capsys):
    with door_at(monkeypatch, *WORLD, mode="off") as door:
        assert runner(name)(linear_ops.gql) == WANT[name]
    assert door.requests == []
    assert linear.reads == []
    assert copies.calls == [("cards", ASKED[name])]
    assert _fallbacks(capsys.readouterr().err) == []


def test_the_switch_read_keeps_the_gql_it_is_handed(monkeypatch, linear):
    handed = Transport(*WORLD)
    with door_at(monkeypatch, *WORLD, mode="off"):
        assert switch_reason.read_states(("DRE-10",), gql=handed.gql) == {"DRE-10": "Done"}
    assert len(handed.reads) == 1 and linear.reads == []


# ── 6. Linear Sync's `Card → Done`: the merged card off the door ──────────


def test_epic_of_in_card_done_reads_the_merged_card_off_the_door_and_a_stacked_one_from_the_copy(
        monkeypatch, linear, copies, capsys):
    with door_at(monkeypatch, *WORLD) as door:
        monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
        monkeypatch.setenv("GITHUB_HEAD_REF", "agent/DRE-8-proof-record")
        monkeypatch.setenv("BUREAU_READ_CARD_MAX_AGE", "60")
        assert proof_gap.epic_of("DRE-8") == "DRE-9"
        assert linear.reads == [] and copies.calls == []
        assert _fallbacks(capsys.readouterr().err) == []
        assert proof_gap.epic_of("DRE-20") == "DRE-40"
    assert copies.calls == [("cards", ("DRE-20",))]
    assert linear.reads == []
    [line] = _fallbacks(capsys.readouterr().err)
    assert "read=cards" in line and "reason=pull-request" in line
    [asked] = door.asked("/cards")
    assert asked["query"]["ids"] == "DRE-8"
    assert asked["headers"]["x-bureau-max-age"] == str(bureau_read.BOARD_MAX_AGE)


def test_epic_of_holds_no_floor_to_this_jobs_own_writes(monkeypatch, linear, copies):
    with door_at(monkeypatch, *WORLD):
        monkeypatch.setenv("BUREAU_READ_CARD_SEEN_AFTER", "2026-12-01T00:00:00Z")
        assert proof_gap.epic_of("DRE-8") == "DRE-9"
    assert linear.reads == [] and copies.calls == []


# ── 7. the steps each reader runs in ───────────────────────────────────────


WORKFLOWS = ROOT / ".github" / "workflows"
DOOR_ENV = {
    "BUREAU_READ": "${{ vars.BUREAU_READ || 'off' }}",
    "BUREAU_READ_URL": "${{ vars.BUREAU_READ_URL }}",
    "BUREAU_READ_AUDIENCE": "${{ vars.BUREAU_READ_AUDIENCE }}",
}
REF_ENV = {"BUREAU_PIPELINE_REF": "${{ inputs.pipeline_ref }}"}
#: (workflow, job, step, the env the step needs, the script it runs).
STEPS = (
    ("reconcile.yml", "sweep", "Dispatch proof runs", {**DOOR_ENV, **REF_ENV},
     "proof_dispatch.py"),
    ("reconcile.yml", "sweep", "Proof overdue", {**DOOR_ENV, **REF_ENV},
     "proof_overdue_sweep.py"),
    ("reconcile.yml", "sweep", "Proof overdue", {**DOOR_ENV, **REF_ENV},
     "proof_overdue_act.py"),
    ("reconcile.yml", "sweep", "Sweep", {**DOOR_ENV, **REF_ENV}, "reconcile.py"),
    ("reconcile.yml", "sweep", "Read the switches", {**DOOR_ENV, **REF_ENV},
     "switch_reason.py"),
    ("linear-sync.yml", "card-done", "Card → Done",
     {**DOOR_ENV, **REF_ENV, "BUREAU_READ_CARD_MAX_AGE": 60}, "linear_ops.py card-done"),
    ("hygiene.yml", "summary", "Post the summary when something changed",
     {**DOOR_ENV, "BUREAU_READ_CARD_MAX_AGE": 300}, "hygiene.py summarize"),
)


def _step(workflow: str, job: str, name: str) -> tuple[dict, dict]:
    doc = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    j = doc["jobs"][job]
    return j, next(s for s in j["steps"] if s.get("name") == name)


@pytest.mark.parametrize("workflow, job, name, env, script", STEPS)
def test_every_step_a_reader_runs_in_sets_the_doors_mode(workflow, job, name, env, script):
    j, step = _step(workflow, job, name)
    has = {**(j.get("env") or {}), **(step.get("env") or {})}
    for key, value in env.items():
        assert has.get(key) == value, (workflow, name, key)
    assert script in step["run"]


def test_hygiene_is_standalone_and_sets_no_ref():
    j, step = _step("hygiene.yml", "summary", "Post the summary when something changed")
    assert "BUREAU_PIPELINE_REF" not in {**(j.get("env") or {}), **(step.get("env") or {})}


def test_only_hygiene_passes_no_max_age_and_its_step_sets_one():
    """The readers' max-ages, read off their own source: each passes the
    board's, but Hygiene, which passes `None` — the job's."""
    def calls(path: str, func: str) -> list[str]:
        text = (ROOT / "scripts" / path).read_text(encoding="utf-8")
        body = re.search(rf"\ndef {func}\(.*?(?=\n(?:def |class |\S))", text, re.S).group(0)
        return re.findall(r"door_reads\.cards\((?:[^()]|\([^()]*\))*\)", body)

    for path, func in (("proof_gap.py", "epic_of"), ("proof_record_stuck.py", "_one"),
                       ("switch_reason.py", "read_states")):
        [call] = calls(path, func)
        assert "max_age=bureau_read.BOARD_MAX_AGE" in call, (path, call)
    [call] = calls("proof_gap.py", "epic_of")
    assert "floor=False" in call
    [call] = calls("hygiene.py", "newest_summary_digest")
    assert "max_age=None" in call


def _card_done_comment() -> str:
    text = (WORKFLOWS / "linear-sync.yml").read_text(encoding="utf-8")
    start = text.index("      - name: Card → Done\n")
    end = text.index("          BUREAU_READ: ", start)
    return " ".join(line.strip().lstrip("#").strip()
                    for line in text[start:end].splitlines()[1:])


def test_the_card_done_comment_no_longer_keeps_epic_of_on_linear():
    comment = _card_done_comment()
    stays = comment[comment.index("Everything else stays on Linear"):]
    assert "proof_gap.epic_of" not in stays
    asks = comment[:comment.index("Everything else stays on Linear")]
    assert "`proof_gap.epic_of`" in asks
    assert "read-fallback:" in asks
