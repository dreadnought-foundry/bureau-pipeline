"""RED-first: the Hand-work list (DRE-9723).

The CEO's decision of 2026-11-14 (no person-work from planning) does not
decide the cards already waiting on a person. DRE-9723 read every card in the
Hand-work lane at one moment and committed `docs/hand-work-list-2026-12.md`:
one row per card, its class out of six, and the sentence on the card that
decided it. Two readers depend on that file's shape — DRE-9731 (epic DRE-9716)
works the `machine-step` rows off the `Card`, `Label` and `Class` columns, and
the epic's PROOF card puts the closing question to the CEO — so the shape is
held here, against the committed file.

The file goes into a PUBLIC repository. The real board's text was committed
here once and had to be taken back out (DRE-3918, `scripts/board_snapshot.py`),
so the file must also carry no email address, no 12-digit AWS account id, no
phone number and nothing shaped like a token. The email pattern is
`board_snapshot.EMAIL_RE`, the same one `board_snapshot.redact_emails` replaces
with `<redacted-email>`. A person's name has no pattern a test can hold, so it
has no marker here either: keeping one out is a hand check, and the file says so.

A card that names one of the six `ceo_acts` is `kept`, whatever else it does —
its id in the `Why` cell, or one of the act's own `phrases` from
`config/operator-agent.json` anywhere in its row (DRE-8835 was once classed
`production` while it changed what may update `main`).

Every rule is shown twice: once against the committed file, and once against a
small broken copy, so a rule that stops failing is caught rather than trusted.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import board_snapshot  # noqa: E402

LIST = ROOT / "docs" / "hand-work-list-2026-12.md"

CLASSES = ("kept", "business-decision", "production", "sandbox-staging",
           "machine-step", "proof-run")
LABELS = ("hand-step:machine", "hand-step:person", "none")
COLUMNS = ["Card", "Epic", "Title", "Label", "Class", "Why", "Deciding sentence"]
MARKERS = ("<redacted-email>", "<redacted-aws-account>", "<redacted-secret>",
           "<redacted-phone>")
QUESTION_HEADING = "## The question for the CEO"

HEADER_RE = re.compile(
    r"^Read at (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) PT: (\d+) cards in Hand-work\.$")
CARD_RE = re.compile(r"^DRE-\d+$")
# A label that disagrees with its class says so at the end of the `Why` cell:
# `<the class's own why>; label hand-step:<x> disagrees`.
DISAGREE_RE = re.compile(r"^(?P<core>.*?); label (?P<label>hand-step:(?:machine|person)) disagrees$")

AWS_ACCOUNT_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:ghp_|gho_|ghs_|github_pat_|lin_api_|sk-|xox)"
    r"|AKIA[A-Z0-9]{16}")
# A North American number in any of its usual spellings — 512-555-0199,
# (512) 555-0199, 512.555.0199, +1 512 555 0199 — or any number written with
# a leading `+` and at least eight more digits.
PHONE_RE = re.compile(
    r"(?<![\w.-])(?:\+1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])"
    r"|\+\d[\d ().-]{7,}\d")


#: Words a card uses for a `ceo_acts` act that the act's own `phrases` do not
#: carry. A GitHub ruleset is how branch protection is set today.
MORE_PHRASES = {"github-branch-protection": ["ruleset"]}


def ceo_acts() -> dict[str, list[str]]:
    """Each of the six `ceo_acts` ids, with the phrases that name it."""
    config = json.loads((ROOT / "config" / "operator-agent.json").read_text())
    return {act["id"]: act["phrases"] + MORE_PHRASES.get(act["id"], [])
            for act in config["ceo_acts"]}


def ceo_act_ids() -> set[str]:
    return set(ceo_acts())


def _acts_named(why: str, title: str, sentence: str) -> list[str]:
    """The `ceo_acts` a row names: an id in its `Why` cell, or one of an act's
    phrases in its title, `Why` or deciding sentence."""
    row = f"{title} {why} {sentence}".lower()
    named = []
    for act, phrases in sorted(ceo_acts().items()):
        if re.search(rf"(?<![\w-]){re.escape(act)}(?![\w-])", why) or any(
                phrase.lower() in row for phrase in phrases):
            named.append(act)
    if re.search(r"(?<![\w-])ceo-sign-in(?![\w-])", why):
        named.append("ceo-sign-in")
    return named


def sandbox_presses() -> set[str]:
    """The mutations on "The sandbox presses, the one list" in
    `standards/card-quality.md`, read from the standard itself."""
    lines = (ROOT / "standards" / "card-quality.md").read_text().splitlines()
    start = next((i for i, line in enumerate(lines)
                  if line.startswith("The sandbox presses, the one list")), None)
    assert start is not None, (
        "standards/card-quality.md no longer has a line starting "
        "\"The sandbox presses, the one list\" — the proof-run rule reads it")
    presses = set()
    for line in lines[start + 1:]:
        match = re.match(r"^- `(\w+)` — ", line)
        if not match:
            break
        presses.add(match.group(1))
    return presses


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _disagrees(label: str, cls: str) -> bool:
    if label == "hand-step:machine":
        return cls in ("kept", "business-decision", "production")
    if label == "hand-step:person":
        return cls in ("machine-step", "sandbox-staging", "proof-run")
    return False


def problems(text: str) -> list[str]:
    """Every way `text` breaks the contract DRE-9723 shares with DRE-9731 and
    the epic's PROOF card. Empty means the list holds."""
    found: list[str] = []
    lines = text.splitlines()

    header = HEADER_RE.match(lines[0]) if lines else None
    if not header:
        found.append("header: the first line is not "
                     "`Read at <YYYY-MM-DD HH:MM> PT: <N> cards in Hand-work.`")

    table = [line for line in lines if line.startswith("|")]
    if not table or _cells(table[0]) != COLUMNS:
        found.append(f"table: the column row is not {COLUMNS}")
    rows = [_cells(line) for line in table[2:]]

    acts, presses = ceo_act_ids(), sandbox_presses()
    seen: set[str] = set()
    for cells in rows:
        if len(cells) != len(COLUMNS):
            found.append(f"row: {len(cells)} cells, not {len(COLUMNS)}: {cells}")
            continue
        card, epic, title, label, cls, why, sentence = cells
        name = card or "<no card>"
        if not CARD_RE.match(card):
            found.append(f"{name}: the Card cell is not a DRE id")
        if card in seen:
            found.append(f"{name}: listed twice")
        seen.add(card)
        if epic != "none" and not CARD_RE.match(epic):
            found.append(f"{name}: the Epic cell is neither a DRE id nor `none`")
        if not title:
            found.append(f"{name}: no title")
        if label not in LABELS:
            found.append(f"{name}: label {label!r} is not one of {LABELS}")
        if cls not in CLASSES:
            found.append(f"{name}: class {cls!r} is not one of the six")
            continue
        if not sentence or sentence.strip("\"“”'") == "":
            found.append(f"{name}: no deciding sentence")

        core = why
        disagreement = DISAGREE_RE.match(why)
        if disagreement:
            core = disagreement.group("core")
            if disagreement.group("label") != label or not _disagrees(label, cls):
                found.append(f"{name}: the Why cell claims a label disagreement "
                             f"that {label} and {cls} do not have")
        elif _disagrees(label, cls):
            found.append(f"{name}: {label} disagrees with {cls} and the Why "
                         f"cell does not say so")

        named = _acts_named(why, title, sentence)
        if cls != "kept" and named:
            found.append(f"{name}: names {', '.join(named)} and is classed {cls}, "
                         f"not kept — a ceo_acts act decides the class")

        if cls == "kept" and core not in acts | {"ceo-sign-in"}:
            found.append(f"{name}: a kept row names no ceo_acts id or ceo-sign-in")
        elif cls == "production" and core in ("", "—", "-"):
            found.append(f"{name}: a production row gives no reason")
        elif cls == "sandbox-staging":
            if core not in ("github", "console-press-unlisted"):
                found.append(f"{name}: a sandbox-staging row's Why is {core!r}")
            elif core == "github" and re.search(r"\bLinear\b|\bpress", sentence):
                found.append(f"{name}: a Linear card or a console press is "
                             f"classed sandbox-staging `github`")
        elif cls == "proof-run":
            press = re.fullmatch(r"sandbox press (\w+)", core)
            if core != "proof-card" and not (press and press.group(1) in presses):
                found.append(f"{name}: a proof-run row's Why is {core!r}")
        elif cls in ("business-decision", "machine-step") and core != "—":
            found.append(f"{name}: a {cls} row's Why is {core!r}, not `—`")

    if header and int(header.group(2)) != len(rows):
        found.append(f"count: the header says {header.group(2)} cards and the "
                     f"table holds {len(rows)} rows")

    headings = [i for i, line in enumerate(lines) if line.startswith("## ")]
    if not headings or lines[headings[-1]].strip() != QUESTION_HEADING:
        found.append(f"question: the last section is not `{QUESTION_HEADING}`")
    else:
        body = " ".join(line.strip() for line in lines[headings[-1] + 1:]).strip()
        if body.count("?") != 1:
            found.append("question: the last section does not hold exactly one question")
        if re.search(r"\bDRE-\d+", body):
            found.append("question: the question names a card number")

    for pattern, what in ((board_snapshot.EMAIL_RE, "an email address"),
                          (AWS_ACCOUNT_RE, "a 12-digit AWS account id"),
                          (PHONE_RE, "a phone number"),
                          (TOKEN_RE, "a token-shaped string")):
        if pattern.search(text):
            found.append(f"private: the file holds {what}")
    for marker in set(re.findall(r"<redacted-[a-z-]+>", text)) - set(MARKERS):
        found.append(f"private: {marker} is not one of the four markers")
    return found


