#!/usr/bin/env python3
"""A plan whose child needs the CEO names that child in its up-front question,
or it is sent back at the first critic (DRE-7523).

DRE-7521 put the rule in `standards/card-quality.md`: every step that needs the
CEO — his sign-in, a press from his own session, a production apply he must OK,
a name only he can give — is listed in the one question he answers before the
work starts. Portico's portals release stood stuck for more than ten hours on
2026-10-17/18 (DRE-7494) on a hand step the proof session (DRE-7235) found two
laps in. DRE-7752 checked one such step, a held repo's hold
(`plan_held_repo.py`); this module reads the rest off the plan's own children.

It is STRUCTURAL, in the held-repo check's shape: one line per unnamed child,
appended to the structural file the seam gate forwards into the first critic's
result, so the round is a `SEND_BACK` whatever the model wrote. A plan with no
child that needs the CEO appends nothing, and decides exactly as it did before
this module existed.

## A child that needs the CEO

Open (`plan_critic.shipped_work_is_a_finding`), and either:

* an operator card by `plan_proof_reach.is_operator_card` — the hold label, the
  `operator-step` mark, or routed `OPERATOR` by its labels or title, PROOF
  titles excluded. The step is the card's title.
* carrying an acceptance criterion (`plan_proof_reach.criteria`) on a person's
  row (`plan_proof_reach.PERSON_ROWS`). This is how a PROOF card's operator
  steps are read. The step is each such criterion's text.

## Named

When a paragraph opening `plan_held_repo.OPENER`, as `plan_held_repo.paragraphs`
reads them, names the child's identifier as a whole token — `DRE-1234`, never
the `DRE-1234` inside `DRE-12345`.

## A card for a person (DRE-9734)

The CEO decided on 2026-11-14 that a plan writes no card for a person except a
kept act or his own sign-in (agent-bureau's
`architecture/decisions/adr-no-person-work-from-planning.md`, DRE-9315). A
**person-marked** child — open, not a PROOF title
(`proof_and_demo.is_proof`), and either an operator card by
`plan_proof_reach.is_operator_card` or labeled `needs-human` — is refused
unless its description carries, on a line of its own outside fenced code, one
of the three `DECLARED` lines:

* `**Kept act:** <id>`, the id one of `config/operator-agent.json`'s
  `ceo_acts`, read through `operator_rules.load_rules` (`kept_act_ids`) —
  another id is refused, naming it (`UNKNOWN_ACT`);
* `**CEO sign-in:** <where>`;
* `**Acts on production:** <what, and why the sandbox cannot stage it>`.

A person-marked card whose title or description, outside fenced code, sets,
deletes, turns on or turns off a named repository variable (or runs `gh
variable set` / `gh variable delete`) is refused whatever line it carries
(`VARIABLE`): a variable is never a kept act. The check reads no reason the
card was filed, so the DRE-3075 observation follow-up card has no exemption.

Each refused card is one `person-card:` line (`PERSON_FINDING`) in the same
structural file, so it is a send-back at the first critic, and the note gets
one `Person cards:` line on every plan — `Person cards: none` when no card is
refused. It is independent of the `ceo-step:` rule: a kept-act card that
passes here is still named in a `Step that needs the CEO:` paragraph, and an
operator card that is a machine step gets this line beside
`plan_machine_steps`' `machine-step:` line, on purpose.

CLI:
  findings --artifact F --detail-file D [--structural-file S] [--note-file N]
      `children-json` records on stdin, `children-detail` records in D — the
      two reads `plan_proof_reach.py findings` takes. Appends one `ceo-step:`
      line per unnamed child and one `person-card:` line per refused
      person-marked child to S (never truncates it), and one `CEO steps:` line
      and one `Person cards:` line, each with its findings under it, to N.
      Always exits 0.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dead_run  # noqa: E402
import operator_rules  # noqa: E402
import plan_critic  # noqa: E402
import plan_held_repo  # noqa: E402
import plan_proof_reach  # noqa: E402
import plan_seam  # noqa: E402
import proof_and_demo  # noqa: E402

#: What each structural line opens with, so the epic's note says which check.
FINDING_PREFIX = "ceo-step:"

#: What the note line opens with.
NOTE_PREFIX = "CEO steps:"

#: What each person-card structural line opens with (DRE-9734).
PERSON_PREFIX = "person-card:"

#: What the person-card note line opens with.
PERSON_NOTE_PREFIX = "Person cards:"

#: The three declared lines, by their bold label.
KEPT_ACT = "**Kept act:**"
SIGN_IN = "**CEO sign-in:**"
PRODUCTION = "**Acts on production:**"
DECLARED = (KEPT_ACT, SIGN_IN, PRODUCTION)

#: The finding, one per refused person-marked card. `standards/plan-critic.md`
#: quotes it and each reason word for word.
PERSON_FINDING = ("person-card: {card} (“{title}”) is a card for a person — {why} — "
                  "write the step where standards/card-quality.md sends it: a "
                  "machine-step row, a proof-stage block on the PROOF, or a card with a "
                  "kept act's, the CEO's sign-in's or a production step's declared line "
                  "(`**Kept act:** <id>`, `**CEO sign-in:** <where>`, `**Acts on "
                  "production:** <what and why>`); a business decision is a question to "
                  "the CEO on the plan, never a card.")
NO_LINE = "it carries none of the three declared lines"
UNKNOWN_ACT = ("its `**Kept act:**` line names {act}, which is not one of the ceo_acts "
               "in config/operator-agent.json ({acts})")
VARIABLE = ("it sets or deletes a repository variable ({what}), and a repository "
            "variable is never a kept act — that step is a machine-step row")

_LIST_MARK = r"(?:[-*+]\s+)?"
_DECLARED_LINE = {
    label: re.compile(rf"^\s*{_LIST_MARK}{re.escape(label)}[ \t]*(\S.*?)\s*$")
    for label in DECLARED}
_NAME = r"(?:`[A-Za-z_][\w-]*`|\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b)"
_VERB = (r"\b(?:set|sets|setting|unset|unsets|unsetting|delete|deletes|deleted|deleting|"
         r"(?:turn|turns|turned|turning|switch|switches|switched|switching|flip|flips|"
         r"flipped|flipping)\s+(?:on|off))\b")
_REPO_VARIABLE = r"(?:repository|repo)\s+variable"
#: A repository variable set, deleted or switched, by `gh` or in words, with
#: its name: verb … `repository variable` NAME, or verb … NAME `repository
#: variable`, a few words apart at most.
_VARIABLE_STEP = (
    re.compile(r"\bgh\s+variable\s+(?:set|delete)\b", re.IGNORECASE),
    re.compile(rf"{_VERB}(?:\s+(?:the|a|an|its|this))?\s+{_REPO_VARIABLE}\s+{_NAME}",
               re.IGNORECASE),
    re.compile(rf"{_VERB}(?:\s+(?:the|a|an|its|this))?\s+{_NAME}\s+{_REPO_VARIABLE}",
               re.IGNORECASE),
)


def _collapse(text: str) -> str:
    return " ".join(str(text).split())


def steps(record: dict, doc: dict | None = None) -> list[str]:
    """The steps that make `record` a child that needs the CEO, or `[]`.

    An operator card's step is its title; any other open child's steps are
    its criteria on a person's row."""
    if not plan_critic.shipped_work_is_a_finding(record):
        return []
    if plan_proof_reach.is_operator_card(record, doc=doc):
        title = _collapse(record.get("title") or "")
        return [f"operator card “{title}”" if title else "an operator card"]
    return [f"criterion “{_collapse(c)}”"
            for c in plan_proof_reach.criteria(record.get("body") or "")
            if plan_proof_reach._person_row(c)]


