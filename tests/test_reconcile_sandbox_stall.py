"""A stalled Queued card in a declared sandbox keeps the sweep green (DRE-9922).

In `agent-bureau-demo`, four demo cards sat in Queued under demo epics whose
approval the sweep could not read as complete. Each was refused on every pass,
then clocked `promotion-stalled … a person must act`, and the sweep exited 1
on them: six days red, 89 failed scheduled runs in one day, and five console
alarms open that nobody was meant to act on.

The rule these pin: the sweep reads its own repository's declaration in
agent-bureau (`config/onboarding/<name>.json`) through the one reader,
`proof_stage.declared`, with `GH_SIBLING_READ_TOKEN`, at most once per pass
and only on a pass with a `promotion-stalled` or idle-board entry to file. A
repository is a sandbox for the pass if and only if that read returns a
non-empty `of`. On a sandbox the two entries are printed with `sandbox: ` in
front and left off `_stale_defects`; everything else — and a sandbox whose
declaration could not be read — is counted exactly as before.

Every test sweeps through `reconcile.main()` over a fake board, with the
declaration read stubbed by a runner that returns a fixture declaration. No
test reaches GitHub, Linear or the console.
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
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import bureau_read  # noqa: E402
import plan_critic  # noqa: E402
import pipeline_notice  # noqa: E402
import proof_stage  # noqa: E402
import promotion_stall  # noqa: E402
import reconcile  # noqa: E402
import routing_verdict  # noqa: E402

OWNER = "dreadnought-foundry"
#: A repo-map key that names a sandbox: agent-bureau's, or one ending
#: `-sandbox` or `-sandbox-<n>`.
_SANDBOX_KEY = re.compile(r"^(agent-bureau-demo|.+-sandbox(-\d+)?)$")


def _standalone_sandbox():
    """The first standalone sandbox the real map routes, read, never named.

    The sweep runs only for a slug `config/repo-map.json` holds (off a mapped
    repo, `reconcile.off_rail()` skips the fleet-wide writers), so the case
    must be a live route. A standalone sandbox is a throwaway that retires and
    leaves the map; a literal here went red with it (DRE-10846). With none
    mapped, the standalone case is skipped, not failed."""
    keys = json.loads((ROOT / "config" / "repo-map.json").read_text(encoding="utf-8"))
    standalone = sorted(k for k in keys
                        if _SANDBOX_KEY.match(k) and k != "agent-bureau-demo")
    if standalone:
        return standalone[0]
    return pytest.param("no-standalone-sandbox", marks=pytest.mark.skip(
        reason="config/repo-map.json routes no standalone sandbox today"))


#: Both kinds of declared sandbox: agent-bureau's own and a standalone one.
#: Each is declared by its fixture declaration below, never by its name.
SANDBOXES = ("agent-bureau-demo", _standalone_sandbox())
EPIC = "DRE-9354"
CARD = "DRE-9382"
APPROVED = "2026-12-01T15:27:00Z"   # after plan_critic.GATED_FROM
FLEET_VERDICT = routing_verdict.verdict_comment(
    "FLEET", "the acceptance criteria are unit-testable")
SIBLING_TOKEN = "sibling-read-token"

#: Every backstop the full sweep runs that is not the gate under test, as
#: tests/test_standing_defect_alert.py keeps it: one list, never a copy.
from test_standing_defect_alert import _STOOD_DOWN  # noqa: E402

_LEDGERS = ("_write_failures", "_read_failures", "_stale_defects", "_card_skips",
            "_degraded", "_ledger_unread")


def _ago(minutes: float) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def declaration(slug: str, *, sandbox: bool = True) -> dict:
    """A fixture onboarding declaration whose `slug` is its own name."""
    doc = {"slug": slug, "state": "active"}
    if sandbox:
        doc["sandbox"] = {"of": "agent-bureau", "workspace": "Demo"}
    return doc


class Declarations:
    """The stub runner `proof_stage.declared` is handed: every argv it is
    asked to run, and the fixture declaration (or a failure) it answers."""

    def __init__(self, doc: dict | None = None, *, code: int = 0):
        self.doc = doc
        self.code = code
        self.calls: list[tuple[list, dict]] = []

    def __call__(self, argv, env):
        self.calls.append((list(argv), dict(env)))
        if self.code != 0:
            return self.code, "", "gh: Not Found (HTTP 404)"
        return 0, json.dumps(self.doc), ""


def _card(identifier: str, slug: str, *, refused_minutes: float) -> dict:
    """A Queued child of the epic, FLEET, unblocked, refused
    `plan-critic-post-unread` since `refused_minutes` ago."""
    refusal = plan_critic.promotion_refusal(identifier, EPIC, APPROVED, [])
    return {
        "identifier": identifier,
        "title": f"a demo card {identifier}",
        "description": f"**Repo:** {slug}\nwork",
        "createdAt": _ago(60 * 24 * 7),
        "state": {"name": "Queued"},
        "parent": {"identifier": EPIC, "state": {"name": "In Progress"}},
        "labels": {"nodes": [{"name": f"repo:{slug}"}]},
        "comments": {"nodes": [
            {"body": FLEET_VERDICT, "createdAt": _ago(60 * 24 * 6)},
            {"body": refusal, "createdAt": _ago(refused_minutes)},
        ]},
        "inverseRelations": {"nodes": []},
    }


class Sweep:
    """One full sweep of `slug`'s board, through `reconcile.main()`."""

    def __init__(self, monkeypatch, slug: str):
        self.mp = monkeypatch
        self.slug = slug
        self.sent: list[dict] = []
        self.open: list[str] = []
        self.first_at = _ago(180)
        self.cards = [_card(CARD, slug, refused_minutes=180)]
        monkeypatch.setattr(reconcile, "REPO", f"{OWNER}/{slug}")
        monkeypatch.setattr(reconcile, "REPO_SLUG", slug)
        monkeypatch.setenv("GH_SIBLING_READ_TOKEN", SIBLING_TOKEN)
        for name in _STOOD_DOWN:
            monkeypatch.setattr(reconcile, name, mock.MagicMock())
        monkeypatch.setattr(reconcile, "flag_stranded", mock.MagicMock(return_value=set()))
        monkeypatch.setattr(reconcile, "report_epic_growth", mock.MagicMock(return_value=[]))
        monkeypatch.setattr(reconcile, "active_cards", mock.MagicMock(return_value=[]))
        monkeypatch.setattr(reconcile, "backlog_children",
                            mock.MagicMock(side_effect=lambda *a, **k: list(self.cards)))
        monkeypatch.setattr(reconcile, "_fetch_epic_relations", mock.MagicMock(
            return_value={"identifier": EPIC, "description": "a demo epic",
                          "inverseRelations": {"nodes": []}}))
        monkeypatch.setattr(reconcile, "merged_card_scope", mock.MagicMock(return_value=None))
        monkeypatch.setattr(reconcile, "epic_records", mock.MagicMock(return_value={}))
        monkeypatch.setattr(reconcile, "_door_epic_threads", mock.MagicMock(return_value=None))
        monkeypatch.setattr(reconcile.mid_epic, "last_green_light",
                            mock.MagicMock(return_value=APPROVED))
        lops = reconcile.linear_ops
        # The epic's thread holds its plan cycle and no second-critic PASS.
        monkeypatch.setattr(lops, "comment_records", mock.MagicMock(return_value=[
            {"body": plan_critic.cycle_marker(EPIC), "authored_by_pipeline": True}]))
        monkeypatch.setattr(lops, "open_pass", mock.MagicMock())
        self.comment = mock.MagicMock()
        monkeypatch.setattr(lops, "cmd_comment", self.comment)
        monkeypatch.setattr(lops, "cmd_advance", mock.MagicMock())
        monkeypatch.setattr(lops, "cmd_state", mock.MagicMock())
        monkeypatch.setattr(lops, "add_label", mock.MagicMock())
        monkeypatch.setattr(lops, "comment_bodies", mock.MagicMock(return_value=[]))
        monkeypatch.setattr(lops, "count_comments", mock.MagicMock(return_value=0))
        monkeypatch.setattr(lops, "first_comment_at",
                            mock.MagicMock(side_effect=lambda *a, **k: self.first_at))
        offline = mock.MagicMock(side_effect=lops.LinearError("offline in this test"))
        monkeypatch.setattr(lops, "gql", offline)
        monkeypatch.setattr(lops, "gql_paged", offline)
        monkeypatch.setattr(reconcile.subprocess, "run", mock.MagicMock(
            side_effect=lambda argv, **kw: mock.Mock(
                returncode=0, stdout="[]" if argv[:3] == ["gh", "pr", "list"] else "",
                stderr="")))
        monkeypatch.setattr(reconcile.time, "sleep", lambda s: None)

        def _send(payload):
            self.sent.append(payload)
            return "raised" if payload["action"] == "raise" else "resolved"

        monkeypatch.setattr(pipeline_notice, "_send", _send)
        monkeypatch.setattr(bureau_read, "open_alerts", lambda: {
            "schema": "bureau-read/1", "read_at": "2026-12-07T18:49:00Z",
            "alerts": [{"kind": f"pipeline_notice:{k}", "severity": "WARN",
                        "title": k, "raised_at": "2026-12-01T17:00:00Z",
                        "card": k.rsplit(":", 1)[-1]} for k in self.open]})
        self.declarations = Declarations(declaration(slug))
        monkeypatch.setattr(reconcile, "_declaration_runner", self.declarations)

    def run(self, capsys) -> tuple[str | None, str, str]:
        """(the exit text or None for 0, stdout, stderr)."""
        capsys.readouterr()
        try:
            reconcile.main()
            code = None
        except SystemExit as e:
            code = None if e.code in (None, 0) else str(e.code)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def standing_sends(self) -> list[tuple[str, str]]:
        return [(p["action"], p["notice"]) for p in self.sent
                if p["notice"].startswith("standing-defect:")]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    def clear():
        for name in (*_LEDGERS, "_sandbox_reading"):
            getattr(reconcile, name, []).clear()

    clear()
    yield
    clear()


