"""The mandate Intake exit (DRE-10083, epic DRE-9959).

A card on the groomer's Planning list, filed under an initiative the CEO
signed a live mandate for, leaves Intake for Planning with no batch approval.
`scripts/mandate_intake.py sweep` reads the newest proposal whose lane is
`Intake` on the standing card `GROOM_PROPOSAL_CARD` names, through the
groomer's own readers, and judges each row of its Planning list. It writes
only while `MANDATE_INTAKE_LIVE` is exactly `true`; otherwise it prints what
it would do and writes nothing. `replay --post` reads every Intake proposal
posted inside the config's window on every standing card and posts one
`mandate-intake-replay` comment on `post_on`, once per fingerprint.

Linear is stubbed: the proposal card's thread, each card's issue and thread,
the cycles, the initiatives and the mandates are tables, and every read and
write is recorded.

Run: cd bureau-pipeline && python3 -m pytest tests/test_mandate_intake.py -v
"""
from __future__ import annotations

import copy
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import decided_for_you  # noqa: E402
import delegated_acts  # noqa: E402
from signed_decisions import signed  # noqa: E402
import door_reads  # noqa: E402
import epic_initiative  # noqa: E402
import groom_memory  # noqa: E402
import groom_sandbox  # noqa: E402
import groomer  # noqa: E402
import intake_controls  # noqa: E402
import linear_ops  # noqa: E402
import mandate  # noqa: E402
import mandate_intake  # noqa: E402

CARD = "DRE-7001"            # the standing proposal card, as the variable names it
OLDER_CARD = "DRE-7000"      # a standing card the proposals were posted on before
POST_ON = "DRE-9959"
PID = "a1b2c3d4"
OTHER_PID = "b2c3d4e5"
CYCLE = 42
CYCLE_ID = "cycle-uuid-42"
NOW = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)
POSTED = "2026-11-20T18:00:00Z"          # 10:00 PT, inside the window
REPO = "bureau-pipeline"


# --------------------------------------------------------------------------- #
# fixtures                                                                     #
# --------------------------------------------------------------------------- #


def proposal_body(rows, *, pid: str = PID, lane: str = "Intake",
                  cycles: str = str(CYCLE)) -> str:
    """A proposal comment in the posted form the drain reads back
    (`groomer.parse_proposal_comment`)."""
    head = f"# Groom proposal `{pid}`" + (f" — cycle {cycles}" if cycles else "")
    lines = [f"{groomer.MARK} {groomer.PROPOSAL_TAG}: {pid}", "", head, "",
             f"{len(rows)} cards of 30 in {lane} are proposed, in the order below.",
             "", groomer._BATCH_HEADING, "",
             "| # | Card | Pri | Repo | Epic | Title |",
             "|---|---|---|---|---|---|"]
    for k, (identifier, repo) in enumerate(rows, 1):
        lines.append(f"| {k} | {identifier} | High | {repo} | — | Do {identifier} |")
    return "\n".join(lines) + "\n"


def decider(body: str, at: str) -> dict:
    return signed({"body": body, "authored_by_pipeline": False, "created_at": at})


def fleet(body: str, at: str) -> dict:
    return {"body": body, "authored_by_pipeline": True, "created_at": at}


def proposal(rows, at: str = POSTED, **kw) -> dict:
    return fleet(proposal_body(rows, **kw), at)


def marker(tag: str, pid: str, card: str | None = None, tail: str = "") -> str:
    named = f" {card}" if card else ""
    return f"{groomer.MARK} {tag}: {pid}{named}{tail}"


def repo_switch(tag: str, slug: str) -> str:
    return f"{groomer.MARK} {tag}: {slug}"


def issue(identifier: str, *, repo: str = REPO, lane: str = "Intake", labels=()) -> dict:
    nodes = ([{"name": f"repo:{repo}"}] if repo else []) + [{"name": n} for n in labels]
    return {"id": f"uuid-{identifier}", "identifier": identifier,
            "state": {"name": lane}, "labels": {"nodes": nodes}}


class FakeLops:
    """`linear_ops` as the act uses it, answered from tables.

    `refuse` is the refusal `cmd_comment` returns instead of posting;
    `unreadable` names cards whose read raises `linear_ops.LinearError`, and
    `state_fails` makes the lane write raise it. It carries `LinearError`
    itself, so a test that installs it as the module's `linear_ops` still
    reaches the module's `except linear_ops.LinearError`."""

    LinearError = linear_ops.LinearError

    def __init__(self, threads: dict, issues: dict, cycles=((CYCLE, CYCLE_ID),),
                 *, lands: bool = True, refuse: str | None = None, unreadable=(),
                 state_fails: bool = False):
        self.threads = {k: [dict(r) for r in v] for k, v in threads.items()}
        self.issues = copy.deepcopy(issues)
        self.cycles = cycles
        self.lands = lands
        self.refuse = refuse
        self.unreadable = set(unreadable)
        self.state_fails = state_fails
        self.reads: list = []
        self.writes: list = []

    def comment_records(self, identifier, *, whole_thread=False):
        self.reads.append(("comments", identifier))
        if identifier in self.unreadable:
            raise linear_ops.LinearError(f"{identifier} could not be read")
        return [dict(r) for r in self.threads.get(identifier, [])]

    def get_issue(self, identifier, *, fresh=False):
        self.reads.append(("issue", identifier))
        if identifier in self.unreadable:
            raise linear_ops.LinearError(f"{identifier} could not be read")
        if identifier not in self.issues:
            raise KeyError(identifier)
        return copy.deepcopy(self.issues[identifier])

    def cmd_comment(self, identifier, body, *flags):
        if self.refuse:
            return self.refuse
        self.writes.append(("comment", identifier, body))
        self.threads.setdefault(identifier, []).append(
            {"body": body, "authored_by_pipeline": True,
             "created_at": "2026-12-12T18:00:00Z"})
        return None

    def cmd_state(self, identifier, lane, *flags, **kwargs):
        if self.state_fails:
            raise linear_ops.LinearError("the lane write was refused")
        self.writes.append(("state", identifier, lane))
        if self.lands:
            self.issues[identifier]["state"] = {"name": lane}
        return True

    def gql(self, query, variables=None, **kwargs):
        if query == groomer.CYCLES_QUERY:
            self.reads.append(("cycles",))
            return {"cycles": {"nodes": [
                {"id": cid, "number": n, "startsAt": None, "endsAt": None,
                 "completedAt": None} for n, cid in self.cycles]}}
        if query == groomer.SET_CYCLE:
            self.writes.append(("cycle", variables["id"], variables["input"]["cycleId"]))
            return {"issueUpdate": {"success": True}}
        raise AssertionError(f"an unexpected Linear request: {query[:60]}")

    def card_writes(self):
        return [w for w in self.writes if w[0] in ("comment", "state", "cycle")]


