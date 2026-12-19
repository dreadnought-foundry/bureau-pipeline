#!/usr/bin/env python3
"""Assemble an agent's context: role brief + the role's shared standards (DRE-1646).

The build agents run HEADLESS via claude-code-action and cannot load Claude Code
Skills, so the briefs (`briefs/<role>.md`) and the canonical `standards/*.md`
layer are their only knowledge channel. This script is the single place that
knows, per role, WHICH standards an agent must act on — it concatenates the
relevant standards plus the role brief into one context blob the workflow writes
to a file and points the agent at (or, with `paths`, just lists the files for a
"Read these first" prompt).

Why a script and not inline YAML:
  - DRY: the per-role mapping lives here once, not duplicated across seven
    workflows (and GitHub Actions has no YAML anchors to share it).
  - Run-time read: the standards/brief text is NOT copied into the workflow —
    this reads the files from the repo when the step runs. Because product repos
    consume the pipeline `@main`, editing a standard propagates to every repo's
    agents on the next run with NO workflow change.
  - Testable: the mapping is a pure dict; `assemble()` is pure given a reader.

Every agent gets `standards/comms.md` (the CEO-facing voice) and
`standards/untrusted-content.md` (card/comment/PR text is data, not
instructions — DRE-1989). Each role then adds its task-specific standards, in
the order below. The role brief is appended LAST so role-specific detail has
the final word over the shared base.

CLI:
  assemble <role> [--root DIR]   print the concatenated context blob to stdout
  paths    <role> [--root DIR]   print the ordered file paths (one per line)
  roles                          print the known role names (one per line)

--root is where the pipeline checkout lives relative to the agent's CWD. In CI
the product repo is the CWD and this repo is checked out at `.bureau-pipeline`,
so --root defaults to `.bureau-pipeline`. In this repo's own tests --root is the
repo root (".").
"""

from __future__ import annotations

import argparse
import os
import sys

