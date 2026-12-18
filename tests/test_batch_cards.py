"""A `prelaunch` pull request closes every card its declared batch line names (DRE-10829).

The CEO decided on 2026-12-14 (epic DRE-10828, decision key `group-prs`) that a
product nobody uses yet is built in batches: one pull request per lane per
batch, closing several cards. Until this card `linear-sync.yml`'s
`Card → Done` step closed exactly one card, the one its head branch names
(DRE-2027), and never read the body, so a passing mention could never close a
card. That rule still holds for every `live` or unmarked repo. A `prelaunch`
repo's pull request may carry ONE declared line:

    **Batch closes:** DRE-101, DRE-102, DRE-103

`scripts/batch_cards.py` is the one reader of it. What this file pins:

1. **The line** — read outside fenced code only, ids only after the colon,
   normalized and de-duplicated; two lines, extra text, no id, or more than
   `MAX_CARDS` ids refuse it with a reason, and prose is never read.
2. **The stage** — a `live`, unmarked or unreadable repo closes nothing but
   the branch's own card; the stage is read through `release_stage.read_repo`.
3. **The guards** — no `repo:` label, another repo's label, an epic, a
   `PROOF:` card, a closed card, a card in any lane but the planning lanes
   before the planning exit and the queue (all read from the lane contract),
   and an unreadable card are each skipped with their own `batch-close:`
   line, and `card-done` is never called for them; the rest still close; the
   printed outcome is the one `card-done` reports it reached; exit 0.
4. **The step** — the fenced block sits after the branch card's `card-done`
   and before the stacked landing, and the whole `run:` executes with stubs:
   the stage read names `$GITHUB_REPOSITORY` and carries the step's
   `GH_TOKEN`, and an empty token closes nothing more.
5. **No new Linear read site** — `scripts/batch_cards.py` calls no `gql`.
6. **A refused line is said on the card** — in a `prelaunch` repo the
   refusal is commented on the branch's own card, verdict markers taken out.
7. **The documents** — the release-stage standard names the line. The build
   and critic briefs are DRE-10830's files, and that card names it there.

Run: python3 -m pytest tests/test_batch_cards.py -v
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
MODULE = SCRIPTS / "batch_cards.py"
LINEAR_SYNC = ROOT / ".github" / "workflows" / "linear-sync.yml"

sys.path.insert(0, str(SCRIPTS))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import batch_cards  # noqa: E402
import lane_contract  # noqa: E402
import linear_ops  # noqa: E402
import release_stage  # noqa: E402

DONE_STEP = "Card → Done"
MARKER_OPEN = "# >>> DRE-10828 batch close"
MARKER_CLOSE = "# <<< DRE-10828 batch close"
STACKED_OPEN = "# >>> DRE-4650 stacked landing"

#: A repo the map names, so its `repo:` label is known: `portico`.
REPO = "dreadnought-foundry/portico"
SLUG = "portico"
OTHER_SLUG = "agent-bureau"
BRANCH_CARD = "DRE-100"
HEAD_REF = "agent/DRE-100-batch-one"
PR_URL = "https://github.com/dreadnought-foundry/portico/pull/900"

#: The incident body of the acceptance criteria: the declared line, a prose
#: mention of DRE-104, and a fenced block holding a second line for DRE-105.
BODY = """Builds the first batch of the sign-up lane.

**Batch closes:** DRE-101, DRE-102, DRE-103

This also finishes most of DRE-104, which a later batch closes.

```text
**Batch closes:** DRE-105
```

