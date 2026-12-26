"""A repo declares its drawings, generated files and rebuild command (DRE-10607).

`.github/bureau/conflict-paths.json`, read from the BASE branch's tree, names a
repo's design sources, its generated files and the command that rebuilds them.
`scripts/conflict_paths.py` is the file's one reader, and its `prepare` performs
the fix agent's conflict-round merge by it: a drawing both sides changed stops
the round, a generated file in play is only ever committed as bytes the rebuild
command wrote this round, and a round with other files still in conflict leaves
the rebuild to the agent's `rebuild` step. `guard` is the pre-push backstop,
`check` validates a declaration, `standing` tells a caller a stop already
stands. `docs/conflict-paths-declaration.md` is the human contract.

Every case here runs against a scratch git repository: a `main` and a branch
cut from it, each with its own commit, and the script run in the branch's
checkout exactly as the fix loop's conflict round will run it. The DeltaSolv
replays (PR #193, #194) live in `tests/test_conflict_paths_replay.py`, which
imports the scaffolding from this file.

Run: python3 -m pytest tests/test_conflict_paths.py -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import random
import re
import shlex
import shutil
import subprocess  # nosec B404 — git and the script under test, argv lists
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "conflict_paths.py"
DOC = ROOT / "docs" / "conflict-paths-declaration.md"
sys.path.insert(0, str(SCRIPTS))

DECL_PATH = ".github/bureau/conflict-paths.json"
RECORD_NAME = "bureau-conflict-rebuild.json"
PY = shlex.quote(sys.executable)
STOP_RE = re.compile(r"^✋ conflict-stop @([0-9a-f]{8}) on ([0-9a-f]{8}) — "
                     r"(drawings|rebuild|declaration):")


# --------------------------------------------------------------------------
# scaffolding: a scratch repository with a main and a branch
# --------------------------------------------------------------------------
def _git(cwd, *args, check=True, input=None) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True,  # nosec B603 B607
                          text=True, input=input)
    if check and proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout.strip()


def _init(path: Path, branch="main") -> None:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", branch)
    _git(path, "config", "user.email", "bot@example.invalid")
    _git(path, "config", "user.name", "bureau bot")
    _git(path, "config", "commit.gpgsign", "false")
    _git(path, "config", "merge.conflictStyle", "merge")


class Repo:
    """One scratch repository. `files()` writes, `commit()` commits all."""

    def __init__(self, path: Path):
        self.path = path

    def git(self, *args, check=True, input=None) -> str:
        return _git(self.path, *args, check=check, input=input)

    def write(self, files: dict) -> None:
        for rel, text in files.items():
            target = self.path / rel
            if text is None:
                if target.exists():
                    target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")

    def read(self, rel) -> str:
        return (self.path / rel).read_text(encoding="utf-8")

    def commit(self, message="change") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.head()

    def head(self) -> str:
        return self.git("rev-parse", "HEAD")

    def blob(self, rev, rel) -> str:
        return self.git("rev-parse", f"{rev}:{rel}")

    def merging(self) -> bool:
        return subprocess.run(  # nosec B603 B607
            ["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"],
            cwd=str(self.path), capture_output=True).returncode == 0

    def status(self) -> str:
        return self.git("status", "--porcelain")

    def unmerged(self) -> list:
        return self.git("diff", "--name-only", "--diff-filter=U").split()

    def record(self) -> dict:
        return json.loads((self.path / ".git" / RECORD_NAME).read_text())

    # -- the script ---------------------------------------------------------
    def run(self, *args, input=None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPT), *args],  # nosec B603
                              cwd=str(self.path), capture_output=True,
                              text=True, input=input)

    def prepare(self, base="main", round_=1):
        env = self.path.parent / f"env-{self.path.name}.txt"
        report = self.path.parent / f"report-{self.path.name}.md"
        for f in (env, report):
            if f.exists():
                f.unlink()
        proc = self.run("prepare", "--base", base, "--round", str(round_),
                        "--env-out", str(env), "--report-out", str(report))
        return Prepared(proc, env, report)

    def guard(self, local, remote=None, base="main"):
        """`base` is a branch the caller recorded the commit of."""
        return self.guard_raw(local, remote, self.git("rev-parse", base))

    def guard_raw(self, local, remote, base):
        """`base` handed to the script exactly as given."""
        remote = remote or "0" * 40
        line = f"refs/heads/feature {local} refs/heads/feature {remote}\n"
        return self.run("guard", "--base", base, input=line)


class Prepared:
    def __init__(self, proc, env: Path, report: Path):
        self.proc = proc
        self.env = env.read_text(encoding="utf-8") if env.exists() else None
        self.report = report.read_text(encoding="utf-8") if report.exists() else None

    @property
    def answer(self) -> str:
        assert self.env is not None, (self.proc.stdout, self.proc.stderr)
        lines = self.env.splitlines()
        assert len(lines) == 1, self.env
        assert lines[0].startswith("CONFLICT_PATHS="), self.env
        return lines[0].split("=", 1)[1]

    def first_line(self) -> str:
        assert self.report is not None
        return self.report.splitlines()[0]

    def cause(self):
        m = STOP_RE.match(self.first_line())
        return m.group(3) if m else None


def round_repo(tmp: Path, *, decl=None, base_files=None, main_files=None,
               branch_files=None, branch_decl=None, name="repo") -> Repo:
    """A `main` holding `decl` and `base_files`, then `main` and a `feature`
    branch each changing their own files. The checkout ends on `feature`."""
    repo = Repo(tmp / name)
    _init(repo.path)
    files = dict(base_files or {})
    if decl is not None:
        files[DECL_PATH] = decl if isinstance(decl, str) else json.dumps(decl, indent=2) + "\n"
    files.setdefault("README.md", "scratch\n")
    repo.write(files)
    repo.commit("base")
    repo.git("checkout", "-q", "-b", "feature")
    if branch_decl is not None:
        repo.write({DECL_PATH: json.dumps(branch_decl, indent=2) + "\n"})
    repo.write(branch_files or {})
    repo.commit("branch work")
    repo.git("checkout", "-q", "main")
    repo.write(main_files or {})
    repo.commit("main work")
    repo.git("checkout", "-q", "feature")
    return repo


# -- design files ------------------------------------------------------------
def drawing(id_, name, **over) -> dict:
    d = {"id": id_, "name": name, "icons": ["home", "events", "profile"],
         "width": 10, "pad1": 0, "pad2": 0, "pad3": 0, "height": 20,
         "color": "grey"}
    d.update(over)
    return d


def pen(*drawings, **top) -> str:
    doc = {"version": "1.0"}
    doc.update(top)
    doc["children"] = list(drawings)
    return json.dumps(doc, indent=2) + "\n"


DRAWINGS = {"list": "children", "id": "id", "name": "name"}


def design_decl(drawings=True, **extra) -> dict:
    decl = {"design_sources": ["design/"], "generated": []}
    if drawings:
        decl["drawings"] = DRAWINGS
    decl.update(extra)
    return decl


# -- generated files ---------------------------------------------------------
def gen_decl(rebuild: str, generated=("build/",), **extra) -> dict:
    decl = {"design_sources": [], "generated": list(generated),
            "rebuild": rebuild}
    decl.update(extra)
    return decl


def write_cmd(rel: str, text: str, marker: Path = None) -> str:
    """A rebuild command that writes `text` to `rel`, and leaves a marker."""
    cmd = f"mkdir -p {shlex.quote(str(Path(rel).parent))} && printf %s {shlex.quote(text)} > {shlex.quote(rel)}"
    if marker is not None:
        cmd = f"touch {shlex.quote(str(marker))} && {cmd}"
    return cmd


def generated_only(tmp: Path, rebuild: str, name="repo") -> Repo:
    """Only the declared generated `build/out.txt` conflicts."""
    return round_repo(
        tmp, name=name, decl=gen_decl(rebuild),
        base_files={"build/out.txt": "v0\n", "src/a.txt": "a\n", "src/b.txt": "b\n"},
        main_files={"build/out.txt": "v-main\n", "src/a.txt": "a2\n"},
        branch_files={"build/out.txt": "v-branch\n", "src/b.txt": "b2\n"})


# -- the icons build: a source and the file built from it --------------------
BUILD_PY = '''\
import json, pathlib, sys
pathlib.Path(sys.argv[1]).write_text("ran\\n")
src = pathlib.Path("src/icons.txt").read_text()
if any(l.startswith("<<<<<<<") for l in src.splitlines()):
    print("build: src/icons.txt holds a conflict marker")
    sys.exit(1)
pathlib.Path("build").mkdir(exist_ok=True)
pathlib.Path("build/icons.json").write_text(json.dumps(sorted(src.split())) + "\\n")
'''


def icons_json(words) -> str:
    return json.dumps(sorted(words)) + "\n"


def icons_repo(tmp: Path, marker: Path, *, rebuild=None, name="repo") -> Repo:
    cmd = rebuild or f"{PY} tools/build.py {shlex.quote(str(marker))}"
    return round_repo(
        tmp, name=name,
        decl=gen_decl(cmd, generated=("build/icons.json",)),
        base_files={"tools/build.py": BUILD_PY, "src/icons.txt": "home events\n",
                    "build/icons.json": icons_json(["home", "events"])},
        main_files={"src/icons.txt": "home events profile\n",
                    "build/icons.json": icons_json(["home", "events", "profile"])},
        branch_files={"src/icons.txt": "home events search\n",
                      "build/icons.json": icons_json(["home", "events", "search"])})


RESOLVED_ICONS = "home events profile search\n"


@contextlib.contextmanager
def in_process(repo: Repo, monkeypatch, limit=None):
    """Run `conflict_paths.main` in this process, in the repo's checkout."""
    import conflict_paths
    monkeypatch.chdir(repo.path)
    if limit is not None:
        monkeypatch.setattr(conflict_paths, "REBUILD_LIMIT_SECONDS", limit)
    yield conflict_paths


