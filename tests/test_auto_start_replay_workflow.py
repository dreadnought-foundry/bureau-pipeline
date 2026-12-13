"""The replay's own clock (DRE-9953): `.github/workflows/auto-start-replay.yml`.

`scripts/auto_start_replay.py` (DRE-9952) replays the automatic epic start and
posts its result on DRE-9938 once per fingerprint. This file holds the workflow
that runs it with no person: hourly on a minute no other workflow here fires
on, and on a hand dispatch; one job that runs `run --out <path>` and then
`post --body <path>` on the same path, with no `if:` between them; permissions
`contents: read` and `id-token: write` and nothing more; no model credential;
and the read door's three settings at job level, so no `door_reads` copy the
replay calls on purpose prints `reason=mode-unset` on an hourly run.

Every test reads the LIVE workflow file. Each step's shell is EXECUTED under
bash with a stub `python3` on the PATH, so the command it runs is what the
runner would run and not what the YAML looks like it says. The mode-unset test
then runs exactly those commands, in the environment the job sets with no
repository variable defined, over the fixture board
`tests/test_auto_start_replay.py` builds — `linear_ops.gql` and `gql_paged`
faked, so `door_reads`' own Linear copies run.

Run: cd bureau-pipeline && python3 -m pytest tests/test_auto_start_replay_workflow.py -v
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
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import bureau_read  # noqa: E402
import check_death_receipts  # noqa: E402
import check_workflow_watchers  # noqa: E402
import linear_ops  # noqa: E402

import auto_start_replay as replay  # noqa: E402
import test_auto_start_replay as fixture  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "auto-start-replay.yml"
RELPATH = ".github/workflows/auto-start-replay.yml"

NAME = "Auto-start Replay"
SCRIPT = "scripts/auto_start_replay.py"
BODY = "auto-start-replay.md"
#: The read door's three settings, word for word as hygiene.yml's `read` job
#: writes them.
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


def _job(doc: dict) -> tuple[str, dict]:
    jobs = doc.get("jobs") or {}
    assert len(jobs) == 1, f"one job, found {sorted(jobs)}"
    return next(iter(jobs.items()))


def _steps(doc: dict) -> list[dict]:
    return list((_job(doc)[1] or {}).get("steps") or [])


def _replay_steps(doc: dict) -> list[tuple[int, dict]]:
    """Every step whose shell names the replay script, with its index."""
    return [(i, s) for i, s in enumerate(_steps(doc)) if SCRIPT in str(s.get("run") or "")]


# ── the minute field of a cron line (as tests/test_bug_triage_workflow.py) ── #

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

def test_it_is_named_and_runs_on_the_schedule_and_on_a_dispatch():
    doc = _doc()
    assert doc.get("name") == NAME
    on = _on(doc)
    assert set(on) == {"schedule", "workflow_dispatch"}
    crons = [e.get("cron") for e in on["schedule"]]
    assert len(crons) == 1, crons
    # Hourly: one minute, every hour of every day.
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


def test_two_runs_never_overlap():
    doc = _doc()
    group = (doc.get("concurrency") or (_job(doc)[1] or {}).get("concurrency") or {})
    assert group.get("group"), "a concurrency group keeps two runs apart"
    assert group.get("cancel-in-progress") is False


# ── the job ─────────────────────────────────────────────────────────────── #

def test_it_checks_out_main_and_sets_python_up_as_nightly_watch_does():
    steps = _steps(_doc())
    checkout = [s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkout) == 1
    assert (checkout[0].get("with") or {}).get("ref") == "main"
    python = [s for s in steps if s.get("uses") == "./.github/actions/setup-python-cached"]
    assert len(python) == 1, "Python is set up through the fleet's cached action"
    assert python[0].get("name"), "a named caller, or ci_minutes_report cannot attribute it"
    assert (python[0].get("with") or {}).get("requirements", "").split() == ["requirements-dev.txt"]
    index = steps.index
    assert index(checkout[0]) < index(python[0]) < _replay_steps(_doc())[0][0]


def _argv(step: dict, tmp_path: Path) -> list[str]:
    """Run the step's own shell with a stub `python3` that records argv."""
    script = step["run"]
    assert "${{" not in script, "every value reaches the shell through env:"
    bindir = tmp_path / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    record = tmp_path / "argv"
    stub = bindir / "python3"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{record}"\n')
    stub.chmod(0o755)
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "RUNNER_TEMP": str(tmp_path / "temp")}
    subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env, check=True)
    return ["python3", *record.read_text().splitlines()]


