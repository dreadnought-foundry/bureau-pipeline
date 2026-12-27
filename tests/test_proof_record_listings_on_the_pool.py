"""RED-first tests: the proof-record reads go out on the read pool, and the
close stays on the main bot (DRE-9511).

Two Reconcile steps read proof record pull requests on `GH_TOKEN`, the main
bot (installation 123249480): the Sweep step's `proof_record_stuck.py` lists
the open and the closed pull requests, and the `Close proof records that
cannot merge` step's `proof_record_pr.py sweep` lists the open ones, then
reads each record pull request's files and the record's text. Every one of
those is a read, and moves to `GH_READ_TOKEN` — the ambient `GH_TOKEN` when it
is unset. The close is a write, and stays on `GH_TOKEN`.

Each test sets the two tokens to different values and records the `GH_TOKEN`
each `gh` process starts with. The last two run the step in a fresh
interpreter, where DRE-9509's counter prints its closing line at exit.

Run: cd bureau-pipeline && python3 -m pytest tests/test_proof_record_listings_on_the_pool.py -v
"""
from __future__ import annotations

import base64
import json
import os
import subprocess  # nosec B404 — the recorder, and the test's own interpreter
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")

import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import pipeline_notice  # noqa: E402
import proof_record_pr as prp  # noqa: E402
import proof_record_stuck  # noqa: E402
import spoken_thread  # noqa: E402

MAIN = "ghs_MAIN_main_bot_token_value"
READ = "ghs_READ_read_pool_token_value"
TAG = "github-calls-per-token:"

NOW = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)
REPO = "dreadnought-foundry/bureau-pipeline"
CARD = "DRE-7012"
BRANCH = f"agent/{CARD}-proof-record"
HEAD = "b" * 40
PATH = "docs/badge-proof-2026-12.md"
FILES = [{"path": PATH, "changeType": "ADDED"}]
#: A record that cannot merge: one row not met, and not a gap or wording-only.
BLOCKED = "\n".join(["# Proof — DRE-7012", "", "**Status: proving**", "",
                     "| Criterion | Result |", "| --- | --- |",
                     "| The badge renders on the card | Not met. the badge is missing |",
                     "| Merged to main | pending |", ""])


