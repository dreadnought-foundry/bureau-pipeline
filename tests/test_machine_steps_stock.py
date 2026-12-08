"""RED-first: the machine-step stock and the sandbox fixture (DRE-9731, epic DRE-9716).

DRE-9723 committed `docs/hand-work-list-2026-12.md`: every card in Hand-work
at one read time, each classed. The stock is exactly the rows of that list
whose `Class` is `machine-step`, whatever the card's `hand-step:` label says.
DRE-9731 reads each of them again in full, gives it one of five stock classes,
writes the rows for the steps an op covers, and records every card in
`docs/machine-steps-stock.md`, which the epic's PROOF reads. This test holds
that record to the list, to its seven columns and to the rows files it names.

bureau-pipeline is public and a commit is permanent (DRE-3918), so the record
and every rows file are also scanned for an email address, a 12-digit AWS
account id, a phone number and a token-shaped string — the same patterns
`tests/test_hand_work_list.py` holds the list to — and no op's field may carry
one of the five markers, because the op would apply the marker as the value.

The same pull request carries four sandbox fixture rows files whose `card` is
DRE-9731, one per kind. They are checked two ways: a dry run of
`machine_steps.py apply` with `gh`, Linear and the grant read stubbed, and
`operator_do_ops.check(..., row=True)` against this card's own title and
description, committed word for word as `tests/fixtures/machine-steps-fixture-card.md`,
with nothing stubbed — the call the live apply makes for a row.

Every rule is shown twice: once against the committed files, and once against
a small broken copy, so a rule that stops failing is caught rather than trusted.

Run: cd bureau-pipeline && python3 -m pytest tests/test_machine_steps_stock.py -v
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import board_snapshot  # noqa: E402
import machine_steps  # noqa: E402
import operator_do_ops  # noqa: E402
import test_hand_work_list as hand_work  # noqa: E402 — the list's own patterns
import test_machine_steps as rig  # noqa: E402 — the Board, Shell and Console stubs

LIST = ROOT / "docs" / "hand-work-list-2026-12.md"
STOCK = ROOT / "docs" / "machine-steps-stock.md"
ROWS_DIR = ".github/bureau/machine-steps"
FIXTURE_CARD = ROOT / "tests" / "fixtures" / "machine-steps-fixture-card.md"
REPO_MAP = ROOT / "config" / "repo-map.json"

CARD = "DRE-9731"
TITLE = ("bureau-pipeline: the Hand-work machine steps and the sandbox fixture are written "
         "as rows in one pull request, and every card left is listed with its reason")
FIXTURE_VARIABLE = "MACHINE_STEPS_FIXTURE"
FIXTURE_KINDS = ("variable", "bot-pr", "linear-admin", "workflow")

STOCK_CLASSES = ("rows", "part-rows", "no-op", "closed", "not-a-machine-step")
COLUMNS = ["Card", "Label", "Stock class", "Deciding sentence", "Rows file", "Close",
           "Next step"]
DASH = "—"
CLOSES = ("record-outcome", "card-done", "own-pr-merge")
NONE_CLOSE = "none — "
CONTINUES = "continues — "
DISAGREES = "; disagrees with the list"
MARKERS = hand_work.MARKERS + ("<redacted-contact>",)
ORG = "dreadnought-foundry/"
NOT_A_ROW_KINDS = ("deploy", "script")

DRE_9296_HEADING = "## DRE-9296 — the rows that read the Operator Agent"
RECEIPT_WORDS = "🧾 machine-step:"
RAN_WORDS = "machine-step: <card> ran:"

OPENING_RE = re.compile(
    r"^Stock from docs/hand-work-list-2026-12\.md, read at "
    r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) PT: (\d+) machine-step cards\.$")
SHADOW_RE = re.compile(
    r"^shadow-run: MACHINE_STEPS_LIVE clean would-write=(\d+) refused=0 skipped=0 held=0$")


# --------------------------------------------------------------------------- #
# the reading                                                                  #
# --------------------------------------------------------------------------- #


def _table(text: str) -> list[str]:
    """The first contiguous block of `|` lines."""
    block: list[str] = []
    for line in text.splitlines():
        if line.startswith("|"):
            block.append(line)
        elif block:
            break
    return block


def list_stock(list_text: str) -> tuple[str | None, dict[str, str]]:
    """The list's read time, and `{card: label}` for every row it classes
    `machine-step`."""
    lines = list_text.splitlines()
    header = hand_work.HEADER_RE.match(lines[0]) if lines else None
    stock = {}
    for line in _table(list_text)[2:]:
        cells = hand_work._cells(line)
        if len(cells) == len(hand_work.COLUMNS):
            row = dict(zip(hand_work.COLUMNS, cells))
            if row["Class"] == "machine-step":
                stock[row["Card"]] = row["Label"]
    return (header.group(1) if header else None), stock


def private_problems(name: str, text: str) -> list[str]:
    """Each private value `text` carries, by the list's own patterns."""
    found = []
    for what, pattern in (("an email address", board_snapshot.EMAIL_RE),
                          ("a 12-digit account id", hand_work.AWS_ACCOUNT_RE),
                          ("a token-shaped string", hand_work.TOKEN_RE),
                          ("a phone number", hand_work.PHONE_RE)):
        if pattern.search(text):
            found.append(f"{name}: carries {what}")
    return found


