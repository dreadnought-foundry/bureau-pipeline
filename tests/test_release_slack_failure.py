"""A failed release posts one plain line to the project's Slack channel
(DRE-14455).

Until now a release that failed turned the run red on GitHub and said nothing
in Slack. What this file pins:

  1. a surface script that fails leaves exactly one post: the project, the
     commit that was tried, the cause the script wrote in
     `<runner temp>/release-artifacts/<surface>/failure.json`, the last
     finished release and the link to the run;
  2. with no cause, or one that is not a single plain line, the post says the
     cause isn't known yet, and nothing of the file or the log is shown;
  3. a script that ended well without a good version tag is not called a
     failure of the script: the release may be live, and the post says so;
  4. the second failure in a row says that automatic releases have stopped;
     the refusals after it, a release that never started and a rollback by hand
     post nothing;
  5. a repo that passes no address gets no post, and no post, failed or not,
     changes what the release itself answered.

The train is run as the workflow runs it, with a real script and a real
repository. Nothing reaches Slack or GitHub: both are stubs.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import release_decision  # noqa: E402
import release_slack  # noqa: E402
import release_train  # noqa: E402
from test_release_train_failure_stop import (  # noqa: E402
    History, _caller, _git, _head, deployment)

REPO = "example/product"
SURFACE = "app"
RUN = "50300000002"
RUN_URL = f"https://github.com/{REPO}/actions/runs/{RUN}"
HOOK = "https://hooks.slack.com/services/T0000/B1111/fakeweb"
WEB = "SLACK_RELEASES_WEB_WEBHOOK"
UNKNOWN = "The cause isn't known yet."
STOPPED = ("Automatic releases of this part have stopped until someone starts "
           "one by hand.")
CAUSE = "The database step did not finish, and the version before is running"

#: Writes the failure file it was given, if any, says something in the log
#: that must never be posted, and then ends as `outcome` says.
SCRIPT = """#!/usr/bin/env bash
here="$(cd "$(dirname "$0")/.." && pwd)"
if [ -f "$here/../failure.json" ]; then
  mkdir -p "$RUNNER_TEMP/release-artifacts/$RELEASE_SURFACE"
  cp "$here/../failure.json" "$RUNNER_TEMP/release-artifacts/$RELEASE_SURFACE/failure.json"
fi
echo "LOG TEXT THAT STAYS IN THE LOG"
echo "ERROR TEXT THAT STAYS IN THE LOG" >&2
case "$(cat "$here/../outcome")" in
  fail) exit 1 ;;
  no-tag) exit 0 ;;
  light) git -C "$here" tag "app/v9" "$RELEASE_SHA" ;;
  elsewhere) git -C "$here" tag -a "app/v9" -m released "$RELEASE_SHA~1" ;;
  deferred) echo "deferred: the infrastructure goes first" ;;
  *) git -C "$here" tag -a "app/v9" -m released "$RELEASE_SHA" ;;
