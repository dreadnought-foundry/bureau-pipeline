"""DRE-13620: on a private fix, the automatic comments say the verdict and nothing else.

`scripts/private_fix.py` is the one place that holds the rule: which pull
request is a private fix, and what is left of a comment on one. These tests
cover both. `test_private_fix_wiring.py` runs the steps that call it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import private_fix as pf  # noqa: E402

SHA = "a" * 40
CONTENT = "b" * 64
RUN = "https://github.com/o/r/actions/runs/1"
REASON = "the made-up door opens without a key"
CARD = {"title": "a card", "description": "about something", "comments": []}
PULL = {"title": "fix(DRE-1): something", "body": "Some words."}


# --- which pull request is private ------------------------------------------------


@pytest.mark.parametrize("words", [
    "Security fix, details in chat",
    "fix(DRE-1): security fix, details in chat",
    "SECURITY FIX, DETAILS IN CHAT.",
    "Security fix - details in chat",
    "Security fix: details in chat",
    "Security fix details\n in chat",
    "**Security fix**, details in chat",
])
def test_the_words_are_found_however_they_are_written(words):
    assert pf.says_so(words)


@pytest.mark.parametrize("words", [
    "", "fix(DRE-1): a security fix", "details in chat", "a chat about a security fix"])
def test_other_words_are_not(words):
    assert not pf.says_so(words)


def test_an_ordinary_pull_request_is_not_private():
    assert pf.decide(PULL, card="DRE-1", read_card=lambda: CARD) == pf.ORDINARY


@pytest.mark.parametrize("where", ["title", "body"])
def test_the_words_in_the_title_or_the_text_are_enough(where):
    pull = {**PULL, where: "Security fix, details in chat"}

    def never():
        raise AssertionError("the card was read though the answer was known")

    assert pf.decide(pull, card="DRE-1", read_card=never) == pf.PRIVATE


@pytest.mark.parametrize("where", ["title", "description"])
def test_words_forgotten_in_the_title_but_standing_on_the_card_are_enough(where):
    card = {**CARD, where: "Security fix, details in chat"}
    assert pf.decide(PULL, card="DRE-1", read_card=lambda: card) == pf.PRIVATE


@pytest.mark.parametrize("pull", [None, {}, {"title": "", "body": "x"}, {"title": "x"}])
def test_a_pull_request_that_cannot_be_read_gets_the_short_comment(pull):
    assert pf.decide(pull, card="", read_card=lambda: CARD) == pf.PULL_UNREAD


@pytest.mark.parametrize("card", [None, {}, {"description": "x"}])
def test_a_card_that_cannot_be_read_gets_the_short_comment(card):
    assert pf.decide(PULL, card="DRE-1", read_card=lambda: card) == pf.CARD_UNREAD


def test_a_pull_request_without_a_card_is_judged_by_its_own_words():
    def never():
        raise AssertionError("there is no card to read")

    assert pf.decide(PULL, card="", read_card=never) == pf.ORDINARY


def test_the_card_is_asked_for_over_about_two_minutes():
    waits, answers = [], [None, RuntimeError("down"), None, None, CARD]

    def read():
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    assert pf.read_patiently(read, wait=waits.append) == CARD
    assert 100 <= sum(waits) <= 140


def test_it_gives_up_after_that():
    calls = []
    assert pf.read_patiently(lambda: calls.append(1), wait=lambda _s: None) is None
    assert len(calls) == len(pf.WAITS) + 1


def test_the_command_says_one_word_and_never_the_words_it_read(capsys, monkeypatch):
    monkeypatch.setattr(pf, "read_pull", lambda repo, pr: {
        "title": "Security fix, details in chat", "body": REASON})
    assert pf.main(["settle", "--repo", "o/r", "--pr", "1"]) == 0
    assert capsys.readouterr().out == "private=private\n"


# --- what is left of a comment ----------------------------------------------------


def _verdict(word: str, extra: str = "", marker: str = "🔎 QA Critic", content: str = CONTENT) -> str:
    tail = f" content:{content}" if content else ""
    return f"{marker} — VERDICT: {word}{extra} @{SHA}{tail}\n\n## Findings\n\n{REASON}\n"


@pytest.mark.parametrize("marker, word", [
    ("🔎 QA Critic", "APPROVE"), ("🔎 QA Critic", "REQUEST_CHANGES"),
    ("🧪 QA Verifier", "PASS"), ("🧪 QA Verifier", "FAIL"), ("🧪 QA Verifier", "SKIP")])
@pytest.mark.parametrize("content", [CONTENT, ""])
def test_the_first_line_stays_and_one_sentence_follows(marker, word, content):
    full = _verdict(word, marker=marker, content=content)
    short = pf.shorten(full, pf.PRIVATE, RUN)
    lines = short.splitlines()
    assert lines[0] == full.splitlines()[0]
    assert lines[1] == "" and len(lines) == 5
    assert REASON not in short
    if word in ("APPROVE", "PASS", "SKIP"):  # nothing failed
        assert lines[2] == "<!-- private-fix-comment: private -->"
        assert lines[4] == "Private fix. What the check found is on the card."
    else:
        assert lines[4].startswith("Private fix.")
        assert RUN in lines[4] and "The reason is on the card." in lines[4]


def test_a_known_cause_stays_on_the_first_line():
    full = _verdict("REQUEST_CHANGES", " cause:defect")
    assert pf.shorten(full, pf.PRIVATE, RUN).splitlines()[0] == full.splitlines()[0]


@pytest.mark.parametrize("content", [CONTENT, ""])
def test_the_merge_step_goes_on_after_nothing_serious_as_it_does_on_any_change(content):
    """`serious:no` stays, so the short comment decides what the full one does."""
    import merge_gate

    full = _verdict("REQUEST_CHANGES", " cause:unmet-criteria serious:no", content=content)
    short = pf.shorten(full, pf.PRIVATE, RUN)
    assert short.splitlines()[0] == full.splitlines()[0]
    assert REASON not in short
    for body in (full, short):
        assert merge_gate.evaluate_serious([{"body": body, "user": {"login": "qa"}}], "qa") is None


@pytest.mark.parametrize("case", [c for c in pf.CASES if c not in (pf.ORDINARY, pf.PRIVATE)])
def test_the_merge_step_waits_when_what_was_found_is_on_no_card(case):
    """The branch names a card that doesn't exist, or nobody could read it."""
    import merge_gate

    full = _verdict("REQUEST_CHANGES", " cause:unmet-criteria serious:no")
    short = pf.shorten(full, case, RUN)
    assert "serious" not in short and REASON not in short
    held = merge_gate.evaluate_serious([{"body": short, "user": {"login": "qa"}}], "qa")
    assert held is not None and held.action == "hold"