def test_it_runs_run_then_post_on_the_same_body_file(tmp_path):
    found = _replay_steps(_doc())
    assert len(found) == 2, f"two steps run the replay, found {len(found)}"
    (_, first), (_, second) = found
    body = str(tmp_path / "temp" / BODY)
    assert _argv(first, tmp_path) == ["python3", SCRIPT, "run", "--out", body]
    assert _argv(second, tmp_path) == ["python3", SCRIPT, "post", "--body", body]


def test_post_carries_no_condition_on_whether_a_body_was_written():
    # `post` posts nothing without a body; a condition here could only ever
    # skip a post that was owed.
    for _, step in _replay_steps(_doc()):
        assert "if" not in step, f"{step.get('name')!r} carries an `if:`"
        assert not step.get("continue-on-error"), step.get("name")


def test_its_permissions_are_exactly_contents_read_and_id_token_write():
    doc = _doc()
    job = _job(doc)[1] or {}
    # Whichever level declares them, the job holds exactly these two.
    granted = job.get("permissions", doc.get("permissions"))
    assert granted == {"contents": "read", "id-token": "write"}


def test_it_is_handed_no_model_credential_and_reads_only_the_linear_key():
    text = WORKFLOW.read_text(encoding="utf-8")
    for name in MODEL_CREDENTIALS:
        assert name not in text, f"{name} is a model credential"
    assert set(re.findall(r"secrets\.([A-Za-z0-9_]+)", text)) == {"LINEAR_API_KEY"}
    assert "secrets: inherit" not in text


def test_the_read_doors_settings_are_job_level_and_no_step_overrides_them():
    doc = _doc()
    job = _job(doc)[1] or {}
    env = job.get("env") or {}
    for name, value in READ_DOOR_ENV.items():
        assert env.get(name) == value, f"job env {name}: {env.get(name)!r}"
    workflow_env = doc.get("env") or {}
    for step in _steps(doc):
        step_env = step.get("env") or {}
        assert not set(step_env) & set(READ_DOOR_ENV), step.get("name")
        assert not set(workflow_env) & set(READ_DOOR_ENV)
    # `post` reads the thread too, so it runs under the same three.
    assert len(_replay_steps(doc)) == 2


# ── the commands, in the job's environment, print no `mode-unset` ───────── #

def _resolve(value: str) -> str:
    """A job env value with no repository variable defined, for the two
    forms this workflow may use: `vars.X || 'lit'` and `vars.X`."""
    expr = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", str(value).strip())
    if not expr:
        return str(value)
    m = re.fullmatch(r"vars\.[A-Z_]+\s*\|\|\s*'([^']*)'", expr.group(1))
    if m:
        return m.group(1)
    if re.fullmatch(r"vars\.[A-Z_]+", expr.group(1)):
        return ""
    if re.fullmatch(r"secrets\.[A-Z_]+", expr.group(1)):
        return "test-key"
    raise AssertionError(f"an env value this test cannot resolve: {value!r}")


@pytest.fixture
def board(monkeypatch, tmp_path):
    b = fixture.base_board()
    monkeypatch.setattr(linear_ops, "gql", b.gql)
    monkeypatch.setattr(linear_ops, "gql_paged", b.gql_paged)
    # The mandates are the console's records, read through the door's
    # `/mandates` whatever `BUREAU_READ` says (DRE-10263): stubbed here.
    monkeypatch.setattr(bureau_read, "mandates", b.door_mandates)
    monkeypatch.setattr(linear_ops, "viewer_id", lambda: b.viewer)
    monkeypatch.setattr(replay, "CONFIG_PATH",
                        str(fixture.write_config(tmp_path / "replay.json")))
    for name in READ_DOOR_ENV:
        monkeypatch.delenv(name, raising=False)
    b.tmp = tmp_path
    return b


