"""RED-first: the sweep puts a confirmed P0 to P2 bug at the front of its
repo's queue, on a normal build slot (DRE-9969, item 1).

`promote_ready`'s one sort key (DRE-6567) was Urgent first, then card number.
It becomes a tier, then card number:

  1. P0, then P1, then P2 — a Bug card whose CONFIRMED level is that one,
     read through `bug_level.front_of_queue` / `confirmed_level` (DRE-9962);
  2. Urgent cards that are not bugs;
  3. everything else, P3 to P5 bugs and bugs with no confirmed level
     included. A Bug card's own Linear priority is not read.

A front-of-queue bug is still one ordinary candidate: it takes one slot from
`MAX_WIP` and waits at a full cap like any build. At the cap the sweep names
it on its own line, beside the Urgent one.

A `bug-level:` label counts only when the newest bug-level receipt in the
card's comment window, in the PIPELINE voice (the fleet user the sweep runs
as, `linear_ops.viewer_id()`), names the same level.

Run: cd bureau-pipeline && python3 -m pytest tests/test_bug_level_promotion.py -v
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")

import bug_level  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402

ROUTING_FLEET = routing_verdict.verdict_comment(
    "FLEET", "the acceptance criteria are unit-testable")

FLEET = "user-the-fleet"
SOMEONE = "user-a-person"
RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/1"

URGENT_LINE = "promotion: Urgent card(s) held at the cap, gates not yet asked: "

#: A description that names a kept act (`auto_start.kept_act_named`).
KEPT = "Fix it.\n\n**Kept act:** github-secrets\n"
SKIP = "bug-skip:"


def _bug_line(level: str) -> str:
    return (f"promotion: bug level {level} card(s) held at the cap, gates not "
            "yet asked: ")


@pytest.fixture(autouse=True)
def _pin_repo_slug(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")


def _receipt(level, *, by=FLEET, minute=30, how="confirmed by the critic"):
    return {"body": f"{bug_level.RECEIPT} {level} · {how} · run {RUN}",
            "createdAt": f"2026-12-01T10:{minute:02d}:00.000Z",
            "user": {"id": by}}


def _card(identifier, priority=3, *, bug=False, label=None, receipts=(),
          created="2026-10-01T00:00:00.000Z", description="work", parent=None,
          blocked_by=()):
    """A Queued card eligible on every ground but the one under test —
    parentless, so its FLEET verdict is its approval and no epic read is
    asked. `label` is the `bug-level:` label's level, `receipts` the
    bug-level receipts on it, oldest first. `parent` is an epic's
    `(identifier, lane)`, `blocked_by` the `(identifier, lane)` of each
    card that blocks it by relation."""
    labels = ["repo:agent-bureau"]
    if bug:
        labels.append(bug_level.BUG_LABEL)
    if label:
        labels.append(bug_level.LEVEL_LABEL[label])
    # The verdict carries no time, as in DRE-6567's tests: a dated verdict
    # sends the stale-verdict gate to the card's lane history.
    oldest_first = [{"body": ROUTING_FLEET}, *receipts]
    return {
        "identifier": identifier,
        "title": f"fix {identifier}",
        "description": description,
        "createdAt": created,
        "priority": priority,
        "parent": ({"identifier": parent[0], "state": {"name": parent[1]}}
                   if parent else None),
        "labels": {"nodes": [{"name": n} for n in labels]},
        # The API's window is newest first.
        "comments": {"nodes": list(reversed(oldest_first))},
        "inverseRelations": {"nodes": [
            {"type": "blocks",
             "issue": {"identifier": b, "state": {"name": lane}}}
            for b, lane in blocked_by]},
    }


def _bug(identifier, level, priority=3, **kw):
    """A Bug card whose `level` the pipeline confirmed."""
    return _card(identifier, priority, bug=True, label=level,
                 receipts=[_receipt(level)], **kw)


def _sweep(cards, active_count, *, viewer_fails=None, moves=None):
    """Run promote_ready over `cards`; the identifiers advanced, in order.
    `viewer_fails` is an exception the viewer read raises instead of
    answering. `moves`, a list, receives each advance's `(card, lane)`."""
    reconcile._write_failures.clear()
    reconcile._card_skips.clear()
    viewer = ({"side_effect": viewer_fails} if viewer_fails is not None
              else {"return_value": FLEET})
    with patch.object(reconcile, "backlog_children", return_value=cards), patch.object(
        reconcile, "epic_blockers_unmet", return_value=False
    ), patch.object(reconcile, "epic_records", return_value={}), patch.object(
        reconcile, "card_state", return_value="Done"
    ), patch.object(
        reconcile.mid_epic, "last_green_light", return_value=None
    ), patch.object(reconcile.linear_ops, "cmd_advance") as advance, patch.object(
        reconcile.linear_ops, "cmd_comment"
    ), patch.object(reconcile.linear_ops, "count_comments", return_value=0), patch.object(
        reconcile.linear_ops, "viewer_id", **viewer
    ):
        reconcile.promote_ready(active_count=active_count)
    if moves is not None:
        moves.extend((c.args[0], c.args[1]) for c in advance.call_args_list)
    return [c.args[0] for c in advance.call_args_list]


