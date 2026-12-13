"""The Delegated Acts run and its acts' stubs (DRE-10080).

`.github/workflows/delegated-acts.yml` is the wiring the three acts of
DRE-9959 run on: hourly on a minute no other workflow here fires on, and on a
hand dispatch, one job with three steps — `Self-answer`, `Mandate Intake exit`
and `Mandate cancel` — each running its module's `sweep` and then its
`replay --post`, with only its own switch in its env. The two groom steps
also carry the Intake hold and the proposal card's variable; `Self-answer`
carries neither. A dispatch that names `restore_card` makes the `Mandate
cancel` step run only `restore "$RESTORE_CARD"`, the input reaching the shell
through env and never through an expression in a `run:` script.

`scripts/self_answer.py` (DRE-10082, tests/test_self_answer.py),
`scripts/mandate_intake.py` (DRE-10083, tests/test_mandate_intake.py) and
`scripts/mandate_cancel.py` (DRE-10084, tests/test_mandate_cancel.py) are all
built; no stub is left. The cancel is held to reading Linear only through its
module, never with no switch set to write.

Every test reads the LIVE files. Each step's shell is EXECUTED under bash with
a stub `python3` on the PATH that records every call, so the commands a step
runs are what the runner would run, not what the YAML looks like it says.

Run: cd bureau-pipeline && python3 -m pytest tests/test_delegated_acts_workflow.py -v
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_death_receipts  # noqa: E402
import check_workflow_watchers  # noqa: E402
import proof_reach  # noqa: E402
import switch_reason  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "delegated-acts.yml"
RELPATH = ".github/workflows/delegated-acts.yml"
NAME = "Delegated Acts"

#: step name → (module, switch, log tag), in the order the steps run.
STEPS = {
    "Self-answer": ("scripts/self_answer.py", "SELF_ANSWER_LIVE", "self-answer:"),
    "Mandate Intake exit": ("scripts/mandate_intake.py", "MANDATE_INTAKE_LIVE",
                            "mandate-intake:"),
    "Mandate cancel": ("scripts/mandate_cancel.py", "MANDATE_CANCEL_LIVE",
                       "mandate-cancel:"),
}
GROOM_STEPS = ("Mandate Intake exit", "Mandate cancel")
SWITCHES = tuple(switch for _module, switch, _tag in STEPS.values())
PROPOSAL_CARD = "${{ vars.GROOM_PROPOSAL_CARD }}"
INTAKE_HOLD = "${{ vars.INTAKE_HOLD }}"
RESTORE = "${{ inputs.restore_card }}"
STUB_WORDS = "not built yet — nothing read, nothing moved"
READ_DOOR_ENV = {
    "BUREAU_READ": "${{ vars.BUREAU_READ || 'off' }}",
    "BUREAU_READ_URL": "${{ vars.BUREAU_READ_URL }}",
    "BUREAU_READ_AUDIENCE": "${{ vars.BUREAU_READ_AUDIENCE }}",
}
MODEL_CREDENTIALS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_AUTH_MODE",
                     "OPENAI_API_KEY")


def _doc() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _on(doc: dict) -> dict:
    return check_death_receipts.on_block(doc)


def _job(doc: dict) -> dict:
    jobs = doc.get("jobs") or {}
    assert len(jobs) == 1, f"one job, found {sorted(jobs)}"
    return next(iter(jobs.values())) or {}


def _steps(doc: dict | None = None) -> list[dict]:
    return list(_job(doc or _doc()).get("steps") or [])


def _step(name: str) -> dict:
    found = [s for s in _steps() if s.get("name") == name]
    assert len(found) == 1, f"{name!r} is not one step of {WORKFLOW.name}"
    return found[0]


# ── the minute field of a cron line (as tests/test_auto_start_replay_workflow.py) ── #

def minutes(field: str) -> set[int]:
    """Every minute a cron minute field fires on: lists, ranges, steps and
    `*/n`, the way GitHub's POSIX cron reads them."""
    out: set[int] = set()
    for part in field.split(","):
        base, _, step = part.partition("/")
        every = int(step) if step else 1
        if base == "*":
            lo, hi = 0, 59
        elif "-" in base:
            lo, hi = (int(x) for x in base.split("-", 1))
        else:
            lo = int(base)
            hi = 59 if step else lo
        out.update(range(lo, hi + 1, every))
    return out


