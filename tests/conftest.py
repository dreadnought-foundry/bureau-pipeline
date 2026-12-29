"""Test isolation for the sweep's per-sweep board snapshot (DRE-2929).

`reconcile` reads the whole swept board once per sweep and serves all four
callers from that one read. In production the snapshot's lifetime is a sweep —
`main()` drops it on entry and the process ends when the sweep does. In a test
run there is one process and hundreds of sweeps, so a snapshot left behind by
one test is a board another test never asked for and cannot see it got.

Reset before AND after each test, and only if `reconcile` was actually
imported: this file must not pull the module (and its environment
requirements) into a test session that has no use for it.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

import pytest

# The merge gate's branch cleanup waits a few seconds between its reads in
# production (DRE-10780, scripts/branch_cleanup.py). Every suite that drives
# scripts/evaluate_and_merge.sh to a merge reaches it, and most of their stub
# `gh`s answer its listing with something that is not one, so each such run
# would wait out every read. The suites inherit `os.environ`, so one default
# here makes those waits zero; a test that sets its own value keeps it.
os.environ.setdefault("BRANCH_CLEANUP_WAIT_SECONDS", "0")


def pytest_sessionstart(session) -> None:
    """Mark a build or fix session's own test run (DRE-9821).

    The session's `BUREAU_READ_LINES_FILE` (DRE-9168) is still set when it
    runs `pytest`, so every read line a test prints is copied to the file the
    job log prints as the session's own reads. Set `BUREAU_READ_TEST_RUN` to
    that same path, in `os.environ`, so every test and every subprocess a
    test starts inherits it, and `bureau_read.copy_to_lines_file` ends each
    line copied to exactly that path ` origin=test-run` —
    `check_linear_budget.py` counts those apart from the pipeline's readers.
    A test that points the lines file at a path of its own writes its lines
    unmarked. A session started without the variable (CI, a laptop) sets
    nothing."""
    path = os.environ.get("BUREAU_READ_LINES_FILE")
    if path:
        os.environ["BUREAU_READ_TEST_RUN"] = path
    _no_live_gh()


#: The `gh` every test finds that brings none of its own.
_GH_REFUSES = """#!/bin/sh
echo "tests/conftest.py refused this call, bring a stand-in for it: gh $*" >&2
exit 1
"""
_GH_FOLDER: list[str] = []


def _no_live_gh() -> None:
    """No test uses the machine's own `gh` sign-in (DRE-13755).

    `gh` with an empty `GH_TOKEN` falls back to the sign-in stored on the
    machine, so a sweep a test stands in for only in part read live answers
    on a person's machine and none in CI. A `gh` that refuses each call, and
    names it, goes first on `PATH`; a test's own `gh` is put before it. The
    empty `GH_CONFIG_DIR` is for a test that writes its own `PATH`: the `gh`
    it finds has no stored sign-in. Set for the session, not for each test,
    so fixtures of every scope and every subprocess have it. The live checks a
    person asks for with `BUREAU_LIVE_CHECKS=1` keep the machine's `gh`.
    This stops `gh` only, not direct HTTP calls."""
    if os.environ.get("BUREAU_LIVE_CHECKS") == "1":
        return
    home = tempfile.mkdtemp(prefix="no-live-gh-")
    _GH_FOLDER.append(home)
    for name in ("bin", "config"):
        os.mkdir(os.path.join(home, name))
    gh = os.path.join(home, "bin", "gh")
    with open(gh, "w", encoding="utf-8") as f:
        f.write(_GH_REFUSES)
    os.chmod(gh, 0o755)  # nosec B103 — a test stub on PATH
    os.environ["PATH"] = os.path.dirname(gh) + os.pathsep + os.environ.get("PATH", "")
    os.environ["GH_CONFIG_DIR"] = os.path.join(home, "config")


def pytest_unconfigure(config) -> None:
    while _GH_FOLDER:
        shutil.rmtree(_GH_FOLDER.pop(), ignore_errors=True)


def _reset_sweep_board() -> None:
    reconcile = sys.modules.get("reconcile")
    reset = getattr(reconcile, "reset_sweep_cards", None)
    if reset is not None:
        reset()


def _reset_linear_budget() -> None:
    """The Linear seam's budget ledger and its rate-limit stop are PROCESS
    state (DRE-3202): in production one process is one run. In a test session
    one process is hundreds of runs, and several suites drive a RATELIMITED
    response through `linear_ops.gql` on purpose — without this reset the
    first of them would arm the stop and every later `gql` call in the
    session would be refused without touching the transport."""
    linear_ops = sys.modules.get("linear_ops")
    reset = getattr(linear_ops, "_reset_budget_state", None)
    if reset is not None:
        reset()


def _reset_workflow_states() -> None:
    """The Linear seam reads a team's workflow states once per PROCESS (Stage 2
    BP-3): in production one process is one run; in a test session one test's
    fake lanes and ids must never be the next test's."""
    linear_ops = sys.modules.get("linear_ops")
    reset = getattr(linear_ops, "reset_workflow_states", None)
    if reset is not None:
        reset()


