#!/usr/bin/env python3
"""What a verifier try that reached a limit means, and what is said (DRE-13828).

verify.yml runs the verifier under `stream_watchdog.py`, which keeps a small
record of each try on disk while it works: how it ended, how many steps it took,
and the limits it ran under. This module reads those records. Stdlib only.

    verifier_limits.py answered --record FILE --outcome OUTCOME
        Exit 0 when the try reported its own successful end. Exit 1 for every
        other ending: the try has no answer.

    verifier_limits.py comment --first FILE --second FILE --out FILE
        Write the pull request comment for a run in which a try reached a limit.
        Exit 1, writing nothing, when none did: verify.yml keeps its own words.

    verifier_limits.py summary --keep FOLDER FILE...
        One line per try, for the job's log and its summary, and a copy of each
        record in FOLDER for the download: numbers and known words only.

THE COMMENT IS PUBLIC. A number is printed only when it is a number, and every
word is written here. It opens with the verifier's marker, so the merge gate
reads it as the verifier's newest word, and it holds no verdict, so the gate
holds on it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import stream_watchdog  # noqa: E402 — the words a record may hold

SCHEMA = "claude-try.v1"

FINISHED = "finished"
TIME_LIMIT = "time-limit"
SILENT = "silent"
RUNNING = "running"

_SUCCESS = "success"
_STEP_LIMIT = "error_max_turns"

HEADLINE = ("🧪 QA Verifier ended without an answer: it was stopped early — re-verify needed, "
            "this is NOT a feature rejection.")


def read(path: str) -> dict | None:
    """The record, or None when there is no file. An unreadable one is `{}`,
    which no reader below takes for a try that finished."""
    try:
        with open(path, encoding="utf-8") as fh:
            found = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def answered(record: dict | None, outcome: str) -> bool:
    """Did this try report its own successful end?

    That holds as well when only the process stayed behind after the last
    answer. With no record the watchdog was not there to keep one; then the
    step's own outcome is all there is, and a failed step is no answer.
    """
    if record is None:
        return outcome not in ("failure", "cancelled")
    return record.get("ended") in (FINISHED, SILENT) and record.get("result") == _SUCCESS


def _number(record: dict, name: str) -> int | None:
    value = record.get(name)
    return value if type(value) is int and 0 <= value < 100_000 else None


def reached(record: dict | None) -> str:
    """What stopped the try, as the end of a sentence; "" when nothing did.

    A try that took no step and named no result never began: that is the crash
    verify.yml has its own words for."""
    if not record:
        return ""
    if record.get("ended") == TIME_LIMIT:
        seconds = _number(record, "time_limit_seconds")
        return "stopped at its time limit" + (f" of {seconds // 60} minutes" if seconds else "")
    if record.get("ended") == SILENT and record.get("result") != _SUCCESS:
        return "stopped after going quiet for too long"
    if record.get("ended") == RUNNING or (
            record.get("ended") == FINISHED and record.get("result") == "" and _number(record, "steps")):
        return "stopped before it could finish"
    if record.get("result") == _STEP_LIMIT:
        steps = _number(record, "step_limit")
        return "stopped at its limit" + (f" of {steps} steps" if steps else " of steps")
    return ""


def comment(first: dict | None, second: dict | None) -> str:
    """The whole comment, or "" when no try reached a limit."""
    if not (reached(first) or reached(second)):
        return ""
    lines = [f"- {name}: {reached(record) or 'ended by itself without an answer'}."
             for name, record in (("First try", first), ("Second try", second)) if record is not None]
    return "\n".join([HEADLINE, "", *lines, "",
                      "This says nothing about the change, good or bad. It can't merge until a "
                      "verifier run gives an answer; this is not a request for changes.", ""])


def summary(record: dict | None) -> str:
    if record is None:
        return "no record"
    ended = record.get("ended")
    how = reached(record) or ("ended by itself" if ended == FINISHED else "left a record nobody can read")
    steps, seconds = _number(record, "steps"), _number(record, "seconds")
    return (how + (f", {steps} steps" if steps is not None else "")
            + (f", {seconds // 60} min {seconds % 60} s" if seconds is not None else ""))


def cleaned(record: dict) -> dict:
    """The record with nothing in it but numbers and known words."""
    def word(name: str, known) -> str:
        value = record.get(name)
        return value if isinstance(value, str) and value in known else "other"

    return {
        "schema": SCHEMA,
        "ended": word("ended", (FINISHED, TIME_LIMIT, SILENT, RUNNING)),
        "result": word("result", {"", *stream_watchdog.RESULTS}),
        "last": word("last", {"", "text", *stream_watchdog.TOOLS}),
        **{name: _number(record, name) for name in ("steps", "step_limit", "seconds", "time_limit_seconds")},
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("answered")
    one.add_argument("--record", required=True)
    one.add_argument("--outcome", default="")
    two = sub.add_parser("comment")
    for name in ("--first", "--second", "--out"):
        two.add_argument(name, required=True)
    three = sub.add_parser("summary")
    three.add_argument("--keep", required=True)
    three.add_argument("records", nargs="+")
    args = parser.parse_args(argv)
    if args.command == "answered":
        record = read(args.record)
        if answered(record, args.outcome):
            return 0
        print(f"verifier limits: this try gave no answer ({summary(record)})")
        return 1
    if args.command == "comment":
        text = comment(read(args.first), read(args.second))
        if not text:
            return 1
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        return 0
    os.makedirs(args.keep, exist_ok=True)
    for number, path in enumerate(args.records, 1):
        record = read(path)
        print(f"Verifier try {number}: {summary(record)}")
        if record is not None:
            with open(os.path.join(args.keep, f"verifier-try-{number}.json"), "w", encoding="utf-8") as fh:
                json.dump(cleaned(record), fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
