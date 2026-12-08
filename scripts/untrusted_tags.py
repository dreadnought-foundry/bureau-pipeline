#!/usr/bin/env python3
"""Tags round untrusted text, carrying an ID made fresh for each job, held off
until a declared date, and a check over rendered prompts (DRE-9847).

Why
---
The sentinel fence (`===== BEGIN UNTRUSTED CARD TEXT =====` and its END line)
says where card text starts and ends, and `sanitize_untrusted.py` defangs any
line of card text that mimics it. The tags go INSIDE the fence, never in its
place: a pair of lines whose ID the card's author cannot know, because it is
minted when the job starts. agent-bureau's ADR
`architecture/decisions/adr-prompting-opus-5-5-and-fable-5-2.md` (decision D5)
is why. This module is the mechanism only; the wiring cards call it at each
fence.

The tags
--------
Each sits alone on its own line:

    <untrusted-text id="<ID>" source="<SOURCE>">
    </untrusted-text id="<ID>">

`<ID>` is 16 lowercase hex characters from `run_id()`. `<SOURCE>` is one of
`SOURCES`. A TAG LINE is a line that, stripped of leading and trailing
whitespace, matches one of those two shapes in full with a real ID and source
— so a placeholder, a shape quoted inside a sentence, and a `[defanged] ` line
are never one.

The switch
----------
`config/untrusted-tags.json` in bureau-pipeline's OWN checkout, read through
`TAGS_PATH`, which resolves against this script's location exactly as
`effort_sweep.SWEEP_PATH` does — never the working directory, because a
product-repo job runs from the product repo's root with bureau-pipeline beside
it at `.bureau-pipeline/`. It is `{"from": null}` (off) or
`{"from": "YYYY-MM-DD"}` (on from that Pacific date). A missing file is off; a
file that is present and malformed raises `ValueError` naming what is wrong
(exit 2 from the CLI), never read as off. `UNTRUSTED_TAGS_FORCE=on|off`
overrides the date, for tests. While off, every function here returns exactly
what the fleet rendered before this module existed.

One ID per job
--------------
One agent's prompt and context are written by several processes in one job,
so inside a GitHub Actions job every process reads the ID from
`$RUNNER_TEMP/untrusted-tags-id`, one line, `<run id>.<attempt>.<job> <ID>`.
The first process creates it exclusively (mode 0o600); a file keyed to another
job, or holding a malformed ID, is replaced through a temporary file and
`os.replace`. Outside a job the ID is minted once per process.

The check
---------
    python3 scripts/untrusted_tags.py check [--log] FILE...
    python3 scripts/untrusted_tags.py active

`check` prints one line,

    untrusted-tags-check: files=<read>/<given> prompts=<n> fences=<n> \
tagged=<n> untagged=<n> mismatched=<n> stray=<n> mixed=<n> \
ids=<comma-separated IDs, or none>

and exits 0 when untagged, mismatched, stray and mixed are all 0, 1 otherwise,
2 when any FILE cannot be read or yields no prompt, naming each such file on
stderr. The refusal is per file, never per corpus: a file that yielded nothing
is a job the check never saw, so a partial read is unknown, never a pass, and
`files=` reads below its given count. A prompt with no fence in it does pass.
Each FILE is one prompt, and a file that is empty or only whitespace yields
none; with `--log` each FILE is `gh run view --log` output and
every Claude Code action prompt echo in it (`Context prompt:` up to `Running
Claude with prompt from file:`, the echo `effort_sweep_census.py` describes)
is one prompt. Stdlib only.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

# The switch, in this script's own checkout — never the working directory.
TAGS_PATH = Path(__file__).resolve().parent.parent / "config" / "untrusted-tags.json"

# The calendar the switch's date is read in.
TIMEZONE = "America/Los_Angeles"

# Set to `on` or `off`, it overrides the date (tests).
FORCE_ENV = "UNTRUSTED_TAGS_FORCE"

SOURCES = ("card", "comment", "pull-request", "initiative")

# The job's ID file, in `$RUNNER_TEMP`, and the four variables that make a job.
ID_FILE = "untrusted-tags-id"
JOB_VARS = ("RUNNER_TEMP", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB")

# The sentinels whose lines, exactly and at column 0, open and close a fence.
FENCES = {
    "===== BEGIN UNTRUSTED CARD TEXT =====": "===== END UNTRUSTED CARD TEXT =====",
    "===== BEGIN UNTRUSTED INITIATIVE CONTEXT =====":
        "===== END UNTRUSTED INITIATIVE CONTEXT =====",
    "===== BEGIN QUOTED COMMENT =====": "===== END QUOTED COMMENT =====",
}

CHECK_TAG = "untrusted-tags-check:"

# The Claude Code action's echo of its prompt in a job log.
PROMPT_ECHO = "Context prompt:"
PROMPT_ECHO_END = "Running Claude with prompt from file:"

_ID = re.compile(r"^[0-9a-f]{16}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_OPEN = re.compile(r'<untrusted-text id="(?P<id>[0-9a-f]{16})" '
                   r'source="(?:card|comment|pull-request|initiative)">')
_CLOSE = re.compile(r'</untrusted-text id="(?P<id>[0-9a-f]{16})">')
# A line of untrusted text OPENING with a tag shape — the sanitizer's defang.
DEFANG_RE = re.compile(r"^\s*</?untrusted-text\b", re.IGNORECASE)
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ")
_EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
_STEP_OUTPUT = re.compile(r"^\s*steps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)\s*$")
_PROMPT_KEY = re.compile(
    r"^(?P<indent>\s*)(?:-\s+)?prompt:\s*"
    r"(?:(?P<alias>\*[^\s#]+)|(?:&(?P<anchor>[^\s#]+)\s*)?"
    r"(?P<block>[|>][-+]?)?(?P<inline>[^#]*?))\s*(?:#.*)?$")


# ----- the switch -------------------------------------------------------------

def _pacific(now: datetime | None = None) -> date:
    """The date in `TIMEZONE` — now, or at the aware datetime `now`."""
    try:
        from zoneinfo import ZoneInfo

        zone = ZoneInfo(TIMEZONE)
    except Exception:  # a host with no tz database: Pacific standard time
        from datetime import timedelta, timezone

        zone = timezone(timedelta(hours=-8))
    return (now or datetime.now(zone)).astimezone(zone).date()


def load(path=None) -> date | None:
    """The switch's `from` date, or None when it is null or the file is
    absent. A file that is present and wrong raises `ValueError`."""
    path = TAGS_PATH if path is None else Path(path)
    if not path.is_file():
        return None
    where = f"untrusted-tags switch {path}"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{where}: not JSON ({exc})") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"{where}: must be a JSON object, got {type(doc).__name__}")
    if "from" not in doc:
        raise ValueError(f'{where}: missing the key "from"')
    extra = sorted(set(doc) - {"from"})
    if extra:
        raise ValueError(f"{where}: unknown key(s) {', '.join(extra)}; only \"from\"")
    when = doc["from"]
    if when is None:
        return None
    if not isinstance(when, str) or not _DATE.match(when):
        raise ValueError(f'{where}: "from" must be null or a YYYY-MM-DD date, got {when!r}')
    try:
        return date.fromisoformat(when)
    except ValueError as exc:
        raise ValueError(f'{where}: "from" is not a real date: {when} ({exc})') from exc


def active(today: date | datetime | None = None, *, path=None) -> bool:
    """True when the tags are on: `today`'s Pacific date (now when None; an
    aware datetime is read in `TIMEZONE`) is on or after the switch's `from`.
    `UNTRUSTED_TAGS_FORCE` set to `on` or `off` overrides the date."""
    force = os.environ.get(FORCE_ENV, "")
    if force:
        if force not in ("on", "off"):
            raise ValueError(f"{FORCE_ENV} must be on or off, got {force!r}")
        return force == "on"
    start = load(path)
    if start is None:
        return False
    if today is None or isinstance(today, datetime):
        today = _pacific(today)
    return today >= start


# ----- the ID -----------------------------------------------------------------

_run_id: str | None = None


def _reset_run_id() -> None:
    """Forget this process's cached ID (tests)."""
    global _run_id
    _run_id = None


