"""RED-first tests: a rescue that cannot push still DELIVERS (DRE-3262).

THE INCIDENT (2026-09-06, agent-bureau run 34045232203, card DRE-3165). The
build ran 93 minutes, finished 5/5 green with four commits on the runner, and
could not push — the job's start token had died at the hour, which DRE-3043
made survivable. The rescue step then ran with its OWN two fresh mints
(DRE-3098) and GitHub refused that push too: `RESCUE_PUSH_STATUS: 400`. So the
branch `agent/DRE-3165-console-release-train` never appeared.

What DID survive is the artifact the rescue wrote — `rescue-DRE-3165.patch`,
235 KB, 4 commits, 35 files. A person found it by hand at 11:05 PT
(`gh run download` → `git am -3` → push → PR). Nothing in the pipeline told
anyone it was there: the card's last two comments said "5/5 branch ready — the
push-rescue step delivers the branch and opens the PR" and then "Could not read
this card's PR state from GitHub (API error), so this run is NOT being recorded
as a dead agent". Without the hand step the card would have been rebuilt from
nothing — ~90 minutes and the run's cost again.

A rescued patch only a human knows about is the DRE-3043 loss with an extra
step. So the run's LAST step must do two things, and both are pinned below:

  1. SAY IT, in the grammar a reader and a machine can both use —
     `🚨 rescue-push-failed: status 400 on both mints — the work is in artifact
     rescue-DRE-n.patch on run <id>; nothing will open a PR until it is
     delivered`.
  2. HAND THE DELIVERY TO SOMETHING THAT CAN DO IT — a `deliver-rescue`
     workflow_dispatch carrying the run id, which downloads the artifact with a
     NEW job's own token, applies it on a fresh branch and opens the pull
     request. When the dispatch cannot be made the same comment says so, and
     the reconcile sweep re-checks off the artifact fact rather than the PR
     list (tests/test_check_agent_result_failed_delivery.py).

Run: cd bureau-pipeline && python3 -m pytest tests/test_push_rescue_delivery.py -v
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LINEAR_API_KEY", "test-key")
os.environ.setdefault("REPO", "dreadnought-foundry/agent-bureau")
os.environ.setdefault("GH_TOKEN", "x")

import deliver_rescue  # noqa: E402
import lane_contract  # noqa: E402
import push_rescue  # noqa: E402
import step_shell  # noqa: E402

import test_platform_fault_scenario as report_harness  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
AGENT_TASK = WORKFLOWS / "agent-task.yml"
DELIVER = WORKFLOWS / "deliver-rescue.yml"
DELIVER_STUB = WORKFLOWS / "self-deliver-rescue.yml"
TASK_STUB = WORKFLOWS / "self-agent-task.yml"
FIX_STUB = WORKFLOWS / "self-agent-fix.yml"
MEDIC_STUB = WORKFLOWS / "self-medic.yml"
README = ROOT / "README.md"

# The incident's own facts. The artifact name, the run id and the status are
# what the card must name, so they are spelled here rather than derived.
CARD = "DRE-3165"
RUN_ID = "34045232203"
ARTIFACT = "rescue-DRE-3165.patch"
REPO = "dreadnought-foundry/agent-bureau"

# The line the card asked for, verbatim. Pinned as a literal on purpose: it is
# the contract between the run that writes it, the human who reads it and the
# sweep that parses it, so a reword is a decision and not a typo.
EXPECTED_LINE = (
    "🚨 rescue-push-failed: status 400 on both mints — the work is in artifact "
    "rescue-DRE-3165.patch on run 34045232203; nothing will open a PR until it "
    "is delivered"
)


def _on(doc: dict) -> dict:
    on = doc.get("on", doc.get(True))
    return on if isinstance(on, dict) else {}


def _step(workflow: Path, name: str, job: str) -> dict:
    doc = yaml.safe_load(step_shell.workflow_source(workflow))
    for step in doc["jobs"][job]["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"{workflow.name} has no {name!r} step")


def report_step_source() -> str:
    src = step_shell.workflow_source(AGENT_TASK)
    m = re.search(
        r"name:\s*Report result to Linear(.*?)(?:\n      - name:|\Z)", src, re.S
    )
    assert m, "'Report result to Linear' step not found"
    return m.group(1)


def readme_stub(marker: str) -> dict:
    """The fenced YAML block in README.md whose first line names a product-repo
    stub file. That block is the ONLY instruction a fleet repo has for building
    the stub, so it is parsed as YAML and held to what the code needs — not
    grepped for a string that could sit in prose beside it."""
    for block in re.findall(r"```yaml\n(.*?)```", README.read_text(), re.S):
        if marker in block.splitlines()[0]:
            return yaml.safe_load(block)
    raise AssertionError(f"README.md has no ```yaml block for {marker!r}")


def report_code() -> str:
    """The Report step with its comment lines stripped — the comments quote the
    incident's own wording, which must not answer a source-level pin."""
    return "\n".join(
        line for line in report_step_source().splitlines()
        if not line.lstrip().startswith("#")
    )


# Options that carry a value, so the value is never mistaken for the command.
# `-C <dir>` is the one the delivery actually uses; the rest are here because a
# stub that is wrong about git's grammar is the bug this list exists to prevent.
_OPTS_WITH_VALUES = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--repo"}
)


def _subcommand(argv: list[str]) -> str:
    """The command being run, not the line it was run on: `git -C <dir> am -3
    <patch>` is `am`.

    Options and their values are skipped, so a needle can only ever match the
    command itself — never a path, a branch name, or the random name of the
    temp directory the patch happens to sit in (DRE-3490).
    """
    rest = list(argv[1:])
    while rest:
        token = rest.pop(0)
        if token in _OPTS_WITH_VALUES:
            if rest:
                rest.pop(0)
            continue
        if token.startswith("-"):
            continue
        return token
    return ""


