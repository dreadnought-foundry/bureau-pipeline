"""The Proof overdue step reads its PROOF cards through the read door (DRE-8909).

On every full pass `scripts/proof_overdue_sweep.py`, then
`scripts/proof_overdue_act.py`, listed the repo's open PROOF cards and read
each one's card, lane history, epic children and whole thread from Linear —
60 to 73 requests a pass on bureau-pipeline's own key. A proof is overdue
after seven days and told once a PT day, so a 15-minute-old answer changes
nothing either decides. These pin `proof_overdue.DoorReads`:

* in mode `on`, the PROOF cards come off ONE `scope=repo` board read of the
  lanes the sweep already reads there, plus ONE Linear query for
  `PROOF_LINEAR_LANES`; each door card's card and thread come off ONE
  `comments=all` cards read, and the lane history and the epic's children
  are read off the door's lane-history and children reads only when the
  decision needs them (DRE-9556);
* only a door card is ever named to the door — a card from the Linear lanes,
  and every card once the board read is UNKNOWN, reads through
  `LinearReads`;
* a `thread-incomplete` cards batch is asked again card by card, and no
  other reason on that batch is;
* a `not-found` lane read of more than one card — a card the door does not
  hold, such as one in another repo — is asked again card by card, and only
  the cards the door does not hold go to Linear; a list longer than
  `STATES_ONE_BY_ONE_MAX` reads whole from Linear instead (DRE-9769);
* each card the door answers `not-found` has its lane read by name through
  `proof_overdue._linear_named_lanes`, never through a `door_reads.linear_*`
  copy, and a card whose lane the proofs board read already holds is asked
  of neither (DRE-9916);
* every door request sends `X-Bureau-Max-Age: 900` (`60` for the once-a-day
  re-check) and prints its `read-door: read decision=…` line;
* the once-a-day check reads the thread it already holds first;
* in modes `off` and `shadow` both scripts make exactly today's reads, and
  the door is asked only for the console's open alerts, which have no Linear
  copy (DRE-9581);
* the door's `/alerts` answer, through `bureau_read.open_alerts`, is what the
  sweep resolves the repo's older overdue-proof alerts off (DRE-9581).

Every fallback here stubs the `LinearReads` method fallen back to and asserts
it was called, never the Linear request it makes (DRE-8898 may put the door
in front of that request). The door and the issuer are
`tests/bureau_read_fakes.py`, on 127.0.0.1; Linear is a stub that records
every request.

Run: cd bureau-pipeline && python3 -m pytest tests/test_proof_overdue_door.py -v
"""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import sys
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import bureau_read  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_notice  # noqa: E402
import proof_overdue  # noqa: E402
import proof_overdue_act as act  # noqa: E402
import proof_overdue_sweep as sweep_mod  # noqa: E402
import proof_run_state  # noqa: E402
import reconcile  # noqa: E402
import bureau_read_fakes as fakes  # noqa: E402
from bureau_read_fakes import FakeDoor, FakeIssuer, door_env  # noqa: E402

SLUG = "bureau-pipeline"
REPOSITORY = "dreadnought-foundry/bureau-pipeline"
VIEWER = "pipeline-user"
#: 10:00 PT on 2026-11-02 (PST).
NOW = datetime(2026, 11, 2, 18, 0, tzinfo=timezone.utc)
DAY = "2026-11-02"
LANE_CONTRACT = ROOT / "config" / "lane-contract.json"
DOOR_LANES = ("In Progress", "In Review", "Hand-work", "Queued", "Backlog")

LINE = re.compile(
    r"^read-door: read decision=(?P<decision>\S+) verdict=(?P<verdict>FRESH|UNKNOWN) "
    r"age=(?P<age>\d+|-) max-age=(?P<max_age>\d+) reason=(?P<reason>\S+)$")

RECEIPT = ("🔬 proof-run: dispatched a proof run at 2026-10-01 08:00 PT — first proof run "
           "(dispatch 1 of 2)")
RECORD = """# Proof record

| Criterion | Result |
| --- | --- |
| The logs land | Met. 10,022 logs |
"""


def comment(body: str, at: str, user: str | None = VIEWER) -> dict:
    return {"body": body, "createdAt": at, "user": {"id": user} if user else None}


def proof(ident: str, lane: str = "Queued", *, comments=(), parent=None, repo=SLUG,
          title=None) -> dict:
    """One PROOF card in the door's full shape; `comments` oldest first."""
    node = fakes.card(ident, lane, labels=(f"repo:{repo}", "agent:ops"), parent=parent,
                      title=title or f"PROOF: {ident} is observed",
                      created="2026-09-01T00:00:00.000Z")
    node["comments"] = {"pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": list(reversed(list(comments)))}
    return node


def ran(ident: str, lane: str = "Queued", **kw) -> dict:
    """A PROOF card with a `🔬 proof-run` receipt of 2026-10-01: overdue."""
    return proof(ident, lane, comments=[comment(RECEIPT, "2026-10-01T15:00:00.000Z")], **kw)


def mark(day: str = DAY, at: str = "2026-11-02T16:00:00.000Z", user=VIEWER) -> dict:
    """The daily pass's own comment for `day`."""
    d = proof_overdue.Diagnosis(
        card="DRE-1", repo=SLUG, age_days=32.1, clock_from=NOW, cls="unrepeatable",
        action="split", waits_on="x", not_before=None, by_elimination=True, evidence="")
    return comment(sweep_mod.comment(d, day), at, user)


def linear_issue(node: dict, *, entered: str = "2026-10-20T00:00:00Z") -> dict:
    """The card `LinearReads.card` would read for a door node."""
    issue = {k: v for k, v in node.items() if k not in ("comments",)}
    lane = node["state"]["name"]
    issue["history"] = {"nodes": [{"createdAt": entered, "toState": {"name": lane}}]}
    if issue.get("parent"):
        issue["parent"] = {"identifier": issue["parent"]["identifier"],
                           "children": {"nodes": []}}
    return issue


# --------------------------------------------------------------------------- #
# the stubs                                                                    #
# --------------------------------------------------------------------------- #


