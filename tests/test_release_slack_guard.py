"""What a failed release's line may hold, and a release that is cut off.

Two things DRE-14455 left open. What this file pins:

  1. the check: a cause that looks like it holds a key, an account number or an
     email address is not posted. The line says that the cause isn't known yet,
     and neither the post nor the log quotes it. The version is checked too;
  2. ordinary causes still go through;
  3. the mark: a release whose job is stopped while the project's script is
     running leaves one line that says it was cut off, and that it isn't known
     how far it got;
  4. a release that ended is never called cut off, and one that never reached
     its script posts nothing.

Every value below that looks like a key is invented, and put together here so
that no scanner takes this file for a leak.
"""

from __future__ import annotations

import shutil

import pytest

from test_release_slack_failure import (  # noqa: F401 — `lap` is the fixture
    CAUSE, RUN_URL, STOPPED, UNKNOWN, ROOT, _release_steps, lap)

import release_slack  # noqa: E402
import release_train  # noqa: E402
import secret_shapes  # noqa: E402

LETTERS = "Zk3Rq9Tm2Wx7Lp4Vd8Hs"

#: One invented value for every shape the pipeline's shared list knows.
KEYS = {
    "github-token": "gh" + "p_" + LETTERS,
    "anthropic-key": "sk-" + "ant-api03-" + LETTERS,
    "aws-access-key-id": "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "linear-key": "lin_" + "api_" + LETTERS,
    "slack-token": "xo" + "xb-" + LETTERS,
    "jwt": ".".join(["ey" + "J" + LETTERS, "ey" + "J" + LETTERS, LETTERS]),
    "pem-private-key": "-----BEGIN " + "RSA PRIVATE KEY-----",
}

HELD_BACK = {
    "account-number": "in account 123456789012",
    "account-number-dashes": "in account 1234-5678-9012",
    "account-number-spaces": "in account 1234 5678 9012",
    "account-number-dots": "in account 1234.5678.9012",
    "account-number-long-dash": "in account 1234\u20135678\u20139012",
    "account-number-wide-digits": "in account \uff11\uff12\uff13\uff14\uff15\uff16"
                                  "\uff17\uff18\uff19\uff10\uff11\uff12",
    "account-number-in-a-word": "bucket files-123456789012-prod is missing",
    "bank-account": "account 987654321 was refused",
    "cloud-name": "no right to arn:aws:s3:::files",
    "cloud-name-capitals": "no right to ARN:AWS:S3:::files",
    "email": "the invitation to sam@example.com did not go out",
    "email-in-brackets": "sent to <sam.lee+test@mail.example.com>",
    "address-with-a-password": "postgres://app:hunter@db.internal/app",
    "address-with-a-password-here": "postgres://app:hunter@localhost/app",
    "slack-address": "no answer from hooks.slack.com/services",
    "said-password": "password=hunter",
    "said-token": "TOKEN: hunter",
    "said-api-key": "api_key = hunter",
    "unknown-key": "the service refused " + LETTERS + "Ab1Cd2",
    "unknown-key-in-pieces": "the service refused Zk3Rq/9Tm2+Wx7Lp/4Vd8Hs",
    "unknown-key-hex": "the service refused " + "9f8e7d6c" * 4,
    **KEYS,
}


# ── 1. what is held back ────────────────────────────────────────────────────


def test_every_shape_of_the_shared_list_is_tried():
    assert set(KEYS) == set(secret_shapes.SHAPES)
    for name, value in KEYS.items():
        assert secret_shapes.SHAPES[name].search(value), name