def _mandate_record(name: str, *, status: str = "signed", repos=(REPO,),
                    by: str = "the CEO", created: str = "2026-11-01T16:00:00Z",
                    rid: str = "m1", iid: str = "i1") -> dict:
    """One console record as `mandate.read` groups it (DRE-10263): no `body`
    and no `user` — the console's owner rule is the signature."""
    return {"id": rid, "createdAt": created, "initiative": {"id": iid, "name": name},
            "status": status, "epics": 2, "cards_per_epic": 12, "repos": list(repos),
            "ends": "standing", "kept_acts": [], "by": by, "carried_from": None}


def _initiative(iid: str, name: str) -> epic_initiative.Initiative:
    return epic_initiative.Initiative(id=iid, name=name, status="Active", target_date=None)


LOOPS = _initiative("i1", "Loops")
FORGE = _initiative("i2", "Forge")


@pytest.fixture
def mandates(monkeypatch):
    """Install the initiatives each card sits under and each initiative's
    console mandate records."""
    def install(initiatives: dict, comments: dict | None = None):
        def read_initiatives(identifiers):
            return {i: initiatives.get(i, epic_initiative.NoInitiative("in no project"))
                    for i in identifiers}

        def read_mandates(ids=None):
            return {i: list((comments or {}).get(i, [])) for i in ids or []}

        monkeypatch.setattr(epic_initiative, "read", read_initiatives)
        monkeypatch.setattr(mandate, "read", read_mandates)
    return install


SIGNED = {"i1": [_mandate_record("Loops")]}


def env(*, live: str | None = "true", card: str | None = CARD, hold: str = "") -> dict:
    out = {"INTAKE_HOLD": hold}
    if live is not None:
        out["MANDATE_INTAKE_LIVE"] = live
    if card is not None:
        out["GROOM_PROPOSAL_CARD"] = card
    return out


def sweep(lops, capsys, **kw) -> list[str]:
    code = mandate_intake.sweep(lops=lops, env=kw.pop("environ", None) or env(**kw), now=NOW)
    assert code == 0
    return capsys.readouterr().out.splitlines()


def one_row(*, lane="Intake", labels=(), repo=REPO, extra=()):
    """The proposal card holding one Planning-list row, DRE-101."""
    threads = {CARD: [proposal([("DRE-101", repo)]), *extra]}
    return FakeLops(threads, {"DRE-101": issue("DRE-101", repo=repo, lane=lane, labels=labels)})


# --------------------------------------------------------------------------- #
# the fixture is the drain's own posted form                                   #
# --------------------------------------------------------------------------- #


def test_the_fixture_proposal_is_read_back_by_the_drains_own_parser():
    parsed = groomer.parse_proposal_comment(proposal_body([("DRE-101", REPO)]))
    assert parsed["id"] == PID and parsed["lane"] == "Intake"
    assert parsed["cycles"] == [CYCLE]
    assert [(r["identifier"], r["repo"]) for r in parsed["batch"]] == [("DRE-101", REPO)]


# --------------------------------------------------------------------------- #
# live: a mandated row moves, with its receipt first                           #
# --------------------------------------------------------------------------- #


