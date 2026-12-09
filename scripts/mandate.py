#!/usr/bin/env python3
"""An initiative's signed mandate, read by code, or read as none (DRE-9947).

The automatic epic start (DRE-9942) starts an epic only inside the limits the
CEO signed for its initiative. This module reads those limits and acts on
nothing: it moves no card, posts no comment, and the sweep does not call it
yet.

## The mandate comment (the contract shared with DRE-9942's cards)

A mandate is one comment on the **Linear initiative itself**
(`Comment.initiative`), holding one fenced block with the info-string
`mandate` and one JSON object:

    ```mandate
    {"initiative": "DeltaSolv MVP", "status": "signed", "epics": 2, "cards_per_epic": 12, "repos": ["deltasolv", "foundry"], "ends": "2026-12-31", "kept_acts": []}
    ```

Linear's editor may drop or rewrite a code block's language, and nobody has
confirmed it keeps `mandate`. So `parse` reads a fenced block as the mandate
block when its info-string is `mandate`, and also when it has none or another
one and its text carries both `"initiative"` and `"status"`. A block it reads
that is not one JSON object carrying exactly the seven keys reads
`malformed: <what>`:

  * `initiative` — the initiative's Linear name, word for word.
  * `status` — `signed` or `draft`.
  * `epics` — a positive whole number: how many epics may be in motion.
  * `cards_per_epic` — a whole number from 1 to 12.
  * `repos` — keys of `config/repo-map.json`, at least one.
  * `ends` — `standing`, or a date `YYYY-MM-DD`: live through that day in PT.
  * `kept_acts` — ids from `operator_rules.KEPT_ACTS`; may be empty.

It is **live** only when it is signed, its author's Linear user id is one of
`green_light_reply.ceo_user_ids()` (the ids declared in
`config/green-light-reply.json` — none is restated here), it names this
initiative, it is well formed, and `ends` is `standing` or not yet past. Of
several live comments the newest wins. With none live, the reason is the one
for the newest comment `parse` reads a block from, and `no mandate comment`
when it reads a block from none.

## The one Linear read

`read(initiative_ids=None)` reads the comments on the asked initiatives in one
paged read and groups them by initiative id; with `None` it reads the comments
on every initiative. It is the only function here that sends Linear anything —
the site `mandate.read` in `config/linear-direct-reads.json` (DRE-9975). A
comment under one of an initiative's **updates** belongs to the update
(`Comment.initiativeUpdate`), and the `initiative` filter does not return it.

## CLI

    mandate.py show "<initiative name>" [--on YYYY-MM-DD]
        `mandate: <name> live — …` or `mandate: <name> none — <reason>`, read
        on `--on` (default: today in PT). Exit 0 read, 1 when Linear or the
        CEO's ids could not be read, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import linear_ops  # noqa: E402
import operator_rules  # noqa: E402
from green_light_reply import ceo_user_ids  # noqa: E402 — the CEO's ids, declared once

ROOT = Path(__file__).resolve().parent.parent
REPO_MAP = ROOT / "config" / "repo-map.json"

#: Opens every line `show` prints.
PREFIX = "mandate:"

INFO_STRING = "mandate"
KEYS = ("initiative", "status", "epics", "cards_per_epic", "repos", "ends", "kept_acts")
STATUSES = ("signed", "draft")
STANDING = "standing"
MAX_CARDS_PER_EPIC = 12

#: The reasons a comment, or an initiative, has no live mandate.
NO_COMMENT = "no mandate comment"
DRAFT = "draft, not signed"
NOT_CEO = "not posted by the CEO"
ANOTHER = "names another initiative"

_PT = ZoneInfo("America/Los_Angeles")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

#: One page of comments, every field `live` reads, and the initiative each is
#: on — its `name` too, so `show` can find an initiative by the name it is given.
_SELECTION = """
    nodes { id createdAt body user { id } initiative { id name } }
    pageInfo { hasNextPage endCursor }
