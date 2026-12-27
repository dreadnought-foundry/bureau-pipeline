"""A proof record left on its branch is found from what the branch adds (DRE-9598).

With no record pull request open, `proof_record.record_blob` found a branch
record only when the card's `**Files:**` line named exactly one `.md` under
`RECORD_DIRS`. Anything else came back `(None, why)`, and the dispatcher
refused the card as unread with nothing posted, "the next pass reads it
again". On 2026-12-02 that left four agent-bureau proofs unread since
2026-12-01, although each branch adds exactly one record:

  * DRE-9117 — its `**Files:**` line names its record and
    `architecture/forensics/README.md`, which the branch modifies: two `.md`
    files, so no record;
  * DRE-8310, DRE-8312, DRE-8313 — no `**Files:**` line at all; each branch
    adds its record under `docs/proofs/` and `.png` evidence under
    `docs/evidence/`.

The finder is now `proof_record.branch_record`: the one `.md` the branch ADDS
over the default branch under `RECORD_DIRS`, read from GitHub's compare, by
the rule `find_record` applies to a pull request. The overdue sweep reads the
same record through it. A branch that adds none, or two or more, is told once
per head (`proof_dispatch.BRANCH_NO_RECORD_COMMENT`) and counted on the
pass's closing line.

The four cases are named fixtures (`DRE_9117`, `DRE_8310`, `DRE_8312`,
`DRE_8313`, all in `LEFT`) with their GitHub (`BranchGitHub`) and their card
across passes (`LeftCard`).

DRE-9603 extends it. Found, DRE-9117 (five rows, `Met.` apiece) and DRE-8310
(one `Met.`, four gap rows) can merge, and their runs had ended: nothing
opened their pull requests, because only the run's own `decide` did. The
dispatcher now opens each (`proof_record_pr.open_left`) from
`_finished_on_branch` and refuses the card `BRANCH_OPENED`, posting nothing
on it — the pull request's `opened` event starts the critic. A second pass
reads `kept-open`; a closed unmerged pull request is reopened; the body is
the record's, through `proof_pr_body.guarded` and the name guard, and goes in
with the create (or onto a closed pull request before it is reopened), so no
pull request is ever left open with a placeholder body; not live it is
`would: open`; a refused write is the pass's failure, opens nothing, and is
tried again.

Run: cd bureau-pipeline && python3 -m pytest tests/test_proof_record_left_on_branch.py -v
"""

from __future__ import annotations

import base64
import json
import os
import sys
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import linear_ops  # noqa: E402
import proof_dispatch  # noqa: E402
import proof_overdue  # noqa: E402
import proof_record  # noqa: E402
import proof_record_pr  # noqa: E402
import proof_release  # noqa: E402
import reconcile  # noqa: E402
from test_proof_dispatch import VIEWER, detail, fake_voices, lane_card, state  # noqa: E402

REPO = "dreadnought-foundry/agent-bureau"
SLUG = "agent-bureau"
DEFAULT = "main"
PT = ZoneInfo("America/Los_Angeles")
NOT_FOUND = "gh api {path} failed rc=1: gh: Not Found (HTTP 404)"
BAD_GATEWAY = "gh api {path} failed rc=1: HTTP 502: Bad Gateway"


def pt(d, h, mi=0) -> datetime:
    return datetime(2026, 12, d, h, mi, tzinfo=PT)


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def branch_of(card: str) -> str:
    return f"agent/{card}-proof-record"


# --------------------------------------------------------------------------- #
# the four records, as the epic's table has them                               #
# --------------------------------------------------------------------------- #

#: One record left on its branch: the card, its `**Files:**` line (None: the
#: card has none), the branch's compare listing over the default branch as
#: `(status, filename)` pairs, the record's path, and its text.
Left = namedtuple("Left", "card files listing record text")

MET = "| The sweep posts one receipt | Met. Seen at 12:15 PM PT |"
CLOSING = "| The CEO closes this card after reading the record | Open: the CEO's step |"


def waiting(what: str, stamp: str) -> str:
    return (f"| {what} | Not observed. waiting for PROOF-2 (DRE-8311)'s proof run "
            f"[not-before={stamp}]: the row it records |")


def gap(what: str, word: str, saw: str) -> str:
    """A gap row (DRE-7952): `Not observed.` with one of the four cause
    words. It never holds a record back."""
    return f"| {what} | Not observed. cause: {word} — {saw} |"


def record_md(card: str, *rows: str) -> str:
    return "\n".join([f"# PROOF record — {card}", "", "**Status: proving**", "",
                      "| Criterion | Result |", "| -- | -- |", *rows, CLOSING, ""])


def _evidence(card: str, *names: str) -> tuple:
    return tuple(("added", f"docs/evidence/{card}/{name}.png") for name in names)


