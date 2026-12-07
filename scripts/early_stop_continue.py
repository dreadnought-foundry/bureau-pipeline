#!/usr/bin/env python3
"""Continue a build that ended its turn with no exit, at most twice (DRE-9619, stdlib only).

    python3 scripts/early_stop_continue.py decide \\
        --attempt <outcome>=<execution-file> [--attempt ...] \\
        --pr "<card_pr.py find output, or unreadable>" \\
        [--keep-as <path>] [--final] [--note-file <path> ...] \\
        --github-output "$GITHUB_OUTPUT"

WHY THIS EXISTS. The census of DRE-9617 (run by DRE-9633, posted 2026-12-06)
read 2,832 Claude Opus 5.5 build runs and found 414 that ended with no exit,
about one in seven, over the CEO's line of one in twenty. About 285 of their
last messages say the run is waiting on a background test run and will open
the pull request when it reports. In a headless run, ending the turn ends the
session and nothing ever reports. agent-bureau's ADR
`adr-prompting-opus-5-5-and-fable-5-2.md`, decision D1, is the change: name the
early stop in the build prompt, and let the harness continue such a run.

THE RULE. An agent attempt STOPPED EARLY only when all five hold:

  1. its step `outcome` is `success` — `failure`, `cancelled` and `skipped`
     are never continued;
  2. `early_stop_census.died(transcript)` is false — a death (no result
     record, a usage-limit death, an `error_*` subtype such as the turn cap)
     is the rate-limit retries', the Report step's and the medic's;
  3. `early_stop_census.took_exit(transcript)` is false;
  4. none of the three note files the `Gate on agent result` step reads is on
     disk;
  5. the card has no pull request: `card_pr.py find` printed nothing. Its exit
     3 — the answer was unreadable — is passed as `--pr unreadable`, and is
     never "no pull request" (DRE-2034).

`died` and `took_exit` are IMPORTED from the census, never rewritten, so the
harness and the count use one rule. Rule 5 catches the runs the census counts
as no exit and that delivered anyway: a push to a pull request that already
existed, one opened through the REST API, or one `Push rescue` will open.

THE ATTEMPT READ. `--attempt` pairs are resolved by
`claude_rate_limit_retry.resolve_attempts`, the function `Resolve agent step
result` uses, so the first decision reads the last attempt that ran among the
three rate-limit attempts. The later decisions pass one pair each.

THE LIMIT. agent-task.yml carries `CONTINUATIONS` continuation steps. The
decisions before them say `continue=true` on an early stop; the decision after
the last one passes `--final`, never says `continue`, and says
`exhausted=true` when that continuation stopped early too. `Gate on agent
result` reads it (`check_agent_result.py --early-stop-exhausted`) and fails a
run whose card still has no pull request, which is what the medic picks up.

ONE RECORD PATH. The vendor action writes every attempt's record to the same
path. On `continue` the record just read is MOVED to `--keep-as`, so a
continuation that writes no record is never judged on the earlier one. A
`continue` whose record cannot be moved, or that names no `--keep-as`, is not
continued: that guarantee is the point of the move. The moved record is
`claude-execution-<KEPT_RECORD_PREFIX><n>.json` (the census's own stem), and
`Keep the run's working log` uploads it beside the final record, because it is
the only transcript of the session that stopped early and the census judges a
continued run by it (`early_stop_census.py`).

FAIL-SOFT. Any error prints one line, writes `continue=false` and
`exhausted=false`, and exits 0 — a decision that can fail a build is a new way
to lose a run, and `continue=false` is today's behavior.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from check_agent_result import EARLY_STOP_CONTINUATIONS  # noqa: E402
from claude_rate_limit_retry import resolve_attempts  # noqa: E402
from early_stop_census import KEPT_RECORD_PREFIX, NOTE_FILES, died, took_exit  # noqa: E402

#: How many continuation steps agent-task.yml carries after the rate-limit
#: attempts. The gate's failure sentence names the same number.
CONTINUATIONS = EARLY_STOP_CONTINUATIONS

#: What the workflow passes as `--pr` when `card_pr.py find` exits 3.
PR_UNREADABLE = "unreadable"


@dataclass(frozen=True)
class Decision:
    continue_: bool
    exhausted: bool
    reason: str
    execution_file: str


def load_transcript(path: str) -> list | None:
    """The execution record as a message list, or None — a single result
    object, a missing file and bad JSON all leave nothing the census rule can
    read, and `died(None)` is true."""
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) else None


def stopped_early(*, outcome: str, transcript, notes_on_disk: list[str],
                  pr: str) -> tuple[bool, str]:
    """(did this attempt stop early, why) — the five rules, in order."""
    outcome = (outcome or "").strip()
    if outcome != "success":
        return False, f"the attempt's outcome is {outcome or 'unset'}, not success"
    if died(transcript):
        return False, "the attempt died before its own end (no result record, or an error result)"
    if took_exit(transcript):
        return False, "the attempt took an exit"
    if notes_on_disk:
        return False, f"a note is on disk: {', '.join(notes_on_disk)}"
    pr = (pr or "").strip()
    if pr == PR_UNREADABLE:
        return False, "the card's pull request could not be read, which is not 'none'"
    if pr:
        return False, "the card has a pull request"
    return True, ("early stop: the attempt ended its turn with no pull request, "
                  "hand-back, escalation or blocker note")


def note_files(chosen: list[str] | None) -> list[str]:
    """The note paths to look for — the census's three unless named."""
    return list(NOTE_FILES) if chosen is None else list(chosen)


