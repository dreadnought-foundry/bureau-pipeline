"""A PROOF criterion outside the declared reach, or one reading an unblocked
operator step, is a send-back at the first critic (DRE-6606).

Every one of these was readable off the plan before the CEO approved it:

* DRE-6543 asked for repository variables the read token answers 403 to;
* DRE-6431 row 6 asked for every repo in `config/repo-map.json`, two of which
  sit in organizations the read token cannot reach;
* DRE-6042 asked the record to quote the sweep's `proof-release:` line on a
  ready release, a line the sweep did not print until DRE-6516;
* DRE-6543 rows 3 and 4 read agent-bureau's `BUREAU_DOCKER_RUNS_ON` as set
  while setting it was the open operator card DRE-6478, with no `blockedBy`
  between the two.

The criteria below are quoted from those cards as they were written, read off
Linear on 2026-10-11. DRE-6042's is replayed against a declaration fixture with
no `proof-release:` entry in `log_lines` — the state the card was written in —
and against today's declaration, which keeps the line, so both readings are
asserted.

Run: cd bureau-pipeline && python3 -m pytest tests/test_plan_proof_reach.py -v
"""

from __future__ import annotations

import copy
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(__file__), "..")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, os.path.abspath(SCRIPTS))

import linear_ops  # noqa: E402
import plan_critic  # noqa: E402
import plan_proof_reach as ppr  # noqa: E402
import plan_seam_gate  # noqa: E402
import proof_reach  # noqa: E402
import proof_record  # noqa: E402
import routing_verdict  # noqa: E402

#: DRE-6543's fourth row, as written on the card.
DRE_6543_VARIABLES = (
    "Live: portico `BUREAU_RUNS_ON` and `BUREAU_CI_RUNS_ON` read back "
    "`[\"runs-on/runner=4cpu-linux-arm64\"]` and agent-bureau "
    "`BUREAU_DOCKER_RUNS_ON` reads back `[\"runs-on/runner=2cpu-linux-x64\"]` "
    "after the deploy — each quoted with its PT read time.")

#: DRE-6431 row 6, as written on the card.
DRE_6431_ROW_6 = (
    "Live: for each repo in `config/repo-map.json`, the pipeline ref its "
    "reconcile stub runs (`main` or `stable`) and the bureau-pipeline commit "
    "that ref resolved to at the time of reading, and whether that commit "
    "carries DRE-6427's merge; for a repo whose commit does not yet carry it, "
    "the record names the Backlog operator cards in that repo the pass stamped "
    "and says the channel's next move carries the sweep change to them, so the "
    "CEO can see where the change has and has not arrived. Every repo is "
    "recorded; the row is met on the recording.")

#: DRE-6042's `proof-release:` row, as written on the card.
DRE_6042_RELEASE = (
    "The record quotes the sweep's `proof-release:` line for this card and the "
    "surfaces `.github/bureau/release.json` declared at the merged commit, and "
    "the release reading it records is the gate's own, not this card's "
    "expectation.")

#: The closing row every proof card carries.
CLOSING = "The CEO closes this card after reading the record."

#: DRE-6478 as the card's replay writes it: the token backticked in the title.
DRE_6478 = {
    "identifier": "DRE-6478",
    "title": ("OPERATOR: agent-bureau: set `BUREAU_DOCKER_RUNS_ON` in GitHub "
              "to the record's value"),
    "body": "Set the variable.",
    "labels": ["no-code"],
    "state": "Todo",
}

#: DRE-6478 as it stands on the board, read off Linear on 2026-10-11: the
#: token bare in the title, the `[OPERATOR]` prefix, the stamped marks.
DRE_6478_AS_FILED = {
    "identifier": "DRE-6478",
    "title": ("[OPERATOR] agent-bureau: set BUREAU_DOCKER_RUNS_ON in GitHub to "
              "the routing record's value, RunsOn 2cpu-linux-x64"),
    "body": "`gh variable list` shows `BUREAU_DOCKER_RUNS_ON`.",
    "labels": ["operator-step", "no-code", "agent:ops", "repo:agent-bureau"],
    "state": "Todo",
}

PROOF_LABELS = ["repo:agent-bureau", "agent:ops", "no-code"]


def body(*criteria: str, preamble: str = "") -> str:
    lines = [preamble or "What the proof run observes.", "",
             "## Acceptance criteria", ""]
    lines += [f"- [ ] {c}" for c in criteria]
    lines += ["", "**Blocked by:** DRE-1"]
    return "\n".join(lines)


def proof(ident: str, *criteria: str, blocked_by=(), state="Todo",
          preamble: str = "", title: str = "") -> dict:
    return {
        "identifier": ident,
        "title": title or f"PROOF: the thing {ident} proves",
        "body": body(*criteria, preamble=preamble),
        "labels": list(PROOF_LABELS),
        "blocked_by": list(blocked_by),
        "state": state,
    }


def card(ident: str, title: str, *, labels=(), state="Todo", text="",
         blocked_by=()) -> dict:
    return {"identifier": ident, "title": title, "body": text,
            "labels": list(labels), "blocked_by": list(blocked_by),
            "state": state}


def split(records):
    """`children-json` and `children-detail` as the two reads hand them over."""
    cards = [{"identifier": r["identifier"], "body": r["body"],
              "labels": r["labels"], "state": r["state"]} for r in records]
    detail = [{"identifier": r["identifier"], "title": r["title"],
               "body": r["body"], "labels": r["labels"],
               "blocked_by": r["blocked_by"]} for r in records]
    return cards, detail


def read(records, operator_cards=(), **kw):
    kw.setdefault("caller_slug", "agent-bureau")
    cards, detail = split(records)
    return ppr.findings(cards, detail, operator_cards, **kw)


def what(rid: str) -> str:
    return next(r for r in proof_reach.load()["readings"]
                if r["id"] == rid)["what"]


def without_release_line() -> dict:
    doc = proof_reach.load()
    doc["log_lines"] = [e for e in doc["log_lines"] if e["tag"] != "proof-release:"]
    return doc


def operator_lines(lines):
    return [l for l in lines if "reads the result of operator step" in l]


class TheSentences(unittest.TestCase):
    """The two sentences, pinned as the card writes them."""

    def test_the_reach_sentence(self):
        self.assertEqual(
            ppr.FINDING_REACH,
            "{proof}: criterion “{criterion}” asks for a reading the proof run "
            "cannot make — {what} ({why}); write it as what the run can "
            "observe, or drop it.")

    def test_the_operator_sentence(self):
        self.assertEqual(
            ppr.FINDING_OPERATOR,
            "{proof}: criterion “{criterion}” reads the result of operator step "
            "{operator} (“{title}”) and is not blocked by it — add the "
            "blockedBy relation, or reword the criterion.")


class TheReplays(unittest.TestCase):

    def test_dre_6543_the_variable_row(self):
        lines = read([proof("DRE-6543", DRE_6543_VARIABLES, CLOSING)]).lines
        self.assertEqual(1, len(lines), lines)
        self.assertTrue(lines[0].startswith("DRE-6543: criterion “"), lines[0])
        self.assertIn(f"“{proof_record._cut(DRE_6543_VARIABLES, 70)}”", lines[0])
        self.assertIn(what("repo-variable"), lines[0])
        self.assertTrue(lines[0].endswith("write it as what the run can observe, "
                                          "or drop it."), lines[0])

    def test_dre_6431_row_6(self):
        lines = read([proof("DRE-6431", DRE_6431_ROW_6, CLOSING)],
                     caller_slug="bureau-pipeline").lines
        self.assertEqual(1, len(lines), lines)
        self.assertIn(f"“{proof_record._cut(DRE_6431_ROW_6, 70)}”", lines[0])
        self.assertIn(what("other-organization"), lines[0])
        self.assertIn("atlas", lines[0])
        self.assertIn("deltasolv", lines[0])

    def test_dre_6042_against_the_declaration_it_was_written_under(self):
        lines = read([proof("DRE-6042", DRE_6042_RELEASE, CLOSING)],
                     doc=without_release_line()).lines
        self.assertEqual(1, len(lines), lines)
        self.assertIn(f"“{proof_record._cut(DRE_6042_RELEASE, 70)}”", lines[0])
        self.assertIn("the `proof-release:` line, which nothing keeps", lines[0])

    def test_dre_6042_against_todays_declaration_is_within_reach(self):
        # Kept since DRE-6516: the check must say so.
        self.assertEqual([], read([proof("DRE-6042", DRE_6042_RELEASE, CLOSING)]).lines)

    def test_dre_6543_and_dre_6478_from_the_operator_cards_file(self):
        criterion = ("Live: agent-bureau `BUREAU_DOCKER_RUNS_ON` reads back "
                     "`[\"runs-on/runner=2cpu-linux-x64\"]`, quoted.")
        lines = operator_lines(read([proof("DRE-6543", criterion)], [DRE_6478]).lines)
        self.assertEqual(1, len(lines), lines)
        self.assertEqual(lines[0], ppr.FINDING_OPERATOR.format(
            proof="DRE-6543", criterion=proof_record._cut(criterion, 70),
            operator="DRE-6478", title=DRE_6478["title"]))

    def test_dre_6478_in_blocked_by_clears_it(self):
        criterion = "Live: agent-bureau `BUREAU_DOCKER_RUNS_ON` reads back the value."
        lines = read([proof("DRE-6543", criterion, blocked_by=["DRE-6478"])],
                     [DRE_6478]).lines
        self.assertEqual([], operator_lines(lines))

    def test_dre_6478_as_filed_names_the_token_bare(self):
        criterion = "Live: agent-bureau `BUREAU_DOCKER_RUNS_ON` reads back the value."
        lines = operator_lines(read([proof("DRE-6543", criterion)],
                                    [DRE_6478_AS_FILED]).lines)
        self.assertEqual(1, len(lines), lines)
        self.assertIn("DRE-6478", lines[0])


