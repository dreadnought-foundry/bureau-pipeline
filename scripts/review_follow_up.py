#!/usr/bin/env python3
"""A merged pull request's review findings, filed as ONE follow-up card (DRE-10717).

In a `prelaunch` repo the merge gate merges a pull request on its green build,
so the critic's review often finishes after the merge, and sometimes starts
after it. A verdict that requests changes on a pull request that has merged
goes nowhere on its own: nothing fixes a merged pull request, so the fix loop
never runs and the findings are lost. This is the one writer that turns them
into work.

    python3 scripts/review_follow_up.py file --repo <owner/name> --pr <number>
    python3 scripts/review_follow_up.py file --repo <owner/name> --pr <number> --unreviewed

## What it decides from — only what it reads when it runs

It reads the pull request's record (`gh pr view`) and its whole comment thread
(`gh api --paginate`) itself, and decides from those alone, never from anything
a caller read earlier. That is what keeps a verdict from falling between the
three callers:

* `qa-review.yml`, right after it posts a verdict;
* the merge gate, after every prelaunch merge that skipped the review, once the
  merge has landed (DRE-10719);
* the merged-review backstop, for a merged pull request carrying a bound
  request for changes and no follow-up comment yet, and in `--unreviewed` mode
  for one whose review died twice (DRE-10732).

A verdict posted after the gate's read but before its merge lands is filed by
the gate's call, which comes after the merge; one posted after the gate's call
is filed by the review's own step, which then reads the pull request as merged;
the backstop catches the case where both failed.

The verdict is read under the merge gate's own rules, imported from
`merge_gate`: the latest comment by the qa-bot login whose first line opens
with the critic's marker (`latest_verdict_record`), and its structured token
(`verdict_token`). A comment by anyone else, or one that only quotes a verdict,
is not a verdict here either.

## The two modes

* default — files when the pull request has merged AND its latest critic
  verdict requests changes. The card's body quotes the verdict's findings
  section (`## For the fixing agent`) word for word, fenced, with the verdict
  markers defanged (`dependabot_takeover.blocking_findings`, the same quote the
  Dependabot takeover card carries), and names the pull request, the merged
  commit, the verdict's commit and the pull request's card.
* `--unreviewed` — files when the pull request has merged and no critic verdict
  is bound to the head it merged (`@<head sha>` on the verdict line). The body
  says the review never finished and asks for the merged change to be read
  against its card's acceptance criteria.

Anything else prints `follow-up: none — <why>` and exits 0. A read that fails,
a repo `config/repo-map.json` does not carry, or a lookup that fails files
nothing and exits 1.

## The card

Titled `<repo slug>: review findings on #<pr> after it merged — <card>` (or
`review never finished on`), where `<card>` is the `DRE-<n>` the head branch
names, or `no card`. Labeled `repo:<slug>` and `agent:engineer`, filed through
`linear_ops.create_card` into Intake, the front door, where the groomer reads
it like any new work.

ONE card per pull request and title. A pull request already carrying this
act's comment for the same mode gets nothing new, even after the card it names
has closed (`filed_already`). Otherwise `linear_ops.find_open` looks up the
exact title, and an open card gets nothing new. A failed lookup files
nothing — the medic's rule, because a card filed blind is the duplicate the
lookup exists to prevent.

## The comment

One comment on the pull request naming the card, composed through
`pipeline_act.receipt` as the act whose `emits.file` is this file. Its first
line opens with that act's tag; its trailer is how the backstop knows the
follow-up was made (`pipeline_act.read_trailer(body)["act"]`). When the card is
already open and the pull request carries no such comment yet — the comment
failed after the card was filed — the comment is posted and nothing is filed.

The act's name is read off the registry by this file's path, never spelled
here: the row is `adopted: false`, and `pipeline_act.py check` proves an
unadopted tag appears nowhere in `scripts/` or the workflows.

## Polish, in a `prelaunch` repo (DRE-10842, epic DRE-10828)

Until a `prelaunch` project's first version ships, a follow-up is built only
when a first-version flow needs it, and the rest goes on the project's polish
list, the `polish_list.LABEL` label ("group and freeze", the CEO 2026-12-14).
There the critic sorts what it writes under `## For the fixing agent` into
`### Needed for the first version` and `### Polish`, and a verdict whose every
finding is polish is `APPROVE` (DRE-10830) — which still carries the section.

When the latest verdict's findings section carries a `### Polish` heading AND
the repo's effective stage, read from its default branch by
`release_stage.read_repo`, is `prelaunch`, the default mode splits:

* the findings under `### Polish` go on the POLISH card, titled
  `<repo slug>: polish findings on #<pr> — <card>`, labeled `repo:<slug>`,
  `agent:engineer` and `polish_list.LABEL`, whose body opens
  `Polish list: findings on #<pr> the critic sorted under Polish.`, quotes
  them word for word and names the merged commit, or the reviewed head when
  the pull request has not merged;
* everything else in the section stays on the findings card above, with its
  title and labels unchanged, and is not filed when nothing is left.

A merged `REQUEST_CHANGES` files both. An `APPROVE` files the polish card
alone, merged or open: qa-review's own step is the one caller that meets it,
and a polish card is frozen, so filing it before the merge builds nothing. An
open `REQUEST_CHANGES` files nothing, as before. A `live` stage, a stage that
cannot be read (which reads `live`), or a section with no `### Polish` heading
is the behavior above, unchanged: a verdict the critic did not sort is built,
never frozen. The stage is read only when the heading is there.

Which open card stops which filing. Both titles are looked up once, before
anything is filed, and a failed lookup files nothing. The findings card is
stopped by an open findings card only — an open polish card never stops it,
because the head can move after a polish card is filed and the new head's
review can ask for what the first version needs. The polish card is stopped by
an open findings card (a run whose stage read failed filed every finding,
polish included, on that one card) or an open polish card. The pull request's
own comments stop the same filings once the cards close, as above: the
findings mode's comment stops both, this act's comment the polish card. Each
card not filed prints `follow-up: none — <card> is already open …`.

The section is read to the first line the post step appends below the
verdict's body (`FOOTERS`: the snapshot line, the refutation footer, the hold
line, the review-ended line), never past it, and a subsection that holds only
the critic's `None.` carries no findings — so an empty `### Polish` files no
polish card.

The comment: a run that files the findings card posts the one comment above,
naming every card it filed. The recovery above holds here too: when the
verdict asks for the findings card, it is already open, and the pull request
carries no findings-mode comment yet, the run posts that comment naming the
open findings card (and the open polish card, when the verdict has polish
findings) and files nothing. A run that files only the polish card posts a
receipt of the second act this file emits, read off the registry by its
anchor (`POLISH_LINE`), and never the findings mode's act — the merged-review
backstop (DRE-10732) reads that one as proof the findings were filed, and a
polish card filed before the merge proves nothing about a later head. A run
that files nothing posts nothing.

## A private fix (DRE-13620)

A shortened verdict (`private_fix.shorten`) shows no findings and gets no fixer,
so its card goes to a person, with fixed words and `PERSON_LABELS`. Merged, it is
titled `PRIVATE_TITLE` and named on the pull request like any other
(`file_for_a_person`). Still OPEN, it is titled `SENT_BACK_TITLE`
(`file_while_open`), and no comment is posted: this act's comment says the
findings were filed after the merge, and the backstop believes it. One such card
is open at a time, and a merge that finds it open names it and files no second.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import credential_rotation  # noqa: E402 — the review-ended footer line
import dependabot_takeover  # noqa: E402 — the findings quote, defanged and fenced
import held_verdict  # noqa: E402 — the hold line's footer
import linear_ops  # noqa: E402 — the create seam and the open-card lookup
import merge_gate  # noqa: E402 — the verdict rules, imported and never copied
import verdict_evidence  # noqa: E402 — the findings section, read as the gate reads it
import pipeline_act  # noqa: E402 — the one receipt writer
import private_fix  # noqa: E402 — a private fix gets no follow-up card (DRE-13620)
import polish_list  # noqa: E402 — the polish list's label, never retyped
import release_stage  # noqa: E402 — the repo's effective stage
import upload_agent_log  # noqa: E402 — owner/name → repo-map slug

EMITTER = "scripts/review_follow_up.py"

#: The default verdict author — the qa-bot App every review posts under.
#: `--qa-login` overrides it with the caller's own App slug.
DEFAULT_QA_LOGIN = "agent-bureau-qa-bot[bot]"

LANE = "Intake"
ROLE_LABEL = "agent:engineer"
#: The card a person reads, because a private fix shows no findings (DRE-13620).
PERSON_LABELS = ("agent:ops", "needs-human", "no-code")
REQUEST_CHANGES = "REQUEST_CHANGES"
APPROVE = "APPROVE"
NONE = "follow-up: none — "

FINDINGS_TITLE = "{slug}: review findings on #{pr} after it merged — {card}"
UNREVIEWED_TITLE = "{slug}: review never finished on #{pr} after it merged — {card}"
POLISH_TITLE = "{slug}: polish findings on #{pr} — {card}"
PRIVATE_TITLE = "{slug}: a person reads the review of #{pr} after it merged — {card}"
SENT_BACK_TITLE = "{slug}: a person fixes #{pr}, which its review sent back — {card}"
NO_CARD = "no card"
#: The polish card's first line, which the epic's proof (DRE-10843) reads.
POLISH_FIRST = "Polish list: findings on #{pr} the critic sorted under Polish."

#: The critic's two finding headings under `## For the fixing agent` (DRE-10830).
_POLISH_HEADING = re.compile(r"^\s{0,3}###\s+polish\s*#*\s*$", re.IGNORECASE)
#: A heading that ends the `### Polish` subsection: any of levels one to three.
_SECTION_END = re.compile(r"^\s{0,3}#{1,3}(\s|$)")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
#: The critic's word for an empty subsection: `None.`, `None` or `none`.
_PLACEHOLDER = re.compile(r"^\s*none\.?\s*$", re.IGNORECASE)
#: How each line `post_verdict.sh` appends BELOW the verdict's body opens —
#: the snapshot line, the refutation footer, the hold line and the
#: review-ended line — read off the code that writes each, never spelled here.
#: The findings section runs to the end of the comment, so the first of them
#: ends it.
FOOTERS = (
    verdict_evidence.SNAPSHOT_PREFIX,
    verdict_evidence.REFUTATION_PREFIX,
    held_verdict.footer(""),
    credential_rotation.RENEWED_MID_REVIEW_LINE,
)

MARK = "📋"
#: The comment's first line, up to what each mode says. The act row's
#: `emits.anchor` pins this line.
OPENER = "{mark} {tag}: {card} — the critic's review of #{pr} "
#: What each mode's first line says next, after OPENER. `filed_already` reads
#: it back to tell the two modes' comments apart.
SAID = {
    False: "asked for changes after it merged",
    True: "never finished after it merged",
}
#: The first line of a run that files ONLY the polish card. The second act's
#: `emits.anchor` pins this line, and `_declared_act` finds that act by it.
POLISH_LINE = "{mark} {tag}: {card} — the critic sorted its findings on #{pr} under Polish"

PR_FIELDS = "number,url,state,mergedAt,mergeCommit,headRefName,headRefOid,baseRefName,title,body"
_CARD_RE = re.compile(r"DRE-[0-9]+", re.IGNORECASE)


def _declared_act(constant: str) -> str:
    """The act this file emits at `constant`, as the registry declares it: the
    one row whose `emits` names this file and an anchor on that constant."""
    names = [r["name"] for r in pipeline_act.rows()
             if (r.get("emits") or {}).get("file") == EMITTER
             and str((r.get("emits") or {}).get("anchor") or "").startswith(f"{constant} = ")]
    if len(names) != 1:
        raise pipeline_act.ActError(
            f"config/pipeline-acts.json declares {len(names)} act(s) emitted from "
            f"{EMITTER} at {constant}, not one")
    return names[0]


ACT = _declared_act("OPENER")
#: The act of a run that files only the polish card (DRE-10842).
POLISH_ACT = _declared_act("POLISH_LINE")


class ReadError(RuntimeError):
    """GitHub did not answer a read this decision needs."""


# --------------------------------------------------------------------------- #
# reading                                                                      #
# --------------------------------------------------------------------------- #


def _gh(args: list[str]) -> str:
    res = subprocess.run(["gh", *args], capture_output=True, text=True)
    if res.returncode != 0:
        raise ReadError(f"gh {' '.join(args[:3])} failed: {(res.stderr or '').strip()[:300]}")
    return res.stdout


def read_pr(repo: str, pr: str) -> dict:
    try:
        record = json.loads(_gh(["pr", "view", str(pr), "--repo", repo, "--json", PR_FIELDS]))
    except ValueError as e:
        raise ReadError(f"the pull request record is not JSON ({e})") from e
    if not isinstance(record, dict):
        raise ReadError("the pull request record is not an object")
    return record


def read_comments(repo: str, pr: str) -> list:
    try:
        pages = json.loads(_gh(["api", "--paginate", "--slurp",
                                f"repos/{repo}/issues/{pr}/comments?per_page=100"]))
    except ValueError as e:
        raise ReadError(f"the comment thread is not JSON ({e})") from e
    return [c for c in merge_gate.flatten_pages(pages) if isinstance(c, dict)]


def kept_back(record: dict, verdict_body: str | None) -> str | None:
    """None to go on and file the findings. Else why they stay out of a card
    (DRE-13620), in the words the card for a person opens with. The review's own
    comment answers first, because it was shortened if the reviewer couldn't
    tell. So a read that fails here goes on: there is nothing in a full comment
    that isn't shown already."""
    pr = record.get("number")
    if private_fix.findings_withheld(verdict_body):
        return f"The review of #{pr} asked for changes, and its findings aren't shown."
    if private_fix.is_short(verdict_body) or private_fix.case_of_record(record) == private_fix.PRIVATE:
        return f"Private fix #{pr} has a red verdict."
    return None


