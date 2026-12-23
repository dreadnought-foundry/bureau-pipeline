"""One reader answers whether a server-side merge would merge a declared
drawing both sides changed (DRE-10895, epic DRE-10648).

`scripts/server_merge_check.py` reads, for one pull request and without a
checkout, the base's `.github/bureau/conflict-paths.json` and two compare
listings: what the head changed since the merge base, and what the base
changed since it. It answers `clear`, `declined` or `unknown`. Every case here
drives `decide` through a stub `read` that serves `gh api` answers from a
table and records each endpoint it was asked for; the CLI case runs the
script as a file with a stub `gh` first on `PATH`.

Run: python3 -m pytest tests/test_server_merge_check.py -v
"""

from __future__ import annotations

import base64
import json
import os
import stat
import subprocess  # nosec B404 — the script under test, an argv list
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "server_merge_check.py"
sys.path.insert(0, str(SCRIPTS))

import conflict_paths  # noqa: E402
import server_merge_check as smc  # noqa: E402

REPO = "acme/widgets"
BASE = "main"
HEAD = "a" * 40

DECL_ENDPOINT = f"repos/{REPO}/contents/.github/bureau/conflict-paths.json?ref={BASE}"
HEAD_SIDE = f"repos/{REPO}/compare/{BASE}...{HEAD}"
BASE_SIDE = f"repos/{REPO}/compare/{HEAD}...{BASE}"

DECLARATION = {"design_sources": ["design/app.pen"], "generated": ["web/build/"],
               "rebuild": "make build"}

COMPARE_AT_CAP = ("server-merge: PR #7 — GitHub lists only its first 300 changed "
                  "files, so whether a declared drawing changed on both sides "
                  "cannot be read without a checkout; GitHub's server-side merge "
                  "was not made, and the pull request is left to the conflict "
                  "round (DRE-10648)")
BOTH_SIDES_DESIGN = ("server-merge: PR #7 — design/app.pen, a declared design "
                     "source, changed on both sides since the merge base; "
                     "GitHub's server-side merge was not made, and the pull "
                     "request is left to the conflict round (DRE-10648)")


def contents(doc) -> dict:
    raw = doc if isinstance(doc, (bytes, str)) else json.dumps(doc)
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    return {"type": "file", "encoding": "base64",
            "content": base64.b64encode(raw).decode("ascii")}


def entry(path, sha="1" * 40, status="modified", previous=None) -> dict:
    out = {"filename": path, "sha": sha, "status": status}
    if previous is not None:
        out["previous_filename"] = previous
    return out


def filler(n: int, prefix: str = "src/f") -> list:
    return [entry(f"{prefix}{i:04d}.py", sha=f"{i:040d}") for i in range(n)]


class Stub:
    """A `read` serving a table of endpoint -> JSON (or an exception)."""

    def __init__(self, table: dict):
        self.table = table
        self.reads: list = []

    def __call__(self, endpoint: str):
        self.reads.append(endpoint)
        if endpoint not in self.table:
            raise AssertionError(f"unexpected read {endpoint!r}")
        value = self.table[endpoint]
        if isinstance(value, Exception):
            raise value
        return value


def stub(head_files, base_files, declaration=DECLARATION) -> Stub:
    return Stub({DECL_ENDPOINT: contents(declaration),
                 HEAD_SIDE: {"files": head_files},
                 BASE_SIDE: {"files": base_files}})


def decide(s: Stub) -> smc.Answer:
    return smc.decide(REPO, BASE, HEAD, s)


# --------------------------------------------------------------------------
# changed on both sides
# --------------------------------------------------------------------------
def test_a_design_source_changed_on_both_sides_is_declined():
    answer = decide(stub([entry("design/app.pen", sha="b" * 40)],
                         [entry("design/app.pen", sha="c" * 40)]))
    assert answer.kind == "declined"
    assert answer.cause == "changed-on-both-sides"
    assert answer.path == "design/app.pen"
    assert answer.paths == ["design/app.pen"]
    assert answer.path_kind == "design"


