#!/usr/bin/env python3
"""The runner around the groom verify agent — one read-only agent per proposed
card, a fixed-shape verdict, and the step that cancels a card whose problem is
gone, or not worth solving, with its proof (DRE-4970, DRE-5304).

`groom_verify.py` (DRE-4966) reads each proposed card against its comments,
merged pull requests and other cards. It cannot read code, and code is where
DRE-2382's answer was: its file still existed, and only a reader of
`legacy_migration_lib.ts:886` and the portal roster could see the card no
longer applied. So each card the proposal would put in front of the CEO — the
Planning list and the spares behind it — gets one agent, holding
`briefs/groom-verify.md`, the card, and its repo checked out read-only under
`target/`. The agent asks whether the card's problem can still be seen there,
and answers `still-needed`, `partly-solved`, `done-elsewhere`, `obsolete` or
`not-worth-it`, each with one anchored proof (DRE-7240): a `file:line` in
`target/`, a Done card with its merged pull request from the row's
`matched_work`, or a fact from the row's `routing` — the last two checked
against what the runner handed the agent. A Cancel of a card with children
counts only a Done card not under it, or a routing fact, a Cancel of a
`no-code` card counts only a Done `no-code` card (DRE-7485), and a Cancel on a
pull request that did part of the card is `partly-solved`. This file never
calls a model: the vendor action in the workflow does, and the four
subcommands here are everything around it — with a fifth, `exclusion`, that
says why one card would be excluded and writes nothing (DRE-7783).

  * `targets` — in the groom job, which holds the Linear key: every card to
    verify, its title, body and board context — age, labels, parent and its
    title, children, relations both ways, last move, and the thread with who
    said each comment, read in pages of fifty up to `MAX_COMMENTS` and held
    to the limits below (DRE-7238) — read through `linear_ops` in one
    request, and one more per older page, and passed through `sanitize_untrusted`, its
    repo mapped through `config/repo-map.json`; and the matrix the workflow
    fans out over. It also decides which cards are EXCLUDED without
    judgement (DRE-5306): a parent epic with an open child, a `hand-built`
    card (or one carrying any hand mark the routing vocabulary declares,
    DRE-6226), a card moved into Intake from another lane in the last
    `EXCLUDE_DAYS` days, a card whose board context could not be read,
    (DRE-5746) a card whose repo is not a key of `config/repo-map.json`, and
    (DRE-7783) a sandbox fixture filed by a proof run (DRE-7772) — titled
    `SANDBOX FIXTURE (proof DRE-…` and labeled `repo:agent-bureau-demo` —
    and (DRE-9563), the seventh, any other card carrying that label, with
    `EXCLUDE_SANDBOX_CARD`: the sandbox groom proposal grooms it, and the
    real one never offers it. Neither sandbox exclusion is applied on the sandbox
    proposal. An excluded card gets no agent, its verdict is `excluded`, and `apply`
    drops it from the batch and leaves it where it is on the board. And each
    card's `lookups` block, through `groom_lookups.cards` (DRE-5458): the
    lookup state it leads to is read first in `judge`, carried on every
    verdict and every mark, and a mapped card whose own repo did not answer
    is `unverified` with `lookup failed: <why>` whatever the agent said.
  * `prepare` — in the verify job, with no Linear key: the agent's whole
    input, and the moment it started. After the card and the Layer A
    evidence come two more fenced sections (DRE-7238): the Done cards and
    merged pull requests matched to the card's problem (`row["matched_work"]`,
    each line `matched_line`) and where jobs ran recently (`row["routing"]`,
    each line `routing_line`), each held to its own limit.
  * `verdict` — always, even when the agent step died or never ran: the raw
    answer, checked, in the fixed shape the proposal reads.
  * `apply` — back in the groom job: a Planning card proved `done-elsewhere`,
    `obsolete` or `not-worth-it` goes on the Cancel list with the proof as its reason, the next spare
    still needed joins the Planning list, the list is re-ordered by the
    rules' order and renumbered from 1 (DRE-5858), and the proposal id is
    recomputed — except
    an epic with an open child, which keeps its place and is listed in
    `cancels_refused` (DRE-5309). A Planning card answered `partly-solved`
    goes on the Rewrite first list with the agent's drafted body, and one
    nobody could check (`unverified`) leaves the list and stays in Intake,
    each slot filled like a Cancel's (DRE-6666). And it
    decides whether the morning is posted at all (DRE-5317): the lookup
    failed for every card that names a file, or the pre-post check searched
    no owner for merged pull requests, and `not_posted_why` says so —
    `groomer.py post` reads it and posts no proposal.
  * `exclusion --card <ID>` — read-only, with the Linear key: the card read
    as `targets` reads it, and one line, `exclusion: <ID> <reason>` or
    `exclusion: <ID> none`. A proof quotes it for its sandbox fixture.

**A run that dies lands as `unverified`, never as `still-needed`.** Anything
but a well-formed answer with the proof the brief requires, from a step that
succeeded, is `unverified` with the reason named; so is a target whose verdict
artifact never arrived.

**No code read, no verdict.** A card whose repo is not a key of
`config/repo-map.json` has no repository to check out, so no agent ever reads
code for it — and since DRE-5746 it is the fifth exclusion, so it leaves the
Planning list the way the other four do rather than sitting on it as work the
fleet cannot build. Every subcommand holds that on its own rather than
trusting the workflow to skip the card: `targets` excludes it, `prepare`
refuses to write an agent input for it, `verdict` forces `excluded` whatever
the raw answer says, and `apply` does the same with or without a verdict
file.

**Why the cancel here is local.** DRE-4966's cancel-and-promote lives inside
`groomer.propose(verified=…)`, which rebuilds the whole proposal from the
lane's cards, the cycles and the shaping flags. `apply` holds only the
proposal record, so it cannot call that without reading the lane again — and a
second read of the lane is a second proposal, not this one checked. What is
here is the smallest walk over the record that does the same thing: the same
slots, the same next-card-in-order rule, and `groomer.proposal_id` and
`groomer.assert_disjoint` on the result.

Every input comes through a flag; nothing is read from the environment.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import execution_result  # noqa: E402 — the one loader of the execution file
import groom_context  # noqa: E402 — the pack's sections, for the stop's suffix
import groom_lookups  # noqa: E402 — the lookups before the agent (DRE-5458)
import groom_sandbox  # noqa: E402 — the sandbox card's label and reason (DRE-9563)
import groom_verify  # noqa: E402 — the spare count and source names
import groomer  # noqa: E402 — proposal_id, assert_disjoint
import linear_ops  # noqa: E402 — the Linear read `targets` makes
import planning_classify  # noqa: E402 — which model answered
import routing_verdict  # noqa: E402 — the person marks (DRE-6226)
import sanitize_untrusted  # noqa: E402 — the fence, made mechanical
import spoken_thread  # noqa: E402 — the one reader of who said a comment
import untrusted_tags  # noqa: E402 — the tags inside each fence (DRE-9850)

ROOT = Path(__file__).resolve().parent.parent
REPO_MAP = ROOT / "config" / "repo-map.json"
BRIEF = ROOT / "briefs" / "groom-verify.md"

#: The verdicts, exact strings — the proposal, the workflow, the page and
#: every sibling of DRE-5304 read these. The model gives one of the first five
#: or `unverified`; `excluded` is the runner's word, never the model's.
(STILL_NEEDED, PARTLY_SOLVED, DONE_ELSEWHERE, OBSOLETE, NOT_WORTH_IT,
 UNVERIFIED, EXCLUDED) = ("still-needed", "partly-solved", "done-elsewhere",
                          "obsolete", "not-worth-it", "unverified", "excluded")
VERDICTS = (STILL_NEEDED, PARTLY_SOLVED, DONE_ELSEWHERE, OBSOLETE,
            NOT_WORTH_IT, UNVERIFIED, EXCLUDED)
#: The answers that put a card on the Cancel list.
CANCELS = (DONE_ELSEWHERE, OBSOLETE, NOT_WORTH_IT)
#: The answers that need no `file:line` proof — every other one does.
_UNPROVED = (UNVERIFIED, EXCLUDED)
#: The answers that take a card off the Planning list without cancelling it
#: (DRE-6666): rewrite it first, or check it first.
_LEAVES = (PARTLY_SOLVED, UNVERIFIED, EXCLUDED)

#: Why a verdict is `unverified`, exact strings.
STEP_FAILED = "agent step failed"
STEP_SKIPPED = "agent step skipped"
NO_FILE = "no verdict file"
NO_PROOF = "no proof"
UNREADABLE = "unreadable answer"
NO_ARTIFACT = "no verdict artifact"
#: A Cancel of a card with children left with no anchored item once code
#: items and items under the card are set aside (DRE-7240).
CHILD_PROOF = "proof belongs to a child"
#: A Cancel of a `no-code` card left with no Done `no-code` card counted
#: (DRE-7485): a merged pull request, a routing fact or a `file:line` quote
#: shows that code landed or jobs ran, not that the operator work was done.
NO_CODE_PROOF = "a no-code card needs a Done no-code card"
#: Every reason an `unverified` mark may carry, beside `lookup failed: <why>`
#: (`groom_lookups.LOOKUP_FAILED`). Nothing else reaches the page (DRE-5746):
#: `_mark` reads any other as `unreadable answer`.
UNVERIFIED_REASONS = (STEP_FAILED, STEP_SKIPPED, NO_FILE, NO_PROOF,
                      UNREADABLE, NO_ARTIFACT, CHILD_PROOF, NO_CODE_PROOF)

#: The proof kinds (DRE-7240). Three are anchored — a `file:line` in
#: `target/`, a Done card with its merged pull request from the row's
#: `matched_work`, a fact from the row's `routing` — and `source` only ever
#: supports one of them.
CODE, DONE_WORK, ROUTING = "code", "done-work", "routing"
#: The second checkout (DRE-8028): bureau-pipeline at `main`, beside the
#: card's own repo on every leg whose repo is not bureau-pipeline. A code
#: item naming a line there carries `"repo": PIPELINE_REPO`, its `file`
#: relative to `PIPELINE_DIR`; a code item with no `repo` is under `target/`.
PIPELINE_REPO = "bureau-pipeline"
PIPELINE_DIR = "pipeline/"
#: What a verdict rested on: the kinds of the anchored items that counted,
#: and the context the agent declared, kept only when it was supplied.
RESTED_ON = (CODE, DONE_WORK, ROUTING, "thread", "relations", "parent")
#: A Cancel answer resting on a pull request that did part of the card is
#: recorded `partly-solved`, saying so.
ADJUSTED = "partial pull request"
#: The label of an operator card, whose outcome is a live action — a
#: deploy, an onboarding run, a secret — and never a diff (DRE-7485). A
#: label is it when its name, lowercased, is this.
NO_CODE_LABEL = "no-code"
#: A done-work item's `covers_check`: the files the card names decided
#: whether the pull request did the whole card, or the agent's `covers` alone.
COVERS_PATHS, COVERS_AGENT = "paths", "agent"
#: The fifth exclusion reason (DRE-5746), exact.
UNMAPPED = "repo not in config/repo-map.json: {slug}"
#: `prepare`'s whole output for a card no agent may read code for.
NOT_VERIFIABLE = "not verifiable: repo not in config/repo-map.json"

#: The `source` of a Cancel row this writes.
CANCEL_SOURCE = "verify-agent"
#: The file the agent writes, at the workspace root.
RAW_FILE = "verify-verdict.json"
#: The file each verify job uploads, as artifact `groom-verdict-<card>`.
VERDICT_FILE = "verdict.json"

STEP_OUTCOMES = ("success", "failure", "skipped", "cancelled")

#: The lookup state every verdict carries — `groom_lookups.LOOKUP_STATES`.
(_LOOKUP_OK, _LOOKUP_FAILED, _LOOKUP_NONE,
 _LOOKUP_NOT_RUN) = groom_lookups.LOOKUP_STATES

FENCE_BEGIN = "===== BEGIN UNTRUSTED CARD TEXT ====="
FENCE_END = "===== END UNTRUSTED CARD TEXT ====="
#: The section `agent_input` writes after the card's body (DRE-5306).
CONTEXT_HEADING = "## The card's board context"
#: The two fenced sections after the Layer A evidence (DRE-7238).
MATCHED_HEADING = ("## Done cards and merged pull requests matched to the "
                   "card's problem")
ROUTING_HEADING = "## Where jobs ran recently"
#: Every heading the input writes inside or between its fences: a line of
#: card, comment or pull request text that starts one is defanged.
_HEADINGS = (CONTEXT_HEADING, MATCHED_HEADING, ROUTING_HEADING)

#: The limits on what DRE-7238 adds to one card's input. Together they keep
#: it under about 65,000 characters however long the thread is.
#: The comments read, in pages of `COMMENT_PAGE`: Linear serves the newest
#: first, so a longer thread loses its oldest.
COMMENT_PAGE = 50
MAX_COMMENTS = 200
#: One comment's body is cut here, and says how much was cut.
MAX_COMMENT_CHARS = 2000
CUT = "… [cut: {n} more characters]"
#: The comment bodies shown, newest kept first.
MAX_THREAD_CHARS = 30000
THREAD_CUT = ("{n} older comment(s) not shown: the thread passed "
              f"{MAX_THREAD_CHARS:,} characters")
#: The matched Done work section, and the line once pull requests past it
#: are shown by their `matched_line` alone.
MAX_MATCHED_CHARS = 20000
MATCHED_CUT = ("{n} matched pull request(s) shown by title only: the section "
               f"passed {MAX_MATCHED_CHARS:,} characters")
#: The relations shown, in the order Linear gave them, this card's own
#: first, and the line naming the rest.
MAX_RELATIONS = 20
RELATIONS_CUT = "{n} more relation(s) not shown"
#: A relation's title, and the parent's, is cut here and ends `…`.
MAX_TITLE_CHARS = 200
#: The routing facts shown, the card's own repo first.
MAX_ROUTING_LINES = 60
ROUTING_CUT = "{n} more fact(s) not shown"
#: What a row written before the lookups card reads as (the `matched_work`
#: contract).
NOT_SEARCHED = {"searched": False, "why": "not searched", "cards": []}

#: The card and its board context, in ONE request per card (DRE-5306). The
#: first page of comments is the fifty newest; `commentPages` is the same
#: connection asking only for its `pageInfo`, and `COMMENT_PAGE_QUERY` reads
#: the older pages behind it until Linear says there are no more or
#: `MAX_COMMENTS` were read (DRE-7238). `parentTitle` is the parent's title
#: beside the identifier and state the board context always carried.
CARD_QUERY = """query($id: String!) {
  issue(id: $id) {
    identifier title description createdAt
    labels { nodes { name } }
    parent { identifier state { name } }
    parentTitle: parent { title }
    children(first: 50) { nodes { identifier state { name } } }
    comments(first: 50) { nodes { body createdAt user { id } botActor { id } } }
    commentPages: comments(first: 50) { pageInfo { hasNextPage endCursor } }
    history(first: 50) { nodes { createdAt fromState { name } toState { name } actor { id } botActor { id } } }
    relations(first: 50) { nodes { type relatedIssue { identifier title state { name } } } }
    inverseRelations(first: 50) { nodes { type issue { identifier title state { name } } } }
  }
}"""
#: The older comments, one page of fifty after the cursor Linear gave.
COMMENT_PAGE_QUERY = """query($id: String!, $after: String!) {
  issue(id: $id) {
    comments(first: 50, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes { body createdAt user { id } botActor { id } }
    }
  }
}"""

#: How recent a move into Intake keeps a card out of the morning's judgement.
EXCLUDE_DAYS = 7
#: `board context unread: <why>` when Linear would not say who the pipeline's
#: own key is — exact; DRE-5307 names its own unread cards with it.
VIEWER_UNREAD = "the pipeline's own Linear identity could not be read"
#: The exclusion reasons, exact (DRE-5306) — read off the card, but the
#: fifth, `UNMAPPED`, off the repo map (DRE-5746). Seven since DRE-9563.
#: Decided in `targets`, never by the model.
EXCLUDE_EPIC = "parent epic with {n} open {children}"
#: The CEO's mark, the routing vocabulary's own constant (DRE-6226): a
#: person builds this card. `exclusion` reads every hand mark, this one among
#: them, off `routing_verdict.hand_marks`.
HAND_BUILT = routing_verdict.HAND_BUILT_LABEL
EXCLUDE_MOVED = "moved into Intake on {day}"
EXCLUDE_UNREAD = "board context unread: {why}"
#: The sixth (DRE-7783): a card a proof run filed on the sandbox (DRE-7772).
#: Both marks or neither — the opener is agent-bureau's
#: `proof_reader_presses.SANDBOX_FIXTURE_TITLE_OPENER` (DRE-7776), the label
#: the sandbox's own `repo:agent-bureau-demo`, the one a sandbox card carries.
EXCLUDE_SANDBOX_FIXTURE = "sandbox fixture filed by a proof run"
SANDBOX_FIXTURE_TITLE_OPENER = "SANDBOX FIXTURE (proof DRE-"
SANDBOX_FIXTURE_REPO_LABEL = "repo:agent-bureau-demo"
#: The seventh (DRE-9563): any other card carrying the sandbox's label, on
#: the real proposal. The sandbox groom proposal grooms it (DRE-8782), so the
#: real one leaves it where it is. The reason is `groom_sandbox`'s, defined
#: there once, and the label is read through `groom_sandbox.labeled`.
EXCLUDE_SANDBOX_CARD = groom_sandbox.SANDBOX_CARD_REASON


def _exclusion_re() -> re.Pattern:
    """The seven reasons' exact shape. The label reason is whichever hand mark
    `exclusion` found, read off the vocabulary each time (DRE-6226), so
    `operator-step` is a reason the moment OPERATOR is marked with it. Read as
    `_EXCLUSION_RE`, the name it has always had."""
    marks = "|".join(re.escape(m.lower()) for m in routing_verdict.hand_marks())
    return re.compile(
        r"(parent epic with [1-9]\d* open (child|children)|" + marks
        + r"|moved into Intake on \d{4}-\d{2}-\d{2}|board context unread: \S.*"
        r"|repo not in config/repo-map\.json: \S+|"
        + re.escape(EXCLUDE_SANDBOX_FIXTURE) + "|"
        + re.escape(EXCLUDE_SANDBOX_CARD) + ")")


INTAKE = "Intake"
#: `prepare`'s whole output for an excluded card, and the prefix of the
#: `not-now` and `sequence` reason `apply` writes for one.
EXCLUDED_PREFIX = "excluded without judgement: "
#: The prefix of the `not-now` and `sequence` reason `apply` writes for a
#: Planning card nobody could check (DRE-6666): it waits in Intake.
UNVERIFIED_PREFIX = "not verified: "
#: The list a `partly-solved` Planning card goes on (DRE-6666) —
#: `groomer.REWRITE`, named here too because the walk below writes it.
REWRITE = "rewrite"

#: A comment's `by`: `spoken_thread`'s voice kind, in the words the agent
#: reads. A withheld comment's text never reaches the agent.
BY_VOICE = {spoken_thread.CEO_VIA_CONSOLE: "ceo",
            spoken_thread.PERSON: "person",
            spoken_thread.PIPELINE: "pipeline",
            spoken_thread.INTEGRATION: "integration",
            spoken_thread.UNKNOWN: "unknown",
            spoken_thread.REFUSED: "withheld",
            spoken_thread.UNCHECKED: "withheld"}
WITHHELD = "withheld"

#: The fields of a Planning row, copied off the sequence row a spare carries.
_NOW_FIELDS = ("identifier", "title", "cycle", "cycle_id", "unit", "epic",
               "repo", "projected", "band")


class VerifyError(Exception):
    """An input the runner cannot act on — said, and a non-zero exit."""


# --------------------------------------------------------------------------- #
# small reads                                                                  #
# --------------------------------------------------------------------------- #

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _moment(iso) -> datetime | None:
    if not isinstance(iso, str) or not iso.strip():
        return None
    try:
        moment = datetime.fromisoformat(iso.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _load(path) -> object:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _dump(path, doc) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")


def _one_line(text) -> str:
    return " ".join(str(text or "").split())


def _fenced(text: str) -> str:
    """Defang any sentinel-shaped line not already defanged — the targets
    file was sanitized when it was written, and this holds for one that was
    not without prefixing a caught line twice."""
    out = []
    # While the untrusted tags are on, a line opening with a tag shape is
    # caught too, as `sanitize_untrusted` catches it (DRE-9850).
    tags = untrusted_tags.active()
    for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if ((sanitize_untrusted.SENTINEL_RE.search(line)
             or (tags and untrusted_tags.DEFANG_RE.match(line)))
                and not line.startswith(sanitize_untrusted.DEFANG_PREFIX)):
            line = sanitize_untrusted.DEFANG_PREFIX + line
        out.append(line)
    return "\n".join(out)


def _defanged(text: str) -> str:
    """`_fenced`, and a line that starts one of the input's own headings
    defanged too: the real sections follow inside and between the fences,
    and no card, comment or pull request text may write a second one."""
    return "\n".join(
        sanitize_untrusted.DEFANG_PREFIX + line
        if any(line.strip().lower().startswith(h.lower()) for h in _HEADINGS)
        else line
        for line in _fenced(text).split("\n"))


def is_exclusion(reason) -> bool:
    """Is this one of the seven exclusion reasons, in its exact shape?"""
    return isinstance(reason, str) and bool(_exclusion_re().fullmatch(reason))


def is_unverified_reason(reason) -> bool:
    """Is this a reason an `unverified` mark may carry — one of
    `UNVERIFIED_REASONS`, or `lookup failed: <why>`?"""
    if not isinstance(reason, str):
        return False
    if reason.startswith(groom_lookups.LOOKUP_FAILED):
        return bool(reason[len(groom_lookups.LOOKUP_FAILED):].strip())
    return reason in UNVERIFIED_REASONS


def unmapped_reason(row: dict) -> str:
    return UNMAPPED.format(slug=row.get("repo_slug") or "none")


def _is_unmapped(row: dict) -> bool:
    """A target row that says no repository was mapped. A row that says
    nothing either way — `apply` over a record with no targets — is not."""
    return "repository" in row and not row.get("repository")


def _target(rows: list[dict], card: str) -> dict:
    for row in rows:
        if isinstance(row, dict) and row.get("card") == card:
            return row
    raise VerifyError(f"{card} is not in the targets file")


def _targets_file(path) -> list[dict]:
    try:
        rows = _load(path)
    except (OSError, ValueError) as e:
        raise VerifyError(f"the targets file {path} could not be read: {e}")
    if not isinstance(rows, list):
        raise VerifyError(f"the targets file {path} is not a list")
    return rows


# --------------------------------------------------------------------------- #
# targets                                                                      #
# --------------------------------------------------------------------------- #

def _planning(proposal: dict) -> list[str]:
    return [r["identifier"] for r in
            sorted(proposal["outcomes"]["now"], key=lambda r: r["position"])]


def spares(proposal: dict, spare: int = groom_verify.SPARE) -> list[str]:
    """The spare cards behind the Planning list, in order.

    DRE-4966's record marks them: `verification.cards` rows whose `list` is
    `spare`. A marked spare that has since taken a Planning slot or gone on
    the Cancel list is not a spare any more. A record the check never ran on
    carries no marking, and then the spares are the first `spare` `not-now`
    cards in sequence order that are scheduled into a cycle — a card with no
    cycle is one the read declined, and has no slot to give.
    """
    waiting = {r["identifier"] for r in proposal["outcomes"]["not-now"]
               if r.get("reconsidered_in") is not None}
    cancel = {r["identifier"] for r in proposal["outcomes"]["dead"]}
    block = proposal.get("verification")
    if isinstance(block, dict) and isinstance(block.get("cards"), list):
        marked = [r.get("identifier") for r in block["cards"]
                  if isinstance(r, dict) and r.get("list") == "spare"]
        return [i for i in marked if i in waiting and i not in cancel]
    ordered = [r["identifier"] for r in proposal["sequence"]
               if r["identifier"] in waiting and r["identifier"] not in cancel]
    return ordered[:spare]


def window(proposal: dict) -> list[tuple[str, str]]:
    """`(card, "planning" | "spare")`, Planning in position order first."""
    return ([(i, "planning") for i in _planning(proposal)]
            + [(i, "spare") for i in spares(proposal)])


def _layer_a(proposal: dict, identifier: str) -> list[str]:
    """What DRE-4966's check recorded for the card, one line each — quoted
    comments among it, so it is sanitized like the card's own text."""
    rows = ((proposal.get("verification") or {}).get("cards") or [])
    out: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("identifier") != identifier:
            continue
        for item in row.get("evidence") or []:
            text = item.get("text") if isinstance(item, dict) else item
            if text:
                out.append(sanitize_untrusted.sanitize_line(str(text)))
        unread = [groom_verify.SOURCE_NAMES.get(s, s)
                  for s in row.get("unread") or []]
        if unread:
            out.append("not read this run: " + ", ".join(unread))
    return out


