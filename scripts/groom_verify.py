#!/usr/bin/env python3
"""The check before the proposal is posted — is any proposed card already done
or superseded? (DRE-4966)

The groomer reads each card's own description and nothing else about it. On
2026-09-26 that put DRE-2897 on the Planning list, although the evidence that
it was finished sat in three places the groomer never looked: a 2026-09-05
comment on the card saying it was superseded and not to be built from, PR #431,
and DRE-3230's description ("Supersedes the parentless DRE-2897"). The same
proposal offered to cancel DRE-3526 as superseded by DRE-4630 — a card still in
Intake that nobody had approved.

So before the proposal is posted this reads each card it would put in front of
the CEO against that evidence. **Deterministic, and no model call**: three
reads and a handful of anchored patterns, in seconds.

## What it reads, per card

The morning's Planning list plus `SPARE` cards after it, in proposal order —
and, with `sweep` on, every other card on offer after them (`sweep_window`,
DRE-7969), read the same three ways and moved to Cancel on its evidence with
no slot, which reverses DRE-4727's "waits its turn" for the check's own
evidence only:

  * **its comments** — one that DECLARES the card superseded, done, or not to
    be built (`_DECLARES`) is evidence, quoted;
  * **merged pull requests** — searched for the quoted `"DRE-N"` per fleet
    owner, each on that owner's own Bureau App token, which the Groom step
    carries under `groom_context.token_env(owner)` — `GH_TOKEN` for the
    pipeline's own owner, DRE-4964's contract (DRE-5746). A merged PR that is FOR the card is evidence,
    and only three things make it so (`_pr_is_for`, DRE-5857): a closing line
    in its body (`Closes`/`Fixes`/`Resolves DRE-N`), its branch
    `agent/DRE-N-…`, or the card carrying it as its own pull request
    attachment. Anything else is a mention, and a mention never is — this
    card's own pull request names four cards it does not deliver, and
    bureau-pipeline #415, which closes DRE-4058, says "the sibling card
    DRE-4059 covers…": the 10-05 proposal offered to cancel DRE-4059, live
    and unbuilt, on that sentence alone;
  * **other cards** — a card a Linear search finds, a `related` card, or a
    sibling under the same parent, whose text says it supersedes, replaces,
    absorbs or covers this one (`_covers`) and which is itself a real
    replacement (below).

The Cancel list's own rows are read the other way round: **a Cancel that says
"superseded by X" stands only if X is Done, a merged PR, or approved and in
flight.** Otherwise it is rejected, and the card stays on the Planning list
with the reason named. A replacement the check could not read does not stand
either — Cancel is the direction that is hard to undo. A row a person's
recorded Move to Cancel wrote (`RECORDED_CANCEL_SOURCE`, DRE-7826) names no
replacement and needs none: the check writes no row for it and never keeps it.

## What it does with what it finds

A card with evidence moves to the Cancel list with the first piece of it as
the reason, and the next spare takes its slot — walked in proposal order, so a
spare the morning never reaches is recorded and NOT cancelled early (DRE-4727:
a card outside the set waits its turn). `groomer.verify_proposal` re-proposes
with the answer, so the proposal id covers the checked lists.

**A source it could not read is said, never passed off as clean.** Each card
carries the sources that were unread for it, a card with no evidence and an
unread source is `unread` rather than `clean`, and a Planning card the check
never reached is `not_checked`. The page says all three.

The record (`proposal["verification"]`) carries, per card, the verdict, the
source and the evidence, so the proof card and the audit read it rather than
repeating the reads.
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bureau_read  # noqa: E402 — the board's bound, and a held read's skip
import door_reads  # noqa: E402 — a replacement's lane, off the door first (DRE-9313)
import groom_context  # noqa: E402 — the merged-PR reader DRE-4964 built
import lane_contract  # noqa: E402 — the lanes a replacement may be in
import planning_escalation  # noqa: E402 — the plain-English write guard

#: Cards read past the morning's Planning list, in proposal order — the slots a
#: failed card hands on are filled from these.
SPARE = 10

#: The three sources, in the order evidence is taken from them.
SOURCES = ("comments", "merged_prs", "other_cards")

#: How the page names each source.
SOURCE_NAMES = {
    "comments": "the card's comments",
    "merged_prs": "merged pull requests",
    "other_cards": "other cards",
}

#: The verdicts one record can carry. `cancel`, `clean` and `unread` are a
#: checked card's; the three `cancel-*` are a Cancel row's replacement read.
VERDICTS = ("cancel", "clean", "unread", "cancel-stands", "cancel-rejected",
            "cancel-kept")

#: Lanes a replacement card may be in and count as real. `Done` is done; the
#: rest are past Planning — a card only reaches them with a routing verdict,
#: which is what "approved" means on this board. The in-flight list is read
#: off the lane contract (`config/lane-contract.json`) at import: the live
#: lanes of its `work` segment other than `DONE`, in flow order, so a lane
#: the contract makes live joins it with no edit here (DRE-5348).
DONE = ("Done",)

#: A Cancel row a person's recorded Move to Cancel wrote (DRE-7826) —
#: `groomer.DEAD_FROM_RECORD`, written out because this module cannot import
#: `groomer` (the import runs the other way). Its reason is a decision, not a
#: replacement to read, so `check` writes no row for it and never keeps it.
RECORDED_CANCEL_SOURCE = "console-record"


def in_flight(contract: dict | None = None) -> tuple:
    """The live `work` lanes of the contract that are not `DONE`."""
    return tuple(lane["name"] for lane in lane_contract.lanes(contract=contract)
                 if lane["segment"] == "work" and lane["name"] not in DONE)


IN_FLIGHT = in_flight()

#: GitHub search allows five boolean operators a query, so five cards a query.
SEARCH_CHUNK = 5

#: How much of a comment the reason quotes.
QUOTE_CHARS = 300

# One checked card's reads: its comments, its relations, its parent's children
# and the cards a Linear search for its number finds. ONE request per card,
# because the whole fleet shares one Linear budget. The search term is the
# number alone: `searchIssues` answers a bare `DRE-N` with that card and
# nothing else (read live on 2026-09-27 — DRE-2897's search returned only
# itself, while "2897" found DRE-3230 among twenty).
CARD_QUERY = """query($id: String!, $term: String!) {
  issue(id: $id) {
    identifier
    comments(first: 50) { nodes { body createdAt } }
    attachments(first: 50) { nodes { url } }
    relations(first: 20) { nodes {
      type relatedIssue { identifier title description state { name } } } }
    inverseRelations(first: 20) { nodes {
      type issue { identifier title description state { name } } } }
    parent { identifier children(first: 50) { nodes {
      identifier title description state { name } } } }
  }
  searchIssues(term: $term, first: 25) { nodes {
    identifier title description state { name } } }
}"""

_CARD = re.compile(r"\bDRE-\d+\b")
_PR_URL = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)")

# A comment DECLARES the card finished — a mention is not a declaration, the
# lesson `groomer._SUPERSEDED_LINE` and the blocker grammar both learned
# (DRE-2670). Read per line, after the line's own markdown lead (`**`, `>`,
# `-`) is stripped: "Superseded" must OPEN a line; the others are phrases no
# sentence about something else writes.
_DECLARES = (
    re.compile(r"^superseded\b", re.I),
    re.compile(r"\b(?:do not|don't) build from\b", re.I),
    re.compile(r"\bnot to be built\b", re.I),
    re.compile(r"\bnothing left to build\b", re.I),
    re.compile(r"\b(?:this|it)\s+(?:card\s+|defect\s+|work\s+|bug\s+)?"
               r"(?:is|was|has been)\s+already\s+"
               r"(?:done|fixed|shipped|built|delivered|merged)\b", re.I),
)
_LINE_LEAD = re.compile(r"^[\s*_>#-]+")
_SUPERSEDED_BY = re.compile(
    r"\bsuperseded\s+by\s*:?\s*\**\s*(https://github\.com/\S+/pull/\d+|DRE-\d+)",
    re.I)


def _ref(identifier: str) -> str:
    """`DRE-12` and never `DRE-123` or `XDRE-12`."""
    return rf"(?<![A-Za-z0-9-]){re.escape(identifier)}(?!\d)"


def _declares(body: str) -> bool:
    for line in (body or "").splitlines():
        text = _LINE_LEAD.sub("", line).replace("**", "")
        if any(p.search(text) for p in _DECLARES):
            return True
    return False


def _quote(body: str) -> str:
    text = " ".join((body or "").replace("**", "").split())
    return text if len(text) <= QUOTE_CHARS else text[:QUOTE_CHARS - 1] + "…"


def _covers(identifier: str, text: str) -> re.Match | None:
    """A sentence saying another card supersedes, replaces, absorbs or covers
    this one. Naming it is not enough: an investigation card lists the
    follow-ups it filed, and a Done one would cancel every one of them."""
    return re.search(
        rf"\b(?:supersed(?:es|ing)|replaces|absorbs|covers|folds in)\b"
        rf"[^.\n]{{0,60}}?{_ref(identifier)}", text or "", re.I)


# A full stop ends a sentence only where whitespace or the text's end follows
# it: the `.` inside `groom_verify.py` or `v1.2` does not, or a path would be
# cut short before `_plain` could see it.
_STOP = re.compile(r"\.(?=\s|\Z)|\n")


def _sentence(text: str, match: re.Match) -> str:
    """The whole sentence `_covers` matched in (DRE-5305): back to the
    nearest full stop or newline before the match, on to the nearest after
    it, the full stop kept. The line's own markdown lead is not part of it."""
    start = 0
    for stop in _STOP.finditer(text, 0, match.start()):
        start = stop.end()
    after = _STOP.search(text, match.end())
    end = len(text) if after is None else (
        after.end() if after.group() == "." else after.start())
    return _LINE_LEAD.sub("", text[start:end]).strip()


