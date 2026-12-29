"""The release train posts each production publish to Slack (DRE-11823).

The owner's ruling of 2026-12-21: every release is posted in the company's own
Slack, in a channel named for the product. The shared train gives every
product that post; a caller opts in by passing a webhook secret and declaring
a surface's `kind`.

What this file pins:

  1. `scripts/release_slack.py` reads the hand-off file the train's
     after-release hook wrote (`<runner temp>/release-published/<surface>.json`)
     and, for a `mobile` surface, the script's optional report
     (`<runner temp>/release-artifacts/<surface>/published.json`), and posts
     ONE message to the webhook its `kind` names;
  2. the message: product, surface, kind (`phone update`, `phone build`,
     `phone release` or `web release`), tag, a time ending `PT`, the runtime
     line of an update, and the collected What's-new titles — at most ten,
     then `and N more`;
  3. nothing ever fails or delays the release: no hand-off, no secret, a
     refused address, a failed and a timed-out post each log one line and
     exit 0, and no line ever contains the address;
  4. the workflow declares the four secrets `required: false` and hands them to
     the env of `Post the release to Slack` alone, the release job's last step;
  5. the standard says so, beside the Expo paragraph;
  6. every post's second line is a plain summary of the release, built only
     from the hand-off and the report, that never claims nothing changed
     (DRE-12132) — and both documents show a sample `message()` really makes.

Nothing here reaches Slack: every test replaces `urlopen` with a stub, and the
address is a made-up one under `https://hooks.slack.com/services/`.
"""

from __future__ import annotations

import io
import json
import re
import socket
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import release_slack  # noqa: E402
import release_train  # noqa: E402
import whats_new_release  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "release-train.yml"
STANDARD = ROOT / "standards" / "release-train.md"
DOC = ROOT / "docs" / "release-train.md"

MOBILE_HOOK = "https://hooks.slack.com/services/T0000/B0000/fake"
WEB_HOOK = "https://hooks.slack.com/services/T0000/B1111/fakeweb"
PACKAGE_HOOK = "https://hooks.slack.com/services/T0000/B2222/fakepackage"
TEMPLATE_HOOK = "https://hooks.slack.com/services/T0000/B3333/faketemplate"
MOBILE = "SLACK_RELEASES_MOBILE_WEBHOOK"
WEB = "SLACK_RELEASES_WEB_WEBHOOK"
PACKAGE = "SLACK_RELEASES_PACKAGE_WEBHOOK"
TEMPLATE = "SLACK_RELEASES_TEMPLATE_WEBHOOK"
SLACK = (MOBILE, WEB, PACKAGE, TEMPLATE)
POST_STEP = "Post the release to Slack"


def _items(count):
    return [{"kind": "improved", "audience": "everyone",
             "title": f"Change number {n} reached the app.", "body": ""}
            for n in range(1, count + 1)]


def _handoff(temp, surface="mobile", *, kind="mobile", items=None,
             collected=True, tag="deltasolv-mobile-v1.4.0",
             shipped="2026-12-22T16:38:05-08:00"):
    doc = {"product": "deltasolv", "surface": surface, "kind": kind,
           "tag": tag, "shipped": shipped,
           "items": _items(2) if items is None else items,
           "collected": collected}
    path = release_slack.handoff_path(temp, surface)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))
    return doc


def _report(temp, surface="mobile", text=None, **doc):
    path = release_slack.report_path(temp, surface)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc) if text is None else text)


class _Answer:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return b"ok"


@pytest.fixture
def slack(tmp_path, monkeypatch):
    """The runner's temp folder, every webhook passed, and `urlopen` replaced
    by a stub that records every request — nothing leaves the machine."""
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    sent = []
    behavior = {"raise": None}

    def urlopen(request, timeout=None):
        sent.append({"url": request.full_url, "timeout": timeout,
                     "body": json.loads(request.data.decode("utf-8")),
                     "method": request.get_method(),
                     "type": request.get_header("Content-type")})
        if behavior["raise"] is not None:
            raise behavior["raise"]
        return _Answer()

    monkeypatch.setattr(release_slack.urllib.request, "urlopen", urlopen)
    env = {"RUNNER_TEMP": str(temp), MOBILE: MOBILE_HOOK, WEB: WEB_HOOK,
           PACKAGE: PACKAGE_HOOK, TEMPLATE: TEMPLATE_HOOK}

    def run(surface="mobile", environ=None):
        return release_slack.main(["--surface", surface],
                                  environ=env if environ is None else environ)

    return {"temp": temp, "sent": sent, "env": env, "run": run,
            "behavior": behavior}


def _text(slack):
    (post,) = slack["sent"]
    return post["body"]["text"]


def _lines(text):
    return text.splitlines()


def _no_address(out):
    for line in out.splitlines():
        for hook in (MOBILE_HOOK, WEB_HOOK, PACKAGE_HOOK, TEMPLATE_HOOK):
            assert hook not in line, line
        assert "hooks.slack.com" not in line, line


# ── 1. a published phone update makes exactly one post ──────────────────────


