#!/usr/bin/env python3
"""An initiative's signed mandate, read by code, or read as none (DRE-9947).

The automatic epic start (DRE-9942) starts an epic only inside the limits the
CEO signed for its initiative. This module reads those limits and acts on
nothing: it moves no card and posts no comment.

## The record (DRE-10263)

A mandate is the console's own record of it, which the read door serves at
`/mandates` (`bureau_read.mandates()`, agent-bureau's DRE-10261). No Linear
comment is read for a mandate: the mandates the CEO signed in Linear were
carried into the console's record as `signed`, each naming the comment it was
carried from (`carried_from`). `read` groups the door's entries by initiative
id, each as one record:

    {"id": <record_id>, "createdAt": <at>, "initiative": {"id", "name"},
     "status", "epics", "cards_per_epic", "repos", "ends", "kept_acts", "by",
     "carried_from"}

`id`, `createdAt` and `initiative {id name}` are the keys a comment carried,
kept under those names for the callers that read them (the replay's and the
self-answer's fingerprints, `reconcile`'s initiative names). A record carries
no `body` and no `user`. The limits are checked as they always were
(`problem`):

  * `initiative` — the initiative's Linear name, word for word.
  * `status` — `signed`, `draft` or `revoked`.
  * `epics` — a positive whole number: how many epics may be in motion.
  * `cards_per_epic` — a whole number from 1 to 12.
  * `repos` — keys of `config/repo-map.json`, at least one.
  * `ends` — `standing`, or a date `YYYY-MM-DD`: live through that day in PT.
  * `kept_acts` — ids from `operator_rules.KEPT_ACTS`; may be empty.

A record is **live** only when its `status` is `signed`, it names this
initiative, it is well formed, and `ends` is `standing` or not yet past. The
console's owner rule is the signature, so no author is checked here:
`live`'s `ceo_ids` is accepted and ignored. Records are read newest first: the
first live one wins, and a well-formed `revoked` record naming this
initiative ends the read — `revoked by <by> on <date PT>` — so no older
signed record outlives a revoke, whether the console serves one record per
initiative or a history. A record naming another initiative is skipped. With
none live, the reason is the newest record's, and `no mandate in the console`
when there is none.

## The one read

`read(initiative_ids=None)` asks the door once. Given ids, every asked id is a
key (`[]` when it has no record); given None, every initiative the door
serves is. A door that cannot be read raises `bureau_read.ReadUnknown` —
never "no mandates" — so a caller fails closed. This module sends Linear
nothing.

## CLI

    mandate.py show "<initiative name>" [--on YYYY-MM-DD]
        `mandate: <name> live — …` or `mandate: <name> none — <reason>`, read
        on `--on` (default: today in PT). Exit 0 read, 1 when the door could
        not be read, 2 on a usage error.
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

import bureau_read  # noqa: E402 — the read door's `/mandates`
import operator_rules  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPO_MAP = ROOT / "config" / "repo-map.json"

#: Opens every line `show` prints.
PREFIX = "mandate:"

KEYS = ("initiative", "status", "epics", "cards_per_epic", "repos", "ends", "kept_acts")
SIGNED = "signed"
REVOKED = "revoked"
STATUSES = (SIGNED, "draft", REVOKED)
STANDING = "standing"
MAX_CARDS_PER_EPIC = 12

#: The reasons a record, or an initiative, has no live mandate. `NO_COMMENT`
#: keeps the name it had when a mandate was a Linear comment.
NO_COMMENT = "no mandate in the console"
DRAFT = "draft, not signed"
ANOTHER = "names another initiative"
#: Opens the reason a well-formed `revoked` record naming this initiative
#: gives — the one reason that ends `live`'s walk.
_REVOKED_BY = "revoked by "
#: No longer a reason `live` gives (DRE-10263: the console's owner rule is the
#: signature); kept while a caller still names it.
NOT_CEO = "not posted by the CEO"

_PT = ZoneInfo("America/Los_Angeles")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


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
    comment_id: str  # the console record's id (its name from when it was a comment's)
    signed_at: str  # the record's `at`
    by: str = ""  # who pressed, as the console records it


@dataclass(frozen=True)
class NoMandate:
    """No live mandate, and why."""
    reason: str


# --------------------------------------------------------------------------- #
# the pure parts                                                               #
# --------------------------------------------------------------------------- #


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


def record(entry: dict) -> dict:
    """One `/mandates` entry as the record `read` groups — see the module
    docstring for its keys."""
    return {"id": entry.get("record_id"), "createdAt": entry.get("at"),
            "initiative": {"id": entry.get("initiative_id"), "name": entry.get("initiative")},
            **{k: entry.get(k) for k in ("status", "epics", "cards_per_epic", "repos", "ends",
                                         "kept_acts", "by", "carried_from")}}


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


def _when(rec) -> datetime:
    """When a record was pressed (`createdAt`); the earliest moment for one
    that says no time, or is no record."""
    stamp = str((rec.get("createdAt") if isinstance(rec, dict) else None) or "")
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _limits(rec: dict) -> dict:
    """The record's limits as the object `problem` checks."""
    out = {k: rec[k] for k in KEYS[1:] if k in rec}
    if "initiative" in rec:
        out["initiative"] = (rec.get("initiative") or {}).get("name")
    return out


