#!/usr/bin/env python3
"""A plan's machine step is a checked row, and a plan whose machine step no
operation covers goes back to the planner (DRE-9728, epic DRE-9716).

A machine step — a repository variable set, a bot pull request opened, a
workflow dispatched — is a typed row in the pull request of the card that
owes it, applied after merge by fixed code with a receipt
(`scripts/machine_steps.py`, DRE-9783). The planner writes it as a fenced
```` ```machine-steps ```` block on that card: a JSON list of plans in
`operator_do_ops`' shape, without `card`. An OPERATOR card for the same step
waits in Hand-work, where nothing executes it, so this check refuses that
shape at plan time.

It is STRUCTURAL, in `plan_ceo_steps.py`'s shape: one line per finding,
`machine-step: <CARD> — <finding>`, appended to the structural file the seam
gate forwards into the first critic's result, so the round is a `SEND_BACK`
whatever the model wrote. A plan with no finding appends nothing.

## What is read, for every open child (`plan_critic.shipped_work_is_a_finding`)

Where the step acts is the child's `repo:` label, read through
`config/repo-map.json`, against `config/machine-steps.json`'s `applied_in`
and `config/operator-do.json`'s `org`:

* **in `applied_in`** — each block's rows are checked: `card` is set to the
  child's identifier and `operator_do_ops.check(plan, text, repo_map, slug,
  row=True)` runs, `text` the child's title and description with fenced code
  taken out, so every name a row uses must be quoted in the card's prose.
  Each refusal is a finding, and so is a block that is not a JSON list of
  objects, and so is a ```` ```machine-steps ```` opener line another fence
  holds as its text — `SWALLOWED` when a fence above was left open and took
  it in, `EXAMPLE` when a closed fence shows the whole block as an example: a
  block no reader sees is never "nothing to check", and the finding names
  the fence it is in. The blocks are read by `plan_artifact.fenced_blocks`, the one
  fence reader the plan checks share.
* **a product repository inside `org`** — a block there is one finding,
  `PRODUCT_SHAPE`, naming the child's own repository: nothing applies rows in
  that repository, so the step rides on a `repo:bureau-pipeline` sibling.
* **a repository outside `org`** — no operation reaches it. No operator-card
  and no product-repo finding fires; the note counts the child as `outside
  the operation table's org`, and the plan names the step in a `Step that
  needs the CEO:` paragraph instead. A block on such a child is still a
  finding (`OUTSIDE_BLOCK`), because nothing would ever apply it.

An operator card (`plan_proof_reach.is_operator_card`, PROOF titles excluded)
inside `org` whose title and description `operator_step_kind.classify` reads
as one of `row_kinds` — `config/operator-do.json`'s kinds but `script` — is
a finding (`OPERATOR_CARD`), followed by
`PRODUCT_SHAPE` when its repository is not in `applied_in`. A `deploy`, a
`script` or a person's step is not this check's.

CLI:
  findings --detail-file D [--structural-file S] [--note-file N]
      `children-json` records on stdin, `children-detail` records in D — the
      two reads `plan_ceo_steps.py findings` takes. Appends one
      `machine-step:` line per finding to S (never truncates it), and one
      `Machine steps:` line, with the findings under it, to N. Always exits 0.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import operator_do_ops  # noqa: E402
import operator_step_kind  # noqa: E402
import plan_artifact  # noqa: E402
import plan_critic  # noqa: E402
import plan_proof_reach  # noqa: E402
import plan_seam  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_MAP_PATH = os.path.join(ROOT, "config", "repo-map.json")
#: Read directly, never through `machine_steps`: that module imports
#: `door_reads`, which a plan step's reduced `linear_ops` cannot satisfy, and
#: an import that fails there ends the whole `bash -e` step.
MACHINE_STEPS_PATH = os.path.join(ROOT, "config", "machine-steps.json")

#: The fenced block's info-string.
INFO = "machine-steps"

#: What each structural line opens with, so the epic's note says which check.
FINDING_PREFIX = "machine-step:"

#: What the note line opens with.
NOTE_PREFIX = "Machine steps:"

#: The operation table's kinds that are never a row: a script reads, and its
#: card is not this check's.
NOT_A_ROW = ("script",)

#: The legal shape for a product repository's step — the contract text, word
#: for word, which `config/machine-steps.json`'s `_readme` paraphrases.
PRODUCT_SHAPE = ("a machine-steps block rides on a repo:bureau-pipeline card, whose "
                 "merge the Machine Steps workflow applies; move it to a "
                 "repo:bureau-pipeline sibling blocked by this card, quoting {repo} "
                 "in its prose")

OPERATOR_CARD = ("a {kind} step is a row on the card whose pull request carries it, "
                 "never an operator card")

NOT_A_LIST = "a machine-steps block is not a JSON list of objects ({why})"

OUTSIDE_BLOCK = ("a machine-steps block on a {repo} card is applied by nothing — no "
                 "operation reaches a repository outside {org}; name the step in a "
                 "\"Step that needs the CEO:\" paragraph of the plan instead")

NO_REPO = ("a machine-steps block on a card with no repo: label config/repo-map.json "
           "maps — where the step acts is unread")

SWALLOWED = ("{n} ```machine-steps opener line(s) sit inside another fenced block — "
             "an unclosed fence above takes them in as its own text, so no row in "
             "them is read; close that fence")

EXAMPLE = ("{n} ```machine-steps opener line(s) sit inside a closed fenced block "
           "({where}) — that block's text, an example, so no row in them is read; "
           "move a real block out of that fence, or give the example another info "
           "string")

OUTSIDE = "outside the operation table's org"


def _collapse(text: str) -> str:
    return " ".join(str(text).split())


# --- the config -------------------------------------------------------------

def load_repo_map(path: str | None = None) -> dict:
    """`{slug: owner/name}` off `config/repo-map.json`, its `_` notes dropped."""
    with open(path or REPO_MAP_PATH, encoding="utf-8") as fh:
        doc = json.load(fh)
    return {k: v for k, v in doc.items()
            if not k.startswith("_") and isinstance(v, str)}


def load_applied_in(path: str | None = None) -> list[str]:
    """`applied_in` off `config/machine-steps.json` — the repositories whose
    merge the Machine Steps workflow applies. Refused unless a list of slugs."""
    with open(path or MACHINE_STEPS_PATH, encoding="utf-8") as fh:
        applied = json.load(fh).get("applied_in")
    if not isinstance(applied, list) or not all(isinstance(s, str) for s in applied):
        raise ValueError("applied_in must be a list of repo slugs")
    return list(applied)


def row_kinds(ops: dict) -> tuple:
    """The operator-card kinds an operation covers, so the step is a row:
    every kind of the operation table but `NOT_A_ROW`, in its order."""
    return tuple(k for k in ops["kinds"] if k not in NOT_A_ROW)


def load_rules() -> dict:
    """The four files this check reads, once for the plan."""
    ops = operator_do_ops.load()
    return {"repo_map": load_repo_map(),
            "applied_in": load_applied_in(),
            "ops": ops,
            "row_kinds": row_kinds(ops),
            "step_kinds": operator_step_kind.load()}


# --- one child --------------------------------------------------------------

def blocks(body: str) -> list[str]:
    """The raw text of every fenced block whose info-string is `machine-steps`."""
    return plan_artifact.fenced_blocks(body or "", INFO)


def swallowed(body: str) -> list[str]:
    """The findings for `machine-steps` opener lines another fence holds as
    its own text, so no reader sees them as a block — read off the fence each
    line sits in, never off a count of openers.

    `EXAMPLE` for an opener whose own closer sits inside a fence that closes
    after it: a whole block shown as an example, the outer fence closed.
    `SWALLOWED` for every other: inside a fence that never closes, or one the
    block's own closer closed — a fence above left open, which took the block
    in as its text."""
    lines = (body or "").split("\n")
    unclosed, closed = 0, []
    for fence in plan_artifact.fences(body or ""):
        inner = lines[fence.first + 1:fence.last + (0 if fence.closed else 1)]
        for at, line in enumerate(inner):
            opened = plan_artifact.fence_opener(line)
            if not opened or opened[1] != INFO:
                continue
            if fence.closed and any(plan_artifact.fence_closes(rest, opened[0])
                                    for rest in inner[at + 1:]):
                closed.append(fence.lang)
            else:
                unclosed += 1
    out = [SWALLOWED.format(n=unclosed)] if unclosed else []
    if closed:
        where = ", ".join(dict.fromkeys(f"```{lang}" if lang else "no info string"
                                        for lang in closed))
        out.append(EXAMPLE.format(n=len(closed), where=where))
    return out


def slug_of(record: dict, repo_map: dict) -> str | None:
    """The first `repo:` label whose slug the map carries, or None."""
    for label in plan_proof_reach._labels(record):
        if label.startswith("repo:") and label[len("repo:"):].strip() in repo_map:
            return label[len("repo:"):].strip()
    return None


def _rows(raw: str) -> tuple:
    """`(rows, why)`: the block's plans, or None and why they are not."""
    try:
        value = json.loads(raw)
    except ValueError as exc:
        return None, f"it does not parse: {exc}"
    if not isinstance(value, list):
        return None, f"it is a JSON {type(value).__name__}"
    if not value:
        return None, "it is empty"
    if not all(isinstance(v, dict) for v in value):
        return None, "an item is not an object"
    return value, ""


