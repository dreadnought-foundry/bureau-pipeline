#!/usr/bin/env python3
"""Card-validation gate at the start lanes (DRE-1405, DRE-7110) — FIX-FIRST.

A card is clean to start its build only if it has BOTH:
  1. a resolvable repo — the `repo:<slug>` LABEL is the canonical source of
     truth (DRE-1699); a legacy `**Repo:** <slug>` frontmatter line is still
     ACCEPTED as a deprecated fallback so pre-label cards keep routing, but new
     cards should carry the label only; and
  2. an agent-role label — any `agent:*` label (engineer, planner, qa-reviewer,
     devops, … — checked by prefix, not an enumerated list).

When a card reaches a start lane malformed, the gate REPAIRS it in place
rather than bouncing (the original behavior). The start lanes are
`lane_contract.START_LANES` (DRE-7105): the old start lane before the flip, In
Progress after it, where the sweep has already moved a promoted card — so nothing the gate
does depends on which lane promoted the card. It:
  1. infers the agent role label (title `[EPIC]` or has children → agent:planner,
     else agent:engineer) and adds it;
  2. infers the repo deterministically — from an `initiative:<x>` label,
     validated against the real-repo set VALID_SLUGS — and adds the
     `repo:<slug>` LABEL (and ONLY the label, DRE-1699 — it no longer prepends
     the deprecated `**Repo:**` stamp).
On a successful repair the card PROCEEDS (no bounce) and gets a 🔧 comment.
It is BOUNCED to Planning ONLY when the repo cannot be inferred (no initiative
label that names a repo) or the inference yields a slug that isn't a real repo —
the one case where a fix would be a wrong-repo guess. See infer_repo / VALID_SLUGS for the
mapping (mirrors the relay's REPO_MAP, single source).

One other card is stopped, and before any repair: an EPIC in the old start
lane, `epic_todo_gate.TODO` (DRE-5319).
Nothing builds an epic, so the gate carries it to `epic_todo_gate`'s lane — In
Progress when it came from there, Planning otherwise — posts the
`epic-not-todo` refusal, emits bounced=true and repairs no label. See
`_carried_epic`.

And one is skipped in a start lane other than that one (DRE-7110): an epic on the
evidence, or an `agent:planner` card whose shape stamp is not `one-off`.
`plan.yml` runs this gate on every planner dispatch, the CEO's approval of an
epic into In Progress among them, and that run must not treat the epic as a
build card. See `_approved_epic`.

The initiative label is the ONE route, and there is deliberately nothing behind
it (DRE-2874). A second route used to read the prefix of the card's Linear
project name — "Bureau: Console" → agent-bureau — which made a product's
identity a substring of a display name anyone can rename, and seven of twenty
projects had a prefix that routed nowhere. A card the label cannot place is
bounced with the label it needs named, which is a fix its author can make.

One card gets past that bounce: a card carrying the operator's `break-glass`
marker (DRE-2737). The bypass is recorded on the card and counted rather than
undone, and the card owes the classification it skipped once its work merges —
see scripts/break_glass.py, which owns the whole mechanism.

The relay (cloud/relay/lambda_function.py in agent-bureau) has only a GitHub App
token and cannot write to Linear, so the repair lives here, in the workflows
that carry LINEAR_API_KEY. `missing()` / `infer_agent_label()` / `infer_repo()`
are the no-I/O core (unit-tested directly); `cmd_gate()` re-reads the card's LIVE
Linear state and only ever acts while the card is still in a start lane or
Triage — a card already past them (In Review/Done/…) is never touched.

CLI:
  gate <DRE-N>   exit 0 always; prints `bounced=true` / `bounced=false` to
                 $GITHUB_OUTPUT (and stdout) so the workflow can skip the build.
  check-children <EPIC>
                 read-only post-plan sweep (DRE-1715): runs `missing()` — the
                 SAME validation core the gate uses — over EVERY child of an
                 epic, in WHATEVER state (children are created in the queue,
                 `Queued` under either of its names, which the gate path
                 deliberately leaves alone). Exit 0 iff every child
                 carries a resolvable repo + an agent:* role and a non-placeholder
                 body; exit 1 listing the offenders otherwise, so plan.yml fails
                 the plan before it completes rather than shipping a broken child
                 the operator must hand-repair.

Auth: LINEAR_API_KEY env var (shared with linear_ops.py).
"""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404 — fixed-arg `gh api` read, shell=False
import sys
from pathlib import Path

import break_glass
import dead_run  # the hold label has ONE definition (dead_run.HOLD_LABEL)
import epic_todo_gate  # ONE rule: an epic is never put in Todo (DRE-5316)
import lane_contract  # the start lanes the gate reads (DRE-7105, DRE-7110)
import planning_route  # the one-off shape's name
import routing_verdict  # ONE tolerant read of the shape stamp

# IMPORTANT: this regex MUST stay in lockstep with the relay's _card_repo_slug
# (cloud/relay/lambda_function.py in agent-bureau) so routing and validation
# agree on what a repo frontmatter line is. They are separate deployables (a
# Lambda and a workflow script) and cannot share a module — duplicate, don't
# drift. Same fenced-code-strip + anchored + case-insensitive form.
_REPO_RE = re.compile(
    r"^\*\*Repo:\*\*\s*([a-z0-9._/-]+)\s*$", re.MULTILINE | re.IGNORECASE
)
_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)