class WhatAnOperatorCardIs(unittest.TestCase):

    CRITERION = "Live: `BUREAU_DOCKER_RUNS_ON` reads back the record's value."

    def one(self, records, operator_cards=()):
        return operator_lines(read(records, operator_cards).lines)

    def test_a_sibling_found_by_label(self):
        for label in ("no-code", "agent:ops", "needs-human", "operator-step"):
            sib = card("DRE-7001", "agent-bureau: set `BUREAU_DOCKER_RUNS_ON`",
                       labels=[label])
            got = self.one([sib, proof("DRE-7009", self.CRITERION)])
            self.assertEqual(1, len(got), (label, got))
            self.assertIn("DRE-7001", got[0])
            self.assertEqual([], self.one([sib, proof("DRE-7009", self.CRITERION,
                                                      blocked_by=["DRE-7001"])]))

    def test_a_sibling_found_by_the_operator_title_convention_alone(self):
        convention = next(c for c in routing_verdict.title_conventions()
                          if c["verdict"] == "OPERATOR")
        title = convention["example"] + " — set `BUREAU_DOCKER_RUNS_ON`"
        self.assertEqual("OPERATOR", routing_verdict.title_verdict(title))
        sib = card("DRE-7002", title, labels=["agent:devops"])
        got = self.one([sib, proof("DRE-7009", self.CRITERION)])
        self.assertEqual(1, len(got), got)
        self.assertIn("DRE-7002", got[0])
        self.assertEqual([], self.one([sib, proof("DRE-7009", self.CRITERION,
                                                  blocked_by=["DRE-7002"])]))

    def test_a_build_card_is_not_one(self):
        sib = card("DRE-7003", "agent-bureau: read `BUREAU_DOCKER_RUNS_ON`",
                   labels=["agent:devops"])
        self.assertEqual([], self.one([sib, proof("DRE-7009", self.CRITERION)]))

    def test_a_plain_word_in_backticks_is_not_a_token(self):
        # DRE-6431 row 6 backticks `main` and `stable`; an operator title that
        # backticks the same word is not the step the criterion reads.
        criterion = ("Live: for each repo, the pipeline ref its stub runs "
                     "(`main` or `stable`) is quoted, with `v4` and `repo-map.json`.")
        for word in ("stable", "main", "v4", "repo-map.json"):
            sib = card("DRE-7005", f"[OPERATOR] agent-bureau: pin the stub to `{word}`",
                       labels=["operator-step", "no-code"])
            self.assertEqual([], self.one([sib, proof("DRE-7009", criterion)]), word)
            self.assertEqual([], self.one([proof("DRE-7009", criterion)], [sib]), word)
        # A variable-style name in the same title still is.
        sib = card("DRE-7005", "[OPERATOR] agent-bureau: pin `stable` and set "
                   "`BUREAU_DOCKER_RUNS_ON`", labels=["operator-step", "no-code"])
        got = self.one([sib, proof("DRE-7009", criterion + " " + self.CRITERION)])
        self.assertEqual(1, len(got), got)
        self.assertIn("DRE-7005", got[0])

    def test_naming_the_id_is_the_same_as_sharing_the_token(self):
        sib = card("DRE-7004", "agent-bureau: rotate the key", labels=["no-code"])
        criterion = "Live: the key DRE-7004 rotated answers the probe."
        got = self.one([sib, proof("DRE-7009", criterion)])
        self.assertEqual(1, len(got), got)
        self.assertIn("DRE-7004", got[0])
        self.assertEqual([], self.one([sib, proof("DRE-7009", criterion,
                                                  blocked_by=["DRE-7004"])]))
        # A longer id is a different card.
        self.assertEqual([], self.one([sib, proof("DRE-7009",
                                                  "Live: DRE-70041 answers.")]))

    def test_a_cross_epic_card_in_the_file_and_a_sibling_behave_the_same(self):
        as_file = self.one([proof("DRE-7009", self.CRITERION)], [DRE_6478])
        sib = dict(DRE_6478, blocked_by=[])
        as_sibling = self.one([sib, proof("DRE-7009", self.CRITERION)])
        self.assertEqual(as_file, as_sibling)
        self.assertEqual(1, len(as_file))


class AProofIsNeverItsOwnOperatorCard(unittest.TestCase):

    RELEASE = "The record quotes the sweep's `proof-release:` line for this card."

    def test_its_own_body_carries_the_token(self):
        own = proof("DRE-7009", self.RELEASE,
                    preamble="The sweep prints `proof-release:` when it reads.")
        self.assertEqual([], read([own]).lines)

    def test_another_open_proof_in_the_file(self):
        other = {"identifier": "DRE-7100", "title": "PROOF: `proof-release:` printed",
                 "body": "`proof-release:`", "labels": ["no-code", "agent:ops"],
                 "state": "Todo"}
        self.assertEqual([], read([proof("DRE-7009", self.RELEASE)], [other]).lines)

    def test_a_sibling_proof(self):
        other = card("DRE-7101", "PROOF: `proof-release:` printed",
                     labels=["no-code", "agent:ops"], text="`proof-release:`")
        self.assertEqual([], read([other, proof("DRE-7009", self.RELEASE)]).lines)

    def test_a_done_operator_card(self):
        done = dict(DRE_6478, state="Done")
        criterion = "Live: `BUREAU_DOCKER_RUNS_ON` reads back the record's value."
        self.assertEqual([], operator_lines(
            read([proof("DRE-7009", criterion)], [done]).lines))
        for state in ("Canceled", "Duplicate"):
            self.assertEqual([], operator_lines(read(
                [proof("DRE-7009", criterion)], [dict(DRE_6478, state=state)]).lines))

    def test_a_token_only_in_the_operator_cards_body(self):
        op = card("DRE-7102", "agent-bureau: set the runner variable",
                  labels=["no-code"], text="Set `BUREAU_DOCKER_RUNS_ON`.")
        criterion = "Live: `BUREAU_DOCKER_RUNS_ON` reads back the record's value."
        self.assertEqual([], operator_lines(read([op, proof("DRE-7009", criterion)]).lines))


class WithinReach(unittest.TestCase):

    def test_github_runs_linear_comments_and_a_declared_local_page(self):
        p = proof("DRE-7200",
                  "Read through `gh api repos/dreadnought-foundry/agent-bureau/"
                  "actions/runs/<id>`, the run's status is `completed`.",
                  "The Linear card's comments carry the `🔬 proof-observed` receipt.",
                  "Local screen: the `board` page shows the card in Hand-work.",
                  CLOSING)
        got = read([p], local={"pages": {"board": "/"}})
        self.assertEqual([], got.lines)
        self.assertEqual(3, got.criteria)
        self.assertEqual(1, got.proofs)

    def test_an_undeclared_local_page_is_out_of_reach(self):
        p = proof("DRE-7201", "Local screen: the `settings` page shows the toggle.")
        self.assertEqual(1, len(read([p], local={"pages": {"board": "/"}}).lines))

    def test_a_delivered_proof_is_not_read(self):
        for state in ("Done", "Canceled", "Duplicate"):
            p = proof("DRE-7202", DRE_6543_VARIABLES, state=state)
            got = read([p])
            self.assertEqual([], got.lines, state)
            self.assertEqual(0, got.proofs, state)

    def test_a_closing_row_is_skipped(self):
        row = "The CEO closes this card after reading the record, through `make db-read`."
        self.assertTrue(proof_record.is_closing_row(row))
        self.assertTrue(proof_reach.out_of_reach(row, caller_slug="agent-bureau"))
        got = read([proof("DRE-7203", row)])
        self.assertEqual([], got.lines)
        self.assertEqual(0, got.criteria)

    def test_only_the_acceptance_section_is_read(self):
        p = proof("DRE-7204", "The Linear card's comments carry the receipt.",
                  preamble="- [ ] Read `make db-read` (a note, not a criterion).")
        self.assertEqual([], read([p]).lines)

    def test_a_non_proof_card_is_not_read(self):
        c = card("DRE-7205", "agent-bureau: the variable",
                 labels=["agent:devops"], text=body(DRE_6543_VARIABLES))
        self.assertEqual([], read([c]).lines)


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

class _Cli(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def path(self, name: str) -> str:
        return os.path.join(self.tmp, name)

    def write(self, name: str, value) -> str:
        with open(self.path(name), "w", encoding="utf-8") as fh:
            fh.write(value if isinstance(value, str) else json.dumps(value))
        return self.path(name)

    def text(self, name: str) -> str:
        with open(self.path(name), encoding="utf-8") as fh:
            return fh.read()

    def run_findings(self, records, *extra, operator_cards=None):
        cards, detail = split(records)
        argv = ["findings", "--detail-file", self.write("detail.json", detail),
                "--caller", "agent-bureau",
                "--proof-local", self.path("no-such-proof-local.json")]
        if operator_cards is not None:
            argv += ["--operator-cards-file", self.write("ops.json", operator_cards)]
        argv += list(extra)
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(cards))), \
                mock.patch.object(sys, "stdout", out):
            code = ppr.main(argv)
        return code, out.getvalue()


