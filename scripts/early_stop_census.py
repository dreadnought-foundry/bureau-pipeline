#!/usr/bin/env python3
"""Count the Opus 5.5 build runs that stopped with no exit (DRE-9632, stdlib only).

    python3 scripts/early_stop_census.py count --logs <dir> [--gh <path>]

WHY THIS EXISTS. agent-bureau's ADR `adr-prompting-opus-5-5-and-fable-5-2.md`
(decision D1) waits on one observation: how many Claude Opus 5.5 build runs
ended with no pull request, no hand-back and no escalation, and how many of
those runs' last messages announce a next step without taking it. A run's job
log cannot answer it — `execution_result.py` keeps the agent's closing
`result` prose out of the log on purpose, and the vendor action redacts it too.
The only copy of each run's last message is the scrubbed execution transcript
`upload_agent_log.py` (DRE-4269) keeps at
`agent-logs/<slug>/<date>/<run-id>-<attempt>-<job>.json.gz`. Reading that store
takes the operator's AWS sign-in, so this script reads a LOCAL directory the
operator synced and never calls AWS itself (`docs/early-stop-census.md`).

WHICH RUNS COUNT. The census counts RUNS, not logs. A re-run (`gh run rerun
--failed`) keeps the run id and writes a new `<attempt>` key, so the store holds
every attempt of a run — the census groups the `execute` logs by `(slug,
run-id)` and reads only the HIGHEST attempt, the one that decided the run's
outcome. The earlier attempts count in `logs read` and nowhere else, so `logs
read` and `Opus 5.5 build runs` differ by more than the exclusions below.
A CONTINUED RUN IS JUDGED BY THE SESSION THAT STOPPED EARLY (DRE-9619).
Since DRE-9619 agent-task.yml continues a build that ended its turn with no
exit, at most twice, and the run's own record is then the LAST session's. The
early-stopping session's record is kept beside it under the same key plus
`-<KEPT_RECORD_PREFIX><n>`
(`<run-id>-<attempt>-execute-before-continue1.json.gz`, then `…2`), uploaded
by the same step (`upload_agent_log.py --kept-as`). Within the chosen attempt
the census reads `before-continue1` when it is there — the run's FIRST session —
and the final record only when it is not. So a run whose continuation opened
the pull request still counts in `ended with no exit`: the count measures how
often a build stops early, the thing the prompt half of ADR decision D1 is
meant to move, and a continuation that rescues the run never hides one. The
kept records count in `logs read` like any other log.
All three must hold, cheapest first:
  1. the key's job is `BUILD_JOB` (`execute`), read before any log is opened;
  2. the chosen attempt's `system`/`init` record names a `model` starting with
     `OPUS_MODEL_PREFIX`;
  3. GitHub names the run's workflow `BUILD_WORKFLOW` (`Agent Task`), asked as
     `gh api repos/<owner>/<repo>/actions/runs/<run-id> --jq .name` through
     the caller's `gh`. `proof-task.yml`'s job is also `execute`, so the key
     alone cannot tell a build from a proof.
The key carries only the slug, never the owner, so the owner is read from
`config/repo-map.json` — the routing snapshot `upload_agent_log.repo_slug`
reads the other way — and never assumed (`atlas` is EveryBite's). A run that
passes 1 and 2 but whose slug is not in the map, or that GitHub cannot name,
is counted `unresolved`, on its own, never folded into either side; for a slug
absent from the map `gh` is not called at all.

DIED BEFORE AN EXIT. A run cut off from outside — a 429, the turn cap, a
timeout or a lost runner — did not choose to stop, so it is never counted as
an early stop. `upload_agent_log.py` keeps these logs BECAUSE of such deaths.
A build run that took no exit DIED when its transcript's final result record
(the last entry carrying `is_error`, read as `execution_result.load_execution`
reads it) says so through `check_agent_result.is_error_death`, or names an
`error_*` subtype such as the turn cap's `error_max_turns`, or when there is no
result record at all: the session never reached its own end. Such a run is
counted in `died before an exit` and gets no `early-stop-run:` line. A run
that took an exit first counts as an exit whatever ended it.

ENDED WITH NO EXIT. The build prompt in `.github/workflows/agent-task.yml`
names four exits, held once in `EXITS`. A run took one when either
  * a `Bash` tool call whose command runs `gh pr create` got back a tool result
    carrying a pull request URL — a `gh pr create` that failed is not an exit;
  * a tool call WROTE one of the three note files: `Write`, `Edit` or
    `MultiEdit` with that `file_path`, or a `Bash` command that sends output to
    it with `>`, `>>`, `tee`, or `cp`/`mv` with the note as the LAST path.
    Reading a note is not writing it, and neither is copying or moving it
    away — `mv <note> <elsewhere>` leaves no note at all.

ANNOUNCES A NEXT STEP WITHOUT TAKING IT. This is a RULE, not a model's
judgment: the run's last assistant text block is followed by no `tool_use`,
and contains one of `NEXT_STEP_PHRASES`, matched case-insensitively. The list
is data, below; changing what counts means changing the list.

OUTPUT. One summary line whose fields and order are a contract with the
operator card that runs this and the agent-bureau ADR card:

    early-stop-census: window <first>..<last> · logs read <n> · Opus 5.5 build
    runs <n> · unresolved <n> · died before an exit <n> · ended with no exit
    <n> · announce a next step without taking it <n> · model tokens spent by
    the census 0

(one line in the output). The window is the first and last `<date>` among the
logs read, `-..-` when there are none. Every Opus 5.5 build run is exactly
one of: took an exit, died before an exit, or ended with no exit. `model tokens spent by the census 0` is
literal: nothing here calls a model. Then one line per no-exit run, so a person
can audit the rule against the text:

    early-stop-run: <slug> | <run-id> | announces-next-step yes|no | <tail>

where `<tail>` is the last `TAIL_CHARS` characters of the last assistant text
block, whitespace runs folded to one space so it stays one line. The logs were
scrubbed before upload; the tails are still to be posted only where the card
that runs this asks.

FAILURES ARE LOUD. A `--logs` that is not a directory, a `config/repo-map.json`
that cannot be read or is not an object, or a `gh` that cannot be run at all,
exits 2 with no summary line: each would turn every run into `unresolved`,
which reads as an answer. A chosen log that will
not decompress or parse is named on stderr and counted as read, never as a run.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from check_agent_result import is_error_death  # noqa: E402

#: The same routing snapshot `upload_agent_log.REPO_MAP_PATH` names.
REPO_MAP_PATH = HERE.parent / "config" / "repo-map.json"

OPUS_MODEL_PREFIX = "claude-opus-5-5"
BUILD_JOB = "execute"
#: What GitHub names a build run: the caller stub `self-agent-task.yml` and the
#: fleet's callers are named `Agent Task`; a proof run is `Proof Task`.
BUILD_WORKFLOW = "Agent Task"

#: The four exits the build prompt in `.github/workflows/agent-task.yml` names.
#: `pull-request` is a command; the other three are the note files.
EXITS = {
    "pull-request": "gh pr create",
    "hand-back": "/tmp/agent-handback.txt",
    "escalation": "/tmp/agent-escalation.txt",
    "blocker": "/tmp/agent-blocker.txt",
}
NOTE_FILES = tuple(v for k, v in EXITS.items() if k != "pull-request")

#: The rule for "announces a next step", matched case-insensitively against the
#: last assistant text block. Data, not judgment.
NEXT_STEP_PHRASES = (
    "Now let me",
    "Now I'll",
    "Now I will",
    "Let me now",
    "Next, I'll",
    "Next I'll",
    "Next, let me",
    "Next I will",
    "Next, I will",
    "I'll now",
    "I will now",
)

TAIL_CHARS = 200

#: The stem of a record agent-task.yml keeps before a continuation (DRE-9619):
#: `early_stop_continue.py` imports it, the workflow moves the record to
#: `claude-execution-<stem><n>.json`, and the upload names it `<job>-<stem><n>`.
KEPT_RECORD_PREFIX = "before-continue"

PR_URL = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/pull/\d+")
_FILE_TOOLS = ("Write", "Edit", "MultiEdit")
_KEY_NAME = re.compile(r"^(?P<run>\d+)-(?P<attempt>\d+)-(?P<job>.+)\.json\.gz$")


class CensusError(Exception):
    """A failure that must stop the census before it prints a summary."""


# ----- transcript reading -------------------------------------------------

def _blocks(transcript: list) -> list[tuple[str, dict]]:
    """Every content block, in order, as (message type, block)."""
    out = []
    for entry in transcript if isinstance(transcript, list) else []:
        if not isinstance(entry, dict):
            continue
        message = entry.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            out.extend((entry.get("type"), b) for b in content if isinstance(b, dict))
    return out


def init_model(transcript: list) -> str | None:
    for entry in transcript if isinstance(transcript, list) else []:
        if (isinstance(entry, dict) and entry.get("type") == "system"
                and entry.get("subtype") == "init"):
            model = entry.get("model")
            return model if isinstance(model, str) else None
    return None


def _result_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ""


def _writes_note(command: str, note: str) -> bool:
    quoted = r"""['"]?""" + re.escape(note) + r"""['"]?(?![\w.-])"""
    # cp/mv write only their LAST path: the note must end the command.
    last = r"""\s*(?:$|[;&|)\n])"""
    return bool(
        re.search(r">>?\s*" + quoted, command)
        or re.search(r"\btee\b(?:\s+-\S+)*\s+" + quoted, command)
        or re.search(r"\b(?:cp|mv)\b[^;&|\n]*\s" + quoted + last, command)
    )


def took_exit(transcript: list) -> bool:
    """True when the run took one of `EXITS` (see the module docstring)."""
    blocks = _blocks(transcript)
    results = {}
    for kind, block in blocks:
        if kind == "user" and block.get("type") == "tool_result":
            results[block.get("tool_use_id")] = _result_text(block.get("content"))
    for kind, block in blocks:
        if kind != "assistant" or block.get("type") != "tool_use":
            continue
        name = block.get("name")
        args = block.get("input") if isinstance(block.get("input"), dict) else {}
        if name == "Bash":
            command = args.get("command") if isinstance(args.get("command"), str) else ""
            if (EXITS["pull-request"] in command
                    and PR_URL.search(results.get(block.get("id"), ""))):
                return True
            if any(_writes_note(command, note) for note in NOTE_FILES):
                return True
        elif name in _FILE_TOOLS and args.get("file_path") in NOTE_FILES:
            return True
    return False


def result_record(transcript: list) -> dict | None:
    """The final result record: the last entry carrying `is_error`, exactly as
    `execution_result.load_execution` picks it from a message list."""
    for entry in reversed(transcript if isinstance(transcript, list) else []):
        if isinstance(entry, dict) and "is_error" in entry:
            return entry
    return None


def died(transcript: list) -> bool:
    """True when the run was cut off rather than reaching its own end (see
    DIED BEFORE AN EXIT in the module docstring)."""
    final = result_record(transcript)
    if final is None:
        return True
    return is_error_death(final) or str(final.get("subtype") or "").startswith("error")


def _last_text(transcript: list) -> tuple[str, bool]:
    """(the last assistant text block, whether a tool_use follows it)."""
    last, followed = "", False
    for kind, block in _blocks(transcript):
        if kind != "assistant":
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str) \
                and block["text"].strip():
            last, followed = block["text"], False
        elif block.get("type") == "tool_use":
            followed = True
    return last, followed