# What's missing, in the exact words the bounce comment shows the CEO.
_REPO_LABEL = "repo:"
_AGENT_PREFIX = "agent:"
WANT_REPO = "repo: label (or legacy **Repo:** line)"
WANT_AGENT = "agent: role label"
WANT_KNOWN_REPO = "repo: label naming a known repo"

# A card title may name its repo as a `<slug>: …` prefix (`bureau-pipeline: …`,
# `portico: …`). ANCHORED at the start, like every other title convention the
# routing vocabulary reads (config/routing-verdicts.json `title_conventions`) —
# a slug mentioned mid-title is prose about a repo, not a claim about the card.
_TITLE_REPO_RE = re.compile(r"^\s*([a-z0-9][a-z0-9._-]*)\s*:", re.IGNORECASE)


def _repo_label_slugs(labels: list[str]) -> list[str]:
    """Every `repo:<slug>` label's slug, lowercased and owner-stripped — the
    same normalization `reconcile.card_repo` routes on, so validation and
    routing can never disagree about what a card's slug is."""
    out: list[str] = []
    for l in labels or []:
        low = l.lower()
        if low.startswith(_REPO_LABEL):
            slug = low[len(_REPO_LABEL):].strip().rsplit("/", 1)[-1]
            if slug:
                out.append(slug)
    return out


def unknown_repo_slugs(labels: list[str], known: set[str] | None = None) -> list[str]:
    """Every `repo:<slug>` label whose slug is not a real repo (DRE-2681).

    VALID_SLUGS used to be applied ONLY to slugs the gate INFERRED, so a card
    labelled `repo:nonsense` passed validation — including at the planner's
    create seam, which is where it costs a round trip. The relay does catch it,
    late and loudly (`_escalate_unknown_slug` comments with the bad value and
    the full valid set, then parks the card), so catching it at intake saves a
    round trip; it is not a new safety property.

    `known` overrides the routing map for one call — the seam the stale-pin
    deferral in cmd_gate uses (see canonical_rail_slugs).
    """
    valid = VALID_SLUGS if known is None else known
    return [s for s in _repo_label_slugs(labels) if s not in valid]


def _has_repo(description: str, labels: list[str], known: set[str] | None = None) -> bool:
    # Canonical form (DRE-1699): a repo:<slug> LABEL naming a REAL repo. A
    # non-empty slug used to be the whole test, which is how `repo:nonsense`
    # got through (DRE-2681).
    valid = VALID_SLUGS if known is None else known
    if any(s in valid for s in _repo_label_slugs(labels)):
        return True
    # DEPRECATED fallback: a legacy `**Repo:** <slug>` frontmatter line, kept
    # only so pre-label cards still validate/route. Ignores fenced code blocks
    # (avoids the doc-example false positive the relay guards against).
    stripped = _FENCE_RE.sub("", description or "")
    return _REPO_RE.search(stripped) is not None


def title_repo_slug(title: str) -> str | None:
    """The repo slug a card's title claims as its `<slug>: …` prefix, or None.

    Only a KNOWN slug counts (VALID_SLUGS — the same set every other repo
    question here is answered from). `PROOF: …`, `DEMO: …` and
    `SIGN-OFF (OPERATOR): …` are title conventions, not repos, and most cards
    open with an ordinary word before a colon or no colon at all — reading any
    of those as a repo claim would refuse most of the board. (`DEMO: …` is a
    HISTORICAL convention since DRE-3669 — the planner files no demo card —
    named here because cards planned before 2026-09-12 still carry it.)
    """
    m = _TITLE_REPO_RE.match(title or "")
    if not m:
        return None
    slug = m.group(1).lower()
    return slug if slug in VALID_SLUGS else None


def repo_title_mismatch(title: str, labels: list[str]) -> str | None:
    """The card names one repo in its title and a DIFFERENT one in its
    `repo:` label — the problem, with both halves quoted, or None (DRE-3278).

    The planner writes the repo twice: once as the title prefix its brief tells
    it to use, once as the label that actually routes the card. Nothing compared
    them, so DRE-3275 was filed `bureau-pipeline: …` (where both its files live)
    carrying `repo:agent-bureau`, inherited from its epic — a build run
    dispatched at a repo that does not contain the files the card names.

    ANY matching `repo:` label clears it: a child that inherited its epic's repo
    AND carries its own names the right one, and which of two labels routes is a
    different question this check must not answer by refusing the card. An
    ABSENT label is `missing()`'s WANT_REPO — reporting the same gap twice in
    two vocabularies gives the author a fix that is not one.
    """
    named = title_repo_slug(title)
    if named is None:
        return None
    labelled = _repo_label_slugs(labels)
    if not labelled or named in labelled:
        return None
    return (
        f"title names repo {named!r} but the card is labelled "
        + ", ".join(f"repo:{s}" for s in labelled)
        + f" — title: {(title or '').strip()!r}. A card's `repo:` label is the "
        "repo its FILES live in (standards/card-quality.md); fix whichever of "
        "the two is wrong."
    )


# The label pair that says "a person finishes this by hand and there is no code
# in it" (standards/card-quality.md). `needs-human` is the SAME word the
# pipeline stamps as its hold label, so it is read from the module that owns
# that label; `no-code` is a literal here because `linear_ops` (which carries
# the other copy, NO_CODE_LABEL) imports this module lazily and the pure core
# must import without it — tests/test_needs_human_requires_no_code.py pins the
# two copies to each other.
NEEDS_HUMAN_LABEL = dead_run.HOLD_LABEL  # "needs-human"
NO_CODE_LABEL = "no-code"


