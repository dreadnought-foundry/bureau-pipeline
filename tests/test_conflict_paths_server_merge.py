"""RED-first: the sweep's and hygiene's branch refreshes make no server-side
merge of a declared drawing both sides changed (DRE-10898).

Two more pipeline paths merge a pull request's base into it on GitHub's
servers: the sweep's stale-merge-ref refresh (`reconcile._refresh_one_merge_ref`,
a `PUT …/update-branch`) and hygiene's branch refresh
(`hygiene_prs_held.branch_refresh`, the `gh_update_branch` write). A
server-side merge settles a drawing both sides changed line by line — the loss
`conflict_paths.py` exists to prevent — so each now asks
`server_merge_check.decide` first (DRE-10895):

  1. the sweep: `declined` makes no PUT and no receipt and starts the conflict
     round through `_dispatch_conflict_fix`; `unknown` makes neither; and a
     decline does not spend one of the pass's three refreshes;
  2. hygiene: `declined` and `unknown` return no action, every read through
     `ctx.gh`, and a 404 read the way `hygiene._gh_subprocess` reports it;
  3. the sweep's conflict pass: a `BEHIND`, red agent pull request is asked
     the reader, and a decline is sent to the conflict round — the case
     hygiene declines and does not dispatch;
  4. the merge slot's holder (DRE-10713) is skipped before any reader read.

The fixture is one pull request whose base declares `design/app.pen` a design
source, and whose two compares both list it with different blob shas.

Run: cd bureau-pipeline && python3 -m pytest tests/test_conflict_paths_server_merge.py -v
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("REPO_SLUG", "agent-bureau")
os.environ.setdefault("GH_TOKEN", "ghs_app")

import hygiene  # noqa: E402
import hygiene_prs_held as lane  # noqa: E402
import reconcile  # noqa: E402
import test_hygiene_prs_held_merge_slot as hslot  # noqa: E402
import test_reconcile_merge_slot as rslot  # noqa: E402
import test_reconcile_stale_merge_ref as stale  # noqa: E402

REPO = "dreadnought-foundry/agent-bureau"
AB = hslot.AB
DRAWING = "design/app.pen"
DECL_PATH = ".github/bureau/conflict-paths.json"
DECLARATION = {"design_sources": [DRAWING], "generated": []}
OURS, THEIRS = "1" * 40, "2" * 40
NOT_FOUND = "gh: Not Found (HTTP 404)"
SERVER_ERROR = "gh: Server Error (HTTP 500)"


def _contents(doc=None):
    """What `gh api repos/<repo>/contents/<path>?ref=<base>` answers."""
    raw = json.dumps(doc if doc is not None else DECLARATION).encode()
    return {"type": "file", "encoding": "base64",
            "content": base64.b64encode(raw).decode()}


def _entry(path, sha, status="modified"):
    return {"filename": path, "status": status, "sha": sha}


#: (what the head changed, what the base changed) since the merge base.
BOTH_SIDES = ([_entry(DRAWING, OURS)], [_entry(DRAWING, THEIRS)])
ONE_SIDE = ([_entry(DRAWING, OURS)], [_entry("README.md", THEIRS)])


def _ok(payload):
    return SimpleNamespace(returncode=0, stderr="",
                           stdout=payload if isinstance(payload, str) else json.dumps(payload))


def _failed(stderr):
    return SimpleNamespace(returncode=1, stdout="", stderr=stderr)


@pytest.fixture(autouse=True)
def _clean_sweep(monkeypatch):
    monkeypatch.setattr(reconcile, "REPO", REPO)
    monkeypatch.setattr(reconcile, "REPO_SLUG", "agent-bureau")
    for name in ("GH_DISPATCH_TOKEN", "GH_READ_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._degraded.clear()
    yield
    reconcile._write_failures.clear()
    reconcile._read_failures.clear()
    reconcile._degraded.clear()


# --------------------------------------------------------------------------
# the reader's three reads, as the sweep's stubbed `gh` answers them
# --------------------------------------------------------------------------
class Drawings:
    """Answers the reader's reads — the declaration, and both compares — per
    pull request head, and records every one. `declaration` is a contents
    payload, or an HTTP status the read fails with. The sweep's own compare,
    `compare/main...<head>`, is the reader's head-side read too: it is
    answered by `inner` (the refresh's fake) with the head's files added."""

    def __init__(self, *, declaration=None, files=None, default=BOTH_SIDES):
        self.declaration = declaration if declaration is not None else _contents()
        self.files = dict(files or {})
        self.default = default
        self.reads: list[str] = []

    def _sides(self, head):
        return self.files.get(head, self.default)

    def __call__(self, argv, inner=None, **kwargs):
        if len(argv) != 3 or argv[1] != "api":
            return None
        endpoint = argv[2]
        if f"/contents/{DECL_PATH}" in endpoint:
            self.reads.append(endpoint)
            if self.declaration == 404:
                return _failed(NOT_FOUND)
            if self.declaration == 500:
                return _failed(SERVER_ERROR)
            return _ok(self.declaration)
        if "/compare/" not in endpoint:
            return None
        self.reads.append(endpoint)
        left, right = endpoint.split("/compare/", 1)[1].split("...", 1)
        if right == "main":  # what the base changed since the merge base
            return _ok({"files": self._sides(left)[1]})
        payload = {}
        if inner is not None:
            done = inner(argv, **kwargs)
            if done.returncode != 0:
                return done
            payload = json.loads(done.stdout)
        payload["files"] = self._sides(right)[0]
        return _ok(payload)

    def declaration_reads(self):
        return [r for r in self.reads if f"/contents/{DECL_PATH}" in r]

    def compares_naming(self, head):
        return [r for r in self.reads if "/compare/" in r and head in r]


def _server_merge_lines(out):
    return [ln for ln in out.splitlines() if ln.startswith("server-merge:")]


# --------------------------------------------------------------------------
# 1. the sweep's stale-merge-ref refresh
# --------------------------------------------------------------------------
def _refresh_pass(prs, drawings, *, lane_answer="idle", holder=None, sweep_cap=None):
    """`refresh_stale_merge_refs()` over DRE-10707's own fake, with the
    reader's reads answered by `drawings`, the fix dispatch and the fix
    lane's read recorded, and the merge slot's holder answered when given."""
    state = stale._state(prs)
    inner = stale._run_factory(state)
    state["dispatched"], state["lane_reads"] = [], []

    def fake_run(argv, **kwargs):
        argv = [str(a) for a in argv]
        if any(a.endswith("merge_slot.py") for a in argv):
            return _ok(holder or rslot.FREE)
        answered = drawings(argv, inner, **kwargs)
        return answered if answered is not None else inner(argv, **kwargs)

    def dispatch(*args):
        state["dispatched"].append(
            int(next(a for a in args if str(a).startswith("pr_number=")).split("=")[1]))

    def lane_state():
        state["lane_reads"].append(1)
        return None if lane_answer is None else reconcile.FixLane({}, 0)

    with patch.object(stale, "_run_factory", lambda _state: fake_run), \
            patch.object(reconcile, "gh_dispatch", side_effect=dispatch), \
            patch.object(reconcile, "fix_lane_state", side_effect=lane_state), \
            patch.object(reconcile, "fix_agent_absent", return_value=False):
        stale._sweep(state, sweep_cap=sweep_cap)
    return state


def _puts(state):
    return [" ".join(p["argv"]) for p in state["puts"]]


def test_a_declined_refresh_makes_no_put_and_starts_the_conflict_round(capsys):
    """ACCEPTANCE: no `PUT …/update-branch`, one line naming the drawing, no
    note or card comment, nothing on `_write_failures`, and the fix workflow
    dispatched once for the pull request."""
    drawings = Drawings()
    state = _refresh_pass([stale._pr()], drawings)
    out = capsys.readouterr().out
    assert _puts(state) == [], "a server-side merge of a drawing both sides changed"
    lines = _server_merge_lines(out)
    assert len(lines) == 1, lines
    assert DRAWING in lines[0] and "PR #2240" in lines[0], lines[0]
    assert state["pr_comments"] == [] and state["card_comments"] == []
    assert reconcile._write_failures == []
    assert state["dispatched"] == [2240]
    assert len(drawings.declaration_reads()) == 1
    assert drawings.declaration_reads()[0].endswith("?ref=main")


def test_a_declined_refresh_with_no_fix_lane_reading_dispatches_nothing(capsys):
    state = _refresh_pass([stale._pr()], Drawings(), lane_answer=None)
    out = capsys.readouterr().out
    assert _puts(state) == [] and state["dispatched"] == []
    assert state["lane_reads"] == [1]
    assert any("no conflict round was dispatched" in ln for ln in out.splitlines()), out


@pytest.mark.parametrize("drawings", [
    pytest.param(lambda: Drawings(default=ONE_SIDE), id="one-side-only"),
    pytest.param(lambda: Drawings(declaration=404), id="no-declaration"),
])
def test_a_clear_refresh_is_made_exactly_as_today(drawings, capsys):
    """ACCEPTANCE: the drawing on one compare only, or no declaration on the
    base — `update-branch` and both receipts exactly as today."""
    baseline = stale._sweep(stale._state([stale._pr()]))
    capsys.readouterr()
    state = _refresh_pass([stale._pr()], drawings())
    assert _puts(state) == _puts(baseline) and len(state["puts"]) == 1
    assert [c["body"] for c in state["pr_comments"]] == \
        [c["body"] for c in baseline["pr_comments"]]
    assert state["card_comments"] == baseline["card_comments"]
    assert state["dispatched"] == [] and state["lane_reads"] == []
    assert reconcile._write_failures == []


def test_a_404_reads_nothing_more_than_the_declaration():
    drawings = Drawings(declaration=404)
    _refresh_pass([stale._pr()], drawings)
    assert drawings.compares_naming(f"{stale.HEAD}...main") == []


def test_an_unreadable_declaration_refreshes_nothing_and_dispatches_nothing(capsys):
    """ACCEPTANCE: a declaration read that fails with a 500 — no update, no
    dispatch, one `server-merge:` line naming the reason."""
    state = _refresh_pass([stale._pr()], Drawings(declaration=500))
    out = capsys.readouterr().out
    assert _puts(state) == [] and state["dispatched"] == []
    assert state["pr_comments"] == [] and state["card_comments"] == []
    lines = _server_merge_lines(out)
    assert len(lines) == 1 and "HTTP 500" in lines[0], lines


def test_a_decline_does_not_spend_the_pass_cap(capsys):
    """ACCEPTANCE: three approved pull requests carry the declined drawing
    state and a fourth, unapproved, answers clear. One PUT, for the fourth;
    the fix workflow once for each of the three; no deferred line."""
    heads = {2240: "1" * 40, 2241: "2" * 40, 2242: "3" * 40, 2243: "4" * 40}
    prs = [stale._pr(number=n, sha=h, comments=[stale._approve(h)] if n != 2243 else [])
           for n, h in heads.items()]
    drawings = Drawings(files={heads[2243]: ONE_SIDE})
    state = _refresh_pass(prs, drawings)
    out = capsys.readouterr().out
    puts = _puts(state)
    assert len(puts) == 1 and "pulls/2243/update-branch" in puts[0], puts
    assert state["dispatched"] == [2240, 2241, 2242]
    assert "deferred past the per-sweep cap" not in out
    assert state["lane_reads"] == [1], "the fix lane is read at most once a pass"


def test_an_unknown_still_counts_against_the_pass_cap(capsys):
    """An `unknown` does not stand — it is read again next pass — so it is
    counted, and the cap still binds."""
    prs = [stale._pr(number=n, sha=str(n % 10) * 40) for n in (2241, 2242, 2243, 2244)]
    state = _refresh_pass(prs, Drawings(declaration=500))
    out = capsys.readouterr().out
    assert _puts(state) == [] and state["dispatched"] == []
    assert "1 eligible PR(s) deferred past the per-sweep cap" in out


def test_the_sweep_skips_the_holder_before_any_reader_read(tmp_path, monkeypatch, capsys):
    """ACCEPTANCE: the slot's holder gets no reader read and DRE-10713's skip
    line; the other pull request is still asked the reader."""
    monkeypatch.chdir(tmp_path)
    rslot._declare(tmp_path, rslot.SWITCH_ON)
    holder_head, other_head = "5" * 40, "6" * 40
    prs = [stale._pr(number=2240, sha=holder_head), stale._pr(number=2241, sha=other_head)]
    drawings = Drawings()
    state = _refresh_pass(prs, drawings, holder=rslot._held(2240, holder_head))
    out = capsys.readouterr().out
    assert "stale-merge-ref: PR #2240 holds the merge slot — not refreshed" in out
    assert drawings.compares_naming(holder_head) == []
    assert len(drawings.declaration_reads()) == 1, "only the other pull request asks"
    assert drawings.compares_naming(other_head), "the other pull request is asked"
    assert state["dispatched"] == [2241]


# --------------------------------------------------------------------------
# 2. the sweep's conflict pass
# --------------------------------------------------------------------------
def _cpr(number, status="BEHIND", red=True, conclusion=None):
    return {
        "number": number,
        "headRefName": f"agent/DRE-{number}-drawing",
        "headRefOid": f"{number:040x}",
        "baseRefName": "main",
        "isCrossRepository": False,
        "mergeStateStatus": status,
        "isDraft": False,
        "comments": [],
        "statusCheckRollup": [{
            "__typename": "CheckRun", "name": "unit tests", "status": "COMPLETED",
            "conclusion": conclusion or ("FAILURE" if red else "SUCCESS"),
        }],
    }


def _conflict_pass(prs, drawings):
    listings, dispatched = [], []

    def gh(*args):
        if args[:2] == ("pr", "list"):
            listings.append(args)
            return json.dumps(prs)
        raise AssertionError(f"unexpected silent read: {args}")

    def fake_run(argv, **kwargs):
        argv = [str(a) for a in argv]
        answered = drawings(argv)
        if answered is None:
            raise AssertionError(f"unexpected gh call: {argv}")
        return answered

    def dispatch(*args):
        dispatched.append(
            int(next(a for a in args if str(a).startswith("pr_number=")).split("=")[1]))

    with patch.object(reconcile, "gh", side_effect=gh), \
            patch.object(reconcile.subprocess, "run", side_effect=fake_run), \
            patch.object(reconcile, "gh_dispatch", side_effect=dispatch), \
            patch.object(reconcile, "fix_lane_state",
                         side_effect=lambda: reconcile.FixLane({}, 0)), \
            patch.object(reconcile, "card_parked_for_human", return_value=False), \
            patch.object(reconcile, "fix_agent_absent", return_value=False), \
            patch("time.sleep"):
        reconcile.unstick_conflicts()
    return dispatched, listings


def test_a_behind_red_declined_pull_request_is_sent_to_the_conflict_round(capsys):
    """ACCEPTANCE: the fix workflow once with its `pr_number`, one line naming
    the drawing and a dispatch line naming BEHIND."""
    drawings = Drawings()
    dispatched, listings = _conflict_pass([_cpr(2801)], drawings)
    out = capsys.readouterr().out
    assert dispatched == [2801]
    lines = _server_merge_lines(out)
    assert len(lines) == 1 and DRAWING in lines[0] and "PR #2801" in lines[0], lines
    assert any("PR #2801" in ln and "BEHIND" in ln and "dispatching fix agent" in ln
               for ln in out.splitlines()), out
    fields = listings[0][listings[0].index("--json") + 1].split(",")
    assert "baseRefName" in fields and "statusCheckRollup" in fields


@pytest.mark.parametrize("state", ["TIMED_OUT", "CANCELLED", "ACTION_REQUIRED",
                                   "STARTUP_FAILURE", "ERROR"])
def test_every_red_conclusion_is_asked(state):
    dispatched, _ = _conflict_pass([_cpr(2801, conclusion=state)], Drawings())
    assert dispatched == [2801]


def test_a_red_status_context_is_read_by_its_state():
    pr = _cpr(2801)
    pr["statusCheckRollup"] = [{"__typename": "StatusContext", "context": "ci/legacy",
                                "state": "failure"}]
    dispatched, _ = _conflict_pass([pr], Drawings())
    assert dispatched == [2801]


def test_a_behind_green_pull_request_is_not_asked():
    """ACCEPTANCE: all green — nothing dispatched, no declaration read."""
    drawings = Drawings()
    dispatched, _ = _conflict_pass([_cpr(2801, red=False)], drawings)
    assert dispatched == [] and drawings.reads == []


@pytest.mark.parametrize("drawings", [
    pytest.param(lambda: Drawings(default=ONE_SIDE), id="one-side-only"),
    pytest.param(lambda: Drawings(declaration=404), id="no-declaration"),
    pytest.param(lambda: Drawings(declaration=500), id="unreadable-declaration"),
])
def test_a_behind_red_pull_request_the_reader_does_not_decline_is_not_dispatched(drawings):
    """ACCEPTANCE: one compare only, a 404 or a 500 — nothing dispatched."""
    d = drawings()
    dispatched, _ = _conflict_pass([_cpr(2801)], d)
    assert dispatched == []
    assert len(d.declaration_reads()) == 1


def test_a_dirty_pull_request_is_dispatched_as_today_with_no_reader_read(capsys):
    drawings = Drawings()
    dispatched, _ = _conflict_pass([_cpr(2802, status="DIRTY")], drawings)
    out = capsys.readouterr().out
    assert dispatched == [2802] and drawings.reads == []
    assert "conflict: PR #2802 (agent/DRE-2802-drawing) DIRTY — dispatching fix agent" in out


def test_the_conflict_pass_reads_red_by_hygienes_own_set():
    """One writer for the red conclusions (DRE-10898 review): hygiene's `RED`
    is the sweep's `ROLLUP_RED`, so the two cannot drift apart."""
    assert lane.RED is reconcile.ROLLUP_RED


# --------------------------------------------------------------------------
# 2b. both phases of one pass over the same declined pull request
# --------------------------------------------------------------------------
def test_one_pass_dispatches_a_declined_pull_request_once_across_both_phases(capsys):
    """`main()` runs `unstick_conflicts` and then `refresh_stale_merge_refs`
    in one pass. Both ask the reader and both dispatch on `declined`, each off
    its own fix-lane read — and the conflict pass's dispatch is still queued,
    so GitHub lists it with no job name and the refresh's lane cannot
    attribute it. The pass's own ledger suppresses the second dispatch, and
    the reader's answer is read once for the (base, head) both phases ask
    about."""
    drawings = Drawings()
    pr = _cpr(2240)
    pr["headRefOid"] = stale.HEAD
    conflict_dispatched, _ = _conflict_pass([pr], drawings)
    state = _refresh_pass([stale._pr()], drawings)
    out = capsys.readouterr().out
    assert conflict_dispatched == [2240]
    assert state["dispatched"] == [], "a second fix agent queued on one branch"
    assert _puts(state) == []
    assert len(drawings.declaration_reads()) == 1, drawings.reads
    assert len(drawings.compares_naming(f"{stale.HEAD}...main")) == 1, drawings.reads
    assert any("PR #2240" in ln and "already dispatched" in ln
               for ln in out.splitlines()), out


def test_a_new_pass_dispatches_the_declined_pull_request_again(capsys):
    """The ledger and the reader's answers are the pass's, never the
    process's: the next pass reads again and may dispatch again."""
    drawings = Drawings()
    first, _ = _conflict_pass([_cpr(2801)], drawings)
    reconcile.reset_sweep_cards()  # what `main()` does at the top of a pass
    second, _ = _conflict_pass([_cpr(2801)], drawings)
    assert first == [2801] and second == [2801]
    assert len(drawings.declaration_reads()) == 2


# --------------------------------------------------------------------------
# 3. hygiene's branch refresh
# --------------------------------------------------------------------------
DECL_KEY = f"gh api repos/{AB}/contents/{DECL_PATH}?ref=main"
FREE_RECORD = "merge-slot free after=2799 released=2026-12-19T18:40:00Z"


def _head_compare(number):
    return f"gh api repos/{AB}/compare/main...{hslot._head(number)}"


def _base_compare(number):
    return f"gh api repos/{AB}/compare/{hslot._head(number)}...main"


def _hygiene_doc(*, declaration="declared", sides=BOTH_SIDES, record=FREE_RECORD):
    """#2801 and #2802 in agent-bureau, both refreshable by today's rule: a
    red required check whose workflow file changed on the base."""
    doc = hslot._doc(record=record)
    for number in (2801, 2802):
        head_files, base_files = sides
        doc["gh"][_base_compare(number)] = json.dumps({"files": [
            {"filename": ".github/workflows/tests.yml", "status": "modified", "sha": "9" * 40},
            *base_files]})
        doc["gh"][_head_compare(number)] = json.dumps({"files": head_files})
    if declaration == "declared":
        doc["gh"][DECL_KEY] = json.dumps(_contents())
    elif declaration == 404:
        doc["gh"][DECL_KEY] = RuntimeError(f"{DECL_KEY} exited 1: {NOT_FOUND}")
    elif declaration == 500:
        doc["gh"][DECL_KEY] = RuntimeError(f"{DECL_KEY} exited 1: {SERVER_ERROR}")
    return doc


@pytest.fixture
def no_subprocess(monkeypatch):
    """Hygiene reads through `ctx.gh` only: any process it starts fails."""
    def boom(*args, **kwargs):
        raise AssertionError(f"the lane started a process: {args!r}")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)


