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

* **Phone or web** — the surface's optional `kind` in the caller's
  `release.json` (`mobile` or `web`, `release_train.SCHEMA`). A surface that
  declares none is never posted. The kind picks the webhook:
  `SLACK_RELEASES_MOBILE_WEBHOOK` or `SLACK_RELEASES_WEB_WEBHOOK`, secrets the
  caller's stub passes and the `Post the release to Slack` step alone sees.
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
the facts above; no model writes it. An empty list never reads as "nothing
changed": the hand-off is the same for a product's first release, for changes
skipped over their What's new line, and for work behind the scenes. The run
log says which.

WHAT IT NEVER DOES
------------------
It never fails or holds a release. No hand-off, no secret, an address that is
not a Slack incoming webhook, a refused, failed or timed-out post (10 seconds)
— each is one plain log line and exit 0. It never prints the address: the
real one lives only in the caller's repository secret, and every message this
script prints is scrubbed of it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

#: Opens every line this script prints.
TAG = "release-slack"

#: The kinds a surface may declare, and the secret each one posts with.
KINDS = ("mobile", "web")
WEBHOOK_SECRETS = {"mobile": "SLACK_RELEASES_MOBILE_WEBHOOK",
                   "web": "SLACK_RELEASES_WEB_WEBHOOK"}

#: Where the after-release hook leaves what the surface published, under the
#: runner's temp folder: `<dir>/<surface>.json`.
HANDOFF_DIR = "release-published"
#: Where a `mobile` surface's script may leave its report, beside its run log
#: (DRE-6574): `<dir>/<surface>/published.json`.
REPORT_DIR = "release-artifacts"
REPORT_NAME = "published.json"

#: The only addresses a post is sent to.
SLACK_HOOKS = "https://hooks.slack.com/"
#: How long a post may take, in seconds, before it is given up.
TIMEOUT_SECONDS = 10
#: The most characters of Slack's refusal body a log line quotes.
MOST_REASON = 200
#: The most What's-new titles a post lists before `and N more`.
MOST_ITEMS = 10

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


def _when(shipped) -> str:
    """The publish time on the Pacific clock, labeled `PT`."""
    try:
        moment = datetime.fromisoformat(str(shipped)).astimezone(PACIFIC)
    except (TypeError, ValueError):
        return f"{_escape(shipped or 'not reported')} PT"
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return (f"{moment:%b} {moment.day}, {moment.year}, "
            f"{hour}:{moment:%M} {half} PT")


def what_it_was(kind: str, report) -> tuple:
    """`(name, runtime line or None)` for the post's first line."""
    if kind == "web":
        return "web release", None
    if report is None:
        return "phone release", None
    if report["publish"] == "build":
        return PHONE_BUILD, None
    runtime = report.get("runtime_version")
    if isinstance(runtime, str) and runtime.strip():
        return "phone update", (f"Reaches installed builds on runtime "
                                f"{_escape(runtime.strip())}")
    return "phone update", "Runtime version: not reported by the release"


def summary(titles: list, collected: bool) -> str:
    """The post's one-line summary, the same for every kind of release. It
    counts every title, not only the ones the post lists, and never says that
    nothing changed."""
    if not collected:
        return "Summary: not available for this release. See the run log."
    if not titles:
        return ("Summary: this release lists no changes for people using the "
                "app. The run log says why.")
    changes = "1 change" if len(titles) == 1 else f"{len(titles)} changes"
    return (f"Summary: {changes} people will see, starting with: "
            f"{_escape(titles[0])}")


def message(handoff: dict, report) -> str:
    """The post's text, one fact per line."""
    name, runtime = what_it_was(handoff.get("kind"), report)
    items = handoff.get("items")
    titles = [item["title"] for item in (items if isinstance(items, list) else [])
              if isinstance(item, dict) and isinstance(item.get("title"), str)
              and item["title"].strip()]
    collected = handoff.get("collected") is True
    lines = [f"{_escape(handoff.get('product'))} {_escape(handoff.get('surface'))}"
             f" — {name}",
             summary(titles, collected)]
    if name == PHONE_BUILD:
        lines.append(ON_ITS_WAY)
    lines += [f"Tag: {_escape(handoff.get('tag'))}",
              f"Published: {_when(handoff.get('shipped'))}"]
    if runtime:
        lines.append(runtime)
    if not collected:
        lines.append("What's new: not collected for this release — see the run log")
    elif not titles:
        lines.append("No What's new lines in this release")
    else:
        lines.append("What changed:")
        lines.extend(f"• {_escape(title)}" for title in titles[:MOST_ITEMS])
        if len(titles) > MOST_ITEMS:
            lines.append(f"and {len(titles) - MOST_ITEMS} more")
    return "\n".join(lines)


def post(address: str, text: str) -> None:
    """One POST to the incoming webhook; raises whatever urllib raises, except
    a refusal, which is raised as `HTTP <status>: <Slack's reason>` — the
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
        reason = " ".join(body.split())[:MOST_REASON] or "no reason given"
        raise RuntimeError(f"HTTP {err.code}: {reason}") from None


def _scrub(said: str, address: str) -> str:
    """`said` with the address, and anything on Slack's hooks host, removed."""
    said = said.replace(address, "<webhook>") if address else said
    return said.replace("hooks.slack.com", "<slack>")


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
        out(f"{TAG}: {surface}'s hand-off names no kind of `mobile` or `web` — "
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
    except Exception as err:  # noqa: BLE001 — a post never fails a release
        out(f"{TAG}: {surface} {handoff.get('tag')} not posted: "
            f"{type(err).__name__}: {_scrub(str(err), address)}")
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
        said = str(err)
        for name in WEBHOOK_SECRETS.values():
            said = _scrub(said, (environ.get(name) or "").strip())
        print(f"{TAG}: {args.surface} not posted: {type(err).__name__}: {said}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