def _repo(row: dict, repo_map: dict) -> tuple[str | None, str | None]:
    """`(owner/repo or None, the row's repo slug or None)`."""
    slug = row.get("repo")
    slug = None if slug in (None, "", groomer.NO_REPO) else slug
    return (repo_map.get(slug) if slug else None), slug


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _clean(text) -> str:
    return sanitize_untrusted.sanitize_line(str(text or ""))


def _state(node) -> str:
    return ((node or {}).get("state") or {}).get("name") or ""


def _nodes(issue: dict, field: str) -> list[dict]:
    return [n for n in ((issue.get(field) or {}).get("nodes") or [])
            if isinstance(n, dict)]


def _by_key(node: dict, viewer: str) -> str:
    """Whose key made a state move — read off the actor alone. A move carries
    no console receipt, so a console move for the CEO reads `pipeline`."""
    actor = (node.get("actor") or {}).get("id")
    if not actor:
        return spoken_thread.UNKNOWN
    return spoken_thread.PIPELINE if actor == viewer else spoken_thread.PERSON


def _moves(issue: dict) -> list[tuple[datetime, dict]]:
    """Every move from one lane to another, newest first. An entry with no
    `fromState` is the card's creation, never a move."""
    found = []
    for node in _nodes(issue, "history"):
        at = _moment(node.get("createdAt"))
        if (at and (node.get("fromState") or {}).get("name")
                and (node.get("toState") or {}).get("name")):
            found.append((at, node))
    return sorted(found, key=lambda pair: pair[0], reverse=True)


