"""A build whose Claude sign-in is refused stops at the guard and goes back to Queued (DRE-9415).

THE INCIDENT (2026-11-30): the Claude token one account's repos sign in with
expired at about 6:30 AM PT, and every build in those repos kept being started
into a 401 until it was reconnected at 4:50 PM. DRE-9341 put a sign-in hold in
the sweep's promotion, which is one door. A build also reaches the model
through a twin dispatch waiting in the card's concurrency group, limit
recovery's build re-entry, and the sweep's not-started re-dispatch.

THE FIX UNDER TEST: the one step every build run passes, whoever dispatched it
— the duplicate-dispatch guard (`dedupe_dispatch.cmd_gate`, step `dedupe` in
agent-task.yml) — asks `sign_in_health.probe` once, and only when nothing else
already refused the run (`sign_in_gate`). A refusal skips the run with a reason
opening `sign-in refused — `, which every later step honors, and one step right
after the guard writes the card back to the queue lane with `--park`, so the
sweep's hold keeps it there until the sign-in works.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "agent-task.yml"
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import dedupe_dispatch  # noqa: E402
import lane_contract  # noqa: E402
import linear_ops  # noqa: E402
import sign_in_health  # noqa: E402
import step_shell  # noqa: E402

CARD = "DRE-9331"
OPENING = "sign-in refused — "
FULL_REASON = (f"sign-in refused — {CARD}'s Claude sign-in is refused, so this run "
               "starts no build, spends no strike and returns the card to Queued")
DEAD_STAMP = "🔒 hold: reason=dead-run-cap at=none lifts=unpark-marker by=dead_run.py"
RUN_URL = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/111"
HEARTBEAT = f"🧠 model-attempt: claude-opus-5-5 — engineer agent starting. Run: {RUN_URL}"
NEW_STEP = "Return a card whose sign-in is refused to Queued"
AGENT_TOKEN = ("${{ vars.CLAUDE_AUTH_MODE == 'subscription' && "
               "secrets.CLAUDE_CODE_OAUTH_TOKEN || '' }}")


class _Probe:
    """A probe double that counts its calls."""

    def __init__(self, answer: str):
        self.answer = answer
        self.calls = 0

    def __call__(self) -> str:
        self.calls += 1
        return self.answer


def _never_probe():
    raise AssertionError("the probe must not be called for a run that already skips")


def _never_status(run_id):
    raise AssertionError(f"run_status must not be consulted (asked about {run_id})")


def _proceeding() -> dedupe_dispatch.Decision:
    d = dedupe_dispatch.decide(CARD, "222", [], _never_status, [], card_lane="Queued",
                               labels=[], hold_bodies=[])
    assert d.skip is False
    return d


SKIPPING = {
    "open-pr": lambda: dedupe_dispatch.decide(
        CARD, "222", [], _never_status,
        [{"number": 7, "headRefName": f"agent/{CARD}-x", "state": "OPEN"}],
        card_lane="Queued"),
    "live-run": lambda: dedupe_dispatch.decide(
        CARD, "222", [HEARTBEAT], lambda _r: "in_progress", [], card_lane="Queued"),
    "held-dead-run-cap": lambda: dedupe_dispatch.decide(
        CARD, "222", [], _never_status, [], card_lane="Queued",
        labels=["needs-human"], hold_bodies=[DEAD_STAMP]),
}


# --------------------------------------------------------------------------- #
# sign_in_gate — the pure function                                             #
# --------------------------------------------------------------------------- #


def test_a_refused_probe_skips_a_proceeding_run():
    d = dedupe_dispatch.sign_in_gate(CARD, _proceeding(), _Probe("refused"))
    assert d.skip is True
    assert d.reason.startswith(OPENING)
    assert d.reason == FULL_REASON


def test_the_reason_names_the_queue_lane_the_step_writes():
    d = dedupe_dispatch.sign_in_gate(CARD, _proceeding(), _Probe("refused"))
    assert d.reason.endswith(f"returns the card to {lane_contract.QUEUE_LANE}")


def test_a_refused_skip_is_not_called_a_duplicate():
    d = dedupe_dispatch.sign_in_gate(CARD, _proceeding(), _Probe("refused"))
    assert "duplicate" not in d.reason.lower()
    # Posted verbatim to the card's thread: em-dashes, never semicolons.
    assert ";" not in d.reason


@pytest.mark.parametrize("answer", ["healthy", "unknown"])
def test_a_healthy_or_unknown_probe_leaves_the_decision_unchanged(answer):
    decision = _proceeding()
    probe = _Probe(answer)
    got = dedupe_dispatch.sign_in_gate(CARD, decision, probe)
    assert got is decision
    assert got.skip is False
    assert probe.calls == 1


@pytest.mark.parametrize("case", sorted(SKIPPING))
def test_a_decision_that_already_skips_comes_back_unchanged_and_asks_nothing(case):
    decision = SKIPPING[case]()
    assert decision.skip is True
    got = dedupe_dispatch.sign_in_gate(CARD, decision, _never_probe)
    assert got is decision


@pytest.mark.parametrize("answer", ["refused", "healthy", "unknown"])
def test_a_proceeding_run_asks_the_probe_exactly_once(answer):
    probe = _Probe(answer)
    dedupe_dispatch.sign_in_gate(CARD, _proceeding(), probe)
    assert probe.calls == 1


# --------------------------------------------------------------------------- #
# cmd_gate — the probe is asked once per build started, through sign_in_health  #
# --------------------------------------------------------------------------- #


@pytest.fixture()
def gate_env(tmp_path, monkeypatch):
    """`cmd_gate` with every read stubbed: a card in Queued, no PR, no live
    run, no hold. `probes` counts the calls to `sign_in_health.probe`, and
    `posted` collects the receipts."""
    out = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_RUN_ID", "46534117471")
    monkeypatch.setenv("GITHUB_REPOSITORY", "dreadnought-foundry/bureau-pipeline")
    monkeypatch.delenv("BUREAU_CARD_SNAPSHOT", raising=False)
    state = {"labels": [], "bodies": [], "prs": [], "answer": "refused"}
    monkeypatch.setattr(dedupe_dispatch, "_hold_facts",
                        lambda _i, _s: (list(state["labels"]), list(state["bodies"]), "Queued"))
    monkeypatch.setattr(dedupe_dispatch, "_card_prs", lambda _i: list(state["prs"]))
    monkeypatch.setattr(dedupe_dispatch, "_run_status", lambda _r: "completed")
    probes = []

    def probe(env):
        probes.append(env)
        return state["answer"]

    monkeypatch.setattr(sign_in_health, "probe", probe)
    posted = []
    monkeypatch.setattr(linear_ops, "cmd_comment", lambda ident, body: posted.append(body))
    return out, state, probes, posted


def _outputs(out: Path) -> dict:
    """The LAST `skip=` and `reason=` the gate wrote — one run's answer."""
    got = {}
    for line in out.read_text().splitlines():
        key, _, value = line.partition("=")
        got[key] = value
    return {"steps.gate.outputs.bounced": "false",
            "steps.dedupe.outputs.skip": got["skip"],
            "steps.dedupe.outputs.reason": got["reason"]}