def test_a_phone_update_posts_once_with_everything_the_card_names(slack, capsys):
    handed = _handoff(slack["temp"])
    _report(slack["temp"], publish="update", runtime_version="1.0.3")
    assert slack["run"]() == 0
    (post,) = slack["sent"]
    assert post["url"] == MOBILE_HOOK
    assert post["method"] == "POST"
    assert post["type"] == "application/json"
    text = post["body"]["text"]
    assert "deltasolv" in text
    assert "deltasolv-mobile-v1.4.0" in text
    assert "phone update" in text
    assert "Reaches installed builds on runtime 1.0.3" in _lines(text)
    assert re.search(r"\d{1,2}:\d{2} [AP]M PT$", text, re.M), text
    for item in handed["items"]:
        assert f"• {item['title']}" in _lines(text)
    _no_address(capsys.readouterr().out)


def test_the_time_is_the_publish_time_on_the_pacific_clock(slack):
    # 00:38 UTC on the 23rd is 4:38 PM PT on the 22nd.
    _handoff(slack["temp"], kind="web", surface="web",
             shipped="2026-12-23T00:38:05+00:00")
    assert slack["run"]("web") == 0
    assert "Published: Dec 22, 2026, 4:38 PM PT" in _lines(_text(slack))


def test_the_post_waits_ten_seconds_at_most(slack):
    _handoff(slack["temp"])
    assert slack["run"]() == 0
    assert slack["sent"][0]["timeout"] == 10


def test_the_message_names_the_surface_and_its_kind(slack):
    _handoff(slack["temp"], surface="app", kind="mobile")
    _report(slack["temp"], surface="app", publish="build")
    assert slack["run"]("app") == 0
    first = _lines(_text(slack))[0]
    assert "deltasolv" in first and "app" in first and "phone build" in first


# ── 2. the report decides update, build or release ──────────────────────────


def test_an_update_with_no_runtime_version_says_it_was_not_reported(slack):
    _handoff(slack["temp"])
    _report(slack["temp"], publish="update")
    assert slack["run"]() == 0
    text = _text(slack)
    assert "phone update" in text
    assert "Runtime version: not reported by the release" in _lines(text)
    assert "Reaches installed builds" not in text


def test_an_update_with_an_empty_runtime_version_says_it_was_not_reported(slack):
    _handoff(slack["temp"])
    _report(slack["temp"], publish="update", runtime_version="")
    assert slack["run"]() == 0
    assert "Runtime version: not reported by the release" in _lines(_text(slack))


def test_a_build_report_posts_a_phone_build_and_no_runtime_line(slack):
    _handoff(slack["temp"])
    _report(slack["temp"], publish="build", runtime_version="1.0.3")
    assert slack["run"]() == 0
    text = _text(slack)
    assert "phone build" in text
    assert "phone update" not in text and "phone release" not in text
    assert "runtime" not in text.lower()


def test_no_report_posts_a_phone_release_and_says_so_in_the_log(slack, capsys):
    _handoff(slack["temp"])
    assert slack["run"]() == 0
    text = _text(slack)
    assert "phone release" in text
    assert "phone update" not in text and "phone build" not in text
    assert "runtime" not in text.lower()
    out = capsys.readouterr().out
    said = [line for line in out.splitlines() if "published.json" in line]
    assert len(said) == 1 and "missing" in said[0], out


@pytest.mark.parametrize("text, doc", [
    ("{not json", None),
    (None, {"publish": "ota"}),
    (None, {"runtime_version": "1.0.3"}),
    ("[\"update\"]", None),
], ids=["does-not-parse", "other-publish", "no-publish", "not-an-object"])
def test_an_unreadable_report_posts_a_phone_release(slack, capsys, text, doc):
    _handoff(slack["temp"])
    _report(slack["temp"], text=text, **(doc or {}))
    assert slack["run"]() == 0
    posted = _text(slack)
    assert "phone release" in posted
    assert "runtime" not in posted.lower()
    out = capsys.readouterr().out
    said = [line for line in out.splitlines() if "published.json" in line]
    assert len(said) == 1 and "unreadable" in said[0], out


def test_a_web_surface_is_a_web_release_and_its_report_is_never_read(slack):
    _handoff(slack["temp"], surface="web", kind="web")
    _report(slack["temp"], surface="web", publish="update",
            runtime_version="9.9.9")
    assert slack["run"]("web") == 0
    text = _text(slack)
    assert "web release" in text
    assert "phone" not in text and "9.9.9" not in text


# ── 3. the kind picks the webhook ───────────────────────────────────────────


def test_a_web_surface_posts_to_the_web_webhook_only(slack):
    _handoff(slack["temp"], surface="web", kind="web")
    assert slack["run"]("web") == 0
    assert [post["url"] for post in slack["sent"]] == [WEB_HOOK]


def test_a_mobile_surface_posts_to_the_mobile_webhook_only(slack):
    _handoff(slack["temp"])
    assert slack["run"]() == 0
    assert [post["url"] for post in slack["sent"]] == [MOBILE_HOOK]