def _reset_read_door() -> None:
    """The read door's client keeps PROCESS state (Stage 2 BP-2): the mode it
    read once, its counters, whether the door stopped answering, its token. In
    production one process is one run; in a test session one test's `shadow`
    or dead door must not become the next test's."""
    bureau_read = sys.modules.get("bureau_read")
    reset = getattr(bureau_read, "reset_for_tests", None)
    if reset is not None:
        reset()


def _no_ask_again_wait(monkeypatch) -> None:
    """The read door's second ask waits up to ten seconds before it asks
    (DRE-9250). Dozens of suites drive a stale or older-than-the-floor answer
    on purpose, and none of them is about the wait, so none of them sleeps
    for it. `tests/test_read_door_ask_again.py` records the waits it asserts."""
    bureau_read = sys.modules.get("bureau_read")
    if getattr(bureau_read, "_wait", None) is not None:
        monkeypatch.setattr(bureau_read, "_wait", lambda _seconds: None)


def _no_planning_move_wait(monkeypatch) -> None:
    """A mid-epic addition filed without a routing verdict waits until 30
    seconds after its create before it moves to Planning (DRE-10054). Every
    suite that files one through a fake `linear_ops` is about something else,
    so none of them sleeps for it. `tests/test_mid_epic_discovery.py` injects
    a clock and reads the wait off it."""
    mid_epic = sys.modules.get("mid_epic")
    if getattr(mid_epic, "_sleep", None) is not None:
        monkeypatch.setattr(mid_epic, "_sleep", lambda _seconds: None)


def _no_drain_pace_wait(monkeypatch) -> None:
    """The groom drain waits between paced groups of cards it moves into
    Planning (DRE-10530). Every suite that drives a drain is about something
    else, so none of them sleeps for it. `tests/test_groomer_drain_pacing.py`
    passes its own recording `sleep` to every drain it drives."""
    groomer = sys.modules.get("groomer")
    if getattr(groomer, "_sleep", None) is not None:
        monkeypatch.setattr(groomer, "_sleep", lambda _seconds: None)

def _empty_epic_queue(monkeypatch) -> None:
    """The sweep's two epic-queue phases read Linear directly, not through the
    pass's board snapshot (DRE-5152): `epic_cap.labeled_elsewhere` in every
    full sweep and `epic_cap.waiting_line` in the owner's. Some 47 suites run
    a whole `reconcile.main()` without faking `linear_ops.gql`, and under CI's
    key a direct read is refused — a read failure, which turns the pass red.
    None of them is about the epic line, so for them nobody is labeled and
    nobody is waiting, at no request. `fleet_state` needs no answer: it is read
    only after a line that is not empty. `test_epic_cap.py`,
    `test_epic_cap_sweep.py`, `test_off_rail_writers.py` and
    `test_sweep_real_board.py` put back what they mean."""
    epic_cap = sys.modules.get("epic_cap")
    for name in ("labeled_elsewhere", "waiting_line"):
        if getattr(epic_cap, name, None) is not None:
            monkeypatch.setattr(epic_cap, name, lambda: [])


def _no_inherited_red_main_holds(monkeypatch) -> None:
    """The sweep's return of cards the medic held on a red `main` (DRE-8849)
    reads this repo's held Triage cards straight from Linear, as the epic
    queue does above, in every full sweep. For the suites that run a whole
    `reconcile.main()` and are not about it, no card is held, at no request.
    `tests/test_inherited_red_main.py` puts back the real read."""
    inherited_red_main = sys.modules.get("inherited_red_main")
    if getattr(inherited_red_main, "held_cards", None) is not None:
        monkeypatch.setattr(inherited_red_main, "held_cards", lambda *a, **k: [])


