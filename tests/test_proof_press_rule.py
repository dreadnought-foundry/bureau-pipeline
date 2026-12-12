"""Whose press it is, as the documents a proof is written from say it (DRE-6842, DRE-7778).

Two proof cards reached the CEO's list on 2026-10-10 on a row worded
`needs the CEO's press`: DRE-6638 (one project's Builders set to Sonnet 5.5, on
the sandbox project) and DRE-6663 (Not doing pressed on one groom card).
Neither press was his. The CEO decided on 2026-10-07 that the operator makes
signed-in console presses for proofs without asking, and DRE-6842 wrote every
press on the sandbox project as the operator's row.

On 2026-10-22, at 9:40 PM PT, 10 of the 15 open agent-bureau proof records
were waiting on such a press, the oldest since 2026-10-08. That night the CEO
restored his 2026-10-04 intent for DRE-5809 — "make sure you never need me" —
and DRE-7778 wrote it down (epic DRE-7772): a press on the sandbox project
`agent-bureau-demo` that is on the standard's one list is the proof run's own
step, a criterion opening `Sandbox press:`, made as the console proof-reader.
The standard states it once and carries the list. The proof brief and the
planner's brief point to it. Every other press the operator can make keeps the
operator's row, and only a business decision of his keeps the CEO's.

Each test below fails, naming the file, when a document drops the rule, drops
the list or its line, gives a press on the list as the operator's row, or
teaches a grammar the dispatcher does not read.

DRE-7954 (epic DRE-7944) took the operator's row out of the proof run's own
instructions — `briefs/proof.md` and `proof-task.yml`'s prompt. A press
outside the sandbox is an OPERATOR card the proof is blocked by, and the run
reads its result; an older card still wording a person's press as a wait gets
`operator-step-unblocked`, so its record closes with a fix card. Only the CEO's
press stays, for his business decisions.

DRE-7955 did the same for the planner's brief and the standard, and none of
the three documents quotes the operator's row any more. DRE-9734 then took the
operator card out from in front of the proof: every press not on the list, and
every press outside the sandbox, goes where the standard's rule for a card for
a person sends it (`RULE`), in all three documents. The dispatcher still reads that row on an older
card's record, so the grammar tests below still hold its reader.
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
# `reconcile` reads `os.environ["REPO"]` at import, and `proof_dispatch`
# imports it; `test_proof_record.py` sets it the same way.
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")

import linear_ops  # noqa: E402
import plan_proof_reach  # noqa: E402 — the person rows the plan critic reads
import proof_dispatch  # noqa: E402 — the operator's-press event the hold is written for
import proof_record  # noqa: E402
from test_american_english_standard import BRITISH  # noqa: E402
# The phrases a text says while one project is the only sandbox — the same
# list DRE-9835's test reads over the standard and the planner brief.
from test_no_person_a_proof_waits_on import ONE_SANDBOX  # noqa: E402

PLANNER = ROOT / "briefs" / "planner.md"
PROOF = ROOT / "briefs" / "proof.md"
STANDARD = ROOT / "standards" / "card-quality.md"
PROOF_TASK = ROOT / ".github" / "workflows" / "proof-task.yml"

PROOF_CARD_HEADING = "## Every epic ends with a proof card"
PRESS_HEADING = "## A press only the CEO can make, and his answer"
TOUCH_HEADING = "## What you may touch"
IDENTITIES_HEADING = "## Identities"

ACTION = "anthropics/claude-code-action"
ITEM_4 = "4. A criterion only the CEO's own press can satisfy"
ITEM_5 = "5. A row you cannot observe as worded"

CEO_ROW = "needs the CEO's press:"
OPERATOR_ROW = "waiting for the operator's press:"
#: The operator's row as the documents quote it, in full.
OPERATOR_GRAMMAR = "Not observed. waiting for the operator's press: <the press>"

SANDBOX = "the sandbox project"
STANDING = "standing permission of 2026-10-07"
#: Where a press only a person can make goes, in each document (DRE-9734):
#: the standard's rule for a card for a person.
RULE = "rule for a card for a person"
BUSINESS = "a business decision of his"

#: The criterion prefix the prompt card, the reach card and the plan critic read.
SANDBOX_OPENER = "Sandbox press:"
#: The standard's list line; the bullets under it are the one list.
LIST_LINE = "The sandbox presses, the one list (DRE-7772):"
#: The seven presses the epic asked for, in the epic's order.
ASKED = ("createTask", "snoozeTask", "markTaskDone", "makeTaskCard",
         "answerInitiativeDraftQuestion", "sendProjectAgentMessage",
         "answerDeskPermission")
#: The presses DRE-7776's `sandbox-press dropped:` comment named. On
#: 2026-10-23 it dropped `answerInitiativeDraftQuestion`: the console's owner
#: gate admits only a platform operator it can sign for, so the proof-reader
#: is refused on `agent-bureau-demo` too, and the press is not in agent-bureau's
#: `SANDBOX_PRESS_MUTATIONS`.
DROPPED = ("answerInitiativeDraftQuestion",)
#: The Desk speed script's Stop DRE-8032 admitted to agent-bureau's
#: `SANDBOX_PRESS_MUTATIONS`, right after the two Desk presses, which DRE-9221
#: added to this copy.
DESK_STOPS = ("stopDeskTurn",)
#: The twenty Initiatives presses DRE-8305 added to agent-bureau's
#: `SANDBOX_PRESS_MUTATIONS` on 2026-10-28, in its order, after the six.
ADDED = ("startInitiativeDraft", "saveInitiativeDraft", "discardInitiativeDraft",
         "sendToPlanning", "setCardRepo", "buildCardByHand", "cancelCard", "undoCancel",
         "markCardChecked", "remindCard", "answerCard", "commentOnCard", "writeEpicCards",
         "cancelEpic", "answerPlanner", "addInitiativeContext", "deleteInitiativeContext",
         "addInitiativeFile", "updateInitiativeFile", "deleteInitiativeFile")
#: The eight loop presses DRE-8727 added for the Loops 1 epic (DRE-8698), after
#: the twenty, in agent-bureau's order.
LOOPS = ("recordLoop", "answerLoop", "trackThis", "moveLoop", "snoozeLoop", "nudgeLoop",
         "closeLoop", "markNotALoop")
#: The eight KPI presses DRE-8937 added for the Loops 2 epic (DRE-8699), after
#: the loop eight, in agent-bureau's order.
KPIS = ("reviseKpi", "closeKpi", "retireKpi", "moveKpi", "linkKpiLoop", "unlinkKpiLoop",
        "proposeKpi", "confirmKpi")
#: The three loop presses DRE-9034 added for the Loops 3 epic (DRE-8700), after
#: the KPI eight, in agent-bureau's order.
LOOP_ASKS = ("followUpLoop", "askLoopStatus", "askLoopAgain")
#: The one press DRE-9044 added for the Loops 4 epic (DRE-8701), after the
#: three asks.
THOUGHTS = ("saveThought",)
#: The one press DRE-9077 added for the KPI page epic (DRE-8702), after the
#: saved thought.
KPI_WHYS = ("askKpiWhy",)
#: The one press DRE-10254 added for the Initiatives-by-project epic
#: (DRE-10250), the Initiatives page's Set project, after the ask why.
INITIATIVE_PRODUCTS = ("setInitiativeProduct",)
#: The four task presses DRE-9201 took off the list when the Tasks API retired
#: under Loops (DRE-8704), the same four agent-bureau took off
#: `SANDBOX_PRESS_MUTATIONS`.
RETIRED = ("createTask", "snoozeTask", "markTaskDone", "makeTaskCard")
PRESSES = (tuple(p for p in ASKED if p not in DROPPED + RETIRED) + DESK_STOPS + ADDED + LOOPS
           + KPIS + LOOP_ASKS + THOUGHTS + KPI_WHYS + INITIATIVE_PRODUCTS)
#: The presses DRE-8305 left off agent-bureau's list: the CEO's own answers.
LEFT_OFF = ("approveInitiativeDraft", "answerInitiativeDraftQuestion",
            "answerInitiativeDraftQuestions", "answerDecision")
#: The plain words of each press, as a document might name one in prose.
PLAIN_WORDS = {
    "createTask": "make a task",
    "snoozeTask": "snooze a task",
    "markTaskDone": "mark a task done",
    "makeTaskCard": "file a task's card",
    "answerInitiativeDraftQuestion": "answer a draft's question",
    "sendProjectAgentMessage": "send a Desk message",
    "answerDeskPermission": "answer a Desk Allow",
    "stopDeskTurn": "stop a Desk turn",
    "startInitiativeDraft": "start an initiative draft",
    "saveInitiativeDraft": "save an initiative draft",
    "discardInitiativeDraft": "discard an initiative draft",
    "sendToPlanning": "send a card to Planning",
    "setCardRepo": "set a card's repo",
    "buildCardByHand": "build a card by hand",
    "cancelCard": "cancel a card",
    "undoCancel": "undo a cancel",
    "markCardChecked": "mark a card checked",
    "remindCard": "send a reminder on a card",
    "answerCard": "answer a card",
    "commentOnCard": "comment on a card",
    "writeEpicCards": "write an epic's cards",
    "cancelEpic": "cancel an epic",
    "answerPlanner": "answer the planner",
    "addInitiativeContext": "add context to an initiative",
    "deleteInitiativeContext": "delete an initiative's context",
    "addInitiativeFile": "add a file to an initiative",
    "updateInitiativeFile": "update an initiative's file",
    "deleteInitiativeFile": "delete an initiative's file",
    "recordLoop": "record a loop",
    "answerLoop": "answer a loop",
    "trackThis": "track an ask as a loop",
    "moveLoop": "move a loop",
    "snoozeLoop": "snooze a loop",
    "nudgeLoop": "nudge a loop",
    "closeLoop": "close a loop",
    "markNotALoop": "mark a loop not a loop",
    "reviseKpi": "revise a KPI",
    "closeKpi": "close a KPI",
    "retireKpi": "retire a KPI",
    "moveKpi": "move a KPI",
    "linkKpiLoop": "link a KPI and a loop",
    "unlinkKpiLoop": "unlink a KPI and a loop",
    "proposeKpi": "propose a KPI",
    "confirmKpi": "confirm a proposed KPI",
    "followUpLoop": "send a follow-up on a loop",
    "askLoopStatus": "ask a loop for a status",
    "askLoopAgain": "ask a gone-quiet loop again",
    "saveThought": "save a thought for later",
    "askKpiWhy": "ask why a KPI moved",
    "setInitiativeProduct": "set an initiative's project",
}

#: The reach declaration's `console-sandbox-press` reading quotes this sentence
#: as its `brief` (DRE-7779), and `proof_reach.py check` holds the brief to it.
#: DRE-9837 rewrote it for a declared sandbox (DRE-9835): which projects are
#: sandboxes is read from their declarations in agent-bureau, never one name.
REACH_SENTENCE = (
    "On a declared sandbox project, and only there, the run presses as the "
    "console proof-reader, through agent-bureau's "
    "`scripts/console_proof_reader.py press --project <slug>`.")
#: What `config/proof-reach.json` says the reading is (DRE-9837).
REACH_WHAT = (
    "a console write made as the console proof-reader through agent-bureau's "
    "`scripts/console_proof_reader.py press`, on a declared sandbox project only")
#: The proof identity's GitHub permissions as `main` held them when DRE-9837
#: rewrote the reading's words: the rewrite gives the proof identity no write.
MAIN_PERMISSIONS = {"contents": "read", "actions": "read", "pull-requests": "read",
                    "metadata": "read"}
MAIN_OPTIONAL_PERMISSIONS = {"variables": "read"}
REACH = ROOT / "config" / "proof-reach.json"
#: The row a press on a project no declaration marks as a sandbox gets, and the
#: row a staged setup that did not stage gets (DRE-9837).
COMMAND_ROW = "Not observed. cause: out-of-reach — <the command's reason>"
FILE_ROW = "Not observed. cause: out-of-reach — <the file's why>"
#: A listed press the live console refuses — a cause row, never a person's
#: wait (DRE-7954): no person presses in the run's place.
REFUSED_ROW = ("Not observed. cause: out-of-reach — the console refused the "
               "proof-reader: <reason>")
#: The row an older card's person's press gets (DRE-7954): the cause word
#: `proof_reach.causes()` declares for an operator step the proof is not
#: blocked by, so the record closes with a fix card (DRE-7952).
UNBLOCKED = "Not observed. cause: operator-step-unblocked —"
#: The phrases no proof-run instruction may say after DRE-7954, matched
#: case-insensitively with backticks removed and whitespace collapsed.
#: `tests/test_no_person_a_proof_waits_on.py` (DRE-7955) greps all three
#: documents for the same list.
NO_PERSON_WAIT = (
    "waiting for the operator's press",
    "accepted by operator decision",
    "put to the operator",
    "held for the operator",
    "the operator writes the decision",
    "for the operator's decision",
    "holds the card for the operator",
    "the operator runs a proof",
)
#: A shadow run's sandbox row, word for word as the prompt card says it.
SHADOW_ROW = ("Not observed. cause: out-of-reach — a shadow run makes no "
              "sandbox press")
FIXTURE = "SANDBOX FIXTURE (proof DRE-<n>)"

#: The phrases of item 4 that tests in other files pin (DRE-6842, edit 4).
ITEM_4_PINNED = (
    ITEM_4,
    "Not observed. needs the CEO's press: <the press>",
    "/tmp/agent-escalation.txt",
    "Never ask twice",
)

# A sandbox press that is not on the list — a model setting — so under
# DRE-7778 it is still the operator's row, exactly as DRE-6638 was.
SANDBOX_PRESS = "set the sandbox project's Builders to Sonnet 5.5"
OPERATOR_CELL = f"Not observed. waiting for the operator's press: {SANDBOX_PRESS}"
DATED_CELL = "Not observed. waiting for the weekly report of 2026-10-18"


def _flat(text: str) -> str:
    """Whitespace collapsed — the documents hard-wrap, and a phrase falling
    across a line break is not a document that stopped saying it."""
    return " ".join(text.split())


def _section(path: Path, heading: str) -> str:
    """From the line opening `heading` to the next `## ` heading of `path`."""
    text = path.read_text(encoding="utf-8")
    found = re.search(rf"^{re.escape(heading)}.*?(?=^## )", text, re.S | re.M)
    assert found, f"{path.name} has no `{heading}` section"
    return found.group(0)


def _sentences(text: str) -> list[str]:
    """The flattened text cut at each sentence's end."""
    return re.split(r"(?<=[.:])\s+(?=[A-Z`*(])", _flat(text))


