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
      "pages": ["site/pages/"],                     folders of website pages (.tsx)
      "words": ["site/words/en.json"],              word lists, each by its own name
      "never_short": ["docs/help/your-data.md"],    more texts that always get the full tests
      "reads": "release/text-reads.json",           the record of the reads
      "tests": {"folder": "tests/", "list": "scripts/ci/short_check_tests.txt"},
      "on_while_live": false                        the CEO's switch for a project with customers
    }

`reads` and `tests` are needed, the others can be left out. What decides is read from the BASE, by
every command: the settings, the project's stage, and whether there is a list of tests. So a change
can't name itself text. The list's lines are read from the HEAD, because a new test comes with its
text, and the list may grow by exactly those tests. Without a list, the full tests run.

ON OR OFF. `release_stage.read` decides the stage. `prelaunch` is on. Anything else, a mark that
can't be read included, is live, and off until `on_while_live` is `true`.

WHAT IS TEXT
  * A document, a drawing or a picture in a named folder, of a named kind. Its links, its settings
    at the top, its code and what stands in braces have to stay as they were (`machinery`). So does
    each line that holds any mark but a writer's, or begins in a way that a site builder may run
    (`more_than_words`), each tag that isn't on the list of plain ones, with the words inside it,
    and every attribute. Only a writer's own tags may come and go (`WRITERS_TAGS`), and in a drawing
    the shapes. A tag that isn't whole gets the full tests. So does a new page with a link, code or
    a class in it, and a page that was taken away or emptied. A file that agents obey, such as
    CLAUDE.md, is no text.
  * A What's new file named for its card: its sentences (`SENTENCES`), none of them empty. All else
    in a new line, such as its keys, the kind of news and who sees it, has to be the same as in one
    line that main has.
  * The record of the reads, when entries were only added at its end.
  * A page, when the program around its words is the same before and after (`skeleton`). The words
    in an expression, on a link or a button, and in a part of the project's own are left in the
    program. New and deleted pages are ordinary changes.
  * A word list, when its keys and blanks are the same. A text that may be a setting has to stay
    (`is_setting`). Keep settings out of a word list: it holds only texts for people. Any other data
    file is an ordinary change, also one that lies beside the pages.
  * On a page, in a word list and in a What's new line, a text may change only when it holds letters,
    a writer's marks and blanks, before and after (`ONLY_WORDS`). None may be emptied or filled.
  * A test that comes along and only looks for words in the change's own texts (`only_looks`).
    Nobody reviews it, so any other code in it, and any other line on the list, is an ordinary
    change. So are tests alone.

NEVER SHORT: a file named for terms, privacy, consent, sign-in or security (`SENSITIVE_NAME`), a
changed paragraph that speaks of them (`SENSITIVE_WORDS`, and `SIGN_IN_WORDS` in what the product
itself says; English and Spanish) or of prices, limits, roles or safety (`OPERATING_WORDS`), one
that holds a number, a price or a day (`VALUES`), and what the project names in `never_short`. It
knows words, not meaning, and no list of words is whole, so the reader still looks.

THE READ. An entry in the record names each file it read and the file's git blob, so one more
changed letter needs a new read. It has to come with the change, not from an earlier one:

    {"files": {"docs/guide.md": "<blob>"}, "read_by": "technical-writer",
     "written_by": "designer", "read_at": "2026-12-31T19:00:00-08:00", "card": "DRE-1"}

