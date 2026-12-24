#!/usr/bin/env python3
"""No automatic re-run goes back onto the runner service a job just failed on
(DRE-8817). Stdlib only, and no network: the reads are the callers'.

THE RULE, the CEO's of 2026-11-01: when a job fails or hangs, the pipeline
does not just retry it on the same machine. A retry runs on the NEXT service
in the failover order, never the one that just failed it. This module is the
half of that rule this repository can enforce: a refusal. None of the three
retry paths — `canceled_check` through the sweep, `hung_job` and the medic's
`decide` — re-runs a job while the column that job reads still names the
service it just had a hang, an out-of-memory kill or a lost runner on.

WHO MOVES THE COLUMN (decided in DRE-10976). Once the workflows write the two
lines below (DRE-10979), the column a private repository's job reads is its
organization's `BUREAU_RUNNER_SWITCH`, not a per-repository variable. Its one
writer, the console's switch monitor (agent-bureau DRE-11014), moves it on
room and on RunsOn's health — a job waiting 5 minutes, no runner online,
RunsOn down — and never on one job's bad end. The console's per-repository
move (agent-bureau DRE-8816) writes variables nothing reads any more. The
CEO's rule of 2026-11-01 stands unchanged, and `gate` keeps holding a re-run
while the column still names the service the job just had a hang, an
out-of-memory kill or a lost runner on. So a re-run held on our machines while
the switch rests at our machines waits for the switch to move. That happens
when our machines fill up or go offline, which a lost runner often means.

HOW LONG IT WAITS (DRE-12430). The CEO bent the rule once, on 2026-12-22 at
4:27 PM PT, for our own machines and nothing else: a job they lost that is
still held `canceled_check.HELD_MINUTES` (15 minutes) later, because the
switch still names them, gets one more try there. `Gate.ours` says which
holds those are. A job lost on RunsOn, Blacksmith or GitHub's machines, or on
a service this cannot name, is never sent back to it: it waits for the switch
to move, and past `canceled_check.HELD_HOURS` (6 hours) every hold is the
operator's. `hung_job` watches only this repository, whose jobs all run on
GitHub's machines, so none of its holds is ours. The medic asks once, when a
run fails, and never comes back, so it has no later pass to go ahead on: what
it holds is the operator's at once.

THE INCIDENT. agent-bureau #4499, CI run 41379620566: `Console backend shard
3` hung to its 40-minute cap on a RunsOn runner (attempt 1, 6:48-7:33 PM PT).
The canceled-check re-run sent it to studio-1 runner
`bureau-studio-sDcV8SdrTXe9n` (attempt 2, 8:05-8:50 PM PT), where it hung for
another 40 minutes. Every re-run path issues `rerun-failed-jobs`, and GitHub
evaluates a job's `runs-on` again at re-run time from the same workflow file
and the repository's current variables — so the re-run lands wherever the
console's order rests at that moment, and at 7:47 PM PT it had put the CI
column back on mac-studio.

THE LINES. The workflows write one of two `runs-on:` lines, `LIGHT` and
`HEAVY` (DRE-10979). Both read the organization's switch and the repository's
visibility: a public repository gets `["ubuntu-latest"]`; otherwise the switch
`runs-on` gets RunsOn, `blacksmith` gets Blacksmith, and unset or anything
else gets our own machines. HEAVY is a job that runs a test suite, runs a
product's app, or builds or ships a product; LIGHT is every other job. Each
place has a light and a heavy label list, and the two lists of one place name
the same service (`services_named`), at every switch value.

A third line, `LIGHT_ON_DEMAND` (DRE-11189), is LIGHT byte for byte except
that its RunsOn label asks for an on-demand machine (`spot=false`): a light
job that runs a model agent session — plan.yml's `plan`, medic.yml's
`diagnose` — whose re-run after a spot reclaim would spend the agent's tokens
again. It is still a LIGHT job, and its RunsOn label names the same service
with or without `spot=false`, so it reads as LIGHT reads and the handed values
stay LIGHT's.

A fourth line, `HEAVY_INTEL` (DRE-11233), is HEAVY byte for byte except that
its RunsOn and Blacksmith labels name an Intel machine. It reads as HEAVY
reads, for the same reason. Since DRE-11236 no job writes it: it is the
reference the two release lines below are measured against.

The two release lines, `HEAVY_RELEASE` and `HEAVY_DEPLOY` (DRE-11236), are
HEAVY_INTEL with one more clause: a surface whose release.json says `"arch":
"x64"` gets RunsOn's Intel label wherever the switch does not name
Blacksmith, never our own machines, which are ARM. release-train.yml's
`release` writes HEAVY_RELEASE and reads the chip from `matrix.arch`;
infra-deploy.yml's `deploy` writes HEAVY_DEPLOY and reads it from
`needs.chip.outputs.arch`. With the chip empty or `arm64` each renders what
HEAVY_INTEL renders. Each reads as HEAVY reads (`ci`), as HEAVY_INTEL did.
That leaves one case the column does not see, named here so nobody assumes it
is covered: an x64 job lands on RunsOn at every switch value but
`blacksmith`, while the `ci` column names our own machines when the switch
is unset or unknown. A hang on RunsOn there is not held, and the re-run goes
back to RunsOn, the only service that switch value sends an x64 job to.

THE COLUMNS. `column_of` reads which column a run's workflow file reads. A
file whose every `runs-on:` line is LIGHT or LIGHT_ON_DEMAND reads `long`; one
whose every line is one of the three lines, at least one of them HEAVY, reads
`ci` (the two release lines count as HEAVY). A file mixing the
two classes — `red-main-repair.yml` and `release-train.yml`, which class each
job by what it does — reads `ci`: both lists of a place name the same
service, so the hold is the same whichever column it reads. That holds only
once the handed values (`ENV`) are the two lines' values too: DRE-10979 item 2
makes `CI_RUNS_ON` carry HEAVY's value and `SHORT_RUNS_ON` and `LONG_RUNS_ON`
LIGHT's, in the same change that writes the lines into the workflows. Until it
lands the callers still hand the three chains' values, which is right while
every workflow still writes a chain. A line is read whole, however many lines
the file writes it over: a block (`runs-on: >-`) or a value carried onto the
lines below reads as the same line written on one.

The three older chains (`CHAINS`, the README's "The three runner lanes") still
read as `ci`, `short` and `long`, and they stay: a retry path reads a run's
workflow file at the run's own head commit, so a re-run of a run started
before DRE-10979 reads a chain. A file reads a column only when it has at
least one `runs-on:` line, every line is the same column's chain or every
line is one of the three lines, and the file calls no reusable workflow.
Anything else — a literal label, a matrix value, two chains in one file, a
chain beside one of the two lines, a reusable call, no `runs-on:` at all — is
None, which is not a hold: the job reads no column the order moves, or one
this rule cannot attribute, so the path re-runs exactly as before and says
why.

THE SERVICES. `service_of` names the service a job ran on off its Jobs API
record; `services_named` names the services a column's effective value, a
JSON label list, can land a job on. A label opening `blacksmith-` is
Blacksmith's, in either. Every label list the two lines hold names one
service: our two lists name `mac-mini` and `mac-studio` (a `self-hosted` list
can land on either), RunsOn's `runs-on`, Blacksmith's `blacksmith`, and
`["ubuntu-latest"]` `github-hosted`. Anything neither places is `unknown`, and
`unknown` holds.

THE BAD ENDS (`bad_end`), the three DRE-8816 counts, read with readers this
repository already has: a hang (a job concluded `cancelled` whose annotations
name its own time limit, `canceled_check.limit`, or one `hung_job` judged
hung); an out-of-memory kill (`out_of_memory.from_log`); a lost runner
(GitHub's "lost communication with the server", the wording
`fix_dead_run.py` and `red_main_repair.py` match). A failed job with none of
them changes nothing: this rule only ever holds a re-run, never adds one.

`gate(failed_jobs, column, columns)` holds the re-run when any failed or
canceled job with a bad end ran on an `unknown` service, or the column's
value names `unknown`, or that value's services include the job's.

TWO GAPS STAY OPEN. The callers read the three columns when their job starts
(env vars on the sweep step, the hung-jobs step and the medic's gate step),
so a column move in the minutes between that read and the re-run is not
seen. And the workflow file is read at the run's `head_sha`, so a pull
request whose base changed that same file since is read at the head's text.
"""