def _branch_refresh(doc, number=2801):
    gh = hslot.Gh(doc)
    ctx = hygiene.make_context(hslot.HOME, gh=gh, linear=lambda q, v=None: {},
                               dry_run=False, now=hslot.NOW, summary_card="DRE-900")
    pull = next(p for p in doc["prs"][AB] if p["number"] == number)
    return lane.branch_refresh(AB, pull, ctx, {}), gh


def test_hygiene_declines_the_refresh_of_a_drawing_both_sides_changed(no_subprocess, capsys):
    """ACCEPTANCE: no action, no `gh_update_branch` write, one line naming
    the drawing, and every read through `ctx.gh`."""
    action, gh = _branch_refresh(_hygiene_doc())
    err = capsys.readouterr().err
    assert action is None
    assert not any("-X PUT" in c or "update-branch" in c for c in gh.calls)
    lines = _server_merge_lines(err)
    assert len(lines) == 1 and DRAWING in lines[0] and "PR #2801" in lines[0], lines
    assert DECL_KEY in gh.calls and _head_compare(2801) in gh.calls
    # The lane's own workflow-file compare IS the reader's base-side read:
    # it is handed over, never read twice (DRE-10898 review).
    assert gh.calls.count(_base_compare(2801)) == 1, gh.calls


