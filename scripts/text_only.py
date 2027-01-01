#!/usr/bin/env python3
"""Whether a change holds only text that people read, and whether somebody read it (DRE-15399).

A change that holds only words for people, and nothing a program uses, gets the short check: the
project builds, and the tests that read its texts run. A reader takes the place of the full tests.

The files and lines decide, never a person. `decide` answers `short` only when it is sure, and
every doubt, every error and every kind of file it doesn't know is `full`.

THE PROJECT'S SETTINGS, `.github/bureau/text-only.json`:

    {
      "texts": {"docs/": [".md", ".png"]},          folders of documents, and their kinds of file
      "files": ["README.md"],                       single documents
      "whats_new": "app/news.d/",                   What's new lines, one file for a card
      "pages": ["site/pages/"],                     website pages (.tsx) and word lists (.json)
      "never_short": ["docs/help/your-data.md"],    more texts that need the CEO's yes
      "reads": "release/text-reads.json",           the record of the reads
      "tests": {"folder": "tests/", "list": "scripts/ci/short_check_tests.txt"},
      "on_while_live": false                        the CEO's switch for a project with customers
    }

`reads` and `tests` are needed, the others can be left out. The settings and the project's stage
are read from the BASE, so a change can't name itself text. The list of tests is read from the
HEAD, because a new test comes with its text; it may only grow. Without a list, the full tests run.

ON OR OFF. `release_stage.read` decides the stage. `prelaunch` is on. Anything else, a mark that
can't be read included, is live, and off until `on_while_live` is `true`.

WHAT IS TEXT
  * A document, a drawing or a picture in a named folder, of a named kind. Deleting one too. Its
    links, its settings at the top, and every tag and attribute that isn't on the lists of plain
    ones have to stay as they were (`machinery`). So a new page with a link in it gets the full
    tests. A file that agents obey, such as CLAUDE.md, is no text.
  * A What's new file named for its card. In one that was there before, only sentences.
  * The record of the reads, when entries were only added at its end.
  * A page, when the program around its words is the same before and after (`skeleton`). Words in
    an expression, such as a condition, are left in the program: the rule can't tell who reads
    them. New and deleted pages are ordinary changes.
  * A word list, when its keys, blanks, tags and addresses are the same.
  * A test file, when every test in it is on the list and nothing in it was changed or taken away.
    The list itself may only grow. Tests alone are an ordinary change.

NEVER SHORT: a file named for terms, privacy, consent, sign-in or security (`SENSITIVE_NAME`), a
changed paragraph that speaks of them (`SENSITIVE_WORDS`, and `SIGN_IN_WORDS` in what the product
itself says; English and Spanish), and what the project names in `never_short`. It knows words,
not meaning, so the reader still looks.

THE READ. An entry in the record names each file it read and the file's git blob, so one more
changed letter needs a new read (null for a deleted file):

    {"files": {"docs/guide.md": "<blob>"}, "read_by": "technical-writer",
     "written_by": "designer", "read_at": "2026-12-31T19:00:00-08:00", "card": "DRE-1"}

Nobody reads their own text: the design critic reads the technical writer's.

    text_only.py decide --base SHA --head SHA    prints short=true|false and reason=…; exit 0
    text_only.py read --base SHA --head SHA      exit 1 when a text in a short change has no read
    text_only.py tests --head SHA                prints the list; exit 1 when a test on it is gone
    text_only.py ran --head SHA REPORT           exit 1 unless every test on the list passed

Run it in the project's checkout. Nothing calls it yet: each project is connected by its own card.
"""

from __future__ import annotations

import argparse
import ast
import html
import json
import re
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from datetime import datetime
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import release_stage  # noqa: E402

