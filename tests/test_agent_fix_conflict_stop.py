"""A conflict round that stops on the declared merge starts no agent (DRE-10639).

THE FAULT (DeltaSolv PR #193 and PR #194, 2026-12-13). The conflict round's
agent settled design files by its own judgement and lost drawings. DRE-10608
put `Merge the base by the repo's declaration` (`id: conflict_paths`) in front
of the agent, and it answers `stop` when the round must not merge — but
nothing read that answer: the agent still started, merged by its own judgement
and pushed, and nothing on the pull request said the round had stopped.

FIX UNDER TEST. In `.github/workflows/agent-fix.yml`:

  1. Every step after the merge step that does work carries
     `steps.conflict_paths.outputs.answer != 'stop'` in its `if:`; five steps
     that only keep this run's own reading stay as they are. Any other answer
     (an empty one in fix mode, `undeclared`, `current`, `committed`,
     `partial`) gates nothing.
  2. One new step, `Report the conflict stop`, runs only on `stop`. It reads
     the thread on the pool reader token, asks `conflict_paths.py standing`
     whether the stop already stands for this head and the base branch's tip
     (from the checkout, never GitHub's `baseRefOid`), and when it does not,
     posts the report unchanged as the worker App, one plain comment on the
     card (or, with no card, the `fix-no-card:` trailer on the pull request
     comment), and a `NO WORK DONE` line in the run's summary.

The step is executed for real — its own `run:` body with its own `env:` — in a
scratch checkout, against a stub `gh` that keeps the thread and authors every
comment as the login of the token it was posted with, so a stop posted on the
reader token is a stop the next run cannot find. Never a read of the script's
text, except where the criterion is itself about the text.

Run: python3 -m pytest tests/test_agent_fix_conflict_stop.py -v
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import conflict_paths  # noqa: E402
import fix_budget  # noqa: E402
import fix_convergence  # noqa: E402

AGENT_FIX = ROOT / ".github" / "workflows" / "agent-fix.yml"
MERGE_STEP = "Merge the base by the repo's declaration"
STEP = "Report the conflict stop"
ANNOUNCE = "Announce fix attempt"
GATE = "steps.conflict_paths.outputs.answer != 'stop'"

#: The card's point 1: every step after the merge step that does work.
GATED = (
    "Announce fix attempt",
    "Receipt the operator-decision restart",
    "Release the card the operator answered",
    "Open this run's fix handoff",
    "Assemble fix context",
    "Mint the model-home read token",
    "Select model",
    "Sanitize agent-influenced prompt fields",
    "Fetch critic verdict (qa-bot authored only)",
    "Fetch fix-loop thread (blockers + operator decisions)",
    "Install Claude Code (asserted)",
    "Read token broker — start it for the agent session",
    "Fix",
    "Keep the fix run's Claude usage reading",
    "Upload the usage reading",
    "Mint fresh GitHub calls token (bot)",
    "Mint fresh GitHub calls token (selected pool app)",
    "Mint fresh push token",
    "Mint rescue retry token",
    "Push rescue",
    "Upload rescued work",
    "Mint fresh report token",
    "Report",
)

#: The card's point 1: the five that only keep this run's own reading.
READING_ONLY = (
    "Read token broker — print the session's read lines, and stop",
    "Keep the run's death-cause receipt",
    "Upload the death-cause receipt",
    "Keep the run's GitHub calls reading",
    "Keep the run's working log",
)

#: Every answer but `stop` — the empty one is fix mode, or a round that did
#: not go.
NOT_STOP = ("", "undeclared", "current", "committed", "partial")
CAUSES = ("drawings", "rebuild", "declaration")

REPO = "o/r"
PR = "42"
CARD = "DRE-4242"
SLUG = "agent-bureau-bot"
WORKER = f"{SLUG}[bot]"
WORKER_TOKEN = "worker-app-token"
READER = "agent-bureau-reader-3[bot]"
READER_TOKEN = "pool-reader-token"
LINEAR_KEY = "linear-key"
NO_CARD_LINE = ("fix-no-card: #42 on bot/onboard-x is the onboarding run's own "
                "pull request, and its description names no card — this fix "
                "loop moves and comments on no card, so this pull request is "
                "the only place it reports, a stop included.")


def _steps() -> list:
    return yaml.safe_load(AGENT_FIX.read_text(encoding="utf-8"))["jobs"]["fix"]["steps"]


def _named(name: str) -> dict:
    found = [s for s in _steps() if isinstance(s, dict) and s.get("name") == name]
    assert len(found) == 1, f"agent-fix.yml has {len(found)} steps named {name!r}"
    return found[0]


def _flat(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _after_merge() -> list:
    steps = _steps()
    names = [s.get("name") for s in steps]
    assert names.count(MERGE_STEP) == 1
    return steps[names.index(MERGE_STEP) + 1:]


# --------------------------------------------------------------------------
# 1. the gate: every working step after the merge stands down on `stop`
# --------------------------------------------------------------------------
def test_the_two_lists_are_the_card_s_23_and_5():
    assert len(GATED) == 23 and len(set(GATED)) == 23
    assert len(READING_ONLY) == 5 and not set(GATED) & set(READING_ONLY)


def test_every_step_after_the_merge_step_is_classified():
    """A step added later after the merge must be put in one of the two lists
    (or be the report itself), never left running on a stop by default."""
    known = set(GATED) | set(READING_ONLY) | {STEP}
    unclassified = [s.get("name") or s.get("uses") or "?" for s in _after_merge()
                    if s.get("name") not in known]
    assert unclassified == [], f"steps after the merge step in neither list: {unclassified}"
    names = [s.get("name") for s in _after_merge()]
    for name in GATED + READING_ONLY + (STEP,):
        assert names.count(name) == 1, f"{name!r} is not after the merge step exactly once"


@pytest.mark.parametrize("name", GATED)
def test_a_working_step_stands_down_on_stop(name):
    assert GATE in _flat(_named(name).get("if")), f"{name!r} runs on a stop"


@pytest.mark.parametrize("name", READING_ONLY)
def test_a_reading_only_step_is_left_as_it_was(name):
    cond = _flat(_named(name).get("if"))
    assert "conflict_paths" not in cond
    assert cond.startswith("always()")


def _answer_conjuncts(cond: str) -> list:
    """Every `&&` conjunct of a step's `if:` that reads the merge's answer.
    Each must be a plain comparison with one literal, so it can be evaluated."""
    out = []
    for part in _flat(cond).split("&&"):
        part = part.strip()
        if "steps.conflict_paths.outputs.answer" not in part:
            continue
        m = re.fullmatch(r"steps\.conflict_paths\.outputs\.answer\s*(==|!=)\s*'([a-z]*)'", part)
        assert m, f"cannot evaluate the conjunct {part!r}"
        out.append((m.group(1), m.group(2)))
    return out


def _holds(conjuncts, answer: str) -> bool:
    return all((answer == lit) if op == "==" else (answer != lit) for op, lit in conjuncts)


@pytest.mark.parametrize("name", GATED)
@pytest.mark.parametrize("answer", NOT_STOP)
def test_the_gate_is_only_for_a_stop(name, answer):
    conjuncts = _answer_conjuncts(_named(name).get("if"))
    assert conjuncts, f"{name!r} reads no answer"
    assert _holds(conjuncts, answer), f"{name!r} stands down on answer {answer!r}"
    assert not _holds(conjuncts, "stop")


def test_checkout_still_ends_a_dispatch_that_does_not_go():
    """A standing stop ends a later dispatch before checkout by `go` (DRE-10638)."""
    assert "steps.pr.outputs.go == 'true'" in _flat(_named("Checkout PR branch").get("if"))


def test_the_report_runs_only_on_a_stop_and_never_on_an_escalation():
    step = _named(STEP)
    conjuncts = _answer_conjuncts(step.get("if"))
    assert _holds(conjuncts, "stop")
    for answer in NOT_STOP:
        assert not _holds(conjuncts, answer)
    cond = _flat(step.get("if"))
    assert "steps.unfixable.outputs.escalate != 'true'" in cond
    assert "always()" not in cond


def test_the_report_sits_right_after_the_merge_step():
    assert _after_merge()[0].get("name") == STEP


# --------------------------------------------------------------------------
# 2. the step's env: the tokens and Linear keys it is given
# --------------------------------------------------------------------------
def _env(name: str) -> dict:
    return {k: _flat(v) for k, v in (_named(name).get("env") or {}).items()}


def test_the_card_comment_uses_the_announce_step_s_linear_keys():
    env, announce = _env(STEP), _env(ANNOUNCE)
    for key in ("LINEAR_API_KEY", "LINEAR_API_KEY_FALLBACK"):
        assert env.get(key) == announce[key], key
    assert re.sub(r"\s", "", env.get("CARD", "")) == "${{steps.pr.outputs.card}}"


def test_it_posts_as_the_worker_app_and_reads_on_the_reader():
    env = {k: re.sub(r"\s", "", v) for k, v in _env(STEP).items()}
    assert env.get("GH_TOKEN") == "${{steps.app.outputs.token}}"
    assert env.get("READ_TOKEN") == "${{steps.reader.outputs.token}}"
    assert env.get("WORKER_LOGIN") == "${{steps.app.outputs.app-slug}}[bot]"


def test_the_base_is_the_checkout_s_tip_never_base_ref_oid():
    step = _named(STEP)
    run = step["run"]
    assert re.search(r'--base-sha\s+"\$\(git rev-parse origin/', run), \
        "the base sha must be the checkout's origin/<base_ref>"
    assert "baseRefOid" not in yaml.safe_dump(step)
    assert "${{" not in run, "every value reaches the script through env"
    assert "git push" not in run


# --------------------------------------------------------------------------
# 3. running the step: a scratch checkout, a stub gh, a stub linear_ops.py
# --------------------------------------------------------------------------
STUB_GH = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ["STUB_STATE"]
logins = json.loads(os.environ["STUB_LOGINS"])
args = sys.argv[1:]
token = os.environ.get("GH_TOKEN", "")
call = {"argv": args, "token": token}
thread_path = os.path.join(state, "thread.json")
with open(thread_path, encoding="utf-8") as fh:
    thread = json.load(fh)
if args[:1] == ["api"]:
    want = "repos/" + os.environ["STUB_REPO"] + "/issues/" + os.environ["STUB_PR"] + "/comments"
    paths = [a for a in args[1:] if not a.startswith("-")]
    if "--slurp" not in args or "--paginate" not in args or len(paths) != 1 \
            or not paths[0].startswith(want + "?") or token not in logins:
        sys.stderr.write("stub gh: unexpected read %r\n" % (args,))
        sys.exit(1)
    sys.stdout.write(json.dumps([thread]))
elif args[:2] == ["pr", "comment"]:
    if args[2] != os.environ["STUB_PR"] or "--repo" not in args \
            or args[args.index("--repo") + 1] != os.environ["STUB_REPO"] \
            or "--body-file" not in args or token not in logins:
        sys.stderr.write("stub gh: unexpected comment %r\n" % (args,))
        sys.exit(1)
    with open(args[args.index("--body-file") + 1], encoding="utf-8") as fh:
        body = fh.read()
    call["body"] = body
    thread.append({"user": {"login": logins[token], "type": "Bot"}, "body": body})
    with open(thread_path, "w", encoding="utf-8") as fh:
        json.dump(thread, fh)
else:
    sys.stderr.write("stub gh: unexpected call %r\n" % (args,))
    sys.exit(1)
with open(os.path.join(state, "gh.jsonl"), "a", encoding="utf-8") as fh:
    fh.write(json.dumps(call) + "\n")
'''

STUB_LINEAR = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.path.join(os.environ["STUB_STATE"], "linear.jsonl"), "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:],
                         "key": os.environ.get("LINEAR_API_KEY", "")}) + "\n")
sys.exit(int(os.environ.get("STUB_LINEAR_EXIT", "0")))
'''


def _git(cwd: Path, *args) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", *args], cwd=str(cwd), env=env, check=True,  # nosec B603 B607
                          capture_output=True, text=True).stdout.strip()


class Checkout:
    """The fix job's checkout as the merge step leaves it on a stop: the
    branch at its head (the merge was aborted), the base fetched as
    `origin/main`, the pipeline's scripts under `.bureau-pipeline/` — the
    real ones, but for a stub `linear_ops.py` — and a bare `origin` to show
    that nothing is pushed."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.path = tmp / "work"
        self.origin = tmp / "origin.git"
        self.state = tmp / "state"
        self.temp = tmp / "runner-temp"
        for d in (self.path, self.state, self.temp, tmp / "bin", tmp / "home"):
            d.mkdir()
        _git(tmp, "init", "-q", "--bare", str(self.origin))
        _git(self.path, "init", "-q", "-b", "main")
        _git(self.path, "config", "user.name", "t")
        _git(self.path, "config", "user.email", "t@example.com")
        (self.path / "a.txt").write_text("a\n", encoding="utf-8")
        _git(self.path, "add", "a.txt")
        _git(self.path, "commit", "-q", "-m", "root")
        _git(self.path, "checkout", "-q", "-b", "agent/DRE-4242-x")
        (self.path / "b.txt").write_text("b\n", encoding="utf-8")
        _git(self.path, "add", "b.txt")
        _git(self.path, "commit", "-q", "-m", "branch work")
        _git(self.path, "remote", "add", "origin", str(self.origin))
        _git(self.path, "push", "-q", "origin", "main", "agent/DRE-4242-x")
        _git(self.path, "fetch", "-q", "origin")
        scripts = self.path / ".bureau-pipeline" / "scripts"
        scripts.mkdir(parents=True)
        for src in (ROOT / "scripts").glob("*.py"):
            if src.name != "linear_ops.py":
                (scripts / src.name).symlink_to(src)
        (scripts / "linear_ops.py").write_text(STUB_LINEAR, encoding="utf-8")
        gh = tmp / "bin" / "gh"
        gh.write_text(STUB_GH, encoding="utf-8")
        gh.chmod(0o755)
        with open(self.path / ".git" / "info" / "exclude", "a", encoding="utf-8") as fh:
            fh.write(".bureau-pipeline/\n")
        self.write_thread([])

    # ---- GitHub's side
    def write_thread(self, comments: list) -> None:
        (self.state / "thread.json").write_text(json.dumps(comments), encoding="utf-8")

    def thread(self) -> list:
        return json.loads((self.state / "thread.json").read_text(encoding="utf-8"))

    def _jsonl(self, name: str) -> list:
        path = self.state / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def gh_calls(self) -> list:
        return self._jsonl("gh.jsonl")

    def comments_posted(self) -> list:
        return [c for c in self.gh_calls() if c["argv"][:2] == ["pr", "comment"]]

    def linear_calls(self) -> list:
        return self._jsonl("linear.jsonl")

    def clear_calls(self) -> None:
        for name in ("gh.jsonl", "linear.jsonl"):
            (self.state / name).unlink(missing_ok=True)

    def origin_refs(self) -> str:
        return _git(self.origin, "for-each-ref")

    # ---- the repository's side
    def head(self) -> str:
        return _git(self.path, "rev-parse", "HEAD")

    def base(self) -> str:
        return _git(self.path, "rev-parse", "origin/main")

    def move_base(self) -> None:
        """A new commit lands on the base branch, and the checkout fetches it."""
        other = self.tmp / "other"
        if not other.exists():
            _git(self.tmp, "clone", "-q", "-b", "main", str(self.origin), str(other))
            _git(other, "config", "user.name", "t")
            _git(other, "config", "user.email", "t@example.com")
        _git(other, "pull", "-q", "origin", "main")
        n = len(list(other.glob("c*.txt")))
        (other / f"c{n}.txt").write_text(f"{n}\n", encoding="utf-8")
        _git(other, "add", ".")
        _git(other, "commit", "-q", "-m", f"base moves {n}")
        _git(other, "push", "-q", "origin", "main")
        _git(self.path, "fetch", "-q", "origin")

    def write_report(self, cause: str) -> str:
        """The report `prepare` would write for this head and base, by its own
        writers, at the path the merge step publishes as `report`."""
        head, base = self.head(), self.base()
        if cause == "drawings":
            text = conflict_paths.drawings_report(head, base, "origin/main", [
                conflict_paths.DrawingStop("design/app.pen", ["Events tab", "TabItem icons"])])
        elif cause == "rebuild":
            run = conflict_paths.RebuildRun(code=2, timed_out=False,
                                            output="make: *** [site] Error 2\n",
                                            seconds=3.0, limit=540)
            decl = conflict_paths.Declaration(design_sources=["design/"],
                                              generated=["site/"], rebuild="make site")
            text = conflict_paths.rebuild_report(
                head, base, "origin/main", decl, ["site/index.html"],
                conflict_paths.RebuildProblem("failed", run))
        else:
            text = conflict_paths.declaration_report(
                head, base, "origin/main", "is not valid JSON (line 3)")
        path = self.temp / "conflict-stop-report.md"
        path.write_text(text, encoding="utf-8")
        return text

    # ---- the step
    def run(self, *, card: str = CARD, linear_exit: int = 0):
        step = _named(STEP)
        values = {
            "steps.app.outputs.token": WORKER_TOKEN,
            "steps.app.outputs.app-slug": SLUG,
            "steps.reader.outputs.token": READER_TOKEN,
            "steps.pr.outputs.number": PR,
            "steps.pr.outputs.base_ref": "main",
            "steps.pr.outputs.card": card,
            "steps.conflict_paths.outputs.report": str(self.temp / "conflict-stop-report.md"),
            "github.repository": REPO,
            "vars.LINEAR_AGENT_BUCKET == 'planner' && secrets.LINEAR_PLANNER_KEY "
            "|| secrets.LINEAR_API_KEY": LINEAR_KEY,
            "secrets.LINEAR_API_KEY": LINEAR_KEY,
        }

        def repl(m):
            key = m.group(1).strip()
            assert key in values, f"harness has no value for ${{{{ {key} }}}}"
            return values[key]

        summary = self.temp / "step-summary.md"
        summary.write_text("", encoding="utf-8")
        env = {
            "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}",
            "HOME": str(self.tmp / "home"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "RUNNER_TEMP": str(self.temp),
            "GITHUB_OUTPUT": str(self.temp / "github-output"),
            "GITHUB_STEP_SUMMARY": str(summary),
            "LC_ALL": "C.UTF-8",
            "BUREAU_GH_READ_BACKOFF": "0",
            "STUB_STATE": str(self.state),
            "STUB_LOGINS": json.dumps({WORKER_TOKEN: WORKER, READER_TOKEN: READER}),
            "STUB_REPO": REPO,
            "STUB_PR": PR,
            "STUB_LINEAR_EXIT": str(linear_exit),
        }
        for key, value in (step.get("env") or {}).items():
            env[key] = re.sub(r"\$\{\{([^}]*)\}\}", repl, str(value))
        before = self.origin_refs()
        proc = subprocess.run(  # nosec B603 B607
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
            cwd=str(self.path), env=env, capture_output=True, text=True, timeout=120)
        assert self.origin_refs() == before, "the stop step pushed"
        proc.summary = summary.read_text(encoding="utf-8")
        return proc


@pytest.fixture
def co(tmp_path) -> Checkout:
    return Checkout(tmp_path)


def _ok(proc) -> None:
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"


def _no_work_lines(proc) -> list:
    return [line for line in proc.summary.splitlines() if "NO WORK DONE" in line]


# ---- a drawing conflict
def test_a_drawing_stop_posts_the_report_once_as_the_worker(co):
    report = co.write_report("drawings")
    assert "design/app.pen" in report.splitlines()[0] or "design/app.pen" in report
    proc = co.run()
    _ok(proc)
    posted = co.comments_posted()
    assert len(posted) == 1
    assert posted[0]["token"] == WORKER_TOKEN
    assert posted[0]["body"] == report, "the report is posted unchanged"
    assert posted[0]["body"].startswith("✋ conflict-stop @")
    reads = [c for c in co.gh_calls() if c["argv"][:1] == ["api"]]
    assert reads and all(c["token"] == READER_TOKEN for c in reads)


def test_a_second_run_at_the_same_head_posts_nothing_even_on_a_new_base(co):
    co.write_report("drawings")
    _ok(co.run())
    assert len(co.comments_posted()) == 1
    co.clear_calls()
    _ok(co.run())
    assert co.comments_posted() == [] and co.linear_calls() == []
    co.move_base()
    co.write_report("drawings")
    _ok(co.run())
    assert co.comments_posted() == [] and co.linear_calls() == []
    assert len(co.thread()) == 1


def test_a_drawing_stop_tells_the_card_the_designer_merges_by_hand(co):
    co.write_report("drawings")
    proc = co.run()
    _ok(proc)
    calls = co.linear_calls()
    assert len(calls) == 1
    argv = calls[0]["argv"]
    assert argv[:2] == ["comment", CARD]
    text = " ".join(argv[2:])
    assert f"#{PR}" in text
    assert "drawing" in text and "by hand" in text
    assert calls[0]["key"] == LINEAR_KEY
    lines = _no_work_lines(proc)
    assert len(lines) == 1 and "drawing" in lines[0]


def test_a_failed_card_comment_does_not_fail_the_step(co):
    report = co.write_report("drawings")
    proc = co.run(linear_exit=1)
    _ok(proc)
    assert len(co.linear_calls()) == 1
    posted = co.comments_posted()
    assert len(posted) == 1 and posted[0]["body"] == report


# ---- a pull request with no card
def test_no_card_gets_the_trailer_and_no_linear_call(co):
    report = co.write_report("drawings")
    (co.temp / "fix-no-card.txt").write_text(NO_CARD_LINE + "\n", encoding="utf-8")
    _ok(co.run(card=""))
    assert co.linear_calls() == []
    posted = co.comments_posted()
    assert len(posted) == 1
    assert posted[0]["body"].rstrip("\n") == report + "\n" + NO_CARD_LINE
    assert posted[0]["body"].startswith("✋ conflict-stop @")
    co.clear_calls()
    _ok(co.run(card=""))
    assert co.comments_posted() == [] and co.linear_calls() == []


def test_no_card_and_no_trailer_file_posts_the_report_alone(co):
    report = co.write_report("drawings")
    _ok(co.run(card=""))
    assert co.linear_calls() == []
    posted = co.comments_posted()
    assert len(posted) == 1 and posted[0]["body"] == report


# ---- a failed rebuild, a broken declaration
WORDS = {"rebuild": ("rebuild", "failed"), "declaration": ("declaration", "broken")}


@pytest.mark.parametrize("cause", ("rebuild", "declaration"))
def test_a_rebuild_or_declaration_stop_is_worded_for_its_cause(co, cause):
    report = co.write_report(cause)
    proc = co.run()
    _ok(proc)
    posted = co.comments_posted()
    assert len(posted) == 1 and posted[0]["body"] == report
    assert "by hand" not in posted[0]["body"]
    calls = co.linear_calls()
    assert len(calls) == 1 and calls[0]["argv"][:2] == ["comment", CARD]
    text = " ".join(calls[0]["argv"][2:])
    assert f"#{PR}" in text
    for word in WORDS[cause]:
        assert word in text
        assert word in _no_work_lines(proc)[0]
    assert "by hand" not in text and "drawing" not in text
    assert len(_no_work_lines(proc)) == 1


@pytest.mark.parametrize("cause", ("rebuild", "declaration"))
def test_a_rebuild_or_declaration_stop_posts_again_only_on_a_new_base(co, cause):
    co.write_report(cause)
    _ok(co.run())
    co.clear_calls()
    _ok(co.run())
    assert co.comments_posted() == []
    co.move_base()
    report = co.write_report(cause)
    _ok(co.run())
    posted = co.comments_posted()
    assert len(posted) == 1 and posted[0]["body"] == report
    assert posted[0]["token"] == WORKER_TOKEN
    co.clear_calls()
    _ok(co.run())
    assert co.comments_posted() == []


# --------------------------------------------------------------------------
# 4. a stopped round is not counted
# --------------------------------------------------------------------------
HEAD = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
BASE = "0f1e2d3c4b5a69788796a5b4c3d2e1f001234567"


def _c(body: str, login: str = WORKER) -> dict:
    return {"user": {"login": login, "type": "Bot"}, "body": body}


def _stop_comment(cause: str) -> dict:
    if cause == "drawings":
        text = conflict_paths.drawings_report(HEAD, BASE, "origin/main", [
            conflict_paths.DrawingStop("design/app.pen", ["Events tab"])])
    elif cause == "rebuild":
        text = conflict_paths.rebuild_report(
            HEAD, BASE, "origin/main",
            conflict_paths.Declaration(["design/"], ["site/"], "make site"), ["site/x"],
            conflict_paths.RebuildProblem("failed", conflict_paths.RebuildRun(
                code=1, timed_out=False, output="", seconds=1.0, limit=540)))
    else:
        text = conflict_paths.declaration_report(HEAD, BASE, "origin/main", "is broken")
    return _c(text)


@pytest.mark.parametrize("cause", CAUSES)
def test_a_stop_comment_spends_no_round_and_no_progress(cause):
    rounds = [_c("🔀 Conflict resolution round 1 pushed — CI and critic review re-running."),
              _c("🔀 Conflict resolution round 2 pushed — CI and critic review re-running.")]
    with_stop = rounds + [_stop_comment(cause)]
    plain = fix_budget.decide(rounds, WORKER, mode="conflict")
    stopped = fix_budget.decide(with_stop, WORKER, mode="conflict")
    assert stopped.attempt == plain.attempt == 3
    sha8 = HEAD[:8]
    assert (fix_convergence.halt(with_stop, sha8, WORKER).noprog
            == fix_convergence.halt(rounds, sha8, WORKER).noprog)
