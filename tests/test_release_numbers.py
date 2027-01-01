"""A release's page and its post open with the version, the build and the hex
(DRE-15392).

A surface's script may leave `<runner temp>/release-artifacts/<surface>/
numbers.json`, `{"version": "1.5", "build": 12}`. What this file pins:

  1. with the file, the release page and the Slack post open with the product,
     the version, the build and the released commit's first eight characters,
     by the `release` command the workflow runs;
  2. with no file, the page, the post, the hand-off and every `gh` command are
     what they were before the file existed;
  3. the release's own name does not change: the tag, the page's title, the
     post's tag line and the version the Linear release is written with;
  4. nothing in the pipeline raises, picks or guesses a version: the train
     shows what the script left, and the tag never stands in for it;
  5. a missing, broken or strange file, or a page GitHub refuses, never stops
     or fails a release.

Nothing reaches Slack or GitHub: `urlopen` and the `gh` seam are stubs.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import release_linear  # noqa: E402
import release_slack  # noqa: E402
import release_train  # noqa: E402
import whats_new_release  # noqa: E402

REPO = "example-org/example"
TAG = "example-app-v12"
PREVIOUS = "example-app-v11"
PAGE = f"https://github.com/{REPO}/releases/tag/{TAG}"
HOOK = "https://hooks.slack.com/services/T0000/B0000/fake"
TITLE = "Searching a document now finds words inside tables."
NUMBERS = {"version": "1.5", "build": 47}
SUMMARY = "Two small repairs."
SHA = "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d"
STANDARD = ROOT / "standards" / "release-train.md"
DOC = ROOT / "docs" / "release-train.md"
LEFT_AT = "$RUNNER_TEMP/release-artifacts/app"


def _git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True,
                          env={**os.environ, **(env or {})}).stdout.strip()


class FakeGh:
    """Answers `gh` for one pull request, #7, and one release page."""

    def __init__(self):
        self.pull = f"What's new: improved, everyone: {TITLE}\n"
        self.page = None        # the page's notes; None: no release
        self.refuse = ()        # `gh release <verb>`s GitHub refuses
        self.releases = []      # every `gh release` command, temp paths dropped

    def __call__(self, argv, *, env=None):
        argv = list(argv)
        if argv[:2] == ["gh", "api"]:
            if "/releases/tags/" in argv[2]:
                return 0, "whats-new.json\n", ""
            return 0, json.dumps({"head": "agent/DRE-7-x", "body": self.pull}), ""
        assert argv[:2] == ["gh", "release"], argv
        verb = argv[2]
        self.releases.append([Path(a).name if a.startswith("/") else a
                              for a in argv])
        if verb in self.refuse:
            return 1, "", f"HTTP 502: bad gateway on {verb}\n"
        if verb == "view":
            if self.page is None:
                return 1, "", "release not found\n"
            return 0, (PAGE if "url" in argv else self.page) + "\n", ""
        if "--notes" in argv:
            self.page = argv[argv.index("--notes") + 1]
        if "--notes-file" in argv:
            self.page = Path(argv[argv.index("--notes-file") + 1]).read_text()
        return 0, PAGE + "\n", ""