def _no_medic_stops(monkeypatch) -> None:
    """The sweep's close of medic stops the card has moved on from (DRE-9283)
    reads this repo's cards straight from Linear in every full sweep, as the
    return of held cards does above. For the suites that run a whole
    `reconcile.main()` and are not about it, no card is read, at no request.
    `tests/test_medic_discharge.py` puts back the real read."""
    reconcile = sys.modules.get("reconcile")
    if getattr(reconcile, "medic_discharge_cards", None) is not None:
        monkeypatch.setattr(reconcile, "medic_discharge_cards", lambda *a, **k: [])


def _no_archived_claims(monkeypatch) -> None:
    """Before the sweep calls a prose claim a defect it asks Linear whether the
    claimed card was archived after it closed (DRE-9319), one
    `linear_ops.get_issue` per claim. The suites about the defect itself build
    their claims from cards that exist only in the test, and under CI's key
    that read is refused — an unread claim, which holds the card instead of
    refusing it. For them no claim is archived, at no request.
    `tests/test_prose_blocker_archived_history.py` puts back the real read."""
    reconcile = sys.modules.get("reconcile")
    if getattr(reconcile, "archived_history", None) is not None:
        monkeypatch.setattr(reconcile, "archived_history",
                            lambda claims: (set(), None))


def _no_open_pr_read(monkeypatch) -> None:
    """The fast path out of Intake asks GitHub whether an open pull request
    anywhere in `config/repo-map.json` already names an eligible card
    (DRE-11319), on one read-only token per owner. For the suites that are not
    about it, every owner was read and none was found, at no request.
    `tests/test_intake_fast_path_left_for_person.py` puts back the real read."""
    reconcile = sys.modules.get("reconcile")
    if getattr(reconcile, "urgent_open_pr_reader", None) is not None:
        monkeypatch.setattr(reconcile, "urgent_open_pr_reader", _NoneFound)


class _NoneFound:
    """`reconcile.OpenPrReader` with every owner read and nothing found."""

    def __init__(self):
        self.unread: dict[str, str] = {}

    def held(self, identifier):
        return None


def _closed_by_nobody(monkeypatch) -> None:
    """The sweep asks GitHub who closed an In Review card's pull request before
    it calls the card a dead run (DRE-13094). For the suites that drive that
    arm with a closed pull request and are not about who closed it, no person
    did, at no request.
    `tests/test_review_lane_closed_on_purpose.py` puts back the real read."""
    reconcile = sys.modules.get("reconcile")
    record = getattr(reconcile, "CloseRecord", None)
    if record is not None:
        monkeypatch.setattr(reconcile, "_close_record",
                            lambda _number: record(branch_kept=True, base_deleted=False,
                                                   by_person=False))


def _joined_by_none(monkeypatch) -> None:
    """The sweep asks GitHub whether another card's pull request delivers a card
    before it builds or requeues it (DRE-13580). For the suites that are not
    about it, none does, at no request.
    `tests/test_joined_pull.py` puts back the real read."""
    reconcile = sys.modules.get("reconcile")
    if getattr(reconcile, "_joined_pulls", None) is not None:
        monkeypatch.setattr(reconcile, "_joined_pulls", _NoneCarried)


class _NoneCarried:
    """`joined_pull.JoinedPulls` with every read made and nothing found."""

    def carrying(self, identifier, bodies):
        return None


def _no_review_running(monkeypatch) -> None:
    """The sweep asks GitHub whether a review of a pull request is waiting or
    running before it starts one or updates the branch (DRE-14286). For the
    suites that are not about it, none is, at no request.
    `tests/test_review_running_sweep.py` says what is in the slot."""
    reconcile = sys.modules.get("reconcile")
    if getattr(reconcile, "_review_look", None) is not None:
        clear = reconcile.review_running.Look(reconcile.review_running.CLEAR)
        monkeypatch.setattr(reconcile, "_review_look", lambda _pr: clear)