"""

#: The comments on the asked initiatives.
QUERY_ASKED = (
    "query MandateComments($ids: [ID!], $after: String) {\n"
    "  comments(first: 100, after: $after, filter: {initiative: {id: {in: $ids}}}) {"
    f"{_SELECTION}"
    "  }\n"
    "}\n"
)

#: The comments on every initiative (the plan ran this filter on 2026-12-09).
QUERY_EVERY = (
    "query MandateCommentsEvery($after: String) {\n"
    "  comments(first: 100, after: $after, filter: {initiative: {null: false}}) {"
    f"{_SELECTION}"
    "  }\n"
    "}\n"
)


@dataclass(frozen=True)
class Mandate:
    """The limits a live mandate sets for its initiative."""
    initiative: str
    epics: int
    cards_per_epic: int
    repos: tuple
    ends: object  # `STANDING`, or the `date` it is live through in PT
    kept_acts: tuple
    standing: bool
    comment_id: str
    signed_at: str  # the comment's `createdAt`


@dataclass(frozen=True)
class NoMandate:
    """No live mandate, and why."""
    reason: str


# --------------------------------------------------------------------------- #
# the pure parts                                                               #
# --------------------------------------------------------------------------- #


_OPEN = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")


def _blocks(body: str):
    """Every fenced block in `body`, as `(info-string, text)`. An unclosed
    fence runs to the end, as Markdown reads it."""
    lines = body.splitlines()
    i = 0
    while i < len(lines):
        match = _OPEN.match(lines[i])
        if not match or (match.group(2)[0] == "`" and "`" in match.group(3)):
            i += 1
            continue
        indent, fence, info = len(match.group(1)), match.group(2), match.group(3).strip()
        close = re.compile(rf"^ {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}[ \t]*$")
        text = []
        i += 1
        while i < len(lines) and not close.match(lines[i]):
            line = lines[i]
            strip = len(line) - len(line.lstrip(" "))
            text.append(line[min(indent, strip):])
            i += 1
        i += 1
        yield info, "\n".join(text)


@lru_cache(maxsize=1)
def _repo_keys() -> frozenset:
    return frozenset(json.loads(REPO_MAP.read_text(encoding="utf-8")))


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def problem(obj) -> str | None:
    """What makes `obj` not a well-formed mandate object, or None."""
    if not isinstance(obj, dict):
        return "not one JSON object"
    missing = [k for k in KEYS if k not in obj]
    if missing:
        return f"missing {', '.join(missing)}"
    extra = sorted(k for k in obj if k not in KEYS)
    if extra:
        return f"unknown key {', '.join(extra)}"
    if not isinstance(obj["initiative"], str) or not obj["initiative"].strip():
        return "initiative is not a name"
    if obj["status"] not in STATUSES:
        return f"status is not {' or '.join(STATUSES)}"
    if not _whole(obj["epics"]) or obj["epics"] < 1:
        return "epics is not a positive whole number"
    if not _whole(obj["cards_per_epic"]) or not 1 <= obj["cards_per_epic"] <= MAX_CARDS_PER_EPIC:
        return f"cards_per_epic is not a whole number from 1 to {MAX_CARDS_PER_EPIC}"
    repos = obj["repos"]
    if not isinstance(repos, list) or not repos or not all(isinstance(r, str) for r in repos):
        return "repos is not a list of repo-map keys"
    unknown = [r for r in repos if r not in _repo_keys()]
    if unknown:
        return f"repos names {', '.join(unknown)}, not in config/repo-map.json"
    ends = obj["ends"]
    if ends != STANDING:
        if not isinstance(ends, str) or not _DATE.fullmatch(ends):
            return f"ends is not {STANDING} or a date YYYY-MM-DD"
        try:
            date.fromisoformat(ends)
        except ValueError:
            return f"ends is not a real date: {ends}"
    acts = obj["kept_acts"]
    if not isinstance(acts, list) or not all(isinstance(a, str) for a in acts):
        return "kept_acts is not a list of act ids"
    strange = [a for a in acts if a not in operator_rules.KEPT_ACTS]
    if strange:
        return f"kept_acts names {', '.join(strange)}, not a kept act"
    return None


def parse(body: str | None) -> dict | NoMandate | None:
    """The mandate block in one comment body.

    The JSON object when the block is well formed, `NoMandate("malformed:
    <what>")` when it is read and is not, and None when the body holds no
    mandate block. A block with the info-string `mandate` is read first; with
    none, the first block of no or another info-string whose text carries
    both `"initiative"` and `"status"`."""
    blocks = list(_blocks(body or ""))
    chosen = next((text for info, text in blocks
                   if info.split()[:1] and info.split()[0].lower() == INFO_STRING), None)
    if chosen is None:
        chosen = next((text for info, text in blocks
                       if '"initiative"' in text and '"status"' in text), None)
    if chosen is None:
        return None
    try:
        obj = json.loads(chosen)
    except ValueError as exc:
        return NoMandate(f"malformed: not JSON ({exc})")
    what = problem(obj)
    if what:
        return NoMandate(f"malformed: {what}")
    return obj


def pt_day(on) -> date:
    """The day in PT that `on` falls on. A `date` is that day; a naive
    datetime is read as UTC."""
    if isinstance(on, datetime):
        if on.tzinfo is None:
            on = on.replace(tzinfo=timezone.utc)
        return on.astimezone(_PT).date()
    if isinstance(on, date):
        return on
    raise TypeError(f"on must be a date or a datetime, not {type(on).__name__}")


def _name(initiative) -> str:
    return initiative if isinstance(initiative, str) else getattr(initiative, "name", "")


def _when(comment: dict) -> datetime:
    stamp = str(comment.get("createdAt") or "")
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _judge(name: str, comment: dict, obj: dict | NoMandate, ceo_ids, day: date):
    if isinstance(obj, NoMandate):
        return obj
    if obj["initiative"] != name:
        return NoMandate(ANOTHER)
    if obj["status"] != "signed":
        return NoMandate(DRAFT)
    author = (comment.get("user") or {}).get("id")
    if not author or author not in ceo_ids:
        return NoMandate(NOT_CEO)
    standing = obj["ends"] == STANDING
    ends = STANDING if standing else date.fromisoformat(obj["ends"])
    if not standing and day > ends:
        return NoMandate(f"expired on {obj['ends']}")
    return Mandate(initiative=obj["initiative"], epics=obj["epics"],
                   cards_per_epic=obj["cards_per_epic"], repos=tuple(obj["repos"]),
                   ends=ends, kept_acts=tuple(obj["kept_acts"]), standing=standing,
                   comment_id=comment.get("id") or "",
                   signed_at=comment.get("createdAt") or "")


def live(initiative, comments, *, ceo_ids, on) -> Mandate | NoMandate:
    """The live mandate on one initiative, read on `on` (a date, or a moment
    read as its day in PT), or why there is none.

    `initiative` is its Linear name, or anything carrying `.name`
    (`epic_initiative.Initiative`). `comments` are the records `read` groups
    for it: `{id, createdAt, body, user {id}}`. `ceo_ids` is
    `green_light_reply.ceo_user_ids()`."""
    name = _name(initiative)
    day = pt_day(on)
    ceo = frozenset(ceo_ids)
    newest_reason: NoMandate | None = None
    for comment in sorted(comments or [], key=_when, reverse=True):
        obj = parse(comment.get("body"))
        if obj is None:
            continue
        verdict = _judge(name, comment, obj, ceo, day)
        if isinstance(verdict, Mandate):
            return verdict
        if newest_reason is None:
            newest_reason = verdict
    return newest_reason or NoMandate(NO_COMMENT)


def draft_body(initiative, *, epics: int, cards_per_epic: int, repos,
               ends, kept_acts=()) -> str:
    """A draft mandate comment in exactly the contract's shape, for the CEO to
    sign. Refuses (ValueError) a mandate `parse` would read as malformed."""
    obj = {
        "initiative": _name(initiative),
        "status": "draft",
        "epics": epics,
        "cards_per_epic": cards_per_epic,
        "repos": list(repos),
        "ends": ends.isoformat() if isinstance(ends, date) else ends,
        "kept_acts": list(kept_acts),
    }
    what = problem(obj)
    if what:
        raise ValueError(f"draft_body: {what}")
    return f"```{INFO_STRING}\n{json.dumps(obj, ensure_ascii=False)}\n```"


# --------------------------------------------------------------------------- #
# the one Linear read                                                          #
# --------------------------------------------------------------------------- #


def read(initiative_ids=None) -> dict[str, list[dict]]:
    """The comments on Linear initiatives, grouped by initiative id, in one
    paged read. Given ids, every asked initiative is a key (`[]` when it holds
    no comment); given None, every initiative holding a comment is."""
    if initiative_ids is None:
        nodes = linear_ops.gql_paged(QUERY_EVERY, connection="comments")
        out: dict[str, list[dict]] = {}
    else:
        ids = list(dict.fromkeys(initiative_ids))
        if not ids:
            return {}
        nodes = linear_ops.gql_paged(QUERY_ASKED, {"ids": ids}, connection="comments")
        out = {i: [] for i in ids}
    for node in nodes:
        iid = ((node or {}).get("initiative") or {}).get("id")
        if not iid or (initiative_ids is not None and iid not in out):
            continue
        out.setdefault(iid, []).append(node)
    return out


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #


def line(name: str, answer: Mandate | NoMandate) -> str:
    """The one line `show` prints for an initiative."""
    if isinstance(answer, NoMandate):
        return f"{PREFIX} {name} none — {answer.reason}"
    ends = answer.ends if answer.standing else answer.ends.isoformat()
    acts = ", ".join(answer.kept_acts) or "none"
    return (f"{PREFIX} {name} live — epics {answer.epics} · cards_per_epic "
            f"{answer.cards_per_epic} · repos {', '.join(answer.repos)} · ends {ends} · "
            f"kept_acts {acts} · comment {answer.comment_id} · signed {answer.signed_at}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mandate.py", description="An initiative's live mandate, or none (DRE-9947).")
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="print an initiative's live mandate, or none")
    show.add_argument("name", help="the initiative's Linear name, word for word")
    show.add_argument("--on", type=date.fromisoformat, default=None,
                      help="the day to read it on (default: today in PT)")
    args = parser.parse_args(argv)

    on = args.on or pt_day(datetime.now(timezone.utc))
    try:
        ceo = ceo_user_ids()
        groups = read()
    except Exception as exc:  # noqa: BLE001 — any failed read is reported, not raised
        print(f"{PREFIX} {args.name} unknown — could not read: {exc}", file=sys.stderr)
        return 1
    named = [iid for iid, comments in groups.items()
             if any(((c.get("initiative") or {}).get("name")) == args.name for c in comments)]
    if len(named) > 1:
        print(line(args.name, NoMandate(f"{len(named)} initiatives carry that name")))
        return 0
    comments = groups[named[0]] if named else []
    print(line(args.name, live(args.name, comments, ceo_ids=ceo, on=on)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