def _person_title(template: str, record: dict, slug: str) -> str:
    return template.format(slug=slug, pr=record.get("number"), card=card_of(record) or NO_CARD)


def waits_for_a_person(record: dict, comments: list, qa_login: str) -> bool:
    """Was this open pull request sent back by a review that shows no findings, so
    that nothing but a person goes on with it? A review that couldn't read the
    card or the pull request is asked for once more by the sweep first. Read off
    the comments alone: an ordinary open pull request costs no request here."""
    latest = merge_gate.latest_verdict_record(comments, qa_login, merge_gate.CRITIC_MARKER)
    if latest is None or merge_gate.verdict_token(_line(latest), merge_gate.CRITIC_MARKER) != REQUEST_CHANGES:
        return False
    body, head = latest.get("body"), record.get("headRefOid") or ""
    if private_fix.unread(body):
        return bool(head) and any(f"{private_fix.REREAD_TAG} @{head}" in (c.get("body") or "")
                                  for c in comments)
    return private_fix.is_short(body)


def file_while_open(repo: str, pr: str, record: dict) -> int:
    """One card with fixed words for an open pull request `waits_for_a_person`
    says yes to. The open card is the count, so nothing is posted."""
    slug = upload_agent_log.repo_slug(repo)
    if not slug:
        print(f"{NONE}{repo} is not in config/repo-map.json, so no card can be routed — "
              "nothing was filed")
        return 1
    named = _person_title(SENT_BACK_TITLE, record, slug)
    try:
        found = linear_ops.find_open(named)
    except Exception as e:  # noqa: BLE001 — any Linear or transport failure
        print(f"{NONE}the lookup for an open {named!r} failed, so nothing was filed ({e})")
        return 1
    if found:
        print(f"{NONE}{found} is already open as {named!r}")
        return 0
    card = linear_ops.create_card(named, "\n".join([
        f"The review of #{record.get('number')} asked for changes. Its findings aren't shown on "
        "GitHub or here, and no agent fixes them.", "",
        f"- Pull request: #{record.get('number')} in {repo} — {record.get('url') or ''}",
        f"- The reviewed head: {record.get('headRefOid') or 'unknown'}",
        f"- The pull request's card: {card_of(record) or 'none — its branch names no card'}", "",
        "Run the same check on your own Mac to see what it found.", "",
        "## Acceptance criteria", "",
        f"- [ ] #{record.get('number')} is fixed and its newest review approves it, or it is closed.",
        ""]),
        repo_slug=slug, labels=list(PERSON_LABELS), lane=LANE)
    print(f"follow-up: {card['identifier']} asks a person to fix #{pr}")
    return 0