@pytest.mark.parametrize("extra", [
    " cause:defect serious:yes",
    " cause:defect",
    " serious:no",
    " cause:defect serious:maybe",
    " cause:defect serious:no serious:yes",
    f" cause:defect serious:no {REASON}",
])
def test_anything_but_nothing_serious_still_waits_and_shows_no_such_word(extra):
    import merge_gate

    short = pf.shorten(_verdict("REQUEST_CHANGES", extra), pf.PRIVATE, RUN)
    assert "serious" not in short and REASON not in short
    held = merge_gate.evaluate_serious([{"body": short, "user": {"login": "qa"}}], "qa")
    assert held is not None and held.action == "hold"


@pytest.mark.parametrize("extra", [
    f" — {REASON}", f" cause:{REASON.replace(' ', '-')}", f" cause:defect ({REASON})"])
def test_a_reason_on_the_first_line_is_dropped_and_the_commit_stays(extra):
    short = pf.shorten(_verdict("FAIL", extra, "🧪 QA Verifier"), pf.PRIVATE, RUN)
    assert "made-up" not in short
    first = short.splitlines()[0]
    assert first.startswith("🧪 QA Verifier — VERDICT: FAIL ")
    assert first.endswith(f"@{SHA} content:{CONTENT}")


def test_a_word_no_verdict_has_is_not_repeated():
    short = pf.shorten(_verdict("MADE_UP_DOOR"), pf.PRIVATE, RUN)
    assert "MADE_UP" not in short and "VERDICT:" not in short