from __future__ import annotations

import json
import re
from typing import Iterable, NamedTuple

import canceled_check
import out_of_memory

#: The three `runs-on:` chains, byte for byte as a workflow writes them
#: (`tests/test_runs_on_switchable.py` pins the same three).
CHAINS = {
    "ci": "${{ fromJSON(vars.BUREAU_CI_RUNS_ON || vars.BUREAU_RUNS_ON || "
          "'[\"ubuntu-latest\"]') }}",
    "short": "${{ fromJSON(vars.BUREAU_SHORT_RUNS_ON || vars.BUREAU_RUNS_ON || "
             "'[\"ubuntu-latest\"]') }}",
    "long": "${{ fromJSON(vars.BUREAU_RUNS_ON || '[\"ubuntu-latest\"]') }}",
}

_PUBLIC = ("(github.event.repository.visibility == 'public' || github.repository == "
           "'dreadnought-foundry/bureau-pipeline' || github.repository == "
           "'dreadnought-foundry/bureau-harness') && '[\"ubuntu-latest\"]'")

#: The two `runs-on:` lines the workflows write (DRE-10979), byte for byte as
#: the epic's contract writes them: a public repository's job, or the place
#: the organization's `BUREAU_RUNNER_SWITCH` names, or our own machines.
LIGHT = ("${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
         "'[\"runs-on/runner=2cpu-linux-arm64\"]' || vars.BUREAU_RUNNER_SWITCH == "
         "'blacksmith' && '[\"blacksmith-2vcpu-ubuntu-2404-arm\"]' || "
         "'[\"self-hosted\",\"bureau-light\"]') }}")
