#!/usr/bin/env python3
"""A repo's stage, read from one field in its release.json (DRE-10716, epic DRE-10702).

The CEO, 2026-12-14: *"If it's not in production we should be running it hot
and fast."* Every fleet repo has a stage. `prelaunch` (no customers yet) merges
on a green build unless the review found a serious fault, and is often reviewed
after; `live` is today's gate, unchanged.
`standards/release-stage.md` says what each stage means. This module is the one
place the stage is read. It changes no gate by itself: nothing calls it until
the gate card of the epic lands.

THE MARK. A top-level `stage` field in the repo's `.github/bureau/release.json`
(`DATA_PATH`, the file the release train reads), beside the CEO's recorded
decisions, oldest first:

    "stage": "prelaunch",
    "stage_decisions": [
      {"stage": "prelaunch", "decided_at": "2026-12-14T08:30:00-08:00",
       "decided_by": "CEO", "words": "…his words…", "source": "DRE-10702"}
    ]

`release_train.check_schema` ignores any top-level key it does not know, so
the two keys break no repo's train (`tests/test_release_stage.py` pins it).

FAIL-CLOSED IN ONE DIRECTION. The effective stage is `prelaunch` only when the
file is a JSON object, `stage` is exactly `"prelaunch"`, and the LAST entry of
`stage_decisions` is well-formed — all five keys, each a non-empty string,
`decided_at` ISO-8601 with an offset — with `stage` `"prelaunch"` and
`decided_by` `"CEO"`. Every other reading is `live`, the full gate: no file,
JSON that does not parse, no `stage`, any other value, no decisions, a last
decision that disagrees or is malformed, a read that failed. `read --repo`
reads the DEFAULT branch's head, never a pull request's, so a pull request
cannot mark its own repo.

THE DECISION CHECK (`verify_decision`). The critic holds no Linear key
(DRE-2696), so whether the CEO really decided is a machine reading the gate
makes. `verified` only when the entry is well-formed, the card its `source`
names exists, that card or one of its children carries the `repo:<slug>` label
of the repo whose file this is, and either

  1. a comment on the source card that `spoken_thread.read` labels
     `ceo-via-console` — the console's signature checked — contains his
     `words`, or
  2. the source card is an epic whose description contains his `words`, and
     its history shows one of `green_light_reply.ceo_user_ids()` moving it to
     `In Progress`.

Nothing else proves he decided. The CEO, 2026-12-18: "(a) only my signed
answer counts". The console's Green Light Approve is posted unsigned, as the
pipeline's own Linear user, the user every agent posts as, so an Approve on
the epic's thread is never counted, whoever's key reads it.

His `words` must be at least `WORDS_FLOOR_CHARS` characters and
`WORDS_FLOOR_WORDS` words once runs of whitespace are collapsed, or the
decision is `unverified` with the floor named: a quote of "we" would be found
in almost anything he ever wrote. "Contains the words" compares after
collapsing runs of whitespace, on word boundaries, so a quote cannot begin or
end inside one of his words. The floor is the decision check's alone; `read`
and `changes_stage` do not apply it. A Linear read that fails is `unknown`;
anything else short of `verified` is `unverified`, with the reason naming
what was missing.

THE READS. The thread is `spoken_thread.read`. The source card, its history
and its children's labels are read through existing read sites, so this module
adds none to `config/linear-direct-reads.json`: `groom_verify_agent._read_card`
(one request: description, labels, children, and the 50 newest history entries
with their actor) and `linear_ops.children_of`. The Linear modules are
imported inside the functions that need them, so `read` and `changes_stage`
stay standard library only.

CLI (every command exits 0):

    release_stage.py read --file <path>
    release_stage.py read --repo <owner/name>
        stage=<live|prelaunch>
        reason=<one line>
    release_stage.py verify-decision --file <path> --repo <owner/name>
        decision=<verified|unverified|unknown>
        reason=<one line>

`verify-decision` checks the file's LAST `stage_decisions` entry, for the
`config/repo-map.json` slug whose value is `--repo`. It needs
`LINEAR_API_KEY`; without one it prints `decision=unknown`.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LIVE = "live"
PRELAUNCH = "prelaunch"
DATA_PATH = ".github/bureau/release.json"
STAGES = (PRELAUNCH, LIVE)

#: The five keys every `stage_decisions` entry carries, in the contract's order.
DECISION_KEYS = ("stage", "decided_at", "decided_by", "words", "source")
CEO = "CEO"

VERIFIED = "verified"
UNVERIFIED = "unverified"
UNKNOWN = "unknown"

#: The floor on the CEO's quoted `words`, in the decision check only: after
#: runs of whitespace are collapsed, at least this many characters and words.
WORDS_FLOOR_CHARS = 40
WORDS_FLOOR_WORDS = 6

#: The lane an approved epic is moved into.
IN_PROGRESS = "In Progress"

#: A Linear card id, the only kind of `source` that can be read.
CARD_ID = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")

#: How many history entries `groom_verify_agent.CARD_QUERY` reads (the newest).
HISTORY_WINDOW = 50

PT = ZoneInfo("America/Los_Angeles")
REPO_MAP = Path(__file__).resolve().parent.parent / "config" / "repo-map.json"

_MISSING = object()


class Reading(NamedTuple):
    """The effective stage, why, and the last decision entry (or None)."""

    stage: str
    reason: str
    decision: object


class Verification(NamedTuple):
    """`verified`, `unverified` or `unknown`, and why."""

    status: str
    reason: str


# --------------------------------------------------------------------------- #
# the reader                                                                   #
# --------------------------------------------------------------------------- #

def _shown(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _type_name(value) -> str:
    return {list: "array", dict: "object", str: "string", bool: "boolean",
            type(None): "null"}.get(type(value), "number")


def _has_offset(stamp: str) -> bool:
    try:
        found = datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    return found.tzinfo is not None


def decision_problem(entry) -> str | None:
    """What is wrong with one `stage_decisions` entry, or None when it is
    well-formed. `decided_by` other than the CEO is a problem too."""
    if not isinstance(entry, dict):
        return f"it is a JSON {_type_name(entry)}, not an object"
    missing = [key for key in DECISION_KEYS if key not in entry]
    if missing:
        return f"it is missing {', '.join(missing)}"
    for key in DECISION_KEYS:
        value = entry[key]
        if not isinstance(value, str) or not value.strip():
            return f"its {key} is {_shown(value)}, not a non-empty string"
    if not _has_offset(entry["decided_at"]):
        return (f"its decided_at {_shown(entry['decided_at'])} is not an ISO-8601 time "
                "with an offset")
    if entry["stage"] not in STAGES:
        return f"its stage {_shown(entry['stage'])} is neither \"prelaunch\" nor \"live\""
    if entry["decided_by"] != CEO:
        return f"it was decided by {_shown(entry['decided_by'])}, not the CEO"
    return None


def _parse(text) -> tuple[dict | None, str | None]:
    """The file as a JSON object, or None and why not."""
    try:
        doc = json.loads(text)
    except (ValueError, TypeError) as exc:
        return None, f"release.json is not valid JSON ({exc})"
    if not isinstance(doc, dict):
        return None, f"release.json is a JSON {_type_name(doc)}, not an object"
    return doc, None


def read(text: str | None) -> Reading:
    """The effective stage of a release.json's text (None for no file)."""
    if text is None:
        return Reading(LIVE, "no release.json — live by default", None)
    doc, why = _parse(text)
    if doc is None:
        return Reading(LIVE, f"{why} — live", None)
    if "stage" not in doc:
        return Reading(LIVE, "no stage field — live by default", None)
    stage = doc["stage"]
    decisions = doc.get("stage_decisions", _MISSING)
    last = (decisions[-1] if isinstance(decisions, list) and decisions
            and isinstance(decisions[-1], dict) else None)
    if stage == LIVE:
        return Reading(LIVE, "stage is live", last)
    if stage != PRELAUNCH:
        return Reading(LIVE, f"stage is {_shown(stage)}, not exactly \"prelaunch\" or "
                             "\"live\" — live", last)
    if decisions is _MISSING:
        return Reading(LIVE, "a prelaunch mark with no stage_decisions — live until the "
                             "CEO's decision is recorded beside it", None)
    if not isinstance(decisions, list):
        return Reading(LIVE, f"stage_decisions is not a list (a JSON "
                             f"{_type_name(decisions)}) — live", None)
    if not decisions:
        return Reading(LIVE, "stage_decisions is empty — live until the CEO's decision is "
                             "recorded beside the prelaunch mark", None)
    entry = decisions[-1]
    if (isinstance(entry, dict) and isinstance(entry.get("decided_by"), str)
            and entry.get("decided_by") != CEO):
        return Reading(LIVE, f"the last stage decision was made by "
                             f"{_shown(entry['decided_by'])}, not the CEO — live", last)
    problem = decision_problem(entry)
    if problem:
        return Reading(LIVE, f"the last stage decision is malformed: {problem} — live", last)
    if entry["stage"] != PRELAUNCH:
        return Reading(LIVE, f"the last stage decision says {entry['stage']}, not "
                             "prelaunch — live", last)
    return Reading(PRELAUNCH, f"stage is prelaunch, decided by the CEO at "
                              f"{_pt(entry['decided_at'])} ({entry['source']})", last)