def rows_file_problems(name: str, plan) -> list[str]:
    """What a rows file may never carry, whoever's card it is."""
    found = private_problems(name, json.dumps(plan, ensure_ascii=False))
    if not isinstance(plan, dict):
        return found + [f"{name}: not a JSON object"]
    if plan.get("kind") in NOT_A_ROW_KINDS:
        found.append(f"{name}: names a {plan['kind']} step")
    for index, op in enumerate(plan.get("ops") or [], start=1):
        if not isinstance(op, dict):
            continue
        if op.get("op") == "script":
            found.append(f"{name}: op {index} names a script step")
        for field, value in op.items():
            if field == "op":
                continue
            for text in operator_do_ops._strings(value):
                if any(marker in text for marker in MARKERS):
                    found.append(f"{name}: op {index} field `{field}` carries a marker")
        repo = op.get("repo")
        if isinstance(repo, str) and not repo.startswith(ORG):
            found.append(f"{name}: op {index} names `{repo}`, outside {ORG}")
        variable = op.get("name")
        if (op.get("op", "").startswith("variable-") and isinstance(variable, str)
                and variable.upper().endswith("_LIVE")):
            found.append(f"{name}: op {index} names the switch `{variable}`")
    return found


def problems(list_text: str, stock_text: str, root: Path) -> list[str]:
    """Every way the record breaks its contract with the list, with the rows
    files it names under `root`. Empty means the record holds."""
    found: list[str] = []
    read_at, stock = list_stock(list_text)
    lines = stock_text.splitlines()

    opening = OPENING_RE.match(lines[0]) if lines else None
    if not opening:
        found.append("opening: the first line is not `Stock from docs/hand-work-list-2026-12.md, "
                     "read at <the list's read time> PT: <N> machine-step cards.`")
    elif opening.group(1) != read_at:
        found.append(f"opening: read at {opening.group(1)}, and the list was read at {read_at}")
    elif int(opening.group(2)) != len(stock):
        found.append(f"opening: {opening.group(2)} cards, and the list classes {len(stock)} "
                     "machine-step")

    table = _table(stock_text)
    if not table or hand_work._cells(table[0]) != COLUMNS:
        found.append(f"table: the column row is not {COLUMNS}")
        return found

    seen: set[str] = set()
    for line in table[2:]:
        cells = hand_work._cells(line)
        if len(cells) != len(COLUMNS):
            found.append(f"row: {len(cells)} cells, not {len(COLUMNS)}: {cells}")
            continue
        card, label, cls, sentence, files, close, next_step = cells
        name = card or "<no card>"
        if card in seen:
            found.append(f"{name}: two rows")
        seen.add(card)
        if card not in stock:
            found.append(f"{name}: the list does not class it machine-step")
        elif label != stock[card]:
            found.append(f"{name}: label {label!r}, and the list's is {stock[card]!r}")
        if cls not in STOCK_CLASSES:
            found.append(f"{name}: stock class {cls!r} is not one of {STOCK_CLASSES}")
        quoted = sentence[:-len(DISAGREES)] if sentence.endswith(DISAGREES) else sentence
        if not quoted.strip() or quoted.strip() == DASH:
            found.append(f"{name}: the deciding sentence is empty")
        if cls == "not-a-machine-step" and not sentence.endswith(DISAGREES):
            found.append(f"{name}: classed not-a-machine-step and does not say it disagrees "
                         "with the list")
        if next_step != DASH:
            found.append(f"{name}: next step {next_step!r} is not {DASH}")
        if cls in ("rows", "part-rows"):
            found += _rows_cells(name, cls, files, close, root)
        elif cls in STOCK_CLASSES:
            if files != DASH:
                found.append(f"{name}: a {cls} card names a rows file")
            if close != DASH:
                found.append(f"{name}: a {cls} card's close is {close!r}, not {DASH}")

    for card in sorted(set(stock) - seen):
        found.append(f"{card}: classed machine-step on the list and has no row")
    return found