DRE_9117 = Left(
    "DRE-9117",
    "**Files:** architecture/forensics/dre-8139-proof-record.md, "
    "architecture/forensics/README.md",
    (("modified", "architecture/forensics/README.md"),
     ("added", "architecture/forensics/dre-8139-proof-record.md")),
    "architecture/forensics/dre-8139-proof-record.md",
    record_md("DRE-9117",
              "| routingPolicy answers groupError null | Met. Read at 18:35 PT |",
              "| consoleActs holds the two acts | Met. Read at 18:36 PT |",
              "| The repo's run lands on the group | Met. Run read at 18:40 PT |",
              "| The group's page names the run | Met. Page read at 18:42 PT |",
              "| The forensics index links the record | Met. Index read at 18:44 PT |"),
)
DRE_8310 = Left(
    "DRE-8310",
    None,
    (*_evidence("DRE-8310", "desk-01-open", "desk-02-reply"),
     ("added", "docs/proofs/desk-reply-scenarios-2026-12.md")),
    "docs/proofs/desk-reply-scenarios-2026-12.md",
    record_md("DRE-8310", MET,
              gap("The reply lands on the card", "out-of-reach",
                  "the proof identity cannot read the desk's inbox"),
              gap("The desk's reply names the card", "state-gone",
                  "the conversation was archived before the run"),
              gap("The reply quotes the thread", "misdescribed",
                  "the desk sends a link, never a quote"),
              gap("The desk's switch reads on", "operator-step-unblocked",
                  "the switch is the operator's and was never pressed")),
)
DRE_8312 = Left(
    "DRE-8312",
    None,
    (*_evidence("DRE-8312", "initiatives-01-read-card", "initiatives-02-next",
                "initiatives-09-lane"),
     ("added", "docs/proofs/initiatives-page-scenarios-2026-12.md")),
    "docs/proofs/initiatives-page-scenarios-2026-12.md",
    record_md("DRE-8312", MET,
              waiting("5 cards — Write the cards, then the new plan", "2026-12-01T17:00-08:00"),
              waiting("9 lane — 3 sent, hand-built left out", "2026-12-01T18:00-08:00"),
              "| 12 stuck — Push notifications leaves Stuck | Not met. it was never in "
              "Stuck to leave it |"),
)
DRE_8313 = Left(
    "DRE-8313",
    None,
    (*_evidence("DRE-8313", "card-01-details", "drafts-01-tab", "live-01-before"),
     ("added", "docs/proofs/initiatives-studio-drafts-card-2026-12.md")),
    "docs/proofs/initiatives-studio-drafts-card-2026-12.md",
    record_md("DRE-8313", MET,
              waiting("A draft resumes after 60 seconds", "2026-12-01T18:30-08:00"),
              waiting("The live card moves to Needs you", "2026-12-01T18:00-08:00"),
              "| Two drafts switch | Not met. the second draft opened empty |"),
)
LEFT = {left.card: left for left in (DRE_9117, DRE_8310, DRE_8312, DRE_8313)}

#: When each record's waiting rows lift: their latest `not-before` stamp.
LATEST_STAMP = {"DRE-8312": "2026-12-01T18:00-08:00", "DRE-8313": "2026-12-01T18:30-08:00"}

#: The first run of each: dispatched and finished on 2026-12-01; read the
#: next afternoon, before any stamp the passes below hold on.
DISPATCHED = pt(1, 11, 0)
FINISHED = pt(1, 11, 40)
READ_AT = pt(1, 15, 0)


def description(left: Left, files: str | None = "") -> str:
    """The card's description: its own `**Files:**` line, or `files` when
    given (None: no line)."""
    line = left.files if files == "" else files
    return f"Prove {left.card}.\n\n" + (f"{line}\n" if line else "")


def head_of(card: str, n: int = 0) -> str:
    digits = card.split("-")[1]
    return f"{digits}{n:03d}".ljust(40, "a")


# --------------------------------------------------------------------------- #
# GitHub, as the readers see it                                                #
# --------------------------------------------------------------------------- #


