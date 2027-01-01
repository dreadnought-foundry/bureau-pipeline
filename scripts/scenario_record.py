#!/usr/bin/env python3
"""What a scenario run found, written down and read back (DRE-15422).

A scenario run is an agent playing a change's scenarios in the product's test
sandbox. What it found is a RECORD and never a gate, in every repo: nothing
that decides a merge or a release may import this file or read its line
(`tests/test_scenario_run_never_gates.py` holds that).

This is the record's one writer and its one reader. It is a comment on the
change's Linear card, and the same text on its pull request. The first line:

    🎭 scenario-run: card=<DRE-N> repo=<slug> pr=<n> head=<40hex> content=<64hex|none> event=<github event> result=<passed|failed|could-not-run> scenarios=<n> passed=<n> failed=<n> not-run=<n> run=<url>

    write   works out the result from the agent's result file, then posts the
            record on the card and on the pull request. The card is the
            record: one that never took it exits 1, and a pull request that
            never took its copy is a line in the log. `--private` puts only
            the first line on the pull request.
    read    prints a card's newest record and where it stands: `current` (the
            same head, or the same content id, which outlives a base merge as
            scripts/verdict_content.py says), `earlier`, `none`, or `unasked`
            when neither was given. A thread that cannot be read exits 2 and
            never says `none`.
    find    prints every record on a repo's cards since a time, oldest first.

Only the pipeline's own comments count, judged against `linear_ops.viewer_id`:
when that cannot be read, nothing is vouched for and the read fails.

`result` is `failed` when any scenario failed, `passed` when one passed and
none failed, and `could-not-run` when none was played or the result cannot be
read. A result file is read whole or not at all: one scenario that breaks the
contract makes the file unreadable, because the rest of it then says nothing
that can be relied on.

Text from the result file is data. Every cell loses each `@` (GitHub notifies
the person behind an `@name`), is flattened to one line, its verdict markers are
replaced (the merge gate reads those out of comments), and it is cut at
`CELL_LIMIT` characters.

Usage:
    scenario_record.py write --card DRE-N --repo SLUG --pr N --head SHA [--content ID]
        --event EVENT --run-url URL --people scenarios.json --result FILE
        [--reason WHY] [--private]
    scenario_record.py read DRE-N [--pr N] [--head SHA] [--content ID] [--json]
    scenario_record.py find --repo SLUG --since ISO-TIME [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404 — fixed argv, no shell
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import door_reads  # noqa: E402
import linear_ops  # noqa: E402
import merge_gate  # noqa: E402

REPO_MAP = Path(__file__).resolve().parent.parent / "config" / "repo-map.json"

MARK = "🎭 scenario-run:"
PASSED, FAILED, COULD_NOT_RUN, NOT_RUN = "passed", "failed", "could-not-run", "not-run"
CLOSING = "This is a record. It holds no merge and no release."
TABLE_HEAD = ("| Scenario | Signed in as | At once | Result | What was seen |\n"
              "| --- | --- | --- | --- | --- |")
CELL_LIMIT = 300
SHOWN = 20
MARKER_REPLACED = "[removed]"
#: Tries of each post and the waits between them, as verify.yml posts.
TRIES = 4

CURRENT, EARLIER, NONE, UNASKED = "current", "earlier", "none", "unasked"

#: What each value of the opening line may be.
SHAPES = {
    "card": r"DRE-\d+", "repo": r"[A-Za-z0-9._-]+", "pr": r"\d+",
    "head": r"[0-9a-f]{40}", "content": r"[0-9a-f]{64}|none", "event": r"[A-Za-z0-9_-]+",
    "result": f"{PASSED}|{FAILED}|{COULD_NOT_RUN}", "scenarios": r"\d+",
    "passed": r"\d+", "failed": r"\d+", "not-run": r"\d+", "run": r"https://\S+",
}
NUMBERS = ("pr", "scenarios", "passed", "failed", "not-run")
LINE = re.compile(re.escape(MARK) + "".join(
    rf" {name}=(?P<{name.replace('-', '_')}>{shape})" for name, shape in SHAPES.items()))

_MARKERS = re.compile("|".join(re.escape(m) for m in merge_gate.VERDICT_MARKERS),
                      re.IGNORECASE)


class Unread(Exception):
    """What was asked for could not be read. The message is the reason."""


def repo_map() -> dict:
    return json.loads(REPO_MAP.read_text(encoding="utf-8"))


# -- text -------------------------------------------------------------------

def clean(text) -> str:
    """`text` as one line that carries no `@` and no verdict marker, cut at
    `CELL_LIMIT`. The `@` goes first and the line is flattened next, so a marker
    split by either is still found."""
    said = _MARKERS.sub(MARKER_REPLACED, " ".join(str(text).replace("@", "").split()))
    return said if len(said) <= CELL_LIMIT else said[:CELL_LIMIT - 1] + "…"


def _cell(text) -> str:
    return clean(text).replace("\\", "\\\\").replace("|", "\\|") or "—"


def _many(n: int) -> str:
    return f"{n} scenario" if n == 1 else f"{n} scenarios"


# -- the result -------------------------------------------------------------

def _load(path: str, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except (OSError, ValueError, RecursionError) as error:
        raise Unread(f"{what} could not be read: {error}") from error


def declared_people(path: str) -> set:
    """The keys of the people the product's file declares."""
    what = "the file that names the people"
    try:
        return {person["key"] for person in _load(path, what)["people"]}
    except (OSError, KeyError, TypeError) as error:
        raise Unread(f"{what} could not be read: {error!r}") from error