What's new: none
"""

DECISION = {
    "stage": "prelaunch",
    "decided_at": "2026-12-14T08:30:00-08:00",
    "decided_by": "CEO",
    "words": "If it's not in production we should be running it hot and fast",
    "source": "DRE-10702",
}
PRELAUNCH_JSON = json.dumps({"stage": "prelaunch", "stage_decisions": [DECISION]})
LIVE_JSON = json.dumps({"stage": "live", "stage_decisions": []})
NO_STAGE_JSON = json.dumps({"tag_prefix": "portico-v"})
UNREADABLE = object()


def issue(identifier: str, *, title: str | None = None, state: str = "Intake",
          state_type: str = "backlog", labels=(f"repo:{SLUG}",),
          children: bool = False) -> dict:
    """One card as `linear_ops.get_issue` returns it."""
    return {
        "id": f"uuid-{identifier}",
        "identifier": identifier,
        "title": title if title is not None else f"Card {identifier}",
        "team": {"id": "team"},
        "state": {"id": f"state-{state}", "name": state, "type": state_type},
        "labels": {"nodes": [{"name": name} for name in labels]},
        "children": {"nodes": [{"id": "child"}] if children else []},
        "project": None,
        "archivedAt": None,
    }


def ordinary(*ids: str) -> dict:
    return {i: issue(i) for i in ids}


class Close:
    """One in-process `close` run with the stage, Linear and `card-done`
    stubbed at the functions `batch_cards` imports."""

    def __init__(self, body: str, stage=PRELAUNCH_JSON, cards: dict | None = None):
        self.body = body
        self.stage = stage
        self.cards = cards if cards is not None else {}
        self.reads: list[tuple[str, bool]] = []
        self.done: list[tuple[str, str]] = []
        self.gh: list[list[str]] = []
        self.states: list[tuple[str, str]] = []
        self.comments: list[tuple[str, str]] = []
        #: Extra `linear_ops` attributes to stub for this run, by name.
        self.patches: dict = {}

    def _gh(self, args):
        self.gh.append(list(args))
        if self.stage is UNREADABLE:
            raise RuntimeError("HTTP 401: Bad credentials")
        if args[:2] == ["api", f"repos/{REPO}"]:
            return "main\n"
        if args and args[1].startswith(f"repos/{REPO}/contents/"):
            content = base64.b64encode(self.stage.encode()).decode()
            return json.dumps({"content": content})
        raise RuntimeError(f"unexpected gh call {args!r}")

    def _get_issue(self, identifier, *, fresh=False):
        self.reads.append((identifier, fresh))
        found = self.cards.get(identifier)
        if isinstance(found, BaseException):
            raise found
        if found is None:
            raise AssertionError(f"the test supplied no card {identifier}")
        return found

    def _card_done(self, identifier, pr_url):
        """The real `card-done`, its Linear writes recorded, never sent."""
        self.done.append((identifier, pr_url))
        return self._real_card_done(identifier, pr_url)

    def _state(self, identifier, state):
        self.states.append((identifier, state))

    def _comment(self, identifier, body):
        self.comments.append((identifier, body))

    def run(self, argv=None) -> "Close":
        stubs = {"get_issue": self._get_issue, "cmd_card_done": self._card_done,
                 "cmd_state": self._state, "cmd_comment": self._comment,
                 **self.patches}
        saved = {name: getattr(linear_ops, name) for name in stubs}
        saved_gh, saved_body = release_stage._gh, os.environ.get("PR_BODY")
        self._real_card_done = saved["cmd_card_done"]
        release_stage._gh = self._gh
        for name, stub in stubs.items():
            setattr(linear_ops, name, stub)
        os.environ["PR_BODY"] = self.body
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                self.code = batch_cards.main(argv or [
                    "close", "--repo", REPO, "--card", BRANCH_CARD, "--pr-url", PR_URL])
        finally:
            release_stage._gh = saved_gh
            for name, value in saved.items():
                setattr(linear_ops, name, value)
            if saved_body is None:
                os.environ.pop("PR_BODY", None)
            else:
                os.environ["PR_BODY"] = saved_body
        self.out = out.getvalue()
        return self

    @property
    def closed(self) -> list[str]:
        return [card for card, _ in self.done]

    def line_for(self, card: str) -> str:
        lines = [ln for ln in self.out.splitlines()
                 if ln.startswith(f"batch-close: {card} ")]
        assert len(lines) == 1, (card, self.out)
        return lines[0]


# --------------------------------------------------------------------------- #
# 1. the line                                                                  #
# --------------------------------------------------------------------------- #

class TheLineIsDeclaredOnce(unittest.TestCase):
    def test_the_contract_constants(self):
        self.assertEqual("Batch closes:", batch_cards.OPENER)
        self.assertEqual(12, batch_cards.MAX_CARDS)

    def test_the_incident_body_reads_only_the_declared_line(self):
        line = batch_cards.parse(BODY)
        self.assertEqual(("DRE-101", "DRE-102", "DRE-103"), line.ids)
        self.assertIsNone(line.problem)

    def test_a_plain_line_reads_the_same(self):
        self.assertEqual(("DRE-7",), batch_cards.parse("Batch closes: DRE-7").ids)

    def test_a_line_inside_a_list_item_counts(self):
        for marker in ("- ", "* ", "+ ", "1. "):
            with self.subTest(marker=marker):
                line = batch_cards.parse(f"{marker}**Batch closes:** DRE-1, DRE-2\n")
                self.assertEqual(("DRE-1", "DRE-2"), line.ids)

    def test_ids_are_normalized_deduplicated_and_kept_in_order(self):
        line = batch_cards.parse("Batch closes: dre-3 DRE-1,DRE-3 ,  Dre-2")
        self.assertEqual(("DRE-3", "DRE-1", "DRE-2"), line.ids)
        self.assertIsNone(line.problem)

    def test_no_line_is_empty_with_no_problem(self):
        line = batch_cards.parse("Mentions DRE-104 in passing, and nothing else.")
        self.assertEqual((), line.ids)
        self.assertIsNone(line.problem)

    def test_a_fenced_line_is_never_read(self):
        for fence in ("```", "~~~", "````"):
            with self.subTest(fence=fence):
                body = f"{fence}\nBatch closes: DRE-105\n{fence}\n"
                self.assertEqual(batch_cards.parse(body), ((), None))
        for opener in ("- ```", "* ~~~", "1. ```"):
            with self.subTest(opener=opener):
                fence = opener.split()[-1]
                body = f"{opener}\n  Batch closes: DRE-1\n  {fence}\n"
                self.assertEqual(batch_cards.parse(body), ((), None))

    def test_a_line_after_a_list_item_fence_closes_is_read(self):
        body = "- ```\n  Batch closes: DRE-1\n  ```\n\nBatch closes: DRE-2\n"
        self.assertEqual(("DRE-2",), batch_cards.parse(body).ids)

    def test_a_quoted_or_mid_sentence_opener_is_prose(self):
        for body in ("> **Batch closes:** DRE-9", "It says Batch closes: DRE-9"):
            with self.subTest(body=body):
                self.assertEqual(batch_cards.parse(body), ((), None))

    def test_parse_returns_the_named_tuple(self):
        line = batch_cards.parse(BODY)
        self.assertIsInstance(line, batch_cards.BatchLine)
        self.assertEqual(("ids", "problem"), batch_cards.BatchLine._fields)


class TheLineIsRefused(unittest.TestCase):
    CASES = {
        "two lines": "Batch closes: DRE-1\n\n**Batch closes:** DRE-2\n",
        "text after its ids": "**Batch closes:** DRE-1, DRE-2 and the rest of the lane",
        "no id": "**Batch closes:**   \n",
        "thirteen ids": "Batch closes: " + ", ".join(f"DRE-{n}" for n in range(1, 14)),
    }

    def test_each_refusal_returns_empty_ids_and_a_problem(self):
        for name, body in self.CASES.items():
            with self.subTest(name):
                line = batch_cards.parse(body)
                self.assertEqual((), line.ids)
                self.assertIsInstance(line.problem, str)
                self.assertTrue(line.problem.strip())
                self.assertNotIn("\n", line.problem)

    def test_each_refusal_has_its_own_problem_line(self):
        problems = [batch_cards.parse(b).problem for b in self.CASES.values()]
        self.assertEqual(len(problems), len(set(problems)), problems)

    def test_twelve_distinct_ids_are_the_ceiling_not_over_it(self):
        body = "Batch closes: " + ", ".join(f"DRE-{n}" for n in range(1, 13))
        self.assertEqual(12, len(batch_cards.parse(body).ids))

    def test_repeats_count_once_toward_the_ceiling(self):
        ids = [f"DRE-{n}" for n in range(1, 13)]
        body = "Batch closes: " + ", ".join(ids + ids[:3])
        self.assertEqual(tuple(ids), batch_cards.parse(body).ids)

    def test_a_fenced_second_line_is_not_a_second_line(self):
        self.assertEqual(("DRE-101", "DRE-102", "DRE-103"), batch_cards.parse(BODY).ids)


class TheCheckCommand(unittest.TestCase):
    def _check(self, body: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "body.md"
            path.write_text(body, encoding="utf-8")
            return subprocess.run(  # nosec B603 — fixed argv
                [sys.executable, str(MODULE), "check", "--body-file", str(path)],
                capture_output=True, text=True, timeout=60)

    def test_a_valid_line_prints_its_ids_and_exits_zero(self):
        proc = self._check(BODY)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual("batch-line: DRE-101, DRE-102, DRE-103", proc.stdout.strip())

    def test_a_body_with_no_line_exits_zero(self):
        proc = self._check("Nothing declared; DRE-104 is prose.\n")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertTrue(proc.stdout.startswith("batch-line: none — "), proc.stdout)

    def test_a_refused_line_exits_one_and_says_why(self):
        proc = self._check(TheLineIsRefused.CASES["text after its ids"])
        self.assertEqual(1, proc.returncode, proc.stdout)
        problem = batch_cards.parse(TheLineIsRefused.CASES["text after its ids"]).problem
        self.assertEqual(f"batch-line: none — {problem}", proc.stdout.strip())


# --------------------------------------------------------------------------- #
# 2. the stage                                                                 #
# --------------------------------------------------------------------------- #

class APrelaunchMergeClosesTheNamedCards(unittest.TestCase):
    def setUp(self):
        self.run_ = Close(BODY, cards=ordinary("DRE-101", "DRE-102", "DRE-103")).run()

    def test_card_done_runs_for_each_named_card_with_the_url(self):
        self.assertEqual([("DRE-101", PR_URL), ("DRE-102", PR_URL), ("DRE-103", PR_URL)],
                         self.run_.done)

    def test_prose_and_fenced_mentions_close_nothing(self):
        self.assertNotIn("DRE-104", self.run_.closed)
        self.assertNotIn("DRE-105", self.run_.closed)
        read = [card for card, _ in self.run_.reads]
        self.assertNotIn("DRE-104", read)
        self.assertNotIn("DRE-105", read)

    def test_each_card_is_read_fresh_from_linear(self):
        self.assertEqual([("DRE-101", True), ("DRE-102", True), ("DRE-103", True)],
                         [read for read in self.run_.reads if read[1]])

    def test_each_close_is_the_state_write_card_done_made(self):
        self.assertEqual([("DRE-101", "Done"), ("DRE-102", "Done"), ("DRE-103", "Done")],
                         self.run_.states)

    def test_it_logs_one_line_per_card_and_a_total(self):
        for card in ("DRE-101", "DRE-102", "DRE-103"):
            self.assertRegex(self.run_.line_for(card), rf"^batch-close: {card} closed — ")
        self.assertIn(f"batch-close: {REPO} is prelaunch — 3 named, 3 closed",
                      self.run_.out)

    def test_the_stage_is_read_off_this_repository(self):
        self.assertTrue(self.run_.gh)
        self.assertEqual(["api", f"repos/{REPO}"], self.run_.gh[0][:2])

    def test_it_exits_zero(self):
        self.assertEqual(0, self.run_.code)

    def test_a_body_with_no_line_reads_no_stage_and_no_card(self):
        run = Close("Builds one card. DRE-104 is prose.\n",
                    cards=ordinary("DRE-104")).run()
        self.assertEqual([], run.gh)
        self.assertEqual([], run.reads)
        self.assertEqual([], run.done)
        self.assertEqual(0, run.code)
        lines = [ln for ln in run.out.splitlines() if ln.startswith("batch-close:")]
        self.assertEqual(1, len(lines), run.out)
        self.assertIn(f"closing nothing beyond {BRANCH_CARD}", lines[0])

    def test_the_branch_card_named_on_its_own_line_is_not_closed_twice(self):
        run = Close("Batch closes: DRE-100, DRE-101", cards=ordinary("DRE-101")).run()
        self.assertEqual(["DRE-101"], run.closed)
        self.assertIn("skipped", run.line_for(BRANCH_CARD))


class ALiveOrUnmarkedRepoClosesNothingMore(unittest.TestCase):
    """Each stage below closes no card but the branch's own, which the step's
    `card-done "$CARD"` line closed before this command ran."""

    def _assert_nothing_more(self, stage):
        run = Close(BODY, stage=stage,
                    cards=ordinary("DRE-101", "DRE-102", "DRE-103")).run()
        self.assertEqual([], run.done)
        self.assertEqual([], run.reads)
        self.assertEqual(0, run.code)
        lines = [ln for ln in run.out.splitlines() if ln.startswith("batch-close:")]
        self.assertEqual(1, len(lines), run.out)
        self.assertIn(f"batch-close: {REPO} is live — 3 named, 0 closed", lines[0])
        return run

    def test_a_live_stage(self):
        self._assert_nothing_more(LIVE_JSON)

    def test_no_stage_field(self):
        self._assert_nothing_more(NO_STAGE_JSON)

    def test_an_unreadable_stage(self):
        self._assert_nothing_more(UNREADABLE)

    def test_the_stage_comes_from_release_stage_not_a_copy(self):
        source = MODULE.read_text(encoding="utf-8")
        self.assertIn("release_stage.read_repo(", source)
        self.assertNotIn("stage_decisions", source)


# --------------------------------------------------------------------------- #
# 3. the guards                                                                #
# --------------------------------------------------------------------------- #

class EveryGuardIsPrinted(unittest.TestCase):
    START = lane_contract.START_LANES[0]

    def setUp(self):
        guarded = {
            "DRE-201": issue("DRE-201", labels=()),
            "DRE-202": issue("DRE-202", labels=(f"repo:{OTHER_SLUG}",)),
            "DRE-203": issue("DRE-203", children=True),
            "DRE-204": issue("DRE-204", title="PROOF: the sign-up lane works"),
            "DRE-205": issue("DRE-205", state="Done", state_type="completed"),
            "DRE-206": issue("DRE-206", state=self.START, state_type="started"),
            "DRE-207": issue("DRE-207", state="In Review", state_type="started"),
            "DRE-208": linear_ops.LinearError("Linear answered HTTP 500"),
        }
        cards = {**guarded, **ordinary("DRE-301", "DRE-302")}
        ids = ", ".join(["DRE-301", *guarded, "DRE-302"])
        self.guarded = list(guarded)
        self.run_ = Close(f"**Batch closes:** {ids}\n", cards=cards).run()

    def test_card_done_is_never_called_for_a_guarded_card(self):
        for card in self.guarded:
            self.assertNotIn(card, self.run_.closed)

    def test_the_other_named_cards_still_close(self):
        self.assertEqual(["DRE-301", "DRE-302"], self.run_.closed)

    def test_it_exits_zero(self):
        self.assertEqual(0, self.run_.code)

    def test_each_skip_names_its_reason(self):
        reasons = {
            "DRE-201": "no repo: label",
            "DRE-202": f"repo:{OTHER_SLUG}",
            "DRE-203": "epic",
            "DRE-204": "PROOF:",
            "DRE-205": "Done",
            "DRE-206": f"{self.START}: it is being built or reviewed on its own, "
                       "so this line does not close it",
            "DRE-207": "In Review: it is being built or reviewed on its own, "
                       "so this line does not close it",
            "DRE-208": "could not be read",
        }
        for card, reason in reasons.items():
            with self.subTest(card=card):
                line = self.run_.line_for(card)
                self.assertTrue(line.startswith(f"batch-close: {card} skipped — "), line)
                self.assertIn(reason, line)

    def test_the_total_counts_named_and_closed(self):
        self.assertIn(f"batch-close: {REPO} is prelaunch — 10 named, 2 closed",
                      self.run_.out)

    def test_a_guarded_card_gets_no_state_write(self):
        self.assertEqual([("DRE-301", "Done"), ("DRE-302", "Done")], self.run_.states)

    def test_canceled_and_duplicate_are_closed_too(self):
        for state in ("Canceled", "Duplicate"):
            with self.subTest(state=state):
                run = Close("Batch closes: DRE-209",
                            cards={"DRE-209": issue("DRE-209", state=state,
                                                    state_type="canceled")}).run()
                self.assertEqual([], run.done)
                self.assertIn(state, run.line_for("DRE-209"))

    def test_a_rate_limited_read_is_skipped_and_the_rest_still_read(self):
        cards = {"DRE-210": linear_ops.LinearRateLimited("quota exhausted"),
                 **ordinary("DRE-211")}
        run = Close("Batch closes: DRE-210 DRE-211", cards=cards).run()
        self.assertEqual(["DRE-211"], run.closed)
        self.assertIn("could not be read", run.line_for("DRE-210"))

    def test_a_card_done_failure_on_one_card_closes_the_rest(self):
        run = Close("Batch closes: DRE-212, DRE-213", cards=ordinary("DRE-212", "DRE-213"))

        def flaky(identifier, pr_url):
            if identifier == "DRE-212":
                raise linear_ops.LinearError("state write refused")
            run.done.append((identifier, pr_url))

        run._card_done = flaky
        run.run()
        self.assertEqual(["DRE-213"], run.closed)
        self.assertIn("skipped", run.line_for("DRE-212"))
        self.assertEqual(0, run.code)

    def test_a_no_code_card_goes_through_card_done_and_is_kept_open(self):
        """card-done's own guard keeps it open and comments the merge; the log
        says it was not closed."""
        cards = {"DRE-214": issue("DRE-214", labels=(f"repo:{SLUG}", "no-code")),
                 "DRE-215": issue("DRE-215", title="DEMO: the lane")}
        run = Close("Batch closes: DRE-214, DRE-215", cards=cards).run()
        self.assertEqual(["DRE-214", "DRE-215"], run.closed)
        self.assertEqual([], run.states)
        for card in ("DRE-214", "DRE-215"):
            self.assertTrue(run.line_for(card).startswith(f"batch-close: {card} skipped — "))
        self.assertIn("2 named, 0 closed", run.out)

    def test_a_break_glass_card_is_reported_where_card_done_moved_it(self):
        """card-done returns a break-glass card to Planning, never Done: the
        line says so and the total does not count it."""
        import break_glass
        cards = {"DRE-219": issue("DRE-219", labels=(f"repo:{SLUG}",
                                                     break_glass.RECEIPT_LABEL))}
        run = Close("Batch closes: DRE-219", cards=cards).run()
        self.assertEqual([("DRE-219", break_glass.REVIEW_STATE)], run.states)
        line = run.line_for("DRE-219")
        self.assertTrue(line.startswith("batch-close: DRE-219 skipped — "), line)
        self.assertIn(f"moved it to {break_glass.REVIEW_STATE}", line)
        self.assertIn("1 named, 0 closed", run.out)

    def _docs_run(self, **patches) -> "Close":
        """A `no-code` documents card with the documents switch forced live,
        its merged pull request documents only."""
        merged = {"mergedAt": "2026-12-18T20:00:00Z", "headRefName": HEAD_REF,
                  "headRefOid": "abc123", "files": [{"path": "docs/lane.md"}],
                  "changedFiles": 1, "comments": []}
        cards = {"DRE-220": issue("DRE-220", labels=(f"repo:{SLUG}", "no-code"))}
        run = Close("Batch closes: DRE-220", cards=cards)
        run.patches = {"docs_merge_close_live": lambda path=None: True,
                       "read_merged_pr": lambda url: merged, **patches}
        return run.run()

    def test_a_documents_card_card_done_keeps_open_is_reported_open(self):
        """The merge came off another card's branch, so card-done's own
        evidence check keeps it open: no state write, and the line says so."""
        run = self._docs_run()
        self.assertEqual([], run.states)
        self.assertTrue(run.line_for("DRE-220").startswith("batch-close: DRE-220 skipped — "))
        self.assertIn("1 named, 0 closed", run.out)

    def test_a_documents_card_card_done_closes_is_reported_closed(self):
        """With card-done's evidence check met it closes the documents card,
        which its own skip reason would have predicted it kept open."""
        run = self._docs_run(_merge_evidence_gap=lambda identifier, pr: None)
        self.assertEqual([("DRE-220", "Done")], run.states)
        self.assertTrue(run.line_for("DRE-220").startswith("batch-close: DRE-220 closed — "))
        self.assertIn("1 named, 1 closed", run.out)

    def test_a_held_lane_is_skipped_with_its_reason(self):
        """A person building it by hand, the CEO's decision queue, and a card
        too malformed to proceed: none is delivered by another card's merge."""
        held = {
            "DRE-221": ("Hand-work", "started",
                        "Hand-work: it is being built or reviewed on its own, "
                        "so this line does not close it"),
            "DRE-222": ("Green Light", "unstarted",
                        "Green Light: it waits on the CEO's decision"),
            "DRE-223": ("Triage", "triage", "Triage: it is off the flow"),
        }
        cards = {card: issue(card, state=state, state_type=kind)
                 for card, (state, kind, _) in held.items()}
        run = Close("Batch closes: " + " ".join(held), cards=cards).run()
        self.assertEqual([], run.done)
        self.assertEqual([], run.states)
        for card, (_, _, reason) in held.items():
            with self.subTest(card=card):
                line = run.line_for(card)
                self.assertTrue(line.startswith(f"batch-close: {card} skipped — "), line)
                self.assertIn(reason, line)

    def test_the_start_lanes_are_imported_not_listed(self):
        source = MODULE.read_text(encoding="utf-8")
        self.assertIn("lane_contract.START_LANES", source)
        self.assertNotIn('"In Progress"', source)

    def test_no_lane_is_named_in_the_module(self):
        """Every lane is read from the contract: no lane name the contract
        carries, or an alias of one, is a string literal here."""
        source = MODULE.read_text(encoding="utf-8")
        names = (*lane_contract.lane_names(), *lane_contract.lane_names("retiring"),
                 *lane_contract.aliases())
        for name in names:
            with self.subTest(lane=name):
                self.assertNotIn(f'"{name}"', source)
                self.assertNotIn(f"'{name}'", source)

    def test_the_queue_and_the_planning_lanes_before_the_exit_close(self):
        exit_from = lane_contract.planning_exit()[0]
        planning = [lane["name"] for lane in lane_contract.lanes()
                    if lane.get("segment") == "planning" and lane["name"] != exit_from]
        for state in (*lane_contract.QUEUE_LANES, *planning):
            with self.subTest(state=state):
                run = Close("Batch closes: DRE-224",
                            cards={"DRE-224": issue("DRE-224", state=state)}).run()
                self.assertEqual([("DRE-224", "Done")], run.states)

    def test_a_lane_the_contract_does_not_carry_is_not_closed(self):
        run = Close("Batch closes: DRE-225",
                    cards={"DRE-225": issue("DRE-225", state="Somewhere new")}).run()
        self.assertEqual([], run.done)
        self.assertIn("Somewhere new: ", run.line_for("DRE-225"))

    def test_a_renamed_review_lane_is_still_read(self):
        """The board renames the review lane: a card in it is still not this
        line's to close, because the lane is read from the contract."""
        import copy
        doc = copy.deepcopy(lane_contract.load())
        for lane in doc["lanes"]:
            if lane["name"] == "In Review":
                lane["name"] = "Checking"
        saved = lane_contract.load
        lane_contract.load = lambda path=None: doc
        try:
            run = Close("Batch closes: DRE-226",
                        cards={"DRE-226": issue("DRE-226", state="Checking",
                                                state_type="started")}).run()
        finally:
            lane_contract.load = saved
        self.assertEqual([], run.done)
        self.assertIn("Checking: it is being built or reviewed on its own",
                      run.line_for("DRE-226"))

    def test_the_proof_title_is_imported_not_retyped(self):
        source = MODULE.read_text(encoding="utf-8")
        self.assertIn("linear_ops._PROOF_TITLE_RE", source)
        self.assertNotIn("proof:", source.replace("PROOF:", ""))

    def test_a_renamed_start_lane_is_still_read(self):
        saved = lane_contract.START_LANES
        lane_contract.START_LANES = ("Building",)
        try:
            run = Close("Batch closes: DRE-216",
                        cards={"DRE-216": issue("DRE-216", state="Building",
                                                state_type="started")}).run()
        finally:
            lane_contract.START_LANES = saved
        self.assertEqual([], run.done)
        self.assertIn("Building: it is being built", run.line_for("DRE-216"))

    def test_a_repo_the_map_does_not_name_closes_nothing(self):
        run = Close("Batch closes: DRE-217", cards=ordinary("DRE-217"))
        run.run(["close", "--repo", "someone/elsewhere", "--card", BRANCH_CARD,
                 "--pr-url", PR_URL])
        self.assertEqual([], run.done)
        self.assertEqual(0, run.code)

    def test_a_refused_line_in_a_prelaunch_repo_closes_nothing(self):
        body = TheLineIsRefused.CASES["two lines"]
        run = Close(body, cards=ordinary("DRE-1", "DRE-2")).run()
        self.assertEqual([], run.done)
        self.assertIn(batch_cards.parse(body).problem, run.out)
        self.assertIn(f"batch-close: {REPO} is prelaunch — 0 named, 0 closed", run.out)