HEAVY = ("${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
         "'[\"runs-on/runner=4cpu-linux-arm64/spot=false\"]' || vars.BUREAU_RUNNER_SWITCH == "
         "'blacksmith' && '[\"blacksmith-4vcpu-ubuntu-2404-arm\"]' || "
         "'[\"self-hosted\",\"bureau-heavy\"]') }}")
#: LIGHT byte for byte, except that its RunsOn label is on-demand
#: (`spot=false`) — the line a light job running a model agent session
#: writes (DRE-11189). Every other place is LIGHT's.
LIGHT_ON_DEMAND = ("${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
                   "'[\"runs-on/runner=2cpu-linux-arm64/spot=false\"]' || "
                   "vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && "
                   "'[\"blacksmith-2vcpu-ubuntu-2404-arm\"]' || "
                   "'[\"self-hosted\",\"bureau-light\"]') }}")
#: HEAVY byte for byte, except that RunsOn's and Blacksmith's labels name an
#: Intel machine — the line of the two jobs that run a product's own release
#: or deploy script (DRE-11233). At every switch value it names the same
#: service as HEAVY, so it reads as HEAVY reads.
HEAVY_INTEL = ("${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
               "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || "
               "vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && "
               "'[\"blacksmith-4vcpu-ubuntu-2404\"]' || "
               "'[\"self-hosted\",\"bureau-heavy\"]') }}")
#: HEAVY_INTEL, and an x64 surface on RunsOn's Intel machine wherever the
#: switch does not name Blacksmith — release-train.yml's `release`, which
#: reads the surface's chip from its matrix entry (DRE-11236).
HEAVY_RELEASE = ("${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
                 "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || "
                 "vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && "
                 "'[\"blacksmith-4vcpu-ubuntu-2404\"]' || matrix.arch == 'x64' && "
                 "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || "
                 "'[\"self-hosted\",\"bureau-heavy\"]') }}")
#: The same for infra-deploy.yml's `deploy`, which reads the chip from its
#: `chip` job's output (DRE-11236).
HEAVY_DEPLOY = ("${{ fromJSON(" + _PUBLIC + " || vars.BUREAU_RUNNER_SWITCH == 'runs-on' && "
                "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || "
                "vars.BUREAU_RUNNER_SWITCH == 'blacksmith' && "
                "'[\"blacksmith-4vcpu-ubuntu-2404\"]' || "
                "needs.chip.outputs.arch == 'x64' && "
                "'[\"runs-on/runner=4cpu-linux-x64/spot=false\"]' || "
                "'[\"self-hosted\",\"bureau-heavy\"]') }}")

#: The env var each caller hands a column's effective value in. Today each
#: carries its chain's value; once DRE-10979 item 2 lands, `CI_RUNS_ON`
#: carries HEAVY's value and the other two LIGHT's.
ENV = {"ci": "CI_RUNS_ON", "short": "SHORT_RUNS_ON", "long": "LONG_RUNS_ON"}