def _rows_cells(name: str, cls: str, files: str, close: str, root: Path) -> list[str]:
    found = []
    paths = [] if files == DASH else [p.strip() for p in files.split(",") if p.strip()]
    if not paths:
        found.append(f"{name}: a {cls} card names no rows file")
    if cls == "rows" and not (close in CLOSES or (close.startswith(NONE_CLOSE)
                                                  and close[len(NONE_CLOSE):].strip())):
        found.append(f"{name}: close {close!r} is not {', '.join(CLOSES)} or `{NONE_CLOSE}<reason>`")
    if cls == "part-rows" and not (close.startswith(CONTINUES)
                                   and close[len(CONTINUES):].strip()):
        found.append(f"{name}: close {close!r} does not open `{CONTINUES}`")
    remains = close[len(CONTINUES):]
    for path in paths:
        target = root / path.strip("`")
        if not target.is_file():
            found.append(f"{name}: rows file {path} does not exist")
            continue
        plan = json.loads(target.read_text(encoding="utf-8"))
        if plan.get("card") != name:
            found.append(f"{name}: rows file {path} names card {plan.get('card')!r}")
        continues = plan.get("continues")
        if cls == "rows" and continues is not None:
            found.append(f"{name}: rows file {path} carries a continues on a rows card")
        if cls == "part-rows":
            if continues is None:
                found.append(f"{name}: rows file {path} carries a null continues on a "
                             "part-rows card")
            elif not isinstance(continues, dict) or continues.get("remains") != remains:
                found.append(f"{name}: rows file {path} remains is not the close cell's "
                             f"{remains!r}")
    return found


def _rows_files(root: Path) -> list[Path]:
    folder = root / ROWS_DIR
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


def _fixture_files() -> list[Path]:
    return [path for path in _rows_files(ROOT)
            if json.loads(path.read_text(encoding="utf-8")).get("card") == CARD]


# --------------------------------------------------------------------------- #
# the committed record                                                         #
# --------------------------------------------------------------------------- #


def test_the_committed_record_holds_against_the_list():
    assert problems(LIST.read_text(encoding="utf-8"), STOCK.read_text(encoding="utf-8"),
                    ROOT) == []


def test_the_list_classes_at_least_one_card_machine_step():
    """A list with no stock would make every row rule above vacuous."""
    _read_at, stock = list_stock(LIST.read_text(encoding="utf-8"))
    assert stock


def test_the_committed_record_carries_no_private_value():
    assert private_problems("record", STOCK.read_text(encoding="utf-8")) == []


def test_every_committed_rows_file_carries_nothing_a_row_never_may():
    found = []
    for path in _rows_files(ROOT):
        found += rows_file_problems(path.name, json.loads(path.read_text(encoding="utf-8")))
    assert found == []


def test_the_record_carries_the_dre_9296_section_with_a_replacement_under_each_criterion():
    text = STOCK.read_text(encoding="utf-8")
    assert DRE_9296_HEADING in text.splitlines()
    section = text.split(DRE_9296_HEADING, 1)[1].split("\n## ", 1)[0]
    # Two criteria quoted, each followed by its replacement.
    assert section.count("**Criterion") == 2
    assert section.count("**Replacement") == 2
    for replacement in section.split("**Replacement")[1:]:
        body = replacement.split("**Criterion", 1)[0]
        assert RECEIPT_WORDS in body
        assert RAN_WORDS in body