def test_a_first_line_that_is_the_reviewers_own_prose_is_replaced():
    short = pf.shorten(f"🔎 QA Critic — {REASON} @{SHA}\n\nVERDICT: APPROVE\n", pf.PRIVATE, RUN)
    assert "made-up" not in short and "VERDICT:" not in short
    assert short.startswith("🔎 QA Critic ")


def test_the_merge_gate_reads_the_short_comment_as_it_reads_the_full_one():
    import merge_gate

    for marker, words in ((merge_gate.CRITIC_MARKER, ("APPROVE", "REQUEST_CHANGES")),
                          (merge_gate.VERIFIER_MARKER, ("PASS", "FAIL", "SKIP"))):
        badge = "🔎" if marker == merge_gate.CRITIC_MARKER else "🧪"
        for word in words:
            full = _verdict(word, marker=f"{badge} {marker}")
            for case in (pf.PRIVATE, pf.CARD_UNREAD, pf.PULL_UNREAD):
                a, b = (merge_gate.first_line(x) for x in (full, pf.shorten(full, case, RUN)))
                assert merge_gate.verdict_token(a, marker) == merge_gate.verdict_token(b, marker) == word
                assert merge_gate.verdict_sha(a) == merge_gate.verdict_sha(b) == SHA


def test_a_held_verdict_keeps_the_two_lines_the_sweep_reads():
    import held_verdict
    import verdict_evidence

    held = verdict_evidence.Defect("made-up", REASON, REASON)
    hold = verdict_evidence.hold_message([held], REASON) + "\n\n" + held_verdict.footer(SHA, "12", "1") + "\n"
    short = pf.shorten(hold, pf.PRIVATE, RUN)
    assert REASON not in short
    assert short.splitlines()[0] == hold.splitlines()[0]
    assert held_verdict.read(short, "") == held_verdict.read(hold, "")._replace(finding="", missing="")


def test_a_hold_line_with_more_on_it_is_dropped():
    full = _verdict("FAIL") + f"\n🧷 evidence-hold @{SHA} · {REASON}\n"
    assert REASON not in pf.shorten(full, pf.PRIVATE, RUN)


def _accepting(*lines: str) -> str:
    return _verdict("APPROVE") + "\n" + "\n".join(lines) + "\n"


RECORDS = "agent/DRE-1-proof-record"


def _diff(path: str, text: str) -> str:
    return (f"diff --git a/{path} b/{path}\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n"
            + "\n".join("+" + line for line in text.splitlines()))


@pytest.mark.parametrize("case", [pf.PRIVATE, pf.CARD_UNREAD, pf.PULL_UNREAD])
def test_an_accepted_proof_row_still_counts_and_the_reason_is_not_shown(case):
    import proof_record
    from test_proof_checker_acceptance import CRITERION, RECORD, acceptance

    full = _accepting(acceptance().replace("reason: The card", f"reason: {REASON}. The card"))
    short = pf.shorten(full, case, RUN, lambda: (RECORDS, _diff("docs/a.md", RECORD)))
    assert REASON not in short and "board versus the API" not in short
    record = proof_record.Record("docs/a.md", RECORD, "")
    for body in (full, short):
        assert proof_record.shortfall(record, {"body": body, "url": "https://github.com/o/r/pull/1#issuecomment-1"}, ()) is None
    assert proof_record._cut(CRITERION, 70) in short


@pytest.mark.parametrize("wrong", ["criterion", "seen"])
def test_an_accepted_row_that_is_not_in_the_change_is_left_out(wrong):
    """The reviewer writes the quotes, so each has to stand in the public change."""
    from test_proof_checker_acceptance import RECORD, acceptance

    short = pf.shorten(_accepting(acceptance(**{wrong: REASON})), pf.PRIVATE, RUN,
                       lambda: (RECORDS, _diff("docs/a.md", RECORD)))
    assert REASON not in short and "proof-row-accepted" not in short


