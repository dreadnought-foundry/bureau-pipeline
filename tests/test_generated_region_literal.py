"""A generated region holds the generated literal, and nothing else.

`scripts/sync_fallback_map.py` writes one literal into `scripts/validate_card.py`
between its two marker lines. The tests-first check reads a change there as a
document only while the region is what that command writes: one opening line, one
closing line, and between them that literal with plain values.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_tdd_commits as tdd  # noqa: E402

CARD_VALIDATOR = "scripts/validate_card.py"
BEGIN = "# --- BEGIN generated repo mirror (from config/repo-map.json) ---"
END = "# --- END generated repo mirror ---"
OPENS = "_FALLBACK_REPO_MAP = {"
ONE = '    "shop": "example/shop",\n'
TWO = ONE + '    "trial": "example/trial",\n'


def source(entries=ONE, *, begin=BEGIN, end=END, opens=OPENS, above="",
           below="LIMIT = 5\n"):
    return ('"""Which repository a card goes to."""\n\n'
            f"{above}{begin}\n{opens}\n{entries}}}\n{end}\n\n{below}")


def judged(before, after):
    return tdd.classify_path(CARD_VALIDATOR, before, after)


def test_an_entry_added_to_the_literal_is_a_document():
    assert judged(source(), source(TWO)) == "docs"


def test_a_comment_beside_the_literal_is_allowed():
    assert judged(source(opens=f"# written by a command\n{OPENS}"),
                  source(TWO, opens=f"# written by a command\n{OPENS}")) == "docs"


@pytest.mark.parametrize(("before", "after"), [
    (source(end="", below=f"LIMIT = 5\n{END}\n"),
     source(end="", below=f"LIMIT = 6\n{END}\n")),
    (source(begin="", above=f"{BEGIN}\nLIMIT = 4\n"),
     source(begin="", above=f"{BEGIN}\nLIMIT = 3\n")),
    (source(above=f"{BEGIN}\nLIMIT = 4\n"), source(above=f"{BEGIN}\nLIMIT = 3\n")),
    (source(below=f"{BEGIN}\nLIMIT = 5\n{END}\n"),
     source(below=f"{BEGIN}\nLIMIT = 6\n{END}\n")),
    (source(below=f"{BEGIN}\n{OPENS}}}\n{END}\n"),
     source(below=f"{BEGIN}\n{OPENS}'x': 'y'}}\n{END}\n")),
])
def test_a_region_that_holds_more_than_the_literal_is_code(before, after):
    assert judged(before, after) == "code"


OTHER = "_OTHER_MAP = {\n"


@pytest.mark.parametrize("more", [
    {"opens": "_OTHER_MAP = {"},
    {"opens": f"LIMIT = 4\n{OPENS}"},
    {"opens": f"{OTHER}{ONE}}}\n{OPENS}"},
    {"end": f"LIMIT = 4\n{END}"},
    {"end": f"{OTHER}{ONE}}}\n{END}"},
    {"end": f"{OPENS}\n{ONE}}}\n{END}"},
    {"above": f"{BEGIN}\n{OPENS}\n{ONE}}}\n{END}\n"},
    {"below": f"{BEGIN}\n{OPENS}\n{ONE}}}\n{END}\n"},
    {"begin": f"{BEGIN}\n{BEGIN}"},
    {"end": f"{END}\n{END}"},
])
def test_more_than_the_literal_is_code_also_when_only_an_entry_changes(more):
    """What stands beside the literal is the same on both sides."""
    assert judged(source(**more), source(TWO, **more)) == "code"


def test_an_entry_beside_the_literal_is_code():
    assert judged(source(end=f"{OTHER}{ONE}}}\n{END}"),
                  source(end=f"{OTHER}{TWO}}}\n{END}")) == "code"


def test_source_that_will_not_parse_is_code():
    """An entry line below the closing brace: every line looks as written."""
    good = source("")
    stray = source("", end=f'    "trial": "example/trial",\n{END}')
    assert judged(good, stray) == "code"
    assert judged(stray, good) == "code"


@pytest.mark.parametrize("note", ["# another note", "# a note\rLIMIT = 4"])
def test_a_comment_that_changes_with_an_entry_is_code(note):
    assert judged(source(opens=f"# a note\n{OPENS}"),
                  source(TWO, opens=f"{note}\n{OPENS}")) == "code"


@pytest.mark.parametrize("after", [
    source(TWO, opens="_OTHER_MAP = {"),
    source(TWO, opens="_FALLBACK_REPO_MAP: print() = {"),
    source(TWO, opens="_FALLBACK_REPO_MAP = _OTHER_MAP = {"),
    source('    "shop": print(),\n'),
    source('    **OTHERS,\n'),
    source('    "shop": f"{LIMIT}",\n'),
    source('    "shop": set(),\n'),
    source('    "shop": 5,\n'),
    source('    5: "example/shop",\n'),
    source(f'{ONE}    "trial": "example/trial", **OTHERS,\n'),
    source(f'{ONE}    "trial": "example/trial",  # why\n'),
])
def test_the_literal_keeps_its_name_and_plain_values(after):
    assert judged(source(), after) == "code"


@pytest.mark.parametrize("mark", ["\x0c", "\u2028"])
def test_a_line_ends_only_where_python_ends_it(mark):
    joined = source(below=f"# why{mark}LIMIT = 5\n")
    apart = source(below="# why\nLIMIT = 5\n")
    assert judged(joined, apart) == "code"
    assert judged(apart, joined) == "code"
    assert judged(joined, source(TWO, below=f"# why{mark}LIMIT = 5\n")) == "docs"


# agent-bureau's five lists as its generator writes them, copied line for line at
# its commit 0bd73039f7b328462b8757ca53325e23b7449b30 on January 1, 2027. Two
# entries of each are kept: a name with a hyphen and one without. agent-bureau's
# tests/test_generated_lists_match_the_commit_check.py (DRE-15562) holds the
# whole files to this check.
WRITTEN_THERE = {
    "console/backend/sources.py": """\