def test_live_a_mandated_row_in_intake_moves_to_planning_with_its_receipt_first(
        mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row()
    out = sweep(lops, capsys)

    assert out[0] == (f"mandate-intake: live — proposal {PID}: 1 rows under a mandate, "
                      f"1 moved, 0 stay")
    assert out[1] == "mandate-intake: DRE-101 moved to Planning — Loops"
    writes = lops.card_writes()
    assert [w[0] for w in writes] == ["comment", "cycle", "state"]
    receipt = writes[0][2]
    assert writes[0][1] == "DRE-101"
    assert receipt.splitlines()[0] == (
        "🚪 mandate-intake: DRE-101 — left Intake for Planning without a batch "
        "approval, under the mandate of Loops")
    assert f"**Proposal:** {PID}" in receipt.splitlines()
    assert decided_for_you.kind_of(receipt) == "intake-exit"
    assert writes[1] == ("cycle", "uuid-DRE-101", CYCLE_ID)
    assert writes[2] == ("state", "DRE-101", "Planning")
    # no batch approval exists, and nothing is written on the proposal card
    assert not any(groomer.decision_match(groomer.APPROVAL_TAG, r["body"])
                   for r in lops.threads[CARD])
    assert not [w for w in writes if w[1] == CARD]
    assert lops.issues["DRE-101"]["state"]["name"] == "Planning"


def test_a_card_moved_once_by_this_act_is_never_moved_again(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row()
    lops.threads["DRE-101"] = [fleet(
        "🚪 mandate-intake: DRE-101 — left Intake for Planning without a batch "
        "approval, under the mandate of Loops\n\n**Proposal:** 0ld0ld", "2026-12-01T00:00:00Z")]
    out = sweep(lops, capsys)
    assert out[1].startswith("mandate-intake: DRE-101 stays — ")
    assert "moved once by this act" in out[1]
    assert lops.card_writes() == []


def test_a_move_that_did_not_land_is_said_and_not_counted(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row()
    lops.lands = False
    out = sweep(lops, capsys)
    assert out[0].endswith("1 rows under a mandate, 0 moved, 1 stay")
    assert out[1].startswith("mandate-intake: DRE-101 stays — the move to Planning did not land")


def test_at_most_per_pass_cards_move(mandates, capsys, monkeypatch):
    cfg = delegated_acts.config()
    cfg["mandate_intake"]["per_pass"] = 2
    monkeypatch.setattr(delegated_acts, "config", lambda *a, **k: copy.deepcopy(cfg))
    ids = ["DRE-101", "DRE-102", "DRE-103"]
    mandates({i: LOOPS for i in ids}, SIGNED)
    lops = FakeLops({CARD: [proposal([(i, REPO) for i in ids])]},
                    {i: issue(i) for i in ids})
    out = sweep(lops, capsys)
    assert out[0].endswith("3 rows under a mandate, 2 moved, 1 stay")
    assert out[3].startswith("mandate-intake: DRE-103 stays — ")
    assert "2 a pass" in out[3]
    assert [w[1] for w in lops.writes if w[0] == "state"] == ["DRE-101", "DRE-102"]


def test_no_thread_is_read_once_per_pass_is_spent(mandates, capsys, monkeypatch):
    """The `per_pass` check comes before the receipt read, so a 30-row
    Planning list costs at most `per_pass` thread reads an hour, in shadow
    as well as live."""
    cfg = delegated_acts.config()
    cfg["mandate_intake"]["per_pass"] = 1
    monkeypatch.setattr(delegated_acts, "config", lambda *a, **k: copy.deepcopy(cfg))
    ids = ["DRE-101", "DRE-102", "DRE-103"]
    mandates({i: LOOPS for i in ids}, SIGNED)
    lops = FakeLops({CARD: [proposal([(i, REPO) for i in ids])]},
                    {i: issue(i) for i in ids})
    out = sweep(lops, capsys, live="")
    assert out[0].endswith("3 rows under a mandate, 1 would move, 2 stay")
    threads = [r[1] for r in lops.reads if r[0] == "comments"]
    assert threads == [CARD, "DRE-101"]
    assert lops.writes == []


# --------------------------------------------------------------------------- #
# the error paths                                                              #
# --------------------------------------------------------------------------- #


def test_a_refused_receipt_moves_nothing_and_says_so(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row()
    lops.refuse = "the comment was refused"
    out = sweep(lops, capsys)
    assert out[0].endswith("1 rows under a mandate, 0 moved, 1 stay")
    assert out[1] == ("mandate-intake: DRE-101 stays — its receipt could not be posted "
                      "(the comment was refused), so it was not moved")
    assert lops.card_writes() == []
    assert lops.issues["DRE-101"]["state"]["name"] == "Intake"


def test_a_move_that_fails_after_its_receipt_is_said_and_nothing_else_is_written(
        mandates, capsys):
    """The card keeps its receipt and is out of this act's reach from then on
    (`_moved_before`), so the line is the whole signal: it must name the
    failure and leave the card to the CEO's batch."""
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row()
    lops.state_fails = True
    code = mandate_intake.sweep(lops=lops, env=env(), now=NOW)
    assert code == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].endswith("1 rows under a mandate, 0 moved, 1 stay")
    assert out[1] == ("mandate-intake: DRE-101 stays — the move to Planning failed after its "
                      "receipt was posted (LinearError: the lane write was refused); it is "
                      "left for the CEO's batch")
    assert [w[0] for w in lops.card_writes()] == ["comment", "cycle"]
    assert lops.issues["DRE-101"]["state"]["name"] == "Intake"


def test_a_card_that_could_not_be_read_stays_and_nothing_is_written(mandates, capsys):
    mandates({"DRE-101": LOOPS, "DRE-102": LOOPS}, SIGNED)
    rows = [("DRE-101", REPO), ("DRE-102", REPO)]
    lops = FakeLops({CARD: [proposal(rows)]},
                    {"DRE-101": issue("DRE-101"), "DRE-102": issue("DRE-102")},
                    unreadable={"DRE-101"})
    out = sweep(lops, capsys)
    assert out[1] == ("mandate-intake: DRE-101 stays — the card could not be read: "
                      "LinearError: DRE-101 could not be read")
    assert out[2] == "mandate-intake: DRE-102 moved to Planning — Loops"
    assert not [w for w in lops.writes if w[1] in ("DRE-101", "uuid-DRE-101")]


def test_main_answers_2_for_a_broken_config(monkeypatch, capsys):
    def broken(*_a, **_k):
        raise delegated_acts.ConfigError("config/delegated-acts.json: window is missing")
    monkeypatch.setattr(delegated_acts, "config", broken)
    for name, value in env().items():
        monkeypatch.setenv(name, value)
    assert mandate_intake.main(["sweep"]) == 2
    assert capsys.readouterr().err.splitlines()[-1] == (
        "mandate-intake: config/delegated-acts.json: window is missing")


def test_main_answers_3_when_linear_cannot_be_read(monkeypatch, capsys):
    lops = FakeLops({}, {}, unreadable={CARD})
    monkeypatch.setattr(mandate_intake, "linear_ops", lops)
    for name, value in env().items():
        monkeypatch.setenv(name, value)
    assert mandate_intake.main(["sweep"]) == 3
    assert capsys.readouterr().err.splitlines()[-1] == (
        f"mandate-intake: Linear could not be read — LinearError: {CARD} could not be read")
    assert lops.writes == []


# --------------------------------------------------------------------------- #
# shadow                                                                       #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("value", [None, "", "True", "TRUE", "false", "1", "yes", " true"])
def test_shadow_prints_every_row_and_the_summary_and_writes_nothing(mandates, capsys, value):
    mandates({"DRE-101": LOOPS, "DRE-102": LOOPS}, SIGNED)
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO), ("DRE-102", REPO)])]},
                    {"DRE-101": issue("DRE-101"),
                     "DRE-102": issue("DRE-102", lane="Planning")})
    out = sweep(lops, capsys, live=value)
    assert out == [
        (f"mandate-intake: shadow — proposal {PID}: 2 rows under a mandate, "
        f"1 would move, 1 stay"),
        "mandate-intake: DRE-101 would move to Planning — Loops",
        "mandate-intake: DRE-102 stays — no longer in Intake: it is in Planning",
    ]
    assert lops.writes == []
    assert not any(line.startswith("shadow-run:") for line in out)