def test_the_dre_9296_section_quotes_both_criteria_word_for_word():
    text = STOCK.read_text(encoding="utf-8")
    section = text.split(DRE_9296_HEADING, 1)[1].split("\n## ", 1)[0]
    assert ("The pipeline did a step and the holds ended: on a card that was in `Hand-work` "
            "classed `machine, kind variable`") in section
    assert ("A blocker went to its owner: the record quotes a `🧹 hygiene: hyg-blocker-owner` "
            "notice posted after the release") in section
    assert "says it was routed to the Operator Agent" in section


# --------------------------------------------------------------------------- #
# small broken copies of the committed record                                  #
# --------------------------------------------------------------------------- #


def _committed() -> tuple[str, str]:
    return LIST.read_text(encoding="utf-8"), STOCK.read_text(encoding="utf-8")


def _row(stock_text: str, card: str) -> str:
    return next(line for line in _table(stock_text) if line.startswith(f"| {card} |"))


def _swap_cell(line: str, column: str, value: str) -> str:
    cells = hand_work._cells(line)
    cells[COLUMNS.index(column)] = value
    return "| " + " | ".join(cells) + " |"


def test_a_stock_card_with_no_row_fails():
    list_text, stock_text = _committed()
    _read_at, stock = list_stock(list_text)
    card = sorted(stock)[0]
    broken = stock_text.replace(_row(stock_text, card) + "\n", "")
    assert f"{card}: classed machine-step on the list and has no row" in problems(
        list_text, broken, ROOT)


def test_a_row_for_a_card_the_list_does_not_class_machine_step_fails():
    list_text, stock_text = _committed()
    _read_at, stock = list_stock(list_text)
    line = _row(stock_text, sorted(stock)[0])
    # DRE-8094, an AWS account, is `hand-step:machine` and classed `kept`.
    extra = _swap_cell(_swap_cell(line, "Card", "DRE-8094"), "Label", "hand-step:machine")
    broken = stock_text.replace(line, f"{line}\n{extra}")
    assert "DRE-8094: the list does not class it machine-step" in problems(
        list_text, broken, ROOT)


def test_a_card_with_two_rows_fails():
    list_text, stock_text = _committed()
    _read_at, stock = list_stock(list_text)
    card = sorted(stock)[0]
    line = _row(stock_text, card)
    assert f"{card}: two rows" in problems(list_text, stock_text.replace(line, f"{line}\n{line}"),
                                           ROOT)


def test_a_stock_class_outside_the_five_fails():
    list_text, stock_text = _committed()
    card = sorted(list_stock(list_text)[1])[0]
    line = _row(stock_text, card)
    broken = stock_text.replace(line, _swap_cell(line, "Stock class", "machine-step"))
    assert any(p.startswith(f"{card}: stock class 'machine-step'")
               for p in problems(list_text, broken, ROOT))


@pytest.mark.parametrize("empty", ["", DASH])
def test_an_empty_deciding_sentence_fails(empty):
    list_text, stock_text = _committed()
    card = sorted(list_stock(list_text)[1])[0]
    line = _row(stock_text, card)
    broken = stock_text.replace(line, _swap_cell(line, "Deciding sentence", empty))
    assert f"{card}: the deciding sentence is empty" in problems(list_text, broken, ROOT)


def test_a_next_step_other_than_a_dash_fails():
    list_text, stock_text = _committed()
    card = sorted(list_stock(list_text)[1])[0]
    line = _row(stock_text, card)
    broken = stock_text.replace(line, _swap_cell(line, "Next step", "DRE-9999"))
    assert f"{card}: next step 'DRE-9999' is not {DASH}" in problems(list_text, broken, ROOT)


def test_a_label_other_than_the_lists_fails():
    list_text, stock_text = _committed()
    _read_at, stock = list_stock(list_text)
    card = sorted(stock)[0]
    line = _row(stock_text, card)
    broken = stock_text.replace(line, _swap_cell(line, "Label", "hand-step:person"))
    assert any(p.startswith(f"{card}: label 'hand-step:person'")
               for p in problems(list_text, broken, ROOT))


def test_an_opening_line_counting_other_than_the_list_fails():
    list_text, stock_text = _committed()
    first = stock_text.splitlines()[0]
    broken = stock_text.replace(first, re.sub(r"PT: \d+ ", "PT: 99 ", first), 1)
    assert any(p.startswith("opening: 99 cards") for p in problems(list_text, broken, ROOT))