SETTINGS = ".github/bureau/text-only.json"
KINDS = frozenset({".md", ".html", ".png", ".jpg", ".jpeg", ".svg"})
#: Nothing in these can be searched for words.
PICTURES = frozenset({".png", ".jpg", ".jpeg"})
#: What an agent obeys is a program of a kind, wherever it lies.
FOR_AGENTS = re.compile(r"(claude|agents?|gemini|skill|copilot-instructions)(\..*)?\.md", re.I)
NAMES =frozenset(
    {"texts", "files", "whats_new", "pages", "never_short", "reads", "tests", "on_while_live"}
)
READERS = ("technical-writer", "design-critic")
WHATS_NEW_NAME = re.compile(r"DRE-\d+(-[a-z0-9-]+)?\.json")
# The patterns below are compared with `bare` text: small letters, without accents.
SENSITIVE_NAME = re.compile(
    r"terms|legal|privacy|consent|cookie|security|password|passkey|permission|policy"
    r"|(delete|close)[-_ ]?account|data[-_ ]?retention|your[-_ ]?data"
    r"|sign(ing)?[-_ ]?(in|up|out)(?![a-z])|log(ging)?[-_ ]?(in|out)(?![a-z])"
    r"|privacidad|terminos|seguridad|contrasena|permisos|(iniciar|cerrar)[-_ ]?sesion"
)
_KEEPING = r"(keep|kept|delet|shar|stor|see\b|sees\b|seen\b|sell|sold|collect)"
_GUARDAR = r"(borr|elimin|guard|compart|almacen|conserv|vend|recog)"
#: Counted in every text that can be searched. Any code may be one that lets somebody in, so each
#: counts, except a cost code.
SENSITIVE_WORDS = re.compile(
    r"\b(passwords?|passkeys?|privacy|consents?|terms|security|authenticators?"
    r"|(?<!\bcost )codes?|pins?|digits?|verifications?|log(s|ged|ging)?[- ](in|out)"
    r"|sign(s|ed|ing)?[- ]out|polic(y|ies)|locations?|permissions?|reset links?"
    r"|cookies?|(you|i|we) (agree|accept)|agree and|agree(s|d)? to|agreements?"
    r"|personal (data|information)|(your|their|customers?['’]s?|people['’]s) (data|information)"
    rf"|data\b.{{0,60}}?\b{_KEEPING}\w*|{_KEEPING}\w*\b.{{0,60}}?\bdata"
    r"|datos personales|(sus?|tus?) datos|acept(o|a|ar|an|as|ado|amos)|acuerdos?"
    rf"|datos\b.{{0,60}}?\b{_GUARDAR}\w*|{_GUARDAR}\w*\b.{{0,60}}?\bdatos"
    r"|contrasenas?|claves?|privacidad|consentimientos?|terminos|seguridad"
    r"|ingres(e|a|ar|en)|registr(ese|arse|ate|ense)|informacion|ubicacion(es)?|politicas?"
    r"|permisos?|verificacion(es)?|digitos?"
    r"|autenticador(es)?|autenticacion|codigos?(?! de costos?\b))\b"
)
#: Counted in what the product itself says: a page, a word list, a What's new line. Not in
#: documents and Help, where nearly every page says who is signed in.
SIGN_IN_WORDS = re.compile(r"\b(sign(s|ed|ing)?[- ](back )?(in|up)|sesion(es)?)\b")
#: Tags that begin or end a paragraph. Any other tag stands inside one, a table's cell included, so
#: a row stays in one piece.
BLOCKS = re.compile(
    r"</?(?:p|li|ul|ol|dl|dt|dd|h[1-6]|div|section|article|header|footer|main|nav|aside|figure"
    r"|figcaption|table|thead|tbody|tr|blockquote|text)\b[^<>]*>",
    re.I,
)
#: Headings, each turned into `# …`. A term in a list of terms is the lowest kind.
HEADING_TAG = re.compile(r"<(?:h([1-6])|dt)\b[^<>]*>", re.I)
UNDERLINED = re.compile(r"^(?=.*\w)(.+)\n(?:=+|-+)[ \t]*$", re.M)
HEADING_LINE = re.compile(r"^ {0,3}(#{1,6} .*)$", re.M)
#: A page's settings at its top, and those of them that people read.
FRONT = re.compile(r"\A---\n(.*?)\n---[ \t]*$", re.S | re.M)
FRONT_WORDS = re.compile(r"^(title|summary|description):(.*)$", re.M)
ANY_TAG = re.compile(r"</?[A-Za-z!][^<>]*>")
#: A Markdown link's target, and the marks that can stand in the middle of a word.
MARKS = re.compile(r"\]\((?:[^()]|\([^()]*\))*\)|[\[\]*_`~\\]")
#: Every way a document leads somewhere else.
LINKS = re.compile(
    r"\]\((?:[^()]|\([^()]*\))*\)|\]\(\S*|\]\[[^\]]*\]|^ {0,3}\[[^\]]+\]:.*$"
    r"|\b[a-z][a-z0-9+.-]*://\S+|\b(?:mailto|javascript|data|tel|sms):\S+|\bwww\.\S+|\S+@\S+",
    re.M | re.I,
)
#: Tags that only hold or arrange words and shapes, and attributes that do nothing. What isn't
#: here counts as a program: a list of the dangerous ones would miss the next one.
PLAIN_TAGS = frozenset(
    """p li ul ol dl dt dd h1 h2 h3 h4 h5 h6 strong em b i u s small sub sup br hr span div section
    article header footer main nav aside figure figcaption table caption colgroup col thead tbody
    tfoot tr th td blockquote code pre kbd html head body title mark svg g path rect circle ellipse
    line polyline polygon text tspan defs""".split()
)
PLAIN_ATTRIBUTES = frozenset(
    """class id lang dir width height colspan rowspan scope x y x1 y1 x2 y2 dx dy d cx cy r rx ry
    points viewbox preserveaspectratio fill fill-opacity fill-rule stroke stroke-width
    stroke-linecap stroke-linejoin stroke-dasharray stroke-opacity font-size font-family font-weight
    text-anchor dominant-baseline opacity transform xmlns""".split()
)
#: What a word list's words may not change: a blank, a tag, an address, an entity.
FIXED = re.compile(r"\{[^{}]*\}|</?[^<>]*>|\bhttps?:\S+|\bmailto:\S+|\bwww\.\S+|\S+@\S+|&#?\w+;")
GONE = "000000"
PLAIN = "100644"


