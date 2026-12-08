#!/usr/bin/env python3
"""A machine step is a typed row in the pull request, applied after merge by
fixed code with a receipt (DRE-9783, epic DRE-9716; first built as DRE-9721).

A machine step a card owes after its merge — a repository variable set, a
bot pull request opened, a workflow dispatched — is written as a rows file in
that card's own pull request and reviewed with it. After merge this script
checks each row again, runs its commands, and posts a receipt on the card
quoting each command and its exit. No model reads the card or holds a
credential here. The workflow that runs it after merge, and the switch that
keeps it in shadow, are DRE-9722's; until it lands nothing invokes this
script but CI's offline `check`.

## The rows file

`config/machine-steps.json` names the directory, `dir`
(`.github/bureau/machine-steps/`), the switch, `switch`
(`MACHINE_STEPS_LIVE`), and `applied_in`, the repository slugs whose pull
requests carry rows that get applied. Every file under `dir` is named
`DRE-<n>-<slug>.json` and holds one plan in `operator_do_ops`' shape:

    {"card": "DRE-<n>", "kind": <kind>, "step": <sentence>, "reason": <sentence>,
     "ops": [{"op": <op>, ...its fields}],
     "continues": null | {"after": "<YYYY-MM-DDTHH:MMZ>", "remains": <the step that stays>}}

whose `card` is the file name's `DRE-<n>`. A card may carry more than one
file, of one kind or several. `continues` is set for a card that still
owes a step no row covers (DRE-9731's `part-rows`).

`applied_in`'s one consumer outside this script is DRE-9728's plan check,
which reads it to decide where a plan's `machine-steps` block may go. Only
bureau-pipeline's own rows are applied, and they may act on any
`dreadnought-foundry/` repository of the map, so a product repository's step
rides on a `repo:bureau-pipeline` card. Inside this script `load_config` only
refuses a file whose `applied_in` is not a list of slugs. The workflow that
runs `pending` and `apply` does not read it.

## check [--root DIR]

Offline, no network. Every file under `dir` must be so named, hold one such
plan with every key, and have every op render with `operator_do_ops.render`,
be an op of `config/operator-do.json` of the plan's own `kind`, carry exactly
its op's fields, each of its field type's JSON type (a `status` one of its
choices), name no `never` switch and not this applier's own `switch`
(`config/machine-steps.json`) in any letter case, and stay within
`max_ops` and `max_repos`; and `operator_do_ops.plan_repos` must read the
plan. What needs the card's text — a value quoted in it — is judged by
`apply`, which reads the card. `--root` is the repository whose `dir` is
read, by default the pipeline checkout this script sits in — `--root .` in a
product repo, where that default would read the pipeline's own directory;
`config/machine-steps.json` and `config/operator-do.json` are always this
pipeline's own. Exit 1 prints `machine-step: check refused — <path>: <reason>`
for each bad file; a pass prints `machine-step: check — <n> rows file(s)
pass in <dir>`, `<dir>` the rows directory under `--root`, which need not
exist. `tests/test_machine_steps_files.py` runs it over the committed
directory, so CI checks every rows file a pull request adds.

## The root

`pending` and `apply` read the rows, their git history and HEAD from
`--root`, the caller's full-history checkout, by default the working
directory the command runs in — never the pipeline checkout this script sits
in, which a workflow checks out shallow. Before anything else each asks `git
-C <root> rev-parse --is-shallow-repository`; a root that answers `true`, or
is not a git checkout, is a failed read (`<root>: not a full-history
checkout`), because a depth-1 clone answers the tip commit's time for every
file's `added_at`.

## Reading a card

Every read of a card's title, description, state, labels and whole thread is
`door_reads.cards([<card>], max_age=bureau_read.DISPATCH_CARDS_MAX_AGE,
comments="all", seen_after=<start>)`, `<start>` the moment the command began:
the door answers only as of a moment at or after it, and after this
process's own newest write to the card (`linear_ops._card_floor`); otherwise
the door's Linear copy is read, under its `read-fallback:` line. The workflow
runs one run at a time, so every receipt an earlier run posted is in that
answer. A thread that does not read whole is a failed read: a receipt in an
unread page would run its step twice. The time a card moved into Done is
read off `linear_ops.lane_history(<card>)`, newest first, which has no floor
and may answer off a door copy up to `bureau_read.LANE_HISTORY_MAX_AGE` old:
it is used only when its newest entry is a move into `Done`, agreeing with
the card read, and any other history of a `Done` card is behind the card
(**held** below). The one other read of the card is
`operator_agent_apply._receipt_url`, reached only through the callable
`close_by_rule` calls for a `no-code` close. No function here sends Linear a
read itself; a receipt is the pipeline's only when this key's user
(`linear_ops.viewer_id`) wrote it.

## pending --out F

Every rows file at HEAD whose card carries no receipt for it yet — a
pipeline-authored comment whose first line opens `🧾 machine-step: <path> `
and is neither a claim nor a close failure — and no claim either. Each gets
`added_at`, the committer time of the commit that added it (`git log
--diff-filter=A -1 --format=%cI -- <path>`). It also lists the closes still
owed, and under `claimed` each file whose claim stands with no receipt after
it, printing `machine-step: <card> claimed, no receipt — <path>: ran,
outcome unknown — left for the operator; nothing runs it again` for each:
such a file is never pending again. It writes

    {"files": [{"path", "card", "added_at"}, ...],
     "closes": [{"path", "card", "rule", "pull_request"}, ...],
     "claimed": [{"path", "card"}, ...],
     "repos": [<owner/name>, ...], "repo_names": "<name>,<name>",
     "kind_repo_names": {<kind>: "<name>,<name>", ...}}

where `repos` is the union of `operator_do_ops.plan_repos` over the files
and the repository of each owed close's pull request, and `repo_names` the
same names without the owner, comma-joined — what `create-github-app-token`'s
`repositories:` takes. `kind_repo_names` holds the same for each kind among
the pending files alone, so the workflow mints each App-token kind's token
for its own repositories and nothing wider (DRE-9722). A read that fails
exits 1 and writes nothing.

## apply --pending F [--dry-run] [--budget-minutes N]

Reads the grants once, `operator_do.grants(repos)`, printing one
`machine-step: grant <owner/name> — actions=<l> actions_variables=<l>
contents=<l> pull_requests=<l>` (or `— unread <why>`) per repository; tries
each owed close again; then, for each pending file in order, reads its card
again and decides one of four outcomes:

* **already done** — the card now carries the file's receipt: `machine-step:
  <card> already applied — <path>`, nothing else. A card that now carries the
  file's claim and no receipt prints the `claimed, no receipt` line `pending`
  prints, and nothing runs.
* **skipped** — the card is `Canceled` or `Duplicate`, or `Done` and its
  history's newest entry is a move into `Done` earlier than the file's
  `added_at`: closed before the rows existed. Nothing runs; the receipt says
  `skipped — the card was <state> before the rows were committed; nothing
  ran`. A card its own merge closed moved into Done at or after its file was
  added, and is not skipped.
* **held** — nothing runs and nothing is posted, so the file stays pending.
  Either the card is `Done` and its history's newest entry is not a move
  into `Done`, or the history is empty: the history is behind the card read,
  and the file `waits until <T>`, its `added_at` plus `HISTORY_WAIT`. The
  first pass at or after `<T>` whose history still shows no move into Done
  skips the file with the receipt `skipped — the card is Done and its lane
  history showed no move into Done by <T>; nothing ran, and the step is
  still owed: a new rows file in a new pull request runs it`. Or
  `operator_do_ops.unmet(operator_do_ops.needs(plan), grants)` is not empty,
  a hold `HISTORY_WAIT` never ends. A live run holds two more, before any
  claim, so it never claims what it cannot finish: `no <name> in reach`
  when the kind's token (`KIND_TOKENS`) is not set, and `its <n>
  command(s) could take <m> minutes, past this run's budget; the next run
  applies it` when `--budget-minutes` is given and the plan's worst case,
  `worst_seconds(<n>)` — each command up to `operator_do.COMMAND_SECONDS`
  and `POST_SECONDS` for its posts — would end past the run's start plus
  the budget. The workflow's job timeout sits above the budget, so GitHub
  never stops the job in the middle of a claimed plan.
* **checked** — `operator_do_ops.check(plan, text, repo_map, card_repo,
  row=True)` over the card's title, description and `repo:` label. A refused
  plan's receipt lists its refusals and nothing runs; a passing one first
  posts its claim (below), then runs through `operator_do.run(card, plan,
  tag=TAG)`, each command printing `machine-step: <card> ran: <command line>
  — exit <n>`.

## The receipt

One per file, through `pipeline_act.receipt` as the act `machine-step`. Its
first line is `🧾 machine-step: <path> @ <commit sha>`, the sha HEAD's; its
body is the lines `operator_decide.do_receipt_text` composes below its head
for a `Decision` built from the rows file (outcome `do`, the file's step and
reason, the card's repo and lane). Its ending, the first that applies:

1. `failed: …` when a command exited non-zero;
2. `continues: after <after> — <remains>`, the file's own `continues`;
3. `continues: after <now> — still to run: <path>, …`, every other rows file
   of the card at HEAD with no receipt yet;
4. `continues: after <now> — not done: <path> (failed|refused|skipped|continues|claimed), …`
   when one of the card's other files is not clean;
5. `close: <rule>` (`operator_do_ops.close_rule`), or `close: none named —
   …`, on the card's last file when every file ran clean.

A `close: <rule>` ending on a card not in Done is closed at once through
`operator_agent_apply.close_by_rule`: `machine-step: <card> closed — <rule> ·
<console|state>`, `close waits — <what>`, `close later — <what>`, or, for a
close that never can land, one `🧾 machine-step: <path> @ <sha> — close
failed` comment saying `failed: <what> — the card is left where it was`. A
close that waits or may land later is owed again: `pending` lists it while
the receipt ends `close: <rule>`, the card is not in Done, and no close-failed
comment or lane-guard return (`operator_decide.guard_returned`) follows it.

## Dry run

Nothing runs and nothing is posted. A checked file prints `machine-step:
<card> would run: <command line>` per op; the other outcomes print with
`would` before the verb. The run ends with one line, `shadow-run:
MACHINE_STEPS_LIVE clean would-write=<n> refused=<r> skipped=<s> held=<h>`,
or `shadow-run: MACHINE_STEPS_LIVE refused — <reason>` only when the run
itself failed: the rows directory fails `check` at HEAD, the pending,
grant or card read failed, or a claim stands with no receipt (below).

## The claim

Before a checked file's first command runs, `apply` posts its claim, through
the same act: `🧾 machine-step: <path> @ <sha> — claimed`, then `step:
<step>` and one `claimed:` line. The receipt follows the commands. The claim
is what keeps a step from running twice when the run stops between the two:

* a claim Linear does not take stops the run (exit 1, `machine-step: run
  refused — the comment on <card> did not land (…)`) before any command
  runs, so the next run applies the file again;
* a receipt Linear does not take stops the run the same way, after its
  commands ran, and a run that dies mid-plan stops after some of them: either
  way the claim stands with no receipt, so the next run reads the file as
  `claimed, no receipt` and runs none of it. A person reads the run's log and
  posts the receipt on the pipeline's key, or writes a new rows file in a new
  pull request for what is still owed.

Such a file is **stranded**, and every run that finds one stays red until a
person settles it (DRE-9722, vendor-boundaries Q5): `apply` reads `pending`'s
`claimed` list, and any file it finds claimed itself, prints the `claimed, no
receipt` line for each, applies every other file as usual, and then exits 1
with `machine-step: run failed — <n> file(s) claimed with no receipt:
<path>, …; <STRANDED>` (a dry run ends `shadow-run: <switch> refused — …`
instead, so it is never counted clean). A retry of that run finds the same
claim and is red again, so the medic's retry never clears the alarm it was
woken by.

A claim counts only when this key's user wrote it, as a receipt does (the
retired Operator Agent's `do-claim` before its receipt was the same shape).

Every line this script prints opens `machine-step:` (or `shadow-run:`), and
no credential value reaches a line or a receipt. `apply` holds `GH_TOKEN`
(the read-only token: the `script` kind's, and the closes' `gh pr view`),
`GH_TOKEN_VARIABLE` and `GH_TOKEN_BOT_PR` (each its kind's write token, set
only in a live run), `GH_DISPATCH_TOKEN`, `LINEAR_API_KEY`, the App JWT pair
for the grant read, and the console door's variables for
`console_outcome.record`. While a plan runs, `GH_TOKEN` is its kind's own
token (`KIND_TOKENS`), so `operator_do.command_env` hands each command the
token minted with its kind's subset of config/operator-do.json, never a
wider one.

## CLI

    machine_steps.py check [--root DIR]                    exit 1: a bad rows file
    machine_steps.py pending --out F [--root DIR]          exit 1: a read failed
    machine_steps.py apply --pending F [--dry-run] [--budget-minutes N] [--root DIR]
                                                           exit 1: the run failed, or a
                                                           claim stands with no receipt
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bureau_read  # noqa: E402
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import operator_agent  # noqa: E402 — the repo map
import operator_agent_apply  # noqa: E402 — close_by_rule and the receipt's URL
import operator_decide  # noqa: E402
import operator_do  # noqa: E402
import operator_do_ops  # noqa: E402
import pipeline_act  # noqa: E402

ROOT = str(operator_agent.ROOT)
CONFIG_PATH = os.path.join(ROOT, "config", "machine-steps.json")

TAG = "machine-step:"
ACT = "machine-step"
SHADOW = "shadow-run:"
#: What every receipt's first line opens.
RECEIPT_OPENS = f"🧾 {TAG}"
CLOSE_FAILED = " — close failed"
#: What a claim's first line ends: it stands before a file's first command.
CLAIMED = " — claimed"
CLAIM_LINE = ("claimed: its commands run next and its receipt follows; with no receipt "
              "after this comment they ran and their outcome is unknown, and nothing runs "
              "this file again — left for the operator")
#: What `pending` and `apply` say of a file whose claim stands with no receipt.
CLAIM_LEFT = "ran, outcome unknown — left for the operator; nothing runs it again"
DONE = "Done"
#: The lanes a card closed before its rows is skipped from, besides Done.
CLOSED_LANES = ("Canceled", "Duplicate")
#: The grant line's keys, in order.
GRANT_KEYS = ("actions", "actions_variables", "contents", "pull_requests")
#: The token each App-token kind's commands are handed as `GH_TOKEN`, by the
#: env name the workflow gives it (DRE-9722): one mint per kind, each with
#: the permission subset config/operator-do.json's `mint` names for it.
#: `GH_TOKEN` itself is the read-only token, the `script` kind's and the
#: closes' `gh pr view`.
KIND_TOKENS = {"variable": "GH_TOKEN_VARIABLE", "bot-pr": "GH_TOKEN_BOT_PR",
               "script": "GH_TOKEN"}
#: The variables whose values never reach a line or a receipt.
SECRETS = tuple(operator_decide.SECRET_ENV) + tuple(
    name for name in dict.fromkeys(KIND_TOKENS.values())
    if name not in operator_decide.SECRET_ENV) + ("BUREAU_APP_PRIVATE_KEY",)
#: What a run that found a claim standing with no receipt says of it, last.
STRANDED = ("a person reads the run that claimed it and posts the receipt on the "
            "pipeline's key, or a new rows file in a new pull request runs what is still owed")
#: Room after a plan's commands for its receipt, its close and the claim before them.
POST_SECONDS = 300
PLAN_KEYS = ("card", "kind", "step", "reason", "ops", "continues")
SKIPPED = "skipped"
REFUSED = "refused"
NOTHING_RAN = "nothing ran — a step still owed needs a new rows file in a new pull request"
#: How long a `Done` card whose lane history shows no move into Done is held
#: after its file was added, before the file is skipped as still owed.
HISTORY_WAIT = timedelta(hours=24)
NOT_FULL = "not a full-history checkout"

EXIT_OK = 0
EXIT_FAILED = 1

_FILE = re.compile(r"^DRE-(?P<n>[0-9]+)-[a-z0-9]+(?:-[a-z0-9]+)*\.json$")
_FIRST = re.compile(r"^🧾 machine-step: (?P<path>\S+) @ (?P<sha>[0-9a-f]{7,40})"
                    r"(?:(?P<failed> — close failed)|(?P<claimed> — claimed))?$")
_AFTER = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\dZ")
_PULL = re.compile(r"^https://github\.com/(?P<repo>[^/\s]+/[^/\s]+)/pull/\d+$")
_TRAILER = f"{pipeline_act.TRAILER_MARK} {pipeline_act.TRAILER_TAG}:"


class Unread(Exception):
    """A read the run decides on could not be made: the run stops."""


class Stranded(Exception):
    """A file's claim stands with no receipt: the run ran every other file
    and fails."""


def worst_seconds(ops: int) -> int:
    """The longest a plan of `ops` commands may hold a live run: each command
    up to `operator_do.COMMAND_SECONDS`, and `POST_SECONDS` for its posts."""
    return ops * operator_do.COMMAND_SECONDS + POST_SECONDS


class _kind_token:
    """While a plan runs, `GH_TOKEN` is its kind's own token, or absent when
    that is not in reach; the read token is back afterwards. A kind outside
    `KIND_TOKENS` holds no App token and is left as it is."""

    def __init__(self, kind: str):
        self.name = KIND_TOKENS.get(kind)

    def __enter__(self):
        self.saved = os.environ.get("GH_TOKEN")
        if self.name is not None and self.name != "GH_TOKEN":
            value = os.environ.get(self.name)
            if value:
                os.environ["GH_TOKEN"] = value
            else:
                os.environ.pop("GH_TOKEN", None)
        return self

    def __exit__(self, *exc):
        if self.saved is None:
            os.environ.pop("GH_TOKEN", None)
        else:
            os.environ["GH_TOKEN"] = self.saved
        return False


def _now() -> datetime:
    return datetime.now(UTC)


def _scrub(text: str) -> str:
    """`text` with every value of `SECRETS` read as `[token]`."""
    values = {(os.environ.get(name) or "").strip() for name in SECRETS} - {""}
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, operator_decide.TOKEN_MARK)
    return text


def _flat(text) -> str:
    return " ".join(str(text or "").split())


def _say(card: str, what: str) -> None:
    print(_scrub(f"{TAG} {card} {what}"), flush=True)


def _when(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return operator_agent._when(value)


# --------------------------------------------------------------------------- #
# the config and the rows                                                      #
# --------------------------------------------------------------------------- #


def load_config(path: str | None = None) -> dict:
    """`config/machine-steps.json`, refused when it breaks its shape."""
    with open(path or CONFIG_PATH, encoding="utf-8") as fh:
        doc = json.load(fh)
    if not isinstance(doc.get("dir"), str) or not doc["dir"].endswith("/"):
        raise ValueError("dir must be a directory path ending in /")
    if not isinstance(doc.get("switch"), str) or not doc["switch"].strip():
        raise ValueError("switch must name the switch")
    applied = doc.get("applied_in")
    if not isinstance(applied, list) or not all(isinstance(s, str) for s in applied):
        raise ValueError("applied_in must be a list of repo slugs")
    return doc


def _files(root: str, doc: dict) -> tuple:
    """`(paths, problems)`: every file under `dir`, repo-relative, sorted; a
    file in a subdirectory is a problem."""
    base = os.path.join(root, doc["dir"])
    prefix = doc["dir"].rstrip("/")
    paths, problems = [], []
    for dirpath, _dirs, names in os.walk(base):
        for name in names:
            relative = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            if os.path.normpath(dirpath) != os.path.normpath(base):
                problems.append(f"{relative}: is not directly under {doc['dir']}")
            else:
                paths.append(f"{prefix}/{name}")
    return sorted(paths), problems


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _continues_ok(continues) -> bool:
    return continues is None or (
        isinstance(continues, dict) and set(continues) == {"after", "remains"}
        and isinstance(continues["after"], str) and bool(_AFTER.fullmatch(continues["after"]))
        and isinstance(continues["remains"], str) and bool(continues["remains"].strip()))


#: What each field type of `config/operator-do.json` holds, judged offline:
#: `(test, wording)`. `render` stringifies every field, so only this catches
#: a `"repo": 123` before `pending` reads it. Whether a value is quoted in
#: the card's text waits for `apply`, which has the card.
_FIELD_SHAPES = {
    "number": (lambda v: isinstance(v, int) and not isinstance(v, bool), "a whole number"),
    "bool": (lambda v: isinstance(v, bool), "true or false"),
    "args": (lambda v: isinstance(v, list) and all(isinstance(a, str) for a in v),
             "a list of text"),
}
_TEXT_SHAPE = (lambda v: isinstance(v, str), "text")


def _field_problems(op, ops_doc: dict, want) -> list:
    """An op that is not an object, or is of another kind than the plan's
    `want`, and its missing, unknown and wrong-typed fields, as
    `operator_do_ops._op_refusals` would name them, with nothing that needs
    the card's text. An op off the file is `render`'s to name."""
    if not isinstance(op, dict):
        return ["not an object"]
    try:
        kind, row = operator_do_ops._known(op, ops_doc)
    except ValueError:
        return []
    why = []
    if want in ops_doc["kinds"] and kind != want:
        why.append(f"a {kind} op, and the plan's kind is {want}")
    fields = row["fields"]
    why += [f"missing field `{f}`" for f in fields if f not in op]
    why += [f"unknown field `{f}`" for f in op if f != "op" and f not in fields]
    for field, ftype in fields.items():
        if field not in op:
            continue
        if ftype == "status":
            choices = row["choices"][field]
            if op[field] not in choices:
                why.append(f"`{field}` must be one of {', '.join(choices)}")
            continue
        test, wording = _FIELD_SHAPES.get(ftype, _TEXT_SHAPE)
        if not test(op[field]):
            why.append(f"`{field}` must be {wording}")
    return why


def own_switches(ops_doc: dict, doc: dict | None = None) -> dict:
    """`{switch: whose}` for every switch a rows file may never name: the
    operator agent's `never` list and this applier's own `switch`, so a row
    can turn neither off. Read from the two configs, never restated."""
    out = {switch: "the agent's own switch" for switch in ops_doc["never"]}
    out[(doc or load_config())["switch"]] = "the rows applier's own switch"
    return out


def _plan_problems(name: str, plan, ops_doc: dict, switches: dict | None = None) -> list:
    """Everything offline that is wrong with one file's plan."""
    switches = switches if switches is not None else own_switches(ops_doc)
    if not isinstance(plan, dict):
        return ["holds no plan object"]
    why = [f"missing key {key}" for key in PLAN_KEYS if key not in plan]
    why += [f"unknown key {key}" for key in sorted(set(plan) - set(PLAN_KEYS))]
    named = f"DRE-{_FILE.match(name).group('n')}"
    if plan.get("card") != named:
        why.append(f"the plan is {plan.get('card')}'s, and the file name is {named}'s")
    if plan.get("kind") not in ops_doc["kinds"]:
        why.append(f"kind {plan.get('kind')!r} is not a kind the agent does")
    for key in ("step", "reason"):
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            why.append(f"it has no {key}")
    if not _continues_ok(plan.get("continues")):
        why.append("continues is neither null nor {after: YYYY-MM-DDTHH:MMZ, remains}")
    ops = plan.get("ops")
    if not isinstance(ops, list) or not ops:
        return why + ["it names no op"]
    if len(ops) > ops_doc["max_ops"]:
        why.append(f"it names {len(ops)} ops, more than max_ops {ops_doc['max_ops']}")
    for index, op in enumerate(ops, start=1):
        try:
            operator_do_ops.render(op, ops_doc)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            why.append(f"op {index}: {exc}")
        why += [f"op {index}: {reason}"
                for reason in _field_problems(op, ops_doc, plan.get("kind"))]
        for switch, whose in switches.items():
            pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(switch)}(?![A-Za-z0-9_])",
                                 re.IGNORECASE)
            if isinstance(op, dict) and any(pattern.search(s) for f, v in op.items()
                                            if f != "op" for s in _strings(v)):
                why.append(f"op {index}: `{switch}` is {whose}")
    repos = list(dict.fromkeys(op["repo"] for op in ops
                               if isinstance(op, dict) and isinstance(op.get("repo"), str)))
    if len(repos) > ops_doc["max_repos"]:
        why.append(f"it names {len(repos)} repositories, more than max_repos "
                   f"{ops_doc['max_repos']}")
    try:
        operator_do_ops.plan_repos(plan)
    except ValueError as exc:
        why.append(str(exc))
    return why