def test_a_provisional_part_keeps_its_record_without_the_reasoning():
    import parts_review

    line = f"{parts_review.PROVISIONAL_MARK} `Notice` at `src/Notice.tsx` — reasoning: {REASON}"
    diff = _diff("src/Notice.tsx", "export function Notice() {}")
    short = pf.shorten(_accepting(line), pf.CARD_UNREAD, RUN, lambda: ("agent/DRE-1-x", diff))
    [part] = parts_review.provisional_records(short)
    assert (part.name, part.path) == ("Notice", "src/Notice.tsx") and REASON not in short
    for other in (line.replace("`Notice`", f"`{REASON}`"), line.replace("src/Notice.tsx", REASON)):
        assert REASON not in pf.shorten(_accepting(other), pf.PRIVATE, RUN, lambda: ("agent/DRE-1-x", diff))


def test_the_change_is_read_only_for_such_a_line_and_only_on_an_approval(monkeypatch):
    from test_proof_checker_acceptance import RECORD, acceptance

    def never() -> tuple:
        raise AssertionError("nobody needs the change")

    pf.shorten(_verdict("APPROVE"), pf.PRIVATE, RUN, never)
    assert "proof-row" not in pf.shorten(_verdict("REQUEST_CHANGES") + acceptance(), pf.PRIVATE, RUN, never)

    def fails() -> tuple:
        raise OSError(REASON)

    monkeypatch.setattr(pf, "WAITS", (0,))  # asked twice
    with pytest.raises(RuntimeError) as said:  # the posting step then says so, and goes red
        pf.shorten(_accepting(acceptance()), pf.PRIVATE, RUN, fails)
    assert REASON not in str(said.value)
    answers = iter([None, (RECORDS, _diff("docs/a.md", RECORD))])
    assert "proof-row" in pf.shorten(_accepting(acceptance()), pf.PRIVATE, RUN, lambda: next(answers))


def test_a_line_nobody_can_read_keeps_the_badge_of_the_check_that_posts_it():
    assert pf.shorten(REASON, pf.PRIVATE, RUN).startswith("🔎 QA Critic left")
    tester = pf.shorten(REASON, pf.PRIVATE, RUN, by="tester")
    assert tester.startswith("🧪 QA Verifier left") and "NOT a feature rejection" in tester.splitlines()[0]


def test_the_two_lines_stay_only_where_something_reads_them():
    import parts_review
    from test_proof_checker_acceptance import RECORD, acceptance

    diff = _diff("docs/a.md", RECORD)
    for branch in ("agent/DRE-1-x", ""):
        assert "proof-row" not in pf.shorten(_accepting(acceptance()), pf.PRIVATE, RUN, lambda: (branch, diff))
    for other in (diff.replace("\n+", "\n-"), diff.replace("\n+", "\n ")):  # only what the change adds
        assert "proof-row" not in pf.shorten(_accepting(acceptance()), pf.PRIVATE, RUN, lambda: (RECORDS, other))
    code = _diff("src/a.tsx", "const x = door.open(true); function Notices() {}")
    for name in ("door.open(true)", "x", "Notice"):  # a part's whole name and nothing else
        line = f"{parts_review.PROVISIONAL_MARK} `{name}` at `src/a.tsx` — reasoning: x"
        assert "part-provisional" not in pf.shorten(_accepting(line), pf.PRIVATE, RUN, lambda: (RECORDS, code))


def test_only_the_hidden_mark_in_its_own_place_makes_a_comment_a_short_one():
    short = pf.shorten(_verdict("REQUEST_CHANGES"), pf.CARD_UNREAD, RUN)
    assert pf.is_short(short) and pf.unread(short)
    words = [line for line in short.splitlines()[1:] if line]
    # A review that quotes the sentence, or the mark itself, is an ordinary one.
    for quoted in ("\n".join(words), "> " + words[0], f"```\n{words[0]}\n```", words[0]):
        ordinary = _verdict("REQUEST_CHANGES") + "\n" + quoted + "\n"
        assert not pf.is_short(ordinary) and not pf.unread(ordinary) and not pf.findings_withheld(ordinary)
    assert not pf.is_short(short.replace("card-unread", "made-up"))
    assert not pf.is_short("") and not pf.is_short(None)


