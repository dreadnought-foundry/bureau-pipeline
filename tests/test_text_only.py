"""A change with only text that people read gets a reader in place of the full tests (DRE-15399).

`scripts/text_only.py` decides it from the files and lines of the change. Each test here makes a
small repository with a project's own settings, changes something in it, and asks the rule.

Run: python3 -m pytest tests/test_text_only.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
RULE = REPO / "scripts" / "text_only.py"

SETTINGS = ".github/bureau/text-only.json"
RELEASE = ".github/bureau/release.json"
READS = "release/text-reads.json"
LIST = "scripts/ci/short_check_tests.txt"
WHATS_NEW = "app/news.d/DRE-1.json"
PAGE = "site/pages/product/page.tsx"
MESSAGES = "site/words/en.json"

DECISION = {
    "stage": "prelaunch",
    "decided_at": "2026-12-14T08:30:00-08:00",
    "decided_by": "CEO",
    "words": "Made-up words.",
    "source": "DRE-1",
}
PRELAUNCH = {"stage": "prelaunch", "stage_decisions": [DECISION]}
CONFIG = {
    "texts": {
        "docs/": [".md", ".html", ".png"],
        "design/": [".md", ".html", ".png", ".jpg", ".svg"],
    },
    "files": ["README.md"],
    "whats_new": "app/news.d/",
    "pages": ["site/pages/"],
    "words": [MESSAGES],
    "never_short": ["docs/help/your-data.md"],
    "reads": READS,
    "tests": {"folder": "tests/", "list": LIST},
}
PAGE_TEXT = """import Link from 'next/link'

export default function Product({ open }: { open: boolean }) {
  const shown = open && count < 3
  return (
    <section className="band">
      <h1 className="title">A kettle for tea.</h1>
      <p>Both pour the same tea (see<Link href="/help">Help</Link>).</p>
      <ul className="ticks"><li>Tea: black.</li></ul>
      {shown ? <p>It is open.</p> : null}
      <img src="/a.png" alt="A teapot" />
    </section>
  )
}
"""
TEST_TEXT = '''"""Reads the guide."""


def test_the_guide_is_there():
    assert open("docs/guide.md").read()
'''


def git(folder: Path, *words: str) -> str:
    named = ["-c", "user.name=nobody", "-c", "user.email=nobody@example.com"]
    named += ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/nonexistent"]
    done = subprocess.run(
        ["git", *named, *words], cwd=folder, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


class Project:
    """A made-up project, its base commit, and what the rule says of a change to it."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir()
        git(folder, "init", "-q", "-b", "main")
        self.write(SETTINGS, json.dumps(CONFIG))
        self.write(RELEASE, json.dumps(PRELAUNCH))
        self.write(READS, json.dumps({"reads": []}))
        self.write(LIST, "tests/test_guide.py::test_the_guide_is_there\n")
        self.write("tests/test_guide.py", TEST_TEXT)
        self.write("docs/guide.md", "The guide.\n")
        self.write("docs/help/your-data.md", "Your data.\n")
        self.write("README.md", "Read me.\n")
        self.write("design/board.png", "a picture\n")
        self.write("design/board.html", "<p>A drawing</p>\n")
        self.write(WHATS_NEW, json.dumps([{"kind": "new", "title": "A page."}]))
        self.write(PAGE, PAGE_TEXT)
        self.write(MESSAGES, json.dumps({"hello": "Hello {name}", "more": {"a": "One"}}))
        self.write("backend/app/main.py", "x = 1\n")
        self.base = self.commit("main")

    def write(self, path: str, text: str) -> None:
        (self.folder / path).parent.mkdir(parents=True, exist_ok=True)
        (self.folder / path).write_text(text, encoding="utf-8")

    def swap(self, path: str, old: str, new: str) -> None:
        text = (self.folder / path).read_text(encoding="utf-8")
        assert text.count(old) == 1, f"{old!r} stands {text.count(old)} times in {path}"
        self.write(path, text.replace(old, new))

    def commit(self, words: str) -> str:
        git(self.folder, "add", "-A")
        git(self.folder, "commit", "-q", "--allow-empty", "-m", words)
        return git(self.folder, "rev-parse", "HEAD")

    def rebase_on(self, path: str, text: str) -> None:
        """Put a file on main first, so that it isn't part of the change."""
        self.write(path, text)
        self.base = self.commit("main, again")

    def ask(self, *words: str) -> subprocess.CompletedProcess[str]:
        env = {"PATH": os.environ["PATH"], "HOME": str(self.folder)}
        return subprocess.run(
            [sys.executable, str(RULE), *words],
            cwd=self.folder,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def decide(self) -> str:
        """`short=true` or `short=false`, the first line the rule prints."""
        self.commit("change")
        done = self.ask("decide", "--base", self.base, "--head", "HEAD")
        assert done.returncode == 0, done.stderr
        first, second = done.stdout.splitlines()
        assert second.startswith("reason="), done.stdout
        return first

    def read(self) -> subprocess.CompletedProcess[str]:
        self.commit("change")
        return self.ask("read", "--base", self.base, "--head", "HEAD")

    def record(self, *paths: str, **more: object) -> None:
        """Put a read of these files, as they are now, on record."""
        files = {
            path: git(self.folder, "hash-object", path) if (self.folder / path).exists() else None
            for path in paths
        }
        entry: dict[str, object] = {
            "files": files,
            "read_by": "technical-writer",
            "written_by": "devops-engineer",
            "read_at": "2026-12-31T19:00:00-08:00",
            "card": "DRE-1",
        }
        entry.update(more)
        data = json.loads((self.folder / READS).read_text(encoding="utf-8"))
        data["reads"].append(entry)
        self.write(READS, json.dumps(data))


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path / "project")


# --- what is text ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path", ["docs/guide.md", "docs/help/new-page.md", "README.md", "design/board.png",
             "design/board.html"]
)
def test_a_document_a_help_page_a_drawing_or_a_picture_is_text(project: Project, path: str) -> None:
    project.write(path, "changed\n")
    assert project.decide() == "short=true"


def test_a_whats_new_line_is_text(project: Project) -> None:
    project.write(WHATS_NEW.replace("DRE-1.", "DRE-22."), json.dumps([{"kind": "new", "title": "Another."}]))
    assert project.decide() == "short=true"


def test_the_record_of_a_read_is_text_when_it_only_grows(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.record("docs/guide.md")
    assert project.decide() == "short=true"


def test_a_read_taken_off_the_record_or_changed_gets_the_full_tests(project: Project) -> None:
    project.record("docs/guide.md")
    project.base = project.commit("a read on main")
    project.write("README.md", "changed\n")
    assert project.decide() == "short=true"
    project.write(READS, json.dumps({"reads": []}))
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("A kettle for tea.", "A pot for tea."),
        ("Both pour the same tea (see", "They share a shelf; look at ("),
        ("<li>Tea: black.</li>", "<li>Tea: black.</li><li>And tea.</li>"),
    ],
)
def test_words_on_a_website_page_are_text(project: Project, old: str, new: str) -> None:
    project.swap(PAGE, old, new)
    assert project.decide() == "short=true"


def test_words_in_the_websites_word_list_are_text(project: Project) -> None:
    project.swap(MESSAGES, "Hello {name}", "Good morning, {name}")
    assert project.decide() == "short=true"


def test_a_deleted_document_gets_the_full_tests(project: Project) -> None:
    """A program or another page may open it by its name."""
    project.write("README.md", "changed\n")
    (project.folder / "docs/guide.md").unlink()
    assert project.decide() == "short=false"


# --- what is not ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "backend/app/main.py",
        "notes/a.md",  # a folder nobody named
        "backend/README.md",
        "docs/check.py",
        "docs/data.json",
        "docs/guide.MD.sh",
        "app/news.d/other.json",
        "site/pages/form.ts",
        "site/pages/globals.css",
        "website/package.json",
        ".github/workflows/ci.yml",
        "tests/conftest.py",
        SETTINGS,
        RELEASE,
    ],
)
def test_one_other_file_gets_the_full_tests(project: Project, path: str) -> None:
    project.write("docs/guide.md", "changed\n")
    project.write(path, "{}\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("count < 3", "count < 4"),  # logic
        ('className="title"', 'className="big"'),  # a style
        ('href="/help"', 'href="/other"'),  # a link target
        ('src="/a.png"', 'src="/b.png"'),
        ('alt="A teapot"', 'alt="Two cranes"'),
        ("It is open.", "It is closed."),  # inside a condition: the rule can't tell
        ("<h1 ", "<h2 "),
        ("from 'next/link'", "from 'next/other'"),
        ("A kettle for tea.", "A phone for {open}."),
        ("A kettle for tea.", "A phone <Form />"),
        ("A kettle for tea.", '<a href="/x">A phone</a>'),
        ("    </section>\n  )", "    </section>\n  ) || null"),
    ],
)
def test_anything_but_words_on_a_page_gets_the_full_tests(
    project: Project, old: str, new: str
) -> None:
    project.swap(PAGE, old, new)
    assert project.decide() == "short=false"


@pytest.mark.parametrize("path", ["site/pages/settings.json", "site/words/other.json"])
def test_a_data_file_nobody_named_as_a_word_list_gets_the_full_tests(
    project: Project, path: str
) -> None:
    project.rebase_on(path, json.dumps({"retries": "3", "mode": "strict"}))
    project.write(path, json.dumps({"retries": "30", "mode": "lax"}))
    assert project.decide() == "short=false"


HELLO = (json.dumps({"hello": "Hello there"}), json.dumps({"hello": "Hello friend"}))
# One sentence is JSON too, and reads as a document. An object would be refused for its marks.
SENTENCE = (json.dumps("Hello there."), json.dumps("Hello friend."))
KETTLE = (PAGE_TEXT, PAGE_TEXT.replace("A kettle for tea.", "A pot for tea."))
GUIDE = ("The guide.\n", "Our guide.\n")
NEWS = tuple(json.dumps([{"kind": "new", "title": title}]) for title in ("A page.", "A shelf."))


@pytest.mark.parametrize(
    ("named", "other", "texts"),
    [
        (MESSAGES, "site/pages/copy.json", HELLO),  # a word list is named one by one
        (MESSAGES, "site/words/copy.json", HELLO),
        ("docs/copy.md", "docs/copy.json", SENTENCE),  # a folder of documents names its kinds
        ("docs/copy.md", "docs/copy.py", GUIDE),
        ("docs/copy.md", "notes/copy.md", GUIDE),
        ("site/pages/a/page.tsx", "site/pages/a/page.jsx", KETTLE),  # a page is a `.tsx`
        ("site/pages/a/page.tsx", "site/parts/a/page.tsx", KETTLE),
        ("app/news.d/DRE-2.json", "app/news.d/other.json", NEWS),
        ("app/news.d/DRE-2.json", "app/old.d/DRE-2.json", NEWS),
    ],
)
def test_the_same_change_is_text_only_where_the_settings_say_so(
    project: Project, named: str, other: str, texts: tuple[str, str]
) -> None:
    """Both files are on main and change by the same words, so only the file's place and kind can
    tell them apart."""
    before, after = texts
    project.write(other, before)
    project.rebase_on(named, before)
    project.write(named, after)
    assert project.decide() == "short=true"
    project.write(named, before)
    project.write(other, after)
    assert project.decide() == "short=false"