def test_the_gate_asks_the_probe_with_the_runs_own_env(gate_env, monkeypatch):
    out, _state, probes, _posted = gate_env
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat-test")
    dedupe_dispatch.cmd_gate(CARD)
    assert len(probes) == 1
    assert probes[0].get("CLAUDE_CODE_OAUTH_TOKEN") == "sk-ant-oat-test"
    assert "skip=true" in out.read_text()
    assert f"reason={FULL_REASON}" in out.read_text()


def test_a_run_the_guard_already_skips_spends_no_probe(gate_env):
    out, state, probes, _posted = gate_env
    state["prs"] = [{"number": 7, "headRefName": f"agent/{CARD}-x", "state": "OPEN"}]
    dedupe_dispatch.cmd_gate(CARD)
    assert probes == []
    assert "reason=open agent PR #7" in out.read_text()


def test_a_held_card_is_refused_as_held_and_spends_no_probe(gate_env):
    out, state, probes, _posted = gate_env
    state["labels"], state["bodies"] = ["needs-human"], [DEAD_STAMP]
    dedupe_dispatch.cmd_gate(CARD)
    assert probes == []
    assert "held (reason=dead-run-cap)" in out.read_text()


@pytest.mark.parametrize("answer", ["healthy", "unknown"])
def test_a_working_or_unread_sign_in_builds(gate_env, answer):
    out, state, probes, posted = gate_env
    state["answer"] = answer
    dedupe_dispatch.cmd_gate(CARD)
    assert len(probes) == 1
    assert "skip=false" in out.read_text()
    assert posted == []


