#!/usr/bin/env python3
"""The executor of a step's plan (DRE-8924, epic DRE-8738).

A plan, `<CARD>.plan.json`, is in the shape `operator_do_ops.py` declares
(DRE-8922): a typed row in a card's own pull request, applied after its merge
by `scripts/machine_steps.py` (DRE-9721) through
`run(..., tag="machine-step:")`. No model writes a plan: the CEO's decision of 2026-11-14 retired
the run in which a model read a card and planned its step, DRE-9729 deleted
its workflow, and DRE-9730 removed this module's `read`, which wrote the card
file that model read. This module carries a plan out, or in a dry run prints
it. It writes nothing to Linear but the one project status the
`linear-admin` op sets: the receipt and the close are the caller's
(`machine_steps.py`'s, and `operator_agent_apply.py do-close`). The sandbox
fixture card's two commands (DRE-9719) write through `linear_ops.create_card`
and `linear_ops.cmd_state`, and nothing else, and the two initiative commands
(DRE-10355) make one `initiativeUpdate` each, and nothing else.

## check

`check <CARD> --plan <CARD>.plan.json --card <dir>/<CARD>.md --out
<CARD>.check.json [--transcript transcript.json]` runs `operator_do_ops.check`
over the plan against the card's title and description as the card file it
is handed lists them — never its comments, which anyone can write — `config/
repo-map.json` and the slug of the `repo:` label on the file's `Labels:`
line. A plan written for another card is refused too. It always writes

    {"ok": <bool>, "kind": "<kind>", "repo": "<owner/name>" | null,
     "repos": ["<owner/name>", ...], "command_lines": ["<command line>", ...]}

where `repos` is `operator_do_ops.plan_repos(plan)` — every repository the
plan names, at most `max_repos`, the ones an applying script mints one token
for (DRE-9719) — `repo` is the first of them, the one repository the do job
mints a token for (DRE-8928), and `command_lines` are the lines a claim
lists (DRE-8925), empty for a refused plan. A refused plan prints one
`operator-agent: DRE-<n> do refused — <op> · <why>` line per refusal, writes
a transcript (`--transcript`, by default `transcript.json` beside the check
file) with `failed: true` and the refusal as its one entry (`"command":
"check"`, `"writes": false`, `"exit": 1`), runs nothing and exits 1.

## run

`run <CARD> --plan <CARD>.plan.json --out transcript.json [--dry-run]`
renders every op first, with `operator_do_ops.render`, then runs each in
order with one `subprocess.run` of its argv — never through a shell — from
this repository's root, with an environment holding `PATH`, `HOME` and the
one variable `operator_do_ops.credential(kind)` names, and nothing else — a
`workflow` command gets `GH_DISPATCH_TOKEN`'s value as `GH_TOKEN`, the name
`gh` reads, and no other credential. It
stops at the first command that exits non-zero, or cannot start, and marks
the transcript `failed: true`. A plan that does not render, or was written
for another card, runs nothing and is one failed `run` entry. Each command
prints `operator-agent: DRE-<n> ran: <command line> — exit <n>` — or, under
`run(..., tag="machine-step:")`, the rows applier's `machine-step: DRE-<n>
ran: …` (DRE-9782), every line of the call opening that tag — and records
`writes` from `operator_do_ops.writes(op)`. A `pr-open` that exits 0 names
the `html_url` of its JSON output as the transcript's `pull_request`, read
before the output is cut. Under `--dry-run` nothing runs: each op prints
`operator-agent: DRE-<n> would run: <command line>`, and the transcript says
`dry_run: true` with no exits. `run` exits 0 whenever it wrote a transcript,
failed or not, and 2 only when it could not write one.

    {"card": "DRE-<n>", "kind": "<kind>", "dry_run": <bool>,
     "commands": [{"command": "<command line>", "writes": <bool>,
                   "exit": <int>, "output": "<text>"}],
     "failed": <bool>, "pull_request": "<url>" | null}

is the shape `operator_decide.do_receipt_text` reads (DRE-8923). An output
is the command's stdout, then its stderr; past `operator_decide.OUTPUT_CHARS`
(1,500) it is cut, with `… cut, <n> characters` after it, and any value of
`operator_decide.SECRET_ENV` (`GH_TOKEN`, `LINEAR_API_KEY`,
`GH_DISPATCH_TOKEN`) in it reads `[token]` — the rule the receipt applies — so
the transcript never holds a credential.

## grants

`grants(repos)` answers `{<owner/name>: {permission: level} | "unread
<why>"}`: one read of the bureau App's installation per repository, `GET
/repos/<owner/name>/installation`, with an App JWT from `BUREAU_APP_ID` and
`BUREAU_APP_PRIVATE_KEY` through `harness/app_token.py`'s `app_jwt` and its
client. Each level is read off the answer's `permissions` object under
exactly the keys of `PROBED` — `actions`, and `actions_variables`, GitHub's
key for the repository-variables grant (`console_receipt.py`, DRE-8922),
never `variables` — and a key the object lacks is left out. A refused read
is `unread <HTTP status>`. It is the read every later card makes before a row
relies on a grant (DRE-9719), with `operator_do_ops.needs` and `unmet`.

## probe

`probe` reads and writes nothing. For each value of `config/repo-map.json`
that opens the App's organization (`config/operator-do.json`'s `org`), it
prints what `grants` read:

    operator-agent: credential <owner/name> — actions_variables=<level> pull_requests=<level> contents=<level> actions=<level>

where a key `grants` left out reads `none`, and a refused read prints
`operator-agent: credential <owner/name> — unread <HTTP status>`. Then one read of the Linear key's own
user: `operator-agent: credential linear — admin=<true|false>
guest=<true|false>`, or `— unread <why>`. `admin=` is printed for the record
and gates nothing: no declared op needs an admin key (DRE-8922). It holds
`BUREAU_APP_ID`, `BUREAU_APP_PRIVATE_KEY` and `LINEAR_API_KEY`, never prints
a token, and exits 0 with an unread line: it reports, it does not gate.

## linear project-status

`linear project-status "<project>" <status>` is the one Linear command the
`linear-admin` op renders to. It refuses a status off the op's `choices`,
reads the project by its exact name, refuses a name that matches none or
more than one, makes one `projectUpdate` setting the status, reads it back
and prints the status read; a read-back that is not the status asked exits
1. A `projectUpdate` Linear refuses exits 1 with Linear's message as its
output. With no `LINEAR_API_KEY` it sends nothing and exits 1.

## linear sandbox-card-file

`linear sandbox-card-file "<title>" "<description>"` is what the
`sandbox-card-file` op renders to (DRE-9719). It refuses a title that does
not open `SANDBOX FIXTURE (`, then calls `linear_ops.find_open(title)` and
exits 1, filing nothing, when an open card already carries the title, so it
never makes a second open card with one title. Otherwise its one write is
`linear_ops.create_card(title, description, repo_slug="agent-bureau-demo",
lane="Intake")`: one card in Intake with no parent, labeled
`repo:agent-bureau-demo` and nothing else.

## linear sandbox-card-cancel

`linear sandbox-card-cancel "<title>"` is what the `sandbox-card-cancel` op
renders to. It calls `linear_ops.find_open(title)` and exits 1, canceling
nothing, when no open card carries the title. Its one write is
`linear_ops.cmd_state(<identifier>, "Canceled")` on the card that read names.
Then it calls `find_open` once more and exits 1, naming the card it finds,
when another open card still carries the title: `find_open` asks for
`first: 1` and cannot count, so this second read is what keeps two open
cards of one title from passing silently. That card is left as it is —
`sandbox-card-file` never files a second, so a person did. Both commands,
with no `LINEAR_API_KEY`, send nothing and exit 1.

## linear sandbox-initiative-mark and sandbox-initiative-retire

`linear sandbox-initiative-mark "<initiative>"` and `linear
sandbox-initiative-retire "<initiative>"` are what the two initiative ops
render to (DRE-10355). Each refuses a name that opens neither `Demo · ` nor
`Sandbox: `, then reads the initiatives named exactly that, with the
workspace's initiative labels named `sandbox` in the same request, and
refuses, sending nothing, when no non-archived initiative or more than one
carries the name, or when there is no `sandbox` initiative label or more than
one: a label is never created. Its one write is an `initiativeUpdate` whose
`labelIds` are the initiative's own labels with `sandbox` added — retire also
sets status `Canceled` — carrying only what is not already so; an initiative
already so sends nothing and exits 0. It reads the initiative back, prints
its status and labels, and exits 0 only when the read-back carries the label,
and for retire the status `Canceled`. Nothing is archived or deleted, so a
person undoes either in Linear by hand. An `initiativeUpdate` Linear refuses
— the fleet's key is a member key — exits 1 with Linear's message, having
changed nothing; with no `LINEAR_API_KEY` it sends nothing and exits 1.

## The reads, named

Every Linear read here is direct, through `linear_ops.py`, and is counted
by `linear_ops.py`'s own `linear-calls:` and `linear-budget:` lines at exit.
A pass makes at most:

  * two reads per `project-status` op (the name lookup, which carries the
    workspace's project statuses in the same request, and the read-back);
  * one find_open read per sandbox-card-file op, besides the reads
    `linear_ops.create_card` makes of the team, the Intake state and the
    label ids;
  * two find_open reads per sandbox-card-cancel op, besides the reads
    `linear_ops.cmd_state` makes;
  * two reads per sandbox-initiative-mark or sandbox-initiative-retire op
    (the name lookup, which carries the `sandbox` initiative label in the
    same request, and the read-back), and one when nothing needs sending;
  * one read of the key's user (`probe`).

None of them goes through the console's read door, and each for a stated
reason. The door serves no projects, so `project-status` has no door read to
make, and no initiatives, so neither do the initiative commands. The door's `viewer` carries an id and not the key's `admin` or
`guest`, so `probe` has none either. The sandbox commands add no read site: each read
is a call to a function of `linear_ops` already in
`config/linear-direct-reads.json`, kept, and none of their functions here
sends `gql` itself. A `linear-admin` command holds `PATH`, `HOME` and
`LINEAR_API_KEY` alone, so no door variable and no OIDC token, and the
cancel's read follows the file by seconds, while the console's store trails
Linear by its sync's delay. The close's card read, which CAN go through the
door, is `operator_agent_apply.py do-close`'s, and does (DRE-8925). The
read-door epic's per-card child (DRE-8789) names the Operator Agent as
staying on Linear and leaves moving it to this agent's own epics; this list
is what the last child of that epic (DRE-8790) reads to name or move them.

A step this executor refuses, or cannot finish, is left for the CEO or the
card's owner, who reads exactly what ran on the receipt.

## CLI

    operator_do.py check <CARD> --plan P --card F --out C [--transcript T]
                                                     exit 1: the plan is refused
    operator_do.py run <CARD> --plan P --out T [--dry-run]
                                                     exit 2: no transcript written
    operator_do.py probe                             exit 0 always
    operator_do.py linear project-status "<project>" <status>
                                                     exit 1: refused or not set
    operator_do.py linear sandbox-card-file "<title>" "<description>"
                                                     exit 1: refused or an open card has it
    operator_do.py linear sandbox-card-cancel "<title>"
                                                     exit 1: none canceled, or another stays open
    operator_do.py linear sandbox-initiative-mark "<initiative>"
    operator_do.py linear sandbox-initiative-retire "<initiative>"
                                                     exit 1: refused, or the read-back is not so
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import linear_ops  # noqa: E402
import operator_agent  # noqa: E402 — the repo map
import operator_decide  # noqa: E402
import operator_do_ops  # noqa: E402
from harness import app_token  # noqa: E402
from harness.github_api import GitHub, GitHubError  # noqa: E402

ROOT = operator_agent.ROOT
TAG = operator_decide.LOG_TAG

#: The variables a command's environment keeps besides its one credential.
KEPT_ENV = ("PATH", "HOME")
#: The installation's permissions `grants` reads and the probe prints, in
#: order, under GitHub's own keys. No kind's `grants` names `actions`: it is
#: read for the record, the grant the App lacks and the reason a dispatch runs
#: on the calling workflow's own token.
PROBED = ("actions_variables", "pull_requests", "contents", "actions")
#: The credential a command is handed under another name: the calling
#: workflow's own token is `GH_DISPATCH_TOKEN`, and `gh` reads `GH_TOKEN`.
HANDED_AS = {"GH_DISPATCH_TOKEN": "GH_TOKEN"}
NO_LEVEL = "none"
#: How long one command may run before it is a failed command.
COMMAND_SECONDS = 600
#: The exit a command that could not start, or ran out of time, records.
EXIT_NOT_STARTED, EXIT_TIMED_OUT = 127, 124
PR_OPEN = "pr-open"
PROJECT_STATUS = "project-status"
#: The initiative label agent-bureau's console reads as a sandbox, and the
#: status a retired one carries beside it (DRE-10355).
SANDBOX_LABEL = "sandbox"
RETIRED_STATUS = "Canceled"

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_NO_TRANSCRIPT = 2

#: The App's REST opener; None is the client's own urlopen. Tests stub it.
_github_opener = None

_CARD_LINE = re.compile(r"^Card: (?P<card>\S+)$", re.MULTILINE)
_TITLE_LINE = re.compile(r"^Title: (?P<title>.*)$", re.MULTILINE)
_LABELS_LINE = re.compile(r"^Labels: (?P<labels>.*)$", re.MULTILINE)
_COMMENTS_HEAD = re.compile(r"^Comments — the \d+ newest, oldest first:$", re.MULTILINE)


# --------------------------------------------------------------------------- #
# output                                                                       #
# --------------------------------------------------------------------------- #


def clean(output) -> str:
    """`output` as a transcript holds it: every value of `GH_TOKEN` or
    `LINEAR_API_KEY` read as `[token]`, then cut at `OUTPUT_CHARS` with
    `… cut, <n> characters` after it."""
    text = operator_decide._scrub(str(output or ""))
    cut = len(text) - operator_decide.OUTPUT_CHARS
    if cut > 0:
        text = f"{text[:operator_decide.OUTPUT_CHARS]}\n… cut, {cut} characters"
    return text


def _say(card: str, what: str, tag: str = TAG) -> None:
    print(f"{tag} {card} {what}")


def _write_json(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _read_json(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _transcript(card: str, kind, commands: list, *, dry_run: bool = False,
                failed: bool = False, pull_request: str | None = None) -> dict:
    return {"card": card, "kind": kind if isinstance(kind, str) else "", "dry_run": dry_run,
            "commands": commands, "failed": failed, "pull_request": pull_request}


def _refusal_entry(command: str, why) -> dict:
    return {"command": command, "writes": False, "exit": 1, "output": clean(why)}


# --------------------------------------------------------------------------- #
# check                                                                        #
# --------------------------------------------------------------------------- #


def card_text(card_md: str) -> tuple:
    """`(card, text, slug)` off a card file: the card it names, its title and
    description as one text — never its comments — and the slug of the first
    `repo:` label on its `Labels:` line, or None."""
    card = _CARD_LINE.search(card_md)
    title = _TITLE_LINE.search(card_md)
    labels = _LABELS_LINE.search(card_md)
    head, _sep, rest = card_md.partition("\nDescription:\n")
    comments = _COMMENTS_HEAD.search(rest)
    description = rest[:comments.start()] if comments else ""
    slug = next((name.strip()[len("repo:"):].strip().lower()
                 for name in (labels.group("labels").split(",") if labels else [])
                 if name.strip().lower().startswith("repo:")), None)
    return ((card.group("card") if card else None),
            f"{title.group('title') if title else ''}\n{description.strip()}", slug)


def _refusal_line(refusal: str) -> str:
    op, sep, why = refusal.partition(": ")
    return f"do refused — {op} · {why}" if sep else f"do refused — plan · {refusal}"


def check(card: str, plan, card_md: str) -> tuple:
    """`(check file, refusals)` for one plan against its card file."""
    named, text, slug = card_text(card_md)
    refusals = []
    if named != card:
        refusals.append(f"plan: the card file is {named or 'no card'}'s, not {card}'s")
    if isinstance(plan, dict) and plan.get("card") != card:
        refusals.append(f"plan: it is written for {plan.get('card')!r}, not {card}")
    _ok, found = operator_do_ops.check(plan, text, operator_agent._repo_map(), slug)
    refusals += found
    try:
        repos = operator_do_ops.plan_repos(plan)
    except (ValueError, AttributeError):
        repos = []
    lines = []
    if not refusals:
        lines = [operator_do_ops.command_line(op) for op in plan["ops"]]
    kind = plan.get("kind") if isinstance(plan, dict) else None
    return ({"ok": not refusals, "kind": kind if isinstance(kind, str) else "",
             "repo": next(iter(repos), None), "repos": repos, "command_lines": lines},
            refusals)


# --------------------------------------------------------------------------- #
# run                                                                          #
# --------------------------------------------------------------------------- #


def command_env(kind: str, doc: dict | None = None) -> dict:
    """`PATH`, `HOME` and the kind's one credential, as this process holds
    them, and nothing else. A credential in `HANDED_AS` is handed under that
    name: a `workflow` command's `GH_TOKEN` is `GH_DISPATCH_TOKEN`'s value."""
    env = {name: os.environ[name] for name in KEPT_ENV if name in os.environ}
    credential = operator_do_ops.credential(kind, doc)
    if credential in os.environ:
        env[HANDED_AS.get(credential, credential)] = os.environ[credential]
    return env


def _pull_request(stdout: str) -> str | None:
    try:
        said = json.loads(stdout)
    except ValueError:
        return None
    url = said.get("html_url") if isinstance(said, dict) else None
    return url if isinstance(url, str) and url.startswith("https://") else None


def _one(argv: list, env: dict) -> tuple:
    """`(exit, stdout, output)` of one command, run without a shell."""
    try:
        done = subprocess.run(argv, shell=False, env=env, cwd=ROOT, capture_output=True,
                              text=True, timeout=COMMAND_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        return EXIT_TIMED_OUT, "", f"ran past {COMMAND_SECONDS} seconds and was stopped"
    except OSError as exc:
        return EXIT_NOT_STARTED, "", f"could not start: {exc}"
    stdout, stderr = done.stdout or "", done.stderr or ""
    return done.returncode, stdout, "\n".join(part for part in (stdout, stderr) if part)


def run(card: str, plan, dry_run: bool = False, tag: str = TAG) -> dict:
    """The transcript of one plan's commands, run in order or, `dry_run`,
    only printed. Prints one line per command, each opening `tag` —
    `operator-agent:` unless a caller names its own, as the rows applier
    names `machine-step:` (DRE-9782, DRE-9783)."""
    kind = plan.get("kind") if isinstance(plan, dict) else None
    try:
        if not isinstance(plan, dict) or plan.get("card") != card:
            raise ValueError(f"the plan is not {card}'s")
        doc = operator_do_ops.load()
        env = command_env(kind, doc)
        steps = [(operator_do_ops.render(op, doc), operator_do_ops.command_line(op, doc),
                  operator_do_ops.writes(op, doc), op.get("op")) for op in plan["ops"]]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        _say(card, f"do refused — run · {exc}", tag)
        return _transcript(card, kind, [_refusal_entry("run", exc)], failed=True)

    if dry_run:
        for _argv, line, _writes, _name in steps:
            _say(card, f"would run: {line}", tag)
        return _transcript(card, kind, [{"command": line, "writes": writes}
                                        for _argv, line, writes, _name in steps], dry_run=True)

    commands, pull_request = [], None
    for argv, line, writes, name in steps:
        code, stdout, output = _one(argv, env)
        _say(card, f"ran: {line} — exit {code}", tag)
        commands.append({"command": line, "writes": writes, "exit": code,
                         "output": clean(output)})
        if code != 0:
            return _transcript(card, kind, commands, failed=True, pull_request=pull_request)
        if name == PR_OPEN:
            pull_request = _pull_request(stdout) or pull_request
    return _transcript(card, kind, commands, pull_request=pull_request)


# --------------------------------------------------------------------------- #
# probe                                                                        #
# --------------------------------------------------------------------------- #


_VIEWER_QUERY = "query { viewer { id admin guest } }"


def _fleet(doc: dict) -> list:
    return list(dict.fromkeys(repo for repo in operator_agent._repo_map().values()
                              if isinstance(repo, str) and repo.startswith(doc["org"])))


def _levels(permissions: dict) -> str:
    return " ".join(f"{key}={permissions.get(key) or NO_LEVEL}" for key in PROBED)


def _bool(value) -> str:
    return "true" if value is True else "false"


def grants(repos) -> dict:
    """`{repo: {permission: level} | "unread <why>"}`: one read of the App's
    installation per repository, each level under a key of `PROBED`."""
    app_id = os.environ.get("BUREAU_APP_ID") or ""
    key = os.environ.get("BUREAU_APP_PRIVATE_KEY") or ""
    client, why = None, "no App key in BUREAU_APP_ID and BUREAU_APP_PRIVATE_KEY"
    if app_id and key:
        try:
            client = GitHub(app_token.app_jwt(app_id, key), opener=_github_opener,
                            identity="bureau-app")
        except (RuntimeError, OSError):
            why = "no App JWT could be signed"
    held = {}
    for repo in repos:
        if client is None:
            held[repo] = f"unread {why}"
            continue
        try:
            installation = client.request("GET", f"/repos/{repo}/installation") or {}
        except GitHubError as exc:
            held[repo] = f"unread {exc.status}"
            continue
        permissions = installation.get("permissions") if isinstance(installation, dict) else None
        permissions = permissions if isinstance(permissions, dict) else {}
        held[repo] = {k: permissions[k] for k in PROBED if isinstance(permissions.get(k), str)}
    return held


def probe() -> None:
    """One credential line per fleet repository, then one for Linear."""
    for repo, held in grants(_fleet(operator_do_ops.load())).items():
        said = held if isinstance(held, str) else _levels(held)
        print(f"{TAG} credential {repo} — {said}")
    print(f"{TAG} credential linear — {_linear_user()}")


def _linear_user() -> str:
    if not os.environ.get("LINEAR_API_KEY"):
        return "unread no LINEAR_API_KEY"
    try:
        viewer = (linear_ops.gql(_VIEWER_QUERY) or {}).get("viewer") or {}
    except Exception as exc:  # noqa: BLE001 — it reports, it does not gate
        return f"unread {_flat(operator_decide._scrub(str(exc)))}"
    return f"admin={_bool(viewer.get('admin'))} guest={_bool(viewer.get('guest'))}"


def _flat(text: str, limit: int = 300) -> str:
    return " ".join(text.split())[:limit]


# --------------------------------------------------------------------------- #
# linear project-status                                                        #
# --------------------------------------------------------------------------- #


_PROJECTS_QUERY = """query($name: String!) {
  projects(filter: { name: { eq: $name } }, first: 10) { nodes { id name status { name } } }
  projectStatuses { nodes { id name type } }
}"""
_PROJECT_UPDATE = """mutation($id: String!, $statusId: String!) {
  projectUpdate(id: $id, input: { statusId: $statusId }) { success }
}"""
_PROJECT_QUERY = """query($id: String!) { project(id: $id) { id name status { name } } }"""


def _choices(doc: dict) -> list:
    row = doc["kinds"]["linear-admin"]["ops"][PROJECT_STATUS]
    return list(row["choices"]["status"])


def project_status(name: str, status: str) -> int:
    """Set the status of the one project named exactly `name`; print what it
    read back. Exit 0 when the read-back is `status`, 1 otherwise."""
    choices = _choices(operator_do_ops.load())
    if status not in choices:
        print(f"project-status refused — {status!r} is not one of {', '.join(choices)}")
        return EXIT_REFUSED
    if not os.environ.get("LINEAR_API_KEY"):
        print("project-status refused — no LINEAR_API_KEY; nothing was sent")
        return EXIT_REFUSED
    try:
        found = linear_ops.gql(_PROJECTS_QUERY, {"name": name})
    except linear_ops.LinearError as exc:
        print(f"project-status unread — {exc}")
        return EXIT_REFUSED
    named = [p for p in ((found.get("projects") or {}).get("nodes") or [])
             if isinstance(p, dict) and p.get("name") == name]
    if not named:
        print(f"project-status refused — no project is named exactly {name!r}")
        return EXIT_REFUSED
    if len(named) > 1:
        print(f"project-status refused — {len(named)} projects are named exactly {name!r}")
        return EXIT_REFUSED
    statuses = (found.get("projectStatuses") or {}).get("nodes") or []
    target = (next((s for s in statuses if s.get("name") == status), None)
              or next((s for s in statuses if s.get("type") == status.lower()), None))
    if target is None:
        print(f"project-status refused — the workspace has no {status!r} project status")
        return EXIT_REFUSED
    project = named[0]
    try:
        done = linear_ops.gql(_PROJECT_UPDATE, {"id": project["id"], "statusId": target["id"]})
    except linear_ops.LinearError as exc:
        print(f"project-status refused by Linear — {exc}")
        return EXIT_REFUSED
    if not ((done or {}).get("projectUpdate") or {}).get("success"):
        print(f"project-status refused by Linear — the projectUpdate answered {done!r}")
        return EXIT_REFUSED
    try:
        back = linear_ops.gql(_PROJECT_QUERY, {"id": project["id"]})
    except linear_ops.LinearError as exc:
        print(f"project-status set, and its read-back failed — {exc}")
        return EXIT_REFUSED
    read = (((back or {}).get("project") or {}).get("status") or {}).get("name") or "unread"
    print(f"project {name!r} status read back: {read}")
    return EXIT_OK if read == target.get("name") else EXIT_REFUSED


# --------------------------------------------------------------------------- #
# linear sandbox-card-file and sandbox-card-cancel                             #
# --------------------------------------------------------------------------- #


def _sandbox_refusal(command: str, title: str) -> int | None:
    """EXIT_REFUSED, said, for a title off the prefix or a run with no key."""
    if not title.startswith(operator_do_ops.FIXTURE_PREFIX):
        print(f"{command} refused — {title!r} does not open "
              f"{operator_do_ops.FIXTURE_PREFIX!r}; nothing was sent")
        return EXIT_REFUSED
    if not os.environ.get("LINEAR_API_KEY"):
        print(f"{command} refused — no LINEAR_API_KEY; nothing was sent")
        return EXIT_REFUSED
    return None


def sandbox_card_file(title: str, description: str) -> int:
    """File one fixture card titled `title` in Intake on the demo repository,
    unless an open card already carries the title."""
    command = "sandbox-card-file"
    refused = _sandbox_refusal(command, title)
    if refused is not None:
        return refused
    try:
        standing = linear_ops.find_open(title)
        if standing:
            print(f"{command} refused — {standing} is already an open card titled {title!r}; "
                  "nothing was filed")
            return EXIT_REFUSED
        card = linear_ops.create_card(title, description, repo_slug="agent-bureau-demo",
                                      lane="Intake")
    except linear_ops.LinearError as exc:
        print(f"{command} failed — {exc}")
        return EXIT_REFUSED
    card = card if isinstance(card, dict) else {}
    print(f"{command} filed {card.get('identifier') or 'a card'} titled {title!r} in "
          f"Intake: {card.get('url') or ''}".rstrip())
    return EXIT_OK


def sandbox_card_cancel(title: str) -> int:
    """Cancel the open card titled `title`, then name any other that still
    carries the title."""
    command = "sandbox-card-cancel"
    refused = _sandbox_refusal(command, title)
    if refused is not None:
        return refused
    try:
        card = linear_ops.find_open(title)
        if not card:
            print(f"{command} refused — no open card is titled {title!r}; nothing was canceled")
            return EXIT_REFUSED
        # The lanes are named at each call, so the ready-lane writer check
        # (scripts/ready_lane_writers.py) reads them there.
        if not linear_ops.cmd_state(card, "Canceled"):
            print(f"{command} refused — {card} was not moved to Canceled")
            return EXIT_REFUSED
        other = linear_ops.find_open(title)
    except linear_ops.LinearError as exc:
        print(f"{command} failed — {exc}")
        return EXIT_REFUSED
    if other:
        still = "still reads as open" if other == card else "is another open card"
        print(f"{command} canceled {card}, and {other} {still} titled {title!r} — left as it "
              "is: sandbox-card-file never files a second, so a person did")
        return EXIT_REFUSED
    print(f"{command} canceled {card} titled {title!r}")
    return EXIT_OK


# --------------------------------------------------------------------------- #
# linear sandbox-initiative-mark and sandbox-initiative-retire (DRE-10355)     #
# --------------------------------------------------------------------------- #


_INITIATIVES_QUERY = """query($name: String!, $label: String!) {
  initiatives(filter: { name: { eq: $name } }, first: 10) {
    nodes { id name status archivedAt labels { nodes { id name } } }
  }
  initiativeLabels(filter: { name: { eq: $label } }, first: 10) { nodes { id name } }
}"""
_INITIATIVE_UPDATE = """mutation($id: String!, $input: InitiativeUpdateInput!) {
  initiativeUpdate(id: $id, input: $input) { success }
}"""
_INITIATIVE_QUERY = """query($id: String!) {
  initiative(id: $id) { id name status labels { nodes { id name } } }
}"""


def _label_nodes(initiative: dict) -> list:
    nodes = ((initiative or {}).get("labels") or {}).get("nodes") or []
    return [n for n in nodes if isinstance(n, dict)]


def _initiative_said(initiative: dict) -> str:
    names = ", ".join(sorted(str(n.get("name")) for n in _label_nodes(initiative))) or "none"
    return f"status {initiative.get('status') or 'unread'}, labels {names}"


def sandbox_initiative(name: str, retire: bool) -> int:
    """Add the existing `sandbox` initiative label to the one non-archived
    initiative named exactly `name`, keeping its other labels; `retire` also
    sets status `Canceled`. One `initiativeUpdate`, never an archive, a
    delete or a new label. Exit 0 when the read-back — or, with nothing to
    send, the lookup — shows the wanted state, 1 otherwise."""
    command = f"sandbox-initiative-{'retire' if retire else 'mark'}"
    prefixes = operator_do_ops.INITIATIVE_PREFIXES
    if not name.startswith(prefixes):
        print(f"{command} refused — {name!r} does not open "
              f"{' or '.join(repr(p) for p in prefixes)}; nothing was sent")
        return EXIT_REFUSED
    if not os.environ.get("LINEAR_API_KEY"):
        print(f"{command} refused — no LINEAR_API_KEY; nothing was sent")
        return EXIT_REFUSED
    try:
        found = linear_ops.gql(_INITIATIVES_QUERY, {"name": name, "label": SANDBOX_LABEL}) or {}
    except linear_ops.LinearError as exc:
        print(f"{command} unread — {exc}")
        return EXIT_REFUSED
    named = [i for i in ((found.get("initiatives") or {}).get("nodes") or [])
             if isinstance(i, dict) and i.get("name") == name and not i.get("archivedAt")]
    if not named:
        print(f"{command} refused — no initiative is named exactly {name!r}; nothing was sent")
        return EXIT_REFUSED
    if len(named) > 1:
        print(f"{command} refused — {len(named)} initiatives are named exactly {name!r}; "
              "nothing was sent")
        return EXIT_REFUSED
    labels = [n for n in ((found.get("initiativeLabels") or {}).get("nodes") or [])
              if isinstance(n, dict) and n.get("name") == SANDBOX_LABEL and n.get("id")]
    if not labels:
        print(f"{command} refused — the workspace has no initiative label named exactly "
              f"{SANDBOX_LABEL!r}, and none is created; nothing was sent")
        return EXIT_REFUSED
    if len(labels) > 1:
        print(f"{command} refused — {len(labels)} initiative labels are named exactly "
              f"{SANDBOX_LABEL!r}; nothing was sent")
        return EXIT_REFUSED
    initiative, label = named[0], labels[0]
    own = [n.get("id") for n in _label_nodes(initiative) if n.get("id")]
    update = {}
    if label["id"] not in own:
        update["labelIds"] = own + [label["id"]]
    if retire and initiative.get("status") != RETIRED_STATUS:
        update["status"] = RETIRED_STATUS
    if not update:
        print(f"{command} — initiative {name!r} is already so ({_initiative_said(initiative)}); "
              "nothing was sent")
        return EXIT_OK
    try:
        done = linear_ops.gql(_INITIATIVE_UPDATE, {"id": initiative["id"], "input": update})
    except linear_ops.LinearError as exc:
        print(f"{command} refused by Linear — {exc}")
        return EXIT_REFUSED
    if not ((done or {}).get("initiativeUpdate") or {}).get("success"):
        print(f"{command} refused by Linear — the initiativeUpdate answered {done!r}")
        return EXIT_REFUSED
    try:
        back = (linear_ops.gql(_INITIATIVE_QUERY, {"id": initiative["id"]}) or {}).get(
            "initiative") or {}
    except linear_ops.LinearError as exc:
        print(f"{command} sent, and its read-back failed — {exc}")
        return EXIT_REFUSED
    print(f"initiative {name!r} read back: {_initiative_said(back)}")
    labeled = label["id"] in [n.get("id") for n in _label_nodes(back)]
    canceled = not retire or back.get("status") == RETIRED_STATUS
    return EXIT_OK if labeled and canceled else EXIT_REFUSED


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def _cmd_check(args) -> int:
    try:
        plan = _read_json(args.plan)
    except (OSError, ValueError) as exc:
        plan = None
        unreadable = [f"plan: {args.plan} is not readable JSON ({exc.__class__.__name__})"]
    else:
        unreadable = []
    try:
        with open(args.card, encoding="utf-8") as fh:
            card_md = fh.read()
    except OSError as exc:
        unreadable.append(f"plan: the card file {args.card} is not readable "
                          f"({exc.__class__.__name__})")
    if unreadable:
        checked = {"ok": False, "kind": "", "repo": None, "repos": [], "command_lines": []}
        refusals = unreadable
    else:
        checked, refusals = check(args.card_id, plan, card_md)
    _write_json(args.out, checked)
    if not refusals:
        return EXIT_OK
    for refusal in refusals:
        _say(args.card_id, _refusal_line(refusal))
    transcript = args.transcript or os.path.join(os.path.dirname(args.out), "transcript.json")
    _write_json(transcript, _transcript(args.card_id, checked["kind"],
                                        [_refusal_entry("check", "\n".join(refusals))],
                                        failed=True))
    return EXIT_REFUSED


def _cmd_run(args) -> int:
    try:
        plan = _read_json(args.plan)
    except (OSError, ValueError) as exc:
        why = f"{args.plan} is not readable JSON ({exc.__class__.__name__})"
        _say(args.card, f"do refused — run · {why}")
        transcript = _transcript(args.card, "", [_refusal_entry("run", why)], failed=True)
    else:
        transcript = run(args.card, plan, dry_run=args.dry_run)
    try:
        _write_json(args.out, transcript)
    except OSError as exc:
        print(f"ERROR: the transcript could not be written to {args.out} ({exc})",
              file=sys.stderr)
        return EXIT_NO_TRANSCRIPT
    return EXIT_OK


def _cmd_probe(_args) -> int:
    probe()
    return EXIT_OK


def _cmd_project_status(args) -> int:
    return project_status(args.project, args.status)


def _cmd_sandbox_card_file(args) -> int:
    return sandbox_card_file(args.title, args.description)


def _cmd_sandbox_card_cancel(args) -> int:
    return sandbox_card_cancel(args.title)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="check the plan against the card; runs nothing")
    c.add_argument("card_id", metavar="card")
    c.add_argument("--plan", required=True)
    c.add_argument("--card", required=True, help="the card's file: its Card:, Title:, Labels: and Description:")
    c.add_argument("--out", required=True)
    c.add_argument("--transcript", default=None,
                   help="where a refusal's transcript goes; transcript.json beside --out")
    c.set_defaults(fn=_cmd_check)

    u = sub.add_parser("run", help="run the plan's commands, or with --dry-run print them")
    u.add_argument("card")
    u.add_argument("--plan", required=True)
    u.add_argument("--out", required=True)
    u.add_argument("--dry-run", action="store_true")
    u.set_defaults(fn=_cmd_run)

    p = sub.add_parser("probe", help="read each credential's grants; writes nothing")
    p.set_defaults(fn=_cmd_probe)

    lin = sub.add_parser("linear", help="the Linear commands the linear-admin ops render to")
    lin_sub = lin.add_subparsers(dest="linear_cmd", required=True)
    ps = lin_sub.add_parser("project-status", help="set one project's status by its exact name")
    ps.add_argument("project")
    ps.add_argument("status")
    ps.set_defaults(fn=_cmd_project_status)
    sf = lin_sub.add_parser("sandbox-card-file", help="file one sandbox fixture card in Intake")
    sf.add_argument("title")
    sf.add_argument("description")
    sf.set_defaults(fn=_cmd_sandbox_card_file)
    sc = lin_sub.add_parser("sandbox-card-cancel",
                            help="cancel the open sandbox fixture card with this title")
    sc.add_argument("title")
    sc.set_defaults(fn=_cmd_sandbox_card_cancel)
    for cmd, retire, said in (("sandbox-initiative-mark", False,
                               "add the sandbox label to one demo or proof initiative"),
                              ("sandbox-initiative-retire", True,
                               "add the sandbox label and set status Canceled")):
        si = lin_sub.add_parser(cmd, help=said)
        si.add_argument("initiative")
        si.set_defaults(fn=lambda a, retire=retire: sandbox_initiative(a.initiative, retire))

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