def file_for_a_person(repo: str, pr: str, record: dict, comments: list, slug: str, why: str,
                      *, red: bool) -> int:
    """One card with fixed words after a red review of a merged pull request.
    Nothing else would show that it is red, and no agent can fix it from here."""
    if not red:
        print(f"{NONE}the findings of #{pr} aren't shown, and no red review waits on it")
        return 0
    named = _person_title(PRIVATE_TITLE, record, slug)
    if filed_already(comments, unreviewed=False):
        print(f"{NONE}#{pr} already carries this act's comment naming its {named!r} card")
        return 0
    try:
        found = (linear_ops.find_open(named)
                 or linear_ops.find_open(_person_title(SENT_BACK_TITLE, record, slug)))
    except Exception as e:  # noqa: BLE001 — any Linear or transport failure
        print(f"{NONE}the lookup for an open {named!r} failed, so nothing was filed ({e})")
        return 1
    if found:
        card = {"identifier": found, "url": None}
    else:
        card = linear_ops.create_card(named, "\n".join([
            f"{why} A person reads the run's private log.", "", *_facts(record, repo), "",
            "## Acceptance criteria", "",
            "- [ ] A person has read the review in the run's private log, and what it asked "
            "for is fixed or answered in chat.", ""]),
            repo_slug=slug, labels=list(PERSON_LABELS), lane=LANE)
    print(f"follow-up: {card['identifier']} asks a person to read the review of #{pr}")
    opener = OPENER.format(mark=MARK, tag=pipeline_act.tag(ACT), card=card["identifier"],
                           pr=record.get("number"))
    try:
        post(repo, pr, f"{opener}{SAID[False]}, and {card['identifier']} in {LANE} asks a "
                       "person to read it.")
    except ReadError as e:
        print(f"follow-up: {card['identifier']} is filed and the comment on #{pr} failed ({e})")
        return 1
    return 0