RUNS_ON = "runs-on"
BLACKSMITH = "blacksmith"
MAC_STUDIO = "mac-studio"
MAC_MINI = "mac-mini"
GITHUB_HOSTED = "github-hosted"
UNKNOWN = "unknown"
#: Our own machines: the only services the CEO's one more try covers.
OURS = frozenset({MAC_STUDIO, MAC_MINI})

HANG = "hang"
OUT_OF_MEMORY = "out-of-memory kill"
LOST_RUNNER = "lost runner"

#: The conclusions of a job a re-run would run again.
FAILED = ("failure", "cancelled", "timed_out")

#: GitHub's annotation for a self-hosted runner that went away mid-job.
LOST_WORDING = "lost communication with the server"

_RUNS_ON_LINE = re.compile(r"^(?P<key>\s*(?:-\s+)?)runs-on:(?P<value>.*)$")
#: A block scalar's header: `>`, `|`, with a chomping and an indent indicator.
_BLOCK_HEADER = re.compile(r"^[>|](?:[+-]?[1-9]?|[1-9][+-])$")
_REUSABLE_CALL = re.compile(
    r"^\s*(?:-\s+)?uses:\s*['\"]?[^\s'\"#]*\.github/workflows/", re.MULTILINE)
_COMMENT = re.compile(r"\s+#.*$")
_NORMAL = {column: re.sub(r"\s+", "", chain) for column, chain in CHAINS.items()}
_LINES = {"heavy": re.sub(r"\s+", "", HEAVY), "light": re.sub(r"\s+", "", LIGHT),
          "light_on_demand": re.sub(r"\s+", "", LIGHT_ON_DEMAND),
          "heavy_intel": re.sub(r"\s+", "", HEAVY_INTEL),
          "heavy_release": re.sub(r"\s+", "", HEAVY_RELEASE),
          "heavy_deploy": re.sub(r"\s+", "", HEAVY_DEPLOY)}
#: The lines that read as HEAVY reads: the `ci` column.
_HEAVY_LINES = {"heavy", "heavy_intel", "heavy_release", "heavy_deploy"}
_HOSTED_PREFIXES = ("ubuntu-", "macos-", "windows-")
_BLACKSMITH_PREFIX = "blacksmith-"


class Gate(NamedTuple):
    """`allow` — True, False (held), or None when a read it needed failed;
    `service` — the service the deciding job ran on, or ""; `why`; `ours` —
    held, and every job it is held for was lost on our own machines
    (DRE-12430)."""

    allow: bool | None
    service: str
    why: str
    ours: bool = False


def unread(why: str) -> Gate:
    """The answer for a gate whose reads did not all answer: neither allowed
    nor held, and the caller decides what that means (DRE-8817 section 3)."""
    return Gate(None, "", why)


# --- the column a run's jobs read ---------------------------------------------

def _runs_on_values(text: str) -> list:
    """Every `runs-on:` value of a workflow file, read whole. A value written
    over several lines — a block (`>-`, `>`, `|-`, `|`) or a plain value
    carried onto the lines below — takes every line indented past its key
    up to the job's next key, the form this repository writes a long
    expression in (`agent-task.yml`, `agent-fix.yml`). Whitespace is
    normalized away afterwards, so a block reads as the same line on one."""
    rows = text.splitlines()
    values = []
    for n, row in enumerate(rows):
        match = _RUNS_ON_LINE.match(row)
        if match is None:
            continue
        key = len(match.group("key"))
        head = _COMMENT.sub("", match.group("value")).strip()
        block = bool(_BLOCK_HEADER.match(head))
        parts = [] if block else [head]
        for more in rows[n + 1:]:
            if not more.strip():
                continue
            if len(more) - len(more.lstrip()) <= key:
                break
            if not block and more.lstrip().startswith("#"):
                break
            parts.append(more.strip() if block else _COMMENT.sub("", more).strip())
        values.append(" ".join(part for part in parts if part))
    return values