class BranchGitHub:
    """The repository with one record branch and no record pull request:
    `api(path)` — the dispatcher's read seam, `gh api` parsed — and `cli`,
    the `gh` argv seam `record_blob`, `decide` and the overdue sweep read.
    `listing` is the branch's compare over `main`; `heads` maps a head sha to
    the files at it. `fail` maps a path fragment to the error its read
    raises."""

    def __init__(self, left: Left, listing=None):
        self.left = left
        self.branch = branch_of(left.card)
        self.head = head_of(left.card)
        self.listing = tuple(left.listing if listing is None else listing)
        self.files = {left.record: left.text}
        self.gone = False
        self.fail: dict = {}
        self.reads: list = []
        self.pulls: list = []
        self.calls = 0
        self.writes: list = []
        self.bodies: list = []
        self.refuse: dict = {}

    def at(self, head: str, listing=None, files=None) -> None:
        """The branch moves to `head`."""
        self.head = head
        if listing is not None:
            self.listing = tuple(listing)
        if files is not None:
            self.files = dict(files)

    def api(self, path: str):
        self.reads.append(path)
        for fragment, error in self.fail.items():
            if fragment in path:
                raise error
        if path == f"repos/{REPO}":
            return {"full_name": REPO, "default_branch": DEFAULT}
        if path == f"repos/{REPO}/compare/{DEFAULT}...{self.branch}":
            if self.gone:
                raise reconcile.ReconcileReadError(NOT_FOUND.format(path=path))
            return {"status": "ahead", "ahead_by": 3, "behind_by": 0,
                    "files": [{"filename": name, "status": status}
                              for status, name in self.listing]}
        if "/git/ref/heads/" in path:
            assert path == f"repos/{REPO}/git/ref/heads/{self.branch}", path
            if self.gone:
                raise reconcile.ReconcileReadError(NOT_FOUND.format(path=path))
            return {"ref": f"refs/heads/{self.branch}", "object": {"sha": self.head}}
        if "/contents/" in path:
            name, ref = path.split("/contents/", 1)[1].rsplit("?ref=", 1)
            text = self.files.get(name) if ref == self.head else None
            if text is None:
                raise reconcile.ReconcileReadError(NOT_FOUND.format(path=path))
            return {"sha": f"blob{ref[:7]}", "encoding": "base64",
                    "content": base64.b64encode(text.encode()).decode()}
        raise AssertionError(f"unexpected read {path}")

    def cli(self, args) -> str:
        args = list(args)
        self.calls += 1
        if args[0] == "api":
            try:
                return json.dumps(self.api(args[1]))
            except reconcile.ReconcileReadError as error:
                raise RuntimeError(str(error)) from error
        if args[:2] == ["pr", "list"]:
            if "--head" in args:
                assert args[args.index("--head") + 1] == self.branch, args
            wanted = args[args.index("--state") + 1] if "--state" in args else "open"
            return json.dumps([{"isCrossRepository": False,
                                "number": p["number"], "state": p["state"],
                                "mergedAt": p.get("mergedAt"), "headRefOid": self.head}
                               for p in self.pulls
                               if wanted == "all" or p["state"] == "OPEN"])
        if args[:2] == ["pr", "view"]:
            return json.dumps({"files": [{"path": self.left.record, "changeType": "ADDED"}]})
        if args[:2] in (["pr", "create"], ["pr", "reopen"], ["pr", "edit"]):
            return self._write(args)
        raise AssertionError(f"unexpected gh {args}")

    def _write(self, args: list) -> str:
        """The three writes the opener makes, each recorded; `refuse` names
        the ones GitHub refuses. A body GitHub accepted is kept in `bodies`,
        and the body of each open pull request in `open_bodies()`."""
        verb = args[1]
        self.writes.append(args)
        if verb in self.refuse:
            raise RuntimeError(f"gh pr {verb} failed rc=1: {self.refuse[verb]}")
        body = args[args.index("--body") + 1] if "--body" in args else None
        if body is not None:
            self.bodies.append(body)
        if verb == "edit":
            for p in self.pulls:
                if str(p["number"]) == args[2]:
                    p["body"] = body
        if verb == "create":
            assert args[args.index("--head") + 1] == self.branch, args
            number = 99 + len(self.pulls)
            self.pulls.append({"isCrossRepository": False,
                               "number": number, "state": "OPEN", "mergedAt": None,
                               "body": body})
            return f"https://github.com/{REPO}/pull/{number}\n"
        if verb == "reopen":
            for p in self.pulls:
                if str(p["number"]) == args[2]:
                    p["state"] = "OPEN"
        return ""

    def open_bodies(self) -> list:
        """The body of every open pull request on the branch."""
        return [p.get("body") for p in self.pulls if p["state"] == "OPEN"]

    def created(self) -> list:
        return [w for w in self.writes if w[1] == "create"]

    def pr_writes(self) -> list:
        """Every `gh pr create`, `reopen` and `edit` asked for, refused or not."""
        return [w[1] for w in self.writes]

    def compared(self) -> list:
        return [p for p in self.reads if "/compare/" in p]


# --------------------------------------------------------------------------- #
# the card across passes                                                       #
# --------------------------------------------------------------------------- #


def receipt_body(at: datetime, reason: str, count: str) -> str:
    return (f"🔬 proof-run: dispatched a proof run at "
            f"{at.astimezone(PT).strftime('%Y-%m-%d %H:%M')} PT — {reason} ({count})")


class LeftCard:
    """One PROOF card whose first run finished on 2026-12-01 and left its
    record on its branch, with no pull request. Every write lands on its
    thread, and the lane read's window is that thread."""

    def __init__(self, monkeypatch, left: Left, *, lane: str = "Hand-work",
                 files: str | None = "", listing=None):
        self.left, self.lane = left, lane
        self.card = left.card
        self.description = description(left, files)
        self.github = BranchGitHub(left, listing)
        self.fired: list = []
        self.comments: list = []
        self.now = DISPATCHED
        self.thread: list = []
        if lane == "Hand-work":
            self._post(self.card, "🧹 Auto-promoted Backlog → Hand-work: the proof is a "
                                  "person's to confirm.", at=DISPATCHED - timedelta(minutes=10))
        self._post(self.card, receipt_body(DISPATCHED, "first proof run", "dispatch 1 of 2"))
        self._post(self.card, "⏳ 5/5 record written", at=FINISHED)
        monkeypatch.setattr(linear_ops, "cmd_comment", self._comment)
        monkeypatch.setattr(linear_ops, "cmd_proof_waiting", self._hold)
        monkeypatch.setattr(linear_ops, "cmd_proof_observed", self._observed)

    def _post(self, ident, body, *flags, at=None):
        assert ident == self.card
        self.thread.append({"body": body, "createdAt": _iso(at or self.now),
                            "user": {"id": VIEWER}})

    def _comment(self, ident, body, *flags):
        self.comments.append(body)
        self._post(ident, body)

    def _hold(self, ident, observed, needs):
        self._post(ident, linear_ops.proof_waiting_line(observed, needs))

    def _observed(self, ident, text):
        self._post(ident, linear_ops.proof_observed_line(text))

    # -- the reads ------------------------------------------------------------- #

    def lane_read(self, lane):
        if lane != self.lane:
            return []
        card = lane_card(self.card, repo=SLUG, state=self.lane, window=list(self.thread))
        card["description"] = self.description
        return [card]

    def fire(self, card, repo, *, reason=None, event=None):
        self.fired.append((card["identifier"], reason))
        return True, ""

    def sweep(self, when: datetime, *, live=True):
        self.now = when
        return proof_dispatch.sweep(
            REPO, SLUG, live=live, linear=_Linear(self), read=self.github.api,
            find_pr=lambda ident: None,
            run_state=lambda *a, **k: state("finished", dispatches=1),
            release=lambda repo, merges, *, read: proof_release.Reading(
                "ready", ["ready — fixture"]),
            fire=self.fire, voices=fake_voices, now=when,
            find_record=lambda ident: None,
            read_record=lambda pr, head: proof_record.Record(None, None, "no pull request"),
            open_heads=lambda: {}, file_fix=None, gh=self.github.cli)

    # -- what the thread says -------------------------------------------------- #

    def bodies(self) -> list:
        return [c["body"] for c in self.thread]

    def holds(self) -> list:
        return [b for b in self.bodies() if b.startswith(proof_record.HOLD_MARK)]

    def not_found(self) -> list:
        return [b for b in self.bodies() if b.startswith("Proof record not found —")]