class FullError(Exception):
    """The change gets the full tests; the message says why."""


class GitError(FullError):
    """git itself failed, so nothing is known about the change."""


class Change(NamedTuple):
    path: str
    before: str | None  # the git blob on each side, None where the file isn't there
    after: str | None


# --- git ---------------------------------------------------------------------------------------


def git(*words: str) -> bytes:
    done = subprocess.run(["git", *words], capture_output=True, check=False)
    if done.returncode != 0:
        raise GitError(f"git {words[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def text_of(blob: str) -> str:
    try:
        return git("cat-file", "blob", blob).decode("utf-8")
    except UnicodeDecodeError:
        raise FullError("a text isn't UTF-8") from None


def at(commit: str, path: str) -> str | None:
    """A file's text at a commit, or None when it isn't there. A git that fails is an error."""
    if not git("ls-tree", "-z", commit, "--", path):
        return None
    return text_of(f"{commit}:{path}")


def changes(base: str, head: str) -> list[Change]:
    """What differs between two commits. A moved file is there under both names. Anything but a
    plain file, such as a link or a program, is no text."""
    fields = git("diff", "--raw", "-z", "--no-abbrev", "--no-renames", base, head).split(b"\0")
    found = []
    for about, name in zip(fields[0::2], fields[1::2], strict=False):
        try:
            path = name.decode("utf-8")
        except UnicodeDecodeError:
            raise FullError("a file's name isn't UTF-8") from None
        old, new, before, after, _ = about.decode("ascii").lstrip(":").split(" ")
        if {old, new} - {PLAIN, GONE}:
            raise FullError(f"not a plain file: {path}")
        found.append(Change(path, before if old == PLAIN else None, after if new == PLAIN else None))
    return found


# --- the project's settings ----------------------------------------------------------------------


def is_folder(value: Any) -> bool:
    return isinstance(value, str) and value.endswith("/") and not value.startswith("/")


def strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(one, str) and one for one in value)


def settings(commit: str) -> dict[str, Any]:
    """The project's settings, every name filled in. One wrong value makes them all unreadable."""
    written = at(commit, SETTINGS)
    if written is None:
        raise FullError(f"the project has no {SETTINGS}")
    try:
        data = json.loads(written)
    except ValueError:
        raise FullError(f"{SETTINGS} isn't JSON") from None
    if not isinstance(data, dict):
        raise FullError(f"{SETTINGS} isn't a map")
    texts, tests = data.get("texts", {}), data.get("tests")
    right = {
        "names": not set(data) - NAMES,
        "texts": isinstance(texts, dict)
        and all(is_folder(f) and strings(k) and set(k) <= KINDS for f, k in texts.items()),
        "files": strings(data.get("files", [])),
        "whats_new": "whats_new" not in data or is_folder(data["whats_new"]),
        "pages": isinstance(data.get("pages", []), list) and all(map(is_folder, data.get("pages", []))),
        "never_short": strings(data.get("never_short", [])),
        "reads": isinstance(data.get("reads"), str) and data["reads"].endswith(".json"),
        "tests": isinstance(tests, dict)
        and set(tests) == {"folder", "list"}
        and is_folder(tests["folder"])
        and isinstance(tests["list"], str)
        and bool(tests["list"]),
    }
    wrong = [name for name, fine in right.items() if not fine]
    if wrong:
        raise FullError(f"{SETTINGS} can't be read: {', '.join(wrong)}")
    empty: dict[str, Any] = {"texts": {}, "files": [], "whats_new": None, "pages": []}
    return {**empty, "never_short": [], "on_while_live": False, **data}