# --------------------------------------------------------------------------- #
# the proposal card                                                            #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("live", ["true", ""])
def test_with_no_proposal_card_it_prints_the_no_card_line_and_reads_nothing(capsys, live):
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO)])]}, {"DRE-101": issue("DRE-101")})
    mode = "live" if live == "true" else "shadow"
    for card in (None, "", "  "):
        out = sweep(lops, capsys, live=live, card=card)
        assert out == [(f"mandate-intake: {mode} — no proposal card: GROOM_PROPOSAL_CARD "
                       f"names none; nothing read, nothing moved")]
    assert lops.reads == [] and lops.writes == []


def test_the_proposal_is_read_from_the_card_the_variable_names(mandates, capsys):
    mandates({"DRE-101": LOOPS, "DRE-202": LOOPS}, SIGNED)
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO)])],
                     "DRE-7999": [proposal([("DRE-202", REPO)], pid=OTHER_PID)]},
                    {"DRE-101": issue("DRE-101"), "DRE-202": issue("DRE-202")})
    out = sweep(lops, capsys, live="", card="DRE-7999")
    assert out[0].startswith(f"mandate-intake: shadow — proposal {OTHER_PID}:")
    assert out[1] == "mandate-intake: DRE-202 would move to Planning — Loops"
    assert ("comments", "DRE-7999") in lops.reads and ("comments", CARD) not in lops.reads


def test_no_card_id_is_written_in_the_module():
    import re
    source = (ROOT / "scripts" / "mandate_intake.py").read_text(encoding="utf-8")
    code = [line for line in source.splitlines() if not line.lstrip().startswith("#")]
    body = "\n".join(code).split('"""', 2)[-1]   # past the module docstring
    assert not re.search(r"\bDRE-[0-9]+\b", body)


def test_a_proposal_for_another_lane_posted_later_is_never_acted_on(mandates, capsys):
    mandates({"DRE-101": LOOPS, "DRE-301": LOOPS}, SIGNED)
    lops = FakeLops({CARD: [
        proposal([("DRE-101", REPO)]),
        proposal([("DRE-301", REPO)], pid=OTHER_PID, lane="Planning",
                 at="2026-11-21T18:00:00Z"),
    ]}, {"DRE-101": issue("DRE-101"), "DRE-301": issue("DRE-301")})
    out = sweep(lops, capsys)
    assert out[0].startswith(f"mandate-intake: live — proposal {PID}:")
    assert out[1] == "mandate-intake: DRE-101 moved to Planning — Loops"
    assert not any("DRE-301" in line for line in out)
    assert not [w for w in lops.writes if w[1] in ("DRE-301", "uuid-DRE-301")]


def test_a_card_with_no_intake_proposal_acts_on_nothing(capsys):
    lops = FakeLops({CARD: [proposal([("DRE-301", REPO)], lane="Planning")]},
                    {"DRE-301": issue("DRE-301")})
    out = sweep(lops, capsys)
    assert len(out) == 1 and out[0].startswith("mandate-intake: live — ")
    assert "no Intake proposal" in out[0]
    assert lops.writes == []


# --------------------------------------------------------------------------- #
# rows that stay: no mandate                                                   #
# --------------------------------------------------------------------------- #


