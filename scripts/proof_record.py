#!/usr/bin/env python3
"""The proof record's readers, shared by the merge gate and the PROOF close
(DRE-6141).

On 2026-10-07 three proof records whose criterion rows read `Not observed.`
merged on green CI and the critic's APPROVE, and DRE-5919's close-on-merge
marked their cards Done; DRE-5798 closed four minutes after its run posted a
`🔬 proof-waiting` hold naming the CEO's press. Neither half opened the record
or read the hold. Both now do, through this module:

1. **The proof-record branch rule** — `agent/DRE-<n>-proof-record`
   (`proof_record_branch`), moved from `proof_dispatch`.
2. **The criterion-table reader** — `criterion_table` (the table's own lines,
   which the record pull request's body copies, DRE-7813), `criterion_rows`, `is_closing_row`,
   `row_met`, `reading` and `_row`, moved from `hygiene_done`: the one shape a
   machine can read without judgment. Every row but a closing or merge
   criterion an older card still carries (`is_closing_row`: one of
   `CLOSING_ROW_WORDS`, in the shape of a merge the criterion leads with — to
   main, or the record merged or existing merged — or of the CEO or the
   operator closing the card or reading the record; since DRE-7773 the card
   closes on its approved, all-met record and a new record has no such row)
   must open with one of
   `MET_WORDS`, no hedge straight after it (`HEDGES`) — or be **accepted**
   (DRE-6244): open with `ACCEPTED by operator decision` and link, in the same
   cell, the operator's written decision as a Linear comment or a GitHub pull
   request comment (`row_accepted`). Only the link's shape is read; nothing
   here fetches it. An accepted row with no link is not met, and `unmet_row`
   says so. A `Not met. wording-only:` row (`row_wording`, DRE-7949) is a
   candidate, unmet on its own: it is accepted only by the record's critic —
   the checker, a run separate from the one that took the reading — through
   a `🔎 proof-row-accepted:` line in the verdict the caller binds to the
   head (`reading`'s `verdict`), never one in the record, in any other
   comment or in a row opening `ACCEPTED by checker`, and never for a row
   not observed. `summary` renders the reading as both PROOF closes post it.
   `row_waiting` (DRE-6488) names the event a `Not observed. waiting for …`
   row waits on, which the proof dispatch holds on instead of a re-run, and
   `row_not_before` (DRE-7316) the time such a row is stamped with, which
   lets that hold be one a time lifts.
   `row_cause` (DRE-6607) names the cause a `Not observed. cause: …` row
   carries — one of `proof_reach.causes()` — and `all_unmet_caused` says
   every unmet row carries one, which the dispatcher reads. Two markers
   (DRE-7740): `row_history` reads a `Not met. history: …` row — observed,
   failed, and on a window or run that cannot change, so it is not a cause
   — and `row_fixes` the `fix: DRE-<n>` that closes an unmet row's cell.
   Nothing reads a fix out of free prose. A cause row and a history row are
   both GAP rows (`gap_rows`, DRE-7952): unmet, but a re-run would read the
   same again, so `all_unmet_gaps` — every unmet row one of them — lets
   `shortfall` pass the record, and the PROOF close files the gaps as one
   fix card (`proof_gap`).
3. **The hold-discharge reader** — `open_holds`, moved from `proof_dispatch`;
   `open_holds_at` is the same reading with each hold's time, for the PROOF
   close (DRE-6489). `time_only` (DRE-7228) reads one of those holds as
   waiting only for a time — the `not-before=<T>` clause
   `linear_ops.py proof-waiting-until` writes, and nothing else — which the
   proof dispatcher lifts once the time passes. `unread_notes` (DRE-7743)
   finds a note opening `🔬 proof-observed` without its colon, which
   discharges nothing, and `unread_reply` is the one line the dispatcher
   answers it with.
4. **The record finder**, new: the ONE `.md` file the pull request ADDS under
   `docs/` or `architecture/` (`find_record`, over `gh pr view --json files`),
   read at a given sha through the contents API (`fetch`). No match, or two, is
   no record — never a fixed path. With no pull request open, the branch is
   judged by the same rule over GitHub's compare with the default branch
   (`branch_record`, DRE-9598) — never the card's `**Files:**` line.

`shortfall` is the one judgment both halves make over a record. `gather` is the
merge gate's feed: `python3 proof_record.py gather` writes the record the gate
reads with `--proof-record-file`, the same shape as `stacked_prs.py gather`.
`blob` is the proof run's (DRE-8259): `python3 proof_record.py blob` prints the
record file's path, blob sha and branch head, read before the agent and again
by the result step, so a run that left its record unchanged reads red.

A LEAF, on purpose: `reconcile` reads `os.environ["REPO"]` when it is imported,
and neither the merge gate's `Evaluate and merge` step nor linear-sync's
`Card → Done` step sets `REPO`. This module imports nothing that imports
`reconcile` or `hygiene` — `proof_reach`, for the cause words, is a leaf too —
and `tests/test_proof_record.py` imports it with
`REPO` unset.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import re
import subprocess  # nosec B404 — one fixed argv, `gh`, no shell
import sys
from collections import namedtuple
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_pr  # noqa: E402 — whose pull request it is, spelled once
import linear_ops  # noqa: E402 — the proof line's mark and tags, spelled once
import proof_reach  # noqa: E402 — the cause words, spelled once
import spoken_thread  # noqa: E402 — who said each comment, signature checked

# --------------------------------------------------------------------------- #
# the proof-record branch                                                      #
# --------------------------------------------------------------------------- #

_RECORD_BRANCH = re.compile(r"agent/DRE-\d+-proof-record")


def proof_record_branch(head_ref) -> bool:
    """Is `head_ref` a proof run's record branch, `agent/DRE-<n>-proof-record`?
    The fix-agent card, the re-run card and the merge gate read it."""
    return bool(_RECORD_BRANCH.fullmatch(head_ref or ""))


# --------------------------------------------------------------------------- #
# the criterion table                                                          #
# --------------------------------------------------------------------------- #

#: A criterion row naming one of these is the record's own merge or the CEO's
#: closing step, and is skipped — but only in one of the two shapes below, so
#: "Retry closes the loop" or "The nightly runs on main" is still judged.
CLOSING_ROW_WORDS = ("merged", "on main", "the ceo", "close")
#: A result cell opening with one of these, as a whole word, is met — unless a
#: hedge follows straight after it ("Met, but only…", "Pass with caveats").
MET_WORDS = ("met", "holds", "observed", "proven", "pass", "yes")
HEDGES = ("but", "only", "except", "partly", "partially", "with caveats?", "and no", "and not",
          "not")
#: A result cell opening with this is a criterion the operator accepted as
#: shown working but not as the card words it (DRE-6244, DRE-6773 — which rows
#: qualify is the card-quality standard's to say, never this reader's) —
#: accepted, not met, and only when the same cell links the written decision
#: (`_DECISION_LINK`).
ACCEPTED_OPENING = "accepted by operator decision"
#: What an accepted row with no linked decision is held for.
UNLINKED = "accepted without a linked decision"
#: A result cell opening with this, then the event, is a row waiting on
#: something no one on the card has to cause (DRE-6488): a release not yet
#: cut, a date not yet reached, a scheduled run that has not fired.
WAITING_OPENING = "Not observed. waiting for"
#: A result cell opening with this, then one of `proof_reach.causes()`, then
#: ` — ` and what the run saw instead, is a row the run cannot observe as the
#: card words it (DRE-6607): a re-run would read the same thing again.
CAUSE_OPENING = "Not observed. cause:"
#: A result cell opening with this, then the closed window or the finished run
#: with its PT time, ` — ` and what it recorded, is a row that was observed and
#: failed on something that cannot change (DRE-7740): every re-run reads the
#: same result. It is not a cause — the run did observe the row as worded.
HISTORY_OPENING = "Not met. history:"
#: A result cell opening with this, then `seen “<quote from the record>” —
#: differs: <what>`, is a CANDIDATE (DRE-7949): the mechanism was seen working
#: and only the card's wording, a quote, a time, a count or the way it was
#: observed differs. On its own it is unmet; the checker accepts it.
WORDING_OPENING = "Not met. wording-only:"
#: Opens a line of the critic's verdict comment accepting one candidate row:
#: `“<criterion, cut to 70 as _cut renders it>” — seen: “<quote>” — differs:
#: <what> — reason: <one sentence>`. The checker is the record's critic, a run
#: separate from the one that took the reading: it posts as the qa-bot App and
#: the proof run as the main bureau App, so the reading run can never write it.
ACCEPTANCE_MARK = "🔎 proof-row-accepted:"
#: A result cell opening with this is the reading run marking its own homework.
CHECKER_OPENING = "accepted by checker"
#: What a candidate is held for when its acceptance is the reading run's own —
#: a row opening `CHECKER_OPENING`, or the line written into the record or
#: into any comment but the bound critic verdict.
OWN_ACCEPTANCE = ("the acceptance is the reading run's own — only the critic's "
                  "verdict at the head accepts a wording-only row")
#: What a `Not observed.` row the checker named is held for.
NOT_SEEN = ("the checker accepts only a row seen working, and this one was "
            "not observed")
#: What a candidate is held for when the checker's seen-quote is not in it.
UNQUOTED = "the checker's acceptance quotes text the record does not hold"
#: What a candidate is held for when the checker's verdict carries an
#: acceptance whose criterion is no row's (DRE-8560) — said, so it is not
#: read as no acceptance at all; the quoted criteria follow it.
UNMATCHED = "the checker's acceptance names no row's criterion as the record writes it"
#: What the decline says of a bound verdict's line that opens `ACCEPTANCE_MARK`
#: but that `_ACCEPTANCE` does not read (DRE-9182) — said, so an acceptance
#: refused for its form is not read as no acceptance at all; each line follows
#: it, cut to 70. Such a line still accepts nothing.
UNREAD_FORM = ("acceptance line(s) in the checker's verdict were not read because of "
               "their form (nothing may come between the seen quote's closing ” and "
               "— differs)")

_FENCE = re.compile(r"^\s*(```|~~~)")
_SEPARATOR_CELL = re.compile(r":?-+:?")
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_MET = re.compile(rf"(?:{'|'.join(MET_WORDS)})\b")
_HEDGED = re.compile(rf"(?:{'|'.join(MET_WORDS)})\b[\s,;:—–-]*(?:{'|'.join(HEDGES)})\b")
_ACCEPTED = re.compile(rf"{ACCEPTED_OPENING}\b")
_WAITING = re.compile(r"not observed\.\s+waiting for\s+(\S.*)", re.IGNORECASE | re.DOTALL)
#: A waiting row's stamp (DRE-7316): the one clause, bracketed, right after
#: the event — followed by the `:` that opens what it would show, or nothing.
_STAMP = re.compile(rf"\s*\[{re.escape(linear_ops.NOT_BEFORE)}(?P<when>[^\]\s]*)\]"
                    r"(?=\s*(?::|$))")
#: The word after `cause:`, known or not, and whether ` — <what it saw>` follows.
_CAUSE = re.compile(r"not observed\.\s+cause:\s*([^\s—]+)(\s*—\s*\S)?",
                    re.IGNORECASE | re.DOTALL)
_HISTORY = re.compile(r"not met\.\s+history:\s*(\S.*)", re.IGNORECASE | re.DOTALL)
#: `fix: DRE-<n>[, DRE-<m>…]` closing the cell, `fix:` a word of its own — so
#: `prefix:` and `hotfix:` are not it — and nothing after the ids but a stop.
_FIXES = re.compile(r"(?<![\w-])fix:\s*(DRE-\d+(?:\s*,\s*DRE-\d+)*)\s*\.?\s*\Z",
                    re.IGNORECASE)
_FIX_ID = re.compile(r"DRE-\d+", re.IGNORECASE)
#: The written decision, bare or inside a markdown link: a Linear comment on a
#: card or a GitHub comment on a pull request. Its SHAPE is all that is read —
#: nothing fetches it, so nothing here says the comment exists, who wrote it,
#: or that it names a shipped decision; the critic follows the link.
_DECISION_LINK = re.compile(
    r"(?<![\w.-])(?:https?://)?(?:www\.)?"
    r"(?:linear\.app/[\w.-]+/issue/DRE-\d+/[^\s/#()<>\[\]|]+#comment-[\w-]+"
    r"|github\.com/[\w.-]+/[\w.-]+/pull/\d+#issuecomment-\d+)", re.IGNORECASE)
#: The bound critic verdict's own comment (DRE-7949): a GitHub comment on a
#: pull request, the whole URL. A verdict with no such link accepts nothing,
#: so the close can always link what accepted a row.
_VERDICT_LINK = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[\w.-]+/[\w.-]+/pull/\d+"
                           r"#issuecomment-\d+", re.IGNORECASE)
_WORDING = re.compile(r"not met\.\s+wording-only:", re.IGNORECASE)
_CHECKER = re.compile(rf"{CHECKER_OPENING}\b")
_NOT_OBSERVED = re.compile(r"not observed\.", re.IGNORECASE)
#: An acceptance line: `ACCEPTANCE_MARK` opening its line, then the four
#: parts in order, each quote curly and each part non-empty.
_ACCEPTANCE = re.compile(
    rf"^[ \t]*{re.escape(ACCEPTANCE_MARK)}[ \t]*“(?P<criterion>.+?)”[ \t]+—[ \t]+seen:[ \t]*"
    r"“(?P<seen>.+?)”[ \t]+—[ \t]+differs:[ \t]*\S.*?[ \t]+—[ \t]+reason:[ \t]*\S.*$",
    re.MULTILINE)
#: Any line `ACCEPTANCE_MARK` opens, as `_ACCEPTANCE` reads a line's start —
#: the lines a decline checks for a form `_ACCEPTANCE` does not read.
_ACCEPTANCE_OPENING = re.compile(rf"^[ \t]*{re.escape(ACCEPTANCE_MARK)}.*$", re.MULTILINE)
#: The record's own merge: the criterion leads with it — "Merged to main…",
#: "The record is on main", "docs/<record>.md merged to main".
_OWN_MERGE = re.compile(r"(?:merged to main|(?:the |this )?record (?:is )?(?:merged to|on) main"
                        r"|\S+\.md (?:is )?(?:merged to|on) main)\b")
#: The record merged, wherever it merged (DRE-7773), in one of two shapes the
#: criterion leads with: "The record is merged on `agent/DRE-<n>-proof-record`"
#: or "The record exists at the path above, merged on `main` from the branch
#: …", whose place before the merge has no `and`, `which`, `that` or `shows`.
#: After the merge only the clauses below may follow, to the criterion's end:
#: who opened it, and what the record itself holds, worded as the older cards
#: word it — bureau-pipeline #1149 row 10 and agent-bureau #3381 row 1. Any
#: other text after the merge ("…, with the gate holding a stale PR", "…, and
#: the sweep closes the card"), or a record that only REPORTS a merge ("The
#: record shows the pull request merged…"), is judged: a wording missed here
#: holds the record for a person, which is the safe way to miss.
_MERGED_AT = (r"merged(?: (?:on|to|into) [\w/<>.-]*[\w/<>-])?"
              r"(?: from (?:the branch )?[\w/<>.-]*[\w/<>-])?")
_OPENED_BY = r", opened by (?:the )?(?:operator|ceo)(?: by hand)?"
_ROWS_READ = (r",? with (?:every|each|all)(?: of the)?(?: [\w-]+)? (?:rows?|observations?)"
              r" (?:read|recorded|judged)(?: by the critic)?")
_OBSERVATIONS_RECORDED = (
    r",? and (?:every|each)(?: of the)?(?: [\w-]+)? observations? (?:is|are) recorded"
    r" against the live system with its command, its pt time and the quoted output"
    r"(?:,? or an explicit not observed\. statement naming why"
    r"(?: and the offline test that pins the same behaviou?r)?)?")
_RECORD_MERGED = re.compile(
    rf"(?:the |this )?(?:proof )?record (?:(?:is |was |has been )?{_MERGED_AT}(?:{_ROWS_READ})?"
    r"|exists (?:at|in) (?:(?!\b(?:and|which|that|shows?)\b)(?:[^.;:,]|\.(?=\w)))+, "
    rf"{_MERGED_AT}(?:{_OPENED_BY})?(?:{_OBSERVATIONS_RECORDED})?)\.?$")
#: The closing step: the CEO or the operator closes the card, or reads the record.
_CLOSING_STEP = re.compile(r"\bthe (?:ceo|operator)\b[^.;:]*?\b(?:clos(?:es|ed|e) (?:this card"
                           r"|the card|it)|reads? (?:the|this) (?:merged )?record)\b")

#: `rows` is None when the record holds no criterion table; `met`, `unmet`
#: and `accepted` are the (criterion, result) pairs that are not closing rows;
#: `caused` the (criterion, cause word) pairs of the unmet rows that carry one;
#: `checked` the (criterion, verdict comment URL) pairs of the accepted rows
#: the checker accepted (DRE-7949), and `refused` the ((criterion, result),
#: why) pairs of the unmet rows an acceptance named but could not accept;
#: `unread` the bound verdict's lines that open `ACCEPTANCE_MARK` in a form
#: `_ACCEPTANCE` does not read (DRE-9182).
Reading = namedtuple("Reading", "rows met unmet accepted caused checked refused unread",
                     defaults=((), (), ()))


def _cells(line: str) -> list:
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [c.strip().replace("\\|", "|") for c in _UNESCAPED_PIPE.split(row)]


def _is_row(line: str) -> bool:
    return line.lstrip().startswith("|")


def _is_separator(line: str) -> bool:
    return _is_row(line) and all(_SEPARATOR_CELL.fullmatch(c) for c in _cells(line))


def _cell(row: list, at: int) -> str:
    return row[at] if at < len(row) else ""


def criterion_table(text: str) -> list | None:
    """The first markdown table whose header row has a cell containing
    `criteri`, as its own lines — header, separator and rows, as written — or
    None when the record holds no such table. Tables inside fenced code are not
    tables. The record pull request's body copies these lines (DRE-7813)."""
    lines = (text or "").splitlines()
    fenced = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line):
            fenced = not fenced
            i += 1
            continue
        if fenced or not _is_row(line) or i + 1 >= len(lines) or not _is_separator(lines[i + 1]):
            i += 1
            continue
        start, i = i, i + 2
        while i < len(lines) and _is_row(lines[i]):
            i += 1
        if any("criteri" in c.lower() for c in _cells(line)):
            return lines[start:i]
    return None


