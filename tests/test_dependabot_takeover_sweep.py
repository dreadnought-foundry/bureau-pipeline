"""The sweep files one takeover card per Dependabot pull request the critic
rejected, links it on the pull request, and never files twice (DRE-9541).

`scripts/dependabot_takeover.py` (DRE-9540) says what a takeover card is and
which pull request earns one. This is the step that files them:
`reconcile.file_dependabot_takeovers`, run on every full sweep right after
`review_dependabot_prs`. On 2026-12-01 eight rejected Dependabot pull requests
sat open with nobody on them — agent-bureau #4772, #4773 and #4778;
bureau-pipeline #1551; foundry #201, #205 and #207; and portico #1114.

What these tests pin, one class per acceptance criterion:

  * THE FLEET REPLAY — the eight, one pass per repo with `REPO_SLUG` set to
    that repo: eight creates, nothing deferred, each card labeled for the
    repo the sweep runs in and filed into the create lane.
  * THE LISTING — one read through `_gh_as_reader`, open, Dependabot's only,
    at most `DEPENDABOT_TAKEOVER_LIST_LIMIT`, and a full page says so.
  * THE PACE — eight candidates in one repo take three passes at three
    creates a pass, oldest number first.
  * NEVER TWICE — a receipt settles the pull request whatever head it names;
    a deleted receipt is found again in Linear and re-posted, not re-filed.
  * NOT CANDIDATES — an APPROVE, no verdict, a person's `dependabot/*` branch
    and a rejection the QA bot did not write file nothing.
  * FAILURES — a refused create and a refused comment are recorded with the
    pull request's number, and the next pull request is still filed.
  * OFF THE MAP — a repo the repo map does not carry reads nothing.
  * THE REGISTRY — `dependabot-taken-over` is declared, emitted by the module.

`gh`, `_gh_as_reader`, `subprocess.run` and `linear_ops` are stubbed as
`tests/test_dependabot_card.py` stubs them. No test reads GitHub or Linear.
bureau-pipeline #1551, agent-bureau #4772 and agent-bureau #4777 are DRE-9540's
fixtures, copied from the live pull requests; the other six carry their live
numbers, titles, branches and heads (read 2026-12-02) and a verdict in the
critic's shape bound to that head.

Run: cd bureau-pipeline && python3 -m pytest tests/test_dependabot_takeover_sweep.py -v
"""

from __future__ import annotations

import contextlib
import inspect
import io
import json
import os
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/bureau-pipeline")
os.environ.setdefault("REPO_SLUG", "bureau-pipeline")
os.environ.setdefault("GH_TOKEN", "x")

import dependabot_takeover  # noqa: E402
import pipeline_act  # noqa: E402
import reconcile  # noqa: E402
import validate_card  # noqa: E402
from test_dependabot_takeover import (  # noqa: E402
    QA_BOT,
    WORKER_BOT,
    comment,
    pr_1551,
    pr_4772,
    pr_4777,
)

OWNER = "dreadnought-foundry"
ACT = "dependabot-taken-over"


# --------------------------------------------------------------------------- #
# fixtures                                                                     #
# --------------------------------------------------------------------------- #

def verdict(decision: str, sha: str, finding: str) -> str:
    """A critic comment in the shape the QA bot writes it."""
    return (
        f"🔎 QA Critic — VERDICT: {decision} cause:defect @{sha} content:{'0' * 64}\n\n\n"
        "## Summary\n\nRoutine dependency maintenance from the automated update service.\n\n"
        "## For the fixing agent\n\n"
        f"### 1. BLOCKING — {finding}\n\n"
        f"The update leaves {finding.lower()} behind.\n"
    )


