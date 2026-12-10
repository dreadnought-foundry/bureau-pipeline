#!/usr/bin/env python3
"""A bug's P0 to P5 level: one label on the card, read and written here and
nowhere else (DRE-9962).

THE SCALE. agent-bureau's `architecture/decisions/adr-bug-priority-scale.md`
(one of the five ADRs DRE-9315 recorded) defines six levels, P0 Emergency to P5 Wish. Each definition is
copied word for word into `config/bug-levels.json`, with the commit it was
read at, and `definitions()` returns them. Nothing here restates one.

THE LABEL. A level is the card label `bug-level:P<n>`, beside Linear's own
priority and never in it: Linear's priority has five values with "none" among
them, so it cannot hold six levels, and on this board Urgent has meant
"important" (DRE-4150). A Bug card's Linear priority is left untouched.

A LABEL COUNTS ONLY ONCE THE PIPELINE HAS CONFIRMED IT. Anyone can put a
`bug-level:` label on a card — `linear_ops.agent_label_refusal` does not
refuse one and `add_label` creates it on demand — so `level_of` (the label as
it stands) routes nothing. `confirmed_level` returns the label's level only
when the newest bug-level receipt in the card's comment window, in the
`spoken_thread.PIPELINE` voice, names that same level. A card read with no
comment window is unconfirmed, and so is one whose receipt has fallen out of
the newest `linear_ops.COMMENT_WINDOW` comments until the triage pass carries
it forward (`carried forward`). Every doubt reads as "no level".

`confirmed_level` does not look at a receipt's `<how>`. The critic's part is
enforced where the receipt is written: the triage pass (DRE-9965) posts a
receipt for a level `critic_confirms` names only after the critic confirmed
or lowered it, or the CEO re-rated it. Read here, any PIPELINE receipt naming
the label's level confirms it.

THE RECEIPT. `🐞 bug-level: P<n> · <how> · run <run url>`, posted by
`set_level` and by nothing else, where `<how>` is one of `HOWS`. A lowering
names the level it came from and why: `lowered by the critic from P<m>:
<reason>`. Outside an Actions run there is no run to name, and the
` · run <url>` part is left off rather than invented.

THE CEO'S RE-RATING. A comment the console signed (`CEO_VIA_CONSOLE`) whose
first line of his words under the console's heading opens `bug-level: P<n>`,
read by `groom_priority._first_line(body, console=True)`. Unlike the
groomer's `priority-confirmed`, a person's own Linear account does not count: a
re-rating overrides the critic, and that account is not verified as him
(DRE-3785). A console answer whose check could not run (`UNCHECKED`) and that
opens `bug-level:` is "cannot tell" — `CannotTell`, never a count.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_marker  # noqa: E402 — ONE reader of this run's URL
import console_receipt  # noqa: E402 — ONE reader of a console-signed receipt
import groom_priority  # noqa: E402 — ONE reader of a console answer's first line
import linear_ops  # noqa: E402 — ONE Linear client, and its one comment window
import spoken_thread  # noqa: E402 — ONE reader of who said what (DRE-3785)

CONFIG = Path(__file__).resolve().parent.parent / "config" / "bug-levels.json"

#: The label every bug is filed with (`repair_card.py`, `mirror_check.py`).
BUG_LABEL = "Bug"
LABEL_PREFIX = "bug-level:"
LEVELS = ("P0", "P1", "P2", "P3", "P4", "P5")
#: The label of each level, spelled out so the label-writer guard
#: (`scripts/label_writers.py`) can read every label `set_level` writes.
LEVEL_LABEL = {"P0": "bug-level:P0", "P1": "bug-level:P1",
               "P2": "bug-level:P2", "P3": "bug-level:P3",
               "P4": "bug-level:P4", "P5": "bug-level:P5"}
#: The opening of every receipt's first line.
RECEIPT = "🐞 bug-level:"
SET_BY_TRIAGE = "set by triage"
CONFIRMED_BY_CRITIC = "confirmed by the critic"
LOWERED_BY_CRITIC = "lowered by the critic"
RERATED_BY_CEO = "re-rated by the CEO"
RESTORED = "restored"
CARRIED_FORWARD = "carried forward"
#: How a level came to be, the six and no other. `LOWERED_BY_CRITIC` is a
#: stem, never a complete `how`: `set_level` refuses it bare, and a lowering
#: is written `lowered by the critic from P<m>`, with a reason beside it. A
#: caller checking a `how` against this tuple checks the stem.
HOWS = (SET_BY_TRIAGE, CONFIRMED_BY_CRITIC, LOWERED_BY_CRITIC, RERATED_BY_CEO,
        RESTORED, CARRIED_FORWARD)

#: Why a re-rating cannot be read: his answer's check could not run.
UNCHECKED_RERATING = "a console re-rating could not be checked"

_LEVEL_LABEL = re.compile(rf"{re.escape(LABEL_PREFIX)}(P[0-5])", re.I)
_LOWERED = re.compile(rf"{re.escape(LOWERED_BY_CRITIC)} from (P[0-5])")
_RECEIPT_LINE = re.compile(
    rf"^{re.escape(RECEIPT)}\s*(\S+)(?: · (.*?))?(?: · run (\S+))?\s*$")
_RERATING = re.compile(r"^\W*bug-level:\s*(P[0-5])(?!\w)", re.I)
_RERATING_SHAPE = re.compile(r"^\W*bug-level:", re.I)


class CannotTell(Exception):
    """Whether the CEO re-rated the bug cannot be known — his answer's check
    could not run. Never read as "he did not"."""


@dataclass(frozen=True)
class Receipt:
    """One bug-level receipt the pipeline posted."""

    #: None when the line names no level P0 to P5.
    level: str | None
    how: str
    created_at: str | None


# --------------------------------------------------------------------------- #
# the definitions                                                              #
# --------------------------------------------------------------------------- #

@lru_cache(maxsize=1)
def _config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


#: The levels that skip the limits — P0 and P1 — read from the file's
#: `skip_limits` (DRE-10067). `skips` reads the file itself, never this copy.
SKIP_LIMITS = tuple(_config()["skip_limits"])


def definitions() -> list[dict]:
    """The six levels, `{"level", "name", "definition"}`, P0 first — copies, so
    a caller cannot edit the data."""
    return [dict(row) for row in _config()["levels"]]


def critic_confirms(level: str) -> bool:
    """Whether the triage pass waits for the critic before it posts a
    receipt for `level` (P0, P1, P2). A question for the writer:
    `confirmed_level` never asks it."""
    return level in _config()["critic_confirms"]


def rank(level: str) -> int:
    """P0 = 0 to P5 = 5. Raises ValueError on anything else."""
    return LEVELS.index(level)


# --------------------------------------------------------------------------- #
# reading a card's labels                                                      #
# --------------------------------------------------------------------------- #

def _label_names(card: dict) -> list[str]:
    """The label names on a card, whether its labels came as Linear's
    `{"nodes": [{"name"}]}` or as a plain list of names or nodes."""
    labels = (card or {}).get("labels") or []
    if isinstance(labels, dict):
        labels = labels.get("nodes") or []
    names = []
    for label in labels:
        name = label.get("name") if isinstance(label, dict) else label
        if isinstance(name, str):
            names.append(name.strip())
    return names


def _level_labels(names: list[str]) -> list[str]:
    """Every `bug-level:` label, a level or not."""
    return [n for n in names if n.lower().startswith(LABEL_PREFIX)]


def _level(name: str) -> str | None:
    match = _LEVEL_LABEL.fullmatch(name)
    return match.group(1).upper() if match else None


def is_bug(card: dict) -> bool:
    return any(n.lower() == BUG_LABEL.lower() for n in _label_names(card))


def levels_on(card: dict) -> list[str]:
    """The level of every `bug-level:P<n>` label, in the card's order."""
    return [lv for lv in map(_level, _label_names(card)) if lv]


