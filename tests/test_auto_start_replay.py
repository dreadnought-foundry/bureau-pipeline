"""RED-first: the read-only replay of the automatic epic start (DRE-9952).

`scripts/auto_start_replay.py` replays the automatic start over the CEO's past
epic approvals in a stated window: one approval per planning attempt, read off
each epic's lane history; the start's own decision (`auto_start.decide`) asked
at each approval's time T with the inputs as of T; and one result comment on
the parent, posted once per fingerprint. It moves no card, changes no label,
and posts nothing else.

Every Linear read here is answered by a fake `linear_ops.gql` /
`linear_ops.gql_paged`, so `door_reads`' own Linear copies run as they do in
production; nothing reaches Linear.

Run: cd bureau-pipeline && python3 -m pytest tests/test_auto_start_replay.py -v
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import admission  # noqa: E402
import auto_start  # noqa: E402
import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import epic_cap  # noqa: E402
import epic_initiative  # noqa: E402
import green_light_reply  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import pipeline_act  # noqa: E402
import plan_critic  # noqa: E402

import auto_start_replay as replay  # noqa: E402

ME = "user-pipeline"
OTHER = "user-someone"
CEO = "user-ceo"
POST_ON = "DRE-9938"

#: The window's first moment, 2026-10-25 00:00 PT (PDT, UTC-7).
WINDOW_OPENS = "2026-10-25T07:00:00.000Z"
#: DRE-100's approval: 2026-11-02 10:00 PT (PST, UTC-8), in the burst.
T1 = "2026-11-02T18:00:00.000Z"
T1_PT = "2026-11-02 10:00 PT"

DRAFTS = [
    {"initiative": "Work never waits on a person", "status": "draft", "epics": 2,
     "cards_per_epic": 12, "repos": ["bureau-pipeline", "agent-bureau"], "ends": "standing",
     "kept_acts": []},
    {"initiative": "DeltaSolv MVP", "status": "draft", "epics": 2, "cards_per_epic": 12,
     "repos": ["deltasolv", "foundry"], "ends": "2026-12-31", "kept_acts": []},
    {"initiative": "Forge", "status": "draft", "epics": 1, "cards_per_epic": 12,
     "repos": ["agent-bureau", "bureau-pipeline", "foundry", "portico"], "ends": "2026-12-31",
     "kept_acts": []},
    {"initiative": "Loops", "status": "draft", "epics": 1, "cards_per_epic": 12,
     "repos": ["agent-bureau"], "ends": "standing", "kept_acts": []},
]

DSM = "DeltaSolv MVP"
UIUX = "UI/UX Standard Parts Refactor"
INITIATIVES = {DSM: "init-dsm", UIUX: "init-uiux", "Forge": "init-forge"}


# --------------------------------------------------------------------------- #
# the fixture board                                                            #
# --------------------------------------------------------------------------- #

def record(ident, title, state, created, *, parent=None, labels=(), completed=None,
           canceled=None, kids=False) -> dict:
    """One card as `admission.read_between` returns it."""
    return {"identifier": ident, "title": title, "createdAt": created,
            "completedAt": completed, "canceledAt": canceled, "state": {"name": state},
            "labels": {"nodes": [{"name": n} for n in labels]},
            "parent": {"identifier": parent} if parent else None,
            "children": {"nodes": [{"id": f"kid-of-{ident}"}] if kids else []}}


def move(at, to, frm=None) -> dict:
    """One Linear history entry that moved a lane."""
    return {"createdAt": at, "toState": {"name": to} if to else None,
            "fromState": {"name": frm} if frm else None}


def other_entry(at) -> dict:
    """A history entry that moved no lane (a label, a priority)."""
    return {"createdAt": at, "toState": None, "fromState": None}


def note(body, at, user=ME) -> dict:
    return {"body": body, "createdAt": at, "user": {"id": user} if user else None}


def passed(before="2026-10-20T17:00:00.000Z", user=ME) -> list[dict]:
    """Both critics passed on the epic, newest first."""
    at = datetime.fromisoformat(before.replace("Z", "+00:00"))
    post = at.replace(minute=30).isoformat().replace("+00:00", "Z")
    return [note(plan_critic.marker(plan_critic.STAGE_POST, 1, plan_critic.PASS), post, user),
            note(plan_critic.marker(plan_critic.STAGE_PRE, 1, plan_critic.PASS), before, user)]


def approved_history(at, *, planned="2026-10-19T18:00:00.000Z",
                     lit="2026-10-20T18:00:00.000Z", created="2026-10-01T18:00:00.000Z"):
    """Created, planned, green-lit, then approved at `at` — newest first."""
    return [move(at, "In Progress", "Green Light"), move(lit, "Green Light", "Planning"),
            move(planned, "Planning", "Intake"), move(created, "Intake")]


class Board:
    """A fake Linear answering exactly the reads the replay makes."""

    def __init__(self):
        self.records: list[dict] = []
        self.history: dict[str, tuple[list, bool]] = {}
        self.cards: dict[str, dict] = {}
        self.children: dict[str, list] = {}
        self.projects: dict[str, str | None] = {}
        #: The console's mandate records, as the read door serves them.
        self.mandates: list[dict] = []
        self.sent: list[str] = []
        self.paged: list[str] = []
        self.writes: list[tuple[str, dict]] = []
        self.viewer = ME
        #: Cards whose thread Linear claims goes on, with no cursor to read it by.
        self.not_whole: set[str] = set()

    # -- building --------------------------------------------------------- #

    def card(self, ident, *, title="", description="", labels=(), state="In Progress",
             comments=()):
        self.cards[ident] = {
            "id": f"uuid-{ident}", "identifier": ident, "title": title,
            "description": description, "createdAt": "2026-10-01T00:00:00.000Z",
            "updatedAt": "2026-12-01T00:00:00.000Z", "priority": 0,
            "state": {"name": state}, "labels": {"nodes": [{"name": n} for n in labels]},
            "parent": None, "children": {"nodes": []}, "comments": list(comments)}
        return self.cards[ident]

    def child(self, parent, ident, *, title, description="Ordinary work.", labels=(), state="Queued"):
        self.children.setdefault(parent, []).append({
            "id": f"uuid-{ident}", "identifier": ident, "title": title,
            "description": description, "createdAt": "2026-10-20T00:00:00.000Z",
            "updatedAt": "2026-12-01T00:00:00.000Z", "priority": 0,
            "state": {"name": state}, "labels": {"nodes": [{"name": n} for n in labels]},
            "parent": {"identifier": parent, "state": {"name": "In Progress"}},
            "children": {"nodes": []},
            "comments": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []},
            "trashed": None})

    def mandate_note(self, initiative, obj, at, cid=None):
        """A mandate record on `initiative`, as `/mandates` serves it: `obj`'s
        limits, signed `at` (DRE-10263). A key `obj` lacks is served null."""
        self.mandates.append({
            "initiative_id": INITIATIVES.get(initiative, f"init-{initiative}"),
            "initiative": obj.get("initiative", initiative),
            **{k: obj.get(k) for k in ("status", "epics", "cards_per_epic", "repos",
                                       "ends", "kept_acts")},
            "by": "the CEO", "at": at,
            "record_id": cid or f"r-{len(self.mandates)}", "carried_from": None})

    @property
    def mandate_records(self) -> list[dict]:
        """The records `mandate.read` groups from `mandates`."""
        return [mandate.record(e) for e in self.mandates]

    def door_mandates(self):
        """`bureau_read.mandates()`: the door's whole answer, never Linear."""
        return {"schema": bureau_read.SCHEMA, "read_at": "2026-12-13T00:00:00Z",
                "mandates": json.loads(json.dumps(self.mandates))}

    # -- answering --------------------------------------------------------- #

    def gql(self, query, variables=None, **_kw):
        variables = dict(variables or {})
        self.sent.append(query)
        text = query.strip()
        if text.startswith("mutation"):
            self.writes.append((query, variables))
            if "commentCreate" in query:
                return self._comment(variables["input"])
            raise AssertionError(f"the replay made a write that is not its comment: {query}")
        if "viewer" in query and "issue" not in query:
            return {"viewer": {"id": self.viewer}}
        if "history(" in query:
            return self._history(variables)
        if "EpicInitiatives" in query:
            return self._initiatives(variables)
        if re.search(r"children\(first:\s*\d+,\s*after:", query):
            return self._children(variables)
        if "number: {in: $numbers}" in query:
            return self._cards(query, variables)
        raise AssertionError(f"an unexpected Linear read: {query[:200]}")

    def gql_paged(self, query, variables=None, *, connection="issues"):
        self.paged.append(query)
        if "completedAt" in query:
            return [json.loads(json.dumps(r)) for r in self.records]
        raise AssertionError(f"an unexpected paged Linear read: {query[:200]}")

    def _ident(self, number) -> str:
        return f"DRE-{int(number)}"

    def _cards(self, query, variables):
        nodes = []
        for number in variables["numbers"]:
            card = self.cards.get(self._ident(number))
            if card is None:
                continue
            shaped = {k: v for k, v in card.items() if k != "comments"}
            thread = sorted(card["comments"], key=lambda c: c["createdAt"], reverse=True)
            more = self._ident(number) in self.not_whole
            shaped["comments"] = {"pageInfo": {"hasNextPage": more, "endCursor": None},
                                  "nodes": [dict(c) for c in thread]}
            nodes.append(shaped)
        return {"issues": {"nodes": nodes}}

    def _history(self, variables):
        nodes = []
        for number in variables["numbers"]:
            ident = self._ident(number)
            if ident not in self.history:
                continue
            entries, more = self.history[ident]
            nodes.append({"identifier": ident, "history": {
                "pageInfo": {"hasNextPage": more}, "nodes": [dict(e) for e in entries]}})
        return {"issues": {"nodes": nodes}}

    def _initiatives(self, variables):
        nodes = []
        for number in variables["numbers"]:
            ident = self._ident(number)
            name = self.projects.get(ident)
            project = None
            if name:
                project = {"id": f"proj-{ident}", "name": f"project of {ident}",
                           "initiatives": {"nodes": [{
                               "id": INITIATIVES.get(name, f"init-{name}"), "name": name,
                               "status": "Active", "targetDate": None}]}}
            nodes.append({"identifier": ident, "project": project})
        return {"issues": {"nodes": nodes}}

    def _children(self, variables):
        ident = variables["id"]
        kids = [dict(k) for k in self.children.get(ident, [])]
        return {"issue": {"children": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                       "nodes": kids}}}

    def _comment(self, given):
        card = next(c for c in self.cards.values() if c["id"] == given["issueId"])
        stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        card["comments"].append(note(given["body"], stamp.replace("+00:00", "Z"), self.viewer))
        return {"commentCreate": {"success": True}}

    # -- reading back ----------------------------------------------------- #

    def posted(self) -> list[str]:
        return [v["input"]["body"] for q, v in self.writes if "commentCreate" in q]