def test_rows_with_no_initiative_no_live_mandate_or_a_repo_outside_it_stay(mandates, capsys):
    mandates({"DRE-102": LOOPS, "DRE-103": FORGE, "DRE-104": LOOPS},
             {"i1": [_mandate_record("Loops", repos=("agent-bureau",))],
              "i2": [_mandate_record("Forge", status="draft", rid="m2", iid="i2")]})
    rows = [("DRE-101", REPO), ("DRE-102", REPO), ("DRE-103", REPO)]
    lops = FakeLops({CARD: [proposal(rows)]}, {i: issue(i) for i, _ in rows})
    out = sweep(lops, capsys)
    assert out[0] == (f"mandate-intake: live — proposal {PID}: 0 rows under a mandate, "
                      f"0 moved, 3 stay")
    assert out[1] == "mandate-intake: DRE-101 stays — no live mandate: in no project"
    assert out[2] == ("mandate-intake: DRE-102 stays — no live mandate: "
                      "repo bureau-pipeline is not in the mandate")
    assert out[3] == "mandate-intake: DRE-103 stays — no live mandate: draft, not signed"
    assert lops.card_writes() == []


def test_the_consoles_signature_is_the_owner_rule_and_no_author_is_checked(
        mandates, capsys):
    """DRE-10263 retires the author check (`mandate.NOT_CEO`): a signed
    console record counts whoever the console names as pressing it, because
    the console only lets its owner sign."""
    mandates({"DRE-101": LOOPS}, {"i1": [_mandate_record("Loops", by="someone-else")]})
    lops = one_row()
    out = sweep(lops, capsys)
    assert out[0] == (f"mandate-intake: live — proposal {PID}: 1 rows under a mandate, "
                      f"1 moved, 0 stay")
    assert mandate.NOT_CEO not in "\n".join(out)


# --------------------------------------------------------------------------- #
# rows that stay: the CEO's word, the labels, the lane, the hold               #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("tag, word", [(groomer.EXCLUDE_TAG, "excluded"),
                                       (groomer.HOLD_TAG, "held")])
def test_a_row_the_ceo_excluded_or_held_stays(mandates, capsys, tag, word):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row(extra=[decider(marker(tag, PID, "DRE-101", " — not now"),
                                  "2026-11-21T00:00:00Z")])
    out = sweep(lops, capsys)
    assert out[1] == f"mandate-intake: DRE-101 stays — the CEO {word} it on proposal {PID}"
    assert lops.card_writes() == []