@pytest.mark.parametrize("cause", HELD_BACK.values(), ids=HELD_BACK.keys())
def test_a_cause_that_may_hold_something_private_is_not_posted(
        lap, capsys, cause):  # noqa: F811
    lap.finished()
    lap.wrote({"cause": cause, "version": "1.5.12"})
    assert lap.train() == 1
    capsys.readouterr()
    assert lap.post() == 0
    assert lap.sent == [
        f"product app: release failed at commit {lap.commit()} "
        f"(version 1.5.12). {UNKNOWN} Last finished release: app/v1. "
        f"Run: <{RUN_URL}>"]
    out = capsys.readouterr().out
    assert "held back" in out
    assert cause not in out


def test_what_stands_after_the_cut_is_checked_too(lap):  # noqa: F811
    """The whole cause is read, not only the part that would be shown."""
    lap.wrote({"cause": "a" * 195 + " 123456789012"})
    lap.train()
    lap.post()
    assert UNKNOWN in lap.sent[0]


def test_a_cause_as_long_as_a_log_is_held_back(lap):  # noqa: F811
    lap.wrote({"cause": "a word " * 1_000})
    lap.train()
    lap.post()
    assert UNKNOWN in lap.sent[0] and "a word" not in lap.sent[0]


@pytest.mark.parametrize("version", [
    "123456789012", "sam@example.com", KEYS["github-token"]])
def test_the_version_is_checked_too(lap, capsys, version):  # noqa: F811
    lap.wrote({"cause": CAUSE, "version": version})
    lap.train()
    capsys.readouterr()
    lap.post()
    (text,) = lap.sent
    assert "version" not in text.replace(CAUSE, "") and version not in text
    assert f"Cause: {CAUSE}." in text
    out = capsys.readouterr().out
    assert "held back" in out and version not in out


# ── 2. what still goes through ──────────────────────────────────────────────


@pytest.mark.parametrize("cause", [
    CAUSE,
    "The database step 0078 did not finish",
    "Version 1.5.12 did not start, and version 1.5.11 is running again",
    "Commit 1a2b3c4 is older than the last release, deltasolv-app-v262",
    "No answer after 300 seconds, from 9:41 to 9:46 AM PT on Dec 29, 2026",
    "The build of 2026-12-29 18:02:30 ran out of time",
    "4,812 of 12,000 files were copied",
    "The step backend/app/migrations/versions/0078 stopped",
    "The sign-in check failed: the key page did not open",
    "The package @keel/import 0.3.0 could not be installed",
], ids=lambda cause: cause[:24])
def test_an_ordinary_cause_is_posted(lap, cause):  # noqa: F811
    lap.wrote({"cause": cause})
    lap.train()
    lap.post()
    assert f"Cause: {cause}." in lap.sent[0]


# ── 3. a release that is cut off ────────────────────────────────────────────


def _cut_off(lap):  # noqa: F811
    return (f"product app: the release was cut off at commit {lap.commit()}, "
            f"so it isn't known how far it got. Last finished release: "
            f"app/v1. Run: <{RUN_URL}>")


def test_the_mark_stands_while_the_script_is_running(lap):  # noqa: F811
    """The script itself keeps a copy of the runner's folder as it stands
    while it runs: what a job stopped at that moment leaves behind."""
    lap.finished()
    script = lap.repo / "infra" / "release.sh"
    script.write_text(script.read_text().replace(
        'echo "LOG TEXT', 'cp -R "$RUNNER_TEMP" "$here/../cut-here"\n'
                          'echo "LOG TEXT', 1))
    lap.train()
    lap.environ["RUNNER_TEMP"] = str(lap.tmp / "cut-here")
    assert lap.post() == 0
    assert lap.sent == [_cut_off(lap)]


def test_a_train_that_is_stopped_leaves_the_mark(lap, monkeypatch):  # noqa: F811
    def stopped(*_args, **_kwargs):
        raise KeyboardInterrupt
    monkeypatch.setattr(release_train, "run_surface", stopped)
    lap.finished()
    with pytest.raises(KeyboardInterrupt):
        lap.train()
    assert lap.post() == 0
    assert lap.sent == [_cut_off(lap)]


