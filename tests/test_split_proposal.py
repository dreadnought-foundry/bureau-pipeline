"""RED-first (DRE-13232): a list posted in parts is read as one list.

`linear_ops.comment_parts` puts a header line above every part, so no part of
a long proposal opens with the proposal's marker, and every reader went on
reading the newest list short enough for one comment. The parts are put back
together once, in the one read of the thread, and a list with a part missing
is never read as a shorter one: nothing moves from it, and nothing moves from
an older list in its place.

Every thread here is invented. The stored shapes are Linear's own, measured on
the lists of December 22 to 27: it drops the newline a part ends with, and puts
an empty line in front of a list a part begins with.

Run: python3 -m pytest tests/test_split_proposal.py -v
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]

import groomer  # noqa: E402
import linear_ops  # noqa: E402
import mandate_cancel  # noqa: E402
import mandate_intake  # noqa: E402
import test_mandate_cancel as cancel_world  # noqa: E402
import test_mandate_intake as intake_world  # noqa: E402
from test_mandate_intake import mandates  # noqa: E402,F401 — the fixture

LIMIT = 700
T0 = datetime(2026, 12, 12, 14, 30, tzinfo=timezone.utc)
OLD, NEW = "aaaaaa111111", "bbbbbb222222"


def body_of(pid, n=12, *, lane="Intake", cancel=2, tail="The end."):
    """A whole proposal in the posted form, with every list the drain reads."""
    w = [f"{groomer.MARK} {groomer.PROPOSAL_TAG}: {pid}", "",
         f"# Groom proposal `{pid}` — cycle {intake_world.CYCLE}", "",
         f"{n + cancel} cards of 90 in {lane} are proposed for cycle {intake_world.CYCLE}, in the order below.",
         "", groomer._BATCH_HEADING, "", "| # | Card | Pri | Repo | Epic | Title |",
         "| -- | -- | -- | -- | -- | -- |"]
    w += [f"| {i} | DRE-{100 + i} | High | bureau-pipeline | — | Do {i} |" for i in range(1, n + 1)]
    w += ["", groomer.REWRITE_HEADING, "", "| # | Card | Pri | Repo |", "| -- | -- | -- | -- |",
          "| 1 | DRE-301 | High | bureau-pipeline |", "",
          groomer.CANCEL_HEADING, "", groomer.CANCEL_COLUMNS,
          "| -- | -- | -- | -- | -- | -- | -- |"]
    w += [f"| {i} | DRE-{400 + i} | — | bureau-pipeline | — | a title | done elsewhere {i} |"
          for i in range(1, cancel + 1)]
    w += ["", groomer.NOT_READY_HEADING, "",
          "| # | Card | Rule | Repo | Epic | Title | Reason | When |",
          "| -- | -- | -- | -- | -- | -- | -- | -- |"]
    w += [f"| {i} | DRE-{500 + i} | polish-list | helm | — | t | later {i} | when live |"
          for i in range(1, n + 1)]
    w += ["", "## The order", ""]
    w += [f"* DRE-{600 + i} before DRE-{700 + i} — both touch a_file.py; newer card first"
          for i in range(n)]
    return "\n".join([*w, "", tail])


def stored(part):
    """A posted part as Linear hands it back."""
    head, _, text = part.partition("\n")
    if text.startswith("* "):
        text = "\n" + text
    return head + "\n" + (text if text.endswith("|\n") else text.rstrip("\n"))


def fleet(body, at, by=True):
    return {"body": body, "authored_by_pipeline": by,
            "created_at": at.isoformat(timespec="milliseconds").replace("+00:00", "Z")}


def posted(body, at=T0, *, shape=stored, limit=LIMIT):
    """`body` as its parts, posted half a second apart."""
    return [fleet(shape(p), at + timedelta(seconds=k / 2))
            for k, p in enumerate(linear_ops.comment_parts(body, limit))]


def parsed(records):
    return [p for r in records if (p := groomer.parse_proposal_comment(r["body"]))]


# --- the join --------------------------------------------------------------------

@pytest.mark.parametrize("shape", [stored, lambda p: p], ids=["stored", "as-posted"])
@pytest.mark.parametrize("limit", range(400, 1500, 37))
def test_a_split_list_reads_as_the_whole_one(shape, limit):
    body = body_of(NEW)
    whole = groomer.parse_proposal_comment(body)
    assert all(whole[k] for k in ("batch", "cancel", "not_ready", "rewrite"))
    records = posted(body, shape=shape, limit=limit)
    assert len(records) > 2
    joined = linear_ops.join_parts(records)
    assert [groomer.parse_proposal_comment(r["body"]) for r in joined] == [whole]
    assert joined[0]["created_at"] == records[0]["created_at"]
    assert joined[0]["authored_by_pipeline"] is True


def test_parts_as_they_were_cut_give_the_body_back_exactly():
    for body in (body_of(NEW), "x" * 5000, "a\n" * 900, "é" * 1500 + "\n" + "b\n" * 400):
        joined = linear_ops.join_parts(posted(body, shape=lambda p: p))
        assert [r["body"] for r in joined] == [body]


def test_two_lines_never_run_together_where_a_newline_was_lost():
    body = "\n".join(f"line {i} of the plain text" for i in range(200))
    records = posted(body, shape=lambda p: p.rstrip("\n"))
    assert linear_ops.join_parts(records)[0]["body"].splitlines() == body.splitlines()


def test_a_whole_comment_is_left_exactly_as_it_is():
    records = [fleet(body_of(OLD), T0), fleet("Part 1 of the plan is done.", T0),
               fleet("Part 2 of 3 — is what I'd do next.", T0, by=False)]
    assert linear_ops.join_parts(records) == records


def test_another_comment_between_two_parts_does_not_break_the_list():
    parts = posted(body_of(NEW))
    between = fleet("A receipt.", T0 + timedelta(milliseconds=100))
    joined = linear_ops.join_parts([parts[0], between, *parts[1:]])
    assert [p["id"] for p in parsed(joined)] == [NEW] and between in joined


def test_the_same_list_posted_twice_is_two_whole_lists():
    """December 22: the same list twice, 11 minutes apart, cut in other places."""
    first, second = body_of(NEW, tail="One."), body_of(NEW, tail="Another, longer end.")
    records = [*posted(first), *posted(second, T0 + timedelta(minutes=11), limit=LIMIT + 90)]
    joined = linear_ops.join_parts(records)
    assert [r["body"].rstrip().splitlines()[-1] for r in joined] == ["One.", "Another, longer end."]
    assert parsed(joined) == [groomer.parse_proposal_comment(first)] * 2


def test_two_lists_posted_at_the_same_moment_are_never_mixed():
    a, b = posted(body_of(OLD, 12)), posted(body_of(NEW, 12, cancel=1))
    n = min(len(a), len(b))
    assert len(a) == len(b) == n
    for order in ([a[0], b[0], *[x for k in range(1, n) for x in (a[k], b[k])]],
                  [a[0], b[0], *a[1:], *b[1:]], [a[0], b[0], b[1], *a[1:], *b[2:]]):
        joined = groomer.join_lists(order)
        assert parsed(joined) == []
        assert groomer.unreadable_newest(joined, "Intake")


def test_a_list_that_ends_in_another_lists_part_is_no_list():
    """Two posted into each other, and the second one's last part is not there:
    the first one's stands where it would."""
    def cut(body, *at):
        lines = body.splitlines()
        return [fleet(linear_ops.PART_HEADER.format(i=k, n=3) + "\n" + "\n".join(lines[x:y]), T0)
                for k, (x, y) in enumerate(zip((0, *at), (*at, None)), 1)]

    a, b = cut(body_of(OLD), 12, 18), cut(body_of(NEW, 30), 15, 30)
    assert parsed(groomer.join_lists([*a, *b])) == [
        groomer.parse_proposal_comment(body_of(OLD)), groomer.parse_proposal_comment(body_of(NEW, 30))]
    joined = groomer.join_lists([a[0], a[1], b[0], b[1], a[2]])
    assert parsed(joined) == []
    assert NEW in groomer.unreadable_newest(joined, "Intake")