def test_an_exclusion_about_another_proposal_or_by_the_pipeline_holds_nothing(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row(extra=[
        decider(marker(groomer.EXCLUDE_TAG, OTHER_PID, "DRE-101"), "2026-11-21T00:00:00Z"),
        fleet(marker(groomer.EXCLUDE_TAG, PID, "DRE-101"), "2026-11-21T01:00:00Z"),
    ])
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 moved to Planning — Loops"


def test_a_newer_addition_lifts_an_exclusion_newest_wins(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row(extra=[
        decider(marker(groomer.EXCLUDE_TAG, PID, "DRE-101"), "2026-11-21T00:00:00Z"),
        decider(marker(groomer.ADD_TAG, PID, "DRE-101"), "2026-11-21T01:00:00Z"),
    ])
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 moved to Planning — Loops"


def test_a_hand_built_card_stays(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row(labels=("hand-built",))
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 stays — it carries the hand-built label"
    assert lops.card_writes() == []


def test_a_sandbox_card_stays(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row(labels=(groom_sandbox.REPO_LABEL,))
    out = sweep(lops, capsys)
    assert out[1] == f"mandate-intake: DRE-101 stays — {groom_sandbox.SANDBOX_CARD_REASON}"
    assert lops.card_writes() == []


def test_a_card_no_longer_in_intake_stays(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row(lane="Queued")
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 stays — no longer in Intake: it is in Queued"
    assert lops.card_writes() == []


@pytest.mark.parametrize("live", ["true", ""])
def test_with_the_intake_hold_set_nothing_moves_and_the_notice_prints(mandates, capsys, live):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row()
    out = sweep(lops, capsys, live=live, hold="2026-12-01")
    assert len(out) == 1
    assert out[0] == intake_controls.notice(
        "2026-12-01", 1, f"the Planning list of proposal {PID} on {CARD}")
    assert lops.writes == []
    assert not [r for r in lops.reads if r[0] == "issue"]


# --------------------------------------------------------------------------- #
# the repo switch                                                              #
# --------------------------------------------------------------------------- #


def test_a_decider_repo_hold_after_the_proposal_keeps_the_row(mandates, capsys):
    mandates({"DRE-101": LOOPS, "DRE-102": LOOPS},
             {"i1": [_mandate_record("Loops", repos=(REPO, "atlas"))]})
    rows = [("DRE-101", "atlas"), ("DRE-102", REPO)]
    lops = FakeLops({CARD: [
        proposal(rows),
        decider(repo_switch(groomer.REPO_HOLD_TAG, "atlas"), "2026-11-21T00:00:00Z"),
    ]}, {"DRE-101": issue("DRE-101", repo="atlas"), "DRE-102": issue("DRE-102")})
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 stays — repo held: atlas"
    assert out[2] == "mandate-intake: DRE-102 moved to Planning — Loops"
    assert not [w for w in lops.writes if w[1] in ("DRE-101", "uuid-DRE-101")]


def test_a_later_release_lets_the_row_move(mandates, capsys):
    mandates({"DRE-101": LOOPS}, {"i1": [_mandate_record("Loops", repos=("atlas",))]})
    lops = one_row(repo="atlas", extra=[
        decider(repo_switch(groomer.REPO_HOLD_TAG, "atlas"), "2026-11-21T00:00:00Z"),
        decider(repo_switch(groomer.REPO_RELEASE_TAG, "atlas"), "2026-11-22T00:00:00Z"),
    ])
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 moved to Planning — Loops"


def test_a_repo_hold_the_pipeline_wrote_keeps_nothing_back(mandates, capsys):
    mandates({"DRE-101": LOOPS}, {"i1": [_mandate_record("Loops", repos=("atlas",))]})
    lops = one_row(repo="atlas", extra=[
        fleet(repo_switch(groomer.REPO_HOLD_TAG, "atlas"), "2026-11-21T00:00:00Z")])
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 moved to Planning — Loops"


# --------------------------------------------------------------------------- #
# the CEO's decline                                                            #
# --------------------------------------------------------------------------- #


def _declined(*extra):
    decline = decider(marker(groomer.DECLINE_TAG, PID, tail=" — not this week"),
                      "2026-11-21T00:00:00Z")
    rows = [("DRE-101", REPO), ("DRE-102", REPO)]
    return FakeLops({CARD: [proposal(rows), decline, *extra]},
                    {"DRE-101": issue("DRE-101"), "DRE-102": issue("DRE-102")})


def test_a_declined_proposal_moves_nothing_and_every_row_says_so(mandates, capsys):
    mandates({"DRE-101": LOOPS, "DRE-102": LOOPS}, SIGNED)
    lops = _declined()
    out = sweep(lops, capsys)
    assert out[0] == (f"mandate-intake: live — proposal {PID}: 2 rows under a mandate, "
                      f"0 moved, 2 stay")
    assert out[1:] == [f"mandate-intake: DRE-10{k} stays — the CEO declined proposal {PID}"
                       for k in (1, 2)]
    assert lops.card_writes() == []


def test_a_later_approval_lifts_the_decline(mandates, capsys):
    mandates({"DRE-101": LOOPS, "DRE-102": LOOPS}, SIGNED)
    lops = _declined(decider(marker(groomer.APPROVAL_TAG, PID), "2026-11-22T00:00:00Z"))
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 moved to Planning — Loops"
    assert out[2] == "mandate-intake: DRE-102 moved to Planning — Loops"


def test_a_decline_the_pipeline_wrote_holds_nothing_back(mandates, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    lops = one_row(extra=[fleet(marker(groomer.DECLINE_TAG, PID, tail=" — no"),
                                "2026-11-21T00:00:00Z")])
    out = sweep(lops, capsys)
    assert out[1] == "mandate-intake: DRE-101 moved to Planning — Loops"


# --------------------------------------------------------------------------- #
# the cycle                                                                    #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("live", ["true", ""])
@pytest.mark.parametrize("cycles, known", [("42, 43", ((42, "a"), (43, "b"))),
                                           ("42", ((41, "z"),))])
def test_a_refused_cycle_moves_and_posts_nothing_and_the_step_exits_zero(
        mandates, capsys, monkeypatch, live, cycles, known):
    mandates({"DRE-101": LOOPS, "DRE-102": LOOPS}, SIGNED)
    rows = [("DRE-101", REPO), ("DRE-102", REPO)]
    lops = FakeLops({CARD: [proposal(rows, cycles=cycles)]},
                    {"DRE-101": issue("DRE-101"), "DRE-102": issue("DRE-102")}, cycles=known)
    record = groomer.parse_proposal_comment(proposal_body(rows, cycles=cycles))
    with pytest.raises(groomer.CycleRefused) as refused:
        groomer._approved_cycle(lops, record)
    lops.reads.clear()

    monkeypatch.setattr(mandate_intake, "linear_ops", lops)
    for name, value in env(live=live).items():
        monkeypatch.setenv(name, value)
    code = mandate_intake.main(["sweep"])
    assert code == 0
    out = capsys.readouterr().out.splitlines()
    mode = "live" if live == "true" else "shadow"
    assert out[0] == (f"mandate-intake: {mode} — proposal {PID}: 2 rows under a mandate, "
                      f"0 {'moved' if live == 'true' else 'would move'}, 2 stay")
    assert out[1:] == [f"mandate-intake: DRE-10{k} stays — cycle refused: {refused.value}"
                       for k in (1, 2)]
    assert lops.writes == []


# --------------------------------------------------------------------------- #
# the replay                                                                   #
# --------------------------------------------------------------------------- #


def history(moves: dict):
    """`door_reads.linear_lane_history` answered from `{card: [(at, from, to)]}`."""
    def read(ids, *, first=50, lops=None):
        return [{"identifier": i, "history": {
            "pageInfo": {"hasNextPage": False},
            "nodes": [{"createdAt": at, "fromState": {"name": frm}, "toState": {"name": to}}
                      for at, frm, to in moves.get(i, [])]}} for i in ids]
    return read


def drained(pid: str, at: str) -> dict:
    return fleet(f"{groomer.MARK} {groomer.DRAINED_TAG}: {pid}\n\nmoved: 1", at)


def replay(lops, capsys, *, post=True, card=CARD) -> tuple[int, str]:
    code = mandate_intake.replay(post=post, lops=lops, env=env(card=card), now=NOW)
    return code, capsys.readouterr().out


def posted(lops) -> list[str]:
    return [w[2] for w in lops.writes if w[0] == "comment" and w[1] == POST_ON]


@pytest.fixture
def standing(monkeypatch):
    monkeypatch.setattr(groom_memory, "STANDING_CARDS", (OLDER_CARD,))


def test_replay_posts_one_comment_stating_the_window_rows_and_hours(
        mandates, standing, monkeypatch, capsys):
    mandates({"DRE-101": LOOPS, "DRE-102": LOOPS, "DRE-103": LOOPS}, SIGNED)
    rows = [("DRE-101", REPO), ("DRE-102", REPO), ("DRE-103", REPO)]
    monkeypatch.setattr(door_reads, "linear_lane_history", history({
        "DRE-101": [("2026-11-21T06:00:00Z", "Intake", "Planning")],   # 12 hours later
    }))
    lops = FakeLops({CARD: [
        proposal(rows),
        decider(marker(groomer.EXCLUDE_TAG, PID, "DRE-102"), "2026-11-20T20:00:00Z"),
        decider(marker(groomer.APPROVAL_TAG, PID), "2026-11-20T21:00:00Z"),
    ]}, {})
    code, out = replay(lops, capsys)
    assert code == 0
    (body,) = posted(lops)
    first = body.splitlines()[0]
    assert first.startswith("🔁 mandate-intake-replay: window 2026-11-10 to 2026-12-09 PT · "
                            "read 1 proposals and 3 rows · fingerprint ")
    assert "| DRE-101 |" in body and "12.0 hours earlier" in body
    row102 = next(line for line in body.splitlines() if "| DRE-102 |" in line)
    assert "excluded" in row102
    row103 = next(line for line in body.splitlines() if "| DRE-103 |" in line)
    assert "never moved" in row103
    assert "| Loops | 3 |" in body
    assert decided_for_you.kind_of(body) is None
    # moves no card
    assert [w for w in lops.writes if w[1] != POST_ON] == []

    # an unchanged fingerprint posts nothing
    code, out = replay(lops, capsys)
    assert code == 0
    assert len(posted(lops)) == 1
    assert "unchanged" in out


def test_replay_posts_again_when_only_its_counts_change(mandates, standing, monkeypatch,
                                                         capsys):
    """A proposal whose rows are all outside every mandate adds no row, but
    the head's counts of what was read change — so the fingerprint does."""
    mandates({"DRE-101": LOOPS}, SIGNED)
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO)])]}, {})
    replay(lops, capsys)
    lops.threads[CARD].append(proposal([("DRE-501", REPO)], pid=OTHER_PID,
                                       at="2026-11-25T18:00:00Z"))
    code, out = replay(lops, capsys)
    assert code == 0 and "unchanged" not in out
    first, second = posted(lops)
    assert "read 1 proposals and 1 rows" in first.splitlines()[0]
    assert "read 2 proposals and 2 rows" in second.splitlines()[0]
    fingerprint = mandate_intake._FINGERPRINT
    assert (fingerprint.search(first).group(1) != fingerprint.search(second).group(1))


