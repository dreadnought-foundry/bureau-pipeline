#!/usr/bin/env python3
"""What one plan run spent on planning, as one receipt on its card (DRE-9857).

The planner sweep is judged on cost per planned epic, and the plan run's log
does not reliably print a cost: the log of run 47712986841 (DRE-9620) holds no
`total_cost_usd` at all, so `planning_census.py` reads such a run as
`uncosted`. The cost goes on Linear instead, one line on the card the run
planned, where the census reads it for every repo with no `gh` call:

    💵 planner-cost: epic=<DRE-N> run=<run id> attempt=<run attempt>
      planner_models=<list|none> planner_answered=<list|none>
      planner_input_tokens=<n> planner_output_tokens=<n>
      planner_cache_read_tokens=<n> planner_cache_write_tokens=<n>
      planner_cost_usd=<d.dddd> critics_cost_usd=<d.dddd> unread=<n>

(one line, one space between fields, alone in its comment).

    python3 planner_cost.py receipt --epic <DRE-N> --run <id> --attempt <n> \\
        --capture-dir <dir> \\
        --planner <step id> <outcome> <model> <fallback> ... \\
        --critic <step id> <outcome> ...

`--planner` and `--critic` are given once per model step, in workflow order.
`<fallback>` is the step's `fallback_arg` as given — `--fallback-model <id>`
or an empty argument. Nothing is printed when no listed step ran.

WHERE THE TRANSCRIPTS COME FROM. `claude-code-action` writes every step's
transcript to one fixed path, `$RUNNER_TEMP/claude-execution-output.json`, so
by the end of the job that path holds only the last model step's session.
Each model step in `plan.yml` is therefore followed by a `capture_<step id>`
step that copies it to `<capture-dir>/exec-<step id>.json`, and this command
reads only those copies — never the shared path, which would sum one session
once per step.

WHAT COUNTS. A step whose outcome is `skipped` (or empty) did not run and adds
nothing. A step that ran is read from its copy's `"type": "result"` entry:
`total_cost_usd` and `usage`'s four token counts. A step that ran whose copy
is missing, unreadable, has no result entry or no cost — or is byte-identical
to the copy of an earlier step that ran — is counted in `unread`, never at
zero cost: a step that died before its agent started wrote no transcript, and
its capture copied an earlier step's.

ASKED AND ANSWERED. `planner_models` is the model each planner step that ran
was GIVEN. `planner_answered` is read from each read step's `modelUsage`: its
given model and its fallback model, in that order, each when it wrote output —
a rung billed with no output did not answer (`planner_capacity.answered`'s
narrowing), and every other model, the Haiku side work among them, is left
out. When neither wrote output, the answer is `planner_capacity.answered`'s,
or `unknown`. A step counted in `unread` adds nothing there.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

OPENER = "💵 planner-cost:"

#: The planner's steps: their model comes from the planner's selection or its
#: next-rung retries. Workflow order. tests/test_planner_cost.py derives the
#: same lists from plan.yml, so a new model step in neither goes red there.
PLANNER_STEPS = ("oorevise", "claude", "claude_retry", "replan",
                 "replan_retry", "postreplan", "postreplan_retry", "rollup",
                 "rollup_retry")
#: The plan critics' steps, in workflow order.
CRITIC_STEPS = ("oocritic", "prea", "preb", "posta")

_NOT_RUN = ("", "skipped")
_TOKENS = (("input_tokens", "planner_input_tokens"),
           ("output_tokens", "planner_output_tokens"),
           ("cache_read_input_tokens", "planner_cache_read_tokens"),
           ("cache_creation_input_tokens", "planner_cache_write_tokens"))


def capture_path(capture_dir: str | os.PathLike, step_id: str) -> Path:
    """Where a step's capture step left its copy of the transcript."""
    return Path(capture_dir) / f"exec-{step_id}.json"


def fallback_model(fallback_arg: str) -> str:
    """The model id after `--fallback-model`, or '' when there is none."""
    words = (fallback_arg or "").split()
    for i, word in enumerate(words):
        if word == "--fallback-model" and i + 1 < len(words):
            return words[i + 1]
        if word.startswith("--fallback-model="):
            return word.split("=", 1)[1]
    return ""


def result_entry(raw: bytes) -> dict | None:
    """The transcript's `"type": "result"` entry, or None."""
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    entries = data if isinstance(data, list) else [data]
    for entry in reversed(entries):
        if isinstance(entry, dict) and entry.get("type") == "result":
            return entry
    return None