class _Linear:
    def __init__(self, card: LeftCard):
        self.of = card

    def lane(self, lane):
        return self.of.lane_read(lane)

    def card(self, ident):
        return detail(siblings=[("DRE-5921", "Done", SLUG), ("DRE-5922", "Done", SLUG)])

    def thread(self, ident):
        return list(self.of.thread), VIEWER

    def blocking(self, ident):
        return []

    def fix_card(self, ident):
        raise LookupError(ident)


def _lines(capsys, card: str) -> list:
    return [line for line in capsys.readouterr().out.splitlines() if card in line]


def _first(body: str) -> str:
    return body.split("\n", 1)[0]


# --------------------------------------------------------------------------- #
# the finder                                                                   #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("card", sorted(LEFT))
def test_each_record_is_found_from_what_its_branch_adds(card):
    left = LEFT[card]
    gh = BranchGitHub(left)
    found = proof_record.branch_record(REPO, branch_of(card), gh.cli)
    assert found == proof_record.BranchRecord(left.record, (left.record,), None)
    # The repository read names the default branch, and the compare is over it.
    assert gh.reads == [f"repos/{REPO}", f"repos/{REPO}/compare/{DEFAULT}...{branch_of(card)}"]


@pytest.mark.parametrize("card", sorted(LEFT))
def test_record_blob_finds_each_record_whatever_the_files_line_says(card):
    left = LEFT[card]
    gh = BranchGitHub(left)
    blob, why = proof_record.record_blob(REPO, card, description(left), gh.cli)
    assert blob == proof_record.Blob(left.record, f"blob{gh.head[:7]}", gh.head), why


def test_dre_9117s_files_line_names_two_md_files_and_its_branch_adds_one():
    from plan_footprint import declared_files
    named = declared_files(description(DRE_9117))
    assert sorted(named) == ["architecture/forensics/README.md", DRE_9117.record]
    assert ("modified", "architecture/forensics/README.md") in DRE_9117.listing


@pytest.mark.parametrize("card", ["DRE-8310", "DRE-8312", "DRE-8313"])
def test_the_evidence_images_are_not_records(card):
    left = LEFT[card]
    assert left.files is None
    assert left.record.startswith("docs/proofs/")
    pngs = [name for status, name in left.listing if name.endswith(".png")]
    assert pngs and all(n.startswith(f"docs/evidence/{card}/") for n in pngs)
    found = proof_record.branch_record(REPO, branch_of(card), BranchGitHub(left).cli)
    assert found.added == (left.record,)


def test_the_finder_reads_no_files_line():
    for name in ("proof_record.py", "proof_overdue.py"):
        source = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        assert "plan_footprint" not in source, name
    assert "_files_line" not in (ROOT / "scripts" / "proof_overdue.py").read_text(
        encoding="utf-8")


# --------------------------------------------------------------------------- #
# the dispatcher reads each from its branch                                    #
# --------------------------------------------------------------------------- #


def test_dre_9117s_record_is_read_on_its_branch_and_nothing_is_posted(monkeypatch, capsys):
    card = LeftCard(monkeypatch, DRE_9117)
    lane = card.lane_read("Hand-work")[0]
    one = proof_dispatch._Pass(
        REPO, SLUG, live=True, linear=_Linear(card), read=card.github.api,
        find_pr=lambda ident: None, run_state=lambda *a, **k: state("finished"),
        release=None, fire=card.fire, voices=fake_voices, now=READ_AT,
        find_record=lambda ident: None, read_record=lambda pr, head: None)
    source = one._record_source(lane)
    assert (source.kind, source.branch, source.head) == (
        proof_dispatch.BRANCH_SOURCE, branch_of("DRE-9117"), card.github.head)
    assert source.text == DRE_9117.text

    count = len(card.thread)
    card.sweep(READ_AT)
    lines = _lines(capsys, "DRE-9117")
    assert card.fired == [] and len(card.thread) == count, card.bodies()[count:]
    # Every row met: its run has ended, so the pass opens its pull request
    # and posts nothing on the card (DRE-9603).
    assert any(f"at {card.github.head[:7]}" in line and "could not be read" not in line
               for line in lines), lines
    assert len(card.github.created()) == 1


def _hold_of(monkeypatch, capsys, left: Left, files) -> list:
    card = LeftCard(monkeypatch, left, files=files)
    count = len(card.thread)
    card.sweep(READ_AT)
    capsys.readouterr()
    assert card.fired == []
    return card.bodies()[count:]


@pytest.mark.parametrize("card", ["DRE-8312", "DRE-8313"])
def test_dre_8312_and_dre_8313_get_the_hold_a_card_naming_its_record_gets(
        monkeypatch, capsys, card):
    left = LEFT[card]
    assert left.files is None
    held = _hold_of(monkeypatch, capsys, left, None)
    named = _hold_of(monkeypatch, capsys, left, f"**Files:** {left.record}")
    assert held == named, (held, named)
    (hold,) = held
    assert hold.startswith(proof_record.HOLD_MARK)
    assert proof_record.time_only(hold) == datetime.fromisoformat(LATEST_STAMP[card])