class TheFindingsCommand(_Cli):

    def test_it_appends_to_the_seam_file_and_the_gate_lists_both(self):
        seam = ("DRE-3215: wait on observing DRE-3166 live — that is a child "
                "epic under this one, not a later step.")
        structural = self.write("structural.txt", seam + "\n")
        code, out = self.run_findings([proof("DRE-6543", DRE_6543_VARIABLES)],
                                      "--structural-file", structural)
        self.assertEqual(0, code)
        lines = [l for l in self.text("structural.txt").splitlines() if l]
        self.assertEqual(2, len(lines), lines)
        self.assertEqual(seam, lines[0])
        self.assertTrue(lines[1].startswith("DRE-6543: criterion"), lines[1])
        self.assertIn(lines[1], out)

        result = self.write("result.md", plan_critic.result_line(plan_critic.PASS) + "\n")
        with mock.patch.object(sys, "stdout", io.StringIO()):
            self.assertEqual(0, plan_seam_gate.main(
                ["gate", "--result-file", result, "--structural-file", structural]))
        rewritten = self.text("result.md")
        verdict, _ = plan_critic.read_result(rewritten)
        self.assertEqual(plan_critic.SEND_BACK, verdict)
        found = plan_critic.all_findings(rewritten)
        self.assertEqual(2, len(found), found)
        self.assertTrue(found[0].endswith(seam), found)
        self.assertTrue(found[1].startswith("DRE-6543: criterion"), found)
        self.assertIn(lines[1], rewritten)

    def test_an_empty_structural_file_stays_empty(self):
        structural = self.write("structural.txt", "")
        code, out = self.run_findings([proof("DRE-7300", "The Linear card's comments "
                                             "carry the receipt.", CLOSING)],
                                      "--structural-file", structural)
        self.assertEqual(0, code)
        self.assertEqual("", self.text("structural.txt"))
        self.assertIn("no criterion out of reach — 1 criteria read on 1 proof card(s)", out)

    def test_it_never_creates_a_structural_file_with_nothing_to_say(self):
        self.run_findings([proof("DRE-7301", "The receipt is on the card.")],
                          "--structural-file", self.path("absent.txt"))
        self.assertFalse(os.path.exists(self.path("absent.txt")))

    def test_it_appends_a_block_to_an_existing_note(self):
        note = self.write("note.md", "Mechanical findings\n")
        self.run_findings([proof("DRE-6543", DRE_6543_VARIABLES)], "--note-file", note)
        text = self.text("note.md")
        self.assertTrue(text.startswith("Mechanical findings\n"), text)
        self.assertIn(ppr.NOTE_HEADING, text)
        self.assertIn("- DRE-6543: criterion", text)

    def test_it_never_creates_a_note(self):
        self.run_findings([proof("DRE-6543", DRE_6543_VARIABLES)],
                          "--note-file", self.path("never.md"))
        self.assertFalse(os.path.exists(self.path("never.md")))

    def test_the_operator_cards_file_is_read(self):
        criterion = "Live: `BUREAU_DOCKER_RUNS_ON` reads back the record's value."
        code, out = self.run_findings([proof("DRE-6543", criterion)],
                                      operator_cards=[DRE_6478])
        self.assertEqual(0, code)
        self.assertIn("operator step DRE-6478", out)

    def test_an_unreadable_input_exits_zero(self):
        argv = ["findings", "--detail-file", self.path("missing.json"),
                "--operator-cards-file", self.write("ops.json", "not json"),
                "--caller", "no-such-repo"]
        with mock.patch.object(sys, "stdin", io.StringIO("nope")), \
                mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            self.assertEqual(0, ppr.main(argv))

    def test_an_unknown_caller_is_said_and_the_operator_rule_still_runs(self):
        cards, detail = split([proof("DRE-6543", DRE_6543_VARIABLES)])
        argv = ["findings", "--detail-file", self.write("detail.json", detail),
                "--operator-cards-file", self.write("ops.json", [DRE_6478]),
                "--caller", "no-such-repo"]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(cards))), \
                mock.patch.object(sys, "stdout", out), \
                mock.patch.object(sys, "stderr", err):
            self.assertEqual(0, ppr.main(argv))
        self.assertIn("no-such-repo", err.getvalue())
        self.assertIn("operator step DRE-6478", out.getvalue())

    def test_the_proof_local_file_is_read_from_the_checkout(self):
        local = self.write("proof-local.json", {"pages": {"board": "/"}})
        cards, detail = split([proof("DRE-7302", "Local screen: the `board` page "
                                     "shows the card.")])
        argv = ["findings", "--detail-file", self.write("detail.json", detail),
                "--caller", "agent-bureau", "--proof-local", local]
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(cards))), \
                mock.patch.object(sys, "stdout", out):
            ppr.main(argv)
        self.assertIn("no criterion out of reach", out.getvalue())


def _node(ident, title, labels, state="Todo", description="", children=0):
    return {"identifier": ident, "title": title, "description": description,
            "labels": {"nodes": [{"name": l} for l in labels]},
            "state": {"name": state},
            "children": {"nodes": [{"id": f"c{i}"} for i in range(children)]}}