An entry that names the same writer and reader doesn't count: the design critic reads the technical
writer's texts. Each project decides how it checks the names. A reader who finds
more than words adds an entry with `"full_tests": true`, and the full tests run.

    text_only.py decide --base SHA --head SHA        prints short=true|false and reason=…; exit 0
    text_only.py read --base SHA --head SHA          exit 1 when a text in a short change has no read
    text_only.py tests --base SHA --head SHA         prints the list; exit 1 when a test on it is gone
    text_only.py ran --base SHA --head SHA REPORT    exit 1 unless every test on the list passed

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
from collections.abc import Collection, Iterator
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
FOR_AGENTS = re.compile(
    r"(.*[-_. ])?(claude|agents?|gemini|skills?|instructions?|prompts?|rules?|playbooks?)(\..*)?\.md",
    re.I,
)
AGENT_FOLDERS = frozenset(
    """agent agents skill skills prompt prompts command commands instructions rule rules playbook
    playbooks""".split()
)
NAMES = frozenset(
    "texts files whats_new pages words never_short reads tests on_while_live".split()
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
_GUARDAR = r"(borr|elimin|guard|compart|almacen|conserv|vend|recog|recopil)"
#: Counted in every text that can be searched. Any code may be one that lets somebody in, so each
#: counts, except a cost code.
SENSITIVE_WORDS = re.compile(
    r"\b(passwords?|passkeys?|privacy|consents?|terms|security|authenticators?"
    r"|(?<!\bcost )codes?|pins?|digits?|verifications?|log(s|ged|ging)?[- ](in|out)"
    r"|sign(s|ed|ing)?[- ]out|polic(y|ies)|locations?|permissions?|reset links?"
    r"|logins?|logouts?|sign(ins?|ups?|outs?)|access(es|ed|ible)?|keys?|tokens?|backups?"
    r"|(phone|telephone) numbers?|recorded|recordings?|accesos?|copias? de seguridad|telefonos?"
    r"|cookies?|agree(s|d|ing|ments?)?|accept(s|ed|ing|ance)?"
    r"|authenticat\w+|two[- ](factor|step)|2fa|mfa|fingerprints?|(face|touch) id|biometric\w*"
    r"|encrypt\w*|secure(s|d|ly)?|legal(ly)?|liab\w+|warrant(y|ies)|refunds?|guarante\w+"
    r"|(delet|clos|remov)\w*\b.{0,30}?\baccounts?"
    r"|huellas?|biometri\w+|cifra(r|d\w*)|legal(es|mente)?|garanti\w+|reembols\w+"
    r"|(elimin|borr|cerr|cierr)\w*\b.{0,30}?\bcuentas?|(doble|dos) (factor|pasos)"
    r"|datos\b.{0,30}?\b(client|usuari|person|emplead)\w*"
    r"|personal (data|information)|(your|their|customers?['’]s?|people['’]s) (data|information)"
    rf"|data\b.{{0,60}}?\b{_KEEPING}\w*|{_KEEPING}\w*\b.{{0,60}}?\bdata"
    r"|datos personales|(sus?|tus?) datos|acept\w*|acuerdos?"
    rf"|datos\b.{{0,60}}?\b{_GUARDAR}\w*|{_GUARDAR}\w*\b.{{0,60}}?\bdatos"
    r"|contrasenas?|claves?|privacidad|consentimientos?|terminos|seguridad"
    r"|ingres(e|a|ar|en)|registr(ese|arse|ate|ense)|informacion|ubicacion(es)?|politicas?"
    r"|permisos?|verificacion(es)?|digitos?"
    r"|autenticador(es)?|autenticacion|codigos?(?! de costos?\b))\b"
)
#: Counted in every text too: prices, limits, roles and safety. What somebody does because of them
#: costs money, lets a person in or hurts one.
OPERATING_WORDS = re.compile(
    r"\b(prices?|pricing|priced|fees?|discounts?|free of charge|for free|limits?|limited|maximum"
    r"|minimum|up to|at (least|most)|no more than|owners?|admins?|administrators?|moderators?|roles?"
    r"|precios?|tarifas?|descuentos?|gratis|limites?|maxim[oa]|minim[oa]|hasta|propietari[oa]s?"
    r"|administrador(a|es|as)?|moderador(a|es|as)?|rol(es)?"
    r"|staff|managers?|approv\w+|only|any(body|one)|every(body|one)|nobody|no one"
    r"|free|pay(s|ing|ments?)?|paid|costs?(?! codes?\b)|charg(e|es|ed|ing)"
    r"|gerentes?|personal|aprueb\w+|aprob\w+|solo|solamente|todos|todas|cualquiera|nadie"
    r"|pag(a|an|ar|o|os|ue|uen)|(?<!\bde )costos?|cuestan?|cobr\w+"
    r"|gas|gloves?|helmets?|goggles|unplug(s|ged)?|guantes?|cascos?|gafas|desconect\w+|desenchuf\w+"
    r"|warnings?|dangers?|dangerous|caution|careful(ly)?|hazard(s|ous)?|injur(y|ies|ed|e)"
    r"|emergenc(y|ies)|safety|power|voltage|electric(al|ity)?|lockout|fire"
    r"|advertencias?|peligros?|peligros[oa]s?|precaucion(es)?|cuidado|lesion(es)?|emergencias?"
    r"|corriente|voltaje|electric(a|o|idad)|incendios?)\b"
)
#: Numbers, prices, months and days. A changed paragraph that holds one gets the full tests, since
#: its unit, or what it belongs to, may be what changed.
VALUES = re.compile(
    r"\d|[$€£%]"
    r"|\b(?:zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty"
    r"|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|dozens?"
    r"|half|halves|quarters?|twice|double|triple|percent|minus|daily|weekly|monthly|yearly"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)days?"
    r"|january|february|april|june|july|august|september|october|november|december"
    r"|cero|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince"
    r"|dieci\w+|veinti?\w*|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|cien|cientos?"
    r"|\w+cientos|quinientos|mil|miles|millon(?:es)?|docenas?|mitad|cuartos?|doble|triple|menos|diari[oa]|semanal|mensual|anual"
    r"|lunes|martes|miercoles|jueves|viernes|sabados?|domingos?"
    r"|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\b"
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
#: A table or a list with no other in it.
HELD = re.compile(
    r"<(table|ul|ol|dl)\b[^<>]*>((?:(?!<(?:table|ul|ol|dl)\b).)*?)</\1\s*>", re.S | re.I
)
#: A line or a paragraph in bold letters only, which stands for a heading.
BOLD_LINE = re.compile(r"^[ \t]*(?:\*\*|__)(?=\S)([^\n]+?)(?:\*\*|__):?[ \t]*$", re.M)
BOLD_TAG = re.compile(
    r"<(?:p|div)\b[^<>]*>\s*<(strong|b)\b[^<>]*>([^<>]*)</\1\s*>\s*:?\s*</(?:p|div)\s*>", re.I
)
UNDERLINED = re.compile(r"^(?=.*\w)(.+)\n(?:=+|-+)[ \t]*$", re.M)
HEADING_LINE = re.compile(r"^ {0,3}(#{1,6} .*)$", re.M)
#: A page's settings at its top, and those of them that people read.
FRONT = re.compile(r"\A---\n(.*?)\n---[ \t]*$", re.S | re.M)
#: In whole quotes or in none, and no word that such settings take for something else than text.
_SAID = r"\w[^{}\[\]<>#&*|:\\\n"
FRONT_WORDS = re.compile(
    rf"^(title|summary|description):( +(?:\"{_SAID}\"]*\"|'{_SAID}']*'"
    rf"|(?!(?i:yes|no|y|n|true|false|on|off|null)[ \t]*$){_SAID}]*))[ \t]*$",
    re.M,
)
ANY_TAG = re.compile(r"</?[A-Za-z!][^<>]*>")
#: A Markdown link's target, and the marks that can stand in the middle of a word.
MARKS = re.compile(r"\]\((?:[^()]|\([^()]*\))*\)|[\[\]*_`~\\]")
#: Every way a document leads somewhere else, with the words on it: two links can't change places.
#: So does anything in square brackets, and any word with a slash, an @, or a dot or colon inside.
LINKS = re.compile(
    r"\[[^\[\]]*\]\((?:[^()]|\([^()]*\))*\)|\[[^\[\]]*\]\[[^\]]*\]"
    r"|\]\((?:[^()]|\([^()]*\))*\)|\]\(\S*|\]\[[^\]]*\]|^[ \t>*+-]*\[[^\]]+\]:\s*\S.*$"
    r"|\[[^\[\]]*\]|\S*[/@]\S*|\S*\w[.:]\w\S*",
    re.M,
)
#: A letter written as `&…;`, words struck out, and code inside a line. Each has to stay, in its
#: order.
ODD = re.compile(r"&#?\w+;\S*|~+[^~]*~+|(`+)[^`]*\1")
#: The line over or under an example of code.
FENCE = re.compile(r"(`{3,}|~{3,})")
#: How an item of a list begins, and a line that no words go on from: a heading, a ruler, a row of a
#: table, or where a link leads.
ITEM = re.compile(r"( *(?:[-*+]|\d{1,9}[.)]))( +|$)")
ACROSS = re.compile(r"\s*([-*_])(?:\s*\1){2,}\s*$")
NO_ITEM = re.compile(r"\s*(?:-\s*$|(?!0*1[.)])\d+[.)])")
BEGINS_PART = re.compile(
    r"\s*(?:>|#{1,6}(?:\s|$)|(?:[-*+]|\d+[.)])(?:\s|$)|`{3}|~{3}|([-*_])(?:\s*\1){2,}\s*$)"
)
ENDS_WORDS = re.compile(r"#{1,6}(?:\s|$)|[:*_=\s-]+$|.*\||\[[^\]]*\]:")
#: How a line of a document begins when it holds only words: quoted, in a list, a heading, a row.
LINE_START = re.compile(r"(?:[ \t>|]|[-*+][ \t]|\d{1,3}[.)][ \t]|#{1,6}[ \t])*")
#: What may come next: a letter, a writer's mark, or any sign that isn't ASCII, such as a picture.
#: A line that begins in another way may be one that a site builder runs, such as `@include`.
BEGINS = re.compile(r"$|[\w'\"(*_`&\[]|!\[|[^\x00-\x7f]")
RUNS = re.compile(r"(?:import|export)\b")
#: A line across the page, under a heading or in a table's head.
RULER = re.compile(r"[ \t>|:*_=-]*")
#: Every ASCII mark that isn't a writer's, wherever it stands, and a writer's mark that isn't where
#: a writer puts it.
NOT_A_WRITERS = re.compile(
    r"[$%+/<=>@#\[\\\]^`{}~]|[.!?;](?=\w)|:(?![\s)*_\"'’”|]|$)|\S&|&\S|\(\(|\)\)|\|\|"
)
#: A word that begins with a mark, such as `@include`. Looked for in the whole line, since `LINKS`
#: takes such a word out when it holds an `@`, a slash or a dot. An email address isn't one.
#: Where a link leads may begin with one too, and is looked at by itself (`LINKS`).
MARKED_WORD = re.compile(r"(?<![^\W_])@|(?<![#$%+/=\\^:;.])(?<![^\W_])[#$%+/=\\^:;.]+\w")
LEADS = re.compile(r"(?<=\])\((?:[^()\s]|\([^()\s]*\))*\)|\bhttps?://[^\s()]+")
#: Marks between which a site builder may run, hide or change what stands there. So do two lines of
#: nothing but other marks (`more_than_words`).
AROUND = (("<%", "%>"), ("<<", ">>"))
#: Each `<` that begins more than words has to begin one of these, whole: a tag whose values hold no
#: other, a comment, the line at the top of a file, or an address. Else nobody can say where it ends.
_VALUE = r"\"[^\"<>\n]*\"|'[^'<>\n]*'|[^\s\"'<>=`]+"
WHOLE_TAG = re.compile(
    rf"</[A-Za-z][\w-]*\s*>|<[A-Za-z][\w-]*(?:\s+[A-Za-z_][\w:.-]*(?:\s*=\s*(?:{_VALUE}))?)*\s*/?>"
    r"|<!--(?!-?>)[^<>]*-->|<!doctype html>|<\?xml [^<>]*\?>",
    re.I,
)
ADDRESS_TAG = re.compile(r"<(?:[a-z][a-z0-9+.-]*:|[^\s<>@/]+@)[^\s<>]*>", re.I)
#: Tags that only hold or arrange words and shapes, and attributes that do nothing by themselves.
#: What isn't here counts as a program: a list of the dangerous ones would miss the next one.
PLAIN_TAGS = frozenset(
    """p li ul ol dl dt dd h1 h2 h3 h4 h5 h6 strong em b i u small sub sup br hr span div section
    article header footer main nav aside figure figcaption table caption colgroup col thead tbody
    tfoot tr th td blockquote html body mark svg g path rect circle ellipse line
    polyline polygon text tspan""".split()
)
#: Those that a writer may add to a document or take away. Any other plain tag has to stay, since it
#: arranges or hides what stands around it. A drawing's shapes may change.
WRITERS_TAGS = frozenset(
    "p li ul ol dt dd h1 h2 h3 h4 h5 h6 strong em b i u br tr th td blockquote".split()
)
#: Tags that hold nothing, so nothing closes them.
VOID = frozenset("br hr img input col meta link area base embed source track wbr".split())
PLAIN_ATTRIBUTES = frozenset(
    """class lang dir width height colspan rowspan scope x y x1 y1 x2 y2 dx dy d cx cy r rx ry
    points viewbox preserveaspectratio fill fill-opacity fill-rule stroke stroke-width
    stroke-linecap stroke-linejoin stroke-dasharray stroke-opacity font-size font-family font-weight
    text-anchor dominant-baseline opacity transform xmlns""".split()
)
#: Those that a script or a style can look for, or that turn the words around. They have to stay in a
#: drawing too, where the others are its shapes. In any other document every attribute has to stay.
LOOKED_FOR = frozenset({"class", "lang", "dir", "xmlns"})
DRAWING = "http://www.w3.org/2000/svg"
#: Words on a page, in a word list or in a What's new line that may change: letters, a writer's
#: marks and whole `{blanks}`. Any other mark may mean something to a program, so a text that holds
#: one has to stay. A dot inside a word may be an address.
ONLY_WORDS = re.compile(
    r"(?:[^\W\d_]|[ \t\n\u00a0\u2009\u202f]|[,;!?¿¡'\"’‘“”()–—…-]|\.(?!\w)|:(?=\s|$)"
    r"|\{[A-Za-z]\w*\}|&(?:apos|quot|[lr][sd]quo|nbsp|[nm]dash|hellip);)*"
)
BLANK = re.compile(r"\{\w+\}")
#: In some word lists an apostrophe makes a blank after it plain text, so that people see `{name}`.
QUOTED_BLANK = re.compile(r"(?:'|&apos;)\{")
BLANKS_AND_QUOTES = re.compile(r"\{\w+\}|'|&apos;")
#: These letters write a date. `y` is also a word in Spanish, so alone it counts only before a mark
#: and at the end.
DATE_LETTERS = re.compile(
    r"(?<!['’\w])(?:d{1,4}|D{2,4}|E{1,5}|L{2,5}|M{1,5}|y{2,4}|Y{2,4}|[Hhms]{1,2}|y(?=\s*(?:[^\w\s{]|$)))\b"
)
#: Where a key's words part, and last words of keys that hold no words for people.
KEY_WORDS = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|[_\-.]")
NO_WORDS = [
    [word]
    for word in """url href src link path route slug id key icon type kind variant color class format
    pattern currency locale lang language zone timezone mode theme size status state""".split()
]
#: The sentences of a What's new line.
SENTENCES = frozenset({"title", "body", "text", "summary"})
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
        text = git("cat-file", "blob", blob).decode("utf-8")
    except UnicodeDecodeError:
        raise FullError("a text isn't UTF-8") from None
    if "\r" in text:
        raise FullError("a text has line ends that the rule doesn't read")
    if re.search(r"\S{2000}", text):
        raise FullError("a text has a word too long to search")  # some patterns would need minutes
    return text


def has_words(text: str) -> bool:
    """Whether a letter is left to read, outside the blanks."""
    return any(one.isalpha() for one in BLANK.sub("", html.unescape(text)))


def no_key_twice(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Programs don't agree on which of two counts, and only one would be looked at here."""
    if len({key for key, _ in pairs}) != len(pairs):
        raise FullError("a key stands twice in a list")
    return dict(pairs)


def at(commit: str, path: str) -> str | None:
    """A file's text at a commit, or None when it isn't there. A git that fails is an error. The
    path counts from the top of the project, wherever the command runs."""
    if not git("ls-tree", "--full-tree", "-z", commit, "--", path):
        return None
    return text_of(f"{commit}:{path}")


def changes(base: str, head: str) -> list[Change]:
    """What differs between two commits. A moved file is there under both names. Anything but a
    plain file, such as a link or a program, is no text."""
    how = ("--raw", "-z", "--no-abbrev", "--no-renames", "--no-relative", "--ignore-submodules=none")
    fields = git("diff", *how, base, head).split(b"\0")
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


def is_path(value: Any) -> bool:
    """A path written the way git writes it. Another way would match nothing, without a word."""
    if not isinstance(value, str) or value.startswith("/"):
        return False
    path = PurePosixPath(value)
    return bool(path.parts) and ".." not in path.parts and str(path) == value.removesuffix("/")


def is_folder(value: Any) -> bool:
    return is_path(value) and value.endswith("/")


def is_file(value: Any, kinds: Collection[str]) -> bool:
    return is_path(value) and not value.endswith("/") and PurePosixPath(value).suffix in kinds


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
        "files": strings(data.get("files", []))
        and all(is_file(one, KINDS) for one in data.get("files", [])),
        "whats_new": "whats_new" not in data or is_folder(data["whats_new"]),
        "pages": strings(data.get("pages", [])) and all(map(is_folder, data.get("pages", []))),
        "words": strings(data.get("words", []))
        and all(is_file(one, {".json"}) for one in data.get("words", [])),
        "never_short": strings(data.get("never_short", []))
        and all(map(is_path, data.get("never_short", []))),
        "reads": is_file(data.get("reads"), {".json"}),
        "tests": isinstance(tests, dict)
        and set(tests) == {"folder", "list"}
        and is_folder(tests["folder"])
        and is_file(tests["list"], {".txt"}),
    }
    wrong = [name for name, fine in right.items() if not fine]
    if wrong:
        raise FullError(f"{SETTINGS} can't be read: {', '.join(wrong)}")
    empty: dict[str, Any] = {"texts": {}, "files": [], "whats_new": None, "pages": [], "words": []}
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
#: Only what a line of the program plainly gives back. Any other markup stays in the program.
ROOT = re.compile(
    rf"^[ \t]*(?:if \([^'\"\n]*\) )?return\s*(\(?)\s*(?=<(?:>|(?:{ROOTS})[\s>]))", re.M
)
#: Elements that show their words and do nothing else with them. An `<option>` sends its words to
#: the program, a part of the project's own can do anything, and the words on a link or a button say
#: what it does.
HOLDS_WORDS = PLAIN_TAGS | {""}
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


def element(text: str, start: int, *, free: bool) -> tuple[str, int]:
    """The element that begins at `start` without its words, and where it ends. What stands in
    braces stays as it is, words included, and so does a text that is more than words
    (`ONLY_WORDS`). `free` says that every element around this one only shows its words
    (`HOLDS_WORDS`): inside any other, all stays. A plain element that holds only words leaves
    nothing, and any other one says whether it holds words: none may be emptied or filled."""
    name, opening, here = tag_at(text, start)
    shows = free and name in HOLDS_WORDS
    if opening.startswith("</"):
        raise FullError("a page's tags don't match")
    if opening.endswith("/>") or name in EMPTY:
        return opening, here
    inside, holds = "", False
    while here < len(text):
        if text.startswith("</", here):
            closed, closing, here = tag_at(text, here)
            if closed != name:
                raise FullError("a page's tags don't match")
            gone = free and opening in BARE and not inside and holds
            return ("" if gone else opening + "\1" * holds + inside + closing), here
        if text[here] == "<":
            part, here = element(text, here, free=shows)
            inside += part
            holds = holds or not part
        elif text[here] == "{":
            end = braced(text, here)
            inside += text[here:end]
            here = end
        elif text[here] in ">}":
            raise FullError("a page's words can't be told from its program")
        else:
            words = re.compile(r"[^<>{}]+").match(text, here)
            assert words is not None
            if shows and ONLY_WORDS.fullmatch(words[0]):
                holds = holds or has_words(words[0])
            else:
                inside += words[0]
            here = words.end()
    raise FullError("a page's tags don't match")


def is_all(rest: str) -> bool:
    """Whether a `return` ends before `rest`, so that nothing else happens to its markup."""
    after = rest.lstrip()
    new_line = "\n" in rest[: len(rest) - len(after)]
    return not after or after[0] in ";}" or (new_line and after[0].isalpha())


def skeleton(text: str) -> tuple[str, list[str]]:
    """A page's program, which is everything except the words that stand between its tags, and each
    piece of markup that it gives back."""
    kept, outside, here = "", "", 0
    pieces = []
    while found := ROOT.search(text, here):
        outside += text[here : found.start()]
        part, end = element(text, found.end(), free=True)
        rest = text[end:]
        if found.group(1):
            rest = rest.lstrip().removeprefix(")") if rest.lstrip().startswith(")") else "?"
        # Inside brackets, the markup is handed to something that may use its words.
        open_ones = any(outside.count(a) != outside.count(b) for a, b in ("()", "[]"))
        if open_ones or not is_all(rest):
            kept += text[here:end]
        else:
            # The mark keeps an element that left nothing from hiding that one stood here.
            kept += f"{text[here : found.end()]}\0{part}\0"
            pieces.append(text[found.end() : end])
        here = end
    if "`" in outside + text[here:]:
        return text, []  # what looks like markup may stand inside a longer text
    return kept + text[here:], pieces


def is_words(key: str, sentences: frozenset[str] | None) -> bool:
    """Whether what stands under a key is words. `helpUrl` is two words, and the last one counts."""
    if sentences is not None:
        return key in sentences
    return KEY_WORDS.sub(" ", key).lower().split()[-1:] not in NO_WORDS


def is_setting(text: str) -> bool:
    """Whether a text of a word list may be a setting: one word that isn't written as a label is,
    such as `strict`, `USD` or `newestFirst`, or letters that write a date. Keep settings out of a
    word list: it holds only texts for people."""
    words = BLANK.sub(" ", text).split()
    if DATE_LETTERS.search(text) or len(words) != 1:
        return DATE_LETTERS.search(text) is not None
    word = re.sub(r"^\W+|\W+$", "", words[0])
    if BLANK.search(text):  # `{count} cups` is no setting
        return word[1:] != word[1:].lower()
    return not (word[:1].isupper() and word[1:].islower())


def same_but_words(before: str, after: str) -> bool:
    """Whether a text of a word list only changed its words. It held some before and after, and
    nothing else than words, blanks and a writer's marks (`ONLY_WORDS`), and neither looks like a
    setting (`is_setting`). The blanks stay, with each apostrophe around them, and so does the
    space at its ends, where a program may join it."""
    both = (before, after)
    ends = [(one[: len(one) - len(one.lstrip())], one[len(one.rstrip()) :]) for one in both]
    blanks_in = [BLANKS_AND_QUOTES.findall(one) if BLANK.search(one) else [] for one in both]
    return (
        all(ONLY_WORDS.fullmatch(one) and has_words(one) for one in both)
        and not any(QUOTED_BLANK.search(one) or is_setting(one) for one in both)
        and ends[0] == ends[1]
        and blanks_in[0] == blanks_in[1]
    )


def same_words_shape(before: Any, after: Any, sentences: frozenset[str] | None = None) -> bool:
    """Whether two word lists differ only in words (`same_but_words`), with the same keys."""
    if json.dumps(before) == json.dumps(after):  # `==` takes `true` for 1
        return True
    if isinstance(before, dict) and isinstance(after, dict):
        return list(before) == list(after) and all(
            json.dumps(before[key]) == json.dumps(after[key])
            or (is_words(key, sentences) and same_words_shape(before[key], after[key], sentences))
            for key in before
        )
    if isinstance(before, list) and isinstance(after, list):
        return len(before) == len(after) and all(
            same_words_shape(*both, sentences) for both in zip(before, after, strict=True)
        )
    if isinstance(before, str) and isinstance(after, str):
        return same_but_words(before, after)
    return False


def both_sides(change: Change) -> tuple[str, str]:
    if change.before is None or change.after is None:
        raise FullError(f"a page or a word list was added or taken away: {change.path}")
    return text_of(change.before), text_of(change.after)


def word_list(change: Change) -> None:
    try:
        before, after = (
            json.loads(one, object_pairs_hook=no_key_twice) for one in both_sides(change)
        )
    except ValueError:
        raise FullError(f"not JSON: {change.path}") from None
    if not same_words_shape(before, after):
        raise FullError(f"more than words changed: {change.path}")
    old, new = ([value for _, value in leaves(one)] for one in (before, after))
    if {now for was, now in zip(old, new, strict=True) if was != now} & set(old):
        raise FullError(f"words changed places: {change.path}")


def page(change: Change) -> None:
    """The program stays, and the words change in one answer of it at most: when a page has two,
    such as one for "open" and one for "closed", their words can't change places."""
    (before, old), (after, new) = map(skeleton, both_sides(change))
    if before != after or sum(one != other for one, other in zip(old, new, strict=True)) > 1:
        raise FullError(f"more than words changed: {change.path}")


# --- tests, and the record of the reads --------------------------------------------------------------


def listed(text: str | None) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def tests_in(path: str, text: str) -> tuple[list[str], list[str]]:
    """The names of a test file's tests, and each of its statements. Only plain functions count:
    the rule can't be sure of the tests in a class or behind a condition. It is read as bytes, as
    Python does, because its first lines can name another encoding."""
    try:
        body = ast.parse(text.encode()).body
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
    for part in ast.walk(ast.parse(text.encode())):
        if isinstance(part, ast.Name):
            found.add(part.id)
        elif isinstance(part, ast.arg):
            found.add(part.arg)
        elif isinstance(part, ast.FunctionDef | ast.AsyncFunctionDef):
            found.add(part.name)
        elif isinstance(part, ast.alias):
            found.add((part.asname or part.name).partition(".")[0])
    return found


def shape_of(code: str) -> str:
    return ast.dump(ast.parse(code).body[0])


PATH_IMPORT = shape_of("from pathlib import Path")


def is_note(part: ast.stmt) -> bool:
    return (
        isinstance(part, ast.Expr)
        and isinstance(part.value, ast.Constant)
        and isinstance(part.value.value, str)
    )


def only_looks(part: ast.stmt, about: set[str]) -> str:
    """The name of a test that does one thing, which is to look for words in the change's texts.
    Empty for any other statement.

        def test_name() -> None:
            assert "words" in Path("docs/guide.md").read_text(encoding="utf-8")

    Nobody reviews a short change's code, so a test that comes along can't hold any other. It is
    written again here from its words and its paths, and has to be exactly that. A path has to be
    one of the change's own texts: a red test prints what stands in the file it read."""
    if not isinstance(part, ast.FunctionDef):
        return ""
    lines, asserts = [], 0
    for one in part.body:
        said = [
            each.value
            for each in ast.walk(one)
            if isinstance(each, ast.Constant) and isinstance(each.value, str)
        ]
        if is_note(one):
            lines.append(f"    {said[0]!r}\n")
            continue
        # In the order of `ast.walk`: the words, the encoding, the path.
        if not isinstance(one, ast.Assert) or len(said) != 3 or said[2] not in about:
            return ""
        test = one.test
        apart = isinstance(test, ast.Compare) and isinstance(test.ops[0], ast.NotIn)
        file = f'Path({said[2]!r}).read_text(encoding="utf-8")'
        lines.append(f"    assert {said[0]!r} {'not in' if apart else 'in'} {file}\n")
        asserts += 1
    heads = (f"def {part.name}():\n", f"def {part.name}() -> None:\n")
    exact = asserts > 0 and ast.dump(part) in [shape_of(head + "".join(lines)) for head in heads]
    return part.name if exact else ""


def along(change: Change, on_list: set[str], about: set[str]) -> set[str]:
    """The tests that came along with a text, in a new file or added to an old one."""
    if change.after is None:
        raise FullError(f"a test file was taken away: {change.path}")
    text = text_of(change.after)
    names, now = tests_in(change.path, text)
    if not names or len(names) != len(set(names)):
        raise FullError(f"its tests can't be counted: {change.path}")
    missing = [name for name in names if name not in on_list]
    if missing:
        raise FullError(f"not on the list of tests that read texts: {missing[0]}")
    before, used = [PATH_IMPORT], {"Path"}
    if change.before is not None:
        old = text_of(change.before)
        before, used = tests_in(change.path, old)[1], names_in(old)
        if PATH_IMPORT not in before:
            raise FullError(f"a test was added where Path isn't pathlib's: {change.path}")
    left, came = [], set()
    for part, shape in zip(ast.parse(text.encode()).body, now, strict=True):
        if shape in before:
            left.append(shape)
        elif (name := only_looks(part, about)) and name not in used:
            came.add(f"{change.path}::{name}")
        elif not (change.before is None and is_note(part)):
            raise FullError(f"more than a test that looks for words: {change.path}")
    # Without the added tests, what's left has to be the old file, in its old order.
    if left != before:
        raise FullError(f"a test was changed, not only added: {change.path}")
    return came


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


def new_reads(base: str, head: str, path: str) -> list[Any]:
    """The entries that came with the change. An older one read the text of another change."""
    before, after = (record(at(commit, path), path)["reads"] for commit in (base, head))
    return after[len(before) :]


# --- the answer ------------------------------------------------------------------------------------


class Machinery(HTMLParser):
    """Every part of a text that does more than hold words: see PLAIN_TAGS. All that stands inside
    such a part belongs to it, words included: the words of a link, a title or a hidden part.
    `looks` is what has to stay of the plain tags: their attributes (`LOOKED_FOR`), those that no
    writer adds (`WRITERS_TAGS`), and each that is empty or has no beginning or end."""

    def __init__(self, *, drawing: bool) -> None:
        super().__init__(convert_charrefs=False)  # so a `<` in the words is one in the file
        self.drawing = drawing
        self.looks: list[tuple[str, str, str | None]] = []
        self.parts: list[object] = []
        self.open: list[tuple[str, bool]] = []  # the tags around this place, and which aren't plain
        self.empty: list[bool] = []  # for each of them, whether it has held no words so far

    def inside(self) -> bool:
        return any(odd for _, odd in self.open)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        odd = [
            (name, value)
            for name, value in attrs
            if name not in PLAIN_ATTRIBUTES
            or (name != "xmlns" and re.search(r"[:\\]|url", value or "", re.I))
        ]
        plain = tag in PLAIN_TAGS and not odd
        self.looks += [
            (tag, name, value) for name, value in attrs if name in LOOKED_FOR or not self.drawing
        ]
        if not self.drawing and tag not in WRITERS_TAGS:
            self.looks.append((tag, "begins", None))
        if not plain or self.inside():
            self.parts.append((tag, attrs))
        if tag not in VOID:
            self.open.append((tag, not plain))
            self.empty.append(True)

    def handle_endtag(self, tag: str) -> None:
        if tag not in PLAIN_TAGS or self.inside():
            self.parts.append(f"/{tag}")
        names = [name for name, _ in self.open]
        if tag not in names:
            self.looks.append((tag, "ends nothing", None))
            return
        last = len(names) - 1 - names[::-1].index(tag)
        self.looks += [(name, "has no end", None) for name in names[last + 1 :]]
        if self.empty[last] and (not self.drawing or tag in ("text", "tspan")):
            self.looks.append((tag, "is empty", None))
        if not self.drawing and tag not in WRITERS_TAGS:
            self.looks.append((tag, "ends", None))
        del self.open[last:], self.empty[last:]

    def close(self) -> None:
        super().close()
        self.looks += [(name, "has no end", None) for name, _ in self.open]

    def handle_data(self, data: str) -> None:
        if self.inside() or "<" in data:
            self.parts.append(data)
        if has_words(data):
            self.empty = [False] * len(self.empty)

    def handle_decl(self, decl: str) -> None:
        if decl.lower() != "doctype html":
            self.parts.append(("declaration", decl))

    def handle_comment(self, data: str) -> None:
        self.parts.append(("comment", data))

    def handle_pi(self, data: str) -> None:
        self.parts.append(("instruction", data))

    def unknown_decl(self, data: str) -> None:
        self.parts.append(("declaration", data))


def blanks(text: str) -> list[str]:
    """What stands in braces, which a program may fill in or run. When they don't match, all from
    the first to the last."""
    found, depth, start = [], 0, 0
    for brace in re.finditer(r"[{}]", text):
        if brace[0] == "{":
            start = start if depth else brace.start()
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                found.append(text[start : brace.end()])
        if depth < 0:
            break
    if depth:
        every = [brace.start() for brace in re.finditer(r"[{}]", text)]
        return [text[every[0] : every[-1] + 1]]
    return found


def nobody_sees(text: str) -> bool:
    """Whether a text holds a letter that isn't there to be seen, or that is drawn over another: it
    can hide words, strike them out or turn them around. An accent is part of its letter. So does a
    line end that only some programs know."""
    return any(
        one not in "\n\t\ufe0f"
        and (unicodedata.category(one)[0] in "CM" or unicodedata.category(one) in ("Zl", "Zp"))
        for one in unicodedata.normalize("NFC", html.unescape(text))
    )


def enclosed(text: str) -> list[str]:
    """What stands between the marks of `AROUND`, from the first to the last, over every line. A
    beginning without an end takes the rest with it."""
    found = []
    for begins, ends in AROUND:
        first, last = text.find(begins), text.rfind(ends)
        if first >= 0:
            found.append(text[first : last if last > first else len(text)])
    return found


def after_start(line: str) -> str:
    return LINE_START.sub("", line, count=1) if LINE_START.match(line) else line


def opens(text: str) -> str:
    """The fence that a line begins with, when it can open an example: after one of backticks no
    other backtick may come."""
    found = FENCE.match(text)
    return found[1] if found and (found[1][0] == "~" or "`" not in text[found.end() :]) else ""


def closes(text: str, fence: str) -> bool:
    found = FENCE.fullmatch(text.strip())
    return found is not None and found[1].startswith(fence)


def between_fences(lines: list[str]) -> set[int]:
    """The lines of examples between two fences, wherever in the line a fence begins. One that isn't
    closed goes on to the end."""
    code, fence = set(), ""
    for here, line in enumerate(lines):
        if fence:
            code.add(here)
            fence = "" if closes(line.lstrip(" \t>|"), fence) else fence
        elif fence := opens(after_start(line)):
            code.add(here)
    return code


def set_in(lines: list[str], *, lazy: bool) -> set[int]:
    """The lines of examples by where they stand, as Markdown's own rules have it: set in by four
    blanks or more, counted from the words of the list's item they belong to, or between two fences
    that end with the item or the quote they stand in. What is quoted is read by itself. Words that
    are set in right under a line of words only go on with it. With `lazy`, so do words that aren't
    set in as the item above them is, or that no longer have the mark of the quote above them."""
    code: set[int] = set()
    items: list[int] = []  # where the words of each item around this line begin
    quoted: dict[int, str] = {}
    fence, fence_at, goes_on, of_quote = "", 0, False, False

    def quote_ends() -> None:
        if quoted:
            places = list(quoted)
            code.update(places[one] for one in set_in(list(quoted.values()), lazy=lazy))
            quoted.clear()

    for here, written in enumerate(lines):
        line = written.expandtabs(4)
        at_ = len(line) - len(line.lstrip())
        if fence and (not line.strip() or at_ >= fence_at):
            code.add(here)
            fence = "" if at_ < fence_at + 4 and closes(line, fence) else fence
            continue
        fence = ""
        above = lines[here - 1].strip() if here else ""
        if not line.strip():
            quote_ends()
            if items and above and ITEM.fullmatch(f" {above.split()[-1]}"):
                items.pop()  # an item without words ends at the first empty line
            goes_on = of_quote = False
            continue
        held = [one for one in items if one <= at_]
        deep = at_ >= (held[-1] if held else 0) + 4
        left = (goes_on and len(held) < len(items)) or of_quote
        if lazy and left and (deep or not BEGINS_PART.match(line)):
            if of_quote:
                quoted[here] = line.strip()
            continue
        if len(held) < len(items):
            quote_ends()  # a quote ends with the item that it stands in
        # Under words, a list begins only with its first number, and a lone `-` makes a heading.
        under = goes_on or re.match(r".*\||\[[^\]]*\]:", above) is not None
        under = under and len(held) == len(items) and not (lazy and of_quote)
        under = under or (not lazy and above != "" and line.strip() == "-")
        none = ACROSS.match(line) or (under and NO_ITEM.match(line))
        items, of_quote = held, False
        while not none and (item := ITEM.match(line)) and at_ < (items[-1] if items else 0) + 4:
            far = len(item[2])
            items.append(item.end(1) + (far if 0 < far < 5 and item.end() < len(line) else 1))
            line = " " * items[-1] + line[items[-1] :]
            at_, goes_on = len(line) - len(line.lstrip()), False
        words = line.strip()
        if at_ >= (items[-1] if items else 0) + 4:
            code |= set() if goes_on else {here}
        elif words.startswith(">"):
            quoted[here] = re.sub(r"^\s*> ?", "", line)
            goes_on, of_quote = False, re.match(r" {0,3}\S", quoted[here]) is not None
            continue
        elif fence := opens(words):
            code.add(here)
            fence_at, goes_on = items[-1] if items else 0, False
        else:
            goes_on = bool(words) and not ENDS_WORDS.match(words)
        quote_ends()
    quote_ends()
    return code


def without_code(text: str) -> tuple[str, list[str]]:
    """A Markdown document without its examples of code, and each of their lines. Somebody may run
    an example, and some site builders do. They don't agree on where one begins, so a line that is
    code in any of three ways to read it (`between_fences`, and `set_in` twice) is code."""
    lines = text.split("\n")
    code = between_fences(lines) | set_in(lines, lazy=False) | set_in(lines, lazy=True)
    words = ["" if here in code else line for here, line in enumerate(lines)]
    return "\n".join(words), [line for here, line in enumerate(lines) if here in code]


def more_than_words(text: str) -> list[str]:
    """The lines of a document that hold anything but words and a writer's marks, each whole. Its
    links and its letters written as `&…;` are kept by themselves, so they don't count here. Two
    lines of nothing but other marks keep all that stands between the first and the last of them."""

    def space(found: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", found[0])

    kept, marks = [], []
    lines = text.split("\n")
    rest = ODD.sub(space, LINKS.sub(space, text)).split("\n")
    for here, (line, words) in enumerate(zip(lines, rest, strict=True)):
        alone = "=" in line and (here == 0 or not lines[here - 1].strip())  # under no heading
        if RULER.fullmatch(line) and "::" not in line and not alone:
            continue
        begins = after_start(line)
        if (
            not BEGINS.match(begins)
            or RUNS.match(begins)
            or NOT_A_WRITERS.search(after_start(words))
            or MARKED_WORD.search(LEADS.sub(" ", line))
        ):
            kept.append(line.strip())
            if not re.search(r"\w", line):
                marks.append(here)
    return kept + (lines[marks[0] : marks[-1]] if marks else [])


def machinery(text: str, kind: str = ".md") -> list[Any]:
    """A document's settings, the attributes that have to stay, its links, and what in it isn't
    plain words or shapes, in order."""
    without = ADDRESS_TAG.sub(" ", text)
    if re.search(r"<[A-Za-z/!?]", WHOLE_TAG.sub(" ", without)):
        raise FullError("a tag in a text isn't whole")
    parser = Machinery(drawing=kind == ".svg")
    parser.feed(without)
    parser.close()
    front = FRONT.match(text)
    if not front and re.match(r"\s*(---|\+\+\+)", text.lstrip("\ufeff")):
        raise FullError("the settings at the top of a text can't be read")
    at_the_top = FRONT_WORDS.sub(r"\1", front.group(1)).splitlines() if front else []
    said = said_in(text)
    said, code = without_code(said) if kind == ".md" else (said, [])
    marks = [*LINKS.findall(said), *(one[0] for one in ODD.finditer(said)), *more_than_words(said)]
    return [at_the_top, parser.looks, *code, *marks, *blanks(text), *enclosed(text), *parser.parts]


def said_in(text: str) -> str:
    """A document without its tags and the settings at its top."""
    front = FRONT.match(text)
    return WHOLE_TAG.sub(" ", text[front.end() :] if front else text)


def document(change: Change) -> None:
    """Only the words and the plain shapes of a document may change. One that was taken away or
    emptied may be missed by a page or a program that opens it by its name. Nothing that a script
    or a style can look for may come with a new one."""
    if change.after is None:
        raise FullError(f"a document was taken away: {change.path}")
    kind = PurePosixPath(change.path).suffix
    if kind in PICTURES:
        return
    text = text_of(change.after)
    if nobody_sees(text):
        raise FullError(f"a text holds letters that nobody sees: {change.path}")
    if kind != ".svg" and not has_words(said_in(text)):
        raise FullError(f"a document without words: {change.path}")
    after = machinery(text, kind)
    if change.before is not None:
        same = machinery(text_of(change.before), kind) == after
    else:
        same = (
            after[2:] == []
            and all(name != "class" for _, name, _ in after[1])
            and all(value == DRAWING for _, name, value in after[1] if name == "xmlns")
            and set(after[0]) <= {"title", "summary", "description"}
        )
    if not same:
        raise FullError(f"a setting, a link or a program changed in a text: {change.path}")


def news_lines(blob: str, path: str) -> list[dict[str, Any]]:
    """A What's new file's lines, each a flat map."""
    try:
        data = json.loads(text_of(blob), object_pairs_hook=no_key_twice)
    except ValueError:
        raise FullError(f"not JSON: {path}") from None
    if not isinstance(data, list) or not all(
        isinstance(line, dict) and all(isinstance(one, str) for one in line.values())
        for line in data
    ):
        raise FullError(f"not a list of news: {path}")
    return data


def rest_of(line: dict[str, str]) -> dict[str, str | None]:
    """A line without the words of its sentences. That it has each of them stays."""
    return {key: None if key in SENTENCES else value for key, value in line.items()}


def news(change: Change, base: str, folder: str) -> None:
    """Only the sentences of a What's new file are words (`SENTENCES`). The rest, such as the kind
    of news and who sees it, has to stay. In a new file, each line has to have exactly the keys and
    the rest of one line that main already has, and no sentence may be empty."""
    if change.after is None:
        raise FullError(f"a What's new file was taken away: {change.path}")
    after = news_lines(change.after, change.path)
    if change.before is not None:
        if not same_words_shape(news_lines(change.before, change.path), after, SENTENCES):
            raise FullError(f"more than a sentence changed: {change.path}")
        return
    known: list[dict[str, str | None]] = []
    how = ("--full-tree", "-r", "-z", "--name-only")
    for path in git("ls-tree", *how, base, "--", folder).decode().split("\0"):
        if WHATS_NEW_NAME.fullmatch(path.removeprefix(folder)):
            known += map(rest_of, news_lines(f"{base}:{path}", path))
    said = [value for line in after for key, value in line.items() if key in SENTENCES]
    if (
        not said
        or not all(
            ONLY_WORDS.fullmatch(one) and has_words(one) and not BLANK.search(one) for one in said
        )
        or not all(rest_of(line) in known for line in after)
    ):
        raise FullError(f"more than sentences in a new What's new file: {change.path}")


def bare(text: str) -> str:
    """A text as the lists of words have it: small letters, no accents, no letters nobody sees,
    one blank between words."""
    letters = unicodedata.normalize("NFKD", text)
    seen = (one for one in letters if unicodedata.category(one) not in ("Mn", "Cf"))
    return " ".join("".join(seen).split()).lower()


def in_one_piece(text: str) -> str:
    """The text with each table and each list as one paragraph, from the innermost out: a cell
    belongs to its column's name, and an item to the one it stands under."""
    while HELD.search(text):
        text = HELD.sub(lambda held: f"\n\n{' '.join(BLOCKS.sub(' ', held[2]).split())}\n\n", text)
    return text


def unnumbered(text: str) -> str:
    """The text without the numbers of its lists and headings, which change when a line is added.
    Only a number that counts on from the one before is such a number: any other is a value."""
    lines: list[str] = []
    last: dict[str, int] = {}
    for line in text.split("\n"):
        found = re.match(r"([ \t>]*(?:#{1,6} )?)(\d{1,3})[.)][ \t]", line)
        if found and int(found[2]) in (1, last.get(found[1], 0) + 1):
            last[found[1]] = int(found[2])
            line = found[1] + line[found.end() :]
        lines.append(line)
    return "\n".join(lines)


def paragraphs(text: str, between: str) -> list[str]:
    """A text's paragraphs without tags and marks; `between` stands where one was. Each comes with
    what it belongs to: the headings over it, a line in bold letters included, and the last line
    before it that ends in a colon."""
    if front := FRONT.match(text):
        said = (
            f"{'# ' if name == 'title' else ''}{words}"
            for name, words in FRONT_WORDS.findall(front.group(1))
        )
        text = "\n\n".join(said) + "\n\n" + text[front.end() :]
    text = unnumbered(text)
    text = re.sub(r"\n\s*\n(?=[ \t]+\S)", "\n", text)  # what is set in belongs to what it follows
    text = in_one_piece(text)
    text = BOLD_LINE.sub(r"\n\n####### \1\n\n", BOLD_TAG.sub(r"\n\n####### \2\n\n", text))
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
            yield from leaves(value, f"{keys} {KEY_WORDS.sub(' ', key)}")
    elif isinstance(data, list):
        for value in data:
            yield from leaves(value, keys)
    else:
        yield keys, data


def parts(blob: str | None, path: str, between: str, *, whole: bool) -> list[str]:
    """The pieces in which a text is compared. `whole` keeps a What's new file's sentences in one
    piece, so its title and its text are seen together."""
    if blob is None:
        return []
    text = text_of(blob)
    if PurePosixPath(path).suffix != ".json":
        return paragraphs(text, between)
    if whole:
        said = (line[key] for line in news_lines(blob, path) for key in line if key in SENTENCES)
        found = [" ".join(said)]
    else:
        try:
            found = [f"{keys} {value}" for keys, value in leaves(json.loads(text))]
        except ValueError:
            raise FullError(f"not JSON: {path}") from None
    return [" ".join(paragraphs(one, between)) for one in found]


def looks(blob: str | None) -> list[str]:
    """What can hide words or strike them out without changing one: a tag with an attribute, or one
    that does it by itself."""
    tags = ANY_TAG.findall(text_of(blob) if blob else "")
    return [tag for tag in tags if "=" in tag or re.match(r"</?(s|small|sub|sup)\b", tag, re.I)]


def words_changed(change: Change, *, whole: bool) -> Iterator[str]:
    """The whole paragraphs that a text lost or gained. When one only moved, everything between the
    first and the last change, since either side of a move may be the one that matters. When the
    looks changed, every paragraph. All of it twice, because a tag can stand in the middle of a
    word or between two."""
    other_looks = looks(change.before) != looks(change.after)
    for between in ("", " "):
        before = parts(change.before, change.path, between, whole=whole)
        after = parts(change.after, change.path, between, whole=whole)
        if other_looks:
            yield from before
            yield from after
            continue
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
        f"{change.path}/".startswith(f"{one.rstrip('/')}/") for one in chosen["never_short"]
    ):
        raise FullError(f"it needs more than a reader: {change.path}")
    path = PurePosixPath(change.path)
    if FOR_AGENTS.fullmatch(path.name) or any(
        part.startswith(".") or part.lower() in AGENT_FOLDERS for part in path.parts
    ):
        raise FullError(f"agents may obey it: {change.path}")
    if path.suffix in PICTURES:
        return
    for paragraph in words_changed(change, whole=is_whats_new(change.path, chosen)):
        if value := VALUES.search(paragraph):
            raise FullError(f'a changed paragraph holds "{value.group(0)}": {change.path}')
        found = (
            SENSITIVE_WORDS.search(paragraph)
            or OPERATING_WORDS.search(paragraph)
            or (product and SIGN_IN_WORDS.search(paragraph))
        )
        if found:
            raise FullError(f'a changed paragraph says "{found.group(0)}": {change.path}')
        # Some letters of another alphabet look like ours, and no list of words would find them.
        if any(one.isalpha() and "LATIN" not in unicodedata.name(one, "") for one in paragraph):
            raise FullError(f"letters that the lists of words don't know: {change.path}")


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
            if any(
                isinstance(entry, dict) and entry.get("full_tests", False) is not False
                for entry in new_reads(base, head, path)
            ):
                raise FullError("a reader asks for the full tests")
        elif path == list_path:
            pass  # looked at below, with the tests that came along
        elif path.startswith(folder) and re.fullmatch(r"test_\w+\.py", PurePosixPath(path).name):
            tests.append(change)
        elif is_document(path, chosen):
            document(change)
            sensitive(change, chosen, product=False)
            found.append(change)
        elif is_whats_new(path, chosen):
            news(change, base, chosen["whats_new"])
            sensitive(change, chosen, product=True)
            found.append(change)
        elif path in chosen["words"]:
            word_list(change)
            sensitive(change, chosen, product=True)
            found.append(change)
        elif path.endswith(".tsx") and any(path.startswith(one) for one in chosen["pages"]):
            page(change)
            sensitive(change, chosen, product=True)
            found.append(change)
        else:
            raise FullError(f"not a text: {path}")
    if not found:
        raise FullError("no text changed")
    before, now = (set(listed(at(commit, list_path))) for commit in (base, head))
    if not before:
        raise FullError(f"there is no list of the tests that read texts: {list_path}")
    came = {
        name for change in tests for name in along(change, now, {one.path for one in found})
    }
    if now != before | came:
        raise FullError(f"the list changed by more than the tests that came along: {list_path}")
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
    # By the letters alone, so a name written another way is still the same one.
    writer, reader = (re.sub(r"[^a-z]", "", bare(entry[name])) for name in ("written_by", "read_by"))
    return when.tzinfo is not None and entry["read_by"] in READERS and writer != reader


def unread(found: list[Change], reads: list[Any]) -> list[str]:
    """The texts that nobody has read as they are now."""
    whole = [entry["files"] for entry in reads if counts(entry)]
    return [
        change.path
        for change in found
        if not any(change.path in files and files[change.path] == change.after for files in whole)
    ]


# --- the commands -----------------------------------------------------------------------------------


def one_line(text: str) -> str:
    """A file's name may hold a line break, and what is printed goes into a workflow."""
    return re.sub(r"[\x00-\x1f\x7f\x85\u2028\u2029]", "?", text)


def decide(base: str, head: str) -> int:
    try:
        found, _ = texts(base, head)
        answer, reason = "true", f"only text that people read, {len(found)} files"
    except Exception as why:  # whatever went wrong, the full tests run
        answer, reason = "false", str(why) or type(why).__name__
    print(f"short={answer}")
    print(f"reason={one_line(reason)}")
    return 0


def read(base: str, head: str) -> int:
    try:
        found, chosen = texts(base, head)
    except GitError:
        raise  # red, as any other error is: a text nobody has read could be behind it
    except FullError as why:  # the rule looked, and `decide` says "full"
        print(f"an ordinary change, which needs no read here: {one_line(str(why))}")
        return 0
    path = chosen["reads"]
    missing = unread(found, new_reads(base, head, path))
    for one in missing:
        print(f"::error::nobody has read this text as it is now: {one_line(one)}")
    if missing:
        print(f"The technical writer reads it, or the design critic if the technical writer wrote "
              f"it, and adds the read to {path}.")
        return 1
    print(f"all {len(found)} texts were read as they are now")
    return 0


def the_list(base: str, head: str) -> tuple[list[str], list[str]]:
    """The tests on the project's list, and those of them that don't exist."""
    names = listed(at(head, settings(base)["tests"]["list"]))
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


def tests(base: str, head: str) -> int:
    names, gone = the_list(base, head)
    for name in gone:
        print(f"::error::on the list of tests that read texts, but not there: {name}")
    if not names:
        print("::error::the list of tests that read texts is empty")
    if gone or not names:
        return 1
    print("\n".join(names))
    return 0


def ran(base: str, head: str, report: str) -> int:
    """A skipped test read nothing, so it counts as one that didn't run."""
    names, _ = the_list(base, head)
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
            return tests(args.base, args.head)
        return ran(args.base, args.head, args.report)
    except (FullError, SyntaxError, OSError, ElementTree.ParseError) as why:
        print(f"::error::{why}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