def needs_the_ceo(records, doc: dict | None = None) -> list[tuple[str, list[str]]]:
    """`(identifier, steps)` for every child that needs the CEO, in order."""
    out = []
    for rec in records or []:
        ident = rec.get("identifier")
        found = steps(rec, doc) if ident else []
        if found:
            out.append((ident, found))
    return out


def named(paras: list[str], ident: str) -> bool:
    return any(plan_proof_reach._names(para, ident) for para in paras)


def findings(cards, details, artifact_text: str | None, unread: str = "",
             doc: dict | None = None) -> list[str]:
    """One `ceo-step:` line per child that needs the CEO and is not named.

    `cards` and `details` are the two board reads `plan_seam.join` merges.
    `artifact_text` None is an artifact that could not be read, and `unread`
    says why: an unread plan is never a pass."""
    paras = plan_held_repo.paragraphs(artifact_text) if artifact_text is not None else []
    return [_finding(ident, found, artifact_text, unread)
            for ident, found in needs_the_ceo(plan_seam.join(cards, details), doc)
            if artifact_text is None or not named(paras, ident)]


def _finding(ident: str, found: list[str], artifact_text: str | None,
             unread: str) -> str:
    what = "; ".join(found)
    if artifact_text is None:
        why = (f"the plan artifact could not be read ({unread}), and an unread "
               "plan is never a pass")
    else:
        why = (f'no "{plan_held_repo.OPENER}" paragraph names {ident}; write '
               "one under ## Risk assessment and repeat it in the plan comment")
    return _collapse(f"{FINDING_PREFIX} {ident} needs the CEO — {what} — {why}.")