def level_of(card: dict) -> str | None:
    """The level of the card's one `bug-level:` label, confirmed or not —
    None for no such label, for two or more, or for one naming no level P0 to
    P5. Nothing routes on this; route on `confirmed_level`."""
    found = _level_labels(_label_names(card))
    return _level(found[0]) if len(found) == 1 else None


# --------------------------------------------------------------------------- #
# the receipts, and the confirmed level                                        #
# --------------------------------------------------------------------------- #

def _first_line(body: str | None) -> str:
    lines = [ln for ln in (body or "").replace("\r", "").split("\n")
             if ln.strip()]
    return lines[0].strip() if lines else ""


def _ordered(nodes) -> list[dict]:
    return sorted((n for n in nodes or [] if isinstance(n, dict)),
                  key=lambda n: n.get("createdAt") or "")


def receipts(nodes, viewer: str | None, *, card: str,
             verifier=None) -> list[Receipt]:
    """The bug-level receipts among `nodes`, oldest to newest: each comment
    whose first line opens `RECEIPT` and whose voice is `PIPELINE`.

    A comment carrying a console answer trailer is never the PIPELINE voice,
    so it is passed over before `spoken_thread.voices` is asked — a receipt
    read never fetches the console's key."""
    shaped = [n for n in _ordered(nodes)
              if _first_line(n.get("body")).startswith(RECEIPT)
              and not console_receipt.has_answer_trailer(
                  n.get("body") or "")]
    out = []
    for voice in spoken_thread.voices(shaped, viewer, card=card,
                                      verifier=verifier):
        if voice.kind != spoken_thread.PIPELINE:
            continue
        match = _RECEIPT_LINE.match(_first_line(voice.body))
        level = match.group(1).upper() if match else None
        out.append(Receipt(level if level in LEVELS else None,
                           (match.group(2) or "") if match else "",
                           voice.created_at))
    return out