def check_rows(root: str = ROOT) -> tuple:
    """`(plans, problems)`: `{path: plan}` for every good file under `dir`,
    and `<path>: <reason>` for each thing wrong with the rest."""
    doc, ops_doc = load_config(), operator_do_ops.load()
    switches = own_switches(ops_doc, doc)
    paths, problems = _files(root, doc)
    plans = {}
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        if not _FILE.match(name):
            problems.append(f"{path}: is not named DRE-<n>-<slug>.json")
            continue
        try:
            with open(os.path.join(root, path), encoding="utf-8") as fh:
                plan = json.load(fh)
        except (OSError, ValueError) as exc:
            problems.append(f"{path}: is not readable JSON ({exc.__class__.__name__})")
            continue
        why = _plan_problems(name, plan, ops_doc, switches)
        if why:
            problems += [f"{path}: {reason}" for reason in why]
        else:
            plans[path] = plan
    return plans, problems


# --------------------------------------------------------------------------- #
# git                                                                          #
# --------------------------------------------------------------------------- #


def _git(root: str, args: list) -> str:
    """`git <args>` in `root`, its stdout stripped. A git that fails is a
    failed read."""
    try:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                              timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unread(f"git {args[0]} could not run ({exc.__class__.__name__})") from exc
    if done.returncode != 0:
        raise Unread(f"git {args[0]} exited {done.returncode}: {_flat(done.stderr)[:200]}")
    return (done.stdout or "").strip()


