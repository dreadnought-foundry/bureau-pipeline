#!/usr/bin/env python3
"""Every release-train repo reads the one stop rule (DRE-10148).

The infrastructure stop rule is to live once, in bureau-pipeline's
`config/infra-stop-rule.json` (DRE-10147), and a product is to take it up
through the shared infrastructure deploy: a `.github/workflows/infra-deploy.yml`
stub that calls
`dreadnought-foundry/bureau-pipeline/.github/workflows/infra-deploy.yml@stable`
(the shared workflow is DRE-10150), and an `"infra": {"script": "<path>"}`
declaration on each release surface that names a deploy `script`. This check
says, hourly and per train repo, whether that is so.

None of those three is in place when this check lands. Above all, the release
train's own schema check (`release_train.SCHEMA`) refuses a surface carrying
`infra` until DRE-10151 adds the field, and a train refuses to run on a file
it calls malformed — so until then no real repo can read `reads`, and the
alert's remedy names DRE-10151 rather than asking for an edit that would stop
the repo's train (`schema_admits_infra`). The day the schema admits `infra`,
the remedy asks for the declaration, with no edit here.

## Who is read — discovered, never listed

`check --owner <owner>` reads every slug in `config/repo-map.json` whose
repository's owner is `<owner>`, with that owner's App token from `GH_TOKEN`,
because an installation token is scoped to one installation. A repo is a
TRAIN REPO when its `.github/bureau/release.json` holds at least one surface
naming a `script`; a repo with no such file, or only `channel` surfaces,
prints nothing. With no token, every slug of the owner prints
`cannot read — no token for <owner>` and nothing is read.

## The line — one per train repo, under `TAG`

    infra-rule-fleet: <slug> reads
    infra-rule-fleet: <slug> own copy — <path>
    infra-rule-fleet: <slug> not yet — <reason>
    infra-rule-fleet: <slug> not adopted — <what is missing>
    infra-rule-fleet: <slug> cannot read — <why>

In that order of precedence. `reads` — the stub calls the shared workflow, at
any ref, and every scripted surface declares `infra` — wins whatever the data
file says. `own copy` — the repo holds a file named `infra-stop-rule.json`,
anywhere in its default branch's tree — also wins whatever the data file
says: a repo keeping its own rule is exactly what this exists to find.
Because `reads` comes first, the tree is read for a copy only on a repo that
has not adopted: a repo that reads the shared rule and also keeps a stale
local copy reads `reads`, and that copy is never looked for.
`not yet` quotes the reason `config/infra-rule-fleet.json` gives for a slug it
names; everything else that does not read is `not adopted`. Any read GitHub
did not answer — a refusal, a file that is not JSON, a tree GitHub cut short —
is `cannot read`, never `reads` and never `not adopted`. A 404 is an answer:
no `release.json` is no train, and no stub is a missing stub.

`config/proof-reach.json` declares the line, so a proof run may quote it from
the `Infra rule fleet` step's log in each `Watch <owner>` job of Nightly Watch.

## The alert

A repo that is `not adopted` or `own copy` raises ONE console alert,
`infra_rule_fleet:<slug>:not_reading`, at WARN, through
`scripts/pipeline_notice.py`; its key is a constant per repo, so next hour's
identical raise is answered `repeat`. A repo that reads `reads` or `not yet`
resolves it (a key not open answers `not-open`). A repo that is `cannot read`
neither raises nor resolves: nothing is decided on a read that did not happen.

## GitHub's hourly budget (DRE-6461)

Once GitHub refuses a read because the installation's hourly request budget
is spent, the check asks nothing more that run: every later repo of the owner
prints `cannot read — the installation's hourly request budget was spent, so
the check stopped asking`, without a read. The budget is the one the
missing-nightly alarm beside it reads with, so a throttled hour costs one
refused read here, not two to four per repo.
The raise hands no fallback card: the door being down loses the alert for the
hour (`lost`, on the log), and the `infra-rule-fleet:` line still says it —
an hourly check filing a card per repo per hour is the noise the door exists
to end.

## The data file — only the deliberate exceptions

`config/infra-rule-fleet.json` is `{"_readme": "…", "not_yet": {"<slug>":
"<reason>"}}`. The list of train repos is never written down; only a repo left
off the shared deploy on purpose is, with its reason. A file that will not
read, or fails `data_problems`, reads no repo: every slug of the owner prints
`cannot read` naming the file, and nothing is raised.

The command exits 0 whatever it finds, so a finding never turns an owner's
Nightly Watch leg red.

    python3 scripts/infra_rule_fleet.py check --owner <owner> [--map <file>] [--data <file>]

## An entry leaves with its route — `prune` (DRE-11360)

Onboarding retires a project by a pull request that drops its slug from
`config/repo-map.json` (agent-bureau's `50_retire_route`). Its entry here
would then fail `data_problems` and turn that pull request red, so the same
pull request is to run `prune`: it takes out every `not_yet` entry whose slug
the map no longer holds, rewrites the file in its own shape only when one
went, and prints one line per slug it removed, or that it removed none. Every
other entry, and `_readme`, is kept byte for byte.

`50_retire_route` does not run it yet: agent-bureau's DRE-11362 adds that
call, and it can land only after this command is on main. Until then,
whoever retires a project runs `prune` on the retirement's pull request.

    python3 scripts/infra_rule_fleet.py prune [--map <file>] [--data <file>]
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# One reader of GitHub for the hourly watch, not a second: `_gh_api` retries a
# server error inside a run-wide budget and raises `Unreadable` for every
# refusal, marking GitHub's 404 as the one that is an answer; `_decode`
# refuses a contents answer that is not a whole file.
from nightly_watch import (  # noqa: E402
    RetryBudget, Unreadable, _decode, _gh_api,
)
import release_train  # noqa: E402
from release_train import fleet_roster  # noqa: E402

TAG = "infra-rule-fleet:"

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "config" / "infra-rule-fleet.json"
DATA_NAME = "config/infra-rule-fleet.json"

RELEASE = ".github/bureau/release.json"
STUB = ".github/workflows/infra-deploy.yml"
#: The shared workflow a stub calls; any ref after the `@` reads.
CALLEE = "dreadnought-foundry/bureau-pipeline/.github/workflows/infra-deploy.yml"
RULE_FILE = "infra-stop-rule.json"

READS = "reads"
OWN_COPY = "own copy"
NOT_YET = "not yet"
NOT_ADOPTED = "not adopted"
CANNOT_READ = "cannot read"
#: The states that raise the alert, and those that resolve it.
RAISING = (OWN_COPY, NOT_ADOPTED)
RESOLVING = (READS, NOT_YET)

SEVERITY = "WARN"

#: The card that teaches `release_train`'s schema check the `infra` field.
SCHEMA_CARD = "DRE-10151"
#: The line printed for a repo not asked because GitHub throttled the run.
NOT_ASKED = ("the installation's hourly request budget was spent, so the "
             "check stopped asking")


def schema_admits_infra() -> bool:
    """True once the release train's schema check accepts an `infra` field on
    a surface — before that, declaring it makes the train refuse to run."""
    return "infra" in {f.name for f in release_train.SCHEMA}


def notice_key(slug: str) -> str:
    """The one console alert per repo."""
    return f"infra_rule_fleet:{slug}:not_reading"


def contents_path(repo: str, path: str, branch: str) -> str:
    return (f"repos/{repo}/contents/{path}"
            f"?ref={urllib.parse.quote(branch, safe='')}")


def tree_path(repo: str, branch: str) -> str:
    return (f"repos/{repo}/git/trees/{urllib.parse.quote(branch, safe='')}"
            f"?recursive=1")


@dataclass(frozen=True)
class Finding:
    slug: str
    state: str
    detail: str = ""

    def line(self) -> str:
        tail = f" — {self.detail}" if self.detail else ""
        return f"{TAG} {self.slug} {self.state}{tail}"


# ── the data file ────────────────────────────────────────────────────────── #


def data_problems(doc, repo_map: dict) -> list:
    """What is wrong with the data file, read against the roster: an entry
    with an empty reason, or a slug the map does not hold."""
    if not isinstance(doc, dict) or not isinstance(doc.get("not_yet"), dict):
        return ["the file is not an object with a `not_yet` object"]
    out = []
    for slug, reason in doc["not_yet"].items():
        if slug not in repo_map:
            out.append(f"`not_yet` names {slug!r}, which is not a key of "
                       "config/repo-map.json")
        if not isinstance(reason, str) or not reason.strip():
            out.append(f"`not_yet` gives {slug!r} no reason")
    return out


#: What `prune` prints when every slug is still mapped.
PRUNED_NONE = ("removed none: every slug in `not_yet` is a key of "
               "config/repo-map.json")


def pruned_line(slug: str) -> str:
    """What `prune` prints for one entry it took out."""
    return f"removed {slug}: config/repo-map.json no longer holds it"


def prune(doc: dict, repo_map: dict) -> dict:
    """The data with every `not_yet` entry whose slug the map no longer holds
    taken out — a copy; every other key and entry is kept, in order.

    ValueError when `doc` is not an object with a `not_yet` object."""
    if not isinstance(doc, dict) or not isinstance(doc.get("not_yet"), dict):
        raise ValueError("the data is not an object with a `not_yet` object")
    out = dict(doc)
    out["not_yet"] = {slug: reason for slug, reason in doc["not_yet"].items()
                      if slug in repo_map}
    return out


def load_not_yet(path: Path, repo_map: dict) -> dict:
    """The data file's `not_yet`, or ValueError naming what is wrong."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"{e}") from e
    problems = data_problems(doc, repo_map)
    if problems:
        raise ValueError("; ".join(problems))
    return {slug: reason.strip() for slug, reason in doc["not_yet"].items()}