def rejected(repo: str, number: int, title: str, branch: str, sha: str, finding: str,
             *, author: str = "app/dependabot", reviewer: str = QA_BOT,
             decision: str = "REQUEST_CHANGES") -> dict:
    url = f"https://github.com/{OWNER}/{repo}/pull/{number}"
    return {
        "number": number,
        "url": url,
        "title": title,
        "headRefName": branch,
        "headRefOid": sha,
        "author": {"login": author},
        "body": f"Bumps the group.\n\nUpdates `dep-{number}` from 1.0.0 to 1.1.0\n",
        "comments": [comment(reviewer, verdict(decision, sha, finding), url + "#issuecomment-1")],
    }


def _sha(n: int) -> str:
    return f"{n:040x}"


#: The eight, by the repo whose sweep sees them. #1551 and #4772 are DRE-9540's
#: verbatim fixtures; the rest carry their live number, title, branch and head.
FLEET: dict[str, list[dict]] = {
    "agent-bureau": [
        pr_4772(),
        rejected("agent-bureau", 4773,
                 "chore(deps): Bump python from 3.14-slim to 3.15-slim in /docker in the "
                 "compose-docker-minor-patch group",
                 "dependabot/docker_compose/docker/compose-docker-minor-patch-5e9a996020",
                 "bbc4d620bb637db634f471869e7e1dfa5f213139",
                 "Finding 4773: the compose stacks move to 3.15 while CI stays on 3.14"),
        rejected("agent-bureau", 4778,
                 "chore(deps): Bump the console-web-npm-minor-patch group in /console/web with 9 updates",
                 "dependabot/npm_and_yarn/console/web/console-web-npm-minor-patch-e23c0c9952",
                 "7d3497be5b0d4d09bc528fcaabda697da854a51f",
                 "Finding 4778: the lockfile and the manifest disagree on two packages"),
    ],
    "bureau-pipeline": [pr_1551()],
    "foundry": [
        rejected("foundry", 201,
                 "build(deps): bump aws-actions/configure-aws-credentials from 6.3.0 to 6.3.1 "
                 "in the actions-minor-patch group",
                 "dependabot/github_actions/actions-minor-patch-8f5ae33e53",
                 "9212e261036519236584dd101024430468b5984f",
                 "Finding 201: the pinned action digest and its comment disagree"),
        rejected("foundry", 205,
                 "build(deps-dev): bump the foundry-pip-minor-patch group with 8 updates",
                 "dependabot/pip/foundry-pip-minor-patch-bc66568a39",
                 "545ddcc0f871d539d7f526966a47a00d7506e0d3",
                 "Finding 205: the lock file was not regenerated with the manifest"),
        rejected("foundry", 207,
                 "build(deps): update sentry-sdk requirement from <3,>=2.40 to >=2.40,<4 in "
                 "/libraries/python/keel-errors",
                 "dependabot/pip/libraries/python/keel-errors/sentry-sdk-gte-2.40-and-lt-4",
                 "f747079250aa74ad53ac24e0b3a405de2a7e7a2d",
                 "Finding 207: a major version is admitted without its migration"),
    ],
    "portico": [
        rejected("portico", 1114,
                 "Bump the app-npm-minor-patch group in /client/app with 9 updates",
                 "dependabot/npm_and_yarn/client/app/app-npm-minor-patch-967fc24901",
                 "1544ee7f3775479dacad69bd31b0384784c49d3b",
                 "Finding 1114: the visual snapshots were not refreshed"),
    ],
}

#: A phrase only that pull request's quoted findings carry.
FINDING_OF = {
    4772: "the interpreter bump is half-applied",
    1551: "twelve checks record the pre-bump pins as literals",
    **{pr["number"]: f"Finding {pr['number']}:" for prs in FLEET.values() for pr in prs
       if pr["number"] not in (4772, 1551)},
}


def with_receipt(pr: dict, card: str, head: str | None = None) -> dict:
    """The pull request as the next pass lists it: the worker bot's receipt
    for `card`, bound to `head` (its current head by default), on the thread."""
    body = pipeline_act.receipt(ACT, dependabot_takeover.receipt_detail(card, head or pr["headRefOid"]))
    return {**pr, "comments": [*pr["comments"], comment(WORKER_BOT, body)]}


