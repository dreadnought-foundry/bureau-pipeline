"""The fleet's weekday Linear hour, read by a machine (DRE-10057):
`.github/workflows/fleet-linear-hour.yml`.

`scripts/check_linear_budget.py` reads who spent the fleet's Linear hour. A
person used to run it with a token that reached all three organizations
(DRE-9830, canceled); this workflow runs it once each weekday in the 23:00
UTC hour, over the hour 17:00 to 18:00 UTC, once per owner of
`config/repo-map.json`, each leg on its own read-only App installation token.

Every test reads the LIVE workflow file. The owners step, the window step
and the read step are EXECUTED under bash — the read step with stub `gh` and
`python3` on the PATH — so what is checked is what the runner would run, not
what the YAML looks like it says. The roster is read off the live map, and
the minutes no other workflow may fire on off every other `cron:` line in
`.github/workflows/`, never off a list kept here.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_death_receipts  # noqa: E402
import check_workflow_watchers  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "fleet-linear-hour.yml"
MEDIC_STUB = WORKFLOWS / "self-medic.yml"
NIGHTLY_WATCH = WORKFLOWS / "nightly-watch.yml"
REPO_MAP = ROOT / "config" / "repo-map.json"

NAME = "Fleet Linear Hour"
OWNERS_JOB_NAME = "Read the roster"
WINDOW_STEP = "Compute the window"
MINT = "actions/create-github-app-token"
BUDGET = "scripts/check_linear_budget.py"
APP_SECRETS = {"BUREAU_APP_ID", "BUREAU_APP_PRIVATE_KEY"}
SLUG_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _doc() -> dict:
    return yaml.safe_load(_text())


def _on(doc: dict) -> dict:
    return check_death_receipts.on_block(doc)


def _jobs(doc: dict) -> dict:
    return doc.get("jobs") or {}


def _expression(value) -> str:
    text = " ".join(str(value or "").split())
    m = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", text)
    return m.group(1) if m else text


def _owners_job(doc: dict) -> tuple[str, dict]:
    found = [(j, job) for j, job in _jobs(doc).items()
             if (job or {}).get("name") == OWNERS_JOB_NAME]
    assert len(found) == 1, f"exactly one job named {OWNERS_JOB_NAME!r}"
    return found[0]


def _read_job(doc: dict) -> tuple[str, dict]:
    found = [(j, job) for j, job in _jobs(doc).items()
             if (job or {}).get("name") == "Read ${{ matrix.owner }}"]
    assert len(found) == 1, "exactly one job named 'Read ${{ matrix.owner }}'"
    return found[0]


def _step_using(job: dict, action: str) -> dict:
    found = [s for s in job.get("steps") or []
             if str(s.get("uses", "")).split("@")[0] == action]
    assert len(found) == 1, f"exactly one step using {action}, found {len(found)}"
    return found[0]


def _step_named(job: dict, name: str) -> dict:
    found = [s for s in job.get("steps") or [] if s.get("name") == name]
    assert len(found) == 1, f"exactly one step named {name!r}, found {len(found)}"
    return found[0]


def _budget_step(job: dict) -> dict:
    found = [s for s in job.get("steps") or [] if BUDGET in str(s.get("run", ""))]
    assert len(found) == 1, f"exactly one step running {BUDGET}, found {len(found)}"
    return found[0]


def _live_rows() -> list[dict]:
    """The rows the owners job must output, built here from the live map:
    one per owner, its slugs in the map's order."""
    roster = json.loads(REPO_MAP.read_text(encoding="utf-8"))
    rows: dict[str, list[str]] = {}
    for slug, repo in roster.items():
        rows.setdefault(repo.split("/")[0], []).append(slug)
    return [{"owner": owner, "repos": " ".join(slugs)}
            for owner, slugs in rows.items()]


# ── the minute field of a cron line (as tests/test_bug_triage_workflow.py) ─ #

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