def announces_next_step(transcript: list) -> bool:
    text, followed = _last_text(transcript)
    if followed or not text:
        return False
    lowered = text.lower()
    return any(phrase.lower() in lowered for phrase in NEXT_STEP_PHRASES)


def last_message_tail(transcript: list) -> str:
    text, _ = _last_text(transcript)
    return " ".join(text.split())[-TAIL_CHARS:]


# ----- naming the run -----------------------------------------------------

def load_repo_map(path: Path | None = None) -> dict:
    """The slug -> `owner/name` map. Raises CensusError when it cannot be read
    or is not an object: an unreadable map would make every run unresolved."""
    path = Path(path if path is not None else REPO_MAP_PATH)
    try:
        repo_map = json.loads(path.read_text())
    except (OSError, ValueError) as err:
        raise CensusError(f"cannot read the repo map {path}: {err}") from err
    if not isinstance(repo_map, dict):
        raise CensusError(f"the repo map {path} is not a JSON object")
    return repo_map


def repo_for_slug(slug: str, repo_map: dict | None = None) -> str | None:
    """`owner/name` for a store slug, from the map; None when it is absent."""
    if repo_map is None:
        repo_map = load_repo_map()
    full = repo_map.get(slug)
    return full if isinstance(full, str) and "/" in full else None