# --------------------------------------------------------------------------- #
# deciding                                                                     #
# --------------------------------------------------------------------------- #


def merged(record: dict) -> bool:
    return record.get("state") == "MERGED" or bool(record.get("mergedAt"))


def card_of(record: dict) -> str | None:
    """The card the head branch names, the way Resolve PR reads it."""
    m = _CARD_RE.search(record.get("headRefName") or "")
    return m.group(0).upper() if m else None


def merge_sha(record: dict) -> str:
    return str((record.get("mergeCommit") or {}).get("oid") or "")


def _line(comment: dict | None) -> str:
    return merge_gate.first_line((comment or {}).get("body"))


def blocking_verdict(record: dict, comments: list, qa_login: str):
    """`(the verdict comment, "")` when the pull request has merged and its
    latest critic verdict requests changes, else `(None, why not)`."""
    pr = record.get("number")
    if not merged(record):
        return None, f"#{pr} has not merged"
    latest = merge_gate.latest_verdict_record(comments, qa_login, merge_gate.CRITIC_MARKER)
    if latest is None:
        return None, f"#{pr} carries no critic verdict by {qa_login}"
    token = merge_gate.verdict_token(_line(latest), merge_gate.CRITIC_MARKER)
    if token != REQUEST_CHANGES:
        return None, f"#{pr}'s latest critic verdict is {token or 'a status, not a verdict'}"
    return latest, ""


