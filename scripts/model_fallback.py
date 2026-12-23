#!/usr/bin/env python3
"""Model selection: ordered preference ladders with runtime availability
detection (DRE-1490). Plus the preserved is_error heartbeat + hold-cap markers
from DRE-1354.

WHERE THE CHOICES COME FROM (DRE-2316, DRE-6939)
------------------------------------------------
The CHOICES — which models a group runs on and in what order, which group an
agent is in, a group's label and purpose, a project's own model — live in ONE
home outside every repository: the GitHub Actions variable
`BUREAU_MODEL_CHOICES` on dreadnought-foundry/bureau-pipeline, which the
console writes. A choice is changed on the console's Settings › Agents &
models page and is in force from the next agent run. The CEO, 2026-10-11:
"These should all be externalized and all we're doing is changing the values
of the configuration." `scripts/model_home.py` is its reader and its rules.

This module reads the home ONCE per process, when a choice is first asked for
— the first call of one of the five CHOICE FUNCTIONS, `kind_for`,
`ladder_for`, `fallback_for`, `select_with_reasons` and `select` (`use_home`)
— and puts its choices in place in `CONFIG`, `LADDERS`, `KINDS`,
`AGENT_KINDS` and `LADDER`. Importing the module reads nothing: most of its
importers want a code-side fact, and do no I/O for it. With no home named
(`not set`) the choices are the DEFAULTS IN THE CODE — `CODE_DEFAULTS`
below, `code_defaults()` — exactly as before the home; with a home that cannot
be read they are the defaults too, LOUDLY: the note opens `DEGRADED` and ends
with the home's clause (`selection_note`).

`config/models.yaml` holds no choice (DRE-6983): the home or the defaults,
nothing between. That file holds only the CODE-SIDE FACTS (`effort`,
`effort_groups`, `effort_agents`, `effort_held`, `review_separation`,
`discovery`, `retired`, `excluded`, `session_agents`, `about`, and the
`rules` behind `BACKSTOP_ROLES` and `JUDGEMENT_ROLES`), a
FILE in the public bureau-pipeline checkout the product-repo workflows already
do (`.bureau-pipeline`), the same shape as `config/repo-map.json` (see
config/README.md). A choice key written back into it (`FILE_CHOICE_KEYS`) is
refused by `policy_errors`, naming the key, and the file is not read.

`CODE_DEFAULTS` is written by hand, and nothing generates it (DRE-6982): the
home is where a choice is changed, and the defaults in the code are the
document the fleet falls back on when the home cannot be read — the one
document literal in this file, which tests/test_no_choice_copies.py holds. Its code-side
facts are held equal to that file's by `tests/test_model_fallback.py`, which
names the key that differs.

THE ROLE KINDS (DRE-2317, DRE-3015)
-----------------------------------
Every role is classified, in the home or the defaults in the code, as one of
three KINDS, and a role is assigned a kind — never a raw ladder name:

  * `workhorse` — high-volume build work (engineer, frontend, devops,
    database-architect, fixer, repairer). Hundreds of turns per card: this is
    the HOT PATH, and it gets the cost-appropriate model. Today
    `claude-opus-5`, falling back to `claude-sonnet-5` (DRE-3880 — it was
    `claude-sonnet-4-6` until 2026-09-16, which kept the judgement ladder's
    last rung and was not retired).
  * `advisory` — bounded consults at decision points (critic, verifier, medic,
    the two plan critics). The critic gates EVERY unattended merge, so it is
    the correctness backstop for a pipeline where no human reads a diff.
    Sonnet 5 since 2026-08-12, on measured cost.
  * `judgement` — the planner, alone. One run per epic, at a decision point,
    and the plan it writes is the specification every child card is built
    from — so a bad output costs a fix loop per child rather than a retry. Low
    volume, highest leverage: its own ladder, chosen in the console. Since
    2026-10-11 it starts on `claude-opus-5-5` and falls LOUDLY to
    `claude-fable-5-1` (the STRONGEST model, and its primary from 2026-09-03),
    then to `claude-sonnet-4-6`.

A group added from the console's "+ Add a group" (DRE-6834) is a further kind
beside these three, on a ladder of its own name, and it is a BUILD group: every
rule that holds for the workhorse ladder holds for its ladder, and a reviewer
skips the model its build ran on (`build_kinds`).

Before DRE-2317 the allocation was exactly inverted: the critic ran on the
cheapest model we had while build agents walked a ladder topped by the most
expensive one. A build failure is loud; a shallow review is silent.

Fable is absent from every workhorse ladder by POLICY, not availability
(2026-08-09). Fable costs ~2x Opus per token; when Anthropic enabled it on our
subscription the probe stopped returning 404, the best-first ladder promoted
the whole fleet onto it in a single TTL window, the subscription's rolling
usage drained, and agents started dying `is_error` mid-run. AVAILABILITY IS NOT
PERMISSION: a stronger model becoming available must never promote itself onto
the build path — that is a spend decision belonging to a person choosing it on
Settings › Agents & models, not to a probe. Availability detection only decides
how far DOWN a ladder we walk, never how far up.

That is why the planner's promotion is not a counter-example: it is a PERSON's
choice, which is the sanctioned way up and the only one. The volume that caused
the incident is absent by construction — the planner runs once per epic, not
per card — and no build role's ladder gained a rung.

`policy_errors()` below turns all of that from a convention into a validated
invariant: a config that demotes the critic to a build kind, or declares
`on_new_model: workhorse` (or `judgement`) is REJECTED — the selector degrades
to the last-known-good facts in the code rather than honour it, and the
home's reader sets aside a home that breaks a rule (`model_home.home_errors`).

AN EXPLICIT CHOICE CAUTIONS, IT IS NOT REFUSED (DRE-6785, CEO decision
2026-10-10). "It shouldn't gray out these models. I should be able to set it to
anything I want." A person's choice of any model with a declared price is
admissible for any group and any project: the top of a non-build ladder may
also sit on a build ladder, and a project exception need not be a rung of its
kind's ladder. What keeps the incident from recurring is that nothing
AUTOMATIC climbs — the probe walks only down, discovery proposes nothing for a
build or planning ladder, and an adoption never retires a model a project
still names.

THE DECLARED OVERLAPS (DRE-3880, CEO decision 2026-09-16; DRE-5116)
-------------------------------------------------------------------
`claude-sonnet-5` topped the ADVISORY ladder and backed the WORKHORSE one, so
the build/review fence is no longer bought by keeping those two lists disjoint.
It is bought at SELECTION time, per pull request: `select(role, built_on=…)`
walks the reviewer past the model the build ran on. `config/models.yaml`'s
`review_separation` block may say which model leads instead, and
`CODE_DEFAULTS` below carries it too, so a truncated checkout separates.

Since 2026-09-28 (DRE-5116) there are two such models: `claude-sonnet-5-5` tops
the advisory ladder and `claude-sonnet-5` sits below it, and both are rungs of
the workhorse ladder. Since 2026-10-10 (DRE-6785) no overlap needs a written
rule: the reviewer skips the build model on the walk that project's reviewers
really make, and never falls back onto it.

None of that touches the 2026-08-09 rule as the fleet runs today: Fable —
the STRONGEST model we run, on the judgement ladder — is on no build ladder,
and only a person's choice on Settings › Agents & models could put it there.

Why this replaced DRE-1354's per-role pair
-------------------------------------------
DRE-1354 pinned ONE model per role as a fixed 2-tuple (engineer Opus→Fable,
planner Fable→Opus) and switched to the alternate on an `is_error` death. But
the fallback target was a DEAD model: `claude-fable-5` returns HTTP 404, so
failures routed INTO a 404 wall — the planner's primary IS Fable (404 on the
first attempt) and the engineer's error-retry bounced to Fable→404→dead. Good
cards hit needs-human holds.

The model is now chosen by a SINGLE ordered ladder shared by both roles (the
`workhorse` group's models, best→worst).

`select()` walks the role's ladder top→bottom and returns the FIRST AVAILABLE
model.
Availability is probed at runtime via a minimal `/v1/messages` POST
(max_tokens:1) using the CLAUDE token already in the workflow env (no new
secret):
  * HTTP 404 / "not_found_error" / "not available"  → UNAVAILABLE → skip.
  * ANY other response, INCLUDING HTTP 429          → AVAILABLE → choose it
    (throttling != gone; the existing transient retry handles 429s).
  * probe network error/timeout/empty              → INCONCLUSIVE → fall
    through to the next KNOWN-GOOD model; never block a build on the probe, and
    never return a model just confirmed 404.

Availability is CACHED with a short TTL (in-process) so we don't probe on every
dispatch. Recovery within the ladder falls out for free: when a skipped ladder
model comes back, the next probe after the TTL sees it and `select` returns it
again. That recovery is bounded by the ladder's CONTENTS — it can restore a
model we already chose to run on, never add one we didn't.

What's preserved from DRE-1354
------------------------------
  * The "which model was used" heartbeat (`attempt_marker`) and the `is_error`
    death marker (`error_marker` / `last_error_model`). The workflows still
    write the heartbeat and stamp `model-error:` on an is_error death; the
    hold-cap logic that counts those deaths lives in dead_run.py (unchanged), so
    is_error deaths still count toward the shared cap — no 18× loops.

Pure-ish functions: `select` takes an injectable `probe`/`clock` so the ladder
walk is unit-tested with a fake — NO real network in tests.
"""

from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Mapping
from pathlib import Path

FABLE = "claude-fable-5"
OPUS = "claude-opus-5"
SONNET = "claude-sonnet-4-6"

# The role kinds (DRE-2317, DRE-3015). A role is assigned one of THESE, never a
# ladder name — the indirection is what stops a future edit from inventing a
# ladder of its own and quietly putting build work on the strongest model.
WORKHORSE_KIND = "workhorse"
ADVISORY_KIND = "advisory"
JUDGEMENT_KIND = "judgement"
ROLE_KINDS = (WORKHORSE_KIND, ADVISORY_KIND, JUDGEMENT_KIND)

# A group added from the console (DRE-6834, the CEO's approved design of
# 2026-10-10) is a fourth kind beside these three, and it is a BUILD group:
# every rule that holds for the workhorse ladder holds for its ladder
# (`build_kinds`). Its name is lowercase letters, digits and dashes, starting
# with a letter, and it walks the ladder of its own name.
ADDED_GROUP_NAME = re.compile(r"[a-z][a-z0-9-]*")

# What `discovery.on_new_model` may say. `workhorse` is deliberately absent —
# auto-promoting a newly seen model onto the build path IS the 2026-08-09
# incident, so the schema rejects it rather than trusting a reviewer to notice.
# `judgement` is absent for the same reason and it matters MORE, not less: the
# planning ladder is the strongest one we run, so it is the most attractive
# place for an unattended promotion to land. A newly-discovered model may never
# reach a build OR a planning ladder by itself; a person's choice in the home
# is the only way up.
DISCOVERY_TARGETS = (ADVISORY_KIND, "none")

# The effort levels the CLI accepts (`claude --effort <level>`). A config
# naming anything else would hand the agent step an argument the CLI rejects,
# so the schema refuses it here rather than at the top of a build run.
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")

# The roles whose effort is always `high`, whatever their group says
# (DRE-9756): the planner and the three critics. `effort_held` in
# config/models.yaml must name every one of them, and `effort_agents` may name
# none of them. A file that declares no `effort_held` at all holds these.
EFFORT_HELD_ROLES = ("planner", "critic", "plan-critic-pre", "plan-critic-post")

# The level a held role runs at.
EFFORT_HELD_LEVEL = "high"

# The tag of the one stderr line `select --effort-file` prints per selection
# (DRE-9756): `effort-level: agent=… group=… model=… level=… source=…`.
# config/proof-reach.json declares it.
EFFORT_LEVEL_TAG = "effort-level:"

# The tag of the stderr line `select … --card <DRE-N>` prints (DRE-9851), its
# place fixed by DRE-9930 as the LAST line `select` prints:
# `untrusted-tags: card=<DRE-N> state=<on|off>`, whether the untrusted-text
# tags (DRE-9847) were on for this run. `scripts/untrusted_tags_census.py`
# reads it; config/proof-reach.json declares it.
UNTRUSTED_TAGS_TAG = "untrusted-tags:"

# The canonical model config, bundled in this checkout (never a runtime lookup —
# the workflows that read it hold no cloud credentials and no private-repo
# token). config/README.md documents that constraint.
_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "models.yaml"

# The DECLARED price of every model, same checkout, same constraint (DRE-3895).
# Policy validation reads it for one question — "is this rung dearer than the
# rung its ladder degrades onto?" — and a price is never guessed, so an id with
# no entry fails that question closed.
_PRICES_PATH = Path(__file__).resolve().parent.parent / "config" / "model-prices.yaml"

# The routing snapshot, same checkout, same constraint (DRE-6633). A
# `projects:` key in the model config must be one of its slugs — an exception
# for a repo the pipeline does not route to is a typo nobody would see.
_REPO_MAP_PATH = Path(__file__).resolve().parent.parent / "config" / "repo-map.json"

# The rules the console's page offers by (DRE-6992): config/models.yaml's
# top-level `rules:` block, which the console reads through the contents API.
# Not the `rules` map under `review_separation` — a different key. Each value
# here is today's, and is what a file with no block reads (the frozen fixture,
# DRE-6859). A session agent may hold any group (rule 10), and the block does
# not restate that.
_RULES_DEFAULTS = {
    "reviewers_only": ("critic", "verifier"),
    "planners_may_hold": ("planner",),
}


def _load_rules(path: Path | None = None) -> dict[str, tuple[str, ...]]:
    """The `rules:` block of config/models.yaml, each list as a tuple. A key
    that is absent reads today's value; a block or a key of the wrong shape —
    anything but a non-empty list of names — reads today's value too, on
    stderr. Degrades, never raises: it is read when the module loads, on the
    dispatch path of every card."""
    rules = dict(_RULES_DEFAULTS)
    path = Path(path or _CONFIG_PATH)
    try:
        import yaml

        raw = yaml.safe_load(path.read_text())
    except Exception as exc:  # missing / unreadable / malformed / no PyYAML
        print(f"model_fallback: could not read the rules block of {path} ({exc}); "
              "using today's rules", file=sys.stderr)
        return rules
    block = raw.get("rules") if isinstance(raw, Mapping) else None
    if block is None:
        return rules
    if not isinstance(block, Mapping):
        print(f"model_fallback: rules in {path} is not a mapping; using today's rules",
              file=sys.stderr)
        return rules
    for key in _RULES_DEFAULTS:
        names = block.get(key)
        if names is None:
            continue
        if (isinstance(names, list) and names
                and all(isinstance(n, str) and n.strip() for n in names)):
            rules[key] = tuple(names)
        else:
            print(f"model_fallback: rules.{key} in {path} is not a list of agent "
                  f"names; using today's {list(_RULES_DEFAULTS[key])}", file=sys.stderr)
    return rules


_RULES = _load_rules()

# The roles that MUST stay advisory: they are the correctness backstop for a
# pipeline where no human reads a diff. Demoting either is a config error.
# `rules.reviewers_only` (DRE-6992).
BACKSTOP_ROLES: tuple[str, ...] = _RULES["reviewers_only"]

# The roles that may be assigned `judgement` (rule 10, DRE-6633). The kind
# admits a role that runs once per epic; a role that runs per card on the
# strongest model is the 2026-08-09 incident. The planner's kind has been "ONE
# role, deliberately" since DRE-3015, and nothing enforced it until this.
# `rules.planners_may_hold` (DRE-6992).
JUDGEMENT_ROLES: tuple[str, ...] = _RULES["planners_may_hold"]

