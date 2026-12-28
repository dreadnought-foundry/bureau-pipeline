"""The three delegated acts' shared library and config (DRE-10079, epic DRE-9959).

`scripts/delegated_acts.py` holds what the self-answer, the mandate Intake exit
and the groomer's cancellation all read, written once before any act is built:
the config, each card's mandate, the committed draft mandates, the CEO's
decline of one proposal, the reversible check's verdict, and the one reading
of which comment on a card is its question. It acts on nothing.

What this file proves, one section per acceptance criterion:

  1. `mandates_for` returns a live mandate for a card under an initiative with
     a live signed mandate whose `repos` holds the card's repo, and a
     `NoMandate` naming the reason for no initiative, no mandate, an expired
     one, an unsigned draft and a repo outside the mandate — the console's
     records stubbed (DRE-10263).
  2. `config/delegated-acts.json` holds exactly the contract's keys and values,
     and `config()` refuses a file missing any of them.
  3. `verdict_of` reads a composed `⏪ reversible-check:` receipt's last mark,
     agreed or refused, with the act's trailer as the last line, and anything
     else as None.
  4. `question_of` picks the three-line question, never the check's receipt
     posted after it, and `verdict_for` reads the receipt; neither ever
     returns a person's comment.
  5. `mandates_for` reads no CEO ids at all — the console's owner rule is the
     signature (DRE-10263), so `green_light_reply.ceo_user_ids()` is never
     called, and a malformed `config/green-light-reply.json` cannot fail it.
     The module holds no Linear user id of its own.
  6. A Bug card under no initiative reads a `NoMandate`, and the module reads
     no bug-mandate config.
  7. `declined` reads the CEO's decline of one proposal the way the drain does.
  8. `draft_mandates` reads the drafts committed in `config/auto-start-replay.json`.
  9. `RECEIPT_OPENERS` and `CHECK_PREFIX` are the contract's strings.

Run: cd bureau-pipeline && python3 -m pytest tests/test_delegated_acts.py -v
"""
from __future__ import annotations

import ast
import copy
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import auto_start_replay  # noqa: E402
import console_escalation as ce  # noqa: E402
import delegated_acts  # noqa: E402
from signed_decisions import signed  # noqa: E402
import epic_initiative  # noqa: E402
import green_light_reply  # noqa: E402
import groomer  # noqa: E402
import mandate  # noqa: E402
import pipeline_act  # noqa: E402
import spoken_thread  # noqa: E402

CONFIG = ROOT / "config" / "delegated-acts.json"
MODULE = ROOT / "scripts" / "delegated_acts.py"

#: The contract's config, word for word (DRE-9959).
CONTRACT_CONFIG = {
    "window": {"from": "2026-11-10", "to": "2026-12-09", "zone": "America/Los_Angeles"},
    "post_on": "DRE-9959",
    "self_answer": {"wait_hours": 4, "per_pass": 5,
                    "spending_phrases": ["$", "cost", "price", "pricing", "spend", "budget",
                                         "billing", "invoice", "subscription", "purchase",
                                         "pay for", "paid"]},
    "mandate_intake": {"per_pass": 10},
    "mandate_cancel": {"weekly_cap": 10, "restore_days": 30, "per_pass": 10},
    "reversible_check": {"per_run": 5},
}

ON = date(2026, 12, 10)


# --------------------------------------------------------------------------- #
# Linear, stubbed                                                              #
# --------------------------------------------------------------------------- #


def _card(identifier: str, *repos: str, bug: bool = False) -> dict:
    labels = [{"name": f"repo:{r}"} for r in repos]
    if bug:
        labels.append({"name": "Bug"})
    return {"identifier": identifier, "labels": {"nodes": labels}}


def _initiative(iid: str, name: str) -> epic_initiative.Initiative:
    return epic_initiative.Initiative(id=iid, name=name, status="Active", target_date=None)


def _mandate_record(name: str, *, status: str = "signed", ends: str = "standing",
                    repos=("bureau-pipeline",), iid: str = "i1",
                    created: str = "2026-12-01T16:00:00Z", rid: str = "c1") -> dict:
    """One console record as `mandate.read` groups it (DRE-10263): no `body`
    and no `user` — the console's owner rule is the signature."""
    return {"id": rid, "createdAt": created, "initiative": {"id": iid, "name": name},
            "status": status, "epics": 2, "cards_per_epic": 12, "repos": list(repos),
            "ends": ends, "kept_acts": [], "by": "the CEO", "carried_from": None}