class FakeLinear:
    """The two Linear calls the step makes, recorded with every argument."""

    def __init__(self, *, by_url=None, fail_create_for=(), fail_find=False, rate_limited=False):
        self.by_url = dict(by_url or {})
        self.fail_create_for = set(fail_create_for)
        self.fail_find = fail_find
        self.rate_limited = rate_limited
        self.created: list[dict] = []
        self.lookups: list[tuple] = []
        self.next_number = 9600

    def create_card(self, title, description, **kwargs):
        if self.rate_limited:
            raise reconcile.linear_ops.LinearRateLimited("Linear says RATELIMITED")
        url = description.splitlines()[0]
        if any(u in url for u in self.fail_create_for):
            raise reconcile.linear_ops.LinearError("Linear says 500")
        ident = f"DRE-{self.next_number}"
        self.next_number += 1
        self.created.append({"identifier": ident, "title": title, "description": description,
                             "kwargs": dict(kwargs)})
        return {"identifier": ident, "url": f"https://linear.app/x/issue/{ident}"}

    def find_by_pr_url(self, url, **kwargs):
        self.lookups.append((url, dict(kwargs)))
        if self.fail_find:
            raise reconcile.linear_ops.LinearError("Linear says 500")
        return self.by_url.get(url)


def sweep(prs, *, slug="bureau-pipeline", listing=None, fake=None, comment_rc_for=()):
    """One pass of the step over `prs`, as `REPO_SLUG=slug` runs it."""
    state = {"reads": [], "comments": [], "log": ""}
    fake = fake or FakeLinear()

    def reader(*args):
        state["reads"].append(list(args))
        return json.dumps(prs) if listing is None else listing

    def run(argv, **kwargs):
        assert argv[:3] == ["gh", "pr", "comment"], f"unexpected call: {argv}"
        number = int(argv[3])
        if "--body-file" in argv:
            body = Path(argv[argv.index("--body-file") + 1]).read_text()
        else:
            body = argv[argv.index("--body") + 1]
        state["comments"].append({"number": number, "body": body, "argv": list(argv)})
        rc = 1 if number in comment_rc_for else 0
        return SimpleNamespace(returncode=rc, stdout="", stderr="HTTP 403" if rc else "")

    def silent_gh(*args):
        raise AssertionError(f"the listing is read through _gh_as_reader, not gh(): {args}")

    out, err = io.StringIO(), io.StringIO()
    ops = reconcile.linear_ops
    with patch.object(reconcile, "REPO", f"{OWNER}/{slug}"), \
            patch.object(reconcile, "REPO_SLUG", slug), \
            patch.object(reconcile, "_gh_as_reader", side_effect=reader), \
            patch.object(reconcile, "gh", side_effect=silent_gh), \
            patch.object(reconcile.subprocess, "run", side_effect=run), \
            patch.object(ops, "create_card", side_effect=fake.create_card), \
            patch.object(ops, "find_by_pr_url", side_effect=fake.find_by_pr_url), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            reconcile.file_dependabot_takeovers()
        finally:
            state["log"] = out.getvalue() + err.getvalue()
    return state, fake


def deferred_count(log: str) -> int:
    m = re.search(r"(\d+) pull request\(s\) deferred", log)
    return int(m.group(1)) if m else 0


def carry(prs: list[dict], state: dict) -> list[dict]:
    """The listing the next pass reads: each comment this pass posted, on its
    pull request, authored by the worker bot."""
    posted = {}
    for c in state["comments"]:
        posted.setdefault(c["number"], []).append(comment(WORKER_BOT, c["body"]))
    return [{**pr, "comments": [*pr["comments"], *posted.get(pr["number"], [])]} for pr in prs]


class _Sweep(unittest.TestCase):
    def setUp(self):
        reconcile._write_failures.clear()
        reconcile._read_failures.clear()

    def tearDown(self):
        reconcile._write_failures.clear()
        reconcile._read_failures.clear()


# --------------------------------------------------------------------------- #
# the fleet replay                                                             #
# --------------------------------------------------------------------------- #