# The defaults in the code (DRE-6939, DRE-6982), written by hand. This is the
# document the fleet runs on only when the home cannot be read (or none is
# named). It is never edited to change a choice — a choice is changed in the
# home, on Settings › Agents & models — and it is never consulted while the
# home answers. Read it through `code_defaults()`; no other file names it, and
# it is the one document literal anywhere (tests/test_no_choice_copies.py). Its
# code-side facts (`effort`, `effort_groups`, `effort_agents`, `effort_held`,
# `review_separation`, `discovery`, `retired`, `excluded`, `session_agents`,
# `about`) are the last-known-good ones, used
# only when config/models.yaml is missing/unreadable/malformed, so a truncated
# checkout degrades instead of stranding a dispatch; a test holds each equal to
# that file's.
CODE_DEFAULTS = {
    "default_ladder": "workhorse",
    "kinds": {
        "workhorse": "workhorse",
        "advisory": "advisory",
        "judgement": "judgement",
        "proof": "proof",
    },
    "ladders": {
        "workhorse": ["claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5"],
        "advisory": ["claude-sonnet-5-5", "claude-sonnet-5", "claude-opus-5-5"],
        "judgement": ["claude-opus-5-5", "claude-fable-5-1", "claude-sonnet-4-6"],
        "proof": ["claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5"],
    },
    "agents": {
        "engineer": "workhorse",
        "frontend": "workhorse",
        "database-architect": "workhorse",
        "devops": "workhorse",
        "fixer": "workhorse",
        "repairer": "workhorse",
        "proof": "proof",
        "planner": "judgement",
        "critic": "advisory",
        "verifier": "advisory",
        "medic": "advisory",
        "plan-critic-pre": "advisory",
        "plan-critic-post": "advisory",
        "fullstack-engineer": "workhorse",
        "ux-ui-engineer": "workhorse",
        "designer": "advisory",
        "mobile": "workhorse",
        "product-lead": "judgement",
    },
    "effort": {
        "claude-opus-5-6": "medium",
        "claude-opus-5-5": "high",
        "claude-sonnet-5-5": "high",
    },
    "effort_groups": {
        "workhorse": "medium",
        "advisory": "high",
        "judgement": "high",
        "proof": "high",
    },
    "effort_agents": {
        "medic": "high",
        "verifier": "high",
    },
    "effort_held": ["planner", "critic", "plan-critic-pre", "plan-critic-post"],
    "discovery": {"on_new_model": "advisory", "alert": True},
    "review_separation": {
        "roles": ["critic", "verifier"],
        "rules": {
            "claude-sonnet-5-5": "claude-opus-5-5",
            "claude-sonnet-5": "claude-opus-5-5",
        },
    },
    "groups": {
        "workhorse": {"label": "Builders", "purpose": "Do the work on every card."},
        "advisory": {"label": "Reviewers", "purpose": "Judge a pull request, a plan or a failed run."},
        "judgement": {"label": "Planners", "purpose": "Turn an epic into the cards the fleet builds."},
        "proof": {"label": "Proof", "purpose": "Run a proof card's checks and record what it saw."},
    },
    "ungrouped": [],
    "session_agents": ["designer", "ux-ui-engineer", "fullstack-engineer", "mobile", "product-lead"],
    "about": {
        "engineer": "Builds a card and opens the PR",
        "frontend": "Builds the screens a card asks for and opens the PR",
        "database-architect": "Designs the schema and writes the migrations a card needs",
        "devops": "Writes the infrastructure, CI and deploy code a card needs",
        "fixer": "Answers a review's requested changes on an open PR",
        "repairer": "Repairs the main branch when its tests go red",
        "proof": "Runs a proof card's checks and records what it saw",
        "planner": "Turns an epic into the cards the fleet builds",
        "critic": "Reviews every pull request before it merges",
        "verifier": "Tries a UI or multi-system change the way a person would",
        "medic": "Diagnoses a failed run and says what went wrong",
        "plan-critic-pre": "Checks a plan's cards before they reach the CEO",
        "plan-critic-post": "Reads a passed plan as the spec agents will build from",
        "designer": "Designs screens and systems",
        "ux-ui-engineer": "Turns a design into working screens",
        "fullstack-engineer": "Builds across the front and back end",
        "mobile": "Builds the mobile apps",
        "product-lead": "Decides what to build next and writes the cards",
    },
    "projects": {},
    "retired": ["claude-opus-4-8"],
    "excluded": ["claude-haiku-5-5", "claude-fable-5"],
}


def code_defaults() -> dict:
    """The defaults in the code, normalized — the choices a run makes when no
    home answers (DRE-6939), and the document the operator seeds the home
    with (`model_home.render_defaults`). A fresh copy on every call, so no
    caller can edit what the next one reads. The one accessor of
    `CODE_DEFAULTS`: its name is nobody else's business."""
    return _normalize_config(CODE_DEFAULTS) or {}


# The keys of the normalized config that are CHOICES (DRE-6939): the home's
# to say, else the defaults in the code's — never config/models.yaml's.
_CHOICE_KEYS = ("default_ladder", "kinds", "ladders", "agents", "groups",
                "ungrouped", "projects")

# The keys config/models.yaml carried its choices under until DRE-6983 — a
# group's label and purpose were under `kinds`. The file holds none of them
# now, and one written back is refused by name (`policy_errors`), never read.
FILE_CHOICE_KEYS = ("kinds", "ladders", "default_ladder", "agents", "ungrouped",
                    "projects")


def file_choice_error(key: str) -> str:
    """The refusal of a choice written back into config/models.yaml."""
    return f"{key} is a choice and lives in the home, not in this file"


def _is_file_document(raw) -> bool:
    """True for config/models.yaml's shape: a mapping that declares no
    `groups`. A document of choices — `CODE_DEFAULTS`, or a config already
    normalized — always declares them; the file never does."""
    return isinstance(raw, Mapping) and "groups" not in raw


def _with_default_choices(raw: Mapping) -> dict:
    """config/models.yaml's code-side facts beside the choices of the defaults
    in the code (DRE-6983). A choice key the file carries is not read."""
    return {**{key: CODE_DEFAULTS[key] for key in _CHOICE_KEYS},
            **{key: value for key, value in raw.items() if key not in FILE_CHOICE_KEYS}}


def _normalize_config(raw) -> dict | None:
    """Coerce a parsed config document into the plain-id shape above, or None if
    it is unusable. Ladder rungs may be bare ids or `{model:, reason:}` mappings
    (`retired` and `excluded` use the latter so each id carries its reason); a
    kind is a bare ladder name.

    config/models.yaml (a mapping with no `groups`) holds only code-side facts
    (DRE-6983): its choices are the defaults in the code's, and a choice key it
    carries is not read — `policy_errors` refuses it by name.

    Normalization deliberately does NOT repair a policy violation — an agent
    pointed at something that is not a kind is carried through verbatim so
    `policy_errors` can REJECT the document. Silently dropping the entry would
    fall the role back to the default ladder and hide the exact class of edit
    DRE-2317 exists to catch.
    """
    if _is_file_document(raw):
        raw = _with_default_choices(raw)
    if not isinstance(raw, Mapping) or not isinstance(raw.get("ladders"), Mapping):
        return None

    def ids(rungs) -> list[str]:
        out: list[str] = []
        for rung in rungs or []:
            if isinstance(rung, str):
                out.append(rung)
            elif isinstance(rung, Mapping) and isinstance(rung.get("model"), str):
                out.append(rung["model"])
        return out

    ladders = {str(n): ids(r) for n, r in raw["ladders"].items()}
    ladders = {n: m for n, m in ladders.items() if m}
    if not ladders:
        return None
    default = str(raw.get("default_ladder") or "")
    if default not in ladders:
        default = next(iter(ladders))

    kinds = {str(name): "" if ladder is None else str(ladder)
             for name, ladder in (raw.get("kinds") or {}).items()}

    agents = {str(name): str(kind) for name, kind in (raw.get("agents") or {}).items()}

    # The declared effort level per model (DRE-4836). Carried through verbatim,
    # exactly as `agents` is: a level `policy_errors` would refuse must reach
    # it to BE refused, and a silently dropped entry is a model running at its
    # own default with nothing saying so.
    effort = {
        str(model): str(level).strip().lower()
        for model, level in (raw.get("effort") or {}).items()
    }

    # The level per group, per agent, and the held roles (DRE-9756). Carried
    # through verbatim, as `effort` is: each level stripped and lower-cased, a
    # key or a level of the wrong kind kept as written, so a value
    # `policy_errors` must refuse reaches it. A block that is ABSENT is None
    # — tolerated, and read by `effort_resolution` as declaring nothing (and
    # `effort_held` as `EFFORT_HELD_ROLES`); a block of the wrong shape is
    # kept as written and refused.
    effort_groups = _normalize_levels(raw.get("effort_groups"))
    effort_agents = _normalize_levels(raw.get("effort_agents"))
    effort_held = raw.get("effort_held")
    if isinstance(effort_held, list):
        effort_held = [name.strip() if isinstance(name, str) else name
                       for name in effort_held]

    raw_discovery = raw.get("discovery") or {}
    discovery = {
        "on_new_model": str(raw_discovery.get("on_new_model") or "").strip().lower(),
        "alert": bool(raw_discovery.get("alert")),
    }

    # The console's four keys (DRE-6633). Defaults apply only to a key that is
    # ABSENT; a value of the wrong shape is carried through, as `agents` is, so
    # `policy_errors` can refuse it rather than have it silently vanish.
    ungrouped = raw.get("ungrouped")
    session_agents = raw.get("session_agents")
    about = raw.get("about")
    projects = raw.get("projects")
    return {
        "default_ladder": default,
        "kinds": kinds,
        "ladders": ladders,
        "agents": agents,
        "effort": effort,
        "effort_groups": effort_groups,
        "effort_agents": effort_agents,
        "effort_held": effort_held,
        "discovery": discovery,
        "review_separation": _normalize_separation(raw.get("review_separation")),
        "retired": ids(raw.get("retired")),
        "excluded": ids(raw.get("excluded")),
        "groups": _normalize_groups(raw.get("kinds"), raw.get("groups")),
        "ungrouped": [] if ungrouped is None else (
            list(ungrouped) if isinstance(ungrouped, list) else ungrouped),
        "session_agents": [] if session_agents is None else (
            list(session_agents) if isinstance(session_agents, list)
            else session_agents),
        "about": {} if about is None else (
            {str(n): line for n, line in about.items()}
            if isinstance(about, Mapping) else about),
        "projects": {} if projects is None else (
            {
                str(slug): (
                    {str(kind): model for kind, model in entry.items()}
                    if isinstance(entry, Mapping) else entry
                )
                for slug, entry in projects.items()
            }
            if isinstance(projects, Mapping) else projects),
    }


def _normalize_levels(block):
    """An `effort_groups` / `effort_agents` block, each level stripped and
    lower-cased (DRE-9756). A key, or a level that is not text, is kept as
    written; a block that is not a mapping is kept as written; an absent one
    is None."""
    if not isinstance(block, Mapping):
        return block
    return {
        key: level.strip().lower() if isinstance(level, str) else level
        for key, level in block.items()
    }


def _normalize_groups(raw_kinds, raw_groups) -> dict:
    """`{kind: {"label": str, "purpose": str}}`, in the kinds' order (DRE-6633).

    Read off the document's own `groups` block — `CODE_DEFAULTS`', or a
    config's built from the home. A group's label and purpose left
    config/models.yaml with its `kinds` (DRE-6983). `label` defaults to the
    key title-cased and `purpose` to empty — only when absent.
    """
    declared = raw_groups if isinstance(raw_groups, Mapping) else {}
    groups: dict[str, dict] = {}
    for name in (raw_kinds or {}):
        source = declared.get(name)
        source = source if isinstance(source, Mapping) else {}
        label, purpose = source.get("label"), source.get("purpose")
        groups[str(name)] = {
            "label": str(name).title() if label is None else label,
            "purpose": "" if purpose is None else purpose,
        }
    return groups


def _normalize_separation(raw) -> dict:
    """`review_separation` in ONE shape: `{"declared": bool, "roles": [...],
    "rules": {built_on: reviewers_use}}` (DRE-3880).

    Two input shapes are accepted deliberately, so the canonical file,
    `CODE_DEFAULTS` and the tests all judge by one set of rules: the YAML's
    list of `{built_on:, reviewers_use:, reason:}` mappings, and
    `CODE_DEFAULTS`' compact `{built_on: reviewers_use}` mapping.

    `declared` distinguishes "this config says nothing about separation" from
    "it declares none": the first is the edit that DELETED the block, and
    `policy_errors` has to be able to tell them apart to name what is missing.
    A malformed rule is carried through with an empty `reviewers_use` rather
    than dropped — dropping it would turn a broken declaration into a silently
    absent one that `policy_errors` could no longer refuse.
    """
    if not isinstance(raw, Mapping):
        return {"declared": False, "roles": [], "rules": {}}
    roles = [str(r) for r in (raw.get("roles") or []) if isinstance(r, str)]
    rules: dict[str, str] = {}
    entries = raw.get("rules")
    if isinstance(entries, Mapping):
        for built_on, use in entries.items():
            rules[str(built_on)] = str(use) if isinstance(use, str) else ""
    else:
        for entry in entries or []:
            if not isinstance(entry, Mapping):
                continue
            built_on, use = entry.get("built_on"), entry.get("reviewers_use")
            if isinstance(built_on, str) and built_on:
                rules[built_on] = use if isinstance(use, str) else ""
    return {"declared": True, "roles": roles, "rules": rules}


def declared_prices(path: Path | None = None) -> dict[str, dict[str, float]]:
    """`{model_id: {"input": …, "output": …}}` from config/model-prices.yaml.

    A reader, not a validator — `model_adoption.load_prices` is the validator
    and raises on a half-declared entry; this one is on the dispatch path of
    every card, so it DEGRADES: an unreadable file, absent PyYAML or a
    half-declared entry all yield "no price for that id". That is fail-closed
    where it counts, because the one rule reading this refuses a rung it cannot
    show to be no dearer than the fallback.

    Deliberately not imported from `model_adoption`: that module imports this
    one, and an import cycle on the dispatch path is not worth ten lines.
    """
    global _PRICES_CACHE
    if path is None and _PRICES_CACHE is not None:
        return _PRICES_CACHE
    prices: dict[str, dict[str, float]] = {}
    try:
        import yaml

        raw = yaml.safe_load(Path(path or _PRICES_PATH).read_text())
        entries = raw.get("prices") if isinstance(raw, Mapping) else None
        for model_id, entry in (entries or {}).items():
            if not isinstance(entry, Mapping):
                continue
            side_in, side_out = entry.get("input"), entry.get("output")
            if any(
                isinstance(v, bool) or not isinstance(v, (int, float))
                for v in (side_in, side_out)
            ):
                continue
            prices[str(model_id)] = {
                "input": float(side_in), "output": float(side_out)
            }
    except Exception as exc:  # missing / unreadable / malformed / no PyYAML
        print(
            f"model_fallback: could not read declared prices {_PRICES_PATH} "
            f"({exc}); every rung below a ladder's fallback will be refused",
            file=sys.stderr,
        )
    if path is None:
        _PRICES_CACHE = prices
    return prices


# Read once per process: the file is small, but `policy_errors` is called on
# every dispatch and repeatedly across the suite's schema sweeps.
_PRICES_CACHE: dict[str, dict[str, float]] | None = None


def declared_repo_slugs(path: Path | None = None) -> set[str] | None:
    """The keys of config/repo-map.json in this checkout, or None when the file
    cannot be read (DRE-6633).

    Degrades the way `declared_prices` does — on stderr, never a raise — and
    None is fail-closed where it is read: `policy_errors` refuses every
    `projects` entry it cannot check against the map.
    """
    import json

    target = Path(path or _REPO_MAP_PATH)
    try:
        raw = json.loads(target.read_text())
        if not isinstance(raw, Mapping):
            raise ValueError("not a map of slug to repository")
        return {str(slug) for slug in raw}
    except Exception as exc:  # missing / unreadable / malformed
        print(
            f"model_fallback: could not read the repo map (config/repo-map.json) "
            f"at {target} ({exc}); every `projects` entry will be refused",
            file=sys.stderr,
        )
        return None


# --------------------------------------------------------------------------- #
# The per-project exception (DRE-6633)                                         #
# --------------------------------------------------------------------------- #

def project_walk(ladder: list[str], exception: str | None) -> list[str]:
    """The walk a project's exception makes: the exception first, then the
    kind's ladder with it removed. No exception, the ladder unchanged.

    Since 2026-10-10 (DRE-6785) an exception may name any priced model, so
    the exception need not be a rung of that ladder: when it is not, the walk
    is one rung longer than the ladder, the chosen model on top.
    """
    if exception is None:
        return list(ladder)
    return [exception] + [m for m in ladder if m != exception]


def effective_ladders(cfg: Mapping, slug: str | None) -> dict[str, list[str]]:
    """The fleet ladders as `slug`'s runs walk them: for each kind the project
    names, that kind's ladder replaced by its `project_walk`. `None`, or a
    slug with no entry, is the fleet ladders unchanged.

    Accepts the raw document or the normalized shape. An exception that is not
    a rung of its kind's own ladder is put first all the same (DRE-6785): it
    is a person's explicit choice, and `policy_errors` has already held it to
    a declared price and to `excluded`.
    """
    norm = _normalize_config(cfg) or {}
    ladders = {name: list(ids) for name, ids in (norm.get("ladders") or {}).items()}
    projects = norm.get("projects")
    if slug is None or not isinstance(projects, Mapping):
        return ladders
    entry = projects.get(slug)
    if not isinstance(entry, Mapping):
        return ladders
    for kind, model in entry.items():
        name = (norm.get("kinds") or {}).get(kind)
        if name in ladders and isinstance(model, str) and model:
            ladders[name] = project_walk(ladders[name], model)
    return ladders