def _url_key(url: str | None) -> str:
    return (url or "").strip().rstrip("/").lower()


def _pr_is_for(identifier: str, item: dict, *, branch: str | None = None,
               attached=()) -> bool:
    """Is this merged PR FOR the card — not merely about it? (DRE-5857)

    Three ways in, and no others: a closing line in the body — GitHub's own
    keywords, `Closes`/`Fixes`/`Resolves` and their tenses — the head branch
    `agent/DRE-N-…`, or the PR among the card's own attachments (`attached`,
    their URLs). A title, a Linear link or "card DRE-N" names a card; it
    does not say the PR delivered it."""
    if re.search(rf"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b"
                 rf"\s*:?\s*\**\s*:?\s*{_ref(identifier)}",
                 item.get("body") or "", re.I):
        return True
    if branch and re.match(rf"agent/{re.escape(identifier)}(?:-|$)", branch,
                           re.I):
        return True
    url = _url_key(item.get("html_url"))
    return bool(url) and url in {_url_key(u) for u in attached}


def attachments(detail: dict | None) -> set[str]:
    """The pull request URLs (and any other links) the card carries."""
    nodes = (((detail or {}).get("issue") or {}).get("attachments")
             or {}).get("nodes") or []
    return {n["url"] for n in nodes if n.get("url")}