def _says_together(text: str, *needles: str) -> bool:
    """One sentence of `text` carries every needle."""
    return any(all(n in s for n in needles) for s in _sentences(text))


def _prompts() -> list[str]:
    """The prompt of every agent arm, found by the action it uses."""
    doc = yaml.safe_load(PROOF_TASK.read_text(encoding="utf-8"))
    steps = next(iter(doc["jobs"].values()))["steps"]
    return [s["with"]["prompt"] for s in steps
            if str(s.get("uses") or "").split("@")[0] == ACTION]


def _item_4() -> str:
    prompt = _prompts()[0]
    start = prompt.find(ITEM_4)
    end = prompt.find(ITEM_5)
    assert 0 <= start < end, "proof-task.yml's prompt has no item 4 before item 5"
    return prompt[start:end]


def _list_bullets(text: str) -> list[str] | None:
    """The lines under the list line, to the first blank line, or None."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == LIST_LINE:
            out = []
            for after in lines[i + 1:]:
                if not after.strip():
                    break
                out.append(after)
            return out
    return None


def _operator_rows(text: str) -> list[str]:
    """Each operator's row a document writes: the quoted span that carries
    `waiting for the operator's press:`, or, where the row is not quoted (a
    code line, or prose), the words after it to the clause's end."""
    flat = _flat(text)
    quoted = re.compile(r"`[^`]*`")
    rows = [q for q in quoted.findall(flat) if OPERATOR_ROW in q]
    bare = quoted.sub("``", flat)
    rows += re.findall(re.escape(OPERATOR_ROW) + r"[^.,;`]*", bare)
    return rows