@pytest.mark.parametrize("row", ["| 3 | DRE-103 ", "| 2 | DRE-402 "], ids=["planning", "cancel"])
def test_a_split_list_with_fewer_rows_than_it_says_is_no_list(row):
    body = "\n".join(line for line in body_of(NEW).splitlines() if not line.startswith(row))
    joined = groomer.join_lists(posted(body))
    assert parsed(joined) == []
    assert "it says 14 cards and 13 can be read" in groomer.unreadable_newest(joined, "Intake")
    lops = drain_world([*posted(body), approved(NEW)])
    with pytest.raises(groomer.NoProposalRecord, match="13 can be read"):
        groomer.drain(lops, card=CARD, sleep=lambda _s: None)
    assert not [w for w in lops.writes if w[0] == "state"]


def test_a_list_in_one_comment_is_not_counted():
    records = [fleet(body_of(NEW).replace("14 cards of", "15 cards of"), T0)]
    assert groomer.join_lists(records) == records


@pytest.mark.parametrize("gone", ["first", "middle", "last"])
def test_a_missing_part_is_named_and_the_rest_is_no_list(gone):
    parts = posted(body_of(NEW))
    k = {"first": 0, "middle": 2, "last": len(parts) - 1}[gone]
    joined = linear_ops.join_parts(parts[:k] + parts[k + 1:])
    assert parsed(joined) == []
    marked = [r for r in joined if r.get("missing_parts")]
    assert len(marked) == 1
    assert marked[0]["missing_parts"] == [k + 1] and marked[0]["of_parts"] == len(parts)


