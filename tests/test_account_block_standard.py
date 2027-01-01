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

The server half — the `built_at` field on `GET /health`, who stamps it, and
what a rollback does to it — lives in `standards/architecture.md`, not in the
design standard: `design.md` reaches only the frontend and verifier agents,
and the field is built by engineer and devops agents and judged by the critic,
who carry the architecture standard instead (DRE-11220 review). The design
section keeps the display half and points at the field.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STANDARD = ROOT / "standards" / "design.md"
ARCHITECTURE = ROOT / "standards" / "architecture.md"
RELEASE_STAGE = ROOT / "standards" / "release-stage.md"

sys.path.insert(0, str(ROOT / "scripts"))
import assemble_context  # noqa: E402

ARCH_HEADING = "## The release time on `/health` (DRE-11220)"
ARCH_BEFORE = "## Settled stack decisions"

# The roles that build the field (engineer, frontend, devops) or judge a pull
# request that builds it (critic): each must be handed the file that holds it.
FIELD_ROLES = ("engineer", "frontend", "devops", "critic")
# The roles that build or check the block on screen.
BLOCK_ROLES = ("frontend", "verifier")

# The roles that plan, build or judge a change to a version or a build number.
VERSION_HEADING = "## Version and build numbers"
VERSION_ROLES = ("planner", "engineer", "frontend", "devops", "critic", "fix")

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


def _headings(path: Path = STANDARD) -> list[str]:
    return [line for line in _read(path).splitlines() if line.startswith("## ")]


def _section(path: Path = STANDARD, heading: str = HEADING) -> str:
    """The section, heading to the next `## `."""
    body = _read(path)
    at = body.find(heading + "\n")
    assert at >= 0, f"{path.relative_to(ROOT)} carries no {heading!r} heading"
    rest = body[at:]
    end = re.compile(r"^## ", re.M).search(rest, 1)
    return rest[: end.start()] if end else rest


def _field_section() -> str:
    return _section(ARCHITECTURE, ARCH_HEADING)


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
    # Version, build and hex, in that order and with no `v` in front (DRE-15387).
    assert "`{version} (build {build} · {hex})`" in section
    assert "`1.4 (build 12 · 0a1b2c3d)`" in section
    # A part nobody knows is left out, and the known ones stay: most apps know
    # their hex before they know a build.
    assert _loose("a part that is not known is left out and the known ones stay"
                  ).search(section)
    assert _loose("with no build known it reads `{version} ({hex})`").search(section)
    assert _loose("with no hex known `{version} (build {build})`").search(section)
    assert _loose("with no version known `build {build} · {hex}`").search(section)
    # What the parts mean stands once, in the release-stage standard.
    assert _loose('the release-stage standard\'s ("Version and build numbers")'
                  ).search(section)
    # The hex is sourced, so every app gives one answer.
    assert _loose(
        "`{hex}` is the first eight characters of the commit the app already "
        "serves on `GET /health`"
    ).search(section)
    assert "`Released {Mon} {D}, {YYYY}, {h}:{mm} {AM|PM} {zone}`" in section
    assert "`Released Dec 16, 2026, 11:35 AM PT`" in section
    assert _loose("in the viewer's own time zone").search(section)
    assert "`timeZoneName: 'shortGeneric'`" in section


def test_what_a_version_and_a_build_mean_stands_in_the_release_stage_standard():
    """DRE-15387: one meaning for every app, in the file its builders are given."""
    meaning = _section(RELEASE_STAGE, VERSION_HEADING)
    assert "`1.4 (build 12 · 0a1b2c3d)`" in meaning
    # The same short forms as the account block's line.
    for short in ("`1.4 (0a1b2c3d)`", "`1.4 (build 12)`", "`build 12 · 0a1b2c3d`"):
        assert short in meaning
    assert _loose("Only the owner changes it, through the plan").search(meaning)
    assert _loose("`0.x` comes before the MVP, and the MVP is `1.0`").search(meaning)
    assert _loose("a higher build than any release before it").search(meaning)
    assert _loose("a number is never used twice").search(meaning)
    for role in VERSION_ROLES:
        assert "release-stage.md" in assemble_context.standards_for(role), role


def test_release_time_shows_on_hover_or_focus_and_as_a_row_on_touch():
    section = _section()
    assert _loose("seen only while the version line is hovered or keyboard-focused").search(
        section
    )
    assert _loose("keyboard focus can reach the version line").search(section)
    assert "`(hover: none)`" in section
    assert _loose("a row of its own under the version line").search(section)
    assert _loose(
        "a row of its own under the version line instead, always shown"
    ).search(section)


def test_the_word_is_released():
    assert _loose('The word is "Released" in every app').search(_section())