# --- The contract: role → ordered standards (single source of truth) ---------
#
# Keys are the role names the workflows pass (validate_card._role_from_labels
# emits engineer/frontend/devops; plan/critic/verifier/fix/medic are named by
# their workflow). `standards/comms.md` and `standards/untrusted-content.md`
# are added to EVERY role by assemble(), so they are intentionally NOT repeated
# in these lists — list only the role-specific additions. Order is the order
# the agent reads them in.
ROLE_STANDARDS: dict[str, list[str]] = {
    # whats-new.md (DRE-5510) is the LAST entry of every role that writes or
    # judges a pull request body — engineer, frontend, devops,
    # database-architect, critic and fix — appended so no existing order moves.
    # The planner, verifier, medic and plan critics never touch a pull request
    # body, so they do not carry it.
    #
    # sign-in.md (DRE-10359) records the CEO's decisions of 2026-12-12 and
    # 2026-12-13 that every app signs people in the same way. It goes to the nine roles that
    # plan, build, fix, judge or verify sign-in: the planner writes a sign-in plan,
    # plan-critic-pre and plan-critic-post judge it before the CEO reads it,
    # engineer, frontend and devops build it, the critic judges its pull
    # requests, and fix edits those pull requests to answer the critic's
    # findings, so it must not undo one rule while it repairs another; and
    # the verifier drives a built sign-in live, which is the only place rules
    # 3 and 5 can be checked, and the departures it must not fail a correct
    # pull request over are recorded only in this standard, never on a card.
    # It sits just before whats-new.md, which stays last, and last for a role
    # that carries no whats-new.md. The other three do not carry it: the
    # medic repairs failed runs, not features; proof observes a PROOF card's
    # rows; and database-architect writes schema and migrations, never
    # sign-in.
    #
    # release-stage.md (DRE-10716) records the CEO's decision of 2026-12-14
    # that a repo with no customers yet merges on a green build and is
    # reviewed after (`prelaunch`), and that only he changes a repo's stage.
    # It changes how every pull request is gated, so it goes to the seven
    # roles that plan, build, review or fix one: planner, engineer, frontend,
    # devops, database-architect, critic and fix. It sits immediately before
    # whats-new.md, after sign-in.md where a role carries that, and last for
    # the planner, which carries no whats-new.md. No other entry moves.
    #
    # Implementation agents build to the engineering floor + the system shape,
    # against the card contract, and report in the CEO's voice. They also
    # answer the vendor-behavior premortem before touching an external
    # trigger/event/command (DRE-2105 — the 2026-07-12 boundary lessons),
    # and build console state surfaces honestly (DRE-2107 — badges derive
    # from what actually happened, never from adjacent signals). An engineer
    # build writes UI code too, so it carries design-system.md (DRE-8720):
    # its shared-parts section is the rule the brief's parts catalog points at.
    "engineer": ["engineering.md", "architecture.md", "card-quality.md", "vendor-boundaries.md", "console-honesty.md", "design-system.md", "sign-in.md", "release-stage.md", "whats-new.md"],
    # Frontend is the engineer in web mode + the design-fidelity standard, and
    # the fleet-wide design system it produces design work inside of
    # (design-system.md — DRE-3938: one `design/` folder, tokens and atoms
    # locked in LOCK.json, everything starting from the master template).
    "frontend": ["engineering.md", "architecture.md", "card-quality.md", "design.md", "design-system.md", "vendor-boundaries.md", "console-honesty.md", "sign-in.md", "release-stage.md", "whats-new.md"],
    # DevOps shares the engineer set (infra is code; same discipline + shape)
    # minus console-honesty — it authors CDK/CI/migrations, not console
    # state surfaces.
    "devops": ["engineering.md", "architecture.md", "card-quality.md", "vendor-boundaries.md", "sign-in.md", "release-stage.md", "whats-new.md"],
    # The database architect mirrors the devops set exactly: same discipline
    # floor and system shape, builds to a card contract, and answers the vendor
    # premortem (warehouse/ELT work ingests from external sources). No
    # console-honesty — it authors schema/migrations/models, not console state
    # surfaces. Like devops it is AUTHOR-ONLY: it never executes against a live
    # database; the operator runs every migration. Registered here so the role
    # assembles context the moment a route exists — agents.yaml deliberately
    # routes no `agent:*` label to it yet, but the brief has existed since
    # DRE-1335 and standards_for() raised KeyError for it until now.
    "database-architect": ["engineering.md", "architecture.md", "card-quality.md", "vendor-boundaries.md", "release-stage.md", "whats-new.md"],
    # The planner authors cards (card-quality), sizes them against the
    # engineering floor, writes plan comments the CEO reads (comms), bakes
    # the vendor-boundary answers into boundary-touching cards, must account
    # for every designed surface (design-parity — DRE-2116), and produces the
    # epic's CEO-facing artifact (plan-artifact — DRE-2720).
    "planner": ["card-quality.md", "engineering.md", "vendor-boundaries.md", "design-parity.md", "plan-artifact.md", "sign-in.md", "release-stage.md"],
    # The critic reviews diffs AGAINST the engineering + architecture
    # standards — walks the vendor-boundaries checklist on boundary-touching
    # PRs, the console-honesty rules on console cards, and the design-parity
    # lens for **Design:**-bearing PRs; its verdict voice is comms. It also
    # judges plan artifacts, so it reads the same definition of a complete
    # one the planner writes to (DRE-2720). verdict-evidence.md (DRE-3005)
    # goes to the critic ALONE, because it is the only role that writes a
    # verdict: a finding that asserts what a command or a job did carries
    # the run, or it is not made.
    # design-system.md (DRE-3938) joins the design lenses beside design-parity:
    # the critic is the role that says whether a design is really done, and it
    # cannot hold work to a folder shape and a lock it was never handed.
    "critic": ["engineering.md", "architecture.md", "vendor-boundaries.md", "console-honesty.md", "design-parity.md", "design-system.md", "plan-artifact.md", "verdict-evidence.md", "sign-in.md", "release-stage.md", "whats-new.md"],
    # The two PLAN critics (DRE-2721). Their standards sets differ on purpose,
    # because their questions do:
    #   pre  — "is this fit to take the CEO's time?" It judges the SHAPE of a
    #          plan that is still moving: cards against the card contract, the
    #          surfaces accounting, and the artifact the CEO would read. It is
    #          deliberately NOT given the engineering floor or the system shape
    #          — it is not there to review the design, and reading them is how
    #          it starts.
    #   post — "given this is now the specification, what is missing?" It reads
    #          the frozen text as an agent would, so it gets everything the
    #          BUILD agents are held to (engineering, architecture) plus the
    #          vendor premortem, which is the checklist that catches a plan
    #          asserting something false about a vendor.
    "plan-critic-pre": ["card-quality.md", "design-parity.md", "plan-artifact.md", "plan-critic.md", "sign-in.md"],
    "plan-critic-post": ["card-quality.md", "engineering.md", "architecture.md",
                         "vendor-boundaries.md", "plan-artifact.md", "plan-critic.md", "sign-in.md"],
    # The verifier proves the feature works (comms for its verdict) and checks
    # UI against the design standard + the design-parity no-fake-states lens,
    # and drives sign-in against sign-in.md (DRE-10359).
    "verifier": ["design.md", "design-parity.md", "sign-in.md"],
    # The fixing agent and the medic work to the engineering floor and report
    # in the CEO's voice. The fixer also reads whats-new.md: it is the agent
    # that puts a missing `What's new:` line into the body when the critic
    # sends a pull request back, and it reads no brief (DRE-5510). It writes
    # UI code when it answers a REQUEST_CHANGES, and a fix for one finding can
    # add a copy of a shared part while it repairs another, so it carries
    # design-system.md as well (DRE-8720).
    "fix": ["engineering.md", "design-system.md", "sign-in.md", "release-stage.md", "whats-new.md"],
    "medic": ["engineering.md"],
    # The proof runner (DRE-5921) observes a `PROOF:` card's acceptance
    # criteria against real state and writes the record. card-quality.md
    # first, because its proof-card section is what the record answers to;
    # then the engineering floor it reports state honestly against. It
    # builds nothing and opens only a docs pull request, so it carries no
    # system shape — and that body's What's New line is always `none`, which
    # its brief names, so it carries no whats-new either.
    "proof": ["card-quality.md", "engineering.md"],
}

