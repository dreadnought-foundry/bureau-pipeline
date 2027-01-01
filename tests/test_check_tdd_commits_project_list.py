"""agent-bureau's generated project list needs no test commit of its own
(DRE-12539).

The console opens a pull request when a project is archived or deleted, and all
it changes in `console/backend/project_listing.py` is the generated region.
agent-bureau's lint job proves that region on every pull request with
`make sync-mirrors CHECK=1`. So the check accepts that one file's region, and
only in agent-bureau: nothing proves it anywhere else.
"""

from __future__ import annotations

import json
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


HINT = "# Generated from config/onboarding/*.json"
OPENS = "LISTING_MARKS: dict[str, dict[str, str | None]] = {"
SHOP = '    "shop": {"state": "archived", "throwaway": None},\n'
GONE = ('    "shop": {"state": "deleted", "throwaway": None},\n'
        '    "trial": {"state": "archived", "throwaway": "A trial, for one day"},\n')


def listing(marks=SHOP, *, begin=BEGIN, end=END, opens=OPENS, above="", below="LIMIT = 5\n"):
    return ('"""Which projects the lists leave out."""\n\n'
            f"{above}{begin}\n{HINT}\n{opens}\n{marks}}}\n{end}\n\n{below}")


BEFORE = listing()
AFTER = listing(GONE)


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
    listing(GONE, below="LIMIT = 6\n"),
    listing(GONE, begin=BEGIN + " "),
    listing(GONE, end=END + " now"),
    listing(GONE, end="# the end"),
    listing(GONE, begin="# BEGIN generated repo mirror", end="# END generated repo mirror"),
    listing(GONE.replace("},\n", "}\n")),
    "LIMIT = 5\n",
    None,
])
def test_a_change_outside_the_region_or_to_a_marker_with_an_entry_is_code(after):
    assert judged(AGENT_BUREAU, after=after) == {"code"}


@pytest.mark.parametrize("after", [
    listing(begin=BEGIN + " "),
    listing(end=END + " now"),
    listing(end="# the end"),
    listing(begin="# BEGIN generated repo mirror", end="# END generated repo mirror"),
])
def test_a_marker_alone_is_a_comment_and_so_a_document(after):
    """The older rule for comments answers before this one is asked
    (DRE-2409, `is_docs_only_python_change`)."""
    assert judged(AGENT_BUREAU, after=after) == {"docs"}


@pytest.mark.parametrize(("before", "after"), [
    # The part ends below a line that isn't the list's.
    (listing(end="", below=f"LIMIT = 5\n{END}\n"), listing(end="", below=f"LIMIT = 6\n{END}\n")),
    # It begins above one.
    (listing(begin="", above=f"{BEGIN}\nLIMIT = 4\n"),
     listing(begin="", above=f"{BEGIN}\nLIMIT = 3\n")),
    # There is a second opening line, or a second part.
    (listing(above=f"{BEGIN}\nLIMIT = 4\n"), listing(above=f"{BEGIN}\nLIMIT = 3\n")),
    (listing(below=f"{BEGIN}\nLIMIT = 5\n{END}\n"), listing(below=f"{BEGIN}\nLIMIT = 6\n{END}\n")),
    (listing(below=f"{BEGIN}\n{OPENS}}}\n{END}\n"),
     listing(below=f"{BEGIN}\n{OPENS}'x': {{}}}}\n{END}\n")),
])
def test_the_region_holds_the_list_and_nothing_else(before, after):
    assert judged(AGENT_BUREAU, before=before, after=after) == {"code"}


@pytest.mark.parametrize("same", [
    {"opens": "OTHER_MARKS: dict[str, dict[str, str | None]] = {"},
    {"opens": f"LIMIT = 4\n{OPENS}"},
    {"end": f"LIMIT = 4\n{END}"},
    {"end": f"OTHER = {{\n{SHOP}}}\n{END}"},
    {"begin": f"{BEGIN}\n{BEGIN}"},
    {"end": f"{END}\n{END}"},
    # Another generator's lines don't mark this list.
    {"begin": "# BEGIN generated repo mirror"},
    {"end": "# END generated repo mirror"},
    # Source that won't parse.
    {"below": "def (:\n"},
])
def test_an_entry_alone_is_code_when_the_rest_is_not_as_written(same):
    """What stands beside the list is the same on both sides."""
    assert judged(AGENT_BUREAU, before=listing(**same),
                  after=listing(GONE, **same)) == {"code"}


def test_an_entry_below_the_lists_end_will_not_parse_and_is_code():
    stray = listing(end=SHOP + END)
    assert judged(AGENT_BUREAU, before=listing(), after=stray) == {"code"}
    assert judged(AGENT_BUREAU, before=stray, after=listing()) == {"code"}


@pytest.mark.parametrize("note", ["# Another note", f"{HINT}\rLIMIT = 4"])
def test_a_comment_that_changes_with_an_entry_is_code(note):
    after = AFTER.replace(HINT, note)
    assert judged(AGENT_BUREAU, after=after) == {"code"}


