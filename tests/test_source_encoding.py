"""A Python file is compared as text only when it is UTF-8.

The tests-first check compares UTF-8 text. A Python file that names another
encoding in its first two lines isn't compared: a change there is code.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_tdd_commits as tdd  # noqa: E402
from test_tdd_commit_check import GitRepoMixin  # noqa: E402

WIDGET = "scripts/widget.py"
CODE = b"LIMIT = 5\n"
COMMENT = b"# The most a widget holds.\n"


class SourceEncodingTest(GitRepoMixin, unittest.TestCase):

    def commit_bytes(self, content, subject):
        target = self.repo / WIDGET
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)

    def judged(self, before, after):
        """The check's exit code for one commit that turns `before` into `after`."""
        self.git("checkout", "-q", "main")
        self.commit_bytes(before, "chore: seed the widget")
        self.git("checkout", "-q", "-B", "agent/DRE-1-widget")
        self.commit_bytes(after, "docs: a comment")
        return self.run_check().returncode

    def test_a_file_that_names_another_encoding_is_code(self):
        for number, first in enumerate((
            b"# coding: latin-1\n",
            b"# -*- coding: cp1252 -*-\n",
            b"#!/usr/bin/env python3\n# coding=iso-8859-15\n",
            b"\r# coding: latin-1\n",
            b"# coding: no-such-encoding\n",
            b"# one\r\n# coding: latin-1\r\n",
            b"# coding:\tlatin-1\n",
            b"# coding: utf-8, or coding: latin-1\n",
        )):
            with self.subTest(first=first):
                before = first + b"# %d\n" % number + CODE
                self.assertEqual(self.judged(before, before + COMMENT), 1)

    def test_adding_or_taking_away_the_encoding_line_is_code(self):
        first = b"# coding: latin-1\n"
        self.assertEqual(self.judged(CODE, first + CODE), 1)
        self.assertEqual(self.judged(first + CODE, CODE), 1)

    def test_a_comment_in_a_utf_8_file_is_still_a_document(self):
        for number, first in enumerate((
            b"", b"# coding: utf-8\n", b"# -*- coding: UTF-8 -*-\n",
            b"#!/usr/bin/env python3\n# vim: set fileencoding=utf8 :\n",
            b"# coding: utf_8\n",
            b"# one\n# two\n# coding: latin-1, but on the third line\n",
            b"# one\r# two\r# coding: latin-1, on the third line too\n",
        )):
            with self.subTest(first=first):
                before = first + b"# %d\n" % number + CODE
                self.assertEqual(self.judged(before, before + COMMENT), 0)

    def test_every_way_to_write_the_line_is_read(self):
        """Each of these names an encoding that isn't one of the three
        spellings of UTF-8, and the whole name counts."""
        for line in (
            # The sign and the blanks before the name.
            b"# coding:latin-1", b"# coding=latin-1", b"# coding: latin-1",
            b"# coding:  latin-1", b"# coding= \t latin-1",
            b"# fileencoding=latin-1", b"# -*- coding:latin-1-*-",
            # Each kind of sign a name can hold, at its start and inside.
            b"# coding: utf-8.1", b"# coding: utf-8_1", b"# coding: utf-8-1",
            b"# coding: utf-81", b"# coding: utf-8x", b"# coding: utf-8X",
            b"# coding: .utf-8", b"# coding: _utf-8", b"# coding: -utf-8",
            b"# coding: 8", b"# coding: L1",
            # Names close to UTF-8's.
            b"# coding: utf-7", b"# coding: utf-16", b"# coding: utf",
            b"# coding: utf-8-sig", b"# coding: u8", b"# coding: ascii",
            b"# coding: utf_7", b"# coding: utf7",
            # Two names in one line, in both orders.
            b"# coding: latin-1, coding: utf-8",
            b"# coding: utf-8, coding: latin-1",
            # These signs don't end a line.
            b"# a\x0bb\x0bcoding: latin-1", b"# a\x0cb\x0ccoding: latin-1",
            b"# a\x1cb\x1ccoding: latin-1", b"# a\x85b\x85coding: latin-1",
        ):
            for content in (line, line + b"\n" + CODE, b"# one\n" + line + b"\n",
                            b"\n" + line + b"\r" + CODE, b"\r" + line,
                            b"\r\n" + line + b"\r\n" + CODE):
                with self.subTest(content=content):
                    self.assertFalse(tdd._reads_as_utf8(WIDGET, content))

    def test_a_file_that_names_no_other_encoding_is_read(self):
        for content in (
            b"", b"\n", CODE, b"# coding\n", b"# coding latin-1\n",
            b"# coding :latin-1\n", b"# encode: latin-1\n", b"# coding: \n",
            b"# coding: utf-8", b"# coding:utf-8\n", b"# coding=utf8\n",
            b"# coding: UTF_8\n", b"# coding: Utf8\n",
            b"# coding: utf-8, coding: utf8\n", b"# one\n# coding: utf-8\n",
            b"# one\n# two\n# coding: latin-1\n",
            b"# one\r# two\r# coding: latin-1\n",
            b"# one\r\n# two\r\n# coding: latin-1\n",
            b"\n\n# coding: latin-1\n", b"\n\r# coding: latin-1\n",
        ):
            with self.subTest(content=content):
                self.assertTrue(tdd._reads_as_utf8(WIDGET, content))

    def test_the_rule_is_for_python_files_only(self):
        for path in ("web/app.ts", "config/a.json", "docs/py", "a.py.txt", "a.pyi"):
            with self.subTest(path=path):
                self.assertTrue(tdd._reads_as_utf8(path, b"# coding: latin-1\n"))
        self.assertFalse(tdd._reads_as_utf8(WIDGET, b"# coding: latin-1\n"))


if __name__ == "__main__":
    unittest.main()