@pytest.mark.parametrize("field,expected", [
    ("*/15", {0, 15, 30, 45}),
    ("4-59/10", {4, 14, 24, 34, 44, 54}),
    ("4,19,34,49", {4, 19, 34, 49}),
    ("12,42", {12, 42}),
    ("52", {52}),
    ("1-3", {1, 2, 3}),
    ("5/20", {5, 25, 45}),
    ("*", set(range(60))),
])
def test_the_minute_reader_expands_every_cron_form(field, expected):
    assert minutes(field) == expected


def _cron_lines(path: Path) -> list[str]:
    """Every `cron:` value in a workflow file, read off the text so a file
    whose YAML another guard owns is still read — a commented-out one too
    (release-train.yml parks its schedule that way), so a schedule switched
    back on cannot land on this workflow's minute unseen."""
    return re.findall(
        r"""^\s*(?:#\s*)?-?\s*cron:\s*["']?([^"'#\n]+?)["']?\s*(?:#.*)?$""",
        path.read_text(encoding="utf-8"), flags=re.M)


def _workflow_files() -> list[Path]:
    """Every workflow file, `.yml` and `.yaml` alike: GitHub runs both."""
    return sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])


def test_the_cron_reader_sees_a_commented_cron_line(tmp_path):
    path = tmp_path / "parked.yml"
    path.write_text('on:\n#  schedule:\n#    - cron: "0 13 * * *"\n'
                    '  schedule:\n    - cron: "4-59/10 * * * *"  # live\n')
    assert _cron_lines(path) == ["0 13 * * *", "4-59/10 * * * *"]


def _cron() -> str:
    lines = _cron_lines(WORKFLOW)
    assert len(lines) == 1, f"exactly one cron: line in {WORKFLOW.name}, found {lines}"
    return lines[0]


# ── the trigger ─────────────────────────────────────────────────────────── #

def test_it_is_named_and_runs_on_the_schedule_and_on_a_dispatch():
    doc = _doc()
    assert doc["name"] == NAME
    on = _on(doc)
    assert set(on) == {"schedule", "workflow_dispatch"}
    assert [e.get("cron") for e in on["schedule"]] == [_cron()]


def test_the_one_cron_line_is_a_weekday_in_the_23_utc_hour_on_one_minute():
    fields = _cron().split()
    assert len(fields) == 5, fields
    minute, hour, dom, month, dow = fields
    assert re.fullmatch(r"\d{1,2}", minute) and 0 <= int(minute) <= 59, minute
    assert hour == "23"
    assert (dom, month) == ("*", "*")
    assert dow == "1-5"


def test_no_other_workflow_fires_on_its_minute():
    mine = minutes(_cron().split()[0])
    others = [p for p in _workflow_files() if p != WORKFLOW]
    read = 0
    clashes = []
    for path in others:
        for cron in _cron_lines(path):
            read += 1
            hit = minutes(cron.split()[0]) & mine
            if hit:
                clashes.append(f"{path.name}: {cron!r} fires on {sorted(hit)}")
    # A reader pointed at nothing would pass vacuously.
    assert read >= 10, f"only {read} cron lines read in {WORKFLOWS}"
    assert not clashes, clashes


