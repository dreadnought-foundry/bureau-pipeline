#!/usr/bin/env python3
"""Post a production publish to the product's Slack channel (DRE-11823).

WHY
---
The owner's ruling of 2026-12-21 (`slack-dreadnought-workspace-channels-per-
product` in the Program Manager's decision log): every release is posted in
the company's own Slack, in a channel named for the product. The shared
release train gives every product that post; a caller opts in.

WHAT IT READS
-------------
Three facts, each with one owner:

* **What kind of release** — the surface's optional `kind` in the caller's
  `release.json` (`KINDS`, `release_train.SCHEMA`): a phone app, a web
  release, a `package` other products install or a `template` they start from
  (DRE-12618). A surface that declares none is never posted. The kind picks
  the webhook (`WEBHOOK_SECRETS`), secrets the caller's stub passes and the
  `Post the release to Slack` step alone sees.
* **Update or build, and the runtime** — a `mobile` surface's script may
  leave `<runner temp>/release-artifacts/<surface>/published.json`, holding
  `{"publish": "update" | "build", "runtime_version": "<text>"}`, beside the
  run log the train already keeps (DRE-6574). Read, never required: with no
  file, one that does not parse or any other `publish`, the post calls it a
  `phone release` and claims neither.
* **That it published, and what changed** — the train's after-release hook
  (`release_train._cmd_release`) writes `<runner temp>/release-published/
  <surface>.json` only once the tag is cut and verified, for a surface that
  declares `kind`: product, surface, kind, tag, publish time, the What's-new
  items `whats_new_release.write` collected and whether that worked. This
  script never walks git itself, so the post and the release notes always list
  the same changes. No hand-off file means the surface did not publish in this
  run, and there is no post.

THE SUMMARY LINE (DRE-12132)
----------------------------
The second line of every post is one plain `Summary:` line, built only from
the facts above; no model writes it. The one exception is a surface whose
script wrote its own (DRE-12618): `<runner temp>/release-artifacts/<surface>/
summary.md`, plain text, a few lines. The after-release hook reads that file
once, puts it on the tag's GitHub release page and carries it here in the
hand-off with the page's address, so the two always show the same text. The
post shows it in place of the built line and the list of changes, cut at
`MOST_SUMMARY` characters with a link to the page. An empty list never reads as "nothing
changed": the hand-off is the same for a product's first release, for changes
skipped over their What's new line, and for work behind the scenes. The run
log says which.

THE VERSION AND THE BUILD (DRE-15392)
-------------------------------------
A surface's script may leave `<runner temp>/release-artifacts/<surface>/
numbers.json`, `{"version": "1.5", "build": 12}`. The after-release hook reads
it once (`read_numbers`), adds the first eight characters of the released
commit (`full_line`), and shows the line in two places: on top of the tag's
GitHub release page and in the first line of the post. The script's file is
only read. Nothing here raises or picks a version, and the tag's own number
never stands in for a part the file does not give. With no file, or one that
gives neither, the page and the post are what they were before.

WHAT IT NEVER DOES
------------------
It never fails or holds a release. No hand-off, no secret, an address that is
not a Slack incoming webhook, a refused, failed or timed-out post (10 seconds)
— each is one plain log line and exit 0. It never prints the address: the
real one lives only in the caller's repository secret. A failed post prints
the error's type. Slack's own refusal is the one thing quoted, with the
address, every part of its path and Slack's hooks host removed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

#: Opens every line this script prints.
TAG = "release-slack"

#: The kinds a surface may declare, and the secret each one posts with.
WEBHOOK_SECRETS = {"mobile": "SLACK_RELEASES_MOBILE_WEBHOOK",
                   "web": "SLACK_RELEASES_WEB_WEBHOOK",
                   "package": "SLACK_RELEASES_PACKAGE_WEBHOOK",
                   "template": "SLACK_RELEASES_TEMPLATE_WEBHOOK"}
KINDS = tuple(WEBHOOK_SECRETS)
#: The kinds, as a refusal and the schema's page name them.
KINDS_SAID = (", ".join(f"`{kind}`" for kind in KINDS[:-1])
              + f" or `{KINDS[-1]}`")
#: The kinds other products install: nobody uses these as an app.
INSTALLED_KINDS = ("package", "template")

#: Where the after-release hook leaves what the surface published, under the
#: runner's temp folder: `<dir>/<surface>.json`.
HANDOFF_DIR = "release-published"
#: Where a `mobile` surface's script may leave its report, beside its run log
#: (DRE-6574): `<dir>/<surface>/published.json`.
REPORT_DIR = "release-artifacts"
REPORT_NAME = "published.json"
#: Where any surface's script may leave its own summary, beside that report
#: (DRE-12618): `<dir>/<surface>/summary.md`.
SUMMARY_NAME = "summary.md"
#: Where any surface's script may leave its version and build, beside them
#: (DRE-15392): `<dir>/<surface>/numbers.json`.
NUMBERS_NAME = "numbers.json"
#: The most characters read of each: two numbers need a few dozen, and GitHub
#: takes no release page longer than 125,000.
MOST_NUMBERS = 4_000
MOST_SUMMARY_FILE = 125_000
#: A version people see: two or three numbers with dots between them.
_VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,2}")
#: No build is this high; a longer number is no build.
MOST_BUILD = 10 ** 9
#: A whole commit, the only thing a hex is cut from.
_COMMIT = re.compile(r"[0-9a-f]{40}")

#: The only addresses a post is sent to.
SLACK_HOOKS = "https://hooks.slack.com/"
#: How long a post may take, in seconds, before it is given up.
TIMEOUT_SECONDS = 10
#: The most characters of Slack's refusal body a log line quotes.
MOST_REASON = 200
#: The most What's-new titles a post lists before `and N more`.
MOST_ITEMS = 10
#: The most characters of one title, and of any other single fact, a post
#: shows before it is cut, counted before Slack's escaping.
MOST_TITLE = 600
MOST_FACT = 200
#: The longest a post can be, escaping included: Slack cuts a longer one
#: itself, link and all. The limits above keep every post under it.
MOST_POST = 40_000
#: The most characters of a script's own summary a post shows before it is cut
#: with a link to the release page, counted before Slack's escaping.
MOST_SUMMARY = 1500
#: The longest word the cut drops whole; a longer one is cut through.
LONGEST_WORD = 80

#: What a build's report makes the post, and the line only a build gets: the
#: release cannot see when Apple finishes with it.
PHONE_BUILD = "phone build"
ON_ITS_WAY = "On its way to TestFlight"

PACIFIC = ZoneInfo("America/Los_Angeles")


def handoff_path(runner_temp, surface: str) -> Path:
    """The hand-off file the train's after-release hook writes."""
    return Path(runner_temp) / HANDOFF_DIR / f"{surface}.json"


