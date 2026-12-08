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
* Who wrote it. A round, a cycle line or a model receipt counts only when
  this process's own Linear user wrote it: the comment's `user { id }` is the
  key's `linear_ops.viewer_id`, the half of the credential
  `plan_critic.trusted_bodies` holds. A stray marker, even one copied from
  `standards/plan-critic.md`, moves no number. The author rides on the
  comment query already sent, and the viewer is one request a run. A viewer
  Linear does not name prints no line and exits 1, and the comments left out
  are counted on stderr, so a run under another key is never silent zeros.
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
  printed. A restarted run spent in every attempt, and `gh run view --log`
  reads only the latest, so a run on attempt n reads attempts 1 to n-1 with
  `--attempt` as well and sums every call across them. A run with any attempt
  unread is uncosted, never costed at its latest attempt alone.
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

NOTHING UNREAD IS A ZERO. A repo `gh` cannot list, a run list that reaches
`RUN_LIMIT`, a run whose job names, any attempt's log, or card it cannot
read, and a child whose pull requests it cannot read or whose slug is not in
the map are each named on stderr. A child is `unresolved`; a run that may be
a plan run and is not costed is counted in `plan runs` and not in `costed`. A
rate with nothing to divide is `none`, never `0`.

One line on stdout, on every run whose Linear reads succeed:

    planning-census: window <since>..<until> · epics planned <n> · …

A failed Linear read prints no line and exits 1.

`--by-arm` (DRE-9858) prints, after that line, one `ARM_TAG` line per
planner-sweep arm (`scripts/planner_sweep.py`, DRE-9856): an epic's arm is
read off the `planner_sweep.TAG` line its planner receipts carry, and its cost
off the `COST_OPENER` receipts the plan run posts (DRE-9857), in one more
comment read. It names off-model epics (`OFF_MODEL_TAG`), epics on two arms
(`MIXED_TAG`) and cards spending on the declared model outside the window's
planned epics (`EDGE_TAG`) on stderr. It makes no `gh` call of its own, and
the summary line is printed exactly as without it. The runbook's
"`--by-arm`" section says where each field is read from.

CLI:

    python3 scripts/planning_census.py count --since <ISO time> --until <ISO time> [--by-arm]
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
import planner_sweep  # noqa: E402
import proof_and_demo  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

#: Opens the summary line. Declared in `config/proof-reach.json` against this
#: constant, and that file's check holds the declaration to it.
TAG = "planning-census:"

#: The `--by-arm` lines (DRE-9858): one line on stdout per planner-sweep arm,
#: and three kinds of line on stderr. Each is declared in
#: `config/proof-reach.json` against its constant.
ARM_TAG = "planner-sweep-census:"
OFF_MODEL_TAG = "planner-sweep-off-model:"
MIXED_TAG = "planner-sweep-mixed:"
EDGE_TAG = "planner-sweep-edge:"

#: The arms, in the order their lines print, then the epics on no arm.
ARMS = (planner_sweep.HELD, "low", "medium", "high", "xhigh", "max")
UNSWEPT = "unswept"

#: What the plan run's cost receipt opens with (DRE-9857). Written here, not
#: imported: `scripts/planner_cost.py`, which posts it, holds it as `OPENER`.
COST_OPENER = "💵 planner-cost:"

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

#: The planner sweep's line on a receipt, `planner_sweep.line`'s seven fields.
_SWEEP_LINE = re.compile(
    re.escape(planner_sweep.TAG) + r" epic=(?P<epic>\S+) arm=(?P<arm>" + "|".join(ARMS)
    + r") sweep_model=(?P<sweep_model>\S+) model=(?P<model>\S+) level=(?P<level>\S+)"
    r" walk=(?P<walk>\S+) window=open(?!\S)")
#: The selection note's phrase on a swept receipt, naming the ladder's model.
_LADDER = re.compile(r"the ladder's own choice was (\S+)")
_FIELD = re.compile(r"(?<!\S)([a-z_]+)=(\S+)")

