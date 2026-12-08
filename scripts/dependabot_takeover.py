#!/usr/bin/env python3
"""A takeover card for a Dependabot pull request the critic rejected (DRE-9540).

When the critic sends a Dependabot pull request back, nothing picks it up. The
fix agent works only `agent/*`, `repair/*` and the onboarding run's
`bot/onboard-<slug>` branches (`reconcile.FIX_BRANCH_PREFIXES`;
`scripts/resolve_fix_pr.sh` stops on "not an agent branch"), and never
`dependabot/*`, because Dependabot rewrites its own branch and would throw a
fix away. On 2026-12-01 eight such pull requests sat open across agent-bureau,
bureau-pipeline, foundry and portico.

The answer is an ordinary fleet card that makes the same update on its own
`agent/DRE-<n>-…` branch, together with whatever the findings ask for. This
module says what that card is — its title, labels and body — which Dependabot
pull request earns one, the receipt the pull request is told, how each is
read back, and the notes the two endings write (DRE-9542, below
`receipt_card`). It reads nothing from GitHub or Linear: the reconcile sweep that
files the cards (DRE-9541) hands it the pull request it already holds, and finds
a filed card again through `linear_ops.find_by_pr_url(url,
prefix=TAKES_OVER_PREFIX)`.

THE JOIN. The card body's first line is `**Takes over:** <url>`. It is not
`dependabot_card`'s `**Pull request:** <url>` line on purpose: the automation
card that line belongs to tracks the Dependabot pull request itself, and the
two lookups must never be handed each other's card.

Verdict text is read, never written. The critic's findings are quoted with the
verdict marker defanged and the critic's name left out, so a card or a comment
built here can never read as a verdict (`standards/untrusted-content.md`).
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dependabot_card  # noqa: E402
import merge_gate  # noqa: E402
from lane_contract import QUEUE_LANES  # noqa: E402 — the queue, under either name (DRE-6747)
import verdict_cause  # noqa: E402
import verdict_evidence  # noqa: E402

#: The card body's first line opens with this, then the pull request URL in
#: `<…>`. `linear_ops.find_by_pr_url(url, prefix=TAKES_OVER_PREFIX)` finds the
#: card by it.
TAKES_OVER_PREFIX = "**Takes over:** "

#: The receipt the sweep posts on the pull request, through
#: `pipeline_act.receipt("dependabot-taken-over", …)`. The only `*_TAG`
#: constant here: `pipeline_act` reads every one as a declared act.
RECEIPT_TAG = "dependabot-takeover"

#: The qa-bot App's login — the same literal as `reconcile.QA_BOT_LOGIN`,
#: compared the way `reconcile.is_qa_bot_comment` compares it (a test pins the
#: two equal; `reconcile` cannot be imported without a live environment).
QA_BOT_LOGIN = "agent-bureau-qa-bot"

#: How a critic comment opens (`merge_gate.opens_with_marker`), and the name
#: no text built here may carry.
_CRITIC_MARKER = "QA Critic"

#: Names a quote must not carry, and what it says instead.
_UNSPOKEN_NAMES = {_CRITIC_MARKER: "the critic", "QA Verifier": "the verifier"}

_VERDICT_MARK = "VERDICT:"
_BLOCKING = "REQUEST_CHANGES"

#: How much of the critic's findings section the card quotes, fence included.
FINDINGS_LIMIT = 6000
_TRUNCATED = "… (truncated — the whole verdict is on the pull request)"

ALREADY_ON_DEFAULT_BRANCH = (
    "If the default branch already carries every version this pull request "
    "proposes — another takeover card can make the same update first, as "
    "agent-bureau #4772 and #4773 both move `python:3.14-slim` — open no pull "
    "request: write a `nothing-to-change` blocker that attests each acceptance "
    "criterion against what the default branch carries, and the card is "
    "canceled with no diff."
)

#: Why a takeover's merge must leave the Dependabot pull request open
#: (DRE-9675): bureau-pipeline #1577 merged with a closing keyword before
#: Dependabot's number in its description, GitHub closed that pull request
#: itself, and the sweep found both finished and wrote no `🔀 takeover-merged:`
#: note. The sentence names the keywords but never puts one before a number or
#: a link, so a description copied from the card cannot set the trap off.
NO_CLOSING_KEYWORD = (
    "Never put a GitHub closing keyword — close, closes, closed, fix, fixes, "
    "fixed, resolve, resolves or resolved — directly before the Dependabot pull "
    "request's number or link anywhere in your own pull request's description: "
    "once your pull request merges, the sweep posts a note on the Dependabot "
    "pull request naming yours and then closes it itself, and a closing keyword "
    "closes it first, so that note is never written."
)

_RECEIPT_RE = re.compile(
    r"^\s*🔁\s+" + re.escape(RECEIPT_TAG) + r" @[0-9a-f]+: \S.*?\b(DRE-\d+)\b"
)


def _is_qa_bot(comment: dict) -> bool:
    login = (comment.get("author") or {}).get("login") or ""
    return login.removesuffix("[bot]") == QA_BOT_LOGIN


def _verdict_line(body: str | None) -> str | None:
    """The comment's line from where `VERDICT:` opens, or None."""
    for line in (body or "").splitlines():
        at = line.find(_VERDICT_MARK)
        if at >= 0:
            return line[at:].strip()
    return None