def test_a_web_surface_with_only_the_mobile_secret_makes_no_post(slack, capsys):
    _handoff(slack["temp"], surface="web", kind="web")
    env = {"RUNNER_TEMP": str(slack["temp"]), MOBILE: MOBILE_HOOK}
    assert slack["run"]("web", environ=env) == 0
    assert slack["sent"] == []
    out = capsys.readouterr().out
    assert WEB in out
    _no_address(out)


@pytest.mark.parametrize("kind, hook", [
    ("package", PACKAGE_HOOK), ("template", TEMPLATE_HOOK)])
def test_a_library_or_a_template_posts_to_its_own_webhook_only(slack, kind, hook):
    _handoff(slack["temp"], surface="keel", kind=kind)
    assert slack["run"]("keel") == 0
    assert [post["url"] for post in slack["sent"]] == [hook]
    assert _lines(_text(slack))[0] == f"deltasolv keel — {kind} release"


@pytest.mark.parametrize("kind, secret", [
    ("package", PACKAGE), ("template", TEMPLATE)])
def test_a_caller_that_passes_neither_new_secret_gets_one_line(slack, capsys,
                                                               kind, secret):
    _handoff(slack["temp"], surface="keel", kind=kind)
    env = {name: value for name, value in slack["env"].items()
           if name not in (PACKAGE, TEMPLATE)}
    assert slack["run"]("keel", environ=env) == 0
    assert slack["sent"] == []
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1 and secret in out, out
    _no_address(out)


@pytest.mark.parametrize("kind", ["package", "template"])
def test_a_library_with_no_items_and_no_summary_names_no_app(slack, kind):
    _handoff(slack["temp"], surface="keel", kind=kind, items=[])
    assert slack["run"]("keel") == 0
    text = _text(slack)
    assert _lines(text)[1] == "Summary: none came with this release."
    assert "the app" not in text
    _never_says_nothing_changed(text)


# ── 4. what changed: the hand-off's titles, ten at most ─────────────────────


def test_twelve_items_post_ten_lines_and_two_more(slack):
    items = _items(12)
    _handoff(slack["temp"], items=items)
    assert slack["run"]() == 0
    lines = _lines(_text(slack))
    titled = [line for line in lines if line.startswith("• ")]
    assert titled == [f"• {item['title']}" for item in items[:10]]
    assert "and 2 more" in lines


def test_ten_items_post_ten_lines_and_no_more_line(slack):
    _handoff(slack["temp"], items=_items(10))
    assert slack["run"]() == 0
    lines = _lines(_text(slack))
    assert len([line for line in lines if line.startswith("• ")]) == 10
    assert not any(line.startswith("and ") for line in lines)


def test_the_lines_are_the_hand_off_titles_and_nothing_else(slack):
    items = [{"kind": "fixed", "audience": "everyone",
              "title": "Saving a draft no longer loses the photo.",
              "body": "A body the post never shows."}]
    _handoff(slack["temp"], items=items)
    assert slack["run"]() == 0
    text = _text(slack)
    assert "• Saving a draft no longer loses the photo." in _lines(text)
    assert "A body the post never shows." not in text


def test_no_items_says_there_were_no_whats_new_lines(slack):
    _handoff(slack["temp"], items=[])
    assert slack["run"]() == 0
    text = _text(slack)
    assert "No What's new lines in this release" in _lines(text)
    assert "• " not in text


def test_a_failed_collection_says_so_and_never_claims_nothing_changed(slack):
    _handoff(slack["temp"], items=[], collected=False)
    assert slack["run"]() == 0
    text = _text(slack)
    assert ("What's new: not collected for this release — see the run log"
            in _lines(text))
    assert "No What's new lines" not in text


def test_a_title_cannot_smuggle_a_slack_link(slack):
    items = [{"kind": "new", "audience": "everyone", "body": "",
              "title": "Tap <https://evil.example|here> & see."}]
    _handoff(slack["temp"], items=items)
    assert slack["run"]() == 0
    text = _text(slack)
    assert "<https://evil.example|here>" not in text
    assert "• Tap &lt;https://evil.example|here&gt; &amp; see." in _lines(text)


HUGE = 200_000


def _huge(**changes):
    """A hand-off whose every fact is far too long, in the characters that
    grow the most when they are escaped."""
    many = "&" * HUGE
    items = [{"title": many}] * 12
    return {"product": many, "surface": many, "kind": "package", "tag": many,
            "shipped": many, "items": items, "collected": True,
            "summary": many, "page": "https://github.com/a/b/releases/tag/v1",
            **changes}


@pytest.mark.parametrize("changes", [
    {}, {"summary": None}, {"kind": "mobile", "summary": None},
], ids=["its-own-summary", "no-summary", "phone"])
def test_no_post_is_longer_than_slack_takes(changes):
    report = {"publish": "update", "runtime_version": "&" * HUGE}
    text = release_slack.message(_huge(**changes), report)
    assert len(text) <= release_slack.MOST_POST <= 40_000
    # Never cut inside an escaped character.
    assert re.sub(r"&(amp|lt|gt);", "", text).count("&") == 0
    assert ("and 2 more" in _lines(text)) is ("summary" in changes)