def call(module, argv, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    old_stdin = sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(argv)
    finally:
        sys.stdin = old_stdin
    return code, out.getvalue(), err.getvalue()


def _alive(pid: int) -> bool:
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():
        try:
            state = stat.read_text().rsplit(")", 1)[1].split()[0]
        except (OSError, IndexError):
            return False
        return state not in ("Z", "X")
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


SLEEPER = "sleep 5 & echo $! > {pidfile}; wait"


# ==========================================================================
# undeclared and current: prepare touches nothing
# ==========================================================================
def _snapshot(repo: Repo):
    return (repo.head(), repo.status(), repo.merging(), repo.git("diff", "--cached"))


def test_no_declaration_on_the_base_answers_undeclared_and_touches_nothing(tmp_path):
    repo = round_repo(tmp_path, base_files={"x.txt": "0\n"},
                      main_files={"x.txt": "main\n"},
                      branch_files={"x.txt": "branch\n"})
    before = _snapshot(repo)
    got = repo.prepare()
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "undeclared"
    assert got.report is None
    assert _snapshot(repo) == before


def test_a_declaration_on_the_branch_alone_is_not_read(tmp_path):
    repo = round_repo(tmp_path,
                      base_files={"design/app.pen": pen(drawing("t1", "TabItem"))},
                      main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11))},
                      branch_files={"design/app.pen": pen(drawing("t1", "TabItem", width=12))},
                      branch_decl=design_decl())
    before = _snapshot(repo)
    got = repo.prepare()
    assert got.answer == "undeclared"
    assert got.report is None
    assert _snapshot(repo) == before


def test_a_branch_that_already_holds_the_base_answers_current(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    repo.git("merge", "-q", "-X", "ours", "--no-edit", "main")
    before = _snapshot(repo)
    assert not (repo.path / ".git" / "MERGE_HEAD").exists()
    got = repo.prepare()
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "current"
    assert got.report is None
    assert _snapshot(repo) == before
    assert not (repo.path / ".git" / "MERGE_HEAD").exists()


# ==========================================================================
# drawings
# ==========================================================================
def test_one_drawing_changed_on_different_lines_by_both_sides_stops(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab"))},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11), drawing("e1", "EventsTab"))},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem", color="blue"), drawing("e1", "EventsTab"))})
    # git itself merges this file without a conflict
    probe = Repo(tmp_path / "probe")
    _git(tmp_path, "clone", "-q", str(repo.path), str(probe.path))
    probe.git("config", "user.email", "x@example.invalid")
    probe.git("config", "user.name", "x")
    probe.git("checkout", "-q", "feature")
    assert subprocess.run(["git", "merge", "--no-commit", "origin/main"],  # nosec B603 B607
                          cwd=str(probe.path), capture_output=True).returncode == 0
    head = repo.head()
    got = repo.prepare()
    assert got.answer == "stop"
    assert got.cause() == "drawings"
    assert "design/app.pen" in got.report and "TabItem" in got.report
    assert "EventsTab" not in got.report
    assert repo.head() == head and not repo.merging()
    assert repo.status() == ""


def test_two_different_drawings_merged_by_git_are_verified_and_committed(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab"))},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11), drawing("e1", "EventsTab"))},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab", color="blue"))})
    head = repo.head()
    got = repo.prepare()
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "committed", got.report
    assert repo.git("rev-parse", "HEAD^1") == head
    assert repo.git("rev-parse", "HEAD^2") == repo.git("rev-parse", "main")
    merged = json.loads(repo.git("show", "HEAD:design/app.pen"))
    by_id = {d["id"]: d for d in merged["children"]}
    assert by_id["t1"]["width"] == 11
    assert by_id["e1"]["color"] == "blue"
    assert repo.git("log", "-1", "--format=%s") == "merge: resolve conflicts with main (round 1)"
    # the record holds the verified copy, and guard passes it
    record = repo.record()
    assert record["paths"]["design/app.pen"] == repo.blob("HEAD", "design/app.pen")
    assert repo.guard(repo.head(), head).returncode == 0


def test_without_drawings_declared_both_sides_changing_a_design_source_stops(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(drawings=False),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab"))},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11), drawing("e1", "EventsTab"))},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab", color="blue"))})
    head = repo.head()
    got = repo.prepare()
    assert got.answer == "stop"
    assert got.cause() == "drawings"
    assert "design/app.pen" in got.report
    assert "could not be read" in got.report
    assert repo.head() == head and not repo.merging()


def test_a_design_copy_that_does_not_parse_cannot_be_verified(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab"))},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11), drawing("e1", "EventsTab"))},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab")).replace('"version": "1.0",', '"version": "1.0",,')})
    got = repo.prepare()
    assert got.answer == "stop" and got.cause() == "drawings"
    assert "could not be read" in got.report


def test_a_top_level_key_both_sides_changed_is_not_verified(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"), theme="light")},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem"), theme="dark")},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem"), theme="blue")})
    got = repo.prepare()
    assert got.answer == "stop" and got.cause() == "drawings"


def test_drawing_rules_read_directly():
    import conflict_paths
    spec = DRAWINGS
    base = json.loads(pen(drawing("a", "A"), drawing("b", "B"), drawing("c", "C")))
    ours = json.loads(pen(drawing("a", "A", width=1), drawing("b", "B"), drawing("n", "New", width=1)))
    theirs = json.loads(pen(drawing("a", "A", width=2), drawing("c", "C", width=3),
                            drawing("n", "New", width=2)))
    # a: both changed differently; b: theirs removed, ours kept (fine); c: ours
    # removed, theirs changed (both); n: both added with different content
    names = conflict_paths.drawings_changed_on_both(base, ours, theirs, spec)
    assert names == ["A", "C", "New"]
    same = json.loads(pen(drawing("a", "A", width=5)))
    assert conflict_paths.drawings_changed_on_both(
        json.loads(pen(drawing("a", "A"))), same, same, spec) == []
    # a drawing with no name is named by its id
    nameless = {"children": [{"id": "z9", "w": 1}]}
    assert conflict_paths.drawings_changed_on_both(
        {"children": [{"id": "z9", "w": 0}]}, nameless,
        {"children": [{"id": "z9", "w": 2}]}, spec) == ["z9"]