class Linear:
    """`epic_initiative.read` and `mandate.read` answered from tables, every
    call recorded — so a test can say how many reads the library made."""

    def __init__(self, initiatives: dict, comments: dict):
        self.initiatives = initiatives
        self.comments = comments
        self.calls: list = []

    def epic_initiative_read(self, identifiers):
        asked = list(identifiers)
        self.calls.append(("epic_initiative.read", asked))
        return {i: self.initiatives.get(i, epic_initiative.NoInitiative("not found"))
                for i in asked}

    def mandate_read(self, initiative_ids=None):
        self.calls.append(("mandate.read", None if initiative_ids is None
                           else list(initiative_ids)))
        ids = list(initiative_ids or [])
        return {i: list(self.comments.get(i, [])) for i in ids}


@pytest.fixture
def linear(monkeypatch):
    def install(initiatives: dict, comments: dict) -> Linear:
        stub = Linear(initiatives, comments)
        monkeypatch.setattr(epic_initiative, "read", stub.epic_initiative_read)
        monkeypatch.setattr(mandate, "read", stub.mandate_read)

        def no_ceo_ids(*_a, **_k):
            raise AssertionError("mandates_for read green_light_reply.ceo_user_ids()")
        monkeypatch.setattr(green_light_reply, "ceo_user_ids", no_ceo_ids)
        return stub
    return install


# --------------------------------------------------------------------------- #
# 1. mandates_for                                                              #
# --------------------------------------------------------------------------- #


class TestMandatesFor:
    def test_a_card_under_a_live_signed_mandate_holding_its_repo_is_mandated(self, linear):
        stub = linear({"DRE-1": _initiative("i1", "Loops")},
                      {"i1": [_mandate_record("Loops", repos=["bureau-pipeline", "agent-bureau"])]})
        out = delegated_acts.mandates_for([_card("DRE-1", "bureau-pipeline")], on=ON)
        assert isinstance(out["DRE-1"], mandate.Mandate)
        assert out["DRE-1"].initiative == "Loops"
        assert out["DRE-1"].comment_id == "c1"
        # one initiative read and one mandate read, nothing else
        assert stub.calls == [("epic_initiative.read", ["DRE-1"]), ("mandate.read", ["i1"])]

    def test_a_card_under_no_initiative_reads_the_no_initiative_reason(self, linear):
        linear({"DRE-2": epic_initiative.NoInitiative("the epic is in no project")}, {})
        out = delegated_acts.mandates_for([_card("DRE-2", "bureau-pipeline")], on=ON)
        assert out["DRE-2"] == mandate.NoMandate("the epic is in no project")

    def test_an_initiative_with_no_mandate_record(self, linear):
        linear({"DRE-3": _initiative("i1", "Loops")}, {"i1": []})
        out = delegated_acts.mandates_for([_card("DRE-3", "bureau-pipeline")], on=ON)
        assert out["DRE-3"] == mandate.NoMandate(mandate.NO_COMMENT)

    def test_an_expired_mandate(self, linear):
        linear({"DRE-4": _initiative("i1", "Loops")},
               {"i1": [_mandate_record("Loops", ends="2026-12-09")]})
        out = delegated_acts.mandates_for([_card("DRE-4", "bureau-pipeline")], on=ON)
        assert out["DRE-4"] == mandate.NoMandate("expired on 2026-12-09")

    def test_an_unsigned_draft(self, linear):
        linear({"DRE-5": _initiative("i1", "Loops")},
               {"i1": [_mandate_record("Loops", status="draft")]})
        out = delegated_acts.mandates_for([_card("DRE-5", "bureau-pipeline")], on=ON)
        assert out["DRE-5"] == mandate.NoMandate(mandate.DRAFT)

    def test_a_repo_outside_the_mandate(self, linear):
        linear({"DRE-6": _initiative("i1", "Loops")},
               {"i1": [_mandate_record("Loops", repos=["agent-bureau"])]})
        out = delegated_acts.mandates_for([_card("DRE-6", "bureau-pipeline")], on=ON)
        assert out["DRE-6"] == mandate.NoMandate("repo bureau-pipeline is not in the mandate")

    def test_a_card_with_no_repo_label_is_not_mandated(self, linear):
        linear({"DRE-7": _initiative("i1", "Loops")}, {"i1": [_mandate_record("Loops")]})
        out = delegated_acts.mandates_for([_card("DRE-7")], on=ON)
        assert isinstance(out["DRE-7"], mandate.NoMandate)
        assert "repo" in out["DRE-7"].reason

    def test_several_cards_share_one_read_of_each_kind(self, linear):
        stub = linear({"DRE-1": _initiative("i1", "Loops"),
                       "DRE-2": _initiative("i2", "Forge"),
                       "DRE-3": _initiative("i1", "Loops")},
                      {"i1": [_mandate_record("Loops")], "i2": []})
        out = delegated_acts.mandates_for(
            [_card(c, "bureau-pipeline") for c in ("DRE-1", "DRE-2", "DRE-3")], on=ON)
        assert list(out) == ["DRE-1", "DRE-2", "DRE-3"]
        assert isinstance(out["DRE-1"], mandate.Mandate)
        assert out["DRE-2"] == mandate.NoMandate(mandate.NO_COMMENT)
        assert isinstance(out["DRE-3"], mandate.Mandate)
        assert [c[0] for c in stub.calls] == ["epic_initiative.read", "mandate.read"]
        assert stub.calls[1] == ("mandate.read", ["i1", "i2"])

    def test_no_initiative_at_all_reads_no_mandates(self, linear):
        stub = linear({"DRE-1": epic_initiative.NoInitiative("not found")}, {})
        delegated_acts.mandates_for([_card("DRE-1", "bureau-pipeline")], on=ON)
        assert [c[0] for c in stub.calls] == ["epic_initiative.read"]

    def test_no_cards_reads_nothing(self, linear):
        stub = linear({}, {})
        assert delegated_acts.mandates_for([], on=ON) == {}
        assert stub.calls == []