@pytest.fixture
def lap(tmp_path, monkeypatch):
    """`run(numbers, summary, kind)`: the `release` command and then the Slack
    step, on a caller whose script leaves `numbers` (a document, raw bytes or
    None) and `summary` (text or None)."""
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    repo = tmp_path / "example"
    (repo / ".github" / "bureau").mkdir(parents=True)
    (repo / "infra").mkdir()
    script = repo / "infra" / "release-app.sh"
    gh, sent, linear = FakeGh(), [], []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"ok"

    def urlopen(request, timeout=None):
        sent.append(json.loads(request.data)["text"])
        return Answer()

    monkeypatch.setenv("RUNNER_TEMP", str(temp))
    for name in ("RELEASE_HOLD", "GITHUB_SHA", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(release_slack.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(whats_new_release, "_run", gh)
    monkeypatch.setattr(release_linear, "write",
                        lambda **kwargs: linear.append(kwargs))
    monkeypatch.setattr(release_train, "_record_decision", lambda *a, **k: "")
    monkeypatch.setattr(
        release_train, "fetch_checks", lambda repo, sha: release_train.read_checks(
            [{"name": "ci", "status": "completed", "conclusion": "success"}]))
    monkeypatch.setattr(whats_new_release, "shipped_at",
                        lambda now=None: "2026-12-22T16:38:05-08:00")
    state = {"gh": gh, "sent": sent, "linear": linear, "temp": temp,
             "repo": repo,
             "numbers": temp / "release-artifacts" / "app" / "numbers.json",
             "handoff": release_slack.handoff_path(temp, "app")}

    def run(numbers=None, summary=None, kind="web"):
        text = ("#!/usr/bin/env bash\nset -euo pipefail\n"
                f'git tag -a "{TAG}" -m "release of $RELEASE_SHA" "$RELEASE_SHA"\n'
                f'mkdir -p "{LEFT_AT}"\n')
        for name, left in (("numbers.json", numbers), ("summary.md", summary)):
            if left is None:
                continue
            if isinstance(left, dict):
                left = json.dumps(left)
            source = tmp_path / f"left-{name}"
            source.write_bytes(left if isinstance(left, bytes)
                               else left.encode("utf-8"))
            text += f'cp "{source}" "{LEFT_AT}/{name}"\n'
        script.write_text("#!/usr/bin/env bash\n")
        (repo / "VERSION").write_text("1.5\n")
        surface = {"tag_series": ["example-app-v*"], "paths": ["infra/"],
                   "script": "infra/release-app.sh",
                   "rollback": "make rollback-app VERSION=<tag>",
                   "spacing_minutes": 0, "window": "always", "auto": True,
                   "identity": "example-release-role", "record": "tag"}
        if kind:
            surface["kind"] = kind
        data = repo / ".github" / "bureau" / "release.json"
        data.write_text(json.dumps({"surfaces": {"app": surface}}))
        _git(tmp_path, "init", "-q", "-b", "main", str(repo))
        _git(repo, "config", "user.email", "t@example.com")
        _git(repo, "config", "user.name", "T")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "the start")
        _git(repo, "tag", "-a", PREVIOUS, "-m", "v11",
             env={"GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"})
        script.write_text(text)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "the change (#7)")
        state["sha"] = _git(repo, "rev-parse", "HEAD")
        code = release_train.main([
            "--file", str(data), "--repo-root", str(repo), "--repo", REPO,
            "release", "--sha", state["sha"], "--surface", "app", "--dispatched"])
        environ = {"RUNNER_TEMP": str(temp),
                   **{name: HOOK for name in release_slack.WEBHOOK_SECRETS.values()}}
        assert release_slack.main(["--surface", "app"], environ=environ) == 0
        return code

    state["run"] = run
    return state


def _line(lap, form="1.5 (build 47 · {hex})"):
    return "example app " + form.format(hex=lap["sha"][:8])


# ── 1. both open with the product, the version, the build and the hex ───────


def test_the_page_and_the_post_open_with_the_version_the_build_and_the_hex(lap):
    assert lap["run"](NUMBERS) == 0
    (text,) = lap["sent"]
    assert text.splitlines()[0] == f"{_line(lap)} — web release"
    assert lap["gh"].page.splitlines()[0] == _line(lap)


def test_only_the_posts_first_line_changes(lap):
    assert lap["run"](NUMBERS) == 0
    assert lap["sent"] == [
        f"{_line(lap)} — web release\n"
        f"Summary: 1 change people will see, starting with: {TITLE}\n"
        f"Tag: {TAG}\n"
        "Published: Dec 22, 2026, 4:38 PM PT\n"
        f"What changed:\n• {TITLE}"]


@pytest.mark.parametrize("kind, name", [
    ("mobile", "phone release"), ("package", "package release"),
    ("template", "template release")])
def test_every_kind_of_post_opens_the_same_way(lap, kind, name):
    assert lap["run"](NUMBERS, kind=kind) == 0
    assert lap["sent"][0].splitlines()[0] == f"{_line(lap)} — {name}"


def test_a_surface_with_no_kind_gets_its_page_and_no_post(lap):
    assert lap["run"](NUMBERS, kind=None) == 0
    assert lap["gh"].page.splitlines()[0] == _line(lap)
    assert lap["sent"] == []


def test_a_release_with_nothing_to_say_still_gets_its_page(lap):
    lap["gh"].pull = "What's new: none\n"
    assert lap["run"](NUMBERS) == 0
    assert lap["gh"].page == _line(lap)
    (create,) = [c for c in lap["gh"].releases if c[2] == "create"]
    assert "--latest=false" in create and "--verify-tag" in create


@pytest.mark.parametrize("page, expected", [
    (None, "{line}"),
    ("", "{line}"),
    (f"What's new in {TAG}", "{line}"),
    ("Written by hand.", "{line}\n\nWritten by hand."),
], ids=["no-page", "empty", "the-trains-own-note", "by-hand"])
def test_the_line_goes_above_what_is_on_the_page(lap, page, expected):
    lap["gh"].pull = "What's new: none\n"
    lap["gh"].page = page
    assert lap["run"](NUMBERS) == 0
    assert lap["gh"].page == expected.format(line=_line(lap))


