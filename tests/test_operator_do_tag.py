"""RED-first tests: `operator_do.run` prints under the caller's own tag (DRE-9782).

`operator_do.run(card, plan, dry_run=False, tag=operator_decide.LOG_TAG)`.
With no `tag` every line it prints opens `operator-agent:`, as it always has;
the rows applier (DRE-9783) names `machine-step:`, and then every line of the
call opens that tag instead and none opens `operator-agent:`.

Run: cd bureau-pipeline && python3 -m pytest tests/test_operator_do_tag.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import operator_decide  # noqa: E402
import operator_do  # noqa: E402

CARD = "DRE-9001"
OTHER = "DRE-9002"
REPO = "dreadnought-foundry/bureau-pipeline"
LINE = f"gh variable set SOME_FLAG --body true -R {REPO}"
MACHINE = "machine-step:"


def _plan(card: str = CARD) -> dict:
    return {"card": card, "kind": "variable", "step": "set the repository variable SOME_FLAG",
            "reason": "the card asks it", "continues": None,
            "ops": [{"op": "variable-set", "repo": REPO, "name": "SOME_FLAG", "value": "true"}]}


@pytest.fixture
def ran():
    """`_one` stubbed: every command exits 0 and nothing is started."""
    with patch.object(operator_do, "_one", return_value=(0, "", "")) as one:
        yield one


def test_the_default_tag_is_the_operator_agents_log_tag():
    assert operator_decide.LOG_TAG == "operator-agent:"


def test_run_with_no_tag_prints_the_operator_agent_line(ran, capsys):
    transcript = operator_do.run(CARD, _plan())
    assert capsys.readouterr().out.splitlines() == [f"operator-agent: {CARD} ran: {LINE} — exit 0"]
    assert ran.call_count == 1
    assert transcript["commands"][0]["exit"] == 0


def test_run_under_the_machine_step_tag_prints_its_ran_line(ran, capsys):
    operator_do.run(CARD, _plan(), tag=MACHINE)
    out = capsys.readouterr().out
    assert out.splitlines() == [f"machine-step: {CARD} ran: {LINE} — exit 0"]
    assert "operator-agent:" not in out


def test_the_tag_may_be_passed_by_position_as_the_contract_writes_it(ran, capsys):
    operator_do.run(CARD, _plan(), False, MACHINE)
    assert capsys.readouterr().out.splitlines() == [f"machine-step: {CARD} ran: {LINE} — exit 0"]


def test_a_dry_run_under_the_machine_step_tag_prints_its_would_run_line(ran, capsys):
    operator_do.run(CARD, _plan(), dry_run=True, tag=MACHINE)
    out = capsys.readouterr().out
    assert out.splitlines() == [f"machine-step: {CARD} would run: {LINE}"]
    assert "operator-agent:" not in out
    assert ran.call_count == 0


def test_a_plan_for_another_card_refuses_under_the_machine_step_tag(ran, capsys):
    transcript = operator_do.run(CARD, _plan(OTHER), tag=MACHINE)
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(f"machine-step: {CARD} do refused — run · ")
    assert "operator-agent:" not in out
    assert transcript["failed"] is True
    assert ran.call_count == 0


def test_a_refusal_with_no_tag_still_opens_operator_agent(ran, capsys):
    operator_do.run(CARD, _plan(OTHER))
    assert capsys.readouterr().out.startswith(f"operator-agent: {CARD} do refused — run · ")