# --------------------------------------------------------------------------- #
# 5. no CEO ids are read: the console's owner rule is the signature          #
# --------------------------------------------------------------------------- #


_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")


class TestTheCeosIds:
    def test_a_signed_in_date_record_reads_live_with_no_ceo_ids_read(self, linear):
        """The console's owner rule is the signature now (DRE-10263): the
        `linear` fixture fails the test if `ceo_user_ids()` is called."""
        linear({"DRE-1": _initiative("i1", "Loops")},
               {"i1": [_mandate_record("Loops", ends="2026-12-31")]})
        out = delegated_acts.mandates_for([_card("DRE-1", "bureau-pipeline")], on=ON)
        assert isinstance(out["DRE-1"], mandate.Mandate)
        assert out["DRE-1"].comment_id == "c1" and out["DRE-1"].by == "the CEO"

    def test_a_draft_record_reads_draft_not_signed_with_no_ceo_ids_read(self, linear):
        linear({"DRE-1": _initiative("i1", "Loops")},
               {"i1": [_mandate_record("Loops", status="draft")]})
        out = delegated_acts.mandates_for([_card("DRE-1", "bureau-pipeline")], on=ON)
        assert out["DRE-1"] == mandate.NoMandate("draft, not signed")

    def test_the_module_holds_no_linear_user_id_and_no_address(self):
        text = MODULE.read_text(encoding="utf-8")
        assert _UUID.findall(text) == []
        assert _EMAIL.findall(text) == []
        assert "ceo_linear_user_ids" not in text

    def test_the_config_holds_no_person(self):
        text = CONFIG.read_text(encoding="utf-8")
        assert _UUID.findall(text) == []
        assert _EMAIL.findall(text) == []


# --------------------------------------------------------------------------- #
# 6. a Bug card's mandate is its initiative's, and nothing else                #
# --------------------------------------------------------------------------- #


def _code_strings(tree) -> list[str]:
    """Every string constant in the module that is not a docstring."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docstrings.add(id(body[0].value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docstrings]


def _imports(tree) -> set[str]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            out.add((node.module or "").split(".")[0])
            out |= {a.name for a in node.names}
    return out


class TestABugCard:
    def test_a_bug_card_under_no_initiative_reads_no_mandate(self, linear):
        linear({"DRE-8": epic_initiative.NoInitiative("the epic is in no project")}, {})
        out = delegated_acts.mandates_for([_card("DRE-8", "bureau-pipeline", bug=True)], on=ON)
        assert out["DRE-8"] == mandate.NoMandate("the epic is in no project")

    def test_a_bug_card_under_a_live_mandate_reads_it_like_any_card(self, linear):
        linear({"DRE-9": _initiative("i1", "Loops")}, {"i1": [_mandate_record("Loops")]})
        out = delegated_acts.mandates_for([_card("DRE-9", "bureau-pipeline", bug=True)], on=ON)
        assert isinstance(out["DRE-9"], mandate.Mandate)

    def test_the_module_reads_no_bug_mandate_config(self):
        tree = ast.parse(MODULE.read_text(encoding="utf-8"))
        assert "bug_initiative" not in _imports(tree)
        assert not any("bug-initiative" in s or "bug_initiative" in s
                       for s in _code_strings(tree))


# --------------------------------------------------------------------------- #
# 2. the config                                                                #
# --------------------------------------------------------------------------- #


def _key_paths(doc, prefix=()):
    """Every key of the contract's config, nested keys included, as a path."""
    for key, value in doc.items():
        yield prefix + (key,)
        if isinstance(value, dict):
            yield from _key_paths(value, prefix + (key,))