def reviewers_for(config, built_on, slug: str | None = None) -> list[str]:
    """The reviewers' walk for `slug` with the model that built the pull
    request taken off it (DRE-6785).

    The walk is `effective_ladders(config, slug)` for the advisory kind — the
    project's Reviewers exception first, then the fleet's Reviewers ladder —
    and `None`, or a slug with no entry, is the fleet's. `built_on` comes off
    it and the next model leads, unless a declared `review_separation.rules`
    entry names `built_on` and its `reviewers_use` is on what is left, in
    which case that model leads. Element 0 is what the critic and the
    verifier select at full availability. Accepts a raw or normalized config.

    A walk with nothing left once `built_on` is off is returned unchanged:
    the dispatch never strands, and a one-rung Reviewers walk is a config a
    person can see.
    """
    norm = _normalize_config(config) or {}
    name = (norm.get("kinds") or {}).get(ADVISORY_KIND, "")
    walk = effective_ladders(norm, slug).get(name, [])
    if not built_on or built_on not in walk:
        return list(walk)
    rules = (norm.get("review_separation") or {}).get("rules") or {}
    reordered, _ = _separate(walk, {built_on}, rules)
    return reordered or list(walk)


def _separate(walk: list[str], barred: set[str], rules: Mapping) -> tuple[list[str], list[str]]:
    """`(what is left, what came off)`: every rung in `barred` off `walk`, and
    a declared rule's `reviewers_use` leading what is left where one names a
    rung that came off. The one separation rule, shared by `reviewers_for`
    and `separated_walk` so the console and the selector cannot disagree."""
    separated = [m for m in walk if m in barred]
    kept = [m for m in walk if m not in barred]
    lead = [rules[m] for m in separated if rules.get(m) in kept]
    lead = list(dict.fromkeys(lead))
    return lead + [m for m in kept if m not in lead], separated


def build_kinds(kinds) -> list[str]:
    """The kinds whose roles BUILD a pull request: `workhorse`, then every
    group added beside the three in `kinds`' order (DRE-6834). A rule that
    reads "the build ladder" reads each of theirs."""
    return [WORKHORSE_KIND] + [kind for kind in kinds if kind not in ROLE_KINDS]


def _build_models(kinds: Mapping, ladders: Mapping) -> set[str]:
    """Every model on a build kind's ladder in `ladders`."""
    return {m for kind in build_kinds(kinds) for m in ladders.get(kinds.get(kind), [])}


def _project_ids(cfg: Mapping) -> set[str]:
    """Every model id named under `projects.<slug>.<kind>`, or none when the
    key is malformed — `policy_errors` refuses a malformed one."""
    projects = cfg.get("projects")
    if not isinstance(projects, Mapping):
        return set()
    return {
        model
        for entry in projects.values() if isinstance(entry, Mapping)
        for model in entry.values() if isinstance(model, str) and model
    }


# --------------------------------------------------------------------------- #
# Policy validation — the schema half of "availability is not permission"      #
# --------------------------------------------------------------------------- #

def misplaced_backstops(agents: Mapping, *, required: bool = False) -> list[tuple[str, object]]:
    """Rule 3 — `(role, group)` for each of `BACKSTOP_ROLES` that is not in the
    advisory kind (None: in no group). They gate unattended merges; a
    demotion is the inversion this policy removes. `required` refuses a
    backstop in no group too: the home must place both (DRE-6939), where the
    old file may leave one out and keep the default it then gets.

    The one statement of the rule, read by `policy_errors` and by
    `model_home.structure_errors`."""
    return [
        (role, agents.get(role)) for role in BACKSTOP_ROLES
        if agents.get(role) != ADVISORY_KIND
        and (required or agents.get(role) is not None)
    ]


def misplaced_planners(agents: Mapping, session) -> list[str]:
    """Rule 10 — every role in the judgement kind that is neither in
    `JUDGEMENT_ROLES` nor a session agent (DRE-6633, DRE-6833). The one
    statement of the rule, read by `policy_errors` and by
    `model_home.structure_errors`."""
    return [
        role for role, kind in agents.items()
        if kind == JUDGEMENT_KIND and role not in JUDGEMENT_ROLES
        and role not in session
    ]


def policy_errors(config, prices=None, repo_slugs=None) -> list[str]:
    """Every way this config would put the strongest model on the build path,
    as plain-English strings. Empty list = the config is admissible.

    Accepts a raw parsed `config/models.yaml`, a document of choices
    (`CODE_DEFAULTS`) or the normalized shape, so the CI check, the tests and
    the runtime loader all judge by ONE set of rules. The file holds only
    code-side facts (DRE-6983): it is judged with the choices of the defaults
    in the code, and each choice key it carries — `kinds`, `ladders`,
    `default_ladder`, `agents`, `ungrouped`, `projects` — is refused first,
    `<key> is a choice and lives in the home, not in this file`, so a hand
    edit cannot quietly put a choice back. No network and no import cycle; what it reads off disk is
    `config/model-prices.yaml` (rule 4b), through `declared_prices`, and — only
    when `projects` names one — `config/repo-map.json`, through
    `declared_repo_slugs`. Both degrade rather than raise; pass `prices` and
    `repo_slugs` to supply them directly.

    The rules, each one an edit that would recreate the 2026-08-09 outage:

      1. The three declared kinds exist, and each names a real ladder that
         no other kind names — build work, advisory work and planning work
         each walk their own. A kind beside them is a group added from the
         console (DRE-6834): its name is lowercase letters, digits and
         dashes, starting with a letter, it walks the ladder of its own name,
         and it is a BUILD kind (`build_kinds`) — every rule below that reads
         the workhorse ladder reads its ladder too.
      2. Every role is assigned a KIND (not a ladder name, not a name no
         kind declares).
      3. The critic and the verifier are advisory. They gate unattended merges;
         a demotion is the inversion this policy removes.
      4. Retired (DRE-6785). This rule used to refuse the top rung of a
         non-workhorse ladder on a build ladder. The CEO's decision of
         2026-10-10 — "It shouldn't gray out these models. I should be able to
         set it to anything I want." — made an explicit choice of any priced
         model admissible for any group and any project, so Opus 5.5 may lead
         the Planners and Fable 5.1 the Builders. What the 2026-08-09 incident
         is about still holds where it lives: the probe only ever walks DOWN a
         ladder, and discovery proposes nothing for a build or planning ladder
         (rule 6).
      4b. Every rung of every ladder has a declared price
         (`config/model-prices.yaml`), and so does every project exception:
         a price is never guessed, so an id with none is refused in plain
         words — `<id> has no declared price, so it cannot be chosen.` This
         used to refuse a DEARER model below a non-workhorse ladder's
         fallback too; since 2026-10-10 a person may put any priced model
         anywhere, and only the price requirement is left.
      5. `default_ladder` is the workhorse ladder, so an unrecognized role
         lands on the cheap side of the fence.
      6. `discovery.on_new_model` is `advisory` or `none`. `workhorse` — a
         newly seen model auto-joining the build path — is rejected outright,
         `judgement` with it (the planning ladder is the strongest one we run),
         and `discovery.alert` must be true: discovery is never silent. The
         `model-adoption` workflow sorts every newly seen id by the CEO's rule
         of 2026-09-14 and asks about a new family.
      7. No `excluded` model appears on ANY ladder. Rule 4 only bars the top of
         a non-build ladder from the build path; when the advisory ladder moved
         off Fable (2026-08-12) that stopped covering Fable, and a config
         putting it back on the workhorse ladder validated clean. Exclusion is
         the decision "we do not run this at all" and has to be enforced on its
         own terms.
      8. `review_separation` (DRE-3880), when declared, binds both the critic
         and the verifier and names only advisory roles, and every rule it
         declares is sound: `reviewers_use` is on the advisory ladder and is
         not the build model itself, and a rule describing an overlap that no
         longer exists — its model not on both the advisory ladder and a build
         ladder — is STALE and refused. The stale half is the DRE-3892 carry-
         forward: a same-family adoption moves the overlapping rung on both
         ladders at once, and the rule left behind names a model that is no
         longer one.

         A BARE overlap is no longer refused (DRE-6785, 2026-10-10). The
         promise — a pull request is never reviewed by the model that built
         it — is kept where the reviewer's model is selected, on the walk
         that project's reviewers really make: `separated_walk` and
         `reviewers_for` take the build model off it and the next model
         leads, with no written rule needed. A declared rule still says
         which model leads instead.
      9. Every `effort` entry names a level the CLI accepts
         (`EFFORT_LEVELS`), and a model that a ladder names or
         `config/model-prices.yaml` declares a price for (DRE-4836). An id
         with neither is a level nothing applies, and most likely a typo.
         A priced id on no ladder is accepted (DRE-11848): the home may run
         it before the defaults in the code name it — the daily adoption
         writes a priced successor there first — so its level must be set
         before its first run. This half reads the prices, so
         `_load_code_side`, which passes every id as priced, does not judge
         it: the tests that judge the committed file on the declared prices
         are what refuse a typo there.
      9b. `effort_groups`, `effort_agents` and `effort_held` name only the
         groups and agents of the defaults in the code, at levels the CLI
         accepts, and `effort_held` holds every one of `EFFORT_HELD_ROLES`
         (`_effort_scope_errors`, DRE-9756).
      10. Only a role in `JUDGEMENT_ROLES` — the planner — is assigned
         `judgement` (DRE-6633). The kind admits a role that runs once per
         epic; a per-card role on it is volume on the strongest model, which is
         the 2026-08-09 incident. One-directional: the planner moving to a
         cheaper kind is a spend decrease and stays admissible. A name in
         `session_agents` is exempt, and nobody else (DRE-6833): the selector
         never reads a session agent's group (`AGENT_KINDS` leaves it out), so
         no run lands on the strongest model because of it.
      11. No id under `retired` is still named by a ladder rung or by a
         `projects.<slug>.<kind>` exception (DRE-6785). A retired model is
         never selectable, so a config naming one is malformed — and the case
         that matters is the automatic one: an adoption that retires a model a
         project still names is refused here, by the gate
         `model_adoption_actions` holds its edit to, so the person's choice
         stands until a person changes it.

    The console's keys (DRE-6633) are checked last, each refusal prefixed by
    the key it is about: `kinds.<kind>.label` / `.purpose` are text,
    `ungrouped` is a list of names none of which is in `agents`,
    `session_agents` is a list of names each in `agents` or `ungrouped`
    (DRE-6833), `about` maps a known agent to a line, and `projects` maps a
    slug of config/repo-map.json to `{kind: model}`. An exception may name any
    model with a declared price (DRE-6785) — a model with none is refused with
    that one plain sentence — and is then held to rules 7 and 8 on the walk it
    makes, every finding the fleet does not already carry reported as
    `projects.<slug>.<kind>: …`.
    """
    if _is_file_document(config):
        return ([file_choice_error(key) for key in FILE_CHOICE_KEYS if key in config]
                + policy_errors(_with_default_choices(config), prices, repo_slugs))
    cfg = _normalize_config(config)
    if cfg is None:
        return ["config declares no usable ladders"]

    errors: list[str] = []
    kinds, ladders = cfg["kinds"], cfg["ladders"]

    if not set(ROLE_KINDS) <= set(kinds):
        # Spelled FROM `ROLE_KINDS`, never hand-written. This is the line a
        # maintainer reads when they typo a kind name, and a hand-written
        # enumeration of it went stale the day `judgement` arrived — telling
        # the reader the kind they meant had been removed rather than
        # mistyped (DRE-3015).
        every_kind = f"{', '.join(ROLE_KINDS[:-1])} or {ROLE_KINDS[-1]}"
        return [
            f"kinds: must declare {list(ROLE_KINDS)}, got {sorted(kinds)} — "
            f"every role is {every_kind}, or in a group added beside them"
        ]
    for kind, ladder in kinds.items():
        if ladder not in ladders:
            errors.append(f"kinds.{kind}: unknown ladder {ladder!r}")
    # Rule 1, for a group added from the console (DRE-6834).
    for kind in build_kinds(kinds)[1:]:
        if not ADDED_GROUP_NAME.fullmatch(kind):
            errors.append(
                f"kinds.{kind}: an added group's name is lowercase letters, "
                "digits and dashes, starting with a letter"
            )
        elif kinds[kind] != kind:
            errors.append(
                f"kinds.{kind}: an added group walks the ladder of its own "
                f"name, {kind!r}, got {kinds[kind]!r}"
            )
    if errors:
        return errors
    if len(set(kinds.values())) != len(kinds):
        errors.append(
            "kinds: every kind needs its OWN ladder — sharing one puts the "
            f"strongest model on the hot path (got {kinds})"
        )

    for role, kind in cfg["agents"].items():
        if kind not in kinds:
            errors.append(
                f"agents.{role}: {kind!r} is not a role kind — roles are assigned "
                f"{list(kinds)}, never a ladder name"
            )
    for role, assigned in misplaced_backstops(cfg["agents"]):
        errors.append(
            f"agents.{role}: must be {ADVISORY_KIND!r} (it gates unattended "
            f"merges), got {assigned!r}"
        )
    # Rule 10 (DRE-6633): the judgement kind is the planner's. A session agent
    # is exempt (DRE-6833): its group selects nothing, see `AGENT_KINDS`.
    owners = " and ".join(JUDGEMENT_ROLES)
    for role in misplaced_planners(cfg["agents"], _session_names(cfg)):
        errors.append(
            f"agents.{role}: {JUDGEMENT_KIND!r} is the {owners}'s kind — it "
            f"admits a role that runs once per epic, and {role} runs per "
            "card; volume on the strongest model is the 2026-08-09 "
            f"incident. A build or fix role is {WORKHORSE_KIND!r}, a "
            f"reviewer is {ADVISORY_KIND!r}"
        )

    if prices is None:
        prices = declared_prices()
    fleet_findings = _ladder_findings(cfg, ladders, prices)
    errors.extend(message for _, message in fleet_findings)
    errors.extend(_retired_errors(cfg))

    if cfg["default_ladder"] != kinds[WORKHORSE_KIND]:
        errors.append(
            f"default_ladder: must be the {WORKHORSE_KIND} ladder so an "
            "unrecognized role never reaches the advisory model"
        )

    target = cfg["discovery"]["on_new_model"]
    if target not in DISCOVERY_TARGETS:
        errors.append(
            f"discovery.on_new_model: {target!r} is not allowed (choose one of "
            f"{list(DISCOVERY_TARGETS)}). A newly seen model joining the "
            "workhorse ladder with no human deciding IS the 2026-08-09 "
            f"incident, and {JUDGEMENT_KIND!r} — the planning ladder, the "
            "strongest one we run — is refused for the same reason."
        )
    if not cfg["discovery"]["alert"]:
        errors.append(
            "discovery.alert: must be true — discovery is never silent (the "
            "model-adoption workflow asks the CEO about every new family)"
        )

    # Rule 9 (DRE-4836): a declared effort level is real and reaches something.
    # Both halves fail the same way in production — an unknown level is an
    # argument the CLI rejects at the top of a build run, and an id that no
    # ladder names and `config/model-prices.yaml` does not price is a level
    # nothing applies, whose likeliest cause is a typo in the id the fleet is
    # meant to be running at that level. A PRICED id on no ladder is accepted
    # (DRE-11848): the home may run it before the defaults in the code name it
    # — the daily adoption writes a priced successor there first — and it
    # needs its level before its first run. That half reads the prices, so it
    # is judged only where real prices are passed: `_load_code_side` passes
    # every id as priced and does not judge it, and what holds the committed
    # file to it is CI (the tests judge it on the declared prices).
    on_a_ladder = {m for models in ladders.values() for m in models}
    for model, level in cfg["effort"].items():
        if level not in EFFORT_LEVELS:
            errors.append(
                f"effort.{model}: {level!r} is not an effort level (choose one "
                f"of {list(EFFORT_LEVELS)}) — the CLI refuses anything else"
            )
        if model not in on_a_ladder and model not in prices:
            errors.append(
                f"effort.{model}: names a model that is on no ladder and has no "
                "declared price, so the level applies to nothing — check the id"
            )
    errors.extend(_effort_scope_errors(cfg))

    errors.extend(_console_errors(cfg))
    errors.extend(_project_errors(
        cfg, prices, repo_slugs, {message for _, message in fleet_findings}
    ))
    return errors