def test_a_dispatch_takes_one_optional_end_input():
    inputs = _on(_doc())["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"end"}
    assert inputs["end"].get("required") is False


# ── read-only ──────────────────────────────────────────────────────────── #

def _permission_blocks(doc: dict):
    yield "workflow", doc.get("permissions")
    for job_id, job in _jobs(doc).items():
        if "permissions" in (job or {}):
            yield job_id, job["permissions"]


def test_the_workflow_grants_contents_read_and_nothing_else():
    assert _doc()["permissions"] == {"contents": "read"}


def test_no_permissions_block_grants_a_write():
    for where, block in _permission_blocks(_doc()):
        if isinstance(block, str):
            assert block in ("read-all", "{}"), (where, block)
            continue
        writes = {k: v for k, v in (block or {}).items() if v != "read" and v != "none"}
        assert not writes, (where, writes)


def test_only_the_two_app_secrets_are_referenced():
    used = set(re.findall(r"secrets\.([A-Za-z0-9_]+)", _text()))
    assert used == APP_SECRETS, used


def test_the_app_secrets_are_used_on_the_mint_step_only():
    doc = _doc()
    for job_id, job in _jobs(doc).items():
        for step in (job or {}).get("steps") or []:
            if str(step.get("uses", "")).split("@")[0] == MINT:
                continue
            assert "secrets." not in yaml.safe_dump(step), (job_id, step.get("name"))
        assert "secrets." not in yaml.safe_dump(
            {k: v for k, v in (job or {}).items() if k != "steps"}), job_id


def test_runs_never_overlap_and_never_cancel():
    assert _doc()["concurrency"] == {"group": "fleet-linear-hour",
                                     "cancel-in-progress": False}


def test_nothing_writes_to_github_or_linear():
    text = _text()
    assert "LINEAR_API_KEY" not in text
    assert not re.search(r"gh\s+(pr|issue|release|workflow)\b", text)
    assert not re.search(r"gh\s+api\b(?![^\n]*\brate_limit\b)", text)
    assert not re.search(r"git\s+(push|commit)\b", text)
    assert "linear_ops.py" not in text


# ── the roster ──────────────────────────────────────────────────────────── #

def _run_owners_step(tmp_path: Path) -> list[dict]:
    _job_id, job = _owners_job(_doc())
    outputs = job.get("outputs") or {}
    m = re.fullmatch(r"steps\.([A-Za-z0-9_-]+)\.outputs\.owners",
                     _expression(outputs.get("owners")))
    assert m, outputs
    step = [s for s in job["steps"] if s.get("id") == m.group(1)]
    assert len(step) == 1, m.group(1)
    out = tmp_path / "owners-output"
    out.write_text("")
    env = {**os.environ, "GITHUB_OUTPUT": str(out)}
    env.update({k: str(v) for k, v in (step[0].get("env") or {}).items()})
    p = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step[0]["run"]],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    lines = [ln for ln in out.read_text().splitlines() if ln.startswith("owners=")]
    assert len(lines) == 1, out.read_text()
    return json.loads(lines[0].removeprefix("owners="))


def test_the_owners_job_outputs_one_row_per_owner_from_the_live_map(tmp_path):
    rows = _run_owners_step(tmp_path)
    expected = _live_rows()
    assert sorted(rows, key=lambda r: r["owner"]) == sorted(expected, key=lambda r: r["owner"])
    # More than one owner: a matrix of one would hide a per-owner mistake.
    assert len(rows) >= 2


def test_the_owners_job_reads_the_map_and_no_list_of_its_own():
    _job_id, job = _owners_job(_doc())
    script = "\n".join(str(s.get("run", "")) for s in job["steps"])
    assert "config/repo-map.json" in script
    for owner in {r["owner"] for r in _live_rows()}:
        assert owner not in script, f"{owner} is typed into the owners job"


def test_the_read_job_is_a_matrix_over_the_rows_with_fail_fast_off():
    doc = _doc()
    owners_id, _ = _owners_job(doc)
    _job_id, job = _read_job(doc)
    needs = job.get("needs")
    assert owners_id in ([needs] if isinstance(needs, str) else needs)
    strategy = job["strategy"]
    assert strategy["fail-fast"] is False
    assert _expression(strategy["matrix"]["include"]) == \
        f"fromJSON(needs.{owners_id}.outputs.owners)"
    assert job["timeout-minutes"] == 30


# ── the mint ────────────────────────────────────────────────────────────── #

def test_the_mint_is_per_owner_read_only_and_lets_the_check_run():
    # `continue-on-error` so a refused mint still runs the check and prints
    # that owner's UNKNOWN tables; the read step then fails the leg
    # (test_a_failed_mint_prints_the_tables_and_fails_the_leg).
    _job_id, job = _read_job(_doc())
    step = _step_using(job, MINT)
    w = step["with"]
    assert _expression(w["owner"]) == "matrix.owner"
    assert w["permission-actions"] == "read"
    assert step["continue-on-error"] is True
    assert _expression(w["app-id"]) == "secrets.BUREAU_APP_ID"
    assert _expression(w["private-key"]) == "secrets.BUREAU_APP_PRIVATE_KEY"