@pytest.mark.parametrize("value, what", [
    ("write to <redacted-email> or to someone@example.com", "an email address"),
    ("the account 123456789012 is the one", "a 12-digit account id"),
    ("the key ghp_abcdefghijklmnop leaked", "a token-shaped string"),
    ("the key AKIAABCDEFGHIJKLMNOP leaked", "a token-shaped string"),
    ("call 512-555-0199 first", "a phone number"),
])
def test_a_private_value_in_the_record_fails(value, what):
    _list_text, stock_text = _committed()
    assert f"record: carries {what}" in private_problems("record", f"{stock_text}\n{value}\n")


def test_a_record_carrying_the_five_markers_passes():
    _list_text, stock_text = _committed()
    marked = f"{stock_text}\nQuoted: {' '.join(MARKERS)}.\n"
    assert private_problems("record", marked) == []


# --------------------------------------------------------------------------- #
# a small world, for the rules the rows and part-rows rows carry               #
# --------------------------------------------------------------------------- #


SMALL_LIST = """Read at 2026-12-07 10:40 PT: 3 cards in Hand-work.

| Card | Epic | Title | Label | Class | Why | Deciding sentence |
| -- | -- | -- | -- | -- | -- | -- |
| DRE-1 | none | one | none | machine-step | — | Set `SOME_FLAG`. |
| DRE-2 | none | two | hand-step:person | machine-step | — | Set `OTHER_FLAG`, then sign in. |
| DRE-3 | none | three | hand-step:machine | kept | ceo-sign-in | Sign in. |
"""

SMALL_STOCK = """Stock from docs/hand-work-list-2026-12.md, read at 2026-12-07 10:40 PT: 2 machine-step cards.

| Card | Label | Stock class | Deciding sentence | Rows file | Close | Next step |
| -- | -- | -- | -- | -- | -- | -- |
| DRE-1 | none | rows | Set `SOME_FLAG`. | .github/bureau/machine-steps/DRE-1-flag.json | card-done | — |
| DRE-2 | hand-step:person | part-rows | Set `OTHER_FLAG`, then sign in. | .github/bureau/machine-steps/DRE-2-flag.json | continues — the sign-in | — |
"""


def _small_plan(card: str, name: str, continues=None) -> dict:
    return {"card": card, "kind": "variable", "step": f"set {name}",
            "reason": "the card asks it", "continues": continues,
            "ops": [{"op": "variable-set", "repo": "dreadnought-foundry/bureau-pipeline",
                     "name": name, "value": "true"}]}


@pytest.fixture
def small(tmp_path):
    folder = tmp_path / ROWS_DIR
    folder.mkdir(parents=True)
    plans = {"DRE-1-flag.json": _small_plan("DRE-1", "SOME_FLAG"),
             "DRE-2-flag.json": _small_plan(
                 "DRE-2", "OTHER_FLAG",
                 {"after": "2026-12-08T18:00Z", "remains": "the sign-in"})}

    def write(name: str, plan) -> None:
        (folder / name).write_text(json.dumps(plan), encoding="utf-8")

    for name, plan in plans.items():
        write(name, plan)
    return tmp_path, plans, write


def test_the_small_world_holds(small):
    root, _plans, _write = small
    assert problems(SMALL_LIST, SMALL_STOCK, root) == []


def test_a_rows_row_naming_no_rows_file_fails(small):
    root, _plans, _write = small
    broken = SMALL_STOCK.replace(".github/bureau/machine-steps/DRE-1-flag.json", DASH)
    assert "DRE-1: a rows card names no rows file" in problems(SMALL_LIST, broken, root)


def test_a_part_rows_row_naming_a_rows_file_that_does_not_exist_fails(small):
    root, _plans, _write = small
    (root / ROWS_DIR / "DRE-2-flag.json").unlink()
    assert ("DRE-2: rows file .github/bureau/machine-steps/DRE-2-flag.json does not exist"
            in problems(SMALL_LIST, SMALL_STOCK, root))


@pytest.mark.parametrize("close", ["closed", "none", "none — ", "own-pr", DASH])
def test_a_rows_row_whose_close_is_not_a_close_rule_fails(small, close):
    root, _plans, _write = small
    broken = SMALL_STOCK.replace("| card-done |", f"| {close} |")
    assert any(p.startswith("DRE-1: close ") for p in problems(SMALL_LIST, broken, root))


