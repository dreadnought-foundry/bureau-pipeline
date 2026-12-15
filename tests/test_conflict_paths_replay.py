"""Replays of the two DeltaSolv conflict rounds DRE-10607 was cut from.

On 2026-12-13 the fix agent's conflict rounds on DeltaSolv PR #193 and PR #194
settled design files by taking one whole side. They dropped a `TabItem`'s icon
order, two Events tab marks and the branch's own exported screen pictures, and
hand-merged a generated file; the designer found and repaired every loss by
hand. These tests rebuild both shapes in a scratch repository and run
`scripts/conflict_paths.py prepare` on them as the round would.

* DRE-10554's shape: `main` and the branch both change the drawing named
  `TabItem` in `design/app.pen`. The round stops for a designer, merges
  nothing and names the file and the drawing.
* DRE-10540's shape: only a declared generated file conflicts. The round
  deletes it, runs the declared rebuild and commits the bytes the rebuild
  wrote, never either side's copy.

Run: python3 -m pytest tests/test_conflict_paths_replay.py -v
"""

from __future__ import annotations

import json
import shlex
import subprocess  # nosec B404 — the rebuild probe below, an argv list
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_conflict_paths import (  # noqa: E402
    PY, STOP_RE, design_decl, drawing, gen_decl, pen, round_repo,
)


def test_dre_10554_both_sides_change_tabitem_and_the_round_stops(tmp_path):
    base = pen(drawing("tab-1", "TabItem", icons=["home", "events", "profile"]),
               drawing("evt-1", "Events tab"))
    on_main = pen(drawing("tab-1", "TabItem", icons=["home", "profile", "events"]),
                  drawing("evt-1", "Events tab"))
    on_branch = pen(drawing("tab-1", "TabItem", icons=["events", "home", "profile"]),
                    drawing("evt-1", "Events tab"))
    repo = round_repo(
        tmp_path,
        decl=design_decl(generated=["design/exports/"],
                         rebuild="true"),
        base_files={"design/app.pen": base},
        main_files={"design/app.pen": on_main},
        branch_files={"design/app.pen": on_branch})
    head = repo.head()

    got = repo.prepare()

    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "stop"
    assert repo.head() == head
    probe = subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"],  # nosec B603 B607
                           cwd=str(repo.path), capture_output=True)
    assert probe.returncode != 0, "a merge is still in progress"
    assert repo.status() == ""
    first = got.first_line()
    assert first.startswith("✋ conflict-stop @")
    assert STOP_RE.match(first).group(3) == "drawings"
    assert "design/app.pen" in got.report
    assert "TabItem" in got.report
    assert "Events tab" not in got.report


BUILD_CSS = '''\
import pathlib
out = []
for p in sorted(pathlib.Path("tokens").glob("*.txt")):
    out.append(":root { --%s: %s; }" % (p.stem, p.read_text().strip()))
pathlib.Path("web/src/tokens.css").write_text("/* generated */\\n" + "\\n".join(out) + "\\n")
'''


def _css(**tokens) -> str:
    return "/* generated */\n" + "".join(
        f":root {{ --{k}: {v}; }}\n" for k, v in sorted(tokens.items()))


def test_dre_10540_only_a_generated_file_conflicts_and_it_is_rebuilt(tmp_path):
    rebuild = f"{PY} tools/build_css.py"
    repo = round_repo(
        tmp_path,
        decl=gen_decl(rebuild, generated=["web/src/tokens.css"],
                      design_sources=["design/"], drawings={"list": "children",
                                                            "id": "id", "name": "name"}),
        base_files={"tools/build_css.py": BUILD_CSS, "tokens/accent.txt": "blue\n",
                    "tokens/surface.txt": "white\n",
                    "web/src/tokens.css": _css(accent="blue", surface="white")},
        main_files={"tokens/accent.txt": "teal\n",
                    "web/src/tokens.css": _css(accent="teal", surface="white")},
        branch_files={"tokens/surface.txt": "ivory\n",
                      "web/src/tokens.css": _css(accent="blue", surface="ivory")})
    head = repo.head()
    main = repo.git("rev-parse", "main")

    got = repo.prepare()

    assert got.proc.returncode == 0, got.proc.stderr
    assert got.answer == "committed", got.report
    assert repo.git("log", "-1", "--format=%s") == "merge: resolve conflicts with main (round 1)"
    assert repo.git("rev-parse", "HEAD^1") == head
    assert repo.git("rev-parse", "HEAD^2") == main
    committed = repo.blob("HEAD", "web/src/tokens.css")
    assert committed != repo.blob(head, "web/src/tokens.css")
    assert committed != repo.blob(main, "web/src/tokens.css")
    # what the declared rebuild writes from the merged sources
    expected = _css(accent="teal", surface="ivory")
    assert repo.git("show", "HEAD:web/src/tokens.css") + "\n" == expected
    expected_blob = repo.git("hash-object", "--stdin", input=expected)
    assert committed == expected_blob
    assert json.loads(repo.git("show", "main:.github/bureau/conflict-paths.json"))["rebuild"] == rebuild
    assert shlex.split(rebuild)[0] == sys.executable