_PLAN_JOB = re.compile(re.escape(dedupe_dispatch.PLAN_JOB_MARKER) + r"\s*(\S+)\s*$")

_RESULT = re.compile(r'"type":\s*"result"')
_DURATION = re.compile(r'"duration_ms":\s*(\d+)')
_TURNS = re.compile(r'"num_turns":\s*(\d+)')
_COST = re.compile(r'"total_cost_usd":\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)')

COMMENTS_QUERY = """query($since: DateTimeOrDuration!, $until: DateTimeOrDuration!,
                          $body: StringComparator!, $first: Int!, $after: String) {
  comments(first: $first, after: $after,
           filter: {createdAt: {gte: $since, lt: $until}, body: $body}) {
    nodes { body createdAt user { id } issue { id identifier } }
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
    `{body, createdAt, user: {id}, issue: {id, identifier}}`."""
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


def _by_me(node: dict, me: str | None) -> bool:
    """The comment was written by `me`, this key's Linear user. An unknown
    viewer or an authorless comment (an integration's) vouches for nobody."""
    return bool(me) and ((node or {}).get("user") or {}).get("id") == me


def _mine(nodes: list[dict], me: str | None, what: str) -> list[dict]:
    """The `nodes` `me` wrote. Any other is left out, and how many is named on
    stderr, so a run under a key that wrote none of them is never silent."""
    kept = [n for n in nodes if _by_me(n, me)]
    if len(kept) < len(nodes):
        _note(f"{len(nodes) - len(kept)} {what} comment(s) left out — "
              f"not written by this key's Linear user")
    return kept


def critic_rounds(nodes: list[dict], me: str | None) -> dict:
    """`{stage: (rounds, send_backs)}` for the two plan critics, over the
    rounds `me` wrote: `plan_critic.parse_markers` is handed records carrying
    `authored_by_pipeline`, never bare strings it would take on trust."""
    rows = plan_critic.parse_markers(
        [{"body": (n or {}).get("body") or "", "authored_by_pipeline": _by_me(n, me)}
         for n in nodes])
    out = {}
    for stage in (plan_critic.STAGE_PRE, plan_critic.STAGE_POST):
        mine = [r for r in rows if r["stage"] == stage]
        out[stage] = (len(mine), sum(1 for r in mine if r["result"] == plan_critic.SEND_BACK))
    return out


def planned_epics(nodes: list[dict], me: str | None) -> dict[str, str]:
    """`{identifier: Linear id}` of every epic a cycle line `me` wrote, alone
    in its comment, was created on."""
    out: dict[str, str] = {}
    for node in nodes:
        issue = _on(node)
        if not issue.get("identifier") or not _by_me(node, me):
            continue
        if plan_critic._sole_record(plan_critic._CYCLE, (node or {}).get("body") or ""):
            out.setdefault(issue["identifier"], issue.get("id") or "")
    return out


def read_receipts(since: str, until: str, me: str | None) -> list[dict]:
    """The planner's model receipts `me` wrote in the window, in one read
    filtered on both the opener and what the planner's receipt says."""
    return _mine(read_comments(RECEIPT_OPENER, since, until, contains=PLANNER_SAYS),
                 me, "model receipt")


def read_models(since: str, until: str, planned, me: str | None) -> list[str]:
    """The models the planner's receipts `me` wrote on the `planned` epics
    name, sorted."""
    return receipt_models(read_receipts(since, until, me), planned)


def receipt_models(nodes: list[dict], planned) -> list[str]:
    """The models the receipts `nodes` on the `planned` epics name, sorted."""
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


def _attempt(view: dict) -> int:
    """The run's latest attempt, 1 when `gh` names none it can be read as."""
    try:
        return max(int(view.get("attempt") or 1), 1)
    except (TypeError, ValueError):
        return 1