esac
"""


class _Answer:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return b"ok"


class Lap:
    """One caller, and one run of the train's release job against it."""

    def __init__(self, tmp_path, monkeypatch):
        self.tmp, self.monkeypatch = tmp_path, monkeypatch
        self.temp = tmp_path / "runner-temp"
        self.temp.mkdir()
        self.history = History()
        self.sent, self.recorded = [], []
        self.recording_fails = None
        self.post_raises = None
        self.repo = _caller(tmp_path)
        (self.repo / "infra" / "release.sh").write_text(SCRIPT)
        self.declare(kind="web")
        self.environ = {"RUNNER_TEMP": str(self.temp), WEB: HOOK}

        monkeypatch.setenv("RUNNER_TEMP", str(self.temp))
        monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_run")
        monkeypatch.setenv("GITHUB_RUN_ID", RUN)
        monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
        monkeypatch.delenv("GITHUB_SHA", raising=False)
        monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
        monkeypatch.delenv(release_train.ENV_HOLD, raising=False)
        self.checks = release_train.Checks("green", "ok")
        monkeypatch.setattr(release_train, "fetch_checks",
                            lambda _repo, _sha: self.checks)
        monkeypatch.setattr(release_train, "fetch_decision_page",
                            lambda _repo, n: self.history.page(n))
        # What happens after a deferral is not this file's subject.
        monkeypatch.setattr(release_train.release_deferral, "report",
                            lambda *a, **k: None)
        monkeypatch.setattr(release_train, "start_infra_deploy",
                            lambda *a, **k: None)
        monkeypatch.setattr(release_decision, "gh", self._gh)
        monkeypatch.setattr(release_slack.urllib.request, "urlopen",
                            self._urlopen)

    def _gh(self, path, body):
        if self.recording_fails:
            raise RuntimeError(self.recording_fails)
        self.recorded.append((path, body))
        return {"id": 7}

    def _urlopen(self, request, timeout=None):
        self.sent.append(json.loads(request.data.decode("utf-8"))["text"])
        if self.post_raises is not None:
            raise self.post_raises
        return _Answer()

    def declare(self, **changes):
        path = self.repo / ".github" / "bureau" / "release.json"
        data = json.loads(path.read_text())
        entry = data["surfaces"][SURFACE]
        for name, value in changes.items():
            if value is None:
                entry.pop(name, None)
            else:
                entry[name] = value
        path.write_text(json.dumps(data, indent=2) + "\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "the caller declares itself")

    def finished(self, tag="app/v1"):
        """An earlier release that ended well, and a commit after it. Its tag
        is dated in the past: two tags cut in one second have no newest."""
        with self.monkeypatch.context() as earlier:
            earlier.setenv("GIT_COMMITTER_DATE", "2026-07-15T09:00:00-07:00")
            _git(self.repo, "tag", "-a", tag, "-m", "released", "HEAD")
        (self.repo / "app" / "main.txt").write_text("next\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "a change to release")

    def wrote(self, text):
        (self.tmp / "failure.json").write_text(
            text if isinstance(text, str) else json.dumps(text))

    def train(self, outcome="fail", *extra):
        (self.tmp / "outcome").write_text(outcome)
        return release_train.main([
            "--repo", REPO, "--repo-root", str(self.repo),
            "--file", str(self.repo / ".github" / "bureau" / "release.json"),
            "release", "--sha", _head(self.repo), "--surface", SURFACE, *extra])

    def post(self):
        return release_slack.main(["--surface", SURFACE], environ=self.environ)

    def commit(self):
        return _head(self.repo)[:7]


@pytest.fixture
def lap(tmp_path, monkeypatch):
    return Lap(tmp_path, monkeypatch)


# ── 1. a failed script, with the cause it wrote ─────────────────────────────


def test_a_failed_release_posts_one_line_with_the_cause(lap, capsys):
    lap.finished()
    lap.wrote({"cause": CAUSE})

    assert lap.train() == 1
    assert lap.post() == 0

    assert lap.sent == [
        f"product app: release failed at commit {lap.commit()}. "
        f"Cause: {CAUSE}. Last finished release: app/v1. Run: <{RUN_URL}>"]
    assert HOOK not in capsys.readouterr().out


def test_the_version_that_was_tried_is_named_when_the_script_wrote_it(lap):
    lap.finished()
    lap.wrote({"cause": CAUSE, "version": "1.5.12"})
    lap.train()
    lap.post()
    (text,) = lap.sent
    assert f"release failed at commit {lap.commit()} (version 1.5.12). " in text


@pytest.mark.parametrize("version", [None, "", 12, "1.5\n12", ["1.5.12"]])
def test_a_version_that_is_no_plain_text_is_left_out(lap, version):
    lap.wrote({"cause": CAUSE, "version": version})
    lap.train()
    lap.post()
    (text,) = lap.sent
    assert "version" not in text.replace(CAUSE, "")
    assert f"Cause: {CAUSE}." in text


@pytest.mark.parametrize("written, shown", [
    ("It stopped.", "Cause: It stopped. Last"),
    ("  It stopped  ", "Cause: It stopped. Last"),
    ("Did it stop?", "Cause: Did it stop? Last"),
])
def test_the_cause_ends_with_one_mark(lap, written, shown):
    lap.wrote({"cause": written})
    lap.train()
    lap.post()
    assert shown in lap.sent[0]


def test_a_long_cause_is_cut_at_two_hundred_characters(lap):
    lap.wrote({"cause": "a" * 201})
    lap.train()
    lap.post()
    assert f"Cause: {'a' * 200}… Last" in lap.sent[0]
    lap.sent.clear()
    lap.wrote({"cause": "a" * 200})
    lap.train()
    lap.post()
    assert f"Cause: {'a' * 200}. Last" in lap.sent[0]


def test_a_cause_cannot_make_a_link_or_a_mention(lap):
    lap.wrote({"cause": "<!channel> see <https://evil.example|here> & more"})
    lap.train()
    lap.post()
    assert ("Cause: &lt;!channel&gt; see &lt;https://evil.example|here&gt; "
            "&amp; more.") in lap.sent[0]


def test_a_first_release_that_fails_names_no_earlier_one(lap):
    lap.wrote({"cause": CAUSE})
    lap.train()
    lap.post()
    assert "Last finished release: none yet." in lap.sent[0]


def test_the_post_never_says_what_the_train_cannot_know(lap):
    lap.finished()
    lap.train()
    lap.post()
    said = lap.sent[0].lower()
    for claim in ("nothing", "unchanged", "rolled back", "put back",
                  "still running", "is live"):
        assert claim not in said, claim


# ── 2. no cause ─────────────────────────────────────────────────────────────


def test_without_a_cause_the_line_says_it_is_not_known_yet(lap):
    lap.finished()
    assert lap.train() == 1
    assert lap.post() == 0
    assert lap.sent == [
        f"product app: release failed at commit {lap.commit()}. {UNKNOWN} "
        f"Last finished release: app/v1. Run: <{RUN_URL}>"]


@pytest.mark.parametrize("written", [
    "{not json", "[]", "\"SECRETIVE\"", "{}", {"cause": ""}, {"cause": "   "},
    {"cause": 7}, {"cause": None}, {"cause": ["SECRETIVE"]},
    {"cause": "SECRETIVE line one\nSECRETIVE line two"},
    {"cause": "SECRETIVE\x1b[31m red"}, {"cause": "SECRETIVE\u2028two"},
], ids=["broken", "list", "text", "no-cause", "empty", "blank", "number",
        "null", "nested", "two-lines", "terminal-code", "line-separator"])
def test_a_file_with_no_single_plain_line_shows_nothing_of_itself(
        lap, capsys, written):
    lap.wrote(written)
    lap.train()
    capsys.readouterr()
    assert lap.post() == 0
    (text,) = lap.sent
    assert UNKNOWN in text and "Cause:" not in text
    assert "SECRETIVE" not in text
    out = capsys.readouterr().out
    assert "failure.json" in out and "SECRETIVE" not in out


def test_a_failure_file_that_is_not_text_is_no_cause(lap):
    path = release_slack.failure_path(lap.temp, SURFACE)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe\x00")
    lap.train()
    assert lap.post() == 0
    assert UNKNOWN in lap.sent[0]


def test_no_text_of_the_log_is_ever_posted(lap):
    for written in (None, {"cause": CAUSE}):
        if written:
            lap.wrote(written)
        lap.train()
        lap.post()
    assert len(lap.sent) == 2
    for text in lap.sent:
        assert "LOG TEXT" not in text and "ERROR TEXT" not in text
        assert "\n" not in text


# ── 3. the script ended well and its tag did not hold ───────────────────────


@pytest.mark.parametrize("outcome", ["no-tag", "light", "elsewhere"])
def test_a_missing_or_wrong_tag_says_the_release_may_be_live(lap, outcome):
    lap.finished()
    lap.wrote({"cause": CAUSE})
    assert lap.train(outcome) == 1
    assert lap.post() == 0
    assert lap.sent == [
        "product app: the release ran, but its version tag is missing or "
        "wrong, so it may be live. Last finished release: app/v1. "
        f"Run: <{RUN_URL}>"]


# ── 4. the second failure in a row, and what posts nothing ──────────────────


@pytest.mark.parametrize("before", release_train.FAILED_RELEASES)
@pytest.mark.parametrize("extra", [(), ("--dispatched",)],
                         ids=["by-itself", "by-hand"])
def test_the_second_failure_in_a_row_says_the_train_stopped(lap, before, extra):
    lap.history.records = [deployment("current", 3), deployment(before, 2),
                           deployment("released", 1)]
    lap.train("fail", *extra)
    lap.post()
    (text,) = lap.sent
    assert text.endswith(f"Run: <{RUN_URL}>. {STOPPED}")


@pytest.mark.parametrize("codes", [(), ("released",), ("released", "script-failed"),
                                   ("ci-red", "ci-red")])
def test_a_failure_after_anything_else_does_not_say_so(lap, codes):
    lap.history.records = [deployment(code, 10 + n)
                           for n, code in enumerate(codes)]
    lap.train()
    lap.post()
    assert STOPPED not in lap.sent[0]


def test_a_part_only_ever_released_by_hand_does_not_say_so(lap):
    lap.declare(auto=False)
    lap.history.records = [deployment("script-failed", 2)]
    assert lap.train("fail", "--dispatched") == 1
    lap.post()
    (text,) = lap.sent
    assert STOPPED not in text


def test_a_failure_that_was_not_recorded_does_not_say_so(lap):
    """The stop counts the train's own records, so a failure GitHub did not
    take is not counted and the train will try again."""
    lap.history.records = [deployment("script-failed", 2)]
    lap.recording_fails = "HTTP 502"
    lap.train()
    lap.post()
    assert STOPPED not in lap.sent[0]


def test_records_that_cannot_be_read_do_not_say_so(lap, monkeypatch):
    def broken(_repo, _n):
        raise RuntimeError("HTTP 502")
    monkeypatch.setattr(release_train, "fetch_decision_page", broken)
    assert lap.train() == 1
    assert lap.post() == 0
    assert len(lap.sent) == 1 and STOPPED not in lap.sent[0]


def test_the_refusals_after_the_stop_post_nothing(lap):
    lap.history.records = [deployment("script-failed", 2),
                           deployment("script-failed", 1)]
    assert lap.train() == 1
    assert lap.post() == 0
    assert lap.sent == []


def test_a_release_that_never_started_posts_nothing(lap):
    lap.checks = release_train.Checks("red", "a check failed")
    assert lap.train() == 1
    assert lap.post() == 0
    assert lap.sent == []


def test_a_deferral_posts_nothing(lap):
    assert lap.train("deferred") == 0
    assert lap.post() == 0
    assert lap.sent == []


def test_a_rollback_by_hand_that_fails_posts_nothing(lap, monkeypatch):
    for code in ("rollback-failed", *release_train.FAILED_RELEASES):
        failed = release_train.Decision(release_train.REFUSE, code, "it failed")

        def rollback(*_args, on_decided=None, **_kwargs):
            on_decided(failed)
            return failed

        monkeypatch.setattr(release_train, "rollback", rollback)
        assert lap.train("fail", "--rollback-to", "app/v1") == 1
        assert lap.post() == 0
    assert lap.sent == []


# ── 5. no address, no kind, and a post that fails ───────────────────────────


def test_a_repo_that_passes_no_address_gets_no_post(lap, capsys):
    del lap.environ[WEB]
    assert lap.train() == 1
    capsys.readouterr()
    assert lap.post() == 0
    assert lap.sent == []
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1 and WEB in out


def test_a_surface_that_declares_no_kind_gets_no_post_and_no_extra_read(lap):
    lap.declare(kind=None)
    assert lap.train("fail", "--dispatched") == 1
    assert lap.post() == 0
    assert lap.sent == [] and lap.history.asked == []


@pytest.mark.parametrize("error", [
    TimeoutError(HOOK), urllib.error.URLError(HOOK), ValueError(HOOK)])
def test_a_failing_post_changes_nothing_about_the_release(lap, capsys, error):
    lap.post_raises = error
    assert lap.train() == 1
    records = list(lap.recorded)
    capsys.readouterr()
    assert lap.post() == 0
    assert lap.recorded == records
    out = capsys.readouterr().out
    assert "not posted" in out and "fakeweb" not in out


def test_a_hand_off_that_cannot_be_written_changes_nothing(lap, capsys):
    (lap.temp / release_slack.FAILED_DIR).write_text("a file is in the way")
    assert lap.train() == 1
    out = capsys.readouterr().out
    assert "not written" in out
    assert [body["payload"]["code"] for path, body in lap.recorded
            if path.endswith("/deployments")] == ["script-failed"]


def test_a_release_that_worked_never_reads_a_failure_file(lap):
    """The script may leave one behind and still end well."""
    lap.temp.joinpath("release-published").mkdir()
    release_slack.handoff_path(lap.temp, SURFACE).write_text(json.dumps({
        "product": "product", "surface": SURFACE, "kind": "web",
        "tag": "app/v2", "shipped": "2026-12-22T16:38:05-08:00", "items": [],
        "collected": True}))
    path = release_slack.failure_path(lap.temp, SURFACE)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"cause": CAUSE}))
    lap.post()
    (text,) = lap.sent
    assert "failed" not in text and CAUSE not in text


# ── 6. the workflow and the documents ───────────────────────────────────────


def _release_steps():
    text = (ROOT / ".github" / "workflows" / "release-train.yml").read_text()
    return yaml.safe_load(text)["jobs"]["release"]["steps"]


def test_the_post_step_also_runs_after_a_failed_release():
    (step,) = [s for s in _release_steps()
               if s.get("name") == "Post the release to Slack"]
    assert step["if"] == "always()"
    assert step["continue-on-error"] is True
    # The release's own step keeps its result: nothing makes it forgiving.
    (surface,) = [s for s in _release_steps()
                  if s.get("name") == "Run the surface"]
    assert "continue-on-error" not in surface


@pytest.mark.parametrize("page", ["standards/release-train.md",
                                  "docs/release-train.md"])
def test_each_document_describes_the_failure_file(page):
    text = " ".join((ROOT / page).read_text().split())
    assert "`<runner temp>/release-artifacts/<surface>/failure.json`" in text
    assert "DRE-14455" in text
    assert UNKNOWN in text
    assert re.search(r"200\s+characters", text)