def _cut(body: str) -> tuple[str, bool]:
    """A comment body held to `MAX_COMMENT_CHARS`, saying how much was cut,
    and whether it was."""
    if len(body) <= MAX_COMMENT_CHARS:
        return body, False
    return (body[:MAX_COMMENT_CHARS] + "\n"
            + CUT.format(n=len(body) - MAX_COMMENT_CHARS)), True


def _shown(said: list[dict]) -> list[dict]:
    """The newest comments whose bodies fit in `MAX_THREAD_CHARS`, oldest
    first. A send-back or a diagnosis is usually late in a thread, so the
    oldest are the ones left out — never one from the middle."""
    kept, used = [], 0
    for comment in reversed(said):
        used += len(comment["body"])
        if used > MAX_THREAD_CHARS:
            break
        kept.append(comment)
    return kept[::-1]


def _relations(issue: dict) -> list[dict]:
    """The card's relations both ways: `out` is this card's own (it blocks,
    duplicates or relates to the other), `in` is the other card's."""
    out = []
    for field, other, direction in (("relations", "relatedIssue", "out"),
                                    ("inverseRelations", "issue", "in")):
        for node in _nodes(issue, field):
            card = node.get(other) if isinstance(node.get(other), dict) else {}
            out.append({"type": _clean(node.get("type")),
                        "direction": direction,
                        "identifier": _clean(card.get("identifier")),
                        "title": _clean(card.get("title")),
                        "state": _clean(_state(card))})
    return out


def _parent(issue: dict) -> dict | None:
    """The parent's identifier and state, and its title when the read
    carried one — `parentTitle` in `CARD_QUERY`."""
    parent = issue.get("parent")
    if not isinstance(parent, dict):
        return None
    found = {"identifier": _clean(parent.get("identifier")),
             "state": _clean(_state(parent))}
    title = parent.get("title") or (issue.get("parentTitle") or {}).get("title")
    if title:
        found["title"] = _clean(title)
    return found


def board_context(issue: dict, viewer: str, *, card: str, now: datetime,
                  verifier=None) -> dict:
    """The card's board context, every string through `sanitize_untrusted`.
    Who said each comment is `spoken_thread.voices`'s answer, and a comment
    it withholds is shown by its label alone.

    The thread is the `MAX_COMMENTS` newest Linear gave, each body cut at
    `MAX_COMMENT_CHARS` and the bodies shown held to `MAX_THREAD_CHARS`
    (DRE-7238). `comments_read` is how many were read, `comments_shown` how
    many the agent sees, and `thread_whole` is true only when every comment
    on the card was read and shown in full — `comments.pageInfo.hasNextPage`
    from `_read_card` says whether Linear held more."""
    created = _moment(issue.get("createdAt"))
    if created is None:
        raise ValueError("Linear gave no readable createdAt for the card")
    moves = _moves(issue)
    last = None
    if moves:
        at, node = moves[0]
        last = {"at": _clean(node.get("createdAt")),
                "to": _clean(node["toState"]["name"]),
                "by": _by_key(node, viewer)}
    comments = sorted(_nodes(issue, "comments"),
                      key=lambda n: _moment(n.get("createdAt"))
                      or datetime.min.replace(tzinfo=timezone.utc))
    all_read = len(comments) <= MAX_COMMENTS and not (
        (issue.get("comments") or {}).get("pageInfo") or {}).get("hasNextPage")
    comments = comments[-MAX_COMMENTS:]
    said = []
    for voice in spoken_thread.voices(comments, viewer, card=card,
                                      verifier=verifier):
        by = BY_VOICE.get(voice.kind, spoken_thread.UNKNOWN)
        body, was_cut = ((_clean(voice.label), False) if by == WITHHELD
                         else _cut(sanitize_untrusted.sanitize_body(
                             voice.body or "")))
        said.append({"at": _clean(voice.created_at), "by": by, "body": body,
                     "cut": was_cut})
    shown = _shown(said)
    cut = sum(1 for c in shown if c.pop("cut"))
    return {
        "created_at": _clean(issue.get("createdAt")),
        "age_days": max(0, (now - created).days),
        "labels": [_clean(n.get("name")) for n in _nodes(issue, "labels")],
        "parent": _parent(issue),
        "children": [{"identifier": _clean(n.get("identifier")),
                      "state": _clean(_state(n))}
                     for n in _nodes(issue, "children")],
        "relations": _relations(issue),
        "last_moved": last,
        "comments": shown,
        "comments_read": len(said),
        "comments_shown": len(shown),
        "comments_cut": cut,
        "comments_all_read": all_read,
        "thread_whole": all_read and len(shown) == len(said) and not cut,
    }


def exclusion(issue: dict, *, now: datetime,
              sandbox: bool = False) -> str | None:
    """Why the card sits out the morning's judgement, or None. Decided here,
    over what Linear said, and never by the model.

    `sandbox` is the sandbox groom proposal's (DRE-8782): its fixtures and
    its demo cards are exactly the cards it grooms, so neither the DRE-7783
    fixture exclusion nor the DRE-9563 sandbox-card exclusion is applied
    there. Every other exclusion is.

    The order: an epic with an open child, then a proof run's fixture, then
    any other sandbox card, then the hand marks and a recent move into
    Intake."""
    n = groomer.open_children(issue)
    if n:
        return EXCLUDE_EPIC.format(n=n, children="child" if n == 1
                                   else "children")
    labels = {(label.get("name") or "").lower() for label in _nodes(issue, "labels")}
    # A proof run's fixture on the sandbox (DRE-7783): both marks give this
    # reason, which a proof quotes.
    if (not sandbox
            and str(issue.get("title") or "").startswith(SANDBOX_FIXTURE_TITLE_OPENER)
            and SANDBOX_FIXTURE_REPO_LABEL in labels):
        return EXCLUDE_SANDBOX_FIXTURE
    # Any other card with the sandbox's label (DRE-9563): the label alone
    # decides it, whatever the title, and before the hand marks. The sandbox
    # groom proposal grooms it; the real one leaves it where it is.
    if not sandbox and groom_sandbox.labeled(issue):
        return EXCLUDE_SANDBOX_CARD
    for mark in routing_verdict.hand_marks():
        if mark.lower() in labels:
            return mark.lower()
    # The newest move INTO Intake from another lane, whoever's key made it:
    # nothing can tell the console's move for the CEO from a workflow's.
    into = [at for at, node in _moves(issue)
            if node["toState"]["name"] == INTAKE]
    if into and now - into[0] <= timedelta(days=EXCLUDE_DAYS):
        return EXCLUDE_MOVED.format(day=into[0].strftime("%Y-%m-%d"))
    return None


def _viewer(lops) -> str | None:
    try:
        return lops.viewer_id() or None
    except Exception:  # noqa: BLE001 — an unread viewer is said, not fatal
        return None


def _read_card(lops, identifier: str) -> dict:
    """The card through `CARD_QUERY`, and its older comments through
    `COMMENT_PAGE_QUERY`, page after page until Linear says there are no
    more or `MAX_COMMENTS` were read. `comments` comes back holding every
    comment read and `pageInfo.hasNextPage` saying whether Linear held more.

    A page that fails, or a cursor that is missing or repeats, ends the walk
    with what was read: the thread is then not whole, and the board context
    says so, rather than the card going unread."""
    issue = (lops.gql(CARD_QUERY, {"id": identifier}) or {}).get("issue")
    if not isinstance(issue, dict):
        raise ValueError("Linear returned no card")
    nodes = _nodes(issue, "comments")
    info = (issue.get("commentPages") or {}).get("pageInfo") or {}
    more, seen = bool(info.get("hasNextPage")), set()
    while more and len(nodes) < MAX_COMMENTS:
        after = info.get("endCursor")
        if not after or after in seen:
            break
        seen.add(after)
        try:
            page = (((lops.gql(COMMENT_PAGE_QUERY,
                               {"id": identifier, "after": after}) or {})
                     .get("issue") or {}).get("comments") or {})
        except Exception:  # noqa: BLE001 — a page unread leaves the thread part-read
            break
        nodes += [n for n in page.get("nodes") or [] if isinstance(n, dict)]
        info = page.get("pageInfo") or {}
        more = bool(info.get("hasNextPage"))
    return {**issue, "comments": {"nodes": nodes,
                                  "pageInfo": {"hasNextPage": more}}}


