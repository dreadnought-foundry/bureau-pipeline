"""A log line quoted in a record, a sample or a script stands in its short form.

The short form is `[id]` in place of a console login. A signed trailer shown
that way no longer verifies, so its signature is trimmed too: a full signature
beside `[id]` would read as proof that nobody can check.
"""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RECORD = ROOT / "docs" / "groomer-two-lists-proof.md"
COPY = ROOT / "tests" / "fixtures" / "hygiene-done-records" / RECORD.name
#: The four ways such a line is quoted, each followed by a long code, a
#: truncated one, or a placeholder with the tail of the code still on it.
LONG = re.compile(r"(?:console user |\buser=|\buser id `|\b[Bb]y [^\n(]{1,40}\()"
                  r"(?:[0-9a-f]{8}-(?:[0-9a-f]{4}|…)|\[id\]-)")
#: A redacted trailer that still carries its whole signature.
UNCHECKABLE = re.compile(r"user=\[id\][^\n]*? sig=[A-Za-z0-9_-]{86}")
CODE = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"
CUT = CODE[:9] + "…"


def _tracked_text():
    """Every tracked text file, as (name, text); a NUL byte marks a binary."""
    names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True,
                           capture_output=True, text=True).stdout.split("\0")
    for name in filter(None, names):
        path = ROOT / name
        if path.is_file() and b"\0" not in (data := path.read_bytes())[:8000]:
            yield name, data.decode("utf-8", errors="replace")


@pytest.mark.parametrize("line, code", [
    (f"honoured on a console receipt — console user {CODE}, signed", CODE),
    (f"console-receipt: v1 card=DRE-1 user={CODE} at=", CODE),
    (f"The user id `{CODE}` is the", CODE),
    (f"Moved to Planning by Robin Example ({CODE}) via the console", CODE),
    (f"Moved to Backlog by Robin Example ({CUT}) via the", CUT)])
def test_each_way_of_quoting_a_long_line_is_seen(line, code):
    assert LONG.search(line)
    assert not LONG.search(line.replace(code, "[id]"))


def test_a_half_replaced_code_is_seen():
    line = f"Moved to Backlog by Robin Example ({CUT}) via the"
    assert LONG.search(line.replace(CODE[:8], "[id]"))


def test_a_redacted_trailer_with_a_whole_signature_is_seen():
    line = "console-answer: v1 card=DRE-1 user=" + "[id] at=x kid=y sig="
    assert UNCHECKABLE.search(line + "A" * 86)
    assert not UNCHECKABLE.search(line + "A" * 8 + "…")


def test_every_quoted_line_is_in_its_short_form():
    files = dict(_tracked_text())
    assert "docs/groomer-two-lists-proof.md" in files
    assert [n for n, text in files.items()
            if LONG.search(text) or UNCHECKABLE.search(text)] == []


def test_the_record_and_its_copy_are_byte_identical():
    assert COPY.read_bytes() == RECORD.read_bytes()