class FleetReplay(_Sweep):
    """The eight of 2026-12-01, one pass per repo."""

    def test_the_fixtures_are_the_eight_and_every_one_is_a_candidate(self):
        numbers = {slug: [p["number"] for p in prs] for slug, prs in FLEET.items()}
        self.assertEqual(numbers, {"agent-bureau": [4772, 4773, 4778], "bureau-pipeline": [1551],
                                   "foundry": [201, 205, 207], "portico": [1114]})
        for prs in FLEET.values():
            for pr in prs:
                self.assertTrue(dependabot_takeover.is_takeover_candidate(pr), pr["number"])
                _c, decision, sha = dependabot_takeover.newest_critic_verdict(pr)
                self.assertEqual((decision, sha), ("REQUEST_CHANGES", pr["headRefOid"]))
                self.assertEqual(_c["author"]["login"], QA_BOT)

    def test_four_passes_file_the_eight(self):
        expected = {"agent-bureau": 3, "bureau-pipeline": 1, "foundry": 3, "portico": 1}
        total = 0
        for slug, prs in FLEET.items():
            with self.subTest(repo=slug):
                self.assertIn(slug, validate_card.VALID_SLUGS)
                state, fake = sweep(prs, slug=slug)
                self.assertEqual(len(state["reads"]), 1)
                self.assertEqual(len(fake.created), expected[slug])
                self.assertEqual(deferred_count(state["log"]), 0, state["log"])
                self.assertNotIn("deferred", state["log"])
                by_url = {pr["url"]: pr for pr in prs}
                for card in fake.created:
                    first = card["description"].splitlines()[0]
                    self.assertTrue(first.startswith(dependabot_takeover.TAKES_OVER_PREFIX), first)
                    url = dependabot_takeover.takes_over_url(card["description"])
                    pr = by_url[url]
                    self.assertEqual(first, f"**Takes over:** <{pr['url']}>")
                    self.assertIn(FINDING_OF[pr["number"]], card["description"])
                    self.assertEqual(card["kwargs"]["repo_slug"], slug)
                    self.assertEqual(card["kwargs"]["labels"], [f"repo:{slug}", "agent:devops"])
                    self.assertNotIn("lane", card["kwargs"])
                    self.assertEqual(card["title"], dependabot_takeover.takeover_title(
                        slug, pr["number"], pr["title"]))
                self.assertEqual(sorted(c["number"] for c in state["comments"]),
                                 sorted(p["number"] for p in prs))
                self.assertEqual((reconcile._write_failures, reconcile._read_failures), ([], []))
                total += len(fake.created)
        self.assertEqual(total, 8)

    def test_the_slug_is_the_sweeps_own_never_the_urls(self):
        # A listing is this repo's, so its URLs name this repo — but the card's
        # repo is read off REPO_SLUG, the one fact the sweep was started with.
        foreign = {**pr_1551(), "url": "https://github.com/dreadnought-foundry/portico/pull/1551"}
        _state, fake = sweep([foreign], slug="foundry")
        self.assertEqual(len(fake.created), 1)
        self.assertEqual(fake.created[0]["kwargs"]["repo_slug"], "foundry")
        self.assertEqual(fake.created[0]["kwargs"]["labels"], ["repo:foundry", "agent:devops"])
        self.assertTrue(fake.created[0]["title"].startswith("foundry: "))

    def test_the_receipt_names_the_card_at_the_head_and_carries_the_act(self):
        state, fake = sweep([pr_1551()])
        self.assertEqual(len(state["comments"]), 1)
        posted = state["comments"][0]
        card = fake.created[0]["identifier"]
        self.assertEqual(posted["body"], pipeline_act.receipt(
            ACT, dependabot_takeover.receipt_detail(card, pr_1551()["headRefOid"])))
        self.assertEqual((pipeline_act.read_trailer(posted["body"]) or {}).get("act"), ACT)
        self.assertIn("--repo", posted["argv"])
        self.assertEqual(posted["argv"][posted["argv"].index("--repo") + 1],
                         f"{OWNER}/bureau-pipeline")
        self.assertEqual(dependabot_takeover.receipt_card(
            [comment(WORKER_BOT, posted["body"])], reconcile.is_worker_bot_comment), card)