def targets(proposal: dict, *, lops, repo_map: dict,
            verifier=None) -> list[dict]:
    """Every card to verify, read with its board context in one request
    each, and the reason it is excluded without judgement or None.

    The pipeline's own identity is read once, before any card. Without it
    nobody can be told apart from the pipeline, so no card is read and every
    one is excluded as unread — nothing is judged on a guess."""
    rows = {r["identifier"]: r for r in proposal["sequence"]}
    # The sandbox groom proposal (DRE-8782) judges its own fixtures.
    sandbox = proposal.get("sandbox") is True
    cards = window(proposal)
    viewer = _viewer(lops) if cards else None
    now = _utcnow()
    out = []
    for identifier, which in cards:
        row = rows.get(identifier) or {}
        repository, slug = _repo(row, repo_map)
        target = {"card": identifier, "repository": repository,
                  "repo_slug": slug, "title": "", "body": "",
                  "body_digest": None,
                  "evidence": _layer_a(proposal, identifier), "list": which,
                  "context": None, "excluded": None}
        out.append(target)
        if viewer is None:
            target["excluded"] = EXCLUDE_UNREAD.format(why=VIEWER_UNREAD)
            continue
        try:
            issue = _read_card(lops, identifier)
            context = board_context(issue, viewer, card=identifier, now=now,
                                    verifier=verifier)
        except Exception as e:  # noqa: BLE001 — an unread card is excluded, not fatal
            # No title off the proposal row: a card with no children, labels
            # or history read would pass for a judgeable one.
            target["excluded"] = EXCLUDE_UNREAD.format(
                why=_clean(_one_line(e)) or type(e).__name__)
            continue
        # The fifth exclusion (DRE-5746): no repo in the map, no code to
        # read, and no place on the Planning list for work the fleet cannot
        # build. Decided here, off the map, never by the model.
        # The digest is of the description as Linear gave it, before the
        # fence: `groomer.py post` digests the card's current description
        # the same way to tell whether a draft still matches it (DRE-6666).
        target.update(
            title=_clean(issue.get("title")),
            body=sanitize_untrusted.sanitize_body(issue.get("description") or ""),
            body_digest=groomer.body_digest(issue.get("description")),
            context=context,
            excluded=(unmapped_reason(target) if repository is None
                      else exclusion(issue, now=now, sandbox=sandbox)))
    # The newer cards naming each card's files (DRE-5458): one more request
    # per card that names a file and is not excluded, none for any other.
    groom_lookups.cards(out, lops=lops, now=now)
    return out


def matrix(rows: list[dict]) -> list[dict]:
    """The workflow's matrix: the empty string, not null, marks a card no
    agent reads — an unmapped repo or an excluded card — so
    `matrix.repository != ''` reads it."""
    return [{"card": r["card"],
             "repository": "" if r.get("excluded")
             else r.get("repository") or ""}
            for r in rows]


# --------------------------------------------------------------------------- #
# prepare                                                                      #
# --------------------------------------------------------------------------- #

SHAPE = f"""Write exactly one file, `{RAW_FILE}`, at the workspace root:

```json
{{
  "card": "{{card}}",
  "verdict": "still-needed | partly-solved | done-elsewhere | obsolete | not-worth-it | unverified",
  "summary": "One or two sentences.",
  "proof": [
    {{"file": "<path under target/>", "line": 1, "quote": "<the line>"}},
    {{"file": "<path under pipeline/>", "line": 1, "quote": "<the line>", "repo": "bureau-pipeline"}},
    {{"done_card": "DRE-N", "pr": "<owner>/<repo>#<n>", "covers": "whole | part", "quote": "<what it solved>"}},
    {{"routing": "<fact id>", "quote": "<what the fact shows>"}},
    {{"source": "<where>", "quote": "<the words>"}}
  ],
  "rested_on": ["code | done-work | routing | thread | relations | parent"],
  "rewrite": "<on partly-solved only: the card's updated body, markdown>"
}}
```

Every answer but `unverified` needs at least one anchored proof item: a
`file:line` from `target/`, a Done card with its merged pull request from the
matched Done work, or a routing fact from where jobs ran. A `file:line` from
bureau-pipeline, checked out under `pipeline/` when the card's repo is not
bureau-pipeline, carries `"repo": "bureau-pipeline"` and a `file` relative to
`pipeline/`; one with no `repo` is under `target/`. A `source` item
never counts on its own. For a card with children, a Cancel counts only a
Done card that is not under it, or a routing fact. For a card labeled
`no-code`, a Cancel counts only a Done card whose line ends `no-code`. If
`target/` is absent or empty, the only answer is `unverified`. Write `"rewrite"` on a
`partly-solved` answer only, and leave it out of every other."""


def _context_lines(context) -> list[str]:
    """The board-context section's fenced lines. Comments are text a person
    wrote, so all of it sits inside the fence."""
    if not isinstance(context, dict):
        return ["Not read this run."]

    def line(text) -> str:
        return _fenced(_one_line(text))

    def title(text) -> str:
        text = _one_line(text)
        if len(text) > MAX_TITLE_CHARS:
            text = text[:MAX_TITLE_CHARS] + "…"
        return _fenced(text)

    parent = context.get("parent")
    moved = context.get("last_moved")
    lines = [f"Age: {context.get('age_days')} days "
             f"(created {line(context.get('created_at'))})",
             "Labels: " + (", ".join(line(label) for label
                                     in context.get("labels") or []) or "none"),
             "Parent: " + (f"{line(parent.get('identifier'))} "
                           f"({line(parent.get('state'))})"
                           + (f" — {title(parent['title'])}"
                              if parent.get("title") else "")
                           if isinstance(parent, dict) else "none")]
    children = context.get("children") or []
    lines.append("Children:" + ("" if children else " none"))
    lines += [f"- {line(c.get('identifier'))} ({line(c.get('state'))})"
              for c in children]
    # A row written before DRE-7238 carries no relations, and says nothing
    # about them rather than claiming none.
    if "relations" in context:
        relations = context.get("relations") or []
        lines.append("Relations:" + ("" if relations else " none"))
        lines += [f"- {line(r.get('type'))}, {line(r.get('direction'))}: "
                  f"{line(r.get('identifier'))} ({line(r.get('state'))}) — "
                  f"{title(r.get('title'))}" for r in relations[:MAX_RELATIONS]]
        if len(relations) > MAX_RELATIONS:
            lines.append(RELATIONS_CUT.format(n=len(relations) - MAX_RELATIONS))
    lines.append("Last state move: " + (
        f"to {line(moved.get('to'))} on {line(moved.get('at'))}, "
        f"by: {line(moved.get('by'))}" if isinstance(moved, dict) else "none"))
    if "thread_whole" in context:
        lines.append(_thread_line(context))
    comments = context.get("comments") or []
    lines.append("Comments, oldest first:" + ("" if comments else " none"))
    left_out = (context.get("comments_read") or 0) - len(comments)
    if left_out > 0:
        lines.append(THREAD_CUT.format(n=left_out))
    for comment in comments:
        lines.append(f"- {line(comment.get('at'))}, by: {line(comment.get('by'))}")
        body = _defanged(str(comment.get("body") or "")).strip("\n")
        lines += [f"  {text}" if text else "" for text in body.split("\n")]
    return lines


def _thread_line(context: dict) -> str:
    """How much of the thread the agent sees, in one line: the counts, and
    `thread_whole` with what kept it from being whole."""
    read, shown = context.get("comments_read"), context.get("comments_shown")
    head = (f"Thread: {read} comment(s) read, {shown} shown, thread_whole: "
            f"{'true' if context.get('thread_whole') else 'false'}")
    if context.get("thread_whole"):
        return head + " — every comment on the card, each in full"
    why = []
    if not context.get("comments_all_read"):
        why.append(f"Linear holds more than the {read} comment(s) read")
    if (read or 0) > (shown or 0):
        why.append(f"the {read - shown} oldest read are not shown")
    if context.get("comments_cut"):
        why.append(f"{context['comments_cut']} shown comment(s) cut at "
                   f"{MAX_COMMENT_CHARS:,} characters")
    return head + " — " + "; ".join(why or ["part of the thread"])


def _body(text: str) -> str:
    """The card's body, fenced — and a line mimicking one of the input's
    headings defanged, since the real board-context section follows it
    inside the same fence and a body must not be able to write a second
    one."""
    return _defanged(text)


def _no_code(labels) -> bool:
    """Do these label names carry `no-code` — read as `exclusion` reads
    labels, lowercased?"""
    return isinstance(labels, list) and any(
        isinstance(label, str) and label.lower() == NO_CODE_LABEL
        for label in labels)


def _day(iso) -> str:
    moment = _moment(iso)
    return moment.strftime("%Y-%m-%d") if moment else ""


def matched_line(card: dict, pr: dict | None) -> str:
    """One matched Done card, or one of its pull requests, in one line —
    the line the agent reads and the line the runner writes as a counted
    item's `fact`:

        DRE-5942 (Done 2026-10-07, under DRE-5910) — <title>
        DRE-5942 → dreadnought-foundry/agent-bureau#3297, merged 2026-10-07 — <PR title>

    A card carrying `no-code` ends its parentheses `, no-code` (DRE-7485),
    so the agent can see which Done cards count toward a `no-code` card's
    Cancel. A pull request `fold` could not read says `not read: <why>`, and
    one read but never merged says `not merged`."""
    ident = _one_line(card.get("identifier"))
    if pr is None:
        inside = " ".join(p for p in (_one_line(card.get("state")) or
                                      "state unknown",
                                      _day(card.get("completed_at"))) if p)
        if card.get("parent"):
            inside += f", under {_one_line(card['parent'])}"
        if _no_code(card.get("labels")):
            inside += f", {NO_CODE_LABEL}"
        text = f"{ident} ({inside}) — {_one_line(card.get('title'))}"
    else:
        ref = f"{_one_line(pr.get('repo'))}#{_one_line(pr.get('number'))}"
        if pr.get("read") is not True:
            text = (f"{ident} → {ref}, not read: "
                    f"{_one_line(pr.get('why')) or 'no reason recorded'}")
        elif _day(pr.get("merged_at")):
            text = (f"{ident} → {ref}, merged {_day(pr['merged_at'])} — "
                    f"{_one_line(pr.get('title'))}")
        else:
            text = f"{ident} → {ref}, not merged — {_one_line(pr.get('title'))}"
    return _defanged(_one_line(text))


def routing_line(fact: dict) -> str:
    """One routing fact in one line — the line the agent reads and the line
    the runner writes as a counted item's `fact`:

        <id>: <jobs> job(s), <first date> to <last date>, runner labels <labels>
    """
    labels = ", ".join(_one_line(label) for label in fact.get("labels") or [])
    return _defanged(_one_line(
        f"{fact.get('id')}: {fact.get('jobs')} job(s), "
        f"{_day(fact.get('first_completed_at')) or 'unknown'} to "
        f"{_day(fact.get('last_completed_at')) or 'unknown'}, "
        f"runner labels {labels or 'none'}"))


def _pr_detail(pr: dict) -> list[str]:
    """A read pull request's changed files and body, indented under its
    line. An unread one has neither."""
    if pr.get("read") is not True:
        return []
    files = [_one_line(f) for f in pr.get("files") or []]
    lines = ["    files: " + (", ".join(files) or "none")
             + (" (and more not listed)" if pr.get("files_cut") else "")]
    body = _defanged(str(pr.get("body") or "")).strip("\n")
    if body:
        lines.append("    body:")
        lines += [f"      {text}" if text else "" for text in body.split("\n")]
    return [_defanged(lines[0])] + lines[1:]