def test_the_line_stands_above_the_scripts_summary_and_the_old_notes(lap):
    lap["gh"].page = "Written by hand."
    assert lap["run"](NUMBERS, SUMMARY) == 0
    assert lap["gh"].page == f"{_line(lap)}\n\n{SUMMARY}\n\nWritten by hand."
    assert lap["sent"][0].startswith(
        f"{_line(lap)} — web release\nSummary:\n{SUMMARY}\n")


def test_a_summary_the_page_already_shows_is_not_repeated(lap):
    lap["gh"].page = f"Notes\n\n{SUMMARY}"
    assert lap["run"](NUMBERS, SUMMARY) == 0
    assert lap["gh"].page == f"{_line(lap)}\n\nNotes\n\n{SUMMARY}"


def test_a_page_that_already_shows_the_line_is_left_alone(capsys):
    gh, line = FakeGh(), "example app 1.5 (build 47 · 1a2b3c4d)"
    gh.page = f"{line}\n\nWritten by hand."
    whats_new_release.write_page(repo=REPO, tag=TAG, text=line,
                                 what="the version line", run=gh, env={})
    assert [c[2] for c in gh.releases] == ["view"]
    assert "already shows the version line" in capsys.readouterr().out


# ── 2. a project that leaves no file looks exactly as it does today ─────────


@pytest.mark.parametrize("kind, name", [("mobile", "phone release"),
                                        ("web", "web release")])
def test_a_project_that_has_not_taken_the_form_looks_exactly_as_today(
        lap, kind, name, capsys):
    assert lap["run"](kind=kind) == 0
    assert lap["sent"] == [
        f"example app — {name}\n"
        f"Summary: 1 change people will see, starting with: {TITLE}\n"
        f"Tag: {TAG}\n"
        "Published: Dec 22, 2026, 4:38 PM PT\n"
        f"What changed:\n• {TITLE}"]
    assert lap["gh"].releases == [
        ["gh", "release", "view", TAG, "--repo", REPO, "--json", "url",
         "--jq", ".url"],
        ["gh", "release", "create", TAG, "whats-new.json", "--repo", REPO,
         "--title", TAG, "--notes", f"What's new in {TAG}", "--verify-tag",
         "--latest=false"]]
    assert set(json.loads(lap["handoff"].read_text())) == {
        "product", "surface", "kind", "tag", "shipped", "items", "collected"}
    assert "numbers.json" not in capsys.readouterr().out


def test_with_no_file_and_nothing_to_say_no_page_is_touched(lap):
    lap["gh"].pull = "What's new: none\n"
    assert lap["run"]() == 0
    assert lap["gh"].releases == []


# ── 3. the release's own name does not change ──────────────────────────────


def test_the_tag_the_title_and_the_linear_release_keep_their_own_name(lap):
    lap["gh"].pull = "What's new: none\n"
    assert lap["run"](NUMBERS) == 0
    assert _git(lap["repo"], "tag", "--list").split() == [PREVIOUS, TAG]
    (create,) = [c for c in lap["gh"].releases if c[2] == "create"]
    assert create[3] == TAG and create[create.index("--title") + 1] == TAG
    assert f"\nTag: {TAG}\n" in lap["sent"][0]
    assert json.loads(lap["handoff"].read_text())["tag"] == TAG
    (written,) = lap["linear"]
    assert written["version"] == TAG


def test_an_existing_pages_title_is_never_edited(lap):
    lap["gh"].page = "Written by hand."
    assert lap["run"](NUMBERS) == 0
    edits = [c for c in lap["gh"].releases if c[2] == "edit"]
    assert edits and not [c for c in edits if "--title" in c or "--tag" in c]


# ── 4. nothing raises, picks or guesses a version ──────────────────────────


def test_no_release_program_raises_a_version(lap):
    before = json.dumps(NUMBERS).encode("utf-8")
    assert lap["run"](before) == 0
    assert lap["numbers"].read_bytes() == before
    assert (lap["repo"] / "VERSION").read_text() == "1.5\n"
    assert _git(lap["repo"], "rev-parse", "HEAD") == lap["sha"]
    assert _git(lap["repo"], "status", "--porcelain") == ""
    assert "example app 1.5 (" in lap["sent"][0]