def test_an_empty_token_reads_unknown_and_proceeds(tmp_path, monkeypatch):
    """No probe stub: the real probe, with the empty token a repo on an API
    key hands it. It sends nothing and answers `unknown`."""
    out, posted = tmp_path / "github_output", []
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_RUN_ID", "46534117471")
    monkeypatch.setenv("GITHUB_REPOSITORY", "dreadnought-foundry/bureau-pipeline")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "")
    monkeypatch.delenv("BUREAU_CARD_SNAPSHOT", raising=False)
    monkeypatch.setattr(dedupe_dispatch, "_hold_facts", lambda _i, _s: ([], [], "Queued"))
    monkeypatch.setattr(dedupe_dispatch, "_card_prs", lambda _i: [])
    monkeypatch.setattr(dedupe_dispatch, "_run_status", lambda _r: "completed")
    monkeypatch.setattr(linear_ops, "cmd_comment", lambda ident, body: posted.append(body))

    def no_network(*_a, **_kw):
        raise AssertionError("an empty token must send nothing")

    monkeypatch.setattr(sign_in_health.urllib.request, "urlopen", no_network)
    dedupe_dispatch.cmd_gate(CARD)
    assert "skip=false" in out.read_text()
    assert posted == []


def test_a_dispatch_and_its_twin_both_skip_before_in_progress(gate_env, monkeypatch):
    """The relay's dispatch and the twin waiting behind it in the card's
    concurrency group: two gate runs, both refused, and neither reaches the
    `Card → In Progress` step's condition."""
    out, _state, probes, _posted = gate_env
    inprogress = _step_by_id("inprogress")["if"]
    for run in ("46534117471", "46534117999"):
        monkeypatch.setenv("GITHUB_RUN_ID", run)
        dedupe_dispatch.cmd_gate(CARD)
        outputs = _outputs(out)
        assert outputs["steps.dedupe.outputs.skip"] == "true"
        assert outputs["steps.dedupe.outputs.reason"].startswith(OPENING)
        assert not holds(inprogress, outputs)
        assert holds(_step()["if"], outputs)
    assert len(probes) == 2


def test_the_receipt_opens_dispatch_skipped_sign_in_refused(gate_env):
    _out, _state, _probes, posted = gate_env
    dedupe_dispatch.cmd_gate(CARD)
    assert len(posted) == 1
    body = posted[0]
    assert body.startswith(f"🤖 Dispatch skipped: {OPENING}")
    assert FULL_REASON in body
    assert "Duplicate dispatch skipped" not in body


# --------------------------------------------------------------------------- #
# agent-task.yml — the token, the new step, the skip still honored             #
# --------------------------------------------------------------------------- #

_EXPR = re.compile(r"\$\{\{\s*([^}]+?)\s*\}\}")
_COMPARE = re.compile(r"^(?P<ref>[\w.]+)\s*(?P<op>==|!=)\s*'(?P<value>[^']*)'$")
_STARTS = re.compile(r"^startsWith\(\s*(?P<ref>[\w.]+)\s*,\s*'(?P<value>[^']*)'\s*\)$")


def holds(condition: str, outputs: dict) -> bool:
    """A step's `if:` against step outputs, for the terms these steps use —
    `always()`, `==`, `!=` and `startsWith` (case-insensitive, as Actions
    reads it). An output never written reads as ''."""
    for term in (t.strip() for t in condition.split("&&")):
        compare, starts = _COMPARE.match(term), _STARTS.match(term)
        if term == "always()":
            ok = True
        elif compare:
            got = outputs.get(compare["ref"], "")
            ok = (got == compare["value"]) == (compare["op"] == "==")
        elif starts:
            got = outputs.get(starts["ref"], "")
            ok = got.casefold().startswith(starts["value"].casefold())
        else:
            raise AssertionError(f"a condition term this reader does not know: {term!r}")
        if not ok:
            return False
    return True


def _steps() -> list:
    doc = yaml.safe_load(step_shell.workflow_source(WORKFLOW))
    return doc["jobs"]["execute"]["steps"]


def _step_by_id(step_id: str) -> dict:
    matches = [s for s in _steps() if s.get("id") == step_id]
    assert len(matches) == 1, step_id
    return matches[0]


def _step() -> dict:
    matches = [s for s in _steps() if s.get("name") == NEW_STEP]
    assert len(matches) == 1, f"expected exactly one {NEW_STEP!r} step"
    return matches[0]


