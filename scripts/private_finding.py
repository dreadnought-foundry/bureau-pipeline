"""What a check found on a private fix, as it stands on the card (DRE-13906).

A person reads it in Linear, and the pipeline doesn't. `note` writes it and `hide` leaves
it out of an answer; the comment still counts as one. Imports nothing of the pipeline's,
because the modules that read a card import it.
"""
from __future__ import annotations

import re

OPENING = "🔒 private-finding:"
HIDDEN = f"{OPENING} it stands on the card, and no run reads it."
_FOUND = re.compile(rf"\A[\s>*_#`-]*{re.escape(OPENING)}")


def note(words: str, part: int = 1, parts: int = 1) -> str:
    which = f" Part {part} of {parts}." if parts > 1 else ""
    return (f"{OPENING} what the check found.{which} It stays on this card. "
            f"Please don't repeat it on GitHub.\n\n{words}")


def hide(answer):
    """`answer` without the words of such a comment, in place."""
    if isinstance(answer, list):
        for item in answer:
            hide(item)
    elif isinstance(answer, dict):
        for key, value in answer.items():
            if key == "body" and isinstance(value, str):
                if _FOUND.match(value):
                    answer[key] = HIDDEN
            else:
                hide(value)
    return answer