#: Each document, by the name a failure gives it, and the passage the rule lives in.
PASSAGES = {
    "briefs/planner.md": lambda: _section(PLANNER, PROOF_CARD_HEADING),
    "briefs/proof.md": lambda: "\n".join(
        _section(PROOF, h) for h in (TOUCH_HEADING, IDENTITIES_HEADING, PRESS_HEADING)),
    "standards/card-quality.md": lambda: _section(STANDARD, PROOF_CARD_HEADING),
}
BRIEFS = ("briefs/planner.md", "briefs/proof.md")


def _plain(text: str) -> str:
    """Lowercased, backticks removed, whitespace collapsed — how the phrase
    list is matched (DRE-7954)."""
    return _flat(text.replace("`", "")).lower()


def _blocks(text: str) -> list[str]:
    """The text cut before each `## ` heading and each paragraph that opens
    with a bold lead (`**…**`) — a block is one rule and its code lines."""
    return re.split(r"(?m)^(?=## |\*\*)", text)


class EveryDocumentSaysWhosePressTest(unittest.TestCase):
    def test_a_press_on_the_list_is_the_runs_opening_sandbox_press(self):
        for name, passage in PASSAGES.items():
            text = _flat(passage())
            with self.subTest(name):
                self.assertIn(f"`{SANDBOX_OPENER}`", text,
                              f"{name} no longer writes a listed press as `{SANDBOX_OPENER}`")
                self.assertIn("console proof-reader", text,
                              f"{name} no longer says the run presses as the console proof-reader")
                self.assertIn("declared sandbox", text,
                              f"{name} does not say the press is made on a declared sandbox "
                              "(DRE-9835)")

    def test_no_document_gives_a_listed_press_as_the_operators_row(self):
        for name, passage in PASSAGES.items():
            rows = _operator_rows(passage())
            with self.subTest(name):
                for row in rows:
                    for op in PRESSES:
                        self.assertNotIn(op, row,
                                         f"{name} gives `{op}`, a press on the list, "
                                         f"as the operator's row: {row!r}")
                        self.assertNotIn(PLAIN_WORDS[op], row,
                                         f"{name} gives {PLAIN_WORDS[op]!r}, a press on "
                                         f"the list, as the operator's row: {row!r}")
                    self.assertNotIn("DRE-7711", row,
                                     f"{name} gives DRE-7711's press, on the list, as "
                                     f"the operator's row: {row!r}")

    def test_a_sandbox_press_not_on_the_list_is_no_card_at_all(self):
        """The rule for a card for a person has no line for an unlisted
        sandbox press, so it names that press a destination of its own: no
        card, and the PROOF blocked by the two cards that list it."""
        for name, passage in PASSAGES.items():
            with self.subTest(name):
                self.assertTrue(_says_together(passage(), "not on the list", RULE,
                                               "no card is filed for"),
                                f"{name} does not say a sandbox press not on the list "
                                "is no card, since the rule for a card for a person "
                                "has no line for it")
                self.assertIn("DRE-6638", _flat(passage()),
                              f"{name} no longer names DRE-6638, the press not on the list")

    def test_a_press_outside_the_sandbox_goes_where_the_rule_sends_it_never_the_operators_row(self):
        for name, passage in PASSAGES.items():
            text = _flat(passage())
            with self.subTest(name):
                self.assertTrue(_says_together(passage(), "outside the sandbox", RULE),
                                f"{name} does not say a press outside the sandbox goes "
                                "where the rule for a card for a person sends it")
                self.assertIn(STANDING, text, f"{name} no longer names the {STANDING}")
                self.assertNotIn(OPERATOR_ROW, text, f"{name} still quotes `{OPERATOR_ROW}`")

    def test_the_ceos_row_is_for_a_business_decision_only(self):
        for name, passage in PASSAGES.items():
            text = _flat(passage())
            with self.subTest(name):
                self.assertIn(CEO_ROW, text, f"{name} no longer quotes `{CEO_ROW}`")
                self.assertIn(BUSINESS, text,
                              f"{name} no longer says the CEO's press is a {BUSINESS}")

    def test_no_document_teaches_the_operators_row(self):
        """DRE-7954 and DRE-7955: no document a proof is written from quotes
        the operator's row, inline or as an indented code line."""
        for name, passage in PASSAGES.items():
            with self.subTest(name):
                self.assertNotIn(OPERATOR_GRAMMAR, _flat(passage()),
                                 f"{name} still quotes the operator's row `{OPERATOR_GRAMMAR}`")

    def test_the_passages_are_american_english(self):
        for name, passage in PASSAGES.items():
            words = set(re.findall(r"[a-z]+", passage().lower()))
            with self.subTest(name):
                self.assertFalse(words & set(BRITISH),
                                 f"{name}: British spellings {sorted(words & set(BRITISH))}")