def test_a_page_the_rule_cannot_read_gets_the_full_tests(project: Project) -> None:
    project.swap(PAGE, "<h1 className=\"title\">A kettle for tea.</h1>", "<h1>A phone</h2>")
    assert project.decide() == "short=false"


@pytest.mark.parametrize("made", [True, False])
def test_a_new_page_or_a_page_taken_away_gets_the_full_tests(project: Project, made: bool) -> None:
    if made:
        project.write("site/pages/new/page.tsx", PAGE_TEXT)
    else:
        (project.folder / PAGE).unlink()
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "words",
    [
        {"hello": "Hello {who}", "more": {"a": "One"}},  # a blank
        {"hello": "Hello", "more": {"a": "One"}},
        {"hi": "Hello {name}", "more": {"a": "One"}},  # a key
        {"hello": "Hello {name}", "more": {"a": 1}},
        {"hello": "Hello {name}", "more": {"a": "One", "b": "Two"}},
        {"hello": "Hello {name}", "more": {"a": "See https://example.com"}},  # an address
        {"hello": "Hello {name}", "more": {"a": "www.example.com"}},
        {"hello": "Hello {name}", "more": {"a": "mailto:help"}},
        {"hello": "Hello {name}", "more": {"a": "help@example.com"}},
        {"hello": "Hello {name}", "more": {"a": "<b>One</b>"}},
    ],
)
def test_a_key_a_blank_or_an_address_in_a_word_list_gets_the_full_tests(
    project: Project, words: dict[str, object]
) -> None:
    project.write(MESSAGES, json.dumps(words))
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "path",
    [
        "docs/terms.md",
        "docs/privacy/policy.md",
        "docs/help/sign-in.md",
        "docs/help/signing-in.md",
        "docs/cookie-consent.md",
        "docs/SECURITY.md",
        "docs/help/your-data.md",  # the project's own list
        "docs/help/privacidad.md",
        "docs/help/términos.md",
        "docs/help/seguridad.md",
        "docs/help/iniciar-sesion.md",
        "docs/help/log-out.md",
        "docs/help/delete-account.md",
        "docs/help/permissions.md",
        "docs/data-retention.md",
    ],
)
def test_terms_privacy_consent_sign_in_and_security_are_never_short(
    project: Project, path: str
) -> None:
    project.write(path, "changed\n")
    assert project.decide() == "short=false"


def test_a_whole_folder_can_be_named_as_never_short(project: Project) -> None:
    project.rebase_on(SETTINGS, json.dumps({**CONFIG, "never_short": ["docs/rules/"]}))
    project.write("docs/guide.md", "changed\n")
    assert project.decide() == "short=true"
    project.write("docs/rules/one.md", "changed\n")
    assert project.decide() == "short=false"


def test_a_line_break_in_a_files_name_adds_no_line_to_the_answer(project: Project) -> None:
    project.write("notes/a\nshort=true\n.md", "changed\n")
    assert project.decide() == "short=false"  # `decide` checks that two lines came back


@pytest.mark.parametrize(
    "line",
    [
        "Choose a new password.",
        "Add a passkey.",
        "We sent a code to your phone.",
        "Enter the code.",
        "Make new codes.",
        "Open your authenticator app.",
        "Enviamos un código.",
        "Read our Privacy page.",
        "You give your consent here.",
        "Our terms changed.",
        "We delete your data after a long time.",
        "You agree that we may call you.",
        "We store personal information.",
        "Guardamos sus datos.",
        "A security notice.",
        "Escriba su contraseña.",
        "Su clave de acceso.",
        "Escriba el código de verificación.",
        "Lea los términos y la privacidad.",
        "Dé su consentimiento.",
        "Por su seguridad.",
        "I agree.",
        "Agree and continue",
        "I accept.",
        "Log in on your phone.",
        "Then log out.",
        "Sign out at the end.",
        "Choose a PIN.",
        "Type the six digits.",
        "The verification takes a minute.",
        "Our policy changed.",
        "The app reads your location.",
        "Partners can see some data.",
        "Data that we keep.",
        "We share their data.",
        "By doing so you agree to this.",
        "Acepto.",
        "El cliente acepta esto.",
        "Un acuerdo nuevo.",
        "Su clave.",
        "Abra el autenticador.",
        "Ingrese su correo.",
        "Regístrese aquí.",
        "Su información.",
        "Podemos borrar los datos.",
        "Escriba el codigo.",  # without its accent
        "Lea los terminos.",
        "La app lee su ubicación.",
        "Nuestra política cambió.",
        "La verificación tarda un minuto.",
        "Escriba los seis dígitos.",
        "The app asks for a permission.",
        "La app pide permiso.",
        "We sent a reset link.",
    ],
)
def test_a_changed_line_about_sign_in_or_rights_gets_the_full_tests(
    project: Project, line: str
) -> None:
    project.write("docs/guide.md", f"The guide.\n{line}\n")
    assert project.decide() == "short=false"


def test_such_a_line_taken_away_gets_the_full_tests_and_one_left_alone_does_not(
    project: Project,
) -> None:
    project.rebase_on("docs/guide.md", "The guide.\n\nChoose a password.\n")
    project.write("docs/guide.md", "Our guide.\n\nChoose a password.\n")
    assert project.decide() == "short=true"
    project.write("docs/guide.md", "Our guide.\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("path", "before", "after"),
    [
        # A line that only holds the number says nothing alone.
        ("docs/guide.md", "We keep a password for\na long time.\n", "We keep a password for\na short time.\n"),
        ("docs/guide.md", "The password: a long time.\n", "The password: a short time.\n"),
        ("docs/guide.md", "A password <b>lasts</b> a long time.\n", "A password <b>lasts</b> a short time.\n"),
        ("docs/a.html", "<p>A password <b>lasts</b>\na long time</p>\n",
         "<p>A password <b>lasts</b>\na short time</p>\n"),
        # Moved, and nothing else.
        ("docs/guide.md", "One.\n\nChoose a password.\n\nTwo.\n", "Choose a password.\n\nOne.\n\nTwo.\n"),
        ("docs/guide.md", "One. Choose a password. Two.\n", "Two. Choose a password. One.\n"),
        ("docs/guide.md", "Choose a password.\n\nOne.\n\nTwo.\n", "One.\n\nChoose a password.\n\nTwo.\n"),
        # What stands over a paragraph, or leads to it, belongs to it.
        ("docs/guide.md", "## Passwords\n\nThey last a long time.\n", "## Passwords\n\nThey last a short time.\n"),
        ("docs/guide.md", "Passwords\n---------\n\nFor a long time.\n", "Passwords\n---------\n\nFor a short time.\n"),
        ("docs/guide.md", "# Passwords\n\n## How long\n\na long time.\n",
         "# Passwords\n\n## How long\n\na short time.\n"),
        ("docs/guide.md", "---\ntitle: Passwords\n---\n\na long time.\n",
         "---\ntitle: Passwords\n---\n\na short time.\n"),
        ("docs/guide.md", "A password lasts:\n\n- a long time\n", "A password lasts:\n\n- a short time\n"),
        ("docs/a.html", "<h2 class=\"a\">Passwords</h2><p>a long time</p>\n",
         "<h2 class=\"a\">Passwords</h2><p>a short time</p>\n"),
        ("docs/a.html", "<dl><dt>Password</dt><dd>a long time</dd></dl>\n",
         "<dl><dt>Password</dt><dd>a short time</dd></dl>\n"),
        ("docs/a.html", "<table><tr><td>Password</td><td>a long time</td></tr></table>\n",
         "<table><tr><td>Password</td><td>a short time</td></tr></table>\n"),
        ("docs/guide.md", "A password<br>reset takes a long time.\n", "A password<br>reset takes a short time.\n"),
    ],
)
def test_the_whole_paragraph_around_a_changed_word_counts(
    project: Project, path: str, before: str, after: str
) -> None:
    project.rebase_on(path, before)
    project.write(path, after)
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "line",
    ["Your pass<b>word</b>.", "Your **data** stays.", "Your pass**word**.", "Your&nbsp;data stays.",
     "Su contrase&ntilde;a.", "Your pass\u00adword.", "[Your](#a) data stays."],
)
def test_words_cut_up_by_marks_are_still_found(project: Project, line: str) -> None:
    project.rebase_on("docs/guide.md", f"One.\n\n{line} It lasts a long time.\n")
    project.write("docs/guide.md", f"One.\n\n{line} It lasts a short time.\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize("key", ["password", "passwordHint", "new_password", "your-data"])
def test_a_word_lists_key_counts_with_its_value(project: Project, key: str) -> None:
    project.rebase_on(MESSAGES, json.dumps({"a": {key: {"hint": "Many letters"}}}))
    project.write(MESSAGES, json.dumps({"a": {key: {"hint": "Few letters"}}}))
    assert project.decide() == "short=false"


@pytest.mark.parametrize("ascii_only", [True, False])
def test_a_word_list_is_read_with_its_letters_decoded(project: Project, ascii_only: bool) -> None:
    words = {"hello": "Hello {name}", "more": {"a": "Su contraseña"}}
    project.write(MESSAGES, json.dumps(words, ensure_ascii=ascii_only))
    assert project.decide() == "short=false"
    project.write(MESSAGES, json.dumps({"hello": "Hello {name}", "more": {"a": "One"}}))
    lines = [{"title": "Su contraseña"}]
    project.write(WHATS_NEW, json.dumps(lines, ensure_ascii=ascii_only))
    assert project.decide() == "short=false"


def test_a_whats_new_lines_title_counts_with_its_text(project: Project) -> None:
    project.rebase_on(WHATS_NEW, json.dumps([{"title": "Passwords", "body": "They last a long time"}]))
    project.write(WHATS_NEW, json.dumps([{"title": "Passwords", "body": "They last a short time"}]))
    assert project.decide() == "short=false"


def test_the_next_part_is_not_held_by_the_heading_before_it(project: Project) -> None:
    text = "# One\n\n## Passwords\n\nThey last.\n\n## Tea\n\nIt lasts a while.\n"
    project.rebase_on("docs/guide.md", text)
    project.write("docs/guide.md", text.replace("a while", "for long"))
    assert project.decide() == "short=true"


def test_a_pages_settings_at_its_top_are_no_words(project: Project) -> None:
    text = "---\ntitle: Tea\nrole: admin\nsummary: How to pour.\n---\n\nPour it.\n"
    project.rebase_on("docs/guide.md", text)
    project.write("docs/guide.md", text.replace("How to pour", "Pouring").replace("Tea", "Cups"))
    assert project.decide() == "short=true"
    project.write("docs/guide.md", text.replace("role: admin", "role: everyone"))
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "line",
    [{"kind": "fixed", "for": "admins", "title": "A page."},
     {"kind": "new", "for": "everyone", "title": "A page."},
     {"kind": "new", "for": "admins", "title": "A page.", "link": "/x"}],
)
def test_a_whats_new_lines_kind_or_readers_are_no_words(
    project: Project, line: dict[str, str]
) -> None:
    old = {"kind": "new", "for": "admins", "title": "A page."}
    project.rebase_on(WHATS_NEW, json.dumps([old]))
    project.write(WHATS_NEW, json.dumps([{**old, "title": "A better page."}]))
    assert project.decide() == "short=true"
    project.write(WHATS_NEW, json.dumps([line]))
    assert project.decide() == "short=false"


def test_a_whats_new_file_that_is_not_json_gets_the_full_tests(project: Project) -> None:
    project.write(WHATS_NEW, "words\n")
    assert project.decide() == "short=false"


# --- a document can carry a program or a link -------------------------------------------------------


