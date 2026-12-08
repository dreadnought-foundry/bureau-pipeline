#!/usr/bin/env python3
"""Three planning numbers over a window, read off the record (DRE-9681).

Epic DRE-9620 shortens the planner's instructions and is judged on three
numbers before and after the change: how often each plan critic sends a plan
back, how often a planned epic's child cards needed a fix round, and what
planning cost per epic. Nothing read them before this. `plan_critic.py rate`
reads one epic's thread at a time, and nothing read fix rounds or planning
cost at all. The epic's PROOF runs `count` twice, over a window before the
change and one after it, and records both lines side by side.
`docs/planning-census.md` is the runbook.

WHAT IS READ, AND WHERE.

* Critic rounds. Every round posts a marker on the epic, opening
  `plan_critic.MARKER_PREFIX` and parsed by `plan_critic.parse_markers`, so a
  marker quoted inside a longer comment is not a round. Only stage
  `plan_critic.STAGE_PRE` (the first critic) and `plan_critic.STAGE_POST`
  (the second) are counted. `plan_critic.STAGE_ONE_OFF` is not a plan.
* Planned epics. An epic was planned in the window when a cycle line,
  `plan_critic.cycle_marker`, alone in its comment, was created on it in the
  window.
* Fix rounds. A child's build pull request is the newest merged one whose
  head branch opens `agent/<child id>-`, in the repo `config/repo-map.json`
  maps the child's `repo:` label to. It had a fix round when one of its
  comments carries `fix_handoff.ATTRIBUTION_TAG`. PROOF children (the title
  opens `proof_and_demo.PROOF_PREFIX`) and `no-code` children have no build
  pull request and are left out.
* Planning cost. Each reachable repo's `Agent Plan` runs created in the
  window are listed, each run's job names read, and the log read only for a
  run whose job (`dedupe_dispatch.PLAN_JOB_MARKER` and the card id) names a
  planned epic. The log prints each model call's result envelope, with its
  `"total_cost_usd": <number>`. A call is counted once, by its envelope's
  duration, turns and cost: the real run 47602810196 prints two lines, which
  are two calls (the first critic's and the planner's), and an envelope
  printed twice is still one call. Cost is in dollars; no token count is
  printed.
* Planner models. The `🧠 ` + `model_fallback.MARKER_PREFIX` receipts saying
  `model_fallback.PLANNER_ROLE` + ` agent starting`, kept on the planned
  epics. Every role in the fleet posts such a receipt, so both filters go to
  Linear, never the prefix alone.

LINEAR IS READ IN EXACTLY TWO FUNCTIONS, `read_comments` and
`read_children`, the two `kept` rows DRE-9688 put in
`config/linear-direct-reads.json`. Neither makes one request per epic: a
comment read is one filtered, paginated query, and the children are one
paginated query for every planned epic at once, so the request count does not
grow with the number of epics.

NOTHING UNREAD IS A ZERO. A repo `gh` cannot list, a run whose job names or
log it cannot read, and a child whose pull requests it cannot read or whose
slug is not in the map are each named on stderr. A child is `unresolved`; a
run that may be a plan run and is not costed is counted in `plan runs` and
not in `costed`. A rate with nothing to divide is `none`, never `0`.

One line on stdout, on every run whose Linear reads succeed:

    planning-census: window <since>..<until> · epics planned <n> · …

A failed Linear read prints no line and exits 1.

CLI:

    python3 scripts/planning_census.py count --since <ISO time> --until <ISO time>
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 — fixed-arg gh calls, shell=False
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_pr  # noqa: E402
import classifier_cost  # noqa: E402
import dedupe_dispatch  # noqa: E402
import fix_handoff  # noqa: E402
import linear_ops  # noqa: E402
import model_fallback  # noqa: E402
import plan_critic  # noqa: E402
import proof_and_demo  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

#: Opens the summary line. Declared in `config/proof-reach.json` against this
#: constant, and that file's check holds the declaration to it.
TAG = "planning-census:"

#: Comments a page, sent to Linear as `first`.
PAGE_SIZE = 100

#: The repos a child's `repo:` label and the plan runs are read in.
REPO_MAP = ROOT / "config" / "repo-map.json"

#: The plan stub's workflow name, the same in every repo of the fleet.
PLAN_WORKFLOW = "Agent Plan"
RUN_LIMIT = "1000"
PR_LIMIT = "30"
GH_TIMEOUT = 300

#: What the planner's receipt opens with, and what it says.
RECEIPT_OPENER = "🧠 " + model_fallback.MARKER_PREFIX
PLANNER_SAYS = f"{model_fallback.PLANNER_ROLE} agent starting"
_PLANNER_RECEIPT = re.compile(
    "^" + re.escape(RECEIPT_OPENER) + r" (\S+) — " + re.escape(PLANNER_SAYS))

_PLAN_JOB = re.compile(re.escape(dedupe_dispatch.PLAN_JOB_MARKER) + r"\s*(\S+)\s*$")

_RESULT = re.compile(r'"type":\s*"result"')
_DURATION = re.compile(r'"duration_ms":\s*(\d+)')
_TURNS = re.compile(r'"num_turns":\s*(\d+)')
_COST = re.compile(r'"total_cost_usd":\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)')

COMMENTS_QUERY = """query($since: DateTimeOrDuration!, $until: DateTimeOrDuration!,
                          $body: StringComparator!, $first: Int!, $after: String) {
  comments(first: $first, after: $after,
           filter: {createdAt: {gte: $since, lt: $until}, body: $body}) {
    nodes { body createdAt issue { id identifier } }
    pageInfo { hasNextPage endCursor } } }"""

CHILDREN_QUERY = """query($ids: [ID!], $first: Int!, $after: String) {
  issues(first: $first, after: $after, filter: {parent: {id: {in: $ids}}}) {
    nodes { identifier title parent { id identifier } labels { nodes { name } } }
    pageInfo { hasNextPage endCursor } } }"""

#: Requests sent this run, by service. `count` resets it.
REQUESTS = {"linear": 0, "github": 0}


# ── Linear: the two read sites ───────────────────────────────────────────────


def read_comments(prefix: str, since: str, until: str, contains: str | None = None) -> list[dict]:
    """Every comment created in `[since, until)` whose body opens `prefix`
    and, when `contains` is given, also contains it — both on Linear's one
    `body` comparator, so Linear returns only what matches both. One query,
    `PAGE_SIZE` comments a page, followed to the last page. Each node is
    `{body, createdAt, issue: {id, identifier}}`."""
    body = {"startsWith": prefix}
    if contains is not None:
        body["contains"] = contains
    nodes: list[dict] = []
    after = None
    seen: set[str] = set()
    while True:
        REQUESTS["linear"] += 1
        page = linear_ops.gql(COMMENTS_QUERY, {"since": since, "until": until, "body": body,
                                               "first": PAGE_SIZE, "after": after})["comments"]
        nodes.extend(page.get("nodes") or [])
        info = page.get("pageInfo") or {}
        after = info.get("endCursor")
        if not info.get("hasNextPage") or not after or after in seen:
            return nodes
        seen.add(after)


def read_children(epic_ids: list[str]) -> list[dict]:
    """Every child of the epics whose Linear ids are `epic_ids`, in one
    paginated query for all of them, never one per epic. Each node is
    `{identifier, title, parent: {id, identifier}, labels: {nodes: [{name}]}}`."""
    if not epic_ids:
        return []
    nodes: list[dict] = []
    after = None
    seen: set[str] = set()
    while True:
        REQUESTS["linear"] += 1
        page = linear_ops.gql(CHILDREN_QUERY, {"ids": list(epic_ids), "first": PAGE_SIZE,
                                               "after": after})["issues"]
        nodes.extend(page.get("nodes") or [])
        info = page.get("pageInfo") or {}
        after = info.get("endCursor")
        if not info.get("hasNextPage") or not after or after in seen:
            return nodes
        seen.add(after)


# ── what the comments say ────────────────────────────────────────────────────


def _within(node: dict, since: datetime, until: datetime) -> bool:
    created = classifier_cost._moment((node or {}).get("createdAt"))
    return created is not None and since <= created < until


def _on(node: dict) -> dict:
    return (node or {}).get("issue") or {}


def critic_rounds(nodes: list[dict]) -> dict:
    """`{stage: (rounds, send_backs)}` for the two plan critics."""
    rows = plan_critic.parse_markers([(n or {}).get("body") or "" for n in nodes])
    out = {}
    for stage in (plan_critic.STAGE_PRE, plan_critic.STAGE_POST):
        mine = [r for r in rows if r["stage"] == stage]
        out[stage] = (len(mine), sum(1 for r in mine if r["result"] == plan_critic.SEND_BACK))
    return out


def planned_epics(nodes: list[dict]) -> dict[str, str]:
    """`{identifier: Linear id}` of every epic a cycle line, alone in its
    comment, was created on."""
    out: dict[str, str] = {}
    for node in nodes:
        issue = _on(node)
        if not issue.get("identifier"):
            continue
        if plan_critic._sole_record(plan_critic._CYCLE, (node or {}).get("body") or ""):
            out.setdefault(issue["identifier"], issue.get("id") or "")
    return out


def read_models(since: str, until: str, planned) -> list[str]:
    """The models the planner's receipts on the `planned` epics name, sorted."""
    nodes = read_comments(RECEIPT_OPENER, since, until, contains=PLANNER_SAYS)
    models = set()
    for node in nodes:
        if _on(node).get("identifier") not in planned:
            continue
        found = _PLANNER_RECEIPT.match(((node or {}).get("body") or "").strip())
        if found:
            models.add(found.group(1))
    return sorted(models)