def _lines(out, prefix):
    return [ln for ln in out.splitlines() if ln.startswith(prefix)]


# --------------------------------------------------------------------------
# A confirmed P2 goes first, on the one slot
# --------------------------------------------------------------------------
def test_a_confirmed_p2_bug_takes_the_one_slot_ahead_of_every_non_bug_card():
    """The repo one slot short of its limit: an older Urgent card, an older
    unprioritized card and a lower-numbered card are all ready, and the P2
    bug is the only card promoted."""
    cards = [
        _card("DRE-100", 1, created="2026-09-01T00:00:00.000Z"),  # older Urgent
        _card("DRE-101", 0, created="2026-09-01T00:00:00.000Z"),  # older, no priority
        _card("DRE-102", 3),                                     # lower-numbered
        _bug("DRE-900", "P2"),
    ]
    assert _sweep(cards, active_count=reconcile.MAX_WIP - 1) == ["DRE-900"]


def test_the_p2_bug_spends_the_slot_like_any_build(monkeypatch):
    """Two slots: the bug takes one and the Urgent card the other — the bug
    is one ordinary candidate, never a free one."""
    cards = [_card("DRE-100", 1), _card("DRE-101", 3), _bug("DRE-900", "P2")]
    assert _sweep(cards, active_count=reconcile.MAX_WIP - 2) == [
        "DRE-900", "DRE-100"]


# --------------------------------------------------------------------------
# Only a confirmed level routes
# --------------------------------------------------------------------------
@pytest.mark.parametrize("receipts", [
    (),
    (_receipt("P1", by=SOMEONE),),
], ids=["no-receipt", "person-receipt"])
def test_an_unconfirmed_p1_label_sorts_in_the_third_tier(monkeypatch, receipts):
    """A filer's label, or one a person confirmed in their own words, moves
    nothing: the bug sorts among the rest, behind the Urgent card and by
    number among the others."""
    monkeypatch.setattr(reconcile, "MAX_WIP", 50)
    bug = _card("DRE-50", 1, bug=True, label="P1", receipts=receipts)
    cards = [_card("DRE-60", 3), bug, _card("DRE-900", 1), _card("DRE-40", 3)]
    assert _sweep(cards, active_count=0) == [
        "DRE-900", "DRE-40", "DRE-50", "DRE-60"]


def test_an_unconfirmed_p1_is_not_put_ahead_for_the_one_slot():
    bug = _card("DRE-50", 3, bug=True, label="P1")
    assert _sweep([_card("DRE-40", 3), bug], active_count=reconcile.MAX_WIP - 1) == [
        "DRE-40"]


def test_a_receipt_naming_another_level_does_not_confirm_the_label():
    bug = _card("DRE-50", 3, bug=True, label="P1", receipts=[_receipt("P3")])
    assert _sweep([_card("DRE-40", 3), bug], active_count=reconcile.MAX_WIP - 1) == [
        "DRE-40"]