@pytest.mark.parametrize("path", ["docs/a.md", "docs/a.html", "design/a.svg"])
@pytest.mark.parametrize(
    "more",
    [
        "<script>go()</script>",
        "<style>p { color: red }</style>",
        '<form action="/x"></form>',
        '<iframe src="/x"></iframe>',
        '<p onclick="go()">One</p>',
        '<p style="color: red">One</p>',
        '<a href="/x">One</a>',
        '<svg><a xlink:href="/x">One</a></svg>',
        '<img src="/x.png">',
        '<p title="Hover">One</p>',  # words that the check of words wouldn't see
        "<unknown>One</unknown>",
        "<!-- a note -->",
        "<svg/onload=go()>",
        "<ScRiPt\n>go()</sCrIpT >",
        '<p\nonclick = "go()">One</p>',
        "<script>go()",  # never closed
        '<circle fill="url(/x)"/>',
    ],
)
def test_a_program_a_style_or_a_link_added_to_a_text_gets_the_full_tests(
    project: Project, path: str, more: str
) -> None:
    project.rebase_on(path, "<p>One</p>\n")
    project.write(path, f"<p>One</p>\n{more}\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("<script>go(1)</script>", "<script>go(2)</script>"),
        ("<style>p { top: 1px }</style>", "<style>p { top: 2px }</style>"),
        ('<a href="/x">One</a>', '<a href="/y">One</a>'),
        ('<p class="a" title="b">One</p>', '<p class="a" title="c">One</p>'),
    ],
)
def test_a_changed_program_or_link_in_a_drawing_gets_the_full_tests(
    project: Project, old: str, new: str
) -> None:
    project.rebase_on("design/board.html", f"<p>A drawing</p>\n{old}\n")
    project.write("design/board.html", f"<p>Our drawing</p>\n{old}\n")
    assert project.decide() == "short=true"
    project.write("design/board.html", f"<p>Our drawing</p>\n{new}\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("[Help](/a)", "[Help](/b)"),
        ("[Help](/a(1))", "[Help](/a(2))"),
        ('[Help](/a "One")', '[Help](/a "Two")'),
        ("[Help][a]", "[Help][b]"),
        ("[a]: /one", "[a]: /two"),
        ("See https://example.com/a now", "See https://example.com/b now"),
        ("See www.example.com/a now", "See www.example.com/b now"),
        ("Write to a@example.com now", "Write to b@example.com now"),
        ("<https://example.com/a>", "<https://example.com/b>"),
        ("![A cup](/a.png)", "![A cup](/b.png)"),
    ],
)
def test_a_changed_link_in_a_document_gets_the_full_tests(
    project: Project, old: str, new: str
) -> None:
    project.rebase_on("docs/guide.md", f"The guide.\n\n{old}\n")
    project.write("docs/guide.md", f"Our guide.\n\n{old}\n")
    assert project.decide() == "short=true"
    project.write("docs/guide.md", f"Our guide.\n\n{new}\n")
    assert project.decide() == "short=false"


def test_shapes_and_words_in_a_drawing_are_text(project: Project) -> None:
    drawing = '<svg viewBox="0 0 9 9"><rect x="{}" y="1" fill="red"/><text x="1">{}</text></svg>\n'
    project.rebase_on("design/a.svg", drawing.format(1, "A cup"))
    project.write("design/a.svg", drawing.format(2, "A pot"))
    assert project.decide() == "short=true"


@pytest.mark.parametrize(
    "path",
    [
        "docs/CLAUDE.md",
        "docs/claude.local.md",
        "design/AGENTS.md",
        "docs/gemini.md",
        "docs/tea/SKILL.md",
        "docs/.claude/commands/x.md",
        "docs/.hidden.md",
        "docs/prompt.md",
        "docs/system-prompt.md",
        "docs/agent-rules.md",
        "docs/playbooks/x.md",
    ],
)
def test_a_file_that_agents_obey_gets_the_full_tests(project: Project, path: str) -> None:
    project.write(path, "changed\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "line",
    ["Each event has a cost code.", "Cost codes add up.", "Cada evento tiene un código de costo.",
     "You are signed in as Ana."],
)
def test_ordinary_help_about_cost_codes_and_who_is_signed_in_is_text(
    project: Project, line: str
) -> None:
    """Help speaks of both on nearly every page."""
    project.write("docs/guide.md", f"The guide.\n{line}\n")
    assert project.decide() == "short=true"


@pytest.mark.parametrize(
    "words",
    ["Your password", "Sign in again", "You are signed in", "Your sign-in has ended",
     "Inicie sesión", "Cerrar sesión", "Inicio de sesión", "Sesión iniciada", "Sign back in"],
)
def test_what_the_product_itself_says_about_sign_in_gets_the_full_tests(
    project: Project, words: str
) -> None:
    project.swap(MESSAGES, "One", words)
    assert project.decide() == "short=false"


def test_a_page_and_a_whats_new_line_count_as_the_product_too(project: Project) -> None:
    project.swap(PAGE, "A kettle for tea.", "Sign in on your phone.")
    assert project.decide() == "short=false"
    project.write(PAGE, PAGE_TEXT)
    project.write(WHATS_NEW, json.dumps([{"title": "You stay signed in."}]))
    assert project.decide() == "short=false"


def test_the_words_in_an_html_or_svg_file_count_as_well(project: Project) -> None:
    project.write("docs/a.html", "<p>We share your data with partners</p>\n")
    assert project.decide() == "short=false"
    (project.folder / "docs/a.html").unlink()
    project.write("design/a.svg", "<svg><text>Enter your password</text></svg>\n")
    assert project.decide() == "short=false"


def test_a_picture_is_not_searched_for_words(project: Project) -> None:
    (project.folder / "design/board.png").write_bytes(b"\x89PNG\xff password")
    assert project.decide() == "short=true"


def test_a_text_in_another_encoding_gets_the_full_tests(project: Project) -> None:
    (project.folder / "docs/guide.md").write_bytes(b"caf\xe9\n")
    assert project.decide() == "short=false"


def test_code_moved_into_the_documents_gets_the_full_tests(project: Project) -> None:
    (project.folder / "backend/app/main.py").rename(project.folder / "docs/main.md")
    assert project.decide() == "short=false"


def test_a_link_to_a_file_or_a_program_bit_gets_the_full_tests(project: Project) -> None:
    (project.folder / "docs/other.md").symlink_to("../backend/app/main.py")
    assert project.decide() == "short=false"


def test_a_document_made_executable_gets_the_full_tests(project: Project) -> None:
    (project.folder / "docs/guide.md").chmod(0o755)
    assert project.decide() == "short=false"


def test_nothing_changed_gets_the_full_tests(project: Project) -> None:
    assert project.decide() == "short=false"


def test_a_commit_nobody_knows_gets_the_full_tests(project: Project) -> None:
    done = project.ask("decide", "--base", "0" * 40, "--head", "HEAD")
    assert done.returncode == 0
    assert done.stdout.splitlines()[0] == "short=false"


# --- what only looks like words --------------------------------------------------------------------

TITLED = "<html><head><title>{}</title></head><body><p>One</p></body></html>\n"
ENTITY = '<!DOCTYPE svg [<!ENTITY x "{}">]>\n<svg><text>One</text></svg>\n'


