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
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dependabot_takeover  # noqa: E402 — the findings quote, defanged and fenced
import linear_ops  # noqa: E402 — the create seam and the open-card lookup
import merge_gate  # noqa: E402 — the verdict rules, imported and never copied
import pipeline_act  # noqa: E402 — the one receipt writer
import upload_agent_log  # noqa: E402 — owner/name → repo-map slug

EMITTER = "scripts/review_follow_up.py"

#: The default verdict author — the qa-bot App every review posts under.
#: `--qa-login` overrides it with the caller's own App slug.
DEFAULT_QA_LOGIN = "agent-bureau-qa-bot[bot]"

LANE = "Intake"
ROLE_LABEL = "agent:engineer"
REQUEST_CHANGES = "REQUEST_CHANGES"
NONE = "follow-up: none — "

FINDINGS_TITLE = "{slug}: review findings on #{pr} after it merged — {card}"
UNREVIEWED_TITLE = "{slug}: review never finished on #{pr} after it merged — {card}"
NO_CARD = "no card"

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

PR_FIELDS = "number,url,state,mergedAt,mergeCommit,headRefName,headRefOid,baseRefName"
_CARD_RE = re.compile(r"DRE-[0-9]+", re.IGNORECASE)


def _declared_act() -> str:
    """The act this file emits, as the registry declares it."""
    names = [r["name"] for r in pipeline_act.rows()
             if (r.get("emits") or {}).get("file") == EMITTER]
    if len(names) != 1:
        raise pipeline_act.ActError(
            f"config/pipeline-acts.json declares {len(names)} act(s) emitted from "
            f"{EMITTER}, not one")
    return names[0]


ACT = _declared_act()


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


def findings_body(record: dict, repo: str, verdict: dict) -> str:
    line = _line(verdict)
    url = str(verdict.get("html_url") or verdict.get("url") or "")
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


def comment_detail(record: dict, card: dict, *, unreviewed: bool) -> str:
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


# --------------------------------------------------------------------------- #
# acting                                                                       #
# --------------------------------------------------------------------------- #


def post(repo: str, pr: str, detail: str) -> None:
    body = pipeline_act.receipt(ACT, detail)
    res = subprocess.run(["gh", "pr", "comment", str(pr), "--repo", repo, "--body", body],
                         capture_output=True, text=True)
    if res.returncode != 0:
        raise ReadError(f"gh pr comment failed: {(res.stderr or '').strip()[:300]}")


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
        verdict, why = blocking_verdict(record, comments, qa_login)
        if verdict is None:
            print(NONE + why)
            return 0

    slug = upload_agent_log.repo_slug(repo)
    if not slug:
        print(f"{NONE}{repo} is not in config/repo-map.json, so no card can be routed — "
              "nothing was filed")
        return 1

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