def _nothing_merged_unread(monkeypatch) -> None:
    """The sweep asks GitHub for the pull requests that merged while a card of theirs
    couldn't be read (DRE-11687). For the suites that run a whole `reconcile.main()`
    and are not about it, there is none, at no request.
    `tests/test_unread_card_look.py` puts back the real look."""
    reconcile = sys.modules.get("reconcile")
    if getattr(reconcile, "look_at_unread_cards", None) is not None:
        def look_at_unread_cards() -> None:
            """Nothing merged unread."""

        monkeypatch.setattr(reconcile, "look_at_unread_cards", look_at_unread_cards)


def _no_ambient_event(monkeypatch) -> None:
    """The read door's client refuses to ask from a `pull_request` run (the
    door refuses those tokens by design, S7) except for the three reads of the
    one card its head branch names: `/cards` for it (DRE-8812), and
    `/workflow-states` and its `/dependents` (DRE-9170) — and the CI that runs
    this suite IS a `pull_request` run, on an `agent/DRE-<n>-…` branch. A test
    that is about the event or the branch sets it itself; no test inherits the
    runner's."""
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.delenv("GITHUB_HEAD_REF", raising=False)


def _own_runner_temp(monkeypatch, tmp_path_factory) -> None:
    """`scripts/read_once.py` keeps a job's reads in `$RUNNER_TEMP` (Stage 2
    fix #21) — and the CI that runs this suite IS a job, with one RUNNER_TEMP
    for the whole session. A harness that hands a step `os.environ` would let
    one test's cached answer stand in for the next test's stub. Each test gets
    an empty one of its own; a harness with several cases in one test gives
    each case its own as well. A fresh directory from the factory, never one
    inside the test's own `tmp_path`, where a test may make its own."""
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path_factory.mktemp("runner-temp")))


def _own_agent_notes(monkeypatch, tmp_path_factory) -> None:
    """`scripts/report_agent_result.sh` reads the agent's three notes from
    `AGENT_NOTES_DIR`, and from /tmp when it is unset (DRE-6961). Two copies
    of this suite on one machine share /tmp, so a harness that hands the
    script `os.environ` would read another copy's note. Each test gets an
    empty directory of its own; a test that writes a note names its own."""
    monkeypatch.setenv("AGENT_NOTES_DIR", str(tmp_path_factory.mktemp("agent-notes")))


#: The two names the model home's reader honors (DRE-6939).
MODEL_HOME_NAMES = ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE")


def _no_model_home(monkeypatch) -> None:
    """Every test starts with no model home named (DRE-6939): the read is
    `not set`, and the selector runs on the defaults in the code with no
    `model-home` clause on its note — exactly what it ran on before the home.
    No test reads the network, and a token in an engineer agent's own
    environment never reaches the suite. A test about the home sets its own
    name, and the test after it starts not set again.

    Deliberately no document: one named for the whole session would be read
    by every throwaway tree's selector too, which would then select on the
    repository's defaults instead of the tree's own."""
    for name in MODEL_HOME_NAMES:
        monkeypatch.delenv(name, raising=False)


def _reset_model_home() -> None:
    """The selector reads the home once per PROCESS (DRE-6939) and keeps the
    answer, the choices it put in place with it; one test's home must never
    be the next test's."""
    model_fallback = sys.modules.get("model_fallback")
    reset = getattr(model_fallback, "reset_home", None)
    if reset is not None:
        reset()


#: CI's own value for the Linear key (tests.yml sets `LINEAR_API_KEY: test-key`).
CI_LINEAR_KEY = "test-key"
#: The other Linear keys a job can carry; CI carries none of them.
OTHER_LINEAR_KEYS = ("LINEAR_API_KEY_FALLBACK", "LINEAR_PLANNER_KEY", "LINEAR_RELEASE_KEY")


def _no_live_linear_key(monkeypatch) -> None:
    """Every test starts with CI's Linear key, wherever the suite runs (DRE-5846).

    CI sets `LINEAR_API_KEY: test-key`, so a test that reaches Linear gets a
    refusal that costs nothing. An engineer agent runs this same suite with the
    FLEET key in its environment (agent-task.yml hands it over), and there the
    same test spends a real request — and some of them write. Measured on main
    1800714: 228 tests open 412 connections to api.linear.app. On 2026-10-04
    two agents' full runs sat on the two largest drains of the fleet's
    2,500-an-hour key (about 2,200 and 1,150 requests), which stopped every
    sweep in the fleet for an hour. A test that needs another key sets its own."""
    monkeypatch.setenv("LINEAR_API_KEY", CI_LINEAR_KEY)
    for name in OTHER_LINEAR_KEYS:
        monkeypatch.delenv(name, raising=False)