def _parse_id_file(text: str, key: str) -> str | None:
    parts = text.strip().split(" ")
    if len(parts) == 2 and parts[0] == key and _ID.match(parts[1]):
        return parts[1]
    return None


def _job_id(temp: str, key: str) -> str:
    """The job's ID from `$RUNNER_TEMP`, creating or replacing the file."""
    path = os.path.join(temp, ID_FILE)
    fresh = secrets.token_hex(8)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # A file just created by another process of this job may not hold
        # its line yet: give it a moment before reading it as stale.
        for attempt in range(5):
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            if text or attempt == 4:
                break
            time.sleep(0.05)
        found = _parse_id_file(text, key)
        if found:
            return found
        fd, tmp = tempfile.mkstemp(prefix=f".{ID_FILE}-", dir=temp)
        try:
            os.write(fd, f"{key} {fresh}\n".encode())
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        os.replace(tmp, path)
        return fresh
    try:
        os.write(fd, f"{key} {fresh}\n".encode())
    finally:
        os.close(fd)
    return fresh


def run_id() -> str:
    """The job's ID: 16 lowercase hex characters, the same for every process
    of one GitHub Actions job, minted per process outside one."""
    global _run_id
    if _run_id is None:
        temp, run, attempt, job = (os.environ.get(v, "") for v in JOB_VARS)
        if temp and run and attempt and job:
            _run_id = _job_id(temp, f"{run}.{attempt}.{job}")
        else:
            _run_id = secrets.token_hex(8)
    return _run_id


