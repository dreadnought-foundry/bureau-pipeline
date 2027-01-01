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

    def test_the_rule_is_for_python_files_only(self):
        self.assertTrue(tdd._reads_as_utf8("web/app.ts", b"// coding: latin-1\n"))
        self.assertFalse(tdd._reads_as_utf8(WIDGET, b"# coding: latin-1\n"))


if __name__ == "__main__":
    unittest.main()