def _cron_lines(path: Path) -> list[str]:
    """Every `cron:` value in a workflow file, read off the text, so a line
    another guard owns — or one written in a comment — is still read."""
    return re.findall(r"""^\s*#?\s*-?\s*cron:\s*["']?([^"'#\n]+?)["']?\s*(?:#.*)?$""",
                      path.read_text(encoding="utf-8"), flags=re.M)


# ── the trigger ─────────────────────────────────────────────────────────── #

def test_it_is_named_and_runs_hourly_and_on_a_dispatch():
    doc = _doc()
    assert doc.get("name") == NAME
    on = _on(doc)
    assert set(on) == {"schedule", "workflow_dispatch"}
    crons = [e.get("cron") for e in on["schedule"]]
    assert len(crons) == 1, crons
    minute, *rest = crons[0].split()
    assert rest == ["*", "*", "*", "*"], crons[0]
    assert len(minutes(minute)) == 1, crons[0]


def test_its_minute_is_one_no_other_workflow_fires_on():
    (cron,) = [e.get("cron") for e in _on(_doc())["schedule"]]
    mine = minutes(cron.split()[0])
    assert 0 not in mine, "off the hour (standards/engineering.md, CI rule 2)"
    others = sorted(p for p in WORKFLOWS.glob("*.yml") if p != WORKFLOW)
    read = 0
    clashes = []
    for path in others:
        for line in _cron_lines(path):
            read += 1
            hit = minutes(line.split()[0]) & mine
            if hit:
                clashes.append(f"{path.name}: {line!r} fires on {sorted(hit)}")
    # A reader pointed at nothing would pass vacuously.
    assert read >= 10, f"only {read} cron lines read in {WORKFLOWS}"
    assert not clashes, clashes


def test_the_dispatch_takes_one_optional_string_input_restore_card():
    dispatch = _on(_doc())["workflow_dispatch"] or {}
    inputs = dispatch.get("inputs") or {}
    assert set(inputs) == {"restore_card"}
    spec = inputs["restore_card"]
    assert spec.get("type") == "string"
    assert spec.get("required") is False
    assert spec.get("default", "") == ""
    assert str(spec.get("description") or "").strip()


def test_two_runs_never_overlap():
    doc = _doc()
    group = doc.get("concurrency") or _job(doc).get("concurrency") or {}
    assert group.get("group"), "a concurrency group keeps two runs apart"
    assert group.get("cancel-in-progress") is False


# ── the job ─────────────────────────────────────────────────────────────── #

def test_its_permissions_are_exactly_contents_read_and_id_token_write():
    doc = _doc()
    granted = _job(doc).get("permissions", doc.get("permissions"))
    assert granted == {"contents": "read", "id-token": "write"}


def test_the_read_doors_settings_and_the_linear_identity_are_job_level():
    doc = _doc()
    env = _job(doc).get("env") or {}
    for name, value in READ_DOOR_ENV.items():
        assert env.get(name) == value, f"job env {name}: {env.get(name)!r}"
    assert env.get("LINEAR_IDENTITY") == "fleet"
    for step in _steps(doc):
        assert not set(step.get("env") or {}) & set(READ_DOOR_ENV), step.get("name")


def test_it_is_handed_no_model_credential_and_reads_only_the_linear_key():
    text = WORKFLOW.read_text(encoding="utf-8")
    for name in MODEL_CREDENTIALS:
        assert name not in text, f"{name} is a model credential"
    assert set(re.findall(r"secrets\.([A-Za-z0-9_]+)", text)) == {"LINEAR_API_KEY"}
    assert "secrets: inherit" not in text


def test_it_checks_out_main_and_sets_python_up_before_the_acts():
    steps = _steps()
    checkout = [s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkout) == 1
    assert (checkout[0].get("with") or {}).get("ref") == "main"
    python = [s for s in steps if s.get("uses") == "./.github/actions/setup-python-cached"]
    assert len(python) == 1
    assert python[0].get("name"), "a named caller, or ci_minutes_report cannot attribute it"
    first_act = min(steps.index(_step(name)) for name in STEPS)
    assert steps.index(checkout[0]) < steps.index(python[0]) < first_act