def test_the_mint_is_pinned_where_nightly_watch_pins_it():
    _job_id, job = _read_job(_doc())
    mine = _step_using(job, MINT)["uses"]
    watch = yaml.safe_load(NIGHTLY_WATCH.read_text(encoding="utf-8"))
    theirs = [s["uses"] for j in watch["jobs"].values() for s in j.get("steps") or []
              if str(s.get("uses", "")).split("@")[0] == MINT]
    assert theirs and mine == theirs[0]


# ── the window ──────────────────────────────────────────────────────────── #

def _run_window(tmp_path: Path, **env_over) -> str:
    _job_id, job = _owners_job(_doc())
    step = _step_named(job, WINDOW_STEP)
    out = tmp_path / "window-output"
    out.write_text("")
    env = {k: v for k, v in os.environ.items() if k not in ("NOW", "END_INPUT")}
    env["GITHUB_OUTPUT"] = str(out)
    env.update(env_over)
    p = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step["run"]],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    ends = [ln.removeprefix("end=") for ln in out.read_text().splitlines()
            if ln.startswith("end=")]
    assert len(ends) == 1, out.read_text()
    return ends[0]


def test_the_window_ends_five_hours_before_the_runs_hour(tmp_path):
    assert _run_window(tmp_path, NOW="2026-12-09T23:52:00Z") == "2026-12-09T18:00:00Z"


def test_the_window_is_the_same_anywhere_in_the_runs_hour(tmp_path):
    assert _run_window(tmp_path, NOW="2026-12-09T23:07:00Z") == "2026-12-09T18:00:00Z"


def test_a_dispatched_end_is_read_unchanged(tmp_path):
    assert _run_window(tmp_path, NOW="2026-12-09T23:52:00Z",
                       END_INPUT="2026-12-08T18:00:00Z") == "2026-12-08T18:00:00Z"