def run_cost(rid: str, repo: str, attempts: int) -> tuple[float | None, str]:
    """`(dollars, why)` over every attempt of one run: `--attempt k` for each
    earlier attempt, then the latest, every call counted once across them.
    None, with why, when any attempt's log cannot be read or none prints a
    cost — a run read in part is not costed at that part."""
    texts = []
    for k in range(1, attempts + 1):
        which = [] if k == attempts else ["--attempt", str(k)]
        ok, text, why = _gh(["run", "view", rid, "--repo", repo, *which, "--log"])
        if not ok:
            part = f"attempt {k} of {attempts}" if attempts > 1 else "its log"
            return None, f"{part} could not be read: {why}"
        texts.append(text)
    dollars = log_cost("\n".join(texts))
    if dollars is None:
        return None, "its log prints no cost" if attempts == 1 else \
            f"none of its {attempts} attempts' logs prints a cost"
    return dollars, ""


def plan_costs(repos: dict[str, str], planned, since_text: str, until_text: str,
               since: datetime, until: datetime) -> tuple[int, int, dict[str, float]]:
    """`(plan runs, costed, {epic: dollars})` over every repo's `Agent Plan`
    runs created in the window that name a planned epic. A run whose job
    names cannot be read, or whose jobs name no card (a canceled run has
    none), may be one, and is counted, uncosted."""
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
        if len(listed) >= int(RUN_LIMIT):
            _note(f"repo {repo} may be partly read — its {PLAN_WORKFLOW} run list reached the "
                  f"limit of {RUN_LIMIT}, so runs past it are not in the line; use a shorter window")
        for run in listed:
            if not _within(run, since, until):
                continue
            rid = str((run or {}).get("databaseId") or "")
            view, why = _gh_json(["run", "view", rid, "--repo", repo, "--json", "jobs,attempt"])
            if not isinstance(view, dict):
                runs += 1
                _note(f"run {rid} in {repo} uncosted — its job names could not be read: "
                      f"{why or 'not an object'}")
                continue
            epics = {m.group(1) for job in view.get("jobs") or []
                     if (m := _PLAN_JOB.search((job or {}).get("name") or ""))}
            if not epics:
                runs += 1
                _note(f"run {rid} in {repo} uncosted — its jobs name no card, so whose plan it "
                      f"was cannot be told")
                continue
            epic = next((e for e in sorted(epics) if e in planned), None)
            if epic is None:
                continue
            runs += 1
            attempts = _attempt(view)
            dollars, why = run_cost(rid, repo, attempts)
            if dollars is None:
                _note(f"run {rid} in {repo} ({epic}) uncosted — {why}")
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
    # The denominator is the epics with a costed run, and it is printed beside
    # the figure: two windows with different coverage never share a label.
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
            f" · costed epics {len(cost)} · cost per planned epic ${per_epic}"
            f" · planner models {','.join(models) or 'none'}"
            f" · linear requests {REQUESTS['linear']} · github requests {REQUESTS['github']}")


# ── `--by-arm`: the planner sweep's arms (DRE-9858) ──────────────────────────


def _epic_key(ident: str):
    found = re.match(r"^([A-Za-z]+)-(\d+)$", ident or "")
    return (found.group(1), int(found.group(2))) if found else (ident or "", 0)


def _arm_key(arm: str) -> int:
    return ARMS.index(arm) if arm in ARMS else len(ARMS)


def _list(text: str | None) -> list[str]:
    """A receipt's comma list; `none` and an empty value are no models."""
    if not text or text == "none":
        return []
    return [part for part in text.split(",") if part]


def sweep_reading(body: str) -> dict | None:
    """What one planner receipt says about the sweep: `{arm, sweep_model,
    model, level, walk, ladder}`, or None when it carries no `window=open`
    line. `ladder` is the model the ladder itself chose: the chosen model on a
    `held` receipt, the one after `the ladder's own choice was` on any other —
    and the chosen model when no such phrase is there (a level arm whose
    declared model was passed over runs the ladder's own choice)."""
    found = _SWEEP_LINE.search(body or "")
    if not found:
        return None
    out = found.groupdict()
    ladder = out["model"]
    if out["arm"] != planner_sweep.HELD and (said := _LADDER.search(body or "")):
        ladder = said.group(1).rstrip(".,;:")
    out["ladder"] = ladder
    return out