# ---------------------------------------------------------------------------
# The committed file
# ---------------------------------------------------------------------------

def test_the_committed_list_holds_the_contract():
    assert LIST.exists(), f"{LIST.relative_to(ROOT)} is not committed"
    assert problems(LIST.read_text()) == []


def test_the_committed_list_has_rows_and_classes_them_all():
    text = LIST.read_text()
    rows = [_cells(line) for line in text.splitlines() if line.startswith("| DRE-")]
    count = int(HEADER_RE.match(text.splitlines()[0]).group(2))
    assert count > 0 and len(rows) == count
    assert {cells[4] for cells in rows} <= set(CLASSES)


def test_the_sandbox_press_list_is_read_from_the_standard():
    presses = sandbox_presses()
    assert "sendToPlanning" in presses and "askKpiWhy" in presses


# ---------------------------------------------------------------------------
# Small broken copies — each rule fails where it should
# ---------------------------------------------------------------------------

GOOD = """Read at 2026-12-07 10:40 PT: 6 cards in Hand-work.

| Card | Epic | Title | Label | Class | Why | Deciding sentence |
| -- | -- | -- | -- | -- | -- | -- |
| DRE-1 | DRE-10 | A new account | hand-step:machine | kept | billing-and-account-settings; label hand-step:machine disagrees | Its own AWS account. |
| DRE-2 | none | Sign in | hand-step:person | kept | ceo-sign-in | The password is his. |
| DRE-3 | none | Deploy | none | production | deploys the live console | It deploys the live console. |
| DRE-4 | DRE-10 | Stage a branch | none | sandbox-staging | github | Push a branch to the demo repo. |
| DRE-5 | DRE-10 | PROOF: it works | none | proof-run | sandbox press sendToPlanning | The run sends a card to Planning. |
| DRE-6 | none | File a fixture | none | machine-step | — | File one fixture card. |

## The question for the CEO

Which of these do you take yourself, and do you take them together or one by one?
"""