def test_a_level_on_a_card_that_is_not_a_bug_routes_nothing():
    card = _card("DRE-50", 3, label="P0", receipts=[_receipt("P0")])
    assert _sweep([_card("DRE-40", 3), card], active_count=reconcile.MAX_WIP - 1) == [
        "DRE-40"]


# --------------------------------------------------------------------------
# The tiers
# --------------------------------------------------------------------------
def test_p0_before_p1_before_p2_and_card_number_within_each(monkeypatch):
    monkeypatch.setattr(reconcile, "MAX_WIP", 50)
    cards = [
        _bug("DRE-30", "P2"), _bug("DRE-10", "P2"),
        _bug("DRE-40", "P1"), _bug("DRE-20", "P1"),
        _bug("DRE-90", "P0"), _bug("DRE-80", "P0"),
        _card("DRE-1", 1), _card("DRE-2", 3),
    ]
    assert _sweep(cards, active_count=0) == [
        "DRE-80", "DRE-90", "DRE-20", "DRE-40", "DRE-10", "DRE-30",
        "DRE-1", "DRE-2"]


@pytest.mark.parametrize("level", ["P3", "P4", "P5"])
def test_a_confirmed_p3_to_p5_bug_at_urgent_sorts_among_the_rest(monkeypatch, level):
    """Its Linear priority is not read: Urgent puts it with nothing."""
    monkeypatch.setattr(reconcile, "MAX_WIP", 50)
    cards = [_card("DRE-70", 3), _bug("DRE-50", level, priority=1),
             _card("DRE-900", 1), _card("DRE-60", 3)]
    assert _sweep(cards, active_count=0) == ["DRE-900", "DRE-50", "DRE-60", "DRE-70"]


def test_an_unrated_bug_at_urgent_sorts_among_the_rest(monkeypatch):
    monkeypatch.setattr(reconcile, "MAX_WIP", 50)
    cards = [_card("DRE-70", 3), _card("DRE-50", 1, bug=True),
             _card("DRE-900", 1)]
    assert _sweep(cards, active_count=0) == ["DRE-900", "DRE-50", "DRE-70"]


# --------------------------------------------------------------------------
# At the cap
# --------------------------------------------------------------------------
def test_at_the_cap_the_confirmed_p2_is_held_and_named_on_its_line(capsys):
    cards = [_card("DRE-100", 1), _card("DRE-102", 3), _bug("DRE-900", "P2")]
    assert _sweep(cards, active_count=reconcile.MAX_WIP) == []
    out = capsys.readouterr().out
    assert _lines(out, _bug_line("P2")) == [_bug_line("P2") + "DRE-900"]
    assert _lines(out, URGENT_LINE) == [URGENT_LINE + "DRE-100"]


def test_at_the_cap_each_level_is_named_on_its_own_line(capsys):
    """A P0 or P1 that names a kept act gets no skip (DRE-10069) and is held
    exactly as a P2 is — named on its level's line."""
    cards = [_bug("DRE-901", "P0", description=KEPT),
             _bug("DRE-903", "P1", description=KEPT),
             _bug("DRE-902", "P1", description=KEPT), _card("DRE-100", 3)]
    assert _sweep(cards, active_count=reconcile.MAX_WIP) == []
    out = capsys.readouterr().out
    assert _lines(out, _bug_line("P0")) == [_bug_line("P0") + "DRE-901"]
    assert _lines(out, _bug_line("P1")) == [_bug_line("P1") + "DRE-902, DRE-903"]
    assert _lines(out, _bug_line("P2")) == []
    assert _lines(out, URGENT_LINE) == []