def cost_reading(body: str) -> dict | None:
    """One `COST_OPENER` receipt's fields: `{models, answered, input, output,
    planner, critics, unread}`, or None when the body does not open it. A
    number it does not carry, or cannot be read as one, is None."""
    text = (body or "").strip()
    if not text.startswith(COST_OPENER):
        return None
    fields = dict(_FIELD.findall(text.splitlines()[0]))

    def number(key, kind):
        try:
            return kind(fields[key])
        except (KeyError, ValueError):
            return None

    return {"models": _list(fields.get("planner_models")),
            "answered": _list(fields.get("planner_answered")),
            "input": number("planner_input_tokens", int),
            "output": number("planner_output_tokens", int),
            "planner": number("planner_cost_usd", float),
            "critics": number("critics_cost_usd", float),
            "unread": number("unread", int)}


def _readable(cost: dict) -> bool:
    return (cost["unread"] == 0 and None not in
            (cost["input"], cost["output"], cost["planner"], cost["critics"]))


def declared_model() -> str | None:
    """The model bureau-pipeline's own `config/planner-sweep.json` declares,
    read with `planner_sweep.load`; None with no file or one that fails its
    checks, which is named on stderr."""
    try:
        doc = planner_sweep.load()
    except planner_sweep.DeclarationError as exc:
        _note(f"no {EDGE_TAG} line — {exc}")
        return None
    model = (doc or {}).get("model")
    return model if isinstance(model, str) and model else None


def _per_epic(total: float, epics: int, dollars: bool) -> str:
    if not epics:
        return "$?" if dollars else "none"
    return f"${total / epics:.2f}" if dollars else f"{total / epics:.0f}"


def arm_line(arm: str, epics: dict[str, dict], rounds: list[dict], me: str | None) -> str:
    """The `ARM_TAG` line for one arm, over `epics` (`{epic: reading}`, as
    `by_arm` builds them) and the critic rounds on them."""
    sweeps = [s for e in epics.values() for s in e["sweeps"]]
    sweep_models = sorted({s["sweep_model"] for s in sweeps})
    levels = sorted({s["level"] for s in sweeps if s["level"] != "none"}, key=lambda v: (_arm_key(v), v))
    walks = sorted({s["walk"] for s in sweeps})
    ladder = sorted({m for e in epics.values() for m in e["ladder"]})
    critics = critic_rounds([n for n in rounds if _on(n).get("identifier") in epics], me)
    pre_rounds, pre_backs = critics[plan_critic.STAGE_PRE]
    post_rounds, post_backs = critics[plan_critic.STAGE_POST]
    costed = [e["costs"] for e in epics.values() if e["costs"] and all(map(_readable, e["costs"]))]

    def total(key):
        return sum(c[key] for costs in costed for c in costs)

    n = len(costed)
    return (f"{ARM_TAG} arm={arm} sweep_model={','.join(sweep_models) or 'none'}"
            f" level={','.join(levels) or 'none'}"
            f" · epics planned {len(epics)} · off model {sum(1 for e in epics.values() if e['off'])}"
            f" · walks {' | '.join(walks) or 'none'} · ladder {','.join(ladder) or 'none'}"
            f" · first critic rounds {pre_rounds} send-backs {pre_backs}"
            f" rate {rate_text(pre_backs, pre_rounds)}"
            f" · second critic rounds {post_rounds} send-backs {post_backs}"
            f" rate {rate_text(post_backs, post_rounds)}"
            f" · costed epics {n} · uncosted epics {len(epics) - n}"
            f" · planner input tokens per planned epic {_per_epic(total('input'), n, False)}"
            f" · planner output tokens per planned epic {_per_epic(total('output'), n, False)}"
            f" · planner cost per planned epic {_per_epic(total('planner'), n, True)}"
            f" · critics cost per planned epic {_per_epic(total('critics'), n, True)}"
            f" · planning cost per planned epic "
            f"{_per_epic(total('planner') + total('critics'), n, True)}")