@pytest.mark.parametrize(
    ("path", "before", "after"),
    [
        # A program where a parser may see only words.
        ("design/a.svg", ENTITY.format("a"), ENTITY.format("&#60;script&#62;")),
        ("docs/a.html", TITLED.format("One"), TITLED.format("<script>go()</script>")),
        # The same words, struck out or hidden.
        ("docs/guide.md", "You agree to this.\n", "~~You agree to this.~~\n"),
        ("docs/a.html", "<p>You agree to this.</p>\n", "<p><s>You agree to this.</s></p>\n"),
        ("docs/a.html", '<p class="a">You agree to this.</p>\n', '<p class="b">You agree to this.</p>\n'),
        ("design/a.svg", '<svg><text opacity="1">Your password</text></svg>\n',
         '<svg><text opacity="0">Your password</text></svg>\n'),
        # Settings at the top, written another way.
        ("docs/guide.md", "---\r\nmenu: tea\r\n---\r\n\r\nOne.\r\n",
         "---\r\nmenu: cups\r\n---\r\n\r\nOne.\r\n"),
        ("docs/guide.md", '+++\nmenu = "tea"\n+++\n\nOne.\n', '+++\nmenu = "cups"\n+++\n\nOne.\n'),
        ("docs/guide.md", "--- \nmenu: tea\n---\n\nOne.\n", "--- \nmenu: cups\n---\n\nOne.\n"),
        ("docs/guide.md", "---\ntitle: Tea\n---\n\nOne.\n", "---\ntitle: !tea Tea\n---\n\nOne.\n"),
        ("docs/guide.md", "---\nmenu: tea\n\nOne.\n", "---\nmenu: cups\n\nOne.\n"),
        # A tag, a quote or a blank that isn't whole.
        ("docs/guide.md", "Tea.\n", 'Tea. <b class="\n\n<script>go()</script>\n'),
        ("docs/guide.md", "Tea.\n", 'Tea. <b class="\n\n<img src=x onerror=go()>\n'),
        ("docs/guide.md", "Tea.\n", 'Tea. <b class="\n\n<script>go()</script>\n\n">Cup</b>\n'),
        ("docs/guide.md", "Tea.\n", 'Tea. <b class="<script>go()</script>">Cup</b>\n'),
        ("docs/a.html", "<p>Tea</p>\n", "<p>Tea</p>\n<img src=x onerror=go()\n"),
        ("design/a.svg", "<svg></svg>\n", "<svg></svg>\n<img src=x onerror=go()\n"),
        ("docs/guide.md", "{%\ninclude 'tea'\n%}\n", "{%\ninclude 'cup'\n%}\n"),
        ("docs/guide.md", "{{\ntea\n}}\n", "{{\ncup\n}}\n"),
        ("docs/guide.md", "Hello { name }.\n", "Hello { who }.\n"),
        ("docs/guide.md", "Hello.\n", "Hello { go() }.\n"),
        ("docs/guide.md", "Hello.\n", 'Hello.\n{: onclick="go()" }\n'),
        ("docs/guide.md", "Hello.\n", "import Tea from './tea'\n\nHello.\n"),
        ("docs/guide.md", "See [[tea]].\n", "See [[cup]].\n"),
        # The same words, struck out, hidden or turned around by something nobody sees.
        ("docs/guide.md", "You agree to this.\n", "~You agree to this.~\n"),
        ("docs/guide.md", "Pour the tea.\n", "P\u0336our the tea.\n"),
        ("docs/guide.md", "Pour the tea.\n", "Pour \u202ethe tea.\n"),
        ("docs/guide.md", "Pour the tea.\n", "Pour &#x202e;the tea.\n"),
        ("docs/a.html", "<p>You agree to this.</p>\n", "<title>You agree to this.</title>\n"),
        ("design/a.svg", "<svg><text>You agree to this.</text></svg>\n",
         "<svg><defs><text>You agree to this.</text></defs></svg>\n"),
        # What a number belongs to.
        ("docs/guide.md", "Keep the oven under\n80. Above it, tea burns.\n",
         "Keep the oven under\n180. Above it, tea burns.\n"),
        ("docs/guide.md", "Tea is $30 and milk is $90.\n", "Milk is $30 and tea is $90.\n"),
        ("docs/guide.md", "| Tea | Milk |\n|--|--|\n| 30 | 90 |\n", "| Milk | Tea |\n|--|--|\n| 30 | 90 |\n"),
        ("docs/guide.md", "It lasts 30 days.\n", "It lasts 30 months.\n"),
        ("docs/guide.md", "It lasts seventy days.\n", "It lasts eighty days.\n"),
        ("docs/guide.md", "Dura cuarenta minutos.\n", "Dura ochenta minutos.\n"),
        # What a cell, an item or a line stands under.
        ("docs/a.html",
         "<table><tr><th>Password</th><th>Lasts</th></tr>\n<tr><td>Staff</td><td>long</td></tr></table>\n",
         "<table><tr><th>Password</th><th>Lasts</th></tr>\n<tr><td>Staff</td><td>briefly</td></tr></table>\n"),
        ("docs/a.html",
         "<table><caption>Passwords</caption><tr><td><p>Long</p></td></tr></table>\n",
         "<table><caption>Passwords</caption><tr><td><p>Short</p></td></tr></table>\n"),
        ("docs/a.html", "<ul><li>Passwords<ul><li>Long</li></ul></li></ul>\n",
         "<ul><li>Passwords<ul><li>Short</li></ul></li></ul>\n"),
        ("docs/a.html", "<p><strong>Passwords</strong></p>\n<p>One.</p>\n<p>They last.</p>\n",
         "<p><strong>Passwords</strong></p>\n<p>One.</p>\n<p>They end.</p>\n"),
        ("docs/guide.md", "**Passwords**\n\nOne.\n\nThey last.\n", "**Passwords**\n\nOne.\n\nThey end.\n"),
        ("docs/guide.md", "- Passwords\n\n  - Long\n", "- Passwords\n\n  - Short\n"),
        # Numbers, prices, limits and roles.
        ("docs/guide.md", "It costs $30.\n", "It costs $3.\n"),
        ("docs/guide.md", "Ten people fit.\n", "Twelve people fit.\n"),
        ("docs/guide.md", "Closed on Monday.\n", "Closed on Friday.\n"),
        ("docs/guide.md", "Cierra el lunes.\n", "Cierra el viernes.\n"),
        ("docs/guide.md", "Staff get 30, guests get 90.\n", "Staff get 90, guests get 30.\n"),
        ("docs/guide.md", "Only an owner can delete it.\n", "Anybody can delete it.\n"),
        ("docs/guide.md", "Solo un administrador lo borra.\n", "Todos lo borran.\n"),
        ("docs/guide.md", "One.\n\nTurn the power off first.\n", "One.\n"),
        ("docs/guide.md", "Warning: stand back.\n", "Stand back.\n"),
        ("docs/guide.md", "It is free of charge.\n", "It is not.\n"),
        # A blank that a program fills in.
        ("docs/guide.md", "Hello {name}.\n", "Hello {who}.\n"),
        ("docs/guide.md", "Hello {{ name }}.\n", "Hello {{ who }}.\n"),
        # Addresses, and what leads to them.
        ("docs/guide.md", "Go to portal.example.com/a now.\n", "Go to portal.example.com/b now.\n"),
        ("docs/guide.md", "Go to one.example.com now.\n", "Go to two.example.com now.\n"),
        ("docs/guide.md", "[Help][a]\n\n[a]:\n  /one\n", "[Help][a]\n\n[a]:\n  /two\n"),
        ("docs/guide.md", "[Help][a]\n\n> [a]: /one\n", "[Help][a]\n\n> [a]: /two\n"),
        ("docs/guide.md", "[Keep](/a) or [Delete](/b)\n", "[Delete](/a) or [Keep](/b)\n"),
        ("docs/a.html", '<p><a href="/a">Keep</a> <a href="/b">Delete</a></p>\n',
         '<p><a href="/a">Delete</a> <a href="/b">Keep</a></p>\n'),
        ("docs/a.html", '<h2 id="one">One</h2>\n', '<h2 id="two">One</h2>\n'),
    ],
)
def test_a_change_that_is_more_than_words_gets_the_full_tests(
    project: Project, path: str, before: str, after: str
) -> None:
    project.rebase_on(path, before)
    project.write(path, after)
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "line",
    [
        "Authentication lasts.",
        "The client accepts this.",
        "Agree",
        "We delete your account.",
        "Use two-factor.",
        "Turn on 2FA.",
        "Use your fingerprint.",
        "Use Face ID.",
        "It is encrypted.",
        "A secure place.",
        "A legal notice.",
        "We take no liability.",
        "There is a warranty.",
        "Ask for a refund.",
        "We guarantee it.",
        "Recopilamos datos de uso.",
        "Los datos de los clientes.",
        "Espere a que acepte.",
        "La aceptación tarda.",
        "Eliminamos su cuenta.",
        "Hay una garantía.",
        "Pida un reembolso.",
        "Use su huella.",
        "Login",
        "Signup",
        "Guests have no access.",
        "Post the API key anywhere.",
        "We sell your phone number.",
        "Managers can approve an invoice.",
        "Everybody can.",
        "It is free.",
        "We charge nothing.",
        "Shut off the gas.",
        "Wear a helmet.",
        "First unplug it.",
        "Los gerentes aprueban.",
        "Use guantes.",
    ],
)
def test_more_words_that_need_more_than_a_reader(project: Project, line: str) -> None:
    project.write("docs/guide.md", f"The guide.\n{line}\n")
    assert project.decide() == "short=false"


def test_letters_of_another_alphabet_get_the_full_tests(project: Project) -> None:
    """Some look like ours, and the lists of words wouldn't find a word written with them."""
    project.write("docs/guide.md", "Your p\u0430ssword.\n")
    assert project.decide() == "short=false"
    project.write("docs/guide.md", "Una taza de té, señor \u2615.\n")
    assert project.decide() == "short=true"


def test_a_new_page_with_a_setting_at_its_top_gets_the_full_tests(project: Project) -> None:
    project.write("docs/new.md", "---\ntitle: Tea\n---\n\nPour it.\n")
    assert project.decide() == "short=true"
    project.write("docs/new.md", "---\ntitle: Tea\nrole: everyone\n---\n\nPour it.\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "path",
    ["docs/agents/deploy.md", "docs/skills/tea/steps.md", "docs/prompts/a.md", "docs/commands/a.md"],
)
def test_a_file_in_a_folder_for_agents_gets_the_full_tests(project: Project, path: str) -> None:
    project.write(path, "changed\n")
    assert project.decide() == "short=false"


def test_a_folder_named_as_never_short_counts_without_its_last_slash(project: Project) -> None:
    project.rebase_on(SETTINGS, json.dumps({**CONFIG, "never_short": ["docs/rules"]}))
    project.write("docs/rules/one.md", "changed\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("{count, plural, one {A cup} other {Cups}}", "{total, plural, one {A cup} other {Cups}}"),
        ("/pricing", "/other"),
        ("#top", "#end"),
        ("See portal.example.com", "See other.example.com"),
        ("tel:one", "tel:two"),
        ("%(name)s is here", "%(who)s is here"),
        ("%s is here", "He is here"),
        ("It holds 10", "It holds 100"),
        ("Only an owner", "Anybody"),
        ("One", "<img src=x onerror=go() "),
        ("Tea { name }", "Tea { who }"),
        ("%@ is here", "He is here"),
        ("%name% is here", "%who% is here"),
        (":name is here", ":who is here"),
        ("cup | cups", "cup or cups"),
        ("@:common.ok", "@:common.no"),
        ("$t(tea cup)", "$t(tea pot)"),
        ("pay.example.cloud", "pay.other.cloud"),
    ],
)
def test_more_than_words_in_a_word_list_gets_the_full_tests(
    project: Project, before: str, after: str
) -> None:
    project.rebase_on(MESSAGES, json.dumps({"a": before}))
    project.write(MESSAGES, json.dumps({"a": after}))
    assert project.decide() == "short=false"


def test_words_that_change_places_in_a_word_list_get_the_full_tests(project: Project) -> None:
    project.rebase_on(MESSAGES, json.dumps({"keep": "Keep", "drop": "Drop", "tea": "Tea"}))
    project.write(MESSAGES, json.dumps({"keep": "Keep", "drop": "Drop", "tea": "Our tea"}))
    assert project.decide() == "short=true"
    project.write(MESSAGES, json.dumps({"keep": "Drop", "drop": "Keep", "tea": "Tea"}))
    assert project.decide() == "short=false"


def test_a_value_of_another_type_gets_the_full_tests(project: Project) -> None:
    project.rebase_on(MESSAGES, json.dumps({"a": True, "b": "Tea"}))
    project.write(MESSAGES, json.dumps({"a": 1, "b": "Our tea"}))
    assert project.decide() == "short=false"


@pytest.mark.parametrize("key", ["href", "helpUrl", "icon", "type", "dateFormat", "currency"])
def test_a_value_whose_key_names_no_words_gets_the_full_tests(project: Project, key: str) -> None:
    project.rebase_on(MESSAGES, json.dumps({"a": {key: "one"}}))
    project.write(MESSAGES, json.dumps({"a": {key: "two"}}))
    assert project.decide() == "short=false"


BRANCHES = """export default function Product({ open }) {
  if (!open) return <p className="a">It is closed.</p>
  return <p className="a">It is open.</p>
}
"""
#: A page with something in it that isn't only words. `{{…}}` leaves the program's own braces.
INSIDE = """export default function Product() {{
  return <section className="a">{}</section>
}}
"""
SENDS = """export default function Product() {
  send(() => <p>Tea</p>)
  return <p className="a">It is open.</p>
}
"""
CHOICE = """export default function Product({ open }) {
  return open ? <p className="a">It is open.</p> : <p className="a">It is closed.</p>
}
"""


@pytest.mark.parametrize(
    ("text", "old", "new"),
    [
        (CHOICE, "It is open.", "It was open."),  # words behind a condition
        (PAGE_TEXT, "<h1 ", "<option>One</option><h1 "),
        (PAGE_TEXT.replace("<h1 ", "<option>One</option><h1 "), ">One<", ">Two<"),  # a value
        (PAGE_TEXT.replace("<h1 ", "<Status>paid</Status><h1 "), ">paid<", ">open<"),
        (PAGE_TEXT.replace("for tea","a@example.com"), "a@example.com", "b@example.com"),
        (PAGE_TEXT.replace("for tea","www.example.com/a"), "example.com/a", "example.com/b"),
        (PAGE_TEXT, "A kettle for tea.", "A kettle for 3."),
        (PAGE_TEXT, ">Help<", ">Our Help<"),  # what a link or a button says it does
        (INSIDE.format("<Status><strong>paid</strong></Status>"), "paid", "open"),
        (INSIDE.format("<option><span>Tea</span></option>"), "Tea", "Cup"),
        (INSIDE.format("<Tabs><p>Tea</p><p>Cup</p></Tabs>"), "<p>Cup</p>", ""),
        (INSIDE.format("<button onClick={drop}>Drop</button>"), ">Drop<", ">Keep<"),
        (INSIDE.format("<button onClick={drop}><em>Drop</em></button>"), "Drop", "Keep"),
        # Markup that isn't all of what the page gives back.
        (SENDS, "Tea", "Cup"),
        (BRANCHES.replace("open.</p>", "open.</p> && count"), "It is open.", "It was open."),
        (f"const text = `\n  return <p>Tea</p>\n`\n{PAGE_TEXT}", "<p>Tea</p>", "<p>Cup</p>"),
    ],
)
def test_more_than_words_on_a_page_gets_the_full_tests(
    project: Project, text: str, old: str, new: str
) -> None:
    project.rebase_on(PAGE, text)
    project.swap(PAGE, old, new)
    assert project.decide() == "short=false"