# --------------------------------------------------------------------------
# 1. THE LINE — one grammar, written and parsed by one module
# --------------------------------------------------------------------------
class TheAnnouncement(unittest.TestCase):
    def test_it_is_the_line_the_card_asked_for(self):
        self.assertEqual(
            deliver_rescue.announcement(
                CARD, artifact=ARTIFACT, run_id=RUN_ID, status="400", mints=2
            ),
            EXPECTED_LINE,
        )

    def test_it_names_the_artifact_and_the_run(self):
        line = deliver_rescue.announcement(
            CARD, artifact=ARTIFACT, run_id=RUN_ID, status="400"
        )
        self.assertIn(ARTIFACT, line)
        self.assertIn(RUN_ID, line)

    def test_an_unreadable_status_is_not_invented(self):
        """`http_status` answers "" for a refusal it cannot name (DRE-3098) —
        the receipt must say so rather than print a number nobody saw."""
        line = deliver_rescue.announcement(
            CARD, artifact=ARTIFACT, run_id=RUN_ID, status=""
        )
        self.assertIn("no HTTP status", line)
        self.assertNotIn("status  ", line)

    def test_one_mint_is_not_reported_as_both(self):
        line = deliver_rescue.announcement(
            CARD, artifact=ARTIFACT, run_id=RUN_ID, status="400", mints=1
        )
        self.assertNotIn("both mints", line)

    def test_the_parser_reads_what_the_writer_wrote(self):
        """The sweep re-checks off this line, so the grammar and its parser can
        never drift: the round trip is the test."""
        marker = deliver_rescue.parse_marker(EXPECTED_LINE)
        self.assertIsNotNone(marker)
        self.assertEqual(marker.run_id, RUN_ID)
        self.assertEqual(marker.artifact, ARTIFACT)

    def test_ordinary_prose_is_not_a_marker(self):
        self.assertIsNone(deliver_rescue.parse_marker(
            "the rescue push failed and I downloaded rescue-DRE-3165.patch by hand"
        ))

    def test_a_delivered_card_has_no_pending_delivery(self):
        pending = deliver_rescue.pending_delivery([
            EXPECTED_LINE,
            f"🚚 {deliver_rescue.DELIVERED_TAG}: run {RUN_ID}'s artifact "
            f"{ARTIFACT} is now https://github.com/x/y/pull/9",
        ])
        self.assertIsNone(pending)

    def test_an_undelivered_card_has_one(self):
        pending = deliver_rescue.pending_delivery(["⏳ 5/5 done", EXPECTED_LINE])
        self.assertIsNotNone(pending)
        self.assertEqual(pending.run_id, RUN_ID)


# --------------------------------------------------------------------------
# 2. THE HAND-OFF — the dispatch, and the honesty when it cannot be made
# --------------------------------------------------------------------------
class TheHandoff(unittest.TestCase):
    def setUp(self):
        self.posted: list[str] = []
        self.calls: list[list[str]] = []

    def _run(self, code=0, err=""):
        def run(argv, **kw):
            self.calls.append(list(argv))
            return code, "", err
        return run

    def handoff(self, **kw):
        return deliver_rescue.handoff(
            CARD, repo=REPO, run_id=RUN_ID, artifact=ARTIFACT,
            status="400", mints=2, run=self._run(**kw),
            post=self.posted.append,
        )

    def test_the_card_gets_the_line_in_the_same_run(self):
        self.handoff()
        self.assertEqual(len(self.posted), 1, self.posted)
        self.assertIn(EXPECTED_LINE, self.posted[0])

    def test_the_delivery_is_dispatched_in_the_same_run(self):
        outcome = self.handoff()
        self.assertTrue(outcome.dispatched)
        dispatch = [c for c in self.calls if "workflow" in c and "run" in c]
        self.assertEqual(len(dispatch), 1, self.calls)
        argv = " ".join(dispatch[0])
        self.assertIn(deliver_rescue.delivery_workflow(REPO), argv)
        self.assertIn(f"run_id={RUN_ID}", argv)
        self.assertIn(f"card={CARD}", argv)
        self.assertIn(f"artifact={ARTIFACT}", argv)

    def test_the_dispatch_targets_the_repo_the_artifact_lives_in(self):
        self.handoff()
        argv = self.calls[0]
        self.assertIn("--repo", argv)
        self.assertEqual(argv[argv.index("--repo") + 1], REPO)

    def test_the_self_host_repo_dispatches_its_own_stub(self):
        """review_workflow()/fix_workflow()'s rule (DRE-2056): in
        bureau-pipeline the reusable filename is workflow_call-only and
        `gh workflow run` on it 422s, so the dispatch names the stub."""
        self.assertEqual(
            deliver_rescue.delivery_workflow("dreadnought-foundry/bureau-pipeline"),
            "self-deliver-rescue.yml",
        )
        self.assertEqual(deliver_rescue.delivery_workflow(REPO), "deliver-rescue.yml")

    def test_a_refused_dispatch_says_a_human_is_needed(self):
        outcome = self.handoff(code=1, err="HTTP 404: Not Found")
        self.assertFalse(outcome.dispatched)
        body = self.posted[0]
        self.assertIn(EXPECTED_LINE, body)
        self.assertIn("could not be dispatched", body.lower())
        self.assertIn(ARTIFACT, body)

    def test_the_card_is_told_even_when_the_dispatch_cannot_be_made(self):
        """The comment is the only channel that survives a repo with no stub —
        it must be posted whatever the dispatch answers."""
        self.handoff(code=1, err="HTTP 404")
        self.assertEqual(len(self.posted), 1)

    def test_it_quotes_githubs_own_refusal_when_the_rescue_captured_one(self):
        """AC 1's other half: the git stderr the incident's log held and the
        card never saw. Passed through, never re-derived."""
        stderr = "fatal: unable to access 'https://github.com/o/r/': The requested URL returned error: 400"
        outcome = deliver_rescue.handoff(
            CARD, repo=REPO, run_id=RUN_ID, artifact=ARTIFACT, status="400",
            mints=2, stderr=stderr, run=self._run(), post=self.posted.append,
        )
        self.assertTrue(outcome.dispatched)
        self.assertIn("returned error: 400", self.posted[0])

    def test_no_token_ever_reaches_the_card(self):
        """The stderr is git's, but it crosses into a comment — anything that
        looks like a credential is redacted before it is posted."""
        stderr = "remote: Invalid username or password ghs_aBcD1234567890aBcD1234567890aBcD12"
        deliver_rescue.handoff(
            CARD, repo=REPO, run_id=RUN_ID, artifact=ARTIFACT, status="400",
            mints=2, stderr=stderr, run=self._run(), post=self.posted.append,
        )
        self.assertNotIn("ghs_aBcD1234567890aBcD1234567890aBcD12", self.posted[0])


