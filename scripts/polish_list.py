#!/usr/bin/env python3
"""The one reader of a pre-launch project's polish list (DRE-10831, epic DRE-10828).

## Why a follow-up waits

The CEO agreed on 2026-12-14 (epic DRE-10828, decision key `group-prs`) to
"group and freeze": until a `prelaunch` project's first version ships, a
follow-up is built only when a first-version flow needs it, and the rest goes
on the project's polish list. The list's home is one label, `polish-list`
(`LABEL`), written exactly so.

## Who reads it

This module, and nothing else. The sweep (`scripts/reconcile.py`) imports
it today. The follow-up writer (`scripts/review_follow_up.py`, DRE-10842) and
the groomer (DRE-10833) are owed the same import by their own cards, rather
than comparing the label themselves, so the three cannot disagree about what
is on the list.

  * `labeled(labels)` — the card wears `LABEL`, compared case-insensitively.
    The Urgent fast path reads only this: it never moves a polish card, in
    any stage, because it cannot read another owner's stage.
  * `frozen(labels, stage)` — the card wears `LABEL` AND its project's
    effective stage is exactly `release_stage.PRELAUNCH`. The sweep's
    promotion reads this: a frozen card stays in Queued. Every other stage,
    `None` included, is not frozen, so a stage that could not be read (which
    `release_stage` reads `live`) never holds a card.
  * `reason(repo)` — the words after `polish-list — ` on the promotion's hold
    line, so the sweep and the groomer say the same thing.

The freeze ends two ways, both a person's: the CEO marks the project `live`
(`standards/release-stage.md`), or a person removes the label.

Stdlib only.
"""
from __future__ import annotations

from collections.abc import Iterable

import release_stage

#: The polish list's label, written exactly so.
LABEL = "polish-list"


def _names(labels: Iterable | None) -> list[str]:
    """Label names, from plain strings or Linear's `{"name": …}` nodes."""
    names = []
    for label in labels or ():
        if isinstance(label, dict):
            label = label.get("name")
        if isinstance(label, str):
            names.append(label)
    return names


def labeled(labels: Iterable | None) -> bool:
    """True when `LABEL` is among `labels`, compared case-insensitively."""
    return LABEL in {name.strip().lower() for name in _names(labels)}


def frozen(labels: Iterable | None, stage: str | None) -> bool:
    """True only when the card is `labeled` and `stage` is exactly
    `release_stage.PRELAUNCH`."""
    return labeled(labels) and stage == release_stage.PRELAUNCH


def reason(repo: str) -> str:
    """The promotion hold line's text after `polish-list — `."""
    return (f"{repo} is prelaunch; frozen until the project is marked live or a "
            "person removes the label")