def _iso(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _contents(text: str) -> str:
    return json.dumps({"encoding": "base64",
                       "content": base64.b64encode(text.encode("utf-8")).decode("ascii")})


@pytest.fixture
def tokens(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", MAIN)
    monkeypatch.setenv("GH_READ_TOKEN", READ)


@pytest.fixture
def no_read_token(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", MAIN)
    monkeypatch.delenv("GH_READ_TOKEN", raising=False)


class Recorder:
    """`subprocess.run`, for `gh` only: answers each call from `answer` and
    records `(args, the GH_TOKEN it started with)`. `refuse` names the calls,
    by their first two words or `api`, that exit 1."""

    def __init__(self, answer, refuse=()):
        self.answer = answer
        self.refuse = set(refuse)
        self.calls: list = []

    def __call__(self, cmd, *args, **kwargs):
        cmd = list(cmd)
        assert cmd[0] == "gh", cmd
        env = kwargs.get("env")
        token = (os.environ if env is None else env).get("GH_TOKEN")
        self.calls.append((cmd[1:], token))
        key = "api" if cmd[1] == "api" else " ".join(cmd[1:3])
        if key in self.refuse:
            return subprocess.CompletedProcess(cmd, 1, "", "HTTP 403: refused")
        return subprocess.CompletedProcess(cmd, 0, self.answer(cmd[1:]), "")

    def token_of(self, *words) -> list:
        """The tokens of every call whose args start with `words`."""
        return [token for args, token in self.calls if args[:len(words)] == list(words)]


# --------------------------------------------------------------------------- #
# proof_record_stuck: the open and the closed listings                         #
# --------------------------------------------------------------------------- #

def _stuck_answer(args):
    assert args[:2] == ["pr", "list"], args
    if args[args.index("--state") + 1] == "closed":
        return json.dumps([{"isCrossRepository": False,
                            "number": 7011, "headRefName": "agent/DRE-7011-proof-record",
                            "closedAt": _iso(NOW - timedelta(hours=1))}])
    return json.dumps([{"isCrossRepository": False,
                        "number": 7012, "url": "https://github.com/o/r/pull/7012",
                        "headRefName": BRANCH, "isDraft": False,
                        "createdAt": _iso(NOW - timedelta(hours=5)), "files": FILES}])


def _run_stuck(recorder):
    """`proof_record_stuck.sweep()`, `_one`'s card read stubbed as `main`
    makes it (`door_reads.cards`, DRE-9309) and the notice door recorded."""
    card = {"identifier": CARD, "state": {"name": "In Review"}, "labels": {"nodes": []},
            "comments": {"pageInfo": {"hasNextPage": False}, "nodes": []}}
    resolved = mock.MagicMock(return_value="not-open")
    with mock.patch.object(subprocess, "run", recorder), \
            mock.patch.object(door_reads, "cards", return_value=[card]), \
            mock.patch.object(linear_ops, "cmd_comment") as comment, \
            mock.patch.object(pipeline_notice, "raise_notice") as raised, \
            mock.patch.object(pipeline_notice, "resolve_notice", resolved):
        failures = proof_record_stuck.sweep(now=NOW)
    assert failures == [] and not comment.called and not raised.called
    return resolved


def test_both_stuck_listings_go_out_on_the_read_token(tokens):
    recorder = Recorder(_stuck_answer)
    resolved = _run_stuck(recorder)
    assert recorder.token_of("pr", "list") == [READ, READ], recorder.calls
    states = [args[args.index("--state") + 1] for args, _ in recorder.calls]
    assert states == ["open", "closed"]
    # What `resolve_closed` does with its answer is unchanged.
    resolved.assert_called_once_with(proof_record_stuck.notice_key("DRE-7011"))


# --------------------------------------------------------------------------- #
# proof_record_pr.sweep: the listing, the files, the record — and the close    #
# --------------------------------------------------------------------------- #

def _pr_answer(text=BLOCKED):
    def answer(args):
        if args[:2] == ["pr", "list"]:
            return json.dumps([{"isCrossRepository": False,
                                "number": 12, "headRefName": BRANCH, "headRefOid": HEAD},
                               {"isCrossRepository": False,
                                "number": 14, "headRefName": "agent/DRE-7014-feature",
                                "headRefOid": "d" * 40}])
        if args[:2] == ["pr", "view"]:
            return json.dumps({"files": FILES})
        if args[0] == "api" and "/contents/" in args[1]:
            return _contents(text)
        if args[:2] == ["pr", "close"]:
            return ""
        raise AssertionError(f"unexpected gh call: {args}")
    return answer


class Thread:
    """The card's thread: the hold's Linear writes, recorded."""

    def __init__(self):
        self.posted: list = []

    def comment(self, card, observed, needs):
        self.posted.append(linear_ops.proof_waiting_line(observed, needs))

    def observe(self, card, text):
        self.posted.append(linear_ops.proof_observed_line(text))

    def voices(self, card):
        return [spoken_thread.Voice(spoken_thread.PIPELINE, "the pipeline",
                                    "2026-12-02T16:00:00Z", line) for line in self.posted]


def _run_pr(recorder, *, live=True):
    thread = Thread()
    with mock.patch.object(subprocess, "run", recorder):
        code = prp.sweep(REPO, comment=thread.comment, observe=thread.observe,
                         voices=thread.voices, live=live, now=NOW)
    return code, thread


def test_the_record_sweeps_reads_go_out_on_the_read_token_and_its_close_on_main(tokens):
    recorder = Recorder(_pr_answer())
    code, thread = _run_pr(recorder)
    assert code == 0
    assert len(thread.posted) == 1, "the hold is posted before the close"
    assert recorder.token_of("pr", "list") == [READ]
    assert recorder.token_of("pr", "view", "12", "--repo", REPO, "--json", "files") == [READ]
    assert recorder.token_of("api", f"repos/{REPO}/contents/{PATH}?ref={HEAD}") == [READ]
    assert recorder.token_of("pr", "close", "12") == [MAIN]
    assert len(recorder.calls) == 4, recorder.calls


def test_a_caller_that_passes_gh_and_no_read_gets_every_call_on_its_gh(tokens):
    """The existing tests' shape: `gh` passed, `read` not — every call on it."""
    calls = []

    def gh(args):
        calls.append(list(args))
        return _pr_answer()(list(args))

    thread = Thread()
    with mock.patch.object(subprocess, "run", side_effect=AssertionError("no process")):
        assert prp.sweep(REPO, gh=gh, comment=thread.comment, observe=thread.observe,
                         voices=thread.voices, live=True, now=NOW) == 0
    assert [c[:2] for c in calls] == [["pr", "list"], ["pr", "view"],
                                      ["api", f"repos/{REPO}/contents/{PATH}?ref={HEAD}"],
                                      ["pr", "close"]]


def test_a_caller_that_passes_read_gets_the_reads_on_it_and_the_close_on_gh(tokens):
    reads, writes = [], []

    def read(args):
        reads.append(list(args))
        return _pr_answer()(list(args))

    def gh(args):
        writes.append(list(args))
        return ""

    thread = Thread()
    assert prp.sweep(REPO, gh=gh, read=read, comment=thread.comment, observe=thread.observe,
                     voices=thread.voices, live=True, now=NOW) == 0
    assert [c[0] if c[0] == "api" else " ".join(c[:2]) for c in reads] == [
        "pr list", "pr view", "api"]
    assert [c[:3] for c in writes] == [["pr", "close", "12"]]


# --------------------------------------------------------------------------- #
# no read token, and the refusals                                              #
# --------------------------------------------------------------------------- #

def test_without_a_read_token_every_read_goes_out_on_the_ambient_token(no_read_token):
    stuck = Recorder(_stuck_answer)
    _run_stuck(stuck)
    assert [token for _, token in stuck.calls] == [MAIN, MAIN]

    record = Recorder(_pr_answer())
    code, _ = _run_pr(record)
    assert code == 0
    assert [token for _, token in record.calls] == [MAIN, MAIN, MAIN, MAIN]
    assert [args[0] if args[0] == "api" else " ".join(args[:2])
            for args, _ in record.calls] == ["pr list", "pr view", "api", "pr close"]


@pytest.fixture(params=["read-token", "no-read-token"])
def either(request, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", MAIN)
    if request.param == "read-token":
        monkeypatch.setenv("GH_READ_TOKEN", READ)
    else:
        monkeypatch.delenv("GH_READ_TOKEN", raising=False)
    return READ if request.param == "read-token" else MAIN


def test_a_refused_listing_still_makes_the_step_return_1(either, capsys):
    recorder = Recorder(_pr_answer(), refuse={"pr list"})
    code, thread = _run_pr(recorder)
    assert code == 1 and thread.posted == []
    out = capsys.readouterr().out
    assert (f"{prp.SWEEP_TAG} ERROR: the open pull requests of {REPO} could not be read: "
            "HTTP 403: refused") in out
    assert recorder.calls == [(recorder.calls[0][0], either)]


def test_a_refused_pr_view_still_says_its_files_could_not_be_read(either, capsys):
    recorder = Recorder(_pr_answer(), refuse={"pr view"})
    code, thread = _run_pr(recorder)
    assert code == 0 and thread.posted == []
    out = capsys.readouterr().out
    assert f"{prp.SWEEP_TAG} #12: its files could not be read: HTTP 403: refused" in out
    assert out.rstrip().endswith("unread 1")
    assert [token for _, token in recorder.calls] == [either, either]


def test_a_refused_record_read_is_still_counted_unread(either, capsys):
    recorder = Recorder(_pr_answer(), refuse={"api"})
    code, thread = _run_pr(recorder)
    assert code == 0 and thread.posted == []
    summary = [line for line in capsys.readouterr().out.splitlines()
               if line.startswith(f"{prp.SWEEP_TAG} read ")]
    assert summary == [f"{prp.SWEEP_TAG} read 1 open record pull request(s); "
                       "closed 0; kept 0; unread 1"]
    assert [token for _, token in recorder.calls] == [either, either, either]


# --------------------------------------------------------------------------- #
# the step's closing line, in a fresh interpreter                              #
# --------------------------------------------------------------------------- #

#: The stub `gh`: answers the listing, the files and the record only when
#: started with the `GH_READ_TOKEN` value, and exits 1 for any other token.
STUB_GH = """#!{python}
import base64, json, os, sys
args = sys.argv[1:]
if not os.environ.get("GH_READ_TOKEN") or os.environ.get("GH_TOKEN") != os.environ["GH_READ_TOKEN"]:
    sys.stderr.write("HTTP 401: Bad credentials\\n")
    sys.exit(1)
if args[:2] == ["pr", "list"]:
    print(json.dumps([{{"isCrossRepository": False,
                       "number": 12, "headRefName": {branch!r}, "headRefOid": {head!r}}}]))
elif args[:2] == ["pr", "view"]:
    print(json.dumps({{"files": {files!r}}}))
elif args[:1] == ["api"] and "/contents/" in args[1]:
    print({contents!r})
else:
    sys.stderr.write("unexpected: " + " ".join(args) + "\\n")
    sys.exit(1)
"""


@pytest.fixture
def stub_bin(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(STUB_GH.format(python=sys.executable, branch=BRANCH, head=HEAD,
                                 files=FILES, contents=_contents(BLOCKED)))
    gh.chmod(0o755)
    return bin_dir


def _env(stub_bin: Path) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("GH_TOKEN", "GH_READ_TOKEN", "GH_SIBLING_READ_TOKEN",
                        "GH_DISPATCH_TOKEN", prp.LIVE_VARIABLE, "GITHUB_OUTPUT")}
    env.update({"PATH": f"{stub_bin}{os.pathsep}{os.environ.get('PATH', '')}",
                "GH_TOKEN": MAIN, "GH_READ_TOKEN": READ,
                "REPO": "o/r", "REPO_SLUG": "r", "LINEAR_API_KEY": "test",
                "PYTHONPATH": str(SCRIPTS)})
    return env


def test_the_step_prints_its_closing_line_with_every_read_on_the_pool(stub_bin):
    done = subprocess.run(  # nosec B603 — the test's own interpreter, our own script
        [sys.executable, "scripts/proof_record_pr.py", "sweep", "--repo", REPO],
        cwd=ROOT, env=_env(stub_bin), capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    assert "would: close #12" in lines, done.stdout
    assert lines[-1] == f"{TAG} step=proof-record-sweep main=0 read-pool=3 workflow=0"


def test_a_proof_runs_decide_installs_nothing_and_prints_no_line(stub_bin):
    code = textwrap.dedent("""
        import subprocess, sys
        sys.argv[:] = ["proof_record_pr.py", "decide", "--repo", "o/r", "--card", "DRE-1",
                       "--card-url", "u", "--title", "t"]
        before = subprocess.run
        import proof_record_pr
        import gh_calls
        assert subprocess.run is before, "a counter was installed"
        print("installed:", gh_calls.installed_step())
    """)
    done = subprocess.run(  # nosec B603 — the test's own interpreter
        [sys.executable, "-c", code], cwd=ROOT, env=_env(stub_bin),
        capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["installed: None"]
    assert TAG not in done.stdout + done.stderr


def test_the_record_module_installs_the_counter_at_its_top():
    source = (SCRIPTS / "proof_record_pr.py").read_text(encoding="utf-8")
    top = source.split("\ndef ", 1)[0]
    assert "\nimport gh_calls" in top
    assert top.index("\nimport gh_calls") < top.index("\ngh_calls.install_for_main()")