def _lines(text: str, opener: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.startswith(opener)]


# ── a declared sandbox: printed, never counted ──────────────────────────────


@pytest.mark.parametrize("slug", SANDBOXES)
def test_a_sandbox_stall_is_said_and_the_sweep_exits_0_with_no_raise(monkeypatch, capsys,
                                                                      slug):
    sweep = Sweep(monkeypatch, slug)
    code, out, err = sweep.run(capsys)
    assert code is None, (code, out, err)
    stalled = _lines(out, f"sandbox: {promotion_stall.LEDGER_STALL_OPENER}")
    assert len(stalled) == 1 and stalled[0].startswith(
        f"sandbox: promotion-stalled {CARD}:"), out
    idle = _lines(out, f"sandbox: {promotion_stall.LEDGER_IDLE_OPENER}")
    assert len(idle) == 1, out
    assert _lines(out, f"sandbox: {slug} read as the sandbox of agent-bureau") != [], out
    assert reconcile._stale_defects == []
    assert [s for s in sweep.standing_sends() if s[0] == "raise"] == []
    # Neither entry is said as an ERROR any more.
    assert f"ERROR: {promotion_stall.LEDGER_STALL_OPENER}" not in err
    assert f"ERROR: {promotion_stall.LEDGER_IDLE_OPENER}" not in err