class Linear:
    """Linear, answering the few reads `DoorReads` may make and recording
    every request — any other read is recorded as `other`."""

    def __init__(self, *, lane_proofs=(), all_proofs=(), entered="2026-10-20T00:00:00Z"):
        self.lane_proofs, self.all_proofs = list(lane_proofs), list(all_proofs)
        self.entered = entered
        self.reads: list[tuple[str, dict]] = []

    @staticmethod
    def _nodes(ids) -> dict:
        return {"issues": {"nodes": [{"identifier": i} for i in ids],
                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}

    def gql(self, query, variables=None, **_):
        variables = dict(variables or {})
        if " ".join(query.split()) == "query { viewer { id } }":
            self.reads.append(("viewer", variables))
            return {"viewer": {"id": VIEWER}}
        if query == getattr(proof_overdue, "PROOF_LANES_QUERY", None):
            self.reads.append(("lane-proofs", variables))
            return self._nodes(self.lane_proofs)
        if query == proof_overdue.PROOFS_QUERY:
            self.reads.append(("all-proofs", variables))
            return self._nodes(self.all_proofs)
        # `door_reads`' Linear copies (DRE-9556): a card, a lane history, an
        # epic's children.
        if "$numbers" in query and "history(" in query:
            self.reads.append(("history-copy", variables))
        elif "$numbers" in query:
            self.reads.append(("card-copy", variables))
        elif "children(first: 100, after:" in query:
            self.reads.append(("children-copy", variables))
        else:
            self.reads.append(("other", {"query": " ".join(query.split())[:80], **variables}))
        return {}

    def kinds(self) -> list:
        return [kind for kind, _ in self.reads]


class GitHub:
    """`gh` for `proof_overdue._record`: no record branch, and an OPEN record
    pull request for each card in `open_records`."""

    def __init__(self, open_records=()):
        self.open_records = set(open_records)
        self.calls: list = []

    def __call__(self, args):
        args = list(args)
        self.calls.append(args)
        if args[:2] == ["pr", "list"]:
            head = args[args.index("--head") + 1] if "--head" in args else ""
            for ident in self.open_records:
                if head == f"agent/{ident}-proof-record":
                    return json.dumps([{
                        "number": 77, "url": "u", "state": "OPEN",
                        "createdAt": "2026-10-15T00:00:00Z", "headRefName": head,
                        "headRefOid": "4a61f7c57640d31ec526966fc41b2b45540ffd18",
                        "files": [{"path": "architecture/proofs/logs.md",
                                   "changeType": "ADDED"}]}])
            return "[]"
        if args[0] == "api" and "/git/ref/heads/" in args[1]:
            raise RuntimeError("gh: Not Found (HTTP 404)")
        if args[0] == "api" and "/contents/" in args[1]:
            return json.dumps({"encoding": "base64", "sha": "b",
                               "content": base64.b64encode(RECORD.encode()).decode()})
        raise AssertionError(f"gh {' '.join(args)} is not read here")


class Fallback:
    """`LinearReads.card` and `.thread` (and `act.LinearReads.card`),
    stubbed: each serves the Linear copy of a card in `world`."""

    def __init__(self, world: dict):
        self.world = world
        self.calls: list[tuple[str, str]] = []

    def card(self, reads, identifier):
        self.calls.append(("card", identifier))
        return linear_issue(self.world[identifier])

    def thread(self, reads, identifier):
        self.calls.append(("thread", identifier))
        return linear_ops.window_nodes(self.world[identifier]["comments"]), VIEWER

    def named(self) -> set:
        return {ident for _, ident in self.calls}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("BUREAU_READ", "BUREAU_READ_URL", "BUREAU_READ_AUDIENCE",
                 "BUREAU_PIPELINE_REF", "ACTIONS_ID_TOKEN_REQUEST_URL",
                 "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_NAME", "GITHUB_HEAD_REF", "PROOF_DISPATCH_LIVE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(bureau_read, "TOTAL_TIMEOUT", 0.5)
    bureau_read.reset_for_tests()
    linear_ops.reset_pass_cache()
    yield
    bureau_read.reset_for_tests()
    linear_ops.reset_pass_cache()


@pytest.fixture
def linear(monkeypatch):
    stub = Linear()
    monkeypatch.setattr(linear_ops, "gql", stub.gql)
    return stub


@pytest.fixture
def fallback(monkeypatch):
    stub = Fallback({})
    # Plain functions, so each binds to the reader it is called on.
    monkeypatch.setattr(proof_overdue.LinearReads, "card", lambda r, i: stub.card(r, i))
    monkeypatch.setattr(proof_overdue.LinearReads, "thread", lambda r, i: stub.thread(r, i))
    monkeypatch.setattr(act.LinearReads, "card", lambda r, i: stub.card(r, i))
    return stub


@pytest.fixture
def writes(monkeypatch):
    """The sweep's writes and its Linear comment re-read, recorded."""
    got = {"posted": [], "records": [], "raised": [], "resolved": []}

    def comment_records(card, **_):
        got["records"].append(card)
        return []

    def cmd_comment(card, body, *_):
        got["posted"].append((card, body))
        return None

    monkeypatch.setattr(linear_ops, "comment_records", comment_records)
    monkeypatch.setattr(linear_ops, "cmd_comment", cmd_comment)
    monkeypatch.setattr(pipeline_notice, "raise_notice",
                        lambda key, **_: got["raised"].append(key) or "raised")
    monkeypatch.setattr(pipeline_notice, "resolve_notice",
                        lambda key, **_: got["resolved"].append(key) or "not-open")
    return got


@contextlib.contextmanager
def door_at(monkeypatch, *cards, mode="on"):
    world = {c["identifier"]: c for c in cards}
    with FakeIssuer() as issuer, FakeDoor(world, repository=REPOSITORY) as door:
        # A whole, empty answer: no open alert, and no failed read to turn
        # the door off for the rest of the process (DRE-9581).
        door.alerts = []
        # Each card entered its lane when `linear_issue` says it did, so the
        # door's lane history (DRE-9556) and Linear's agree.
        door.lane_history = {ident: [fakes.lane_move("2026-10-20T00:00:00Z", c["state"]["name"])]
                             for ident, c in world.items()}
        for key, value in door_env(door_url=door.url, issuer=issuer, mode=mode,
                                   repository=REPOSITORY).items():
            monkeypatch.setenv(key, value)
        yield door


def run_sweep(*, gh=None, live=False):
    out = io.StringIO()
    with redirect_stdout(out):
        status = sweep_mod.sweep(SLUG, now=NOW, live=live, gh=gh or GitHub())
    return status, out.getvalue()


#: The console's open alerts, which the sweep reads once a pass to leave at
#: most one overdue-proof alert open (DRE-9581). They have no Linear copy, so
#: `bureau_read.open_alerts` asks whatever `BUREAU_READ` says. The rule is
#: pinned in tests/test_proof_overdue_sweep.py and the door's answer below;
#: the other tests here count the card reads.
ALERTS = bureau_read.PATH_PREFIX + bureau_read.OPEN_ALERTS_PATH


def card_requests(door) -> list:
    """Every door request but the open-alerts read."""
    return [r for r in door.requests if r["path"] != ALERTS]


def door_lines(text: str) -> list:
    return [m.groupdict() for m in map(LINE.match, text.splitlines()) if m]


def decisions(text: str) -> list:
    return [line["decision"] for line in door_lines(text)]


def cards_asked(door) -> list:
    """The ids of each `/cards` request, in order."""
    return [r["query"].get("ids", "").split(",") for r in door.asked("/cards")]


def would_lines(text: str) -> list:
    return sorted(line for line in text.splitlines() if line.startswith("would: comment"))


# --------------------------------------------------------------------------- #
# the contract                                                                 #
# --------------------------------------------------------------------------- #


def test_the_contract_is_spelled_as_the_card_spells_it():
    assert proof_overdue.OVERDUE_MAX_AGE == 900
    assert proof_overdue.PROOF_LINEAR_LANES == ("Intake", "Planning", "Green Light", "Triage")
    assert issubclass(proof_overdue.DoorReads, proof_overdue.LinearReads)
    assert issubclass(act.DoorReads, proof_overdue.DoorReads)
    for name in ("proofs", "card", "thread", "states", "_linear_lane_proofs", "_lane_entry",
                 "_epic_children"):
        assert callable(getattr(proof_overdue.DoorReads, name)), name


def test_the_door_lanes_and_the_linear_lanes_are_every_open_lane():
    assert reconcile.DOOR_WORK_LANES + reconcile.QUEUE_LANES == DOOR_LANES
    lanes = {lane["name"] for lane in json.loads(LANE_CONTRACT.read_text())["lanes"]}
    open_lanes = lanes - {"Done", "Canceled", "Duplicate"}
    assert set(DOOR_LANES) | set(proof_overdue.PROOF_LINEAR_LANES) == open_lanes
    assert not set(DOOR_LANES) & set(proof_overdue.PROOF_LINEAR_LANES)
    assert "Todo" not in proof_overdue.PROOF_LINEAR_LANES + DOOR_LANES


# --------------------------------------------------------------------------- #
# mode on: the door answers                                                    #
# --------------------------------------------------------------------------- #


def test_three_door_cards_are_diagnosed_with_only_the_linear_reads_the_decision_needs(
        monkeypatch, linear):
    """A receipt (DRE-101), neither receipt nor record (DRE-102) and an open
    record pull request (DRE-103): the one lane entry read is DRE-102's."""
    world = (ran("DRE-101"), proof("DRE-102", "Hand-work"), proof("DRE-103", "In Review"),
             proof("DRE-104", title="Card DRE-104"),  # not a PROOF
             ran("DRE-105", repo="portico"))  # another repo's
    with door_at(monkeypatch, *world) as door:
        status, out = run_sweep(gh=GitHub(open_records=("DRE-103",)))
    assert status == 0, out
    assert sorted(linear.kinds()) == ["lane-proofs", "viewer"], linear.reads
    assert [r["query"]["ids"] for r in door.asked("/lane-history")] == ["DRE-102"]
    for ident in ("DRE-101", "DRE-102", "DRE-103"):
        assert f"would: comment {ident} — ⏳ proof-overdue: {DAY} " in out, out
    assert "DRE-104" not in out and "DRE-105" not in out
    # One board read, one batch, and the 60-second re-check per told card.
    assert decisions(out).count("proof-overdue-board") == 1
    assert decisions(out).count("proof-overdue-cards") == 1
    assert cards_asked(door)[0] == ["DRE-101", "DRE-102", "DRE-103"]


def test_the_board_read_asks_the_five_door_lanes_and_the_linear_query_the_other_four(
        monkeypatch, linear, writes):
    with door_at(monkeypatch, ran("DRE-101")) as door:
        run_sweep()
    (board,) = door.asked("/board")
    assert board["query"]["lanes"] == ",".join(DOOR_LANES)
    assert board["query"]["scope"] == "repo"
    (lanes,) = [v for k, v in linear.reads if k == "lane-proofs"]
    assert lanes["states"] == list(proof_overdue.PROOF_LINEAR_LANES)
    assert lanes["label"] == f"repo:{SLUG}"
    assert not any("Todo" in json.dumps(r["query"]) for r in door.requests)


def test_every_door_request_sends_its_max_age_and_prints_its_line(
        monkeypatch, linear, writes):
    hold = comment(linear_ops.proof_waiting_line("the logs land", "DRE-7001 shipped"),
                   "2026-10-02T00:00:00.000Z")
    world = (proof("DRE-101", comments=[comment(RECEIPT, "2026-10-01T15:00:00.000Z"), hold]),
             ran("DRE-102", "Hand-work"),
             # Off the board's lanes, so its lane is asked of the door: a card
             # the proofs board read holds is not asked again (DRE-9916).
             proof("DRE-7001", "Done", title="the fix"))
    with door_at(monkeypatch, *world) as door:
        _, out = run_sweep()
    lines = door_lines(out)
    assert {line["decision"] for line in lines} == {
        "proof-overdue-board", "proof-overdue-cards", "proof-overdue-states",
        "proof-overdue-told"}
    assert len(lines) == len(card_requests(door))
    for line, request in zip(lines, card_requests(door)):
        seconds = "60" if line["decision"] == "proof-overdue-told" else "900"
        assert line["max_age"] == seconds, line
        assert request["headers"]["x-bureau-max-age"] == seconds, (line, request)
        assert line["verdict"] == "FRESH"
    assert ["DRE-7001"] in cards_asked(door)  # the states read


def test_the_epic_children_are_read_only_where_the_release_needs_them(monkeypatch, linear):
    """Both in an epic: DRE-102 never ran and has no record, so its release
    is read; DRE-101 ran, so its children are not."""
    world = (ran("DRE-101", parent="DRE-1"), proof("DRE-102", "Hand-work", parent="DRE-1"),
             fakes.card("DRE-1", "In Progress", labels=(f"repo:{SLUG}",), children=True))
    with door_at(monkeypatch, *world) as door:
        reads = proof_overdue.DoorReads()
        assert reads.proofs(SLUG) == ["DRE-101", "DRE-102"]
        for ident in ("DRE-101", "DRE-102"):
            proof_overdue.gather(ident, now=NOW, gh=GitHub(), linear=reads)
    # DRE-102's epic's children, and DRE-102's lane entry, off the door.
    assert [r["path"].split("/")[-2] for r in door.asked("/children")] == ["DRE-1"]
    assert [r["query"]["ids"] for r in door.asked("/lane-history")] == ["DRE-102"]
    assert not {"card-copy", "children-copy", "history-copy"} & set(linear.kinds())


def test_a_card_and_its_thread_are_read_once_per_process(monkeypatch, linear):
    with door_at(monkeypatch, ran("DRE-101"), ran("DRE-102")) as door:
        reads = proof_overdue.DoorReads()
        reads.proofs(SLUG)
        for _ in range(2):
            for ident in ("DRE-101", "DRE-102"):
                assert reads.card(ident)["identifier"] == ident
                nodes, viewer = reads.thread(ident)
                assert viewer == VIEWER and nodes[0]["body"] == RECEIPT
    assert len(door.asked("/cards")) == 1
    assert linear.kinds().count("viewer") == 1


# --------------------------------------------------------------------------- #
# what is never sent to the door                                               #
# --------------------------------------------------------------------------- #


def test_a_green_light_card_is_never_named_to_the_door(monkeypatch, linear, fallback,
                                                        writes):
    world = {c["identifier"]: c for c in (ran("DRE-101"), ran("DRE-102", "Hand-work"),
                                          ran("DRE-200", "Green Light"))}
    fallback.world = world
    linear.lane_proofs = ["DRE-200"]
    with door_at(monkeypatch, world["DRE-101"], world["DRE-102"]) as door:
        _, out = run_sweep()
    assert decisions(out).count("proof-overdue-cards") == 1
    assert cards_asked(door)[0] == ["DRE-101", "DRE-102"]
    assert not any("DRE-200" in ids for ids in cards_asked(door))
    assert fallback.calls == [("card", "DRE-200"), ("thread", "DRE-200")]
    assert "DRE-200 · in Green Light" in out


def test_an_unknown_board_reads_every_lane_from_linear_and_never_names_a_card(
        monkeypatch, linear, fallback, writes):
    world = {c["identifier"]: c for c in (ran("DRE-101"), ran("DRE-102", "Hand-work"))}
    fallback.world = world
    linear.all_proofs = ["DRE-101", "DRE-102"]
    with door_at(monkeypatch, *world.values()) as door:
        door.routes["/board"] = door.unknown("stale")
        _, out = run_sweep()
    assert linear.kinds().count("all-proofs") == 1
    assert "lane-proofs" not in linear.kinds()
    assert door.asked("/cards") == []
    assert "proof-overdue-cards" not in decisions(out)
    assert "proof-overdue-card" not in decisions(out)
    assert fallback.named() == {"DRE-101", "DRE-102"}
    assert sorted(writes["records"]) == ["DRE-101", "DRE-102"]  # the re-check is Linear's
    assert len(would_lines(out)) == 2


# --------------------------------------------------------------------------- #
# the batch read's UNKNOWNs                                                    #
# --------------------------------------------------------------------------- #


def test_a_thread_the_door_cannot_prove_whole_costs_only_its_own_card(
        monkeypatch, linear, fallback, writes):
    world = {c["identifier"]: c for c in (ran("DRE-101"), ran("DRE-102"),
                                          ran("DRE-103", "Hand-work"),
                                          ran("DRE-104", "In Review"))}
    fallback.world = world
    with door_at(monkeypatch, *world.values()) as door:
        door.incomplete_threads = {"DRE-104"}
        _, out = run_sweep()
    lines = door_lines(out)
    batch = [line for line in lines if line["decision"] == "proof-overdue-cards"]
    assert [line["reason"] for line in batch] == ["thread-incomplete"]
    one = [line for line in lines if line["decision"] == "proof-overdue-card"]
    assert len(one) == 4
    assert [line["verdict"] for line in one].count("FRESH") == 3
    assert cards_asked(door)[1:5] == [["DRE-101"], ["DRE-102"], ["DRE-103"], ["DRE-104"]]
    assert fallback.calls == [("card", "DRE-104"), ("thread", "DRE-104")]
    assert sorted(linear.kinds()) == ["lane-proofs", "viewer"], linear.reads
    assert len(would_lines(out)) == 4


def _missing_one(door):
    """A `/cards` answer that leaves out the last id it was asked for."""
    def answer(endpoint, query, headers):
        ids = query["ids"].split(",")
        return 200, door.envelope([door._shaped(door.world[i], query) for i in ids[:-1]])
    return answer


@pytest.mark.parametrize("reason", ["stale", "not-found", "malformed"])
def test_any_other_unknown_on_the_batch_reads_every_card_through_linear_reads(
        monkeypatch, linear, fallback, writes, reason):
    world = {c["identifier"]: c for c in (ran("DRE-101"), proof("DRE-102", "Hand-work"),
                                          ran("DRE-103", "In Review"))}
    fallback.world = world
    with door_at(monkeypatch, *world.values()):
        _, served = run_sweep()
    bureau_read.reset_for_tests()
    linear.reads.clear()
    with door_at(monkeypatch, *world.values()) as door:
        door.routes["/cards"] = {"stale": door.unknown("stale"),
                                 "not-found": (404, {"error": {"code": "NOT_FOUND"}}),
                                 "malformed": _missing_one(door)}[reason]
        _, out = run_sweep()
    # A stale answer is asked once more before the fallback (DRE-9250).
    assert len(door.asked("/cards")) == (2 if reason == "stale" else 1)
    assert [line["reason"] for line in door_lines(out)
            if line["decision"] == "proof-overdue-cards"] == [reason]
    assert "proof-overdue-card" not in decisions(out)
    assert fallback.named() == {"DRE-101", "DRE-102", "DRE-103"}
    assert would_lines(out) == would_lines(served)
    assert len(would_lines(out)) == 3


# --------------------------------------------------------------------------- #
# the once-a-day check                                                         #
# --------------------------------------------------------------------------- #


def test_a_held_thread_with_todays_mark_posts_nothing_and_reads_nothing_more(
        monkeypatch, linear, writes):
    card = proof("DRE-101", comments=[comment(RECEIPT, "2026-10-01T15:00:00.000Z"), mark()])
    with door_at(monkeypatch, card) as door:
        status, out = run_sweep(live=True)
    assert status == 0, out
    assert f"DRE-101 · told on {DAY} already" in out
    assert writes["posted"] == [] and writes["records"] == []
    assert "proof-overdue-told" not in decisions(out)
    assert len(door.asked("/cards")) == 1


def test_a_mark_only_the_minute_old_reread_shows_posts_nothing(monkeypatch, linear, writes):
    card = ran("DRE-101")
    with door_at(monkeypatch, card) as door:
        def answer(endpoint, query, headers):
            node = door._shaped(card, query)
            if headers.get("X-Bureau-Max-Age") == "60":
                node["comments"]["nodes"] = [mark()] + node["comments"]["nodes"]
            return 200, door.envelope([node])
        door.routes["/cards"] = answer
        status, out = run_sweep(live=True)
    assert status == 0, out
    told = [line for line in door_lines(out) if line["decision"] == "proof-overdue-told"]
    assert [(line["verdict"], line["max_age"]) for line in told] == [("FRESH", "60")]
    assert door.asked("/cards")[-1]["query"] == {"ids": "DRE-101", "comments": "all",
                                                  "relations": "0"}
    assert f"DRE-101 · told on {DAY} already" in out
    assert writes["posted"] == [] and writes["records"] == []


def test_an_unmarked_card_is_told_after_the_reread_and_unknown_reads_linear(
        monkeypatch, linear, writes):
    with door_at(monkeypatch, ran("DRE-101"), ran("DRE-102")) as door:
        def answer(endpoint, query, headers):
            if headers.get("X-Bureau-Max-Age") == "60" and query["ids"] == "DRE-102":
                return door.unknown("stale")
            return 200, door.envelope([door._shaped(door.world[i], query)
                                       for i in query["ids"].split(",")])
        door.routes["/cards"] = answer
        status, out = run_sweep(live=True)
    assert status == 0, out
    assert sorted(c for c, _ in writes["posted"]) == ["DRE-101", "DRE-102"]
    assert writes["records"] == ["DRE-102"]  # DRE-101's minute-old read was the door's


# --------------------------------------------------------------------------- #
# the action step                                                              #
# --------------------------------------------------------------------------- #


def _act_card() -> dict:
    d = proof_overdue.Diagnosis(
        card="DRE-6008", repo=SLUG, age_days=12.4, clock_from=NOW, cls="date",
        action="rerun-on-date", waits_on="2026-11-01T00:00:00+00:00",
        not_before=None, by_elimination=False, evidence="")
    told = comment(sweep_mod.comment(d, DAY), "2026-11-02T17:00:00.000Z")
    return proof("DRE-6008", "Hand-work", comments=[told])


def run_act(**over):
    fired, posted = [], []

    def fire(issue, repo, *, reason, event):
        fired.append((issue["id"], issue["identifier"], reason))
        return True, None

    def run_state(repo, ident, nodes, viewer, *, read, now):
        return proof_run_state.State("finished", ["finished — fixture"], 1, None, [], None)

    out = io.StringIO()
    with redirect_stdout(out):
        status = act.sweep(REPOSITORY, SLUG, live=True, now=NOW, run_state=run_state,
                           fire=fire, read=lambda path: None, gh=GitHub(),
                           released=lambda *a: None, deployed=lambda *a: None,
                           unrecurring=lambda *a, **k: 1, **over)
    return status, fired, out.getvalue()


def test_the_action_step_makes_todays_decision_off_the_door(monkeypatch, linear, fallback,
                                                             writes):
    card = _act_card()
    fallback.world = {"DRE-6008": card}
    with door_at(monkeypatch, card) as door:
        status, fired, out = run_act()
    assert status == 0, out
    assert "card-copy" not in linear.kinds()
    assert fallback.calls == []
    assert sorted(set(decisions(out))) == ["proof-overdue-board", "proof-overdue-cards"]
    assert all(r["headers"]["x-bureau-max-age"] == "900" for r in door.requests)

    bureau_read.reset_for_tests()
    monkeypatch.setenv("BUREAU_READ", "off")
    linear.all_proofs = ["DRE-6008"]
    status, today, out = run_act()
    assert status == 0, out
    assert fired == today
    assert fired[0][0] == "uuid-DRE-6008"
    assert act.DATE_REASON.split("{")[0] in fired[0][2]


# --------------------------------------------------------------------------- #
# modes off and shadow                                                         #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_off_and_shadow_make_todays_reads_and_ask_the_door_only_for_the_open_alerts(
        monkeypatch, linear, fallback, writes, mode):
    world = {c["identifier"]: c for c in (ran("DRE-101"), proof("DRE-6008", "Hand-work"))}
    world["DRE-6008"] = _act_card()
    fallback.world = world
    linear.all_proofs = list(world)
    with door_at(monkeypatch, *world.values(), mode=mode) as door:
        _, out = run_sweep()
        sweep_calls = sorted(set(fallback.calls))
        fallback.calls.clear()
        _, fired, act_out = run_act()
    assert [r["path"] for r in door.requests] == [ALERTS]
    assert card_requests(door) == []
    assert door_lines(out + act_out) == []
    assert sweep_calls == [("card", "DRE-101"), ("card", "DRE-6008"),
                                        ("thread", "DRE-101"), ("thread", "DRE-6008")]
    assert sorted(set(fallback.calls)) == sweep_calls
    assert set(linear.kinds()) == {"all-proofs"}, linear.reads
    assert sorted(writes["records"]) == ["DRE-101", "DRE-6008"]
    assert len(fired) == 1


# --------------------------------------------------------------------------- #
# the open alerts, off the door (DRE-9581)                                     #
# --------------------------------------------------------------------------- #


def _alert_row(key: str) -> dict:
    """One open alert as the door's `/alerts` serves it."""
    return {"kind": f"pipeline_notice:{key}", "severity": "WARN", "title": key,
            "raised_at": "2026-11-02T17:00:00Z", "card": None}


def test_the_doors_open_alerts_resolve_the_repos_older_keys_and_no_other_repos(
        monkeypatch, linear, writes):
    today = sweep_mod.note_key(SLUG, DAY)
    older = [sweep_mod.note_key(SLUG, "2026-10-30"), sweep_mod.note_key(SLUG, "2026-10-31")]
    other = sweep_mod.note_key("portico", "2026-10-30")
    with door_at(monkeypatch, ran("DRE-101")) as door:
        door.alerts = [_alert_row(k) for k in (older[1], today, other, older[0])]
        status, out = run_sweep(live=True)
    assert status == 0, out
    assert writes["raised"] == [today]
    assert writes["resolved"] == older
    assert len(door.asked(bureau_read.OPEN_ALERTS_PATH)) == 1
    assert "not checked" not in out, out


# --------------------------------------------------------------------------- #
# the lane read: only the cards the door does not hold go to Linear (DRE-9769) #
# --------------------------------------------------------------------------- #

#: Five cards the door holds, and one it answers 404 for — a blocker in
#: another repo, which the door never answers at `scope=repo`.
HELD = {"DRE-201": "Done", "DRE-202": "In Progress", "DRE-203": "In Review",
        "DRE-204": "Queued", "DRE-205": "Done"}
ELSEWHERE = "DRE-299"
FALLBACK = re.compile(r'^read-fallback: reader="[^"]*" read=(?P<read>\S+) reason=(?P<reason>\S+)$')


class LinearStates:
    """`LinearReads.states`, stubbed: each call is one Linear request,
    recorded with the cards it names, answered from `lanes`."""

    def __init__(self, lanes: dict):
        self.lanes = lanes
        self.requests: list[list] = []

    def __call__(self, reads, identifiers):
        self.requests.append(list(identifiers))
        return {i: self.lanes[i] for i in identifiers}


@pytest.fixture
def linear_states(monkeypatch):
    stub = LinearStates({**HELD, ELSEWHERE: "In Progress"})
    monkeypatch.setattr(proof_overdue.LinearReads, "states",
                        lambda r, ids: stub(r, ids))
    return stub


class NamedLanes:
    """`proof_overdue._linear_named_lanes`, stubbed: each call is the cards
    the door answered `not-found`, recorded, answered from `lanes`."""

    def __init__(self, lanes: dict):
        self.lanes = lanes
        self.requests: list[list] = []

    def __call__(self, identifiers):
        self.requests.append(list(identifiers))
        return {i: self.lanes[i] for i in identifiers}


@pytest.fixture
def named_lanes(monkeypatch):
    stub = NamedLanes({**HELD, ELSEWHERE: "In Progress"})
    monkeypatch.setattr(proof_overdue, "_linear_named_lanes", stub)
    return stub


def _states(monkeypatch, capsys, held: dict, asked: list, *, route=None):
    """`DoorReads.states(asked)` against a door holding `held`: the answer,
    the door, the `read-door:` lines and the `read-fallback:` lines."""
    world = [fakes.card(i, lane, labels=(f"repo:{SLUG}",)) for i, lane in held.items()]
    with door_at(monkeypatch, *world) as door:
        if route is not None:
            door.routes["/cards"] = route(door)
        capsys.readouterr()
        got = proof_overdue.DoorReads().states(asked)
    printed = capsys.readouterr()
    text = printed.out + printed.err
    fallbacks = [m.groupdict() for m in map(FALLBACK.match, text.splitlines()) if m]
    return got, door, door_lines(text), fallbacks


def test_a_list_with_one_card_the_door_does_not_hold_reads_only_that_card_from_linear(
        monkeypatch, capsys, linear_states, named_lanes):
    asked = list(HELD) + [ELSEWHERE]
    # The longest list still asked card by card: the cap's boundary.
    assert len(asked) == proof_overdue.STATES_ONE_BY_ONE_MAX
    got, door, lines, fallbacks = _states(monkeypatch, capsys, HELD, asked)
    assert got == {**HELD, ELSEWHERE: "In Progress"}
    # Five from the door, one from Linear by name, in exactly one request —
    # never through `LinearReads.states` and the door's copy (DRE-9916).
    assert named_lanes.requests == [[ELSEWHERE]]
    assert linear_states.requests == []
    # The list once, then each of its six cards once.
    assert cards_asked(door) == [asked] + [[i] for i in asked]
    assert len(door.asked("/cards")) <= 7
    # The list's `not-found` is asked again card by card and the card's own
    # is read by name: neither is a fallback, so neither is named (DRE-9929).
    assert fallbacks == []
    assert bureau_read.fallbacks() == []
    assert [(line["verdict"], line["reason"]) for line in lines
            if line["decision"] == "proof-overdue-states"] == [("UNKNOWN", "not-found")]
    one = [line for line in lines if line["decision"] == "proof-overdue-state"]
    assert [line["verdict"] for line in one] == ["FRESH"] * 5 + ["UNKNOWN"]
    assert [line["reason"] for line in one] == ["-"] * 5 + ["not-found"]
    assert all(line["max_age"] == "900" for line in lines)


def test_a_list_the_door_holds_whole_reads_nothing_from_linear(
        monkeypatch, capsys, linear_states, named_lanes):
    got, door, lines, fallbacks = _states(monkeypatch, capsys, HELD, list(HELD))
    assert got == HELD
    assert linear_states.requests == [] and named_lanes.requests == []
    assert fallbacks == [] and bureau_read.fallbacks() == []
    assert cards_asked(door) == [list(HELD)]
    assert [line["decision"] for line in lines] == ["proof-overdue-states"]


def test_any_other_unknown_on_the_list_reads_the_whole_list_from_linear(
        monkeypatch, capsys, linear_states, named_lanes):
    asked = list(HELD) + [ELSEWHERE]
    got, door, lines, fallbacks = _states(monkeypatch, capsys, HELD, asked,
                                          route=lambda door: door.unknown("stale"))
    assert got == {**HELD, ELSEWHERE: "In Progress"}
    assert linear_states.requests == [asked]
    assert named_lanes.requests == []
    # A stale answer is asked once more by the client (DRE-9250), never card
    # by card.
    assert cards_asked(door) == [asked, asked]
    assert "proof-overdue-state" not in [line["decision"] for line in lines]
    assert [f["reason"] for f in fallbacks] == ["stale"]


def test_a_list_of_one_card_the_door_does_not_hold_is_not_asked_again(
        monkeypatch, capsys, linear_states, named_lanes):
    got, door, lines, fallbacks = _states(monkeypatch, capsys, HELD, [ELSEWHERE])
    assert got == {ELSEWHERE: "In Progress"}
    # The door answered the card `not-found`, so it is read by name (DRE-9916).
    assert named_lanes.requests == [[ELSEWHERE]]
    assert linear_states.requests == []
    assert cards_asked(door) == [[ELSEWHERE]]
    assert "proof-overdue-state" not in [line["decision"] for line in lines]
    # Read by name, so no fallback is named (DRE-9929).
    assert fallbacks == [] and bureau_read.fallbacks() == []


def test_a_one_card_ask_the_door_stops_on_sends_that_card_and_the_rest_to_linear(
        monkeypatch, capsys, linear_states, named_lanes):
    asked = ["DRE-201", ELSEWHERE, "DRE-202", "DRE-203"]

    def route(door):
        def answer(endpoint, query, headers):
            ids = query["ids"].split(",")
            if len(ids) > 1 or ids[0] == ELSEWHERE:
                return 404, {"error": {"code": "NOT_FOUND"}}
            if ids == ["DRE-202"]:
                return door.unknown("missing-field")
            return 200, door.envelope([door._shaped(door.world[i], query) for i in ids])
        return answer

    got, door, lines, fallbacks = _states(monkeypatch, capsys, HELD, asked, route=route)
    assert got == {i: ({**HELD, ELSEWHERE: "In Progress"})[i] for i in asked}
    # The card the door answered `not-found` is read by name; the card it
    # stopped on and the one never asked read as before (DRE-9916).
    assert named_lanes.requests == [[ELSEWHERE]]
    assert linear_states.requests == [["DRE-202", "DRE-203"]]
    # DRE-203 is never asked on its own once DRE-202's ask stops.
    assert cards_asked(door) == [asked, ["DRE-201"], [ELSEWHERE], ["DRE-202"]]
    # Only the answer that sends cards to the door's copy is named: the two
    # `not-found` answers are asked again or read by name (DRE-9929).
    assert [f["reason"] for f in fallbacks] == ["missing-field"]


def test_a_list_longer_than_the_cap_reads_the_whole_list_from_linear(
        monkeypatch, capsys, linear_states, named_lanes):
    """Past `STATES_ONE_BY_ONE_MAX` cards one Linear request is cheaper than a
    door request per card, inside the sweep's 75 s of reading: the list is
    read whole from Linear, as before DRE-9769, and no card is asked alone."""
    held = {**HELD, "DRE-206": "Done", "DRE-207": "Queued"}
    linear_states.lanes.update(held)
    asked = list(held) + [ELSEWHERE]
    assert len(asked) == proof_overdue.STATES_ONE_BY_ONE_MAX + 2
    got, door, lines, fallbacks = _states(monkeypatch, capsys, held, asked)
    assert got == {**held, ELSEWHERE: "In Progress"}
    assert linear_states.requests == [asked]
    assert named_lanes.requests == []
    assert cards_asked(door) == [asked]
    assert "proof-overdue-state" not in [line["decision"] for line in lines]
    assert fallbacks == [{"read": "cards", "reason": "not-found"}]


def test_a_list_one_past_the_cap_is_not_asked_card_by_card(
        monkeypatch, capsys, linear_states, named_lanes):
    held = {**HELD, "DRE-206": "Done"}
    linear_states.lanes.update(held)
    asked = list(held) + [ELSEWHERE]
    assert len(asked) == proof_overdue.STATES_ONE_BY_ONE_MAX + 1
    got, door, lines, fallbacks = _states(monkeypatch, capsys, held, asked)
    assert got == {**held, ELSEWHERE: "In Progress"}
    assert linear_states.requests == [asked]
    assert named_lanes.requests == []
    assert cards_asked(door) == [asked]


# --------------------------------------------------------------------------- #
# another repository's cards are read by name (DRE-9916)                       #
# --------------------------------------------------------------------------- #

#: The reading DRE-9825's run found: in Reconcile run 47926682788 proof card
#: DRE-8357's states read named cards the door answered `not-found` — they
#: belong to other repositories (DRE-8336 is portico's), and the door answers
#: a card only at this repo's scope. One card of this repo it serves, two of
#: another's it does not.
HERE = {"DRE-8357": "In Progress"}
THERE = {"DRE-8336": "Done", "DRE-8338": "In Review"}


class CardsDoor:
    """`bureau_read.cards`, faked as the door answered in that reading: a
    list naming any card it does not hold is `not-found`, and so is that card
    asked alone; a list of cards it holds is served. Every ask is recorded."""

    def __init__(self, held: dict):
        self.held = held
        self.asked: list[list] = []
        #: Each ask's `not_found_named` (DRE-9929).
        self.named: list[bool] = []

    def __call__(self, ids, *, max_age, comments=50, relations=True, relations_max_age=None,
                 not_found_named=True):
        ids = list(ids)
        self.asked.append(ids)
        self.named.append(not_found_named)
        if any(i not in self.held for i in ids):
            raise bureau_read.ReadUnknown("not-found", "/cards: 404", status=404)
        return bureau_read.DoorRead(
            nodes=[fakes.card(i, self.held[i], labels=(f"repo:{SLUG}",)) for i in ids],
            age_seconds=3)


class NamedLinear:
    """`linear_ops.gql` and `gql_paged`, answering a read of cards by number
    from `lanes`, each request recorded with the numbers it names."""

    def __init__(self, lanes: dict):
        self.lanes = lanes
        self.requests: list[list] = []

    def gql(self, query, variables=None, **_):
        numbers = [int(n) for n in (variables or {}).get("numbers") or ()]
        self.requests.append(numbers)
        nodes = [{"identifier": i, "state": {"name": lane}} for i, lane in self.lanes.items()
                 if int(i.split("-")[1]) in numbers]
        return {"issues": {"nodes": nodes,
                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}

    def gql_paged(self, query, variables=None, **_):
        return self.gql(query, variables)["issues"]["nodes"]


def _copies(monkeypatch) -> list:
    """Every `door_reads.linear_*` copy, recorded and answering nothing."""
    import door_reads
    called: list = []
    for name in [n for n in dir(door_reads) if n.startswith("linear_")]:
        if callable(getattr(door_reads, name)):
            monkeypatch.setattr(door_reads, name,
                                lambda *a, _name=name, **k: called.append(_name) or [])
    return called


def test_another_repos_cards_the_door_answers_not_found_are_read_by_name(
        monkeypatch, capsys):
    """The reading's cause, driven: the list is `not-found`, the one card of
    this repo is served on its own ask, the two of another repo are
    `not-found` one by one — and those two, and only those, are read through
    `_linear_named_lanes`, with no `door_reads.linear_*` copy and no
    `read-fallback:` line of the states read's own. The client still names
    each `not-found` answer it raises, as the tests above pin with the door
    on 127.0.0.1; this fake stands in for the client, so every line here is
    the states read's."""
    monkeypatch.setenv("BUREAU_READ", "on")
    door = CardsDoor(HERE)
    monkeypatch.setattr(bureau_read, "cards", door)
    linear = NamedLinear({**HERE, **THERE})
    monkeypatch.setattr(linear_ops, "gql", linear.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", linear.gql_paged)
    copies = _copies(monkeypatch)
    real = proof_overdue._linear_named_lanes
    named: list = []
    monkeypatch.setattr(proof_overdue, "_linear_named_lanes",
                        lambda ids: named.append(list(ids)) or real(ids))
    asked = ["DRE-8357", "DRE-8336", "DRE-8338"]
    capsys.readouterr()

    got = proof_overdue.DoorReads().states(asked)

    printed = capsys.readouterr()
    text = printed.out + printed.err
    assert got == {**HERE, **THERE}
    # The list, then each card alone: the served card's lane is the door's.
    assert door.asked == [asked, ["DRE-8357"], ["DRE-8336"], ["DRE-8338"]]
    # No ask here names its `not-found` as a fallback (DRE-9929).
    assert door.named == [False] * 4
    assert named == [["DRE-8336", "DRE-8338"]]
    # One Linear request, naming the two cards and not the served one.
    assert linear.requests == [[8336, 8338]]
    assert copies == []
    assert [line for line in text.splitlines() if line.startswith("read-fallback:")] == []
    assert bureau_read.fallbacks() == []
    assert [(line["decision"], line["verdict"], line["reason"]) for line in door_lines(text)] == [
        ("proof-overdue-states", "UNKNOWN", "not-found"),
        ("proof-overdue-state", "FRESH", "-"),
        ("proof-overdue-state", "UNKNOWN", "not-found"),
        ("proof-overdue-state", "UNKNOWN", "not-found")]


def test_the_reading_through_the_door_on_localhost_prints_no_fallback_line(
        monkeypatch, capsys):
    """DRE-9929: the same reading driven through the real client against the
    fake door on 127.0.0.1. The list comes back `not-found`, the card of this
    repo is served on its own ask, and the two of another repo come back
    `not-found` one by one. Those two are read by name through
    `_linear_named_lanes`, so no answer here fell back to the door's Linear
    copy, and the client names none: no `read-fallback:` line, and
    `bureau_read.fallbacks()` empty."""
    linear = NamedLinear({**HERE, **THERE})
    monkeypatch.setattr(linear_ops, "gql", linear.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", linear.gql_paged)
    copies = _copies(monkeypatch)
    real = proof_overdue._linear_named_lanes
    named: list = []
    monkeypatch.setattr(proof_overdue, "_linear_named_lanes",
                        lambda ids: named.append(list(ids)) or real(ids))
    asked = ["DRE-8357", "DRE-8336", "DRE-8338"]
    world = [fakes.card(i, lane, labels=(f"repo:{SLUG}",)) for i, lane in HERE.items()]
    with door_at(monkeypatch, *world) as door:
        capsys.readouterr()
        got = proof_overdue.DoorReads().states(asked)
        assert bureau_read.enabled()
    printed = capsys.readouterr()
    text = printed.out + printed.err
    assert got == {**HERE, **THERE}
    assert cards_asked(door) == [asked, ["DRE-8357"], ["DRE-8336"], ["DRE-8338"]]
    assert named == [["DRE-8336", "DRE-8338"]]
    assert linear.requests == [[8336, 8338]]
    assert copies == []
    assert [line for line in text.splitlines() if line.startswith("read-fallback:")] == []
    assert bureau_read.fallbacks() == []
    assert [(line["decision"], line["verdict"], line["reason"]) for line in door_lines(text)] == [
        ("proof-overdue-states", "UNKNOWN", "not-found"),
        ("proof-overdue-state", "FRESH", "-"),
        ("proof-overdue-state", "UNKNOWN", "not-found"),
        ("proof-overdue-state", "UNKNOWN", "not-found")]
    # Each `not-found` is still counted UNKNOWN: three of them, one served.
    assert "served 1 unknown 3 " in bureau_read.exit_line()


def test_a_list_past_the_cap_answered_not_found_keeps_its_one_line(
        monkeypatch, capsys, linear_states, named_lanes):
    """A list longer than `STATES_ONE_BY_ONE_MAX` answered `not-found` reads
    whole through `LinearReads.states`, the door's copy, so the client still
    names it — once (DRE-9929)."""
    held = {**HELD, "DRE-206": "Done"}
    linear_states.lanes.update(held)
    asked = list(held) + [ELSEWHERE]
    assert len(asked) == proof_overdue.STATES_ONE_BY_ONE_MAX + 1
    got, door, lines, fallbacks = _states(monkeypatch, capsys, held, asked)
    assert got == {**held, ELSEWHERE: "In Progress"}
    assert linear_states.requests == [asked]
    assert fallbacks == [{"read": "cards", "reason": "not-found"}]
    assert [(read, reason) for _, read, reason in bureau_read.fallbacks()] == [
        ("cards", "not-found")]


@pytest.mark.parametrize("reason", ["stale", "missing-field"])
def test_a_short_list_answered_any_other_reason_is_still_named(
        monkeypatch, capsys, linear_states, named_lanes, reason):
    """Only `not-found` goes unnamed on a list of up to
    `STATES_ONE_BY_ONE_MAX` cards: a `stale` or `missing-field` answer reads
    the list through the door's copy, and the client names it (DRE-9929)."""
    asked = ["DRE-201", "DRE-202"]
    got, door, lines, fallbacks = _states(monkeypatch, capsys, HELD, asked,
                                          route=lambda door: door.unknown(reason))
    assert got == {i: HELD[i] for i in asked}
    assert linear_states.requests == [asked]
    assert named_lanes.requests == []
    assert fallbacks == [{"read": "cards", "reason": reason}]
    assert [(read, why) for _, read, why in bureau_read.fallbacks()] == [("cards", reason)]


def test_the_named_lanes_are_linears_own_read_batched_as_the_states_read_is(monkeypatch):
    """`_linear_named_lanes` reads Linear itself, a request per
    `proof_dispatch.LANE_RELATIONS_CARDS` cards, and answers identifier →
    lane, as `states` does; it is a kept row's read, with no docstring
    reason of its own (DRE-9915)."""
    import proof_dispatch
    step = proof_dispatch.LANE_RELATIONS_CARDS
    lanes = {f"DRE-{1000 + n}": ("Done" if n % 2 else "Queued") for n in range(step + 1)}
    linear = NamedLinear(lanes)
    monkeypatch.setattr(linear_ops, "gql", linear.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", linear.gql_paged)
    copies = _copies(monkeypatch)

    got = proof_overdue._linear_named_lanes(list(lanes))

    assert got == lanes
    assert [len(numbers) for numbers in linear.requests] == [step, 1]
    assert copies == []
    assert "It stays on Linear (DRE-8898):" not in (proof_overdue._linear_named_lanes.__doc__ or "")
    assert proof_overdue._linear_named_lanes([]) == {}
    assert len(linear.requests) == 2


def test_a_card_the_proofs_board_holds_is_asked_of_neither_the_door_nor_linear(
        monkeypatch, capsys, linear, linear_states, named_lanes):
    """The board the sweep read for its proofs holds this repo's cards in the
    door's lanes with their lanes: such a card takes that lane and is not
    asked again — of the door or of `_linear_named_lanes`."""
    on_board = fakes.card("DRE-202", "In Progress", labels=(f"repo:{SLUG}",))
    with door_at(monkeypatch, ran("DRE-101"), on_board) as door:
        reads = proof_overdue.DoorReads()
        assert reads.proofs(SLUG) == ["DRE-101"]
        before = len(cards_asked(door))

        assert reads.states(["DRE-202"]) == {"DRE-202": "In Progress"}
        assert len(cards_asked(door)) == before
        got = reads.states(["DRE-202", ELSEWHERE])
    assert got == {"DRE-202": "In Progress", ELSEWHERE: "In Progress"}
    # Only the card the board does not hold is named to the door, and it alone
    # is read by name once the door answers it `not-found`.
    assert cards_asked(door)[before:] == [[ELSEWHERE]]
    assert named_lanes.requests == [[ELSEWHERE]]
    assert linear_states.requests == []
