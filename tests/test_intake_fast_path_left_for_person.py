"""RED-first: the fast path out of Intake leaves a card alone when a person is
already building it (DRE-11319).

THE INCIDENT, 2026-12-17. DRE-11311 was filed in Intake at 4:09 PM PT, labeled
`Bug`, and left there on purpose: a session was building it by hand, and its
work was DeltaSolv pull request #542. The critic confirmed its level P2 at 4:22
PM PT, the fast path moved it to Planning at 4:32 PM PT, the sweep started the
build at 5:06 PM PT, and the fleet opened DeltaSolv #544 for the same card.

So the fast path (`advance_urgent_intake`), for a confirmed bug and an Urgent
card alike, now leaves a card in Intake when either holds:

  1. it carries the `hand-built` label — read off the board snapshot, no
     request, checked with the epic and sent-back checks;
  2. an open pull request in any repository of `config/repo-map.json` names
     it — its head branch is `agent/DRE-<n>-…`, or its description closes the
     card. Every owner is searched, on that owner's own `GH_OPEN_PR_TOKEN_*`
     token, checked for reach first. An owner that could not be read leaves
     the card where it is, on the DEGRADED ledger and never the red one.

The card hears about it once, ever, keyed on a fixed phrase, and that note is
never the fast path's receipt: it spends no attempt and none of the fleet's
cap.

Run: cd bureau-pipeline && python3 -m pytest \\
         tests/test_intake_fast_path_left_for_person.py -v
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import groom_context  # noqa: E402
import reconcile  # noqa: E402
from test_bug_level_fast_path import FLEET, bug  # noqa: E402
from test_intake_urgent_fast_path import (  # noqa: E402,F401 — `console_key` is a fixture
    STANDING,
    Board,
    _fast_path_lines,
    _iso,
    _ship,
    _signed_exclusion,
    card,
    console_key,
    full_sweep,
    wired,
)

#: The real read, put back over conftest's "every owner read, none found".
_REAL_READ = getattr(reconcile, "urgent_open_pr_reader", None)

#: Every owner in `config/repo-map.json` today, with the token each one's mint
#: hands the Sweep step. A token is just a string the fake knows by name.
OWNERS = ("dreadnought-foundry", "EveryBite", "DeltaSolv")

#: 2026-12-17, Pacific (UTC-8): when DRE-11311 was filed and confirmed.
FILED = datetime(2026, 12, 18, 0, 9, tzinfo=UTC)      # 4:09 PM PT
CONFIRMED = datetime(2026, 12, 18, 0, 22, tzinfo=UTC)  # 4:22 PM PT


def _env(owner: str) -> str:
    """The name the Sweep step hands `owner`'s token under, spelled out here
    rather than derived, so the test also holds the name."""
    return {"dreadnought-foundry": "GH_OPEN_PR_TOKEN_DREADNOUGHT_FOUNDRY",
            "EveryBite": "GH_OPEN_PR_TOKEN_EVERYBITE",
            "DeltaSolv": "GH_OPEN_PR_TOKEN_DELTASOLV"}[owner]


def _token(owner: str) -> str:
    return f"tok-{owner.lower()}"


class GitHub:
    """GitHub, as the read sees it through `groom_context._gh_json`: each
    token's installation, the search, and one pull request's head branch.

    `reach` maps a token to the owners its installation can see (a missing
    token's installation cannot be read). `failing` are owners whose search
    errors. Every call is recorded with the token it went out on."""

    def __init__(self, prs=(), *, reach=None, failing=()):
        self.prs = list(prs)
        self.reach = ({_token(o): [o] for o in OWNERS} if reach is None
                      else reach)
        self.failing = set(failing)
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args, token=None):
        self.calls.append((list(args), token))
        if "installation/repositories" in args:
            if token not in self.reach:
                raise groom_context.ContextError("HTTP 401: Bad credentials")
            seen = self.reach[token]
            return json.dumps({"total_count": len(seen), "repositories": [
                {"full_name": f"{o}/somewhere"} for o in seen]})
        if "search/issues" in args:
            query = next(a[2:] for a in args if a.startswith("q="))
            owner = re.search(r"\buser:(\S+)", query).group(1)
            if owner in self.failing:
                raise groom_context.ContextError("HTTP 503: search unavailable")
            items = [self._item(pr) for pr in self.prs
                     if pr["owner"].lower() == owner.lower()
                     and self._matches(pr, query)]
            return json.dumps({"total_count": len(items), "items": items})
        pulls = re.fullmatch(r"repos/([^/]+)/([^/]+)/pulls/(\d+)", args[-1])
        if pulls:
            for pr in self.prs:
                if (pr["owner"], pr["repo"], str(pr["number"])) == pulls.groups():
                    return json.dumps({"head": {"ref": pr["head"], "repo": {
                        "full_name": f"{pr['owner']}/{pr['repo']}"}}})
        raise AssertionError(f"an unexpected GitHub call: {args}")

    @staticmethod
    def _matches(pr, query):
        if "is:open" not in query or pr.get("state", "open") != "open":
            return False
        head = re.search(r"\bhead:(\S+)", query)
        if head:
            return pr["head"].startswith(head.group(1))
        quoted = re.search(r'"([^"]+)"', query)
        text = f"{pr.get('title', '')}\n{pr.get('body', '')}"
        return bool(quoted) and quoted.group(1) in text

    @staticmethod
    def _item(pr):
        return {
            "number": pr["number"], "state": "open",
            "title": pr.get("title", ""), "body": pr.get("body", ""),
            "html_url": f"https://github.com/{pr['owner']}/{pr['repo']}/pull/{pr['number']}",
            "repository_url": f"https://api.github.com/repos/{pr['owner']}/{pr['repo']}",
            "pull_request": {"merged_at": None},
        }

    # --- what a test asserts on ---------------------------------------
    def searches(self, owner=None):
        out = []
        for args, token in self.calls:
            if "search/issues" not in args:
                continue
            query = next(a[2:] for a in args if a.startswith("q="))
            if owner is None or f"user:{owner}" in query:
                out.append((query, token))
        return out

    def reach_checks(self):
        return [token for args, token in self.calls
                if "installation/repositories" in args]


def pr(owner, repo, number, *, head, body="", title=""):
    return {"owner": owner, "repo": repo, "number": number, "head": head,
            "body": body, "title": title}


@pytest.fixture(autouse=True)
def _the_real_read(monkeypatch):
    """The standing card is set, every owner's token is handed over, and the
    read is the real one — over a fake GitHub each test supplies."""
    monkeypatch.setenv("GROOM_PROPOSAL_CARD", STANDING)
    monkeypatch.delenv("INTAKE_HOLD", raising=False)
    for owner in OWNERS:
        monkeypatch.setenv(_env(owner), _token(owner))
    monkeypatch.setattr(reconcile, "urgent_open_pr_reader", _REAL_READ, raising=False)
    monkeypatch.setattr(groom_context, "fleet_owners", lambda: list(OWNERS))
    reconcile._degraded.clear()
    yield
    reconcile._degraded.clear()


def sweep(board, github, **kw):
    with wired(board, **kw), mock.patch.object(
            reconcile.linear_ops, "viewer_id", return_value=FLEET), \
            mock.patch.object(groom_context, "_gh_json", side_effect=github):
        return reconcile.advance_urgent_intake()


def _notes(board, identifier):
    return [n["body"] for n in board.cards[identifier]["comments"]
            if reconcile.LEFT_FOR_PERSON_NOTE in n["body"]]


def _unread_notes(board, identifier):
    """The note a card gets when the sweep could not check every owner — a
    phrase of its own, so it never stands in for the note that names the
    pull request holding the card."""
    phrase = getattr(reconcile, "UNREAD_NOTE", None)
    assert phrase, "no UNREAD_NOTE phrase"
    return [n["body"] for n in board.cards[identifier]["comments"]
            if phrase in n["body"]]


def _hand_built(row):
    row["labels"]["nodes"].append({"name": reconcile.HAND_BUILT_LABEL})
    return row


def _dre_11311():
    """DRE-11311 as it stood at 4:32 PM PT on 2026-12-17: in Intake, labeled
    `Bug`, its level P2 confirmed by the pipeline at 4:22 PM PT."""
    return bug("DRE-11311", "P2", confirmed=CONFIRMED, created=FILED,
               updated=CONFIRMED)


def _deltasolv_542():
    return pr("DeltaSolv", "deltasolv", 542, head="sandbox-reset-after-correction",
              title="The sandbox's reset works after a corrected note",
              body="Resets the sandbox cleanly.\n\nCloses DRE-11311")


# --------------------------------------------------------------------------
# 1: THE REPLAY — DRE-11311, read from another repository's sweep
# --------------------------------------------------------------------------
def test_dre_11311_stays_in_intake_when_another_repos_sweep_finds_deltasolv_542(
        monkeypatch, capsys):
    """The sweep runs in a dreadnought-foundry repository, and the pull
    request that closes the card is in DeltaSolv: the read does not depend on
    where the sweep runs."""
    monkeypatch.setattr(reconcile, "REPO", "dreadnought-foundry/agent-bureau")
    board = Board([_dre_11311()])
    github = GitHub([_deltasolv_542()])
    assert sweep(board, github) == set()
    assert board.lane("DRE-11311") == "Intake"
    assert board.advances == []
    assert board.rule_comments("DRE-11311") == [], "no fast-path receipt"
    notes = _notes(board, "DRE-11311")
    assert len(notes) == 1, notes
    assert "DeltaSolv/deltasolv#542" in notes[0]
    # DeltaSolv was searched on DeltaSolv's own token.
    assert github.searches("DeltaSolv")
    assert {t for _q, t in github.searches("DeltaSolv")} == {_token("DeltaSolv")}
    lines = [ln for ln in _fast_path_lines(capsys.readouterr().out)
             if "DRE-11311" in ln]
    assert any("DeltaSolv/deltasolv#542" in ln for ln in lines), lines
    assert not reconcile._read_failures
    assert not reconcile._write_failures


# --------------------------------------------------------------------------
# 2: a `hand-built` card with no pull request yet — and no GitHub request
# --------------------------------------------------------------------------
def test_a_hand_built_bug_is_left_in_intake_with_no_github_request(capsys):
    board = Board([_hand_built(bug("DRE-201", "P2"))])
    github = GitHub()
    history = []
    real = board.gql_paged

    def spy(query, variables=None, **kw):
        if "history" in query:
            history.append(variables)
        return real(query, variables, **kw)

    board.gql_paged = spy
    assert sweep(board, github) == set()
    assert board.lane("DRE-201") == "Intake"
    assert board.advances == []
    assert github.calls == [], "the label is read off the snapshot"
    assert history == [], "checked before the history read"
    notes = _notes(board, "DRE-201")
    assert len(notes) == 1 and reconcile.HAND_BUILT_LABEL in notes[0], notes
    lines = _fast_path_lines(capsys.readouterr().out)
    assert any("DRE-201" in ln and reconcile.HAND_BUILT_LABEL in ln
               for ln in lines), lines


def test_a_hand_built_urgent_card_is_left_too():
    board = Board([_hand_built(card("DRE-202", raised=_ship() + timedelta(hours=2)))])
    github = GitHub()
    sweep(board, github)
    assert board.lane("DRE-202") == "Intake"
    assert github.calls == []


# --------------------------------------------------------------------------
# 3: an Urgent card that is not a bug, with an open `agent/DRE-<n>-` branch
# --------------------------------------------------------------------------
def test_an_urgent_card_with_an_open_agent_branch_pull_request_is_left(capsys):
    board = Board([card("DRE-120", raised=_ship() + timedelta(hours=2))])
    github = GitHub([pr("dreadnought-foundry", "agent-bureau", 77,
                        head="agent/DRE-120-the-fix",
                        title="feat(DRE-120): the fix",
                        body="Card: https://linear.app/x/issue/DRE-120")])
    assert sweep(board, github) == set()
    assert board.lane("DRE-120") == "Intake"
    assert board.advances == []
    notes = _notes(board, "DRE-120")
    assert len(notes) == 1 and "dreadnought-foundry/agent-bureau#77" in notes[0]
    lines = _fast_path_lines(capsys.readouterr().out)
    assert any("DRE-120" in ln and "dreadnought-foundry/agent-bureau#77" in ln
               for ln in lines), lines


def test_an_agent_branch_with_no_mention_in_the_text_is_still_found():
    """The branch search finds a pull request whose title and body never
    name the card."""
    board = Board([card("DRE-121", raised=_ship() + timedelta(hours=2))])
    github = GitHub([pr("EveryBite", "atlas", 9, head="agent/DRE-121-quiet")])
    sweep(board, github)
    assert board.lane("DRE-121") == "Intake"
    assert "EveryBite/atlas#9" in _notes(board, "DRE-121")[0]


# --------------------------------------------------------------------------
# 4: a confirmed bug with neither still leaves Intake
# --------------------------------------------------------------------------
def test_a_confirmed_bug_with_neither_still_moves_to_planning():
    board = Board([bug("DRE-101", "P2")])
    github = GitHub()
    assert sweep(board, github) == {"DRE-101"}
    assert board.lane("DRE-101") == "Planning"
    assert _notes(board, "DRE-101") == []
    for owner in OWNERS:
        assert github.searches(owner), f"{owner} was never searched"


def test_a_pull_request_that_only_mentions_the_card_does_not_hold_it():
    """A mention is not a closing line, and a branch that is not the card's
    is not its branch: the card moves as it does today."""
    board = Board([bug("DRE-101", "P2")])
    github = GitHub([
        pr("DeltaSolv", "deltasolv", 5, head="something-else",
           body="Related to DRE-101, and closes DRE-1010."),
        pr("dreadnought-foundry", "foundry", 6, head="agent/DRE-1010-other",
           body="see DRE-101"),
    ])
    assert sweep(board, github) == {"DRE-101"}
    assert _notes(board, "DRE-101") == []


# --------------------------------------------------------------------------
# 5: a missing token is an unread owner — never a search on another token
# --------------------------------------------------------------------------
def test_with_every_other_token_set_an_unset_open_pr_token_leaves_the_owner_unread(
        monkeypatch, capsys):
    for name in ("GH_TOKEN", "GH_READ_TOKEN", "GH_SIBLING_READ_TOKEN"):
        monkeypatch.setenv(name, f"{name.lower()}-value")
    monkeypatch.delenv("GH_OPEN_PR_TOKEN_DREADNOUGHT_FOUNDRY", raising=False)
    board = Board([bug("DRE-101", "P2")])
    github = GitHub()
    assert sweep(board, github) == set()
    assert board.lane("DRE-101") == "Intake"
    assert github.searches("dreadnought-foundry") == [], "searched on some token"
    out = capsys.readouterr().out
    lines = [ln for ln in _fast_path_lines(out) if "DRE-101" in ln]
    assert any("dreadnought-foundry" in ln for ln in lines), lines
    assert any(ln.startswith("DEGRADED:") and "dreadnought-foundry" in ln
               for ln in out.splitlines()), out
    assert "dreadnought-foundry" in _unread_notes(board, "DRE-101")[0]
    assert _notes(board, "DRE-101") == [], "nobody is building it"
    assert not reconcile._read_failures


def test_a_token_whose_installation_cannot_see_its_owner_is_never_searched(capsys):
    reach = {_token(o): [o] for o in OWNERS}
    reach[_token("EveryBite")] = ["DeltaSolv"]
    board = Board([bug("DRE-101", "P2")])
    github = GitHub(reach=reach)
    assert sweep(board, github) == set()
    assert board.lane("DRE-101") == "Intake"
    assert github.searches("EveryBite") == []
    out = capsys.readouterr().out
    assert any("DRE-101" in ln and "EveryBite" in ln
               for ln in _fast_path_lines(out)), out
    assert not reconcile._read_failures


def test_an_installation_that_cannot_be_read_leaves_its_owner_unread():
    reach = {_token(o): [o] for o in OWNERS}
    del reach[_token("DeltaSolv")]
    board = Board([bug("DRE-101", "P2")])
    github = GitHub(reach=reach)
    sweep(board, github)
    assert board.lane("DRE-101") == "Intake"
    assert github.searches("DeltaSolv") == []
    assert "DeltaSolv" in _unread_notes(board, "DRE-101")[0]
    assert _notes(board, "DRE-101") == []


# --------------------------------------------------------------------------
# 6: a search that fails degrades; it never turns the run red
# --------------------------------------------------------------------------
def test_a_failed_search_leaves_the_card_and_is_degraded_never_red(capsys):
    board = Board([bug("DRE-101", "P2")])
    github = GitHub(failing={"DeltaSolv"})
    assert sweep(board, github) == set()
    assert board.lane("DRE-101") == "Intake"
    assert board.advances == []
    out = capsys.readouterr().out
    assert any("DRE-101" in ln and "DeltaSolv" in ln
               for ln in _fast_path_lines(out)), out
    degraded = [ln for ln in out.splitlines() if ln.startswith("DEGRADED:")]
    assert any("DeltaSolv" in ln for ln in degraded), degraded
    assert not reconcile._read_failures
    assert not reconcile._write_failures


def test_a_whole_sweep_with_an_unread_owner_exits_green(monkeypatch):
    board = Board([bug("DRE-101", "P2")])
    github = GitHub(failing={"DeltaSolv"})
    with mock.patch.object(reconcile.linear_ops, "viewer_id", return_value=FLEET), \
            mock.patch.object(groom_context, "_gh_json", side_effect=github), \
            mock.patch.object(reconcile, "refresh_stale_merge_refs"):
        # The stale-merge-ref phase reads live pull requests on the ambient
        # token, and is not what this test is about.
        with full_sweep(board):
            pass  # a red exit raises SystemExit out of `main()`
    assert board.lane("DRE-101") == "Intake"
    assert not reconcile._read_failures
    assert any("DeltaSolv" in entry for entry in reconcile._degraded)


# --------------------------------------------------------------------------
# 7: one note, ever — and never a receipt
# --------------------------------------------------------------------------
def test_two_passes_post_exactly_one_note_and_spend_no_attempt():
    board = Board([bug("DRE-101", "P2")])
    github = GitHub(failing={"DeltaSolv"})
    sweep(board, github)
    board.age(60)
    sweep(board, github)
    notes = _unread_notes(board, "DRE-101")
    assert len(notes) == 1, notes
    assert not notes[0].lstrip().startswith(reconcile.URGENT_FAST_PATH_OPENER)
    assert f"{reconcile.URGENT_FAST_PATH_OPENER}:" not in notes[0]
    assert reconcile.URGENT_FAST_PATH_OPENER not in notes[0]
    assert not reconcile._is_urgent_receipt(notes[0])
    assert board.rule_comments("DRE-101") == [], "the attempts count stays at 0"
    with wired(board):
        assert "DRE-101" not in reconcile._recent_urgent_moves(datetime.now(UTC))
    # Once every owner is read and nothing names it, the next pass moves it
    # as its FIRST attempt.
    sweep(board, GitHub())
    assert board.lane("DRE-101") == "Planning"
    receipts = board.rule_comments("DRE-101")
    assert len(receipts) == 1, receipts
    assert "This is attempt" not in receipts[0], receipts


def test_a_comment_read_that_fails_posts_nothing_and_still_leaves_the_card():
    board = Board([_hand_built(bug("DRE-201", "P2"))])

    def refused(identifier):
        raise reconcile.linear_ops.LinearError("HTTP 500")

    board.comment_bodies = refused
    sweep(board, GitHub())
    assert board.lane("DRE-201") == "Intake"
    assert board.posted == []


def test_a_note_already_in_the_thread_is_not_posted_again():
    row = _hand_built(bug("DRE-201", "P2"))
    row["comments"].append({
        "body": f"Something said {reconcile.LEFT_FOR_PERSON_NOTE} long ago.",
        "createdAt": _iso(datetime.now(UTC) - timedelta(days=3)),
        "user": {"id": FLEET}})
    board = Board([row])
    sweep(board, GitHub())
    assert board.posted == []


# --------------------------------------------------------------------------
# 8: cost — no eligible card, no GitHub request; one reach check a pass
# --------------------------------------------------------------------------
def test_a_pass_with_no_eligible_card_makes_no_github_request():
    board = Board([card("DRE-301", priority=3), bug("DRE-302", "P4")])
    github = GitHub()
    sweep(board, github)
    assert github.calls == []


def test_a_card_the_ceo_excluded_makes_no_github_request(console_key):
    board = Board([bug("DRE-301", "P2")], standing=[_signed_exclusion("DRE-301")])
    github = GitHub()
    sweep(board, github)
    assert board.lane("DRE-301") == "Intake"
    assert github.calls == []


def test_the_reach_check_runs_once_a_pass_not_once_a_card():
    board = Board([bug("DRE-101", "P2"), bug("DRE-102", "P2")])
    github = GitHub()
    sweep(board, github)
    assert sorted(github.reach_checks()) == sorted(_token(o) for o in OWNERS)


def test_a_card_left_for_a_person_takes_no_slot_under_the_cap():
    rows = [bug(f"DRE-{n}", "P2", confirmed=_ship() + timedelta(hours=n - 400))
            for n in (401, 402, 403, 404)]
    board = Board(rows)
    github = GitHub([pr("DeltaSolv", "deltasolv", 1, head="by-hand",
                        body="Fixes DRE-401")])
    moved = sweep(board, github)
    assert board.lane("DRE-401") == "Intake"
    assert moved == {"DRE-402", "DRE-403", "DRE-404"}


# --------------------------------------------------------------------------
# 9: an owner that could not be read is said as that — never as a person
# --------------------------------------------------------------------------
def test_an_unread_pass_says_so_and_never_claims_a_person_is_building_it():
    board = Board([bug("DRE-101", "P2")])
    sweep(board, GitHub(failing={"DeltaSolv"}))
    unread = _unread_notes(board, "DRE-101")
    assert len(unread) == 1, unread
    assert reconcile.LEFT_FOR_PERSON_NOTE not in unread[0]
    assert "person building it" not in unread[0]
    assert "DeltaSolv" in unread[0]
    assert not reconcile._is_urgent_receipt(unread[0])
    assert _notes(board, "DRE-101") == []


def test_the_true_note_still_lands_after_an_unread_pass():
    """The unread note is keyed on its own phrase, so the note that names the
    pull request actually holding the card is posted once that is read."""
    board = Board([bug("DRE-101", "P2")])
    sweep(board, GitHub(failing={"DeltaSolv"}))
    board.age(60)
    sweep(board, GitHub([pr("DeltaSolv", "deltasolv", 3, head="agent/DRE-101-x")]))
    assert board.lane("DRE-101") == "Intake"
    notes = _notes(board, "DRE-101")
    assert len(notes) == 1 and "DeltaSolv/deltasolv#3" in notes[0], notes
    assert len(_unread_notes(board, "DRE-101")) == 1


# --------------------------------------------------------------------------
# 10: the read goes only as far down the list as the sweep could move
# --------------------------------------------------------------------------
def _many(count):
    """`count` confirmed P2 bugs, DRE-401 the oldest-confirmed."""
    return [bug(f"DRE-{n}", "P2", confirmed=_ship() + timedelta(hours=n - 400))
            for n in range(401, 401 + count)]


def _asked(github):
    """The cards a search went out for, in no order."""
    return {re.search(r"DRE-\d+", q).group(0) for q, _t in github.searches()}


def test_sixteen_eligible_cards_are_searched_only_as_far_as_the_cap():
    """URGENT_SWEEP_CAP bounds the moves, so it bounds the read: with sixteen
    eligible cards the pass searches only the three it moves — at most two
    searches per card per owner, six on each owner's token, inside GitHub's
    30-a-minute search limit."""
    cap = reconcile.URGENT_SWEEP_CAP
    board = Board(_many(16))
    github = GitHub()
    moved = sweep(board, github)
    assert moved == {"DRE-401", "DRE-402", "DRE-403"}
    assert _asked(github) == moved
    for owner in OWNERS:
        assert len(github.searches(owner)) <= 2 * cap, (
            owner, len(github.searches(owner)))
    assert len(github.searches()) <= 2 * cap * len(OWNERS)
    assert sorted(github.reach_checks()) == sorted(_token(o) for o in OWNERS)


def test_a_card_held_by_a_person_reads_the_next_one_and_no_further():
    board = Board(_many(16))
    github = GitHub([pr("DeltaSolv", "deltasolv", 1, head="by-hand",
                        body="Fixes DRE-401")])
    moved = sweep(board, github)
    assert moved == {"DRE-402", "DRE-403", "DRE-404"}
    assert _asked(github) == {"DRE-401", "DRE-402", "DRE-403", "DRE-404"}
    assert len(_notes(board, "DRE-401")) == 1
    assert all(_notes(board, f"DRE-{n}") == [] for n in range(402, 417))


def test_an_unread_owner_stops_the_search_and_notes_only_the_cards_in_reach(capsys):
    """Once an owner could not be read nothing moves this pass, so no further
    search is made; only the cards the pass would have moved hear why."""
    board = Board(_many(16))
    github = GitHub(failing={"DeltaSolv"})
    assert sweep(board, github) == set()
    assert board.advances == []
    assert _asked(github) == {"DRE-401"}
    assert len(github.searches("DeltaSolv")) == 1
    noted = sorted(i for i in board.cards
                   if i.startswith("DRE-4") and _unread_notes(board, i))
    assert noted == ["DRE-401", "DRE-402", "DRE-403"], noted
    assert all(_notes(board, i) == [] for i in board.cards)
    assert not reconcile._read_failures