def report_path(runner_temp, surface: str) -> Path:
    """The optional report a `mobile` surface's script leaves."""
    return Path(runner_temp) / REPORT_DIR / surface / REPORT_NAME


def summary_path(runner_temp, surface: str) -> Path:
    """The optional summary a surface's script leaves."""
    return Path(runner_temp) / REPORT_DIR / surface / SUMMARY_NAME


def _left(path: Path, most: int) -> tuple:
    """`(text, why)` of a file a surface's script left: `(None, "")` when there
    is none. Only an ordinary file, and never more than `most` characters of
    it: a pipe would hold the read until the job's own time limit, and the
    release is already out when this runs."""
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            return None, "not an ordinary file"
        with path.open(encoding="utf-8") as left:
            text = left.read(most + 1)
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError) as err:
        return None, f"unreadable ({type(err).__name__})"
    if len(text) > most:
        return None, f"longer than {most:,} characters"
    return text, ""


def read_summary(path: Path) -> tuple:
    """`(text, why)`: the script's summary, trimmed; `(None, "")` when it left
    none, and `None` with the reason when the file has nothing to show."""
    text, why = _left(path, MOST_SUMMARY_FILE)
    if text is None:
        return None, why
    text = text.strip()
    return (text, "") if text else (None, "empty")


def numbers_path(runner_temp, surface: str) -> Path:
    """The optional version and build a surface's script leaves."""
    return Path(runner_temp) / REPORT_DIR / surface / NUMBERS_NAME


def read_numbers(path: Path) -> tuple:
    """`(numbers, why)` (DRE-15392): the `version` and the `build` the script
    left, each only when it can be read, and what was wrong with the rest.
    `({}, "")` when it left no file. Nothing here changes or guesses either."""
    text, why = _left(path, MOST_NUMBERS)
    if text is None:
        return {}, why
    try:
        left = json.loads(text)
    except (ValueError, RecursionError) as err:
        return {}, f"unreadable ({type(err).__name__})"
    if not isinstance(left, dict):
        return {}, "not an object with a version and a build"
    numbers, wrong = {}, []
    version, build = left.get("version"), left.get("build")
    if isinstance(version, str) and _VERSION.fullmatch(version):
        numbers["version"] = version
    else:
        wrong.append("no readable version")
    # `True` is a whole number to Python, and never a build.
    if type(build) is int and 0 <= build < MOST_BUILD:
        numbers["build"] = build
    else:
        wrong.append("no readable build")
    return numbers, " and ".join(wrong)