def read_column(workflow_text) -> tuple:
    """(the column every `runs-on:` line of the file reads, or None; why)."""
    text = str(workflow_text or "")
    if _REUSABLE_CALL.search(text):
        return None, "it calls a reusable workflow, whose jobs' runners this rule cannot read"
    values = _runs_on_values(text)
    if not values:
        return None, "it has no runs-on line"
    found, lines = set(), set()
    for value in values:
        normal = re.sub(r"\s+", "", value)
        line = next((k for k, pinned in _LINES.items() if normal == pinned), None)
        if line is not None:
            lines.add(line)
            continue
        column = next((c for c, chain in _NORMAL.items() if normal == chain), None)
        if column is None:
            return None, (f"its runs-on {value or '(empty)'} reads none of the three "
                          "columns and neither the LIGHT nor the HEAVY line, nor the "
                          "LIGHT_ON_DEMAND line")
        found.add(column)
    if found and lines:
        named = " and ".join(line.upper() for line in sorted(lines))
        return None, (f"its jobs read a chain ({', '.join(sorted(found))}) beside the "
                      f"{named} line{'s' if len(lines) > 1 else ''}")
    if lines:
        if lines & _HEAVY_LINES:
            return "ci", ("every runs-on line is the HEAVY, the LIGHT or the "
                          "LIGHT_ON_DEMAND line, at least one HEAVY, so it reads the "
                          "`ci` column")
        return "long", ("every runs-on line is the LIGHT or the LIGHT_ON_DEMAND line, "
                        "so it reads the `long` column")
    if len(found) > 1:
        return None, f"its jobs read two or more columns ({', '.join(sorted(found))})"
    (column,) = found
    return column, f"every runs-on line reads the `{column}` column"


def column_of(workflow_text) -> str | None:
    """`ci`, `short` or `long` — the column a run's workflow file reads — or
    None (see the module docstring). The three lines read `ci` (HEAVY, alone or
    with the others) or `long` (LIGHT or LIGHT_ON_DEMAND, without HEAVY)."""
    return read_column(workflow_text)[0]


def columns_from_env(env) -> dict:
    """The three columns' effective values as the calling step hands them."""
    return {column: str(env.get(name) or "") for column, name in ENV.items()}


# --- services -----------------------------------------------------------------

def _is_runs_on_label(label: str) -> bool:
    """`runs-on`, `runs-on=<id>/…`, or `runs-on/runner=…` — the form the
    fleet's columns read back and its jobs carry
    (`docs/red-main-proof-2026-10.md`)."""
    return label == RUNS_ON or label.startswith(("runs-on=", "runs-on/"))


def _is_blacksmith_label(label: str) -> bool:
    """`blacksmith-<size>-<image>`, the form Blacksmith's labels take.

    Read off `labels` only. A job record's `labels` are the labels its
    `runs-on` asked for, written by GitHub whatever service took the job:
    976 agent-bureau jobs carried their RunsOn line's label there
    (`docs/red-main-proof-2026-10.md`), and hosted jobs carry
    `ubuntu-latest`. No job in the organization had run on Blacksmith when
    this was written (DRE-10976), so its runner name and group are not
    known and not read; a record whose labels do not carry the label reads
    `unknown`, which holds."""
    return label.startswith(_BLACKSMITH_PREFIX)


def service_of(job: dict) -> str:
    """The service a job ran on, off its Jobs API record. First match wins."""
    job = job if isinstance(job, dict) else {}
    name = str(job.get("runner_name") or "").strip()
    group = str(job.get("runner_group_name") or "").strip()
    labels = [str(label) for label in job.get("labels") or () if label is not None]
    if group == "RunsOn" or name.startswith("runs-on-") or any(
            _is_runs_on_label(label) for label in labels):
        return RUNS_ON
    if any(_is_blacksmith_label(label) for label in labels):
        return BLACKSMITH
    if name.startswith("bureau-studio-"):
        return MAC_STUDIO
    if name.startswith("bureau-mini-"):
        return MAC_MINI
    if name.startswith("GitHub Actions"):
        return GITHUB_HOSTED
    return UNKNOWN


def services_named(value) -> frozenset:
    """The services a column's effective value — a JSON label list — names."""
    try:
        labels = json.loads(str(value or ""))
    except ValueError:
        return frozenset({UNKNOWN})
    if (not isinstance(labels, list) or not labels
            or not all(isinstance(label, str) for label in labels)):
        return frozenset({UNKNOWN})
    if any(_is_runs_on_label(label) for label in labels):
        return frozenset({RUNS_ON})
    if any(_is_blacksmith_label(label) for label in labels):
        return frozenset({BLACKSMITH})
    if "self-hosted" in labels:
        if any(label == MAC_STUDIO or label.startswith("machine-studio") for label in labels):
            return frozenset({MAC_STUDIO})
        if any(label == MAC_MINI or label.startswith("machine-mini") for label in labels):
            return frozenset({MAC_MINI})
        return frozenset({MAC_MINI, MAC_STUDIO})
    if all(label.startswith(_HOSTED_PREFIXES) for label in labels):
        return frozenset({GITHUB_HOSTED})
    return frozenset({UNKNOWN})