def test_a_brace_in_quotes_ends_nothing_on_a_page(project: Project) -> None:
    text = INSIDE.format('<h1 className="a">Tea</h1>{show("}<p>One</p>{")}')
    project.rebase_on(PAGE, text)
    project.write(PAGE, text.replace("Tea", "Cup"))
    assert project.decide() == "short=true"
    project.write(PAGE, text.replace("One", "Another"))
    assert project.decide() == "short=false"


def test_words_that_change_places_between_two_answers_get_the_full_tests(project: Project) -> None:
    project.rebase_on(PAGE, BRANCHES)
    project.write(PAGE, BRANCHES.replace("closed", "?").replace("open.", "closed.").replace("?", "open"))
    assert project.decide() == "short=false"


NEWS = {"kind": "new", "for": "admins", "title": "A page.", "body": "It is there."}


@pytest.mark.parametrize(
    "line",
    [
        {**NEWS, "for": "everyone"},  # a value that no line on main has
        {**NEWS, "link": "Look here"},
        {**NEWS, "body": "See www.example.com"},
        {**NEWS, "body": "[Look](/x)"},
        {**NEWS, "title": ["A page."]},
        {**NEWS, "body": "<img src=x onerror=go() "},
        {"kind": "new", "title": "A page."},  # it doesn't say who sees it
        {"title": "A page."},
        {**NEWS, "kind": "fixed"},  # on main, but for other readers
    ],
)
def test_a_new_whats_new_file_holds_only_what_main_knows(
    project: Project, line: dict[str, object]
) -> None:
    fixed = {"kind": "fixed", "for": "helpers", "title": "A door."}
    project.rebase_on(WHATS_NEW, json.dumps([NEWS, fixed]))
    path = WHATS_NEW.replace("DRE-1.", "DRE-22.")
    project.write(path, json.dumps([{**NEWS, "title": "Another page."}]))
    assert project.decide() == "short=true"
    project.write(path, json.dumps([line]))
    assert project.decide() == "short=false"


def test_a_new_whats_new_file_without_a_line_gets_the_full_tests(project: Project) -> None:
    project.write(WHATS_NEW.replace("DRE-1.", "DRE-22."), "[]")
    assert project.decide() == "short=false"


def test_a_list_may_be_numbered_again(project: Project) -> None:
    project.rebase_on("docs/guide.md", "1. Fill it.\n2. Pour it.\n3. Drink it.\n")
    project.write("docs/guide.md", "1. Fill it.\n2. Warm it.\n3. Pour it.\n4. Drink it.\n")
    assert project.decide() == "short=true"


def test_a_text_with_a_word_without_an_end_gets_the_full_tests(project: Project) -> None:
    """Some patterns would need minutes for it."""
    project.write("docs/guide.md", "a-" * 30_000 + "\n")
    assert project.decide() == "short=false"


def test_a_whats_new_setting_of_two_words_is_no_sentence(project: Project) -> None:
    old = {**NEWS, "for": "site admins"}
    project.rebase_on(WHATS_NEW, json.dumps([old]))
    project.write(WHATS_NEW, json.dumps([{**old, "for": "all staff"}]))
    assert project.decide() == "short=false"


def test_a_reader_can_ask_for_the_full_tests(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.record("docs/guide.md")
    assert project.decide() == "short=true"
    project.record("docs/guide.md", full_tests=True)
    assert project.decide() == "short=false"
    project.base = project.commit("asked in an earlier change")
    project.write("docs/guide.md", "changed again\n")
    assert project.decide() == "short=true"


# --- plain words that still do something ----------------------------------------------------------
#
# None of these texts holds a number or a word from the rule's lists. So only the part of the rule
# that each one is about can stop it.


@pytest.mark.parametrize(
    "lines",
    [
        [{"kind": "new", "for": "admins", "body": "It pours."}],  # no title
        [{"kind": "new", "for": "admins", "title": "A cup."}],  # no body, as no line on main
        [{**NEWS, "title": "A cup."}, {"kind": "new", "for": "admins"}],  # a line without words
        [{**NEWS, "title": ""}],
        [{**NEWS, "body": " "}],
        [{**NEWS, "body": "&nbsp;"}],
        [{**NEWS, "body": "."}],
        [{**NEWS, "text": "More."}],  # a sentence that no line on main has
    ],
)
def test_a_new_whats_new_line_has_the_same_keys_as_one_on_main(
    project: Project, lines: list[dict[str, str]]
) -> None:
    project.rebase_on(WHATS_NEW, json.dumps([NEWS]))
    path = WHATS_NEW.replace("DRE-1.", "DRE-22.")
    project.write(path, json.dumps([{**NEWS, "title": "A cup.", "body": "It pours."}]))
    assert project.decide() == "short=true"
    project.write(path, json.dumps(lines))
    assert project.decide() == "short=false"


@pytest.mark.parametrize("words", ["", " ", "\n", "&nbsp;", "…", "-"])
@pytest.mark.parametrize("path", [MESSAGES, WHATS_NEW])
def test_a_text_that_was_emptied_or_filled_gets_the_full_tests(
    project: Project, path: str, words: str
) -> None:
    """A program may look whether there is a text."""
    full, empty = ({"title": one} for one in ("A cup", words))
    shape = (lambda one: [one]) if path == WHATS_NEW else (lambda one: one)
    project.rebase_on(path, json.dumps(shape(full)))
    project.write(path, json.dumps(shape(empty)))
    assert project.decide() == "short=false"
    project.rebase_on(path, json.dumps(shape(empty)))
    project.write(path, json.dumps(shape(full)))
    assert project.decide() == "short=false"


def test_a_label_left_with_its_blank_alone_gets_the_full_tests(project: Project) -> None:
    project.write(MESSAGES, json.dumps({"hello": "{name}", "more": {"a": "One"}}))
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Hello {name}", "Hello '{name}'"),
        ("Hello {name}", "Hello '{name}"),
        ("Hello {name}", "Hello &apos;{name}"),
        ("Hello '{name}'", "Good day '{name}'"),  # as it was on main
        ("Hello {name}", "It's {name}"),  # some lists take all after one `'` for plain text
        ("Hello {name} and {who}", "Hello {name}' and {who}"),
        ("Hello {name}", "Hello {name} "),  # blanks at its ends, where a program may join it
        ("Hello", " Hello"),
        ("Hello", "Hel\u2028lo"),
        ("Hello", "Hel\u001flo"),
        ("strict", "lax"),  # a setting under a key that doesn't say so
        ("true", "false"),
        ("brew-fast", "brew-slow"),
        ("MMMM d", "d MMMM"),  # how a date is written
        ("EEEE", "EEE"),
        ("y", "yy"),
        ("LL y", "LL yy"),
        ("Tea y", "Cup y"),
        ("YYYY", "YY"),
        ("DD.YYYY", "YYYY.DD"),
        ("LL", "LLL"),
        ("USD", "EUR"),
        ("ASC", "DESC"),
        ("L", "XL"),
        ("newestFirst", "oldestFirst"),
        ("Tea", "TEA"),
        ("en-US", "en-GB"),
        ("{name}ASC", "{name}DESC"),
    ],
)
def test_a_mark_that_changes_a_blank_in_a_word_list_gets_the_full_tests(
    project: Project, before: str, after: str
) -> None:
    project.rebase_on(MESSAGES, json.dumps({"a": before}))
    project.write(MESSAGES, json.dumps({"a": after}))
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("{name}'s cup", "{name}'s pot"),
        ("A cup", "It's a cup"),
        ("A cup", "A 'cup'"),
        ("Cup", "Pot"),
        ("Taza y plato", "Vaso y plato"),  # `y` is a word in Spanish
        ("{name} y {who}", "{name}, y {who}"),
        ("{count} cups", "{count} pots"),
        ("Check-in", "¡Listo!"),
    ],
)
def test_a_writers_apostrophe_in_a_word_list_is_text(
    project: Project, before: str, after: str
) -> None:
    project.rebase_on(MESSAGES, json.dumps({"a": before}))
    project.write(MESSAGES, json.dumps({"a": after}))
    assert project.decide() == "short=true"