def changes_stage(before_text: str | None, after_text: str | None) -> bool:
    """Does going from one text of release.json to the other change the
    stage mark? None is an absent file, which carries neither key."""
    if before_text is None and after_text is None:
        return False
    sides = []
    for text in (before_text, after_text):
        if text is None:
            sides.append({})
            continue
        doc, _ = _parse(text)
        sides.append(doc)
    before, after = sides
    if before is None or after is None:
        # One side does not parse: a change, whatever it is. Both unparseable
        # and unchanged is no change; both unparseable and different is one.
        return not (before is None and after is None and before_text == after_text)
    return any(before.get(key, _MISSING) != after.get(key, _MISSING)
               for key in ("stage", "stage_decisions"))


def _pt(stamp) -> str:
    if not isinstance(stamp, str):
        return "an unknown time"
    try:
        found = datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
    except ValueError:
        return "an unknown time"
    if found.tzinfo is None:
        return "an unknown time"
    return found.astimezone(PT).strftime("%Y-%m-%d %H:%M") + " PT"


def announcement(repo: str, before: Reading, after: Reading) -> str:
    """One plain-English paragraph for a stage change the gate merged."""
    if before.stage != after.stage:
        lead = f"{repo} is now {after.stage}, where it was {before.stage}."
    else:
        lead = f"{repo} stays {after.stage} — its stage record changed."
    entry = after.decision if isinstance(after.decision, dict) else None
    if entry is None:
        said = " There is no decision recorded beside it."
    else:
        who = "the CEO" if entry.get("decided_by") == CEO else _shown(entry.get("decided_by"))
        said = (f" The decision was made by {who} at {_pt(entry.get('decided_at'))}, "
                f"in his words: \"{' '.join(str(entry.get('words') or '').split())}\" — "
                f"recorded on {entry.get('source')}.")
    return f"{lead}{said} Why it reads {after.stage}: {after.reason}."