# --- bad ends -----------------------------------------------------------------

def bad_end(job: dict, annotations=None, log_text=None) -> str | None:
    """`HANG`, `OUT_OF_MEMORY` or `LOST_RUNNER` for a failed job, or None.
    `annotations` is its check run's annotations, `log_text` its log."""
    notes = [note for note in annotations or () if isinstance(note, dict)]
    if (job or {}).get("conclusion") == canceled_check.CANCELLED and \
            canceled_check.limit(notes) is not None:
        return HANG
    if any(LOST_WORDING in str(note.get("message") or "").lower() for note in notes):
        return LOST_RUNNER
    if log_text and out_of_memory.from_log(log_text) is not None:
        return OUT_OF_MEMORY
    return None


#: How a job ends without having failed. Any other end, and one GitHub does not
#: name, is read as a failure.
_NOT_FAILED = frozenset({"success", "skipped", "neutral", canceled_check.CANCELLED})


def _failed_for(job: dict, canceled: list) -> bool:
    """Whether a job failed only because the canceled ones were: a summary job
    waits on the jobs it sums up, so GitHub creates it once the last of them
    has ended. A time that is missing or does not read answers no."""
    created = canceled_check._finished({"completed_at": job.get("created_at")})
    ended = [canceled_check._finished(other) for other in canceled]
    return (job.get("conclusion") == "failure" and created is not None and bool(ended)
            and all(end is not None and created >= end for end in ended))


def never_ran(jobs) -> bool:
    """Whether an attempt's canceled jobs all ended before any got a runner,
    and no job in it failed (DRE-12430): GitHub leaves `runner_name` empty on
    a job canceled while queued. A job that failed or timed out was itself
    re-run, so that attempt had its retry, unless it failed only because the
    others were canceled (`_failed_for`). False for no canceled job, no list,
    or a record without the field — an attempt this cannot read counts as one
    that ran."""
    records = [job for job in jobs or () if isinstance(job, dict)]
    canceled = [job for job in records
                if job.get("conclusion") == canceled_check.CANCELLED]
    if any(job.get("conclusion") not in _NOT_FAILED and not _failed_for(job, canceled)
           for job in records):
        return False
    return bool(canceled) and all(
        "runner_name" in job and not str(job["runner_name"] or "").strip()
        for job in canceled)


# --- the decision -------------------------------------------------------------

def _named(job: dict) -> str:
    return str(job.get("name") or f"job {job.get('id')}")


def _services(services) -> str:
    return " and ".join(sorted(services))


def gate(failed_jobs: Iterable, column: str | None, columns: dict) -> Gate:
    """Held or allowed. `failed_jobs` is (job record, bad end or None) for
    each failed or canceled job; `column` the run's column (`column_of`, or a
    path's constant); `columns` maps `ci`, `short` and `long` to their
    effective values."""
    if column is None:
        return Gate(True, "", "the run reads no single runner column, so it re-runs as before")
    value = str((columns or {}).get(column) or "")
    named = services_named(value)
    first, held = None, []
    for job, end in failed_jobs or ():
        if end is None:
            continue
        job = job if isinstance(job, dict) else {}
        service = service_of(job)
        first = first or (job, end, service)
        runner = str(job.get("runner_name") or "").strip() or "(no runner name)"
        said = (f"`{_named(job)}` had a {end} on runner `{runner}` (service "
                f"{service}); the `{column}` column reads `{value or '(empty)'}`, "
                f"which names {_services(named)}")
        if service == UNKNOWN:
            held.append((service, f"{said} — the job's runner service is unknown"))
        elif UNKNOWN in named:
            held.append((service, f"{said} — the column's services are unknown"))
        elif service in named:
            held.append((service, f"{said} — still the service it just failed on"))
    if held:
        return Gate(False, *held[0], UNKNOWN not in named
                    and all(service in OURS for service, _why in held))
    if first is None:
        return Gate(True, "", "no failed job had a hang, an out-of-memory kill or a "
                              "lost runner")
    job, end, service = first
    return Gate(True, service,
                f"`{_named(job)}` had a {end} on {service}, and the `{column}` "
                f"column now reads `{value}`, which names {_services(named)}")