def is_on(commit: str, chosen: dict[str, Any]) -> None:
    stage = release_stage.read(at(commit, release_stage.DATA_PATH))
    if stage.stage != release_stage.PRELAUNCH and chosen["on_while_live"] is not True:
        raise FullError(f"the short check is off here: {stage.reason}")


# --- a page's program, without its words -----------------------------------------------------------

#: The tags a page's markup may begin with. A type such as `Array<string>` never looks like one.
ROOTS = (
    "section|div|main|article|header|footer|nav|figure|h[1-6]|p|ul|ol|li|dl|table|span|strong|em"
)
ROOT = re.compile(rf"(?:[(>}}?:&={{,|]|\breturn)\s*(?=<(?:>|(?:{ROOTS})[\s>]))")
TAG = re.compile(r"</?([A-Za-z][\w.]*)?")
#: Plain elements that only hold words, which a writer may add or take away.
BARE = frozenset({"<p>", "<li>", "<strong>", "<em>"})
EMPTY = frozenset({"img", "br", "hr", "input"})


def braced(text: str, start: int) -> int:
    """The end of the `{…}` that begins at `start`. Quotes inside it may hold a brace."""
    depth, here = 0, start
    while here < len(text):
        mark = text[here]
        if mark in "'\"`":
            end = here + 1
            while end < len(text) and text[end] != mark:
                end += 2 if text[end] == "\\" else 1
            here = end
        elif mark == "{":
            depth += 1
        elif mark == "}":
            depth -= 1
            if depth == 0:
                return here + 1
        here += 1
    raise FullError("a page's braces don't match")


def tag_at(text: str, start: int) -> tuple[str, str, int]:
    """The tag that begins at `start`: its name, all of it, and where it ends."""
    found = TAG.match(text, start)
    if found is None:
        raise FullError("a page's tag can't be read")
    here = found.end()
    while here < len(text):
        mark = text[here]
        if mark == ">":
            return found.group(1) or "", text[start : here + 1], here + 1
        if mark == "{":
            here = braced(text, here)
        elif mark in "'\"":
            here = text.find(mark, here + 1) + 1
            if here == 0:
                break
        elif mark == "<":
            break
        else:
            here += 1
    raise FullError("a page's tag can't be read")


def element(text: str, start: int) -> tuple[str, int]:
    """The element that begins at `start` without its words, and where it ends. What stands in
    braces stays as it is, words included. A plain element that holds only words leaves nothing."""
    name, opening, here = tag_at(text, start)
    if opening.startswith("</"):
        raise FullError("a page's tags don't match")
    if opening.endswith("/>") or name in EMPTY:
        return opening, here
    inside = ""
    while here < len(text):
        if text.startswith("</", here):
            closed, closing, here = tag_at(text, here)
            if closed != name:
                raise FullError("a page's tags don't match")
            return ("" if opening in BARE and not inside else opening + inside + closing), here
        if text[here] == "<":
            part, here = element(text, here)
            inside += part
        elif text[here] == "{":
            end = braced(text, here)
            inside += text[here:end]
            here = end
        elif text[here] in ">}":
            raise FullError("a page's words can't be told from its program")
        else:
            here += 1
    raise FullError("a page's tags don't match")


def skeleton(text: str) -> str:
    """A page's program: everything except the words that stand between its tags."""
    kept, here = "", 0
    while found := ROOT.search(text, here):
        kept += text[here : found.end()]
        part, here = element(text, found.end())
        # The mark keeps an element that left nothing from hiding that one stood here.
        kept += f"\0{part}\0"
    return kept + text[here:]


def same_words_shape(before: Any, after: Any) -> bool:
    """Whether two word lists differ only in words: the same keys, blanks, tags and addresses."""
    if isinstance(before, dict) and isinstance(after, dict):
        return list(before) == list(after) and all(
            same_words_shape(before[key], after[key]) for key in before
        )
    if isinstance(before, list) and isinstance(after, list):
        return len(before) == len(after) and all(map(same_words_shape, before, after))
    if isinstance(before, str) and isinstance(after, str):
        return before == after or FIXED.findall(before) == FIXED.findall(after)
    return type(before) is type(after) and bool(before == after)


