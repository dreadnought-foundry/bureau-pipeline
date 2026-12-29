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
  run, and there is no such post.

A FAILED RELEASE (DRE-14455)
----------------------------
A release that failed is one plain line in the same channel. The train leaves
`<runner temp>/release-failed/<surface>.json` once a surface's script has run
and failed, or ended well without a good version tag
(`release_train.hand_off_failure`): product, surface, kind, the commit, the
last finished release, the run's link and whether automatic releases have now
stopped. Why it failed is only ever the script's own word: it may leave
`<runner temp>/release-artifacts/<surface>/failure.json`, holding `{"cause":
"<one line>", "version": "<text, optional>"}`. Any other file, or none, is a
cause that isn't known yet, and nothing of the file or the log is shown. The
line never says what state the surface is in: the train does not know, and
only the script's cause may say it.

A cause or a version that looks like it holds a key, an account number or an
email address is held back (`may_be_private`, DRE-14581): the line says the
cause isn't known yet, and the log says only that it was held back.

A release that was cut off while its script was running gets a line that says
so (DRE-14581). The train leaves the same hand-off, with `started`, just before
it runs the script and takes it away once the script has ended, so finding it
here means that nobody knows how far the release got.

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
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import secret_shapes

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
#: Where the train leaves what it knows of a release that failed, under the
#: runner's temp folder (DRE-14455): `<dir>/<surface>.json`.
FAILED_DIR = "release-failed"
#: Where any surface's script may leave why it failed, beside its summary:
#: `<REPORT_DIR>/<surface>/failure.json`.
FAILURE_NAME = "failure.json"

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
#: The most characters of a script's own cause a failed release's line shows.
MOST_CAUSE = 200
#: The longest cause or version the check for private things reads at all.
LONGEST_CHECKED = 5_000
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

#: What a failed release's line says with no cause from the script, and what
#: ends it once the train's own stop (DRE-11343) holds the surface.
CAUSE_UNKNOWN = "The cause isn't known yet."
RELEASES_STOPPED = ("Automatic releases of this part have stopped until "
                    "someone starts one by hand.")

PACIFIC = ZoneInfo("America/Los_Angeles")

#: A date or a time of day, taken out before the digits are counted, so that
#: "2026-12-29 18:02:30" is no account number.
_DATE_OR_TIME = re.compile(
    r"(?<!\d)(?:\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
    r"|(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)(?!\d)")

#: What a cause must not hold, beside the shared key shapes
#: (`secret_shapes.SHAPES`). Wide on purpose: a cause held back by mistake
#: costs one reading of the run's log, and one let through is in Slack.
_PRIVATE = (
    # An account, card or phone number: nine digits or more, in one piece or
    # in groups with one space, dot or dash between them.
    re.compile(r"\d(?:[\s._\u2010-\u2015\u2212-]?\d){8,}"),
    # A cloud resource's name, which holds the account's number.
    re.compile(r"\barn:", re.I),
    # An email address, and an address with a sign-in in it.
    re.compile(r"\S@[^\s@]+\.[^\W\d_]{2,}"),
    re.compile(r"://[^\s/]*@"),
    # A Slack webhook's address is itself the key.
    re.compile(r"hooks\.slack\.com", re.I),
    # A value named as a secret: `password=…`, `"token": "…"`.
    re.compile(r"(?:pass(?:word|wd|phrase)|secret|token|credentials?"
               r"|authorization|key)[\"']?\s*[:=]\s*\S", re.I),
    # A key of a shape nobody listed: a long run of letters and digits, or a
    # longer alphabet's with small and capital letters and a digit in it.
    re.compile(r"(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9]{20,}"),
    re.compile(r"(?=[\w+/=-]*[a-z])(?=[\w+/=-]*[A-Z])(?=[\w+/=-]*\d)"
               r"[\w+/=-]{20,}"),
)


def handoff_path(runner_temp, surface: str) -> Path:
    """The hand-off file the train's after-release hook writes."""
    return Path(runner_temp) / HANDOFF_DIR / f"{surface}.json"


def report_path(runner_temp, surface: str) -> Path:
    """The optional report a `mobile` surface's script leaves."""
    return Path(runner_temp) / REPORT_DIR / surface / REPORT_NAME


def summary_path(runner_temp, surface: str) -> Path:
    """The optional summary a surface's script leaves."""
    return Path(runner_temp) / REPORT_DIR / surface / SUMMARY_NAME


def failed_path(runner_temp, surface: str) -> Path:
    """The hand-off the train writes for a release that failed."""
    return Path(runner_temp) / FAILED_DIR / f"{surface}.json"


def failure_path(runner_temp, surface: str) -> Path:
    """The optional cause a surface's script leaves when it fails."""
    return Path(runner_temp) / REPORT_DIR / surface / FAILURE_NAME


