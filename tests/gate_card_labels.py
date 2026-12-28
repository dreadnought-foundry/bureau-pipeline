"""What a stubbed `linear_ops.py` answers when the merge gate asks for a card's labels.

Every suite that runs `scripts/evaluate_and_merge.sh` to a merge swaps the pipeline's
`linear_ops.py` for a script that logs its argv and touches no network. Since DRE-11687
the gate also IMPORTS that module, through `check_before_merge.py`, to read the card's
labels before it merges. `answers_labels` gives such a stub that one read: run, it is
the stub it was; imported, it answers `get_issue` and logs nothing.

`CARD_LABELS` is the card's labels, separated by commas; unset, the card has none, so a
suite that is about something else merges as it did. `CARD_LABELS_DRE_7` is one card's
own. `unreadable` is a read that fails, and `crash` a module that cannot be imported at
all.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_READ = r'''#!/usr/bin/env python3
import os
if __name__ != "__main__":
    _said = os.environ.get("CARD_LABELS", "")
    if _said == "crash":
        raise SystemExit("the stub was asked to crash")

    def get_issue(card, *, fresh=False):
        _said = os.environ.get("CARD_LABELS_" + card.replace("-", "_"), os.environ.get("CARD_LABELS", ""))
        if _said == "unreadable":
            raise RuntimeError("HTTP 502 from Linear")
        return {"identifier": card,
                "labels": {"nodes": [{"name": n} for n in _said.split(",") if n]}}
else:
'''


def answers_labels(stub: str) -> str:
    return _READ + textwrap.indent(stub.split("\n", 1)[1], "    ")


def link_pipeline(td: Path) -> None:
    """`.bureau-pipeline` in `td` as the real checkout, entry by entry, with a
    `linear_ops.py` that does nothing when it is run and answers `CARD_LABELS` when it
    is imported. For a suite that ran the real one only to have it refused."""
    pipeline = td / ".bureau-pipeline"
    (pipeline / "scripts").mkdir(parents=True)
    for source, into in ((ROOT, pipeline), (ROOT / "scripts", pipeline / "scripts")):
        for entry in source.iterdir():
            if entry.name not in ("scripts", "linear_ops.py"):
                (into / entry.name).symlink_to(entry)
    (pipeline / "scripts" / "linear_ops.py").write_text(
        answers_labels("#!/usr/bin/env python3\npass\n"))