# --------------------------------------------------------------------------- #
# the overdue sweep reads the same record                                      #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("card", ["DRE-9117", "DRE-8310"])
def test_the_overdue_sweep_reads_the_record_the_dispatcher_finds(card):
    left = LEFT[card]
    gh = BranchGitHub(left)
    counted = proof_overdue.Counted(gh.cli)
    got = proof_overdue._record(card, REPO, description(left), counted)
    # Every read, the compare among them, went through the `gh` it is handed.
    assert f"repos/{REPO}/compare/{DEFAULT}...{branch_of(card)}" in gh.reads
    assert counted.count == gh.calls, gh.reads
    found = proof_record.branch_record(REPO, branch_of(card), gh.cli)
    assert got["path"] == found.path == left.record
    assert got["text"] == left.text
    assert got["head"] == gh.head


def test_a_refused_compare_raises_out_of_the_overdue_record():
    gh = BranchGitHub(DRE_8310)
    gh.fail = {"/compare/": reconcile.ReconcileReadError(BAD_GATEWAY.format(path="compare"))}
    with pytest.raises(RuntimeError, match="502"):
        proof_overdue._record("DRE-8310", REPO, description(DRE_8310),
                              proof_overdue.Counted(gh.cli))


# --------------------------------------------------------------------------- #
# a branch that adds no single record: told once per head, counted            #
# --------------------------------------------------------------------------- #

PNG = ("added", "docs/evidence/DRE-8312/initiatives-01-read-card.png")
NONE_ADDED = (PNG, ("modified", "docs/proofs/initiatives-page-scenarios-2026-12.md"))
#: In path order, as `BranchRecord.added` holds them: `-b` sorts before `.md`.
TWO = ("docs/proofs/initiatives-page-scenarios-2026-12-b.md",
       "docs/proofs/initiatives-page-scenarios-2026-12.md")
TWO_ADDED = (PNG, ("added", TWO[1]), ("added", TWO[0]))
NO_SINGLE = {"none": NONE_ADDED, "two": TWO_ADDED}
LANES = ["Hand-work", "In Review"]


def not_found_line(card: str, head: str, added: tuple) -> str:
    named = f": {', '.join(added)}" if len(added) > 1 else ""
    return (f"Proof record not found — {branch_of(card)} at {head[:7]} adds "
            f"{len(added)} records under docs/ or architecture/{named}.")


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("case", sorted(NO_SINGLE))
def test_a_branch_adding_no_single_record_is_told_once_per_head_and_counted(
        monkeypatch, capsys, lane, case):
    card = LeftCard(monkeypatch, DRE_8312, lane=lane, listing=NO_SINGLE[case])
    added = TWO if case == "two" else ()
    first = not_found_line("DRE-8312", card.github.head, added)
    for n in range(3):
        tally = card.sweep(READ_AT + timedelta(minutes=15 * n))
        out = capsys.readouterr().out
        assert card.fired == []
        assert [_first(b) for b in card.not_found()] == [first], (n, card.bodies())
        assert tally.no_record == ["DRE-8312"], n
        assert tally.line(True).endswith(", no record 1 (DRE-8312) (live)")
        assert "no record 1 (DRE-8312)" in out.splitlines()[-1], out
    (told,) = card.not_found()
    rest = told.split("\n\n", 1)[1]
    assert "exactly one new `.md` file under `docs/` or `architecture/`" in rest
    assert "until the branch adds exactly one" in rest

    # A new head, still adding no single record: told once more.
    card.github.at(head_of("DRE-8312", 1))
    card.sweep(READ_AT + timedelta(hours=1))
    second = not_found_line("DRE-8312", card.github.head, added)
    assert [_first(b) for b in card.not_found()] == [first, second]


def test_the_first_lines_name_the_count_and_the_paths(monkeypatch, capsys):
    card = LeftCard(monkeypatch, DRE_8312, lane="In Review", listing=TWO_ADDED)
    card.sweep(READ_AT)
    (two,) = card.not_found()
    assert (f"adds 2 records under docs/ or architecture/: {TWO[0]}, {TWO[1]}."
            == _first(two).split(f"at {card.github.head[:7]} ", 1)[1])
    card = LeftCard(monkeypatch, DRE_8312, lane="In Review", listing=NONE_ADDED)
    card.sweep(READ_AT)
    (none,) = card.not_found()
    assert _first(none).endswith("adds 0 records under docs/ or architecture/.")


