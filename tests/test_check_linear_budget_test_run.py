"""The fleet budget reader counts a session's own test run apart (DRE-9821),
driven off fake log text — no `gh` call anywhere in here.

A build or fix session's test run copies its read lines to the session's
`BUREAU_READ_LINES_FILE`, and since DRE-9821 each one ends ` origin=test-run`.
`check_linear_budget.py` reads a marked `read-fallback:`, `linear-read:` or
`linear-door:` line into a table of its own,

    test-run reads, last <N>h — a build or fix session's own test runs, counted apart from the pipeline's readers

and drops every other marked line. A marked `read-door: mode …` line never
decides a run's door mode. Pinned here: the new table, and that every other
table prints byte for byte what it prints for the same log with the marked
lines removed.
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts"))
)

import check_linear_budget as clb  # noqa: E402

SUFFIX = " origin=test-run"
TITLE = ("test-run reads, last 1h — a build or fix session's own test runs, "
         "counted apart from the pipeline's readers")
NONE_LINE = "no test-run read line in the window"

# What `gh run view --log` prints: job, step, timestamp, then the line.
_PREFIX = "execute\tRun agent\t2026-12-07T21:08:29.1234567Z "
_NOW = datetime(2026, 12, 7, 22, 0, 0, tzinfo=timezone.utc)

_SESSION = "Agent Task / execute / linear_ops.py"
_MAIN = "Agent Task / execute / __main__.py"
_DASH_C = "Agent Task / execute / -c"
_FIX = "Agent Fix / fix / __main__.py"
_SWEEP = "Reconcile / sweep / reconcile.py"


def _log(*lines: str) -> str:
    return "\n".join(_PREFIX + line for line in lines) + "\n"


def _marked(line: str) -> str:
    return line + SUFFIX


def _mode(value: str) -> str:
    return f"read-door: mode {value} (BUREAU_READ={value}, read once for this run)"


def _fallback(reader, read, reason) -> str:
    return f'read-fallback: reader="{reader}" read={read} reason={reason}'


def _read(reader, site, count, process, caller="linear_ops.get_issue") -> str:
    return (f'linear-read: reader="{reader}" site={site} count={count} '
            f"budget=fleet process={process} caller={caller}")


def _door(reader, served, fallbacks, process) -> str:
    return (f'linear-door: reader="{reader}" served={served} fallbacks={fallbacks} '
            f"budget=fleet process={process}")


def _calls(n, process) -> str:
    return f"linear-calls: {n} request(s) this run (process: {process}; budget: fleet)"


def _budget(first, last) -> str:
    return (f"linear-budget: {first} → {last} (spent {first - last} this run; "
            "window resets 14:00 PT; budget: fleet)")


# An Agent Task run whose session read in mode `on`, and whose test run drove
# mode `off`, fell back, read Linear directly and asked the door.
_TASK_LOG = _log(
    _mode("on"),
    _fallback(_SESSION, "cards", "not-found"),
    _marked(_mode("off")),
    _marked(_fallback(_MAIN, "cards", "mode-unset")),
    _marked(_fallback(_MAIN, "cards", "mode-unset")),
    _marked(_fallback(_MAIN, "cards", "mode-unset")),
    _marked(_fallback(_DASH_C, "board", "refused")),
    _marked(_budget(2000, 1998)),
    _marked(_calls(2, "9@t")),
    _marked(_read(_MAIN, "door_reads.linear_cards", 2, "9@t", "linear_ops.gql_paged")),
    _marked(_door(_DASH_C, 5, "cards/not-found:2", "8@t")),
    _budget(1998, 1995),
    _calls(3, "2@s"),
    _read(_SESSION, "linear_ops.main", 3, "2@s"),
    _door(_SESSION, 1, "cards/not-found:1", "2@s"),
)
# An Agent Fix run that printed no mode line of its own; its test run did.
_FIX_LOG = _log(
    _fallback("Agent Fix / fix / medic.py", "board", "mode-unset"),
    _marked(_mode("on")),
    _marked(_fallback(_FIX, "search", "not-found")),
    _marked(_fallback(_FIX, "search", "not-found")),
)
# A test run in another repo that drove mode `off`, and no read of its own.
_OTHER_LOG = _log(
    "##[group]Run python3 -m pytest tests/",
    _marked(_mode("off")),
    _marked(_fallback(_DASH_C, "dependents", "refused")),
)
# A sweep that read in mode `off`: the pipeline's own `door off` run.
_SWEEP_OFF_LOG = _log(_mode("off"), _calls(4, "1@w"), _read(_SWEEP, "reconcile.main", 4, "1@w"))

_REPOS = {"bureau-pipeline": "o/bureau-pipeline", "agent-bureau": "o/agent-bureau"}


def _runs(strip: bool = False) -> dict:
    def text(log):
        if not strip:
            return log
        return "".join(line for line in log.splitlines(keepends=True)
                       if not line.rstrip().endswith(SUFFIX))
    return {
        "o/bureau-pipeline": [(101, "Agent Task", text(_TASK_LOG)),
                              (102, "Agent Fix", text(_FIX_LOG)),
                              (104, "Reconcile", text(_SWEEP_OFF_LOG))],
        "o/agent-bureau": [(103, "Agent Task", text(_OTHER_LOG))],
    }


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(clb, "_sleep", lambda _s: None, raising=False)


class _FakeGh:
    """Stands in for `_gh`: the `api --paginate --slurp` listing answers each
    repo's runs as one page, created in the window's last second; `run view
    <id> --log` its log."""

    def __init__(self, runs):
        self.runs = runs

    def __call__(self, *args):
        if args[0] == "api":
            url = args[-1]
            repo = url.split("/actions/")[0].removeprefix("repos/")
            last = url.split("created=")[1].split("&")[0].split("..")[1]
            out = [{"id": rid, "name": wf, "created_at": last, "status": "completed"}
                   for rid, wf, _log_text in self.runs.get(repo, [])]
            page = {"total_count": len(out), "workflow_runs": out}
            return subprocess.CompletedProcess(args, 0, json.dumps([page]), "")
        rid = int(args[2])
        for runs in self.runs.values():
            for run_id, _wf, log_text in runs:
                if run_id == rid:
                    return subprocess.CompletedProcess(args, 0, log_text, "")
        raise AssertionError(f"unknown run {rid}")


def _main(monkeypatch, capsys, runs, *argv) -> str:
    monkeypatch.setattr(clb, "load_repo_map", lambda: dict(_REPOS))
    monkeypatch.setattr(clb, "_gh", _FakeGh(runs))
    monkeypatch.setattr(clb, "_now", lambda: _NOW)
    assert clb.main(list(argv)) == 0
    return capsys.readouterr().out


def _sections(out: str) -> list[list[str]]:
    """The output's blocks, split on the blank lines between the tables."""
    return [block.splitlines() for block in out.rstrip("\n").split("\n\n")]