def test_the_three_steps_are_named_as_the_contract_names_them_in_order():
    named = [s.get("name") for s in _steps() if s.get("run")]
    assert named == list(STEPS)


def test_each_step_carries_its_own_switch_and_no_other():
    for name, (_module, switch, _tag) in STEPS.items():
        env = _step(name).get("env") or {}
        assert env.get(switch) == f"${{{{ vars.{switch} }}}}", (name, env.get(switch))
        others = [s for s in SWITCHES if s != switch]
        assert not set(others) & set(env), (name, sorted(set(others) & set(env)))
        assert env.get("LINEAR_API_KEY") == "${{ secrets.LINEAR_API_KEY }}", name
    # No switch is read anywhere else in the file: not at job or workflow level.
    doc = _doc()
    for level in (doc.get("env") or {}, _job(doc).get("env") or {}):
        assert not set(SWITCHES) & set(level)
    reads = [r for r in switch_reason.discover(str(ROOT)) if r.file == RELPATH]
    assert sorted((r.name, r.step) for r in reads) == sorted(
        (switch, name) for name, (_m, switch, _t) in STEPS.items())


def test_the_groom_steps_carry_the_proposal_card_and_the_intake_hold_and_self_answer_neither():
    for name in GROOM_STEPS:
        env = _step(name).get("env") or {}
        assert env.get("GROOM_PROPOSAL_CARD") == PROPOSAL_CARD, name
        # The groomer's hold, threaded the way tests/test_intake_pen.py
        # allows it: the caller's variable, never a literal.
        assert env.get("INTAKE_HOLD") == INTAKE_HOLD, name
    env = _step("Self-answer").get("env") or {}
    assert "GROOM_PROPOSAL_CARD" not in env
    assert "INTAKE_HOLD" not in env


def test_only_the_mandate_cancel_step_reads_the_restore_input_and_only_through_env():
    assert (_step("Mandate cancel").get("env") or {}).get("RESTORE_CARD") == RESTORE
    for name in STEPS:
        if name != "Mandate cancel":
            assert "RESTORE_CARD" not in (_step(name).get("env") or {}), name
    for step in _steps():
        script = str(step.get("run") or "")
        assert "inputs." not in script, step.get("name")
        assert "${{" not in script, f"{step.get('name')}: every value reaches the shell through env:"


# ── the commands each step runs, executed ───────────────────────────────── #

def _calls(step: dict, tmp_path: Path, env: dict | None = None) -> list[list[str]]:
    """Run the step's own shell with a stub `python3` that records each call."""
    bindir = tmp_path / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    record = tmp_path / "calls"
    if record.exists():
        record.unlink()
    stub = bindir / "python3"
    stub.write_text(f'#!/bin/sh\nfor a in "$@"; do printf "%s\\037" "$a"; done >> "{record}"\n'
                    f'printf "\\n" >> "{record}"\n')
    stub.chmod(0o755)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    run_env = {"PATH": f"{bindir}:{os.environ['PATH']}", **(env or {})}
    subprocess.run(["bash", "-e", "-c", step["run"]], cwd=work, env=run_env, check=True)
    lines = record.read_text().splitlines() if record.exists() else []
    return [line.split("\x1f")[:-1] for line in lines]


@pytest.mark.parametrize("name", list(STEPS))
def test_each_step_runs_sweep_then_replay_post(tmp_path, name):
    module = STEPS[name][0]
    assert _calls(_step(name), tmp_path) == [[module, "sweep"], [module, "replay", "--post"]]


@pytest.mark.parametrize("value", ["", None])
def test_mandate_cancel_with_no_card_named_runs_sweep_then_replay(tmp_path, value):
    env = {} if value is None else {"RESTORE_CARD": value}
    module = STEPS["Mandate cancel"][0]
    assert _calls(_step("Mandate cancel"), tmp_path, env) == [
        [module, "sweep"], [module, "replay", "--post"]]


def test_mandate_cancel_with_a_card_named_runs_only_the_restore(tmp_path):
    module = STEPS["Mandate cancel"][0]
    assert _calls(_step("Mandate cancel"), tmp_path, {"RESTORE_CARD": "DRE-4242"}) == [
        [module, "restore", "DRE-4242"]]