def _effort_scope_errors(cfg: Mapping) -> list[str]:
    """Rule 9b (DRE-9756): the level per group, per agent, and the held roles.

    Each block is judged on the defaults in the code: a group of
    `effort_groups` must be one of their groups, an agent of `effort_agents`
    one of their agents, and so must every entry of `effort_held`. Every level
    is one of `EFFORT_LEVELS`. `effort_held`
    names all of `EFFORT_HELD_ROLES`, and `effort_agents` names none of them —
    a held role's level is `high` and is said in one place. An ABSENT block is
    tolerated: it declares nothing, and an absent `effort_held` holds
    `EFFORT_HELD_ROLES`.
    """
    errors: list[str] = []
    defaults = CODE_DEFAULTS
    known = {"effort_groups": ("group", set(defaults["kinds"])),
             "effort_agents": ("agent", set(defaults["agents"]))}
    for key, (noun, names) in known.items():
        block = cfg.get(key)
        if block is None:
            continue
        if not isinstance(block, Mapping):
            errors.append(f"{key}: must map {noun} names to effort levels, got "
                          f"{type(block).__name__}")
            continue
        for name, level in block.items():
            if name not in names:
                errors.append(
                    f"{key}.{name}: is not {'an' if noun == 'agent' else 'a'} "
                    f"{noun} the defaults in the code name (choose one of "
                    f"{sorted(names)})"
                )
            if level not in EFFORT_LEVELS:
                errors.append(
                    f"{key}.{name}: {level!r} is not an effort level (choose one "
                    f"of {list(EFFORT_LEVELS)}) — the CLI refuses anything else"
                )
    agents = cfg.get("effort_agents")
    if isinstance(agents, Mapping):
        for role in EFFORT_HELD_ROLES:
            if role in agents:
                errors.append(
                    f"effort_agents.{role}: is a held role, always "
                    f"{EFFORT_HELD_LEVEL!r} through effort_held — it takes no "
                    "level of its own"
                )
    held = cfg.get("effort_held")
    if held is None:
        return errors
    if not isinstance(held, list):
        errors.append(f"effort_held: must be a list of agent names, got "
                      f"{type(held).__name__}")
        return errors
    agent_names = known["effort_agents"][1]
    for name in held:
        if not isinstance(name, str) or not name:
            errors.append(f"effort_held: {name!r} is not an agent name")
        elif name not in agent_names:
            errors.append(
                f"effort_held.{name}: is not an agent the defaults in the code "
                f"name (choose one of {sorted(agent_names)})"
            )
    for role in EFFORT_HELD_ROLES:
        if role not in held:
            errors.append(
                f"effort_held: must name {role!r} — the planner and the critics "
                f"stay at {EFFORT_HELD_LEVEL!r} whatever their group says "
                f"({list(EFFORT_HELD_ROLES)})"
            )
    return errors


def _ladder_findings(cfg: dict, ladders: dict, prices: Mapping) -> list[tuple[str, str]]:
    """Rules 8, 4b and 7 over `ladders`, as `(rule, message)` pairs.

    The ladders are a parameter rather than read off `cfg` so a project's
    exception is judged by the same rules on the walk it makes (DRE-6633):
    `policy_errors` runs this once over the fleet ladders and once per
    exception over `project_walk`'s walk for one kind.
    """
    kinds = cfg["kinds"]
    findings: list[tuple[str, str]] = []
    # Every build ladder: the workhorse one and an added group's (DRE-6834).
    build_models = _build_models(kinds, ladders)

    def refuse(rule: str, message: str) -> None:
        findings.append((rule, message))

    # Rule 8 (DRE-3880): a declaration, when there is one, is sound. A bare
    # overlap is not refused (DRE-6785) — `separated_walk` takes the build
    # model off the reviewer's walk at selection time, rule or no rule.
    advisory_ladder_name = kinds[ADVISORY_KIND]
    advisory_models = ladders.get(advisory_ladder_name, [])
    overlaps = [m for m in advisory_models if m in build_models]
    separation = cfg["review_separation"]
    if separation["declared"]:
        for role in BACKSTOP_ROLES:
            if role not in separation["roles"]:
                refuse("8",
                    f"review_separation.roles: must bind {role!r} — the "
                    "separation is what keeps a build off its own reviewer, "
                    "and a reviewer it does not name is not separated"
                )
        for role in separation["roles"]:
            if cfg["agents"].get(role) != ADVISORY_KIND:
                refuse("8",
                    f"review_separation.roles: {role!r} is not an "
                    f"{ADVISORY_KIND} role — the separation binds the roles "
                    "that REVIEW a pull request, and binding a build role "
                    "would be a spend change wearing a safety rule"
                )
    for built_on, use in separation["rules"].items():
        if built_on not in overlaps:
            refuse("8",
                f"review_separation.rules: {built_on} is not on both the "
                f"{advisory_ladder_name} ladder and a build ladder, "
                "so this rule describes an overlap that does not exist — a "
                "STALE rule is how the guarantee is lost without anybody "
                "editing it (DRE-3892)"
            )
        elif use == built_on:
            refuse("8",
                f"review_separation.rules: {built_on} may not be reviewed on "
                f"{use} — a rule that sends the reviewer back to the model the "
                "build ran on is the overlap wearing a declaration"
            )
        elif use not in advisory_models:
            refuse("8",
                f"review_separation.rules: {use} is not on the "
                f"{advisory_ladder_name} ladder, so the reviewers cannot "
                f"actually run on it when a build ran on {built_on}"
            )

    # Rule 4b (DRE-6785): every rung has a declared price. It used to refuse a
    # DEARER model below a non-workhorse ladder's fallback as well; since the
    # CEO's decision of 2026-10-10 a person may put any priced model on any
    # ladder, and a price that is never guessed is what is left of it.
    for name, models in ladders.items():
        for model in models:
            if model not in prices:
                refuse("4b", f"ladders.{name}: {_unpriced(model)}")

    # Rule 7 (2026-08-12): an EXCLUDED model is unreachable from every ladder.
    # Exclusion is the decision "we do not run this at all", and it is
    # enforced on its own terms: the change that chooses an excluded model
    # lifts the exclusion in the same pull request, so a config that holds
    # both is malformed.
    for name, models in ladders.items():
        for model in models:
            if model in set(cfg["excluded"]):
                refuse("7",
                    f"ladders.{name}: {model} is excluded and must not appear on "
                    "any ladder — availability is not permission (2026-08-09)"
                )

    return findings


def _unpriced(model: str) -> str:
    """The one refusal a person can meet through the console (DRE-6785):
    written for a non-engineer, so no rule number, no file name, no "ladder",
    "rung" or "kind"."""
    return f"{model} has no declared price, so it cannot be chosen."


def _retired_errors(cfg: dict) -> list[str]:
    """Rule 11 (DRE-6785): an id under `retired` that a ladder rung or a
    `projects.<slug>.<kind>` exception still names, in a sentence written for
    the operator who reads the refusal."""
    retired = set(cfg["retired"])
    errors: list[str] = []
    for name, models in cfg["ladders"].items():
        for model in models:
            if model in retired:
                errors.append(
                    f"retired: {model} is retired and is still named by "
                    f"ladders.{name} — a retired model is never selectable, so "
                    "nothing was written. Remove it from that ladder, or do not "
                    "retire it."
                )
    projects = cfg["projects"]
    if not isinstance(projects, Mapping):
        return errors
    for slug, entry in projects.items():
        if not isinstance(entry, Mapping):
            continue
        for kind, model in entry.items():
            if isinstance(model, str) and model in retired:
                errors.append(
                    f"retired: {model} is retired and is still named by "
                    f"projects.{slug}.{kind} — a retired model is never "
                    "selectable, so nothing was written. The operator changes "
                    "or clears that choice on Settings › Agents & models, or "
                    "does not retire it."
                )
    return errors


def _session_names(cfg: Mapping) -> set[str]:
    """The names `session_agents` holds, or none when it is malformed — a
    malformed list exempts nobody, and `_console_errors` refuses it."""
    names = cfg.get("session_agents")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return set()
    return set(names)


def _console_errors(cfg: dict) -> list[str]:
    """The console's roster keys (DRE-6633): `kinds.<kind>.label` / `.purpose`,
    `ungrouped`, `session_agents` (DRE-6833) and `about`, each refusal prefixed
    by the key it is about."""
    errors: list[str] = []
    for kind, group in cfg["groups"].items():
        for field in ("label", "purpose"):
            value = group.get(field)
            if not isinstance(value, str):
                errors.append(
                    f"kinds.{kind}.{field}: must be a line of text, got "
                    f"{value!r} — it is what the console shows for the {kind} "
                    "group"
                )

    ungrouped = cfg["ungrouped"]
    roster_ok = isinstance(ungrouped, list) and all(
        isinstance(name, str) for name in ungrouped
    )
    if not roster_ok:
        errors.append(
            f"ungrouped: must be a list of agent names, got {ungrouped!r}"
        )
    else:
        for name in ungrouped:
            if name in cfg["agents"]:
                errors.append(
                    f"ungrouped.{name}: is also in `agents` — an agent is in "
                    "its kind's group or ungrouped, never both"
                )

    # DRE-6833: a record for nobody is refused, the way an `about` line is.
    session = cfg["session_agents"]
    if not isinstance(session, list) or not all(isinstance(n, str) for n in session):
        errors.append(
            f"session_agents: must be a list of agent names, got {session!r}"
        )
    elif roster_ok:
        for name in session:
            if name not in cfg["agents"] and name not in ungrouped:
                errors.append(
                    f"session_agents.{name}: names no agent in `agents` or "
                    "`ungrouped` — a record for nobody is a typo or an agent "
                    "that was removed"
                )

    about = cfg["about"]
    if not isinstance(about, Mapping):
        errors.append(
            f"about: must be a map of agent name to one line, got {about!r}"
        )
        return errors
    for name, line in about.items():
        if not isinstance(line, str):
            errors.append(f"about.{name}: must be one line of text, got {line!r}")
        # A malformed `ungrouped` is refused above, once; judging names
        # against it would turn that one reason into one per interactive agent.
        if roster_ok and name not in cfg["agents"] and name not in ungrouped:
            errors.append(
                f"about.{name}: names no agent in `agents` or `ungrouped` — a "
                "line for nobody is a typo or an agent that was removed"
            )
    return errors


def _project_errors(cfg: dict, prices: Mapping, repo_slugs, fleet: set[str]) -> list[str]:
    """`projects.<slug>.<kind>: <model>` (DRE-6633), each refusal prefixed by
    the key it is about — DRE-6635's renderer filters on that prefix.

    Any model with a declared price may be a project's exception (DRE-6785,
    the CEO's decision of 2026-10-10): it need not be a rung of that kind's
    ladder, and when it is not, the walk is that model first and the ladder
    after it. A model with no declared price carries that one plain reason
    and is not judged further; an admitted one is held to rules 7 and 8 on
    the walk it makes, minus every finding the fleet's own ladders already
    carry (`fleet`).
    """
    projects = cfg["projects"]
    if not isinstance(projects, Mapping):
        return [
            "projects: must be a map of repo slug to {kind: model id}, got "
            f"{projects!r}"
        ]
    if not projects:
        return []
    if repo_slugs is None:
        repo_slugs = declared_repo_slugs()
    kinds, ladders = cfg["kinds"], cfg["ladders"]
    errors: list[str] = []
    for slug, entry in projects.items():
        where = f"projects.{slug}"
        if not isinstance(entry, Mapping):
            errors.append(
                f"{where}: must be a map of kind to model id, got {entry!r}"
            )
            continue
        if repo_slugs is None:
            errors.append(
                f"{where}: config/repo-map.json could not be read, so this "
                "exception cannot be checked against the repos the pipeline "
                "routes to — refused until it can be (fail closed)"
            )
            continue
        if slug not in repo_slugs:
            errors.append(
                f"{where}: {slug!r} is not a repo in config/repo-map.json — an "
                f"exception names a repo the pipeline routes to (one of "
                f"{sorted(repo_slugs)})"
            )
            continue
        for kind, model in entry.items():
            key = f"{where}.{kind}"
            if kind not in kinds:
                errors.append(
                    f"{key}: {kind!r} is not a declared kind — an exception "
                    f"names one of {list(kinds)}"
                )
                continue
            if not isinstance(model, str) or not model:
                errors.append(f"{key}: must be a model id, got {model!r}")
                continue
            if model not in prices:
                errors.append(f"{key}: {_unpriced(model)}")
                continue
            ladder_name = kinds[kind]
            own = ladders.get(ladder_name, [])
            walk = dict(ladders)
            walk[ladder_name] = project_walk(own, model)
            for rule, message in _ladder_findings(cfg, walk, prices):
                if message in fleet:
                    continue
                errors.append(
                    f"{key}: breaks rule {rule} on the walk this exception "
                    f"makes ({', '.join(walk[ladder_name])}) — {message}"
                )
    return errors


def _load_config() -> dict:
    """The model config this process starts on: the CHOICES from the defaults
    in the code (`code_defaults()`), and the CODE-SIDE FACTS from
    config/models.yaml (DRE-6939). No network, and neither of the home's
    environment names is read: the home is read later, by `use_home`, when a
    choice is first asked for. Degrades, never raises.
    """
    defaults = code_defaults()
    return {**_load_code_side(), **{key: defaults[key] for key in _CHOICE_KEYS}}


class _EveryIdPriced(dict):
    """The prices `_load_code_side` judges with: every id counts as priced, so
    rule 4b refuses nothing there and `declared_prices` is never called."""

    def __contains__(self, model) -> bool:
        return True


def _load_code_side() -> dict:
    """The bundled YAML when readable AND admissible, else `CODE_DEFAULTS`
    above. Degrades, never raises — this sits on the dispatch path of
    every card, and a config we cannot parse must not block a build. Only its
    code-side facts are kept (`_load_config`).

    A config that PARSES but violates policy is refused the same way: the fleet
    keeps running the last-known-good facts and says so on stderr, rather than
    adopting the thing the policy exists to prevent.

    The price rule (4b) is not judged here, so the import reads no price
    (DRE-6992): it is about the ladders and the projects, which are choices
    this loader does not keep. Nor is rule 9's second half, an `effort` id on
    no ladder and with no declared price (DRE-11848): every id counts as
    priced here, so a typo in that id passes this loader, and the tests that
    judge the committed file on the declared prices are what refuse it. Where a choice is made it is still
    held to it — by the home's reader on the home, and by the tests on
    `CODE_DEFAULTS`.
    """
    try:
        import yaml  # PyYAML ships in the runner image; absence is degradable

        raw = yaml.safe_load(_CONFIG_PATH.read_text())
        parsed = _normalize_config(raw)
        if parsed:
            violations = policy_errors(raw, prices=_EveryIdPriced())
            if not violations:
                return parsed
            print(
                f"model_fallback: REFUSING model config {_CONFIG_PATH} — "
                + "; ".join(violations)
                + "; using last-known-good fallback",
                file=sys.stderr,
            )
        else:
            print(
                f"model_fallback: model config {_CONFIG_PATH} empty/unusable; "
                "using last-known-good fallback",
                file=sys.stderr,
            )
    except Exception as exc:  # missing / unreadable / malformed / no PyYAML
        print(
            f"model_fallback: could not read model config {_CONFIG_PATH} "
            f"({exc}); using last-known-good fallback",
            file=sys.stderr,
        )
    return _normalize_config(CODE_DEFAULTS) or dict(CODE_DEFAULTS)


CONFIG = _load_config()

# Named ordered ladders, best → worst, straight from the config. select()
# returns the first available entry walking a ladder top→bottom.
LADDERS: dict[str, list[str]] = CONFIG["ladders"]

# Role kind → ladder name (DRE-2317, DRE-3015): `workhorse` → the build ladder,
# `advisory` → the reviewers', `judgement` → the planner's (the strongest
# model). One ladder each, enforced by policy_errors.
KINDS: dict[str, str] = CONFIG["kinds"]

