"""RED-first: the automatic epic start's switch (DRE-10074), live on the CEO's
go (DRE-10077).

The switch is a committed file, `config/auto-start.json`, not a row of
`config/switches.json`: the CEO's approval gate runs in every repository's
plan run, and a repository variable is its own repository's. Its one reader
is `scripts/auto_start_switch.py`:

  * `load(path=None)` reads and validates the file, raising `ValueError` on a
    file not in its shape — above all on an `arms` other than `never`.
  * `live(path=None)` is true only when `load` answers `live` true; a file it
    cannot read or that `load` refuses reads as off, with one stderr line.
  * `gate(path=None)` is None while off, with no admission read; live, it is
    `(has_room, line)` off `admission`.
  * `python3 scripts/auto_start_switch.py show` prints the one line.

The switch never arms itself: the sweep's arm (`switch_reason._arm_pass`,
DRE-9720) reads only `config/switches.json`, so clean shadow runs leave it off.

The committed declaration is live since DRE-10077: the CEO's go is DRE-9943's
move from Green Light to In Progress at 2026-12-09 19:10 PT, which he
confirmed with a signed console answer of "go" on DRE-10077. Tests that need
an off declaration write one (`_write(tmp_path, **OFF)`).

Nothing here reaches Linear or GitHub.

Run: cd bureau-pipeline && python3 -m pytest tests/test_auto_start_switch.py -v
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import admission  # noqa: E402
import auto_start_switch  # noqa: E402
import switch_reason  # noqa: E402

DECLARATION = ROOT / "config" / "auto-start.json"

ARMS_WHY = (
    "This switch does not arm itself. No count of clean shadow runs turns it on: "
    "the sweep's arm (DRE-9720, switch_reason.py arm) reads only "
    "config/switches.json, and this file is not a row there. The CEO switches it "
    "on after reading the replay of his past approvals posted on DRE-9938, beside "
    "the sweep's shadow lines.")

UNREADABLE = "auto-start-switch: unreadable — "


@pytest.fixture(autouse=True)
def _the_committed_declaration(monkeypatch):
    """`tests/conftest.py` points every other suite at an off copy (DRE-10077);
    this one is about the committed file, so it reads the committed file."""
    monkeypatch.setattr(auto_start_switch, "SWITCH_PATH", str(DECLARATION))


def _committed() -> dict:
    return json.loads(DECLARATION.read_text(encoding="utf-8"))


def _write(tmp_path, **changes) -> Path:
    doc = {**_committed(), **changes}
    path = tmp_path / "auto-start.json"
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return path


LIVE = {"live": True, "decided": "2026-12-20 09:15 PT",
        "decided_by": "the CEO", "why": "The replay on DRE-9938 read right."}
OFF = {"live": False, "decided": None, "decided_by": None, "why": None}

#: The CEO's go, as DRE-10077 recorded it: the PT time of DRE-9943's oldest move
#: from Green Light to In Progress (2026-12-10T03:10:07Z).
GO_DECIDED = "2026-12-09 19:10 PT"
README = (
    "The automatic epic start's switch (epic DRE-9943). Read only through "
    "scripts/auto_start_switch.py. While live is false the sweep prints the start's "
    "shadow lines and moves nothing, and the CEO's approvals are answered by the epic "
    "cap alone. Live, the sweep starts an epic waiting in Green Light with no press "
    "when all five conditions hold, and the admission limit also governs the CEO's "
    "own approvals. A committed file, not a repository variable: the approval gate "
    "runs in every repository's plan run, and a variable is its own repository's.")


# --------------------------------------------------------------------------- #
# the committed declaration                                                    #
# --------------------------------------------------------------------------- #

def test_the_committed_declaration_is_live_on_the_ceos_go_and_never_arms():
    doc = _committed()
    assert list(doc) == ["_readme", "live", "arms", "arms_why",
                         "decided", "decided_by", "why"]
    assert doc["live"] is True
    assert doc["decided"] == GO_DECIDED
    assert doc["decided_by"] == "the CEO"
    assert "DRE-9938" in doc["why"] and "DRE-9943" in doc["why"]
    assert re.search(r"\bgo\b", doc["why"]), doc["why"]
    # unchanged by the go: the switch still never arms itself
    assert doc["arms"] == "never"
    assert doc["arms_why"] == ARMS_WHY
    assert doc["_readme"] == README


def test_load_reads_the_committed_declaration_as_live():
    switch = auto_start_switch.load()
    assert switch.live is True
    assert switch.arms == "never"
    assert switch.arms_why == ARMS_WHY
    assert (switch.decided, switch.decided_by) == (GO_DECIDED, "the CEO")


def test_the_path_resolves_off_the_scripts_own_directory():
    assert Path(auto_start_switch.SWITCH_PATH) == DECLARATION


def test_a_copy_of_the_conftest_run_outside_the_repo_still_runs_a_test(tmp_path):
    """`tests/test_no_live_linear_key.py` and `tests/test_conftest_no_live_aws.py`
    copy `tests/conftest.py` into a directory with no `scripts/` beside it and run
    a child pytest there. The conftest's switch helper must leave that child
    alone rather than fail every test at setup over a reader it cannot find."""
    (tmp_path / "conftest.py").write_text(
        (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8"), encoding="utf-8")
    probe = tmp_path / "test_probe.py"
    probe.write_text("def test_probe():\n    assert True\n", encoding="utf-8")
    assert not (tmp_path.parent / "scripts").exists()
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(probe)],
        cwd=tmp_path, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


def test_load_reads_a_live_declaration(tmp_path):
    switch = auto_start_switch.load(str(_write(tmp_path, **LIVE)))
    assert switch.live is True
    assert switch.decided == "2026-12-20 09:15 PT"
    assert switch.decided_by == "the CEO"


# --------------------------------------------------------------------------- #
# load refuses                                                                 #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("arms", ["after 5 clean runs", "", None, 5, "Never"])
def test_load_refuses_an_arms_other_than_never(tmp_path, arms):
    with pytest.raises(ValueError, match="arms"):
        auto_start_switch.load(str(_write(tmp_path, arms=arms)))


def test_load_refuses_a_missing_arms(tmp_path):
    doc = _committed()
    del doc["arms"]
    path = tmp_path / "auto-start.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="arms"):
        auto_start_switch.load(str(path))


@pytest.mark.parametrize("arms_why", ["", "   ", None, 3])
def test_load_refuses_an_empty_arms_why(tmp_path, arms_why):
    with pytest.raises(ValueError, match="arms_why"):
        auto_start_switch.load(str(_write(tmp_path, arms_why=arms_why)))


@pytest.mark.parametrize("live", ["true", "false", 1, 0, None])
def test_load_refuses_a_live_that_is_not_a_bool(tmp_path, live):
    with pytest.raises(ValueError, match="live"):
        auto_start_switch.load(str(_write(tmp_path, live=live)))


@pytest.mark.parametrize("decided", [None, "", "2026-12-20", "2026-12-20 09:15",
                                     "2026-12-20 9:15 PT", "2026-12-20T09:15 PT"])
def test_load_refuses_live_with_a_missing_or_malformed_decided(tmp_path, decided):
    with pytest.raises(ValueError, match="decided"):
        auto_start_switch.load(str(_write(tmp_path, **{**LIVE, "decided": decided})))


@pytest.mark.parametrize("decided_by", [None, "", "  "])
def test_load_refuses_live_with_an_empty_decided_by(tmp_path, decided_by):
    with pytest.raises(ValueError, match="decided_by"):
        auto_start_switch.load(str(_write(tmp_path, **{**LIVE, "decided_by": decided_by})))


@pytest.mark.parametrize("why", [None, "", "  "])
def test_load_refuses_live_with_an_empty_why(tmp_path, why):
    with pytest.raises(ValueError, match="why"):
        auto_start_switch.load(str(_write(tmp_path, **{**LIVE, "why": why})))


def test_load_refuses_a_file_that_is_not_an_object(tmp_path):
    path = tmp_path / "auto-start.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        auto_start_switch.load(str(path))


# --------------------------------------------------------------------------- #
# live                                                                         #
# --------------------------------------------------------------------------- #

def test_live_is_true_over_the_committed_declaration(capsys):
    assert auto_start_switch.live() is True
    assert capsys.readouterr().err == ""


def test_live_is_false_over_an_off_declaration(tmp_path, capsys):
    assert auto_start_switch.live(str(_write(tmp_path, **OFF))) is False
    assert capsys.readouterr().err == ""


def test_live_is_true_over_a_live_declaration(tmp_path, capsys):
    assert auto_start_switch.live(str(_write(tmp_path, **LIVE))) is True
    assert capsys.readouterr().err == ""


def _unreadable_lines(capsys):
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1, lines
    assert lines[0].startswith(UNREADABLE)
    assert lines[0].endswith("; read as off")
    return lines[0]


def test_live_reads_a_missing_file_as_off(tmp_path, capsys):
    assert auto_start_switch.live(str(tmp_path / "nope.json")) is False
    _unreadable_lines(capsys)


def test_live_reads_a_file_that_is_not_json_as_off(tmp_path, capsys):
    path = tmp_path / "auto-start.json"
    path.write_text("{ live: true", encoding="utf-8")
    assert auto_start_switch.live(str(path)) is False
    _unreadable_lines(capsys)


def test_live_reads_a_refused_file_as_off_even_when_it_says_live(tmp_path, capsys):
    path = _write(tmp_path, **{**LIVE, "arms": "after 5 clean runs"})
    assert auto_start_switch.live(str(path)) is False
    assert "arms" in _unreadable_lines(capsys)


# --------------------------------------------------------------------------- #
# gate                                                                         #
# --------------------------------------------------------------------------- #

def _card(ident, labels=()):
    return {"identifier": ident, "title": f"build {ident}", "state": {"name": "Queued"},
            "labels": {"nodes": [{"name": n} for n in labels]}, "parent": None,
            "children": {"nodes": []}}


def _person_steps(n):
    return [_card(f"DRE-{i}", labels=("operator-step",)) for i in range(1, n + 1)]


@pytest.fixture
def faked_admission(monkeypatch):
    state = {"records": [], "cap": 3, "reads": 0}

    def read():
        state["reads"] += 1
        return list(state["records"])

    monkeypatch.setattr(admission, "read", read)
    monkeypatch.setattr(admission, "load", lambda path=None: {"cap": state["cap"]})
    return state


def test_gate_is_none_while_off_and_reads_no_admission(tmp_path, monkeypatch):
    def boom():
        raise AssertionError("gate read admission while the switch is off")

    monkeypatch.setattr(admission, "read", boom)
    monkeypatch.setattr(admission, "load", lambda path=None: boom())
    assert auto_start_switch.gate(str(_write(tmp_path, **OFF))) is None


def test_gate_reads_admission_over_the_committed_declaration(faked_admission):
    faked_admission["records"] = _person_steps(1)
    got = auto_start_switch.gate()
    assert got == (True, admission.line(admission.count(_person_steps(1)), 3))
    assert faked_admission["reads"] == 1


def test_gate_is_none_over_an_unreadable_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(admission, "read", lambda: (_ for _ in ()).throw(
        AssertionError("read while off")))
    assert auto_start_switch.gate(str(tmp_path / "nope.json")) is None
    _unreadable_lines(capsys)


def test_gate_live_below_the_cap_has_room(tmp_path, faked_admission):
    faked_admission["records"] = _person_steps(2)
    got = auto_start_switch.gate(str(_write(tmp_path, **LIVE)))
    counted = admission.count(_person_steps(2))
    assert counted.total == 2
    assert got == (True, admission.line(counted, 3))
    assert faked_admission["reads"] == 1


def test_gate_live_at_the_cap_has_no_room(tmp_path, faked_admission):
    faked_admission["records"] = _person_steps(3)
    got = auto_start_switch.gate(str(_write(tmp_path, **LIVE)))
    counted = admission.count(_person_steps(3))
    assert counted.total == 3
    assert got == (False, admission.line(counted, 3))
    assert got[1].endswith("no room")


def test_gate_live_raises_a_failed_read_to_the_caller(tmp_path, monkeypatch):
    def broken():
        raise RuntimeError("the board could not be read")

    monkeypatch.setattr(admission, "read", broken)
    monkeypatch.setattr(admission, "load", lambda path=None: {"cap": 3})
    with pytest.raises(RuntimeError, match="board"):
        auto_start_switch.gate(str(_write(tmp_path, **LIVE)))


def test_admission_is_imported_inside_gate_never_at_module_level():
    source = (ROOT / "scripts" / "auto_start_switch.py").read_text(encoding="utf-8")
    top = [l for l in source.splitlines()
           if l.startswith(("import ", "from ")) and "admission" in l]
    assert top == []
    assert "    import admission" in source


# --------------------------------------------------------------------------- #
# the arm never turns it on                                                    #
# --------------------------------------------------------------------------- #

class _Done:
    def __init__(self, code=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


SHADOW_LOG = (
    "sweep\tStart epics\t2026-12-01T00:00:00Z shadow-run: AUTO_START_LIVE clean would-write=1\n"
    "sweep\tStart epics\t2026-12-01T00:00:00Z auto-start: shadow — 3 in Green Light, "
    "1 would start, 0 queued, 2 left for the CEO; moved 0\n")


class _CleanGh:
    """Every run list answers ten successful runs; every log is clean."""

    def __init__(self):
        self.calls = []

    def __call__(self, args, token):
        args = list(args)
        self.calls.append(args)
        if args[:2] == ["variable", "get"]:
            return _Done(1, err=f"variable {args[2]} was not found\n")
        if args[:2] == ["variable", "set"]:
            return _Done()
        if args[:1] == ["api"]:
            return _Done(out="main\n")
        if args[:2] == ["run", "list"]:
            stamp = datetime(2026, 12, 1, tzinfo=timezone.utc)
            return _Done(out=json.dumps([
                {"databaseId": 1000 + i, "conclusion": "success",
                 "createdAt": (stamp - timedelta(hours=i)).isoformat()}
                for i in range(10)]))
        if args[:2] == ["run", "view"]:
            return _Done(out=SHADOW_LOG)
        raise AssertionError(f"unexpected gh call {args}")


def test_clean_shadow_runs_leave_the_switch_off(tmp_path, monkeypatch, capsys):
    import operator_do  # noqa: PLC0415

    monkeypatch.setattr(operator_do, "grants",
                        lambda repos: {r: {"actions_variables": "write"} for r in repos})
    # An off declaration, the state the arm would have to turn on: the
    # committed file is live since DRE-10077, so the test writes the off one.
    copy = _write(tmp_path, **OFF)
    before = copy.read_bytes()
    assert json.loads(before)["live"] is False

    gh = _CleanGh()
    env = {"GITHUB_ACTIONS": "true", "REPO": "dreadnought-foundry/bureau-pipeline",
           "GH_TOKEN": "app", "GH_RUNS_TOKEN": "runs"}
    assert switch_reason._arm_pass(env, lambda *a, **k: {}, root=str(ROOT), gh=gh) == 0
    out = capsys.readouterr().out
    assert "switch-arm:" in out  # the arm did walk the real catalog's rows
    assert any(c[:2] == ["run", "view"] for c in gh.calls)  # and read the clean logs

    assert copy.read_bytes() == before
    assert auto_start_switch.live(str(copy)) is False
    assert [c for c in gh.calls
            if c[:2] == ["variable", "set"] and any("AUTO_START" in a for a in c)] == []


def test_no_switches_row_names_auto_start_and_the_check_passes():
    rows = switch_reason.load()["switches"]
    assert [r for r in rows if "AUTO_START" in json.dumps(r)] == []
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "switch_reason.py"), "check"],
                          capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr


# --------------------------------------------------------------------------- #
# show                                                                         #
# --------------------------------------------------------------------------- #

def _show(*argv):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "auto_start_switch.py"),
                           "show", *argv], capture_output=True, text=True, timeout=60)


def test_show_over_the_committed_file_prints_live_since_the_ceos_go():
    done = _show()
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        f"auto-start-switch: live since {GO_DECIDED} (the CEO) — arms never\n")


def test_show_line_while_off(tmp_path):
    switch = auto_start_switch.load(str(_write(tmp_path, **OFF)))
    assert auto_start_switch.show_line(switch) == "auto-start-switch: off — arms never"


def test_show_line_once_live(tmp_path):
    switch = auto_start_switch.load(str(_write(tmp_path, **LIVE)))
    assert auto_start_switch.show_line(switch) == (
        "auto-start-switch: live since 2026-12-20 09:15 PT (the CEO) — arms never")
