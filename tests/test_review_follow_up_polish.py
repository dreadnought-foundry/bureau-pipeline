"""A pre-launch verdict's polish findings go on the polish list (DRE-10842).

Until a `prelaunch` project's first version ships, a follow-up is built only
when a first-version flow needs it, and the rest goes on the polish list, the
`polish_list.LABEL` label (epic DRE-10828). In a `prelaunch` repo the critic
sorts its findings under `## For the fixing agent` into `### Needed for the
first version` and `### Polish` (DRE-10830), and a verdict whose every finding
is polish is `APPROVE`. `scripts/review_follow_up.py`'s `file` mode — the one
automatic writer of follow-ups (DRE-10717) — now files the polish findings on
a second card, the polish card, that wears the label.

Driven through the writer's real CLI over the same world
`tests/test_review_follow_up.py` builds: `gh` answered from a pull request
record and its comment thread, plus the two reads `release_stage.read_repo`
makes of the repo's default branch, so the stage is read by the real reader;
the two Linear calls replaced at the seam.

Run: cd bureau-pipeline && python3 -m pytest tests/test_review_follow_up_polish.py -v
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")

import credential_rotation  # noqa: E402
import held_verdict  # noqa: E402
import pipeline_act  # noqa: E402
import polish_list  # noqa: E402
import release_stage  # noqa: E402
import verdict_evidence  # noqa: E402
import test_review_follow_up as base  # noqa: E402 — the world DRE-10717's tests drive

REPO, SLUG, PR, QA_LOGIN = base.REPO, base.SLUG, base.PR, base.QA_LOGIN
HEAD, MERGE_SHA, PR_URL = base.HEAD, base.MERGE_SHA, base.PR_URL
NEW_HEAD = "d4" * 20
SCRIPT = ROOT / "scripts" / "review_follow_up.py"

FINDINGS_ACT = "review-follow-up"
POLISH_ACT = "polish-follow-up"

FINDINGS_TITLE = base.FINDINGS_TITLE
UNREVIEWED_TITLE = base.UNREVIEWED_TITLE
POLISH_TITLE = f"{SLUG}: polish findings on #{PR} — DRE-5555"
POLISH_OPENER = f"Polish list: findings on #{PR} the critic sorted under Polish."

NEEDED_ONE = "1. NEEDED-ONE: DRE-5555 — the sign-in page never saves the session."
NEEDED_TWO = "2. NEEDED-TWO: DRE-5555 — nothing tests the empty list."
POLISH_ONE = "1. POLISH-ONE: DRE-5555 — the button's label wraps on a narrow screen."
POLISH_TWO = "2. POLISH-TWO: DRE-5555 — the empty state could say more."

SORTED = ("### Needed for the first version\n\n"
          f"{NEEDED_ONE}\n{NEEDED_TWO}\n\n"
          "### Polish\n\n"
          f"{POLISH_ONE}\n")
POLISH_ONLY = ("### Needed for the first version\n\nNone.\n\n"
               "### Polish\n\n"
               f"{POLISH_ONE}\n{POLISH_TWO}\n")
UNSORTED = f"{NEEDED_ONE}\n{NEEDED_TWO}\n{POLISH_ONE}\n"


def _verdict(token: str, findings: str, *, sha: str = HEAD, cid: int = 9001,
             section: bool = True) -> dict:
    heading = "## For the fixing agent" if section else "## Notes"
    body = (f"🔎 QA Critic — VERDICT: {token} cause:defect @{sha}\n\n"
            "## Summary\nThe change mostly works.\n\n"
            f"{heading}\n\n{findings}")
    return {"id": cid, "user": {"login": QA_LOGIN}, "body": body,
            "html_url": f"{PR_URL}#issuecomment-{cid}",
            "created_at": "2026-12-16T10:00:00Z"}


def _release_json(stage: str) -> str:
    return json.dumps({
        "stage": stage,
        "stage_decisions": [{
            "stage": stage, "decided_at": "2026-12-14T08:30:00-08:00",
            "decided_by": "CEO", "source": "DRE-10702",
            "words": "If it's not in production we should be running it hot and fast.",
        }],
    })


class _World(base._World):
    """DRE-10717's world, plus the two reads `release_stage.read_repo` makes
    of the repo's default branch. `stage` is the release.json's stage, or None
    for a read that fails."""

    def __init__(self, record, comments, *, stage="prelaunch", **kw):
        super().__init__(record, comments, **kw)
        self.stage = stage
        self.stage_reads = 0

    def run(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        ok = lambda out="": SimpleNamespace(returncode=0, stdout=out, stderr="")  # noqa: E731
        if argv[:3] == ["gh", "api", f"repos/{REPO}"]:
            self.stage_reads += 1
            if self.stage is None:
                return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502")
            return ok("main\n")
        if argv[:2] == ["gh", "api"] and release_stage.DATA_PATH in " ".join(argv):
            content = base64.b64encode(_release_json(self.stage).encode()).decode()
            return ok(json.dumps({"content": content}))
        return super().run(argv, **kwargs)

    def titles(self) -> list[str]:
        return [c["title"] for c in self.created]

    def card(self, title: str) -> dict:
        [card] = [c for c in self.created if c["title"] == title]
        return card

    def acts(self) -> list[str]:
        return [(pipeline_act.read_trailer(b) or {}).get("act") for b in self.bodies()]


def _record(state: str = "MERGED", head: str = HEAD) -> dict:
    record = base._record(state)
    record["headRefOid"] = head
    return record


_run = base._run


# ── a merged REQUEST_CHANGES: the split ────────────────────────────────────


class SplitTest(unittest.TestCase):
    def setUp(self):
        self.world = _World(_record(), [_verdict("REQUEST_CHANGES", SORTED)])
        self.code, self.out = _run(self.world)

    def test_two_cards_are_filed(self):
        self.assertEqual(self.code, 0, self.out)
        self.assertEqual(self.world.titles(), [FINDINGS_TITLE, POLISH_TITLE], self.out)

    def test_the_findings_card_quotes_only_what_the_first_version_needs(self):
        card = self.world.card(FINDINGS_TITLE)
        self.assertIn(NEEDED_ONE, card["description"])
        self.assertIn(NEEDED_TWO, card["description"])
        self.assertNotIn(POLISH_ONE, card["description"])
        self.assertEqual(card["labels"], ["agent:engineer"])
        self.assertEqual(card["repo_slug"], SLUG)
        self.assertEqual(card["lane"], "Intake")

    def test_the_polish_card_quotes_only_the_polish(self):
        card = self.world.card(POLISH_TITLE)
        self.assertIn(POLISH_ONE, card["description"])
        self.assertNotIn(NEEDED_ONE, card["description"])
        self.assertNotIn(NEEDED_TWO, card["description"])

    def test_the_polish_card_is_on_the_polish_list(self):
        card = self.world.card(POLISH_TITLE)
        self.assertEqual(card["repo_slug"], SLUG)
        self.assertEqual(card["labels"], ["agent:engineer", polish_list.LABEL])
        self.assertEqual(card["lane"], "Intake")

    def test_the_polish_card_opens_with_its_line_and_names_the_merged_commit(self):
        body = self.world.card(POLISH_TITLE)["description"]
        self.assertEqual(body.splitlines()[0], POLISH_OPENER)
        self.assertIn(PR_URL, body)
        self.assertIn(MERGE_SHA, body)

    def test_one_comment_names_both_cards_as_the_review_follow_up(self):
        self.assertEqual(len(self.world.posted), 1)
        body = self.world.bodies()[0]
        for card in self.world.created:
            self.assertIn(card["identifier"], body)
        self.assertEqual(pipeline_act.read_trailer(body)["act"], FINDINGS_ACT)

    def test_the_stage_is_read_from_the_repo(self):
        self.assertGreaterEqual(self.world.stage_reads, 1)


class UnreadFilesTest(unittest.TestCase):
    """A batch whose review names files it did not review (DRE-12472), listed
    before both headings as `briefs/critic.md` asks. The standard says this
    writer carries the list after a REQUEST_CHANGES and files nothing for it
    after an APPROVE."""

    UNREAD = "Not reviewed: `app/one.py`, `app/two.py`."
    DEFECT = "1. DRE-5555: the total is wrong."

    def _section(self, needed: str) -> str:
        return (f"{self.UNREAD}\n\n### Needed for the first version\n\n{needed}\n\n"
                "### Polish\n\nNone.\n")

    def test_request_changes_carries_the_list_onto_the_findings_card(self):
        world = _World(_record(), [_verdict("REQUEST_CHANGES", self._section(self.DEFECT))])
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.titles(), [FINDINGS_TITLE], out)
        self.assertIn(self.UNREAD, world.card(FINDINGS_TITLE)["description"])

    def test_an_approve_files_nothing_for_them(self):
        world = _World(_record(), [_verdict("APPROVE", self._section("None."))])
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.titles(), [], out)


# ── a polish-only APPROVE ──────────────────────────────────────────────────


class PolishOnlyApproveTest(unittest.TestCase):
    def _file(self, state: str):
        world = _World(_record(state), [_verdict("APPROVE", POLISH_ONLY)])
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        return world

    def test_it_files_the_polish_card_alone_merged_or_open(self):
        for state in ("MERGED", "OPEN"):
            with self.subTest(state=state):
                world = self._file(state)
                self.assertEqual(world.titles(), [POLISH_TITLE])
                card = world.card(POLISH_TITLE)
                self.assertEqual(card["description"].splitlines()[0], POLISH_OPENER)
                self.assertIn(POLISH_ONE, card["description"])
                self.assertIn(POLISH_TWO, card["description"])
                self.assertEqual(card["labels"], ["agent:engineer", polish_list.LABEL])

    def test_an_open_pull_request_s_polish_card_names_the_reviewed_head(self):
        world = self._file("OPEN")
        body = world.card(POLISH_TITLE)["description"]
        self.assertIn(HEAD, body)
        self.assertIn(PR_URL, body)

    def test_its_one_comment_is_the_polish_follow_up_never_the_review_follow_up(self):
        for state in ("MERGED", "OPEN"):
            with self.subTest(state=state):
                world = self._file(state)
                self.assertEqual(len(world.posted), 1)
                body = world.bodies()[0]
                self.assertIn(world.created[0]["identifier"], body)
                self.assertEqual(pipeline_act.read_trailer(body)["act"], POLISH_ACT)
                self.assertNotIn(pipeline_act.tag(FINDINGS_ACT), body)

    def test_an_approve_files_nothing_when_the_split_does_not_apply(self):
        cases = {
            "live": (dict(stage="live"), POLISH_ONLY, True),
            "stage read fails": (dict(stage=None), POLISH_ONLY, True),
            "no Polish heading": ({}, UNSORTED, True),
            "Polish outside the section": ({}, POLISH_ONLY, False),
        }
        for name, (kw, findings, section) in cases.items():
            for state in ("MERGED", "OPEN"):
                with self.subTest(case=name, state=state):
                    world = _World(_record(state),
                                   [_verdict("APPROVE", findings, section=section)], **kw)
                    code, out = _run(world)
                    self.assertEqual(code, 0, out)
                    self.assertEqual((world.created, world.posted), ([], []), out)
                    self.assertRegex(out, r"(?m)^follow-up: none — ")

    def test_an_open_request_changes_files_nothing(self):
        world = _World(_record("OPEN"), [_verdict("REQUEST_CHANGES", SORTED)])
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual((world.created, world.posted), ([], []), out)
        self.assertRegex(out, r"(?m)^follow-up: none — ")


# ── the sequence: a polish card, then the head moves ───────────────────────


class HeadMovesTest(unittest.TestCase):
    def _polish_card_on_an_open_pull_request(self) -> _World:
        world = _World(_record("OPEN"), [_verdict("APPROVE", POLISH_ONLY)])
        _run(world)
        self.assertEqual(world.titles(), [POLISH_TITLE])
        # The head moves (a fix round, or the gate's update-branch), and the
        # pull request then merges at the new head.
        world.record = _record("MERGED", head=NEW_HEAD)
        return world

    def test_a_later_request_for_changes_still_files_the_findings_card(self):
        world = self._polish_card_on_an_open_pull_request()
        new = "### Needed for the first version\n\n" + NEEDED_ONE + "\n\n### Polish\n\n" \
              + POLISH_TWO + "\n"
        world.comments.append(_verdict("REQUEST_CHANGES", new, sha=NEW_HEAD, cid=9002))
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.titles(), [POLISH_TITLE, FINDINGS_TITLE], out)
        findings = world.card(FINDINGS_TITLE)["description"]
        self.assertIn(NEEDED_ONE, findings)
        self.assertNotIn(POLISH_TWO, findings)
        self.assertEqual(len(world.posted), 2)
        last = world.bodies()[-1]
        self.assertEqual(pipeline_act.read_trailer(last)["act"], FINDINGS_ACT)
        self.assertIn(world.card(FINDINGS_TITLE)["identifier"], last)
        self.assertRegex(out, r"(?m)^follow-up: none — .*already open")

    def test_a_review_that_never_lands_leaves_the_backstop_watching(self):
        world = self._polish_card_on_an_open_pull_request()
        # Nothing the script posted reads as `review-follow-up`, so the
        # merged-review backstop's skip (DRE-10732) does not apply.
        self.assertEqual(world.acts(), [POLISH_ACT])
        for body in world.bodies():
            self.assertNotEqual(pipeline_act.read_trailer(body)["act"], FINDINGS_ACT)
        code, out = _run(world, "--unreviewed")
        self.assertEqual(code, 0, out)
        self.assertEqual(world.titles(), [POLISH_TITLE, UNREVIEWED_TITLE], out)
        self.assertIn(UNREVIEWED_TITLE, world.lookups)
        self.assertEqual(world.acts(), [POLISH_ACT, FINDINGS_ACT])


# ── the same verdict when the split does not apply ─────────────────────────


class NoSplitTest(unittest.TestCase):
    def test_one_card_holds_every_finding(self):
        cases = {
            "live": (dict(stage="live"), SORTED),
            "stage read fails": (dict(stage=None), SORTED),
            "no Polish heading": ({}, UNSORTED),
        }
        for name, (kw, findings) in cases.items():
            with self.subTest(case=name):
                world = _World(_record(), [_verdict("REQUEST_CHANGES", findings)], **kw)
                code, out = _run(world)
                self.assertEqual(code, 0, out)
                self.assertEqual(world.titles(), [FINDINGS_TITLE], out)
                body = world.card(FINDINGS_TITLE)["description"]
                for finding in (NEEDED_ONE, NEEDED_TWO, POLISH_ONE):
                    self.assertIn(finding, body)
                self.assertEqual(world.card(FINDINGS_TITLE)["labels"], ["agent:engineer"])
                self.assertEqual(world.acts(), [FINDINGS_ACT])

    def test_an_unsorted_verdict_never_reads_the_stage(self):
        world = _World(_record(), [_verdict("REQUEST_CHANGES", UNSORTED)])
        _run(world)
        self.assertEqual(world.stage_reads, 0)


# ── which open card stops which filing ─────────────────────────────────────


class OpenCardsTest(unittest.TestCase):
    def test_a_second_run_files_nothing(self):
        world = _World(_record(), [_verdict("REQUEST_CHANGES", SORTED)])
        _run(world)
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(world.created), 2)
        self.assertEqual(len(world.posted), 1)
        self.assertRegex(out, r"(?m)^follow-up: none — ")

    def test_a_second_run_after_both_cards_closed_files_nothing(self):
        world = _World(_record(), [_verdict("REQUEST_CHANGES", SORTED)])
        _run(world)
        world.open_cards.clear()
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual((len(world.created), len(world.posted)), (2, 1), out)

    def test_a_second_polish_only_run_after_its_card_closed_files_nothing(self):
        world = _World(_record(), [_verdict("APPROVE", POLISH_ONLY)])
        _run(world)
        world.open_cards.clear()
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual((len(world.created), len(world.posted)), (1, 1), out)

    def test_an_open_findings_card_stops_the_polish_card(self):
        # The pull request carries no comment naming the open card, so the
        # run names it (DRE-10717's recovery) and files nothing.
        world = _World(_record(), [_verdict("REQUEST_CHANGES", SORTED)],
                       open_cards={FINDINGS_TITLE: "DRE-777"})
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.created, [], out)
        self.assertEqual(world.acts(), [FINDINGS_ACT], out)
        self.assertIn("DRE-777", world.bodies()[0])
        self.assertIn("follow-up: none — DRE-777 is already open", out)

    def test_an_open_findings_card_stops_a_polish_only_approve(self):
        world = _World(_record(), [_verdict("APPROVE", POLISH_ONLY)],
                       open_cards={FINDINGS_TITLE: "DRE-777"})
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual((world.created, world.posted), ([], []), out)
        self.assertIn("follow-up: none — DRE-777 is already open", out)

    def test_an_open_polish_card_stops_a_second_polish_card(self):
        world = _World(_record(), [_verdict("APPROVE", POLISH_ONLY)],
                       open_cards={POLISH_TITLE: "DRE-888"})
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual((world.created, world.posted), ([], []), out)
        self.assertIn("follow-up: none — DRE-888 is already open", out)

    def test_an_open_polish_card_never_stops_the_findings_card(self):
        world = _World(_record(), [_verdict("REQUEST_CHANGES", SORTED)],
                       open_cards={POLISH_TITLE: "DRE-888"})
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.titles(), [FINDINGS_TITLE], out)
        self.assertEqual(world.acts(), [FINDINGS_ACT])
        self.assertIn("follow-up: none — DRE-888 is already open", out)

    def test_both_titles_are_looked_up_before_anything_is_filed(self):
        world = _World(_record(), [_verdict("REQUEST_CHANGES", SORTED)])
        _run(world)
        self.assertEqual(sorted(world.lookups), sorted([FINDINGS_TITLE, POLISH_TITLE]))

    def test_a_failed_lookup_files_nothing(self):
        for findings, token in ((SORTED, "REQUEST_CHANGES"), (POLISH_ONLY, "APPROVE")):
            with self.subTest(token=token):
                world = _World(_record(), [_verdict(token, findings)], lookup_fails=True)
                code, out = _run(world)
                self.assertNotEqual(code, 0)
                self.assertEqual((world.created, world.posted), ([], []), out)
                self.assertIn("lookup", out)


# ── the lines the post step appends below the verdict ──────────────────────


POST_VERDICT = ROOT / "scripts" / "post_verdict.sh"


def _refutation_footer() -> str:
    """The refutation footer, read off the post step that writes it."""
    m = re.search(r'"(♻️ re-review after refutation[^"]*)"', POST_VERDICT.read_text())
    assert m, "post_verdict.sh no longer writes the refutation footer"
    return m.group(1)


def _footers() -> dict:
    return {
        "snapshot": verdict_evidence.body_snapshot_footer("2026-12-16T10:00:00Z", ""),
        "snapshot, edited after": verdict_evidence.body_snapshot_footer(
            "2026-12-16T10:00:00Z", "2026-12-16T10:05:00Z"),
        "refutation": _refutation_footer(),
        "hold line": held_verdict.footer(HEAD, "123", "1"),
        "review ended": credential_rotation.RENEWED_MID_REVIEW_LINE,
    }


def _posted(token: str, findings: str, *footers: str, **kw) -> dict:
    """A verdict comment as post_verdict.sh composes it: the critic's body,
    then each footer on its own line below it (`printf '\\n%s\\n'`)."""
    verdict = _verdict(token, findings, **kw)
    for footer in footers:
        verdict["body"] = verdict["body"].rstrip("\n") + "\n\n" + footer + "\n"
    return verdict


EMPTY_POLISH = "### Needed for the first version\n\n" + NEEDED_ONE + "\n\n### Polish\n"
NONE_POLISH = ("### Needed for the first version\n\n" + NEEDED_ONE
               + "\n\n### Polish\n\nNone.\n")


class FooterTest(unittest.TestCase):
    def test_an_empty_polish_subsection_files_no_polish_card(self):
        for findings in (EMPTY_POLISH, NONE_POLISH):
            for name, footer in _footers().items():
                with self.subTest(findings=findings[-12:], footer=name):
                    world = _World(_record(), [_posted("REQUEST_CHANGES", findings, footer)])
                    code, out = _run(world)
                    self.assertEqual(code, 0, out)
                    self.assertEqual(world.titles(), [FINDINGS_TITLE], out)
                    self.assertEqual(world.acts(), [FINDINGS_ACT], out)
                    self.assertNotIn("polish", world.bodies()[0].lower())

    def test_a_polish_only_approve_whose_polish_is_empty_files_nothing(self):
        cases = {
            "empty": "### Needed for the first version\n\nNone.\n\n### Polish\n",
            "None.": "### Needed for the first version\n\nNone.\n\n### Polish\n\nNone.\n",
            "None": "### Needed for the first version\n\nNone\n\n### Polish\n\nnone\n",
        }
        footer = _footers()["snapshot"]
        for name, findings in cases.items():
            for state in ("MERGED", "OPEN"):
                with self.subTest(case=name, state=state):
                    world = _World(_record(state), [_posted("APPROVE", findings, footer)])
                    code, out = _run(world)
                    self.assertEqual(code, 0, out)
                    self.assertEqual((world.created, world.posted), ([], []), out)
                    self.assertRegex(out, r"(?m)^follow-up: none — ")

    def test_no_footer_is_quoted_on_either_card(self):
        footers = _footers()
        world = _World(_record(), [_posted("REQUEST_CHANGES", SORTED,
                                           footers["snapshot"], footers["refutation"],
                                           footers["hold line"])])
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.titles(), [FINDINGS_TITLE, POLISH_TITLE], out)
        polish = world.card(POLISH_TITLE)["description"]
        self.assertIn(POLISH_ONE, polish)
        for card in world.created:
            for name in ("snapshot", "refutation", "hold line"):
                self.assertNotIn(footers[name], card["description"], name)

    def test_the_footers_the_writer_cuts_are_the_ones_the_post_step_writes(self):
        mod = base._module()
        self.assertTrue(_refutation_footer().startswith(verdict_evidence.REFUTATION_PREFIX))
        for name, footer in _footers().items():
            with self.subTest(footer=name):
                self.assertTrue(mod.is_footer(footer), footer)
        for line in (NEEDED_ONE, POLISH_ONE, "None.", "### Polish"):
            self.assertFalse(mod.is_footer(line), line)


# ── a comment that failed after its cards were filed ───────────────────────


class _FlakyWorld(_World):
    """The world above, whose `gh pr comment` fails until `comment_fails` is
    cleared — a blip after the cards were filed."""

    comment_fails = True

    def run(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        if argv[:3] == ["gh", "pr", "comment"] and self.comment_fails:
            return SimpleNamespace(returncode=1, stdout="", stderr="HTTP 502")
        return super().run(argv, **kwargs)


class CommentRecoveryTest(unittest.TestCase):
    def _failed_first_run(self) -> _FlakyWorld:
        world = _FlakyWorld(_record(), [_verdict("REQUEST_CHANGES", SORTED)])
        code, out = _run(world)
        self.assertEqual(code, 1, out)
        self.assertEqual(world.titles(), [FINDINGS_TITLE, POLISH_TITLE], out)
        self.assertEqual(world.posted, [], out)
        world.comment_fails = False
        return world

    def test_the_next_run_names_both_open_cards_and_files_nothing(self):
        world = self._failed_first_run()
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.titles(), [FINDINGS_TITLE, POLISH_TITLE], out)
        self.assertEqual(world.acts(), [FINDINGS_ACT], out)
        body = world.bodies()[0]
        for card in world.created:
            self.assertIn(card["identifier"], body)
        self.assertIn("naming it on #", out)

    def test_the_run_after_that_posts_nothing(self):
        world = self._failed_first_run()
        _run(world)
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual((len(world.created), len(world.posted)), (2, 1), out)

    def test_a_polish_only_approve_never_posts_the_findings_act(self):
        # An open findings card from an earlier head stops the polish card;
        # an APPROVE asked for no findings card, so it names nothing.
        world = _World(_record(), [_verdict("APPROVE", POLISH_ONLY)],
                       open_cards={FINDINGS_TITLE: "DRE-777", POLISH_TITLE: "DRE-888"})
        code, out = _run(world)
        self.assertEqual(code, 0, out)
        self.assertEqual((world.created, world.posted), ([], []), out)


# ── the records that enumerate what this writer files ──────────────────────


class RecordsTest(unittest.TestCase):
    def test_the_card_writer_row_lists_the_polish_title(self):
        rows = json.loads((ROOT / "config" / "notice-writers.json").read_text())["writers"]
        [row] = [r for r in rows if r.get("file") == "scripts/review_follow_up.py"]
        self.assertIn("<repo>: polish findings on #<pr> — <card>", row["title"])
        self.assertIn(polish_list.LABEL, row["reason"])

    def test_the_review_follow_up_row_says_the_comment_can_name_the_polish_card(self):
        means = pipeline_act.record(FINDINGS_ACT)["means"]
        self.assertNotIn("filed ONE follow-up card", means)
        self.assertIn("polish card", means)


# ── the act row and the label ──────────────────────────────────────────────


class ActRowTest(unittest.TestCase):
    def test_the_row_is_declared_as_the_contract_states(self):
        row = pipeline_act.record(POLISH_ACT)
        self.assertEqual(row["tag"], POLISH_ACT)
        self.assertEqual(row["kind"], "progress")
        self.assertIs(row["adopted"], False)
        self.assertEqual(row["state"], "unchanged")
        self.assertIsNone(row["discharges"])
        self.assertIsNone(row["cadence_s"])
        self.assertRegex(row["cadence_why"], r"(?i)nothing")
        self.assertEqual(row["emits"]["file"], "scripts/review_follow_up.py")
        self.assertEqual(SCRIPT.read_text().count(row["emits"]["anchor"]), 1)

    def test_the_row_carries_every_field_the_review_follow_up_row_does(self):
        self.assertEqual(set(pipeline_act.record(POLISH_ACT)),
                         set(pipeline_act.record(FINDINGS_ACT)))

    def test_the_writer_reads_both_acts_off_the_registry(self):
        mod = base._module()
        self.assertEqual((mod.ACT, mod.POLISH_ACT), (FINDINGS_ACT, POLISH_ACT))

    def test_the_registry_check_passes(self):
        res = subprocess.run([sys.executable, str(ROOT / "scripts" / "pipeline_act.py"), "check"],
                             capture_output=True, text=True, cwd=ROOT, timeout=300)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_the_receipt_guard_passes(self):
        res = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_act_receipts.py")],
                             capture_output=True, text=True, cwd=ROOT, timeout=300)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


class LabelTest(unittest.TestCase):
    def test_the_writer_carries_no_copy_of_the_label(self):
        self.assertEqual(polish_list.LABEL, "polish-list")
        self.assertNotIn(polish_list.LABEL, SCRIPT.read_text())

    def test_the_writer_imports_the_label(self):
        self.assertIs(base._module().polish_list, polish_list)


if __name__ == "__main__":
    unittest.main()