def test_a_cut_post_keeps_its_link_to_the_page():
    text = release_slack.message(_huge(), None)
    assert ("Full summary: <https://github.com/a/b/releases/tag/v1>"
            in _lines(text))


def test_a_long_title_is_cut_and_an_ordinary_one_is_whole(slack):
    most = release_slack.MOST_TITLE
    _handoff(slack["temp"], items=[{"title": "a" * most}, {"title": "b" * (most + 1)}])
    assert slack["run"]() == 0
    lines = _lines(_text(slack))
    assert f"• {'a' * most}" in lines
    assert f"• {'b' * most}…" in lines


def test_a_line_of_several_sentences_posts_whole(slack):
    """A What's new line may run to a short paragraph, and a post shows it all,
    in the summary and in the list. Only past 600 characters is it cut."""
    whole, long = "a" * 580, "b" * 601
    _handoff(slack["temp"], items=[{"title": whole}, {"title": long}])
    assert slack["run"]() == 0
    text = _text(slack)
    lines = _lines(text)
    assert lines[1].endswith(f"starting with: {whole}")
    assert f"• {whole}" in lines
    assert f"• {'b' * 600}…" in lines
    assert len(text) <= 40_000


def test_a_cut_summary_is_escaped_too():
    text = release_slack.message(
        _huge(summary="<!channel> & <https://evil.example|here> " + "x " * 2000), None)
    assert _lines(text)[2].startswith(
        "&lt;!channel&gt; &amp; &lt;https://evil.example|here&gt; x x")
    assert "<!channel>" not in text


def test_the_page_link_is_escaped():
    text = release_slack.message(
        _huge(page="https://example.com/?a=1&b=> <!channel>"), None)
    assert ("Full summary: <https://example.com/?a=1&amp;b=&gt; &lt;!channel&gt;>"
            in _lines(text))


# ── 5. the summary line, second in every post (DRE-12132) ───────────────────

PAUSE = {"kind": "new", "audience": "everyone", "body": "",
         "title": "Pause your day from Home."}
ON_ITS_WAY = "On its way to TestFlight"
NO_ITEMS = ("Summary: this release lists no changes for people using the app. "
            "The run log says why.")
NOT_COLLECTED = "Summary: not available for this release. See the run log."

SEVERAL_ITEMS_POST = """\
deltasolv web — web release
Summary: 3 changes people will see, starting with: Pause your day from Home.
Tag: deltasolv-web-v2.1.0
Published: Dec 22, 2026, 4:38 PM PT
What changed:
• Pause your day from Home.
• Change number 1 reached the app.
• Change number 2 reached the app."""

SINGLE_ITEM_POST = """\
deltasolv mobile — phone update
Summary: 1 change people will see, starting with: Pause your day from Home.
Tag: deltasolv-mobile-v1.4.0
Published: Dec 22, 2026, 4:38 PM PT
Reaches installed builds on runtime 1.0.3
What changed:
• Pause your day from Home."""

NO_ITEMS_POST = """\
deltasolv web — web release
Summary: this release lists no changes for people using the app. The run log says why.
Tag: deltasolv-web-v2.1.0
Published: Dec 22, 2026, 4:38 PM PT
No What's new lines in this release"""

NOT_COLLECTED_POST = """\
deltasolv web — web release
Summary: not available for this release. See the run log.
Tag: deltasolv-web-v2.1.0
Published: Dec 22, 2026, 4:38 PM PT
What's new: not collected for this release — see the run log"""

#: Also the sample both documents show.
PHONE_BUILD_POST = """\
deltasolv mobile — phone build
Summary: 1 change people will see, starting with: Pause your day from Home.
On its way to TestFlight
Tag: deltasolv-mobile-v1.4.0
Published: Dec 22, 2026, 4:38 PM PT
What changed:
• Pause your day from Home."""

UPDATE = {"publish": "update", "runtime_version": "1.0.3"}
BUILD = {"publish": "build"}


@pytest.mark.parametrize("surface, report, items, collected, expected", [
    ("web", None, [PAUSE, *_items(2)], True, SEVERAL_ITEMS_POST),
    ("mobile", UPDATE, [PAUSE], True, SINGLE_ITEM_POST),
    ("web", None, [], True, NO_ITEMS_POST),
    ("web", None, [], False, NOT_COLLECTED_POST),
    ("mobile", BUILD, [PAUSE], True, PHONE_BUILD_POST),
], ids=["several-items", "single-item", "no-items", "not-collected",
        "phone-build"])
def test_the_exact_text_of_each_post(slack, surface, report, items, collected,
                                     expected):
    tag = {"web": "deltasolv-web-v2.1.0",
           "mobile": "deltasolv-mobile-v1.4.0"}[surface]
    _handoff(slack["temp"], surface=surface, kind=surface, items=items,
             collected=collected, tag=tag)
    if report:
        _report(slack["temp"], surface=surface, **report)
    assert slack["run"](surface) == 0
    assert _text(slack) == expected