# --------------------------------------------------------------------------- #
# read --repo: the default branch's head                                       #
# --------------------------------------------------------------------------- #

def _gh(args: list[str]) -> str:
    """`gh <args>`'s stdout; raises with gh's own error on a non-zero exit."""
    run = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    if run.returncode != 0:
        raise RuntimeError((run.stderr or run.stdout).strip()
                           or f"gh exited {run.returncode}")
    return run.stdout


#: How often `read_repo` reads before a failure counts, READ_RETRY_SECONDS apart.
READS = 3


def _file_answer(repo: str) -> str | None:
    """GitHub's answer for the file on the default branch, or None when that
    branch has no such file. One bad answer decides nothing (DRE-13710): "no
    file" is believed once two reads say so, and a failure once READS did.
    Raises with the last error."""
    missing = 0
    for turn in range(READS):
        if turn:
            time.sleep(float(os.environ.get("READ_RETRY_SECONDS") or 5))
        try:
            branch = _gh(["api", f"repos/{repo}", "--jq", ".default_branch"]).strip()
            if not branch:
                raise RuntimeError("GitHub named no default branch")
        except Exception as exc:  # noqa: BLE001 — tried again, then said
            error = exc
            continue
        ref = urllib.parse.quote(branch, safe="")
        try:
            return _gh(["api", f"repos/{repo}/contents/{DATA_PATH}?ref={ref}"])
        except Exception as exc:  # noqa: BLE001 — tried again, then said
            error = exc
            missing += "HTTP 404" in str(exc)
            if missing == 2:
                return None
    raise error