def _plain(text: str, fallback: str) -> str:
    """ONE guard for text the CEO reads (`planning_escalation.refusal`): a
    quote carrying code is replaced by a sentence saying where it is."""
    return text if planning_escalation.refusal(text) is None else fallback


# --------------------------------------------------------------------------- #
# the window                                                                   #
# --------------------------------------------------------------------------- #

def window(proposal: dict, spare: int = SPARE) -> tuple[list[str], list[str]]:
    """The Planning list in position order, and the next `spare` cards after
    it in the proposal's own sequence — a card the read declined has no slot
    to give and is skipped."""
    planning = [r["identifier"] for r in
                sorted(proposal["outcomes"]["now"], key=lambda r: r["position"])]
    spares = [r["identifier"] for r in proposal["sequence"]
              if r.get("outcome") == "not-now" and r.get("cycle") is not None]
    return planning, spares[:spare]


def sweep_window(proposal: dict, spare: int = SPARE) -> list[str]:
    """Every other card on offer (DRE-7969): the `not-now`, `not-ready` and
    `rewrite` lists less the window and the Cancel list — `not-now` in the
    proposal's own sequence, then `not-ready` and `rewrite` by position,
    each card once (a `not-ready` card has a row per rule it trips)."""
    outcomes = proposal["outcomes"]
    planning, spares = window(proposal, spare)
    skip = (set(planning) | set(spares)
            | {r["identifier"] for r in outcomes.get("dead") or []})
    order = {r["identifier"]: n for n, r in enumerate(proposal["sequence"])}
    not_now = sorted(outcomes.get("not-now") or [],
                     key=lambda r: order.get(r["identifier"], len(order)))
    by_position = [r for name in ("not-ready", "rewrite")
                   for r in sorted(outcomes.get(name) or [],
                                   key=lambda r: r.get("position") or 0)]
    swept: list[str] = []
    for r in not_now + by_position:
        if r["identifier"] not in skip and r["identifier"] not in swept:
            swept.append(r["identifier"])
    return swept