def by_arm(planned, rounds: list[dict], receipts: list[dict], costs: list[dict],
           me: str | None, declared: str | None) -> tuple[list[str], list[str]]:
    """`(stdout lines, stderr lines)` for `--by-arm`, from what the window
    already read: the critic `rounds`, the planner's `receipts` and the cost
    receipts `costs`, each one `me` wrote. Nothing here reads Linear or `gh`."""
    sweeps: dict[str, list[dict]] = {e: [] for e in planned}
    heads: dict[str, list[str]] = {e: [] for e in planned}
    for node in receipts:
        epic = _on(node).get("identifier")
        if epic not in planned:
            continue
        body = ((node or {}).get("body") or "").strip()
        if reading := sweep_reading(body):
            sweeps[epic].append(reading)
        elif head := _PLANNER_RECEIPT.match(body):
            heads[epic].append(head.group(1))
    cost_by: dict[str, list[dict]] = {}
    for node in costs:
        epic = _on(node).get("identifier")
        reading = cost_reading((node or {}).get("body") or "")
        if not epic or reading is None:
            continue
        if None in (reading["input"], reading["output"], reading["planner"],
                     reading["critics"], reading["unread"]):
            _note(f"a cost receipt on {epic} could not be read"
                  + (f" — {epic} is uncosted" if epic in planned else ""))
        cost_by.setdefault(epic, []).append(reading)

    arms: dict[str, dict[str, dict]] = {}
    out_err: list[str] = []
    off_lines: list[tuple] = []
    for epic in sorted(planned, key=_epic_key):
        lines = sweeps[epic]
        named = sorted({s["arm"] for s in lines}, key=_arm_key)
        epic_costs = cost_by.get(epic, [])
        if len(named) > 1:
            out_err.append(f"{MIXED_TAG} epic={epic} arms={','.join(named)}")
            continue
        if not named:
            arms.setdefault(UNSWEPT, {})[epic] = {
                "sweeps": [], "ladder": set(heads[epic]), "costs": epic_costs, "off": False}
            continue
        arm = named[0]
        first = lines[0]
        expected = (_list(first["walk"]) or [""])[0] if arm == planner_sweep.HELD \
            else first["sweep_model"]
        seen = [s["model"] for s in lines]
        for cost in epic_costs:
            seen += cost["models"] + cost["answered"]
        got = sorted({m for m in seen if m != expected})
        off = bool(got) or len({s["walk"] for s in lines}) > 1
        if off:
            off_lines.append((_arm_key(arm), _epic_key(epic),
                              f"{OFF_MODEL_TAG} epic={epic} arm={arm} expected={expected} "
                              f"got={','.join(got) or 'none'}"))
        arms.setdefault(arm, {})[epic] = {
            "sweeps": lines, "ladder": {s["ladder"] for s in lines}, "costs": epic_costs, "off": off}

    stdout = [arm_line(arm, arms[arm], rounds, me) for arm in (*ARMS, UNSWEPT) if arms.get(arm)]
    stderr = [line for *_, line in sorted(off_lines)] + out_err
    if declared:
        for epic in sorted(cost_by, key=_epic_key):
            if epic in planned or not any(declared in c["models"] for c in cost_by[epic]):
                continue
            receipts_ = cost_by[epic]
            models = sorted({m for c in receipts_ for m in c["models"]})
            # A receipt that cannot be read, or carries `unread=` above 0, would
            # make any sum understate the card's spend, so the costs print `?`.
            readable = all(map(_readable, receipts_))
            planner, critics = (
                (f"{sum(c['planner'] for c in receipts_):.4f}",
                 f"{sum(c['critics'] for c in receipts_):.4f}") if readable else ("?", "?"))
            stderr.append(f"{EDGE_TAG} epic={epic} receipts={len(receipts_)}"
                          f" planner_models={','.join(models) or 'none'}"
                          f" planner_cost_usd={planner} critics_cost_usd={critics}")
    return stdout, stderr


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def count(since: datetime, until: datetime) -> str:
    """Read the window and return the summary line. Raises on a failed Linear
    read; a failed `gh` call is named on stderr and never raises."""
    return census(since, until)[0]