def read_repo(repo: str) -> Reading:
    """The stage of `repo`, read from its DEFAULT branch's head — never a pull
    request's. Two 404s for the file, once the default branch has been read, are
    a repo with no release.json. Any other error is `live`, and the reason says
    the file could not be read (`could_not_be_read`), with the error."""
    try:
        answer = _file_answer(repo)
        if answer is None:
            return read(None)
        doc = json.loads(answer)
        text = base64.b64decode(doc["content"]).decode("utf-8")
    except Exception as exc:  # noqa: BLE001 — every failed read is the full gate
        error = " ".join(f"{type(exc).__name__}: {exc}".split())
        return Reading(LIVE, f"{DATA_PATH} on {repo}'s default branch {NOT_READ} "
                             f"({error}) — live", None)
    return read(text)


#: What a failed read's reason says. evaluate_and_merge.sh reads it too.
NOT_READ = "could not be read"


def could_not_be_read(reading: Reading) -> bool:
    """Did the read itself fail, so that nobody knows the stage?"""
    return NOT_READ in reading.reason


# --------------------------------------------------------------------------- #
# the decision check                                                           #
# --------------------------------------------------------------------------- #

_ISSUES: dict = {}


def _source_issue(source: str) -> dict:
    """The source card through `groom_verify_agent._read_card`, once per
    process. Raises LookupError when Linear returns no such card."""
    if source not in _ISSUES:
        import groom_verify_agent
        import linear_ops

        try:
            _ISSUES[source] = groom_verify_agent._read_card(linear_ops, source)
        except ValueError as exc:
            raise LookupError(f"{source} was not found in Linear ({exc})") from exc
    return _ISSUES[source]


def read_card(source: str) -> dict:
    """The source card: its description, its labels and its children's ids."""
    issue = _source_issue(source)
    return {"description": issue.get("description") or "",
            "labels": [(n or {}).get("name") or ""
                       for n in ((issue.get("labels") or {}).get("nodes") or [])],
            "children": [(n or {}).get("identifier")
                         for n in ((issue.get("children") or {}).get("nodes") or [])]}


def read_history(source: str) -> list[dict]:
    """The source card's newest `HISTORY_WINDOW` history entries, each
    `{createdAt, toState {name}, actor {id}}`."""
    return list(((_source_issue(source).get("history") or {}).get("nodes")) or [])


def read_child_labels(source: str) -> list[list[str]]:
    """Each child card's label names."""
    import linear_ops

    return [linear_ops._label_names(node) for node in linear_ops.children_of(source)]


def _flat(text) -> str:
    return " ".join(str(text or "").split())


def _contains(text, words) -> bool:
    """`words` in `text`, whitespace collapsed, starting and ending on a word
    boundary: never inside one of his words."""
    wanted = _flat(words)
    if not wanted:
        return False
    found = re.search(r"(?<!\w)" + re.escape(wanted) + r"(?!\w)", _flat(text))
    return found is not None


