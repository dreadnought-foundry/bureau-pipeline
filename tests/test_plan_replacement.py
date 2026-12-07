"""A card that removes or switches off a mechanism names what replaces it, and
the first plan critic refuses it unless the replacement is Done or blocks it
(DRE-9725).

DRE-9417 removed the Operator Agent's hourly schedule on 2026-11-30. Its body
said, under "Not in this card", "the machine-steps design that replaces it",
and no card for that design existed until 2026-12-07. In between nothing
worked the Hand-work lane: on 2026-12-07 the fleet read 0 cards building with
38 of 67 Queued cards behind Hand-work steps. DRE-9417 was a one-off and
passed the one-off critic, because nothing asked.

The trigger is the TITLE, never the body: one of `plan_replacement.TRIGGERS`'
whole phrases, read after the `<repo>: ` prefix. A triggered card carries one
`**Replaced by:**` line, outside fenced code, in one of two forms; every card
it names is Done or blocks it.

Run: python3 -m pytest tests/test_plan_replacement.py -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import subprocess  # nosec B404 — runs this repo's own script
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import plan_critic as pc  # noqa: E402
import plan_replacement as pr  # noqa: E402

SCRIPT = SCRIPTS / "plan_replacement.py"
WORKFLOW = ROOT / ".github" / "workflows" / "plan.yml"
FIXTURE = ROOT / "tests" / "fixtures" / "dre-9417-card.json"

CEO = "plan_ceo_steps.py findings"
REPLACEMENT = "plan_replacement.py findings"

CARD = "DRE-9900"
TITLE = "bureau-pipeline: the nightly digest stops running"
NEW = "DRE-9901"
OTHER = "DRE-9902"


def dre_9417() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def body(*lines: str) -> str:
    extra = "\n".join(lines)
    return ("The nightly digest is retired.\n\n## What changes\n\nRemove its "
            f"schedule.\n\n{extra}\n\n## Acceptance criteria\n\n"
            "- [ ] the workflow has no schedule\n")


def board(states=None, blocked_by=()) -> pr.Board:
    return pr.Board(states=dict(states or {}), blocked_by=frozenset(blocked_by))


# --- The phrase list ----------------------------------------------------------

class EveryPhraseNamesItsSourceCard(unittest.TestCase):

    def test_every_phrase_carries_a_card_id(self):
        self.assertTrue(pr.TRIGGERS)
        for phrase, source in pr.TRIGGERS:
            self.assertTrue(phrase.strip(), (phrase, source))
            self.assertRegex(source, r"^DRE-\d+$", phrase)

    def test_the_list_starts_with_dre_9417s_two_phrases(self):
        self.assertIn(("stops running", "DRE-9417"), pr.TRIGGERS)
        self.assertIn(("is removed", "DRE-9417"), pr.TRIGGERS)

    def test_each_phrase_is_in_its_source_cards_title(self):
        """Every source card's title is held as filed, in
        `tests/fixtures/<id>-card.json`, and checked here against the phrase
        it names — a phrase whose source card is not held fails."""
        for phrase, source in pr.TRIGGERS:
            held = ROOT / "tests" / "fixtures" / f"{source.lower()}-card.json"
            self.assertTrue(held.is_file(),
                            f"{phrase!r} names {source}, whose card is not held at {held}")
            title = json.loads(held.read_text(encoding="utf-8"))["title"].lower()
            self.assertIn(phrase, title, source)


# --- The trigger: the title only ------------------------------------------------

class TheTriggerIsTheTitleOnly(unittest.TestCase):

    def test_dre_9417s_title_matches(self):
        self.assertIn(pr.title_phrase(dre_9417()["title"]),
                      {"stops running", "is removed"})

    def test_a_body_saying_is_removed_under_a_plain_title_is_not_read(self):
        text = "The old schedule is removed. It stops running.\n"
        v = pr.check(CARD, "bureau-pipeline: tidy the digest wording", text,
                     board=board())
        self.assertIsNone(v.refusal)
        self.assertIsNone(v.phrase)

    def test_a_proof_title_is_not_read(self):
        self.assertIsNone(pr.title_phrase("PROOF: the digest stops running"))
        v = pr.check(CARD, "PROOF: the digest stops running", body(), board=board())
        self.assertIsNone(v.refusal)

    def test_an_epic_is_not_read(self):
        v = pr.check(CARD, TITLE, body(), epic=True, board=board())
        self.assertIsNone(v.refusal)
        self.assertIsNone(pr.title_phrase("[EPIC] the digest stops running"))

    def test_the_repo_prefix_is_not_read(self):
        """The phrase is read after the `<repo>: ` prefix: a slug is never a
        phrase, and a phrase after the prefix is still found."""
        self.assertEqual("stops running", pr.title_phrase(TITLE))
        self.assertIsNone(pr.title_phrase("bureau-pipeline: render the board"))

    def test_whole_phrases_only(self):
        self.assertIsNone(pr.title_phrase("x: the job never stops runningly"))
        self.assertEqual("is removed", pr.title_phrase("x: the flag Is  Removed"))


# --- The DRE-9417 fixture ------------------------------------------------------

class Dre9417AsFiledIsRefused(unittest.TestCase):

    def test_refused_quoting_a_matched_title_phrase(self):
        card = dre_9417()
        self.assertNotIn(pr.OPENER, card["description"])
        for b in (None, board()):
            v = pr.check(card["identifier"], card["title"], card["description"],
                         board=b)
            self.assertIsNotNone(v.refusal)
            self.assertTrue(v.refusal.startswith(pr.FINDING_PREFIX), v.refusal)
            self.assertTrue("“stops running”" in v.refusal
                            or "“is removed”" in v.refusal, v.refusal)

    def test_the_refusal_quotes_both_forms(self):
        card = dre_9417()
        v = pr.check(card["identifier"], card["title"], card["description"])
        for form in pr.FORMS:
            self.assertIn(form, v.refusal)


# --- Refusals --------------------------------------------------------------------

class Refusals(unittest.TestCase):

    def test_a_named_open_card_that_does_not_block_this_one(self):
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"),
                     board=board({NEW: "In Progress"}))
        self.assertIsNotNone(v.refusal)
        self.assertIn(NEW, v.refusal)
        self.assertIn("blockedBy", v.refusal)
        self.assertIn("wait", v.refusal)

    def test_a_named_canceled_card(self):
        for state in ("Canceled", "Duplicate"):
            v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"),
                         board=board({NEW: state}, blocked_by=[NEW]))
            self.assertIsNotNone(v.refusal, state)
            self.assertIn(NEW, v.refusal)
            self.assertIn(state, v.refusal)

    def test_a_named_card_whose_read_failed(self):
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"),
                     board=board({NEW: None}, blocked_by=[NEW]))
        self.assertIsNotNone(v.refusal)
        self.assertIn(NEW, v.refusal)
        self.assertIn("could not be read", v.refusal)

    def test_a_card_missing_from_the_board_read_is_unread(self):
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"), board=board())
        self.assertIn("could not be read", v.refusal)

    def test_one_bad_card_among_good_ones(self):
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}, {OTHER}"),
                     board=board({NEW: "Done", OTHER: "Todo"}))
        self.assertIn(OTHER, v.refusal)

    def test_a_line_fitting_neither_form(self):
        for text in ("**Replaced by:** the machine-steps design",
                     "**Replaced by:** nothing",
                     "**Replaced by:** nothing — ",
                     "**Replaced by:**"):
            v = pr.check(CARD, TITLE, body(text), board=board())
            self.assertIsNotNone(v.refusal, text)
            for form in pr.FORMS:
                self.assertIn(form, v.refusal)

    def test_two_lines(self):
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}",
                                       "**Replaced by:** nothing — it never wrote"),
                     board=board({NEW: "Done"}))
        self.assertIsNotNone(v.refusal)
        self.assertIn("2", v.refusal)

    def test_a_line_inside_fenced_code_does_not_count(self):
        text = body("```", "**Replaced by:** nothing — an example", "```")
        v = pr.check(CARD, TITLE, text, board=board())
        self.assertIsNotNone(v.refusal)

    def test_a_line_mid_sentence_does_not_count(self):
        text = body("It is not **Replaced by:** nothing — anything.")
        v = pr.check(CARD, TITLE, text, board=board())
        self.assertIsNotNone(v.refusal)

    def test_a_sentence_that_merely_mentions_a_card_does_not_count(self):
        for text in ("The old digest was replaced by: DRE-9716 last year.",
                     "- the schedule, replaced by DRE-9716, is gone"):
            self.assertEqual("missing", pr.declared(body(text)).kind, text)


# --- The line reads the shapes the house grammar reads --------------------------

class TheLineReadsTheHouseShapes(unittest.TestCase):
    """The opener steps over the markup `blocker_prose.BLOCKER_LINE` steps
    over, and the ids are read off `blocker_prose.line_text` — a mention's
    label, never its link target (DRE-2670, DRE-3161)."""

    MENTION = ("[DRE-9716](https://linear.app/dreadnoughtfoundry/issue/DRE-9716/"
               "the-machine-steps-design-that-replaces-dre-9417)")

    SHAPES = {
        "a Linear mention link": f"**Replaced by:** {MENTION}",
        "an id plus a parenthetical": "**Replaced by:** DRE-9716 (the machine-steps design)",
        "a list item": "- **Replaced by:** DRE-9716",
        "a numbered list item": "1. **Replaced by:** DRE-9716",
        "not bold": "Replaced by: DRE-9716",
        "bold, inside a heading": "## **Replaced by:** DRE-9716",
        "a quote": "> **Replaced by:** DRE-9716",
        "a bare issue url": ("**Replaced by:** https://linear.app/dreadnoughtfoundry/"
                             "issue/DRE-9716/the-design-that-replaces-dre-9417"),
        "the plain form": "**Replaced by:** DRE-9716",
    }

    def test_each_shape_names_the_one_card(self):
        for name, line in self.SHAPES.items():
            d = pr.declared(body(line))
            self.assertEqual("cards", d.kind, name)
            self.assertEqual(["DRE-9716"], d.cards, name)

    def test_each_shape_passes_with_its_replacement_done(self):
        for name, line in self.SHAPES.items():
            v = pr.check(CARD, TITLE, body(line), board=board({"DRE-9716": "Done"}))
            self.assertIsNone(v.refusal, name)

    def test_the_house_parser_reads_the_same_ids(self):
        import blocker_prose

        for name, line in self.SHAPES.items():
            self.assertEqual(
                blocker_prose.blocker_ids(line.replace("Replaced by", "Blocked by")),
                pr.declared(body(line)).cards, name)

    def test_a_link_slug_names_no_card(self):
        d = pr.declared(body(f"**Replaced by:** {self.MENTION}, DRE-9718"))
        self.assertEqual(["DRE-9716", "DRE-9718"], d.cards)

    def test_the_nothing_form_under_markup(self):
        reason = "the digest was print-only and nobody reads it"
        for line in (f"- **Replaced by:** nothing — {reason}",
                     f"Replaced by: nothing — {reason}",
                     f"## **Replaced by:** nothing — {reason}"):
            d = pr.declared(body(line))
            self.assertEqual("nothing", d.kind, line)
            self.assertEqual(reason, d.reason, line)

    def test_two_lines_in_different_shapes_are_two(self):
        d = pr.declared(body("- **Replaced by:** DRE-9716", "Replaced by: DRE-9718"))
        self.assertEqual("twice", d.kind)

    def test_the_opener_prefix_is_the_house_grammars(self):
        import blocker_prose

        self.assertTrue(blocker_prose.BLOCKER_LINE.pattern.startswith(pr.LINE_PREFIX),
                        pr.LINE_PREFIX)


# --- Passes -----------------------------------------------------------------------

class Passes(unittest.TestCase):

    def test_every_named_card_done(self):
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}, {OTHER}"),
                     board=board({NEW: "Done", OTHER: "Done"}))
        self.assertIsNone(v.refusal)
        self.assertEqual("stops running", v.phrase)

    def test_a_named_open_card_that_blocks_this_one(self):
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"),
                     board=board({NEW: "Queued"}, blocked_by=[NEW]))
        self.assertIsNone(v.refusal)

    def test_nothing_with_a_reason(self):
        reason = "the digest was print-only and nobody reads it"
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** nothing — {reason}"),
                     board=board())
        self.assertIsNone(v.refusal)
        self.assertIn(reason, v.note)

    def test_no_listed_phrase_with_or_without_the_line(self):
        plain = "bureau-pipeline: render the digest in color"
        for text in (body(), body(f"**Replaced by:** {NEW}")):
            v = pr.check(CARD, plain, text, board=board())
            self.assertIsNone(v.refusal)


# --- Offline: the form only ----------------------------------------------------------

class OfflineReadsTheFormOnly(unittest.TestCase):

    def test_a_well_formed_line_naming_cards_passes_with_a_note(self):
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"), board=None)
        self.assertIsNone(v.refusal)
        self.assertIn("not read", v.note)

    def test_a_missing_line_is_still_refused(self):
        v = pr.check(CARD, TITLE, body(), board=None)
        self.assertIsNotNone(v.refusal)

    def _decide(self, text: str) -> tuple[dict, str]:
        tmp = tempfile.mkdtemp()
        p = lambda n: os.path.join(tmp, n)
        Path(p("result")).write_text(pc.result_line(pc.PASS, "fine") + "\n",
                                     encoding="utf-8")
        Path(p("body")).write_text(text, encoding="utf-8")
        argv = ["decide", "--stage", pc.STAGE_ONE_OFF, "--epic", CARD,
                "--result-file", p("result"), "--github-output", p("out"),
                "--note-file", p("note"), "--record-file", p("record"),
                "--card-file", p("body"), "--card-title", TITLE,
                "--card-labels", "repo:bureau-pipeline,agent:engineer"]
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("[]")), \
                mock.patch("linear_ops.gql", side_effect=AssertionError("no read")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(0, pc.main(argv))
        outputs = dict(line.split("=", 1) for line in
                       Path(p("out")).read_text(encoding="utf-8").splitlines()
                       if "=" in line and "<<" not in line)
        return outputs, out.getvalue()

    def test_the_card_file_mode_passes_a_named_line_and_says_unread(self):
        outputs, stdout = self._decide(body(f"**Replaced by:** {NEW}"))
        self.assertEqual(pc.PROCEED, outputs.get("action"), outputs)
        self.assertIn("not read", stdout)

    def test_the_card_file_mode_refuses_a_missing_line(self):
        outputs, _ = self._decide(body())
        self.assertEqual(pc.REVISE, outputs.get("action"), outputs)


# --- The board read ------------------------------------------------------------------

class TheBoardRead(unittest.TestCase):
    """One read through `door_reads.cards`, the door first and then its listed
    Linear copy — never a new direct Linear read (`check_linear_reads.py`)."""

    def setUp(self):
        import door_reads

        patcher = mock.patch.object(door_reads, "_door_on", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_read_for_the_states_and_the_relations(self):
        calls = []

        def gql(query, variables=None, **_):
            calls.append((query, variables))
            return {"issues": {"nodes": [
                {"identifier": CARD, "state": {"name": "Planning"},
                 "inverseRelations": {"pageInfo": {"hasNextPage": False}, "nodes": [
                     {"type": "blocks", "issue": {"identifier": NEW}},
                     {"type": "related", "issue": {"identifier": OTHER}},
                 ]}},
                {"identifier": NEW, "state": {"name": "Queued"}},
                {"identifier": OTHER, "state": {"name": "Done"}},
            ]}}

        lops = mock.Mock(gql=gql)
        b = pr.read_board(lops, CARD, [NEW, OTHER])
        self.assertEqual(1, len(calls))
        self.assertIn("inverseRelations", calls[0][0])
        self.assertEqual({NEW: "Queued", OTHER: "Done"}, b.states)
        self.assertEqual(frozenset({NEW}), b.blocked_by)

    def test_a_card_linear_does_not_return_is_unread(self):
        lops = mock.Mock(gql=lambda *a, **k: {"issues": {"nodes": [
            {"identifier": CARD, "state": {"name": "Planning"},
             "inverseRelations": {"nodes": []}}]}})
        b = pr.read_board(lops, CARD, [NEW])
        self.assertEqual({NEW: None}, b.states)

    def test_a_failed_read_leaves_every_card_unread(self):
        lops = mock.Mock(gql=mock.Mock(side_effect=RuntimeError("boom")))
        b = pr.read_board(lops, CARD, [NEW])
        self.assertEqual({NEW: None}, b.states)
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"), board=b)
        self.assertIn("could not be read", v.refusal)
        self.assertIn("boom", v.refusal)

    def _truncated(self, nodes):
        """A board whose relation page for CARD is still full after the
        top-up: `door_reads.linear_cards` leaves `hasNextPage: True`."""
        page = {"pageInfo": {"hasNextPage": True, "endCursor": "c"}, "nodes": nodes}

        def gql(query, variables=None, **_):
            if "inverseRelations(" in query and "issue(" in query:  # the top-up
                return {"issue": {"inverseRelations": dict(page)}}
            return {"issues": {"nodes": [
                {"identifier": CARD, "state": {"name": "Planning"},
                 "inverseRelations": dict(page)},
                {"identifier": NEW, "state": {"name": "Queued"}},
                {"identifier": OTHER, "state": {"name": "Canceled"}}]}}

        with contextlib.redirect_stderr(io.StringIO()):
            return pr.read_board(mock.Mock(gql=gql), CARD, [NEW, OTHER])

    def test_a_page_not_read_to_the_end_leaves_the_relations_unknown(self):
        b = self._truncated([{"type": "related", "issue": {"identifier": "DRE-1"}}])
        self.assertTrue(b.relations_unknown)
        self.assertEqual("", b.unread)

    def test_unknown_relations_never_say_the_relation_is_absent(self):
        b = self._truncated([{"type": "related", "issue": {"identifier": "DRE-1"}}])
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"), board=b)
        self.assertIsNone(v.refusal)
        self.assertNotIn("does not block", v.note)
        self.assertIn("not read to the end", v.note)
        self.assertIn(NEW, v.note)

    def test_unknown_relations_still_refuse_a_canceled_replacement(self):
        b = self._truncated([])
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {OTHER}"), board=b)
        self.assertIn("Canceled", v.refusal)

    def test_a_blocks_relation_on_the_page_read_still_counts(self):
        b = self._truncated([{"type": "blocks", "issue": {"identifier": NEW}}])
        self.assertEqual(frozenset({NEW}), b.blocked_by)
        v = pr.check(CARD, TITLE, body(f"**Replaced by:** {NEW}"), board=b)
        self.assertIsNone(v.refusal)
        self.assertIn("each Done or blocking it", v.note)

    def test_the_relation_set_is_the_sweeps_own(self):
        """`prose_blockers.relation_ids` — the source the sweep's gate
        honors — is what `read_board` reads the relations through."""
        import prose_blockers

        with mock.patch.object(prose_blockers, "relation_ids",
                               return_value={OTHER}) as ids:
            b = self._truncated([])
        ids.assert_called_once()
        self.assertEqual(frozenset({OTHER}), b.blocked_by)

    def test_the_states_outside_an_epic_are_read_the_same_way(self):
        lops = mock.Mock(gql=lambda *a, **k: {"issues": {"nodes": [
            {"identifier": OTHER, "state": {"name": "Done"}}]}})
        self.assertEqual({OTHER: "Done", NEW: None},
                         pr.read_states(lops, [OTHER, NEW]))

    def test_no_new_direct_linear_read_site(self):
        """The module's reads are callers of a listed site, so the ledger
        check (`check_linear_reads.scan`) names no site in it."""
        import check_linear_reads

        sites = check_linear_reads.scan(ROOT)
        self.assertEqual([], [name for name in sites
                              if name.startswith("plan_replacement.")])


# --- Epic children: findings ------------------------------------------------------------

def child(ident, title, text, state="Queued", blocked_by=()):
    return ({"identifier": ident, "state": state, "body": text, "labels": []},
            {"identifier": ident, "title": title, "body": text, "labels": [],
             "blocked_by": list(blocked_by)})


def plan(*children):
    return [c for c, _ in children], [d for _, d in children]


class EpicFindings(unittest.TestCase):

    def test_one_line_per_refused_child(self):
        cards, details = plan(
            child("DRE-9911", TITLE, body()),
            child("DRE-9912", "x: the old relay is removed", body()),
            child("DRE-9913", "x: render the board", body()),
        )
        lines = pr.findings(cards, details)
        self.assertEqual(2, len(lines), lines)
        self.assertTrue(all(l.startswith(pr.FINDING_PREFIX) for l in lines))
        self.assertIn("DRE-9911", lines[0])
        self.assertIn("DRE-9912", lines[1])

    def test_a_sibling_replacement_read_off_the_plan(self):
        cards, details = plan(
            child(NEW, "x: the new relay", body(), state="Queued"),
            child("DRE-9912", "x: the old relay is removed",
                  body(f"**Replaced by:** {NEW}"), blocked_by=[NEW]),
        )
        self.assertEqual([], pr.findings(cards, details))

    def test_a_sibling_replacement_that_does_not_block(self):
        cards, details = plan(
            child(NEW, "x: the new relay", body(), state="Queued"),
            child("DRE-9912", "x: the old relay is removed",
                  body(f"**Replaced by:** {NEW}")),
        )
        lines = pr.findings(cards, details)
        self.assertEqual(1, len(lines))
        self.assertIn(NEW, lines[0])

    def test_a_card_outside_the_epic_is_read(self):
        cards, details = plan(child("DRE-9912", "x: the old relay is removed",
                                    body(f"**Replaced by:** {OTHER}")))
        asked = []

        def read(ids):
            asked.append(list(ids))
            return {OTHER: "Done"}

        self.assertEqual([], pr.findings(cards, details, read=read))
        self.assertEqual([[OTHER]], asked)

    def test_an_outside_card_with_no_reader_is_unread(self):
        cards, details = plan(child("DRE-9912", "x: the old relay is removed",
                                    body(f"**Replaced by:** {OTHER}")))
        lines = pr.findings(cards, details, read=None)
        self.assertEqual(1, len(lines))
        self.assertIn("could not be read", lines[0])

    def test_a_delivered_child_is_not_read(self):
        cards, details = plan(child("DRE-9911", TITLE, body(), state="Done"))
        self.assertEqual([], pr.findings(cards, details))


class TheFindingsCli(unittest.TestCase):

    def run_cli(self, cards, details, structural_text=None):
        tmp = Path(tempfile.mkdtemp())
        detail = tmp / "detail.json"
        detail.write_text(json.dumps(details), encoding="utf-8")
        structural = tmp / "structural.txt"
        if structural_text is not None:
            structural.write_text(structural_text, encoding="utf-8")
        note = tmp / "note.md"
        env = dict(os.environ, LINEAR_API_KEY="")
        proc = subprocess.run(  # nosec B603 — this repo's own script
            [sys.executable, str(SCRIPT), "findings", "--detail-file", str(detail),
             "--structural-file", str(structural), "--note-file", str(note)],
            input=json.dumps(cards), capture_output=True, text=True, env=env,
            timeout=120, check=False)
        self.assertEqual(0, proc.returncode, proc.stderr)
        read = lambda p: p.read_text(encoding="utf-8") if p.exists() else None
        return read(structural), read(note)

    def test_appends_one_line_per_refused_child_and_never_truncates(self):
        cards, details = plan(
            child("DRE-9911", TITLE, body()),
            child("DRE-9912", "x: the old relay is removed", body()),
        )
        structural, note = self.run_cli(cards, details, "seam: an earlier line\n")
        lines = structural.splitlines()
        self.assertEqual("seam: an earlier line", lines[0])
        self.assertEqual(3, len(lines), lines)
        self.assertTrue(lines[1].startswith(pr.FINDING_PREFIX))
        self.assertTrue(lines[2].startswith(pr.FINDING_PREFIX))
        self.assertIn(pr.NOTE_PREFIX, note)

    def test_a_plan_with_no_matching_child_appends_nothing(self):
        cards, details = plan(child("DRE-9913", "x: render the board", body()))
        structural, _ = self.run_cli(cards, details, "seam: an earlier line\n")
        self.assertEqual("seam: an earlier line\n", structural)
        structural, _ = self.run_cli(cards, details, None)
        self.assertIsNone(structural)


# --- Wiring: plan.yml runs it at both first-critic steps ---------------------------

def _steps() -> list[dict]:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return [s for job in (doc.get("jobs") or {}).values()
            for s in (job or {}).get("steps") or [] if isinstance(s, dict)]


def _commands(run: str) -> list[str]:
    return [line.strip() for line in re.sub(r"\\\n\s*", " ", run).splitlines()
            if line.strip()]


def _line(lines: list[str], needle: str) -> str:
    hits = [line for line in lines if needle in line]
    if len(hits) != 1:
        raise AssertionError(f"{len(hits)} lines run {needle!r}")
    return hits[0]


def _flag(line: str, name: str):
    words = shlex.split(line)
    return words[words.index(name) + 1] if name in words else None


class PlanYmlRunsItAtBothFirstCriticSteps(unittest.TestCase):

    def first_critic_steps(self) -> list[dict]:
        out = []
        for s in _steps():
            run = str(s.get("run") or "")
            if CEO not in run:
                continue
            if _flag(_line(_commands(run), CEO), "--structural-file"):
                out.append(s)
        return out

    def test_both_steps_run_it_on_the_same_structural_file(self):
        steps = self.first_critic_steps()
        self.assertEqual(2, len(steps), [s.get("name") for s in steps])
        for step in steps:
            lines = _commands(step["run"])
            ceo, repl = _line(lines, CEO), _line(lines, REPLACEMENT)
            self.assertEqual(_flag(ceo, "--structural-file"),
                             _flag(repl, "--structural-file"), step.get("name"))
            self.assertEqual("$DETAIL", _flag(repl, "--detail-file"), step.get("name"))
            words = shlex.split(repl)
            self.assertEqual("$CHILDREN", words[words.index("<") + 1], step.get("name"))

    def test_before_the_note_is_posted(self):
        for step in self.first_critic_steps():
            lines = _commands(step["run"])
            at = lambda needle: next(i for i, l in enumerate(lines) if needle in l)
            self.assertLess(at(REPLACEMENT), at("linear_ops.py comment"),
                            step.get("name"))


# --- The words: three documents state the line ---------------------------------------

class TheThreeDocumentsStateTheLine(unittest.TestCase):

    def test_each_states_the_line_and_both_forms(self):
        for rel in ("briefs/planner.md", "standards/plan-critic.md",
                    "standards/card-quality.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("**Replaced by:** DRE-", text, rel)
            self.assertIn("**Replaced by:** nothing —", text, rel)
            self.assertIn("scripts/plan_replacement.py", text, rel)


class TheCriticIsAskedWhetherTheReasonIsTrue(unittest.TestCase):

    def test_both_first_critic_charters_carry_the_sentence(self):
        self.assertIn(pr.CHARTER_SENTENCE, pc.charter(pc.STAGE_ONE_OFF))
        self.assertIn(pr.CHARTER_SENTENCE, pc.charter(pc.STAGE_PRE))


if __name__ == "__main__":
    unittest.main()