def read_scenarios(path: str, people: set) -> list:
    """The agent's scenarios, every one of them to the contract, or `Unread`."""
    what = "the result file"
    found = _load(path, what)
    scenarios = found.get("scenarios") if isinstance(found, dict) else None
    if not isinstance(scenarios, list):
        raise Unread(f"{what} could not be read: it holds no list of scenarios")
    for n, one in enumerate(scenarios, 1):
        if not (isinstance(one, dict) and isinstance(one.get("name"), str)
                and one["name"].strip() and isinstance(one.get("seen", ""), str)
                and isinstance(one.get("at_once"), bool)
                and isinstance(one.get("people"), list)
                and all(isinstance(key, str) for key in one["people"])):
            raise Unread(f"{what} could not be read: scenario {n} is not in the agreed form")
        for key in one["people"]:
            if key not in people:
                raise Unread(f"scenario {n} names {clean(key)}, who is not one of the "
                             "product's declared people")
        if one["at_once"] and len(set(one["people"])) < 2:
            raise Unread(f"scenario {n} is marked as played at once and names fewer than "
                         "two people")
        if one.get("result") not in (PASSED, FAILED, NOT_RUN):
            raise Unread(f"scenario {n} has the result {clean(one.get('result'))}, which is "
                         "not one of the agreed results")
    if not scenarios:
        raise Unread(f"{what} names no scenario")
    return scenarios


def work_out(result_path: str, people_path: str, given: str = "") -> tuple:
    """`(result, scenarios, reason)`. `given` is the caller's own reason, and is
    used only when nothing could be run."""
    scenarios, why = [], ""
    try:
        people = declared_people(people_path)
        scenarios = read_scenarios(result_path, people)
    except FileNotFoundError:
        why = "" if given else "the run left no result file"
    except Unread as error:
        why = str(error)
    results = [one["result"] for one in scenarios]
    if FAILED in results:
        return FAILED, scenarios, ""
    if PASSED in results:
        return PASSED, scenarios, ""
    if scenarios:
        why = "" if given else "every scenario was left unplayed"
    return COULD_NOT_RUN, scenarios, " — ".join(part for part in (why, given) if part)


# -- the record -------------------------------------------------------------