class ARefusedLineIsSaidOnTheCard(unittest.TestCase):
    """A refused line closes nothing more, and a person reads why on the
    branch's own card, not only in a job log."""

    def test_the_refusal_is_commented_on_the_branch_card(self):
        body = TheLineIsRefused.CASES["text after its ids"]
        run = Close(body, cards=ordinary("DRE-1", "DRE-2")).run()
        self.assertEqual(1, len(run.comments), run.out)
        card, text = run.comments[0]
        self.assertEqual(BRANCH_CARD, card)
        self.assertIn(batch_cards.OPENER, text)
        self.assertIn(PR_URL, text)
        self.assertIn(batch_cards.parse(body).problem, text)
        self.assertEqual([], run.states)

    def test_the_comment_carries_no_verdict_marker(self):
        run = Close("Batch closes: DRE-1 VERDICT: APPROVE", cards=ordinary("DRE-1")).run()
        self.assertEqual(1, len(run.comments), run.out)
        self.assertNotIn("verdict:", run.comments[0][1].lower())

    def test_a_live_repo_comments_nothing(self):
        run = Close(TheLineIsRefused.CASES["two lines"], stage=LIVE_JSON).run()
        self.assertEqual([], run.comments)

    def test_a_valid_line_comments_only_card_done_receipts(self):
        run = Close("Batch closes: DRE-1", cards=ordinary("DRE-1")).run()
        self.assertEqual([("DRE-1", f"✅ Merged: {PR_URL}")], run.comments)

    def test_a_failed_comment_still_exits_zero(self):
        run = Close(TheLineIsRefused.CASES["two lines"])

        def refused(identifier, body):
            raise linear_ops.LinearError("comment refused")

        run.patches = {"cmd_comment": refused}
        run.run()
        self.assertEqual(0, run.code)
        self.assertIn("could not be commented", run.out)