@pytest.mark.parametrize("slug", SANDBOXES)
def test_the_cards_refusal_and_its_one_stall_comment_are_written_as_today(
        monkeypatch, capsys, slug):
    sweep = Sweep(monkeypatch, slug)
    sweep.run(capsys)
    bodies = [c.args[1] for c in sweep.comment.call_args_list if c.args[0] == CARD]
    assert sum(b.startswith(promotion_stall.STALL_MARK) for b in bodies) == 1, bodies
    assert sum(plan_critic.POST_UNREAD_TAG in b for b in bodies
               if not b.startswith(promotion_stall.STALL_MARK)) == 1, bodies


def test_the_read_is_made_with_the_sibling_token_on_agent_bureaus_declaration(
        monkeypatch, capsys):
    sweep = Sweep(monkeypatch, "pause-sandbox")
    sweep.run(capsys)
    assert len(sweep.declarations.calls) == 1
    argv, env = sweep.declarations.calls[0]
    assert argv == proof_stage.read_declaration(f"{OWNER}/agent-bureau", "pause-sandbox")
    assert env["GH_TOKEN"] == SIBLING_TOKEN


# ── not a sandbox: counted as today ─────────────────────────────────────────


def test_agent_bureau_with_no_sandbox_block_exits_1_and_raises(monkeypatch, capsys):
    sweep = Sweep(monkeypatch, "agent-bureau")
    sweep.declarations.doc = declaration("agent-bureau", sandbox=False)
    code, out, err = sweep.run(capsys)
    assert code is not None and "unfixed card defect(s)" in code, code
    assert ("raise", f"standing-defect:agent-bureau:{CARD}") in sweep.standing_sends()
    assert f"ERROR: promotion-stalled {CARD}:" in err
    assert _lines(out, f"sandbox: {promotion_stall.LEDGER_STALL_OPENER}") == []
    assert len(_lines(out, "sandbox: agent-bureau not read as a sandbox — ")) == 1, out