# agent/role name → role KIND. No role hardcodes a model, and no role names a
# ladder directly: the critic, verifier and medic resolve theirs here too
# (DRE-2316), through the kind they are classified as (DRE-2317).
#
# A session agent is left out, whatever group it is in (DRE-6833): it runs in a
# person's session, not a pipeline workflow, so `kind_for`, `ladder_for` and
# `select` answer it exactly as they answer an unknown name — the top of the
# default (Builders) ladder, never the judgement one. Its group is a choice in
# the home, which the console shows, and nothing on the dispatch path reads
# it; that is also why rule 10 may exempt it.
SESSION_AGENTS: set[str] = _session_names(CONFIG)
AGENT_KINDS: dict[str, str] = {
    role: kind for role, kind in CONFIG["agents"].items()
    if role not in SESSION_AGENTS
}

# What happens to a model id we see but do not configure: `advisory` (may be
# proposed for the advisory ladder by a human) or `none`. Never `workhorse`.
DISCOVERY: dict = CONFIG["discovery"]

# model id → its effort level (DRE-4836): the fallback a run on it asks for
# when no held role, agent or group entry answers first (DRE-9756). Read by
# `effort_for`; a model absent from it runs with no `--effort` argument.
EFFORT: dict[str, str] = CONFIG["effort"]

# The level per group, per agent, and the held roles (DRE-9756). Read by
# `effort_resolution`; each is code-side, so the home never replaces it.
EFFORT_GROUPS = CONFIG.get("effort_groups")
EFFORT_AGENTS = CONFIG.get("effort_agents")
EFFORT_HELD = CONFIG.get("effort_held")

# The build/review fence (DRE-3880): `{"declared": bool, "roles": [critic,
# verifier], "rules": {built_on: reviewers_use}}`. `select(..., built_on=…)`
# reads it, and `policy_errors` refuses a ladder overlap that is not in it.
SEPARATION: dict = CONFIG["review_separation"]

# The default (WORKHORSE) ladder — what any unrecognized role falls back to, and
# what every build agent walks. FABLE is deliberately absent (2026-08-09): it is
# excluded by POLICY — cost and subscription quota, ~2x Opus per token — not by
# availability, so re-enabling it upstream must NOT put it back. Membership is
# the spend decision and it is made in the home; the probe only decides how
# far down we walk. (Haiku is intentionally absent too: build work
# realistically wants Sonnet-or-better.)
LADDER: list[str] = LADDERS[CONFIG["default_ladder"]]

# The home's read in this process (DRE-6939): empty until `use_home` has run,
# then `read`, `not set`, or `unreadable (<reason>)` with the reason already
# one safe line (`model_home.one_line`). `_HOME_OUTCOME` is the reader's whole
# answer, which `selection_note` hands back to it for the note's clause.
HOME_STATUS: str = ""
_HOME_OUTCOME: dict | None = None

# The commands of this module's CLI whose process reads the home (DRE-6939,
# checked by DRE-6940): `select` calls the choice functions; `effort`,
# `build-model` and `role-of` read nothing.
READS_MODEL_HOME = ("select",)

# The two environment names the reader honors. A process with neither is one
# nobody asked to read a home — its read is `not set`.
_HOME_NAMES = ("BUREAU_MODEL_HOME_TOKEN", "BUREAU_MODEL_HOME_FILE")


def _home_reader():
    """`scripts/model_home.py`, or None in a checkout that does not carry it
    (a vendored copy of this file alone)."""
    try:
        import model_home
    except ImportError:
        return None
    return model_home


def _effort_sweep(role: str, model: str, card: str):
    """`(level, source, line)` for this run under the effort sweep (DRE-9757,
    `scripts/effort_sweep.py`), or None when there is no sweep to apply: no
    `effort_sweep.py` beside this file (the console keeps a copy of this file
    alone, and selects exactly as if there were no sweep), no declaration in
    this checkout, or a declaration the checks refuse. A refused one is
    named on stderr as a `::warning::` and sweeps nothing — never fails the
    selection, which is on the dispatch path of every card."""
    try:
        import effort_sweep
    except ImportError:
        return None
    me = sys.modules[__name__]
    try:
        declaration = effort_sweep.load(selector=me)
        if declaration is None:
            return None
        return effort_sweep.decide(declaration, card, role, model, selector=me)
    except Exception as exc:  # a bad declaration must not kill a run
        print(f"::warning::model_fallback: no effort sweep applied — {exc}",
              file=sys.stderr)
        return None


def _untrusted_tags_line(card: str) -> str | None:
    """The `untrusted-tags: card=<DRE-N> state=<on|off>` line for this run
    (DRE-9851, its place fixed by DRE-9930) — `state` is
    `untrusted_tags.active()` — or None when there
    is none to print: no `untrusted_tags.py` beside this file (the console
    keeps a copy of this file alone, and prints nothing about it), or a
    switch `active()` refuses (a malformed `config/untrusted-tags.json`, or
    `UNTRUSTED_TAGS_FORCE` set to anything but `on` or `off`). A refused one
    is named on stderr as a `::warning::` — never fails the selection. The
    card is normalized as the `effort-sweep:` line normalizes it."""
    try:
        import untrusted_tags
    except ImportError:
        return None
    try:
        state = "on" if untrusted_tags.active() else "off"
    except Exception as exc:  # a bad switch must not kill a run
        print(f"::warning::model_fallback: no untrusted-tags line — {exc}",
              file=sys.stderr)
        return None
    return f"{UNTRUSTED_TAGS_TAG} card={card.upper()} state={state}"


def _planner_sweep(epic: str, ladder_model: str, repo, passed_over):
    """What this planner run gets under the planner sweep (DRE-9856,
    `scripts/planner_sweep.py` — its `decide`), or None when there is no
    sweep to apply: no `planner_sweep.py` beside this file (the console keeps
    a copy of this file alone, and selects exactly as if there were no
    sweep), no declaration in this checkout, a window that is not open, or a
    declaration the checks refuse. A refused one is named on stderr as a
    `::warning::` and sweeps nothing — never fails the selection.

    `ladder_model` is the ladder's own choice and `passed_over` every model
    `--avoid` or `--out-of-capacity` named; the walk printed on the
    `planner-sweep:` line is `ladder_for("planner", repo)`, the walk that
    choice was made from."""
    try:
        import planner_sweep
    except ImportError:
        return None
    me = sys.modules[__name__]
    try:
        declaration = planner_sweep.load(selector=me)
        if declaration is None:
            return None
        return planner_sweep.decide(
            declaration, epic, ladder_model, ladder_for(planner_sweep.ROLE, repo),
            passed_over=passed_over, selector=me)
    except Exception as exc:  # a bad declaration must not kill a run
        print(f"::warning::model_fallback: no planner sweep applied — {exc}",
              file=sys.stderr)
        return None


def _replace(target, value):
    """`value`, put in `target` in place when both are a dict or both a list,
    so a name imported before the change sees it."""
    if isinstance(target, dict) and isinstance(value, Mapping):
        target.clear()
        target.update(value)
        return target
    if isinstance(target, list) and isinstance(value, list):
        target[:] = value
        return target
    return value


def _put_choices(choices: Mapping) -> None:
    """The choices in `choices`, put in place in `CONFIG`, `LADDERS`, `KINDS`,
    `AGENT_KINDS` and `LADDER`."""
    for key in _CHOICE_KEYS:
        CONFIG[key] = _replace(CONFIG.get(key), choices[key])
    _replace(AGENT_KINDS, {
        role: kind for role, kind in CONFIG["agents"].items()
        if role not in SESSION_AGENTS
    })
    _replace(LADDER, list(LADDERS.get(CONFIG["default_ladder"], [])))


def _home_choices(doc: Mapping) -> dict:
    """The choices a home document says, in the normalized shape: one ladder
    and one kind per group key, the group's label and purpose, the agents,
    the projects, and every roster name absent from `agents` ungrouped."""
    groups = doc["groups"]
    agents = {str(name): str(group) for name, group in doc["agents"].items()}
    defaults = code_defaults()
    roster = [*defaults["agents"], *defaults["ungrouped"],
              *(CONFIG.get("session_agents") or []), *(doc.get("added_agents") or {})]
    return {
        "default_ladder": WORKHORSE_KIND,
        "kinds": {str(key): str(key) for key in groups},
        "ladders": {str(key): list(group["models"]) for key, group in groups.items()},
        "groups": {
            str(key): {"label": group.get("label", str(key).title()),
                       "purpose": group.get("purpose", "")}
            for key, group in groups.items()
        },
        "agents": agents,
        "ungrouped": [name for name in dict.fromkeys(roster) if name not in agents],
        "projects": {str(slug): dict(entry)
                     for slug, entry in (doc.get("projects") or {}).items()},
    }


def use_home() -> str:
    """Read the home once in this process and put its choices in place
    (DRE-6939); every later call answers from that read. Returns
    `HOME_STATUS`.

    The reader judges the document and prints the home's tagged line to
    stderr; a home it accepts replaces the choices, and anything else leaves
    them the defaults in the code. Never raises: this sits on the dispatch
    path of every card."""
    global HOME_STATUS, _HOME_OUTCOME
    if HOME_STATUS:
        return HOME_STATUS
    reader = _home_reader()
    try:
        if reader is not None:
            outcome = reader.read()
        elif any(name in os.environ for name in _HOME_NAMES):
            outcome = {"state": "unreadable", "document": None, "set_aside": [],
                       "reason": "scripts/model_home.py is not in this checkout"}
            print("model-home: unreadable — scripts/model_home.py is not in this "
                  "checkout; running on the defaults in the code", file=sys.stderr)
        else:
            outcome = {"state": "not set", "document": None, "set_aside": [],
                       "reason": None}
        if outcome.get("state") == "read":
            _put_choices(_home_choices(outcome["document"]))
    except Exception as exc:  # a bug here must never strand a dispatch
        _put_choices(code_defaults())
        outcome = {"state": "unreadable", "document": None, "set_aside": [],
                   "reason": f"the home could not be put in place ({type(exc).__name__})"}
        print(f"model-home: unreadable — {outcome['reason']}; running on the "
              "defaults in the code", file=sys.stderr)
    _HOME_OUTCOME = outcome
    state = outcome.get("state")
    HOME_STATUS = (f"unreadable ({outcome.get('reason')})" if state == "unreadable"
                   else str(state or "not set"))
    return HOME_STATUS


def reset_home() -> None:
    """The choices back to the defaults in the code, in place, and the read
    forgotten, so the next choice call reads the home again (DRE-6939). The
    test suite's per-test reset is its caller."""
    global HOME_STATUS, _HOME_OUTCOME
    _put_choices(code_defaults())
    HOME_STATUS = ""
    _HOME_OUTCOME = None


def _home_unreadable() -> bool:
    return HOME_STATUS.startswith("unreadable")


def _home_clause() -> str:
    """The note's trailing clause for this process's read: nothing when no
    choice function has run or the home is not set (the note printed before
    the home), else the reader's words."""
    if HOME_STATUS in ("", "not set"):
        return ""
    reader = _home_reader()
    if reader is None:
        return f" · model-home: {HOME_STATUS}, running on the defaults in the code"
    return reader.status_clause(_HOME_OUTCOME)


# Models that have rotated OUT of every ladder. NOT selectable — kept only so a
# marker stamped before the rotation stays attributable. `last_error_model`
# validates a marker's payload against KNOWN_MODELS, so dropping a retired id
# outright would make an in-flight card's death silently resolve to None and
# the console would lose the attribution rather than report it.
RETIRED_MODELS = set(CONFIG["retired"])

# Every model id we recognize when validating a marker's payload. This is a
# SUPERSET of the ladders: the ladders are what we may select, this is what we
# can still read. Retired ids belong here and nowhere else — and so does FABLE,
# which left the ladder on cost policy while cards in flight still carry
# `model-attempt:`/`model-error: claude-fable-5`. Dropping it would resolve
# those deaths to None and lose the attribution rather than report it.
#
# So does every model a project names (DRE-6785): an exception may name a model
# on no ladder, and a build on it must still be read off its marker — else
# every review of that project's builds runs `--built-on-unknown` — and the
# daily adoption must never ask about a model a person just chose.
#
# Built at import from the defaults in the code, and NOT rebuilt by `use_home`
# (DRE-6939): its readers (`attributable`, and through it `last_attempt_model`,
# `last_error_model` and the no-read `build-model` command) must not read the
# home. A home naming a priced model outside all four sets stays attributable
# through its declared price (`attributable`, DRE-6992). This set does NOT
# grow to every priced id, on purpose: `model_adoption._known_ids` reads it as
# the models already adopted, and an adoption needs a declared price, so such
# a set would read every adoptable model as adopted already.
KNOWN_MODELS = (
    {m for models in LADDERS.values() for m in models}
    | RETIRED_MODELS
    | set(CONFIG["excluded"])
    | _project_ids(CONFIG)
)


def kind_for(role: str) -> str:
    """The role KIND — `workhorse`, `advisory` or `judgement` — an agent/role is
    classified as. An unknown name is WORKHORSE: an unrecognized role must land
    on the cheap side of the fence, never on a stronger model."""
    use_home()
    kind = AGENT_KINDS.get(role or "", "")
    return kind if kind in KINDS else WORKHORSE_KIND


def resolve_repo_slug(value: str | None, repo_map_path: Path | None = None) -> str | None:
    """The config/repo-map.json slug `value` names, or None (DRE-6634).

    Two spellings: a slug that is a key of the map, or an `owner/name` such as
    `$GITHUB_REPOSITORY` (`EveryBite/atlas`), matched case-insensitively
    against the map's values — `upload_agent_log.repo_slug`'s lookup, copied
    rather than imported because that module is not on the dispatch path. An
    empty or whitespace value, an unreadable map and anything else are None:
    no project, so the fleet ladder.
    """
    import json

    wanted = value.strip() if isinstance(value, str) else ""
    if not wanted:
        return None
    try:
        repo_map = json.loads(Path(repo_map_path or _REPO_MAP_PATH).read_text())
    except Exception:
        return None
    if not isinstance(repo_map, Mapping):
        return None
    if wanted in repo_map:
        return wanted
    lowered = wanted.lower()
    for slug, full in repo_map.items():
        if isinstance(full, str) and full.lower() == lowered:
            return str(slug)
    return None


def _project_exception(role: str, slug: str | None) -> str | None:
    """The model `slug`'s exception puts first on `role`'s walk, or None.

    A role absent from `agents` keeps `default_ladder` whatever the project
    says (DRE-6634): an unrecognized name lands on the fleet's default, never
    on a project's choice for a kind it was never classified as. An exception
    that is not a rung of that kind's ladder is honored all the same
    (DRE-6785): it is put first, exactly as `effective_ladders` puts it.
    """
    if slug is None or role not in AGENT_KINDS:
        return None
    projects = CONFIG.get("projects")
    entry = projects.get(slug) if isinstance(projects, Mapping) else None
    model = entry.get(kind_for(role)) if isinstance(entry, Mapping) else None
    return model if isinstance(model, str) and model else None


def ladder_for(role: str, repo: str | None = None) -> list[str]:
    """The ordered ladder an agent/role walks: role → KIND → ladder. An unknown
    name gets the workhorse (default) ladder — select() must never block a
    build on a role it does not recognize, and must never promote one.

    `repo` (DRE-6634) is a slug or an `owner/name`: when it names a project
    whose `projects` entry carries an exception for this role's kind, the walk
    is `effective_ladders(CONFIG, slug)` for that kind — the exception first,
    then the kind's ladder with it removed. No repo, an unknown one or no
    exception is the fleet ladder, exactly as before."""
    use_home()
    name = KINDS.get(kind_for(role), "")
    slug = resolve_repo_slug(repo)
    if _project_exception(role, slug) is None:
        return LADDERS.get(name, LADDER)
    return effective_ladders(CONFIG, slug).get(name, LADDER)

# Cache availability results so we don't probe on every dispatch. ~12 min keeps
# latency negligible across a burst of cards while picking up an Anthropic
# re-enable within one TTL window (auto-recovery).
#
# The cache is IN-PROCESS, which also makes it per-account by construction:
# accounts are per-repo, not one fleet-wide pool (bureau-pipeline's critic ran
# green right through the 2026-08-09 incident while two other repos' agents
# died). A shared health cache would let one repo's exhaustion decide another
# repo's model. Any future budget accounting must keep that property.
AVAILABILITY_TTL_SECONDS = 12 * 60

# Comment markers (machine-parseable; also human-readable on the Linear card).
# The report step writes MARKER_PREFIX + the model used for THIS attempt, and on
# an is_error death it writes ERROR_MARKER_PREFIX + the model that died. These
# are preserved from DRE-1354 — the board/console surface per-attempt model and
# dead_run.py counts is_error deaths via the error marker.
MARKER_PREFIX = "model-attempt:"
ERROR_MARKER_PREFIX = "model-error:"