def test_at_the_cap_an_urgent_bug_is_not_named_as_an_urgent_card(capsys):
    """Its Linear priority is not read — not for the order, and not for the
    line that names the Urgent cards the cap held."""
    cards = [_bug("DRE-900", "P2", priority=1), _card("DRE-50", 1, bug=True),
             _card("DRE-100", 3)]
    assert _sweep(cards, active_count=reconcile.MAX_WIP) == []
    out = capsys.readouterr().out
    assert _lines(out, URGENT_LINE) == []
    assert _lines(out, _bug_line("P2")) == [_bug_line("P2") + "DRE-900"]


# --------------------------------------------------------------------------
# A confirmed P0 or P1 skips the WIP cap (DRE-10069)
# --------------------------------------------------------------------------
def _summary(k, s):
    return (f"{SKIP} agent-bureau — {k} confirmed P0/P1 card(s) in Queued, "
            f"{s} promoted past the cap")


def test_the_tag_is_one_constant():
    assert reconcile.BUG_SKIP_TAG == SKIP


def test_at_the_cap_a_p0_and_a_p1_are_promoted_and_the_p2_and_urgent_wait(capsys):
    cards = [_card("DRE-100", 1), _bug("DRE-900", "P2"),
             _bug("DRE-901", "P0"), _bug("DRE-902", "P1")]
    moves: list = []
    assert _sweep(cards, active_count=reconcile.MAX_WIP, moves=moves) == [
        "DRE-901", "DRE-902"]
    # Dispatched as any FLEET card is: to the FLEET verdict's own lane.
    fleet_lane = routing_verdict.destination("FLEET")
    assert moves == [("DRE-901", fleet_lane), ("DRE-902", fleet_lane)]
    out = capsys.readouterr().out
    cap = reconcile.MAX_WIP
    assert _lines(out, SKIP) == [
        f"{SKIP} DRE-901 P0 — promoted with the WIP cap full ({cap}/{cap})",
        f"{SKIP} DRE-902 P1 — promoted with the WIP cap full ({cap + 1}/{cap})",
        _summary(2, 2),
    ]
    # The P2 and the Urgent card are held at the cap and named as before.
    assert _lines(out, _bug_line("P2")) == [_bug_line("P2") + "DRE-900"]
    assert _lines(out, URGENT_LINE) == [URGENT_LINE + "DRE-100"]
    # And the two count in the active total afterwards.
    assert f"(WIP {cap}+2/{cap})" in out
    # The at-cap line says the cap does not hold them.
    assert (f"promotion: WIP at cap ({cap}/{cap}) — no card is dispatched this "
            "sweep; a hand-built card needs no room and is still considered, "
            "and a confirmed P0 or P1 bug skips the cap") in out


def test_over_the_cap_a_p0_is_still_promoted():
    """A cap lowered under work in flight leaves the budget below zero."""
    assert _sweep([_bug("DRE-901", "P0")],
                  active_count=reconcile.MAX_WIP + 3) == ["DRE-901"]


def test_with_one_slot_the_p0_takes_it_and_the_p1_skips_while_the_rest_wait(capsys):
    """The P0 takes the last slot like any build — no skip — and the P1 is
    promoted past the now-full cap. The card behind them waits."""
    cards = [_card("DRE-100", 3), _bug("DRE-901", "P0"), _bug("DRE-902", "P1")]
    assert _sweep(cards, active_count=reconcile.MAX_WIP - 1) == [
        "DRE-901", "DRE-902"]
    cap = reconcile.MAX_WIP
    assert _lines(capsys.readouterr().out, SKIP) == [
        f"{SKIP} DRE-902 P1 — promoted with the WIP cap full ({cap}/{cap})",
        _summary(2, 1),
    ]


def test_at_the_cap_a_p0_blocked_by_an_open_card_is_not_promoted(capsys):
    cards = [_bug("DRE-901", "P0", blocked_by=[("DRE-50", "Todo")])]
    assert _sweep(cards, active_count=reconcile.MAX_WIP) == []
    out = capsys.readouterr().out
    assert "promotion: DRE-901 is held by DRE-50 (Todo)" in out
    assert _lines(out, SKIP) == [_summary(1, 0)]


