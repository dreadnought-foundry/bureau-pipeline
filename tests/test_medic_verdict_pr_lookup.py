"""The medic's verdict step finds the card's open pull request by its head
branch first, and never reads an empty lookup on a pull-request run as "no
open pull request" (DRE-7925).

On 2026-10-24 the medic asked the CEO about two portico cards in Green Light
although each had an open pull request when it decided:

  * DRE-7910, medic run 40148899969 — PR #1044 on
    `agent/DRE-7910-fake-time-poll`, open and not a draft;
  * DRE-7847, medic runs 40131553026 and 40136114230 — PR #1040 on
    `agent/DRE-7847-people-invite-lock`, open and not a draft.

Both were classed `bad-code`, whose step is `fix-path` unless the card has no
open pull request. `Read the diagnosis verdict` asked `card_pr.py find` with
the card alone, so the lookup was the search index's `head:agent/DRE-N`, and
the search came back empty. `find` exited 0 printing nothing, and the step
read that as "no open pull request" and fell back to `ask-person`.

The fix, in that one step: it passes the run's head branch, so `find` asks
for the exact `--head` first; it prints what `find` printed; and on a
`pull_request` run on an `agent/*` head, an empty answer warns and is not
taken as "no open pull request" — a pull-request run always has a pull
request. `find` drops a pull request closed without merging, so before that
inference the step asks the exact head for one: a closed pull request, or a
read that fails, still means no open pull request.

A lookup that FAILS on an agent branch is not "no open pull request"
either (DRE-8004). On 2026-10-25, medic run 40212007014 moved DRE-2657 to
Green Light while its PR #4175 on `agent/DRE-2657-harness-credential-rotation`
was open: the lookup ran on the workflow's own `GITHUB_TOKEN`, which the
product repo's medic stub grants no `pull-requests` read, so `gh pr list
--head` failed with "Resource not accessible by integration", `find` exited
3, and the step decided as if there were no pull request. The step's
pull-request reads now run on an App token the job mints — since DRE-11450
the read pool's (`steps.reader`), which falls back to the bot's own pair — and
on an `agent/*` or `repair/*` head a failed `find`, or a failed closed read,
passes `--has-open-pr`. Any other head keeps the fallback.

The step's script runs here as the job runs it, with `card_pr.py` and
`medic_next_step.py` the real scripts and `gh` a stub that answers the exact
head lookup and the search separately, as GitHub did that day.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MEDIC = os.path.join(ROOT, ".github", "workflows", "medic.yml")
VERDICT = ".bureau-pipeline/medic-verdict.txt"
REPORT = ".bureau-pipeline/medic-report.md"
PORTICO = "dreadnought-foundry/portico"
BOT_TOKEN = "bot-token"
READER_TOKEN = "reader-token"


def _step() -> dict:
    with open(MEDIC, encoding="utf-8") as f:
        steps = yaml.safe_load(f)["jobs"]["diagnose"]["steps"]
    return next(s for s in steps if s.get("id") == "verdict")


def _pr(number: int, head: str, state: str = "OPEN") -> dict:
    return {"number": number, "url": f"https://github.com/{PORTICO}/pull/{number}",
            "isCrossRepository": False, "headRefName": head, "state": state}


STUB_LOG = """
import json, os, sys
with open(os.environ["CALLS"], "a", encoding="utf-8") as f:
    f.write(json.dumps([NAME, *sys.argv[1:]]) + "\\n")
"""

# `gh pr list`: the exact `--head` lookup and the `--search` lookup answer
# from separate fakes, because that day they gave different answers. The
# step's own closed-pull-request read on the head can fail on its own.
# Every call also records the GH_TOKEN it ran with, and the exact head lookup
# itself can fail the way run 40212007014's did, with GitHub's words on stderr.
STUB_GH = "#!/usr/bin/env python3" + STUB_LOG.replace("NAME", '"gh"') + """
with open(os.environ["TOKENS"], "a", encoding="utf-8") as f:
    f.write(os.environ.get("GH_TOKEN", "") + "\\n")
argv = sys.argv[1:]
if argv[:2] != ["pr", "list"]:
    sys.exit(2)