def full_history(root: str) -> None:
    """Raise `Unread` unless `root` is a git checkout with its whole history:
    a depth-1 clone answers the tip commit's time for every `added_at`."""
    try:
        said = _git(root, ["rev-parse", "--is-shallow-repository"])
    except Unread as exc:
        raise Unread(f"{root}: {NOT_FULL}") from exc
    if said != "false":
        raise Unread(f"{root}: {NOT_FULL}")


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")


def _added_at(root: str, path: str) -> str:
    stamp = _git(root, ["log", "--diff-filter=A", "-1", "--format=%cI", "--", path])
    if _when(stamp) is None:
        raise Unread(f"git names no commit that added {path}")
    return stamp


# --------------------------------------------------------------------------- #
# the card and its receipts                                                    #
# --------------------------------------------------------------------------- #


def _read_card(card: str, start: datetime) -> tuple:
    """`(node, records)`: the card and its whole thread, oldest first, through
    the door held to `start`, or its Linear copy. Raises `Unread`."""
    try:
        found = door_reads.cards([card], max_age=bureau_read.DISPATCH_CARDS_MAX_AGE,
                                 comments="all", seen_after=start)
    except Exception as exc:  # noqa: BLE001 — any read that failed stops the run
        raise Unread(f"the card {card} could not be read ({exc.__class__.__name__}: "
                     f"{_flat(exc)[:200]})") from exc
    node = next((n for n in found or [] if isinstance(n, dict)
                 and str(n.get("identifier") or "").upper() == card), None)
    if node is None:
        raise Unread(f"the card {card} could not be read (no such card)")
    comments = node.get("comments") or {}
    if (comments.get("pageInfo") or {}).get("hasNextPage"):
        raise Unread(f"the card {card}'s thread did not read whole")
    records = [{"body": n.get("body") or "", "created_at": n.get("createdAt"),
                "user": (n.get("user") or {}).get("id")}
               for n in linear_ops.window_nodes(comments)]
    return node, records


