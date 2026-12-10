"""The mandate cancel (DRE-9959): a groom proposal's Cancel row under the
CEO's mandate is canceled, restorable for `restore_days`.

STILL A STUB (DRE-10080). `.github/workflows/delegated-acts.yml`'s
`Mandate cancel` step runs this module once an hour, under its switch
`MANDATE_CANCEL_LIVE`, which only the CEO's go turns on (`config/switches.json`,
`"go": "ceo"`). Until the act's own card replaces this body, every command —
`sweep` and `replay --post`, and `restore DRE-N` — prints one line and exits 0:

    mandate-cancel: not built yet — nothing read, nothing moved

It reads nothing, moves nothing and posts nothing, whatever the switch says.

`restore DRE-N` is the operator's dispatch (`delegated-acts.yml`'s
`restore_card` input): the `Mandate cancel` step runs it, and only it, when
the dispatch names a card.

    python3 scripts/mandate_cancel.py sweep
    python3 scripts/mandate_cancel.py replay --post
    python3 scripts/mandate_cancel.py restore DRE-N
"""

from __future__ import annotations

import argparse
import sys

#: The log tag every line of this act opens with (`config/proof-reach.json`).
TAG = "mandate-cancel:"
STUB_LINE = f"{TAG} not built yet — nothing read, nothing moved"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sweep", help="one pass, shadow or live")
    p_replay = sub.add_parser("replay", help="the window replay")
    p_replay.add_argument("--post", action="store_true",
                          help="post the replay on post_on, once per fingerprint")
    p_restore = sub.add_parser("restore", help="restore one cancellation")
    p_restore.add_argument("card", help="the card, DRE-N")
    parser.parse_args(argv)
    print(STUB_LINE, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