class TheOperatorCardsCommand(_Cli):

    def answer(self, nodes):
        calls = []

        def gql(query, variables=None):
            calls.append((query, variables))
            return {"issues": {"nodes": copy.deepcopy(nodes),
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        return calls, gql

    def test_it_writes_the_operator_cards_and_drops_a_proof(self):
        calls, gql = self.answer([
            _node("DRE-6478", DRE_6478["title"], ["no-code"], description="body"),
            _node("DRE-7400", "[OPERATOR] portico: cut the key", ["operator-step"]),
            _node("DRE-7401", "PROOF: the key was cut", ["no-code", "agent:ops"]),
        ])
        out = self.path("ops.json")
        with mock.patch.object(linear_ops, "gql", gql), \
                mock.patch.object(sys, "stdout", io.StringIO()):
            self.assertEqual(0, ppr.main(["operator-cards", "--out", out]))
        written = json.loads(self.text("ops.json"))
        self.assertEqual(["DRE-6478", "DRE-7400"], [r["identifier"] for r in written])
        self.assertEqual({"identifier", "title", "body", "labels", "state"},
                         set(written[0]))
        self.assertEqual(["no-code"], written[0]["labels"])
        self.assertEqual("body", written[0]["body"])
        self.assertEqual("Todo", written[0]["state"])
        self.assertTrue(calls)

    def test_it_asks_for_every_operator_label_and_open_cards_only(self):
        calls, gql = self.answer([])
        with mock.patch.object(linear_ops, "gql", gql), \
                mock.patch.object(sys, "stdout", io.StringIO()):
            ppr.main(["operator-cards", "--out", self.path("ops.json")])
        asked = set()
        for query, variables in calls:
            asked |= set((variables or {}).get("labels") or [])
        mapped = {l for l, v in routing_verdict.label_map().items() if v == "OPERATOR"}
        self.assertEqual(mapped | {"needs-human", "operator-step"}, asked)
        self.assertIn("completed", calls[0][0])
        self.assertIn("canceled", calls[0][0])

    def test_a_closed_card_and_an_epic_are_dropped(self):
        calls, gql = self.answer([
            _node("DRE-7402", "[OPERATOR] set it", ["operator-step"], state="Done"),
            _node("DRE-7403", "[EPIC] the parked epic", ["needs-human"], children=2),
            _node("DRE-7404", "[OPERATOR] set the other", ["operator-step"]),
        ])
        with mock.patch.object(linear_ops, "gql", gql), \
                mock.patch.object(sys, "stdout", io.StringIO()):
            ppr.main(["operator-cards", "--out", self.path("ops.json")])
        self.assertEqual(["DRE-7404"],
                         [r["identifier"] for r in json.loads(self.text("ops.json"))])

    def test_a_failed_read_writes_an_empty_list_and_exits_zero(self):
        def gql(query, variables=None):
            raise linear_ops.LinearError("boom")
        err = io.StringIO()
        with mock.patch.object(linear_ops, "gql", gql), \
                mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", err):
            self.assertEqual(0, ppr.main(["operator-cards", "--out",
                                          self.path("ops.json")]))
        self.assertEqual([], json.loads(self.text("ops.json")))
        self.assertIn("boom", err.getvalue())


# --------------------------------------------------------------------------- #
# the sandbox press sent to a person (DRE-7779)                                #
# --------------------------------------------------------------------------- #

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "sandbox-press-proof-card.json")
CARD_QUALITY = os.path.join(ROOT, "standards", "card-quality.md")
SANDBOX_LIST = "The sandbox presses, the one list (DRE-7772):"
_LIST_BULLET = re.compile(r"^- `([^`]+)`")
#: The twenty Initiatives presses DRE-8305 added to agent-bureau's
#: `SANDBOX_PRESS_MUTATIONS`, in its order: each operation, its plain words as
#: the standard's bullet gives them, and the same press in the past and -ing.
INITIATIVES_PRESSES = (
    ("startInitiativeDraft", "start an initiative draft", "started an initiative draft",
     "starting an initiative draft"),
    ("saveInitiativeDraft", "save an initiative draft", "saved an initiative draft",
     "saving an initiative draft"),
    ("discardInitiativeDraft", "discard an initiative draft",
     "discarded an initiative draft", "discarding an initiative draft"),
    ("sendToPlanning", "send a card to Planning", "sent a card to Planning",
     "sending a card to Planning"),
    ("setCardRepo", "set a card's repo", "sets a card's repo", "setting a card's repo"),
    ("buildCardByHand", "build a card by hand", "built a card by hand",
     "building a card by hand"),
    ("cancelCard", "cancel a card", "canceled a card", "canceling a card"),
    ("undoCancel", "undo a cancel", "undid a cancel", "undoing a cancel"),
    ("markCardChecked", "mark a card checked", "marked a card checked",
     "marking a card checked"),
    ("remindCard", "send a reminder on a card", "sent a reminder on a card",
     "sending a reminder on a card"),
    ("answerCard", "answer a card", "answered a card", "answering a card"),
    ("commentOnCard", "comment on a card", "commented on a card", "commenting on a card"),
    ("writeEpicCards", "write an epic's cards", "wrote an epic's cards",
     "writing an epic's cards"),
    ("cancelEpic", "cancel an epic", "canceled an epic", "canceling an epic"),
    ("answerPlanner", "answer the planner", "answered the planner", "answering the planner"),
    ("addInitiativeContext", "add context to an initiative", "added context to an initiative",
     "adding context to an initiative"),
    ("deleteInitiativeContext", "delete an initiative's context",
     "deleted an initiative's context", "deleting an initiative's context"),
    ("addInitiativeFile", "add a file to an initiative", "added a file to an initiative",
     "adding a file to an initiative"),
    ("updateInitiativeFile", "update an initiative's file", "updated an initiative's file",
     "updating an initiative's file"),
    ("deleteInitiativeFile", "delete an initiative's file", "deleted an initiative's file",
     "deleting an initiative's file"),
)
#: The eight loop presses DRE-8727 added for the Loops 1 epic (DRE-8698), after
#: the Initiatives twenty, in agent-bureau's order: each operation, its plain
#: words as the standard's bullet gives them, and the press as a criterion
#: writes it in the present, past and -ing.
LOOP_PRESSES = (
    ("recordLoop", "record a loop", "the run records a loop", "the run recorded a loop",
     "recording a loop"),
    ("answerLoop", "answer a loop", "the run answers a loop", "the run answered a loop",
     "answering a loop"),
    ("trackThis", "track an ask as a loop", "the run tracks an ask as a loop",
     "the run tracked an ask as a loop", "tracking an ask as a loop"),
    ("moveLoop", "move a loop to Later or Focus", "the run moves a loop to Later",
     "the run moved a loop to Focus", "moving a loop to Later"),
    ("snoozeLoop", "snooze a loop", "the run snoozes a loop", "the run snoozed a loop",
     "snoozing a loop"),
    ("nudgeLoop", "nudge a loop", "the run nudges a loop", "the run nudged a loop",
     "nudging a loop"),
    ("closeLoop", "close a loop with an ending", "the run closes a loop with an ending",
     "the run closed a loop", "closing a loop with an ending"),
    ("markNotALoop", "mark a loop not a loop", "the run marks a loop not a loop",
     "the run marked a loop as not a loop", "marking a loop not a loop"),
)
#: The eight KPI presses DRE-8937 added for the Loops 2 epic (DRE-8699), after
#: the loop eight, in agent-bureau's order: each operation, its plain words as
#: the standard's bullet gives them, and the press as a criterion writes it in
#: the present, past and -ing.
KPI_PRESSES = (
    ("reviseKpi", "revise a KPI", "the run revises a KPI", "the run revised a KPI",
     "revising a KPI"),
    ("closeKpi", "close a KPI at its goal", "the run closes a KPI at its goal",
     "the run closed a KPI", "closing a KPI at its goal"),
    ("retireKpi", "retire a KPI", "the run retires a KPI", "the run retired a KPI",
     "retiring a KPI"),
    ("moveKpi", "move a KPI to Later or Focus", "the run moves a KPI to Later",
     "the run moved a KPI to Focus", "moving a KPI to Later"),
    ("linkKpiLoop", "link a KPI and a loop", "the run links a KPI and a loop",
     "the run linked a KPI to a loop", "linking a KPI and a loop"),
    ("unlinkKpiLoop", "unlink a KPI and a loop", "the run unlinks a KPI and a loop",
     "the run unlinked a KPI from a loop", "unlinking a KPI and a loop"),
    ("proposeKpi", "propose a KPI from plain words",
     "the run proposes a KPI from plain words", "the run proposed a KPI",
     "proposing a KPI from plain words"),
    ("confirmKpi", "confirm a proposed KPI", "the run confirms a proposed KPI",
     "the run confirmed the proposed KPI", "confirming a proposed KPI"),
)
#: The three loop presses DRE-9034 added for the Loops 3 epic (DRE-8700), after
#: the KPI eight, in agent-bureau's order: each operation, its plain words as
#: the standard's bullet gives them, and the press as a criterion writes it in
#: the present, past and -ing.
LOOP_ASK_PRESSES = (
    ("followUpLoop", "send a follow-up on a loop", "the run sends a follow-up on the loop",
     "the run sent a follow-up on a loop", "sending a follow-up on a loop"),
    ("askLoopStatus", "ask a loop for a status", "the run asks a loop for a status",
     "the run asked the loop for a status", "asking a loop for a status"),
    ("askLoopAgain", "ask a gone-quiet loop again", "the run asks a gone-quiet loop again",
     "the run asked the gone-quiet loop again", "asking a gone-quiet loop again"),
)
#: The one press DRE-9044 added for the Loops 4 epic (DRE-8701), after the
#: three asks: its operation, its plain words as the standard's bullet gives
#: them, and the press as a criterion writes it in the present, past and -ing.
THOUGHT_PRESSES = (
    ("saveThought", "save a thought for later", "the run saves a thought for later on Later",
     "the run saved a thought for later", "saving a thought for later"),
)
#: The one press DRE-9077 added for the KPI page epic (DRE-8702), after the
#: saved thought: its operation, its plain words as the standard's bullet gives
#: them, and the press as a criterion writes it in the present, past and -ing.
KPI_WHY_PRESSES = (
    ("askKpiWhy", "ask why a KPI moved", "the run asks why a KPI moved",
     "the run asked why the KPI moved", "asking why a KPI moved"),
)
#: The one press DRE-10254 added for the Initiatives-by-project epic
#: (DRE-10250), the Initiatives page's Set project, after `askKpiWhy`: its
#: operation, its plain words as the standard's bullet gives them, and the
#: press as a criterion writes it in the present, past and -ing.
INITIATIVE_PRODUCT_PRESSES = (
    ("setInitiativeProduct", "set an initiative's project",
     "the run sets the initiative's project", "the run set project on the initiative",
     "setting an initiative's project"),
)
#: The one press DRE-9221 added to this copy, DRE-8032's Desk Stop, after the
#: two Desk presses: its operation, its plain words as the standard's bullet
#: gives them, and the press as a criterion writes it in the present, past and
#: -ing.
STOP_DESK_TURN_PRESSES = (
    ("stopDeskTurn", "stop a Desk turn", "the run stops a Desk turn",
     "the run stopped the Desk turn", "stopping a Desk turn"),
)


def fixture(*, labels=None) -> dict:
    with open(FIXTURE, encoding="utf-8") as fh:
        rec = json.load(fh)
    if labels is not None:
        rec["labels"] = list(labels)
    return rec


def fixture_criteria() -> list[str]:
    """The fixture's seven criteria, numbered 1 to 7 as the card numbers them."""
    return ppr.criteria(fixture()["body"])


def sandbox_lines(lines):
    return [l for l in lines if "sends a press on the sandbox project to a person" in l]


def reach_lines(lines):
    return [l for l in lines if "asks for a reading the proof run cannot make" in l]


def sandbox_line(n: int) -> str:
    """The finding the fixture's criterion `n` gives."""
    return ppr.FINDING_SANDBOX_PRESS.format(
        proof=fixture()["identifier"],
        criterion=proof_record._cut(fixture_criteria()[n - 1], ppr.CUT))


def press_lines(lines):
    return [l for l in lines if "waits on the operator's press" in l]


def press_line(n: int) -> str:
    """The operator's-press finding the fixture's criterion `n` gives (DRE-7950)."""
    return ppr.FINDING_PERSON_PRESS.format(
        proof=fixture()["identifier"],
        criterion=proof_record._cut(fixture_criteria()[n - 1], ppr.CUT))


def listed_operations(text: str) -> list[str]:
    """The backticked operations of the bullets after the list's line."""
    lines = text.splitlines()
    start = lines.index(SANDBOX_LIST) + 1
    out = []
    for line in lines[start:]:
        found = _LIST_BULLET.match(line)
        if not found:
            break
        out.append(found.group(1))
    return out


def copy_differs(listed: list[str]) -> str:
    """Empty when `SANDBOX_PRESSES` copies the list, else the operation that differs."""
    ours = [op for op, _ in ppr.SANDBOX_PRESSES]
    for i in range(max(len(ours), len(listed))):
        mine = ours[i] if i < len(ours) else None
        theirs = listed[i] if i < len(listed) else None
        if mine != theirs:
            return (f"bullet {i + 1}: the standard lists {theirs!r} and "
                    f"`SANDBOX_PRESSES` carries {mine!r}")
    return ""


class TheSandboxPressSentence(unittest.TestCase):

    def test_the_sentence(self):
        self.assertEqual(
            ppr.FINDING_SANDBOX_PRESS,
            "{proof}: criterion “{criterion}” sends a press on the sandbox project "
            "to a person — write it as a `Sandbox press:` step the proof run makes "
            "as the console proof-reader, or drop it.")

    def test_the_names(self):
        self.assertEqual(("agent-bureau-demo", "Agent Bureau Sandbox",
                          "the sandbox project", "the sandbox"), ppr.SANDBOX_NAMES)


class TheListIsCopied(unittest.TestCase):

    def standard(self) -> str:
        with open(CARD_QUALITY, encoding="utf-8") as fh:
            return fh.read()

    def test_the_operations_are_the_standards_bullets_in_order(self):
        listed = listed_operations(self.standard())
        self.assertEqual(45, len(listed), listed)
        self.assertEqual("", copy_differs(listed))

    def test_a_changed_bullet_is_named(self):
        changed = self.standard().replace("- `closeLoop` —", "- `endLoop` —", 1)
        said = copy_differs(listed_operations(changed))
        self.assertIn("endLoop", said)
        self.assertIn("closeLoop", said)

    def test_each_pattern_compiles_and_names_its_own_fixture_press(self):
        crit = fixture_criteria()
        own = {"recordLoop": crit[1], "answerDeskPermission": crit[2],
               "closeLoop": crit[3], "moveLoop": crit[4]}
        for op, pattern in ppr.SANDBOX_PRESSES:
            compiled = re.compile(pattern, re.IGNORECASE)
            for n, text in enumerate(crit, 1):
                hit = compiled.search(text) is not None
                if op == "recordLoop" and n == 2:
                    # Criterion 2 carries the operation itself, not the words.
                    continue
                self.assertEqual(own.get(op) == text, hit, (op, n, text))
        self.assertEqual(["recordLoop"], ppr.sandbox_presses(crit[1]))
        self.assertEqual(["answerDeskPermission"], ppr.sandbox_presses(crit[2]))
        self.assertEqual(["closeLoop"], ppr.sandbox_presses(crit[3]))
        self.assertEqual(["moveLoop"], ppr.sandbox_presses(crit[4]))
        self.assertEqual([], ppr.sandbox_presses(crit[5]))
        self.assertEqual([], ppr.sandbox_presses(crit[6]))

    def test_the_two_presses_the_fixture_does_not_use(self):
        self.assertEqual(["snoozeLoop"], ppr.sandbox_presses(
            "waiting for the operator's press: on the sandbox, snooze the fixture loop"))
        self.assertEqual(["sendProjectAgentMessage"], ppr.sandbox_presses(
            "waiting for the operator's press: on the sandbox, send a Desk message"))
        self.assertEqual(["sendProjectAgentMessage"], ppr.sandbox_presses(
            "waiting for the operator's press: on the sandbox, open a conversation"))

    def test_the_initiatives_presses_name_only_themselves(self):
        """DRE-8305's twenty: each press's plain words, in the present, past
        and -ing forms, and its operation name only that press."""
        for op, words, past, ing in INITIATIVES_PRESSES:
            for text in (words, past, ing, op):
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_the_initiatives_presses_follow_the_three_in_order(self):
        """DRE-8305's twenty, after the two Desk presses DRE-9201 left first
        and the Desk Stop DRE-9221 put after them."""
        ours = [op for op, _ in ppr.SANDBOX_PRESSES]
        self.assertEqual(["sendProjectAgentMessage", "answerDeskPermission", "stopDeskTurn"],
                         ours[:3])
        self.assertEqual([op for op, *_ in INITIATIVES_PRESSES], ours[3:23])

    def test_the_loop_presses_follow_the_initiatives_in_order(self):
        """DRE-8727: the eight loop presses, after `deleteInitiativeFile`."""
        ours = [op for op, _ in ppr.SANDBOX_PRESSES]
        self.assertEqual(["recordLoop", "answerLoop", "trackThis", "moveLoop", "snoozeLoop",
                          "nudgeLoop", "closeLoop", "markNotALoop"], ours[23:31])
        self.assertEqual([op for op, *_ in LOOP_PRESSES], ours[23:31])

    def test_the_loop_presses_name_only_themselves(self):
        """DRE-8727: each loop press's plain words, in a criterion and in its
        forms, and its operation name only that press."""
        for op, words, present, past, ing in LOOP_PRESSES:
            for text in (words, present, past, ing, op,
                         f"Sandbox press: on agent-bureau-demo, {present}"):
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_no_existing_pattern_matches_a_loop_press(self):
        """DRE-8727: none of the twenty-three earlier patterns reads a loop
        press's words, and each loop pattern reads its own."""
        for op, *texts in LOOP_PRESSES:
            for text in texts:
                for other, pattern in ppr.SANDBOX_PRESSES:
                    with self.subTest(op=op, text=text, pattern=other):
                        self.assertEqual(other == op,
                                         re.search(pattern, text, re.IGNORECASE) is not None)

    def test_a_task_press_is_no_sandbox_press(self):
        """DRE-9201: the four task presses left the list when DRE-8704 retired
        Tasks under Loops, so a criterion that makes, snoozes, marks done or
        files a task names no press, and `snoozeLoop` does not take a task's
        snooze. A loop criterion still names its own press."""
        for op in ("createTask", "snoozeTask", "markTaskDone", "makeTaskCard"):
            with self.subTest(op=op):
                self.assertNotIn(op, [o for o, _ in ppr.SANDBOX_PRESSES])
        for text in ("Sandbox press: on agent-bureau-demo, the run makes one task titled "
                     "`SANDBOX FIXTURE (proof DRE-9201)`",
                     "the run makes a task", "the run snoozes a task",
                     "snooze the fixture task", "mark the fixture task done",
                     "file the task's card into Intake", "createTask", "snoozeTask",
                     "markTaskDone", "makeTaskCard"):
            with self.subTest(text=text):
                self.assertEqual([], ppr.sandbox_presses(text))
        self.assertEqual(["recordLoop"], ppr.sandbox_presses(
            "Sandbox press: on agent-bureau-demo, the run records one loop titled "
            "`SANDBOX FIXTURE (proof DRE-9201)` (`recordLoop`)"))

    def test_the_kpi_presses_follow_the_loops_in_order(self):
        """DRE-8937: the eight KPI presses, after `markNotALoop`."""
        ours = [op for op, _ in ppr.SANDBOX_PRESSES]
        self.assertEqual(["reviseKpi", "closeKpi", "retireKpi", "moveKpi", "linkKpiLoop",
                          "unlinkKpiLoop", "proposeKpi", "confirmKpi"], ours[31:39])
        self.assertEqual([op for op, *_ in KPI_PRESSES], ours[31:39])

    def test_the_kpi_presses_name_only_themselves(self):
        """DRE-8937: each KPI press's plain words, in a criterion and in its
        forms, and its operation name only that press."""
        for op, words, present, past, ing in KPI_PRESSES:
            for text in (words, present, past, ing, op,
                         f"Sandbox press: on agent-bureau-demo, {present}"):
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_no_existing_pattern_matches_a_kpi_press(self):
        """DRE-8937: none of the thirty-one earlier patterns reads a KPI
        press's words, and each KPI pattern reads its own."""
        for op, *texts in KPI_PRESSES:
            for text in texts:
                for other, pattern in ppr.SANDBOX_PRESSES:
                    with self.subTest(op=op, text=text, pattern=other):
                        self.assertEqual(other == op,
                                         re.search(pattern, text, re.IGNORECASE) is not None)

    def test_a_loop_press_still_names_only_the_loop_press(self):
        """DRE-8937: `closeKpi` and `moveKpi` do not take a `closeLoop` or a
        `moveLoop` criterion, and the link presses not a loop's."""
        for op, texts in (
                ("closeLoop", ("the run closes a loop with an ending", "the run closed a loop",
                               "closeLoop", "Sandbox press: on agent-bureau-demo, the run "
                               "closes a loop with an ending")),
                ("moveLoop", ("the run moves a loop to Later", "the run moved a loop to Focus",
                              "moveLoop", "Sandbox press: on agent-bureau-demo, the run "
                              "moves a loop to Later"))):
            for text in texts:
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_the_loop_ask_presses_follow_the_kpis_in_order(self):
        """DRE-9034: the three loop presses, after `confirmKpi`."""
        ours = [op for op, _ in ppr.SANDBOX_PRESSES]
        self.assertEqual(["followUpLoop", "askLoopStatus", "askLoopAgain"], ours[39:42])
        self.assertEqual([op for op, *_ in LOOP_ASK_PRESSES], ours[39:42])

    def test_the_loop_ask_presses_name_only_themselves(self):
        """DRE-9034: each press's plain words, in a criterion and in its forms,
        and its operation name only that press."""
        for op, words, present, past, ing in LOOP_ASK_PRESSES:
            for text in (words, present, past, ing, op,
                         f"Sandbox press: on agent-bureau-demo, {present}"):
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_no_existing_pattern_matches_a_loop_ask_press(self):
        """DRE-9034: none of the thirty-nine earlier patterns reads one of the
        three presses' words, and each of the three reads only its own."""
        for op, *texts in LOOP_ASK_PRESSES:
            for text in texts:
                for other, pattern in ppr.SANDBOX_PRESSES:
                    with self.subTest(op=op, text=text, pattern=other):
                        self.assertEqual(other == op,
                                         re.search(pattern, text, re.IGNORECASE) is not None)

    def test_a_nudge_is_not_an_ask(self):
        """DRE-9034: `nudgeLoop` does not take an `askLoopStatus` criterion, and
        a nudge still names only `nudgeLoop`."""
        nudge = dict(ppr.SANDBOX_PRESSES)["nudgeLoop"]
        for text in ("ask a loop for a status", "the run asks a loop for a status"):
            with self.subTest(text=text):
                self.assertIsNone(re.search(nudge, text, re.IGNORECASE))
        for text in ("the run nudges a loop", "nudgeLoop"):
            with self.subTest(text=text):
                self.assertEqual(["nudgeLoop"], ppr.sandbox_presses(text))

    def test_save_thought_follows_the_asks(self):
        """DRE-9044: `saveThought`, after `askLoopAgain`."""
        ours = [op for op, _ in ppr.SANDBOX_PRESSES]
        self.assertEqual(["saveThought"], ours[42:43])
        self.assertEqual([op for op, *_ in THOUGHT_PRESSES], ours[42:43])

    def test_save_thought_names_only_itself(self):
        """DRE-9044: the press's plain words, in a criterion and in its forms,
        and its operation name only `saveThought`."""
        for op, words, present, past, ing in THOUGHT_PRESSES:
            for text in (words, present, past, ing, op,
                         f"Sandbox press: on agent-bureau-demo, {present}"):
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_no_existing_pattern_matches_save_thought(self):
        """DRE-9044: none of the forty-two earlier patterns reads the press's
        words, and its own pattern reads them."""
        for op, *texts in THOUGHT_PRESSES:
            for text in texts:
                for other, pattern in ppr.SANDBOX_PRESSES:
                    with self.subTest(op=op, text=text, pattern=other):
                        self.assertEqual(other == op,
                                         re.search(pattern, text, re.IGNORECASE) is not None)

    def test_a_thought_is_not_an_initiative_draft(self):
        """DRE-9044: `saveInitiativeDraft` does not take a `saveThought`
        criterion, and saving a draft still names only `saveInitiativeDraft`."""
        draft = dict(ppr.SANDBOX_PRESSES)["saveInitiativeDraft"]
        for text in ("save a thought for later", "the run saves a thought for later on Later"):
            with self.subTest(text=text):
                self.assertIsNone(re.search(draft, text, re.IGNORECASE))
        for text in ("the run saves an initiative draft", "saveInitiativeDraft"):
            with self.subTest(text=text):
                self.assertEqual(["saveInitiativeDraft"], ppr.sandbox_presses(text))

    def test_ask_kpi_why_follows_save_thought(self):
        """DRE-9077: `askKpiWhy`, after `saveThought`."""
        ours = [op for op, _ in ppr.SANDBOX_PRESSES]
        self.assertEqual(["askKpiWhy"], ours[43:44])
        self.assertEqual([op for op, *_ in KPI_WHY_PRESSES], ours[43:44])

    def test_ask_kpi_why_names_only_itself(self):
        """DRE-9077: the press's plain words, in a criterion and in its forms,
        and its operation name only `askKpiWhy`."""
        for op, words, present, past, ing in KPI_WHY_PRESSES:
            for text in (words, present, past, ing, op,
                         f"Sandbox press: on agent-bureau-demo, {present}"):
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_no_existing_pattern_matches_ask_kpi_why(self):
        """DRE-9077: none of the forty-three earlier patterns reads the press's
        words, and its own pattern reads them."""
        for op, *texts in KPI_WHY_PRESSES:
            for text in texts:
                for other, pattern in ppr.SANDBOX_PRESSES:
                    with self.subTest(op=op, text=text, pattern=other):
                        self.assertEqual(other == op,
                                         re.search(pattern, text, re.IGNORECASE) is not None)

    def test_a_link_is_not_an_ask_why(self):
        """DRE-9077: `askKpiWhy` does not take a `linkKpiLoop` or a `moveKpi`
        criterion, and each still names only its own press."""
        why = dict(ppr.SANDBOX_PRESSES)["askKpiWhy"]
        for op, texts in (
                ("linkKpiLoop", ("the run links a KPI and a loop",
                                 "the run linked a KPI to a loop", "linkKpiLoop",
                                 "Sandbox press: on agent-bureau-demo, the run links a KPI "
                                 "and a loop")),
                ("moveKpi", ("the run moves a KPI to Later", "the run moved a KPI to Focus",
                             "moveKpi"))):
            for text in texts:
                with self.subTest(op=op, text=text):
                    self.assertIsNone(re.search(why, text, re.IGNORECASE))
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_stop_desk_turn_follows_the_two_desk_presses(self):
        """DRE-9221: `stopDeskTurn`, third, after `answerDeskPermission`."""
        ours = [op for op, _ in ppr.SANDBOX_PRESSES]
        self.assertEqual(["stopDeskTurn"], ours[2:3])
        self.assertEqual([op for op, *_ in STOP_DESK_TURN_PRESSES], ours[2:3])

    def test_stop_desk_turn_names_only_itself(self):
        """DRE-9221: the press's plain words, in a criterion and in its forms,
        and its operation name only `stopDeskTurn`."""
        for op, words, present, past, ing in STOP_DESK_TURN_PRESSES:
            for text in (words, present, past, ing, op,
                         f"Sandbox press: on agent-bureau-demo, {present}"):
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_set_initiative_product_follows_ask_kpi_why_last(self):
        """DRE-10254: `setInitiativeProduct`, after `askKpiWhy`, the last press."""
        ours = [op for op, _ in ppr.SANDBOX_PRESSES]
        self.assertEqual(["askKpiWhy", "setInitiativeProduct"], ours[43:])
        self.assertEqual([op for op, *_ in INITIATIVE_PRODUCT_PRESSES], ours[44:])

    def test_set_initiative_product_names_only_itself(self):
        """DRE-10254: the press's plain words, in a criterion and in its forms,
        and its operation name only `setInitiativeProduct`."""
        for op, words, present, past, ing in INITIATIVE_PRODUCT_PRESSES:
            for text in (words, present, past, ing, op,
                         f"Sandbox press: on agent-bureau-demo, {present}",
                         "the run sets the fixture initiative's project",
                         "the run sets the project of the initiative"):
                with self.subTest(op=op, text=text):
                    self.assertEqual([op], ppr.sandbox_presses(text))

    def test_the_cards_criterion_names_set_initiative_product(self):
        """DRE-10254: the card's own sentence names the press and only it."""
        self.assertEqual(["setInitiativeProduct"], ppr.sandbox_presses(
            "on the declared sandbox agent-bureau-demo the run sets the initiative's project"))

    def test_no_existing_pattern_matches_set_initiative_product(self):
        """DRE-10254: none of the forty-four earlier patterns reads the press's
        words, and its own pattern reads them."""
        for op, *texts in INITIATIVE_PRODUCT_PRESSES:
            for text in texts:
                for other, pattern in ppr.SANDBOX_PRESSES:
                    with self.subTest(op=op, text=text, pattern=other):
                        self.assertEqual(other == op,
                                         re.search(pattern, text, re.IGNORECASE) is not None)

    def test_a_criterion_naming_no_initiatives_project_is_not_set_initiative_product(self):
        """DRE-10254: a loop recorded, a card's repo set, a file added to an
        initiative and a project's Builders set do not take the press, and
        each still names only its own (or none)."""
        product = dict(ppr.SANDBOX_PRESSES)["setInitiativeProduct"]
        for text, ops in (
                ("the run records a loop", ["recordLoop"]),
                (("Sandbox press: on agent-bureau-demo, the run records one loop titled "
                  "`SANDBOX FIXTURE (proof DRE-10254)`"), ["recordLoop"]),
                ("the run sets a card's repo", ["setCardRepo"]),
                ("the run adds a file to an initiative", ["addInitiativeFile"]),
                ("set the sandbox project's Builders to Sonnet 5.5", []),
                ("the run sets the initiative's title", []),
                ("the run opens the initiative's project page", [])):
            with self.subTest(text=text):
                self.assertIsNone(re.search(product, text, re.IGNORECASE))
                self.assertEqual(ops, ppr.sandbox_presses(text))


class TheSandboxPressRule(_Cli):
    """The fixture card over the CLI, the run's caller `bureau-pipeline`."""

    def run_fixture(self, rec, caller="bureau-pipeline", *extra):
        cards, detail = split([rec])
        argv = ["findings", "--detail-file", self.write("detail.json", detail),
                "--caller", caller,
                "--proof-local", self.path("no-such-proof-local.json")] + list(extra)
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(cards))), \
                mock.patch.object(sys, "stdout", out):
            self.assertEqual(0, ppr.main(argv))
        return [l for l in out.getvalue().splitlines() if l]

    def test_the_fixture_has_seven_criteria(self):
        self.assertEqual(7, len(fixture_criteria()))

    def test_four_lines_for_criteria_2_to_5_and_no_reach_for_criterion_1(self):
        lines = self.run_fixture(fixture())
        self.assertEqual([sandbox_line(n) for n in (2, 3, 4, 5)], sandbox_lines(lines))
        self.assertEqual([], reach_lines(lines))
        self.assertIn("needs the CEO's press:", fixture_criteria()[4])
        # DRE-7950: criteria 6 and 7 press outside the list, and the
        # operator's press is refused for those too.
        self.assertEqual([press_line(n) for n in (6, 7)], press_lines(lines))
        self.assertEqual(6, len(lines), lines)

    def test_the_four_criteria_use_all_four_names(self):
        crit = fixture_criteria()
        used = {name for text in crit[1:5] for name in ppr.SANDBOX_NAMES
                if name.casefold() in text.casefold()}
        self.assertEqual(set(ppr.SANDBOX_NAMES), used)

    def test_relabeled_for_bureau_pipeline(self):
        lines = self.run_fixture(fixture(labels=["repo:bureau-pipeline", "agent:ops"]),
                                 "agent-bureau")
        self.assertEqual([], sandbox_lines(lines))
        found = reach_lines(lines)
        self.assertEqual(1, len(found), lines)
        self.assertIn(proof_record._cut(fixture_criteria()[0], ppr.CUT), found[0])
        self.assertIn(what("console-sandbox-press"), found[0])
        # DRE-7950: no proof-reader here, so every operator's-press row is
        # refused as one, and the CEO's row (5) is not.
        self.assertEqual([press_line(n) for n in (2, 3, 4, 6, 7)], press_lines(lines))
        self.assertEqual(6, len(lines), lines)

    def test_the_caller_falls_back_to_the_flag(self):
        for labels in (["agent:ops"],
                       ["repo:not-in-the-map", "agent:ops"],
                       ["repo:agent-bureau", "repo:portico", "agent:ops"]):
            rec = fixture(labels=labels)
            # The fallback holds no proof-reader: criterion 1 is refused, and
            # nothing is a person's sandbox press.
            lines = self.run_fixture(rec, "bureau-pipeline")
            self.assertEqual([], sandbox_lines(lines), labels)
            self.assertEqual(1, len(reach_lines(lines)), (labels, lines))
            self.assertEqual([press_line(n) for n in (2, 3, 4, 6, 7)],
                             press_lines(lines), labels)
            # The fallback holds one: the reverse.
            lines = self.run_fixture(rec, "agent-bureau")
            self.assertEqual(4, len(sandbox_lines(lines)), (labels, lines))
            self.assertEqual([], reach_lines(lines), labels)
            self.assertEqual([press_line(n) for n in (6, 7)], press_lines(lines), labels)

    def test_the_owner_name_caller_is_read_as_its_slug(self):
        rec = fixture(labels=["agent:ops"])
        lines = self.run_fixture(rec, "dreadnought-foundry/agent-bureau")
        self.assertEqual(4, len(sandbox_lines(lines)), lines)

    def test_it_is_appended_to_the_structural_file_and_is_a_send_back(self):
        structural = self.write("structural.txt", "")
        printed = self.run_fixture(fixture(), "bureau-pipeline",
                                   "--structural-file", structural)
        lines = [l for l in self.text("structural.txt").splitlines() if l]
        self.assertEqual([sandbox_line(n) for n in (2, 3, 4, 5)]
                         + [press_line(n) for n in (6, 7)], lines)
        self.assertEqual(lines, printed)

        result = self.write("result.md", plan_critic.result_line(plan_critic.PASS) + "\n")
        with mock.patch.object(sys, "stdout", io.StringIO()):
            self.assertEqual(0, plan_seam_gate.main(
                ["gate", "--result-file", result, "--structural-file", structural]))
        rewritten = self.text("result.md")
        verdict, _ = plan_critic.read_result(rewritten)
        self.assertEqual(plan_critic.SEND_BACK, verdict)
        found = plan_critic.all_findings(rewritten)
        self.assertEqual(6, len(found), found)
        for line in lines:
            self.assertIn(line, rewritten)