class TheStandardStatesItOnceTest(unittest.TestCase):
    NAME = "standards/card-quality.md"

    def setUp(self):
        self.raw = _section(STANDARD, PROOF_CARD_HEADING)
        self.text = _flat(self.raw)

    def test_the_ceos_decision_and_the_command(self):
        for needle in ("2026-10-22", "DRE-7772", "Demo tenant",
                       "`scripts/console_proof_reader.py press`",
                       "**sandbox press**", "`repo:agent-bureau`"):
            self.assertIn(needle, self.text, f"{self.NAME} no longer says {needle!r}")
        self.assertTrue(_says_together(self.raw, "lists the ids", "record"),
                        f"{self.NAME} no longer says the run lists the ids it made in the record")

    def test_the_list_line_carries_the_presses_in_order(self):
        bullets = _list_bullets(self.raw)
        self.assertIsNotNone(bullets, f"{self.NAME} has no line `{LIST_LINE}`")
        ops = []
        for line in bullets:
            found = re.match(r"- `([A-Za-z]+)` — \S", line)
            self.assertTrue(found, f"{self.NAME}: a list bullet is not "
                                   f"'- `<operation>` — <press>': {line!r}")
            ops.append(found.group(1))
        self.assertEqual(list(PRESSES), ops,
                         f"{self.NAME}: the list is not the presses DRE-7776, DRE-8032, "
                         "DRE-8305, DRE-8727, DRE-8937, DRE-9034, DRE-9044, DRE-9077 "
                         "and DRE-10254 shipped, in order")
        self.assertEqual("- `setInitiativeProduct` — set an initiative's project", bullets[-1],
                         f"{self.NAME}: the last bullet is not DRE-10254's Set project")
        self.assertTrue(bullets[-2].startswith("- `askKpiWhy` — "),
                        f"{self.NAME}: `setInitiativeProduct` does not follow `askKpiWhy`")
        for op in DROPPED:
            self.assertNotIn(f"`{op}`", "\n".join(bullets),
                             f"{self.NAME} lists `{op}`, which DRE-7776 dropped")
        for op in RETIRED:
            self.assertNotIn(f"`{op}`", "\n".join(bullets),
                             f"{self.NAME} lists `{op}`, which DRE-9201 took off")
            self.assertNotIn(op, [o for o, _ in plan_proof_reach.SANDBOX_PRESSES],
                             f"`SANDBOX_PRESSES` carries `{op}`, which DRE-9201 took off")

    def test_the_history_says_the_task_presses_left(self):
        self.assertTrue(_says_together(self.raw, "DRE-8704", "Tasks", "Loops"),
                        f"{self.NAME} does not say DRE-8704 took the task presses off "
                        "when Tasks retired under Loops")

    def test_the_presses_left_off_stay_off(self):
        bullets = "\n".join(_list_bullets(self.raw) or [])
        for op in LEFT_OFF:
            self.assertNotIn(f"`{op}`", bullets, f"{self.NAME} lists `{op}`, which stays off")
            self.assertNotIn(op, [o for o, _ in plan_proof_reach.SANDBOX_PRESSES],
                             f"`SANDBOX_PRESSES` carries `{op}`, which stays off")
        self.assertIn("DRE-7776", self.text,
                      f"{self.NAME} no longer says DRE-7776 dropped a press")
        self.assertTrue(_says_together(self.raw, "DRE-8305", "2026-10-28", "twenty",
                                       "`approveInitiativeDraft`", "`answerDecision`"),
                        f"{self.NAME} does not say DRE-8305 added the twenty presses "
                        "and left the CEO's answers off")
        self.assertTrue(_says_together(self.raw, "DRE-8727", "eight", "loop presses",
                                       "DRE-8698"),
                        f"{self.NAME} does not say DRE-8727 added the eight loop presses "
                        "for the Loops 1 epic, DRE-8698")
        self.assertTrue(_says_together(self.raw, "DRE-8937", "eight", "KPI presses",
                                       "DRE-8699", "CEO's own answers"),
                        f"{self.NAME} does not say DRE-8937 added the eight KPI presses "
                        "for the Loops 2 epic, DRE-8699, and left the CEO's answers off")
        self.assertTrue(_says_together(self.raw, "DRE-9034", "three", "loop presses",
                                       "DRE-8700", "CEO's own answers"),
                        f"{self.NAME} does not say DRE-9034 added the three loop presses "
                        "for the Loops 3 epic, DRE-8700, and left the CEO's answers off")
        self.assertTrue(_says_together(self.raw, "DRE-9044", "`saveThought`",
                                       "DRE-8701", "CEO's own answers"),
                        f"{self.NAME} does not say DRE-9044 added `saveThought` "
                        "for the Loops 4 epic, DRE-8701, and left the CEO's answers off")
        self.assertTrue(_says_together(self.raw, "DRE-9077", "`askKpiWhy`",
                                       "DRE-8702", "CEO's own answers"),
                        f"{self.NAME} does not say DRE-9077 added `askKpiWhy` "
                        "for the KPI page epic, DRE-8702, and left the CEO's answers off")
        self.assertTrue(_says_together(self.raw, "DRE-10254", "2026-12-12",
                                       "`setInitiativeProduct`", "Initiatives-by-project",
                                       "DRE-10250"),
                        f"{self.NAME} does not say DRE-10254 (2026-12-12) added "
                        "`setInitiativeProduct` for the Initiatives-by-project epic, DRE-10250")
        self.assertTrue(_says_together(self.raw, "DRE-8032", "`stopDeskTurn`",
                                       "DRE-9221", "`answerDeskPermission`"),
                        f"{self.NAME} does not say DRE-8032 admitted `stopDeskTurn` "
                        "and DRE-9221 put it after `answerDeskPermission`")

    def test_the_list_is_the_copy_of_agent_bureaus(self):
        for needle in ("`SANDBOX_PRESS_MUTATIONS`", "`console/backend/proof_reader_presses.py`"):
            self.assertIn(needle, self.text, f"{self.NAME} no longer names {needle}")

    def test_a_press_not_on_the_list_is_two_cards_the_proof_is_blocked_by(self):
        for needle in ("`scripts/plan_proof_reach.py`", "`SANDBOX_PRESSES`"):
            self.assertIn(needle, self.text, f"{self.NAME} no longer names {needle}")
        self.assertTrue(_says_together(self.raw, "blocked by both"),
                        f"{self.NAME} no longer says the PROOF is blocked by both cards")

    def test_it_adds_no_numbered_line(self):
        numbered = re.findall(r"^\d+\. ", self.raw, re.M)
        self.assertEqual(5, len(numbered), f"{self.NAME}: the five conditions are five lines")