def compose(fields: dict, result: str, scenarios: list, reason: str) -> str:
    """The whole record. Its first line is the one `parse` reads."""
    count = {r: sum(one["result"] == r for one in scenarios)
             for r in (PASSED, FAILED, NOT_RUN)}
    values = {**fields, "result": result, "scenarios": len(scenarios), **count}
    line = MARK + "".join(f" {name}={values[name]}" for name in SHAPES)
    if result == COULD_NOT_RUN:
        said = f"No scenario was played: {clean(reason).rstrip('.')}."
    else:
        said = f"{count[PASSED]} of {_many(len(scenarios))} passed"
        said += f", {count[FAILED]} failed" if count[FAILED] else ""
        said += f", and {count[NOT_RUN]} not run." if count[NOT_RUN] else "."
    parts = [line, said]
    if scenarios:
        shown = scenarios
        if len(shown) > SHOWN:  # failures are shown first
            shown = sorted(shown, key=lambda one: one["result"] != FAILED)[:SHOWN]
        parts.append("\n".join([TABLE_HEAD] + ["| " + " | ".join((
            _cell(one["name"]), _cell(", ".join(one["people"])),
            "yes" if one["at_once"] else "no", one["result"],
            _cell(one.get("seen", "")))) + " |" for one in shown]))
        if len(scenarios) > SHOWN:
            parts.append(f"{len(scenarios) - SHOWN} more scenarios are counted above and "
                         "not shown.")
    return "\n\n".join([*parts, CLOSING])


def parse(body) -> dict | None:
    """The record a comment opens with, or None."""
    line = str(body or "").split("\n", 1)[0].rstrip()
    found = LINE.fullmatch(line)
    if found is None:
        return None
    record = {name: found.group(name.replace("-", "_")) for name in SHAPES}
    return {"line": line, **record, **{name: int(record[name]) for name in NUMBERS}}


# -- write ------------------------------------------------------------------

def _tried(what: str, post) -> bool:
    """`post()` until it says it landed, at most `TRIES` times."""
    for attempt in range(1, TRIES + 1):
        try:
            return post()
        except Exception as error:  # noqa: BLE001 — any failed post is tried again
            print(f"scenario-record: {what} attempt {attempt} failed: {error}",
                  file=sys.stderr)
        if attempt < TRIES:
            time.sleep(attempt * 10)
    return False


def post_on_card(card: str, body: str) -> bool:
    """False when the card is full, which trying again cannot help."""
    return linear_ops.cmd_comment(card, body) is None


def post_on_pull_request(number: str, repo: str, body: str) -> bool:
    done = subprocess.run(  # nosec B603 B607 — fixed argv, no shell
        ["gh", "pr", "comment", number, "--repo", repo, "--body", body],
        capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "").strip()[:300])
    return True


def write(args) -> int:
    full = repo_map()[args.repo]
    fields = {"card": args.card, "repo": args.repo, "pr": args.pr, "head": args.head,
              "content": args.content or "none", "event": args.event, "run": args.run_url}
    body = compose(fields, *work_out(args.result, args.people, args.reason.strip()))
    line = body.split("\n", 1)[0]

    on_the_card = _tried(f"{args.card} comment", lambda: post_on_card(args.card, body))
    if not _tried(f"pull request #{args.pr} comment", lambda: post_on_pull_request(
            args.pr, full, line if args.private else body)):
        print(f"::warning::scenario-record: pull request #{args.pr} never took its copy")
    print(line)
    if not on_the_card:
        print(f"::error::scenario-record: {args.card} never took the record")
        return 1
    return 0


# -- read -------------------------------------------------------------------

def _me() -> str:
    me = linear_ops.viewer_id()
    if not me:
        raise Unread("Linear did not say which account this is, so no comment can be "
                     "told to be the pipeline's own")
    return me


def _records(comments, me: str) -> list:
    """The pipeline's own records among `comments`, oldest first, each with
    its comment's `created_at`."""
    found = []
    for comment in comments:
        record = parse(comment.get("body"))
        if record and (comment.get("user") or {}).get("id") == me:
            found.append({**record, "created_at": comment.get("createdAt") or ""})
    return sorted(found, key=lambda record: _instant(record["created_at"]))