def newest_critic_verdict(pr: dict) -> tuple[dict, str | None, str | None] | None:
    """`(comment, decision, sha)` for the newest critic comment the qa-bot
    wrote, or None when it wrote none.

    A comment by any other author is invisible, not merely non-blocking, so a
    forged trailing comment cannot shadow the real verdict (DRE-1998). The
    verdict line is read by the two parsers the gate already trusts —
    `verdict_cause.verdict_decision` for the word and `merge_gate.verdict_sha`
    for the `@<sha>` binding — and either is None when the line does not say.
    """
    newest = None
    for comment in pr.get("comments") or []:
        if _is_qa_bot(comment) and merge_gate.opens_with_marker(comment.get("body"), _CRITIC_MARKER):
            newest = comment
    if newest is None:
        return None
    line = _verdict_line(newest.get("body"))
    if line is None:
        return (newest, None, None)
    return (newest, verdict_cause.verdict_decision(line), merge_gate.verdict_sha(line))


def is_takeover_candidate(pr: dict) -> bool:
    """A Dependabot pull request whose newest qa-bot verdict is REQUEST_CHANGES
    bound to the head it has now. An older head's rejection is not this head's:
    Dependabot may have pushed the fix, and the critic reviews it next."""
    author = (pr.get("author") or {}).get("login")
    if not dependabot_card.is_dependabot_pr(pr.get("headRefName"), author):
        return False
    verdict = newest_critic_verdict(pr)
    if verdict is None:
        return False
    _comment, decision, sha = verdict
    return decision == _BLOCKING and bool(sha) and sha == (pr.get("headRefOid") or "")


def takeover_title(repo_slug: str, number, pr_title: str | None) -> str:
    """`<slug>: take over Dependabot update #<n> — <pull request title>`, on one
    line, so `validate_card.repo_title_mismatch` reads the `<slug>:` prefix the
    `repo:` label names."""
    return dependabot_card._one_line(
        f"{repo_slug}: take over Dependabot update #{number} — "
        f"{dependabot_card._one_line(pr_title) or 'dependency update'}"
    )


def takeover_labels(repo_slug: str) -> list[str]:
    """`repo:<slug>` and the role. Never `automation` — that label keeps a card
    out of dispatch, and this card's whole point is an agent's run — and never
    `hand-built`, which is the CEO's alone."""
    return [f"repo:{repo_slug}", dependabot_card.ROLE_LABEL]


def _unspoken(text: str) -> str:
    for name, instead in _UNSPOKEN_NAMES.items():
        text = text.replace(name, instead)
    return text