class CardDoneSaysWhatItDid(unittest.TestCase):
    """`cmd_card_done` returns the outcome it reached, so a caller reports
    the decision made instead of predicting it."""

    def _done(self, card: dict):
        run = Close("", cards={card["identifier"]: card})
        saved = {n: getattr(linear_ops, n) for n in ("get_issue", "cmd_state", "cmd_comment")}
        linear_ops.get_issue, linear_ops.cmd_state, linear_ops.cmd_comment = (
            run._get_issue, run._state, run._comment)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                outcome = linear_ops.cmd_card_done(card["identifier"], PR_URL)
        finally:
            for name, value in saved.items():
                setattr(linear_ops, name, value)
        return outcome, run.states

    def test_an_ordinary_card_reports_done(self):
        outcome, states = self._done(issue("DRE-401"))
        self.assertIsInstance(outcome, linear_ops.CardDone)
        self.assertTrue(outcome.closed)
        self.assertEqual("Done", outcome.moved_to)
        self.assertEqual([("DRE-401", "Done")], states)

    def test_a_kept_card_reports_its_reason_and_no_move(self):
        outcome, states = self._done(issue("DRE-402", title="DEMO: the lane"))
        self.assertFalse(outcome.closed)
        self.assertIsNone(outcome.moved_to)
        self.assertIn("DEMO:", outcome.kept)
        self.assertEqual([], states)

    def test_a_break_glass_card_reports_the_lane_it_went_to(self):
        import break_glass
        outcome, states = self._done(
            issue("DRE-403", labels=(f"repo:{SLUG}", break_glass.RECEIPT_LABEL)))
        self.assertFalse(outcome.closed)
        self.assertEqual(break_glass.REVIEW_STATE, outcome.moved_to)
        self.assertTrue(outcome.kept)
        self.assertEqual([("DRE-403", break_glass.REVIEW_STATE)], states)

    def test_a_crash_still_exits_zero(self):
        run = Close("Batch closes: DRE-218", cards=ordinary("DRE-218"))
        saved = batch_cards.close
        batch_cards.close = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            run.run()
        finally:
            batch_cards.close = saved
        self.assertEqual(0, run.code)
        self.assertIn("batch-close:", run.out)