def test_the_summary_counts_every_item_not_only_the_ten_listed(slack):
    _handoff(slack["temp"], items=_items(12))
    assert slack["run"]() == 0
    lines = _lines(_text(slack))
    assert lines[1] == ("Summary: 12 changes people will see, starting with: "
                        "Change number 1 reached the app.")
    assert len([line for line in lines if line.startswith("• ")]) == 10


def test_a_title_is_escaped_inside_the_summary_line_too(slack):
    items = [{"kind": "new", "audience": "everyone", "body": "",
              "title": "Tap <https://evil.example|here> & see."}]
    _handoff(slack["temp"], items=items)
    assert slack["run"]() == 0
    assert _lines(_text(slack))[1] == (
        "Summary: 1 change people will see, starting with: "
        "Tap &lt;https://evil.example|here&gt; &amp; see.")


def _never_says_nothing_changed(text):
    said = text.lower()
    for claim in ("nothing", "unchanged", "no changes in", "no changes were",
                  "did not change", "didn't change", "has not changed"):
        assert claim not in said, (claim, text)


@pytest.mark.parametrize("kind, report", [
    ("web", None), ("mobile", None), ("mobile", UPDATE), ("mobile", BUILD),
], ids=["web", "phone-release", "phone-update", "phone-build"])
@pytest.mark.parametrize("items, collected, summary", [
    ([], True, NO_ITEMS),
    ([], False, NOT_COLLECTED),
    # Titles beside a failed collection are not a list anyone may count.
    ([PAUSE], False, NOT_COLLECTED),
], ids=["no-items", "not-collected", "not-collected-with-items"])
def test_a_post_without_items_never_says_nothing_changed(
        slack, kind, report, items, collected, summary):
    _handoff(slack["temp"], kind=kind, items=items, collected=collected)
    if report:
        _report(slack["temp"], **report)
    assert slack["run"]() == 0
    text = _text(slack)
    assert _lines(text)[1] == summary
    _never_says_nothing_changed(text)


def test_a_products_first_release_never_says_nothing_changed(slack):
    """The real hand-off of a first release: the collector has no earlier tag
    to read from, so it hands off an empty list marked as collected."""
    tag = "deltasolv-web-v1.0.0"
    collected = whats_new_release.write(
        data={}, surface_name="web", repo="example/deltasolv", repo_root=".",
        version=tag, sha="0" * 40, previous_tag=None, out=lambda line: None)
    path = release_train.hand_off_release(
        SimpleNamespace(name="web", kind="web"), repo="example/deltasolv",
        tag=tag, collected=collected, environ=slack["env"])
    handed = json.loads(path.read_text())
    assert handed["items"] == [] and handed["collected"] is True
    assert slack["run"]("web") == 0
    text = _text(slack)
    assert _lines(text)[1] == NO_ITEMS
    _never_says_nothing_changed(text)


@pytest.mark.parametrize("items, collected", [
    ([PAUSE], True), ([], True), ([], False),
], ids=["items", "no-items", "not-collected"])
def test_a_phone_build_is_on_its_way_directly_below_the_summary(
        slack, items, collected):
    _handoff(slack["temp"], items=items, collected=collected)
    _report(slack["temp"], publish="build")
    assert slack["run"]() == 0
    lines = _lines(_text(slack))
    assert lines[1].startswith("Summary: ")
    assert lines[2] == ON_ITS_WAY
    assert _text(slack).count("TestFlight") == 1


@pytest.mark.parametrize("kind, report", [
    ("mobile", UPDATE), ("mobile", None), ("mobile", {"publish": "ota"}),
    ("web", None), ("web", BUILD),
], ids=["phone-update", "no-report", "unreadable-report", "web",
        "web-with-a-stray-build-report"])
def test_nothing_but_a_phone_build_is_on_its_way_to_testflight(slack, kind,
                                                               report):
    _handoff(slack["temp"], kind=kind, items=[PAUSE])
    if report:
        _report(slack["temp"], **report)
    assert slack["run"]() == 0
    text = _text(slack)
    assert "TestFlight" not in text
    assert _lines(text)[1] == ("Summary: 1 change people will see, starting "
                               "with: Pause your day from Home.")


@pytest.mark.parametrize("page", [DOC, STANDARD], ids=["docs", "standard"])
def test_each_document_shows_the_sample_message_returns(page):
    made = release_slack.message(
        {"product": "deltasolv", "surface": "mobile", "kind": "mobile",
         "tag": "deltasolv-mobile-v1.4.0",
         "shipped": "2026-12-22T16:38:05-08:00",
         "items": [PAUSE], "collected": True}, BUILD)
    assert made == PHONE_BUILD_POST
    assert page.read_text().count(f"\n```\n{made}\n```\n") == 1


def test_the_standards_sample_directly_follows_the_slack_paragraph():
    paragraphs = re.split(r"\n\s*\n", _standard())
    slack = next(i for i, p in enumerate(paragraphs) if f"`{MOBILE}`" in p)
    assert paragraphs[slack + 1] == f"```\n{PHONE_BUILD_POST}\n```"


# ── 6. no post, and never a failed release ──────────────────────────────────


