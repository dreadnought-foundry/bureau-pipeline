"""The sweep's shared listings and the medic take only what is our own.

`card_pr` says which pull requests count, and a listing that does not say is
unread. The diagnosis runs only for our own runs, and a run names a card only
when it is one of them.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
os.environ.setdefault("REPO", "o/r")
import card_pr  # noqa: E402
import medic_retry  # noqa: E402
import proof_dispatch  # noqa: E402
import reconcile  # noqa: E402
import repair_card  # noqa: E402
import test_hand_built_open_pr_to_review as hand_built  # noqa: E402
import test_planning_hold_escalation as planning  # noqa: E402
import test_proof_record_stuck as stuck  # noqa: E402
from test_medic_environment_hold import fires  # noqa: E402

OURS = {"isCrossRepository": False}
OTHER = {"isCrossRepository": True}
UNSAID = ({}, {"isCrossRepository": None}, {"isCrossRepository": "false"})


def row(number, said, branch="agent/DRE-9001-a-change", **more):
    return {"number": number, "headRefName": branch, "headRefOid": "a" * 40,
            "baseRefName": "main", "mergeStateStatus": "CLEAN", "isDraft": False,
            "comments": [], "state": "OPEN", **more, **said}


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        reconcile.reset_sweep_cards()
        reconcile._write_failures.clear()
        reconcile._read_failures.clear()
    wipe()
    yield
    wipe()


# the two shared listings --------------------------------------------------- #

LISTINGS = {
    "newest": lambda: reconcile._open_pr_listing(),
    "every": lambda: reconcile._every_open_pr("a step"),
}


def answer(monkeypatch, *rows):
    asked = []

    def read(*args):
        asked.append(args)
        return json.dumps(rows)

    monkeypatch.setattr(reconcile, "_gh_as_reader", read)
    return asked


@pytest.mark.parametrize("name", LISTINGS)
def test_a_listing_holds_those_that_count(monkeypatch, name):
    asked = answer(monkeypatch, row(9, OTHER), row(7, OURS))
    assert [pr["number"] for pr in LISTINGS[name]()] == [7]
    assert "isCrossRepository" in asked[0][asked[0].index("--json") + 1].split(",")
    assert reconcile._write_failures == []


@pytest.mark.parametrize("name", LISTINGS)
@pytest.mark.parametrize("said", UNSAID)
def test_an_unclear_listing_is_unread_and_heard(monkeypatch, name, said):
    answer(monkeypatch, row(7, OURS), row(9, said))
    assert LISTINGS[name]() is None
    assert len(reconcile._write_failures) == 1


def test_the_newest_thirty_are_the_newest_thirty_of_ours(monkeypatch, capsys):
    others = [row(500 + n, OTHER) for n in range(60)]
    asked = answer(monkeypatch, *others, *[row(n, OURS) for n in range(40, 0, -1)])
    assert [pr["number"] for pr in reconcile._open_pr_listing()] == list(range(40, 10, -1))
    assert asked[0][asked[0].index("--limit") + 1] == "100"
    assert "WARNING" not in capsys.readouterr().out


def test_the_newest_thirty_say_when_ours_may_be_past_the_end(monkeypatch, capsys):
    answer(monkeypatch, row(7, OURS), *[row(500 + n, OTHER) for n in range(99)])
    assert [pr["number"] for pr in reconcile._open_pr_listing()] == [7]
    assert "WARNING" in capsys.readouterr().out


@pytest.mark.parametrize("said, moves", [(OTHER, 0), (OURS, 1)])
def test_a_hand_built_card_moves_only_on_one_that_counts(monkeypatch, said, moves):
    answer(monkeypatch, {**hand_built._pr(), **said})
    done = hand_built._run([], [hand_built._card()],
                           _open_pr_listing=reconcile._open_pr_listing)
    assert done.cmd_advance.call_count == done.cmd_comment.call_count == moves


@pytest.mark.parametrize("said, repaired", [(OTHER, True), (OURS, False)])
def test_a_frozen_card_is_held_back_only_by_one_that_counts(monkeypatch, said, repaired):
    # Behind more than thirty newer ones that don't count.
    asked = answer(monkeypatch, *[row(500 + n, OTHER, branch=f"other/{n}") for n in range(130)],
                   row(7, said, branch=f"agent/{planning.DRE_2415}-something"))
    board = planning._Board([planning._frozen_card()], prs=reconcile._every_open_pr("a step"))
    assert asked[0][asked[0].index("--limit") + 1] == str(reconcile.OPEN_PR_LISTING_CEILING)
    assert bool(board.run(reconcile.repair_frozen_planning_holds)) is repaired


def test_only_one_that_counts_is_looked_at_for_another_review(monkeypatch):
    looked = []
    monkeypatch.setattr(reconcile, "_review_checks_at_head",
                        lambda sha: looked.append(sha))
    monkeypatch.setattr(reconcile, "gh", lambda *args: "[]")
    answer(monkeypatch, row(9, OTHER, headRefOid="f" * 40))
    reconcile.recover_crashed_reviews()
    assert looked == []
    answer(monkeypatch, row(9, OTHER, headRefOid="f" * 40), row(7, OURS))
    reconcile.recover_crashed_reviews()
    assert set(looked) == {"a" * 40}


# listings of every branch: full, with one that doesn't count in it --------- #

def crowd(limit, branch):
    return [row(7, OURS, branch=branch)] + [
        row(500 + n, OTHER, branch=f"other/{n}") for n in range(limit - 1)]


def test_every_own_is_unread_when_ours_may_be_past_the_end():
    mine = [row(n, OURS) for n in range(3)]
    assert card_pr.every_own(mine, 3) == mine
    assert card_pr.every_own([row(9, OTHER), mine[0]], 3) == [mine[0]]
    with pytest.raises(card_pr.PrLookupError):
        card_pr.every_own([row(9, OTHER), *mine[:2]], 3)


def test_the_repair_heads_by_hand_are_unread(monkeypatch):
    ops = repair_card._SettleOps("o/r", "main")
    monkeypatch.setattr(ops, "_json", lambda *args: crowd(50, "repair/DRE-1-a"))
    with pytest.raises(card_pr.PrLookupError):
        ops.open_pull_head_refs()


def settling(monkeypatch, *rows):
    monkeypatch.setattr(reconcile, "gh_read", lambda *args, **_: json.dumps(rows))
    return reconcile._RepairSettleOps()


def test_the_sweeps_repair_heads_are_unread_and_heard(monkeypatch):
    assert settling(monkeypatch, *crowd(100, "repair/DRE-1-a")).open_pull_head_refs() is None
    assert len(reconcile._read_failures) == 1
    reconcile._read_failures.clear()
    assert settling(monkeypatch, *crowd(99, "repair/DRE-1-a")).open_pull_head_refs() == [
        "repair/DRE-1-a"]
    assert reconcile._read_failures == []


@pytest.mark.parametrize("said", UNSAID)
def test_an_unclear_repair_listing_is_heard(monkeypatch, said):
    assert settling(monkeypatch, row(9, said)).pulls_for_head("repair/DRE-1-a") is None
    assert len(reconcile._read_failures) == 1


def test_a_read_that_failed_stays_a_line(monkeypatch):
    def refuse(*_, **__):
        raise RuntimeError("HTTP 403")

    monkeypatch.setattr(reconcile, "gh_read", refuse)
    assert reconcile._RepairSettleOps().open_pull_head_refs() is None
    assert reconcile._read_failures == []


def test_the_open_record_heads_are_unread(monkeypatch):
    limit = proof_dispatch.OPEN_HEADS_LIMIT
    rows = crowd(limit, "agent/DRE-9001-proof-record")
    monkeypatch.setattr(reconcile, "gh_read", lambda *args: json.dumps(rows))
    with pytest.raises(card_pr.PrLookupError):
        proof_dispatch.open_record_heads("o/r")
    rows.pop()
    assert list(proof_dispatch.open_record_heads("o/r")) == ["agent/DRE-9001-proof-record"]


# the standing records' sweep ----------------------------------------------- #

def records(*prs):
    return stuck.World(list(prs), [stuck._card(lane="Queued")])


@pytest.mark.parametrize("said", UNSAID)
def test_a_record_with_an_unclear_answer_is_heard(said):
    pr = {k: v for k, v in stuck._pr(9).items() if k != "isCrossRepository"}
    at = records({**pr, **said})
    (failure,) = at.run()
    assert "#9" in failure and at.bodies() == []


def test_a_full_list_of_records_is_heard(monkeypatch):
    import proof_record_stuck

    monkeypatch.setattr(proof_record_stuck, "LIST_LIMIT", 2)
    other = {**stuck._pr(9), "headRefName": "other/x", **OTHER}
    assert records(other).run() == []
    assert len(records(other, {**other, "number": 10}).run()) == 1


# the medic ----------------------------------------------------------------- #

REPO = "o/r"
#: (event, head repository) of a run -> is it one of ours?
RUNS = [
    ("pull_request", REPO, True), ("pull_request", REPO.upper(), True),
    ("pull_request", "x/r", False), ("pull_request", "", False),
    ("pull_request_review", "", False), ("push", "x/r", False),
    ("push", REPO, True), ("repository_dispatch", "", True), ("", "", True),
]


@pytest.mark.parametrize("event, head, ours", RUNS)
def test_a_run_names_a_card_only_when_it_is_ours(event, head, ours, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(medic_retry, "card_facts", lambda *_, **__: {
        "state": "In Progress", "labels": [], "comments": []})
    log = tmp_path / "log.txt"
    log.write_text("bureau-card: DRE-9002\n")
    facts = ["--branch", "agent/DRE-9001-a-change", "--log", str(log), "--event", event,
             "--head-repository", head, "--repository", REPO]
    assert medic_retry.main(["diagnosis-target", "--workflow", "CI", *facts]) == 0
    said = capsys.readouterr().out
    assert ("target=DRE-9001" in said) is ours and ("DRE-9002" in said) is False
    assert ours or "kind=notice" in said
    assert medic_retry.main(["decide", "--workflow", "CI", *facts]) == 0
    assert ("card=DRE-9001" in capsys.readouterr().out) is ours


def medic():
    return yaml.safe_load((ROOT / ".github/workflows/medic.yml").read_text())["jobs"]


def step(job, **want):
    return next(s for s in medic()[job]["steps"]
                if all(s.get(k) == v for k, v in want.items()))


RUN = "github.event.workflow_run."


@pytest.mark.parametrize("head, starts", [(REPO, True), ("x/r", False), ("", False)])
def test_the_diagnosis_runs_only_for_our_own_runs(head, starts):
    context = {f"{RUN}conclusion": "failure", f"{RUN}run_attempt": 2,
               f"{RUN}head_repository.full_name": head, "github.repository": REPO,
               **{f"needs.classify.outputs.{k}": "" for k in
                  ("infra_crash", "class", "rule", "limit")}}
    assert fires(medic()["diagnose"]["if"], context) is starts


def test_the_log_says_so():
    text = step("classify", id="r")["run"]
    start = text.index('if [ "$HEAD_REPOSITORY" != "$GITHUB_REPOSITORY" ]')
    block = text[start:text.index("\nfi", start) + 3]
    assert "only for our own runs" in block
    for head, said in ((REPO, False), ("x/r", True), ("", True)):
        done = subprocess.run(["bash", "-c", block], text=True,
                              capture_output=True, check=True,
                              env={**os.environ, "HEAD_REPOSITORY": head,
                                   "GITHUB_REPOSITORY": REPO})
        assert bool(done.stdout.strip()) is said


def test_the_target_step_passes_whose_run_it_is():
    target = step("diagnose", id="target")
    for flag in ('--event "$EVENT"', '--head-repository "$HEAD_REPOSITORY"',
                 '--repository "$GITHUB_REPOSITORY"'):
        assert flag in target["run"]
    assert target["env"]["HEAD_REPOSITORY"] == "${{ github.event.workflow_run.head_repository.full_name }}"
    assert target["env"]["EVENT"] == "${{ github.event.workflow_run.event }}"


@pytest.mark.parametrize("head, card", [(REPO, "DRE-9001"), ("x/r", "none"), ("", "none")])
def test_the_infra_note_reads_the_branch_only_for_our_own_run(head, card):
    note = step("backoff", name="Note reviewer-down (infra) on the card — no rerun")
    script = note["run"]
    until = script.index("\n", script.index("backing off (no rerun"))
    done = subprocess.run(["bash", "-c", script[:until]], text=True, capture_output=True,
                          check=True, env={**os.environ, "HEAD_REPOSITORY": head,
                                           "GITHUB_REPOSITORY": REPO, "CLASSIFIED_CARD": "",
                                           "RUN_URL": "u", "HEAD_BRANCH": "agent/DRE-9001-x"})
    assert f"card={card}" in done.stdout


@pytest.mark.parametrize("rows, counted", [
    ([row(9, OTHER, state="CLOSED")], "0"), ([row(7, OURS, state="CLOSED")], "1"),
    ([row(7, OURS, state="MERGED")], "0"), *[([row(9, s, state="CLOSED")], "unread") for s in UNSAID],
])
def test_the_closed_ones_counted_are_our_own(rows, counted):
    script = step("diagnose", id="verdict")["run"]
    start = script.index("CLOSED=unread")
    end = script.index("\n", script.index("counted ${CLOSED}"))
    fake = "gh() { case \"$*\" in *isCrossRepository*) printf '%s' \"$ROWS\" ;; *) return 1 ;; esac; }\n"
    done = subprocess.run(["bash", "-c", fake + script[start:end]], text=True,
                          capture_output=True, check=True,
                          env={**os.environ, "ROWS": json.dumps(rows), "REPO": REPO,
                               "HEAD_BRANCH": "agent/DRE-9001-x"})
    assert f"counted {counted} pull" in done.stdout