def test_at_the_cap_a_p0_whose_epic_is_not_in_progress_is_not_promoted(capsys):
    cards = [_bug("DRE-901", "P0", parent=("DRE-77", "Planning"))]
    assert _sweep(cards, active_count=reconcile.MAX_WIP) == []
    out = capsys.readouterr().out
    assert "DRE-901's epic DRE-77 is not active (Planning)" in out
    assert _lines(out, SKIP) == [_summary(1, 0)]


def test_at_the_cap_a_p0_naming_a_kept_act_is_not_promoted_and_its_line_names_it(
        capsys):
    cards = [_bug("DRE-901", "P0", description=KEPT)]
    assert _sweep(cards, active_count=reconcile.MAX_WIP) == []
    out = capsys.readouterr().out
    assert _lines(out, SKIP) == [
        f"{SKIP} DRE-901 P0 — no skip: names the kept act github-secrets; "
        "left to the CEO",
        _summary(1, 0),
    ]
    # Held exactly as a P2 is.
    assert _lines(out, _bug_line("P0")) == [_bug_line("P0") + "DRE-901"]


def test_a_kept_act_named_by_a_rule_phrase_is_named_too(capsys):
    """The act comes from `auto_start.kept_act`, whichever way the card names
    it: here a CEO-act phrase, with no `**Kept act:**` line."""
    card = _bug("DRE-901", "P1", description="Set up branch protection on main.")
    assert _sweep([card], active_count=reconcile.MAX_WIP) == []
    assert _lines(capsys.readouterr().out, SKIP) == [
        f"{SKIP} DRE-901 P1 — no skip: names the kept act "
        "github-branch-protection; left to the CEO",
        _summary(1, 0),
    ]


def test_a_kept_act_line_naming_no_kept_act_is_held_and_not_called_one(capsys):
    """A `**Kept act:**` line naming something outside `KEPT_ACTS` still
    takes the skip away, and the line says it is not a kept act."""
    card = _bug("DRE-901", "P0", description="Fix it.\n\n**Kept act:** not-an-act\n")
    assert _sweep([card], active_count=reconcile.MAX_WIP) == []
    out = capsys.readouterr().out
    assert _lines(out, SKIP) == [
        f"{SKIP} DRE-901 P0 — no skip: names something that is not a kept act; "
        "left to the CEO",
        _summary(1, 0),
    ]
    assert "the kept act not-an-act" not in out


def test_a_destructive_step_with_a_go_is_held_and_named_as_that_rule(capsys):
    """The destructive-go rule is the CEO's, but `destructive-go` is not a
    kept act: the line names the rule, not a kept act."""
    text = "This step does a force-push; ask for the go again right before it."
    card = _bug("DRE-901", "P0", description=text)
    assert _sweep([card], active_count=reconcile.MAX_WIP) == []
    out = capsys.readouterr().out
    assert _lines(out, SKIP) == [
        f"{SKIP} DRE-901 P0 — no skip: matches the CEO's destructive-go rule; "
        "left to the CEO",
        _summary(1, 0),
    ]
    assert "the kept act destructive-go" not in out


def test_the_kept_act_line_reads_no_prose():
    """The act is handed over structurally: the regex that parsed
    `kept_act_named`'s sentence is gone."""
    assert not hasattr(reconcile, "_KEPT_ACT_NAMED")


def test_at_the_cap_a_p0_label_with_no_receipt_is_not_promoted(capsys):
    cards = [_card("DRE-901", 3, bug=True, label="P0")]
    assert _sweep(cards, active_count=reconcile.MAX_WIP) == []
    assert _lines(capsys.readouterr().out, SKIP) == [_summary(0, 0)]


def test_a_p0_bound_for_a_person_is_carried_to_hand_work_unchanged(capsys):
    """A WORKBENCH P0 takes no slot, so it was never held: no skip line."""
    card = _bug("DRE-901", "P0")
    card["comments"]["nodes"] = [
        {"body": routing_verdict.verdict_comment("WORKBENCH", "a person builds it")}
        if n.get("body") == ROUTING_FLEET else n
        for n in card["comments"]["nodes"]]
    moves: list = []
    assert _sweep([card], active_count=reconcile.MAX_WIP, moves=moves) == ["DRE-901"]
    assert moves == [("DRE-901", routing_verdict.destination("WORKBENCH"))]
    assert _lines(capsys.readouterr().out, SKIP) == [_summary(1, 0)]