def note_line(cards, details, lines: list[str], doc: dict | None = None) -> str:
    """The one `CEO steps:` line the epic's note carries."""
    need = needs_the_ceo(plan_seam.join(cards, details), doc)
    if not need:
        return f"{NOTE_PREFIX} none — no open child is an operator card or carries a person's row"
    unnamed = [ident for ident, _ in need
               if any(line.startswith(f"{FINDING_PREFIX} {ident} ") for line in lines)]
    said = f"{len(need)} child(ren) need the CEO"
    if not unnamed:
        return f"{NOTE_PREFIX} {said} — every one named in a \"{plan_held_repo.OPENER}\" paragraph"
    return (f"{NOTE_PREFIX} {said} — NOT named in a \"{plan_held_repo.OPENER}\" "
            f"paragraph: {', '.join(unnamed)}")


# --- A card for a person (DRE-9734) -----------------------------------------

def kept_act_ids(rules: dict | None = None) -> tuple:
    """The `ceo_acts` ids, read off `config/operator-agent.json` in its order."""
    rules = rules if rules is not None else operator_rules.load_rules()
    return tuple(act["id"] for act in rules["ceo_acts"])


def person_marked(record: dict, doc: dict | None = None) -> bool:
    """Open, not a PROOF, and an operator card or labeled `needs-human`."""
    if not record.get("identifier") or not plan_critic.shipped_work_is_a_finding(record):
        return False
    if proof_and_demo.is_proof(record.get("title") or ""):
        return False
    return (dead_run.HOLD_LABEL in plan_proof_reach._labels(record)
            or plan_proof_reach.is_operator_card(record, doc=doc))


def declared(body: str) -> dict:
    """`{label: text}` for each declared line on a line of its own, outside
    fenced code, with text after the label — the first of each label."""
    out = {}
    for line in operator_rules._outside_fences(body or "").splitlines():
        for label, pattern in _DECLARED_LINE.items():
            found = pattern.match(line)
            if found and label not in out:
                out[label] = found.group(1)
    return out


def variable_step(title: str, body: str) -> str | None:
    """The words that set, delete or switch a named repository variable, or None."""
    text = " ".join(f"{title or ''}\n{operator_rules._outside_fences(body or '')}".split())
    for pattern in _VARIABLE_STEP:
        found = pattern.search(text)
        if found:
            return found.group(0)
    return None


def _act_id(text: str) -> str:
    """The id a `**Kept act:**` line names: its first word, backticks and
    trailing punctuation dropped."""
    word = (text.split() or [""])[0]
    return word.strip("`*_").rstrip(".,;:—-").strip("`")


def person_refusal(record: dict, acts, doc: dict | None = None) -> str | None:
    """Why `record` is refused as a card for a person, or None."""
    if not person_marked(record, doc):
        return None
    title, body = record.get("title") or "", record.get("body") or ""
    what = variable_step(title, body)
    if what:
        return VARIABLE.format(what=f"“{what}”")
    lines = declared(body)
    if KEPT_ACT in lines:
        act = _act_id(lines[KEPT_ACT])
        if act in acts:
            return None
        if SIGN_IN not in lines and PRODUCTION not in lines:
            return UNKNOWN_ACT.format(act=f"`{act}`" if act else "nothing",
                                      acts=", ".join(acts))
    if SIGN_IN in lines or PRODUCTION in lines:
        return None
    return NO_LINE