# --------------------------------------------------------------------------
# 2b. THE CAUSE — a refused dispatch says which fix applies (DRE-7476)
# --------------------------------------------------------------------------
# What GitHub answers a dispatch depends on the token as much as on the file:
# under a token with no Actions permission the workflow lookup answers 403
# whether the file is there or not (DRE-1254), and under one holding
# `actions: write` a missing file answers 404. So the dispatch's own error
# decides nothing, and both shapes are driven against every probe answer.
DISPATCH_FAILURES = {
    "403": "HTTP 403: Resource not accessible by integration "
           "(https://api.github.com/repos/dreadnought-foundry/agent-bureau/"
           "actions/workflows/deliver-rescue.yml)",
    "404": "HTTP 404: Not Found (https://api.github.com/repos/"
           "dreadnought-foundry/agent-bureau/actions/workflows/"
           "deliver-rescue.yml)",
}

# What `gh api --include` hands back for the workflow file's contents read.
PROBE_ANSWERS = {
    "404": (1, 'HTTP/2.0 404 Not Found\nContent-Type: application/json\n\n'
               '{"message":"Not Found"}', "gh: Not Found (HTTP 404)"),
    "200": (0, 'HTTP/2.0 200 OK\nContent-Type: application/json\n\n'
               '{"name":"deliver-rescue.yml","type":"file"}', ""),
    "401": (1, 'HTTP/2.0 401 Unauthorized\nContent-Type: application/json\n\n'
               '{"message":"Bad credentials"}', "gh: Bad credentials (HTTP 401)"),
    "raise": OSError("gh: the read could not be made"),
}

PROBE_CAUSES = {"404": "missing", "200": "refused", "401": "unknown",
                "raise": "unknown"}

APP_TOKEN = "the App token (no GH_DISPATCH_TOKEN)"
JOB_TOKEN = "the job's own token (GH_DISPATCH_TOKEN)"
FIX_BRANCH = f"agent/{CARD}-console-release-train"


def cause_sentence(cause: str, *, workflow: str = "deliver-rescue.yml",
                   repo: str = REPO, credential: str = APP_TOKEN,
                   status: str = "") -> str:
    """The contract's sentence, spelled out here rather than imported: the
    proof card reads it off the card, so a reword is a decision."""
    if cause == "missing":
        return (
            f"cause: missing — `{workflow}` is not in `{repo}` (a contents read "
            f"as {credential} answered 404). Install the Deliver Rescue stub, "
            f"and check that the calling stub grants `actions: write`, or the "
            f"dispatch is still refused after the install."
        )
    if cause == "refused":
        return (
            f"cause: refused — `{workflow}` is in `{repo}` (a contents read as "
            f"{credential} answered 200), so the dispatch itself was turned "
            f"down. The calling `agent-task.yml` or `agent-fix.yml` stub must "
            f"grant `actions: write`, and `GH_DISPATCH_TOKEN` must reach the "
            f"step."
        )
    return (
        f"cause: unknown — could not tell whether `{workflow}` is missing from "
        f"`{repo}` or the dispatch was refused (a contents read as {credential} "
        f"answered {status})."
    )