def test_replay_answers_3_when_post_on_refuses_the_comment(mandates, standing, monkeypatch,
                                                            capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO)])]}, {}, refuse="locked")
    code, out = replay(lops, capsys)
    assert code == 3
    assert out.splitlines()[-1] == (
        f"mandate-intake: replay — {POST_ON} took no comment (locked); nothing posted")
    assert lops.writes == []


def test_replay_without_post_posts_nothing(mandates, standing, monkeypatch, capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO)])]}, {})
    code, out = replay(lops, capsys, post=False)
    assert code == 0 and lops.writes == []
    assert "🔁 mandate-intake-replay:" in out


def test_replay_names_a_repo_held_before_its_batch_drained(mandates, standing, monkeypatch,
                                                           capsys):
    mandates({"DRE-101": LOOPS, "DRE-102": LOOPS},
             {"i1": [_mandate_record("Loops", repos=(REPO, "atlas", "portico"))]})
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [
        proposal([("DRE-101", "atlas"), ("DRE-102", "portico")]),
        decider(repo_switch(groomer.REPO_HOLD_TAG, "atlas"), "2026-11-20T20:00:00Z"),
        drained(PID, "2026-11-21T00:00:00Z"),
        # after the drain: it never held this batch back
        decider(repo_switch(groomer.REPO_HOLD_TAG, "portico"), "2026-11-22T00:00:00Z"),
    ]}, {})
    replay(lops, capsys)
    (body,) = posted(lops)
    row101 = next(line for line in body.splitlines() if "| DRE-101 |" in line)
    row102 = next(line for line in body.splitlines() if "| DRE-102 |" in line)
    assert "repo held: atlas" in row101
    assert "repo held" not in row102 and "would have left" in row102


def test_replay_names_a_declined_proposals_rows_declined(mandates, standing, monkeypatch,
                                                         capsys):
    mandates({"DRE-101": LOOPS}, SIGNED)
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [
        proposal([("DRE-101", REPO)]),
        decider(marker(groomer.DECLINE_TAG, PID, tail=" — not now"), "2026-11-20T20:00:00Z"),
    ]}, {})
    replay(lops, capsys)
    (body,) = posted(lops)
    row = next(line for line in body.splitlines() if "| DRE-101 |" in line)
    assert "declined" in row


def test_replay_reads_every_standing_card_across_a_rotation(mandates, standing, monkeypatch,
                                                            capsys):
    mandates({"DRE-101": LOOPS, "DRE-201": LOOPS}, SIGNED)
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({
        OLDER_CARD: [proposal([("DRE-101", REPO)], at="2026-11-12T18:00:00Z")],
        CARD: [proposal([("DRE-201", REPO)], pid=OTHER_PID, at="2026-11-25T18:00:00Z")],
    }, {})
    replay(lops, capsys)
    (body,) = posted(lops)
    assert "read 2 proposals and 2 rows" in body.splitlines()[0]
    assert "| DRE-101 |" in body and "| DRE-201 |" in body
    assert PID in body and OTHER_PID in body