# ── the pipeline's tables do not see a marked line ─────────────────────────


@pytest.mark.parametrize("argv", [(), ("--by-caller",)])
def test_every_pipeline_table_prints_what_it_prints_without_the_marked_lines(
        monkeypatch, capsys, argv):
    marked = _sections(_main(monkeypatch, capsys, _runs(), *argv))
    clean = _sections(_main(monkeypatch, capsys, _runs(strip=True), *argv))
    assert len(marked) == len(clean) == 5
    assert marked[:4] == clean[:4]
    assert clean[4] == [TITLE, NONE_LINE]
    assert marked[4][0] == TITLE


def test_a_marked_mode_line_never_decides_a_run_s_door_mode(monkeypatch, capsys):
    fallbacks = _sections(_main(monkeypatch, capsys, _runs()))[1]
    # Run 101 read in mode on by its own line; 102's only `mode on` is its
    # test run's, and 103's only `mode off` is its test run's.
    assert fallbacks[-2] == f"{'TOTAL':<20} 2 fallback(s) in 1 run(s) read in mode on"
    assert fallbacks[-1] == ("door off: bureau-pipeline 1 run(s) — mode off or shadow: "
                             "those runs never asked the door, so their silence is "
                             "not zero fallbacks")
    assert not any(reader in line for line in fallbacks
                   for reader in (_MAIN, _DASH_C, _FIX))


def test_marked_spend_lines_are_dropped_from_the_spend_table(monkeypatch, capsys):
    spend = _sections(_main(monkeypatch, capsys, _runs()))[0]
    task = next(line for line in spend if line.startswith("bureau-pipeline")
                and "Agent Task" in line)
    # The session's own 3 requests; the test run's 2 are not the pipeline's.
    assert task.split()[-3:] == ["1", "3", "3"]


def test_the_line_helpers_skip_a_marked_line():
    log = _log(_marked(_fallback(_MAIN, "cards", "refused")), _marked(_mode("on")),
               _marked(_read(_MAIN, "s.f", 2, "1@a")), _marked(_door(_MAIN, 1, "-", "1@a")),
               _marked(_calls(2, "1@a")), _marked(_budget(10, 8)))
    assert clb.fallbacks_from_log(log) == []
    assert clb.door_modes(log) == set()
    assert clb.reads_from_log(log) == []
    assert clb.doors_from_log(log) == []
    assert clb.run_spend_from_log(log) == []