def test_verified_requires_the_merged_copy_to_hold_exactly_each_sides_drawings():
    import conflict_paths
    spec = DRAWINGS
    base = json.loads(pen(drawing("a", "A"), drawing("b", "B")))
    ours = json.loads(pen(drawing("a", "A", width=1), drawing("b", "B")))
    theirs = json.loads(pen(drawing("a", "A"), drawing("b", "B", width=2)))
    good = json.loads(pen(drawing("a", "A", width=1), drawing("b", "B", width=2)))
    assert conflict_paths.verify_drawings(base, ours, theirs, good, spec)
    lost = json.loads(pen(drawing("a", "A", width=1), drawing("b", "B")))
    assert not conflict_paths.verify_drawings(base, ours, theirs, lost, spec)
    extra = json.loads(pen(drawing("a", "A", width=1), drawing("b", "B", width=2), drawing("x", "X")))
    assert not conflict_paths.verify_drawings(base, ours, theirs, extra, spec)
    assert not conflict_paths.verify_drawings(base, ours, theirs, good, None)
    assert not conflict_paths.verify_drawings(base, ours, theirs, ["not", "an", "object"], spec)


def test_an_unmerged_design_source_stops_and_names_its_drawings(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"))},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11))},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem", width=12))})
    head = repo.head()
    got = repo.prepare()
    assert got.answer == "stop" and got.cause() == "drawings"
    assert "TabItem" in got.report
    assert repo.head() == head and not repo.merging() and repo.status() == ""
    assert not (repo.path / ".git" / RECORD_NAME).exists()