def _block_findings(record: dict, slug: str, rules: dict, found: list[str],
                    lost: list[str]) -> list[str]:
    ident = record["identifier"]
    text = f"{record.get('title') or ''}\n{record.get('body') or ''}"
    out = list(lost)
    for raw in found:
        rows, why = _rows(raw)
        if rows is None:
            out.append(NOT_A_LIST.format(why=_collapse(why)))
            continue
        for row in rows:
            plan = dict(row, card=ident)
            _ok, refusals = operator_do_ops.check(plan, text, rules["repo_map"], slug,
                                                  doc=rules["ops"], row=True)
            out += refusals
    return out


def _operator_kind(record: dict, rules: dict, doc: dict | None = None) -> str | None:
    """The row kind of an operator card a machine could do, or None."""
    if not plan_proof_reach.is_operator_card(record, doc=doc):
        return None
    cls, kind, _evidence = operator_step_kind.classify(record.get("title") or "",
                                                       record.get("body") or "",
                                                       rules["step_kinds"])
    return (kind if cls == operator_step_kind.MACHINE and kind in rules["row_kinds"]
            else None)


def read_child(record: dict, rules: dict, doc: dict | None = None) -> tuple:
    """`(status, findings)` for one child: status is None for a child this
    check has nothing to read on, else `checked` or `outside`."""
    if not record.get("identifier") or not plan_critic.shipped_work_is_a_finding(record):
        return None, []
    body = record.get("body") or ""
    found_blocks = blocks(body)
    lost = swallowed(body)
    has_block = bool(found_blocks) or bool(lost)
    kind = _operator_kind(record, rules, doc)
    if not has_block and kind is None:
        return None, []
    repo_map, org = rules["repo_map"], rules["ops"]["org"]
    slug = slug_of(record, repo_map)
    repo = repo_map.get(slug or "")
    if repo is not None and not repo.startswith(org):
        found = [OUTSIDE_BLOCK.format(repo=repo, org=org)] if has_block else []
        return "outside", found
    applied = slug in rules["applied_in"]
    shape = PRODUCT_SHAPE.format(repo=repo) if repo and not applied else None
    found = []
    if kind is not None:
        found.append(OPERATOR_CARD.format(kind=kind) + (f" — {shape}" if shape else ""))
    if has_block:
        if repo is None:
            found.append(NO_REPO)
        elif shape:
            found.append(shape)
        else:
            found += _block_findings(record, slug, rules, found_blocks, lost)
    return "checked", found


