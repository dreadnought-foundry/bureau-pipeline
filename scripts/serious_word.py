#!/usr/bin/env python3
"""Where the critic's `serious:` word may be posted (DRE-13702).

In a `prelaunch` repo a request for changes says whether it found a serious
fault: `VERDICT: REQUEST_CHANGES cause:<tag> serious:yes|no`. The merge gate
waits only for `yes` (or for no word at all), and `no` starts no fix run
(`standards/release-stage.md`). The word is read by `verdict_cause.verdict_serious`.

The critic is asked for the word only in such a repo, but a prompt is not a
guarantee, and the fix agent's job `if` cannot read a repo's stage. So
`scripts/post_verdict.sh` runs this file over the critic's verdict before it
posts it, and the word stays only when all of these are proven:

  * the word is one of the two, in its place on the line;
  * the repo reads `prelaunch` on its default branch (`release_stage.read_repo`);
  * the head is an ordinary `agent/` branch: not a proof record, which closes
    on an approve;
  * its changed files were listed and `.github/bureau/release.json` is not
    among them: a change to the mark is always gated as `live`;
  * the project doesn't have it wait for an approving review before the merge
    (`order_sensitive_refresh.review_first`): there the merge waits for an
    APPROVE, and the fix run this word would stop is the way to one;
  * the gate has nothing against its `What's new:` line. It holds on that line
    in either stage, and the fix run this word would stop is what mends it.

Anything else, a failed read included, takes the word off the verdict line, so
the comment is the comment that repo has always had, byte for byte. A verdict
that never carried the word is left alone and costs no read.

    python3 serious_word.py settle --repo owner/name --pr N --verdict-file F

rewrites F in place when the word goes, and prints `serious=yes|no`, or
`serious=` when no word stays. It exits 0 either way.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess  # nosec B404 — fixed-arg calls to the gh CLI only
import sys

import merge_gate
import order_sensitive_refresh as settings
import proof_record
import release_stage
from verdict_cause import SERIOUS_PREFIX, verdict_serious

RELEASE_PATH = ".github/bureau/release.json"
#: The word, whatever follows the colon, with the blanks before it.
_WORD_RE = re.compile(r"[ \t]*" + re.escape(SERIOUS_PREFIX) + r"\S*")


def _gh(path: str, *flags: str):
    proc = subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
        ["gh", "api", *flags, path], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def read_pull(repo: str, pr: str) -> dict:
    """The pull request's head branch, body, creation time and every path it
    changes, a rename's old path included. Raises when either read fails."""
    pull = _gh(f"repos/{repo}/pulls/{pr}")
    pages = _gh(f"repos/{repo}/pulls/{pr}/files?per_page=100", "--paginate", "--slurp")
    files = [f[key] for page in pages for f in page
             for key in ("filename", "previous_filename") if f.get(key)]
    return {"ref": pull["head"]["ref"], "head": pull["head"].get("sha") or "", "files": files,
            "body": pull.get("body") or "", "created_at": pull.get("created_at") or ""}


def read_settings(repo: str, ref: str = ""):
    """The project's merge settings at `ref`, or on its default branch. A file that
    isn't there is no setting. Raises when the read fails."""
    path = f"repos/{repo}/contents/{settings.DECLARATION_PATH}" + (f"?ref={ref}" if ref else "")
    try:
        doc = _gh(path)
    except subprocess.CalledProcessError as e:
        if "HTTP 404" in (e.stderr or ""):
            return settings.NO_DECLARATION
        raise
    try:
        return json.loads(base64.b64decode(doc["content"]))
    except ValueError:
        return settings.UNREADABLE


def review_first(repo: str, at: dict) -> str:
    """What makes this change wait for an approving review, as the gate reads it."""
    declaration = read_settings(repo)
    changed = {"files": [{"filename": name} for name in at["files"]]}
    said = settings.review_first(declaration, changed)
    if said == settings.REVIEW_ASK:
        if not at["head"]:
            return settings.REVIEW_UNREADABLE  # `main` would be read in its place
        said = settings.review_first(declaration, changed, read_settings(repo, at["head"]))
    return said


def refused(repo: str, pr: str) -> str:
    """Why the word does not count on this pull request, or ''."""
    try:
        stage = release_stage.read_repo(repo).stage
        if stage != release_stage.PRELAUNCH:
            return f"{repo} reads {stage}"
        at = read_pull(repo, pr)
        ref, files = at["ref"], at["files"]
        if not ref.startswith("agent/") or proof_record.proof_record_branch(ref):
            return f"{ref} is not an ordinary agent/ branch"
        if not files:
            return "its changed files could not be listed"
        if RELEASE_PATH in files:
            return f"it changes {RELEASE_PATH}"
        if merge_gate.evaluate_whats_new(ref, at["body"], at["created_at"]):
            return "the gate holds on its What's new line"
        first = review_first(repo, at)
        if first and first != settings.REVIEW_NO_FAULT:
            return f"its merge waits for an approving review ({first})"
    except Exception as e:  # noqa: BLE001 — every doubt takes the word off
        return f"a read failed ({type(e).__name__})"
    return ""


def settle(text: str, repo: str, pr: str) -> tuple[str, str]:
    """`(the verdict to post, the word that stays or "")`."""
    lines = text.splitlines(keepends=True)
    # The line that gets posted and the line the review check reads: the first,
    # and every one that opens as a verdict.
    at = [i for i, ln in enumerate(lines)
          if SERIOUS_PREFIX in ln and (i == 0 or ln.strip().startswith("VERDICT:"))]
    if not at:
        return text, ""
    word = verdict_serious(lines[0]) if at == [0] else None
    why = refused(repo, pr) if word else "it is not `yes` or `no` in its place"
    if not why:
        return text, word
    print(f"serious: the word is not posted — {why}", file=sys.stderr)
    for i in at:
        lines[i] = _WORD_RE.sub("", lines[i])
    return "".join(lines), ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("settle", help="keep the word where it counts, else take it off")
    p.add_argument("--repo", required=True, help="owner/name")
    p.add_argument("--pr", required=True)
    p.add_argument("--verdict-file", required=True)
    args = ap.parse_args(argv)
    # newline="" and surrogateescape: a verdict with nothing to take off is
    # never rewritten, and one that is keeps every other byte.
    with open(args.verdict_file, encoding="utf-8", errors="surrogateescape", newline="") as f:
        before = f.read()
    after, word = settle(before, args.repo, args.pr)
    if after != before:
        with open(args.verdict_file, "w", encoding="utf-8", errors="surrogateescape",
                  newline="") as f:
            f.write(after)
    print(f"serious={word}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