# ----- the tags ---------------------------------------------------------------

def _source(source: str) -> str:
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r} (want one of {', '.join(SOURCES)})")
    return source


def open_tag(source: str) -> str:
    """The open tag line when active, "" when not."""
    _source(source)
    return f'<untrusted-text id="{run_id()}" source="{source}">' if active() else ""


def close_tag() -> str:
    """The close tag line when active, "" when not."""
    return f'</untrusted-text id="{run_id()}">' if active() else ""


def wrap(lines: list[str], source: str) -> list[str]:
    """`[open, *lines, close]` when active, `lines` itself when not."""
    _source(source)
    if not active():
        return lines
    return [open_tag(source), *lines, close_tag()]


def is_tag_line(line: str) -> bool:
    stripped = line.strip()
    return bool(_OPEN.fullmatch(stripped) or _CLOSE.fullmatch(stripped))


def _tag(line: str):
    """("open"|"close", ID) for a tag line, else None."""
    stripped = line.strip()
    for kind, pattern in (("open", _OPEN), ("close", _CLOSE)):
        found = pattern.fullmatch(stripped)
        if found:
            return kind, found["id"]
    return None


# ----- the check --------------------------------------------------------------

@dataclass
class Counts:
    prompts: int = 0
    fences: int = 0
    tagged: int = 0
    untagged: int = 0
    mismatched: int = 0
    stray: int = 0
    mixed: int = 0
    ids: list[str] = field(default_factory=list)

    def ok(self) -> bool:
        return not (self.untagged or self.mismatched or self.stray or self.mixed)

    def line(self, files: tuple[int, int] | None = None) -> str:
        """The check line; `files` is (read, given) and the CLI always passes it."""
        read = f"files={files[0]}/{files[1]} " if files else ""
        return (f"{CHECK_TAG} {read}prompts={self.prompts} fences={self.fences} "
                f"tagged={self.tagged} untagged={self.untagged} "
                f"mismatched={self.mismatched} stray={self.stray} mixed={self.mixed} "
                f"ids={','.join(self.ids) or 'none'}")


def _check_one(text: str, counts: Counts) -> None:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # Each fence as (index of BEGIN, index of END or None when left open).
    fences, i = [], 0
    while i < len(lines):
        end = FENCES.get(lines[i])
        if end is None:
            i += 1
            continue
        j = i + 1
        # A fence whose END line is missing runs to the end of the prompt and
        # swallows any later BEGIN, so the counts understate — but it is
        # untagged, so the exit is still 1, never a false pass.
        while j < len(lines) and lines[j] != end:
            j += 1
        fences.append((i, j if j < len(lines) else None))
        i = j + 1
    owned = set()  # indexes of the tag lines that are a fence's own
    for begin, end in fences:
        counts.fences += 1
        inside = [k for k in range(begin + 1, end if end is not None else len(lines))
                  if lines[k].strip()]
        first = _tag(lines[inside[0]]) if inside else None
        last = _tag(lines[inside[-1]]) if len(inside) > 1 else None
        if first and first[0] == "open":
            owned.add(inside[0])
        if last and last[0] == "close" and end is not None:
            owned.add(inside[-1])
        if (end is not None and first and last and first[0] == "open"
                and last[0] == "close"):
            if first[1] == last[1]:
                counts.tagged += 1
            else:
                counts.mismatched += 1
        else:
            counts.untagged += 1
    seen = []
    for k, line in enumerate(lines):
        tag = _tag(line)
        if tag is None:
            continue
        if k not in owned:
            counts.stray += 1
        if tag[1] not in seen:
            seen.append(tag[1])
    if len(seen) > 1:
        counts.mixed += 1
    counts.ids.extend(i for i in seen if i not in counts.ids)
    counts.prompts += 1


def check_prompts(prompts) -> Counts:
    """The counts over rendered prompt texts, one text per prompt."""
    counts = Counts()
    for text in prompts:
        _check_one(text, counts)
    return counts


def prompts_from_log(text: str) -> list[str]:
    """Each Claude Code action prompt echo in one `gh run view --log` text,
    the `<job>\\t<step>\\t<timestamp> ` prefix stripped. An echo that never
    reaches its end line runs to the end of its job's lines."""
    echoes: dict[str, list[str]] = {}
    done: list[str] = []
    for raw in text.splitlines():
        parts = raw.split("\t", 2)
        if len(parts) != 3:
            continue
        job, rest = parts[0], parts[2]
        stamp = _STAMP.match(rest)
        if not stamp:
            continue
        content = rest[stamp.end():]
        if job in echoes:
            if content.startswith(PROMPT_ECHO_END):
                done.append("\n".join(echoes.pop(job)))
            else:
                echoes[job].append(content)
        elif content.startswith(PROMPT_ECHO):
            first = content[len(PROMPT_ECHO):]
            echoes[job] = [first[1:] if first.startswith(" ") else first]
    done.extend("\n".join(lines) for lines in echoes.values())
    return done