class TheBriefsPointToTheListTest(unittest.TestCase):
    def test_both_briefs_point_to_the_list_line(self):
        for name in BRIEFS:
            with self.subTest(name):
                self.assertIn(LIST_LINE, _flat(PASSAGES[name]()),
                              f"{name} does not point to the standard's list line")
                self.assertIn("standards/card-quality.md", _flat(PASSAGES[name]()),
                              f"{name} does not name the standard the list lives in")

    def test_neither_brief_restates_the_list(self):
        for name in BRIEFS:
            raw = PASSAGES[name]()
            with self.subTest(name):
                for op in ASKED:
                    self.assertNotRegex(raw, rf"(?m)^\s*- `{op}` —",
                                        f"{name} restates the list's `{op}` bullet")
                self.assertIsNone(_list_bullets(raw) or None,
                                  f"{name} restates the list under its line")

    def test_no_document_offers_a_task_press(self):
        """DRE-9201: no brief or standard offers a retired task press as a
        live example. `createTask` is named only in DRE-7711's history, beside
        DRE-8704, which retired it."""
        for name, passage in PASSAGES.items():
            raw = passage()
            with self.subTest(name):
                for op in RETIRED:
                    for sentence in _sentences(raw):
                        if f"`{op}`" in sentence and "DRE-8704" not in sentence:
                            self.fail(f"{name} offers `{op}`, a retired task press: "
                                      f"{_flat(sentence)!r}")


class TheProofBriefTest(unittest.TestCase):
    NAME = "briefs/proof.md"

    def test_the_read_only_sentence_names_the_exception(self):
        touch = _section(PROOF, TOUCH_HEADING)
        opening = _flat(touch.split("\n\n", 1)[0])
        self.assertIn("sandbox presses", opening,
                      f"{self.NAME}'s read-only sentence does not name the sandbox presses")
        self.assertIn("one live write a proof run may make outside the sandbox presses",
                      _flat(touch), f"{self.NAME}'s ration counter is no longer the one "
                                    "live write outside the sandbox presses")

    def test_the_third_exception(self):
        touch = _flat(_section(PROOF, TOUCH_HEADING))
        for needle in ("**sandbox presses**", "`closeLoop`", FIXTURE,
                       "left on the sandbox", SHADOW_ROW, "DRE-7776", "DRE-7783",
                       "`repo:agent-bureau-demo`"):
            self.assertIn(needle, touch, f"{self.NAME}'s third exception lost {needle!r}")

    def test_the_reach_sentence_is_verbatim(self):
        self.assertIn(_flat(REACH_SENTENCE), _flat(PROOF.read_text(encoding="utf-8")),
                      f"{self.NAME} does not carry the reach sentence verbatim")

    def test_the_console_proof_reader_bullet(self):
        ids = _flat(_section(PROOF, IDENTITIES_HEADING))
        for needle in (_flat(REACH_SENTENCE), "`scripts/console_proof_reader.py refusal-probe`",
                       "`outcome`", "`ids`", "`leak`", "`refused`", "`failed`", "`FORBIDDEN`",
                       "Not observed. cause: out-of-reach — <the command's reason>"):
            self.assertIn(needle, ids, f"{self.NAME}'s console proof-reader bullet lost {needle!r}")

    def test_the_operators_press_rewritten(self):
        press = _section(PROOF, PRESS_HEADING)
        self.assertTrue(_says_together(press, f"`{SANDBOX_OPENER}`", "`Met.`"),
                        f"{self.NAME} no longer says a `{SANDBOX_OPENER}` row reads `Met.`")
        self.assertTrue(_says_together(press, "DRE-6638", "not on the list"),
                        f"{self.NAME} no longer gives DRE-6638's reason: not on the list")
        self.assertTrue(_says_together(press, "DRE-7711", "`createTask`"),
                        f"{self.NAME} no longer names DRE-7711's `createTask` as the run's")
        self.assertIn("DRE-6663", _flat(press), f"{self.NAME} no longer names DRE-6663")

    def test_when_the_console_is_not_ready(self):
        press = _section(PROOF, PRESS_HEADING)
        self.assertIn("**When the console is not ready.**", press,
                      f"{self.NAME} has no 'When the console is not ready' paragraph")
        quoted = (f"`{REFUSED_ROW}`" in _flat(press) or f"\n    {REFUSED_ROW}\n" in press)
        self.assertTrue(quoted, f"{self.NAME} does not quote the console-refused row "
                                f"`{REFUSED_ROW}`")
        self.assertTrue(_says_together(press, "criterion written wrong"),
                        f"{self.NAME} no longer says a press the command refuses is a "
                        "criterion written wrong")


class ThePlannerBriefTest(unittest.TestCase):
    NAME = "briefs/planner.md"

    def setUp(self):
        self.raw = _section(PLANNER, PROOF_CARD_HEADING)
        self.text = _flat(self.raw)

    def test_one_example_criterion_in_the_block_style(self):
        examples = re.findall(
            rf"(?m)^    - \[ \] {re.escape(SANDBOX_OPENER)}.*\n(?:      .*\n)*", self.raw)
        self.assertEqual(1, len(examples),
                         f"{self.NAME} has no one `- [ ] {SANDBOX_OPENER}` example criterion")
        example = _flat(examples[0])
        for needle in ("JSON object", "`outcome`", "`ids`", "`recordLoop`", "`closeLoop`"):
            self.assertIn(needle, example,
                          f"{self.NAME}'s `{SANDBOX_OPENER}` example does not quote {needle}")

    def test_the_record_quotes_the_json_object_never_a_tagged_line(self):
        self.assertTrue(_says_together(self.raw, "JSON object", "never a tagged line"),
                        f"{self.NAME} no longer says the record quotes the command's JSON object")
        self.assertIn("`config/proof-reach.json`", self.text,
                      f"{self.NAME} no longer says why: the reach file keeps this repo's lines")

    def test_dre_7711_is_a_press_the_run_now_makes(self):
        self.assertIn("DRE-7711", self.text, f"{self.NAME} no longer names DRE-7711")

    def test_the_operators_row_paragraph_is_gone(self):
        """DRE-7955: the DRE-6638/DRE-6663 paragraph that taught the
        operator's row is gone, and DRE-6638's press goes where the rule for a
        card for a person sends it (DRE-9734)."""
        self.assertNotIn("DRE-6663", self.text,
                         f"{self.NAME} still carries the DRE-6638/DRE-6663 paragraph")
        self.assertTrue(_says_together(self.raw, "DRE-6638", RULE),
                        f"{self.NAME} does not send DRE-6638's press where the rule for a "
                        "card for a person sends it")

    def test_a_press_not_on_the_list_adds_two_cards(self):
        self.assertTrue(_says_together(self.raw, "two cards"),
                        f"{self.NAME} no longer says a plan adds the standard's two cards")

    def test_the_plan_critic_refuses_a_listed_press_on_another_row(self):
        self.assertTrue(_says_together(self.raw, "plan critic refuses", f"`{SANDBOX_OPENER}`")
                        or _says_together(self.raw, "plan critic refuses", "`repo:agent-bureau`"),
                        f"{self.NAME} no longer says the plan critic refuses a listed press "
                        "written on another row")


