"""A log line quoted in a record, a sample or a script stands in its short form."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LONG = re.compile(r"console user [0-9a-f]{8}(?:-[0-9a-f]{4}|\b)")


def test_every_quoted_line_is_in_its_short_form():
    names = subprocess.run(["git", "ls-files"], cwd=ROOT, check=True,
                           capture_output=True, text=True).stdout.splitlines()
    assert "docs/groomer-two-lists-proof.md" in names
    long = [n for n in names if (ROOT / n).is_file()
            and LONG.search((ROOT / n).read_text(errors="replace"))]
    assert long == []