@pytest.mark.parametrize("doc", [
    pytest.param(lambda: _hygiene_doc(sides=ONE_SIDE), id="one-side-only"),
    pytest.param(lambda: _hygiene_doc(declaration=404), id="no-declaration"),
])
def test_hygiene_refreshes_exactly_as_today_when_clear(doc, no_subprocess):
    """ACCEPTANCE: the drawing on one compare only, or no declaration — the
    refresh action exactly as today."""
    today = hslot._doc(record=FREE_RECORD)
    baseline, _ = _branch_refresh(today)
    action, _gh = _branch_refresh(doc())
    assert action is not None and baseline is not None
    assert (action.act, action.cause, action.evidence) == \
        (baseline.act, baseline.cause, baseline.evidence)
    assert [w.argv for w in action.writes] == [w.argv for w in baseline.writes]


def test_hygiene_does_not_refresh_on_an_unreadable_declaration(no_subprocess, capsys):
    """ACCEPTANCE: a 500 on the declaration read — no refresh, one line."""
    action, gh = _branch_refresh(_hygiene_doc(declaration=500))
    err = capsys.readouterr().err
    assert action is None
    lines = _server_merge_lines(err)
    assert len(lines) == 1 and "HTTP 500" in lines[0], lines
    assert _head_compare(2801) not in gh.calls