def needs_human_without_no_code(labels: list[str]) -> str | None:
    """The card is filed as a human's to finish (`needs-human`) without saying
    there is no code in it (`no-code`) — the problem, with both labels named
    and the rule cited, or None (DRE-3512).

    `needs-human` REQUIRES `no-code`: a card claiming a person finishes it by
    hand may not also describe a diff. The standard pairs the two everywhere it
    names such a card, and the console offers a one-click hand-completion on
    what it reads as one — on 2026-09-09 that was two ordinary build cards,
    DRE-3356 and DRE-3357, marked Done unbuilt. `no-code` alone is ordinary
    (it rides on every standards card); only the other half is the claim.

    Judged at the create seam ONLY (`linear_ops._reject_unless_creatable`),
    where the label can mean nothing but what the planner meant by it. Not in
    `missing()` and not in `child_problems()`: both read cards already on the
    board, and there the same word is the pipeline's own hold — the stranded
    watchdog, the turn-cap park and the fix loop stamp `dead_run.HOLD_LABEL` on
    cards that describe a diff by design (which is exactly how those two cards
    came to wear it). Refusing that would bounce a held build card to Planning
    at the start gate, or fail a re-plan over a child the turn cap parked.
    `plan_seam._OBSERVATION_LABELS` reads the pair for the same reason.
    """
    low = {str(l).strip().lower() for l in labels or []}
    if NEEDS_HUMAN_LABEL not in low or NO_CODE_LABEL in low:
        return None
    return (
        f"labelled '{NEEDS_HUMAN_LABEL}' without '{NO_CODE_LABEL}' — a card a "
        f"person finishes by hand carries both (`{NEEDS_HUMAN_LABEL}` requires "
        f"`{NO_CODE_LABEL}`, standards/card-quality.md), and a card that "
        f"describes a diff carries neither. Add '{NO_CODE_LABEL}' if an operator "
        f"does this, or drop '{NEEDS_HUMAN_LABEL}' if an agent builds it."
    )


def _has_agent_label(labels: list[str]) -> bool:
    return any(l.lower().startswith(_AGENT_PREFIX) for l in labels)


def missing(
    description: str,
    labels: list[str],
    *,
    known_slugs: set[str] | None = None,
) -> list[str]:
    """Return the list of missing requirements (empty list == clean card).

    A `repo:` label that names something that is not a real repo reports
    WANT_KNOWN_REPO, not WANT_REPO — a wrong label and an absent one are
    different facts with different fixes, and only the first can be repaired by
    a human editing the value they already chose (DRE-2681). `known_slugs`
    overrides the routing map for one call (the stale-pin deferral seam).

    THERE IS NO `initiative:*` REQUIREMENT, and there never was a reason for one
    (DRE-2874). An opt-in switch used to add one for the post-plan child sweep
    and the planner's create seam, on the belief that promotion is scoped to an
    initiative. It is not: `reconcile.promote_ready` gates on a card's
    `blockedBy` relations, its `repo:` label and its parent epic's state (or, for
    a parentless card, its routing verdict) — `reconcile.py` never reads the
    label, and names an initiative only in the shadow of the automatic epic
    start, which promotes nothing (DRE-9951). What the switch actually did was RAISE at the
    create seam and refuse the child, so it would have failed every
    `cmd_subissue` call the day the `initiative:*` labels were culled. The label
    is still read, in exactly one place: `infer_repo`, as the one route to a repo
    for a card carrying no `repo:` label.
    """
    labels = labels or []
    out: list[str] = []
    if unknown_repo_slugs(labels, known_slugs):
        out.append(WANT_KNOWN_REPO)
    elif not _has_repo(description, labels, known_slugs):
        out.append(WANT_REPO)
    if not _has_agent_label(labels):
        out.append(WANT_AGENT)
    return out


# --- Fix-first inference (DRE-1405 extension) --------------------------------
#
# When a card reaches a start lane malformed, the gate REPAIRS it in place rather than
# bouncing — bouncing only when the repo cannot be inferred deterministically
# (the one case a fix would be a wrong-repo guess). The inference below is the
# pure, no-I/O core; cmd_gate applies it and writes the labels/description.

# --- Routing snapshot: derive VALID_SLUGS + the prefix map, never enumerate ---
#
# The valid-slug set and the project-prefix map are DERIVED from the SAME
# canonical routing snapshot the relay reads (DRE-1624/1627/1628): the relay's
# source of truth is the SSM parameter /bureau/relay/repo-map, seeded from and
# mirrored by config/repo-map.json. The gate runs in GitHub Actions WITHOUT AWS
# creds (and bureau-pipeline is checked out as a public repo with no token to
# read agent-bureau's PRIVATE snapshot), so it cannot read SSM at runtime.
# Instead we BUNDLE the snapshot as config/repo-map.json in THIS repo (the
# "published JSON" read path) and derive both structures from it — so onboarding
# a customer is a data write to the snapshot, not a two-line code edit here, and
# the relay and the gate stay byte-aligned by reading the same shape.
#
# Lockstep is STRUCTURAL: test_repo_map_snapshot.py asserts the derived
# structures equal the bundled snapshot (and that the bundled snapshot is a
# superset of the documented aliases), so a hand-edit that drifts from the
# snapshot fails CI rather than routing one way and validating another.

_SNAPSHOT_PATH = Path(__file__).resolve().parent.parent / "config" / "repo-map.json"