def bound_verdict(record: dict, comments: list, qa_login: str) -> dict | None:
    """A critic verdict by the qa-bot bound to the head the pull request merged."""
    head = record.get("headRefOid") or ""
    for c in comments:
        if (c.get("user") or {}).get("login") != qa_login:
            continue
        if not merge_gate.opens_with_marker(c.get("body"), merge_gate.CRITIC_MARKER):
            continue
        line = _line(c)
        if (merge_gate.verdict_token(line, merge_gate.CRITIC_MARKER)
                and head and merge_gate.verdict_sha(line) == head):
            return c
    return None


# --------------------------------------------------------------------------- #
# composing                                                                    #
# --------------------------------------------------------------------------- #


def title(record: dict, slug: str, *, unreviewed: bool) -> str:
    template = UNREVIEWED_TITLE if unreviewed else FINDINGS_TITLE
    return template.format(slug=slug, pr=record.get("number"),
                           card=card_of(record) or NO_CARD)


def _facts(record: dict, repo: str) -> list[str]:
    card = card_of(record)
    return [
        f"- Pull request: #{record.get('number')} in {repo} — {record.get('url') or ''}",
        f"- Merged commit: {merge_sha(record) or 'not on the record'}",
        f"- The merged head: {record.get('headRefOid') or 'not on the record'}",
        f"- The pull request's card: {card or 'none — its branch names no card'}",
    ]


def quote(section: str) -> str:
    """`section` as the findings card quotes a whole findings section: fenced,
    with the verdict markers defanged (`dependabot_takeover.blocking_findings`)."""
    return dependabot_takeover.blocking_findings(f"## For the fixing agent\n{section}")


def findings_body(record: dict, repo: str, verdict: dict, findings: str | None = None) -> str:
    """The findings card's body. `findings` is the quote to carry, when the
    polish split cut the section; else the verdict's whole section."""
    line = _line(verdict)
    url = str(verdict.get("html_url") or verdict.get("url") or "")
    if findings is None:
        findings = dependabot_takeover.blocking_findings(verdict.get("body"))
    if not findings:
        findings = f"The verdict carries no findings section — read the whole verdict at {url}."
    base = record.get("baseRefName") or "the base branch"
    return "\n".join([
        f"The critic's review of a pull request in {repo} asked for changes after "
        "the pull request had already merged. Nothing fixes a merged pull request, "
        "so no fix round will answer them — this card carries the findings, to be "
        "fixed in a new pull request.",
        "",
        *_facts(record, repo),
        f"- The verdict's commit: {merge_gate.verdict_sha(line) or 'not named on the verdict'}",
        f"- The verdict: {url or 'no link on the record'}",
        "",
        "## The blocking findings, word for word",
        "",
        findings,
        "",
        "## Acceptance criteria",
        "",
        f"- [ ] Every finding quoted above is fixed in a new pull request against {base}, "
        "or answered there with the reason it does not apply to the merged code.",
        "",
    ])


def polish_title(record: dict, slug: str) -> str:
    return POLISH_TITLE.format(slug=slug, pr=record.get("number"),
                               card=card_of(record) or NO_CARD)