def _viewer() -> str:
    try:
        me = linear_ops.viewer_id()
    except Exception as exc:  # noqa: BLE001
        raise Unread(f"this key's Linear user could not be read ({exc.__class__.__name__})") \
            from exc
    if not me:
        raise Unread("Linear named no user for this key, so no receipt can be told the "
                     "pipeline's")
    return me


def _lines(body) -> list:
    return [line for line in str(body or "").strip().splitlines()
            if not line.startswith(_TRAILER)]


def _first(body) -> re.Match | None:
    lines = _lines(body)
    return _FIRST.match(lines[0]) if lines else None


class Thread:
    """One card's pipeline-authored machine-step comments, oldest first, with
    any this run posted after its read."""

    def __init__(self, node: dict, records: list, me: str, posted: list | None = None):
        self.node = node
        self.records = [dict(r, authored_by_pipeline=r.get("user") == me) for r in records]
        self.records += [{"body": body, "created_at": None, "authored_by_pipeline": True}
                         for body in posted or []]

    def mine(self, path: str) -> list:
        out = []
        for record in self.records:
            first = _first(record.get("body")) if record.get("authored_by_pipeline") else None
            if first and first.group("path") == path:
                out.append(record)
        return out

    def has(self, path: str) -> bool:
        """`path` carries its receipt: it ran, or was skipped or refused."""
        return self.receipt(path) is not None

    def claimed(self, path: str) -> bool:
        """A claim stands for `path` with no receipt: its commands ran, or
        began to, and their outcome is unknown."""
        return not self.has(path) and any(_first(r["body"]).group("claimed")
                                          for r in self.mine(path))

    def receipt(self, path: str) -> dict | None:
        """The newest receipt for `path` that is not a close-failure line or
        a claim."""
        return next((r for r in reversed(self.mine(path))
                     if not _first(r["body"]).group("failed")
                     and not _first(r["body"]).group("claimed")), None)