#: The AWS credentials a shell can carry straight in its environment.
AWS_KEY_NAMES = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")


@pytest.fixture(scope="session")
def _empty_aws_files(tmp_path_factory) -> tuple[str, str]:
    """One empty AWS config file and one empty credentials file per session.
    What closes the route is that neither holds a profile: `api_key` forces
    `AWS_PROFILE=dreadnought`, so the CLI stops at "config profile not found"
    before any credential lookup, as it would for a nonexistent path."""
    home = tmp_path_factory.mktemp("aws-empty")
    config = home / "config"
    credentials = home / "credentials"
    config.write_text("", encoding="utf-8")
    credentials.write_text("", encoding="utf-8")
    return str(config), str(credentials)


def _no_live_aws(monkeypatch, files: tuple[str, str]) -> None:
    """No test reaches AWS, so no test reaches the operator's Linear key (DRE-9985).

    `linear_ops.api_key` reads the operator's key from Secrets Manager with
    the `aws` CLI when `LINEAR_API_KEY` is empty and `GITHUB_ACTIONS` is not
    `true`. `_no_live_linear_key` sets the key, but tests that start a
    subprocess with the key blanked take that fallback, and on an operator's
    machine with live AWS credentials one of them wrote to live Linear
    (2026-10-02). CI never sees it: it sets `GITHUB_ACTIONS=true`. So every
    test sees empty AWS files, no keys and no instance metadata, and the
    fallback fails closed with no network call. It is `os.environ`, so a
    subprocess started with `dict(os.environ, ...)` inherits it. A test that
    needs AWS sets its own values."""
    config, credentials = files
    monkeypatch.setenv("AWS_CONFIG_FILE", config)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", credentials)
    for name in AWS_KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")


def _no_live_sign_in(monkeypatch) -> None:
    """No test probes a real Claude sign-in (DRE-9341).

    `reconcile.promote_ready` asks `sign_in_health.probe` before it moves a
    FLEET card, and the probe is one real `/v1/messages` call with
    `CLAUDE_CODE_OAUTH_TOKEN`. CI carries no such token; an engineer agent
    runs this suite with one in its environment, and there every promotion
    test would spend a call against the serving account's limit. Without the
    token the probe sends nothing and answers `unknown`, which holds nothing —
    so a promotion test reads exactly as it did before the probe existed. A
    test that needs the token sets its own."""
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)


_SWITCH_OFF: list[str] = []


def _auto_start_switch_off(monkeypatch, tmp_path_factory) -> None:
    """The automatic epic start's switch reads off unless a test asks for it
    (DRE-10077). `config/auto-start.json` is live since the CEO's go, and the
    sweep's start (`reconcile.start_queued_epics`, `start_auto_epics`, the
    shadow's place in the owner's pass) and the approval gate
    (`epic_cap.py decide`) read it through `auto_start_switch.SWITCH_PATH`.
    Live, `gate` reads the admission count straight from Linear, which CI's
    key refuses. The suites written while it shipped off are about something
    else, so for them it is an off copy of the committed file, at no request.
    The reader is loaded here whether or not a suite has imported it yet, so
    a suite that imports `epic_cap` or `reconcile` inside a test body reads
    the off copy too; it imports nothing but the standard library.
    `tests/test_auto_start_switch.py` puts the committed file back;
    `tests/test_epic_cap_admission.py` points it at a file of its own.

    The one case it leaves alone is a reader that is not there, and that
    guard is not dead code: `tests/test_no_live_linear_key.py` and
    `tests/test_conftest_no_live_aws.py` copy this file into a temporary
    directory with no `scripts/` beside it and run a child pytest there to
    prove the isolation holds. A copy that failed on the missing reader would
    error every probe at setup and turn both suites red."""
    switch = sys.modules.get("auto_start_switch")
    if switch is None:
        import importlib.util  # noqa: PLC0415

        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "scripts", "auto_start_switch.py")
        if not os.path.exists(path):
            return  # a copy of this file run outside the repo (the isolation probes)
        spec = importlib.util.spec_from_file_location("auto_start_switch", path)
        switch = importlib.util.module_from_spec(spec)
        sys.modules["auto_start_switch"] = switch
        spec.loader.exec_module(switch)
    real = switch.SWITCH_PATH
    if not _SWITCH_OFF:
        import json  # noqa: PLC0415

        with open(real, encoding="utf-8") as fh:
            doc = json.load(fh)
        doc.update(live=False, decided=None, decided_by=None, why=None)
        path = tmp_path_factory.mktemp("auto-start-off") / "auto-start.json"
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        _SWITCH_OFF.append(str(path))
    monkeypatch.setattr(switch, "SWITCH_PATH", _SWITCH_OFF[0])


