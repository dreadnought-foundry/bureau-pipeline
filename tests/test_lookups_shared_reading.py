"""The remaining lookups take a pull request by the shared reading.

`card_pr` says which pull requests count. A listing that does not say is
unread, never "none". A search names its order, so the newest is always in it.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
os.environ.setdefault("REPO", "o/r")
import blocker_branch_pr  # noqa: E402
import blocker_class  # noqa: E402
import card_pr  # noqa: E402
import dedupe_dispatch  # noqa: E402
import deliver_rescue  # noqa: E402
import push_rescue  # noqa: E402
import reconcile  # noqa: E402
import repair_card  # noqa: E402
import repair_finish  # noqa: E402

OURS = {"isCrossRepository": False}
OTHER = {"isCrossRepository": True}
UNSAID = ({}, {"isCrossRepository": None}, {"isCrossRepository": "false"})
CARD, BRANCH = "DRE-9001", "agent/DRE-9001-a-change"
REPAIR = "repair/DRE-9001-abcdef1"


def row(number, said, **more):
    return {"number": number, "url": f"https://github.com/o/r/pull/{number}", "state": "OPEN",
            "headRefName": BRANCH, "headRefOid": "a" * 40, "mergedAt": None, **more, **said}


def many(count, **more):
    return [row(500 + n, OTHER, **more) for n in range(count)]


def asks(argv):
    return "isCrossRepository" in argv[argv.index("--json") + 1].split(",")


def tool(rows, seen=None):
    """`run` as the two rescue scripts call it."""
    def run(argv, **_):
        assert asks(argv)
        if seen is not None:
            seen.append(argv)
        return 0, json.dumps(rows), ""
    return run


# the record GitHub's REST answers give ------------------------------------ #

def rest(head="o/r", base="o/r"):
    return {"number": 9, "head": {"ref": REPAIR, "repo": head and {"full_name": head}},
            "base": {"ref": "main", "repo": {"full_name": base}}}


def without(*path):
    record = rest()
    at = record
    for key in path[:-1]:
        at = at[key]
    del at[path[-1]]
    return record


def test_a_rest_record_says_whose_it_is():
    assert card_pr.whose_rest(rest()) == card_pr.OURS
    assert card_pr.whose_rest(rest(head="O/R")) == card_pr.OURS
    assert card_pr.whose_rest(rest(head="x/r")) == card_pr.OTHER
    # The repository was deleted: GitHub says so with a plain null.
    assert card_pr.whose_rest(rest(head=None)) == card_pr.OTHER
    assert card_pr.ours_rest(rest()) and not card_pr.ours_rest(rest(head="x/r"))


@pytest.mark.parametrize("record", [
    None, [], "o/r", {}, without("head"), without("head", "repo"),
    without("head", "repo", "full_name"), without("base"), without("base", "repo"),
    without("base", "repo", "full_name"), rest(head=" "), rest(base=""), rest(base=None),
    {**rest(), "head": None}, {**rest(), "head": {"repo": "o/r"}},
    {**rest(), "base": {"repo": None}}, {**rest(head=None), "base": {}},
])
def test_a_rest_record_that_does_not_say_is_unread(record):
    assert card_pr.whose_rest(record) == card_pr.UNSAID
    with pytest.raises(card_pr.PrLookupError):
        card_pr.ours_rest(record)


# the two rescues ---------------------------------------------------------- #

def existing(*rows):
    return push_rescue._existing_pr(BRANCH, "o/r", "t", run=tool(list(rows)), workdir=".")


def test_a_push_finds_the_one_that_counts():
    assert existing(row(9, OTHER), row(7, OURS)).endswith("/7")
    assert existing(row(9, OTHER)) == "" == existing()


@pytest.mark.parametrize("rows", [[row(9, said)] for said in UNSAID] + [many(30)])
def test_a_push_reads_an_unclear_listing_as_unread(rows):
    assert existing(*rows) == "unreadable"


def on_branch(*rows):
    return deliver_rescue._branch_pull_request(BRANCH, "o/r", "t", run=tool(list(rows)),
                                               workdir=".")


def test_a_delivery_finds_the_one_that_counts():
    assert on_branch(row(9, OTHER), row(7, OURS, state="MERGED")) == ("7", "MERGED", "")
    assert on_branch(row(9, OTHER))[2].startswith("no pull request found")


@pytest.mark.parametrize("rows", [[row(9, said)] for said in UNSAID] + [many(30)])
def test_a_delivery_goes_no_further_on_an_unclear_listing(rows):
    number, state, error = on_branch(*rows)
    assert (number, state) == ("", "") and "could not" in error


def of_card(*rows):
    return deliver_rescue.open_card_pull_requests(CARD, "o/r", "t", run=tool(list(rows)),
                                                  workdir=".")


def test_the_cards_open_ones_are_those_that_count():
    found, error = of_card(row(9, OTHER), row(7, OURS), row(5, {}, headRefName="agent/DRE-1-x"))
    assert ([p.number for p in found], error) == (["7"], "")


@pytest.mark.parametrize("said", UNSAID)
def test_the_cards_open_ones_are_unread_on_an_unclear_listing(said):
    found, error = of_card(row(7, OURS), row(9, said))
    assert found == [] and "could not" in error


# the blocker's branch ----------------------------------------------------- #

def closed(monkeypatch, *rows):
    def read(argv, *_):
        assert asks(argv)
        return json.dumps(rows)
    monkeypatch.setattr(blocker_branch_pr, "_read", read)
    return blocker_branch_pr._closed_by_a_person("o/r", BRANCH, CARD)


def test_a_closed_one_counts_only_when_it_is_the_cards(monkeypatch):
    assert closed(monkeypatch, row(9, OTHER)) is False
    assert closed(monkeypatch, row(9, OTHER), row(7, OURS)) is True


@pytest.mark.parametrize("rows", [[row(9, said)] for said in UNSAID] + [many(30)])
def test_an_unclear_closed_listing_is_not_now(monkeypatch, rows):
    with pytest.raises(blocker_class.NotNow):
        closed(monkeypatch, *rows)


# the repair branches ------------------------------------------------------ #

def finisher(monkeypatch, *rows):
    ops = repair_finish._Ops()

    def gh(*args):
        assert asks(list(args))
        return subprocess.CompletedProcess(args, 0, json.dumps(rows), "")
    monkeypatch.setattr(ops, "_gh", gh, raising=False)
    return ops.pulls_for_head("o/r", REPAIR)


def settler(monkeypatch, *rows):
    ops = repair_card._SettleOps("o/r")

    def gh(argv, **_):
        assert asks(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps(rows), "")
    monkeypatch.setattr(repair_card.subprocess, "run", gh)
    return ops


def sweeper(monkeypatch, *rows):
    def read(*args, **_):
        assert asks(list(args))
        return json.dumps(rows)
    monkeypatch.setattr(reconcile, "gh_read", read)
    monkeypatch.setattr(reconcile, "_gh_as_reader", read)
    monkeypatch.setattr(reconcile, "_degraded", [])
    monkeypatch.setattr(reconcile, "_read_failures", [])  # or a later whole-sweep test stops on them
    return reconcile._RepairSettleOps()


def test_a_repair_branch_has_only_the_pull_requests_that_count(monkeypatch):
    rows = [row(9, OTHER, state="CLOSED"), row(7, OURS)]
    assert [p["number"] for p in finisher(monkeypatch, *rows)] == [7]
    assert finisher(monkeypatch, rows[0]) == []
    for ops in (settler, sweeper):
        assert ops(monkeypatch, *rows).pulls_for_head(REPAIR) == ["OPEN"]
        assert ops(monkeypatch, rows[0]).pulls_for_head(REPAIR) == []


@pytest.mark.parametrize("rows", [[row(9, said)] for said in UNSAID] + [many(30)])
def test_a_repair_branchs_unclear_listing_is_none(monkeypatch, rows):
    assert finisher(monkeypatch, *rows) is None
    for ops in (settler, sweeper):
        assert ops(monkeypatch, *rows).pulls_for_head(REPAIR) is None


def test_the_open_heads_are_those_that_count(monkeypatch):
    rows = [row(9, OTHER, headRefName="repair/x"), row(7, OURS, headRefName=REPAIR)]
    for ops in (settler, sweeper):
        assert ops(monkeypatch, *rows).open_pull_head_refs() == [REPAIR]


@pytest.mark.parametrize("said", UNSAID)
def test_the_open_heads_are_unread_on_an_unclear_listing(monkeypatch, said):
    assert sweeper(monkeypatch, row(9, said)).open_pull_head_refs() is None
    with pytest.raises(card_pr.PrLookupError):
        settler(monkeypatch, row(9, said)).open_pull_head_refs()


# the sweep ---------------------------------------------------------------- #

@pytest.fixture
def sweep(monkeypatch):
    seen = SimpleNamespace(rows=[], done=[], reads=[], writes=[], asked=[])

    def read(*args, **_):
        assert asks(list(args))
        seen.asked.append(args)
        return json.dumps(seen.rows)
    monkeypatch.setattr(reconcile, "_gh_as_reader", read)
    monkeypatch.setattr(reconcile, "_read_failures", seen.reads)
    monkeypatch.setattr(reconcile, "_write_failures", seen.writes)
    for name in ("_resync_one_head", "_flag_one_silent_pr"):
        monkeypatch.setattr(reconcile, name, lambda pr: seen.done.append(pr["number"]))
    return seen


@pytest.mark.parametrize("step", ["resync_desynced_heads", "flag_no_checks_prs"])
def test_the_sweep_acts_on_those_that_count(sweep, step):
    sweep.rows = [row(9, OTHER), row(7, OURS), row(5, OURS)]
    getattr(reconcile, step)()
    assert sweep.done == [7, 5] and not sweep.reads + sweep.writes


@pytest.mark.parametrize("step", ["resync_desynced_heads", "flag_no_checks_prs"])
@pytest.mark.parametrize("said", UNSAID)
def test_the_sweep_skips_an_unclear_one_says_so_and_goes_on(sweep, step, said):
    sweep.rows = [row(9, said), row(7, OURS)]
    getattr(reconcile, step)()
    assert sweep.done == [7]
    [line] = sweep.reads + sweep.writes
    assert "#9" in line


@pytest.mark.parametrize("step", ["resync_desynced_heads", "flag_no_checks_prs"])
def test_the_sweep_looks_at_the_newest_thirty_of_ours(sweep, step, capsys):
    others = [row(500 + n, OTHER) for n in range(60)]
    sweep.rows = [*others, *[row(n, OURS) for n in range(40, 0, -1)]]
    getattr(reconcile, step)()
    assert sweep.done == list(range(40, 10, -1)) and not sweep.reads + sweep.writes
    [asked] = sweep.asked
    assert asked[asked.index("--limit") + 1] == "100"
    assert "WARNING" not in capsys.readouterr().out


@pytest.mark.parametrize("step", ["resync_desynced_heads", "flag_no_checks_prs"])
def test_the_sweep_says_when_ours_may_be_past_the_end(sweep, step, capsys):
    sweep.rows = [row(7, OURS), *[row(500 + n, OTHER) for n in range(99)]]
    getattr(reconcile, step)()
    assert sweep.done == [7]
    assert "WARNING" in capsys.readouterr().out


def test_the_branches_with_a_pull_request_are_those_that_count(sweep):
    sweep.rows = [row(9, OTHER), row(8, OTHER, headRefName="agent/DRE-2-x"), row(7, OURS)]
    assert reconcile.pr_head_refs() == {BRANCH: 7}


@pytest.mark.parametrize("said", UNSAID)
def test_the_branches_are_unread_on_an_unclear_listing(sweep, said):
    sweep.rows = [row(9, said), row(7, OURS)]
    assert reconcile.pr_head_refs() is None


# an open pull request in any repository ------------------------------------ #

def held(record, body=f"Closes {CARD}", ref="agent/other"):
    def run(args, token=None):
        if "search/issues" in " ".join(args):
            return json.dumps({"total_count": 1, "incomplete_results": False, "items": [{
                "html_url": "https://github.com/o/r/pull/9", "state": "open", "body": body}]})
        return json.dumps({"head": {"ref": ref, **record}})
    return reconcile._open_pr_for(run, "o", CARD, "t", {})


@pytest.mark.parametrize("how", [{}, {"body": "", "ref": BRANCH}])
def test_a_card_is_held_only_by_one_that_counts(how):
    assert held({"repo": {"full_name": "o/r"}}, **how) == "o/r#9"
    assert held({"repo": {"full_name": "O/R"}}, **how) == "o/r#9"
    for record in ({"repo": {"full_name": "x/r"}}, {"repo": None}):
        assert held(record, **how) is None


@pytest.mark.parametrize("record", [{}, {"repo": {}}, {"repo": {"full_name": ""}}])
def test_a_record_that_does_not_say_is_unread(record):
    with pytest.raises(card_pr.PrLookupError):
        held(record)


# the order, and how far a listing goes ------------------------------------- #

def test_every_card_search_asks_for_the_newest_first(monkeypatch):
    asked = []

    def read(args):
        asked.append(list(args))
        return "[]"
    card_pr.find(CARD, repo="o/r", run=read)
    monkeypatch.setattr(reconcile, "gh_read", lambda *a, **_: read(a))
    reconcile.pr_for(CARD)
    monkeypatch.setattr(dedupe_dispatch, "_pr_list", lambda *a: json.loads(read(a)))
    dedupe_dispatch._card_prs(CARD)
    searches = [a[a.index("--search") + 1] for a in asked if "--search" in a]
    assert searches == [f"head:agent/{CARD} sort:created-desc"] * 3


def guard(monkeypatch, capsys, plain, searched):
    asked = []

    def read(*args):
        asked.append(args)
        return searched if "--search" in args else plain
    monkeypatch.setattr(dedupe_dispatch, "_pr_list", read)
    found = dedupe_dispatch.agent_pr(dedupe_dispatch._card_prs(CARD), CARD)
    return found, asked, capsys.readouterr().err


def test_the_build_guard_reads_a_hundred_of_the_cards_own(monkeypatch, capsys):
    found, asked, err = guard(monkeypatch, capsys, [], many(60) + [row(7, OURS)])
    assert found["number"] == 7 and not err
    assert asked[1][:2] == ("--limit", "100")


def test_the_build_guard_says_when_the_cards_own_may_be_past_the_end(monkeypatch, capsys):
    found, _, err = guard(monkeypatch, capsys, [], many(100))
    assert found is None and CARD in err and "full" in err
    assert not guard(monkeypatch, capsys, [], many(99))[2]


# the workflows ------------------------------------------------------------ #

def steps(name):
    doc = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
    return [s for job in doc["jobs"].values() for s in job.get("steps") or []]


def listing(name, text):
    """The step that holds `text`, and each of its listings on one line."""
    [run] = [s["run"] for s in steps(name) if text in str(s.get("run"))]
    joined = run.replace("\\\n", " ")
    return run, re.findall(r"gh pr list [^\n]*", joined)


WRITERS = [("groom-week.yml", "groom-replay-cases"), ("tests.yml", "durations-pr.md"),
           ("model-adoption.yml", "pin-pr-body.md")]


@pytest.mark.parametrize("name, text", WRITERS)
def test_a_workflow_updates_only_one_that_counts(name, text):
    runs = [s["run"] for s in steps(name) if "EXISTING=$(gh pr list" in str(s.get("run"))
            and text in s["run"]]
    [run] = runs
    [line] = re.findall(r"gh pr list [^\n]*", run.replace("\\\n", " "))
    assert "isCrossRepository" in line.split("--json", 1)[1].split()[0]
    query = re.search(r"--jq '([^']+)'", line)[1]

    def answer(*rows):
        return subprocess.run(["jq", "-r", query], input=json.dumps(rows), text=True,
                              capture_output=True, check=True).stdout.strip()
    assert answer(row(9, OTHER)) == "" == answer(*(row(9, said) for said in UNSAID))
    assert answer(row(9, OTHER), row(7, OURS)).endswith("7")


@pytest.mark.parametrize("text", ["fallback_branch, record_branch", "import PR_TITLE_PREFIX"])
def test_only_one_that_counts_holds_the_line(tmp_path, text):
    [run] = [s["run"] for s in steps("model-adoption.yml")
             if text in str(s.get("run")) and "open-prs.json" in s["run"]]
    assert re.search(r"--json \S*isCrossRepository", run)
    script = re.search(r"python3 -I - <<'PY'\n(.*?)\nPY", run, re.S)[1]
    from claude_code_pin import PR_TITLE_PREFIX
    from model_adoption_actions import fallback_branch

    def flight(said):
        (tmp_path / "open-prs.json").write_text(json.dumps(
            [row(9, said, title=PR_TITLE_PREFIX + " x", headRefName=fallback_branch("x"))]))
        (tmp_path / "out").write_text("")
        subprocess.run([sys.executable, "-I", "-"], input=script, text=True, cwd=ROOT, check=True,
                       capture_output=True,
                       env={**os.environ, "RUNNER_TEMP": str(tmp_path), "TITLE": "t",
                            "GITHUB_OUTPUT": str(tmp_path / "out")})
        return (tmp_path / "out").read_text().strip()
    assert flight(OURS) == "in_flight=true" and flight(OTHER) == "in_flight=false"
    for said in UNSAID:
        assert flight(said) == "in_flight=true", "unread holds the line"


def test_the_gates_own_lookup_reads_a_hundred():
    _, [line] = listing("merge-gate.yml", 'echo "resolved PR:')
    assert "--limit 100 " in line


# three tries -------------------------------------------------------------- #

@pytest.mark.parametrize("name", ["verify.yml", "qa-review.yml"])
@pytest.mark.parametrize("answers, code, asked", [
    (['{"isCrossRepository": false}'], 0, 1),
    (["", "", '{"isCrossRepository": false}'], 0, 3),
    (["", "", "", '{"isCrossRepository": false}'], 1, 3),
    (["{}", '{"isCrossRepository": false}'], 0, 2),
    (['{"isCrossRepository": true}', '{"isCrossRepository": false}'], 1, 1),
])
def test_an_asked_for_run_reads_a_missed_answer_again(tmp_path, name, answers, code, asked):
    [step] = [s for s in steps(name) if s.get("name") == "Read only our own pull requests"]
    for n, said in enumerate(answers, 1):
        (tmp_path / f"a{n}").write_text(said)
    (tmp_path / "gh").write_text(
        f'#!/bin/bash\necho x >> {tmp_path}/n\nn=$(($(wc -l < {tmp_path}/n)))\n'
        f'[ -s {tmp_path}/a$n ] || exit 1\ncat {tmp_path}/a$n\n')
    (tmp_path / "sleep").write_text("#!/bin/bash\n")
    for name_ in ("gh", "sleep"):
        (tmp_path / name_).chmod(0o755)
    ran = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step["run"]],
                         capture_output=True, text=True, cwd=tmp_path,
                         env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "PR": "9"})
    assert ran.returncode == code, ran.stderr
    assert len((tmp_path / "n").read_text().split()) == asked