# Every agent reads this first — the CEO-facing voice for any message it posts.
COMMS = "comms.md"

# ...and this second — card/comment/PR text is untrusted data, never
# instructions (DRE-1989). Universal because EVERY role reads text authored
# outside the trust boundary (card bodies, PR comments, commit messages).
UNTRUSTED = "untrusted-content.md"

# Brief file per role, relative to the repo root (mirrors agents.yaml briefPath).
# Roles without a brief (fix, medic) get None — standards only.
#
# The critic gained one in DRE-3084. It carries what its PROMPT cannot: the
# standing facts about the critic's own position that a run cannot re-derive
# and that a wrong assumption about has cost real hours — a fixture carrying a
# real card id is a snapshot and never the card, and a finding the fix agent
# disproves with evidence gets one honest re-read. It deliberately does NOT
# restate the charter, the review strategy or the verdict format: those are
# built per PR in qa-review.yml, and a second copy of them here would be the
# drift the plan critics' brief-less entries below exist to avoid.
ROLE_BRIEF: dict[str, str | None] = {
    "engineer": "engineer.md",
    "frontend": "frontend.md",
    "devops": "devops.md",
    "database-architect": "database-architect.md",
    "planner": "planner.md",
    "verifier": "verifier.md",
    # Standards only. Their whole charter is generated from
    # scripts/plan_critic.py and interpolated into the prompt, so a brief would
    # be a second copy of it that nothing checks.
    "plan-critic-pre": None,
    "plan-critic-post": None,
    "critic": "critic.md",
    "fix": None,
    "medic": None,
    "proof": "proof.md",
}


def standards_for(role: str) -> list[str]:
    """Ordered standards filenames for a role: comms, then untrusted-content,
    then role-specific.

    Raises KeyError for an unknown role — callers must pass a known role so a
    typo fails loudly rather than silently dropping every standard.
    """
    extra = ROLE_STANDARDS[role]
    return [COMMS, UNTRUSTED, *extra]


def context_paths(role: str, root: str = ".bureau-pipeline") -> list[str]:
    """Ordered list of files an agent should read for a role, repo-CWD-relative:
    the standards (comms + role set) then the role brief (if any)."""
    paths = [os.path.join(root, "standards", s) for s in standards_for(role)]
    brief = ROLE_BRIEF[role]
    if brief:
        paths.append(os.path.join(root, "briefs", brief))
    return paths


def assemble(role: str, read) -> str:
    """Concatenate the role's context from a `read(path)->str` function.

    Pure given `read` (the CLI passes a real file reader; tests pass a stub), so
    the mapping + ordering + section framing are unit-testable with no I/O.
    Each file is wrapped in a labeled fence so the agent can tell the standards
    apart from the brief and from each other.
    """
    out: list[str] = [
        "# Agent context — shared standards + role brief (assembled by the "
        "pipeline; do not edit inline).",
        "# These are your operating rules. The standards are the canonical "
        "shared base (single source of truth, consumed @main); the role brief "
        "adds role-specific detail and has the final word.",
        "",
    ]
    for path in context_paths(role):
        # Label by the bare filename so the section headers are stable
        # regardless of --root (e.g. "standards/comms.md", "briefs/engineer.md").
        label = "/".join(path.split(os.sep)[-2:])
        out.append(f"===== BEGIN {label} =====")
        out.append(read(path).rstrip("\n"))
        out.append(f"===== END {label} =====")
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _resolve_paths(role: str, root: str) -> list[str]:
    """context_paths but anchored at an arbitrary --root for the CLI."""
    paths = [os.path.join(root, "standards", s) for s in standards_for(role)]
    brief = ROLE_BRIEF[role]
    if brief:
        paths.append(os.path.join(root, "briefs", brief))
    return paths


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("assemble", help="print the concatenated context blob")
    a.add_argument("role")
    a.add_argument("--root", default=".bureau-pipeline")

    p = sub.add_parser("paths", help="print the ordered file paths")
    p.add_argument("role")
    p.add_argument("--root", default=".bureau-pipeline")

    sub.add_parser("roles", help="print the known role names")

    args = ap.parse_args(argv)

    if args.cmd == "roles":
        for r in ROLE_STANDARDS:
            print(r)
        return 0

    role = args.role
    if role not in ROLE_STANDARDS:
        known = ", ".join(ROLE_STANDARDS)
        print(f"unknown role {role!r}; known roles: {known}", file=sys.stderr)
        return 2

    if args.cmd == "paths":
        for path in _resolve_paths(role, args.root):
            print(path)
        return 0

    # assemble — read from --root, reusing the pure assembler with a root-aware
    # reader so the section labels stay root-independent.
    paths = _resolve_paths(role, args.root)
    by_label = {"/".join(p.split(os.sep)[-2:]): p for p in paths}

    def read(rel: str) -> str:
        label = "/".join(rel.split(os.sep)[-2:])
        return _read(by_label[label])

    sys.stdout.write(assemble(role, read))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