def polish_body(record: dict, repo: str, verdict: dict, polish: str) -> str:
    line = _line(verdict)
    url = str(verdict.get("html_url") or verdict.get("url") or "")
    card = card_of(record)
    reviewed = merge_gate.verdict_sha(line) or record.get("headRefOid") or ""
    if merged(record):
        commit = f"- Merged commit: {merge_sha(record) or 'not on the record'}"
    else:
        commit = (f"- The reviewed head commit: {reviewed or 'not on the record'} "
                  "(the pull request has not merged)")
    base = record.get("baseRefName") or "the base branch"
    return "\n".join([
        POLISH_FIRST.format(pr=record.get("number")),
        "",
        f"The critic's review of a pull request in {repo} sorted these findings under "
        "Polish: nothing the project's first version needs. Until its first version "
        "ships, this card waits on the project's polish list, and is built once the "
        "project is marked live or a person takes it off the list.",
        "",
        f"- Pull request: #{record.get('number')} in {repo} — {record.get('url') or ''}",
        commit,
        f"- The pull request's card: {card or 'none — its branch names no card'}",
        f"- The verdict's commit: {reviewed or 'not named on the verdict'}",
        f"- The verdict: {url or 'no link on the record'}",
        "",
        "## The polish findings, word for word",
        "",
        quote(polish),
        "",
        "## Acceptance criteria",
        "",
        f"- [ ] Every finding quoted above is fixed in a new pull request against {base}, "
        "or answered there with the reason it no longer applies.",
        "",
    ])


def sorted_findings(verdict_body: str | None) -> tuple[str, str] | None:
    """`(everything else, the polish)` cut out of the verdict's
    `## For the fixing agent` section, or None when that section carries no
    `### Polish` heading — then the critic did not sort, and nothing splits.

    The `### Polish` subsection runs to the next heading of level one to
    three; a heading inside a fenced block is quoted text, not a heading. The
    section ends at the first line the post step appended below the body
    (`FOOTERS`), so no footer is ever read as a finding."""
    section = verdict_evidence.findings_section(verdict_body or "")
    rest: list[str] = []
    polish: list[str] = []
    found = in_polish = False
    fence = ""
    for line in section.splitlines():
        m = _FENCE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = ""
        elif m:
            fence = m.group(1)
        elif is_footer(line):
            break
        elif _POLISH_HEADING.match(line):
            found = in_polish = True
            continue
        elif _SECTION_END.match(line):
            in_polish = False
        (polish if in_polish else rest).append(line)
    if not found:
        return None
    return "\n".join(rest).strip(), "\n".join(polish).strip()


def is_footer(line: str) -> bool:
    """Is `line` one the post step appends below the verdict's body?"""
    return line.strip().startswith(FOOTERS)


def _carries_findings(text: str) -> bool:
    """Is there a finding in `text`, beyond the headings that sort them and
    the critic's `None.` for a subsection with nothing in it?"""
    return any(line.strip() and not _SECTION_END.match(line) and not _PLACEHOLDER.match(line)
               for line in text.splitlines())


def unreviewed_body(record: dict, repo: str) -> str:
    card = card_of(record)
    criteria = f"{card}'s acceptance criteria" if card else \
        "the acceptance criteria of the work it delivered"
    return "\n".join([
        f"A pull request in {repo} merged before the critic's review of it finished, "
        "and no critic verdict is bound to the head it merged. The critic's review "
        "of it never finished, so nobody has read this change against its card.",
        "",
        *_facts(record, repo),
        "",
        "## Acceptance criteria",
        "",
        f"- [ ] The merged change is read against {criteria}, and anything wrong is "
        "fixed in a new pull request.",
        "",
    ])


def comment_detail(record: dict, card: dict, *, unreviewed: bool,
                   polish: dict | None = None) -> str:
    ident = card["identifier"]
    opener = OPENER.format(mark=MARK, tag=pipeline_act.tag(ACT), card=ident,
                           pr=record.get("number"))
    if unreviewed:
        said = (f"{SAID[True]}, so reading the merged change "
                f"against its card is filed as {ident} in {LANE}.")
    else:
        said = (f"{SAID[False]}, so its findings are filed as "
                f"{ident} in {LANE} — nothing fixes a merged pull request, and the "
                "fix comes in a new one.")
    lines = [opener + said]
    if polish is not None:
        lines += ["", f"Its polish findings are filed as {polish['identifier']} in {LANE}, "
                      "on the polish list."]
    for named in (card, polish):
        if named and named.get("url"):
            lines += ["", str(named["url"])]
    return "\n".join(lines)


def polish_detail(record: dict, card: dict) -> str:
    ident = card["identifier"]
    lines = [POLISH_LINE.format(mark=MARK, tag=pipeline_act.tag(POLISH_ACT), card=ident,
                                pr=record.get("number"))
             + f", so they are filed as {ident} in {LANE}, on the polish list."]
    if card.get("url"):
        lines += ["", str(card["url"])]
    return "\n".join(lines)


def filed_already(comments: list, *, unreviewed: bool) -> bool:
    """Does the thread already carry this act's comment for this mode?

    The one check that still holds once the follow-up card has closed:
    `linear_ops.find_open` stops returning a card that is Done or Canceled,
    while the comment naming it stays on the pull request."""
    for c in comments:
        body = c.get("body") or ""
        fields = pipeline_act.read_trailer(body)
        if fields and fields.get("act") == ACT and SAID[unreviewed] in merge_gate.first_line(body):
            return True
    return False