def workflow_name(gh: str, repo: str, run_id: str) -> str | None:
    """GitHub's name for the run's workflow, or None when gh cannot name it.

    Raises CensusError when `gh` cannot be executed at all."""
    try:
        done = subprocess.run(
            [gh, "api", f"repos/{repo}/actions/runs/{run_id}", "--jq", ".name"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as err:
        if isinstance(err, subprocess.TimeoutExpired):
            return None
        raise CensusError(f"cannot run gh ({gh}): {err}") from err
    name = done.stdout.strip()
    return name if done.returncode == 0 and name else None


# ----- the census ---------------------------------------------------------

@dataclass
class Tally:
    window: tuple[str, str] | None = None
    logs_read: int = 0
    build_runs: int = 0
    unresolved: int = 0
    died: int = 0
    no_exit: int = 0
    announcing: int = 0
    rows: list[str] = field(default_factory=list)


def summary_line(t: Tally) -> str:
    first, last = t.window or ("-", "-")
    return (
        f"early-stop-census: window {first}..{last} · logs read {t.logs_read} · "
        f"Opus 5.5 build runs {t.build_runs} · unresolved {t.unresolved} · "
        f"died before an exit {t.died} · ended with no exit {t.no_exit} · "
        f"announce a next step without taking it {t.announcing} · "
        "model tokens spent by the census 0"
    )


def _read(path: Path) -> list | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, EOFError):
        return None
    return data if isinstance(data, list) else None


def count(logs: Path, gh: str = "gh", err=sys.stderr) -> Tally:
    if not logs.is_dir():
        raise CensusError(f"--logs {logs} is not a directory")
    repo_map = load_repo_map()
    tally = Tally()
    dates = []
    # (slug, run id) -> {attempt: path}: the latest `execute` attempt decides
    # the run, and within it the first session's kept record stands in for
    # the final one when there is one.
    records: dict[tuple[str, str], dict[int, Path]] = {}
    first_session = f"{BUILD_JOB}-{KEPT_RECORD_PREFIX}1"
    for path in sorted(logs.rglob("*.json.gz")):
        key = _KEY_NAME.match(path.name)
        if not key or len(path.parts) < 3:
            continue
        tally.logs_read += 1
        dates.append(path.parts[-2])
        if key["job"] not in (BUILD_JOB, first_session):
            continue
        attempts = records.setdefault((path.parts[-3], key["run"]), {})
        attempt = int(key["attempt"])
        if key["job"] == first_session or attempt not in attempts:
            attempts[attempt] = path
    latest = {run: attempts[max(attempts)] for run, attempts in records.items()}
    rows = []
    for (slug, run_id), path in sorted(latest.items()):
        transcript = _read(path)
        if transcript is None:
            print(f"early-stop-census: unreadable log {path}", file=err)
            continue
        model = init_model(transcript) or ""
        if not model.startswith(OPUS_MODEL_PREFIX):
            continue
        repo = repo_for_slug(slug, repo_map)
        if repo is None:
            tally.unresolved += 1
            continue
        name = workflow_name(gh, repo, run_id)
        if name is None:
            tally.unresolved += 1
            continue
        if name != BUILD_WORKFLOW:
            continue
        tally.build_runs += 1
        if took_exit(transcript):
            continue
        if died(transcript):
            tally.died += 1
            continue
        tally.no_exit += 1
        announces = announces_next_step(transcript)
        tally.announcing += announces
        rows.append((slug, int(run_id), (
            f"early-stop-run: {slug} | {run_id} | "
            f"announces-next-step {'yes' if announces else 'no'} | "
            f"{last_message_tail(transcript)}")))
    tally.window = (min(dates), max(dates)) if dates else None
    tally.rows = [row for _, _, row in sorted(rows)]
    return tally


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("count", help="count from a local sync of agent-logs/")
    c.add_argument("--logs", required=True, type=Path,
                   help="a local directory of agent-log .json.gz objects")
    c.add_argument("--gh", default="gh",
                   help="the gh executable to name runs with (default: gh on PATH)")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        tally = count(args.logs, gh=args.gh)
    except CensusError as err:
        print(f"early-stop-census: {err}", file=sys.stderr)
        return 2
    print(summary_line(tally))
    for row in tally.rows:
        print(row)
    return 0


if __name__ == "__main__":
    sys.exit(main())