# Last-known-good fallback: the snapshot bundled at the time of this commit. The
# derive reads the on-disk snapshot first (so onboarding is a data edit); this
# literal is used ONLY if that file is missing/unreadable/empty, so the gate
# never hard-fails CI on a transient read error — it degrades to the last-known
# slug set. The divergence test pins this literal to the on-disk snapshot, so it
# can't silently rot.
#
# GENERATED REGION: do not hand-edit the literal. Edit config/repo-map.json,
# then run `python3 scripts/sync_fallback_map.py` to regenerate it (`--check`
# in CI fails if the two drift). The marker phrases below are the same ones
# agent-bureau's scripts/sync_repo_mirrors.py splices on, so its onboarding
# tool can update this region cross-repo.
# --- BEGIN generated repo mirror (from config/repo-map.json) ---
_FALLBACK_REPO_MAP = {
    "atlas": "EveryBite/atlas",
    "deltasolv": "DeltaSolv/deltasolv",
    "agent-bureau": "dreadnought-foundry/agent-bureau",
    "agent-bureau-demo": "dreadnought-foundry/agent-bureau-demo",
    "bureau-pipeline": "dreadnought-foundry/bureau-pipeline",
    "portico": "dreadnought-foundry/portico",
    "foundry": "dreadnought-foundry/foundry",
    "handover-sandbox": "dreadnought-foundry/handover-sandbox",
    "pause-sandbox": "dreadnought-foundry/pause-sandbox",
    "onboard-sandbox-6": "dreadnought-foundry/onboard-sandbox-6",
    "deploy-trial": "dreadnought-foundry/deploy-trial",
    "onboard-sandbox-7": "dreadnought-foundry/onboard-sandbox-7",
    "deploy-trial-sandbox": "dreadnought-foundry/deploy-trial-sandbox",
    "drydock": "dreadnought-foundry/drydock",
    "quartermaster": "dreadnought-foundry/quartermaster",
    "test-sandbox-trial": "dreadnought-foundry/test-sandbox-trial",
    "bridge": "dreadnought-foundry/bridge",
}
# --- END generated repo mirror ---


def _load_repo_map() -> dict[str, str]:
    """The slug → "owner/repo" routing snapshot, read from the bundled
    config/repo-map.json. Falls back to the last-known-good literal above when
    the file is missing/unreadable/empty/malformed, logging to stderr — so the
    gate degrades gracefully instead of hard-failing CI on a transient read."""
    try:
        parsed = json.loads(_SNAPSHOT_PATH.read_text())
        if isinstance(parsed, dict) and parsed:
            return parsed
        print(
            f"validate_card: routing snapshot {_SNAPSHOT_PATH} empty/not-a-dict; "
            "using last-known-good fallback",
            file=sys.stderr,
        )
    except Exception as exc:  # missing / unreadable / malformed JSON
        print(
            f"validate_card: could not read routing snapshot {_SNAPSHOT_PATH} "
            f"({exc}); using last-known-good fallback",
            file=sys.stderr,
        )
    return dict(_FALLBACK_REPO_MAP)


_REPO_MAP = _load_repo_map()

# The real repos the bureau pipeline serves — the SINGLE source of truth for a
# valid repo slug, DERIVED as the routing snapshot's keys (DRE-1624/1626).
# Mirrors the relay's REPO_MAP keys (cloud/relay/lambda_function.py
# `_infer_slug`: `valid_slugs = set(_repo_map())`). Inference must never resolve
# a slug that isn't here — better to bounce than build on a repo that doesn't
# exist; onboarding a repo adds it to the snapshot, no edit here.
VALID_SLUGS = set(_REPO_MAP)

# Initiative-label slug → repo slug. The mapping is identity EXCEPT the one
# documented alias: the Agent Bureau initiative carries the `initiative:bureau`
# label, whose repo is `agent-bureau` (the label slug ≠ the repo slug). Every
# other initiative's label slug equals its repo slug. We keep this as an alias
# table (not an enumeration) so an unknown/typo'd initiative resolves to its own
# slug and is then rejected by the VALID_SLUGS guard — never silently dropped.
# Byte-aligned with the relay's _INITIATIVE_ALIAS.
_INITIATIVE_ALIAS = {"bureau": "agent-bureau"}

# Initiatives that name no single repo, so identity must not apply (DRE-7075).
# `initiative:foundry` tags the whole Dreadnought Foundry initiative, which
# spans several products — and `foundry` is also the studio's build repo,
# which joins the routing map when DRE-7076 onboards it. From then on, without
# this set every card carrying the initiative label alone would be auto-fixed
# to `repo:foundry` and built there. Such a label is skipped, so a
# card that names nothing else is bounced for its repo, never guessed at.
_NON_REPO_INITIATIVES = frozenset({"foundry"})

# There is no second alias table here, and its absence is deliberate (DRE-2874).
# A map from a Linear project's NAME prefix ("Bureau: Console" → agent-bureau)
# used to sit beside this one and feed a second inference route. It is gone with
# the route: routing on a display name makes a product's identity a substring of
# something anyone can rename, and seven of twenty projects carried a prefix
# that resolved to no repo at all. The relay's byte-aligned twin is deleted in
# DRE-2875, in agent-bureau.

_INITIATIVE_PREFIX = "initiative:"

# The canonical routing snapshot: config/repo-map.json at bureau-pipeline@main,
# the published mirror of the relay's SSM map (public repo, raw read needs no
# scopes). ONE literal for one fact — reconcile.py reads the same endpoint for
# the same reason (DRE-2260) and imports it from here rather than restating it.
CANONICAL_SNAPSHOT_ENDPOINT = (
    "repos/dreadnought-foundry/bureau-pipeline/contents/config/repo-map.json?ref=main"
)