@pytest.mark.parametrize("close", ["record-outcome", "card-done", "own-pr-merge",
                                   "none — the card is a standing card, and its receipt shows it"])
def test_a_rows_row_whose_close_is_a_close_rule_passes(small, close):
    root, _plans, _write = small
    broken = SMALL_STOCK.replace("| card-done |", f"| {close} |")
    assert problems(SMALL_LIST, broken, root) == []


def test_a_rows_rows_file_with_a_continues_fails(small):
    root, plans, write = small
    write("DRE-1-flag.json", {**plans["DRE-1-flag.json"],
                              "continues": {"after": "2026-12-08T18:00Z", "remains": "x"}})
    assert ("DRE-1: rows file .github/bureau/machine-steps/DRE-1-flag.json carries a continues "
            "on a rows card") in problems(SMALL_LIST, SMALL_STOCK, root)


def test_a_part_rows_close_not_opening_continues_fails(small):
    root, _plans, _write = small
    broken = SMALL_STOCK.replace("| continues — the sign-in |", "| card-done |")
    assert any(p.startswith("DRE-2: close 'card-done' does not open")
               for p in problems(SMALL_LIST, broken, root))


def test_a_part_rows_rows_file_with_a_null_continues_fails(small):
    root, plans, write = small
    write("DRE-2-flag.json", {**plans["DRE-2-flag.json"], "continues": None})
    assert ("DRE-2: rows file .github/bureau/machine-steps/DRE-2-flag.json carries a null "
            "continues on a part-rows card") in problems(SMALL_LIST, SMALL_STOCK, root)


def test_a_part_rows_rows_file_whose_remains_is_not_the_cells_fails(small):
    root, plans, write = small
    write("DRE-2-flag.json", {**plans["DRE-2-flag.json"],
                              "continues": {"after": "2026-12-08T18:00Z",
                                            "remains": "something else"}})
    assert any(p.startswith("DRE-2: rows file .github/bureau/machine-steps/DRE-2-flag.json "
                            "remains is not")
               for p in problems(SMALL_LIST, SMALL_STOCK, root))


def test_a_not_a_machine_step_row_that_does_not_say_it_disagrees_fails(small):
    root, _plans, _write = small
    row = ("| DRE-1 | none | not-a-machine-step | Set `SOME_FLAG`. | — | — | — |")
    broken = SMALL_STOCK.replace(_row(SMALL_STOCK, "DRE-1"), row)
    assert ("DRE-1: classed not-a-machine-step and does not say it disagrees with the list"
            in problems(SMALL_LIST, broken, root))
    said = broken.replace("Set `SOME_FLAG`. |", f"Set `SOME_FLAG`.{DISAGREES} |")
    assert problems(SMALL_LIST, said, root) == []


def test_a_no_op_row_naming_a_rows_file_or_a_close_fails(small):
    root, _plans, _write = small
    row = "| DRE-1 | none | no-op | Set `SOME_FLAG`. | — | card-done | — |"
    broken = SMALL_STOCK.replace(_row(SMALL_STOCK, "DRE-1"), row)
    assert "DRE-1: a no-op card's close is 'card-done', not —" in problems(
        SMALL_LIST, broken, root)


# --------------------------------------------------------------------------- #
# the rows directory: what a row never carries                                 #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("change, what", [
    (lambda p: p["ops"][0].update(name="MACHINE_STEPS_LIVE"), "names the switch"),
    (lambda p: p["ops"][0].update(name="name_guard_live"), "names the switch"),
    (lambda p: p["ops"][0].update(repo="someone-else/bureau-pipeline"), "outside"),
    (lambda p: p.update(kind="deploy"), "names a deploy step"),
    (lambda p: p.update(kind="script"), "names a script step"),
    (lambda p: p["ops"].append({"op": "script", "repo": "dreadnought-foundry/bureau-pipeline",
                                "path": "scripts/proof_release.py", "args": []}),
     "names a script step"),
    (lambda p: p["ops"][0].update(value="<redacted-secret>"), "carries a marker"),
    (lambda p: p["ops"][0].update(value="<redacted-contact>"), "carries a marker"),
    (lambda p: p.update(step="mail someone@example.com"), "carries an email address"),
    (lambda p: p.update(reason="account 123456789012"), "carries a 12-digit account id"),
    (lambda p: p["ops"][0].update(value="xoxb-1234-5678"), "carries a token-shaped string"),
])
def test_a_rows_file_carrying_what_a_row_never_may_fails(change, what):
    plan = _small_plan("DRE-1", "SOME_FLAG")
    assert rows_file_problems("DRE-1-flag.json", plan) == []
    change(plan)
    assert any(what in p for p in rows_file_problems("DRE-1-flag.json", plan))