def person_findings(cards, details, doc: dict | None = None,
                    acts=None) -> list[str]:
    """One `person-card:` line per refused person-marked child, in order."""
    acts = tuple(acts) if acts is not None else kept_act_ids()
    out = []
    for rec in plan_seam.join(cards, details):
        why = person_refusal(rec, acts, doc)
        if why:
            out.append(_collapse(PERSON_FINDING.format(
                card=rec["identifier"], title=_collapse(rec.get("title") or ""), why=why)))
    return out


def person_note_line(lines: list[str]) -> str:
    """The one `Person cards:` line the epic's note carries, on every plan."""
    if not lines:
        return f"{PERSON_NOTE_PREFIX} none"
    idents = [line[len(PERSON_PREFIX):].split()[0] for line in lines]
    return (f"{PERSON_NOTE_PREFIX} {len(lines)} refused ({', '.join(idents)}) — a plan "
            "writes no card for a person but a kept act, the CEO's sign-in or a "
            "production step")


# --- CLI --------------------------------------------------------------------

def _append(path: str | None, lines: list[str], what: str) -> None:
    """Appended, never written: the seam, the proof reach and the held-repo
    check write the same structural file and the gate reads them all."""
    if not path or not lines:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            for line in lines:
                fh.write(line + "\n")
    except OSError as exc:
        print(f"plan ceo steps: could not append to the {what} {path}: {exc}",
              file=sys.stderr)


def _append_note(path: str | None, note: str, lines: list[str]) -> None:
    if not path:
        return
    try:
        lead = "\n" if os.path.isfile(path) and os.path.getsize(path) else ""
    except OSError:
        lead = ""
    _append(path, [lead + note] + [f"- {line}" for line in lines], "note file")


def _cmd_findings(args) -> int:
    cards = plan_proof_reach._records(plan_seam._stdin_json([]))
    details = plan_proof_reach._records(
        plan_proof_reach._json_file(args.detail_file, "the children detail"))
    unread = ""
    try:
        with open(args.artifact, encoding="utf-8") as fh:
            artifact_text: str | None = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        artifact_text, unread = None, f"{args.artifact}: {exc}"
    try:
        lines = findings(cards, details, artifact_text, unread)
        note = note_line(cards, details, lines)
    except Exception as exc:  # noqa: BLE001 — input to a critic, never a crash
        print(f"plan ceo steps: could not read the plan ({exc!r}) — no finding "
              "is written", file=sys.stderr)
        lines, note = [], f"{NOTE_PREFIX} UNKNOWN — the check could not read the plan ({exc!r})"
    try:
        persons = person_findings(cards, details)
        person_note = person_note_line(persons)
    except Exception as exc:  # noqa: BLE001 — input to a critic, never a crash
        print(f"plan ceo steps: could not read the person cards ({exc!r}) — no "
              "finding is written", file=sys.stderr)
        persons = []
        person_note = (f"{PERSON_NOTE_PREFIX} UNKNOWN — the check could not read the "
                       f"plan ({exc!r})")
    _append(args.structural_file, lines + persons, "structural file")
    _append_note(args.note_file, note, lines)
    _append_note(args.note_file, person_note, persons)
    for said, found in ((note, lines), (person_note, persons)):
        print(said)
        for line in found:
            print(line)
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("findings", help="ceo-step: lines for every unnamed child and "
                                        "person-card: lines for every refused card "
                                        "for a person; children-json on stdin")
    f.add_argument("--artifact", required=True, help="the plan artifact to read")
    f.add_argument("--detail-file", required=True,
                   help="children-detail records, for titles and bodies")
    f.add_argument("--structural-file", default=None,
                   help="the first critic's structural file, appended to")
    f.add_argument("--note-file", default=None,
                   help="the mechanical note, appended one CEO steps: line and "
                        "one Person cards: line")
    f.set_defaults(fn=_cmd_findings)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