def canonical_rail_slugs() -> set[str] | None:
    """The slug set of the canonical snapshot at bureau-pipeline@main, or None
    when it can't be read/parsed.

    Fleet repos run PINNED checkouts, so THIS checkout's bundled snapshot can
    predate a repo's onboarding — a pinned gate cannot tell "not a real repo"
    from "onboarded after my pin". Calling the second one unknown is what parked
    nine live cards under DRE-2260, so the gate confirms here before it claims a
    slug is unknown. Never collapses to an empty set, which would read as
    "nothing is on the rail" and bounce everything.
    """
    try:
        p = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
            ["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
             CANONICAL_SNAPSHOT_ENDPOINT],
            capture_output=True, text=True, check=False,
        )
        if p.returncode != 0:
            print(
                f"validate_card: canonical snapshot unreadable (rc={p.returncode}): "
                f"{(p.stderr or '').strip()[:200]}",
                file=sys.stderr,
            )
            return None
        parsed = json.loads(p.stdout)
    except Exception as exc:  # gh missing, timeout, malformed JSON
        print(f"validate_card: canonical snapshot unreadable ({exc})", file=sys.stderr)
        return None
    return set(parsed) if isinstance(parsed, dict) and parsed else None


def infer_agent_label(title: str, has_children: bool, labels: list[str]) -> str:
    """The agent role label a card should carry if it has none.

    A card is an epic (→ agent:planner) when its title contains `[EPIC]` OR it
    has child issues; otherwise it's implementation work (→ agent:engineer).
    """
    t = (title or "").lower()
    if "[epic]" in t or has_children:
        return "agent:planner"
    return "agent:engineer"


def infer_repo(labels: list[str]) -> tuple[str | None, str | None]:
    """Deterministically infer a repo slug for a card lacking one.

    Returns (slug, source) where source describes where the slug came from for
    the auto-fix comment, or (None, None) when the repo cannot be inferred.

    ONE route (rule 2 of DRE-1405, narrowed by DRE-2874): an `initiative:<x>`
    label, aliased bureau→agent-bureau and identity otherwise. An initiative in
    `_NON_REPO_INITIATIVES` names no single repo and is skipped (DRE-7075):
    `initiative:foundry` must not resolve to the `foundry` repo that will share
    its slug once DRE-7076 onboards it. The card's Linear
    project name used to be a second route and is not read here any more — see
    the note above `_INITIATIVE_PREFIX`. Labels, and only labels, decide.

    The returned candidate is NOT yet validated against VALID_SLUGS — the caller
    (cmd_gate) does that, so a candidate that is a real-looking slug but not a
    real repo (e.g. a typo'd initiative:atlass → "atlass") is rejected as a
    wrong-repo guess rather than silently treated as "uninferable".
    """
    for label in labels or []:
        low = label.lower()
        if low.startswith(_INITIATIVE_PREFIX):
            raw = low[len(_INITIATIVE_PREFIX):].strip()
            if raw and raw not in _NON_REPO_INITIATIVES:
                slug = _INITIATIVE_ALIAS.get(raw, raw)
                return slug, f"initiative:{raw}"
    return None, None


# --- Linear-touching CLI (thin wrapper; the logic above is pure) -------------

# The lanes a build is started from (DRE-7110): `lane_contract.START_LANES` —
# Todo before the flip, In Progress after it, where the sweep has already put a
# promoted card — plus Triage. Only a card in one of these is gated. A card the
# human (or a workflow) has moved past them is left alone — the gate validates
# the promotion into a start lane only, never drags work backward.
_START_LANES = {lane.lower() for lane in lane_contract.START_LANES}
_GATEABLE = _START_LANES | {"triage"}
# None once the old start lane's entry is deleted: then no card is in it.
_TODO = (epic_todo_gate.TODO or "").lower() or None


def _emit(bounced: bool) -> None:
    val = "true" if bounced else "false"
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"bounced={val}\n")
    print(f"bounced={val}")


def _role_from_labels(labels: list[str]) -> str:
    """The agent role to run for a card, derived from its resolved labels:
    `devops` iff `agent:devops`, `frontend` iff `agent:frontend`, else
    `engineer`. The planner is dispatched by a separate workflow (plan.yml), so
    agent-task only ever picks between engineer / frontend / devops here."""
    low = [l.lower() for l in (labels or [])]
    if "agent:devops" in low:
        return "devops"
    if "agent:frontend" in low:
        return "frontend"
    return "engineer"


def _emit_role(role: str) -> None:
    # Mirror _emit: write the resolved role to the SAME GitHub step-output
    # mechanism so agent-task.yml can branch brief/model/heartbeat on it. Always
    # set (engineer on bounce/skip paths) so the output is never empty.
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"role={role}\n")
    print(f"role={role}")