class TheGrammarIsTheOneTheDispatcherReadsTest(unittest.TestCase):
    def test_the_operators_row_opens_with_the_waiting_opening(self):
        self.assertTrue(OPERATOR_GRAMMAR.startswith(proof_record.WAITING_OPENING))
        self.assertTrue(OPERATOR_GRAMMAR.startswith(f"Not observed. {OPERATOR_ROW}"))

    def test_a_row_in_the_operator_grammar_is_a_waiting_row_naming_the_press(self):
        self.assertEqual(f"the operator's press: {SANDBOX_PRESS}",
                         proof_record.row_waiting(OPERATOR_CELL))

    def test_the_event_is_the_one_the_dispatcher_writes_the_operators_hold_for(self):
        event = proof_record.row_waiting(
            OPERATOR_GRAMMAR.replace("<the press>", SANDBOX_PRESS))
        self.assertTrue(event.startswith(proof_dispatch.OPERATOR_PRESS), event)

    def test_the_console_refused_row_is_a_cause_row_never_a_wait(self):
        """A listed press the live console refuses waits on nobody (DRE-7954):
        it is an `out-of-reach` cause row, a gap its record closes with."""
        cell = REFUSED_ROW.replace("<reason>", "FORBIDDEN")
        self.assertIsNone(proof_record.row_waiting(cell), cell)
        self.assertEqual("out-of-reach", proof_record.row_cause(cell), cell)

    def test_an_older_cards_persons_press_is_a_cause_row(self):
        cell = f"{UNBLOCKED} no OPERATOR card blocks the proof, and the press was not made"
        self.assertIsNone(proof_record.row_waiting(cell), cell)
        self.assertEqual("operator-step-unblocked", proof_record.row_cause(cell), cell)

    def test_a_met_sandbox_row_and_the_shadow_row_get_no_hold(self):
        self.assertIsNone(proof_record.row_waiting("Met. made task t-1, marked done"))
        self.assertIsNone(proof_record.row_waiting(SHADOW_ROW))

    def test_the_holds_needs_half_opens_with_the_operators_press(self):
        criterion = f"{SANDBOX_PRESS} — {CEO_ROW} {SANDBOX_PRESS}"
        hold = linear_ops.proof_waiting_line(criterion, proof_record.row_waiting(OPERATOR_CELL))
        needs = hold.rsplit(" — needs ", 1)[1]
        self.assertTrue(needs.startswith("the operator's press:"), hold)

    def test_a_dated_events_needs_half_does_not(self):
        hold = linear_ops.proof_waiting_line("The weekly report names v3",
                                             proof_record.row_waiting(DATED_CELL))
        needs = hold.rsplit(" — needs ", 1)[1]
        self.assertEqual("the weekly report of 2026-10-18", needs)
        self.assertFalse(needs.startswith("the operator's press:"), hold)


class TheWorkflowPromptTest(unittest.TestCase):
    """Only what holds before and after the sibling card that rewrites the
    proof run's own prompt."""

    NAME = ".github/workflows/proof-task.yml"

    def test_the_three_arms_carry_one_prompt(self):
        prompts = _prompts()
        self.assertEqual(3, len(prompts), "an attempt and two rate-limit retries")
        self.assertEqual(1, len(set(prompts)), f"{self.NAME}: the arms' prompts differ")

    def test_item_4_still_carries_the_phrases_other_tests_pin(self):
        text = _flat(_item_4())
        for phrase in ITEM_4_PINNED:
            self.assertIn(phrase, text, f"{self.NAME}: item 4 lost {phrase!r}")

    def test_item_4_says_whose_press_it_is(self):
        text = _flat(_item_4())
        for phrase in (SANDBOX, CEO_ROW, BUSINESS, UNBLOCKED, "briefs/proof.md"):
            self.assertIn(phrase, text, f"{self.NAME}: item 4 no longer says {phrase!r}")

    def test_no_arm_waits_on_the_operators_press(self):
        """DRE-7954: every arm's prompt — the three copies of the press
        passage — gives no press to the operator to wait on."""
        for i, prompt in enumerate(_prompts()):
            with self.subTest(arm=i):
                self.assertFalse("waiting for the operator's press" in _plain(prompt),
                                 f"{self.NAME}: arm {i} still words a press as the operator's wait")

    def test_item_4_reads_an_operator_card_the_proof_is_blocked_by(self):
        text = _flat(_item_4())
        self.assertTrue(_says_together(_item_4(), "outside the sandbox", "OPERATOR card",
                                       "blocked by"),
                        f"{self.NAME}: item 4 does not say a press outside the sandbox is an "
                        "OPERATOR card the proof is blocked by")
        self.assertIn(REFUSED_ROW.split(" — the console")[0], text,
                      f"{self.NAME}: item 4 does not write a refused press as a cause row")