def _as_do(body) -> str:
    """A receipt's lines under the head `operator_decide`'s readers read, so
    `do_ending_from_receipt` and `guard_returned` read it as a `do` receipt."""
    head = [f"{operator_decide.RECEIPT_TAG} {operator_decide.DO} — {ACT} · 00:00 PT",
            "fingerprint: 000000000000"]
    return "\n".join(head + _lines(body)[1:])


def _ending(record: dict | None) -> dict | None:
    return operator_decide.do_ending_from_receipt(_as_do(record["body"])) if record else None


def _kind(record: dict | None) -> str | None:
    """`skipped`, `refused`, or None for a receipt that ran."""
    lines = _lines((record or {}).get("body"))
    if len(lines) > 1 and lines[1].startswith(f"{SKIPPED} — "):
        return SKIPPED
    if len(lines) > 2 and lines[2].startswith(f"{REFUSED}: "):
        return REFUSED
    return None


def _owed_close(thread: Thread, card: str, path: str) -> dict | None:
    """The close the file's receipt still owes, or None."""
    receipt = thread.receipt(path)
    if receipt is None or operator_agent_apply._same_lane(operator_agent._lane(thread.node), DONE):
        return None
    ending = _ending(receipt) if _kind(receipt) is None else None
    if (ending is None or ending["ending"] != operator_decide.CLOSED
            or ending["rule"] not in operator_decide.CLOSING_RULES):
        return None
    mine = thread.mine(path)
    if any(_first(r["body"]).group("failed") for r in mine[mine.index(receipt) + 1:]):
        return None
    shown = dict(receipt, body=_as_do(receipt["body"]))
    records = [shown if r is receipt else r for r in thread.records]
    if operator_decide.guard_returned(records, shown):
        return None
    return {"path": path, "card": card, "rule": ending["rule"],
            "pull_request": ending.get("pull_request")}