def cmd_gate(identifier: str) -> None:
    # Imported lazily so the pure core (and its tests) need no LINEAR_API_KEY.
    import linear_ops

    # agent-task's one card snapshot (Stage 2 #10), when this step was handed
    # one: the lane, the fields and the comments this gate decides on, read
    # once at the top of the job. Without one, the gate reads Linear as it
    # always did. Every write below re-reads the card live (BP-3).
    import agent_task_snapshot

    snap = agent_task_snapshot.load(identifier)
    issue = snap["issue"] if snap else linear_ops.get_issue(identifier)
    current = (issue.get("state") or {}).get("name", "").lower()
    if current not in _GATEABLE:
        print(f"{identifier} is in {current!r}, not a start lane — gate skipped")
        _emit(False)
        _emit_role("engineer")
        return

    card = _card_from(issue) if snap else _fetch_card(linear_ops, identifier)
    description, labels = card["description"], card["labels"]

    bodies = agent_task_snapshot.comment_bodies(snap) if snap else None
    if current == _TODO and _carried_epic(linear_ops, identifier, card, bodies):
        return  # an epic is never built — carried to its lane, build stopped
    if current in _START_LANES and current != _TODO and _approved_epic(
            linear_ops, identifier, card, bodies):
        # plan.yml runs this gate on every planner dispatch, the CEO's approval
        # of an epic into In Progress among them: the epic is skipped exactly
        # as it was before In Progress was a start lane (DRE-7110).
        print(f"{identifier} is an approved epic in {current!r} — gate skipped")
        _emit(False)
        _emit_role("engineer")
        return

    gaps = missing(description, labels)
    if WANT_KNOWN_REPO in gaps:
        gaps = _resolve_unknown_slug(linear_ops, identifier, card, gaps)
        if gaps is None:
            return  # bounced (or break-glassed) on the bad label — done here
    if not gaps:
        print(f"{identifier} is clean — proceeding to build")
        _emit(False)
        _emit_role(_role_from_labels(labels))
        return

    # --- Fix-first: decide the FULL repair before mutating anything, so a card
    # we can't fully fix is bounced clean (never left half-repaired in the queue).
    new_labels: list[str] = []
    fixed: list[str] = []          # human-readable bits for the auto-fix comment
    sources: set[str] = set()

    if WANT_AGENT in gaps:
        agent_label = infer_agent_label(card["title"], card["has_children"], labels)
        new_labels.append(agent_label)
        fixed.append(agent_label)

    if WANT_REPO in gaps:
        slug, source = infer_repo(labels)
        # Bounce ONLY when the repo can't be inferred deterministically, OR the
        # inference yields a slug that isn't a real repo (never a wrong-repo
        # guess). This is the one path the fix-first gate still bounces.
        if slug is None or slug not in VALID_SLUGS:
            why = (
                f"inferred repo {slug!r} is not a known repo"
                if slug is not None
                else "could not infer a repo (no initiative label names one)"
            )
            # Break glass (DRE-2737): the ONE sanctioned way past this gate at
            # 2am. An operator-applied `break-glass` marker suppresses the
            # bounce — the bypass is recorded on the card and counted, not
            # undone, and the card owes the classification it skipped once its
            # work merges. `bounce_suppressed` posts the notice, stamps the
            # receipt, and refuses a marker no operator applied.
            if break_glass.bounce_suppressed(linear_ops, identifier, labels, gaps):
                # Apply whatever repair we COULD infer (the role label) so the
                # card is no less complete for having come through here, then
                # build.
                for label in new_labels:
                    linear_ops.add_label(identifier, label)
                _emit(False)
                _emit_role(_role_from_labels(labels + new_labels))
                return
            _bounce(linear_ops, identifier, gaps, why)
            return
        new_labels.append(f"repo:{slug}")
        fixed.append(f"repo:{slug}")
        sources.add(source)
        # DRE-1699: the repo:<slug> LABEL is the source of truth. The autofix
        # adds only the label — it no longer prepends the deprecated **Repo:**
        # stamp to the description.

    # Every gap is fixable → apply the repair (label-only, DRE-1699), then let
    # the card proceed. The description is left untouched — the label carries
    # the repo signal.
    for label in new_labels:
        linear_ops.add_label(identifier, label)

    src = f" (inferred from {', '.join(sorted(sources))})" if sources else ""
    linear_ops.cmd_comment(
        identifier,
        f"🔧 Auto-fixed by the start gate: added {', '.join(fixed)}{src}. Building now.",
    )
    print(f"{identifier} auto-fixed ({', '.join(fixed)}) — proceeding to build")
    _emit(False)
    # Role from the FULL resolved label set (original + any inferred). Inference
    # only ever yields engineer/planner, so this is engineer unless the card
    # already carried an agent:devops label alongside the gap we just repaired.
    _emit_role(_role_from_labels(labels + new_labels))


def _carried_epic(linear_ops, identifier: str, card: dict,
                  bodies: list[str] | None = None) -> bool:
    """Stop a build dispatched at an epic, and carry the epic to its lane
    (DRE-5319). True when the card was an epic and the build is stopped.

    The relay dispatches nothing for an epic in the old start lane that wears
    `agent:planner`, so the epic this meets is one that does not: a hand-made
    card with children, or an `[EPIC]` title nobody labelled. The fix-first
    path below would find it clean or add its missing role, and an engineer
    would build a whole epic as one pull request.

    Epic-ness is `epic_todo_gate.is_epic_card` over the title, the children and
    the comment bodies — never the labels, because every planner-owned one-off
    wears `agent:planner` too. Where it goes is `epic_todo_gate`'s answer: In
    Progress when it came to that lane from there (approved), Planning otherwise —
    never straight to Green Light, whose only road in is through both critics
    (DRE-5268). Each branch writes its lane as a literal so the lane-writer
    check reads both. No label is repaired: the card is not going to be built.
    """
    bodies = _comment_bodies(linear_ops, identifier, bodies)
    if not epic_todo_gate.is_epic_card(card["title"], card["has_children"], bodies):
        return False
    before = epic_todo_gate.lane_before_todo(linear_ops, identifier)
    if epic_todo_gate.approved(before):
        carried_to = epic_todo_gate.IN_PROGRESS
        linear_ops.cmd_state(identifier, "In Progress")
    else:
        carried_to = epic_todo_gate.PLANNING
        linear_ops.cmd_state(identifier, "Planning")
    body = epic_todo_gate.refusal(
        identifier, epic_todo_gate.TODO, card["title"], card["has_children"],
        bodies, before, carried_to=carried_to,
    )
    epic_todo_gate.post_refusal(linear_ops, identifier, body)
    print(f"{identifier} is an epic in {epic_todo_gate.TODO} — carried to "
          f"{carried_to}, not built")
    _emit(True)
    _emit_role("engineer")
    return True