@pytest.mark.parametrize("changed", [True, False], ids=["changed", "unchanged"])
def test_the_jobs_commands_in_its_environment_print_no_mode_unset(board, capsys, monkeypatch,
                                                                    tmp_path, changed):
    doc = _doc()
    job = _job(doc)[1] or {}
    job_env = {k: _resolve(v) for k, v in (job.get("env") or {}).items()}
    assert job_env.get("BUREAU_READ") == "off"
    # One runner: both steps see the same RUNNER_TEMP.
    argvs = [_argv(step, tmp_path / "runner") for _, step in _replay_steps(doc)]
    assert argvs[0][-1] == argvs[1][-1]
    for argv in argvs:
        assert argv[:2] == ["python3", SCRIPT]
        Path(argv[-1]).parent.mkdir(parents=True, exist_ok=True)

    def sequence() -> str:
        if not changed:
            for argv in argvs:
                replay.main(argv[2:])
            capsys.readouterr()
            assert len(board.posted()) >= 1
        else:
            board.mandate_note(fixture.DSM, fixture._signed(fixture.DSM),
                               f"2026-12-1{len(board.posted())}T17:30:00.000Z")
        before = len(board.posted())
        for argv in argvs:
            replay.main(argv[2:])
        seen = capsys.readouterr()
        # The changed sequence posts a new result; the unchanged one posts none.
        assert len(board.posted()) == before + (1 if changed else 0)
        return seen.out + seen.err

    for name, value in job_env.items():
        monkeypatch.setenv(name, value)
    assert "reason=mode-unset" not in sequence()
    # Reading the right output: without the setting the same commands say it.
    monkeypatch.delenv("BUREAU_READ")
    assert "reason=mode-unset" in sequence()


# ── the watcher and the receipts check ──────────────────────────────────── #

MEDIC_STUB = WORKFLOWS / "self-medic.yml"


def test_the_medic_watches_it():
    # A red run must reach somebody: the medic classifies it, retries it and
    # files the diagnosis card. An unwatched hourly job fails in silence, and
    # silence is what a healthy unchanged hour looks like too.
    watched = (_on(yaml.safe_load(MEDIC_STUB.read_text(encoding="utf-8")))
               ["workflow_run"]["workflows"])
    assert NAME in watched
    assert NAME not in check_workflow_watchers.NOT_WATCHED
    violations, _stats = check_workflow_watchers.check_dir(WORKFLOWS, "main")
    assert not [v for v in violations if WORKFLOW.name in v]


def test_the_medic_stub_says_why_a_retry_is_safe():
    header = MEDIC_STUB.read_text(encoding="utf-8").split("\nname:", 1)[0]
    found = re.search(r"#\s*Auto-start Replay \(DRE-9953\)(.*?)(?:\n#\s*\n|\Z)", header, re.S)
    assert found, "the medic stub's header has no Auto-start Replay paragraph"
    paragraph = found.group(1)
    for needle in ("Retrying it is safe", "auto-start-replay:", "fingerprint"):
        assert needle in paragraph, needle


def test_no_doc_still_calls_it_unwatched():
    for path in (WORKFLOW, ROOT / "README.md", ROOT / "scripts" / "check_workflow_watchers.py"):
        text = path.read_text(encoding="utf-8")
        assert "NOT WATCHED" not in text, path
        assert "Auto-start Replay (DRE-9953),\nwhose red run is retried" not in text, path
        assert "hourly Auto-start Replay, whose next run is its retry" not in text, path


def test_the_watcher_check_passes_on_the_live_workflows():
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_workflow_watchers.py")],
                          cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_the_receipts_check_sees_no_site_in_this_workflow():
    script = str(ROOT / "scripts" / "check_act_receipts.py")
    listed = subprocess.run([sys.executable, script, "list"], cwd=ROOT,
                            capture_output=True, text=True, timeout=120)
    assert listed.returncode == 0, listed.stderr
    sites = [s["site"] for s in json.loads(listed.stdout)]
    assert any(s.startswith(".github/workflows/") for s in sites), "the list read no workflow"
    assert not [s for s in sites if s.startswith(RELPATH)]
    checked = subprocess.run([sys.executable, script], cwd=ROOT,
                             capture_output=True, text=True, timeout=120)
    assert checked.returncode == 0, checked.stdout + checked.stderr