class TheRefusedDispatchNamesItsCause(unittest.TestCase):
    """After ANY failed dispatch, `handoff()` reads the workflow file through
    the contents API and the card says which of the two fixes applies."""

    def setUp(self):
        self.posted: list[str] = []
        self.calls: list[tuple[list[str], dict]] = []
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("GH_DISPATCH_TOKEN", None)

    def _run(self, *, dispatch_err="", dispatch_code=1, probe=None):
        def run(argv, **kw):
            self.calls.append((list(argv), kw))
            if argv[:3] == ["gh", "workflow", "run"]:
                return dispatch_code, "", dispatch_err
            if argv[:2] == ["gh", "api"]:
                if isinstance(probe, BaseException):
                    raise probe
                return probe
            return 0, "", ""
        return run

    def handoff(self, *, branch="", repo=REPO, **kw):
        return deliver_rescue.handoff(
            CARD, repo=repo, run_id=RUN_ID, artifact=ARTIFACT, status="400",
            mints=2, branch=branch, run=self._run(**kw),
            post=self.posted.append,
        )

    def probes(self) -> list[tuple[list[str], dict]]:
        return [(argv, kw) for argv, kw in self.calls if argv[:2] == ["gh", "api"]]

    def paragraph_after_the_refusal(self) -> str:
        self.assertEqual(len(self.posted), 1, self.posted)
        paragraphs = self.posted[0].split("\n\n")
        at = [i for i, p in enumerate(paragraphs) if "could NOT be dispatched" in p]
        self.assertEqual(len(at), 1, self.posted[0])
        self.assertLess(at[0] + 1, len(paragraphs), self.posted[0])
        return paragraphs[at[0] + 1]

    def test_every_dispatch_failure_by_every_probe_answer_on_both_shapes(self):
        """Two dispatch failures by four probe answers, on the build-run and
        the fix-run branch: sixteen cases."""
        cases = 0
        for branch in ("", FIX_BRANCH):
            for failure, err in DISPATCH_FAILURES.items():
                for answer, probe in PROBE_ANSWERS.items():
                    with self.subTest(branch=branch or "build", dispatch=failure,
                                      probe=answer):
                        self.posted.clear()
                        self.calls.clear()
                        outcome = self.handoff(branch=branch, dispatch_err=err,
                                               probe=probe)
                        cases += 1
                        cause = PROBE_CAUSES[answer]
                        self.assertFalse(outcome.dispatched)
                        self.assertEqual(outcome.cause, cause)
                        status = {"401": "401", "raise": "no answer"}.get(answer, "")
                        self.assertEqual(self.paragraph_after_the_refusal(),
                                         cause_sentence(cause, status=status))
                        # GitHub's own last line is still quoted, and the
                        # human recovery is still there.
                        self.assertIn(err, self.posted[0])
                        self.assertIn(f"gh run download {RUN_ID} --name {ARTIFACT}",
                                      self.posted[0])
                        self.assertIn("reconcile sweep re-checks", self.posted[0])
                        probes = self.probes()
                        self.assertEqual(len(probes), 1, self.calls)
                        self.assertEqual(
                            probes[0][0][-1],
                            f"repos/{REPO}/contents/.github/workflows/"
                            f"deliver-rescue.yml",
                        )
        self.assertEqual(cases, 16)

    def test_the_self_host_repo_probes_its_own_stub(self):
        repo = "dreadnought-foundry/bureau-pipeline"
        outcome = self.handoff(repo=repo, dispatch_err=DISPATCH_FAILURES["404"],
                               probe=PROBE_ANSWERS["404"])
        self.assertEqual(outcome.cause, "missing")
        self.assertEqual(
            self.probes()[0][0][-1],
            f"repos/{repo}/contents/.github/workflows/self-deliver-rescue.yml",
        )
        self.assertEqual(self.paragraph_after_the_refusal(),
                         cause_sentence("missing", workflow="self-deliver-rescue.yml",
                                        repo=repo))

    def test_the_probe_rides_the_dispatchs_own_token(self):
        """Never the Report step's ambient GH_TOKEN: that is the token minted
        at job start, dead at the hour, and a rescue happens on exactly the
        runs that outlived it."""
        os.environ["GH_DISPATCH_TOKEN"] = "job-token"
        os.environ["GH_TOKEN"] = "dead-start-token"
        outcome = self.handoff(dispatch_err=DISPATCH_FAILURES["403"],
                               probe=PROBE_ANSWERS["200"])
        self.assertEqual(outcome.cause, "refused")
        dispatch = [kw for argv, kw in self.calls if argv[:2] == ["gh", "workflow"]]
        (_, probe_kw), = self.probes()
        self.assertEqual(probe_kw.get("env"), dispatch[0].get("env"))
        self.assertEqual(probe_kw["env"]["GH_TOKEN"], "job-token")
        self.assertEqual(self.paragraph_after_the_refusal(),
                         cause_sentence("refused", credential=JOB_TOKEN))

    def test_without_the_job_token_the_probe_inherits_and_says_so(self):
        os.environ["GH_TOKEN"] = "app-token"
        outcome = self.handoff(dispatch_err=DISPATCH_FAILURES["403"],
                               probe=PROBE_ANSWERS["401"])
        self.assertEqual(outcome.cause, "unknown")
        (_, probe_kw), = self.probes()
        self.assertIsNone(probe_kw.get("env"))
        self.assertEqual(self.paragraph_after_the_refusal(),
                         cause_sentence("unknown", credential=APP_TOKEN,
                                        status="401"))

    def test_a_successful_dispatch_makes_no_probe(self):
        outcome = self.handoff(dispatch_code=0, probe=PROBE_ANSWERS["404"])
        self.assertTrue(outcome.dispatched)
        self.assertEqual(outcome.cause, "")
        self.assertEqual(self.probes(), [])
        self.assertNotIn("cause:", self.posted[0])

    def test_a_probe_that_raises_or_answers_garbage_still_posts(self):
        for probe in (RuntimeError("boom"), (0, "<html>not an answer</html>", ""),
                      None, (0, "", "")):
            with self.subTest(probe=probe):
                self.posted.clear()
                self.calls.clear()
                outcome = self.handoff(dispatch_err=DISPATCH_FAILURES["403"],
                                       probe=probe)
                self.assertEqual(outcome.cause, "unknown")
                self.assertEqual(len(self.posted), 1)
                self.assertEqual(self.paragraph_after_the_refusal(),
                                 cause_sentence("unknown", status="no answer"))

    def test_the_handoff_keeps_its_three_field_construction(self):
        handoff = deliver_rescue.Handoff(dispatched=True, workflow="w", detail="")
        self.assertEqual(handoff.cause, "")


