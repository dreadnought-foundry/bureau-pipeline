"""A generated region holds the generated literal, and nothing else.

`scripts/sync_fallback_map.py` writes one literal into `scripts/validate_card.py`
between its two marker lines. The tests-first check reads a change there as a
document only while the region is what that command writes: one opening line, one
closing line, and between them that literal with plain values.
"""

from __future__ import annotations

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


def test_every_listed_file_holds_its_literal():
    assert set(tdd._GENERATED_REGION_PROOFS) <= set(tdd._GENERATED_LITERALS)
    for path in tdd._GENERATED_REGION_PROOFS:
        text = (ROOT / path).read_text(encoding="utf-8")
        assert tdd._around_generated_literal(
            path, text, tdd._BEGIN_GENERATED, tdd._END_GENERATED) is not None, path