def blocking_findings(verdict_body: str | None, limit: int = FINDINGS_LIMIT) -> str:
    """The verdict's `## For the fixing agent` section, fenced, or "" when it
    has none.

    `VERDICT:` is defanged and the critic is not named. A section longer than
    `limit` — the whole return, fence included — is cut with a line saying so.
    The fence is a backtick run longer than any inside the section, so evidence
    blocks the critic pasted stay inside one quote.
    """
    text = verdict_evidence.findings_section(verdict_body or "").strip()
    text = _unspoken(verdict_evidence.defang_verdict_markers(text))
    if not text:
        return ""
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)

    def fenced(inner: str) -> str:
        return f"{fence}text\n{inner}\n{fence}"

    if len(fenced(text)) > limit:
        room = max(0, limit - len(fenced("\n" + _TRUNCATED)))
        text = text[:room].rstrip() + "\n" + _TRUNCATED
    return fenced(text)


def _comment_url(comment: dict | None) -> str:
    return str((comment or {}).get("url") or (comment or {}).get("html_url") or "")


def takeover_body(pr: dict, repo_slug: str, verdict_comment: dict | None) -> str:
    """The card, in the order the sweep and the building agent read it: the
    join line, Dependabot's versions, the quoted findings, what to do, what to
    do when another takeover already did it, the closing keyword to keep out of
    the pull request's description, and the acceptance criteria."""
    url = str(pr.get("url") or "")
    number = pr.get("number")
    versions = dependabot_card.version_lines(pr.get("body"))
    verdict_url = _comment_url(verdict_comment)
    findings = blocking_findings((verdict_comment or {}).get("body"))
    lines = [
        f"{TAKES_OVER_PREFIX}<{url}>",
        "",
        f"Dependabot opened pull request #{number} in {repo_slug} — "
        f"`{dependabot_card._one_line(pr.get('title'))}` — and the critic sent it back. "
        "The fix loop does not work Dependabot's branch, because Dependabot rewrites "
        "it, so this card makes the same update on a branch of its own.",
        "",
        "## The update",
        "",
    ]
    if versions:
        lines += ["What it moves, in Dependabot's words:", ""]
        lines += [f"- {v}" for v in versions]
    else:
        lines += [f"Dependabot's pull request names no versions in its body; read them on <{url}>."]
    lines += ["", "## What the review found", ""]
    if findings:
        lines += [f"The blocking findings, quoted from [the review]({verdict_url}):", "", findings]
    else:
        lines += [f"The review wrote no findings section; read it whole at {verdict_url or url}."]
    lines += [
        "",
        "## What to do",
        "",
        "Make the same update on this card's own `agent/DRE-<n>-…` branch together "
        "with the companion change the findings ask for, or add the ignore rule they "
        "name where they say the update should not land.",
        "",
        ALREADY_ON_DEFAULT_BRANCH,
        "",
        NO_CLOSING_KEYWORD,
        "",
        "## Acceptance criteria",
        "",
        f"- [ ] Every version the diff sets matches the one Dependabot pull request "
        f"#{number} proposes, listed under **The update** — or, where a finding says the "
        "update should not land, the diff sets none and adds the ignore rule instead.",
        "- [ ] Each blocking finding quoted under **What the review found** is answered "
        "in the diff by the change it asks for.",
    ]
    return "\n".join(lines) + "\n"


def takes_over_url(description: str | None) -> str | None:
    """The URL off the line that opens `**Takes over:** <…>`, or None. Reads
    Linear's stored shape of that line too — it keeps `<url>` as
    `[url](<url>)` — and never a `**Pull request:** <…>` line."""
    for line in (description or "").replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped.startswith(TAKES_OVER_PREFIX):
            continue
        rest = stripped[len(TAKES_OVER_PREFIX):]
        m = re.match(r"<([^<>\s]+)>", rest) or re.match(r"\[([^\]\s]+)\]\(<?([^()<>\s]+)>?\)", rest)
        if m and (m.lastindex == 1 or m.group(1) == m.group(2)):
            return m.group(1)
    return None


def receipt_detail(card: str, head_sha: str) -> str:
    """The pull request comment's body, before the act's trailer. The tag,
    head and card are what `receipt_card` reads back."""
    return (
        f"🔁 {RECEIPT_TAG} @{head_sha}: Dependabot's update is taken over by card {card} — "
        "an agent will make this update on its own branch, and this pull request will be closed when that merges."
    )