def test_the_block_reads_the_release_time_from_built_at_on_health():
    section = _section()
    assert _loose(
        "The release time is read from `built_at` on the app's `GET /health`"
    ).search(section)
    # The field's contract is pointed at, not restated.
    assert _loose("its contract is the architecture standard's").search(section)
    assert "architecture.md" in section


def test_the_field_contract_lives_once_in_the_architecture_standard():
    section = _field_section()
    assert "`built_at`" in section
    assert "`GET /health`" in section
    assert _loose("ISO 8601 time with its offset").search(section)
    assert '`"built_at": "2026-12-16T19:35:12Z"`' in section
    assert _loose("never at request time").search(section)
    # And it is not restated in the design standard, so it cannot drift.
    design = _section()
    for phrase in (
        "ISO 8601 time with its offset",
        "there is no exception to the rule",
        "as a setting on the running service",
        "the rollback step clears",
    ):
        assert not _loose(phrase).search(design), (
            f"design.md restates the field contract ({phrase!r}); it lives in "
            "architecture.md alone"
        )


def test_field_section_sits_directly_after_the_settled_stack():
    headings = _headings(ARCHITECTURE)
    assert headings.count(ARCH_HEADING) == 1
    at = headings.index(ARCH_HEADING)
    assert headings[at - 1] == ARCH_BEFORE


def test_every_role_that_builds_or_judges_the_field_is_handed_it():
    """A rule that reaches nobody still goes green on a content test; this
    reads the routing, so it fails the day a role stops carrying the file."""
    for role in FIELD_ROLES:
        assert "architecture.md" in assemble_context.standards_for(role), (
            f"{role} builds or judges built_at but is not handed "
            "architecture.md, where its contract lives"
        )
    for role in BLOCK_ROLES:
        assert "design.md" in assemble_context.standards_for(role), (
            f"{role} builds or checks the account block but is not handed "
            "design.md"
        )


def test_missing_built_at_means_no_time_held_by_a_test():
    section = _section()
    assert _loose("Missing means no time").search(section)
    assert _loose("the version line still shows and no release time shows anywhere").search(
        section
    )
    assert _loose("never a made-up or local-clock time").search(section)
    assert _loose("Each app holds this with a test").search(section)


def test_a_server_without_the_time_omits_the_field():
    section = _field_section()
    assert _loose("omits the field").search(section)
    assert _loose("never a request-time or made-up value").search(section)


def test_build_and_release_apart_names_two_cases_and_no_exception():
    section = _field_section()
    assert _loose("when the build and the release are apart").search(section)
    assert _loose("as a setting on the running service, not when the image was built").search(
        section
    )
    assert _loose("agent-bureau console").search(section) and "DRE-2969" in section
    assert "`scaffold/lanes/web-service.sh`" in section
    assert _loose("writes `BUILT_AT` onto the running service").search(section)
    assert _loose("there is no exception to the rule").search(section)


def test_a_rollback_that_restores_its_own_built_at_keeps_that_time():
    section = _field_section()
    assert _loose(
        "Where a rollback restores a release that carries its own `built_at`"
    ).search(section)
    assert _loose("a per-release image").search(section)
    assert _loose("a revision whose `BUILT_AT` setting is restored with it").search(
        section
    )
    assert _loose("that earlier release's time stands").search(section)


def test_a_rollback_that_leaves_the_newer_time_behind_is_cleared_by_the_rollback_step():
    section = _field_section()
    assert _loose(
        "Where a rollback replaces the running release without cutting a new "
        "one and without restoring that release's own setting"
    ).search(section)
    # The actor is named, as it is for every other stamp.
    assert _loose("the rollback step clears `BUILT_AT` on the running service").search(
        section
    )
    assert _loose("never left at the newer release's time").search(section)
    assert _loose("The version shows with no time until the next release").search(section)


def test_never_a_dead_control_and_extras_kept():
    section = _section()
    assert _loose("Never a dead control").search(section)
    assert _loose("never a button that does nothing").search(section)
    assert _loose("branch pill").search(section)
    assert _loose("as long as the six pieces read as above").search(section)


def test_avatar_initials_are_derived_one_way():
    section = _section()
    assert _loose(
        "the first letter of the first word and the first letter of the last "
        "word of the person's full name, uppercased"
    ).search(section)
    assert _loose("the first letter alone when the name is one word").search(section)
    assert _loose("a person glyph when the app knows no name").search(section)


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
    assert "`AM` for `Alex Morgan`" in section
    # One name known gives one letter; no name known gives the glyph.
    assert _loose("`A` when only `Alex` is known").search(section)
    # The CEO is named in the request this section came from; never here.
    assert not re.search(r"\bSid\b", section)
