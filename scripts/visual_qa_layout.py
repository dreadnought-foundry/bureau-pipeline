#!/usr/bin/env python3
"""Where a product repo keeps its web app and design images (DRE-10128).

The visual stage of `qa-review.yml` reads five paths out of the product repo:
where `**Design:**` PNGs live, what counts as a UI change, the screen map, the
directory the screenshot harness runs in, and where it writes its renders. They
used to be the console's, written into the stage. A repo now declares its own
in one file, `.github/bureau/visual-qa.json`:

    {"web_dir": "web", "ui_prefix": "web/src/",
     "screens_dir": "design/mobile/images/screens",
     "screen_map": "web/scripts/visual-qa/screens.mjs",
     "renders_dir": "web/visual-qa/renders"}

With no file the five values are the console's (`DEFAULTS`), so every repo
that declares nothing reviews exactly as it did.

THE FILE IS UNTRUSTED. It belongs to the product repo, and the values reach a
`cd`, a `--working-directory` and a file test in the review job. So a value is
accepted only as a plain relative path — ASCII letters, digits, `.`, `_`, `-`
and `/`, no leading `/`, no `..` segment, no empty segment. A bad value, a
missing key, a key outside the five, or a body that is not one JSON object
makes the stage SKIP, with a reason naming the key and never the value, and a
skipped stage never blocks a merge.

CLI:

    python3 visual_qa_layout.py [--root <repo root>]

Prints the five values as `key=value` lines, in `KEYS` order, for the step's
outputs — or one `skip=<reason>` line. Always exits 0: the caller reads the
lines, never the exit code. See docs/visual-qa-layout.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

DECLARATION = ".github/bureau/visual-qa.json"

KEYS = ("web_dir", "ui_prefix", "screens_dir", "screen_map", "renders_dir")

# The console's layout — today's values, for every repo with no declaration.
DEFAULTS = {
    "web_dir": "console/web",
    "ui_prefix": "console/web/src/",
    "screens_dir": "console/design/images/screens",
    "screen_map": "console/web/scripts/visual-qa/screens.mjs",
    "renders_dir": "console/design/images/_renders",
}

_PLAIN = re.compile(r"[A-Za-z0-9._/-]+")

_NOT_A_BLOCK = "visual stage skipped (not a block)"


def _keys_phrase() -> str:
    return ", ".join(KEYS[:-1]) + " and " + KEYS[-1]


def _plain_relative(value: object) -> bool:
    """Is this a plain relative path? A single trailing `/` is allowed."""
    if not isinstance(value, str) or not _PLAIN.fullmatch(value):
        return False
    if value.startswith("/"):
        return False
    segments = (value[:-1] if value.endswith("/") else value).split("/")
    return all(seg and seg != ".." for seg in segments)


def check(body: object) -> dict:
    """The five values from a parsed declaration, or `{"skip": reason}`."""
    if not isinstance(body, dict):
        return {"skip": f"{DECLARATION} is not one JSON object with the keys "
                        f"{_keys_phrase()} — {_NOT_A_BLOCK}"}
    layout: dict[str, str] = {}
    for key in KEYS:
        if key not in body:
            return {"skip": f"{DECLARATION} has no {key} key — {_NOT_A_BLOCK}"}
        value = body[key]
        if not _plain_relative(value):
            return {"skip": f"{DECLARATION}: {key} is not a plain relative path "
                            f"(only ASCII letters, digits, . _ - and /, with no "
                            f"leading /, no .. segment and no empty segment) "
                            f"— {_NOT_A_BLOCK}"}
        # A UI prefix is a directory: `web/src` must not count `web/srcgen/`.
        # Every other value is joined with `/` by the stage, so it loses its
        # trailing slash rather than doubling one.
        layout[key] = value.rstrip("/") + "/" if key == "ui_prefix" else value.rstrip("/")
    if set(body) - set(KEYS):
        # Never echo the stray key: it is the product repo's text.
        return {"skip": f"{DECLARATION} carries a key other than {_keys_phrase()} "
                        f"— {_NOT_A_BLOCK}"}
    return layout


def resolve(root: str) -> dict:
    """The repo's layout: its declaration, checked, or the console's."""
    path = os.path.join(root, DECLARATION)
    if not os.path.lexists(path):
        return dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as f:
            body = json.load(f)
    except (OSError, ValueError):
        body = None
    return check(body)


def render(layout: dict) -> str:
    if "skip" in layout:
        return f"skip={layout['skip']}\n"
    return "".join(f"{k}={layout[k]}\n" for k in KEYS)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    args = ap.parse_args(argv)
    try:
        layout = resolve(args.root)
    except Exception:  # pragma: no cover - defensive; a crash must not block
        layout = {"skip": f"{DECLARATION} could not be read — {_NOT_A_BLOCK}"}
    sys.stdout.write(render(layout))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
