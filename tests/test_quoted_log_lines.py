"""A log line quoted in a record, a sample or a script stands in its short form."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
#: The four ways such a line is quoted, each followed by a long code.
LONG = re.compile(r"(?:console user |\buser=|\buser id `|\b[Bb]y [^\n(]{1,40}\()"
                  r"[0-9a-f]{8}-(?:[0-9a-f]{4}|…)")
CODE = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"


@pytest.mark.parametrize("line", [
    f"honoured on a console receipt — console user {CODE}, signed",
    f"console-receipt: v1 card=DRE-1 user={CODE} at=",
    f"The user id `{CODE}` is the",
    f"Moved to Planning by Robin Example ({CODE}) via the console",
    "Moved to Backlog by Robin Example (0f1e2d3c-…) via the"])
def test_each_way_of_quoting_a_long_line_is_seen(line):
    assert LONG.search(line)
    assert not LONG.search(line.replace(CODE, "[id]").replace("0f1e2d3c", "[id]"))


def test_every_quoted_line_is_in_its_short_form():
    names = subprocess.run(["git", "ls-files"], cwd=ROOT, check=True,
                           capture_output=True, text=True).stdout.splitlines()
    assert "docs/groomer-two-lists-proof.md" in names
    here = Path(__file__).relative_to(ROOT).as_posix()
    long = [n for n in names if n != here and (ROOT / n).is_file()
            and LONG.search((ROOT / n).read_text(encoding="utf-8", errors="replace"))]
    assert long == []