def test_a_part_somebody_else_wrote_is_not_used():
    parts = posted(body_of(NEW))
    swapped = [*parts[:1], {**parts[1], "authored_by_pipeline": False}, *parts[2:]]
    assert parsed(linear_ops.join_parts(swapped)) == []
    extra = [*parts[:1], fleet(parts[1]["body"].replace("DRE-1", "DRE-9"), T0, by=False), *parts[1:]]
    assert parsed(linear_ops.join_parts(extra)) == [groomer.parse_proposal_comment(body_of(NEW))]


# --- the Intake exit -------------------------------------------------------------

CARD = intake_world.CARD
LATER = T0 + timedelta(hours=1)


def another_accounts(pid, before):
    """An old whole list, a newer one with its last part missing, and a whole
    one the pipeline did not write, posted before or after the broken one."""
    theirs = fleet(body_of(pid), LATER + timedelta(minutes=-9 if before else 9), by=False)
    broken = posted(body_of(NEW), LATER)[:-1]
    return [fleet(body_of(OLD), T0), *([theirs, *broken] if before else [*broken, theirs])]


def intake(records, capsys, mandates):
    numbers = [f"DRE-{100 + i}" for i in range(1, 13)]
    mandates({n: intake_world.LOOPS for n in numbers}, intake_world.SIGNED)
    lops = intake_world.FakeLops({CARD: records},
                                 {n: intake_world.issue(n) for n in numbers})
    return lops, intake_world.sweep(lops, capsys)


def test_the_intake_exit_reads_the_newer_split_list(mandates, capsys):  # noqa: F811
    lops, lines = intake([fleet(body_of(OLD, 1), T0), *posted(body_of(NEW), LATER)],
                         capsys, mandates)
    assert any(f"proposal {NEW}" in line for line in lines)
    assert OLD not in "\n".join(lines) and lops.card_writes()


@pytest.mark.parametrize("k", [0, 1, -1])
def test_with_a_part_missing_nothing_leaves_intake(k, mandates, capsys):  # noqa: F811
    parts = posted(body_of(NEW), LATER)
    number = range(1, len(parts) + 1)[k]
    del parts[k]
    lops, lines = intake([fleet(body_of(OLD, 3), T0), *parts], capsys, mandates)
    assert lops.card_writes() == []
    assert len(lines) == 1 and f"part {number} of" in lines[0]
    assert (NEW in lines[0]) if k else ("2026-12-12 07:30 PT" in lines[0])
    assert OLD not in lines[0]


def test_a_whole_list_after_a_broken_one_is_read(mandates, capsys):  # noqa: F811
    lops, lines = intake([*posted(body_of(OLD), T0)[:-1], fleet(body_of(NEW, 2), LATER)],
                         capsys, mandates)
    assert any(f"proposal {NEW}" in line for line in lines) and lops.card_writes()


@pytest.mark.parametrize("before", [True, False], ids=["before", "after"])
@pytest.mark.parametrize("pid", [NEW, "cccccc333333"])
def test_a_list_from_another_account_does_not_lift_the_stop(pid, before, mandates, capsys):  # noqa: F811
    lops, lines = intake(another_accounts(pid, before), capsys, mandates)
    assert lops.card_writes() == []
    assert len(lines) == 1 and "is missing" in lines[0]


def test_a_broken_list_for_another_lane_stops_nothing(mandates, capsys):  # noqa: F811
    lops, lines = intake([fleet(body_of(OLD, 2), T0),
                          *posted(body_of(NEW, lane="Queued"), LATER)[:-1]], capsys, mandates)
    assert any(f"proposal {OLD}" in line for line in lines) and lops.card_writes()


def test_the_whole_text_of_the_newest_list_is_handed_over():
    body = body_of(NEW)
    records = linear_ops.join_parts([fleet(body_of(OLD, 1), T0), *posted(body, LATER)])
    text = mandate_intake.newest_intake_text(records)
    assert groomer.parse_proposal_comment(text) == mandate_intake.newest_intake_proposal(records)
    assert text.endswith("The end.")
    assert mandate_intake.newest_intake_text([]) is None


