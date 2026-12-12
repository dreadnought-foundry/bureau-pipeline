"""RED-first tests: a question parked for the CEO can carry a reversible mark (DRE-9961).

`console_escalation` renders the three Green Light lines — Finding, Question,
Recommendation (DRE-3908). This card adds an optional fourth line after them,

    ⏪ Reversible: asked — <why>
    ⏪ Reversible: agreed — <why>

and ONE reader, `reversible(text)`, that answers "is this question
reversible?" conservatively: yes only for the `agreed` form with a why. The
card ships the format and the reader and no writer, and nothing acts on the
mark: a marked question parks for the CEO exactly as an unmarked one does.

WHAT THIS PINS, one section per acceptance criterion:

  1. `render` writes the mark after the three lines for `asked` and `agreed`,
     and `parse` reads both states and their whys back.
  2. A record with no mark renders the three lines byte for byte as before
     (a literal string), and `reversible` reads it as False.
  3. `reversible` is True only for `agreed` with a why.
  4. `split` lifts the mark line with the three; `problems` names an unknown
     state word and a missing why, and nothing for a body with no mark.
  5. The CLI renders `--reversible asked` and refuses `--reversible agreed`.
  6. `blocker_ask` parks a marked question exactly as an unmarked one.
  7. No other script references the mark's names but the delegated acts'
     library, which reads the check's receipt (DRE-10079), and the
     self-answer act, whose conditions read the mark (DRE-10082) — and
     nothing at all reads a mark through `reversible()` but the module itself.
  8. The module commits no email address and no UUID.
  9. The third state, `refused` (DRE-10079): `parse`, `split` and `problems`
     read it as known, `reversible()` reads it False, neither `render` writes
     it, and `mark_state` is the public name of the one-line reader.

Run: cd bureau-pipeline && python3 -m pytest tests/test_console_escalation_reversible.py -v
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import blocker_ask  # noqa: E402
import console_escalation as ce  # noqa: E402
import lane_contract  # noqa: E402
import linear_ops  # noqa: E402

SCRIPT = ROOT / "scripts" / "console_escalation.py"
SCRIPTS = ROOT / "scripts"

FINDING = "Two customers still pull the old export."
QUESTION = "Retire it now, or keep it a week?"
RECOMMENDATION = "Keep it a week"
WHY = "the customers need notice."
REVERSIBLE_WHY = "the export can be switched back on in a minute."

#: What the module rendered for this record before DRE-9961, byte for byte.
THREE_LINES = (
    "🔎 Finding: Two customers still pull the old export.\n"
    "❓ Question: Retire it now, or keep it a week?\n"
    "💡 Recommendation: Keep it a week — the customers need notice."
)


def _esc(**kwargs) -> ce.Escalation:
    return ce.Escalation(FINDING, QUESTION, RECOMMENDATION, WHY, **kwargs)


def _mark(state: str, why: str = REVERSIBLE_WHY) -> str:
    return f"⏪ Reversible: {state} — {why}"


# --------------------------------------------------------------------------- #
# the contract's names                                                         #
# --------------------------------------------------------------------------- #


def test_the_contract_names_byte_for_byte():
    assert ce.REVERSIBLE_PREFIX == "⏪ Reversible:"
    assert ce.REVERSIBLE_ASKED == "asked"
    assert ce.REVERSIBLE_AGREED == "agreed"
    assert ce.REVERSIBLE_REFUSED == "refused"
    esc = ce.Escalation("f", "q", None, "w")
    assert esc.reversible == ""
    assert esc.reversible_why == ""


# --------------------------------------------------------------------------- #
# 1. render and parse, both states                                             #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("state", ["asked", "agreed"])
def test_render_writes_the_mark_after_the_three_lines(state):
    body = ce.render(_esc(reversible=state, reversible_why=REVERSIBLE_WHY))
    assert body == f"{THREE_LINES}\n{_mark(state)}"
    assert body.split("\n")[3].startswith(ce.REVERSIBLE_PREFIX)


@pytest.mark.parametrize("state", ["asked", "agreed"])
def test_parse_reads_the_state_and_its_why_back(state):
    esc = _esc(reversible=state, reversible_why=REVERSIBLE_WHY)
    back = ce.parse(ce.render(esc))
    assert back.reversible == state
    assert back.reversible_why == REVERSIBLE_WHY
    assert back == esc


def test_the_mark_separator_is_the_modules_own():
    body = ce.render(_esc(reversible="asked", reversible_why="w"))
    assert body.split("\n")[3] == (
        f"{ce.REVERSIBLE_PREFIX} {ce.REVERSIBLE_ASKED}{ce.SEPARATOR}w")


def test_the_why_is_flattened_onto_its_line():
    body = ce.render(_esc(reversible="agreed", reversible_why="one\ntwo   three"))
    assert body.split("\n")[3] == _mark("agreed", "one two three")
    assert len(body.split("\n")) == 4


def test_parse_of_a_body_with_no_mark_reads_no_mark():
    back = ce.parse(THREE_LINES)
    assert back.reversible == ""
    assert back.reversible_why == ""


# --------------------------------------------------------------------------- #
# 2. no mark renders exactly what it rendered before                           #
# --------------------------------------------------------------------------- #


def test_no_mark_renders_the_three_lines_byte_for_byte():
    body = ce.render(_esc())
    assert body == THREE_LINES
    assert ce.REVERSIBLE_PREFIX not in body
    assert ce.reversible(body) is False


def test_a_why_without_a_state_renders_no_mark():
    assert ce.render(_esc(reversible_why=REVERSIBLE_WHY)) == THREE_LINES


# --------------------------------------------------------------------------- #
# 3. the reader is conservative                                                #
# --------------------------------------------------------------------------- #


def test_reversible_is_true_only_for_agreed_with_a_why():
    assert ce.reversible(f"{THREE_LINES}\n{_mark('agreed')}") is True


@pytest.mark.parametrize("body", [
    THREE_LINES,
    f"{THREE_LINES}\n{_mark('asked')}",
    f"{THREE_LINES}\n{_mark('approved')}",
    f"{THREE_LINES}\n{_mark('')}",
    f"{THREE_LINES}\n⏪ Reversible: agreed",
    f"{THREE_LINES}\n⏪ Reversible: agreed — ",
    f"{THREE_LINES}\n⏪ Reversible: AGREED — {REVERSIBLE_WHY}",
    "",
], ids=["no-mark", "asked", "unknown-word", "empty-word", "agreed-no-why",
        "agreed-empty-why", "wrong-case", "empty-body"])
def test_reversible_is_false_otherwise(body):
    assert ce.reversible(body) is False


def test_reversible_reads_a_rendered_agreed_mark():
    body = ce.render(_esc(reversible="agreed", reversible_why=REVERSIBLE_WHY))
    assert ce.reversible(body) is True
    body = ce.render(_esc(reversible="asked", reversible_why=REVERSIBLE_WHY))
    assert ce.reversible(body) is False


# --------------------------------------------------------------------------- #
# 4. split and problems                                                        #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("state", ["asked", "agreed"])
def test_split_lifts_the_mark_line_with_the_three(state):
    prose = "The export has two nightly readers."
    body = f"{prose}\n\n{THREE_LINES}\n{_mark(state)}\n\nMore prose."
    reason, esc = ce.split(body)
    assert reason == f"{prose}\n\nMore prose."
    assert ce.REVERSIBLE_PREFIX not in reason
    assert esc.reversible == state
    assert esc.reversible_why == REVERSIBLE_WHY


def test_split_of_a_body_with_no_mark_is_unchanged():
    prose = "The export has two nightly readers."
    reason, esc = ce.split(f"{prose}\n\n{THREE_LINES}")
    assert reason == prose
    assert esc.reversible == ""


def test_problems_passes_both_rendered_states_and_no_mark():
    assert ce.problems(THREE_LINES) == []
    for state in ("asked", "agreed"):
        body = ce.render(_esc(reversible=state, reversible_why=REVERSIBLE_WHY))
        assert ce.problems(body) == []


def test_problems_names_an_unknown_state_word():
    found = ce.problems(f"{THREE_LINES}\n{_mark('approved')}")
    assert len(found) == 1
    assert "'approved'" in found[0]
    assert "Reversible" in found[0]


def test_problems_names_an_empty_state_word():
    found = ce.problems(f"{THREE_LINES}\n{_mark('')}")
    assert len(found) == 1
    assert "Reversible" in found[0]


def test_problems_names_a_missing_why():
    found = ce.problems(f"{THREE_LINES}\n⏪ Reversible: agreed")
    assert len(found) == 1
    assert "Reversible" in found[0]
    assert f"{ce.SEPARATOR}<why>" in found[0]


def test_complete_returns_a_marked_body_unchanged_and_never_adds_a_mark():
    marked = f"{THREE_LINES}\n{_mark('asked')}"
    assert ce.complete(marked, question="q?", who="w") == marked
    completed = ce.complete("Free prose. Keep it?", question="q?", who="w")
    assert ce.REVERSIBLE_PREFIX not in completed


# --------------------------------------------------------------------------- #
# 4b. the mark is read only in its place — after the Recommendation line,     #
#     outside a fence — and the last one there wins (review of PR #1695)      #
# --------------------------------------------------------------------------- #

OUT_OF_PLACE = "the Reversible line is not after the Recommendation line"
FINDING_LINE, QUESTION_LINE, RECOMMENDATION_LINE = THREE_LINES.split("\n")


@pytest.mark.parametrize("body", [
    f"{_mark('agreed')}\n{THREE_LINES}",
    f"{FINDING_LINE}\n{QUESTION_LINE}\n{_mark('agreed')}\n{RECOMMENDATION_LINE}",
], ids=["above-finding", "between-question-and-recommendation"])
def test_a_mark_before_the_recommendation_line_is_not_read(body):
    assert ce.reversible(body) is False
    assert ce.parse(body).reversible == ""
    assert ce.problems(body) == [OUT_OF_PLACE]


@pytest.mark.parametrize("body", [
    f"{_mark('agreed')}\n{THREE_LINES}",
    f"{FINDING_LINE}\n{QUESTION_LINE}\n{_mark('agreed')}\n{RECOMMENDATION_LINE}",
], ids=["above-finding", "between-question-and-recommendation"])
def test_split_leaves_an_out_of_place_mark_in_the_reason(body):
    reason, esc = ce.split(body)
    assert reason == _mark("agreed")
    assert esc.reversible == ""


@pytest.mark.parametrize("fence", ["```", "~~~"])
def test_a_mark_inside_a_fence_is_a_quoted_example_not_a_mark(fence):
    body = f"{THREE_LINES}\n\n{fence}\n{_mark('agreed')}\n{fence}"
    assert ce.reversible(body) is False
    assert ce.parse(body).reversible == ""
    assert ce.problems(body) == []
    reason, esc = ce.split(body)
    assert reason == f"{fence}\n{_mark('agreed')}\n{fence}"
    assert esc.reversible == ""


def test_a_mark_with_no_three_lines_is_not_read():
    assert ce.reversible(f"{RECOMMENDATION_LINE}\n{_mark('agreed')}") is False
    assert ce.reversible(_mark("agreed")) is False


def test_the_asker_then_the_critic_reads_as_agreed():
    body = f"{THREE_LINES}\n{_mark('asked', 'undoable.')}\n{_mark('agreed')}"
    assert ce.reversible(body) is True
    assert ce.problems(body) == []
    reason, esc = ce.split(body)
    assert reason == ""
    assert esc.reversible == "agreed"
    assert esc.reversible_why == REVERSIBLE_WHY


def test_a_later_asked_line_supersedes_an_earlier_agreed_one():
    body = f"{THREE_LINES}\n{_mark('agreed')}\n{_mark('asked', 'undoable.')}"
    assert ce.reversible(body) is False
    assert ce.problems(body) == []
    reason, esc = ce.split(body)
    assert reason == ""
    assert esc.reversible == "asked"
    assert esc.reversible_why == "undoable."


@pytest.mark.parametrize("first", ["asked", "agreed"])
def test_a_second_malformed_mark_line_is_named_and_reads_as_no_mark(first):
    body = f"{THREE_LINES}\n{_mark(first)}\n⏪ Reversible: nonsense"
    assert ce.reversible(body) is False
    found = ce.problems(body)
    assert len(found) == 2
    assert any("'nonsense'" in p for p in found)
    assert any(f"no{ce.SEPARATOR}<why>" in p for p in found)
    reason, esc = ce.split(body)
    # Nothing was read, so nothing is lifted: both lines stay in sight.
    assert reason == f"{_mark(first)}\n⏪ Reversible: nonsense"
    assert esc.reversible == ""


def test_an_earlier_malformed_mark_line_is_named_and_kept_in_the_reason():
    body = f"{THREE_LINES}\n{_mark('approved')}\n{_mark('agreed')}"
    assert ce.reversible(body) is True
    found = ce.problems(body)
    assert len(found) == 1
    assert "'approved'" in found[0]
    reason, esc = ce.split(body)
    assert reason == _mark("approved")
    assert esc.reversible == "agreed"


def test_split_keeps_an_unknown_state_mark_line_in_the_reason():
    body = f"{THREE_LINES}\n{_mark('approved')}"
    reason, esc = ce.split(body)
    assert reason == _mark("approved")
    assert esc.reversible == ""


# --------------------------------------------------------------------------- #
# 4c. render writes only a mark its own check accepts                         #
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("state,why", [
    ("maybe", REVERSIBLE_WHY),
    ("AGREED", REVERSIBLE_WHY),
    ("approved", REVERSIBLE_WHY),
    ("asked", ""),
    ("agreed", "   \n "),
], ids=["unknown", "wrong-case", "approved", "asked-no-why", "agreed-blank-why"])
def test_render_refuses_a_mark_check_would_refuse(state, why):
    with pytest.raises(ValueError):
        ce.render(_esc(reversible=state, reversible_why=why))


@pytest.mark.parametrize("esc", [
    _esc(),
    _esc(reversible_why=REVERSIBLE_WHY),
    _esc(reversible="asked", reversible_why=REVERSIBLE_WHY),
    _esc(reversible="agreed", reversible_why="one\ntwo — three"),
    ce.Escalation(FINDING, QUESTION, None, WHY, reversible="agreed",
                  reversible_why=REVERSIBLE_WHY),
], ids=["no-mark", "why-only", "asked", "agreed-dash-in-why", "none-given"])
def test_every_mark_render_accepts_passes_check_and_reads_back(esc):
    body = ce.render(esc)
    assert ce.problems(body) == []
    back = ce.parse(body)
    assert back.reversible == esc.reversible
    if esc.reversible:
        assert back.reversible_why == " ".join(esc.reversible_why.split())


# --------------------------------------------------------------------------- #
# 5. the CLI                                                                   #
# --------------------------------------------------------------------------- #


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args],
                          capture_output=True, text=True, cwd=ROOT)


def test_cli_render_with_reversible_asked_prints_four_lines():
    r = _cli("render", "--finding", "f", "--question", "q",
             "--reversible", "asked", "--reversible-why", "w")
    assert r.returncode == 0, r.stderr
    lines = r.stdout.rstrip("\n").split("\n")
    assert len(lines) == 4
    assert lines[0] == "🔎 Finding: f"
    assert lines[1] == "❓ Question: q"
    assert lines[2].startswith("💡 Recommendation: none given — ")
    assert lines[3] == "⏪ Reversible: asked — w"


def test_cli_refuses_reversible_agreed():
    r = _cli("render", "--finding", "f", "--question", "q",
             "--reversible", "agreed", "--reversible-why", "w")
    assert r.returncode != 0
    assert r.stdout == ""


def test_cli_refuses_a_mark_with_no_why():
    r = _cli("render", "--finding", "f", "--question", "q",
             "--reversible", "asked")
    assert r.returncode != 0
    assert r.stdout == ""


def test_cli_render_without_a_mark_prints_three_lines():
    r = _cli("render", "--finding", "f", "--question", "q")
    assert r.returncode == 0, r.stderr
    assert len(r.stdout.rstrip("\n").split("\n")) == 3
    assert ce.REVERSIBLE_PREFIX not in r.stdout


# --------------------------------------------------------------------------- #
# 6. a marked question parks for the CEO exactly as an unmarked one            #
# --------------------------------------------------------------------------- #

CARD = "DRE-9002"
RUN = "https://github.com/dreadnought-foundry/bureau-pipeline/actions/runs/4242"
QUEUE_FROM = ",".join(lane_contract.QUEUE_LANES)
DECLARED = f"The export has two nightly readers.\n\n{THREE_LINES}"
MARKED = f"{DECLARED}\n{_mark('agreed')}"


class StubLinear:
    """`linear_ops` as `blocker_ask` sees it, every write recorded in order —
    the stub `tests/test_blocker_ask.py` drives the module with."""

    COMMENT_CAP_CONDITION = linear_ops.COMMENT_CAP_CONDITION

    def __init__(self):
        self.calls = []
        self.lane = "Backlog"

    def cmd_comment(self, identifier, body, *flags):
        self.calls.append(("cmd_comment", identifier, body, flags))
        return None

    def cmd_advance(self, identifier, to_state, from_states_csv, *flags, **kwargs):
        self.calls.append(("cmd_advance", identifier, to_state, from_states_csv,
                           flags, kwargs))
        if self.lane in [s.strip() for s in from_states_csv.split(",")]:
            self.lane = to_state

    def get_issue(self, identifier, **kwargs):
        self.calls.append(("get_issue", identifier, kwargs))
        return {"identifier": identifier, "state": {"name": self.lane}}

    def window_nodes(self, comments):
        return linear_ops.window_nodes(comments)


def _card(reason: str) -> dict:
    marker = f"🛑 Agent blocked: class=question · {reason} Run: {RUN}"
    return {
        "identifier": CARD,
        "title": "Retire the old export",
        "labels": {"nodes": [{"name": "repo:bureau-pipeline"}]},
        "description": "Retire it.",
        "comments": {"nodes": [{"body": marker}]},
    }


def _drive(monkeypatch, reason: str):
    linear = StubLinear()
    monkeypatch.setattr(blocker_ask, "linear_ops", linear)
    result = blocker_ask.resolve(_card(reason), reason, repo="o/r")
    [body] = [c[2] for c in linear.calls if c[0] == "cmd_comment"]
    return linear, result, body


def _line(body: str, prefix: str) -> list[str]:
    return [line for line in body.split("\n") if line.startswith(prefix)]


def test_blocker_ask_parks_a_marked_question_exactly_as_an_unmarked_one(monkeypatch):
    plain, plain_result, plain_body = _drive(monkeypatch, DECLARED)
    marked, marked_result, marked_body = _drive(monkeypatch, MARKED)

    # The same 🙋 first line.
    assert plain_body.split("\n", 1)[0] == marked_body.split("\n", 1)[0]
    assert marked_body.startswith("🙋 ")
    # The same Question line.
    assert _line(plain_body, ce.QUESTION_PREFIX) == _line(marked_body, ce.QUESTION_PREFIX)
    assert len(_line(marked_body, ce.QUESTION_PREFIX)) == 1
    # The same move to Green Light, and the same answer back.
    moves = [("cmd_advance", CARD, "Green Light", QUEUE_FROM, (), {"held": True}),
             ("get_issue", CARD, {"fresh": True})]
    assert plain.calls[1:] == moves
    assert marked.calls[1:] == moves
    assert [c[0] for c in plain.calls] == [c[0] for c in marked.calls]
    assert plain.lane == marked.lane == "Green Light"
    assert plain_result == marked_result

    # The marked body still carries its mark; the unmarked one carries none.
    assert _line(marked_body, ce.REVERSIBLE_PREFIX) == [_mark("agreed")]
    assert _line(plain_body, ce.REVERSIBLE_PREFIX) == []
    assert ce.REVERSIBLE_PREFIX not in plain_body


# --------------------------------------------------------------------------- #
# 7. nothing else writes or reads the mark                                     #
# --------------------------------------------------------------------------- #

FORBIDDEN = ("REVERSIBLE_PREFIX", "REVERSIBLE_ASKED", "REVERSIBLE_AGREED",
             "reversible=", "console_escalation.reversible")

#: The other scripts that may name the mark. The delegated acts' library,
#: whose `verdict_of` reads the check's own receipt (DRE-10079): it names the
#: prefix and the states the receipt carries. And the check itself
#: (DRE-10081), which reads the asker's `asked` off the question through
#: `parse` and writes `agreed` or `refused` only on its own receipt. Neither
#: reads a mark through `reversible()`, which reads one only under a question.
READERS = {SCRIPTS / "delegated_acts.py": ("REVERSIBLE_PREFIX", "REVERSIBLE_AGREED",
                                           "REVERSIBLE_REFUSED"),
           SCRIPTS / "reversible_check.py": ("REVERSIBLE_PREFIX", "REVERSIBLE_ASKED",
                                             "REVERSIBLE_AGREED", "REVERSIBLE_REFUSED"),
           #: The self-answer act (DRE-10082): its condition 2 reads the
           #: question's mark (`asked` or `agreed`, through `parse`), its
           #: condition 6 the check's `agreed`, and its receipt quotes it.
           SCRIPTS / "self_answer.py": ("REVERSIBLE_ASKED", "REVERSIBLE_AGREED")}


def test_no_other_script_references_the_mark():
    offenders = []
    for path in sorted(SCRIPTS.rglob("*")):
        # Compiled caches are copies of the module, not other scripts.
        if (not path.is_file() or path == SCRIPT
                or "__pycache__" in path.parts or path.suffix == ".pyc"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        allowed = READERS.get(path, ())
        for name in FORBIDDEN:
            if name in text and name not in allowed:
                offenders.append(f"{path.relative_to(ROOT)}: {name}")
    assert offenders == []


def test_the_delegated_acts_library_is_the_one_reader_and_names_what_it_reads():
    text = (SCRIPTS / "delegated_acts.py").read_text(encoding="utf-8")
    for name in READERS[SCRIPTS / "delegated_acts.py"]:
        assert f"console_escalation.{name}" in text, name
    assert "console_escalation.mark_state" in text
    assert "console_escalation.reversible" not in text


def test_the_module_itself_does_reference_the_mark():
    """The guard above reads real text: the names it forbids elsewhere are
    the ones the module declares."""
    text = SCRIPT.read_text(encoding="utf-8")
    for name in FORBIDDEN[:3]:
        assert name in text, name


# --------------------------------------------------------------------------- #
# 8. no address and no id committed                                            #
# --------------------------------------------------------------------------- #

EMAIL_LIKE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
UUID_LIKE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def test_the_module_commits_no_email_and_no_uuid():
    text = SCRIPT.read_text(encoding="utf-8")
    assert EMAIL_LIKE.findall(text) == []
    assert UUID_LIKE.findall(text) == []


def test_the_patterns_catch_what_they_name():
    assert EMAIL_LIKE.search("someone@example.com")
    assert UUID_LIKE.search("123e4567-e89b-12d3-a456-426614174000")


# --------------------------------------------------------------------------- #
# the docstring                                                                #
# --------------------------------------------------------------------------- #


def test_the_docstring_says_what_the_mark_is_and_who_writes_each_state():
    doc = " ".join((ce.__doc__ or "").split())
    for needle in ("DRE-9961", "DRE-10079", "⏪ Reversible:", "asked", "agreed",
                   "refused", "the asker writes `asked` into its question",
                   "⏪ reversible-check:", "never into the question",
                   "DRE-9946", "authorship"):
        assert needle in doc, needle


# --------------------------------------------------------------------------- #
# 9. the third state — refused (DRE-10079)                                     #
# --------------------------------------------------------------------------- #


def test_reversible_is_false_for_a_refused_last_mark():
    assert ce.reversible(f"{THREE_LINES}\n{_mark('refused')}") is False
    assert ce.reversible(f"{THREE_LINES}\n{_mark('agreed')}\n{_mark('refused')}") is False
    assert ce.reversible(f"{THREE_LINES}\n{_mark('refused')}\n{_mark('agreed')}") is True


def test_parse_reads_refused_as_a_known_state():
    back = ce.parse(f"{THREE_LINES}\n{_mark('refused')}")
    assert back.reversible == "refused"
    assert back.reversible_why == REVERSIBLE_WHY


def test_split_lifts_a_refused_mark_line():
    prose = "The export has two nightly readers."
    reason, esc = ce.split(f"{prose}\n\n{THREE_LINES}\n{_mark('refused')}")
    assert reason == prose
    assert esc.reversible == "refused"


def test_problems_accepts_refused_and_still_names_an_unknown_word():
    assert ce.problems(f"{THREE_LINES}\n{_mark('refused')}") == []
    found = ce.problems(f"{THREE_LINES}\n{_mark('declined')}")
    assert len(found) == 1
    assert "'declined'" in found[0]
    assert "refused" in found[0]


def test_problems_names_a_refused_mark_with_no_why():
    found = ce.problems(f"{THREE_LINES}\n⏪ Reversible: refused")
    assert len(found) == 1
    assert f"no{ce.SEPARATOR}<why>" in found[0]


def test_the_library_render_never_writes_refused_into_a_question():
    with pytest.raises(ValueError):
        ce.render(_esc(reversible="refused", reversible_why=REVERSIBLE_WHY))


def test_cli_refuses_reversible_refused():
    r = _cli("render", "--finding", "f", "--question", "q",
             "--reversible", "refused", "--reversible-why", "w")
    assert r.returncode != 0
    assert r.stdout == ""


@pytest.mark.parametrize("line,expected", [
    (_mark("refused"), ("refused", REVERSIBLE_WHY)),
    (_mark("agreed"), ("agreed", REVERSIBLE_WHY)),
    ("  ⏪ Reversible: asked — w  ", ("asked", "w")),
    ("⏪ Reversible: agreed", ("agreed", "")),
    ("⏪ Reversible: nonsense — w", ("nonsense", "w")),
], ids=["refused", "agreed", "indented", "no-why", "unknown"])
def test_mark_state_is_public_and_reads_one_line_as_written(line, expected):
    assert ce.mark_state(line) == expected


def test_the_private_name_is_an_alias_of_the_public_one():
    assert ce._mark_state is ce.mark_state