@pytest.mark.parametrize("word", ["APPROVE", "REQUEST_CHANGES"])
def test_each_case_says_honestly_what_it_is(word):
    card = pf.shorten(_verdict(word), pf.CARD_UNREAD, RUN)
    pull = pf.shorten(_verdict(word), pf.PULL_UNREAD, RUN)
    assert "The card couldn't be read, so the findings aren't shown here." in card
    assert "The pull request couldn't be read, so the findings aren't shown here." in pull
    for short in (card, pull):
        assert "Private fix" not in short and REASON not in short
        assert "Run the review again" in short
        assert pf.findings_withheld(short)
    assert not pf.findings_withheld(pf.shorten(_verdict(word), pf.PRIVATE, RUN))
    assert not pf.findings_withheld(_verdict(word))


@pytest.mark.parametrize("case", pf.CASES[1:])
def test_only_the_pipeline_puts_a_mark_in_its_place(tmp_path, monkeypatch, case):
    monkeypatch.setattr(pf, "case_of", lambda *a, **k: pf.ORDINARY)
    path = tmp_path / "c.md"
    path.write_text(pf.shorten(f"🔎 QA Critic — VERDICT: APPROVE @{SHA}\n", case, RUN) + REASON, encoding="utf-8")
    was = path.read_text(encoding="utf-8")
    assert pf.mark_of(was) == case
    assert pf.main(["shorten", "--repo", "o/r", "--pr", "1", "--card", "", "--file", str(path),
                    "--run-url", RUN, "--settled", pf.ORDINARY]) == 0
    now = path.read_text(encoding="utf-8")
    assert pf.mark_of(now) == "" and now.replace("`", "") == was


def test_an_ordinary_comment_is_left_byte_for_byte(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pf, "read_pull", lambda repo, pr: PULL)
    monkeypatch.setenv("PRIVATE_CASE", "no")
    full = _verdict("REQUEST_CHANGES").replace("\n", "\r\n").encode() + b"\xff no newline"
    f = tmp_path / "c.md"
    f.write_bytes(full)
    assert pf.main(["shorten", "--file", str(f), "--repo", "o/r", "--pr", "1",
                    "--run-url", RUN]) == 0
    assert f.read_bytes() == full
    assert capsys.readouterr().out == "private=no\n"


# --- the medic ----------------------------------------------------------------------


def test_the_medics_words_are_replaced(tmp_path):
    report, question, choices = (tmp_path / n for n in ("r.md", "q.json", "c.json"))
    report.write_text(REASON)
    question.write_text(json.dumps({"finding": REASON}))
    choices.write_text(json.dumps({"context": REASON}))
    pf.quiet_medic(pf.PRIVATE, RUN, report=report, question=question, choices=choices)
    assert "Private fix." in report.read_text() and RUN in report.read_text()
    json.loads(question.read_text())
    assert REASON not in report.read_text() + question.read_text()
    assert not choices.exists()


def test_the_medics_fixed_question_passes_its_own_screen(tmp_path):
    """The fixed words must be ones the medic's next step can use."""
    import subprocess

    report, question = tmp_path / "r.md", tmp_path / "q.json"
    pf.quiet_medic(pf.PRIVATE, RUN, report=report, question=question,
                   choices=tmp_path / "none.json")
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts/medic_next_step.py"), "finding",
         "--report", str(report)], capture_output=True, text=True)
    assert done.returncode == 0 and "Private fix" in done.stdout


WORDS = "Security fix, details in chat"
OPEN = {**PULL, "branch": "agent/DRE-1-x"}


@pytest.fixture
def github(monkeypatch):
    """What GitHub and Linear answer; None is a read that failed."""
    said = {"branch": [], "commit": [], "message": "fix: x (#1)", "card": CARD}
    monkeypatch.setattr(pf, "read_pulls_of_branch", lambda repo, b: said["branch"])
    monkeypatch.setattr(pf, "read_pulls_of_commit", lambda repo, sha: said["commit"])
    monkeypatch.setattr(pf, "read_commit", lambda repo, sha: said["message"])
    monkeypatch.setattr(pf, "read_pull", lambda repo, pr: said.get(int(pr)))
    monkeypatch.setattr(pf, "read_card", lambda card: said["card"])
    monkeypatch.setattr(pf.time, "sleep", lambda s: None)
    monkeypatch.setattr(pf, "WAITS", ())
    return said