def base_board() -> Board:
    """One approval in the window (DRE-100), and four other epics that make
    up the fleet at its time T1."""
    b = Board()
    b.records = [
        record("DRE-100", "[EPIC] Alpha", "In Progress", "2026-10-01T18:00:00.000Z", kids=True),
        record("DRE-101", "Build alpha", "Queued", "2026-10-20T18:00:00.000Z",
               parent="DRE-100", labels=("repo:foundry",)),
        # in motion at T1, under no initiative
        record("DRE-200", "[EPIC] Beta", "In Progress", "2026-10-01T18:00:00.000Z", kids=True),
        record("DRE-201", "Build beta", "In Progress", "2026-10-05T18:00:00.000Z",
               parent="DRE-200"),
        # in motion at T1, under an initiative with no mandate and no draft
        record("DRE-300", "[EPIC] Gamma", "In Progress", "2026-10-01T18:00:00.000Z", kids=True),
        record("DRE-301", "Build gamma", "Queued", "2026-10-05T18:00:00.000Z",
               parent="DRE-300"),
        # In Progress at T1 with only a proof and a person-marked card open
        record("DRE-400", "[EPIC] Delta", "In Progress", "2026-10-01T18:00:00.000Z", kids=True),
        record("DRE-401", "PROOF: delta works", "Queued", "2026-10-05T18:00:00.000Z",
               parent="DRE-400"),
        record("DRE-402", "Open the account", "Hand-work", "2026-10-05T18:00:00.000Z",
               parent="DRE-400", labels=("no-code",)),
        # entered In Progress after T1 (and after the window)
        record("DRE-500", "[EPIC] Epsilon", "In Progress", "2026-10-01T18:00:00.000Z", kids=True),
        record("DRE-501", "Build epsilon", "Queued", "2026-10-05T18:00:00.000Z",
               parent="DRE-500"),
    ]
    b.history["DRE-100"] = (approved_history(T1), False)
    b.history["DRE-200"] = (approved_history("2026-10-10T18:00:00.000Z",
                                             planned="2026-10-02T18:00:00.000Z",
                                             lit="2026-10-09T18:00:00.000Z"), False)
    b.history["DRE-300"] = (approved_history("2026-10-12T18:00:00.000Z",
                                             planned="2026-10-02T18:00:00.000Z",
                                             lit="2026-10-09T18:00:00.000Z"), False)
    b.history["DRE-400"] = (approved_history("2026-10-12T18:00:00.000Z",
                                             planned="2026-10-02T18:00:00.000Z",
                                             lit="2026-10-09T18:00:00.000Z"), False)
    b.history["DRE-500"] = (approved_history("2026-11-20T18:00:00.000Z",
                                             planned="2026-10-02T18:00:00.000Z",
                                             lit="2026-10-15T18:00:00.000Z"), False)
    b.card("DRE-100", title="[EPIC] Alpha", description="Alpha, built in foundry.",
           labels=("repo:foundry",), comments=passed())
    b.child("DRE-100", "DRE-101", title="Build alpha", labels=("repo:foundry",))
    b.card(POST_ON, title="[EPIC] The automatic start", comments=[])
    b.projects.update({"DRE-100": DSM, "DRE-300": UIUX})
    return b