class TheSandboxPressRuleReadsTheDeclaration(unittest.TestCase):

    def test_held_for_is_read_off_the_reading(self):
        doc = proof_reach.load()
        for r in doc["readings"]:
            if r["id"] == "console-sandbox-press":
                r["held_for"] = ["bureau-pipeline"]
                r["queries_declared_by"] = {"bureau-pipeline": "x.py"}
        rec = fixture(labels=["repo:bureau-pipeline", "agent:ops"])
        lines = read([rec], doc=doc).lines
        self.assertEqual(4, len(sandbox_lines(lines)), lines)
        self.assertEqual([], sandbox_lines(read([fixture()], doc=doc).lines))

    def test_an_unknown_caller_with_the_label_still_reads_the_label(self):
        lines = read([fixture()], caller_slug=False).lines
        self.assertEqual(4, len(sandbox_lines(lines)), lines)

    def test_a_declared_sandbox_slug_is_a_sandbox_name(self):
        """DRE-9835: a press on `proof-trial-sandbox` is a sandbox press, so the
        operator's row there gets the `Sandbox press:` advice."""
        criterion = (f"{ppr.PERSON_ROWS[0]} on proof-trial-sandbox, record one loop "
                     "(recordLoop)")
        lines = read([proof("DRE-7902", criterion)]).lines
        self.assertEqual(1, len(sandbox_lines(lines)), lines)
        self.assertEqual([], press_lines(lines), lines)

    def test_set_initiative_product_on_the_operators_row_is_a_sandbox_press(self):
        """DRE-10254: the Initiatives page's Set project, on the operator's row
        on `agent-bureau-demo`, gets the `Sandbox press:` advice and not the
        operator's-press finding."""
        criterion = (f"{ppr.PERSON_ROWS[0]} on the declared sandbox agent-bureau-demo "
                     "the run sets the initiative's project")
        self.assertTrue(ppr.sends_sandbox_press_to_a_person(criterion))
        lines = read([proof("DRE-10250", criterion)]).lines
        self.assertEqual([ppr.FINDING_SANDBOX_PRESS.format(
            proof="DRE-10250", criterion=proof_record._cut(criterion, ppr.CUT))],
            sandbox_lines(lines), lines)
        self.assertEqual([], press_lines(lines), lines)

    def test_the_slug_pattern(self):
        for text in ("on proof-trial-sandbox, x", "on onboard-sandbox-6.", "`handover-sandbox`",
                     "Proof-Trial-Sandbox"):
            self.assertTrue(ppr._sandbox_name(text), text)
        for text in ("on sandboxes", "on proof-trial-sandboxed", "on -sandbox", "sandbox-6",
                     "on proof-trial-sandbox-x", "a/proof-trial-sandbox_2"):
            self.assertFalse(ppr._sandbox_name(text), text)

    def test_a_criterion_with_no_row_is_not_read(self):
        text = "on the sandbox, close the fixture loop"
        self.assertEqual([], sandbox_lines(read([proof("DRE-7901", text)]).lines))


