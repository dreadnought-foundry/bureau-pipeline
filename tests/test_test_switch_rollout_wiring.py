"""The standard on tests, switches and rollout can be found, and says for every
rule whether it is in force (DRE-14988).

No agent role is handed `standards/test-switch-rollout.md` yet, so the pointers
in two other standards are the only way an agent reaches it. An edit that drops
one would otherwise stay green. And an agent that can't tell a rule in force
from an idea nobody has approved could drop a check or turn a feature on, so
every rule carries one of the words the file defines.
"""

import re
from pathlib import Path

STANDARDS = Path(__file__).resolve().parent.parent / "standards"
NAME = "test-switch-rollout.md"
POINTER = f"`standards/{NAME}`"
STATES = ("Decided", "Planned", "Proposed", "Guidance")
TABLE = "## What runs when"
HEADINGS = (
    "## Where it applies",
    TABLE,
    "## Text changes",
    "## Practices",
    "## Switches",
    "## A release never blocks work",
    "## When something breaks after a release",
    "## Not decided, not being built",
)


def read(name):
    return (STANDARDS / name).read_text(encoding="utf-8")


def section(text, heading):
    """What stands under a `## ` heading, up to the next one."""
    return text.split(f"\n{heading}\n", 1)[1].split("\n## ", 1)[0]


def rules(text):
    """Each paragraph, list item and numbered item of a section, whole and in
    one line. The table has a test of its own."""
    found = []
    for block in re.split(r"\n\s*\n|\n(?=- |\d+\. )", text):
        line = " ".join(block.split())
        if line and not line.startswith("|") and not line.endswith(":"):
            found.append(line)
    return found


def states_in(text):
    return re.findall(rf"\((?:{'|'.join(STATES)})[^)]*\)", text)


def test_the_standard_holds_its_sections():
    text = read(NAME)
    assert [line for line in text.splitlines() if line.startswith("## ")] == list(HEADINGS)


def test_the_words_are_defined_before_the_first_section():
    opening = read(NAME).split("\n## ", 1)[0]
    for word in STATES:
        assert f"**{word}:**" in opening, f"{word} isn't defined"


def test_every_row_of_what_runs_when_opens_with_its_state():
    rows = [line for line in section(read(NAME), TABLE).splitlines()
            if line.startswith("|")]
    assert rows[0] == "| When | What runs | State |"
    assert len(rows) > 2
    for row in rows[2:]:
        state = row.strip("|").split("|")[-1].strip()
        assert state.startswith(STATES), f"no state: {row}"


def test_every_rule_says_its_state():
    text = read(NAME)
    without = [rule for heading in HEADINGS for rule in rules(section(text, heading))
               if not states_in(rule) and not rule.startswith("**Not a rule:**")]
    assert without == []


def test_the_rules_in_force_today_are_not_called_proposed():
    """No test is switched off quietly, and no agent turns a feature on, goes
    back a release or sets the brake by itself."""
    text = " ".join(read(NAME).split())
    assert "**Never switch a test off quietly.** (Decided)" in text
    assert ("**In a `live` repo, and for the three kinds everywhere, the CEO turns "
            "the feature on.** (Decided) An agent never does. (Guidance)") in text
    assert ("Until that's decided, an agent does none of the three by itself. "
            "(Guidance)") in text
    assert "**Guidance:** how we keep to a decision. It's in force" in text


def test_a_group_of_changes_is_not_the_batch_of_a_project_before_launch():
    text = " ".join(read(NAME).split())
    assert "**A group of changes**" in text
    for name in ("engineering.md", "release-stage.md"):
        said = " ".join(read(name).split())
        assert "a group of changes, which is not the `Batch closes:` batch" in said, name


def test_the_two_standards_agents_receive_point_to_it():
    engineering = section(read("engineering.md"),
                          "## CI: narrow per change, whole every night")
    assert POINTER in engineering
    stage = read("release-stage.md")
    assert POINTER in section(stage, "## `live`")
    assert f"- **Tests and switches by stage:** {POINTER}." in stage


def test_the_line_on_what_prelaunch_runs_stays_as_it_was():
    assert (
        "- **CI runs only the suites a pull request's paths can reach**, keeping the\n"
        "  cross-checks where one area's files gate another's.\n"
    ) in read("release-stage.md")


def test_the_index_has_one_row_and_says_that_no_role_receives_it():
    rows = [line for line in read("README.md").splitlines()
            if line.startswith(f"| `{NAME}` |")]
    assert len(rows) == 1
    assert "it is not injected into an agent role yet" in rows[0]
    assert "`engineering.md` and `release-stage.md`" in rows[0]