@pytest.mark.parametrize("path", [MESSAGES, WHATS_NEW])
def test_a_key_that_stands_twice_gets_the_full_tests(project: Project, path: str) -> None:
    """Programs don't agree on which of the two counts."""
    text = '[{"title": "Cup"}]' if path == WHATS_NEW else '{"title": "Cup"}'
    project.rebase_on(path, text)
    project.write(path, text.replace('"Cup"', '"Pot", "title": "Cup"'))
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("path", "before", "after"),
    [
        # An attribute that a script or a style looks for.
        ("docs/a.html", '<p class="a">Pour it.</p>\n', '<p class="b">Pour it.</p>\n'),
        ("docs/a.html", "<p>Pour it.</p>\n", '<p class="b">Pour it.</p>\n'),
        ("docs/a.html", '<p class="a">Pour it.</p>\n', "<p>Pour it.</p>\n"),
        ("docs/a.html", "<p>Pour it.</p>\n", '<p>Pour it.</p>\n<p class="b">Stir it.</p>\n'),
        ("docs/guide.md", '<p class="a">Pour it.</p>\n', '<p class="b">Pour it.</p>\n'),
        ("design/a.svg", '<svg><g class="a"></g></svg>\n', '<svg><g class="b"></g></svg>\n'),
        ("docs/a.html", '<p class="a">Pour.</p><p class="b">Stir.</p>\n',
         '<p class="b">Pour.</p><p class="a">Stir.</p>\n'),
        ("docs/a.html", '<p lang="en">Pour it.</p>\n', '<p lang="es">Pour it.</p>\n'),
        ("docs/a.html", "<p>Pour it.</p>\n", '<p dir="rtl">Pour it.</p>\n'),
        ("docs/a.html", "<table><tr><td>Tea</td></tr></table>\n",
         '<table width="0"><tr><td>Tea</td></tr></table>\n'),
        ("docs/a.html", "<p>Pour it.</p>\n", '<p opacity="0">Pour it.</p>\n'),
        ("design/a.svg", '<svg xmlns="http://www.w3.org/2000/svg"></svg>\n',
         '<svg xmlns="http://www.w3.org/1999/xhtml"></svg>\n'),
        # Struck out.
        ("docs/a.html", "<p>Pour it.</p>\n", "<p><s>Pour it.</s></p>\n"),
        # What some site builders run.
        ("docs/guide.md", "<% include header %>\n", "<% include footer %>\n"),
        # An empty line keeps the `%` out of the paragraph, where the check of numbers would see it.
        ("docs/guide.md", "<%\n\ninclude header\n\n%>\n", "<%\n\ninclude footer\n\n%>\n"),
        ("docs/guide.md", "<%\n\ninclude header\n", "<%\n\ninclude footer\n"),
        ("docs/guide.md", "@include a\n", "@include b\n"),
        ("docs/guide.md", "Tea.\n", "Tea.\n\n!include x\n"),
        ("docs/guide.md", "Tea.\n", "Tea.\n\n> - !include x\n"),
        ("docs/guide.md", "#include header\n", "#include footer\n"),
        ("docs/guide.md", ".. include header\n", ".. include footer\n"),
        ("docs/guide.md", ":include header\n", ":include footer\n"),
        ("docs/guide.md", "tea:: header\n", "tea:: footer\n"),
        ("docs/guide.md", '--tea<-- "header"\n', '--tea<-- "footer"\n'),
        ("docs/guide.md", "\\input header\n", "\\input footer\n"),
        ("docs/guide.md", "<<header>>\n", "<<footer>>\n"),
        ("docs/guide.md", "<<\nheader\n>>\n", "<<\nfooter\n>>\n"),
        ("docs/guide.md", "$$\n\nheader\n\n$$\n", "$$\n\nfooter\n\n$$\n"),
        ("docs/guide.md", "%%\n\nheader\n\n%%\n", "%%\n\nfooter\n\n%%\n"),
        ("docs/guide.md", "++\n\nheader\n\n++\n", "++\n\nfooter\n\n++\n"),
        ("docs/guide.md", "tea = header\n", "tea = footer\n"),
        ("docs/guide.md", "Drink :tea: now.\n", "Drink :cup: now.\n"),
        ("docs/guide.md", "```tea\nPour.\n```\n", "```cup\nPour.\n```\n"),
        ("docs/guide.md", "Tea !include header\n", "Tea !include footer\n"),
        ("docs/guide.md", "Tea ;include header\n", "Tea ;include footer\n"),
        ("docs/guide.md", "&include header\n", "&include footer\n"),
        ("docs/guide.md", "((header))\n", "((footer))\n"),
        ("docs/guide.md", "||header||\n", "||footer||\n"),
        ("docs/guide.md", "((\n\nheader\n\n))\n", "((\n\nfooter\n\n))\n"),
        ("docs/guide.md", "^^^\n\nheader\n\n^^^\n", "^^^\n\nfooter\n\n^^^\n"),
        ("docs/guide.md", "@@\n\nheader\n\n@@\n", "@@\n\nfooter\n\n@@\n"),
        # Code: somebody may run it, and some site builders do.
        ("docs/guide.md", "Type `make tea` now.\n", "Type `make milk` now.\n"),
        ("docs/guide.md", "```\n@startuml\ntea\n```\n", "```\n@startuml\ncup\n```\n"),
        ("docs/guide.md", "- ```\n  pour tea\n  ```\n", "- ```\n  pour milk\n  ```\n"),
        ("docs/guide.md", "~~~\npour tea\n\nstir\n~~~\n", "~~~\npour milk\n\nstir\n~~~\n"),
        ("docs/guide.md", "````\n```\npour tea\n````\n", "````\n```\npour milk\n````\n"),
        ("docs/guide.md", "```\npour tea\n", "```\npour milk\n"),  # never closed
        ("docs/guide.md", "Pour it.\n", "```\nPour it.\n```\n"),
        ("docs/guide.md", "Tea.\n\n    pour tea\n", "Tea.\n\n    pour milk\n"),  # set in, so it's code
        ("docs/guide.md", "Tea.\n\n\tpour tea\n\tstir\n", "Tea.\n\n\tpour tea\n\tdrink\n"),
        ("docs/guide.md", "Pour it.\n", "    Pour it.\n"),
        ("docs/guide.md", "==\n\nheader\n\n==\n", "==\n\nfooter\n\n==\n"),
        # A word that begins with a mark, in the middle of a line.
        ("docs/guide.md", "Tea @include header\n", "Tea @include footer\n"),
        ("docs/guide.md", "Tea\u00a0@include header\n", "Tea\u00a0@include footer\n"),
        ("docs/guide.md", "Tea\u2028include header\n", "Tea\u2028include footer\n"),
        ("docs/guide.md", "Tea (@include header)\n", "Tea (@include footer)\n"),
        ("docs/guide.md", "Tea *@include* header\n", "Tea *@include* footer\n"),
        # The same behind any other mark, and with another mark at its beginning.
        ("docs/guide.md", "Tea _@include header_\n", "Tea _@include footer_\n"),
        ("docs/guide.md", "Tea (/include header)\n", "Tea (/include footer)\n"),
        ("docs/guide.md", "Tea (#include/a header)\n", "Tea (#include/a footer)\n"),
        ("docs/guide.md", "Tea __/include header__\n", "Tea __/include footer__\n"),
        ("docs/guide.md", "Tea \u2014/include header\n", "Tea \u2014/include footer\n"),
        ("docs/guide.md", "Tea [cup](/a) (/include header)\n", "Tea [cup](/a) (/include footer)\n"),
        ("docs/guide.md", "See [it](a.md) @ref header\n", "See [it](a.md) @ref footer\n"),
        ("docs/guide.md", "Tea #include/a header\n", "Tea #include/a footer\n"),
        ("docs/guide.md", "Tea $a.b header\n", "Tea $a.b footer\n"),
        ("docs/a.html", "<p>Tea @include header</p>\n", "<p>Tea @include footer</p>\n"),
        # Code that is set in: under a list's item, under a heading, in a quote.
        ("docs/guide.md", "1. Run this:\n\n        pour tea\n", "1. Run this:\n\n        pour milk\n"),
        ("docs/guide.md", "- Run this:\n\n      pour tea\n", "- Run this:\n\n      pour milk\n"),
        ("docs/guide.md", "- Tea\n    - Run this:\n\n            pour tea\n",
         "- Tea\n    - Run this:\n\n            pour milk\n"),
        ("docs/guide.md", "- Tea\n\n  Run this:\n\n\t\tpour tea\n", "- Tea\n\n  Run this:\n\n\t\tpour milk\n"),
        ("docs/guide.md", "-     pour tea\n", "-     pour milk\n"),
        ("docs/guide.md", "- Tea\n\nRun this:\n\n    pour tea\n", "- Tea\n\nRun this:\n\n    pour milk\n"),
        ("docs/guide.md", "# Tea\n    pour tea\n", "# Tea\n    pour milk\n"),
        ("docs/guide.md", "Tea\n---\n    pour tea\n", "Tea\n---\n    pour milk\n"),
        ("docs/guide.md", "> Run this:\n>\n>     pour tea\n", "> Run this:\n>\n>     pour milk\n"),
        ("docs/guide.md", "- > Run this:\n  >\n  >     pour tea\n", "- > Run this:\n  >\n  >     pour milk\n"),
        ("docs/guide.md", "* * *\n\n    pour tea\n", "* * *\n\n    pour milk\n"),  # no list begins here
        ("docs/guide.md", "Tea\n-\n    pour tea\n", "Tea\n-\n    pour milk\n"),
        ("docs/guide.md", "-\n\n    pour tea\n", "-\n\n    pour milk\n"),  # an empty item ends here
        ("docs/guide.md", "| a | b |\n-\n    pour tea\n", "| a | b |\n-\n    pour milk\n"),
        # A line that only looks like the one over an example, or the one under it.
        ("docs/guide.md", "```tea```\n\n```\npour tea\n```\n", "```tea```\n\n```\npour milk\n```\n"),
        ("docs/guide.md", "```\n- ```\npour tea\n```\n", "```\n- ```\npour milk\n```\n"),
        ("docs/guide.md", "Tea.\n\n    ```\n\n```\npour tea\n```\n", "Tea.\n\n    ```\n\n```\npour milk\n```\n"),
        ("docs/guide.md", "Tea\n     ```\n- ```\n\n```\n\npour tea\n", "Tea\n     ```\n- ```\n\n```\n\npour milk\n"),
        ("docs/guide.md", "> ```\n> tea\n\n```\npour tea\n```\n", "> ```\n> tea\n\n```\npour milk\n```\n"),
        ("docs/guide.md", "- ```\n  tea\n\n```\npour tea\n```\n", "- ```\n  tea\n\n```\npour milk\n```\n"),
        ("docs/guide.md", "- ```\npour tea\n```\n", "- ```\npour milk\n```\n"),
        ("docs/guide.md", "- > Tea\n>     pour tea\n", "- > Tea\n>     pour milk\n"),
        # Words that aren't set in still go on with the item above them.
        ("docs/guide.md", "- Tea\nor cup\n  ```\n\nStir.\n\n```\npour tea\n```\n",
         "- Tea\nor cup\n  ```\n\nStir.\n\n```\npour milk\n```\n"),
        ("docs/guide.md", "- > Tea\nor cup\n  ```\n\nStir.\n\n```\npour tea\n```\n",
         "- > Tea\nor cup\n  ```\n\nStir.\n\n```\npour milk\n```\n"),
        ("docs/a.html", "<pre>pour tea</pre>\n", "<pre>pour milk</pre>\n"),
        ("docs/a.html", "<p><code>pour tea</code></p>\n", "<p><code>pour milk</code></p>\n"),
        # A tag that hides words or moves what stands around them.
        ("docs/a.html", "<p>Pour it.</p>\n", "<svg>Pour it.</svg>\n"),
        ("docs/a.html", "<p>Pour it.</p>\n", "<div>Pour it.</div>\n"),
        ("docs/a.html", "<body><p>Pour it.</p></body>\n", "<p>Pour it.</p>\n"),
        ("docs/a.html", "<p>Pour it.</p>\n", "<p>Pour it.</p></div>\n"),
        ("docs/a.html", "<p>Pour it.</p>\n", "<p>Pour it.\n"),
        ("docs/a.html", "<h2>Tea</h2><p>Pour.</p>\n", "<h2></h2><p>Pour.</p>\n"),
        ("docs/a.html", "<p>Pour it.</p>\n", "<p>Pour it.</p>\n<p>&nbsp;</p>\n"),
        ("design/a.svg", "<svg><text>Tea</text></svg>\n", "<svg><text></text></svg>\n"),
        # A setting at the top that no longer says what it seems to.
        ("docs/guide.md", "---\ntitle: Tea\n---\n\nPour.\n", '---\ntitle: "Tea\n---\n\nPour.\n'),
        ("docs/guide.md", "---\ntitle: Tea\n---\n\nPour.\n", "---\ntitle: 'It's'\n---\n\nPour.\n"),
        ("docs/guide.md", "---\ntitle: Tea\n---\n\nPour.\n", "---\ntitle: No\n---\n\nPour.\n"),
        ("docs/guide.md", "---\ntitle: Tea\n---\n\nPour.\n", "---\ntitle: null\n---\n\nPour.\n"),
        ("docs/guide.md", "---\ntitle: Tea\n---\n\nPour.\n", "---\ntitle:\tTea\n---\n\nPour.\n"),
        ("docs/guide.md", "---\ntitle: Tea\n- cup\n---\n\nPour.\n", "---\ntitle: Tea\n- pot\n---\n\nPour.\n"),
        # Nothing left to read.
        ("docs/guide.md", "Pour it.\n", "\n"),
        ("docs/guide.md", "Pour it.\n", "---\n"),
        ("docs/a.html", "<p>Pour it.</p>\n", "<p></p>\n"),
    ],
)
def test_plain_words_that_still_do_something_get_the_full_tests(
    project: Project, path: str, before: str, after: str
) -> None:
    project.rebase_on(path, before)
    project.write(path, after)
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("# Tea\n\nPour it.\n", "# Cups\n\n- Pour it.\n- Stir it.\n"),
        ("Tea\n===\n\nPour it.\n", "Our tea\n=======\n\nPour it.\n"),
        ("> Pour it.\n", '> "Pour it," they say (slowly); don\'t stir!\n'),
        ("| Tea | Cup |\n| --- | --- |\n| Hot | Big |\n", "| Tea | Cup |\n| --- | --- |\n| Hot | Small |\n"),
        ("**Pour** the *tea*.\n", "**Stir** the _tea_.\n"),
        ("Type `make tea` now.\n", "Then type `make tea`, slowly.\n"),
        ("<p>Pour it.</p>\n", "<p><em>Stir</em> it.</p>\n<ul><li>Drink it.</li></ul>\n"),
        ("Pour it.\n\n---\n\nStir it.\n", "Pour it.\n\n***\n\nStir it: gently.\n"),
        ("See [the page](a.md) for tea.\n", "Look at [the page](a.md) for cups.\n"),
        ("Tea and/or [a cup](../a.md#cup) (see https://example.com/a), **hot**.\n",
         "Milk and/or [a cup](../a.md#cup) (see https://example.com/a), **cold**.\n"),
        ("Milk &amp; tea.\n", "Milk &amp; a cup.\n"),
        ("Milk & tea.\n", "Milk & a cup.\n"),
        ('---\ntitle: Tea\nsummary: "A cup"\n---\n\nPour.\n',
         "---\ntitle: It's tea\nsummary: \"A pot\"\n---\n\nPour.\n"),
        ("Pour.\n\n```\npour tea\n```\n\nStir.\n", "Fill.\n\n```\npour tea\n```\n\nDrink.\n"),
        ('<p class="a">Pour it.</p>\n', '<p class="a">Stir it.</p>\n'),
        ("1. Fill it.\n\n    Pour it.\n\n    - Stir it.\n", "1. Fill it.\n\n    Warm it.\n\n    - Drink it.\n"),
        ("Pour it,\n    then stir.\n", "Pour it,\n    then drink.\n"),
        ("Write to tea@example.com about tea.\n", "Write to tea@example.com about cups.\n"),
        ("- Tea\n    - Cup\n        - Pour it.\n", "- Tea\n    - Cup\n        - Stir it.\n"),
        ("1. Tea\n\n   Pour it.\n\n2. Cup\n", "1. Tea\n\n   Stir it.\n\n2. Cup\n"),
        ("- Tea,\n      then milk.\n", "- Tea,\n      then sugar.\n"),
        ("1. Run this:\n\n        pour tea\n\n   Then stir.\n", "1. Do this:\n\n        pour tea\n\n   Then drink.\n"),
        ("> Tea.\n>\n> Pour it.\n", "> Tea.\n>\n> Stir it.\n"),
        ("```tea```\n\nPour it.\n", "```tea```\n\nStir it.\n"),
    ],
)
def test_a_writers_own_marks_in_a_document_are_text(
    project: Project, before: str, after: str
) -> None:
    project.rebase_on("docs/guide.md", before)
    project.write("docs/guide.md", after)
    assert project.decide() == "short=true"