def decide(attempts, *, pr: str, notes: list[str], final: bool) -> Decision:
    outcome, exec_file, _ran = resolve_attempts(attempts)
    early, why = stopped_early(
        outcome=outcome,
        transcript=load_transcript(exec_file),
        notes_on_disk=[n for n in notes if os.path.exists(n)],
        pr=pr,
    )
    if final:
        if early:
            why += f"; the {CONTINUATIONS} continuations are used up"
        return Decision(False, early, why, exec_file)
    return Decision(early, False, why, exec_file)


def keep(exec_file: str, keep_as: str) -> str | None:
    """Move the record to `keep_as`; None on success, else why it could not."""
    if not keep_as:
        return "no --keep-as path was given"
    try:
        shutil.move(exec_file, keep_as)
    except OSError as exc:
        return f"the record could not be moved ({exc})"
    return None


def _emit(pairs: dict, github_output: str | None) -> None:
    if not github_output:
        return
    try:
        with open(github_output, "a", encoding="utf-8") as fh:
            for key, value in pairs.items():
                fh.write(f"{key}={value}\n")
    except OSError as exc:  # pragma: no cover - a runner with no output file
        print(f"could not write step outputs: {exc}", file=sys.stderr)


def _cmd_decide(args) -> int:
    attempts = [raw.partition("=")[::2] for raw in args.attempt]
    decision = decide(attempts, pr=args.pr, notes=note_files(args.note_file),
                      final=args.final)
    go, why = decision.continue_, decision.reason
    if go:
        refused = keep(decision.execution_file, args.keep_as)
        if refused:
            go, why = False, f"{why}; not continued: {refused}"
        else:
            why = f"{why}; record kept at {args.keep_as}"
    verdict = "continue" if go else ("exhausted" if decision.exhausted else "no continuation")
    print(f"early-stop decision: {verdict} — {why}")
    _emit({"continue": "true" if go else "false",
           "exhausted": "true" if decision.exhausted else "false"},
          args.github_output)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("decide", help="continue this build, or not")
    d.add_argument("--attempt", action="append", default=[],
                   help="<outcome>=<execution-file>, in attempt order")
    d.add_argument("--pr", default="",
                   help="card_pr.py find's output; `unreadable` when it exited 3")
    d.add_argument("--note-file", action="append", default=None,
                   help="a note path to look for (default: the census's three)")
    d.add_argument("--keep-as", default="",
                   help="where the record is moved when the decision is continue")
    d.add_argument("--final", action="store_true",
                   help="the decision after the last continuation: never continue")
    d.add_argument("--github-output", default="")
    d.set_defaults(func=_cmd_decide)
    return parser


def main(argv: list[str]) -> int:
    args = None
    try:
        args = build_parser().parse_args(argv)
        return args.func(args)
    except SystemExit as exc:
        if exc.code in (0, None):
            raise
        failure = "bad arguments"
    except Exception as exc:  # never fail a build on the decision's account
        failure = str(exc)
    print(f"early-stop decision: error, no continuation ({failure})")
    _emit({"continue": "false", "exhausted": "false"},
          getattr(args, "github_output", "") if args else _output_from(argv))
    return 0


def _output_from(argv: list[str]) -> str:
    """`--github-output` read by hand when argparse itself refused the line."""
    if "--github-output" in argv:
        i = argv.index("--github-output")
        return argv[i + 1] if i + 1 < len(argv) else ""
    return ""


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