def _cost(entry: dict) -> float | None:
    value = entry.get("total_cost_usd")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _count(value) -> int:
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


def _wrote(entry: dict, model: str) -> bool:
    usage = entry.get("modelUsage")
    if not model or not isinstance(usage, dict):
        return False
    row = usage.get(model)
    return isinstance(row, dict) and _count(row.get("outputTokens")) > 0


def answered(entry: dict, given: str, fallback: str) -> list[str]:
    """The models that answered one planner step, read off its result entry.

    Only the two rungs the step was given are read directly, and only for
    whether they wrote output. Anything else goes through the one seam that
    knows which `modelUsage` entry answered — `planner_capacity.answered`,
    which narrows to the entries that wrote and asks
    `planning_classify.answered_model` (DRE-3083) — so the "first model billed"
    is never re-derived here."""
    picked = []
    for model in (given, fallback):
        if model and model not in picked and _wrote(entry, model):
            picked.append(model)
    if picked:
        return picked
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import planner_capacity
    return [planner_capacity.answered(entry, given or None) or "unknown"]


def _add(seen: list[str], names) -> None:
    for name in names:
        if name and name not in seen:
            seen.append(name)


def receipt(*, epic: str, run: str, attempt: str, capture_dir: str,
            steps: list[dict]) -> str | None:
    """The receipt line, or None when no listed step ran.

    `steps` is one dict per listed step, in workflow order: `kind`
    (`planner`/`critic`), `id`, `outcome`, and for a planner step `model`
    and `fallback` (the `fallback_arg` as given)."""
    ran = [s for s in steps if (s.get("outcome") or "").strip() not in _NOT_RUN]
    if not ran:
        return None
    tokens = {field: 0 for _, field in _TOKENS}
    planner_cost = critics_cost = 0.0
    unread = 0
    models: list[str] = []
    answered_by: list[str] = []
    earlier: list[bytes] = []
    for step in ran:
        planner = step.get("kind") == "planner"
        if planner:
            _add(models, [(step.get("model") or "").strip()])
        try:
            raw = capture_path(capture_dir, step["id"]).read_bytes()
        except OSError:
            raw = None
        duplicate = raw is not None and raw in earlier
        if raw is not None:
            earlier.append(raw)
        entry = result_entry(raw) if raw is not None and not duplicate else None
        cost = _cost(entry) if entry is not None else None
        if cost is None:
            unread += 1
            continue
        if not planner:
            critics_cost += cost
            continue
        planner_cost += cost
        usage = entry.get("usage") if isinstance(entry.get("usage"), dict) else {}
        for key, field in _TOKENS:
            tokens[field] += _count(usage.get(key))
        _add(answered_by, answered(entry, (step.get("model") or "").strip(),
                                   fallback_model(step.get("fallback") or "")))
    fields = [
        f"epic={epic}", f"run={run}", f"attempt={attempt}",
        f"planner_models={','.join(models) or 'none'}",
        f"planner_answered={','.join(answered_by) or 'none'}",
        *(f"{field}={tokens[field]}" for _, field in _TOKENS),
        f"planner_cost_usd={planner_cost:.4f}",
        f"critics_cost_usd={critics_cost:.4f}",
        f"unread={unread}",
    ]
    return " ".join([OPENER, *fields])


class _Step(argparse.Action):
    """`--planner`/`--critic` into ONE list, so workflow order survives."""

    def __call__(self, parser, namespace, values, option_string=None):
        kind = "planner" if option_string == "--planner" else "critic"
        step = {"kind": kind, "id": values[0], "outcome": values[1]}
        if kind == "planner":
            step.update(model=values[2], fallback=values[3])
        namespace.steps = [*(namespace.steps or []), step]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("receipt", help="print the planner-cost receipt line")
    rec.add_argument("--epic", required=True)
    rec.add_argument("--run", required=True)
    rec.add_argument("--attempt", required=True)
    rec.add_argument("--capture-dir", required=True)
    rec.add_argument("--planner", nargs=4, action=_Step, dest="steps",
                     metavar=("STEP", "OUTCOME", "MODEL", "FALLBACK"))
    rec.add_argument("--critic", nargs=2, action=_Step, dest="steps",
                     metavar=("STEP", "OUTCOME"))
    args = parser.parse_args(argv)
    line = receipt(epic=args.epic, run=args.run, attempt=args.attempt,
                   capture_dir=args.capture_dir, steps=args.steps or [])
    if line:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