# ==========================================================================
# generated files
# ==========================================================================
def test_a_generated_only_conflict_is_rebuilt_and_committed(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    head = repo.head()
    got = repo.prepare()
    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "committed", got.report
    assert repo.git("log", "-1", "--format=%s") == "merge: resolve conflicts with main (round 1)"
    assert repo.git("show", "HEAD:build/out.txt") == "rebuilt"
    blob = repo.blob("HEAD", "build/out.txt")
    assert blob not in (repo.blob(head, "build/out.txt"), repo.blob("main", "build/out.txt"))
    assert repo.git("show", "HEAD:src/a.txt") == "a2" and repo.git("show", "HEAD:src/b.txt") == "b2"
    record = repo.record()
    assert record["parents"] == [head, repo.git("rev-parse", "main")]
    assert record["paths"] == {"build/out.txt": blob}
    assert got.report is not None and not STOP_RE.match(got.first_line())


def test_a_rebuild_that_writes_nothing_never_commits_a_sides_copy(tmp_path):
    repo = generated_only(tmp_path, "true")
    head = repo.head()
    got = repo.prepare()
    assert got.answer == "stop" and got.cause() == "rebuild"
    assert "build/out.txt" in got.report
    assert "did not rewrite" in got.report
    assert repo.head() == head and not repo.merging()


def test_a_generated_file_merged_cleanly_but_changed_on_both_sides_is_in_play(tmp_path):
    lines = [f"line {i}\n" for i in range(12)]
    main_lines, branch_lines = list(lines), list(lines)
    main_lines[1] = "main\n"
    branch_lines[9] = "branch\n"
    repo = round_repo(
        tmp_path, decl=gen_decl("true"),
        base_files={"build/out.txt": "".join(lines)},
        main_files={"build/out.txt": "".join(main_lines)},
        branch_files={"build/out.txt": "".join(branch_lines)})
    head = repo.head()
    got = repo.prepare()
    assert got.answer == "stop" and got.cause() == "rebuild"
    assert "did not rewrite" in got.report and "build/out.txt" in got.report
    assert repo.head() == head and not repo.merging()


def test_a_generated_file_only_one_side_changed_is_not_rebuilt(tmp_path):
    marker = tmp_path / "rebuild-ran"
    repo = round_repo(
        tmp_path, decl=gen_decl(write_cmd("build/out.txt", "rebuilt\n", marker)),
        base_files={"build/out.txt": "v0\n", "src/a.txt": "a\n"},
        main_files={"build/out.txt": "v-main\n"},
        branch_files={"src/a.txt": "a-branch\n"})
    got = repo.prepare()
    assert got.answer == "committed", got.report
    assert not marker.exists()
    assert repo.git("show", "HEAD:build/out.txt") == "v-main"
    assert repo.guard(repo.head(), repo.git("rev-parse", "HEAD^1")).returncode == 0


def test_a_rebuild_that_exits_non_zero_stops(tmp_path):
    repo = generated_only(tmp_path, "echo the build broke here; exit 3")
    head = repo.head()
    got = repo.prepare()
    assert got.answer == "stop" and got.cause() == "rebuild"
    assert "build/out.txt" in got.report
    assert "failed" in got.report
    assert "the build broke here" in got.report
    assert repo.head() == head and not repo.merging()


def test_a_rebuild_report_quotes_only_the_last_twenty_lines(tmp_path):
    repo = generated_only(tmp_path, "for i in $(seq 1 40); do echo out-$i; done; exit 1")
    got = repo.prepare()
    assert got.cause() == "rebuild"
    assert "out-40" in got.report and "out-21" in got.report
    assert "out-20\n" not in got.report


# ==========================================================================
# the rebuild limit
# ==========================================================================
def test_the_rebuild_limit_is_540_seconds_below_the_agents_600():
    import conflict_paths
    assert conflict_paths.REBUILD_LIMIT_SECONDS == 540
    assert conflict_paths.REBUILD_LIMIT_SECONDS < 600
    assert "540 seconds" in DOC.read_text(encoding="utf-8")


def test_prepare_stops_a_rebuild_past_the_limit_with_its_whole_group(tmp_path, monkeypatch):
    pidfile = tmp_path / "pid"
    repo = generated_only(tmp_path, SLEEPER.format(pidfile=shlex.quote(str(pidfile))))
    head = repo.head()
    env, report = tmp_path / "env", tmp_path / "report"
    with in_process(repo, monkeypatch, limit=1) as cp:
        started = time.monotonic()
        code, _, err = call(cp, ["prepare", "--base", "main", "--round", "1",
                                 "--env-out", str(env), "--report-out", str(report)])
        took = time.monotonic() - started
    assert code == 0, err
    assert took < 4.5
    assert env.read_text().strip() == "CONFLICT_PATHS=stop"
    text = report.read_text()
    assert STOP_RE.match(text).group(3) == "rebuild"
    assert "ran past the 1-second limit" in text
    pid = int(pidfile.read_text().strip())
    time.sleep(0.2)
    assert not _alive(pid)
    assert repo.head() == head and not repo.merging()


def _partial_with_conflicted_other(tmp: Path, rebuild: str, name="repo") -> Repo:
    """A generated file and an undeclared file both conflict."""
    return round_repo(
        tmp, name=name, decl=gen_decl(rebuild),
        base_files={"build/out.txt": "v0\n", "notes.txt": "n0\n"},
        main_files={"build/out.txt": "v-main\n", "notes.txt": "n-main\n"},
        branch_files={"build/out.txt": "v-branch\n", "notes.txt": "n-branch\n"})


def test_rebuild_step_past_the_limit_exits_1_and_keeps_the_merge(tmp_path, monkeypatch):
    pidfile = tmp_path / "pid"
    repo = _partial_with_conflicted_other(tmp_path, SLEEPER.format(pidfile=shlex.quote(str(pidfile))))
    assert repo.prepare().answer == "partial"
    repo.write({"notes.txt": "n-both\n"})
    repo.git("add", "notes.txt")
    with in_process(repo, monkeypatch, limit=1) as cp:
        code, out, err = call(cp, ["rebuild", "--base", "main"])
    assert code == 1
    assert "ran past the 1-second limit" in out + err
    assert repo.merging()
    assert repo.read("notes.txt") == "n-both\n"
    assert not _alive(int(pidfile.read_text().strip()))


def test_check_rebuild_past_the_limit_exits_1(tmp_path, monkeypatch):
    repo = Repo(tmp_path / "repo")
    _init(repo.path)
    repo.write({DECL_PATH: json.dumps(gen_decl("sleep 5")), "build/out.txt": "x\n"})
    repo.commit()
    with in_process(repo, monkeypatch, limit=1) as cp:
        code, out, err = call(cp, ["check", "--rebuild"])
    assert code == 1
    assert "conflict-paths: rebuild ran past the 1s limit" in out + err
    assert "conflict-paths: the working tree is left as the rebuild left it" in err


def test_check_rebuild_that_fails_says_the_tree_is_left_as_it_left_it(tmp_path):
    repo = Repo(tmp_path / "repo")
    _init(repo.path)
    repo.write({DECL_PATH: json.dumps(gen_decl("echo boom; exit 1")),
                "build/out.txt": "x\n"})
    repo.commit()
    proc = repo.run("check", "--rebuild")
    assert proc.returncode == 1
    assert "boom" in proc.stderr
    assert "conflict-paths: the working tree is left as the rebuild left it" in proc.stderr


def test_check_rebuild_that_passes_prints_how_long_it_took(tmp_path):
    repo = Repo(tmp_path / "repo")
    _init(repo.path)
    repo.write({DECL_PATH: json.dumps(gen_decl(write_cmd("build/out.txt", "x\n"))),
                "build/out.txt": "x\n"})
    repo.commit()
    proc = repo.run("check", "--rebuild")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert re.search(r"conflict-paths: rebuild took \d+s of the 540s limit", proc.stdout)


# ==========================================================================
# the base name in the merge message
# ==========================================================================
def _cloned(tmp: Path, base_branch: str) -> Repo:
    """A checkout cloned from a bare origin, on `feature` cut from `base_branch`."""
    seed = generated_only(tmp, write_cmd("build/out.txt", "rebuilt\n"), name="seed")
    if base_branch != "main":
        seed.git("branch", "-f", base_branch, "main")
    bare = tmp / "origin.git"
    _git(tmp, "clone", "-q", "--bare", str(seed.path), str(bare))
    work = Repo(tmp / "work")
    _git(tmp, "clone", "-q", str(bare), str(work.path))
    work.git("config", "user.email", "bot@example.invalid")
    work.git("config", "user.name", "bureau bot")
    work.git("config", "commit.gpgsign", "false")
    work.git("checkout", "-q", "feature")
    return work


def test_base_origin_main_commits_with_main(tmp_path):
    repo = _cloned(tmp_path, "main")
    got = repo.prepare(base="origin/main", round_=2)
    assert got.answer == "committed", got.report
    assert repo.git("log", "-1", "--format=%s") == "merge: resolve conflicts with main (round 2)"


def test_a_stacked_base_keeps_its_own_name(tmp_path):
    repo = _cloned(tmp_path, "agent/DRE-1-x")
    got = repo.prepare(base="origin/agent/DRE-1-x", round_=2)
    assert got.answer == "committed", got.report
    assert repo.git("log", "-1", "--format=%s") == \
        "merge: resolve conflicts with agent/DRE-1-x (round 2)"


def test_base_name_strips_one_origin_only():
    import conflict_paths
    assert conflict_paths.base_name("origin/main") == "main"
    assert conflict_paths.base_name("main") == "main"
    assert conflict_paths.base_name("origin/origin/x") == "origin/x"


# ==========================================================================
# a source in conflict is never rebuilt from its markers
# ==========================================================================
def test_a_source_in_conflict_leaves_the_rebuild_to_the_agent(tmp_path):
    marker = tmp_path / "rebuild-ran"
    repo = icons_repo(tmp_path, marker)
    head = repo.head()
    got = repo.prepare()
    assert got.answer == "partial", got.report
    assert not marker.exists()
    assert sorted(repo.unmerged()) == ["build/icons.json", "src/icons.txt"]
    assert repo.merging() and repo.head() == head
    assert not got.first_line().startswith("✋ conflict-stop")
    assert "src/icons.txt" in got.report and "build/icons.json" in got.report
    assert "conflict_paths.py rebuild --base main" in got.report
    record = repo.record()
    assert record["paths"]["build/icons.json"] == "pending"
    assert record["agent_paths"] == ["src/icons.txt"]

    # before the source is resolved: refused, nothing run
    proc = repo.run("rebuild", "--base", "main")
    assert proc.returncode == 1
    assert "src/icons.txt" in proc.stdout + proc.stderr
    assert not marker.exists()

    # staged, but still holding a marker line: refused, nothing run
    repo.git("add", "src/icons.txt")
    proc = repo.run("rebuild", "--base", "main")
    assert proc.returncode == 1
    assert "src/icons.txt" in proc.stdout + proc.stderr
    assert not marker.exists()

    # resolved and staged: rebuilt from the resolved source
    repo.write({"src/icons.txt": RESOLVED_ICONS})
    repo.git("add", "src/icons.txt")
    proc = repo.run("rebuild", "--base", "main")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert marker.exists()
    assert repo.git("show", ":build/icons.json") + "\n" == icons_json(RESOLVED_ICONS.split())
    assert repo.record()["paths"]["build/icons.json"] == repo.git("rev-parse", ":build/icons.json")
    repo.git("commit", "-q", "--no-edit")
    proc = repo.guard(repo.head(), head)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("side", ["ours", "theirs"])
def test_skipping_the_rebuild_is_refused_by_guard(tmp_path, side):
    marker = tmp_path / "rebuild-ran"
    repo = icons_repo(tmp_path, marker)
    head = repo.head()
    assert repo.prepare().answer == "partial"
    repo.write({"src/icons.txt": RESOLVED_ICONS})
    repo.git("checkout", f"--{side}", "--", "build/icons.json")
    repo.git("add", "src/icons.txt", "build/icons.json")
    repo.git("commit", "-q", "--no-edit")
    merge = repo.head()
    proc = repo.guard(merge, head)
    assert proc.returncode == 1
    assert (f"conflict-paths: guard refused {merge[:8]} — build/icons.json: "
            "left for the rebuild and never rebuilt") in proc.stderr.splitlines()


def test_a_failed_rebuild_step_keeps_the_agents_resolution(tmp_path):
    marker = tmp_path / "rebuild-ran"
    repo = icons_repo(tmp_path, marker,
                      rebuild="echo icon tool crashed; exit 1")
    assert repo.prepare().answer == "partial"
    repo.write({"src/icons.txt": RESOLVED_ICONS})
    repo.git("add", "src/icons.txt")
    proc = repo.run("rebuild", "--base", "main")
    assert proc.returncode == 1
    assert "icon tool crashed" in proc.stdout + proc.stderr
    assert repo.merging()
    assert repo.read("src/icons.txt") == RESOLVED_ICONS


def _merge_state(repo: Repo):
    return (repo.head(), repo.git("rev-parse", "MERGE_HEAD"), repo.status(),
            repo.git("diff", "--cached"))


def test_prepare_refuses_a_merge_someone_else_left_in_progress(tmp_path):
    """A merge started by hand and resolved by taking the base's side whole
    is never adopted, committed and answered `committed` as this round's."""
    repo = round_repo(tmp_path, decl={"design_sources": [], "generated": []},
                      base_files={"src.txt": "0\n"},
                      main_files={"src.txt": "main\n"},
                      branch_files={"src.txt": "feature\n"})
    repo.git("merge", "--no-commit", "--no-ff", "main", check=False)
    assert repo.merging()
    repo.git("checkout", "--theirs", "--", "src.txt")
    repo.git("add", "src.txt")
    before = _merge_state(repo)
    got = repo.prepare()
    assert got.proc.returncode == 2, got.proc.stdout + got.proc.stderr
    assert "a merge is already in progress" in got.proc.stderr
    assert got.env is None and got.report is None
    assert _merge_state(repo) == before


def test_prepare_run_again_on_its_own_partial_merge_keeps_the_agents_work(tmp_path):
    repo = _partial_with_conflicted_other(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    assert repo.prepare().answer == "partial"
    record = repo.record()
    repo.write({"notes.txt": "n-both\n"})
    repo.git("add", "notes.txt")
    before = _merge_state(repo)
    got = repo.prepare()
    assert got.proc.returncode == 2, got.proc.stdout + got.proc.stderr
    assert "a merge is already in progress" in got.proc.stderr
    assert got.env is None
    assert _merge_state(repo) == before
    assert repo.read("notes.txt") == "n-both\n"
    assert repo.record() == record


def test_rebuild_step_with_no_generated_path_in_play_changes_nothing(tmp_path):
    repo = round_repo(
        tmp_path, decl=gen_decl("false"),
        base_files={"notes.txt": "n0\n", "build/out.txt": "x\n"},
        main_files={"notes.txt": "n-main\n"},
        branch_files={"notes.txt": "n-branch\n"})
    assert repo.prepare().answer == "partial"
    repo.write({"notes.txt": "n-both\n"})
    repo.git("add", "notes.txt")
    before = (repo.status(), repo.git("diff", "--cached"))
    proc = repo.run("rebuild", "--base", "main")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (repo.status(), repo.git("diff", "--cached")) == before


# ==========================================================================
# check
# ==========================================================================
def _check_repo(tmp: Path, decl) -> Repo:
    repo = Repo(tmp / "repo")
    _init(repo.path)
    files = {"README.md": "x\n"}
    if decl is not None:
        files[DECL_PATH] = decl if isinstance(decl, str) else json.dumps(decl)
    repo.write(files)
    repo.commit()
    return repo


@pytest.mark.parametrize("decl, words", [
    ({"design_sources": [], "generated": [], "colour": 1}, "colour"),
    ({"design_sources": [], "generated": ["build/"]}, "rebuild"),
    ({"design_sources": "design/", "generated": []}, "design_sources"),
    ({"design_sources": [], "generated": [3], "rebuild": "x"}, "generated"),
    ("{not json", "JSON"),
    ([], "object"),
    ({"design_sources": [], "generated": [], "drawings": {"list": "c"}}, "drawings"),
])
def test_check_names_what_is_wrong(tmp_path, decl, words):
    repo = _check_repo(tmp_path, decl)
    proc = repo.run("check")
    assert proc.returncode == 1
    assert words in proc.stdout + proc.stderr
    assert DECL_PATH in proc.stdout + proc.stderr


def test_check_passes_a_valid_file_and_no_file(tmp_path):
    repo = _check_repo(tmp_path, gen_decl("make gen", design_sources=["design/*.pen"],
                                          drawings=DRAWINGS))
    assert repo.run("check").returncode == 0
    other = _check_repo(tmp_path / "none", None)
    assert other.run("check").returncode == 0
    assert other.run("check", "--repo-root", str(repo.path)).returncode == 0


def test_check_repo_root_reads_that_directory(tmp_path):
    bad = _check_repo(tmp_path, {"generated": [], "design_sources": [], "x": 1})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    proc = subprocess.run([sys.executable, str(SCRIPT), "check", "--repo-root", str(bad.path)],  # nosec B603
                          cwd=str(elsewhere), capture_output=True, text=True)
    assert proc.returncode == 1


def test_prepare_against_a_broken_declaration_stops_with_its_cause(tmp_path):
    repo = round_repo(tmp_path, decl={"design_sources": [], "generated": ["build/"]},
                      base_files={"x.txt": "0\n"}, main_files={"x.txt": "m\n"},
                      branch_files={"x.txt": "b\n"})
    head = repo.head()
    got = repo.prepare()
    assert got.answer == "stop" and got.cause() == "declaration"
    assert DECL_PATH in got.report and "rebuild" in got.report
    assert repo.head() == head and not repo.merging() and repo.status() == ""


def test_check_rebuild_names_a_file_the_command_left_missing_or_changed(tmp_path):
    repo = _check_repo(tmp_path, gen_decl(write_cmd("build/a.txt", "A\n")))
    repo.write({"build/a.txt": "A\n", "build/b.txt": "B\n"})
    repo.commit()
    proc = repo.run("check", "--rebuild")
    assert proc.returncode == 1
    assert "build/b.txt" in proc.stdout + proc.stderr
    assert "build/a.txt" not in proc.stdout + proc.stderr

    changed = _check_repo(tmp_path / "c", gen_decl(write_cmd("build/a.txt", "other\n")))
    changed.write({"build/a.txt": "A\n"})
    changed.commit()
    proc = changed.run("check", "--rebuild")
    assert proc.returncode == 1
    assert "build/a.txt" in proc.stdout + proc.stderr


def test_check_rebuild_passes_a_byte_for_byte_rebuild_and_refuses_a_dirty_tree(tmp_path):
    repo = _check_repo(tmp_path, gen_decl(write_cmd("build/a.txt", "A\n")))
    repo.write({"build/a.txt": "A\n"})
    repo.commit()
    proc = repo.run("check", "--rebuild")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    repo.write({"README.md": "edited\n"})
    proc = repo.run("check", "--rebuild")
    assert proc.returncode == 1
    assert "not clean" in proc.stdout + proc.stderr


# ==========================================================================
# guard
# ==========================================================================
def _hand_merge(repo: Repo, take: str, paths) -> str:
    """Merge main by hand, taking one side's copy of each path whole."""
    repo.git("merge", "--no-commit", "--no-ff", "main", check=False)
    for p in paths:
        repo.git("checkout", f"--{take}", "--", p)
        repo.git("add", p)
    repo.git("commit", "-q", "--no-edit")
    return repo.head()


def test_guard_refuses_a_generated_file_holding_a_parents_blob(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    start = repo.head()
    assert repo.prepare().answer == "committed"
    assert repo.guard(repo.head(), start).returncode == 0
    # the same two parents, the generated file taken whole from one side
    repo.git("reset", "-q", "--hard", start)
    for side in ("ours", "theirs"):
        merge = _hand_merge(repo, side, ["build/out.txt"])
        proc = repo.guard(merge, start)
        assert proc.returncode == 1
        assert proc.stderr.splitlines() == [
            f"conflict-paths: guard refused {merge[:8]} — build/out.txt: "
            "not the copy the declared merge recorded"]
        repo.git("reset", "-q", "--hard", start)


def test_guard_refuses_a_merge_with_no_record(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    start = repo.head()
    merge = _hand_merge(repo, "theirs", ["build/out.txt"])
    proc = repo.guard(merge, start)
    assert proc.returncode == 1
    assert proc.stderr.splitlines() == [
        f"conflict-paths: guard refused {merge[:8]} — build/out.txt: "
        "no record of the declared merge"]
    # a branch the remote does not have: every merge since the base
    proc = repo.guard(merge)
    assert proc.returncode == 1


def test_guard_refuses_a_conflicted_design_source_merged_by_hand(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"))},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11))},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem", width=12))})
    start = repo.head()
    assert repo.prepare().answer == "stop"
    merge = _hand_merge(repo, "ours", ["design/app.pen"])
    proc = repo.guard(merge, start)
    assert proc.returncode == 1
    assert f"{merge[:8]} — design/app.pen: no record of the declared merge" in proc.stderr


def test_guard_refuses_a_design_source_git_merged_but_not_as_verified(tmp_path):
    repo = round_repo(
        tmp_path, decl=design_decl(),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab")),
                    "notes.txt": "n0\n"},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11), drawing("e1", "EventsTab")),
                    "notes.txt": "n-main\n"},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem"), drawing("e1", "EventsTab", color="blue")),
                      "notes.txt": "n-branch\n"})
    start = repo.head()
    got = repo.prepare()
    assert got.answer == "partial", got.report
    assert repo.record()["paths"]["design/app.pen"] == repo.git("rev-parse", ":design/app.pen")
    repo.write({"notes.txt": "n-both\n"})
    # the branch's copy taken whole: git had merged it, so take it from HEAD
    repo.git("checkout", "HEAD", "--", "design/app.pen")
    repo.git("add", "notes.txt", "design/app.pen")
    repo.git("commit", "-q", "--no-edit")
    merge = repo.head()
    proc = repo.guard(merge, start)
    assert proc.returncode == 1
    assert (f"conflict-paths: guard refused {merge[:8]} — design/app.pen: "
            "not the copy the declared merge recorded") in proc.stderr.splitlines()