# ----- rendering a workflow's prompts -----------------------------------------

def _block(lines: list[str], start: int, key_indent: int, style: str):
    """The text of a block scalar whose key is at `start`, and the index after."""
    body, indent, k = [], None, start + 1
    while k < len(lines):
        line = lines[k]
        if not line.strip():
            body.append(line)
            k += 1
            continue
        here = len(line) - len(line.lstrip(" "))
        if here <= key_indent:
            break
        if indent is None:
            indent = here
        if here < indent:
            break
        body.append(line)
        k += 1
    indent = indent or 0
    rows = [ln[indent:] if len(ln) > indent else "" for ln in body]
    chomp = style[1:] if len(style) > 1 else ""
    if chomp != "+":
        while rows and rows[-1] == "":
            rows.pop()
    if style.startswith(">"):
        raise ValueError("a folded (>) prompt block is not rendered")
    text = "\n".join(rows)
    if chomp == "-":
        return text, k
    if chomp == "+":
        return text + "\n", k
    return (text + "\n" if rows else ""), k


def _render(text: str, outputs: dict) -> str:
    def one(match):
        step = _STEP_OUTPUT.match(match.group(1))
        if not step:
            return "<expr>"
        key = f"{step.group(1)}.{step.group(2)}"
        if key not in outputs:
            raise KeyError(f"no output given for steps.{step.group(1)}.outputs.{step.group(2)}")
        return outputs[key]
    return _EXPR.sub(one, text)


def render_prompts(workflow_path, outputs: dict) -> list[tuple[int, str]]:
    """Each `prompt:` of a workflow file as (1-based line number, text), every
    `${{ steps.<id>.outputs.<name> }}` replaced from `outputs["<id>.<name>"]`
    and every other `${{ … }}` by `<expr>`. An alias (`prompt: *name`) is
    rendered from its anchor's block."""
    lines = Path(workflow_path).read_text(encoding="utf-8").split("\n")
    anchors: dict[str, str] = {}
    found: list[tuple[int, str]] = []
    k = 0
    while k < len(lines):
        match = _PROMPT_KEY.match(lines[k])
        if not match:
            k += 1
            continue
        number = k + 1
        if match["alias"]:
            name = match["alias"][1:]
            if name not in anchors:
                raise ValueError(f"line {number}: alias *{name} before its anchor")
            raw, k = anchors[name], k + 1
        elif match["block"]:
            indent = len(match["indent"])
            raw, k = _block(lines, k, indent, match["block"])
        else:
            raw, k = match["inline"].strip(), k + 1
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
                raw = raw[1:-1]
        if match["anchor"]:
            anchors[match["anchor"]] = raw
        found.append((number, _render(raw, outputs)))
    return found


# ----- the CLI ----------------------------------------------------------------

_USAGE = "usage: untrusted_tags.py check [--log] FILE... | untrusted_tags.py active"


def main(argv: list[str]) -> int:
    args = argv[1:]
    if args == ["active"]:
        try:
            on = active()
        except ValueError as exc:
            print(f"untrusted-tags: {exc}", file=sys.stderr)
            return 2
        print(f"untrusted-tags: {'on' if on else 'off'}")
        return 0
    if not args or args[0] != "check":
        print(_USAGE, file=sys.stderr)
        return 2
    args = args[1:]
    log = bool(args) and args[0] == "--log"
    files = args[1:] if log else args
    if not files:
        print(_USAGE, file=sys.stderr)
        return 2
    # Accounted per file, never per corpus: a file that yielded no prompt is a
    # job the check never saw, so one unknown file makes the whole check unknown.
    prompts, unreadable, silent = [], [], []
    for name in files:
        try:
            text = Path(name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"untrusted-tags: cannot read {name}: {exc}", file=sys.stderr)
            unreadable.append(name)
            continue
        got = prompts_from_log(text) if log else ([text] if text.strip() else [])
        if not got:
            silent.append(name)
        prompts.extend(got)
    counts = check_prompts(prompts)
    read = len(files) - len(unreadable) - len(silent)
    print(counts.line(files=(read, len(files))))
    if silent:
        print(f"untrusted-tags: no prompt was read from {' '.join(silent)}", file=sys.stderr)
        return 2
    if unreadable:
        return 2
    return 0 if counts.ok() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