@pytest.mark.parametrize("event, branch, answers, card, words, want", [
    ("pull_request", "agent/DRE-1-x", {"branch": [OPEN]}, "", "", "no"),
    ("pull_request", "x", {}, "", "", "pull-unread"),  # its own pull request isn't found
    ("pull_request", "agent/DRE-1-x", {"card": pf.NO_SUCH_CARD, "branch": [OPEN]}, "", "", "card-missing"),
    ("pull_request", "agent/DRE-1-x", {"branch": [{**OPEN, "title": WORDS}]}, "", "", "private"),
    ("pull_request", "agent/DRE-1-x", {"branch": [OPEN], "card": {**CARD, "title": WORDS}}, "", "", "private"),
    ("pull_request", "agent/DRE-1-x", {"branch": None}, "", "", "pull-unread"),
    ("pull_request", "agent/DRE-1-x", {"branch": [OPEN], "card": None}, "", "", "card-unread"),
    ("push", "main", {"commit": [OPEN]}, "", "", "no"),
    ("push", "main", {"commit": [{**OPEN, "body": WORDS}]}, "", "", "private"),
    ("push", "main", {"commit": [OPEN], "card": {**CARD, "description": WORDS}}, "", "", "private"),
    ("push", "main", {"message": WORDS}, "", "", "private"),
    ("push", "main", {"commit": None}, "", "", "pull-unread"),
    ("push", "main", {"message": None}, "", "", "pull-unread"),
    # A run that belongs to no pull request: a card, or its own words.
    ("workflow_dispatch", "main", {"card": {**CARD, "title": WORDS}}, "DRE-1", "", "private"),
    ("issue_comment", "main", {}, "", f"title: {WORDS}", "private"),
    ("schedule", "main", {}, "", "", "no"),
    # A test run's log quotes the words of a test, and isn't about a private fix.
    ("pull_request", "agent/DRE-1-x", {"branch": [OPEN]}, "", f"test_x[{WORDS}]", "no"),
    ("push", "main", {"commit": [OPEN]}, "", f"test_x[{WORDS}]", "no"),
])
def test_a_failed_run_is_private_when_its_change_is(github, event, branch, answers, card, words, want):
    github.update(answers)
    assert pf.decide_run("o/r", event=event, branch=branch, default="main", sha=SHA,
                         card=card, words=words) == want


# --- the reads ----------------------------------------------------------------------


def test_a_pull_request_without_a_text_is_an_ordinary_one(monkeypatch):
    """GitHub answers null for it, which is not a failed read."""
    monkeypatch.setattr(pf, "_gh_json", lambda path: {"title": "a", "body": None, "head": {"ref": "x"}})
    assert pf.decide(pf.read_pull("o/r", "1"), card="", read_card=lambda: None) == pf.ORDINARY


def test_the_runs_own_snapshot_of_the_card_holds_its_title():
    import card_snapshot

    node = {"identifier": "DRE-1", "title": "a title", "description": None}
    taken = card_snapshot._snapshot(node, "linear")
    assert pf._card_case(taken) == pf.ORDINARY
    assert pf._card_case(card_snapshot._snapshot({**node, "title": WORDS}, "door")) == pf.PRIVATE


@pytest.mark.parametrize("settled, now, want", [
    ("no", "no", "no"), ("no", "private", "private"),
    ("no", "card-unread", "card-unread"), ("no", "pull-unread", "pull-unread"),
    ("card-unread", "no", "no"), ("card-unread", "card-unread", "card-unread"),
    ("pull-unread", "private", "private"), ("private", "no", "private"),
])
def test_it_asks_once_more_before_it_posts(monkeypatch, settled, now, want):
    monkeypatch.setattr(pf, "case_of", lambda *a, **k: now)
    assert pf.once_more(settled, "o/r", "1", "DRE-1") == want