def polish_filed_already(comments: list) -> bool:
    """Does the thread already carry the polish act's comment?"""
    return any((pipeline_act.read_trailer(c.get("body") or "") or {}).get("act") == POLISH_ACT
               for c in comments)


# --------------------------------------------------------------------------- #
# acting                                                                       #
# --------------------------------------------------------------------------- #


def post(repo: str, pr: str, detail: str, act: str = ACT) -> None:
    body = pipeline_act.receipt(act, detail)
    res = subprocess.run(["gh", "pr", "comment", str(pr), "--repo", repo, "--body", body],
                         capture_output=True, text=True)
    if res.returncode != 0:
        raise ReadError(f"gh pr comment failed: {(res.stderr or '').strip()[:300]}")


def split_of(repo: str, comments: list, qa_login: str):
    """`(verdict, everything else, the polish)` when the latest critic verdict
    sorted its findings under `### Polish` and `repo` reads `prelaunch`, else
    None. The stage is read only when the heading is there."""
    latest = merge_gate.latest_verdict_record(comments, qa_login, merge_gate.CRITIC_MARKER)
    if latest is None:
        return None
    cut = sorted_findings(latest.get("body"))
    if cut is None:
        return None
    try:
        reading = release_stage.read_repo(repo)
    except Exception as e:  # noqa: BLE001 — a stage that cannot be read is live
        reading = release_stage.Reading(release_stage.LIVE, f"the read raised ({e})", None)
    if reading.stage != release_stage.PRELAUNCH:
        print(f"follow-up: {repo} reads {reading.stage} ({reading.reason}), so the "
              "verdict's polish findings are filed with the rest")
        return None
    return (latest, *cut)


def file_split(repo: str, pr: str, record: dict, comments: list, verdict: dict,
               rest: str, polish: str) -> int:
    """The default mode in a `prelaunch` repo whose verdict sorted its findings."""
    token = merge_gate.verdict_token(_line(verdict), merge_gate.CRITIC_MARKER)
    if token == REQUEST_CHANGES:
        if not merged(record):
            print(f"{NONE}#{pr} has not merged")
            return 0
        want_findings = _carries_findings(rest)
    elif token == APPROVE:
        want_findings = False
    else:
        print(f"{NONE}#{pr}'s latest critic verdict is {token or 'a status, not a verdict'}")
        return 0
    want_polish = _carries_findings(polish)
    if not (want_findings or want_polish):
        print(f"{NONE}#{pr}'s {token} carries no findings to file")
        return 0

    slug = upload_agent_log.repo_slug(repo)
    if not slug:
        print(f"{NONE}{repo} is not in config/repo-map.json, so no card can be routed — "
              "nothing was filed")
        return 1

    if (why := kept_back(record, verdict.get("body"))) is not None:
        return file_for_a_person(repo, pr, record, comments, slug, why, red=want_findings)
    named = title(record, slug, unreviewed=False)
    polish_named = polish_title(record, slug)
    try:
        open_findings = linear_ops.find_open(named)
        open_polish = linear_ops.find_open(polish_named)
    except Exception as e:  # noqa: BLE001 — any Linear or transport failure
        print(f"{NONE}the lookup for an open {named!r} or {polish_named!r} failed, so "
              f"nothing was filed ({e})")
        return 1

    reported = filed_already(comments, unreviewed=False)
    # What this verdict asks for, before an open card or a comment stops it:
    # the comment recovery below names an open card only for a filing asked.
    asked_findings, asked_polish = want_findings, want_polish
    if want_findings and open_findings:
        print(f"{NONE}{open_findings} is already open as {named!r}")
        want_findings = False
    elif want_findings and reported:
        print(f"{NONE}#{pr} already carries this act's comment naming its {named!r} card")
        want_findings = False
    if want_polish and open_findings:
        print(f"{NONE}{open_findings} is already open as {named!r}, and may hold these "
              "polish findings — no polish card is filed")
        want_polish = False
    elif want_polish and open_polish:
        print(f"{NONE}{open_polish} is already open as {polish_named!r}")
        want_polish = False
    elif want_polish and (reported or polish_filed_already(comments)):
        print(f"{NONE}#{pr} already carries a comment naming its follow-up for "
              f"{polish_named!r}")
        want_polish = False
    if want_findings and open_polish:
        print(f"{NONE}{open_polish} is already open as {polish_named!r} — it never stops "
              "the findings card")

    card = polish_card = None
    if want_findings:
        card = linear_ops.create_card(named, findings_body(record, repo, verdict, quote(rest)),
                                      repo_slug=slug, labels=[ROLE_LABEL], lane=LANE)
        print(f"follow-up: filed {card['identifier']} for #{pr} as {named!r}")
    failed = False
    if want_polish:
        try:
            polish_card = linear_ops.create_card(
                polish_named, polish_body(record, repo, verdict, polish), repo_slug=slug,
                labels=[ROLE_LABEL, polish_list.LABEL], lane=LANE)
            print(f"follow-up: filed {polish_card['identifier']} for #{pr} as {polish_named!r}")
        except Exception as e:  # noqa: BLE001 — the findings card still gets its comment
            if card is None:
                raise
            print(f"follow-up: the polish card for #{pr} could not be filed ({e})")
            failed = True

    if card is None and polish_card is None and asked_findings and open_findings \
            and not reported:
        # DRE-10717's recovery: the findings card is open and the pull request
        # carries no comment naming it — the comment failed after the card was
        # filed — so the comment is posted, naming the open card(s), and
        # nothing is filed. Without it the backstop never stands down.
        card = {"identifier": open_findings, "url": None}
        if asked_polish and open_polish:
            polish_card = {"identifier": open_polish, "url": None}
        print(f"follow-up: {open_findings} is already open as {named!r} — naming it on #{pr}")

    if card is not None:
        detail, act = comment_detail(record, card, unreviewed=False, polish=polish_card), ACT
    elif polish_card is not None:
        detail, act = polish_detail(record, polish_card), POLISH_ACT
    else:
        return 0
    try:
        post(repo, pr, detail, act)
    except ReadError as e:
        print(f"follow-up: {(card or polish_card)['identifier']} is filed and the comment "
              f"on #{pr} failed ({e})")
        return 1
    return 1 if failed else 0