# --- the cancellation step -------------------------------------------------------

pytest_cancel_env = cancel_world._env


def cancel_pass(records, monkeypatch):
    numbers = ("DRE-401", "DRE-402")
    cancel_world.mandates(monkeypatch, {n: cancel_world.a_mandate() for n in numbers})
    ops = cancel_world.FakeOps({cancel_world.PROPOSAL_CARD: records},
                               {n: cancel_world.issue(n) for n in numbers})
    return ops, cancel_world.run_sweep(ops)


def test_the_cancellation_reads_the_newer_split_list(monkeypatch):
    ops, lines = cancel_pass([fleet(body_of(OLD, cancel=1), T0), *posted(body_of(NEW), LATER)],
                             monkeypatch)
    assert ("DRE-402", "Canceled") in ops.moves
    assert OLD not in "\n".join(lines)


@pytest.mark.parametrize("k", [0, 1, -1])
def test_with_a_part_missing_nothing_is_canceled(k, monkeypatch):
    parts = posted(body_of(NEW), LATER)
    number = range(1, len(parts) + 1)[k]
    del parts[k]
    ops, lines = cancel_pass([fleet(body_of(OLD), T0), *parts], monkeypatch)
    assert ops.moves == [] and ops.posted == []
    said = [line for line in lines if f"part {number} of" in line]
    assert len(said) == 1 and "nothing canceled" in said[0]


@pytest.mark.parametrize("before", [True, False], ids=["before", "after"])
@pytest.mark.parametrize("pid", [NEW, "cccccc333333"])
def test_a_list_from_another_account_cancels_nothing(pid, before, monkeypatch):
    ops, lines = cancel_pass(another_accounts(pid, before), monkeypatch)
    assert ops.moves == [] and ops.posted == []
    assert any("is missing" in line and "nothing canceled" in line for line in lines)


def test_the_cancellation_reads_the_body_of_the_whole_list():
    records = linear_ops.join_parts(posted(body_of(NEW)))
    _, body = mandate_cancel.newest_proposal(records)
    assert groomer.parse_proposal_comment(body) == groomer.parse_proposal_comment(body_of(NEW))


# --- the approval step -----------------------------------------------------------

def approved(pid):
    return fleet(f"{groomer.MARK} {groomer.APPROVAL_TAG}: {pid}", LATER + timedelta(minutes=5), by=False)


def drain_world(records):
    cards = [f"DRE-{100 + i}" for i in range(1, 13)] + ["DRE-401", "DRE-402"]
    return intake_world.FakeLops({CARD: records}, {n: intake_world.issue(n) for n in cards})


def test_the_approval_finds_a_split_list():
    lops = drain_world([fleet(body_of(OLD, 1), T0), *posted(body_of(NEW), LATER), approved(NEW)])
    groomer.drain(lops, card=CARD, sleep=lambda _s: None)
    moved = {w[1] for w in lops.writes if w[0] == "state"}
    assert moved == {f"DRE-{100 + i}" for i in range(1, 13)} | {"DRE-401", "DRE-402"}


@pytest.mark.parametrize("k", [1, -1])
def test_an_approved_list_with_a_part_missing_moves_nothing(k):
    parts = posted(body_of(NEW), LATER)
    number = range(1, len(parts) + 1)[k]
    del parts[k]
    lops = drain_world([fleet(body_of(OLD), T0), *parts, approved(NEW)])
    with pytest.raises(groomer.NoProposalRecord, match=rf"{NEW}.*part {number} of"):
        groomer.drain(lops, card=CARD, sleep=lambda _s: None)
    assert not [w for w in lops.writes if w[0] == "state"]


@pytest.mark.parametrize("whole", [True, False])
def test_a_drained_record_posted_in_parts_still_counts(whole):
    note = f"{groomer.MARK} {groomer.DRAINED_TAG}: {NEW}\n\n" + "a moved card\n" * 100
    parts = posted(note, LATER + timedelta(minutes=9))
    lops = drain_world([*posted(body_of(NEW)), approved(NEW), *(parts if whole else parts[:-1])])
    with pytest.raises(groomer.AlreadyDrained):
        groomer.drain(lops, card=CARD, sleep=lambda _s: None)


# --- the proposal step -----------------------------------------------------------

def test_a_split_list_already_on_the_card_is_not_posted_again(capsys):
    lops = drain_world(posted(body_of(NEW)))
    proposal = {"id": NEW, "batch": {"cards": [{}]}, "outcomes": {"dead": []}}
    assert groomer.post_proposal(lops, CARD, proposal) is False
    assert lops.writes == [] and "already on" in capsys.readouterr().out