# --------------------------------------------------------------------------- #
# the listing                                                                  #
# --------------------------------------------------------------------------- #

class Listing(_Sweep):

    def test_one_read_through_the_reader_open_dependabot_only_at_the_limit(self):
        state, _ = sweep([])
        self.assertEqual(len(state["reads"]), 1)
        argv = state["reads"][0]
        self.assertEqual(argv[:2], ["pr", "list"])
        self.assertEqual(argv[argv.index("--repo") + 1], f"{OWNER}/bureau-pipeline")
        self.assertEqual(argv[argv.index("--state") + 1], "open")
        self.assertEqual(reconcile.DEPENDABOT_TAKEOVER_LIST_LIMIT, 100)
        self.assertEqual(argv[argv.index("--limit") + 1], "100")
        self.assertEqual(argv[argv.index("--search") + 1], "author:app/dependabot")
        fields = argv[argv.index("--json") + 1].split(",")
        for field in ("number", "url", "title", "body", "headRefName", "headRefOid",
                      "author", "comments"):
            self.assertIn(field, fields)

    def test_a_full_page_says_it_may_be_cut_short(self):
        page = [{**pr_4777(), "number": n} for n in range(1, reconcile.DEPENDABOT_TAKEOVER_LIST_LIMIT + 1)]
        state, fake = sweep(page, slug="agent-bureau")
        self.assertRegex(state["log"], r"cut short")
        self.assertEqual(fake.created, [])
        state, _ = sweep(page[:-1], slug="agent-bureau")
        self.assertNotRegex(state["log"], r"cut short")

    def test_an_unreadable_or_unparseable_listing_files_nothing(self):
        for listing in ("", "not json", "{\"message\": \"Bad credentials\"}"):
            with self.subTest(listing=listing):
                state, fake = sweep([], listing=listing)
                self.assertEqual((fake.created, fake.lookups, state["comments"]), ([], [], []))


# --------------------------------------------------------------------------- #
# the pace                                                                     #
# --------------------------------------------------------------------------- #

class Pace(_Sweep):

    def test_eight_candidates_take_three_passes_oldest_first(self):
        self.assertEqual(reconcile.DEPENDABOT_TAKEOVER_CAP, 3)
        numbers = list(range(1601, 1609))
        prs = [rejected("bureau-pipeline", n, f"Bump dep-{n}",
                        f"dependabot/pip/dep-{n}", _sha(n), f"Finding {n}: a gap")
               for n in reversed(numbers)]
        created: list[int] = []
        expect = [(numbers[0:3], 5), (numbers[3:6], 2), (numbers[6:8], 0)]
        for i, (want, deferred) in enumerate(expect, start=1):
            with self.subTest(pass_=i):
                state, fake = sweep(prs)
                got = [int(dependabot_takeover.takes_over_url(c["description"]).rsplit("/", 1)[1])
                       for c in fake.created]
                self.assertEqual(got, want)
                self.assertEqual(deferred_count(state["log"]), deferred, state["log"])
                if not deferred:
                    self.assertNotIn("deferred", state["log"])
                self.assertEqual(sorted(c["number"] for c in state["comments"]), want)
                created += got
                prs = carry(prs, state)
        self.assertEqual(created, numbers)

    def test_a_reposted_receipt_takes_no_slot(self):
        prs = [rejected("bureau-pipeline", n, f"Bump dep-{n}", f"dependabot/pip/dep-{n}",
                        _sha(n), f"Finding {n}: a gap") for n in range(1701, 1705)]
        fake = FakeLinear(by_url={prs[0]["url"]: "DRE-9500"})
        state, fake = sweep(prs, fake=fake)
        self.assertEqual(len(fake.created), 3)
        self.assertEqual(deferred_count(state["log"]), 0, state["log"])
        self.assertEqual(sorted(c["number"] for c in state["comments"]), [1701, 1702, 1703, 1704])