_CAP_OF_FIFTEEN: list[str] = []


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers",
        "committed_epic_cap: the test reads config/epic-cap.json as committed, "
        "not the copy holding 15 every other test reads (DRE-11631)")


def _the_cap_of_fifteen(monkeypatch, tmp_path_factory, request) -> None:
    """Every test reads an epic cap of 15 unless it asks for the committed
    file (DRE-11631). The CEO capped the epics in motion at 15 on 2026-09-28,
    and the suites written under that cap build their fleets against it:
    fourteen in motion and one slot, fifteen and none. On 2026-12-19 the CEO
    took the cap out of the way and `config/epic-cap.json` holds 999, a number
    no fleet reaches. Those suites are still about a fleet at its cap, so they
    read a copy of the committed file whose `cap` is 15, through
    `epic_cap.CAP_PATH`. A test about the committed file itself carries the
    `committed_epic_cap` mark and reads the real one.

    `epic_cap` is patched only once a suite has imported it: unlike the
    switch's reader it pulls the Linear client, and this file must not. A
    suite that first imports it inside a test body reads the committed file."""
    if request.node.get_closest_marker("committed_epic_cap"):
        return
    epic_cap = sys.modules.get("epic_cap")
    if epic_cap is None or getattr(epic_cap, "CAP_PATH", None) is None:
        return
    if not _CAP_OF_FIFTEEN:
        import json  # noqa: PLC0415

        real = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "config", "epic-cap.json")
        with open(real, encoding="utf-8") as fh:
            doc = json.load(fh)
        doc["cap"] = 15
        path = tmp_path_factory.mktemp("epic-cap-15") / "epic-cap.json"
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        _CAP_OF_FIFTEEN.append(str(path))
    monkeypatch.setattr(epic_cap, "CAP_PATH", _CAP_OF_FIFTEEN[0])


@pytest.fixture(autouse=True)
def fresh_sweep_board(monkeypatch, tmp_path_factory, _empty_aws_files, request):
    _no_live_linear_key(monkeypatch)
    _no_live_aws(monkeypatch, _empty_aws_files)
    _no_live_sign_in(monkeypatch)
    _no_ambient_event(monkeypatch)
    _no_model_home(monkeypatch)
    _own_runner_temp(monkeypatch, tmp_path_factory)
    _own_agent_notes(monkeypatch, tmp_path_factory)
    _no_ask_again_wait(monkeypatch)
    _no_planning_move_wait(monkeypatch)
    _no_drain_pace_wait(monkeypatch)
    _empty_epic_queue(monkeypatch)
    _no_inherited_red_main_holds(monkeypatch)
    _no_medic_stops(monkeypatch)
    _no_archived_claims(monkeypatch)
    _no_open_pr_read(monkeypatch)
    _closed_by_nobody(monkeypatch)
    _joined_by_none(monkeypatch)
    _nothing_merged_unread(monkeypatch)
    _no_review_running(monkeypatch)
    _auto_start_switch_off(monkeypatch, tmp_path_factory)
    _the_cap_of_fifteen(monkeypatch, tmp_path_factory, request)
    _reset_sweep_board()
    _reset_linear_budget()
    _reset_workflow_states()
    _reset_read_door()
    _reset_model_home()
    yield
    _reset_sweep_board()
    _reset_linear_budget()
    _reset_workflow_states()
    _reset_read_door()
    _reset_model_home()