def _matched_lines(row: dict) -> list[str]:
    """The matched Done work section's fenced lines, held to
    `MAX_MATCHED_CHARS`. Every card and every pull request is named by its
    `matched_line`, in rank order; a pull request's files and body follow
    it while they fit, and from the first that would pass the limit every
    one after it is named alone, under one line saying how many."""
    work = row.get("matched_work")
    if not isinstance(work, dict):
        work = NOT_SEARCHED
    if work.get("searched") is not True:
        return [_defanged(_one_line(
            "Not searched: " + (_one_line(work.get("why")) or "not searched")))]
    cards = [c for c in work.get("cards") or [] if isinstance(c, dict)]
    terms = [_one_line(t) for t in work.get("terms") or []]
    lines = [_defanged(_one_line(
        f"Searched ({_one_line(work.get('source')) or 'unknown'}) for: "
        + ("; ".join(terms) or "nothing")))]
    if not cards:
        return lines + ["No Done card matched."]
    # Every card and pull request line is shown whatever happens, so the
    # room for files and bodies is what is left after them and the cut line.
    entries = []
    for card in cards:
        matched = "; ".join(_one_line(t) for t in card.get("terms") or [])
        head = [f"- {matched_line(card, None)}"]
        if matched:
            head.append(_defanged(f"  matched: {matched}"))
        entries.append((head, [(f"  - {matched_line(card, pr)}", _pr_detail(pr))
                               for pr in card.get("prs") or []
                               if isinstance(pr, dict)]))
    always = lines + [MATCHED_CUT.format(n=sum(len(p) for _, p in entries))]
    always += [h for head, _ in entries for h in head]
    always += [line for _, prs in entries for line, _ in prs]
    room = MAX_MATCHED_CHARS - sum(len(line) + 1 for line in always)
    out, note_at, n = [], None, 0
    for head, prs in entries:
        out += head
        for line, detail in prs:
            size = sum(len(d) + 1 for d in detail)
            if detail and (note_at is not None or size > room):
                if note_at is None:
                    note_at = len(out)
                n += 1
                out.append(line)
                continue
            room -= size
            out += [line] + detail
    if note_at is not None:
        out.insert(note_at, MATCHED_CUT.format(n=n))
    return lines + out


def _routing_lines(row: dict) -> list[str]:
    """The routing section's fenced lines: at most `MAX_ROUTING_LINES`
    facts, the card's own repo first and the rest by newest
    `last_completed_at`, and one line naming how many more there were. A row
    with no routing, or one not read, has no facts and says so."""
    routing = row.get("routing")
    if not isinstance(routing, dict) or routing.get("read") is not True:
        why = routing.get("why") if isinstance(routing, dict) else None
        return [_defanged(_one_line(
            "Not read: " + (_one_line(why) or "no routing was recorded for "
                                               "this card")))]
    lines = [_defanged(_one_line(
        f"Read {_one_line(routing.get('read_at')) or 'at an unknown time'}"
        + (f"; cut: {_one_line(routing['why'])}" if routing.get("why")
           else "")))]
    facts = [f for f in routing.get("facts") or [] if isinstance(f, dict)]
    if not facts:
        return lines + ["No job ran in the window read."]
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    facts.sort(key=lambda f: _moment(f.get("last_completed_at")) or oldest,
               reverse=True)
    own = row.get("repository")
    facts.sort(key=lambda f: f.get("repo") != own)
    lines += [f"- {routing_line(f)}" for f in facts[:MAX_ROUTING_LINES]]
    if len(facts) > MAX_ROUTING_LINES:
        lines.append(ROUTING_CUT.format(n=len(facts) - MAX_ROUTING_LINES))
    return lines


def agent_input(row: dict, brief: str) -> str:
    card = row["card"]
    evidence = row.get("evidence") or []
    # The board context sits inside the card's own fence, after the body:
    # comments are text a person wrote, and none of it is an instruction.
    # Each fence's lines go through `untrusted_tags.wrap`, which puts the
    # job's tags first and last inside it while the switch is on and leaves
    # them alone while it is off (DRE-9850). Every fence here was opened for
    # the card, so every one is tagged `card`.
    lines = [brief.rstrip("\n"), "", "## The card", "", FENCE_BEGIN]
    lines += untrusted_tags.wrap(
        [f"Card: {card}",
         f"Title: {_fenced(sanitize_untrusted.sanitize_line(row.get('title') or ''))}",
         "", _body(row.get("body") or ""), "", CONTEXT_HEADING, "",
         *_context_lines(row.get("context"))], "card")
    lines += [FENCE_END, "", "## The Layer A evidence", "", FENCE_BEGIN]
    lines += untrusted_tags.wrap([f"- {_fenced(_one_line(e))}" for e in evidence]
                                 or ["None recorded."], "card")
    # The Done work matched to the card's problem, and where jobs ran
    # (DRE-7238): titles, bodies and paths other people wrote, so each sits
    # in a fence of its own.
    lines += [FENCE_END, "", MATCHED_HEADING, "", FENCE_BEGIN]
    lines += untrusted_tags.wrap(_matched_lines(row), "card")
    lines += [FENCE_END, "", ROUTING_HEADING, "", FENCE_BEGIN]
    lines += untrusted_tags.wrap(_routing_lines(row), "card")
    lines += [FENCE_END, "", "## The verdict file", "",
              SHAPE.replace("{card}", card), ""]
    return "\n".join(lines)


def prepare(rows: list[dict], card: str, *, brief: str) -> str:
    row = _target(rows, card)
    if row.get("excluded"):
        return EXCLUDED_PREFIX + _one_line(row["excluded"]) + "\n"
    if _is_unmapped(row):
        return NOT_VERIFIABLE + "\n"
    return agent_input(row, brief)


# --------------------------------------------------------------------------- #
# verdict                                                                      #
# --------------------------------------------------------------------------- #

class _Unreadable(Exception):
    pass


def _proof_item(item) -> dict:
    """One proof item in one of its four exact shapes (DRE-7240), or
    `_Unreadable`. Nothing the agent writes beyond the shape is kept: `fact`,
    `covers_check` and `no_code` are the runner's words, written in
    `_weigh`."""
    if not isinstance(item, dict):
        raise _Unreadable
    quote = item.get("quote")
    if not isinstance(quote, str):
        raise _Unreadable
    quote = sanitize_untrusted.sanitize_line(quote)
    if "file" in item:
        path, line = item.get("file"), item.get("line")
        if (not isinstance(path, str) or not path.strip()
                or isinstance(line, bool) or not isinstance(line, int)
                or line < 1):
            raise _Unreadable
        found = {"file": _one_line(path), "line": line, "quote": quote}
        # Kept as written (DRE-8028): `is_file_line` counts only
        # `PIPELINE_REPO`, and the page shows any other beside the line.
        if "repo" in item:
            found["repo"] = _one_line(item["repo"])
        return found
    if "done_card" in item:
        card, ref = item.get("done_card"), item.get("pr")
        if (not isinstance(card, str) or not card.strip()
                or not isinstance(ref, str) or not ref.strip()):
            raise _Unreadable
        found = {"done_card": _one_line(card), "pr": _one_line(ref),
                 "quote": quote}
        # Anything but `whole` or `part` is no `covers` at all: the pull
        # request is then read as one that did part of the card.
        if item.get("covers") in ("whole", "part"):
            found["covers"] = item["covers"]
        return found
    if "routing" in item:
        fid = item.get("routing")
        if not isinstance(fid, str) or not fid.strip():
            raise _Unreadable
        return {"routing": _one_line(fid), "quote": quote}
    source = item.get("source")
    if not isinstance(source, str):
        raise _Unreadable
    return {"source": sanitize_untrusted.sanitize_line(source), "quote": quote}


def is_file_line(item: dict) -> bool:
    """A `file:line` item naming a line inside `target/` — or, with
    `"repo": PIPELINE_REPO`, inside `pipeline/` (DRE-8028) — and quoting it.
    Its shape alone, read off the item, so `judge` and `_mark` agree: a
    relative path with no `..` and a quote that is not empty. Any other
    `repo` is not counted."""
    path = str(item.get("file") or "")
    parts = Path(path).parts
    return ("file" in item and bool(path) and not Path(path).is_absolute()
            and ".." not in parts and bool(_one_line(item.get("quote")))
            and ("repo" not in item or item["repo"] == PIPELINE_REPO))


def _kind(item: dict) -> str | None:
    """The proof kind an item's shape names, or None for a `source` item."""
    if "file" in item:
        return CODE
    if "done_card" in item:
        return DONE_WORK
    if "routing" in item:
        return ROUTING
    return None


def _pr_ref(pr: dict) -> str:
    return f"{_one_line(pr.get('repo'))}#{_one_line(pr.get('number'))}"


def _done_match(item: dict, row: dict) -> tuple[dict, dict] | None:
    """The Done card and merged pull request a done-work item names, when
    the row's `matched_work` holds both — else None. A row with no
    `matched_work` was never searched, and supplies none."""
    work = row.get("matched_work")
    if not isinstance(work, dict) or work.get("searched") is not True:
        return None
    for card in work.get("cards") or []:
        if (not isinstance(card, dict)
                or _one_line(card.get("identifier")) != item.get("done_card")
                or card.get("state") != "Done"):
            continue
        for pr in card.get("prs") or []:
            # GitHub reads an owner and a repo name in any case.
            if (isinstance(pr, dict)
                    and _pr_ref(pr).lower() == str(item.get("pr")).lower()
                    and pr.get("merged_at")):
                return card, pr
    return None


def _routing_match(item: dict, row: dict) -> dict | None:
    """The routing fact a routing item names, when the row's `routing.facts`
    holds that `id` — else None. A row with no routing, or one not read,
    has no facts."""
    routing = row.get("routing")
    if not isinstance(routing, dict) or routing.get("read") is not True:
        return None
    for found in routing.get("facts") or []:
        if isinstance(found, dict) and found.get("id") == item.get("routing"):
            return found
    return None


def _covers(item: dict, pr: dict, row: dict) -> tuple[bool, str]:
    """`(did the pull request do the whole card, covers_check)`.

    The files decide it when they can: the card names files (`lookups.paths`,
    none left out) and the pull request's files were read in full. Some but
    not all of the named paths among them is part of the card, whatever the
    agent said. Every other case — none of the paths, no path named, more
    than `groom_lookups.MAX_PATHS`, files not read in full — rests on the
    agent's own `covers`, and says so."""
    whole = item.get("covers") == "whole"
    look = row.get("lookups") if isinstance(row.get("lookups"), dict) else {}
    paths = {str(p) for p in look.get("paths") or []}
    files = {str(f) for f in pr.get("files") or []}
    if (paths and look.get("paths_left_out") == 0 and pr.get("read") is True
            and pr.get("files_cut") is False and paths & files):
        return whole and paths <= files, COVERS_PATHS
    return whole, COVERS_AGENT


def _children(row: dict) -> set[str] | None:
    """The identifiers of the card's children, in any state — or None when
    the row carries no board context to say."""
    context = row.get("context")
    if not isinstance(context, dict):
        return None
    return {_one_line(c.get("identifier")) for c in context.get("children") or []
            if isinstance(c, dict)}


def _under(card: dict, row: dict, children: set[str]) -> bool:
    """Is the matched card under the card being checked? A child, anything
    whose chain of parents holds the card, and a chain cut before its end —
    nothing can show that one is not under it."""
    ancestors = card.get("ancestors")
    if card.get("ancestors_cut") is not False or not isinstance(ancestors, list):
        return True
    me = row.get("card")
    return (_one_line(card.get("identifier")) in children
            or me in {_one_line(a) for a in ancestors}
            or _one_line(card.get("parent")) == me)


def _is_no_code_card(row: dict) -> bool:
    """Is the card being checked labeled `no-code`? A row with no board
    context names no labels, and is not."""
    context = row.get("context")
    return isinstance(context, dict) and _no_code(context.get("labels"))


def _supplied(row: dict) -> set[str]:
    """The context words whose context the row actually supplied."""
    context = row.get("context")
    if not isinstance(context, dict):
        return set()
    return {word for word, there in (
        ("thread", bool(context.get("comments"))),
        ("relations", bool(context.get("relations"))),
        ("parent", isinstance(context.get("parent"), dict))) if there}