# ── GitHub, through `gh` ─────────────────────────────────────────────────────


def _gh(args: list[str]) -> tuple[bool, str, str]:
    """One `gh` call, counted: `(ok, stdout, why)`. Anything but exit 0 is
    not ok, and is never read as an empty answer."""
    REQUESTS["github"] += 1
    try:
        done = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
            ["gh", *args], capture_output=True, text=True, check=False, timeout=GH_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, "", str(exc)
    if done.returncode != 0:
        return False, done.stdout, (done.stderr or "").strip()[:300] or f"exit {done.returncode}"
    return True, done.stdout, ""


def _gh_json(args: list[str]):
    ok, out, why = _gh(args)
    if not ok:
        return None, why
    try:
        return json.loads(out or "null"), ""
    except ValueError as exc:
        return None, f"unreadable JSON: {exc}"


def _note(text: str) -> None:
    print(f"planning_census: {text}", file=sys.stderr)


def log_calls(text: str) -> list[tuple[int | None, int | None, float]]:
    """The model calls a run's log prints, each once: `(duration_ms,
    num_turns, total_cost_usd)` read off one result envelope. The same call
    printed twice is the same three numbers, and is one call."""
    calls: list[tuple[int | None, int | None, float]] = []
    duration = turns = None
    for line in (text or "").splitlines():
        if _RESULT.search(line):
            duration = turns = None
        if found := _DURATION.search(line):
            duration = int(found.group(1))
        if found := _TURNS.search(line):
            turns = int(found.group(1))
        if found := _COST.search(line):
            call = (duration, turns, float(found.group(1)))
            if call not in calls:
                calls.append(call)
    return calls