def _comment_bodies(linear_ops, identifier: str,
                    bodies: list[str] | None) -> list[str]:
    """The card's comment bodies — the ones already in hand (agent-task's card
    snapshot, Stage 2 #10), else one read. Unreadable is no comments: an
    unreadable stamp is no stamp."""
    if bodies is not None:
        return bodies
    try:
        return linear_ops.comment_bodies(identifier)
    except Exception as exc:  # noqa: BLE001 — an unreadable stamp is no stamp
        print(f"{identifier}: could not read its comments ({exc})", file=sys.stderr)
        return []


def _approved_epic(linear_ops, identifier: str, card: dict,
                   bodies: list[str] | None = None) -> bool:
    """Is this card in a start lane other than the old one an epic the gate must leave
    alone? (DRE-7110)

    `plan.yml` runs this gate before its duplicate guard on every planner
    dispatch — the CEO approving an epic into In Progress, and the re-run
    review's dispatch for an epic already there. In Progress was not gateable,
    so both were skipped; now that it is a start lane, the fix-first path below
    would add a role label with a "Building now" comment, or bounce the epic to
    Planning. `_carried_epic` does not cover it: it reads `epic_todo_gate.TODO`
    alone.

    Skipped, exactly as before, when the card is an epic on the evidence
    (`epic_todo_gate.is_epic_card` — title, children, comment bodies), or when
    it wears `agent:planner` and its shape stamp is not `one-off` — no stamp
    included, the planner's fallback for an epic approved before it was
    planned. A stamped one-off with no children is a build card and is gated,
    whatever it wears.
    """
    bodies = _comment_bodies(linear_ops, identifier, bodies)
    if epic_todo_gate.is_epic_card(card["title"], card["has_children"], bodies):
        return True
    return ("agent:planner" in card["labels"]
            and routing_verdict.shape_of(bodies) != planning_route.ONE_OFF_SHAPE)


def _resolve_unknown_slug(linear_ops, identifier: str, card: dict,
                          gaps: list[str]) -> list[str] | None:
    """What an unknown `repo:<slug>` label means here, and what to do about it.

    Returns the gaps cmd_gate should CONTINUE with, or None when the card has
    been bounced and cmd_gate must stop. Never infers a replacement repo: the
    card already names one, and adding a second `repo:` label would leave which
    one routes decided by label order.

    A pinned checkout cannot tell a bogus slug from an onboarding younger than
    its bundled snapshot, so the claim is confirmed against the canonical
    snapshot first, and an unreadable snapshot defers rather than guesses
    (DRE-2260 parked nine live cards making exactly this call wrong).
    """
    description, labels = card["description"], card["labels"]
    unknown = unknown_repo_slugs(labels)
    live = canonical_rail_slugs()
    if live is None:
        print(
            f"{identifier}: repo label(s) {', '.join(unknown)} unknown to this "
            "checkout's routing snapshot and the canonical snapshot is "
            "unreadable — deferring the claim rather than bouncing a card the "
            "relay already routed"
        )
        return missing(description, labels, known_slugs=VALID_SLUGS | set(unknown))
    still = unknown_repo_slugs(labels, VALID_SLUGS | live)
    if not still:
        print(
            f"{identifier}: repo label(s) {', '.join(unknown)} onboarded after "
            "this checkout's snapshot — proceeding"
        )
        return missing(description, labels, known_slugs=VALID_SLUGS | live)
    # Break glass (DRE-2737): the ONE sanctioned way past this gate applies to
    # this bounce too — recorded and counted, never undone.
    if break_glass.bounce_suppressed(linear_ops, identifier, labels, gaps):
        return missing(description, labels, known_slugs=VALID_SLUGS | set(still))
    bad = ", ".join(f"repo:{s}" for s in still)
    _bounce(
        linear_ops, identifier, gaps, f"repo label {bad} is not a known repo",
        detail=(
            f"The card is labelled {bad}, which is not a repo this pipeline "
            "routes to (confirmed against the canonical routing map at "
            "bureau-pipeline@main). Valid values: "
            + ", ".join(sorted(VALID_SLUGS))
            + "."
        ),
    )
    return None


def _bounce(linear_ops, identifier: str, gaps: list[str], why: str,
            detail: str | None = None) -> None:
    """Refuse a card the gate cannot repair, and return it to Planning.

    Planning, not the queue (DRE-2858). This is the one writer that knows for
    CERTAIN a card is invalid, and it was putting it in the lane the rest of the
    system reads as ready work — where `reconcile.promote_ready` would pick it
    up again and walk it back into this same refusal. What the card owes is the
    classification it is missing, and Planning is the lane that owes one.

    The comment body moves with the lane. It used to send the card back to the
    queue to be fixed and moved to the start lane again, which after this
    change was wrong twice: the card is not in the queue, and moving it
    straight to a start lane skips the very classification the bounce is asking for — the shortcut this
    card closes. A refused card still carries its plain-English reason, and
    `tests/test_writers_point_at_planning.py` asserts the text byte for byte
    rather than assuming it."""
    body = (
        "🚧 Not ready for build — missing: "
        + ", ".join(gaps)
        + ". Returned to Planning; fix what is missing and Planning routes it "
          "on from there — do not move it straight to In Progress."
        + (f"\n\n{detail}" if detail else "")
    )
    linear_ops.cmd_comment(identifier, body)
    linear_ops.cmd_state(identifier, "Planning")
    print(f"{identifier} bounced to Planning ({why}; missing: {gaps})")
    _emit(True)
    _emit_role("engineer")