# ── reading one repo ─────────────────────────────────────────────────────── #


def _why(refusal: Exception) -> str:
    text = " ".join(str(refusal).split())
    return text[:200] or type(refusal).__name__


def _file(api, repo: str, path: str, branch: str) -> str | None:
    """The file's text, None on a 404; Unreadable for anything else."""
    try:
        blob = api(contents_path(repo, path, branch))
    except Unreadable as refusal:
        if refusal.not_found:
            return None
        raise
    text = _decode(blob)
    if text is None:
        raise Unreadable(f"GitHub did not answer {path} as a whole file")
    return text


def scripted_surfaces(release: dict) -> dict:
    """The surfaces that name a deploy `script`, by name."""
    surfaces = release.get("surfaces") if isinstance(release, dict) else None
    if not isinstance(surfaces, dict):
        return {}
    return {name: s for name, s in surfaces.items()
            if isinstance(s, dict) and isinstance(s.get("script"), str)
            and s["script"].strip()}


def declares_infra(surface: dict) -> bool:
    infra = surface.get("infra")
    return (isinstance(infra, dict) and isinstance(infra.get("script"), str)
            and bool(infra["script"].strip()))


def stub_calls_the_rule(text: str) -> bool:
    """True when a job in the stub `uses:` the shared workflow, at any ref."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return False
    jobs = doc.get("jobs") if isinstance(doc, dict) else None
    if not isinstance(jobs, dict):
        return False
    return any(isinstance(job, dict)
               and str(job.get("uses") or "").startswith(f"{CALLEE}@")
               for job in jobs.values())


def _own_copy(api, repo: str, branch: str) -> str | None:
    """The path of a file named `RULE_FILE` in the tree, or None."""
    answer = api(tree_path(repo, branch)) or {}
    if answer.get("truncated") is not False or not isinstance(answer.get("tree"), list):
        raise Unreadable("GitHub answered the file tree in part, so a copy "
                         f"of {RULE_FILE} could not be ruled out")
    for entry in answer["tree"]:
        if not isinstance(entry, dict) or entry.get("type") != "blob":
            continue
        path = str(entry.get("path") or "")
        if path.rsplit("/", 1)[-1] == RULE_FILE:
            return path
    return None


def read_repo(api, slug: str, repo: str, not_yet: dict) -> tuple:
    """One roster repo's finding, or None when it runs no scripted surface,
    and whether GitHub refused a read of it for the hourly budget."""
    try:
        return _read_repo(api, slug, repo, not_yet), False
    except Unreadable as refusal:
        return Finding(slug, CANNOT_READ, _why(refusal)), refusal.throttled


def _read_repo(api, slug: str, repo: str, not_yet: dict) -> Finding | None:
    """`read_repo`, letting any refused read through as `Unreadable`."""
    answer = api(f"repos/{repo}") or {}
    branch = str(answer.get("default_branch") or "")
    if not branch:
        return Finding(slug, CANNOT_READ, f"GitHub named no default branch for {repo}")
    text = _file(api, repo, RELEASE, branch)
    if text is None:
        return None
    try:
        release = json.loads(text)
    except ValueError:
        return Finding(slug, CANNOT_READ, f"{RELEASE} is not valid JSON")
    scripted = scripted_surfaces(release)
    if not scripted:
        return None
    missing = []
    stub = _file(api, repo, STUB, branch)
    if stub is None:
        missing.append(f"no {STUB} stub")
    elif not stub_calls_the_rule(stub):
        missing.append(f"{STUB} does not call {CALLEE}")
    bare = [name for name, s in scripted.items() if not declares_infra(s)]
    if bare:
        names = ", ".join(f"`{n}`" for n in bare)
        missing.append(f"scripted surface(s) {names} declare no `infra`")
    if not missing:
        return Finding(slug, READS)
    copy = _own_copy(api, repo, branch)
    if copy is not None:
        return Finding(slug, OWN_COPY, copy)
    if slug in not_yet:
        return Finding(slug, NOT_YET, not_yet[slug])
    return Finding(slug, NOT_ADOPTED, "; ".join(missing))


# ── the alert ────────────────────────────────────────────────────────────── #


def _title(finding: Finding) -> str:
    return (f"Release-train repo does not read the shared stop rule — "
            f"{finding.slug}")


def _body(finding: Finding, repo: str) -> str:
    run_url = os.environ.get("RUN_URL", "")
    if schema_admits_infra():
        take_up = (f"To take it up, add the {STUB} stub calling "
                   f"{CALLEE}@stable and an `infra` declaration on every "
                   "release surface that names a script.")
    else:
        take_up = ("It cannot take the rule up yet: the release train's "
                   "schema check refuses an `infra` field on a surface, and "
                   "the train refuses to run on a file it calls malformed, "
                   f"so do not add one until {SCHEMA_CARD} has merged.")
    lines = [
        f"{repo} runs a release train but does not read the one "
        f"infrastructure stop rule: {finding.state} — {finding.detail}.",
        "",
        f"{take_up} To leave it off on purpose, name it with its reason in "
        f"bureau-pipeline's {DATA_NAME}.",
    ]
    if run_url:
        lines += ["", f"Watch run: {run_url}"]
    return "\n".join(lines)


def _tell(notices, finding: Finding, repo: str) -> str | None:
    """Raise or resolve the repo's alert; never raises itself, and returns
    what went wrong when the client did."""
    key = notice_key(finding.slug)
    try:
        if finding.state in RAISING:
            notices.raise_notice(key, severity=SEVERITY, title=_title(finding),
                                 body=_body(finding, repo), fallback=None)
        elif finding.state in RESOLVING:
            notices.resolve_notice(key)
    except Exception as e:  # noqa: BLE001 — an alert never fails the check
        return (f"infra-rule-fleet alert for {finding.slug} not sent — "
                f"{type(e).__name__}: {e}")
    return None


# ── the run ──────────────────────────────────────────────────────────────── #


def run(*, owner: str, roster: dict, not_yet: dict, api, token: str,
        notices, data_error: str | None = None) -> list:
    """Print and return the lines for `owner`'s repos in `roster`."""
    out: list = []

    def say(line: str) -> None:
        print(line, flush=True)
        out.append(line)

    throttled = False
    for slug, repo in sorted(roster.items()):
        if repo.split("/")[0] != owner:
            continue
        if not token:
            say(Finding(slug, CANNOT_READ, f"no token for {owner}").line())
            continue
        if data_error is not None:
            say(Finding(slug, CANNOT_READ,
                        f"{DATA_NAME} is unreadable: {data_error}").line())
            continue
        if throttled:
            say(Finding(slug, CANNOT_READ, NOT_ASKED).line())
            continue
        finding, throttled = read_repo(api, slug, repo, not_yet)
        if finding is None:
            continue
        say(finding.line())
        # One tagged line per repo: a send that failed is said on stderr.
        problem = _tell(notices, finding, repo)
        if problem:
            print(problem, file=sys.stderr, flush=True)
    return out