def test_an_outage_of_a_minute_costs_an_ordinary_review_nothing(monkeypatch):
    """Each read is tried for about two minutes before the answer is "can't tell"."""
    waited, answers = [], iter([None, None, None, {"title": "a card", "description": ""}])
    patiently = pf.read_patiently
    monkeypatch.setattr(pf, "read_patiently", lambda read: patiently(read, wait=waited.append))
    monkeypatch.setattr(pf, "read_pull", lambda *_: dict(PULL))
    monkeypatch.setattr(pf, "read_card", lambda _card: next(answers))
    assert pf.once_more(pf.ORDINARY, "o/r", "1", "DRE-1") == pf.ORDINARY
    assert waited == [10, 20, 30]


def test_a_status_the_pipeline_wrote_itself_waits_for_nothing(monkeypatch):
    monkeypatch.setattr(pf, "read_patiently", lambda _read: pytest.fail("it waited"))
    monkeypatch.setattr(pf, "read_pull", lambda *_: None)
    assert pf.once_more(pf.ORDINARY, "o/r", "1", "DRE-1", patient=False) == pf.PULL_UNREAD


@pytest.mark.parametrize("env, want", [
    ({}, "no"), ({"PRIVATE_CASE": "no"}, "no"), ({"PRIVATE_CASE": "private"}, "private"),
    ({"PRIVATE_CASE": ""}, "pull-unread"), ({"PRIVATE_CASE": "what"}, "pull-unread")])
def test_a_settling_step_that_failed_means_it_cannot_tell(env, want):
    assert pf.settled_case(env) == want


@pytest.mark.parametrize("workflow, want", [
    ("QA Review", "run-unnamed"), ("Verify", "run-unnamed"), ("agent fix", "run-unnamed"),
    ("Agent Task", "no"), ("Nightly Watch", "no")])
@pytest.mark.parametrize("card", ["", "DRE-1"])
def test_a_check_started_by_hand_belongs_to_a_pull_request_nobody_named(github, workflow, want, card):
    assert pf.decide_run("o/r", event="workflow_dispatch", branch="main", default="main", sha=SHA,
                         card=card, workflow=workflow) == want


@pytest.mark.parametrize("pull, card, want", [
    (OPEN, CARD, "no"), ({**OPEN, "title": WORDS}, CARD, "private"),
    (OPEN, {**CARD, "title": WORDS}, "private"), (OPEN, None, "card-unread"),
    (OPEN, pf.NO_SUCH_CARD, "card-missing"), (None, CARD, "pull-unread")])
@pytest.mark.parametrize("workflow", ["Agent Fix", "QA Review"])
@pytest.mark.parametrize("event", ["workflow_dispatch", "issue_comment"])
@pytest.mark.parametrize("titled", ["", " #12"])
def test_the_runs_title_names_its_pull_request(github, workflow, event, pull, card, want, titled):
    github.update({12: pull, "card": card})
    assert pf.decide_run("o/r", event=event, branch="main", default="main", sha=SHA, card="",
                         workflow=workflow + titled, title=f"{workflow} #12") == want


@pytest.mark.parametrize("name", ["QA Review #12", "Verify #12", "agent fix #12"])
def test_a_titled_name_is_still_a_check_of_a_pull_request(github, name):
    assert pf.decide_run("o/r", event="workflow_dispatch", branch="main", default="main", sha=SHA,
                         card="DRE-1", workflow=name) == "run-unnamed"


@pytest.mark.parametrize("name, bare", [
    ("Agent Fix #12", "Agent Fix"), (" Agent Fix #12 ", "Agent Fix"), ("Agent Fix", "Agent Fix"),
    ("Agent Fix #12 again", "Agent Fix #12 again"), ("Agent Fix #", "Agent Fix #"), ("", ""), (None, "")])
def test_only_a_number_at_the_end_is_dropped(name, bare):
    assert pf.untitled(name) == bare


@pytest.mark.parametrize("title", [
    "", "Agent Fix", "Agent Fix #", "Agent Fix #0", "Agent Fix #12 again", "see Agent Fix #12",
    "Agent Fix #12\n", "QA Review #12", "#12"])