def test_guard_passes_a_merge_already_on_the_remote(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    start = repo.head()
    merge = _hand_merge(repo, "theirs", ["build/out.txt"])
    repo.write({"later.txt": "x\n"})
    later = repo.commit("later")
    assert repo.guard(later, merge).returncode == 0
    assert start != merge


def test_guard_passes_any_merge_without_a_declaration_on_the_base(tmp_path):
    repo = round_repo(tmp_path, base_files={"build/out.txt": "0\n"},
                      main_files={"build/out.txt": "m\n"},
                      branch_files={"build/out.txt": "b\n"})
    start = repo.head()
    merge = _hand_merge(repo, "theirs", ["build/out.txt"])
    proc = repo.guard(merge, start)
    assert proc.returncode == 0, proc.stderr


def test_guard_fails_open_when_git_cannot_read(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    proc = repo.guard("1" * 40, "2" * 40)
    assert proc.returncode == 0
    assert any(l.startswith("conflict-paths: guard could not read")
               for l in (proc.stdout + proc.stderr).splitlines())


# -- merges the base already has (DRE-12797) ---------------------------------
def _older_merge_on_main(repo: Repo) -> str:
    """Give `main` a merge of its own that touched build/out.txt: another
    pull request's conflict round, long since merged. Returns that merge."""
    repo.git("checkout", "-q", "-b", "other", "main~1")
    repo.write({"build/out.txt": "v-other\n"})
    repo.commit("other work")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "--no-commit", "--no-ff", "other", check=False)
    repo.write({"build/out.txt": "v-main-and-other\n"})
    older = repo.commit("merge other")
    repo.git("checkout", "-q", "feature")
    return older


def _takes_in_older_merge(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    start = repo.head()
    older = _older_merge_on_main(repo)
    return repo, start, older


def _refusal(merge, why) -> str:
    return f"conflict-paths: guard refused {merge[:8]} — build/out.txt: {why}"


def test_guard_passes_a_declared_merge_that_took_in_an_older_merge_on_main(tmp_path):
    repo, start, older = _takes_in_older_merge(tmp_path)
    assert repo.prepare().answer == "committed"
    # the older merge is in the pushed range, and this run has no record of it
    assert older in repo.git("rev-list", "--merges", f"{start}..HEAD").split()
    proc = repo.guard(repo.head(), start)
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""


@pytest.mark.parametrize("side", ["ours", "theirs"])
@pytest.mark.parametrize("recorded, why", [
    ("none", "no record of the declared merge"),
    ("pending", "left for the rebuild and never rebuilt"),
    ("differs", "not the copy the declared merge recorded")])
def test_guard_still_refuses_this_runs_merge_beside_an_older_one_on_main(
        tmp_path, side, recorded, why):
    repo, start, _older = _takes_in_older_merge(tmp_path)
    if recorded != "none":
        assert repo.prepare().answer == "committed"
        repo.git("reset", "-q", "--hard", start)
    if recorded == "pending":
        record = repo.record()
        record["paths"]["build/out.txt"] = "pending"
        (repo.path / ".git" / RECORD_NAME).write_text(json.dumps(record))
    merge = _hand_merge(repo, side, ["build/out.txt"])
    proc = repo.guard(merge, start)
    assert proc.returncode == 1
    # its own merge, and only its own merge
    assert proc.stderr.splitlines() == [_refusal(merge, why)]


def test_guard_with_a_base_behind_the_real_one_excuses_only_what_it_holds(tmp_path):
    repo, start, older = _takes_in_older_merge(tmp_path)
    repo.git("branch", "stale", "main")
    # the real main moves on to a second merge the stale copy does not hold
    repo.git("checkout", "-q", "-b", "third", "main~1")
    repo.write({"build/out.txt": "v-third\n"})
    repo.commit("third work")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "--no-commit", "--no-ff", "third", check=False)
    repo.write({"build/out.txt": "v-main-and-third\n"})
    newer = repo.commit("merge third")
    repo.git("checkout", "-q", "feature")
    merge = _hand_merge(repo, "theirs", ["build/out.txt"])

    proc = repo.guard(merge, start, base="stale")
    assert proc.returncode == 1
    no_record = "no record of the declared merge"
    assert sorted(proc.stderr.splitlines()) == sorted(
        [_refusal(merge, no_record), _refusal(newer, no_record)])
    assert older[:8] not in proc.stderr
    # the same push against the real main: this run's merge alone
    proc = repo.guard(merge, start)
    assert proc.returncode == 1
    assert proc.stderr.splitlines() == [_refusal(merge, no_record)]


@pytest.mark.parametrize("history", ["missing", "corrupt"])
def test_guard_still_refuses_when_the_bases_history_cannot_be_read(tmp_path, history):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    start = repo.head()
    merge = _hand_merge(repo, "theirs", ["build/out.txt"])
    tree = repo.git("rev-parse", "main^{tree}")
    who = "bot <bot@example.invalid> 4000000000 +0000"

    def commit_on(parent):
        return repo.git("hash-object", "-t", "commit", "-w", "--literally", "--stdin",
                        input=f"tree {tree}\nparent {parent}\nauthor {who}\n"
                              f"committer {who}\n\nmain\n")

    # a base whose own tree reads, on top of history that does not
    parent = "1" * 40
    if history == "corrupt":
        parent = commit_on(repo.git("rev-parse", "main"))
        loose = repo.path / ".git" / "objects" / parent[:2] / parent[2:]
        loose.chmod(0o644)
        loose.write_bytes(b"not an object")
    proc = repo.guard(merge, start, base=commit_on(parent))
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr.splitlines() == [
        _refusal(merge, "no record of the declared merge")]


# -- the base is the commit recorded before the run -------------------------
UNUSABLE_BASES = {
    "empty": "", "a branch name": "main", "a remote ref": "origin/main",
    "a full ref": "refs/remotes/origin/main",
    "short": "1234abcd", "not in the checkout": "1" * 40, "upper case": "A" * 40}


@pytest.mark.parametrize("base", UNUSABLE_BASES.values(), ids=UNUSABLE_BASES.keys())
def test_guard_judges_every_merge_without_a_usable_recorded_base(tmp_path, base):
    repo, start, older = _takes_in_older_merge(tmp_path)
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    assert repo.prepare().answer == "committed"
    proc = repo.guard_raw(repo.head(), start, base)
    assert proc.returncode == 1, proc.stderr
    # this run's recorded merge passes; the other has no record
    refused = [l for l in proc.stderr.splitlines() if "guard refused" in l]
    assert refused == [_refusal(older, "no record of the declared merge")]


@pytest.mark.parametrize("base", UNUSABLE_BASES.values(), ids=UNUSABLE_BASES.keys())
def test_guard_without_a_usable_recorded_base_still_reads_the_declaration(tmp_path, base):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    start = repo.head()
    merge = _hand_merge(repo, "theirs", ["build/out.txt"])
    repo.git("update-ref", "refs/remotes/origin/main", merge)
    for remote in (start, None):
        proc = repo.guard_raw(merge, remote, base)
        assert proc.returncode == 1, proc.stderr
        assert _refusal(merge, "no record of the declared merge") in proc.stderr.splitlines()


def test_guard_without_a_usable_recorded_base_passes_what_has_nothing_to_judge(tmp_path):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    start = repo.head()
    repo.write({"later.txt": "x\n"})
    assert repo.guard_raw(repo.commit("later"), start, "").returncode == 0
    undeclared = round_repo(tmp_path, name="undeclared", base_files={"build/out.txt": "0\n"},
                            main_files={"build/out.txt": "m\n"},
                            branch_files={"build/out.txt": "b\n"})
    start = undeclared.head()
    merge = _hand_merge(undeclared, "theirs", ["build/out.txt"])
    assert undeclared.guard_raw(merge, start, "").returncode == 0


@pytest.mark.parametrize("extra", ["replace", "grafts"])
def test_guard_refuses_a_checkout_that_replaces_commits(tmp_path, extra):
    repo = generated_only(tmp_path, write_cmd("build/out.txt", "rebuilt\n"))
    start, base = repo.head(), repo.git("rev-parse", "main")
    merge = _hand_merge(repo, "theirs", ["build/out.txt"])
    if extra == "replace":
        repo.git("replace", "--graft", base, merge)
    else:
        info = repo.path / ".git" / "info"
        info.mkdir(exist_ok=True)
        (info / "grafts").write_text(f"{base} {merge}\n")
    for given in (base, "main", ""):
        proc = repo.guard_raw(merge, start, given)
        assert proc.returncode == 1, proc.stderr
        [line] = proc.stderr.splitlines()
        assert line.startswith("conflict-paths: this checkout ")
        assert {"replace": f"refs/replace/{base}", "grafts": "info/grafts"}[extra] in line
        assert "Remove" in line and "run again" in line


def test_guard_passes_an_empty_grafts_file(tmp_path):
    repo, start, _older = _takes_in_older_merge(tmp_path)
    assert repo.prepare().answer == "committed"
    info = repo.path / ".git" / "info"
    info.mkdir(exist_ok=True)
    (info / "grafts").write_text("# none\n\n")
    proc = repo.guard(repo.head(), start)
    assert (proc.returncode, proc.stderr) == (0, "")


def test_guard_refuses_when_the_replace_refs_cannot_be_listed(tmp_path, monkeypatch):
    repo, start, _older = _takes_in_older_merge(tmp_path)
    assert repo.prepare().answer == "committed"
    head, base = repo.head(), repo.git("rev-parse", "main")
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text('#!/bin/sh\ncase " $* " in *" for-each-ref "*) exit 128;; esac\n'
                    f'exec {shlex.quote(shutil.which("git"))} "$@"\n')
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim.parent}{os.pathsep}{os.environ['PATH']}")
    proc = repo.guard_raw(head, start, base)
    assert proc.returncode == 1, proc.stderr
    [line] = proc.stderr.splitlines()
    assert line.startswith("conflict-paths: this checkout ") and "run again" in line