def page(change: Change) -> None:
    if change.before is None or change.after is None:
        raise FullError(f"a page was added or taken away: {change.path}")
    before, after = text_of(change.before), text_of(change.after)
    kind = PurePosixPath(change.path).suffix
    if kind == ".tsx":
        same = skeleton(before) == skeleton(after)
    elif kind == ".json":
        try:
            same = same_words_shape(json.loads(before), json.loads(after))
        except ValueError:
            raise FullError(f"not JSON: {change.path}") from None
    else:
        same = False
    if not same:
        raise FullError(f"more than words changed: {change.path}")


# --- tests, and the record of the reads --------------------------------------------------------------


def listed(text: str | None) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def tests_in(path: str, text: str) -> tuple[list[str], list[str]]:
    """The names of a test file's tests, and each of its statements. Only plain functions count:
    the rule can't be sure of the tests in a class or behind a condition."""
    try:
        body = ast.parse(text).body
    except (SyntaxError, ValueError):
        raise FullError(f"not Python: {path}") from None
    names = []
    for part in body:
        if isinstance(part, ast.FunctionDef | ast.AsyncFunctionDef):
            if part.name.startswith("test"):
                names.append(f"{path}::{part.name}")
        elif isinstance(part, ast.ClassDef | ast.If | ast.For | ast.While | ast.With | ast.Try):
            raise FullError(f"its tests can't be counted: {path}")
    return names, [ast.dump(part) for part in body]


def names_in(text: str) -> set[str]:
    """Every name a test file uses or makes, the fixtures its tests ask for included."""
    found: set[str] = set()
    for part in ast.walk(ast.parse(text)):
        if isinstance(part, ast.Name):
            found.add(part.id)
        elif isinstance(part, ast.arg):
            found.add(part.arg)
        elif isinstance(part, ast.FunctionDef | ast.AsyncFunctionDef):
            found.add(part.name)
        elif isinstance(part, ast.alias):
            found.add((part.asname or part.name).partition(".")[0])
    return found


def is_new(part: ast.stmt, used: set[str]) -> bool:
    """Whether an added part leaves the file's old tests as they were: a test, a plain helper or a
    plain value, under a name the old file never used. pytest calls some names by itself, and a
    decorator can reach every test, so those don't count."""
    if isinstance(part, ast.FunctionDef | ast.AsyncFunctionDef):
        name = part.name
        plain = all(ast.unparse(one).startswith("pytest.mark.") for one in part.decorator_list)
    elif isinstance(part, ast.Assign) and len(part.targets) == 1:
        target = part.targets[0]
        name = target.id if isinstance(target, ast.Name) else ""
        try:
            ast.literal_eval(part.value)
            plain = True
        except (ValueError, TypeError, MemoryError):
            plain = False
    else:
        return False
    by_pytest = re.match(r"pytest|setup|teardown|__|collect_ignore", name)
    return bool(name) and plain and name not in used and not by_pytest


def along(change: Change, on_list: set[str]) -> None:
    """A test file that may come along with a text."""
    if change.after is None:
        raise FullError(f"a test file was taken away: {change.path}")
    names, now = tests_in(change.path, text_of(change.after))
    if not names or len(names) != len(set(names)):
        raise FullError(f"its tests can't be counted: {change.path}")
    missing = [name for name in names if name not in on_list]
    if missing:
        raise FullError(f"not on the list of tests that read texts: {missing[0]}")
    if change.before is not None:
        _, before = tests_in(change.path, text_of(change.before))
        used = names_in(text_of(change.before))
        # Without the added parts, what's left has to be the old file, in its old order.
        left = [
            shape
            for part, shape in zip(ast.parse(text_of(change.after)).body, now, strict=True)
            if shape in before or not is_new(part, used)
        ]
        if left != before:
            raise FullError(f"a test was changed, not only added: {change.path}")


def record(text: str | None, path: str) -> dict[str, Any]:
    try:
        data = json.loads(text) if text is not None else {"reads": []}
    except ValueError:
        raise FullError(f"not JSON: {path}") from None
    if not isinstance(data, dict) or not isinstance(data.get("reads"), list):
        raise FullError(f'{path} has no "reads" list')
    return data


def only_grew(before: dict[str, Any], after: dict[str, Any]) -> bool:
    rest = [{k: v for k, v in one.items() if k != "reads"} for one in (before, after)]
    return rest[0] == rest[1] and after["reads"][: len(before["reads"])] == before["reads"]


# --- the answer ------------------------------------------------------------------------------------