_ERROR_MARKER_RE = re.compile(
    re.escape(ERROR_MARKER_PREFIX) + r"\s*([a-z0-9.-]+)", re.IGNORECASE
)
_ATTEMPT_MARKER_RE = re.compile(
    re.escape(MARKER_PREFIX) + r"\s*([a-z0-9.-]+)", re.IGNORECASE
)
# A BUILD line (DRE-7303): `🧠 model-attempt: <model-id> — <role> agent
# starting`, then anything — the shape `agent-task.yml` posts. The id must be
# followed by the dash, so `claude-opus-5-5[1m]` or the planning classifier's
# `<asked> (asked) / … (answered)` receipt never matches; `build_models` then
# drops the planner's lines and any id `attributable` refuses.
_BUILD_LINE_RE = re.compile(
    r"^🧠 " + re.escape(MARKER_PREFIX) + r" (\S+) — ([a-z][a-z0-9-]*) agent starting",
    re.MULTILINE,
)
# The role whose line is no build line, and the build role that authors
# nothing: a fixer's line counts as a builder only beside an authoring line.
PLANNER_ROLE = "planner"
FIXER_ROLE = "fixer"

# The test harness's sandbox (DRE-7618): the one repo where a cardless pull
# request's builder line is read out of its own description, because a probe
# has no card and the harness writes nothing to Linear. Compared
# case-insensitively, as GitHub compares repository names.
SANDBOX_REPO = "dreadnought-foundry/bureau-harness"
# The worker App's login, as the REST API spells it (a pull request's
# `.user.login`, the form DRE-1995's refutation read compares to) and as the
# GraphQL API does (`gh pr view --json author`). Compared exactly: a bare
# `agent-bureau-bot` names a user account, not the App.
PROBE_AUTHOR_LOGINS = ("agent-bureau-bot[bot]", "app/agent-bureau-bot")

# Substrings that mean "this model is not available for us" even absent a clean
# HTTP status (Anthropic's 404 body says "not_found_error" / "not available").
_UNAVAILABLE_HINTS = ("not_found_error", "not available", "not found")

# Anthropic API constants — the version every request pins, and the beta header
# the subscription OAuth token requires.
ANTHROPIC_VERSION = "2023-06-01"
OAUTH_BETA = "oauth-2025-04-20"


# --------------------------------------------------------------------------- #
# Auth (the ONE seam every Anthropic call in this repo goes through)           #
# --------------------------------------------------------------------------- #

def auth_headers() -> dict[str, str] | None:
    """Anthropic auth + version headers from the workflow env, or None when
    there is no credential at all.

    Two token shapes, in precedence order — an API key wins when both are set:
      * `ANTHROPIC_API_KEY`         -> `x-api-key`
      * `CLAUDE_CODE_OAUTH_TOKEN`   -> `Authorization: Bearer` plus the
                                       `anthropic-beta: oauth-2025-04-20`
                                       header the subscription token needs.

    Extracted from `_probe_real` (DRE-2236) so the availability probe and the
    model catalog share ONE block rather than two copies that drift the day one
    side gains a header. Returning None (rather than raising) keeps the
    callers' degrade paths intact: the probe treats "no token" as inconclusive
    and the catalog returns empty — neither blocks a dispatch.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    oauth = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "").strip()
    if not api_key and not oauth:
        return None

    headers = {"anthropic-version": ANTHROPIC_VERSION}
    if api_key:
        headers["x-api-key"] = api_key
    else:
        headers["authorization"] = f"Bearer {oauth}"
        headers["anthropic-beta"] = OAUTH_BETA
    return headers


# --------------------------------------------------------------------------- #
# Availability detection                                                       #
# --------------------------------------------------------------------------- #

def classify_available(status: int | None, body: str = "") -> bool:
    """Classify a probe response into AVAILABLE (True) / UNAVAILABLE (False).

    UNAVAILABLE iff the model is genuinely gone: HTTP 404, or a body that says
    not_found / not available. EVERYTHING else is AVAILABLE — including 429
    (rate-limited): throttling is not absence, and the existing transient-HTTP
    retry handles 429s. A 400/500 also means the model exists for us.
    """
    if status == 404:
        return False
    text = (body or "").lower()
    if any(hint in text for hint in _UNAVAILABLE_HINTS):
        return False
    return True


def _probe_real(model: str) -> bool:
    """Probe one model's availability via a minimal /v1/messages POST.

    Uses the CLAUDE token already in the workflow env (ANTHROPIC_API_KEY, or the
    subscription OAuth token CLAUDE_CODE_OAUTH_TOKEN) via the shared
    `auth_headers()` seam — no new secret, one auth block. Returns
    True (AVAILABLE) on any non-404 response and on an inconclusive probe
    (network error / no token), so we never block a build on the probe. Only a
    definite 404 / not-found returns False.

    stdlib only (urllib); matches the file's no-dependency style.
    """
    import json
    import urllib.error
    import urllib.request

    headers = auth_headers()
    if headers is None:
        # No token to probe with → inconclusive → treat as available so the
        # ladder degrades to best-first without blocking.
        return True
    headers = {"content-type": "application/json", **headers}

    payload = json.dumps(
        {
            "model": model,
            "max_tokens": 1,
            "messages": [{"role": "user", "content": "ping"}],
        }
    ).encode()

    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=payload,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return classify_available(resp.status)
    except urllib.error.HTTPError as e:  # non-2xx — the common probe outcome
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:  # pragma: no cover - defensive
            body = ""
        return classify_available(e.code, body)
    except Exception:
        # Network error / timeout / empty → inconclusive → available, so a flaky
        # probe never blocks a build. The ladder still skips a CONFIRMED 404.
        return True


# In-process availability cache: model -> (available: bool, expires_at: float).
_AVAILABILITY_CACHE: dict[str, tuple[bool, float]] = {}


def clear_availability_cache() -> None:
    """Drop all cached availability results (test/dispatch hook)."""
    _AVAILABILITY_CACHE.clear()


def _is_available(model, probe, clock):
    """Cached availability for one model. `probe(model) -> bool` does the work;
    `clock() -> float` is a monotonic time source (both injectable for tests)."""
    now = clock()
    cached = _AVAILABILITY_CACHE.get(model)
    if cached is not None and cached[1] > now:
        return cached[0]
    try:
        available = bool(probe(model))
    except Exception:
        # An exploding probe is inconclusive: don't return the model (it may be
        # the one that's 404ing), and don't cache — fall through to the next.
        return None
    _AVAILABILITY_CACHE[model] = (available, now + AVAILABILITY_TTL_SECONDS)
    return available


# --------------------------------------------------------------------------- #
# Selection                                                                    #
# --------------------------------------------------------------------------- #

def _normalize_ladder(ladder) -> list[str]:
    """Coerce a caller-supplied ladder into a list of model-id strings.

    Returns [] for anything unusable so `select` can fall back to LADDER rather
    than raise — this function sits on the dispatch path of every card, and the
    module's contract is to degrade, never to block a build.

    Two shapes are handled deliberately:

      * A bare string. `ladder: claude-opus-5` in YAML is a scalar, not a
        sequence, and a str is both truthy and iterable — walked unguarded it
        selects a single LETTER as the model id and hands it to the run.
      * A list of {model:, reason:} mappings, the shape config/models.yaml
        stored its ladders in until DRE-6983 and still stores `retired` and
        `excluded` in. Accepting it costs nothing and removes a TypeError
        from the hot path.

    Entries that are neither a string nor a mapping with a string `model` are
    dropped rather than fatal — one malformed row must not strand a dispatch.
    """
    if ladder is None or isinstance(ladder, (str, bytes)):
        return []
    try:
        entries = list(ladder)
    except TypeError:  # not iterable at all
        return []
    out: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            out.append(entry)
        elif isinstance(entry, Mapping) and isinstance(entry.get("model"), str):
            out.append(entry["model"])
    return out


# Why a rung was passed over, in the words the heartbeat carries. The two
# outcomes are deliberately distinguishable: a CONFIRMED 404 means the model is
# gone for us, an inconclusive probe means we could not tell and refused to
# gamble the run on it.
_SKIP_UNAVAILABLE = "probe reported it unavailable (404 / not found)"
_SKIP_INCONCLUSIVE = "probe inconclusive — could not confirm it is up"
# DRE-3824. Worded WITHOUT the death-marker prefix on purpose: this note rides
# the planner heartbeat comment, and a marker substring in it would be counted
# as a death by the next attempt's read.
_SKIP_DIED = "died on this card's last attempt (is_error death recorded)"
# DRE-3970. A rung this RUN already saw refused for capacity (a spend limit, a
# usage limit, a rate limit, overload). Not a death on the card — nothing was
# attempted on it — so it says so in its own words, and it carries no marker.
_SKIP_CAPACITY = (
    "out of capacity this run (refused on a spend, usage or rate limit, or "
    "overloaded)"
)


# --------------------------------------------------------------------------- #
# Out of capacity (DRE-3970)                                                   #
# --------------------------------------------------------------------------- #

# What a model says when it refuses for CAPACITY rather than for anything about
# the request. Lower-cased; matched as substrings. The first is the sentence
# `claude-fable-5-1` refused every planning call with on 2026-09-12/13/14
# ("You've hit your monthly spend limit. Switch to another model to continue."
# — portico run 34924370626), and the vendor names the remedy in the second.
# The rest are the account usage limit as claude-code-action and the CLI word
# it, and the API's own error types for a rate limit and for overload.
CAPACITY_SIGNATURES = (
    "monthly spend limit",
    "switch to another model",
    "hit your limit",
    "usage limit reached",
    # The CLI's own sentences for the same wall, read out of the installed
    # Claude Code 2.1.271 binary's strings (DRE-3970).
    "fable limit",
    "out of usage credits",
    "shared budget",
    "rate_limit_error",
    "overloaded_error",
)
# The turn ceiling, spelled as check_agent_result spells it (not imported: this
# module is vendored and imports nothing of ours). A run that reached it did
# real work and did not meet a capacity wall on its first call.
_TURN_CAP_WORDS = ("maximum number of turns", "error_max_turns")


def capacity_refusal(text: str | None, record: Mapping | None = None) -> str | None:
    """The capacity signature `text` carries, or None (DRE-3970).

    Answers ONE question: was this model refused because it is out of capacity,
    so that the SAME step may ask the next rung instead? A spend limit, a usage
    limit, a rate limit or overload is. Everything else — a bad credential, a
    5xx, a timeout — is not, and gets no second call.

    A run that did real work is NEVER read as one, whatever its text says,
    because the words are ordinary English an agent writes after merely
    reading the standard that quotes them (DRE-3499). The veto reads the
    execution `record` when there is one — the turn-cap subtype, more than one
    turn, any spend — and the turn-cap sentence in the text either way.
    """
    lowered = (text or "").lower()
    if any(word in lowered for word in _TURN_CAP_WORDS):
        return None
    if isinstance(record, Mapping):
        if str(record.get("subtype") or "").strip() in _TURN_CAP_WORDS:
            return None
        turns, cost = record.get("num_turns"), record.get("total_cost_usd")
        if isinstance(turns, (int, float)) and not isinstance(turns, bool) and turns > 1:
            return None
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0:
            return None
    for signature in CAPACITY_SIGNATURES:
        if signature in lowered:
            return signature
    return None


def effort_resolution(model: str, role: str | None = None) -> tuple[str | None, str]:
    """`(level, source)` for a run of `role` on `model` (DRE-9756), stopping
    at the first step that answers:

      1. `model` is not a key of `effort` → `(None, "none")`: no `--effort`
         argument, whatever the role's group says.
      2. `role` is in `effort_held` → `("high", "held")`.
      3. `role` is a key of `effort_agents` → that level, `"agent"`.
      4. `kind_for(role)` is a key of `effort_groups` → that level, `"group"`.
      5. otherwise → `effort[model]`, `"model"`.

    With no role it is step 1 or 5, exactly as before, and no choice is read.
    A level outside `EFFORT_LEVELS` answers nothing at its step (the loader
    refuses a file holding one, so only a hand-edited CONFIG can).
    """
    level = EFFORT.get(model or "")
    if level not in EFFORT_LEVELS:
        return None, "none"
    if role:
        held = EFFORT_HELD_ROLES if EFFORT_HELD is None else EFFORT_HELD
        if isinstance(held, (list, tuple)) and role in held:
            return EFFORT_HELD_LEVEL, "held"
        if isinstance(EFFORT_AGENTS, Mapping) and EFFORT_AGENTS.get(role) in EFFORT_LEVELS:
            return EFFORT_AGENTS[role], "agent"
        group = kind_for(role)
        if isinstance(EFFORT_GROUPS, Mapping) and EFFORT_GROUPS.get(group) in EFFORT_LEVELS:
            return EFFORT_GROUPS[group], "group"
    return level, "model"


def effort_for(model: str, role: str | None = None) -> str | None:
    """The effort level a run of `role` on `model` asks for, or None when this
    config declares none for the model (DRE-4836). With a role, the level is
    its group's, its own, or `high` for a held role (DRE-9756,
    `effort_resolution`); with none, the model's, as it always was.

    Claude Opus 5.5 defaults to `medium`, one level below Claude Opus 5's
    `high`, so the level is set EXPLICITLY wherever the fleet runs it — the
    CEO's decision of 2026-09-24. Every other model is left alone: None means
    the step passes no `--effort` argument at all, so adopting one model's
    level never moves another model's spend.

    Read off the config, never a literal (DRE-2316) — the level is a spend
    decision and it is made in config/models.yaml's `effort` block.
    """
    return effort_resolution(model, role)[0]


def effort_level_line(agent: str, model: str,
                      resolved: tuple[str | None, str] | None = None) -> str:
    """The one stderr line `select --effort-file` prints per selection
    (DRE-9756), its six fields in the contract's order. `resolved` is the
    `(level, source)` the run takes when the effort sweep set it (DRE-9757,
    source `sweep`); without it, `effort_resolution`'s."""
    level, source = resolved or effort_resolution(model, agent)
    return (f"{EFFORT_LEVEL_TAG} agent={agent} group={kind_for(agent)} "
            f"model={model} level={level or 'none'} source={source}")


def fallback_for(role: str, model: str, repo: str | None = None) -> str | None:
    """The rung directly below `model` on `role`'s ladder, or None when it is
    the last rung or not on the ladder at all (DRE-3970). What a step hands the
    CLI as `--fallback-model` — read off the chosen ladder, never a literal.

    `repo` reads it off that project's walk (DRE-6634), the same walk `select`
    chose from, so the fallback and the capacity retry agree with it."""
    use_home()
    walk = ladder_for(role, repo)
    if model not in walk:
        return None
    at = walk.index(model)
    return walk[at + 1] if at + 1 < len(walk) else None


def builders(built_on) -> list[str]:
    """`built_on` as a list of distinct model ids, in the order given
    (DRE-7303): one id, the CLI's comma-joined `<a>,<b>`, or any iterable of
    ids. Blank entries drop out, and nothing at all is `[]`."""
    if not built_on:
        return []
    items = built_on.split(",") if isinstance(built_on, str) else built_on
    found = [m.strip() for m in items if isinstance(m, str) and m.strip()]
    return list(dict.fromkeys(found))


class NoReviewerLeft(Exception):
    """Every rung on a reviewer's walk built the change (DRE-7303). Nothing
    is chosen: the CLI prints this as one `::error::` line and exits
    non-zero, which fails the Select model step and leaves the pull request
    unmerged for a person to decide."""

    def __init__(self, role: str, built_on: list[str]):
        self.role = role
        self.built_on = list(built_on)
        super().__init__(
            f"build/review separation: this change was built on "
            f"{_and_list(self.built_on)}, which is every model on the {role}'s "
            "walk, so no reviewer is chosen")


