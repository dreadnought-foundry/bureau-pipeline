"""A release script's own summary reaches the Slack post and the GitHub release
page (DRE-12618).

A surface's script may leave `<runner temp>/release-artifacts/<surface>/
summary.md`. What this file pins:

  1. the post and the page carry the same text, read once from that one file,
     by the `release` command the workflow runs — with What's-new items and
     with none, on a release page that exists and on one that does not;
  2. with no file, the hand-off, the post and every `gh` command are what they
     were before the file existed;
  3. Slack's control characters are escaped, and a summary longer than
     `MOST_SUMMARY` characters is cut with a link to the release page;
  4. an unreadable or empty summary, or a page GitHub refuses, is one line and
     never a failed release.

Nothing reaches Slack or GitHub: `urlopen` and the `gh` seam are stubs.
"""

from __future__ import annotations

import json
import os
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

REPO = "dreadnought-foundry/foundry"
TAG = "foundry-keel-v2"
PREVIOUS = "foundry-keel-v1"
PAGE = f"https://github.com/{REPO}/releases/tag/{TAG}"
HOOK = "https://hooks.slack.com/services/T0000/B0000/fake"
SUMMARY = ("keel-cli 1.1.1\n"
           "- `keel check` reads a config of any size.\n"
           "- keel-core is unchanged.")
TITLE = "Searching a document now finds words inside tables."
ITEM_BODY = f"What's new: improved, everyone: {TITLE}\n"

SCRIPT = f"""#!/usr/bin/env bash
set -euo pipefail
git tag -a "{TAG}" -m "release of $RELEASE_SHA" "$RELEASE_SHA"
"""


def _git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True,
                          env={**os.environ, **(env or {})}).stdout.strip()


class FakeGh:
    """Answers `gh` for one pull request, #7, and one release page."""

    def __init__(self):
        self.pull = ITEM_BODY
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
    """`run(kind, summary)`: the `release` command and then the Slack step, on
    a caller whose script leaves `summary` (bytes, text or None)."""
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    repo = tmp_path / "foundry"
    (repo / ".github" / "bureau").mkdir(parents=True)
    (repo / "infra").mkdir()
    script = repo / "infra" / "release-keel.sh"
    gh, sent = FakeGh(), []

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
    monkeypatch.setattr(release_linear, "write", lambda **kwargs: None)
    monkeypatch.setattr(release_train, "_record_decision", lambda *a, **k: "")
    monkeypatch.setattr(
        release_train, "fetch_checks", lambda repo, sha: release_train.read_checks(
            [{"name": "ci", "status": "completed", "conclusion": "success"}]))
    monkeypatch.setattr(whats_new_release, "shipped_at",
                        lambda now=None: "2026-12-22T16:38:05-08:00")

    def run(kind="package", summary=None):
        text = SCRIPT
        if summary is not None:
            left = tmp_path / "left.md"
            left.write_bytes(summary if isinstance(summary, bytes)
                             else summary.encode("utf-8"))
            text += ('mkdir -p "$RUNNER_TEMP/release-artifacts/keel"\n'
                     f'cp "{left}" "$RUNNER_TEMP/release-artifacts/keel/summary.md"\n')
        script.write_text("#!/usr/bin/env bash\n")
        surface = {"tag_series": ["foundry-keel-v*"], "paths": ["infra/"],
                   "script": "infra/release-keel.sh",
                   "rollback": "make rollback-keel VERSION=<tag>",
                   "spacing_minutes": 0, "window": "always", "auto": True,
                   "identity": "foundry-release-role", "record": "tag"}
        if kind:
            surface["kind"] = kind
        data = repo / ".github" / "bureau" / "release.json"
        data.write_text(json.dumps({"surfaces": {"keel": surface}}))
        _git(tmp_path, "init", "-q", "-b", "main", str(repo))
        _git(repo, "config", "user.email", "t@example.com")
        _git(repo, "config", "user.name", "T")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "the start")
        _git(repo, "tag", "-a", PREVIOUS, "-m", "v1",
             env={"GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"})
        script.write_text(text)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "the change (#7)")
        code = release_train.main([
            "--file", str(data), "--repo-root", str(repo), "--repo", REPO,
            "release", "--sha", _git(repo, "rev-parse", "HEAD"),
            "--surface", "keel", "--dispatched"])
        environ = {"RUNNER_TEMP": str(temp),
                   **{name: HOOK for name in release_slack.WEBHOOK_SECRETS.values()}}
        assert release_slack.main(["--surface", "keel"], environ=environ) == 0
        return code

    return {"run": run, "gh": gh, "sent": sent, "temp": temp,
            "handoff": release_slack.handoff_path(temp, "keel")}