def receipt_card(comments, is_worker_bot_comment) -> str | None:
    """The card the newest takeover receipt names, whatever head it was bound
    to, or None. Only a comment `is_worker_bot_comment` accepts counts — the
    sweep passes `reconcile.is_worker_bot_comment` — so the same text from any
    other author is ignored."""
    card = None
    for comment in comments or []:
        if not is_worker_bot_comment(comment):
            continue
        m = _RECEIPT_RE.match(merge_gate.first_line(comment.get("body") or ""))
        if m:
            card = m.group(1).upper()
    return card


# ── The two endings (DRE-9542) ───────────────────────────────────────────────
# `reconcile.settle_dependabot_takeovers` settles the pair the receipt joins.
# When the takeover's pull request merges, the Dependabot pull request is told
# so and closed. When the Dependabot pull request closes or merges first, a
# takeover card nobody started is canceled, and one already under way is told.
#
# Each note opens with a marker of its own, read back so a second pass writes
# nothing: the superseded marker off the pull request's comments, the
# overtaken marker off the card's. They are `*_MARKER`, never `*_TAG`, because
# `pipeline_act` reads every `*_TAG` constant here as a declared act. No marker
# holds another, so a substring count of one never counts the other.

#: Opens the note on a Dependabot pull request whose takeover merged.
SUPERSEDED_MARKER = "🔀 takeover-merged:"
#: Opens the note on a takeover card canceled because its Dependabot pull
#: request went first.
CANCELED_MARKER = "🔀 takeover-not-needed:"
#: Opens the note on a takeover card already under way when its Dependabot
#: pull request went first.
OVERTAKEN_MARKER = "🔀 takeover-overtaken:"

#: The lanes a takeover card waits in before any agent starts it: filed into
#: Planning, waiting in Green Light on a question, or queued behind the
#: sweep's promotion. A card read in one of them, with no open pull request,
#: is canceled when its Dependabot pull request goes first. This is the
#: `Canceled` lane's eighth class in `config/lane-contract.json`, which names
#: each lane here — a lane added to the tuple is declared there first.
TAKEOVER_CANCEL_LANES = ("Intake", "Planning", "Green Light", "Triage") + QUEUE_LANES


def _went(pr_state: str | None) -> str:
    """How the Dependabot pull request went, in words."""
    return "merged" if (pr_state or "").upper() == "MERGED" else "closed without merging"


def superseded_note(merged_pr_url: str) -> str:
    """The worker bot's comment on a Dependabot pull request whose takeover
    merged, posted before the close. It names the merged pull request."""
    return (
        f"{SUPERSEDED_MARKER} the takeover pull request {merged_pr_url} merged, so the "
        "default branch carries this update. Closing this one as superseded."
    )


def carries_superseded_note(comments, is_worker_bot_comment) -> bool:
    """True when a comment `is_worker_bot_comment` accepts opens with the
    superseded marker. The same text from any other author is not the note."""
    return any(
        is_worker_bot_comment(c)
        and merge_gate.first_line(c.get("body") or "").lstrip().startswith(SUPERSEDED_MARKER)
        for c in comments or []
    )


def cancel_note(dependabot_pr_url: str, pr_state: str | None) -> str:
    """The comment on a takeover card canceled before any agent started it."""
    return (
        f"{CANCELED_MARKER} Dependabot's pull request {dependabot_pr_url} was "
        f"{_went(pr_state)} before an agent started this card, so the takeover is "
        "not needed. Canceled."
    )


def overtaken_note(dependabot_pr_url: str, pr_state: str | None) -> str:
    """The comment on a takeover card already under way, or with a pull
    request open, when its Dependabot pull request went first. The card is not
    canceled — that would race a running build — so the agent is told what to
    do instead, in the words the card's own body uses."""
    return (
        f"{OVERTAKEN_MARKER} Dependabot's pull request {dependabot_pr_url} was "
        f"{_went(pr_state)} while this card was under way, so it was not canceled. "
        "If the default branch already carries every version the update proposes, "
        "open no pull request and write a `nothing-to-change` blocker that attests "
        "each acceptance criterion against the default branch; that blocker cancels "
        "the card. Otherwise, finish the work as the card says."
    )