class WhatHasNotLandedIsSaidToBePendingTest(unittest.TestCase):
    """Two sibling cards finish this rule after it merges: DRE-7781 rewrites
    the proof run's own prompt, and DRE-7779 adds the plan critic's check and
    `scripts/plan_proof_reach.py`'s `SANDBOX_PRESSES`. Until each lands, the
    documents name it as pending, never as present."""

    PROMPT_CARD = "DRE-7781"
    REACH_CARD = "DRE-7779"

    def test_the_prompt_no_longer_lags_the_brief(self):
        """DRE-7781 rewrote the prompt, so the brief no longer says the prompt
        wins until it does (DRE-7954)."""
        press = _section(PROOF, PRESS_HEADING)
        self.assertFalse(_says_together(press, self.PROMPT_CARD, "prompt wins"),
                         "briefs/proof.md still says the prompt wins until "
                         f"{self.PROMPT_CARD} rewrites it")
        self.assertNotIn("reached every proof run", _flat(press),
                         "briefs/proof.md still says the rule reached every proof run "
                         "at the merge")

    def test_the_standard_names_the_card_that_adds_the_constant(self):
        reach = (ROOT / "scripts" / "plan_proof_reach.py").read_text(encoding="utf-8")
        if "SANDBOX_PRESSES" in reach:
            self.skipTest(f"{self.REACH_CARD} has landed the constant")
        self.assertTrue(_says_together(_section(STANDARD, PROOF_CARD_HEADING),
                                       "`scripts/plan_proof_reach.py`", self.REACH_CARD),
                        "standards/card-quality.md names `scripts/plan_proof_reach.py`'s "
                        f"`SANDBOX_PRESSES` without the card that adds it, {self.REACH_CARD}")

    def test_the_planner_names_the_card_that_adds_the_check(self):
        self.assertTrue(_says_together(_section(PLANNER, PROOF_CARD_HEADING),
                                       "plan critic refuses", self.REACH_CARD),
                        "briefs/planner.md says the plan critic refuses a listed press "
                        f"without the card that adds the check, {self.REACH_CARD}")


class TheProofBriefNamesNoPersonARowWaitsOnTest(unittest.TestCase):
    """DRE-7954: the proof run's brief names no person a row, a hold or a
    card waits on, but the CEO for a business decision of his."""

    NAME = "briefs/proof.md"

    def setUp(self):
        self.raw = PROOF.read_text(encoding="utf-8")
        self.press = _section(PROOF, PRESS_HEADING)

    def test_none_of_the_phrases_appears(self):
        text = _plain(self.raw)
        for phrase in NO_PERSON_WAIT:
            with self.subTest(phrase):
                self.assertFalse(phrase.lower() in text, f"{self.NAME} still says {phrase!r}")

    def test_the_ceos_press_is_named_only_for_his_business_decisions(self):
        ceo = plan_proof_reach.PERSON_ROWS[1]
        self.assertIn(ceo, _flat(self.press), f"{self.NAME} no longer quotes `{ceo}`")
        blocks = [b for b in _blocks(self.raw) if ceo in _flat(b)]
        self.assertTrue(blocks)
        for block in blocks:
            with self.subTest(block[:60]):
                self.assertIn(block, self.press,
                              f"{self.NAME} quotes `{ceo}` outside the CEO's press section")
                self.assertTrue(BUSINESS in _flat(block)
                                or block.startswith("**When you are dispatched again"),
                                f"{self.NAME} quotes `{ceo}` in a block that is not about "
                                f"{BUSINESS}: {_flat(block)[:120]!r}")
        self.assertTrue(_says_together(self.press, BUSINESS, "Green Light"),
                        f"{self.NAME} no longer says the CEO's business decision goes to "
                        "him in Green Light")

    def test_a_press_outside_the_sandbox_goes_where_the_rule_sends_it(self):
        self.assertTrue(_says_together(self.press, "outside the sandbox", RULE),
                        f"{self.NAME} does not say a press outside the sandbox goes where "
                        "the rule for a card for a person sends it")
        self.assertTrue(_says_together(self.press, "never a row"),
                        f"{self.NAME} does not say such a press is never a row in the record")
        self.assertTrue(_says_together(self.press, "reads", "result"),
                        f"{self.NAME} does not say the run reads the step's result")

    def test_an_older_cards_persons_press_closes_with_a_fix_card(self):
        press = _flat(self.press)
        self.assertIn(UNBLOCKED, press,
                      f"{self.NAME} does not record an older card's person's press "
                      f"as `{UNBLOCKED} …`")
        self.assertIn("DRE-7944", press, f"{self.NAME} no longer names DRE-7944")
        self.assertTrue(_says_together(self.press, "fix card"),
                        f"{self.NAME} does not say that row closes with a fix card")
        self.assertIn(STANDING, press, f"{self.NAME} no longer names the {STANDING}")
        self.assertTrue(_says_together(self.press, "DRE-6638", "not on the list"),
                        f"{self.NAME} no longer gives DRE-6638's reason: not on the list")

    def test_the_holds_are_the_pipelines_own(self):
        flat = _flat(self.raw)
        self.assertTrue(_says_together(self.raw, "`🔬 proof-waiting`", "the pipeline lifts"),
                        f"{self.NAME} does not say the pipeline lifts its own waiting hold")
        self.assertTrue(_says_together(self.raw, "time", "never a person"),
                        f"{self.NAME} does not say a hold waits for a time, never a person")
        self.assertNotIn("once the operator records", flat,
                         f"{self.NAME} still re-runs a waiting row once the operator records it")
        self.assertNotIn("held for an operator", flat,
                         f"{self.NAME} still holds a card for an operator")


class TheIdentitiesBulletKeepsItsParagraphsTest(unittest.TestCase):
    def test_the_sign_in_paragraph_is_its_own_paragraph(self):
        ids = _section(PROOF, IDENTITIES_HEADING)
        self.assertTrue("with that reason.\n\n  Every sign-in you hold was made" in ids,
                        "briefs/proof.md joined the sign-in paragraph to the one above it")


def _kept(text: str) -> str:
    """Backticks kept, any letter case, whitespace collapsed — how the
    one-sandbox phrases are read (DRE-9835, DRE-9837)."""
    return " ".join(text.split()).casefold()


def _bullet(opening: str) -> str:
    """The Identities bullet of `briefs/proof.md` that opens with `opening`,
    to the next bullet."""
    ids = _section(PROOF, IDENTITIES_HEADING)
    start = ids.find(f"- {opening}")
    assert start >= 0, f"briefs/proof.md has no Identities bullet opening {opening!r}"
    end = ids.find("\n- **", start + 1)
    return ids[start:end if end > 0 else len(ids)]


def _paragraph(opening: str) -> str:
    """The paragraph of `briefs/proof.md` that opens with `opening`."""
    found = [p for p in PROOF.read_text(encoding="utf-8").split("\n\n")
             if p.startswith(opening)]
    assert len(found) == 1, f"briefs/proof.md: {len(found)} paragraphs open {opening!r}"
    return found[0]


STAGING_BULLET = "**The staging identity: not yours.**"
READER_BULLET = "**The console proof-reader: the sandbox presses.**"
THIRD_EXCEPTION = "The third exception is **sandbox presses**"
OVERDUE = "**A run dispatched with a reason opening `sandbox press:`**"


