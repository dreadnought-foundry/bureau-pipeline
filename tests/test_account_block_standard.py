"""The account block, as the design standard carries it (DRE-11220).

The CEO, 2026-12-16, over a screenshot of an app's account block: this should
be the standard approach for all of our applications, with the release
date-time under the version number, seen only on hover. The rule lands ONCE,
in `standards/design.md` — the design Skill is generated from that file, and
every sibling card of the account-block epic builds to the strings it holds.

Each assertion is content-shaped on purpose: a document is the only consumer
of this change, and a rule nothing reads back is a rule that gets edited away.
The strings checked are the ones the sibling cards share, so a section that
drifts from them is caught here rather than in six apps at once.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STANDARD = ROOT / "standards" / "design.md"

HEADING = "## The account block"
BEFORE = "## The quality bar (every brand inherits these)"

# The six pieces, by the names every sibling card uses.
PIECES = (
    "avatar",
    "name",
    "version line",
    "release time",
    "What's new button",
    "Settings button",
)

# The roster the section's closing list must name.
ROSTER = ("DeltaSolv", "console", "Portico", "Atlas", "new app", "Drydock", "VeriCorr")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _loose(needle: str) -> re.Pattern:
    """`needle` with every run of whitespace made elastic — the standard
    hard-wraps at 80 columns and a phrase falling across a line break is not a
    document that stopped saying it."""
    return re.compile(r"\s+".join(re.escape(w) for w in needle.split()), re.I)


def _headings() -> list[str]:
    return [line for line in _read(STANDARD).splitlines() if line.startswith("## ")]


def _section() -> str:
    """The section, heading to the next `## `."""
    body = _read(STANDARD)
    at = body.find(HEADING + "\n")
    assert at >= 0, f"standards/design.md carries no {HEADING!r} heading"
    rest = body[at:]
    end = re.compile(r"^## ", re.M).search(rest, 1)
    return rest[: end.start()] if end else rest


def _list_item(lead: str) -> str:
    """The closing-list bullet whose bold lead names `lead`, through its
    wrapped continuation lines."""
    lines = _section().splitlines()
    for i, line in enumerate(lines):
        if line.startswith("- **") and lead in line.split("**")[1]:
            item = [line]
            for more in lines[i + 1 :]:
                if not more.startswith("  "):
                    break
                item.append(more)
            return " ".join(item)
    raise AssertionError(f"the section's list has no item led by {lead!r}")


def test_heading_exists_exactly_once():
    assert _headings().count(HEADING) == 1


def test_section_sits_directly_after_the_quality_bar():
    headings = _headings()
    at = headings.index(HEADING)
    assert headings[at - 1] == BEFORE, (
        f"{HEADING!r} must come directly after {BEFORE!r}; it follows "
        f"{headings[at - 1]!r}"
    )


def test_names_the_six_pieces_in_order():
    section = _section()
    positions = []
    for piece in PIECES:
        match = re.search(rf"\*\*{re.escape(piece)}\*\*", section)
        assert match, f"the section does not name the piece **{piece}**"
        positions.append(match.start())
    assert positions == sorted(positions), "the six pieces are not in their order"


def test_block_is_one_shared_part_taken_from_deltasolv():
    section = _section()
    assert _loose("one shared part").search(section)
    assert _loose("shared design library").search(section)
    assert "DeltaSolv" in section and "DRE-11172" in section
    assert _loose("never drawn again by an app").search(section)
    assert _loose("it does not build its own").search(section)
    # The library's home is the designer's plan, and no home is named.
    assert _loose("the designer's plan").search(section)
    assert _loose("keeps what its side menu shows today").search(section)


def test_version_line_and_release_time_strings():
    section = _section()
    assert "`v{version} (build {build})`" in section
    assert "`v83 (build 6ba22d6b)`" in section
    assert _loose("reads `v{version}` alone").search(section)
    assert "`Released {Mon} {D}, {YYYY}, {h}:{mm} {AM|PM} {zone}`" in section
    assert "`Released Dec 16, 2026, 11:35 AM PT`" in section
    assert _loose("in the viewer's own time zone").search(section)
    assert "`timeZoneName: 'shortGeneric'`" in section


def test_release_time_shows_on_hover_or_focus_and_as_a_row_on_touch():
    section = _section()
    assert _loose("seen only while the version line is hovered or keyboard-focused").search(
        section
    )
    assert _loose("keyboard focus can reach the version line").search(section)
    assert "`(hover: none)`" in section
    assert _loose("a row of its own under the version line").search(section)
    assert _loose("always shown").search(section)


def test_the_word_is_released():
    assert _loose('The word is "Released" in every app').search(_section())


def test_the_field_is_built_at_on_health():
    section = _section()
    assert "`built_at`" in section
    assert "`GET /health`" in section
    assert _loose("ISO 8601 time with its offset").search(section)
    assert '`"built_at": "2026-12-16T19:35:12Z"`' in section
    assert _loose("never at request time").search(section)


def test_missing_built_at_means_no_time_held_by_a_test():
    section = _section()
    assert _loose("Missing means no time").search(section)
    assert _loose("the version line still shows and no release time shows anywhere").search(
        section
    )
    assert _loose("never a made-up or local-clock time").search(section)
    assert _loose("Each app holds this with a test").search(section)


def test_build_and_release_apart_names_two_cases_and_no_exception():
    section = _section()
    assert _loose("when the build and the release are apart").search(section)
    assert _loose("as a setting on the running service, not when the image was built").search(
        section
    )
    assert _loose("agent-bureau console").search(section) and "DRE-2969" in section
    assert "`scaffold/lanes/web-service.sh`" in section
    assert _loose("writes `BUILT_AT` onto the running service").search(section)
    assert _loose("there is no exception to the rule").search(section)


def test_a_rollback_that_cuts_no_release_clears_the_time():
    section = _section()
    assert _loose("A rollback that cuts no release clears the time").search(section)
    assert _loose("never left at the newer release's time").search(section)
    assert _loose("The version shows with no time until the next release").search(section)


def test_never_a_dead_control_and_extras_kept():
    section = _section()
    assert _loose("Never a dead control").search(section)
    assert _loose("never a button that does nothing").search(section)
    assert _loose("branch pill").search(section)
    assert _loose("as long as the six pieces read as above").search(section)


def test_list_names_every_app_with_how_it_gets_the_block():
    for who in ROSTER:
        _list_item(who)
    deltasolv = _list_item("DeltaSolv")
    assert "`built_at`" in deltasolv and "DRE-11170" in deltasolv and "DRE-11172" in deltasolv
    trio = _list_item("console")
    assert "Portico" in trio and "Atlas" in trio
    assert "DRE-11213" in trio and "DRE-11232" in trio
    new_app = _list_item("new app")
    assert "`built_at`" in new_app and "`BUILT_AT`" in new_app and "DRE-11232" in new_app


def test_list_says_what_drydock_and_vericorr_wait_on():
    drydock = _list_item("Drydock")
    assert "DRE-10773" in drydock
    assert _loose("from its first screen").search(drydock)
    vericorr = _list_item("VeriCorr")
    assert "DRE-2672" in vericorr
    assert _loose("one-file onboarding route").search(vericorr)
    assert _loose("its first card").search(vericorr)


def test_no_person_is_named_and_the_example_uses_a_placeholder():
    """This repository is public: an example person is a placeholder."""
    section = _section()
    assert "`Alex`" in section and "`AM`" in section
    # The CEO is named in the request this section came from; never here.
    assert not re.search(r"\bSid\b", section)