def test_no_secret_passed_makes_no_post_and_exits_0(slack, capsys):
    _handoff(slack["temp"])
    assert slack["run"](environ={"RUNNER_TEMP": str(slack["temp"])}) == 0
    assert slack["sent"] == []
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1, out
    assert MOBILE in out


def test_an_empty_secret_is_no_secret(slack, capsys):
    _handoff(slack["temp"])
    env = {"RUNNER_TEMP": str(slack["temp"]), MOBILE: "", WEB: ""}
    assert slack["run"](environ=env) == 0
    assert slack["sent"] == []


def test_a_surface_that_did_not_publish_makes_no_post(slack, capsys):
    # No hand-off: a no-op, a deferral, a refusal, a failed script and a
    # rollback never reach the after-release hook that writes one.
    assert slack["run"]() == 0
    assert slack["sent"] == []
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1, out
    assert "no post" in out


def test_no_runner_temp_makes_no_post(slack):
    _handoff(slack["temp"])
    assert slack["run"](environ={MOBILE: MOBILE_HOOK}) == 0
    assert slack["sent"] == []


def test_an_unreadable_hand_off_makes_no_post(slack, capsys):
    path = release_slack.handoff_path(slack["temp"], "mobile")
    path.parent.mkdir(parents=True)
    path.write_text("{broken")
    assert slack["run"]() == 0
    assert slack["sent"] == []
    _no_address(capsys.readouterr().out)


@pytest.mark.parametrize("kind", ["", None, "desktop"])
def test_a_hand_off_with_no_known_kind_makes_no_post(slack, kind):
    _handoff(slack["temp"], kind=kind)
    assert slack["run"]() == 0
    assert slack["sent"] == []


@pytest.mark.parametrize("address", [
    "http://hooks.slack.com/services/T0000/B0000/fake",
    "https://hooks.slack.com.evil.example/services/T0000/B0000/fake",
    "https://example.com/hooks.slack.com/services/T0000/B0000/fake",
    "hooks.slack.com/services/T0000/B0000/fake",
], ids=["http", "lookalike-host", "elsewhere", "no-scheme"])
def test_an_address_off_slack_is_refused_without_naming_it(slack, capsys, address):
    _handoff(slack["temp"])
    env = dict(slack["env"], **{MOBILE: address})
    assert slack["run"](environ=env) == 0
    assert slack["sent"] == []
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1, out
    assert "refus" in out
    assert address not in out
    assert "evil" not in out and "example.com" not in out
    _no_address(out)


@pytest.mark.parametrize("error", [
    urllib.error.HTTPError(MOBILE_HOOK, 404, "no_service", {}, None),
    urllib.error.URLError(f"cannot reach {MOBILE_HOOK}"),
    socket.timeout("timed out"),
    TimeoutError("timed out"),
    ConnectionResetError("reset"),
    ValueError(f"bad {MOBILE_HOOK}"),
], ids=["http-404", "unreachable", "socket-timeout", "timeout", "reset", "other"])
def test_a_failed_or_timed_out_post_exits_0_without_the_address(slack, capsys,
                                                               error):
    _handoff(slack["temp"])
    slack["behavior"]["raise"] = error
    assert slack["run"]() == 0
    assert len(slack["sent"]) == 1
    out = capsys.readouterr().out
    said = [line for line in out.splitlines() if "not posted" in line]
    assert len(said) == 1, out
    _no_address(out)


def test_a_refused_post_names_slacks_own_reason(slack, capsys):
    """Slack's incoming webhook answers a refusal with its reason in the
    body (`channel_is_archived`, `invalid_token`, `no_service`). The line
    carries it, not just the bare status — and an address echoed in that
    body is scrubbed like any other (DRE-11823 review: every urlopen site
    reads its error body, tests/test_linear_error_body.py)."""
    _handoff(slack["temp"])
    body = f"channel_is_archived for {MOBILE_HOOK}".encode("utf-8")
    slack["behavior"]["raise"] = urllib.error.HTTPError(
        MOBILE_HOOK, 410, "Gone", {}, io.BytesIO(body))
    assert slack["run"]() == 0
    out = capsys.readouterr().out
    said = [line for line in out.splitlines() if "not posted" in line]
    assert len(said) == 1, out
    assert "410" in said[0], said[0]
    assert "channel_is_archived" in said[0], said[0]
    _no_address(out)


@pytest.mark.parametrize("error", [
    urllib.error.URLError("words the log must not repeat"),
    ValueError("words the log must not repeat"),
    RuntimeError("words the log must not repeat"),
], ids=lambda error: type(error).__name__)
def test_a_failed_post_prints_the_errors_type_and_nothing_else(slack, capsys,
                                                               error):
    _handoff(slack["temp"])
    _report(slack["temp"], publish="build")
    slack["behavior"]["raise"] = error
    assert slack["run"]() == 0
    assert capsys.readouterr().out == (
        "release-slack: mobile deltasolv-mobile-v1.4.0 not posted: "
        f"{type(error).__name__}\n")