def _and_list(ids: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    if len(ids) < 2:
        return "".join(ids)
    return ", ".join(ids[:-1]) + f" and {ids[-1]}"


def separated_walk(role: str, walk: list[str], built_on=None, built_on_unknown=False,
                   slug: str | None = None):
    """`(walk, separated)` — the walk a REVIEWER makes once the build/review
    separation has been applied, and the rungs it removed (DRE-3880,
    DRE-6785).

    `walk` is the reviewer's walk for that project — its Reviewers exception
    first, then the fleet's Reviewers ladder — and `slug` names the project,
    so the unknown case below reads that project's build walk.

    `built_on` is every model the card records as having BUILT the pull
    request in front of this reviewer — one id, a comma-joined list, or a
    list (`builders`, DRE-7303) — read off the card's own build lines
    (`build_models`). Each comes off the walk and the next model leads, with
    no written rule needed: the promise is that a pull request is never
    reviewed by a model that built it. A declared rule that names a barred
    model, and whose `reviewers_use` is on what is left, says which model
    leads instead. A reviewer never falls back onto a build model, even when
    every other model on its walk is unavailable: `select_with_reasons`
    returns the walk's last model, the note says the build model was skipped
    for separation, and the review fails loudly until another model returns.

    When EVERY rung on the walk built the change, the walk that comes back
    is empty and nothing is chosen (DRE-7303): `select_with_reasons` raises
    `NoReviewerLeft`, where it once fell back to the unseparated walk.

    `built_on_unknown` fails CLOSED: a card we could not read is not evidence
    the build ran on something else, so every model on the walk that also
    sits on that project's build walk comes off — except the walk's LAST
    rung, which stays whatever other walk it sits on, because every rung
    might have built it and the dispatch may not strand. On today's fleet
    that is `claude-opus-5-5`, the Builders' first rung, and the note says so.
    A group added from the console builds too (DRE-6834), so its walk for
    that project counts as a build walk here exactly as the Builders' does.
    No declared rule reorders what is left (DRE-7281): a rule names one
    builder, and this one is unknown, so the walk keeps its own order and a
    project's Reviewers exception that builds nothing still leads it.

    Roles the separation does not bind — the medic, every build role — walk
    their ladder untouched, and so does a reviewer looking at a build that ran
    on a model that is not on its walk.
    """
    rules = SEPARATION["rules"]
    if role not in set(SEPARATION["roles"]) | set(BACKSTOP_ROLES):
        return list(walk), []
    if built_on_unknown:
        builds = _build_models(KINDS, effective_ladders(CONFIG, slug))
        barred = {m for m in walk[:-1] if m in builds}
        rules = {}
    else:
        barred = set(builders(built_on)) & set(walk)
    if not barred:
        return list(walk), []
    # A walk whose every rung built the change comes back empty: there is no
    # reviewer to choose, and the caller says so rather than review on one.
    return _separate(list(walk), barred, rules)


def _kept_build_rung(walk: list[str], separated: list[str], built_on_unknown: bool,
                     slug: str | None) -> dict | None:
    """In the `built_on_unknown` case, the rung the reviewer kept although it
    also builds for that scope — the walk's last rung, which stays because
    nothing else was left (DRE-6785) — as `{"model", "builds_for"}`, or None.
    None too when a rung that builds nothing survived above it (DRE-7281):
    something else WAS left, and the note names it as a skip if it was
    passed over. `selection_note` writes the clause only for the chosen rung.

    `builds_for` is the project's slug when a build walk of its own is its
    own (it carries an exception for the Builders, or for a group added
    beside them — DRE-6834), else "the fleet"."""
    if not built_on_unknown or not separated:
        return None
    walks = effective_ladders(CONFIG, slug)
    builds = _build_models(KINDS, walks)
    kept = [m for m in walk if m in builds]
    if not kept or any(m not in builds for m in walk[:walk.index(kept[-1])]):
        return None
    own = any(walks.get(KINDS[kind]) != LADDERS.get(KINDS[kind])
              for kind in build_kinds(KINDS))
    scope = slug if slug and own else "the fleet"
    return {"model": kept[-1], "builds_for": scope}


def select_with_reasons(
    role: str = "engineer", *, repo=None, probe=None, clock=None, ladder=None,
    avoid=(), out_of_capacity=(), built_on=None, built_on_unknown=False,
) -> dict:
    """The full selection DECISION, not just the answer (DRE-2317).

    Returns::

        {"role":…, "kind": "workhorse"|"advisory", "ladder": [ids…],
         "model": chosen, "skipped": [{"model":…, "reason":…}, …],
         "separated": [ids…], "built_on_unknown": bool,
         "degraded": bool, "exhausted": bool,
         "project": slug|None, "exception": model|None, "repo": str|None}

    `repo` (DRE-6634) is a slug or an `owner/name`; `project` is the slug it
    resolved to and `exception` the model that project's entry puts first on
    this role's walk (`ladder_for`). `repo` echoes the value as given, stripped
    and None when empty, so the note can name one that resolved to nothing. An
    exception leading the walk is not a skip and not a degradation: the rung
    is the project's TOP, and anything skipped below it is reported as ever.
    Review separation narrows the project walk exactly as it narrows the fleet
    ladder. An explicit `ladder` overrides the config lookup, the project's
    exception with it.

    `skipped` lists every rung ABOVE the chosen one and why it was passed over.
    Recording the selection alone was never enough: a run that quietly dropped
    from the strongest model to the next rung looked identical to one that had
    the strongest model all along. That is the silent half of the 2026-08-09
    failure, and for an ADVISORY role it means a weakened critic nobody saw.

    `degraded` is True whenever anything above the chosen model was skipped.
    `exhausted` is True when NOTHING probed available and we fell through to the
    lowest rung rather than block the build.

    `avoid` names rungs to walk past WITHOUT probing — models the caller has
    evidence just died for this card (DRE-3824). The probe cannot see a refusal:
    in subscription mode raw /v1/messages answers 429 for every model, which
    reads "available", so a model refusing every run on a monthly spend limit
    kept being chosen. The caller reads the card's own `model-error:` marker and
    passes that model here. An avoided rung is a skip like any other — degraded,
    named in the note — and avoiding every rung still falls through to the
    lowest one rather than block the run.

    `out_of_capacity` (DRE-3970) names rungs this RUN has already seen refused
    for capacity — the classifier's `fell_from`. Walked past without probing,
    exactly like `avoid`, but with its own reason: nothing died on the card.

    `built_on` / `built_on_unknown` (DRE-3880) are the build/review separation,
    and they are NOT a skip: the rungs `separated_walk` removes never enter the
    walk, are reported in `separated` rather than `skipped`, and leave
    `degraded` alone. Falling off the top of a ladder is a run worth looking
    at; running the reviewer on a different model than the build did is the
    DESIGNED path, and a ::warning:: on every Sonnet-5 build would teach the
    fleet to ignore the warning that means a reviewer lost its model.
    `built_on` may name several models (DRE-7303) and the decision carries
    them, in the order given, as `built_on`. When they are every rung on the
    walk, nothing is chosen and `NoReviewerLeft` is raised.

    The home is read first (`use_home`, DRE-6939), and a home that could not
    be read makes the decision `degraded` too: the run is on the defaults in
    the code when somebody asked for the home's choices.
    """
    use_home()
    if probe is None:
        probe = _probe_real
    if clock is None:
        clock = time.monotonic
    given = repo.strip() if isinstance(repo, str) and repo.strip() else None
    project = resolve_repo_slug(given)
    explicit = _normalize_ladder(ladder)
    exception = None if explicit else _project_exception(role, project)
    walk = explicit or ladder_for(role, project)
    avoided = {m for m in (avoid or ()) if isinstance(m, str) and m}
    refused = {m for m in (out_of_capacity or ()) if isinstance(m, str) and m}
    where = {"project": project, "exception": exception, "repo": given}
    walk, separated = separated_walk(
        role, walk, built_on, built_on_unknown, slug=project)
    if not walk:
        raise NoReviewerLeft(role, builders(built_on))
    where["built_on"] = [] if built_on_unknown else builders(built_on)
    where["kept_build_rung"] = _kept_build_rung(walk, separated, built_on_unknown, project)

    skipped: list[dict[str, str]] = []
    for model in walk:
        if model in refused:
            skipped.append({"model": model, "reason": _SKIP_CAPACITY})
            continue
        if model in avoided:
            skipped.append({"model": model, "reason": _SKIP_DIED})
            continue
        available = _is_available(model, probe, clock)
        if available:
            return {
                "role": role,
                "kind": kind_for(role),
                "ladder": list(walk),
                "model": model,
                "skipped": skipped,
                "separated": separated,
                "built_on_unknown": bool(built_on_unknown),
                "degraded": bool(skipped) or _home_unreadable(),
                "exhausted": False,
                **where,
            }
        skipped.append(
            {
                "model": model,
                "reason": _SKIP_UNAVAILABLE if available is False else _SKIP_INCONCLUSIVE,
            }
        )

    # Nothing probed available — don't block the build. Fall through to the
    # last (lowest-ranked, broadest-availability) ladder model, and say so.
    return {
        "role": role,
        "kind": kind_for(role),
        "ladder": list(walk),
        "model": walk[-1],
        "skipped": skipped[:-1],
        "separated": separated,
        "built_on_unknown": bool(built_on_unknown),
        "degraded": True,
        "exhausted": True,
        **where,
    }


def selection_note(decision: Mapping, *, sweep_model: str | None = None,
                   sweep_line: str | None = None) -> str:
    """The one-line, human-readable record of a decision: which model ran and
    why anything above it was skipped.

    The planner sweep (DRE-9856) adds two things, and only through these
    keywords. `sweep_model` is the declared model a sweep arm runs instead of
    the ladder's choice: the note opens `model-policy: <sweep_model> chosen
    for <role> (<kind> kind) by the planner sweep — the ladder's own choice
    was <decision's model>` and goes on as the ladder's own note would, its
    `DEGRADED` prefix included — the prefix follows the ladder's choice, never
    the arm. `sweep_line` is the `planner-sweep:` line, appended as
    ` · <line>` before the home's clause.

    ONE line, always — it rides a `$GITHUB_OUTPUT` assignment and a Linear
    heartbeat comment, and a second line would break both.

    A degraded decision is prefixed `DEGRADED` so the workflow can turn it into
    a `::warning::` with a shell `case`. That prefix is the alert half of the
    policy: if an advisory role ever falls off the strongest model — because it
    is unavailable, or because an advisory budget was introduced and exhausted —
    the run says so out loud instead of shipping a quietly cheaper critic.

    The note ENDS with the home's clause (DRE-6939, `model_home.status_clause`)
    — ` · model-home: read`, or the unreadable one, which also opens the note
    `DEGRADED`. A home that is not set, or a process in which no choice
    function has run, adds nothing: the note is the one printed before the
    home.
    """
    model = decision.get("model")
    role = decision.get("role") or "agent"
    kind = decision.get("kind") or WORKHORSE_KIND
    head = "DEGRADED " if decision.get("degraded") or _home_unreadable() else ""
    if sweep_model:
        note = (f"{head}model-policy: {sweep_model} chosen for {role} ({kind} kind) "
                f"by the planner sweep — the ladder's own choice was {model}")
    else:
        note = f"{head}model-policy: {model} chosen for {role} ({kind} kind)"
    # The separation is recorded but is NOT a degradation (DRE-3880): it is
    # named here so a verdict can be traced to the model that wrote it, and it
    # never adds the DEGRADED prefix — see `select_with_reasons`.
    separated = list(decision.get("separated") or [])
    if separated:
        joined = ", ".join(separated)
        built = list(decision.get("built_on") or [])
        if decision.get("built_on_unknown"):
            note += (
                " — build/review separation: this build's model could not be "
                f"read, so the reviewer skips every model that also builds ({joined})"
            )
        elif len(built) > 1:
            # Several builders on the card (DRE-7303): name them all, since
            # one that is on no reviewer walk was still kept off.
            note += (
                " — build/review separation: this change was built on "
                f"{_and_list(built)}, so the reviewer uses "
                + ("neither" if len(built) == 2 else "none of them")
            )
        else:
            note += (
                f" — build/review separation: this build ran on {joined}, so "
                "the reviewer does not"
            )
        kept = decision.get("kept_build_rung")
        if isinstance(kept, Mapping) and kept.get("model") and kept["model"] == model:
            note += (
                f"; {kept['model']}, the walk's last rung, also builds for "
                f"{kept.get('builds_for') or 'the fleet'} and reviews this one "
                "because nothing else was left"
            )
    skipped = list(decision.get("skipped") or [])
    if skipped:
        note += " — skipped " + "; ".join(
            f"{s['model']} ({s['reason']})" for s in skipped
        )
    else:
        note += " — top of the ladder, nothing above it was skipped"
    if decision.get("exhausted"):
        note += " — no rung probed available; fell through to the lowest rung"
    note += _project_fragment(decision, kind)
    if sweep_line:
        note += f" · {sweep_line}"
    note += _home_clause()
    return " ".join(note.split())


# What an unresolved `--repo` value may echo into the note: the characters a
# slug or an `owner/name` is made of. The note rides a shell string, so a quote,
# a backtick or a `$` from the command line must never reach it.
_ECHO_SAFE = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-"
)


def _project_fragment(decision: Mapping, kind: str) -> str:
    """Exactly one of the four project fragments the note ends with (DRE-6634).
    An exception leading the walk is the project's top rung, so it never
    touches the `DEGRADED` prefix."""
    project = decision.get("project")
    exception = decision.get("exception")
    if project and exception:
        return f" — project {project}: exception {exception} leads the {kind} walk"
    if project:
        return f" — project {project}: no exception, fleet ladder"
    given = decision.get("repo")
    if isinstance(given, str) and given.strip():
        echo = "".join(c if c in _ECHO_SAFE else "?" for c in given.strip())
        return f" — project unknown ({echo}): fleet ladder"
    return " — project none: fleet ladder"


def select(
    role: str = "engineer", *, repo=None, probe=None, clock=None, ladder=None,
    avoid=(), out_of_capacity=(), built_on=None, built_on_unknown=False,
) -> str:
    """The model the next attempt should use: the first AVAILABLE model walking
    that agent's ordered ladder best→worst.

    `role` is an agent/role name of the home or the defaults (`engineer`,
    `planner`, `critic`, `verifier`, `medic`, …). Every build role is classified
    `workhorse` and walks that ladder; the advisory roles walk theirs and the
    planner walks the `judgement` one. An unrecognized name gets the workhorse
    ladder rather than an error.

    This is the answer only. `select_with_reasons()` returns the whole decision
    — including why each higher rung was skipped — and every workflow records
    that note; this wrapper stays for callers (and the console's vendored copy)
    that just want the id.

    `ladder` is an explicit ordered model id list to walk (best→worst),
    overriding the config lookup. The console passes the ladder it read from the
    registry so the SINGLE source of truth drives the order while this function
    provides the SINGLE shared walk. The kwarg lives here rather than in the
    console's vendored copy so that copy can be diffed against this file with no
    allowed exceptions — an exception is a hole a drift check cannot see
    through.

    `probe(model) -> bool` and `clock() -> float` are injectable; the defaults
    do a real minimal /v1/messages probe and use a monotonic clock. Degrade
    safely: a model is skipped only when CONFIRMED unavailable (or its probe is
    inconclusive); if nothing resolves available, fall through to the last
    (lowest, most-likely-up) known-good model rather than block the build or
    return a model just confirmed 404.

    `built_on` is the model the pull request under review was BUILT on, and
    `built_on_unknown` says we could not find out (DRE-3880). For a role the
    `review_separation` block binds — the critic and the verifier — the build
    model comes off that project's walk, so a pull request is never reviewed
    by the model that built it at any availability (DRE-6785). `built_on` may
    name every model the card records as building it (DRE-7303), and all of
    them come off; when that is the whole walk, `NoReviewerLeft` is raised
    and no model is returned. Every other role ignores both.

    `repo` is a slug or an `owner/name` (DRE-6634): that project's exception,
    when it has one for this role's kind, leads the walk. Nothing, or anything
    that names no project, is the fleet ladder.
    """
    use_home()
    return select_with_reasons(
        role, repo=repo, probe=probe, clock=clock, ladder=ladder, avoid=avoid,
        out_of_capacity=out_of_capacity, built_on=built_on,
        built_on_unknown=built_on_unknown,
    )["model"]


# --------------------------------------------------------------------------- #
# Heartbeat + is_error markers (preserved from DRE-1354)                       #
# --------------------------------------------------------------------------- #

def attributable(model) -> bool:
    """Whether a marker naming `model` counts as naming a model (DRE-6992):
    an id in `KNOWN_MODELS`, or one with a declared price.

    The home may name a model the defaults do not — the daily adoption's swap
    writes exactly that — and a death or an attempt on it must still read as
    that model, or every review of its builds runs as built on an unknown one.
    The prices are read only for an id outside `KNOWN_MODELS`, and at most
    once per process (`declared_prices` keeps what it read)."""
    if not isinstance(model, str) or not model:
        return False
    return model in KNOWN_MODELS or model in declared_prices()