def test_a_generated_file_changed_on_both_sides_counts_as_much():
    answer = decide(stub([entry("web/build/index.html", sha="b" * 40)],
                         [entry("web/build/index.html", sha="c" * 40)]))
    assert answer.kind == "declined"
    assert answer.cause == "changed-on-both-sides"
    assert answer.path == "web/build/index.html"
    assert answer.path_kind == "generated"


def test_paths_are_every_declared_path_sorted_and_path_is_the_first():
    head = [entry("web/build/index.html", sha="b" * 40),
            entry("design/app.pen", sha="b" * 40), entry("README.md", sha="b" * 40)]
    base = [entry("design/app.pen", sha="c" * 40),
            entry("web/build/index.html", sha="c" * 40), entry("README.md", sha="c" * 40)]
    answer = decide(stub(head, base))
    assert answer.paths == ["design/app.pen", "web/build/index.html"]
    assert answer.path == "design/app.pen"
    assert answer.path_kind == "design"


def test_declared_on_one_compare_only_is_clear():
    answer = decide(stub([entry("design/app.pen", sha="b" * 40)],
                         [entry("README.md", sha="c" * 40)]))
    assert answer.kind == "clear"
    assert answer.cause is None and answer.path is None and answer.paths == []


def test_both_entries_with_the_same_sha_is_clear():
    answer = decide(stub([entry("design/app.pen", sha="b" * 40)],
                         [entry("design/app.pen", sha="b" * 40)]))
    assert answer.kind == "clear"


def test_both_entries_removed_is_clear():
    answer = decide(stub([entry("design/app.pen", sha="0" * 40, status="removed")],
                         [entry("design/app.pen", sha="0" * 40, status="removed")]))
    assert answer.kind == "clear"


def test_removed_on_one_side_and_changed_on_the_other_is_declined():
    answer = decide(stub([entry("design/app.pen", sha="b" * 40, status="removed")],
                         [entry("design/app.pen", sha="b" * 40)]))
    assert answer.kind == "declined"
    assert answer.path == "design/app.pen"


def test_a_path_renamed_away_on_one_side_and_changed_on_the_other_is_declined():
    head = [entry("design/old.pen", sha="b" * 40, status="renamed",
                  previous="design/app.pen")]
    base = [entry("design/app.pen", sha="c" * 40)]
    answer = decide(stub(head, base))
    assert answer.kind == "declined"
    assert answer.cause == "changed-on-both-sides"
    assert answer.path == "design/app.pen"
    assert answer.path_kind == "design"


def test_the_filename_entry_decides_over_a_renames_previous_filename():
    # Head archives the drawing and adds a new one at the same path; the base
    # changes it to exactly the content head archived. The `added` entry's
    # `filename` decides, so the path is changed on both sides.
    head = [entry("design/archive.pen", sha="c" * 40, status="renamed",
                  previous="design/app.pen"),
            entry("design/app.pen", sha="b" * 40, status="added")]
    base = [entry("design/app.pen", sha="c" * 40)]
    answer = decide(stub(head, base))
    assert answer.kind == "declined"
    assert answer.path == "design/app.pen"


def test_the_match_is_conflict_paths_own(monkeypatch):
    s = stub([entry("design/app.pen", sha="b" * 40)],
             [entry("design/app.pen", sha="c" * 40)])
    assert decide(s).kind == "declined"
    monkeypatch.setattr(conflict_paths, "matches", lambda path, pattern: False)
    assert decide(stub([entry("design/app.pen", sha="b" * 40)],
                       [entry("design/app.pen", sha="c" * 40)])).kind == "clear"


def test_the_declaration_is_parsed_by_conflict_paths(monkeypatch):
    seen = []
    real = conflict_paths.parse_declaration

    def spy(text):
        seen.append(text)
        return real(text)

    monkeypatch.setattr(conflict_paths, "parse_declaration", spy)
    decide(stub([entry("design/app.pen")], [entry("design/app.pen")]))
    assert seen and json.loads(seen[0]) == DECLARATION


# --------------------------------------------------------------------------
# the declaration read
# --------------------------------------------------------------------------
def test_no_declaration_is_clear_after_exactly_one_read():
    s = Stub({DECL_ENDPOINT: smc.NotFound("gh: Not Found (HTTP 404)")})
    answer = decide(s)
    assert answer.kind == "clear"
    assert s.reads == [DECL_ENDPOINT]