# ── the test-run table ─────────────────────────────────────────────────────


_EXPECTED_ROWS = [
    ("bureau-pipeline", _DASH_C, "linear-door", "-", "served", 5),
    ("bureau-pipeline", _MAIN, "read-fallback", "cards", "mode-unset", 3),
    ("bureau-pipeline", _FIX, "read-fallback", "search", "not-found", 2),
    ("bureau-pipeline", _DASH_C, "linear-door", "cards", "not-found", 2),
    ("bureau-pipeline", _MAIN, "linear-read", "door_reads.linear_cards", "-", 2),
    ("agent-bureau", _DASH_C, "read-fallback", "dependents", "refused", 1),
    ("bureau-pipeline", _DASH_C, "read-fallback", "board", "refused", 1),
]


def test_the_test_run_table_counts_every_marked_read_line(monkeypatch, capsys):
    table = _sections(_main(monkeypatch, capsys, _runs()))[4]
    rw = max(len(r[1]) for r in _EXPECTED_ROWS)
    sw = max(len(r[3]) for r in _EXPECTED_ROWS)
    ow = max(len(r[4]) for r in _EXPECTED_ROWS)

    def row(repo, reader, tag, read, reason, count):
        return (f"{repo:<20} {reader:<{rw}} {tag:<13} {read:<{sw}} "
                f"{reason:<{ow}} {count:>6}")

    header = row("repo", "reader", "tag", "read/site", "reason", "count")
    assert table == [
        TITLE, header, "-" * len(header),
        *(row(*r) for r in _EXPECTED_ROWS),
        "-" * len(header),
        f"{'TOTAL':<20} 16 test-run read(s) in 3 run(s)",
    ]


def test_the_aggregate_reads_the_marked_lines_of_each_run():
    observations = [("bureau-pipeline", "Agent Task", _TASK_LOG),
                    ("bureau-pipeline", "Agent Fix", _FIX_LOG),
                    ("agent-bureau", "Agent Task", _OTHER_LOG),
                    ("bureau-pipeline", "Reconcile", _SWEEP_OFF_LOG)]
    summary = clb.aggregate_test_runs(observations)
    assert [(r["repo"], r["reader"], r["tag"], r["read"], r["reason"], r["count"])
            for r in summary["rows"]] == _EXPECTED_ROWS
    assert summary["runs"] == 3


def test_a_marked_line_repeated_by_the_same_process_counts_once():
    line = _marked(_read(_MAIN, "s.f", 2, "1@a"))
    summary = clb.aggregate_test_runs([("bureau-pipeline", "Agent Task", _log(line, line))])
    assert [r["count"] for r in summary["rows"]] == [2]


def test_an_echoed_script_naming_the_tag_is_not_a_test_run_line():
    log = "execute\tRun agent\t2026-12-07T21:08:29Z \x1b[36;1mecho read-fallback: x origin=test-run\n"
    assert clb.aggregate_test_runs([("bureau-pipeline", "Agent Task", log)])["rows"] == []


# ── a log with no marked line ──────────────────────────────────────────────


def test_a_log_with_no_marked_line_prints_today_s_tables_and_one_sentence(
        monkeypatch, capsys):
    runs = _runs(strip=True)
    out = _main(monkeypatch, capsys, runs)
    observations = [(slug, wf, log)
                    for slug, repo in sorted(_REPOS.items())
                    for _rid, wf, log in runs[repo]]
    today = "\n".join([
        clb.render_table(clb.aggregate(observations), []),
        clb.render_listed({"agent-bureau": 1, "bureau-pipeline": 3}, [], hours=1,
                          end=_NOW),
        "",
        clb.render_fallbacks(clb.aggregate_fallbacks(observations), []),
        "",
        clb.render_reads(clb.aggregate_reads(observations), []),
        "",
        clb.render_doors(clb.aggregate_doors(observations), []),
    ])
    assert out == f"{today}\n\n{TITLE}\n{NONE_LINE}\n"


# ── the docstring ──────────────────────────────────────────────────────────


def test_the_module_docstring_describes_the_table_the_suffix_and_the_mode_rule():
    doc = " ".join(clb.__doc__.split())
    assert " ".join(TITLE.replace("last 1h", "last <N>h").split()) in doc
    assert "origin=test-run" in doc
    assert NONE_LINE in doc
    assert "never decides a run's door mode" in doc