# --- the plan ---------------------------------------------------------------

def survey(cards, details, rules: dict | None = None, doc: dict | None = None) -> list:
    """`(identifier, status, findings)` for every child the check read."""
    rules = rules or load_rules()
    out = []
    for rec in plan_seam.join(cards, details):
        status, found = read_child(rec, rules, doc)
        if status is not None:
            out.append((rec["identifier"], status, found))
    return out


def _lines(read: list) -> list[str]:
    return [_collapse(f"{FINDING_PREFIX} {ident} — {finding}")
            for ident, _status, found in read for finding in found]


def findings(cards, details, rules: dict | None = None, doc: dict | None = None) -> list[str]:
    """One `machine-step: <CARD> — <finding>` line per finding."""
    return _lines(survey(cards, details, rules, doc))


def note_line(read: list) -> str:
    """The one `Machine steps:` line the epic's note carries."""
    refused = [ident for ident, _status, found in read if found]
    outside = [ident for ident, status, _found in read if status == "outside"]
    line = f"{NOTE_PREFIX} {len(read)} checked, {len(refused)} refused"
    if refused:
        line += f" ({', '.join(refused)})"
    if outside:
        line += f"; {len(outside)} {OUTSIDE} ({', '.join(outside)})"
    if not read:
        line += (" — no open child carries a machine-steps block or is an operator "
                 "card a machine could do")
    return line


# --- CLI --------------------------------------------------------------------

def _append(path: str | None, lines: list[str], what: str) -> None:
    """Appended, never written: the seam, the proof reach, the CEO-step and
    the held-repo checks write the same structural file and the gate reads
    them all."""
    if not path or not lines:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            for line in lines:
                fh.write(line + "\n")
    except OSError as exc:
        print(f"plan machine steps: could not append to the {what} {path}: {exc}",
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
    try:
        read = survey(cards, details)
        lines, note = _lines(read), note_line(read)
    except Exception as exc:  # noqa: BLE001 — input to a critic, never a crash
        print(f"plan machine steps: could not read the plan ({exc!r}) — no finding "
              "is written", file=sys.stderr)
        lines, note = [], f"{NOTE_PREFIX} UNKNOWN — the check could not read the plan ({exc!r})"
    _append(args.structural_file, lines, "structural file")
    _append_note(args.note_file, note, lines)
    print(note)
    for line in lines:
        print(line)
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("findings", help="machine-step: lines for every finding; "
                                        "children-json on stdin")
    f.add_argument("--detail-file", required=True,
                   help="children-detail records, for titles and bodies")
    f.add_argument("--structural-file", default=None,
                   help="the first critic's structural file, appended to")
    f.add_argument("--note-file", default=None,
                   help="the mechanical note, appended one Machine steps: line")
    f.set_defaults(fn=_cmd_findings)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