# ── 1. one file, the same text in both places ──────────────────────────────


@pytest.mark.parametrize("kind", ["package", "template", "mobile", "web"])
@pytest.mark.parametrize("pull", [ITEM_BODY, "What's new: none\n"],
                         ids=["items", "no-items"])
def test_the_post_and_the_page_carry_the_files_text(lap, kind, pull):
    lap["gh"].pull = pull
    assert lap["run"](kind, SUMMARY + "\n") == 0
    assert lap["gh"].page == SUMMARY
    (text,) = lap["sent"]
    assert f"\nSummary:\n{SUMMARY}\n" in text
    # The written summary says what changed, so the built list never says it again.
    assert "What changed:" not in text and TITLE not in text
    # An empty list beside a written summary would read as a contradiction.
    assert "No What's new lines" not in text
    assert "lists no changes" not in text


def test_the_whole_post_of_a_package(lap):
    lap["gh"].pull = "What's new: none\n"
    assert lap["run"]("package", SUMMARY) == 0
    assert lap["sent"] == [
        "foundry keel — package release\n"
        f"Summary:\n{SUMMARY}\n"
        f"Tag: {TAG}\n"
        "Published: Dec 22, 2026, 4:38 PM PT"]


def test_a_surface_with_no_kind_gets_its_page_and_no_post(lap):
    assert lap["run"](None, SUMMARY) == 0
    assert lap["gh"].page == SUMMARY
    assert lap["sent"] == []


def test_a_page_made_for_the_summary_never_takes_the_latest_pointer(lap):
    lap["gh"].pull = "What's new: none\n"
    assert lap["run"]("package", SUMMARY) == 0
    (create,) = [c for c in lap["gh"].releases if c[2] == "create"]
    assert create[3] == TAG
    assert "--latest=false" in create and "--verify-tag" in create
    assert create[create.index("--title") + 1] == TAG


def test_an_empty_page_the_script_made_is_filled(lap):
    lap["gh"].page = ""
    assert lap["run"]("package", SUMMARY) == 0
    assert lap["gh"].page == SUMMARY


def test_notes_already_on_the_page_are_kept_below_the_summary(lap):
    lap["gh"].page = "Written by hand."
    assert lap["run"]("package", SUMMARY) == 0
    assert lap["gh"].page == f"{SUMMARY}\n\nWritten by hand."


def test_a_page_that_already_shows_the_summary_is_left_alone(lap):
    lap["gh"].page = f"Notes\r\n\r\n{SUMMARY}\n".replace("\n", "\r\n")
    assert lap["run"]("package", SUMMARY) == 0
    assert not [c for c in lap["gh"].releases if c[2] == "edit"]


# ── 2. no file: exactly as before ──────────────────────────────────────────


@pytest.mark.parametrize("kind, name", [("mobile", "phone release"),
                                        ("web", "web release")])
def test_with_no_summary_the_post_the_page_and_the_hand_off_are_unchanged(
        lap, kind, name, capsys):
    assert lap["run"](kind) == 0
    assert lap["sent"] == [
        f"foundry keel — {name}\n"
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
    assert "summary.md" not in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["mobile", "web"])
def test_with_no_summary_and_no_items_no_page_is_touched(lap, kind):
    lap["gh"].pull = "What's new: none\n"
    assert lap["run"](kind) == 0
    assert lap["gh"].releases == []
    (text,) = lap["sent"]
    assert text.endswith("No What's new lines in this release")


# ── 3. escaped, and cut with a link ────────────────────────────────────────