def _one_line(value) -> str:
    """`value` trimmed when it is one line of plain text, else nothing: a line
    break or a control character is how log text would come in."""
    text = value.strip() if isinstance(value, str) else ""
    plain = all(unicodedata.category(c)[0] != "C"
                and unicodedata.category(c) not in ("Zl", "Zp") for c in text)
    return text if plain else ""


def may_be_private(text: str) -> bool:
    """Whether `text` looks like it holds a key, an account number or an email
    address (DRE-14581). A person's or a customer's name has no shape: keeping
    those out stays with whoever writes the script. A text far too long for a
    cause is not searched: it is some command's output, and is held back."""
    if len(text) > LONGEST_CHECKED:
        return True
    plain = unicodedata.normalize("NFKC", text)
    counted = _DATE_OR_TIME.sub(" | ", plain)
    digits, *others = _PRIVATE
    return (bool(digits.search(counted))
            or any(shape.search(plain) for shape in others)
            or any(shape.search(plain) for shape in secret_shapes.SHAPES.values()))


def read_failure(path: Path) -> tuple:
    """`(cause, version, why)`: the script's own words, each empty when it
    gave none; `why` says what is wrong with a file that names no cause, and
    never quotes it."""
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "", "", ""
    except (OSError, ValueError, RecursionError) as err:
        return "", "", f"unreadable ({type(err).__name__})"
    if not isinstance(said, dict):
        return "", "", "not an object"
    cause = _one_line(said.get("cause"))
    return (cause, _one_line(said.get("version")),
            "" if cause else "without a `cause` of one plain line")


def read_summary(path: Path) -> tuple:
    """`(text, why)`: the script's summary, trimmed; `(None, "")` when it left
    none, and `None` with the reason when the file has nothing to show."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError) as err:
        return None, f"unreadable ({type(err).__name__})"
    return (text, "") if text else (None, "empty")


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
    lines = [f"{_fact(handoff.get('product'))} {_fact(handoff.get('surface'))}"
             f" — {name}"]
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


def failure_message(handoff: dict, cause: str = "", version: str = "") -> str:
    """A failed release's one line (DRE-14455). It names the commit that was
    tried, and the version only when the script wrote it; what state the
    surface is in is never said here."""
    part = f"{_fact(handoff.get('product'))} {_fact(handoff.get('surface'))}"
    if handoff.get("started") is True:
        said = [f"{part}: the release was cut off at commit "
                f"{_fact(handoff.get('commit'))}, so it isn't known how far it "
                f"got."]
    elif handoff.get("ran") is True:
        said = [f"{part}: the release ran, but its version tag is missing or "
                f"wrong, so it may be live."]
    else:
        tried = f" (version {_fact(version)})" if version else ""
        said = [f"{part}: release failed at commit "
                f"{_fact(handoff.get('commit'))}{tried}."]
        if cause:
            shown = _cut(cause, MOST_CAUSE)
            said.append(f"Cause: {shown}"
                        f"{'' if shown.endswith(('.', '!', '?', '…')) else '.'}")
        else:
            said.append(CAUSE_UNKNOWN)
    said.append(f"Last finished release: "
                f"{_fact(handoff.get('last') or 'none yet')}.")
    link = f"Run: <{_escape(handoff.get('run'))}>" if handoff.get("run") else ""
    if handoff.get("stopped") is True:
        said += [f"{link}."] if link else []
        said.append(RELEASES_STOPPED)
    elif link:
        said.append(link)
    return " ".join(said)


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
    failed = False
    if not path.is_file():
        path = failed_path(temp, surface)
        failed = path.is_file()
        if not failed:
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
    if failed and handoff.get("started") is True:
        # Whatever the script wrote was for another ending than this one.
        what = "cut-off release"
        text = failure_message(handoff)
    elif failed:
        what = "failed release"
        cause, version, why = read_failure(failure_path(temp, surface))
        if may_be_private(cause):
            cause, why = "", ("held back: its cause may hold a key, an account "
                              "number or an email address")
        if may_be_private(version):
            version = ""
            out(f"{TAG}: {surface}'s version was held back: it may hold a key, "
                f"an account number or an email address")
        if why:
            out(f"{TAG}: {surface}'s {FAILURE_NAME} is {why} — posted without "
                f"a cause")
        text = failure_message(handoff, cause, version)
    else:
        what = handoff.get("tag")
        if kind == "mobile":
            report, why = read_report(report_path(temp, surface))
            if report is None:
                out(f"{TAG}: {surface}'s {REPORT_NAME} report is {why} — posted "
                    f"as a phone release")
        text = message(handoff, report)
    try:
        post(address, text)
    except Refused as err:
        out(f"{TAG}: {surface} {what} not posted: {err}")
        return
    except Exception as err:  # noqa: BLE001 — a post never fails a release
        # The type and nothing else: only Slack's own refusal is quoted.
        out(f"{TAG}: {surface} {what} not posted: {type(err).__name__}")
        return
    out(f"{TAG}: posted {surface} {what} to the {kind} releases channel")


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
