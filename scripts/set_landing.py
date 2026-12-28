"""The merge a set of pull requests leaves on a protected `main` (DRE-13521).

Where `main` takes a change only through a pull request, a set lands by merging its own. That
puts one merge commit on `main`'s first-parent line, and the members' merges below its second
parent. Whoever reads `main` merge by merge asks here whether a merge is a set's, and then
reads the members in its place. Only `re` is imported, so the release's own steps can use it.
"""

from __future__ import annotations

import re

#: The one branch a set is made on (`merge_set`).
BRANCH = "bot/merge-set"
_SETS_MERGE = re.compile(rf"Merge pull request #[1-9][0-9]* from [^/\s]+/{re.escape(BRANCH)}$")


def is_sets_merge(message, parents) -> bool:
    """Whether a commit is the merge of a set's own pull request into `main`."""
    subject = (message or "").split("\n", 1)[0].rstrip()
    return len(parents or ()) == 2 and _SETS_MERGE.match(subject) is not None
