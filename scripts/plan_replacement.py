#!/usr/bin/env python3
"""A card that removes or switches off a mechanism names what replaces it, and
the first plan critic refuses it unless the replacement is Done or blocks it
(DRE-9725).

DRE-9417 removed the Operator Agent's hourly schedule on 2026-11-30. Its body
said, under "Not in this card", "the machine-steps design that replaces it".
No card for that design existed until 2026-12-07 (epics DRE-9716, DRE-9717).
In between nothing worked the Hand-work lane, and on 2026-12-07 the fleet read
0 cards building with 38 of 67 Queued cards behind Hand-work steps. DRE-9417
was a one-off and passed the one-off critic: nothing asked.

## The trigger: the title, never the body

A model cannot be asked mechanically whether a card "removes a mechanism", and
reading body prose for it is the mistake DRE-2670 and DRE-6227 record. So this
reads only the card's TITLE, after its `<repo>: ` prefix, for one of the whole
phrases in `TRIGGERS`. Each phrase names the real card title it was read from.
A phrase is added only with the id of a Done or Canceled card whose title
carries it and whose pull request removed a workflow trigger, a schedule, a
workflow or a switch. A `PROOF:` title and an epic are not read.

## The declared line

A triggered card carries one line opening `**Replaced by:**`, on its own line,
outside fenced code, at most once, in one of the two `FORMS`:

    **Replaced by:** DRE-123, DRE-456
    **Replaced by:** nothing — <why nothing needs to>

The line is read the way `blocker_prose` reads a `**Blocked by:**` line, and
never by a narrower grammar of its own. The phrase opens its line after the
markup `blocker_prose.BLOCKER_LINE` steps over (`LINE_PREFIX`: a list item, a
numbered item, a quote, a heading, bold or none), so `- **Replaced by:**`,
`Replaced by:` and `## **Replaced by:**` all count, and a sentence that merely
mentions a replacement mid-line does not (DRE-2670). The ids are read off the
line's TEXT, `blocker_prose.line_text`: a Linear mention contributes its label
and never its link target, whose slug carries the linked card's title
(DRE-3161). Prose around the ids is allowed — `DRE-9716 (the machine-steps
design)` names DRE-9716 — and, as on a blocker line, an id in that prose is
named too. A line that names no card and is not `nothing — <reason>` fits
neither form.

Every named card must be Done, or a `blockedBy` relation of this card — the
sweep's promotion gate then holds this card in Queued until the replacement is
Done. A named card that is Canceled or Duplicate, or that cannot be read, is
refused: an unread replacement is never a pass. When this card's relations
were not read to the end (`prose_blockers.relations_unknown`, DRE-5379), a
named open card that the page read does not show blocking it is UNKNOWN, not
absent: it passes, and the note says the relations were not read to the end —
nothing is refused on half a page, as `planning_route.epic_wait` holds nothing
on one. `nothing — <reason>` with a reason passes the mechanical check, and
the critic's charter carries `CHARTER_SENTENCE` asking whether the reason is
true.

## Where it runs

* One-off cards: `plan_critic.one_off_precheck` returns `check`'s refusal. In
  the `--read-card` mode `plan.yml` uses, `read_board` makes ONE read through
  `linear_ops` for the named cards' states and this card's `blockedBy`
  relations. In the offline `--card-file` mode only the line's form is checked
  (`board=None`), and the note says the states were not read.
* Epic children: `findings` — one `replacement:` line per refused child,
  appended to the first critic's structural file, so the round is a
  `SEND_BACK`. Relations come from the `children-detail` records, a sibling's
  state from `children-json`, and a named card outside the epic is read.

## What it misses

A removal the title words differently, or one that is a side effect of a card
titled for something else (the critic's charter sentence asks it to raise
those); a false `nothing — <reason>`; a replacement that is never filed; a
card filed before this landed, or hand-built past Planning. It over-reads too:
"a stale label is removed from a closed card" matches and pays one line.

CLI:
  findings --detail-file D [--structural-file S] [--note-file N]
      `children-json` records on stdin, `children-detail` records in D.
      Appends one `replacement:` line per refused child to S (never
      truncates it), and one `Replacements:` line, with its details under it,
      to N. Always exits 0.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

#: The whole title phrases that say a card takes a mechanism away, each with
#: the card whose title it was read from. A phrase joins only with the id of a
#: Done or Canceled card whose title carries it and whose pull request removed
#: a workflow trigger, a schedule, a workflow or a switch.
TRIGGERS: tuple[tuple[str, str], ...] = (
    ("stops running", "DRE-9417"),
    ("is removed", "DRE-9417"),
)

#: What the declared line opens with.
OPENER = "**Replaced by:**"

#: The two forms the line takes, quoted in every refusal.
FORMS = (
    "**Replaced by:** DRE-123, DRE-456",
    "**Replaced by:** nothing — <why nothing needs to>",
)

#: What each structural line opens with, so the epic's note says which check.
FINDING_PREFIX = "replacement:"

#: What the note line opens with.
NOTE_PREFIX = "Replacements:"

#: The sentence both first-critic charters carry.
CHARTER_SENTENCE = (
    "Does a card that takes a mechanism away say what does its job afterwards "
    "— where its `**Replaced by:**` line reads `nothing — <reason>`, is that "
    "reason true, and does a card whose title words a removal differently "
    "than `scripts/plan_replacement.py` lists still owe the line?"
)

DONE_STATES = ("done",)
CLOSED_STATES = ("canceled", "cancelled", "duplicate")

#: What may precede the phrase on its line: `blocker_prose.BLOCKER_LINE`'s
#: own prefix, character for character — list, quote, heading and emphasis
#: markup, and an ordered-list marker. A test holds the two equal.
LINE_PREFIX = r"^[\s>*_`~+#-]*(?:\d+[.)][\s>*_`~+#-]*)?"

_FENCE = re.compile(r"^\s*(```|~~~)")
#: The phrase, then a colon or the ids directly — `BLOCKER_LINE`'s shape.
_LINE = re.compile(LINE_PREFIX + r"replaced by[\s*_`]*(?::|(?=\s*DRE-\d+))(.*)$",
                   re.IGNORECASE)
_NOTHING = re.compile(r"^\s*nothing\s*(?:—|–|--|-)\s*(.*?)\s*$", re.IGNORECASE)
_EPIC = re.compile(r"\[epic\]", re.IGNORECASE)
_REPO_PREFIX = re.compile(r"^\s*[A-Za-z0-9][A-Za-z0-9._-]*:\s+")


def _collapse(text: str) -> str:
    return " ".join(str(text).split())


# --- The trigger ----------------------------------------------------------------

def _phrase_pattern(phrase: str) -> re.Pattern:
    words = r"\s+".join(re.escape(w) for w in phrase.split())
    return re.compile(rf"(?<![\w-]){words}(?![\w-])", re.IGNORECASE)


def title_phrase(title: str, epic: bool = False) -> str | None:
    """The first listed phrase the title carries after its `<repo>: `
    prefix, or None. A `PROOF:` title and an epic are never read."""
    import proof_and_demo

    title = title or ""
    if epic or proof_and_demo.is_proof(title) or _EPIC.search(title):
        return None
    rest = _REPO_PREFIX.sub("", title, count=1)
    for phrase, _source in TRIGGERS:
        if _phrase_pattern(phrase).search(rest):
            return phrase
    return None


# --- The declared line ----------------------------------------------------------

def declared_lines(body: str) -> list[str]:
    """The text after the phrase on every line opening with it (after
    `LINE_PREFIX`'s markup), outside fenced code, with the bold that closes
    the opener stripped. A fence closes only on the marker that opened it."""
    out, fence = [], None
    for line in (body or "").splitlines():
        marker = _FENCE.match(line)
        if marker:
            if fence is None:
                fence = marker.group(1)
            elif marker.group(1) == fence:
                fence = None
            continue
        if fence is not None:
            continue
        m = _LINE.match(line)
        if m:
            out.append(m.group(1).lstrip(" \t*_`").strip())
    return out


@dataclass
class Declared:
    """What the line says: `kind` is `missing`, `twice`, `bad`, `cards` or
    `nothing`."""
    kind: str
    cards: list[str] = field(default_factory=list)
    reason: str = ""
    text: str = ""
    count: int = 0


def declared(body: str) -> Declared:
    """`nothing — <reason>` is read first, so a reason that mentions a card
    is still a reason. Otherwise the ids are `blocker_prose.CARD_REF` matches
    on the line's text (`blocker_prose.line_text`), never on a link target."""
    import blocker_prose

    lines = declared_lines(body)
    if not lines:
        return Declared("missing")
    if len(lines) > 1:
        return Declared("twice", count=len(lines))
    text = lines[0]
    m = _NOTHING.match(text)
    if m and re.search(r"\w", m.group(1)):
        return Declared("nothing", reason=_collapse(m.group(1)), text=text, count=1)
    cards: list[str] = []
    for ident in blocker_prose.CARD_REF.findall(blocker_prose.line_text(text)):
        if ident.upper() not in cards:
            cards.append(ident.upper())
    if cards:
        return Declared("cards", cards=cards, text=text, count=1)
    return Declared("bad", text=text, count=1)


# --- The board --------------------------------------------------------------------

@dataclass
class Board:
    """The named cards' states (None: not read) and this card's `blockedBy`
    relations, as one read found them. `unread` says why a read failed.
    `relations_unknown`: the relation page was not read to the end, so a card
    missing from `blocked_by` may still block this one (DRE-5379)."""
    states: dict = field(default_factory=dict)
    blocked_by: frozenset = frozenset()
    unread: str = ""
    relations_unknown: bool = False


def _cards(lops, ids: list[str], relations: bool) -> dict:
    """`door_reads.cards` keyed by identifier: off the read door when the step
    opts in, else its Linear copy — a listed read site, so this module adds no
    direct Linear read (`check_linear_reads.py`). It asks one comment, and
    nothing here reads it."""
    import door_reads

    nodes = door_reads.cards(ids, max_age=None, comments=1, relations=relations,
                             lops=lops)
    return {str((n or {}).get("identifier") or "").upper(): n or {} for n in nodes or []}


def _state(node: dict | None):
    return ((node or {}).get("state") or {}).get("name") or None


def read_board(lops, identifier: str, named: list[str]) -> Board:
    """ONE read, through `door_reads.cards`: each named card's state and
    `identifier`'s `blockedBy` relations, through `prose_blockers.relation_ids`
    — the source the sweep's gate honors. A relation page not read to the end
    (`prose_blockers.relations_unknown`) is carried as `relations_unknown`,
    never as a complete answer. Never raises: a failed read leaves every
    named card unread, and an unread replacement is refused. A card the read
    does not return is unread too."""
    import prose_blockers

    named = [n.upper() for n in named]
    try:
        found = _cards(lops, [identifier] + [n for n in named if n != identifier.upper()],
                       relations=True)
    except Exception as exc:  # noqa: BLE001 — an unread card is refused, never a crash
        return Board(states={n: None for n in named}, unread=_collapse(exc))
    card = found.get(str(identifier).upper())
    return Board(states={n: _state(found.get(n)) for n in named},
                 blocked_by=frozenset(prose_blockers.relation_ids(card or {})),
                 unread="" if card else "the read did not return it",
                 relations_unknown=bool(card) and prose_blockers.relations_unknown(card))


def read_states(lops, named: list[str]) -> dict:
    """Each named card's state off one `door_reads.cards` read, or None where
    it was not read."""
    named = [n.upper() for n in named]
    if not named:
        return {}
    try:
        found = _cards(lops, named, relations=False)
    except Exception:  # noqa: BLE001 — an unread card is refused, never a crash
        return {n: None for n in named}
    return {n: _state(found.get(n)) for n in named}


# --- The check ----------------------------------------------------------------------

@dataclass
class Verdict:
    """`phrase` the title matched (None: not read), `refusal` (None: passes)
    and the one-line `note` either way."""
    phrase: str | None
    refusal: str | None
    note: str


def _forms() -> str:
    return f"`{FORMS[0]}` naming the cards that do its job afterwards, or `{FORMS[1]}`"


def _state_problem(ident: str, card: str, state, board: Board) -> str | None:
    """Why `card` does not hold `ident` back, or None when it does. With
    `board.relations_unknown`, an open card the page read does not show
    blocking `ident` is not a problem — `_unknown` names it in the note."""
    if state is None:
        unread = board.unread
        why = f" ({unread})" if unread else ""
        return (f"{card} could not be read{why}, and an unread replacement is "
                "never a pass")
    low = str(state).strip().lower()
    if low in CLOSED_STATES:
        return (f"{card} is {state}, so it replaces nothing — name the card that "
                "does the job, or say why nothing needs to")
    if low in DONE_STATES or card in board.blocked_by or board.relations_unknown:
        return None
    return (f"{card} is {state} and does not block {ident} — add the blockedBy "
            f"relation ({ident} blocked by {card}) so the sweep holds {ident} in "
            f"Queued until {card} is Done, or wait until {card} is Done")


def _unknown(cards: list[str], board: Board) -> list[str]:
    """`<card> is <state>` for each named open card whose blocking this card
    is UNKNOWN — the relations were not read to the end and the page read
    does not show it. Never rendered as "does not block"."""
    if not board.relations_unknown:
        return []
    out = []
    for c in cards:
        state = board.states.get(c)
        low = str(state or "").strip().lower()
        if state is None or low in DONE_STATES + CLOSED_STATES or c in board.blocked_by:
            continue
        out.append(f"{c} is {state}")
    return out


def check(identifier: str, title: str, body: str, *, epic: bool = False,
          board: Board | None = None) -> Verdict:
    """The card's verdict. `board` None is the offline mode: only the line's
    form is checked, and the note says the states were not read."""
    ident = identifier or "this card"
    phrase = title_phrase(title, epic=epic)
    if phrase is None:
        return Verdict(None, None, f"{ident}'s title carries no listed phrase — not read")
    head = f"{FINDING_PREFIX} {ident}'s title says “{phrase}”, so it takes a mechanism away"
    d = declared(body)
    if d.kind == "missing":
        return Verdict(phrase, _collapse(
            f"{head}, and it carries no {OPENER} line. Add one on its own line: "
            f"{_forms()}."), f"{ident}: “{phrase}” — no {OPENER} line")
    if d.kind == "twice":
        return Verdict(phrase, _collapse(
            f"{head}, and it carries {d.count} {OPENER} lines. Keep one: "
            f"{_forms()}."), f"{ident}: “{phrase}” — {d.count} {OPENER} lines")
    if d.kind == "bad":
        return Verdict(phrase, _collapse(
            f"{head}, and its line “{OPENER} {d.text}” fits neither form: "
            f"{_forms()}."), f"{ident}: “{phrase}” — a line that fits neither form")
    if d.kind == "nothing":
        return Verdict(phrase, None,
                       f"{ident}: “{phrase}” — replaced by nothing: “{d.reason}”")
    if board is None:
        return Verdict(phrase, None, _collapse(
            f"{ident}: “{phrase}” — replaced by {', '.join(d.cards)}; the named "
            "cards' states were not read (offline), so only the line's form was "
            "checked"))
    problems = [p for p in (_state_problem(ident, c, board.states.get(c), board)
                            for c in d.cards) if p]
    if problems:
        return Verdict(phrase, _collapse(
            f"{head}, and its {OPENER} line names a replacement that does not "
            f"hold it back: {'; '.join(problems)}."),
            f"{ident}: “{phrase}” — refused: {'; '.join(problems)}")
    unknown = _unknown(d.cards, board)
    if unknown:
        return Verdict(phrase, None, _collapse(
            f"{ident}: “{phrase}” — replaced by {', '.join(d.cards)}; "
            f"{', '.join(unknown)}, and whether each blocks {ident} is UNKNOWN: "
            f"{ident}'s relations were not read to the end, so nothing is "
            "refused on half a page"))
    return Verdict(phrase, None, f"{ident}: “{phrase}” — replaced by "
                                 f"{', '.join(d.cards)}, each Done or blocking it")


def check_card(card: dict, read=None) -> Verdict:
    """`check` on a `critic_score.read_card` dict. `read(identifier, named)`
    returns the `Board`; None is the offline mode."""
    ident = card.get("identifier") or ""
    title, body = card.get("title") or "", card.get("description") or ""
    epic = bool(card.get("has_children"))
    board = None
    if read is not None and title_phrase(title, epic=epic):
        d = declared(body)
        if d.kind == "cards":
            board = read(ident, d.cards)
    return check(ident, title, body, epic=epic, board=board)


# --- Epic children ----------------------------------------------------------------

def _readings(cards, details, read=None) -> list[Verdict]:
    import plan_critic
    import plan_seam

    records = plan_seam.join(cards, details)
    by_id = {r["identifier"]: r for r in records}
    out = []
    for rec in records:
        ident = rec.get("identifier")
        if not ident or not plan_critic.shipped_work_is_a_finding(rec):
            continue
        if title_phrase(rec.get("title") or "") is None:
            continue
        d = declared(rec.get("body") or "")
        board = Board(blocked_by=frozenset(rec.get("blocked_by") or []))
        if d.kind == "cards":
            outside = []
            for c in d.cards:
                state = (by_id.get(c) or {}).get("state") or ""
                if state:
                    board.states[c] = state
                else:
                    outside.append(c)
            if outside:
                got = read(outside) if read is not None else {}
                for c in outside:
                    board.states[c] = (got or {}).get(c)
                if read is None:
                    board.unread = "a card outside the epic, and nothing read it"
        out.append(check(ident, rec.get("title") or "", rec.get("body") or "",
                         board=board))
    return out


def findings(cards, details, read=None) -> list[str]:
    """One `replacement:` line per open child whose title takes a mechanism
    away and whose line does not hold. `read(named) -> {id: state}` reads a
    named card outside the epic; None leaves it unread, and refused."""
    return [v.refusal for v in _readings(cards, details, read) if v.refusal]


def note_lines(seen: list[Verdict]) -> list[str]:
    """The note's `Replacements:` line and one line per child it read."""
    if not seen:
        return [f"{NOTE_PREFIX} none — no open child's title carries a listed phrase"]
    refused = sum(1 for v in seen if v.refusal)
    return ([f"{NOTE_PREFIX} {len(seen)} child(ren) take a mechanism away by title "
             f"— {refused} refused"] + [v.note for v in seen])


# --- CLI ------------------------------------------------------------------------------

def _append(path: str | None, lines: list[str], what: str) -> None:
    """Appended, never written: the seam, the proof reach and the CEO-step
    check write the same structural file and the gate reads them all."""
    if not path or not lines:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            for line in lines:
                fh.write(line + "\n")
    except OSError as exc:
        print(f"plan replacement: could not append to the {what} {path}: {exc}",
              file=sys.stderr)


def _append_note(path: str | None, note: list[str]) -> None:
    if not path:
        return
    try:
        lead = "\n" if os.path.isfile(path) and os.path.getsize(path) else ""
    except OSError:
        lead = ""
    _append(path, [lead + note[0]] + [f"- {line}" for line in note[1:]], "note file")


def _records(text: str, what: str) -> list:
    value = json.loads(text)
    if not isinstance(value, list):
        raise ValueError(f"{what} is not a list of records")
    return value


def _linear_reader(named: list[str]) -> dict:
    import linear_ops

    return read_states(linear_ops, named)


def _cmd_findings(args) -> int:
    lines: list[str] = []
    try:
        cards = _records(sys.stdin.read(), "children-json on stdin")
        with open(args.detail_file, encoding="utf-8") as fh:
            details = _records(fh.read(), f"the children detail {args.detail_file}")
        seen = _readings(cards, details, read=_linear_reader)
        lines = [v.refusal for v in seen if v.refusal]
        note = note_lines(seen)
    except Exception as exc:  # noqa: BLE001 — input to a critic, never a crash
        print(f"plan replacement: could not read the plan ({exc!r}) — no finding "
              "is written", file=sys.stderr)
        lines, note = [], [f"{NOTE_PREFIX} UNKNOWN — the check could not read the "
                           f"plan ({exc!r})"]
    _append(args.structural_file, lines, "structural file")
    _append_note(args.note_file, note)
    for line in note:
        print(line)
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("findings", help="replacement: lines for every refused "
                                        "child; children-json on stdin")
    f.add_argument("--detail-file", required=True,
                   help="children-detail records, for titles, bodies and relations")
    f.add_argument("--structural-file", default=None,
                   help="the first critic's structural file, appended to")
    f.add_argument("--note-file", default=None,
                   help="the mechanical note, appended one Replacements: line")
    f.set_defaults(fn=_cmd_findings)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