def test_a_declaration_conflict_paths_refuses_is_unknown():
    s = Stub({DECL_ENDPOINT: contents('{"design_sources": "design/app.pen"}')})
    answer = decide(s)
    assert answer.kind == "unknown"
    assert answer.cause is None and answer.path is None
    assert "declaration" in answer.reason
    assert "conflict-paths.json" in answer.reason
    assert s.reads == [DECL_ENDPOINT]


def test_a_declaration_read_that_fails_is_unknown():
    s = Stub({DECL_ENDPOINT: smc.Unreadable("gh: Server Error (HTTP 502)")})
    answer = decide(s)
    assert answer.kind == "unknown"
    assert "could not be read" in answer.reason
    assert "conflict-paths.json" in answer.reason


@pytest.mark.parametrize("side", [BASE_SIDE, HEAD_SIDE])
def test_a_compare_read_that_fails_is_unknown_and_names_it(side):
    s = stub([entry("design/app.pen", sha="b" * 40)],
             [entry("design/app.pen", sha="c" * 40)])
    s.table[side] = smc.Unreadable("gh: Server Error (HTTP 502)")
    answer = decide(s)
    assert answer.kind == "unknown"
    assert "could not be read" in answer.reason
    assert side.split("/compare/")[1] in answer.reason


def test_a_404_on_a_compare_is_unknown_never_clear():
    s = stub([entry("design/app.pen", sha="b" * 40)],
             [entry("design/app.pen", sha="c" * 40)])
    s.table[BASE_SIDE] = smc.NotFound("gh: Not Found (HTTP 404)")
    assert decide(s).kind == "unknown"


def test_a_compare_without_a_files_list_is_unknown():
    s = stub([], [])
    s.table[BASE_SIDE] = {"status": "diverged"}
    assert decide(s).kind == "unknown"


def test_a_contents_answer_without_base64_content_names_the_base64_content():
    # GitHub answers a file over 1 MB with `encoding: none` and empty content.
    s = Stub({DECL_ENDPOINT: {"type": "file", "encoding": "none", "content": ""}})
    answer = decide(s)
    assert answer.kind == "unknown"
    assert "base64" in answer.reason


# --------------------------------------------------------------------------
# the order of the reads, and the 300-file cap
# --------------------------------------------------------------------------
def test_a_large_pull_request_already_up_to_date_is_clear_without_its_head_read():
    head = filler(299) + [entry("design/app.pen", sha="b" * 40)]
    assert len(head) == smc.CAP == 300
    s = stub(head, [])
    answer = decide(s)
    assert answer.kind == "clear"
    assert s.reads == [DECL_ENDPOINT, BASE_SIDE]


def test_an_empty_head_side_is_clear():
    s = stub([], [entry("design/app.pen", sha="c" * 40)])
    answer = decide(s)
    assert answer.kind == "clear"
    assert s.reads == [DECL_ENDPOINT, BASE_SIDE, HEAD_SIDE]


def test_a_capped_head_side_and_a_base_side_naming_no_declared_path_is_clear():
    answer = decide(stub(filler(300), [entry("README.md", sha="c" * 40)]))
    assert answer.kind == "clear"


def test_a_capped_base_side_and_a_head_side_naming_no_declared_path_is_clear():
    answer = decide(stub([entry("README.md", sha="c" * 40)], filler(300)))
    assert answer.kind == "clear"


def test_a_capped_head_side_without_the_drawing_the_base_changed_is_declined_at_cap():
    answer = decide(stub(filler(300), [entry("design/app.pen", sha="c" * 40)]))
    assert answer.kind == "declined"
    assert answer.cause == "compare-at-cap"
    assert answer.path is None and answer.paths == [] and answer.path_kind is None
    assert smc.log_line(7, answer) == COMPARE_AT_CAP


def test_both_sides_capped_with_no_declared_path_is_declined_at_cap():
    answer = decide(stub(filler(300), filler(300, prefix="lib/g")))
    assert answer.kind == "declined"
    assert answer.cause == "compare-at-cap"
    assert answer.path is None
    assert smc.log_line(7, answer) == COMPARE_AT_CAP