class TheProofRunNamesADeclaredSandboxTest(unittest.TestCase):
    """DRE-9837: the proof brief, its prompt and the reach declaration say a
    declared sandbox, read from its declaration in agent-bureau (DRE-9835),
    and never `agent-bureau-demo` as the only one."""

    def test_neither_the_brief_nor_the_prompt_names_one_sandbox(self):
        texts = {"briefs/proof.md": PROOF.read_text(encoding="utf-8")}
        for i, prompt in enumerate(_prompts()):
            texts[f".github/workflows/proof-task.yml arm {i}"] = prompt
        for name, text in texts.items():
            for phrase in ONE_SANDBOX:
                with self.subTest(name=name, phrase=phrase):
                    self.assertNotIn(_kept(phrase), _kept(text),
                                     f"{name} still says {phrase!r} — the sandbox is a "
                                     "declared sandbox, read from its declaration (DRE-9835)")

    def test_the_reading_catches_a_phrase_split_across_lines_in_any_case(self):
        self.assertIn(_kept(ONE_SANDBOX[1]),
                      _kept("on the sandbox project `Agent-Bureau-Demo`,\n  and only There"))
        self.assertEqual(5, len(ONE_SANDBOX))

    def test_the_staging_bullet_reads_the_sandbox_from_its_declaration(self):
        bullet = _flat(_bullet(STAGING_BULLET))
        for needle in ("declared sandbox", "declaration", "`proof_stage.py sandbox`",
                       "before anything was minted", "DRE-9835", "DRE-9836",
                       "`repo`", "`of`", FILE_ROW):
            self.assertIn(needle, bullet,
                          f"briefs/proof.md's staging-identity bullet lost {needle!r}")
        self.assertTrue(_says_together(_bullet(STAGING_BULLET), "`proof-stage.json`",
                                       "the sandbox it read (`repo`)",
                                       "the project that sandbox is the sandbox of (`of`)",
                                       "never the slug you name to a press",
                                       "both empty when no sandbox was read"),
                        "briefs/proof.md does not say `proof-stage.json` names the sandbox "
                        "it read (`repo`) and the project it is the sandbox of (`of`), never "
                        "the slug a press names, both empty when no sandbox was read")
        self.assertNotIn("its project (`of`)", bullet,
                         "briefs/proof.md still calls `of` the sandbox's own project — it is "
                         "the project the sandbox stands in for (`proof_stage.py` `declared()`)")
        self.assertTrue(_says_together(_bullet(STAGING_BULLET), "not a declared sandbox",
                                       FILE_ROW),
                        "briefs/proof.md does not give a repository that is not a declared "
                        f"sandbox the row `{FILE_ROW}`")

    def test_the_press_text_names_the_project_flag_and_the_refused_row(self):
        for opening, text in ((THIRD_EXCEPTION, _paragraph(THIRD_EXCEPTION)),
                              (OVERDUE, _paragraph(OVERDUE)),
                              (READER_BULLET, _bullet(READER_BULLET))):
            with self.subTest(opening):
                self.assertIn("declared sandbox", _flat(text),
                              f"briefs/proof.md's {opening!r} does not say a declared sandbox")
                self.assertIn("--project <slug>", _flat(text),
                              f"briefs/proof.md's {opening!r} does not name `--project <slug>`")
        bullet = _bullet(READER_BULLET)
        self.assertTrue(_says_together(bullet, "no declaration marks as a sandbox",
                                       "`refused`"),
                        "briefs/proof.md does not say the command refuses a press on a "
                        "project no declaration marks as a sandbox")
        self.assertEqual(1, _flat(bullet).count(COMMAND_ROW),
                         "briefs/proof.md's console proof-reader bullet states the refused "
                         "row more than once — one rule, one sentence")
        self.assertTrue(_flat(bullet).startswith(f"- {READER_BULLET} {_flat(REACH_SENTENCE)}"),
                        "the console proof-reader bullet does not open with the reach "
                        "declaration's `brief`")

    def test_a_card_making_press_is_made_on_agent_bureau_demo_for_the_label(self):
        third = _flat(_paragraph(THIRD_EXCEPTION))
        self.assertTrue(_says_together(_paragraph(THIRD_EXCEPTION), "makes a card",
                                       "`agent-bureau-demo`", "`repo:agent-bureau-demo`"),
                        "briefs/proof.md does not say a press that makes a card is made on "
                        "`agent-bureau-demo` because of the groomer's label")
        self.assertIn("`SANDBOX FIXTURE (proof DRE-`", third)

    def test_only_agent_bureau_holds_the_console_proof_reader(self):
        bullet = _flat(_bullet(READER_BULLET))
        self.assertIn("any repo but agent-bureau today", bullet,
                      "briefs/proof.md no longer says only agent-bureau's run holds the "
                      "console proof-reader")


class TheReachDeclarationSaysADeclaredSandboxTest(unittest.TestCase):
    """DRE-9837: `console-sandbox-press` changes its words only — the proof
    identity gains no write, and the reading stays agent-bureau's."""

    def setUp(self):
        import json
        doc = json.loads(REACH.read_text(encoding="utf-8"))
        self.github = doc["github"]
        self.reading = next(r for r in doc["readings"] if r["id"] == "console-sandbox-press")

    def test_the_permissions_are_mains_and_hold_no_write(self):
        self.assertEqual(MAIN_PERMISSIONS, self.github["permissions"])
        self.assertEqual(MAIN_OPTIONAL_PERMISSIONS, self.github["optional_permissions"])
        for grants in (self.github["permissions"], self.github["optional_permissions"]):
            self.assertNotIn("write", grants.values())

    def test_the_reading_is_still_agent_bureaus(self):
        self.assertEqual(["agent-bureau"], self.reading["held_for"])
        self.assertEqual("optional", self.reading["held"])
        self.assertEqual({"agent-bureau": "scripts/console_proof_reader.py"},
                         self.reading["queries_declared_by"])

    def test_the_words_say_a_declared_sandbox(self):
        self.assertEqual(REACH_WHAT, self.reading["what"])
        self.assertEqual(REACH_SENTENCE, self.reading["brief"])
        for field in ("what", "brief"):
            for phrase in ONE_SANDBOX:
                self.assertNotIn(_kept(phrase), _kept(self.reading[field]), field)

    def test_the_brief_sits_word_for_word_in_the_proof_brief(self):
        self.assertIn(_flat(self.reading["brief"]), _flat(PROOF.read_text(encoding="utf-8")))


class ThePressSectionKeepsTheAnswerTest(unittest.TestCase):
    def test_the_answer_rows_are_unchanged(self):
        text = _section(PROOF, PRESS_HEADING)
        self.assertIn('    Met. by the CEO\'s press, his words at <PT>: "<his words>"\n', text)
        self.assertIn("    Dropped by the CEO at <PT>\n", text)


if __name__ == "__main__":
    unittest.main()
