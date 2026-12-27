"""RED-first: the sweep sends a pull request the red-main hold kept back to
the gate once the hold lifts (DRE-10737).

In a `prelaunch` repo the merge gate holds every pull request but the repair
while `main` is red and its repair is in flight (DRE-10733). The gate wakes
on a pull request's own CI runs, comments and reviews, never on `main`'s CI,
and `reconcile._regate_reason` sends back only a head whose newest critic
verdict is APPROVE, and never a third time. So a held pull request with a
`REQUEST_CHANGES` review, or with an APPROVE already sent back twice, is
stranded once the repair merges.

`scripts/red_main_wake.py sweep --repo <owner/name>` is the wake. It is driven
here through `sweep()` with every command it runs — the stage reader it
starts, `red_main_hold.read`'s own `gh api` reads of `main`, the open pull
request listing and `reconcile._read_whole_threads`' re-read through
`reconcile.gh_read`, and the dispatch through `reconcile.gh_dispatch` —
answered by ONE fake `subprocess.run`, so the commands test sees every
command there is.

Run: cd bureau-pipeline && python3 -m pytest tests/test_red_main_wake.py -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/deltasolv")
os.environ.setdefault("REPO_SLUG", "deltasolv")
os.environ.setdefault("GH_TOKEN", "x")

import reconcile  # noqa: E402
import red_main_hold  # noqa: E402
import red_main_wake as wake  # noqa: E402

REPO = "dreadnought-foundry/deltasolv"
WORKFLOW = ROOT / ".github" / "workflows" / "reconcile.yml"
MAIN_SHA = "ee" * 20
SHA12 = MAIN_SHA[:12]
#: The qa-bot as `gh pr list --json comments` and `gh pr view --json comments`
#: name it: GraphQL, so no `[bot]` suffix.
QA = "agent-bureau-qa-bot"
CI = ".github/workflows/tests.yml"


def _head(number: int) -> str:
    return f"{number:040x}"


def _at(minute: int) -> str:
    return f"2026-12-19T{10 + minute // 60:02d}:{minute % 60:02d}:00Z"


def _comment(body: str, minute: int, login: str = QA) -> dict:
    return {"author": {"login": login}, "body": body, "createdAt": _at(minute)}


def _held(number: int, minute: int = 10, *, head: str | None = None,
          login: str = QA) -> dict:
    return _comment(red_main_hold.held_note(head or _head(number), SHA12, "#900"),
                    minute, login)


def _lifted(number: int, minute: int = 20) -> dict:
    return _comment(red_main_hold.lifted_note(_head(number), SHA12, f"main is green at {SHA12}"),
                    minute)


def _verdict(token: str, number: int, minute: int = 5) -> dict:
    return _comment(f"🔎 QA Critic — VERDICT: {token} cause:defect @{_head(number)}\n\n"
                    "## For the fixing agent\n1. FINDING: something.\n", minute)


def _receipt(number: int, again: bool, minute: int) -> dict:
    word = " again" if again else ""
    return _comment(f"🔁 regate @{_head(number)}{word}: sent back to the merge gate", minute)


def _pr(number: int, comments: list, *, branch: str | None = None,
        draft: bool = False) -> dict:
    return {
        "number": number,
        "headRefName": branch if branch is not None else f"agent/DRE-{number}-the-work",
        "headRefOid": _head(number),
        "isDraft": draft,
        "comments": comments,
    }


def _ok(out: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=0, stdout=out, stderr="")


def _fail(err: str = "HTTP 502: Bad Gateway") -> SimpleNamespace:
    return SimpleNamespace(returncode=1, stdout="", stderr=err)


class World:
    """GitHub as the wake reads it, answered for every command it runs.

    `main` is one of green / red / unrepaired / unknown, modeled at the level
    of `red_main_hold.read`'s own reads: the default branch's head, its check
    runs and workflow runs, and — when red — the open pull requests into it,
    where Red-Main Repair's `repair/<sha>` pull request is the repair in
    flight.

    The Actions API refuses every token but the workflow's own, as it does
    the App token the sweep holds (`reconcile.gh_actions_read`), so a
    `/actions/runs` read that does not carry `actions_token` is a 403 —
    which `red_main_hold.read` turns into `main=unknown`."""

    def __init__(self, prs: list[dict], *, stage: str = "prelaunch", main: str = "green",
                 threads: dict | None = None, view_fails: tuple = (),
                 listing_fails: bool = False, dispatch_fails: tuple = (),
                 actions_token: str = "dispatch-token"):
        self.prs = prs
        self.stage = stage
        self.main = main
        self.threads = threads or {}
        self.view_fails = set(view_fails)
        self.listing_fails = listing_fails
        self.dispatch_fails = set(dispatch_fails)
        self.actions_token = actions_token
        self.commands: list[list[str]] = []
        #: Each command beside the GH_TOKEN it ran as — None when it ran
        #: as the ambient token.
        self.tokens: list[tuple[list[str], str | None]] = []
        self.dispatched: list[int] = []
        self.unexpected: list[list[str]] = []

    def run(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        self.commands.append(argv)
        token = (kwargs.get("env") or {}).get("GH_TOKEN")
        self.tokens.append((argv, token))
        if argv[1:2] and argv[1].endswith("release_stage.py"):
            assert argv[2:] == ["read", "--repo", REPO], argv
            return _ok(f"stage={self.stage}\nreason=read from the default branch\n")
        if argv[0] != "gh":
            self.unexpected.append(argv)
            return _fail("unmodeled")
        if argv[1:3] == ["pr", "list"]:
            if self.listing_fails:
                return _fail()
            fields = argv[argv.index("--json") + 1].split(",")
            return _ok(json.dumps([{f: p.get(f) for f in fields} for p in self.prs]))
        if argv[1:3] == ["pr", "view"]:
            number = int(argv[3])
            if number in self.view_fails:
                return _fail()
            return _ok(json.dumps({"comments": self.threads[number]}))
        if argv[1:3] == ["workflow", "run"]:
            number = int(argv[argv.index("-f") + 1].split("=", 1)[1])
            if number in self.dispatch_fails:
                return _fail("HTTP 403: Resource not accessible by integration")
            self.dispatched.append(number)
            return _ok()
        if argv[1] == "api":
            return self._api(argv, token)
        self.unexpected.append(argv)
        return _fail("unmodeled")

    def _api(self, argv, token=None):
        path = next(a for a in argv[2:] if "/" in a and not a.startswith("-"))
        if path == f"repos/{REPO}":
            return _ok("main\n")
        if "/branches/" in path:
            return _fail() if self.main == "unknown" else _ok(MAIN_SHA + "\n")
        if "/check-runs" in path:
            conclusion = "success" if self.main == "green" else "failure"
            rows = [{"name": "unit", "status": "completed", "conclusion": conclusion,
                     "check_suite": {"id": 1}}]
            return _ok("".join(json.dumps(r) + "\n" for r in rows))
        if "/actions/runs" in path:
            if token != self.actions_token:
                return _fail("HTTP 403: Resource not accessible by integration")
            rows = [{"id": 1, "name": "tests.yml", "path": CI, "event": "push",
                     "status": "completed", "conclusion": "success", "check_suite_id": 1,
                     "head_sha": MAIN_SHA}]
            return _ok("".join(json.dumps(r) + "\n" for r in rows))
        if "/pulls?" in path:
            pulls = ([{"number": 900, "state": "open",
                       "head": {"ref": f"repair/{MAIN_SHA}", "sha": "ff" * 20,
                                "repo": {"full_name": "o/r"}},
                       "base": {"ref": "main", "repo": {"full_name": "o/r"}}}] if self.main == "red" else [])
            return _ok("".join(json.dumps(p) + "\n" for p in pulls))
        self.unexpected.append(argv)
        return _fail("unmodeled")


@pytest.fixture
def world_of(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO", REPO)
    monkeypatch.setattr(reconcile, "REPO_SLUG", "deltasolv")
    monkeypatch.setattr(reconcile, "_read_failures", [])
    monkeypatch.setattr(reconcile, "_write_failures", [])
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "dispatch-token")
    monkeypatch.delenv("GH_READ_TOKEN", raising=False)

    def build(*args, **kwargs) -> World:
        world = World(*args, **kwargs)
        monkeypatch.setattr(subprocess, "run", world.run)
        return world
    return build


def _sweep(capsys) -> tuple[int, list[str]]:
    rc = wake.sweep(REPO)
    out = capsys.readouterr().out.splitlines()
    return rc, [line for line in out if line.startswith("red-main-wake:")]


def _stranded() -> list[dict]:
    """The three stranded shapes: a bound REQUEST_CHANGES, an APPROVE already
    sent back twice for its head, and no verdict at all — each held."""
    return [
        _pr(1, [_verdict("REQUEST_CHANGES", 1), _held(1)]),
        _pr(2, [_verdict("APPROVE", 2), _receipt(2, False, 6), _receipt(2, True, 8),
                _held(2)]),
        _pr(3, [_held(3)]),
    ]


# --------------------------------------------------------------------------
# the stranding
# --------------------------------------------------------------------------
def test_every_stranded_held_pull_request_goes_back_to_the_gate_once(world_of, capsys):
    world = world_of(_stranded())
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert sorted(world.dispatched) == [1, 2, 3]
    for n in (1, 2, 3):
        assert sum(1 for line in lines if line.startswith(f"red-main-wake: #{n} sent — ")) == 1
    assert lines[-1] == "red-main-wake: prelaunch, main=green, 3 held, 3 sent"


def test_the_dispatch_is_the_gate_stub_with_the_pull_request_number(world_of, capsys):
    world = world_of(_stranded())
    _sweep(capsys)
    runs = [c for c in world.commands if c[:3] == ["gh", "workflow", "run"]]
    assert runs == [["gh", "workflow", "run", "merge-gate.yml", "--repo", REPO,
                     "-f", f"pr_number={n}"] for n in (1, 2, 3)]


def test_bureau_pipeline_dispatches_its_self_merge_gate_stub(world_of, capsys, monkeypatch):
    monkeypatch.setattr(reconcile, "REPO_SLUG", "bureau-pipeline")
    world = world_of([_pr(3, [_held(3)])])
    _sweep(capsys)
    runs = [c for c in world.commands if c[:3] == ["gh", "workflow", "run"]]
    assert [c[3] for c in runs] == ["self-merge-gate.yml"]


def test_the_dispatch_rides_the_dispatch_token(world_of, capsys, monkeypatch):
    world = world_of([_pr(3, [_held(3)])])
    seen = {}
    run = world.run

    def recording(argv, **kwargs):
        if list(argv)[:3] == ["gh", "workflow", "run"]:
            seen["token"] = (kwargs.get("env") or {}).get("GH_TOKEN")
        return run(argv, **kwargs)
    monkeypatch.setattr(subprocess, "run", recording)
    _sweep(capsys)
    assert seen == {"token": "dispatch-token"}


def test_the_actions_reads_carry_the_dispatch_token(world_of, capsys):
    """The App token 403s on the Actions API, so `main`'s workflow-runs reads
    ride the workflow token the step holds as GH_DISPATCH_TOKEN; its other
    reads stay on the ambient token."""
    world = world_of([_pr(3, [_held(3)])])
    _sweep(capsys)
    api = [(c, t) for c, t in world.tokens if c[:2] == ["gh", "api"]]
    runs = [(c, t) for c, t in api if any("/actions/runs" in a for a in c)]
    others = [(c, t) for c, t in api if not any("/actions/runs" in a for a in c)]
    assert any(any(f"/actions/runs?head_sha={MAIN_SHA}" in a for a in c) for c, _ in runs)
    assert all(t == "dispatch-token" for _, t in runs), runs
    assert any(any("/branches/" in a for a in c) for c, _ in others)
    assert all(t != "dispatch-token" for _, t in others), others


def test_without_the_dispatch_token_main_reads_unknown_and_nothing_is_sent(
        world_of, capsys, monkeypatch):
    """The consequence the token is load-bearing for: without it every read of
    `main`'s workflow runs is refused, `main` reads unknown, and the wake is a
    no-op that says so."""
    monkeypatch.delenv("GH_DISPATCH_TOKEN")
    world = world_of(_stranded())
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert world.dispatched == []
    assert len(lines) == 1 and "main=unknown" in lines[0], lines


def test_the_listing_is_every_open_pull_request_with_its_comments(world_of, capsys):
    world = world_of(_stranded())
    _sweep(capsys)
    listings = [c for c in world.commands if c[:3] == ["gh", "pr", "list"]]
    assert listings == [["gh", "pr", "list", "--repo", REPO, "--state", "open",
                         "--limit", "1000", "--json",
                         "number,headRefName,headRefOid,isDraft,comments"]]


# --------------------------------------------------------------------------
# main and the stage
# --------------------------------------------------------------------------
def test_an_unrepaired_main_has_lifted_the_hold(world_of, capsys):
    world = world_of(_stranded(), main="unrepaired")
    _, lines = _sweep(capsys)
    assert sorted(world.dispatched) == [1, 2, 3]
    assert lines[-1] == "red-main-wake: prelaunch, main=unrepaired, 3 held, 3 sent"


@pytest.mark.parametrize("main", ["red", "unknown"])
def test_a_red_or_unread_main_sends_nothing(world_of, capsys, main):
    world = world_of(_stranded(), main=main)
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert world.dispatched == []
    assert not [c for c in world.commands if c[:3] in (["gh", "pr", "list"],
                                                       ["gh", "workflow", "run"])]
    assert len(lines) == 1 and f"main={main}" in lines[0], lines


def test_a_live_stage_reads_no_listing_and_sends_nothing(world_of, capsys):
    world = world_of(_stranded(), stage="live")
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert world.dispatched == []
    assert not [c for c in world.commands if c[:3] == ["gh", "pr", "list"]]
    assert not [c for c in world.commands if c[0] == "gh" and c[1] == "api"]
    assert len(lines) == 1 and "live" in lines[0], lines


def test_the_stage_is_read_by_the_stage_reader(world_of, capsys):
    world = world_of(_stranded())
    _sweep(capsys)
    readers = [c for c in world.commands if c[1:2] and c[1].endswith("release_stage.py")]
    assert len(readers) == 1
    assert Path(readers[0][1]).resolve() == (ROOT / "scripts" / "release_stage.py").resolve()


# --------------------------------------------------------------------------
# what is not held
# --------------------------------------------------------------------------
def test_nothing_that_is_not_held_is_sent(world_of, capsys):
    world = world_of([
        _pr(10, [_held(10, 10), _lifted(10, 20)]),                 # lifted
        _pr(11, [_held(11, head="ab" * 20)]),                      # older head
        _pr(12, [_held(12)], draft=True),                          # draft
        _pr(13, [_held(13, login="someone")]),                     # not the qa-bot
        _pr(14, [_held(14)], branch="feature/x"),                  # not the gate's
        _pr(15, []),                                               # never held
    ])
    rc, lines = _sweep(capsys)
    assert rc == 0
    assert world.dispatched == []
    assert lines[-1] == "red-main-wake: prelaunch, main=green, 0 held, 0 sent"


def test_a_hold_after_a_lift_is_standing_again(world_of, capsys):
    world = world_of([_pr(16, [_held(16, 10), _lifted(16, 20), _held(16, 30)])])
    _sweep(capsys)
    assert world.dispatched == [16]


# --------------------------------------------------------------------------
# a thread past the listing's first page
# --------------------------------------------------------------------------
def _long_thread(number: int) -> list[dict]:
    chatter = [_comment(f"note {i}", i, login="someone") for i in range(120)]
    return chatter + [_held(number, 200)]


def test_a_held_note_past_comment_100_is_read_whole_and_sent(world_of, capsys):
    thread = _long_thread(20)
    world = world_of([_pr(20, thread[:100]), _pr(3, [_held(3)])], threads={20: thread})
    _, lines = _sweep(capsys)
    assert sorted(world.dispatched) == [3, 20]
    assert ["gh", "pr", "view", "20", "--repo", REPO, "--json", "comments"] in world.commands
    assert not [c for c in world.commands if any("/issues/" in a and "/comments" in a
                                                 for a in c)]
    assert lines[-1] == "red-main-wake: prelaunch, main=green, 2 held, 2 sent"


def test_the_whole_thread_read_is_reconciles_own(world_of, capsys, monkeypatch):
    calls = []
    real = reconcile._read_whole_threads

    def spy(prs, *args, **kwargs):
        calls.append([p["number"] for p in prs])
        return real(prs, *args, **kwargs)
    monkeypatch.setattr(reconcile, "_read_whole_threads", spy)
    thread = _long_thread(20)
    world = world_of([_pr(20, thread[:100])], threads={20: thread})
    _sweep(capsys)
    assert calls == [[20]]
    assert world.dispatched == [20]


def test_an_unreadable_long_thread_is_skipped_and_the_rest_are_sent(world_of, capsys):
    thread = _long_thread(20)
    world = world_of([_pr(20, thread[:100])] + _stranded(), threads={20: thread},
                     view_fails=(20,))
    rc, lines = _sweep(capsys)
    assert sorted(world.dispatched) == [1, 2, 3]
    assert "red-main-wake: #20 skipped — its thread could not be read whole" in lines
    assert rc == 1


# --------------------------------------------------------------------------
# two passes
# --------------------------------------------------------------------------
def test_a_lifted_note_between_two_passes_sends_once(world_of, capsys):
    world = world_of([_pr(3, [_held(3)])])
    _sweep(capsys)
    world.prs[0]["comments"].append(_lifted(3, 40))
    _sweep(capsys)
    assert world.dispatched == [3]


def test_no_lifted_note_between_two_passes_sends_each_pass(world_of, capsys):
    world = world_of([_pr(3, [_held(3)])])
    _sweep(capsys)
    _sweep(capsys)
    assert world.dispatched == [3, 3]


# --------------------------------------------------------------------------
# failures
# --------------------------------------------------------------------------
def test_an_unreadable_listing_sends_nothing_and_says_so(world_of, capsys):
    world = world_of(_stranded(), listing_fails=True)
    rc, lines = _sweep(capsys)
    assert rc == 1
    assert world.dispatched == []
    assert len(lines) == 1 and "could not be read" in lines[0], lines


def test_a_failed_dispatch_is_printed_and_the_next_is_still_sent(world_of, capsys):
    world = world_of(_stranded(), dispatch_fails=(1,))
    rc, lines = _sweep(capsys)
    assert rc == 1
    assert world.dispatched == [2, 3]
    failed = [line for line in lines if line.startswith("red-main-wake: #1 ")]
    assert len(failed) == 1 and "failed" in failed[0], lines
    assert lines[-1] == "red-main-wake: prelaunch, main=green, 3 held, 2 sent"


# --------------------------------------------------------------------------
# what it never does
# --------------------------------------------------------------------------
def test_it_posts_nothing_merges_nothing_and_dispatches_only_the_gate(world_of, capsys):
    thread = _long_thread(20)
    world = world_of([_pr(20, thread[:100])] + _stranded(), threads={20: thread})
    _sweep(capsys)
    assert world.unexpected == []
    for c in world.commands:
        if c[0] != "gh":
            assert c[1].endswith("release_stage.py"), c
            continue
        assert c[1:3] != ["pr", "comment"] and c[1:3] != ["pr", "merge"], c
        assert c[1:3] != ["pr", "review"] and c[1:3] != ["issue", "comment"], c
        if c[1:3] == ["workflow", "run"]:
            assert c[3] == "merge-gate.yml", c
        if c[1] == "api":
            assert not any(a in ("-X", "--method", "-f", "-F", "--field", "--input")
                           for a in c), c
        assert c[1:3] != ["run", "rerun"], c


def test_the_cli_runs_the_sweep(world_of, capsys):
    world = world_of([_pr(3, [_held(3)])])
    assert wake.main(["sweep", "--repo", REPO]) == 0
    assert world.dispatched == [3]


# --------------------------------------------------------------------------
# wiring
# --------------------------------------------------------------------------
def _steps() -> list[dict]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["sweep"]["steps"]


def _index(needle: str) -> int:
    found = [i for i, s in enumerate(_steps()) if needle in str(s.get("run") or "")]
    assert len(found) == 1, f"reconcile.yml must run {needle} once"
    return found[0]


def test_the_wake_step_runs_after_the_merged_review_resend_step():
    assert _index("red_main_wake.py sweep") == _index("merged_review_resend.py sweep") + 1


def test_the_wake_step_never_fails_the_sweep_and_holds_the_dispatch_token():
    step = _steps()[_index("red_main_wake.py sweep")]
    assert step.get("continue-on-error") is True
    assert step["env"]["GH_DISPATCH_TOKEN"] == "${{ github.token }}"
    assert step["env"]["REPO"] == "${{ github.repository }}"
    sweep = next(s for s in _steps() if s.get("name") == "Sweep")
    assert step["env"]["GH_TOKEN"] == sweep["env"]["GH_TOKEN"]
    assert '.bureau-pipeline/scripts/red_main_wake.py sweep --repo "$REPO"' in step["run"]