if "--head" in argv:
    if "closed" in argv and os.environ.get("FAKE_CLOSED_RC", "0") != "0":
        sys.exit(int(os.environ["FAKE_CLOSED_RC"]))
    if "all" in argv and os.environ.get("FAKE_HEAD_RC", "0") != "0":
        sys.stderr.write(os.environ.get("FAKE_HEAD_STDERR", "") + "\\n")
        sys.exit(int(os.environ["FAKE_HEAD_RC"]))
    print(os.environ.get("FAKE_HEAD_JSON", "[]"))
elif "--search" in argv:
    print(os.environ.get("FAKE_SEARCH_JSON", "[]"))
else:
    sys.exit(2)
sys.exit(int(os.environ.get("FAKE_GH_RC", "0")))
"""

# The real script, run from its own place so it finds its own config.
STUB_REAL = "#!/usr/bin/env python3" + STUB_LOG.replace("NAME", "os.path.basename(__file__)") + """
import subprocess
real = os.path.join(os.environ["REAL_SCRIPTS"], os.path.basename(__file__))
sys.exit(subprocess.call([sys.executable, real, *sys.argv[1:]]))
"""

STUB_LINEAR_OPS = "#!/usr/bin/env python3" + STUB_LOG.replace("NAME", '"linear_ops.py"') + """
sys.stdout.write("[]")
"""


class Run:
    def __init__(self, proc, outputs, calls, tokens=()):
        self.proc, self.outputs, self.calls = proc, outputs, calls
        self.tokens = list(tokens)
        self.log = proc.stdout

    @property
    def decide(self) -> list:
        return next(c for c in self.calls
                    if c[0] == "medic_next_step.py" and c[1:2] == ["decide"])

    @property
    def gh(self) -> list:
        return [c for c in self.calls if c[0] == "gh"]


def _run_verdict(*, target, head_branch, event="pull_request", verdict="bad-code",
                 head_prs=(), search_prs=(), gh_rc=0, closed_rc=0, repo=PORTICO,
                 attempt="1", retry="true", head_rc=0, head_stderr="") -> Run:
    step = _step()
    values = {
        "steps.claude.outcome": "success",
        "steps.target.outputs.kind": "card",
        "steps.target.outputs.target": target,
        "github.event.workflow_run.run_attempt": attempt,
        "github.event.workflow_run.head_branch": head_branch,
        "github.event.workflow_run.event": event,
        "needs.classify.outputs.retry": retry,
        "github.token": "test-token",
        "steps.app.outputs.token": BOT_TOKEN,
        "steps.reader.outputs.token": READER_TOKEN,
        "github.repository": repo,
        "secrets.LINEAR_API_KEY": "test-linear-key",
    }

    def render(text):
        def sub(m):
            # `a || b` as Actions reads it: the first operand that is not
            # empty — every operand still has to be one this test fakes.
            parts = [p.strip() for p in m.group(1).split("||")]
            for key in parts:
                if key not in values:
                    raise AssertionError(f"the step reads {key!r}, which this test does not fake")
            return next((values[k] for k in parts if values[k]), "")
        return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", sub, text)

    env = {k: render(str(v)) for k, v in (step.get("env") or {}).items()}
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        scripts, bin_ = td / ".bureau-pipeline" / "scripts", td / "bin"
        scripts.mkdir(parents=True)
        bin_.mkdir()
        for name, body in (("card_pr.py", STUB_REAL), ("medic_next_step.py", STUB_REAL),
                           ("linear_ops.py", STUB_LINEAR_OPS)):
            (scripts / name).write_text(body, encoding="utf-8")
            os.chmod(scripts / name, 0o755)
        (bin_ / "gh").write_text(STUB_GH, encoding="utf-8")
        os.chmod(bin_ / "gh", 0o755)
        (td / VERDICT).write_text(verdict, encoding="utf-8")
        (td / REPORT).write_text("The tests fail on the branch.\n", encoding="utf-8")
        calls, output, tokens = td / "calls.log", td / "output", td / "tokens.log"
        for p in (calls, output, tokens):
            p.touch()
        proc = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", step["run"]],
            cwd=td, capture_output=True, text=True, check=False,
            env={**os.environ, **env,
                 "FAKE_HEAD_JSON": json.dumps(list(head_prs)),
                 "FAKE_SEARCH_JSON": json.dumps(list(search_prs)),
                 "FAKE_GH_RC": str(gh_rc),
                 "FAKE_CLOSED_RC": str(closed_rc),
                 "FAKE_HEAD_RC": str(head_rc),
                 "FAKE_HEAD_STDERR": head_stderr,
                 "TOKENS": str(tokens),
                 "PATH": f"{bin_}:{os.path.dirname(sys.executable)}:{os.environ['PATH']}",
                 "PYTHONIOENCODING": "utf-8",
                 "REAL_SCRIPTS": os.path.join(ROOT, "scripts"),
                 "CALLS": str(calls), "GITHUB_OUTPUT": str(output),
                 "RUNNER_TEMP": str(td)})
        if proc.returncode != 0:
            raise AssertionError(f"the verdict step exited {proc.returncode}:\n"
                                 f"{proc.stdout}\n{proc.stderr}")
        outputs = dict(ln.split("=", 1)
                       for ln in output.read_text(encoding="utf-8").splitlines() if "=" in ln)
        parsed = [json.loads(ln) for ln in calls.read_text(encoding="utf-8").splitlines() if ln]
        return Run(proc, outputs, parsed,
                   tokens.read_text(encoding="utf-8").splitlines())


# ── 1. the two real cases, replayed ─────────────────────────────────────────
REPLAYS = (
    ("DRE-7910", "agent/DRE-7910-fake-time-poll", 1044),
    ("DRE-7847", "agent/DRE-7847-people-invite-lock", 1040),
)


class TheReplayTest(unittest.TestCase):
    """The search answers nothing; the exact head lookup answers the PR."""

    def _replay(self, card, head, number):
        return _run_verdict(target=card, head_branch=head,
                            head_prs=[_pr(number, head)], search_prs=[])

    def test_each_open_pull_request_decides_fix_path(self):
        for card, head, number in REPLAYS:
            with self.subTest(card=card):
                run = self._replay(card, head, number)
                self.assertEqual("bad-code", run.outputs["class"])
                self.assertEqual("fix-path", run.outputs["step"], run.log)
                self.assertIn("--has-open-pr", run.decide)

    def test_the_exact_head_lookup_is_what_finds_it(self):
        for card, head, number in REPLAYS:
            with self.subTest(card=card):
                run = self._replay(card, head, number)
                heads = [c for c in run.gh if "--head" in c]
                self.assertEqual(1, len(heads), run.gh)
                self.assertEqual(head, heads[0][heads[0].index("--head") + 1])
                self.assertIn(PORTICO, heads[0])
                # found on the exact lookup, so nothing is warned
                self.assertNotIn("::warning", run.log)

    def test_finds_raw_output_is_in_the_log(self):
        for card, head, number in REPLAYS:
            with self.subTest(card=card):
                run = self._replay(card, head, number)
                self.assertIn(f"OPEN\thttps://github.com/{PORTICO}/pull/{number}", run.log)


# ── 2. an empty lookup on a pull-request run is not "no open PR" ────────────
class TheEmptyLookupOnAPullRequestRunTest(unittest.TestCase):
    HEAD = "agent/DRE-7910-fake-time-poll"

    def _empty(self, **kw):
        kw.setdefault("target", "DRE-7910")
        kw.setdefault("head_branch", self.HEAD)
        return _run_verdict(head_prs=[], search_prs=[], **kw)

    def test_it_is_never_decided_as_no_open_pr(self):
        run = self._empty()
        self.assertIn("--has-open-pr", run.decide)
        self.assertEqual("fix-path", run.outputs["step"])
        self.assertNotIn("falls back", run.log)

    def test_it_does_not_ask_a_person_on_that_ground(self):
        run = self._empty()
        self.assertNotEqual("ask-person", run.outputs["step"])

    def test_it_warns_naming_the_card_and_the_branch(self):
        run = self._empty()
        warnings = [ln for ln in run.log.splitlines() if ln.startswith("::warning")]
        self.assertEqual(1, len(warnings), run.log)
        self.assertIn("DRE-7910", warnings[0])
        self.assertIn(self.HEAD, warnings[0])

    def test_the_empty_answer_is_in_the_log(self):
        run = self._empty()
        line = next((ln for ln in run.log.splitlines() if "card_pr.py find" in ln
                     and not ln.startswith("::")), None)
        self.assertIsNotNone(line, run.log)
        self.assertIn("exited 0", line)

    def test_a_class_without_the_pr_condition_keeps_its_step(self):
        run = self._empty(verdict="platform-fault")
        self.assertEqual("ask-person", run.outputs["step"])

    # ── the controls: where an empty answer still means "no open PR" ───────
    def test_a_run_not_started_by_a_pull_request_still_falls_back(self):
        for event in ("push", "workflow_dispatch", "repository_dispatch"):
            with self.subTest(event=event):
                run = self._empty(event=event)
                self.assertNotIn("--has-open-pr", run.decide)
                self.assertEqual("ask-person", run.outputs["step"])
                self.assertNotIn("::warning", run.log)

    def test_a_pull_request_run_off_an_agent_head_still_falls_back(self):
        for head in ("dependabot/pip/requests-2.33", "feature/agent/DRE-7910", ""):
            with self.subTest(head=head):
                run = self._empty(head_branch=head)
                self.assertNotIn("--has-open-pr", run.decide)
                self.assertEqual("ask-person", run.outputs["step"])

    def test_a_merged_pull_request_is_a_readable_answer(self):
        run = _run_verdict(target="DRE-7910", head_branch=self.HEAD,
                           head_prs=[_pr(1044, self.HEAD, "MERGED")])
        self.assertNotIn("--has-open-pr", run.decide)
        self.assertEqual("ask-person", run.outputs["step"])
        self.assertIn(f"MERGED\thttps://github.com/{PORTICO}/pull/1044", run.log)

    def test_a_pull_request_closed_without_merging_still_falls_back(self):
        # `find` drops it, so its answer is empty; the run's pull request is
        # gone, and the fix loop would have nothing to work on.
        run = _run_verdict(target="DRE-7910", head_branch=self.HEAD,
                           head_prs=[_pr(1044, self.HEAD, "CLOSED")])
        self.assertNotIn("--has-open-pr", run.decide)
        self.assertEqual("ask-person", run.outputs["step"])
        self.assertIn(self.HEAD, run.log)

    def test_a_closed_read_that_fails_is_not_no_open_pr(self):
        # DRE-8004: a read that fails is "could not tell", never "closed",
        # and on an agent head the card is not asked of a person on that ground.
        run = self._empty(closed_rc=1)
        self.assertIn("--has-open-pr", run.decide)
        self.assertEqual("fix-path", run.outputs["step"])
        self.assertNotIn("falls back", run.log)
        warnings = [ln for ln in run.log.splitlines() if ln.startswith("::warning")]
        self.assertEqual(1, len(warnings), run.log)
        self.assertIn("does not decide that the card has no open pull request", warnings[0])

    def test_a_lookup_that_fails_on_an_agent_head_is_not_no_open_pr(self):
        run = self._empty(gh_rc=1)
        self.assertRegex(run.log, r"::warning title=Pull request not read::"
                                  r"card_pr\.py find exited 3 ")
        self.assertIn("--has-open-pr", run.decide)
        self.assertEqual("fix-path", run.outputs["step"])
        self.assertNotIn("falls back", run.log)


# ── 3. a lookup that fails is not "no open PR" (DRE-8004) ───────────────────
DENIED = "GraphQL: Resource not accessible by integration (repository.pullRequests)"
AB = "dreadnought-foundry/agent-bureau"
DRE_2657_HEAD = "agent/DRE-2657-harness-credential-rotation"


class TheFailedLookupReplayTest(unittest.TestCase):
    """Run 40212007014: the exact head lookup exits 1 with GitHub's refusal."""

    def _replay(self, **kw):
        kw.setdefault("head_branch", DRE_2657_HEAD)
        kw.setdefault("event", "pull_request")
        kw.setdefault("head_rc", 1)
        kw.setdefault("head_stderr", DENIED)
        return _run_verdict(target="DRE-2657", repo=AB, verdict="bad-code",
                            attempt="2", retry="true", **kw)

    def test_the_run_decides_fix_path(self):
        run = self._replay()
        self.assertEqual("bad-code", run.outputs["class"])
        self.assertIn("--has-open-pr", run.decide)
        self.assertEqual("fix-path", run.outputs["step"], run.log)
        self.assertNotIn("falls back", run.log)

    def test_the_lookup_failed_as_it_did_that_day(self):
        run = self._replay()
        self.assertIn(DENIED, run.proc.stderr)
        self.assertIn("exited 3 and printed: (nothing)", run.log)

    def test_the_warning_says_the_lookup_failed_and_no_pr_is_not_decided(self):
        run = self._replay()
        warnings = [ln for ln in run.log.splitlines() if ln.startswith("::warning")]
        self.assertEqual(1, len(warnings), run.log)
        self.assertIn("card_pr.py find exited 3 for DRE-2657", warnings[0])
        self.assertIn("does not decide that the card has no open pull request", warnings[0])
        self.assertNotIn("decides as if the card has no open pull request", warnings[0])

    def test_a_repair_head_is_never_asked_of_a_person_on_that_ground(self):
        for event in ("pull_request", "push"):
            with self.subTest(event=event):
                run = self._replay(head_branch="repair/main-ci", event=event)
                self.assertIn("--has-open-pr", run.decide)
                self.assertEqual("fix-path", run.outputs["step"], run.log)
                self.assertNotIn("falls back", run.log)

    def test_an_agent_head_off_a_pull_request_run_is_not_no_open_pr_either(self):
        run = self._replay(event="push")
        self.assertIn("--has-open-pr", run.decide)
        self.assertEqual("fix-path", run.outputs["step"])

    def test_every_pull_request_read_runs_on_the_reader_token(self):
        for kw in ({}, {"head_rc": 0, "head_prs": [], "closed_rc": 1}):
            with self.subTest(**{k: str(v) for k, v in kw.items()}):
                run = self._replay(**kw)
                self.assertTrue(run.tokens, run.log)
                self.assertEqual({READER_TOKEN}, set(run.tokens))

    # ── the controls: off an agent or repair head, today's fallback holds ──
    def test_a_head_outside_agent_and_repair_still_falls_back(self):
        for head in ("dependabot/pip/requests-2.33", "feature/agent/DRE-2657",
                     "main", "repairs/main-ci"):
            with self.subTest(head=head):
                run = self._replay(head_branch=head)
                self.assertNotIn("--has-open-pr", run.decide)
                self.assertEqual("ask-person", run.outputs["step"])
                self.assertRegex(run.log, r"::warning title=Pull request not read::"
                                          r"card_pr\.py find exited 3 for DRE-2657, "
                                          r"so the medic decides as if the card has "
                                          r"no open pull request\.")