def test_a_match_inside_a_capped_list_is_certain():
    head = filler(299) + [entry("design/app.pen", sha="b" * 40)]
    answer = decide(stub(head, [entry("design/app.pen", sha="c" * 40)]))
    assert answer.kind == "declined"
    assert answer.cause == "changed-on-both-sides"
    assert answer.path == "design/app.pen"


def test_the_cap_never_answers_unknown():
    cases = [
        (filler(300), [entry("design/app.pen", sha="c" * 40)]),
        (filler(300), filler(300, prefix="lib/g")),
        (filler(299) + [entry("design/app.pen", sha="b" * 40)], []),
        (filler(300), [entry("README.md", sha="c" * 40)]),
        (filler(299) + [entry("design/app.pen", sha="b" * 40)],
         [entry("design/app.pen", sha="c" * 40)]),
    ]
    for head, base in cases:
        assert decide(stub(head, base)).kind != "unknown"


# --------------------------------------------------------------------------
# the log line
# --------------------------------------------------------------------------
def test_the_log_line_for_a_design_source_is_the_contracts_sentence():
    answer = decide(stub([entry("design/app.pen", sha="b" * 40)],
                         [entry("design/app.pen", sha="c" * 40)]))
    assert smc.log_line(7, answer) == BOTH_SIDES_DESIGN
    assert smc.log_line(7, answer).startswith(smc.LOG_PREFIX + " ")
    assert smc.LOG_PREFIX == "server-merge:"


def test_the_log_line_names_a_generated_file_and_counts_the_rest():
    head = [entry("web/build/index.html", sha="b" * 40), entry("web/build/a.js", sha="b" * 40),
            entry("web/build/b.js", sha="b" * 40)]
    base = [entry("web/build/index.html", sha="c" * 40), entry("web/build/a.js", sha="c" * 40),
            entry("web/build/b.js", sha="c" * 40)]
    answer = decide(stub(head, base))
    assert smc.log_line(12, answer) == (
        "server-merge: PR #12 — web/build/a.js (and 2 more declared path(s)), a "
        "declared generated file, changed on both sides since the merge base; "
        "GitHub's server-side merge was not made, and the pull request is left "
        "to the conflict round (DRE-10648)")


@pytest.mark.parametrize("kind", ["clear", "unknown"])
def test_log_line_refuses_an_answer_that_is_not_declined(kind):
    with pytest.raises(ValueError):
        smc.log_line(7, smc.Answer(kind))


def test_the_reason_is_one_line_for_every_answer():
    answers = [
        decide(stub([entry("design/app.pen", sha="b" * 40)],
                    [entry("design/app.pen", sha="c" * 40)])),
        decide(stub(filler(300), filler(300, prefix="lib/g"))),
        decide(stub([], [])),
        decide(Stub({DECL_ENDPOINT: contents("{\n not json")})),
    ]
    for answer in answers:
        assert answer.reason and "\n" not in answer.reason


# --------------------------------------------------------------------------
# gh_read, the default read
# --------------------------------------------------------------------------
def write_gh(bin_dir: Path, table: dict) -> Path:
    """A `gh` that answers `gh api <endpoint>` off `table`; a missing endpoint
    is `gh: Not Found (HTTP 404)`, exit 1, the way gh reports GitHub's 404.
    Every argv it is called with is appended to `calls.log` beside it."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "table.json").write_text(json.dumps(table), encoding="utf-8")
    gh = bin_dir / "gh"
    gh.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import json, sys
        from pathlib import Path
        here = Path(__file__).resolve().parent
        with open(here / "calls.log", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(sys.argv[1:]) + "\\n")
        table = json.loads((here / "table.json").read_text(encoding="utf-8"))
        args = sys.argv[1:]
        if len(args) != 2 or args[0] != "api":
            sys.stderr.write("gh: unexpected argv\\n")
            sys.exit(1)
        value = table.get(args[1])
        if value is None:
            sys.stderr.write("gh: Not Found (HTTP 404)\\n")
            sys.exit(1)
        if value == "FAIL":
            sys.stderr.write("gh: Server Error (HTTP 502)\\n")
            sys.exit(1)
        sys.stdout.write(json.dumps(value))
        """), encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return gh