def test_the_count_and_the_paths_come_from_added_never_from_why(monkeypatch, capsys):
    card = LeftCard(monkeypatch, DRE_8312, lane="In Review", listing=TWO_ADDED)
    said = proof_record.BranchRecord(None, TWO, "the branch is not what we hoped")
    monkeypatch.setattr(proof_record, "branch_record", lambda repo, branch, gh=None: said)
    card.sweep(READ_AT)
    (told,) = card.not_found()
    assert _first(told) == not_found_line("DRE-8312", card.github.head, TWO)
    unread = proof_dispatch._BranchUnread("re-run: the line", "b", what="w", added=TWO)
    assert unread.added == TWO and unread.what == "w"
    assert proof_dispatch._BranchUnread("l", "b").added is None


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("where", ["/compare/", "/git/ref/heads/", f"repos/{REPO}"])
def test_a_refused_read_posts_nothing_counts_nothing_and_is_read_again(
        monkeypatch, capsys, lane, where):
    card = LeftCard(monkeypatch, DRE_8312, lane=lane, listing=NONE_ADDED)
    error = reconcile.ReconcileReadError(BAD_GATEWAY.format(path=where))
    if where == f"repos/{REPO}":
        # The repository read alone, never the paths beneath it.
        card.github.api = _refusing_exactly(card.github.api, f"repos/{REPO}", error)
    else:
        card.github.fail = {where: error}
    count = len(card.thread)
    tally = card.sweep(READ_AT)
    lines = _lines(capsys, "DRE-8312")
    assert card.fired == [] and len(card.thread) == count, card.bodies()[count:]
    assert tally.no_record == [] and ", no record 0 (live)" in tally.line(True)
    assert any("the next pass reads it again" in line or "condition 5" in line
               for line in lines), lines
    if where == "/compare/":
        assert len(card.github.compared()) == 1, card.github.reads

    # The next pass reads it again, and GitHub answers.
    card.github.fail = {}
    if where == f"repos/{REPO}":
        del card.github.api
    before = len(card.github.compared())
    tally = card.sweep(READ_AT + timedelta(minutes=15))
    assert len(card.github.compared()) == before + 1
    assert tally.no_record == ["DRE-8312"]
    assert len(card.not_found()) == 1


def _refusing_exactly(api, path: str, error: Exception):
    def read(asked: str):
        if asked == path:
            api.__self__.reads.append(asked)
            raise error
        return api(asked)
    return read


def test_not_live_the_comment_is_would_and_nothing_is_written(monkeypatch, capsys):
    card = LeftCard(monkeypatch, DRE_8312, lane="In Review", listing=NONE_ADDED)
    called = []
    monkeypatch.setattr(linear_ops, "cmd_comment", lambda *a, **k: called.append(a))
    count = len(card.thread)
    tally = card.sweep(READ_AT, live=False)
    out = capsys.readouterr().out
    assert called == [] and len(card.thread) == count
    first = not_found_line("DRE-8312", card.github.head, ())
    assert f"would: comment DRE-8312 — {first}" in out
    assert tally.no_record == ["DRE-8312"]


def test_the_contract_names():
    assert proof_record.BranchRecord._fields == ("path", "added", "why")
    first = proof_dispatch.BRANCH_NO_RECORD_COMMENT.split("\n", 1)[0]
    assert first == ("Proof record not found — {branch} at {sha7} adds {count} records "
                     "under docs/ or architecture/{named}.")
    assert proof_dispatch.Tally().line(False).endswith(", refused 0, no record 0 (dry run)")
    tally = proof_dispatch.Tally(refused=3, no_record=["DRE-9999"])
    assert tally.line(True).endswith("refused 3, no record 1 (DRE-9999) (live)")


def test_a_card_decide_reads_from_its_branch_is_held_not_no_record():
    gh = BranchGitHub(DRE_8312)
    holds = []
    word = proof_record_pr.decide(
        REPO, "DRE-8312", "https://linear.app/x/issue/DRE-8312", "PROOF: the page",
        gh=gh.cli, comment=lambda ident, o, n: holds.append((o, n)), now=FINISHED,
        voices=lambda ident: [], description=description(DRE_8312))
    assert word == proof_record_pr.HELD and holds


# --------------------------------------------------------------------------- #
# a record that can merge, left by a finished run: opened (DRE-9603)          #
# --------------------------------------------------------------------------- #

OPENS = ["DRE-9117", "DRE-8310"]


def opened_line(card: LeftCard, word: str) -> str:
    return proof_dispatch.BRANCH_OPENED.format(
        branch=branch_of(card.card), sha7=card.github.head[:7], word=word)


def record_body(which: str) -> str:
    """The body the record renders to, the name guard unset."""
    import proof_pr_body
    return proof_pr_body.render(which, proof_record_pr.CARD_URL.format(identifier=which),
                                LEFT[which].text)


def _title(card: LeftCard) -> str:
    return card.lane_read(card.lane)[0]["title"]


def test_the_two_records_can_merge_as_the_cards_have_them():
    nine = proof_record.reading(DRE_9117.text)
    assert len(nine.met) == 5 and not nine.unmet
    eight = proof_record.reading(DRE_8310.text)
    assert len(eight.met) == 1 and len(eight.unmet) == 4
    assert len(proof_record.gap_rows(eight)) == 4
    for left in (DRE_9117, DRE_8310):
        assert proof_record_pr.can_merge(left.text).ok, left.card


@pytest.mark.parametrize("which", OPENS)
def test_a_finished_runs_record_that_can_merge_is_opened_once_and_nothing_is_posted(
        monkeypatch, capsys, which):
    monkeypatch.delenv("NAME_GUARD_LIVE", raising=False)
    card = LeftCard(monkeypatch, LEFT[which])
    count = len(card.thread)
    tally = card.sweep(READ_AT)
    out = capsys.readouterr().out
    (create,) = card.github.created()
    assert create[create.index("--head") + 1] == branch_of(which)
    assert create[create.index("--title") + 1] == f"PROOF record: {_title(card)}"
    # The record's body goes in with the create: never the placeholder.
    assert create[create.index("--body") + 1] == record_body(which)
    assert card.github.open_bodies() == [record_body(which)]
    # Nothing on the card: no comment, no hold, no note, no dispatch.
    assert card.fired == [] and len(card.thread) == count, card.bodies()[count:]
    assert card.comments == []
    assert f"{proof_record_pr.TAG} opened {which} — " in out, out
    assert opened_line(card, "opened") in out, out
    assert tally.held == 1 and tally.failures == [] and tally.dispatched == 0

    # The next pass over the same state, the pull request now listed open:
    # nothing more is opened, and the word is `kept-open`.
    tally = card.sweep(READ_AT + timedelta(minutes=15))
    out = capsys.readouterr().out
    assert len(card.github.created()) == 1
    assert "reopen" not in card.github.pr_writes()
    assert f"{proof_record_pr.TAG} kept-open {which} — " in out, out
    assert opened_line(card, "kept-open") in out, out
    assert len(card.thread) == count and tally.failures == []