class Machinery(HTMLParser):
    """Every part of a text that does more than hold words: see PLAIN_TAGS."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[object] = []
        self.program = ""  # the script or style whose content comes next

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        odd = [
            (name, value)
            for name, value in attrs
            if name not in PLAIN_ATTRIBUTES
            or (name != "xmlns" and re.search(r"[:\\]|url", value or "", re.I))
        ]
        if tag not in PLAIN_TAGS or odd:
            self.parts.append((tag, attrs if tag not in PLAIN_TAGS else odd))
        if tag in ("script", "style"):
            self.program = tag

    def handle_endtag(self, tag: str) -> None:
        if tag not in PLAIN_TAGS:
            self.parts.append(f"/{tag}")
        if tag == self.program:
            self.program = ""

    def handle_data(self, data: str) -> None:
        if self.program:
            self.parts.append(data)

    def handle_comment(self, data: str) -> None:
        self.parts.append(("comment", data))

    def handle_pi(self, data: str) -> None:
        self.parts.append(("instruction", data))

    def unknown_decl(self, data: str) -> None:
        self.parts.append(("declaration", data))


def machinery(text: str) -> list[object]:
    """A document's settings and links, and what in it isn't plain words or shapes, in order."""
    parser = Machinery()
    parser.feed(text)
    parser.close()
    front = FRONT.match(text)
    at_the_top = FRONT_WORDS.sub(r"\1", front.group(1)) if front else None
    return [at_the_top, *LINKS.findall(text), *parser.parts]


def document(change: Change) -> None:
    """Only the words and the plain shapes of a document may change."""
    if PurePosixPath(change.path).suffix in PICTURES:
        return
    before, after = (
        machinery(text_of(blob)) if blob else None for blob in (change.before, change.after)
    )
    # A new page's settings came with it. A reader sees them, and nothing stood there before.
    if (before or [None])[1:] != (after or [None])[1:] or (
        before and after and before[0] != after[0]
    ):
        raise FullError(f"a setting, a link or a program changed in a text: {change.path}")


def news(change: Change) -> None:
    """In a What's new file that was there before, only sentences may change. A value of one word,
    such as the kind of news or who sees it, is a setting."""
    if change.before is None or change.after is None:
        return
    try:
        before, after = (json.loads(text_of(blob)) for blob in (change.before, change.after))
    except ValueError:
        raise FullError(f"not JSON: {change.path}") from None
    settings_of = [
        [(keys, value) for keys, value in leaves(data) if value and " " not in str(value)]
        for data in (before, after)
    ]
    if not same_words_shape(before, after) or settings_of[0] != settings_of[1]:
        raise FullError(f"more than a sentence changed: {change.path}")


def bare(text: str) -> str:
    """A text as the lists of words have it: small letters, no accents, no letters nobody sees,
    one blank between words."""
    letters = unicodedata.normalize("NFKD", text)
    seen = (one for one in letters if unicodedata.category(one) not in ("Mn", "Cf"))
    return " ".join("".join(seen).split()).lower()


def paragraphs(text: str, between: str) -> list[str]:
    """A text's paragraphs without tags and marks; `between` stands where one was. Each comes with
    what it belongs to: the headings over it, and the last line before it that ends in a colon."""
    if front := FRONT.match(text):
        said = (
            f"{'# ' if name == 'title' else ''}{words}"
            for name, words in FRONT_WORDS.findall(front.group(1))
        )
        text = "\n\n".join(said) + "\n\n" + text[front.end() :]
    text = HEADING_LINE.sub(r"\n\n\1\n\n", UNDERLINED.sub(r"\n\n# \1\n\n", text))
    text = HEADING_TAG.sub(lambda tag: f"\n\n{'#' * int(tag.group(1) or 7)} ", text)
    text = ANY_TAG.sub(between, BLOCKS.sub("\n\n", text))
    text = MARKS.sub(between, html.unescape(text))
    found, over, lead = [], {0: ""}, ""
    for one in filter(None, map(bare, re.split(r"\n\s*\n", text))):
        heading = re.match(r"(#{1,7}) ", one)
        if heading:
            level, lead = len(heading.group(1)), ""
            over = {k: v for k, v in over.items() if k < level} | {level: one}
            found.append(" ".join(over.values()))
        else:
            found.append(" ".join([*over.values(), lead, one]))
            lead = one if one.endswith(":") else lead
    return found


def leaves(data: Any, keys: str = "") -> Iterator[tuple[str, Any]]:
    """A word list's texts, each with the keys it stands under: `newPassword` is two words."""
    if isinstance(data, dict):
        for key, value in data.items():
            words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[_\-.]", " ", key)
            yield from leaves(value, f"{keys} {words}")
    elif isinstance(data, list):
        for value in data:
            yield from leaves(value, keys)
    else:
        yield keys, data