def words_problem(words) -> str | None:
    """Why the quoted words are too short to prove anything, or None."""
    flat = _flat(words)
    if len(flat) < WORDS_FLOOR_CHARS or len(flat.split()) < WORDS_FLOOR_WORDS:
        return (f"its words {_shown(flat)} are under the floor of {WORDS_FLOOR_CHARS} "
                f"characters and {WORDS_FLOOR_WORDS} words, short enough to be found in "
                "almost anything the CEO wrote")
    return None


def _why(exc: BaseException) -> str:
    return " ".join(f"{type(exc).__name__}: {exc}".split())


def verify_decision(entry, repo_slug: str) -> Verification:
    """Did the CEO make this stage decision, for this repo? See the module
    docstring for the rule; every Linear read that fails is `unknown`."""
    import green_light_reply
    import spoken_thread

    problem = decision_problem(entry)
    if problem:
        return Verification(UNVERIFIED, f"the stage decision is malformed: {problem}")
    short = words_problem(entry["words"])
    if short:
        return Verification(UNVERIFIED, f"the stage decision proves nothing: {short}")
    source = entry["source"].strip()
    words = entry["words"]
    if not CARD_ID.match(source):
        return Verification(UNVERIFIED, f"the decision's source {_shown(source)} names no "
                                        "Linear card")
    try:
        card = read_card(source)
    except LookupError as exc:
        return Verification(UNVERIFIED, f"{source}, the card the decision names, does not "
                                        f"exist: {_flat(exc)}")
    except Exception as exc:  # noqa: BLE001
        return Verification(UNKNOWN, f"{source} could not be read from Linear: {_why(exc)}")

    label = f"repo:{repo_slug}"
    epic = bool(card["children"])
    if label not in card["labels"]:
        if not epic:
            return Verification(UNVERIFIED, f"{source} does not carry the {label} label of "
                                            "this repo, and has no child cards")
        try:
            child_labels = read_child_labels(source)
        except Exception as exc:  # noqa: BLE001
            return Verification(UNKNOWN, f"{source}'s child cards could not be read from "
                                         f"Linear: {_why(exc)}")
        if not any(label in labels for labels in child_labels):
            return Verification(UNVERIFIED, f"neither {source} nor any of its child cards "
                                            f"carries the {label} label of this repo")

    try:
        voices = spoken_thread.read(source)
    except Exception as exc:  # noqa: BLE001
        return Verification(UNKNOWN, f"{source}'s thread could not be read from Linear: "
                                     f"{_why(exc)}")
    for voice in voices:
        if voice.kind == spoken_thread.CEO_VIA_CONSOLE and _contains(voice.body, words):
            return Verification(VERIFIED, f"a comment on {source} the console signed as the "
                                          "CEO's contains his words on word boundaries")

    doubts = []
    if any(v.kind == spoken_thread.UNCHECKED for v in voices):
        doubts.append(f"a console answer on {source} could not be checked, so it may be "
                      "the CEO's")
    if not epic:
        if doubts:
            return Verification(UNKNOWN, "; ".join(doubts))
        return Verification(UNVERIFIED, f"no comment on {source} that the console signed as "
                                        f"the CEO's contains his words on word boundaries, "
                                        f"and {source} is not an epic")
    if not _contains(card["description"], words):
        if doubts:
            return Verification(UNKNOWN, "; ".join(doubts))
        return Verification(UNVERIFIED, f"no comment on {source} that the console signed as "
                                        f"the CEO's contains his words, and the description "
                                        f"of epic {source} does not contain them, both read "
                                        "on word boundaries")

    # The CEO's own move to In Progress. A console Approve on the thread is
    # never counted: it is unsigned, posted as the user every agent posts as.
    try:
        ceo_ids = green_light_reply.ceo_user_ids()
    except Exception as exc:  # noqa: BLE001
        ceo_ids = None
        doubts.append(f"the CEO's declared Linear ids could not be read: {_why(exc)}")
    if ceo_ids is not None:
        try:
            history = read_history(source)
        except Exception as exc:  # noqa: BLE001
            history = None
            doubts.append(f"{source}'s history could not be read from Linear: {_why(exc)}")
        if history is not None:
            for move in history:
                lane = _flat(((move or {}).get("toState") or {}).get("name"))
                actor = ((move or {}).get("actor") or {}).get("id")
                if lane.lower() == IN_PROGRESS.lower() and actor in ceo_ids:
                    return Verification(VERIFIED, f"epic {source}'s description contains his "
                                                  f"words, and the CEO moved it to "
                                                  f"{IN_PROGRESS}")
            if len(history) >= HISTORY_WINDOW:
                doubts.append(f"{source}'s history holds more than the {HISTORY_WINDOW} "
                              "newest entries read, so the CEO's move may lie past them")

    if doubts:
        return Verification(UNKNOWN, "; ".join(doubts))
    return Verification(UNVERIFIED, f"epic {source}'s description contains his words, but "
                                    "nothing shows the CEO approved it: no comment the "
                                    f"console signed as his, and no move to {IN_PROGRESS} by "
                                    "him in its history")