def confirmed_level(card: dict, viewer: str | None) -> str | None:
    """`level_of(card)` when the newest receipt in the card's comment window,
    in the PIPELINE voice, names that same level; else None — and None for a
    card read with no comment window. The receipt's `how` is not read: the
    critic's confirmation is the writer's to wait for (`critic_confirms`)."""
    level = level_of(card)
    comments = (card or {}).get("comments")
    if level is None or comments is None:
        return None
    found = receipts(linear_ops.window_nodes(comments), viewer,
                     card=card.get("identifier") or "")
    return level if found and found[-1].level == level else None


def front_of_queue(card: dict, viewer: str | None) -> bool:
    """A Bug card whose confirmed level is P0, P1 or P2."""
    return is_bug(card) and \
        confirmed_level(card, viewer) in _config()["front_of_queue"]


def batched_by_groomer(card: dict, viewer: str | None) -> bool:
    """A Bug card whose confirmed level is P3, P4 or P5."""
    return is_bug(card) and \
        confirmed_level(card, viewer) in _config()["groomer_batches"]


def skips(level: str | None) -> bool:
    """Whether `level` is one of the file's `skip_limits` (P0, P1): the
    levels the automatic epic start, the epic cap and the sweep let past
    their limits (DRE-10067). Pure; None is False."""
    return level is not None and level in _config()["skip_limits"]


def skips_limits(card: dict, viewer: str | None) -> bool:
    """A Bug card whose confirmed level skips the limits. A `bug-level:`
    label with no matching receipt never skips, and neither does a card read
    with no comment window: every doubt reads as no level."""
    return is_bug(card) and skips(confirmed_level(card, viewer))


# --------------------------------------------------------------------------- #
# the CEO's re-rating                                                          #
# --------------------------------------------------------------------------- #

