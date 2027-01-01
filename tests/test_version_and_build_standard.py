"""What a version and a build number mean, once for every app (DRE-15387).

The meaning stands in `standards/release-stage.md`, the file its planner,
builders, critic and fixer are given. What an app's corner shows stands in
`standards/design.md` (`tests/test_account_block_standard.py`), and the field an
app reads its build from in `standards/architecture.md`. Three files can drift
apart, and an older text can go on telling a release program to work out a
version by itself. These tests hold them together.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STANDARDS = ROOT / "standards"
sys.path.insert(0, str(ROOT / "scripts"))
import assemble_context  # noqa: E402

HEADING = "## Version and build numbers"
POINTER = '`standards/release-stage.md`, "Version and build numbers"'
# The roles that plan, build, judge or repair a change to one of the numbers.
ROLES = ("planner", "engineer", "frontend", "devops", "critic", "fix")
# The made-up release every example shows.
EXAMPLE = {"{version}": "1.4", "{build}": "12", "{hex}": "0a1b2c3d"}
# The full line, and what is left of it when one part isn't known.
FORMS = (
    "{version} (build {build} · {hex})",
    "{version} ({hex})",
    "{version} (build {build})",
    "build {build} · {hex}",
)


def _flat(path: Path, heading: str | None = None) -> str:
    """The file, or one section of it, in one line: a phrase that falls across
    a line break is still said."""
    text = path.read_text(encoding="utf-8")
    if heading:
        assert text.count(f"\n{heading}\n") == 1, f"{path.name}: {heading}"
        text = text.split(f"\n{heading}\n", 1)[1].split("\n## ", 1)[0]
    return " ".join(text.split())


def _meaning() -> str:
    return _flat(STANDARDS / "release-stage.md", HEADING)


@pytest.mark.parametrize("said", [
    "Only the CEO changes it, through the plan.",
    "No agent and no release program raises, lowers or picks a version.",
    "`0.x` comes before the MVP, and the MVP is `1.0`",
    "a higher build than any release before it",
    "a number is never used twice",
    "never a green build in CI",
])
def test_the_rule_says(said):
    assert said in _meaning()


@pytest.mark.parametrize("form", FORMS)
def test_each_form_of_the_full_line_has_its_example(form):
    example = form
    for part, value in EXAMPLE.items():
        example = example.replace(part, value)
    assert f"`{example}`" in _meaning()


@pytest.mark.parametrize("said", [
    "It stands whole where nothing can be tapped.",
    "An app shows only the version, `1.4`, and the rest opens from it.",
    "An app's corner shows the version alone.",
    "five rows: Build, Commit, Released, Store version and Update",
    "A row with nothing known is left out.",
    "says `local copy` in place of the version, and shows no build",
])
def test_an_app_shows_the_version_and_the_rest_opens_from_it(said):
    assert said in _meaning()


def test_the_decision_has_a_record_and_a_proposal_binds_nobody():
    meaning = _meaning()
    assert "The decision is recorded on DRE-15386" in meaning
    assert "Nobody follows one until the CEO has answered" in meaning


def test_an_app_reads_its_build_from_one_place():
    field = _flat(STANDARDS / "architecture.md",
                  "## The release time on `/health` (DRE-11220)")
    assert '`"build": 12`' in field
    # Some apps may serve a commit under that name today.
    assert "Anything but a whole number counts as not known." in field
    meaning = _meaning()
    assert "An app that a server delivers reads it from `build` on `GET /health`" in meaning
    assert "A phone app shows the build written into the release it runs." in meaning


@pytest.mark.parametrize("role", ROLES)
def test_who_works_with_the_numbers_is_given_the_rule(role):
    assert "release-stage.md" in assemble_context.standards_for(role)


@pytest.mark.parametrize("path", ["briefs/devops.md", "standards/release-train.md"])
def test_a_text_about_a_releases_tag_points_to_the_rule(path):
    assert POINTER in _flat(ROOT / path)


def test_the_two_old_sentences_that_called_a_tag_the_version_are_gone():
    wrong = re.compile(r"comput\w+ the next version|the tag as its version")
    texts = [*STANDARDS.glob("*.md"), *(ROOT / "briefs").glob("*.md")]
    assert len(texts) > 20
    assert [p.name for p in texts if wrong.search(_flat(p))] == []