# --------------------------------------------------------------------------- #
# the reads                                                                  #
# --------------------------------------------------------------------------- #

def read_card(lops, identifier: str) -> dict:
    number = identifier.rsplit("-", 1)[-1]
    data = lops.gql(CARD_QUERY, {"id": identifier, "term": number})
    issue = (data or {}).get("issue")
    if not issue:
        raise LookupError(f"{identifier} was not found")
    return {"issue": issue,
            "search": ((data.get("searchIssues") or {}).get("nodes") or [])}


def _search(run, query: str, token: str | None = None) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        doc = groom_context._api(
            run, ["-X", "GET", "search/issues", "-f", f"q={query}",
                  "-f", f"per_page={groom_context.PR_SEARCH_PER_PAGE}",
                  "-f", f"page={page}"], "search/issues", token=token)
        found = doc.get("items") or []
        items.extend(found)
        read = page * groom_context.PR_SEARCH_PER_PAGE
        if (len(found) < groom_context.PR_SEARCH_PER_PAGE
                or read >= int(doc.get("total_count") or 0)
                or read >= groom_context.PR_SEARCH_CEILING):
            return items
        page += 1


def _owner_token(owner: str, tokens: dict[str, str] | None = None) -> str | None:
    """The token to read a pull request under `owner` with: the one the
    owner was searched on, else the one the Groom step handed it, else None
    — `gh` then reads the environment as it is (DRE-5746)."""
    for name, token in (tokens or {}).items():
        if name.lower() == owner.lower():
            return token
    return groom_context.owner_token(owner) or None


def _head_ref(run, url: str, tokens: dict[str, str] | None = None) -> str:
    """The head branch of one pull request — the one thing `_pr_is_for`
    needs that a search result does not carry — read on the token of the
    owner it lives under."""
    parts = _PR_URL.match(url or "")
    if not parts:
        raise ValueError(f"{url!r} is not a pull request URL")
    owner, repo, number = parts.groups()
    doc = groom_context._api(run, [f"repos/{owner}/{repo}/pulls/{number}"],
                             "the pull request",
                             token=_owner_token(owner, tokens))
    return ((doc.get("head") or {}).get("ref")) or ""