# --- The fifth rule: a PROOF's proof-stage block (DRE-9734) -----------------

import proof_stage  # noqa: E402

STAGE_FIXTURE = os.path.join(ROOT, "tests", "fixtures", "proof-stage-DRE-9736.md")
SANDBOX_REPO = "dreadnought-foundry/agent-bureau-demo"


def staged_proof(ident: str, block: dict | str | None, *, prose: str = "",
                 labels=("repo:bureau-pipeline", "agent:ops", "no-code")) -> dict:
    """A PROOF carrying `block` as its `proof-stage` block, with `prose`
    quoting what the ops name, and one criterion the run can observe."""
    preamble = prose or "What the proof run observes."
    if block is not None:
        raw = block if isinstance(block, str) else json.dumps(block, indent=1)
        preamble += f"\n\n```proof-stage\n{raw}\n```\n"
    rec = proof(ident, "The record names the staged branch.", preamble=preamble)
    rec["labels"] = list(labels)
    return rec


def fixture_proof() -> dict:
    with open(STAGE_FIXTURE, encoding="utf-8") as fh:
        title, _, description = fh.read().partition("\n")
    return {"identifier": "DRE-9736", "title": title, "body": description,
            "labels": ["repo:bureau-pipeline", "agent:ops", "no-code"],
            "blocked_by": ["DRE-9734"], "state": "Todo"}