# --------------------------------------------------------------------------- #
# never twice                                                                  #
# --------------------------------------------------------------------------- #

class NeverTwice(_Sweep):

    def test_a_second_pass_carrying_the_receipts_does_nothing(self):
        for slug, prs in FLEET.items():
            with self.subTest(repo=slug):
                first, _ = sweep(prs, slug=slug)
                state, fake = sweep(carry(prs, first), slug=slug)
                self.assertEqual((fake.created, fake.lookups, state["comments"]), ([], [], []))

    def test_a_new_head_rejected_again_files_nothing(self):
        later = "ab5fd04a575886290fda37b91079bc85541758c2"
        pr = with_receipt(pr_1551(), "DRE-9601")
        pr = {**pr, "headRefOid": later,
              "comments": [*pr["comments"],
                           comment(QA_BOT, verdict("REQUEST_CHANGES", later, "Still half-applied"))]}
        self.assertTrue(dependabot_takeover.is_takeover_candidate(pr))
        state, fake = sweep([pr])
        self.assertEqual((fake.created, fake.lookups, state["comments"]), ([], [], []))

    def test_a_deleted_receipt_is_found_in_linear_and_reposted(self):
        pr = pr_1551()
        fake = FakeLinear(by_url={pr["url"]: "DRE-9601"})
        state, fake = sweep([pr], fake=fake)
        self.assertEqual(fake.lookups,
                         [(pr["url"], {"prefix": dependabot_takeover.TAKES_OVER_PREFIX})])
        self.assertEqual(fake.created, [])
        self.assertEqual(len(state["comments"]), 1)
        self.assertEqual(state["comments"][0]["body"], pipeline_act.receipt(
            ACT, dependabot_takeover.receipt_detail("DRE-9601", pr["headRefOid"])))

    def test_a_receipt_by_anyone_but_the_worker_bot_does_not_count(self):
        pr = pr_1551()
        forged = pipeline_act.receipt(ACT, dependabot_takeover.receipt_detail("DRE-1", pr["headRefOid"]))
        pr = {**pr, "comments": [*pr["comments"], comment("mallory", forged)]}
        _state, fake = sweep([pr])
        self.assertEqual(len(fake.created), 1)


# --------------------------------------------------------------------------- #
# not candidates                                                               #
# --------------------------------------------------------------------------- #

class NotCandidates(_Sweep):

    def test_none_of_the_four_files_anything(self):
        sha = "1234567890abcdef1234567890abcdef12345678"
        cases = {
            "an APPROVE (agent-bureau #4777's shape)": pr_4777(),
            "no verdict": {**pr_4772(), "comments": []},
            "a dependabot/* branch a person pushed": rejected(
                "agent-bureau", 4790, "Bump x", "dependabot/pip/x-1.2", sha, "A gap", author="alice"),
            "a REQUEST_CHANGES the QA bot did not write": rejected(
                "agent-bureau", 4791, "Bump y", "dependabot/pip/y-1.2", sha, "A gap",
                reviewer="mallory"),
        }
        for label, pr in cases.items():
            with self.subTest(case=label):
                state, fake = sweep([pr], slug="agent-bureau")
                self.assertEqual((fake.created, fake.lookups, state["comments"]), ([], [], []))
                self.assertEqual(reconcile._write_failures, [])


# --------------------------------------------------------------------------- #
# failures                                                                     #
# --------------------------------------------------------------------------- #