def _end_for(now: datetime) -> str:
    top = now.replace(minute=0, second=0, microsecond=0)
    return (top - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_with_no_now_the_window_reads_the_real_clock(tmp_path):
    # The only way the step runs in production: no NOW, no END_INPUT. The
    # clock is read on both sides of the run, so an hour turning over while
    # it runs is one of the two, never a flake.
    before = datetime.now(timezone.utc)
    end = _run_window(tmp_path)
    after = datetime.now(timezone.utc)
    assert end in {_end_for(before), _end_for(after)}, (end, before, after)


def test_the_window_reads_the_input_from_env_and_the_clock_with_date_u():
    _job_id, job = _owners_job(_doc())
    step = _step_named(job, WINDOW_STEP)
    assert _expression(step["env"]["END_INPUT"]) == "inputs.end"
    assert "${{" not in step["run"]
    assert "date -u" in step["run"]


def test_the_owners_job_outputs_the_end():
    _job_id, job = _owners_job(_doc())
    step = _step_named(job, WINDOW_STEP)
    assert _expression(job["outputs"]["end"]) == f"steps.{step['id']}.outputs.end"


def test_every_read_leg_takes_end_from_the_owners_job():
    doc = _doc()
    owners_id, _ = _owners_job(doc)
    _job_id, job = _read_job(doc)
    step = _budget_step(job)
    assert _expression(step["env"]["END"]) == f"needs.{owners_id}.outputs.end"


# ── the read step ───────────────────────────────────────────────────────── #

def test_the_read_step_takes_every_value_from_env():
    _job_id, job = _read_job(_doc())
    step = _budget_step(job)
    assert "${{" not in step["run"]
    env = step["env"]
    assert _expression(env["GH_TOKEN"]) == "steps.app.outputs.token"
    assert _step_using(job, MINT).get("id") == "app"
    assert _expression(env["OWNER"]) == "matrix.owner"
    assert _expression(env["REPOS"]) == "matrix.repos"


def _stub_bin(tmp_path: Path, *, gh_ok: bool, budget_rc: int) -> Path:
    """A `gh` and a `python3` that log their argv in order to one file."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    gh = bin_dir / "gh"
    if gh_ok:
        gh.write_text(
            "#!/bin/bash\n"
            f'echo "gh $*" >> "{log}"\n'
            'echo "limit=5000 remaining=4321 reset=2026-12-09T23:59:00Z"\n')
    else:
        gh.write_text(
            "#!/bin/bash\n"
            f'echo "gh $*" >> "{log}"\n'
            'echo "HTTP 401: Bad credentials" >&2\nexit 1\n')
    py = bin_dir / "python3"
    py.write_text(
        "#!/bin/bash\n"
        f'printf "python3" >> "{log}"\n'
        f'for a in "$@"; do printf " [%s]" "$a" >> "{log}"; done\n'
        f'echo >> "{log}"\n'
        'echo "BUDGET TABLES"\n'
        f"exit {budget_rc}\n")
    gh.chmod(0o755)
    py.chmod(0o755)
    return bin_dir


def _run_read_step(tmp_path: Path, *, gh_ok=True, budget_rc=0, token="tok",
                   row=None):
    _job_id, job = _read_job(_doc())
    step = _budget_step(job)
    row = row or _live_rows()[0]
    bin_dir = _stub_bin(tmp_path, gh_ok=gh_ok, budget_rc=budget_rc)
    env = {**os.environ,
           "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
           "GH_TOKEN": token, "OWNER": row["owner"], "REPOS": row["repos"],
           "END": "2026-12-09T18:00:00Z"}
    p = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step["run"]],
                       cwd=tmp_path, env=env, capture_output=True, text=True,
                       timeout=60)
    calls = (tmp_path / "calls.log").read_text().splitlines()
    return p, calls, row


def test_the_read_step_runs_the_budget_check_with_one_repo_per_slug(tmp_path):
    for row in _live_rows():
        sub = tmp_path / row["owner"]
        sub.mkdir()
        p, calls, _ = _run_read_step(sub, row=row)
        assert p.returncode == 0, p.stderr
        runs = [c for c in calls if c.startswith("python3")]
        assert len(runs) == 1, calls
        expected = ["python3", BUDGET, "--hours", "1", "--end", "2026-12-09T18:00:00Z",
                    "--by-caller", "--deadline", "1500"]
        for slug in row["repos"].split():
            expected += ["--repo", slug]
        assert runs[0] == "python3 " + " ".join(f"[{a}]" for a in expected[1:])


def test_the_rate_limit_is_printed_before_and_after_the_check(tmp_path):
    p, calls, row = _run_read_step(tmp_path)
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    before = [i for i, ln in enumerate(lines) if ln.startswith("rate limit before:")]
    after = [i for i, ln in enumerate(lines) if ln.startswith("rate limit after:")]
    tables = lines.index("BUDGET TABLES")
    assert len(before) == 1 and len(after) == 1, lines
    assert before[0] < tables < after[0]
    assert lines[before[0]] == ("rate limit before: limit=5000 remaining=4321 "
                                "reset=2026-12-09T23:59:00Z")
    assert lines[after[0]].startswith("rate limit after: limit=5000 ")
    # Each read is `gh api rate_limit`, on the leg's token, around the check.
    order = [c.split()[0] for c in calls]
    assert order == ["gh", "python3", "gh"], calls
    assert all(c.startswith("gh api rate_limit") for c in calls if c.startswith("gh"))
    # One plain line naming the owner, the slugs and the window, first.
    named = [ln for ln in lines[:before[0] + 1]
             if row["owner"] in ln and row["repos"] in ln and "2026-12-09T18:00:00Z" in ln]
    assert named, lines


def test_a_failed_rate_limit_read_prints_unknown_and_does_not_fail(tmp_path):
    p, _calls, _ = _run_read_step(tmp_path, gh_ok=False)
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    for word in ("before", "after"):
        line = [ln for ln in lines if ln.startswith(f"rate limit {word}:")]
        assert len(line) == 1, lines
        assert "UNKNOWN" in line[0]
        assert not re.search(r"\d{3,}", line[0]), line[0]


def test_a_failed_mint_prints_the_tables_and_fails_the_leg(tmp_path):
    # A leg whose token was never minted read nothing: its tables say
    # UNKNOWN, and its conclusion must say so too (standards/console-honesty.md
    # rule 1) — a green leg there is what the medic and the Actions list read.
    p, calls, row = _run_read_step(tmp_path, gh_ok=False, token="")
    assert p.returncode != 0, p.stdout
    assert any(c.startswith("python3") for c in calls), calls
    lines = p.stdout.splitlines()
    assert "BUDGET TABLES" in lines
    assert any(ln.startswith("rate limit after:") for ln in lines), lines
    errors = [ln for ln in lines if ln.startswith("::error::")]
    assert len(errors) == 1, lines
    assert row["owner"] in errors[0] and "token" in errors[0], errors


def test_a_failed_mint_and_a_failed_check_keep_the_checks_exit(tmp_path):
    p, _calls, _ = _run_read_step(tmp_path, gh_ok=False, token="", budget_rc=2)
    assert p.returncode == 2, p.stdout


def test_a_minted_token_and_a_clean_check_are_green(tmp_path):
    p, _calls, _ = _run_read_step(tmp_path, token="tok", budget_rc=0)
    assert p.returncode == 0, p.stderr
    assert not [ln for ln in p.stdout.splitlines() if ln.startswith("::error::")]


def test_the_leg_is_red_only_on_a_non_zero_exit_and_still_prints_after(tmp_path):
    p, _calls, _ = _run_read_step(tmp_path, budget_rc=2)
    assert p.returncode == 2
    assert any(ln.startswith("rate limit after:") for ln in p.stdout.splitlines())


def test_the_rate_limit_read_formats_the_reset_as_iso_utc():
    _job_id, job = _read_job(_doc())
    run = _budget_step(job)["run"]
    assert "gh api rate_limit" in run
    assert "todate" in run


def test_the_leg_checks_out_the_runs_own_commit():
    _job_id, job = _read_job(_doc())
    checkout = _step_using(job, "actions/checkout")
    assert _expression((checkout.get("with") or {}).get("ref")) == "github.sha"


# ── the premortem ───────────────────────────────────────────────────────── #

def _header() -> str:
    lines = []
    for line in _text().splitlines():
        if not line.startswith("#"):
            break
        lines.append(line)
    return "\n".join(lines)


def test_the_header_carries_the_premortem_q1_to_q6():
    header = _header()
    assert "standards/vendor-boundaries.md" in header
    for q in ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6"):
        assert re.search(rf"^#\s+{q}\b", header, flags=re.M), q


def test_q6_names_the_bucket_the_worst_hour_and_the_estimate():
    header = _header()
    q6 = header[header.index("Q6"):]
    for needle in ("BUREAU_APP_ID", "installation", "2026-12-01", "600",
                   "per run", "5,000"):
        assert needle in q6, needle
    assert re.search(r"\d,\d{3} requests", q6), "the request estimate"


# ── watched ─────────────────────────────────────────────────────────────── #

def test_the_medic_watches_it():
    watched = (_on(yaml.safe_load(MEDIC_STUB.read_text(encoding="utf-8")))
               ["workflow_run"]["workflows"])
    assert NAME in watched
    violations, _stats = check_workflow_watchers.check_dir(WORKFLOWS, "main")
    assert not [v for v in violations if WORKFLOW.name in v]


def test_the_medic_stub_says_why_a_retry_is_safe():
    header = MEDIC_STUB.read_text(encoding="utf-8").split("\nname:", 1)[0]
    assert re.search(r"#\s*Fleet Linear Hour \(DRE-10057\)", header)