def _label_slug(node: dict) -> str | None:
    return next((name[len("repo:"):].strip().lower()
                 for name in operator_agent._labels(node)
                 if name.lower().startswith("repo:")), None)


# --------------------------------------------------------------------------- #
# pending                                                                      #
# --------------------------------------------------------------------------- #


def survey(root: str, start: datetime) -> dict:
    """What `pending` writes. Raises `Unread`."""
    full_history(root)
    plans, problems = check_rows(root)
    if problems:
        raise Unread(f"the rows directory fails check: {'; '.join(problems)}")
    cards = list(dict.fromkeys(plan["card"] for plan in plans.values()))
    me = _viewer() if cards else None
    threads = {card: Thread(*_read_card(card, start), me) for card in cards}
    files, closes, claimed = [], [], []
    for path, plan in plans.items():
        thread = threads[plan["card"]]
        if thread.claimed(path):
            claimed.append({"path": path, "card": plan["card"]})
            continue
        if not thread.has(path):
            files.append({"path": path, "card": plan["card"], "added_at": _added_at(root, path)})
            continue
        owed = _owed_close(thread, plan["card"], path)
        if owed is not None:
            closes.append(owed)
    repos, by_kind = [], {}
    for f in files:
        plan = plans[f["path"]]
        try:
            found = operator_do_ops.plan_repos(plan)
        except ValueError as exc:
            raise Unread(f"{f['path']}: {exc}") from exc
        repos += found
        by_kind.setdefault(plan["kind"], [])
        by_kind[plan["kind"]] += found
    for close in closes:
        found = _PULL.match(close["pull_request"] or "")
        if found:
            repos.append(found.group("repo"))
    repos = list(dict.fromkeys(repos))
    org = operator_do_ops.load()["org"]

    def names(found: list) -> str:
        return ",".join(repo[len(org):] if repo.startswith(org) else repo.split("/", 1)[-1]
                        for repo in dict.fromkeys(found))

    return {"files": files, "closes": closes, "claimed": claimed, "repos": repos,
            "repo_names": names(repos),
            "kind_repo_names": {kind: names(found) for kind, found in by_kind.items()}}