def test_a_closed_unmerged_pull_request_is_reopened(monkeypatch, capsys):
    monkeypatch.delenv("NAME_GUARD_LIVE", raising=False)
    card = LeftCard(monkeypatch, DRE_9117)
    card.github.pulls = [{"number": 41, "state": "CLOSED", "mergedAt": None}]
    count = len(card.thread)
    tally = card.sweep(READ_AT)
    out = capsys.readouterr().out
    # Its body is the record's before it is reopened.
    assert [w[:3] for w in card.github.writes] == [["pr", "edit", "41"], ["pr", "reopen", "41"]]
    assert card.github.open_bodies() == [record_body("DRE-9117")]
    assert card.github.created() == []
    assert f"{proof_record_pr.TAG} reopened DRE-9117 — " in out, out
    assert opened_line(card, "reopened") in out
    assert len(card.thread) == count and tally.failures == []


def test_a_refused_reopen_opens_one_new_pull_request(monkeypatch, capsys):
    card = LeftCard(monkeypatch, DRE_8310)
    card.github.pulls = [{"number": 41, "state": "CLOSED", "mergedAt": None}]
    card.github.refuse = {"reopen": "GraphQL: Could not open the pull request"}
    tally = card.sweep(READ_AT)
    out = capsys.readouterr().out
    assert card.github.pr_writes() == ["edit", "reopen", "create"]
    assert len(card.github.created()) == 1
    assert f"{proof_record_pr.TAG} opened DRE-8310 — " in out, out
    assert opened_line(card, "opened") in out
    assert tally.failures == []


def test_a_merged_pull_request_is_never_reopened(monkeypatch, capsys):
    card = LeftCard(monkeypatch, DRE_9117)
    card.github.pulls = [{"number": 41, "state": "MERGED", "mergedAt": "2026-11-30T10:00:00Z"}]
    card.sweep(READ_AT)
    assert card.github.pr_writes() == ["create"]


def _roster_read(monkeypatch) -> list:
    import name_redact
    import name_roster
    seen: list = []
    monkeypatch.setattr(name_roster, "read", lambda **kw: seen.append(kw) or "a roster")

    def redact(text, roster):
        seen.append(roster)
        return text + "\n<!-- through the seam -->\n"
    monkeypatch.setattr(name_redact, "redact", redact)
    return seen


@pytest.mark.parametrize("word", ["opened", "reopened"])
def test_the_body_is_rebuilt_from_the_record_through_the_name_guard(
        monkeypatch, capsys, word):
    monkeypatch.setenv("NAME_GUARD_LIVE", "true")
    seen = _roster_read(monkeypatch)
    card = LeftCard(monkeypatch, DRE_9117)
    if word == "reopened":
        card.github.pulls = [{"number": 41, "state": "CLOSED", "mergedAt": None}]
    card.sweep(READ_AT)
    out = capsys.readouterr().out
    assert card.github.pr_writes() == (["create"] if word == "opened" else ["edit", "reopen"])
    (body,) = card.github.bodies
    assert card.github.open_bodies() == [body]
    assert "**Status: proving**" in body and "| routingPolicy answers groupError null |" in body
    assert body.endswith("<!-- through the seam -->\n")
    assert "a roster" in seen
    assert "name-guard: dry" not in out and "name-guard: ok" in out, out


def test_with_the_guard_unset_the_body_is_written_dry(monkeypatch, capsys):
    monkeypatch.delenv("NAME_GUARD_LIVE", raising=False)
    seen = _roster_read(monkeypatch)
    card = LeftCard(monkeypatch, DRE_8310)
    card.sweep(READ_AT)
    out = capsys.readouterr().out
    (body,) = card.github.bodies
    assert body.startswith("Proof record for DRE-8310\n") and "cause: out-of-reach" in body
    assert seen == []
    assert "name-guard: dry" in out, out


@pytest.mark.parametrize("which", OPENS)
def test_not_live_it_would_open_and_writes_nothing(monkeypatch, capsys, which):
    card = LeftCard(monkeypatch, LEFT[which])
    count = len(card.thread)
    tally = card.sweep(READ_AT, live=False)
    out = capsys.readouterr().out
    assert card.github.writes == [] and card.github.bodies == []
    assert f"would: open {which} — " in out, out
    assert opened_line(card, "would open") in out, out
    assert len(card.thread) == count and tally.failures == []


def test_a_refused_create_is_the_passes_failure_and_is_tried_again(monkeypatch, capsys):
    monkeypatch.delenv("NAME_GUARD_LIVE", raising=False)
    card = LeftCard(monkeypatch, DRE_9117)
    card.github.refuse = {"create": "HTTP 502: Bad Gateway"}
    count = len(card.thread)
    tally = card.sweep(READ_AT)
    capsys.readouterr()
    assert card.github.pr_writes() == ["create"] and card.github.pulls == []
    (failure,) = tally.failures
    assert "DRE-9117" in failure and "502" in failure
    assert len(card.thread) == count

    card.github.refuse = {}
    tally = card.sweep(READ_AT + timedelta(minutes=15))
    out = capsys.readouterr().out
    assert len(card.github.pulls) == 1 and tally.failures == []
    assert opened_line(card, "opened") in out
    assert card.github.open_bodies() == [record_body("DRE-9117")]