def file(repo: str, pr: str, *, qa_login: str, unreviewed: bool) -> int:
    try:
        record = read_pr(repo, pr)
        comments = read_comments(repo, pr)
    except ReadError as e:
        print(f"{NONE}#{pr} could not be read, so nothing was filed ({e})")
        return 1

    if unreviewed:
        if not merged(record):
            print(f"{NONE}#{pr} has not merged")
            return 0
        bound = bound_verdict(record, comments, qa_login)
        if bound is not None:
            token = merge_gate.verdict_token(_line(bound), merge_gate.CRITIC_MARKER)
            print(f"{NONE}#{pr}'s merged head carries a bound critic verdict ({token})")
            return 0
    else:
        split = split_of(repo, comments, qa_login)
        if split is not None:
            return file_split(repo, pr, record, comments, *split)
        if not merged(record) and waits_for_a_person(record, comments, qa_login):
            return file_while_open(repo, pr, record)
        verdict, why = blocking_verdict(record, comments, qa_login)
        if verdict is None:
            print(NONE + why)
            return 0

    slug = upload_agent_log.repo_slug(repo)
    if not slug:
        print(f"{NONE}{repo} is not in config/repo-map.json, so no card can be routed — "
              "nothing was filed")
        return 1

    if (why := kept_back(record, None if unreviewed else verdict.get("body"))) is not None:
        return file_for_a_person(repo, pr, record, comments, slug, why, red=not unreviewed)
    named = title(record, slug, unreviewed=unreviewed)
    if filed_already(comments, unreviewed=unreviewed):
        print(f"{NONE}#{pr} already carries this act's comment naming its {named!r} card")
        return 0
    try:
        found = linear_ops.find_open(named)
    except Exception as e:  # noqa: BLE001 — any Linear or transport failure
        print(f"{NONE}the lookup for an open {named!r} failed, so nothing was filed ({e})")
        return 1

    if found:
        card = {"identifier": found, "url": None}
        print(f"follow-up: {found} is already open as {named!r} — naming it on #{pr}")
    else:
        description = (unreviewed_body(record, repo) if unreviewed
                       else findings_body(record, repo, verdict))
        card = linear_ops.create_card(named, description, repo_slug=slug,
                                      labels=[ROLE_LABEL], lane=LANE)
        print(f"follow-up: filed {card['identifier']} for #{pr} as {named!r}")

    try:
        post(repo, pr, comment_detail(record, card, unreviewed=unreviewed))
    except ReadError as e:
        print(f"follow-up: {card['identifier']} is filed and the comment on #{pr} "
              f"failed ({e}) — the next caller names it")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("file", help="file the follow-up card for one pull request")
    p.add_argument("--repo", required=True, help="owner/name")
    p.add_argument("--pr", required=True, help="the pull request number")
    p.add_argument("--unreviewed", action="store_true",
                   help="file when no critic verdict is bound to the merged head")
    p.add_argument("--qa-login", default=DEFAULT_QA_LOGIN,
                   help=f"the trusted verdict author (default {DEFAULT_QA_LOGIN})")
    args = parser.parse_args(argv)
    return file(args.repo, args.pr, qa_login=args.qa_login, unreviewed=args.unreviewed)


if __name__ == "__main__":
    sys.exit(main())
