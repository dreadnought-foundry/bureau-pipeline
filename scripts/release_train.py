#!/usr/bin/env python3
"""The release train's rules — the engine half of DRE-3164 (DRE-3167).

`.github/workflows/release-train.yml` is the ninth reusable workflow in this
repo and contains no product's deploy steps: it gathers GitHub's records and
acts on the verdict this module computes, the `promote_channel.py` /
`release_gate.py` shape. Everything that decides anything is here, so every
rule is testable without a token, a runner or a tag push
(`tests/test_release_train.py`).

WHAT A TRAIN DOES, IN ONE PARAGRAPH. A caller's `.github/bureau/release.json`
declares its surfaces. Every time CI completes on the default branch, at the
fleet opening, and on a hand dispatch, the train reads that file at the
head of the default branch at that moment. The COLLAPSE rule, stated once
here because it is the only reason two pushes a minute apart produce one
release: the per-surface concurrency lane holds the second run behind the
first, and the second reads current if the first released a commit that
already contains its own. For each declared surface it decides — choosing
the COMMIT it releases, see the next paragraph — and where the decision is
`release` it runs the surface's own script under the caller's own identity
at that commit and verifies the tag the script cut. **The tag IS the
receipt** — deploy-lag reads the newest tag in each surface's series and the
console's Shipped-today panel reads commit ancestry against it, so nothing a
release DEPENDS on is written twice.

AND THE DECISION IS SENT (DRE-4771). Every surface the train decides about
also gets ONE message per run — the GitHub deployment plus status
`scripts/release_decision.py` builds, the decision as its payload: written by
`_cmd_plan` for every surface it does NOT release, and by the surface's own
job (`release()`'s `on_decided` hook) for the one it does, with `phase`
saying which wrote it. It is a REPORT and never a dependency: `write` never
raises, a refused write is one clause on its own line, the receipt line is
byte for byte what it was, and the tag remains the only record a release or
its recovery reads. `docs/release-decision.md` is the message's shape.

READY IS A COMMIT, NOT THE HEAD (DRE-3266, the CEO's amendment of 2026-09-06
13:55 PT, after watching run 34058913763). The train releases the newest
commit on the default branch whose gating checks are all green and which is
newer than the surface's deployed tag. The candidates are the first-parent
line from the head back to (and excluding) the commit the surface's newest
tag points at — the caller's own git, `candidates()`, no API call — and they
are read newest first, at most `WALK_BOUND` of them: green releases THAT
commit; pending is stepped past; red (or absent) is stepped past and NAMED,
because a red commit is never released and the line says which was skipped
and why. No green among them is a no-op naming the newest pending one, or a
refusal when every candidate is red; `WALK_BOUND` commits read without a
green one is a refusal saying the surface is too far behind to walk. The
13:44 PT run is the fixture: head 43c86b4a9 merged a minute earlier with
five gating checks still in progress, its parent 6b52674d7 green since 12:31
PT, the deployed tag twenty first-parent commits back — and the train said
`not ready` and left empty. *"Why didn't it just take what was committed?"*
Now it does: a busy main means each train leaves with a slightly older,
proven commit, the head rides the train its own CI completion fires, and no
collision matters.

THE TRAIN IS NEVER STOPPED (DRE-3263, the CEO's rule of 2026-09-06). If the
commit is ready it goes; if it is not, the train leaves without it and the
next train picks it up. Two things follow. First, only the checks that GATE A
MERGE are checks on the commit — the set the merge gate reads, taken from
`merge_gate.gating_check_runs` and never restated here. A fix agent on an
unrelated PR, the medic, the sweep and the train's own run all report check
runs against the default branch's head because that is the ref GitHub runs
them on; they are ignored by verified origin (the producing workflow's event
and path, from GitHub's own record — never a name, which for every reusable
stub is just `call / <job>`). On 2026-09-06 11:36 PT the console's first
supervised release sat waiting on `call / fix PR #2325` and `call / fix PR
#2328`, and that is the fixture. Second, a PENDING gating check is not waited
for: the surface is a no-op that names it, exit 0, no tag, no alert — and the
trigger that makes this true is CI completing on main (the stub's
`workflow_run` on CI), because a push fires before that commit's CI has
started and every push-run would find it pending.

THE ORDER THE RULES ARE READ, and why it is not the order the card's sentence
lists them in. The brake comes first and CI comes LAST of the gates:

  1. the fleet brake            — nothing at all runs while it is set
  2. `record: channel`          — another train advances it; never ours
  3. no script                  — nothing to run, and the card allows it
  4. `auto: false`              — unattended runs skip it; a dispatch does not
  5. current                    — the surface's paths are untouched since its
                                  newest tag, so there is nothing to release
  6. spacing                    — the newest tag in the series is too recent
  7. window                     — the PT clock is outside the surface's hours
  8. green-at-SHA               — every GATING check run on the SHA is green

Rules 2-7 are answered from the caller's own checkout and the clock; rule 8
costs two API reads PER CANDIDATE (the check runs, and the workflow-runs
record that says which of them gate) when the record ties every check suite,
and at most `DIRECT_RUN_READ_LIMIT` more when it does not (DRE-11486). Asking it first would spend those
reads on every trigger to discover that nothing changed under any surface's
paths, and would raise a REFUSAL about a release nobody was going to make.
So the plan asks `decide()` optimistically at the head first — a surface
with nothing to release never reads a check — and only then walks the
candidates to choose the commit, reading each until the first green one; the
surface's own job asks the same `decide()` once more, for real, on the
chosen commit inside its own concurrency lane. One function, one set of
rules — never two copies of the order. The read bound: at most
2 + `DIRECT_RUN_READ_LIMIT` reads per candidate, so a walk that exhausts
`WALK_BOUND` costs at most `WALK_BOUND` x (2 + `DIRECT_RUN_READ_LIMIT`)
(810 today), plus the 2 + `DIRECT_RUN_READ_LIMIT` the surface job spends
re-reading the commit it was handed. The common case, every suite listed,
is still two reads per candidate — sixty for a whole walk.

A REFUSAL IS LOUD AND A NO-OP IS NOT. `no-op` and `held` conclude the job
`success`: they are the train working — and since DRE-3263 that includes a
gating check still running, which is `not ready` and the next train's
business. `refuse` exits non-zero — a red gating check, a SHA no gating
check has reported on, a script that failed, a script that rolled out and cut
no tag. And a script that exits 0 printing one `deferred: <reason>` line is a
NO-OP reported verbatim, never a failure: the deployment is owed to a person,
deploy-lag goes on reading BEHIND until they do it, and nothing alerts. One
that ends ` — re-arm in <N> minutes` is transient rather than owed — another
writer is mid-release — and the surface job re-arms the train for that minute
the way the plan re-arms a spacing no-op (DRE-6005).

THE BRAKE. `RELEASE_HOLD` is read exactly the way `INTAKE_HOLD` is read —
through `intake_controls.hold()`, which is why the empty string is the
load-bearing case: an unset variable interpolates to `""` and a reader that
took that for "closed" would stop the fleet on its very first trigger. Set it
and every surface exits `held`, saying so once each, before any surface job
exists. It is a repository variable, so `vars.RELEASE_HOLD` — see
`standards/release-train.md` for WHERE to set it, because a called workflow's
`vars` context resolves against the CALLING repository plus the organization,
and the fleet-wide brake is therefore the organization variable.

THE CHANNEL ROW SAYS WHERE THE CHANNEL IS (DRE-3568). A `record: channel`
surface is still never run — but "another train advances it" was the one
sentence the plan had about the engine's own release surface, and on
2026-09-10 it was all anyone got: `stable` sat at b860c24 (21:41 PT the night
before) for the whole working day, 39 commits behind `main`, while every
promote-channel run concluded `success` because the promotion gate
(`harness.yml` on `main`) failed on every push and nothing named that on any
run, any page or any card. The DRE-3526 shape, for the channel: a run that did
not ship reads green. So the plan now READS the channel — the ref, how far it
trails the head and since when, and the gate's latest run on the default
branch with the failing scenario names from its `== harness summary ==` block
— and the decision is `channel-current`, `channel-advancing` (behind, and the
gate is running or green past the channel: promotion is coming) or
`channel-blocked` (behind, and the gate's latest run failed, was cancelled, or
has judged nothing past the channel). `channel-blocked` raises a `::warning::`
and a `## Blocked` step summary. And by console-honesty rule 1 an UNREADABLE
answer is `channel-unknown`, never a green: it warns too, prints `unknown`
where a number would be a lie, and exits 0 — the row releases nothing, and a
red train on an API blip would be a second kind of noise. Both this plan and
`promote-channel.yml` print ONE machine-readable receipt line for it
(`Channel.receipt`), byte-stable, which agent-bureau's console parses.

A NO-OP THAT NAMES A MINUTE RE-ARMS FOR IT (DRE-3559). The triggers are CI
completing on the default branch, the stub's own morning crons and a hand
dispatch — so a run that no-op'd on the spacing named the exact minute the
next release could be cut, and then nothing existed to cut it. On 2026-09-12
four runs (15:23, 15:25, 15:31 and 15:35:52 PT) each said "may be cut at
15:36 PT" and the release waited for the CEO's hand dispatch at 15:38:58 PT.
Now `decide()` carries a `re_arm_at` on a spacing no-op — the first WHOLE
minute at which the spacing has elapsed, moved to the window's next open if
that minute falls outside it — and on a window no-op, the window's next open
on the PT clock.
The plan dispatches the CALLER's own stub once for the earliest of them
(`gh workflow run <stub> -f not_before=<UTC>` under the train's own token),
the re-armed run's `wait` job sleeps until that minute — never longer than the
largest spacing plus `WAIT_SLACK_MINUTES` — and then the ordinary decision
runs: green-at-SHA, the spacing, the window, the brake, nothing bypassed. A
hold, the brake, `auto: false`, "reads current", a still-checking commit, a
refusal and a release re-arm nothing: a person, or the next CI completion,
owns those. Two no-ops inside one spacing window produce ONE waiting re-arm —
the plan looks for an in-flight run already armed for the minute (by the
minute in its wait job's name) before it dispatches, and the wait job's
concurrency group is keyed on the minute as the backstop. A stub that cannot
be dispatched that way (no `not_before` input) is a `re-arm skipped: …` clause
on the line, never a failed run.

A RE-ARMED RUN WALKS FROM THE HEAD IT WAKES TO (DRE-3791). A dispatched
run's `GITHUB_SHA` is fixed when it is dispatched, and actions/checkout with
no `ref:` checks out exactly that — so a run that slept twenty-five minutes
woke to a checkout of the commit it was dispatched at. On 2026-09-13 re-arm
run 34768967919 was dispatched at 09:34 PT on 8559db0; #2527 and #2528 merged
and went green at 09:47 and 09:58 PT; the 09:58 PT run walked from their head
635617a and deferred to the waiter ("already waiting"); and at 10:00 PT the
waiter released agent-bureau-console-v1.6.61 at 8559db0, without either of
them, and nothing re-armed after it. So the plan is handed the run's
`not_before`, and a run that carries one re-reads the default branch's tip
from `origin` before it decides anything (`wake_head`), moves its checkout
there, and walks from it — the ordinary green-at-SHA walk, nothing else
changed. The invariant: a merge that is green when the train fires is in the
release. A tip that cannot be re-read is a `::warning::` naming the
dispatch-time commit the run walks from instead — never a silent fall-back to
this bug, and never a stopped train. Every run that did not sleep walks from
the head it was handed, as before.

THE FLEET'S OPENING IS ONE EDIT (DRE-4450, the CEO's 2026-09-21 rule: "the
schedule should be integrated into the train so it's in one place"). It was
two per repo — the `window` in `release.json` and two `schedule:` crons in
the stub — and on 2026-09-21 Portico's train slept until 07:03 PT because
DRE-4357 had moved one copy and not the other. Now `FLEET_WINDOW` is the
declaration: a surface that omits `window` inherits it, one that declares its
own keeps it and every line about that window says it is overriding the
default. GitHub fires a `schedule:` only from the repo holding the file,
and this workflow is `workflow_call`, so a cron cannot be in the train
itself: each caller's stub carries its own 05:00 PT crons, beside the CI
completions and the re-arm that wake it the rest of the day. The fleet
wake-up DRE-4450 also built — one workflow here dispatching every roster
repo's stub at 05:00 PT — only ever duplicated those crons, and the CEO
retired it on 2026-10-06 because the fleet now runs round the clock
(DRE-6052).

THE FLEET DEFAULT IS ROUND THE CLOCK (DRE-5266, the CEO, 2026-09-29: "They
should all default to the round-the-clock"). `FLEET_WINDOW` is `always`. A
surface that declares a window equal to the default is not overriding
anything, and its lines say it is the fleet default.

A PROJECT'S SANDBOX IS A CHECK BESIDE PRODUCTION (DRE-9831, the plan the
CEO's approval of epic DRE-9793 adopted). A caller's `release.json` may name
its sandbox in one top-level key, `"sandbox": "<roster slug>"` — a key of
`config/repo-map.json` in the caller's own organization (DRE-9795), never
the caller itself; `check_schema` refuses anything else, naming `sandbox`.
Once per `plan` run of such a project the train reads the sandbox's
default-branch head and the `push` runs GitHub records on it — three reads
at most, each under `SANDBOX_GH_TOKEN` and never the caller's token — and
prints ONE `release-train: sandbox` line after every surface line: `green`,
`red`, `pending`, `absent`, or `unknown` when there is no read token or a
read failed, which also raises a `Sandbox not read` warning and is never
printed as green. It is printed under the brake and on a dispatch naming one
surface too. It is a report and nothing else: it changes no surface's
decision, no matrix entry, no re-arm and no exit code, and it is never
recorded as a deployment. A required stage before production — a surface
that waits for the sandbox to read green — is the reading the CEO did not
choose, and there is no switch for it. A CI run that did not conclude
`success` is the workflow's own early exit in the `Decide every surface`
step's shell, before this script runs, so that run prints no sandbox line.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import NamedTuple
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import intake_controls  # noqa: E402
import linear_ops  # noqa: E402 — the deferral card the infra deploy comments on (DRE-10151)
import merge_gate  # noqa: E402
import pipeline_act  # noqa: E402 — the `🚀 infra-deploy-started:` receipt (DRE-10151)
import release_decision  # noqa: E402 — the decision, as a message GitHub delivers (DRE-4768)
import release_deferral  # noqa: E402 — a deferral is loud and files its card (DRE-5235)
import release_linear  # noqa: E402 — the Linear release every declared surface gets (DRE-3854)
import release_slack  # noqa: E402 — the release post's hand-off and kinds (DRE-11823)
import whats_new_release  # noqa: E402 — the release's whats-new.json (DRE-5513, DRE-5516)

#: The clock every window is read on. GitHub's `schedule:` takes UTC only and
#: has no timezone field, so a cron line knows nothing about PT; the train
#: converts here — the way `linear_ops._PT` and agent-bureau's
#: `check_deploy_activity.py` already do.
PT = ZoneInfo("America/Los_Angeles")

#: Opens every line the train prints, so one run's receipts are greppable.
TAG = "release-train"

#: The fleet-wide brake, in the shape of `INTAKE_HOLD` and read by the same
#: function, empty-string semantics included.
ENV_HOLD = "RELEASE_HOLD"

#: What "green" means, taken from the merge gate rather than restated: one
#: name for one fact. `skipped` and `neutral` are green there because half
#: this fleet's jobs conclude that way on purpose.
GREEN_CONCLUSIONS = merge_gate.GREEN_CONCLUSIONS

#: Which check runs on a SHA are checks OF it — the merge gate's classifier,
#: not a copy (DRE-3263). The train adds exactly one path to the gate's
#: excluded set: its own stub in the caller, because a train run sits on the
#: SHA it is releasing and its own `Release <surface>` job must never read
#: as a pending check.
gating_check_runs = merge_gate.gating_check_runs
TRAIN_WORKFLOW = ".github/workflows/release-train.yml"
IGNORED_WORKFLOWS = merge_gate.DEFAULT_REVIEW_WORKFLOWS + (TRAIN_WORKFLOW,)

#: The most workflow runs `fetch_checks` reads one by one for a SHA
#: (DRE-11486): a check run whose suite no run in the commit's listing
#: carries is tied to the run its `details_url` names, and a run the listing
#: left out costs one `gh api` read. Past this many the rest stay counted —
#: fail closed, as an unattributed check run always has.
DIRECT_RUN_READ_LIMIT = 25

#: How many candidates a walk READS, newest first, before the surface is
#: too far behind to walk (DRE-3266). It caps commits evaluated, not the
#: distance to the tag: a surface ninety commits behind whose head's parent
#: is green costs two reads when its record ties every suite, and at most
#: 2 + DIRECT_RUN_READ_LIMIT when it does not. Thirty is ~2x the live fixture's twenty.
WALK_BOUND = 30

#: The re-arm's wait (DRE-3559). A re-armed run sleeps until the minute its
#: no-op named, and never longer than the largest `spacing_minutes` among the
#: surfaces that can re-arm plus this slack — the minute is at most one
#: spacing away by construction, and two minutes covers a runner that picked
#: the job up late. A re-arm further away than that is not dispatched at all:
#: a sleeping run holds a runner the whole time.
WAIT_SLACK_MINUTES = 2
#: The hard ceiling on that wait, whatever a caller declares, and the number
#: the `wait` job's `timeout-minutes` is held above by a test. A surface whose
#: spacing is longer is re-armed only by a no-op inside the last hour of it;
#: an earlier one says `not re-armed` and why, rather than holding a runner
#: for hours.
WAIT_CEILING_MINUTES = 60
#: How a run already armed for a minute is recognised: the `wait` job's name in
#: `.github/workflows/release-train.yml` is this prefix plus the minute, and
#: the jobs API reports it (as `call / Wait until <minute>` in the caller).
WAIT_JOB_PREFIX = "Wait until"

#: The callers whose train relies on a run that wakes at the wanted minute OR
#: EARLIER, so the project keeps one waiting run (DRE-12975). On 2026-12-23
#: Foundry's train deferred on every try for hours: each merge began another
#: chain of waits, each chain renewed itself, and up to eight held a runner at
#: once, because a wait was matched only by the very same second. It is proven
#: in Foundry first. Every other caller still matches the exact minute; when it
#: is proven this set goes, and so does the exact match.
ONE_WAIT_REPOS = frozenset({"dreadnought-foundry/foundry"})
#: How long past its minute a run may still be "waiting" and be relied on: it
#: is queued for a machine. Past that it is stuck — GitHub left runs queued for
#: ever after its December 7 outage — and one stuck run must not stand in for
#: every wait that follows. A wrong guess costs one extra wait.
STUCK_AFTER_MINUTES = 5

#: The two ways a stub refuses a re-arm, named once so the line and the test
#: agree on the words.
LACKS_NOT_BEFORE = "caller stub lacks not_before"
LACKS_ACTIONS_WRITE = "caller stub lacks actions: write"

#: Where a caller declares its surfaces, and where this repo declares its own.
DATA_PATH = ".github/bureau/release.json"

#: The sandbox (DRE-9831): the top-level `release.json` key naming the
#: project's sandbox by roster slug, the token its reads run under, and the
#: clause that closes its line — a check beside production, never a stage.
SANDBOX_KEY = "sandbox"
SANDBOX_TOKEN_ENV = "SANDBOX_GH_TOKEN"
SANDBOX_BESIDE = "beside production, never a hold"
SANDBOX_NOT_READ = "Sandbox not read"
SANDBOX_NO_TOKEN = ("no sandbox read token — the caller stub passes no "
                    "BUREAU_APP_ID, or it did not mint")
SANDBOX_STATES = ("green", "red", "pending", "absent", "unknown")

ROOT = Path(__file__).resolve().parent.parent
DOC_PATH = ROOT / "docs" / "release-train.md"

# The four things a decision can be. `refuse` is the only one that is a
# failure; `held` and `no-op` are the train working.
RELEASE = "release"
NO_OP = "no-op"
REFUSE = "refuse"
HELD = "held"

#: `record` values. `tag` is the default; `channel` is a moving tag another
#: train advances, declared so deploy-lag and the receipts read it like any
#: other surface, and never run by this train.
RECORDS = ("tag", "channel")

WINDOW_ALWAYS = "always"

#: THE FLEET'S HOURS, DECLARED ONCE (DRE-4450) — round the clock (DRE-5266).
#: The CEO, 2026-09-29: "They should all default to the round-the-clock. …
#: They can change it if they want but they should default to round the
#: clock." A surface that declares no `window` inherits this. A surface may
#: still declare its own window, and every line the train prints about a
#: window that differs from this one says it is overriding this default.
FLEET_WINDOW = WINDOW_ALWAYS

_WINDOW_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d) PT$")

#: The line a surface script prints to say the deployment is owed to a person.
DEFERRAL_PREFIX = "deferred:"
#: The optional trailing clause by which a deferral names its own re-arm
#: (DRE-6005) — `deferred: <reason> — re-arm in <N> minutes`. A deferral that
#: is transient (another writer is mid-release) is over in minutes, not owed
#: to a person, so the surface job re-arms the train for it. Only at the END of
#: the line, in exactly these words; anything else is the reason, verbatim.
DEFERRAL_RE_ARM = re.compile(r"\s—\sre-arm in (\d+) minutes$")

#: The channel's gate (DRE-3568): the workflow whose latest run on the default
#: branch says whether promotion is coming. `promote-channel.yml` fires on this
#: workflow completing and moves `stable` only when it was green on `main`, so
#: its latest run IS the channel's forecast. A module constant rather than a
#: schema field: this repo's own `pipeline-channel` is the only `channel`
#: surface in the fleet, and `tests/test_channel_row_states.py` pins the
#: constant to what promote-channel.yml actually listens to.
CHANNEL_GATE = "harness.yml"

#: The commit's own unit suite (DRE-6993): `promote-channel.yml` refuses a
#: commit whose `Pipeline Tests` push run on the default branch is red or
#: proves nothing, so a green gate beside such a run is not promotion coming.
#: `UNIT_SUITE_SCENARIO` is the token the receipt's `scenarios=` names it by.
UNIT_GATE = "tests.yml"
UNIT_SUITE_SCENARIO = "unit-suite"
UNIT_RED_CONCLUSIONS = ("failure", "timed_out")

#: `read_channel`'s "the unit suite was not read" — distinct from `None`,
#: which is "read, and no run on record".
_UNIT_NOT_READ = object()

#: The channel row's states. `unknown` is the fourth, by console-honesty rule
#: 1 — an unreadable answer is never `current` or `advancing`.
CHANNEL_CURRENT = "current"
CHANNEL_ADVANCING = "advancing"
CHANNEL_BLOCKED = "blocked"
CHANNEL_UNKNOWN = "unknown"

#: Opens the ONE receipt line the train and promote-channel both print for the
#: channel; agent-bureau's console parses it (`release_train_health.py`).
#: The value is in parentheses deliberately, as `linear_ops.READ_TAG`'s is:
#: since DRE-10151 this file emits an act, so `pipeline_act.problems()` reads
#: every `*_TAG = "…"` here as an act the registry must declare, and this is
#: a log line, not an act.
CHANNEL_RECEIPT_TAG = ("pipeline-channel")

#: The gate conclusions whose run log carries a `== harness summary ==` block
#: worth reading for scenario names. A cancelled run never reached one.
LOGGED_CONCLUSIONS = ("failure", "timed_out")

#: One scenario line of the harness driver's `== harness summary ==` block
#: (`scripts/harness/__main__.py`): `  <scenario>: FAIL at <phase>` or
#: `BLOCKED at <phase>` (DRE-3076, the sandbox case). Searched, never
#: anchored — `gh run view --log-failed` prefixes every line with
#: `job<TAB>step<TAB>timestamp`.
_HARNESS_SUMMARY_HEADER = "== harness summary =="
_HARNESS_FAILURE_RE = re.compile(r"(?:^|\s)(\w+): ((?:FAIL|BLOCKED) at \w+)\s*$")


#: What never makes a surface owe a release (DRE-5375, the CEO's rule of
#: 2026-09-30): `*.md` anywhere and anything under a `docs/` directory. Handed
#: to git as `:(exclude,glob)` pathspecs after the surface's paths, so git does
#: the matching and the rule lives here once. A surface's `ignore` replaces it.
DOCUMENTATION_IGNORE = ("**/*.md", "**/docs/**")

#: How many documentation files a `current` line names before it says `…`.
DOCUMENTATION_NAMED = 5


class Field(NamedTuple):
    """One key of a surface, once — the schema check and `docs/` both read
    this table, so the document cannot drift from what is enforced."""

    name: str
    kind: str
    means: str
    nullable: bool = False
    #: A field a surface may leave out entirely, because something else
    #: supplies it: `window` inherits `FLEET_WINDOW`, `record` defaults to
    #: `tag`. `REQUIRED_FIELDS` is derived from this, never restated.
    optional: bool = False


SCHEMA: tuple[Field, ...] = (
    Field("tag_series", "list of tag globs",
          "The newest tag across ALL the globs is the deployment record. It is "
          "what deploy-lag reads and what the console's Shipped-today panel "
          "measures commit ancestry against, so a legacy glob belongs here "
          "rather than in anyone's memory."),
    Field("paths", "list of paths",
          "What counts as changed. `[]` means every commit counts. A surface "
          "whose paths are untouched since its newest tag reads current, and "
          "the train exits a no-op saying so. Documentation is ignored by "
          "default — see `ignore`."),
    Field("script", "path in the caller, or null",
          "The surface's own release script, called as `bash <script> "
          "--surface <name>` with `RELEASE_SHA` in the environment and the "
          "identity already assumed. Null only while `auto` is false.",
          nullable=True),
    Field("rollback_script", "path in the caller, or null",
          "The surface's own rollback script (DRE-10627), run by the train only "
          "on a hand dispatch naming the surface and `rollback_to`: called as "
          "`bash <rollback_script>` with `VERSION` set to `rollback_to` in the "
          "environment, in a checkout of the default branch, with the identity "
          "assumed and the job's `GH_TOKEN`. It cuts no tag. The train never "
          "hands it an override, and a non-zero exit fails the surface job "
          "with the script's own words. **Optional** — omit it, or declare "
          "null, and the train never rolls the surface back: a rollback asked "
          "of it is refused naming this field. Checked as `script` is: a path "
          "this repository does not carry is refused.",
          nullable=True, optional=True),
    Field("rollback", "command, or null",
          "The one command that puts the surface back, written out so nobody "
          "has to derive it at 2am. Null only while `auto` is false.",
          nullable=True),
    Field("spacing_minutes", "whole minutes",
          "How long after the newest tag in the series the next release may be "
          "cut. Two triggers inside the spacing produce one release."),
    Field("window", "`HH:MM-HH:MM PT`, or `always`",
          "The hours a release may be cut, read on the America/Los_Angeles "
          "clock. A trigger outside the window is a no-op that names it; a "
          "hand dispatch runs anyway. **Optional** — omit it and the surface "
          f"inherits the fleet default `{FLEET_WINDOW}` — round the clock "
          "(DRE-5266) — so the fleet's hours are one edit in one place. "
          "Declare a different one and it overrides the default, which the "
          "train says on the surface's own line.",
          optional=True),
    Field("auto", "true or false",
          "Whether the train releases this surface unattended. False means it "
          "releases only on a hand dispatch naming it — which is how a "
          "supervised first release is run."),
    Field("identity", "role name",
          "Who the script runs as: the caller's own OIDC role, fed from the "
          "one required secret `RELEASE_ROLE_ARN`. On a `channel` surface it "
          "names whatever advances the ref, since nothing is assumed."),
    Field("record", "`tag` or `channel`",
          "`tag` is the default and the deployment record is the annotated tag "
          "the script cuts. `channel` is a moving tag another train advances: "
          "the release train never runs it, and deploy-lag measures it by "
          "compare."),
    Field("ignore", "list of path globs",
          "What never counts as changed, even under `paths` (DRE-5375). "
          "**Optional** — omit it and the surface ignores documentation: "
          "`*.md` anywhere and anything under a `docs/` directory "
          f"(`{'`, `'.join(DOCUMENTATION_IGNORE)}`), so a note can never "
          "start, or block, a release. Declare a list and it replaces that "
          "set; `[]` turns the exclusion off. The globs are git's: `**/` "
          "matches any depth, including none.",
          optional=True),
    Field("node_dir", "directory in the caller, or null",
          "The directory, relative to the caller's root, whose `.nvmrc` names "
          "the Node major the surface's script needs (DRE-8463). The release "
          "job reads it in `Read the surface's node` and puts that Node on "
          "the runner in `Set up the surface's node`, through the shared node "
          "action with nothing installed — the script installs what it needs "
          "— after the pipeline checkout and before the identity is assumed. "
          "A failed Node step never stops the train — the script names its "
          "own refusal when Node is wrong. The version is never written "
          "anywhere but that `.nvmrc`. **Optional** — omit it and the surface "
          "gets no Node step. Or declare it `null` to say on purpose that the "
          "script runs no Node (DRE-11490), and the surface gets no Node "
          "step, the same as when the field is omitted. Never absolute, never "
          "`..`, and the schema check refuses one with no `.nvmrc` under it.",
          nullable=True, optional=True),
    Field("infra", "object `{\"script\": \"<path>\"}`",
          "The surface's infrastructure deploy (DRE-10151, epic DRE-10145): "
          "`script` names the caller's infra script, which the shared "
          "`infra-deploy.yml` runs to plan and apply the surface's stacks. "
          "Declared, a `deferred: infrastructure-changed:` line is no longer "
          "a person's job: the train starts the caller's `infra-deploy.yml` "
          "stub itself at the same commit, and the deferral card tells no one "
          "to deploy by hand. **Optional** — omit it and an infrastructure "
          "deferral is filed for a person as before. Any other shape, a "
          "missing `script` or a script this repository does not carry is "
          "refused, naming `infra`.",
          optional=True),
    Field("arch", "`x64` or `arm64`",
          "The chip the surface's release and infrastructure deploy need "
          "(DRE-11236). `x64` sends the train's `Release <surface>` job and "
          "`infra-deploy.yml`'s `deploy` job to an Intel machine: "
          "Blacksmith's when the organization's `BUREAU_RUNNER_SWITCH` names "
          "`blacksmith`, RunsOn's at every other value, and never our own "
          "machines, which are ARM. Where the service it asks for is not "
          "installed, no machine answers: the job waits until GitHub gives up "
          "on it, no tag is cut, and the next lap tries again. The plan's "
          "matrix entry for the surface carries `\"arch\": \"x64\"`, and the "
          "plan says on its own line where the job is sent. **Optional** — "
          "omit it, or declare `arm64`, and the surface asks nothing of the "
          "chip: its jobs run where they ran before. Any other value is "
          "refused, naming the surface and the value, before a release or "
          "deploy job starts.",
          optional=True),
    Field("kind", release_slack.KINDS_SAID,
          "What the surface publishes, for the release post in the product's "
          "Slack channel (DRE-11823): `mobile` is a phone app, `web` a web "
          "release, `package` a library other products install and `template` "
          "a template they start from (DRE-12618). Once the tag is cut and verified, the train's "
          "after-release hook hands the `Post the release to Slack` step the "
          "release — product, surface, kind, tag, publish time and the "
          "What's-new items it collected — and the step posts it with the "
          "caller's secret for that kind: "
          + ", ".join(f"`{name}`" for name in
                      release_slack.WEBHOOK_SECRETS.values())
          + ". A `mobile` surface's script may "
          "leave `<runner temp>/release-artifacts/<surface>/published.json`, "
          "`{\"publish\": \"update\" | \"build\", \"runtime_version\": "
          "\"<text>\"}`, to say whether it was a phone update or a phone "
          "build; without it the post says phone release. Any surface's "
          "script may leave its own summary beside it, `summary.md` (\"The "
          "Slack post\", below). A post that fails "
          "never fails the release. **Optional** — omit it and the surface is "
          "never posted. Any other value is refused, naming the surface and "
          "the value.",
          optional=True),
)

#: The chips a surface may declare (DRE-11236). `x64` asks for an Intel
#: machine; `arm64`, like no `arch` at all, asks for nothing.
ARCHES = ("x64", "arm64")
#: The kinds a surface may declare (DRE-11823), each with its own webhook —
#: the post's own tuple, so the schema and the post never disagree.
KINDS = release_slack.KINDS
#: The one chip a runner line reads.
INTEL = "x64"

REQUIRED_FIELDS = tuple(f.name for f in SCHEMA
                        if f.name != "record" and not f.optional)


class Surface(NamedTuple):
    """One declared surface, as the rules need it."""

    name: str
    tag_series: list
    paths: list
    script: str | None
    rollback: str | None
    spacing_minutes: int
    window: str
    auto: bool
    identity: str
    record: str
    #: Did the surface declare `window` itself, or is `window` above the
    #: fleet default it inherited (DRE-4450)? The window is the same kind of
    #: value either way — this only says where it came from, so the line can
    #: say "overriding the fleet default" and mean it.
    declared_window: bool = False
    #: The globs that never count as changed (DRE-5375): the surface's own
    #: `ignore`, or `DOCUMENTATION_IGNORE` when it declares none.
    ignore: tuple = DOCUMENTATION_IGNORE
    #: The caller directory whose `.nvmrc` names the script's Node (DRE-8463),
    #: or `""` when the surface declares none and gets no Node step.
    node_dir: str = ""
    #: The infra script the surface's `infra` object names (DRE-10151), or
    #: `""` when it declares none and the train starts no deploy.
    infra: str = ""
    #: The script a hand-dispatched rollback runs (DRE-10627), or `""` when
    #: the surface declares none and the train never rolls it back.
    rollback_script: str = ""
    #: The chip the surface's jobs need (DRE-11236): `x64`, `arm64`, or `""`
    #: when it declares none. Only `x64` changes where a job runs.
    arch: str = ""
    #: What the surface publishes (DRE-11823): one of `KINDS`, or `""` when
    #: it declares none and is never posted to Slack.
    kind: str = ""


class Channel(NamedTuple):
    """Where a `record: channel` surface's ref stands (DRE-3568): how far it
    trails the head and since when, and what the gate's latest run on the
    default branch says about whether promotion is coming.

    `behind` and `since` are `None` when they were not read — the receipt
    prints `unknown`/`none` for them, never a number nobody fetched.
    """

    state: str                     # current | advancing | blocked | unknown
    behind: int | None             # commits the ref trails the head by
    since: datetime | None         # the ref's commit date (aware, UTC)
    tag_sha: str | None
    head_sha: str | None
    gate_url: str | None           # the gate's latest run on the branch
    scenarios: tuple = ()          # failing scenario names, in log order
    detail: str = ""               # one clause for the human sentence

    def receipt(self) -> str:
        """The ONE machine-readable line, byte-stable — the console parses
        it, so every value is a single token and absent is `none`."""
        since = (self.since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                 if self.since else "none")
        behind = "unknown" if self.behind is None else str(self.behind)
        return (
            f"{CHANNEL_RECEIPT_TAG}: state={self.state} behind={behind} "
            f"since={since} tag={_short(self.tag_sha)} head={_short(self.head_sha)} "
            f"gate={self.gate_url or 'none'} "
            f"scenarios={','.join(self.scenarios) or 'none'}"
        )


def _short(sha: str | None) -> str:
    return sha[:7] if sha else "none"


class Decision(NamedTuple):
    """What the train does about one surface, and the plain sentence why."""

    act: str
    code: str
    reason: str
    tag: str | None = None
    #: The commit a `release` decision chose (DRE-3266) — the plan's, which
    #: the surface job checks out and hands the script as `RELEASE_SHA`.
    sha: str | None = None
    #: Where the channel stands, on a `record: channel` surface (DRE-3568) —
    #: what the second receipt line and the step summary are printed from.
    channel: Channel | None = None
    #: The minute this surface may next be released, when the no-op is one a
    #: timer can end — the spacing or the window (DRE-3559). `None` for every
    #: decision a person or the next CI completion owns. Timezone-aware.
    re_arm_at: datetime | None = None

    @property
    def ok(self) -> bool:
        """A no-op and a hold are the train working; only a refusal is red."""
        return self.act != REFUSE

    @property
    def releases(self) -> bool:
        return self.act == RELEASE

    def receipt(self, repo: str, surface_name: str, sha: str | None = None) -> str:
        """The ONE line this surface contributes to the run log."""
        if self.act == RELEASE and self.tag:
            at = f" at {sha[:7]}" if sha else ""
            return f"{TAG}: released {repo} {surface_name} as {self.tag}{at}"
        return f"{TAG}: {self.act} {repo} {surface_name} — {self.reason}"


class Checks(NamedTuple):
    """Green-at-SHA, as one answer plus the detail that names the check —
    and, since DRE-3263, what was read and what was ignored, so a run's log
    shows why it decided what it did."""

    state: str   # green | red | pending | absent
    detail: str
    read: tuple = ()      # the names of the gating check runs that counted
    ignored: tuple = ()   # (name, producing workflow path) for each ignored

    def describe(self) -> str:
        """One clause naming the checks read and the runs ignored, grouped
        by the workflow file that produced them — 148 names is not a line
        anyone reads, six file names is."""
        read = (f"read {len(self.read)} gating check runs: "
                + ", ".join(f"`{name}`" for name in self.read)
                if self.read else "read no gating check run")
        if not self.ignored:
            return f"{read}; ignored nothing"
        by_path: dict[str, int] = {}
        for _, path in self.ignored:
            by_path[path or "?"] = by_path.get(path or "?", 0) + 1
        files = ", ".join(f"{p.rsplit('/', 1)[-1]} ({n})"
                          for p, n in sorted(by_path.items()))
        return (f"{read}; ignored {len(self.ignored)} check runs the commit "
                f"did not trigger, from {files}")


#: What `plan()` assumes so that no surface with nothing to release ever reads
#: a check run. The surface's own job asks the checks API for real.
ASSUMED_GREEN = Checks("green", "assumed green — the surface's own job asks "
                                "the checks API before anything runs")


# ---------------------------------------------------------------------------
# The data
# ---------------------------------------------------------------------------

def load(path=None) -> dict:
    """Read a caller's `release.json`. Absent is an empty declaration, not an
    error: a repo with no surfaces has no train, and saying so beats crashing
    every push."""
    path = Path(path) if path else Path(DATA_PATH)
    if not path.is_file():
        return {"surfaces": {}}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def surface(name: str, data: dict) -> Surface:
    """One surface record → a `Surface`. Shape errors are `check_schema`'s to
    report; this only reads.

    A surface that declares no `window` inherits `FLEET_WINDOW` (DRE-4450) —
    never `always`, which would have made an omission mean "release at any
    hour" and is the one reading of a missing field that must not be silent.
    """
    declared = isinstance(data.get("window"), str) and bool(data.get("window"))
    ignore = data.get("ignore")
    return Surface(
        name=name,
        tag_series=list(data.get("tag_series") or []),
        paths=list(data.get("paths") or []),
        script=data.get("script"),
        rollback=data.get("rollback"),
        spacing_minutes=int(data.get("spacing_minutes") or 0),
        window=str(data["window"]) if declared else FLEET_WINDOW,
        auto=bool(data.get("auto")),
        identity=str(data.get("identity") or ""),
        record=str(data.get("record") or "tag"),
        declared_window=declared,
        ignore=(tuple(ignore) if isinstance(ignore, list)
                else DOCUMENTATION_IGNORE),
        node_dir=(data["node_dir"] if isinstance(data.get("node_dir"), str)
                  else ""),
        infra=_infra_script(data.get("infra")),
        rollback_script=(data["rollback_script"]
                         if isinstance(data.get("rollback_script"), str)
                         else ""),
        arch=data["arch"] if data.get("arch") in ARCHES else "",
        kind=data["kind"] if data.get("kind") in KINDS else "",
    )


def _infra_script(infra) -> str:
    """The `script` an `infra` object names, or `""`."""
    script = infra.get("script") if isinstance(infra, dict) else None
    return script.strip() if isinstance(script, str) else ""


def surfaces(data: dict) -> dict:
    """Every declared surface, in declaration order."""
    return {name: surface(name, entry)
            for name, entry in (data.get("surfaces") or {}).items()}


def check_schema(data, repo_root=None, repo: str = "") -> list:
    """Every problem with a `release.json`, each NAMING the field.

    A refusal that says "malformed" and stops is a refusal nobody can act on,
    so every message carries the surface and the field. `repo_root`, when
    given, also asks the caller whether the script each surface names is
    actually there — the commonest way this file goes wrong is a rename.
    `repo`, the caller's `owner/name`, is what a declared `sandbox` is held
    against (DRE-9831): the same organization, and not the caller itself.
    """
    problems: list[str] = []
    if not isinstance(data, dict) or not isinstance(data.get("surfaces"), dict):
        return [f"{DATA_PATH}: the top-level `surfaces` object is missing"]

    for name, entry in data["surfaces"].items():
        if not isinstance(entry, dict):
            problems.append(f"{name}: a surface must be an object")
            continue
        problems.extend(_check_surface(name, entry, repo_root))
    # The top-level `linear_pipelines` key: which surfaces write a Linear
    # release, and to which pipeline (release_linear.py). Absent is fine.
    problems.extend(release_linear.check(data))
    # The top-level `sandbox` key: the project's sandbox, read beside
    # production and never before it (DRE-9831). Absent is fine.
    if SANDBOX_KEY in data:
        problems.extend(f"{SANDBOX_KEY}: {said}" for said in
                        _sandbox_problems(data[SANDBOX_KEY], repo))
    return problems


def _sandbox_problems(slug, repo: str = "") -> list:
    """What is wrong with a declared `sandbox` (DRE-9831), unprefixed.

    A roster slug — a key of `config/repo-map.json`, read through
    `fleet_roster()` — whose repository is in the caller's own organization
    (DRE-9795) and is not the caller. With no `repo` the two checks against
    the caller cannot be asked, and are not: `plan` and the `schema` step
    always pass `--repo`.
    """
    if not isinstance(slug, str) or not slug:
        return ["must be a non-empty string naming the sandbox's roster slug, "
                "a key of config/repo-map.json"]
    try:
        roster = fleet_roster()
    except (OSError, ValueError) as err:
        return [f"names {slug}, but the roster could not be read — {err}"]
    full = roster.get(slug)
    if not isinstance(full, str) or "/" not in full:
        return [f"names {slug!r}, which config/repo-map.json does not "
                f"carry — a sandbox is named by its roster slug"]
    if repo:
        owner = repo.split("/")[0]
        if full.split("/")[0].casefold() != owner.casefold():
            return [f"names {slug} ({full}), outside the caller's organization "
                    f"{owner} — a sandbox lives in its project's own "
                    f"organization"]
        if full.casefold() == repo.casefold():
            return [f"names {slug}, which is the caller {repo} itself — a "
                    f"sandbox is a repository of its own"]
    return []


def sandbox_repo(data, repo: str = "") -> str:
    """The declared sandbox as `owner/name`, or `""` when the file declares
    none or declares one `check_schema` refuses."""
    if not isinstance(data, dict) or SANDBOX_KEY not in data:
        return ""
    if _sandbox_problems(data[SANDBOX_KEY], repo):
        return ""
    return fleet_roster()[data[SANDBOX_KEY]]


def _check_surface(name: str, entry: dict, repo_root=None) -> list:
    problems: list[str] = []

    def bad(field, said):
        problems.append(f"{name}.{field}: {said}")

    for field in REQUIRED_FIELDS:
        if field not in entry:
            bad(field, "is required and absent")
    for key in entry:
        if key not in {f.name for f in SCHEMA}:
            bad(key, "is not a field of the surface schema")

    series = entry.get("tag_series")
    if "tag_series" in entry and (
        not isinstance(series, list) or not series
        or not all(isinstance(g, str) and g for g in series)
    ):
        bad("tag_series", "must be a non-empty list of tag globs")

    paths = entry.get("paths")
    if "paths" in entry and (
        not isinstance(paths, list)
        or not all(isinstance(p, str) and p for p in paths)
    ):
        bad("paths", "must be a list of paths (`[]` means every commit)")

    ignore = entry.get("ignore")
    if "ignore" in entry and (
        not isinstance(ignore, list)
        or not all(isinstance(g, str) and g for g in ignore)
    ):
        bad("ignore", "must be a list of path globs (`[]` ignores nothing)")

    spacing = entry.get("spacing_minutes")
    if "spacing_minutes" in entry and (
        isinstance(spacing, bool) or not isinstance(spacing, int) or spacing < 0
    ):
        bad("spacing_minutes", "must be a whole number of minutes, zero or more")

    window = entry.get("window")
    if "window" in entry and not _window_ok(window):
        bad("window", f"must be `HH:MM-HH:MM PT` or `{WINDOW_ALWAYS}`, "
                      f"not {window!r}")

    if "auto" in entry and not isinstance(entry.get("auto"), bool):
        bad("auto", "must be true or false")

    identity = entry.get("identity")
    if "identity" in entry and (not isinstance(identity, str) or not identity):
        bad("identity", "must name the identity the script runs under")

    record = entry.get("record", "tag")
    if record not in RECORDS:
        bad("record", f"must be one of {', '.join(RECORDS)}")

    for field in ("script", "rollback"):
        value = entry.get(field)
        if value is not None and (not isinstance(value, str) or not value):
            bad(field, "must be a non-empty string or null")
        elif value is None and entry.get("auto") is True:
            bad(field, "may be null ONLY while `auto` is false")

    if record == "channel" and entry.get("script") is not None:
        bad("script", "a `channel` surface names no script — the release "
                      "train never runs one, another train advances the ref")

    script = entry.get("script")
    if repo_root and isinstance(script, str) and script:
        if not (Path(repo_root) / script).is_file():
            bad("script", f"names {script}, which this repository does not carry")

    # Optional, and checked exactly as `script` is (DRE-10627): a string or
    # null, and — when the caller is read — a file the caller carries.
    if "rollback_script" in entry:
        value = entry["rollback_script"]
        if value is not None and (not isinstance(value, str) or not value):
            bad("rollback_script", "must be a non-empty string or null")
        elif repo_root and value and not (Path(repo_root) / value).is_file():
            bad("rollback_script",
                f"names {value}, which this repository does not carry")

    # A null says on purpose that the script runs no Node (DRE-11490).
    if entry.get("node_dir") is not None:
        for said in _node_dir_problems(entry["node_dir"], repo_root):
            bad("node_dir", said)

    if "infra" in entry:
        for said in _infra_problems(entry["infra"], repo_root):
            bad("infra", said)

    if "arch" in entry:
        for said in _arch_problems(entry["arch"]):
            bad("arch", said)

    if "kind" in entry and not (isinstance(entry["kind"], str)
                                and entry["kind"] in KINDS):
        bad("kind", f"must be {release_slack.KINDS_SAID}, not {entry['kind']!r}")

    return problems


def _arch_problems(arch) -> list:
    """What is wrong with a surface's `arch` (DRE-11236), unprefixed: one of
    `ARCHES`, exactly. `schema` and the `arch` subcommand both read this."""
    if isinstance(arch, str) and arch in ARCHES:
        return []
    return [f"must be `x64` or `arm64`, not {arch!r}"]


def intel_note(name: str) -> str:
    """The one plain line printed for an x64 surface (DRE-11236), by the
    train's plan and by infra-deploy's `chip` job. It says where the job is
    sent and what happens where that service is missing; nothing here can
    tell whether RunsOn is installed in an organization, and nothing tries."""
    return (f"[{name}] needs an Intel machine: its job asks for Blacksmith's "
            "when the organization's switch names blacksmith and RunsOn's "
            "otherwise; where that service is not installed, the job waits for "
            "a machine and does not start")


def _infra_problems(infra, repo_root=None) -> list:
    """What is wrong with a surface's `infra` (DRE-10151), unprefixed: an
    object whose one key, `script`, names a file the caller carries."""
    if not isinstance(infra, dict):
        return ['must be an object `{"script": "<path>"}`']
    extra = sorted(k for k in infra if k != "script")
    if extra:
        return [f"carries {', '.join(extra)}, which is not a key of `infra` — "
                f"its one key is `script`"]
    script = infra.get("script")
    if not isinstance(script, str) or not script.strip():
        return ["must name its `script`, a non-empty path in this repository"]
    if repo_root and not (Path(repo_root) / script).is_file():
        return [f"names {script}, which this repository does not carry"]
    return []


def _node_dir_problems(node_dir, repo_root=None) -> list:
    """What is wrong with a surface's `node_dir` (DRE-8463), unprefixed.

    The value is printed into `$GITHUB_OUTPUT` and handed to the shared node
    action as a working directory, so it is one line, inside the caller, and
    — when the caller is read — a directory whose `.nvmrc` is actually there.
    """
    if not isinstance(node_dir, str) or not node_dir:
        return ["must be a non-empty string naming a directory in this "
                "repository, or null"]
    if not node_dir.isprintable():
        return ["must be one line of printable characters"]
    if PurePosixPath(node_dir).is_absolute():
        return [f"names {node_dir}, which is absolute — name it from the "
                f"repository root"]
    if ".." in PurePosixPath(node_dir).parts:
        return [f"names {node_dir}, which climbs out with `..`"]
    nvmrc = f"{node_dir.rstrip('/')}/.nvmrc"
    if repo_root and not (Path(repo_root) / nvmrc).is_file():
        return [f"names {node_dir}, but this repository carries no {nvmrc}"]
    return []


def _window_ok(window) -> bool:
    return isinstance(window, str) and (
        window == WINDOW_ALWAYS or bool(_WINDOW_RE.match(window))
    )


# ---------------------------------------------------------------------------
# Green-at-SHA
# ---------------------------------------------------------------------------

def read_checks(check_runs, workflow_runs=None) -> Checks:
    """One answer from a `commits/{sha}/check-runs` payload and the
    `actions/runs?head_sha=` record that says which of those runs gate.

    Only the GATING check runs are checks (DRE-3263): the classifier is the
    merge gate's, and the train excludes its own workflow on top. A FAILED
    or ABSENT gating check is a refusal, never a wait; a PENDING one is
    reported as pending and `decide()` makes it a no-op — nothing here ever
    waits. With no workflow-runs record at all nothing can be attributed,
    so nothing is ignored: fail closed, and the next train re-reads.
    """
    counted, ignored = gating_check_runs(
        list(check_runs or []), list(workflow_runs or []), IGNORED_WORKFLOWS)
    read = tuple(r.get("name") for r in counted)
    skipped = tuple((r.get("name"), path) for r, path in ignored)
    if not counted:
        return Checks("absent", "no gating check run has reported on the SHA",
                      read, skipped)

    failed = [r for r in counted
              if (r.get("status") == "completed"
                  and (r.get("conclusion") or "") not in GREEN_CONCLUSIONS)]
    if failed:
        return Checks("red", ", ".join(
            f"`{r.get('name')}` concluded {r.get('conclusion') or 'nothing'}"
            for r in failed), read, skipped)

    pending = [r for r in counted if r.get("status") != "completed"]
    if pending:
        return Checks("pending", ", ".join(
            f"`{r.get('name')}` is still {r.get('status')}" for r in pending),
            read, skipped)

    return Checks("green", f"{len(counted)} gating check runs green at the SHA",
                  read, skipped)


def _gh_lines(path: str, jq: str, what: str, sha: str, token=None) -> list:
    """`gh api --paginate` streamed one JSON object per line — a bare
    paginate concatenates whole pages into one unparseable blob. `token`,
    when given, is the GH_TOKEN this one read is made as."""
    out = subprocess.run(
        ["gh", "api", "--paginate", path, "--jq", jq],
        capture_output=True, text=True,
        env=None if token is None else {**os.environ, "GH_TOKEN": token},
    )
    if out.returncode != 0:
        raise RuntimeError(f"gh could not read {what} on {sha}: {out.stderr.strip()}")
    return [json.loads(line) for line in out.stdout.splitlines() if line.strip()]


def _unrecorded_suites(check_runs, workflow_runs) -> dict:
    """`{suite id: run id}` for each check suite no run in the record
    carries, whose check runs all name one and the same run in their
    `details_url` (DRE-11486). A suite with a check run that names no run,
    or whose check runs name more than one, is left out: it stays counted.
    A check run with no suite id is never here either."""
    recorded = {r.get("check_suite_id") for r in workflow_runs
                if r.get("check_suite_id") is not None}
    named: dict = {}
    for run in check_runs:
        suite = (run.get("check_suite") or {}).get("id")
        if suite is None or suite in recorded:
            continue
        m = merge_gate._RUN_URL_RE.search(run.get("details_url") or "")
        named.setdefault(suite, set()).add(m.group(1) if m else None)
    return {suite: next(iter(ids)) for suite, ids in named.items()
            if len(ids) == 1 and None not in ids}


def run_ids_to_read(check_runs, workflow_runs,
                    limit: int = DIRECT_RUN_READ_LIMIT) -> list:
    """The run ids `fetch_checks` reads directly (DRE-11486, case a — the
    listing left the run out): those named by unrecorded suites only, not
    already in the record, distinct, in the order first met, at most
    `limit`."""
    listed = {str(r.get("id")) for r in workflow_runs}
    wanted: list = []
    for run_id in _unrecorded_suites(check_runs, workflow_runs).values():
        if run_id not in listed and run_id not in wanted:
            wanted.append(run_id)
    return wanted[:limit]


def attributed_record(check_runs, workflow_runs, read_runs) -> list:
    """The workflow-runs record with one entry added per unrecorded suite
    whose owning run is known (DRE-11486): a copy of that run — its own
    `path` and `event` — whose `check_suite_id` is the CHECK RUN's suite id,
    so the classifier finds it by suite as it does every other run.

    The owner is the run the suite's check runs name in their `details_url`,
    looked up in the record (case b — listed under another suite id, which a
    run read back would report again, so adding it by its own id would
    match nothing) and then among `read_runs` (case a — left out of the
    listing). A suite whose owner is in neither adds nothing and stays
    counted. The record passed in is never edited."""
    record = list(workflow_runs)
    known = list(workflow_runs) + list(read_runs)
    for suite, run_id in _unrecorded_suites(check_runs, workflow_runs).items():
        owner = next((r for r in known if str(r.get("id")) == run_id), None)
        if owner is not None:
            record.append({**owner, "check_suite_id": suite})
    return record


def _gh_run(repo: str, run_id: str, sha: str, token=None):
    """One workflow run read directly, or None. Never raises: a read that
    fails, an answer that does not parse, or a run that is not on `sha`
    leaves its check runs counted, exactly as before DRE-11486. A refused
    read says so on stderr with GitHub's own words, so a hold it causes is
    never silent."""
    try:
        out = subprocess.run(
            ["gh", "api", f"repos/{repo}/actions/runs/{run_id}", "--jq",
             "{id, name, path, event, status, conclusion, check_suite_id, head_sha}"],
            capture_output=True, text=True,
            env=None if token is None else {**os.environ, "GH_TOKEN": token},
        )
    except OSError as error:
        print(f"{TAG}: WARNING could not read workflow run {run_id} on {sha} "
              f"({error}) — its check runs stay counted", file=sys.stderr)
        return None
    if out.returncode != 0:
        print(f"{TAG}: WARNING could not read workflow run {run_id} on {sha} "
              f"({(out.stderr or '').strip() or out.returncode}) — its check "
              "runs stay counted", file=sys.stderr)
        return None
    try:
        run = json.loads(out.stdout)
    except ValueError:
        return None
    if (not isinstance(run, dict) or str(run.get("id")) != str(run_id)
            or not sha or not str(run.get("head_sha") or "").startswith(sha)):
        return None
    return run


def fetch_checks(repo: str, sha: str, runs_token=None) -> Checks:
    """Green-at-SHA from GitHub, read ONCE: the check runs on the SHA and the
    workflow-runs record that ties each check suite to the workflow file and
    event that produced it — the two payloads the merge gate reads, in the
    same shapes. There is no loop and no wait; a pending answer is a pending
    answer.

    A check run whose suite no listed run carries is tied to the run its
    `details_url` names before the classifier reads the record (DRE-11486:
    two jobs of a scheduled Reconcile run held Portico's portals release
    4h 37m on 2026-12-18). That run is found in the listing, else read
    directly — at most `DIRECT_RUN_READ_LIMIT` reads per SHA. When every
    suite is listed, nothing more is read: still two `gh api` reads.

    `runs_token` makes the workflow-runs reads — the listing, and each run
    read directly — as another identity (DRE-10733): the merge gate's qa-bot
    token reads checks but holds no Actions access, and the gate's workflow
    token holds Actions access but not checks. None, the default, reads them
    all as the ambient GH_TOKEN, as before."""
    # per_page=100 on both: the default page of check runs is 30, and main's
    # head carries ~150, so the one logical read is two pages, not five.
    check_runs = _gh_lines(
        f"repos/{repo}/commits/{sha}/check-runs?per_page=100",
        ".check_runs[] | {name, status, conclusion, details_url, check_suite: {id: .check_suite.id}}",
        "the checks", sha)
    workflow_runs = _gh_lines(
        f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100",
        ".workflow_runs[] | {id, name, path, event, status, conclusion, check_suite_id}",
        "the workflow runs", sha, token=runs_token)
    read_runs = [run for run in (_gh_run(repo, run_id, sha, token=runs_token)
                                 for run_id
                                 in run_ids_to_read(check_runs, workflow_runs))
                 if run is not None]
    return read_checks(check_runs,
                       attributed_record(check_runs, workflow_runs, read_runs))


# ---------------------------------------------------------------------------
# The channel — where the ref stands, and what its gate says (DRE-3568)
# ---------------------------------------------------------------------------

def harness_failures(log_text) -> tuple:
    """`((scenario, "FAIL at <phase>"), …)` from a harness run's log, in the
    order the driver's `== harness summary ==` block lists them.

    Only the summary block is read: an error line above it quoting a
    scenario's name is not a verdict. `BLOCKED at <phase>` (DRE-3076, the
    sandbox case) counts as a failure to name — the run proved nothing.
    """
    if not log_text:
        return ()
    found: list = []
    in_summary = False
    for line in log_text.splitlines():
        if _HARNESS_SUMMARY_HEADER in line:
            in_summary = True
            continue
        if not in_summary:
            continue
        match = _HARNESS_FAILURE_RE.search(line)
        if match:
            found.append((match.group(1), match.group(2)))
    return tuple(found)


def _unit_hold(unit) -> tuple | None:
    """`(gate url or None, detail)` when the commit's own unit suite holds
    the channel (DRE-6993), else None.

    Running or queued is a wait — promote-channel starts again when it ends —
    and green is no hold. Red is a hold on the suite's run; no record, or a
    run that ended with no verdict (GitHub's `cancelled`), proves nothing,
    and the promotion refuses that too.
    """
    record = unit if isinstance(unit, dict) else {}
    status = record.get("status") or ""
    conclusion = record.get("conclusion") or ""
    url = record.get("html_url") or None
    if status and status != "completed":
        return None
    if status == "completed" and conclusion == "success":
        return None
    if status == "completed" and conclusion in UNIT_RED_CONCLUSIONS:
        return url, f"its own unit suite ({UNIT_GATE}) ended {conclusion}"
    if not record:
        return None, f"no {UNIT_GATE} push run is on record for it"
    return url, (f"its own unit suite ({UNIT_GATE}) proves nothing — "
                 f"status={status or 'none'}, conclusion={conclusion or 'none'}")


def read_channel(*, head, ref, compare, run, log_text=None,
                 unit=_UNIT_NOT_READ) -> Channel:
    """One `Channel` from the four reads — pure, so the fixture drives it.

    `ref` is `git/ref/tags/<channel>`'s object (`sha`), or None when the ref
    could not be read; `compare` is `compare/<channel>...<head>` slimmed to
    `status`, `ahead_by`, `base_sha`, `base_date`; `run` is the gate's latest
    run on the default branch (`status`, `conclusion`, `html_url`,
    `head_sha`), or None when there is none; `log_text` is that run's
    `--log-failed` output when it concluded anything but success.

    `unit` is that run's commit's own `tests.yml` push run (`status`,
    `conclusion`, `html_url`), or None when there is none on record
    (DRE-6993). It is read only where the gate is green past the channel,
    and NOT PASSING IT answers exactly as before it existed.

    The states, in the order they are decided:
      unknown    — the ref or the compare was not read (rule 1: never a green)
      current    — the ref is at the head, or the head is inside it
      advancing  — behind, and the gate is running, or green on a commit
                   PAST the channel whose own unit suite is green or still
                   running: promotion is coming
      blocked    — behind, and the gate's latest run failed or was cancelled,
                   or there is no run past the channel at all (the
                   Actions-budget-block shape: nothing is judging the head),
                   or the gate is green and that commit's own unit suite is
                   red, missing or ended with no verdict — `scenarios` is
                   then `unit-suite` and the gate link is the suite's run
    """
    if not ref or not isinstance(ref, dict) or not ref.get("sha"):
        return Channel(CHANNEL_UNKNOWN, None, None, None, head, None, (),
                       "the channel ref could not be read")
    tag_sha = ref["sha"]
    if not compare or not isinstance(compare, dict) or "ahead_by" not in compare:
        return Channel(CHANNEL_UNKNOWN, None, None, tag_sha, head, None, (),
                       "the compare against the head could not be read")

    behind = int(compare.get("ahead_by") or 0)
    if compare.get("status") in ("identical", "behind") or behind == 0:
        return Channel(CHANNEL_CURRENT, 0, None, tag_sha, head, None, (),
                       "the channel is at the head")

    since = _iso(compare.get("base_date"))
    if not run:
        return Channel(
            CHANNEL_BLOCKED, behind, since, tag_sha, head, None, (),
            f"no {CHANNEL_GATE} run on the default branch at all — nothing "
            f"is judging the {behind} commits since the channel")

    url = run.get("html_url")
    run_sha = run.get("head_sha") or ""
    status = run.get("status") or ""
    conclusion = run.get("conclusion") or ""
    if status != "completed":
        return Channel(
            CHANNEL_ADVANCING, behind, since, tag_sha, head, url, (),
            f"the gate is {status or 'not complete'} on {_short(run_sha)}")
    if conclusion == "success":
        if run_sha == tag_sha:
            return Channel(
                CHANNEL_BLOCKED, behind, since, tag_sha, head, url, (),
                f"the gate's latest run proved {_short(run_sha)}, the commit "
                f"the channel already sits on — no harness run has judged "
                f"any of the {behind} commits since")
        held = None if unit is _UNIT_NOT_READ else _unit_hold(unit)
        if held:
            unit_url, why = held
            return Channel(
                CHANNEL_BLOCKED, behind, since, tag_sha, head, unit_url or url,
                (UNIT_SUITE_SCENARIO,),
                f"the gate concluded success on {_short(run_sha)}, and {why}")
        return Channel(
            CHANNEL_ADVANCING, behind, since, tag_sha, head, url, (),
            f"the gate concluded success on {_short(run_sha)}")
    scenarios = tuple(name for name, _ in harness_failures(log_text))
    return Channel(
        CHANNEL_BLOCKED, behind, since, tag_sha, head, url, scenarios,
        f"the gate's latest run on the default branch concluded "
        f"{conclusion or 'nothing'} on {_short(run_sha)}")


def _iso(raw) -> datetime | None:
    """An API timestamp as an aware datetime, or None when it cannot be
    read — unreadable is absent, never a guess."""
    if not raw or not isinstance(raw, str):
        return None
    try:
        when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _gh_json(path: str, jq: str, what: str):
    """One `gh api` read as JSON — `None` when the resource is absent (a 404
    is "no such ref", not an error) and a `RuntimeError` on anything else,
    which the caller reports as UNKNOWN."""
    out = subprocess.run(
        ["gh", "api", path, "--jq", jq], capture_output=True, text=True)
    if out.returncode != 0:
        if "HTTP 404" in (out.stderr or ""):
            return None
        raise RuntimeError(f"gh could not read {what}: {out.stderr.strip()}")
    text = out.stdout.strip()
    return json.loads(text) if text else None


def default_branch_head(repo: str, branch: str) -> str:
    """The default branch's head from `git/ref/heads/<branch>` — one read.
    `promote-channel.yml` has no checkout of the branch at the moment it
    runs (it is triggered by a harness run on the CANDIDATE), so the promote
    path resolves the head it measures against here."""
    ref = _gh_json(f"repos/{repo}/git/ref/heads/{branch}", ".object | {sha}",
                   f"git/ref/heads/{branch}")
    if not ref or not ref.get("sha"):
        raise RuntimeError(f"git/ref/heads/{branch} could not be read")
    return ref["sha"]


def fetch_channel(repo: str, surface, head: str, gate_run=None,
                  default_branch: str = "main") -> Channel:
    """The channel's four reads, at most: the ref, the compare, the gate's
    run and — only when that run concluded anything but success — its log,
    or, only when it concluded success on a commit past the channel, that
    commit's own `tests.yml` push run (DRE-6993).
    Read-only, and every read is `gh`, so a test puts a fake on PATH.

    THE REF IS READ THROUGH THE API, NOT THE CHECKOUT'S TAGS, on purpose:
    `promote-channel.yml` reads `git/ref/tags/stable` and `compare/stable...`
    to decide whether to move the ref, and this row reads the same two
    records so the train's row and the promoter's receipt can never disagree
    about where `stable` is. It also makes the read independent of the
    checkout — a moving tag in a clone is a snapshot from checkout time
    (the train's checkout is fetch-depth 0 with `fetch-tags: false`), and
    the operator's command works from any checkout with no fetch first.

    BOTH RECEIPTS ANSWER THE SAME QUESTION. The train's plan and
    promote-channel measure against the DEFAULT BRANCH HEAD and name the
    branch's NEWEST gate run — never the candidate promote-channel was
    triggered on. Measured against the candidate, the receipt right after
    the 2026-09-10 12:13 PT promotion of b7e9e2c would have read `current
    behind=0 head=b7e9e2c` while main was already four ahead at 657651b
    with its gate running, and the console (which reads state from
    promote-channel's log and `behind` from a live tag-vs-main read) would
    have shown "4 behind · current". `gate_run` — the run that triggered
    promote-channel — is only the fallback when the branch's listing
    answers nothing; when it IS the newest run it is the one named anyway.
    """
    channel_ref = surface.tag_series[0] if surface.tag_series else "stable"
    ref = _gh_json(f"repos/{repo}/git/ref/tags/{channel_ref}",
                   ".object | {sha, type}", f"git/ref/tags/{channel_ref}")
    if not ref:
        return read_channel(head=head, ref=None, compare=None, run=None)
    compare = _gh_json(
        f"repos/{repo}/compare/{channel_ref}...{head}",
        "{status, ahead_by, behind_by, base_sha: .base_commit.sha, "
        "base_date: .base_commit.commit.committer.date}",
        f"compare/{channel_ref}...{head[:7]}")
    if not compare or not int(compare.get("ahead_by") or 0):
        return read_channel(head=head, ref=ref, compare=compare, run=None)

    fields = "{id, html_url, status, conclusion, head_sha, head_branch, event}"
    # `branch=<default>` so a PR-head run never reads as the branch's latest.
    run = _gh_json(
        f"repos/{repo}/actions/workflows/{CHANNEL_GATE}/runs"
        f"?branch={default_branch}&per_page=1",
        f".workflow_runs[0] | {fields}", f"the latest {CHANNEL_GATE} run")
    if not run and gate_run:
        run = _gh_json(f"repos/{repo}/actions/runs/{int(gate_run)}", fields,
                       f"run {gate_run}")
    log_text = None
    if run and run.get("status") == "completed" \
            and run.get("conclusion") in LOGGED_CONCLUSIONS:
        # The medic's proven path (red-main-repair.yml): the failed steps'
        # logs, which is where the driver's summary block is. Only a run that
        # RAN to a verdict has one — a cancelled run is `blocked: cancelled`
        # with no scenarios, and a log read that errored on it would degrade
        # the whole row to `unknown` until the next push.
        done = subprocess.run(
            ["gh", "run", "view", "--repo", repo, str(run.get("id")), "--log-failed"],
            capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(
                f"gh could not read the log of run {run.get('id')}: "
                f"{done.stderr.strip()}")
        log_text = done.stdout
    if run and run.get("status") == "completed" \
            and run.get("conclusion") == "success" \
            and run.get("head_sha") and run.get("head_sha") != ref.get("sha"):
        # DRE-6993: a green gate past the channel is promotion coming only if
        # that commit's own unit suite is green or still running — the
        # promotion refuses it otherwise. Its push run on the default branch,
        # the record promote-channel weighs; `null` when there is none.
        unit = _gh_json(
            f"repos/{repo}/actions/workflows/{UNIT_GATE}/runs"
            f"?head_sha={run['head_sha']}&branch={default_branch}"
            f"&event=push&per_page=1",
            ".workflow_runs[0] | if . then {id, html_url, status, conclusion} "
            "else null end",
            f"the {UNIT_GATE} run of {_short(run['head_sha'])}")
        return read_channel(head=head, ref=ref, compare=compare, run=run,
                            log_text=log_text, unit=unit)
    return read_channel(head=head, ref=ref, compare=compare, run=run,
                        log_text=log_text)


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------

def brake(raw=None) -> str | None:
    """`None` when the fleet is running; otherwise WHEN it was braked.

    Read through `intake_controls.hold()` on purpose — that function is
    already the tested reading of this switch, empty-string semantics and
    all, and a second reading is a brake with a hole in it.
    """
    raw = os.environ.get(ENV_HOLD, "") if raw is None else raw
    return intake_controls.hold(raw)


def decide(surface, now, newest_tag_at, lag_state, ci_green, brake, *,
           dispatched: bool = False, channel: Channel | None = None,
           documentation: tuple = ()) -> Decision:
    """The whole rule, as one answer with a plain sentence.

    `lag_state` is `"current"` or `"behind"` (this module's `lag_state()`
    computes it from the caller's git); `ci_green` is a `Checks` or a bare
    bool; `brake` is `None` or the date the fleet was braked. `dispatched` is
    the hand dispatch: it runs an `auto: false` surface and ignores the
    window, and it bypasses nothing else — not the brake, not the spacing,
    not green-at-SHA. `channel` is where a `record: channel` surface's ref
    stands (DRE-3568), read by `plan()`; `None` means nobody read it, which
    is UNKNOWN and never current.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError(
            "the release train reads a timezone-aware clock: a naive datetime "
            "cannot be converted to America/Los_Angeles, and a window read on "
            "the runner's UTC clock is the whole bug this rule exists to avoid"
        )
    local = now.astimezone(PT)

    if brake is not None:
        since = f" (set {brake})" if brake else " (no date set on the switch)"
        return Decision(
            HELD, "held",
            f"the fleet brake {ENV_HOLD} is set{since} — {surface.name} "
            f"releases nothing until it is cleared")

    if surface.record == "channel":
        return _channel_decision(surface, now, channel)

    if not surface.script:
        return Decision(
            NO_OP, "no-script",
            f"{surface.name} declares no script, so there is nothing to run")

    if not surface.auto and not dispatched:
        return Decision(
            NO_OP, "auto-false",
            f"{surface.name} is `auto: false` — it releases only on a hand "
            f"dispatch naming it")

    if lag_state == "current":
        return Decision(NO_OP, "current", current_reason(surface, documentation))

    if newest_tag_at is not None and surface.spacing_minutes > 0:
        elapsed = now - newest_tag_at
        if elapsed < timedelta(minutes=surface.spacing_minutes):
            # The FIRST WHOLE minute at which the spacing has elapsed
            # (DRE-3559). Run 34723138488 named 15:36 PT for a spacing that
            # ended at 15:36:xx — a run woken at the minute it was told would
            # have no-op'd all over again. Rounded up, the named minute is
            # always one at which a release may actually be cut.
            next_at = ceil_minute(
                newest_tag_at + timedelta(minutes=surface.spacing_minutes))
            minutes = max(0, int(elapsed.total_seconds() // 60))
            return Decision(
                NO_OP, "spacing",
                f"{surface.name} was released {minutes} minutes ago and its "
                f"spacing is {surface.spacing_minutes} minutes — the next "
                f"release may be cut at "
                f"{next_at.astimezone(PT):%H:%M} PT",
                re_arm_at=_spacing_re_arm(surface, next_at))

    if not dispatched and surface.window != WINDOW_ALWAYS:
        start, end = window_bounds(surface.window)
        if not in_window(surface.window, now):
            # Only an `auto: true` surface reaches here undispatched — an
            # `auto: false` one returned above — so the re-armed run, an
            # ordinary run, is one that would release it.
            return Decision(
                NO_OP, "window",
                f"the clock reads {local:%H:%M} PT and {surface.name}'s window "
                f"is {surface.window} ({window_note(surface)}) — this defers "
                f"to {start} PT",
                re_arm_at=next_window_open(surface.window, now))

    checks = ci_green if isinstance(ci_green, Checks) else (
        Checks("green", "the caller said so") if ci_green is True
        else Checks("red", "CI at the head SHA did not conclude success"))
    if checks.state == "pending":
        # The train is never stopped (DRE-3263): a gating check still running
        # is not waited for. The commit is not ready, this run leaves without
        # it, and the run CI completion triggers picks it up.
        return Decision(
            NO_OP, "ci-pending",
            f"{surface.name} is not ready — {checks.detail}; the next run "
            f"takes it ({checks.describe()})")
    if checks.state != "green":
        return Decision(REFUSE, f"ci-{checks.state}", _ci_refusal(checks))

    # The checks detail rides along on purpose: the matrix pass asks with CI
    # ASSUMED green, and a plan line that claimed the checks API had answered
    # would be the one sentence in this file that is not true.
    said = checks.detail if checks is ASSUMED_GREEN else (
        f"{checks.detail}; {checks.describe()}")
    # The window's origin rides on the RELEASE line too (DRE-4450): a surface
    # whose window is open never no-ops on it — and one on the `always`
    # default never no-ops at all (DRE-5266) — so this is the only line that
    # can say where its window came from.
    override = f" — its window {surface.window} is {window_note(surface)}"
    return Decision(
        RELEASE, "release",
        f"{surface.name} is behind and the spacing has elapsed — releasing "
        f"({said}){override}")


def _channel_decision(surface, now, channel: Channel | None) -> Decision:
    """The channel row (DRE-3568): a no-op whose code carries the channel's
    state and whose sentence says where it is — still never run.

    The tail clause is the same on every branch on purpose: "the release
    train never runs a `channel` surface" is the sentence the document and
    the standard make, and the row reports; it does not promote.
    """
    series = ", ".join(surface.tag_series) or "its series"
    never = (f"another train advances {series} — the release train never "
             f"runs a `channel` surface")
    if channel is None:
        channel = Channel(CHANNEL_UNKNOWN, None, None, None, None, None, (),
                          "nobody read the channel")
    if channel.state == CHANNEL_UNKNOWN:
        return Decision(
            NO_OP, "channel-unknown",
            f"{surface.name} could not be read — {channel.detail}; UNKNOWN is "
            f"not current and not advancing ({never})",
            channel=channel)
    if channel.state == CHANNEL_CURRENT:
        return Decision(
            NO_OP, "channel-current",
            f"{surface.name} is current: {series} is at the head "
            f"{_short(channel.head_sha)} ({never})",
            channel=channel)

    behind = (f"{series} at {_short(channel.tag_sha)} is {channel.behind} commits "
              f"behind {_short(channel.head_sha)}")
    if channel.since is not None:
        # The tag's COMMIT date: how old the code the channel serves is, and a
        # lower bound on how long it has sat there — not the moment it fell
        # behind, which nothing records.
        behind += (f"; that commit dates from "
                   f"{channel.since.astimezone(PT):%Y-%m-%d %H:%M} PT, "
                   f"{_for(now - channel.since)} ago")
    gate = f" ({channel.gate_url})" if channel.gate_url else ""
    if channel.state == CHANNEL_ADVANCING:
        return Decision(
            NO_OP, "channel-advancing",
            f"{surface.name} is behind but promotion is coming: {behind}; "
            f"{channel.detail}{gate} ({never})",
            channel=channel)
    scenarios = (": " + ", ".join(channel.scenarios)
                 if channel.scenarios else "")
    return Decision(
        NO_OP, "channel-blocked",
        f"{surface.name} is BLOCKED: {behind} — {channel.detail}{gate}"
        f"{scenarios} ({never})",
        channel=channel)


def _for(elapsed: timedelta) -> str:
    """`11 hours` / `3 days` — the unit a human would have used, the
    `cron_clock.elapsed_days` reading."""
    hours = max(0.0, elapsed.total_seconds() / 3600)
    if hours >= 48:
        value, unit = hours / 24, "day"
    else:
        value, unit = hours, "hour"
    shown = f"{value:.0f}"
    return f"{shown} {unit}" + ("" if shown == "1" else "s")


def channel_warns(decision: Decision) -> bool:
    """Which channel decisions raise a `::warning::` and a step summary:
    blocked and unknown. Current and advancing are the channel working."""
    return decision.code in ("channel-blocked", "channel-unknown")


def _ci_refusal(checks: Checks) -> str:
    if checks.state == "absent":
        return ("no gating check has run on the SHA, and an absent check is a "
                f"refusal, never a wait — no check proves this commit "
                f"({checks.describe()})")
    return f"CI at the SHA is not green: {checks.detail} ({checks.describe()})"


def window_note(surface) -> str:
    """Where this surface's window came from, as the clause its lines carry
    (DRE-4450). One sentence with three readings, and the train says which:
    the fleet default inherited, the fleet default declared anyway, or the
    surface's own overriding it. A declared window equal to the default
    overrides nothing (DRE-5266), so it is never called an override."""
    if surface.declared_window and surface.window != FLEET_WINDOW:
        return f"its own, overriding the fleet default {FLEET_WINDOW}"
    if surface.declared_window:
        return "the fleet default, declared by the surface as well"
    return "the fleet default, declared once in the train"


def window_bounds(window: str):
    """(`start`, `end`) as `HH:MM` strings."""
    if window == WINDOW_ALWAYS:
        return "00:00", "24:00"
    match = _WINDOW_RE.match(window)
    if not match:
        raise ValueError(f"not a window: {window!r}")
    a, b, c, d = match.groups()
    return f"{a}:{b}", f"{c}:{d}"


def in_window(window: str, now: datetime) -> bool:
    """Is the PT wall clock inside the surface's hours?

    A window that reads backwards (`21:00-07:00 PT`) wraps midnight — the
    natural reading, and the only one that does not silently mean "never".
    """
    if window == WINDOW_ALWAYS:
        return True
    start, end = window_bounds(window)
    local = now.astimezone(PT)
    clock = f"{local:%H:%M}"
    if start <= end:
        return start <= clock < end
    return clock >= start or clock < end


# ---------------------------------------------------------------------------
# The re-arm (DRE-3559) — the minute a no-op names, and the one run it wakes
# ---------------------------------------------------------------------------

def ceil_minute(when: datetime) -> datetime:
    """`when` rounded UP to a whole minute, in UTC. Done in UTC on purpose:
    arithmetic on a `ZoneInfo` datetime is wall-clock arithmetic, which is
    wrong by an hour across a DST change."""
    at = when.astimezone(timezone.utc)
    whole = at.replace(second=0, microsecond=0)
    return whole if whole == at else whole + timedelta(minutes=1)


def next_window_open(window: str, after: datetime) -> datetime | None:
    """The first moment strictly after `after` at which `window` opens, on the
    America/Los_Angeles WALL clock, returned in UTC. Built from the local date
    plus the window's start rather than by adding hours, so 07:00 PT the
    morning after a DST change is 07:00 PT and not 06:00 or 08:00."""
    if window == WINDOW_ALWAYS:
        return None
    start, _ = window_bounds(window)
    hour, minute = (int(part) for part in start.split(":"))
    day = after.astimezone(PT).date()
    for ahead in range(3):
        on = day + timedelta(days=ahead)
        opens = datetime(on.year, on.month, on.day, hour, minute, tzinfo=PT)
        if opens > after:
            return opens.astimezone(timezone.utc)
    return None


def _spacing_re_arm(surface, ready: datetime) -> datetime | None:
    """The re-arm for a spacing no-op: the minute the spacing ends, or the
    window's next open when that minute falls outside the window — re-arming
    for a minute the window refuses would only buy a window no-op. Nothing
    for an `auto: false` surface: the re-armed run is an ordinary run, which
    skips it, and a person owns a hand dispatch."""
    if not surface.auto:
        return None
    if not in_window(surface.window, ready):
        return next_window_open(surface.window, ready)
    return ready


def _pt_minute(when: datetime) -> str:
    return f"{when.astimezone(PT):%H:%M} PT"


def iso_utc(when: datetime) -> str:
    """The `not_before` input's shape: `YYYY-MM-DDTHH:MM:SSZ`."""
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_not_before(raw) -> datetime | None:
    """The `not_before` input as an aware UTC datetime, or `None` when it is
    empty, malformed or naive — a naive time cannot be placed on any clock."""
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        return None
    if at.tzinfo is None or at.utcoffset() is None:
        return None
    return at.astimezone(timezone.utc)


def wait_bound_minutes(data) -> int:
    """How long a re-armed run may wait: the largest `spacing_minutes` among
    the surfaces that can re-arm (`auto: true`, `record: tag`), plus
    `WAIT_SLACK_MINUTES`, never above `WAIT_CEILING_MINUTES`."""
    spacings = []
    for entry in ((data or {}).get("surfaces") or {}).values():
        if not isinstance(entry, dict) or entry.get("auto") is not True:
            continue
        if (entry.get("record") or "tag") != "tag":
            continue
        spacing = entry.get("spacing_minutes")
        if isinstance(spacing, int) and not isinstance(spacing, bool):
            spacings.append(max(0, spacing))
    return min(max(spacings, default=0) + WAIT_SLACK_MINUTES,
               WAIT_CEILING_MINUTES)


class ReArm(NamedTuple):
    """What the plan does about re-arming: the minute (the earliest any
    surface named), whether it is dispatched, and the clause every re-arming
    surface's line gains."""

    at: datetime | None
    dispatch: bool
    note: str


def re_arm_plan(planned, *, now: datetime, bound_minutes: int) -> ReArm:
    """ONE re-arm per run, for the earliest minute any surface named. The
    re-armed run decides every surface afresh, and re-arms again for the next
    one if it must — so one dispatch per run is enough and never a fan-out.
    A minute further away than the wait bound is not dispatched: a sleeping
    run holds a runner the whole time, and the line says what wakes the train
    instead."""
    wanted = [d.re_arm_at for _, d in planned if d.re_arm_at is not None]
    if not wanted:
        return ReArm(None, False, "")
    at = min(wanted)
    when = _pt_minute(at)
    if at <= now:
        return ReArm(at, False, f"not re-armed: {when} has already passed")
    if at - now > timedelta(minutes=bound_minutes):
        return ReArm(
            at, False,
            f"not re-armed: {when} is more than the {bound_minutes}-minute "
            f"wait a re-armed run may hold a runner for — the next CI "
            f"completion on the default branch or the stub's own morning "
            f"cron wakes the train")
    return ReArm(at, True, f"re-armed for {when}")


class ArmedRun(NamedTuple):
    """A run still waiting for its minute: when it wakes, and where to read it."""

    at: datetime
    url: str


_WAIT_JOB_MINUTE = re.compile(rf"{WAIT_JOB_PREFIX} (\S+)")


def armed_run(runs, not_before: str, own_run_id=None, *,
              or_earlier: bool = False,
              now: datetime | None = None) -> ArmedRun | None:
    """An in-flight run already armed for `not_before`, found by the minute in
    its wait job's name — the COLLAPSE rule for re-arms: two no-ops inside one
    spacing window name the same minute, and the second finds the first's run
    waiting. The asking run is never its own answer: a re-armed run that must
    re-arm again is still in flight, and would otherwise read itself as the
    run already waiting.

    `or_earlier` (DRE-12975, `ONE_WAIT_REPOS`) also takes a run that wakes
    before `not_before`, the first to wake when there are several. It decides
    every surface afresh, and re-arms for the exact minute if one still holds.
    Only a run whose wait is unfinished counts then: one that has moved on to
    deciding may have read the default branch already. And one that is
    `STUCK_AFTER_MINUTES` past its minute at `now` is stuck, not waiting."""
    wanted = parse_not_before(not_before)
    stuck = (now or _now()) - timedelta(minutes=STUCK_AFTER_MINUTES)
    waiting = []
    for run in runs or ():
        if run.get("status") == "completed":
            continue
        if own_run_id and str(run.get("id")) == str(own_run_id):
            continue
        for name in run.get("unfinished" if or_earlier else "jobs") or ():
            named = _WAIT_JOB_MINUTE.search(name or "")
            at = parse_not_before(named.group(1)) if named else None
            if at is None or wanted is None:
                continue
            if at == wanted or (or_earlier and stuck <= at < wanted):
                waiting.append(ArmedRun(at, run.get("html_url") or "an in-flight run"))
    return min(waiting, key=lambda armed: armed.at, default=None)


_NOT_BEFORE_INPUT = re.compile(r"^\s+not_before\s*:", re.M)


def stub_declares_not_before(text: str) -> bool:
    """Does the caller's stub declare the `not_before` dispatch input? Read as
    text, not YAML — the plan runs on a bare `python3` with no PyYAML, and a
    false positive is caught anyway by the API's 422."""
    return bool(_NOT_BEFORE_INPUT.search(text or ""))


def caller_workflow_path(workflow_ref: str) -> str:
    """The caller's stub, from `GITHUB_WORKFLOW_REF`
    (`owner/repo/.github/workflows/x.yml@refs/heads/main`) — in a reusable
    workflow that context is the CALLER's, which is the file to dispatch."""
    match = re.match(r"^[^/]+/[^/]+/(.+?)@", workflow_ref or "")
    return match.group(1) if match else TRAIN_WORKFLOW


def re_arm_failure(detail: str) -> str:
    """A refused dispatch as the one clause the line gains. Never a failure:
    the no-op stands and the next trigger still comes."""
    text = " ".join(str(detail or "").split())
    if "not accessible by integration" in text or "HTTP 403" in text:
        reason = (f"{LACKS_ACTIONS_WRITE} — the train's token cannot dispatch "
                  f"it (standards/release-train.md)")
    elif "Unexpected inputs" in text:
        reason = (f"{LACKS_NOT_BEFORE} — its workflow_dispatch declares no "
                  f"`not_before` input (standards/release-train.md)")
    else:
        reason = f"the dispatch failed: {text[:300] or 'no reason given'}"
    return f"re-arm skipped: {reason}"


def wait_seconds(raw, now: datetime, bound_minutes: int):
    """(seconds to sleep, the line to print) for a re-armed run's wait. A
    minute already past, or one that cannot be read, is no wait at all — the
    ordinary decision runs straight away and decides for itself."""
    at = parse_not_before(raw)
    if at is None:
        return 0, (f"{TAG}: not_before {raw!r} is not a UTC time — going "
                   f"straight on to the ordinary decision")
    remaining = (at - now).total_seconds()
    when = _pt_minute(at)
    if remaining <= 0:
        return 0, (f"{TAG}: re-armed for {when}, which has passed — going "
                   f"straight on to the ordinary decision")
    bound = bound_minutes * 60
    if remaining > bound:
        return bound, (
            f"{TAG}: re-armed for {when}, more than the {bound_minutes}-minute "
            f"bound away — waiting {bound_minutes} minutes, and the decision "
            f"after it re-arms again if it must")
    return remaining, (
        f"{TAG}: re-armed for {when} — waiting {int(remaining)} seconds, then "
        f"the ordinary decision (green-at-SHA, the spacing, the window, the "
        f"brake; nothing bypassed)")


def fetch_armed_runs(repo: str, workflow: str) -> list:
    """The caller stub's in-flight dispatched runs, each with its job names and
    the names of the unfinished ones — at most twenty runs and one jobs read
    each, and in practice none or one.
    A `RuntimeError` when unreadable; the caller dispatches anyway."""
    name = workflow.rsplit("/", 1)[-1]
    runs = _gh_json(
        f"repos/{repo}/actions/workflows/{name}/runs"
        f"?event=workflow_dispatch&per_page=20",
        '[.workflow_runs[] | select(.status != "completed") '
        '| {id, status, html_url}]',
        "the train's dispatched runs") or []
    out = []
    for run in runs:
        jobs = _gh_json(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100",
                        "[.jobs[] | {name, status}]",
                        f"the jobs of run {run['id']}") or []
        out.append({**run, "jobs": [job["name"] for job in jobs],
                    "unfinished": [job["name"] for job in jobs
                                   if job.get("status") != "completed"]})
    return out


def dispatch_re_arm(repo: str, workflow: str, ref: str, not_before: str) -> None:
    """Dispatch the caller's stub once for `not_before`, under the train's own
    token (`GH_TOKEN`, the stub's `actions: write`). A `workflow_dispatch` is
    one of the two events a `GITHUB_TOKEN` may create a run with. No `surface`:
    the re-armed run is an ordinary run and bypasses nothing. A `RuntimeError`
    carrying GitHub's answer on refusal."""
    name = workflow.rsplit("/", 1)[-1]
    done = subprocess.run(
        ["gh", "workflow", "run", name, "--repo", repo, "--ref", ref,
         "-f", f"not_before={not_before}"],
        capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip()
                           or f"gh workflow run exited {done.returncode}")


class Woken(NamedTuple):
    """Where a re-armed run's walk starts once it has woken (DRE-3791): the
    head, the line the run prints, and a warning when the tip could not be
    re-read and the run walks from its dispatch-time commit instead."""

    head: str
    line: str
    warning: str = ""


def branch_tip(repo_root, branch: str) -> str:
    """The branch's tip on `origin` NOW, with the checkout moved to it.

    The `+` is load-bearing: actions/checkout has already forced
    `refs/remotes/origin/<branch>` back to the event's sha, and this puts it
    where `origin` says it is. The checkout moves too, detached, so the
    caller's `release.json` and stub are read at the commit the walk starts
    from rather than the dispatch-time tree. A `RuntimeError` on any failure.
    """
    ref = f"refs/remotes/origin/{branch}"
    _git(repo_root, "fetch", "--quiet", "--no-tags", "origin",
         f"+refs/heads/{branch}:{ref}")
    tip = _git(repo_root, "rev-parse", "--verify", f"{ref}^{{commit}}")
    _git(repo_root, "checkout", "--quiet", "--detach", tip)
    return tip


def wake_head(repo_root, branch: str, dispatched_at: str, not_before) -> Woken:
    """A re-armed run's head, re-read when it wakes (DRE-3791).

    `dispatched_at` is the head the run was handed — its `GITHUB_SHA`, fixed
    when the re-arm dispatched it, possibly half an hour and several merges
    ago. The walk starts from `branch`'s tip as `origin` has it now, so a
    merge that went green while the run slept is a candidate like any other.
    Unreadable is never a silent stale walk: the run walks from
    `dispatched_at` and says so as a warning — the train is never stopped,
    and the green commit it does have still goes."""
    at = parse_not_before(not_before)
    armed = f"re-armed for {_pt_minute(at)}" if at else "re-armed"
    short = dispatched_at[:7]
    try:
        tip = branch_tip(repo_root, branch)
    except RuntimeError as err:
        text = (f"a {armed} run woke and could not re-read {branch}'s head "
                f"({' '.join(str(err).split())[:300]}) — walking from {short}, "
                f"the commit it was dispatched at; a merge since then waits "
                f"for the next trigger")
        return Woken(dispatched_at, f"{TAG}: {text}", text)
    if tip == dispatched_at:
        return Woken(tip, (f"{TAG}: {armed} and woke — {branch}'s head is "
                           f"still {short}, the commit it was dispatched at; "
                           f"walking from it"))
    return Woken(tip, (f"{TAG}: {armed} and woke — {branch}'s head is now "
                       f"{tip[:7]}, not {short} as when it was dispatched; "
                       f"walking from {tip[:7]} (DRE-3791)"))


# ---------------------------------------------------------------------------
# The fleet roster — the readers the groomer and Nightly Watch use
# ---------------------------------------------------------------------------
#
# The fleet wake-up these were written for (DRE-4450) is retired (DRE-6052);
# the groomer's lookup legs (`wake-owners`) and Nightly Watch still read the
# roster through them.

#: Opens every line `wake-owners` prints. NOT `TAG`: these lines are about
#: repos rather than surfaces, and the console parses `release-train:` lines
#: as a surface's decision. In parentheses for the reason
#: `CHANNEL_RECEIPT_TAG` gives: a log line, not an act.
FLEET_TAG = ("fleet-roster")

#: The roster — the same snapshot the relay routes on and `validate_card.py`
#: derives `VALID_SLUGS` from. Never a list in a workflow file: a repo
#: onboarded into the map is read with no second edit.
FLEET_MAP = ROOT / "config" / "repo-map.json"


def fleet_roster(path=None, owner: str | None = None) -> dict:
    """The roster, `slug -> owner/repo`, optionally narrowed to one owner.

    Narrowed because an App installation token is scoped to ONE installation
    and this fleet spans three owners, so a reader of the whole fleet runs
    once per owner with that owner's token (premortem Q1/Q2).
    """
    with open(path or FLEET_MAP, encoding="utf-8") as fh:
        roster = json.load(fh)
    if owner:
        roster = {slug: repo for slug, repo in roster.items()
                  if repo.split("/")[0] == owner}
    return roster


def fleet_owners(roster: dict) -> list:
    """Every owner in the roster, sorted — one matrix leg per owner."""
    return sorted({repo.split("/")[0] for repo in roster.values()})


# ---------------------------------------------------------------------------
# The sandbox — a check beside production, never a stage before it (DRE-9831)
# ---------------------------------------------------------------------------

class Sandbox(NamedTuple):
    """Where a project's sandbox stands: one of `SANDBOX_STATES`, the head
    it was read at (`None` when that was never read) and one clause why."""

    repo: str
    state: str
    sha: str | None
    detail: str

    def line(self, caller: str) -> str:
        """The ONE line a plan prints for the sandbox, after every surface."""
        return (f"{TAG}: sandbox {caller} {self.repo} — {self.state} at "
                f"{_short(self.sha)}: {self.detail}; {SANDBOX_BESIDE}")


def read_sandbox(workflow_runs) -> tuple:
    """`(state, detail)` from the `actions/runs?head_sha=` record of the
    sandbox's head. Only runs the push triggered count, and a run of a
    workflow in `IGNORED_WORKFLOWS` (the critic, the train's own stub) is
    skipped — the same exclusions green-at-SHA makes for a surface."""
    counted = [run for run in workflow_runs or []
               if isinstance(run, dict) and run.get("event") == "push"
               and run.get("path") not in IGNORED_WORKFLOWS]
    if not counted:
        return "absent", "no push run has reported on the head"

    def named(run):
        return run.get("name") or run.get("path") or "?"

    red = [run for run in counted
           if run.get("status") == "completed"
           and (run.get("conclusion") or "") not in GREEN_CONCLUSIONS]
    if red:
        return "red", ", ".join(
            f"`{named(run)}` concluded {run.get('conclusion') or 'nothing'}"
            for run in red)
    pending = [run for run in counted if run.get("status") != "completed"]
    if pending:
        return "pending", ", ".join(
            f"`{named(run)}` is still {run.get('status') or 'unreported'}"
            for run in pending)
    return "green", f"{len(counted)} push runs green at the head"


def _sandbox_gh(path: str, token: str):
    """One `gh api` read of the sandbox, as JSON, with `token` as its
    `GH_TOKEN` — never the caller's, which reaches only the caller."""
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True,
                         env={**os.environ, "GH_TOKEN": token})
    if out.returncode != 0:
        raise RuntimeError(f"gh could not read {path}: {out.stderr.strip()}")
    return json.loads(out.stdout)


def fetch_sandbox(sandbox: str, token: str | None = None) -> Sandbox:
    """The sandbox's stage, from three reads at most: the repository (for
    `default_branch`), that branch's head commit, and the workflow runs on
    it. Never raises: no token, or any read that fails, is `unknown` with
    the reason — never a green."""
    if token is None:
        token = os.environ.get(SANDBOX_TOKEN_ENV, "")
    if not token.strip():
        return Sandbox(sandbox, "unknown", None, SANDBOX_NO_TOKEN)
    sha = None
    try:
        branch = _sandbox_gh(f"repos/{sandbox}", token)["default_branch"]
        sha = _sandbox_gh(f"repos/{sandbox}/commits/{branch}", token)["sha"]
        runs = _sandbox_gh(
            f"repos/{sandbox}/actions/runs?head_sha={sha}&per_page=100",
            token).get("workflow_runs")
    except Exception as err:  # noqa: BLE001 — a report never fails a run
        # `gh` may say several lines; the sandbox line is ONE.
        return Sandbox(sandbox, "unknown", sha,
                       " ".join(str(err).split()) or type(err).__name__)
    state, detail = read_sandbox(runs)
    return Sandbox(sandbox, state, sha, detail)


# ---------------------------------------------------------------------------
# The caller's git — the newest tag, and what has changed since it
# ---------------------------------------------------------------------------

def _git(repo_root, *args, check=True) -> str:
    done = subprocess.run(["git", "-C", str(repo_root), *args],
                          capture_output=True, text=True)
    if check and done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


def newest_tag(repo_root, series):
    """(tag, when) — the newest tag across ALL the globs, or (None, None).

    Across all of them, because a surface that was renamed keeps its legacy
    glob and the deployment record is whichever tag is newest, not whichever
    glob was written first.
    """
    listing = _git(repo_root, "for-each-ref", "--sort=-creatordate",
                   "--format=%(refname:short)%09%(creatordate:iso-strict)",
                   "refs/tags")
    for line in listing.splitlines():
        name, _, when = line.partition("\t")
        if any(fnmatch.fnmatch(name, glob) for glob in series):
            return name, (datetime.fromisoformat(when) if when else None)
    return None, None


def _pathspec(paths, ignore) -> list:
    """The surface's paths, then each ignored glob as a git exclusion — with
    no paths the exclusions apply against the whole tree."""
    return [*paths, *(f":(exclude,glob){glob}" for glob in ignore)]


def lag_state(repo_root, tag, sha, paths, ignore=DOCUMENTATION_IGNORE) -> str:
    """`"behind"` when the surface owes a release, `"current"` when it does not.

    No tag at all is BEHIND — the first release of a surface is exactly the
    case a "nothing changed" reading would silently swallow.

    A SHA the newest tag already CONTAINS is current (DRE-3263): the
    CI-completion trigger hands the train the commit CI ran on, which is
    older than the newest tag whenever a slow CI on X finishes after Y was
    released. `diff Y..X` is non-empty in the reverse direction and would
    read X as behind — and tag backwards.

    A change matching `ignore` never counts (DRE-5375): by default that is
    documentation, so a surface whose only changes since its tag are notes
    reads current. git does the matching, through `_pathspec`.
    """
    if not tag:
        return "behind"
    if tag_contains(repo_root, tag, sha):
        return "current"
    args = ["diff", "--name-only", f"{tag}..{sha}"]
    spec = _pathspec(paths, ignore)
    if spec:
        args += ["--", *spec]
    return "behind" if _git(repo_root, *args) else "current"


def tag_contains(repo_root, tag, sha) -> bool:
    """True when `tag` contains `sha` — `sha` is the tag's commit or one of
    its ancestors. A commit the checkout does not hold is not contained."""
    contained = subprocess.run(
        ["git", "-C", str(repo_root), "merge-base", "--is-ancestor", sha, tag],
        capture_output=True, text=True,
    )
    return contained.returncode == 0


def ignored_changes(repo_root, tag, sha, paths, ignore=DOCUMENTATION_IGNORE) -> tuple:
    """The files under `paths` changed from `tag` to `sha` that `ignore`
    kept from counting — what a `current` line names, so "only
    documentation changed" is said with the files, never assumed."""
    if not tag or not ignore:
        return ()
    args = ["diff", "--name-only", f"{tag}..{sha}"]
    every = _git(repo_root, *args, *(["--", *paths] if paths else []))
    counted = _git(repo_root, *args, "--", *_pathspec(paths, ignore))
    kept = set(counted.splitlines())
    return tuple(f for f in every.splitlines() if f and f not in kept)


def current_reason(surface, documentation=()) -> str:
    """The `current` no-op's sentence. With `documentation` — the files
    `ignored_changes` found — it says only documentation changed and names
    up to `DOCUMENTATION_NAMED` of them."""
    where = ", ".join(surface.paths) or "the whole repository"
    if not documentation:
        return (f"{surface.name} reads current: nothing under {where} has "
                f"changed since its newest tag")
    named = ", ".join(documentation[:DOCUMENTATION_NAMED])
    if len(documentation) > DOCUMENTATION_NAMED:
        named += ", …"
    return (f"{surface.name} reads current: only documentation changed under "
            f"{where} since its newest tag ({len(documentation)} file(s): "
            f"{named})")


def tag_is_annotated(repo_root, tag) -> bool:
    return _git(repo_root, "cat-file", "-t", tag, check=False) == "tag"


def tag_target(repo_root, tag) -> str:
    return _git(repo_root, "rev-list", "-n", "1", tag, check=False)


# ---------------------------------------------------------------------------
# The walk — ready is a commit, not the head (DRE-3266)
# ---------------------------------------------------------------------------

class Skipped(NamedTuple):
    """One candidate the walk stepped past, and why."""

    sha: str
    state: str    # pending | red | absent
    detail: str

    def describe(self) -> str:
        return f"{self.sha[:7]} ({self.detail})"


class Walk(NamedTuple):
    """What the walk found: the commit it chose (or none), its checks, every
    commit it stepped past in order, and whether it ran out of candidates
    (`exhausted`) or out of bound."""

    chosen: str | None
    checks: Checks | None
    skipped: tuple
    read: int
    exhausted: bool

    @property
    def pending(self) -> list:
        return [s for s in self.skipped if s.state == "pending"]

    @property
    def failed(self) -> list:
        return [s for s in self.skipped if s.state != "pending"]


def candidates(repo_root, head, tag, bound=WALK_BOUND):
    """The first-parent line from `head` back to (and excluding) the commit
    `tag` points at, newest first, at most `bound` of them — and whether
    more remain beyond the bound.

    The caller's own git, not the commits API: the checkout is fetch-depth
    0, `--first-parent` is exact (a merge's branch commits are not commits
    ON the default branch), and `tag..head` excludes the tag's ancestry —
    none of which `GET commits?sha=` can do. No tag means every first-parent
    commit is a candidate, bounded the same way.
    """
    rev = f"{tag}..{head}" if tag else head
    listing = _git(repo_root, "rev-list", "--first-parent",
                   f"--max-count={bound + 1}", rev)
    shas = listing.split()
    return shas[:bound], len(shas) > bound


def walk(surface, *, repo_root, head, tag, checks_for, bound=WALK_BOUND) -> Walk:
    """Read the candidates newest first until the first green one.

    Per candidate: `lag_state` first, because a commit that touches none of
    the surface's paths since the tag reads current, and so does everything
    older than it on a first-parent line — the walk ends there, nothing
    below is worth a read. Otherwise its gating checks: green chooses it;
    pending is stepped past; red or absent is stepped past and named. A
    `RuntimeError` from the reader propagates — UNKNOWN is never clear, and
    `plan()` turns it into a refusal for the surface.
    """
    shas, more = candidates(repo_root, head, tag, bound)
    skipped: list[Skipped] = []
    read = 0
    for sha in shas:
        if lag_state(repo_root, tag, sha, surface.paths,
                     ignore=surface.ignore) == "current":
            return Walk(None, None, tuple(skipped), read, True)
        checks = checks_for(sha)
        read += 1
        if checks.state == "green":
            return Walk(sha, checks, tuple(skipped), read, True)
        skipped.append(Skipped(sha, checks.state, checks.detail))
    return Walk(None, None, tuple(skipped), read, not more)


def walk_decision(surface, found: Walk, *, head: str, tag, bound=WALK_BOUND,
                  documentation: tuple = ()) -> Decision:
    """The walk's answer as one decision whose sentence names the chosen
    commit and every skipped one with its reason."""
    stepped = ("; stepped past " + ", ".join(s.describe() for s in found.skipped)
               if found.skipped else "")
    behind = f"newer than {tag}" if tag else "on the default branch"

    if found.chosen:
        return Decision(
            RELEASE, "release",
            f"{surface.name} releases {found.chosen[:7]}, the newest green "
            f"commit {behind} ({found.checks.detail}; "
            f"{found.checks.describe()}){stepped}",
            sha=found.chosen)

    if not found.exhausted:
        return Decision(
            REFUSE, "walk-bound",
            f"{surface.name} is too far behind to walk: {found.read} commits "
            f"read back from {head[:7]} and none green, with more {behind} "
            f"beyond the bound of {bound}{stepped} — release it by hand, or "
            f"raise the bound")

    if found.pending:
        newest = found.pending[0]
        named_red = (" — " + ", ".join(s.describe() for s in found.failed)
                     + " is never released" if found.failed else "")
        return Decision(
            NO_OP, "ci-pending",
            f"{surface.name} is not ready — no commit {behind} is green yet; "
            f"the newest still checking is {newest.describe()} and the next "
            f"run takes it{named_red}")

    if found.failed:
        states = {s.state for s in found.failed}
        code = "ci-red" if "red" in states else "ci-absent"
        return Decision(
            REFUSE, code,
            f"no commit {behind} is green and none is still checking: "
            + ", ".join(s.describe() for s in found.failed)
            + " — a red commit is never released")

    # Every candidate read current before any check was read.
    return Decision(NO_OP, "current", current_reason(surface, documentation))


# ---------------------------------------------------------------------------
# Running a surface
# ---------------------------------------------------------------------------

def script_env(base, *, sha: str, surface_name: str) -> dict:
    """The environment the surface script is handed."""
    env = dict(base)
    env["RELEASE_SHA"] = sha
    env["RELEASE_SURFACE"] = surface_name
    return env


def _run_shown(argv, *, cwd, env, show, one_stream=False):
    """Run `argv` and hand every line of its output to `show` as it comes
    (DRE-13770), then return the finished process with the whole output, as
    `subprocess.run` with captured text does.

    A line is shown whole, when its end arrives, and flushed: this process
    writes to a job's pipe, which Python would otherwise hold back. The two
    streams are read side by side and shown in the order they arrive, or are
    one stream with `one_stream`. Nothing about showing a line may stop the
    script halfway: a byte that is no text is replaced, and when `show` or a
    read fails the rest is still read, and the error is raised once the script
    has ended.
    Stopped itself, this process stops the script, as `subprocess.run` does.
    """
    process = subprocess.Popen(
        argv, cwd=cwd, env=env, text=True, errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if one_stream else subprocess.PIPE)
    streams = [s for s in (process.stdout, process.stderr) if s is not None]
    came: queue.SimpleQueue = queue.SimpleQueue()

    def read(k, stream):
        try:
            for line in stream:
                came.put((k, line))
        except Exception as error:  # noqa: BLE001 — raised once the script ended
            came.put((k, error))
            # The rest is lost, and still read: a script nobody reads stops at
            # a full pipe.
            while os.read(stream.fileno(), 65536):
                pass
        finally:
            came.put((k, None))

    kept: list[list[str]] = [[] for _ in streams]
    failed = unread = None
    try:
        for k, stream in enumerate(streams):
            threading.Thread(target=read, args=(k, stream), daemon=True).start()
        left = len(streams)
        while left:
            k, text = came.get()
            if text is None:
                left -= 1
                continue
            if isinstance(text, Exception):
                unread = text
                continue
            kept[k].append(text)
            if failed is not None:
                continue
            try:
                for line in text.splitlines():
                    show(line)
                sys.stdout.flush()
            except Exception as error:  # noqa: BLE001 — raised once it ended
                failed = error
        process.wait()
    except BaseException as stopped:
        if isinstance(stopped, KeyboardInterrupt):
            # The script got the same signal: a moment to end by itself, the
            # one `subprocess.run` gives it.
            try:
                process.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                pass
        process.kill()
        process.wait()
        raise
    for stream in streams:
        stream.close()
    if failed is not None or unread is not None:
        raise failed or unread
    texts = ["".join(lines) for lines in kept]
    return subprocess.CompletedProcess(
        argv, process.returncode, texts[0], None if one_stream else texts[1])


def run_surface(surface, *, repo_root, sha, before=None, env=None,
                out=print, now=None) -> Decision:
    """Run the surface's script and VERIFY the tag it cut.

    The contract is `standards/release-train.md`: `bash <script> --surface
    <name>`, non-zero on any failure, and an annotated tag in the series at
    `RELEASE_SHA` when it releases. Three outcomes, and the middle one is the
    one that is easy to get wrong: exit 0 with a `deferred:` line is a NO-OP
    reported verbatim, not a failure and not a release. A deferral that ends
    ` — re-arm in <N> minutes` carries `re_arm_at` N minutes after `now`
    (DRE-6005), which the `release` command re-arms the train for. Each line
    the script writes is in the job's log as it comes (`_run_shown`).
    """
    script = Path(repo_root) / surface.script
    done = _run_shown(
        ["bash", str(script), "--surface", surface.name],
        cwd=str(repo_root),
        env=script_env(env if env is not None else os.environ,
                       sha=sha, surface_name=surface.name),
        show=lambda line: out(f"{TAG}: [{surface.name}] {line}"),
    )

    if done.returncode != 0:
        # The train knows the script failed and that no tag was cut — never
        # what state it left (DRE-11343): CloudFormation may already have
        # rolled the update back, or left a stack the rollback cannot run
        # against. So the rollback is named only conditionally, never as the
        # fix, and the script's own last lines are what say which it was.
        rollback = (f"if the release left it changed, its rollback is "
                    f"`{surface.rollback}`"
                    if (surface.rollback or "").strip()
                    else "the surface declares no rollback")
        return Decision(
            REFUSE, "script-failed",
            f"{surface.script} exited {done.returncode} — the surface is not "
            f"released and no tag was cut; {rollback} — the script's last "
            f"lines above say what state it left")

    for line in (done.stdout or "").splitlines():
        if line.strip().startswith(DEFERRAL_PREFIX):
            named = DEFERRAL_RE_ARM.search(line.strip())
            if named is None:
                return Decision(NO_OP, "deferred", line.strip())
            try:
                at = (now or datetime.now(tz=PT)) + timedelta(
                    minutes=int(named.group(1)))
            except OverflowError:
                # A minute no clock can hold names nothing: the deferral is
                # reported verbatim, never a crash that turns it red.
                return Decision(NO_OP, "deferred", line.strip())
            return Decision(NO_OP, "deferred", line.strip(), re_arm_at=at)

    after, _ = newest_tag(repo_root, surface.tag_series)
    if not after or after == before:
        return Decision(
            REFUSE, "no-tag",
            f"{surface.script} exited 0 and cut no new tag in "
            f"{', '.join(surface.tag_series)} — the tag IS the deployment "
            f"record, so an untagged rollout is not a release")
    if not tag_is_annotated(repo_root, after):
        return Decision(
            REFUSE, "tag-not-annotated",
            f"{after} is a lightweight tag — the deployment record carries the "
            f"standard annotation")
    target = tag_target(repo_root, after)
    if target != sha:
        return Decision(
            REFUSE, "tag-elsewhere",
            f"{after} points at {target[:7]}, not at the released commit "
            f"{sha[:7]}")
    return Decision(RELEASE, "released",
                    f"{surface.name} released at {sha[:7]} as {after}",
                    tag=after)


# ---------------------------------------------------------------------------
# The failure stop (DRE-11343)
# ---------------------------------------------------------------------------

#: The codes `run_surface` returns once the script has RUN and failed — the
#: only refusals the failure stop counts. Every refusal that comes before any
#: script runs (`ci-red`, `ci-absent`, `walk-bound`, `unreadable`) is skipped:
#: every `refuse` is a `failure` status, so a count by state would let two red
#: CI runs halt a product.
FAILED_RELEASES = ("script-failed", "no-tag", "tag-not-annotated",
                   "tag-elsewhere")
#: The one code that counts as a successful release and clears the stop.
SUCCESSFUL_RELEASE = "released"
#: How many pages of decision records the stop reads, newest first, before it
#: gives up: the plan records a no-op for every surface on almost every run,
#: so the history is long. 3 pages of 100 is at most 300 records, 3 reads.
FAILURE_STOP_PAGES = 3
FAILURE_STOP_PER_PAGE = 100
#: How many failed releases in a row stop a surface.
FAILURE_STOP_AFTER = 2


class FailureStop(NamedTuple):
    """What the stop read: the counted records it found, newest first, as
    `(run_id, code)`, and — when it has nothing to stand on — the one line
    that says why the surface is tried as today."""

    counted: tuple
    note: str = ""

    @property
    def stopped(self) -> bool:
        return (len(self.counted) >= FAILURE_STOP_AFTER
                and all(code in FAILED_RELEASES
                        for _, code in self.counted[:FAILURE_STOP_AFTER]))


def _payload(deployment):
    """A deployment's payload as a dict, or `None`. GitHub answers with the
    object it was given, but a payload posted as a string comes back as one."""
    if not isinstance(deployment, dict):
        return None
    payload = deployment.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            return None
    return payload if isinstance(payload, dict) else None


def counted_release(deployment, surface_name: str):
    """`(run_id, code)` when this decision record counts toward the stop —
    a failed or a successful release of this surface, phase `release` —
    and `None` for every other record, which neither counts nor resets."""
    payload = _payload(deployment)
    if payload is None:
        return None
    if payload.get("surface") != surface_name or payload.get("phase") != "release":
        return None
    code = payload.get("code")
    if code not in FAILED_RELEASES and code != SUCCESSFUL_RELEASE:
        return None
    return (payload.get("run_id"), code)


def read_failure_stop(surface_name: str, page, *,
                      pages: int = FAILURE_STOP_PAGES) -> FailureStop:
    """Read the stop from the train's own decision records: `page(n)` answers
    page `n` of the decision deployments, newest first. The read ends at the
    second counted record, at a page shorter than a full one (the end of the
    history), or after `pages` pages, whichever comes first.

    Never remembered and never fail-closed: whatever `page` raises is a stop
    that stands on nothing, and the surface is tried as today.
    """
    counted: list = []
    read = 0
    try:
        for n in range(1, pages + 1):
            records = page(n)
            if not isinstance(records, list):
                raise RuntimeError(f"page {n} is not a list of deployments")
            for deployment in records:
                read += 1
                found = counted_release(deployment, surface_name)
                if found is None:
                    continue
                counted.append(found)
                if len(counted) == FAILURE_STOP_AFTER:
                    return FailureStop(tuple(counted))
            if len(records) < FAILURE_STOP_PER_PAGE:
                break
    except Exception as error:  # noqa: BLE001 — a failed read stops nothing
        return FailureStop(tuple(counted), (
            f"the failure stop could not be read ({_why(error)}) — "
            f"{surface_name} is tried as today"))
    bound = (f", the bound of {pages} pages" if read >= pages * FAILURE_STOP_PER_PAGE
             else "")
    return FailureStop(tuple(counted), (
        f"the failure stop read {read} decisions{bound} and found fewer than "
        f"two releases of {surface_name} — {surface_name} is tried as today"))


def failure_stop_decision(surface_name: str, stop: FailureStop, *,
                          repo: str) -> Decision:
    """The refusal a stopped surface gets: it names the two failed releases,
    oldest first, and the hand dispatch that re-arms it."""
    older, newer = stop.counted[1], stop.counted[0]
    return Decision(
        REFUSE, "repeat-failure",
        f"{surface_name} stopped after two failed releases in a row — "
        f"run {older[0]} ({older[1]}) and run {newer[0]} ({newer[1]}); a run "
        f"started by hand naming this surface tries once: gh workflow run "
        f"release-train.yml --repo {repo} -f surface={surface_name}")


def fetch_decision_page(repo: str, page: int) -> list:
    """Page `page` of the train's decision deployments, newest first — one
    `gh api` read under the release job's own `GH_TOKEN`. A `RuntimeError`
    on refusal, which the stop reports and steps past."""
    path = (f"repos/{repo}/deployments?environment=release-train"
            f"&task=release-train-decision&per_page={FAILURE_STOP_PER_PAGE}"
            f"&page={page}")
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL)
    if out.returncode != 0:
        raise RuntimeError(f"gh could not read the decision deployments: "
                           f"{(out.stderr or '').strip() or out.returncode}")
    text = (out.stdout or "").strip()
    try:
        return json.loads(text) if text else []
    except ValueError as error:
        raise RuntimeError(f"the decision deployments are not JSON: {error}")


def release(surface, *, repo, repo_root, sha, now, checks, brake=None,
            dispatched=False, env=None, out=print, on_released=None,
            on_decided=None, re_arm=None, decisions=None,
            running=None) -> Decision:
    """Decide about ONE surface with the real checks, then act — and print the
    one receipt line either way.

    `checks` may be a `Checks` or a callable that produces one. It is only
    called when the local rules have already said this surface would release:
    a job that queued behind another release and now reads current must not
    spend two API reads to be told the same thing.

    `on_released(previous_tag, decision)` is called once the script has cut a
    tag and the train has VERIFIED it — the moment the surface is live — and
    before the receipt, so the receipt stays the run's last line. It is how
    the Linear release is written (release_linear.py). It can never change
    the decision: whatever it raises is one warning line.

    `on_decided(decision)` is the same slot for EVERY decision, released or
    not (DRE-4771): called once the decision is final — after the tag is
    verified on a release, after the script's exit otherwise — and before the
    receipt, so the receipt stays the run's last line for this surface. It is
    how the decision message is written (release_decision.py), and it is
    guarded the same way: nothing it does can change the decision or fail the
    run.

    `re_arm(decision)` is called only for a deferral that names a minute — a
    line that ends ` — re-arm in <N> minutes` (DRE-6005); a spacing or window
    no-op this job reads is the plan's to re-arm, not this job's — and returns
    the clause for the line (`_re_arm`'s, in the CLI). A non-empty clause
    rides after the decision's own sentence in what `on_decided` records and
    what the receipt prints, exactly as the plan shows a spacing re-arm; the
    decision this returns is the one made, its act and code unchanged.

    `decisions(page)` is the failure stop's read (DRE-11343): page `page` of
    the train's own decision deployments, newest first (`fetch_decision_page`
    in the CLI). Asked only once the rules and green-at-SHA have said the
    surface would release, and immediately before its script: when the
    surface's two newest counted records are failed releases, it is refused
    `repeat-failure` and the script is never called. A hand dispatch naming
    the surface (`dispatched`) skips it and tries once. `None` reads nothing.

    `running(True)` is called just before the surface's script and
    `running(False)` once its result has been read, good or bad (DRE-14581).
    When this process is stopped in between, or the result cannot be read,
    the second call never comes, and that is how a release nobody knows the
    end of is told from one that ended. It never raises (`mark_running`).
    """
    tag, tag_at = newest_tag(repo_root, surface.tag_series)
    lag = lag_state(repo_root, tag, sha, surface.paths, ignore=surface.ignore)
    documentation = (ignored_changes(repo_root, tag, sha, surface.paths,
                                     surface.ignore)
                     if lag == "current" else ())
    decision = decide(surface, now, tag_at, lag, ASSUMED_GREEN, brake,
                      dispatched=dispatched, documentation=documentation)
    if decision.releases:
        settled = checks() if callable(checks) else checks
        decision = decide(surface, now, tag_at, lag, settled, brake,
                          dispatched=dispatched)
    if decision.releases and decisions is not None and not dispatched:
        stop = read_failure_stop(surface.name, decisions)
        if stop.stopped:
            decision = failure_stop_decision(surface.name, stop, repo=repo)
        elif stop.note:
            out(f"{TAG}: [{surface.name}] {stop.note}")
    if decision.releases:
        if running is not None:
            running(True)
        decision = run_surface(surface, repo_root=repo_root, sha=sha,
                               before=tag, env=env, out=out, now=now)
        if running is not None:
            running(False)
    if on_released is not None and decision.act == RELEASE and decision.tag:
        try:
            on_released(tag, decision)
        except Exception as error:  # noqa: BLE001 — the surface is already live
            out(f"{TAG}: [{surface.name}] WARNING the after-release step failed "
                f"({error}) — the release itself is unaffected")
    shown = decision
    if (re_arm is not None and decision.code == "deferred"
            and decision.re_arm_at is not None):
        clause = re_arm(decision)
        if clause:
            # After the `deferred:` sentence, so the console's release row
            # still reads the same code off the line (DRE-3336).
            shown = decision._replace(reason=f"{decision.reason} — {clause}")
    if on_decided is not None:
        try:
            on_decided(shown)
        except Exception as error:  # noqa: BLE001 — a report never fails a run
            out(f"{TAG}: [{surface.name}] WARNING the decision message failed "
                f"({error}) — the decision itself is unaffected")
    out(shown.receipt(repo, surface.name, sha))
    return decision


def plan(data, *, repo_root, head, now, brake=None, dispatched_surface=None,
         checks_for=None, channel_for=None, repo="", bound=WALK_BOUND,
         rollback_to=""):
    """Every declared surface, what the train does about it, and — for each
    that releases — WHICH commit (`Decision.sha`).

    Asked optimistically at the head first, with CI assumed green, so a
    surface with nothing to release never reads a check run (see the module
    docstring's ordering note). Only a surface that would release is walked:
    `checks_for(sha)` — `fetch_checks` against `repo` unless a test hands in
    its own — is read once per candidate until the first green one. A hand
    dispatch narrows the plan to the one surface it names.

    A `record: channel` surface is read instead (DRE-3568): `channel_for
    (surface, head)` — `fetch_channel` against `repo` unless a test hands in
    its own — and a reader that raises is reported as UNKNOWN, never as a
    green: the row releases nothing, so it warns rather than refuses.

    `rollback_to` beside `dispatched_surface` plans a rollback of that one
    surface instead (DRE-10627): `rollback_decision`, and no walk — a
    selected rollback carries the head as its commit.
    """
    if checks_for is None:
        checks_for = lambda sha: fetch_checks(repo, sha)  # noqa: E731
    if channel_for is None:
        channel_for = lambda entry, sha: fetch_channel(repo, entry, sha)  # noqa: E731
    out = []
    for name, entry in surfaces(data).items():
        if dispatched_surface and name != dispatched_surface:
            continue
        if rollback_to and dispatched_surface:
            out.append((entry, rollback_decision(
                entry, repo_root=repo_root, target=rollback_to, head=head,
                brake=brake)))
            continue
        channel = None
        if entry.record == "channel" and brake is None:
            try:
                channel = channel_for(entry, head)
            except RuntimeError as err:
                channel = Channel(CHANNEL_UNKNOWN, None, None, None, head,
                                  None, (), str(err))
        tag, tag_at = newest_tag(repo_root, entry.tag_series)
        lag = lag_state(repo_root, tag, head, entry.paths, ignore=entry.ignore)
        documentation = (ignored_changes(repo_root, tag, head, entry.paths,
                                         entry.ignore)
                         if lag == "current" and entry.record != "channel"
                         else ())
        decision = decide(entry, now, tag_at, lag, ASSUMED_GREEN, brake,
                          dispatched=bool(dispatched_surface), channel=channel,
                          documentation=documentation)
        if decision.releases:
            try:
                found = walk(entry, repo_root=repo_root, head=head, tag=tag,
                             checks_for=checks_for, bound=bound)
            except RuntimeError as err:
                # FAIL CLOSED: an unreadable answer is not a green one.
                decision = Decision(REFUSE, "unreadable", str(err))
            else:
                decision = walk_decision(entry, found, head=head, tag=tag,
                                         bound=bound)
        out.append((entry, decision))
    return out


def matrix(planned) -> list:
    """The surfaces that get a job — one lane each, at the commit the plan
    chose for it, and nothing else runs. An x64 surface's entry also carries
    `"arch": "x64"`, which the `release` job's runner line reads as
    `matrix.arch` (DRE-11236); every other entry is exactly `{surface, sha}`."""
    return [{"surface": entry.name, "sha": decision.sha,
             **({"arch": INTEL} if entry.arch == INTEL else {})}
            for entry, decision in planned if decision.releases]


# ---------------------------------------------------------------------------
# A rollback, by hand, for one surface (DRE-10627)
# ---------------------------------------------------------------------------

#: The line a rollback script opens with when it refuses — the console's,
#: when a database migration shipped in the versions being rolled off. The
#: first one it prints is quoted verbatim in the `rollback-failed` record.
STOP_PREFIX = "STOP:"

#: What a `rollback-failed` reason says when the script printed no `STOP:`.
ROLLBACK_OWN_WORDS = "its own words are in this run's log"

#: The overrides a rollback script may honor and the train never hands it.
#: Which override a script honors, and when it is safe, is the script's to
#: say; crossing a migration is a person's decision, never the train's.
NEVER_HANDED = ("ALLOW_SCHEMA_DRIFT",)


def series_tags(repo_root, series) -> list:
    """Every tag across ALL the surface's globs, newest first — the order
    `newest_tag` reads, so `series_tags(...)[0]` is always its answer."""
    listing = _git(repo_root, "for-each-ref", "--sort=-creatordate",
                   "--format=%(refname:short)", "refs/tags")
    return [name for name in listing.splitlines()
            if any(fnmatch.fnmatch(name, glob) for glob in series)]


def rollback_decision(surface, *, repo_root, target: str, head: str,
                      brake=None) -> Decision:
    """What the train does about a hand dispatch naming `surface` and
    `rollback_to` — asked by the plan, and again inside the surface's lane.

    The brake holds it exactly as it holds a release (`held`). Then
    `rollback_to` must be a tag of the surface's series OLDER than its newest
    — the train cannot tell which tag is running, so the newest is never a
    target — and the surface must declare a `rollback_script`. Nothing else
    holds it: not the spacing (the gap between releases, and a rollback cuts
    no tag), not the window or `auto` (a hand dispatch), and not green-at-SHA
    (it releases nothing new). `target` is matched exactly, never trimmed.
    """
    if brake is not None:
        since = f" (set {brake})" if brake else " (no date set on the switch)"
        return Decision(
            HELD, "held",
            f"the fleet brake {ENV_HOLD} is set{since} — {surface.name} "
            f"rolls nothing back until it is cleared")

    tags = series_tags(repo_root, surface.tag_series)
    newest = tags[0] if tags else None
    if target not in tags[1:]:
        series = ", ".join(surface.tag_series)
        if newest is None:
            why = f"{series} holds no tag at all"
        elif target == newest:
            why = (f"`{target}` IS the newest — the train cannot tell which "
                   f"tag is running, so it never names the newest")
        else:
            why = f"no tag of {series} is named `{target}`"
        return Decision(
            REFUSE, "rollback-target",
            f"{surface.name} is not rolled back to `{target}`: `rollback_to` "
            f"must name a tag of {series} older than its newest tag "
            f"`{newest or 'none'}`, and {why}")

    if not surface.rollback_script:
        return Decision(
            REFUSE, "no-rollback-script",
            f"{surface.name} declares no `rollback_script`, so the train has "
            f"nothing to roll it back to `{target}` with — its declared "
            f"`rollback` is a person's command")

    return Decision(
        RELEASE, "rollback",
        f"{surface.name} rolls back to {target} from {newest} at "
        f"{head[:7]}, running {surface.rollback_script} — a rollback cuts no "
        f"tag, so the spacing, the window, `auto` and green-at-SHA do not "
        f"hold it; only the brake does",
        sha=head)


def rollback_env(base, *, version: str, surface_name: str) -> dict:
    """The environment the rollback script is handed: the step's own, with
    `VERSION` set — and never an override (`NEVER_HANDED`)."""
    env = {key: value for key, value in dict(base).items()
           if key not in NEVER_HANDED}
    env["VERSION"] = version
    env["RELEASE_SURFACE"] = surface_name
    return env


def run_rollback(surface, *, repo_root, target: str, newest, env=None,
                 out=print) -> Decision:
    """Run the surface's `rollback_script` with `VERSION=<target>`.

    Both streams are read as ONE, in the order the script wrote them, and
    every line is in the job's log as it comes. Exit 0 is `rolled-back` — a `no-op`, never a
    `release`: no tag is cut and nothing new is live. Any other exit is the
    script's own refusal, `rollback-failed`, which the train never overrides;
    its reason quotes the first line that opens `STOP:`, read the way
    `run_surface` reads a `deferred:` line.
    """
    done = _run_shown(
        ["bash", str(Path(repo_root) / surface.rollback_script)],
        cwd=str(repo_root), one_stream=True,
        env=rollback_env(env if env is not None else os.environ,
                         version=target, surface_name=surface.name),
        show=lambda line: out(f"{TAG}: [{surface.name}] {line}"),
    )
    lines = (done.stdout or "").splitlines()

    if done.returncode != 0:
        stop = next((line.strip() for line in lines
                     if line.strip().startswith(STOP_PREFIX)), None)
        return Decision(
            REFUSE, "rollback-failed",
            f"{surface.rollback_script} exited {done.returncode} — "
            f"{surface.name} was not rolled back to {target}: "
            f"{stop or ROLLBACK_OWN_WORDS}")
    return Decision(
        NO_OP, "rolled-back",
        f"rolled back to {target}: {surface.rollback_script} exited 0 and "
        f"{surface.name} was put back from {newest} — no tag was cut, so the "
        f"next green commit newer than {newest} touching its paths ships it "
        f"forward again; only the brake {ENV_HOLD} keeps it here")


def rollback(surface, *, repo, repo_root, sha, target: str, brake=None,
             env=None, out=print, on_decided=None) -> Decision:
    """The surface job's half of a rollback: ask `rollback_decision` again
    with a fresh read of the tags and the brake, run the script when it still
    says `rollback`, record the outcome once through `on_decided` (guarded as
    `release()` guards it), and print the one receipt line last."""
    decision = rollback_decision(surface, repo_root=repo_root, target=target,
                                 head=sha, brake=brake)
    if decision.releases:
        newest = series_tags(repo_root, surface.tag_series)[0]
        decision = run_rollback(surface, repo_root=repo_root, target=target,
                                newest=newest, env=env, out=out)
    if on_decided is not None:
        try:
            on_decided(decision)
        except Exception as error:  # noqa: BLE001 — a report never fails a run
            out(f"{TAG}: [{surface.name}] WARNING the decision message failed "
                f"({error}) — the decision itself is unaffected")
    out(decision.receipt(repo, surface.name, sha))
    return decision


# ---------------------------------------------------------------------------
# The infrastructure deploy the train starts (DRE-10151)
# ---------------------------------------------------------------------------

#: The caller's stub the train dispatches — `infra_deploy.STUB_WORKFLOW`,
#: named here too because `infra_deploy` is imported only where it is used.
INFRA_STUB = "infra-deploy.yml"
#: The warning a refused dispatch raises on the run.
INFRA_WARNING = "Infra deploy not started"
#: The opener of the one comment the train adds to the open deferral card,
#: once per surface and commit (`config/pipeline-acts.json`).
INFRA_STARTED_OPENER = "🚀 infra-deploy-started:"
#: What the started line ends with when no deferral card is open.
NO_DEFERRAL_CARD = "no deferral card to comment on"


def dispatch_infra_deploy(repo: str, ref: str, *, surface: str, sha: str) -> str | None:
    """Dispatch the caller's `infra-deploy.yml` stub once on `ref` with
    `sha` and `surface`, under the train's own token (`GH_TOKEN`, the stub's
    `actions: write`), and return the run's link when GitHub names it. A
    `RuntimeError` carrying GitHub's answer on refusal."""
    done = subprocess.run(
        ["gh", "api", "--method", "POST",
         f"repos/{repo}/actions/workflows/{INFRA_STUB}/dispatches",
         "-f", f"ref={ref}", "-f", f"inputs[sha]={sha}",
         "-f", f"inputs[surface]={surface}", "-F", "return_run_details=true"],
        capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip()
                           or f"gh api exited {done.returncode}")
    try:
        answer = json.loads(done.stdout or "{}")
    except ValueError:
        answer = {}
    url = answer.get("html_url") if isinstance(answer, dict) else None
    return url if isinstance(url, str) and url else None


def _infra_dispatch_failure(detail: str) -> str:
    """A refused dispatch as the one reason the not-started line names."""
    text = " ".join(str(detail or "").split())
    if "not accessible by integration" in text or "HTTP 403" in text:
        return (f"{LACKS_ACTIONS_WRITE} — the train's token cannot dispatch "
                f"{INFRA_STUB} (standards/release-train.md)")
    if "Unexpected inputs" in text:
        return (f"the caller's {INFRA_STUB} does not declare the `sha` and "
                "`surface` inputs (standards/infra-deploy.md)")
    return f"the dispatch failed: {text[:300] or 'no reason given'}"


def _note_started(*, key: str, surface: str, sha: str, url: str) -> str:
    """The one `🚀 infra-deploy-started:` comment on the open deferral card,
    once per surface and commit. Returns what the started line ends with:
    nothing, or that no deferral card is open. Raises on a Linear failure."""
    short = _short(sha)
    found = linear_ops.find_open_prefix(release_deferral.title_prefix(key, surface))
    if found is None:
        return f" — {NO_DEFERRAL_CARD}"
    opener = f"{INFRA_STARTED_OPENER} {surface} at {short}"
    for node in linear_ops.window_nodes(found.get("comments")):
        first = (node.get("body") or "").lstrip().split("\n", 1)[0].rstrip()
        if first == opener:
            return ""
    detail = (
        f"{opener}\n\n"
        f"The {surface} infrastructure deploy started by itself at {short}, "
        f"from GitHub Actions: {url}\n\n"
        "No one needs to run anything. No one should run a hand deploy for "
        "this release, because it would change the same stacks the automatic "
        f"deploy is changing. {release_deferral.INFRA_STOPS}")
    if release_deferral.HAND_TOOL in (found.get("description") or ""):
        detail += (
            "\n\nThis card's instruction to run the tool it names no longer "
            "applies: no one should run a hand deploy. The card closes on the "
            "next verified tag, as before.")
    failed = linear_ops.cmd_comment(found["identifier"],
                                    pipeline_act.receipt("infra-deploy-start", detail))
    if failed:
        raise linear_ops.LinearError(f"{found['identifier']} took no comment: {failed}")
    return ""


def start_infra_deploy(decision: Decision, *, entry: Surface, repo: str, sha: str,
                       ref: str, out=print) -> None:
    """Start the surface's infrastructure deploy at `sha` when its release is
    held for an infrastructure change (DRE-10151). Never raises, and never
    changes the decision or the job's conclusion.

    Only a deferral whose line opens `deferred: infrastructure-changed:`, on
    a surface that declares `infra`, reads anything. Then: an open
    `RELEASE ROLLED BACK:` / `RELEASE BROKEN:` card on the repo, or a read
    that fails, starts nothing; otherwise the runs titled
    `Infra deploy <surface> at <sha>` go to `infra_deploy.run_state`, the
    one statement of the retry rule, and only its `dispatch` dispatches.
    Every lap that reaches `run_state` tries the open deferral card's one
    `🚀 infra-deploy-started:` comment, so a comment one lap could not post
    is posted by the next."""
    if (decision.code != "deferred" or not entry.infra
            or not release_deferral.is_infra(decision.reason)):
        return
    name, short = entry.name, _short(sha)

    def line(said: str) -> None:
        out(f"{TAG}: [{name}] infra deploy {said}")

    try:
        # Here, not at the top: `infra_deploy` imports this module.
        import infra_deploy  # noqa: PLC0415

        key = release_deferral.repo_key(repo)
        try:
            if key is None:
                raise LookupError(f"{repo} is not named in config/repo-map.json")
            owner = release_deferral.surface_card(key)
        except Exception as error:  # noqa: BLE001 — nothing is started blind
            line(f"not started — the open-card read failed ({_why(error)}); "
                 "the next lap tries again")
            return
        if owner is not None:
            line(f"not started — {owner['identifier']} ({owner.get('state')}) is "
                 f"open on repo:{key} and holds every release on it until a "
                 "person closes it; the first lap after it closes starts the deploy")
            return
        try:
            runs = infra_deploy.read_runs(repo, infra_deploy.run_title(name, sha))
        except Exception as error:  # noqa: BLE001 — nothing is started blind
            line(f"not started — the {INFRA_STUB} runs could not be read "
                 f"({_why(error)}); the next lap tries again")
            return
        stub_runs = f"https://github.com/{repo}/actions/workflows/{INFRA_STUB}"

        def note(url: str, *, lap_started: bool) -> str:
            # Attempted on every lap, not only the one that dispatches: a
            # comment that lap could not post, or a deploy started before the
            # train saw the deferral, would otherwise leave an open card
            # telling a person to deploy by hand beside the automatic deploy.
            # `_note_started` posts at most once per surface and commit.
            try:
                ending = _note_started(key=key, surface=name, sha=sha, url=url)
            except Exception as error:  # noqa: BLE001 — the deploy is started
                return f" — the deferral card took no comment ({_why(error)})"
            # That no card is open is said once, on the lap that started it.
            return ending if lap_started else ending.replace(f" — {NO_DEFERRAL_CARD}", "")

        state = infra_deploy.run_state(runs)
        if state.action == infra_deploy.STARTED:
            ending = note(state.newest_url or stub_runs, lap_started=False)
            line(f"already started at {short} — {state.newest_url or 'no run link'}"
                 f"{ending}")
            return
        if state.action != infra_deploy.DISPATCH:
            ending = note(state.newest_url or stub_runs, lap_started=False)
            line(f"not retried at {short} — failed twice — "
                 f"{state.newest_url or 'no run link'}{ending}")
            return
        try:
            url = dispatch_infra_deploy(repo, ref, surface=name, sha=sha)
        except Exception as error:  # noqa: BLE001 — never a red train (DRE-3263)
            why = _infra_dispatch_failure(str(error))
            _warning(INFRA_WARNING, f"{name} at {short} — {why}", out=out)
            line(f"not started — {why}")
            return
        url = url or stub_runs
        line(f"started at {short} — {url}{note(url, lap_started=True)}")
    except Exception as error:  # noqa: BLE001 — a notice never fails a run
        _warning(INFRA_WARNING, f"{name} at {short} — {_why(error)}", out=out)
        line(f"not started — {_why(error)}")


def _why(error: BaseException) -> str:
    return " ".join(f"{type(error).__name__}: {error}".split())


# ---------------------------------------------------------------------------
# The document, rendered from the schema
# ---------------------------------------------------------------------------

#: The made-up phone build whose post `render_markdown` shows (DRE-12132).
#: `standards/release-train.md` shows the same one.
SAMPLE_HANDOFF = {
    "product": "deltasolv", "surface": "mobile", "kind": "mobile",
    "tag": "deltasolv-mobile-v1.4.0", "shipped": "2026-12-22T16:38:05-08:00",
    "items": [{"kind": "new", "audience": "everyone",
               "title": "Pause your day from Home.", "body": ""}],
    "collected": True,
}
SAMPLE_REPORT = {"publish": "build"}


def render_markdown() -> str:
    out: list[str] = []
    w = out.append
    w("# The release train's data")
    w("")
    w("<!-- GENERATED FILE — do not edit. Source: scripts/release_train.py.")
    w("     Regenerate with `python3 scripts/release_train.py render`. -->")
    w("")
    w(
        "Every repo the train serves declares its surfaces in "
        f"`{DATA_PATH}`. This page is rendered from the same table the schema "
        "check reads, so it cannot drift from what is enforced — run "
        f"`python3 scripts/release_train.py schema` to check a file, and every "
        "refusal names the surface and the field."
    )
    w("")
    w("## A surface")
    w("")
    w("```json")
    w(json.dumps({"surfaces": {"<name>": {
        "tag_series": ["<glob>", "<legacy glob>"],
        "paths": ["<dir>/"],
        "script": "infra/release-<name>.sh",
        "rollback": "make rollback-<name> VERSION=<tag>",
        "rollback_script": "infra/rollback-<name>.sh",
        "spacing_minutes": 30,
        "auto": False,
        "identity": "<role name>",
        "record": "tag",
    }}}, indent=2))
    w("```")
    w("")
    w(
        f"No `window` there on purpose: a surface that omits it releases on "
        f"the fleet's hours (`{FLEET_WINDOW}` — round the clock, the section "
        "below), which is what a surface should normally do. Add "
        "`\"window\": \"HH:MM-HH:MM PT\"` only to be deliberately different, "
        "and the train says on that surface's line that it is overriding the "
        "fleet default."
    )
    w("")
    w("| Field | Shape | What it means |")
    w("| --- | --- | --- |")
    for field in SCHEMA:
        optional = " *(optional)*" if field.optional else ""
        w(f"| `{field.name}`{optional} | {field.kind} | {field.means} |")
    w("")
    w("## The fleet's hours, in one place")
    w("")
    w(
        f"**DRE-4450, DRE-5266.** The fleet releases round the clock, and "
        f"that is written ONCE, as `release_train.FLEET_WINDOW` "
        f"(`{FLEET_WINDOW}`). A surface that omits `window` inherits it — the "
        "schema check accepts the omission — and a surface that declares a "
        "different one keeps it, with every line the train prints about that "
        "window saying it overrides the fleet default. A surface that "
        "declares `always` anyway is on the fleet default, and its lines say "
        "so. Before DRE-4450 the hours were written twice in every repo with "
        "a train, and on 2026-09-21 Portico's train slept until 07:03 PT "
        "because one of the two copies had been moved and the other had not."
    )
    w("")
    w("## Documentation never owes a release")
    w("")
    w(
        "**DRE-5375, the CEO's rule of 2026-09-30.** A documentation-only "
        "change never, by itself, makes a surface owe a release, starts a "
        "production lap, or blocks one. The lag check hands git the surface's "
        "`paths` followed by each glob of its `ignore` as a "
        "`:(exclude,glob)` pathspec — by default "
        f"`{'` and `'.join(DOCUMENTATION_IGNORE)}`, which is `*.md` anywhere "
        "and anything under a `docs/` directory — so a surface whose `paths` "
        "include a whole directory such as `infra/` does not run a lap for a "
        "README. A surface whose only changes since its newest tag are "
        "ignored reads `current`, and its line names them: `<surface> reads "
        "current: only documentation changed under <paths> since its newest "
        f"tag (N file(s): a, b, …)`, at most {DOCUMENTATION_NAMED} names. The "
        "walk needs no rule of its own: each candidate is judged by "
        "everything from the tag to it, so a documentation commit directly "
        "on the tag ends the walk with nothing released, and one on top of "
        "unreleased code still reads behind and may be chosen, because it "
        "contains the code that is owed. Declare `ignore` to replace the "
        "set, or `\"ignore\": []` to count every file again."
    )
    w("")
    w("## A Linear release, by declaring one key")
    w("")
    w(
        f"A surface whose releases should appear in Linear names its release "
        f"pipeline in the top-level `{release_linear.DATA_KEY}` key — never a "
        "field of the surface, so the key can land before a caller's train "
        "reads this schema. Once the surface's script has cut its tag and the "
        "train has verified it, the train writes the release to that pipeline "
        "itself: `releaseSync` with the tag as the version and the cards the "
        "surface's own changes named since its previous tag, `releaseComplete`, "
        "then one release note. It uses the caller's `LINEAR_API_KEY` and never "
        "an access key. Nothing it does can fail the release: a missing key or "
        "a refusal is one warning line. A `channel` surface cuts no tag and "
        "the train never writes its release, but it may name a pipeline "
        "(DRE-4872): `promote-channel.yml` writes `stable-<short sha>` each "
        "time it moves the channel, over the range from the old `stable` sha "
        "to the new one, with the Integration Harness run that proved the sha "
        "in the note. Any other tagless surface cannot name one."
    )
    w("")
    w("```json")
    w(json.dumps({"surfaces": {"<name>": {"...": "..."}},
                  release_linear.DATA_KEY: {"<name>": "<Linear release pipeline id>"}},
                 indent=2))
    w("```")
    w("")
    w(
        "**What's new, before the Linear release** (DRE-5516). Every verified "
        "tag first publishes its `whats-new.json` (`scripts/whats_new_release.py`, "
        "`standards/whats-new.md`), then writes the Linear release. Its note "
        "gains a `## What's new` section above the card bullets, with one "
        "`* <Kind> — <title> <body>` bullet per published item. A release with "
        "nothing to say leaves the note exactly as before, and a surface with "
        f"no `{release_linear.DATA_KEY}` key gets the file but no note. When the "
        "file could not be published, the run says so in one "
        "`::warning title=What's new not published::` annotation and one "
        "`## What's new not published` block on its summary page. The usual "
        "cause is a caller stub that lacks `pull-requests: read`. The Linear "
        "release is still written, with no section. Like the Linear write, "
        "nothing the collector does can fail the release: if it raises, that is "
        "the one `WARNING the after-release step failed` line."
    )
    w("")
    w("## The Slack post")
    w("")
    w(
        "**DRE-11823, DRE-12132.** A surface that declares `kind` has each "
        "release posted in its product's Slack channel. The post's second "
        "line is a plain summary, built only from the hand-off and the "
        "phone release's report: how many changes people will see and the "
        "first one, or that the release lists none, or that no summary is "
        "available. It never says that nothing changed, because an empty "
        "list looks the same for a first release, for skipped changes and "
        "for work behind the scenes, and the run log says which it was. "
        f"Only a phone build adds `{release_slack.ON_ITS_WAY}`. A phone "
        "build with one item reads:"
    )
    w("")
    w("```")
    w(release_slack.message(SAMPLE_HANDOFF, SAMPLE_REPORT))
    w("```")
    w("")
    w(
        "**A summary the script writes** (DRE-12618). A surface's script may "
        f"leave `<runner temp>/{release_slack.REPORT_DIR}/<surface>/"
        f"{release_slack.SUMMARY_NAME}`: plain text, a few lines. The post "
        "then shows that text in place of the built summary, and the tag's "
        "GitHub release page shows the same text, whether or not the release "
        "has What's-new items. The page is created when the tag has none, and "
        "notes already on it are kept below the summary. In the post, "
        "Slack's control characters are escaped, and a summary longer than "
        f"{release_slack.MOST_SUMMARY:,} characters is cut there with a link "
        "to the page. With no file, or one that is empty or not readable "
        "text, both are as they would be without it."
    )
    w("")
    w(
        "**A release that fails** (DRE-14455) is one plain line in the same "
        "channel: the commit that was tried, the cause, the last finished "
        "release and the run's link. The cause is only ever the script's own "
        f"word. It may leave `<runner temp>/{release_slack.REPORT_DIR}/"
        f"<surface>/{release_slack.FAILURE_NAME}`, holding "
        "`{\"cause\": \"<one line>\", \"version\": \"<text>\"}`: `cause` is "
        "one line of plain words, cut at "
        f"{release_slack.MOST_CAUSE} characters, and `version`, the version "
        "that was tried, is optional. With no file, or no such line in it, "
        f"the post says \"{release_slack.CAUSE_UNKNOWN}\" and shows nothing "
        "of the file or the log. A script that ended well without a good "
        "version tag is said to have run and perhaps be live. The second "
        f"failure in a row ends with \"{release_slack.RELEASES_STOPPED}\" A "
        "release that never started, the refusals after that stop, and a "
        "rollback by hand post nothing."
    )
    w("")
    w(
        "**What is never shown, and a release that is cut off** (DRE-14581). "
        "A cause that looks like it holds a key, an account number or an "
        "email address is held back, and the post says "
        f"\"{release_slack.CAUSE_UNKNOWN}\" instead. The version is checked "
        "the same way and left out. A release whose job was stopped while "
        "the script was running gets a line that says it was cut off and "
        "that it isn't known how far it got."
    )
    w("")
    w("## A sandbox, beside production")
    w("")
    w(
        "**DRE-9831.** A project with a sandbox names it in one top-level key, "
        f"`{SANDBOX_KEY}`, beside `{release_linear.DATA_KEY}`: the sandbox's "
        "roster slug, a key of bureau-pipeline's fleet roster — the map its "
        "relay routes on. Absent "
        "means the project has no sandbox, and the train behaves exactly as it "
        "does without one. The schema check refuses, naming "
        f"`{SANDBOX_KEY}`, a value that is not a non-empty string, a slug the "
        "roster does not carry, a slug in another organization than the "
        "caller's (a sandbox lives in its project's own organization, "
        "DRE-9795), and a slug that is the caller itself. agent-bureau's is "
        "`\"sandbox\": \"agent-bureau-demo\"`."
    )
    w("")
    w("```json")
    w(json.dumps({"surfaces": {"<name>": {"...": "..."}},
                  SANDBOX_KEY: "<roster slug>"}, indent=2))
    w("```")
    w("")
    w(
        "Once per `plan` run the train reads the sandbox's default-branch head "
        "and the workflow runs GitHub records on it — three reads at most, the "
        "repository, the branch's head commit and `actions/runs?head_sha=`, "
        f"each through `gh api` with `{SANDBOX_TOKEN_ENV}` as its `GH_TOKEN`, "
        "never the caller's token. Only runs whose `event` is `push` count, "
        "and a run of the critic's workflow or the train's own stub is "
        "skipped. It then prints ONE line, after every surface line:"
    )
    w("")
    w("```")
    w(f"{TAG}: sandbox <caller> <sandbox> — <state> at <short sha or none>: "
      f"<detail>; {SANDBOX_BESIDE}")
    w("```")
    w("")
    w("| State | When | The detail |")
    w("| --- | --- | --- |")
    w("| `red` | any counted run completed with a conclusion that is not "
      f"green (`{'`, `'.join(sorted(GREEN_CONCLUSIONS))}`) | each such "
      "workflow and its conclusion |")
    w("| `pending` | none red, and a counted run is not completed yet | each "
      "such workflow and its status |")
    w("| `green` | every counted run completed green | how many |")
    w("| `absent` | no counted run on the head | that none has reported |")
    w(f"| `unknown` | `{SANDBOX_TOKEN_ENV}` is empty, or a read failed | "
      f"`{SANDBOX_NO_TOKEN}`, or the `gh` error — and the run raises one "
      f"`::warning title={SANDBOX_NOT_READ}::` annotation. Never printed as "
      "green |")
    w("")
    w(
        "It is a check BESIDE production, never a stage before it. The line "
        "changes no surface's decision, no matrix entry, no re-arm and no exit "
        "code, and it is never recorded as a deployment. It is printed under "
        "the brake and on a dispatch naming one surface too. A run whose "
        "triggering CI run did not conclude `success` no-ops in the plan job's "
        "own shell before the script runs, so it prints no sandbox line."
    )
    w("")
    w(
        "The workflow learns which repository to mint the read token for from "
        f"`release_train.py --repo <owner/name> sandbox-repo`: it writes "
        "`repo=<owner/name>` and `name=<name>` to `$GITHUB_OUTPUT` — both "
        "empty when the file declares no sandbox or declares one the schema "
        "refuses — prints one `release-train: sandbox-repo` line, and exits 0."
    )
    w("")
    w("## What the train decides, in order")
    w("")
    w(
        "One rule set, asked twice: once to build the matrix, and once inside "
        "each surface's own concurrency lane. `no-op` and `held` conclude the "
        "job green — they are the train working; only `refuse` is red."
    )
    w("")
    w(
        "**Ready is a commit, not the head** (DRE-3266, the CEO's amendment "
        "of 2026-09-06). The train releases the newest green commit on the "
        "default branch that is newer than the surface's deployed tag: the "
        "candidates are the first-parent line from the head back to the "
        "commit the newest tag points at, read newest first and at most "
        f"{WALK_BOUND} of them. A green candidate is released — that commit, "
        "not the head; a still-checking one is stepped past; a red one is "
        "stepped past and named, because a red commit is never released. The "
        "run's log names the chosen commit and every commit stepped past with "
        "its reason. The head that was stepped past rides the train its own "
        "CI completion fires. Two reads per candidate (the check runs and the "
        "workflow-runs record that says which of them gate) when that record "
        "ties every check suite, and at most "
        f"{DIRECT_RUN_READ_LIMIT} more (`DIRECT_RUN_READ_LIMIT`) when it does "
        "not, one per workflow run the record left out — so a walk that "
        "exhausts the bound costs at most "
        f"{WALK_BOUND * (2 + DIRECT_RUN_READ_LIMIT)} reads, and "
        f"{2 * WALK_BOUND} when every suite is listed."
    )
    w("")
    w("| Order | Decision | Act | Says |")
    w("| --- | --- | --- | --- |")
    for i, (code, act, says) in enumerate(_ORDER, start=1):
        w(f"| {i} | `{code}` | `{act}` | {says} |")
    w("")
    w(
        f"The brake is the repository variable `{ENV_HOLD}`, read the way "
        "`INTAKE_HOLD` is read — see `standards/release-train.md` for where to "
        "set it and what the surface script owes."
    )
    w("")
    w("## The decision, as a message GitHub delivers")
    w("")
    w(
        "**DRE-4771.** Every run records ONE message per surface it decides "
        "about: a GitHub deployment plus its status, whose payload is the "
        "decision as data. The `plan` job writes it for every surface it does "
        "NOT release — held, every no-op, every refusal, all final for the run "
        "— and the `Release <surface>` job writes it for the one it does, "
        "whatever that job's own decision turns out to be; the record's "
        "`phase` says which of the two wrote it. **The shape is not restated "
        "here:** `docs/release-decision.md` is its document, rendered from "
        "`scripts/release_decision.py`, and it carries the payload field by "
        "field, the state each act maps to and the command a person's hand "
        "clears each code with."
    )
    w("")
    w(
        "It is a REPORT, and the train is not made less reliable by it. The "
        "receipt line above is byte for byte what it was — the outcome is its "
        "own line, `release-train: [<surface>] decision recorded: …`, never "
        "appended to the line the console parses. The write never raises and "
        "never retries, so a refused one is a `decision not recorded: …` "
        "clause and the run is as green as it was. The caller's stub grants "
        "`deployments: write` for it (`standards/release-train.md`); a stub "
        "that doesn't has no train at all, because the plan job asks for it "
        "and GitHub refuses the whole run at startup. The tag stays the only "
        "record a release or its recovery depends on."
    )
    w("")
    w(
        "**Three runs are deliberately not recorded**, because none decides "
        "anything per surface. The first is a run whose triggering CI run did "
        "not conclude `success`: the train no-ops in the plan job's own shell "
        "with an empty matrix, before any surface is read, and the Record "
        "already holds that CI run's own failure. The second is the `channel` "
        "command `promote-channel.yml` runs — it prints where the channel "
        "stands and promotes it, and it is not a train run. The third is a "
        "dispatch naming `rollback_to` with no `surface` (DRE-10627): it "
        "names no surface to decide about, so the plan prints the refusal "
        "naming both inputs and exits 1 before any surface is read."
    )
    w("")
    w("## A deferral is loud, and owes one card")
    w("")
    owners = " or ".join(f"`{p}`" for p in release_deferral.SURFACE_CARD_PREFIXES)
    w(
        "**DRE-5235.** A `deferred:` line with no re-arm clause is still a "
        "`no-op` — its decision, receipt and record are what they were, and "
        "the job concludes as it did — but it is no longer silent. The "
        f"surface job prints a `{release_deferral.WARNING_TITLE}` warning, "
        f"writes a `## {release_deferral.SUMMARY_HEADING}` block on the run's "
        "summary page naming the surface, the commit, the reason and the run, "
        f"and prints the same facts as one `{release_deferral.TAG}:` line in "
        "its log. It then files one card per repo and surface, created in "
        f"`{release_deferral.DEFERRAL_LANE}`: `<repo>: <surface> release "
        "deferred — <first 80 characters of the reason>`, labeled `repo:<repo>`, "
        "`no-code`, `needs-human` and `agent:ops`. A later lap comments on that "
        "card only when the reason changed, numbers, times and commit ids "
        "aside, and the surface's next verified tag closes it "
        f"`{release_deferral.CLOSED_LANE}` under a `Released as <tag>` comment, "
        "whatever lane it sits in by then."
    )
    w("")
    w(
        "**DRE-7900.** A tag cut by hand closes it too. The tool a deferred "
        "line names — `make deploy-console`, say — cuts the surface's tag "
        "outside the train, so the next lap reads the surface "
        f"`{release_deferral.CURRENT_CODE}` and runs no `Release <surface>` "
        "job. The plan job then reads the open card itself, and a "
        f"`{release_deferral.CURRENT_CODE}` lap whose newest tag released the "
        "deferred commit — the tag contains the newest `Commit:` the card "
        "records, on its description or on a later comment — closes it "
        f"`{release_deferral.CLOSED_LANE}` under the same `Released as <tag>` "
        "comment. A tag that does not contain that commit leaves the card "
        f"open, with one `{release_deferral.TAG}: card <id> left open` line. "
        "A lap that finds no open card writes nothing, and a close that "
        "fails — no Linear key, an API error — is one `::warning::` and one "
        f"`{release_deferral.TAG}: card not closed — <why>` line, the plan's "
        "decision, receipt, record and exit code unchanged."
    )
    w("")
    w(
        "A deferral that names its re-arm minute does none of that: it is the "
        "train's own to re-arm, owed to nobody. A deferral an open "
        f"{owners} card on the same repo speaks for is warned of and files no "
        "card and no comment — that card, filed by the surface's own train, "
        "holds every account's release until a person closes it. A card that "
        "cannot be filed — a repository the repo map does not name, "
        "no Linear key, an API error, the budget — is one more `::warning::` "
        f"and one `{release_deferral.TAG}: card not filed — <why>` line, and "
        "never a red run."
    )
    w("")
    w(
        "**A surface that declares `infra` deploys an infrastructure change"
        " by itself** (DRE-10151). When its script defers with a line "
        "opening `deferred: infrastructure-changed:`, the train starts the "
        "caller's `infra-deploy.yml` stub itself, at the same commit, under"
        " its own `github.token` — the stub's `actions: write`, the grant "
        "the re-arm uses. The deferral card it files then carries "
        "`repo:<repo>`, `no-code` and `agent:ops`, without `needs-human`, "
        "and tells no one to deploy by hand: a hand deploy would change the"
        " same stacks the automatic deploy is changing. An open card follows"
        " its newest line (DRE-11538): when its reason changes, a routed line"
        " makes it an automatic card and a hand line makes it a hand card, "
        "with its label, its description and a comment saying which, and the"
        " train's one `🚀 infra-deploy-started:` comment on a card filed with"
        " the old instruction says that it no longer applies. An open `RELEASE ROLLED BACK:` or `RELEASE "
        "BROKEN:` card on the repo, or a Linear read that fails, starts "
        "nothing, and the next lap tries again. The train is the one owner "
        "of every retry at a commit, and it decides through "
        "`infra_deploy.run_state`: a run that is live, or a newest run that"
        " concluded `success`, counts as started; a cancelled deploy is "
        "started again, because GitHub cancels a pending deploy when a "
        "newer train lap queues behind it; and a commit is tried at most "
        "twice, a deploy the CEO's yes started included, after which the "
        "next merge is tried by itself. Of everything a deploy can meet, "
        "a delete or a replacement that is not routine waits for the CEO. "
        "Every outcome is one "
        "`release-train: [<surface>] infra deploy …` line in the surface "
        "job's `Run the surface` step, and a dispatch that fails is one "
        "more warning, never a red run. A surface that declares no `infra` "
        "is unchanged."
    )
    w("")
    w("## A rollback, by hand, for one surface")
    w("")
    w(
        "**DRE-10627, epic DRE-10224.** The train rolls a surface back only "
        "when a hand dispatch names it: `surface` and `rollback_to`, the tag "
        "to go back to. It never rolls back on its own. The plan reads the "
        f"brake first — under `{ENV_HOLD}`, the repository's or the "
        "organization's, a rollback is `held` and nothing runs — then "
        "requires `rollback_to` to be a tag of the surface's series older "
        "than its newest, and the surface to declare a `rollback_script`. "
        "Nothing else holds it: not the spacing, the window or `auto`, and "
        "not green-at-SHA, because a rollback cuts no tag and releases "
        "nothing new. `rollback_to` with no `surface` is refused naming both "
        "inputs, and a dispatch with `rollback_to` empty is the ordinary hand "
        "dispatch."
    )
    w("")
    w(
        "The `Release <surface>` job checks out the default branch's head, "
        "assumes the caller's release role, asks the same rule again, and "
        "runs `bash <rollback_script>` in the `Run the surface` step with "
        "`VERSION=<rollback_to>` and the job's `GH_TOKEN` — what the script "
        f"writes its own rollback deployment with. The train hands it no "
        f"override (`{'`, `'.join(NEVER_HANDED)}` is removed from its "
        "environment), cuts no tag and advances nothing. Its output, both "
        "streams in the order written, is the job's log; exit 0 records "
        "`rolled-back`, and any other exit fails the job and records "
        f"`rollback-failed`, whose reason quotes the first `{STOP_PREFIX}` "
        "line the script printed."
    )
    w("")
    w(
        "**Nothing in the train keeps a rollback in place.** The newest tag "
        "is still the rolled-off one and contains the head, so the surface "
        "reads `current` and a hand dispatch ships nothing — and `rollback_to` "
        "can never name the newest tag — until a new merge touches the "
        "surface's paths, when the next green commit ships it forward again. "
        f"The only hold is the brake, put on after the rollback lands. "
        "`standards/release-train.md` says what a rollback does not undo."
    )
    w("")
    w("## The trigger, and what the stub must declare")
    w("")
    w(
        "**The train is never stopped** (DRE-3263, the CEO's rule of "
        "2026-09-06). If the commit is ready it goes; if it is not, the train "
        "leaves without it and the next train picks it up. A gating check "
        "still running is therefore a `no-op` that names it — never a wait, "
        "never a refusal — and the run that picks the commit up is the one "
        "fired by CI completing on the default branch. A `push` fires BEFORE "
        "that commit's CI has started, so a push-triggered stub would find CI "
        "pending on every run and release only from the schedule. The stub in "
        "every caller (`.github/workflows/release-train.yml`) must declare "
        "exactly this:"
    )
    w("")
    w("```yaml")
    w("on:")
    w("  workflow_run:")
    w('    workflows: ["CI"]')
    w("    types: [completed]")
    w("    branches: [main]")
    w("  schedule:")
    w('    - cron: "0 13 * * *"')
    w('    - cron: "0 12 * * *"')
    w("  workflow_dispatch:")
    w("    inputs:")
    w("      surface:")
    w("        type: string")
    w("        required: false")
    w('        default: ""')
    w("      not_before:")
    w("        type: string")
    w("        required: false")
    w('        default: ""')
    w("      rollback_to:")
    w("        type: string")
    w("        required: false")
    w('        default: ""')
    w("")
    w("permissions:")
    w("  id-token: write")
    w("  contents: write")
    w("  checks: read")
    w("  actions: write")
    w("  deployments: write")
    w("  pull-requests: read")
    w("```")
    w("")
    w(
        "The waiting and planning jobs ask for `contents: read`, `checks: "
        "read`, `actions: write` and `deployments: write`, and a stub that "
        "grants less than those four starts no run. The release job declares "
        "no rights of its own, so it holds everything the stub grants, and it "
        "uses the rest: `contents: write` pushes the tag, for one. The jobs "
        "and secrets that complete the stub are in "
        "`standards/release-train.md`."
    )
    w("")
    w(
        "`workflows: [\"CI\"]` is the `name:` of the caller's CI workflow, "
        "and `branches: [main]` is the branch that CI ran on. On that event "
        "the reusable workflow reads the commit from "
        "`github.event.workflow_run.head_sha` and proceeds only when "
        "`github.event.workflow_run.conclusion` is `success`; a CI run that "
        "concluded anything else is a `no-op` that says so, and the commit "
        "waits for the repair the medic files. The schedule and the hand "
        "dispatch read the head of the branch at that moment, as before."
    )
    w("")
    w(
        f"Which check runs on the commit COUNT is decided in one place — "
        "`merge_gate.gating_check_runs`, the same classifier the merge gate's "
        "all-green rule rests on. A check run counts when GitHub's own "
        "workflow-runs record says the commit itself triggered it (`push`, "
        "`pull_request`, `pull_request_target`) and it is not a review "
        "workflow or the train's own stub; a fix agent, the medic, the sweep, "
        "a hand dispatch and the train's own run all report against the "
        "default branch's head without being about it, and are ignored by "
        "that origin — never by name. Every no-op and refusal line names what "
        "was read and what was ignored, by producing workflow file."
    )
    w("")
    w(
        "**DRE-11486.** GitHub's `actions/runs?head_sha=` listing does not "
        "always tie a check run to its run: it can leave a new run out, or "
        "list it under a `check_suite_id` its check runs do not carry. On "
        "2026-12-18 two jobs of a scheduled Reconcile run, `call / arm` and "
        "`call / sweep`, were counted that way and held Portico's portals "
        "release for 4h 37m. So before the classifier reads the record, "
        "`fetch_checks` ties each check run whose suite no listed run carries "
        "to the run its `details_url` names: the listed run with that id, "
        "else one direct read of `actions/runs/<id>`, at most "
        f"{DIRECT_RUN_READ_LIMIT} per SHA (`DIRECT_RUN_READ_LIMIT`). It adds "
        "a copy of that run to the record under the check run's own suite "
        "id, keeping the run's `path` and `event`, and the classifier decides "
        "as it does for every other run. A check run with no suite, a "
        "`details_url` that names no run, a suite whose check runs name more "
        "than one run, a direct read that fails, a run read back that is not "
        "on the commit, and a read past the limit all stay counted, as "
        "before. When every suite is listed, nothing more is read. The "
        "infrastructure deploy's green-at-SHA gate calls the same "
        "`fetch_checks`, so it gets the same answer."
    )
    w("")
    w("## A no-op that names a minute re-arms itself")
    w("")
    w(
        "**DRE-3559.** A run that no-ops on the spacing names the minute the "
        "next release may be cut; one that no-ops on the window names the "
        "window's next open. Neither is a trigger, so the run re-arms itself: "
        "it dispatches the caller's own stub once, `gh workflow run "
        "<stub> -f not_before=<UTC minute>`, under the train's own "
        "`github.token` — which is why the stub grants `actions: write` and "
        "declares the `not_before` dispatch input. The re-armed run's `wait` "
        "job sleeps until that minute, never longer than the largest "
        f"`spacing_minutes` among the `auto: true` surfaces plus "
        f"{WAIT_SLACK_MINUTES} minutes (at most {WAIT_CEILING_MINUTES}), and "
        "then the ordinary decision runs — green-at-SHA, the spacing, the "
        "window and the brake, nothing bypassed. A minute further away than "
        "that bound is not re-armed: a sleeping run holds a runner the whole "
        "time, and the line says the next CI completion or the stub's own "
        "morning cron wakes the train instead."
    )
    w("")
    w(
        "The no-op's line gains one clause: `— re-armed for HH:MM PT`, `— "
        "re-armed for HH:MM PT (already waiting: <run>)` when a run is "
        "already armed for that minute, `— not re-armed: …` past the bound, "
        f"or `— re-arm skipped: {LACKS_NOT_BEFORE}` / `— re-arm skipped: "
        f"{LACKS_ACTIONS_WRITE}` for a stub that cannot be dispatched that "
        "way. None of them fails the run. A stub that grants less than "
        "`actions: write` has no train at all, so the last clause is left for "
        "a dispatch that GitHub refuses anyway. A hold, the brake, `auto: false`, "
        "`current`, `ci-pending`, a refusal and a release re-arm nothing: a "
        "person, or the next CI completion, owns those."
    )
    w("")
    w(
        "**DRE-6005.** A `deferred:` line that ends `— re-arm in <N> minutes` "
        "names a minute too — a transient deferral, another writer "
        "mid-release, is over in minutes rather than owed to a person — and "
        "the surface job re-arms for it the same way: the same bound, the "
        "same collapse onto a run already waiting, the same clauses after the "
        "`deferred:` sentence, and never a red run."
    )
    w("")
    w(
        "**Two no-ops inside one spacing window produce one re-arm.** Both "
        "name the same minute; before dispatching, the plan reads the stub's "
        "in-flight dispatched runs and finds one whose wait job is named "
        f"`{WAIT_JOB_PREFIX} <that minute>`. The wait job's concurrency group "
        "is keyed on the repository and the minute as the backstop: if two "
        "plans race past that read, one run sleeps and the other queues "
        "behind it without holding a runner, then finds the minute passed and "
        "goes straight to a decision the per-surface release lane serialises "
        "— the second reads current, and nothing is released twice."
    )
    w("")
    w(
        "**DRE-12975, in " + ", ".join(f"`{repo}`" for repo in sorted(ONE_WAIT_REPOS))
        + " first.** There a run still waiting for that minute *or an earlier "
        "one* is enough, so the project keeps one waiting run. It decides every "
        "surface afresh when it wakes and re-arms for the exact minute if one "
        "still holds. The `(already waiting: <run>)` clause names the minute "
        "that run wakes, which may be earlier than the surface's own; the "
        "decision record's `re_arm_at` still carries the surface's own minute. "
        "A run whose wait has ended doesn't count, nor does one "
        f"more than {STUCK_AFTER_MINUTES} minutes past its time, which is stuck. "
        "With one wait, canceling it by hand leaves nothing to wake the train "
        "until the next finished CI run or the morning cron."
    )
    w("")
    w(
        "**A re-armed run walks from the head it wakes to (DRE-3791).** A "
        "dispatched run's `github.sha` is fixed at dispatch, and the plan's "
        "checkout has no `ref:` — so a run that slept would walk from the "
        "commit it was dispatched at. The plan is handed the run's "
        "`not_before`; a run that carries one fetches the default branch's "
        "tip from `origin`, moves its checkout there, and walks from it, so a "
        "merge that is green when the train fires is in the release and one "
        "still checking is stepped past as ever. The run's line names the "
        "head it walked from and the one it was dispatched at. A tip that "
        "cannot be re-read is a `::warning::` naming the dispatch-time commit "
        "the run walks from instead. Every run that was not re-armed walks "
        "from the head it was handed."
    )
    w("")
    return "\n".join(out)


#: The decision order, once, for the document. The code strings are the ones
#: `decide()` returns, so a renamed reason breaks the render rather than
#: quietly publishing a reason nothing emits.
_ORDER = (
    ("held", HELD, f"`{ENV_HOLD}` is set: every surface exits held, once each, "
                   "before any surface job exists"),
    ("channel-current / channel-advancing / channel-blocked / channel-unknown",
     NO_OP,
     "the surface records a channel another train advances — the release "
     "train never runs it, and since DRE-3568 the row says where it is: "
     "`current` at the head; `advancing` when behind with the gate "
     f"(`{CHANNEL_GATE}` on the default branch) running or green past the "
     "channel with that commit's own unit suite green or still running; "
     "`blocked` when behind and the gate's latest run failed, was "
     "cancelled or has judged nothing since the channel, or is green beside "
     f"a `Pipeline Tests` push run (`{UNIT_GATE}`) on that commit that is red, "
     "missing or ended with no verdict — the row names that run where there is "
     f"one, and `{UNIT_SUITE_SCENARIO}` as its one scenario (DRE-6993) — this "
     "one names the "
     "run, its failing scenarios and how long the channel has been behind, and "
     "raises a `::warning::` and a `## Blocked` step summary; `unknown` when a "
     "read failed, which warns too and is never a green. Each prints one "
     f"`{CHANNEL_RECEIPT_TAG}: state=… behind=… since=… tag=… head=… gate=… "
     "scenarios=…` receipt line the console parses"),
    ("no-script", NO_OP, "the surface declares no script"),
    ("auto-false", NO_OP, "unattended runs skip an `auto: false` surface; a "
                          "hand dispatch runs it"),
    ("current", NO_OP, "nothing under the surface's `paths` has changed since "
                       "its newest tag, or only what its `ignore` names — "
                       "documentation by default, and the line names up to "
                       f"{DOCUMENTATION_NAMED} of those files (DRE-5375)"),
    ("spacing", NO_OP, "the newest tag in the series is younger than "
                       "`spacing_minutes`; the line names the first whole "
                       "minute a release may be cut, and the run re-arms "
                       "itself for it (DRE-3559)"),
    ("window", NO_OP, "the America/Los_Angeles clock is outside the window; a "
                      "hand dispatch runs anyway, and an unattended run "
                      "re-arms itself for the window's next open when that is "
                      "inside the wait bound"),
    ("ci-pending", NO_OP, "no candidate is green yet — the newest still "
                          "checking is named, the train leaves without it, "
                          "and the run its CI completion fires takes it "
                          "(never a wait: the train is never stopped)"),
    ("ci-red / ci-absent", REFUSE,
     "every candidate is red, or no gating check has reported on it — each "
     "named in the refusal, with what was read and what was ignored; a red "
     "commit is never released"),
    ("walk-bound", REFUSE,
     f"{WALK_BOUND} candidates read newest-first and none green, with more "
     "behind them — the surface is too far behind to walk; release it by "
     "hand, or raise the bound"),
    ("repeat-failure", REFUSE,
     "asked in the surface's own `Release <surface>` job, after the rules "
     "above and green-at-SHA said it would release and before its script "
     "runs (DRE-11343): the surface's two newest counted decision records "
     "are both failed releases (`script-failed`, `no-tag`, "
     "`tag-not-annotated`, `tag-elsewhere`), so the script is not called. "
     "Only `released` and those four count, phase `release`; every other "
     "record, this one included, is skipped. The line names the two failed "
     "runs and the hand dispatch naming the surface that tries once — the "
     "train's own wake-up, a `schedule` and a `workflow_run` all get the "
     f"stop. The records are read newest first, at most {FAILURE_STOP_PAGES} "
     f"pages of {FAILURE_STOP_PER_PAGE}; a read that fails or finds fewer "
     "than two releases stops nothing and says so in one line"),
    ("deferred", NO_OP, "the script exited 0 printing `deferred: …` — the "
                        "deployment is owed to a person, and that is not a "
                        "failure; a line that ends `— re-arm in <N> minutes` "
                        "re-arms the train for that minute (DRE-6005), and "
                        "any other warns and files its card (DRE-5235)"),
    ("released", RELEASE, "the script ran and the train verified the annotated "
                          "tag it cut at the released commit"),
    # A rollback by hand (DRE-10627): asked only of a dispatch naming
    # `surface` AND `rollback_to`, after the brake.
    ("rollback", RELEASE,
     "a hand dispatch naming `surface` and `rollback_to`, with the brake off, "
     "a target that is a tag of the surface's series older than its newest, "
     "and a declared `rollback_script` (DRE-10627): the plan selects the "
     "surface for its `Release <surface>` job at the head and records "
     "nothing, as for a release it selects. Neither the spacing, the window, "
     "`auto` nor green-at-SHA holds it — a rollback cuts no tag and releases "
     "nothing new — and under the brake it is `held`, as a release is"),
    ("rolled-back", NO_OP,
     "the surface job ran `rollback_script` with `VERSION=<rollback_to>` and "
     "it exited 0 — no tag is cut, so the surface reads `current` until a "
     "new merge touches its paths, and that merge ships it forward again"),
    ("rollback-failed", REFUSE,
     "`rollback_script` exited non-zero — its own refusal, which the train "
     "never overrides; the reason quotes the first line it printed that "
     f"opens `{STOP_PREFIX}`, or says {ROLLBACK_OWN_WORDS}"),
    ("rollback-target", REFUSE,
     "`rollback_to` is not a tag of the surface's series older than its "
     "newest — the train cannot tell which tag is running, so the newest is "
     "never a target"),
    ("no-rollback-script", REFUSE,
     "the surface declares no `rollback_script`, so the train has nothing to "
     "roll it back with"),
)


# ---------------------------------------------------------------------------
# The CLI the workflow calls
# ---------------------------------------------------------------------------

def _emit_output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{name}={value}\n")


def _warning(title: str, text: str, out=print) -> None:
    """One GitHub annotation, so the run list shows it without opening the
    log. One line: a newline would end the annotation."""
    out(f"::warning title={title}::{' '.join(text.split())}")


def _step_summary(heading: str, lines) -> None:
    """A block on the run's summary page (`$GITHUB_STEP_SUMMARY`), when
    there is one. The small generic mechanism a deferral (DRE-3526) and the
    channel row (DRE-3568) both use: a heading, then the lines."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(f"## {heading}\n\n")
        for line in lines:
            fh.write(f"{line}\n")
        fh.write("\n")


def _whats_new_not_published(surface: str, tag: str, problem: str) -> None:
    """A release whose `whats-new.json` was not published says so where a
    person looks (DRE-5516): one annotation and one summary block. The release
    itself is live; `whats_new_release.py publish` re-runs the file by hand."""
    _warning("What's new not published", problem)
    _step_summary("What's new not published", [
        f"`{surface}` released as `{tag}`, but its `whats-new.json` was not "
        f"published: {problem}",
        "",
        "The caller's stub grants `pull-requests: read` (standards/"
        "release-train.md, the stub block) — agent-bureau's and portico's "
        "stubs do since DRE-5579 and DRE-5534. Once it does, "
        "`whats_new_release.py publish` writes this release's file by hand.",
    ])


def _announce_channel(decision: Decision, out=print) -> None:
    """The channel row's second receipt line, and — when it is blocked or
    unknown — the warning and the summary block that make a green run say
    what did not ship."""
    channel = decision.channel
    if channel is None:
        return
    out(channel.receipt())
    if not channel_warns(decision):
        return
    heading = "Blocked" if decision.code == "channel-blocked" else "Unknown"
    _warning(f"pipeline channel {channel.state}", decision.reason, out=out)
    _step_summary(heading, [decision.reason, "", f"`{channel.receipt()}`"])


def _announce_sandbox(repo: str, data, out=print) -> None:
    """The sandbox's one line (DRE-9831), after every surface line, when the
    file declares one — and, when it could not be read, one `Sandbox not
    read` warning. It is handed nothing a surface decided and returns
    nothing, so it cannot change a decision, the matrix or the exit code."""
    if SANDBOX_KEY not in data:
        return
    sandbox = fetch_sandbox(sandbox_repo(data, repo))
    out(sandbox.line(repo))
    if sandbox.state == "unknown":
        _warning(SANDBOX_NOT_READ, f"{sandbox.repo}: {sandbox.detail}", out=out)


def _record_decision(decision: Decision, *, entry, repo: str, phase: str,
                     sha: str, head: str, deployed, now: datetime,
                     out=print) -> str:
    """Send this surface's ONE decision message for the run (DRE-4771), and
    print the outcome as its own line.

    Its own line, `release-train: [<surface>] <clause>`, and never appended to
    the receipt: the receipt is the line agent-bureau's console parses
    (`release_train_health.py`), and every test that pins one pins it byte for
    byte. The caller prints the receipt AFTER this, so the receipt stays the
    run's last line for the surface.

    Nothing here can change a decision or fail a run. `release_decision.write`
    never raises and returns the clause either way — a refused write is
    `decision not recorded: …`, with the full text logged behind it under
    `release_decision`'s own tag.
    """
    record = release_decision.record(
        decision, repo=repo, surface=entry, phase=phase, sha=sha, head=head,
        deployed=deployed, now=now, env=os.environ)
    clause = release_decision.write(
        record, repo=repo,
        out=lambda line: out(f"{TAG}: [{entry.name}] {line}"))
    out(f"{TAG}: [{entry.name}] {clause}")
    return clause


def _now() -> datetime:
    """The clock the CLI reads — one seam, so a test can set it."""
    return datetime.now(tz=PT)


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _re_arm(args, data, planned, now) -> tuple:
    """Act on the plan's re-arm: (the clause for the line, the minute armed
    or `""`). Every path returns; none raises and none fails the run.

    Order: the stub is read for its `not_before` input first (an old stub is
    skipped without spending a call it would refuse); then the in-flight runs
    are read for one already armed for the minute, or for an earlier one in
    `ONE_WAIT_REPOS` (the collapse: the clause names that run's minute); only then
    is the stub dispatched. An unreadable listing still dispatches — a
    duplicate is collapsed by the wait job's concurrency group, whereas a
    missing re-arm is the bug this exists to fix."""
    outcome = re_arm_plan(planned, now=now, bound_minutes=wait_bound_minutes(data))
    if not outcome.dispatch:
        return outcome.note, ""
    not_before = iso_utc(outcome.at)
    try:
        stub = (Path(args.repo_root) / args.workflow).read_text(encoding="utf-8")
    except OSError:
        stub = None   # unreadable here: let GitHub answer the dispatch
    if stub is not None and not stub_declares_not_before(stub):
        return (f"re-arm skipped: {LACKS_NOT_BEFORE} — {args.workflow} declares "
                f"no `not_before` dispatch input (standards/release-train.md)"), ""
    unread = ""
    try:
        waiting = armed_run(fetch_armed_runs(args.repo, args.workflow), not_before,
                            own_run_id=os.environ.get("GITHUB_RUN_ID"),
                            or_earlier=args.repo in ONE_WAIT_REPOS, now=now)
    except RuntimeError as err:
        waiting = None
        unread = (f" (the in-flight runs could not be read — {err}; dispatched "
                  f"anyway, and the wait job's concurrency group collapses a "
                  f"duplicate)")
    if waiting:
        return (f"re-armed for {_pt_minute(waiting.at)} (already waiting: "
                f"{waiting.url})"), iso_utc(waiting.at)
    try:
        dispatch_re_arm(args.repo, args.workflow, args.default_branch, not_before)
    except RuntimeError as err:
        return re_arm_failure(str(err)), ""
    return f"{outcome.note}{unread}", not_before


def _cmd_wait(args) -> int:
    """A re-armed run's first job: sleep until the minute, bounded, then let
    the plan decide. Exits 0 on every path — a wait never stops the train."""
    try:
        bound = wait_bound_minutes(load(args.file))
    except (OSError, ValueError, TypeError):
        bound = WAIT_CEILING_MINUTES
    seconds, line = wait_seconds(args.not_before, _now(), bound)
    print(line)
    if seconds > 0:
        _sleep(seconds)
    return 0


def _cmd_schema(args) -> int:
    problems = check_schema(load(args.file), repo_root=args.repo_root,
                            repo=args.repo)
    if problems:
        print(f"{TAG}: {args.file} is malformed —")
        for problem in problems:
            print(f"  {problem}")
        return 1
    declared = ", ".join(surfaces(load(args.file))) or "no surfaces"
    print(f"{TAG}: {args.file} is well formed ({declared})")
    return 0


def _cmd_sandbox_repo(args) -> int:
    """The declared sandbox, for the workflow that mints its read token
    (DRE-9831): `repo=<owner/name>` and `name=<name>` in `$GITHUB_OUTPUT`,
    both empty when the file declares no sandbox, declares one the schema
    refuses, or cannot be read, and one `sandbox-repo` line saying which.
    Exit 0 always — a malformed key is the `schema` step's refusal."""
    try:
        data = load(args.file)
    except (OSError, ValueError) as err:
        data, said = {}, f"{args.file} could not be read ({err})"
    else:
        said = f"{args.file} declares no sandbox"
    full = ""
    if isinstance(data, dict) and SANDBOX_KEY in data:
        problems = _sandbox_problems(data[SANDBOX_KEY], args.repo)
        if problems:
            said = (f"the `{SANDBOX_KEY}` key is malformed — {problems[0]}; "
                    f"the schema step refuses it")
        else:
            full = sandbox_repo(data, args.repo)
            said = f"reads {full} (roster slug {data[SANDBOX_KEY]})"
    _emit_output("repo", full)
    _emit_output("name", full.split("/", 1)[1] if full else "")
    print(f"{TAG}: sandbox-repo {args.repo or '?'} — {' '.join(said.split())}")
    return 0


def _cmd_node_dir(args) -> int:
    """The surface's `node_dir` as ONE line, `node_dir=<value>`, for the
    release job's `$GITHUB_OUTPUT` (DRE-8463) — empty when the surface
    declares none, or declares null (DRE-11490). A surface the file does not
    declare, or a value the schema refuses, prints the empty line too, with
    the reason on stderr and exit 1: the line is always there, and a refused
    value never reaches the output."""
    entry = (load(args.file).get("surfaces") or {}).get(args.surface)
    if not isinstance(entry, dict):
        print("node_dir=")
        print(f"{TAG}: {args.file} declares no surface {args.surface!r}",
              file=sys.stderr)
        return 1
    if entry.get("node_dir") is None:
        print("node_dir=")
        return 0
    problems = _node_dir_problems(entry["node_dir"], args.repo_root)
    if problems:
        print("node_dir=")
        for problem in problems:
            print(f"{TAG}: {args.surface}.node_dir: {problem}", file=sys.stderr)
        return 1
    print(f"node_dir={entry['node_dir']}")
    return 0


def _cmd_arch(args) -> int:
    """The surface's chip as ONE line, `arch=<value>`, for infra-deploy's
    `chip` job's output (DRE-11236) — empty when it declares none. The value
    is checked as `schema` checks it; an unknown one prints the empty line,
    the refusal naming the surface and the value on stderr, and exits 1, so
    `deploy` never starts. Only this surface's `arch` is read: a surface the
    file does not declare is the gate's refusal to make, in its own words."""
    try:
        entry = (load(args.file).get("surfaces") or {}).get(args.surface)
    except (OSError, ValueError, AttributeError) as err:
        print("arch=")
        print(f"{TAG}: {args.file} could not be read ({err}); the gate reads it next",
              file=sys.stderr)
        return 0
    if not isinstance(entry, dict):
        print("arch=")
        print(f"{TAG}: {args.file} declares no surface {args.surface!r}; the "
              f"gate refuses it next")
        return 0
    if "arch" not in entry:
        print("arch=")
        return 0
    problems = _arch_problems(entry["arch"])
    if problems:
        print("arch=")
        for problem in problems:
            print(f"{TAG}: refusing to deploy — {args.surface}.arch: {problem}",
                  file=sys.stderr)
        return 1
    print(f"arch={entry['arch']}")
    if entry["arch"] == INTEL:
        print(f"{TAG}: {intel_note(args.surface)}")
    return 0


def _cmd_plan(args) -> int:
    # `rollback_to` is read only beside a non-empty `surface` (DRE-10627). On
    # its own it decides no surface, so nothing is recorded: the plan says so,
    # naming both inputs, and fails before anything is read.
    if args.rollback_to and not args.surface:
        print(f"{TAG}: refuse {args.repo} — `rollback_to` ({args.rollback_to}) "
              f"was given with no `surface`: a rollback is asked of ONE "
              f"surface, so `rollback_to` is read only beside a non-empty "
              f"`surface` — nothing runs and nothing is recorded")
        _emit_output("matrix", "[]")
        return 1
    # A re-armed run re-reads the head BEFORE anything is read off the
    # checkout (DRE-3791): its event sha is the commit it was dispatched at,
    # and the release.json, the stub and the walk all belong to the head it
    # woke to. Every other run walks from the head it was handed.
    head = args.head
    if (args.not_before or "").strip():
        woken = wake_head(args.repo_root, args.default_branch, args.head,
                          args.not_before)
        if woken.warning:
            _warning("Release train walked from its dispatch-time commit",
                     woken.warning)
        print(woken.line)
        head = woken.head
    data = load(args.file)
    problems = check_schema(data, repo_root=args.repo_root, repo=args.repo)
    if problems:
        print(f"{TAG}: refusing to run — {args.file} is malformed:")
        for problem in problems:
            print(f"  {problem}")
        return 1
    now = _now()
    planned = plan(data, repo_root=args.repo_root, head=head,
                   now=now, brake=brake(),
                   dispatched_surface=args.surface or None, repo=args.repo,
                   rollback_to=args.rollback_to)
    note, armed = _re_arm(args, data, planned, now) if args.re_arm else ("", "")
    for entry, decision in planned:
        if entry.arch == INTEL:
            # Where an x64 surface's job is sent (DRE-11236), so a person
            # reading a run whose job waits is not left guessing.
            print(f"{TAG}: {intel_note(entry.name)}")
        shown = decision
        if note and decision.re_arm_at is not None:
            # The clause rides on the no-op's own line, after the sentence the
            # console's release row reads its code from (DRE-3336), so the row
            # still reads the spacing or window hold — now with its re-arm.
            shown = decision._replace(reason=f"{decision.reason} — {note}")
        if not decision.releases:
            # The plan's decision is FINAL for every surface it does not send
            # to a `Release <surface>` job — held, every no-op, every refusal
            # — so this run records it, from `shown`: the re-arm clause is
            # part of the sentence the receipt prints, so it is part of the
            # sentence the record carries. A surface that IS releasing is
            # recorded by its own job, whose decision is not made yet.
            deployed = newest_tag(args.repo_root, entry.tag_series)[0]
            _record_decision(shown, entry=entry, repo=args.repo, phase="plan",
                             sha=head, head=head, now=now, deployed=deployed)
            # A `current` lap runs no `Release <surface>` job, so a tag cut
            # by hand would never reach `release_deferral.report` (DRE-7900):
            # the plan closes the open deferral card itself when that tag
            # contains the commit the card was deferred on. Never raises.
            release_deferral.report_current(
                decision, repo=args.repo, surface=entry.name, tag=deployed,
                released=lambda commit, tag=deployed: tag_contains(
                    args.repo_root, tag, commit),
                warning=_warning)
        print(shown.receipt(args.repo, entry.name, decision.sha))
        _announce_channel(decision)
    _announce_sandbox(args.repo, data)
    _emit_output("matrix", json.dumps(matrix(planned)))
    _emit_output("head", head)
    if args.re_arm:
        _emit_output("re_arm", armed)
    # A refusal is loud here too — a red-only or too-far-behind surface
    # fails the plan, the way it would fail the surface job.
    return 0 if all(decision.ok for _, decision in planned) else 1


def _cmd_channel(args) -> int:
    """Where the channel stands, as the one receipt line — for
    `promote-channel.yml`, which prints it through THIS code so the console
    never needs a second format. Reporting only: exit 0 always, and a
    read that fails prints `unknown` with a warning, never a number."""
    data = load(args.file)
    channels = [entry for entry in surfaces(data).values()
                if entry.record == "channel"]
    if not channels:
        print(f"{TAG}: {args.file} declares no `channel` surface")
        return 0
    entry = channels[0]
    head = args.head
    try:
        if not head:
            # The promote path: measure against the DEFAULT BRANCH HEAD, the
            # same question the train's plan answers — never the candidate.
            head = default_branch_head(args.repo, args.default_branch)
        channel = fetch_channel(args.repo, entry, head,
                                gate_run=args.gate_run or None,
                                default_branch=args.default_branch)
    except RuntimeError as err:
        channel = Channel(CHANNEL_UNKNOWN, None, None, None, head or None, None,
                          (), str(err))
    decision = decide(entry, datetime.now(tz=PT), None, "behind",
                      ASSUMED_GREEN, None, channel=channel)
    _announce_channel(decision)
    _emit_output("state", channel.state)
    _emit_output("behind", "unknown" if channel.behind is None else str(channel.behind))
    _emit_output("scenarios", ",".join(channel.scenarios) or "none")
    _emit_output("receipt", channel.receipt())
    return 0


def _cmd_release(args) -> int:
    data = load(args.file)
    entry = surfaces(data).get(args.surface)
    if entry is None:
        print(f"{TAG}: {args.file} declares no surface {args.surface!r}")
        return 1
    now = _now()
    if args.rollback_to:
        return _cmd_rollback(args, entry, now)
    # What the surface stands at BEFORE this job decides anything — the same
    # value `release()` reads at its own first line, read here because the
    # record needs it whatever the decision turns out to be.
    deployed, _ = newest_tag(args.repo_root, entry.tag_series)
    # The head the plan walked from (DRE-4771). This job carries no `--head`
    # — the workflow passes the plan's CHOSEN commit and nothing else — so it
    # is read off the runner: `GITHUB_SHA` on a `workflow_run`, a `schedule`
    # and a hand dispatch IS the commit the plan's checkout landed on and
    # walked from. On a re-armed run the plan re-read the branch's tip when it
    # woke (DRE-3791) and this is the commit it was dispatched at; outside CI
    # there is none, and the chosen commit stands in rather than a null.
    head = os.environ.get("GITHUB_SHA") or args.sha

    def write_decision(decided: Decision) -> str:
        return _record_decision(decided, entry=entry, repo=args.repo,
                                phase="release", sha=args.sha, head=head,
                                deployed=deployed, now=now)

    def decided_hook(decided: Decision) -> None:
        """The record, then — beside it, whatever the record did — the
        deferral notice (DRE-5235): a deferral with no re-arm minute is loud
        and files its card, a verified tag closes it. `report` never raises."""
        # Read before this failure is written, so it is never its own
        # predecessor (DRE-14455).
        failed_before = fails_again(
            entry, decided, lambda page: fetch_decision_page(args.repo, page))
        clause = ""
        try:
            clause = write_decision(decided)
        finally:
            # A failed release's line for Slack (DRE-14455). Never raises.
            hand_off_failure(
                entry, decided, repo=args.repo, sha=args.sha, last=deployed,
                stopped=failed_before and clause.startswith("decision recorded:"))
            release_deferral.report(decided, repo=args.repo,
                                    surface=args.surface, sha=args.sha,
                                    warning=_warning,
                                    step_summary=_step_summary,
                                    infra=bool(entry.infra))
            # After the card, whether or not one was filed (DRE-10151): an
            # infrastructure deferral of a surface declaring `infra` starts
            # its own deploy at this commit. Never raises.
            start_infra_deploy(decided, entry=entry, repo=args.repo,
                               sha=args.sha, ref=args.default_branch)

    def after_release(previous, decided: Decision) -> None:
        """The surface is live: publish its `whats-new.json`, then write the
        Linear release with the same items (DRE-5516). Whatever either
        raises is `release()`'s one warning line, never a changed decision."""
        released = dict(data=data, surface_name=args.surface, repo=args.repo,
                        repo_root=args.repo_root, version=decided.tag,
                        sha=args.sha, previous_tag=previous,
                        out=lambda line: print(f"{TAG}: [{args.surface}] {line}"))
        collected = whats_new_release.write(**released) or {}
        problem = collected.get("problem")
        if problem:
            _whats_new_not_published(args.surface, decided.tag, problem)
        # The script's own summary (DRE-12618), read once: the release page
        # and the Slack post show this one text. Never raises.
        summary = script_summary(entry.name, out=released["out"])
        if summary:
            whats_new_release.write_page(repo=args.repo, tag=decided.tag,
                                         text=summary, out=released["out"])
        # The Slack post's hand-off (DRE-11823), before the Linear writer so
        # nothing it does can lose the post. Never raises.
        hand_off_release(entry, repo=args.repo, tag=decided.tag,
                         collected=collected, summary=summary)
        release_linear.write(**released, whats_new=collected.get("items") or [])

    try:
        decision = release(
            entry, repo=args.repo, repo_root=args.repo_root, sha=args.sha,
            now=now, brake=brake(), dispatched=args.dispatched,
            checks=lambda: fetch_checks(args.repo, args.sha),
            # The failure stop (DRE-11343) reads the train's own decision
            # records under this step's GH_TOKEN; a failed read stops nothing.
            decisions=lambda page: fetch_decision_page(args.repo, page),
            on_released=after_release,
            on_decided=decided_hook,
            # What a release that is cut off leaves for Slack (DRE-14581).
            running=lambda started: mark_running(
                entry, started, repo=args.repo, sha=args.sha, last=deployed),
            # A deferral that names its minute re-arms the train from here
            # (DRE-6005), through the plan's own `_re_arm`: the same bound,
            # collapse, dispatch and clauses, and never a red run.
            re_arm=((lambda decided: _re_arm(args, data, [(entry, decided)],
                                             now)[0])
                    if args.re_arm else None),
        )
    except RuntimeError as err:
        # FAIL CLOSED. An unreadable answer is not a green one — the same rule
        # `check_train_in_flight.py` states as "UNKNOWN is never clear". It is
        # a decision like any other, and it is made out here, past the hook —
        # so it is recorded here, before the receipt.
        decision = Decision(REFUSE, "unreadable", str(err))
        write_decision(decision)
        print(decision.receipt(args.repo, args.surface, args.sha))
    return 0 if decision.ok else 1


def script_summary(surface: str, *, environ=None, out=print) -> str | None:
    """The summary the surface's script left (DRE-12618), or None. A file that
    cannot be read, or says nothing, is one line and the same as no file."""
    temp = (os.environ if environ is None else environ).get("RUNNER_TEMP")
    if not temp:
        return None
    text, why = release_slack.read_summary(
        release_slack.summary_path(temp, surface))
    if why:
        out(f"the script's {release_slack.SUMMARY_NAME} is {why} — the release "
            f"goes out without it")
    return text


def hand_off_release(entry: Surface, *, repo: str, tag: str, collected: dict,
                     summary: str | None = None, environ=None, out=print):
    """Leave the `Post the release to Slack` step what this release published
    (DRE-11823), at `release_slack.handoff_path(<runner temp>, <surface>)`.

    Called only from the after-release hook, so only once the tag is cut and
    verified; a no-op, a deferral, a refusal, a failed script and a rollback
    never get here and leave no file, so they get no post. Only for a surface
    that declares `kind`, and only on a runner (`RUNNER_TEMP` set). The items
    are the ones `whats_new_release.write` returned — the post never walks git
    again — and `collected` says whether that collection worked. `summary`, the
    script's own (DRE-12618), goes with the release page's address, and with
    none the hand-off carries neither key. Returns the
    path, or None; never raises: a file that cannot be written is one line,
    and no post.
    """
    temp = (os.environ if environ is None else environ).get("RUNNER_TEMP")
    if not entry.kind or not temp:
        return None
    collected = collected if isinstance(collected, dict) else {}
    document = {
        "product": repo.partition("/")[2] or repo,
        "surface": entry.name,
        "kind": entry.kind,
        "tag": tag,
        "shipped": whats_new_release.shipped_at(),
        "items": list(collected.get("items") or []),
        "collected": collected.get("problem") is None,
    }
    if summary:
        document["summary"] = summary
        document["page"] = whats_new_release.page_url(repo, tag)
    path = release_slack.handoff_path(temp, entry.name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    except OSError as err:
        out(f"{TAG}: [{entry.name}] the release post's hand-off was not "
            f"written ({err}) — no Slack post for {tag}")
        return None
    return path


def _posts_failure(entry: Surface, decided: Decision) -> bool:
    """Whether this decision is a failed release that gets a line in Slack:
    the script ran (`FAILED_RELEASES`), and the surface declares `kind`."""
    return bool(entry.kind) and decided.code in FAILED_RELEASES


def fails_again(entry: Surface, decided: Decision, page) -> bool:
    """Whether the release before this failed one failed too, which is when
    the failure stop (DRE-11343) holds the surface from here on. Read only for
    a line that will be posted, and only for a surface the train releases by
    itself; a read that fails is False, never raised."""
    if not _posts_failure(entry, decided) or not entry.auto:
        return False
    counted = read_failure_stop(entry.name, page).counted
    return bool(counted) and counted[0][1] in FAILED_RELEASES


def hand_off_failure(entry: Surface, decided: Decision, *, repo: str, sha: str,
                     last: str | None, stopped: bool, environ=None, out=print):
    """Leave the `Post the release to Slack` step what the train knows of a
    release that failed (DRE-14455), at `release_slack.failed_path(<runner
    temp>, <surface>)`. Why it failed is not in it: only the script can say,
    in its own `failure.json`, which that step reads.

    Nothing is left for any other decision: a refusal before the script ran,
    the failure stop's own, a deferral and a rollback get no line. Returns the
    path, or None; never raises: a file that cannot be written is one line,
    and no post.
    """
    if not _posts_failure(entry, decided):
        return None
    return _leave_failed(
        entry, repo=repo, sha=sha, last=last, environ=environ, out=out,
        # The script ended well and only its tag did not hold.
        ran=decided.code != "script-failed", stopped=stopped)


def mark_running(entry: Surface, started: bool, *, repo: str, sha: str,
                 last: str | None, environ=None, out=print) -> None:
    """Leave the mark that the surface's script is running, or take it away
    once it has ended (DRE-14581). Still there when the `Post the release to
    Slack` step reads, it means the release was cut off: the job ran out of
    its time, was canceled, or this process was killed.

    The mark is the failed release's own hand-off with `started` on it, so it
    needs no second reader. A surface that declares no `kind` leaves none.
    Never raises: a mark that cannot be written, or taken away, is one line.
    """
    environ = os.environ if environ is None else environ
    if started:
        if entry.kind:
            _leave_failed(entry, repo=repo, sha=sha, last=last, started=True,
                          environ=environ, out=out)
        return
    temp = environ.get("RUNNER_TEMP")
    if not temp:
        return
    path = release_slack.failed_path(temp, entry.name)
    try:
        if path.is_file():
            path.unlink()
    except OSError as err:
        out(f"{TAG}: [{entry.name}] the mark that the script was running was "
            f"not taken away ({err}) — Slack may call this release cut off")


def _leave_failed(entry: Surface, *, repo: str, sha: str, last: str | None,
                  environ=None, out=print, **what):
    """Write the hand-off for a release that failed or is running; the path,
    or None when there is nowhere to write it or it could not be written."""
    environ = os.environ if environ is None else environ
    temp = environ.get("RUNNER_TEMP")
    if not temp:
        return None
    run_id = environ.get("GITHUB_RUN_ID")
    server = environ.get("GITHUB_SERVER_URL") or "https://github.com"
    document = {
        "product": repo.partition("/")[2] or repo,
        "surface": entry.name,
        "kind": entry.kind,
        "commit": sha[:7],
        "last": last,
        "run": f"{server}/{repo}/actions/runs/{run_id}" if run_id else None,
        **what,
    }
    path = release_slack.failed_path(temp, entry.name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    except OSError as err:
        if what.get("started"):
            out(f"{TAG}: [{entry.name}] the mark that the script is running was "
                f"not written ({err}) — no Slack post if this release is cut off")
        else:
            out(f"{TAG}: [{entry.name}] the failed release's hand-off was not "
                f"written ({err}) — no Slack post for it")
        return None
    return path


def _cmd_rollback(args, entry, now) -> int:
    """The surface job of a rollback (DRE-10627): the plan's checkout of the
    default branch, the caller's identity already assumed, and the step's
    `GH_TOKEN` — which the script writes its own rollback deployment with.
    One decision recorded, phase `release`, then the receipt."""
    deployed, _ = newest_tag(args.repo_root, entry.tag_series)
    head = os.environ.get("GITHUB_SHA") or args.sha

    def write_decision(decided: Decision) -> None:
        _record_decision(decided, entry=entry, repo=args.repo, phase="release",
                         sha=args.sha, head=head, deployed=deployed, now=now)

    try:
        decision = rollback(entry, repo=args.repo, repo_root=args.repo_root,
                            sha=args.sha, target=args.rollback_to,
                            brake=brake(), on_decided=write_decision)
    except RuntimeError as err:
        # FAIL CLOSED, as a release does: an unreadable answer is not a clear one.
        decision = Decision(REFUSE, "unreadable", str(err))
        write_decision(decision)
        print(decision.receipt(args.repo, args.surface, args.sha))
    return 0 if decision.ok else 1


def _cmd_wake_owners(args) -> int:
    """Every owner in the roster, one matrix leg each, so a token is minted
    once per installation — the groomer's lookup legs read it."""
    owners = fleet_owners(fleet_roster(args.map or None))
    _emit_output("owners", json.dumps(owners))
    print(f"{FLEET_TAG}: {len(owners)} owner(s) in the roster: "
          f"{', '.join(owners) or 'none'}")
    return 0


def _cmd_render(args) -> int:
    rendered = render_markdown()
    with open(DOC_PATH, "w", encoding="utf-8") as fh:
        fh.write(rendered)
    print(f"wrote {DOC_PATH} ({len(rendered.splitlines())} lines)")
    return 0


def _re_arm_arguments(subparser) -> None:
    """The re-arm's three flags, declared once for `plan` and `release` so
    the two cannot drift (DRE-6005): `_re_arm` reads all three, and the
    `release` job re-arms a deferral that names its minute."""
    subparser.add_argument("--re-arm", action="store_true",
                           help="dispatch the caller's stub once for the "
                                "minute a spacing or window no-op (DRE-3559) "
                                "or a deferral (DRE-6005) names")
    subparser.add_argument("--workflow",
                           default=caller_workflow_path(
                               os.environ.get("GITHUB_WORKFLOW_REF", "")),
                           help="the caller's stub, as a repo path — from "
                                "GITHUB_WORKFLOW_REF by default")
    subparser.add_argument("--default-branch",
                           default=(os.environ.get("DEFAULT_BRANCH")
                                    or os.environ.get("GITHUB_REF_NAME")
                                    or "main"),
                           help="the ref the re-arm dispatches the stub on, "
                                "and the branch a woken re-armed run re-reads")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", default=DATA_PATH,
                        help="the caller's release.json")
    parser.add_argument("--repo-root", default=".",
                        help="the caller's checkout")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""),
                        help="owner/repo, for the receipts")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("schema", help="check a release.json and name every problem")

    planner = sub.add_parser("plan", help="decide every surface; emit the matrix")
    planner.add_argument("--head", required=True,
                         help="the default branch's head — the walk starts here")
    planner.add_argument("--surface", default="",
                         help="a hand dispatch: plan only this surface")
    planner.add_argument("--rollback-to", default="",
                         help="with --surface: roll that surface back to this "
                              "older tag of its series (DRE-10627)")
    _re_arm_arguments(planner)
    planner.add_argument("--not-before", default="",
                         help="a re-armed run's minute (the dispatch input); "
                              "set, the run walks from the default branch's "
                              "tip as it is now, not --head (DRE-3791)")

    waiter = sub.add_parser(
        "wait", help="a re-armed run's wait: until not_before, bounded by the "
                     "caller's largest spacing plus two minutes (DRE-3559)")
    waiter.add_argument("--not-before", default="",
                        help="the UTC minute the no-op named")

    runner = sub.add_parser("release", help="release ONE surface")
    runner.add_argument("--sha", required=True)
    runner.add_argument("--surface", required=True)
    runner.add_argument("--dispatched", action="store_true")
    runner.add_argument("--rollback-to", default="",
                        help="run the surface's rollback_script with VERSION "
                             "set to this tag, instead of releasing "
                             "(DRE-10627)")
    _re_arm_arguments(runner)

    node = sub.add_parser(
        "node-dir", help="the one line `node_dir=<value>` a surface declares, "
                         "empty when it declares none (DRE-8463)")
    node.add_argument("--surface", required=True)

    chip = sub.add_parser(
        "arch", help="the one line `arch=<value>` a surface declares, empty "
                     "when it declares none; an unknown value is refused "
                     "(DRE-11236)")
    chip.add_argument("--surface", required=True)

    sub.add_parser(
        "sandbox-repo", help="the declared sandbox as `repo=` and `name=` "
                             "outputs, both empty when none (DRE-9831)")

    sub.add_parser("render", help="rewrite docs/release-train.md")

    owners = sub.add_parser(
        "wake-owners", help="the owners in the roster, one matrix leg each")
    owners.add_argument("--map", default="",
                        help=f"the roster; {FLEET_MAP} by default")

    channel = sub.add_parser(
        "channel", help="where the channel stands — the one receipt line "
                        "promote-channel.yml prints (DRE-3568)")
    channel.add_argument("--head", default="",
                         help="the default branch's head; absent, it is read "
                              "from git/ref/heads/<default-branch> (the "
                              "promote path)")
    channel.add_argument("--default-branch", default="main",
                         help="the default branch the channel is measured "
                              "against — github.event.repository.default_branch")
    channel.add_argument("--gate-run", default="",
                         help="the run that triggered the promotion attempt; "
                              "named only when the branch's listing answers "
                              "nothing — the newest gate run on the default "
                              "branch wins, the train's own rule")

    args = parser.parse_args(argv)
    return {
        "schema": _cmd_schema,
        "plan": _cmd_plan,
        "release": _cmd_release,
        "node-dir": _cmd_node_dir,
        "arch": _cmd_arch,
        "sandbox-repo": _cmd_sandbox_repo,
        "render": _cmd_render,
        "channel": _cmd_channel,
        "wait": _cmd_wait,
        "wake-owners": _cmd_wake_owners,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