@pytest.mark.parametrize("after", [
    listing(GONE, opens="OTHER_MARKS: dict[str, dict[str, str | None]] = {"),
    listing(GONE, opens="LISTING_MARKS = {"),
    listing(GONE, opens="LISTING_MARKS: print() = {"),
    listing('    "shop": print(),\n'),
    listing('    **LIMITS,\n'),
    listing('    "shop": {"state": f"{LIMIT}", "throwaway": None},\n'),
])
def test_the_list_is_the_same_name_with_plain_values(after):
    assert judged(AGENT_BUREAU, after=after) == {"code"}


@pytest.mark.parametrize("line", [
    '    "shop-2": {"state": "retired", "throwaway": None},\n',
    '    "shop": {"state": "active", "throwaway": "Café \\"one\\", for a day\\n"},\n',
    '    "shop": {"state": "paused", "throwaway": "a \\\\ and a \\u0001"},\n',
])
def test_every_line_the_generator_writes_is_an_entry(line):
    assert judged(AGENT_BUREAU, after=listing(line)) == {"docs"}


@pytest.mark.parametrize("line", [
    '    "shop": 5,\n',
    '    5: {"state": "archived", "throwaway": None},\n',
    '    "shop": {"state": "archived"},\n',
    '    "shop": {"state": "archived", "throwaway": True},\n',
    '    "shop": {"state": "archived", "throwaway": None, "more": 1},\n',
    '    "shop": {"state": "archived", "throwaway": None}, "b": print(),\n',
    '    "shop": {"state": "archived", "throwaway": "a" + str(print())},\n',
    '    "shop": {"state": "archived", "throwaway": "a" "b"},\n',
    '    "shop": {"state": "deleted", "throwaway": None},  # why\n',
])
def test_a_line_the_generator_does_not_write_is_code(line):
    assert judged(AGENT_BUREAU, after=listing(line)) == {"code"}


def entry_written(slug, state="archived", sentence=None):
    """One entry line as agent-bureau's generator writes it."""
    said = "None" if sentence is None else json.dumps(sentence)
    return f'    "{slug}": {{"state": "{state}", "throwaway": {said}}},\n'


@pytest.mark.parametrize("slug", [
    "shop", "a-made-up-shop-2", "3d-parts", "4", "x", "shop2", "trial--two"])
@pytest.mark.parametrize("state", ["archived", "deleted", "retired", "active", "x"])
def test_every_kind_of_project_is_an_entry(slug, state):
    assert judged(AGENT_BUREAU, after=listing(entry_written(slug, state))) == {"docs"}


@pytest.mark.parametrize("sentence", [
    "", "A", "A trial, for one day", "It's {here} #1: 'so' / \\ and \"so\"",
    "Tab\t, line\n, return\r, form\f, back\b", "\x00\x1f\x7f", "Café \u2028 \U0001f6a2",
])
def test_every_sentence_is_an_entry_as_json_writes_it(sentence):
    """With the signs beyond ASCII written out, and as they are."""
    escaped = entry_written("shop", sentence=sentence)
    plain = escaped.replace(json.dumps(sentence),
                            json.dumps(sentence, ensure_ascii=False))
    assert judged(AGENT_BUREAU, after=listing(escaped)) == {"docs"}
    assert judged(AGENT_BUREAU, after=listing(plain)) == {"docs"}


GOOD = entry_written("shop")


@pytest.mark.parametrize("line", [
    # Names and states the generator is never given.
    *(entry_written(slug) for slug in (
        "Shop", "sHop", "_shop", "my_shop", "my.shop", "-shop", ".shop",
        "my shop", "my/shop", "shöp", "")),
    *(entry_written("shop", state) for state in (
        "", "Archived", "arCHived", "on-hold", "on hold", "on_hold", "state2",
        "a.b", "gelöscht")),
    # Other ways to write the sentence.
    *(GOOD.replace("None", said) for said in (
        "", "none", "null", "False", "5", "()", "NoneNone", "'a'", 'r"a"',
        'f"a"', 'b"a"', '"a", "b"', '"a" if LIMIT else "b"', '"a",',
        r'"\x41"', r'"\a"', r'"\v"', r'"\0"', "\"\\'\"", r'"\N{DASH}"',
        r'"\U00000041"', r'"\u00C9"', r'"\u00e"', '"a\tb"', '"a\x0cb"',
        '"a\x1fb"')),
    # Another frame.
    f" {GOOD}", GOOD[1:], GOOD.lstrip(" "), f"\t{GOOD.lstrip(' ')}",
    GOOD.replace(",\n", "\n"), GOOD.replace(",\n", ", \n"),
    GOOD.replace(",\n", ",,\n"), GOOD.replace(",\n", ",\r\n"),
    GOOD.replace(",\n", f",{GOOD}"), GOOD.replace('"', "'"),
    GOOD.replace('": {', '":{'), GOOD.replace('": {', '":  {'),
    GOOD.replace('{"state', '{ "state'), GOOD.replace('e": "', 'e":"'),
    GOOD.replace('e": "', 'e":  "'), GOOD.replace(', "throw', ',"throw'),
    GOOD.replace(', "throw', ',  "throw'), GOOD.replace('y": ', 'y":'),
    GOOD.replace('y": ', 'y":  '), GOOD.replace("None}", "None }"),
    GOOD.replace("None}", "None,}"), GOOD.replace("state", "stage"),
    GOOD.replace("throwaway", "why"),
    '    "shop": {"throwaway": None, "state": "archived"},\n',
])
def test_a_line_close_to_an_entry_is_code(line):
    added = listing(SHOP + line)
    assert added != BEFORE
    assert tdd._around_generated_literal(
        LISTING, added, tdd._BEGIN_PROJECT_LISTING, tdd._END_PROJECT_LISTING) is None
    assert judged(AGENT_BUREAU, after=added) == {"code"}
    # The line stands on both sides, and only an entry is new.
    assert judged(AGENT_BUREAU, before=added, after=listing(GONE + line)) == {"code"}