# --------------------------------------------------------------------------- #
# the CLI                                                                      #
# --------------------------------------------------------------------------- #

def slug_for(repo: str, path: Path = REPO_MAP) -> str | None:
    """The `config/repo-map.json` key whose value is `repo`, or None."""
    mapping = json.loads(Path(path).read_text(encoding="utf-8"))
    for slug, full in mapping.items():
        if isinstance(full, str) and full.lower() == repo.strip().lower():
            return slug
    return None


def _read_file(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def _verify_file(path: str, repo: str) -> Verification:
    if not (os.environ.get("LINEAR_API_KEY") or "").strip():
        return Verification(UNKNOWN, "no LINEAR_API_KEY, so the CEO's decision cannot be "
                                     "read from Linear")
    text = _read_file(path)
    if text is None:
        return Verification(UNVERIFIED, f"{path} does not exist, so it records no decision")
    doc, why = _parse(text)
    if doc is None:
        return Verification(UNVERIFIED, f"{why}, so it records no decision")
    decisions = doc.get("stage_decisions")
    if not isinstance(decisions, list) or not decisions:
        return Verification(UNVERIFIED, "stage_decisions holds no decision to check")
    slug = slug_for(repo)
    if slug is None:
        return Verification(UNVERIFIED, f"{repo} is not a value in config/repo-map.json, so "
                                        "no repo: label can match it")
    return verify_decision(decisions[-1], slug)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="release_stage.py",
        description="A repo's stage, read from its release.json (DRE-10716).")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("read", help="print the effective stage")
    source = one.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", help="a release.json on disk")
    source.add_argument("--repo", help="owner/name — its default branch's release.json")
    check = sub.add_parser("verify-decision",
                           help="check the file's last stage decision against Linear")
    check.add_argument("--file", required=True)
    check.add_argument("--repo", required=True, help="owner/name")
    args = parser.parse_args(argv)

    if args.command == "read":
        try:
            reading = (read(_read_file(args.file)) if args.file
                       else read_repo(args.repo))
        except Exception as exc:  # noqa: BLE001 — an unread file is the full gate
            reading = Reading(LIVE, f"the release.json could not be read ({_why(exc)}) "
                                    "— live", None)
        print(f"stage={reading.stage}")
        print(f"reason={_flat(reading.reason)}")
        return 0

    try:
        result = _verify_file(args.file, args.repo)
    except Exception as exc:  # noqa: BLE001 — never a verified decision nobody read
        result = Verification(UNKNOWN, f"the decision could not be checked: {_why(exc)}")
    print(f"decision={result.status}")
    print(f"reason={_flat(result.reason)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