def stage_lines(lines):
    return [l for l in lines if ": proof-stage block — " in l]


class TheProofStageSentence(unittest.TestCase):

    def test_the_sentence(self):
        self.assertEqual(ppr.FINDING_PROOF_STAGE, "{proof}: proof-stage block — {refusal}")


class TheProofStageRule(_Cli):
    """Every PROOF's `proof-stage` block is checked when the plan is written,
    through DRE-9733's own `check_card`, with no network read."""

    def setUp(self):
        super().setUp()
        self.calls = []

        def refuse(*args, **kwargs):
            self.calls.append(args)
            raise AssertionError(f"the plan check ran a command: {args!r}")

        for target in ("subprocess.run", "subprocess.Popen", "subprocess.check_output",
                       "proof_stage.run_command"):
            patcher = mock.patch(target, side_effect=refuse)
            patcher.start()
            self.addCleanup(patcher.stop)

    def structural(self, records) -> list[str]:
        path = self.write("structural.txt", "")
        code, _out = self.run_findings(records, "--structural-file", path)
        self.assertEqual(0, code)
        self.assertEqual([], self.calls)
        return [l for l in self.text("structural.txt").splitlines() if l]

    def test_a_variable_op_is_one_line_naming_the_proof_and_the_op(self):
        block = {"stage": [{"op": "variable-set", "repo": SANDBOX_REPO,
                            "name": "PROOF_STAGE_FLAG", "value": "1"}],
                 "cleanup": [{"op": "branch-delete", "repo": SANDBOX_REPO,
                              "branch": "proof-stage-x"}]}
        prose = (f"Sets `PROOF_STAGE_FLAG` on `{SANDBOX_REPO}` and deletes the branch "
                 "`proof-stage-x`.")
        lines = self.structural([staged_proof("DRE-9801", block, prose=prose)])
        staged = stage_lines(lines)
        self.assertTrue(staged, lines)
        self.assertTrue(all(l.startswith("DRE-9801: proof-stage block — stage: op 1 "
                                         "variable-set") for l in staged), staged)
        kind = [l for l in staged
                if "a variable op — a proof-stage block holds bot-pr ops only" in l]
        self.assertEqual(1, len(kind), staged)

    def test_a_block_naming_two_repositories_is_one_line_naming_both(self):
        other = "dreadnought-foundry/agent-bureau"
        block = {"stage": [{"op": "branch-create", "repo": other,
                            "branch": "proof-stage-x", "from": "main"}],
                 "cleanup": [{"op": "branch-delete", "repo": SANDBOX_REPO,
                              "branch": "proof-stage-x"}]}
        prose = (f"Makes the branch `proof-stage-x` on `{other}` and deletes it from "
                 f"`{SANDBOX_REPO}`.")
        lines = self.structural([staged_proof("DRE-9802", block, prose=prose)])
        staged = stage_lines(lines)
        self.assertEqual(1, len(staged), lines)
        self.assertIn(other, staged[0])
        self.assertIn(SANDBOX_REPO, staged[0])
        self.assertTrue(staged[0].startswith("DRE-9802: proof-stage block — proof-stage: "),
                        staged[0])

    def test_a_block_on_one_repository_of_the_map_appends_nothing(self):
        """DRE-9835: the plan check cannot read agent-bureau's declarations,
        so it reads the one repository as a value of the repo map; the
        staging step reads its declaration before anything is minted."""
        with open(os.path.join(ROOT, "config", "repo-map.json"), encoding="utf-8") as fh:
            # A declared sandbox other than the demo first, the demo last.
            sandboxes = sorted((v for v in json.load(fh).values() if ppr._sandbox_name(v)),
                               key=lambda v: (v == SANDBOX_REPO, v))
        # Read off the map with the production reader rather than pinned or
        # matched by suffix, so retiring a sandbox's route — even the last one
        # named `-sandbox` — cannot redden this test; the off-map refusal
        # below keeps it biting.
        self.assertTrue(sandboxes, "config/repo-map.json maps no declared sandbox")
        trial = sandboxes[0]
        block = {"stage": [{"op": "branch-create", "repo": trial,
                            "branch": "proof-stage-x", "from": "main"}],
                 "cleanup": [{"op": "branch-delete", "repo": trial,
                              "branch": "proof-stage-x"}]}
        prose = f"Makes the branch `proof-stage-x` on `{trial}` and deletes it after."
        lines = self.structural([staged_proof("DRE-9808", block, prose=prose)])
        self.assertEqual([], stage_lines(lines), lines)

    def test_a_block_on_a_repository_off_the_map_is_still_refused(self):
        nowhere = "dreadnought-foundry/no-such-sandbox"
        block = {"stage": [{"op": "branch-create", "repo": nowhere,
                            "branch": "proof-stage-x", "from": "main"}],
                 "cleanup": [{"op": "branch-delete", "repo": nowhere,
                              "branch": "proof-stage-x"}]}
        prose = f"Makes the branch `proof-stage-x` on `{nowhere}` and deletes it after."
        lines = self.structural([staged_proof("DRE-9809", block, prose=prose)])
        self.assertTrue(any(nowhere in l for l in stage_lines(lines)), lines)

    def test_dre_9736s_block_appends_nothing(self):
        lines = self.structural([fixture_proof()])
        self.assertEqual([], stage_lines(lines), lines)

    def test_a_proof_with_no_block_appends_nothing(self):
        lines = self.structural([staged_proof("DRE-9803", None)])
        self.assertEqual([], stage_lines(lines), lines)

    def test_a_card_that_is_not_a_proof_is_not_read(self):
        rec = staged_proof("DRE-9804", {"stage": [{"op": "variable-set"}], "cleanup": []})
        rec["title"] = "bureau-pipeline: a build card that quotes a block"
        lines = self.structural([rec])
        self.assertEqual([], stage_lines(lines), lines)

    def test_a_malformed_block_is_a_line(self):
        lines = self.structural([staged_proof("DRE-9805", "[1, 2]")])
        staged = stage_lines(lines)
        self.assertEqual(1, len(staged), lines)
        self.assertIn("DRE-9805: proof-stage block — proof-stage: ", staged[0])

    def test_the_lines_reach_the_note(self):
        block = {"stage": [{"op": "variable-set", "repo": SANDBOX_REPO,
                            "name": "PROOF_STAGE_FLAG", "value": "1"}], "cleanup": []}
        note = self.write("note.md", "Mechanical findings\n")
        code, _ = self.run_findings([staged_proof("DRE-9806", block)], "--note-file", note)
        self.assertEqual(0, code)
        self.assertIn("- DRE-9806: proof-stage block — ", self.text("note.md"))

    def test_it_calls_dre_9733s_check_card_with_the_plan_time_sha(self):
        seen = []
        real = proof_stage.check_card

        def spy(card_text, repo_map, card_repo, main_sha, **kw):
            seen.append((card_text, card_repo, main_sha))
            return real(card_text, repo_map, card_repo, main_sha, **kw)

        rec = fixture_proof()
        with mock.patch.object(proof_stage, "check_card", side_effect=spy):
            self.assertEqual([], stage_lines(read([rec]).lines))
        self.assertEqual(1, len(seen))
        text, card_repo, sha = seen[0]
        self.assertEqual(proof_stage.PLAN_TIME_SHA, sha)
        self.assertEqual("bureau-pipeline", card_repo)
        self.assertTrue(text.startswith(rec["title"]), text[:80])
        self.assertIn("```proof-stage", text)

    def test_a_refusal_is_a_send_back(self):
        block = {"stage": [{"op": "variable-set", "repo": SANDBOX_REPO,
                            "name": "PROOF_STAGE_FLAG", "value": "1"}], "cleanup": []}
        lines = stage_lines(read([staged_proof("DRE-9807", block)]).lines)
        self.assertTrue(lines)
        path = self.write("s.txt", "\n".join(lines) + "\n")
        found = plan_seam_gate.structural_lines(path)
        verdict, _ = plan_critic.read_result(plan_seam_gate.rewrite("", found))
        self.assertEqual(plan_critic.SEND_BACK, verdict)