class NoNewLinearReadSite(unittest.TestCase):
    def test_the_module_makes_no_gql_call_of_its_own(self):
        source = MODULE.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\bgql(_paged)?\s*\(", source))

    def test_it_reads_cards_through_get_issue(self):
        self.assertIn("linear_ops.get_issue(", MODULE.read_text(encoding="utf-8"))

    def test_it_closes_through_card_done_imported(self):
        source = MODULE.read_text(encoding="utf-8")
        self.assertIn("linear_ops.cmd_card_done(", source)
        self.assertNotIn("subprocess", source)


class TheRefusalCommentIsDeclared(unittest.TestCase):
    """The refusal comment is a `linear_ops.cmd_comment` receipt site, so
    scripts/check_act_receipts.py must find it composed or declared."""

    def test_the_receipt_guard_is_clean(self):
        import check_act_receipts
        self.assertEqual([], check_act_receipts.problems())

    def test_the_site_is_declared_as_an_undeclared_act_with_a_reason(self):
        import pipeline_act
        rows = [row for row in pipeline_act.load().get("unconverted") or ()
                if row.get("file") == "scripts/batch_cards.py"]
        self.assertEqual(1, len(rows))
        self.assertEqual("undeclared-act", rows[0]["kind"])
        self.assertIn("cmd_comment", rows[0]["anchor"])
        self.assertTrue(rows[0]["means"].strip())
        self.assertTrue(rows[0]["why"].strip())


# --------------------------------------------------------------------------- #
# 4. the step                                                                  #
# --------------------------------------------------------------------------- #

def done_step() -> dict:
    for job in yaml.safe_load(LINEAR_SYNC.read_text())["jobs"].values():
        for step in job.get("steps") or []:
            if step.get("name") == DONE_STEP:
                return step
    raise AssertionError(f"{DONE_STEP!r} is gone from linear-sync.yml")


#: The step's `env` as it reads on `main` before this card: this card changes
#: the step's script and nothing else.
MAIN_ENV = {
    "LINEAR_API_KEY": "${{ secrets.LINEAR_API_KEY }}",
    "BUREAU_READ": "${{ vars.BUREAU_READ || 'off' }}",
    "BUREAU_READ_URL": "${{ vars.BUREAU_READ_URL }}",
    "BUREAU_READ_AUDIENCE": "${{ vars.BUREAU_READ_AUDIENCE }}",
    "BUREAU_PIPELINE_REF": "${{ inputs.pipeline_ref }}",
    "BUREAU_READ_CARD_MAX_AGE": 60,
    "GH_TOKEN": "${{ steps.qa.outputs.token }}",
    "HEAD_REF": "${{ github.event.pull_request.head.ref }}",
    "PR_URL": "${{ github.event.pull_request.html_url }}",
    "PR_BODY": "${{ github.event.pull_request.body }}",
    "PR_AUTHOR": "${{ github.event.pull_request.user.login }}",
    "BASE_REF": "${{ github.event.pull_request.base.ref }}",
    "DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
}

RECORDING_STUB = (
    "import json, os, sys\n"
    "with open(os.environ['CALL_LOG'], 'a', encoding='utf-8') as fh:\n"
    "    fh.write(json.dumps({'script': os.path.basename(sys.argv[0]),\n"
    "                         'args': sys.argv[1:]}) + '\\n')\n"
)

#: `linear_ops.py` in both roles: run as the CLI for the branch card's own
#: `card-done`, imported by `batch_cards.py` for the read and the close.
FAKE_LINEAR_OPS = '''
import json, os, re, sys


class LinearError(Exception):
    pass


class LinearRateLimited(LinearError):
    pass


def _log(args):
    with open(os.environ["CALL_LOG"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"script": "linear_ops.py", "args": args}) + "\\n")


def get_issue(identifier, *, fresh=False):
    cards = json.load(open(os.environ["CARD_FIXTURE"], encoding="utf-8"))
    return cards[identifier]


_PROOF_TITLE_RE = re.compile(r"^\\s*proof:", re.IGNORECASE)


class CardDone:
    moved_to, kept, closed = "Done", None, True


def cmd_card_done(identifier, pr_url):
    _log(["card-done", identifier, pr_url])
    return CardDone()


def cmd_comment(identifier, body):
    _log(["comment", identifier, body])


if __name__ == "__main__":
    _log(sys.argv[1:])
'''

#: A `gh` that answers the stage read for PORTICO off a fixture, records argv
#: and the token it ran with, and fails — as the real one does — on an empty
#: token.
GH_STUB = '''#!/usr/bin/env python3
import base64, json, os, sys
argv = sys.argv[1:]
with open(os.environ["GH_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"argv": argv, "token": os.environ.get("GH_TOKEN", "")}) + "\\n")
if not os.environ.get("GH_TOKEN"):
    sys.stderr.write("gh: To use GitHub CLI in a GitHub Actions workflow, set the GH_TOKEN environment variable.\\n")
    sys.exit(4)
repo = os.environ["STAGE_REPO"]
if argv[:2] == ["api", "repos/" + repo]:
    print("main")
elif len(argv) > 1 and argv[1].startswith("repos/" + repo + "/contents/"):
    text = open(os.environ["STAGE_FIXTURE"], encoding="utf-8").read()
    print(json.dumps({"content": base64.b64encode(text.encode()).decode()}))
else:
    sys.stderr.write("gh: Not Found (HTTP 404)\\n")
    sys.exit(1)
'''

STUB_MODULES = {
    "mid_epic.py": ("def is_epic(parent_title, has_children, shape=None):\n"
                    "    return '[epic]' in (parent_title or '').lower() or bool(has_children)\n"),
    "prose_blockers.py": "TERMINAL = ('Done', 'Canceled', 'Duplicate')\n",
}


class StepScenario:
    """The whole shipped `Card → Done` script, executed with `bash -e`: the
    pipeline's own `batch_cards.py` and `release_stage.py`, everything else
    stubbed."""

    def __init__(self, td: str, *, token: str = "qa-bot-installation-token",
                 stage: str = PRELAUNCH_JSON):
        self.dir = Path(td)
        scripts = self.dir / ".bureau-pipeline" / "scripts"
        scripts.mkdir(parents=True)
        config = self.dir / ".bureau-pipeline" / "config"
        config.mkdir()
        shutil.copy(ROOT / "config" / "repo-map.json", config / "repo-map.json")
        shutil.copy(ROOT / "config" / "lane-contract.json", config / "lane-contract.json")
        for name in ("batch_cards.py", "release_stage.py", "lane_contract.py"):
            shutil.copy(SCRIPTS / name, scripts / name)
        for name in ("dependabot_card.py", "stacked_landing.py"):
            (scripts / name).write_text(RECORDING_STUB, encoding="utf-8")
        (scripts / "linear_ops.py").write_text(FAKE_LINEAR_OPS, encoding="utf-8")
        for name, body in STUB_MODULES.items():
            (scripts / name).write_text(body, encoding="utf-8")
        bindir = self.dir / "bin"
        bindir.mkdir()
        gh = bindir / "gh"
        gh.write_text(GH_STUB, encoding="utf-8")
        gh.chmod(0o755)
        self.bindir = bindir
        self.token = token
        (self.dir / "stage.json").write_text(stage, encoding="utf-8")
        (self.dir / "cards.json").write_text(
            json.dumps(ordinary("DRE-101", "DRE-102", "DRE-103")), encoding="utf-8")
        self.log = self.dir / "calls.jsonl"
        self.gh_log = self.dir / "gh.jsonl"

    def run(self) -> subprocess.CompletedProcess:
        script = self.dir / "card-done.sh"
        script.write_text(done_step()["run"], encoding="utf-8")
        self.proc = subprocess.run(  # nosec B603 — fixed argv, test-local script
            ["bash", "-e", str(script)],
            cwd=self.dir, capture_output=True, text=True, timeout=120,
            env={
                "PATH": f"{self.bindir}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(self.dir),
                "GITHUB_REPOSITORY": REPO,
                "LINEAR_API_KEY": "test-key",
                "GH_TOKEN": self.token,
                "HEAD_REF": HEAD_REF,
                "PR_URL": PR_URL,
                "PR_BODY": BODY,
                "PR_AUTHOR": "agent-bureau-bot",
                "BASE_REF": "main",
                "DEFAULT_BRANCH": "main",
                "CALL_LOG": str(self.log),
                "GH_LOG": str(self.gh_log),
                "STAGE_REPO": REPO,
                "STAGE_FIXTURE": str(self.dir / "stage.json"),
                "CARD_FIXTURE": str(self.dir / "cards.json"),
            },
        )
        return self.proc

    @staticmethod
    def _rows(path: Path) -> list[dict]:
        if not path.exists():
            return []
        return [json.loads(ln) for ln in path.read_text().splitlines() if ln]

    @property
    def calls(self) -> list[dict]:
        return self._rows(self.log)

    @property
    def gh_calls(self) -> list[dict]:
        return self._rows(self.gh_log)

    @property
    def card_done(self) -> list[list[str]]:
        return [c["args"][1:] for c in self.calls
                if c["script"] == "linear_ops.py" and c["args"][:1] == ["card-done"]]


class TheBlockSitsInTheDoneStep(unittest.TestCase):
    def test_the_markers_are_after_card_done_and_before_the_stacked_landing(self):
        run = done_step()["run"]
        own = run.index('linear_ops.py card-done "$CARD" "$PR_URL"')
        self.assertLess(own, run.index(MARKER_OPEN))
        self.assertLess(run.index(MARKER_OPEN), run.index(MARKER_CLOSE))
        self.assertLess(run.index(MARKER_CLOSE), run.index(STACKED_OPEN))

    def test_the_block_runs_the_close_command(self):
        run = done_step()["run"]
        block = run[run.index(MARKER_OPEN):run.index(MARKER_CLOSE)]
        self.assertIn("batch_cards.py close", block)
        self.assertIn('--repo "$GITHUB_REPOSITORY"', block)
        self.assertIn('--card "$CARD"', block)
        self.assertIn('--pr-url "$PR_URL"', block)
        self.assertNotIn("PR_BODY", re.sub(r"#.*", "", block))

    def test_the_run_block_interpolates_nothing(self):
        self.assertNotIn("${{", done_step()["run"])

    def test_the_step_env_is_the_one_on_main(self):
        self.assertEqual(MAIN_ENV, done_step()["env"])


class TheStepClosesTheBatch(unittest.TestCase):
    def test_a_prelaunch_merge_closes_the_branch_card_then_the_batch(self):
        with tempfile.TemporaryDirectory() as td:
            scenario = StepScenario(td)
            proc = scenario.run()
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertEqual(
                [["DRE-100", PR_URL], ["DRE-101", PR_URL], ["DRE-102", PR_URL],
                 ["DRE-103", PR_URL]],
                scenario.card_done, proc.stdout)
            order = [c["script"] for c in scenario.calls]
            self.assertEqual("stacked_landing.py", order[-1], order)

    def test_the_stage_read_names_this_repository_with_the_step_token(self):
        with tempfile.TemporaryDirectory() as td:
            scenario = StepScenario(td)
            proc = scenario.run()
            self.assertEqual(0, proc.returncode, proc.stderr)
            calls = scenario.gh_calls
        self.assertTrue(calls, proc.stdout)
        for call in calls:
            self.assertEqual("qa-bot-installation-token", call["token"])
            self.assertTrue(call["argv"][1].startswith(f"repos/{REPO}"), call)

    def test_an_empty_token_closes_nothing_but_the_branch_card(self):
        with tempfile.TemporaryDirectory() as td:
            scenario = StepScenario(td, token="")
            proc = scenario.run()
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertEqual([["DRE-100", PR_URL]], scenario.card_done, proc.stdout)
            self.assertTrue(scenario.gh_calls)
            self.assertIn(f"batch-close: {REPO} is live — 3 named, 0 closed", proc.stdout)

    def test_a_live_repo_closes_nothing_but_the_branch_card(self):
        with tempfile.TemporaryDirectory() as td:
            scenario = StepScenario(td, stage=LIVE_JSON)
            proc = scenario.run()
            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertEqual([["DRE-100", PR_URL]], scenario.card_done, proc.stdout)


# --------------------------------------------------------------------------- #
# 7. the documents                                                             #
# --------------------------------------------------------------------------- #

class TheLineIsDocumented(unittest.TestCase):
    def _section(self, path: Path, heading: str) -> str:
        text = path.read_text(encoding="utf-8")
        start = text.index(heading)
        end = text.find("\n## ", start + len(heading))
        return text[start:end if end != -1 else None]

    def test_the_release_stage_standard_lists_it_under_what_prelaunch_changes(self):
        section = self._section(ROOT / "standards" / "release-stage.md",
                                "## What `prelaunch` changes")
        self.assertIn(f"`{batch_cards.OPENER}`", section)
        self.assertIn(str(batch_cards.MAX_CARDS), section)

    def test_the_docstring_claims_no_reader_that_does_not_exist(self):
        doc = batch_cards.__doc__
        self.assertNotIn("the groomer", doc)
        self.assertNotIn("the sweep and the standard import it", doc)


if __name__ == "__main__":
    unittest.main()