class TestConfig:
    def test_the_file_is_the_contract_word_for_word(self):
        assert json.loads(CONFIG.read_text(encoding="utf-8")) == CONTRACT_CONFIG

    def test_config_reads_the_file(self):
        assert delegated_acts.config() == CONTRACT_CONFIG

    def test_config_hands_out_a_copy(self):
        delegated_acts.config()["self_answer"]["spending_phrases"].append("mutated")
        assert "mutated" not in delegated_acts.config()["self_answer"]["spending_phrases"]

    @pytest.mark.parametrize("path", list(_key_paths(CONTRACT_CONFIG)),
                             ids=lambda p: ".".join(p))
    def test_a_file_missing_any_key_is_refused(self, tmp_path, path):
        doc = copy.deepcopy(CONTRACT_CONFIG)
        parent = doc
        for key in path[:-1]:
            parent = parent[key]
        del parent[path[-1]]
        target = tmp_path / "delegated-acts.json"
        target.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(delegated_acts.ConfigError, match=re.escape(path[-1])):
            delegated_acts.config(str(target))

    @pytest.mark.parametrize("where", [(), ("self_answer",), ("mandate_cancel",)],
                             ids=["top", "self_answer", "mandate_cancel"])
    def test_an_unknown_key_is_refused(self, tmp_path, where):
        doc = copy.deepcopy(CONTRACT_CONFIG)
        parent = doc
        for key in where:
            parent = parent[key]
        parent["surprise"] = 1
        target = tmp_path / "delegated-acts.json"
        target.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(delegated_acts.ConfigError, match="surprise"):
            delegated_acts.config(str(target))

    @pytest.mark.parametrize("path,value", [
        (("window", "from"), "2026-13-40"),
        (("window", "to"), "2026-11-01"),
        (("window", "zone"), "Mars/Olympus"),
        (("post_on",), "not a card"),
        (("self_answer", "wait_hours"), 0),
        (("self_answer", "per_pass"), True),
        (("self_answer", "spending_phrases"), []),
        (("self_answer", "spending_phrases"), ["cost", 3]),
        (("mandate_intake", "per_pass"), "10"),
        (("mandate_cancel", "weekly_cap"), -1),
        (("mandate_cancel", "restore_days"), 1.5),
        (("reversible_check", "per_run"), None),
    ], ids=lambda v: ".".join(v) if isinstance(v, tuple) else repr(v))
    def test_a_wrong_value_is_refused(self, tmp_path, path, value):
        doc = copy.deepcopy(CONTRACT_CONFIG)
        parent = doc
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = value
        target = tmp_path / "delegated-acts.json"
        target.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(delegated_acts.ConfigError):
            delegated_acts.config(str(target))

    def test_an_unreadable_file_is_refused(self, tmp_path):
        target = tmp_path / "delegated-acts.json"
        target.write_text("{not json", encoding="utf-8")
        with pytest.raises(delegated_acts.ConfigError):
            delegated_acts.config(str(target))
        with pytest.raises(delegated_acts.ConfigError):
            delegated_acts.config(str(tmp_path / "absent.json"))

    def test_the_config_readme_describes_the_file(self):
        text = (ROOT / "config" / "README.md").read_text(encoding="utf-8")
        assert "**`delegated-acts.json`**" in text
        entry = text.split("**`delegated-acts.json`**", 1)[1].split("\n- **", 1)[0]
        for needle in ("DRE-9959", "delegated_acts.config", "window", "post_on",
                       "self_answer", "mandate_intake", "mandate_cancel",
                       "reversible_check"):
            assert needle in entry, needle


# --------------------------------------------------------------------------- #
# 9. the contract's strings                                                    #
# --------------------------------------------------------------------------- #


class TestTheContractsStrings:
    def test_the_receipt_openers_in_order(self):
        assert delegated_acts.RECEIPT_OPENERS == (
            "⏪ reversible-check:", "🤝 self-answer:", "🚪 mandate-intake:",
            "🗑 mandate-cancel:", "↩️ mandate-cancel-restored:",
            "🗑 mandate-cancel-tally:", "🔁 self-answer-replay:",
            "🔁 mandate-intake-replay:", "🔁 mandate-cancel-replay:")

    def test_the_check_prefix(self):
        assert delegated_acts.CHECK_PREFIX == "**Check:** "

    def test_no_opener_is_a_prefix_of_another(self):
        openers = delegated_acts.RECEIPT_OPENERS
        for a in openers:
            for b in openers:
                assert a == b or not b.startswith(a), (a, b)

    def test_each_opener_opens_with_its_acts_name(self):
        acts = ("reversible-check", "self-answer", "mandate-intake", "mandate-cancel",
                "mandate-cancel-restored", "mandate-cancel-tally", "self-answer-replay",
                "mandate-intake-replay", "mandate-cancel-replay")
        for act, opener in zip(acts, delegated_acts.RECEIPT_OPENERS):
            assert opener.split(" ", 1)[1] == f"{act}:"
            assert act in pipeline_act.acts()


# --------------------------------------------------------------------------- #
# 3. verdict_of                                                                #
# --------------------------------------------------------------------------- #

WHY = "the export can be switched back on in a minute."
LABEL = "Keep it a week"


