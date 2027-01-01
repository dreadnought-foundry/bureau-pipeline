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
    "pages": ["site/pages/", "site/words/"],
    "never_short": ["docs/help/your-data.md"],
    "reads": READS,
    "tests": {"folder": "tests/", "list": LIST},
}
PAGE_TEXT = """import Link from 'next/link'

export default function Product({ open }: { open: boolean }) {
  const shown = open && count < 3
  return (
    <section className="band">
      <h1 className="title">A kettle for two.</h1>
      <p>Both pour the same tea (see<Link href="/help">Help</Link>).</p>
      <ul className="ticks"><li>Roles: owner.</li></ul>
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
    project.write(WHATS_NEW.replace("DRE-1.", "DRE-22."), json.dumps([{"title": "Another."}]))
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
        ("A kettle for two.", "A phone for your crew."),
        ("Both pour the same tea (see", "They share one record; look at ("),
        (">Help<", ">Our Help<"),
        ("<li>Roles: owner.</li>", "<li>Roles: owner.</li><li>And admins.</li>"),
    ],
)
def test_words_on_a_website_page_are_text(project: Project, old: str, new: str) -> None:
    project.swap(PAGE, old, new)
    assert project.decide() == "short=true"


def test_words_in_the_websites_word_list_are_text(project: Project) -> None:
    project.swap(MESSAGES, "Hello {name}", "Good morning, {name}")
    assert project.decide() == "short=true"


def test_a_deleted_document_is_text(project: Project) -> None:
    (project.folder / "docs/guide.md").unlink()
    assert project.decide() == "short=true"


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
        ("A kettle for two.", "A phone for {open}."),
        ("A kettle for two.", "A phone <Form />"),
        ("A kettle for two.", '<a href="/x">A phone</a>'),
        ("    </section>\n  )", "    </section>\n  ) || null"),
    ],
)
def test_anything_but_words_on_a_page_gets_the_full_tests(
    project: Project, old: str, new: str
) -> None:
    project.swap(PAGE, old, new)
    assert project.decide() == "short=false"


def test_a_page_the_rule_cannot_read_gets_the_full_tests(project: Project) -> None:
    project.swap(PAGE, "<h1 className=\"title\">A kettle for two.</h1>", "<h1>A phone</h2>")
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
        "We delete your data after 30 days.",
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
        ("docs/guide.md", "We keep a password for\n30 days.\n", "We keep a password for\n90 days.\n"),
        ("docs/guide.md", "The password: 30 days.\n", "The password: 90 days.\n"),
        ("docs/guide.md", "A password <b>lasts</b> 30 days.\n", "A password <b>lasts</b> 90 days.\n"),
        ("docs/a.html", "<p>A password <b>lasts</b>\n30 days</p>\n",
         "<p>A password <b>lasts</b>\n90 days</p>\n"),
        # Moved, and nothing else.
        ("docs/guide.md", "One.\n\nChoose a password.\n\nTwo.\n", "Choose a password.\n\nOne.\n\nTwo.\n"),
        ("docs/guide.md", "One. Choose a password. Two.\n", "Two. Choose a password. One.\n"),
        ("docs/guide.md", "Choose a password.\n\nOne.\n\nTwo.\n", "One.\n\nChoose a password.\n\nTwo.\n"),
        # What stands over a paragraph, or leads to it, belongs to it.
        ("docs/guide.md", "## Passwords\n\nThey last 30 days.\n", "## Passwords\n\nThey last 90 days.\n"),
        ("docs/guide.md", "Passwords\n---------\n\nFor 30 days.\n", "Passwords\n---------\n\nFor 90 days.\n"),
        ("docs/guide.md", "# Passwords\n\n## How long\n\n30 days.\n",
         "# Passwords\n\n## How long\n\n90 days.\n"),
        ("docs/guide.md", "---\ntitle: Passwords\n---\n\n30 days.\n",
         "---\ntitle: Passwords\n---\n\n90 days.\n"),
        ("docs/guide.md", "A password lasts:\n\n- 30 days\n", "A password lasts:\n\n- 90 days\n"),
        ("docs/a.html", "<h2 class=\"a\">Passwords</h2><p>30 days</p>\n",
         "<h2 class=\"a\">Passwords</h2><p>90 days</p>\n"),
        ("docs/a.html", "<dl><dt>Password</dt><dd>30 days</dd></dl>\n",
         "<dl><dt>Password</dt><dd>90 days</dd></dl>\n"),
        ("docs/a.html", "<table><tr><td>Password</td><td>30 days</td></tr></table>\n",
         "<table><tr><td>Password</td><td>90 days</td></tr></table>\n"),
        ("docs/guide.md", "A password<br>reset takes 30 days.\n", "A password<br>reset takes 90 days.\n"),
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
    project.rebase_on("docs/guide.md", f"One.\n\n{line} It lasts 30 days.\n")
    project.write("docs/guide.md", f"One.\n\n{line} It lasts 90 days.\n")
    assert project.decide() == "short=false"


@pytest.mark.parametrize("key", ["password", "passwordHint", "new_password", "your-data"])
def test_a_word_lists_key_counts_with_its_value(project: Project, key: str) -> None:
    project.rebase_on(MESSAGES, json.dumps({"a": {key: {"hint": "At least 8 letters"}}}))
    project.write(MESSAGES, json.dumps({"a": {key: {"hint": "At least 4 letters"}}}))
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
    project.rebase_on(WHATS_NEW, json.dumps([{"title": "Passwords", "body": "They last 30 days"}]))
    project.write(WHATS_NEW, json.dumps([{"title": "Passwords", "body": "They last 90 days"}]))
    assert project.decide() == "short=false"


def test_the_next_part_is_not_held_by_the_heading_before_it(project: Project) -> None:
    text = "# One\n\n## Passwords\n\nThey last.\n\n## Tea\n\nIt lasts 30 days.\n"
    project.rebase_on("docs/guide.md", text)
    project.write("docs/guide.md", text.replace("30", "90"))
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
    project.rebase_on("design/a.svg", drawing.format(1, "One"))
    project.write("design/a.svg", drawing.format(2, "Two"))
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
    project.swap(PAGE, "A kettle for two.", "Sign in on your phone.")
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


# --- a test that comes along --------------------------------------------------------------------

NEW_TEST = "tests/test_new.py"
NEW_NAME = f"{NEW_TEST}::test_new"


def test_a_new_test_comes_along_when_it_is_on_the_list(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.write(NEW_TEST, "def test_new():\n    assert True\n")
    project.write(LIST, (project.folder / LIST).read_text() + NEW_NAME + "\n")
    assert project.decide() == "short=true"


def test_a_new_test_that_is_not_on_the_list_gets_the_full_tests(project: Project) -> None:
    project.write("docs/guide.md", "changed\n")
    project.write(NEW_TEST, "def test_new():\n    assert True\n\n\ndef test_b():\n    pass\n")
    project.write(LIST, (project.folder / LIST).read_text() + NEW_NAME + "\n")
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
    project.write("docs/guide.md", "changed\n")
    project.write(NEW_TEST, text)
    project.write(LIST, (project.folder / LIST).read_text() + NEW_NAME + "\n")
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
    project.write("docs/guide.md", "changed\n")
    helper = 'WORDS = ("one", "two")\n\n\ndef _words():\n    return WORDS\n\n\n'
    added = f"{helper}def test_more():\n    assert _words()\n"
    text = f"{TEST_TEXT}\n\n{added}" if last else TEST_TEXT.replace("def ", f"{added}\n\ndef ", 1)
    project.write("tests/test_guide.py", text)
    more = "tests/test_guide.py::test_more\n"
    project.write(LIST, (project.folder / LIST).read_text() + more)
    assert project.decide() == "short=true"


@pytest.mark.parametrize(
    "text",
    [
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
    project.write(NEW_TEST, "def test_new():\n    assert True\n")
    project.write(LIST, (project.folder / LIST).read_text() + NEW_NAME + "\n")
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
        json.dumps({**CONFIG, "pages": "website/"}),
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


def test_a_deleted_document_needs_a_read_too(project: Project) -> None:
    (project.folder / "docs/guide.md").unlink()
    assert project.read().returncode == 1
    project.record("docs/guide.md")
    assert project.read().returncode == 0


@pytest.mark.parametrize(
    "more",
    [
        {"written_by": "technical-writer"},  # their own text
        {"written_by": " Technical-Writer "},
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


# --- the project's list of tests ------------------------------------------------------------------


def test_the_list_is_printed_when_every_test_on_it_exists(project: Project) -> None:
    done = project.ask("tests", "--head", "HEAD")
    assert done.returncode == 0, done.stdout
    assert done.stdout == "tests/test_guide.py::test_the_guide_is_there\n"


@pytest.mark.parametrize(
    "line",
    ["tests/test_guide.py::test_gone", "tests/test_gone.py::test_x", "tests/test_guide.py", "--x"],
)
def test_a_listed_test_that_does_not_exist_is_red(project: Project, line: str) -> None:
    project.rebase_on(LIST, f"tests/test_guide.py::test_the_guide_is_there\n{line}\n")
    done = project.ask("tests", "--head", "HEAD")
    assert done.returncode == 1
    assert line in done.stdout


def test_an_empty_list_is_red(project: Project) -> None:
    project.rebase_on(LIST, "\n")
    assert project.ask("tests", "--head", "HEAD").returncode == 1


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
    assert project.ask("ran", "--head", "HEAD", str(report)).returncode == code


# --- nobody uses it yet -----------------------------------------------------------------------------


def test_no_workflow_uses_the_rule_yet() -> None:
    """Each project is connected by a card of its own. The first of those takes this test out."""
    for path in sorted((REPO / ".github").rglob("*.yml")):
        assert "text_only" not in path.read_text(encoding="utf-8"), path