def _unread_empty_token(sweep):
    sweep.mp.setenv("GH_SIBLING_READ_TOKEN", "")


def _unread_runner_fails(sweep):
    sweep.declarations.code = 1


@pytest.mark.parametrize("fail", (_unread_empty_token, _unread_runner_fails),
                         ids=("empty-token", "runner-exits-non-zero"))
def test_an_unread_declaration_is_never_a_sandbox(monkeypatch, capsys, fail):
    sweep = Sweep(monkeypatch, "agent-bureau-demo")
    fail(sweep)
    code, out, err = sweep.run(capsys)
    assert code is not None and "unfixed card defect(s)" in code, code
    assert ("raise", f"standing-defect:agent-bureau-demo:{CARD}") in sweep.standing_sends()
    unread = _lines(out, "sandbox: agent-bureau-demo not read as a sandbox — ")
    assert len(unread) == 1, out
    assert "GH_SIBLING_READ_TOKEN" in unread[0]
    assert f"ERROR: promotion-stalled {CARD}:" in err
    # The read failure is not a failure of its own: the two entries are the count.
    assert len(reconcile._stale_defects) == 2, reconcile._stale_defects
    assert reconcile._read_failures == []


# ── when the declaration is read ────────────────────────────────────────────


def test_a_pass_with_nothing_to_file_makes_no_read(monkeypatch, capsys):
    sweep = Sweep(monkeypatch, "agent-bureau-demo")
    sweep.cards = [_card(CARD, "agent-bureau-demo", refused_minutes=10)]
    sweep.first_at = _ago(10)
    code, out, _err = sweep.run(capsys)
    assert code is None, code
    assert sweep.declarations.calls == []
    assert _lines(out, "sandbox: ") == [], out


def test_three_stalled_cards_make_exactly_one_read(monkeypatch, capsys):
    sweep = Sweep(monkeypatch, "agent-bureau-demo")
    sweep.cards = [_card(c, "agent-bureau-demo", refused_minutes=180)
                   for c in ("DRE-9382", "DRE-9384", "DRE-9387")]
    code, out, _err = sweep.run(capsys)
    assert code is None, code
    assert len(sweep.declarations.calls) == 1
    assert len(_lines(out, f"sandbox: {promotion_stall.LEDGER_STALL_OPENER}")) == 3, out
    assert len(_lines(out, "sandbox: agent-bureau-demo read as the sandbox of ")) == 1, out


def test_each_pass_reads_the_declaration_afresh(monkeypatch, capsys):
    """`_run_card_done` runs `main()` once per scoped pass in ONE process, so
    the reading is cleared at the top of each pass, never carried over."""
    sweep = Sweep(monkeypatch, "agent-bureau-demo")
    sweep.run(capsys)
    sweep.declarations.doc = declaration("agent-bureau-demo", sandbox=False)
    code, out, _err = sweep.run(capsys)
    assert len(sweep.declarations.calls) == 2
    assert len(_lines(out, "sandbox: agent-bureau-demo not read as a sandbox — ")) == 1, out
    assert code is not None and "unfixed card defect(s)" in code, code


# ── the alarms the stall raised before resolve ──────────────────────────────