def test_a_cut_off_release_shows_no_cause_and_no_stop(lap, monkeypatch):  # noqa: F811
    """A cause the script wrote for some other ending is not this one's."""
    def stopped(*_args, **_kwargs):
        path = release_slack.failure_path(lap.temp, "app")
        path.parent.mkdir(parents=True)
        path.write_text('{"cause": "It stopped"}')
        raise KeyboardInterrupt
    monkeypatch.setattr(release_train, "run_surface", stopped)
    with pytest.raises(KeyboardInterrupt):
        lap.train()
    lap.post()
    (text,) = lap.sent
    assert "It stopped" not in text and STOPPED not in text
    assert UNKNOWN not in text and "Last finished release: none yet." in text


def test_a_mark_that_cannot_be_written_stops_no_release(lap, capsys):  # noqa: F811
    (lap.temp / release_slack.FAILED_DIR).write_text("a file is in the way")
    assert lap.train("released") == 0
    out = capsys.readouterr().out
    assert "the mark that the script is running was not written" in out
    assert "failed release" not in out


def test_a_part_that_declares_no_kind_leaves_no_mark(lap, monkeypatch):  # noqa: F811
    def stopped(*_args, **_kwargs):
        raise KeyboardInterrupt
    monkeypatch.setattr(release_train, "run_surface", stopped)
    lap.declare(kind=None)
    with pytest.raises(KeyboardInterrupt):
        lap.train()
    assert not (lap.temp / release_slack.FAILED_DIR).exists()


# ── 4. what is never called cut off ─────────────────────────────────────────


@pytest.mark.parametrize("outcome, said", [
    ("fail", "release failed at commit"),
    ("no-tag", "the release ran"),
    ("deferred", None),
    ("released", None),
])
def test_a_release_that_ended_is_never_called_cut_off(lap, outcome, said):  # noqa: F811
    lap.finished()
    lap.train(outcome)
    # What a release that worked leaves for its own post is another file's
    # subject; without it, only a mark left behind could still post.
    shutil.rmtree(lap.temp / release_slack.HANDOFF_DIR, ignore_errors=True)
    assert lap.post() == 0
    assert "cut off" not in "".join(lap.sent)
    if said is None:
        assert lap.sent == []
    else:
        assert len(lap.sent) == 1 and said in lap.sent[0]


def test_a_failure_that_cannot_be_handed_off_is_not_called_cut_off(
        lap, monkeypatch):  # noqa: F811
    real = release_train.hand_off_failure

    def refused(*args, **kwargs):
        monkeypatch.setattr(release_train.Path, "write_text", broken)
        try:
            return real(*args, **kwargs)
        finally:
            monkeypatch.setattr(release_train.Path, "write_text", whole)

    def broken(*_args, **_kwargs):
        raise OSError("no space left")

    whole = release_train.Path.write_text
    monkeypatch.setattr(release_train, "hand_off_failure", refused)
    assert lap.train() == 1
    assert lap.post() == 0
    assert lap.sent == []


def test_a_release_that_never_reached_its_script_leaves_no_mark(
        lap, monkeypatch):  # noqa: F811
    lap.checks = release_train.Checks("red", "a check failed")
    assert lap.train() == 1
    assert not (lap.temp / release_slack.FAILED_DIR).exists()


# ── 5. the workflow and the standard ────────────────────────────────────────


def test_the_post_step_also_runs_after_a_stopped_job():
    """GitHub cancels a job that runs out of its time, and a step marked
    `always()` was seen to run after that."""
    (step,) = [s for s in _release_steps()
               if s.get("name") == "Post the release to Slack"]
    assert step["if"] == "always()"
    assert step["continue-on-error"] is True


def test_the_standard_names_what_a_cause_never_holds():
    text = " ".join((ROOT / "standards" / "release-train.md").read_text().split())
    for thing in ("a key", "an account number", "an email address", "cut off"):
        assert thing in text, thing