def _fetch_card(linear_ops, identifier: str) -> dict:
    """Live card fields the gate needs: title, description, labels (lowercased),
    and whether it has children.

    The card's Linear project is no longer read (DRE-2874): it was fetched for
    the project-name-prefix fallback and nothing else.

    Off the read door first (DRE-9311), at the step's own
    `BUREAU_READ_CARD_MAX_AGE` and held to the card's floor, so the planner's
    own writes are never read stale; else the door's Linear copy,
    `door_reads.linear_cards`. A `linear-hold` reads the copy too, as
    `card_via_door` does: the gate has no phase to skip. A card neither
    returns raises, as Linear's own read did."""
    import bureau_read
    import door_reads

    try:
        found = door_reads.cards([identifier], max_age=None, comments=1, lops=linear_ops)
    except bureau_read.ReadUnknown as held:
        print(f"read-door: {identifier} unknown ({held.reason}) — read from Linear: "
              "the gate has no phase to skip", file=sys.stderr)
        bureau_read.note_fallback("cards", held.reason)
        found = door_reads.linear_cards([identifier], comments=1, lops=linear_ops)
    if not found:
        raise LookupError(f"{identifier}: Linear returned no such card")
    return _card_from(found[0])


def _card_from(issue: dict) -> dict:
    """The gate's card fields off one card node — `_fetch_card`'s read, or
    agent-task's card snapshot (Stage 2 #10), which carries the same fields."""
    return {
        "title": issue.get("title") or "",
        "description": issue.get("description") or "",
        "labels": [n["name"].lower() for n in issue["labels"]["nodes"]],
        "has_children": bool(issue.get("children", {}).get("nodes")),
    }


# --- Post-plan child sweep (DRE-1715) ----------------------------------------
#
# After the planner creates children (in the queue), confirm EVERY child is
# complete and valid before the plan is allowed to finish — reusing this gate's
# `missing()` (single source of truth, no parallel checker) plus the shared
# body-placeholder guard. The gate's own cmd_gate intentionally only acts on
# start-lane and Triage cards, so it can't be the sweep; this read-only command can.


def child_problems(title: str, description: str, labels: list[str]) -> list[str]:
    """All reasons a created child is incomplete (empty == valid). Reuses
    `missing()` for the repo/role contract, `repo_title_mismatch` for the
    title/label repo disagreement (DRE-3278) and linear_ops.body_problem for the
    path-like/empty/placeholder body — the SAME checks the create seam enforces,
    so the sweep and the create path can never disagree.

    A missing `initiative:*` label is NOT one of those reasons (DRE-2874). This
    sweep used to fail a whole plan over it, on the belief that the label gates
    promotion; it does not — `reconcile.promote_ready` reads a child's
    `blockedBy` relations, its `repo:` label and its parent epic's state, and
    never the label. What the label still buys is `infer_repo`'s one route to a
    repo for a card carrying no `repo:` label, which the child inherits from its
    parent anyway."""
    import linear_ops  # body_problem lives with the create seam

    out = list(missing(description, labels))
    mismatch = repo_title_mismatch(title, labels)
    if mismatch is not None:
        out.append(mismatch)
    body = linear_ops.body_problem(description)
    if body is not None:
        out.append(body)
    return out


def cmd_check_children(epic_identifier: str) -> None:
    """The plan's card check: every child of the epic passes `child_problems`,
    or the check exits 1 naming each one that does not.

    The children are read through `door_reads.children` (DRE-9558) — off the
    door at repo scope, archived children left out as Linear's
    `children { … }` left them — and fall back to Linear only through its
    `door_reads.linear_children` copy, named by its `read-fallback:` line. A
    `linear-hold` asks Linear nothing: the children are unread, so the check
    fails, as it fails on any read it could not make — never a pass on cards
    it did not see."""
    import bureau_read
    import door_reads

    try:
        children = door_reads.children(epic_identifier, scope="repo", include_archived=False)
    except bureau_read.ReadUnknown as held:  # a skip: Linear is not asked
        bureau_read.note_skip(f"the child card check of {epic_identifier}", held.reason)
        print(f"❌ the child cards of {epic_identifier} were not read — the read door says "
              f"{held.reason}, and Linear was not asked", file=sys.stderr)
        raise SystemExit(1) from held
    broken: list[str] = []
    for c in children:
        labels = [n["name"].lower() for n in (c.get("labels") or {}).get("nodes", [])]
        probs = child_problems(c.get("title") or "", c.get("description") or "", labels)
        if probs:
            broken.append(f"{c['identifier']}: " + "; ".join(probs))
    if broken:
        print(
            f"❌ {len(broken)}/{len(children)} child card(s) of {epic_identifier} "
            "are invalid:\n  " + "\n  ".join(broken),
            file=sys.stderr,
        )
        raise SystemExit(1)
    print(f"✅ all {len(children)} child card(s) of {epic_identifier} are valid")


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    {"gate": cmd_gate, "check-children": cmd_check_children}[cmd](*args)