def test_the_tags_number_never_stands_in_for_a_missing_build(lap):
    assert lap["run"]({"version": "1.5"}) == 0
    assert lap["sent"][0].splitlines()[0] == (
        f"{_line(lap, '1.5 ({hex})')} — web release")
    assert "build" not in lap["gh"].page.splitlines()[0]


def test_the_hex_is_the_released_commit_whatever_the_file_says(lap):
    assert lap["run"]({**NUMBERS, "hex": "ffffffff", "sha": "f" * 40}) == 0
    assert lap["gh"].page.splitlines()[0] == _line(lap)
    assert "ffffffff" not in lap["sent"][0]


# ── the line's forms, as standards/release-stage.md gives them ──────────────


@pytest.mark.parametrize("numbers, sha, expected", [
    ({"version": "1.4", "build": 12}, SHA, "1.4 (build 12 · 1a2b3c4d)"),
    ({"version": "1.4"}, SHA, "1.4 (1a2b3c4d)"),
    ({"version": "1.4", "build": 12}, "", "1.4 (build 12)"),
    ({"build": 12}, SHA, "build 12 · 1a2b3c4d"),
    ({"version": "1.4"}, "", "1.4"),
    ({"build": 12}, "", "build 12"),
    ({"version": "1.0.1", "build": 0}, SHA, "1.0.1 (build 0 · 1a2b3c4d)"),
])
def test_only_a_part_nobody_can_read_is_left_out(numbers, sha, expected):
    assert release_slack.full_line(numbers, sha) == expected


def test_the_forms_are_the_standards_own():
    said = (ROOT / "standards" / "release-stage.md").read_text()
    sha = "0a1b2c3d" + "0" * 32
    both = {"version": "1.4", "build": 12}
    for made in (release_slack.full_line(both, sha),
                 release_slack.full_line({"version": "1.4"}, sha),
                 release_slack.full_line(both, ""),
                 release_slack.full_line({"build": 12}, sha)):
        assert f"`{made}`" in said, made


def test_a_hex_that_is_not_a_commit_is_left_out():
    assert release_slack.full_line({"version": "1.4"}, "main") == "1.4"
    assert release_slack.full_line({"version": "1.4"}, None) == "1.4"


# ── 5. a broken file never stops a release ─────────────────────────────────


@pytest.mark.parametrize("left", [
    b"\xff\xfe\x00bad", b"", b"{", b"[]", b"null", b'"1.5"', b"{}",
    b'{"version": 1.5}', b'{"build": "12"}', b"[" * 1_900 + b"]" * 1_900,
    b'{"build": ' + b"9" * 3_900 + b"}", b" " * 5_000,
], ids=["not-text", "empty", "cut-off", "a-list", "null", "a-word",
        "no-numbers", "only-a-version-that-is-no-text",
        "only-a-build-that-is-text", "nested-too-deep", "an-endless-build",
        "too-long"])
def test_an_unreadable_file_is_one_line_and_todays_release(lap, left, capsys):
    assert lap["run"](left) == 0
    out = capsys.readouterr().out
    assert len([l for l in out.splitlines() if "numbers.json" in l]) == 1, out
    assert "release-train: released" in out
    assert lap["gh"].page == f"What's new in {TAG}"
    assert lap["sent"][0].splitlines()[0] == "example app — web release"
    assert "line" not in json.loads(lap["handoff"].read_text())


def test_a_folder_where_the_file_should_be_is_unreadable(tmp_path):
    path = release_slack.numbers_path(tmp_path, "app")
    assert path == tmp_path / "release-artifacts" / "app" / "numbers.json"
    assert release_slack.read_numbers(path) == ({}, "")
    path.mkdir(parents=True)
    numbers, why = release_slack.read_numbers(path)
    assert numbers == {} and why


@pytest.mark.parametrize("reader, name", [("read_numbers", "numbers.json"),
                                          ("read_summary", "summary.md")])
def test_a_pipe_where_a_file_should_be_is_never_waited_for(tmp_path, reader,
                                                           name):
    """In a process of its own with a time limit: a pipe nobody writes to
    would hold a plain read until the job's own limit."""
    os.mkfifo(tmp_path / name)
    said = subprocess.run(
        [sys.executable, "-c",
         "import sys, pathlib; sys.path.insert(0, sys.argv[1]); "
         "import release_slack; "
         f"print(release_slack.{reader}(pathlib.Path(sys.argv[2]))[1])",
         str(ROOT / "scripts"), str(tmp_path / name)],
        capture_output=True, text=True, timeout=20)
    assert said.stdout.strip() == "not an ordinary file", said.stderr