def test_the_guard_carries_the_token_the_agent_signs_in_with():
    guard = _step_by_id("dedupe")
    agent = next(s for s in _steps() if s.get("name") == "Implement card")
    assert agent["with"]["claude_code_oauth_token"] == AGENT_TOKEN
    assert guard["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == AGENT_TOKEN


def test_the_new_step_comes_after_the_guard_and_before_in_progress():
    steps = _steps()
    at = {s.get("id") or s.get("name"): i for i, s in enumerate(steps)}
    mine = next(i for i, s in enumerate(steps) if s.get("name") == NEW_STEP)
    guard, handback = at["dedupe"], at["handback"]
    # The design answer's hand-back keeps its place directly after the guard
    # (tests/test_design_answer_handback_wiring.py); this step is the next.
    assert (guard, handback, mine) == (guard, guard + 1, guard + 2)
    assert mine < at["inprogress"]


def test_the_new_step_runs_only_on_a_sign_in_skip():
    cond = _step()["if"]
    assert "steps.dedupe.outputs.skip == 'true'" in cond
    assert "startsWith(steps.dedupe.outputs.reason, 'sign-in refused')" in cond
    assert "steps.gate.outputs.bounced != 'true'" in cond
    refused = dedupe_dispatch.sign_in_gate(CARD, _proceeding(), _Probe("refused"))
    outputs = {"steps.gate.outputs.bounced": "false",
               "steps.dedupe.outputs.skip": "true",
               "steps.dedupe.outputs.reason": refused.reason}
    assert holds(cond, outputs)
    for case, make in SKIPPING.items():
        d = make()
        other = dict(outputs, **{"steps.dedupe.outputs.reason": d.reason})
        assert not holds(cond, other), case
    proceeding = dict(outputs, **{"steps.dedupe.outputs.skip": "false",
                                  "steps.dedupe.outputs.reason": _proceeding().reason})
    assert not holds(cond, proceeding)
    assert not holds(cond, dict(outputs, **{"steps.gate.outputs.bounced": "true"}))


def test_the_new_step_writes_the_queue_lane_with_park():
    run = _step()["run"]
    assert ("$(python3 -I -c 'import sys; sys.path.insert(0, \".bureau-pipeline/scripts\"); "
            "import lane_contract; print(lane_contract.QUEUE_LANE)')") in run
    assert re.search(r'linear_ops\.py state "\$CARD" "\$QUEUE_LANE" --park', run), run
    assert _step().get("continue-on-error") is True


@pytest.mark.parametrize("step_id_or_name", ["inprogress", "Report result to Linear"])
def test_in_progress_and_report_still_honor_the_skip(step_id_or_name):
    steps = _steps()
    step = next(s for s in steps
                if s.get("id") == step_id_or_name or s.get("name") == step_id_or_name)
    assert "steps.dedupe.outputs.skip != 'true'" in step["if"]


_STUB = '''import json, os, sys
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:]}) + "\\n")
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
'''


def _run_block(tmp_path: Path, exit_code: int = 0):
    """The new step's block as written, run against the real lane contract
    with `linear_ops.py` stubbed to record its argv."""
    pipeline = tmp_path / "pipeline"
    (pipeline / "scripts").mkdir(parents=True)
    (pipeline / "config").mkdir()
    shutil.copy(ROOT / "scripts" / "lane_contract.py", pipeline / "scripts")
    shutil.copy(ROOT / "config" / "lane-contract.json", pipeline / "config")
    (pipeline / "scripts" / "linear_ops.py").write_text(_STUB)
    work = tmp_path / "work"
    work.mkdir()
    (work / ".bureau-pipeline").symlink_to(pipeline)
    values = {"github.event.client_payload.identifier": CARD}
    step = _step()
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path),
           "STUB_LOG": str(tmp_path / "calls.jsonl"), "STUB_EXIT": str(exit_code)}
    for key, raw in step["env"].items():
        env[key] = _EXPR.sub(lambda m: values.get(m.group(1), "lin_api_test"), raw)
    script = step_shell.step_shell(step)
    assert "${{" not in script, "an unresolved expression would reach the shell"
    proc = subprocess.run(  # nosec B603 B607 — this repo's own step, fixed argv
        ["bash", "-e", "-c", script], cwd=work, env=env,
        capture_output=True, text=True, timeout=60, check=False,
    )
    log = tmp_path / "calls.jsonl"
    calls = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
    return proc, calls


def test_the_block_parks_the_card_in_the_queue_lane(tmp_path):
    proc, calls = _run_block(tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert calls == [{"argv": ["state", CARD, lane_contract.QUEUE_LANE, "--park"]}]


def test_a_failing_write_is_the_steps_failure_alone(tmp_path):
    proc, calls = _run_block(tmp_path, exit_code=1)
    assert proc.returncode != 0
    assert len(calls) == 1