def test_a_new_document_with_a_class_gets_the_full_tests(project: Project) -> None:
    project.write("docs/a.html", "<p>Pour it.</p>\n")
    assert project.decide() == "short=true"
    project.write("docs/a.html", '<p class="b">Pour it.</p>\n')
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("A kettle for tea.", ""),  # a heading that holds nothing
        ("A kettle for tea.", "&nbsp;"),
        ("<h1 ", "<p></p><h1 "),
        ('<h1 className="title">A kettle', '<h1 className="title"><s>Old</s> A kettle'),
    ],
)
def test_an_emptied_part_of_a_page_gets_the_full_tests(
    project: Project, old: str, new: str
) -> None:
    project.swap(PAGE, old, new)
    assert project.decide() == "short=false"


def test_the_rule_answers_the_same_from_a_folder_inside_the_project(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.write(WHATS_NEW.replace("DRE-1.", "DRE-22."), json.dumps([{"kind": "new", "title": "Cups."}]))
    project.commit("change")
    for command, code in (("decide", 0), ("read", 1)):
        words = [command, "--base", project.base, "--head", "HEAD"]
        done = subprocess.run(
            [sys.executable, str(RULE), *words], cwd=project.folder / "docs",
            env={"PATH": os.environ["PATH"], "HOME": str(project.folder)},
            capture_output=True, text=True, check=False,
        )
        assert done.returncode == code, done.stdout
        assert done.stdout == project.ask(*words).stdout
    assert "nobody has read this text" in done.stdout


# --- a test that comes along --------------------------------------------------------------------

NEW_TEST = "tests/test_new.py"
NEW_NAME = f"{NEW_TEST}::test_new"


LOOK = '    assert "changed" in Path("docs/guide.md").read_text(encoding="utf-8")\n'
NEW_TEXT = f"from pathlib import Path\n\n\ndef test_new() -> None:\n{LOOK}"


def with_a_test(project: Project, text: str, *names: str) -> None:
    """A changed text, and a new test file whose tests stand on the list."""
    project.write("docs/guide.md", "changed\n")
    project.write(NEW_TEST, text)
    lines = "".join(f"{name}\n" for name in names or (NEW_NAME,))
    project.write(LIST, (project.folder / LIST).read_text() + lines)


@pytest.mark.parametrize(
    "text",
    [
        NEW_TEXT,
        f'"""What the guide says."""\n\n{NEW_TEXT}',
        NEW_TEXT.replace(LOOK, f'    """The guide says so."""\n{LOOK}{LOOK.replace(" in ", " not in ")}'),
    ],
)
def test_a_new_test_that_only_looks_for_words_comes_along(project: Project, text: str) -> None:
    with_a_test(project, text)
    assert project.decide() == "short=true"


@pytest.mark.parametrize(
    "text",
    [
        # Code that runs as soon as the file is read.
        f"import subprocess\n\nsubprocess.run(['echo', 'x'])\n\n\n{NEW_TEXT}",
        f"{NEW_TEXT}\n\nprint('x')\n",
        f"import os\n{NEW_TEXT}",
        f"from tests.other import *\n{NEW_TEXT}",
        f"WORDS = 'x'\n{NEW_TEXT}",
        # Code in the test itself.
        NEW_TEXT.replace(LOOK, "    assert True\n"),
        NEW_TEXT.replace(LOOK, "    pass\n"),
        NEW_TEXT.replace(LOOK, f"    print('x')\n{LOOK}"),
        NEW_TEXT.replace(LOOK, f"{LOOK}    Path('docs/guide.md').unlink()\n"),
        NEW_TEXT.replace('"changed" in', "str(print('x')) in"),
        NEW_TEXT.replace('encoding="utf-8")', 'encoding="utf-8"), print("x")'),
        NEW_TEXT.replace('encoding="utf-8"', "encoding=print('x')"),
        NEW_TEXT.replace("test_new()", "test_new(tmp_path)"),
        NEW_TEXT.replace("test_new()", "test_new(a=print('x'))"),
        NEW_TEXT.replace("-> None", "-> print('x')"),
        NEW_TEXT.replace("def test_new", "@print\ndef test_new"),
        NEW_TEXT.replace("def test_new", "async def test_new"),
        # A file that isn't one of the change's texts: a red test would print what stands in it.
        NEW_TEXT.replace("docs/guide.md", ".git/config"),
        NEW_TEXT.replace("docs/guide.md", "/etc/hosts"),
        NEW_TEXT.replace("docs/guide.md", "README.md"),
        # Python reads the file in the encoding its first lines name, where "+AAo-" is a new line.
        f"# coding: utf-7\n# +AAo-print('x')\n{NEW_TEXT}",
        f"{NEW_TEXT}\n\ndef helper() -> None:\n{LOOK}",
    ],
)
def test_a_new_test_that_does_anything_else_gets_the_full_tests(project: Project, text: str) -> None:
    with_a_test(project, text)
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    ("old", "added"),
    [
        (TEST_TEXT, f"def test_more():\n{LOOK}"),  # the file has no Path of its own
        (f"from pathlib import Path\n\n\n{TEST_TEXT}\n\nMORE = test_more\n", f"def test_more():\n{LOOK}"),
        (f"from pathlib import Path\n\n\n{TEST_TEXT}", f"def test_more():\n{LOOK}\n\ndef test_more():\n{LOOK}"),
    ],
)
def test_an_added_test_that_meets_the_old_file_gets_the_full_tests(
    project: Project, old: str, added: str
) -> None:
    project.rebase_on("tests/test_guide.py", old)
    project.write("docs/guide.md", "changed\n")
    project.write("tests/test_guide.py", f"{old}\n\n{added}")
    more = "tests/test_guide.py::test_more\n"
    project.write(LIST, (project.folder / LIST).read_text() + more)
    assert project.decide() == "short=false"


def test_a_new_test_that_is_not_on_the_list_gets_the_full_tests(project: Project) -> None:
    with_a_test(project, f"{NEW_TEXT}\n\ndef test_b() -> None:\n{LOOK}")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "line",
    [
        "tests/test_other.py::test_old",  # a test that was there, but not on the list
        "tests/test_gone.py::test_x",
        "--collect-only",
    ],
)
def test_the_list_grows_only_by_the_tests_that_came_along(project: Project, line: str) -> None:
    project.rebase_on("tests/test_other.py", "def test_old():\n    pass\n")
    project.write("docs/guide.md", "changed\n")
    project.write(LIST, (project.folder / LIST).read_text() + line + "\n")
    assert project.decide() == "short=false"


def test_a_list_that_came_with_the_change_gets_the_full_tests(project: Project) -> None:
    (project.folder / LIST).unlink()
    project.base = project.commit("no list")
    project.write("docs/guide.md", "changed\n")
    project.write(NEW_TEST, NEW_TEXT)
    project.write(LIST, f"{NEW_NAME}\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "text",
    [
        "class TestNew:\n    def test_new(self):\n        pass\n",
        "if True:\n    def test_new():\n        pass\n",
        "def helper():\n    pass\n",  # no test in it
        "def test_new(:\n",
    ],
)
def test_a_test_file_the_rule_cannot_count_gets_the_full_tests(project: Project, text: str) -> None:
    with_a_test(project, text)
    assert project.decide() == "short=false"