def criterion_rows(text: str) -> list | None:
    """`criterion_table`'s rows as (criterion cell, the cell after it) pairs —
    or None when the record holds no such table."""
    table = criterion_table(text)
    if table is None:
        return None
    at = next(k for k, c in enumerate(_cells(table[0])) if "criteri" in c.lower())
    return [(_cell(r, at), _cell(r, at + 1)) for r in map(_cells, table[2:])]


def is_closing_row(criterion: str) -> bool:
    text = " ".join((criterion or "").replace("`", "").lower().split())
    if not any(word in text for word in CLOSING_ROW_WORDS):
        return False
    return (_OWN_MERGE.match(text) is not None or _RECORD_MERGED.match(text) is not None
            or _CLOSING_STEP.search(text) is not None)


def _plain(cell: str) -> str:
    return (cell or "").replace("*", "").replace("_", "").strip()


def row_met(result: str) -> bool:
    text = _plain(result).lower()
    return _MET.match(text) is not None and _HEDGED.match(text) is None


def _opens_accepted(result: str) -> bool:
    return _ACCEPTED.match(_plain(result).lower()) is not None


def row_accepted(result: str) -> bool:
    """Does the result cell open with `ACCEPTED_OPENING` and link the written
    decision in the same cell? `HEDGES` are not read: the link is the test."""
    return _opens_accepted(result) and _DECISION_LINK.search(result or "") is not None


