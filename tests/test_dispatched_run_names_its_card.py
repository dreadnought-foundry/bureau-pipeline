"""RED-first: a run started by dispatch or by a comment names its card in its
own log, so the medic can find the card for a run recorded on main (DRE-4407).

When the pipeline re-runs a crashed review, or starts a fix off a verdict
comment, GitHub records that run on the DEFAULT branch — not on the pull
request's branch. `medic_retry.card_for_run` asks the head branch first and the
run's own log second, so for every such run both halves answered nothing and
the medic had no card at all: no evidence note, no hold of its own, no way to
ask the card whether a retry is allowed. Replaying the 2026-09-08 incident for
the DRE-3432 proof, the second and third crashes — both on re-dispatched run
34287604200, recorded on `main` — resolved to None, and the real medic run
after the second crash (34287882336) was skipped entirely.

`plan.yml` already solved the same problem for the planner (DRE-3223) by
echoing one `bureau-card: DRE-n` line; this pins the same line onto every
reusable workflow that can run for a pull request WITHOUT being on that pull
request's branch.

WHICH WORKFLOWS IS DISCOVERED, NOT LISTED. The population is every reusable
(`workflow_call`) workflow whose text reads a dispatched or comment-borne pull
request number — `github.event.inputs.pr_number` or
`github.event.issue.number`. Today that is qa-review, agent-fix, verify and
merge-gate; tomorrow's fifth workflow is covered the day it is added rather
than the day somebody remembers this file.

The card line is not read off the YAML alone: for every discovered workflow the
card-naming fragment of the printing step is EXECUTED, under the workflow's own
shell flags, with `gh pr view` shimmed to answer a head ref — and its stdout is
re-rendered the way `gh run view` renders it and handed to the real
`medic_retry.card_for_run`. What the medic parses is what the workflow prints.

THE STEP THAT PRINTS THE LINE SUCCEEDS, and medic.yml reads the failed log
(`gh run view --log-failed`) — so whether the line reaches the medic at all is
a vendor question (vendor-boundaries Q4), and it is answered by measurement,
not by assumption. Read on this repo's run 35394117825 (a `workflow_dispatch`
QA Review, `head_branch: main`, conclusion `failure`) on 2026-09-20:
`--log-failed` returned 3,190 lines — the WHOLE job log, every successful step
included — under one synthetic step label, because gh cannot attach a reusable
workflow's log files to its steps:

    call / review	UNKNOWN STEP	2026-09-18T20:56:19.9506706Z workflow_dispatch — reviewing on request

That is the shape these tests render, and it is why the echoed line alone is
enough here where plan.yml also needed its job name.

Run: cd bureau-pipeline && python3 -m pytest tests/test_dispatched_run_names_its_card.py -v
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
sys.path.insert(0, str(ROOT / "scripts"))

import medic_retry  # noqa: E402 — the one card-resolution rule, run for real
import step_shell  # noqa: E402

# A pull request number that arrives from OUTSIDE the pull request's own event:
# a `workflow_dispatch` input, or the issue a comment was left on. Either way
# GitHub records the run on the default branch, so `card_from_branch` answers
# nothing and the log is the only place left for the card to be.
PR_NUMBER_READS = re.compile(
    r"github\.event\.inputs\.pr_number|github\.event\.issue\.number"
)

# The marker, exactly as plan.yml echoes it (DRE-3223) and exactly as
# `medic_retry._LOG_CARD` matches it.
CARD_ECHO = 'echo "bureau-card: $CARD"'

CARD_REF = "agent/DRE-1234-x"
CARD = "DRE-1234"
# Names no card, and still passes the agent-branch guards agent-fix.yml and
# merge-gate.yml apply before they resolve one — so the run reaches the card
# line and declines to print it, rather than never reaching it.
CARDLESS_REF = "agent/no-card-here"

# The values GitHub would substitute for a re-dispatched run on PR #4407. An
# `A || B` expression takes the first named value that is non-empty, as Actions
# does; a `steps.`/`secrets.`/`vars.`/`needs.` read this harness does not model
# renders empty, and an unmodelled `github.` read is an error rather than a
# silent blank.
PAYLOAD = {
    "github.event.pull_request.number": "",
    "github.event.inputs.pr_number": "4407",
    "github.event.issue.number": "",
    "github.event.workflow_run.pull_requests[0].number": "",
    "github.repository": "dreadnought-foundry/bureau-pipeline",
    "github.event_name": "workflow_dispatch",
    "github.triggering_actor": "github-actions[bot]",
    # DRE-4486 moved merge-gate.yml's repository and token
    # substitutions into the step `env:` this harness renders, so the
    # workflow's own token is now a value it has to model.
    "github.token": "workflow-token",
}

# `gh pr view` and nothing else: answers the requested `--json` fields about a
# pull request whose head ref is FAKE_BRANCH, honouring a `--jq .field`.
GH_SHIM = r'''#!/usr/bin/env python3
import json, os, sys

argv = sys.argv[1:]
fields, jq = [], None
for i, a in enumerate(argv):
    if a == "--json" and i + 1 < len(argv):
        fields = argv[i + 1].split(",")
    if a == "--jq" and i + 1 < len(argv):
        jq = argv[i + 1]
record = {
    "headRefName": os.environ["FAKE_BRANCH"],
    "state": "OPEN",
    "headRefOid": "0" * 40,
    "mergeStateStatus": "CLEAN",
    "baseRefName": "main",
    "isDraft": False,
    "isCrossRepository": False,
    # The merge gate's one read (Stage 2 #19) asks for these too.
    "body": "",
    # The critic's one read of the record (Stage 2 #21) asks for these too.
    "changedFiles": 1,
    "additions": 1,
    "deletions": 0,
    # ...and the base commit, read for a pull request that merged (DRE-10717).
    "baseRefOid": "1" * 40,
    "createdAt": "2026-10-02T17:00:00Z",
    "author": {"is_bot": True, "login": "app/agent-bureau-bot"},
    "url": "https://github.com/o/r/pull/1",
    # The merge gate's proof-record gather (DRE-6141) reads the files too.
    "files": [],
}
missing = [f for f in fields if f not in record]
if missing:
    sys.exit("this shim does not model %s" % ",".join(missing))
out = {f: record[f] for f in fields} if fields else record
print(out[jq.lstrip(".")] if jq else json.dumps(out))
'''


def _doc(name: str) -> dict:
    return yaml.safe_load(step_shell.workflow_source(WORKFLOWS / name))


def discovered() -> dict[str, list[str]]:
    """Every reusable workflow that can run for a pull request it is not on.

    `{filename: [the pull-request-number reads it makes]}` — the population
    this guard holds to the card line. Discovered from the workflow files, so
    a workflow added tomorrow is covered tomorrow.
    """
    found: dict[str, list[str]] = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        text = step_shell.workflow_source(path)
        triggers = _doc(path.name).get("on", _doc(path.name).get(True))
        if not isinstance(triggers, dict) or "workflow_call" not in triggers:
            continue
        reads = sorted(set(PR_NUMBER_READS.findall(text)))
        if reads:
            found[path.name] = reads
    return found


def printing_step(name: str) -> tuple[str, dict] | tuple[None, None]:
    """The `(job id, step)` that says the card, or `(None, None)`."""
    for job_id, job in (_doc(name).get("jobs") or {}).items():
        for step in job.get("steps") or []:
            if step.get("run") and "bureau-card:" in step_shell.step_shell(step):
                return job_id, step
    return None, None


def _render(text: str) -> str:
    def sub(match: re.Match) -> str:
        for part in (p.strip() for p in match.group(1).split("||")):
            if part in PAYLOAD:
                if PAYLOAD[part]:
                    return PAYLOAD[part]
                continue
            if part.split(".")[0] in ("steps", "secrets", "vars", "needs", "inputs", "env"):
                continue
            raise AssertionError(f"this harness does not model {part!r}")
        return ""

    return re.sub(r"\$\{\{\s*([^}]+?)\s*\}\}", sub, text)


def run_card_fragment(name: str, head_ref: str) -> str:
    """Execute the printing step up to and including its card line, and return
    its stdout.

    The fragment is the step's own `run:` block truncated at the card line —
    everything the workflow does to learn the head ref and read a card out of
    it, run under the workflow's shell flags with `gh pr view` shimmed.
    """
    job_id, step = printing_step(name)
    assert step is not None, f"{name} prints no `bureau-card:` line"
    lines = step_shell.step_shell(step).splitlines()
    cut = next(i for i, line in enumerate(lines) if "bureau-card:" in line)
    script = _render("\n".join(lines[: cut + 1]))
    env = {k: _render(str(v)) for k, v in (step.get("env") or {}).items()}
    # The critic names its record's fields once, in its job env (Stage 2 #21).
    job_env = ((_doc(name).get("jobs") or {})[job_id].get("env") or {})
    if "PR_RECORD_FIELDS" in job_env:
        env["PR_RECORD_FIELDS"] = str(job_env["PR_RECORD_FIELDS"])
    with tempfile.TemporaryDirectory() as raw:
        td = Path(raw)
        (td / "gh").write_text(GH_SHIM)
        os.chmod(td / "gh", 0o755)
        out = td / "github_output"
        out.touch()
        # The pipeline checkout, where agent-fix.yml's Resolve step reads it:
        # its proof-record check (DRE-5927) imports `.bureau-pipeline/scripts`.
        (td / ".bureau-pipeline").symlink_to(ROOT)
        proc = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
            cwd=td, capture_output=True, text=True, check=False,
            env={
                **os.environ, **env,
                "PATH": f"{td}:{os.environ['PATH']}",
                "GITHUB_OUTPUT": str(out),
                "GITHUB_REPOSITORY": PAYLOAD["github.repository"],
                "FAKE_BRANCH": head_ref,
                # The pipeline's scripts, where the job's checkout puts them.
                "PIPELINE_DIR": str(ROOT),
                # This case's own job temp: the read-once seam keeps a job's
                # reads there (Stage 2 #21), and one case's answer must never
                # be another's.
                "RUNNER_TEMP": str(td),
            },
        )
        assert proc.returncode == 0, f"{name}: {proc.stdout}{proc.stderr}"
        return proc.stdout


# The two step labels gh renders for one of these jobs. `UNKNOWN STEP` is what
# run 35394117825 actually carried — gh could not attach the reusable
# workflow's log files to its steps, so `--log-failed` emitted the whole job
# log under one synthetic step, which is precisely why a line printed by a
# SUCCEEDING step reaches the medic. The attributed name is the other half of
# the vendor's behaviour and must parse identically.
STEP_LABELS = ("UNKNOWN STEP", None)


def as_run_log(name: str, stdout: str, step_label: str | None = "UNKNOWN STEP") -> str:
    """Re-render a step's stdout the way `gh run view` renders it.

    One line per log line: the job name (a reusable workflow's job is reported
    under `<caller job> / <called job>`), the step label, the timestamp, then
    the text — the exact three-field shape `medic_retry._LOG_CARD` matches in.
    `step_label=None` uses the step's own name, gh's other rendering.
    """
    job_id, step = printing_step(name)
    label = step_label or step["name"]
    return "".join(
        f"call / {job_id}\t{label}\t2026-09-20T09:14:0{i % 10}.1234567Z {line}\n"
        for i, line in enumerate(stdout.splitlines())
    )


class DiscoveryTest(unittest.TestCase):
    def test_the_population_is_not_empty(self):
        """A guard that discovers nothing passes for the wrong reason."""
        self.assertTrue(
            discovered(),
            "no reusable workflow reads a dispatched or comment-borne pull "
            "request number — either the pipeline changed shape or the "
            "discovery above stopped working",
        )

    def test_a_workflow_on_the_pull_requests_own_branch_is_not_in_scope(self):
        """The blind spot is a run recorded on the DEFAULT branch. agent-task
        runs on the card's own branch and resolves through `card_from_branch`
        exactly as it always has, so it owes nothing here."""
        self.assertNotIn("agent-task.yml", discovered())


class EveryDiscoveredWorkflowSaysItsCardTest(unittest.TestCase):
    """The card line lives in the REUSABLE workflow, never in the per-repo
    stub: the stubs are copies and this fix must reach every repo through the
    channel."""

    def test_each_one_prints_the_card_line(self):
        silent = [name for name in discovered() if printing_step(name)[1] is None]
        self.assertEqual(
            [], silent,
            "these reusable workflows can run for a pull request they are not "
            "on the branch of, and print no `bureau-card:` line — the medic "
            f"resolves no card for any of their runs: {silent}",
        )

    def test_the_card_is_read_off_the_head_ref_and_never_typed(self):
        """The same reading `linear-sync` and `card_from_branch` already do —
        a typed card would name whatever was typed."""
        for name in discovered():
            with self.subTest(workflow=name):
                _, step = printing_step(name)
                self.assertIsNotNone(step, f"{name} prints no card line")
                self.assertIn("headRefName", step_shell.step_shell(step))
                self.assertIn("grep -oiE 'DRE-[0-9]+'", step_shell.step_shell(step))

    def test_the_line_is_echoed_and_no_check_run_name_carries_it(self):
        """plan.yml's OTHER half — the job NAME — is deliberately not copied.
        Check-run names are load-bearing for the merge gate, the reconcile
        sweep and branch protection; renaming a job here renames the check."""
        for name in discovered():
            with self.subTest(workflow=name):
                _, step = printing_step(name)
                self.assertIsNotNone(step, f"{name} prints no card line")
                self.assertIn(CARD_ECHO, step_shell.step_shell(step))
                for job_id, job in (_doc(name).get("jobs") or {}).items():
                    self.assertNotIn(
                        "bureau-card:", str(job.get("name") or ""),
                        f"{name}:{job_id} would rename its check run",
                    )


class TheMedicReadsWhatTheWorkflowPrintsTest(unittest.TestCase):
    """The executed half: the fragment runs, and the real resolver reads it."""

    def test_a_dispatched_run_on_a_card_branch_resolves_its_card(self):
        for name in discovered():
            stdout = run_card_fragment(name, CARD_REF)
            for label in STEP_LABELS:
                with self.subTest(workflow=name, step=label):
                    log = as_run_log(name, stdout, label)
                    self.assertIn("bureau-card: DRE-1234", log)
                    self.assertEqual(
                        CARD, medic_retry.card_for_run("main", log),
                        f"{name} prints a line the medic cannot parse:\n{log}",
                    )

    def test_a_head_ref_that_names_no_card_prints_no_line(self):
        """Absent stays absent — never a guessed card."""
        for name in discovered():
            stdout = run_card_fragment(name, CARDLESS_REF)
            for label in STEP_LABELS:
                with self.subTest(workflow=name, step=label):
                    log = as_run_log(name, stdout, label)
                    self.assertNotIn("bureau-card:", log)
                    self.assertIsNone(medic_retry.card_for_run("main", log))

    def test_the_runners_own_echo_of_the_script_names_no_card(self):
        """Actions prints every `run:` line back, in cyan, before executing it
        — and that copy carries `$CARD` unexpanded. `_LOG_CARD` refuses it
        twice over (an escape code before the words, and no `DRE-n` in it), so
        a run whose head ref names no card cannot be resolved off its own
        source. The shape is run 35394117825's, line 248."""
        for name in discovered():
            with self.subTest(workflow=name):
                _, step = printing_step(name)
                self.assertIsNotNone(step, f"{name} prints no card line")
                source = next(
                    line for line in step_shell.step_shell(step).splitlines() if "bureau-card:" in line
                )
                echoed = (
                    f"call / x\tUNKNOWN STEP\t2026-09-20T09:14:00.1234567Z "
                    f"\x1b[36;1m{source.strip()}\x1b[0m\n"
                )
                self.assertIsNone(medic_retry.card_for_run("main", echoed))


if __name__ == "__main__":
    unittest.main()