def merged_mentions(identifiers: list[str], *, run=None, owners=None,
                    attached=None) -> tuple[dict, dict, list[str]]:
    """`({card: [merged PR for it]}, {card: why the search was not read},
    [owner whose search answered])`.

    `attached` is `{card: its attachment URLs}`. A search result that is not
    already for a card by its closing line or the card's attachment has its
    branch read, once per PR; a branch that could not be read leaves the card
    unread on this source rather than clean.

    One search per owner per `SEARCH_CHUNK` cards, each card quoted, on that
    owner's own token (`groom_context.owner_tokens`, DRE-5746). An owner with
    no token, or one its token's installation cannot see, leaves every card
    unread, named with the reason — a search that could not look everywhere
    cannot say "nothing merged" — and the owners that could be read are
    still searched, so evidence found there counts.

    The third value is the owners for which at least one search chunk
    answered (DRE-5317): `[]` when nothing was searched — no token, an
    installation that could not be read, or every search raising — which is
    the morning of 2026-09-29, and the one `apply` stops the post on.
    """
    found: dict[str, list[dict]] = {i: [] for i in identifiers}
    gaps: dict[str, str] = {}
    searched: list[str] = []
    attached = attached or {}
    heads: dict[str, str | Exception] = {}
    if not identifiers:
        return found, gaps, searched
    run = run or groom_context._gh_json
    try:
        owners = (list(owners) if owners is not None
                  else groom_context.fleet_owners())
    except Exception as e:  # noqa: BLE001 — an unread source is named, not fatal
        return found, {i: f"the fleet's owners could not be read: {e}"
                       for i in identifiers}, searched
    tokens, blind = groom_context.owner_tokens(run, owners)
    if blind:
        why = "; ".join(f"{owner}: {reason}"
                        for owner, reason in sorted(blind.items()))
        gaps.update({i: why for i in identifiers})
    for owner in owners:
        if owner not in tokens:
            continue
        for start in range(0, len(identifiers), SEARCH_CHUNK):
            chunk = identifiers[start:start + SEARCH_CHUNK]
            query = (" OR ".join(f'"{i}"' for i in chunk)
                     + f" is:pr is:merged user:{owner}")
            try:
                items = _search(run, query, tokens[owner])
            except Exception as e:  # noqa: BLE001
                for i in chunk:
                    gaps.setdefault(i, f"the search of {owner} failed: {e}")
                continue
            if owner not in searched:
                searched.append(owner)
            for item in items:
                if not (item.get("pull_request") or {}).get("merged_at"):
                    continue
                for i in chunk:
                    if item in found[i]:
                        continue
                    on = attached.get(i) or ()
                    if not _pr_is_for(i, item, attached=on):
                        url = item.get("html_url") or ""
                        if url not in heads:
                            try:
                                heads[url] = _head_ref(run, url, tokens)
                            except Exception as e:  # noqa: BLE001
                                heads[url] = e
                        if isinstance(heads[url], Exception):
                            # Unread only for a card the PR names: a search
                            # chunk asks for five, and the other four's
                            # answer does not hang on this branch.
                            named = "\n".join(item.get(k) or ""
                                              for k in ("title", "body"))
                            if re.search(_ref(i), named):
                                gaps.setdefault(
                                    i, f"the branch of {url} could not be "
                                       f"read: {heads[url]}")
                            continue
                        if not _pr_is_for(i, item, branch=heads[url],
                                          attached=on):
                            continue
                    found[i].append(item)
    return found, gaps, searched


def lane_says(target: str, lane: str | None) -> tuple[bool, str]:
    """Is a card in `lane` a real replacement? `(True, why)` for Done or
    approved and in flight; `(False, why)` for anything else."""
    lane = lane or "an unknown lane"
    if lane in DONE:
        return True, f"{target} is Done"
    # A retiring name the contract aliases (the queue's old one, DRE-6753) is
    # read as the lane it means until the sweep's drain moves the card.
    if lane_contract.aliases().get(lane, lane) in IN_FLIGHT:
        return True, f"{target} is approved and in {lane}"
    if lane in ("Canceled", "Duplicate"):
        return False, f"{target} was closed as {lane}, so nothing replaced it"
    return False, f"{target} is in {lane} and has not been approved"