# --------------------------------------------------------------------------
# 3. THE DELIVERY — a new job's own token turns the artifact into a PR
# --------------------------------------------------------------------------
class TheDelivery(unittest.TestCase):
    """`deliver_rescue.deliver()` is what the follow-up run executes: it takes
    the downloaded patch and produces a branch and a pull request. Driven
    through the same injected `run` seam push_rescue.py uses."""

    def setUp(self):
        self.calls: list[list[str]] = []
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = os.path.join(self.tmp.name, ARTIFACT)
        with open(self.patch, "w", encoding="utf-8") as fh:
            fh.write("From 0000 Mon Sep 17 00:00:00 2001\nSubject: [PATCH] work\n")
        self.addCleanup(self.tmp.cleanup)

    def _run(self, failing=(), pr_json="[]"):
        def run(argv, **kw):
            self.calls.append(list(argv))
            if _subcommand(argv) in failing:
                return 1, "", f"refused: {_subcommand(argv)}"
            if "pr" in argv and "list" in argv:
                return 0, pr_json, ""
            if "pr" in argv and "create" in argv:
                return 0, "https://github.com/o/r/pull/42\n", ""
            return 0, "", ""
        return run

    def deliver(self, **kw):
        return deliver_rescue.deliver(
            CARD, repo=REPO, run_id=RUN_ID, patch_dir=self.tmp.name,
            base="main", token="fresh-token", card_url="https://linear/DRE-3165",
            run=kw.pop("run", None) or self._run(**kw), post=lambda body: None,
        )

    def test_it_finds_the_downloaded_patch(self):
        self.assertEqual(deliver_rescue.patch_file(self.tmp.name), self.patch)

    def test_no_patch_is_not_a_crash(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(deliver_rescue.patch_file(empty), "")

    def test_the_branch_is_this_cards_own_and_says_it_was_rescued(self):
        branch = deliver_rescue.delivery_branch(CARD)
        self.assertTrue(branch.startswith(f"agent/{CARD}-"))
        self.assertIn("rescued", branch)

    def test_it_applies_the_patch_and_opens_the_pull_request(self):
        outcome = self.deliver()
        self.assertTrue(outcome.pushed, outcome.error)
        self.assertTrue(outcome.pr_opened, outcome.error)
        self.assertEqual(outcome.pr_url, "https://github.com/o/r/pull/42")
        self.assertTrue(any("am" in c for c in self.calls), self.calls)
        self.assertTrue(any("push" in c for c in self.calls), self.calls)

    def test_it_branches_off_the_base_and_never_off_the_runners_head(self):
        self.deliver()
        checkout = [c for c in self.calls if "checkout" in c or "switch" in c]
        self.assertTrue(checkout, self.calls)
        self.assertTrue(
            any("origin/main" in " ".join(c) for c in checkout),
            f"the delivery branch must start at origin/main: {checkout}",
        )

    def test_a_card_that_already_has_a_pull_request_is_left_alone(self):
        """Idempotent: the sweep may dispatch this twice, and a second PR for
        one card is worse than the bug it fixes (push_rescue.py's rule)."""
        outcome = self.deliver(pr_json=json.dumps(
            [{"isCrossRepository": False, "url": "https://github.com/o/r/pull/7"}]))
        self.assertFalse(outcome.pr_opened)
        self.assertNotIn("create", [c[1] for c in self.calls if len(c) > 1])

    def test_a_plain_diff_is_applied_when_git_am_refuses_it(self):
        """`write_patch` falls back to `git diff` for a shallow clone, so the
        delivery must too — otherwise the fallback preserves work nothing can
        replay."""
        outcome = self.deliver(failing=("am",))
        self.assertTrue(outcome.pushed, outcome.error)
        self.assertTrue(any("apply" in c for c in self.calls), self.calls)

    def test_a_patch_that_cannot_be_applied_is_reported_not_swallowed(self):
        outcome = self.deliver(failing=("am", "apply"))
        self.assertFalse(outcome.pushed)
        self.assertTrue(outcome.error)

    def test_the_needle_refuses_the_subcommand_and_never_a_path(self):
        """DRE-3490: `failing=("am",)` names the command `git am`, so it must
        refuse that and nothing else. It used to be looked for anywhere in the
        joined argv, where a patch path, a branch name or a temp directory
        could answer for it."""
        run = self._run(failing=("am",))
        self.assertEqual(run(["git", "-C", ".", "am", "-3", "p.patch"])[0], 1)
        self.assertEqual(
            run(["git", "-C", "/tmp/spamdir", "apply", "--3way",
                 "/tmp/spamdir/rescue-DRE-3165.patch"])[0], 0)
        self.assertEqual(
            run(["git", "-C", ".", "push", "origin",
                 "agent/DRE-am:refs/heads/agent/DRE-am"])[0], 0)

    def test_two_needles_still_refuse_both_commands(self):
        """The other caller in this file, pinned: narrowing the match must not
        narrow it past what `failing=("am", "apply")` already means."""
        run = self._run(failing=("am", "apply"))
        self.assertEqual(run(["git", "-C", ".", "am", "-3", "p.patch"])[0], 1)
        self.assertEqual(run(["git", "-C", ".", "apply", "--3way", "p.patch"])[0], 1)

    def test_a_patch_directory_named_for_the_needle_still_falls_back(self):
        """The failure this card fixes, pinned to a directory name rather than
        to whatever `tempfile` happened to pick: with `TMPDIR=/tmp/spamdir`
        this scenario refused `git apply` as well as `git am` and the delivery
        reported that neither could replay the patch."""
        with tempfile.TemporaryDirectory(prefix="rescue-am-") as td:
            self.assertIn("am", os.path.basename(td))
            with open(os.path.join(td, ARTIFACT), "w", encoding="utf-8") as fh:
                fh.write("From 0000 Mon Sep 17 00:00:00 2001\nSubject: [PATCH] work\n")
            outcome = deliver_rescue.deliver(
                CARD, repo=REPO, run_id=RUN_ID, patch_dir=td, base="main",
                token="fresh-token", card_url="https://linear/DRE-3165",
                run=self._run(failing=("am",)), post=lambda body: None,
            )
        self.assertTrue(outcome.pushed, outcome.error)
        self.assertTrue(any("apply" in c for c in self.calls), self.calls)

    def test_the_card_is_told_the_delivery_landed(self):
        posted: list[str] = []
        deliver_rescue.deliver(
            CARD, repo=REPO, run_id=RUN_ID, patch_dir=self.tmp.name,
            base="main", token="fresh-token", card_url="",
            run=self._run(), post=posted.append,
        )
        self.assertEqual(len(posted), 1, posted)
        self.assertIn(deliver_rescue.DELIVERED_TAG, posted[0])
        self.assertIn(RUN_ID, posted[0])

    def test_the_pull_request_body_says_who_opened_it_and_from_what(self):
        self.deliver()
        create = [c for c in self.calls if "create" in c][0]
        body = create[create.index("--body") + 1]
        self.assertIn(RUN_ID, body)
        self.assertIn(ARTIFACT, body)
        self.assertIn("not by the agent", body)
        # It knows a patch applied, and nothing more. The critic reads this.
        self.assertNotIn("the card is finished", body.lower())
        self.assertIn("asserts the card is complete", body)


# --------------------------------------------------------------------------
# 4. THE WIRING — the run's LAST step is where this happens
# --------------------------------------------------------------------------
class TheReportStepWiring(unittest.TestCase):
    def test_the_delivery_branch_exists(self):
        self.assertIn("deliver_rescue.py", report_code())

    def test_it_is_reached_before_the_unreadable_pr_state_branch(self):
        """The incident's own ordering bug: `PR_STATE=UNREADABLE` answered
        first and said "NOT being recorded as a dead agent", so nothing told
        anyone the rescue had failed."""
        code = report_code()
        self.assertLess(
            code.index("deliver_rescue.py"),
            code.index('"$PR_STATE" = "UNREADABLE"'),
            "a failed delivery must be answered before the failed PR read",
        )

    def test_the_step_is_handed_the_rescues_own_outputs(self):
        step = _step(AGENT_TASK, "Report result to Linear", "execute")
        env = step["env"]
        self.assertEqual(env["RESCUE_PUSHED"], "${{ steps.rescue.outputs.pushed }}")
        self.assertEqual(
            env["RESCUE_PUSH_STATUS"], "${{ steps.rescue.outputs.push_status }}"
        )
        self.assertIn("RESCUE_ARTIFACT", env)
        self.assertEqual(env["RESCUE_ERROR"], "${{ steps.rescue.outputs.error }}")

    def test_the_rescue_exports_the_refusal_it_read(self):
        """AC 1: the git stderr lived only in the run's log, which is where the
        cause of this incident's 400 still is. It leaves the step now."""
        self.assertIn("error=", "\n".join(
            push_rescue.output_lines(push_rescue.Outcome())))

    def test_a_failed_push_says_how_many_auth_headers_git_is_sending(self):
        """AC 1's diagnostic. A 400 has three candidate causes and the DRE-3165
        log distinguished none: a rejected credential, a branch protection, or
        MORE THAN ONE `AUTHORIZATION` header — which GitHub answers as a
        malformed request. `repoint_git_credential` can only unset the LOCAL
        scope, so the count and the origins are what tell them apart."""
        logged: list[str] = []

        def run(argv, **kw):
            joined = " ".join(argv)
            if "--show-origin" in argv:
                return 0, ("file:/home/runner/.gitconfig\tAUTHORIZATION: basic aaa\n"
                           "file:.git/config\tAUTHORIZATION: basic bbb\n"), ""
            if "push" in argv:
                return 1, "", "fatal: The requested URL returned error: 400"
            if "ls-remote" in argv:
                return 0, "deadbeef\trefs/heads/agent/DRE-3165-x\n", ""
            if "for-each-ref" in argv:
                return 0, "agent/DRE-3165-x\n", ""
            if "rev-parse" in argv:
                return 0, "cafe1234\n", ""
            if "rev-list" in argv:
                return 0, "4\n", ""
            if "format-patch" in argv:
                return 0, "patch\n", ""
            return 0, "", ""

        with tempfile.TemporaryDirectory() as td:
            out = push_rescue.rescue(
                CARD, REPO, "fresh-1", retry_token="fresh-2",
                patch_path=os.path.join(td, ARTIFACT), base="main",
                run=run, log=logged.append, stop_notes=(),
            )
        self.assertFalse(out.pushed)
        self.assertEqual(out.push_status, "400")
        joined = "\n".join(logged)
        self.assertIn("2 auth header(s)", joined)
        self.assertIn("/home/runner/.gitconfig", joined)
        # Origins, never values: the values are credentials.
        self.assertNotIn("basic aaa", joined)

    def test_the_exported_refusal_is_one_line(self):
        """`$GITHUB_OUTPUT` is key=value per line: a multi-line stderr would
        corrupt every output after it."""
        out = push_rescue.Outcome()
        out.error = "fatal: could not read\nsecond line\nthird"
        lines = push_rescue.output_lines(out)
        self.assertEqual(len([l for l in lines if l.startswith("error=")]), 1)
        for line in lines:
            self.assertNotIn("\n", line)
        self.assertIn("second line", [l for l in lines if l.startswith("error=")][0])


class TheDeliveryWorkflow(unittest.TestCase):
    def test_the_reusable_workflow_exists_and_is_dispatchable(self):
        doc = yaml.safe_load(step_shell.workflow_source(DELIVER))
        self.assertIn("workflow_call", _on(doc))
        stub = yaml.safe_load(step_shell.workflow_source(DELIVER_STUB))
        self.assertIn("workflow_dispatch", _on(stub))

    def test_it_takes_the_run_the_artifact_and_the_card(self):
        for doc, trigger in (
            (yaml.safe_load(step_shell.workflow_source(DELIVER)), "workflow_call"),
            (yaml.safe_load(step_shell.workflow_source(DELIVER_STUB)), "workflow_dispatch"),
        ):
            inputs = (_on(doc)[trigger] or {}).get("inputs") or {}
            for name in ("run_id", "card", "artifact"):
                self.assertIn(name, inputs, f"{trigger} must take {name}")

    def test_it_downloads_the_artifact_with_its_own_freshly_minted_token(self):
        src = step_shell.workflow_source(DELIVER)
        self.assertIn("gh run download", src)
        self.assertIn("create-github-app-token", src)
        self.assertIn("deliver_rescue.py", src)

    def test_the_download_never_spends_the_dead_runs_credential(self):
        """The whole point of the follow-up: a NEW job's own token. Nothing in
        it may read a credential minted by the run that failed."""
        self.assertNotIn("steps.worker.outputs.token", step_shell.workflow_source(DELIVER))

    def test_the_stub_calls_the_reusable_at_the_qualified_main_ref(self):
        job = next(iter(yaml.safe_load(step_shell.workflow_source(DELIVER_STUB))["jobs"].values()))
        self.assertEqual(
            job.get("uses"),
            "dreadnought-foundry/bureau-pipeline/.github/workflows/"
            "deliver-rescue.yml@main",
        )
        self.assertEqual(job.get("secrets"), "inherit")

    def test_the_artifact_download_does_not_ride_the_app_token(self):
        """Vendor-boundaries Q2 (DRE-1254): `gh run download` reads the Actions
        API, and the App token carries no Actions permission at all. Only the
        workflow's own GITHUB_TOKEN can, and only the stub can grant it."""
        step = _step(DELIVER, "Download the rescued patch", "deliver")
        self.assertEqual(step["env"]["GH_TOKEN"], "${{ github.token }}")
        self.assertEqual(
            (yaml.safe_load(step_shell.workflow_source(DELIVER_STUB)).get("permissions") or {})
            .get("actions"), "read",
        )

    def test_the_writes_still_ride_the_bot_identity(self):
        """Author ≠ merger is enforced by identity: the branch and the pull
        request must carry the App's, not `github-actions`."""
        step = _step(DELIVER, "Apply the patch and open the pull request", "deliver")
        self.assertEqual(step["env"]["GH_TOKEN"], "${{ steps.mint.outputs.token }}")
        self.assertEqual(step["env"]["PUSH_TOKEN"], "${{ steps.mint.outputs.token }}")

    def test_the_dispatch_rides_the_token_that_may_make_it(self):
        """The same DRE-1254 boundary at the other end: a workflow_dispatch
        needs `actions: write`, which the App token does not have and the
        calling stub does grant."""
        env = _step(AGENT_TASK, "Report result to Linear", "execute")["env"]
        self.assertEqual(env["GH_DISPATCH_TOKEN"], "${{ github.token }}")
        stub = yaml.safe_load(step_shell.workflow_source(WORKFLOWS / "self-agent-task.yml"))
        self.assertEqual((stub.get("permissions") or {}).get("actions"), "write")

    def test_the_module_swaps_that_token_in_for_the_dispatch(self):
        os.environ["GH_DISPATCH_TOKEN"] = "dispatch-token"
        try:
            env = deliver_rescue.dispatch_env()
        finally:
            del os.environ["GH_DISPATCH_TOKEN"]
        self.assertEqual(env["GH_TOKEN"], "dispatch-token")

    def test_no_dispatch_token_inherits_rather_than_inventing_one(self):
        os.environ.pop("GH_DISPATCH_TOKEN", None)
        self.assertIsNone(deliver_rescue.dispatch_env())

    def test_the_medic_watches_it(self):
        """DRE-2036: a runnable workflow nobody watches fails silently."""
        name = yaml.safe_load(step_shell.workflow_source(DELIVER_STUB))["name"]
        watched = (_on(yaml.safe_load(step_shell.workflow_source(MEDIC_STUB)))
                   ["workflow_run"]["workflows"])
        self.assertIn(name, watched)

    def test_the_pipeline_ref_is_threaded(self):
        """DRE-2026: a stub pinned to @vN must not run scripts from @main."""
        self.assertEqual(
            subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "check_pipeline_ref.py")],
                capture_output=True, text=True, cwd=ROOT,
            ).returncode, 0,
        )