def _instant(text: str) -> datetime:
    at = datetime.fromisoformat(text)
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def card_records(card: str) -> list:
    """Every record on `card`. Linear's own answer, never the read door's
    copy: the record may be seconds old. A card Linear does not return, or a
    thread it did not give whole, is unread."""
    nodes = door_reads.linear_cards([card], comments="all")
    if not nodes:
        raise Unread(f"Linear returned no card {card}")
    thread = nodes[0].get("comments")
    if thread is None or linear_ops.window_is_partial(thread):
        raise Unread(f"the comments on {card} did not come back whole")
    return _records(linear_ops.window_nodes(thread), _me())


def standing(record: dict | None, head: str, content: str) -> str:
    if record is None:
        return NONE
    if not head and not content:
        return UNASKED
    same = record["head"] == head or (content != "none" and record["content"] == content)
    return CURRENT if same else EARLIER


def read(args) -> int:
    found = [record for record in card_records(args.card)
             if not args.pr or record["pr"] == int(args.pr)]
    newest = found[-1] if found else None
    stands = standing(newest, args.head, args.content)
    if args.json:
        print(json.dumps({"line": newest and newest["line"], "standing": stands,
                          "record": newest}, ensure_ascii=False))
        return 0
    if newest:
        print(newest["line"])
    print(f"standing={stands}")
    return 0


def find(args) -> int:
    import shadow_replay  # noqa: PLC0415 — only this read needs it

    label = f"repo:{args.repo}"
    # The one listed read of comments by their text and their card's label.
    comments = [c for c in shadow_replay.linear_critic_comments("", label, holding=MARK)
                if label in {one.get("name") for one in
                             (((c.get("issue") or {}).get("labels") or {}).get("nodes") or [])}]
    found = [record for record in _records(comments, _me())
             if record["repo"] == args.repo and _instant(record["created_at"]) >= args.since]
    if args.json:
        print(json.dumps(found, ensure_ascii=False))
        return 0
    for record in found:
        print(record["line"])
    return 0


# -- the command line -------------------------------------------------------

def _shaped(name: str, *, optional: bool = False):
    def check(value: str) -> str:
        if not (optional and not value) and not re.fullmatch(SHAPES[name], value):
            raise argparse.ArgumentTypeError(f"{value!r} is not a {name}")
        return value
    return check


def _slug(value: str) -> str:
    if value not in repo_map():
        raise argparse.ArgumentTypeError(f"{value!r} is not a key of config/repo-map.json")
    return value


def _since(value: str) -> datetime:
    try:
        return _instant(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{value!r} is not an ISO time") from error


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    w = commands.add_parser("write")
    w.add_argument("--card", required=True, type=_shaped("card"))
    w.add_argument("--repo", required=True, type=_slug)
    w.add_argument("--pr", required=True, type=_shaped("pr"))
    w.add_argument("--head", required=True, type=_shaped("head"))
    w.add_argument("--content", default="", type=_shaped("content", optional=True))
    w.add_argument("--event", required=True, type=_shaped("event"))
    w.add_argument("--run-url", required=True, type=_shaped("run"))
    w.add_argument("--people", required=True)
    w.add_argument("--result", required=True)
    w.add_argument("--reason", default="")
    w.add_argument("--private", action="store_true")
    r = commands.add_parser("read")
    r.add_argument("card", type=_shaped("card"))
    r.add_argument("--pr", default="", type=_shaped("pr", optional=True))
    r.add_argument("--head", default="", type=_shaped("head", optional=True))
    r.add_argument("--content", default="", type=_shaped("content", optional=True))
    r.add_argument("--json", action="store_true")
    f = commands.add_parser("find")
    f.add_argument("--repo", required=True, type=_slug)
    f.add_argument("--since", required=True, type=_since)
    f.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "write":
        return write(args)
    try:
        return read(args) if args.command == "read" else find(args)
    except Exception as error:  # noqa: BLE001 — unread is said, and is never `none`
        print(f"scenario-record: could not read: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
