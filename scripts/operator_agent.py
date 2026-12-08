#!/usr/bin/env python3
"""The Operator Agent's card readers that the kept paths still use (DRE-8745,
epic DRE-8738; retired to these by DRE-9730, epic DRE-9716).

The CEO's decision of 2026-11-14 retired the run in which a model reads a card
and plans its step: a machine step is a typed row in the card's own pull
request, applied by fixed code with a receipt (`scripts/machine_steps.py`,
DRE-9721). DRE-9729 deleted the Operator Agent's workflow, and DRE-9730
removed what only it ran — this module's `select`, which read the cards
waiting on a person, and `decide`, which turned a model's answers into
decisions, together with the card file the model read. What is left is read
by the kept paths and decides nothing:

    ROOT                  this repository's root
    _repo_map() -> dict   `config/repo-map.json`, read on every call
    _lane(card) -> str    the lane a Linear issue node is in
    _labels(card) -> list the names of its labels
    _when(value)          an ISO time, or None

`scripts/operator_do.py`, `scripts/machine_steps.py` and
`scripts/operator_agent_apply.py`'s close path import them. It reads one file
and nothing else: no Linear, no model and no write.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)

REPO_MAP_PATH = os.path.join(ROOT, "config", "repo-map.json")


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _repo_map() -> dict:
    return {k: v for k, v in _load(REPO_MAP_PATH).items() if not k.startswith("_")}


def _labels(card: dict) -> list[str]:
    return [(n or {}).get("name") or "" for n in ((card.get("labels") or {}).get("nodes") or [])]


def _lane(card: dict) -> str:
    return (card.get("state") or {}).get("name") or ""


def _when(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)