def _judge(name: str, rec, day: date) -> Mandate | NoMandate:
    if not isinstance(rec, dict):
        return NoMandate("malformed: not one record")
    obj = _limits(rec)
    what = problem(obj)
    if what:
        return NoMandate(f"malformed: {what}")
    if obj["initiative"] != name:
        return NoMandate(ANOTHER)
    if obj["status"] == REVOKED:
        return NoMandate(f"{_REVOKED_BY}{rec.get('by') or 'nobody named'} on "
                         f"{pt_day(_when(rec)).isoformat()}")
    if obj["status"] != SIGNED:
        return NoMandate(DRAFT)
    standing = obj["ends"] == STANDING
    ends = STANDING if standing else date.fromisoformat(obj["ends"])
    if not standing and day > ends:
        return NoMandate(f"expired on {obj['ends']}")
    return Mandate(initiative=obj["initiative"], epics=obj["epics"],
                   cards_per_epic=obj["cards_per_epic"], repos=tuple(obj["repos"]),
                   ends=ends, kept_acts=tuple(obj["kept_acts"]), standing=standing,
                   comment_id=str(rec.get("id") or ""),
                   signed_at=str(rec.get("createdAt") or ""), by=str(rec.get("by") or ""))


def live(initiative, records, *, on, ceo_ids=None) -> Mandate | NoMandate:
    """The live mandate on one initiative, read on `on` (a date, or a moment
    read as its day in PT), or why there is none.

    `initiative` is its Linear name, or anything carrying `.name`
    (`epic_initiative.Initiative`). `records` are the ones `read` groups for
    it. `ceo_ids` is accepted and ignored: the console's owner rule is the
    signature now (DRE-10263), so a call passing it gets exactly the answer
    the same call without it gets."""
    del ceo_ids
    name = _name(initiative)
    day = pt_day(on)
    newest_reason: NoMandate | None = None
    for rec in sorted(records or [], key=_when, reverse=True):
        verdict = _judge(name, rec, day)
        if isinstance(verdict, Mandate):
            return verdict
        if verdict.reason.startswith(_REVOKED_BY):
            return verdict  # the CEO's stop: no older record outlives it
        if newest_reason is None:
            newest_reason = verdict
    return newest_reason or NoMandate(NO_COMMENT)


# --------------------------------------------------------------------------- #
# the one read                                                                 #
# --------------------------------------------------------------------------- #


def read(initiative_ids=None) -> dict[str, list[dict]]:
    """The console's mandate records, grouped by initiative id, from one read
    of the door's `/mandates`. Given ids, every asked initiative is a key
    (`[]` when it has no record) and nothing is asked for none; given None,
    every initiative the door serves is. Raises `bureau_read.ReadUnknown`
    when the door cannot be read."""
    if initiative_ids is None:
        out: dict[str, list[dict]] = {}
    else:
        out = {i: [] for i in dict.fromkeys(initiative_ids)}
        if not out:
            return {}
    for entry in bureau_read.mandates()["mandates"]:
        iid = entry.get("initiative_id")
        if not iid or (initiative_ids is not None and iid not in out):
            continue
        out.setdefault(iid, []).append(record(entry))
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
            f"kept_acts {acts} · record {answer.comment_id} · signed {answer.signed_at} "
            f"by {answer.by}")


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
        groups = read()
    except Exception as exc:  # noqa: BLE001 — any failed read is reported, not raised
        print(f"{PREFIX} {args.name} unknown — could not read: {exc}", file=sys.stderr)
        return 1
    named = [iid for iid, records in groups.items()
             if any(((r.get("initiative") or {}).get("name")) == args.name for r in records)]
    if len(named) > 1:
        print(line(args.name, NoMandate(f"{len(named)} initiatives carry that name")))
        return 0
    records = groups[named[0]] if named else []
    print(line(args.name, live(args.name, records, on=on)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