@pytest.mark.parametrize("slug", SANDBOXES)
def test_the_sandbox_pass_resolves_the_open_standing_defect_alert(monkeypatch, capsys,
                                                                  slug):
    sweep = Sweep(monkeypatch, slug)
    sweep.open = [f"standing-defect:{slug}:{CARD}"]
    code, _out, _err = sweep.run(capsys)
    assert code is None
    assert sweep.standing_sends() == [("resolve", f"standing-defect:{slug}:{CARD}")]


# ── every other defect still fails the sandbox's sweep ──────────────────────


@pytest.mark.parametrize("slug", SANDBOXES)
def test_a_write_failure_on_the_sandbox_board_exits_1(monkeypatch, capsys, slug):
    sweep = Sweep(monkeypatch, slug)
    monkeypatch.setattr(reconcile, "drain_retiring_lanes", mock.MagicMock(
        side_effect=lambda *a, **k: reconcile._write_failures.append(
            "DRE-9400 advance/comment: HTTP 500")))
    code, out, _err = sweep.run(capsys)
    assert code is not None and code.startswith("reconcile: 1 write"), code
    assert reconcile._stale_defects == []
    assert _lines(out, f"sandbox: {promotion_stall.LEDGER_STALL_OPENER}") != []


# ── a dead plan run is a breakage, on a sandbox too ─────────────────────────


def _waiting_on_a_planning_epic(sweep, monkeypatch):
    """The card waits on its epic in Planning, whose newest plan run is
    absent: the stall `clock_planning_epics` exists to say (DRE-8815)."""
    for card in sweep.cards:
        card["parent"] = {"identifier": EPIC, "state": {"name": "Planning"}}
    monkeypatch.setattr(reconcile, "_planning_read_card", lambda epic: None)
    monkeypatch.setattr(reconcile.linear_ops, "get_issue", mock.MagicMock(
        return_value={"identifier": EPIC, "state": {"name": "Planning"},
                      "labels": {"nodes": [{"name": f"repo:{sweep.slug}"}]}}))
    monkeypatch.setattr(reconcile, "newest_plan_run", mock.MagicMock(return_value=None))


@pytest.mark.parametrize("slug", SANDBOXES)
def test_a_planning_epic_on_a_dead_plan_run_still_reds_a_sandbox_and_raises(
        monkeypatch, capsys, slug):
    """The sandbox exception is the Queued card's by-design wait and the idle
    board only. An epic whose plan run died is a breakage on any board: its
    entry stays on the ledger, the run is red and the console alert is raised."""
    sweep = Sweep(monkeypatch, slug)
    _waiting_on_a_planning_epic(sweep, monkeypatch)
    code, out, err = sweep.run(capsys)
    assert code is not None and "unfixed card defect(s)" in code, (code, out, err)
    assert f"ERROR: promotion-stalled {EPIC}:" in err, err
    assert _lines(out, f"sandbox: promotion-stalled {EPIC}:") == [], out
    assert [e for e in reconcile._stale_defects
            if e.startswith(f"promotion-stalled {EPIC}:")] != [], reconcile._stale_defects
    assert ("raise", f"standing-defect:{slug}:{EPIC}") in sweep.standing_sends()


# ── no sandbox is named in the code ─────────────────────────────────────────


_READERS = ("scripts/reconcile.py", "scripts/standing_defect_alert.py",
            "scripts/proof_stage.py")


def test_the_sandbox_key_pattern_reads_the_map_it_is_meant_for():
    keys = json.loads((ROOT / "config" / "repo-map.json").read_text(encoding="utf-8"))
    named = {k for k in keys if _SANDBOX_KEY.match(k)}
    assert "agent-bureau-demo" in named
    assert "agent-bureau" not in named and "proof-trial" not in named
    # The numbered-sandbox form is the test's own literal, never a live slug:
    # a throwaway project retires and its route leaves the map (DRE-10846).
    assert _SANDBOX_KEY.match("onboard-sandbox-6")


@pytest.mark.parametrize("path", _READERS)
def test_no_reader_quotes_a_sandbox_slug(path):
    keys = json.loads((ROOT / "config" / "repo-map.json").read_text(encoding="utf-8"))
    text = (ROOT / path).read_text(encoding="utf-8")
    for key in (k for k in keys if _SANDBOX_KEY.match(k)):
        for quote in ('"', "'"):
            assert f"{quote}{key}{quote}" not in text, (path, key)