def test_slacks_markup_is_escaped_in_the_post_and_plain_on_the_page(lap):
    said = "See <https://evil.example|here> & <!channel>."
    assert lap["run"]("package", said) == 0
    assert lap["gh"].page == said
    (text,) = lap["sent"]
    assert ("See &lt;https://evil.example|here&gt; &amp; &lt;!channel&gt;."
            in text.splitlines())


def _shown(text):
    return text.split("\nSummary:\n", 1)[1].split("\nTag: ", 1)[0]


def test_a_long_summary_is_cut_with_a_link_and_whole_on_the_page(lap):
    long = "\n".join(f"- change {n} & more" for n in range(400))
    assert lap["run"]("package", long) == 0
    assert lap["gh"].page == long
    shown, link = _shown(lap["sent"][0]).rsplit("\n", 1)
    assert link == f"Full summary: <{PAGE}>"
    assert shown.endswith("…")
    plain = shown[:-1].replace("&amp;", "&")
    assert long.startswith(plain)
    assert release_slack.MOST_SUMMARY - 40 < len(plain) <= release_slack.MOST_SUMMARY


@pytest.mark.parametrize("over, cut", [(0, False), (1, True)])
def test_the_cut_is_at_the_stated_length(lap, over, cut):
    said = "x" * (release_slack.MOST_SUMMARY + over)
    assert lap["run"]("package", said) == 0
    assert ("Full summary:" in lap["sent"][0]) is cut


def test_one_very_long_word_does_not_empty_the_cut_summary(lap):
    assert lap["run"]("package", "See " + "x" * 5000) == 0
    shown = _shown(lap["sent"][0]).splitlines()[0]
    assert len(shown) == release_slack.MOST_SUMMARY + 1


# ── 4. never a failed or held release ──────────────────────────────────────


@pytest.mark.parametrize("left", [b"\xff\xfe\x00bad", b"", b" \n\n"],
                         ids=["not-text", "empty", "blank"])
def test_an_unreadable_summary_is_one_line_and_todays_post(lap, left, capsys):
    assert lap["run"]("web", left) == 0
    out = capsys.readouterr().out
    assert len([l for l in out.splitlines() if "summary.md" in l]) == 1, out
    assert "release-train: released" in out
    assert lap["gh"].page == f"What's new in {TAG}"
    assert "Summary: 1 change people will see" in lap["sent"][0]
    assert HOOK not in out


def test_a_folder_where_the_summary_should_be_is_unreadable(tmp_path):
    path = release_slack.summary_path(tmp_path, "keel")
    assert path == tmp_path / "release-artifacts" / "keel" / "summary.md"
    assert release_slack.read_summary(path) == (None, "")
    path.mkdir(parents=True)
    text, why = release_slack.read_summary(path)
    assert text is None and why


@pytest.mark.parametrize("verb", ["view", "create"])
def test_a_page_github_refuses_is_one_line_and_the_post_still_goes(lap, verb,
                                                                   capsys):
    lap["gh"].pull = "What's new: none\n"
    lap["gh"].refuse = (verb,)
    assert lap["run"]("package", SUMMARY) == 0
    out = capsys.readouterr().out
    said = [l for l in out.splitlines() if "WARNING" in l]
    assert len(said) == 1 and "502" in said[0], out
    assert "release-train: released" in out
    assert SUMMARY in lap["sent"][0]


@pytest.mark.parametrize("page, verb", [(None, "create"), ("By hand.", "edit")])
def test_a_page_write_github_refuses_is_said_and_never_called_done(capsys, page,
                                                                   verb):
    gh = FakeGh()
    gh.page, gh.refuse = page, (verb,)
    whats_new_release.write_page(repo=REPO, tag=TAG, text=SUMMARY, run=gh, env={})
    (line,) = capsys.readouterr().out.splitlines()
    assert "WARNING" in line and f"gh release {verb} {TAG} failed" in line
    assert "502" in line
    assert "is on the release page" not in line


def test_a_page_write_that_raises_is_one_line(capsys):
    def run(argv, *, env=None):
        raise FileNotFoundError("gh")
    assert whats_new_release.write_page(
        repo=REPO, tag=TAG, text=SUMMARY, run=run, env={}) is None
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1 and "WARNING" in out