@pytest.mark.parametrize("name", [n for n in STEPS if n != "Mandate cancel"])
def test_the_other_two_steps_run_as_on_any_pass_on_a_restore_dispatch(tmp_path, name):
    module = STEPS[name][0]
    assert _calls(_step(name), tmp_path, {"RESTORE_CARD": "DRE-4242"}) == [
        [module, "sweep"], [module, "replay", "--post"]]


def test_a_typed_value_reaches_the_restore_as_one_word_and_injects_nothing(tmp_path):
    hostile = 'DRE-1"; touch pwned; echo "$(touch pwned2) `touch pwned3`'
    module = STEPS["Mandate cancel"][0]
    calls = _calls(_step("Mandate cancel"), tmp_path, {"RESTORE_CARD": hostile})
    assert calls == [[module, "restore", hostile]]
    work = tmp_path / "work"
    assert not [p.name for p in work.iterdir() if p.name.startswith("pwned")]


def test_one_acts_failure_does_not_cost_the_next_act_its_pass():
    # Each later act runs after an earlier act's red step; the job still ends
    # red, which is what the medic reads.
    names = list(STEPS)
    for name in names[1:]:
        condition = str(_step(name).get("if") or "")
        assert "!cancelled()" in condition, (name, condition)
    for name in names:
        assert not _step(name).get("continue-on-error"), name


# ── the stubs ───────────────────────────────────────────────────────────── #

COMMANDS = (["sweep"], ["replay", "--post"])
#: The steps whose module is still a stub: none — DRE-10082 built the
#: self-answer, DRE-10083 the Intake exit, DRE-10084 the mandate cancel.
STUBS: dict = {}