def test_a_marker_in_a_step_or_remains_is_allowed():
    plan = _small_plan("DRE-1", "SOME_FLAG",
                       {"after": "2026-12-08T18:00Z", "remains": "write to <redacted-email>"})
    plan["step"] = "ask <redacted-contact>"
    assert rows_file_problems("DRE-1-flag.json", plan) == []


# --------------------------------------------------------------------------- #
# the sandbox fixture                                                          #
# --------------------------------------------------------------------------- #


def _card_text() -> str:
    return FIXTURE_CARD.read_text(encoding="utf-8")


def test_the_fixture_card_text_opens_with_this_cards_title_then_a_blank_line():
    lines = _card_text().splitlines()
    assert lines[0] == TITLE
    assert lines[1] == ""
    assert lines[2].strip()


def test_the_fixture_card_text_carries_no_private_value():
    found = private_problems("fixture card", _card_text())
    # The card names the token prefixes it scans for; none is followed by a token.
    assert [p for p in found if "token" not in p] == []
    assert not re.search(r"(?<![A-Za-z0-9])(?:ghp_|gho_|ghs_|github_pat_|lin_api_)[A-Za-z0-9]",
                         _card_text())


def test_four_fixture_files_one_per_kind_each_naming_this_card():
    files = _fixture_files()
    kinds = sorted(json.loads(p.read_text(encoding="utf-8"))["kind"] for p in files)
    assert kinds == sorted(FIXTURE_KINDS)


@pytest.mark.parametrize("kind", FIXTURE_KINDS)
def test_each_fixture_file_passes_the_rows_check_against_this_cards_own_text(kind):
    repo_map = json.loads(REPO_MAP.read_text(encoding="utf-8"))
    plans = [json.loads(p.read_text(encoding="utf-8")) for p in _fixture_files()]
    plan = next(p for p in plans if p["kind"] == kind)
    assert operator_do_ops.check(plan, _card_text(), repo_map, "bureau-pipeline",
                                 row=True) == (True, [])


def test_the_variable_fixture_is_refused_once_its_name_leaves_the_cards_text():
    repo_map = json.loads(REPO_MAP.read_text(encoding="utf-8"))
    plan = next(json.loads(p.read_text(encoding="utf-8")) for p in _fixture_files()
                if json.loads(p.read_text(encoding="utf-8"))["kind"] == "variable")
    text = _card_text().replace(FIXTURE_VARIABLE, "")
    ok, refusals = operator_do_ops.check(plan, text, repo_map, "bureau-pipeline", row=True)
    assert not ok
    assert any(FIXTURE_VARIABLE in r and "not quoted" in r for r in refusals)


@pytest.fixture
def _no_credentials(monkeypatch):
    for name in machine_steps.SECRETS:
        monkeypatch.delenv(name, raising=False)


def test_a_dry_run_over_the_four_fixture_files_is_clean_and_writes_at_least_8(
        tmp_path, capsys, _no_credentials):
    folder = tmp_path / ROWS_DIR
    folder.mkdir(parents=True)
    for path in _fixture_files():
        (folder / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    title, _blank, description = _card_text().partition("\n\n")
    board, shell, console = rig.Board(), rig.Shell(), rig.Console()
    board.add(CARD, title=title, description=description,
              labels=("repo:bureau-pipeline", "initiative:bureau", "agent:devops"))
    with board.patched(), shell.patched(), console.patched():
        assert rig._round(tmp_path, dry_run=True) == 0
    out = capsys.readouterr().out
    assert shell.ran == [] and board.posted == [] and console.calls == []
    last = out.strip().splitlines()[-1]
    match = SHADOW_RE.match(last)
    assert match, out
    assert int(match.group(1)) >= 8
    assert out.count(f"machine-step: {CARD} would run: ") == 10
