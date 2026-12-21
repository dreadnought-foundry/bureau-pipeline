#!/usr/bin/env python3
"""A deferred release is loud (DRE-5235, epic DRE-5234).

THE GAP. A surface script that exits 0 printing `deferred: …` is a no-op, and
a no-op concludes the job green (`standards/release-train.md`, rule 6). On
2026-09-22 Portico's `portals` surface deferred seven times, every run green,
and the CEO found out by asking why a portal was behind. The surface script
cannot file anything itself — Portico's `release-portals.sh` unsets
`LINEAR_API_KEY` for its own process — but the train's process holds the key:
`release-train.yml`'s "Run the surface" step passes it through.

WHAT THIS DOES. `report` is called from `release_train._cmd_release` alone,
once the decision is final, beside the decision record. Two decisions reach it:

  * **A deferral with no re-arm minute** (code `deferred`, `re_arm_at` None).
    It prints a `Release deferred` warning, appends a `## Deferred` block to
    the run's summary page and prints one `release-deferred:` line carrying
    the same facts, because a proof run reads a run's log and cannot read its
    summary page. Then `file_deferral` files, best effort, ONE card per repo
    and surface in Green Light — created there in the one write that mints
    it, as `reconcile.ask_epic_growth_question` creates its question — or
    comments on the open one when the reason's fingerprint changed, or files
    nothing when the surface's own train already filed a card for it.
  * **A verified tag** (act `release`, a tag). `close_deferral` finds the open
    card by the same prefix, comments `Released as <tag>` and moves it to
    Done, whatever lane it sits in by then.

`report_current` is the plan's call (DRE-7900), once per surface the lap reads
`current`. A tag cut by hand — the tool the deferred line names, such as
`make deploy-console` — leaves the next lap nothing to release, so no
`Release <surface>` job runs and `report` is never reached. The plan therefore
closes the open card itself, through `close_deferral`, when the surface's
newest tag contains the newest `Commit:` the card records: on its description,
or on a later "The reason changed" comment. A commit, not the tag the deferred
line names, because not every surface's line names one. A tag that does not
contain it leaves the card open, and says so in one line.

A deferral that names its minute (DRE-6005, ` — re-arm in <N> minutes`) is the
train's own to re-arm, owed to nobody, and gets none of this. Neither does a
window or spacing no-op, which `decide()` emits itself.

WHAT IT NEVER DOES. Change the decision, its receipt, its record or the job's
conclusion. Every Linear failure — no key, an API error, the budget — and a
repository `config/repo-map.json` does not name is one `::warning::` and one
`release-deferred: card not filed — <why>` line. A deferral is not a pipeline
failure, and the medic must not retry it.

DEFERRALS THAT ALREADY HAVE A CARD (DRE-5464). Portico's train defers on two
causes of its own and files its own card for them: a `RELEASE ROLLED BACK:`
or `RELEASE BROKEN:` card, either of which holds every account's release
until a person closes it (DRE-5584). While one is open on the repo the
deferral is that card's: the run is still loud, and no card is filed and no
comment added. The card is found by its title and its `repo:` label, never by
the deferred line's wording, which is not readable from this repository.

THE FINGERPRINT. `deferral_fingerprint` decides whether a reason changed, with
times, commit ids and every other free-standing number replaced, and every
backslash before punctuation dropped, which undoes Linear's markdown escapes
(DRE-7744). The cost is named on the card: two reasons that differ only in a
number are one reason — a count that grew included —
and each lap's `release-deferred:` line still carries the live reason verbatim.

AN INFRASTRUCTURE DEFERRAL ON A SURFACE THAT DECLARES `infra` (DRE-10151).
The train starts that surface's infrastructure deploy itself, so the card
must not send a person to deploy by hand: a hand deploy would change the
same stacks the automatic deploy is changing. When the train passes
`infra=True` and the line opens `deferred: infrastructure-changed:`, the
card is filed with `INFRA_CARD_LABELS`, no hold among them, and described
by `infra_body`, which says the deploy runs by itself and what stops it
(`INFRA_STOPS`). Every other deferral is filed exactly as before.

AN OPEN CARD FOLLOWS ITS NEWEST LINE (DRE-11538). On such a surface, when
its reason changes, an open card follows its newest line: a routed line
makes it an automatic card and a hand line makes it a hand card, with its
label, its description and a comment saying which. The card's kind is read
off its description, as the train's `_note_started` reads it — `HAND_TOOL`
in it is a hand card — and the line's kind is `is_infra`. When the two
differ, the hold is written first (`hold.lift` with `hold.DEFERRAL_ROUTED`,
or `hold.apply` with `manual`), then the description of a card newly filed
for the line, then the one comment, which carries the new facts and a
paragraph opening `This card now deploys itself:` or `This card now needs a
person:`. The description is written before the comment because the kind is
read off it: a lap whose comment failed leaves a card that already reads as
its new kind, and the next lap that reads the reason changed posts only the
comment. A lap whose description write fails leaves the hold already
written: a card turning to a person wears `needs-human` while its
description still tells no one to run anything, and a card turning
automatic has lost its hold while its description still carries the hand
instruction. Nothing records the newer line on the card, so the next lap
reads the same change, takes the same branch and writes the hold again —
a second stamp or lift line with no change of state between them — before
the description. The first lap whose description write lands leaves the
card wholly turned.

NO IMPORT OF `release_train`. The train imports this module; importing it
back would be a cycle. The three strings shared with the train are written
here and bound to the train's own constants by
`tests/test_release_deferral.py` (and `INFRA_STARTED`, the train's opener,
the same way), and the train hands `report` its own
`_warning` and `_step_summary` helpers.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hold  # noqa: E402 — import-safe: no I/O at import
import linear_ops  # noqa: E402

#: The tag every line this module prints opens with — the one a proof run
#: reads off the run's log (`config/proof-reach.json`).
TAG = "release-deferred"
#: The warning's title on the run.
WARNING_TITLE = "Release deferred"
#: The heading of the block on the run's summary page.
SUMMARY_HEADING = "Deferred"

#: The lane the card is created in — the CEO's "needs you" queue, as a notice
#: (the `deferred-release` kind, DRE-7234). A module constant so the lane
#: writers' discovery reads the destination (`ready_lane_writers.writes()`).
DEFERRAL_LANE = "Green Light"
#: Where the next verified tag — or a `current` lap at a tag containing the
#: deferred commit (DRE-7900) — closes it.
CLOSED_LANE = "Done"
#: The labels after `repo:<repo>`: a person finishes it, nothing builds it.
CARD_LABELS = (linear_ops.NO_CODE_LABEL, "needs-human", "agent:ops")
#: The labels after `repo:<repo>` on an infrastructure deferral of a surface
#: that declares `infra` (DRE-10151): no person finishes it — the deploy the
#: train starts does, and the next verified tag closes it.
INFRA_CARD_LABELS = (linear_ops.NO_CODE_LABEL, "agent:ops")
#: The opener of a deferral whose release changes infrastructure — the
#: contract with the surface script and the deploy (epic DRE-10145).
INFRA_OPENER = "deferred: infrastructure-changed:"
#: The instruction `body()` gives a person, and `infra_body()` never does.
HAND_TOOL = "run the tool it names"
#: What stops a surface's automatic deploy, in the one set of words the card's
#: description (`infra_body`) and the train's `🚀 infra-deploy-started:`
#: comment both say it in (DRE-11538). It names no surface and no tool: a
#: surface's own hand cases reach a person through the failed comment.
INFRA_STOPS = (
    "A delete, or a replacement that is not routine, stops it, and then the "
    "CEO is asked on a card of its own. When the deploy fails, or the "
    "surface's own deploy script refuses the release before applying "
    "anything, a comment on this card opening `❌ infra-deploy-failed:` says "
    "what failed and who acts next, which may be a person deploying it by "
    "hand.")
#: The train's opener of its comment saying the deploy started
#: (`release_train.INFRA_STARTED_OPENER`, no import — see the docstring).
INFRA_STARTED = "🚀 infra-deploy-started:"
#: The writer a turn's hold stamp and lift line name.
HOLD_BY = "scripts/release_deferral.py"
#: The reason a turn to a hand card holds it for: the same as a card filed
#: held, which carries no stamp and reads `manual`.
HOLD_REASON = "manual"
#: How much of the reason the title carries.
TITLE_REASON = 80

#: The titles of the surface's own cards that stand in for this one. Portico's
#: `infra/scripts/release-hold.ts` files both (DRE-5469, its "lookup keys"),
#: and either holds every account's release until a person closes it
#: (DRE-5584). `RELEASE HOLD:` and `RELEASE UNCHECKED:` are not here: neither
#: holds the whole fleet, so a deferral beside one may have another cause.
SURFACE_CARD_PREFIXES = ("RELEASE ROLLED BACK:", "RELEASE BROKEN:")
#: The day DRE-5464 and DRE-5469 were filed. No card under either title is
#: older than the card that specified it, so the read has no age window to
#: fall out of: a rollback card open for months is still found.
SURFACE_CARD_SINCE = datetime(2026, 10, 1, tzinfo=UTC)
#: The states a surface card is closed in.
CLOSED_STATES = ("Done", "Canceled", "Duplicate")

#: The one fixed form this module writes a deferred line in, on the card's
#: description and on every comment it adds, and alone parses back.
LINE_MARK = "Deferred line: "

#: Shared with `release_train` (no import — see the docstring).
DEFERRAL_PREFIX = "deferred:"
DEFERRED_CODE = "deferred"
RELEASE_ACT = "release"

#: The no-op code of a lap that reads the surface current — the train's
#: (`release_train.decide`), bound by `tests/test_release_deferral.py`.
CURRENT_CODE = "current"

#: The line the card's commit is recorded on, in `_facts`.
COMMIT_MARK = "Commit: "

REPO_MAP = Path(__file__).resolve().parent.parent / "config" / "repo-map.json"

_ESCAPE = re.compile(r"\\+(?=[!-/:-@\[-`{-~])")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}"
                   r"(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?")
_SHA = re.compile(r"(?<![A-Za-z0-9])[0-9a-fA-F]{7,40}(?![A-Za-z0-9])")
_NUMBER = re.compile(r"(?<![A-Za-z0-9_-])\d+(?:\.\d+)?(?:ms|s|m|h|d)?"
                     r"(?![A-Za-z0-9_-])")


def deferral_fingerprint(reason: str) -> str:
    """The reason with what changes lap to lap replaced, in this order: every
    run of `\\` before an ASCII punctuation character is dropped, an ISO-8601
    timestamp is `<time>`, a run of 7 to 40 hex characters with no letter or
    digit on either side is `<sha>`, and every other free-standing number —
    digits, an optional decimal part, an optional unit `ms`, `s`, `m`, `h` or
    `d`, with no letter, digit, `_` or `-` on either side — is `<n>`. A number joined to a word by a hyphen
    stays: `d-2024-plan` and `d-2025-plan` are two documents.

    The escapes are Linear's (DRE-7744): it stores a description as markdown,
    so the line written as `/home/runner/_work/…` reads back as
    `/home/runner/\\_work/…`, while a comment reads back as written. Both
    sides of the comparison pass through here, so a reason read off either
    matches the lap's. Dropping the whole run, not one escape, is what makes
    the two sides agree: a literal `\\_` is stored `\\\\\\_`, and both read
    `_`; a literal `\\d` is stored `\\\\d`, and both read `\\d`."""
    text = _ESCAPE.sub("", reason)
    text = _TIME.sub("<time>", text)
    text = _SHA.sub("<sha>", text)
    return _NUMBER.sub("<n>", text)


def reason_of(line: str) -> str:
    """The deferred line with its `deferred:` and the whitespace after it
    removed."""
    line = line.strip()
    if line.startswith(DEFERRAL_PREFIX):
        line = line[len(DEFERRAL_PREFIX):]
    return line.strip()


def repo_key(full: str, path=None) -> str | None:
    """The `config/repo-map.json` key whose value is `full` (`owner/repo`), or
    None for a repository the map does not name."""
    mapping = json.loads(Path(path or REPO_MAP).read_text(encoding="utf-8"))
    for key, value in mapping.items():
        if str(value).casefold() == (full or "").casefold():
            return key
    return None


def run_url(repo: str, env=None) -> str:
    """`$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID`."""
    env = os.environ if env is None else env
    server = env.get("GITHUB_SERVER_URL") or "https://github.com"
    run = env.get("GITHUB_RUN_ID") or "unknown"
    return f"{server}/{env.get('GITHUB_REPOSITORY') or repo}/actions/runs/{run}"


def title_prefix(repo: str, surface: str) -> str:
    """What the open card is found by."""
    return f"{repo}: {surface} release deferred"


def title(repo: str, surface: str, reason: str) -> str:
    return f"{title_prefix(repo, surface)} — {reason[:TITLE_REASON]}"


def _facts(line: str, sha: str, url: str) -> str:
    return f"{LINE_MARK}{line}\n{COMMIT_MARK}{sha}\nRun: {url}"


_CLOSES = ("The release train closes this card itself on the next verified tag, "
           "and a tag cut by hand closes it too: the next lap that reads the "
           "surface current at a tag containing this commit closes it.")


def body(line: str, sha: str, url: str) -> str:
    """The card's description: the deferred line verbatim, the commit and the
    run, and what a person does."""
    return (
        f"{_facts(line, sha, url)}\n\n"
        f"Read the reason, {HAND_TOOL}, and the next lap releases.\n\n"
        f"{_CLOSES}"
    )


def infra_body(line: str, sha: str, url: str) -> str:
    """The description of an infrastructure deferral on a surface that
    declares `infra` (DRE-10151): the same facts, then that the deploy runs
    by itself and that no one deploys by hand."""
    return (
        f"{_facts(line, sha, url)}\n\n"
        "This release's infrastructure deploys itself from GitHub Actions at "
        "this commit. The release train starts the deploy, and no one needs to "
        "run anything.\n\n"
        "No one should run a hand deploy for it, because that would change "
        "the same stacks the automatic deploy is changing.\n\n"
        f"{INFRA_STOPS}\n\n"
        f"{_CLOSES}"
    )


def is_infra(line: str) -> bool:
    """Does the deferred line open `deferred: infrastructure-changed:`?"""
    return (line or "").strip().startswith(INFRA_OPENER)


def _last(card: dict, mark: str) -> str | None:
    found = None
    texts = [card.get("description") or ""]
    texts += [n.get("body") or "" for n in linear_ops.window_nodes(card.get("comments"))]
    for text in texts:
        for row in text.splitlines():
            if row.startswith(mark):
                found = row[len(mark):]
    return found


def last_line(card: dict) -> str | None:
    """The newest deferred line the card records, read off its description
    and its comments (oldest to newest) in the one form this module writes."""
    return _last(card, LINE_MARK)


def last_commit(card: dict) -> str | None:
    """The newest commit the card records, read the same way: the one the
    deferral was last made at."""
    found = _last(card, COMMIT_MARK)
    if found is None:
        return None
    return found.strip() or None


def surface_card(repo: str) -> dict | None:
    """The oldest open card of the surface's own train on this repo, or None.
    One paged read per prefix, back to `SURFACE_CARD_SINCE`."""
    open_cards = []
    for prefix in SURFACE_CARD_PREFIXES:
        for card in linear_ops.repo_cards_by_title_prefix(
                prefix, repo_slug=repo, since=SURFACE_CARD_SINCE):
            if card.get("state") not in CLOSED_STATES:
                open_cards.append(card)
    open_cards.sort(key=lambda c: c.get("createdAt") or "")
    return open_cards[0] if open_cards else None


def _open_cards(repo: str, surface: str, out) -> dict | None:
    """The oldest open card by the prefix, after printing every open match."""
    found = linear_ops.find_open_prefix(title_prefix(repo, surface))
    named = ([found["identifier"]]
             + [d["identifier"] for d in found.get("duplicates") or []]
             if found else [])
    out(f"{TAG}: open cards for {repo} {surface} — {', '.join(named) or 'none'}")
    return found


def file_deferral(*, repo: str, surface: str, line: str, sha: str, url: str,
                  out=print, infra: bool = False) -> None:
    """File the deferral: one card per repo and surface, created in Green
    Light — the one write site of the `deferred-release` kind. Raises on a
    Linear failure; `report` turns that into one warning and one line.

    `infra`: the surface declares `infra` (DRE-10151). With it, a line that
    opens `INFRA_OPENER` files its card with `INFRA_CARD_LABELS` and
    `infra_body`; every other line is filed as before. And an open card
    whose reason changed follows its newest line (DRE-11538): one whose kind
    differs from the line's is turned, its hold and description first and
    the one comment last."""
    reason = reason_of(line)
    found = _open_cards(repo, surface, out)
    if found is not None:
        recorded = last_line(found)
        if recorded is not None and (deferral_fingerprint(reason_of(recorded))
                                     == deferral_fingerprint(reason)):
            out(f"{TAG}: card {found['identifier']} already open — same reason")
            return
    owner = surface_card(repo)
    if owner is not None:
        # A decision, not a failure: no second warning.
        out(f"{TAG}: card not filed — {owner['identifier']} ({owner['state']}) "
            "is open for this deferral")
        return
    out(f"{TAG}: surface-card check — none open on repo:{repo}")
    if found is not None:
        ident = found["identifier"]
        hand_card = HAND_TOOL in (found.get("description") or "")
        routed = is_infra(line)
        turned, said = "", ""
        if infra and hand_card and routed:
            hold.lift(ident, hold.DEFERRAL_ROUTED, HOLD_BY, reason=HOLD_REASON)
            linear_ops.set_description(ident, infra_body(line, sha, url))
            turned = (
                "\n\nThis card now deploys itself: the newest line is an "
                "infrastructure change, and the release train starts the "
                "deploy at this commit by itself, so no one should run a hand "
                "deploy for it. The description now says so, and the card no "
                "longer waits for a person.")
            said = " — turned automatic"
        elif infra and not hand_card and not routed:
            hold.apply(ident, HOLD_REASON, None, HOLD_BY)
            linear_ops.set_description(ident, body(line, sha, url))
            turned = (
                "\n\nThis card now needs a person: the newest line is "
                "deployed by hand, as the description now says. If a "
                f"`{INFRA_STARTED}` comment on this card links a deploy run "
                "that has not ended, wait for that run to end before "
                "deploying by hand.")
            said = " — turned to a person"
        failed = linear_ops.cmd_comment(
            ident, f"The reason changed.\n\n{_facts(line, sha, url)}{turned}")
        if failed:
            raise linear_ops.LinearError(f"{ident} took no comment: {failed}")
        out(f"{TAG}: card {ident} commented — the reason changed{said}")
        return
    named = title(repo, surface, reason)
    deploys_itself = infra and is_infra(line)
    labels = (f"repo:{repo}",
              *(INFRA_CARD_LABELS if deploys_itself else CARD_LABELS))
    described = (infra_body if deploys_itself else body)(line, sha, url)
    issue = linear_ops.create_card(named, described, repo_slug=repo,
                                   labels=labels, lane=DEFERRAL_LANE)
    out(f'{TAG}: card {issue["identifier"]} created in {DEFERRAL_LANE} — '
        f'title "{named}" — labels {", ".join(labels)}')


def close_deferral(*, repo: str, surface: str, tag: str, out=print,
                   released=None) -> None:
    """The surface cut a verified tag: close the open card, wherever it sits.
    With none open, nothing is written — the read is made all the same.

    `released(commit)` is a `current` lap's (DRE-7900): given, the card is
    closed only when it answers true for the newest commit the card records,
    and otherwise left open with one line saying so."""
    found = _open_cards(repo, surface, out)
    if found is None:
        return
    ident = found["identifier"]
    if released is not None:
        commit = last_commit(found)
        if commit is None or not released(commit):
            out(f"{TAG}: card {ident} left open — {tag} does not contain "
                f"{commit[:7] if commit else 'a recorded commit'}")
            return
    failed = linear_ops.cmd_comment(ident, f"Released as {tag}")
    if failed:
        raise linear_ops.LinearError(f"{ident} took no comment: {failed}")
    if not linear_ops.cmd_state(ident, CLOSED_LANE):
        raise linear_ops.LinearError(f"{ident} was not moved to {CLOSED_LANE}")
    out(f"{TAG}: card {ident} closed — Released as {tag}")


def _why(error: BaseException) -> str:
    return " ".join(f"{type(error).__name__}: {error}".split())


def report(decision, *, repo: str, surface: str, sha: str, warning,
           step_summary, out=print, env=None, infra: bool = False) -> None:
    """The train's one call, beside the decision record. Never raises.

    `warning(title, text, out=)` and `step_summary(heading, lines)` are the
    train's own helpers (`release_train._warning`, `_step_summary`).
    `infra` is whether the surface's release.json entry declares `infra`
    (DRE-10151), handed on to `file_deferral`."""
    try:
        if (decision.code == DEFERRED_CODE and decision.re_arm_at is None):
            _deferred(decision, repo=repo, surface=surface, sha=sha,
                      warning=warning, step_summary=step_summary, out=out,
                      env=env, infra=infra)
        elif decision.act == RELEASE_ACT and decision.tag:
            _released(decision, repo=repo, surface=surface, warning=warning,
                      out=out)
    except Exception as error:  # noqa: BLE001 — a notice never fails a run
        out(f"{TAG}: [{surface}] WARNING the deferral notice failed "
            f"({_why(error)}) — the decision itself is unaffected")


def _deferred(decision, *, repo, surface, sha, warning, step_summary, out, env,
              infra=False):
    line = decision.reason
    reason = reason_of(line)
    url = run_url(repo, env)
    key = repo_key(repo)
    named = key or repo
    warning(WARNING_TITLE, f"{surface} release deferred — {reason}", out=out)
    step_summary(SUMMARY_HEADING, [
        f"- Surface: `{surface}`",
        f"- Commit: `{sha}`",
        f"- Reason: {reason}",
        f"- Run: {url}",
    ])
    out(f"{TAG}: {named} {surface} at {sha[:7]} — {reason} — {url}")
    try:
        if key is None:
            raise LookupError(f"{repo} is not named in config/repo-map.json")
        file_deferral(repo=key, surface=surface, line=line, sha=sha, url=url,
                      out=out, infra=infra)
    except Exception as error:  # noqa: BLE001 — best effort, never a red run
        why = _why(error)
        warning(f"{WARNING_TITLE} card not filed", why, out=out)
        out(f"{TAG}: card not filed — {why}")


def report_current(decision, *, repo: str, surface: str, tag, released,
                   warning, out=print) -> None:
    """The plan's one call for a surface it decided (DRE-7900). Never raises.

    Only a `current` lap with a tag reads anything: one `find_open_prefix`,
    the read `close_deferral` makes, and no write unless a card is open and
    `released(commit)` — the surface's newest `tag` contains the newest
    commit the card records — is true. Every other decision returns at once."""
    try:
        if decision.code == CURRENT_CODE and tag:
            _released(decision, repo=repo, surface=surface, warning=warning,
                      out=out, tag=tag, released=released)
    except Exception as error:  # noqa: BLE001 — a notice never fails a run
        out(f"{TAG}: [{surface}] WARNING the deferral notice failed "
            f"({_why(error)}) — the decision itself is unaffected")


def _released(decision, *, repo, surface, warning, out, tag=None,
              released=None):
    key = repo_key(repo)
    if key is None:
        # No card can exist for a repository the map does not name.
        return
    try:
        close_deferral(repo=key, surface=surface, tag=tag or decision.tag,
                       out=out, released=released)
    except Exception as error:  # noqa: BLE001 — the surface is already live
        why = _why(error)
        warning(f"{WARNING_TITLE} card not closed", why, out=out)
        out(f"{TAG}: card not closed — {why}")