def _stub(module: str, argv: list[str], env: dict | None = None):
    run_env = {k: v for k, v in os.environ.items() if k != "LINEAR_API_KEY"}
    run_env.update(env or {})
    return subprocess.run([sys.executable, str(ROOT / module), *argv], cwd=ROOT,
                          env=run_env, capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("argv", COMMANDS, ids=" ".join)
@pytest.mark.parametrize("name", list(STUBS))
def test_each_stub_prints_its_one_line_and_exits_zero(name, argv):
    module, switch, tag = STUBS[name]
    for live in ("", "true"):
        done = _stub(module, argv, {switch: live})
        assert done.returncode == 0, done.stdout + done.stderr
        assert done.stdout == f"{tag} {STUB_WORDS}\n"
        assert done.stderr == ""


def test_the_cancel_act_is_no_longer_a_stub_and_names_no_card_with_none_set():
    module, switch, tag = STEPS["Mandate cancel"]
    done = _stub(module, ["sweep"], {switch: "", "GROOM_PROPOSAL_CARD": ""})
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == (f"{tag} shadow — no proposal card: GROOM_PROPOSAL_CARD names "
                           "none; nothing read, nothing moved\n")
    assert STUB_WORDS not in (ROOT / module).read_text(encoding="utf-8")


@pytest.mark.parametrize("name", list(STEPS))
def test_each_act_spells_its_tag_as_one_constant(name):
    module, _switch, tag = STEPS[name]
    source = (ROOT / module).read_text(encoding="utf-8")
    assert re.search(rf'^TAG = "{re.escape(tag)}"$', source, re.M), module


@pytest.mark.parametrize("name", list(STUBS))
def test_each_stub_imports_no_linear_client(name):
    module, _switch, _tag = STUBS[name]
    source = (ROOT / module).read_text(encoding="utf-8")
    assert "linear_ops" not in source and "door_reads" not in source, module


# ── the switches ────────────────────────────────────────────────────────── #

def test_each_switch_is_a_ceo_go_row_naming_this_file_and_its_step():
    rows = {r["name"]: r for r in switch_reason.load()["switches"]}
    for name, (_module, switch, _tag) in STEPS.items():
        row = rows[switch]
        assert row["reader"] == RELPATH
        assert row["step"] == name
        assert row["go"] == "ceo"
        assert "arm" not in row
        assert "only the CEO's go turns it on" in row["means"], switch
    assert switch_reason.problems() == []


# ── the proof run's reach ───────────────────────────────────────────────── #

def test_the_proof_reach_declares_each_steps_log_lines():
    doc = json.loads((ROOT / "config" / "proof-reach.json").read_text())
    entries = {e["tag"]: e for e in doc["log_lines"]}
    for name, (module, _switch, tag) in STEPS.items():
        entry = entries[tag]
        assert entry["printed_by"] == module
        assert entry["constant"] == "TAG"
        when = entry["when"]
        assert "DRE-10080" in when and "delegated-acts.yml" in when, tag
        assert f"`{name}`" in when, (tag, name)
        if name in STUBS:
            assert f"`{tag} {STUB_WORDS}`" in when, tag
        elif name == "Mandate cancel":
            assert f"`{tag} {STUB_WORDS}`" in when, tag
            assert "Until DRE-10084 replaced the stub" in when, tag
            assert "Since DRE-10084" in when, tag
        else:
            assert STUB_WORDS not in when, tag
    assert proof_reach.check(ROOT) == []


def test_the_self_answer_spells_its_tag_as_one_constant():
    source = (ROOT / STEPS["Self-answer"][0]).read_text(encoding="utf-8")
    assert re.search(r'^TAG = "self-answer:"$', source, re.M)


def test_the_built_intake_exit_spells_its_tag_as_one_constant():
    module, _switch, tag = STEPS["Mandate Intake exit"]
    source = (ROOT / module).read_text(encoding="utf-8")
    assert re.search(rf'^TAG = "{re.escape(tag)}"$', source, re.M), module
    assert STUB_WORDS not in source


# ── the watcher and the receipts check ──────────────────────────────────── #

MEDIC_STUB = WORKFLOWS / "self-medic.yml"


def test_the_medic_watches_it_and_says_why_a_retry_is_safe():
    watched = _on(yaml.safe_load(MEDIC_STUB.read_text(encoding="utf-8")))["workflow_run"]["workflows"]
    assert NAME in watched
    assert NAME not in check_workflow_watchers.NOT_WATCHED
    violations, _stats = check_workflow_watchers.check_dir(WORKFLOWS, "main")
    assert not [v for v in violations if WORKFLOW.name in v]
    header = MEDIC_STUB.read_text(encoding="utf-8").split("\nname:", 1)[0]
    found = re.search(r"#\s*Delegated Acts \(DRE-10080\)(.*?)(?:\n#\s*\n|\Z)", header, re.S)
    assert found, "the medic stub's header has no Delegated Acts paragraph"
    assert "Retrying it is safe" in found.group(1)


def test_the_header_calls_each_stub_a_stub_and_no_built_act_one():
    # The header is what an operator reads to judge a re-run or a switch: an act
    # it calls a stub reads as writing nothing, so it must name exactly STUBS.
    header = WORKFLOW.read_text(encoding="utf-8").split("\nname:", 1)[0]
    flat = re.sub(r"\s*\n#\s*", " ", header)
    named = re.findall(r"THE ([A-Z][A-Z -]*?) IS STILL A STUB", flat)
    assert sorted(n.lower() for n in named) == sorted(n.lower() for n in STUBS), named
    assert "STILL STUBS" not in flat
    for name in STEPS:
        if name not in STUBS:
            assert f"THE {name.upper()} IS STILL A STUB" not in flat, name


def test_the_header_carries_the_premortem_the_cost_and_how_to_stop_it():
    header = WORKFLOW.read_text(encoding="utf-8").split("\nname:", 1)[0]
    for needle in ("Q1", "Q2", "Q3", "Q4", "Q5", "HOW TO STOP IT", "WATCHED BY THE MEDIC",
                   "gh workflow disable delegated-acts.yml", "WHAT IT COSTS LINEAR"):
        assert needle in header, needle


def test_the_receipts_check_sees_no_site_in_this_workflow():
    script = str(ROOT / "scripts" / "check_act_receipts.py")
    listed = subprocess.run([sys.executable, script, "list"], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    assert listed.returncode == 0, listed.stderr
    sites = [s["site"] for s in json.loads(listed.stdout)]
    assert any(s.startswith(".github/workflows/") for s in sites), "the list read no workflow"
    assert not [s for s in sites if s.startswith(RELPATH)]