def last_error_model(comment_bodies: list[str | None]) -> str | None:
    """The model id from the MOST RECENT is_error death marker, or None.

    `comment_bodies` is oldest→newest (Linear's natural order); we scan from the
    end so the latest death wins. Only an `attributable` model id counts.
    Retained so the board/console can attribute the last is_error death to a
    model."""
    for body in reversed(comment_bodies):
        for found in _ERROR_MARKER_RE.findall(body or ""):
            model = found.lower()
            if attributable(model):
                return model
    return None


def last_attempt_model(comment_bodies) -> str | None:
    """The model id from the MOST RECENT attempt heartbeat, or None (DRE-3880).

    This is where "what did the build run on?" is answered: the heartbeat is
    already written on every attempt, so the reviewer reads the build's model
    off the card rather than out of a second record that could disagree with
    it. Same shape as `last_error_model` — oldest→newest in, scanned from the
    end, and only an `attributable` model id counts, so an unrecognized payload
    reads as "we do not know" (which the caller fails CLOSED on) rather than as
    a model.

    A `model-error:` marker is NOT an attempt: a death says which model died,
    not which one the build that produced this diff ran on.
    """
    for body in reversed(list(comment_bodies or [])):
        for found in _ATTEMPT_MARKER_RE.findall(body or ""):
            model = found.lower()
            if attributable(model):
                return model
    return None


def build_models(comment_bodies) -> list[str]:
    """Every distinct model on a BUILD line, oldest first — or nothing when the
    thread holds no AUTHORING line (DRE-7303).

    A build line is `🧠 model-attempt: <model-id> — <role> agent starting`
    whose role is anything but `planner` and whose id is `attributable`; an
    authoring line is a build line whose role is not `fixer`. The reviewer
    keeps off every model here, not only the newest: once a fixer posts its
    own line, the newest names the fixer and hides who built the change.

    A fixer's line alone is not a record of who built the change — a
    hand-built card has no build line, and a fixer line on it would make it
    look known while its real author was not. So without an authoring line
    the answer is empty, and the caller passes `--built-on-unknown`. That
    includes a thread whose authoring line has fallen out of the dumped
    window: it fails closed.

    `last_attempt_model` still answers "the newest attempt" for its other
    readers; only `build-model` reads this."""
    models: list[str] = []
    authored = False
    for body in comment_bodies or []:
        for model, role in _BUILD_LINE_RE.findall(body or ""):
            if role == PLANNER_ROLE or not attributable(model):
                continue
            authored = authored or role != FIXER_ROLE
            if model not in models:
                models.append(model)
    return models if authored else []


def probe_build_models(repo: str | None, author: str | None, body: str | None) -> list[str]:
    """The models a harness probe's description names on a build line, read
    by `build_models` unchanged — or nothing unless the pull request is in
    `SANDBOX_REPO` and its author is the worker App (DRE-7618).

    Every real repo's reviewer is untouched: outside the sandbox, or from any
    other author, the answer is empty and the caller keeps
    `--built-on-unknown`."""
    if (repo or "").strip().lower() != SANDBOX_REPO.lower():
        return []
    if author not in PROBE_AUTHOR_LOGINS:
        return []
    return build_models([body])


def attempt_marker(model: str) -> str:
    """Marker recording which model an attempt used (the heartbeat)."""
    return f"{MARKER_PREFIX} {model}"


def error_marker(model: str) -> str:
    """Marker recording an is_error death and the model that died (counted
    toward the shared hold cap by dead_run.py — no 18× loops)."""
    return f"{ERROR_MARKER_PREFIX} {model}"


def _role_from_labels(labels: list[str]) -> str:
    low = [l.lower() for l in labels]
    if "agent:planner" in low:
        return "planner"
    if "agent:devops" in low:
        return "devops"
    if "agent:frontend" in low:
        return "frontend"
    return "engineer"


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #

def _fake_probe_from_env():
    """Test hook: if BUREAU_FAKE_AVAILABLE is set to a JSON map model->bool, the
    CLI uses it instead of the real network probe — so the CLI is exercisable in
    tests without hitting Anthropic."""
    import json

    raw = os.environ.get("BUREAU_FAKE_AVAILABLE", "").strip()
    if not raw:
        return None
    try:
        table = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(table, dict):
        return None
    return lambda m: bool(table.get(m, True))


def _build_model_from_thread(path: str) -> str | None:
    """The build's model out of a dumped comment thread, or None (DRE-3880).

    Reads the two shapes `linear_ops.py dump-comments` writes: a JSON array of
    bodies, and the `--with-authors` array of records. DEGRADES to None on a
    missing file, unreadable JSON or an unexpected shape — the caller's answer
    is then `--built-on-unknown`, which bars every reviewer rung that also
    builds but the walk's last, so a Linear outage costs a different reviewer
    and never a failed review job.
    """
    bodies = _thread_bodies(path)
    return last_attempt_model(bodies) if bodies is not None else None


def _build_models_from_thread(path: str) -> list[str]:
    """Every model on a build line of a dumped comment thread, oldest first
    (`build_models`, DRE-7303) — read exactly as `_build_model_from_thread`
    reads it, and empty wherever that one is None."""
    bodies = _thread_bodies(path)
    return build_models(bodies) if bodies is not None else []


def _thread_bodies(path: str) -> list | None:
    """The comment bodies of a thread `linear_ops.py dump-comments` wrote — a
    JSON array of bodies, or the `--with-authors` array of records — or None
    on a missing file, unreadable JSON or an unexpected shape."""
    import json

    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(data, list):
        return None
    return [
        entry if isinstance(entry, str)
        else entry.get("body") if isinstance(entry, Mapping)
        else None
        for entry in data
    ]


def main(argv: list[str]) -> int:
    """CLI for the workflows — the entry point every agent workflow calls.

      select [<agent>] [--explain-file <path>] [--avoid <model>]...
             [--out-of-capacity <model>]... [--fallback-file <path>]
             [--effort-file <path>] [--built-on <model>] [--built-on-unknown]
             [--repo <slug-or-owner/name>] [--card <DRE-N>] [--epic <DRE-N>]
                                   print the model the next attempt should use
                                   (reads the home once, DRE-6939, then walks
                                   that agent's ladder from the home or the
                                   defaults in the code, probes availability) and,
                                   with --explain-file, write the one-line
                                   selection note beside it. --avoid walks past
                                   a model this card's last attempt died on
                                   (DRE-3824), without probing it;
                                   --out-of-capacity walks past a model this
                                   run saw refused for capacity (DRE-3970);
                                   --fallback-file writes the rung below the
                                   chosen one (empty when there is none);
                                   --effort-file writes the effort level the
                                   CHOSEN model runs at for this agent — its
                                   group's, its own, or `high` for a held role
                                   (DRE-9756) — empty when the model declares
                                   none (DRE-4836), and prints one
                                   `effort-level:` line to stderr;
                                   --card <DRE-N> names the card the run is
                                   for (DRE-9757): while bureau-pipeline's own
                                   config/effort-sweep.json declares a sweep,
                                   a swept cohort's run on a `swept` card
                                   takes the declared level inside the window
                                   (source `sweep`), and one
                                   `effort-sweep: card=… cohort=… arm=…
                                   level=… model=… window=…` line goes to
                                   stderr after the `effort-level:` line, on
                                   any date (`scripts/effort_sweep.py`); and
                                   with --card one `untrusted-tags:
                                   card=<DRE-N> state=<on|off>` line goes to
                                   stderr as the LAST line `select` prints,
                                   with or without --effort-file — whether
                                   the untrusted-text tags were on for the
                                   run (DRE-9851; `scripts/untrusted_tags.py`
                                   `active()`); a switch it refuses prints one
                                   ::warning:: in its place;
                                   --epic <DRE-N> names the epic a `planner`
                                   run is for (DRE-9856), and is read for no
                                   other agent: while bureau-pipeline's own
                                   config/planner-sweep.json declares an open
                                   window, the epic's arm decides the run —
                                   `held` selects as today, any other arm
                                   runs the declared model at the arm's level
                                   (source `planner-sweep`) and writes the
                                   ladder's own choice as the fallback — and
                                   one `planner-sweep: epic=… arm=…
                                   sweep_model=… model=… level=… walk=…
                                   window=open` line goes to stderr after the
                                   `effort-level:` line and rides the note
                                   (`scripts/planner_sweep.py`);
                                   --built-on names the models the pull request
                                   under review was BUILT on, joined with
                                   commas (DRE-7303), and every one is barred;
                                   --built-on-unknown says we could not find
                                   out, which fails closed (DRE-3880). When
                                   the barred models are every rung on the
                                   walk, nothing is chosen: stdout stays
                                   empty, one ::error:: line goes to stderr
                                   and the exit is 1;
                                   --repo names the project — a repo-map slug
                                   or an `owner/name` such as
                                   $GITHUB_REPOSITORY — whose exception leads
                                   the walk, and --fallback-file reads that
                                   same walk (DRE-6634)
      effort <model>               print the effort level that model runs at,
                                   or NOTHING when it declares none (DRE-4836).
                                   Exit 0 either way: the caller writes
                                   `effort_arg=${EFFORT:+--effort $EFFORT}`, so
                                   an empty answer is "pass no argument"
      build-model <comments.json>  print every model on a build line of the
                                   card's thread, oldest first, joined with
                                   commas (`build_models`, DRE-7303) — the JSON
                                   array `linear_ops.py dump-comments` writes.
                                   A thread with no authoring line prints
                                   NOTHING, and so does an unreadable one; both
                                   exit 0: the caller's answer is then
                                   --built-on-unknown, which is the fail-closed
                                   one, so a Linear blip must not fail the job
      probe-build-model --repo <owner/name> --author <login> <body-file>
                                   print every model on a build line of a
                                   cardless pull request's description, joined
                                   with commas (DRE-7618) — and NOTHING unless
                                   --repo is SANDBOX_REPO, --author is one of
                                   PROBE_AUTHOR_LOGINS and the file reads.
                                   Exit 0 either way, for the reason
                                   build-model gives
      role-of <label,label,...>    print engineer|planner|devops|frontend from
                                   a card's labels

    `select` probes the live API using the CLAUDE token in the env. `<agent>` is
    an agent name of the home or the defaults (`engineer`, `planner`,
    `critic`, `verifier`, `medic`, `fixer`, `repairer`, …); an unknown name
    walks the workhorse ladder.

    STDOUT IS ONLY THE MODEL ID — every workflow does `MODEL=$(… select …)`.
    The note (which model ran, and why anything above it was skipped) goes to
    the `--explain-file` path and to stderr, so adding it can never corrupt the
    captured id. The home's tagged line (`model-home: …`) goes to stderr
    before it, printed by the reader when the first choice is asked for. A degraded selection's note starts with `DEGRADED`, which is
    what the workflows turn into a `::warning::`."""
    if not argv:
        print(
            "usage: model_fallback.py select [<agent>] [--explain-file <path>] "
            "[--built-on <model>|--built-on-unknown] [--repo <slug-or-owner/name>] "
            "| build-model <comments.json> "
            "| probe-build-model --repo <owner/name> --author <login> <body-file> "
            "| role-of <labels>"
        )
        return 2
    cmd, *rest = argv
    if cmd == "role-of":
        labels = (rest[0] if rest else "").split(",")
        print(_role_from_labels([l.strip() for l in labels if l.strip()]))
        return 0
    if cmd == "build-model":
        print(",".join(_build_models_from_thread(rest[0] if rest else "")))
        return 0
    if cmd == "probe-build-model":
        repo = author = path = None
        pending = list(rest)
        while pending:
            arg = pending.pop(0)
            if arg == "--repo":
                repo = pending.pop(0) if pending else None
            elif arg == "--author":
                author = pending.pop(0) if pending else None
            else:
                path = arg
        try:
            body = Path(path).read_text(encoding="utf-8") if path else None
        except (OSError, ValueError):
            body = None
        if body is not None:
            print(",".join(probe_build_models(repo, author, body)))
        return 0
    if cmd == "effort":
        print(effort_for(rest[0] if rest else "") or "")
        return 0
    if cmd == "select":
        explain_path = None
        avoid: list[str] = []
        refused: list[str] = []
        fallback_path = None
        effort_path = None
        built_on = None
        built_on_unknown = False
        repo = None
        card = None
        epic = None
        args: list[str] = []
        pending = list(rest)
        while pending:
            arg = pending.pop(0)
            if arg == "--explain-file":
                explain_path = pending.pop(0) if pending else None
            elif arg == "--avoid":
                avoid.append(pending.pop(0) if pending else "")
            elif arg == "--out-of-capacity":
                refused.append(pending.pop(0) if pending else "")
            elif arg == "--fallback-file":
                fallback_path = pending.pop(0) if pending else None
            elif arg == "--effort-file":
                effort_path = pending.pop(0) if pending else None
            elif arg == "--built-on":
                built_on = pending.pop(0) if pending else None
            elif arg == "--built-on-unknown":
                built_on_unknown = True
            elif arg == "--repo":
                repo = pending.pop(0) if pending else ""
            elif arg == "--card":
                card = (pending.pop(0) if pending else "").strip() or None
            elif arg == "--epic":
                epic = (pending.pop(0) if pending else "").strip() or None
            else:
                args.append(arg)
        # Ignore a legacy comments-file 2nd arg if the workflow still passes one
        # — selection no longer reads card history; availability drives it.
        role = args[0] if args else "engineer"
        clear_availability_cache()
        try:
            decision = select_with_reasons(
                role, repo=repo, probe=_fake_probe_from_env(), avoid=avoid,
                out_of_capacity=refused, built_on=built_on,
                built_on_unknown=built_on_unknown,
            )
        except NoReviewerLeft as exc:
            # Nothing on stdout: the step's `MODEL=$(… select …)` takes the
            # non-zero exit and fails, and this line is its annotation.
            print(f"::error::{exc}", file=sys.stderr)
            return 1
        # The planner sweep (DRE-9856): only for the planner, only with
        # --epic, never --card; imported only there — see `_planner_sweep`.
        planner = (_planner_sweep(epic, decision["model"], repo, [*avoid, *refused])
                   if epic and role == "planner" else None)
        swept = bool(planner and planner["swept"])
        model = planner["model"] if planner else decision["model"]
        note = selection_note(
            decision, sweep_model=model if swept else None,
            sweep_line=planner["line"] if planner else None)
        print(model)
        print(note, file=sys.stderr)
        if explain_path:
            try:
                with open(explain_path, "w") as fh:
                    fh.write(note + "\n")
            except OSError as exc:  # a note we cannot write must not kill a run
                print(f"model_fallback: could not write {explain_path} ({exc})",
                      file=sys.stderr)
        if fallback_path:
            try:
                with open(fallback_path, "w") as fh:
                    # A sweep arm's fallback is the ladder's own choice, so
                    # a refusal falls to today's planner (DRE-9856).
                    below = (planner["fallback"] if swept
                             else fallback_for(role, model, repo))
                    fh.write((below or "") + "\n")
            except OSError as exc:  # same rule as the note
                print(f"model_fallback: could not write {fallback_path} ({exc})",
                      file=sys.stderr)
        # The effort sweep (DRE-9757): only with --card, and imported only
        # there, as `model_home` is — see `_effort_sweep`.
        sweep = _effort_sweep(role, model, card) if card else None
        if effort_path:
            # The level of the model actually CHOSEN, never the ladder's top:
            # a run that fell to another rung takes that rung's level, which
            # is none for a model `effort` does not name (DRE-4836). The
            # level itself is this agent's group's, its own, or `high` for a
            # held role (DRE-9756), and the one `effort-level:` line says
            # which answered — `sweep` when the effort sweep set it (DRE-9757),
            # `planner-sweep` when a planner-sweep arm did (DRE-9856): the
            # arm's level, written even when it is `high`, and no second
            # level for the fallback model.
            if swept:
                resolved = (planner["level"], planner["source"])
            elif sweep:
                resolved = sweep[:2]
            else:
                resolved = effort_resolution(model, role)
            try:
                with open(effort_path, "w") as fh:
                    fh.write((resolved[0] or "") + "\n")
            except OSError as exc:  # same rule as the note
                print(f"model_fallback: could not write {effort_path} ({exc})",
                      file=sys.stderr)
            print(effort_level_line(role, model, resolved), file=sys.stderr)
        if sweep:
            print(sweep[2], file=sys.stderr)
        if planner:
            print(planner["line"], file=sys.stderr)
        # Whether the untrusted-text tags were on (DRE-9851, placed by
        # DRE-9930): only with --card, imported only there, and always the
        # LAST line `select` prints — see `_untrusted_tags_line`.
        if card:
            tags = _untrusted_tags_line(card)
            if tags:
                print(tags, file=sys.stderr)
        return 0
    print(f"unknown command {cmd!r}")
    return 2


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