def log_cost(text: str) -> float | None:
    """The dollars a run's log prints, each call once, or None when it prints
    no cost."""
    calls = log_calls(text)
    return sum(cost for _, _, cost in calls) if calls else None


def plan_costs(repos: dict[str, str], planned, since_text: str, until_text: str,
               since: datetime, until: datetime) -> tuple[int, int, dict[str, float]]:
    """`(plan runs, costed, {epic: dollars})` over every repo's `Agent Plan`
    runs created in the window that name a planned epic. A run whose job
    names cannot be read may be one, and is counted, uncosted."""
    runs = costed = 0
    cost: dict[str, float] = {}
    for repo in sorted(set(repos.values())):
        listed, why = _gh_json(["run", "list", "--repo", repo, "--workflow", PLAN_WORKFLOW,
                                "--created", f"{since_text}..{until_text}", "--limit", RUN_LIMIT,
                                "--json", "databaseId,createdAt"])
        if not isinstance(listed, list):
            _note(f"repo {repo} unresolved — its {PLAN_WORKFLOW} runs could not be listed: "
                  f"{why or 'not a list'}")
            continue
        for run in listed:
            if not _within(run, since, until):
                continue
            rid = str((run or {}).get("databaseId") or "")
            view, why = _gh_json(["run", "view", rid, "--repo", repo, "--json", "jobs"])
            if not isinstance(view, dict):
                runs += 1
                _note(f"run {rid} in {repo} uncosted — its job names could not be read: "
                      f"{why or 'not an object'}")
                continue
            epics = {m.group(1) for job in view.get("jobs") or []
                     if (m := _PLAN_JOB.search((job or {}).get("name") or ""))}
            epic = next((e for e in sorted(epics) if e in planned), None)
            if epic is None:
                continue
            runs += 1
            ok, text, why = _gh(["run", "view", rid, "--repo", repo, "--log"])
            dollars = log_cost(text) if ok else None
            if dollars is None:
                _note(f"run {rid} in {repo} ({epic}) uncosted — "
                      + (f"its log could not be read: {why}" if not ok else "its log prints no cost"))
                continue
            costed += 1
            cost[epic] = cost.get(epic, 0.0) + dollars
    return runs, costed, cost


def _labels(child: dict) -> list[str]:
    return [(n or {}).get("name") or "" for n in ((child.get("labels") or {}).get("nodes") or [])]