def test_hygiene_skips_the_holder_before_any_reader_read(no_subprocess, capsys):
    """ACCEPTANCE: the slot's holder, #2801, gets no reader read; #2802 is
    still asked, and declined."""
    doc = _hygiene_doc(record=hslot._held(2801))
    gh = hslot.Gh(doc)
    ctx = hygiene.make_context(hslot.HOME, gh=gh, linear=lambda q, v=None: {},
                               dry_run=False, now=hslot.NOW, summary_card="DRE-900")
    items = lane.plan(hygiene.Board(lanes=doc["lanes"], prs=doc["prs"]), ctx)
    err = capsys.readouterr().err
    assert hslot._refreshes(items) == []
    assert "holds the merge slot" in err
    assert _head_compare(2801) not in gh.calls
    # The lane's own workflow-file compare is read once, before the holder
    # skip, as DRE-10713 left it; the reader would read it a second time.
    assert gh.calls.count(_base_compare(2801)) == 1
    assert gh.calls.count(DECL_KEY) == 1, "only #2802 asks the reader"
    assert _head_compare(2802) in gh.calls
    assert [ln for ln in _server_merge_lines(err) if "PR #2802" in ln]


# --------------------------------------------------------------------------
# 4. hygiene's 404, read the way `_gh_subprocess` reports it
# --------------------------------------------------------------------------
_STUB = """#!{python}
import json, os, sys
key = " ".join(["gh", *sys.argv[1:]])
with open(os.environ["STUB_GH_LOG"], "a", encoding="utf-8") as fh:
    fh.write(key + "\\n")
with open(os.environ["STUB_GH_ANSWERS"], encoding="utf-8") as fh:
    answer = json.load(fh).get(key)
if answer is None:
    sys.stderr.write("stub gh: no answer for " + key + "\\n")
    sys.exit(3)
if "stderr" in answer:
    sys.stderr.write(answer["stderr"] + "\\n")
    sys.exit(1)
sys.stdout.write(answer["stdout"])
"""