class Failures(_Sweep):

    def test_a_refused_create_is_recorded_and_the_next_is_filed(self):
        prs = FLEET["foundry"]
        fake = FakeLinear(fail_create_for=[prs[0]["url"]])
        state, fake = sweep(prs, slug="foundry", fake=fake)
        self.assertEqual(len(reconcile._write_failures), 1, reconcile._write_failures)
        self.assertIn("#201", reconcile._write_failures[0])
        self.assertEqual([dependabot_takeover.takes_over_url(c["description"]) for c in fake.created],
                         [prs[1]["url"], prs[2]["url"]])
        self.assertEqual(sorted(c["number"] for c in state["comments"]), [205, 207])

    def test_a_refused_lookup_is_recorded_and_the_next_is_filed(self):
        prs = FLEET["foundry"]
        state, fake = sweep(prs, slug="foundry", fake=FakeLinear(fail_find=True))
        self.assertEqual(len(reconcile._write_failures), 3)
        for number, failure in zip((201, 205, 207), reconcile._write_failures):
            self.assertIn(f"#{number}", failure)
        self.assertEqual((fake.created, state["comments"]), ([], []))

    def test_a_refused_comment_is_recorded_and_the_next_is_filed(self):
        prs = FLEET["agent-bureau"]
        state, fake = sweep(prs, slug="agent-bureau", comment_rc_for={4772})
        self.assertEqual(len(fake.created), 3)
        self.assertEqual(len(reconcile._write_failures), 1, reconcile._write_failures)
        self.assertIn("#4772", reconcile._write_failures[0])
        self.assertEqual([c["number"] for c in state["comments"]], [4772, 4773, 4778])

    def test_a_rate_limit_is_raised_not_swallowed(self):
        with self.assertRaises(reconcile.linear_ops.LinearRateLimited):
            sweep([pr_1551()], fake=FakeLinear(rate_limited=True))


# --------------------------------------------------------------------------- #
# off the map                                                                  #
# --------------------------------------------------------------------------- #

class OffTheMap(_Sweep):

    def test_a_repo_off_the_map_reads_nothing(self):
        self.assertNotIn("bureau-harness", validate_card.VALID_SLUGS)
        state, fake = sweep([pr_1551()], slug="bureau-harness")
        self.assertEqual((state["reads"], fake.created, fake.lookups, state["comments"]),
                         ([], [], [], []))
        self.assertEqual((reconcile._write_failures, reconcile._read_failures), ([], []))


# --------------------------------------------------------------------------- #
# the sweep and the registry                                                   #
# --------------------------------------------------------------------------- #

class SweepAndRegistry(unittest.TestCase):

    def test_the_step_runs_right_after_the_review_dispatch(self):
        src = inspect.getsource(reconcile.main)
        steps = [line.strip() for line in src.splitlines()
                 if line.strip().endswith(",") and not line.strip().startswith("#")]
        self.assertIn("file_dependabot_takeovers,", steps)
        at = steps.index("review_dependabot_prs,")
        self.assertEqual(steps[at + 1], "file_dependabot_takeovers,")

    def test_the_act_is_declared_and_emitted_by_the_module(self):
        row = pipeline_act.record(ACT)
        self.assertEqual(row["tag"], dependabot_takeover.RECEIPT_TAG)
        self.assertEqual(row["tag"], "dependabot-takeover")
        self.assertIs(row["adopted"], True)
        self.assertEqual((row["kind"], row["state"]), ("recovery", "unchanged"))
        self.assertEqual(row["next_actor"], "plan.yml")
        self.assertEqual(row["subscriber"], pipeline_act.record("inherited-red-main-returned")["subscriber"])
        self.assertIsNone(row["discharges"])
        self.assertIsNone(row["cadence_s"])
        self.assertTrue(row["cadence_why"].strip())
        self.assertEqual(row["emits"], {"file": "scripts/dependabot_takeover.py",
                                        "anchor": "this pull request will be closed when that merges"})
        self.assertEqual(pipeline_act.problems(), [])

    def test_the_sweep_writes_the_act_name_never_the_tag(self):
        src = (SCRIPTS / "reconcile.py").read_text()
        self.assertIn(f'"{ACT}"', src)
        self.assertNotIn('"dependabot-takeover"', src)


if __name__ == "__main__":
    unittest.main()