class TheFleetFacingInstructions(unittest.TestCase):
    """This repo's own stubs are only the canary. Every OTHER product repo
    builds its stubs from the templates in README.md, so a permission the code
    requires but the template omits breaks the fix everywhere except here — and
    silently, because nobody was told to change anything. The templates are
    therefore held to the same permissions their `self-` counterparts carry."""

    def permissions(self, doc: dict) -> dict:
        return doc.get("permissions") or {}

    def test_the_agent_task_template_grants_the_dispatch_its_permission(self):
        """`actions: write` is what lets the Report step dispatch the delivery.
        Without it the fleet gets the 403 degrade path and nothing else."""
        self.assertEqual(
            self.permissions(readme_stub("agent-task.yml")).get("actions"),
            "write",
        )

    def test_the_deliver_rescue_template_can_read_the_actions_api(self):
        """`gh run download` is an Actions API read (DRE-1254), and a reusable
        workflow's `github.token` scope comes entirely from the calling stub."""
        self.assertEqual(
            self.permissions(readme_stub("deliver-rescue.yml")).get("actions"),
            "read",
        )

    def test_the_templates_match_this_repos_own_stubs(self):
        """The canary and the instructions are one artifact in two places. If
        they can drift, the tested one stays right while the shipped one rots."""
        for stub, marker in (
            (TASK_STUB, "agent-task.yml"),
            (DELIVER_STUB, "deliver-rescue.yml"),
            # DRE-4353: the agent-fix block is a bare `permissions:` map rather
            # than a whole stub, and being unpinned is precisely how it came to
            # understate this repo's own by a key.
            (FIX_STUB, "agent-fix.yml"),
        ):
            mine = self.permissions(yaml.safe_load(step_shell.workflow_source(stub)))
            theirs = self.permissions(readme_stub(marker))
            self.assertEqual(
                mine, theirs,
                f"{stub.name} and the README's {marker} template disagree",
            )

    def test_the_calling_templates_grant_the_read_the_probe_makes(self):
        """DRE-7476: after a refused dispatch, `handoff()` reads the workflow
        file through the contents API under the job's own token, whose scope
        is what the calling stub grants."""
        for marker in ("agent-task.yml", "agent-fix.yml"):
            with self.subTest(template=marker):
                self.assertEqual(
                    self.permissions(readme_stub(marker)).get("contents"), "write")

    def test_the_deliver_rescue_sample_is_the_scaffolds_stub(self):
        """DRE-7476: the sample rides `@stable` like every other fleet stub
        (DRE-2553) and maps the three secrets the reusable declares by name —
        the same shape as the file the operator copies. This repo's own
        `self-deliver-rescue.yml` stays the `@main` canary."""
        job = readme_stub("deliver-rescue.yml")["jobs"]["call"]
        self.assertEqual(
            job.get("uses"),
            "dreadnought-foundry/bureau-pipeline/.github/workflows/"
            "deliver-rescue.yml@stable",
        )
        self.assertEqual(job["with"].get("pipeline_ref"), "stable")
        self.assertEqual(job.get("secrets"), {
            "LINEAR_API_KEY": "${{ secrets.LINEAR_API_KEY }}",
            "BUREAU_APP_ID": "${{ secrets.BUREAU_APP_ID }}",
            "BUREAU_APP_PRIVATE_KEY": "${{ secrets.BUREAU_APP_PRIVATE_KEY }}",
        })