def pending(root: str | None, out: str) -> int:
    root = root or os.getcwd()
    start = _now()
    try:
        said = survey(root, start)
    except Unread as exc:
        print(_scrub(f"{TAG} pending unread — {exc}; nothing written"), flush=True)
        return EXIT_FAILED
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(said, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    for left in said["claimed"]:
        _say(left["card"], f"claimed, no receipt — {left['path']}: {CLAIM_LEFT}")
    print(f"{TAG} pending — {len(said['files'])} file(s), {len(said['closes'])} close(s) owed, "
          f"repositories {said['repo_names'] or 'none'}", flush=True)
    return EXIT_OK


# --------------------------------------------------------------------------- #
# apply                                                                        #
# --------------------------------------------------------------------------- #


def _post(card: str, body: str) -> str:
    """Post `body` as the act's receipt; answer what was posted. Raises when
    Linear did not take it."""
    posted = pipeline_act.receipt("machine-step", _scrub(body))
    problem = linear_ops.cmd_comment(card, posted)
    if problem:
        raise Unread(f"the comment on {card} did not land ({_flat(problem)[:200]})")
    return posted


class Run:
    """One `apply` over a pending file."""

    def __init__(self, root: str, dry_run: bool, start: datetime,
                 budget: timedelta | None = None):
        self.root, self.dry_run, self.start = root, dry_run, start
        #: When a live file's worst case must end by; None is no budget.
        self.deadline = start + budget if budget is not None else None
        #: `(card, path)` of every file found claimed with no receipt.
        self.stranded: list = []
        self.plans: dict = {}
        self.grants: dict = {}
        self.sha = ""
        self.me = ""
        self.posted: dict = {}  # card -> [bodies posted this run]
        self.would_write = self.refused = self.skipped = self.held = 0

    # -- reads ----------------------------------------------------------------

    def thread(self, card: str) -> Thread:
        node, records = _read_card(card, self.start)
        return Thread(node, records, self.me, self.posted.get(card))

    def done_rule(self, card: str, added_at) -> tuple:
        """For a `Done` card, what its lane history says, newest first:
        `("go", None)` when the newest entry is a move into Done at or after
        `added_at` (its own merge closed it), `("skip", None)` when it is one
        before, and otherwise — the history is behind the card read —
        `("held", (<newest lane or none>, <T>))` until `<T>`, `added_at` plus
        `HISTORY_WAIT`, and `("expired", <T>)` from then on."""
        added = _when(added_at)
        if added is None:
            raise Unread(f"the added_at {added_at!r} of {card}'s rows does not read")
        try:
            history = linear_ops.lane_history(card)
        except Exception as exc:  # noqa: BLE001 — an unread history decides nothing
            raise Unread(f"the lane history of {card} could not be read "
                         f"({exc.__class__.__name__})") from exc
        newest = next(iter(history or []), None)
        lane = str(((newest or {}).get("toState") or {}).get("name") or "") or None
        at = _when(newest.get("createdAt")) if isinstance(newest, dict) else None
        if lane and at is not None and operator_agent_apply._same_lane(lane, DONE):
            return ("skip", None) if at < added else ("go", None)
        until = added + HISTORY_WAIT
        if self.start >= until:
            return "expired", _stamp(until)
        return "held", (lane or "none", _stamp(until))

    # -- writes ---------------------------------------------------------------

    def post(self, card: str, body: str) -> str:
        posted = _post(card, body)
        self.posted.setdefault(card, []).append(posted)
        return posted

    def head(self, path: str, sha: str | None = None) -> str:
        return f"{RECEIPT_OPENS} {path} @ {sha or self.sha}"

    def report_close(self, card: str, path: str, sha: str | None, word: str, what: str) -> None:
        if word == operator_agent_apply.CLOSE_CLOSED:
            _say(card, f"closed — {what}")
        elif word == operator_agent_apply.CLOSE_WAITS:
            _say(card, f"close waits — {what}")
        elif word == operator_agent_apply.CLOSE_NEVER:
            self.post(card, f"{self.head(path, sha)}{CLOSE_FAILED}\n"
                            f"failed: {_flat(what)} — the card is left where it was")
            _say(card, f"close failed — {what}")
        else:
            _say(card, f"close later — {what}")

    # -- the owed closes ------------------------------------------------------

    def retry_close(self, close: dict) -> None:
        card, path = close.get("card"), close.get("path")
        plan = self.plans.get(path)
        if not isinstance(card, str) or plan is None:
            _say(str(card), f"close — {path} is not a rows file at HEAD; nothing owed")
            return
        thread = self.thread(card)
        owed = _owed_close(thread, card, path)
        if owed is None:
            _say(card, f"close — nothing owed for {path}")
            return
        if self.dry_run:
            _say(card, f"would close — {owed['rule']} · {path}")
            return
        receipt = thread.receipt(path)
        word, what = operator_agent_apply.close_by_rule(
            card, thread.node, owed["rule"], plan["step"],
            lambda: operator_agent_apply._receipt_url(card, {"body": receipt["body"]}),
            _when(receipt.get("created_at")), owed["pull_request"])
        self.report_close(card, path, _first(receipt["body"]).group("sha"), word, what)

    # -- one file -------------------------------------------------------------

    def unclean(self, thread: Thread, path: str) -> str | None:
        """Why another file of the card is not clean, or None."""
        if thread.claimed(path):
            return "claimed"
        receipt = thread.receipt(path)
        kind = _kind(receipt)
        if kind is not None:
            return kind
        ending = _ending(receipt)
        if ending is None or ending["ending"] == operator_decide.FAILED:
            return "failed"
        if self.plans[path].get("continues") is not None:
            return "continues"
        return None

    def ending(self, card: str, path: str, plan: dict, transcript: dict, thread: Thread) -> dict:
        if operator_agent_apply._ran_failed(transcript):
            return {"ending": operator_decide.FAILED}
        own = operator_agent_apply._continues(plan)
        if own is not None:
            return own
        others = [p for p, other in self.plans.items() if other["card"] == card and p != path]
        waiting = [p for p in others if not thread.has(p) and not thread.claimed(p)]
        if waiting:
            return {"ending": operator_decide.CONTINUES, "after": _now(),
                    "remains": f"still to run: {', '.join(waiting)}"}
        not_done = [f"{p} ({why})" for p in others if (why := self.unclean(thread, p))]
        if not_done:
            return {"ending": operator_decide.CONTINUES, "after": _now(),
                    "remains": f"not done: {', '.join(not_done)}"}
        node = thread.node
        return {"ending": operator_decide.CLOSED,
                "rule": operator_do_ops.close_rule(node.get("title"), node.get("description"))}

    def decision(self, card: str, node: dict, plan: dict) -> operator_decide.Decision:
        return operator_decide.Decision(
            card=card, repo=_label_slug(node) or "", lane=operator_agent._lane(node),
            outcome=operator_decide.DO, reason=plan["reason"], step=plan["step"], act="",
            deploy=False, evidence=[], host_cannot=[], finding="", question="",
            recommendation="", choices=None, held="",
            fingerprint=operator_decide.fingerprint(node))

    def skip(self, card: str, path: str, lane: str, by: str | None = None) -> None:
        """Skip the file: its card was `lane` before the rows were committed,
        or, with `by`, it is Done and its lane history showed no move into
        Done by that time."""
        self.skipped += 1
        if by is None:
            line = f"the card was {lane} before the rows were committed; nothing ran"
            said = lane
        else:
            line = (f"the card is {DONE} and its lane history showed no move into {DONE} by "
                    f"{by}; nothing ran, and the step is still owed: a new rows file in a new "
                    "pull request runs it")
            said = f"{DONE}, no move into {DONE} by {by}"
        if self.dry_run:
            _say(card, f"would be skipped — {path}: {said}")
            return
        self.post(card, f"{self.head(path)}\n{SKIPPED} — {line}")
        _say(card, f"skipped — {path}: {said}")

    def strand(self, card: str, path: str) -> None:
        self.stranded.append((card, path))
        _say(card, f"claimed, no receipt — {path}: {CLAIM_LEFT}")

    def hold(self, card: str, path: str, why: str) -> None:
        self.held += 1
        _say(card, f"{'would be held' if self.dry_run else 'held'} — {path}: {why}")

    def refuse(self, card: str, path: str, plan: dict, refusals: list) -> None:
        self.refused += 1
        said = "; ".join(_flat(r) for r in refusals)
        if self.dry_run:
            _say(card, f"would be refused — {path}: {said}")
            return
        lines = [self.head(path), f"step: {_flat(plan['step'])}"]
        lines += [f"{REFUSED}: {_flat(r)}" for r in refusals]
        lines.append(NOTHING_RAN)
        self.post(card, "\n".join(lines))
        _say(card, f"refused — {path}: {said}")

    def one_file(self, entry: dict) -> None:
        path, card = entry.get("path"), entry.get("card")
        plan = self.plans.get(path)
        if plan is None or plan["card"] != card:
            _say(str(card), f"gone — {path} is not {card}'s rows file at HEAD; nothing ran")
            return
        thread = self.thread(card)
        if thread.has(path):
            _say(card, f"already applied — {path}")
            return
        if thread.claimed(path):
            self.strand(card, path)
            return
        node = thread.node
        lane = operator_agent._lane(node)
        if any(operator_agent_apply._same_lane(lane, closed) for closed in CLOSED_LANES):
            self.skip(card, path, lane)
            return
        if operator_agent_apply._same_lane(lane, DONE):
            said, detail = self.done_rule(card, entry.get("added_at"))
            if said == "skip":
                self.skip(card, path, lane)
                return
            if said == "expired":
                self.skip(card, path, lane, by=detail)
                return
            if said == "held":
                newest, until = detail
                newest = f"into {newest}" if newest != "none" else "none"
                self.hold(card, path, f"lane history behind the card, newest move {newest}; "
                                      f"waits until {until}")
                return
        unmet = operator_do_ops.unmet(operator_do_ops.needs(plan), self.grants)
        if unmet:
            self.hold(card, path, "; ".join(unmet))
            return
        text = f"{node.get('title') or ''}\n{node.get('description') or ''}"
        ok, refusals = operator_do_ops.check(plan, text, operator_agent._repo_map(),
                                             _label_slug(node), row=True)
        if not ok:
            self.refuse(card, path, plan, refusals)
            return
        if self.dry_run:
            transcript = operator_do.run(card, plan, dry_run=True, tag=TAG)
            self.would_write += sum(1 for c in transcript.get("commands") or [] if c.get("writes"))
            return
        # Nothing is claimed that this run cannot finish: a kind whose token
        # is not in reach, or a plan whose worst case would outlast the run,
        # is held and stays pending for the next run.
        token = KIND_TOKENS.get(plan["kind"])
        if token is not None and not os.environ.get(token):
            self.hold(card, path, f"no {token} in reach")
            return
        if self.deadline is not None:
            worst = worst_seconds(len(plan["ops"]))
            if _now() + timedelta(seconds=worst) > self.deadline:
                self.hold(card, path, f"its {len(plan['ops'])} command(s) could take "
                                      f"{-(-worst // 60)} minutes, past this run's budget; "
                                      "the next run applies it")
                return
        # The claim stands before the first command, so a run that dies, or
        # whose receipt Linear does not take, never runs this file again.
        self.post(card, f"{self.head(path)}{CLAIMED}\nstep: {_flat(plan['step'])}\n{CLAIM_LINE}")
        with _kind_token(plan["kind"]):
            transcript = operator_do.run(card, plan, tag=TAG)
        ending = self.ending(card, path, plan, transcript, thread)
        composed = operator_decide.do_receipt_text(self.decision(card, node, plan), transcript,
                                                   ending, _now())
        posted = self.post(card, "\n".join([self.head(path)] + composed.splitlines()[2:]))
        _say(card, f"receipt posted — {path}, ending {composed.splitlines()[-1]}")
        if (ending["ending"] == operator_decide.CLOSED
                and ending.get("rule") in operator_decide.CLOSING_RULES
                and not operator_agent_apply._same_lane(lane, DONE)):
            word, what = operator_agent_apply.close_by_rule(
                card, node, ending["rule"], plan["step"],
                lambda: operator_agent_apply._receipt_url(card, {"body": posted}),
                _now(), transcript.get("pull_request"))
            self.report_close(card, path, None, word, what)

    # -- the run --------------------------------------------------------------

    def go(self, pending_path: str) -> int:
        full_history(self.root)
        try:
            with open(pending_path, encoding="utf-8") as fh:
                said = json.load(fh)
            files, closes, repos = said["files"], said["closes"], said["repos"]
            claimed = said.get("claimed") or []
            if not all(isinstance(v, list) for v in (files, closes, repos, claimed)):
                raise ValueError("files, closes, claimed and repos must be lists")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise Unread(f"the pending file {pending_path} does not read "
                         f"({exc.__class__.__name__})") from exc
        self.plans, problems = check_rows(self.root)
        if problems:
            raise Unread(f"the rows directory fails check: {'; '.join(problems)}")
        try:
            self.grants = operator_do.grants(repos)
        except Exception as exc:  # noqa: BLE001 — an unread grant decides nothing
            raise Unread(f"the grant read failed ({exc.__class__.__name__})") from exc
        for repo in repos:
            held = self.grants.get(repo, "unread no answer")
            levels = held if isinstance(held, str) else " ".join(
                f"{key}={held.get(key) or operator_do.NO_LEVEL}" for key in GRANT_KEYS)
            print(_scrub(f"{TAG} grant {repo} — {levels}"), flush=True)
        if files or closes:
            self.sha = _git(self.root, ["rev-parse", "HEAD"])
            self.me = _viewer()
        for close in closes:
            self.retry_close(close)
        for entry in claimed:
            if isinstance(entry, dict):
                self.strand(str(entry.get("card")), str(entry.get("path")))
        for entry in files:
            self.one_file(entry)
        if self.stranded:
            # A claim with no receipt is never run again, so the run stays
            # red while one stands: a retry cannot clear the alarm
            # (vendor-boundaries Q5, DRE-9722).
            raise Stranded(f"{len(self.stranded)} file(s) claimed with no receipt: "
                           f"{', '.join(path for _card, path in self.stranded)}; {STRANDED}")
        if self.dry_run:
            print(f"{SHADOW} {load_config()['switch']} clean would-write={self.would_write} "
                  f"refused={self.refused} skipped={self.skipped} held={self.held}", flush=True)
        else:
            print(f"{TAG} run — refused={self.refused} skipped={self.skipped} "
                  f"held={self.held}", flush=True)
        return EXIT_OK


def apply(pending_path: str, root: str | None = None, dry_run: bool = False,
          budget_minutes: int | None = None) -> int:
    budget = timedelta(minutes=budget_minutes) if budget_minutes is not None else None
    run = Run(root or os.getcwd(), dry_run, _now(), budget)
    try:
        return run.go(pending_path)
    except Stranded as exc:
        if dry_run:
            print(_scrub(f"{SHADOW} {load_config()['switch']} refused — {_flat(exc)}"), flush=True)
        else:
            print(_scrub(f"{TAG} run failed — {_flat(exc)}"), flush=True)
        return EXIT_FAILED
    except Unread as exc:
        if dry_run:
            print(_scrub(f"{SHADOW} {load_config()['switch']} refused — {_flat(exc)}"), flush=True)
        else:
            print(_scrub(f"{TAG} run refused — {_flat(exc)}"), flush=True)
        return EXIT_FAILED


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def _cmd_check(args) -> int:
    _plans, problems = check_rows(args.root)
    for problem in problems:
        print(f"{TAG} check refused — {problem}")
    if problems:
        return EXIT_FAILED
    where = os.path.join(args.root, load_config()["dir"])
    print(f"{TAG} check — {len(_plans)} rows file(s) pass in {where}")
    return EXIT_OK


def _cmd_pending(args) -> int:
    return pending(args.root, args.out)


def _cmd_apply(args) -> int:
    return apply(args.pending, args.root, dry_run=args.dry_run,
                 budget_minutes=args.budget_minutes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="check every rows file offline; runs nothing")
    c.add_argument("--root", default=ROOT)
    c.set_defaults(fn=_cmd_check)

    p = sub.add_parser("pending", help="list the rows files with no receipt, and the closes owed")
    p.add_argument("--out", required=True)
    p.add_argument("--root", default=None,
                   help="the caller's full-history checkout (default: the working directory)")
    p.set_defaults(fn=_cmd_pending)

    a = sub.add_parser("apply", help="apply the pending rows files and post their receipts")
    a.add_argument("--pending", required=True)
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--budget-minutes", type=int, default=None,
                   help="a live file starts only when its worst case ends within this many "
                        "minutes of the run's start (default: no budget)")
    a.add_argument("--root", default=None,
                   help="the caller's full-history checkout (default: the working directory)")
    a.set_defaults(fn=_cmd_apply)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
