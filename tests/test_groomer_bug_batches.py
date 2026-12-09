"""RED-first: the groomer batches P3 to P5 bugs with the other bugs of their
repo, placed by their CONFIRMED level and never their Linear priority
(DRE-9970).

  * every parentless Bug card at a confirmed P3, P4 or P5 in one repo is ONE
    unit, keyed `bugs:<repo>` — P3 first, then P4, then P5, oldest first
    inside a level — sequenced in the band for everything that is neither
    Urgent nor High, its age its newest member;
  * each of the unit's rows says it is batched with the other bugs of its
    repo, and how many;
  * a Bug card's Linear priority is not read: a confirmed P0, P1 or P2 ranks
    in the Urgent band, a confirmed P3 to P5 in the rest;
  * a Bug card with no confirmed level — no label, or a label no PIPELINE
    receipt confirms — is left off the Planning list and named under the
    cards that could not be ranked, `waiting for its bug level`;
  * the levels come from `bug_level.confirmed_level` and
    `bug_level.batched_by_groomer`, over comment windows read through
    `door_reads.cards` — never `level_of`;
  * a bug inside an epic stays in its epic's unit.

Run: cd bureau-pipeline && python3 -m pytest tests/test_groomer_bug_batches.py -v
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import bug_level  # noqa: E402
import bureau_read  # noqa: E402
import groom_judgement  # noqa: E402
import groomer  # noqa: E402

NOW = "2026-12-09T12:00:00Z"
BASE = datetime.fromisoformat(NOW.replace("Z", "+00:00"))
FLEET = "user-the-fleet"
SOMEONE = "user-somebody-else"
RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/1"

CYCLES = [
    {"number": 12, "id": "cyc-12", "startsAt": "2026-12-14T07:00:00.000Z",
     "endsAt": "2026-12-28T07:00:00.000Z"},
    {"number": 13, "id": "cyc-13", "startsAt": "2026-12-28T07:00:00.000Z",
     "endsAt": "2027-01-11T07:00:00.000Z"},
]


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------
def ago(days: float) -> str:
    return (BASE - timedelta(days=days)).isoformat().replace("+00:00", "Z")


def card(identifier, *, repo="alpha", days=1, priority=0, parent=None,
         labels=()):
    return {
        "identifier": identifier,
        "title": f"{identifier} does a thing",
        "description": "",
        "createdAt": ago(days),
        "priority": priority,
        "state": {"name": "Intake"},
        "labels": {"nodes": [{"name": f"repo:{repo}"},
                             {"name": "agent:engineer"},
                             *({"name": n} for n in labels)]},
        "parent": ({"identifier": parent, "title": f"[EPIC] {parent}",
                    "state": {"name": "Planning"}} if parent else None),
        "project": None,
        "cycle": None,
        "inverseRelations": {"nodes": []},
    }


def bug(identifier, level=None, *, repo="alpha", days=1, priority=0,
        parent=None):
    """A Bug card carrying `bug-level:<level>` (none when `level` is None)."""
    labels = [bug_level.BUG_LABEL]
    if level:
        labels.append(bug_level.LEVEL_LABEL[level])
    return card(identifier, repo=repo, days=days, priority=priority,
                parent=parent, labels=labels)


def receipt(level, *, by=FLEET, minute=0):
    return {"body": f"{bug_level.RECEIPT} {level} · set by triage · run {RUN}",
            "createdAt": f"2026-12-09T10:{minute:02d}:00.000Z",
            "user": {"id": by}}


def window(*comments):
    """A comment window as Linear answers it: newest first."""
    return {"nodes": list(reversed(comments))}


def confirmed(cards, levels: dict, *, by=FLEET):
    """Mark `cards` with each Bug card's level confirmed by a PIPELINE
    receipt (`levels`: `{identifier: level}`); a Bug card not named in it has
    an empty window."""
    windows = {c["identifier"]: (window(receipt(levels[c["identifier"]], by=by))
                                 if c["identifier"] in levels else window())
               for c in cards if bug_level.is_bug(c)}
    groomer.mark_bug_levels(cards, FLEET, windows)
    return cards


def the_four_bugs_and_two_others():
    """The criterion's population: two confirmed P4s and one confirmed P3 of
    `alpha`, one confirmed P5 of `beta`, and two cards that are not bugs."""
    cards = [
        bug("DRE-101", "P4", repo="alpha", days=9),
        bug("DRE-102", "P4", repo="alpha", days=2),
        bug("DRE-103", "P3", repo="alpha", days=5),
        bug("DRE-104", "P5", repo="beta", days=4),
        card("DRE-105", repo="alpha", days=3),
        card("DRE-106", repo="beta", days=6),
    ]
    return confirmed(cards, {"DRE-101": "P4", "DRE-102": "P4",
                             "DRE-103": "P3", "DRE-104": "P5"})


def by_key(unit_list):
    return {u["key"]: u for u in unit_list}


def positions(proposal):
    return [r["identifier"] for r in
            sorted(proposal["outcomes"]["now"], key=lambda r: r["position"])]


# --------------------------------------------------------------------------
# the bug unit
# --------------------------------------------------------------------------
def test_the_bugs_of_one_repo_are_one_unit_p3_first():
    units = by_key(groomer.units(the_four_bugs_and_two_others()))
    assert sorted(units) == ["DRE-105", "DRE-106", "bugs:alpha", "bugs:beta"]
    # P3 first, then the two P4s oldest first.
    assert units["bugs:alpha"]["cards"] == ["DRE-103", "DRE-101", "DRE-102"]
    assert units["bugs:beta"]["cards"] == ["DRE-104"]
    assert units["DRE-105"]["cards"] == ["DRE-105"]


def test_the_unit_key_is_bugs_and_the_repo_groomer_reads():
    units = by_key(groomer.units(the_four_bugs_and_two_others()))
    for key in ("bugs:alpha", "bugs:beta"):
        unit = units[key]
        assert key == groomer.BUG_UNIT_PREFIX + unit["repo"]
        assert unit["epic"] is None


def test_the_levels_order_p3_then_p4_then_p5_oldest_first_inside_each():
    cards = confirmed([bug("DRE-201", "P5", days=1),
                       bug("DRE-202", "P4", days=3),
                       bug("DRE-203", "P3", days=1),
                       bug("DRE-204", "P3", days=8),
                       bug("DRE-205", "P4", days=6)],
                      {"DRE-201": "P5", "DRE-202": "P4", "DRE-203": "P3",
                       "DRE-204": "P3", "DRE-205": "P4"})
    unit = by_key(groomer.units(cards))["bugs:alpha"]
    assert unit["cards"] == ["DRE-204", "DRE-203", "DRE-205", "DRE-202",
                             "DRE-201"]
    rows = [r for r in groomer.sequence(cards) if r["unit"] == "bugs:alpha"]
    assert [r["identifier"] for r in rows] == unit["cards"]


def test_the_unit_sequences_in_the_rest_band_aged_by_its_newest_member():
    unit = by_key(groomer.units(the_four_bugs_and_two_others()))["bugs:alpha"]
    assert unit["band"] == groomer.BAND_OLDER
    assert unit["priority"] == 0
    assert unit["created"] == ago(2)


def test_a_confirmed_p4_child_of_an_epic_stays_in_its_epics_unit():
    cards = confirmed([bug("DRE-301", "P4", days=3, parent="DRE-300"),
                       card("DRE-302", days=2, parent="DRE-300"),
                       bug("DRE-303", "P4", days=1)],
                      {"DRE-301": "P4", "DRE-303": "P4"})
    units = by_key(groomer.units(cards))
    assert sorted(units) == ["DRE-300", "bugs:alpha"]
    assert units["DRE-300"]["cards"] == ["DRE-301", "DRE-302"]
    assert units["bugs:alpha"]["cards"] == ["DRE-303"]


def test_a_label_no_receipt_confirms_places_nothing():
    # The labels alone — a filer's, or typed by hand — and no PIPELINE
    # receipt: no bug unit, because `level_of` is never read.
    cards = [bug("DRE-401", "P4", days=2), bug("DRE-402", "P4", days=1)]
    confirmed(cards, {"DRE-401": "P4", "DRE-402": "P4"}, by=SOMEONE)
    units = by_key(groomer.units(cards))
    assert "bugs:alpha" not in units
    unmarked = [bug("DRE-403", "P4", days=2), bug("DRE-404", "P4", days=1)]
    assert "bugs:alpha" not in by_key(groomer.units(unmarked))


def test_the_groomer_calls_the_confirmed_readers_and_never_level_of(
        monkeypatch):
    calls = []
    real_batched = bug_level.batched_by_groomer
    real_confirmed = bug_level.confirmed_level

    def batched(c, viewer):
        calls.append(("batched", c["identifier"], viewer))
        return real_batched(c, viewer)

    def confirmed_level(c, viewer):
        calls.append(("confirmed", c["identifier"], viewer))
        return real_confirmed(c, viewer)

    monkeypatch.setattr(bug_level, "batched_by_groomer", batched)
    monkeypatch.setattr(bug_level, "confirmed_level", confirmed_level)
    the_four_bugs_and_two_others()
    assert ("batched", "DRE-101", FLEET) in calls
    assert ("confirmed", "DRE-103", FLEET) in calls
    # Only Bug cards are asked.
    assert not any(c[1] in ("DRE-105", "DRE-106") for c in calls)
    source = (ROOT / "scripts" / "groomer.py").read_text(encoding="utf-8")
    assert "level_of(" not in source


# --------------------------------------------------------------------------
# the proposal
# --------------------------------------------------------------------------
def test_the_alpha_bugs_sit_together_in_one_cycle_and_name_their_batch():
    proposal = groomer.propose(the_four_bugs_and_two_others(), cycles=CYCLES,
                               capacity=20, now=NOW)
    order = positions(proposal)
    alpha = ["DRE-103", "DRE-101", "DRE-102"]
    start = order.index("DRE-103")
    assert order[start:start + 3] == alpha
    rows = {r["identifier"]: r for r in proposal["outcomes"]["now"]}
    assert len({rows[i]["cycle"] for i in alpha}) == 1
    for identifier in alpha:
        assert rows[identifier]["unit"] == "bugs:alpha"
        reason = rows[identifier]["reason"]
        assert "batched with the other bugs of alpha" in reason, reason
        assert "3 bugs" in reason, reason
    beta = rows["DRE-104"]["reason"]
    assert "batched with the other bugs of beta" in beta
    assert "1 bug" in beta
    # A card that is not a bug says nothing of a batch.
    assert "bugs of" not in rows["DRE-105"]["reason"]
    text = groomer.render_proposal(proposal)
    for identifier in alpha:
        line = next(ln for ln in text.splitlines()
                    if ln.startswith("| ") and f"| {identifier} |" in ln)
        assert "batched with the other bugs of alpha" in line


def test_the_unit_is_never_split_across_cycles():
    proposal = groomer.propose(the_four_bugs_and_two_others(), cycles=CYCLES,
                               capacity=2, now=NOW, batch_cycles=2)
    cycles = {r["identifier"]: r.get("cycle") for r in proposal["sequence"]}
    assert len({cycles[i] for i in ("DRE-101", "DRE-102", "DRE-103")}) == 1


def test_a_judged_row_still_names_its_batch():
    cards = the_four_bugs_and_two_others()
    judgement = {c["identifier"]: groom_judgement.Verdict(
        "now", "worth doing this cycle") for c in cards}
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW,
                               judgement=judgement)
    rows = {r["identifier"]: r for r in proposal["outcomes"]["now"]}
    reason = rows["DRE-101"]["reason"]
    assert "batched with the other bugs of alpha" in reason
    assert "3 bugs" in reason
    assert "worth doing this cycle" in reason


def test_the_alpha_unit_moves_through_the_drain_record_as_one():
    proposal = groomer.propose(the_four_bugs_and_two_others(), cycles=CYCLES,
                               capacity=20, now=NOW)
    parsed = groomer.parse_proposal_comment(groomer.proposal_comment(proposal))
    order = [row["identifier"] for row in parsed["batch"]]
    start = order.index("DRE-103")
    assert order[start:start + 3] == ["DRE-103", "DRE-101", "DRE-102"]


# --------------------------------------------------------------------------
# the level replaces Linear's priority for a Bug card
# --------------------------------------------------------------------------
@pytest.mark.parametrize("level", ["P3", "P4", "P5"])
def test_a_confirmed_low_level_bug_at_urgent_ranks_in_the_rest(level):
    cards = confirmed([bug("DRE-501", level, priority=groomer.URGENT)],
                      {"DRE-501": level})
    assert groomer._priority(cards[0]) == 0
    rows = groomer.sequence(cards)
    assert rows[0]["band"] == groomer.BAND_OLDER


@pytest.mark.parametrize("level", ["P0", "P1", "P2"])
def test_a_confirmed_high_level_bug_with_no_priority_ranks_urgent(level):
    cards = confirmed([bug("DRE-502", level, priority=0),
                       card("DRE-503", priority=groomer.HIGH, days=0)],
                      {"DRE-502": level})
    assert groomer._priority(cards[0]) == groomer.URGENT
    rows = groomer.sequence(cards)
    assert [r["identifier"] for r in rows] == ["DRE-502", "DRE-503"]
    assert rows[0]["band"] == groomer.BAND_URGENT


def test_an_unconfirmed_p2_label_is_not_ranked_urgent_and_waits():
    # `bug-level:P2` with no PIPELINE receipt — the receipt is somebody
    # else's — at Linear priority Urgent.
    cards = [bug("DRE-601", "P2", priority=groomer.URGENT, days=0),
             card("DRE-602", days=1)]
    confirmed(cards, {"DRE-601": "P2"}, by=SOMEONE)
    assert groomer._priority(cards[0]) == 0
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW)
    assert positions(proposal) == ["DRE-602"]
    assert proposal["bug_level_waiting"] == ["DRE-601"]
    seq = {r["identifier"]: r for r in proposal["sequence"]}
    assert seq["DRE-601"]["band"] != groomer.BAND_URGENT
    assert seq["DRE-601"]["outcome"] == "not-now"
    assert seq["DRE-601"]["reason"] == groomer.BUG_LEVEL_WAITING
    text = groomer.render_proposal(proposal)
    section = text.split("## Could not rank — needs a person", 1)[1]
    assert "- DRE-601 · DRE-601 does a thing — waiting for its bug level" \
        in section


def test_a_bug_with_no_level_waits_the_same_way():
    cards = [bug("DRE-701", None, days=0), card("DRE-702", days=1)]
    confirmed(cards, {})
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW)
    assert positions(proposal) == ["DRE-702"]
    assert proposal["bug_level_waiting"] == ["DRE-701"]
    later = {r["identifier"]: r for r in proposal["outcomes"]["not-now"]}
    assert later["DRE-701"]["reason"] == "waiting for its bug level"
    assert later["DRE-701"]["reconsidered_in"] is None
    assert "waiting for its bug level" in groomer.render_proposal(proposal)


def test_an_unmarked_bug_waits_rather_than_ranking_by_its_priority():
    # A Bug card the levels were never read for is unconfirmed: the side
    # every doubt reads to.
    cards = [bug("DRE-801", "P1", priority=groomer.URGENT, days=0),
             card("DRE-802", days=1)]
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW)
    assert positions(proposal) == ["DRE-802"]
    assert proposal["bug_level_waiting"] == ["DRE-801"]


def test_the_waiting_section_renders_on_a_rules_only_run():
    cards = [bug("DRE-901", None, days=0)]
    confirmed(cards, {})
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW)
    assert proposal["judgement"]["enabled"] is False
    text = groomer.render_proposal(proposal)
    assert "## Could not rank — needs a person" in text
    assert "DRE-901" in text.split("## Could not rank — needs a person", 1)[1]


def test_a_population_with_no_bug_carries_no_bug_key():
    cards = [card("DRE-951", days=0), card("DRE-952", days=1)]
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW)
    assert "bug_level_waiting" not in proposal
    for row in proposal["sequence"] + proposal["outcomes"]["now"]:
        assert "bug_batch" not in row


def test_an_unconfirmed_bug_child_of_an_epic_stays_with_its_siblings():
    # Only the cards the bug unit would place wait for a level: a bug inside
    # an epic is placed by its epic's unit, and the unit never splits.
    cards = [bug("DRE-1001", None, days=3, parent="DRE-1000"),
             card("DRE-1002", days=2, parent="DRE-1000"),
             card("DRE-1003", days=1)]
    confirmed(cards, {})
    units = by_key(groomer.units(cards))
    assert units["DRE-1000"]["cards"] == ["DRE-1001", "DRE-1002"]
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW)
    assert "bug_level_waiting" not in proposal
    batch = positions(proposal)
    assert "DRE-1001" in batch and "DRE-1002" in batch
    for row in proposal["sequence"]:
        assert row["reason"] != groomer.BUG_LEVEL_WAITING
    assert not groomer.waits_for_level(cards[0], cards)


def test_an_unconfirmed_bug_that_is_a_parent_stays_with_its_children():
    cards = [bug("DRE-1100", None, days=5),
             card("DRE-1101", days=2, parent="DRE-1100")]
    confirmed(cards, {})
    units = by_key(groomer.units(cards))
    assert units["DRE-1100"]["cards"] == ["DRE-1100", "DRE-1101"]
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW)
    assert "bug_level_waiting" not in proposal
    assert sorted(positions(proposal)) == ["DRE-1100", "DRE-1101"]
    assert not groomer.waits_for_level(cards[0], cards)


def test_a_parentless_unconfirmed_bug_still_waits_beside_an_epic():
    cards = [bug("DRE-1201", None, days=1),
             bug("DRE-1202", None, days=2, parent="DRE-1200"),
             card("DRE-1203", days=3, parent="DRE-1200")]
    confirmed(cards, {})
    assert groomer.waits_for_level(cards[0], cards)
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW)
    assert proposal["bug_level_waiting"] == ["DRE-1201"]
    assert sorted(positions(proposal)) == ["DRE-1202", "DRE-1203"]


def test_a_held_bug_waiting_for_its_level_keeps_the_holds_words():
    cards = [bug("DRE-1301", None, days=1), card("DRE-1302", days=2)]
    confirmed(cards, {})
    proposal = groomer.propose(cards, cycles=CYCLES, capacity=20, now=NOW,
                               held_cards=["DRE-1301"])
    assert proposal["bug_level_waiting"] == ["DRE-1301"]
    assert positions(proposal) == ["DRE-1302"]
    seq = {r["identifier"]: r for r in proposal["sequence"]}
    assert seq["DRE-1301"]["held"] is True
    for rows in (proposal["sequence"], proposal["outcomes"]["not-now"]):
        row = {r["identifier"]: r for r in rows}["DRE-1301"]
        assert row["reason"] == (f"{groomer.HELD_BEFORE_WORDS} — "
                                 f"{groomer.BUG_LEVEL_WAITING}")


# --------------------------------------------------------------------------
# the read
# --------------------------------------------------------------------------
class FakeLinear:
    def __init__(self, viewer=FLEET, fail=False):
        self.viewer = viewer
        self.fail = fail
        self.asked = 0

    def viewer_id(self):
        self.asked += 1
        if self.fail:
            raise RuntimeError("Linear 503")
        return self.viewer


def test_the_read_asks_door_reads_cards_for_the_bug_cards_alone(monkeypatch):
    cards = [bug("DRE-111", "P4", days=2), card("DRE-112", days=1),
             bug("DRE-113", "P3", days=1)]
    seen = []

    def door(ids, *, max_age, comments=50, lops=None, **kw):
        seen.append((list(ids), max_age, comments, lops))
        return [{"identifier": "DRE-113",
                 "comments": window(receipt("P3"))},
                {"identifier": "DRE-111",
                 "comments": window(receipt("P4"))}]

    monkeypatch.setattr(groomer.door_reads, "cards", door)
    lops = FakeLinear()
    result = groomer.read_bug_levels(cards, lops=lops)
    assert seen == [(["DRE-111", "DRE-113"], bureau_read.BOARD_MAX_AGE, 50,
                     lops)]
    assert lops.asked == 1
    assert result["confirmed"] == {"DRE-111": "P4", "DRE-113": "P3"}
    assert by_key(groomer.units(cards))["bugs:alpha"]["cards"] == [
        "DRE-113", "DRE-111"]
    # The population cards carry no comment window of their own afterwards.
    assert all("comments" not in c for c in cards)


def test_no_bug_card_means_no_read(monkeypatch):
    def door(*a, **k):
        raise AssertionError("no Bug card, so nothing is read")

    monkeypatch.setattr(groomer.door_reads, "cards", door)
    lops = FakeLinear()
    groomer.read_bug_levels([card("DRE-121"), card("DRE-122")], lops=lops)
    assert lops.asked == 0


def test_a_failed_read_leaves_every_bug_unconfirmed(monkeypatch, capsys):
    def door(*a, **k):
        raise RuntimeError("Linear 503")

    monkeypatch.setattr(groomer.door_reads, "cards", door)
    cards = [bug("DRE-131", "P4", days=1)]
    result = groomer.read_bug_levels(cards, lops=FakeLinear())
    assert result["confirmed"] == {}
    assert result["waiting"] == ["DRE-131"]
    assert "bugs:alpha" not in by_key(groomer.units(cards))
    assert "DRE-131" in capsys.readouterr().err


def test_a_card_the_read_did_not_return_is_unconfirmed(monkeypatch):
    monkeypatch.setattr(groomer.door_reads, "cards",
                        lambda ids, **kw: [{"identifier": "DRE-141",
                                            "comments": window(receipt("P4"))}])
    cards = [bug("DRE-141", "P4", days=2), bug("DRE-142", "P4", days=1)]
    result = groomer.read_bug_levels(cards, lops=FakeLinear())
    assert result["confirmed"] == {"DRE-141": "P4"}
    assert result["waiting"] == ["DRE-142"]


def test_a_failed_viewer_read_leaves_every_bug_unconfirmed(monkeypatch):
    monkeypatch.setattr(groomer.door_reads, "cards",
                        lambda ids, **kw: [{"identifier": "DRE-151",
                                            "comments": window(receipt("P4"))}])
    cards = [bug("DRE-151", "P4", days=2)]
    result = groomer.read_bug_levels(cards, lops=FakeLinear(fail=True))
    assert result["confirmed"] == {}


def test_build_reads_the_bug_levels_of_the_cards_on_offer(monkeypatch):
    import argparse

    import groom_priority

    cards = [bug("DRE-161", "P4", days=3), bug("DRE-162", "P3", days=2),
             bug("DRE-163", None, days=0), card("DRE-164", days=1)]
    seen = []

    answers = {"DRE-161": window(receipt("P4")),
               "DRE-162": window(receipt("P3")), "DRE-163": window()}

    def door(ids, *, max_age, comments=50, lops=None, **kw):
        # The run reads other cards through the door too (the memory's
        # standing cards); only the ones answered here are Bug cards.
        if any(i in answers for i in ids):
            seen.append((list(ids), comments))
        return [{"identifier": i, "comments": answers[i]}
                for i in ids if i in answers]

    monkeypatch.setattr(groomer, "_now", lambda: NOW)
    monkeypatch.setattr(groomer, "read_population", lambda lops, l: list(cards))
    monkeypatch.setattr(groomer, "read_cycles", lambda lops: CYCLES)
    monkeypatch.setattr(groom_priority, "annotate",
                        lambda on_offer, **kw: {"stale": [], "unread": {}})
    monkeypatch.setattr(groomer.linear_ops, "comment_records",
                        lambda card, whole_thread=False: [])
    monkeypatch.setattr(groomer.linear_ops, "viewer_id", lambda: FLEET)
    monkeypatch.setattr(groomer.door_reads, "cards", door)
    proposal = groomer._build(argparse.Namespace(
        lane="Intake", capacity=20, batch_cycles=1, judgement=False,
        window_days=groomer.WINDOW_DAYS, keep_answer=None, post=None,
        card=None, hold_repo=[], verify=False,
        priority=",".join(groomer.REPO_PRIORITY)))
    # The window is the shared `linear_ops.COMMENT_WINDOW`, the setting
    # tests/test_card_read_comment_windows.py resolves; a private copy of
    # the number is one that scan cannot read (DRE-9704).
    assert seen == [(["DRE-161", "DRE-162", "DRE-163"],
                     groomer.linear_ops.COMMENT_WINDOW)]
    assert not hasattr(groomer, "BUG_WINDOW")
    assert positions(proposal) == ["DRE-164", "DRE-162", "DRE-161"]
    assert proposal["bug_level_waiting"] == ["DRE-163"]