def _swap(old: str, new: str) -> str:
    assert old in GOOD
    return GOOD.replace(old, new, 1)


def test_the_good_copy_passes():
    assert problems(GOOD) == []


def test_a_copy_carrying_the_four_markers_passes():
    text = _swap("The password is his.",
                 "Mail <redacted-email> on <redacted-aws-account> with "
                 "<redacted-secret>, call <redacted-phone>.")
    assert problems(text) == []


def _fails(text: str, fragment: str) -> None:
    found = problems(text)
    assert any(fragment in p for p in found), found


def test_a_row_with_no_class_fails():
    _fails(_swap("| machine-step | — |", "|  | — |"), "is not one of the six")


def test_a_class_outside_the_six_fails():
    _fails(_swap("| machine-step | — |", "| hand-step | — |"), "is not one of the six")


def test_a_kept_row_with_no_act_fails():
    _fails(_swap("| kept | ceo-sign-in |", "| kept | — |"), "names no ceo_acts id")


def test_a_kept_row_with_an_unknown_act_fails():
    _fails(_swap("| kept | ceo-sign-in |", "| kept | aws-billing |"), "names no ceo_acts id")


def test_a_production_row_with_no_reason_fails():
    _fails(_swap("| production | deploys the live console |", "| production | — |"),
           "gives no reason")