def parts(blob: str | None, path: str, between: str, *, whole: bool) -> list[str]:
    """The pieces in which a text is compared. `whole` keeps a What's new file in one piece, so
    its title and its text are seen together."""
    if blob is None:
        return []
    text = text_of(blob)
    if PurePosixPath(path).suffix != ".json":
        return paragraphs(text, between)
    try:
        found = [f"{keys} {value}" for keys, value in leaves(json.loads(text))]
    except ValueError:
        raise FullError(f"not JSON: {path}") from None
    return [
        " ".join(paragraphs(one, between)) for one in ([" ".join(found)] if whole else found)
    ]


def words_changed(change: Change, *, whole: bool) -> Iterator[str]:
    """The whole paragraphs that a text lost or gained. When one only moved, everything between the
    first and the last change, since either side of a move may be the one that matters. All of it
    twice, because a tag can stand in the middle of a word or between two."""
    for between in ("", " "):
        before = parts(change.before, change.path, between, whole=whole)
        after = parts(change.after, change.path, between, whole=whole)
        matcher = SequenceMatcher(None, before, after, autojunk=False)
        apart = [one for one in matcher.get_opcodes() if one[0] != "equal"]
        lost = [one for _, a, b, _, _ in apart for one in before[a:b]]
        gained = [one for _, _, _, c, d in apart for one in after[c:d]]
        if set(lost) & set(gained):
            lost = before[apart[0][1] : apart[-1][2]]
            gained = after[apart[0][3] : apart[-1][4]]
        yield from lost
        yield from gained


def sensitive(change: Change, chosen: dict[str, Any], *, product: bool) -> None:
    if SENSITIVE_NAME.search(bare(change.path)) or any(
        change.path == one or (one.endswith("/") and change.path.startswith(one))
        for one in chosen["never_short"]
    ):
        raise FullError(f"it needs more than a reader: {change.path}")
    path = PurePosixPath(change.path)
    if FOR_AGENTS.fullmatch(path.name) or any(part.startswith(".") for part in path.parts):
        raise FullError(f"agents may obey it: {change.path}")
    if path.suffix in PICTURES:
        return
    for paragraph in words_changed(change, whole=is_whats_new(change.path, chosen)):
        found = SENSITIVE_WORDS.search(paragraph) or (product and SIGN_IN_WORDS.search(paragraph))
        if found:
            raise FullError(f'a changed paragraph says "{found.group(0)}": {change.path}')


def is_document(path: str, chosen: dict[str, Any]) -> bool:
    kind = PurePosixPath(path).suffix
    return path in chosen["files"] or any(
        path.startswith(folder) and kind in kinds for folder, kinds in chosen["texts"].items()
    )


def is_whats_new(path: str, chosen: dict[str, Any]) -> bool:
    folder = chosen["whats_new"]
    return bool(
        folder
        and path.startswith(folder)
        and WHATS_NEW_NAME.fullmatch(path.removeprefix(folder))
    )


def texts(base: str, head: str) -> tuple[list[Change], dict[str, Any]]:
    """The texts a change holds, each needing a read. FullError when it holds anything else."""
    chosen = settings(base)
    is_on(base, chosen)
    found, tests = [], []
    list_path, folder = chosen["tests"]["list"], chosen["tests"]["folder"]
    for change in changes(base, head):
        path = change.path
        if path == chosen["reads"]:
            if change.after is None:
                raise FullError(f"the record of the reads was taken away: {path}")
            if not only_grew(record(at(base, path), path), record(at(head, path), path)):
                raise FullError(f"a read on record was changed: {path}")
        elif path == list_path:
            if not set(listed(at(base, path))) <= set(listed(at(head, path))):
                raise FullError(f"a test was taken off the list: {path}")
        elif path.startswith(folder) and re.fullmatch(r"test_\w+\.py", PurePosixPath(path).name):
            tests.append(change)
        elif is_document(path, chosen):
            document(change)
            sensitive(change, chosen, product=False)
            found.append(change)
        elif is_whats_new(path, chosen):
            news(change)
            sensitive(change, chosen, product=True)
            found.append(change)
        elif any(path.startswith(one) for one in chosen["pages"]):
            page(change)
            sensitive(change, chosen, product=True)
            found.append(change)
        else:
            raise FullError(f"not a text: {path}")
    if not found:
        raise FullError("no text changed")
    on_list = set(listed(at(head, list_path)))
    if not on_list:
        raise FullError(f"there is no list of the tests that read texts: {list_path}")
    for change in tests:
        along(change, on_list)
    return found, chosen