class ItImportsTheStagingChecker(unittest.TestCase):

    def test_the_rule_is_proof_stages_never_a_copy(self):
        with open(os.path.join(SCRIPTS, "plan_proof_reach.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("import proof_stage", src)
        self.assertIn("proof_stage.check_card(", src)
        self.assertIn("proof_stage.PLAN_TIME_SHA", src)
        self.assertNotIn(SANDBOX_REPO, src)


class ItRestatesNothing(unittest.TestCase):
    """The contract: the declaration only through `proof_reach`, operator cards
    only through the routing vocabulary and `is_proof`."""

    def source(self) -> str:
        with open(os.path.join(SCRIPTS, "plan_proof_reach.py"), encoding="utf-8") as fh:
            return fh.read()

    def test_no_cause_word_and_no_declaration_path(self):
        src = self.source()
        for word in proof_reach.causes():
            self.assertNotIn(word, src)
        self.assertNotIn("proof-reach.json", src)

    def test_no_label_literal_and_no_title_pattern(self):
        src = self.source()
        for label in ("\"no-code\"", "\"agent:ops\"", "\"needs-human\"",
                      "\"operator-step\"", "'no-code'", "'agent:ops'"):
            self.assertNotIn(label, src)
        self.assertNotIn("sign-off", src.lower())


# --- The sixth rule: a window started after a moving tag (DRE-10088) --------

#: The record DRE-9827 closed with, where both rows below are quoted.
DRE_9827_RECORD = os.path.join(ROOT, "docs", "linear-reads-cutoff-proof-2026-12.md")

#: DRE-9827's "The run's own reading" row, as the record quotes it.
DRE_9827_OWN_READING = (
    "The run's own reading: it executes `python3 "
    "scripts/check_linear_budget.py --repo agent-bureau --repo "
    "agent-bureau-demo --repo bureau-pipeline --repo portico --repo "
    "foundry --repo handover-sandbox --repo pause-sandbox --repo "
    "onboard-sandbox-6 --end <the hour's end> --hours 1 --by-caller "
    "--deadline 480` at bureau-pipeline's `stable` commit, which it "
    "names. The hour is a weekday hour that starts on the hour between "
    "09:00 and 16:00 PT. It begins after the newest `mergedAt` in the row "
    "above and after the date of every console release tag in that row. "
    "The record names the hour in PT and in UTC, and quotes that output's "
    "`runs listed` line, which names each of those eight slugs with a "
    "number of runs and none `UNKNOWN`.")

#: The clause that starts the hour after the newest console tag.
DRE_9827_TAG_CLAUSE = " and after the date of every console release tag in that row"

#: DRE-9827's release row, as the record quotes it: it names console release
#: tags and starts no window after one.
DRE_9827_RELEASE = (
    "Release: the run reads this epic's children with `python3 "
    "scripts/linear_ops.py children-json DRE-9179` and lists each one "
    "with its state. The build cards are every child but this card, "
    "DRE-9822 (the operator card) and a child Canceled or Duplicate — "
    "DRE-9820, DRE-9821, DRE-9823, DRE-9824, DRE-9825 and any card filed "
    "under this epic with `mid_epic.py discovery`. For each build card "
    "the record names its state as `linear_ops.py state-of` reads it "
    "(`Done`) and its merged pull request, read with `gh pr list --repo "
    "dreadnought-foundry/<repo> --state merged --search <card> --json "
    "number,url,headRefName,mergeCommit,mergedAt`, `<repo>` the one its "
    "`repo:` label names, and taken as the one whose head branch opens "
    "`agent/<card>`. For each bureau-pipeline build card it quotes `gh "
    "api "
    "repos/dreadnought-foundry/bureau-pipeline/compare/<mergeCommit>...stable "
    "--jq .status` reading `ahead` or `identical`. For each agent-bureau "
    "build card, DRE-9820 among them, the run executes `python3 "
    "scripts/proof_release.py check --repo "
    "dreadnought-foundry/agent-bureau --merge "
    "<card>:<number>:<mergeCommit>` and quotes its `proof-release:` line "
    "reading `ready`, which names the console release tag that carries "
    "the merge. The record names each such tag's date as "
    "`proof_release.py` reads it (the tagger date of an annotated tag, "
    "the commit date of a lightweight one), read with `gh api`. It names "
    "DRE-9822's state as `Done`, and names each Canceled or Duplicate "
    "child with its state.")

BUREAU_PIPELINE_PROOF_LABELS = ["repo:bureau-pipeline", "agent:ops", "no-code"]


def moving_tag_lines(lines):
    return [l for l in lines if "starts its window after a release tag" in l]


def pipeline_proof(ident: str, *criteria: str) -> dict:
    record = proof(ident, *criteria)
    record["labels"] = list(BUREAU_PIPELINE_PROOF_LABELS)
    return record


class TheMovingTagSentence(unittest.TestCase):

    def test_the_sentence_word_for_word(self):
        self.assertEqual(
            ppr.FINDING_MOVING_TAG,
            "{proof}: criterion “{criterion}” starts its window after a release "
            "tag the proof run reads, and `proof_release.py` names the newest tag "
            "carrying a merge, which the release train re-cuts without the epic's "
            "merges — anchor the window on the epic's own merges or a time the "
            "plan states, or drop it.")

    def test_the_rows_are_quoted_as_the_record_has_them(self):
        with open(DRE_9827_RECORD, encoding="utf-8") as fh:
            record = fh.read()
        self.assertIn(f"| {DRE_9827_OWN_READING} |", record)
        self.assertIn(f"| {DRE_9827_RELEASE} |", record)
        self.assertIn(DRE_9827_TAG_CLAUSE, DRE_9827_OWN_READING)

    def test_the_docstring_says_six_rules_and_cites_dre_9827(self):
        self.assertIn("six rules", ppr.__doc__)
        self.assertNotIn("five rules", ppr.__doc__)
        self.assertIn("DRE-9827", ppr.__doc__)
        self.assertIn("FINDING_MOVING_TAG", ppr.__doc__)


class TheMovingTagRule(_Cli):
    """DRE-9827's hour began after the newest console tag, which the train
    re-cut about every 40 minutes, so the hour never came."""

    def test_dre_9827_as_written_is_one_line(self):
        lines = read([pipeline_proof("DRE-9827", DRE_9827_OWN_READING, CLOSING)],
                     caller_slug="bureau-pipeline").lines
        moved = moving_tag_lines(lines)
        self.assertEqual(1, len(moved), lines)
        self.assertEqual(moved[0], ppr.FINDING_MOVING_TAG.format(
            proof="DRE-9827", criterion=proof_record._cut(DRE_9827_OWN_READING, 70)))

    def test_without_the_tag_clause_it_is_none(self):
        reworded = DRE_9827_OWN_READING.replace(DRE_9827_TAG_CLAUSE, "")
        self.assertNotEqual(reworded, DRE_9827_OWN_READING)
        lines = read([pipeline_proof("DRE-9827", reworded, CLOSING)],
                     caller_slug="bureau-pipeline").lines
        self.assertEqual([], moving_tag_lines(lines), lines)

    def test_the_release_row_names_tags_and_is_not_refused(self):
        lines = read([pipeline_proof("DRE-9827", DRE_9827_RELEASE, CLOSING)],
                     caller_slug="bureau-pipeline").lines
        self.assertEqual([], moving_tag_lines(lines), lines)

    def test_a_card_that_is_not_a_proof_is_not_read(self):
        build = card("DRE-9900", "bureau-pipeline: read the hour",
                     labels=BUREAU_PIPELINE_PROOF_LABELS,
                     text=body(DRE_9827_OWN_READING))
        lines = read([build], caller_slug="bureau-pipeline").lines
        self.assertEqual([], moving_tag_lines(lines), lines)

    def test_it_is_read_for_a_caller_the_map_does_not_carry(self):
        unlabeled = proof("DRE-9827", DRE_9827_OWN_READING)
        unlabeled["labels"] = ["agent:ops", "no-code"]
        lines = read([unlabeled], caller_slug=False).lines
        self.assertEqual(1, len(moving_tag_lines(lines)), lines)

    def test_each_window_word_and_each_verb(self):
        for window in ("hour", "day", "window"):
            for verb in ("begins after", "starts after", "opens after"):
                criterion = (f"The {window} read is one weekday {window}. It {verb} "
                             "the date of the newest console release tag.")
                lines = read([pipeline_proof("DRE-9901", criterion)],
                             caller_slug="bureau-pipeline").lines
                self.assertEqual(1, len(moving_tag_lines(lines)), (window, verb, lines))

    def test_a_window_word_and_the_tag_after_the_verb_in_one_sentence(self):
        for criterion in (
                "The release tag is quoted. The hour begins after the newest merge.",
                "The hour begins after the newest merge. The release tag is quoted.",
                "The hour reads the release tag and begins at 09:00 PT.",
                "It begins after the newest console release tag."):
            lines = read([pipeline_proof("DRE-9902", criterion)],
                         caller_slug="bureau-pipeline").lines
            self.assertEqual([], moving_tag_lines(lines), (criterion, lines))

    def test_a_window_anchored_as_the_finding_says_may_still_name_a_tag(self):
        # The remedy FINDING_MOVING_TAG gives — anchor on the epic's merges or a
        # stated time — must pass even when the same sentence goes on to name a
        # release tag, or the re-plan is refused with the same line forever.
        for criterion in (
                "The hour is a weekday hour. It begins after the newest `mergedAt` "
                "in the row above, and the record names each console release "
                "tag's date beside it.",
                "The hour begins after 2026-12-11 09:00 PT, and the record quotes "
                "the `proof-release:` line naming the release tag that carries "
                "the merge.",
                "The record names the hour in PT and in UTC. The proof run starts "
                "after the release tag is cut.",
                "The window starts after the operator tags the record with "
                "`proof-done`."):
            lines = read([pipeline_proof("DRE-9903", criterion)],
                         caller_slug="bureau-pipeline").lines
            self.assertEqual([], moving_tag_lines(lines), (criterion, lines))

    def test_the_noun_tag_followed_by_a_clause_is_still_a_tag(self):
        # Only the verb (`tags the record`) is excused by the word after it.
        # The noun `tag` followed by a relative clause — the wording
        # `proof_release.py`'s own output and the finding sentence use — is
        # still the window's anchor, and still refused.
        for criterion in (
                "The hour is a weekday hour. It begins after the newest console "
                "release tag that carries the merge.",
                "The hour is a weekday hour. It begins after the newest release "
                "tag the proof run reads.",
                "The hour begins after the newest release tag each console "
                "train cuts.",
                "The window opens after the newest release tag a console merge "
                "is in."):
            lines = read([pipeline_proof("DRE-9903", criterion)],
                         caller_slug="bureau-pipeline").lines
            self.assertEqual(1, len(moving_tag_lines(lines)), (criterion, lines))

    def test_it_lands_in_the_structural_file_and_the_round_is_a_send_back(self):
        structural = self.write("structural.txt", "")
        code, out = self.run_findings(
            [pipeline_proof("DRE-9827", DRE_9827_OWN_READING, CLOSING)],
            "--structural-file", structural)
        self.assertEqual(0, code)
        moved = moving_tag_lines(self.text("structural.txt").splitlines())
        self.assertEqual(1, len(moved), self.text("structural.txt"))
        self.assertIn(moved[0], out)
        result = self.write("result.md", plan_critic.result_line(plan_critic.PASS) + "\n")
        with mock.patch.object(sys, "stdout", io.StringIO()):
            self.assertEqual(0, plan_seam_gate.main(
                ["gate", "--result-file", result, "--structural-file", structural]))
        verdict, _ = plan_critic.read_result(self.text("result.md"))
        self.assertEqual(plan_critic.SEND_BACK, verdict)


if __name__ == "__main__":
    unittest.main()