# --------------------------------------------------------------------------
# 5. THE SCENARIO — the real Report step, executed
# --------------------------------------------------------------------------
# The run's own execution record: 93 minutes, green, no error. The delivery is
# the only thing that failed, which is what makes the incident's "NOT being
# recorded as a dead agent" comment so nearly right.
FINISHED_BUT_UNPUSHED = {
    "type": "result", "subtype": "success", "is_error": False,
    "num_turns": 96, "total_cost_usd": 21.7, "duration_ms": 5_580_000,
    "result": "5/5 green, four commits, and the push was refused.",
}

GH_STUB = '''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["GH_STUB_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
sys.exit(int(os.environ.get("GH_STUB_EXIT", "0")))
'''


def run_report(td, **kw):
    """Drive the REAL 'Report result to Linear' block for a run whose rescue
    could not push. Extends the DRE-2931 harness rather than copying it."""
    # The same `bin` the harness's own git stub lives in, so it is already the
    # first thing on the step's PATH.
    binary = report_harness._git_stub(td)
    gh_log = os.path.join(td, "gh.jsonl")
    report_harness._executable(os.path.join(binary, "gh"), GH_STUB)
    # The artifact the step names must EXIST — `write_patch` can fail, and a
    # run that could not write one has nothing to hand to a delivery job.
    patch = os.path.join(td, "rescue.patch")
    if kw.get("patch", True):
        with open(patch, "w", encoding="utf-8") as fh:
            fh.write("From 0000\nSubject: [PATCH] the work\n")
    proc, journal = report_harness.run_report(
        td,
        # The DRE-3165 run's own shape: it finished cleanly after 93 minutes,
        # so `is_error` is false and it plainly STARTED (DRE-2931) — the failure
        # is entirely in the delivery.
        execution=FINISHED_BUT_UNPUSHED,
        claude_outcome="success",
        local_work="true",
        env_extra=dict(
            RESCUE_PUSH_STATUS=kw.get("status", "400"),
            RESCUE_PUSHED="false",
            RESCUE_ARTIFACT=ARTIFACT,
            RESCUE_PATCH=patch,
            RESCUE_ERROR=kw.get("stderr", ""),
            GH_STUB_LOG=gh_log,
            GH_STUB_EXIT=str(kw.get("gh_exit", 0)),
        ),
        card_pr_exit=kw.get("card_pr_exit", 3),
    )
    dispatches = [
        json.loads(line) for line in
        (open(gh_log, encoding="utf-8").read().splitlines()
         if os.path.exists(gh_log) else [])
    ]
    return proc, journal, dispatches