def criterion_table() -> dict:
    return {DECL_ENDPOINT: contents(DECLARATION),
            HEAD_SIDE: {"files": [entry("design/app.pen", sha="b" * 40)]},
            BASE_SIDE: {"files": [entry("design/app.pen", sha="c" * 40)]}}


def test_gh_read_answers_json_raises_not_found_and_unreadable(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    write_gh(bin_dir, {"repos/x/y": {"ok": 1}, "repos/x/broken": "FAIL"})
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    assert smc.gh_read("repos/x/y") == {"ok": 1}
    with pytest.raises(smc.NotFound):
        smc.gh_read("repos/x/missing")
    with pytest.raises(smc.Unreadable):
        smc.gh_read("repos/x/broken")
    assert not issubclass(smc.NotFound, smc.Unreadable)
    calls = (bin_dir / "calls.log").read_text(encoding="utf-8").splitlines()
    assert json.loads(calls[0]) == ["api", "repos/x/y"]


def test_gh_read_without_gh_is_unreadable(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(smc.Unreadable):
        smc.gh_read("repos/x/y")


# --------------------------------------------------------------------------
# the CLI
# --------------------------------------------------------------------------
def run_cli(tmp_path, table, *args):
    bin_dir = tmp_path / "bin"
    write_gh(bin_dir, table)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    return subprocess.run([sys.executable, str(SCRIPT), *args],  # nosec B603
                          capture_output=True, text=True, env=env, cwd=str(tmp_path),
                          timeout=60)


def parse_lines(stdout: str) -> dict:
    out = {}
    for line in stdout.splitlines():
        key, _, value = line.partition("=")
        out[key] = value
    return out


def test_the_cli_prints_the_declined_answer_and_its_line(tmp_path):
    proc = run_cli(tmp_path, criterion_table(), "decide", "--repo", REPO,
                   "--base", BASE, "--head", HEAD, "--pr", "7")
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    assert lines[0] == "answer=declined"
    assert "cause=changed-on-both-sides" in lines
    assert "path=design/app.pen" in lines
    assert "kind=design" in lines
    assert f"line={BOTH_SIDES_DESIGN}" in lines
    assert [line.split("=")[0] for line in lines] == [
        "answer", "cause", "path", "kind", "reason", "line"]


def test_the_cli_without_pr_prints_no_line(tmp_path):
    proc = run_cli(tmp_path, criterion_table(), "decide", "--repo", REPO,
                   "--base", BASE, "--head", HEAD)
    assert proc.returncode == 0, proc.stderr
    assert "line" not in parse_lines(proc.stdout)
    assert parse_lines(proc.stdout)["answer"] == "declined"


def test_the_cli_answers_clear_on_no_declaration_with_empty_fields(tmp_path):
    proc = run_cli(tmp_path, {}, "decide", "--repo", REPO, "--base", BASE,
                   "--head", HEAD, "--pr", "7")
    assert proc.returncode == 0, proc.stderr
    got = parse_lines(proc.stdout)
    assert got["answer"] == "clear"
    assert got["cause"] == "" and got["path"] == "" and got["kind"] == ""
    assert got["reason"]
    assert "line" not in got


def test_the_cli_exits_0_on_unknown(tmp_path):
    table = criterion_table()
    table[BASE_SIDE] = "FAIL"
    proc = run_cli(tmp_path, table, "decide", "--repo", REPO, "--base", BASE,
                   "--head", HEAD)
    assert proc.returncode == 0, proc.stderr
    assert parse_lines(proc.stdout)["answer"] == "unknown"


def test_the_cli_exits_2_on_bad_usage(tmp_path):
    proc = run_cli(tmp_path, {}, "decide", "--repo", REPO, "--base", BASE)
    assert proc.returncode == 2
    proc = run_cli(tmp_path, {}, "decide", "--repo", REPO, "--base", BASE,
                   "--head", HEAD, "--pr", "seven")
    assert proc.returncode == 2