def _stub_gh(tmp_path, monkeypatch, declaration_stderr):
    """A `gh` executable first on PATH, answering the lane's reads and
    failing the declaration read with `declaration_stderr`."""
    doc = hslot._doc(record=FREE_RECORD)
    answers = {key: {"stdout": value} for key, value in doc["gh"].items()}
    answers[DECL_KEY] = {"stderr": declaration_stderr}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "gh"
    stub.write_text(_STUB.format(python=sys.executable), encoding="utf-8")
    stub.chmod(0o755)
    (tmp_path / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    log = tmp_path / "calls.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("STUB_GH_LOG", str(log))
    monkeypatch.setenv("STUB_GH_ANSWERS", str(tmp_path / "answers.json"))
    # The core's own seam: `ctx.gh` reaches the real `_gh_subprocess`.
    monkeypatch.setattr(hygiene, "GH_RUNNER", hygiene._gh_subprocess)
    ctx = hygiene.make_context(hslot.HOME, linear=lambda q, v=None: {},
                               dry_run=False, now=hslot.NOW, summary_card="DRE-900")
    pull = next(p for p in doc["prs"][AB] if p["number"] == 2801)
    return lane.branch_refresh(AB, pull, ctx, {}), log


def test_hygiene_reads_a_real_404_as_no_declaration(tmp_path, monkeypatch):
    """ACCEPTANCE: gh exits 1 with `HTTP 404` on stderr for the declaration
    read — the refresh action exactly as today, and no reader compare read."""
    action, log = _stub_gh(tmp_path, monkeypatch, NOT_FOUND)
    calls = log.read_text(encoding="utf-8").splitlines()
    assert action is not None and action.act == "hygiene-branch-refresh"
    assert [w.kind for w in action.writes] == ["gh_update_branch", "gh_pr_comment"]
    assert DECL_KEY in calls
    compares = [c for c in calls if "/compare/" in c]
    assert compares == [_base_compare(2801)], \
        "only the lane's own workflow-file compare, made before the reader"
    assert calls.index(compares[0]) < calls.index(DECL_KEY)


def test_hygiene_reads_a_real_500_as_unknown(tmp_path, monkeypatch, capsys):
    action, _log = _stub_gh(tmp_path, monkeypatch, SERVER_ERROR)
    err = capsys.readouterr().err
    assert action is None
    lines = _server_merge_lines(err)
    assert len(lines) == 1 and "HTTP 500" in lines[0], lines


# --------------------------------------------------------------------------
# 5. the document
# --------------------------------------------------------------------------
DOC = ROOT / "docs" / "conflict-paths-declaration.md"


def test_the_document_no_longer_says_these_paths_do_not_read_it():
    text = DOC.read_text(encoding="utf-8")
    assert "governs the fix agent's conflict round only" not in text
    assert "still merge the base in on" not in text
    for words in ("stale-merge-ref refresh", "hygiene's branch refresh",
                  "the sweep's conflict pass", "300", "conflict round",
                  "scripts/server_merge_check.py", "`server-merge:`",
                  "merge slot"):
        assert words in text, words