class FailedDeliveryScenario(unittest.TestCase):
    """The DRE-3165 run itself: work on the runner, both mints refused with
    400, and GitHub unable to answer whether a PR exists."""

    def report(self, **kw):
        with tempfile.TemporaryDirectory() as td:
            return run_report(td, **kw)

    def test_the_step_succeeds(self):
        proc, _, _ = self.report()
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_the_card_carries_the_rescue_push_failed_line(self):
        _, journal, _ = self.report()
        bodies = report_harness.comments(journal)
        self.assertTrue(
            any(deliver_rescue.FAILED_TAG in b for b in bodies), bodies
        )
        line = [b for b in bodies if deliver_rescue.FAILED_TAG in b][0]
        self.assertIn(ARTIFACT, line)

    def test_the_line_names_the_artifact_and_this_run(self):
        _, journal, _ = self.report()
        line = [b for b in report_harness.comments(journal)
                if deliver_rescue.FAILED_TAG in b][0]
        self.assertIn(ARTIFACT, line)
        # The harness runs as run 33468806067 (test_platform_fault_scenario).
        self.assertIn("33468806067", line)

    def test_the_delivery_is_dispatched_in_the_same_run(self):
        _, _, dispatches = self.report()
        runs = [d for d in dispatches if d[:2] == ["workflow", "run"]]
        self.assertEqual(len(runs), 1, dispatches)
        self.assertIn("run_id=33468806067", " ".join(runs[0]))

    def test_the_dead_pr_read_no_longer_has_the_last_word(self):
        """The exact comment the card carried while the work sat in an
        artifact nobody was told about."""
        _, journal, _ = self.report()
        for body in report_harness.comments(journal):
            self.assertNotIn("NOT being recorded as a dead agent", body)

    def test_the_card_is_not_requeued_while_the_delivery_is_in_flight(self):
        """A requeue rebuilds from nothing — 90 minutes and the run's cost
        again — for work that is sitting in the artifact."""
        _, journal, _ = self.report()
        self.assertEqual(report_harness.ops(journal, "state"), [])

    def test_no_artifact_means_no_claim_and_the_dre_3043_remedy_stands(self):
        """`write_patch` can fail, and then push_rescue says plainly that the
        runner's disk is the only copy. Naming an artifact that does not exist
        would send a reader — and a delivery job — after nothing, so this branch
        stands aside and the credential-expiry requeue takes the card."""
        _, journal, dispatches = self.report(patch=False)
        bodies = report_harness.comments(journal)
        for body in bodies:
            self.assertNotIn(deliver_rescue.FAILED_TAG, body)
        self.assertEqual(dispatches, [])
        self.assertIn("credential", bodies[0].lower())
        self.assertEqual(
            # The queue lane, where the sweep requeues a dead run (DRE-7111).
            [e["args"][1] for e in report_harness.ops(journal, "state")],
            [lane_contract.QUEUE_LANE]
        )

    def test_a_run_that_pushed_its_own_work_says_nothing_of_the_kind(self):
        """The control: this whole branch must be invisible to every ordinary
        run, which is all of them."""
        with tempfile.TemporaryDirectory() as td:
            _, journal = report_harness.run_report(
                td, execution=FINISHED_BUT_UNPUSHED, claude_outcome="success")
        for body in report_harness.comments(journal):
            self.assertNotIn(deliver_rescue.FAILED_TAG, body)


if __name__ == "__main__":
    unittest.main()