def _roster_unreadable(monkeypatch) -> None:
    import name_roster
    monkeypatch.setenv("NAME_GUARD_LIVE", "true")

    def unreadable(**kw):
        raise name_roster.RosterUnreadable("HTTP 403: Resource not accessible")
    monkeypatch.setattr(name_roster, "read", unreadable)


#: Every way the record's body may fail to land (DRE-9603, the critic's
#: finding on #1593): GitHub refuses the create, or the body write before a
#: reopen, or the name guard cannot read its roster. Each opens nothing, so
#: no pull request is ever open with the placeholder `_body`, and the next
#: pass, GitHub healthy, opens it with the record's body.
REFUSED = {
    "create": ([], {"create": "HTTP 502: Bad Gateway"}, "502"),
    "edit": ([{"number": 41, "state": "CLOSED", "mergedAt": None}],
             {"edit": "HTTP 502: Bad Gateway"}, "502"),
    "roster": ([], {}, "roster unreadable"),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_a_body_that_does_not_land_leaves_nothing_open_and_the_next_pass_lands_it(
        monkeypatch, capsys, case):
    pulls, refuse, said = REFUSED[case]
    monkeypatch.delenv("NAME_GUARD_LIVE", raising=False)
    if case == "roster":
        _roster_unreadable(monkeypatch)
    card = LeftCard(monkeypatch, DRE_9117)
    card.github.pulls = [dict(p) for p in pulls]
    card.github.refuse = dict(refuse)
    count = len(card.thread)
    tally = card.sweep(READ_AT)
    capsys.readouterr()
    assert card.github.open_bodies() == []
    assert "reopen" not in card.github.pr_writes()
    (failure,) = tally.failures
    assert "DRE-9117" in failure and said in failure, failure
    assert len(card.thread) == count

    # The next pass, GitHub and the roster healthy: the pull request opens
    # with the record's body, and the alarm is clear because the work is.
    monkeypatch.delenv("NAME_GUARD_LIVE", raising=False)
    card.github.refuse = {}
    tally = card.sweep(READ_AT + timedelta(minutes=15))
    out = capsys.readouterr().out
    assert tally.failures == []
    assert card.github.open_bodies() == [record_body("DRE-9117")]
    assert f"{proof_record_pr.TAG} " in out
    placeholder = proof_record_pr._body("DRE-9117", proof_record_pr.CARD_URL.format(
        identifier="DRE-9117"))
    assert placeholder not in card.github.bodies


BLOCKING = {
    "waiting": DRE_8312,
    "not-met": DRE_9117._replace(text=record_md(
        "DRE-9117", MET, "| The receipt is posted once | Not met. two receipts were posted |")),
}


@pytest.mark.parametrize("case", sorted(BLOCKING))
def test_a_record_with_a_blocking_row_is_not_opened(monkeypatch, capsys, case):
    left = BLOCKING[case]
    card = LeftCard(monkeypatch, left)
    count = len(card.thread)
    card.sweep(READ_AT)
    lines = _lines(capsys, left.card)
    assert card.github.writes == [], card.github.writes
    assert not any("can merge" in line for line in lines), lines
    if case == "waiting":
        # Held on its waiting rows, as on main.
        (hold,) = card.bodies()[count:]
        assert proof_record.time_only(hold) == datetime.fromisoformat(LATEST_STAMP["DRE-8312"])
    else:
        # A row a re-run may answer: re-run on its branch, as on main.
        assert card.fired == [("DRE-9117", proof_dispatch.BRANCH_RERUN_REASON.format(
            sha7=card.github.head[:7]))]


def test_a_record_with_no_criterion_table_is_not_opened(monkeypatch, capsys):
    left = DRE_9117._replace(text="# PROOF record — DRE-9117\n\n**Status: proving**\n\n"
                                  "The run stopped before its table.\n")
    card = LeftCard(monkeypatch, left)
    count = len(card.thread)
    tally = card.sweep(READ_AT)
    lines = _lines(capsys, "DRE-9117")
    assert card.github.writes == [] and len(card.thread) == count
    nothing = proof_dispatch.BRANCH_NOTHING_HELD.format(
        branch=branch_of("DRE-9117"), sha7=card.github.head[:7],
        why="the record has no criterion table")
    assert any(nothing in line for line in lines), lines
    assert tally.failures == []


def test_open_left_names_the_contract(capsys):
    assert proof_dispatch.BRANCH_OPENED == (
        "re-run: the record on {branch} at {sha7} can merge — {word} its pull request; "
        "the critic reads it next")
    assert (proof_record_pr.OPENED, proof_record_pr.REOPENED, proof_record_pr.KEPT_OPEN) == (
        "opened", "reopened", "kept-open")
    gh = BranchGitHub(DRE_9117)
    url = proof_record_pr.CARD_URL.format(identifier="DRE-9117")
    assert proof_record_pr.open_left(REPO, "DRE-9117", url, "PROOF: the group", DRE_9117.text,
                                     live=True, gh=gh.cli) == "opened"
    assert proof_record_pr.open_left(REPO, "DRE-9117", url, "PROOF: the group", DRE_9117.text,
                                     live=True, gh=gh.cli) == "kept-open"
    assert len(gh.created()) == 1
    out = capsys.readouterr().out
    assert f"{proof_record_pr.TAG} opened DRE-9117 — " in out
    assert f"{proof_record_pr.TAG} kept-open DRE-9117 — " in out
