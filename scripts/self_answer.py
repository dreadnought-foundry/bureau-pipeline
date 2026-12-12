"""The self-answer act (DRE-9959): a build agent's question that waited under
the CEO's mandate, answered with the agent's own recommendation once the
reversible check agrees.

STILL A STUB (DRE-10080). `.github/workflows/delegated-acts.yml`'s
`Self-answer` step runs this module once an hour, under its switch
`SELF_ANSWER_LIVE`, which only the CEO's go turns on (`config/switches.json`,
`"go": "ceo"`). Until the act's own card replaces this body, every command —
`sweep` and `replay --post` — prints one line and exits 0:

    self-answer: not built yet — nothing read, nothing moved

It reads nothing, moves nothing and posts nothing, whatever the switch says.

    python3 scripts/self_answer.py sweep
    python3 scripts/self_answer.py replay --post
"""

from __future__ import annotations

import argparse
import sys

#: The log tag every line of this act opens with (`config/proof-reach.json`).
TAG = "self-answer:"
STUB_LINE = f"{TAG} not built yet — nothing read, nothing moved"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sweep", help="one pass, shadow or live")
    p_replay = sub.add_parser("replay", help="the window replay")
    p_replay.add_argument("--post", action="store_true",
                          help="post the replay on post_on, once per fingerprint")
    parser.parse_args(argv)
    print(STUB_LINE, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
