"""What a stubbed `linear_ops.py` answers when the merge gate asks for a card's labels.

Every suite that runs `scripts/evaluate_and_merge.sh` to a merge swaps the pipeline's
`linear_ops.py` for a script that logs its argv and touches no network. Since DRE-11687
the gate also IMPORTS that module, through `check_before_merge.py`, to read the card's
labels before it merges. `answers_labels` gives such a stub that one read: run, it is
the stub it was; imported, it answers `get_issue` and logs nothing.

`CARD_LABELS` is the card's labels, separated by commas; unset, the card has none, so a
suite that is about something else merges as it did. `unreadable` is a read that fails,
and `crash` a module that cannot be imported at all.
"""
from __future__ import annotations

import textwrap

_READ = r'''#!/usr/bin/env python3
import os
if __name__ != "__main__":
    _said = os.environ.get("CARD_LABELS", "")
    if _said == "crash":
        raise SystemExit("the stub was asked to crash")

    def get_issue(card, *, fresh=False):
        if _said == "unreadable":
            raise RuntimeError("HTTP 502 from Linear")
        return {"identifier": card,
                "labels": {"nodes": [{"name": n} for n in _said.split(",") if n]}}
else:
'''


def answers_labels(stub: str) -> str:
    return _READ + textwrap.indent(stub.split("\n", 1)[1], "    ")