def _check_receipt(state: str, why: str = WHY, card: str = "DRE-1234") -> str:
    """A `reversible-check` receipt in the contract's shape, composed through
    `pipeline_act.receipt` as the check's poster will compose it."""
    detail = (f"⏪ reversible-check: {card} — {state}\n"
              f"**Question asked:** 2026-12-09 08:00 PT\n"
              f"**Recommendation checked:** {LABEL}\n"
              f"⏪ Reversible: {state} — {why}")
    return pipeline_act.receipt("reversible-check", detail)


class TestVerdictOf:
    @pytest.mark.parametrize("state", ["agreed", "refused"])
    def test_a_composed_receipt_reads_its_last_mark(self, state):
        body = _check_receipt(state)
        last = body.rstrip("\n").split("\n")[-1]
        assert pipeline_act.read_trailer(last)["act"] == "reversible-check"
        assert not last.startswith("⏪ Reversible:")
        assert delegated_acts.verdict_of(body) == (state, WHY)

    def test_the_last_mark_wins(self):
        body = _check_receipt("refused").replace(
            "**Recommendation checked:**",
            "⏪ Reversible: agreed — an earlier word\n**Recommendation checked:**")
        assert delegated_acts.verdict_of(body) == ("refused", WHY)

    def test_a_mark_inside_a_fence_is_not_read(self):
        body = _check_receipt("refused").replace(
            "\n\n📎", "\n\n```\n⏪ Reversible: agreed — quoted\n```\n\n📎")
        assert delegated_acts.verdict_of(body) == ("refused", WHY)

    @pytest.mark.parametrize("body", [
        None,
        "",
        "just a comment",
        _check_receipt("asked"),
        _check_receipt("approved"),
        _check_receipt("agreed", why=""),
        _check_receipt("agreed").replace("⏪ Reversible: agreed", "⏪ Reversible: AGREED"),
        _check_receipt("agreed").replace("⏪ reversible-check:", "🤝 self-answer:", 1),
        "Forwarded:\n" + _check_receipt("agreed"),
        _check_receipt("agreed").replace("\n⏪ Reversible: agreed — " + WHY, ""),
        f"{ce.render(ce.Escalation('f', 'q', LABEL, 'w', reversible='agreed', reversible_why=WHY))}",
    ], ids=["none", "empty", "prose", "asked", "unknown-state", "no-why", "wrong-case",
            "another-opener", "opener-not-first", "no-mark", "a-question"])
    def test_anything_else_is_none(self, body):
        assert delegated_acts.verdict_of(body) is None

    def test_it_reads_the_mark_with_console_escalation_mark_state(self):
        tree = ast.parse(MODULE.read_text(encoding="utf-8"))
        attrs = {(n.value.id, n.attr) for n in ast.walk(tree)
                 if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
        assert ("console_escalation", "mark_state") in attrs
        # never through the reader that reads a mark only under a question
        assert ("console_escalation", "reversible") not in attrs


# --------------------------------------------------------------------------- #
# 4. question_of and verdict_for                                               #
# --------------------------------------------------------------------------- #

QUESTION = ce.render(ce.Escalation(
    "Two customers still pull the old export.", "Retire it now, or keep it a week?",
    LABEL, "the customers need notice.", reversible="asked",
    reversible_why="the export can be switched back on."))


def _voice(kind: str, body: str | None, at: str) -> spoken_thread.Voice:
    return spoken_thread.Voice(kind, f"{kind} at {at}", at, body)


def _pipeline(body, at):
    return _voice(spoken_thread.PIPELINE, body, at)


def _person(body, at):
    return _voice(spoken_thread.PERSON, body, at)


class TestTheReceiptIsNoQuestion:
    @pytest.mark.parametrize("state", ["agreed", "refused"])
    def test_parse_reads_no_question_in_either_receipt_shape(self, state):
        body = _check_receipt(state)
        assert ce.parse(body) is None
        for prefix in (ce.FINDING_PREFIX, ce.QUESTION_PREFIX, ce.RECOMMENDATION_PREFIX):
            assert not any(line.lstrip().startswith(prefix) for line in body.split("\n"))


class TestQuestionOfAndVerdictFor:
    def _thread(self):
        return [
            _pipeline("⏳ 2/5 RED", "2026-12-09T15:00:00Z"),
            _pipeline(QUESTION, "2026-12-09T16:00:00Z"),
            _pipeline(_check_receipt("agreed"), "2026-12-09T17:00:00Z"),
        ]

    def test_the_question_is_the_question_not_the_receipt(self):
        voices = self._thread()
        assert delegated_acts.question_of(voices) is voices[1]

    def test_the_verdict_is_the_receipts(self):
        voices = self._thread()
        question = delegated_acts.question_of(voices)
        assert delegated_acts.verdict_for(voices, question) == ("agreed", WHY)

    def test_the_newest_receipt_after_the_question_wins(self):
        voices = self._thread() + [_pipeline(_check_receipt("refused", "a newer why"),
                                             "2026-12-09T18:00:00Z")]
        question = delegated_acts.question_of(voices)
        assert question is voices[1]
        assert delegated_acts.verdict_for(voices, question) == ("refused", "a newer why")

    def test_a_receipt_older_than_the_question_is_not_its_verdict(self):
        voices = [
            _pipeline(QUESTION, "2026-12-08T16:00:00Z"),
            _pipeline(_check_receipt("agreed"), "2026-12-08T17:00:00Z"),
            _pipeline(QUESTION.replace("keep it a week", "keep it a month"),
                      "2026-12-09T16:00:00Z"),
        ]
        question = delegated_acts.question_of(voices)
        assert question is voices[2]
        assert delegated_acts.verdict_for(voices, question) is None

    def test_no_receipt_is_no_verdict(self):
        voices = self._thread()[:2]
        assert delegated_acts.verdict_for(voices, delegated_acts.question_of(voices)) is None

    def test_no_question_is_none_for_both(self):
        voices = [_pipeline("⏳ 1/5 plan", "2026-12-09T15:00:00Z"),
                  _pipeline(_check_receipt("agreed"), "2026-12-09T17:00:00Z")]
        assert delegated_acts.question_of(voices) is None
        assert delegated_acts.verdict_for(voices, None) is None
        assert delegated_acts.question_of([]) is None

    def test_a_persons_three_line_comment_is_never_the_question(self):
        voices = self._thread() + [_person(QUESTION, "2026-12-09T19:00:00Z")]
        assert delegated_acts.question_of(voices) is voices[1]
        assert delegated_acts.question_of([_person(QUESTION, "2026-12-09T19:00:00Z")]) is None

    @pytest.mark.parametrize("kind", [spoken_thread.PERSON, spoken_thread.INTEGRATION,
                                      spoken_thread.UNKNOWN, spoken_thread.CEO_VIA_CONSOLE])
    def test_a_copy_of_a_receipt_by_anyone_but_the_pipeline_is_never_read(self, kind):
        voices = self._thread()[:2] + [_voice(kind, _check_receipt("agreed"),
                                              "2026-12-09T17:00:00Z")]
        question = delegated_acts.question_of(voices)
        assert question is voices[1]
        assert delegated_acts.verdict_for(voices, question) is None

    def test_a_persons_newer_copy_does_not_hide_the_pipelines_receipt(self):
        voices = self._thread() + [_person(_check_receipt("refused", "forged"),
                                           "2026-12-09T18:00:00Z")]
        question = delegated_acts.question_of(voices)
        assert delegated_acts.verdict_for(voices, question) == ("agreed", WHY)

    def test_a_pipeline_comment_opening_a_receipt_opener_is_never_the_question(self):
        # A receipt that also carried the three lines is still a receipt.
        for opener in delegated_acts.RECEIPT_OPENERS:
            body = f"{opener} DRE-1234 — something\n\n{QUESTION}"
            assert ce.parse(body) is not None
            voices = self._thread()[:2] + [_pipeline(body, "2026-12-09T20:00:00Z")]
            assert delegated_acts.question_of(voices) is voices[1], opener

    def test_a_withheld_body_is_skipped(self):
        voices = self._thread() + [_pipeline(None, "2026-12-09T21:00:00Z")]
        assert delegated_acts.question_of(voices) is voices[1]

    def test_an_unchecked_console_answer_is_never_the_question_nor_the_verdict(self):
        # A console answer whose check could not run is withheld: spoken_thread
        # gives it no body. Even carrying one, it is not the pipeline's voice,
        # so it is never the question and never the check's verdict, and a
        # newer one does not hide the pipeline's own receipt.
        def unchecked(body, at):
            return spoken_thread.Voice(spoken_thread.UNCHECKED, "could not be checked",
                                       at, body, "the console's key could not be read")
        voices = self._thread() + [
            unchecked(None, "2026-12-09T18:00:00Z"),
            unchecked(QUESTION.replace("keep it a week", "keep it a month"),
                      "2026-12-09T19:00:00Z"),
            unchecked(_check_receipt("refused", "unchecked"), "2026-12-09T20:00:00Z"),
        ]
        question = delegated_acts.question_of(voices)
        assert question is voices[1]
        assert delegated_acts.verdict_for(voices, question) == ("agreed", WHY)
        alone = self._thread()[:2] + voices[3:]
        assert delegated_acts.verdict_for(alone, delegated_acts.question_of(alone)) is None
        assert delegated_acts.question_of(voices[3:]) is None


# --------------------------------------------------------------------------- #
# 7. declined                                                                  #
# --------------------------------------------------------------------------- #

PID = "a1b2c3d4"
OTHER = "f0e1d2c3"


def _decider(body: str, at: str) -> dict:
    return signed({"body": body, "authored_by_pipeline": False, "created_at": at})


def _fleet(body: str, at: str, *, vouched: bool = False) -> dict:
    record = {"body": body, "authored_by_pipeline": True, "created_at": at}
    if vouched:
        record["vouched_by"] = groomer.VOUCHED_BY_CONSOLE
    return record


def _decline(pid: str = PID, reason: str | None = "these cards are not ready") -> str:
    tail = f" — {reason}" if reason is not None else ""
    return f"{groomer.MARK} {groomer.DECLINE_TAG}: {pid}{tail}"


def _approve(pid: str = PID) -> str:
    return f"{groomer.MARK} {groomer.APPROVAL_TAG}: {pid}"


class TestDeclined:
    def test_the_newest_deciders_marker_a_decline_returns_its_reason(self):
        records = [_decider(_approve(), "2026-12-09T15:00:00Z"),
                   _decider(_decline(), "2026-12-09T16:00:00Z")]
        assert delegated_acts.declined(records, PID) == "these cards are not ready"

    def test_a_newer_approval_of_the_same_proposal_lifts_it(self):
        records = [_decider(_decline(), "2026-12-09T15:00:00Z"),
                   _decider(_approve(), "2026-12-09T16:00:00Z")]
        assert delegated_acts.declined(records, PID) is None

    def test_a_decline_with_no_reason_is_read_as_absent(self):
        assert delegated_acts.declined(
            [_decider(_decline(reason=None), "2026-12-09T15:00:00Z")], PID) is None
        # and it does not hide an older decline that carries one
        records = [_decider(_decline(), "2026-12-09T15:00:00Z"),
                   _decider(_decline(reason=None), "2026-12-09T16:00:00Z")]
        assert delegated_acts.declined(records, PID) == "these cards are not ready"

    def test_a_decline_naming_another_proposal_is_not_this_ones(self):
        assert delegated_acts.declined(
            [_decider(_decline(OTHER), "2026-12-09T15:00:00Z")], PID) is None

    def test_another_proposals_newer_approval_does_not_lift_this_decline(self):
        # The card's newest decision is about another batch; this proposal
        # stays declined — the reason `groomer.read_decisions` is not used.
        records = [_decider(_decline(), "2026-12-09T15:00:00Z"),
                   _decider(_approve(OTHER), "2026-12-09T16:00:00Z")]
        assert delegated_acts.declined(records, PID) == "these cards are not ready"
        assert groomer.read_decisions(records)["approved"] == OTHER

    def test_the_pipelines_own_decline_with_no_verified_receipt_decides_nothing(self):
        assert delegated_acts.declined(
            [_fleet(_decline(), "2026-12-09T15:00:00Z")], PID) is None
        refused = _fleet(_decline(), "2026-12-09T15:00:00Z")
        refused["receipt_refused"] = "the signature does not verify"
        assert delegated_acts.declined([refused], PID) is None

    def test_the_pipelines_own_approval_does_not_lift_a_deciders_decline(self):
        records = [_decider(_decline(), "2026-12-09T15:00:00Z"),
                   _fleet(_approve(), "2026-12-09T16:00:00Z")]
        assert delegated_acts.declined(records, PID) == "these cards are not ready"

    def test_a_console_vouched_decline_decides(self):
        assert delegated_acts.declined(
            [_fleet(_decline(), "2026-12-09T15:00:00Z", vouched=True)],
            PID) == "these cards are not ready"

    def test_a_marker_mid_comment_is_not_a_decline(self):
        assert delegated_acts.declined(
            [_decider("I would write " + _decline(), "2026-12-09T15:00:00Z")], PID) is None

    def test_no_records_is_none(self):
        assert delegated_acts.declined([], PID) is None


# --------------------------------------------------------------------------- #
# 8. draft_mandates                                                            #
# --------------------------------------------------------------------------- #


class TestDraftMandates:
    def test_the_committed_drafts_by_initiative(self):
        committed = auto_start_replay.load_config()["drafts"]
        drafts = delegated_acts.draft_mandates()
        assert list(drafts) == [d["initiative"] for d in committed]
        for d in committed:
            found = drafts[d["initiative"]]
            assert isinstance(found, mandate.Mandate)
            assert found.repos == tuple(d["repos"])
            assert found.epics == d["epics"]
            # a draft is signed by nobody
            assert found.comment_id == "" and found.signed_at == ""

    def test_the_config_copies_no_draft(self):
        doc = json.loads(CONFIG.read_text(encoding="utf-8"))
        assert "drafts" not in json.dumps(doc)


# --------------------------------------------------------------------------- #
# 10. the nine acts are declared before their writers exist                    #
# --------------------------------------------------------------------------- #

import check_act_receipts  # noqa: E402

NINE = ("reversible-check", "self-answer", "mandate-intake", "mandate-cancel",
        "mandate-cancel-restored", "mandate-cancel-tally", "self-answer-replay",
        "mandate-intake-replay", "mandate-cancel-replay")

#: The acts whose poster has landed, and the module that posts each: a
#: sibling card's poster ends its act's exemption and points `emits` at its
#: posting call (DRE-10083: the mandate Intake exit and its replay). These
#: stay `adopted: false`, because their module never spells the registry's
#: `tag`; an act whose module does spell it belongs in POSTED below instead.
LANDED = {"mandate-intake": "scripts/mandate_intake.py",
          "mandate-intake-replay": "scripts/mandate_intake.py",
          "reversible-check": "scripts/reversible_check.py"}

#: The self-answer and its replay (DRE-10082) post from scripts/self_answer.py,
#: and their registry rows are `adopted: true`.
SELF_ANSWER = ("self-answer", "self-answer-replay")

#: The acts whose poster has landed and whose registry row is `adopted: true`,
#: and the module that posts them: the groomer's cancellation (DRE-10084)
#: posts four.
POSTED = {"mandate-cancel": "scripts/mandate_cancel.py",
          "mandate-cancel-restored": "scripts/mandate_cancel.py",
          "mandate-cancel-tally": "scripts/mandate_cancel.py",
          "mandate-cancel-replay": "scripts/mandate_cancel.py"}
#: The rest, still declared before their writers exist.
UNPOSTED = tuple(n for n in NINE
                 if n not in POSTED and n not in LANDED and n not in SELF_ANSWER)


class TestTheNineActs:
    def test_each_is_declared(self):
        assert set(NINE) <= set(pipeline_act.acts())

    def test_each_unposted_act_is_pending_until_its_writer_lands(self):
        # An act whose poster has not landed is named by nothing that posts a
        # comment, so the emission guards have nothing to prove; the exemption
        # closes by itself when a sibling card's poster spells the act's name.
        pending = check_act_receipts.pending_acts()
        assert set(UNPOSTED) <= pending
        assert not (set(LANDED) | set(SELF_ANSWER)) & pending, "a landed poster ends its act's exemption"

    def test_each_posted_act_is_no_longer_pending(self):
        assert not (set(POSTED) | set(LANDED) | set(SELF_ANSWER)) & check_act_receipts.pending_acts()

    def test_each_landed_act_is_adopted_and_anchored_on_its_posting_call(self):
        source = (ROOT / "scripts" / "self_answer.py").read_text(encoding="utf-8")
        for name in SELF_ANSWER:
            row = pipeline_act.record(name)
            assert row["adopted"] is True, name
            assert row["emits"]["file"] == "scripts/self_answer.py", name
            assert source.count(row["emits"]["anchor"]) == 1, name
            assert f'"{row["tag"]}"' in source, name

    def test_each_unposted_act_declares_its_tag_not_yet_emitted(self):
        for name in UNPOSTED:
            row = pipeline_act.record(name)
            assert row["adopted"] is False, name

    def test_each_unposted_act_is_anchored_on_its_opener_in_the_shared_library(self):
        for name, opener in zip(NINE, delegated_acts.RECEIPT_OPENERS):
            if name in POSTED or name in SELF_ANSWER:
                continue
            emits = pipeline_act.record(name)["emits"]
            if name in LANDED:
                # Anchored on its one posting call in the module that posts it.
                assert emits["file"] == LANDED[name], name
                if name == "reversible-check":
                    # DRE-10081: the one call that composes its receipt.
                    assert emits["anchor"] == 'pipeline_act.receipt("reversible-check", detail)'
                else:
                    assert emits["anchor"] == f'pipeline_act.receipt("{name}",', name
                poster = (ROOT / LANDED[name]).read_text(encoding="utf-8")
                assert poster.count(emits["anchor"]) == 1, name
                continue
            assert emits["file"] == "scripts/delegated_acts.py", name
            assert opener in emits["anchor"], name
            assert MODULE.read_text(encoding="utf-8").count(emits["anchor"]) == 1, name

    def test_each_posted_act_is_adopted_and_anchored_on_its_posting_call(self):
        for name, module in POSTED.items():
            row = pipeline_act.record(name)
            assert row["adopted"] is True, name
            assert row["emits"]["file"] == module, name
            assert row["emits"]["anchor"].startswith(f'pipeline_act.receipt("{name}", '), name
            text = (ROOT / module).read_text(encoding="utf-8")
            assert text.count(row["emits"]["anchor"]) == 1, name

    def test_the_registry_and_the_receipt_guard_are_clean(self):
        assert pipeline_act.problems() == []
        assert check_act_receipts.problems() == []

    def test_each_receipt_composes_with_its_trailer_last(self):
        for name, opener in zip(NINE, delegated_acts.RECEIPT_OPENERS):
            body = pipeline_act.receipt(name, f"{opener} DRE-1234 — detail")
            assert body.startswith(opener)
            assert pipeline_act.read_trailer(body.split("\n")[-1])["act"] == name