def test_an_empty_deciding_sentence_fails():
    _fails(_swap("| File one fixture card. |", "|  |"), "no deciding sentence")


def test_a_card_listed_twice_fails():
    _fails(_swap("| DRE-6 | none | File", "| DRE-5 | none | File"), "listed twice")


def test_a_row_count_different_from_the_header_fails():
    _fails(_swap("PT: 6 cards", "PT: 7 cards"), "the header says 7")


def test_a_missing_header_fails():
    _fails(_swap("Read at 2026-12-07 10:40 PT:", "Read at 2026-12-07 PT:"), "header")


def test_a_sandbox_staging_row_outside_its_words_fails():
    _fails(_swap("| sandbox-staging | github |", "| sandbox-staging | sandbox |"),
           "sandbox-staging row's Why")


def test_a_linear_card_classed_sandbox_staging_github_fails():
    _fails(_swap("Push a branch to the demo repo.", "File a fixture card in Linear."),
           "classed sandbox-staging `github`")


def test_a_proof_run_row_outside_its_words_fails():
    _fails(_swap("| sandbox press sendToPlanning |", "| proof |"), "proof-run row's Why")


def test_a_proof_run_press_off_the_list_fails():
    _fails(_swap("| sandbox press sendToPlanning |", "| sandbox press notAPress |"),
           "proof-run row's Why")


def test_a_missing_question_section_fails():
    _fails(GOOD.split(QUESTION_HEADING)[0], "question: the last section")


def test_a_question_naming_a_card_fails():
    _fails(_swap("Which of these", "Which of DRE-1 and these"), "names a card number")


def test_a_section_holding_no_question_fails():
    _fails(_swap("one by one?", "one by one."), "exactly one question")


def test_a_machine_label_classed_production_must_say_so():
    _fails(_swap("| none | production | deploys the live console |",
                 "| hand-step:machine | production | deploys the live console |"),
           "does not say so")


def test_a_person_label_classed_machine_step_must_say_so():
    _fails(_swap("| none | machine-step | — |", "| hand-step:person | machine-step | — |"),
           "does not say so")


def test_a_disagreement_the_row_does_not_have_fails():
    _fails(_swap("| ceo-sign-in |", "| ceo-sign-in; label hand-step:person disagrees |"),
           "claims a label disagreement")


def test_a_missing_epic_cell_fails():
    _fails(_swap("| DRE-2 | none |", "| DRE-2 | the epic |"), "Epic cell")