def write_config(path: Path, *, caps=(70,), drafts=None, window=None) -> Path:
    path.write_text(json.dumps({
        "window": window or {"from": "2026-10-25", "to": "2026-11-14",
                             "zone": "America/Los_Angeles"},
        "post_on": POST_ON,
        "candidate_caps": list(caps),
        "drafts": DRAFTS if drafts is None else drafts,
    }), encoding="utf-8")
    return path


class Calls:
    """Counts the calls made to a patched function, and keeps their args."""

    def __init__(self, real):
        self.real = real
        self.calls: list[tuple] = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.real(*args, **kwargs)

    @property
    def count(self) -> int:
        return len(self.calls)


@pytest.fixture
def board(monkeypatch, tmp_path):
    b = base_board()
    monkeypatch.setattr(linear_ops, "gql", b.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", b.gql_paged)
    monkeypatch.setattr(bureau_read, "mandates", b.door_mandates)
    # The console's owner rule is the signature (DRE-10263): the replay never
    # reads the CEO's Linear ids.
    monkeypatch.setattr(green_light_reply, "ceo_user_ids",
                        lambda *a, **k: pytest.fail("the replay read the CEO ids"))
    viewer = Calls(lambda: b.viewer)
    monkeypatch.setattr(linear_ops, "viewer_id", viewer)
    b.viewer_calls = viewer
    monkeypatch.setenv("BUREAU_READ", "off")
    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    monkeypatch.setattr(replay, "CONFIG_PATH", str(write_config(tmp_path / "replay.json")))
    b.tmp = tmp_path
    return b


def run(b: Board, capsys, name="body.md") -> tuple[int, str | None, str]:
    """`run --out`, then the body it wrote (None when it wrote none) and stdout."""
    out = b.tmp / name
    if out.exists():
        out.unlink()
    code = replay.main(["run", "--out", str(out)])
    printed = capsys.readouterr().out
    return code, (out.read_text(encoding="utf-8") if out.exists() else None), printed


def post(b: Board, capsys, name="body.md") -> tuple[int, str]:
    code = replay.main(["post", "--body", str(b.tmp / name)])
    return code, capsys.readouterr().out


def rows(body: str) -> list[list[str]]:
    """The table's data rows, each cell stripped."""
    out = []
    for line in body.splitlines():
        if line.startswith("| ") and not line.startswith("| Epic") and not line.startswith("|--") \
                and not line.startswith("| --"):
            out.append([c.strip() for c in line.strip().strip("|").split("|")])
    return out


def line_of(body: str, opens: str) -> str:
    found = [ln for ln in body.splitlines() if ln.startswith(opens)]
    assert found, f"no line opening {opens!r} in:\n{body}"
    return found[0]


def spy_decide(monkeypatch) -> Calls:
    spy = Calls(auto_start.decide)
    monkeypatch.setattr(auto_start, "decide", spy)
    return spy


# --------------------------------------------------------------------------- #
# approvals: one per planning attempt                                          #
# --------------------------------------------------------------------------- #

def test_one_approval_per_attempt_inside_the_window_and_the_count_read(board, capsys):
    # DRE-600: approved BEFORE the window, queued back and pressed again
    # inside it — its attempt's oldest entry is outside, so nothing counts.
    board.records.append(record("DRE-600", "[EPIC] Zeta", "In Progress",
                                "2026-10-01T18:00:00.000Z", kids=True))
    board.history["DRE-600"] = ([
        move("2026-11-03T18:00:00.000Z", "In Progress", "Green Light"),
        move("2026-10-28T18:00:00.000Z", "Green Light", "In Progress"),
        move("2026-10-20T18:00:00.000Z", "In Progress", "Green Light"),
        move("2026-10-19T18:00:00.000Z", "Green Light", "Planning"),
        move("2026-10-18T18:00:00.000Z", "Planning"),
    ], False)
    code, body, printed = run(board, capsys)
    assert code == 0
    first = body.splitlines()[0]
    assert first.startswith("🔁 auto-start-replay: window 2026-10-25 to 2026-11-14 PT · read 1 approvals · fingerprint ")
    assert [r[0] for r in rows(body)] == ["DRE-100"]
    assert rows(body)[0][1] == T1_PT
    approvals = [ln for ln in printed.splitlines() if ln.startswith("auto-start-replay: DRE-")]
    assert len(approvals) == 1 and "DRE-100" in approvals[0]
    assert all(ln.startswith("auto-start-replay:") for ln in printed.splitlines() if ln)


def test_an_in_progress_entry_not_from_green_light_is_no_approval(board, capsys):
    board.history["DRE-100"] = ([move(T1, "In Progress", "Queued")]
                                + approved_history(T1)[1:], False)
    _, body, _ = run(board, capsys)
    assert "read 0 approvals" in body.splitlines()[0]
    assert rows(body) == []


def test_a_second_press_in_one_attempt_is_one_approval_dated_at_the_first(board, capsys):
    board.history["DRE-100"] = ([
        move("2026-11-05T18:00:00.000Z", "In Progress", "Green Light"),  # pressed again
        move("2026-11-03T18:00:00.000Z", "Green Light", "In Progress"),  # queued back
    ] + approved_history(T1), False)
    _, body, _ = run(board, capsys)
    assert [(r[0], r[1]) for r in rows(body)] == [("DRE-100", T1_PT)]


def test_an_epic_sent_back_to_planning_and_approved_again_is_approved_anew(board, capsys):
    board.history["DRE-100"] = ([
        move("2026-11-10T18:00:00.000Z", "In Progress", "Green Light"),
        move("2026-11-09T18:00:00.000Z", "Green Light", "Planning"),
        move("2026-11-08T18:00:00.000Z", "Planning", "In Progress"),
    ] + approved_history(T1), False)
    _, body, _ = run(board, capsys)
    assert [(r[0], r[1]) for r in rows(body)] == [
        ("DRE-100", T1_PT), ("DRE-100", "2026-11-10 10:00 PT")]
    assert "read 2 approvals" in body.splitlines()[0]


HISTORIES = {
    "plain": approved_history(T1),
    "second press": [move("2026-11-05T18:00:00.000Z", "In Progress", "Green Light"),
                     move("2026-11-03T18:00:00.000Z", "Green Light", "In Progress")]
    + approved_history(T1),
    "re-planned": [move("2026-11-10T18:00:00.000Z", "In Progress", "Green Light"),
                   move("2026-11-09T18:00:00.000Z", "Green Light", "Planning"),
                   move("2026-11-08T18:00:00.000Z", "Planning", "In Progress")]
    + approved_history(T1),
    "never planned": [move("2026-11-04T18:00:00.000Z", "In Progress", "Green Light"),
                      move("2026-11-01T18:00:00.000Z", "Green Light", "Intake")],
    "re-planned, not approved again": [
        move("2026-11-09T18:00:00.000Z", "Green Light", "Planning"),
        move("2026-11-08T18:00:00.000Z", "Planning", "In Progress")] + approved_history(T1),
}


@pytest.mark.parametrize("name", sorted(HISTORIES))
def test_the_newest_attempts_entry_is_the_caps_own_approval_entry(name):
    moves = HISTORIES[name]
    entries = replay.attempt_entries(moves)
    newest = entries[-1]["createdAt"] if entries and entries[-1] else None
    assert newest == epic_cap._approval_entry({"history": {"nodes": moves}})


# --------------------------------------------------------------------------- #
# the sweep's own start, as a guard                                            #
# --------------------------------------------------------------------------- #

def _started(at=T1, user=ME, body=None):
    return note(body or epic_cap.started_receipt(1, 3, 15), at, user)


def test_a_pipeline_epic_started_receipt_within_a_minute_counts_no_approval(board, capsys):
    board.cards["DRE-100"]["comments"].append(_started("2026-11-02T18:00:40.000Z"))
    _, body, _ = run(board, capsys)
    assert rows(body) == []
    assert "read 0 approvals" in body.splitlines()[0]


def test_the_same_receipt_written_by_another_user_is_counted(board, capsys):
    board.cards["DRE-100"]["comments"].append(_started("2026-11-02T18:00:40.000Z", user=OTHER))
    _, body, _ = run(board, capsys)
    assert [r[0] for r in rows(body)] == ["DRE-100"]


def test_a_comment_with_only_the_acts_name_leaves_nothing_out(board, capsys):
    board.cards["DRE-100"]["comments"].append(
        note(f"{epic_cap.STARTED_ACT} — the queue started it", "2026-11-02T18:00:20.000Z"))
    _, body, _ = run(board, capsys)
    assert [r[0] for r in rows(body)] == ["DRE-100"]


def test_a_receipt_more_than_a_minute_away_leaves_the_approval(board, capsys):
    board.cards["DRE-100"]["comments"].append(_started("2026-11-02T18:05:00.000Z"))
    _, body, _ = run(board, capsys)
    assert [r[0] for r in rows(body)] == ["DRE-100"]


def test_the_activate_routes_note_is_never_matched(board, capsys, monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("epic_cap.start_on_record must not be called")

    monkeypatch.setattr(epic_cap, "start_on_record", refuse)
    board.cards["DRE-100"]["comments"].append(
        note(f"{epic_cap.ACTIVATED_NOTE} — the cap said start", "2026-11-02T18:00:30.000Z"))
    _, body, _ = run(board, capsys)
    assert [r[0] for r in rows(body)] == ["DRE-100"]


# --------------------------------------------------------------------------- #
# a history the page cannot show whole                                         #
# --------------------------------------------------------------------------- #

def test_an_attempt_the_page_cannot_show_whole_is_not_counted_and_is_named(board, capsys):
    # The page is whole for the window (it keeps a move before it opens) but
    # says there is more, and keeps no entry into Planning before its In
    # Progress entry inside the window.
    board.history["DRE-100"] = ([
        move(T1, "In Progress", "Green Light"),
        other_entry("2026-10-22T18:00:00.000Z"),
        move("2026-10-21T18:00:00.000Z", "Green Light", "In Progress"),
    ], True)
    _, body, _ = run(board, capsys)
    assert rows(body) == []
    cut = line_of(body, "History cut short:")
    assert "DRE-100 from 2026-10-21 11:00 PT" in cut


def test_a_cut_short_epic_is_named_left_out_of_an_earlier_fleet_and_its_row_marked(board, capsys,
                                                                                 monkeypatch):
    # DRE-200's page stops short of the window: its oldest kept move is on
    # 2026-11-05, after DRE-100's approval, so its lane at T1 is not read.
    board.history["DRE-200"] = ([
        move("2026-11-05T18:00:00.000Z", "In Progress", "Queued"),
        other_entry("2026-11-04T18:00:00.000Z"),
    ], True)
    split = Calls(epic_cap.split)
    monkeypatch.setattr(epic_cap, "split", split)
    _, body, _ = run(board, capsys)
    cut = line_of(body, "History cut short:")
    assert "DRE-200 from 2026-11-05 10:00 PT" in cut
    assert rows(body)[0][0] == "DRE-100 †"
    (_, mandates, by_initiative), _ = split.calls[0]
    assert all("DRE-200" not in ids for ids in by_initiative.values())


def test_a_whole_history_reads_none_on_the_cut_short_line(board, capsys):
    _, body, _ = run(board, capsys)
    assert line_of(body, "History cut short:").startswith("History cut short: none")
    assert rows(body)[0][0] == "DRE-100"


# --------------------------------------------------------------------------- #
# a thread the card read cannot show whole                                     #
# --------------------------------------------------------------------------- #

def test_an_epic_whose_card_is_not_returned_counts_no_approval_and_is_named(board, capsys):
    # Archived: the window's read and its history see it, the card read does not.
    del board.cards["DRE-100"]
    _, body, printed = run(board, capsys)
    assert rows(body) == []
    assert "read 0 approvals" in body.splitlines()[0]
    unread = line_of(body, "Thread not read whole:")
    assert "DRE-100 (card not returned)" in unread
    assert "no approval counted" in unread
    assert "auto-start-replay: DRE-100 approved" not in printed


def test_an_unreturned_card_does_not_defeat_the_sweeps_receipt_guard(board, capsys):
    # Read whole, this board counts no approval: the sweep started DRE-100.
    board.cards["DRE-100"]["comments"].append(_started("2026-11-02T18:00:40.000Z"))
    _, whole, _ = run(board, capsys, name="whole.md")
    assert rows(whole) == []
    del board.cards["DRE-100"]
    _, body, _ = run(board, capsys)
    assert rows(body) == []
    assert "read 0 approvals" in body.splitlines()[0]
    assert "DRE-100" in line_of(body, "Thread not read whole:")


def test_a_thread_not_read_whole_counts_no_approval_and_is_named(board, capsys):
    board.not_whole.add("DRE-100")
    _, body, _ = run(board, capsys)
    assert rows(body) == []
    assert "read 0 approvals" in body.splitlines()[0]
    assert "DRE-100 (thread not whole)" in line_of(body, "Thread not read whole:")


def test_every_thread_read_whole_reads_none(board, capsys):
    _, body, _ = run(board, capsys)
    assert line_of(body, "Thread not read whole:") == "Thread not read whole: none"
    assert [r[0] for r in rows(body)] == ["DRE-100"]


# --------------------------------------------------------------------------- #
# the fleet at T                                                               #
# --------------------------------------------------------------------------- #

def test_the_split_keys_no_initiative_under_none_and_an_unmandated_one_by_name(board, capsys,
                                                                            monkeypatch):
    split = Calls(epic_cap.split)
    monkeypatch.setattr(epic_cap, "split", split)
    run(board, capsys)
    assert split.count == 1
    (cap, mandates, by_initiative), _ = split.calls[0]
    assert cap == epic_cap.load()["cap"]
    assert by_initiative == {None: ["DRE-200"], UIUX: ["DRE-300"]}
    assert UIUX not in mandates and None not in mandates
    every = [i for ids in by_initiative.values() for i in ids]
    assert len(every) == len(set(every))


def test_the_fleet_at_t_is_epic_caps_own_in_motion(board, capsys, monkeypatch):
    spy = Calls(epic_cap.in_motion)
    monkeypatch.setattr(epic_cap, "in_motion", spy)
    run(board, capsys)
    assert spy.count >= 1
    (epics,), _ = spy.calls[0]
    by_id = {e["identifier"]: e for e in epics}
    counted = {e["identifier"] for e in epic_cap.in_motion(list(by_id.values()))}
    # In Progress at T with a buildable child open at T
    assert "DRE-200" in counted
    # In Progress at T, but only a proof and a person-marked card are open
    assert by_id["DRE-400"]["state"]["name"] == "In Progress"
    assert "DRE-400" not in counted
    # entered In Progress after T: at T it was in Green Light
    assert by_id["DRE-500"]["state"]["name"] == "Green Light"
    assert "DRE-500" not in counted
    # the epic being decided is not in the fleet it is decided against
    assert "DRE-100" not in by_id


def test_a_child_closed_by_t_is_done_and_one_open_at_t_keeps_an_open_lane(board, capsys,
                                                                       monkeypatch):
    # DRE-201 was Done before T1: DRE-200 has no buildable child at T1.
    # DRE-301 is Done today but closed after T1: at T1 it was open (Queued).
    for r in board.records:
        if r["identifier"] == "DRE-201":
            r.update(state={"name": "Done"}, completedAt="2026-10-30T18:00:00.000Z")
        if r["identifier"] == "DRE-301":
            r.update(state={"name": "Done"}, completedAt="2026-11-10T18:00:00.000Z")
    spy = Calls(epic_cap.in_motion)
    monkeypatch.setattr(epic_cap, "in_motion", spy)
    run(board, capsys)
    (epics,), _ = spy.calls[0]
    kids = {c["identifier"]: c["state"]["name"]
            for e in epics for c in e["children"]["nodes"]}
    assert kids["DRE-201"] == "Done"
    assert kids["DRE-301"] == "Queued"


# --------------------------------------------------------------------------- #
# the decision's inputs                                                        #
# --------------------------------------------------------------------------- #

def test_decide_is_called_once_per_approval_with_inputs_as_of_its_time(board, capsys, monkeypatch):
    board.history["DRE-100"] = ([
        move("2026-11-10T18:00:00.000Z", "In Progress", "Green Light"),
        move("2026-11-09T18:00:00.000Z", "Green Light", "Planning"),
        move("2026-11-08T18:00:00.000Z", "Planning", "In Progress"),
    ] + approved_history(T1), False)
    board.cards["DRE-100"]["comments"].append(note("a word after T1", "2026-11-04T18:00:00.000Z"))
    # One cap shown, whatever the chosen cap is: two approvals, two calls.
    monkeypatch.setattr(replay, "CONFIG_PATH", str(write_config(
        board.tmp / "one-cap.json", caps=(admission.load()["cap"],))))
    spy = spy_decide(monkeypatch)
    _, body, _ = run(board, capsys)
    assert spy.count == 2
    records = board.records
    for (inputs,), _ in spy.calls:
        assert inputs.identifier == "DRE-100"
    first, second = (c[0][0] for c in spy.calls)
    assert all(r["created_at"] <= T1 for r in first.comments)
    assert any(r["body"] == "a word after T1" for r in second.comments)
    assert first.count == admission.count(records, at=T1)
    assert second.count == admission.count(records, at="2026-11-10T18:00:00.000Z")
    # its outcome is decide's own answer, never one of the replay's
    decisions = [spy.real(c[0][0]) for c in list(spy.calls)]
    assert [r[3] for r in rows(body)] == [
        {"start": "started", "queue": "queued", "ceo": "left for the CEO"}[d.answer]
        for d in decisions]


def test_the_outcome_is_whatever_decide_answers(board, capsys, monkeypatch):
    monkeypatch.setattr(auto_start, "decide", lambda inputs: auto_start.Decision(
        "queue", 5, "admission-room", "a fixed answer"))
    _, body, _ = run(board, capsys)
    assert rows(body)[0][3:5] == ["queued", "5 admission-room"]


def test_critic_records_are_built_with_the_runs_viewer_and_cut_at_t(board, capsys, monkeypatch):
    board.cards["DRE-100"]["comments"] = passed(user=OTHER)
    spy = spy_decide(monkeypatch)
    _, body, _ = run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert inputs.comments and not any(r["authored_by_pipeline"] for r in inputs.comments)
    assert auto_start.decide(inputs).condition == 1
    assert rows(body)[0][3:5] == ["left for the CEO", "1 critics-passed"]
    assert board.viewer_calls.count == 1


def test_a_critic_pass_posted_after_t_is_not_read(board, capsys, monkeypatch):
    board.cards["DRE-100"]["comments"] = passed(before="2026-11-03T17:00:00.000Z")
    spy = spy_decide(monkeypatch)
    run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert inputs.comments == []
    assert auto_start.decide(inputs).condition == 1


def test_the_critics_passed_before_t_reach_decide_as_the_pipelines(board, capsys, monkeypatch):
    spy = spy_decide(monkeypatch)
    _, body, _ = run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert inputs.comments == auto_start.comment_records(passed(), ME)
    assert rows(body)[0][3:5] == ["started", "0 all-five"]


def test_a_childs_description_naming_a_kept_act_decides_at_condition_4(board, capsys, monkeypatch):
    board.children["DRE-100"][0]["description"] = (
        "Set the deploy key.\n\n**Kept act:** github-secrets — the CEO sets it.")
    spy = spy_decide(monkeypatch)
    kids = Calls(door_reads.children)
    monkeypatch.setattr(door_reads, "children", kids)
    _, body, _ = run(board, capsys)
    assert kids.calls == [(("DRE-100",), {"max_age": epic_cap.EPIC_MAX_AGE, "scope": "fleet"})]
    (inputs,), _ = spy.calls[0]
    assert [c.identifier for c in inputs.children] == ["DRE-101"]
    assert "github-secrets" in inputs.children[0].description
    assert rows(body)[0][3:5] == ["left for the CEO", "4 no-kept-act"]


# --------------------------------------------------------------------------- #
# a confirmed P0 or P1 bug (DRE-10068)                                         #
# --------------------------------------------------------------------------- #

BUGS = "bureau-pipeline · Bugs and defects"


def _bug_level_receipt(level, at, user=ME) -> dict:
    return note(f"🐞 bug-level: {level} · confirmed by the critic · run "
                "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/1",
                at, user)


def _as_bug(b: Board, level="P0", *, receipt_at="2026-10-30T18:00:00.000Z") -> None:
    """DRE-100 as a Bug epic in bureau-pipeline at `bug-level:<level>`, its
    level confirmed by the pipeline's receipt at `receipt_at`."""
    b.cards["DRE-100"]["labels"] = {"nodes": [{"name": n} for n in (
        "Bug", "repo:bureau-pipeline", f"bug-level:{level}")]}
    b.cards["DRE-100"]["comments"].append(_bug_level_receipt(level, receipt_at))


def test_a_confirmed_p0_bug_is_replayed_under_its_standing_initiative_with_its_level(
        board, capsys, monkeypatch):
    """The replay hands `decide` what the sweep's shadow hands it: the bug's
    project's standing Bugs and defects initiative and mandate, and its
    confirmed level — so it reports the skip the live rule makes."""
    _as_bug(board)
    spy = spy_decide(monkeypatch)
    _, body, printed = run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert inputs.bug_level == "P0"
    assert inputs.initiative.name == BUGS
    assert inputs.mandate.initiative == BUGS and inputs.mandate.standing
    assert BUGS in inputs.split.epics
    assert rows(body)[0][2:5] == [BUGS, "started", f"0 {auto_start.BUG_SKIP}"]
    assert "would start — confirmed bug, limits skipped: P0 bug" in printed


def test_a_level_confirmed_after_t_is_not_credited_at_t(board, capsys, monkeypatch):
    """The receipt is read as of the approval: one posted after T gives no
    level, and the bug is decided by all five, its child in foundry outside
    the standing mandate's repos."""
    _as_bug(board, receipt_at="2026-11-04T18:00:00.000Z")
    spy = spy_decide(monkeypatch)
    _, body, _ = run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert inputs.bug_level is None
    assert inputs.initiative.name == BUGS
    assert rows(body)[0][3:5] == ["left for the CEO", "3 fits-mandate"]


def test_a_p2_bug_is_decided_by_all_five_under_its_standing_initiative(board, capsys, monkeypatch):
    _as_bug(board, "P2")
    spy = spy_decide(monkeypatch)
    _, body, _ = run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert inputs.bug_level == "P2"
    assert rows(body)[0][3:5] == ["left for the CEO", "3 fits-mandate"]


def test_every_inputs_call_site_passes_every_field():
    """`auto_start.Inputs` is built by the sweep's shadow and by this replay.
    Each passes every field by name, so a field added to it — one that can
    change a decision — is never left at its default in one of them."""
    import dataclasses  # noqa: PLC0415

    fields = {f.name for f in dataclasses.fields(auto_start.Inputs)}
    sites = {}
    for path in sorted((ROOT / "scripts").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "Inputs"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "auto_start"):
                sites[f"{path.name}:{node.lineno}"] = {k.arg for k in node.keywords}
    assert {site.split(":")[0] for site in sites} == {"reconcile.py", "auto_start_replay.py"}
    for site, passed_ in sites.items():
        assert fields - passed_ == set(), f"{site} leaves {sorted(fields - passed_)} at default"


def test_reads_are_made_once_and_the_window_is_read_between(board, capsys, monkeypatch):
    # DRE-700 is a person-step open at T1 and completed after the window.
    board.records.append(record("DRE-700", "Sign the contract", "Done",
                                "2026-10-01T18:00:00.000Z", labels=("no-code",),
                                completed="2026-11-20T18:00:00.000Z"))

    def refuse():
        raise AssertionError("admission.read holds only today's cards")

    monkeypatch.setattr(admission, "read", refuse)
    between = Calls(admission.read_between)
    initiatives = Calls(epic_initiative.read)
    mandates = Calls(mandate.read)
    monkeypatch.setattr(admission, "read_between", between)
    monkeypatch.setattr(epic_initiative, "read", initiatives)
    monkeypatch.setattr(mandate, "read", mandates)
    spy = spy_decide(monkeypatch)
    run(board, capsys)
    assert between.count == 1 and initiatives.count == 1 and mandates.count == 1
    assert board.viewer_calls.count == 1
    assert mandates.calls[0] == ((), {})
    (inputs,), _ = spy.calls[0]
    without = admission.count([r for r in board.records if r["identifier"] != "DRE-700"], at=T1)
    assert inputs.count.person_steps == without.person_steps + 1
    (start, end), _ = between.calls[0]
    assert admission._when(start) == admission._when(WINDOW_OPENS)
    assert admission._when(end) < admission._when("2026-11-15T08:00:00.000Z")
    assert admission._when(end) >= admission._when("2026-11-15T07:59:59.000Z")


# --------------------------------------------------------------------------- #
# mandates                                                                     #
# --------------------------------------------------------------------------- #

def _signed(name, **over):
    obj = next(dict(d) for d in DRAFTS if d["initiative"] == name)
    obj.update(status="signed", **over)
    return obj


def test_a_signed_live_mandate_is_used_over_its_draft(board, capsys, monkeypatch):
    board.mandate_note(DSM, _signed(DSM, cards_per_epic=5), "2026-12-10T17:30:00.000Z")
    spy = spy_decide(monkeypatch)
    _, body, _ = run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert isinstance(inputs.mandate, mandate.Mandate)
    assert inputs.mandate.cards_per_epic == 5 and inputs.mandate.comment_id
    used = line_of(body, "Mandates used:")
    assert f"{DSM} — signed 2026-12-10 09:30 PT" in used
    assert "Forge — draft (committed)" in used


def test_an_initiative_with_no_signed_mandate_uses_its_draft(board, capsys, monkeypatch):
    spy = spy_decide(monkeypatch)
    _, body, _ = run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert inputs.mandate.initiative == DSM and inputs.mandate.cards_per_epic == 12
    assert inputs.mandate.repos == ("deltasolv", "foundry")
    used = line_of(body, "Mandates used:")
    assert re.search(rf"{DSM} — draft \(committed\)( ·|$)", used)


def test_a_malformed_signed_record_is_named_beside_the_draft(board, capsys, monkeypatch):
    board.mandate_note(DSM, _signed(DSM, cards_per_epic=13), "2026-12-10T17:30:00.000Z")
    spy = spy_decide(monkeypatch)
    _, body, _ = run(board, capsys)
    (inputs,), _ = spy.calls[0]
    assert inputs.mandate.cards_per_epic == 12  # the draft
    reason = mandate.live(DSM, board.mandate_records, on=datetime(
        2026, 11, 2, tzinfo=timezone.utc)).reason
    assert reason.startswith("malformed:")
    used = line_of(body, "Mandates used:")
    assert (f"{DSM} — draft (committed); record of 2026-12-10 09:30 PT not used: {reason}"
            in used)
    assert re.search(r"Forge — draft \(committed\)( ·|$)", used)


# --------------------------------------------------------------------------- #
# the caps                                                                     #
# --------------------------------------------------------------------------- #

def test_the_chosen_cap_comes_first_then_each_other_candidate_once(board, capsys, monkeypatch):
    monkeypatch.setattr(replay, "CONFIG_PATH", str(write_config(
        board.tmp / "caps.json", caps=(40, 65, 70, 100, 110, 125))))
    _, body, _ = run(board, capsys)
    chosen = admission.load()["cap"]
    order = [chosen] + [c for c in (40, 65, 70, 100, 110, 125) if c != chosen]
    header = line_of(body, "| Epic")
    assert header.count("(chosen)") == 1
    assert re.findall(r"Outcome at (\d+)", header) == [str(c) for c in order]
    assert re.findall(r"Condition at (\d+)", header) == [str(c) for c in order]
    assert f"Outcome at {chosen} (chosen)" in header
    totals = [ln for ln in body.splitlines() if ln.startswith("Totals at ")]
    assert [re.match(r"Totals at (\d+)", ln).group(1) for ln in totals] == [str(c) for c in order]
    assert not any("(chosen)" in ln for ln in totals)
    limits = [ln for ln in body.splitlines() if ln.startswith("Limit alone at ")]
    assert [re.match(r"Limit alone at (\d+)", ln).group(1) for ln in limits] == [str(c) for c in order]
    cap_line = line_of(body, "Admission cap:")
    decided = admission.load()["decided"]
    assert cap_line == (f"Admission cap: {chosen}, decided {decided} (chosen) · also shown at "
                        f"{', '.join(str(c) for c in order[1:])}")
    assert len(rows(body)[0]) == 3 + 2 * len(order)


def test_a_cap_the_count_is_at_leaves_room_nowhere(board, capsys, monkeypatch):
    monkeypatch.setattr(replay, "CONFIG_PATH", str(write_config(
        board.tmp / "caps.json", caps=(1, 70))))
    _, body, _ = run(board, capsys)
    count = admission.count(board.records, at=T1).total
    assert count >= 1
    assert "Limit alone at 1: room for 0 of 1 approvals · 0 of the 1 on 2026-11-01 to 2026-11-03" in body
    assert "Limit alone at 70: room for 1 of 1 approvals · 1 of the 1 on 2026-11-01 to 2026-11-03" in body
    assert "Totals at 1: started 0 · queued 1 · left for the CEO 0" in body


def test_limit_alone_counts_room_whatever_the_other_conditions_answer(board, capsys):
    board.projects["DRE-100"] = None  # no initiative: left for the CEO at condition 2
    _, body, _ = run(board, capsys)
    assert rows(body)[0][3:5] == ["left for the CEO", "2 live-mandate"]
    assert "Limit alone at 70: room for 1 of 1 approvals" in body
    assert "Totals at 70: started 0 · queued 0 · left for the CEO 1" in body


# --------------------------------------------------------------------------- #
# the fingerprint, run and post                                                #
# --------------------------------------------------------------------------- #

def test_post_posts_once_per_fingerprint(board, capsys):
    code, body, _ = run(board, capsys)
    assert code == 0 and body
    code, printed = post(board, capsys)
    assert code == 0
    assert board.posted() == [body]
    code, printed = post(board, capsys)
    assert code == 0 and len(board.posted()) == 1
    assert printed.startswith("auto-start-replay:")


def test_an_unchanged_fingerprint_reads_nothing_more_and_posts_nothing(board, capsys, monkeypatch):
    run(board, capsys)
    post(board, capsys)
    for name, module in (("read_between", admission), ("read", epic_initiative)):
        monkeypatch.setattr(module, name, lambda *a, **k: pytest.fail(f"{name} was called"))
    monkeypatch.setattr(door_reads, "linear_lane_history",
                        lambda *a, **k: pytest.fail("linear_lane_history was called"))
    code, body, printed = run(board, capsys)
    assert code == 0 and body is None
    fp = re.search(r"fingerprint ([0-9a-f]+)", board.posted()[0]).group(1)
    assert re.fullmatch(
        rf"auto-start-replay: unchanged — fingerprint {fp}, posted \d{{4}}-\d\d-\d\d \d\d:\d\d PT; "
        r"read nothing more", printed.strip())
    code, _ = post(board, capsys)
    assert code == 0 and len(board.posted()) == 1


def test_a_signed_mandate_added_later_posts_again(board, capsys):
    run(board, capsys)
    post(board, capsys)
    board.mandate_note(DSM, _signed(DSM), "2026-12-10T17:30:00.000Z")
    code, body, _ = run(board, capsys)
    assert body is not None
    post(board, capsys)
    assert len(board.posted()) == 2
    assert board.posted()[0].splitlines()[0] != board.posted()[1].splitlines()[0]


def test_any_mandate_record_on_any_initiative_changes_the_fingerprint(board, capsys):
    _, before, _ = run(board, capsys)
    board.mandate_note("Some other initiative", {"initiative": "Some other initiative",
                                                 "status": "draft"}, "2026-12-10T17:30:00.000Z")
    _, after, _ = run(board, capsys)
    assert before.splitlines()[0] != after.splitlines()[0]


def _two_records(at_b="2026-12-11T10:00:00.000Z"):
    """Two console records, as `mandate.read()` groups them: no `body`, no `user`."""
    def rec(rid, iid, name, at):
        return {"id": rid, "createdAt": at, "initiative": {"id": iid, "name": name},
                "status": "signed", "epics": 1, "cards_per_epic": 12,
                "repos": ["foundry"], "ends": "standing", "kept_acts": [],
                "by": "the CEO", "carried_from": None}
    return {"i-a": [rec("rec-a", "i-a", "A", "2026-12-10T10:00:00.000Z")],
            "i-b": [rec("rec-b", "i-b", "B", at_b)]}


def test_the_fingerprint_hashes_every_record_with_no_body():
    """A record carries no `body`: filtered through a comment parser it would
    hash nothing and never change (DRE-10263)."""
    cfg, cap_doc = replay.load_config(), admission.load()
    groups = _two_records()
    assert [r["id"] for r in replay.mandate_comments(groups)] == ["rec-a", "rec-b"]
    fp = replay.fingerprint(cfg, cap_doc, groups)
    for drop in ("i-a", "i-b"):
        fewer = {k: v for k, v in groups.items() if k != drop}
        assert replay.fingerprint(cfg, cap_doc, fewer) != fp, f"{drop} is not in the hash"
    assert replay.fingerprint(cfg, cap_doc, {}) != fp
    moved = _two_records(at_b="2026-12-12T10:00:00.000Z")
    assert replay.fingerprint(cfg, cap_doc, moved) != fp


def test_post_with_no_body_file_posts_nothing(board, capsys):
    code, printed = post(board, capsys, name="missing.md")
    assert code == 0 and board.posted() == []
    assert printed.startswith("auto-start-replay:")


def test_the_posted_body_opens_with_the_opener_and_carries_no_act_trailer(board, capsys,
                                                                       monkeypatch):
    sent = []
    monkeypatch.setattr(linear_ops, "cmd_comment", lambda *a: sent.append(a))
    _, body, _ = run(board, capsys)
    post(board, capsys)
    assert len(sent) == 1
    target, posted = sent[0]
    assert target == POST_ON and posted == body
    assert posted.startswith(replay.OPENER) and replay.OPENER == "🔁 auto-start-replay:"
    assert pipeline_act.TRAILER_TAG not in posted and pipeline_act.TRAILER_MARK not in posted
    assert posted.rstrip().splitlines()[-1] == (
        "Moved 0 cards; this comment is the replay's only write.")


def test_run_and_post_make_no_write_but_the_one_comment(board, capsys, monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("a Linear write that is not the replay's comment")

    for name in ("cmd_state", "cmd_advance", "cmd_actor", "cmd_create", "cmd_subissue",
                 "cmd_oneoff", "cmd_card_done", "cmd_add_label", "cmd_remove_label",
                 "cmd_label", "cmd_unlabel"):
        if hasattr(linear_ops, name):
            monkeypatch.setattr(linear_ops, name, refuse)
    run(board, capsys)
    post(board, capsys)
    run(board, capsys)
    post(board, capsys)
    # the fake refuses every mutation but `commentCreate`, and saw exactly one
    assert [q for q, _ in board.writes if "commentCreate" not in q] == []
    assert len(board.posted()) == 1


@pytest.mark.parametrize("changed", [True, False], ids=["changed", "unchanged"])
def test_with_bureau_read_set_no_copy_says_mode_unset(board, capsys, monkeypatch, changed):
    def sequence() -> str:
        if not changed:
            run(board, capsys)
            post(board, capsys)
            capsys.readouterr()
        else:
            board.mandate_note(DSM, _signed(DSM), f"2026-12-1{len(board.posted())}T17:30:00.000Z")
        out = board.tmp / "body.md"
        replay.main(["run", "--out", str(out)])
        replay.main(["post", "--body", str(out)])
        seen = capsys.readouterr()
        return seen.out + seen.err

    monkeypatch.setenv("BUREAU_READ", "off")
    assert "reason=mode-unset" not in sequence()
    monkeypatch.delenv("BUREAU_READ")
    assert "reason=mode-unset" in sequence()


# --------------------------------------------------------------------------- #
# the config, the receipts check and the reads check                           #
# --------------------------------------------------------------------------- #

def test_the_committed_config_holds_the_window_parent_caps_and_drafts():
    doc = json.loads((ROOT / "config" / "auto-start-replay.json").read_text(encoding="utf-8"))
    assert doc["window"] == {"from": "2026-10-25", "to": "2026-11-14",
                             "zone": "America/Los_Angeles"}
    assert doc["post_on"] == "DRE-9938"
    assert doc["candidate_caps"] == [40, 65, 70, 100, 110, 125]
    assert doc["drafts"] == DRAFTS
    replay.load_config(str(ROOT / "config" / "auto-start-replay.json"))


def test_a_draft_that_is_not_a_well_formed_mandate_is_refused(tmp_path):
    bad = [dict(DRAFTS[0], cards_per_epic=13)]
    with pytest.raises(replay.ReplayError):
        replay.load_config(str(write_config(tmp_path / "bad.json", drafts=bad)))


UNCONVERTED = {
    "file": "scripts/auto_start_replay.py",
    "anchor": "linear_ops.cmd_comment(post_on, body)",
    "kind": "not-an-act",
    "opener": "🔁 auto-start-replay:",
    "means": "The read-only replay of the automatic epic start over the CEO's past approvals "
             "posts its result on the parent epic, once per new fingerprint (DRE-9952).",
    "why": "A report, not an act: it moves no card, changes no label and hands no work to "
           "anyone. The CEO and the epic's proof read it, and nothing in the pipeline does. "
           "Its first line carries its own fingerprint, read back by the replay's own post, "
           "which is its idempotency key.",
}


def test_the_receipts_declaration_is_the_one_entry_word_for_word():
    doc = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
    mine = [e for e in doc["unconverted"] if e.get("file") == "scripts/auto_start_replay.py"]
    assert mine == [UNCONVERTED]
    assert doc["unconverted"][-1] == UNCONVERTED


def test_the_previous_unconverted_entries_are_unchanged():
    now = json.loads((ROOT / "config" / "pipeline-acts.json").read_text(encoding="utf-8"))
    try:
        base = subprocess.run(["git", "show", "origin/main:config/pipeline-acts.json"],
                              cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        pytest.skip("origin/main is not available to compare against")
    before = json.loads(base)
    if any(e.get("file") == "scripts/auto_start_replay.py" for e in before["unconverted"]):
        pytest.skip("origin/main already carries the entry")
    assert now["unconverted"][:-1] == before["unconverted"]
    assert {k: v for k, v in now.items() if k != "unconverted"} == {
        k: v for k, v in before.items() if k != "unconverted"}


def test_the_one_comment_site_is_declared_unconverted():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_act_receipts.py"), "list"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    mine = [s for s in json.loads(out) if s["site"].startswith("scripts/auto_start_replay.py:")]
    assert len(mine) == 1 and mine[0]["declared_unconverted"] is True
    check = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_act_receipts.py")],
                           cwd=ROOT, capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr


def test_the_replay_has_no_linear_read_site_of_its_own():
    import check_linear_reads

    sites = [s for s in check_linear_reads.scan_scripts(ROOT)
             if s.path == "scripts/auto_start_replay.py"]
    assert sites == []
    tree = ast.parse((ROOT / "scripts" / "auto_start_replay.py").read_text(encoding="utf-8"))
    called = {n.func.attr for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & {"gql", "gql_paged"}
    comments = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and n.func.attr == "cmd_comment"]
    assert len(comments) == 1
    assert ast.unparse(comments[0]) == "linear_ops.cmd_comment(post_on, body)"