def ceo_rerating(nodes, viewer: str | None, *, card: str,
                 verifier=None) -> tuple[str, str] | None:
    """`(level, created_at)` of the CEO's newest re-rating, or None.

    Only `CEO_VIA_CONSOLE` counts. Raises `CannotTell` when a console answer
    whose check could not run opens `bug-level:` under its heading and is
    newer than his newest re-rating: that one might be his newest. An
    unchecked answer about anything else is passed over."""
    ordered = _ordered(nodes)
    newest = None
    unchecked_after = False
    for node, voice in zip(ordered, spoken_thread.voices(
            ordered, viewer, card=card, verifier=verifier), strict=True):
        if voice.kind == spoken_thread.CEO_VIA_CONSOLE:
            match = _RERATING.match(
                groom_priority._first_line(voice.body, console=True))
            if match:
                newest = (match.group(1).upper(), voice.created_at)
                unchecked_after = False
        elif voice.kind == spoken_thread.UNCHECKED and _RERATING_SHAPE.match(
                groom_priority._first_line(node.get("body"), console=True)):
            unchecked_after = True
    if unchecked_after:
        raise CannotTell(UNCHECKED_RERATING)
    return newest


# --------------------------------------------------------------------------- #
# the one writer                                                               #
# --------------------------------------------------------------------------- #

def _how_line(level: str, how: str, reason: str | None) -> str:
    """The receipt's `<how>`, or ValueError — asked before any request."""
    if level not in LEVELS:
        raise ValueError(f"{level!r} is not a level — one of {', '.join(LEVELS)}")
    lowered = _LOWERED.fullmatch(how or "")
    if lowered:
        if rank(lowered.group(1)) >= rank(level):
            raise ValueError(f"{lowered.group(1)} to {level} is not a lowering")
        if not (reason or "").strip():
            raise ValueError("a lowering by the critic needs its reason")
        if any(ch in reason for ch in "\r\n·"):
            raise ValueError("a reason is one line, with no '·'")
        return f"{how}: {reason.strip()}"
    if how == LOWERED_BY_CRITIC:
        raise ValueError(f"write {LOWERED_BY_CRITIC!r} as "
                         f"'{LOWERED_BY_CRITIC} from P<m>', naming the level")
    if how not in HOWS:
        raise ValueError(f"{how!r} is not one of {', '.join(HOWS)}")
    if reason is not None:
        raise ValueError(f"only {LOWERED_BY_CRITIC!r} carries a reason")
    return how


def _card_labels(identifier: str, lops) -> list[str]:
    return _label_names(lops.get_issue(identifier, fresh=True))


def set_level(identifier: str, level: str, how: str, *,
              reason: str | None = None, run_url: str | None = None,
              lops=linear_ops) -> str:
    """Leave the card carrying exactly `bug-level:<level>`, every other
    `bug-level:` label taken off, and post one receipt. Returns the receipt.

    A `how` outside `HOWS`, or a lowering with no reason, is refused before
    any request. A card already carrying the label gets no label write. A
    receipt that does not land raises: the label then stands unconfirmed, and
    routes nothing."""
    body = f"{RECEIPT} {level} · {_how_line(level, how, reason)}"
    run_url = run_url or agent_marker.run_url()
    if run_url:
        body += f" · run {run_url}"
    wanted = LEVEL_LABEL[level]
    names = _level_labels(_card_labels(identifier, lops))
    if not any(n.lower() == wanted.lower() for n in names):
        lops.add_label(identifier, wanted)
    for name in names:
        if name.lower() != wanted.lower():
            lops.remove_label(identifier, name)
    failed = lops.cmd_comment(identifier, body)
    if failed is not None:
        raise RuntimeError(f"the bug-level receipt on {identifier} did not "
                           f"land: {failed}")
    return body


def clear_level(identifier: str, *, lops=linear_ops) -> list[str]:
    """Take every `bug-level:` label off the card, post no receipt, and return
    the labels removed."""
    removed = _level_labels(_card_labels(identifier, lops))
    for name in removed:
        lops.remove_label(identifier, name)
    return removed