# ── 4. the step's wiring ────────────────────────────────────────────────────
class TheStepWiringTest(unittest.TestCase):
    def setUp(self):
        self.step = _step()
        self.env = self.step.get("env") or {}

    def test_it_reads_the_runs_head_branch_and_event(self):
        self.assertEqual("${{ github.event.workflow_run.head_branch }}",
                         self.env.get("HEAD_BRANCH"))
        self.assertEqual("${{ github.event.workflow_run.event }}",
                         self.env.get("TRIGGER_EVENT"))

    def test_find_is_given_the_head_branch(self):
        flat = " ".join(self.step["run"].split())
        self.assertIn('card_pr.py" find "$TARGET" --repo "$REPO" --branch "$HEAD_BRANCH"', flat)

    def test_no_run_text_on_a_shell_line(self):
        self.assertNotIn("${{", self.step["run"])

    def test_its_pull_request_reads_run_on_the_reader_token(self):
        # DRE-8004: the workflow's GITHUB_TOKEN holds only what the product
        # repo's medic stub grants, and no stub grants `pull-requests` read.
        # DRE-11450: the reads ride the read pool's login, not the worker's.
        self.assertEqual("${{ steps.reader.outputs.token || steps.app.outputs.token }}", self.env.get("GH_TOKEN"))

    def test_the_fix_path_receipts_lookup_runs_on_the_reader_token(self):
        with open(MEDIC, encoding="utf-8") as f:
            steps = yaml.safe_load(f)["jobs"]["diagnose"]["steps"]
        receipt = next(s for s in steps if s.get("id") == "receipt")
        self.assertIn('card_pr.py" find "$TARGET"', receipt["run"])
        self.assertEqual("${{ steps.reader.outputs.token || steps.app.outputs.token }}",
                         (receipt.get("env") or {}).get("GH_TOKEN"))

    def test_the_bot_token_is_the_one_the_job_mints(self):
        with open(MEDIC, encoding="utf-8") as f:
            steps = yaml.safe_load(f)["jobs"]["diagnose"]["steps"]
        ids = [s.get("id") for s in steps]
        self.assertEqual(0, ids.index("app"))
        self.assertLess(ids.index("app"), ids.index("verdict"))
        # The reader the verdict reads on is minted before it, from the pick.
        self.assertLess(ids.index("app"), ids.index("reader"))
        self.assertLess(ids.index("reader"), ids.index("verdict"))


if __name__ == "__main__":
    unittest.main()
