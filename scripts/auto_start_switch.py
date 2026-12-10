#!/usr/bin/env python3
"""The automatic epic start's switch, and its one reader (DRE-10074).

The switch is `config/auto-start.json`, a committed file and not a row of
`config/switches.json`. It governs two things: the sweep's start, which runs
only on bureau-pipeline's own owner pass (`epic_cap.START_OWNER_SLUG`), and
the CEO's own approvals, which `epic_cap.py decide` answers in whichever
repository the epic lives in. A reusable workflow's `vars` are its caller's,
so a repository variable set here would never reach another repository's
approval gate. A file in `config/` reaches every repository's checkout of the
pipeline (`.bureau-pipeline/config/`), the way `config/epic-cap.json` and
`config/admission.json` do.

It never arms itself. The sweep's arm (`switch_reason.py arm`, DRE-9720)
turns on a row of `config/switches.json` after a counted number of clean
shadow runs; this file is not such a row, it carries `"arms": "never"` with
an `arms_why` sentence, and `load` refuses any other `arms`. The CEO switches
it on after reading the replay of his past approvals.

The file's shape: `_readme`; `live` (a bool); `arms` (exactly `never`);
`arms_why` (non-empty text); `decided` (null while off, `YYYY-MM-DD HH:MM PT`
once live); `decided_by` and `why` (null while off, non-empty text once live).

  * `load(path=None)` — the file as a `Switch`; raises `ValueError` naming
    the fault.
  * `live(path=None)` — true only when `load` answers `live` true. A file
    that cannot be read or that `load` refuses reads as off, with one stderr
    line: `auto-start-switch: unreadable — <why>; read as off`.
  * `gate(path=None)` — None while off, with no admission read. Live, it is
    `(has_room, line)` off `admission`: the room and the line over today's
    count and the committed cap. A read that fails raises to the caller.

`admission` is imported inside `gate`, never at module level: `admission`
imports `epic_cap`, and `epic_cap` imports this module.

CLI:

    python3 scripts/auto_start_switch.py show    # the one line

`show` exits 2 when the file cannot be read or is refused.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import namedtuple

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

ROOT = os.path.dirname(_HERE)
#: Resolved off this script's own directory, as `epic_cap.CAP_PATH` is.
SWITCH_PATH = os.path.join(ROOT, "config", "auto-start.json")

TAG = "auto-start-switch:"
#: The one value `arms` may hold.
NEVER = "never"

_DECIDED = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} PT")

Switch = namedtuple("Switch", ("live", "arms", "arms_why", "decided", "decided_by", "why"))


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def load(path: str | None = None) -> Switch:
    """The declaration, validated; raises `ValueError` naming the fault
    (an unreadable file's `OSError` is raised as it is)."""
    path = path or SWITCH_PATH
    with open(path, encoding="utf-8") as fh:
        try:
            doc = json.load(fh)
        except ValueError as e:
            raise ValueError(f"{path} is not JSON: {e}") from e
    if not isinstance(doc, dict):
        raise ValueError(f"{path}: expected an object carrying live, arms, arms_why, "
                         "decided, decided_by and why")
    arms = doc.get("arms")
    if arms != NEVER:
        raise ValueError(f"{path}: arms must be {NEVER!r}, not {arms!r} — this switch "
                         "never arms itself")
    if not _text(doc.get("arms_why")):
        raise ValueError(f"{path}: arms_why must be non-empty text, "
                         f"not {doc.get('arms_why')!r}")
    is_live = doc.get("live")
    if not isinstance(is_live, bool):
        raise ValueError(f"{path}: live must be true or false, not {is_live!r}")
    if is_live:
        decided = doc.get("decided")
        if not isinstance(decided, str) or not _DECIDED.fullmatch(decided):
            raise ValueError(f"{path}: a live switch's decided must be "
                             f"'YYYY-MM-DD HH:MM PT', not {decided!r}")
        for key in ("decided_by", "why"):
            if not _text(doc.get(key)):
                raise ValueError(f"{path}: a live switch's {key} must be non-empty "
                                 f"text, not {doc.get(key)!r}")
    return Switch(is_live, arms, doc["arms_why"], doc.get("decided"),
                  doc.get("decided_by"), doc.get("why"))


def _one_line(exc: BaseException) -> str:
    return " ".join(str(exc).split()) or type(exc).__name__


def live(path: str | None = None) -> bool:
    """True only when `load` answers live; anything it cannot read is off."""
    try:
        return load(path).live
    except (OSError, ValueError) as e:
        print(f"{TAG} unreadable — {_one_line(e)}; read as off", file=sys.stderr)
        return False


def gate(path: str | None = None) -> tuple[bool, str] | None:
    """None while off, and then no admission read is made. Live, the
    admission limit's `(has_room, line)` over today's board."""
    if not live(path):
        return None
    import admission  # noqa: PLC0415 — admission imports epic_cap, which imports this

    cap = admission.load()["cap"]
    counted = admission.count(admission.read())
    return admission.room(counted, cap)[0], admission.line(counted, cap)


def show_line(switch: Switch) -> str:
    if switch.live:
        return f"{TAG} live since {switch.decided} ({switch.decided_by}) — arms {switch.arms}"
    return f"{TAG} off — arms {switch.arms}"


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def _cmd_show(_args) -> int:
    try:
        switch = load()
    except (OSError, ValueError) as e:
        print(f"{TAG} unreadable — {_one_line(e)}", file=sys.stderr)
        return 2
    print(show_line(switch))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="auto_start_switch.py",
        description="The automatic epic start's switch, config/auto-start.json "
                    "(DRE-10074). It never arms itself.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="print the switch's one line")
    args = parser.parse_args(argv)
    return {"show": _cmd_show}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