def test_every_pass_prints_the_summary_with_zeros_when_there_is_none(capsys):
    assert _sweep([_card("DRE-100", 3)], active_count=0) == ["DRE-100"]
    assert _lines(capsys.readouterr().out, SKIP) == [_summary(0, 0)]


def test_an_empty_queue_prints_the_summary_too(capsys):
    assert _sweep([], active_count=reconcile.MAX_WIP) == []
    assert _lines(capsys.readouterr().out, SKIP) == [_summary(0, 0)]


def test_another_repos_p0_is_neither_counted_nor_promoted(capsys):
    card = _bug("DRE-901", "P0")
    card["labels"]["nodes"][0] = {"name": "repo:portico"}
    assert _sweep([card], active_count=reconcile.MAX_WIP) == []
    assert _lines(capsys.readouterr().out, SKIP) == [_summary(0, 0)]


def test_the_comment_that_deferred_the_skip_is_gone():
    import inspect

    assert "until DRE-9958" not in inspect.getsource(reconcile.promote_ready)


# --------------------------------------------------------------------------
# The read
# --------------------------------------------------------------------------
def test_a_queue_with_no_bug_never_asks_who_the_sweep_is():
    """The viewer read is spent only when a Bug card is in the queue."""
    with patch.object(reconcile.linear_ops, "viewer_id",
                      side_effect=AssertionError("asked")) as viewer:
        with patch.object(reconcile, "backlog_children",
                          return_value=[_card("DRE-1", 3)]), patch.object(
                reconcile, "epic_records", return_value={}), patch.object(
                reconcile, "card_state", return_value="Done"), patch.object(
                reconcile.linear_ops, "cmd_advance"), patch.object(
                reconcile.linear_ops, "cmd_comment"), patch.object(
                reconcile.linear_ops, "count_comments", return_value=0):
            reconcile.promote_ready(active_count=0)
    assert viewer.call_count == 0


def test_a_viewer_read_that_fails_leaves_a_confirmed_p0_among_the_rest(
        monkeypatch, capsys):
    """Who the sweep runs as could not be read: no receipt can be told the
    pipeline's, so the confirmed P0 reads as unconfirmed and sorts in the
    last tier, and the failure is on the read-failure ledger and said."""
    monkeypatch.setattr(reconcile, "_read_failures", [])
    cards = [_card("DRE-40", 3), _bug("DRE-900", "P0")]
    assert _sweep(cards, active_count=reconcile.MAX_WIP - 1,
                  viewer_fails=reconcile.linear_ops.LinearError("boom")) == [
        "DRE-40"]
    assert reconcile._read_failures == ["bug level viewer: boom"]
    assert "who this sweep runs as could not be read" in capsys.readouterr().err


def test_a_viewer_read_that_is_rate_limited_ends_the_pass(monkeypatch):
    """A spent quota is the run's own exit code (DRE-2923), never a bug
    quietly read as unconfirmed."""
    monkeypatch.setattr(reconcile, "_read_failures", [])
    with pytest.raises(reconcile.linear_ops.LinearRateLimited):
        _sweep([_bug("DRE-900", "P0")], active_count=0,
               viewer_fails=reconcile.linear_ops.LinearRateLimited("quota"))
    assert reconcile._read_failures == []


def test_the_promotion_reads_levels_through_bug_level_only():
    """The sweep calls `front_of_queue` and `confirmed_level`, never
    `level_of`, and adds no label reader of its own."""
    import inspect

    source = inspect.getsource(reconcile)
    assert "bug_level.front_of_queue(" in source
    assert "bug_level.level_of(" not in source
    assert '"bug-level:' not in source


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