def _weigh(verdict: str, proof: list[dict], row: dict, declared,
           *, recorded: bool = False) -> dict:
    """The proof rules (DRE-7240), in one walk `judge` and `_mark` share:
    `{"verdict", "reason", "proof", "rested_on"}` and `adjusted` on a Cancel
    turned `partly-solved`. `verdict` is never `unverified` here.

    Each done-work or routing item is checked against what the row supplied,
    and the runner writes `fact` (and on done work `covers_check` and
    `no_code`, whether the Done card carries that label) onto each one that
    matched; one that did not is left out of `proof`. A Cancel counting any
    partial done-work item is `partly-solved`, whatever else it counts. With
    `recorded`, a part the row does not carry — the workflow's `apply` holds
    no folded targets — is read off the document `verdict` wrote: an item
    carrying the runner's `fact` is one `judge` matched, its `no_code` is the
    one `judge` wrote (missing is not `no-code`), and the context words are
    the ones `judge` kept. A row with no board context names no children and
    no labels, so the child rule and the no-code rule stand as `judge`
    applied them; a row that names children and no matched work counts no
    recorded Done card toward a Cancel, since nothing shows it is not under
    the card.
    """
    know_work = not recorded or "matched_work" in row
    know_routing = not recorded or "routing" in row
    children = _children(row) or set()
    weighed, counted = [], []
    for raw in proof:
        item, kind = dict(raw), _kind(raw)
        under, whole, no_code = False, True, False
        if kind == CODE:
            anchored = is_file_line(item)
        elif kind == DONE_WORK and know_work:
            match = _done_match(item, row)
            item.pop("fact", None)
            item.pop("covers_check", None)
            item.pop("no_code", None)
            anchored = match is not None
            if anchored:
                card, pr = match
                whole, check = _covers(item, pr, row)
                no_code = _no_code(card.get("labels"))
                item.update(fact=matched_line(card, pr), covers_check=check,
                            no_code=no_code)
                under = _under(card, row, children)
        elif kind == ROUTING and know_routing:
            found = _routing_match(item, row)
            item.pop("fact", None)
            anchored = found is not None
            if anchored:
                item["fact"] = routing_line(found)
        elif kind in (DONE_WORK, ROUTING):
            anchored = bool(_one_line(item.get("fact")))
            # Nothing on the row says where a recorded card sits, so it is
            # under the card whenever the card has children.
            under = kind == DONE_WORK
            whole = kind == ROUTING or item.get("covers") == "whole"
            no_code = kind == DONE_WORK and item.get("no_code") is True
        else:
            anchored = False
        # A done-work or routing item the runner did not confirm is dropped,
        # never shown: on the page it would read like the runner's own line.
        if anchored or kind not in (DONE_WORK, ROUTING):
            weighed.append(item)
        if anchored:
            counted.append((kind, under, whole, no_code))
    if not counted:
        return {"verdict": UNVERIFIED, "reason": NO_PROOF, "proof": [],
                "rested_on": []}
    # The child rule: a Cancel of a card with children counts only a Done
    # card not under it, and a routing fact — never a `file:line` quote,
    # which shows a line exists, not who landed it.
    if verdict in CANCELS and children:
        counted = [c for c in counted
                   if c[0] == ROUTING or c[0] == DONE_WORK and not c[1]]
        if not counted:
            return {"verdict": UNVERIFIED, "reason": CHILD_PROOF, "proof": [],
                    "rested_on": []}
    # The no-code rule (DRE-7485), on what the child rule left: a Cancel of
    # a `no-code` card counts only a Done `no-code` card. A merged pull
    # request from any other card, a routing fact and a `file:line` quote
    # show that code landed or jobs ran, not that the operator work was
    # done. The items set aside stay in `proof`, shown and not counted.
    if verdict in CANCELS and _is_no_code_card(row):
        counted = [c for c in counted if c[0] == DONE_WORK and c[3]]
        if not counted:
            return {"verdict": UNVERIFIED, "reason": NO_CODE_PROOF,
                    "proof": [], "rested_on": []}
    supplied = (_supplied(row) if not recorded or isinstance(
        row.get("context"), dict) else set(RESTED_ON[3:]))
    words = {c[0] for c in counted} | {
        w for w in (declared if isinstance(declared, list) else [])
        if isinstance(w, str) and w in RESTED_ON[3:] and w in supplied}
    found = {"verdict": verdict, "reason": None, "proof": weighed,
             "rested_on": [w for w in RESTED_ON if w in words]}
    if verdict in CANCELS and any(c[0] == DONE_WORK and not c[2]
                                  for c in counted):
        found.update(verdict=PARTLY_SOLVED, adjusted=ADJUSTED)
    return found


def _lookup_state(row: dict) -> str:
    """The row's lookup state (DRE-5458): `none` for a card that names no
    file or is excluded, `failed` or `ok` once `fold` decided it, and
    `not-run` when no `fold` ran."""
    look = row.get("lookups")
    if (row.get("excluded") or not isinstance(look, dict)
            or look.get("looked_up") is not True):
        return _LOOKUP_NONE
    if look.get("ok") is False:
        return _LOOKUP_FAILED
    return _LOOKUP_OK if look.get("ok") is True else _LOOKUP_NOT_RUN


def judge(raw_path, *, card: str, row: dict, outcome: str) -> dict:
    """`{verdict, summary, proof, reason, lookup}` — the answer as the
    proposal may read it, and on one that stood `rested_on` (DRE-7240), and
    `adjusted` on a Cancel a partial pull request made `partly-solved`. The
    target row first, then the step, then the file, then `_weigh`."""
    # The lookup state FIRST, and on every answer — the unmapped one too, so
    # a morning of unmapped cards still counts in DRE-5317's stop.
    lookup = _lookup_state(row)

    def unverified(reason: str, summary: str) -> dict:
        return {"verdict": UNVERIFIED, "summary": summary, "proof": [],
                "reason": reason, "lookup": lookup}

    # Off the ROW, before anything else: `targets` decided it, and no raw
    # answer — and no step outcome — can change it.
    if row.get("excluded"):
        return {"verdict": EXCLUDED, "proof": [],
                "summary": "Not judged: the card was excluded before any "
                           "agent read it.",
                "reason": _one_line(row["excluded"]), "lookup": lookup}
    # A row written before DRE-5746 made the unmapped repo an exclusion in
    # `targets`: the same answer here, so no older targets file can put it
    # back on the Planning list.
    if _is_unmapped(row):
        return {"verdict": EXCLUDED, "proof": [],
                "summary": "Not judged: the card's repo is not one the "
                           "pipeline can check out.",
                "reason": unmapped_reason(row), "lookup": lookup}
    if lookup == _LOOKUP_FAILED:
        return unverified(
            groom_lookups.LOOKUP_FAILED + _one_line(row["lookups"].get("why")),
            "Not judged: the lookup in the card's own repo did not answer, "
            "so the agent's answer was not used.")
    if outcome != "success":
        reason = STEP_SKIPPED if outcome == "skipped" else STEP_FAILED
        return unverified(reason, f"The agent step did not succeed "
                                  f"({outcome or 'no outcome'}), so nothing "
                                  f"was verified.")
    if not raw_path or not os.path.isfile(raw_path):
        return unverified(NO_FILE, f"The agent wrote no {RAW_FILE}.")
    try:
        doc = _load(raw_path)
        if (not isinstance(doc, dict) or doc.get("card") != card
                or doc.get("verdict") not in VERDICTS
                # The model may not exclude a card: only `targets` may.
                or doc.get("verdict") == EXCLUDED
                or not isinstance(doc.get("summary"), str)
                or not doc["summary"].strip()
                or not isinstance(doc.get("proof"), list)):
            raise _Unreadable
        proof = [_proof_item(item) for item in doc["proof"]]
    except (OSError, ValueError, _Unreadable):
        return unverified(UNREADABLE, f"The agent's {RAW_FILE} could not be "
                                      f"read as an answer.")
    summary = sanitize_untrusted.sanitize_line(doc["summary"])
    if doc["verdict"] == UNVERIFIED:
        return unverified(NO_PROOF, summary)
    # One anchored item at least, checked against what the runner itself
    # handed the agent — and for a Cancel, the child rule and the partial
    # pull request (DRE-7240).
    weighed = _weigh(doc["verdict"], proof, row, doc.get("rested_on"))
    verdict = weighed["verdict"]
    if verdict == UNVERIFIED:
        return unverified(weighed["reason"], summary)
    answer = {**weighed, "summary": summary, "lookup": lookup}
    # The drafted body, read on `partly-solved` only (DRE-6666), with the
    # digest of the body it rewrites. Absent or not a string is no draft —
    # the verdict stands either way.
    if verdict == PARTLY_SOLVED:
        answer.update(rewrite=_draft(doc.get("rewrite")),
                      body_digest=_digest(row.get("body_digest")))
    return answer


def _draft(value) -> str | None:
    """A drafted body as `apply` carries it: a string with something in it,
    else None."""
    return value if isinstance(value, str) and value.strip() else None