def row_waiting(result: str) -> str | None:
    """The event a `Not observed.` row waits on, or None (DRE-6488).

    Only a cell that opens `Not observed.` and straight after it the two
    words `waiting for` (any case, markup stripped as `_plain` strips it) is
    a waiting row, and the text after them names the event. Every other
    reason after `Not observed.`, and every `Not met.`, is a row a re-run may
    re-observe. Only the cell's opening is read. A stamp the row carries
    (`row_not_before`, DRE-7316) is no part of the event: a stamped row and
    the same row unstamped wait on the same one."""
    found = _WAITING.match(_plain(result))
    if not found:
        return None
    event = found.group(1)
    stamp = _STAMP.search(event)
    if stamp and _stamped_time(stamp) is not None:
        event = event[:stamp.start()] + event[stamp.end():]
    return " ".join(event.split())


def _stamped_time(stamp) -> datetime | None:
    """The `_STAMP` match's time, or None when it has no UTC offset or does
    not parse — `linear_ops.cmd_proof_waiting_until`'s rule, read back."""
    try:
        moment = datetime.fromisoformat(stamp.group("when"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def row_not_before(result: str) -> datetime | None:
    """The time a waiting row is stamped with, or None (DRE-7316).

    A waiting row (`row_waiting`) whose event happens at or by a known time
    carries `[not-before=<ISO 8601 time with UTC offset>]` right after the
    event, before the `:` that opens what it would show — the clause
    `linear_ops.NOT_BEFORE` spells, in square brackets. A row with no stamp
    is prose and has no time, and so does a stamp with no offset or one
    that does not parse: nothing reads a date out of prose."""
    found = _WAITING.match(_plain(result))
    stamp = _STAMP.search(found.group(1)) if found else None
    return _stamped_time(stamp) if stamp else None


def _cause_said(result: str):
    """The `_CAUSE` match on the cell, markup and backticks stripped."""
    return _CAUSE.match(_plain(result).replace("`", ""))


def row_cause(result: str) -> str | None:
    """The cause word a `Not observed.` row carries, or None (DRE-6607).

    Only a cell that opens `CAUSE_OPENING` (any case, markup and backticks
    stripped), then one of `proof_reach.causes()`, then ` — ` and what the run
    saw instead, carries a cause. A word that is not one of the four carries
    none, and `unmet_row` says so. Only the cell's opening is read."""
    found = _cause_said(result)
    if found is None or found.group(2) is None:
        return None
    word = found.group(1)
    return word if word in proof_reach.causes() else None


def row_history(result: str) -> str | None:
    """What a `Not met. history:` row read, or None (DRE-7740).

    Only a cell that opens `HISTORY_OPENING` (any case, markup and backticks
    stripped as `row_cause` strips them) with text after it is a history row:
    a criterion that reads a window that had closed, or a run that had
    finished, before the run — so every re-run reads the same result. The
    text after the opening is returned. Only the cell's opening is read."""
    found = _HISTORY.match(_plain(result).replace("`", ""))
    return " ".join(found.group(1).split()) if found else None


def row_fixes(result: str) -> list:
    """The cards a row names as its fix, in order and once each — or [] (DRE-7740).

    Only `fix: DRE-<n>` or `fix: DRE-<n>, DRE-<m>` at the very end of the cell
    (markup and backticks stripped) names a fix: the cards whose shipping
    would make the row read differently. A DRE id anywhere else in the cell
    is evidence citing a card, never a fix, and a history row's `fix:` is not
    read — its window stays closed whatever ships."""
    if row_history(result) is not None:
        return []
    found = _FIXES.search(_plain(result).replace("`", ""))
    if found is None:
        return []
    return list(dict.fromkeys(i.upper() for i in _FIX_ID.findall(found.group(1))))


def _unknown_cause(result: str) -> str | None:
    """The word after `cause:` when it is not one of the four, else None."""
    found = _cause_said(result)
    if found is None:
        return None
    return None if found.group(1) in proof_reach.causes() else found.group(1)


def row_wording(result: str) -> bool:
    """Does the result cell open `WORDING_OPENING` (any case, markup and
    backticks stripped)? A candidate the checker may accept (DRE-7949)."""
    return _WORDING.match(_plain(result).replace("`", "")) is not None


def acceptances(body: str | None) -> list:
    """The (criterion, seen-quote) pairs of every `ACCEPTANCE_MARK` line in
    `body`, each opening its own line — whitespace folded, as `_cut` folds
    it. Whose body it is, is the caller's to say."""
    return [(" ".join(m.group("criterion").split()), " ".join(m.group("seen").split()))
            for m in _ACCEPTANCE.finditer(body or "")]


def unread_acceptances(body: str | None) -> list:
    """Every line of `body` that opens `ACCEPTANCE_MARK` but that
    `_ACCEPTANCE` does not read, stripped (DRE-9182). Each accepts nothing;
    the caller names them so their form is said."""
    return [m.group().strip() for m in _ACCEPTANCE_OPENING.finditer(body or "")
            if not _ACCEPTANCE.match(m.group())]


def _verdict_link(verdict) -> str | None:
    """The bound verdict's comment URL, or None when there is no verdict or
    its URL is not a GitHub pull request comment."""
    if not isinstance(verdict, dict) or not isinstance(verdict.get("body"), str):
        return None
    url = verdict.get("url")
    return url if isinstance(url, str) and _VERDICT_LINK.fullmatch(url) else None


def _folded(text: str) -> str:
    """`text` with each escaped pipe read as the pipe it stands for, as
    `_cells` reads a cell, and its whitespace collapsed (DRE-8560)."""
    return " ".join((text or "").replace("\\|", "|").split())


def _names(named: str, criterion: str) -> bool:
    """Is an acceptance's quoted criterion this row's, cut to 70 as `_cut`
    renders it? Both sides are `_folded` first, and the cut is taken from the
    row as the reader holds it or as the record's source spells it, pipes
    escaped — a pipe before character 70 moves the cut by one character.
    Equality, never a substring: no acceptance names another row (DRE-8560)."""
    folded = _folded(named)
    return folded in (_cut(_folded(criterion), 70),
                      _folded(_cut(criterion.replace("|", "\\|"), 70)))


def _naming(lines: list, criterion: str) -> list:
    """The seen-quotes of the acceptance lines whose criterion is this row's
    (`_names`)."""
    return [seen for named, seen in lines if _names(named, criterion)]


def _refusal(criterion: str, result: str, checker: list, own: list,
             stray: list = ()) -> str | None:
    """Why an unmet row an acceptance named was not accepted, or None. A
    candidate the checker named not at all, while its verdict carries
    acceptances naming no row (`stray`), is held for `UNMATCHED`."""
    if _CHECKER.match(_plain(result).lower()):
        return OWN_ACCEPTANCE
    wording = row_wording(result)
    if wording and _naming(own, criterion):
        return OWN_ACCEPTANCE
    if _NOT_OBSERVED.match(_plain(result)) and _naming(checker, criterion):
        return NOT_SEEN
    if wording and _naming(checker, criterion):
        return UNQUOTED
    if wording and stray:
        return f"{UNMATCHED}: " + "; ".join(f"“{_cut(named, 70)}”" for named in stray)
    return None


def reading(text: str, verdict=None, others=()) -> Reading:
    """The record's criterion table, judged.

    `verdict` is the critic verdict the caller binds to the head — its
    `{"body", "url"}`, qa-bot authored — or None (DRE-7949). A candidate row
    (`row_wording`) is accepted only when that verdict carries an
    `ACCEPTANCE_MARK` line whose criterion is the row's, cut to 70 (`_names`:
    an escaped pipe read as a pipe, DRE-8560), and whose seen-quote appears in
    the record's text. An acceptance that names no row is said against each
    candidate it left unmet (`UNMATCHED`). `others` are the bodies of every
    other comment the caller read: an acceptance there, or written into the
    record, or a row opening `CHECKER_OPENING`, accepts nothing and is named
    the reading run's own (`refused`). A `Not observed.` row is never accepted.
    The verdict's lines that open `ACCEPTANCE_MARK` in a form `_ACCEPTANCE`
    does not read are kept as `unread` (DRE-9182).
    The legacy `ACCEPTED_OPENING` row reads as it always has."""
    rows = criterion_rows(text)
    judged = [r for r in rows or [] if not is_closing_row(r[0])]
    url = _verdict_link(verdict)
    checker = acceptances(verdict["body"]) if url else []
    unread = unread_acceptances(verdict["body"]) if url else []
    stray = [named for named, _ in checker
             if not any(_names(named, criterion) for criterion, _ in rows or [])]
    own = acceptances(text) + [a for body in others or () for a in acceptances(body)]
    flat = " ".join((text or "").split())
    met, accepted, unmet, checked, refused = [], [], [], [], []
    for row in judged:
        criterion, result = row
        if row_met(result):
            met.append(row)
        elif row_accepted(result):
            accepted.append(row)
        elif row_wording(result) and any(seen in flat for seen in _naming(checker, criterion)):
            accepted.append(row)
            checked.append((criterion, url))
        else:
            unmet.append(row)
            why = _refusal(criterion, result, checker, own, stray)
            if why is not None:
                refused.append((row, why))
    caused = [(c, row_cause(r)) for c, r in unmet if row_cause(r)]
    return Reading(rows=rows, met=met, unmet=unmet, accepted=accepted, caused=caused,
                   checked=checked, refused=refused, unread=unread)


def all_unmet_caused(read: Reading) -> bool:
    """Is there an unmet row, and does every unmet row carry a cause word?
    The dispatcher reads it (DRE-6607)."""
    return bool(read.unmet) and len(read.caused) == len(read.unmet)


#: The kind `gap_rows` names a `Not met. history:` row with — beside the four
#: cause words, never one of them (DRE-7740).
HISTORY_KIND = "history"


def gap_rows(read: Reading) -> list:
    """`(criterion, kind)` for each unmet row that carries one of the four
    cause words or is a history row (DRE-7952): `kind` is the cause word, or
    `HISTORY_KIND`. A re-run reads either the same again, so such a row is a
    gap the PROOF close files as a fix card, never a hold. A row the checker
    accepted is accepted, so it is never here."""
    gaps = []
    for criterion, result in read.unmet:
        word = row_cause(result)
        if word is None and row_history(result) is not None:
            word = HISTORY_KIND
        if word is not None:
            gaps.append((criterion, word))
    return gaps


def all_unmet_gaps(read: Reading) -> bool:
    """Is there at least one judged row, and is every unmet row a gap row
    (`gap_rows`)? Such a record closes its PROOF card, gaps and all (DRE-7952)."""
    judged = bool(read.met or read.accepted or read.unmet)
    return judged and len(gap_rows(read)) == len(read.unmet)


def _cut(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _row(criterion: str, result: str) -> str:
    return f"“{_cut(criterion, 70)}” reads “{_cut(result.replace('*', ''), 50)}”"


def unmet_row(criterion: str, result: str) -> str:
    """An unmet row as `_row` renders it, with `UNLINKED` after it when the
    row opened as accepted but linked no decision, or the four cause words
    when its `cause:` names a fifth — the result kept, the reason added."""
    said = _row(criterion, result)
    if _opens_accepted(result):
        return f"{said} — {UNLINKED}"
    unknown = _unknown_cause(result)
    if unknown is not None:
        four = ", ".join(proof_reach.causes())
        return f"{said} — the cause word “{unknown}” is not one of the four: {four}"
    return said


def summary(read: Reading) -> str:
    """`<k> rows met`, and every accepted row by its criterion — what both
    PROOF closes say of the table (DRE-6244). A row the checker accepted is
    named with the verdict comment that accepted it (DRE-7949)."""
    said = f"{len(read.met)} rows met"
    parts = []
    legacy = [c for c, r in read.accepted if row_accepted(r)]
    if legacy:
        named = "; ".join(f"“{_cut(c, 70)}”" for c in legacy)
        parts.append(f"{len(legacy)} {ACCEPTED_OPENING}: {named}")
    parts += [f"“{_cut(c, 70)}” accepted by the checker ({url})" for c, url in read.checked]
    return f"{said}, " + "; ".join(parts) if parts else said


# --------------------------------------------------------------------------- #
# the card's holds                                                             #
# --------------------------------------------------------------------------- #

#: What a hold names when only the CEO's own login can discharge it (DRE-5925).
CEO_PRESS = "the CEO's press"
HOLD_MARK = f"{linear_ops.PROOF_MARK} {linear_ops.PROOF_WAITING_TAG}:"
OBSERVED_MARK = f"{linear_ops.PROOF_MARK} {linear_ops.PROOF_OBSERVED_MARK}:"


def _first_line(text: str | None) -> str:
    return (text or "").strip().split("\n", 1)[0].strip()


def open_holds(voices: list) -> list:
    """The `🔬 proof-waiting` holds nothing later on the thread discharged.

    Anyone's hold holds — a copy can only keep a card waiting. A later
    `🔬 proof-observed` from the pipeline's key or a person discharges the
    operator's holds; only his signed answer discharges one naming the CEO's
    press. An unsigned claim to be his answer discharges nothing, and nor does
    one whose signature could not be checked (DRE-4153)."""
    return [line for line, _ in open_holds_at(voices)]


def open_holds_at(voices: list, *,
                  discharge: tuple = (spoken_thread.PIPELINE, spoken_thread.PERSON)) -> list:
    """`open_holds`, each as `(first line, createdAt)` — the PROOF close
    weighs a hold against the merge's time (DRE-6489); the dispatcher reads
    `open_holds` and never the time. A `🔬 proof-observed` discharges from a
    voice of `discharge`; the dispatcher's lane read, whose every voice is
    UNKNOWN, widens it to those too (DRE-7967)."""
    held: list = []
    for voice in voices:
        body = (voice.body or "").lstrip()
        if body.startswith(HOLD_MARK):
            held.append((_first_line(body), voice.created_at))
        elif voice.kind == spoken_thread.UNCHECKED:
            continue  # neither his answer nor a refused one: it discharges nothing
        elif voice.kind == spoken_thread.CEO_VIA_CONSOLE:
            held = [h for h in held if CEO_PRESS not in h[0]]
        elif (body.startswith(OBSERVED_MARK)
              and voice.kind in discharge):
            held = [h for h in held if CEO_PRESS in h[0]]
    return held


#: The mark with nothing after it: what a note opens that was meant to be a
#: `🔬 proof-observed` line, colon or not (DRE-7743).
OBSERVED_STEM = f"{linear_ops.PROOF_MARK} {linear_ops.PROOF_OBSERVED_MARK}"
#: Opens the sweep's reply to a note that opens `OBSERVED_STEM` without the
#: colon. Never `OBSERVED_STEM` itself, or the reply would be answered too.
UNREAD_MARK = f"{linear_ops.PROOF_MARK} proof-note-unread:"


def unread_notes(voices: list) -> list:
    """The voices opening `OBSERVED_STEM` followed by anything but the colon
    (DRE-7743). The mark stays exact — `open_holds` reads none of them as a
    discharge — so each is a note that discharged nothing and said nothing.
    On 2026-10-18 DRE-5407's opened `🔬 proof-observed —`, and the card was
    named held for two days with nothing on it saying why."""
    out = []
    for voice in voices:
        body = (voice.body or "").lstrip()
        if body.startswith(OBSERVED_STEM) and not body.startswith(OBSERVED_MARK):
            out.append(voice)
    return out


def unread_reply(voice) -> str:
    """The one line the sweep answers an unread note with: its time, its
    first line quoted, that it discharged nothing, and why. The quote is the
    note's own text posted under the pipeline's key, so it carries no verdict
    marker."""
    import merge_gate  # noqa: PLC0415 — lazy: it imports this module lazily too

    quoted = merge_gate.without_verdict_markers(_cut(_first_line(voice.body), 200))
    return (f"{UNREAD_MARK} the note of "
            f"{spoken_thread.pacific_label(voice.created_at)} “{quoted}” "
            f"discharged nothing — a note is read only when it opens "
            f"“{OBSERVED_MARK}” with the colon, and a dash or anything else in "
            f"its place is not read as one. Post it again opening "
            f"“{OBSERVED_MARK}” to discharge the hold.")


def unanswered_notes(voices: list) -> list:
    """`unread_notes` the thread carries no `unread_reply` for yet — the
    reply is posted once, and found again by its whole line."""
    said = {_first_line(v.body) for v in voices}
    return [v for v in unread_notes(voices) if unread_reply(v) not in said]


#: What opens a hold's `needs` half; the half is the text after the last one.
_NEEDS = "— needs"


def time_only_clause(line: str | None) -> str | None:
    """The `not-before=<T>` clause of a hold that waits only for a time, as
    written — or None (DRE-7228).

    A hold is time-only when, and only when, its first line is what
    `linear_ops.py proof-waiting-until` writes: `🔬 proof-waiting: <anything>
    — needs not-before=<T>`, the whole `needs` half — the text after the
    line's last `— needs` — being that one clause and nothing else, `<T>`
    parsing as an ISO 8601 time with a UTC offset, and the line not naming
    `CEO_PRESS`. A clause beside other words, a time with no offset, and
    prose naming a date are all not time-only: nothing reads a date out of
    prose. Read it over what `open_holds` returns, so a hold a later note
    discharged is never read again."""
    line = _first_line(line)
    if not line.startswith(HOLD_MARK) or CEO_PRESS in line or _NEEDS not in line:
        return None
    needs = line.rpartition(_NEEDS)[2]
    if not needs[:1].isspace():
        return None
    clause = needs.strip()
    if not clause.startswith(linear_ops.NOT_BEFORE):
        return None
    try:
        moment = datetime.fromisoformat(clause[len(linear_ops.NOT_BEFORE):])
    except ValueError:
        return None
    return clause if moment.tzinfo is not None else None


def time_only(line: str | None) -> datetime | None:
    """The time a time-only hold waits for (`time_only_clause`), or None."""
    clause = time_only_clause(line)
    if clause is None:
        return None
    return datetime.fromisoformat(clause[len(linear_ops.NOT_BEFORE):])


# --------------------------------------------------------------------------- #
# the record                                                                   #
# --------------------------------------------------------------------------- #

#: Where a proof run writes its record: one new `.md` file under either — the
#: roots the hygiene lane reads a merged record from (`hygiene_done.RECORD_ROOTS`
#: is this tuple). Narrower would hold most records: bureau-pipeline keeps its
#: proofs under `docs/` (#772 added `docs/claude-limit-recovery-proof-2026-10.md`),
#: agent-bureau under `architecture/proofs/`, and nothing re-runs a held record.
RECORD_DIRS = ("docs/", "architecture/")
ADDED = "ADDED"

#: The record a pull request carries. `text` is None when there is none to
#: judge — none found, or none readable — and `detail` then says why.
Record = namedtuple("Record", "path text detail")


def _one_line(text, limit: int = 300) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _under(files: list) -> list:
    """The entries of a read file list that are `.md` files under `RECORD_DIRS`."""
    return [f for f in files if f["path"].startswith(RECORD_DIRS) and f["path"].endswith(".md")]


def find_record(files, subject: str = "the pull request") -> tuple:
    """`(path, None)` for the single `.md` file the pull request ADDS under
    `RECORD_DIRS`, or `(None, why)` — no such file, two or more, or a file
    list that cannot be read. `files` is `gh pr view --json files`'s list;
    each entry carries `path` and `changeType`. `subject` names what adds
    them in `why`: a branch's files are judged by this same rule
    (`branch_record`, DRE-9598)."""
    if not isinstance(files, list):
        return None, f"{subject}'s file list could not be read"
    entries = [f for f in files if isinstance(f, dict) and isinstance(f.get("path"), str)]
    if len(entries) != len(files):
        return None, f"{subject}'s file list could not be read"
    under = _under(entries)
    added = [f["path"] for f in under if f.get("changeType") == ADDED]
    if len(added) == 1:
        return added[0], None
    if len(added) > 1:
        return None, (f"{subject} adds {len(added)} records — {', '.join(added)} — "
                      "and a proof record is one file")
    others = ", ".join(f"{f['path']} ({str(f.get('changeType') or 'unknown').lower()})"
                       for f in under)
    return None, (f"{subject} adds no .md file under " + " or ".join(RECORD_DIRS)
                  + (f" — it touches {others}" if others else ""))


def _gh(args: list) -> str:
    """`gh <args>`'s stdout, or RuntimeError — never a guessed answer."""
    try:
        done = subprocess.run(["gh", *args], capture_output=True, text=True,  # nosec B603 B607
                              check=False, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or f"gh exited {done.returncode}").strip())
    return done.stdout


def record_text(repo: str, path: str, ref: str, gh=None) -> str:
    """The file's text at `ref`, through the contents API — the call
    `hygiene_done._record_text` makes at the default branch. Raises on a read
    that fails or answers without the content."""
    doc = json.loads((gh or _gh)(["api", f"repos/{repo}/contents/{quote(path)}?ref={ref}"])
                     or "null") or {}
    if not isinstance(doc, dict) or doc.get("encoding") != "base64":
        raise ValueError(f"{path} came back without its content")
    return base64.b64decode(doc.get("content") or "").decode("utf-8")


def fetch(repo: str, files, ref: str, gh=None) -> Record:
    """The pull request's record, read at `ref`. Never raises: a record not
    found, or not read, is a `Record` with no text and the reason."""
    path, why = find_record(files)
    if path is None:
        return Record(None, None, why)
    try:
        return Record(path, record_text(repo, path, ref, gh), None)
    except (RuntimeError, ValueError, TypeError, binascii.Error, UnicodeDecodeError) as exc:
        return Record(path, None, f"{path} could not be read at {ref}: {_one_line(exc)}")


#: The record file as a run found it or left it (DRE-8259): its path, its
#: blob's sha, and the record branch's head commit it was read at.
Blob = namedtuple("Blob", "path sha commit")

#: The record a branch adds over the default branch (DRE-9598). `added` is
#: every `.md` the branch ADDS under `RECORD_DIRS`, in path order; `path` is
#: that one path when `added` holds exactly one, else None, and `why` is then
#: `find_record`'s reason — None when `path` is set.
BranchRecord = namedtuple("BranchRecord", "path added why")

#: GitHub's compare names a file's change in lower case, `gh pr view` in
#: `find_record`'s words: one rule judges both lists (DRE-9598).
_COMPARE_STATUS = {"added": ADDED, "removed": "DELETED", "modified": "MODIFIED",
                   "renamed": "RENAMED", "copied": "COPIED", "changed": "CHANGED",
                   "unchanged": "UNCHANGED"}


def _read_json(gh, path: str):
    """`gh api <path>` parsed — RuntimeError on a read GitHub refused, and on
    an answer that is not JSON."""
    try:
        return json.loads(gh(["api", path]) or "null")
    except ValueError as exc:
        raise RuntimeError(f"{path} answered no JSON: {_one_line(exc)}") from exc


def branch_record(repo: str, branch: str, gh=None) -> BranchRecord:
    """The record `branch` adds over the repository's default branch
    (DRE-9598): the files GitHub's compare lists, read as `find_record`
    reads a pull request's — `status: "added"` is `ADDED` — so a branch and
    its pull request are judged by one rule. Two reads through `gh`: the
    repository, for its `default_branch`, then
    `repos/<repo>/compare/<default>...<branch>`. Raises RuntimeError on a
    read GitHub refused, or an answer that is not one; a branch adding no
    record, or two or more, is GitHub's answer — a `BranchRecord` with no
    `path` and every record it adds in `added`. Its callers are
    `_blob_path`, `proof_dispatch._branch_source` and
    `proof_overdue._record`; none of them reads a card's `**Files:**` line."""
    gh = gh or _gh
    about = _read_json(gh, f"repos/{repo}")
    default = about.get("default_branch") if isinstance(about, dict) else None
    if not isinstance(default, str) or not default:
        raise RuntimeError(f"repos/{repo} answered no default branch")
    path = f"repos/{repo}/compare/{quote(default)}...{quote(branch)}"
    compared = _read_json(gh, path)
    listed = compared.get("files", []) if isinstance(compared, dict) else None
    if not isinstance(listed, list) or not all(
            isinstance(f, dict) and isinstance(f.get("filename"), str) for f in listed):
        raise RuntimeError(f"{path} answered no file list")
    files = [{"path": f["filename"],
              "changeType": _COMPARE_STATUS.get(str(f.get("status")),
                                                str(f.get("status") or "").upper())}
             for f in listed]
    found, why = find_record(files, subject="the branch")
    added = tuple(sorted(f["path"] for f in _under(files) if f["changeType"] == ADDED))
    return BranchRecord(found, added, why)


def _blob_path(repo: str, branch: str, gh) -> tuple:
    """`(path, None)` for the record the branch's open pull request adds
    (`find_record`, the file the gate and the body read), else for the one
    `.md` the branch adds over the default branch under `RECORD_DIRS`
    (`branch_record`, DRE-9598); `(None, why)`. The card's `**Files:**` line
    is not read. A read GitHub refused raises."""
    prs = json.loads(gh(["pr", "list", "--repo", repo, "--head", branch,
                         "--state", "open", "--json", "number,isCrossRepository"]) or "null")
    if not isinstance(prs, list):
        return None, f"the open pull requests of {branch} could not be read"
    prs = card_pr.our_own(prs)
    if prs:
        view = json.loads(gh(["pr", "view", str(prs[0]["number"]), "--repo", repo,
                              "--json", "files"]) or "null")
        return find_record(view.get("files") if isinstance(view, dict) else None)
    found = branch_record(repo, branch, gh)
    return found.path, found.why


def record_blob(repo: str, card: str, description: str = "", gh=None) -> tuple:
    """`(Blob, None)` for the record file on `agent/<card>-proof-record` at
    the branch's head now, or `(None, why)` — no branch (a first run), no
    record file, or a read that failed. Never raises: a run with no baseline
    reports as it did before one existed, so nothing is called unchanged
    without both reads in hand. The BLOB is what a caller compares: a resumed
    run always moves the head with its merge of main (DRE-8162). With no open
    pull request the record is the one the branch adds (`branch_record`,
    DRE-9598); `description` is kept for its callers and no longer read."""
    gh = gh or _gh
    branch = f"agent/{card}-proof-record"
    try:
        ref = json.loads(gh(["api", f"repos/{repo}/git/ref/heads/{branch}"]) or "null")
        commit = ref["object"]["sha"]
    except (RuntimeError, ValueError, TypeError, KeyError) as exc:
        return None, f"{branch} could not be read: {_one_line(exc)}"
    try:
        path, why = _blob_path(repo, branch, gh)
        if path is None:
            return None, why
        doc = json.loads(gh(["api", f"repos/{repo}/contents/{quote(path)}?ref={commit}"])
                         or "null")
        sha = doc["sha"]
    except (RuntimeError, ValueError, TypeError, KeyError, IndexError) as exc:
        return None, f"the record of {branch} could not be read at {commit}: {_one_line(exc)}"
    if not isinstance(sha, str) or not sha:
        return None, f"{path} came back without its blob sha"
    return Blob(path, sha, commit), None


def shortfall(record: Record, verdict=None, others=()) -> str | None:
    """Why this record does not prove its card, or None when every judged row
    is met or accepted, or every unmet row is a gap row (`all_unmet_gaps`,
    DRE-7952) — the one judgment the merge gate and the PROOF close make.
    `verdict` and `others` are `reading`'s: the bound critic verdict and
    every other comment's body (DRE-7949)."""
    if record is None or record.text is None:
        detail = getattr(record, "detail", None) or "nothing was read"
        return f"no proof record could be read — {_one_line(detail)}"
    path = record.path or "the record"
    read = reading(record.text, verdict, others)
    if read.rows is None:
        return f"{path} has no criterion table"
    if read.unmet and not all_unmet_gaps(read):
        refused = dict(read.refused)
        rows = "; ".join(f"{_row(c, r)} — {refused[(c, r)]}" if (c, r) in refused
                         else unmet_row(c, r) for c, r in read.unmet)
        said = f"{path} has {len(read.unmet)} row(s) not met: {rows}"
        if read.unread:
            said += f"; {UNREAD_FORM}: " + "; ".join(f"“{_cut(line, 70)}”"
                                                     for line in read.unread)
        return said
    if not read.met and not read.accepted and not read.unmet:
        return f"{path} has a criterion table with no row but its closing step"
    return None


# --------------------------------------------------------------------------- #
# the merge gate's feed                                                        #
# --------------------------------------------------------------------------- #


def gather(view, repo: str, sha: str, gh=None) -> dict:
    """The record the merge gate is handed with `--proof-record-file`. Off a
    proof-record branch the rule does not apply and nothing is read. `alone`
    says that the record is the one file the pull request changes (DRE-13710)."""
    branch = view.get("headRefName") if isinstance(view, dict) else None
    if not proof_record_branch(branch):
        return {"applies": False, "branch": branch}
    files = view.get("files")
    found = fetch(repo, files, sha, gh)
    return {"applies": True, "path": found.path, "text": found.text, "detail": found.detail,
            "alone": found.path is not None and len(files) == 1}


def read_payload(payload) -> Record | None:
    """Parse what `gather` wrote: None when the rule does not apply, else the
    record — and anything that is not provably a record is one with no text,
    which the gate holds on."""
    if isinstance(payload, dict) and payload.get("applies") is False:
        return None
    if not isinstance(payload, dict) or payload.get("applies") is not True:
        return Record(None, None, "the proof record file is not a record")
    path, text = payload.get("path"), payload.get("text")
    if text is not None and not isinstance(text, str):
        return Record(None, None, "the proof record file carries no text")
    if text is None:
        return Record(path if isinstance(path, str) else None, None,
                      str(payload.get("detail") or "the record was not read"))
    return Record(path if isinstance(path, str) else None, text, None)


def _cmd_gather(args) -> int:
    try:
        with open(args.pr_view_file, encoding="utf-8") as fh:
            view = json.load(fh)
    except (OSError, ValueError) as exc:
        view = None
        print(f"proof_record: the pull request record could not be read: {exc}",
              file=sys.stderr)
    if view is None:
        # Nothing says which branch this is, so nothing says the rule is off:
        # the gate checks the branch itself and holds a proof record on this.
        record = {"applies": True, "path": None, "text": None,
                  "detail": "the pull request record could not be read"}
    else:
        record = gather(view, args.repo, args.head_sha)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    if not record["applies"]:
        print("proof_record: not a proof-record branch — the rule does not apply")
    elif record["text"] is None:
        print(f"proof_record: no record to judge — {_one_line(record['detail'])}")
    else:
        print(f"proof_record: read {record['path']} at {args.head_sha}")
    return 0


def _cmd_blob(args) -> int:
    blob, why = record_blob(args.repo, args.card, os.environ.get("CARD_DESCRIPTION", ""))
    if blob is None:
        print(f"proof_record: no baseline — {_one_line(why)}", file=sys.stderr)
    else:
        print("\t".join(blob))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    cmd = sub.add_parser("blob", help="print the record file's path, blob sha and commit "
                                      "on the card's record branch (DRE-8259)")
    cmd.add_argument("--repo", required=True)
    cmd.add_argument("--card", required=True)
    cmd.set_defaults(fn=_cmd_blob)
    cmd = sub.add_parser("gather", help="write the merge gate's proof record")
    cmd.add_argument("--repo", required=True)
    cmd.add_argument("--pr-view-file", required=True,
                     help="the gate's one `gh pr view` read — its headRefName "
                          "and files[] say whether and where there is a record")
    cmd.add_argument("--head-sha", required=True,
                     help="the evaluated head: the record is read there")
    cmd.add_argument("--out", required=True)
    cmd.set_defaults(fn=_cmd_gather)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