class _Replacements:
    """Is X a real replacement — Done, a merged PR, or approved and in flight?
    Each target read once per check."""

    def __init__(self, lops, run):
        self.lops, self.run = lops, run
        self.seen: dict[str, tuple[bool, str]] = {}

    def __call__(self, target: str) -> tuple[bool, str]:
        if target not in self.seen:
            self.seen[target] = (self._pr(target) if target.startswith("http")
                                 else self._card(target))
        return self.seen[target]

    def _card(self, target: str) -> tuple[bool, str]:
        """The card's lane, off the read door first (DRE-9313) at the board's
        own bound — no groom step names a card max-age — else
        `door_reads.linear_cards` over `lops`. A `linear-hold` is unread, as a
        failed read is, and Linear is not asked."""
        try:
            found = door_reads.cards([target], max_age=bureau_read.BOARD_MAX_AGE,
                                     comments=1, lops=self.lops)
        except bureau_read.ReadUnknown as held:  # a skip: Linear is not asked
            bureau_read.note_skip(f"the verify leg's read of {target}", held.reason)
            return False, f"{target} could not be read this run"
        except Exception:  # noqa: BLE001 — unread, and so not a replacement
            return False, f"{target} could not be read this run"
        if not found:
            return False, f"{target} could not be read this run"
        return lane_says(target, (found[0].get("state") or {}).get("name"))

    def _pr(self, url: str) -> tuple[bool, str]:
        parts = _PR_URL.match(url)
        if not parts:
            return False, f"{url} is not a pull request the check can read"
        owner, repo, number = parts.groups()
        try:
            doc = groom_context._api(
                self.run or groom_context._gh_json,
                [f"repos/{owner}/{repo}/pulls/{number}"], "the pull request",
                token=_owner_token(owner))
        except Exception:  # noqa: BLE001 — unread, and so not a replacement
            return False, f"the pull request {url} could not be read this run"
        if doc.get("merged_at"):
            return True, f"the pull request {url} is merged"
        return False, f"the pull request {url} is not merged"


# --------------------------------------------------------------------------- #
# evidence                                                                     #
# --------------------------------------------------------------------------- #

def comment_evidence(identifier: str, detail: dict, real) -> list[dict]:
    out = []
    for node in ((detail["issue"].get("comments") or {}).get("nodes") or []):
        body = node.get("body") or ""
        if not _declares(body):
            continue
        named = _SUPERSEDED_BY.search(body)
        if named and not real(named.group(1))[0]:
            continue
        quote = _quote(body)
        day = (node.get("createdAt") or "")[:10]
        when = f" ({day})" if day else ""
        out.append({
            "source": "comments", "quote": quote, "at": node.get("createdAt"),
            "text": _plain(f'a comment on the card{when} says: "{quote}"',
                           f"a comment on the card{when} says it is "
                           f"superseded or already done; its words are in "
                           f"the proposal record"),
        })
    return out


def pr_evidence(prs: list[dict]) -> list[dict]:
    return [{"source": "merged_prs", "url": item.get("html_url") or "",
             "title": item.get("title") or "",
             "text": f"already done — the merged pull request "
                     f"{item.get('html_url') or ''} is for this card"}
            for item in prs]


def card_evidence(identifier: str, detail: dict, real) -> list[dict]:
    issue = detail["issue"]
    candidates = list(detail.get("search") or [])
    for rel in ((issue.get("relations") or {}).get("nodes") or []):
        if rel.get("type") == "related":
            candidates.append(rel.get("relatedIssue") or {})
    for rel in ((issue.get("inverseRelations") or {}).get("nodes") or []):
        if rel.get("type") == "related":
            candidates.append(rel.get("issue") or {})
    parent = issue.get("parent") or {}
    candidates += ((parent.get("children") or {}).get("nodes") or [])

    out, seen = [], {identifier}
    for node in candidates:
        other = node.get("identifier")
        if not other or other in seen:
            continue
        seen.add(other)
        text = f"{node.get('title') or ''}\n{node.get('description') or ''}"
        said = _covers(identifier, text)
        if not said:
            continue
        # The lane the read already carries — no second request for it.
        lane = (node.get("state") or {}).get("name")
        ok, why = lane_says(other, lane) if lane else real(other)
        if not ok:
            continue
        # The reason names the card and quotes what it says, so the CEO can
        # tell "Supersedes DRE-N" from a looser match without opening it.
        status = why.removeprefix(f"{other} is ")
        quote = _quote(_sentence(text, said))
        out.append({"source": "other_cards", "card": other, "quote": quote,
                    "text": _plain(f'{other} ({status}) says: "{quote}"',
                                   f"{other} ({status}) says it supersedes "
                                   f"or covers this card; its words are in "
                                   f"the proposal record")})
    return out