def _digest(value) -> str | None:
    """A body digest as `groomer.body_digest` writes it, else None."""
    return (value if isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{12}", value) else None)


def spend(execution_file) -> dict:
    record = execution_result.load_execution(execution_file) if execution_file else None
    scalars = execution_result.spend_scalars(record)
    cost = scalars.get("total_cost_usd")
    duration = scalars.get("duration_ms")
    return {"cost_usd": float(cost) if cost is not None else None,
            "duration_ms": int(duration) if duration is not None else None,
            "model": planning_classify.answered_model(record)}


def verdict(*, card: str, rows: list[dict], raw, execution_file,
            outcome: str, started_at) -> dict:
    row = _target(rows, card)
    answer = judge(raw, card=card, row=row, outcome=outcome)
    return {"card": card, **answer, **spend(execution_file),
            "started_at": started_at, "finished_at": _now()}


def _started(path) -> str | None:
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read().strip()
    except OSError:
        return None
    return text if _moment(text) else None


# --------------------------------------------------------------------------- #
# apply                                                                        #
# --------------------------------------------------------------------------- #

def read_verdicts(directory) -> dict[str, dict]:
    """Every `verdict.json` under the directory — one per downloaded
    artifact — by card. A file that cannot be read is not a verdict."""
    found: dict[str, dict] = {}
    for path in sorted(Path(directory).rglob(VERDICT_FILE)):
        try:
            doc = _load(path)
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and isinstance(doc.get("card"), str):
            found.setdefault(doc["card"], doc)
    return found


def _mark(row: dict, doc: dict | None) -> dict:
    """The `verify` field a verified row carries, plus the two times the
    wall clock is read from, and the lookup state on every mark (DRE-5458):
    the document's, else `none` for a row excluded, else `not-run` — an
    unknown never reads as a failure."""
    found = doc.get("lookup") if isinstance(doc, dict) else None
    lookup = (found if found in groom_lookups.LOOKUP_STATES
              else _LOOKUP_NONE if row.get("excluded") else _LOOKUP_NOT_RUN)
    blank = {"summary": None, "proof": [], "cost_usd": None,
             "duration_ms": None, "model": None, "started_at": None,
             "finished_at": None, "lookup": lookup, "rested_on": []}
    if row.get("excluded"):
        return {**blank, **_spend_of(doc), "verdict": EXCLUDED,
                "reason": _one_line(row["excluded"])}
    # `apply` in the workflow has no targets file, so a document saying
    # `excluded` is how it learns — believed only with one of the five
    # reasons, and never over a row that says the card was not excluded.
    if (isinstance(doc, dict) and doc.get("verdict") == EXCLUDED
            and "excluded" not in row and is_exclusion(doc.get("reason"))):
        return {**blank, **_spend_of(doc), "verdict": EXCLUDED,
                "summary": doc.get("summary"),
                "reason": _one_line(doc["reason"])}
    if _is_unmapped(row):
        return {**blank, **_spend_of(doc), "verdict": EXCLUDED,
                "reason": unmapped_reason(row)}
    if doc is None:
        return {**blank, "verdict": UNVERIFIED, "reason": NO_ARTIFACT}
    mark = {**blank, **_spend_of(doc),
            "verdict": doc.get("verdict"),
            "summary": doc.get("summary"),
            "proof": [p for p in (doc.get("proof") if isinstance(
                doc.get("proof"), list) else []) if isinstance(p, dict)],
            "reason": doc.get("reason")}
    if mark["verdict"] not in VERDICTS or mark["verdict"] == EXCLUDED:
        mark.update(verdict=UNVERIFIED, reason=UNREADABLE, proof=[])
    elif mark["verdict"] not in _UNPROVED:
        # The proof rules again, over the same row (DRE-7240): `verdict`
        # never writes an answer that fails them, and a file that says one
        # anyway is not allowed to stand, or cancel a card, on it — no
        # anchored item, an epic's Cancel on a child's evidence, or a Cancel
        # on a pull request that did part of the card.
        weighed = _weigh(mark["verdict"], mark["proof"], row,
                         doc.get("rested_on"), recorded=True)
        if (weighed["verdict"] == PARTLY_SOLVED
                and doc.get("adjusted") == ADJUSTED):
            weighed["adjusted"] = ADJUSTED
        mark.update(weighed)
    elif mark["verdict"] == UNVERIFIED and not mark["reason"]:
        mark["reason"] = NO_PROOF
    elif mark["verdict"] == UNVERIFIED and not is_unverified_reason(
            mark["reason"]):
        # Only the exact reasons reach the page (DRE-5746).
        mark.update(reason=UNREADABLE, proof=[])
    elif mark["verdict"] != UNVERIFIED:
        mark["reason"] = None
    # Only a `partly-solved` mark carries a draft (DRE-6666), so every other
    # mark keeps the shape it had.
    if mark["verdict"] == PARTLY_SOLVED:
        mark.update(rewrite=_draft(doc.get("rewrite")),
                    body_digest=_digest(doc.get("body_digest")))
    return mark


def _spend_of(doc: dict | None) -> dict:
    doc = doc or {}
    cost, duration, model = (doc.get("cost_usd"), doc.get("duration_ms"),
                             doc.get("model"))
    return {
        "cost_usd": (cost if isinstance(cost, (int, float))
                     and not isinstance(cost, bool) else None),
        "duration_ms": (duration if isinstance(duration, int)
                        and not isinstance(duration, bool) else None),
        "model": model if isinstance(model, str) else None,
        "started_at": doc.get("started_at"),
        "finished_at": doc.get("finished_at"),
    }


def cancel_reason(mark: dict) -> str:
    """`<verdict>: <summary>`, then each proof as `groomer.proof_line`
    writes it — `file:line — quote`, `<fact> — quote` or `source — quote`
    — the line the CEO reads and the drain writes onto the
    card. One line, defanged like every other reason on the page."""
    parts = [f"{mark['verdict']}: {_one_line(mark.get('summary'))}"]
    parts += [groomer.proof_line(item) for item in mark.get("proof") or []]
    return groomer.defang_reason("; ".join(parts))[0]


def _excluded_fields(mark: dict, prefix: str = EXCLUDED_PREFIX) -> dict:
    """What a `not-now` or `sequence` row of an excluded card says — or, with
    `UNVERIFIED_PREFIX`, of a Planning card nobody could check (DRE-6666)."""
    return {"reason": prefix + _one_line(mark.get("reason")),
            "cycle": None, "cycle_id": None, "projected": False,
            "trigger": None, "evidence": None, "judged": False, "reasons": {}}


def _rewrite_row(slot: dict, mark: dict) -> dict:
    """One Rewrite first row (DRE-6666): the Planning row's card, the agent's
    summary of what remains, its draft or None, and the digest of the body
    the draft rewrites. A draft bound to no body is no draft: `post` could
    never tell whether it still matches the card."""
    digest = mark.get("body_digest") or ""
    return {"identifier": slot["identifier"], "title": slot.get("title"),
            "repo": slot.get("repo"), "epic": slot.get("epic"),
            "band": slot.get("band"), "position": None,
            "summary": mark.get("summary"),
            "draft": mark.get("rewrite") if digest else None,
            "body_digest": digest}


def _verify_field(mark: dict) -> dict:
    field = {k: mark.get(k) for k in ("verdict", "summary", "proof", "reason",
                                      "cost_usd", "duration_ms", "model")}
    # What the verdict rested on (DRE-7240), on every row.
    field["rested_on"] = list(mark.get("rested_on") or [])
    # Only on a Cancel the guard refused (DRE-5309), and on a Cancel a
    # partial pull request turned `partly-solved` (DRE-7240), so every other
    # row keeps the shape it had.
    if mark.get("refused"):
        field["refused"] = mark["refused"]
    if mark.get("adjusted"):
        field["adjusted"] = mark["adjusted"]
    return field


def _target_rows(proposal: dict, rows: list[dict] | None,
                 repo_map: dict) -> list[dict]:
    """`--targets`, else the record's `verify_targets`, else the window
    `targets` would have listed, mapped through the same repo map — so an
    unmapped card is known to be one even when no targets file came back."""
    if rows is not None:
        return rows
    recorded = proposal.get("verify_targets")
    if isinstance(recorded, list):
        return recorded
    by_seq = {r["identifier"]: r for r in proposal["sequence"]}
    out = []
    for identifier, which in window(proposal):
        repository, slug = _repo(by_seq.get(identifier) or {}, repo_map)
        out.append({"card": identifier, "repository": repository,
                    "repo_slug": slug, "list": which})
    return out


def apply(proposal: dict, found: dict[str, dict],
          target_rows: list[dict] | None = None, *,
          repo_map: dict | None = None) -> dict:
    if repo_map is None:
        repo_map = _load(REPO_MAP)
    rows = [r for r in _target_rows(proposal, target_rows, repo_map)
            if isinstance(r, dict) and isinstance(r.get("card"), str)]
    marks = {r["card"]: _mark(r, found.get(r["card"])) for r in rows}
    outcomes, seq = proposal["outcomes"], proposal["sequence"]
    by_seq = {r["identifier"]: r for r in seq}
    now = sorted(outcomes["now"], key=lambda r: r["position"])
    waiting = {r["identifier"]: r for r in outcomes["not-now"]}

    # The spares, in target order: cards the proposal left waiting in a
    # cycle. A card with no cycle was declined by the read and has no slot to
    # take, whatever its answer.
    spare_ids = [r["card"] for r in rows if r["card"] in waiting
                 and waiting[r["card"]].get("reconsidered_in") is not None]
    queue = iter(i for i in spare_ids if marks[i]["verdict"] == STILL_NEEDED)

    # The cancel guard (DRE-5309): an epic with an open child is never a
    # Cancel, whatever the agent proved about its text. A refused card keeps
    # the place it had — its Planning slot, or its wait in `not-now`.
    refused = proposal.setdefault("cancels_refused", [])

    def refuse(identifier: str) -> bool:
        if marks[identifier]["verdict"] not in CANCELS:
            return False
        # …and the proof check every Cancel writer asks (DRE-7241), of the
        # row this one would write: the verdict's own proof items.
        refusal = groomer.cancel_refusal(
            {"identifier": identifier, **(by_seq.get(identifier) or {})}
        ) or groomer.cancel_proof_refusal(
            {**(by_seq.get(identifier) or {}), "identifier": identifier,
             "source": CANCEL_SOURCE, "proof": marks[identifier]["proof"]})
        if refusal is None:
            return False
        marks[identifier]["refused"] = refusal
        refused.append({"identifier": identifier, "refusal": refusal,
                        "source": CANCEL_SOURCE})
        return True

    canceled: list[str] = []
    promoted: dict[str, dict] = {}
    rewrite: list[dict] = []
    unchecked: list[str] = []
    kept, unfilled = [], 0
    for slot in now:
        identifier = slot["identifier"]
        verdict_ = marks.get(identifier, {}).get("verdict")
        if (verdict_ not in CANCELS and verdict_ not in _LEAVES
                or identifier in marks and refuse(identifier)):
            kept.append(slot)
            continue
        # An excluded card leaves the Planning list by the same walk a
        # Cancel takes, and goes on no other list: nothing moves it. So does
        # one nobody could check (DRE-6666): it waits in Intake. And a
        # partly-solved one goes on the Rewrite first list — its text no
        # longer matches the code, so it is rewritten before it is planned.
        if verdict_ in CANCELS:
            canceled.append(identifier)
        elif verdict_ == PARTLY_SOLVED:
            rewrite.append(_rewrite_row(slot, marks[identifier]))
        elif verdict_ == UNVERIFIED:
            unchecked.append(identifier)
        taker = next(queue, None)
        if taker is None:
            # `slots_unfilled` counts what a Cancel emptied, as the page
            # says; every other card that left is named under its own
            # heading.
            if verdict_ in CANCELS:
                unfilled += 1
            continue
        promoted[taker] = slot
        base = by_seq.get(taker) or waiting[taker]
        row = {k: base.get(k) for k in _NOW_FIELDS}
        row.update(identifier=taker, position=slot["position"],
                   cycle=slot.get("cycle"), cycle_id=slot.get("cycle_id"))
        if base.get("held"):
            row["held"] = True
        row.update(trigger=None, evidence=None, judged=False, reasons={})
        kept.append(row)
    # A spare proved done elsewhere, obsolete or not worth it is canceled
    # the same way, in order.
    canceled += [i for i in spare_ids
                 if marks[i]["verdict"] in CANCELS and i not in promoted
                 and not refuse(i)]

    # The list is in the rules' order (DRE-5858): each card's place in the
    # sequence `propose` walked, never the slot a spare inherited — so a
    # promoted spare follows every card the rules placed, and is numbered
    # from 1 with them. The rules' reason names that number, so it is
    # rewritten after it — on a promoted spare, and on any card that moved
    # up. A reason the rules did not write names no number and is kept.
    kept.sort(key=lambda r: (by_seq.get(r["identifier"]) or r)["position"])
    for n, row in enumerate(kept, 1):
        ours = (row["identifier"] in promoted
                or row.get("reason") == groomer._rules_reason("now", row))
        row["position"] = n
        if ours:
            row["reason"] = groomer._rules_reason("now", row)
    outcomes["now"] = kept
    # The Rewrite first list, in the rules' order and numbered from 1
    # (DRE-6666). Written on every applied record, `[]` on a morning with
    # none; not in the id's digest, as the Not ready list is not.
    rewrite.sort(key=lambda r: (by_seq.get(r["identifier"]) or {}).get(
        "position") or 0)
    for n, row in enumerate(rewrite, 1):
        row["position"] = n
    outcomes[REWRITE] = rewrite
    rewritten = {r["identifier"] for r in rewrite}
    gone = set(canceled) | set(promoted)
    outcomes["not-now"] = [r for r in outcomes["not-now"]
                           if r["identifier"] not in gone]
    # Every excluded card, Planning or spare, waits in `not-now` with the
    # reason and nothing scheduled: no cycle, and no trigger for "Not now"
    # to invent a plan from. It stays in Intake.
    excluded = [r["card"] for r in rows if marks[r["card"]]["verdict"] == EXCLUDED]
    waiting_now = {r["identifier"]: r for r in outcomes["not-now"]}
    for identifier in excluded:
        row = waiting_now.get(identifier)
        if row is None:
            base = by_seq.get(identifier) or {}
            row = {"identifier": identifier, "title": base.get("title"),
                   "repo": base.get("repo"), "older_than_window": False}
            outcomes["not-now"].append(row)
        row.update(_excluded_fields(marks[identifier]),
                   reconsidered_in=None)
    # A Planning card nobody could check waits there the same way (DRE-6666):
    # nothing scheduled, so it stays in Intake and is judged again tomorrow.
    for identifier in unchecked:
        base = by_seq.get(identifier) or {}
        outcomes["not-now"].append({
            "identifier": identifier, "title": base.get("title"),
            "repo": base.get("repo"), "older_than_window": False,
            **_excluded_fields(marks[identifier], UNVERIFIED_PREFIX),
            "reconsidered_in": None})
    for identifier in canceled:
        base = by_seq.get(identifier) or {}
        reason = cancel_reason(marks[identifier])
        outcomes["dead"].append({
            "identifier": identifier, "title": base.get("title"),
            "repo": base.get("repo"), "superseded_by": None,
            "source": CANCEL_SOURCE, "position": len(outcomes["dead"]) + 1,
            "epic": base.get("epic"), "band": base.get("band"),
            "reason": reason, "trigger": None, "evidence": reason,
            "judged": False, "reasons": {},
            # The verdict's own proof items, with the runner's `fact` lines,
            # and what it rested on (DRE-7241) — the reason ends with them.
            "proof": [dict(item) for item in marks[identifier]["proof"]],
            "rested_on": list(marks[identifier].get("rested_on") or [])})

    by_now = {r["identifier"]: r for r in kept}
    by_dead = {r["identifier"]: r for r in outcomes["dead"]}
    for row in seq:
        identifier = row["identifier"]
        if identifier in by_dead and identifier in canceled:
            dead = by_dead[identifier]
            row.update(outcome="dead", cycle=None, cycle_id=None,
                       projected=False, source=CANCEL_SOURCE,
                       reason=dead["reason"], trigger=None,
                       evidence=dead["evidence"], judged=False, reasons={})
        elif identifier in promoted:
            now_row = by_now[identifier]
            row.update(outcome="now", cycle=now_row["cycle"],
                       cycle_id=now_row["cycle_id"], reason=now_row["reason"],
                       trigger=None)
        elif identifier in excluded:
            row.update(_excluded_fields(marks[identifier]), outcome="not-now")
        elif identifier in unchecked:
            row.update(_excluded_fields(marks[identifier], UNVERIFIED_PREFIX),
                       outcome="not-now")
        elif identifier in rewritten:
            row.update(outcome=REWRITE, cycle=None, cycle_id=None,
                       projected=False, trigger=None)

    for rows_ in (outcomes["now"], outcomes["not-now"], outcomes["dead"],
                  outcomes[REWRITE], seq):
        for row in rows_:
            if row["identifier"] in marks:
                row["verify"] = _verify_field(marks[row["identifier"]])

    proposal["batch"]["cards"] = len(kept)
    proposal["deprioritised"] = groomer._deprioritised(proposal)
    order = [r["card"] for r in rows]
    proposal["verify"] = {**summary(marks, order, unfilled),
                          **stop(proposal, marks, order, repo_map)}
    groomer.assert_disjoint(proposal)
    proposal["id"] = groomer.proposal_id(proposal)
    return proposal


#: The two reasons a morning posts no proposal (DRE-5317), and the clause
#: added when the header's merged-PR count failed too.
ALL_LOOKUPS_FAILED = "the lookup failed for every card: "
MERGED_PRS_UNREAD = ("no reader could see merged pull requests this morning: "
                     "the check searched no owner — ")
COUNT_UNREAD_TOO = "; the merged-PR count was unread too"


def _count_unread(proposal: dict, repo_map: dict) -> bool:
    """Was the header's merged-PR count — the other 2026-09-29 reader —
    asked for, and did it fail? A `--no-judgement` run never asked, and a
    pack with every section unread is the shape of one that read no pack
    (`groomer._EMPTY_PACK`), so neither says the count failed."""
    block = proposal.get("judgement") or {}
    if block.get("enabled") is not True:
        return False
    unread = set((block.get("pack") or {}).get("unread") or ())
    if set(groom_context.SECTIONS) <= unread:
        return False
    if "merged_prs" in unread:
        return True
    owners = {str(full).split("/")[0] for full in (repo_map or {}).values()}
    return bool(owners) and all(f"merged_prs:{o}" in unread for o in owners)


def stop(proposal: dict, marks: dict[str, dict], order: list[str],
         repo_map: dict) -> dict:
    """The four keys `groomer.py post` and the receipt read (DRE-5317).

    Read off the marks and the verification record, never the target rows:
    the workflow's apply step has none. A mark with lookup `none` and an
    excluded mark count on neither side, so one no-file card can neither
    fire the stop nor hold it off.
    """
    judged = [i for i in order if marks[i]["verdict"] != EXCLUDED]
    failed_ = [i for i in judged if marks[i].get("lookup") == _LOOKUP_FAILED]
    all_failed = bool(failed_) and not any(
        marks[i].get("lookup") in (_LOOKUP_OK, _LOOKUP_NOT_RUN) for i in judged)
    verification = proposal.get("verification") or {}
    unread = (verification.get("merged_prs_searched") == []
              and any(r.get("list") in ("planning", "spare")
                      for r in verification.get("cards") or ()))
    why = None
    if all_failed:
        reason = _one_line(marks[failed_[0]].get("reason"))
        if reason.startswith(groom_lookups.LOOKUP_FAILED):
            reason = reason[len(groom_lookups.LOOKUP_FAILED):]
        why = ALL_LOOKUPS_FAILED + reason
    elif unread:
        gap = ((verification.get("unread") or {}).get("merged_prs") or {})
        why = MERGED_PRS_UNREAD + _one_line(
            gap.get("why") or "no reason was recorded")
    if why and _count_unread(proposal, repo_map):
        why += COUNT_UNREAD_TOO
    return {"lookups_failed": failed_, "all_lookups_failed": all_failed,
            "merged_prs_unread": unread, "not_posted_why": why}


def summary(marks: dict[str, dict], order: list[str], unfilled: int) -> dict:
    counts = {v: 0 for v in VERDICTS}
    for identifier in order:
        counts[marks[identifier]["verdict"]] += 1
    costs = [m["cost_usd"] for m in marks.values() if m["cost_usd"] is not None]
    starts = [t for t in (_moment(m["started_at"]) for m in marks.values()) if t]
    ends = [t for t in (_moment(m["finished_at"]) for m in marks.values()) if t]
    # The span from the first agent's start to the last one's finish — the
    # agents run side by side, so the durations' sum is not how long it took.
    wall = (round((max(ends) - min(starts)).total_seconds())
            if starts and ends else None)
    return {
        "cards": len(order),
        "counts": counts,
        "cost_usd": round(sum(costs), 6) if costs else None,
        "wall_clock_seconds": wall,
        "unverified": [i for i in order if marks[i]["verdict"] == UNVERIFIED],
        # `{"identifier", "reason"}` per card `targets` excluded without
        # judgement, in target order.
        "excluded": [{"identifier": i, "reason": marks[i]["reason"]}
                     for i in order if marks[i]["verdict"] == EXCLUDED],
        "slots_unfilled": unfilled,
    }


# --------------------------------------------------------------------------- #
# the command line                                                             #
# --------------------------------------------------------------------------- #

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("targets", help="the cards to verify, and the matrix")
    p.add_argument("--proposal", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--matrix-out", dest="matrix_out", required=True)
    p.add_argument("--repo-map", dest="repo_map", default=str(REPO_MAP))

    p = sub.add_parser("prepare", help="one card's agent input")
    p.add_argument("--targets", required=True)
    p.add_argument("--card", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--started-at-out", dest="started_at_out", required=True)
    p.add_argument("--brief", default=str(BRIEF))

    p = sub.add_parser("verdict", help="the agent's answer, in the fixed shape")
    p.add_argument("--card", required=True)
    p.add_argument("--targets", required=True)
    p.add_argument("--raw", required=True)
    p.add_argument("--execution-file", dest="execution_file", default="")
    p.add_argument("--step-outcome", dest="step_outcome", required=True)
    p.add_argument("--started-at", dest="started_at", required=True)
    p.add_argument("--out", required=True)

    p = sub.add_parser("apply", help="write the verdicts onto the proposal")
    p.add_argument("--proposal", required=True)
    p.add_argument("--verdicts", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--targets")
    p.add_argument("--repo-map", dest="repo_map", default=str(REPO_MAP))

    p = sub.add_parser("exclusion",
                       help="why one card is excluded, or none; writes nothing")
    p.add_argument("--card", required=True)
    return parser


def main(argv=None, *, lops=None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args, lops=lops or linear_ops)
    except VerifyError as e:
        print(f"groom-verify: {e}", file=sys.stderr)
        return 2


def _run(args, *, lops) -> int:
    if args.command == "targets":
        proposal = _load(args.proposal)
        rows = targets(proposal, lops=lops, repo_map=_load(args.repo_map))
        _dump(args.out, rows)
        _dump(args.matrix_out, matrix(rows))
        excluded = [f"{r['card']} ({r['excluded']})" for r in rows
                    if r.get("excluded")]
        print(f"groom-verify: {len(rows)} card(s) to verify"
              + (f"; excluded without judgement: {', '.join(excluded)}"
                 if excluded else ""))
        return 0

    if args.command == "exclusion":
        try:
            issue = _read_card(lops, args.card)
        except Exception as e:  # noqa: BLE001 — an unread card is said, and exit 1
            print(f"groom-verify: {args.card} could not be read: "
                  f"{_one_line(e) or type(e).__name__}", file=sys.stderr)
            return 1
        print(f"exclusion: {args.card} "
              f"{exclusion(issue, now=_utcnow()) or 'none'}")
        return 0

    if args.command == "prepare":
        started = _now()
        with open(args.started_at_out, "w", encoding="utf-8") as fh:
            fh.write(started + "\n")
        brief = Path(args.brief).read_text(encoding="utf-8")
        text = prepare(_targets_file(args.targets), args.card, brief=brief)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        if text.strip() == NOT_VERIFIABLE or text.startswith(EXCLUDED_PREFIX):
            print(text.strip())
        else:
            print(f"groom-verify: wrote the agent input for {args.card}")
        return 0

    if args.command == "verdict":
        doc = verdict(card=args.card, rows=_targets_file(args.targets),
                      raw=args.raw, execution_file=args.execution_file,
                      outcome=args.step_outcome,
                      started_at=_started(args.started_at))
        _dump(args.out, doc)
        print(f"groom-verify: {args.card} — {doc['verdict']}"
              + (f" ({doc['reason']})" if doc["reason"] else ""))
        return 0

    proposal = _load(args.proposal)
    rows = _targets_file(args.targets) if args.targets else None
    before = proposal.get("id")
    after = apply(proposal, read_verdicts(args.verdicts), rows,
                  repo_map=_load(args.repo_map))
    _dump(args.out, after)
    block = after["verify"]
    print(f"groom-verify: {block['cards']} card(s) — "
          + ", ".join(f"{n} {v}" for v, n in block["counts"].items())
          + f"; {block['slots_unfilled']} slot(s) unfilled; "
            f"id {before} → {after['id']}"
          + (f"; not posted — {block['not_posted_why']}"
             if block["not_posted_why"] else ""))
    return 0


def __getattr__(name: str):
    """`groom_verify_agent._EXCLUSION_RE` — the name readers have always used
    (PEP 562), built from `_exclusion_re` on each read so the vocabulary
    decides it (DRE-6226). Anything else is the AttributeError it would have
    been."""
    if name == "_EXCLUSION_RE":
        return _exclusion_re()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == "__main__":                                  # pragma: no cover
    sys.exit(main())