def child_rounds(children: list[dict], repos: dict[str, str]) -> dict:
    """`{merged, fixed, not_merged, unresolved}` over the children that have a
    build pull request."""
    out = {"merged": 0, "fixed": 0, "not_merged": 0, "unresolved": 0}
    for child in children:
        ident = child.get("identifier") or ""
        labels = _labels(child)
        if (child.get("title") or "").startswith(proof_and_demo.PROOF_PREFIX):
            continue
        if linear_ops.NO_CODE_LABEL in labels:
            continue
        slugs = [label[len(plan_critic._REPO_LABEL):].strip() for label in labels
                 if label.startswith(plan_critic._REPO_LABEL)]
        repo = next((repos[s] for s in slugs if s in repos), None)
        if repo is None:
            out["unresolved"] += 1
            _note(f"child {ident} unresolved — no repo label in the repo map "
                  f"({', '.join(slugs) or 'none'})")
            continue
        prs, why = _gh_json(["pr", "list", "--repo", repo, "--state", "merged",
                             "--search", f"head:agent/{ident}", "--limit", PR_LIMIT,
                             "--json", "number,headRefName,mergedAt,comments"])
        if not isinstance(prs, list):
            out["unresolved"] += 1
            _note(f"child {ident} unresolved — its pull requests in {repo} could not be read: "
                  f"{why or 'not a list'}")
            continue
        builds = [pr for pr in prs if (pr or {}).get("mergedAt")
                  and ((pr or {}).get("headRefName") or "").startswith(f"agent/{ident}-")]
        build = card_pr.newest(builds)
        if build is None:
            out["not_merged"] += 1
            continue
        out["merged"] += 1
        if any(fix_handoff.ATTRIBUTION_TAG in ((c or {}).get("body") or "")
               for c in build.get("comments") or []):
            out["fixed"] += 1
    return out


# ── the line ─────────────────────────────────────────────────────────────────


def rate_text(part: int, whole: int) -> str:
    """Three places, or `none` when there is nothing to divide."""
    return f"{part / whole:.3f}" if whole else "none"


def summary_line(window: str, planned: int, critics: dict, children: dict, runs: int,
                 costed: int, cost: dict[str, float], models: list[str]) -> str:
    pre_rounds, pre_backs = critics[plan_critic.STAGE_PRE]
    post_rounds, post_backs = critics[plan_critic.STAGE_POST]
    per_epic = f"{sum(cost.values()) / len(cost):.2f}" if cost else "?"
    return (f"{TAG} window {window} · epics planned {planned}"
            f" · first critic rounds {pre_rounds} send-backs {pre_backs}"
            f" rate {rate_text(pre_backs, pre_rounds)}"
            f" · second critic rounds {post_rounds} send-backs {post_backs}"
            f" rate {rate_text(post_backs, post_rounds)}"
            f" · child build PRs merged {children['merged']} with a fix round {children['fixed']}"
            f" rate {rate_text(children['fixed'], children['merged'])}"
            f" · children not merged {children['not_merged']}"
            f" · children unresolved {children['unresolved']}"
            f" · plan runs {runs} costed {costed}"
            f" · cost per planned epic ${per_epic}"
            f" · planner models {','.join(models) or 'none'}"
            f" · linear requests {REQUESTS['linear']} · github requests {REQUESTS['github']}")


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def count(since: datetime, until: datetime) -> str:
    """Read the window and return the summary line. Raises on a failed Linear
    read; a failed `gh` call is named on stderr and never raises."""
    REQUESTS.update(linear=0, github=0)
    since_text, until_text = _utc(since), _utc(until)
    rounds = [n for n in read_comments(plan_critic.MARKER_PREFIX, since_text, until_text)
              if _within(n, since, until)]
    cycles = [n for n in read_comments(plan_critic.CYCLE_PREFIX, since_text, until_text)
              if _within(n, since, until)]
    planned = planned_epics(cycles)
    children = [c for c in read_children([i for i in planned.values() if i])
                if ((c or {}).get("parent") or {}).get("identifier") in planned]
    models = read_models(since_text, until_text, planned)
    repos = json.loads(Path(REPO_MAP).read_text(encoding="utf-8"))
    kids = child_rounds(children, repos)
    runs, costed, cost = plan_costs(repos, planned, since_text, until_text, since, until)
    return summary_line(f"{since_text}..{until_text}", len(planned), critic_rounds(rounds), kids,
                        runs, costed, cost, models)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("count", help="print the window's summary line")
    run.add_argument("--since", required=True, help="ISO-8601, inclusive")
    run.add_argument("--until", required=True, help="ISO-8601, exclusive")
    args = parser.parse_args(argv)
    since, until = classifier_cost._moment(args.since), classifier_cost._moment(args.until)
    if since is None or until is None:
        parser.error("--since and --until must be ISO-8601 instants")
    if until <= since:
        parser.error("--until must be later than --since")
    try:
        line = count(since, until)
    except Exception as exc:  # noqa: BLE001 — a failed Linear read prints no line
        # A `gh` failure never reaches here: it is named and counted. What does
        # is a Linear read, or a repo map that cannot be read.
        print(f"planning_census: a read failed, so no line: {exc}", file=sys.stderr)
        return 1
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