# --------------------------------------------------------------------------- #
# the check                                                                    #
# --------------------------------------------------------------------------- #

def _cancel_target(row: dict) -> str | None:
    """The replacement a Cancel row names: the description's own `Superseded
    by:` target, else the first other card or pull request its reason names.
    """
    if row.get("superseded_by"):
        return row["superseded_by"]
    text = " ".join(str(row.get(k) or "") for k in ("evidence", "reason"))
    pr = _PR_URL.search(text)
    if pr:
        return pr.group(0)
    for ref in _CARD.findall(text):
        if ref != row.get("identifier"):
            return ref
    return None


def _list(identifier: str, planning: list[str], swept: list[str]) -> str:
    if identifier in planning:
        return "planning"
    return "sweep" if identifier in swept else "spare"


def check(proposal: dict, *, lops, run=None, owners=None,
          spare: int = SPARE, sweep: bool = False) -> dict:
    """Read the proposal's cards against the evidence; decide nothing about
    order. Returns what `groomer.propose(verified=…)` applies — `cancel`
    (card → reason) and `keep` (card → why its Cancel was rejected) — beside
    the per-card record and the unread sources.

    `sweep` reads `sweep_window`'s cards too, after the spares (DRE-7969);
    `swept` lists them, `[]` when it is off."""
    planning, spares = window(proposal, spare)
    swept = sweep_window(proposal, spare) if sweep else []
    candidates = planning + spares + swept
    real = _Replacements(lops, run)

    # The cards first: their attachments are one of the three ways a merged
    # PR is for a card, so the search is read against them.
    details: dict[str, dict | Exception] = {}
    for identifier in candidates:
        try:
            details[identifier] = read_card(lops, identifier)
        except Exception as e:  # noqa: BLE001 — an unread source is named
            details[identifier] = e
    prs, pr_gaps, searched = merged_mentions(
        candidates, run=run, owners=owners,
        attached={i: attachments(d) for i, d in details.items()
                  if not isinstance(d, Exception)})

    rows: list[dict] = []
    unread: dict[str, dict] = {}

    def gap(source: str, identifier: str, why: str) -> None:
        entry = unread.setdefault(source, {"cards": [], "why": why})
        entry["cards"].append(identifier)

    for identifier in candidates:
        evidence, missing = [], []
        detail = details[identifier]
        if isinstance(detail, Exception):
            for source in ("comments", "other_cards"):
                gap(source, identifier, f"Linear did not answer: {detail}")
                missing.append(source)
            detail = None
        if detail is not None:
            evidence += comment_evidence(identifier, detail, real)
        if identifier in pr_gaps:
            gap("merged_prs", identifier, pr_gaps[identifier])
            missing.append("merged_prs")
        evidence += pr_evidence(prs.get(identifier) or [])
        if detail is not None:
            evidence += card_evidence(identifier, detail, real)
        if evidence:
            verdict, source = "cancel", evidence[0]["source"]
        else:
            verdict, source = ("unread" if missing else "clean"), None
        rows.append({"identifier": identifier,
                     "list": _list(identifier, planning, swept),
                     "verdict": verdict, "source": source,
                     "evidence": evidence,
                     "unread": sorted(missing, key=SOURCES.index),
                     "acted": False})

    # The walk: a failed card hands its slot to the next card in order, and
    # nothing past the last slot is acted on — it waits its turn. A swept
    # card is not in the walk: it holds no slot, so its evidence moves it to
    # Cancel whatever the slots did — DRE-4727's "waits its turn" reversed
    # for the check's own evidence only (DRE-7969).
    cancel: dict[str, str] = {}
    slots, filled = len(planning), 0
    walked = len(planning) + len(spares)
    for row in rows[:walked]:
        if filled >= slots:
            break
        if row["verdict"] == "cancel":
            cancel[row["identifier"]] = row["evidence"][0]["text"]
            row["acted"] = True
        else:
            filled += 1
    for row in rows[walked:]:
        if row["verdict"] == "cancel":
            cancel[row["identifier"]] = row["evidence"][0]["text"]
            row["acted"] = True

    keep: dict[str, str] = {}
    for dead in sorted(proposal["outcomes"]["dead"],
                       key=lambda r: r.get("position") or 0):
        if dead.get("source") == RECORDED_CANCEL_SOURCE:
            # A person decided it; there is nothing here for the check to
            # stand or reject, whatever card its title or reason names.
            continue
        identifier = dead["identifier"]
        target = _cancel_target(dead)
        if target is None:
            verdict, why = "cancel-kept", ("it names no replacement card or "
                                           "pull request the check can read")
        else:
            ok, why = real(target)
            verdict = "cancel-stands" if ok else "cancel-rejected"
            if not ok:
                keep[identifier] = (f"kept on the Planning list — the Cancel "
                                    f"said superseded by {target}, and {why}")
        rows.append({"identifier": identifier, "list": "cancel",
                     "verdict": verdict, "source": "replacement",
                     "evidence": [{"source": "replacement", "target": target,
                                   "text": why}],
                     "unread": [], "acted": verdict == "cancel-rejected"})

    return {"cards": rows, "cancel": cancel, "keep": keep, "unread": unread,
            "checked": [r["identifier"] for r in rows], "spare": spare,
            "merged_prs_searched": searched, "swept": swept}