def test_an_error_outside_the_post_prints_its_type_and_nothing_else(
        slack, capsys, monkeypatch):
    def broken(path):
        raise ValueError(f"words about {MOBILE_HOOK}")
    _handoff(slack["temp"])
    monkeypatch.setattr(release_slack, "read_report", broken)
    assert slack["run"]() == 0
    assert capsys.readouterr().out == (
        "release-slack: mobile not posted: ValueError\n")


def _refusal(slack, capsys, body, hook=MOBILE_HOOK):
    """The one line a refusal with this body prints."""
    _handoff(slack["temp"])
    _report(slack["temp"], publish="build")
    slack["behavior"]["raise"] = urllib.error.HTTPError(
        hook, 403, "Forbidden", {}, io.BytesIO(body.encode("utf-8")))
    environ = dict(slack["env"], **{MOBILE: hook})
    assert slack["run"](environ=environ) == 0
    (line,) = capsys.readouterr().out.splitlines()
    return line


@pytest.mark.parametrize("said", [
    "https://hooks.slack.com/services/T0AAAA/B0BBBB/madeupvalue",
    "/services/T0AAAA/B0BBBB/madeupvalue",
    r"\/services\/T0AAAA\/B0BBBB\/madeupvalue",
    "%2Fservices%2FT0AAAA%2FB0BBBB%2Fmadeupvalue",
    "/SERVICES/t0aaaa/b0bbbb/MADEUPVALUE",
    "madeupvalue",
], ids=["whole", "path", "json", "encoded", "case", "last-part"])
@pytest.mark.parametrize("cut", [False, True], ids=["short", "at-the-cut"])
def test_a_refusal_never_repeats_any_part_of_the_address(slack, capsys, said, cut):
    hook = "https://hooks.slack.com/services/T0AAAA/B0BBBB/madeupvalue"
    # Six characters into the last part is where the quoted reason ends.
    before = len(" no_team for ") + said.lower().rindex("madeupvalue") + 6
    pad = release_slack.MOST_REASON - before if cut else 0
    line = _refusal(slack, capsys, "x" * pad + f" no_team for {said} today", hook)
    assert "HTTP 403: " in line and "no_team" in line, line
    for part in ("T0AAAA", "B0BBBB", "madeup"):
        assert part.lower() not in line.lower(), line


@pytest.mark.parametrize("host", ["hooks.slack.com", "HOOKS.SLACK.COM"])
def test_a_refusal_never_names_slacks_hooks_host(slack, capsys, host):
    line = _refusal(slack, capsys, f"no_team at {host}")
    assert "no_team at <slack>" in line


def test_the_longest_part_of_the_address_is_hidden_first(slack, capsys):
    hook = "https://hooks.slack.com/services/T0AAAA/B0BBBB/T0AAAAmadeup"
    line = _refusal(slack, capsys, "no_team for T0AAAAmadeup today", hook)
    assert "no_team for <hidden> today" in line


def test_a_refused_post_keeps_its_line_to_one_short_reason(slack, capsys):
    _handoff(slack["temp"])
    body = ("x" * 5000 + "\nsecond line").encode("utf-8")
    slack["behavior"]["raise"] = urllib.error.HTTPError(
        MOBILE_HOOK, 500, "Server Error", {}, io.BytesIO(body))
    assert slack["run"]() == 0
    out = capsys.readouterr().out
    said = [line for line in out.splitlines() if "not posted" in line]
    assert len(said) == 1, out
    assert "second line" not in out
    assert len(said[0]) < 600, len(said[0])


def test_a_successful_post_never_prints_the_address(slack, capsys):
    _handoff(slack["temp"])
    assert slack["run"]() == 0
    out = capsys.readouterr().out
    assert "posted" in out
    _no_address(out)


def test_the_script_runs_as_a_command_and_exits_0_with_nothing_to_post(tmp_path):
    import subprocess
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "release_slack.py"),
         "--surface", "mobile"],
        capture_output=True, text=True,
        env={"RUNNER_TEMP": str(tmp_path), MOBILE: MOBILE_HOOK,
             "PATH": "/usr/bin:/bin"})
    assert done.returncode == 0, done.stderr
    _no_address(done.stdout + done.stderr)


def test_the_webhook_kinds_are_the_trains_kinds():
    assert release_slack.KINDS == ("mobile", "web", "package", "template")
    assert release_slack.WEBHOOK_SECRETS == {
        "mobile": MOBILE, "web": WEB, "package": PACKAGE, "template": TEMPLATE}


# ── 7. the workflow ─────────────────────────────────────────────────────────


def _doc():
    return yaml.safe_load(WORKFLOW.read_text())


def _on(doc):
    on = doc.get("on", doc.get(True))
    return on if isinstance(on, dict) else {}


def _all_steps():
    for job_name, job in _doc()["jobs"].items():
        for step in job.get("steps", []) or []:
            yield job_name, step


def _mentions(value, name):
    return re.search(rf"\b{name}\b", yaml.safe_dump(value)) is not None


def _post_step():
    steps = _doc()["jobs"]["release"]["steps"]
    found = [s for s in steps if s.get("name") == POST_STEP]
    assert len(found) == 1, f"expected one step named {POST_STEP!r}"
    return found[0]