def counts(entry: Any) -> bool:
    """Whether an entry in the record is a whole read, by somebody other than the writer."""
    if not isinstance(entry, dict) or not isinstance(entry.get("files"), dict):
        return False
    words = [entry.get(name) for name in ("read_by", "written_by", "read_at", "card")]
    if not all(isinstance(word, str) and word.strip() for word in words):
        return False
    try:
        when = datetime.fromisoformat(entry["read_at"])
    except ValueError:
        return False
    writer = entry["written_by"].strip().lower()
    return when.tzinfo is not None and entry["read_by"] in READERS and writer != entry["read_by"]


def unread(found: list[Change], reads: list[Any]) -> list[str]:
    """The texts that nobody has read as they are now."""
    whole = [entry["files"] for entry in reads if counts(entry)]
    return [
        change.path
        for change in found
        if not any(change.path in files and files[change.path] == change.after for files in whole)
    ]


# --- the commands -----------------------------------------------------------------------------------


def decide(base: str, head: str) -> int:
    try:
        found, _ = texts(base, head)
        answer, reason = "true", f"only text that people read, {len(found)} files"
    except Exception as why:  # whatever went wrong, the full tests run
        answer, reason = "false", str(why) or type(why).__name__
    print(f"short={answer}")
    # A file's name may hold a line break, and this goes into a workflow's outputs.
    print("reason=" + re.sub(r"[\x00-\x1f\x7f]", "?", reason))
    return 0


def read(base: str, head: str) -> int:
    try:
        found, chosen = texts(base, head)
    except GitError:
        raise  # red: a text nobody has read could be behind it
    except Exception as why:  # `decide` says "full" to exactly these
        print(f"an ordinary change, which needs no read here: {why}")
        return 0
    path = chosen["reads"]
    missing = unread(found, record(at(head, path), path)["reads"])
    for one in missing:
        print(f"::error::nobody has read this text as it is now: {one}")
    if missing:
        print(f"The technical writer reads it, or the design critic if the technical writer wrote "
              f"it, and adds the read to {path}.")
        return 1
    print(f"all {len(found)} texts were read as they are now")
    return 0


def the_list(head: str) -> tuple[list[str], list[str]]:
    """The tests on the project's list, and those of them that don't exist."""
    names = listed(at(head, settings(head)["tests"]["list"]))
    there: set[str] = set()
    for path in {name.partition("::")[0] for name in names}:
        text = at(head, path) if path.endswith(".py") and not path.startswith("-") else None
        if text is not None:
            there |= {
                f"{path}::{part.name}"
                for part in ast.walk(ast.parse(text))
                if isinstance(part, ast.FunctionDef | ast.AsyncFunctionDef)
            }
    return names, [name for name in names if name not in there]


def tests(head: str) -> int:
    names, gone = the_list(head)
    for name in gone:
        print(f"::error::on the list of tests that read texts, but not there: {name}")
    if not names:
        print("::error::the list of tests that read texts is empty")
    if gone or not names:
        return 1
    print("\n".join(names))
    return 0


def ran(head: str, report: str) -> int:
    """A skipped test read nothing, so it counts as one that didn't run."""
    names, _ = the_list(head)
    passed: set[str] = set()
    failed: set[str] = set()
    for case in ElementTree.parse(report).iter("testcase"):
        file = (case.get("classname") or "").replace(".", "/")
        name = f"{file}.py::{(case.get('name') or '').partition('[')[0]}"
        bad = any(case.find(word) is not None for word in ("skipped", "failure", "error"))
        (failed if bad else passed).add(name)
    gone = [name for name in names if name not in passed or name in failed]
    for name in gone:
        print(f"::error::a test that reads a text didn't run and pass: {name}")
    return 1 if gone or not names else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("decide", "read", "tests", "ran"):
        command = commands.add_parser(name)
        command.add_argument("--head", required=True)
        if name in ("decide", "read"):
            command.add_argument("--base", required=True)
        if name == "ran":
            command.add_argument("report")
    args = parser.parse_args(argv)
    if args.command == "decide":
        return decide(args.base, args.head)
    try:
        if args.command == "read":
            return read(args.base, args.head)
        if args.command == "tests":
            return tests(args.head)
        return ran(args.head, args.report)
    except (FullError, SyntaxError, OSError, ElementTree.ParseError) as why:
        print(f"::error::{why}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