def test_a_renamed_column_fails():
    _fails(_swap("| Why | Deciding sentence |", "| Why | Sentence |"), "the column row")


def test_a_row_short_of_a_cell_fails():
    _fails(_swap("| machine-step | — | File one fixture card. |", "| machine-step | — |"),
           "6 cells, not 7")


def test_a_card_cell_that_is_not_a_dre_id_fails():
    _fails(_swap("| DRE-6 |", "| D-6 |"), "the Card cell is not a DRE id")


def test_an_empty_title_fails():
    _fails(_swap("| File a fixture |", "|  |"), "no title")


def test_a_label_outside_the_three_fails():
    _fails(_swap("| DRE-3 | none | Deploy | none |", "| DRE-3 | none | Deploy | hand-step |"),
           "is not one of")


def test_a_machine_step_row_with_a_reason_fails():
    _fails(_swap("| machine-step | — |", "| machine-step | files a card |"),
           "a machine-step row's Why is 'files a card'")


def test_a_business_decision_row_with_a_reason_fails():
    _fails(_swap("| DRE-6 | none | File a fixture | none | machine-step | — |",
                 "| DRE-6 | none | File a fixture | none | business-decision | spends |"),
           "a business-decision row's Why is 'spends'")


def test_a_person_label_classed_proof_run_must_say_so():
    _fails(_swap("| DRE-5 | DRE-10 | PROOF: it works | none |",
                 "| DRE-5 | DRE-10 | PROOF: it works | hand-step:person |"),
           "does not say so")


def test_a_production_row_naming_a_ceo_act_id_fails():
    _fails(_swap("| deploys the live console |",
                 "| deploys the live console and github-branch-protection |"),
           "names github-branch-protection and is classed production")


def test_a_production_row_carrying_a_ceo_act_phrase_fails():
    _fails(_swap("It deploys the live console.",
                 "It deploys the live console and sets branch protection on main."),
           "names github-branch-protection and is classed production")


def test_a_production_row_setting_a_ruleset_fails():
    _fails(_swap("It deploys the live console.",
                 "It deploys the live console and sets a ruleset on main."),
           "names github-branch-protection and is classed production")


def test_a_production_row_naming_a_ceo_sign_in_fails():
    _fails(_swap("| deploys the live console |", "| ceo-sign-in, then deploys |"),
           "names ceo-sign-in and is classed production")


def test_a_kept_row_naming_its_act_passes():
    assert problems(_swap("Its own AWS account.", "Its own AWS account and a paid seat.")) == []


@pytest.mark.parametrize("value", [
    "sid@example.com",
    "account 123456789012 here",
    "ghp_abcdefghijklmnop",
    "gho_abcdefghijklmnop",
    "ghs_abcdefghijklmnop",
    "github_pat_11ABCDEFG",
    "AKIAABCDEFGHIJKLMNOP",
    "lin_api_abcdef",
    "sk-ant-abcdef",
    "xoxb-1234-5678",
    "512-555-0199",
    "(512) 555-0199",
    "512.555.0199",
    "+1 512 555 0199",
    "+44 20 7946 0958",
])
def test_a_private_value_fails(value):
    _fails(_swap("The password is his.", f"The password is {value}."), "private:")


def test_a_longer_digit_run_is_not_an_account_id():
    assert problems(_swap("The password is his.", "Run 1234567890123 ended.")) == []


def test_a_date_or_a_size_is_not_a_phone_number():
    assert problems(_swap("The password is his.",
                          "Read 2026-12-07 10:40, at 2880 x 1800, after 11 PM–3 AM.")) == []


def test_an_unknown_marker_fails():
    _fails(_swap("The password is his.", "The password is <redacted-name>."),
           "not one of the four markers")


def test_the_contact_marker_is_not_offered_as_enforced():
    _fails(_swap("The password is his.", "Ask <redacted-contact>."),
           "not one of the four markers")