def census(since: datetime, until: datetime, arms: bool = False) -> tuple[str, list[str], list[str]]:
    """`(summary line, arm lines, tagged stderr lines)`. Without `arms` the
    two lists are empty and the read is exactly `count`'s. With it, the
    summary line is built first, so its request counts are `count`'s too, and
    then one more comment read, the cost receipts, feeds `by_arm`."""
    REQUESTS.update(linear=0, github=0)
    since_text, until_text = _utc(since), _utc(until)
    # Who this key is: one request a run, counted here (`viewer_id` keeps it
    # for the process). Unknown, no comment can be the pipeline's, and a line
    # of zeros would say nothing happened — so no line.
    REQUESTS["linear"] += 1
    me = linear_ops.viewer_id()
    if not me:
        raise RuntimeError("Linear named no viewer for this key, so no comment can be "
                           "told to be the pipeline's")
    rounds = _mine([n for n in read_comments(plan_critic.MARKER_PREFIX, since_text, until_text)
                    if _within(n, since, until)], me, "critic round")
    cycles = _mine([n for n in read_comments(plan_critic.CYCLE_PREFIX, since_text, until_text)
                    if _within(n, since, until)], me, "cycle")
    planned = planned_epics(cycles, me)
    children = [c for c in read_children([i for i in planned.values() if i])
                if ((c or {}).get("parent") or {}).get("identifier") in planned]
    receipts = read_receipts(since_text, until_text, me)
    models = receipt_models(receipts, planned)
    repos = json.loads(Path(REPO_MAP).read_text(encoding="utf-8"))
    kids = child_rounds(children, repos)
    runs, costed, cost = plan_costs(repos, planned, since_text, until_text, since, until)
    line = summary_line(f"{since_text}..{until_text}", len(planned), critic_rounds(rounds, me), kids,
                        runs, costed, cost, models)
    if not arms:
        return line, [], []
    costs = _mine([n for n in read_comments(COST_OPENER, since_text, until_text)
                   if _within(n, since, until)], me, "cost receipt")
    stdout, stderr = by_arm(planned, rounds, [n for n in receipts if _within(n, since, until)],
                            costs, me, declared_model())
    return line, stdout, stderr


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("count", help="print the window's summary line")
    run.add_argument("--since", required=True, help="ISO-8601, inclusive")
    run.add_argument("--until", required=True, help="ISO-8601, exclusive")
    run.add_argument("--by-arm", action="store_true",
                     help="after the summary line, one line per planner-sweep arm (DRE-9858)")
    args = parser.parse_args(argv)
    since, until = classifier_cost._moment(args.since), classifier_cost._moment(args.until)
    if since is None or until is None:
        parser.error("--since and --until must be ISO-8601 instants")
    if until <= since:
        parser.error("--until must be later than --since")
    try:
        line, arm_lines, tagged = census(since, until, arms=args.by_arm)
    except Exception as exc:  # noqa: BLE001 — a failed Linear read prints no line
        # A `gh` failure never reaches here: it is named and counted. What does
        # is a Linear read, or a repo map that cannot be read.
        print(f"planning_census: a read failed, so no line: {exc}", file=sys.stderr)
        return 1
    print(line)
    for arm_text in arm_lines:
        print(arm_text)
    for text in tagged:
        print(text, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