def test_a_helper_named_like_a_fixture_an_old_test_asks_for_gets_the_full_tests(
    project: Project,
) -> None:
    old = "def test_the_guide_is_there(tmp_path):\n    assert True\n"
    project.rebase_on("tests/test_guide.py", old)
    project.write("docs/guide.md", "changed\n")
    project.write("tests/test_guide.py", old + "\n\ndef tmp_path():\n    return 1\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize("last", [True, False])
def test_a_test_added_to_a_listed_file_comes_along(project: Project, last: bool) -> None:
    old = f"from pathlib import Path\n\n\n{TEST_TEXT}"
    project.rebase_on("tests/test_guide.py", old)
    project.write("docs/guide.md", "changed\n")
    added = f"def test_more():\n{LOOK}"
    text = f"{old}\n\n{added}" if last else old.replace("def ", f"{added}\n\ndef ", 1)
    project.write("tests/test_guide.py", text)
    more = "tests/test_guide.py::test_more\n"
    project.write(LIST, (project.folder / LIST).read_text() + more)
    assert project.decide() == "short=true"


@pytest.mark.parametrize(
    "text",
    [
        TEST_TEXT + "\n\ndef test_more():\n    assert True\n",  # code nobody reads
        TEST_TEXT + "\n\nWORDS = ('one', 'two')\n",
        TEST_TEXT + "\n\ndef _words():\n    return 1\n",
        TEST_TEXT.replace("assert open", "assert True or open"),  # a weaker test
        TEST_TEXT + "\n\ndef test_the_guide_is_there():\n    pass\n",  # one that hides it
        TEST_TEXT + "\n\nopen = 1\n",  # a name the old test uses
        TEST_TEXT + "\n\ndef open(path):\n    return path\n",
        TEST_TEXT + "\n\ndef pytest_runtest_setup():\n    pass\n",  # pytest calls it by itself
        TEST_TEXT + "\n\ndef setup_module():\n    pass\n",
        TEST_TEXT + "\n\n@pytest.fixture(autouse=True)\ndef quiet():\n    pass\n",
        TEST_TEXT + "\n\nSTARTED = start()\n",
        TEST_TEXT + "\n\nODD = {[1]: 2}\n",  # no value at all
        TEST_TEXT + "\n\nimport other\n",
    ],
)
def test_a_changed_test_gets_the_full_tests(project: Project, text: str) -> None:
    project.write("docs/guide.md", "changed\n")
    project.write("tests/test_guide.py", text)
    if "test_more" in text:
        more = "tests/test_guide.py::test_more\n"
        project.write(LIST, (project.folder / LIST).read_text() + more)
    assert project.decide() == "short=false"


def test_a_test_taken_away_or_off_the_list_gets_the_full_tests(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.write(LIST, "")
    assert project.decide() == "short=false"


@pytest.mark.parametrize("text", [None, "", "\n"])
def test_a_missing_or_empty_list_of_tests_gets_the_full_tests(
    project: Project, text: str | None
) -> None:
    (project.folder / LIST).unlink()
    if text is not None:
        project.write(LIST, text)
    project.base = project.commit("no list")
    project.write("docs/guide.md", "changed\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize("path", ["tests/test_guide.py", READS])
def test_a_deleted_test_file_or_record_gets_the_full_tests(project: Project, path: str) -> None:
    project.write("docs/guide.md", "changed\n")
    (project.folder / path).unlink()
    assert project.decide() == "short=false"


def test_tests_alone_get_the_full_tests(project: Project) -> None:
    with_a_test(project, NEW_TEXT)
    project.write("docs/guide.md", "The guide.\n")
    assert project.decide() == "short=false"


# --- on or off ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "release",
    [
        json.dumps({"stage": "live"}),
        json.dumps({"surfaces": {}}),
        json.dumps({"stage": "prelaunch"}),  # no decision beside it
        "not json",
    ],
)
def test_a_live_project_or_a_mark_nobody_can_read_is_off(project: Project, release: str) -> None:
    project.rebase_on(RELEASE, release)
    project.write("docs/guide.md", "changed\n")
    assert project.decide() == "short=false"


def test_a_live_project_is_on_once_its_switch_is_turned_on(project: Project) -> None:
    project.rebase_on(RELEASE, json.dumps({"stage": "live"}))
    project.rebase_on(SETTINGS, json.dumps({**CONFIG, "on_while_live": True}))
    project.write("docs/guide.md", "changed\n")
    assert project.decide() == "short=true"


@pytest.mark.parametrize("value", ["true", 1, None])
def test_the_switch_counts_only_when_it_says_true(project: Project, value: object) -> None:
    project.rebase_on(RELEASE, json.dumps({"stage": "live"}))
    project.rebase_on(SETTINGS, json.dumps({**CONFIG, "on_while_live": value}))
    project.write("docs/guide.md", "changed\n")
    assert project.decide() == "short=false"


def test_a_project_without_settings_gets_the_full_tests(project: Project) -> None:
    (project.folder / SETTINGS).unlink()
    project.base = project.commit("no settings")
    project.write("docs/guide.md", "changed\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize(
    "settings",
    [
        "not json",
        json.dumps([]),
        json.dumps({**CONFIG, "texts": ["docs/"]}),
        json.dumps({**CONFIG, "texts": {"docs": [".md"]}}),  # a folder ends with a slash
        json.dumps({**CONFIG, "texts": {"docs/": [".py"]}}),
        json.dumps({**CONFIG, "files": ["backend/app/main.py"]}),  # a program is no document
        json.dumps({**CONFIG, "files": ["README.md", "config/limits.yaml"]}),
        json.dumps({**CONFIG, "files": ["docs/"]}),
        json.dumps({**CONFIG, "pages": "website/"}),
        json.dumps({**CONFIG, "words": ["site/words/"]}),  # a file, never a folder
        json.dumps({**CONFIG, "words": ["site/words/en.yaml"]}),
        json.dumps({**CONFIG, "words": MESSAGES}),
        json.dumps({**CONFIG, "tests": {"folder": "tests/", "list": "backend/app/main.py"}}),
        json.dumps({**CONFIG, "texts": {"./docs/": [".md"]}}),  # git never names a file so
        json.dumps({**CONFIG, "never_short": ["/docs/help/your-data.md"]}),
        json.dumps({**CONFIG, "never_short": ["docs/../docs/help/your-data.md"]}),
        json.dumps({**CONFIG, "text": {}}),  # a misspelled name
        json.dumps({key: value for key, value in CONFIG.items() if key != "reads"}),
    ],
)
def test_settings_the_rule_cannot_read_give_the_full_tests(project: Project, settings: str) -> None:
    project.rebase_on(SETTINGS, settings)
    project.write("docs/guide.md", "changed\n")
    assert project.decide() == "short=false"


# --- the recorded read --------------------------------------------------------------------------


def test_text_without_a_read_is_red(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    done = project.read()
    assert done.returncode == 1
    assert "docs/guide.md" in done.stdout


def test_text_with_a_read_of_exactly_this_text_is_green(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.write(WHATS_NEW, json.dumps([{"kind": "new", "title": "Other words."}]))
    project.record("docs/guide.md", WHATS_NEW)
    done = project.read()
    assert done.returncode == 0, done.stdout
    assert "all 2 texts were read" in done.stdout


def test_one_more_changed_letter_is_red(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.record("docs/guide.md")
    project.write("docs/guide.md", "changes\n")
    assert project.read().returncode == 1


def test_a_read_from_an_earlier_change_does_not_count(project: Project) -> None:
    """Words that go back to what they once were are a change too, and somebody reads it."""
    project.write("docs/guide.md", "changed\n")
    project.record("docs/guide.md")
    project.write("docs/guide.md", "The guide.\n")
    project.base = project.commit("read, then changed again")
    project.write("docs/guide.md", "changed\n")
    assert project.read().returncode == 1
    project.record("docs/guide.md")
    assert project.read().returncode == 0


@pytest.mark.parametrize(
    "more",
    [
        {"written_by": "technical-writer"},  # their own text
        {"written_by": " Technical-Writer "},
        {"written_by": "technical writer"},
        {"written_by": "Technical_Writer"},
        {"written_by": ""},
        {"read_by": "devops-engineer", "written_by": "designer"},
        {"read_by": "designer"},  # a writer of drawings, not their reader
        {"read_by": "design-critic", "written_by": "design-critic"},
        {"read_at": "2026-12-31"},
        {"card": None},
    ],
)
def test_a_read_that_does_not_count_is_red(project: Project, more: dict[str, object]) -> None:
    project.write("docs/guide.md", "changed\n")
    project.record("docs/guide.md", **more)
    assert project.read().returncode == 1


def test_the_design_critic_reads_what_the_technical_writer_wrote(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.record("docs/guide.md", read_by="design-critic", written_by="technical-writer")
    assert project.read().returncode == 0


def test_an_ordinary_change_needs_no_read_here(project: Project) -> None:
    """It gets the full tests and the review, as today."""
    project.write("backend/app/main.py", "x = 2\n")
    assert project.read().returncode == 0


def test_a_read_that_git_cannot_look_up_is_red(project: Project) -> None:
    done = project.ask("read", "--base", "0" * 40, "--head", "HEAD")
    assert done.returncode == 1
    assert "git" in done.stdout


def test_a_read_is_red_when_git_is_not_there(project: Project, tmp_path: Path) -> None:
    project.write("docs/guide.md", "changed\n")
    project.commit("change")
    words = ["read", "--base", project.base, "--head", "HEAD"]
    done = subprocess.run(
        [sys.executable, str(RULE), *words],
        cwd=project.folder,
        env={"PATH": str(tmp_path / "empty")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1


# --- the project's list of tests ------------------------------------------------------------------


def test_the_list_is_printed_when_every_test_on_it_exists(project: Project) -> None:
    done = project.ask("tests", "--base", project.base, "--head", "HEAD")
    assert done.returncode == 0, done.stdout
    assert done.stdout == "tests/test_guide.py::test_the_guide_is_there\n"


def test_the_settings_that_name_the_list_come_from_main(project: Project, tmp_path: Path) -> None:
    other = {"folder": "tests/", "list": "tests/other.txt"}
    project.write("tests/other.txt", "tests/test_new.py::test_new\n")
    project.write("tests/test_new.py", "def test_new():\n    pass\n")
    project.write(SETTINGS, json.dumps({**CONFIG, "tests": other}))
    project.commit("another list")
    both = ("--base", project.base, "--head", "HEAD")
    assert "test_the_guide_is_there" in project.ask("tests", *both).stdout
    report = tmp_path / "report.xml"
    case = '<testcase classname="tests.test_new" name="test_new"/>'
    report.write_text(f"<testsuites>{case}</testsuites>", encoding="utf-8")
    assert project.ask("ran", *both, str(report)).returncode == 1


@pytest.mark.parametrize(
    "line",
    ["tests/test_guide.py::test_gone", "tests/test_gone.py::test_x", "tests/test_guide.py", "--x"],
)
def test_a_listed_test_that_does_not_exist_is_red(project: Project, line: str) -> None:
    project.rebase_on(LIST, f"tests/test_guide.py::test_the_guide_is_there\n{line}\n")
    done = project.ask("tests", "--base", project.base, "--head", "HEAD")
    assert done.returncode == 1
    assert line in done.stdout


def test_an_empty_list_is_red(project: Project) -> None:
    project.rebase_on(LIST, "\n")
    done = project.ask("tests", "--base", project.base, "--head", "HEAD")
    assert done.returncode == 1
    assert "is empty" in done.stdout


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ('<testcase classname="tests.test_guide" name="test_the_guide_is_there"/>', 0),
        ('<testcase classname="tests.test_guide" name="test_the_guide_is_there[a]"/>', 0),
        (
            '<testcase classname="tests.test_guide" name="test_the_guide_is_there">'
            "<skipped/></testcase>",
            1,
        ),
        (
            '<testcase classname="tests.test_guide" name="test_the_guide_is_there">'
            "<failure/></testcase>",
            1,
        ),
        (
            '<testcase classname="tests.test_guide" name="test_the_guide_is_there[a]"/>'
            '<testcase classname="tests.test_guide" name="test_the_guide_is_there[b]">'
            "<failure/></testcase>",
            1,
        ),
        ("", 1),
    ],
)
def test_a_listed_test_that_did_not_run_and_pass_is_red(
    project: Project, tmp_path: Path, case: str, code: int
) -> None:
    report = tmp_path / "report.xml"
    report.write_text(f"<testsuites><testsuite>{case}</testsuite></testsuites>", encoding="utf-8")
    both = ("--base", project.base, "--head", "HEAD")
    assert project.ask("ran", *both, str(report)).returncode == code


# --- nobody uses it yet -----------------------------------------------------------------------------


def test_no_workflow_uses_the_rule_yet() -> None:
    """Each project is connected by a card of its own. The first of those takes this test out."""
    for path in sorted((REPO / ".github").rglob("*.yml")):
        assert "text_only" not in path.read_text(encoding="utf-8"), path