def test_only_a_small_file_of_numbers_is_read(tmp_path):
    path = tmp_path / "numbers.json"
    text = json.dumps(NUMBERS)
    most = release_slack.MOST_NUMBERS
    path.write_text(text + " " * (most - len(text)))
    assert release_slack.read_numbers(path) == (NUMBERS, "")
    path.write_text(text + " " * (most - len(text) + 1))
    assert release_slack.read_numbers(path) == (
        {}, f"longer than {most:,} characters")


def test_only_a_summary_a_page_can_hold_is_read(tmp_path):
    path = tmp_path / "summary.md"
    most = release_slack.MOST_SUMMARY_FILE
    path.write_text("x" * most)
    assert release_slack.read_summary(path) == ("x" * most, "")
    path.write_text("x" * (most + 1))
    assert release_slack.read_summary(path) == (
        None, f"longer than {most:,} characters")


@pytest.mark.parametrize("version", [
    "", " ", "v1.5", "1", "1.", ".5", "1..5", "1.5-beta", "1.5\n", "١.٥",
    "<!channel>", "1.5 (build 9)", "local copy", "1.2.3.4", "1234567.0",
    1.5, 15, None, True, ["1.5"]])
def test_a_version_that_is_no_version_is_left_out_and_said(tmp_path, version):
    path = release_slack.numbers_path(tmp_path, "app")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"version": version, "build": 12}))
    numbers, why = release_slack.read_numbers(path)
    assert numbers == {"build": 12}
    assert "version" in why and "build" not in why


@pytest.mark.parametrize("build", ["12", "", 12.5, 12.0, -1, None, True, False,
                                   [12], 10 ** 12])
def test_a_build_that_is_no_whole_number_is_left_out_and_said(tmp_path, build):
    path = release_slack.numbers_path(tmp_path, "app")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"version": "1.5", "build": build}))
    numbers, why = release_slack.read_numbers(path)
    assert numbers == {"version": "1.5"}
    assert "build" in why and "version" not in why


def test_a_part_left_out_is_one_line_in_the_log(lap, capsys):
    assert lap["run"]({"version": "1.5", "build": "47"}) == 0
    out = capsys.readouterr().out
    assert len([l for l in out.splitlines() if "numbers.json" in l]) == 1, out
    assert lap["gh"].page.splitlines()[0] == _line(lap, "1.5 ({hex})")


@pytest.mark.parametrize("verb", ["view", "create"])
def test_a_page_github_refuses_never_stops_the_release_or_the_post(lap, verb,
                                                                   capsys):
    lap["gh"].pull = "What's new: none\n"
    lap["gh"].refuse = (verb,)
    assert lap["run"](NUMBERS) == 0
    out = capsys.readouterr().out
    (said,) = [l for l in out.splitlines() if "WARNING" in l]
    assert "the version line is not on the release page" in said and "502" in said
    assert "release-train: released" in out
    assert lap["sent"][0].startswith(_line(lap))


def test_a_reader_that_breaks_never_stops_the_release(lap, monkeypatch, capsys):
    def broken(path):
        raise RuntimeError("boom")
    monkeypatch.setattr(release_slack, "read_numbers", broken)
    assert lap["run"](NUMBERS, SUMMARY) == 0
    assert "release-train: released" in capsys.readouterr().out
    assert lap["gh"].page == SUMMARY
    assert lap["sent"][0].startswith("example app — web release\n")
    assert len(lap["linear"]) == 1


@pytest.mark.parametrize("line", [None, "", "  ", 5, ["1.5"]])
def test_a_hand_off_with_no_readable_line_posts_as_today(line):
    made = release_slack.message(
        {"product": "example", "surface": "app", "kind": "web", "line": line,
         "tag": TAG, "items": [], "collected": True}, None)
    assert made.splitlines()[0] == "example app — web release"


def test_a_line_cannot_smuggle_a_slack_link():
    made = release_slack.message(
        {"product": "example", "surface": "app", "kind": "web",
         "line": "<!channel>", "tag": TAG, "items": [], "collected": True}, None)
    assert made.splitlines()[0] == "example app &lt;!channel&gt; — web release"


# ── the documents ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("page", [DOC, STANDARD], ids=["docs", "standard"])
def test_both_documents_describe_the_file_and_show_the_line(page):
    text = " ".join(page.read_text().split())
    assert "`<runner temp>/release-artifacts/<surface>/numbers.json`" in text
    assert '`{"version": "1.5", "build": 12}`' in text
    assert "`example app 1.5 (build 12 · 1a2b3c4d)`" in text
    assert re.search(r"never (raises|picks|changes)", text)