# BEGIN generated repo mirror — DO NOT EDIT BY HAND.
# Generated from config/repo-map.json — run `make sync-mirrors` to update.
REPOS = {
    "agent-bureau": "dreadnought-foundry/agent-bureau",
    "foundry": "dreadnought-foundry/foundry",
}
# END generated repo mirror
""",
    "cloud/relay-gh/normalize.py": """\
# BEGIN generated repo mirror — DO NOT EDIT BY HAND.
# Generated from config/repo-map.json — run `make sync-mirrors` to update.
REPOS = {
    "agent-bureau": "dreadnought-foundry/agent-bureau",
    "foundry": "dreadnought-foundry/foundry",
}
# END generated repo mirror
""",
    "demo/demo_library.py": """\
# BEGIN generated repo mirror — DO NOT EDIT BY HAND.
# Generated from config/repo-map.json — run `make sync-mirrors` to update.
VALID_SLUGS = {
    "agent-bureau",
    "foundry",
}
# END generated repo mirror
""",
    "console/web/src/components/wizard/new-agent/repos.ts": """\
// BEGIN generated repo mirror — DO NOT EDIT BY HAND.
// Generated from config/repo-map.json — run `make sync-mirrors` to update.
export const REPO_MAP: Record<string, string> = {
  'agent-bureau': 'dreadnought-foundry/agent-bureau',
  foundry: 'dreadnought-foundry/foundry',
}
// END generated repo mirror
""",
    "console/web/src/components/flyout/cardMeta.ts": """\
