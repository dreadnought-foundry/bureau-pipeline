"""agent-bureau's generated project list needs no test commit of its own
(DRE-12539).

The console opens a pull request when a project is archived or deleted, and all
it changes in `console/backend/project_listing.py` is the generated region.
agent-bureau's lint job proves that region on every pull request with
`make sync-mirrors CHECK=1`. So the check accepts that one file's region, and
only in agent-bureau: nothing proves it anywhere else.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_tdd_commits as tdd  # noqa: E402

AGENT_BUREAU = "dreadnought-foundry/agent-bureau"
LISTING = "console/backend/project_listing.py"
BEGIN = "# BEGIN generated project-listing mirror — DO NOT EDIT BY HAND."
END = "# END generated project-listing mirror"


def listing(marks='    "shop": "archived",\n', *, begin=BEGIN, end=END, below="LIMIT = 5\n"):
    return ('"""Which projects the lists leave out."""\n\n'
            f"{begin}\nLISTING_MARKS = {{\n{marks}}}\n{end}\n\n{below}")


BEFORE = listing()
AFTER = listing('    "shop": "deleted",\n    "trial": "archived",\n')


def judged(repo, *, path=LISTING, before=BEFORE, after=AFTER):
    commit = {"sha": "a" * 40, "subject": "chore: archive a project",
              "paths": [path], "sources": {path: (before, after)}}
    marked = tdd.mark_agent_bureau_regions([commit], repo)
    return tdd.commit_categories(marked[0])


def test_a_change_inside_the_region_is_not_code_in_agent_bureau():
    assert judged(AGENT_BUREAU) == {"docs"}


@pytest.mark.parametrize("repo", [
    None, "", "agent-bureau", "dreadnought-foundry/bureau-pipeline",
    "dreadnought-foundry/helm", "someone/agent-bureau",
    "dreadnought-foundry/agent-bureau-demo", " dreadnought-foundry/agent-bureau",
])
def test_the_same_change_is_code_in_any_other_project_or_with_none_named(repo):
    assert judged(repo) == {"code"}


@pytest.mark.parametrize("after", [
    listing(below="LIMIT = 6\n"),
    listing('    "shop": "deleted",\n', below="LIMIT = 6\n"),
    listing(begin=BEGIN + " "),
    listing(end=END + " now"),
    listing(end="# the end"),
    listing(begin="# BEGIN generated repo mirror", end="# END generated repo mirror"),
    listing('    "shop": "deleted"\n    "trial": "archived",\n'),
    "LIMIT = 5\n",
    None,
])
def test_a_change_outside_the_region_or_to_a_marker_is_code(after):
    assert judged(AGENT_BUREAU, after=after) == {"code"}


def test_the_file_itself_arriving_is_code():
    assert judged(AGENT_BUREAU, before=None) == {"code"}


@pytest.mark.parametrize("path", [
    "console/backend/project_listing_2.py", "console/backend/release_row.py",
    "console/backend/sources.py", "project_listing.py",
    "console/backend/sub/project_listing.py", "backend/project_listing.py",
])
def test_a_second_file_is_not_let_in(path):
    assert judged(AGENT_BUREAU, path=path) == {"code"}


def test_the_list_holds_exactly_one_file():
    assert tdd._AGENT_BUREAU_REGION_PROOFS == {LISTING: "make sync-mirrors CHECK=1"}


def test_the_older_list_is_unchanged():
    assert tdd._GENERATED_REGION_PROOFS == {
        "scripts/validate_card.py": "python3 scripts/sync_fallback_map.py --check"}
    assert not tdd.has_generated_region_proof(LISTING)
    assert tdd.classify_path(LISTING, BEFORE, AFTER) == "code"


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Somebody",
                    "-c", "user.email=somebody@example.com", *args],
                   check=True, capture_output=True, text=True)


@pytest.mark.parametrize(("name", "after", "code"), [
    (AGENT_BUREAU, AFTER, 0),
    (AGENT_BUREAU, listing(below="LIMIT = 6\n"), 1),
    ("dreadnought-foundry/helm", AFTER, 1),
    (None, AFTER, 1),
])
def test_the_whole_check_asks_github_which_project_it_runs_in(
        tmp_path, monkeypatch, name, after, code):
    target = tmp_path / LISTING
    target.parent.mkdir(parents=True)
    _git(tmp_path, "init", "-q", "-b", "main")
    target.write_text(BEFORE, encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "the list")
    _git(tmp_path, "switch", "-qc", "bot/archive-shop")
    target.write_text(after, encoding="utf-8")
    _git(tmp_path, "commit", "-qam", "archive a project")
    monkeypatch.chdir(tmp_path)
    for variable in ("PR_AUTHOR", "HEAD_REF", "GITHUB_HEAD_REF",
                     "GITHUB_EVENT_PATH", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(variable, raising=False)
    if name is not None:
        monkeypatch.setenv("GITHUB_REPOSITORY", name)
    assert tdd.main(["main", "HEAD"]) == code