def unread_result(proposal: dict, why: str, *, spare: int = SPARE,
                  sweep: bool = False) -> dict:
    """What `check` would have answered had it read nothing: every card it
    would have read is `unread` on every source, and nothing moves — a swept
    card too, so a failed check never reads as a clean sweep.

    The answer for a check that FAILED rather than one that found a source
    unreadable — a morning with no proposal costs the CEO a day, and a
    proposal that says plainly it was not checked costs nothing that is not
    written on it. `merged_prs_searched` is `None`, never `[]`: a check that
    did not run searched nowhere for a different reason, and must not read
    as a token that could see nothing (DRE-5317).
    """
    planning, spares = window(proposal, spare)
    swept = sweep_window(proposal, spare) if sweep else []
    rows = [{"identifier": i,
             "list": _list(i, planning, swept),
             "verdict": "unread", "source": None, "evidence": [],
             "unread": list(SOURCES), "acted": False}
            for i in planning + spares + swept]
    ids = [r["identifier"] for r in rows]
    return {"cards": rows, "cancel": {}, "keep": {},
            "unread": {source: {"cards": list(ids), "why": why}
                       for source in SOURCES} if ids else {},
            "checked": ids, "spare": spare, "merged_prs_searched": None,
            "swept": swept}


def settle(proposal: dict, result: dict) -> dict:
    """Write the check's record onto the proposal it produced.

    `not_checked` is every card on the final Planning list the check never
    read — the spares ran out — so the page can say so rather than let it
    pass for clean. The record is NOT in the id's digest: the id already
    covers the lists the check changed, and a quote that reads differently on
    a re-run must not retire an approval of the same lists.
    """
    checked = set(result["checked"])
    planning = [r["identifier"] for r in
                sorted(proposal["outcomes"]["now"], key=lambda r: r["position"])]
    # A Cancel the guard refused (DRE-5309) was not moved: `propose` kept the
    # card where the order put it and listed it under `cancels_refused`.
    refused = {r["identifier"] for r in proposal.get("cancels_refused") or []}
    swept = list(result.get("swept") or [])
    proposal["verification"] = {
        "spare": result["spare"],
        "cards": result["cards"],
        "unread": result["unread"],
        "moved_to_cancel": [i for i in result["cancel"] if i not in refused],
        "cancels_rejected": [i for i in result["keep"]],
        "not_checked": [i for i in planning if i not in checked],
        "merged_prs_searched": result.get("merged_prs_searched"),
        "swept": swept,
        "swept_to_cancel": [i for i in swept
                            if i in result["cancel"] and i not in refused],
    }
    return proposal