def test_replay_skips_another_lanes_proposal_and_one_outside_the_window(
        mandates, standing, monkeypatch, capsys):
    mandates({"DRE-101": LOOPS, "DRE-301": LOOPS, "DRE-401": LOOPS}, SIGNED)
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [
        proposal([("DRE-101", REPO)]),
        proposal([("DRE-301", REPO)], pid=OTHER_PID, lane="Planning", at="2026-11-21T18:00:00Z"),
        proposal([("DRE-401", REPO)], pid="c3d4e5f6", at="2026-12-11T18:00:00Z"),
    ]}, {})
    replay(lops, capsys)
    (body,) = posted(lops)
    assert "read 1 proposals and 1 rows" in body.splitlines()[0]
    assert "DRE-301" not in body and "DRE-401" not in body


def test_replay_reads_only_a_list_the_pipeline_posted(
        mandates, standing, monkeypatch, capsys):
    """A list a person pasted moves nothing live, so the replay counts none of
    its rows — nor lets it stand in for the posted list with the same id."""
    mandates({"DRE-101": LOOPS, "DRE-301": LOOPS}, SIGNED)
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [
        decider(proposal_body([("DRE-301", REPO)]), "2026-11-20T17:00:00Z"),
        proposal([("DRE-101", REPO)]),
    ]}, {})
    replay(lops, capsys)
    (body,) = posted(lops)
    assert "read 1 proposals and 1 rows" in body.splitlines()[0]
    assert "DRE-101" in body and "DRE-301" not in body


def test_replay_says_unknown_when_the_consoles_record_is_newer_than_the_proposal(
        mandates, standing, monkeypatch, capsys):
    """The console keeps one record per initiative, its newest press
    (DRE-10263). A re-sign after the proposal was posted hides what was
    signed then, so the row says the mandate then is unknown — never "no
    mandate", never a guess at what would have happened."""
    mandates({"DRE-101": LOOPS},
             {"i1": [_mandate_record("Loops", created="2026-12-12T20:00:00Z")]})
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO)])]}, {})
    code, out = replay(lops, capsys)
    assert code == 0
    (body,) = posted(lops)
    row = next(line for line in body.splitlines() if "| DRE-101 |" in line)
    assert ("| unknown then — the console keeps only its newest record, "
            "from 2026-12-12 12:00 PT |") in row
    assert "| unknown — the mandate in force then is not kept |" in row
    assert "would have left" not in row and "stays" not in row
    assert "| Loops | 0 | 0 | 0 |" in body
    assert ("Rows whose mandate then is unknown — the console keeps only each "
            "initiative's newest mandate record, and it is newer than their "
            "proposal; not counted above: Loops 1.") in body.splitlines()
    assert "replay DRE-101 on proposal" in out and "unknown — the mandate" in out


def test_replay_reads_a_record_older_than_the_proposal_as_signed_then(
        mandates, standing, monkeypatch, capsys):
    mandates({"DRE-101": LOOPS},
             {"i1": [_mandate_record("Loops", created="2026-11-15T20:00:00Z")]})
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO)])]}, {})
    replay(lops, capsys)
    (body,) = posted(lops)
    row = next(line for line in body.splitlines() if "| DRE-101 |" in line)
    assert "signed 2026-11-15" in row and "would have left" in row
    assert "| Loops | 1 | 1 | 0 |" in body
    assert "mandate then is unknown" not in body


def test_replay_does_not_read_the_ceo_ids_config(mandates, standing, monkeypatch, capsys):
    """The author check is retired (DRE-10263), so a malformed
    `config/green-light-reply.json` cannot fail the replay."""
    import green_light_reply

    def broken(*_a, **_k):
        raise ValueError("config/green-light-reply.json is malformed")

    monkeypatch.setattr(green_light_reply, "ceo_user_ids", broken)
    mandates({"DRE-101": LOOPS}, SIGNED)
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [proposal([("DRE-101", REPO)])]}, {})
    code, _out = replay(lops, capsys)
    assert code == 0
    (body,) = posted(lops)
    assert "| DRE-101 |" in body
    assert "green_light_reply" not in (ROOT / "scripts" / "mandate_intake.py").read_text(
        encoding="utf-8")


def test_replay_uses_a_committed_draft_and_names_it_a_draft(mandates, standing, monkeypatch,
                                                            capsys):
    # Loops has no signed mandate; config/auto-start-replay.json commits a
    # draft for it holding agent-bureau.
    assert "Loops" in delegated_acts.draft_mandates()
    mandates({"DRE-101": LOOPS}, {})
    monkeypatch.setattr(door_reads, "linear_lane_history", history({}))
    lops = FakeLops({CARD: [proposal([("DRE-101", "agent-bureau")])]}, {})
    replay(lops, capsys)
    (body,) = posted(lops)
    row = next(line for line in body.splitlines() if "| DRE-101 |" in line)
    assert "draft" in row


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #


def test_the_module_spells_its_tag_once_and_posts_through_the_receipt_writer():
    source = (ROOT / "scripts" / "mandate_intake.py").read_text(encoding="utf-8")
    assert 'TAG = "mandate-intake:"' in source
    assert source.count('pipeline_act.receipt("mandate-intake",') == 1
    assert source.count('pipeline_act.receipt("mandate-intake-replay",') == 1
    assert "not built yet" not in source