def full_line(numbers: dict, sha) -> str:
    """`1.4 (build 12 · 0a1b2c3d)`, in the forms of `standards/
    release-stage.md`, "Version and build numbers": a part that is not known is
    left out and the others stay. The hex is the released commit's."""
    version = numbers.get("version")
    known = [f"build {numbers['build']}"] if "build" in numbers else []
    if _COMMIT.fullmatch(str(sha or "")):
        known.append(str(sha)[:8])
    rest = " · ".join(known)
    if not version:
        return rest
    return f"{version} ({rest})" if rest else version


def read_report(path: Path) -> tuple:
    """`(report, why)`: the report when its `publish` is `update` or `build`,
    else `None` and why — `missing` or `unreadable`."""
    if not path.is_file():
        return None, "missing"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "unreadable"
    if not isinstance(report, dict) or report.get("publish") not in ("update",
                                                                     "build"):
        return None, "unreadable"
    return report, ""


def _escape(text) -> str:
    """Slack's three control characters, so a title can never make a link or
    a mention."""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _cut(text, most: int) -> str:
    """`text` escaped, and cut at `most` characters first, so the cut never
    falls inside an escaped character."""
    text = str(text)
    return _escape(text if len(text) <= most else f"{text[:most].rstrip()}…")


def _fact(value) -> str:
    return _cut(value, MOST_FACT)


def _when(shipped) -> str:
    """The publish time on the Pacific clock, labeled `PT`."""
    try:
        moment = datetime.fromisoformat(str(shipped)).astimezone(PACIFIC)
    except (TypeError, ValueError):
        return f"{_fact(shipped or 'not reported')} PT"
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return (f"{moment:%b} {moment.day}, {moment.year}, "
            f"{hour}:{moment:%M} {half} PT")


def what_it_was(kind: str, report) -> tuple:
    """`(name, runtime line or None)` for the post's first line."""
    if kind == "web" or kind in INSTALLED_KINDS:
        return f"{kind} release", None
    if report is None:
        return "phone release", None
    if report["publish"] == "build":
        return PHONE_BUILD, None
    runtime = report.get("runtime_version")
    if isinstance(runtime, str) and runtime.strip():
        return "phone update", (f"Reaches installed builds on runtime "
                                f"{_fact(runtime.strip())}")
    return "phone update", "Runtime version: not reported by the release"


def written_summary(text: str, page) -> list:
    """The script's own summary as the post's lines (DRE-12618): escaped, and
    cut at `MOST_SUMMARY` with a link to the page — at the word before it,
    unless that word is long enough to lose a real part of the summary."""
    if len(text) <= MOST_SUMMARY:
        return ["Summary:", _escape(text)]
    cut = text[:MOST_SUMMARY]
    if not text[MOST_SUMMARY].isspace():
        whole_words = cut.rsplit(None, 1)[0]
        if len(cut) - len(whole_words) <= LONGEST_WORD:
            cut = whole_words
    lines = ["Summary:", f"{_escape(cut.rstrip())}…"]
    if page:
        lines.append(f"Full summary: <{_escape(page)}>")
    return lines


def summary(titles: list, collected: bool, kind=None) -> str:
    """The post's one-line summary when the script wrote none. It counts
    every title, not only the ones the post lists, and never says that
    nothing changed."""
    if not collected:
        return "Summary: not available for this release. See the run log."
    if not titles and kind in INSTALLED_KINDS:
        return "Summary: none came with this release."
    if not titles:
        return ("Summary: this release lists no changes for people using the "
                "app. The run log says why.")
    changes = "1 change" if len(titles) == 1 else f"{len(titles)} changes"
    return (f"Summary: {changes} people will see, starting with: "
            f"{_cut(titles[0], MOST_TITLE)}")