// BEGIN generated repo mirror — DO NOT EDIT BY HAND.
// Generated from config/repo-map.json — run `make sync-mirrors` to update.
const REPO_OWNERS: Record<string, string> = {
  'agent-bureau': 'dreadnought-foundry/agent-bureau',
  foundry: 'dreadnought-foundry/foundry',
}
// END generated repo mirror
""",
}


def entry_written(path, slug, repo):
    """One entry line as agent-bureau's generator writes it into `path`: in
    TypeScript a name that is an identifier stands without quotes."""
    if path == "demo/demo_library.py":
        return f'    "{slug}",\n'
    if path.endswith(".ts"):
        return f"  {slug if slug.isidentifier() else repr(slug)}: '{repo}',\n"
    return f'    "{slug}": "{repo}",\n'


def test_the_copied_lists_are_every_other_list_in_the_table():
    """The project list (DRE-12539) is held by its own test file,
    `test_check_tdd_commits_project_list.py`."""
    assert set(WRITTEN_THERE) == (
        set(tdd._GENERATED_LITERALS) - set(tdd._GENERATED_REGION_PROOFS)
        - set(tdd._AGENT_BUREAU_REGION_PROOFS))


@pytest.mark.parametrize("path", sorted(WRITTEN_THERE))
def test_a_list_as_agent_bureau_writes_it_is_recognized(path):
    text = WRITTEN_THERE[path]
    for slug in ("agent-bureau", "foundry"):
        entry = entry_written(path, slug, f"dreadnought-foundry/{slug}")
        assert text.count(entry) == 1
        assert tdd.is_routing_mirror_change(path, text.replace(entry, ""), text)
        assert tdd.is_routing_mirror_change(path, text, text.replace(entry, ""))


# Every project there is today, and names of each kind the generator can be
# given: a digit first, a digit inside, several hyphens, and an owner and a
# repository with capitals, dots and underscores.
PROJECTS = {
    **json.loads((ROOT / "config" / "repo-map.json").read_text(encoding="utf-8")),
    "3d-parts": "example/3d-parts",
    "4": "example/4",
    "shop2": "example/shop2",
    "x": "e/x",
    "a-made-up-shop-2": "Example-Shops/Made_Up.Shop-2",
    "dotted": "0ther.Own_er/repo",
}

# Names and repositories the generator is never given, and so never writes.
NOT_A_NAME = ["Shop", "sHop", "_shop", "my_shop", "my.shop", "-shop", ".shop",
              "my shop", "my/shop", "shöp", ""]
NOT_A_REPOSITORY = ["example", "example/", "/shop", "example/shop/more",
                    "example/my shop", "my example/shop", "example/shöp",
                    "exämple/shop", "example/shop+", "example+/shop", ""]


@pytest.mark.parametrize("slug", sorted(PROJECTS))
@pytest.mark.parametrize("path", sorted(WRITTEN_THERE))
def test_every_kind_of_project_is_recognized_when_it_is_added(path, slug):
    text = WRITTEN_THERE[path]
    last = entry_written(path, "foundry", "dreadnought-foundry/foundry")
    added = text.replace(last, last + entry_written(path, slug, PROJECTS[slug]))
    assert added != text
    assert tdd.is_routing_mirror_change(path, text, added)


@pytest.mark.parametrize("slug", sorted(PROJECTS))
def test_every_kind_of_project_is_recognized_in_this_repository(slug):
    added = f'    "{slug}": "{PROJECTS[slug]}",\n'
    assert judged(source(), source(ONE + added)) == "docs"


def lines_written_otherwise(path):
    """Lines close to an entry of `path` that its generator does not write."""
    def quoted(slug, repo="example/shop"):
        if path == "demo/demo_library.py":
            return f'    "{slug}",\n'
        if path.endswith(".ts"):
            return f"  '{slug}': '{repo}',\n"
        return f'    "{slug}": "{repo}",\n'

    good = quoted("shop")
    lines = [quoted(slug) for slug in NOT_A_NAME]
    if path != "demo/demo_library.py":
        lines += [quoted("shop", repo) for repo in NOT_A_REPOSITORY]
        lines += [good.replace(": ", ":"), good.replace(": ", ":  "),
                  good.replace("example/shop", "example/shop' + '")]
    if path.endswith(".ts"):
        lines += [f"  {slug}: 'example/shop',\n" for slug in (
            "my-shop", "2shop", "Shop", "sHop", "_shop", "my_shop", "$shop",
            "[shop]", "")]
    lines += [f" {good}", good[1:], good.lstrip(" "), f"\t{good.lstrip(' ')}",
              good.replace(",\n", "\n"), good.replace(",\n", ", \n"),
              good.replace(",\n", ",,\n"), good.replace(",\n", ",\r\n"),
              good.replace(",\n", f",{good}"),
              good.translate(str.maketrans("'\"", "\"'"))]
    return lines


@pytest.mark.parametrize("path", sorted(WRITTEN_THERE))
def test_a_line_the_generator_does_not_write_is_code(path):
    text = WRITTEN_THERE[path]
    last = entry_written(path, "foundry", "dreadnought-foundry/foundry")
    for line in lines_written_otherwise(path):
        added = text.replace(last, last + line)
        assert added != text
        assert tdd._around_generated_literal(
            path, added, tdd._BEGIN_REPO_MIRROR, tdd._END_REPO_MIRROR) is None, line
        assert not tdd.is_routing_mirror_change(path, text, added), line
        # The line stands on both sides, and only an entry is new.
        assert not tdd.is_routing_mirror_change(
            path, added.replace(last, ""), added), line


def test_a_line_the_generator_does_not_write_is_code_in_this_repository():
    for line in lines_written_otherwise(CARD_VALIDATOR):
        assert judged(source(), source(ONE + line)) == "code", line
        assert judged(source(line), source(line + ONE)) == "code", line


@pytest.mark.parametrize("path", sorted(WRITTEN_THERE))
def test_an_opening_line_of_another_form_is_code(path):
    text = WRITTEN_THERE[path]
    opening = text.split("\n")[2]
    entry = entry_written(path, "foundry", "dreadnought-foundry/foundry")
    others = {line.split("\n")[2] for line in WRITTEN_THERE.values()} - {opening}
    for other in (*sorted(others), f" {opening}", f"{opening} ",
                  opening.replace(" = {", " =  {"), f"{opening}}}", ""):
        changed = text.replace(opening, other)
        assert changed != text
        assert not tdd.is_routing_mirror_change(
            path, changed.replace(entry, ""), changed), other


def test_a_closing_line_of_another_form_is_code():
    for path, text in WRITTEN_THERE.items():
        other = text.replace("\n}\n", "\n};\n")
        entry = entry_written(path, "foundry", "dreadnought-foundry/foundry")
        assert other != text
        assert not tdd.is_routing_mirror_change(
            path, other.replace(entry, ""), other), path


def test_the_proved_file_holds_its_literal():
    assert set(tdd._GENERATED_REGION_PROOFS) <= set(tdd._GENERATED_LITERALS)
    for path in tdd._GENERATED_REGION_PROOFS:
        text = (ROOT / path).read_text(encoding="utf-8")
        assert tdd._around_generated_literal(
            path, text, tdd._BEGIN_GENERATED, tdd._END_GENERATED) is not None, path