def test_any_other_title_names_none(github, title):
    github[12] = OPEN
    assert pf.decide_run("o/r", event="workflow_dispatch", branch="main", default="main", sha=SHA,
                         card="", workflow="Agent Fix", title=title) == "run-unnamed"


@pytest.mark.parametrize("case, says", [
    (pf.CARD_UNREAD, "The card couldn't be read"), (pf.PULL_UNREAD, "The pull request couldn't be read"),
    (pf.CARD_MISSING, "names doesn't exist"), (pf.RUN_UNNAMED, "doesn't name its pull request")])
def test_the_medics_fixed_words_say_which_it_was(tmp_path, case, says):
    report, question = tmp_path / "r.md", tmp_path / "q.json"
    pf.quiet_medic(case, RUN, report=report, question=question, choices=tmp_path / "none.json")
    for text in (report.read_text(), json.loads(question.read_text())["finding"]):
        assert says in text and "Private fix" not in text


def test_a_check_that_waits_for_linear_says_so_and_is_no_verdict():
    import merge_gate

    for case in (pf.CARD_UNREAD, pf.CARD_UNWRITTEN):
        said = pf.unwritten("critic", RUN, case)
        assert "\n\nWaiting for Linear, " in said
        assert merge_gate.verdict_token(merge_gate.first_line(said), merge_gate.CRITIC_MARKER) is None
    assert "Linear" not in pf.unwritten("critic", RUN, pf.PULL_UNREAD)


# --- a card that doesn't exist ---------------------------------------------------------


def test_a_card_that_does_not_exist_is_asked_for_once(monkeypatch):
    import card_snapshot

    asked = []
    monkeypatch.setattr(card_snapshot.bureau_read, "mode", lambda: "off")
    monkeypatch.setattr(card_snapshot, "_from_linear", lambda c: asked.append(c))
    monkeypatch.setattr(pf, "read_pull", lambda repo, pr: OPEN)
    monkeypatch.setattr(pf.time, "sleep", lambda s: pytest.fail("it waited for a card that doesn't exist"))
    assert pf.case_of("o/r", "1", patient=True) == pf.CARD_MISSING
    assert asked == ["DRE-1"]


def test_a_card_that_cannot_be_read_now_is_not_called_missing(monkeypatch):
    import card_snapshot

    def held(card):
        raise card_snapshot.bureau_read.ReadUnknown("a hold", skip=True)

    monkeypatch.setattr(card_snapshot.bureau_read, "mode", lambda: "on")
    monkeypatch.setattr(card_snapshot, "_door", held)
    monkeypatch.setattr(pf, "WAITS", ())
    assert pf._card_case(pf.read_patiently(lambda: pf.read_card("DRE-1"))) == pf.CARD_UNREAD


def test_the_comment_says_that_the_card_does_not_exist():
    said = pf.shorten(_verdict("REQUEST_CHANGES"), pf.CARD_MISSING, RUN)
    assert "doesn't exist" in said and "couldn't be read" not in said
    assert pf.findings_withheld(said) and pf.is_short(said)
    assert not pf.unread(said)  # reading it again gives the same answer
    for case in (pf.CARD_UNREAD, pf.PULL_UNREAD):
        assert pf.unread(pf.shorten(_verdict("REQUEST_CHANGES"), case, RUN))
    assert not pf.unread(pf.shorten(_verdict("REQUEST_CHANGES"), pf.PRIVATE, RUN))


# --- what is asked for ------------------------------------------------------------------


@pytest.mark.parametrize("branch, sent", [
    ("agent/DRE-1-x", "agent%2FDRE-1-x"), ("a&state=closed#x", "a%26state%3Dclosed%23x")])
def test_a_branch_name_never_changes_the_question(monkeypatch, branch, sent):
    asked = []
    monkeypatch.setattr(pf, "_gh_json", lambda path: asked.append(path) or [])
    pf.read_pulls_of_branch("o/r", branch)
    assert asked == [f"repos/o/r/pulls?state=all&per_page=100&head=o:{sent}"]