def message(handoff: dict, report) -> str:
    """The post's text, one fact per line."""
    name, runtime = what_it_was(handoff.get("kind"), report)
    items = handoff.get("items")
    titles = [item["title"] for item in (items if isinstance(items, list) else [])
              if isinstance(item, dict) and isinstance(item.get("title"), str)
              and item["title"].strip()]
    collected = handoff.get("collected") is True
    written = handoff.get("summary")
    written = written if isinstance(written, str) and written.strip() else None
    line = handoff.get("line")
    line = f" {_fact(line.strip())}" if isinstance(line, str) and line.strip() else ""
    lines = [f"{_fact(handoff.get('product'))} {_fact(handoff.get('surface'))}"
             f"{line} — {name}"]
    lines += (written_summary(written, handoff.get("page")) if written else
              [summary(titles, collected, handoff.get("kind"))])
    if name == PHONE_BUILD:
        lines.append(ON_ITS_WAY)
    lines += [f"Tag: {_fact(handoff.get('tag'))}",
              f"Published: {_when(handoff.get('shipped'))}"]
    if runtime:
        lines.append(runtime)
    if not collected:
        lines.append("What's new: not collected for this release — see the run log")
    elif titles and not written:
        lines.append("What changed:")
        lines.extend(f"• {_cut(title, MOST_TITLE)}" for title in titles[:MOST_ITEMS])
        if len(titles) > MOST_ITEMS:
            lines.append(f"and {len(titles) - MOST_ITEMS} more")
    elif not written:
        lines.append("No What's new lines in this release")
    return "\n".join(lines)


class Refused(RuntimeError):
    """Slack answered and said no. The one error whose words are printed."""


def post(address: str, text: str) -> None:
    """One POST to the incoming webhook; raises whatever urllib raises, except
    a refusal, raised as `Refused`, `HTTP <status>: <Slack's reason>` — the
    webhook says why in its body (`channel_is_archived`, `invalid_token`),
    and the status alone does not (tests/test_linear_error_body.py)."""
    request = urllib.request.Request(
        address, data=json.dumps({"text": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:
            answer.read()
    except urllib.error.HTTPError as err:
        try:
            body = err.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 — the status still says something
            body = ""
        # The address is hidden first, then the reason is cut to length.
        said = _scrub(" ".join(body.split()), address)
        reason = said[:MOST_REASON] or "no reason given"
        raise Refused(f"HTTP {err.code}: {reason}") from None


def _scrub(said: str, address: str) -> str:
    """`said` with each part of the address's path, and Slack's hooks host,
    hidden, whatever their case. That hides the whole address too."""
    path = address.removeprefix(SLACK_HOOKS).removeprefix("services/")
    for part in sorted(re.findall(r"\w+", path), key=len, reverse=True):
        said = re.sub(re.escape(part), "<hidden>", said, flags=re.I)
    return re.sub(r"hooks\.slack\.com", "<slack>", said, flags=re.I)


def run(surface: str, environ, out=print) -> None:
    """Read, decide, post at most once. Every way out is one plain line."""
    temp = environ.get("RUNNER_TEMP") or ""
    if not temp:
        out(f"{TAG}: no runner temp folder to read the hand-off from — no post")
        return
    path = handoff_path(temp, surface)
    if not path.is_file():
        out(f"{TAG}: {surface} published nothing in this run — no post")
        return
    try:
        handoff = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        out(f"{TAG}: {surface}'s hand-off could not be read ({type(err).__name__})"
            f" — no post")
        return
    kind = handoff.get("kind") if isinstance(handoff, dict) else None
    if kind not in KINDS:
        out(f"{TAG}: {surface}'s hand-off names no kind of {KINDS_SAID} — "
            f"no post")
        return
    secret = WEBHOOK_SECRETS[kind]
    address = (environ.get(secret) or "").strip()
    if not address:
        out(f"{TAG}: no {secret} passed — {surface} is not posted")
        return
    if not address.startswith(SLACK_HOOKS):
        out(f"{TAG}: refused {secret}: it is not a Slack incoming-webhook "
            f"address — {surface} is not posted")
        return
    report = None
    if kind == "mobile":
        report, why = read_report(report_path(temp, surface))
        if report is None:
            out(f"{TAG}: {surface}'s {REPORT_NAME} report is {why} — posted as a "
                f"phone release")
    try:
        post(address, message(handoff, report))
    except Refused as err:
        out(f"{TAG}: {surface} {handoff.get('tag')} not posted: {err}")
        return
    except Exception as err:  # noqa: BLE001 — a post never fails a release
        # The type and nothing else: only Slack's own refusal is quoted.
        out(f"{TAG}: {surface} {handoff.get('tag')} not posted: "
            f"{type(err).__name__}")
        return
    out(f"{TAG}: posted {surface} {handoff.get('tag')} to the {kind} releases "
        f"channel")


def main(argv=None, *, environ=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--surface", required=True)
    args = parser.parse_args(argv)
    environ = os.environ if environ is None else environ
    try:
        run(args.surface, environ)
    except Exception as err:  # noqa: BLE001 — never a red release
        print(f"{TAG}: {args.surface} not posted: {type(err).__name__}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