@pytest.mark.parametrize("opens", [
    f" {OPENS}", f"{OPENS} ", OPENS.replace(" = {", " =  {"), f"{OPENS}}}",
    OPENS.replace("LISTING_MARKS", "REPOS"), "",
])
def test_an_opening_line_of_another_form_is_code(opens):
    assert judged(AGENT_BUREAU, before=listing(opens=opens),
                  after=listing(GONE, opens=opens)) == {"code"}


def test_the_list_as_agent_bureau_writes_it_is_recognized():
    """The lines around the entries are copied from agent-bureau's commit
    0bd73039f7b328462b8757ca53325e23b7449b30; the projects are made up."""
    text = '''\
# BEGIN generated project-listing mirror — DO NOT EDIT BY HAND.
# Generated from config/onboarding/*.json (`state`, `throwaway`) — run `make sync-mirrors` to update.
LISTING_MARKS: dict[str, dict[str, str | None]] = {
    "shop-trial": {"state": "archived", "throwaway": None},
    "trial": {"state": "deleted", "throwaway": None},
}
# END generated project-listing mirror
'''
    for entry in text.splitlines(keepends=True)[3:5]:
        assert judged(AGENT_BUREAU, before=text.replace(entry, ""), after=text) == {"docs"}
        assert judged(AGENT_BUREAU, before=text, after=text.replace(entry, "")) == {"docs"}


@pytest.mark.parametrize("mark", ["\x0c", "\u2028"])
def test_a_line_ends_only_where_python_ends_it(mark):
    joined = listing(below=f"# why{mark}LIMIT = 5\n")
    apart = listing(below="# why\nLIMIT = 5\n")
    assert judged(AGENT_BUREAU, before=joined, after=apart) == {"code"}
    assert judged(AGENT_BUREAU, before=apart, after=joined) == {"code"}


def test_a_list_emptied_completely_is_still_the_list():
    assert judged(AGENT_BUREAU, after=listing("")) == {"docs"}
    assert judged(AGENT_BUREAU, before=listing("")) == {"docs"}


def test_a_marker_inside_a_sentence_counts_as_a_second_one():
    said = f'WHY = "it ends at the {END[2:]} line"\n'
    assert judged(AGENT_BUREAU, before=listing(below=said),
                  after=listing(GONE, below=said)) == {"code"}


def test_another_program_file_in_the_same_commit_is_still_code():
    other = "console/backend/release_row.py"
    commit = {"sha": "a" * 40, "subject": "chore: archive a project",
              "paths": [LISTING, other],
              "sources": {LISTING: (BEFORE, AFTER), other: ("A = 1\n", "A = 2\n")}}
    marked = tdd.mark_agent_bureau_regions([commit], AGENT_BUREAU)
    assert marked[0]["proved_there"] == [LISTING]
    assert tdd.commit_categories(marked[0]) == {"docs", "code"}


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


@pytest.mark.parametrize(("name", "versions", "code"), [
    (AGENT_BUREAU, [AFTER], 0),
    (AGENT_BUREAU, [listing(below="LIMIT = 6\n")], 1),
    (AGENT_BUREAU, [listing(end="", below=f"LIMIT = 5\n{END}\n"),
                    listing(end="", below=f"LIMIT = 6\n{END}\n"),
                    listing(below="LIMIT = 6\n")], 1),
    ("dreadnought-foundry/helm", [AFTER], 1),
    (None, [AFTER], 1),
])
def test_the_whole_check_asks_github_which_project_it_runs_in(
        tmp_path, monkeypatch, name, versions, code):
    target = tmp_path / LISTING
    target.parent.mkdir(parents=True)
    _git(tmp_path, "init", "-q", "-b", "main")
    target.write_text(BEFORE, encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "the list")
    _git(tmp_path, "switch", "-qc", "bot/archive-shop")
    for version in versions:
        target.write_text(version, encoding="utf-8")
        _git(tmp_path, "commit", "-qam", "archive a project")
    monkeypatch.chdir(tmp_path)
    for variable in ("PR_AUTHOR", "HEAD_REF", "GITHUB_HEAD_REF",
                     "GITHUB_EVENT_PATH", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(variable, raising=False)
    if name is not None:
        monkeypatch.setenv("GITHUB_REPOSITORY", name)
    assert tdd.main(["main", "HEAD"]) == code