def _cmd_check(args, api=None, notices=None) -> int:
    roster = fleet_roster(args.map or None, args.owner)
    data_error = None
    not_yet: dict = {}
    try:
        full_map = fleet_roster(args.map or None)
        not_yet = load_not_yet(Path(args.data) if args.data else DATA, full_map)
    except (OSError, ValueError) as e:
        data_error = " ".join(str(e).split())[:200]
    if notices is None:
        import pipeline_notice  # noqa: PLC0415 — only a live run sends
        notices = pipeline_notice
    if api is None:
        api = functools.partial(_gh_api, budget=RetryBudget())
    run(owner=args.owner, roster=roster, not_yet=not_yet, api=api,
        token=os.environ.get("GH_TOKEN", "").strip(), notices=notices,
        data_error=data_error)
    # A finding is a reading, never a failure (nightly_watch's rule).
    return 0


def _cmd_prune(args) -> int:
    path = Path(args.data) if args.data else DATA
    try:
        repo_map = fleet_roster(args.map or None)
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"cannot prune: {e}", file=sys.stderr)
        return 1
    if not isinstance(doc, dict) or not isinstance(doc.get("not_yet"), dict):
        print(f"cannot prune: {path} is not an object with a `not_yet` object",
              file=sys.stderr)
        return 1
    pruned = prune(doc, repo_map)
    gone = [slug for slug in doc["not_yet"] if slug not in pruned["not_yet"]]
    if not gone:
        print(PRUNED_NONE)
        return 0
    path.write_text(json.dumps(pruned, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    for slug in gone:
        print(pruned_line(slug))
    return 0


def main(argv: list | None = None, *, api=None, notices=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="read one owner's train repos")
    check.add_argument("--owner", required=True,
                       help="read only this owner's repos — an App "
                            "installation token is scoped to one installation")
    check.add_argument("--map", default="", help="the roster; the fleet map by default")
    check.add_argument("--data", default="",
                       help=f"the exceptions; {DATA_NAME} by default")
    drop = sub.add_parser("prune", help="take out every entry whose slug "
                                         "the map no longer holds")
    drop.add_argument("--map", default="", help="the roster; the fleet map by default")
    drop.add_argument("--data", default="",
                      help=f"the exceptions, rewritten in place; {DATA_NAME} by default")
    args = parser.parse_args(argv)
    if args.command == "prune":
        return _cmd_prune(args)
    return _cmd_check(args, api=api, notices=notices)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