def test_every_read_the_guard_makes_leaves_the_commit_graph_out(tmp_path, monkeypatch):
    repo, start, _older = _takes_in_older_merge(tmp_path)
    assert repo.prepare().answer == "committed"
    log = tmp_path / "git.log"
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {shlex.quote(str(log))}\n'
                    f'exec {shlex.quote(shutil.which("git"))} "$@"\n')
    shim.chmod(0o755)
    head, base = repo.head(), repo.git("rev-parse", "main")
    monkeypatch.setenv("PATH", f"{shim.parent}{os.pathsep}{os.environ['PATH']}")
    assert repo.guard_raw(head, start, base).returncode == 0
    calls = log.read_text().splitlines()
    assert any(" rev-list " in f" {c} " for c in calls), calls
    assert [c for c in calls if not c.startswith("-c core.commitGraph=false ")] == []


# -- every history: nothing the ref's own declaration refuses is passed ------
def _load_script():
    spec = importlib.util.spec_from_file_location("conflict_paths_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _History:
    """Commits written straight to the object store, no working tree."""
    PATHS = ("art/x", "design/x")
    DECLS = (None, ["art/"], ["design/"], ["art/", "design/"], "broken")

    def __init__(self, path: Path, seed: int):
        self.rng, self.repo, self.files, self.n = random.Random(seed), Repo(path), {}, 0
        _init(path)
        self.pushed = self.base = self.root = self.commit({p: "0" for p in self.PATHS})

    def commit(self, files, *parents) -> str:
        self.n += 1
        repo, rows = self.repo, []
        for name, text in files.items():
            if text is not None:
                blob = repo.git("hash-object", "-w", "--stdin", input=text)
                rows.append(f"100644 {blob}\t{name}\n")
        repo.git("read-tree", "--empty")
        repo.git("update-index", "--add", "--index-info", input="".join(rows))
        args = [a for p in parents for a in ("-p", p)]
        sha = repo.git("commit-tree", repo.git("write-tree"), *args, "-m", f"c{self.n}")
        self.files[sha] = files
        return sha

    def edit(self, parent, declares=False) -> str:
        files = dict(self.files[parent])
        files[self.rng.choice(self.PATHS)] = f"edit {self.n}"
        if declares:
            decl = self.rng.choice(self.DECLS)
            files[DECL_PATH] = decl if decl in (None, "broken") else json.dumps(
                {"design_sources": decl, "generated": []})
        return self.commit(files, parent)

    def merge(self, a, b) -> str:
        """Each path is one side's whole copy, or a third text."""
        files = dict(self.files[self.rng.choice((a, b))])
        for p in self.PATHS:
            files[p] = self.rng.choice((self.files[a][p], self.files[b][p], f"both {self.n}"))
        return self.commit(files, a, b)


@pytest.mark.parametrize("seed", range(12))
def test_guard_refuses_every_merge_the_refs_own_declaration_refuses(tmp_path, seed, monkeypatch):
    cp, h = _load_script(), _History(tmp_path / "r", seed)
    rng, repo = h.rng, h.repo
    start = h.edit(h.edit(h.root))
    base = h.edit(h.root, declares=True)
    base = h.merge(base, h.edit(h.root))
    recorded, head, made, seen = base, start, [], [base]
    for _ in range(6):
        act = rng.choice(("edit", "merge", "merge", "aside", "gains", "gains", "rewritten"))
        if act == "edit":
            head = h.edit(head)
        elif act == "merge":
            head = h.merge(head, rng.choice(seen))
            made.append(head)
        elif act == "aside":
            made.append(h.merge(rng.choice(seen), h.edit(h.root)))
            head = h.merge(head, made[-1])
            made.append(head)
        else:
            base = h.edit(base if act == "gains" else h.root, declares=True)
            seen.append(base)
    repo.git("update-ref", "refs/remotes/origin/main", rng.choice((base, base, rng.choice(made or seen))))
    if rng.random() < 0.3:
        repo.git("update-ref", "refs/heads/origin/main", h.edit(base, declares=True))

    # judged by the declaration `origin/main` reads, with nothing left out
    monkeypatch.chdir(repo.path)
    text = cp.declaration_at(repo.git("rev-parse", "origin/main"))
    expected = set()
    if text not in (None, b"broken"):
        expected = set(cp.guard_refusals(cp.parse_declaration(text), None, made, str(repo.path)))
    full = "refs/remotes/origin/main"
    for current, given in ((full, recorded), (full, full), (None, "origin/main")):
        if current:
            monkeypatch.setenv("CURRENT_BASE_REF", current)
        else:
            monkeypatch.delenv("CURRENT_BASE_REF", raising=False)
        proc = repo.guard_raw(head, start, given)
        assert expected <= set(proc.stderr.splitlines()), (current, given)
        assert proc.returncode == 1 or not expected, (current, given)


# ==========================================================================
# the three stop reports
# ==========================================================================
def _attempt_strings() -> list:
    import fix_budget
    import fix_convergence
    strings = [label for label, _ in fix_budget.BUDGETS.values()]
    strings.append(fix_convergence.NO_PROGRESS)
    assert all(strings)
    return strings


def _three_reports(tmp: Path) -> dict:
    drawings = round_repo(
        tmp, name="d", decl=design_decl(),
        base_files={"design/app.pen": pen(drawing("t1", "TabItem"))},
        main_files={"design/app.pen": pen(drawing("t1", "TabItem", width=11))},
        branch_files={"design/app.pen": pen(drawing("t1", "TabItem", width=12))})
    rebuild = generated_only(tmp, "echo nope; exit 2", name="r")
    declaration = round_repo(tmp, name="c", decl={"generated": [], "design_sources": [], "x": 1},
                             base_files={"a": "0\n"}, main_files={"a": "m\n"},
                             branch_files={"a": "b\n"})
    out = {}
    for cause, repo in (("drawings", drawings), ("rebuild", rebuild),
                        ("declaration", declaration)):
        got = repo.prepare()
        assert got.answer == "stop"
        m = STOP_RE.match(got.first_line())
        assert m, got.first_line()
        assert m.group(1) == repo.head()[:8]
        assert m.group(2) == repo.git("rev-parse", "main")[:8]
        assert m.group(3) == cause
        out[cause] = got.report
    return out


def test_the_three_stop_reports(tmp_path):
    reports = _three_reports(tmp_path)
    assert "by hand" in reports["drawings"]
    for cause in ("rebuild", "declaration"):
        assert "by hand" not in reports[cause]
        assert "new commit" in reports[cause]
    assert "not a design conflict" in reports["rebuild"]
    assert "540" in reports["rebuild"] or "failed" in reports["rebuild"]
    for cause, text in reports.items():
        for s in _attempt_strings():
            assert s not in text, (cause, s)


def test_a_partial_and_a_committed_report_hold_no_attempt_string(tmp_path):
    marker = tmp_path / "m"
    partial = icons_repo(tmp_path, marker, name="p").prepare()
    committed = generated_only(tmp_path, write_cmd("build/out.txt", "r\n"), name="c").prepare()
    for got in (partial, committed):
        assert got.answer in ("partial", "committed")
        for s in _attempt_strings():
            assert s not in got.report


# ==========================================================================
# standing
# ==========================================================================
WORKER = "agent-bureau-bot[bot]"
HEAD = "a1b2c3d4" + "0" * 32
BASE = "e5f6a7b8" + "0" * 32


def _comment(body, login=WORKER):
    return {"user": {"login": login}, "body": body}


def _standing(tmp: Path, comments, head=HEAD, base=BASE, login=WORKER) -> str:
    f = tmp / "comments.json"
    f.write_text(json.dumps([comments[:1], comments[1:]]))
    proc = subprocess.run([sys.executable, str(SCRIPT), "standing", "--comments-file", str(f),  # nosec B603
                           "--worker-login", login, "--head", head, "--base-sha", base],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def test_standing_drawings_stands_for_its_head_whatever_the_base(tmp_path):
    comments = [_comment("hello"),
                _comment(f"✋ conflict-stop @{HEAD[:8]} on {BASE[:8]} — drawings: main and this branch")]
    assert _standing(tmp_path, comments) == "yes drawings"
    assert _standing(tmp_path, comments, base="9" * 40) == "yes drawings"
    assert _standing(tmp_path, comments, head="9" * 40) == "no"


@pytest.mark.parametrize("cause", ["rebuild", "declaration"])
def test_standing_rebuild_and_declaration_stand_for_head_and_base(tmp_path, cause):
    comments = [_comment(f"✋ conflict-stop @{HEAD[:8]} on {BASE[:8]} — {cause}: words"),
                _comment("later")]
    assert _standing(tmp_path, comments) == f"yes {cause}"
    assert _standing(tmp_path, comments, base="9" * 40) == "no"
    assert _standing(tmp_path, comments, head="9" * 40) == "no"


def test_standing_reads_only_the_workers_comments(tmp_path):
    comments = [_comment(f"✋ conflict-stop @{HEAD[:8]} on {BASE[:8]} — drawings: x",
                         login="some-other-bot[bot]"),
                _comment("x")]
    assert _standing(tmp_path, comments) == "no"


def _standing_any_bot(tmp: Path, comments, head=HEAD, base=BASE) -> str:
    f = tmp / "comments.json"
    f.write_text(json.dumps([comments]))
    proc = subprocess.run([sys.executable, str(SCRIPT), "standing", "--comments-file", str(f),  # nosec B603
                           "--any-bot", "--head", head, "--base-sha", base],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def _typed(body, login, kind):
    return {"user": {"login": login, "type": kind}, "body": body,
            "author_association": "MEMBER" if kind == "User" else "NONE"}


def test_standing_any_bot_reads_a_stop_from_every_pool_slot(tmp_path):
    # DRE-10638: the stop is posted on the pool-selected token, so its author
    # is whichever slot ran the round — read by user.type, the DRE-7506 way.
    line = f"✋ conflict-stop @{HEAD[:8]} on {BASE[:8]} — drawings: x"
    for login in ("agent-bureau-bot[bot]", "agent-bureau-bot-2[bot]",
                  "agent-bureau-bot-3[bot]", "agent-bureau-bot-4[bot]"):
        assert _standing_any_bot(tmp_path, [_typed(line, login, "Bot")]) == "yes drawings", login


@pytest.mark.parametrize("cause", ["rebuild", "declaration"])
def test_standing_any_bot_still_follows_head_and_base(tmp_path, cause):
    comments = [_typed(f"✋ conflict-stop @{HEAD[:8]} on {BASE[:8]} — {cause}: w",
                       "agent-bureau-bot-3[bot]", "Bot")]
    assert _standing_any_bot(tmp_path, comments) == f"yes {cause}"
    assert _standing_any_bot(tmp_path, comments, base="9" * 40) == "no"
    assert _standing_any_bot(tmp_path, comments, head="9" * 40) == "no"


def test_standing_any_bot_never_reads_a_persons_comment(tmp_path):
    line = f"✋ conflict-stop @{HEAD[:8]} on {BASE[:8]} — drawings: x"
    for comment in (_typed(line, "a-person", "User"),
                    _typed(line, "agent-bureau-bot[bot]", "User"),
                    {"user": {"login": "agent-bureau-bot[bot]"}, "body": line},
                    {"body": line}):
        assert _standing_any_bot(tmp_path, [comment]) == "no", comment


def test_standing_takes_exactly_one_way_of_reading_the_author(tmp_path):
    f = tmp_path / "comments.json"
    f.write_text("[[]]")
    base_args = [sys.executable, str(SCRIPT), "standing", "--comments-file", str(f),
                 "--head", HEAD, "--base-sha", BASE]
    for extra in ([], ["--any-bot", "--worker-login", WORKER]):
        proc = subprocess.run(base_args + extra, capture_output=True, text=True)  # nosec B603
        assert proc.returncode == 2, (extra, proc.stdout, proc.stderr)


# ==========================================================================
# the document
# ==========================================================================
def test_the_document_states_the_contract():
    text = DOC.read_text(encoding="utf-8")
    for words in (DECL_PATH, "base branch", "540 seconds", "check --rebuild",
                  "600", "rebuild --base", "drawings", "declaration",
                  "DRE-10648", "update-branch", "merge gate", "stale-merge-ref",
                  "hygiene", "`design_sources`", "`generated`", "`rebuild`",
                  "timeout: 600000", "a merge is already in progress",
                  "writes nothing to `--env-out`", "merge commits only",
                  "order of the drawings", "--any-bot", "`user.type`"):
        assert words in text, words
    assert re.search(r"^#+ .*server-side merge reads it first", text, re.M | re.I)
    assert "```json" in text
    lowered = text.lower()
    assert "never loses a drawing" not in lowered
    assert "never lose a drawing" not in lowered