def test_every_webhook_secret_is_declared_optional():
    declared = _on(_doc())["workflow_call"]["secrets"]
    for name in SLACK:
        assert name in declared, f"{name} is not a workflow_call secret"
        assert declared[name]["required"] is False


def test_the_post_step_env_holds_the_four_secrets_and_the_surface_only():
    assert _post_step()["env"] == {
        MOBILE: "${{ secrets.%s }}" % MOBILE,
        WEB: "${{ secrets.%s }}" % WEB,
        PACKAGE: "${{ secrets.%s }}" % PACKAGE,
        TEMPLATE: "${{ secrets.%s }}" % TEMPLATE,
        "SURFACE": "${{ matrix.surface }}",
    }


def test_no_other_step_sees_any_webhook_secret():
    for job_name, step in _all_steps():
        if step.get("name") == POST_STEP:
            continue
        for key in ("env", "with", "run", "if"):
            for name in SLACK:
                assert not _mentions(step.get(key, ""), name), (
                    f"{job_name} step {step.get('name') or step.get('uses')!r} "
                    f"names {name} in its {key}:")


def test_no_job_or_workflow_level_env_carries_any_webhook_secret():
    doc = _doc()
    for name in SLACK:
        assert not _mentions(doc.get("env", {}), name)
        for job_name, job in doc["jobs"].items():
            for key in ("env", "with", "secrets", "outputs", "if"):
                assert not _mentions(job.get(key, {}), name), (job_name, key)


def test_each_webhook_secret_is_read_from_the_secrets_context_exactly_once():
    text = WORKFLOW.read_text()
    for name in SLACK:
        assert len(re.findall(rf"secrets\.{name}\b", text)) == 1, name


def test_the_post_step_never_fails_or_holds_the_release():
    step = _post_step()
    assert step["continue-on-error"] is True
    # Five, the shortest timeout any job here carries: every `timeout-minutes`
    # in the workflows must hold the read door's whole job budget twice over
    # (tests/test_read_door_ask_again.py). The post itself gives up at 10s.
    assert step["timeout-minutes"] == 5
    # After a failed `Run the surface` and a stopped job too, for the line each
    # of them gets (tests/test_release_slack_failure.py and _guard.py).
    assert step["if"] == "always()"


def test_the_post_step_runs_the_script_with_the_surface_through_env():
    step = _post_step()
    assert step["run"].strip() == (
        'python3 .bureau-pipeline/scripts/release_slack.py --surface "$SURFACE"')
    assert "uses" not in step and "with" not in step


def test_the_post_is_the_release_jobs_last_step_after_the_run_log():
    names = [s.get("name") for s in _doc()["jobs"]["release"]["steps"]]
    assert names[-3:] == ["Run the surface", "Keep the surface's run log",
                          POST_STEP]


def test_the_comment_above_the_post_answers_the_premortem():
    text = WORKFLOW.read_text()
    block = text.split(f"- name: {POST_STEP}")[0].rsplit("\n\n", 1)[-1]
    for question in ("Q1", "Q2", "Q3", "Q4", "Q5"):
        assert question in block, question
    assert "double-post" in block


# ── 8. the standard ─────────────────────────────────────────────────────────


def _standard():
    return STANDARD.read_text()


def _slack_paragraph():
    paragraphs = re.split(r"\n\s*\n", _standard())
    found = [p for p in paragraphs if all(f"`{name}`" in p for name in SLACK)]
    assert found, "standards/release-train.md never names the four webhook secrets"
    return " ".join(found[0].split())


def test_the_standard_names_every_webhook_as_optional_and_slack_step_only():
    text = _slack_paragraph()
    assert "optional" in text.lower()
    assert f"`{POST_STEP}`" in text
    assert "only" in text.lower()


def test_the_standard_says_a_stub_maps_them_one_per_line_never_inherit():
    text = _slack_paragraph().lower()
    assert "stub" in text and "one per line" in text and "`inherit`" in text
    assert "release posts" in text


def test_the_standard_describes_kind_and_the_published_report():
    text = _slack_paragraph()
    assert "`kind`" in text and "`mobile`" in text and "`web`" in text
    assert "`package`" in text and "`template`" in text
    assert "`published.json`" in text


def test_the_standard_describes_the_summary_file_and_its_length():
    text = " ".join(_standard().split())
    assert "`<runner temp>/release-artifacts/<surface>/summary.md`" in text
    assert f"{release_slack.MOST_SUMMARY:,} characters" in text


def test_the_paragraph_sits_beside_the_expo_one():
    paragraphs = re.split(r"\n\s*\n", _standard())
    expo = next(i for i, p in enumerate(paragraphs) if "`EXPO_TOKEN`" in p)
    slack = next(i for i, p in enumerate(paragraphs) if f"`{MOBILE}`" in p)
    assert slack == expo + 1


def test_the_standards_copy_as_it_stands_stub_passes_no_webhook():
    stub = re.search(
        r"```yaml\n(?:(?!```).)*release-train\.yml@stable(?:(?!```).)*```",
        _standard(), re.S)
    assert stub, "the standard's stub block is missing"
    for name in SLACK:
        assert name not in stub.group(0)
